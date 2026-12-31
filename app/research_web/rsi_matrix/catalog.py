"""Deterministic Q1–Q600 RSI decision catalog & 8-pillar traceability mapper.

Parses all 600 confirmed decisions directly from Section 1 of
``docs/plans/2026-12-28-rwb-rsi.md`` when present in the repository checkout,
and degrades gracefully to an embedded 600-question fallback summary when the
markdown plan document is absent (e.g. minimal wheel / clean-install CI).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_RSI_DOC_REL_PATH = Path("docs/plans/2026-12-28-rwb-rsi.md")
TOTAL_RSI_QUESTIONS = 600

_DECISION_ROW_RE = re.compile(r"^\|\s*Q(\d+)\s+([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*(.+?)\s*\|$")


@dataclass(frozen=True)
class PillarSpec:
    """Canonical specification for one of the 8 RSI implementation pillars."""

    pillar_id: str
    order: int
    title: str
    summary: str
    backend_module: str
    api_prefix: str
    ui_view: str
    sqlite_dbs: tuple[str, ...]
    extra_modules: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "pillar_id": self.pillar_id,
            "order": self.order,
            "title": self.title,
            "summary": self.summary,
            "backend_module": self.backend_module,
            "api_prefix": self.api_prefix,
            "ui_view": self.ui_view,
            "sqlite_dbs": list(self.sqlite_dbs),
        }


@dataclass(frozen=True)
class QuestionEntry:
    """Single Q1–Q600 product decision mapped to its owning pillar & code surface."""

    qid: str
    number: int
    topic: str
    choice: str
    requirement: str
    pillar_id: str
    pillar_title: str
    backend_module: str
    api_prefix: str
    ui_view: str
    boundary_note: str | None = None
    boundary_category: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "qid": self.qid,
            "number": self.number,
            "topic": self.topic,
            "choice": self.choice,
            "requirement": self.requirement,
            "pillar_id": self.pillar_id,
            "pillar_title": self.pillar_title,
            "backend_module": self.backend_module,
            "api_prefix": self.api_prefix,
            "ui_view": self.ui_view,
            "boundary_note": self.boundary_note,
            "boundary_category": self.boundary_category,
        }


@dataclass(frozen=True)
class CatalogLoadResult:
    """Result of loading the complete 600-question catalog."""

    entries: tuple[QuestionEntry, ...]
    parsed_from_doc: bool
    source_mode: str
    doc_path: str | None


PILLARS: tuple[PillarSpec, ...] = (
    PillarSpec(
        pillar_id="pillar_1_m1_m7_core",
        order=1,
        title="首期红利 M1–M7 闭环",
        summary=(
            "研报证据核验、数据覆盖矩阵、五维度红利复现与参数敏感性、ETF 回测、"
            "预测账本、进化中心、实盘前自检与 600 项实时追溯矩阵。"
        ),
        backend_module="app.research_web.research_rsi",
        api_prefix="/api/research/research-drafts",
        ui_view="ResearchRsi",
        sqlite_dbs=(
            "rsi_monthly_facts.sqlite3",
            "rsi_forecast_ledger.sqlite3",
            "rsi_evolution_registry.sqlite3",
        ),
        extra_modules=(
            "app.research_web.research_draft_routes",
            "app.research_web.rsi_matrix",
        ),
    ),
    PillarSpec(
        pillar_id="pillar_2_autopilot_team",
        order=2,
        title="AI 自主投研团队与编排治理",
        summary=(
            "九岗位专业研究员分工与利益冲突隔离、投委会审议与少数派留存、"
            "任务 DAG 自主推进、原子预算预留去重、权限交集与分级急停恢复。"
        ),
        backend_module="app.research_web.rsi_autopilot",
        api_prefix="/api/research/rsi-autopilot",
        ui_view="AutopilotResearchHub",
        sqlite_dbs=("rsi_autopilot.sqlite3",),
    ),
    PillarSpec(
        pillar_id="pillar_3_today_command",
        order=3,
        title="今日页指挥台与投研节奏",
        summary=(
            "四大固定指挥区、待我决定优先级审批队列、同源事件去重合并与影响扇出、"
            "1分钟/5分钟/深查三层阅读、日/周/月节奏与中断恢复点。"
        ),
        backend_module="app.research_web.rsi_today",
        api_prefix="/api/research/rsi-today",
        ui_view="TodayCommandDeck",
        sqlite_dbs=("rsi_today_command.sqlite3",),
    ),
    PillarSpec(
        pillar_id="pillar_4_strategy_studio",
        order=4,
        title="五视图策略工坊、因子工厂、ML 与行业轮动",
        summary=(
            "规范策略 IR 五视图双向联动、DAG 零前视滞后校验、截面因子工厂、"
            "分组滚动 ML 隔离留出集验证与二期行业轮动多资产复用。"
        ),
        backend_module="app.research_web.rsi_strategy_studio",
        api_prefix="/api/research/rsi-studio",
        ui_view="StrategyStudioWorkspace",
        sqlite_dbs=("rsi_strategy_studio.sqlite3",),
    ),
    PillarSpec(
        pillar_id="pillar_5_knowledge_graph",
        order=5,
        title="海量研报分层、双向谱系、知识图谱与 Obsidian",
        summary=(
            "九类研报 L0–L3 分层与去重、研报↔方法双向谱系与修订冲击传播、"
            "产业链多层传导与未知敞口止损外推及 Obsidian 候选审核同步。"
        ),
        backend_module="app.research_web.rsi_knowledge",
        api_prefix="/api/research/rsi-knowledge",
        ui_view="KnowledgeGraphWorkspace",
        sqlite_dbs=("rsi_knowledge_graph.sqlite3",),
    ),
    PillarSpec(
        pillar_id="pillar_6_deep_research",
        order=6,
        title="宏观/行业/个股三表估值与订单核查",
        summary=(
            "宏观四周期与本土化投资时钟、五类行业景气模板、个股三表联动核平、"
            "隐含预期反推、双价格上限与补充合同订单净增量去重核查。"
        ),
        backend_module="app.research_web.rsi_deep_research",
        api_prefix="/api/research/rsi-deep",
        ui_view="DeepResearchCenter",
        sqlite_dbs=("rsi_deep_research.sqlite3",),
    ),
    PillarSpec(
        pillar_id="pillar_7_portfolio_decision",
        order=7,
        title="统一组合账本、穿透风控、机会决策与人机归因",
        summary=(
            "模拟与个人只读多账户事件账本、多层持仓穿透与最优减仓方案、"
            "强反证不可变决策书、跨日缺口对账与 TWR/MWR 分层人机归因。"
        ),
        backend_module="app.research_web.rsi_portfolio",
        api_prefix="/api/research/rsi-portfolio",
        ui_view="PortfolioDecisionCenter",
        sqlite_dbs=("rsi_portfolio_center.sqlite3",),
    ),
    PillarSpec(
        pillar_id="pillar_8_personal_exam",
        order=8,
        title="个人投资手册、独立盲评考场、可撤销记忆与流程模板",
        summary=(
            "个人投资手册硬红线检查、AI 独立盲评与防泄露退库、"
            "可撤销长期记忆及派生传播清理、个人投研流程三阶干跑模板库。"
        ),
        backend_module="app.research_web.rsi_personal_exam",
        api_prefix="/api/research/rsi-personal",
        ui_view="PersonalExamHub",
        sqlite_dbs=("rsi_personal_exam.sqlite3",),
    ),
)

PILLAR_BY_ID: dict[str, PillarSpec] = {p.pillar_id: p for p in PILLARS}

# Questions specifically implemented by the Q593–Q600 traceability & handoff matrix itself.
_MATRIX_DIRECT_QUESTIONS: frozenset[int] = frozenset({593, 595, 596, 597, 598, 600})

# Explicit, honest runtime & safety boundaries (never hyped as automated live execution).
_BOUNDARY_GUARDS: dict[int, tuple[str, str]] = {
    # Category 1: No automated live broker execution (strict safety guardrail)
    3: (
        "no_live_broker_execution",
        "安全护栏：当前系统仅支持投研分析、回测与模拟账本，明确禁止自动实盘下单。",
    ),
    48: (
        "no_live_broker_execution",
        "安全护栏：研究与模拟账户严格隔离，系统不具备且不授予任何实盘自动下单权限。",
    ),
    62: (
        "no_live_broker_execution",
        "安全护栏：组合模块仅支持模拟账户与个人只读复盘账本，不授予实盘交易执行权限。",
    ),
    83: (
        "no_live_broker_execution",
        "安全护栏：国内回测规则验收与交叉核验仅限离线/纸面，不引入任何实盘通道。",
    ),
    128: (
        "no_live_broker_execution",
        "安全护栏：AI 仅可进行组合诊断、减仓方案研究与授权模拟，严禁自动实盘下单。",
    ),
    129: (
        "no_live_broker_execution",
        "安全护栏：模拟账户仅执行纸面成交记录与对账，不连接券商实盘交易网关。",
    ),
    590: (
        "no_live_broker_execution",
        "安全护栏：模拟版本变更必须重新人工审批，首期硬性禁止实盘交易执行。",
    ),
    # Category 2: Natural-time multi-month paper observation & real-world settlement
    29: (
        "natural_time_accumulation",
        "自然时间边界：R0–R6 晋升考察需跨越真实时长、有效决策次数与多市场环境，不可单次代码运行跳过。",
    ),
    207: (
        "natural_time_accumulation",
        "自然时间边界：红利策略正式晋升依赖真实自然时间连续模拟跟踪与人工审批。",
    ),
    246: (
        "natural_time_accumulation",
        "自然时间边界：长期预测准确度与校准评分需等待未来真实财报与市场行情到期结算。",
    ),
    314: (
        "natural_time_accumulation",
        "自然时间边界：区分真实投资能力与运气需随时间积累足够独立周期的实测样本。",
    ),
    447: (
        "natural_time_accumulation",
        "自然时间边界：改进候选与现役方案的平行观察需在真实日历窗口内持续对比。",
    ),
    487: (
        "natural_time_accumulation",
        "自然时间边界：风险缓冲候选需跨真实波动环境平行观察，无法由离线回测替代。",
    ),
    497: (
        "natural_time_accumulation",
        "自然时间边界：极端事件与延迟影响账本需随真实市场事件发生后持续登记沉淀。",
    ),
    503: (
        "natural_time_accumulation",
        "自然时间边界：平行观察的提前终止与正式采用评审依赖真实运行样本而非一次性模拟。",
    ),
    559: (
        "natural_time_accumulation",
        "自然时间边界：订单识别新方法的有限试用需在真实工作日与人工复核队列中逐步验证。",
    ),
    594: (
        "natural_time_accumulation",
        "自然时间边界：研究版闭环与模拟账本已实装，多月连续模拟运行复盘需随真实时间累积。",
    ),
    597: (
        "natural_time_accumulation",
        "自然时间边界：验收证据严格区分代码/研究版验收、安全急停验收与长期真实运行表现。",
    ),
    # Category 3: External orchestrators, commercial data credentials & cloud egress approval
    32: (
        "external_integration_and_approval",
        "硬件与调度边界：单台 Mac mini 优先保障前台与常驻服务，多机分布式计算仅预留受控接口。",
    ),
    40: (
        "external_integration_and_approval",
        "外部编排边界：RWB 已内置投研编排与治理核心，外部 Paperclip 等编排器保持可选接入。",
    ),
    41: (
        "external_integration_and_approval",
        "外部编排边界：Paperclip 与外部多 Agent 运行时为可选组件，基础功能不对其强依赖。",
    ),
    46: (
        "external_integration_and_approval",
        "隐私外发边界：云端默认仅处理公开材料，敏感汇总外发须逐次审批且凭据严禁进入模型。",
    ),
    81: (
        "external_integration_and_approval",
        "外部引擎边界：内置纯确定性参考回测引擎，LEAN 等重型外部事件引擎按需评估接入。",
    ),
    86: (
        "external_integration_and_approval",
        "计算扩展边界：以本地 SQLite/现有仓为基线，Polars/ClickHouse 多机扩展按实际瓶颈启用。",
    ),
    103: (
        "external_integration_and_approval",
        "商业数据源边界：Wind/天软等商业源依赖用户本人凭据，无凭据环境严格 fail-closed 标待配置。",
    ),
    586: (
        "external_integration_and_approval",
        "隐私外发边界：默认本地优先，许可不明或未经授权的材料严禁自动外发至外部模型。",
    ),
}

# Compact round-level fallback descriptors for minimal wheel installs without docs/plans/.
_FALLBACK_ROUND_THEMES: tuple[tuple[int, int, str, str], ...] = (
    (1, 8, "顶层定位与自主投研边界", "覆盖全类型研报、AI 自主发现复现验证与人工审核启用。"),
    (9, 16, "首期范围与策略五视图", "红利首期闭环、个人投资体系学习与策略五视图双向联动。"),
    (
        17,
        24,
        "整篇复现与研究知识保留",
        "整篇拆解复现、缺失歧义留待决定、研报↔方法双向关联与 Obsidian。",
    ),
    (
        25,
        32,
        "验证隔离、晋升与负载治理",
        "R0–R6 研究晋升、独立验证反证隔离、AI 能力评价与单机负载优先。",
    ),
    (
        33,
        40,
        "研报分层、预算与编排架构",
        "全量分层覆盖、预算硬上限、增量核验、任务中心与外部编排适配。",
    ),
    (
        41,
        48,
        "授权模板、自我改进与模拟隔离",
        "权限交集、隔离候选改进、个人可撤销记忆、外发限制与模拟禁止实盘。",
    ),
    (
        49,
        56,
        "异常急停、主导航与默认今日页",
        "分级暂停全局急停、动态权限、量化工作台与今日页指挥入口。",
    ),
    (
        57,
        64,
        "模块重设计与独立组合入口",
        "逻辑/策略/成果/专题重设计、独立组合只读与模拟入口及资料库。",
    ),
    (
        65,
        72,
        "研报入库、原文定位与方法谱系",
        "研报去重修订识别、原文锚点定位、方法谱系、观点归属与变化提醒。",
    ),
    (
        73,
        80,
        "数据版本、策略编辑与实验管理",
        "PIT 数据快照、因子标准库、五视图结构化编辑与留出段实验登记。",
    ),
    (
        81,
        88,
        "量化技术选型与能力边界",
        "确定性日线参考回测、因子评测、组合优化约束与 RWB 治理主权边界。",
    ),
    (
        89,
        96,
        "可视化策略构建器与版本管理",
        "节点画布、类型/时点连线检查、复杂规则冲突暂停、调试隔离与分支对比。",
    ),
    (
        97,
        104,
        "金融数据治理与历史时点",
        "A/港红利与行业轮动覆盖、选源核对、证券字典、双时态 PIT 与修复审计。",
    ),
    (
        105,
        112,
        "因子研究与因子工厂",
        "标准/草稿因子库、截面 IC/RankIC/分位扣费评测与 R0–R6 生命周期。",
    ),
    (
        113,
        120,
        "机器学习与滚动预测验证",
        "基线对照、按日期分组滚动验证、隔离最终留出集与校准解释。",
    ),
    (
        121,
        128,
        "多组合配置、持仓穿透与风控",
        "多账户隔离、内部划转不生收益、多层穿透未知敞口与硬限禁止自动放宽。",
    ),
    (
        129,
        136,
        "模拟交易、投资计划与绩效归因",
        "纸面模拟去重、机会决策与分批计划、TWR/MWR 绩效核算与归因复盘。",
    ),
    (
        137,
        144,
        "个人投资体系与记忆迭代",
        "个人投资手册、偏好与能力圈、行为偏差记录与可撤销记忆不可复活。",
    ),
    (
        145,
        152,
        "AI 研究团队与投委会审议",
        "九岗位专业分工、作者与验证利益冲突隔离、投委会强反证与少数派留存。",
    ),
    (
        153,
        160,
        "自主扫描与机会发现立项",
        "多触发主动扫描、异常预期差筛查、机会生命周期与分级汇报。",
    ),
    (
        161,
        168,
        "统一金融知识图谱与多层传导",
        "稳定实体别名、产业链有向边、未知敞口止损外推与因果证据分级。",
    ),
    (
        169,
        176,
        "宏观周期识别与本土投资时钟",
        "PIT 宏观快照、四周期独立识别、允许过渡/未知状态与政策四阶段传导。",
    ),
    (
        177,
        184,
        "行业景气模板与行业轮动",
        "五类行业模板、六维景气拐点分级、竞争格局与行业轮动多资产复用。",
    ),
    (
        185,
        192,
        "个股深研、盈利预测与估值",
        "商业模式、盈利质量、三表联动盈利预测、DCF/相对估值与假设跟踪。",
    ),
    (
        193,
        200,
        "机会评估、等待条件与决策书",
        "信号综合、机会池四阶段、等待条件、强制最强反证与不可变决策书。",
    ),
    (
        201,
        208,
        "红利首例 M1–M7 验收闭环",
        "研报委托清单、复现验收、缺失歧义处理、账户回测与研究晋升交付。",
    ),
    (
        209,
        216,
        "研究项目工作区与争议干预",
        "项目入口首页、进度与查证、版本对照、研究争议留存与人工干预。",
    ),
    (
        217,
        224,
        "今日页四固定指挥区与节奏",
        "重要风险/合并变化/待我决定/待续工作四区、三层阅读与日周月节奏。",
    ),
    (
        225,
        232,
        "长期自主研究任务中心",
        "长期委派拆解、资源调度、阻塞停机求助、人工干预与结项经验沉淀。",
    ),
    (
        233,
        240,
        "进化中心与能力改进采用",
        "短板发现、人工纠正沉淀、隔离候选版本、盲评考试与回归阻断采用。",
    ),
    (
        241,
        248,
        "AI 研究能力独立盲评考场",
        "固定回归/独立未见/长期预测三池、客观题首错定位与曝光退库隔离。",
    ),
    (
        249,
        256,
        "个人与 AI 共同复盘机制",
        "事前理由冻结、人机分歧保留、行为偏差记录、主动质疑与独立思考。",
    ),
    (
        257,
        264,
        "个人投资手册与冲突例外",
        "硬红线/情景剧本/决策前检查、冲突不自动放宽与限定期限例外登记。",
    ),
    (
        265,
        272,
        "智能选股与候选池分层",
        "投资范围过滤、研究分层、数据例外保留、深查排序与遗漏跟踪。",
    ),
    (
        273,
        280,
        "个股深度研究流程与财务核查",
        "深研计划拆解、经营与财务异常核查、管理层陈述核对与持续跟踪。",
    ),
    (
        281,
        288,
        "三表联动盈利模型与双价上限",
        "订单驱动三表核平、牛基熊情景、隐含预期反推、安全边际与回报双上限。",
    ),
    (
        289,
        296,
        "到价审议、分批计划与留档",
        "到价审议、仓位上限与集中度、分批买入触发条件、模拟预演与留档。",
    ),
    (
        297,
        304,
        "持仓跟踪、加减仓与退出复盘",
        "持仓档案、假设复核、下跌审议、高估减持、退出执行与卖后跟踪。",
    ),
    (
        305,
        312,
        "真实绩效核算与人机贡献归因",
        "净值与 TWR/MWR、基准对照、分层归因对平、人机初始判断贡献拆解。",
    ),
    (
        313,
        320,
        "能力与运气区分及成长档案",
        "样本量要求、擅长领域识别、AI 分项能力盲测对比与长期成长档案。",
    ),
    (
        321,
        328,
        "个人与 AI 联合训练计划",
        "训练优先级、学习材料、独立与辅助切换、难度动态调整与共同成长。",
    ),
    (
        329,
        336,
        "工作日注意力与时间预算调度",
        "硬限与期限优先排序、可用时间预算排程、同源消息合并与中断恢复。",
    ),
    (
        337,
        344,
        "多项目并行协作与去重共享",
        "重复研究识别、跨项目成果共享、依赖冲突检测与预算规模监督。",
    ),
    (
        345,
        352,
        "研究成果分级交付与失效更新",
        "分层阅读交付、历史检索、结论时效、成果更正追溯与引用复用。",
    ),
    (353, 360, "主动发现问题与反证研究", "认知盲区扫描、可检验假设生成、主动反证与自主立项排序。"),
    (
        361,
        368,
        "研究实验预登记与局部退步拦截",
        "实验预登记、配对对照、样本隔离、全部尝试留痕与局部退步拦截。",
    ),
    (
        369,
        376,
        "完整投研流程编排与人工接管",
        "流程组合排期、动态分支、结论分歧处置、异常恢复与人工接管。",
    ),
    (
        377,
        384,
        "个人投研流程模板库与试跑",
        "固定规则/单次输入/待决歧义分离、三阶干跑校验与模板版本分支。",
    ),
    (
        385,
        392,
        "模板匹配发起自主投研任务",
        "模板匹配、参数填写、启动授权预览、补件询问与结项模板改进。",
    ),
    (
        393,
        400,
        "财务异常经营解释与竞争假设",
        "经营异常解释、竞争假设、关键证据核实、管理层核对与停止重启。",
    ),
    (
        401,
        408,
        "经营变化、三表联动与风险去重",
        "回款与信用损失、业务驱动三表核平、经营情景区间与风险去重。",
    ),
    (
        409,
        416,
        "每股价值、隐含预期与价格上限",
        "权益调整每股价值、市场隐含预期多解反推、双价上限与到价提醒。",
    ),
    (
        417,
        424,
        "投资组合资金配置与穿透模拟",
        "组合准入、机会成本、单家与穿透额度、资金分配分批审议与留档。",
    ),
    (
        425,
        432,
        "持仓持续跟踪与卖后资金配置",
        "持仓持续复核、下跌与上涨减持纪律、退出处理与卖款再配置复盘。",
    ),
    (
        433,
        440,
        "年度绩效、回撤来源与人机归因",
        "账户净值、资金回报、收益与回撤拆解、决策贡献与改进实验立项。",
    ),
    (
        441,
        448,
        "RSI 改进实验排序与平行观察",
        "根因调查、实验排序、对照隔离、自然时间平行观察与采用回退。",
    ),
    (
        449,
        456,
        "研究改进信息价值与净贡献",
        "信息价值度量、平行组合对照、风险调整、增量成本与跨期净贡献。",
    ),
    (
        457,
        464,
        "组合超限减持顺序与方案比较",
        "单位降险最低收益损失排序、整手与费用约束、三档减仓情景比较。",
    ),
    (
        465,
        472,
        "执行跟踪、撤单核对与收盘交接",
        "方案时效、回执幂等去重、部分成交撤单核对、资金可用与收盘交接。",
    ),
    (
        473,
        480,
        "跨日接续、跳空重算与延迟结算",
        "盘前接续、历史更正、延迟结算、跳空重算、风险缓冲与跨日确认。",
    ),
    (
        481,
        488,
        "风险缓冲实验与样本外并行观察",
        "风险缓冲实验目标、候选生成、成交回放、样本外检验与平行观察。",
    ),
    (
        489,
        496,
        "动态缓冲失败复盘与研究停止",
        "失败复现、竞争假设、信号滞后、损益分解、参数敏感性与止损停研。",
    ),
    (
        497,
        504,
        "极端事件登记与采用评审门槛",
        "事件与信息时点登记、延迟影响归属、增量成本、极端事件与评审。",
    ),
    (
        505,
        512,
        "机制归因、反例搜索与经济性",
        "机制归因、反例搜索、事前特征、历史预计算优化经济性与排序。",
    ),
    (
        513,
        520,
        "新证据缺口、预算重排与分流",
        "证据缺口识别、历史修订影响、简单对照、计算一致性与预算重排。",
    ),
    (
        521,
        528,
        "研究记忆纠错与引用停用传播",
        "引用追踪、错误结论停用、保留历史视角、用户纠正与长期复查。",
    ),
    (
        529,
        536,
        "订单更正、销量推导与三表重算",
        "重复订单更正、销量推导三表联动重算、逻辑与持仓约束分级提醒。",
    ),
    (
        537,
        544,
        "补充合同增购识别与缺失留白",
        "独立样本、补充合同净增量识别、证据缺失保持待核区间不置零。",
    ),
    (
        545,
        552,
        "订单方法盲测冻结与独立裁定",
        "实验冻结、样本抽取、信息截止、独立裁定、未决计分与方法晋级。",
    ),
    (
        553,
        560,
        "订单方法三版对照与有限试用",
        "失误定位、最小修订、反例回归、复核负担、有限试用与暂停回退。",
    ),
    (
        561,
        568,
        "双轨试用工作日与重大停用排查",
        "双轨隔离、分歧展示、审核队列、预算调度、重大停用与引用排查。",
    ),
    (
        569,
        576,
        "停用次日补证调查与恢复试用",
        "补证授权、错误定位、新增义务核查、影响排查、成本比较与恢复。",
    ),
    (
        577,
        584,
        "首期研究版范围与二期行业轮动",
        "研究版交付顺序、首例核验、今日页入口、共用记录与二期行业轮动。",
    ),
    (
        585,
        592,
        "自主运行安全、预算与急停恢复",
        "权限交集、外发限制、费用预留去重、记忆撤销、模拟禁实盘与急停。",
    ),
    (
        593,
        600,
        "最终验收证据、追溯与开发交接",
        "保留 600 项决定表、区分研究版与实运行证据、首个任务与交接。",
    ),
)

# Exact fallback overrides for critical milestone & boundary questions when doc is absent.
_FALLBACK_KEY_QUESTIONS: dict[int, tuple[str, str, str]] = {
    1: ("研究范围", "C", "覆盖所有类型研报并保留定性框架、研究逻辑与方法论。"),
    2: ("自动化", "C", "AI 自主发现、复现和验证，达标后提交人工审核启用。"),
    3: ("产品目标", "D", "兼顾个人决策、专业量化与自主研究，当前严禁自动实盘下单。"),
    11: ("首期范围", "B", "红利择时贯通全闭环，再以行业轮动验证多资产复用。"),
    19: ("第二个案例", "A", "以行业轮动作为二期多资产复用验证案例。"),
    29: ("研究晋升", "B", "建立 R0–R6 七级晋升体系，模拟需真实时长与多环境考察，人审启用。"),
    45: ("个人记忆", "B", "区分用户原话与 AI 推断，逐条确认、可撤销并追踪派生摘要。"),
    48: ("模拟交易", "初期 B", "人工批准版本、模拟账户与风控后持续模拟，严禁实盘下单。"),
    62: ("组合", "C", "独立组合入口分开模拟与个人只读账户，不授予实盘权限。"),
    128: ("AI 组合管理", "C", "自主诊断、方案研究与授权模拟，正式变更按规则审批。"),
    584: ("二期条件", "B", "红利主闭环验收后以行业轮动验证组件复用与差异边界。"),
    585: ("委派权限", "B", "按项目预览允许/另批/禁止动作，子任务按权限交集执行。"),
    587: ("费用预留", "C", "派发前统一预留、按实结算并幂等去重，上界不明暂停付费调用。"),
    589: ("记忆撤销", "A", "停止引用并追踪派生内容，隔离迟到结果，回滚不复活已撤销记忆。"),
    590: ("模拟变更", "C", "绑定版本、模拟账户与风险限制审批，变更须重审，首期禁止实盘。"),
    591: ("分级停止", "B", "按影响范围暂停或全局急停，阻断新增派发并核对在途回执。"),
    592: ("人工恢复", "A", "核清差异、在途、权限与预算后由用户选择恢复范围。"),
    593: ("决定解释", "B", "区分阶段、用途和示例，明确修订才替代原决定，保留沿革。"),
    594: ("首期完成", "A", "红利研报贯通研究、账户回测、获批连续模拟与复盘，先交研究版。"),
    595: ("首期取舍", "C", "通用扩展分期交付，每个动作启用同步实施许可、预算、安全与审计。"),
    596: ("现有系统", "B", "按案例验证输入、输出与限制后复用或改造，保留历史链接和口径。"),
    597: ("验收证据", "A", "分开记录研究版与首期完整验收，区分安全停止、实际运行与投资表现。"),
    598: ("开发顺序", "C", "按用户可完成任务分段交付，独立验证并行，保留单 Harness 路径。"),
    599: ("首个任务", "B", "从精简今日页选报、补问、核权查重、存草稿并续接同一项目。"),
    600: ("开发交接", "A", "保留决定表，开发任务引用原决定、验收条件和证据。"),
}

_DOC_CACHE: dict[tuple[str, int, int], CatalogLoadResult] = {}


def map_question_to_pillar(number: int) -> str:
    """Deterministically map every question number Q1–Q600 to one of the 8 pillars."""
    if (
        not isinstance(number, int)
        or isinstance(number, bool)
        or not (1 <= number <= TOTAL_RSI_QUESTIONS)
    ):
        raise ValueError(
            f"Question number must be an integer in 1..{TOTAL_RSI_QUESTIONS}, got {number!r}"
        )

    # Pillar 1: M1-M7 Core & Q593-Q600 delivery/traceability handoff
    if (
        number in {3, 5, 11, 57, 582, 583, 600}
        or 201 <= number <= 208
        or 577 <= number <= 580
        or 593 <= number <= 598
    ):
        return "pillar_1_m1_m7_core"

    # Pillar 3: Today Command Deck & Rhythm
    if (
        number in {39, 51, 52, 53, 56, 61, 64, 581, 599}
        or 217 <= number <= 224
        or 329 <= number <= 336
    ):
        return "pillar_3_today_command"

    # Pillar 4: 5-View Strategy Studio, Factor Factory, ML & Sector Rotation
    if (
        number in {12, 14, 15, 16, 19, 26, 27, 28, 29, 54, 59, 183, 584}
        or 73 <= number <= 120
        or 481 <= number <= 512
    ):
        return "pillar_4_strategy_studio"

    # Pillar 5: Knowledge Graph, Tiered Report Intake, Lineage & Obsidian
    if (
        number in {1, 7, 20, 21, 22, 23, 24, 25, 33, 58, 60, 63}
        or 65 <= number <= 72
        or 161 <= number <= 168
        or 345 <= number <= 352
        or 521 <= number <= 528
    ):
        return "pillar_5_knowledge_graph"

    # Pillar 6: Macro / Industry / Company Deep Research & Order Verification
    if (
        169 <= number <= 182
        or 184 <= number <= 192
        or 265 <= number <= 288
        or 393 <= number <= 416
        or 529 <= number <= 576
    ):
        return "pillar_6_deep_research"

    # Pillar 7: Portfolio Ledger, Look-Through Risk, Decisions & Attribution
    if (
        number in {48, 62, 590}
        or 121 <= number <= 136
        or 193 <= number <= 200
        or 289 <= number <= 312
        or 417 <= number <= 480
    ):
        return "pillar_7_portfolio_decision"

    # Pillar 8: Personal Handbook, Independent Blind Exam, Memory Vault & Templates
    if (
        number in {10, 31, 44, 45, 589}
        or 137 <= number <= 144
        or 233 <= number <= 264
        or 313 <= number <= 328
        or 377 <= number <= 392
    ):
        return "pillar_8_personal_exam"

    # Pillar 2: AI Autonomous Research Team, Orchestration, Budget & Kill-Switch Governance
    return "pillar_2_autopilot_team"


def _repo_root() -> Path:
    # app/research_web/rsi_matrix/catalog.py -> parents[3] is repository root
    return Path(__file__).resolve().parents[3]


def resolve_rsi_doc_path(doc_path: Path | str | None = None) -> Path:
    """Resolve the RSI 600-question markdown document path."""
    if doc_path is not None:
        return Path(doc_path)
    return _repo_root() / DEFAULT_RSI_DOC_REL_PATH


def _build_entry(number: int, topic: str, choice: str, requirement: str) -> QuestionEntry:
    pillar_id = map_question_to_pillar(number)
    pillar = PILLAR_BY_ID[pillar_id]
    boundary_category, boundary_note = _BOUNDARY_GUARDS.get(number, (None, None))

    backend_module = pillar.backend_module
    api_prefix = pillar.api_prefix
    ui_view = pillar.ui_view
    if number in _MATRIX_DIRECT_QUESTIONS:
        backend_module = "app.research_web.rsi_matrix"
        api_prefix = "/api/research/rsi-matrix"
        ui_view = "Rsi600MatrixPanel"

    return QuestionEntry(
        qid=f"Q{number}",
        number=number,
        topic=topic.strip(),
        choice=choice.strip(),
        requirement=requirement.strip(),
        pillar_id=pillar.pillar_id,
        pillar_title=pillar.title,
        backend_module=backend_module,
        api_prefix=api_prefix,
        ui_view=ui_view,
        boundary_note=boundary_note,
        boundary_category=boundary_category,
    )


def _parse_section_one_from_markdown(text: str) -> dict[int, tuple[str, str, str]]:
    """Parse Section 1 (`## 1. 已确认的六百项决定`) into `{num: (topic, choice, req)}`."""
    parsed: dict[int, tuple[str, str, str]] = {}
    in_section_one = False
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not in_section_one:
            if line.startswith("## 1."):
                in_section_one = True
            continue
        if line.startswith("## "):
            break
        match = _DECISION_ROW_RE.match(line)
        if not match:
            continue
        num = int(match.group(1))
        if 1 <= num <= TOTAL_RSI_QUESTIONS and num not in parsed:
            parsed[num] = (
                match.group(2).strip(),
                match.group(3).strip(),
                match.group(4).strip(),
            )
    return parsed


def _fallback_row(number: int) -> tuple[str, str, str]:
    key_override = _FALLBACK_KEY_QUESTIONS.get(number)
    if key_override is not None:
        return key_override
    for start, end, theme, summary in _FALLBACK_ROUND_THEMES:
        if start <= number <= end:
            return (f"{theme}（Q{number}）", "已确认", summary)
    return (f"产品决定 Q{number}", "已确认", "已映射至对应 RSI 支柱模块与运行护栏。")


def _build_embedded_fallback_catalog() -> CatalogLoadResult:
    entries = tuple(
        _build_entry(num, *_fallback_row(num)) for num in range(1, TOTAL_RSI_QUESTIONS + 1)
    )
    return CatalogLoadResult(
        entries=entries,
        parsed_from_doc=False,
        source_mode="embedded_fallback",
        doc_path=None,
    )


def load_rsi600_catalog(doc_path: Path | str | None = None) -> CatalogLoadResult:
    """Load all 600 RSI product decisions from markdown doc or graceful embedded fallback.

    Always returns exactly 600 ordered entries (Q1..Q600). When ``docs/plans/2026-12-28-rwb-rsi.md``
    is absent or unreadable (e.g. minimal wheel install), returns the deterministic embedded
    fallback with ``parsed_from_doc=False``.
    """
    target = resolve_rsi_doc_path(doc_path)
    try:
        stat = target.stat()
    except OSError:
        log.info(
            "rsi600_catalog_doc_missing_using_fallback",
            extra={"doc_path": str(target)},
        )
        return _build_embedded_fallback_catalog()

    cache_key = (str(target.resolve()), stat.st_mtime_ns, stat.st_size)
    cached = _DOC_CACHE.get(cache_key)
    if cached is not None:
        return cached

    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        log.warning(
            "rsi600_catalog_doc_read_failed_using_fallback",
            extra={"doc_path": str(target), "error": str(exc)},
        )
        return _build_embedded_fallback_catalog()

    parsed_rows = _parse_section_one_from_markdown(text)
    if len(parsed_rows) != TOTAL_RSI_QUESTIONS:
        log.warning(
            "rsi600_catalog_doc_incomplete_using_fallback",
            extra={"doc_path": str(target), "parsed_count": len(parsed_rows)},
        )
        return _build_embedded_fallback_catalog()

    entries = tuple(
        _build_entry(num, *parsed_rows[num]) for num in range(1, TOTAL_RSI_QUESTIONS + 1)
    )
    try:
        display_path = target.resolve().relative_to(_repo_root().resolve()).as_posix()
    except ValueError:
        display_path = str(target)

    result = CatalogLoadResult(
        entries=entries,
        parsed_from_doc=True,
        source_mode="markdown_doc",
        doc_path=display_path,
    )
    if len(_DOC_CACHE) > 8:
        _DOC_CACHE.clear()
    _DOC_CACHE[cache_key] = result
    return result
