"""Safe atomic installer for deploying the self-contained Skill directory.

Supports project/user(global) scopes, dry-run planning, conflict protection
without `--force`, atomic staging + backup + rollback on error, strict path
validation, and post-install SHA-256 verification of every copied file.
"""

from __future__ import annotations

import hashlib
import logging
import shutil
import tempfile
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

from tco.core.constants import (
    REQUIRED_SKILL_INTERNAL_FILES,
    SKILL_NAME,
    InstallScope,
)
from tco.core.errors import InstallError, PathSecurityError, TcoError, ValidationError
from tco.core.models import InstallPlan

logger = logging.getLogger(__name__)

_SKIP_FILENAMES = frozenset({".DS_Store", "Thumbs.db"})
_SKIP_SUFFIXES = (".pyc", ".tmp", ".swp")
_HASH_CHUNK_BYTES = 65536


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalize_scope(scope: InstallScope | str) -> InstallScope:
    if isinstance(scope, InstallScope):
        return scope
    raw = str(scope).strip().lower()
    if raw == "project":
        return InstallScope.PROJECT
    if raw in ("user", "global"):
        return InstallScope.USER
    raise ValidationError(f"Unsupported install scope '{scope}' (expected project, user, or global)")


def _list_files(root: Path, *, skip_junk: bool) -> tuple[str, ...]:
    files: list[str] = []
    for item in sorted(root.rglob("*")):
        if item.is_dir():
            continue
        rel_parts = item.relative_to(root).parts
        if skip_junk and (
            "__pycache__" in rel_parts
            or item.name in _SKIP_FILENAMES
            or item.suffix.lower() in _SKIP_SUFFIXES
        ):
            continue
        files.append(item.relative_to(root).as_posix())
    return tuple(files)


def _remove_dir_quietly(path: Path) -> None:
    if path.exists():
        shutil.rmtree(path)


