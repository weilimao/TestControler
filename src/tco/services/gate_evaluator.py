"""Phase 5 workflow service: teardown validation, waivers, and GATE-01..10."""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace

from tco.core.constants import (
    BREAKPOINT_DIMENSIONS, CASE_WAIVER_CASCADE_GATES, GATE03_SINGLE_LAYER_EVIDENCE,
    GATE_SPEC_MAP, GATE_SPECS, LOOP_CASE_WAIVER_CASCADE_GATES, NO_LOOPBACK_TEXT,
    SINGLE_LAYER_LOOP_NA_TEXT, TD_NA_PREFIX, TD_NA_SUFFIX, TD_SPEC_MAP, TD_WAIVER_CASCADE_GATES,
    CaseStatus, GateStatus, Layer, LoopClosureStatus, OverallVerdict, RunPhase, TeardownStatus, WaiverFlag,
)
from tco.core.errors import GateBlockedError, MatrixParseError, RunStateError, ValidationError
from tco.core.models import ClosureRun, GateResult, TeardownItem, TestCase, WaiverRecord
from tco.core.protocols import ArtifactStore, Clock, MatrixRepository
from tco.services.scenario_orchestrator import _breakpoint_value_invalid

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class GateEvaluationSummary:
    """Structured outcome returned by Phase 5 `evaluate_gates`."""

    overall_verdict: OverallVerdict
    gate_results: tuple[GateResult, ...]
    blocking_gate_ids: tuple[str, ...]
    blocking_case_ids: tuple[str, ...]
    blocking_td_ids: tuple[str, ...]
    unblock_actions: tuple[str, ...]
    waiver_targets: tuple[str, ...]


def _extract_na_reason(na_reason: str, action_description: str) -> str:
    if na_reason.strip():
        return na_reason.strip()
    text = action_description.strip()
    if text.startswith(TD_NA_PREFIX) and text.endswith(TD_NA_SUFFIX):
        inner = text[len(TD_NA_PREFIX) : -len(TD_NA_SUFFIX)].strip()
        if inner:
            return inner
    return ""


def _make_gate(
    gate_id: str, status: GateStatus, evidence_summary: str, *,
    blocking_ids: tuple[str, ...] = (), remediation: str = "",
) -> GateResult:
    spec = GATE_SPEC_MAP[gate_id]
    return GateResult(spec.gate_id, spec.dimension, spec.criteria, status, evidence_summary, blocking_ids, remediation)


def _case_is_loop_linked(run: ClosureRun, tc: TestCase) -> bool:
    return (not tc.is_single_layer) or any(tc.case_id in node.case_ids for node in run.loop_nodes)


def _upsert_waiver(run: ClosureRun, waiver: WaiverRecord) -> None:
    idx = next((i for i, item in enumerate(run.waivers) if item.target_id == waiver.target_id), None)
    if idx is not None:
        run.waivers[idx] = waiver
    else:
        run.waivers.append(waiver)


def _is_waived_tc(tc: TestCase, waiver_targets: set[str]) -> bool:
    return tc.waived or tc.case_id in waiver_targets


def _has_complete_evidence(tc: TestCase) -> bool:
    ev = tc.evidence
    if ev is None:
        return False
    return bool(ev.command.strip() and ev.observed_output.strip() and ev.assertion_conclusion.strip() and ev.executed_at.strip())


