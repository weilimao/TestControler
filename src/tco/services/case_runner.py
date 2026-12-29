"""Phase 4 workflow service: targeted execution, evidence, and scope-drift checks."""

from __future__ import annotations

import hashlib
import logging
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from tco.core.constants import (
    DEFAULT_COMMAND_TIMEOUT_SECONDS,
    CaseStatus,
    Layer,
    LoopClosureStatus,
    RunPhase,
)
from tco.core.errors import PathSecurityError, RunStateError, UnsafeCommandError, ValidationError
from tco.core.models import ClosureRun, CommandResult, EvidenceRecord, LoopNode, TestCase
from tco.core.protocols import ArtifactStore, ChangeInspector, Clock, CommandExecutor
from tco.services.run_planner import normalize_rel_paths

logger = logging.getLogger(__name__)

_MAX_OUTPUT_SUMMARY_CHARS = 2000


@dataclass(frozen=True)
class CaseExecutionOutcome:
    """Structured result returned for one executed (or blocked) `TC-*`."""

    case_id: str
    status: CaseStatus
    command: str
    exit_code: int
    duration_ms: int
    output_sha256: str
    observed_output: str
    assertion_conclusion: str
    error_reason: str = ""


@dataclass(frozen=True)
class ScopeDriftReport:
    """Comparison of Phase 1 registered `CHG-*` files against current changed files."""

    baseline_files: tuple[str, ...]
    current_files: tuple[str, ...]
    added_files: tuple[str, ...]
    removed_files: tuple[str, ...]

    @property
    def has_drift(self) -> bool:
        """Return True when files outside Phase 1 scope have been modified."""
        return bool(self.added_files)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def _format_command(argv: Sequence[str]) -> str:
    if not argv:
        return "N/A（未提供执行命令）"
    return shlex.join(argv)


def _build_observed_summary(stdout: str, stderr: str, digest: str) -> str:
    chunks: list[str] = []
    if stdout.strip():
        chunks.append(f"stdout: {stdout.strip()}")
    if stderr.strip():
        chunks.append(f"stderr: {stderr.strip()}")
    body = " | ".join(chunks) if chunks else "(无输出)"
    if len(body) > _MAX_OUTPUT_SUMMARY_CHARS:
        body = f"{body[:_MAX_OUTPUT_SUMMARY_CHARS]}...(truncated)"
    return f"{body} [sha256={digest}]"


def _classify_command_result(
    result: CommandResult,
    *,
    timeout_seconds: int,
    expected_substrings: Sequence[str],
) -> tuple[CaseStatus, str, str]:
    """Strictly map `CommandResult` to `PASS` / `FAIL` / `BLOCKED`."""
    if result.timed_out:
        msg = f"命令超时（>= {timeout_seconds}s），未完成全部断言，判定为 BLOCKED"
        return CaseStatus.BLOCKED, msg, "timeout"
    if result.exit_code in (-1, 126, 127):
        msg = f"环境或可执行文件阻断（exit_code={result.exit_code}），判定为 BLOCKED"
        return CaseStatus.BLOCKED, msg, f"blocked_exit_{result.exit_code}"
    if result.exit_code != 0:
        msg = f"命令返回非零退出码（exit_code={result.exit_code}），断言失败"
        return CaseStatus.FAIL, msg, f"exit_{result.exit_code}"

    combined = f"{result.stdout}\n{result.stderr}"
    missing = [token for token in expected_substrings if token not in combined]
    if missing:
        msg = f"退出码为 0 但缺少预期断言输出：{missing}"
        return CaseStatus.FAIL, msg, "missing_assertion_output"
    return CaseStatus.PASS, "命令退出码 0 且全部预期断言均由真实输出证实", ""


