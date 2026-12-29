# 示例演练 02：多角色报销审批流与前端草稿/权限控制闭环（Frontend + API + E2E）

> 适用协议：[SKILL.md](../SKILL.md) | 配套模板：[编排总方案](../templates/test-orchestration-plan.md)、[用例规格](../templates/test-case-spec.md)、[闭环矩阵](../templates/business-loop-closure-matrix.md)、[清理门禁](../templates/teardown-and-gate-checklist.md)
> 声明：本文档为已完成开发任务的标准化编排演练产物，所有执行输出与核验结果均显式标注 `[演练模拟输出]`，用于示范跨端权限、草稿恢复及 Phase 4 回退重编排的规范流程。

---

## 0. 已完成任务基线与契约摘要

- **业务背景**：企业费用报销系统完成“前端草稿暂存与多端状态隔离、多级驳回重提审批流与三维接口越权防护”交付，重点解决刷新丢草稿、账号切换串缓存及低权限越级审批问题。
- **变更文件范围**：
  - `ui/views/ExpenseFormView`、`ui/views/ApprovalQueueView`、`ui/views/ExpenseDetailView`（五态渲染、表单校验、防连击锁、筛选竞态丢弃旧响应、陈旧版本提示）
  - `ui/stores/expenseDraftStore`、`ui/stores/sessionStore`、`ui/stores/approvalQueueStore`（本地草稿键 `draft:expense:{userId}` 恢复与清除；登出切号清理列表缓存）
  - `ui/router/authGuard`（未保存离开确认、权限初始化等待防闪屏、无权限路由跳转 `/403`）
  - `api/expense_handler`、`api/approval_policy`（新建/重提校验、审批动作三维越权策略、乐观版本冲突返回 `409`、列表分页钳位与卡号脱敏）
- **核心领域契约摘要**：
  - 创建/提交：`POST /api/v1/expenses`（`{title, amount, categoryCode, expenseDate, bankAccount}` -> `201` `{expenseId, status: "PENDING_L1", version: 1}`）。
  - 驳回修改重提：`PUT /api/v1/expenses/{expenseId}`（仅 `REJECTED` 态且为原发起人允许修改并重置为 `PENDING_L1`，版本号自增）。
  - 审批决策：`POST /api/v1/expenses/{expenseId}/decision`（`{action: "APPROVE" | "REJECT", comment, version}` -> `PENDING_L1` 转 `PENDING_FINANCE` 或 `REJECTED`，终审转 `APPROVED`）。
  - 分页查询：`GET /api/v1/expenses?status={status}&page=1&pageSize=20`（页码 `<1` 拒绝或钳位，`pageSize` 上限 `100`，`bankAccount` 脱敏仅显后 4 位）。

---

## Phase 1：变更与需求分析

### 1.1 任务元信息

| 字段 | 填写内容 |
| :--- | :--- |
| **任务名称** | 多角色报销审批流与前端草稿/权限控制闭环验证 |
| **编排日期** | `2026-12-29` |
| **执行人 / Agent** | `QA-Closure-Agent` |
| **关联分支 / 变更范围** | `feat/rbac-expense-approval-ui`（`ui/views/`、`ui/stores/`、`ui/router/`、`api/`） |
| **需求与验收基线** | 表单校验零误提交；刷新恢复草稿且提交后清除；切号零缓存残留；驳回重提至终审全程通畅；越权与并发陈旧版本严拦截 |
| **当前阶段状态** | `已完成第 1 轮回退重编排 -> Phase 5 闭环签收` |

### 1.2 需求与变更点清单 (`REQ-*` / `CHG-*` 映射)