class SkillInstallerService:
    """Plans, atomically deploys, and SHA-256 verifies the Skill package."""

    def __init__(
        self,
        *,
        home_dir: Path | None = None,
        copy_fn: Callable[[Path, Path], None] | None = None,
    ) -> None:
        self._home_dir = home_dir
        self._copy_fn = copy_fn or shutil.copy2

    def _resolve_source(self, source_dir: Path) -> tuple[Path, tuple[str, ...]]:
        source = source_dir.resolve()
        if not source.exists() or not source.is_dir():
            raise InstallError(f"Source skill directory does not exist: {source_dir}")
        missing = [rel for rel in REQUIRED_SKILL_INTERNAL_FILES if not (source / rel).is_file()]
        if missing:
            raise InstallError(
                f"Source skill directory is incomplete: missing {missing}",
                details={"missing": missing},
            )
        files = _list_files(source, skip_junk=True)
        for rel in files:
            candidate = source / rel
            if not candidate.resolve().is_relative_to(source):
                raise PathSecurityError(
                    f"Source file symlink escapes skill directory: {rel}",
                    details={"file": rel},
                )
        return source, files

    def _resolve_target(
        self,
        source: Path,
        scope: InstallScope,
        destination: Path | None,
        project_root: Path | None,
    ) -> Path:
        if destination is not None:
            if ".." in destination.parts:
                raise PathSecurityError(
                    f"Target destination rejects relative traversal '..': {destination}",
                    details={"destination": str(destination)},
                )
            non_anchor_parts = destination.parts[1:] if destination.anchor else destination.parts
            if any(":" in part for part in non_anchor_parts):
                raise PathSecurityError(
                    f"Target destination rejects ':' / alternate data streams: {destination}",
                    details={"destination": str(destination)},
                )
            if destination.is_absolute():
                target = destination.resolve()
            else:
                base = (project_root or Path.cwd()).resolve()
                target = (base / destination).resolve()
                if not target.is_relative_to(base):
                    raise PathSecurityError(
                        f"Relative destination escapes project root: {destination}",
                        details={"destination": str(destination), "project_root": str(base)},
                    )
        elif scope == InstallScope.PROJECT:
            base = (project_root or Path.cwd()).resolve()
            target = (base / ".agents" / "skills" / SKILL_NAME).resolve()
        else:
            home = (self._home_dir or Path.home()).resolve()
            target = (home / ".agents" / "skills" / SKILL_NAME).resolve()

        if target == target.parent:
            raise PathSecurityError(f"Refusing to install into filesystem root: {target}")
        if target == source or target.is_relative_to(source):
            raise PathSecurityError(
                f"Target directory cannot be inside source skill directory: {target}",
                details={"source": str(source), "target": str(target)},
            )
        if source.is_relative_to(target):
            raise PathSecurityError(
                f"Target directory cannot contain source skill directory: {target}",
                details={"source": str(source), "target": str(target)},
            )
        return target

    def plan_install(
        self,
        source_dir: Path,
        *,
        scope: InstallScope | str = InstallScope.PROJECT,
        destination: Path | None = None,
        project_root: Path | None = None,
        dry_run: bool = True,
    ) -> InstallPlan:
        """Validate paths and build an `InstallPlan` without modifying disk."""
        norm_scope = _normalize_scope(scope)
        source, files = self._resolve_source(source_dir)
        target = self._resolve_target(source, norm_scope, destination, project_root)
        existing: tuple[str, ...] = ()
        if target.exists():
            if not target.is_dir():
                raise InstallError(f"Target path exists and is not a directory: {target}")
            existing = _list_files(target, skip_junk=False)
        return InstallPlan(
            source_dir=str(source),
            target_dir=str(target),
            scope=norm_scope,
            file_count=len(files),
            files_to_copy=files,
            will_overwrite=bool(existing),
            dry_run=dry_run,
            existing_files=existing,
        )

    def execute_install(
        self,
        source_dir: Path,
        *,
        scope: InstallScope | str = InstallScope.PROJECT,
        destination: Path | None = None,
        project_root: Path | None = None,
        force: bool = False,
        dry_run: bool = False,
    ) -> InstallPlan:
        """Deploy the Skill atomically with backup, rollback, and SHA-256 verification."""
        plan = self.plan_install(
            source_dir,
            scope=scope,
            destination=destination,
            project_root=project_root,
            dry_run=dry_run,
        )
        if dry_run:
            logger.info("Dry-run install planned target=%s files=%d", plan.target_dir, plan.file_count)
            return plan
        if plan.will_overwrite and not force:
            raise InstallError(
                f"Target directory already contains {len(plan.existing_files)} file(s); pass force=True to overwrite",
                details={"target_dir": plan.target_dir, "existing_files": list(plan.existing_files)},
            )

        source = Path(plan.source_dir)
        target = Path(plan.target_dir)
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f".{target.name}.stage-", dir=str(parent)))
        backup: Path | None = None
        swapped = False
        try:
            for rel in plan.files_to_copy:
                src_file = source / rel
                dst_file = staging / rel
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                self._copy_fn(src_file, dst_file)
            self.verify_manifest(source, staging, plan.files_to_copy)
            if target.exists():
                backup = parent / f".{target.name}.bak-{uuid.uuid4().hex[:8]}"
                target.rename(backup)
            staging.rename(target)
            swapped = True
            self.verify_manifest(source, target, plan.files_to_copy)
        except Exception as exc:
            logger.warning("Install failed for target=%s; rolling back: %s", target, exc)
            if swapped and target.exists():
                shutil.rmtree(target, ignore_errors=True)
            if backup is not None and backup.exists():
                backup.rename(target)
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            if isinstance(exc, TcoError):
                raise
            raise InstallError(f"Failed to install skill to {target}: {exc}") from exc
        if backup is not None and backup.exists():
            _remove_dir_quietly(backup)
        logger.info("Installed skill target=%s files=%d scope=%s", target, plan.file_count, plan.scope.value)
        return plan

    @staticmethod
    def compute_manifest(directory: Path, files: Sequence[str] | None = None) -> dict[str, str]:
        """Compute deterministic `{relative_posix: sha256_hex}` manifest."""
        root = directory.resolve()
        rel_list = tuple(files) if files is not None else _list_files(root, skip_junk=False)
        return {rel: _sha256(root / rel) for rel in rel_list}

    def verify_manifest(
        self,
        source_dir: Path,
        target_dir: Path,
        files: Sequence[str] | None = None,
    ) -> dict[str, str]:
        """Verify every copied file in `target_dir` matches `source_dir` SHA-256."""
        source = source_dir.resolve()
        target = target_dir.resolve()
        expected_files = tuple(files) if files is not None else _list_files(source, skip_junk=True)
        src_manifest = self.compute_manifest(source, expected_files)
        actual_files = _list_files(target, skip_junk=False)
        extra = sorted(set(actual_files) - set(expected_files))
        missing = sorted(set(expected_files) - set(actual_files))
        if missing or extra:
            raise InstallError(
                "Installed file set does not match source manifest",
                details={"missing": missing, "extra": extra},
            )
        dst_manifest = self.compute_manifest(target, expected_files)
        mismatched = [rel for rel in expected_files if src_manifest[rel] != dst_manifest[rel]]
        if mismatched:
            raise InstallError(
                f"Post-install SHA-256 mismatch on files: {mismatched}",
                details={"mismatched": mismatched},
            )
        return dst_manifest


__all__ = ["SkillInstallerService"]
