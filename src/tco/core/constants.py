"""Core constants, enums, ID contracts, metadata, and guard patterns for tco.

Mirrors `skills/test-closure-orchestrator/SKILL.md`, its 5 scenario matrices,
4 standardized templates, and `evals/review-rubric.md` with zero external deps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import IntEnum, StrEnum

TCO_VERSION = "0.1.0"
SCHEMA_VERSION = "1.0.0"
SKILL_NAME = "test-closure-orchestrator"
SKILL_REL_DIR = "skills/test-closure-orchestrator"

EXPECTED_SKILL_FILE_COUNT = 15
EXPECTED_SKILL_INTERNAL_FILE_COUNT = 14
EXPECTED_SM_DIMENSION_COUNT = 48
EXPECTED_RUB_COUNT = 30
EXPECTED_CRITICAL_RUB_COUNT = 26
EXPECTED_STANDARD_RUB_COUNT = 4
STANDARD_RUB_IDS: tuple[str, ...] = ("RUB-06", "RUB-07", "RUB-18", "RUB-23")

SKILL_LINE_CAP = 480
CODE_FILE_WARN_LINES = 400
CODE_FILE_HARD_LINES = 500
DEFAULT_COMMAND_TIMEOUT_SECONDS = 120
MAX_COMMAND_TIMEOUT_SECONDS = 1800
MAX_OUTPUT_SNIPPET_BYTES = 16384

DEFAULT_TCO_DIR = ".tco"
DEFAULT_RUNS_SUBDIR = "runs"
RUN_JSON_FILENAME = "run.json"
LOCK_FILENAME = ".run.lock"


class ExitCode(IntEnum):
    """Process exit codes for deterministic CLI automation."""

    OK = 0
    GATE_BLOCKED = 1
    VALIDATION_ERROR = 2
    SECURITY_ERROR = 3
    IO_OR_RUNTIME_ERROR = 4


class Layer(StrEnum):
    """Five standardized test layers defined by the protocol."""

    BE = "BE"
    FE = "FE"
    API = "API"
    DATA = "DATA"
    E2E = "E2E"


class CaseStatus(StrEnum):
    """Strict tri-state execution status for test cases (`TC-*`)."""

    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


class TeardownStatus(StrEnum):
    """Status enumeration for teardown checklist items (`TD-01`..`TD-08`)."""

    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    WAIVED = "WAIVED"
    NA = "N/A"


class GateStatus(StrEnum):
    """Status enumeration for individual gate items (`GATE-01`..`GATE-10`)."""

    PASS = "PASS"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    WAIVED = "WAIVED"


class LoopClosureStatus(StrEnum):
    """Closure status for business loop nodes (`LOOP-*-Sn` / `LOOP-*-En`)."""

    CLOSED = "已闭环"
    BREAKPOINT = "断点"
    BLOCKED = "阻塞"
    NA = "N/A"


class CoverageStatus(StrEnum):
    """Coverage status for `REQ/CHG` rows in loop closure matrix Table 1."""

    CLOSED = "已闭环"
    OPEN = "未闭环"
    BLOCKED = "阻塞"


class OverallVerdict(StrEnum):
    """Composite Phase 5 gate verdict from `teardown-and-gate-checklist.md`."""

    APPROVED = "通过放行 (APPROVED)"
    APPROVED_WITH_WAIVER = "有条件放行 (APPROVED WITH WAIVER)"
    BLOCKED_REJECTED = "阻断不放行 (BLOCKED / REJECTED)"


class AuditVerdict(StrEnum):
    """Acceptance verdict for skill rubric auditing (`evals/review-rubric.md`)."""

    ACCEPT = "ACCEPT"
    REJECT_BLOCKING = "REJECT — BLOCKING"
    REJECT_STANDARD = "REJECT — STANDARD"


class AuditSeverity(StrEnum):
    """Rubric check severity levels."""

    CRITICAL = "CRITICAL"
    STANDARD = "STANDARD"


class ChangeType(StrEnum):
    """Change classification matching `test-orchestration-plan.md`."""

    ADD = "新增"
    MODIFY = "修改"
    REFACTOR = "重构"
    FIX = "修复"
    DELETE = "删除"


class ScenarioCategory(StrEnum):
    """Scenario category matching `test-case-spec.md`."""

    POSITIVE = "正向"
    BOUNDARY = "边界"
    NEGATIVE = "异常"
    CONCURRENCY = "并发"
    SECURITY = "安全"


class RunPhase(StrEnum):
    """Five sequential, non-skippable workflow phases."""

    PHASE_1 = "Phase 1"
    PHASE_2 = "Phase 2"
    PHASE_3 = "Phase 3"
    PHASE_4 = "Phase 4"
    PHASE_5 = "Phase 5"


class WaiverFlag(StrEnum):
    """Explicit user waiver marker on `TD-*` rows."""

    NONE = "无"
    USER_WAIVED = "已用户豁免"


class InstallScope(StrEnum):
    """Installation scope for deploying the self-contained skill directory."""

    PROJECT = "project"
    USER = "user"


PHASE_ORDER: tuple[RunPhase, ...] = (
    RunPhase.PHASE_1,
    RunPhase.PHASE_2,
    RunPhase.PHASE_3,
    RunPhase.PHASE_4,
    RunPhase.PHASE_5,
)
LAYERS: tuple[Layer, ...] = (Layer.BE, Layer.FE, Layer.API, Layer.DATA, Layer.E2E)
LAYER_DISPLAY_NAMES: dict[Layer, str] = {
    Layer.BE: "后端领域与服务层",
    Layer.FE: "前端交互与状态层",
    Layer.API: "API 契约与通信层",
    Layer.DATA: "数据与存储一致性层",
    Layer.E2E: "端到端业务闭环层",
}
LAYER_MATRIX_FILES: dict[Layer, str] = {
    Layer.BE: "scenario-matrix-backend.md",
    Layer.FE: "scenario-matrix-frontend.md",
    Layer.API: "scenario-matrix-api.md",
    Layer.DATA: "scenario-matrix-data.md",
    Layer.E2E: "scenario-matrix-e2e-loop.md",
}
LAYER_EXPECTED_SM_COUNTS: dict[Layer, int] = {
    Layer.BE: 10,
    Layer.FE: 10,
    Layer.API: 10,
    Layer.DATA: 10,
    Layer.E2E: 8,
}
REQUIRED_MATRIX_FILES: tuple[str, ...] = tuple(f"references/{n}" for n in LAYER_MATRIX_FILES.values())
REQUIRED_TEMPLATE_FILES: tuple[str, ...] = (
    "templates/test-orchestration-plan.md",
    "templates/test-case-spec.md",
    "templates/business-loop-closure-matrix.md",
    "templates/teardown-and-gate-checklist.md",
)
REQUIRED_EXAMPLE_FILES: tuple[str, ...] = (
    "examples/01-order-refund-backend-api-data.md",
    "examples/02-rbac-approval-frontend-api-e2e.md",
    "examples/03-async-export-pipeline-data-loop.md",
)
REQUIRED_SKILL_INTERNAL_FILES: tuple[str, ...] = (
    "SKILL.md",
    *REQUIRED_MATRIX_FILES,
    *REQUIRED_TEMPLATE_FILES,
    "evals/review-rubric.md",
    *REQUIRED_EXAMPLE_FILES,
)

# Canonical Chinese wordings from SKILL.md and templates/*.md
SINGLE_LAYER_LOOP_NA_TEXT = "N/A（单层细节验证，须保留 REQ/CHG 映射）"
SINGLE_LAYER_TABLE2_NA_STATUS = "N/A（纯单层变更，无跨层业务链路）"
GATE03_SINGLE_LAYER_EVIDENCE = "E2E = 否，无跨层业务链路，仅单层细节闭环"
NO_WAIVER_TEXT = "无豁免项（全部清理与门禁均按标准 100% PASS 执行）"
NO_LOOPBACK_TEXT = "无回退触发"
DEMO_OUTPUT_PREFIX = "[演练模拟输出]"
TD_NA_PREFIX = "N/A（"
TD_NA_SUFFIX = "）"
BREAKPOINT_DIMENSIONS: tuple[str, ...] = ("输入源", "状态回写", "下游感知", "清理")
REPORT_SECTIONS: tuple[str, ...] = (
    "① 变更与需求映射摘要",
    "② 局部测试范围与边界说明",
    "③ 用例执行与闭环核验统计",
    "④ 环境清理核验结论",
    "⑤ 门禁放行状态、阻断明细与豁免登记",
)

# Cascading waiver rules (`teardown-and-gate-checklist.md` Part 2 Rule 3)
CASE_WAIVER_CASCADE_GATES: tuple[str, ...] = ("GATE-05", "GATE-06")
LOOP_CASE_WAIVER_CASCADE_GATES: tuple[str, ...] = ("GATE-03",)
TD_WAIVER_CASCADE_GATES: tuple[str, ...] = ("GATE-09",)
ALL_WAIVER_CASCADE_GATES: tuple[str, ...] = ("GATE-03", "GATE-05", "GATE-06", "GATE-09")

# Unified identifier regexes (explicit layer alternation; \Z rejects trailing newlines)
REQ_ID_PATTERN = re.compile(r"^REQ-\d{2,}\Z")
CHG_ID_PATTERN = re.compile(r"^CHG-\d{2,}\Z")
SM_ID_PATTERN = re.compile(r"^SM-(?:BE|FE|API|DATA|E2E)-\d{2}\Z")
LOOP_ID_PATTERN = re.compile(r"^LOOP-\d{2,}\Z")
LOOP_NODE_ID_PATTERN = re.compile(r"^LOOP-\d{2,}-[SE]\d+\Z")
TC_ID_PATTERN = re.compile(r"^TC-(?:BE|FE|API|DATA|E2E)-\d{3,}\Z")
LOC_ID_PATTERN = re.compile(r"^LOC-\d{2,}\Z")
TD_ID_PATTERN = re.compile(r"^TD-0[1-8]\Z")
GATE_ID_PATTERN = re.compile(r"^GATE-(?:0[1-9]|10)\Z")
RUB_ID_PATTERN = re.compile(r"^RUB-(?:0[1-9]|[12]\d|30)\Z")
RUN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")

# Dynamic scenario-matrix §2.1 slicing regexes (4 tables exist per matrix file)
MATRIX_SECTION_21_START_PATTERN = re.compile(r"^### 2\.1[^\n]*\n", re.MULTILINE)
MATRIX_SECTION_END_PATTERN = re.compile(r"\n(?:### |## )")
MATRIX_SM_ROW_PATTERN = re.compile(r"^\|\s*`(SM-(?:BE|FE|API|DATA|E2E)-\d{2})`\s*\|")
MATRIX_HEADER_EXPECTED: tuple[str, ...] = ("场景编号", "测试维度", "具体测试要点", "最小断言要求", "常见遗漏盲区")

# Skill audit neutrality & placeholder regexes (`evals/review-rubric.md` RUB-08/09/10)
TECH_STACK_NEUTRALITY_PATTERN = re.compile(
    r"(?i)(?<!\w)(?:python(?:\d+(?:\.\d+)*)?|pytest|unittest|javascript|typescript|node\.?js|"
    r"npm|pnpm|yarn|jest|vitest|mocha|cypress|playwright|selenium|react|vue|angular|svelte|"
    r"next\.?js|django|flask|fastapi|spring(?:\s*boot)?|java|junit|mockito|maven|gradle|"
    r"golang|go\s+test|rust|cargo|c#|dotnet|php|ruby|rspec|mysql|postgres(?:ql)?|sqlite|"
    r"mongodb|redis|kafka|rabbitmq|elasticsearch|docker|kubernetes|k8s|github\s+actions|"
    r"gitlab\s+ci|jenkins|curl|graphql|grpc)(?!\w)"
)
PLACEHOLDER_PATTERN = re.compile(
    r"(?i)\b(?:TODO|TBD|FIXME)\b|#\s*write\s+here|待补充|待完善|保持不变|以此类推|"
    r"^\s*\|\s*(?:\.\.\.|…+)\s*\|\s*$|^\s*(?:\.\.\.|…+)\s*$",
    re.MULTILINE,
)
PLACEHOLDER_EXEMPTION_FILES: tuple[str, ...] = ("evals/review-rubric.md",)
PLACEHOLDER_EXEMPTION_PATTERN = re.compile(
    r"严禁.*(?:TODO|TBD|FIXME|#\s*write\s+here|待补充|待完善|保持不变|以此类推)"
)

# Forbidden global/full-suite test command guards (checked per shell segment)
COMMAND_SEGMENT_SPLIT_PATTERN = re.compile(r"(?:&&|\|\||;|\||\r?\n)")
_QVAL = r"(?:\"[^\"]*\"|'[^']*'|(?!-)\S+)"
FORBIDDEN_GLOBAL_TEST_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "unscoped pytest execution",
        re.compile(
            rf"(?i)^(?:python(?:\d+(?:\.\d+)*)?\s+-m\s+)?pytest"
            rf"(?:\s+(?:(?:-[kmocWpn]|--(?:maxfail|tb|cov|rootdir|basetemp|junitxml|html|confcutdir|color|durations|log-level|log-cli-level|override-ini))\s+{_QVAL}|-[a-zA-Z0-9_-]+(?:=\S+)?|\./?))*\Z"
        ),
    ),
    (
        "unscoped unittest discovery",
        re.compile(rf"(?i)^python(?:\d+(?:\.\d+)*)?\s+-m\s+unittest(?:\s+discover(?:\s+(?:-[stvp]\s+{_QVAL}|-[a-zA-Z]+))*|(?:\s+-[a-zA-Z]+)*)\Z"),
    ),
    (
        "unscoped npm/pnpm/yarn test",
        re.compile(r"(?i)^(?:npm|pnpm|yarn)(?:\s+run)?\s+test(?:\s+--(?:\s+(?:--watch(?:All)?|--run|--coverage|--silent|--verbose|--ci|--bail|--passWithNoTests|--updateSnapshot|--no-cache|--detectOpenHandles|--forceExit|-u|-w)(?:=\S+)?)*)?\Z"),
    ),
    (
        "unscoped jest/vitest execution",
        re.compile(r"(?i)^(?:npx\s+)?(?:jest|vitest)(?:\s+(?:run|--watch(?:All)?|--coverage|--silent|--verbose|--ci|--bail|--passWithNoTests|--updateSnapshot|--no-cache|--detectOpenHandles|--forceExit|-u|-w)(?:=\S+)?)*\Z"),
    ),
    ("unscoped mvn test/verify", re.compile(r"(?i)^mvn(?:\.cmd)?\s+(?:test|verify)(?!.*-D(?:it\.)?test=\S)(?:\s+[^\r\n]*)?\Z")),
    ("unscoped gradle test", re.compile(r"(?i)^(?:\./)?gradle(?:w(?:\.bat)?)?\s+test(?!.*--tests\b)(?:\s+[^\r\n]*)?\Z")),
    ("unscoped go test ./...", re.compile(r"(?i)^go\s+test(?:\s+(?:-[a-zA-Z0-9_]+(?:=\S+)?|\.\.\.|\./\.\.\.))*\Z")),
    (
        "unscoped cargo test",
        re.compile(r"(?i)^cargo\s+test(?:\s+(?:--workspace|--all|--all-targets|--all-features|--no-default-features|--release|--no-run|--no-fail-fast|--locked|--offline|--frozen|--quiet|--verbose|-q|-v))*\Z"),
    ),
    ("unscoped dotnet test", re.compile(r"(?i)^dotnet\s+test(?!.*(?:--filter\b|\.(?:csproj|fsproj|vbproj)\b))(?:\s+[^\r\n]*)?\Z")),
)


@dataclass(frozen=True)
class TeardownSpec:
    """Static definition for one `TD-01`..`TD-08` checklist item."""

    td_id: str
    category: str
    default_action: str
    default_verification: str


@dataclass(frozen=True)
class GateSpec:
    """Static definition for one `GATE-01`..`GATE-10` checklist item."""

    gate_id: str
    dimension: str
    criteria: str


TD_SPECS: tuple[TeardownSpec, ...] = (
    TeardownSpec("TD-01", "持久化表/文档记录", "按测试隔离前缀删除测试写入的主表/明细表/审计日志记录", "执行精确主键/前缀查询，断言返回记录数为 0 且存量业务数据未受破坏"),
    TeardownSpec("TD-02", "缓存键与检索索引", "清除测试生成的分布式缓存键、本地内存缓存或搜索引擎索引条目", "读取对应缓存键/索引查询接口，断言返回空值或与测试前基线一致"),
    TeardownSpec("TD-03", "临时文件与导出产物", "删除测试生成的临时目录、导出文件、上传测试附件或本地快照", "检查目标路径/存储桶列表，断言测试产物已彻底移除"),
    TeardownSpec("TD-04", "异步队列消息与死信残留", "排空或清理测试注入的事件队列、延迟任务与死信队列测试消息", "查询队列积压量与死信计数，断言测试批次消息归零"),
    TeardownSpec("TD-05", "Mock 替身与环境变量/配置覆写", "还原临时修改的配置开关、特性标志、环境变量或注入的桩函数", "核对当前配置文件与运行时开关值，确认已恢复开发交付基线"),
    TeardownSpec("TD-06", "后台测试进程与端口占用", "终止本次测试拉起的本地服务进程、模拟回调服务或文件监听后台任务", "检查进程表与测试端口占用状态，确认无残留挂起进程"),
    TeardownSpec("TD-07", "测试账号、角色与鉴权令牌", "注销或清理测试用临时账号、会话令牌及权限绑定关系", "使用原测试令牌发起一次受保护请求，断言已被拒绝或账号不存在"),
    TeardownSpec("TD-08", "外部沙箱与第三方回调状态", "清理或重置第三方测试沙箱状态及未决回调挂钩", "核查外部沙箱/本地日志，确认无残留回调重试影响后续任务"),
)

GATE_SPECS: tuple[GateSpec, ...] = (
    GateSpec("GATE-01", "变更与需求全量映射", "Phase 1 全部 REQ-* 与 CHG-* 均已在追溯表登记且无遗漏文件"),
    GateSpec("GATE-02", "分层场景矩阵覆盖", "命中分层均已逐维核对 references/scenario-matrix-*.md 且高风险点无盲区"),
    GateSpec("GATE-03", "业务闭环零断点", "全部 LOOP-* 节点 (S1..Sn, E1..En) 均绑定 TC-* 且四类断点检查通过；纯单层 E2E=否 注明例外"),
    GateSpec("GATE-04", "局部测试纪律合规", "已明确界定局部执行边界与命令，未盲目触发无范围全量测试"),
    GateSpec("GATE-05", "关联用例全量通过", "全部纳入编排的 TC-* 执行状态均为 PASS，无未解决 FAIL"),
    GateSpec("GATE-06", "BLOCKED 用例清零", "不存在以 BLOCKED 混充 PASS 的用例，无未获授权放行的阻塞项"),
    GateSpec("GATE-07", "真实执行证据完备", "每条 TC-* 均记录真实执行命令/路径、实际观测输出与逐条断言结果"),
    GateSpec("GATE-08", "修复回退重编排闭环", "若修复超出原边界已严格执行 Phase 4 -> Phase 1/2/3 重编排并复测通过"),
    GateSpec("GATE-09", "Teardown 环境恢复干净", "TD-01 至 TD-08 全部为 PASS 或合法 N/A（说明无此资源变更的原因）（或已豁免）"),
    GateSpec("GATE-10", "闭环签收报告就绪", "已按 SKILL.md Phase 5 格式汇总全部产出并形成可审计签收结论"),
)

TD_IDS: tuple[str, ...] = tuple(spec.td_id for spec in TD_SPECS)
GATE_IDS: tuple[str, ...] = tuple(spec.gate_id for spec in GATE_SPECS)
TD_SPEC_MAP: dict[str, TeardownSpec] = {spec.td_id: spec for spec in TD_SPECS}
GATE_SPEC_MAP: dict[str, GateSpec] = {spec.gate_id: spec for spec in GATE_SPECS}
