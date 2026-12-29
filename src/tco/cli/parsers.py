"""Argparse parser and subcommand definitions for the `tco` CLI."""

from __future__ import annotations

import argparse

from tco.core.constants import (
    TCO_VERSION,
    ChangeType,
    Layer,
    ScenarioCategory,
    TeardownStatus,
)


def _add_common_options(parser: argparse.ArgumentParser, *, is_subparser: bool) -> None:
    default = argparse.SUPPRESS if is_subparser else None
    parser.add_argument("--json", action="store_true", default=(argparse.SUPPRESS if is_subparser else False), help="Emit machine-readable JSON output")
    parser.add_argument("--verbose", action="store_true", default=(argparse.SUPPRESS if is_subparser else False), help="Enable debug logging on stderr")
    parser.add_argument("--workspace", default=default, help="Target workspace root directory (defaults to cwd)")
    parser.add_argument("--store-dir", default=default, help="Override `.tco` state directory path")
    parser.add_argument("--skill-root", default=default, help="Override bundled `skills/test-closure-orchestrator` path")


def _build_meta_parsers(subparsers: argparse._SubParsersAction[argparse.ArgumentParser], common: argparse.ArgumentParser) -> None:
    audit = subparsers.add_parser("audit-skill", parents=[common], help="Audit the 15 Skill files against RUB-01..30")
    audit.add_argument("--target", default=None, help="Repository or Skill directory to audit")
    audit.add_argument("--write-report", default=None, help="Optional output path for the Markdown audit report")

    install = subparsers.add_parser("install", parents=[common], help="Safely deploy the self-contained Skill directory")
    install.add_argument("--source", default=None, help="Source Skill directory (defaults to bundled Skill)")
    install.add_argument("--scope", choices=("project", "user", "global"), default="project", help="Deployment scope")
    install.add_argument("--dest", default=None, help="Explicit target directory override")
    install.add_argument("--project-root", default=None, help="Project root for project-scope installs")
    install.add_argument("--dry-run", action="store_true", help="Plan deployment without modifying disk")
    install.add_argument("--force", action="store_true", help="Overwrite existing target directory contents")

    matrices = subparsers.add_parser("check-matrices", parents=[common], help="Validate scenario matrix §2.1 parsing (48 SM-*)")
    matrices.add_argument("--layer", choices=tuple(item.value for item in Layer), default=None, help="Validate only one layer")

    diff = subparsers.add_parser("inspect-diff", parents=[common], help="Inspect Git changed files and layer hints")
    diff.add_argument("--base-ref", default=None, help="Optional Git base ref (e.g. HEAD~1 or main)")
    diff.add_argument("--baseline", default=None, help="Comma-separated Phase 1 baseline files for drift detection")

    demo = subparsers.add_parser("demo", parents=[common], help="Run a self-contained live Phase 1-5 demo")
    demo.add_argument("--keep-dir", default=None, help="Optional empty directory to retain demo artifacts")


