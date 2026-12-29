"""Command-line interface layer for the `tco` orchestration engine."""

from tco.cli.context import CliDependencies, default_dependencies
from tco.cli.main import build_parser, main

__all__ = [
    "CliDependencies",
    "build_parser",
    "default_dependencies",
    "main",
]
