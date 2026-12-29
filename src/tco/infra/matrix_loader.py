"""Dynamic Markdown parser implementing `tco.core.protocols.MatrixRepository`."""

from __future__ import annotations

import logging
import re
from pathlib import Path

from tco.core.constants import (
    LAYER_EXPECTED_SM_COUNTS,
    LAYER_MATRIX_FILES,
    LAYERS,
    MATRIX_HEADER_EXPECTED,
    MATRIX_SECTION_21_START_PATTERN,
    MATRIX_SECTION_END_PATTERN,
    MATRIX_SM_ROW_PATTERN,
    SKILL_REL_DIR,
    SM_ID_PATTERN,
    Layer,
)
from tco.core.errors import MatrixParseError, PathSecurityError
from tco.core.models import ScenarioDimension

logger = logging.getLogger(__name__)

_SECTION_12_START_PATTERN = re.compile(r"^### 1\.2[^\n]*\n", re.MULTILINE)
_SM_MENTION_PATTERN = re.compile(r"\b(SM-[A-Z0-9]+-\d+)\b")
_SEPARATOR_CELL_PATTERN = re.compile(r"^:?-{2,}:?$")
_UNESCAPED_PIPE_SPLIT_PATTERN = re.compile(r"(?<!\\)\|")


def _default_skill_root() -> Path:
    return Path(__file__).resolve().parents[3] / SKILL_REL_DIR


def _coerce_layer(layer: Layer | str) -> Layer:
    if isinstance(layer, Layer):
        return layer
    try:
        return Layer(layer)
    except ValueError as exc:
        raise MatrixParseError(
            f"Unknown scenario matrix layer: '{layer}'",
            details={"layer": str(layer), "allowed": [item.value for item in LAYERS]},
        ) from exc


def _split_markdown_row(line: str, path: Path, line_no: int) -> list[str]:
    stripped = line.strip()
    if not stripped.startswith("|") or not stripped.endswith("|") or stripped.endswith(r"\|"):
        raise MatrixParseError(
            f"Malformed Markdown table row in {path.name}:{line_no}",
            details={"file": str(path), "line": line_no, "content": stripped},
        )
    inner = stripped[1:-1]
    cells = [cell.replace(r"\|", "|").strip() for cell in _UNESCAPED_PIPE_SPLIT_PATTERN.split(inner)]
    return cells


def _slice_section(text: str, start_pattern: re.Pattern[str]) -> str | None:
    start_match = start_pattern.search(text)
    if start_match is None:
        return None
    tail = text[start_match.end() :]
    end_match = MATRIX_SECTION_END_PATTERN.search(tail)
    return tail if end_match is None else tail[: end_match.start()]


