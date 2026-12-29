"""Targeted unit tests for the 5-phase workflow services using in-memory fakes."""

from __future__ import annotations

import unittest
from collections.abc import Mapping, Sequence
from pathlib import Path

from tco.core.constants import (
    BREAKPOINT_DIMENSIONS, GATE03_SINGLE_LAYER_EVIDENCE, SINGLE_LAYER_LOOP_NA_TEXT, TD_IDS,
    CaseStatus, ChangeType, GateStatus, Layer, LoopClosureStatus, OverallVerdict,
    RunPhase, ScenarioCategory, TeardownStatus, WaiverFlag,
)
from tco.core.errors import GateBlockedError, RunStateError, UnsafeCommandError, ValidationError
from tco.core.models import (
    ChangeItem, ClosureRun, CommandResult, LocalTestScope, LoopNode, ScenarioDimension, TestCase,
)
from tco.services.case_runner import CaseRunnerService
from tco.services.gate_evaluator import GateEvaluatorService
from tco.services.run_planner import RunPlannerService
from tco.services.scenario_orchestrator import ScenarioOrchestratorService


class FakeClock:
    def now_iso(self) -> str:
        return "2026-12-29T09:00:00Z"

    def today(self) -> str:
        return "2026-12-29"

    def timestamp_label(self) -> str:
        return "2026-12-29 09:00"


class FakeArtifactStore:
    def __init__(self) -> None:
        self.runs: dict[str, ClosureRun] = {}
        self.texts: dict[str, str] = {}

    def run_dir(self, run_id: str) -> Path:
        return Path(f".tco/runs/{run_id}")

    def run_exists(self, run_id: str) -> bool:
        return run_id in self.runs

    def save_run(self, run: ClosureRun) -> Path:
        self.runs[run.run_id] = ClosureRun.from_dict(run.to_dict())
        return self.run_dir(run.run_id) / "run.json"

    def load_run(self, run_id: str) -> ClosureRun:
        if run_id not in self.runs:
            raise RunStateError(f"Run '{run_id}' not found")
        return ClosureRun.from_dict(self.runs[run_id].to_dict())

    def list_runs(self) -> tuple[str, ...]:
        return tuple(sorted(self.runs))

    def write_text(self, relative_path: str, content: str) -> Path:
        self.texts[relative_path] = content
        return Path(relative_path)

    def read_text(self, relative_path: str) -> str:
        return self.texts[relative_path]

    def delete_run(self, run_id: str) -> None:
        self.runs.pop(run_id, None)


class FakeChangeInspector:
    def __init__(self, *, is_repo: bool = True, branch: str = "feat/demo", files: tuple[str, ...] = ()) -> None:
        self._is_repo = is_repo
        self._branch = branch
        self.files = files

    def is_repository(self, workspace: Path) -> bool:
        return self._is_repo

    def current_branch(self, workspace: Path) -> str | None:
        return self._branch if self._is_repo else None

    def detect_changed_files(self, workspace: Path, base_ref: str | None = None) -> tuple[str, ...]:
        return self.files if self._is_repo else ()


class FakeMatrixRepo:
    def __init__(self) -> None:
        self._data: dict[Layer, tuple[ScenarioDimension, ...]] = {
            layer: (
                ScenarioDimension(f"SM-{layer}-01", layer, f"{layer} 正向主路径", "主流程", "状态正确", "忽略边界"),
                ScenarioDimension(f"SM-{layer}-02", layer, f"{layer} 异常回滚", "异常分支", "无脏写", "忽略异常"),
            )
            for layer in Layer
        }

    def matrix_path(self, layer: Layer | str) -> Path:
        return Path(f"references/scenario-matrix-{str(layer).lower()}.md")

    def load_layer(self, layer: Layer | str) -> tuple[ScenarioDimension, ...]:
        return self._data[Layer(str(layer))]

    def load_all(self) -> dict[str, tuple[ScenarioDimension, ...]]:
        return {str(layer): dims for layer, dims in self._data.items()}

    def get_dimension(self, sm_id: str) -> ScenarioDimension | None:
        for dims in self._data.values():
            for dim in dims:
                if dim.sm_id == sm_id:
                    return dim
        return None


