"""Guarded `shell=False` subprocess executor implementing `CommandExecutor`."""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import os
import re
import subprocess
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from tco.core.constants import (
    COMMAND_SEGMENT_SPLIT_PATTERN,
    DEFAULT_COMMAND_TIMEOUT_SECONDS,
    FORBIDDEN_GLOBAL_TEST_PATTERNS,
    MAX_COMMAND_TIMEOUT_SECONDS,
    MAX_OUTPUT_SNIPPET_BYTES,
)
from tco.core.errors import PathSecurityError, UnsafeCommandError, ValidationError
from tco.core.models import CommandResult

logger = logging.getLogger(__name__)

_POSIX_SHELLS: frozenset[str] = frozenset({"sh", "bash", "zsh", "ash", "dash", "ksh"})
_PS_SHELLS: frozenset[str] = frozenset({"powershell", "pwsh"})
_POSIX_SHORT_C_FLAG = re.compile(r"^-[a-zA-Z]*c$")
_KNOWN_RUNNER_NAMES: frozenset[str] = frozenset({
    "pytest", "python", "python3", "npm", "pnpm", "yarn",
    "jest", "vitest", "mvn", "gradle", "gradlew", "go", "cargo", "dotnet",
})
_TRUNCATION_MARKER = "\n...[truncated]"


@dataclass(frozen=True)
class DetailedCommandResult(CommandResult):
    """`CommandResult` subclass carrying deterministic SHA-256 digest of full output."""

    output_sha256: str = ""


def compute_output_sha256(stdout: str, stderr: str) -> str:
    """Compute SHA-256 hex digest over UTF-8 encoded `(stdout, stderr)` separated by NUL."""
    digest = hashlib.sha256()
    digest.update(stdout.encode("utf-8", errors="replace"))
    digest.update(b"\x00")
    digest.update(stderr.encode("utf-8", errors="replace"))
    return digest.hexdigest()


def _decode_output(raw: bytes | str | None) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        return raw.decode("utf-8", errors="replace")
    return raw


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return text
    marker_bytes = len(_TRUNCATION_MARKER.encode("utf-8"))
    budget = max(0, max_bytes - marker_bytes)
    clipped = encoded[:budget].decode("utf-8", errors="ignore")
    return clipped + _TRUNCATION_MARKER


def _normalize_leading_executable(segment: str) -> str:
    tokens = segment.split(maxsplit=1)
    if not tokens:
        return ""
    head = tokens[0].strip("\"'")
    name = PureWindowsPath(head).name
    lowered = name.lower()
    for suffix in (".exe", ".cmd", ".bat"):
        if lowered.endswith(suffix):
            name = name[: -len(suffix)]
            lowered = name.lower()
            break
    if lowered in _KNOWN_RUNNER_NAMES or lowered.startswith("python3."):
        return f"{name} {tokens[1]}" if len(tokens) > 1 else name
    return segment


def _strip_outer_quotes(text: str) -> str:
    stripped = text.strip()
    while len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in ("'", '"'):
        stripped = stripped[1:-1].strip()
    return stripped


def _decode_encoded_ps_command(payload: str, argv: Sequence[str]) -> str:
    raw = _strip_outer_quotes(payload)
    if not raw:
        raise UnsafeCommandError(
            "Empty PowerShell encoded command rejected",
            details={"argv": list(argv)},
        )
    try:
        decoded_bytes = base64.b64decode(raw, validate=True)
        if not decoded_bytes or len(decoded_bytes) % 2 != 0:
            raise ValueError("Invalid UTF-16LE byte length")
        return decoded_bytes.decode("utf-16-le", errors="strict")
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise UnsafeCommandError(
            "Opaque or invalid PowerShell encoded command rejected",
            details={"argv": list(argv), "reason": str(exc)},
        ) from exc


def _is_ps_flag(token_lower: str, full_name: str, min_len: int) -> bool:
    if token_lower in ("-c", "-ec") and (
        (full_name == "-command" and token_lower == "-c")
        or (full_name == "-encodedcommand" and token_lower == "-ec")
    ):
        return True
    return len(token_lower) >= min_len and token_lower.startswith("-") and full_name.startswith(token_lower)


