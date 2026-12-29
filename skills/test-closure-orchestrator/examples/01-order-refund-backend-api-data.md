# 示例演练 01：电商订单部分退款与原路退回闭环（Backend + API + Data）

> 适用协议：[SKILL.md](../SKILL.md) | 配套模板：[编排总方案](../templates/test-orchestration-plan.md)、[用例规格](../templates/test-case-spec.md)、[闭环矩阵](../templates/business-loop-closure-matrix.md)、[清理门禁](../templates/teardown-and-gate-checklist.md)
> 声明：本文档为已完成开发任务的标准化编排演练产物，所有执行输出与核验结果均显式标注 `[演练模拟输出]`，用于示范证据记录规范与闭环严密性，不代表当前空白仓库中存在真实运行代码。

---

## 0. 已完成任务基线与契约摘要

- **业务背景**：电商交易系统新增“按订单明细多次部分退款与支付通道原路退回”能力，要求金额分摊尾差零误差、并发申请严格守恒、通道超时/失败可自动释放冻结额度，且全程持久化可追溯。
- **变更文件范围**：
  - `domain/refund_calculator`（按明细比例分摊优惠后可退金额及末项尾差吸收算法）
  - `domain/refund_state_machine`（状态跃迁校验：`REFUND_PENDING -> REFUND_PROCESSING -> REFUND_SUCCEEDED | REFUND_FAILED`）
  - `service/refund_service`（申请冻结额度、并发乐观锁更新、幂等键防重）
  - `api/refund_handler`、`api/refund_schema`（申请退款、详情查询、支付回调接口及权限校验）
  - `gateway/payment_refund_adapter`、`callback/refund_callback_handler`（原路退回请求超时策略、失败释放冻结额度补偿）
  - `migrations/014_refund_partial`、`repository/refund_repo`（`orders` 新增 `frozen_refund_amount` 与 `version`；`refund_records` 新增唯一约束 `uk_order_idempotency`）
- **核心领域契约摘要**：
  - 申请端点：`POST /api/v1/orders/{orderId}/refunds`（请求头 `Authorization`、`Idempotency-Key`；请求体 `items[{orderItemId, quantity, refundAmount}]`、`reasonCode`；成功返回 `201` 与 `{refundId, status, appliedAmount, remainingRefundableAmount}`）。
  - 查询端点：`GET /api/v1/orders/{orderId}/refunds/{refundId}`（返回 `200` 与脱敏后的通道流水号、明细、状态及更新时间）。
  - 回调端点：`POST /api/v1/callbacks/payment-refund`（签名验签后更新为 `REFUND_SUCCEEDED` 或触发补偿释放转为 `REFUND_FAILED`）。

---

## Phase 1：变更与需求分析

### 1.1 任务元信息

| 字段 | 填写内容 |
| :--- | :--- |
| **任务名称** | 电商订单多次部分退款与原路退回状态机闭环验证 |
| **编排日期** | `2026-12-29` |
| **执行人 / Agent** | `QA-Closure-Agent` |
| **关联分支 / 变更范围** | `feat/partial-refund-state-machine`（`domain/`、`service/`、`api/`、`gateway/`、`callback/`、`migrations/`、`repository/`） |
| **需求与验收基线** | 订单支持分次部分退款且总退款不超实付额；并发与重放不超退；通道失败释放冻结额；历史订单迁移无损 |
| **当前阶段状态** | `Phase 1 已准出 -> 已完成 Phase 5 闭环签收` |

### 1.2 需求与变更点清单 (`REQ-*` / `CHG-*` 映射)

