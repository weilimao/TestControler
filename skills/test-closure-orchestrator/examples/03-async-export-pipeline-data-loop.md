# 示例演练 03：大批量数据异步导出与任务生命周期管线闭环（Data + Backend + API + Async E2E）

> 适用协议：[SKILL.md](../SKILL.md) | 配套模板：[编排总方案](../templates/test-orchestration-plan.md)、[用例规格](../templates/test-case-spec.md)、[闭环矩阵](../templates/business-loop-closure-matrix.md)、[清理门禁](../templates/teardown-and-gate-checklist.md)
> 声明：本文档为已完成开发任务的标准化编排演练产物，所有执行输出与核验结果均显式标注 `[演练模拟输出]`，用于示范异步最终一致、毒丸死信恢复及全生命周期文件清理规范。

---

## 0. 已完成任务基线与契约摘要

- **业务背景**：业务审计平台新增“百万级账务流水异步导出与生命周期管理”管线，支持同条件任务去重、消息队列分片流式生成、毒丸重试进死信隔离、用户中途取消回收分片、跨租户下载鉴权脱敏及过期文件定期清理。
- **变更文件范围**：
  - `api/export_handler`、`api/export_auth`（任务创建去重、进度查询、取消接口及带签名令牌文件下载与路径校验）
  - `worker/export_consumer`、`domain/export_state_machine`（队列消费、分批游标扫描、分片写入 `.part` 转正式 `.csv`、取消信号中断）
  - `worker/export_retry_policy`（消费幂等版本锁、最大 3 次指数重试、毒丸记录转入死信队列 `export.task.dlq` 与安全错误摘要）
  - `migrations/021_export_tasks`、`job/export_gc`（`export_tasks` 迁移、导出列敏感脱敏、定时过期文件垃圾回收游标）
- **核心领域契约摘要**：
  - 创建任务：`POST /api/v1/exports`（`{exportType, filters:{startAt, endAt, status}, format:"CSV"}` -> `202` `{taskId, status:"QUEUED"}`；同租户同操作人同指纹存在进行中任务时返回 `200` 复用原 `taskId`）。
  - 查询进度：`GET /api/v1/exports/{taskId}`（返回 `status: "QUEUED"|"PROCESSING"|"COMPLETED"|"FAILED"|"CANCELLED"`, `processedRows`, `totalRows`, `downloadToken`, `errorSummary`）。
  - 下载与取消：`GET /api/v1/exports/{taskId}/download?token={downloadToken}`（返回带 `Content-Disposition` 文件流，越权/路径遍历拦截）、`POST /api/v1/exports/{taskId}/cancel`（状态转 `CANCELLED` 并删除临时分片）。

---

## Phase 1：变更与需求分析

### 1.1 任务元信息

| 字段 | 填写内容 |
| :--- | :--- |
| **任务名称** | 大批量数据异步导出与任务生命周期管线闭环验证 |
| **编排日期** | `2026-12-29` |
| **执行人 / Agent** | `QA-Closure-Agent` |
| **关联分支 / 变更范围** | `feat/async-export-pipeline`（`api/`、`worker/`、`domain/`、`migrations/`、`job/`） |
| **需求与验收基线** | 同条件创建不重复建单；分片游标不漏扫；乱序/重复消费幂等；毒丸进死信且可恢复；取消与 GC 彻底回收产物；下载越权与敏感泄露为零 |
| **当前阶段状态** | `Phase 1 已准出 -> 已完成 Phase 5 闭环签收` |

### 1.2 需求与变更点清单 (`REQ-*` / `CHG-*` 映射)

