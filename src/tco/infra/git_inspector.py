"""Git change inspection, layer hint classification, and scope-drift helpers."""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from tco.core.constants import LAYERS, Layer
from tco.core.errors import RunStateError, UnsafeCommandError, ValidationError

logger = logging.getLogger(__name__)

DEFAULT_GIT_TIMEOUT_SECONDS = 15

BACKEND_EXTENSIONS: tuple[str, ...] = (".py", ".java", ".kt", ".go", ".rs", ".cs", ".rb", ".php", ".scala")
FRONTEND_EXTENSIONS: tuple[str, ...] = (".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss", ".less", ".html")
DATA_EXTENSIONS: tuple[str, ...] = (".sql", ".ddl", ".dml", ".prisma")

BE_PATH_KEYWORDS: frozenset[str] = frozenset({
    "backend", "server", "service", "services", "domain", "core", "worker",
    "workers", "job", "jobs", "scheduler", "engine", "usecase", "usecases",
    "logic", "infra", "cli",
})
FE_PATH_KEYWORDS: frozenset[str] = frozenset({
    "frontend", "web", "ui", "view", "views", "page", "pages", "component",
    "components", "screen", "screens", "widget", "widgets", "client", "styles",
    "css", "layout", "layouts", "stores", "redux", "zustand", "pinia",
})
API_PATH_KEYWORDS: frozenset[str] = frozenset({
    "api", "apis", "route", "routes", "router", "routers", "controller",
    "controllers", "handler", "handlers", "endpoint", "endpoints", "openapi",
    "swagger", "graphql", "grpc", "proto", "webhook", "webhooks", "dto",
    "middleware",
})
DATA_PATH_KEYWORDS: frozenset[str] = frozenset({
    "db", "database", "sql", "migration", "migrations", "alembic", "schema",
    "schemas", "repository", "repositories", "repo", "dao", "model", "models",
    "entity", "entities", "storage", "cache", "redis", "index", "seed", "seeds",
})
E2E_PATH_KEYWORDS: frozenset[str] = frozenset({
    "e2e", "integration", "acceptance", "journey", "journeys", "workflow",
    "workflows", "playwright", "cypress", "selenium",
})

_TOKEN_SPLIT_PATTERN = re.compile(r"[/\\._\-]+")
_UNSAFE_REF_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


@dataclass(frozen=True)
class ScopeDrift:
    """Comparison of Phase 1 baseline files against current workspace changes."""

    added_files: tuple[str, ...]
    removed_files: tuple[str, ...]
    baseline_layers: tuple[Layer, ...]
    current_layers: tuple[Layer, ...]
    expanded_layers: tuple[Layer, ...]
    has_drift: bool


def _normalize_rel_path(path: str) -> str:
    cleaned = path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    return cleaned


def _path_tokens(rel_path: str) -> set[str]:
    lowered = _normalize_rel_path(rel_path).lower()
    tokens = {tok for tok in _TOKEN_SPLIT_PATTERN.split(lowered) if tok}
    if "end-to-end" in lowered:
        tokens.add("e2e")
    return tokens


def classify_layers(changed_files: Sequence[str]) -> dict[Layer, tuple[str, ...]]:
    """Heuristically map workspace-relative file paths to impacted `Layer` hints."""
    hits: dict[Layer, set[str]] = {layer: set() for layer in LAYERS}
    for raw in changed_files:
        norm = _normalize_rel_path(raw)
        if not norm:
            continue
        suffix = PurePosixPath(norm.lower()).suffix
        tokens = _path_tokens(norm)
        matched_core = False
        if suffix in FRONTEND_EXTENSIONS or (tokens & FE_PATH_KEYWORDS):
            hits[Layer.FE].add(norm)
            matched_core = True
        if tokens & API_PATH_KEYWORDS:
            hits[Layer.API].add(norm)
            matched_core = True
        if suffix in DATA_EXTENSIONS or (tokens & DATA_PATH_KEYWORDS):
            hits[Layer.DATA].add(norm)
            matched_core = True
        if tokens & BE_PATH_KEYWORDS:
            hits[Layer.BE].add(norm)
            matched_core = True
        if tokens & E2E_PATH_KEYWORDS:
            hits[Layer.E2E].add(norm)
        if not matched_core and suffix in BACKEND_EXTENSIONS:
            hits[Layer.BE].add(norm)

    primary_hit_layers = [
        layer for layer in (Layer.BE, Layer.FE, Layer.API, Layer.DATA) if hits[layer]
    ]
    if len(primary_hit_layers) >= 2:
        for layer in primary_hit_layers:
            hits[Layer.E2E].update(hits[layer])
    return {layer: tuple(sorted(hits[layer])) for layer in LAYERS}


def detect_scope_drift(
    baseline_files: Sequence[str],
    current_files: Sequence[str],
) -> ScopeDrift:
    """Detect newly touched files or newly hit layers for Phase 4 loopback checks."""
    base_norm = sorted({_normalize_rel_path(p) for p in baseline_files if _normalize_rel_path(p)})
    curr_norm = sorted({_normalize_rel_path(p) for p in current_files if _normalize_rel_path(p)})
    base_set = set(base_norm)
    curr_set = set(curr_norm)
    added = tuple(sorted(curr_set - base_set))
    removed = tuple(sorted(base_set - curr_set))
    base_layer_map = classify_layers(base_norm)
    curr_layer_map = classify_layers(curr_norm)
    base_layers = tuple(layer for layer in LAYERS if base_layer_map[layer])
    curr_layers = tuple(layer for layer in LAYERS if curr_layer_map[layer])
    expanded = tuple(layer for layer in curr_layers if layer not in set(base_layers))
    return ScopeDrift(
        added_files=added,
        removed_files=removed,
        baseline_layers=base_layers,
        current_layers=curr_layers,
        expanded_layers=expanded,
        has_drift=bool(added or expanded),
    )


