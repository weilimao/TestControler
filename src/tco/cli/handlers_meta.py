"""CLI handlers for metadata, auditing, matrix checks, diff inspection, and demo."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from tco.cli.context import (
    CliDependencies,
    CliResult,
    default_repo_root,
    parse_csv,
    resolve_skill_dir,
    resolve_workspace,
)
from tco.cli.demo_runner import run_demo
from tco.core.constants import AuditVerdict, ExitCode
from tco.core.errors import PathSecurityError
from tco.infra.git_inspector import classify_layers, detect_scope_drift


def handle_audit_skill(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    """Run independent objective rubric auditing (`RUB-01`..`RUB-30`)."""
    target = Path(args.target).expanduser().resolve() if args.target else default_repo_root()
    report = deps.auditor.audit(target)
    markdown = deps.renderer.render_audit_report(report)
    if args.write_report:
        out_path = Path(args.write_report).expanduser().resolve()
        if ".." in Path(args.write_report).parts:
            raise PathSecurityError(f"Audit report path rejects '..': {args.write_report}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(markdown, encoding="utf-8")

    payload = report.to_dict()
    payload["report_written_to"] = str(Path(args.write_report).expanduser().resolve()) if args.write_report else None
    exit_code = int(ExitCode.OK) if report.verdict == AuditVerdict.ACCEPT else int(ExitCode.GATE_BLOCKED)
    return exit_code, payload, markdown


def handle_install(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    """Plan or atomically install the self-contained Skill directory."""
    source_dir = resolve_skill_dir(args.source or getattr(args, "skill_root", None))
    destination = Path(args.dest).expanduser() if args.dest else None
    project_root = (
        Path(args.project_root).expanduser().resolve()
        if args.project_root
        else resolve_workspace(getattr(args, "workspace", None))
    )
    if args.dry_run:
        plan = deps.installer.plan_install(
            source_dir,
            scope=args.scope,
            destination=destination,
            project_root=project_root,
            dry_run=True,
        )
        manifest: dict[str, str] = {}
        action = "dry-run"
    else:
        plan = deps.installer.execute_install(
            source_dir,
            scope=args.scope,
            destination=destination,
            project_root=project_root,
            force=args.force,
            dry_run=False,
        )
        manifest = deps.installer.verify_manifest(Path(plan.source_dir), Path(plan.target_dir), plan.files_to_copy)
        action = "installed"

    payload: dict[str, Any] = plan.to_dict()
    payload["action"] = action
    payload["verified_file_count"] = len(manifest)
    payload["sha256_manifest"] = manifest
    human = (
        f"install ({action}): {plan.file_count} files -> {plan.target_dir} "
        f"[scope={plan.scope.value}, overwrite={plan.will_overwrite}]"
    )
    if manifest:
        human += f"\nverified_sha256: {len(manifest)}/{plan.file_count} files identical"
    return int(ExitCode.OK), payload, human


def handle_check_matrices(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    """Validate §2.1 parsing across all five scenario matrices (48 SM-* total)."""
    repo = deps.make_matrix_repo(getattr(args, "skill_root", None))
    if args.layer:
        dims = repo.load_layer(args.layer)
        per_layer = {args.layer: len(dims)}
        total = len(dims)
        ids = {args.layer: [dim.sm_id for dim in dims]}
    else:
        loaded = repo.load_all()
        per_layer = {layer: len(dims) for layer, dims in loaded.items()}
        total = sum(per_layer.values())
        ids = {layer: [dim.sm_id for dim in dims] for layer, dims in loaded.items()}

    payload = {
        "total_dimensions": total,
        "per_layer_counts": per_layer,
        "sm_ids": ids,
    }
    details = ", ".join(f"{layer}={count}" for layer, count in per_layer.items())
    human = f"matrices OK: total={total} ({details})"
    return int(ExitCode.OK), payload, human


def handle_inspect_diff(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    """Detect Git changed files, classify impacted layers, and check optional drift."""
    workspace = resolve_workspace(getattr(args, "workspace", None))
    inspector = deps.change_inspector
    is_repo = inspector.is_repository(workspace)
    branch = inspector.current_branch(workspace) if is_repo else None
    changed_files = inspector.detect_changed_files(workspace, base_ref=args.base_ref) if is_repo else ()
    layer_hits = classify_layers(changed_files)
    hit_map = {layer.value: list(paths) for layer, paths in layer_hits.items() if paths}

    drift_payload: dict[str, Any] | None = None
    if args.baseline is not None:
        baseline_files = parse_csv(args.baseline)
        drift = detect_scope_drift(baseline_files, changed_files)
        drift_payload = {
            "has_drift": drift.has_drift,
            "added_files": list(drift.added_files),
            "removed_files": list(drift.removed_files),
            "baseline_layers": [layer.value for layer in drift.baseline_layers],
            "current_layers": [layer.value for layer in drift.current_layers],
            "expanded_layers": [layer.value for layer in drift.expanded_layers],
        }

    payload: dict[str, Any] = {
        "workspace": str(workspace),
        "is_repository": is_repo,
        "branch": branch,
        "changed_files": list(changed_files),
        "layer_hits": hit_map,
        "drift": drift_payload,
    }
    lines = [
        f"workspace: {workspace}",
        f"is_repository: {is_repo}",
        f"branch: {branch or 'N/A'}",
        f"changed_files: {len(changed_files)}",
        f"layer_hits: {', '.join(hit_map.keys()) if hit_map else 'none'}",
    ]
    if drift_payload is not None:
        lines.append(
            f"drift: {drift_payload['has_drift']} "
            f"(added={drift_payload['added_files']}, expanded={drift_payload['expanded_layers']})"
        )
    return int(ExitCode.OK), payload, "\n".join(lines)


def handle_demo(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    """Execute the self-contained live 5-phase demo."""
    result = run_demo(
        deps,
        keep_dir=args.keep_dir,
        skill_root_arg=getattr(args, "skill_root", None),
    )
    lines = [
        f"demo run_id: {result['run_id']}",
        f"verdict: {result['verdict']}",
        f"cases: {result['cases']}",
        f"gates_passed: {result['gates_passed']}",
        f"temp_artifact_removed: {result['temp_artifact_removed']}",
        f"artifacts_rendered: {len(result['artifacts_rendered'])}",
        f"cleaned_up: {result['cleaned_up']}",
    ]
    if result["kept_dir"]:
        lines.append(f"kept_dir: {result['kept_dir']}")
    return int(result["exit_code"]), result, "\n".join(lines)


__all__ = [
    "handle_audit_skill",
    "handle_check_matrices",
    "handle_demo",
    "handle_inspect_diff",
    "handle_install",
]