| 需求 ID | 需求描述与核心验收目标 | 关联变更 ID | 变更文件 / 组件范围 | 变更类型 | 跨层影响边界说明 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REQ-01` | 提供导出受理、同条件指纹去重、状态轮询、中途取消及跨租户下载鉴权与敏感字段脱敏 | `CHG-01` | `api/export_handler`、`api/export_auth` | 新增 | 关联去重缓存键 `export:dedup:*`、文件存储路径校验及导出字段脱敏规则 |
| `REQ-02` | 异步消费分批游标防漏扫，流式写入 `.part` 临时分片并原子重命名，支持取消即时中断回收 | `CHG-02` | `worker/export_consumer`、`domain/export_state_machine` | 新增 | 连接 `export.task.queue`、`export_source_records` 与临时存储目录 `/sandbox-exports/` |
| `REQ-03` | 重复与乱序消费幂等防护，单任务异常最多重试 3 次后转入死信队列并生成脱敏错误摘要 | `CHG-03` | `worker/export_retry_policy` | 新增 | 依赖 `export_tasks.version` 乐观锁及死信通道 `export.task.dlq` |
| `REQ-04` | 完成表结构迁移历史兼容、定点数与四字节字符导出保真及过期导出文件分批清理任务 | `CHG-04` | `migrations/021_export_tasks`、`job/export_gc` | 新增 | 操作持久化存储与文件目录，需校验 GC 分批游标不遗漏边界过期文件 |

### 1.3 受影响分层判定表

| 测试分层 | 分层编码 | 是否命中 | 判定依据（基于 `CHG-*` 影响面） | 必读参考矩阵 |
| :--- | :--- | :--- | :--- | :--- |
| **后端领域与服务层** | `BE` | `是` | `CHG-02`、`CHG-03` 涉及导出状态机、异步作业分批游标、重试上限、死信转移与脱敏错误映射 | [scenario-matrix-backend.md](../references/scenario-matrix-backend.md) |
| **前端交互与状态层** | `FE` | `否` | 本次开发任务仅交付后台导出管线、API 端点及定时回收任务，未改动前端下载中心界面代码 | [scenario-matrix-frontend.md](../references/scenario-matrix-frontend.md) |
| **API 契约与通信层** | `API` | `是` | `CHG-01` 新增创建、查询、取消与下载 4 个端点，涉及去重幂等、跨租户越权、路径遍历及导出脱敏 | [scenario-matrix-api.md](../references/scenario-matrix-api.md) |
| **数据与存储一致性层** | `DATA` | `是` | `CHG-03`、`CHG-04` 涉及迁移兼容、定点数与 Emoji 保真、重复/乱序消费及 GC 分批游标与物理清理 | [scenario-matrix-data.md](../references/scenario-matrix-data.md) |
| **端到端业务闭环层** | `E2E` | `是` | 必须验证“受理 `202` -> 入队消费合盘 -> 轮询下载核验”、“中途取消回收分片”与“死信修复重放”异步闭环 | [scenario-matrix-e2e-loop.md](../references/scenario-matrix-e2e-loop.md) |

### 1.4 局部测试执行策略与边界声明

| 局部执行单元 | 对应分层 | 目标模块 / 文件 / 用例筛选条件 | 精确执行命令或操作入口 | 预期执行耗时 / 前提 |
| :--- | :--- | :--- | :--- | :--- |
| `LOC-01` | `API` | `/api/v1/exports*` 创建去重、权限隔离与安全下载验证 | `local-test-runner --scope=export-api --cases=TC-API-001,TC-API-002` | `10 秒`；使用租户 A/B 隔离凭证 |
| `LOC-02` | `BE` | `export_consumer`、`export_state_machine`、`export_retry_policy` | `local-test-runner --scope=export-worker --cases=TC-BE-001,TC-BE-002` | `14 秒`；批大小临时设为 `10`，内存队列替身 |
| `LOC-03` | `DATA` | `021_export_tasks` 迁移、乱序消费与 `export_gc` 分批清理 | `local-test-runner --scope=export-data --cases=TC-DATA-001,TC-DATA-002` | `16 秒`；沙箱存储与目录 `/sandbox-exports/SIM-EXP-*` |
| `LOC-04` | `E2E` | 异步导出正向闭环、中途取消与死信重放全链路集合 | `local-test-runner --scope=export-e2e --cases=TC-E2E-001,TC-E2E-002,TC-E2E-003` | `35 秒`；拉起局部接口 `18084` 与后台消费进程 |

- **不执行全量测试的边界声明**：明确排除实时大屏统计、会计总账结转与全量历史数据离线归档回归套件；依据在于 `CHG-01` 至 `CHG-04` 仅新增只读导出流水管线与独立 `export_tasks` 表，不写入任何在线账务流水表。

### 1.5 环境前置条件与数据隔离/清理计划

| 检查维度 | 策略与具体约定 | 关联清理项 |
| :--- | :--- | :--- |
| **运行时与依赖状态** | 拉起局部接口进程 `18084` 与局部异步消费者 `export-worker-sim`，注入可控毒丸故障开关与分片延迟开关 | `TD-05`, `TD-06` |
| **测试数据隔离标识** | 所有源数据记录与任务前缀统一为 `SIM-EXP-`，测试租户为 `tnt-sim-a` 与 `tnt-sim-b`，导出目录为 `/sandbox-exports/tnt-sim-*/` | `TD-01`, `TD-03`, `TD-07` |
| **持久化与缓存预期影响** | 测试写入 `export_tasks`、`export_source_records` 及去重缓存键 `export:dedup:tnt-sim-*` | `TD-01`, `TD-02` |
| **文件与异步消息预期影响** | 产生 `.part` 分片与 `.csv` 导出产物，向 `export.task.queue` 与 `export.task.dlq` 投递测试消息；无外部三方沙箱调用 | `TD-03`, `TD-04`, `TD-08` |

---

## Phase 2 & Phase 3：细节场景拆解与可执行用例集

对照 [scenario-matrix-api.md](../references/scenario-matrix-api.md)、[scenario-matrix-backend.md](../references/scenario-matrix-backend.md)、[scenario-matrix-data.md](../references/scenario-matrix-data.md) 与 [scenario-matrix-e2e-loop.md](../references/scenario-matrix-e2e-loop.md)，拆解 9 条可执行用例：

| Case ID | 关联 REQ/CHG | 关联场景维度 (SM-*) | 关联 LOOP 节点 | 测试分层 | 场景类别（正向/边界/异常/并发/安全） | 前置条件 | 测试输入与操作步骤 | 精确预期结果与断言点 | 数据隔离与清理动作 | 执行状态（PASS / FAIL / BLOCKED） | 实际执行命令/证据与结论 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `TC-API-001` | `REQ-01` / `CHG-01` | `SM-API-01`, `SM-API-02`, `SM-API-06` | `LOOP-01-S1` | `API` | `并发` | 租户 `tnt-sim-a` 用户 `usr-exp-a` 持有合法凭证；去重缓存为空 | 1. 连续两次带同一筛选条件 `{startAt:"2026-12-01T00:00:00Z",endAt:"2026-12-28T23:59:59Z",status:"PAID"}` 调用 `POST /api/v1/exports`；2. 立即调用 `GET /api/v1/exports/{taskId}` | 第 1 次返回 `202` 与非空 `taskId`、`status="QUEUED"`；第 2 次返回 `200` 复用同一 `taskId`；`export_tasks` 行数为 `1`；紧邻 `GET` 返回合法排队态而非 `404` | 清理 `export_tasks`、缓存键 `export:dedup:tnt-sim-a:*` 与入队消息（对应 `TD-01`, `TD-02`, `TD-04`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-api --cases=TC-API-001 返回 exit=0；首次 202、二次 200 同 taskId，表记录=1，GET 连通正常` |
| `TC-API-002` | `REQ-01` / `CHG-01` | `SM-API-04`, `SM-API-10` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `API` | `安全` | 存在 `tnt-sim-a` 已完成任务 `EXP-SIM-002`（含手机号 `13800138000` 与导出文件）；备跨租户用户 `usr-exp-b` | 1. `usr-exp-b` 分别请求 `EXP-SIM-002` 与虚构 ID `EXP-NONE-999` 的下载端点；2. `usr-exp-a` 带 `../secret.txt` 路径注入尝试下载；3. `usr-exp-a` 正常下载核查文件内容 | `usr-exp-b` 对真实与虚构 ID 返回完全一致的 `403/ERR_TASK_ACCESS_DENIED`；路径遍历被入口拦截返回 `400`；合法下载响应含 `Content-Disposition` 且 CSV 内手机号脱敏为 `138****8000` | 删除 `EXP-SIM-002` 导出文件、数据库行与租户令牌（对应 `TD-01`, `TD-03`, `TD-07`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-api --cases=TC-API-002 返回 exit=0；跨租户响应一致 403，路径遍历拦截 400，CSV 脱敏 138****8000` |
| `TC-BE-001` | `REQ-02` / `CHG-02` | `SM-BE-02`, `SM-BE-07` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `BE` | `边界` | 源表存在 `23` 条 `tnt-sim-a` 流水；批处理分页大小配置为 `10`（非整除边界）；任务 `EXP-SIM-003` 为 `QUEUED` | 1. 触发 `export_consumer` 消费 `EXP-SIM-003`；2. 尝试对已完成的 `EXP-SIM-003` 再次触发状态转为 `CANCELLED` | 3 批分片（`10+10+3`）共导出精确 `23` 条数据行与 `1` 条表头行，无遗漏最后 `3` 条、无重复行；状态从 `QUEUED -> PROCESSING -> COMPLETED`；终态转 `CANCELLED` 被状态机拦截 | 清理 `23` 条源样本、`EXP-SIM-003` 及对应 `.csv` 产物（对应 `TD-01`, `TD-03`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-worker --cases=TC-BE-001 返回 exit=0；CSV 数据行=23 零重复，终态逆转拦截码=ERR_EXPORT_TERMINAL_STATE` |
| `TC-BE-002` | `REQ-03` / `CHG-03` | `SM-BE-06`, `SM-BE-07`, `SM-BE-09` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `BE` | `异常` | 任务 `EXP-SIM-004` 源数据第 5 行注入不可编码毒丸记录；配置最大重试次数为 `3` | 注入消费者处理失败并驱动重试策略连续执行直至耗尽上限，检查任务表、死信队列及 `errorSummary` | 精确重试 `3` 次后停止，消息完整转移至 `export.task.dlq` 附原始载荷与失败原因；任务收敛 `FAILED` 且不留 `.part` 残留；`errorSummary` 为脱敏业务提示，不含宿主机路径与堆栈 | 清空 `export.task.dlq`、清理 `EXP-SIM-004` 与故障开关（对应 `TD-01`, `TD-03`, `TD-04`, `TD-05`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-worker --cases=TC-BE-002 返回 exit=0；retry_count=3 后入死信，.part=0，errorSummary 无路径堆栈` |
| `TC-DATA-001` | `REQ-03` / `CHG-03` | `SM-DATA-03`, `SM-DATA-07` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `DATA` | `并发` | 源数据含金额 `99999.99` 与四字节 Emoji 备注 `"🎉对账"`；任务 `EXP-SIM-005` 已处于 `COMPLETED` (`version=4`) | 1. 向队列依次投递 `version=2` 乱序旧事件与重复 `COMPLETED` 事件；2. 核查持久化状态与 CSV 输出编码及金额精度 | 乱序 `version=2` 与重复事件均被乐观锁幂等丢弃，`export_tasks` 仍保持 `COMPLETED` (`version=4`)；CSV 回读金额精确 `"99999.99"` 且 Emoji `"🎉对账"` 无乱码 | 清理 `EXP-SIM-005` 记录、队列消息与 CSV 文件（对应 `TD-01`, `TD-03`, `TD-04`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-data --cases=TC-DATA-001 返回 exit=0；乱序旧事件被忽略，version=4 不变，金额与 Emoji 往返一致` |
| `TC-DATA-002` | `REQ-04` / `CHG-04` | `SM-DATA-01`, `SM-DATA-10` | `N/A（单层细节验证，须保留 REQ/CHG 映射）` | `DATA` | `边界` | 沙箱库含 3 条旧迁移历史任务行；另构造 `13` 条已过期任务（GC 批大小 `5`）与 `2` 条未过期任务及对应磁盘文件 | 1. 执行 `021_export_tasks` 迁移与回滚重迁验证；2. 运行 `job/export_gc` 过期清理定时任务 | 旧任务默认填充安全过期时间无报错；GC 任务按游标分 3 批将 `13` 条过期文件与记录物理删除，最后 `3` 条边界过期记录零漏删，且 `2` 条未过期产物完好保留 | 清理剩余 `2` 条未过期测试任务及历史样本（对应 `TD-01`, `TD-03`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-data --cases=TC-DATA-002 返回 exit=0；迁移回滚无损，GC 精确删除 13 条过期产物且保留 2 条有效产物` |
| `TC-E2E-001` | `REQ-01`..`REQ-04` / `CHG-01`..`CHG-04` | `SM-E2E-03`, `SM-E2E-08` | `LOOP-01-S1` 至 `LOOP-01-S4` | `E2E` | `正向` | `tnt-sim-a` 预置 `15` 条合法源流水；局部服务 `18084` 与消费进程 `export-worker-sim` 运行中 | 1. `POST /api/v1/exports` 创建任务获 `202`；2. 消费进程拉取分片生成 `.part` 并合盘为 `.csv`；3. 轮询 `GET /exports/{taskId}` 至 `COMPLETED`；4. 调用 `/download` 下载文件核对行数与金额和；5. 执行全链路 `TD-*` 清理 | 轮询感知 `processedRows=15/15` 与 `COMPLETED`；下载文件含 15 条精确脱敏数据且无残留 `.part` 文件；清理后数据库、缓存、队列与目录全部归零 | 执行 `TD-01` 至 `TD-07` 清理归零 | `PASS` | `[演练模拟输出] local-test-runner --scope=export-e2e --cases=TC-E2E-001 返回 exit=0；异步终态 COMPLETED，下载 15 行金额与源表 100% 匹配，清理归零` |
| `TC-E2E-002` | `REQ-01`, `REQ-02` / `CHG-01`, `CHG-02` | `SM-E2E-02`, `SM-E2E-05` | `LOOP-01-E1` | `E2E` | `异常` | `tnt-sim-a` 预置 `20` 条源流水，对消费者注入每片 `500ms` 处理延迟以模拟处理中窗口 | 1. 创建导出任务并确认进入 `PROCESSING` 且磁盘已生成 `.part`；2. 调用 `POST /cancel`；3. 模拟客户端断开重连后再调用 `GET` 查询并重发同条件 `POST /exports` | 消费者检测到 `CANCELLED` 标记立即中止并删除 `.part` 临时分片；重连查询准确感知 `CANCELLED` 终态；再次提交同条件允许创建新 `taskId` 不被旧去重缓存阻塞 | 清理取消任务记录、去重缓存、队列与延迟开关（对应 `TD-01`, `TD-02`, `TD-03`, `TD-04`, `TD-05`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-e2e --cases=TC-E2E-002 返回 exit=0；状态收敛 CANCELLED，.part 临时分片=0，重发建单 202 成功` |
| `TC-E2E-003` | `REQ-03` / `CHG-03` | `SM-E2E-03`, `SM-E2E-07` | `LOOP-01-E2` | `E2E` | `异常` | `tnt-sim-a` 源数据第 1 条注入可修复编码异常字段，消费者处于正常运行状态 | 1. 创建任务触发 3 次消费重试耗尽并转入 `export.task.dlq`，查询状态为 `FAILED`；2. 修复源数据异常字段后将死信消息重放至主队列；3. 再次轮询查询状态并下载产物 | 故障期间状态稳定呈现 `FAILED` 且不产生坏文件；重放恢复后任务推进至 `COMPLETED` 且成功下载完整无损 CSV 文件 | 清理测试源数据、任务记录、死信与导出文件（对应 `TD-01`, `TD-02`, `TD-03`, `TD-04`） | `PASS` | `[演练模拟输出] local-test-runner --scope=export-e2e --cases=TC-E2E-003 返回 exit=0；先入死信呈 FAILED，修复重放后收敛 COMPLETED 且下载校验通过` |