def _parse_porcelain_z(payload: str) -> set[str]:
    """Parse `git status --porcelain=v1 -z -uall` output without escaping bugs."""
    results: set[str] = set()
    entries = payload.split("\0")
    idx = 0
    while idx < len(entries):
        entry = entries[idx]
        idx += 1
        if len(entry) < 4:
            continue
        status = entry[:2]
        path = _normalize_rel_path(entry[3:])
        if path:
            results.add(path)
        if ("R" in status or "C" in status) and idx < len(entries):
            orig_path = _normalize_rel_path(entries[idx])
            idx += 1
            if orig_path:
                results.add(orig_path)
    return results


def _validate_base_ref(base_ref: str) -> str:
    cleaned = base_ref.strip()
    if not cleaned:
        raise ValidationError("git base_ref must be non-empty when provided")
    if cleaned.startswith("-") or _UNSAFE_REF_PATTERN.search(cleaned):
        raise UnsafeCommandError(
            f"Unsafe git base_ref rejected: '{base_ref}'",
            details={"base_ref": base_ref},
        )
    return cleaned


class GitChangeInspector:
    """Git-backed `ChangeInspector` with safe `shell=False` execution and fallback."""

    def __init__(
        self,
        *,
        timeout_seconds: int = DEFAULT_GIT_TIMEOUT_SECONDS,
        git_executable: str = "git",
    ) -> None:
        if isinstance(timeout_seconds, bool) or timeout_seconds <= 0:
            raise ValidationError("timeout_seconds must be a positive integer")
        if not git_executable.strip():
            raise ValidationError("git_executable must be non-empty")
        self._timeout = timeout_seconds
        self._git = git_executable.strip()

    def _run_git(self, workspace: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str] | None:
        env = dict(os.environ)
        env["GIT_OPTIONAL_LOCKS"] = "0"
        argv = [self._git, "-c", "core.quotepath=false", *args]
        try:
            return subprocess.run(
                argv,
                cwd=str(workspace),
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                timeout=self._timeout,
                check=False,
            )
        except (FileNotFoundError, PermissionError, subprocess.TimeoutExpired, OSError) as exc:
            logger.warning("Git invocation failed (%s) in '%s': %s", args[0] if args else "", workspace, exc)
            return None

    def is_repository(self, workspace: Path) -> bool:
        """Return whether `workspace` resides inside a git working tree."""
        if not workspace.exists() or not workspace.is_dir():
            return False
        proc = self._run_git(workspace, ["rev-parse", "--is-inside-work-tree"])
        return proc is not None and proc.returncode == 0 and proc.stdout.strip() == "true"

    def current_branch(self, workspace: Path) -> str | None:
        """Return active branch name when available, or `None` if detached/non-git."""
        if not self.is_repository(workspace):
            return None
        proc = self._run_git(workspace, ["branch", "--show-current"])
        if proc is None or proc.returncode != 0:
            return None
        branch = proc.stdout.strip()
        return branch if branch else None

    def detect_changed_files(
        self,
        workspace: Path,
        base_ref: str | None = None,
    ) -> tuple[str, ...]:
        """Return sorted, deduplicated changed workspace-relative file paths."""
        if base_ref is not None:
            safe_ref = _validate_base_ref(base_ref)
        else:
            safe_ref = None
        if not self.is_repository(workspace):
            return ()

        changed: set[str] = set()
        status_proc = self._run_git(workspace, ["status", "--porcelain=v1", "-z", "-uall"])
        if status_proc is not None and status_proc.returncode == 0:
            changed.update(_parse_porcelain_z(status_proc.stdout))
        elif status_proc is not None:
            logger.warning("git status exited %d in '%s'", status_proc.returncode, workspace)

        if safe_ref is not None:
            diff_proc = self._run_git(
                workspace,
                ["diff", "--name-only", "-z", "--diff-filter=ACDMRTUXB", safe_ref, "--"],
            )
            if diff_proc is None:
                raise RunStateError(
                    f"Failed to execute git diff against base_ref '{safe_ref}'",
                    details={"base_ref": safe_ref, "workspace": str(workspace)},
                )
            if diff_proc.returncode != 0:
                raise RunStateError(
                    f"git diff failed for base_ref '{safe_ref}'",
                    details={
                        "base_ref": safe_ref,
                        "returncode": diff_proc.returncode,
                        "stderr": diff_proc.stderr.strip(),
                    },
                )
            for item in diff_proc.stdout.split("\0"):
                norm = _normalize_rel_path(item)
                if norm:
                    changed.add(norm)
        return tuple(sorted(changed))


__all__ = [
    "API_PATH_KEYWORDS",
    "BACKEND_EXTENSIONS",
    "BE_PATH_KEYWORDS",
    "DATA_EXTENSIONS",
    "DATA_PATH_KEYWORDS",
    "DEFAULT_GIT_TIMEOUT_SECONDS",
    "E2E_PATH_KEYWORDS",
    "FE_PATH_KEYWORDS",
    "FRONTEND_EXTENSIONS",
    "GitChangeInspector",
    "ScopeDrift",
    "classify_layers",
    "detect_scope_drift",
]
