---
name: test-closure-orchestrator
description: 面向日常生产的 AI 开发后测试编排与业务闭环 Skill。当 AI 完成功能开发、Bug 修复、重构、接口/数据变更或前端交互调整后，需要系统化分析变更影响、拆解后端/前端/API/数据细节场景、编排端到端业务闭环测试用例、执行精准局部验证并完成数据清理与闭环签收时调用本 Skill。
license: MIT
---

# 测试编排与业务闭环协调器 (Test Closure Orchestrator)

本 Skill 为 AI 编码任务完成后的**标准化测试编排与闭环验证协议**。核心职责是在不绑定任何特定语言、框架或运行时的前提下，将零散的“改完跑几个用例”升级为可追溯、可执行、可清理、可签收的五阶段工程闭环。

## 1. 适用触发条件与澄清边界

### 1.1 何时必须调用本 Skill
当 AI 完成以下任意开发任务并准备交付验收时，必须启动本 Skill：
- 新增或修改业务功能（单模块或跨端协同）。
- 修复缺陷、重构核心逻辑或调整状态机流转规则。
- 变更接口契约（请求/响应结构、状态码、鉴权策略、幂等控制）。
- 变更持久化结构、索引、缓存策略、批处理任务或异步事件管线。
- 调整前端表单校验、异步竞态、权限可见性、路由守卫或状态恢复逻辑。

### 1.2 非适用边界与先澄清原则
- **非适用场景**：仅阅读代码解答疑问、纯文案排版调整且无逻辑/状态/路由变化时，无需强行套用完整五阶段流程。
- **信息不足时禁止猜测**：若开发变更范围不明确、需求验收口径缺失、或实际运行环境/局部测试入口未知，**必须先向用户或上游任务发起方澄清**，不得凭空假设测试命令、接口行为或验收标准。

---

## 2. 核心工程红线

1. **完全技术栈无关 (Tech-Stack Agnostic)**：所有编排规则与验收判据基于抽象工程契约（接口端点、持久化存储、客户端状态、异步消费者、局部测试命令），严禁预设单一语言、测试框架、数据库或浏览器工具。
2. **精准局部测试优先 (Targeted Execution Only)**：严禁默认触发无范围限制的全量/全局测试套件。必须依据变更影响面精确锁定模块、文件或用例级局部测试范围，并在方案中明示不执行全局测试的依据。
3. **真实证据原则 (Evidence Over Assumption)**：严禁推测或虚构“测试已通过”。每条用例结论必须附带真实执行命令/操作路径、观测输出与断言对比结果；受环境阻断无法执行的用例必须如实标记为 `BLOCKED`，绝不得标为 `PASS`。
4. **强制清理与环境恢复 (Mandatory Teardown)**：测试产生的数据记录、缓存键、临时文件、导出产物、消息队列残留、Mock 覆写与后台进程必须在收尾阶段全部清理并二次核验恢复干净，除非用户显式指令保留并完成豁免记录。
5. **零孤立与零断点追溯 (Zero-Gap Traceability)**：每个需求点（`REQ-*`）与变更点（`CHG-*`）必须映射到具体测试用例（`TC-*`）；每条业务闭环链路（`LOOP-*`）从触发到终态及异常补偿必须无缝衔接，禁止存在无测试映射的变更或中断的业务链路。

---

## 3. 统一标识符契约

编排全程使用统一编码体系，确保方案、用例、闭环矩阵与门禁清单跨文件精确对齐：

