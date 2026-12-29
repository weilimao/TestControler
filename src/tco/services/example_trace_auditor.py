"""Cross-table traceability and scenario-matrix parsing helpers for skill auditing.

Extracted from `skill_auditor.py` to keep every service module focused and well
under the 400-line modularity budget. Zero external dependencies.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from tco.core.constants import (
    DEMO_OUTPUT_PREFIX,
    GATE_IDS,
    LAYER_EXPECTED_SM_COUNTS,
    LAYER_MATRIX_FILES,
    LAYERS,
    MATRIX_HEADER_EXPECTED,
    MATRIX_SECTION_21_START_PATTERN,
    MATRIX_SECTION_END_PATTERN,
    MATRIX_SM_ROW_PATTERN,
    SINGLE_LAYER_LOOP_NA_TEXT,
    TD_IDS,
    TD_NA_PREFIX,
)

_LOOP_RANGE_RE = re.compile(
    r"`?(LOOP-\d{2,}-)([SE])(\d+)`?\s*(?:\.\.|至)\s*`?(?:\1)?([SE])?(\d+)`?"
)
_TD_SHORT_LIST_RE = re.compile(r"\bTD-(\d{2}(?:\s*[,，]\s*\d{2})+)")
_TD_RANGE_RE = re.compile(r"\bTD-(\d{2})\s*\.\.\s*(\d{2})\b")
_REQ_RE = re.compile(r"\bREQ-\d{2,}\b")
_CHG_RE = re.compile(r"\bCHG-\d{2,}\b")
_SM_RE = re.compile(r"\bSM-(?:BE|FE|API|DATA|E2E)-\d{2}\b")
_TC_RE = re.compile(r"\bTC-(?:BE|FE|API|DATA|E2E)-\d{3,}\b")
_LOOP_NODE_RE = re.compile(r"\bLOOP-\d{2,}-[SE]\d+\b")
_TD_RE = re.compile(r"\bTD-0[1-8]\b")
_GATE_RE = re.compile(r"\bGATE-(?:0[1-9]|10)\b")
_GATE02_SM_COUNT_RE = re.compile(r"(\d+)\s*项\s*SM-\*")
_TABLE_SEP_RE = re.compile(r"^\|\s*:?-{3,}")


def split_md_row(line: str) -> list[str]:
    """Split a Markdown table row into trimmed cells, preserving escaped pipes."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", stripped)]


def extract_section(text: str, heading_pattern: str) -> str:
    """Slice text from a matching Markdown heading until the next sibling/higher heading."""
    match = re.search(heading_pattern, text, re.MULTILINE)
    if not match:
        return ""
    level = len(match.group(0).lstrip()) - len(match.group(0).lstrip().lstrip("#"))
    rest = text[match.end() :]
    end_re = re.compile(rf"^#{{1,{max(level, 1)}}}\s+", re.MULTILINE)
    end_match = end_re.search(rest)
    return rest[: end_match.start()] if end_match else rest


def parse_md_table(section_text: str, header_prefix: str) -> tuple[list[str], list[list[str]]]:
    """Find and parse the first GFM table whose first header cell matches `header_prefix`."""
    lines = section_text.splitlines()
    idx = 0
    while idx < len(lines) - 1:
        line = lines[idx].strip()
        if line.startswith("|") and _TABLE_SEP_RE.match(lines[idx + 1].strip()):
            headers = split_md_row(line)
            if headers and headers[0].strip("` ").startswith(header_prefix):
                rows: list[list[str]] = []
                idx += 2
                while idx < len(lines) and lines[idx].strip().startswith("|"):
                    rows.append(split_md_row(lines[idx]))
                    idx += 1
                return headers, rows
        idx += 1
    return [], []