class CaseRunnerService:
    """Executes targeted `TC-*` cases and persists strict tri-state evidence."""

    def __init__(
        self,
        executor: CommandExecutor,
        store: ArtifactStore,
        clock: Clock,
        change_inspector: ChangeInspector | None = None,
    ) -> None:
        self._executor = executor
        self._store = store
        self._clock = clock
        self._change_inspector = change_inspector

    def execute_case(
        self,
        run_id: str,
        case_id: str,
        argv: Sequence[str],
        *,
        timeout_seconds: int = DEFAULT_COMMAND_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
        expected_substrings: Sequence[str] = (),
        is_simulated: bool = False,
    ) -> CaseExecutionOutcome:
        """Execute one `TC-*` via `CommandExecutor` and persist strict evidence."""
        run = self._store.load_run(run_id)
        self._require_phase4(run)
        idx = self._find_case_index(run, case_id)
        outcome = self._run_single_case(
            run=run,
            case_idx=idx,
            case_id=case_id,
            argv=argv,
            timeout_seconds=timeout_seconds,
            env=env,
            expected_substrings=expected_substrings,
            is_simulated=is_simulated,
        )
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return outcome

    def execute_cases(
        self,
        run_id: str,
        commands: Mapping[str, Sequence[str]],
        *,
        case_ids: Sequence[str] | None = None,
        layer: Layer | None = None,
        timeout_seconds: int = DEFAULT_COMMAND_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
        expected_substrings: Mapping[str, Sequence[str]] | None = None,
        is_simulated: bool = False,
    ) -> tuple[CaseExecutionOutcome, ...]:
        """Execute filtered `TC-*` records; missing commands are recorded `BLOCKED`."""
        run = self._store.load_run(run_id)
        self._require_phase4(run)
        selected_ids = set(case_ids) if case_ids is not None else None
        if selected_ids is not None:
            known = {tc.case_id for tc in run.test_cases}
            unknown = sorted(selected_ids - known)
            if unknown:
                raise ValidationError(f"Unknown case IDs requested: {unknown}", details={"unknown": unknown})

        outcomes: list[CaseExecutionOutcome] = []
        substrings_map = expected_substrings or {}
        for idx, tc in enumerate(list(run.test_cases)):
            if selected_ids is not None and tc.case_id not in selected_ids:
                continue
            if layer is not None and tc.layer != layer:
                continue
            argv = commands.get(tc.case_id, ())
            try:
                outcome = self._run_single_case(
                    run=run,
                    case_idx=idx,
                    case_id=tc.case_id,
                    argv=argv,
                    timeout_seconds=timeout_seconds,
                    env=env,
                    expected_substrings=substrings_map.get(tc.case_id, ()),
                    is_simulated=is_simulated,
                )
            except (UnsafeCommandError, PathSecurityError):
                run.updated_at = self._clock.now_iso()
                self._store.save_run(run)
                raise
            outcomes.append(outcome)

        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return tuple(outcomes)

    def mark_case_blocked(
        self,
        run_id: str,
        case_id: str,
        *,
        reason: str,
        command: str = "N/A（未执行）",
    ) -> CaseExecutionOutcome:
        """Explicitly record an unexecutable `TC-*` as `BLOCKED` with truthful evidence."""
        if not reason.strip():
            raise ValidationError("Blocked reason must be non-empty")
        run = self._store.load_run(run_id)
        self._require_phase4(run)
        idx = self._find_case_index(run, case_id)
        outcome = self._apply_blocked(run, idx, case_id, command.strip() or "N/A（未执行）", -1, reason.strip(), "manual_blocked")
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return outcome

    def check_scope_drift(
        self,
        run_id: str,
        *,
        base_ref: str | None = None,
        current_files: Sequence[str] | None = None,
    ) -> ScopeDriftReport:
        """Compare Phase 1 `CHG-*` files against current changed files for loopback detection."""
        run = self._store.load_run(run_id)
        baseline = normalize_rel_paths([path for chg in run.changes for path in chg.files])
        if current_files is not None:
            current = normalize_rel_paths(current_files)
        elif self._change_inspector is None:
            raise ValidationError("ChangeInspector is required when current_files is not supplied")
        elif self._change_inspector.is_repository(Path(run.workspace)):
            current = normalize_rel_paths(
                self._change_inspector.detect_changed_files(Path(run.workspace), base_ref=base_ref)
            )
        else:
            logger.warning("Run '%s' workspace is not a VCS repo; returning empty drift report", run_id)
            return ScopeDriftReport(baseline_files=baseline, current_files=(), added_files=(), removed_files=())

        base_set = set(baseline)
        curr_set = set(current)
        added = tuple(sorted(curr_set - base_set))
        removed = tuple(sorted(base_set - curr_set))
        return ScopeDriftReport(
            baseline_files=baseline,
            current_files=current,
            added_files=added,
            removed_files=removed,
        )

    def sync_loop_node_statuses(self, run_id: str) -> list[LoopNode]:
        """Derive each `LoopNode.closure_status` from its bound `TestCase` outcomes."""
        run = self._store.load_run(run_id)
        tc_map = {tc.case_id: tc for tc in run.test_cases}
        updated_nodes: list[LoopNode] = []
        for node in run.loop_nodes:
            bound = [tc_map[cid] for cid in node.case_ids if cid in tc_map]
            if not bound or len(bound) != len(node.case_ids):
                status = LoopClosureStatus.BREAKPOINT
            elif any(tc.status == CaseStatus.FAIL for tc in bound):
                status = LoopClosureStatus.BREAKPOINT
            elif any(tc.status == CaseStatus.BLOCKED for tc in bound):
                status = LoopClosureStatus.BLOCKED
            else:
                status = LoopClosureStatus.CLOSED
            updated_nodes.append(replace(node, closure_status=status))
        run.loop_nodes = updated_nodes
        run.updated_at = self._clock.now_iso()
        self._store.save_run(run)
        return list(updated_nodes)

    def _run_single_case(
        self,
        *,
        run: ClosureRun,
        case_idx: int,
        case_id: str,
        argv: Sequence[str],
        timeout_seconds: int,
        env: Mapping[str, str] | None,
        expected_substrings: Sequence[str],
        is_simulated: bool,
    ) -> CaseExecutionOutcome:
        command_str = _format_command(argv)
        if not argv:
            return self._apply_blocked(run, case_idx, case_id, command_str, -1, "未提供可执行局部测试命令，禁止标记 PASS", "missing_command")
        try:
            result = self._executor.run(argv, cwd=Path(run.workspace), timeout_seconds=timeout_seconds, env=env)
        except (UnsafeCommandError, PathSecurityError) as exc:
            self._apply_blocked(run, case_idx, case_id, command_str, -1, f"安全守卫拦截：{exc.message}", exc.code)
            raise
        except FileNotFoundError as exc:
            return self._apply_blocked(run, case_idx, case_id, command_str, 127, f"可执行文件不存在：{exc}", "file_not_found")
        except PermissionError as exc:
            return self._apply_blocked(run, case_idx, case_id, command_str, 126, f"权限不足无法执行：{exc}", "permission_denied")
        except OSError as exc:
            return self._apply_blocked(run, case_idx, case_id, command_str, -1, f"执行器系统异常：{exc}", "os_error")

        status, conclusion, error_reason = _classify_command_result(
            result, timeout_seconds=timeout_seconds, expected_substrings=expected_substrings,
        )
        digest = _sha256_text(f"{result.stdout}\n{result.stderr}")
        observed = _build_observed_summary(result.stdout, result.stderr, digest)
        evidence = EvidenceRecord(
            command=command_str, exit_code=result.exit_code, observed_output=observed,
            assertion_conclusion=conclusion, executed_at=self._clock.now_iso(),
            duration_ms=result.duration_ms, is_simulated=is_simulated,
        )
        run.test_cases[case_idx] = replace(run.test_cases[case_idx], status=status, evidence=evidence)
        logger.info("Executed %s -> %s (exit=%d, ms=%d)", case_id, status, result.exit_code, result.duration_ms)
        return CaseExecutionOutcome(
            case_id, status, command_str, result.exit_code, result.duration_ms,
            digest, observed, conclusion, error_reason,
        )

    def _apply_blocked(
        self, run: ClosureRun, case_idx: int, case_id: str,
        command: str, exit_code: int, reason: str, error_code: str,
    ) -> CaseExecutionOutcome:
        digest = _sha256_text(reason)
        observed = _build_observed_summary("", reason, digest)
        conclusion = f"执行受阻（{error_code}）：{reason}；严禁标记为 PASS"
        evidence = EvidenceRecord(
            command=command, exit_code=exit_code, observed_output=observed,
            assertion_conclusion=conclusion, executed_at=self._clock.now_iso(),
            duration_ms=0, is_simulated=False,
        )
        run.test_cases[case_idx] = replace(run.test_cases[case_idx], status=CaseStatus.BLOCKED, evidence=evidence)
        logger.warning("Case %s marked BLOCKED (%s): %s", case_id, error_code, reason)
        return CaseExecutionOutcome(case_id, CaseStatus.BLOCKED, command, exit_code, 0, digest, observed, conclusion, reason)

    @staticmethod
    def _find_case_index(run: ClosureRun, case_id: str) -> int:
        idx = next((i for i, tc in enumerate(run.test_cases) if tc.case_id == case_id), None)
        if idx is None:
            raise ValidationError(f"Unknown TestCase '{case_id}' on run '{run.run_id}'")
        return idx

    @staticmethod
    def _require_phase4(run: ClosureRun) -> None:
        if run.phase != RunPhase.PHASE_4:
            raise RunStateError(
                f"Cannot execute test cases while run '{run.run_id}' is in {run.phase} (requires Phase 4)",
                details={"run_id": run.run_id, "phase": str(run.phase)},
            )
