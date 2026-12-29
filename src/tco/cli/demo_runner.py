"""Self-contained live 5-phase demo runner using real `infra` and `services`."""

from __future__ import annotations

import logging
import sys
import tempfile
from pathlib import Path
from typing import Any

from tco.cli.context import CliDependencies
from tco.core.constants import (
    TD_IDS,
    CaseStatus,
    ChangeType,
    ExitCode,
    Layer,
    LoopClosureStatus,
    OverallVerdict,
    ScenarioCategory,
    TeardownStatus,
)
from tco.core.errors import ValidationError
from tco.core.models import LocalTestScope, LoopNode, TestCase
from tco.services.case_runner import CaseRunnerService
from tco.services.gate_evaluator import GateEvaluatorService
from tco.services.run_planner import RunPlannerService
from tco.services.scenario_orchestrator import ScenarioOrchestratorService

logger = logging.getLogger(__name__)

_DEMO_RUN_ID = "demo-order-closure"
_DEMO_PASS_BREAKPOINTS: dict[str, str] = {
    "输入源": "已核验：请求参数与演示输入完整",
    "状态回写": "已核验：状态正确落盘",
    "下游感知": "已核验：下游读取与断言一致",
    "清理": "已核验：临时产物物理移除",
}


def _seed_demo_run(
    planner: RunPlannerService,
    orchestrator: ScenarioOrchestratorService,
    workspace: Path,
) -> None:
    """Populate Phase 1–3 state for the self-contained BE+API+E2E demo."""
    planner.init_run(
        run_id=_DEMO_RUN_ID,
        task_name="tco 五阶段闭环实时演练（订单提交与清理）",
        owner="tco-demo",
        workspace=workspace,
        acceptance_baseline="demo-spec-v1",
        branch_or_scope="demo/order-closure",
        detect_changes=False,
        changed_files=["src/service/order.py", "src/api/order_routes.py"],
        excluded_global_scope="全仓库无关模块与历史全量套件",
        exclusion_reason="仅演示订单创建与接口回写最小闭环，遵循局部精准测试原则",
        e2e_hit=True,
    )
    planner.register_requirement(
        _DEMO_RUN_ID,
        req_id="REQ-01",
        description="支持订单创建并返回确认单号",
        acceptance_criteria="订单创建成功、接口响应结构准确且临时产物可清理",
    )
    planner.register_change(
        _DEMO_RUN_ID,
        chg_id="CHG-01",
        files=["src/service/order.py", "src/api/order_routes.py"],
        change_type=ChangeType.ADD,
        summary="新增订单领域处理与 API 端点（演练样本）",
        boundary_note="涉及 BE/API 与跨层 E2E 闭环，无缓存/消息队列变更",
        req_ids=("REQ-01",),
    )
    planner.compute_layer_decisions(_DEMO_RUN_ID, e2e_hit=True)
    planner.set_local_scopes(
        _DEMO_RUN_ID,
        [
            LocalTestScope("LOC-01", Layer.BE, "demo BE probe", f"{sys.executable} -c ...", "无外部依赖"),
            LocalTestScope("LOC-02", Layer.API, "demo API probe", f"{sys.executable} -c ...", "无外部依赖"),
        ],
        excluded_global_scope="全仓库无关模块与历史全量套件",
        exclusion_reason="仅执行本次演练绑定的局部隔离用例",
    )
    planner.validate_phase1_ready(_DEMO_RUN_ID, advance_to_phase2=True)

    orchestrator.upsert_test_case(
        _DEMO_RUN_ID,
        TestCase(
            case_id="TC-BE-001",
            req_ids=("REQ-01",),
            chg_ids=("CHG-01",),
            sm_id="SM-BE-01",
            loop_nodes=("LOOP-01-S1",),
            layer=Layer.BE,
            category=ScenarioCategory.POSITIVE,
            preconditions="隔离临时目录已就绪",
            steps="执行领域层订单创建校验命令并输出状态标记",
            expected_assertions="退出码为 0 且输出包含 BE_OK",
            cleanup_action="清理本次演练生成的临时记录文件",
            local_scope_id="LOC-01",
        ),
    )
    orchestrator.upsert_test_case(
        _DEMO_RUN_ID,
        TestCase(
            case_id="TC-API-001",
            req_ids=("REQ-01",),
            chg_ids=("CHG-01",),
            sm_id="SM-API-01",
            loop_nodes=("LOOP-01-S2",),
            layer=Layer.API,
            category=ScenarioCategory.POSITIVE,
            preconditions="演示领域输出文件已就绪",
            steps="执行接口契约校验命令并断言返回载荷标记",
            expected_assertions="退出码为 0 且输出包含 API_OK",
            cleanup_action="确认无残留临时文件",
            local_scope_id="LOC-02",
        ),
    )
    orchestrator.upsert_loop_node(
        _DEMO_RUN_ID,
        LoopNode(
            node_id="LOOP-01-S1",
            loop_id="LOOP-01",
            loop_name="订单创建与确认闭环",
            action_and_transition="领域层校验通过并写入临时确认标记",
            case_ids=("TC-BE-001",),
            breakpoints=dict(_DEMO_PASS_BREAKPOINTS),
            closure_status=LoopClosureStatus.NA,
        ),
    )
    orchestrator.upsert_loop_node(
        _DEMO_RUN_ID,
        LoopNode(
            node_id="LOOP-01-S2",
            loop_id="LOOP-01",
            loop_name="订单创建与确认闭环",
            action_and_transition="接口层读取确认标记并返回响应契约",
            case_ids=("TC-API-001",),
            breakpoints=dict(_DEMO_PASS_BREAKPOINTS),
            closure_status=LoopClosureStatus.NA,
        ),
    )
    orchestrator.advance_to_phase3(_DEMO_RUN_ID)
    orchestrator.finalize_phase3(_DEMO_RUN_ID)


