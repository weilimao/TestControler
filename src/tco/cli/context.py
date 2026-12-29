"""Shared CLI dependency container, path resolution, and UTF-8 output helpers."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tco.core.constants import DEFAULT_TCO_DIR, SKILL_REL_DIR, Layer
from tco.core.errors import ValidationError
from tco.core.protocols import (
    ArtifactStore,
    ChangeInspector,
    Clock,
    CommandExecutor,
    MatrixRepository,
    ReportRenderer,
)
from tco.infra.artifact_store import FileArtifactStore
from tco.infra.clock import SystemClock
from tco.infra.git_inspector import GitChangeInspector
from tco.infra.matrix_loader import MarkdownMatrixRepository
from tco.infra.subprocess_executor import SubprocessCommandExecutor
from tco.services.case_runner import CaseRunnerService
from tco.services.gate_evaluator import GateEvaluatorService
from tco.services.installer import SkillInstallerService
from tco.services.markdown_renderer import MarkdownReportRenderer
from tco.services.run_planner import RunPlannerService
from tco.services.scenario_orchestrator import ScenarioOrchestratorService
from tco.services.skill_auditor import SkillAuditorService

CliResult = tuple[int, dict[str, Any], str]


@dataclass(frozen=True)
class CliDependencies:
    """Composition-root bundle injected into CLI handlers for testability."""

    clock: Clock
    matrix_repo_factory: Callable[[Path | None], MatrixRepository]
    change_inspector: ChangeInspector
    store_factory: Callable[[Path], ArtifactStore]
    executor_factory: Callable[[Path], CommandExecutor]
    renderer: ReportRenderer
    auditor: SkillAuditorService
    installer: SkillInstallerService

    def make_store(self, workspace: Path, store_dir_arg: str | None) -> ArtifactStore:
        """Create a path-confined `ArtifactStore` rooted at the resolved store dir."""
        return self.store_factory(resolve_store_dir(workspace, store_dir_arg))

    def make_matrix_repo(self, skill_root_arg: str | None = None) -> MatrixRepository:
        """Create a `MatrixRepository` targeting the requested or bundled Skill dir."""
        skill_root = resolve_skill_dir(skill_root_arg) if skill_root_arg else default_skill_dir()
        return self.matrix_repo_factory(skill_root)

    def make_planner(self, args: argparse.Namespace) -> RunPlannerService:
        """Build `RunPlannerService` wired with real protocols."""
        workspace = resolve_workspace(getattr(args, "workspace", None))
        store = self.make_store(workspace, getattr(args, "store_dir", None))
        matrix_repo = self.make_matrix_repo(getattr(args, "skill_root", None))
        return RunPlannerService(store, self.change_inspector, self.clock, matrix_repo)

    def make_orchestrator(self, args: argparse.Namespace) -> ScenarioOrchestratorService:
        """Build `ScenarioOrchestratorService` wired with real protocols."""
        workspace = resolve_workspace(getattr(args, "workspace", None))
        store = self.make_store(workspace, getattr(args, "store_dir", None))
        matrix_repo = self.make_matrix_repo(getattr(args, "skill_root", None))
        return ScenarioOrchestratorService(matrix_repo, store, self.clock)

    def make_runner(self, args: argparse.Namespace) -> CaseRunnerService:
        """Build `CaseRunnerService` confined to the target run's workspace."""
        workspace = resolve_workspace(getattr(args, "workspace", None))
        store = self.make_store(workspace, getattr(args, "store_dir", None))
        run = store.load_run(args.run_id)
        executor = self.executor_factory(Path(run.workspace))
        return CaseRunnerService(executor, store, self.clock, self.change_inspector)

    def make_gate_evaluator(self, args: argparse.Namespace) -> GateEvaluatorService:
        """Build `GateEvaluatorService` wired with real protocols."""
        workspace = resolve_workspace(getattr(args, "workspace", None))
        store = self.make_store(workspace, getattr(args, "store_dir", None))
        matrix_repo = self.make_matrix_repo(getattr(args, "skill_root", None))
        return GateEvaluatorService(store, matrix_repo, self.clock)