### 3.1 业务闭环追溯矩阵：表 1 需求与变更点覆盖表

| REQ / CHG ID | 变更与需求核心摘要 | 命中场景维度 (`SM-*`) | 映射 Case IDs (`TC-*`) | 执行状态 (`PASS` / `FAIL` / `BLOCKED`) | 覆盖状态（已闭环 / 未闭环 / 阻塞） |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `REQ-01` / `CHG-01` | 异步创建受理、同指纹去重、取消接口及跨租户下载安全脱敏 | `SM-API-01`, `SM-API-02`, `SM-API-04`, `SM-API-06`, `SM-API-10`, `SM-E2E-02`, `SM-E2E-03`, `SM-E2E-05`, `SM-E2E-08` | `TC-API-001`, `TC-API-002`, `TC-E2E-001`, `TC-E2E-002` | `PASS` | `已闭环` |
| `REQ-02` / `CHG-02` | 异步分片消费游标防漏、流式写入合盘及中途取消分片回收 | `SM-BE-02`, `SM-BE-07`, `SM-E2E-02`, `SM-E2E-03`, `SM-E2E-05`, `SM-E2E-08` | `TC-BE-001`, `TC-E2E-001`, `TC-E2E-002` | `PASS` | `已闭环` |
| `REQ-03` / `CHG-03` | 重试上限进死信、错误脱敏、重复/乱序幂等及死信修复重放 | `SM-BE-06`, `SM-BE-07`, `SM-BE-09`, `SM-DATA-03`, `SM-DATA-07`, `SM-E2E-03`, `SM-E2E-07`, `SM-E2E-08` | `TC-BE-002`, `TC-DATA-001`, `TC-E2E-001`, `TC-E2E-003` | `PASS` | `已闭环` |
| `REQ-04` / `CHG-04` | 表结构迁移历史兼容、过期导出文件 GC 分批游标及物理归零 | `SM-DATA-01`, `SM-DATA-10`, `SM-E2E-03`, `SM-E2E-08` | `TC-DATA-002`, `TC-E2E-001` | `PASS` | `已闭环` |