def _execute_demo_in_dir(
    root: Path,
    deps: CliDependencies,
    *,
    skill_root_arg: str | None,
    kept_dir: str | None,
) -> dict[str, Any]:
    """Execute the full Phase 1–5 live cycle inside `root`."""
    workspace = root / "workspace"
    store_dir = root / ".tco"
    workspace.mkdir(parents=True, exist_ok=True)
    store = deps.store_factory(store_dir)
    matrix_repo = deps.make_matrix_repo(skill_root_arg)
    executor = deps.executor_factory(workspace)

    planner = RunPlannerService(store, deps.change_inspector, deps.clock, matrix_repo)
    orchestrator = ScenarioOrchestratorService(matrix_repo, store, deps.clock)
    runner = CaseRunnerService(executor, store, deps.clock, deps.change_inspector)
    evaluator = GateEvaluatorService(store, matrix_repo, deps.clock)

    _seed_demo_run(planner, orchestrator, workspace)
    temp_artifact = workspace / "demo-artifact.tmp"
    be_script = (
        "from pathlib import Path; "
        f"Path({temp_artifact.name!r}).write_text('order=OK', encoding='utf-8'); "
        "print('BE_OK')"
    )
    api_script = (
        "from pathlib import Path; "
        f"data = Path({temp_artifact.name!r}).read_text(encoding='utf-8'); "
        "assert data == 'order=OK'; print('API_OK')"
    )
    outcomes = (
        runner.execute_case(_DEMO_RUN_ID, "TC-BE-001", [sys.executable, "-c", be_script], expected_substrings=("BE_OK",)),
        runner.execute_case(_DEMO_RUN_ID, "TC-API-001", [sys.executable, "-c", api_script], expected_substrings=("API_OK",)),
    )
    runner.sync_loop_node_statuses(_DEMO_RUN_ID)

    # Physically remove demo temp artifact and verify cleanup (TD-03).
    if temp_artifact.exists():
        temp_artifact.unlink()
    for td_id in TD_IDS:
        if td_id == "TD-03":
            evaluator.record_teardown(
                _DEMO_RUN_ID,
                td_id,
                status=TeardownStatus.PASS,
                action_description="删除演练临时产物 demo-artifact.tmp",
                verification_action="复核文件系统确认 demo-artifact.tmp 已不存在",
            )
        else:
            evaluator.record_teardown(
                _DEMO_RUN_ID,
                td_id,
                status=TeardownStatus.NA,
                action_description="",
                verification_action="",
                na_reason="演练仅使用本地临时文件，无此类外部资源变更",
            )

    summary = evaluator.evaluate_gates(_DEMO_RUN_ID, signed_off_by="tco-demo", strict_raise=False)
    run = store.load_run(_DEMO_RUN_ID)
    rendered = {
        "test-orchestration-plan.md": deps.renderer.render_plan(run),
        "test-case-spec.md": deps.renderer.render_test_cases(run),
        "business-loop-closure-matrix.md": deps.renderer.render_loop_matrix(run),
        "teardown-and-gate-checklist.md": deps.renderer.render_gate_checklist(run),
        "closure-signoff-report.md": deps.renderer.render_final_report(run),
    }
    for filename, content in rendered.items():
        store.write_text(f"runs/{_DEMO_RUN_ID}/{filename}", content)

    all_passed = all(o.status == CaseStatus.PASS for o in outcomes)
    passed_gates = sum(1 for g in summary.gate_results if g.status.value == "PASS")
    exit_code = int(ExitCode.OK) if summary.overall_verdict == OverallVerdict.APPROVED and all_passed else int(ExitCode.GATE_BLOCKED)
    return {
        "run_id": _DEMO_RUN_ID,
        "verdict": summary.overall_verdict.value,
        "exit_code": exit_code,
        "case_count": len(outcomes),
        "cases": {o.case_id: o.status.value for o in outcomes},
        "gates_passed": f"{passed_gates}/{len(summary.gate_results)}",
        "temp_artifact_removed": not temp_artifact.exists(),
        "artifacts_rendered": list(rendered.keys()),
        "kept_dir": kept_dir,
        "cleaned_up": kept_dir is None,
    }


def run_demo(
    deps: CliDependencies,
    *,
    keep_dir: str | None = None,
    skill_root_arg: str | None = None,
) -> dict[str, Any]:
    """Run the live demo in an auto-cleaned temp dir unless `keep_dir` is given."""
    if keep_dir is not None:
        raw = keep_dir.strip()
        if not raw:
            raise ValidationError("--keep-dir must be a non-empty directory path")
        target = Path(raw).expanduser().resolve()
        if target.exists() and any(target.iterdir()):
            raise ValidationError(f"--keep-dir must be empty or non-existent: {target}")
        target.mkdir(parents=True, exist_ok=True)
        logger.info("Running demo in persistent directory: %s", target)
        return _execute_demo_in_dir(target, deps, skill_root_arg=skill_root_arg, kept_dir=str(target))

    with tempfile.TemporaryDirectory(prefix="tco-demo-") as tmp_dir:
        return _execute_demo_in_dir(Path(tmp_dir), deps, skill_root_arg=skill_root_arg, kept_dir=None)


__all__ = ["run_demo"]
