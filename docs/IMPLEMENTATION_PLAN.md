# Test Closure Orchestrator CLI 引擎 (`tco`) 实施方案

> 版本：`v0.1.0` | 状态：Wave 1 架构与契约基线已定稿 | 适用环境：Python `>= 3.11`（实测 `3.13.12`）、Windows PowerShell 5.1 / 类 Unix、**零第三方运行时依赖（纯标准库）**

---

## 1. 目标与核心约束

`tco` 将 [skills/test-closure-orchestrator/SKILL.md](../skills/test-closure-orchestrator/SKILL.md) 定义的五阶段测试编排与业务闭环协议，转化为可直接由 AI 编码 Agent 与工程师调用的**可执行、技术栈无关、可审计**命令行引擎。

1. **零第三方依赖**：运行时仅使用 Python 标准库（`argparse`、`dataclasses`、`enum`、`json`、`pathlib`、`re`、`subprocess`、`shutil`、`datetime`、`tempfile`、`unittest`）。
2. **完全技术栈无关**：编排模型、场景矩阵动态解析、门禁核验与报告渲染均不绑定特定语言、测试框架或存储引擎。
3. **既存 Skill 零侵入保护**：仓库内既有 15 个 Markdown Skill 文件（根目录 `README.md` + `skills/test-closure-orchestrator/` 下 14 个文件）严格保持只读，禁止任何修改。
4. **模块化硬红线**：所有 Python 与文档文件单文件严格 `< 400` 行（绝不触达 500 行上限）；既有 Skill 文件维持 `< 480` 行（`RUB-03`）。
5. **局部精准测试与强制清理**：命令执行器拦截无范围全局全量测试命令；自动化测试仅允许局部指定文件/用例并强制沙箱 Teardown 清理。

---

## 2. 拟修改与新增文件清单

### 2.1 Wave 1：架构、契约与文档（本阶段交付）
| 文件路径 | 职责说明 | 行数预算 |
| :--- | :--- | :--- |
| `pyproject.toml` | PEP 621 包配置、`src` 布局、零依赖、控制台入口 `tco = "tco.cli.main:main"` | `< 50` |
| `docs/IMPLEMENTATION_PLAN.md` | 中文完整实施方案（本文件） | `< 300` |
| `docs/architecture/ARCHITECTURE.md` | 分层架构、Mermaid 依赖/状态图、模块索引与核心不变量 | `< 260` |
| `src/tco/__init__.py` | 包元信息（`__version__`、`__schema_version__`、`__skill_name__`） | `< 30` |
| `src/tco/__main__.py` | 支持 `python -m tco` 模块入口 | `< 25` |
| `src/tco/core/__init__.py` | `tco.core` 公共导出聚合 | `< 160` |
| `src/tco/core/constants.py` | 五层/三态/TD/GATE 枚举与元数据、ID 正则、级联豁免、禁用全局测试与中立性正则 | `< 360` |
| `src/tco/core/errors.py` | `TcoError` 类型化异常体系及确定性退出码映射 | `< 130` |
| `src/tco/core/models.py` | 17 个强类型数据类（含校验与 `to_dict`/`from_dict`） | `< 390` |
| `src/tco/core/protocols.py` | 6 个 `@runtime_checkable` `typing.Protocol` 依赖倒置接口 | `< 180` |

