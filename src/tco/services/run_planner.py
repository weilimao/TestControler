"""Phase 1 workflow service: run initialization, planning, and readiness checks."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from pathlib import Path

from tco.core.constants import (
    GATE_SPECS,
    LAYER_MATRIX_FILES,
    LAYERS,
    TD_SPECS,
    ChangeType,
    GateStatus,
    Layer,
    RunPhase,
    TeardownStatus,
    WaiverFlag,
)
from tco.core.errors import MatrixParseError, RunStateError, ValidationError
from tco.core.models import (
    ChangeItem,
    ClosureRun,
    GateResult,
    LayerDecision,
    LocalTestScope,
    Requirement,
    TeardownItem,
)
from tco.core.protocols import ArtifactStore, ChangeInspector, Clock, MatrixRepository

logger = logging.getLogger(__name__)

_DEFAULT_UNHIT_REASON = "当前变更文件未涉及该测试层职责边界"
_DEFAULT_E2E_SINGLE_REASON = "显式指定 E2E = 否（纯单层变更，无跨层业务链路）"
_DEFAULT_E2E_HIT_REASON = "涉及跨层协同或业务闭环路径，需编排 LOOP-* 端到端链路"

LAYER_PATH_HINTS: dict[Layer, tuple[str, ...]] = {
    Layer.API: ("api", "route", "router", "endpoint", "controller", "openapi", "contract", "http"),
    Layer.DATA: ("data", "db", "sql", "migration", "schema", "repo", "repository", "store", "cache", "queue", "model"),
    Layer.FE: ("fe", "ui", "frontend", "web", "client", "view", "page", "component", "widget", "style", "css"),
    Layer.BE: ("be", "backend", "service", "domain", "core", "worker", "handler", "logic", "engine", "usecase"),
    Layer.E2E: ("e2e", "loop", "workflow", "journey", "integration"),
}


def normalize_rel_paths(paths: Sequence[str]) -> tuple[str, ...]:
    """Normalize workspace-relative paths to deduplicated sorted POSIX form."""
    normalized = {
        raw.strip().replace("\\", "/").lstrip("./")
        for raw in paths
        if raw.strip()
    }
    return tuple(sorted(normalized))


def _canonical_matrix_ref(layer: Layer) -> str:
    return f"references/{LAYER_MATRIX_FILES[layer]}"


def _tokens_for_path(path: str) -> set[str]:
    lowered = path.lower().replace("\\", "/")
    parts = [part for part in lowered.split("/") if part]
    tokens: set[str] = set()
    for part in parts:
        stem = part.rsplit(".", 1)[0]
        tokens.add(stem)
        for chunk in stem.replace("-", "_").split("_"):
            if chunk:
                tokens.add(chunk)
    return tokens


def infer_layer_decisions(
    changed_files: Sequence[str],
    *,
    e2e_hit: bool | None = None,
    overrides: Mapping[Layer, tuple[bool, str]] | None = None,
) -> list[LayerDecision]:
    """Infer explicit five-layer hit/miss decisions from workspace file paths."""
    normalized = normalize_rel_paths(changed_files)
    matched: dict[Layer, list[str]] = {layer: [] for layer in LAYERS}
    for path in normalized:
        tokens = _tokens_for_path(path)
        for layer, hints in LAYER_PATH_HINTS.items():
            if tokens.intersection(hints):
                matched[layer].append(path)

    non_e2e_hits = [layer for layer in LAYERS if layer != Layer.E2E and matched[layer]]
    override_map = overrides or {}
    decisions: list[LayerDecision] = []

    for layer in LAYERS:
        if layer in override_map:
            hit, reason = override_map[layer]
        elif layer == Layer.E2E:
            if e2e_hit is False:
                hit, reason = False, _DEFAULT_E2E_SINGLE_REASON
            elif e2e_hit is True:
                hit, reason = True, _DEFAULT_E2E_HIT_REASON
            elif matched[Layer.E2E]:
                sample = ", ".join(matched[Layer.E2E][:5])
                hit, reason = True, f"命中跨层/闭环路径：{sample}"
            elif len(non_e2e_hits) >= 2:
                joined = ", ".join(str(item) for item in non_e2e_hits)
                hit, reason = True, f"同时命中多个分层（{joined}），需核验跨层业务闭环"
            else:
                hit, reason = False, "仅涉及单层或未识别跨层影响，默认 E2E = 否"
        elif matched[layer]:
            sample = ", ".join(matched[layer][:5])
            hit, reason = True, f"命中变更文件：{sample}"
        else:
            hit, reason = False, _DEFAULT_UNHIT_REASON

        decisions.append(
            LayerDecision(
                layer=layer,
                hit=hit,
                reason=reason,
                matrix_file=_canonical_matrix_ref(layer),
            )
        )
    return decisions


def build_default_teardown_items() -> list[TeardownItem]:
    """Initialize all `TD-01`..`TD-08` items in honest `BLOCKED` pending state."""
    return [
        TeardownItem(
            td_id=spec.td_id,
            category=spec.category,
            action_description=spec.default_action,
            verification_action=spec.default_verification,
            status=TeardownStatus.BLOCKED,
            waiver_flag=WaiverFlag.NONE,
        )
        for spec in TD_SPECS
    ]


def build_default_gate_results() -> list[GateResult]:
    """Initialize all `GATE-01`..`GATE-10` items in honest `BLOCKED` pending state."""
    return [
        GateResult(
            gate_id=spec.gate_id,
            dimension=spec.dimension,
            criteria=spec.criteria,
            status=GateStatus.BLOCKED,
            evidence_summary="待 Phase 5 门禁评估",
            remediation="完成前置阶段与局部执行后重新评估门禁",
        )
        for spec in GATE_SPECS
    ]


def _next_id(prefix: str, existing: Sequence[str]) -> str:
    nums = [int(x[len(prefix) + 1 :]) for x in existing if x.startswith(f"{prefix}-") and x[len(prefix) + 1 :].isdigit()]
    return f"{prefix}-{max(nums, default=0) + 1:02d}"


def _append_unique(items: tuple[str, ...], value: str) -> tuple[str, ...]:
    return items if value in items else (*items, value)


class RunPlannerService:
    """Orchestrates Phase 1 planning, change ingestion, and readiness checks."""

    def __init__(self, store: ArtifactStore, change_inspector: ChangeInspector, clock: Clock, matrix_repo: MatrixRepository) -> None:
        self._store = store
        self._change_inspector = change_inspector
        self._clock = clock
        self._matrix_repo = matrix_repo

    def init_run(
        self, *, run_id: str, task_name: str, owner: str, workspace: Path,
        acceptance_baseline: str, branch_or_scope: str = "", detect_changes: bool = True,
        changed_files: Sequence[str] | None = None, base_ref: str | None = None,
        excluded_global_scope: str = "", exclusion_reason: str = "",
        e2e_hit: bool | None = None, auto_register_change: bool = False,
    ) -> ClosureRun:
        """Create a new `ClosureRun` with isolation prefix and default checklists."""
        if self._store.run_exists(run_id):
            raise RunStateError(f"Run '{run_id}' already exists", details={"run_id": run_id})

        is_repo = self._change_inspector.is_repository(workspace)
        scope_label = branch_or_scope.strip() or (
            (self._change_inspector.current_branch(workspace) if is_repo else None) or "manual-scope"
        )
        ingested: tuple[str, ...] = ()
        if changed_files is not None:
            ingested = normalize_rel_paths(changed_files)
        elif detect_changes and is_repo:
            ingested = normalize_rel_paths(self._change_inspector.detect_changed_files(workspace, base_ref=base_ref))
        elif detect_changes:
            logger.warning("Workspace '%s' is not a VCS repository; skipping auto change detection", workspace)

        now_iso = self._clock.now_iso()
        run = ClosureRun(
            run_id=run_id, task_name=task_name, created_at=now_iso, updated_at=now_iso,
            owner=owner, branch_or_scope=scope_label, acceptance_baseline=acceptance_baseline,
            workspace=str(workspace.resolve()), phase=RunPhase.PHASE_1, isolation_prefix=f"tco-{run_id}-",
            excluded_global_scope=excluded_global_scope.strip(), exclusion_reason=exclusion_reason.strip(),
            layer_decisions=infer_layer_decisions(ingested, e2e_hit=e2e_hit),
            teardown_items=build_default_teardown_items(), gate_results=build_default_gate_results(),
        )
        if auto_register_change and ingested:
            run.changes.append(ChangeItem("CHG-01", ingested, ChangeType.MODIFY, "Phase 1 初始探测变更文件集", "待结合需求说明细化跨层影响边界"))
        self._store.save_run(run)
        logger.info("Initialized run '%s' (prefix=%s, detected_files=%d)", run_id, run.isolation_prefix, len(ingested))
        return run

    def register_requirement(
        self, run_id: str, *, req_id: str, description: str,
        acceptance_criteria: str, change_ids: Sequence[str] = (), replace: bool = False,
    ) -> Requirement:
        """Add or update a `REQ-*` entry and sync matching `CHG-*` back-references."""
        if not acceptance_criteria.strip():
            raise ValidationError(f"Requirement {req_id} acceptance_criteria must be non-empty")
        run = self._store.load_run(run_id)
        unique_chg_ids = tuple(dict.fromkeys(change_ids))
        req = Requirement(req_id=req_id, description=description.strip(), acceptance_criteria=acceptance_criteria.strip(), change_ids=unique_chg_ids)
        self._upsert_item(run.requirements, req, lambda item: item.req_id == req_id, replace, f"Requirement '{req_id}'", {"req_id": req_id})
        if unique_chg_ids:
            run.changes = [
                ChangeItem(c.chg_id, c.files, c.change_type, c.summary, c.boundary_note, _append_unique(c.req_ids, req_id))
                if c.chg_id in unique_chg_ids else c for c in run.changes
            ]
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return req

    def register_change(
        self, run_id: str, *, chg_id: str, files: Sequence[str], change_type: ChangeType,
        summary: str, boundary_note: str = "", req_ids: Sequence[str] = (), replace: bool = False,
    ) -> ChangeItem:
        """Add or update a `CHG-*` entry and sync matching `REQ-*` back-references."""
        run = self._store.load_run(run_id)
        unique_req_ids = tuple(dict.fromkeys(req_ids))
        change = ChangeItem(
            chg_id=chg_id, files=normalize_rel_paths(files), change_type=change_type,
            summary=summary.strip(), boundary_note=boundary_note.strip(), req_ids=unique_req_ids,
        )
        self._upsert_item(run.changes, change, lambda item: item.chg_id == chg_id, replace, f"ChangeItem '{chg_id}'", {"chg_id": chg_id})
        if unique_req_ids:
            run.requirements = [
                Requirement(r.req_id, r.description, r.acceptance_criteria, _append_unique(r.change_ids, chg_id))
                if r.req_id in unique_req_ids else r for r in run.requirements
            ]
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return change

    def ingest_changed_files(
        self, run_id: str, *, base_ref: str | None = None, files: Sequence[str] | None = None,
        change_type: ChangeType = ChangeType.MODIFY, summary: str = "自动识别的变更文件",
        boundary_note: str = "", req_ids: Sequence[str] = (), e2e_hit: bool | None = None,
    ) -> tuple[ChangeItem | None, tuple[str, ...]]:
        """Ingest newly changed files into a new `CHG-*` item and refresh layer decisions."""
        run = self._store.load_run(run_id)
        if files is not None:
            candidate = normalize_rel_paths(files)
        elif self._change_inspector.is_repository(Path(run.workspace)):
            candidate = normalize_rel_paths(self._change_inspector.detect_changed_files(Path(run.workspace), base_ref=base_ref))
        else:
            logger.warning("Run '%s' workspace is not a VCS repository; no files ingested", run_id)
            return None, ()

        existing = {path for chg in run.changes for path in chg.files}
        new_files = tuple(path for path in candidate if path not in existing)
        created: ChangeItem | None = None
        if new_files:
            chg_id = _next_id("CHG", [chg.chg_id for chg in run.changes])
            created = self.register_change(
                run_id, chg_id=chg_id, files=new_files, change_type=change_type,
                summary=summary, boundary_note=boundary_note, req_ids=req_ids,
            )
            run = self._store.load_run(run_id)
        run.layer_decisions = infer_layer_decisions([p for c in run.changes for p in c.files], e2e_hit=e2e_hit)
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return created, new_files

    def compute_layer_decisions(
        self, run_id: str, *, e2e_hit: bool | None = None,
        overrides: Mapping[Layer, tuple[bool, str]] | None = None,
    ) -> list[LayerDecision]:
        """Recompute and persist five-layer decisions from registered `CHG-*` files."""
        run = self._store.load_run(run_id)
        decisions = infer_layer_decisions([p for c in run.changes for p in c.files], e2e_hit=e2e_hit, overrides=overrides)
        run.layer_decisions = decisions
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return list(decisions)

    def set_layer_decisions(self, run_id: str, decisions: Sequence[LayerDecision], *, single_layer_only: bool = False) -> list[LayerDecision]:
        """Persist explicit `LayerDecision` rows covering all five layers."""
        seen = [dec.layer for dec in decisions]
        if len(seen) != len(set(seen)):
            raise ValidationError("Duplicate LayerDecision entries provided")
        missing = [layer for layer in LAYERS if layer not in seen]
        if missing:
            raise ValidationError(f"Missing LayerDecision entries for: {[str(x) for x in missing]}", details={"missing_layers": [str(x) for x in missing]})
        if single_layer_only:
            if any(dec.layer == Layer.E2E and dec.hit for dec in decisions):
                raise ValidationError("single_layer_only mode requires E2E = 否 (hit=False)")
            non_e2e_hits = [dec.layer for dec in decisions if dec.layer != Layer.E2E and dec.hit]
            if len(non_e2e_hits) > 1:
                raise ValidationError("single_layer_only mode permits at most one hit non-E2E layer", details={"hit_layers": [str(x) for x in non_e2e_hits]})

        run = self._store.load_run(run_id)
        run.layer_decisions = sorted(decisions, key=lambda dec: LAYERS.index(dec.layer))
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return list(run.layer_decisions)

    def set_local_scopes(
        self, run_id: str, scopes: Sequence[LocalTestScope], *,
        excluded_global_scope: str, exclusion_reason: str,
    ) -> list[LocalTestScope]:
        """Persist targeted local execution scopes and global-suite exclusion rationale."""
        if not scopes:
            raise ValidationError("At least one LocalTestScope entry is required")
        if len({s.loc_id for s in scopes}) != len(scopes):
            raise ValidationError("Duplicate LocalTestScope IDs provided")
        if not excluded_global_scope.strip() or not exclusion_reason.strip():
            raise ValidationError("excluded_global_scope and exclusion_reason must be non-empty")
        run = self._store.load_run(run_id)
        run.local_scopes = list(scopes)
        run.excluded_global_scope = excluded_global_scope.strip()
        run.exclusion_reason = exclusion_reason.strip()
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return list(run.local_scopes)

    def validate_phase1_ready(self, run_id: str, *, advance_to_phase2: bool = False) -> list[str]:
        """Validate Phase 1 exit criteria and optionally advance run to Phase 2."""
        run = self._store.load_run(run_id)
        issues: list[str] = []
        if not run.requirements:
            issues.append("Phase 1 缺少 REQ-* 需求登记")
        if not run.changes:
            issues.append("Phase 1 缺少 CHG-* 变更登记")
        req_ids = {r.req_id for r in run.requirements}
        chg_ids = {c.chg_id for c in run.changes}
        for req in run.requirements:
            if not req.change_ids:
                issues.append(f"{req.req_id} 未关联任何 CHG-*")
            issues.extend(f"{req.req_id} 引用了不存在的变更 {cid}" for cid in req.change_ids if cid not in chg_ids)
        for chg in run.changes:
            if not chg.req_ids:
                issues.append(f"{chg.chg_id} 未关联任何 REQ-*")
            issues.extend(f"{chg.chg_id} 引用了不存在的需求 {rid}" for rid in chg.req_ids if rid not in req_ids)

        hit_layers = [dec.layer for dec in run.layer_decisions if dec.hit]
        if {dec.layer for dec in run.layer_decisions} != set(LAYERS):
            issues.append("五层判定表未完整覆盖 BE/FE/API/DATA/E2E")
        if not hit_layers:
            issues.append("至少需要命中一个测试分层")
        for layer in hit_layers:
            try:
                if not self._matrix_repo.load_layer(layer):
                    issues.append(f"命中分层 {layer} 对应的场景矩阵为空")
            except MatrixParseError as exc:
                issues.append(f"命中分层 {layer} 场景矩阵加载失败：{exc.message}")
        if not run.local_scopes:
            issues.append("Phase 1 缺少局部执行范围 LOC-*")
        if not run.excluded_global_scope.strip() or not run.exclusion_reason.strip():
            issues.append("Phase 1 缺少排除全局测试的范围说明或理由")
        if len(run.teardown_items) != len(TD_SPECS):
            issues.append("TD-01..08 清理清单未完整初始化")
        if len(run.gate_results) != len(GATE_SPECS):
            issues.append("GATE-01..10 门禁清单未完整初始化")

        if advance_to_phase2:
            if issues:
                raise RunStateError("Phase 1 exit criteria not satisfied", details={"run_id": run_id, "issues": issues})
            if run.phase == RunPhase.PHASE_1:
                run.phase = RunPhase.PHASE_2
                run.updated_at = self._clock.now_iso()
                self._store.save_run(run)
                logger.info("Run '%s' advanced from Phase 1 to Phase 2", run_id)
        return issues

    @staticmethod
    def _upsert_item(items: list[object], new_item: object, pred: object, replace: bool, label: str, details: dict[str, str]) -> None:
        idx = next((i for i, existing in enumerate(items) if pred(existing)), None)
        if idx is not None:
            if not replace:
                raise ValidationError(f"{label} already exists", details=details)
            items[idx] = new_item
        else:
            items.append(new_item)
