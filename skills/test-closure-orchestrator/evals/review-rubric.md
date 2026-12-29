# 独立客观评审标准 (Checklist Rubric)

本文件为 `test-closure-orchestrator` Skill 及配套示例演练的**独立二元评审基线（PASS / FAIL）**，用于验证交付物是否达到日常生产可用标准。

---

## 1. 评审者独立性与执行规程 (Reviewer Protocol)

1. **非作者独立审查（Mandatory Independence）**：评审者必须未参与 [SKILL.md](../SKILL.md)、`references/*`、`templates/*`、`examples/*` 及仓库根目录 `README.md` 的任何编写或修改，严禁作者自审。
2. **先审基线再审产物**：评审开始前，应先核对本 Rubric 与原始任务需求是否完整对齐，确认无漏项或主观模糊判据后，再逐项审计全部交付物。
3. **二元判定原则（Binary Verdict）**：每条检查项（`RUB-01`..`RUB-30`）仅允许判定为 `PASS` 或 `FAIL`，严禁使用“部分通过”“基本符合”“待定”等中间状态。
4. **强制证据链（Evidence-First）**：每条检查项的判定结果均必须附带真实可核验的证据引用，格式为 `相对路径:行号范围（或章节名）+ 实际核验观测摘要`。未提供具体文件路径与定位证据的 `PASS` 判定视为无效，应直接按 `FAIL` 处理。
5. **审校对象全集（15 个核心文件）**：
   - 仓库总览：根目录 `README.md`（仅作为仓库级交付物存在性与索引核对，Skill 内部链接严禁反向引用仓库根目录）。
   - 核心入口：[SKILL.md](../SKILL.md)。
   - 场景矩阵：[scenario-matrix-backend.md](../references/scenario-matrix-backend.md)、[scenario-matrix-frontend.md](../references/scenario-matrix-frontend.md)、[scenario-matrix-api.md](../references/scenario-matrix-api.md)、[scenario-matrix-data.md](../references/scenario-matrix-data.md)、[scenario-matrix-e2e-loop.md](../references/scenario-matrix-e2e-loop.md)。
   - 标准模板：[test-orchestration-plan.md](../templates/test-orchestration-plan.md)、[test-case-spec.md](../templates/test-case-spec.md)、[business-loop-closure-matrix.md](../templates/business-loop-closure-matrix.md)、[teardown-and-gate-checklist.md](../templates/teardown-and-gate-checklist.md)。
   - 评审标准：本文件 `evals/review-rubric.md`。
   - 演练示例：[01-order-refund-backend-api-data.md](../examples/01-order-refund-backend-api-data.md)、[02-rbac-approval-frontend-api-e2e.md](../examples/02-rbac-approval-frontend-api-e2e.md)、[03-async-export-pipeline-data-loop.md](../examples/03-async-export-pipeline-data-loop.md)。
   - 审校方法：逐文件读取内容（UTF-8 编码），结合静态脚本核查结果与人工逐条语义核验，禁止跳过任何文件或合并抽查代替逐项确认。

### 1.1 独立评审执行步骤（按顺序执行）
1. **前置基线自审**：核对本 Rubric 的 5 大维度与 30 条检查项是否完整覆盖技术栈无关性、五阶段不可跳步工作流、局部精准测试、双向可追溯、业务链路零断点及强制 Teardown 门禁；若发现基线本身存在模糊判据，须先记录基线缺陷再开展评审。
2. **结构与链接客观扫描**：按 `RUB-01` 至 `RUB-07` 核验 15 个交付文件存在性、UTF-8 可读性、YAML Frontmatter、单文件行数上限、Skill 自包含边界及路由覆盖度。
3. **语义与纪律深度核验**：按 `RUB-08` 至 `RUB-23` 逐文件审阅核心协议、5 个领域场景矩阵与 4 套模板，核实无技术栈绑定、无占位符与空洞表述、具备完整的局部测试声明与修复越界回退规则、统一 ID 契约及 `N/A` 显式约束。
4. **示例演练双向追溯核对**：按 `RUB-24` 至 `RUB-30` 对 3 个示例逐条比对 `REQ-*`、`CHG-*`、`SM-*`、`LOOP-*-Sn/En`、`TC-*`、`TD-*` 与 `GATE-*`，核实无孤立变更点、无断点链路、均标注 `[演练模拟输出]` 且清理门禁闭环完整。
5. **量化汇总与裁决**：依据第 3 节门槛表汇总 `CRITICAL` 与 `STANDARD` 通过数及量化红线指标，按第 4 节模板输出客观评审报告。

