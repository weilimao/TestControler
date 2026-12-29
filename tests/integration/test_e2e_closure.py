"""Real end-to-end closure tests wiring `tco.infra` + `tco.services` (no fakes)."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tco.core.constants import (
    GATE03_SINGLE_LAYER_EVIDENCE,
    REPORT_SECTIONS,
    SINGLE_LAYER_LOOP_NA_TEXT,
    SINGLE_LAYER_TABLE2_NA_STATUS,
    SKILL_REL_DIR,
    TD_IDS,
    CaseStatus,
    ChangeType,
    GateStatus,
    Layer,
    LoopClosureStatus,
    OverallVerdict,
    RunPhase,
    ScenarioCategory,
    TeardownStatus,
    WaiverFlag,
)
from tco.core.errors import GateBlockedError, UnsafeCommandError
from tco.core.models import ChangeItem, LocalTestScope, LoopNode, TestCase
from tco.infra.artifact_store import FileArtifactStore
from tco.infra.clock import SystemClock
from tco.infra.git_inspector import GitChangeInspector
from tco.infra.matrix_loader import MarkdownMatrixRepository
from tco.infra.subprocess_executor import SubprocessCommandExecutor
from tco.services.case_runner import CaseRunnerService
from tco.services.gate_evaluator import GateEvaluatorService
from tco.services.markdown_renderer import MarkdownReportRenderer
from tco.services.run_planner import RunPlannerService
from tco.services.scenario_orchestrator import ScenarioOrchestratorService

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SKILL_ROOT = _REPO_ROOT / SKILL_REL_DIR
_PASS_BP = {
    "输入源": "已核验：输入契约完整",
    "状态回写": "已核验：持久化回写一致",
    "下游感知": "已核验：下游读取断言通过",
    "清理": "已核验：临时资源物理删除",
}


def _git(cwd: Path, *args: str) -> None:
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {proc.stderr}")


def _init_git_repo(workspace: Path, files: dict[str, str]) -> None:
    workspace.mkdir(parents=True, exist_ok=True)
    _git(workspace, "init")
    _git(workspace, "config", "user.email", "tco-test@example.invalid")
    _git(workspace, "config", "user.name", "TCO Test")
    for rel, content in files.items():
        path = workspace / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    _git(workspace, "add", ".")
    _git(workspace, "commit", "-m", "baseline")


def _mark_all_td_pass_or_na(evaluator: GateEvaluatorService, run_id: str, pass_ids: set[str]) -> None:
    for td_id in TD_IDS:
        if td_id in pass_ids:
            evaluator.record_teardown(
                run_id, td_id, status=TeardownStatus.PASS,
                action_description="按隔离前缀删除测试数据/临时文件",
                verification_action="复核返回 0 条且文件已移除",
            )
        else:
            evaluator.record_teardown(
                run_id, td_id, status=TeardownStatus.NA,
                action_description="", verification_action="",
                na_reason="本次局部演练不涉及该外部资源",
            )


class EndToEndClosureTests(unittest.TestCase):
    """Five full end-to-end protocol scenarios backed by real infrastructure."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tco-e2e-")
        self.root = Path(self._tmp.name)
        self.workspace = self.root / "repo"
        self.store = FileArtifactStore(self.root / ".tco")
        self.clock = SystemClock()
        self.matrix_repo = MarkdownMatrixRepository(_SKILL_ROOT)
        self.inspector = GitChangeInspector()
        self.executor = SubprocessCommandExecutor(self.workspace)
        self.renderer = MarkdownReportRenderer(clock=self.clock)
        self.planner = RunPlannerService(self.store, self.inspector, self.clock, self.matrix_repo)
        self.orchestrator = ScenarioOrchestratorService(self.matrix_repo, self.store, self.clock)
        self.runner = CaseRunnerService(self.executor, self.store, self.clock, self.inspector)
        self.evaluator = GateEvaluatorService(self.store, self.matrix_repo, self.clock)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        self.assertFalse(self.root.exists())

    def _py_cmd(self, code: str) -> list[str]:
        return [sys.executable, "-c", code]

    def _setup_multilayer_repo(self) -> None:
        _init_git_repo(self.workspace, {
            "src/service/refund.py": "def refund(amt): return amt\n",
            "src/api/refund_routes.py": "def route(): return 'v1'\n",
            "src/db/refund_repo.sql": "SELECT 1;\n",
        })
        (self.workspace / "src/service/refund.py").write_text("def refund(amt): return amt\n# edited\n", encoding="utf-8")
        (self.workspace / "src/api/refund_routes.py").write_text("def route(): return 'v2'\n", encoding="utf-8")
        (self.workspace / "src/db/refund_repo.sql").write_text("SELECT 2;\n", encoding="utf-8")

    def _plan_multilayer(self, run_id: str) -> None:
        self.planner.init_run(
            run_id=run_id, task_name="订单退款多层闭环", owner="e2e-test",
            workspace=self.workspace, acceptance_baseline="refund-v1",
            detect_changes=True, e2e_hit=True,
        )
        self.planner.register_requirement(
            run_id, req_id="REQ-01", description="退款请求落库并返回确认状态",
            acceptance_criteria="BE/API/DATA 三层与 E2E 闭环全部 PASS",
        )
        self.planner.register_change(
            run_id, chg_id="CHG-01",
            files=["src/service/refund.py", "src/api/refund_routes.py", "src/db/refund_repo.sql"],
            change_type=ChangeType.MODIFY, summary="退款逻辑、接口与持久化脚本变更",
            req_ids=("REQ-01",),
        )
        self.planner.compute_layer_decisions(run_id, e2e_hit=True)
        self.planner.set_local_scopes(
            run_id,
            [
                LocalTestScope("LOC-01", Layer.BE, "refund service", "python -c BE"),
                LocalTestScope("LOC-02", Layer.API, "refund api", "python -c API"),
                LocalTestScope("LOC-03", Layer.DATA, "refund data", "python -c DATA"),
            ],
            excluded_global_scope="全量历史回归套件",
            exclusion_reason="仅变更退款链路，局部验证足够覆盖",
        )
        self.assertEqual(self.planner.validate_phase1_ready(run_id, advance_to_phase2=True), [])

        for cid, sm_id, nid, layer, loc in (
            ("TC-BE-001", "SM-BE-01", "LOOP-01-S1", Layer.BE, "LOC-01"),
            ("TC-API-001", "SM-API-01", "LOOP-01-S2", Layer.API, "LOC-02"),
            ("TC-DATA-001", "SM-DATA-01", "LOOP-01-S3", Layer.DATA, "LOC-03"),
        ):
            self.orchestrator.upsert_test_case(run_id, TestCase(
                case_id=cid, req_ids=("REQ-01",), chg_ids=("CHG-01",), sm_id=sm_id,
                loop_nodes=(nid,), layer=layer, category=ScenarioCategory.POSITIVE,
                preconditions="临时仓库就绪", steps=f"执行 {cid}",
                expected_assertions=f"输出 {layer.value}_OK", cleanup_action="清理临时文件",
                local_scope_id=loc,
            ))
            self.orchestrator.upsert_loop_node(run_id, LoopNode(
                node_id=nid, loop_id="LOOP-01", loop_name="退款正向闭环",
                action_and_transition=f"{layer.value} 节点验证", case_ids=(cid,),
                breakpoints=dict(_PASS_BP), closure_status=LoopClosureStatus.NA,
            ))
        self.orchestrator.advance_to_phase3(run_id)
        self.orchestrator.finalize_phase3(run_id)

    def test_01_multilayer_happy_path_approved(self) -> None:
        self._setup_multilayer_repo()
        run_id = "e2e-happy"
        self._plan_multilayer(run_id)
        self.assertEqual(self.runner.execute_case(run_id, "TC-BE-001", self._py_cmd("print('BE_OK')"), expected_substrings=("BE_OK",)).status, CaseStatus.PASS)
        self.assertEqual(self.runner.execute_case(run_id, "TC-API-001", self._py_cmd("print('API_OK')"), expected_substrings=("API_OK",)).status, CaseStatus.PASS)
        self.assertEqual(self.runner.execute_case(run_id, "TC-DATA-001", self._py_cmd("print('DATA_OK')"), expected_substrings=("DATA_OK",)).status, CaseStatus.PASS)
        self.runner.sync_loop_node_statuses(run_id)
        _mark_all_td_pass_or_na(self.evaluator, run_id, {"TD-01", "TD-03"})

        summary = self.evaluator.evaluate_gates(run_id, signed_off_by="e2e-test", strict_raise=True)
        self.assertEqual(summary.overall_verdict, OverallVerdict.APPROVED)
        self.assertTrue(all(g.status == GateStatus.PASS for g in summary.gate_results))
        run = self.store.load_run(run_id)
        report = self.renderer.render_final_report(run)
        for sec in REPORT_SECTIONS:
            self.assertIn(sec, report)

    def test_02_fail_drift_loopback_expands_layer_and_approves(self) -> None:
        _init_git_repo(self.workspace, {"src/service/calc.py": "def calc(): return 1\n"})
        (self.workspace / "src/service/calc.py").write_text("def calc(): return 2\n", encoding="utf-8")
        run_id = "e2e-loopback"
        self.planner.init_run(
            run_id=run_id, task_name="单层计算修复回退扩层", owner="e2e-test",
            workspace=self.workspace, acceptance_baseline="calc-v1",
            detect_changes=True, e2e_hit=False,
        )
        self.planner.register_requirement(run_id, req_id="REQ-01", description="修正计算返回值", acceptance_criteria="计算正确")
        self.planner.register_change(run_id, chg_id="CHG-01", files=["src/service/calc.py"], change_type=ChangeType.FIX, summary="修复计算", req_ids=("REQ-01",))
        self.planner.compute_layer_decisions(run_id, e2e_hit=False)
        self.planner.set_local_scopes(run_id, [LocalTestScope("LOC-01", Layer.BE, "calc", "python -c BE")], excluded_global_scope="全量套件", exclusion_reason="初始仅改单文件")
        self.planner.validate_phase1_ready(run_id, advance_to_phase2=True)
        self.orchestrator.upsert_test_case(run_id, TestCase(
            case_id="TC-BE-001", req_ids=("REQ-01",), chg_ids=("CHG-01",), sm_id="SM-BE-01",
            loop_nodes=(SINGLE_LAYER_LOOP_NA_TEXT,), layer=Layer.BE, category=ScenarioCategory.POSITIVE,
            preconditions="就绪", steps="校验返回", expected_assertions="BE_OK", cleanup_action="无残留", local_scope_id="LOC-01",
        ))
        self.orchestrator.advance_to_phase3(run_id)
        self.orchestrator.finalize_phase3(run_id)

        fail_out = self.runner.execute_case(run_id, "TC-BE-001", self._py_cmd("import sys; sys.exit(1)"))
        self.assertEqual(fail_out.status, CaseStatus.FAIL)

        # Modify an out-of-scope DATA file and verify real Git drift detection.
        extra_sql = self.workspace / "src/db/calc_patch.sql"
        extra_sql.parent.mkdir(parents=True, exist_ok=True)
        extra_sql.write_text("UPDATE calc SET v = 2;\n", encoding="utf-8")
        drift = self.runner.check_scope_drift(run_id)
        self.assertTrue(drift.has_drift)
        self.assertIn("src/db/calc_patch.sql", drift.added_files)

        event = self.orchestrator.record_loopback(
            run_id, trigger_case_id="TC-BE-001",
            expanded_change_description="修复涉及 SQL 脚本，需扩层至 DATA/E2E",
            added_changes=[ChangeItem("CHG-02", ("src/db/calc_patch.sql",), ChangeType.FIX, "补充数据修正脚本", req_ids=("REQ-01",))],
            added_layer_hits={Layer.DATA: "新增 SQL 变更", Layer.E2E: "BE+DATA 跨层闭环"},
            recomputed_sm_ids=("SM-DATA-01",),
            target_phase=RunPhase.PHASE_1,
        )
        self.assertIn(Layer.DATA, event.expanded_layers)
        self.assertIn(Layer.E2E, event.expanded_layers)
        self.planner.validate_phase1_ready(run_id, advance_to_phase2=True)
        self.orchestrator.upsert_test_case(run_id, TestCase(
            case_id="TC-BE-001", req_ids=("REQ-01",), chg_ids=("CHG-01",), sm_id="SM-BE-01",
            loop_nodes=("LOOP-01-S1",), layer=Layer.BE, category=ScenarioCategory.POSITIVE,
            preconditions="就绪", steps="重跑 BE", expected_assertions="BE_OK", cleanup_action="无残留", local_scope_id="LOC-01",
        ))
        self.orchestrator.upsert_test_case(run_id, TestCase(
            case_id="TC-DATA-001", req_ids=("REQ-01",), chg_ids=("CHG-02",), sm_id="SM-DATA-01",
            loop_nodes=("LOOP-01-S2",), layer=Layer.DATA, category=ScenarioCategory.POSITIVE,
            preconditions="就绪", steps="验证 SQL", expected_assertions="DATA_OK", cleanup_action="无残留",
        ))
        self.orchestrator.upsert_loop_node(run_id, LoopNode("LOOP-01-S1", "LOOP-01", "计算与落库闭环", "BE 校验", ("TC-BE-001",), dict(_PASS_BP)))
        self.orchestrator.upsert_loop_node(run_id, LoopNode("LOOP-01-S2", "LOOP-01", "计算与落库闭环", "DATA 校验", ("TC-DATA-001",), dict(_PASS_BP)))
        self.orchestrator.advance_to_phase3(run_id)
        self.orchestrator.finalize_phase3(run_id)

        self.assertEqual(self.runner.execute_case(run_id, "TC-BE-001", self._py_cmd("print('BE_OK')"), expected_substrings=("BE_OK",)).status, CaseStatus.PASS)
        self.assertEqual(self.runner.execute_case(run_id, "TC-DATA-001", self._py_cmd("print('DATA_OK')"), expected_substrings=("DATA_OK",)).status, CaseStatus.PASS)
        self.runner.sync_loop_node_statuses(run_id)
        self.orchestrator.update_loopback_result(run_id, event.round_no, "复测全部 PASS")
        _mark_all_td_pass_or_na(self.evaluator, run_id, {"TD-01"})

        summary = self.evaluator.evaluate_gates(run_id, strict_raise=True)
        self.assertEqual(summary.overall_verdict, OverallVerdict.APPROVED)

    def test_03_single_layer_e2e_no_bugfix_approved(self) -> None:
        _init_git_repo(self.workspace, {"src/service/parser.py": "def parse(s): return s\n"})
        (self.workspace / "src/service/parser.py").write_text("def parse(s): return s.strip()\n", encoding="utf-8")
        run_id = "e2e-single-layer"
        self.planner.init_run(run_id=run_id, task_name="单层空白符 bugfix", owner="e2e-test", workspace=self.workspace, acceptance_baseline="parse-v1", e2e_hit=False)
        self.planner.register_requirement(run_id, req_id="REQ-01", description="去除输入首尾空白", acceptance_criteria="单层用例 PASS")
        self.planner.register_change(run_id, chg_id="CHG-01", files=["src/service/parser.py"], change_type=ChangeType.FIX, summary="strip 输入", req_ids=("REQ-01",))
        self.planner.compute_layer_decisions(run_id, e2e_hit=False)
        self.planner.set_local_scopes(run_id, [LocalTestScope("LOC-01", Layer.BE, "parser", "python -c strip")], excluded_global_scope="全量套件", exclusion_reason="仅单文件内部纯函数修复")
        self.planner.validate_phase1_ready(run_id, advance_to_phase2=True)
        self.orchestrator.upsert_test_case(run_id, TestCase(
            case_id="TC-BE-001", req_ids=("REQ-01",), chg_ids=("CHG-01",), sm_id="SM-BE-02",
            loop_nodes=(SINGLE_LAYER_LOOP_NA_TEXT,), layer=Layer.BE, category=ScenarioCategory.BOUNDARY,
            preconditions="无外部依赖", steps="验证 strip 边界", expected_assertions="STRIP_OK", cleanup_action="无写入产物", local_scope_id="LOC-01",
        ))
        self.orchestrator.advance_to_phase3(run_id)
        self.orchestrator.finalize_phase3(run_id)
        self.assertEqual(self.runner.execute_case(run_id, "TC-BE-001", self._py_cmd("assert ' a '.strip() == 'a'; print('STRIP_OK')"), expected_substrings=("STRIP_OK",)).status, CaseStatus.PASS)
        _mark_all_td_pass_or_na(self.evaluator, run_id, set())

        summary = self.evaluator.evaluate_gates(run_id, strict_raise=True)
        self.assertEqual(summary.overall_verdict, OverallVerdict.APPROVED)
        g03 = next(g for g in summary.gate_results if g.gate_id == "GATE-03")
        self.assertEqual(g03.status, GateStatus.PASS)
        self.assertIn(GATE03_SINGLE_LAYER_EVIDENCE, g03.evidence_summary)
        loop_md = self.renderer.render_loop_matrix(self.store.load_run(run_id))
        self.assertIn(SINGLE_LAYER_TABLE2_NA_STATUS, loop_md)

    def test_04_blocked_and_uncleaned_td01_then_cascading_waiver(self) -> None:
        self._setup_multilayer_repo()
        run_id = "e2e-waiver"
        self._plan_multilayer(run_id)
        self.assertEqual(self.runner.execute_case(run_id, "TC-BE-001", self._py_cmd("print('BE_OK')"), expected_substrings=("BE_OK",)).status, CaseStatus.PASS)
        self.assertEqual(self.runner.execute_case(run_id, "TC-API-001", self._py_cmd("print('API_OK')"), expected_substrings=("API_OK",)).status, CaseStatus.PASS)
        self.runner.mark_case_blocked(run_id, "TC-DATA-001", reason="测试数据库沙箱不可达")
        self.runner.sync_loop_node_statuses(run_id)
        _mark_all_td_pass_or_na(self.evaluator, run_id, set())
        self.evaluator.record_teardown(run_id, "TD-01", status=TeardownStatus.BLOCKED, action_description="待清理测试记录", verification_action="无法连接数据库复核")

        with self.assertRaises(GateBlockedError):
            self.evaluator.evaluate_gates(run_id, strict_raise=True)
        blocked_summary = self.evaluator.evaluate_gates(run_id, strict_raise=False)
        self.assertEqual(blocked_summary.overall_verdict, OverallVerdict.BLOCKED_REJECTED)
        self.assertIn("TC-DATA-001", blocked_summary.blocking_case_ids)
        self.assertIn("TD-01", blocked_summary.blocking_td_ids)
        blocked_report = self.renderer.render_final_report(self.store.load_run(run_id))
        for sec in REPORT_SECTIONS:
            self.assertIn(sec, blocked_report)

        self.evaluator.register_waiver(
            run_id, target_id="TC-DATA-001", reason="沙箱维护",
            impact_scope="仅影响数据层联调验证", approved_by="release-owner",
            source_instruction="user-chat-2026-12-29", residual_risk="待沙箱恢复后补测",
        )
        self.evaluator.register_waiver(
            run_id, target_id="TD-01", reason="按用户要求暂留记录供排查",
            impact_scope="仅隔离前缀记录", approved_by="release-owner",
            source_instruction="user-chat-2026-12-29", residual_risk="排查完毕后需物理删除",
        )
        waived_summary = self.evaluator.evaluate_gates(run_id, strict_raise=True)
        self.assertEqual(waived_summary.overall_verdict, OverallVerdict.APPROVED_WITH_WAIVER)
        gate_map = {g.gate_id: g.status for g in waived_summary.gate_results}
        for gid in ("GATE-03", "GATE-05", "GATE-06", "GATE-09"):
            self.assertEqual(gate_map[gid], GateStatus.WAIVED)
        td01 = next(item for item in self.store.load_run(run_id).teardown_items if item.td_id == "TD-01")
        self.assertEqual(td01.waiver_flag, WaiverFlag.USER_WAIVED)

    def test_05_global_command_rejected_with_unsafe_command_error(self) -> None:
        self._setup_multilayer_repo()
        run_id = "e2e-unsafe-cmd"
        self._plan_multilayer(run_id)
        for bad_cmd in (
            ["pytest"],
            ["go", "test", "./..."],
            ["powershell", "-c", "pytest"],
            ["python", "-m", "unittest", "discover"],
        ):
            with self.assertRaises(UnsafeCommandError):
                self.runner.execute_case(run_id, "TC-BE-001", bad_cmd)
            tc = next(item for item in self.store.load_run(run_id).test_cases if item.case_id == "TC-BE-001")
            self.assertEqual(tc.status, CaseStatus.BLOCKED)


if __name__ == "__main__":
    unittest.main()
