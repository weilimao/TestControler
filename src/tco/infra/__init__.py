"""Infrastructure layer implementations of `tco.core.protocols`."""

from tco.infra.artifact_store import FileArtifactStore
from tco.infra.clock import FixedClock, SystemClock
from tco.infra.git_inspector import (
    API_PATH_KEYWORDS,
    BACKEND_EXTENSIONS,
    BE_PATH_KEYWORDS,
    DATA_EXTENSIONS,
    DATA_PATH_KEYWORDS,
    E2E_PATH_KEYWORDS,
    FE_PATH_KEYWORDS,
    FRONTEND_EXTENSIONS,
    GitChangeInspector,
    ScopeDrift,
    classify_layers,
    detect_scope_drift,
)
from tco.infra.matrix_loader import MarkdownMatrixRepository
from tco.infra.subprocess_executor import (
    DetailedCommandResult,
    SubprocessCommandExecutor,
    compute_output_sha256,
)

__all__ = [
    "API_PATH_KEYWORDS",
    "BACKEND_EXTENSIONS",
    "BE_PATH_KEYWORDS",
    "DATA_EXTENSIONS",
    "DATA_PATH_KEYWORDS",
    "DetailedCommandResult",
    "E2E_PATH_KEYWORDS",
    "FE_PATH_KEYWORDS",
    "FRONTEND_EXTENSIONS",
    "FileArtifactStore",
    "FixedClock",
    "GitChangeInspector",
    "MarkdownMatrixRepository",
    "ScopeDrift",
    "SubprocessCommandExecutor",
    "SystemClock",
    "classify_layers",
    "compute_output_sha256",
    "detect_scope_drift",
]