### 2.2 Wave 2：基础设施、编排服务与 CLI（后续独立并行交付）
| 层级 | 文件路径 | 核心职责 |
| :--- | :--- | :--- |
| `infra/` | `src/tco/infra/clock.py` | `SystemClock` 与测试用可控时钟实现（满足 `Clock` 协议） |
| `infra/` | `src/tco/infra/path_guard.py` | 工作区边界校验、路径穿越/符号链接逃逸拦截、`run_id` 合法性校验 |
| `infra/` | `src/tco/infra/command_guard.py` | 按命令段拆分校验，阻断无范围 `pytest`/`npm test`/`go test ./...` 等全量命令 |
| `infra/` | `src/tco/infra/executor.py` | `SubprocessCommandExecutor`（`shell=False`、超时、输出截断、UTF-8 解码） |
| `infra/` | `src/tco/infra/matrix_loader.py` | 动态解析 5 份 `scenario-matrix-*.md` 第 2.1 节全部 48 条 `SM-*` 维度 |
| `infra/` | `src/tco/infra/change_inspector.py` | Git 变更文件与分支检测，非 Git 仓库优雅降级 |
| `infra/` | `src/tco/infra/artifact_store.py` | `.tco/runs/<run_id>/run.json` 原子写入、文件锁与 Markdown 产物读写 |
| `infra/` | `src/tco/infra/report_renderer.py` | 渲染 4 套模板产物、固定 5 章节闭环报告及客观评审报告 |
| `services/` | `src/tco/services/run_service.py` | Phase 1 初始化、需求/变更登记、五层判定与局部范围定义 |
| `services/` | `src/tco/services/orchestrator.py` | Phase 2/3 场景维度拆解、单层例外判定、双向追溯与 `LOOP-*` 节点编排 |
| `services/` | `src/tco/services/execution_service.py` | Phase 4 局部命令执行、三态判定、证据入库及越界回退检测 |
| `services/` | `src/tco/services/gate_service.py` | Phase 5 `TD-01..08` 核验、五要素豁免及 `GATE-03/05/06/09` 级联豁免计算 |
| `services/` | `src/tco/services/skill_auditor.py` | 实现 `evals/review-rubric.md` 全部 `RUB-01..30` 客观静态与双向追溯审计 |
| `services/` | `src/tco/services/installer.py` | 将自包含 Skill 目录安全部署至项目级或用户级目录（默认 `dry_run`） |
| `cli/` | `src/tco/cli/main.py` | `argparse` 子命令分发、依赖装配、统一异常处理、`--json` 输出与退出码 |
| `cli/` | `src/tco/cli/commands_*.py` | 按生命周期拆分命令处理器（避免单体 CLI 文件超过 400 行） |

### 2.3 Wave 3：局部自动化测试与端到端闭环验证
| 文件路径 | 验证维度 |
| :--- | :--- |
| `tests/test_core_models.py` | 单元测试：`models.py` 正/负向校验、序列化往返、枚举与 ID 正则边界（含 `E2E`） |
| `tests/test_matrix_loader.py` | 数据与解析测试：动态加载 48 个 `SM-*`、§1.2 引用一致性与畸形表格报错 |
| `tests/test_guards_and_store.py` | 安全与存储测试：路径穿越、符号链接逃逸、全局测试命令拦截、原子写入与损坏恢复 |
| `tests/test_workflow_services.py` | 业务与逻辑测试：Phase 1–5 不可跳步、纯单层 `E2E=否`、级联豁免 `GATE-03/05/06/09`、Phase 4 回退检测 |
| `tests/test_skill_auditor.py` | 审计测试：对真实 15 个 Skill 文件零误报 `ACCEPT` 及注入缺陷精准检出 `REJECT` |
| `tests/test_cli_e2e.py` | 接口/端到端测试：通过 CLI 完整走通正向放行、阻断输出 5 章节报告、豁免有条件放行与退出码契约 |

---

## 3. 设计方案

### 3.1 分层与依赖倒置
严格遵循 `cli -> services -> core <- infra` 单向依赖：
- `core/` 不依赖任何外部层，定义枚举、常量、异常、数据类与 6 个 `typing.Protocol`（`Clock`、`MatrixRepository`、`ChangeInspector`、`ArtifactStore`、`CommandExecutor`、`ReportRenderer`）。
- `infra/` 实现全部 `core.protocols` 接口，集中收口文件系统、进程、Git、时钟、Markdown 解析与渲染副作用。
- `services/` 仅通过构造函数注入 `core.protocols` 接口执行业务规则与状态机流转，确保可完全脱离真实文件系统与子进程进行确定性单元测试。
- `cli/` 负责参数解析、组合根（Composition Root）依赖装配、结构化 `--json` / Markdown 输出及退出码映射。

### 3.2 CLI 子命令与退出码契约
| 子命令 | 对应阶段 | 核心职责 |
| :--- | :--- | :--- |
| `tco init` | Phase 1 | 创建 `ClosureRun`（自动生成隔离前缀、探测 Git 变更或接受显式文件清单） |
| `tco plan` | Phase 1 | 登记 `REQ-*`/`CHG-*`、五层判定、局部范围 `LOC-*` 与排除全量理由，输出 `test-orchestration-plan.md` |
| `tco decompose` | Phase 2–3 | 动态加载命中分层 `SM-*`，编排 `TC-*` 与 `LOOP-*`（或 `E2E=否` 单层例外），校验零孤立/零断点 |
| `tco exec` | Phase 4 | 经 `command_guard` 校验后以 `shell=False` 执行局部命令，写入三态状态与真实证据 |
| `tco loopback` | Phase 4 -> 1/2/3 | 登记越界修复 `LoopbackEvent`，回退阶段并重算受影响 `CHG-*`/`SM-*`/`TC-*` 与分层判定 |
| `tco teardown` | Phase 5 | 更新 `TD-01..08` 清理结果与二次核验（强制要求 `N/A` 填写原因） |
| `tco waive` | Phase 5 | 登记五要素显式用户豁免并自动级联更新受影响门禁（`GATE-03`/`05`/`06`/`09`） |
| `tco gate` | Phase 5 | 评估 `GATE-01..10` 与综合判定（`APPROVED` / `APPROVED WITH WAIVER` / `BLOCKED / REJECTED`） |
| `tco report` | Phase 5 | 无论通过/有条件/阻断，均强制生成含 5 固定章节的《测试编排与闭环签收报告》 |
| `tco skill-audit` | 质量核验 | 对 15 个 Skill 文件执行 `RUB-01..30` 独立客观静态审计与双向追溯核对 |
| `tco install` | 部署分发 | 将自包含 `skills/test-closure-orchestrator/` 安装至项目级或用户级 Skills 目录（默认 `--dry-run`） |