| 标识符格式 | 语义说明 | 填写约束 |
| :--- | :--- | :--- |
| `REQ-NN` / `CHG-NN` | 需求条目与代码/配置变更点编号 | 按任务顺序从 `01` 递增编号，不可跳号或复用 |
| `SM-<LAYER>-<NN>` | 场景矩阵维度编号（`BE` / `FE` / `API` / `DATA` / `E2E`） | 严格对应 `references/scenario-matrix-*.md` 中的维度编码 |
| `LOOP-NN` / `LOOP-NN-Sn` / `LOOP-NN-En` | 业务闭环链路、正向节点 `Sn` 与异常补偿节点 `En` | 单层细节校验用例填写 `N/A（单层细节验证，须保留 REQ/CHG 映射）` |
| `TC-<LAYER>-<NNN>` | 可执行测试用例编号（`<LAYER>` 同上五类） | 从 `001` 递增，每条用例唯一对应主测试分层 |
| `TD-NN` | Teardown 环境清理核验项编号（`TD-01` 至 `TD-08`） | 无对应资源变更时必须填写 `N/A（说明无此资源变更的原因）` |
| `GATE-NN` | 闭环放行门禁项编号（`GATE-01` 至 `GATE-10`） | 全部核验为 `PASS` 或已记录合法用户豁免方可签收 |

---

## 4. 五阶段标准化闭环工作流

严格按 `Phase 1 -> Phase 5` 顺序推进，前一阶段准出条件未满足前不得进入下一阶段。

```text
Phase 1: 变更与需求分析 ──> Phase 2: 细节场景拆解 ──> Phase 3: 业务闭环链路编排
         ▲                                                      │
         │ (修复超出原分析范围时触发回退重编排)                     ▼
Phase 5: 环境清理与闭环签收 <── Phase 4: 精准局部执行与证据核验 ◄──┘
```

### Phase 1: 变更与需求分析
- **输入**：已完成开发任务的变更文件清单/Diff、需求说明与验收标准、仓库现有局部验证入口。
- **核心动作**：
  1. 逐项提取需求编号 `REQ-NN` 与变更点 `CHG-NN`，定位受影响的模块、接口、存储结构及跨层边界。
  2. 判定命中的测试分层（后端 `BE`、前端 `FE`、接口 `API`、数据 `DATA`、端到端闭环 `E2E`）及不命中的理由。
  3. 制定最小充足的局部测试边界与测试数据隔离/清理前置策略。
- **交付产物**：填充 [templates/test-orchestration-plan.md](templates/test-orchestration-plan.md)。
- **准出条件**：所有变更文件与需求条目均已纳入 `REQ-*`/`CHG-*`，无未定位的隐含影响或未澄清假设。

### Phase 2: 细节场景拆解
- **输入**：Phase 1 产出的分层判定结果与变更边界。
- **核心动作**：
  1. 按命中分层，按需读取第 5 节路由表对应的 `references/scenario-matrix-*.md`（禁止未读矩阵直接拍脑袋列用例）。
  2. 对照矩阵逐维拆解正向主路径、边界极值、异常容错、并发幂等、权限安全及降级恢复场景。
  3. 为每个命中场景维度 `SM-*` 拟定具体测试用例草稿，确保包含可运行输入与精确断言点。
- **交付产物**：按维度标注 `SM-*` 的测试用例草稿清单（合并写入后续 `test-case-spec.md`）。
- **准出条件**：所有命中分层的适用高风险场景维度均已覆盖或给出明确不适用依据。

### Phase 3: 业务闭环链路编排
- **输入**：Phase 1 的跨层边界与 Phase 2 的细节用例草稿。
- **核心动作**：
  1. **跨层链路判定分支**：
     - **常规跨层或业务流变更（`E2E = 是`）**：加载 [references/scenario-matrix-e2e-loop.md](references/scenario-matrix-e2e-loop.md)，识别并编排端到端业务闭环链路 `LOOP-NN`（涵盖触发入口 `S1` -> 中间处理与状态跃迁 `Sn` -> 持久化与异步副作用 -> 界面/查询二次验证，以及异常中断/回滚补偿分支 `E1..En`）。
     - **纯单层细节变更例外（`test-orchestration-plan.md` 中 `E2E = 否` 且无跨层或调用方契约影响）**：禁止硬凑虚假跨层 `LOOP-NN` 链路；在 [templates/business-loop-closure-matrix.md](templates/business-loop-closure-matrix.md) 表 2 填写一条 `LOOP ID = N/A`、`闭环状态 = N/A（纯单层变更，无跨层业务链路）` 记录，并强制保证 100% `REQ/CHG -> SM-* -> TC-*` 单层细节覆盖（所有单层用例 `关联 LOOP 节点` 填写 `N/A（单层细节验证，须保留 REQ/CHG 映射）`）。
  2. 按 [templates/test-case-spec.md](templates/test-case-spec.md) 规范化所有细节用例与闭环用例，明确数据隔离与清理动作。
  3. 填充 [templates/business-loop-closure-matrix.md](templates/business-loop-closure-matrix.md)，执行“零孤立/零断点”交叉自检（输入源断点、状态回写断点、下游感知断点、清理断点）。
