"""CLI handlers for the 16 Phase 1-5 run lifecycle commands."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from tco.cli.context import (
    CliDependencies,
    CliResult,
    format_run_summary,
    parse_csv,
    parse_json_object,
    parse_layer,
    parse_tri_bool,
    resolve_workspace,
)
from tco.core.constants import (
    LAYER_MATRIX_FILES,
    LAYERS,
    SINGLE_LAYER_LOOP_NA_TEXT,
    CaseStatus,
    ChangeType,
    ExitCode,
    Layer,
    LoopClosureStatus,
    OverallVerdict,
    RunPhase,
    ScenarioCategory,
    TeardownStatus,
)
from tco.core.errors import PathSecurityError, UnsafeCommandError, ValidationError
from tco.core.models import (
    ChangeItem,
    LayerDecision,
    LocalTestScope,
    LoopNode,
    TestCase,
    WaiverRecord,
)

_PHASE_BY_NUM: dict[str, RunPhase] = {"1": RunPhase.PHASE_1, "2": RunPhase.PHASE_2, "3": RunPhase.PHASE_3}
_ARTIFACT_FILENAMES: dict[str, str] = {
    "plan": "test-orchestration-plan.md",
    "cases": "test-case-spec.md",
    "loop": "business-loop-closure-matrix.md",
    "gate": "teardown-and-gate-checklist.md",
    "report": "closure-signoff-report.md",
}


def _parse_layer_spec(spec: str) -> LayerDecision:
    parts = spec.split(":", 2)
    if len(parts) != 3:
        raise ValidationError(f"Invalid --layer format '{spec}' (expected LAYER:yes|no:reason)")
    layer = parse_layer(parts[0])
    hit = parse_tri_bool(parts[1])
    if hit is None:
        raise ValidationError(f"Layer '{layer}' hit flag must be yes/no/true/false, got '{parts[1]}'")
    return LayerDecision(layer=layer, hit=hit, reason=parts[2].strip(), matrix_file=f"references/{LAYER_MATRIX_FILES[layer]}")


def _parse_scopes(args: argparse.Namespace) -> list[LocalTestScope]:
    scopes: list[LocalTestScope] = []
    for raw_json in args.scope_json:
        scopes.append(LocalTestScope.from_dict(parse_json_object(raw_json, "--scope-json")))
    has_single = any((args.loc_id, args.layer, args.selector, args.command))
    if has_single:
        if not all((args.loc_id, args.layer, args.selector, args.command)):
            raise ValidationError("Single scope flags require --loc-id, --layer, --selector, and --command together")
        scopes.append(LocalTestScope(args.loc_id, parse_layer(args.layer), args.selector, args.command, args.prereq))
    if not scopes:
        raise ValidationError("Provide either --scope-json or --loc-id/--layer/--selector/--command")
    return scopes


def handle_init(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    planner = deps.make_planner(args)
    workspace = resolve_workspace(getattr(args, "workspace", None))
    changed_files = parse_csv(args.files) if args.files is not None else None
    run = planner.init_run(
        run_id=args.run_id, task_name=args.task, owner=args.owner, workspace=workspace,
        acceptance_baseline=args.baseline, branch_or_scope=args.branch,
        detect_changes=not args.no_detect_changes, changed_files=changed_files,
        base_ref=args.base_ref, excluded_global_scope=args.excluded_scope,
        exclusion_reason=args.exclusion_reason, e2e_hit=parse_tri_bool(args.e2e_hit),
        auto_register_change=args.auto_register_change,
    )
    payload = run.to_dict()
    return int(ExitCode.OK), payload, format_run_summary(payload)


def handle_add_req(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    req = deps.make_planner(args).register_requirement(
        args.run_id, req_id=args.req_id, description=args.description,
        acceptance_criteria=args.acceptance, change_ids=parse_csv(args.change_ids), replace=args.replace,
    )
    payload = req.to_dict()
    return int(ExitCode.OK), payload, f"registered {req.req_id}: {req.description}"


def handle_add_chg(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    chg = deps.make_planner(args).register_change(
        args.run_id, chg_id=args.chg_id, files=parse_csv(args.files),
        change_type=ChangeType(args.type), summary=args.summary,
        boundary_note=args.boundary_note, req_ids=parse_csv(args.req_ids), replace=args.replace,
    )
    payload = chg.to_dict()
    return int(ExitCode.OK), payload, f"registered {chg.chg_id}: {len(chg.files)} file(s)"


def handle_set_layers(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    planner = deps.make_planner(args)
    if args.layer:
        decisions = planner.set_layer_decisions(args.run_id, [_parse_layer_spec(s) for s in args.layer], single_layer_only=args.single_layer_only)
    elif args.auto:
        decisions = planner.compute_layer_decisions(args.run_id, e2e_hit=parse_tri_bool(args.e2e_hit))
    else:
        raise ValidationError("Provide either --auto or five --layer LAYER:yes|no:reason options")
    payload = {"run_id": args.run_id, "layer_decisions": [d.to_dict() for d in decisions]}
    human = "\n".join(f"{d.layer.value}: {'是' if d.hit else '否'} ({d.reason})" for d in decisions)
    return int(ExitCode.OK), payload, human


def handle_set_scope(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    scopes = deps.make_planner(args).set_local_scopes(
        args.run_id, _parse_scopes(args),
        excluded_global_scope=args.excluded_scope, exclusion_reason=args.exclusion_reason,
    )
    payload = {"run_id": args.run_id, "local_scopes": [s.to_dict() for s in scopes]}
    return int(ExitCode.OK), payload, f"registered {len(scopes)} local scope(s) for {args.run_id}"


def handle_add_case(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    nodes = (SINGLE_LAYER_LOOP_NA_TEXT,) if args.single_layer else parse_csv(args.loop_nodes)
    tc = TestCase(
        case_id=args.case_id, req_ids=parse_csv(args.req_ids), chg_ids=parse_csv(args.chg_ids),
        sm_id=args.sm_id, loop_nodes=nodes, layer=parse_layer(args.layer),
        category=ScenarioCategory(args.category), preconditions=args.preconditions,
        steps=args.steps, expected_assertions=args.expected, cleanup_action=args.cleanup,
        local_scope_id=args.local_scope_id,
    )
    saved = deps.make_orchestrator(args).upsert_test_case(args.run_id, tc)
    return int(ExitCode.OK), saved.to_dict(), f"upserted {saved.case_id} ({saved.sm_id})"


def handle_add_loop(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    node = LoopNode(
        node_id=args.node_id, loop_id=args.loop_id, loop_name=args.loop_name,
        action_and_transition=args.action, case_ids=parse_csv(args.case_ids),
        breakpoints={"输入源": args.bp_input, "状态回写": args.bp_writeback, "下游感知": args.bp_downstream, "清理": args.bp_cleanup},
        closure_status=LoopClosureStatus(args.closure_status), is_exception=parse_tri_bool(args.is_exception),
    )
    saved = deps.make_orchestrator(args).upsert_loop_node(args.run_id, node)
    return int(ExitCode.OK), saved.to_dict(), f"upserted {saved.node_id} ({saved.loop_id})"


def handle_validate(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    workspace = resolve_workspace(getattr(args, "workspace", None))
    store = deps.make_store(workspace, getattr(args, "store_dir", None))
    run = store.load_run(args.run_id)
    phase_sel = args.phase if args.phase != "auto" else run.phase.value.split()[-1]

    if phase_sel == "1":
        issues = deps.make_planner(args).validate_phase1_ready(args.run_id, advance_to_phase2=args.advance)
        ok = not issues
        payload: dict[str, Any] = {"run_id": args.run_id, "phase": "Phase 1", "ok": ok, "issues": issues, "advanced": bool(args.advance and ok)}
        human = f"Phase 1 validate: {'PASS' if ok else 'FAIL'}" + (f" ({'; '.join(issues)})" if issues else "")
        return (int(ExitCode.OK) if ok else int(ExitCode.VALIDATION_ERROR)), payload, human

    orchestrator = deps.make_orchestrator(args)
    if phase_sel == "2":
        if args.advance:
            updated = orchestrator.advance_to_phase3(args.run_id)
            return int(ExitCode.OK), {"run_id": args.run_id, "phase": updated.phase.value, "ok": True, "advanced": True}, f"advanced to {updated.phase.value}"
        missing = [d.layer.value for d in run.layer_decisions if d.hit and d.layer != Layer.E2E and d.layer not in {tc.layer for tc in run.test_cases}]
        ok = bool(run.test_cases) and not missing
        issues = ([] if run.test_cases else ["Phase 2 至少需要一条 TC-*"]) + ([f"缺少命中分层用例：{missing}"] if missing else [])
        return (int(ExitCode.OK) if ok else int(ExitCode.VALIDATION_ERROR)), {"run_id": args.run_id, "phase": "Phase 2", "ok": ok, "issues": issues, "advanced": False}, f"Phase 2 validate: {'PASS' if ok else 'FAIL'}"

    report = orchestrator.check_traceability(args.run_id)
    if args.advance:
        updated = orchestrator.finalize_phase3(args.run_id)
        phase_after = updated.phase.value
    else:
        phase_after = run.phase.value
    payload = {
        "run_id": args.run_id, "phase": phase_after, "ok": report.is_clean, "advanced": bool(args.advance and report.is_clean),
        "orphan_req_ids": list(report.orphan_req_ids), "orphan_chg_ids": list(report.orphan_chg_ids),
        "unmapped_case_ids": list(report.unmapped_case_ids), "dangling_refs": list(report.dangling_refs),
        "missing_loop_nodes": list(report.missing_loop_nodes), "breakpoint_gaps": list(report.breakpoint_gaps),
        "single_layer_violations": list(report.single_layer_violations),
    }
    return (int(ExitCode.OK) if report.is_clean else int(ExitCode.VALIDATION_ERROR)), payload, f"Phase 3 traceability: {'PASS' if report.is_clean else 'FAIL'}"


def handle_run_case(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    argv = list(args.cmd or [])
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        raise ValidationError("run-case requires a command after `--`")
    runner = deps.make_runner(args)
    try:
        outcome = runner.execute_case(
            args.run_id, args.case_id, argv, timeout_seconds=args.timeout,
            expected_substrings=tuple(args.expect or ()), is_simulated=args.simulated,
        )
    except (UnsafeCommandError, PathSecurityError):
        runner.sync_loop_node_statuses(args.run_id)
        raise
    runner.sync_loop_node_statuses(args.run_id)
    payload = {
        "case_id": outcome.case_id, "status": outcome.status.value, "command": outcome.command,
        "exit_code": outcome.exit_code, "duration_ms": outcome.duration_ms,
        "output_sha256": outcome.output_sha256, "observed_output": outcome.observed_output,
        "assertion_conclusion": outcome.assertion_conclusion, "error_reason": outcome.error_reason,
    }
    exit_code = int(ExitCode.OK) if outcome.status == CaseStatus.PASS else int(ExitCode.GATE_BLOCKED)
    human = f"{outcome.case_id}: {outcome.status.value} (exit={outcome.exit_code}, ms={outcome.duration_ms}) {outcome.assertion_conclusion}"
    return exit_code, payload, human


def handle_mark_blocked(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    runner = deps.make_runner(args)
    outcome = runner.mark_case_blocked(args.run_id, args.case_id, reason=args.reason, command=args.command)
    runner.sync_loop_node_statuses(args.run_id)
    payload = {"case_id": outcome.case_id, "status": outcome.status.value, "command": outcome.command, "error_reason": outcome.error_reason}
    return int(ExitCode.OK), payload, f"{outcome.case_id}: BLOCKED ({outcome.error_reason})"


def handle_loopback(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    orchestrator = deps.make_orchestrator(args)
    if args.update_round is not None:
        if not args.rerun_result:
            raise ValidationError("--update-round requires --rerun-result")
        updated = orchestrator.update_loopback_result(args.run_id, args.update_round, args.rerun_result)
        return int(ExitCode.OK), updated.to_dict(), f"updated loopback round {updated.round_no}: {updated.rerun_result}"
    if not args.trigger_case_id or not args.description:
        raise ValidationError("loopback requires --trigger-case-id and --description (or --update-round)")
    added_changes = [ChangeItem.from_dict(parse_json_object(item, "--add-chg-json")) for item in args.add_chg_json]
    added_cases = [TestCase.from_dict(parse_json_object(item, "--add-case-json")) for item in args.add_case_json]
    layer_hits: dict[Layer, str] = {}
    for raw in args.add_layer_hit:
        if ":" not in raw:
            raise ValidationError(f"Invalid --add-layer-hit '{raw}' (expected LAYER:reason)")
        layer_str, reason = raw.split(":", 1)
        layer_hits[parse_layer(layer_str)] = reason.strip()
    event = orchestrator.record_loopback(
        args.run_id, trigger_case_id=args.trigger_case_id, expanded_change_description=args.description,
        added_changes=added_changes, added_layer_hits=layer_hits or None,
        recomputed_sm_ids=parse_csv(args.recomputed_sm_ids), added_cases=added_cases,
        target_phase=_PHASE_BY_NUM[args.target_phase],
    )
    return int(ExitCode.OK), event.to_dict(), f"recorded loopback round {event.round_no} (expanded={[x.value for x in event.expanded_layers]})"


def handle_teardown(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    status = TeardownStatus(args.status)
    waiver: WaiverRecord | None = None
    if status == TeardownStatus.WAIVED:
        waiver = WaiverRecord(
            target_id=args.td_id, reason=args.reason, impact_scope=args.impact_scope,
            approved_by=args.approved_by, source_instruction=args.source_instruction,
            residual_risk=args.residual_risk, recorded_at=deps.clock.now_iso(),
        )
    item = deps.make_gate_evaluator(args).record_teardown(
        args.run_id, args.td_id, status=status, action_description=args.action,
        verification_action=args.verify, na_reason=args.na_reason, waiver=waiver,
    )
    return int(ExitCode.OK), item.to_dict(), f"{item.td_id}: {item.status.value} (waiver_flag={item.waiver_flag.value})"


def handle_waive(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    waiver = deps.make_gate_evaluator(args).register_waiver(
        args.run_id, target_id=args.target_id, reason=args.reason, impact_scope=args.impact_scope,
        approved_by=args.approved_by, source_instruction=args.source_instruction, residual_risk=args.residual_risk,
    )
    return int(ExitCode.OK), waiver.to_dict(), f"waived {waiver.target_id} (cascaded={list(waiver.cascaded_gates)})"


def handle_gate(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    summary = deps.make_gate_evaluator(args).evaluate_gates(
        args.run_id, signed_off_by=args.signed_off_by, strict_raise=args.strict,
        advance_to_phase5=not args.no_advance,
    )
    payload: dict[str, Any] = {
        "run_id": args.run_id, "overall_verdict": summary.overall_verdict.value,
        "blocking_gate_ids": list(summary.blocking_gate_ids), "blocking_case_ids": list(summary.blocking_case_ids),
        "blocking_td_ids": list(summary.blocking_td_ids), "unblock_actions": list(summary.unblock_actions),
        "waiver_targets": list(summary.waiver_targets), "gate_results": [g.to_dict() for g in summary.gate_results],
    }
    exit_code = int(ExitCode.GATE_BLOCKED) if summary.overall_verdict == OverallVerdict.BLOCKED_REJECTED else int(ExitCode.OK)
    lines = [f"verdict: {summary.overall_verdict.value}"] + [f"  {g.gate_id}: {g.status.value} — {g.evidence_summary}" for g in summary.gate_results]
    return exit_code, payload, "\n".join(lines)


def handle_render(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    workspace = resolve_workspace(getattr(args, "workspace", None))
    store = deps.make_store(workspace, getattr(args, "store_dir", None))
    run = store.load_run(args.run_id)
    builders = {
        "plan": deps.renderer.render_plan, "cases": deps.renderer.render_test_cases,
        "loop": deps.renderer.render_loop_matrix, "gate": deps.renderer.render_gate_checklist,
        "report": deps.renderer.render_final_report,
    }
    kinds = list(builders.keys()) if args.kind == "all" else [args.kind]
    written: dict[str, str] = {}
    contents: dict[str, str] = {}
    for kind in kinds:
        text = builders[kind](run)
        contents[kind] = text
        if not args.stdout or args.output_dir:
            filename = _ARTIFACT_FILENAMES[kind]
            if args.output_dir:
                out_dir = Path(args.output_dir).expanduser().resolve()
                out_dir.mkdir(parents=True, exist_ok=True)
                target = out_dir / filename
                target.write_text(text, encoding="utf-8")
                written[kind] = str(target)
            else:
                written[kind] = str(store.write_text(f"runs/{args.run_id}/{filename}", text))
    payload: dict[str, Any] = {"run_id": args.run_id, "kind": args.kind, "written_files": written}
    if len(kinds) == 1:
        payload["content"] = contents[kinds[0]]
    human = contents[kinds[0]] if (args.stdout and len(kinds) == 1) else (
        "\n".join(contents[k] for k in kinds) if args.stdout else "\n".join(f"{k}: {path}" for k, path in written.items())
    )
    return int(ExitCode.OK), payload, human


def handle_status(args: argparse.Namespace, deps: CliDependencies) -> CliResult:
    workspace = resolve_workspace(getattr(args, "workspace", None))
    store = deps.make_store(workspace, getattr(args, "store_dir", None))
    if not args.run_id:
        runs = list(store.list_runs())
        return int(ExitCode.OK), {"runs": runs, "count": len(runs)}, ("\n".join(runs) if runs else "no runs found")
    run = store.load_run(args.run_id)
    counts = {
        "requirements": len(run.requirements), "changes": len(run.changes), "test_cases": len(run.test_cases),
        "pass": sum(1 for tc in run.test_cases if tc.status == CaseStatus.PASS),
        "fail": sum(1 for tc in run.test_cases if tc.status == CaseStatus.FAIL),
        "blocked": sum(1 for tc in run.test_cases if tc.status == CaseStatus.BLOCKED),
        "loop_nodes": len(run.loop_nodes), "loopbacks": len(run.loopback_events), "waivers": len(run.waivers),
    }
    payload = {
        "run_id": run.run_id, "task_name": run.task_name, "phase": run.phase.value,
        "overall_verdict": run.overall_verdict.value, "workspace": run.workspace,
        "isolation_prefix": run.isolation_prefix, "e2e_hit": run.is_e2e_hit,
        "counts": counts, "updated_at": run.updated_at,
    }
    return int(ExitCode.OK), payload, format_run_summary(payload)