**确定性退出码（`ExitCode`）**：
- `0` (`OK`)：执行成功，且门禁放行（`APPROVED` 或已合法 `APPROVED WITH WAIVER`）或审计 `ACCEPT`。
- `1` (`GATE_BLOCKED`)：门禁阻断（`BLOCKED / REJECTED`）、用例存在未豁免 `FAIL`/`BLOCKED` 或 `skill-audit` 返回 `REJECT`。
- `2` (`VALIDATION_ERROR`)：参数、ID 格式、数据 Schema 或阶段跳转校验失败。
- `3` (`SECURITY_ERROR`)：触发禁止全局全量测试守卫、路径穿越或符号链接逃逸拦截。
- `4` (`IO_OR_RUNTIME_ERROR`)：矩阵缺失/解析失败、安装冲突或文件系统读写异常。

### 3.3 数据 Schema 与核心协议规则
1. **持久化格式**：`.tco/runs/<run_id>/run.json`，包含 `schema_version = "1.0.0"`，通过临时文件写入 + `os.replace` 原子替换避免半写损坏，并辅以 `.run.lock` 并发保护。
2. **统一 ID 契约**：所有含分层的正则均显式使用 `(?:BE|FE|API|DATA|E2E)`（杜绝 `[A-Z]+` 漏匹配 `E2E`）：`REQ-NN`、`CHG-NN`、`SM-<LAYER>-NN`、`LOOP-NN`、`LOOP-NN-Sn/En`、`TC-<LAYER>-NNN`、`LOC-NN`、`TD-01..08`、`GATE-01..10`、`RUB-01..30`。
3. **场景矩阵动态解析**：仅切片 `### 2.1` 至下一个 `### ` 或 `## ` 之间的 5 列表格（避免误抓 §1.2/§2.3/§4.2 表格），严格校验 `SM-BE-01..10`、`SM-FE-01..10`、`SM-API-01..10`、`SM-DATA-01..10`、`SM-E2E-01..08` 共 48 项。
4. **纯单层例外规则（`E2E = 否`）**：禁止伪造跨层 `LOOP-*`；单层用例 `loop_nodes` 使用 `N/A（单层细节验证，须保留 REQ/CHG 映射）`；表 2 记录 `N/A（纯单层变更，无跨层业务链路）`；`GATE-03` 记 `PASS` 并注明 `E2E = 否，无跨层业务链路，仅单层细节闭环`。
5. **级联豁免规则**：`BLOCKED` 用例豁免强制级联 `GATE-05`、`GATE-06`（若关联 `LOOP-*` 则同步级联 `GATE-03`）；`TD-*` 豁免强制标 `waiver_flag = 已用户豁免` 并级联 `GATE-09`；所有豁免必须完整填写原因、影响范围、批准人、指令来源与遗留风险五要素。
6. **固定 5 章节闭环报告**：无论综合判定结果如何，均强制输出 `① 变更与需求映射摘要`、`② 局部测试范围与边界说明`、`③ 用例执行与闭环核验统计`、`④ 环境清理核验结论`、`⑤ 门禁放行状态、阻断明细与豁免登记`。