---

## 2. 分维度逐项检查清单 (`RUB-01`..`RUB-30`)

### 维度一：结构与规范合规性 (Structure & Spec Compliance)

| 编号 | 严重级别 | 检查项 | 客观判定标准 (`PASS` 条件；不满足即 `FAIL`) |
| :--- | :--- | :--- | :--- |
| `RUB-01` | `CRITICAL` | 交付物 15 文件完备性 | 核验根目录 `README.md` 与 `skills/test-closure-orchestrator/` 下全部 14 个文件均真实存在、内容非空且采用 UTF-8 编码无乱码。 |
| `RUB-02` | `CRITICAL` | `SKILL.md` Frontmatter 合规 | 核验 [SKILL.md](../SKILL.md) 顶部存在合法 `---` YAML Frontmatter，包含非空 `name: test-closure-orchestrator` 与清晰描述触发时机及核心职责的 `description` 字段。 |
| `RUB-03` | `CRITICAL` | 单文件篇幅红线 | 逐一统计全部 15 个 `.md` 文件总行数，每份文件均严格 `< 480` 行（绝不允许任何文件达到或超过 500 行），无单体大文件堆积。 |
| `RUB-04` | `CRITICAL` | 自包含边界与相对链接有效 | 提取 `skills/test-closure-orchestrator/` 内所有文件的 Markdown 相对链接（排除 `http://`、`https://`、`mailto:` 与纯 `#anchor`），剥离 `#anchor` 片段后基于当前文件所在目录解析均指向磁盘真实存在文件，且绝对路径全部位于 `skills/test-closure-orchestrator/` 目录树内，严禁出现向上越出 Skill 目录的引用。 |
| `RUB-05` | `CRITICAL` | `SKILL.md` 全量路由覆盖 | 核验 [SKILL.md](../SKILL.md) 正文（按需路由索引表或工作流步骤）精确链接了全部 5 个 `references/scenario-matrix-*.md` 与全部 4 个 `templates/*.md`，无遗漏或错拼路径。 |
| `RUB-06` | `STANDARD` | 矩阵与模板结构一致性 | 核验 5 个 `references/scenario-matrix-*.md` 均包含「适用范围与触发信号」「结构化场景维度表」「高风险边界清单」「局部测试与清理要点」4 个核心部分。 |
| `RUB-07` | `STANDARD` | 仓库根 `README.md` 索引准确 | 核验根目录 `README.md` 清晰说明 Skill 定位、安装/复制方式、全部文件目录索引及独立评审验证方法，且路径名称与实际文件完全一致。 |

### 维度二：技术栈无关性与零占位符 (Tech-Stack Agnosticism & Zero Placeholders)

| 编号 | 严重级别 | 检查项 | 客观判定标准 (`PASS` 条件；不满足即 `FAIL`) |
| :--- | :--- | :--- | :--- |
| `RUB-08` | `CRITICAL` | 核心规范技术栈无关性 | 核验 [SKILL.md](../SKILL.md)、5 个 `references/scenario-matrix-*.md`、4 个 `templates/*.md` 与本 Rubric 均采用抽象工程术语，严禁绑定单一编程语言、测试框架、数据库、前端框架、CI 工具或运行时 CLI。 |
| `RUB-09` | `CRITICAL` | 示例契约通用性 | 核验 3 个 `examples/*.md` 仅通过通用领域契约（HTTP/JSON 语义、结构化输入输出、抽象存储或队列操作）示意，未隐含将 Skill 能力锁死于特定商业框架或专有运行时。 |
| `RUB-10` | `CRITICAL` | 零占位符硬性合规 | 扫描全部 15 个文件：严禁在 `templates/*.md`、`examples/*.md` 及非禁止性规范正文行中出现 `TODO`、`TBD`、`FIXME`、`# write here`、`待补充`、`待完善`、`保持不变`、`以此类推` 及孤立省略号单元格/整行省略号（命中数必须为 0）。 |
| `RUB-11` | `CRITICAL` | 零空洞判据要求 | 核验全部场景矩阵表（含测试要点、最小断言要求、常见遗漏盲区）、模板字段与检查项均给出明确可判定的动作或验收条件，严禁出现无具体判据的“等”字泛化条目或仅写“验证功能正常”的空洞描述。 |