def default_dependencies() -> CliDependencies:
    """Create the default production dependency graph (zero third-party deps)."""
    clock = SystemClock()
    return CliDependencies(
        clock=clock,
        matrix_repo_factory=lambda root: MarkdownMatrixRepository(root),
        change_inspector=GitChangeInspector(),
        store_factory=lambda base_dir: FileArtifactStore(base_dir),
        executor_factory=lambda workspace_root: SubprocessCommandExecutor(workspace_root),
        renderer=MarkdownReportRenderer(clock=clock),
        auditor=SkillAuditorService(clock=clock),
        installer=SkillInstallerService(),
    )


def default_repo_root() -> Path:
    """Locate the repository root containing `src/tco` and `skills/`."""
    return Path(__file__).resolve().parents[3]


def default_skill_dir() -> Path:
    """Return the bundled read-only Skill directory path."""
    return default_repo_root() / SKILL_REL_DIR


def resolve_skill_dir(skill_dir_arg: str | None) -> Path:
    """Resolve explicit `--skill-root` / `--source` or fall back to bundled Skill dir."""
    if not skill_dir_arg:
        return default_skill_dir()
    return Path(skill_dir_arg).expanduser().resolve()


def resolve_workspace(workspace_arg: str | None) -> Path:
    """Resolve target workspace directory, defaulting to current working directory."""
    return Path(workspace_arg).expanduser().resolve() if workspace_arg else Path.cwd().resolve()


def resolve_store_dir(workspace: Path, store_dir_arg: str | None) -> Path:
    """Resolve `.tco` persistence root directory."""
    if store_dir_arg:
        return Path(store_dir_arg).expanduser().resolve()
    return (workspace / DEFAULT_TCO_DIR).resolve()


def configure_utf8_streams() -> None:
    """Ensure Windows consoles emit UTF-8 without crashing on Chinese text."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                continue


def emit_output(payload: dict[str, Any], human_text: str, *, as_json: bool) -> None:
    """Write either pure JSON or human-readable UTF-8 text to stdout."""
    if as_json:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
        text = human_text if human_text.endswith("\n") else human_text + "\n"
        sys.stdout.write(text)


def parse_csv(raw: str | None) -> tuple[str, ...]:
    """Split a comma-separated string into non-empty stripped values."""
    if not raw:
        return ()
    return tuple(item.strip() for item in raw.split(",") if item.strip())


def parse_tri_bool(raw: str | None) -> bool | None:
    """Parse `true`/`false`/`auto` (or `yes`/`no`) CLI options."""
    if raw is None:
        return None
    lowered = raw.strip().lower()
    if lowered in ("auto", ""):
        return None
    if lowered in ("true", "yes", "1", "是"):
        return True
    if lowered in ("false", "no", "0", "否"):
        return False
    raise ValidationError(f"Invalid boolean option '{raw}' (expected true, false, or auto)")


def parse_layer(raw: str) -> Layer:
    """Parse a case-insensitive layer identifier into `Layer`."""
    try:
        return Layer(raw.strip().upper())
    except ValueError as exc:
        raise ValidationError(f"Invalid layer '{raw}' (expected BE, FE, API, DATA, or E2E)") from exc


def parse_json_object(raw: str, label: str) -> dict[str, Any]:
    """Parse a CLI JSON object argument with typed error feedback."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValidationError(f"Invalid JSON for {label}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ValidationError(f"{label} must be a JSON object")
    return parsed


def format_run_summary(payload: dict[str, Any]) -> str:
    """Format a compact multi-line human summary from a run dict."""
    lines = [
        f"run_id: {payload.get('run_id', '')}",
        f"phase: {payload.get('phase', '')}",
        f"overall_verdict: {payload.get('overall_verdict', '')}",
    ]
    for key in ("task_name", "workspace", "isolation_prefix"):
        if key in payload and payload[key]:
            lines.append(f"{key}: {payload[key]}")
    if "counts" in payload:
        lines.append(f"counts: {json.dumps(payload['counts'], ensure_ascii=False)}")
    return "\n".join(lines)


__all__ = [
    "CliDependencies",
    "CliResult",
    "configure_utf8_streams",
    "default_dependencies",
    "default_repo_root",
    "default_skill_dir",
    "emit_output",
    "format_run_summary",
    "parse_csv",
    "parse_json_object",
    "parse_layer",
    "parse_tri_bool",
    "resolve_skill_dir",
    "resolve_store_dir",
    "resolve_workspace",
]
