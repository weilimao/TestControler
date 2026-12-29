"""Typed domain error hierarchy for the `tco` engine.

Every error carries a stable machine-readable `code`, a deterministic CLI
`exit_code`, and optional structured `details` for JSON error output.
"""

from __future__ import annotations

from typing import Any

from tco.core.constants import ExitCode


class TcoError(Exception):
    """Base class for all expected `tco` domain and infrastructure errors."""

    code: str = "TCO_ERROR"
    exit_code: int = int(ExitCode.IO_OR_RUNTIME_ERROR)

    def __init__(
        self,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        code: str | None = None,
        exit_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details: dict[str, Any] = dict(details) if details is not None else {}
        if code is not None:
            self.code = code
        if exit_code is not None:
            self.exit_code = int(exit_code)

    def to_dict(self) -> dict[str, Any]:
        """Serialize error payload for CLI `--json` responses."""
        return {
            "error": self.code,
            "message": self.message,
            "exit_code": self.exit_code,
            "details": dict(self.details),
        }

    def __str__(self) -> str:
        if self.details:
            return f"[{self.code}] {self.message} ({self.details})"
        return f"[{self.code}] {self.message}"


class ValidationError(TcoError):
    """Raised when identifiers, schemas, arguments, or invariants are invalid."""

    code = "VALIDATION_ERROR"
    exit_code = int(ExitCode.VALIDATION_ERROR)


class RunStateError(TcoError):
    """Raised on illegal phase transitions, missing runs, or corrupted run state."""

    code = "RUN_STATE_ERROR"
    exit_code = int(ExitCode.VALIDATION_ERROR)


class GateBlockedError(TcoError):
    """Raised when Phase 5 sign-off is blocked by FAIL/BLOCKED items or TD gaps."""

    code = "GATE_BLOCKED"
    exit_code = int(ExitCode.GATE_BLOCKED)


class UnsafeCommandError(TcoError):
    """Raised when a command violates the targeted-testing-only guard."""

    code = "UNSAFE_COMMAND"
    exit_code = int(ExitCode.SECURITY_ERROR)


class PathSecurityError(TcoError):
    """Raised on path traversal, symlink escape, or boundary violations."""

    code = "PATH_SECURITY"
    exit_code = int(ExitCode.SECURITY_ERROR)


class MatrixParseError(TcoError):
    """Raised when a scenario matrix Markdown file cannot be parsed faithfully."""

    code = "MATRIX_PARSE_ERROR"
    exit_code = int(ExitCode.IO_OR_RUNTIME_ERROR)


class InstallError(TcoError):
    """Raised when installing or verifying the deployed Skill package fails."""

    code = "INSTALL_ERROR"
    exit_code = int(ExitCode.IO_OR_RUNTIME_ERROR)


class SkillAuditError(TcoError):
    """Raised when auditing the Skill package fails with blocking defects."""

    code = "SKILL_AUDIT_ERROR"
    exit_code = int(ExitCode.GATE_BLOCKED)


__all__ = [
    "TcoError",
    "ValidationError",
    "RunStateError",
    "GateBlockedError",
    "UnsafeCommandError",
    "PathSecurityError",
    "MatrixParseError",
    "InstallError",
    "SkillAuditError",
]