| 需求 ID | 需求描述与核心验收目标 | 关联变更 ID | 变更文件 / 组件范围 | 变更类型 | 跨层影响边界说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REQ-01` | 报销表单支持五态渲染、边界校验、防连击锁、筛选竞态丢弃旧包与窄屏自适应 | `CHG-01` | `ui/views/ExpenseFormView`、`ui/views/ApprovalQueueView` | 修改 | 影响表单提交请求频率与移动端布局，依赖分页查询接口响应顺序 |
| `REQ-02` | 未提交填写支持本地草稿暂存与刷新恢复，提交成功后自动清空草稿 | `CHG-02` | `ui/stores/expenseDraftStore`、`ui/views/ExpenseFormView` | 新增 | 使用客户端本地持久化键 `draft:expense:{userId}`，需与提交成功回调联动 |
| `REQ-03` | 路由守卫拦截未保存离开与无权限深链直达，账号切换彻底清空前一账号内存与缓存 | `CHG-03` | `ui/router/authGuard`、`ui/stores/sessionStore` | 修改 | 关联角色权限初始化异步接口及全局前端状态树复位 |
| `REQ-04` | 审批接口执行未认证、水平/垂直/状态越权拦截、分页上限钳位及银行卡脱敏 | `CHG-04` | `api/expense_handler`、`api/approval_policy` | 修改 | 直接决定前端角色按钮操作后的服务端权威裁决与列表字段安全 |
| `REQ-05` | 支持“提交 -> 一级驳回 -> 修改重提 -> 终审通过”多角色流转并拦截过期版本冲突 | `CHG-05` | `ui/views/ExpenseDetailView`、`api/expense_handler` | 修改 | 跨前端详情页与后端状态版本控制，需处理多角色并发操作提示 |
| `REQ-03`（回退补充） | 修复高权限审批人登出切换普通员工后，待审队列筛选缓存仍残留上个账号筛选态的问题 | `CHG-06` | `ui/stores/approvalQueueStore`（Phase 4 缺陷修复回退新增） | 修复 | 超出原 `sessionStore` 范围，触发 `Phase 4 -> Phase 1/2/3` 重编排并复测 `TC-FE-003` |

### 1.3 受影响分层判定表

| 测试分层 | 分层编码 | 是否命中 | 判定依据（基于 `CHG-*` 影响面） | 必读参考矩阵 |
| :--- | :--- | :--- | :--- | :--- |
| **后端领域与服务层** | `BE` | `否` | 报销核心额度计算与审批状态机规则在前序迭代已完成验证且本次无代码改动，仅在 API 层调整鉴权策略与版本校验映射 | [scenario-matrix-backend.md](../references/scenario-matrix-backend.md) |
| **前端交互与状态层** | `FE` | `是` | `CHG-01`、`CHG-02`、`CHG-03`、`CHG-05`、`CHG-06` 涉及五态视图、表单校验、竞态防护、路由守卫、切号隔离及草稿持久化 | [scenario-matrix-frontend.md](../references/scenario-matrix-frontend.md) |
| **API 契约与通信层** | `API` | `是` | `CHG-04`、`CHG-05` 涉及三维越权矩阵、分页边界、版本冲突 `409` 状态码及敏感字段脱敏 | [scenario-matrix-api.md](../references/scenario-matrix-api.md) |
| **数据与存储一致性层** | `DATA` | `否` | 本次无存储表结构迁移、索引调整、服务端缓存同步或批处理逻辑变动（仅客户端本地草稿存储属于 `FE` 范围） | [scenario-matrix-data.md](../references/scenario-matrix-data.md) |
| **端到端业务闭环层** | `E2E` | `是` | 必须以真实多角色账号接力跑通“发起 -> 驳回 -> 重提 -> 终审 -> 越权与冲突闭环 -> 清理”全链路 | [scenario-matrix-e2e-loop.md](../references/scenario-matrix-e2e-loop.md) |

### 1.4 局部测试执行策略与边界声明

| 局部执行单元 | 对应分层 | 目标模块 / 文件 / 用例筛选条件 | 精确执行命令或操作入口 | 预期执行耗时 / 前提 |
| :--- | :--- | :--- | :--- | :--- |
| `LOC-01` | `FE` | `ExpenseFormView`、`ApprovalQueueView`、`authGuard`、`stores` | `ui-flow-runner --scope=expense-ui --cases=TC-FE-001,TC-FE-002,TC-FE-003` | `16 秒`；启用可控网络拦截器与虚拟时钟 |
| `LOC-02` | `API` | `/api/v1/expenses*` 鉴权、分页与版本冲突集成测试 | `local-test-runner --scope=expense-api --cases=TC-API-001,TC-API-002,TC-API-003` | `12 秒`；使用 4 个隔离角色测试令牌 |
| `LOC-03` | `E2E` | 多角色审批接力与越权/冲突闭环无头交互链路 | `ui-flow-runner --scope=expense-e2e --cases=TC-E2E-001,TC-E2E-002` | `32 秒`；启动本地前端预览 `18082` 与后端接口 `18083` |

- **不执行全量测试的边界声明**：明确排除预算池设置、考勤打卡、差旅预订与历史财报导出全量 UI/API 回归套件；依据在于 `CHG-01` 至 `CHG-06` 仅位于报销表单、审批队列及 `/api/v1/expenses*` 模块，与非报销业务路由和组件完全解耦。

### 1.5 环境前置条件与数据隔离/清理计划

| 检查维度 | 策略与具体约定 | 关联清理项 |
| :--- | :--- | :--- |
| **运行时与依赖状态** | 本地前端预览服务端口 `18082`、后端接口服务端口 `18083`；`LOC-01` 启用网络拦截桩，结束后注销 | `TD-05`, `TD-06` |
| **测试数据隔离标识** | 所有报销单标题统一携带前缀 `[SIM-EXP-]`；4 个测试角色为 `usr-emp-01`（员工）、`usr-mgr-01`（一级审批）、`usr-fin-01`（财务终审）、`usr-other-01`（跨部门无关用户） | `TD-01`, `TD-07` |
| **持久化与缓存预期影响** | E2E 测试写入 `expense_records` 与 `approval_logs`；前端写入本地持久化键 `draft:expense:*` 与列表筛选缓存 | `TD-01`, `TD-02` |
| **文件与异步消息预期影响** | 本示例报销流程仅提交结构化 JSON 表单，无附件上传、文件导出或异步队列投递 | `TD-03`, `TD-04`, `TD-08` |

---

## Phase 2 & Phase 3：细节场景拆解与可执行用例集

对照 [scenario-matrix-frontend.md](../references/scenario-matrix-frontend.md)、[scenario-matrix-api.md](../references/scenario-matrix-api.md) 与 [scenario-matrix-e2e-loop.md](../references/scenario-matrix-e2e-loop.md)，拆解 8 条可执行用例：

| Case ID | 关联 REQ/CHG | 关联场景维度 (SM-*) | 关联 LOOP 节点 | 测试分层 | 场景类别（正向/边界/异常/并发/安全） | 前置条件 | 测试输入与操作步骤 | 精确预期结果与断言点 | 数据隔离与清理动作 | 执行状态（PASS / FAIL / BLOCKED） | 实际执行命令/证据与结论 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `TC-FE-001` | `REQ-01` / `CHG-01` | `SM-FE-01`, `SM-FE-02` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `FE` | `边界` | 员工 `usr-emp-01` 打开 `/expenses/new`，网络桩分别配置加载延迟、空数据、500 错误及恢复正常 | 1. 依次触发加载态、空列表态与列表接口 500 错误态后点击重试；2. 提交全空表单、标题仅空格 `"   "`、金额 `"-10"` 与 `501` 字超长摘要；3. 修正为 `"  差旅补贴  "` 与 `"128.50"` 提交 | 加载占位可见；空态文案与错误重试按钮可用；非法提交接口请求数为 `0` 且焦点定位至首个出错输入框；合法提交前自动修剪标题首尾空格并成功发出 `1` 次请求 | 清空本地草稿键并注销网络桩（对应 `TD-02`, `TD-05`） | `PASS` | `[演练模拟输出] ui-flow-runner --scope=expense-ui --cases=TC-FE-001 返回 exit=0；五态渲染稳定，非法拦截 requestCount=0，首尾空格修剪后 payload.title="差旅补贴"` |
| `TC-FE-002` | `REQ-01` / `CHG-01` | `SM-FE-03`, `SM-FE-10` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `FE` | `并发` | 列表页 `/approvals` 注入竞态延迟：筛选 `PENDING_L1` 延迟 `800ms` 返回，筛选 `REJECTED` 延迟 `100ms` 返回；视口切换为 `375x812` 窄屏 | 1. 先点筛选 `PENDING_L1`，`50ms` 后立即切点 `REJECTED`；2. 在新建页 `300ms` 内双击提交按钮；3. 检查 `375px` 窄屏布局与表格操作按钮 | 旧请求 `800ms` 后到达被丢弃，列表最终仅显示 `REJECTED` 数据；双击提交期间按钮处于 `disabled` 状态且 `POST` 仅发出 `1` 次；`375px` 视口无水平滚动条且操作栏不遮挡末行 | 注销延迟网络桩与虚拟时钟（对应 `TD-05`） | `PASS` | `[演练模拟输出] ui-flow-runner --scope=expense-ui --cases=TC-FE-002 返回 exit=0；晚到旧包丢弃生效，连击提交 POST 次数=1，scrollWidth<=clientWidth` |
| `TC-FE-003` | `REQ-02`, `REQ-03` / `CHG-02`, `CHG-03`, `CHG-06` | `SM-FE-04`, `SM-FE-05`, `SM-FE-06` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `FE` | `安全` | 存在 `usr-mgr-01`（审批人）与 `usr-emp-01`（普通员工）；`approvalQueueStore` 含审批筛选缓存 | 1. `usr-emp-01` 填表 `"SIM-草稿"` 不提交直接刷新页面，再点击返回确认弹窗取消留页；2. `usr-mgr-01` 筛选列表并登出，立即切换 `usr-emp-01` 登录并直达 `/approvals`；3. 刷新受保护深链测试权限初始化等待 | 刷新后表单精确还原 `"SIM-草稿"`；未保存离开拦截生效；`usr-emp-01` 登录后自动跳转 `/403` 无审批缓存残留且旧草稿隔离（第 1 轮失败发现缓存残留，修复 `CHG-06` 后复测通过） | 清除 `draft:expense:*` 与 `approvalQueueStore` 状态，重置会话（对应 `TD-02`, `TD-05`, `TD-07`） | `PASS` | `[演练模拟输出] 回退复测 ui-flow-runner --scope=expense-ui --cases=TC-FE-003 返回 exit=0；草稿恢复与切号清空全部断言通过（首轮 FAIL 见第 3.3 节）` |
| `TC-API-001` | `REQ-04` / `CHG-04` | `SM-API-02`, `SM-API-03`, `SM-API-04` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `API` | `安全` | `usr-emp-01` 存在单据 `EXP-SIM-001`（`PENDING_L1`）；另备跨部门 `usr-other-01` 及无令牌请求 | 1. 无令牌调用 `GET /api/v1/expenses`；2. `usr-emp-01` 调用 `/decision` 自审自己单据；3. `usr-emp-01` 调用终审接口；4. `usr-other-01` 对 `EXP-SIM-001` 发起 `GET` 与 `PUT`（并对比随机不存在 ID） | 无令牌返回 `401`；自审与低权限越级返回 `403/ERR_APPROVAL_FORBIDDEN`；跨部门对真实与虚构 ID 均返回一致 `403/ERR_ACCESS_DENIED`；存储状态未变动 | 清理 `EXP-SIM-001` 及 3 个测试会话令牌（对应 `TD-01`, `TD-07`） | `PASS` | `[演练模拟输出] local-test-runner --scope=expense-api --cases=TC-API-001 返回 exit=0；401/403 状态码与跨部门错误结构一致性核验通过` |
| `TC-API-002` | `REQ-04` / `CHG-04` | `SM-API-05`, `SM-API-10` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `API` | `边界` | 测试集含 2 条 `[SIM-EXP-]` 报销单（`bankAccount="6222021234567890"`），另有空过滤词条件 | 1. 传入 `page=0&pageSize=20`；2. 传入 `page=1&pageSize=500`；3. 传入 `status=APPROVED&keyword=NONE_MATCH`；4. 传入非法排序字段 `sortBy=password_hash` | `page=0` 返回 `400/ERR_INVALID_PAGE`；`pageSize=500` 被钳位至 `100`；空集返回 `items:[]` 且 `total:0`；非法排序被白名单拦截；列表每行 `bankAccount` 严格脱敏为 `"****7890"` | 清理 2 条测试报销单（对应 `TD-01`） | `PASS` | `[演练模拟输出] local-test-runner --scope=expense-api --cases=TC-API-002 返回 exit=0；pageSize 钳位=100，排序白名单拦截 400，bankAccount=****7890` |
| `TC-API-003` | `REQ-05` / `CHG-05` | `SM-API-02`, `SM-API-06` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `API` | `并发` | 单据 `EXP-SIM-002` 处于 `PENDING_L1` 且 `version=1` | 1. `usr-mgr-01` 带 `version=1` 提交 `APPROVE` 使其升为 `PENDING_FINANCE` (`version=2`)；2. 另一客户端携带过期 `version=1` 再次调用 `/decision` 提交 `REJECT` | 第 1 次返回 `200`；第 2 次携带过期 `version=1` 被拦截返回 `409` 与 `ERR_VERSION_CONFLICT`，存储状态仍为 `PENDING_FINANCE` | 清理 `EXP-SIM-002` 及其审批流水（对应 `TD-01`） | `PASS` | `[演练模拟输出] local-test-runner --scope=expense-api --cases=TC-API-003 返回 exit=0；过期 version=1 返回 409/ERR_VERSION_CONFLICT，主表仍为 PENDING_FINANCE` |
| `TC-E2E-001` | `REQ-01`..`REQ-05` / `CHG-01`..`CHG-05` | `SM-E2E-04`, `SM-E2E-05`, `SM-E2E-08` | `LOOP-01-S1` 至 `LOOP-01-S5` | `E2E` | `正向` | 4 个真实角色会话隔离就绪；无头浏览器连接本地前端 `18082` 与后端 `18083` | 1. `usr-emp-01` 填写 `[SIM-EXP-]交通费` 刷新恢复草稿后提交；2. 登出换 `usr-mgr-01` 驳回并填原因 `"缺少发票"`；3. 换回 `usr-emp-01` 修改金额为 `220.00` 重提；4. 换 `usr-fin-01` 终审 `APPROVE`；5. 刷新详情页与独立 `GET` 核验终态与草稿清除并清理 | 全链路各角色仅能见权限内按钮；驳回态可见驳回意见；重提后 `version` 递增；终审后页面与 `GET` 查询均为 `APPROVED` (`220.00`)；本地草稿键已被自动删除；清理后计数为 `0` | 执行 `TD-01`, `TD-02`, `TD-06`, `TD-07` 清理归零 | `PASS` | `[演练模拟输出] ui-flow-runner --scope=expense-e2e --cases=TC-E2E-001 返回 exit=0；4 角色接力 5 节点全部收敛 APPROVED，草稿键=null，清理计数=0` |
| `TC-E2E-002` | `REQ-03`, `REQ-04`, `REQ-05` / `CHG-03`, `CHG-04`, `CHG-05` | `SM-E2E-04`, `SM-E2E-06` | `LOOP-01-E1`, `LOOP-01-E2` | `E2E` | `异常` | 存在 `usr-emp-01` 待审单 `[SIM-EXP-]住宿费` (`version=1`)；无关用户 `usr-other-01` 处于登录态 | 1. `usr-other-01` 直接浏览器访问该单据深链 `/expenses/{id}`；2. `usr-emp-01` 打开旧详情页停留在未刷新视图，期间 `usr-fin-01` 通过接口终审通过；3. `usr-emp-01` 在陈旧页面点击编辑提交 | `usr-other-01` 被拦截跳 `/403` 且接口返 `403`；陈旧页面操作触发 `409` 后界面弹窗提示状态已更新并引导刷新，刷新后准确渲染 `APPROVED` 终态且编辑按钮隐藏 | 清理 `[SIM-EXP-]住宿费` 记录、本地缓存及 3 个会话（对应 `TD-01`, `TD-02`, `TD-07`） | `PASS` | `[演练模拟输出] ui-flow-runner --scope=expense-e2e --cases=TC-E2E-002 返回 exit=0；越权深链跳 /403，陈旧冲突返 409 并刷新收敛 APPROVED` |

### 3.1 业务闭环追溯矩阵：表 1 需求与变更点覆盖表

| REQ / CHG ID | 变更与需求核心摘要 | 命中场景维度 (`SM-*`) | 映射 Case IDs (`TC-*`) | 执行状态 (`PASS` / `FAIL` / `BLOCKED`) | 覆盖状态（已闭环 / 未闭环 / 阻塞） |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REQ-01` / `CHG-01` | 五态视图、表单校验修剪、筛选竞态防连击与窄屏适配 | `SM-FE-01`, `SM-FE-02`, `SM-FE-03`, `SM-FE-10`, `SM-E2E-04`, `SM-E2E-05`, `SM-E2E-08` | `TC-FE-001`, `TC-FE-002`, `TC-E2E-001` | `PASS` | `已闭环` |
| `REQ-02` / `CHG-02` | 草稿本地暂存、刷新恢复与提交后自动清空 | `SM-FE-04`, `SM-FE-05`, `SM-FE-06`, `SM-E2E-04`, `SM-E2E-05`, `SM-E2E-08` | `TC-FE-003`, `TC-E2E-001` | `PASS` | `已闭环` |
| `REQ-03` / `CHG-03`, `CHG-06` | 未保存离开拦截、权限初始化等待与切号彻底清缓存 | `SM-FE-04`, `SM-FE-05`, `SM-FE-06`, `SM-E2E-04`, `SM-E2E-05`, `SM-E2E-06`, `SM-E2E-08` | `TC-FE-003`, `TC-E2E-001`, `TC-E2E-002` | `PASS` | `已闭环` |
| `REQ-04` / `CHG-04` | 三维越权矩阵拦截、分页边界钳位与敏感卡号脱敏 | `SM-API-02`, `SM-API-03`, `SM-API-04`, `SM-API-05`, `SM-API-10`, `SM-E2E-04`, `SM-E2E-05`, `SM-E2E-06`, `SM-E2E-08` | `TC-API-001`, `TC-API-002`, `TC-E2E-001`, `TC-E2E-002` | `PASS` | `已闭环` |
| `REQ-05` / `CHG-05` | 多角色驳回重提至终审通过与过期版本冲突拦截 | `SM-API-02`, `SM-API-06`, `SM-E2E-04`, `SM-E2E-05`, `SM-E2E-06`, `SM-E2E-08` | `TC-API-003`, `TC-E2E-001`, `TC-E2E-002` | `PASS` | `已闭环` |

