"""Standardized Markdown renderer implementing the `ReportRenderer` protocol.

Renders the four template artifacts, the mandatory 5-section Phase 5 closure
sign-off report (for APPROVED, APPROVED WITH WAIVER, and BLOCKED / REJECTED),
and the independent rubric audit report (`evals/review-rubric.md` §4).
"""

from __future__ import annotations

import logging

from tco.core.constants import (
    LAYERS,
    NO_LOOPBACK_TEXT,
    REPORT_SECTIONS,
    SINGLE_LAYER_LOOP_NA_TEXT,
    AuditVerdict,
    CaseStatus,
    TeardownStatus,
)
from tco.core.models import AuditReport, ClosureRun
from tco.core.protocols import Clock
from tco.services.markdown_formatters import (
    build_blocking_rows,
    build_layer_rows,
    build_req_chg_rows,
    build_table1_rows,
    build_table2_rows,
    build_waiver_rows,
    case_counts,
    cell,
    code_list,
    format_evidence,
    format_loopback_actions,
    format_td_action,
    loop_summary,
    md_table,
    residual_notes,
    resolved_gates,
    resolved_teardowns,
)

logger = logging.getLogger(__name__)


class MarkdownReportRenderer:
    """Pure stdlib renderer implementing `tco.core.protocols.ReportRenderer`."""

    def __init__(self, *, clock: Clock | None = None) -> None:
        self._clock = clock

    def _signoff_timestamp(self, run: ClosureRun) -> str:
        if run.signed_off_at:
            return run.signed_off_at
        return self._clock.timestamp_label() if self._clock is not None else run.updated_at

    def render_plan(self, run: ClosureRun) -> str:
        """Render Phase 1 `test-orchestration-plan.md`."""
        logger.debug("Rendering plan for run_id=%s", run.run_id)
        phase_status = run.phase.value + (f"（已触发回退重编排 {len(run.loopback_events)} 轮）" if run.loopback_events else "")
        meta_rows = [
            ("**任务名称**", run.task_name), ("**Run ID**", f"`{run.run_id}`"), ("**编排日期**", run.created_at[:10]),
            ("**执行人 / Agent**", run.owner), ("**关联分支 / 变更范围**", run.branch_or_scope),
            ("**需求与验收基线**", run.acceptance_baseline), ("**当前阶段状态**", phase_status),
        ]
        scope_rows = [
            (f"`{sc.loc_id}`", f"`{sc.layer.value}`", sc.target_selector, f"`{sc.command}`", sc.prerequisites or "无特殊前提")
            for sc in run.local_scopes
        ] or [("无", "N/A", "尚未登记局部执行单元", "无", "待 Phase 1 补齐")]
        env_rows = [
            ("**运行时与依赖状态**", "按局部执行单元隔离运行，禁止影响存量业务进程", "`TD-05`, `TD-06`, `TD-08`"),
            ("**测试数据隔离标识**", run.isolation_prefix or "未指定隔离前缀（建议按运行 ID 隔离）", "`TD-01`, `TD-07`"),
            ("**持久化与缓存预期影响**", "仅允许操作带隔离前缀的测试记录与缓存键，结束前物理清除", "`TD-01`, `TD-02`"),
            ("**文件与异步消息预期影响**", "临时导出文件与队列消息须使用独立沙箱目录/主题并在收尾归零", "`TD-03`, `TD-04`"),
            ("**清理与恢复负责人**", run.owner, "`TD-01` 至 `TD-08`"),
        ]
        dec_count = len({d.layer for d in run.layer_decisions})
        ck_req = "x" if (run.requirements and run.changes) else " "
        ck_layer = "x" if dec_count == len(LAYERS) else " "
        ck_local = "x" if (run.local_scopes and run.excluded_global_scope and run.exclusion_reason) else " "
        ck_td = "x" if run.isolation_prefix else " "
        return "\n".join([
            "# 测试编排总方案 (Test Orchestration Plan)", "",
            "## 0. 任务元信息", "", md_table(("字段", "填写内容"), meta_rows), "",
            "## 1. 需求与变更点清单 (`REQ-*` / `CHG-*` 映射)", "",
            md_table(("需求 ID", "需求描述与核心验收目标", "关联变更 ID", "变更文件 / 组件范围", "变更类型（新增/修改/重构/修复/删除）", "跨层影响边界说明"), build_req_chg_rows(run)), "",
            "## 2. 受影响分层判定表", "",
            md_table(("测试分层", "分层编码", "是否命中（是/否）", "判定依据（基于 `CHG-*` 影响面）", "必读参考矩阵"), build_layer_rows(run)), "",
            "## 3. 局部测试执行策略与边界声明", "", "### 3.1 拟执行局部测试集范围", "",
            md_table(("局部执行单元", "对应分层", "目标模块 / 文件 / 用例筛选条件", "精确执行命令或操作入口", "预期执行耗时/前提"), scope_rows), "",
            "### 3.2 不执行全量测试的边界声明", "",
            f"- **明确排除范围**：{cell(run.excluded_global_scope or '未显式登记排除范围')}",
            f"- **排除依据**：{cell(run.exclusion_reason or '未显式登记排除依据')}",
            "- **边界失守升级机制**：若后续修复或验证过程中出现跨模块联动异常，立即触发 Phase 4 -> Phase 1/2/3 回退重编排。", "",
            "## 4. 环境前置条件与数据隔离/清理计划", "",
            md_table(("检查维度", "策略与具体约定", "关联清理项"), env_rows), "",
            "## 5. Phase 1 准出核查", "",
            f"- [{ck_req}] 全部开发变更文件已拆解为 `CHG-*`，并与 `REQ-*` 建立完整映射。",
            f"- [{ck_layer}] 五大分层（`BE` / `FE` / `API` / `DATA` / `E2E`）均已完成命中判定与依据说明。",
            f"- [{ck_local}] 已明确局部测试范围与命令，且已书面声明不执行全量测试的边界依据。",
            f"- [{ck_td}] 已制定测试数据隔离标识与对应 `TD-*` 清理预案。",
        ]) + "\n"

    def render_test_cases(self, run: ClosureRun) -> str:
        """Render Phase 2-4 `test-case-spec.md`."""
        logger.debug("Rendering test cases for run_id=%s count=%d", run.run_id, len(run.test_cases))
        counts = case_counts(run)
        rows = [
            (
                f"`{tc.case_id}`", f"{code_list(tc.req_ids)} / {code_list(tc.chg_ids)}", f"`{tc.sm_id}`",
                SINGLE_LAYER_LOOP_NA_TEXT if tc.is_single_layer else code_list(tc.loop_nodes),
                f"`{tc.layer.value}`", tc.category.value, tc.preconditions, tc.steps,
                tc.expected_assertions, tc.cleanup_action, tc.status.value, format_evidence(tc),
            )
            for tc in run.test_cases
        ] or [("无", "无", "无", "无", "无", "无", "无", "无", "无", "无", CaseStatus.BLOCKED.value, "尚未编排测试用例")]
        headers = (
            "Case ID", "关联 REQ/CHG", "关联场景维度 (SM-*)", "关联 LOOP 节点", "测试分层",
            "场景类别（正向/边界/异常/并发/安全）", "前置条件", "测试输入与操作步骤",
            "精确预期结果与断言点", "数据隔离与清理动作", "执行状态（PASS / FAIL / BLOCKED）", "实际执行命令/证据与结论",
        )
        return "\n".join([
            "# 可执行测试用例规格 (Test Case Spec)", "",
            f"> Run ID: `{run.run_id}` | 总用例: `{counts['total']}` | PASS: `{counts['PASS']}` | FAIL: `{counts['FAIL']}` | BLOCKED: `{counts['BLOCKED']}` | 已豁免: `{counts['WAIVED']}`", "",
            "## 1. 汇总统计", "",
            f"- 执行状态分布：`{counts['PASS']} PASS / {counts['FAIL']} FAIL / {counts['BLOCKED']} BLOCKED`（其中已用户豁免 `{counts['WAIVED']}` 条）。", "",
            "## 2. 标准化测试用例汇总表", "", md_table(headers, rows),
        ]) + "\n"

    def render_loop_matrix(self, run: ClosureRun) -> str:
        """Render Phase 3-4 `business-loop-closure-matrix.md`."""
        logger.debug("Rendering loop matrix for run_id=%s", run.run_id)
        lb_rows = [
            (
                f"第 {ev.round_no} 轮", f"`{ev.trigger_case_id}`", ev.expanded_change_description,
                format_loopback_actions(ev.added_chg_ids, ev.recomputed_sm_ids, ev.added_case_ids, ev.expanded_layers),
                ev.rerun_result,
            )
            for ev in run.loopback_events
        ] or [(NO_LOOPBACK_TEXT, "N/A", "无范围外修复变更", "N/A", "无需回退重跑")]
        return "\n".join([
            "# 业务闭环追溯矩阵 (Business Loop Closure Matrix)", "",
            f"> Run ID: `{run.run_id}` | `E2E` 命中: `{'是' if run.is_e2e_hit else '否'}`", "",
            "## 表 1：需求与变更点覆盖表 (`REQ/CHG` 双向追溯)", "",
            md_table(("REQ / CHG ID", "变更与需求核心摘要", "命中场景维度 (`SM-*`)", "映射 Case IDs (`TC-*`)", "执行状态 (`PASS` / `FAIL` / `BLOCKED`)", "覆盖状态（已闭环 / 未闭环 / 阻塞）"), build_table1_rows(run)), "",
            "## 表 2：业务链路闭环矩阵 (`LOOP-*` 全链路核验)", "",
            md_table(("LOOP ID", "业务链路名称与参与角色", "链路节点 ID", "节点动作与预期状态跃迁", "对应 Case IDs (`TC-*`)", "断点检查结果（输入源 / 状态回写 / 下游感知 / 清理）", "闭环状态（已闭环 / 断点 / 阻塞）"), build_table2_rows(run)), "",
            "## 4. Phase 4 -> Phase 1/2/3 回退重编排记录表", "",
            md_table(("触发轮次", "原失败 Case ID", "扩大范围的修复变更描述", "回退动作（补充 `CHG-*` / 重算 `SM-*` / 新增 `TC-*`）", "重跑局部用例集结果"), lb_rows),
        ]) + "\n"

    def render_gate_checklist(self, run: ClosureRun) -> str:
        """Render Phase 5 `teardown-and-gate-checklist.md`."""
        logger.debug("Rendering gate checklist for run_id=%s verdict=%s", run.run_id, run.overall_verdict)
        tds = resolved_teardowns(run)
        gates = resolved_gates(run)
        td_rows = [(f"`{t.td_id}`", f"**{t.category}**", format_td_action(t), t.verification_action, t.status.value, t.waiver_flag.value) for t in tds]
        gate_rows = [(f"`{g.gate_id}`", f"**{g.dimension}**", g.criteria, g.status.value, g.evidence_summary) for g in gates]
        verdict_rows = [
            ("**综合门禁判定**", run.overall_verdict.value),
            ("**签收人 / Agent**", run.signed_off_by or run.owner),
            ("**签收时间戳**", self._signoff_timestamp(run)),
            ("**遗留阻塞或跟踪说明**", residual_notes(run, tds, gates)),
        ]
        return "\n".join([
            "# 环境清理与闭环签收门禁清单 (Teardown & Gate Checklist)", "",
            "## 第一部分：Teardown 数据与环境清理核验清单 (`TD-01` 至 `TD-08`)", "",
            md_table(("清理 ID", "资源类别", "适用性判定与清理动作说明", "清理后二次核验动作（必填真实验证方式）", "清理状态 (`PASS` / `FAIL` / `BLOCKED` / `WAIVED` / `N/A`)", "豁免标记（无 / 已用户豁免）"), td_rows), "",
            "## 第二部分：闭环签收门禁清单 (`GATE-01` 至 `GATE-10`)", "",
            md_table(("门禁 ID", "门禁检查维度", "客观判定标准", "核验状态 (`PASS` / `FAIL` / `BLOCKED` / `WAIVED`)", "核验证据摘要"), gate_rows), "",
            "## 第三部分：用户豁免签收记录（仅存在显式豁免时填写）", "",
            md_table(("豁免项 ID (`TD-*` / `GATE-*`)", "豁免原因与保留数据明细", "影响范围评估", "批准方与用户指令来源（原文摘要/时间戳）", "遗留风险与后续处置期限"), build_waiver_rows(run.waivers)), "",
            "## 第四部分：最终签收结论", "",
            md_table(("签收项", "结论内容"), verdict_rows),
        ]) + "\n"

    def render_final_report(self, run: ClosureRun) -> str:
        """Render the mandatory 5-section Phase 5 closure sign-off report."""
        logger.debug("Rendering final report for run_id=%s verdict=%s", run.run_id, run.overall_verdict)
        tds = resolved_teardowns(run)
        gates = resolved_gates(run)
        counts = case_counts(run)
        hit = [d.layer.value for d in run.layer_decisions if d.hit]
        miss = [d.layer.value for d in run.layer_decisions if not d.hit]
        td_cnt = {s.value: sum(1 for t in tds if t.status == s) for s in TeardownStatus}
        lb_text = NO_LOOPBACK_TEXT if not run.loopback_events else f"已触发 {len(run.loopback_events)} 轮回退重编排"
        scope_rows = [(f"`{s.loc_id}`", f"`{s.layer.value}`", s.target_selector, f"`{s.command}`") for s in run.local_scopes] or [("无", "N/A", "未登记局部测试单元", "无")]
        return "\n".join([
            "# 测试编排与闭环签收报告", "",
            f"> Run ID: `{run.run_id}` | 任务名称: {cell(run.task_name)} | 综合门禁判定: **`{run.overall_verdict.value}`** | 签收人: {cell(run.signed_off_by or run.owner)} | 签收时间: `{self._signoff_timestamp(run)}`", "",
            f"## {REPORT_SECTIONS[0]}", "",
            f"- 需求数（`REQ-*`）：`{len(run.requirements)}` | 变更点数（`CHG-*`）：`{len(run.changes)}` | `E2E` 命中：`{'是' if run.is_e2e_hit else '否'}`",
            f"- 命中分层：{code_list(hit)} | 未命中分层：{code_list(miss)}", "",
            f"## {REPORT_SECTIONS[1]}", "",
            md_table(("局部单元", "分层", "目标范围", "精确命令"), scope_rows), "",
            f"- **排除全量范围**：{cell(run.excluded_global_scope or '未显式登记排除范围')}",
            f"- **排除依据**：{cell(run.exclusion_reason or '未显式登记排除依据')}", "",
            f"## {REPORT_SECTIONS[2]}", "",
            f"- 用例统计：`{counts['PASS']} PASS / {counts['FAIL']} FAIL / {counts['BLOCKED']} BLOCKED`（共 `{counts['total']}` 条，已用户豁免 `{counts['WAIVED']}` 条）",
            f"- 闭环结论：{loop_summary(run)}",
            f"- 回退重编排：{lb_text}", "",
            f"## {REPORT_SECTIONS[3]}", "",
            f"- 清理汇总：`{td_cnt['PASS']} PASS / {td_cnt['N/A']} N/A / {td_cnt['WAIVED']} WAIVED / {td_cnt['FAIL']} FAIL / {td_cnt['BLOCKED']} BLOCKED`", "",
            md_table(("清理 ID", "资源类别", "清理状态", "豁免标记", "动作或 N/A 原因"), [(f"`{t.td_id}`", t.category, t.status.value, t.waiver_flag.value, format_td_action(t)) for t in tds]), "",
            f"## {REPORT_SECTIONS[4]}", "",
            md_table(("门禁 ID", "检查维度", "核验状态", "核验证据摘要"), [(f"`{g.gate_id}`", g.dimension, g.status.value, g.evidence_summary) for g in gates]), "",
            f"- **综合门禁判定**：`{run.overall_verdict.value}`", "",
            "### 阻断明细与解除条件", "",
            md_table(("阻断项 ID", "类型", "当前状态", "阻断根因", "解除阻断所需动作"), build_blocking_rows(run, tds, gates)), "",
            "### 用户显式豁免登记", "",
            md_table(("豁免项 ID", "豁免原因与保留数据明细", "影响范围评估", "批准方与用户指令来源", "遗留风险与后续处置期限"), build_waiver_rows(run.waivers)),
        ]) + "\n"

    def render_audit_report(self, report: AuditReport) -> str:
        """Render the independent objective rubric audit report."""
        logger.debug("Rendering audit report verdict=%s", report.verdict)
        m = report.metrics
        rows = [
            (
                f"`{c.check_id}`", c.severity.value, "PASS" if c.passed else "FAIL",
                f"{c.file_path}: {c.evidence}" if c.file_path else c.evidence,
                "无" if c.passed else (c.defect_detail or "未满足客观判定标准"),
            )
            for c in report.checks
        ]
        parts = [
            "### 独立评审汇总结论", "",
            f"- 评审结论：`{report.verdict.value}`",
            f"- 评审目标：`{cell(report.target_root)}` | 审计时间：`{report.audited_at}`",
            f"- 评审范围：`{len(report.scanned_files)}` 个核心交付文件",
            f"- CRITICAL 通过率：`{report.critical_passed} / {report.critical_total}`；STANDARD 通过率：`{report.standard_passed} / {report.standard_total}`",
            (
                f"- 量化红线核验：越界链接数 = {m.get('escaped_links', 0)} | 断裂链接数 = {m.get('broken_links', 0)} | "
                f"超行文件数 = {m.get('over_limit_files', 0)} | 占位符命中数 = {m.get('placeholder_hits', 0)} | "
                f"孤立变更点数 = {m.get('orphan_changes', 0)} | 未闭环断点数 = {m.get('open_loop_breakpoints', 0)}"
            ), "",
            "### 逐项客观评审明细", "",
            md_table(("Check ID", "级别", "判定 (`PASS`/`FAIL`)", "证据引用与实际核验观测摘要", "缺陷说明（仅 `FAIL` 必填）"), rows),
        ]
        failed = [c for c in report.checks if not c.passed]
        if failed or report.verdict != AuditVerdict.ACCEPT:
            def_rows = [(f"`DEF-{i:02d}`", f"`{c.check_id}`", c.file_path or "多文件", c.defect_detail or c.evidence, "Skill 维护方") for i, c in enumerate(failed, 1)]
            parts.extend(["", "### 发现缺陷与返工分派清单", "", md_table(("缺陷编号", "关联 Check ID", "问题文件与行号", "客观问题描述", "建议修复责任方"), def_rows)])
        return "\n".join(parts) + "\n"


__all__ = ["MarkdownReportRenderer"]