### 3.2 业务闭环追溯矩阵：表 2 业务链路闭环矩阵 (`LOOP-01`)

| LOOP ID | 业务链路名称与参与角色 | 链路节点 ID | 节点动作与预期状态跃迁 | 对应 Case IDs (`TC-*`) | 断点检查结果（输入源 / 状态回写 / 下游感知 / 清理） | 闭环状态（已闭环 / 断点 / 阻塞） |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `LOOP-01` | 异步导出管线闭环（租户用户 / API 网关 / 消费 Worker / 文件存储） | `LOOP-01-S1` | 用户发起 `POST /exports` 校验权限与去重指纹，写入 `QUEUED` 并投递 `export.task.queue` | `TC-API-001`, `TC-E2E-001` | `输入源真实 HTTP 请求 / 任务表与去重缓存回写 / 响应返回 202 taskId / TD-01,02,04 已绑定` | `已闭环` |
| `LOOP-01` | 异步导出管线闭环 | `LOOP-01-S2` | `export_consumer` 拉取任务转 `PROCESSING`，分批扫描源表流式写入 `.part` 临时文件 | `TC-E2E-001` | `输入源承接队列 S1 消息 / 进度行与 .part 落盘 / 轮询接口可见 processedRows / TD-01,03,04 已绑定` | `已闭环` |
| `LOOP-01` | 异步导出管线闭环 | `LOOP-01-S3` | 全部分片完成后原子合盘为脱敏 `.csv`，删除 `.part`，状态推进至 `COMPLETED` 并签发下载令牌 | `TC-E2E-001` | `输入源承接 S2 分片 / 主表状态与文件路径回写 / 轮询 GET 感知 COMPLETED / TD-01,03 已绑定` | `已闭环` |
| `LOOP-01` | 异步导出管线闭环 | `LOOP-01-S4` | 用户通过带鉴权下载端点拉取文件核验内容指纹与脱敏，随后执行全链路清理与进程回收 | `TC-E2E-001` | `输入源承接 S3 下载令牌 / 字节流校验精确无误 / 客户端成功下载 / TD-01..07 归零` | `已闭环` |
| `LOOP-01` | 异步导出管线闭环（异常分支） | `LOOP-01-E1` | 处理中用户调用 `/cancel` 并重连查询，消费立即中断、`.part` 回收，状态收口 `CANCELLED` 且解除去重锁 | `TC-E2E-002` | `输入源真实取消端点 / CANCELLED 回写且去重键失效 / 重连查询与重发 202 通畅 / TD-01..05 归零` | `已闭环` |
| `LOOP-01` | 异步导出管线闭环（异常分支） | `LOOP-01-E2` | 源数据毒丸触发 3 次重试进 `export.task.dlq` 呈现 `FAILED`，修复后重放死信恢复收敛至 `COMPLETED` | `TC-E2E-003` | `输入源真实毒丸与死信重放 / FAILED 到 COMPLETED 完整回写 / 终态可正常下载 / TD-01..04 归零` | `已闭环` |