### 3.2 业务闭环追溯矩阵：表 2 业务链路闭环矩阵 (`LOOP-01`)

| LOOP ID | 业务链路名称与参与角色 | 链路节点 ID | 节点动作与预期状态跃迁 | 对应 Case IDs (`TC-*`) | 断点检查结果（输入源 / 状态回写 / 下游感知 / 清理） | 闭环状态（已闭环 / 断点 / 阻塞） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `LOOP-01` | 多角色报销审批闭环（员工 / 一级审批人 / 财务终审 / 无关角色） | `LOOP-01-S1` | 员工填写报销单经页面刷新恢复草稿后提交，写入 `PENDING_L1` 并清空本地草稿 | `TC-E2E-001` | `输入源真实 UI 表单 / expense_records 回写 PENDING_L1 / 响应返回单号且草稿键已删除 / TD-01,02 已绑定` | `已闭环` |
| `LOOP-01` | 多角色报销审批闭环 | `LOOP-01-S2` | 一级审批人 `usr-mgr-01` 登录后审查并驳回至 `REJECTED`，记录驳回意见 | `TC-E2E-001` | `输入源承接 S1 单号 / 状态及意见落盘 / 员工刷新可见驳回原因 / TD-01,07 已绑定` | `已闭环` |
| `LOOP-01` | 多角色报销审批闭环 | `LOOP-01-S3` | 员工修改金额后 `PUT` 重提，单据版本号递增并重新进入待审队列 | `TC-E2E-001` | `输入源承接 S2 单号 / version 自增且金额更新 / 财务队列可见该单 / TD-01,07 已绑定` | `已闭环` |
| `LOOP-01` | 多角色报销审批闭环 | `LOOP-01-S4` | 财务终审人 `usr-fin-01` 执行 `APPROVE`，状态收敛至终态 `APPROVED` | `TC-E2E-001` | `输入源承接 S3 单号与版本 / 主表及流水落盘 APPROVED / 详情按钮变为只读 / TD-01,07 已绑定` | `已闭环` |
| `LOOP-01` | 多角色报销审批闭环 | `LOOP-01-S5` | 刷新详情页并调用独立 `GET` 核验终态与卡号脱敏，随后清理全链路测试资源 | `TC-E2E-001` | `输入源承接 S4 单号 / 独立读取与界面展示一致 / 脱敏 ****7890 / TD-01,02,06,07 归零` | `已闭环` |
| `LOOP-01` | 多角色报销审批闭环（异常分支） | `LOOP-01-E1` | 无关角色 `usr-other-01` 直达深链或越权调用读写端点被前端守卫与 API 双向拦截 | `TC-E2E-002` | `输入源真实浏览器深链 / 主存储零改动 / 界面跳 /403 且接口返 403 / TD-07 已绑定` | `已闭环` |
| `LOOP-01` | 多角色报销审批闭环（异常分支） | `LOOP-01-E2` | 审批人后台终结单据后，员工在未刷新陈旧页面提交修改触发 `409` 并刷新对齐终态 | `TC-E2E-002` | `输入源真实过期 version / 后端拒绝覆写保持 APPROVED / 前端弹窗刷新后隐藏编辑按钮 / TD-01,02,07 归零` | `已闭环` |