def _extract_candidate_commands(argv: Sequence[str]) -> list[str]:
    joined = " ".join(part.strip() for part in argv if part.strip())
    candidates: list[str] = [joined]
    head_name = PureWindowsPath(argv[0].strip("\"'")).name.lower()
    for suffix in (".exe", ".cmd", ".bat"):
        if head_name.endswith(suffix):
            head_name = head_name[: -len(suffix)]
            break
    if head_name in _POSIX_SHELLS:
        for idx, token in enumerate(argv[1:], start=1):
            if _POSIX_SHORT_C_FLAG.fullmatch(token.strip()) and idx + 1 < len(argv):
                candidates.append(_strip_outer_quotes(argv[idx + 1]))
                candidates.append(_strip_outer_quotes(" ".join(argv[idx + 1 :])))
    elif head_name == "cmd":
        for idx, token in enumerate(argv[1:], start=1):
            if token.strip().lower() in ("/c", "/k") and idx + 1 < len(argv):
                candidates.append(_strip_outer_quotes(argv[idx + 1]))
                candidates.append(_strip_outer_quotes(" ".join(argv[idx + 1 :])))
    elif head_name in _PS_SHELLS:
        for idx, token in enumerate(argv[1:], start=1):
            tok_lower = token.strip().lower()
            if _is_ps_flag(tok_lower, "-encodedcommand", 3):
                if idx + 1 >= len(argv):
                    raise UnsafeCommandError("Missing PowerShell encoded command payload", details={"argv": list(argv)})
                candidates.append(_decode_encoded_ps_command(argv[idx + 1], argv))
            elif _is_ps_flag(tok_lower, "-command", 2) and idx + 1 < len(argv):
                candidates.append(_strip_outer_quotes(argv[idx + 1]))
                candidates.append(_strip_outer_quotes(" ".join(argv[idx + 1 :])))
    return candidates


def _check_segment(segment: str, argv: Sequence[str]) -> None:
    stripped = _strip_outer_quotes(segment)
    if not stripped:
        return
    variants = (stripped, _normalize_leading_executable(stripped))
    for label, pattern in FORBIDDEN_GLOBAL_TEST_PATTERNS:
        if any(pattern.fullmatch(variant) for variant in variants):
            raise UnsafeCommandError(
                f"Blocked forbidden global test command ({label}): '{stripped}'",
                details={"rule": label, "segment": stripped, "argv": list(argv)},
            )


