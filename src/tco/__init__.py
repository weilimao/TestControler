"""Test Closure Orchestrator (tco) CLI engine.

Zero-dependency, tech-stack-agnostic 5-phase orchestration engine implementing
the `test-closure-orchestrator` protocol.
"""

from tco.core.constants import SCHEMA_VERSION, SKILL_NAME, TCO_VERSION

__version__ = TCO_VERSION
__schema_version__ = SCHEMA_VERSION
__skill_name__ = SKILL_NAME

__all__ = [
    "__version__",
    "__schema_version__",
    "__skill_name__",
]
