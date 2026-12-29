"""Path-confined atomic filesystem persistence implementing `ArtifactStore`."""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from pathlib import Path, PurePosixPath, PureWindowsPath

from tco.core.constants import (
    DEFAULT_RUNS_SUBDIR,
    RUN_ID_PATTERN,
    RUN_JSON_FILENAME,
    SCHEMA_VERSION,
)
from tco.core.errors import PathSecurityError, RunStateError, ValidationError
from tco.core.models import ClosureRun

logger = logging.getLogger(__name__)

_WINDOWS_RESERVED_NAMES: frozenset[str] = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def _validate_relative_syntax(raw_path: str, label: str) -> list[str]:
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise PathSecurityError(f"{label} must be a non-empty relative path")
    if "\x00" in raw_path:
        raise PathSecurityError(
            f"{label} contains NUL byte",
            details={"path": raw_path},
        )
    if (
        raw_path.startswith(("/", "\\"))
        or PurePosixPath(raw_path).is_absolute()
        or PureWindowsPath(raw_path).is_absolute()
        or bool(PureWindowsPath(raw_path).drive)
        or Path(raw_path).is_absolute()
    ):
        raise PathSecurityError(
            f"{label} must be relative, got absolute path: '{raw_path}'",
            details={"path": raw_path},
        )
    parts = [part for part in raw_path.replace("\\", "/").split("/") if part not in ("", ".")]
    if not parts:
        raise PathSecurityError(f"{label} must point to a path inside the store root")
    if any(part == ".." for part in parts):
        raise PathSecurityError(
            f"{label} contains disallowed parent traversal '..': '{raw_path}'",
            details={"path": raw_path},
        )
    for part in parts:
        if ":" in part:
            raise PathSecurityError(
                f"{label} contains disallowed ':' (NTFS ADS or drive syntax): '{raw_path}'",
                details={"path": raw_path, "segment": part},
            )
        stem = part.split(".", 1)[0].rstrip(" ").upper()
        if stem in _WINDOWS_RESERVED_NAMES:
            raise PathSecurityError(
                f"{label} uses reserved Windows device name '{part}': '{raw_path}'",
                details={"path": raw_path, "segment": part},
            )
    return parts