def _build_planning_parsers(subparsers: argparse._SubParsersAction[argparse.ArgumentParser], common: argparse.ArgumentParser) -> None:
    init_p = subparsers.add_parser("init", parents=[common], help="Phase 1: initialize a new ClosureRun")
    init_p.add_argument("--run-id", required=True, help="Unique run identifier")
    init_p.add_argument("--task", required=True, help="Human-readable task name")
    init_p.add_argument("--owner", required=True, help="Owner or agent identifier")
    init_p.add_argument("--baseline", required=True, help="Acceptance baseline reference")
    init_p.add_argument("--branch", default="", help="Branch or scope label")
    init_p.add_argument("--files", default=None, help="Comma-separated explicit changed files")
    init_p.add_argument("--base-ref", default=None, help="Optional Git base ref for change detection")
    init_p.add_argument("--no-detect-changes", action="store_true", help="Skip automatic Git change detection")
    init_p.add_argument("--excluded-scope", default="", help="Excluded global test scope")
    init_p.add_argument("--exclusion-reason", default="", help="Rationale for excluding global tests")
    init_p.add_argument("--e2e-hit", choices=("true", "false", "auto"), default="auto", help="Override E2E layer hit hint")
    init_p.add_argument("--auto-register-change", action="store_true", help="Auto-create CHG-01 from detected files")

    req_p = subparsers.add_parser("add-req", parents=[common], help="Phase 1: register or replace a REQ-* entry")
    req_p.add_argument("--run-id", required=True)
    req_p.add_argument("--req-id", required=True)
    req_p.add_argument("--description", required=True)
    req_p.add_argument("--acceptance", required=True)
    req_p.add_argument("--change-ids", default="", help="Comma-separated CHG-* IDs")
    req_p.add_argument("--replace", action="store_true")

    chg_p = subparsers.add_parser("add-chg", parents=[common], help="Phase 1: register or replace a CHG-* entry")
    chg_p.add_argument("--run-id", required=True)
    chg_p.add_argument("--chg-id", required=True)
    chg_p.add_argument("--files", required=True, help="Comma-separated workspace-relative files")
    chg_p.add_argument("--type", choices=tuple(item.value for item in ChangeType), default=ChangeType.MODIFY.value)
    chg_p.add_argument("--summary", required=True)
    chg_p.add_argument("--boundary-note", default="")
    chg_p.add_argument("--req-ids", default="", help="Comma-separated REQ-* IDs")
    chg_p.add_argument("--replace", action="store_true")

    layer_p = subparsers.add_parser("set-layers", parents=[common], help="Phase 1: compute or set five-layer decisions")
    layer_p.add_argument("--run-id", required=True)
    layer_p.add_argument("--auto", action="store_true", help="Auto-infer decisions from registered CHG-* files")
    layer_p.add_argument("--e2e-hit", choices=("true", "false", "auto"), default="auto")
    layer_p.add_argument("--single-layer-only", action="store_true", help="Enforce E2E=否 single-layer constraint")
    layer_p.add_argument("--layer", action="append", default=[], help="Explicit spec LAYER:yes|no:reason (repeatable)")

    scope_p = subparsers.add_parser("set-scope", parents=[common], help="Phase 1: define local execution scopes")
    scope_p.add_argument("--run-id", required=True)
    scope_p.add_argument("--scope-json", action="append", default=[], help="LocalTestScope JSON object (repeatable)")
    scope_p.add_argument("--loc-id", default=None)
    scope_p.add_argument("--layer", choices=tuple(item.value for item in Layer), default=None)
    scope_p.add_argument("--selector", default=None)
    scope_p.add_argument("--command", default=None)
    scope_p.add_argument("--prereq", default="")
    scope_p.add_argument("--excluded-scope", required=True)
    scope_p.add_argument("--exclusion-reason", required=True)

    case_p = subparsers.add_parser("add-case", parents=[common], help="Phase 2: add or replace a TC-* specification")
    case_p.add_argument("--run-id", required=True)
    case_p.add_argument("--case-id", required=True)
    case_p.add_argument("--req-ids", required=True, help="Comma-separated REQ-* IDs")
    case_p.add_argument("--chg-ids", required=True, help="Comma-separated CHG-* IDs")
    case_p.add_argument("--sm-id", required=True)
    case_p.add_argument("--loop-nodes", default="", help="Comma-separated LOOP-*-* IDs")
    case_p.add_argument("--single-layer", action="store_true", help="Mark as canonical E2E=否 single-layer case")
    case_p.add_argument("--layer", choices=tuple(item.value for item in Layer), required=True)
    case_p.add_argument("--category", choices=tuple(item.value for item in ScenarioCategory), default=ScenarioCategory.POSITIVE.value)
    case_p.add_argument("--preconditions", required=True)
    case_p.add_argument("--steps", required=True)
    case_p.add_argument("--expected", required=True)
    case_p.add_argument("--cleanup", required=True)
    case_p.add_argument("--local-scope-id", default="")

    loop_p = subparsers.add_parser("add-loop", parents=[common], help="Phase 2-3: add or replace a LOOP-*-* node")
    loop_p.add_argument("--run-id", required=True)
    loop_p.add_argument("--node-id", required=True)
    loop_p.add_argument("--loop-id", required=True)
    loop_p.add_argument("--loop-name", required=True)
    loop_p.add_argument("--action", required=True)
    loop_p.add_argument("--case-ids", default="", help="Comma-separated bound TC-* IDs")
    loop_p.add_argument("--bp-input", required=True)
    loop_p.add_argument("--bp-writeback", required=True)
    loop_p.add_argument("--bp-downstream", required=True)
    loop_p.add_argument("--bp-cleanup", required=True)
    loop_p.add_argument("--closure-status", default="N/A")
    loop_p.add_argument("--is-exception", choices=("true", "false", "auto"), default="auto")

    val_p = subparsers.add_parser("validate", parents=[common], help="Validate Phase 1/2/3 exit criteria and optionally advance")
    val_p.add_argument("--run-id", required=True)
    val_p.add_argument("--phase", choices=("1", "2", "3", "auto"), default="auto")
    val_p.add_argument("--advance", action="store_true", help="Advance to the next phase when checks pass")


