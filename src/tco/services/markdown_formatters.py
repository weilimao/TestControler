"""Pure Markdown formatting and row-builder helpers for `MarkdownReportRenderer`."""

from __future__ import annotations

from collections.abc import Sequence

from tco.core.constants import (
    BREAKPOINT_DIMENSIONS,
    DEMO_OUTPUT_PREFIX,
    GATE_SPECS,
    LAYER_DISPLAY_NAMES,
    LAYER_MATRIX_FILES,
    LAYERS,
    NO_WAIVER_TEXT,
    SINGLE_LAYER_TABLE2_NA_STATUS,
    TD_NA_PREFIX,
    TD_NA_SUFFIX,
    TD_SPECS,
    CaseStatus,
    CoverageStatus,
    GateStatus,
    Layer,
    LoopClosureStatus,
    OverallVerdict,
    TeardownStatus,
    WaiverFlag,
)
from tco.core.models import (
    ChangeItem,
    ClosureRun,
    GateResult,
    LayerDecision,
    LoopNode,
    TeardownItem,
    TestCase,
    WaiverRecord,
)


def cell(value: object) -> str:
    """Escape pipes and collapse newlines for safe Markdown table rendering."""
    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    return text.replace("\n", "<br>").replace("|", r"\|").strip()


def code_list(items: Sequence[str], empty: str = "无") -> str:
    """Format a sequence of identifiers as comma-separated inline code."""
    return ", ".join(f"`{cell(item)}`" for item in items) if items else cell(empty)