class SubprocessCommandExecutor:
    """Executes targeted local commands with `shell=False`, guard checks, and cwd confinement."""

    def __init__(
        self,
        workspace_root: Path,
        *,
        max_timeout_seconds: int = MAX_COMMAND_TIMEOUT_SECONDS,
        max_output_bytes: int = MAX_OUTPUT_SNIPPET_BYTES,
    ) -> None:
        if not isinstance(workspace_root, Path):
            raise ValidationError("workspace_root must be a pathlib.Path instance")
        if isinstance(max_timeout_seconds, bool) or not (1 <= max_timeout_seconds <= MAX_COMMAND_TIMEOUT_SECONDS):
            raise ValidationError(
                f"max_timeout_seconds must be between 1 and {MAX_COMMAND_TIMEOUT_SECONDS}",
                details={"max_timeout_seconds": max_timeout_seconds},
            )
        if isinstance(max_output_bytes, bool) or max_output_bytes <= 0:
            raise ValidationError("max_output_bytes must be a positive integer")
        self._workspace_root = workspace_root.resolve(strict=False)
        self._max_timeout_seconds = max_timeout_seconds
        self._max_output_bytes = max_output_bytes

    def validate_command(self, argv: Sequence[str]) -> tuple[str, ...]:
        """Validate `argv` structure and reject forbidden global test commands."""
        if isinstance(argv, (str, bytes, bytearray)) or not isinstance(argv, Sequence) or not argv:
            raise UnsafeCommandError("Command argv must be a non-empty sequence of strings")
        normalized_argv: list[str] = []
        for item in argv:
            if not isinstance(item, str) or "\x00" in item:
                raise UnsafeCommandError("Command argv entries must be NUL-free strings")
            normalized_argv.append(item)
        if not normalized_argv[0].strip():
            raise UnsafeCommandError("Command executable cannot be empty")
        for candidate in _extract_candidate_commands(normalized_argv):
            for segment in COMMAND_SEGMENT_SPLIT_PATTERN.split(candidate):
                _check_segment(segment, normalized_argv)
        return tuple(normalized_argv)

    def _confine_cwd(self, cwd: Path) -> Path:
        if not isinstance(cwd, Path):
            raise ValidationError("cwd must be a pathlib.Path instance")
        candidate = cwd if cwd.is_absolute() else (self._workspace_root / cwd)
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self._workspace_root):
            raise PathSecurityError(
                f"Execution cwd escapes workspace root: '{cwd}'",
                details={"cwd": str(cwd), "resolved": str(resolved), "workspace": str(self._workspace_root)},
            )
        if candidate.is_symlink():
            target = candidate.resolve(strict=False)
            if not target.is_relative_to(self._workspace_root):
                raise PathSecurityError(
                    f"Execution cwd symlink escapes workspace root: '{cwd}'",
                    details={"cwd": str(cwd), "target": str(target)},
                )
        return resolved

    def _build_result(
        self,
        argv: tuple[str, ...],
        exit_code: int,
        stdout: str,
        stderr: str,
        duration_ms: int,
        *,
        timed_out: bool = False,
    ) -> DetailedCommandResult:
        output_hash = compute_output_sha256(stdout, stderr)
        return DetailedCommandResult(
            argv=argv,
            exit_code=exit_code,
            stdout=_truncate_utf8(stdout, self._max_output_bytes),
            stderr=_truncate_utf8(stderr, self._max_output_bytes),
            duration_ms=max(0, duration_ms),
            timed_out=timed_out,
            output_sha256=output_hash,
        )

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        timeout_seconds: int = DEFAULT_COMMAND_TIMEOUT_SECONDS,
        env: Mapping[str, str] | None = None,
    ) -> DetailedCommandResult:
        """Execute validated `argv` inside confined `cwd` with timeout bounds."""
        safe_argv = self.validate_command(argv)
        resolved_cwd = self._confine_cwd(cwd)
        if isinstance(timeout_seconds, bool) or not (1 <= timeout_seconds <= self._max_timeout_seconds):
            raise ValidationError(
                f"timeout_seconds must be between 1 and {self._max_timeout_seconds}",
                details={"timeout_seconds": timeout_seconds},
            )
        if not resolved_cwd.is_dir():
            return self._build_result(
                safe_argv,
                127,
                "",
                f"Working directory does not exist: {resolved_cwd}",
                0,
            )

        run_env = dict(os.environ)
        if env is not None:
            run_env.update(env)
        started = time.monotonic()
        try:
            proc = subprocess.run(
                list(safe_argv),
                cwd=str(resolved_cwd),
                env=run_env,
                capture_output=True,
                text=False,
                shell=False,
                timeout=timeout_seconds,
                check=False,
            )
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return self._build_result(
                safe_argv,
                proc.returncode,
                _decode_output(proc.stdout),
                _decode_output(proc.stderr),
                elapsed_ms,
            )
        except subprocess.TimeoutExpired as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            stdout = _decode_output(exc.stdout)
            stderr = _decode_output(exc.stderr)
            note = f"Command timed out after {timeout_seconds}s"
            combined_stderr = f"{stderr}\n{note}" if stderr else note
            logger.warning("Command timed out after %ds: %s", timeout_seconds, safe_argv[0])
            return self._build_result(
                safe_argv,
                124,
                stdout,
                combined_stderr,
                elapsed_ms,
                timed_out=True,
            )
        except FileNotFoundError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return self._build_result(safe_argv, 127, "", f"Executable not found: {exc}", elapsed_ms)
        except PermissionError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return self._build_result(safe_argv, 126, "", f"Permission denied: {exc}", elapsed_ms)
        except OSError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            return self._build_result(safe_argv, 126, "", f"OS execution error: {exc}", elapsed_ms)


__all__ = [
    "DetailedCommandResult",
    "SubprocessCommandExecutor",
    "compute_output_sha256",
]