### 3.3 Phase 4 -> Phase 1/2/3 回退重编排记录表

| 触发轮次 | 原失败 Case ID | 扩大范围的修复变更描述 | 回退动作（补充 `CHG-*` / 重算 `SM-*` / 新增 `TC-*`） | 重跑局部用例集结果 |
| :--- | :--- | :--- | :--- | :--- |
| `第 1 轮` | `TC-FE-003` | `[演练模拟输出]` 首轮执行发现 `sessionStore` 仅清除了用户令牌，未清空 `ui/stores/approvalQueueStore` 的列表筛选缓存；修复修改了原范围外的 `ui/stores/approvalQueueStore` | 返回 Phase 1 登记 `CHG-06` -> Phase 2 扩展 `TC-FE-003` 切号队列缓存断言 -> Phase 3 更新闭环表 1 映射 -> 局部重跑 `LOC-01` 与 `LOC-03` | `8/8 PASS（复测清零）` |

---

## Phase 5：环境清理与闭环签收

### 5.1 Teardown 数据与环境清理核验清单 (`TD-01` 至 `TD-08`)

| 清理 ID | 资源类别 | 适用性判定与清理动作说明 | 清理后二次核验动作 | 清理状态 | 豁免标记 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `TD-01` | **持久化表/文档记录** | 按标题前缀 `[SIM-EXP-]` 物理删除 `approval_logs` 与 `expense_records` 测试记录 | `[演练模拟输出] 查询两表匹配 [SIM-EXP-] 的计数，返回均为 0` | `PASS` | `无` |
| `TD-02` | **缓存键与检索索引** | 清空客户端本地持久化存储中所有 `draft:expense:*` 键及内存队列缓存 | `[演练模拟输出] 重新加载 /expenses/new 无草稿弹窗，本地存储键计数为 0` | `PASS` | `无` |
| `TD-03` | **临时文件与导出产物** | `N/A（本示例仅使用 JSON 表单数据，未触发附件上传或文件导出产物）` | `[演练模拟输出] N/A（核查工作区及下载目录无测试新增文件）` | `N/A` | `无` |
| `TD-04` | **异步队列消息与死信残留** | `N/A（本示例报销审批流为同步请求响应，未涉及异步消息队列或延迟任务）` | `[演练模拟输出] N/A（未接入消息队列通道）` | `N/A` | `无` |
| `TD-05` | **Mock 替身与环境变量/配置覆写** | 注销前端网络延迟与 500 错误拦截桩，还原真实系统时钟与默认视口尺寸 | `[演练模拟输出] 检查测试桩注册表为空，时钟与视口恢复默认` | `PASS` | `无` |
| `TD-06` | **后台测试进程与端口占用** | 停止无头浏览器工作进程并关闭前端预览 `18082` 与接口服务 `18083` | `[演练模拟输出] 检查端口监听与进程表，18082 与 18083 已彻底释放` | `PASS` | `无` |
| `TD-07` | **测试账号、角色与鉴权令牌** | 吊销 4 个测试角色 `usr-emp-01`、`usr-mgr-01`、`usr-fin-01`、`usr-other-01` 的会话令牌 | `[演练模拟输出] 以原令牌调用 GET /api/v1/expenses 均返回 401` | `PASS` | `无` |
| `TD-08` | **外部沙箱与第三方回调状态** | `N/A（本示例无第三方外部沙箱或外部回调挂钩）` | `[演练模拟输出] N/A（无外部沙箱依赖）` | `N/A` | `无` |

