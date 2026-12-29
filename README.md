# Test Closure Orchestrator (`test-closure-orchestrator`)

面向日常生产的标准化 AI 开发后**测试用例编排与业务闭环 Skill**。当 AI 编码 Agent 完成功能开发、缺陷修复、重构、接口契约或数据结构调整后，可直接调用本 Skill，系统化完成变更影响分析、多维细节场景拆解、端到端业务闭环编排、精准局部验证与环境清理签收。

---

## 1. 核心设计原则

1. **完全技术栈无关**：不绑定任何编程语言、测试框架、持久化引擎或前端运行环境，全部规则与模板基于抽象工程契约（接口端点、领域状态机、客户端状态、持久化存储、异步消费者与局部测试命令）。
2. **目录完全自包含**：[skills/test-closure-orchestrator/](skills/test-closure-orchestrator/SKILL.md) 目录不依赖仓库外部文件，复制到任意 AI Agent 的 Skills 目录即可独立投入日常生产。
3. **五阶段不可跳步闭环**：严格按 `Phase 1（变更分析）-> Phase 2（细节拆解）-> Phase 3（闭环编排）-> Phase 4（精准执行与回退重编排）-> Phase 5（清理与门禁签收）` 推进。
4. **精准局部测试优先**：依据变更影响面锁定最小充足局部测试集，明确拒绝盲目运行全局全量测试。
5. **双向可追溯与强制清理**：所有需求/变更点（`REQ-*` / `CHG-*`）与闭环节点（`LOOP-*`）均映射到具体用例（`TC-*`），执行后必须完成 `TD-01` 至 `TD-08` 清理并核验环境恢复干净，阻断任何未授权的 `FAIL` / `BLOCKED` 放行。

---

## 2. 仓库目录索引

```text
e:\GPT\TestControler\
├── README.md                                                     # 仓库总览、安装指南与使用说明
└── skills\
    └── test-closure-orchestrator\                                # 可独立复制部署的标准化生产 Skill 目录
        ├── SKILL.md                                              # 核心入口（Frontmatter、五阶段协议与路由表）
        ├── references\                                           # 五大领域技术栈无关场景拆解矩阵
        │   ├── scenario-matrix-backend.md                        # 后端领域场景矩阵 (SM-BE-*)
        │   ├── scenario-matrix-frontend.md                       # 前端领域场景矩阵 (SM-FE-*)
        │   ├── scenario-matrix-api.md                            # API 契约与鉴权矩阵 (SM-API-*)
        │   ├── scenario-matrix-data.md                           # 数据一致性与存储矩阵 (SM-DATA-*)
        │   └── scenario-matrix-e2e-loop.md                       # 端到端业务闭环链路矩阵 (SM-E2E-*)
        ├── templates\                                            # 四套标准化编排与签收产物模板
        │   ├── test-orchestration-plan.md                        # Phase 1：测试编排总方案模板
        │   ├── test-case-spec.md                                 # Phase 2-4：可执行测试用例规格模板
        │   ├── business-loop-closure-matrix.md                   # Phase 3-4：业务闭环追溯矩阵模板
        │   └── teardown-and-gate-checklist.md                    # Phase 5：环境清理与门禁签收清单
        ├── evals\                                                # 独立客观质量评审基线
        │   └── review-rubric.md                                  # Checklist Rubric 逐项客观评审标准
        └── examples\                                             # 三大跨领域完整演练示例
            ├── 01-order-refund-backend-api-data.md               # 示例 1：后端 + API + 数据（订单部分退款闭环）
            ├── 02-rbac-approval-frontend-api-e2e.md              # 示例 2：前端 + API + E2E（多角色审批闭环）
            └── 03-async-export-pipeline-data-loop.md             # 示例 3：数据 + 后端 + API + 异步导出闭环
```

### 快速导航链接
- **核心入口协议**：[SKILL.md](skills/test-closure-orchestrator/SKILL.md)
- **场景矩阵**：
  - [后端领域场景矩阵](skills/test-closure-orchestrator/references/scenario-matrix-backend.md)
  - [前端领域场景矩阵](skills/test-closure-orchestrator/references/scenario-matrix-frontend.md)
  - [API 契约与通信场景矩阵](skills/test-closure-orchestrator/references/scenario-matrix-api.md)
  - [数据层与存储一致性场景矩阵](skills/test-closure-orchestrator/references/scenario-matrix-data.md)
  - [端到端业务闭环链路矩阵](skills/test-closure-orchestrator/references/scenario-matrix-e2e-loop.md)
- **标准化模板**：
  - [测试编排总方案模板](skills/test-closure-orchestrator/templates/test-orchestration-plan.md)
  - [可执行测试用例规格模板](skills/test-closure-orchestrator/templates/test-case-spec.md)
  - [业务闭环追溯矩阵模板](skills/test-closure-orchestrator/templates/business-loop-closure-matrix.md)
  - [环境清理与闭环签收门禁清单](skills/test-closure-orchestrator/templates/teardown-and-gate-checklist.md)