### 3.3 Phase 4 -> Phase 1/2/3 回退重编排记录表

| 触发轮次 | 原失败 Case ID | 扩大范围的修复变更描述 | 回退动作（补充 `CHG-*` / 重算 `SM-*` / 新增 `TC-*`） | 重跑局部用例集结果 |
| :--- | :--- | :--- | :--- | :--- |
| `无回退触发` | `N/A` | `9 条用例首轮局部执行即全部 PASS，无超出原文件与契约边界的修复变更` | `N/A` | `9/9 PASS` |

---

## Phase 5：环境清理与闭环签收

### 5.1 Teardown 数据与环境清理核验清单 (`TD-01` 至 `TD-08`)

| 清理 ID | 资源类别 | 适用性判定与清理动作说明 | 清理后二次核验动作 | 清理状态 | 豁免标记 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `TD-01` | **持久化表/文档记录** | 按前缀 `SIM-EXP-` 与租户 `tnt-sim-*` 物理删除 `export_tasks` 与 `export_source_records` 测试行 | `[演练模拟输出] 查询两表带前缀计数，返回均严格为 0` | `PASS` | `无` |
| `TD-02` | **缓存键与检索索引** | 删除分布式缓存中所有匹配 `export:dedup:tnt-sim-*` 的任务去重键 | `[演练模拟输出] 缓存键模式探测返回 0 keys` | `PASS` | `无` |
| `TD-03` | **临时文件与导出产物** | 清空 `/sandbox-exports/tnt-sim-a/` 与 `/sandbox-exports/tnt-sim-b/` 下所有 `.part` 与 `.csv` 文件及下载临时副本 | `[演练模拟输出] 列举沙箱导出目录与本地下载目录，文件总数均为 0` | `PASS` | `无` |
| `TD-04` | **异步队列消息与死信残留** | 排空 `export.task.queue` 与 `export.task.dlq` 中携带 `tnt-sim-` 的残留与死信消息 | `[演练模拟输出] 查询主队列与死信队列积压计数均为 0` | `PASS` | `无` |
| `TD-05` | **Mock 替身与环境变量/配置覆写** | 复位消费者分片延迟开关、批大小覆写 `10` 及毒丸故障注入开关 | `[演练模拟输出] 读取运行配置快照，CHUNK_DELAY_MS=0 且 CHUNK_SIZE 已恢复默认` | `PASS` | `无` |
| `TD-06` | **后台测试进程与端口占用** | 停止局部接口服务 `18084` 与后台消费测试进程 `export-worker-sim` | `[演练模拟输出] 检查系统进程与端口表，18084 与消费进程已全部退出` | `PASS` | `无` |
| `TD-07` | **测试账号、角色与鉴权令牌** | 吊销 `usr-exp-a` 与 `usr-exp-b` 测试令牌并移除沙箱租户测试授权记录 | `[演练模拟输出] 以原令牌请求 GET /api/v1/exports/EXP-SIM-002 返回 401` | `PASS` | `无` |
| `TD-08` | **外部沙箱与第三方回调状态** | `N/A（本异步导出管线仅使用内部存储与内部队列，未接入第三方外部沙箱或回调）` | `[演练模拟输出] N/A（无外部沙箱或回调状态）` | `N/A` | `无` |