### 5.2 闭环签收门禁清单 (`GATE-01` 至 `GATE-10`)

| 门禁 ID | 门禁检查维度 | 客观判定标准 | 核验状态 | 核验证据摘要 |
| :--- | :--- | :--- | :--- | :--- |
| `GATE-01` | **变更与需求全量映射** | 含回退新增 `CHG-06` 在内全部映射完毕 | `PASS` | `[演练模拟输出] REQ-01..05 与 CHG-01..06 全部在表 1 完成映射` |
| `GATE-02` | **分层场景矩阵覆盖** | 命中分层 (`FE`/`API`/`E2E`) 维度覆盖完整 | `PASS` | `[演练模拟输出] 覆盖 17 项 SM-* 维度，含竞态、权限、脱敏与状态延续` |
| `GATE-03` | **业务闭环零断点** | `LOOP-01` 全部节点 (`S1..S5`, `E1..E2`) 无断点 | `PASS` | `[演练模拟输出] 7 个节点全部绑定 TC-*，四类断点检查全通过` |
| `GATE-04` | **局部测试纪律合规** | 仅运行 `LOC-01..03`，未触发全量回归 | `PASS` | `[演练模拟输出] 已排除预算、考勤、差旅及报表全量套件` |
| `GATE-05` | **关联用例全量通过** | 复测后全部 8 条 `TC-*` 均为 `PASS` | `PASS` | `[演练模拟输出] 8 PASS / 0 FAIL / 0 BLOCKED` |
| `GATE-06` | **`BLOCKED` 用例清零** | 无 `BLOCKED` 用例或未授权放行 | `PASS` | `[演练模拟输出] BLOCKED 计数为 0` |
| `GATE-07` | **真实执行证据完备** | 每条用例均含执行命令、观测与断言结论 | `PASS` | `[演练模拟输出] 8 条用例均附模拟命令输出及具体界面/状态码断言` |
| `GATE-08` | **修复回退重编排闭环** | 超范围修复 `CHG-06` 已严格回退重编排并复测 | `PASS` | `[演练模拟输出] 第 3.3 节完整记录第 1 轮回退轨迹，复测全 PASS` |
| `GATE-09` | **Teardown 环境恢复干净** | `TD-01..08` 均为 `PASS` 或合法 `N/A` | `PASS` | `[演练模拟输出] 5 项 PASS，TD-03/04/08 合法 N/A` |
| `GATE-10` | **闭环签收报告就绪** | 已输出完整豁免登记与 5 节签收报告 | `PASS` | `[演练模拟输出] 已附第 5.3 节与第 5.4 节闭环签收报告` |