- **交付产物**：完整的 `test-case-spec.md` 与 `business-loop-closure-matrix.md`。
- **准出条件**：100% `REQ-*`、`CHG-*` 与适用 `LOOP-*` 节点（或单层例外声明）均已映射到具体 `TC-*`，无孤立项与链路断点。

### Phase 4: 精准局部执行与证据核验
- **输入**：Phase 3 定稿的可执行用例集与局部执行策略。
- **核心动作**：
  1. 严格按局部策略执行每条 `TC-*`，记录真实执行命令/操作步骤、作用域、实际观测输出与断言比对结论。
  2. 严格按三态枚举判定 `执行状态`：
     - `PASS`：所有预期断言点均被真实执行输出直接证实通过。
     - `FAIL`：出现与预期断言不符的结果、未捕获异常或状态不一致。
     - `BLOCKED`：因前置依赖不可达、权限缺失或外部环境阻断导致未能完成真实执行与断言。**`BLOCKED` 用例绝对禁止标为 `PASS`。**
  3. **回退重编排规则 (Phase 4 -> Phase 1/2/3 Loopback)**：若执行过程中发现缺陷并修改代码/配置，且修复引入的变更超出了原 Phase 1 登记的文件、接口契约或数据约束范围，**必须立即触发回退**：返回 Phase 1 补充新 `CHG-*` 与影响判定 -> 返回 Phase 2/3 重算受影响的 `SM-*` 与 `LOOP-*` 用例 -> 重新执行受影响的局部用例集，直至全部关联用例达到 `PASS`。
- **交付产物**：回填执行状态与真实证据的 `test-case-spec.md` 及同步更新的 `business-loop-closure-matrix.md`。
- **准出条件**：关联用例全部 `PASS`（或存在需用户裁决的显式阻断记录）。

### Phase 5: 环境清理与闭环签收
- **输入**：Phase 4 完成执行核验的产物与实际运行环境状态。
- **核心动作**：
  1. 严格对照 [templates/teardown-and-gate-checklist.md](templates/teardown-and-gate-checklist.md) 逐项执行 `TD-01` 至 `TD-08` 清理动作并完成二次查询/状态核验；无对应资源变更的条目必须显式标注 `N/A（说明无此资源变更的原因）`。
  2. 逐项核验放行门禁 `GATE-01` 至 `GATE-10`。**门禁阻断规则**：任何未解决的 `FAIL`、`BLOCKED` 用例，或未完成的 `TD-*` 清理项，均强制阻断 `GATE-*` 放行，禁止出具闭环通过结论。
  3. **用户显式豁免例外规则**：仅当用户明确下达指令豁免某项检查或要求保留测试数据时，方可在 `teardown-and-gate-checklist.md` 的“用户豁免签收记录”中完整登记（豁免项 ID、豁免原因、影响范围、用户指令来源、遗留风险），并将对应门禁标为有条件放行。
  4. **输出结构化《测试编排与闭环签收报告》**：无论门禁最终判定为 `通过放行 (APPROVED)`、`有条件放行 (APPROVED WITH WAIVER)` 还是 `阻断不放行 (BLOCKED / REJECTED)`，Phase 5 **均必须输出**包含以下 5 个固定章节的最终报告（若存在未豁免的 `BLOCKED` 或 `FAIL` 门禁，必须在报告中明确列明阻断的 `GATE-*` / `TC-*` / `TD-*` 编号、阻断根因与解除阻断所需具体动作，绝不得省略报告输出）：
     - ① 变更与需求映射摘要（`REQ-*` / `CHG-*` 总数与命中分层）
     - ② 局部测试范围与边界说明（实际局部命令与排除全量测试的依据）
     - ③ 用例执行与闭环核验统计（`PASS` / `FAIL` / `BLOCKED` 分布、`LOOP-*` 闭环结论、是否触发回退重编排）
     - ④ 环境清理核验结论（`TD-01` 至 `TD-08` 清理结果及合法 `N/A` 或 `WAIVED` 依据）
     - ⑤ 门禁放行状态、阻断明细与豁免登记（`GATE-01` 至 `GATE-10` 结论、综合门禁判定、阻断项解除条件及用户显式豁免摘要）