### 5.2 闭环签收门禁清单 (`GATE-01` 至 `GATE-10`)

| 门禁 ID | 门禁检查维度 | 客观判定标准 | 核验状态 | 核验证据摘要 |
| :--- | :--- | :--- | :--- | :--- |
| `GATE-01` | **变更与需求全量映射** | Phase 1 全部 `REQ-*` 与 `CHG-*` 已映射 | `PASS` | `[演练模拟输出] REQ-01..04 与 CHG-01..04 共 4 组 100% 映射` |
| `GATE-02` | **分层场景矩阵覆盖** | 命中分层 (`API`/`BE`/`DATA`/`E2E`) 维度覆盖完整 | `PASS` | `[演练模拟输出] 覆盖 18 项 SM-* 维度，含并发去重、分片游标、乱序死信与 GC` |
| `GATE-03` | **业务闭环零断点** | `LOOP-01` 全部节点 (`S1..S4`, `E1..E2`) 无断点 | `PASS` | `[演练模拟输出] 6 个链路节点全部绑定 TC-*，四类断点检查全通过` |
| `GATE-04` | **局部测试纪律合规** | 仅运行 `LOC-01..04`，未运行无关全量套件 | `PASS` | `[演练模拟输出] 边界声明已排除大屏、总账与全量历史归档套件` |
| `GATE-05` | **关联用例全量通过** | 9 条 `TC-*` 状态全部为 `PASS` | `PASS` | `[演练模拟输出] 9 PASS / 0 FAIL / 0 BLOCKED` |
| `GATE-06` | **`BLOCKED` 用例清零** | 不存在 `BLOCKED` 混充 `PASS` | `PASS` | `[演练模拟输出] BLOCKED 计数为 0` |
| `GATE-07` | **真实执行证据完备** | 每条用例均含执行命令、观测与断言结论 | `PASS` | `[演练模拟输出] 9 条用例均附模拟命令输出及具体文件/状态断言` |
| `GATE-08` | **修复回退重编排闭环** | 无超范围修复变更或已完成回退复测 | `PASS` | `[演练模拟输出] 首轮通过，未触发回退重编排` |
| `GATE-09` | **Teardown 环境恢复干净** | `TD-01..08` 均为 `PASS` 或合法 `N/A` | `PASS` | `[演练模拟输出] 7 项 PASS，TD-08 合法 N/A` |
| `GATE-10` | **闭环签收报告就绪** | 已输出豁免登记与 5 节闭环签收报告 | `PASS` | `[演练模拟输出] 已附第 5.3 节与第 5.4 节签收报告` |