| 需求 ID | 需求描述与核心验收目标 | 关联变更 ID | 变更文件 / 组件范围 | 变更类型 | 跨层影响边界说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REQ-01` | 支持按订单明细多次部分退款，不可整除优惠按末项吸收尾差且累计不超实付金额 | `CHG-01` | `domain/refund_calculator`、`service/refund_service` | 新增 | 影响 `refund_items` 明细落盘精度与接口返回 `appliedAmount` |
| `REQ-02` | 严格管控退款状态跃迁并拦截并发抢退超额与幂等重放 | `CHG-02` | `domain/refund_state_machine`、`service/refund_service` | 修改 | 依赖 `orders.version` 乐观锁及 `refund:idem:*` 缓存键同步失效 |
| `REQ-03` | 对外暴露退款申请与详情查询端点，校验参数精度、同键异载荷冲突与归属权越权 | `CHG-03` | `api/refund_handler`、`api/refund_schema` | 新增 | 消费 `service/refund_service` 领域异常并映射语义化协议状态码 |
| `REQ-04` | 原路退回通道超时挂起与失败回调释放冻结额度并支持重复回调幂等收敛 | `CHG-04` | `gateway/payment_refund_adapter`、`callback/refund_callback_handler` | 新增 | 联动 `refund.compensation.queue` 补偿消息与外部支付沙箱替身 |
| `REQ-05` | 订单表增加 `frozen_refund_amount` 与 `uk_order_idempotency` 唯一约束并记录脱敏审计流水 | `CHG-05` | `migrations/014_refund_partial`、`repository/refund_repo` | 修改 | 必须兼容存量历史订单非空默认值并保证主子表事务原子性 |

### 1.3 受影响分层判定表

| 测试分层 | 分层编码 | 是否命中 | 判定依据（基于 `CHG-*` 影响面） | 必读参考矩阵 |
| :--- | :--- | :--- | :--- | :--- |
| **后端领域与服务层** | `BE` | `是` | `CHG-01`、`CHG-02`、`CHG-04` 涉及金额计算尾差、状态机跃迁、并发乐观锁、超时降级与审计日志 | [scenario-matrix-backend.md](../references/scenario-matrix-backend.md) |
| **前端交互与状态层** | `FE` | `否` | 本次交付仅包含服务端领域逻辑、API 端点与持久化迁移脚本，未修改任何前端页面、路由或客户端状态代码 | [scenario-matrix-frontend.md](../references/scenario-matrix-frontend.md) |
| **API 契约与通信层** | `API` | `是` | `CHG-03`、`CHG-04` 新增退款申请、查询与回调接口，涉及字段精度、水平越权、幂等键与错误码映射 | [scenario-matrix-api.md](../references/scenario-matrix-api.md) |
| **数据与存储一致性层** | `DATA` | `是` | `CHG-05`、`CHG-02` 涉及存量数据迁移、定点数精度、唯一约束、缓存失效与事务回滚 | [scenario-matrix-data.md](../references/scenario-matrix-data.md) |
| **端到端业务闭环层** | `E2E` | `是` | 需贯通“申请冻结 -> 通道受理 -> 成功/失败回调收敛 -> 二次查询核验 -> 环境清理”完整链路 | [scenario-matrix-e2e-loop.md](../references/scenario-matrix-e2e-loop.md) |

### 1.4 局部测试执行策略与边界声明

| 局部执行单元 | 对应分层 | 目标模块 / 文件 / 用例筛选条件 | 精确执行命令或操作入口 | 预期执行耗时 / 前提 |
| :--- | :--- | :--- | :--- | :--- |
| `LOC-01` | `BE` | `domain/refund_*`、`service/refund_service` 单元测试集合 | `local-test-runner --scope=refund-domain --cases=TC-BE-001,TC-BE-002,TC-BE-003` | `12 秒`；使用内存事务与支付通道桩点 |
| `LOC-02` | `DATA` | `migrations/014_refund_partial` 与 `repository/refund_repo` 沙箱实例 | `local-test-runner --scope=refund-data --cases=TC-DATA-001,TC-DATA-002` | `18 秒`；独立沙箱存储前缀 `SIM-REF-` |
| `LOC-03` | `API` | `/api/v1/orders/*/refunds*` 与回调端点契约集成集合 | `local-test-runner --scope=refund-api --cases=TC-API-001,TC-API-002,TC-API-003` | `15 秒`；启动局部接口实例与测试凭据 |
| `LOC-04` | `E2E` | 部分退款成功主链路与失败补偿链路端到端集合 | `local-test-runner --scope=refund-e2e --cases=TC-E2E-001,TC-E2E-002` | `25 秒`；串联接口、服务、存储与支付沙箱替身 |

- **不执行全量测试的边界声明**：明确排除商品检索、促销券发放、物流履约与报表离线汇总全量回归套件；依据在于 `CHG-01` 至 `CHG-05` 仅修改 `refund_*` 及 `orders` 的退款冻结列，未触碰下单、促销及履约模块。若修复扩散至下单链路，立即按 [SKILL.md](../SKILL.md) 触发回退重编排。

### 1.5 环境前置条件与数据隔离/清理计划

| 检查维度 | 策略与具体约定 | 关联清理项 |
| :--- | :--- | :--- |
| **运行时与依赖状态** | 启用局部测试服务端进程端口 `18081`，支付通道适配器指向本地沙箱替身 `pay-sandbox-stub` | `TD-05`, `TD-06`, `TD-08` |
| **测试数据隔离标识** | 所有订单号统一使用前缀 `ORD-SIM-REF-`，幂等键使用 `IDEM-SIM-REF-`，用户使用 `usr-sim-a` 与 `usr-sim-b` | `TD-01`, `TD-07` |
| **持久化与缓存预期影响** | 测试写入 `orders`、`order_items`、`refund_records`、`refund_items`、`refund_audit_logs` 及缓存键 `refund:idem:ORD-SIM-REF-*` | `TD-01`, `TD-02` |
| **文件与异步消息预期影响** | 补偿测试向 `refund.compensation.queue` 投递补偿重试消息；本任务不产生导出文件或临时磁盘附件 | `TD-03`, `TD-04` |

---

## Phase 2 & Phase 3：细节场景拆解与可执行用例集

对照 [scenario-matrix-backend.md](../references/scenario-matrix-backend.md)、[scenario-matrix-api.md](../references/scenario-matrix-api.md)、[scenario-matrix-data.md](../references/scenario-matrix-data.md) 与 [scenario-matrix-e2e-loop.md](../references/scenario-matrix-e2e-loop.md)，拆解 10 条可执行用例：

| Case ID | 关联 REQ/CHG | 关联场景维度 (SM-*) | 关联 LOOP 节点 | 测试分层 | 场景类别（正向/边界/异常/并发/安全） | 前置条件 | 测试输入与操作步骤 | 精确预期结果与断言点 | 数据隔离与清理动作 | 执行状态（PASS / FAIL / BLOCKED） | 实际执行命令/证据与结论 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `TC-BE-001` | `REQ-01` / `CHG-01` | `SM-BE-01` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `BE` | `边界` | 订单 `ORD-SIM-REF-001` 实付 `100.00`，含 3 件同款单价 `40.00` 且均摊优惠 `20.00` | 1. 调用计算器分 2 次各退 `1` 件，第 3 次退末件；2. 再传入超剩余可退额 `0.01` | 第 1、2 次分别计算可退 `33.33`、`33.33`，第 3 次吸收尾差为 `33.34`，累计精确等于 `100.00`；超额请求抛出 `ERR_REFUND_EXCEEDS_BALANCE` | 单测结束回滚内存事务，无落盘残留（对应 `TD-01`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-domain --cases=TC-BE-001 返回 exit=0；3 次分摊和=100.00，超额拦截码=ERR_REFUND_EXCEEDS_BALANCE` |
| `TC-BE-002` | `REQ-02` / `CHG-02` | `SM-BE-02`, `SM-BE-10` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `BE` | `异常` | 存在退款单 `REF-SIM-002` 状态为终态 `REFUND_SUCCEEDED`，银行卡掩码字段配置开启 | 1. 尝试调用状态机将 `REF-SIM-002` 改为 `REFUND_PROCESSING`；2. 检查审计流水记录 | 状态机拒绝跃迁并抛出 `ERR_INVALID_REFUND_STATE`；持久化状态仍为 `REFUND_SUCCEEDED`；审计表写入拒迁日志且原卡号仅保留后 4 位掩码 | 事务回滚清理 `REF-SIM-002` 及其审计测试行（对应 `TD-01`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-domain --cases=TC-BE-002 返回 exit=0；状态维持 REFUND_SUCCEEDED，审计日志卡号掩码 ****8812 校验通过` |
| `TC-BE-003` | `REQ-02` / `CHG-02` | `SM-BE-05` | `LOOP-01-S2` | `BE` | `并发` | 订单 `ORD-SIM-REF-003` 可退余额 `50.00`，`version=1` | 使用 2 个并发工作线程带不同幂等键同时申请退款 `30.00` 与 `30.00` | 仅 1 笔成功推进至 `REFUND_PROCESSING` 且 `orders.version` 升为 `2`、`frozen_refund_amount=30.00`；另 1 笔返回 `ERR_REFUND_CONCURRENT_CONFLICT`；总冻结不超 `50.00` | 清理 `ORD-SIM-REF-003` 及关联 `refund_records` 与 `refund:idem:*`（对应 `TD-01`, `TD-02`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-domain --cases=TC-BE-003 返回 exit=0；并发 2 线程 1 成功 1 冲突，frozen_refund_amount=30.00` |
| `TC-API-001` | `REQ-03` / `CHG-03` | `SM-API-01`, `SM-API-02` | `LOOP-01-S1` | `API` | `正向` | 用户 `usr-sim-a` 持有合法令牌；订单 `ORD-SIM-REF-004` 实付 `89.99`，状态 `PAID` | `POST /api/v1/orders/ORD-SIM-REF-004/refunds` 带 `Idempotency-Key: IDEM-SIM-REF-101` 与 `{items:[{orderItemId:"ITM-1",quantity:1,refundAmount:"19.99"}],reasonCode:"BUYER_CANCEL"}`；随后调用 `GET` 查询该退款单 | `POST` 返回 `201`，`appliedAmount="19.99"`、`remainingRefundableAmount="70.00"`、`status="REFUND_PROCESSING"`；紧邻 `GET` 返回 `200` 且字段与精度一致 | 清理 `ORD-SIM-REF-004` 退款记录及缓存键（对应 `TD-01`, `TD-02`, `TD-07`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-api --cases=TC-API-001 返回 exit=0；POST 201 appliedAmount=19.99，GET 200 状态一致性核验通过` |
| `TC-API-002` | `REQ-03` / `CHG-03` | `SM-API-04`, `SM-API-10` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `API` | `安全` | 订单 `ORD-SIM-REF-005` 归属 `usr-sim-a`；当前持有同租户普通用户 `usr-sim-b` 令牌 | 使用 `usr-sim-b` 令牌分别调用 `POST /refunds` 与 `GET /refunds/{refundId}` 访问 `ORD-SIM-REF-005` | 两个端点均返回 `403` 与错误码 `ERR_FORBIDDEN_ORDER_ACCESS`；响应体不含内部堆栈、数据库表名及通道密钥；`refund_records` 新增数为 `0` | 注销临时测试令牌，清理预置订单 `ORD-SIM-REF-005`（对应 `TD-01`, `TD-07`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-api --cases=TC-API-002 返回 exit=0；POST 与 GET 均返回 403/ERR_FORBIDDEN_ORDER_ACCESS，负向泄露扫描通过` |
| `TC-API-003` | `REQ-02`, `REQ-03` / `CHG-02`, `CHG-03` | `SM-API-06`, `SM-BE-04` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `API` | `并发` | 订单 `ORD-SIM-REF-006` 实付 `100.00` | 1. 带 `IDEM-SIM-REF-103` 申请 `20.00`；2. 同键同载荷重放一次；3. 同键改金额 `25.00` 再次发送 | 第 1 次返回 `201` 创建 `REF-SIM-103`；第 2 次返回同一 `refundId` 且 `refund_records` 计数仍为 `1`；第 3 次返回 `409` 与 `ERR_IDEMPOTENCY_CONFLICT` | 删除 `ORD-SIM-REF-006` 记录与 `refund:idem:ORD-SIM-REF-006:*`（对应 `TD-01`, `TD-02`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-api --cases=TC-API-003 返回 exit=0；同载荷重放返回同 ID，异载荷返回 409/ERR_IDEMPOTENCY_CONFLICT` |
| `TC-DATA-001` | `REQ-05` / `CHG-05` | `SM-DATA-01`, `SM-DATA-03` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `DATA` | `边界` | 沙箱库含 5 条旧版结构历史订单及 1 条含四字节 Emoji 备注与 `0.01` 金额的边界样本 | 执行 `014_refund_partial` 正向迁移 -> 读取历史订单并写入 `0.01` 退款与 Emoji 原因 -> 执行回滚脚本后再正向恢复 | 正向迁移后历史订单 `frozen_refund_amount=0.00`、`version=1` 无报错；`0.01` 与 Emoji 读写无截断乱码；回滚与重迁无丢失 | 重置沙箱迁移表与测试前缀数据（对应 `TD-01`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-data --cases=TC-DATA-001 返回 exit=0；5 条历史订单兼容性校验通过，0.01 精度与 Emoji 往返一致` |
| `TC-DATA-002` | `REQ-02`, `REQ-05` / `CHG-02`, `CHG-05` | `SM-DATA-02`, `SM-DATA-05` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `DATA` | `异常` | 沙箱库存在 `ORD-SIM-REF-007` 且已有 `IDEM-SIM-REF-107` 退款记录及对应缓存键 | 1. 绕过缓存直接向 `refund_records` 插入同 `(order_id, idempotency_key)` 重复行；2. 合法更新状态后查缓存 | 存储层直接抛出唯一键 `uk_order_idempotency` 冲突异常；状态更新后缓存失效，二次读取直达新态 | 删除测试记录及缓存键并核验计数归零（对应 `TD-01`, `TD-02`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-data --cases=TC-DATA-002 返回 exit=0；唯一约束冲突被精确拦截，更新后缓存失效二次读匹配` |
| `TC-E2E-001` | `REQ-01`..`REQ-05` / `CHG-01`..`CHG-05` | `SM-E2E-01`, `SM-E2E-08` | `LOOP-01-S1` 至 `LOOP-01-S4` | `E2E` | `正向` | 订单 `ORD-SIM-REF-008` 实付 `120.00`，支付沙箱配置正常受理回调成功 | 1. `POST /refunds` 申请退 `40.00`；2. 核验 `orders.frozen_refund_amount=40.00`；3. 触发沙箱成功回调 `SUCCEEDED`；4. 独立 `GET` 查询订单与退款单；5. 执行 `TD-*` 清理 | 申请后状态 `REFUND_PROCESSING`；回调后状态收敛 `REFUND_SUCCEEDED`、`refunded_amount=40.00`、`frozen_refund_amount=0.00`；二次 `GET` 查询一致；清理后计数归零 | 执行 `TD-01`, `TD-02`, `TD-07`, `TD-08` 清理归零 | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-e2e --cases=TC-E2E-001 返回 exit=0；全链路 4 步状态收敛 REFUND_SUCCEEDED，清理计数=0` |
| `TC-E2E-002` | `REQ-04` / `CHG-04` | `SM-BE-03`, `SM-BE-06`, `SM-E2E-02`, `SM-E2E-07` | `LOOP-01-E1`, `LOOP-01-E2` | `E2E` | `异常` | 订单 `ORD-SIM-REF-009` 实付 `60.00`；支付沙箱注入首次请求超时，随后投递失败回调 `FAILED` | 1. `POST /refunds` 退 `60.00` 触发通道超时；2. 确认未盲重试且单据停留在 `REFUND_PROCESSING`；3. 投递 `FAILED` 回调后重放同一 `FAILED` 回调；4. 恢复通道正常后用新幂等键重申 `60.00` | 首次超时不产生二次通道调用；失败回调后释放 `frozen_refund_amount=0.00` 且状态收敛 `REFUND_FAILED`；重放失败回调幂等跳过；恢复后新申请成功退 `60.00` | 清理 `ORD-SIM-REF-009`、队列 `refund.compensation.queue`、沙箱故障开关（对应 `TD-01`, `TD-02`, `TD-04`, `TD-05`, `TD-08`） | `PASS` | `[演练模拟输出] local-test-runner --scope=refund-e2e --cases=TC-E2E-002 返回 exit=0；超时不盲重发、失败释放冻结额、重放幂等且恢复后退款成功` |

### 3.1 业务闭环追溯矩阵：表 1 需求与变更点覆盖表

| REQ / CHG ID | 变更与需求核心摘要 | 命中场景维度 (`SM-*`) | 映射 Case IDs (`TC-*`) | 执行状态 (`PASS` / `FAIL` / `BLOCKED`) | 覆盖状态（已闭环 / 未闭环 / 阻塞） |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REQ-01` / `CHG-01` | 多次部分退款明细计算与末项尾差收口 | `SM-BE-01`, `SM-E2E-01`, `SM-E2E-08` | `TC-BE-001`, `TC-E2E-001` | `PASS` | `已闭环` |
| `REQ-02` / `CHG-02` | 状态机跃迁拦截、并发乐观锁守恒与幂等重放 | `SM-BE-02`, `SM-BE-04`, `SM-BE-05`, `SM-BE-10`, `SM-API-06`, `SM-DATA-02`, `SM-DATA-05`, `SM-E2E-01`, `SM-E2E-08` | `TC-BE-002`, `TC-BE-003`, `TC-API-003`, `TC-DATA-002`, `TC-E2E-001` | `PASS` | `已闭环` |
| `REQ-03` / `CHG-03` | 申请/查询 API 契约、精确小数、越权隔离与脱敏 | `SM-API-01`, `SM-API-02`, `SM-API-04`, `SM-API-06`, `SM-API-10`, `SM-BE-04`, `SM-E2E-01`, `SM-E2E-08` | `TC-API-001`, `TC-API-002`, `TC-API-003`, `TC-E2E-001` | `PASS` | `已闭环` |
| `REQ-04` / `CHG-04` | 支付通道超时不盲重试、失败补偿释放与回调幂等 | `SM-BE-03`, `SM-BE-06`, `SM-E2E-01`, `SM-E2E-02`, `SM-E2E-07`, `SM-E2E-08` | `TC-E2E-001`, `TC-E2E-002` | `PASS` | `已闭环` |
| `REQ-05` / `CHG-05` | 表结构迁移兼容性、定点数编码与唯一约束落盘 | `SM-DATA-01`, `SM-DATA-02`, `SM-DATA-03`, `SM-DATA-05`, `SM-E2E-01`, `SM-E2E-08` | `TC-DATA-001`, `TC-DATA-002`, `TC-E2E-001` | `PASS` | `已闭环` |

### 3.2 业务闭环追溯矩阵：表 2 业务链路闭环矩阵 (`LOOP-01`)

| LOOP ID | 业务链路名称与参与角色 | 链路节点 ID | 节点动作与预期状态跃迁 | 对应 Case IDs (`TC-*`) | 断点检查结果（输入源 / 状态回写 / 下游感知 / 清理） | 闭环状态（已闭环 / 断点 / 阻塞） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `LOOP-01` | 部分退款与原路退回闭环（买家 / 交易系统 / 支付通道） | `LOOP-01-S1` | 买家通过 `POST /refunds` 提交明细并校验幂等与余额，冻结额度并写入 `REFUND_PROCESSING` | `TC-API-001`, `TC-E2E-001` | `输入源真实 HTTP 契约 / orders 与 refund_records 已回写 / 响应返回剩余额度 / TD-01,02 已绑定` | `已闭环` |
| `LOOP-01` | 部分退款与原路退回闭环 | `LOOP-01-S2` | 领域服务校验状态机与乐观锁版本号，同步失效缓存并向支付通道发起原路退回受理 | `TC-BE-003`, `TC-E2E-001` | `输入源承接 S1 单号 / 版本号与缓存已同步 / 沙箱通道已受理 / TD-02,08 已绑定` | `已闭环` |
| `LOOP-01` | 部分退款与原路退回闭环 | `LOOP-01-S3` | 支付通道异步回调 `SUCCEEDED`，退款单转 `REFUND_SUCCEEDED`，冻结转实退且写审计流水 | `TC-E2E-001` | `输入源承接 S2 通道流水 / 主子表及审计流水已回写 / 回调返回 ack:true / TD-01,08 已绑定` | `已闭环` |
| `LOOP-01` | 部分退款与原路退回闭环 | `LOOP-01-S4` | 买家发起独立 `GET` 查询确认终态与可退余额同步更新，并执行全链路资源归零清理 | `TC-E2E-001` | `输入源承接 S3 终态单号 / 缓存失效直读主态 / 下游查询接口准确感知 / TD-01,02,07,08 归零` | `已闭环` |
| `LOOP-01` | 部分退款与原路退回闭环（异常分支） | `LOOP-01-E1` | 通道调用超时不盲目重发非幂等写请求，保持 `REFUND_PROCESSING` 等待对账或回调 | `TC-E2E-002` | `输入源真实超时注入 / 状态挂起无脏写 / 调用方获知受理待查态 / TD-05 已绑定` | `已闭环` |
| `LOOP-01` | 部分退款与原路退回闭环（异常分支） | `LOOP-01-E2` | 接收 `FAILED` 回调后释放 `frozen_refund_amount`、收敛 `REFUND_FAILED`、重复回调幂等并允许恢复再退 | `TC-E2E-002` | `输入源承接 E1 挂起单号 / 冻结额归零回写 / 下游可重新发起退款并成功 / TD-01,04,05,08 归零` | `已闭环` |

### 3.3 Phase 4 -> Phase 1/2/3 回退重编排记录表

| 触发轮次 | 原失败 Case ID | 扩大范围的修复变更描述 | 回退动作（补充 `CHG-*` / 重算 `SM-*` / 新增 `TC-*`） | 重跑局部用例集结果 |
| :--- | :--- | :--- | :--- | :--- |
| `无回退触发` | `N/A` | `10 条用例首轮局部执行即全部 PASS，无超出 Phase 1 文件与契约范围的修复变更` | `N/A` | `10/10 PASS` |

---

## Phase 5：环境清理与闭环签收

### 5.1 Teardown 数据与环境清理核验清单 (`TD-01` 至 `TD-08`)

| 清理 ID | 资源类别 | 适用性判定与清理动作说明 | 清理后二次核验动作 | 清理状态 | 豁免标记 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `TD-01` | **持久化表/文档记录** | 按前缀 `ORD-SIM-REF-` 逆序物理删除 `refund_audit_logs`、`refund_items`、`refund_records`、`order_items`、`orders` 测试行 | `[演练模拟输出] 对上述 5 张表按前缀执行只读计数查询，返回行数均严格为 0` | `PASS` | `无` |
| `TD-02` | **缓存键与检索索引** | 清除分布式缓存中全部匹配 `refund:idem:ORD-SIM-REF-*` 的幂等键与订单状态缓存键 | `[演练模拟输出] 执行缓存模式扫描与存在性探测，返回空集合 (0 keys)` | `PASS` | `无` |
| `TD-03` | **临时文件与导出产物** | `N/A（本任务仅涉及后端接口与存储记录，未生成临时文件或导出产物）` | `[演练模拟输出] N/A（核查局部测试工作目录无任何新建文件）` | `N/A` | `无` |
| `TD-04` | **异步队列消息与死信残留** | 清空 `refund.compensation.queue` 及对应死信中携带 `ORD-SIM-REF-` 的补偿测试消息 | `[演练模拟输出] 查询补偿队列与死信队列积压深度均为 0` | `PASS` | `无` |
| `TD-05` | **Mock 替身与环境变量/配置覆写** | 复位 `pay-sandbox-stub` 超时注入开关与临时沙箱路由环境变量 | `[演练模拟输出] 读取运行配置快照，TIMEOUT_INJECT_MS 已恢复默认 0` | `PASS` | `无` |
| `TD-06` | **后台测试进程与端口占用** | 停止局部测试期间拉起的 `18081` 测试服务进程与沙箱桩监听进程 | `[演练模拟输出] 核查系统进程与端口监听表，18081 已释放无残留` | `PASS` | `无` |
| `TD-07` | **测试账号、角色与鉴权令牌** | 吊销 `usr-sim-a` 与 `usr-sim-b` 的临时测试令牌并清除测试用户记录 | `[演练模拟输出] 使用旧令牌调用 GET /refunds 返回 401，账户记录数为 0` | `PASS` | `无` |
| `TD-08` | **外部沙箱与第三方回调状态** | 重置 `pay-sandbox-stub` 内缓存的模拟支付流水与待回调列表 | `[演练模拟输出] 查询沙箱内部流水账本计数为 0` | `PASS` | `无` |

### 5.2 闭环签收门禁清单 (`GATE-01` 至 `GATE-10`)

| 门禁 ID | 门禁检查维度 | 客观判定标准 | 核验状态 | 核验证据摘要 |
| :--- | :--- | :--- | :--- | :--- |
| `GATE-01` | **变更与需求全量映射** | Phase 1 全部 `REQ-*` 与 `CHG-*` 均已登记映射 | `PASS` | `[演练模拟输出] REQ-01..05 与 CHG-01..05 共 5 组 100% 映射` |
| `GATE-02` | **分层场景矩阵覆盖** | 命中分层 (`BE`/`API`/`DATA`/`E2E`) 高风险维度已覆盖 | `PASS` | `[演练模拟输出] 覆盖 20 项 SM-* 维度，正反边界配对齐全` |
| `GATE-03` | **业务闭环零断点** | `LOOP-01` 全部节点 (`S1..S4`, `E1..E2`) 无断点 | `PASS` | `[演练模拟输出] 6 个链路节点全部绑定 TC-* 且四类断点检查通过` |
| `GATE-04` | **局部测试纪律合规** | 仅运行 `LOC-01..04`，未执行无关全量回归 | `PASS` | `[演练模拟输出] 边界声明已排除下单/促销/履约全量套件` |
| `GATE-05` | **关联用例全量通过** | 10 条 `TC-*` 状态全部为 `PASS` | `PASS` | `[演练模拟输出] 10 PASS / 0 FAIL / 0 BLOCKED` |
| `GATE-06` | **`BLOCKED` 用例清零** | 无以 `BLOCKED` 混充 `PASS` 情况 | `PASS` | `[演练模拟输出] BLOCKED 计数为 0` |
| `GATE-07` | **真实执行证据完备** | 每条用例均附命令、输出及断言比对结果 | `PASS` | `[演练模拟输出] 10 条用例均已标注模拟执行命令与具体字段断言结论` |
| `GATE-08` | **修复回退重编排闭环** | 无超范围变更或已完成重编排复测 | `PASS` | `[演练模拟输出] 首轮通过，未触发超范围修复回退` |
| `GATE-09` | **Teardown 环境恢复干净** | `TD-01..08` 均为 `PASS` 或合法 `N/A` | `PASS` | `[演练模拟输出] 7 项 PASS，TD-03 合法 N/A` |
| `GATE-10` | **闭环签收报告就绪** | 已按 5 节结构生成签收报告与豁免记录 | `PASS` | `[演练模拟输出] 已附第 5.3 节豁免记录及第 5.4 节签收报告` |

### 5.3 用户豁免签收记录与最终签收结论

| 豁免项 ID | 豁免原因与保留数据明细 | 影响范围评估 | 批准方与用户指令来源 | 遗留风险与后续处置期限 |
| :--- | :--- | :--- | :--- | :--- |
| `无豁免项（全部清理与门禁均按标准 100% PASS 执行）` | `无` | `无` | `无` | `无` |

- **综合门禁判定**：`通过放行 (APPROVED)` | **签收人**：`QA-Closure-Agent` | **签收时间**：`2026-12-29 16:30`

### 5.4 《测试编排与闭环签收报告》摘要
1. **变更与需求映射摘要**：覆盖 `REQ-01..05` 与 `CHG-01..05`（`BE`/`API`/`DATA`/`E2E` 命中，`FE` 不涉及）。
2. **局部测试范围与边界说明**：仅执行 `LOC-01..04`（10 条精准用例），明确排除无关促销、物流与离线数仓全量测试。
3. **用例执行与闭环核验统计**：`10 PASS / 0 FAIL / 0 BLOCKED`，`LOOP-01` 的 4 个正向节点与 2 个补偿节点全部闭环，无回退重编排。
4. **环境清理核验结论**：`TD-01,02,04,05,06,07,08` 全部清理归零 `PASS`，`TD-03` 合法标注 `N/A`。
5. **门禁放行状态与豁免登记**：`GATE-01..10` 全部 `PASS`，无用户豁免项，判定 `通过放行 (APPROVED)`。