class FileArtifactStore:
    """Persists schema-versioned `run.json` and UTF-8 artifacts safely inside `base_dir`."""

    def __init__(
        self,
        base_dir: Path,
        *,
        runs_subdir: str = DEFAULT_RUNS_SUBDIR,
    ) -> None:
        if not isinstance(base_dir, Path):
            raise ValidationError("base_dir must be a pathlib.Path instance")
        self._base_dir = base_dir.resolve(strict=False)
        self._runs_parts = tuple(_validate_relative_syntax(runs_subdir, "runs_subdir"))

    @property
    def base_dir(self) -> Path:
        """Resolved confinement root directory."""
        return self._base_dir

    def _check_symlinks_confined(self, parts: list[str], label: str) -> None:
        current = self._base_dir
        for part in parts:
            current = current / part
            if current.is_symlink():
                resolved_target = current.resolve(strict=False)
                if not resolved_target.is_relative_to(self._base_dir):
                    raise PathSecurityError(
                        f"{label} traverses symlink escaping store root",
                        details={
                            "symlink": str(current),
                            "target": str(resolved_target),
                            "root": str(self._base_dir),
                        },
                    )

    def _resolve_confined(self, relative_path: str, *, label: str = "path") -> Path:
        parts = _validate_relative_syntax(relative_path, label)
        self._check_symlinks_confined(parts, label)
        candidate = self._base_dir.joinpath(*parts)
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self._base_dir):
            raise PathSecurityError(
                f"{label} escapes store root: '{relative_path}'",
                details={"path": relative_path, "resolved": str(resolved), "root": str(self._base_dir)},
            )
        return resolved

    def _validate_run_id(self, run_id: str) -> str:
        if not isinstance(run_id, str) or not RUN_ID_PATTERN.fullmatch(run_id):
            raise PathSecurityError(
                f"Invalid or unsafe run_id: '{run_id}'",
                details={"run_id": str(run_id)},
            )
        return run_id

    def _atomic_write_text(self, target: Path, content: str) -> Path:
        if not isinstance(content, str):
            raise ValidationError("Artifact content must be a string")
        tmp_path: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            resolved_parent = target.parent.resolve(strict=True)
            if not resolved_parent.is_relative_to(self._base_dir):
                raise PathSecurityError(
                    f"Target parent escapes store root: '{resolved_parent}'",
                    details={"parent": str(resolved_parent), "root": str(self._base_dir)},
                )
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=str(resolved_parent),
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, target)
            tmp_path = None
            return target
        except PathSecurityError:
            raise
        except OSError as exc:
            raise RunStateError(
                f"Atomic write failed for '{target.name}': {exc}",
                details={"path": str(target)},
            ) from exc
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    logger.warning("Failed to remove leftover temp file '%s'", tmp_path)

    def run_dir(self, run_id: str) -> Path:
        """Return validated filesystem directory for `run_id`."""
        safe_id = self._validate_run_id(run_id)
        rel = "/".join((*self._runs_parts, safe_id))
        return self._resolve_confined(rel, label="run_id")

    def run_exists(self, run_id: str) -> bool:
        """Return whether persisted `run.json` exists for `run_id`."""
        return (self.run_dir(run_id) / RUN_JSON_FILENAME).is_file()

    def save_run(self, run: ClosureRun) -> Path:
        """Atomically persist `run` as schema-versioned `run.json`."""
        if run.schema_version != SCHEMA_VERSION:
            raise RunStateError(
                f"Unsupported schema_version '{run.schema_version}' (expected '{SCHEMA_VERSION}')",
                details={"actual": run.schema_version, "expected": SCHEMA_VERSION},
            )
        target = self.run_dir(run.run_id) / RUN_JSON_FILENAME
        raw_rel = "/".join((*self._runs_parts, run.run_id, RUN_JSON_FILENAME))
        confined = self._resolve_confined(raw_rel, label="run_json")
        if confined != target:
            raise PathSecurityError(
                "Run JSON path mismatch under symlink resolution",
                details={"expected": str(target), "resolved": str(confined)},
            )
        payload = json.dumps(run.to_dict(), ensure_ascii=False, indent=2) + "\n"
        self._atomic_write_text(confined, payload)
        logger.debug("Saved run '%s' to %s", run.run_id, confined)
        return confined

    def load_run(self, run_id: str) -> ClosureRun:
        """Load, schema-check, and validate a persisted `ClosureRun`."""
        safe_id = self._validate_run_id(run_id)
        raw_rel = "/".join((*self._runs_parts, safe_id, RUN_JSON_FILENAME))
        target = self._resolve_confined(raw_rel, label="run_json")
        if not target.is_file():
            raise RunStateError(
                f"Run '{safe_id}' does not exist",
                details={"run_id": safe_id, "path": str(target)},
            )
        try:
            text = target.read_text(encoding="utf-8")
            raw = json.loads(text)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RunStateError(
                f"Corrupted or unreadable run state for '{safe_id}': {exc}",
                details={"run_id": safe_id, "path": str(target)},
            ) from exc
        if not isinstance(raw, dict):
            raise RunStateError(
                f"Run state for '{safe_id}' must be a JSON object",
                details={"run_id": safe_id},
            )
        version = raw.get("schema_version")
        if version != SCHEMA_VERSION:
            raise RunStateError(
                f"Schema version mismatch for run '{safe_id}': '{version}' != '{SCHEMA_VERSION}'",
                details={"run_id": safe_id, "actual": version, "expected": SCHEMA_VERSION},
            )
        try:
            loaded: ClosureRun = ClosureRun.from_dict(raw)
        except ValidationError as exc:
            raise RunStateError(
                f"Invalid run model data for '{safe_id}': {exc.message}",
                details={"run_id": safe_id, **exc.details},
            ) from exc
        if loaded.run_id != safe_id:
            raise RunStateError(
                f"Run ID mismatch: directory '{safe_id}' contains '{loaded.run_id}'",
                details={"directory_run_id": safe_id, "payload_run_id": loaded.run_id},
            )
        return loaded

    def list_runs(self) -> tuple[str, ...]:
        """List existing valid run IDs in deterministic sorted order."""
        runs_root = self._resolve_confined("/".join(self._runs_parts), label="runs_subdir")
        if not runs_root.is_dir():
            return ()
        run_ids: list[str] = []
        for entry in runs_root.iterdir():
            if not RUN_ID_PATTERN.fullmatch(entry.name):
                continue
            if entry.is_symlink() or not entry.is_dir():
                continue
            if (entry / RUN_JSON_FILENAME).is_file():
                run_ids.append(entry.name)
        return tuple(sorted(run_ids))

    def write_text(self, relative_path: str, content: str) -> Path:
        """Safely and atomically write UTF-8 text inside the store root."""
        target = self._resolve_confined(relative_path)
        if target.is_dir():
            raise RunStateError(
                f"Cannot write text to directory path: '{relative_path}'",
                details={"path": str(target)},
            )
        return self._atomic_write_text(target, content)

    def read_text(self, relative_path: str) -> str:
        """Safely read UTF-8 text from inside the store root."""
        target = self._resolve_confined(relative_path)
        if not target.is_file():
            raise RunStateError(
                f"Artifact file not found: '{relative_path}'",
                details={"path": str(target)},
            )
        try:
            return target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise RunStateError(
                f"Failed to read artifact '{relative_path}': {exc}",
                details={"path": str(target)},
            ) from exc

    def delete_run(self, run_id: str) -> None:
        """Remove a run directory and all generated artifacts safely."""
        safe_id = self._validate_run_id(run_id)
        parts = [*self._runs_parts, safe_id]
        raw_entry = self._base_dir.joinpath(*parts)
        if raw_entry.is_symlink():
            raise PathSecurityError(
                f"Refusing to delete symlinked run directory: '{safe_id}'",
                details={"run_id": safe_id, "path": str(raw_entry)},
            )
        target = self.run_dir(safe_id)
        if not target.exists():
            return
        if not target.is_dir():
            raise RunStateError(
                f"Run path is not a directory: '{safe_id}'",
                details={"run_id": safe_id, "path": str(target)},
            )
        try:
            shutil.rmtree(target)
        except OSError as exc:
            raise RunStateError(
                f"Failed to delete run '{safe_id}': {exc}",
                details={"run_id": safe_id, "path": str(target)},
            ) from exc
        logger.debug("Deleted run directory '%s'", target)


__all__ = ["FileArtifactStore"]