- **评审基线与端到端示例**：
  - [独立客观评审标准 (Review Rubric)](skills/test-closure-orchestrator/evals/review-rubric.md)
  - [示例 1：订单部分退款与原路退回闭环](skills/test-closure-orchestrator/examples/01-order-refund-backend-api-data.md)
  - [示例 2：多角色审批流与前端草稿/权限闭环](skills/test-closure-orchestrator/examples/02-rbac-approval-frontend-api-e2e.md)
  - [示例 3：大批量数据异步导出与幂等清理闭环](skills/test-closure-orchestrator/examples/03-async-export-pipeline-data-loop.md)

---

## 3. 日常生产安装与部署

由于 `skills/test-closure-orchestrator/` 完全自包含，只需将整个目录复制到您所使用 AI 编码工具的 Skills 目录即可生效：

1. **项目级启用（推荐团队共享）**：
   将 `skills/test-closure-orchestrator/` 整体复制到目标业务仓库的 `.agents/skills/test-closure-orchestrator/` 或 `.gemini/skills/test-closure-orchestrator/` 目录。
2. **用户全局启用（个人全项目通用）**：
   将 `skills/test-closure-orchestrator/` 整体复制到用户全局 Skills 目录（例如 `~/.agents/skills/test-closure-orchestrator/`）。
3. **验证安装生效**：
   确认目标目录中存在 `SKILL.md` 且其顶部 YAML Frontmatter 包含 `name: test-closure-orchestrator` 与完整 `description`。

---

## 4. 日常开发后如何调用

当 AI 完成某项功能开发或缺陷修复后，在对话中直接发出类似以下指令即可触发完整编排闭环：

```text
请使用 test-closure-orchestrator Skill，针对本次开发完成的变更文件与需求，
按 5 阶段闭环流程编排细节测试用例与业务闭环链路，执行精准局部验证并在完成后清理测试数据并出具签收结论。
```

### 执行过程中的关键协作约束
- **需求或局部运行入口不明时**：Agent 会优先向您澄清变更范围与局部验证入口，不会凭空臆造测试命令或预期结果。
- **发现缺陷并扩大修改范围时**：若修复代码超出了最初 Phase 1 分析的文件或契约边界，Agent 会触发 `Phase 4 -> Phase 1/2/3` 回退重编排，补齐新增影响面的用例后重新局部验证。
- **存在阻塞或需保留测试数据时**：受环境阻断的用例会被如实标记为 `BLOCKED` 并阻断放行；仅当您明确指令豁免某项门禁或要求保留测试数据时，Agent 才会在 [teardown-and-gate-checklist.md](skills/test-closure-orchestrator/templates/teardown-and-gate-checklist.md) 中登记完整豁免记录并有条件放行。

---

## 5. 仓库质量与独立验证方式

本 Skill 仓库采用**静态结构核验 + 独立评审标准核查**进行质量把关：

1. **静态合规检查**：
   - 验证全部 15 个交付文件存在、UTF-8 编码可读且单文件行数严格 `< 500` 行。
   - 验证 `SKILL.md` YAML Frontmatter 完整、所有相对路径链接真实可达，且 `skills/test-closure-orchestrator/` 内部无越出目录边界的向上链接。
   - 验证所有模板与示例均无未填占位标记，且 `REQ-*` / `CHG-*`、`SM-*`、`LOOP-*` 与 `TC-*` 双向引用闭合。
2. **独立客观评审**：
   使用 [evals/review-rubric.md](skills/test-closure-orchestrator/evals/review-rubric.md) 对 `SKILL.md`、5 个场景矩阵、4 个模板及 3 个端到端演练示例进行逐条 `PASS / FAIL` 核查，确认所有 `CRITICAL` 级门禁均达标。

---

## 6. 配套 CLI 引擎 (`tco`)

仓库同时提供零第三方依赖、纯标准库、技术栈无关的配套命令行引擎 [src/tco/](src/tco/__init__.py)（Python `>= 3.11`，架构说明见 [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md)，实施方案见 [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md)），用于以确定性方式驱动五阶段闭环、`RUB-01..30` 审计、场景矩阵校验及 Skill 安全安装。

### 6.1 快速上手（Windows PowerShell 5.1）

```powershell
# 1. 审计仓库 15 个 Skill 文件（RUB-01..30，预期 ACCEPT / 退出码 0）
$env:PYTHONPATH = 'src'; python -m tco audit-skill

# 2. 动态校验 5 份场景矩阵 §2.1（预期 48 条 SM-*）
$env:PYTHONPATH = 'src'; python -m tco check-matrices --json

# 3. 在自动清理的临时目录运行完整 Phase 1-5 实时演练
$env:PYTHONPATH = 'src'; python -m tco demo

# 4. 预览安装 Skill 到项目目录（不修改磁盘）
$env:PYTHONPATH = 'src'; python -m tco install --scope project --dry-run
```