### 维度三：五阶段工作流与测试纪律完备性 (Workflow & Testing Discipline)

| 编号 | 严重级别 | 检查项 | 客观判定标准 (`PASS` 条件；不满足即 `FAIL`) |
| :--- | :--- | :--- | :--- |
| `RUB-12` | `CRITICAL` | 五阶段不可跳步工作流 | 核验 [SKILL.md](../SKILL.md) 明确定义 Phase 1（变更与需求分析）至 Phase 5（环境清理与闭环签收）的输入、执行动作、输出产物与准出条件，并明确约束不可跳步执行。 |
| `RUB-13` | `CRITICAL` | 适用边界与澄清纪律 | 核验 [SKILL.md](../SKILL.md) 明确列出触发条件与非适用边界，并规定当需求、变更范围或验收基线信息不足时必须先澄清，严禁基于主观猜测编排用例。 |
| `RUB-14` | `CRITICAL` | 局部精准测试优先纪律 | 核验 [SKILL.md](../SKILL.md) 与 [test-orchestration-plan.md](../templates/test-orchestration-plan.md) 明确禁止默认执行无范围限制的全量测试扫荡，要求按变更影响面锁定最小充足局部测试集并记录作用域及不跑全量的原因。 |
| `RUB-15` | `CRITICAL` | Phase 4 修复越界回退规则 | 核验 [SKILL.md](../SKILL.md) 明确规定 Phase 4 失败修复时，一旦代码或配置修改超出原 Phase 1 识别的文件/接口/数据约束范围，必须触发回退（Phase 4 -> Phase 1/2/3 重编排），重算受影响矩阵维度与闭环链路后再局部重跑。 |
| `RUB-16` | `CRITICAL` | 严格状态枚举与真实证据 | 核验 [SKILL.md](../SKILL.md) 与 [test-case-spec.md](../templates/test-case-spec.md) 严格限定执行状态为 `PASS / FAIL / BLOCKED`，禁止脑补通过、禁止将 `BLOCKED` 标为 `PASS`，且强制记录真实执行命令/动作、观测输出与断言结论。 |
| `RUB-17` | `CRITICAL` | 强制 Teardown 与豁免签收 | 核验 [SKILL.md](../SKILL.md) 与 [teardown-and-gate-checklist.md](../templates/teardown-and-gate-checklist.md) 要求执行后清理数据/缓存/临时文件/队列/Mock/进程并核验环境干净；任何 `FAIL`、`BLOCKED` 或未完成 `TD-*` 均阻断 `GATE-*` 放行，仅在用户显式指令保留或豁免且完整记录原因、范围、批准来源与遗留风险时方可记录豁免签收。 |
| `RUB-18` | `STANDARD` | 最终闭环签收报告结构 | 核验 [SKILL.md](../SKILL.md) 明确定义 Phase 5 放行后输出的《测试编排与闭环签收报告》结构，覆盖变更汇总、局部执行结果、闭环链路结论、清理核验摘要与门禁放行结论。 |

### 维度四：场景矩阵与模板覆盖度 (Scenario Matrix & Template Coverage)