def md_table(headers: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    """Render a GFM Markdown table with left-aligned separator row."""
    head = "| " + " | ".join(cell(h) for h in headers) + " |"
    sep = "| " + " | ".join(":---" for _ in headers) + " |"
    body = ["| " + " | ".join(cell(c) for c in row) + " |" for row in rows]
    return "\n".join([head, sep, *body])


def aggregate_status(statuses: Sequence[CaseStatus]) -> CaseStatus:
    """Aggregate case statuses strictly: FAIL > BLOCKED > PASS."""
    if not statuses:
        return CaseStatus.BLOCKED
    if CaseStatus.FAIL in statuses:
        return CaseStatus.FAIL
    if CaseStatus.BLOCKED in statuses:
        return CaseStatus.BLOCKED
    return CaseStatus.PASS


def coverage_status(status: CaseStatus, has_cases: bool) -> CoverageStatus:
    """Map aggregated execution status to Table 1 coverage enum."""
    if not has_cases or status == CaseStatus.FAIL:
        return CoverageStatus.OPEN
    if status == CaseStatus.BLOCKED:
        return CoverageStatus.BLOCKED
    return CoverageStatus.CLOSED


def format_evidence(tc: TestCase) -> str:
    """Format execution evidence cleanly without placeholders."""
    ev = tc.evidence
    waiver_note = "；已用户豁免" if tc.waived else ""
    if ev is None:
        return f"未执行（尚无执行证据记录）{waiver_note}"
    prefix = f"{DEMO_OUTPUT_PREFIX} " if ev.is_simulated else ""
    return (
        f"{prefix}命令: {ev.command}；exit={ev.exit_code}；耗时={ev.duration_ms}ms；"
        f"观测: {ev.observed_output}；结论: {ev.assertion_conclusion}；"
        f"时间: {ev.executed_at}{waiver_note}"
    )


def format_td_action(item: TeardownItem) -> str:
    """Format TD action ensuring N/A reasons carry the canonical prefix."""
    if item.status == TeardownStatus.NA and not item.action_description.startswith(TD_NA_PREFIX):
        reason = item.na_reason.strip() or item.action_description.strip()
        return f"{TD_NA_PREFIX}{reason}{TD_NA_SUFFIX}"
    return item.action_description


def resolved_teardowns(run: ClosureRun) -> list[TeardownItem]:
    """Return TD-01..TD-08 in canonical order, filling unrecorded rows explicitly."""
    by_id = {item.td_id: item for item in run.teardown_items}
    return [
        by_id.get(spec.td_id) or TeardownItem(
            td_id=spec.td_id, category=spec.category,
            action_description=f"尚未执行清理（基线要求：{spec.default_action}）",
            verification_action=f"尚未核验（基线要求：{spec.default_verification}）",
            status=TeardownStatus.BLOCKED, waiver_flag=WaiverFlag.NONE,
        )
        for spec in TD_SPECS
    ]


def resolved_gates(run: ClosureRun) -> list[GateResult]:
    """Return GATE-01..GATE-10 in canonical order, filling unrecorded rows."""
    by_id = {item.gate_id: item for item in run.gate_results}
    return [
        by_id.get(spec.gate_id) or GateResult(
            gate_id=spec.gate_id, dimension=spec.dimension, criteria=spec.criteria,
            status=GateStatus.BLOCKED, evidence_summary="尚未完成该项门禁核验",
            blocking_ids=(spec.gate_id,), remediation="执行 Phase 5 门禁评估并补齐核验证据",
        )
        for spec in GATE_SPECS
    ]


def format_breakpoints(node: LoopNode) -> str:
    """Format the four mandatory breakpoint dimensions in canonical order."""
    return " / ".join(f"{dim}: {node.breakpoints.get(dim, '未核验')}" for dim in BREAKPOINT_DIMENSIONS)


def build_layer_rows(run: ClosureRun) -> list[tuple[str, ...]]:
    """Build all 5 layer-decision rows in canonical order."""
    dec_map = {dec.layer: dec for dec in run.layer_decisions}
    rows: list[tuple[str, ...]] = []
    for layer in LAYERS:
        dec = dec_map.get(layer) or LayerDecision(
            layer=layer, hit=False, reason="未登记分层判定（默认未命中）",
            matrix_file=f"references/{LAYER_MATRIX_FILES[layer]}",
        )
        rows.append((f"**{LAYER_DISPLAY_NAMES[layer]}**", f"`{layer.value}`", "是" if dec.hit else "否", dec.reason, f"`{dec.matrix_file}`"))
    return rows


def build_req_chg_rows(run: ClosureRun) -> list[tuple[str, ...]]:
    """Build REQ/CHG mapping rows including any orphan requirements or changes."""
    chg_by_id = {c.chg_id: c for c in run.changes}
    linked: set[str] = set()
    rows: list[tuple[str, ...]] = []
    for req in run.requirements:
        matched: list[ChangeItem] = []
        seen: set[str] = set()
        for cid in req.change_ids:
            if cid in chg_by_id and cid not in seen:
                matched.append(chg_by_id[cid])
                seen.add(cid)
        for chg in run.changes:
            if req.req_id in chg.req_ids and chg.chg_id not in seen:
                matched.append(chg)
                seen.add(chg.chg_id)
        linked.update(seen)
        desc = f"{req.description}（验收：{req.acceptance_criteria}）" if req.acceptance_criteria else req.description
        if matched:
            files = "、".join(dict.fromkeys(f for c in matched for f in c.files))
            ctypes = " / ".join(dict.fromkeys(c.change_type.value for c in matched))
            notes = "；".join(dict.fromkeys(c.boundary_note for c in matched if c.boundary_note)) or "无额外跨层边界说明"
            rows.append((f"`{req.req_id}`", desc, code_list([c.chg_id for c in matched]), files, ctypes, notes))
        else:
            rows.append((f"`{req.req_id}`", desc, "无", "无关联变更文件", "无", "孤立需求，待关联 `CHG-*`"))
    for chg in run.changes:
        if chg.chg_id not in linked:
            rows.append(("无", f"{chg.summary}（孤立变更，待关联 `REQ-*`）", f"`{chg.chg_id}`", "、".join(chg.files), chg.change_type.value, chg.boundary_note or "无额外跨层边界说明"))
    return rows or [("无", "尚未登记需求或变更项", "无", "无", "无", "无")]


def build_table1_rows(run: ClosureRun) -> list[tuple[str, ...]]:
    """Build Table 1 REQ/CHG traceability rows."""
    linked_chgs: set[str] = set()
    rows: list[tuple[str, ...]] = []
    for req in run.requirements:
        chg_ids = list(dict.fromkeys([*req.change_ids, *(c.chg_id for c in run.changes if req.req_id in c.req_ids)]))
        linked_chgs.update(chg_ids)
        tcs = [tc for tc in run.test_cases if req.req_id in tc.req_ids or any(cid in tc.chg_ids for cid in chg_ids)]
        sms = list(dict.fromkeys(tc.sm_id for tc in tcs))
        agg = aggregate_status([tc.status for tc in tcs])
        rows.append((f"`{req.req_id}` / {code_list(chg_ids)}", req.description, code_list(sms), code_list([tc.case_id for tc in tcs]), agg.value, coverage_status(agg, bool(tcs)).value))
    for chg in run.changes:
        if chg.chg_id not in linked_chgs:
            tcs = [tc for tc in run.test_cases if chg.chg_id in tc.chg_ids]
            sms = list(dict.fromkeys(tc.sm_id for tc in tcs))
            agg = aggregate_status([tc.status for tc in tcs])
            rows.append((f"无 / `{chg.chg_id}`", chg.summary, code_list(sms), code_list([tc.case_id for tc in tcs]), agg.value, coverage_status(agg, bool(tcs)).value))
    return rows or [("无", "尚未登记需求或变更项", "无", "无", CaseStatus.BLOCKED.value, CoverageStatus.OPEN.value)]


def build_table2_rows(run: ClosureRun) -> list[tuple[str, ...]]:
    """Build Table 2 LOOP-* closure rows with explicit single-layer N/A handling."""
    if not run.loop_nodes:
        if not run.is_e2e_hit:
            return [("N/A", "纯单层变更，无跨层业务链路", "N/A", "仅执行单层细节验证，详见表 1", "N/A", "不涉及跨层链路断点", SINGLE_LAYER_TABLE2_NA_STATUS)]
        return [("缺失", "已命中 E2E 但尚未编排 LOOP 链路", "N/A", "待 Phase 3 补充 S1..Sn / E1..En 节点", "无", "未核验", LoopClosureStatus.BREAKPOINT.value)]
    return [(f"`{n.loop_id}`", n.loop_name, f"`{n.node_id}`", n.action_and_transition, code_list(n.case_ids), format_breakpoints(n), n.closure_status.value) for n in run.loop_nodes]


def format_loopback_actions(chgs: Sequence[str], sms: Sequence[str], tcs: Sequence[str], layers: Sequence[Layer]) -> str:
    """Summarize Phase 4 loopback re-orchestration delta identifiers."""
    parts = [
        lbl for lbl in (
            f"补充 {', '.join(chgs)}" if chgs else "",
            f"重算 {', '.join(sms)}" if sms else "",
            f"新增 {', '.join(tcs)}" if tcs else "",
            f"扩展分层 {', '.join(x.value for x in layers)}" if layers else "",
        ) if lbl
    ]
    return "；".join(parts) or "已登记回退待补充编号"


def case_counts(run: ClosureRun) -> dict[str, int]:
    """Compute tri-state and waived counts for `run.test_cases`."""
    return {
        "total": len(run.test_cases),
        "PASS": sum(1 for tc in run.test_cases if tc.status == CaseStatus.PASS),
        "FAIL": sum(1 for tc in run.test_cases if tc.status == CaseStatus.FAIL),
        "BLOCKED": sum(1 for tc in run.test_cases if tc.status == CaseStatus.BLOCKED),
        "WAIVED": sum(1 for tc in run.test_cases if tc.waived),
    }


def loop_summary(run: ClosureRun) -> str:
    """Return a concise closure summary string for Section 3 of the final report."""
    if not run.loop_nodes:
        return SINGLE_LAYER_TABLE2_NA_STATUS if not run.is_e2e_hit else "已命中 E2E 但未编排 `LOOP-*` 节点（存在断点）"
    closed = sum(1 for n in run.loop_nodes if n.closure_status == LoopClosureStatus.CLOSED)
    broken = sum(1 for n in run.loop_nodes if n.closure_status in (LoopClosureStatus.BREAKPOINT, LoopClosureStatus.BLOCKED))
    return f"共 `{len(run.loop_nodes)}` 个节点，已闭环 `{closed}`，断点/阻塞 `{broken}`"


def build_waiver_rows(waivers: Sequence[WaiverRecord]) -> list[tuple[str, ...]]:
    """Build five-element waiver registration table rows."""
    if not waivers:
        return [(NO_WAIVER_TEXT, "无", "无", "无", "无")]
    return [
        (
            f"`{w.target_id}`" + (f"（级联: {', '.join(w.cascaded_gates)}）" if w.cascaded_gates else ""),
            w.reason, w.impact_scope, f"{w.approved_by} / {w.source_instruction} ({w.recorded_at})", w.residual_risk,
        )
        for w in waivers
    ]


def build_blocking_rows(run: ClosureRun, tds: Sequence[TeardownItem], gates: Sequence[GateResult]) -> list[tuple[str, ...]]:
    """Collect blocking GATE/TC/TD IDs, root causes, and unblock actions."""
    rows: list[tuple[str, ...]] = []
    for g in gates:
        if g.status in (GateStatus.FAIL, GateStatus.BLOCKED):
            ids = ", ".join(g.blocking_ids) if g.blocking_ids else g.gate_id
            rows.append((f"`{ids}`", f"门禁 `{g.gate_id}`", g.status.value, g.evidence_summary, g.remediation or "补齐核验并重新评估门禁"))
    for tc in run.test_cases:
        if tc.status in (CaseStatus.FAIL, CaseStatus.BLOCKED) and not tc.waived:
            root = tc.evidence.observed_output if tc.evidence else "尚未执行或前置环境阻断"
            rows.append((f"`{tc.case_id}`", "测试用例", tc.status.value, root, "修复或解除阻塞后局部重跑该用例"))
    for td in tds:
        if td.status in (TeardownStatus.FAIL, TeardownStatus.BLOCKED):
            rows.append((f"`{td.td_id}`", "清理项", td.status.value, td.verification_action, f"完成清理并二次核验 {td.td_id}"))
    if rows:
        return rows
    note = "无阻断项（存在合法用户豁免项，详见下方豁免登记）" if run.overall_verdict == OverallVerdict.APPROVED_WITH_WAIVER else "无阻断项"
    return [("无", "N/A", "无", note, "无需解除动作")]


def residual_notes(run: ClosureRun, tds: Sequence[TeardownItem], gates: Sequence[GateResult]) -> str:
    """Compute sign-off residual notes when not explicitly overridden on `run`."""
    if run.residual_notes:
        return run.residual_notes
    blocking = [g.gate_id for g in gates if g.status in (GateStatus.FAIL, GateStatus.BLOCKED)]
    blocking.extend(t.td_id for t in tds if t.status in (TeardownStatus.FAIL, TeardownStatus.BLOCKED))
    blocking.extend(tc.case_id for tc in run.test_cases if tc.status in (CaseStatus.FAIL, CaseStatus.BLOCKED) and not tc.waived)
    if blocking:
        return "阻断项：" + ", ".join(dict.fromkeys(blocking))
    if run.overall_verdict == OverallVerdict.APPROVED_WITH_WAIVER:
        return "已按用户显式豁免条件放行，详见第三部分豁免记录"
    return "无遗留阻塞项"