class GateEvaluatorService:
    """Evaluates `TD-01..08`, cascading waivers, `GATE-01..10`, and final verdicts."""

    def __init__(self, store: ArtifactStore, matrix_repo: MatrixRepository, clock: Clock) -> None:
        self._store = store
        self._matrix_repo = matrix_repo
        self._clock = clock

    def record_teardown(
        self, run_id: str, td_id: str, *, status: TeardownStatus,
        action_description: str, verification_action: str, na_reason: str = "",
        waiver: WaiverRecord | None = None,
    ) -> TeardownItem:
        """Record one `TD-01..08` item with strict `N/A(reason)` and `WAIVED` checks."""
        if td_id not in TD_SPEC_MAP:
            raise ValidationError(f"Unknown TD ID '{td_id}'")
        run = self._store.load_run(run_id)
        spec = TD_SPEC_MAP[td_id]
        resolved_reason, resolved_action, waiver_flag = "", action_description.strip(), WaiverFlag.NONE
        if status == TeardownStatus.NA:
            resolved_reason = _extract_na_reason(na_reason, resolved_action)
            if not resolved_reason:
                raise ValidationError(f"{td_id} marked N/A requires an explicit non-empty reason", details={"td_id": td_id})
            if not resolved_action.startswith(TD_NA_PREFIX):
                resolved_action = f"{TD_NA_PREFIX}{resolved_reason}{TD_NA_SUFFIX}"
        elif status == TeardownStatus.PASS and not verification_action.strip():
            raise ValidationError(f"{td_id} marked PASS requires a secondary verification_action")
        elif status == TeardownStatus.WAIVED:
            if waiver is None or waiver.target_id != td_id:
                raise ValidationError(f"{td_id} marked WAIVED requires a complete WaiverRecord targeting '{td_id}'", details={"td_id": td_id})
            _upsert_waiver(run, replace(waiver, cascaded_gates=tuple(dict.fromkeys((*waiver.cascaded_gates, *TD_WAIVER_CASCADE_GATES)))))
            waiver_flag = WaiverFlag.USER_WAIVED

        fallback_verify = f"{TD_NA_PREFIX}{resolved_reason}{TD_NA_SUFFIX}" if resolved_reason else spec.default_verification
        item = TeardownItem(
            td_id=td_id, category=spec.category, action_description=resolved_action or spec.default_action,
            verification_action=verification_action.strip() or fallback_verify,
            status=status, waiver_flag=waiver_flag, na_reason=resolved_reason,
        )
        idx = next((i for i, existing in enumerate(run.teardown_items) if existing.td_id == td_id), None)
        if idx is not None:
            run.teardown_items[idx] = item
        else:
            run.teardown_items.append(item)
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return item

    def register_waiver(
        self, run_id: str, *, target_id: str, reason: str, impact_scope: str,
        approved_by: str, source_instruction: str, residual_risk: str,
    ) -> WaiverRecord:
        """Register a five-element user waiver and cascade affected `GATE-*` targets."""
        run = self._store.load_run(run_id)
        cascaded: list[str] = []
        if target_id in TD_SPEC_MAP:
            cascaded.extend(TD_WAIVER_CASCADE_GATES)
            td_idx = next((i for i, item in enumerate(run.teardown_items) if item.td_id == target_id), None)
            if td_idx is None:
                raise ValidationError(f"Teardown item '{target_id}' not initialized on run '{run_id}'")
            run.teardown_items[td_idx] = replace(run.teardown_items[td_idx], status=TeardownStatus.WAIVED, waiver_flag=WaiverFlag.USER_WAIVED)
        elif target_id in GATE_SPEC_MAP:
            cascaded.append(target_id)
        else:
            tc_idx = next((i for i, tc in enumerate(run.test_cases) if tc.case_id == target_id), None)
            if tc_idx is None:
                raise ValidationError(f"Unknown waiver target_id '{target_id}' on run '{run_id}'")
            cascaded.extend(CASE_WAIVER_CASCADE_GATES)
            if _case_is_loop_linked(run, run.test_cases[tc_idx]):
                cascaded.extend(LOOP_CASE_WAIVER_CASCADE_GATES)
            run.test_cases[tc_idx] = replace(run.test_cases[tc_idx], waived=True)

        waiver = WaiverRecord(
            target_id=target_id, reason=reason.strip(), impact_scope=impact_scope.strip(),
            approved_by=approved_by.strip(), source_instruction=source_instruction.strip(),
            residual_risk=residual_risk.strip(), recorded_at=self._clock.now_iso(),
            cascaded_gates=tuple(dict.fromkeys(cascaded)),
        )
        _upsert_waiver(run, waiver)
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        logger.warning("Registered waiver for '%s' (cascaded=%s)", target_id, waiver.cascaded_gates)
        return waiver

    def evaluate_gates(
        self, run_id: str, *, signed_off_by: str = "tco-gate-evaluator",
        strict_raise: bool = False, advance_to_phase5: bool = True,
    ) -> GateEvaluationSummary:
        """Deterministically evaluate `GATE-01..10` and compute `OverallVerdict`."""
        run = self._store.load_run(run_id)
        if run.phase not in (RunPhase.PHASE_4, RunPhase.PHASE_5):
            raise RunStateError(
                f"Cannot evaluate gates while run '{run.run_id}' is in {run.phase} (requires Phase 4 or 5)",
                details={"run_id": run.run_id, "phase": str(run.phase)},
            )

        waiver_targets = {w.target_id for w in run.waivers}
        direct_gate_waivers = {w.target_id for w in run.waivers if w.target_id in GATE_SPEC_MAP}
        gates = [
            self._eval_gate01(run), self._eval_gate02(run), self._eval_gate03(run, waiver_targets),
            self._eval_gate04(run), self._eval_gate05(run, waiver_targets), self._eval_gate06(run, waiver_targets),
            self._eval_gate07(run), self._eval_gate08(run, waiver_targets), self._eval_gate09(run, waiver_targets),
        ]
        gates.append(self._eval_gate10(run, gates))
        final_gates = [
            replace(g, status=GateStatus.WAIVED, evidence_summary=f"{g.evidence_summary}；已由用户显式豁免 {g.gate_id}", remediation="已登记用户豁免，按遗留风险期限跟进")
            if g.status in (GateStatus.FAIL, GateStatus.BLOCKED) and g.gate_id in direct_gate_waivers else g
            for g in gates
        ]

        blocking_gates = tuple(g.gate_id for g in final_gates if g.status in (GateStatus.FAIL, GateStatus.BLOCKED))
        blocking_cases = tuple(tc.case_id for tc in run.test_cases if tc.status in (CaseStatus.FAIL, CaseStatus.BLOCKED) and not _is_waived_tc(tc, waiver_targets))
        blocking_tds = tuple(td.td_id for td in run.teardown_items if td.status in (TeardownStatus.FAIL, TeardownStatus.BLOCKED) and td.td_id not in waiver_targets)
        unblock_actions = tuple(f"{g.gate_id}: {g.remediation}" for g in final_gates if g.status in (GateStatus.FAIL, GateStatus.BLOCKED) and g.remediation)

        if blocking_gates:
            verdict, residual = OverallVerdict.BLOCKED_REJECTED, f"阻断项：{', '.join(blocking_gates)}"
        elif any(g.status == GateStatus.WAIVED for g in final_gates) or run.waivers:
            verdict, residual = OverallVerdict.APPROVED_WITH_WAIVER, f"存在用户显式豁免项：{', '.join(sorted(waiver_targets))}"
        else:
            verdict, residual = OverallVerdict.APPROVED, "无遗留阻塞或豁免项"

        run.gate_results, run.overall_verdict = final_gates, verdict
        run.signed_off_at, run.signed_off_by = self._clock.timestamp_label(), signed_off_by.strip() or "tco-gate-evaluator"
        run.residual_notes = residual
        if advance_to_phase5:
            run.phase = RunPhase.PHASE_5
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)

        summary = GateEvaluationSummary(verdict, tuple(final_gates), blocking_gates, blocking_cases, blocking_tds, unblock_actions, tuple(sorted(waiver_targets)))
        if strict_raise and verdict == OverallVerdict.BLOCKED_REJECTED:
            raise GateBlockedError(
                "Phase 5 gate evaluation blocked sign-off",
                details={"blocking_gate_ids": list(blocking_gates), "blocking_case_ids": list(blocking_cases), "blocking_td_ids": list(blocking_tds), "unblock_actions": list(unblock_actions)},
            )
        return summary

    @staticmethod
    def _eval_gate01(run: ClosureRun) -> GateResult:
        req_ids = {r.req_id for r in run.requirements}
        chg_ids = {c.chg_id for c in run.changes}
        covered_reqs = {rid for tc in run.test_cases for rid in tc.req_ids}
        covered_chgs = {cid for tc in run.test_cases for cid in tc.chg_ids}
        orphans = sorted((req_ids - covered_reqs) | (chg_ids - covered_chgs))
        if not req_ids or not chg_ids or orphans:
            return _make_gate("GATE-01", GateStatus.FAIL, f"REQ={len(req_ids)}, CHG={len(chg_ids)}, 孤立项={orphans}", blocking_ids=tuple(orphans), remediation="补齐 REQ-*/CHG-* 与 TC-* 的双向映射关系")
        return _make_gate("GATE-01", GateStatus.PASS, f"全部 {len(req_ids)} REQ / {len(chg_ids)} CHG 均已映射至 TC-*")

    def _eval_gate02(self, run: ClosureRun) -> GateResult:
        hit_layers = [dec.layer for dec in run.layer_decisions if dec.hit]
        issues: list[str] = []
        if len(run.layer_decisions) != 5 or not hit_layers:
            issues.append("分层判定不完整")
        for layer in hit_layers:
            try:
                dims = self._matrix_repo.load_layer(layer)
                if not dims:
                    issues.append(f"{layer} 矩阵为空")
            except MatrixParseError as exc:
                issues.append(f"{layer}: {exc.message}")
        tc_layers = {tc.layer for tc in run.test_cases}
        for layer in hit_layers:
            if layer != Layer.E2E and layer not in tc_layers:
                issues.append(f"命中分层 {layer} 无用例")
        for tc in run.test_cases:
            dim = self._matrix_repo.get_dimension(tc.sm_id)
            if dim is None or dim.layer != tc.layer:
                issues.append(f"{tc.case_id}({tc.sm_id}) 无效")
        if issues:
            return _make_gate("GATE-02", GateStatus.FAIL, "；".join(issues), blocking_ids=tuple(issues), remediation="补齐命中分层矩阵加载与 SM-* 用例覆盖")
        sm_count = len({tc.sm_id for tc in run.test_cases})
        return _make_gate("GATE-02", GateStatus.PASS, f"命中分层 {[str(x) for x in hit_layers]} 已校验，覆盖 {sm_count} 个唯一 SM-* 维度")

    @staticmethod
    def _eval_gate03(run: ClosureRun, waiver_targets: set[str]) -> GateResult:
        if not run.is_e2e_hit:
            bad = [n.node_id for n in run.loop_nodes] + [
                tc.case_id for tc in run.test_cases if tc.layer == Layer.E2E or tc.loop_nodes != (SINGLE_LAYER_LOOP_NA_TEXT,)
            ]
            if bad:
                return _make_gate("GATE-03", GateStatus.FAIL, f"E2E = 否 存在违例：{bad}", blocking_ids=tuple(bad), remediation="移除虚假 LOOP-* 并统一标注单层 N/A")
            return _make_gate("GATE-03", GateStatus.PASS, GATE03_SINGLE_LAYER_EVIDENCE)

        if not run.loop_nodes:
            return _make_gate("GATE-03", GateStatus.FAIL, "E2E = 是 但未编排 LOOP-* 节点", remediation="补充完整 LOOP-*-S/E 节点并绑定 TC-*")

        tc_map = {tc.case_id: tc for tc in run.test_cases}
        fail_ids: list[str] = []
        blocked_ids: list[str] = []
        waived_ids: list[str] = []
        for node in run.loop_nodes:
            if not node.case_ids or any(dim not in node.breakpoints or _breakpoint_value_invalid(node.breakpoints[dim]) for dim in BREAKPOINT_DIMENSIONS):
                fail_ids.append(node.node_id)
                continue
            bound = [tc_map[cid] for cid in node.case_ids if cid in tc_map]
            if len(bound) != len(node.case_ids):
                fail_ids.append(node.node_id)
                continue
            node_waived, node_failed, node_blocked = False, False, False
            for tc in bound:
                if tc.status == CaseStatus.PASS:
                    continue
                if _is_waived_tc(tc, waiver_targets):
                    waived_ids.append(tc.case_id); node_waived = True
                elif tc.status == CaseStatus.FAIL:
                    fail_ids.append(tc.case_id); node_failed = True
                else:
                    blocked_ids.append(tc.case_id); node_blocked = True
            if node.closure_status == LoopClosureStatus.BREAKPOINT and not node_waived and not node_failed:
                fail_ids.append(node.node_id)
            elif node.closure_status == LoopClosureStatus.BLOCKED and not node_waived and not node_failed and not node_blocked:
                blocked_ids.append(node.node_id)

        if fail_ids:
            ids = tuple(dict.fromkeys(fail_ids))
            return _make_gate("GATE-03", GateStatus.FAIL, f"业务链路存在断点或失败用例：{list(ids)}", blocking_ids=ids, remediation="修复断点/失败用例并重新验证 LOOP-*")
        if blocked_ids:
            ids = tuple(dict.fromkeys(blocked_ids))
            return _make_gate("GATE-03", GateStatus.BLOCKED, f"业务链路关联用例阻塞：{list(ids)}", blocking_ids=ids, remediation="解除阻断重跑或取得用户显式豁免")
        if waived_ids:
            ids = tuple(dict.fromkeys(waived_ids))
            return _make_gate("GATE-03", GateStatus.WAIVED, f"关联链路用例已获用户豁免（级联 WAIVED）：{list(ids)}", remediation="按豁免遗留风险期限跟踪补测")
        return _make_gate("GATE-03", GateStatus.PASS, f"{len(run.loop_nodes)} 个 LOOP-* 节点全部零断点闭环")

    @staticmethod
    def _eval_gate04(run: ClosureRun) -> GateResult:
        if not run.local_scopes or not run.excluded_global_scope.strip() or not run.exclusion_reason.strip():
            return _make_gate("GATE-04", GateStatus.FAIL, "缺少局部执行边界或排除全局测试依据", remediation="补齐 LOC-* 与排除全量测试理由")
        return _make_gate("GATE-04", GateStatus.PASS, f"已限定 {len(run.local_scopes)} 个局部执行单元并排除 {run.excluded_global_scope}")

    @staticmethod
    def _eval_gate05(run: ClosureRun, waiver_targets: set[str]) -> GateResult:
        if not run.test_cases:
            return _make_gate("GATE-05", GateStatus.FAIL, "无已编排测试用例", remediation="完成 Phase 2/3 用例编排与执行")
        unwaived_fail = [tc.case_id for tc in run.test_cases if tc.status == CaseStatus.FAIL and not _is_waived_tc(tc, waiver_targets)]
        unwaived_blocked = [tc.case_id for tc in run.test_cases if tc.status == CaseStatus.BLOCKED and not _is_waived_tc(tc, waiver_targets)]
        waived_non_pass = [tc.case_id for tc in run.test_cases if tc.status != CaseStatus.PASS and _is_waived_tc(tc, waiver_targets)]
        if unwaived_fail:
            return _make_gate("GATE-05", GateStatus.FAIL, f"存在未解决 FAIL 用例：{unwaived_fail}", blocking_ids=tuple(unwaived_fail), remediation="修复缺陷并重跑失败用例直至 PASS")
        if unwaived_blocked:
            return _make_gate("GATE-05", GateStatus.BLOCKED, f"存在未豁免 BLOCKED 用例：{unwaived_blocked}", blocking_ids=tuple(unwaived_blocked), remediation="解除阻塞重跑或登记用户显式豁免")
        if waived_non_pass:
            return _make_gate("GATE-05", GateStatus.WAIVED, f"非 PASS 用例均已获用户豁免（级联 WAIVED）：{waived_non_pass}", remediation="按豁免遗留风险期限跟进")
        return _make_gate("GATE-05", GateStatus.PASS, f"PASS {len(run.test_cases)} / FAIL 0 / BLOCKED 0")

    @staticmethod
    def _eval_gate06(run: ClosureRun, waiver_targets: set[str]) -> GateResult:
        unwaived_blocked = [tc.case_id for tc in run.test_cases if tc.status == CaseStatus.BLOCKED and not _is_waived_tc(tc, waiver_targets)]
        waived_blocked = [tc.case_id for tc in run.test_cases if tc.status == CaseStatus.BLOCKED and _is_waived_tc(tc, waiver_targets)]
        if unwaived_blocked:
            return _make_gate("GATE-06", GateStatus.BLOCKED, f"存在未豁免 BLOCKED 用例：{unwaived_blocked}", blocking_ids=tuple(unwaived_blocked), remediation="解除环境阻断并真实执行，严禁混充 PASS")
        if waived_blocked:
            return _make_gate("GATE-06", GateStatus.WAIVED, f"BLOCKED 用例已获用户显式豁免（级联 WAIVED）：{waived_blocked}", remediation="待环境恢复后补跑清零")
        return _make_gate("GATE-06", GateStatus.PASS, "BLOCKED 用例已清零（0 项）")

    @staticmethod
    def _eval_gate07(run: ClosureRun) -> GateResult:
        missing = [tc.case_id for tc in run.test_cases if not _has_complete_evidence(tc)]
        if not run.test_cases or missing:
            return _make_gate("GATE-07", GateStatus.FAIL, f"缺少完整执行证据：{missing or ['无用例']}", blocking_ids=tuple(missing), remediation="补全命令、观测输出、断言结论与时间戳")
        return _make_gate("GATE-07", GateStatus.PASS, f"全部 {len(run.test_cases)} 条用例均具备完整执行证据")

    @staticmethod
    def _eval_gate08(run: ClosureRun, waiver_targets: set[str]) -> GateResult:
        if not run.loopback_events:
            return _make_gate("GATE-08", GateStatus.PASS, NO_LOOPBACK_TEXT)
        tc_map = {tc.case_id: tc for tc in run.test_cases}
        pending: list[str] = []
        for ev in run.loopback_events:
            if not ev.rerun_result.strip() or ev.rerun_result.strip() == "待重跑":
                pending.append(f"round-{ev.round_no}")
            elif any(
                cid in tc_map and tc_map[cid].status != CaseStatus.PASS and not _is_waived_tc(tc_map[cid], waiver_targets)
                for cid in ev.added_case_ids
            ):
                pending.append(f"round-{ev.round_no}")
        if pending:
            return _make_gate("GATE-08", GateStatus.FAIL, f"回退重编排尚未闭环复测：{pending}", blocking_ids=tuple(pending), remediation="重跑受影响局部用例并更新回退结果")
        return _make_gate("GATE-08", GateStatus.PASS, f"全部 {len(run.loopback_events)} 轮回退重编排已复测闭环")

    @staticmethod
    def _eval_gate09(run: ClosureRun, waiver_targets: set[str]) -> GateResult:
        if len(run.teardown_items) != 8:
            return _make_gate("GATE-09", GateStatus.FAIL, f"TD 清单数量异常（{len(run.teardown_items)}/8）", remediation="补齐 TD-01 至 TD-08")
        fail_ids: list[str] = []
        blocked_ids: list[str] = []
        waived_ids: list[str] = []
        for td in run.teardown_items:
            if td.status == TeardownStatus.PASS:
                continue
            if td.status == TeardownStatus.NA and not _extract_na_reason(td.na_reason, td.action_description):
                fail_ids.append(td.td_id)
            elif td.status == TeardownStatus.NA:
                continue
            elif (td.status == TeardownStatus.WAIVED and td.waiver_flag == WaiverFlag.USER_WAIVED) or td.td_id in waiver_targets:
                waived_ids.append(td.td_id)
            elif td.status == TeardownStatus.FAIL:
                fail_ids.append(td.td_id)
            else:
                blocked_ids.append(td.td_id)
        if fail_ids:
            return _make_gate("GATE-09", GateStatus.FAIL, f"清理失败或 N/A 缺原因：{fail_ids}", blocking_ids=tuple(fail_ids), remediation="完成环境清理与二次核验或补齐 N/A 原因")
        if blocked_ids:
            return _make_gate("GATE-09", GateStatus.BLOCKED, f"清理项尚未完成或受阻：{blocked_ids}", blocking_ids=tuple(blocked_ids), remediation="执行清理二次核验或取得用户显式豁免")
        if waived_ids:
            return _make_gate("GATE-09", GateStatus.WAIVED, f"以下清理项已获用户豁免（级联 WAIVED）：{waived_ids}", remediation="按豁免遗留风险期限人工清理")
        return _make_gate("GATE-09", GateStatus.PASS, "TD-01 至 TD-08 全部为 PASS 或合法 N/A")

    @staticmethod
    def _eval_gate10(run: ClosureRun, prior_gates: list[GateResult]) -> GateResult:
        if len(prior_gates) != len(GATE_SPECS) - 1 or not run.task_name.strip() or not run.owner.strip() or not run.acceptance_baseline.strip():
            return _make_gate("GATE-10", GateStatus.FAIL, "签收报告元数据不完整", remediation="补全任务名、负责人、验收基线与 GATE-01..09")
        return _make_gate("GATE-10", GateStatus.PASS, "已生成可审计 GATE-01..10 与五章节闭环签收结构")