| 编号 | 严重级别 | 检查项 | 客观判定标准 (`PASS` 条件；不满足即 `FAIL`) |
| :--- | :--- | :--- | :--- |
| `RUB-19` | `CRITICAL` | 五大领域矩阵要点完整 | 核验 5 个矩阵完整覆盖：后端（状态机合法/非法跃迁、事务回滚、幂等、并发锁、熔断降级、可观测性）、前端（多态渲染、表单校验、请求竞态/防抖节流、路由守卫、刷新恢复、乐观回滚、可访问性与布局）、API（Schema 精度、状态码/错误码、越权矩阵、分页边界、幂等重放、限流兼容）、数据（Schema 兼容、约束与数值/时区精度、隔离读写、缓存/索引同步、重复/乱序/死信、隔离清理）及 E2E（5 类闭环模式与 4 类断点自检）。 |
| `RUB-20` | `CRITICAL` | 统一 ID 契约全局一致 | 核验全部矩阵、模板与示例严格统一使用 `REQ-xx`/`CHG-xx`、`SM-<LAYER>-<NN>`（`BE/FE/API/DATA/E2E`）、`LOOP-xx`/`LOOP-xx-Sn`/`LOOP-xx-En`、`TC-<LAYER>-<NNN>`、`TD-01`..`TD-NN` 与 `GATE-01`..`GATE-NN` 编号契约，无命名体系冲突。 |
| `RUB-21` | `CRITICAL` | 单层用例 `N/A` 追溯规则 | 核验 [test-case-spec.md](../templates/test-case-spec.md) 与 [business-loop-closure-matrix.md](../templates/business-loop-closure-matrix.md) 明确规定不直接参与端到端主链路的单层细节用例，`关联 LOOP 节点` 必须显式填写 `N/A（单层细节验证，须保留 REQ/CHG 映射）` 或映射至异常分支 `LOOP-xx-En`。 |
| `RUB-22` | `CRITICAL` | 非适用 `TD-*` 显式说明规则 | 核验 [teardown-and-gate-checklist.md](../templates/teardown-and-gate-checklist.md) 完整包含 `TD-01`..`TD-08` 与 `GATE-01`..`GATE-10`，且强制规定当前任务无对应资源变更的清理项必须显式填写 `N/A（说明无此资源变更的原因）`，禁止留空跳过。 |
| `RUB-23` | `STANDARD` | 编排与用例模板字段完备 | 核验 [test-orchestration-plan.md](../templates/test-orchestration-plan.md) 包含元信息、变更清单、受影响分层判定、局部边界声明与清理计划；[test-case-spec.md](../templates/test-case-spec.md) 强制包含 `Case ID`、关联 `REQ/CHG`、`SM-*`、`LOOP` 节点、分层、类别、前置条件、输入步骤、精确断言、清理动作、状态与执行证据共 12 项字段。 |

### 维度五：示例演练与业务闭环严密性 (Examples & Business Loop Closure)

| 编号 | 严重级别 | 检查项 | 客观判定标准 (`PASS` 条件；不满足即 `FAIL`) |
| :--- | :--- | :--- | :--- |
| `RUB-24` | `CRITICAL` | 三大跨领域示例覆盖 | 核验 `examples/` 完整交付 3 个不同业务与技术域示例：示例 1 覆盖后端+API+数据（[01-order-refund-backend-api-data.md](../examples/01-order-refund-backend-api-data.md)）、示例 2 覆盖前端+API+E2E（[02-rbac-approval-frontend-api-e2e.md](../examples/02-rbac-approval-frontend-api-e2e.md)）、示例 3 覆盖数据+后端+API+异步 E2E（[03-async-export-pipeline-data-loop.md](../examples/03-async-export-pipeline-data-loop.md)），均含具体变更基线、契约摘要及 `REQ-*`/`CHG-*` 清单。 |
| `RUB-25` | `CRITICAL` | 五阶段完整演练闭环 | 核验 3 个示例均按 [SKILL.md](../SKILL.md) 完整呈现 Phase 1–5 结构化产物（含局部测试作用域声明及不跑全量理由），无跳过阶段。 |
| `RUB-26` | `CRITICAL` | 用例可执行与精确断言 | 核验 3 个示例的每条 `TC-*` 用例均具备具体可运行输入数据、分步操作指令、精确字段/状态/错误码断言点，不存在笼统或抽象空话。 |
| `RUB-27` | `CRITICAL` | `[演练模拟输出]` 真实证据标注 | 核验 3 个示例在 Phase 4–5 的执行命令输出、观测结果、断言结论与签收记录均显式标注 `[演练模拟输出]` 前缀，绝不伪称实际仓库已运行过示例业务代码。 |
| `RUB-28` | `CRITICAL` | 100% 变更点零孤立映射 | 逐一核对 3 个示例中出现的全部 `REQ-*`、`CHG-*` 与命中的 `SM-*` 维度，均能在对应测试用例表与闭环矩阵中检索到具体 `TC-*` 映射，孤立未映射变更点计数为 0。 |
| `RUB-29` | `CRITICAL` | `LOOP` 链路零断点闭环 | 逐一核对 3 个示例中全部 `LOOP-*` 正向节点 `Sn` 与异常补偿分支 `En`，均映射到具体 `TC-*` 并完成输入源、状态回写、下游感知与清理 4 类断点核验，未闭合断点数为 0。 |
| `RUB-30` | `CRITICAL` | 示例 `TD-*` 清理与 `GATE-*` 闭合 | 核验 3 个示例中每条 `TC-*` 均具备具体数据隔离与 `TD-*` 清理动作，且 Phase 5 清单完整逐项填写 `TD-01`..`TD-08`（含核验动作或显式 `N/A` 原因）及 `GATE-01`..`GATE-10` 全绿放行结论。 |

