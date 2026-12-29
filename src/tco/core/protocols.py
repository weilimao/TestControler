"""Dependency-inversion `typing.Protocol` interfaces for `tco` core services."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from tco.core.constants import DEFAULT_COMMAND_TIMEOUT_SECONDS, Layer
from tco.core.models import (
    AuditReport,
    ClosureRun,
    CommandResult,
    ScenarioDimension,
)


@runtime_checkable
class Clock(Protocol):
    """Abstract time source for deterministic timestamps in tests and runs."""

    def now_iso(self) -> str:
        """Return current UTC timestamp formatted as ISO-8601 string."""
        raise NotImplementedError

    def today(self) -> str:
        """Return current date formatted as `YYYY-MM-DD`."""
        raise NotImplementedError

    def timestamp_label(self) -> str:
        """Return display timestamp formatted as `YYYY-MM-DD HH:MM`."""
        raise NotImplementedError


@runtime_checkable
class MatrixRepository(Protocol):
    """Dynamic loader for `references/scenario-matrix-*.md` dimension tables."""

    def matrix_path(self, layer: Layer | str) -> Path:
        """Resolve the filesystem path for a layer's scenario matrix file."""
        raise NotImplementedError

    def load_layer(self, layer: Layer | str) -> tuple[ScenarioDimension, ...]:
        """Parse and return all `SM-*` dimensions defined for one layer."""
        raise NotImplementedError

    def load_all(self) -> dict[str, tuple[ScenarioDimension, ...]]:
        """Parse and return all 5 scenario matrices keyed by layer value."""
        raise NotImplementedError

    def get_dimension(self, sm_id: str) -> ScenarioDimension | None:
        """Look up a single `SM-*` dimension by exact identifier."""
        raise NotImplementedError


@runtime_checkable
class ChangeInspector(Protocol):
    """Workspace VCS change detector with non-git graceful fallback."""

    def is_repository(self, workspace: Path) -> bool:
        """Return whether `workspace` resides inside a supported VCS repository."""
        raise NotImplementedError

    def current_branch(self, workspace: Path) -> str | None:
        """Return active branch name when available, otherwise `None`."""
        raise NotImplementedError

    def detect_changed_files(
        self,
        workspace: Path,
        base_ref: str | None = None,
    ) -> tuple[str, ...]:
        """Return changed workspace-relative file paths (sorted and deduplicated)."""
        raise NotImplementedError


@runtime_checkable
class ArtifactStore(Protocol):
    """Persistence boundary for run state (`run.json`) and rendered Markdown artifacts."""

    def run_dir(self, run_id: str) -> Path:
        """Return validated filesystem directory for `run_id`."""
        raise NotImplementedError

    def run_exists(self, run_id: str) -> bool:
        """Return whether persisted state exists for `run_id`."""
        raise NotImplementedError

    def save_run(self, run: ClosureRun) -> Path:
        """Atomically persist `run` and return the path to `run.json`."""
        raise NotImplementedError

    def load_run(self, run_id: str) -> ClosureRun:
        """Load and validate a persisted `ClosureRun`."""
        raise NotImplementedError

    def list_runs(self) -> tuple[str, ...]:
        """List existing run IDs in deterministic sorted order."""
        raise NotImplementedError

    def write_text(self, relative_path: str, content: str) -> Path:
        """Safely write UTF-8 text within the store root and return target path."""
        raise NotImplementedError

    def read_text(self, relative_path: str) -> str:
        """Safely read UTF-8 text within the store root."""
        raise NotImplementedError

    def delete_run(self, run_id: str) -> None:
        """Remove a run directory and all of its generated artifacts."""
        raise NotImplementedError


@runtime_checkable
class CommandExecutor(Protocol):
    """Guarded subprocess executor enforcing targeted commands without shell injection."""

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        timeout_seconds: int = DEFAULT_COMMAND_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
    ) -> CommandResult:
        """Execute an explicit argument vector inside `cwd` with timeout bounds."""
        raise NotImplementedError


@runtime_checkable
class ReportRenderer(Protocol):
    """Renderer converting structured domain objects to standardized Markdown artifacts."""

    def render_plan(self, run: ClosureRun) -> str:
        """Render Phase 1 `test-orchestration-plan.md`."""
        raise NotImplementedError

    def render_test_cases(self, run: ClosureRun) -> str:
        """Render Phase 2-4 `test-case-spec.md`."""
        raise NotImplementedError

    def render_loop_matrix(self, run: ClosureRun) -> str:
        """Render Phase 3-4 `business-loop-closure-matrix.md`."""
        raise NotImplementedError

    def render_gate_checklist(self, run: ClosureRun) -> str:
        """Render Phase 5 `teardown-and-gate-checklist.md`."""
        raise NotImplementedError

    def render_final_report(self, run: ClosureRun) -> str:
        """Render the mandatory 5-section Phase 5 closure sign-off report."""
        raise NotImplementedError

    def render_audit_report(self, report: AuditReport) -> str:
        """Render the independent objective rubric audit report."""
        raise NotImplementedError


__all__ = [
    "Clock",
    "MatrixRepository",
    "ChangeInspector",
    "ArtifactStore",
    "CommandExecutor",
    "ReportRenderer",
]