### 5.3 用户豁免签收记录与最终签收结论

| 豁免项 ID | 豁免原因与保留数据明细 | 影响范围评估 | 批准方与用户指令来源 | 遗留风险与后续处置期限 |
| :--- | :--- | :--- | :--- | :--- |
| `无豁免项（全部清理与门禁均按标准 100% PASS 执行）` | `无` | `无` | `无` | `无` |

- **综合门禁判定**：`通过放行 (APPROVED)` | **签收人**：`QA-Closure-Agent` | **签收时间**：`2026-12-29 18:00`

### 5.4 《测试编排与闭环签收报告》摘要
1. **变更与需求映射摘要**：覆盖 `REQ-01..04` 与 `CHG-01..04`（`API`/`BE`/`DATA`/`E2E` 命中，`FE` 不涉及）。
2. **局部测试范围与边界说明**：仅执行 `LOC-01..04`（9 条精准用例），明确排除大屏、总账与全量历史归档套件。
3. **用例执行与闭环核验统计**：`9 PASS / 0 FAIL / 0 BLOCKED`，`LOOP-01` 的 4 个正向节点与 2 个异常节点（取消回收、死信重放）全部闭环，无回退重编排。
4. **环境清理核验结论**：`TD-01..07` 全部清理归零 `PASS`，`TD-08` 合法标注 `N/A`。
5. **门禁放行状态与豁免登记**：`GATE-01..10` 全部 `PASS`，无用户豁免项，判定 `通过放行 (APPROVED)`。