### 2.1 静态扫描与双向追溯核对规程（辅助客观判定）
为避免人工核查遗漏，独立评审者执行第 2 节检查时须完成以下四项客观核对并记录结果：
1. **文件与行数盘点**：逐一统计根目录 `README.md` 与 `skills/test-closure-orchestrator/` 下全部 14 个文件的真实行数（UTF-8 读取），确认总数 = 15 且最大行数 `< 480`。
2. **相对链接边界校验**：提取 Skill 目录内全部 Markdown 相对链接，按所在目录解析目标路径并剥离 `#anchor`，核实目标文件 100% 存在且路径前缀全部位于 `skills/test-closure-orchestrator/` 内。
3. **示例 ID 集合差集与双向一致性核对**：对 3 个示例逐一提取集合 `S_req = {REQ-*, CHG-*}`、`S_loop = {LOOP-*-Sn, LOOP-*-En}` 与用例/矩阵映射集合 `S_mapped`，验证集合差集 `S_req - S_mapped` 为空且 `S_loop - S_mapped` 为空；核验 `SM-*` 维度编码集合与计数在 Phase 2/3 用例表、`表 1` 覆盖矩阵及 `GATE-02` 数值汇总中完全一致；核验每条 `TC-*` 的 `关联 LOOP 节点` 字段与 `表 2` 双向一致（标为 `N/A（单层细节验证，须保留 REQ/CHG 映射）` 的单层用例严禁被 `表 2` 引用，而 `表 2` 所引用的每条 `TC-*` 其 `关联 LOOP 节点` 字段必须显式列出对应 `LOOP-xx-*` 节点）；提取所有 `TD-01`..`TD-08` 与 `GATE-01`..`GATE-10`，确认无缺号或空值。
4. **状态枚举与模拟前缀核对**：核验示例中全部用例执行状态严格属于 `{PASS, FAIL, BLOCKED}`，且 Phase 4–5 的命令输出、观测日志与签收结论均携带 `[演练模拟输出]` 前缀。

---

## 3. 总体通过门槛与验收决策表 (Acceptance Threshold)

独立评审者完成全部 30 项核查后，必须严格依据下表计算总体结论：