- **交付产物**：已签收的 `teardown-and-gate-checklist.md` 与最终闭环签收报告。
- **准出条件**：全部 `GATE-01` 至 `GATE-10` 达成 `PASS`（或已合法登记用户显式豁免），环境恢复至执行前干净状态。

---

## 5. 按需路由索引表

执行 Phase 2 与 Phase 3 时，仅按实际命中维度按需读取对应文件，避免无关上下文加载：

| 命中变更维度 / 阶段任务 | 参考场景矩阵 (References) | 配套编排模板 (Templates) |
| :--- | :--- | :--- |
| 阶段 1：变更分析与局部策略规划 | 按需预判涉及分层 | [templates/test-orchestration-plan.md](templates/test-orchestration-plan.md) |
| 后端领域逻辑 / 状态机 / 并发 / 事务 | [references/scenario-matrix-backend.md](references/scenario-matrix-backend.md) | [templates/test-case-spec.md](templates/test-case-spec.md) |
| 前端组件状态 / 表单 / 竞态 / 路由权限 | [references/scenario-matrix-frontend.md](references/scenario-matrix-frontend.md) | [templates/test-case-spec.md](templates/test-case-spec.md) |
| API 契约 / 鉴权矩阵 / 幂等 / 分页 / 限流 | [references/scenario-matrix-api.md](references/scenario-matrix-api.md) | [templates/test-case-spec.md](templates/test-case-spec.md) |
| 数据结构 / 精度 / 一致性 / 缓存 / 异步管线 | [references/scenario-matrix-data.md](references/scenario-matrix-data.md) | [templates/test-case-spec.md](templates/test-case-spec.md) |
| 跨层业务链路 / 补偿闭环 / 状态延续 | [references/scenario-matrix-e2e-loop.md](references/scenario-matrix-e2e-loop.md) | [templates/business-loop-closure-matrix.md](templates/business-loop-closure-matrix.md) |
| 阶段 5：环境清理核验与闭环放行门禁 | 全阶段产物核对 | [templates/teardown-and-gate-checklist.md](templates/teardown-and-gate-checklist.md) |

### 配套演练示例与独立评审基线
- **独立客观评审标准（交付自检或第三方评审依据）**：[evals/review-rubric.md](evals/review-rubric.md)
- **示例 1（后端 + API + 数据：订单部分退款与原路退回闭环）**：[examples/01-order-refund-backend-api-data.md](examples/01-order-refund-backend-api-data.md)
- **示例 2（前端 + API + E2E：多角色审批与草稿/权限闭环）**：[examples/02-rbac-approval-frontend-api-e2e.md](examples/02-rbac-approval-frontend-api-e2e.md)
- **示例 3（数据 + 后端 + API + 异步 E2E：大批量异步导出与幂等清理闭环）**：[examples/03-async-export-pipeline-data-loop.md](examples/03-async-export-pipeline-data-loop.md)
