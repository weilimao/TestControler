# `tco` 架构设计说明 (Architecture)

`tco`（Test Closure Orchestrator CLI Engine）是面向 AI 开发后测试编排与业务闭环协议的**零第三方依赖、纯标准库、技术栈无关**分层命令行引擎。

---

## 1. 分层架构总览

系统采用严格单向依赖的四层架构，业务核心不感知文件系统、子进程、Git 或终端参数解析细节：

- **`tco.core`（领域核心层）**：定义枚举常量、ID 正则、级联豁免元数据、类型化异常 `TcoError`、带校验与 JSON 往返序列化的领域模型以及 6 个 `typing.Protocol` 抽象接口。
- **`tco.infra`（基础设施层）**：实现 `core.protocols` 全部接口，并集中封装路径边界守卫、禁止全局测试命令守卫、原子 JSON 持久化、Markdown 矩阵动态解析与报告渲染。
- **`tco.services`（应用编排层）**：仅通过构造函数注入 `core.protocols` 接口，完成 Phase 1–5 状态机推进、回退重编排检测、`TD-01..08` 与 `GATE-01..10` 核验、级联豁免、`RUB-01..30` 审计与 Skill 安全安装。
- **`tco.cli`（接口适配层）**：组合根（Composition Root），负责 `argparse` 解析、依赖装配、结构化 `--json` / Markdown 输出与确定性退出码（`0/1/2/3/4`）。

```mermaid
flowchart TD
    CLI["tco.cli (argparse / Composition Root / Exit Codes)"]
    SVC["tco.services (Run / Orchestrator / Execution / Gate / Auditor / Installer)"]
    CORE["tco.core (Constants / Errors / Models / Protocols)"]
    INFRA["tco.infra (Store / MatrixLoader / Guards / Executor / Git / Clock / Renderer)"]
    SKILL["skills/test-closure-orchestrator/ (Read-only 14 Markdown Files + README.md)"]

    CLI --> SVC
    CLI --> INFRA
    CLI --> CORE
    SVC --> CORE
    INFRA --> CORE
    INFRA --> SKILL
```

---

## 2. 五阶段闭环与回退状态机

```mermaid
stateDiagram-v2
    [*] --> Phase1: "tco init / plan (REQ, CHG, Layer, LOC)"
    Phase1 --> Phase2: "准出: 变更与边界已锁定"
    Phase2 --> Phase3: "加载命中 SM-* (共 48 维)"
    Phase3 --> Phase4: "LOOP-* 零断点 / 或 E2E=否 单层例外"
    Phase4 --> Phase1: "修复越界触发 LoopbackEvent (补充 CHG/分层/TD)"
    Phase4 --> Phase5: "关联用例全部执行 (PASS/FAIL/BLOCKED 如实记录)"
    Phase5 --> [*]: "TD-01..08 + GATE-01..10 + 强制 5 章节报告"
```

---

## 3. 模块索引