def expand_prefixed_ids(text: str, prefix: str) -> set[str]:
    """Extract and expand ranged IDs such as `` `REQ-01`..`REQ-05` `` or `CHG-01..05`."""
    found: set[str] = set()
    pattern = re.compile(rf"\b{re.escape(prefix)}-(\d+)\b")
    range_re = re.compile(rf"`?{re.escape(prefix)}-(\d+)`?\s*(?:\.\.|至)\s*`?(?:{re.escape(prefix)}-)?(\d+)`?")
    for m in range_re.finditer(text):
        width = max(len(m.group(1)), 2)
        start, end = int(m.group(1)), int(m.group(2))
        if start <= end and (end - start) <= 200:
            for num in range(start, end + 1):
                found.add(f"{prefix}-{num:0{width}d}")
    for m in pattern.finditer(text):
        found.add(f"{prefix}-{m.group(1)}")
    return found


def expand_loop_nodes(text: str) -> set[str]:
    """Extract and expand `LOOP-01-S1 至 LOOP-01-S4` / `LOOP-01-S1..S4`."""
    found: set[str] = set(_LOOP_NODE_RE.findall(text))
    for m in _LOOP_RANGE_RE.finditer(text):
        prefix, branch_s, start_s, branch_e, end_s = m.groups()
        if branch_e and branch_e != branch_s:
            continue
        start, end = int(start_s), int(end_s)
        if start <= end and (end - start) <= 100:
            for num in range(start, end + 1):
                found.add(f"{prefix}{branch_s}{num}")
    return found


def expand_td_ids(text: str) -> set[str]:
    """Extract `TD-*` including shorthand `TD-01,02,04` and ranges `TD-01..07`."""
    found: set[str] = set(_TD_RE.findall(text))
    for m in _TD_RANGE_RE.finditer(text):
        start, end = int(m.group(1)), int(m.group(2))
        if start <= end and end <= 99:
            for num in range(start, end + 1):
                found.add(f"TD-{num:02d}")
    for m in _TD_SHORT_LIST_RE.finditer(text):
        for token in re.split(r"[,，]", m.group(1)):
            digits = token.strip()
            if digits.isdigit():
                found.add(f"TD-{int(digits):02d}")
    return found


@dataclass(frozen=True)
class MatrixLoadSummary:
    """Result of parsing all 5 `references/scenario-matrix-*.md` §2.1 tables."""

    sm_ids: frozenset[str]
    per_layer_counts: dict[str, int]
    invalid_section12_refs: list[str]
    structural_errors: list[str]
    vague_assertions: list[str]


def parse_all_matrices(texts_by_rel: dict[str, str]) -> MatrixLoadSummary:
    """Parse §2.1 tables strictly and cross-check §1.2 references and headers."""
    all_sms: set[str] = set()
    per_layer: dict[str, int] = {}
    invalid_12: list[str] = []
    errors: list[str] = []
    vague: list[str] = []
    vague_tokens = ("验证功能正常", "不报错即可", "正常通过")
    for layer in LAYERS:
        rel = f"references/{LAYER_MATRIX_FILES[layer]}"
        text = texts_by_rel.get(rel)
        if text is None:
            errors.append(f"missing {rel}")
            per_layer[layer.value] = 0
            continue
        start_m = MATRIX_SECTION_21_START_PATTERN.search(text)
        if not start_m:
            errors.append(f"{rel}: missing ### 2.1 section")
            per_layer[layer.value] = 0
            continue
        rest = text[start_m.end() :]
        end_m = MATRIX_SECTION_END_PATTERN.search(rest)
        block = rest[: end_m.start()] if end_m else rest
        lines = block.splitlines()
        headers = next((split_md_row(ln) for ln in lines if ln.strip().startswith("|")), [])
        if tuple(headers) != MATRIX_HEADER_EXPECTED:
            errors.append(f"{rel}: §2.1 header mismatch got={headers}")
        layer_sms: list[str] = []
        for ln in lines:
            row_m = MATRIX_SM_ROW_PATTERN.match(ln.strip())
            if not row_m:
                continue
            cols = split_md_row(ln)
            sm_id = row_m.group(1)
            if len(cols) != 5:
                errors.append(f"{rel}: {sm_id} expected 5 cols, got {len(cols)}")
                continue
            if any(not c.strip() for c in cols):
                errors.append(f"{rel}: {sm_id} contains empty cell")
            min_assert = cols[3]
            if any(tok in min_assert for tok in vague_tokens) and len(min_assert) < 12:
                vague.append(f"{rel}: {sm_id} vague assertion '{min_assert}'")
            layer_sms.append(sm_id)
        if len(layer_sms) != len(set(layer_sms)):
            errors.append(f"{rel}: duplicate SM-* IDs detected")
        if len(layer_sms) != LAYER_EXPECTED_SM_COUNTS[layer]:
            errors.append(f"{rel}: expected {LAYER_EXPECTED_SM_COUNTS[layer]} SM-* rows, got {len(layer_sms)}")
        sec12 = extract_section(text, r"^### 1\.2[^\n]*")
        sec12_sms = set(_SM_RE.findall(sec12))
        bad_refs = sorted(sec12_sms - set(layer_sms))
        for bad in bad_refs:
            invalid_12.append(f"{rel}: §1.2 references unknown {bad}")
        per_layer[layer.value] = len(layer_sms)
        all_sms.update(layer_sms)
    return MatrixLoadSummary(frozenset(all_sms), per_layer, invalid_12, errors, vague)