> 通用参数（可置于子命令前或子命令后）：`--json`（纯 JSON 输出，日志固定写 `stderr`）、`--verbose`、`--workspace`、`--store-dir`、`--skill-root`。

### 6.2 子命令总览（21 个）

| 类别 | 子命令 | 核心职责 |
| :--- | :--- | :--- |
| 元工具与质量 | `audit-skill` | 对 15 个 Skill 文件执行 `RUB-01..30` 客观静态与双向追溯审计 |
| 元工具与质量 | `install` | 原子部署自包含 Skill 目录并执行全文件 SHA-256 校验（默认拒绝覆盖，需 `--force`） |
| 元工具与质量 | `check-matrices` | 动态解析 5 份 `scenario-matrix-*.md` §2.1 并校验 48 维 `SM-*` |
| 元工具与质量 | `inspect-diff` | 检测 Git 变更文件、推断命中分层，并支持 `--baseline` 漂移检测 |
| 元工具与质量 | `demo` | 在隔离临时目录运行 Phase 1–5 端到端闭环演练并自动清理（支持 `--keep-dir`） |
| Phase 1 编排 | `init` | 初始化 `ClosureRun`、隔离前缀与默认 `TD-01..08`/`GATE-01..10` |
| Phase 1 编排 | `add-req` | 登记或替换 `REQ-*` 需求并同步 `CHG-*` 反向引用 |
| Phase 1 编排 | `add-chg` | 登记或替换 `CHG-*` 变更并同步 `REQ-*` 反向引用 |
| Phase 1 编排 | `set-layers` | 自动推断（`--auto`）或显式设置五层判定（支持 `--single-layer-only`） |
| Phase 1 编排 | `set-scope` | 定义局部测试执行单元 `LOC-*` 与排除全量测试理由 |
| Phase 2–3 拆解 | `add-case` | 登记或替换含 12 字段的 `TC-*` 用例规格（支持 `--single-layer`） |
| Phase 2–3 拆解 | `add-loop` | 登记或替换 `LOOP-*-*` 节点及四类断点核验（`E2E=否` 时禁止） |
| 阶段门禁 | `validate` | 校验 Phase 1/2/3 准出与双向零孤立追溯，配合 `--advance` 推进阶段 |
| Phase 4 执行 | `run-case` | 经安全守卫后以 `shell=False` 执行 `--` 后的局部命令并自动同步 `LOOP-*` 状态 |
| Phase 4 执行 | `mark-blocked` | 如实将无法执行的 `TC-*` 标记为 `BLOCKED` 并同步 `LOOP-*` 状态 |
| Phase 4 回退 | `loopback` | 记录 `Phase 4 -> Phase 1/2/3` 越界回退扩层或更新复测结果 |
| Phase 5 收尾 | `teardown` | 记录 `TD-01..08` 清理结果（`N/A` 须填原因，`WAIVED` 须附五要素豁免） |
| Phase 5 收尾 | `waive` | 登记五要素用户显式豁免并自动级联 `GATE-03/05/06/09` |
| Phase 5 收尾 | `gate` | 评估 `GATE-01..10` 与综合判定（放行 / 有条件放行 / 阻断不放行） |
| 产出与查询 | `render` | 渲染 4 套模板及强制 5 章节闭环签收报告 |
| 产出与查询 | `status` | 列出所有运行记录或输出单个运行的状态与计数摘要 |

### 6.3 确定性退出码 (`ExitCode`)

| 退出码 | 枚举名 | 含义 |
| :---: | :--- | :--- |
| `0` | `OK` | 执行成功；`gate` 为 `APPROVED` / `APPROVED WITH WAIVER` 或 `audit-skill` 为 `ACCEPT` |
| `1` | `GATE_BLOCKED` | `gate` 为 `BLOCKED / REJECTED`、`run-case` 为 `FAIL`/`BLOCKED` 或 `audit-skill` 未达 `ACCEPT` |
| `2` | `VALIDATION_ERROR` | 参数、ID 正则、Schema、阶段跃迁或追溯校验失败 |
| `3` | `SECURITY_ERROR` | 拦截全局全量测试命令（`UNSAFE_COMMAND`）或路径穿越/符号链接逃逸（`PATH_SECURITY`） |
| `4` | `IO_OR_RUNTIME_ERROR` | 矩阵解析异常、安装冲突/校验失败或文件系统读写异常 |

### 6.4 局部精准验证命令

```powershell
# 单元测试（分模块精准执行）
$env:PYTHONPATH = 'src'; python -m unittest tests.unit.test_infra -v
$env:PYTHONPATH = 'src'; python -m unittest tests.unit.test_workflow_services -v
$env:PYTHONPATH = 'src'; python -m unittest tests.unit.test_render_and_tools -v

# 真实基础设施端到端与 CLI 子进程集成测试
$env:PYTHONPATH = 'src'; python -m unittest tests.integration.test_e2e_closure tests.integration.test_cli_and_install -v
```