| 模块路径 | 层级 | 核心职责与公开接口 |
| :--- | :--- | :--- |
| `src/tco/__init__.py` | Root | 暴露 `__version__`、`__schema_version__`、`__skill_name__` |
| `src/tco/__main__.py` | Root | `python -m tco` 延迟导入 `tco.cli.main:main` |
| `src/tco/core/constants.py` | Core | `ExitCode`、`Layer`、`CaseStatus`、`TeardownStatus`、`GateStatus`、`OverallVerdict`、`AuditVerdict`、`TD_SPECS`、`GATE_SPECS`、级联豁免集合、ID/矩阵/中立性/占位符/全局测试禁令正则 |
| `src/tco/core/errors.py` | Core | `TcoError` 基类及 8 个子类：`ValidationError`、`RunStateError`、`GateBlockedError`、`UnsafeCommandError`、`PathSecurityError`、`MatrixParseError`、`InstallError`、`SkillAuditError` |
| `src/tco/core/models.py` | Core | `Requirement`、`ChangeItem`、`LayerDecision`、`ScenarioDimension`、`LocalTestScope`、`CommandResult`、`LoopNode`、`EvidenceRecord`、`TestCase`、`TeardownItem`、`WaiverRecord`、`GateResult`、`LoopbackEvent`、`ClosureRun`、`AuditCheckResult`、`AuditReport`、`InstallPlan` |
| `src/tco/core/protocols.py` | Core | `@runtime_checkable` 接口：`Clock`、`MatrixRepository`、`ChangeInspector`、`ArtifactStore`、`CommandExecutor`、`ReportRenderer` |
| `src/tco/infra/__init__.py` | Infra | 聚合导出基础设施层实现与分层启发式常量 |
| `src/tco/infra/clock.py` | Infra | `SystemClock` 与可控测试时钟 `FixedClock`（实现 `Clock`） |
| `src/tco/infra/matrix_loader.py` | Infra | `MarkdownMatrixRepository`：§2.1 精确切片解析 5 份矩阵共 48 条 `SM-*` 并校验 §1.2 引用一致性 |
| `src/tco/infra/git_inspector.py` | Infra | `GitChangeInspector`、`ScopeDrift`、`classify_layers`、`detect_scope_drift`（非 Git 仓库优雅降级） |
| `src/tco/infra/artifact_store.py` | Infra | `FileArtifactStore`：路径/符号链接边界守卫与 temp+fsync+`os.replace` 原子写入 |
| `src/tco/infra/subprocess_executor.py` | Infra | `SubprocessCommandExecutor`、`DetailedCommandResult`、`compute_output_sha256`（`shell=False`、禁全量守卫） |
| `src/tco/services/run_planner.py` | Service | `RunPlannerService`、`infer_layer_decisions`、`build_default_teardown_items`、`build_default_gate_results` |
| `src/tco/services/scenario_orchestrator.py` | Service | `ScenarioOrchestratorService`、`TraceabilityReport`（双向追溯、单层例外、回退扩层） |
| `src/tco/services/case_runner.py` | Service | `CaseRunnerService`、`CaseExecutionOutcome`、`ScopeDriftReport`（三态证据、`LOOP-*` 同步、漂移检测） |
| `src/tco/services/gate_evaluator.py` | Service | `GateEvaluatorService`、`GateEvaluationSummary`（`TD-01..08`、五要素豁免、级联 `GATE-03/05/06/09`） |
| `src/tco/services/markdown_formatters.py` | Service | 纯函数 GFM 转义与模板表行构造助手 |
| `src/tco/services/markdown_renderer.py` | Service | `MarkdownReportRenderer`（实现 `ReportRenderer`：4 套模板、5 章节闭环报告、评审报告） |
| `src/tco/services/example_trace_auditor.py` | Service | §2.1 矩阵加载及 `examples/*.md` 跨表双向追溯核验助手 |
| `src/tco/services/skill_auditor.py` | Service | `SkillAuditorService`（执行全部 `RUB-01..30`：26 `CRITICAL` + 4 `STANDARD`） |
| `src/tco/services/installer.py` | Service | `SkillInstallerService`（`dry-run`、冲突保护、原子 staging/回滚、全文件 SHA-256 校验） |
| `src/tco/cli/context.py` | CLI | `CliDependencies` DI 容器、路径解析、UTF-8 流保护与参数解析助手 |
| `src/tco/cli/demo_runner.py` | CLI | `run_demo`：在自动清理临时目录（或 `--keep-dir`）运行真实 Phase 1–5 闭环演练 |
| `src/tco/cli/parsers.py` | CLI | `build_parser`：定义 21 个子命令及公共选项（`--json` 支持前置或后置） |
| `src/tco/cli/handlers_meta.py` | CLI | `audit-skill`、`install`、`check-matrices`、`inspect-diff`、`demo` 处理器 |
| `src/tco/cli/handlers_run.py` | CLI | `init`、`add-req`、`add-chg`、`set-layers`、`set-scope`、`add-case`、`add-loop`、`validate`、`run-case`、`mark-blocked`、`loopback`、`teardown`、`waive`、`gate`、`render`、`status` 处理器 |
| `src/tco/cli/main.py` | CLI | `HANDLER_MAP` 分发、stderr 日志配置、统一 `TcoError` -> `ExitCode` 映射 |

---

## 4. CLI 契约与端到端数据流

```mermaid
flowchart LR
    ARGV["tco <cmd> [opts] [--json]"] --> MAIN["cli.main (UTF-8 / DI / Error Map)"]
    MAIN --> META["handlers_meta (audit / install / matrices / diff / demo)"]
    MAIN --> RUN["handlers_run (16 lifecycle cmds)"]
    RUN --> STORE[".tco/runs/<run_id>/run.json (atomic)"]
    RUN --> EXEC["SubprocessCommandExecutor (shell=False)"]
    RUN --> GATE["GateEvaluatorService (TD + Waiver + GATE-01..10)"]
    GATE --> RENDER["MarkdownReportRenderer (5 artifacts + 5 sections)"]
```