| 总体决策结论 | 必须同时满足的客观量化条件 | 后续动作 |
| :--- | :--- | :--- |
| **`ACCEPT`（验收通过）** | 1. 全部 26 项 `CRITICAL` 检查项 **100% `PASS`**（0 失败）<br>2. 全部 4 项 `STANDARD` 检查项 **100% `PASS`**（0 失败）<br>3. 未闭合 `LOOP` 断点数 = `0`，孤立 `REQ`/`CHG` 数 = `0`，占位符命中数 = `0`，越界链接数 = `0` | 准予交付投入日常生产使用 |
| **`REJECT — BLOCKING`（拒绝：阻断性缺陷）** | 任意 `>= 1` 项 `CRITICAL` 检查项判定为 `FAIL`（含断点未闭合、孤立变更点、占位符未清、越界链接、假证据或缺少 Teardown） | 阻断交付；退回对应文件拥有者修复缺陷后，由独立评审者复审全部受影响项 |
| **`REJECT — STANDARD`（拒绝：规范性缺陷）** | 全部 `CRITICAL` 项均为 `PASS`，但存在 `>= 1` 项 `STANDARD` 检查项判定为 `FAIL` | 退回对应文件拥有者补齐结构/索引/报告格式细节后复核至 100% `PASS` |

### 3.1 常见一票否决（自动判定 `FAIL`）场景
出现以下任一情况，对应检查项必须直接判定为 `FAIL` 并阻断交付：
1. 任意 `SKILL.md`、`references/*`、`templates/*` 中出现对单一语言、测试框架、数据库或前端框架的强制绑定要求（触发 `RUB-08` 失败）。
2. 任意 `templates/*`、`examples/*` 或非禁止性规范正文行中检出未清理占位符或孤立省略号（触发 `RUB-10` 失败）。
3. 任意 Skill 内部文件包含指向 `skills/test-closure-orchestrator/` 外部的相对路径引用（触发 `RUB-04` 失败）。
4. 任意示例中的 `REQ-*`/`CHG-*` 未在用例与矩阵中映射 `TC-*`，或任意 `LOOP-*-Sn`/`LOOP-*-En` 步骤存在未闭合断点（触发 `RUB-28`、`RUB-29` 失败）。
5. 任意示例未在 Phase 4–5 模拟结果前标注 `[演练模拟输出]`，或缺少 `TD-*` 清理动作与 `GATE-*` 核验结论（触发 `RUB-27`、`RUB-30` 失败）。
6. 评审者自身曾参与被审文件编写，或报告中存在未附带文件路径与行号/章节证据的 `PASS` 判定（违反第 1 节独立性与证据链规程，整份评审无效）。

---

## 4. 独立评审输出报告模板 (Audit Report Format)

独立评审者在输出最终评审报告时，须严格遵循以下结构化记录格式：

```markdown
### 独立评审汇总结论
- 评审结论：ACCEPT | REJECT — BLOCKING | REJECT — STANDARD
- 评审范围：15 个核心交付文件（列出实际核验路径清单）
- CRITICAL 通过率：XX / 26；STANDARD 通过率：XX / 4
- 量化红线核验：越界链接数 = 0 | 超行文件数 = 0 | 占位符命中数 = 0 | 孤立变更点数 = 0 | 未闭环断点数 = 0

### 逐项客观评审明细
| Check ID | 级别 | 判定 (`PASS`/`FAIL`) | 证据引用（`文件路径:行号范围/章节`）与实际核验观测摘要 | 缺陷说明（仅 `FAIL` 必填） |
| :--- | :--- | :--- | :--- | :--- |
| RUB-01 | CRITICAL | PASS / FAIL | （填写实际观测到的文件清单与编码核验结果） | （无 / 填写具体缺失文件） |
| RUB-02 | CRITICAL | PASS / FAIL | （填写 `SKILL.md:L1-L10` Frontmatter 字段实测值） | （无 / 填写缺失字段） |

### 发现缺陷与返工分派清单（仅 `REJECT` 时填写）
| 缺陷编号 | 关联 Check ID | 问题文件与行号 | 客观问题描述 | 建议修复责任方 |
| :--- | :--- | :--- | :--- | :--- |
| DEF-01 | RUB-XX | `path/to/file.md:Lx-Ly` | （描述实际观测偏差与期望判定标准差距） | （M1 / M2 / M3a / M3b 原文件拥有者） |
```

---

## 5. 本 Rubric 自检声明

本评审标准自身严格遵守技术栈无关、零占位符、单文件 `< 480` 行及自包含边界约束；文件内全部相对链接均限定在 `skills/test-closure-orchestrator/` 目录内部，且全部 30 项检查条目均为可客观复现的二元判定准则。
