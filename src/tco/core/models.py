"""Strict typed domain models with invariant validation and JSON serialization."""

from __future__ import annotations

import re
import types
from collections.abc import Mapping, Sequence
from dataclasses import MISSING, dataclass, field, fields, is_dataclass
from enum import StrEnum
from typing import Any, Union, get_args, get_origin, get_type_hints

from tco.core.constants import (
    BREAKPOINT_DIMENSIONS, CHG_ID_PATTERN, GATE_ID_PATTERN, LOC_ID_PATTERN,
    LOOP_ID_PATTERN, LOOP_NODE_ID_PATTERN, REQ_ID_PATTERN, RUB_ID_PATTERN,
    RUN_ID_PATTERN, SCHEMA_VERSION, SINGLE_LAYER_LOOP_NA_TEXT, SM_ID_PATTERN,
    TC_ID_PATTERN, TD_ID_PATTERN, TD_NA_PREFIX, AuditSeverity, AuditVerdict,
    CaseStatus, ChangeType, GateStatus, InstallScope, Layer, LoopClosureStatus,
    OverallVerdict, RunPhase, ScenarioCategory, TeardownStatus, WaiverFlag,
)
from tco.core.errors import ValidationError

_HINT_CACHE: dict[type[Any], dict[str, Any]] = {}


def _to_plain(value: Any) -> Any:
    """Recursively convert dataclasses, enums, and containers to JSON-safe values."""
    if isinstance(value, StrEnum):
        return str(value)
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _to_plain(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, (list, tuple)):
        return [_to_plain(item) for item in value]
    if isinstance(value, dict):
        return {str(k): _to_plain(v) for k, v in value.items()}
    return value


def _decode(value: Any, tp: Any, path: str) -> Any:
    """Strictly decode a JSON-compatible value against a resolved type annotation."""
    origin, args = get_origin(tp), get_args(tp)
    if origin in (Union, types.UnionType):
        if type(None) in args and value is None:
            return None
        non_none = [a for a in args if a is not type(None)]
        if len(non_none) == 1:
            return _decode(value, non_none[0], path)
    if tp is Any:
        return value
    if tp is str and not isinstance(value, str):
        raise ValidationError(f"Field '{path}' must be a string", details={"field": path})
    if tp is int and (isinstance(value, bool) or not isinstance(value, int)):
        raise ValidationError(f"Field '{path}' must be an integer", details={"field": path})
    if tp is bool and not isinstance(value, bool):
        raise ValidationError(f"Field '{path}' must be a boolean", details={"field": path})
    if tp in (str, int, bool):
        return value
    if isinstance(tp, type) and issubclass(tp, StrEnum):
        if isinstance(value, tp):
            return value
        if not isinstance(value, str):
            raise ValidationError(f"Field '{path}' must be a {tp.__name__}", details={"field": path})
        try:
            return tp(value)
        except ValueError as exc:
            raise ValidationError(f"Invalid {tp.__name__} '{value}' for '{path}'", details={"field": path}) from exc
    if isinstance(tp, type) and is_dataclass(tp):
        return _from_plain(tp, value)
    if origin in (tuple, list):
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
            raise ValidationError(f"Field '{path}' must be a sequence", details={"field": path})
        items = [_decode(x, args[0] if args else Any, f"{path}[{i}]") for i, x in enumerate(value)]
        return tuple(items) if origin is tuple else items
    if origin is dict:
        if not isinstance(value, Mapping):
            raise ValidationError(f"Field '{path}' must be a mapping", details={"field": path})
        kt, vt = args if len(args) == 2 else (Any, Any)
        return {_decode(k, kt, path): _decode(v, vt, f"{path}.{k}") for k, v in value.items()}
    return value


def _from_plain(cls: type[Any], data: Any) -> Any:
    """Validate and instantiate dataclass `cls` from a raw mapping."""
    if not isinstance(data, Mapping):
        raise ValidationError(f"{cls.__name__} must be a mapping")
    hints = _HINT_CACHE.get(cls)
    if hints is None:
        hints = get_type_hints(cls)
        _HINT_CACHE[cls] = hints
    kwargs: dict[str, Any] = {}
    for f in fields(cls):
        if f.name in data:
            kwargs[f.name] = _decode(data[f.name], hints[f.name], f"{cls.__name__}.{f.name}")
        elif f.default is MISSING and f.default_factory is MISSING:
            raise ValidationError(f"Missing required field '{f.name}' on {cls.__name__}", details={"field": f.name})
    return cls(**kwargs)


def _chk_id(value: str, pattern: re.Pattern[str], label: str) -> None:
    if not pattern.fullmatch(value):
        raise ValidationError(f"Invalid {label}: '{value}'", details={"id": value, "pattern": pattern.pattern})