@dataclass(frozen=True)
class ExampleAuditMetrics:
    """Aggregated traceability metrics for one `examples/*.md` drill file."""

    rel_path: str
    phase_ok: bool
    contract_ok: bool
    tc_issues: list[str]
    demo_tag_issues: list[str]
    orphan_issues: list[str]
    loop_issues: list[str]
    td_gate_issues: list[str]
    tc_count: int
    sm_count: int
    loop_node_count: int


def audit_example_file(rel_path: str, text: str, valid_sms: frozenset[str]) -> ExampleAuditMetrics:
    """Audit one example drill file for Phase 1-5, traceability, tags, and gates."""
    contract_ok = bool(re.search(r"^##\s+0\.", text, re.MULTILINE)) and "核心领域契约摘要" in text
    phase_ok = all(
        re.search(pat, text, re.MULTILINE)
        for pat in (r"^##\s+Phase 1", r"^##\s+Phase 2", r"^##\s+Phase 5")
    ) and "不执行全量测试" in text
    tc_issues: list[str] = []
    demo_issues: list[str] = []
    orphan_issues: list[str] = []
    loop_issues: list[str] = []
    td_gate_issues: list[str] = []

    sec12 = extract_section(text, r"^###\s+1\.2[^\n]*")
    _, req_rows = parse_md_table(sec12, "需求 ID")
    reqs_12: set[str] = set()
    chgs_12: set[str] = set()
    for row in req_rows:
        if len(row) >= 3:
            reqs_12.update(_REQ_RE.findall(row[0]))
            chgs_12.update(_CHG_RE.findall(row[2]))
    if not reqs_12 or not chgs_12:
        orphan_issues.append(f"{rel_path}: §1.2 missing REQ-* or CHG-* rows")

    sec_p2 = extract_section(text, r"^##\s+Phase 2[^\n]*")
    _, tc_rows = parse_md_table(sec_p2, "Case ID")
    tc_ids: set[str] = set()
    reqs_tc: set[str] = set()
    chgs_tc: set[str] = set()
    sms_tc: set[str] = set()
    na_tcs: set[str] = set()
    tc_loop_map: dict[str, set[str]] = {}
    for row in tc_rows:
        if len(row) < 12:
            tc_issues.append(f"{rel_path}: TC row has {len(row)} cols (expected 12)")
            continue
        tc_match = _TC_RE.search(row[0])
        if not tc_match:
            tc_issues.append(f"{rel_path}: invalid Case ID cell '{row[0]}'")
            continue
        tc_id = tc_match.group(0)
        tc_ids.add(tc_id)
        reqs_tc.update(expand_prefixed_ids(row[1], "REQ"))
        chgs_tc.update(expand_prefixed_ids(row[1], "CHG"))
        sms_tc.update(_SM_RE.findall(row[2]))
        loop_cell = row[3].strip("` ")
        if SINGLE_LAYER_LOOP_NA_TEXT in loop_cell:
            na_tcs.add(tc_id)
        else:
            nodes = expand_loop_nodes(loop_cell)
            if not nodes:
                loop_issues.append(f"{rel_path}: {tc_id} missing LOOP nodes or single-layer N/A text")
            tc_loop_map[tc_id] = nodes
        if any(not row[i].strip() for i in (6, 7, 8, 9)):
            tc_issues.append(f"{rel_path}: {tc_id} has empty spec/assertion/cleanup cell")
        status_val = row[10].strip("` ")
        if status_val not in ("PASS", "FAIL", "BLOCKED"):
            tc_issues.append(f"{rel_path}: {tc_id} invalid status '{status_val}'")
        if DEMO_OUTPUT_PREFIX not in row[11]:
            demo_issues.append(f"{rel_path}: {tc_id} evidence missing {DEMO_OUTPUT_PREFIX}")
        bad_tds = sorted(expand_td_ids(row[9]) - set(TD_IDS))
        if bad_tds:
            td_gate_issues.append(f"{rel_path}: {tc_id} references invalid TD IDs {bad_tds}")

    if not tc_ids:
        tc_issues.append(f"{rel_path}: no TC-* rows parsed")

    sec_t1 = extract_section(text, r"^###\s+3\.1[^\n]*")
    _, t1_rows = parse_md_table(sec_t1, "REQ")
    reqs_t1: set[str] = set()
    chgs_t1: set[str] = set()
    sms_t1: set[str] = set()
    for row in t1_rows:
        if len(row) >= 4:
            reqs_t1.update(_REQ_RE.findall(row[0]))
            chgs_t1.update(_CHG_RE.findall(row[0]))
            sms_t1.update(_SM_RE.findall(row[2]))
            t1_tcs = set(_TC_RE.findall(row[3]))
            if not t1_tcs or (t1_tcs - tc_ids):
                orphan_issues.append(f"{rel_path}: Table 1 row '{row[0]}' has empty or unknown TCs {sorted(t1_tcs - tc_ids)}")

    for label, missing in (
        ("REQ §1.2-TC", reqs_12 - reqs_tc), ("CHG §1.2-TC", chgs_12 - chgs_tc),
        ("REQ §1.2-T1", reqs_12 - reqs_t1), ("CHG §1.2-T1", chgs_12 - chgs_t1),
        ("SM TC-T1", sms_tc - sms_t1), ("SM T1-TC", sms_t1 - sms_tc),
        ("SM unknown", sms_tc - valid_sms),
    ):
        if missing:
            orphan_issues.append(f"{rel_path}: {label} mismatch {sorted(missing)}")

    sec_t2 = extract_section(text, r"^###\s+3\.2[^\n]*")
    _, t2_rows = parse_md_table(sec_t2, "LOOP ID")
    t2_nodes_for_tc: dict[str, set[str]] = {}
    t2_all_nodes: set[str] = set()
    for row in t2_rows:
        if len(row) < 7:
            loop_issues.append(f"{rel_path}: Table 2 row has {len(row)} cols (expected 7)")
            continue
        node_match = _LOOP_NODE_RE.search(row[2])
        if not node_match:
            loop_issues.append(f"{rel_path}: invalid LOOP node '{row[2]}'")
            continue
        node_id = node_match.group(0)
        t2_all_nodes.add(node_id)
        row_tcs = set(_TC_RE.findall(row[4]))
        if not row_tcs:
            loop_issues.append(f"{rel_path}: {node_id} binds zero TC-*")
        if row_tcs - tc_ids:
            loop_issues.append(f"{rel_path}: {node_id} references unknown TCs {sorted(row_tcs - tc_ids)}")
        if row_tcs & na_tcs:
            loop_issues.append(f"{rel_path}: {node_id} illegally references single-layer N/A TCs {sorted(row_tcs & na_tcs)}")
        for tc_id in row_tcs:
            t2_nodes_for_tc.setdefault(tc_id, set()).add(node_id)
        if not row[5].strip("` "):
            loop_issues.append(f"{rel_path}: {node_id} empty breakpoint check")
        if row[6].strip("` ") != "已闭环":
            loop_issues.append(f"{rel_path}: {node_id} closure status '{row[6]}' != 已闭环")
    for tc_id, declared in tc_loop_map.items():
        actual = t2_nodes_for_tc.get(tc_id, set())
        if declared != actual:
            loop_issues.append(f"{rel_path}: {tc_id} LOOP mismatch TC={sorted(declared)} T2={sorted(actual)}")
    for tc_id, actual in t2_nodes_for_tc.items():
        if tc_id not in tc_loop_map:
            loop_issues.append(f"{rel_path}: T2 references {tc_id} not declared with LOOP nodes")

    sec_td = extract_section(text, r"^###\s+5\.1[^\n]*")
    _, td_rows = parse_md_table(sec_td, "清理 ID")
    seen_tds: set[str] = set()
    for row in td_rows:
        if len(row) < 6:
            td_gate_issues.append(f"{rel_path}: TD row has {len(row)} cols (expected 6)")
            continue
        td_id = row[0].strip("` ")
        seen_tds.add(td_id)
        status_val = row[4].strip("` ")
        if status_val not in ("PASS", "FAIL", "BLOCKED", "WAIVED", "N/A"):
            td_gate_issues.append(f"{rel_path}: {td_id} invalid status '{status_val}'")
        if status_val == "N/A" and not row[2].strip("` ").startswith(TD_NA_PREFIX):
            td_gate_issues.append(f"{rel_path}: {td_id} N/A missing explicit reason")
        if DEMO_OUTPUT_PREFIX not in row[3]:
            demo_issues.append(f"{rel_path}: {td_id} verification missing {DEMO_OUTPUT_PREFIX}")
    if seen_tds != set(TD_IDS):
        td_gate_issues.append(f"{rel_path}: TD set mismatch missing={sorted(set(TD_IDS)-seen_tds)}")

    sec_gate = extract_section(text, r"^###\s+5\.2[^\n]*")
    _, gate_rows = parse_md_table(sec_gate, "门禁 ID")
    seen_gates: set[str] = set()
    for row in gate_rows:
        if len(row) < 5:
            td_gate_issues.append(f"{rel_path}: GATE row has {len(row)} cols (expected 5)")
            continue
        gate_id = row[0].strip("` ")
        seen_gates.add(gate_id)
        if row[3].strip("` ") not in ("PASS", "FAIL", "BLOCKED", "WAIVED"):
            td_gate_issues.append(f"{rel_path}: {gate_id} invalid status '{row[3]}'")
        if DEMO_OUTPUT_PREFIX not in row[4]:
            demo_issues.append(f"{rel_path}: {gate_id} evidence missing {DEMO_OUTPUT_PREFIX}")
        if gate_id == "GATE-02":
            cnt_m = _GATE02_SM_COUNT_RE.search(row[4])
            if cnt_m and int(cnt_m.group(1)) != len(sms_tc):
                orphan_issues.append(f"{rel_path}: GATE-02 SM count {cnt_m.group(1)} != actual {len(sms_tc)}")
    if seen_gates != set(GATE_IDS):
        td_gate_issues.append(f"{rel_path}: GATE set mismatch missing={sorted(set(GATE_IDS)-seen_gates)}")

    return ExampleAuditMetrics(
        rel_path=rel_path, phase_ok=phase_ok, contract_ok=contract_ok,
        tc_issues=tc_issues, demo_tag_issues=demo_issues, orphan_issues=orphan_issues,
        loop_issues=loop_issues, td_gate_issues=td_gate_issues,
        tc_count=len(tc_ids), sm_count=len(sms_tc), loop_node_count=len(t2_all_nodes),
    )


__all__ = [
    "ExampleAuditMetrics",
    "MatrixLoadSummary",
    "audit_example_file",
    "expand_loop_nodes",
    "expand_prefixed_ids",
    "expand_td_ids",
    "parse_all_matrices",
    "parse_md_table",
    "split_md_row",
]