### 5.3 用户豁免签收记录与最终签收结论

| 豁免项 ID | 豁免原因与保留数据明细 | 影响范围评估 | 批准方与用户指令来源 | 遗留风险与后续处置期限 |
| :--- | :--- | :--- | :--- | :--- |
| `无豁免项（全部清理与门禁均按标准 100% PASS 执行）` | `无` | `无` | `无` | `无` |

- **综合门禁判定**：`通过放行 (APPROVED)` | **签收人**：`QA-Closure-Agent` | **签收时间**：`2026-12-29 17:15`

### 5.4 《测试编排与闭环签收报告》摘要
1. **变更与需求映射摘要**：覆盖 `REQ-01..05` 与 `CHG-01..06`（`FE`/`API`/`E2E` 命中，`BE`/`DATA` 不涉及）。
2. **局部测试范围与边界说明**：仅执行 `LOC-01..03`（8 条精准用例），明确排除预算、考勤、差旅及财报全量套件。
3. **用例执行与闭环核验统计**：`8 PASS / 0 FAIL / 0 BLOCKED`（第 1 轮 `TC-FE-003` 触发回退补充 `CHG-06` 后局部复测全绿），`LOOP-01` 7 个节点全部闭环。
4. **环境清理核验结论**：`TD-01,02,05,06,07` 全部清理归零 `PASS`，`TD-03,04,08` 合法标注 `N/A`。
5. **门禁放行状态与豁免登记**：`GATE-01..10` 全部 `PASS`，无用户豁免项，判定 `通过放行 (APPROVED)`。
