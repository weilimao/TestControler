"""Phase 2 & 3 workflow service: scenarios, loop nodes, traceability, loopback."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from tco.core.constants import (
    BREAKPOINT_DIMENSIONS, PHASE_ORDER, SINGLE_LAYER_LOOP_NA_TEXT,
    Layer, LoopClosureStatus, RunPhase,
)
from tco.core.errors import RunStateError, ValidationError
from tco.core.models import (
    ChangeItem, ClosureRun, LayerDecision, LoopbackEvent, LoopNode,
    Requirement, ScenarioDimension, TestCase,
)
from tco.core.protocols import ArtifactStore, Clock, MatrixRepository
from tco.services.run_planner import infer_layer_decisions

logger = logging.getLogger(__name__)

_BAD_BREAKPOINT_TOKENS: tuple[str, ...] = ("断点", "缺失", "未闭环", "未绑定", "失败")
_LOOPBACK_TARGET_PHASES: tuple[RunPhase, ...] = (RunPhase.PHASE_1, RunPhase.PHASE_2, RunPhase.PHASE_3)


@dataclass(frozen=True)
class TraceabilityReport:
    """Bidirectional zero-orphan and zero-breakpoint check result."""

    orphan_req_ids: tuple[str, ...]
    orphan_chg_ids: tuple[str, ...]
    unmapped_case_ids: tuple[str, ...]
    dangling_refs: tuple[str, ...]
    missing_loop_nodes: tuple[str, ...]
    breakpoint_gaps: tuple[str, ...]
    single_layer_violations: tuple[str, ...]
    missing_sm_by_layer: dict[str, tuple[str, ...]]

    @property
    def is_clean(self) -> bool:
        """Return True when all hard zero-orphan and zero-breakpoint checks pass."""
        return not (
            self.orphan_req_ids
            or self.orphan_chg_ids
            or self.unmapped_case_ids
            or self.dangling_refs
            or self.missing_loop_nodes
            or self.breakpoint_gaps
            or self.single_layer_violations
        )


def _append_unique(items: tuple[str, ...], value: str) -> tuple[str, ...]:
    return items if value in items else (*items, value)


def _breakpoint_value_invalid(value: str) -> bool:
    text = value.strip()
    if not text:
        return True
    return any(token in text for token in _BAD_BREAKPOINT_TOKENS)


class ScenarioOrchestratorService:
    """Orchestrates Phase 2 scenario decomposition, Phase 3 loops, and loopback."""

    def __init__(self, matrix_repo: MatrixRepository, store: ArtifactStore, clock: Clock | None = None) -> None:
        self._matrix_repo = matrix_repo
        self._store = store
        self._clock = clock

    def _now_iso(self) -> str:
        return self._clock.now_iso() if self._clock is not None else datetime.now(UTC).isoformat().replace("+00:00", "Z")

    def validate_sm_id(self, sm_id: str) -> ScenarioDimension:
        """Ensure `sm_id` exists in the dynamically loaded scenario matrices."""
        dim = self._matrix_repo.get_dimension(sm_id)
        if dim is None:
            raise ValidationError(f"Unknown scenario dimension ID '{sm_id}'", details={"sm_id": sm_id})
        return dim

    def suggest_missing_dimensions(self, run_id: str) -> dict[str, tuple[ScenarioDimension, ...]]:
        """Return uncovered `SM-*` dimensions for every currently hit layer."""
        run = self._store.load_run(run_id)
        covered = {tc.sm_id for tc in run.test_cases}
        missing: dict[str, tuple[ScenarioDimension, ...]] = {}
        for dec in run.layer_decisions:
            if not dec.hit:
                continue
            uncovered = tuple(dim for dim in self._matrix_repo.load_layer(dec.layer) if dim.sm_id not in covered)
            if uncovered:
                missing[str(dec.layer)] = uncovered
        return missing

    def upsert_test_case(self, run_id: str, test_case: TestCase) -> TestCase:
        """Add or replace a `TestCase` (single primary `sm_id` per case)."""
        run = self._store.load_run(run_id)
        self._require_min_phase(run, RunPhase.PHASE_2, "upsert_test_case")
        self._validate_test_case(run, test_case)
        idx = next((i for i, item in enumerate(run.test_cases) if item.case_id == test_case.case_id), None)
        if idx is not None:
            run.test_cases[idx] = test_case
        else:
            run.test_cases.append(test_case)
        run.updated_at = self._now_iso()
        self._store.save_run(run)
        return test_case

    def upsert_loop_node(self, run_id: str, node: LoopNode) -> LoopNode:
        """Add or replace a `LOOP-*-*` node under `E2E = 是` runs only."""
        run = self._store.load_run(run_id)
        self._require_min_phase(run, RunPhase.PHASE_2, "upsert_loop_node")
        if not run.is_e2e_hit:
            raise ValidationError("E2E = 否 single-layer run must not fabricate cross-layer LOOP-* nodes", details={"run_id": run_id, "node_id": node.node_id})
        known_case_ids = {tc.case_id for tc in run.test_cases}
        dangling = [cid for cid in node.case_ids if cid not in known_case_ids]
        if dangling:
            raise ValidationError(f"LoopNode '{node.node_id}' references unknown test cases: {dangling}", details={"node_id": node.node_id, "unknown_case_ids": dangling})
        idx = next((i for i, item in enumerate(run.loop_nodes) if item.node_id == node.node_id), None)
        if idx is not None:
            run.loop_nodes[idx] = node
        else:
            run.loop_nodes.append(node)
        run.updated_at = self._now_iso()
        self._store.save_run(run)
        return node

    def advance_to_phase3(self, run_id: str) -> ClosureRun:
        """Verify Phase 2 scenario decomposition exit criteria and enter Phase 3."""
        run = self._store.load_run(run_id)
        if run.phase != RunPhase.PHASE_2:
            raise RunStateError(f"Cannot advance to Phase 3 from {run.phase}", details={"run_id": run_id, "phase": str(run.phase)})
        if not run.test_cases:
            raise RunStateError("Phase 2 requires at least one TestCase before entering Phase 3")
        for tc in run.test_cases:
            self._validate_test_case(run, tc)
        covered_layers = {tc.layer for tc in run.test_cases}
        missing_layers = [str(d.layer) for d in run.layer_decisions if d.hit and d.layer != Layer.E2E and d.layer not in covered_layers]
        if missing_layers:
            raise RunStateError(f"Hit layers missing TestCase coverage: {missing_layers}", details={"missing_layers": missing_layers})
        run.phase = RunPhase.PHASE_3
        run.updated_at = self._now_iso()
        self._store.save_run(run)
        logger.info("Run '%s' advanced from Phase 2 to Phase 3", run_id)
        return run

    def check_traceability(self, run_id: str) -> TraceabilityReport:
        """Run bidirectional zero-orphan and zero-breakpoint checks for Phase 3."""
        run = self._store.load_run(run_id)
        req_ids = {req.req_id for req in run.requirements}
        chg_ids = {chg.chg_id for chg in run.changes}
        tc_by_id = {tc.case_id: tc for tc in run.test_cases}
        node_by_id = {node.node_id: node for node in run.loop_nodes}

        covered_reqs: set[str] = set()
        covered_chgs: set[str] = set()
        unmapped_cases: list[str] = []
        dangling: list[str] = []
        single_layer_violations: list[str] = []

        for tc in run.test_cases:
            if not tc.req_ids or not tc.chg_ids:
                unmapped_cases.append(tc.case_id)
            for rid in tc.req_ids:
                if rid in req_ids:
                    covered_reqs.add(rid)
                else:
                    dangling.append(f"{tc.case_id}->{rid}")
            for cid in tc.chg_ids:
                if cid in chg_ids:
                    covered_chgs.add(cid)
                else:
                    dangling.append(f"{tc.case_id}->{cid}")
            dim = self._matrix_repo.get_dimension(tc.sm_id)
            if dim is None or dim.layer != tc.layer:
                dangling.append(f"{tc.case_id}->{tc.sm_id}")

        orphan_reqs = tuple(sorted(req_ids - covered_reqs))
        orphan_chgs = tuple(sorted(chg_ids - covered_chgs))
        missing_loop_nodes: list[str] = []
        breakpoint_gaps: list[str] = []

        if not run.is_e2e_hit:
            for node in run.loop_nodes:
                single_layer_violations.append(f"E2E=否 禁止存在跨层节点 {node.node_id}")
            for tc in run.test_cases:
                if tc.layer == Layer.E2E:
                    single_layer_violations.append(f"E2E=否 禁止包含 E2E 分层用例 {tc.case_id}")
                if tc.loop_nodes != (SINGLE_LAYER_LOOP_NA_TEXT,):
                    single_layer_violations.append(
                        f"{tc.case_id} 在 E2E=否 模式下必须填写 '{SINGLE_LAYER_LOOP_NA_TEXT}'"
                    )
        else:
            if not run.loop_nodes:
                missing_loop_nodes.append("E2E=是 至少需要一条 LOOP-* 闭环链路节点")
            for tc in run.test_cases:
                if tc.is_single_layer:
                    continue
                for nid in tc.loop_nodes:
                    node = node_by_id.get(nid)
                    if node is None:
                        dangling.append(f"{tc.case_id}->{nid}")
                    elif tc.case_id not in node.case_ids:
                        dangling.append(f"{nid} missing back-link to {tc.case_id}")
            for node in run.loop_nodes:
                if not node.case_ids:
                    missing_loop_nodes.append(f"{node.node_id} 未绑定任何 TC-*")
                for cid in node.case_ids:
                    tc = tc_by_id.get(cid)
                    if tc is None:
                        dangling.append(f"{node.node_id}->{cid}")
                    elif node.node_id not in tc.loop_nodes:
                        dangling.append(f"{cid} missing forward-link to {node.node_id}")
                missing_dims = [dim for dim in BREAKPOINT_DIMENSIONS if dim not in node.breakpoints]
                invalid_dims = [dim for dim in BREAKPOINT_DIMENSIONS if dim in node.breakpoints and _breakpoint_value_invalid(node.breakpoints[dim])]
                if missing_dims or invalid_dims:
                    parts = ([f"缺少维度 {','.join(missing_dims)}"] if missing_dims else []) + ([f"存在断点/未闭环 {','.join(invalid_dims)}"] if invalid_dims else [])
                    breakpoint_gaps.append(f"{node.node_id}: {'; '.join(parts)}")
                elif node.closure_status in (LoopClosureStatus.BREAKPOINT, LoopClosureStatus.BLOCKED):
                    breakpoint_gaps.append(f"{node.node_id}: 闭环状态为 {node.closure_status}")

        missing_sm = {layer: tuple(d.sm_id for d in dims) for layer, dims in self.suggest_missing_dimensions(run_id).items()}
        return TraceabilityReport(
            orphan_reqs, orphan_chgs, tuple(sorted(set(unmapped_cases))), tuple(sorted(set(dangling))),
            tuple(missing_loop_nodes), tuple(breakpoint_gaps), tuple(single_layer_violations), missing_sm,
        )

    def finalize_phase3(self, run_id: str) -> ClosureRun:
        """Gate Phase 3 -> Phase 4 transition on a clean traceability report."""
        run = self._store.load_run(run_id)
        if run.phase != RunPhase.PHASE_3:
            raise RunStateError(f"Cannot finalize Phase 3 from {run.phase}", details={"run_id": run_id, "phase": str(run.phase)})
        report = self.check_traceability(run_id)
        if not report.is_clean:
            raise RunStateError(
                "Phase 3 traceability checks failed",
                details={
                    "orphan_req_ids": list(report.orphan_req_ids), "orphan_chg_ids": list(report.orphan_chg_ids),
                    "unmapped_case_ids": list(report.unmapped_case_ids), "dangling_refs": list(report.dangling_refs),
                    "missing_loop_nodes": list(report.missing_loop_nodes), "breakpoint_gaps": list(report.breakpoint_gaps),
                    "single_layer_violations": list(report.single_layer_violations),
                },
            )
        run.phase = RunPhase.PHASE_4
        run.updated_at = self._now_iso()
        self._store.save_run(run)
        logger.info("Run '%s' advanced from Phase 3 to Phase 4", run_id)
        return run

    def record_loopback(
        self, run_id: str, *, trigger_case_id: str, expanded_change_description: str,
        added_changes: Sequence[ChangeItem] = (), added_layer_hits: Mapping[Layer, str] | None = None,
        recomputed_sm_ids: Sequence[str] = (), added_cases: Sequence[TestCase] = (),
        target_phase: RunPhase = RunPhase.PHASE_1,
    ) -> LoopbackEvent:
        """Record a `Phase 4 -> Phase 1/2/3` loopback and expand hit layers if needed."""
        if target_phase not in _LOOPBACK_TARGET_PHASES:
            raise ValidationError(f"Loopback target_phase must be one of Phase 1/2/3, got '{target_phase}'")
        run = self._store.load_run(run_id)
        if trigger_case_id not in {tc.case_id for tc in run.test_cases}:
            raise ValidationError(f"Unknown trigger_case_id '{trigger_case_id}'")
        for sm_id in recomputed_sm_ids:
            self.validate_sm_id(sm_id)

        existing_chg_ids = {chg.chg_id for chg in run.changes}
        for chg in added_changes:
            if chg.chg_id in existing_chg_ids:
                raise ValidationError(f"Duplicate CHG ID in loopback: '{chg.chg_id}'")
            run.changes.append(chg)
            existing_chg_ids.add(chg.chg_id)
            if chg.req_ids:
                run.requirements = [
                    Requirement(r.req_id, r.description, r.acceptance_criteria, _append_unique(r.change_ids, chg.chg_id))
                    if r.req_id in chg.req_ids else r for r in run.requirements
                ]

        previously_hit = {dec.layer for dec in run.layer_decisions if dec.hit}
        expanded_layers: list[Layer] = []
        decision_map = {dec.layer: dec for dec in run.layer_decisions}
        inferred_map = {dec.layer: dec for dec in infer_layer_decisions([p for c in run.changes for p in c.files])}
        for layer, dec in list(decision_map.items()):
            if added_layer_hits and layer in added_layer_hits:
                decision_map[layer] = LayerDecision(layer, True, f"回退重编排新增命中：{added_layer_hits[layer].strip()}", dec.matrix_file)
                if layer not in previously_hit:
                    expanded_layers.append(layer)
            elif not dec.hit and inferred_map[layer].hit and added_changes:
                decision_map[layer] = LayerDecision(layer, True, f"回退变更自动扩大命中：{inferred_map[layer].reason}", dec.matrix_file)
                expanded_layers.append(layer)
        if expanded_layers:
            run.layer_decisions = [decision_map[dec.layer] for dec in run.layer_decisions]

        for tc in added_cases:
            self._validate_test_case(run, tc)
            idx = next((i for i, item in enumerate(run.test_cases) if item.case_id == tc.case_id), None)
            if idx is not None:
                run.test_cases[idx] = tc
            else:
                run.test_cases.append(tc)

        event = LoopbackEvent(
            round_no=len(run.loopback_events) + 1, trigger_case_id=trigger_case_id,
            expanded_change_description=expanded_change_description.strip(),
            added_chg_ids=tuple(c.chg_id for c in added_changes),
            recomputed_sm_ids=tuple(dict.fromkeys(recomputed_sm_ids)),
            added_case_ids=tuple(tc.case_id for tc in added_cases),
            expanded_layers=tuple(expanded_layers), rerun_result="待重跑", triggered_at=self._now_iso(),
        )
        run.loopback_events.append(event)
        run.phase = target_phase
        run.updated_at = self._now_iso()
        self._store.save_run(run)
        logger.warning("Loopback round %d recorded on run '%s' (target=%s, expanded_layers=%s)", event.round_no, run_id, target_phase, [str(x) for x in expanded_layers])
        return event

    def update_loopback_result(self, run_id: str, round_no: int, rerun_result: str) -> LoopbackEvent:
        """Update the rerun outcome of an existing `LoopbackEvent` after re-execution."""
        if not rerun_result.strip():
            raise ValidationError("rerun_result must be non-empty")
        run = self._store.load_run(run_id)
        idx = next((i for i, ev in enumerate(run.loopback_events) if ev.round_no == round_no), None)
        if idx is None:
            raise ValidationError(f"LoopbackEvent round {round_no} not found on run '{run_id}'")
        old = run.loopback_events[idx]
        updated = LoopbackEvent(
            old.round_no, old.trigger_case_id, old.expanded_change_description, old.added_chg_ids,
            old.recomputed_sm_ids, old.added_case_ids, old.expanded_layers, rerun_result.strip(), old.triggered_at,
        )
        run.loopback_events[idx] = updated
        run.updated_at = self._now_iso()
        self._store.save_run(run)
        return updated

    def _validate_test_case(self, run: ClosureRun, tc: TestCase) -> None:
        dim = self.validate_sm_id(tc.sm_id)
        if dim.layer != tc.layer:
            raise ValidationError(
                f"TestCase '{tc.case_id}' layer '{tc.layer}' does not match {tc.sm_id} layer '{dim.layer}'"
            )
        if not tc.req_ids or not tc.chg_ids:
            raise ValidationError(f"TestCase '{tc.case_id}' must reference at least one REQ-* and CHG-*")
        req_ids = {req.req_id for req in run.requirements}
        chg_ids = {chg.chg_id for chg in run.changes}
        missing_reqs = [rid for rid in tc.req_ids if rid not in req_ids]
        missing_chgs = [cid for cid in tc.chg_ids if cid not in chg_ids]
        if missing_reqs or missing_chgs:
            raise ValidationError(
                f"TestCase '{tc.case_id}' references unknown REQ/CHG IDs",
                details={"missing_reqs": missing_reqs, "missing_chgs": missing_chgs},
            )
        if tc.local_scope_id and tc.local_scope_id not in {scope.loc_id for scope in run.local_scopes}:
            raise ValidationError(f"TestCase '{tc.case_id}' references unknown local_scope_id '{tc.local_scope_id}'")
        if not run.is_e2e_hit:
            if tc.layer == Layer.E2E:
                raise ValidationError(f"E2E = 否 run prohibits E2E-layer TestCase '{tc.case_id}'")
            if tc.loop_nodes != (SINGLE_LAYER_LOOP_NA_TEXT,):
                raise ValidationError(
                    f"E2E = 否 run requires '{tc.case_id}' loop_nodes to be ('{SINGLE_LAYER_LOOP_NA_TEXT}',)"
                )
        elif not tc.loop_nodes:
            raise ValidationError(
                f"TestCase '{tc.case_id}' must specify LOOP-* nodes or '{SINGLE_LAYER_LOOP_NA_TEXT}'"
            )

    @staticmethod
    def _require_min_phase(run: ClosureRun, minimum: RunPhase, operation: str) -> None:
        if PHASE_ORDER.index(run.phase) < PHASE_ORDER.index(minimum):
            raise RunStateError(
                f"Cannot run {operation} while run '{run.run_id}' is in {run.phase} (requires >= {minimum})",
                details={"run_id": run.run_id, "phase": str(run.phase), "required": str(minimum)},
            )