### 3.4 安全防线与边界约束
- **命令执行守卫**：强制 `shell=False`；按 `&&`、`||`、`;`、`|`、换行拆分命令段，逐段匹配 `FORBIDDEN_GLOBAL_TEST_PATTERNS` 阻断无范围 `pytest`、`unittest discover`、`npm/pnpm/yarn test`、`jest`/`vitest`、`mvn test/verify`、`gradle test`、`go test ./...`、`cargo test`、`dotnet test`；限制最大超时 `1800s`、截断输出 `16384B`。
- **路径边界守卫**：`run_id` 必须匹配 `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`；所有读写路径 `resolve()` 后必须严格位于工作区/`.tco` 根目录内，拒绝 `..` 与越界符号链接。
- **Skill 自包含与零误报审计**：`RUB-04` 仅校验 `skills/test-closure-orchestrator/` 下 14 个文件内部相对链接；`RUB-10` 对 `evals/review-rubric.md` 禁止性定义行（`严禁...`）显式豁免，防止规则自引用误报；`RUB-08`/`09` 对 `HTTP`/`JSON`/`YAML`/`UTF-8`/`Markdown`/`API`/`CLI` 等抽象术语零误报。
- **非 Git 降级**：`ChangeInspector.is_repository()` 返回 `False` 时不抛崩溃，返回空变更元组并提示通过 `--files` 显式传入变更范围。

### 3.5 Phase 4 回退重编排检测机制
当执行阶段修复缺陷导致实际变更集超出 Phase 1 登记边界时，`execution_service` 自动比对：
1. 新增或未登记的文件路径；
2. 涉及原 `LayerDecision.hit == False` 的测试分层；
3. 变更了接口契约、状态机或持久化约束的证据。
命中任一条件即阻断直接签收并触发 `LoopbackEvent`（轮次递增），将 `run.phase` 回退至 `Phase 1`（补充 `CHG-*`、回填受影响分层与 `TD-*` 计划）-> `Phase 2/3`（重算受影响 `SM-*`/`TC-*`/`LOOP-*`）-> `Phase 4`（仅重跑受影响局部用例集），直至全部收敛 `PASS`。

---

## 4. 既存 15 个 Skill Markdown 文件防回归保护

1. 全部 Wave 1–3 工作严禁修改 `README.md` 与 `skills/test-closure-orchestrator/**` 下任何文件。
2. 变更后校验全部 15 个文件数量 = `15`、单文件行数 `< 480`、编码 UTF-8 可读、相对链接 0 断裂 0 越界。
3. Wave 2 完成后运行 `tco skill-audit` 核对 `RUB-01..30` 必须达到 `ACCEPT`（`26/26 CRITICAL`、`4/4 STANDARD`、0 误报）。

---

## 5. 自动化测试与数据清理方案设计

严格遵守局部精准测试红线（**严禁运行无参数全局 `pytest` 或全量发现**）：
- **Wave 1 验证（当前阶段）**：仅对 Wave 1 新增的 7 个 Python 文件执行 `python -m py_compile` 与导入冒烟脚本检查（无临时产物残留，完成后确认工作区无无关脏文件）。
- **Wave 2/3 局部测试执行命令规范**：
  - `python -m unittest tests.test_core_models`
  - `python -m unittest tests.test_matrix_loader`
  - `python -m unittest tests.test_guards_and_store`
  - `python -m unittest tests.test_workflow_services`
  - `python -m unittest tests.test_skill_auditor`
  - `python -m unittest tests.test_cli_e2e`
- **覆盖类别**：单元测试（数据类校验/序列化）、逻辑测试（状态机跃迁/级联豁免/回退触发）、数据测试（48 维矩阵解析/原子存储/损坏拦截）、安全测试（路径穿越/全局测试拦截）、业务与 CLI 接口测试（三类综合判定闭环与退出码）。
- **Teardown 与环境恢复**：所有测试统一使用 `tempfile.TemporaryDirectory()` 创建隔离临时工作区与 `.tco/` 目录，并在 `addCleanup`/`tearDown` 中自动彻底移除；禁止在仓库根目录或用户主目录遗留测试 `.tco/`、缓存、临时日志或安装目录产物；执行完成后核验 `TestControler` 目录仅含规划中的正式代码与文档。

---

### 影响评估
- **对既有 Skill 协议与 15 个 Markdown 文件的影响**：**无破坏性影响**。本实施方案及 Wave 1 新建文件完全独立于 `README.md` 与 `skills/test-closure-orchestrator/`，仅通过只读路径引用既有矩阵、模板与评审基线。
- **对下游 Wave 2/3 模块的影响**：本方案与 `src/tco/core/` 确立了统一的枚举、异常、数据类与 `Protocol` 契约，Wave 2 的 `infra/`、`services/`、`cli/` 及 Wave 3 的 `tests/` 将直接依赖这些稳定接口，无外部运行时依赖风险。
- **对本地运行环境的影响**：Wave 1 仅新增包配置、文档与纯标准库源码模块，未修改系统环境、全局 Python 包或用户目录；编译检查产生的 `__pycache__` 不影响源码完整性。