- **退出码映射 (`ExitCode`)**：`OK=0`、`GATE_BLOCKED=1`、`VALIDATION_ERROR=2`、`SECURITY_ERROR=3`、`IO_OR_RUNTIME_ERROR=4`。
- **JSON 与日志隔离**：所有日志仅写 `stderr`；`--json` 模式下成功输出纯 JSON 到 `stdout`，预期 `TcoError` 输出结构化错误 JSON 到 `stderr`。
- **局部命令透传**：`run-case` 在 `--` 之后将原始 `argv` 直接交给 `SubprocessCommandExecutor`，执行完成后自动调用 `CaseRunnerService.sync_loop_node_statuses` 同步闭环节点状态（即使触发安全守卫异常也会同步为 `阻塞`）。
- **默认临时演练清理**：`demo` 使用 `tempfile.TemporaryDirectory` 并在退出时自动清除，仅在显式指定空目录 `--keep-dir` 时保留产物。

---

## 5. 核心工程不变量 (Invariants)

1. **零外部运行时依赖**：`pyproject.toml` 中 `dependencies = []`，全部功能仅依赖 Python `>=3.11` 标准库。
2. **严格依赖倒置**：`tco.core` 与 `tco.services` 禁止直接实例化具体文件系统、时钟、Git 或子进程类，统一经由 `core.protocols` 注入。
3. **三态诚实原则**：`TestCase.status` 严格限定为 `PASS / FAIL / BLOCKED`，默认值安全设为 `BLOCKED`，绝不允许将 `BLOCKED` 静默转为 `PASS`。
4. **正则防漏匹配 `E2E`**：所有含分层的 ID 与表行正则强制使用 `(?:BE|FE|API|DATA|E2E)`，禁止使用 `[A-Z]+`。
5. **纯单层 `E2E = 否` 例外闭合**：无跨层影响时不伪造 `LOOP-*`，强制记录 `N/A（单层细节验证，须保留 REQ/CHG 映射）` 与 `N/A（纯单层变更，无跨层业务链路）`，`GATE-03` 记 `PASS` 并写明例外证据。
6. **豁免五要素与级联传导**：`WAIVED` 必须登记五要素用户显式豁免记录；用例豁免级联 `GATE-05`/`GATE-06`（关联 `LOOP-*` 时同时级联 `GATE-03`），`TD-*` 豁免强制标记 `已用户豁免` 并级联 `GATE-09`。
7. **无条件 5 章节报告输出**：无论综合判定为放行、有条件放行还是阻断不放行，Phase 5 必须完整输出 `SKILL.md` 定义的 5 个固定章节。
8. **局部测试与路径沙箱红线**：任何子进程调用必须 `shell=False` 并通过全局全量测试命令守卫；所有文件读写必须经 `resolve()` 边界校验并拒绝路径穿越与符号链接逃逸。
9. **Skill 15 文件只读与篇幅上限**：`README.md` 与 `skills/test-closure-orchestrator/**` 严格只读且 `< 480` 行；`src/tco/` 全部模块严格 `< 400` 行（硬上限 `500` 行）。
10. **矩阵精确切片解析**：`matrix_loader` 仅解析每个场景矩阵 `### 2.1` 至下一个 `### ` / `## ` 之间的 5 列表格，确保精确加载 48 个 `SM-*` 维度（BE/FE/API/DATA 各 10、E2E 为 8）。

---

## 6. 验证摘要

- **Skill 实时独立审计 (`python -m tco audit-skill`)**：`ACCEPT`（`CRITICAL 26/26`、`STANDARD 4/4`、`48/48 SM-*`、`127` 处相对链接 0 断裂 0 越界、最大行数 `175 < 480`、退出码 `0`）。
- **实时闭环演练 (`python -m tco demo`)**：`通过放行 (APPROVED)`（`2/2` 用例 `PASS`、`10/10` 门禁 `PASS`、5 份模板/报告渲染成功、`temp_artifact_removed=True`、`cleaned_up=True`、退出码 `0`）。
- **Wave 2 单元测试（#23 独立复核）**：`Ran 32 tests in 7.037s` -> `OK`（`tests.unit.test_infra`、`tests.unit.test_workflow_services`、`tests.unit.test_render_and_tools`）。
- **Wave 3 真实集成测试**：`Ran 10 tests in 28.761s` -> `OK`（`tests.integration.test_e2e_closure`、`tests.integration.test_cli_and_install`，全部使用临时 Git 仓库与 `TemporaryDirectory` 自动清理，仓库根目录保持纯净）。

---

### 影响评估
- **对现有仓库内容的影响**：`skills/test-closure-orchestrator/` 下 14 个核心 Skill 文件保持 100% 只读未改动；`README.md` 保留全部原有章节与 14 份文件索引链接并新增配套 `tco` CLI 说明。
- **对各层模块与下游调用方的影响**：`tco.cli` 与 `tco.services` / `tco.infra` 严格通过 `CliDependencies` 装配与 `ExitCode` 契约解耦，`--json` 模式下 `stdout`/`stderr` 均输出纯 JSON 便于 CI/Agent 自动化解析。