class MarkdownMatrixRepository:
    """Loads `SM-*` scenario dimensions dynamically from §2.1 of matrix Markdown files."""

    def __init__(
        self,
        skill_root: Path | None = None,
        *,
        enforce_expected_counts: bool = True,
    ) -> None:
        self._skill_root = (skill_root if skill_root is not None else _default_skill_root()).resolve()
        self._enforce_expected_counts = enforce_expected_counts

    def matrix_path(self, layer: Layer | str) -> Path:
        """Resolve and confine the Markdown path for a layer's scenario matrix."""
        layer_enum = _coerce_layer(layer)
        filename = LAYER_MATRIX_FILES[layer_enum]
        candidate = self._skill_root / "references" / filename
        resolved = candidate.resolve(strict=False)
        if not resolved.is_relative_to(self._skill_root):
            raise PathSecurityError(
                f"Scenario matrix path escapes skill root: '{filename}'",
                details={"skill_root": str(self._skill_root), "resolved": str(resolved)},
            )
        return resolved

    def _read_matrix_text(self, path: Path) -> str:
        if not path.is_file():
            raise MatrixParseError(
                f"Scenario matrix file not found: '{path}'",
                details={"file": str(path)},
            )
        try:
            return path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise MatrixParseError(
                f"Failed to read scenario matrix '{path.name}' as UTF-8: {exc}",
                details={"file": str(path)},
            ) from exc

    def _parse_section_21(
        self,
        text: str,
        layer: Layer,
        path: Path,
    ) -> tuple[ScenarioDimension, ...]:
        section = _slice_section(text, MATRIX_SECTION_21_START_PATTERN)
        if section is None:
            raise MatrixParseError(
                f"Missing section '### 2.1' in scenario matrix '{path.name}'",
                details={"file": str(path), "layer": layer.value},
            )
        table_lines: list[tuple[int, str]] = []
        for idx, line in enumerate(section.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("|"):
                table_lines.append((idx, stripped))
            elif table_lines:
                break
        if len(table_lines) < 3:
            raise MatrixParseError(
                f"Section 2.1 in '{path.name}' must contain header, separator, and data rows",
                details={"file": str(path), "table_line_count": len(table_lines)},
            )
        header_line_no, header_raw = table_lines[0]
        header_cells = tuple(_split_markdown_row(header_raw, path, header_line_no))
        if header_cells != MATRIX_HEADER_EXPECTED:
            raise MatrixParseError(
                f"Unexpected §2.1 table header in '{path.name}'",
                details={
                    "file": str(path),
                    "expected": list(MATRIX_HEADER_EXPECTED),
                    "actual": list(header_cells),
                },
            )
        sep_line_no, sep_raw = table_lines[1]
        sep_cells = _split_markdown_row(sep_raw, path, sep_line_no)
        if len(sep_cells) != len(MATRIX_HEADER_EXPECTED) or not all(
            _SEPARATOR_CELL_PATTERN.fullmatch(cell) for cell in sep_cells
        ):
            raise MatrixParseError(
                f"Malformed §2.1 header separator row in '{path.name}'",
                details={"file": str(path), "line": sep_line_no, "cells": sep_cells},
            )

        dimensions: list[ScenarioDimension] = []
        seen_ids: set[str] = set()
        expected_prefix = f"SM-{layer.value}-"
        for line_no, raw_row in table_lines[2:]:
            row_match = MATRIX_SM_ROW_PATTERN.match(raw_row)
            if row_match is None:
                raise MatrixParseError(
                    f"Malformed SM row in '{path.name}' §2.1 (relative line {line_no})",
                    details={"file": str(path), "line": line_no, "content": raw_row},
                )
            cells = _split_markdown_row(raw_row, path, line_no)
            if len(cells) != len(MATRIX_HEADER_EXPECTED):
                raise MatrixParseError(
                    f"Expected {len(MATRIX_HEADER_EXPECTED)} columns in '{path.name}' §2.1",
                    details={"file": str(path), "line": line_no, "column_count": len(cells)},
                )
            sm_id = row_match.group(1)
            if not sm_id.startswith(expected_prefix):
                raise MatrixParseError(
                    f"SM ID '{sm_id}' in '{path.name}' does not match layer '{layer.value}'",
                    details={"file": str(path), "sm_id": sm_id, "layer": layer.value},
                )
            if sm_id in seen_ids:
                raise MatrixParseError(
                    f"Duplicate SM ID '{sm_id}' in '{path.name}'",
                    details={"file": str(path), "sm_id": sm_id},
                )
            title, test_points, min_assertions, common_blind_spots = cells[1:]
            if not all((title, test_points, min_assertions, common_blind_spots)):
                raise MatrixParseError(
                    f"Empty cell in '{sm_id}' row of '{path.name}'",
                    details={"file": str(path), "sm_id": sm_id},
                )
            seen_ids.add(sm_id)
            dimensions.append(
                ScenarioDimension(
                    sm_id=sm_id,
                    layer=layer,
                    title=title,
                    test_points=test_points,
                    min_assertions=min_assertions,
                    common_blind_spots=common_blind_spots,
                )
            )
        return tuple(dimensions)

    def _verify_section_12_subset(
        self,
        text: str,
        valid_ids: set[str],
        path: Path,
    ) -> None:
        section_12 = _slice_section(text, _SECTION_12_START_PATTERN)
        if section_12 is None:
            logger.debug("No section '### 1.2' found in '%s'; skipping subset check", path.name)
            return
        mentions = set(_SM_MENTION_PATTERN.findall(section_12))
        unknown = sorted(mentions - valid_ids)
        if unknown:
            raise MatrixParseError(
                f"Section 1.2 in '{path.name}' references SM IDs absent from §2.1: {unknown}",
                details={"file": str(path), "invalid_refs": unknown},
            )

    def load_layer(self, layer: Layer | str) -> tuple[ScenarioDimension, ...]:
        """Parse and validate all `SM-*` dimensions defined for one layer."""
        layer_enum = _coerce_layer(layer)
        path = self.matrix_path(layer_enum)
        text = self._read_matrix_text(path)
        dimensions = self._parse_section_21(text, layer_enum, path)
        if self._enforce_expected_counts:
            expected_count = LAYER_EXPECTED_SM_COUNTS[layer_enum]
            if len(dimensions) != expected_count:
                raise MatrixParseError(
                    f"Layer '{layer_enum.value}' matrix '{path.name}' expected "
                    f"{expected_count} SM dimensions, found {len(dimensions)}",
                    details={
                        "file": str(path),
                        "layer": layer_enum.value,
                        "expected": expected_count,
                        "actual": len(dimensions),
                    },
                )
        self._verify_section_12_subset(text, {dim.sm_id for dim in dimensions}, path)
        logger.debug("Loaded %d SM dimensions for layer %s from %s", len(dimensions), layer_enum.value, path.name)
        return dimensions

    def load_all(self) -> dict[str, tuple[ScenarioDimension, ...]]:
        """Parse and return all 5 scenario matrices keyed by layer value."""
        return {layer.value: self.load_layer(layer) for layer in LAYERS}

    def get_dimension(self, sm_id: str) -> ScenarioDimension | None:
        """Look up a single `SM-*` dimension by exact identifier."""
        if not SM_ID_PATTERN.fullmatch(sm_id):
            return None
        layer_token = sm_id.split("-", 2)[1]
        for dim in self.load_layer(layer_token):
            if dim.sm_id == sm_id:
                return dim
        return None


__all__ = ["MarkdownMatrixRepository"]