def _chk_ids(values: Sequence[str], pattern: re.Pattern[str], label: str) -> None:
    for value in values:
        _chk_id(value, pattern, label)


def _chk_non_empty(value: str, label: str) -> None:
    if not value.strip():
        raise ValidationError(f"{label} must be non-empty")


class _JsonModel:
    """Shared mixin providing recursive `to_dict` and strict `from_dict`."""

    def to_dict(self) -> dict[str, Any]:
        return _to_plain(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Any:
        return _from_plain(cls, data)


@dataclass(frozen=True)
class Requirement(_JsonModel):
    """Normalized Phase 1 requirement entry (`REQ-NN`)."""
    req_id: str; description: str; acceptance_criteria: str; change_ids: tuple[str, ...] = ()
    def __post_init__(self) -> None:
        _chk_id(self.req_id, REQ_ID_PATTERN, "REQ ID")
        _chk_non_empty(self.description, "Requirement description")
        _chk_ids(self.change_ids, CHG_ID_PATTERN, "CHG ID")


@dataclass(frozen=True)
class ChangeItem(_JsonModel):
    """Normalized Phase 1 code or config change item (`CHG-NN`)."""
    chg_id: str; files: tuple[str, ...]; change_type: ChangeType; summary: str
    boundary_note: str = ""; req_ids: tuple[str, ...] = ()
    def __post_init__(self) -> None:
        _chk_id(self.chg_id, CHG_ID_PATTERN, "CHG ID")
        if not self.files:
            raise ValidationError(f"ChangeItem {self.chg_id} must list at least one file")
        _chk_non_empty(self.summary, f"ChangeItem {self.chg_id} summary")
        _chk_ids(self.req_ids, REQ_ID_PATTERN, "REQ ID")


@dataclass(frozen=True)
class LayerDecision(_JsonModel):
    """Phase 1 hit/miss decision for one of the five standardized layers."""
    layer: Layer; hit: bool; reason: str; matrix_file: str
    def __post_init__(self) -> None:
        _chk_non_empty(self.reason, f"LayerDecision({self.layer}).reason")
        _chk_non_empty(self.matrix_file, f"LayerDecision({self.layer}).matrix_file")


@dataclass(frozen=True)
class ScenarioDimension(_JsonModel):
    """Parsed row from `references/scenario-matrix-*.md` (`SM-<LAYER>-<NN>`)."""
    sm_id: str; layer: Layer; title: str; test_points: str; min_assertions: str; common_blind_spots: str
    def __post_init__(self) -> None:
        _chk_id(self.sm_id, SM_ID_PATTERN, "SM ID")
        if not self.sm_id.startswith(f"SM-{self.layer}-"):
            raise ValidationError(f"SM ID '{self.sm_id}' does not match layer '{self.layer}'")
        _chk_non_empty(self.title, f"{self.sm_id} title")


@dataclass(frozen=True)
class LocalTestScope(_JsonModel):
    """Targeted local execution entry (`LOC-NN`) from Phase 1 plan."""
    loc_id: str; layer: Layer; target_selector: str; command: str; prerequisites: str = ""
    def __post_init__(self) -> None:
        _chk_id(self.loc_id, LOC_ID_PATTERN, "LOC ID")
        _chk_non_empty(self.target_selector, f"{self.loc_id} target_selector")
        _chk_non_empty(self.command, f"{self.loc_id} command")


@dataclass(frozen=True)
class CommandResult(_JsonModel):
    """Structured subprocess execution result returned by `CommandExecutor`."""
    argv: tuple[str, ...]; exit_code: int; stdout: str; stderr: str; duration_ms: int; timed_out: bool = False
    def __post_init__(self) -> None:
        if self.duration_ms < 0:
            raise ValidationError("CommandResult duration_ms cannot be negative")


@dataclass(frozen=True)
class LoopNode(_JsonModel):
    """One forward (`Sn`) or exception/compensation (`En`) business loop node."""
    node_id: str; loop_id: str; loop_name: str; action_and_transition: str
    case_ids: tuple[str, ...] = (); breakpoints: dict[str, str] = field(default_factory=dict)
    closure_status: LoopClosureStatus = LoopClosureStatus.NA; is_exception: bool | None = None
    def __post_init__(self) -> None:
        _chk_id(self.loop_id, LOOP_ID_PATTERN, "LOOP ID")
        _chk_id(self.node_id, LOOP_NODE_ID_PATTERN, "LOOP node ID")
        if not self.node_id.startswith(f"{self.loop_id}-"):
            raise ValidationError(f"Node '{self.node_id}' does not belong to '{self.loop_id}'")
        _chk_ids(self.case_ids, TC_ID_PATTERN, "TC ID")
        unknown = set(self.breakpoints.keys()) - set(BREAKPOINT_DIMENSIONS)
        if unknown:
            raise ValidationError(f"Unknown breakpoint dimensions: {sorted(unknown)}")
        if self.is_exception is None:
            object.__setattr__(self, "is_exception", "-E" in self.node_id)


@dataclass(frozen=True)
class EvidenceRecord(_JsonModel):
    """Real (or explicitly marked simulated) execution evidence for a `TC-*`."""
    command: str; exit_code: int; observed_output: str; assertion_conclusion: str; executed_at: str
    duration_ms: int = 0; is_simulated: bool = False
    def __post_init__(self) -> None:
        _chk_non_empty(self.command, "EvidenceRecord command")
        _chk_non_empty(self.executed_at, "EvidenceRecord executed_at")
        if self.duration_ms < 0:
            raise ValidationError("EvidenceRecord duration_ms cannot be negative")


@dataclass(frozen=True)
class TestCase(_JsonModel):
    """Executable test case covering all 12 fields of `test-case-spec.md`."""
    case_id: str; req_ids: tuple[str, ...]; chg_ids: tuple[str, ...]; sm_id: str
    loop_nodes: tuple[str, ...]; layer: Layer; category: ScenarioCategory
    preconditions: str; steps: str; expected_assertions: str; cleanup_action: str
    status: CaseStatus = CaseStatus.BLOCKED; evidence: EvidenceRecord | None = None
    local_scope_id: str = ""; waived: bool = False
    def __post_init__(self) -> None:
        _chk_id(self.case_id, TC_ID_PATTERN, "TC ID")
        if not self.case_id.startswith(f"TC-{self.layer}-"):
            raise ValidationError(f"Case ID '{self.case_id}' does not match layer '{self.layer}'")
        _chk_id(self.sm_id, SM_ID_PATTERN, "SM ID")
        _chk_ids(self.req_ids, REQ_ID_PATTERN, "REQ ID")
        _chk_ids(self.chg_ids, CHG_ID_PATTERN, "CHG ID")
        if SINGLE_LAYER_LOOP_NA_TEXT in self.loop_nodes and len(self.loop_nodes) > 1:
            raise ValidationError(f"TestCase {self.case_id} cannot mix '{SINGLE_LAYER_LOOP_NA_TEXT}' with LOOP nodes")
        _chk_ids([n for n in self.loop_nodes if n != SINGLE_LAYER_LOOP_NA_TEXT], LOOP_NODE_ID_PATTERN, "LOOP node ID")
        if self.local_scope_id:
            _chk_id(self.local_scope_id, LOC_ID_PATTERN, "LOC ID")

    @property
    def is_single_layer(self) -> bool:
        return not self.loop_nodes or self.loop_nodes == (SINGLE_LAYER_LOOP_NA_TEXT,)


@dataclass(frozen=True)
class TeardownItem(_JsonModel):
    """One row of `TD-01`..`TD-08` from `teardown-and-gate-checklist.md`."""
    td_id: str; category: str; action_description: str; verification_action: str
    status: TeardownStatus = TeardownStatus.BLOCKED; waiver_flag: WaiverFlag = WaiverFlag.NONE; na_reason: str = ""
    def __post_init__(self) -> None:
        _chk_id(self.td_id, TD_ID_PATTERN, "TD ID")
        _chk_non_empty(self.category, f"{self.td_id} category")
        if self.status == TeardownStatus.NA and not self.na_reason.strip() and not self.action_description.startswith(TD_NA_PREFIX):
            raise ValidationError(f"{self.td_id} marked N/A must supply an explicit reason")
        if self.status == TeardownStatus.WAIVED and self.waiver_flag != WaiverFlag.USER_WAIVED:
            raise ValidationError(f"{self.td_id} marked WAIVED must set waiver_flag='{WaiverFlag.USER_WAIVED}'")
        if self.waiver_flag == WaiverFlag.USER_WAIVED and self.status != TeardownStatus.WAIVED:
            raise ValidationError(f"{self.td_id} with waiver_flag='{WaiverFlag.USER_WAIVED}' must have status WAIVED")


@dataclass(frozen=True)
class WaiverRecord(_JsonModel):
    """Five-element explicit user waiver record (plus cascaded gate targets)."""
    target_id: str; reason: str; impact_scope: str; approved_by: str
    source_instruction: str; residual_risk: str; recorded_at: str; cascaded_gates: tuple[str, ...] = ()
    def __post_init__(self) -> None:
        for name in ("target_id", "reason", "impact_scope", "approved_by", "source_instruction", "residual_risk", "recorded_at"):
            _chk_non_empty(getattr(self, name), f"WaiverRecord.{name}")
        if not any(p.fullmatch(self.target_id) for p in (TD_ID_PATTERN, GATE_ID_PATTERN, TC_ID_PATTERN)):
            raise ValidationError(f"Invalid waiver target_id: '{self.target_id}' (expected TD-*, GATE-*, or TC-*)")
        _chk_ids(self.cascaded_gates, GATE_ID_PATTERN, "GATE ID")


@dataclass(frozen=True)
class GateResult(_JsonModel):
    """Evaluated result for one gate (`GATE-01`..`GATE-10`)."""
    gate_id: str; dimension: str; criteria: str; status: GateStatus; evidence_summary: str
    blocking_ids: tuple[str, ...] = (); remediation: str = ""
    def __post_init__(self) -> None:
        _chk_id(self.gate_id, GATE_ID_PATTERN, "GATE ID")
        _chk_non_empty(self.dimension, f"{self.gate_id} dimension")


@dataclass(frozen=True)
class LoopbackEvent(_JsonModel):
    """Recorded `Phase 4 -> Phase 1/2/3` re-orchestration event."""
    round_no: int; trigger_case_id: str; expanded_change_description: str
    added_chg_ids: tuple[str, ...] = (); recomputed_sm_ids: tuple[str, ...] = ()
    added_case_ids: tuple[str, ...] = (); expanded_layers: tuple[Layer, ...] = ()
    rerun_result: str = "待重跑"; triggered_at: str = ""
    def __post_init__(self) -> None:
        if self.round_no < 1:
            raise ValidationError("LoopbackEvent round_no must be >= 1")
        _chk_id(self.trigger_case_id, TC_ID_PATTERN, "TC ID")
        _chk_non_empty(self.expanded_change_description, "LoopbackEvent description")
        _chk_ids(self.added_chg_ids, CHG_ID_PATTERN, "CHG ID")
        _chk_ids(self.recomputed_sm_ids, SM_ID_PATTERN, "SM ID")
        _chk_ids(self.added_case_ids, TC_ID_PATTERN, "TC ID")


@dataclass
class ClosureRun(_JsonModel):
    """Aggregate root persisted as `.tco/runs/<run_id>/run.json`."""
    run_id: str; task_name: str; created_at: str; updated_at: str
    owner: str; branch_or_scope: str; acceptance_baseline: str; workspace: str
    schema_version: str = SCHEMA_VERSION; phase: RunPhase = RunPhase.PHASE_1
    isolation_prefix: str = ""; excluded_global_scope: str = ""; exclusion_reason: str = ""
    requirements: list[Requirement] = field(default_factory=list)
    changes: list[ChangeItem] = field(default_factory=list)
    layer_decisions: list[LayerDecision] = field(default_factory=list)
    local_scopes: list[LocalTestScope] = field(default_factory=list)
    test_cases: list[TestCase] = field(default_factory=list)
    loop_nodes: list[LoopNode] = field(default_factory=list)
    teardown_items: list[TeardownItem] = field(default_factory=list)
    waivers: list[WaiverRecord] = field(default_factory=list)
    gate_results: list[GateResult] = field(default_factory=list)
    loopback_events: list[LoopbackEvent] = field(default_factory=list)
    overall_verdict: OverallVerdict = OverallVerdict.BLOCKED_REJECTED
    signed_off_at: str = ""; signed_off_by: str = ""; residual_notes: str = ""
    def __post_init__(self) -> None:
        _chk_id(self.run_id, RUN_ID_PATTERN, "run ID")
        _chk_non_empty(self.task_name, "ClosureRun.task_name")

    @property
    def is_e2e_hit(self) -> bool:
        return any(dec.layer == Layer.E2E and dec.hit for dec in self.layer_decisions)


@dataclass(frozen=True)
class AuditCheckResult(_JsonModel):
    """Single objective binary rubric result (`RUB-01`..`RUB-30`)."""
    check_id: str; severity: AuditSeverity; passed: bool; evidence: str
    defect_detail: str = ""; file_path: str = ""
    def __post_init__(self) -> None:
        _chk_id(self.check_id, RUB_ID_PATTERN, "RUB ID")
        _chk_non_empty(self.evidence, f"{self.check_id} evidence")


@dataclass(frozen=True)
class AuditReport(_JsonModel):
    """Aggregated rubric audit report covering the 15 Skill package files."""
    target_root: str; audited_at: str; verdict: AuditVerdict; checks: tuple[AuditCheckResult, ...]
    critical_passed: int; critical_total: int; standard_passed: int; standard_total: int
    metrics: dict[str, int] = field(default_factory=dict); scanned_files: tuple[str, ...] = ()


@dataclass(frozen=True)
class InstallPlan(_JsonModel):
    """Dry-run or executed deployment plan for installing the Skill directory."""
    source_dir: str; target_dir: str; scope: InstallScope; file_count: int
    files_to_copy: tuple[str, ...]; will_overwrite: bool = False; dry_run: bool = True
    existing_files: tuple[str, ...] = ()