def _build_exec_parsers(subparsers: argparse._SubParsersAction[argparse.ArgumentParser], common: argparse.ArgumentParser) -> None:
    run_p = subparsers.add_parser("run-case", parents=[common], help="Phase 4: execute one targeted TC-* command")
    run_p.add_argument("--run-id", required=True)
    run_p.add_argument("--case-id", required=True)
    run_p.add_argument("--timeout", type=int, default=120)
    run_p.add_argument("--expect", action="append", default=[], help="Expected output substring (repeatable)")
    run_p.add_argument("--simulated", action="store_true", help="Flag recorded evidence as simulated")
    run_p.add_argument("cmd", nargs=argparse.REMAINDER, help="Targeted command argv after `--`")

    blk_p = subparsers.add_parser("mark-blocked", parents=[common], help="Phase 4: truthfully mark a TC-* as BLOCKED")
    blk_p.add_argument("--run-id", required=True)
    blk_p.add_argument("--case-id", required=True)
    blk_p.add_argument("--reason", required=True)
    blk_p.add_argument("--command", default="N/A（未执行）")

    lb_p = subparsers.add_parser("loopback", parents=[common], help="Phase 4: record or update a loopback re-orchestration event")
    lb_p.add_argument("--run-id", required=True)
    lb_p.add_argument("--trigger-case-id", default=None)
    lb_p.add_argument("--description", default=None)
    lb_p.add_argument("--add-chg-json", action="append", default=[], help="ChangeItem JSON object (repeatable)")
    lb_p.add_argument("--add-layer-hit", action="append", default=[], help="LAYER:reason to expand (repeatable)")
    lb_p.add_argument("--recomputed-sm-ids", default="", help="Comma-separated recomputed SM-* IDs")
    lb_p.add_argument("--add-case-json", action="append", default=[], help="TestCase JSON object (repeatable)")
    lb_p.add_argument("--target-phase", choices=("1", "2", "3"), default="1")
    lb_p.add_argument("--update-round", type=int, default=None, help="Update rerun result for an existing round")
    lb_p.add_argument("--rerun-result", default=None, help="Outcome summary for --update-round")

    td_p = subparsers.add_parser("teardown", parents=[common], help="Phase 5: record one TD-01..08 cleanup result")
    td_p.add_argument("--run-id", required=True)
    td_p.add_argument("--td-id", required=True)
    td_p.add_argument("--status", choices=tuple(item.value for item in TeardownStatus), required=True)
    td_p.add_argument("--action", default="")
    td_p.add_argument("--verify", default="")
    td_p.add_argument("--na-reason", default="")
    td_p.add_argument("--reason", default="")
    td_p.add_argument("--impact-scope", default="")
    td_p.add_argument("--approved-by", default="")
    td_p.add_argument("--source-instruction", default="")
    td_p.add_argument("--residual-risk", default="")

    w_p = subparsers.add_parser("waive", parents=[common], help="Phase 5: register a five-element user waiver")
    w_p.add_argument("--run-id", required=True)
    w_p.add_argument("--target-id", required=True)
    w_p.add_argument("--reason", required=True)
    w_p.add_argument("--impact-scope", required=True)
    w_p.add_argument("--approved-by", required=True)
    w_p.add_argument("--source-instruction", required=True)
    w_p.add_argument("--residual-risk", required=True)

    gate_p = subparsers.add_parser("gate", parents=[common], help="Phase 5: evaluate GATE-01..10 and overall verdict")
    gate_p.add_argument("--run-id", required=True)
    gate_p.add_argument("--signed-off-by", default="tco-cli")
    gate_p.add_argument("--strict", action="store_true", help="Raise GateBlockedError when blocked")
    gate_p.add_argument("--no-advance", action="store_true", help="Do not advance run phase to Phase 5")

    rnd_p = subparsers.add_parser("render", parents=[common], help="Render standardized Markdown artifacts")
    rnd_p.add_argument("--run-id", required=True)
    rnd_p.add_argument("--kind", choices=("plan", "cases", "loop", "gate", "report", "all"), default="all")
    rnd_p.add_argument("--stdout", action="store_true", help="Emit Markdown content instead of only writing files")
    rnd_p.add_argument("--output-dir", default=None, help="Optional custom output directory")

    st_p = subparsers.add_parser("status", parents=[common], help="Show run summary or list all persisted runs")
    st_p.add_argument("--run-id", default=None, help="Run ID to inspect (omit to list all runs)")


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level `tco` `ArgumentParser`."""
    parser = argparse.ArgumentParser(
        prog="tco",
        description="Test Closure Orchestrator (tco) — zero-dependency 5-phase CLI engine.",
    )
    parser.add_argument("--version", action="version", version=f"tco {TCO_VERSION}")
    _add_common_options(parser, is_subparser=False)

    common = argparse.ArgumentParser(add_help=False)
    _add_common_options(common, is_subparser=True)

    subparsers = parser.add_subparsers(dest="subcommand", required=True, metavar="COMMAND")
    _build_meta_parsers(subparsers, common)
    _build_planning_parsers(subparsers, common)
    _build_exec_parsers(subparsers, common)
    return parser


__all__ = ["build_parser"]
