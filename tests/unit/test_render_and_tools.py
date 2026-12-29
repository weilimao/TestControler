"""Targeted unit tests for MarkdownReportRenderer, SkillAuditorService, and SkillInstallerService."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from tco.core.constants import (
    EXPECTED_CRITICAL_RUB_COUNT,
    EXPECTED_SM_DIMENSION_COUNT,
    EXPECTED_STANDARD_RUB_COUNT,
    GATE03_SINGLE_LAYER_EVIDENCE,
    NO_WAIVER_TEXT,
    REPORT_SECTIONS,
    REQUIRED_SKILL_INTERNAL_FILES,
    SINGLE_LAYER_LOOP_NA_TEXT,
    SINGLE_LAYER_TABLE2_NA_STATUS,
    SKILL_REL_DIR,
    TD_SPECS,
    AuditVerdict,
    CaseStatus,
    ChangeType,
    GateStatus,
    InstallScope,
    Layer,
    LoopClosureStatus,
    OverallVerdict,
    RunPhase,
    ScenarioCategory,
    TeardownStatus,
    WaiverFlag,
)
from tco.core.errors import InstallError, PathSecurityError
from tco.core.models import (
    ChangeItem,
    ClosureRun,
    EvidenceRecord,
    GateResult,
    LayerDecision,
    LocalTestScope,
    LoopbackEvent,
    LoopNode,
    Requirement,
    TeardownItem,
    TestCase,
    WaiverRecord,
)
from tco.core.protocols import ReportRenderer
from tco.services.installer import SkillInstallerService
from tco.services.markdown_renderer import MarkdownReportRenderer
from tco.services.skill_auditor import SkillAuditorService

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_SKILL_DIR = REPO_ROOT / SKILL_REL_DIR


class _StubClock:
    def now_iso(self) -> str:
        return "2026-12-29T10:00:00+00:00"

    def today(self) -> str:
        return "2026-12-29"

    def timestamp_label(self) -> str:
        return "2026-12-29 10:00"


def _make_evidence(cmd: str = "pytest tests/unit/test_a.py -k ok", output: str = "1 passed", simulated: bool = False) -> EvidenceRecord:
    return EvidenceRecord(
        command=cmd, exit_code=0, observed_output=output,
        assertion_conclusion="断言全部通过", executed_at="2026-12-29 10:00",
        duration_ms=42, is_simulated=simulated,
    )


def _base_teardowns(status: TeardownStatus = TeardownStatus.PASS) -> list[TeardownItem]:
    items: list[TeardownItem] = []
    for idx, spec in enumerate(TD_SPECS):
        if idx == 2 and status == TeardownStatus.PASS:
            items.append(TeardownItem(spec.td_id, spec.category, "N/A（无临时文件）", "目录为空", TeardownStatus.NA, WaiverFlag.NONE, "无临时文件"))
        else:
            items.append(TeardownItem(spec.td_id, spec.category, spec.default_action, spec.default_verification, status, WaiverFlag.NONE))
    return items


def _make_run(
    *, e2e_hit: bool = True, verdict: OverallVerdict = OverallVerdict.APPROVED,
    task_name: str = "订单退款|多行\n任务", with_waiver: bool = False, blocked: bool = False,
) -> ClosureRun:
    decisions = [
        LayerDecision(Layer.BE, True, "核心规则变更|状态机\n验证", "references/scenario-matrix-backend.md"),
        LayerDecision(Layer.FE, False, "未改前端", "references/scenario-matrix-frontend.md"),
        LayerDecision(Layer.API, False, "未改接口", "references/scenario-matrix-api.md"),
        LayerDecision(Layer.DATA, False, "未改存储", "references/scenario-matrix-data.md"),
        LayerDecision(Layer.E2E, e2e_hit, "跨层链路" if e2e_hit else "纯单层修改", "references/scenario-matrix-e2e-loop.md"),
    ]
    tc_status = CaseStatus.BLOCKED if blocked else CaseStatus.PASS
    tcs = [
        TestCase(
            case_id="TC-BE-001", req_ids=("REQ-01",), chg_ids=("CHG-01",), sm_id="SM-BE-01",
            loop_nodes=("LOOP-01-S1",) if e2e_hit else (SINGLE_LAYER_LOOP_NA_TEXT,),
            layer=Layer.BE, category=ScenarioCategory.POSITIVE,
            preconditions="初始余额|100\n元", steps="调用\n扣减|10", expected_assertions="剩余|90",
            cleanup_action="TD-01 清理", status=tc_status,
            evidence=None if blocked else _make_evidence(output="ok|line1\nline2"),
            local_scope_id="LOC-01", waived=with_waiver,
        )
    ]
    loops = (
        [
            LoopNode(
                node_id="LOOP-01-S1", loop_id="LOOP-01", loop_name="退款链路",
                action_and_transition="触发|落盘", case_ids=("TC-BE-001",),
                breakpoints={"输入源": "正常", "状态回写": "正常", "下游感知": "正常", "清理": "已绑定"},
                closure_status=LoopClosureStatus.BLOCKED if blocked else LoopClosureStatus.CLOSED,
            )
        ]
        if e2e_hit else []
    )
    tds = _base_teardowns()
    waivers: list[WaiverRecord] = []
    if with_waiver:
        tds[0] = TeardownItem("TD-01", TD_SPECS[0].category, "保留排查记录", "已登记保留", TeardownStatus.WAIVED, WaiverFlag.USER_WAIVED)
        waivers.append(
            WaiverRecord(
                target_id="TD-01", reason="用户要求保留排查", impact_scope="仅隔离前缀",
                approved_by="user", source_instruction="保留测试数据", residual_risk="需次日清理",
                recorded_at="2026-12-29 10:00", cascaded_gates=("GATE-09",),
            )
        )
    gates = [
        GateResult("GATE-03", "业务闭环零断点", "闭环无断点", GateStatus.BLOCKED if blocked else GateStatus.PASS,
                   "LOOP-01 阻塞" if blocked else (GATE03_SINGLE_LAYER_EVIDENCE if not e2e_hit else "1/1 闭环"),
                   blocking_ids=("LOOP-01-S1",) if blocked else (), remediation="解除 TC-BE-001 环境阻塞" if blocked else ""),
        GateResult("GATE-05", "关联用例全量通过", "全量 PASS", GateStatus.FAIL if blocked else (GateStatus.WAIVED if with_waiver else GateStatus.PASS),
                   "TC-BE-001 阻塞" if blocked else "已处理",
                   blocking_ids=("TC-BE-001",) if blocked else (), remediation="补齐依赖后重跑 TC-BE-001" if blocked else ""),
        GateResult("GATE-09", "Teardown 环境恢复干净", "TD 全净", GateStatus.WAIVED if with_waiver else GateStatus.PASS, "TD 核验汇总"),
    ]
    run = ClosureRun(
        run_id="run-001", task_name=task_name, created_at="2026-12-29T09:00:00+00:00",
        updated_at="2026-12-29T10:00:00+00:00", owner="qa-agent", branch_or_scope="feat/test",
        acceptance_baseline="验收基线", workspace=str(REPO_ROOT), phase=RunPhase.PHASE_5,
        isolation_prefix="SIM-T1-", excluded_global_scope="全量回归", exclusion_reason="仅改退款模块",
        requirements=[Requirement("REQ-01", "退款|计算", "余额守恒", ("CHG-01",))],
        changes=[ChangeItem("CHG-01", ("src/refund.py",), ChangeType.MODIFY, "修改退款", "仅 BE", ("REQ-01",))],
        layer_decisions=decisions,
        local_scopes=[LocalTestScope("LOC-01", Layer.BE, "refund_test", "local-run refund")],
        test_cases=tcs, loop_nodes=loops, teardown_items=tds, waivers=waivers, gate_results=gates,
        loopback_events=[LoopbackEvent(1, "TC-BE-001", "扩展边界", ("CHG-02",), ("SM-BE-02",), ("TC-BE-002",), (Layer.BE,), "待重跑")] if blocked else [],
        overall_verdict=verdict,
    )
    return run


class TestMarkdownReportRenderer(unittest.TestCase):
    def setUp(self) -> None:
        self.renderer = MarkdownReportRenderer(clock=_StubClock())

    def test_protocol_compliance_and_escaping(self) -> None:
        self.assertIsInstance(self.renderer, ReportRenderer)
        run = _make_run()
        plan = self.renderer.render_plan(run)
        cases = self.renderer.render_test_cases(run)
        matrix = self.renderer.render_loop_matrix(run)
        checklist = self.renderer.render_gate_checklist(run)
        report = self.renderer.render_final_report(run)
        self.assertIn(r"订单退款\|多行<br>任务", plan)
        self.assertIn(r"余额\|100<br>元", cases)
        self.assertIn(r"ok\|line1<br>line2", cases)
        self.assertIn("`LOOP-01-S1`", matrix)
        self.assertIn(NO_WAIVER_TEXT, checklist)
        for sec in REPORT_SECTIONS:
            self.assertIn(f"## {sec}", report)
        for doc in (plan, cases, matrix, checklist, report):
            self.assertNotIn("TODO", doc)
            self.assertNotIn("TBD", doc)

    def test_single_layer_e2e_no_outputs(self) -> None:
        run = _make_run(e2e_hit=False)
        cases = self.renderer.render_test_cases(run)
        matrix = self.renderer.render_loop_matrix(run)
        checklist = self.renderer.render_gate_checklist(run)
        report = self.renderer.render_final_report(run)
        self.assertIn(SINGLE_LAYER_LOOP_NA_TEXT, cases)
        self.assertIn(SINGLE_LAYER_TABLE2_NA_STATUS, matrix)
        self.assertIn(GATE03_SINGLE_LAYER_EVIDENCE, checklist)
        self.assertIn(SINGLE_LAYER_TABLE2_NA_STATUS, report)

    def test_waiver_and_blocked_verdicts_keep_five_sections(self) -> None:
        waived_run = _make_run(verdict=OverallVerdict.APPROVED_WITH_WAIVER, with_waiver=True)
        waived_report = self.renderer.render_final_report(waived_run)
        for sec in REPORT_SECTIONS:
            self.assertIn(f"## {sec}", waived_report)
        self.assertIn("APPROVED WITH WAIVER", waived_report)
        self.assertIn("GATE-09", waived_report)
        self.assertIn("保留排查记录", waived_report)

        blocked_run = _make_run(verdict=OverallVerdict.BLOCKED_REJECTED, blocked=True)
        blocked_report = self.renderer.render_final_report(blocked_run)
        for sec in REPORT_SECTIONS:
            self.assertIn(f"## {sec}", blocked_report)
        self.assertIn("BLOCKED / REJECTED", blocked_report)
        self.assertIn("`TC-BE-001`", blocked_report)
        self.assertIn("解除 TC-BE-001 环境阻塞", blocked_report)
        self.assertIn("补齐依赖后重跑 TC-BE-001", blocked_report)

    def test_render_audit_report_accept_and_reject(self) -> None:
        auditor = SkillAuditorService(clock=_StubClock())
        ok_report = auditor.audit(REPO_ROOT)
        rendered_ok = self.renderer.render_audit_report(ok_report)
        self.assertIn("### 独立评审汇总结论", rendered_ok)
        self.assertIn("ACCEPT", rendered_ok)
        self.assertNotIn("发现缺陷与返工分派清单", rendered_ok)
        bad_report = ok_report.__class__(**{**ok_report.__dict__, "verdict": AuditVerdict.REJECT_BLOCKING})
        rendered_bad = self.renderer.render_audit_report(bad_report)
        self.assertIn("发现缺陷与返工分派清单", rendered_bad)


class TestSkillAuditorService(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_root = Path(self.tmp.name)
        self.auditor = SkillAuditorService(clock=_StubClock())

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _clone_repo(self, name: str) -> Path:
        dst = self.tmp_root / name
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "README.md", dst / "README.md")
        shutil.copytree(REAL_SKILL_DIR, dst / SKILL_REL_DIR)
        return dst

    def _failed_ids(self, repo: Path) -> set[str]:
        report = self.auditor.audit(repo)
        return {c.check_id for c in report.checks if not c.passed}

    def test_live_workspace_passes_all_checks(self) -> None:
        report = self.auditor.audit(REPO_ROOT)
        self.assertEqual(report.verdict, AuditVerdict.ACCEPT, [c for c in report.checks if not c.passed])
        self.assertEqual(report.critical_passed, EXPECTED_CRITICAL_RUB_COUNT)
        self.assertEqual(report.standard_passed, EXPECTED_STANDARD_RUB_COUNT)
        self.assertEqual(report.metrics["sm_dimension_count"], EXPECTED_SM_DIMENSION_COUNT)
        for key in ("broken_links", "escaped_links", "over_limit_files", "placeholder_hits", "extra_temp_files", "orphan_changes", "open_loop_breakpoints"):
            self.assertEqual(report.metrics[key], 0, key)

    def test_catches_negative_defects(self) -> None:
        # Broken link & escaped ../ link
        r1 = self._clone_repo("r1")
        sm_md = r1 / SKILL_REL_DIR / "SKILL.md"
        sm_md.write_text(sm_md.read_text("utf-8") + "\n[bad](references/nope.md) [esc](../../README.md)\n", "utf-8")
        self.assertIn("RUB-04", self._failed_ids(r1))

        # Placeholder in template and non-exempt line of review-rubric.md
        r2 = self._clone_repo("r2")
        rub = r2 / SKILL_REL_DIR / "evals/review-rubric.md"
        rub.write_text(rub.read_text("utf-8") + "\n普通正文包含 TODO 占位\n", "utf-8")
        tpl2 = r2 / SKILL_REL_DIR / "templates/test-case-spec.md"
        tpl2.write_text(tpl2.read_text("utf-8") + "\n待补充说明\n", "utf-8")
        self.assertIn("RUB-10", self._failed_ids(r2))

        # Tech-stack neutrality (C# and python3.13)
        r3 = self._clone_repo("r3")
        be = r3 / SKILL_REL_DIR / "references/scenario-matrix-backend.md"
        be.write_text(be.read_text("utf-8") + "\n示例绑定 C# 与 python3.13\n", "utf-8")
        self.assertIn("RUB-08", self._failed_ids(r3))

        # Missing SM-* row
        r4 = self._clone_repo("r4")
        be4 = r4 / SKILL_REL_DIR / "references/scenario-matrix-backend.md"
        be4.write_text("\n".join(ln for ln in be4.read_text("utf-8").splitlines() if "| `SM-BE-10` |" not in ln) + "\n", "utf-8")
        self.assertIn("RUB-19", self._failed_ids(r4))

        # LOOP mismatch (incl. single-layer N/A TC in Table 2) & GATE-02 SM count mismatch
        r5 = self._clone_repo("r5")
        ex1 = r5 / SKILL_REL_DIR / "examples/01-order-refund-backend-api-data.md"
        txt5 = ex1.read_text("utf-8").replace("覆盖 20 项 SM-*", "覆盖 19 项 SM-*").replace("`TC-API-001`, `TC-E2E-001`", "`TC-API-001`, `TC-BE-001`, `TC-E2E-001`")
        ex1.write_text(txt5, "utf-8")
        fails5 = self._failed_ids(r5)
        self.assertIn("RUB-28", fails5)
        self.assertIn("RUB-29", fails5)

        # Line cap >= 480 & extra temp file
        r6 = self._clone_repo("r6")
        (r6 / SKILL_REL_DIR / "extra.tmp").write_text("junk", "utf-8")
        plan6 = r6 / SKILL_REL_DIR / "templates/test-orchestration-plan.md"
        plan6.write_text(plan6.read_text("utf-8") + ("\n说明行" * 420), "utf-8")
        fails6 = self._failed_ids(r6)
        self.assertIn("RUB-01", fails6)
        self.assertIn("RUB-03", fails6)

        # Bad YAML frontmatter
        r7 = self._clone_repo("r7")
        sm7 = r7 / SKILL_REL_DIR / "SKILL.md"
        sm7.write_text(sm7.read_text("utf-8").replace("name: test-closure-orchestrator", "name: wrong-name"), "utf-8")
        self.assertIn("RUB-02", self._failed_ids(r7))


class TestSkillInstallerService(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_dry_run_and_clean_install_scopes(self) -> None:
        fake_home = self.root / "home"
        proj_root = self.root / "proj"
        installer = SkillInstallerService(home_dir=fake_home)

        dry = installer.execute_install(REAL_SKILL_DIR, scope=InstallScope.PROJECT, project_root=proj_root, dry_run=True)
        self.assertTrue(dry.dry_run)
        self.assertEqual(dry.file_count, len(REQUIRED_SKILL_INTERNAL_FILES))
        self.assertFalse(Path(dry.target_dir).exists())

        res_proj = installer.execute_install(REAL_SKILL_DIR, scope="project", project_root=proj_root, dry_run=False)
        self.assertFalse(res_proj.dry_run)
        installer.verify_manifest(REAL_SKILL_DIR, Path(res_proj.target_dir))

        res_global = installer.execute_install(REAL_SKILL_DIR, scope="global", dry_run=False)
        self.assertEqual(res_global.scope, InstallScope.USER)
        self.assertTrue(Path(res_global.target_dir).is_relative_to(fake_home))
        installer.verify_manifest(REAL_SKILL_DIR, Path(res_global.target_dir))

    def test_conflict_force_overwrite_and_rollback(self) -> None:
        proj = self.root / "proj2"
        installer = SkillInstallerService(home_dir=self.root / "home2")
        target = Path(installer.execute_install(REAL_SKILL_DIR, project_root=proj).target_dir)

        with self.assertRaises(InstallError):
            installer.execute_install(REAL_SKILL_DIR, project_root=proj, force=False)

        sentinel = target / "stale.txt"
        sentinel.write_text("old-data", "utf-8")
        installer.execute_install(REAL_SKILL_DIR, project_root=proj, force=True)
        self.assertFalse(sentinel.exists())
        leftovers = [p.name for p in target.parent.iterdir() if p != target]
        self.assertEqual(leftovers, [])

        # Rollback on simulated mid-copy failure preserves existing SKILL.md
        (target / "SKILL.md").write_text("preserved-original", "utf-8")
        calls = {"n": 0}

        def failing_copy(src: Path, dst: Path) -> None:
            calls["n"] += 1
            if calls["n"] == 3:
                raise OSError("disk full")
            shutil.copy2(src, dst)

        failing_installer = SkillInstallerService(home_dir=self.root / "home2", copy_fn=failing_copy)
        with self.assertLogs("tco.services.installer", level="WARNING"):
            with self.assertRaises(InstallError):
                failing_installer.execute_install(REAL_SKILL_DIR, project_root=proj, force=True)
        self.assertEqual((target / "SKILL.md").read_text("utf-8"), "preserved-original")
        self.assertEqual([p.name for p in target.parent.iterdir() if p != target], [])

    def test_path_security_and_manifest_tamper_detection(self) -> None:
        installer = SkillInstallerService(home_dir=self.root / "home3")
        with self.assertRaises(PathSecurityError):
            installer.plan_install(REAL_SKILL_DIR, destination=Path("../escape"), project_root=self.root / "p")
        with self.assertRaises(PathSecurityError):
            installer.plan_install(REAL_SKILL_DIR, destination=REAL_SKILL_DIR / "sub")
        with self.assertRaises(PathSecurityError):
            installer.plan_install(REAL_SKILL_DIR, destination=self.root / "foo:stream")
        with self.assertRaises(PathSecurityError):
            installer.plan_install(REAL_SKILL_DIR, destination=Path("rel:stream"), project_root=self.root / "p")

        dest = self.root / "custom_dest"
        installer.execute_install(REAL_SKILL_DIR, destination=dest)
        (dest / "SKILL.md").write_text("tampered", "utf-8")
        with self.assertRaises(InstallError):
            installer.verify_manifest(REAL_SKILL_DIR, dest)


if __name__ == "__main__":
    unittest.main()