class FakeCommandExecutor:
    def __init__(self, responses: Mapping[str, CommandResult | Exception] | None = None) -> None:
        self.responses = dict(responses or {})
        self.calls: list[tuple[str, ...]] = []

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        timeout_seconds: int = 120,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        key = " ".join(argv)
        self.calls.append(tuple(argv))
        outcome = self.responses.get(key)
        if isinstance(outcome, Exception):
            raise outcome
        if outcome is not None:
            return outcome
        return CommandResult(tuple(argv), 0, "ok", "", 15, False)


def _ok_breakpoints() -> dict[str, str]:
    return {dim: f"{dim}正常" for dim in BREAKPOINT_DIMENSIONS}


def _make_tc(
    case_id: str, layer: Layer, sm_id: str, *,
    req_ids: tuple[str, ...] = ("REQ-01",), chg_ids: tuple[str, ...] = ("CHG-01",),
    loop_nodes: tuple[str, ...] = (SINGLE_LAYER_LOOP_NA_TEXT,),
) -> TestCase:
    return TestCase(
        case_id, req_ids, chg_ids, sm_id, loop_nodes, layer, ScenarioCategory.POSITIVE,
        "isolated env", "run targeted case", "exit 0 and expected output", "delete prefix rows",
    )


def _mark_all_td_clean(gates: GateEvaluatorService, run_id: str, *, na_td: str = "TD-08") -> None:
    for td_id in TD_IDS:
        if td_id == na_td:
            gates.record_teardown(run_id, td_id, status=TeardownStatus.NA, action_description="", verification_action="", na_reason="本次变更未调用外部第三方沙箱")
        else:
            gates.record_teardown(run_id, td_id, status=TeardownStatus.PASS, action_description="按隔离前缀完成清理", verification_action="精确查询返回 0 条")


class WorkflowServicesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock, self.store, self.matrix = FakeClock(), FakeArtifactStore(), FakeMatrixRepo()
        self.inspector = FakeChangeInspector(files=("src/service/order.py", "src/api/order.py"))
        self.executor = FakeCommandExecutor()
        self.planner = RunPlannerService(self.store, self.inspector, self.clock, self.matrix)
        self.orch = ScenarioOrchestratorService(self.matrix, self.store, self.clock)
        self.runner = CaseRunnerService(self.executor, self.store, self.clock, self.inspector)
        self.gates = GateEvaluatorService(self.store, self.matrix, self.clock)

    def _prepare_e2e_run(self, run_id: str = "r1") -> None:
        run = self.planner.init_run(run_id=run_id, task_name="Order flow", owner="qa", workspace=Path("."), acceptance_baseline="v1", e2e_hit=True)
        self.assertEqual((run.isolation_prefix, len(run.teardown_items), len(run.gate_results)), (f"tco-{run_id}-", 8, 10))
        self.planner.register_requirement(run_id, req_id="REQ-01", description="Create order", acceptance_criteria="status=CREATED")
        self.planner.register_change(run_id, chg_id="CHG-01", files=("src/service/order.py", "src/api/order.py"), change_type=ChangeType.ADD, summary="Add order", req_ids=("REQ-01",))
        self.planner.compute_layer_decisions(run_id, e2e_hit=True)
        self.planner.set_local_scopes(run_id, (LocalTestScope("LOC-01", Layer.BE, "order_service", "run order unit"),), excluded_global_scope="full suite", exclusion_reason="targeted change only")
        self.planner.validate_phase1_ready(run_id, advance_to_phase2=True)
        self.orch.upsert_test_case(run_id, _make_tc("TC-BE-001", Layer.BE, "SM-BE-01", loop_nodes=("LOOP-01-S1",)))
        self.orch.upsert_test_case(run_id, _make_tc("TC-API-001", Layer.API, "SM-API-01", loop_nodes=("LOOP-01-S1",)))
        self.orch.upsert_loop_node(run_id, LoopNode("LOOP-01-S1", "LOOP-01", "订单主链路", "发起并落库", ("TC-BE-001", "TC-API-001"), _ok_breakpoints()))
        self.orch.advance_to_phase3(run_id)
        self.orch.finalize_phase3(run_id)

    def test_happy_path_full_five_phase_approved(self) -> None:
        self._prepare_e2e_run("happy")
        outcomes = self.runner.execute_cases(
            "happy",
            {"TC-BE-001": ("unit-be",), "TC-API-001": ("unit-api",)},
            expected_substrings={"TC-BE-001": ("ok",)},
        )
        self.assertTrue(all(o.status == CaseStatus.PASS and len(o.output_sha256) == 64 for o in outcomes))
        self.runner.sync_loop_node_statuses("happy")
        _mark_all_td_clean(self.gates, "happy")
        summary = self.gates.evaluate_gates("happy", strict_raise=True)
        self.assertEqual(summary.overall_verdict, OverallVerdict.APPROVED)
        self.assertTrue(all(g.status == GateStatus.PASS for g in summary.gate_results))
        self.assertEqual(self.store.load_run("happy").phase, RunPhase.PHASE_5)

    def test_single_layer_e2e_no_exception_mode(self) -> None:
        run_id = "single"
        self.planner.init_run(
            run_id=run_id, task_name="Pure BE fix", owner="dev", workspace=Path("."),
            acceptance_baseline="v1", changed_files=("src/service/calc.py",), e2e_hit=False,
        )
        self.planner.register_requirement(run_id, req_id="REQ-01", description="Fix rounding", acceptance_criteria="exact")
        self.planner.register_change(
            run_id, chg_id="CHG-01", files=("src/service/calc.py",),
            change_type=ChangeType.FIX, summary="Fix calc", req_ids=("REQ-01",),
        )
        decisions = self.planner.compute_layer_decisions(run_id, e2e_hit=False)
        self.planner.set_layer_decisions(run_id, decisions, single_layer_only=True)
        self.planner.set_local_scopes(
            run_id, (LocalTestScope("LOC-01", Layer.BE, "calc", "unit-calc"),),
            excluded_global_scope="full suite", exclusion_reason="single-layer fix",
        )
        self.planner.validate_phase1_ready(run_id, advance_to_phase2=True)
        with self.assertRaises(ValidationError):
            self.orch.upsert_loop_node(
                run_id, LoopNode("LOOP-01-S1", "LOOP-01", "fake", "forbidden", (), _ok_breakpoints())
            )
        self.orch.upsert_test_case(run_id, _make_tc("TC-BE-001", Layer.BE, "SM-BE-01"))
        self.orch.advance_to_phase3(run_id)
        self.assertTrue(self.orch.check_traceability(run_id).is_clean)
        self.orch.finalize_phase3(run_id)
        self.runner.execute_case(run_id, "TC-BE-001", ("unit-calc",))
        _mark_all_td_clean(self.gates, run_id)
        summary = self.gates.evaluate_gates(run_id)
        gate03 = next(g for g in summary.gate_results if g.gate_id == "GATE-03")
        self.assertEqual(gate03.status, GateStatus.PASS)
        self.assertEqual(gate03.evidence_summary, GATE03_SINGLE_LAYER_EVIDENCE)
        self.assertEqual(summary.overall_verdict, OverallVerdict.APPROVED)

    def test_fail_and_phase4_loopback_expands_layer(self) -> None:
        run_id = "loopback"
        self.planner.init_run(run_id=run_id, task_name="BE fix", owner="dev", workspace=Path("."), acceptance_baseline="v1", changed_files=("src/service/pay.py",), e2e_hit=False)
        self.planner.register_requirement(run_id, req_id="REQ-01", description="Pay", acceptance_criteria="ok")
        self.planner.register_change(run_id, chg_id="CHG-01", files=("src/service/pay.py",), change_type=ChangeType.FIX, summary="Fix pay", req_ids=("REQ-01",))
        self.planner.compute_layer_decisions(run_id, e2e_hit=False)
        self.planner.set_local_scopes(run_id, (LocalTestScope("LOC-01", Layer.BE, "pay", "unit-pay"),), excluded_global_scope="all", exclusion_reason="local")
        self.planner.validate_phase1_ready(run_id, advance_to_phase2=True)
        self.orch.upsert_test_case(run_id, _make_tc("TC-BE-001", Layer.BE, "SM-BE-01"))
        self.orch.advance_to_phase3(run_id)
        self.orch.finalize_phase3(run_id)
        self.executor.responses["unit-pay"] = CommandResult(("unit-pay",), 1, "", "boom", 10, False)
        self.assertEqual(self.runner.execute_case(run_id, "TC-BE-001", ("unit-pay",)).status, CaseStatus.FAIL)
        drift = self.runner.check_scope_drift(run_id, current_files=("src/service/pay.py", "src/db/ledger.sql"))
        self.assertTrue(drift.has_drift)
        self.assertEqual(drift.added_files, ("src/db/ledger.sql",))

        ev = self.orch.record_loopback(
            run_id, trigger_case_id="TC-BE-001", expanded_change_description="Fix touched ledger schema",
            added_changes=(ChangeItem("CHG-02", ("src/db/ledger.sql",), ChangeType.MODIFY, "Add index", req_ids=("REQ-01",)),),
            recomputed_sm_ids=("SM-DATA-01",),
            added_cases=(_make_tc("TC-DATA-001", Layer.DATA, "SM-DATA-01", chg_ids=("CHG-02",)),),
            target_phase=RunPhase.PHASE_3,
        )
        self.assertEqual(ev.round_no, 1)
        self.assertIn(Layer.DATA, ev.expanded_layers)
        reloaded = self.store.load_run(run_id)
        data_dec = next(d for d in reloaded.layer_decisions if d.layer == Layer.DATA)
        self.assertTrue(data_dec.hit)
        self.assertEqual(reloaded.phase, RunPhase.PHASE_3)

    def test_blocked_timeout_missing_binary_and_unsafe_command_never_pass(self) -> None:
        self._prepare_e2e_run("blocked")
        self.executor.responses["cmd-timeout"] = CommandResult(("cmd-timeout",), -1, "", "timeout", 5000, True)
        self.executor.responses["cmd-missing"] = FileNotFoundError("no such binary")
        self.executor.responses["pytest"] = UnsafeCommandError("unscoped pytest execution")

        t_out = self.runner.execute_case("blocked", "TC-BE-001", ("cmd-timeout",), timeout_seconds=5)
        m_out = self.runner.execute_case("blocked", "TC-API-001", ("cmd-missing",))
        self.assertEqual(t_out.status, CaseStatus.BLOCKED)
        self.assertEqual(m_out.status, CaseStatus.BLOCKED)

        with self.assertRaises(UnsafeCommandError):
            self.runner.execute_case("blocked", "TC-BE-001", ("pytest",))
        self.assertEqual(self.store.load_run("blocked").test_cases[0].status, CaseStatus.BLOCKED)

        _mark_all_td_clean(self.gates, "blocked")
        with self.assertRaises(GateBlockedError):
            self.gates.evaluate_gates("blocked", strict_raise=True)
        run = self.store.load_run("blocked")
        self.assertEqual(run.overall_verdict, OverallVerdict.BLOCKED_REJECTED)

    def test_td_missing_na_reason_rejected(self) -> None:
        self._prepare_e2e_run("tdna")
        with self.assertRaises(ValidationError):
            self.gates.record_teardown("tdna", "TD-03", status=TeardownStatus.NA, action_description="", verification_action="")
        with self.assertRaises(ValidationError):
            self.gates.record_teardown("tdna", "TD-03", status=TeardownStatus.NA, action_description="N/A（）", verification_action="")
        with self.assertRaises(ValidationError):
            self.gates.record_teardown("tdna", "TD-03", status=TeardownStatus.WAIVED, action_description="keep", verification_action="later")

    def test_phase_skip_and_unwaived_fail_cannot_be_masked(self) -> None:
        self.planner.init_run(run_id="skip", task_name="Skip", owner="qa", workspace=Path("."), acceptance_baseline="v1")
        with self.assertRaises(RunStateError):
            self.orch.upsert_test_case("skip", _make_tc("TC-BE-001", Layer.BE, "SM-BE-01"))
        with self.assertRaises(RunStateError):
            self.runner.execute_case("skip", "TC-BE-001", ("unit-be",))
        with self.assertRaises(RunStateError):
            self.gates.evaluate_gates("skip")

        self._prepare_e2e_run("mask")
        self.executor.responses["unit-be"] = CommandResult(("unit-be",), 1, "", "err", 5, False)
        self.executor.responses["unit-api"] = FileNotFoundError("sandbox down")
        self.runner.execute_cases("mask", {"TC-BE-001": ("unit-be",), "TC-API-001": ("unit-api",)})
        _mark_all_td_clean(self.gates, "mask")
        self.gates.register_waiver(
            "mask", target_id="TC-API-001", reason="sandbox down", impact_scope="API",
            approved_by="alice", source_instruction="ok skip api", residual_risk="later",
        )
        summary = self.gates.evaluate_gates("mask")
        status_map = {g.gate_id: g.status for g in summary.gate_results}
        self.assertEqual(status_map["GATE-05"], GateStatus.FAIL)
        self.assertEqual(status_map["GATE-03"], GateStatus.FAIL)
        self.assertEqual(summary.overall_verdict, OverallVerdict.BLOCKED_REJECTED)

    def test_waiver_cascades_across_gate03_05_06_09(self) -> None:
        self._prepare_e2e_run("waive")
        self.executor.responses["unit-be"] = CommandResult(("unit-be",), 0, "ok", "", 5, False)
        self.executor.responses["unit-api"] = FileNotFoundError("sandbox down")
        self.runner.execute_cases("waive", {"TC-BE-001": ("unit-be",), "TC-API-001": ("unit-api",)})
        _mark_all_td_clean(self.gates, "waive")
        self.gates.record_teardown(
            "waive", "TD-01", status=TeardownStatus.BLOCKED,
            action_description="保留测试记录", verification_action="待人工清理",
        )

        w_tc = self.gates.register_waiver(
            "waive", target_id="TC-API-001", reason="外部沙箱维护", impact_scope="仅 API 契约",
            approved_by="alice", source_instruction="user approved skip 2026-12-29", residual_risk="上线前补跑",
        )
        self.assertEqual(set(w_tc.cascaded_gates), {"GATE-05", "GATE-06", "GATE-03"})
        w_td = self.gates.register_waiver(
            "waive", target_id="TD-01", reason="保留调试数据", impact_scope="测试隔离前缀",
            approved_by="alice", source_instruction="user requested retain data", residual_risk="明日清理",
        )
        self.assertEqual(w_td.cascaded_gates, ("GATE-09",))
        self.assertEqual(
            next(t for t in self.store.load_run("waive").teardown_items if t.td_id == "TD-01").waiver_flag,
            WaiverFlag.USER_WAIVED,
        )

        summary = self.gates.evaluate_gates("waive")
        status_map = {g.gate_id: g.status for g in summary.gate_results}
        for gid in ("GATE-03", "GATE-05", "GATE-06", "GATE-09"):
            self.assertEqual(status_map[gid], GateStatus.WAIVED)
        self.assertEqual(summary.overall_verdict, OverallVerdict.APPROVED_WITH_WAIVER)

    def test_orphan_and_breakpoint_detection(self) -> None:
        run_id = "gaps"
        self.planner.init_run(run_id=run_id, task_name="Gaps", owner="qa", workspace=Path("."), acceptance_baseline="v1", e2e_hit=True)
        self.planner.register_requirement(run_id, req_id="REQ-01", description="R1", acceptance_criteria="ok")
        self.planner.register_requirement(run_id, req_id="REQ-02", description="R2", acceptance_criteria="ok")
        self.planner.register_change(run_id, chg_id="CHG-01", files=("src/api/a.py",), change_type=ChangeType.ADD, summary="A", req_ids=("REQ-01",))
        self.planner.register_change(run_id, chg_id="CHG-02", files=("src/service/b.py",), change_type=ChangeType.ADD, summary="B", req_ids=("REQ-02",))
        self.planner.compute_layer_decisions(run_id, e2e_hit=True)
        self.planner.set_local_scopes(run_id, (LocalTestScope("LOC-01", Layer.API, "a", "run a"),), excluded_global_scope="all", exclusion_reason="local")
        self.planner.validate_phase1_ready(run_id, advance_to_phase2=True)
        self.orch.upsert_test_case(run_id, _make_tc("TC-API-001", Layer.API, "SM-API-01", loop_nodes=("LOOP-01-S1",)))
        self.orch.upsert_loop_node(run_id, LoopNode("LOOP-01-S1", "LOOP-01", "Flow", "step", (), {"输入源": "正常", "状态回写": "存在断点"}, LoopClosureStatus.BREAKPOINT))
        report = self.orch.check_traceability(run_id)
        self.assertFalse(report.is_clean)
        self.assertEqual((report.orphan_req_ids, report.orphan_chg_ids), (("REQ-02",), ("CHG-02",)))
        self.assertTrue(report.missing_loop_nodes)
        self.assertTrue(report.breakpoint_gaps)
        self.assertTrue(any("missing back-link" in ref for ref in report.dangling_refs))

    def test_gate03_rejects_bad_breakpoint_text_and_blocked_node_status(self) -> None:
        self._prepare_e2e_run("g3bp")
        self.runner.execute_cases("g3bp", {"TC-BE-001": ("unit-be",), "TC-API-001": ("unit-api",)})
        _mark_all_td_clean(self.gates, "g3bp")
        bad_bp = {**_ok_breakpoints(), "输入源": "断点：未回写"}
        run = self.store.load_run("g3bp")
        run.loop_nodes = [LoopNode("LOOP-01-S1", "LOOP-01", "订单主链路", "发起并落库", ("TC-BE-001", "TC-API-001"), bad_bp, LoopClosureStatus.CLOSED)]
        self.store.save_run(run)
        s_fail = self.gates.evaluate_gates("g3bp")
        self.assertEqual(next(g for g in s_fail.gate_results if g.gate_id == "GATE-03").status, GateStatus.FAIL)
        self.assertEqual(s_fail.overall_verdict, OverallVerdict.BLOCKED_REJECTED)
        run = self.store.load_run("g3bp")
        run.loop_nodes = [LoopNode("LOOP-01-S1", "LOOP-01", "订单主链路", "发起并落库", ("TC-BE-001", "TC-API-001"), _ok_breakpoints(), LoopClosureStatus.BLOCKED)]
        self.store.save_run(run)
        s_blk = self.gates.evaluate_gates("g3bp")
        self.assertEqual(next(g for g in s_blk.gate_results if g.gate_id == "GATE-03").status, GateStatus.BLOCKED)
        self.assertEqual(s_blk.overall_verdict, OverallVerdict.BLOCKED_REJECTED)


if __name__ == "__main__":
    unittest.main()
