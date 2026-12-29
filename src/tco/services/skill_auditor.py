"""Objective static and cross-table traceability auditor for `test-closure-orchestrator`."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import unquote

from tco.core.constants import (
    EXPECTED_SM_DIMENSION_COUNT,
    GATE_IDS,
    LAYER_MATRIX_FILES,
    LAYERS,
    PLACEHOLDER_EXEMPTION_FILES,
    PLACEHOLDER_EXEMPTION_PATTERN,
    PLACEHOLDER_PATTERN,
    REPORT_SECTIONS,
    REQUIRED_EXAMPLE_FILES,
    REQUIRED_MATRIX_FILES,
    REQUIRED_SKILL_INTERNAL_FILES,
    REQUIRED_TEMPLATE_FILES,
    SINGLE_LAYER_LOOP_NA_TEXT,
    SINGLE_LAYER_TABLE2_NA_STATUS,
    SKILL_LINE_CAP,
    SKILL_NAME,
    SKILL_REL_DIR,
    STANDARD_RUB_IDS,
    TD_IDS,
    TECH_STACK_NEUTRALITY_PATTERN,
    AuditSeverity,
    AuditVerdict,
)
from tco.core.errors import ValidationError
from tco.core.models import AuditCheckResult, AuditReport
from tco.core.protocols import Clock
from tco.services.example_trace_auditor import (
    ExampleAuditMetrics,
    MatrixLoadSummary,
    audit_example_file,
    parse_all_matrices,
    parse_md_table,
)

logger = logging.getLogger(__name__)
_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_TEMP_PATTERNS = ("*.tmp", "*.bak", "*.swp", "*.orig", "~*", ".DS_Store", "Thumbs.db", "*.pyc")
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:")
_STANDARD_SET = frozenset(STANDARD_RUB_IDS)


def _check(rub_id: str, passed: bool, evidence: str, defect: str = "", file_path: str = "") -> AuditCheckResult:
    sev = AuditSeverity.STANDARD if rub_id in _STANDARD_SET else AuditSeverity.CRITICAL
    return AuditCheckResult(rub_id, sev, passed, evidence, "" if passed else (defect or evidence), file_path)


def _strip_fenced_code(text: str) -> str:
    out: list[str] = []
    fence: str | None = None
    for line in text.splitlines():
        s = line.lstrip()
        if fence is None and (s.startswith("```") or s.startswith("~~~")):
            fence = s[:3]
            out.append("")
        elif fence is not None and s.startswith(fence):
            fence = None
            out.append("")
        else:
            out.append("" if fence is not None else line)
    return "\n".join(out)


def _parse_frontmatter(text: str) -> tuple[bool, dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return False, {}, "missing opening '---' delimiter"
    end_idx = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), -1)
    if end_idx == -1:
        return False, {}, "missing closing '---' delimiter"
    data: dict[str, str] = {}
    last_key: str | None = None
    for line in lines[1:end_idx]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace() and last_key is not None:
            data[last_key] = (data[last_key] + " " + line.strip()).strip()
            continue
        if ":" not in line:
            return False, data, f"invalid YAML line: '{line}'"
        key, val = line.split(":", 1)
        if not key.strip():
            return False, data, f"empty YAML key on line: '{line}'"
        data[key.strip()] = val.strip().strip("\"'")
        last_key = key.strip()
    return True, data, ""


def _resolve_layout(target_root: Path) -> tuple[Path, bool]:
    resolved = target_root.resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise ValidationError(f"Audit target directory does not exist: {target_root}")
    nested = resolved / SKILL_REL_DIR
    if nested.is_dir():
        return nested, True
    if (resolved / "SKILL.md").is_file():
        return resolved, False
    return nested, True


def _scan_links(skill_dir: Path, texts_by_rel: dict[str, str]) -> tuple[int, list[str], list[str], list[str]]:
    total, broken, escaped, skill_links = 0, [], [], []
    skill_resolved = skill_dir.resolve()
    for rel, raw_text in texts_by_rel.items():
        src_dir = (skill_dir / rel).parent
        for ln, line in enumerate(_strip_fenced_code(raw_text).splitlines(), 1):
            for match in _LINK_RE.finditer(_INLINE_CODE_RE.sub("", line)):
                raw_target = match.group(1).strip()
                if raw_target.startswith("<") and ">" in raw_target:
                    raw_target = raw_target[1 : raw_target.index(">")]
                elif " " in raw_target:
                    raw_target = raw_target.split(" ", 1)[0]
                if not raw_target or raw_target.startswith("#") or raw_target.startswith(_EXTERNAL_SCHEMES):
                    continue
                total += 1
                path_part = unquote(raw_target.split("#", 1)[0])
                if not path_part:
                    continue
                if rel == "SKILL.md":
                    skill_links.append(path_part.replace("\\", "/").lstrip("./"))
                dest = (src_dir / path_part).resolve()
                if not dest.is_relative_to(skill_resolved):
                    escaped.append(f"{rel}:L{ln} -> {raw_target}")
                elif not dest.exists():
                    broken.append(f"{rel}:L{ln} -> {raw_target}")
    return total, broken, escaped, skill_links


def _find_extra_or_temp_files(skill_dir: Path) -> list[str]:
    expected = set(REQUIRED_SKILL_INTERNAL_FILES)
    extras: list[str] = []
    for item in sorted(skill_dir.rglob("*")):
        rel = item.relative_to(skill_dir).as_posix()
        if item.is_dir():
            if item.name == "__pycache__":
                extras.append(f"{rel}/")
        elif rel not in expected or any(item.match(pat) for pat in _TEMP_PATTERNS):
            extras.append(rel)
    return extras


def _placeholder_hits(docs: dict[str, str]) -> list[str]:
    hits: list[str] = []
    for rel, content in docs.items():
        for ln, line in enumerate(content.splitlines(), 1):
            m = PLACEHOLDER_PATTERN.search(line)
            if m and not (rel in PLACEHOLDER_EXEMPTION_FILES and PLACEHOLDER_EXEMPTION_PATTERN.search(line)):
                hits.append(f"{rel}:L{ln}({m.group(0).strip()})")
    return hits


class SkillAuditorService:
    """Audits a `test-closure-orchestrator` workspace or standalone skill directory."""

    def __init__(self, *, clock: Clock | None = None) -> None:
        self._clock = clock

    def audit(self, target_root: Path) -> AuditReport:
        """Execute `RUB-01`..`RUB-30` checks and return an `AuditReport`."""
        skill_dir, has_readme = _resolve_layout(target_root)
        audited_at = self._clock.now_iso() if self._clock else datetime.now(UTC).isoformat(timespec="seconds")
        texts, missing, scanned, readme_text = self._load_files(target_root.resolve(), skill_dir, has_readme)
        extras = _find_extra_or_temp_files(skill_dir) if skill_dir.is_dir() else []
        matrix_summary = parse_all_matrices(texts)
        ex_metrics = [audit_example_file(r, texts[r], matrix_summary.sm_ids) for r in REQUIRED_EXAMPLE_FILES if r in texts]
        all_docs = {**({"README.md": readme_text} if readme_text else {}), **texts}
        link_cnt, broken, escaped, skill_links = _scan_links(skill_dir, texts) if skill_dir.is_dir() else (0, [], [], [])
        ph_hits = _placeholder_hits(all_docs)

        checks: list[AuditCheckResult] = [
            *self._eval_structure(readme_text, has_readme, texts, missing, extras, all_docs, link_cnt, broken, escaped, skill_links),
            *self._eval_neutrality(texts, ph_hits, matrix_summary.vague_assertions),
            *self._eval_workflow(texts),
            *self._eval_matrices_and_templates(texts, matrix_summary),
            *self._eval_examples(ex_metrics),
        ]
        crit_total = sum(1 for c in checks if c.severity == AuditSeverity.CRITICAL)
        crit_pass = sum(1 for c in checks if c.severity == AuditSeverity.CRITICAL and c.passed)
        std_total = sum(1 for c in checks if c.severity == AuditSeverity.STANDARD)
        std_pass = sum(1 for c in checks if c.severity == AuditSeverity.STANDARD and c.passed)
        verdict = (
            AuditVerdict.ACCEPT if (crit_pass == crit_total and std_pass == std_total)
            else AuditVerdict.REJECT_BLOCKING if crit_pass < crit_total
            else AuditVerdict.REJECT_STANDARD
        )
        metrics = {
            "total_links": link_cnt, "broken_links": len(broken), "escaped_links": len(escaped),
            "over_limit_files": sum(1 for v in all_docs.values() if len(v.splitlines()) >= SKILL_LINE_CAP),
            "placeholder_hits": len(ph_hits), "extra_temp_files": len(extras),
            "sm_dimension_count": len(matrix_summary.sm_ids),
            "orphan_changes": sum(len(m.orphan_issues) for m in ex_metrics),
            "open_loop_breakpoints": sum(len(m.loop_issues) for m in ex_metrics),
        }
        logger.info("Skill audit completed verdict=%s critical=%d/%d standard=%d/%d", verdict.value, crit_pass, crit_total, std_pass, std_total)
        return AuditReport(str(target_root.resolve()), audited_at, verdict, tuple(checks), crit_pass, crit_total, std_pass, std_total, metrics, tuple(scanned))

    @staticmethod
    def _load_files(root: Path, skill_dir: Path, has_readme: bool) -> tuple[dict[str, str], list[str], list[str], str | None]:
        texts, missing, scanned, readme_text = {}, [], [], None
        if has_readme:
            rpath = root / "README.md"
            if not rpath.is_file():
                missing.append("README.md (missing)")
            else:
                try:
                    raw = rpath.read_text("utf-8")
                    (missing.append("README.md (empty)") if not raw.strip() else (scanned.append("README.md")))
                    readme_text = raw if raw.strip() else None
                except UnicodeDecodeError as exc:
                    missing.append(f"README.md (UTF-8 error: {exc})")
        if not skill_dir.is_dir():
            missing.append(f"{SKILL_REL_DIR}/ (directory missing)")
            return texts, missing, scanned, readme_text
        for rel in REQUIRED_SKILL_INTERNAL_FILES:
            fpath = skill_dir / rel
            if not fpath.is_file():
                missing.append(f"{rel} (missing)")
                continue
            try:
                content = fpath.read_text("utf-8")
                if not content.strip():
                    missing.append(f"{rel} (empty)")
                else:
                    texts[rel] = content
                    scanned.append(f"{SKILL_REL_DIR}/{rel}" if has_readme else rel)
            except UnicodeDecodeError as exc:
                missing.append(f"{rel} (UTF-8 error: {exc})")
        return texts, missing, scanned, readme_text

    @staticmethod
    def _eval_structure(
        readme_text: str | None, has_readme: bool, texts: dict[str, str], missing: list[str], extras: list[str],
        all_docs: dict[str, str], link_cnt: int, broken: list[str], escaped: list[str], skill_links: list[str],
    ) -> list[AuditCheckResult]:
        skill_md = texts.get("SKILL.md", "")
        fm_ok, fm_data, fm_err = _parse_frontmatter(skill_md) if skill_md else (False, {}, "SKILL.md missing")
        over_cap = [f"{k}({len(v.splitlines())}L)" for k, v in all_docs.items() if len(v.splitlines()) >= SKILL_LINE_CAP]
        max_lines = max((len(v.splitlines()) for v in all_docs.values()), default=0)
        routes = (*REQUIRED_MATRIX_FILES, *REQUIRED_TEMPLATE_FILES)
        unrouted = [p for p in routes if p not in skill_links]
        sec_missing = [
            f"references/{LAYER_MATRIX_FILES[ly]}" for ly in LAYERS
            if not all(t in texts.get(f"references/{LAYER_MATRIX_FILES[ly]}", "") for t in ("适用范围与触发信号", "结构化场景维度表", "高风险边界清单", "局部测试隔离与清理要点"))
        ]
        readme_missing = [r for r in REQUIRED_SKILL_INTERNAL_FILES if r.split("/")[-1] not in readme_text] if (has_readme and readme_text) else (["README.md"] if has_readme else [])
        return [
            _check("RUB-01", not missing and not extras, f"files={len(texts)} readme={readme_text is not None} extras={len(extras)}", "; ".join([*missing, *(f"extra/temp:{e}" for e in extras)])),
            _check("RUB-02", fm_ok and fm_data.get("name") == SKILL_NAME and bool(fm_data.get("description", "").strip()), f"frontmatter name={fm_data.get('name', '')} keys={sorted(fm_data)}", fm_err or f"invalid name='{fm_data.get('name', '')}'", "SKILL.md"),
            _check("RUB-03", bool(all_docs) and not over_cap, f"max_lines={max_lines} cap<{SKILL_LINE_CAP}", f"over limit: {over_cap}"),
            _check("RUB-04", bool(texts) and not broken and not escaped, f"checked={link_cnt} broken={len(broken)} escaped={len(escaped)}", "; ".join([*(f"escaped:{e}" for e in escaped), *(f"broken:{b}" for b in broken)])),
            _check("RUB-05", bool(skill_md) and not unrouted, f"routed={len(routes)-len(unrouted)}/{len(routes)}", f"missing routes: {unrouted}", "SKILL.md"),
            _check("RUB-06", bool(texts) and not sec_missing, f"matrices_checked={len(REQUIRED_MATRIX_FILES)}", f"missing sections: {sec_missing}"),
            _check("RUB-07", not readme_missing, "README.md indexes all 14 internal files" if has_readme else "standalone skill dir (README optional)", f"missing in README.md: {readme_missing}", "README.md"),
        ]

    @staticmethod
    def _eval_neutrality(texts: dict[str, str], ph_hits: list[str], vague: list[str]) -> list[AuditCheckResult]:
        non_ex = {k: v for k, v in texts.items() if not k.startswith("examples/")}
        tech_hits = [
            f"{rel}:L{ln}({m.group(0)})"
            for rel, content in non_ex.items()
            for ln, line in enumerate(content.splitlines(), 1)
            for m in TECH_STACK_NEUTRALITY_PATTERN.finditer(line)
        ]
        miss_c = [r for r in REQUIRED_EXAMPLE_FILES if r not in texts or "核心领域契约摘要" not in texts[r]]
        return [
            _check("RUB-08", bool(non_ex) and not tech_hits, f"non_example_files={len(non_ex)} hits={len(tech_hits)}", f"tech keywords: {tech_hits[:10]}"),
            _check("RUB-09", not miss_c, f"examples_with_abstract_contracts={len(REQUIRED_EXAMPLE_FILES)-len(miss_c)}/{len(REQUIRED_EXAMPLE_FILES)}", f"missing contract summary: {miss_c}"),
            _check("RUB-10", bool(texts) and not ph_hits, f"placeholder_hits={len(ph_hits)} (RUB-10 rule line exempted)", f"placeholders: {ph_hits[:10]}"),
            _check("RUB-11", not vague, f"vague_assertions={len(vague)}", "; ".join(vague)),
        ]

    @staticmethod
    def _eval_workflow(texts: dict[str, str]) -> list[AuditCheckResult]:
        s = texts.get("SKILL.md", "")
        plan = texts.get("templates/test-orchestration-plan.md", "")
        tc = texts.get("templates/test-case-spec.md", "")
        lm = texts.get("templates/business-loop-closure-matrix.md", "")
        tg = texts.get("templates/teardown-and-gate-checklist.md", "")
        p_ok = all(f"Phase {i}" in s for i in range(1, 6)) and ("不可跳步" in s or "不得进入下一阶段" in s)
        return [
            _check("RUB-12", p_ok, "SKILL.md defines Phase 1..5 non-skippable workflow", "missing Phase 1..5 or non-skippable constraint", "SKILL.md"),
            _check("RUB-13", ("非适用" in s and "澄清" in s), "SKILL.md specifies non-applicable boundary and clarify-first rule", "missing 非适用 or 澄清 rule", "SKILL.md"),
            _check("RUB-14", ("局部" in s and "全量" in s and "不执行全量测试" in plan), "targeted-local-only discipline present in SKILL.md and plan template", "missing targeted test discipline"),
            _check("RUB-15", ("回退" in s and "Phase 4 -> Phase 1/2/3" in s and "回退重编排" in lm), "Phase 4 -> Phase 1/2/3 loopback rule present", "missing loopback rule"),
            _check("RUB-16", all(tok in s and tok in tc for tok in ("PASS", "FAIL", "BLOCKED")) and "真实执行" in tc, "tri-state status and real-evidence rule enforced", "missing tri-state or evidence rule"),
            _check("RUB-17", ("豁免" in s and "豁免" in tg and "TD-01" in tg and "GATE-01" in tg), "mandatory teardown and explicit waiver rules present", "missing teardown/waiver rules"),
            _check("RUB-18", all(sec.split("（", 1)[0] in s for sec in REPORT_SECTIONS), "all 5 fixed final report sections defined in SKILL.md", "missing 5-section final report definition", "SKILL.md"),
        ]

    @staticmethod
    def _eval_matrices_and_templates(texts: dict[str, str], summary: MatrixLoadSummary) -> list[AuditCheckResult]:
        total_sm = len(summary.sm_ids)
        r19_ok = total_sm == EXPECTED_SM_DIMENSION_COUNT and not summary.structural_errors and not summary.invalid_section12_refs
        s = texts.get("SKILL.md", "")
        tc, lm = texts.get("templates/test-case-spec.md", ""), texts.get("templates/business-loop-closure-matrix.md", "")
        tg, plan = texts.get("templates/teardown-and-gate-checklist.md", ""), texts.get("templates/test-orchestration-plan.md", "")
        tc_hdr, _ = parse_md_table(tc, "Case ID")
        return [
            _check("RUB-19", r19_ok, f"loaded={total_sm}/{EXPECTED_SM_DIMENSION_COUNT} layers={summary.per_layer_counts}", "; ".join([*summary.structural_errors, *summary.invalid_section12_refs])),
            _check("RUB-20", all(tok in s for tok in ("REQ-NN", "CHG-NN", "SM-", "LOOP-NN", "TC-", "TD-NN", "GATE-NN")), "unified ID contract present in SKILL.md", "missing unified ID contract tokens", "SKILL.md"),
            _check("RUB-21", SINGLE_LAYER_LOOP_NA_TEXT in tc and SINGLE_LAYER_LOOP_NA_TEXT in lm and SINGLE_LAYER_TABLE2_NA_STATUS in lm, "single-layer N/A wording consistent across templates", "missing canonical single-layer N/A text"),
            _check("RUB-22", all(td in tg for td in TD_IDS) and all(g in tg for g in GATE_IDS) and "N/A（说明无此资源变更的原因）" in tg, "TD-01..08, GATE-01..10, and explicit N/A rule present", "incomplete TD/GATE template items", "templates/teardown-and-gate-checklist.md"),
            _check("RUB-23", len(tc_hdr) == 12 and all(k in plan for k in ("任务元信息", "受影响分层判定表", "局部测试执行策略")), f"plan sections complete; test-case-spec columns={len(tc_hdr)}", f"plan/tc template incomplete (cols={len(tc_hdr)})"),
        ]

    @staticmethod
    def _eval_examples(metrics: list[ExampleAuditMetrics]) -> list[AuditCheckResult]:
        ok_all = len(metrics) == len(REQUIRED_EXAMPLE_FILES)
        summary_str = ", ".join(f"{Path(m.rel_path).name}:tc={m.tc_count}/sm={m.sm_count}/loop={m.loop_node_count}" for m in metrics)
        checks = [
            ("RUB-24", [m.rel_path for m in metrics if not m.contract_ok], f"examples={len(metrics)}/{len(REQUIRED_EXAMPLE_FILES)}", "missing contracts"),
            ("RUB-25", [m.rel_path for m in metrics if not m.phase_ok], "all 3 examples cover Phase 1..5 + local scope", "missing phases"),
            ("RUB-26", [i for m in metrics for i in m.tc_issues], f"cases verified ({summary_str})", "tc issues"),
            ("RUB-27", [i for m in metrics for i in m.demo_tag_issues], "all TC/TD/GATE outputs tagged [演练模拟输出]", "demo tag issues"),
            ("RUB-28", [i for m in metrics for i in m.orphan_issues], "zero orphan REQ/CHG/SM across all examples", "orphan issues"),
            ("RUB-29", [i for m in metrics for i in m.loop_issues], "bidirectional LOOP/TC match with zero breakpoints", "loop issues"),
            ("RUB-30", [i for m in metrics for i in m.td_gate_issues], "all examples complete TD-01..08 and GATE-01..10", "td/gate issues"),
        ]
        return [_check(rid, ok_all and not issues, ev, f"{label}: {issues[:8]}") for rid, issues, ev, label in checks]


__all__ = ["SkillAuditorService"]
