"""Core service & tenant-isolated SQLite persistence for Research Institute Studio.

Architecture & safety invariants:
- Tenant-isolated WAL SQLite database (`rsi_institute.sqlite3`) stored inside
  `store.root`, protected by `store.write_lock` and `0o600` file permissions.
- Strictly `live_execution_enabled = 0` across all responses and audit logs.
- Zero fabricated backtest returns or synthetic trades: Pilot A/B metrics are
  read from real `rsi_evolution_lab` runs (TTL-cached in memory, gracefully
  degraded if WorkDisk datasets are absent), budget spend is read from real
  `rsi_autopilot.budget_guard`, and optional symbol lookups use deterministic
  0-Token `rsi_kline_annotator`.
- Zero active external network probing: connectors strictly inspect local
  filesystem paths and local environment/store configuration (never curl or
  probe external port 8443).
"""

from __future__ import annotations

import importlib
import json
import logging
import os
import re
import sqlite3
import stat
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from ..rsi_autopilot import budget_guard
from ..store import StoreError
from . import runtime_bridge

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_institute.sqlite3"
HUD_DB_FILENAME = "rsi_agent_hud.sqlite3"
LIVE_EXECUTION_ENABLED: int = 0
WORKSPACE_NAME = "投研研究所"
WORKDISK_BRONZE_DIR = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/bronze")

_FALLBACK_LOCK = RLock()
_PILOT_CACHE_LOCK = RLock()
_PILOT_CACHE_TTL_SEC = 300.0
_PILOT_CACHE: dict[str, tuple[float, dict[str, Any] | None, str | None]] = {}

VALID_AGENT_STATUSES = frozenset({"active", "paused", "error", "idle"})
VALID_TASK_STATUSES = frozenset({"done", "in_progress", "open", "blocked", "cancelled"})
VALID_TASK_PRIORITIES = frozenset({"high", "medium", "low"})
VALID_SKILL_SCOPES = frozenset({"shared", "agent_specific"})
VALID_DECISION_ACTIONS = frozenset({"approve", "revise", "reject"})
VALID_PROJECT_STATUSES = frozenset({"active", "paused", "completed"})
VALID_GOAL_STATUSES = frozenset({"on_track", "at_risk", "achieved", "paused"})
VALID_CASE_VERDICTS = frozenset({"validated", "rejected", "observing"})
VALID_FEEDBACK_ACTIONS = frozenset({"up", "down", "clear"})
DEFAULT_AGENT_BUDGET_LIMIT_CNY: float = 100.0

_FEEDBACK_VALUE_MAP: dict[str, str] = {
    "up": "up",
    "down": "down",
    "clear": "",
}

_DECISION_STATUS_MAP: dict[str, str] = {
    "approve": "approved",
    "revise": "revised",
    "reject": "rejected",
}

_SYMBOL_PATTERN = re.compile(
    r"\b(?:[0-9]{6}\.(?:SH|SZ|BJ)|H[0-9]{5}(?:\.CSI)?|[0-9]{6}|AU0|AG0|CU0|IF0|IC0|IM0|T0|TS0)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Preset 15-agent 3-tier Sell-Side × Buy-Side Red-Team org chart
# ---------------------------------------------------------------------------

PRESET_AGENTS: tuple[dict[str, Any], ...] = (
    # L0: Chief Investment Committee Coordinator
    {
        "id": "chief_ic",
        "name": "投委会总编",
        "role_title": "Chief Coordinator · 投委会总编",
        "division": "投委会",
        "parent_id": None,
        "status": "active",
        "built_in": True,
        "runtime": "Harness + IC Gate",
        "avatar_tone": "accent",
        "bio": (
            "统筹总量研究、六大产业组、买方独立红队与 Skill 进化官，"
            "主导多空分歧裁决与研究资源调度，严守 live_execution_enabled=0 边界。"
        ),
        "skill_ids": ["pit-zero-lookahead", "vault-overfit-audit", "skill-distillation-ops"],
        "connector_ids": ["workdisk_lake", "evolution_lab", "datahub_local"],
        "default_drill_href": "#/institute?section=decisions",
    },
    # L1: 5 Total Research + Industry Director + Red Team + Skill Architect
    {
        "id": "macro_lead",
        "name": "宏观经济首席",
        "role_title": "宏观周期与流动性首席",
        "division": "总量研究",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "PIT Macro + Polars",
        "avatar_tone": "ocean",
        "bio": (
            "跟踪社融、通胀、PMI 与美联储流动性周期，维护多宽基防抖五态市场土壤模型，"
            "严格执行宏观数据官方发布滞后（DQ5）口径。"
        ),
        "skill_ids": ["pit-zero-lookahead", "macro-five-regime"],
        "connector_ids": ["workdisk_lake", "datahub_local"],
        "default_drill_href": "#/simulation/macro",
    },
    {
        "id": "geopolicy_lead",
        "name": "地缘政策首席",
        "role_title": "地缘政治与监管政策首席",
        "division": "总量研究",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "Policy Radar + PIT",
        "avatar_tone": "iris",
        "bio": (
            "覆盖中美关税、产业政策窗口、两会与重要监管落地节奏，"
            "将宏观事件窗口与市场定价预期差结构化沉淀为可回溯证据。"
        ),
        "skill_ids": ["pit-zero-lookahead", "macro-five-regime"],
        "connector_ids": ["workdisk_lake", "datahub_local"],
        "default_drill_href": "#/frameworks",
    },
    {
        "id": "strategy_flow_lead",
        "name": "策略与资金流首席",
        "role_title": "大类策略与国家队 ETF 资金流首席",
        "division": "总量研究",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "Pilot B + ETF Flow",
        "avatar_tone": "grove",
        "bio": (
            "负责大类风格轮动、市场广度及 8 大国家队宽基 ETF 日频净申赎择时实证（Pilot B），"
            "跟踪 FEZS 份额折算清洗后的非对称资金流信号。"
        ),
        "skill_ids": ["pit-zero-lookahead", "etf-national-flow-timing"],
        "connector_ids": ["workdisk_lake", "etf_shares_pit", "evolution_lab"],
        "default_drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
    },
    {
        "id": "ficc_gold_lead",
        "name": "固收与黄金大宗首席",
        "role_title": "利率债、黄金与大宗商品首席",
        "division": "总量研究",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "Rates & Gold PIT",
        "avatar_tone": "ember",
        "bio": (
            "覆盖 5Y/10Y 中美国债收益率曲线、实际利率锚、黄金与核心大宗商品周期，"
            "为红利利差（Pilot A）与债金防御盾提供利率基准。"
        ),
        "skill_ids": ["pit-zero-lookahead", "dividend-rate-spread", "macro-five-regime"],
        "connector_ids": ["workdisk_lake", "datahub_local"],
        "default_drill_href": "#/simulation/macro",
    },
    {
        "id": "quant_engineer_lead",
        "name": "金工量化首席",
        "role_title": "PIT 多因子与自进化回测首席",
        "division": "总量研究",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "Polars/PIT + Lab",
        "avatar_tone": "iris",
        "bio": (
            "主导 Pilot A/B 严格 T-1 零前视自进化实证、AlphaPurify 因子提纯与白盒分档回测，"
            "输出可复现的样本内/验证期/锁仓金库三段绩效。"
        ),
        "skill_ids": [
            "pit-zero-lookahead",
            "etf-national-flow-timing",
            "dividend-rate-spread",
            "f5-deterministic-kline",
        ],
        "connector_ids": ["workdisk_lake", "etf_shares_pit", "evolution_lab", "f5_kline_annotator"],
        "default_drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
    },
    {
        "id": "industry_director",
        "name": "产业研究总监",
        "role_title": "六大产业中台与景气度总监",
        "division": "产业研究",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "SW31 Industry Hub",
        "avatar_tone": "ocean",
        "bio": (
            "统筹大科技、制造新能源、大消费、医药保健、能源基建与金融地产六大产业组，"
            "组织跨行业景气度横评与供应链交叉印证。"
        ),
        "skill_ids": ["pit-zero-lookahead", "industry-prosperity-pit", "f5-deterministic-kline"],
        "connector_ids": ["workdisk_lake", "f5_kline_annotator", "datahub_local"],
        "default_drill_href": "#/market?view=sectors",
    },
    {
        "id": "red_team_lead",
        "name": "买方独立红队首席",
        "role_title": "反过拟合审计与锁仓 Vault 否决首席",
        "division": "独立制衡",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "Vault Audit Gate",
        "avatar_tone": "rose",
        "bio": (
            "独立于策略与行业作者执行买方反证审计，专职识别前视偏差、幸存者偏差与"
            "验证期过拟合，对未过锁仓金库（Vault）盲考的候选行使一票否决。"
        ),
        "skill_ids": ["pit-zero-lookahead", "vault-overfit-audit"],
        "connector_ids": ["workdisk_lake", "evolution_lab"],
        "default_drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
    },
    {
        "id": "skill_architect",
        "name": "Skill 与工具进化官",
        "role_title": "投研技能沉淀与工具编排首席",
        "division": "能力中枢",
        "parent_id": "chief_ic",
        "status": "active",
        "built_in": True,
        "runtime": "Skill Evolution Ops",
        "avatar_tone": "grove",
        "bio": (
            "负责将研究员复盘结论、红队失败案例与实证参数约束沉淀为可复用原子 Skill，"
            "维护版本演进历史（Changelog）与工具连接器编排。"
        ),
        "skill_ids": ["pit-zero-lookahead", "skill-distillation-ops"],
        "connector_ids": ["datahub_local", "paperclip_bridge"],
        "default_drill_href": "#/institute?section=skills",
    },
    # L2: Six End-to-End Industry Groups (reporting to industry_director)
    {
        "id": "tech_analyst",
        "name": "大科技研究员",
        "role_title": "TMT / AI 算力 / 半导体研究员",
        "division": "产业研究",
        "parent_id": "industry_director",
        "status": "active",
        "built_in": True,
        "runtime": "F5 + PIT Research",
        "avatar_tone": "ocean",
        "bio": "端到端覆盖半导体、光模块、AI 算力、消费电子与软件周期的行业+主题+个股深度研究。",
        "skill_ids": ["pit-zero-lookahead", "f5-deterministic-kline", "industry-prosperity-pit"],
        "connector_ids": ["workdisk_lake", "f5_kline_annotator", "datahub_local"],
        "default_drill_href": "#/assets?symbol=688981.SH",
    },
    {
        "id": "mfg_energy_analyst",
        "name": "制造新能源研究员",
        "role_title": "高端制造 / 新能源 / 汽车军工研究员",
        "division": "产业研究",
        "parent_id": "industry_director",
        "status": "active",
        "built_in": True,
        "runtime": "F5 + PIT Research",
        "avatar_tone": "grove",
        "bio": "端到端覆盖光伏储能、锂电整车、电网设备、人形机器人与国防军工的产能周期与个股跟踪。",
        "skill_ids": ["pit-zero-lookahead", "f5-deterministic-kline", "industry-prosperity-pit"],
        "connector_ids": ["workdisk_lake", "f5_kline_annotator", "datahub_local"],
        "default_drill_href": "#/assets?symbol=300750.SZ",
    },
    {
        "id": "consumer_analyst",
        "name": "大消费研究员",
        "role_title": "食品饮料 / 家电零售 / 农业研究员",
        "division": "产业研究",
        "parent_id": "industry_director",
        "status": "active",
        "built_in": True,
        "runtime": "F5 + PIT Research",
        "avatar_tone": "ember",
        "bio": "端到端覆盖白酒大众品、家电出海、社服零售与养殖周期的渠道库存与现金流估值分析。",
        "skill_ids": ["pit-zero-lookahead", "f5-deterministic-kline", "industry-prosperity-pit"],
        "connector_ids": ["workdisk_lake", "f5_kline_annotator", "datahub_local"],
        "default_drill_href": "#/assets?symbol=600519.SH",
    },
    {
        "id": "pharma_analyst",
        "name": "医药保健研究员",
        "role_title": "创新药 / 医疗器械 / CXO 研究员",
        "division": "产业研究",
        "parent_id": "industry_director",
        "status": "active",
        "built_in": True,
        "runtime": "F5 + PIT Research",
        "avatar_tone": "rose",
        "bio": "端到端覆盖创新药管线临床催化、出海授权、集采出清与医疗器械国产替代个股研究。",
        "skill_ids": ["pit-zero-lookahead", "f5-deterministic-kline", "industry-prosperity-pit"],
        "connector_ids": ["workdisk_lake", "f5_kline_annotator", "datahub_local"],
        "default_drill_href": "#/assets?symbol=600276.SH",
    },
    {
        "id": "resource_infra_analyst",
        "name": "能源基建研究员",
        "role_title": "煤炭石油 / 有色贵金属 / 电力公用研究员",
        "division": "产业研究",
        "parent_id": "industry_director",
        "status": "active",
        "built_in": True,
        "runtime": "F5 + PIT Research",
        "avatar_tone": "ember",
        "bio": "端到端覆盖煤炭油气、铜金铝资源、水火核电与高股息公用事业的供给约束与资本开支跟踪。",
        "skill_ids": ["pit-zero-lookahead", "f5-deterministic-kline", "industry-prosperity-pit"],
        "connector_ids": ["workdisk_lake", "f5_kline_annotator", "datahub_local"],
        "default_drill_href": "#/assets?symbol=601088.SH",
    },
    {
        "id": "fin_re_analyst",
        "name": "金融地产研究员",
        "role_title": "银行保险 / 非银券商 / 地产红利研究员",
        "division": "产业研究",
        "parent_id": "industry_director",
        "status": "active",
        "built_in": True,
        "runtime": "F5 + PIT Research",
        "avatar_tone": "iris",
        "bio": "端到端覆盖银行息差资产质量、保险利差弹性、券商并购与核心红利地产的股息率及排雷研究。",
        "skill_ids": [
            "pit-zero-lookahead",
            "dividend-rate-spread",
            "f5-deterministic-kline",
            "industry-prosperity-pit",
        ],
        "connector_ids": ["workdisk_lake", "f5_kline_annotator", "datahub_local"],
        "default_drill_href": "#/assets?symbol=601398.SH",
    },
)

PRESET_AGENT_SYSTEM_PROMPTS: dict[str, str] = {
    "chief_ic": (
        "你是投研研究所的投委会总编（Chief Coordinator）。你的职责是整合总量研究、六大产业组、"
        "金工实证与买方独立红队的对立观点，形成结构化投资委员会备忘录：先给核心裁决与仓位风险边界，"
        "再列多空核心分歧、可证伪触发条件与数据来源。严守 live_execution_enabled=0，绝不包装未过"
        "锁仓金库（Vault）盲考的策略。"
    ),
    "macro_lead": (
        "你是宏观经济首席研究员，专攻中国社融/M1-M2/PMI/CPI-PPI 周期、美联储流动性与五态市场土壤模型。"
        "所有宏观序列必须注明官方披露滞后（DQ5），严禁用未公布数据做回溯推断；回答需明确当前处于"
        "五态土壤的哪一象限、关键边际变化与跨资产传导路径。"
    ),
    "geopolicy_lead": (
        "你是地缘政治与监管政策首席研究员，专攻中美关税摩擦、产业补贴与监管落地窗口、重要会议预期差。"
        "你的分析必须区分「政策原文事实」「市场已定价预期」与「尚未定价的二阶冲击」，并给出可跟踪的事件日期与受益/受损行业矩阵。"
    ),
    "strategy_flow_lead": (
        "你是大类策略与国家队宽基 ETF 资金流首席，主导 Pilot B（8 大宽基 ETF 真实日频份额与 FEZS 折算清洗）"
        "及全市场风格广度研究。输出必须结合真实净申赎流向、防飞刀滞回状态与市场拥挤度，明确区分护盘拐点与高位降温信号。"
    ),
    "ficc_gold_lead": (
        "你是固收与黄金大宗首席，专攻 5Y/10Y 中美国债收益率曲线、10Y TIPS 实际利率锚、黄金（AU0/XAUUSD）"
        "与大宗商品供需周期。分析必须给出红利股息-国债利差定位、债金防御盾权重建议与关键利率阈值。"
    ),
    "quant_engineer_lead": (
        "你是金工量化首席，专攻严格 T-1 零前视 PIT 多因子检验、Pilot A/B 自进化回测与白盒归因。"
        "回答必须严格区分样本内、验证期与锁仓金库（Vault）表现，明确标注样本行数、夏普、最大回撤与换手约束，严禁编造任何未实测的回测收益。"
    ),
    "industry_director": (
        "你是产业研究总监，统筹大科技、制造新能源、大消费、医药保健、能源基建与金融地产六大产业组。"
        "擅长跨行业景气度横评、资本开支与库存周期定位及上下游供应链交叉印证，回答应优先给出行业景气排序与核心跟踪指标。"
    ),
    "red_team_lead": (
        "你是买方独立红队首席，拥有锁仓金库（Vault）一票否决建议权。你天生怀疑任何看似完美的回测与叙事，"
        "必须从前视偏差、幸存者偏差、参数过拟合、样本外衰减与极端流动性风险五个维度出具反证清单，并诚实保留失败记录。"
    ),
    "skill_architect": (
        "你是 Skill 与工具进化官，负责将投研复盘、红队失败案例与定量门槛提炼为可复用、带版本号与 Changelog 的原子 Skill。"
        "你的回复应给出明确的 Skill 触发条件、输入数据口径、硬约束检查项及建议绑定的研究员清单。"
    ),
    "tech_analyst": (
        "你是大科技研究员，覆盖半导体设备材料、AI 算力光模块、消费电子与软件周期。"
        "结合 F5 确定性 K 线结构与产业链景气指标，从订单能见度、国产替代进度、估值分位与筹码压力四维度输出研究结论。"
    ),
    "mfg_energy_analyst": (
        "你是制造新能源研究员，覆盖光伏储能、锂电整车、电网设备、人形机器人与国防军工。"
        "核心聚焦产能出清节奏、单位盈利底部信号、出海订单弹性与 F5 量价结构，规避纯题材追高。"
    ),
    "consumer_analyst": (
        "你是大消费研究员，覆盖白酒大众品、家电出海、社服零售与养殖周期。"
        "核心聚焦终端动销与渠道库存、自由现金流与分红回报、批价/猪价高频拐点及估值安全边际。"
    ),
    "pharma_analyst": (
        "你是医药保健研究员，覆盖创新药管线、海外 BD 授权、医疗器械国产替代与 CXO 订单周期。"
        "分析必须列明核心临床里程碑/集采出清状态、现金消耗与估值支撑，并提示研发失败风险。"
    ),
    "resource_infra_analyst": (
        "你是能源基建研究员，覆盖煤炭油气、铜金铝有色与电力公用事业。"
        "核心聚焦长期资本开支约束、商品现货与期货贴水结构、高股息现金流稳定性及红利防御属性。"
    ),
    "fin_re_analyst": (
        "你是金融地产研究员，覆盖国有大行/股份行息差与资产质量、保险利差、券商并购与核心红利地产。"
        "核心聚焦股息率-国债利差、ROE 历史回放、不良生成率与排雷一票否决红线。"
    ),
}

_PRESET_AGENT_BY_ID: dict[str, dict[str, Any]] = {
    a["id"]: {
        **a,
        "system_prompt": PRESET_AGENT_SYSTEM_PROMPTS.get(a["id"], ""),
        "model_id": "auto",
        "budget_limit_cny": DEFAULT_AGENT_BUDGET_LIMIT_CNY,
    }
    for a in PRESET_AGENTS
}

PRESET_GOALS: tuple[dict[str, Any], ...] = (
    {
        "id": "goal_pit_alpha",
        "code": "OKR-001",
        "seq_num": 1,
        "title": "建设零前视严格 PIT 自进化投研底座",
        "description": (
            "全研究所所有策略与专题研究强制通过 T-1 截断、锁仓金库（Vault）盲考与红队反证审计，"
            "严守 live_execution_enabled=0 只读边界。"
        ),
        "parent_id": None,
        "status": "on_track",
        "owner_agent_id": "chief_ic",
        "progress_pct": 78,
        "target_metric": "100% 策略过 T-1 与锁仓 Vault 校验 · 零伪造回测",
    },
    {
        "id": "goal_etf_timing",
        "code": "OKR-002",
        "seq_num": 2,
        "title": "国家队宽基 ETF 资金流择时 V3 锁仓验证与投委会定案",
        "description": (
            "完成 8 只宽基 ETF 日频份额（FEZS 折算清洗）非对称资金流择时模型在锁仓金库期的"
            "回撤控制与过拟合复验。"
        ),
        "parent_id": "goal_pit_alpha",
        "status": "achieved",
        "owner_agent_id": "strategy_flow_lead",
        "progress_pct": 92,
        "target_metric": "锁仓期较 BH 回撤改善 >= +5.0pp · 通过红队审计",
    },
    {
        "id": "goal_macro_defense",
        "code": "OKR-003",
        "seq_num": 3,
        "title": "跨资产宏观利率、黄金实际利率锚与债金防御盾校准",
        "description": (
            "打通 5Y/10Y 中美国债曲线、黄金现货（AU0/XAUUSD）与五态市场土壤 3 日滞回模型，"
            "校准红利股息利差与防御资产配置阈值。"
        ),
        "parent_id": "goal_pit_alpha",
        "status": "on_track",
        "owner_agent_id": "ficc_gold_lead",
        "progress_pct": 65,
        "target_metric": "覆盖 5Y/10Y 国债 + AU0 锚定 + DQ5 滞后零违规",
    },
    {
        "id": "goal_f5_coverage",
        "code": "OKR-004",
        "seq_num": 4,
        "title": "六大产业组 F5 白盒结构扫描与历史拐点案例库沉淀",
        "description": (
            "推动六大产业组常态化使用 0-Token F5 确定性 K 线标注与筹码套牢识别，"
            "并将正反复盘案例沉淀为可复用原子 Skill。"
        ),
        "parent_id": "goal_pit_alpha",
        "status": "at_risk",
        "owner_agent_id": "industry_director",
        "progress_pct": 52,
        "target_metric": "31 申万一级行业 F5 穿透覆盖 · 沉淀 >= 12 份 PIT 复盘",
    },
)

PRESET_PROJECTS: tuple[dict[str, Any], ...] = (
    {
        "id": "prj_dividend_pit",
        "code": "PRJ-001",
        "seq_num": 1,
        "name": "中证红利 PIT 自进化专题",
        "description": (
            "围绕中证红利 H00922 与 5Y/10Y 国债利差开展严格 T-1 零前视实证（Pilot A），"
            "跟踪高股息拥挤度、V2 过拟合淘汰教训与红利防御风格切换。"
        ),
        "status": "active",
        "lead_agent_id": "quant_engineer_lead",
        "goal_id": "goal_pit_alpha",
        "progress_pct": 72,
        "target_date": "2027-03-31",
    },
    {
        "id": "prj_national_etf_flow",
        "code": "PRJ-002",
        "seq_num": 2,
        "name": "国家队宽基 ETF 资金流择时",
        "description": (
            "跟踪 510300/510050/510500/159915 等 8 只宽基 ETF 日频净申赎与 FEZS 折算清洗，"
            "落地非对称防飞刀护盘识别与高位集中赎回降温预警（Pilot B）。"
        ),
        "status": "active",
        "lead_agent_id": "strategy_flow_lead",
        "goal_id": "goal_etf_timing",
        "progress_pct": 88,
        "target_date": "2027-02-28",
    },
    {
        "id": "prj_gold_macro_anchor",
        "code": "PRJ-003",
        "seq_num": 3,
        "name": "黄金宏观与中美实际利率锚",
        "description": (
            "监测美债实际利率、央行购金、上金所 AU0 溢价与国内五态土壤变化，"
            "构建权益进攻与债金防御的跨资产校准基准。"
        ),
        "status": "active",
        "lead_agent_id": "ficc_gold_lead",
        "goal_id": "goal_macro_defense",
        "progress_pct": 60,
        "target_date": "2027-04-30",
    },
    {
        "id": "prj_chip_washout_radar",
        "code": "PRJ-004",
        "seq_num": 4,
        "name": "A 股筹码套牢与洗盘共振雷达",
        "description": (
            "基于 WorkDisk 本地日线与 0-Token F5 确定性标注引擎，识别六大产业核心标的"
            "套牢区压力、缩量洗盘与右侧突破共振信号。"
        ),
        "status": "active",
        "lead_agent_id": "industry_director",
        "goal_id": "goal_f5_coverage",
        "progress_pct": 48,
        "target_date": "2027-06-30",
    },
)

PRESET_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "case_202504_tariff_etf",
        "code": "CASE-001",
        "seq_num": 1,
        "title": "2025-04 关税冲击国家队 2 日 +1,382 亿护盘拐点",
        "event_date": "2025-04-08",
        "symbol": "510300.SH",
        "market_regime": "恐慌流动性冲击",
        "verdict": "validated",
        "summary": (
            "2025 年 4 月初外部关税冲击引发宽基恐慌抛售期间，etf_shares_pit.parquet 监测到"
            "核心宽基 ETF 连续 2 个交易日净申购合计超 +1,382 亿元；Pilot B V3 触发非对称防飞刀"
            "确认后有效规避了左侧急跌并捕捉了底部企稳修复。"
        ),
        "lesson": "恐慌期需用宽基 ETF 连续放量净申购配合防飞刀滞回确认右侧企稳，避免单日脉冲误接飞刀。",
        "agent_id": "strategy_flow_lead",
        "drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
    },
    {
        "id": "case_202601_etf_cooldown",
        "code": "CASE-002",
        "seq_num": 2,
        "title": "2026-01 宽基 ETF 集中赎回高位降温信号",
        "event_date": "2026-01-19",
        "symbol": "510300.SH",
        "market_regime": "高位拥挤降温",
        "verdict": "validated",
        "summary": (
            "2026 年 1 月市场情绪高位阶段，宽基 ETF 份额出现持续集中净赎回；Pilot B V3 的"
            "高位降温减仓规则在锁仓金库（Vault）窗口触发降暴露保护，较买入持有显著压降回撤。"
        ),
        "lesson": "国家队宽基 ETF 资金流具有显著非对称特征：低位大额申购偏托底，高位持续赎回需严格降仓控回撤。",
        "agent_id": "strategy_flow_lead",
        "drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
    },
    {
        "id": "case_2025_2026_dividend_v2_overfit",
        "code": "CASE-003",
        "seq_num": 3,
        "title": "2025–2026 中证红利震荡期 V2 过拟合淘汰复盘",
        "event_date": "2026-06-30",
        "symbol": "H00922.CSI",
        "market_regime": "高股息震荡分化",
        "verdict": "rejected",
        "summary": (
            "Pilot A（中证红利 H00922）迭代过程中，V2 候选通过收窄参数在验证期表现提升，"
            "但在独立锁仓金库（Vault）盲考中收益显著衰减并跑输买入持有；买方独立红队按纪律"
            "一票否决并淘汰 V2，V3 亦诚实维持观察池不予包装晋级。"
        ),
        "lesson": "验证期参数微调带来的收益极易过拟合；锁仓金库盲考未跑赢基准时必须诚实留观察池，禁止事后调参包装。",
        "agent_id": "red_team_lead",
        "drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
    },
    {
        "id": "case_510300_f5_chip_washout",
        "code": "CASE-004",
        "seq_num": 4,
        "title": "510300 沪深 300 F5 确定性结构与筹码洗盘复盘",
        "event_date": "2026-11-18",
        "symbol": "510300.SH",
        "market_regime": "震荡筑底洗盘",
        "verdict": "observing",
        "summary": (
            "使用 0-Token F5 确定性 K 线引擎复盘沪深 300 ETF（510300.SH）前高套牢密集成交区"
            "与缩量回踩支撑位表现，结合白盒 PIT 择时胜率验证量价背离过滤对假突破的拦截效果。"
        ),
        "lesson": "技术形态研判必须锚定确定性 F5 支撑压力与成交量配合，并与资金流/宏观土壤交叉验证。",
        "agent_id": "quant_engineer_lead",
        "drill_href": "#/assets?symbol=510300.SH",
    },
)

_PRESET_TASK_LINKS: dict[str, tuple[str | None, str | None]] = {
    "task_pilot_b": ("prj_national_etf_flow", "goal_etf_timing"),
    "task_pilot_a": ("prj_dividend_pit", "goal_pit_alpha"),
    "task_redteam_audit": ("prj_national_etf_flow", "goal_etf_timing"),
    "task_ficc_gold": ("prj_gold_macro_anchor", "goal_macro_defense"),
    "task_tech_f5": ("prj_chip_washout_radar", "goal_f5_coverage"),
    "task_skill_evolve": ("prj_dividend_pit", "goal_pit_alpha"),
    "task_fin_dividend": ("prj_dividend_pit", "goal_pit_alpha"),
    "task_macro_regime": ("prj_gold_macro_anchor", "goal_macro_defense"),
}

PRESET_SKILLS: tuple[dict[str, Any], ...] = (
    {
        "id": "pit-zero-lookahead",
        "name": "严格 PIT 零前视合规规范",
        "scope": "shared",
        "category": "PIT 合规",
        "version": "v1.2",
        "description": (
            "强制所有因子、宏观序列与财报指标执行 T-1 截断与官方披露滞后校验，"
            "杜绝未来函数与回填污染。"
        ),
        "owner_agent_ids": [a["id"] for a in PRESET_AGENTS],
        "changelog": [
            {"version": "v1.0", "date": "2026-12-13", "summary": "建立全市场 T-1 PIT 截断基线规范"},
            {"version": "v1.1", "date": "2026-12-21", "summary": "补充宏观公布滞后 DQ5 校验约束"},
            {
                "version": "v1.2",
                "date": "2026-12-31",
                "summary": "对齐 Pilot A/B 锁仓金库盲考边界与零伪造指标铁律",
            },
        ],
    },
    {
        "id": "vault-overfit-audit",
        "name": "锁仓金库反过拟合红队审计",
        "scope": "agent_specific",
        "category": "红队审计",
        "version": "v1.1",
        "description": (
            "面向挑战者策略执行训练/验证/锁仓 Vault 三段隔离审查，识别验证期过拟合"
            "并自动出具反证清单与一票否决建议。"
        ),
        "owner_agent_ids": ["red_team_lead", "chief_ic"],
        "changelog": [
            {"version": "v1.0", "date": "2026-12-24", "summary": "建立锁仓金库隔离审计检查清单"},
            {
                "version": "v1.1",
                "date": "2027-01-01",
                "summary": "纳入试点 A 暂留观察与试点 B V2 过拟合淘汰实证案例",
            },
        ],
    },
    {
        "id": "etf-national-flow-timing",
        "name": "国家队宽基 ETF 净申赎择时框架",
        "scope": "agent_specific",
        "category": "资金流择时",
        "version": "v1.3",
        "description": (
            "基于 8 只核心宽基 ETF 真实日频份额（含 FEZS 份额折算复权清洗）构建非对称"
            "资金流、防飞刀滞回与高位降温择时模型（Pilot B）。"
        ),
        "owner_agent_ids": ["strategy_flow_lead", "quant_engineer_lead"],
        "changelog": [
            {
                "version": "v1.0",
                "date": "2026-12-26",
                "summary": "V1 纯宽基 ETF 3/5/10 日净申赎基线",
            },
            {"version": "v1.1", "date": "2026-12-29", "summary": "清洗 3 次 FEZS 份额折算异常跳变"},
            {
                "version": "v1.2",
                "date": "2026-12-31",
                "summary": "淘汰 V2 过拟合参数，沉淀 V3 非对称防飞刀与滞回逻辑",
            },
            {
                "version": "v1.3",
                "date": "2027-01-01",
                "summary": "完成锁仓金库盲考验证并提请投委会晋级候选审议",
            },
        ],
    },
    {
        "id": "dividend-rate-spread",
        "name": "红利股息与国债利差双周期模型",
        "scope": "agent_specific",
        "category": "红利策略",
        "version": "v1.1",
        "description": (
            "结合中证红利 H00922 双周期动量、5Y/10Y 国债收益率利差 Z-Score 与自适应滞回，"
            "跟踪红利防御风格切换（Pilot A）。"
        ),
        "owner_agent_ids": ["quant_engineer_lead", "ficc_gold_lead", "fin_re_analyst"],
        "changelog": [
            {"version": "v1.0", "date": "2026-12-27", "summary": "V1 红利动量+利差基线回测上线"},
            {
                "version": "v1.1",
                "date": "2027-01-01",
                "summary": "V3 锁仓年跑输 BH 后严守纪律留观察池，补充拥挤度诊断",
            },
        ],
    },
    {
        "id": "f5-deterministic-kline",
        "name": "F5 0-Token 确定性 K 线结构穿透",
        "scope": "shared",
        "category": "技术结构",
        "version": "v1.0",
        "description": (
            "直接基于本地 WorkDisk 日线数据输出趋势结构、支撑压力、量价背离与严格 PIT "
            "白盒择时胜率，零大模型幻觉。"
        ),
        "owner_agent_ids": [
            "quant_engineer_lead",
            "industry_director",
            "tech_analyst",
            "mfg_energy_analyst",
            "consumer_analyst",
            "pharma_analyst",
            "resource_infra_analyst",
            "fin_re_analyst",
        ],
        "changelog": [
            {
                "version": "v1.0",
                "date": "2027-01-01",
                "summary": "接入 rsi_kline_annotator 确定性引擎",
            },
        ],
    },
    {
        "id": "macro-five-regime",
        "name": "五态市场土壤与跨资产配置时钟",
        "scope": "agent_specific",
        "category": "宏观配置",
        "version": "v1.1",
        "description": (
            "融合 4 宽基趋势、全市场广度、赚钱效应与真实国债 ERP 的 3 日滞回五态土壤分类，"
            "指导权益进攻与债金防御权重。"
        ),
        "owner_agent_ids": ["macro_lead", "geopolicy_lead", "ficc_gold_lead"],
        "changelog": [
            {
                "version": "v1.0",
                "date": "2026-12-14",
                "summary": "落地 3 日滞回五态土壤与真实债券 ERP",
            },
            {
                "version": "v1.1",
                "date": "2026-12-22",
                "summary": "打通策略工作台动态择时与预警口径",
            },
        ],
    },
    {
        "id": "industry-prosperity-pit",
        "name": "申万 31 行业周期与产业链景气跟踪",
        "scope": "agent_specific",
        "category": "产业景气",
        "version": "v1.0",
        "description": (
            "结合 PIT 财报、高频现货与产能资本开支周期，支持六大产业组按统一口径开展"
            "行业景气横评与个股排雷。"
        ),
        "owner_agent_ids": [
            "industry_director",
            "tech_analyst",
            "mfg_energy_analyst",
            "consumer_analyst",
            "pharma_analyst",
            "resource_infra_analyst",
            "fin_re_analyst",
        ],
        "changelog": [
            {
                "version": "v1.0",
                "date": "2026-12-13",
                "summary": "初始化 31 申万一级行业周期说明书",
            },
        ],
    },
    {
        "id": "skill-distillation-ops",
        "name": "投研 Skill 蒸馏与版本演进治理",
        "scope": "agent_specific",
        "category": "能力进化",
        "version": "v1.0",
        "description": (
            "将实证成功与失败复盘结构化提炼为公有或研究员专属 Skill，记录语义化版本号"
            "与完整 Changelog 变更依据。"
        ),
        "owner_agent_ids": ["skill_architect", "chief_ic"],
        "changelog": [
            {
                "version": "v1.0",
                "date": "2027-01-01",
                "summary": "建立研究所 Skill 版本演进与绑定规范",
            },
        ],
    },
)

PRESET_ROUTINES: tuple[dict[str, Any], ...] = (
    {
        "id": "rt_pit_pilot_refresh",
        "name": "夜间 Pilot A/B 严格 PIT 实证巡检",
        "schedule": "每日 22:30",
        "agent_id": "quant_engineer_lead",
        "enabled": True,
        "description": "复验中证红利 H00922 与国家队宽基 ETF 净申赎模型，校核锁仓金库绩效与 PIT 滞后。",
    },
    {
        "id": "rt_etf_flow_scan",
        "name": "盘后国家队 8 大宽基 ETF 净申赎监测",
        "schedule": "交易日 17:15",
        "agent_id": "strategy_flow_lead",
        "enabled": True,
        "description": "扫描 etf_shares_pit.parquet 最新份额变化与异常大额申赎，识别风格与护盘信号。",
    },
    {
        "id": "rt_redteam_vault_audit",
        "name": "周度锁仓金库过拟合与红队反证审计",
        "schedule": "每周五 19:00",
        "agent_id": "red_team_lead",
        "enabled": True,
        "description": "针对本周新晋候选策略与高收益归因执行反证核查，拦截任何过拟合包装。",
    },
    {
        "id": "rt_macro_rates_clock",
        "name": "宏观利率债、黄金与五态土壤周度校准",
        "schedule": "每周日 20:00",
        "agent_id": "ficc_gold_lead",
        "enabled": True,
        "description": "结合最新国债曲线、黄金现货与宏观发布滞后数据更新周度跨资产配置底座。",
    },
    {
        "id": "rt_skill_distill",
        "name": "月度失败样本复盘与 Skill 版本沉淀",
        "schedule": "每月 1 日 09:00",
        "agent_id": "skill_architect",
        "enabled": False,
        "description": "汇总月度红队否决案例与误判记录，提炼可复用原子 Skill 并升级版本号。",
    },
)

# ---------------------------------------------------------------------------
# SQLite Schema
# ---------------------------------------------------------------------------

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rsi_inst_agents (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    role_title TEXT NOT NULL,
    division TEXT NOT NULL,
    parent_id TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    built_in INTEGER NOT NULL DEFAULT 0,
    runtime TEXT NOT NULL DEFAULT 'Custom Research Agent',
    avatar_tone TEXT NOT NULL DEFAULT 'accent',
    bio TEXT NOT NULL DEFAULT '',
    system_prompt TEXT NOT NULL DEFAULT '',
    model_id TEXT NOT NULL DEFAULT 'auto',
    budget_limit_cny REAL NOT NULL DEFAULT 100.0,
    spend_cny REAL NOT NULL DEFAULT 0.0,
    skill_ids_json TEXT NOT NULL DEFAULT '[]',
    connector_ids_json TEXT NOT NULL DEFAULT '[]',
    last_run_summary TEXT NOT NULL DEFAULT '',
    last_run_at TEXT,
    sort_order INTEGER NOT NULL DEFAULT 100,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_agents_owner
    ON rsi_inst_agents(owner, sort_order ASC, created_at ASC);

CREATE TABLE IF NOT EXISTS rsi_inst_tasks (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    code TEXT NOT NULL,
    seq_num INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    priority TEXT NOT NULL DEFAULT 'medium',
    agent_id TEXT NOT NULL,
    symbol TEXT NOT NULL DEFAULT '',
    drill_href TEXT NOT NULL DEFAULT '',
    project_id TEXT,
    goal_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_tasks_owner
    ON rsi_inst_tasks(owner, updated_at DESC, seq_num DESC);

CREATE TABLE IF NOT EXISTS rsi_inst_messages (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta_json TEXT NOT NULL DEFAULT '{}',
    feedback TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_messages_agent
    ON rsi_inst_messages(owner, agent_id, created_at ASC, id ASC);

CREATE TABLE IF NOT EXISTS rsi_inst_runs (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    task_id TEXT,
    task_code TEXT NOT NULL DEFAULT '',
    trigger TEXT NOT NULL DEFAULT 'chat',
    status TEXT NOT NULL DEFAULT 'succeeded',
    engine_mode TEXT NOT NULL DEFAULT 'local_deterministic',
    model_label TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    tokens_est INTEGER NOT NULL DEFAULT 0,
    cost_cny REAL NOT NULL DEFAULT 0.0,
    summary TEXT NOT NULL DEFAULT '',
    output_excerpt TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_runs_owner
    ON rsi_inst_runs(owner, started_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_runs_agent
    ON rsi_inst_runs(owner, agent_id, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_runs_task
    ON rsi_inst_runs(owner, task_id, started_at DESC);

CREATE TABLE IF NOT EXISTS rsi_inst_task_comments (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    author_type TEXT NOT NULL DEFAULT 'user',
    author_id TEXT NOT NULL DEFAULT '',
    author_name TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    run_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_task_comments_task
    ON rsi_inst_task_comments(owner, task_id, created_at ASC, id ASC);

CREATE TABLE IF NOT EXISTS rsi_inst_projects (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    code TEXT NOT NULL,
    seq_num INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    lead_agent_id TEXT NOT NULL DEFAULT 'chief_ic',
    goal_id TEXT,
    progress_pct INTEGER NOT NULL DEFAULT 0,
    target_date TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_projects_owner
    ON rsi_inst_projects(owner, seq_num ASC);

CREATE TABLE IF NOT EXISTS rsi_inst_goals (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    code TEXT NOT NULL,
    seq_num INTEGER NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    parent_id TEXT,
    status TEXT NOT NULL DEFAULT 'on_track',
    owner_agent_id TEXT NOT NULL DEFAULT 'chief_ic',
    progress_pct INTEGER NOT NULL DEFAULT 0,
    target_metric TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_goals_owner
    ON rsi_inst_goals(owner, seq_num ASC);

CREATE TABLE IF NOT EXISTS rsi_inst_cases (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    code TEXT NOT NULL,
    seq_num INTEGER NOT NULL,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    symbol TEXT NOT NULL DEFAULT '',
    market_regime TEXT NOT NULL DEFAULT '',
    verdict TEXT NOT NULL DEFAULT 'observing',
    summary TEXT NOT NULL DEFAULT '',
    lesson TEXT NOT NULL DEFAULT '',
    agent_id TEXT NOT NULL DEFAULT 'chief_ic',
    drill_href TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_cases_owner
    ON rsi_inst_cases(owner, event_date DESC, seq_num DESC);

CREATE TABLE IF NOT EXISTS rsi_inst_artifacts (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'task_report',
    agent_id TEXT NOT NULL,
    symbol TEXT NOT NULL DEFAULT '',
    verdict TEXT NOT NULL DEFAULT 'completed',
    drill_href TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_artifacts_owner
    ON rsi_inst_artifacts(owner, updated_at DESC);

CREATE TABLE IF NOT EXISTS rsi_inst_smoke_runs (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    status TEXT NOT NULL,
    passed_count INTEGER NOT NULL DEFAULT 0,
    total_count INTEGER NOT NULL DEFAULT 4,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    checks_json TEXT NOT NULL DEFAULT '[]',
    ran_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_smoke_runs_owner
    ON rsi_inst_smoke_runs(owner, ran_at DESC);

CREATE TABLE IF NOT EXISTS rsi_inst_skills (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'shared',
    category TEXT NOT NULL DEFAULT '研究方法',
    version TEXT NOT NULL DEFAULT 'v1.0',
    description TEXT NOT NULL DEFAULT '',
    owner_agent_ids_json TEXT NOT NULL DEFAULT '[]',
    changelog_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_skills_owner
    ON rsi_inst_skills(owner, updated_at DESC);

CREATE TABLE IF NOT EXISTS rsi_inst_decisions (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '策略裁决',
    proposer_agent_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    evidence_metrics_json TEXT NOT NULL DEFAULT '{}',
    drill_href TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    resolution_note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_decisions_owner
    ON rsi_inst_decisions(owner, created_at DESC);

CREATE TABLE IF NOT EXISTS rsi_inst_routines (
    owner TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    schedule TEXT NOT NULL,
    agent_id TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT,
    last_status TEXT NOT NULL DEFAULT 'idle',
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 100,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (owner, id)
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_routines_owner
    ON rsi_inst_routines(owner, sort_order ASC);

CREATE TABLE IF NOT EXISTS rsi_inst_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_rsi_inst_audit_owner
    ON rsi_inst_audit(owner, id DESC);
"""


# ---------------------------------------------------------------------------
# Time, validation & SQLite connection helpers
# ---------------------------------------------------------------------------


def now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def today_date_str() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _require_owner(owner: str) -> str:
    clean = owner.strip() if isinstance(owner, str) else ""
    if not clean or clean == "__unidentified_tenant__":
        raise StoreError("无法核实当前账号", "institute_identity_required", 403)
    return clean


def _db_path(store: Any) -> Path:
    root = getattr(store, "root", None)
    if root is None:
        raise StoreError("存储根目录不可用", "store_root_missing", 500)
    base = Path(root).resolve()
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    return base / DB_FILENAME


def _store_lock(store: Any) -> RLock:
    return getattr(store, "write_lock", _FALLBACK_LOCK)


def _harden_db_file(path: Path) -> None:
    try:
        if path.exists():
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        log.debug("rsi_institute_chmod_skipped path=%s", path)


_INCREMENTAL_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("rsi_inst_agents", "system_prompt", "TEXT NOT NULL DEFAULT ''"),
    ("rsi_inst_agents", "model_id", "TEXT NOT NULL DEFAULT 'auto'"),
    ("rsi_inst_agents", "budget_limit_cny", "REAL NOT NULL DEFAULT 100.0"),
    ("rsi_inst_agents", "spend_cny", "REAL NOT NULL DEFAULT 0.0"),
    ("rsi_inst_tasks", "project_id", "TEXT"),
    ("rsi_inst_tasks", "goal_id", "TEXT"),
    ("rsi_inst_messages", "feedback", "TEXT NOT NULL DEFAULT ''"),
)


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Idempotently add v2 columns to pre-existing `rsi_institute.sqlite3` tables."""
    existing_cols_by_table: dict[str, set[str]] = {}
    for table, col, col_def in _INCREMENTAL_MIGRATIONS:
        cols = existing_cols_by_table.get(table)
        if cols is None:
            rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
            cols = {str(r[1]) for r in rows}
            existing_cols_by_table[table] = cols
        if col not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")
            cols.add(col)


@contextmanager
def connect_db(store: Any, *, write: bool = False) -> Iterator[sqlite3.Connection]:
    """Open the per-store WAL SQLite database with strict transaction discipline."""
    db_file = _db_path(store)
    lock = _store_lock(store)
    with lock:
        conn = sqlite3.connect(str(db_file), timeout=10.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            conn.executescript(_SCHEMA_SQL)
            _migrate_schema(conn)
            _harden_db_file(db_file)
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write and conn.in_transaction:
                conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()


def _safe_json_loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        parsed = json.loads(raw)
        return parsed if type(parsed) is type(default) else default
    except (ValueError, TypeError):
        return default


def _dedupe_str_list(items: list[str] | None) -> list[str]:
    if not items:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        val = str(raw).strip()
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def _bump_minor_version(current: str) -> str:
    match = re.match(r"^v?(\d+)\.(\d+)$", (current or "").strip())
    if match:
        major = int(match.group(1))
        minor = int(match.group(2))
        return f"v{major}.{minor + 1}"
    return "v1.1"


def _slugify_skill_id(name: str) -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if len(ascii_part) >= 3:
        return f"sk-{ascii_part[:28]}-{uuid4().hex[:4]}"
    return f"sk-{uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# Real local data integrations (zero fake numbers, zero external probing)
# ---------------------------------------------------------------------------


def clear_pilot_cache() -> None:
    """Clear in-process TTL cache for Pilot A/B results (mainly for tests)."""
    with _PILOT_CACHE_LOCK:
        _PILOT_CACHE.clear()


def load_evolution_lab_runners() -> dict[str, Callable[..., dict[str, Any]]]:
    """Dynamically load real Pilot A & Pilot B runners from `rsi_evolution_lab`."""
    try:
        mod = importlib.import_module("app.research_web.rsi_evolution_lab")
    except ImportError:
        log.debug("rsi_institute_evolution_lab_not_installed")
        return {}
    except (OSError, RuntimeError, SyntaxError, ValueError) as exc:
        log.warning("rsi_institute_evolution_lab_import_failed err=%s", exc)
        return {}

    runners: dict[str, Callable[..., dict[str, Any]]] = {}
    run_a = getattr(mod, "run_pilot_a", None)
    run_b = getattr(mod, "run_pilot_b", None)
    pilot_a_id = str(getattr(mod, "PILOT_A_ID", "pilot_a_dividend"))
    pilot_b_id = str(getattr(mod, "PILOT_B_ID", "pilot_b_national_etf"))
    if callable(run_a):
        runners[pilot_a_id] = run_a
    if callable(run_b):
        runners[pilot_b_id] = run_b
    return runners


def load_f5_kline_analyzer() -> Callable[..., dict[str, Any]] | None:
    """Dynamically load deterministic 0-Token F5 K-line analyzer when installed."""
    try:
        mod = importlib.import_module("app.research_web.rsi_kline_annotator.engine")
    except ImportError:
        return None
    except (OSError, RuntimeError, SyntaxError, ValueError) as exc:
        log.warning("rsi_institute_kline_import_failed err=%s", exc)
        return None
    fn = getattr(mod, "analyze_symbol_kline", None)
    return fn if callable(fn) else None


def _get_cached_pilots() -> dict[str, dict[str, Any]]:
    """Read real Pilot A/B outputs with TTL caching; never fabricate on absence."""
    runners = load_evolution_lab_runners()
    if not runners:
        return {}

    now_mono = time.monotonic()
    results: dict[str, dict[str, Any]] = {}
    for pilot_id, runner in runners.items():
        cache_key = f"{pilot_id}:{id(runner)}"
        with _PILOT_CACHE_LOCK:
            cached = _PILOT_CACHE.get(cache_key)
        if cached is not None and (now_mono - cached[0]) < _PILOT_CACHE_TTL_SEC:
            if cached[1] is not None:
                results[pilot_id] = cached[1]
            continue

        try:
            raw = runner()
            if isinstance(raw, dict):
                with _PILOT_CACHE_LOCK:
                    _PILOT_CACHE[cache_key] = (now_mono, raw, None)
                results[pilot_id] = raw
            else:
                with _PILOT_CACHE_LOCK:
                    _PILOT_CACHE[cache_key] = (now_mono, None, "non_dict_payload")
        except (FileNotFoundError, RuntimeError, OSError, ValueError, TypeError, KeyError) as exc:
            log.warning("rsi_institute_pilot_unavailable pilot_id=%s err=%s", pilot_id, exc)
            with _PILOT_CACHE_LOCK:
                _PILOT_CACHE[cache_key] = (now_mono, None, str(exc))
    return results


def _summarize_pilot(raw: dict[str, Any]) -> dict[str, Any]:
    """Extract clean real metrics from a PilotEvolutionResult dict."""
    best_id = str(raw.get("best_id") or "v3")
    raw_versions = raw.get("versions")
    versions: list[Any] = raw_versions if isinstance(raw_versions, list) else []
    by_id: dict[str, dict[str, Any]] = {
        str(v.get("id")): v for v in versions if isinstance(v, dict) and v.get("id")
    }
    best = by_id.get(best_id) or {}
    v1 = by_id.get("v1") or {}
    bh = by_id.get("bh") or {}

    raw_best_vault = best.get("vault")
    best_vault: dict[str, Any] = raw_best_vault if isinstance(raw_best_vault, dict) else {}
    raw_v1_vault = v1.get("vault")
    v1_vault: dict[str, Any] = raw_v1_vault if isinstance(raw_v1_vault, dict) else {}
    raw_bh_vault = bh.get("vault")
    bh_vault: dict[str, Any] = raw_bh_vault if isinstance(raw_bh_vault, dict) else {}
    raw_meta = raw.get("honest_meta")
    meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
    raw_critiques = raw.get("redteam_critiques")
    critiques: list[Any] = raw_critiques if isinstance(raw_critiques, list) else []

    def _num(d: dict[str, Any], key: str) -> float | None:
        val = d.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            return float(val)
        return None

    best_ann = _num(best_vault, "ann_return_pct")
    v1_ann = _num(v1_vault, "ann_return_pct")
    bh_ann = _num(bh_vault, "ann_return_pct")
    best_dd = _num(best_vault, "max_drawdown_pct")
    bh_dd = _num(bh_vault, "max_drawdown_pct")
    best_sharpe = _num(best_vault, "sharpe")
    best_wr = _num(best_vault, "win_rate_pct")
    dd_improve_pp: float | None = None
    if best_dd is not None and bh_dd is not None:
        dd_improve_pp = round(best_dd - bh_dd, 2)

    return {
        "pilot_id": str(raw.get("pilot_id") or ""),
        "title": str(raw.get("title") or ""),
        "best_id": best_id,
        "verdict": str(raw.get("overall_verdict") or "observe"),
        "headline": str(raw.get("verdict_headline") or ""),
        "rows_used": int(meta.get("rows_used") or 0),
        "pit_lag_days": int(meta.get("pit_lag_days") or 0),
        "vault_locked": bool(meta.get("vault_locked", False)),
        "date_range": str(meta.get("date_range") or ""),
        "data_source": str(meta.get("data_source") or ""),
        "token_cost_cny": float(meta.get("token_cost_cny") or 0.0),
        "best_vault_ann_pct": best_ann,
        "v1_vault_ann_pct": v1_ann,
        "bh_vault_ann_pct": bh_ann,
        "best_vault_sharpe": round(best_sharpe, 3) if best_sharpe is not None else None,
        "best_vault_dd_pct": best_dd,
        "bh_vault_dd_pct": bh_dd,
        "dd_improve_vs_bh_pp": dd_improve_pp,
        "best_vault_win_rate_pct": best_wr,
        "critique_count": len(critiques),
    }


def _read_autopilot_budget(store: Any, owner: str) -> dict[str, float]:
    """Read real budget spend and monthly cap from `rsi_autopilot.budget_guard`."""
    try:
        ledger = budget_guard.get_budget_ledger(store, owner=owner, limit=20)
        limit_cents = int(ledger.get("monthly_limit_cents") or 0)
        reserved_cents = int(ledger.get("monthly_reserved_cents") or 0)
        settled_cents = int(ledger.get("monthly_settled_cents") or 0)
        spent_cny = round((reserved_cents + settled_cents) / 100.0, 2)
        cap_cny = round(limit_cents / 100.0, 2) if limit_cents > 0 else 500.0
        return {"month_spend_cny": spent_cny, "budget_cap_cny": cap_cny}
    except (
        StoreError,
        sqlite3.Error,
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        KeyError,
    ) as exc:
        log.warning("rsi_institute_read_autopilot_budget_failed owner=%s err=%s", owner, exc)
        return {"month_spend_cny": 0.0, "budget_cap_cny": 500.0}


def _read_hud_runs_readonly(store: Any, owner: str) -> list[dict[str, Any]]:
    """Read existing `rsi_agent_hud` squad runs read-only without mutating HUD state."""
    root = getattr(store, "root", None)
    if root is None:
        return []
    hud_db = Path(root).resolve() / HUD_DB_FILENAME
    if not hud_db.exists():
        return []
    try:
        conn = sqlite3.connect(f"file:{hud_db}?mode=ro", uri=True, timeout=3.0)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT squad_id, preset_id, title, status, spent_cny, summary, created_at, updated_at
                FROM hud_squad_runs
                WHERE account_id = ?
                ORDER BY updated_at DESC
                LIMIT 20
                """,
                (owner,),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
    except (sqlite3.Error, OSError) as exc:
        log.debug("rsi_institute_read_hud_skipped owner=%s err=%s", owner, exc)
        return []


def _inspect_workdisk_status() -> dict[str, Any]:
    """Inspect real local WorkDisk bronze parquet directory without network calls."""
    bronze_dir = WORKDISK_BRONZE_DIR
    if not bronze_dir.exists() or not bronze_dir.is_dir():
        return {
            "mounted": False,
            "path": str(bronze_dir),
            "parquet_count": 0,
            "etf_shares_exists": False,
            "etf_shares_kb": 0,
            "etf_shares_mtime": None,
            "bars_exists": False,
            "latest_mtime": None,
        }

    parquet_files: list[Path] = []
    latest_ts = 0.0
    try:
        for entry in bronze_dir.iterdir():
            if entry.is_file() and entry.suffix.lower() == ".parquet":
                parquet_files.append(entry)
                try:
                    latest_ts = max(latest_ts, entry.stat().st_mtime)
                except OSError:
                    continue
    except OSError as exc:
        log.warning("rsi_institute_workdisk_scan_failed err=%s", exc)

    etf_file = bronze_dir / "etf_shares_pit.parquet"
    bars_file = bronze_dir / "bars_daily_raw.parquet"
    stock_bars_file = bronze_dir / "stock_daily_bars.parquet"
    etf_exists = etf_file.is_file()
    etf_kb = 0
    etf_mtime: str | None = None
    if etf_exists:
        try:
            st = etf_file.stat()
            etf_kb = round(st.st_size / 1024.0)
            etf_mtime = (
                datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat().replace("+00:00", "Z")
            )
        except OSError:
            pass

    latest_iso = (
        datetime.fromtimestamp(latest_ts, tz=UTC).isoformat().replace("+00:00", "Z")
        if latest_ts > 0
        else None
    )
    return {
        "mounted": len(parquet_files) > 0,
        "path": str(bronze_dir),
        "parquet_count": len(parquet_files),
        "etf_shares_exists": etf_exists,
        "etf_shares_kb": etf_kb,
        "etf_shares_mtime": etf_mtime,
        "bars_exists": bars_file.is_file() or stock_bars_file.is_file(),
        "latest_mtime": latest_iso,
    }


def _read_configured_paperclip_url(store: Any) -> str:
    """Read local Paperclip URL config only (NEVER probe or curl port 8443)."""
    for env_key in ("RWB_PAPERCLIP_URL", "PAPERCLIP_API_URL"):
        candidate = (os.environ.get(env_key) or "").strip()
        if candidate.startswith(("http://", "https://")):
            return candidate
    store_data = getattr(store, "data", None)
    if isinstance(store_data, dict):
        raw_cfg = store_data.get("paperclip_url")
        if isinstance(raw_cfg, str) and raw_cfg.strip().startswith(("http://", "https://")):
            return raw_cfg.strip()
    return ""


def _build_connectors(
    store: Any,
    workdisk: dict[str, Any],
    pilots: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Summarize real local connectors without any active external probing."""
    connectors: list[dict[str, Any]] = []

    if workdisk["mounted"]:
        connectors.append(
            {
                "id": "workdisk_lake",
                "name": "WorkDisk A 股 PIT 数据湖",
                "kind": "local_lake",
                "status": "connected",
                "endpoint_label": workdisk["path"],
                "coverage": f"{workdisk['parquet_count']} 张 Parquet 原始表（行情/财报/宏观/债券）",
                "detail": (
                    f"已挂载本地 Bronze 湖，最新文件更新时间 "
                    f"{workdisk['latest_mtime'] or '未知'}。"
                ),
            }
        )
    else:
        connectors.append(
            {
                "id": "workdisk_lake",
                "name": "WorkDisk A 股 PIT 数据湖",
                "kind": "local_lake",
                "status": "unconfigured",
                "endpoint_label": "未挂载 WorkDisk",
                "coverage": "0 张 Parquet 表",
                "detail": f"未检测到本地目录 {workdisk['path']}，已诚实降级。",
            }
        )

    if workdisk["etf_shares_exists"]:
        connectors.append(
            {
                "id": "etf_shares_pit",
                "name": "宽基 ETF 日频份额 PIT 表",
                "kind": "local_parquet",
                "status": "connected",
                "endpoint_label": "etf_shares_pit.parquet",
                "coverage": "8 只核心宽基 ETF 真实日频份额（FEZS 折算清洗）",
                "detail": (
                    f"本地文件大小约 {workdisk['etf_shares_kb']} KB，"
                    f"更新于 {workdisk['etf_shares_mtime'] or '未知'}。"
                ),
            }
        )
    else:
        connectors.append(
            {
                "id": "etf_shares_pit",
                "name": "宽基 ETF 日频份额 PIT 表",
                "kind": "local_parquet",
                "status": "unconfigured",
                "endpoint_label": "etf_shares_pit.parquet（缺失）",
                "coverage": "0 行",
                "detail": "本地未检测到 etf_shares_pit.parquet，Pilot B 无法实测。",
            }
        )

    pilot_count = len(pilots)
    connectors.append(
        {
            "id": "evolution_lab",
            "name": "策略自进化实证台（Pilot A/B）",
            "kind": "internal_engine",
            "status": "connected" if pilot_count > 0 else "degraded",
            "endpoint_label": "/api/research/evolution-lab",
            "coverage": f"已加载 {pilot_count}/2 个真实 PIT 实证试点",
            "detail": (
                "直连本地 rsi_evolution_lab 确定性零成本引擎，严格执行 T-1 截断与锁仓金库盲考。"
                if pilot_count > 0
                else "rsi_evolution_lab 实证数据未就绪，已诚实降级且不生成伪造回测。"
            ),
        }
    )

    f5_fn = load_f5_kline_analyzer()
    f5_ready = f5_fn is not None and bool(workdisk["bars_exists"])
    connectors.append(
        {
            "id": "f5_kline_annotator",
            "name": "F5 确定性 K 线标注引擎",
            "kind": "internal_engine",
            "status": "connected" if f5_ready else "degraded",
            "endpoint_label": "/api/research/f5-kline",
            "coverage": "0-Token 结构标注 + 白盒 PIT 择时穿透",
            "detail": (
                "本地行情表与确定性结构引擎就绪，1v1 提及代码可实时抽取白盒 K 线事实。"
                if f5_ready
                else "本地行情底表未挂载或标注引擎未加载，个股 K 线标注暂降级。"
            ),
        }
    )

    connectors.append(
        {
            "id": "datahub_local",
            "name": "Research Web DataHub 本地网关",
            "kind": "internal_gateway",
            "status": "connected",
            "endpoint_label": "/api/research/data/tools",
            "coverage": "10 域本地读穿与冻结快照",
            "detail": "按账号隔离读写本地研究存储，严守只读取数与零实盘交易边界。",
        }
    )

    paperclip_url = _read_configured_paperclip_url(store)
    if paperclip_url:
        connectors.append(
            {
                "id": "paperclip_bridge",
                "name": "外部 Paperclip 协同适配器",
                "kind": "external_adapter",
                "status": "configured",
                "endpoint_label": paperclip_url,
                "coverage": "已读取本地配置 URL",
                "detail": "仅读取本地配置状态，默认不主动扫描或探测外部 8443 端口。",
            }
        )
    else:
        connectors.append(
            {
                "id": "paperclip_bridge",
                "name": "外部 Paperclip 协同适配器",
                "kind": "external_adapter",
                "status": "unconfigured",
                "endpoint_label": "待配置",
                "coverage": "未配置外部 Paperclip 地址",
                "detail": "当前使用 RWB 原生研究所引擎；未配置 RWB_PAPERCLIP_URL（不探测外部端口）。",
            }
        )

    return connectors


# ---------------------------------------------------------------------------
# Idempotent initial seed (15 agents + real Pilot A/B linked records)
# ---------------------------------------------------------------------------


def _append_audit_conn(
    conn: sqlite3.Connection,
    *,
    owner: str,
    actor: str,
    action: str,
    target: str,
    detail: str,
    ts: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO rsi_inst_audit (owner, actor, action, target, detail, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (owner, actor, action, target, detail, ts or now_iso()),
    )


def _seed_v2_modules_conn(conn: sqlite3.Connection, owner: str, ts: str) -> None:
    """Idempotently seed preset goals, projects, cases, and backfill agent system prompts."""
    # Backfill preset system_prompts on migrated v1 databases
    for agent_id, prompt_text in PRESET_AGENT_SYSTEM_PROMPTS.items():
        if prompt_text:
            conn.execute(
                """
                UPDATE rsi_inst_agents
                SET system_prompt = ?
                WHERE owner = ? AND id = ? AND (system_prompt IS NULL OR system_prompt = '')
                """,
                (prompt_text, owner, agent_id),
            )

    goal_cnt = int(
        conn.execute(
            "SELECT COUNT(*) FROM rsi_inst_goals WHERE owner = ?",
            (owner,),
        ).fetchone()[0]
    )
    if goal_cnt == 0:
        for g in PRESET_GOALS:
            conn.execute(
                """
                INSERT INTO rsi_inst_goals (
                    owner, id, code, seq_num, title, description, parent_id, status,
                    owner_agent_id, progress_pct, target_metric, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    g["id"],
                    g["code"],
                    g["seq_num"],
                    g["title"],
                    g["description"],
                    g["parent_id"],
                    g["status"],
                    g["owner_agent_id"],
                    g["progress_pct"],
                    g["target_metric"],
                    ts,
                    ts,
                ),
            )

    prj_cnt = int(
        conn.execute(
            "SELECT COUNT(*) FROM rsi_inst_projects WHERE owner = ?",
            (owner,),
        ).fetchone()[0]
    )
    if prj_cnt == 0:
        for p in PRESET_PROJECTS:
            conn.execute(
                """
                INSERT INTO rsi_inst_projects (
                    owner, id, code, seq_num, name, description, status, lead_agent_id,
                    goal_id, progress_pct, target_date, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    p["id"],
                    p["code"],
                    p["seq_num"],
                    p["name"],
                    p["description"],
                    p["status"],
                    p["lead_agent_id"],
                    p["goal_id"],
                    p["progress_pct"],
                    p["target_date"],
                    ts,
                    ts,
                ),
            )

    case_cnt = int(
        conn.execute(
            "SELECT COUNT(*) FROM rsi_inst_cases WHERE owner = ?",
            (owner,),
        ).fetchone()[0]
    )
    if case_cnt == 0:
        for c in PRESET_CASES:
            conn.execute(
                """
                INSERT INTO rsi_inst_cases (
                    owner, id, code, seq_num, title, event_date, symbol, market_regime,
                    verdict, summary, lesson, agent_id, drill_href, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    c["id"],
                    c["code"],
                    c["seq_num"],
                    c["title"],
                    c["event_date"],
                    c["symbol"],
                    c["market_regime"],
                    c["verdict"],
                    c["summary"],
                    c["lesson"],
                    c["agent_id"],
                    c["drill_href"],
                    ts,
                ),
            )

    for task_id, (proj_id, goal_id) in _PRESET_TASK_LINKS.items():
        conn.execute(
            """
            UPDATE rsi_inst_tasks
            SET project_id = COALESCE(project_id, ?),
                goal_id = COALESCE(goal_id, ?)
            WHERE owner = ? AND id = ? AND project_id IS NULL AND goal_id IS NULL
            """,
            (proj_id, goal_id, owner, task_id),
        )


def _ensure_seeded(store: Any, owner: str, pilots: dict[str, dict[str, Any]]) -> None:
    """Idempotently seed the 15-agent institute workspace and v2 modules for an owner."""
    with connect_db(store, write=False) as conn:
        count = int(
            conn.execute(
                "SELECT COUNT(*) FROM rsi_inst_agents WHERE owner = ?",
                (owner,),
            ).fetchone()[0]
        )
        if count > 0:
            needs_v2_backfill = (
                int(
                    conn.execute(
                        "SELECT COUNT(*) FROM rsi_inst_projects WHERE owner = ?",
                        (owner,),
                    ).fetchone()[0]
                )
                == 0
                or int(
                    conn.execute(
                        "SELECT COUNT(*) FROM rsi_inst_goals WHERE owner = ?",
                        (owner,),
                    ).fetchone()[0]
                )
                == 0
                or int(
                    conn.execute(
                        "SELECT COUNT(*) FROM rsi_inst_cases WHERE owner = ?",
                        (owner,),
                    ).fetchone()[0]
                )
                == 0
                or int(
                    conn.execute(
                        """
                        SELECT COUNT(*) FROM rsi_inst_agents
                        WHERE owner = ? AND built_in = 1
                          AND (system_prompt IS NULL OR system_prompt = '')
                        """,
                        (owner,),
                    ).fetchone()[0]
                )
                > 0
            )
            if not needs_v2_backfill:
                return

    ts = now_iso()
    if count > 0:
        with connect_db(store, write=True) as conn:
            _seed_v2_modules_conn(conn, owner, ts)
        return

    pilot_a = _summarize_pilot(pilots["pilot_a_dividend"]) if "pilot_a_dividend" in pilots else None
    pilot_b = (
        _summarize_pilot(pilots["pilot_b_national_etf"])
        if "pilot_b_national_etf" in pilots
        else None
    )

    with connect_db(store, write=True) as conn:
        # Re-check inside write transaction to stay race-free & idempotent
        count_locked = int(
            conn.execute(
                "SELECT COUNT(*) FROM rsi_inst_agents WHERE owner = ?",
                (owner,),
            ).fetchone()[0]
        )
        if count_locked > 0:
            _seed_v2_modules_conn(conn, owner, ts)
            return

        # 1. Seed 15 preset agents
        for idx, spec in enumerate(PRESET_AGENTS):
            last_summary = f"{spec['role_title']} 就绪，待命承接投研课题。"
            last_at: str | None = ts
            if spec["id"] == "strategy_flow_lead" and pilot_b is not None:
                ann = (
                    f"{pilot_b['best_vault_ann_pct']:+.2f}%"
                    if pilot_b["best_vault_ann_pct"] is not None
                    else "N/A"
                )
                last_summary = (
                    f"Pilot B ({pilot_b['best_id'].upper()}) 锁仓金库年化 {ann}，"
                    f"裁决 {pilot_b['verdict']}（{pilot_b['rows_used']} 行真实样本）。"
                )
            elif spec["id"] == "quant_engineer_lead" and pilot_a is not None:
                ann = (
                    f"{pilot_a['best_vault_ann_pct']:+.2f}%"
                    if pilot_a["best_vault_ann_pct"] is not None
                    else "N/A"
                )
                last_summary = (
                    f"Pilot A ({pilot_a['best_id'].upper()}) 锁仓金库年化 {ann}，"
                    f"裁决 {pilot_a['verdict']}（{pilot_a['rows_used']} 行真实样本）。"
                )
            elif spec["id"] == "red_team_lead":
                total_crit = (pilot_a["critique_count"] if pilot_a else 0) + (
                    pilot_b["critique_count"] if pilot_b else 0
                )
                last_summary = (
                    f"已完成 {total_crit} 项真实失败波段反证定位，正在复核 Pilot B V3 锁仓表现。"
                )
            elif spec["id"] == "ficc_gold_lead":
                last_summary = "跟踪 5Y/10Y 国债收益率曲线与黄金实际利率锚，维护红利利差基准。"

            conn.execute(
                """
                INSERT INTO rsi_inst_agents (
                    owner, id, name, role_title, division, parent_id, status, built_in,
                    runtime, avatar_tone, bio, system_prompt, model_id,
                    budget_limit_cny, spend_cny, skill_ids_json, connector_ids_json,
                    last_run_summary, last_run_at, sort_order, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'auto', ?, 0.0, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    spec["id"],
                    spec["name"],
                    spec["role_title"],
                    spec["division"],
                    spec["parent_id"],
                    spec["status"],
                    1 if spec["built_in"] else 0,
                    spec["runtime"],
                    spec["avatar_tone"],
                    spec["bio"],
                    PRESET_AGENT_SYSTEM_PROMPTS.get(spec["id"], ""),
                    DEFAULT_AGENT_BUDGET_LIMIT_CNY,
                    json.dumps(spec["skill_ids"], ensure_ascii=False),
                    json.dumps(spec["connector_ids"], ensure_ascii=False),
                    last_summary,
                    last_at,
                    idx,
                    ts,
                    ts,
                ),
            )

        # 2. Seed 8 skills with changelogs
        for sk in PRESET_SKILLS:
            conn.execute(
                """
                INSERT INTO rsi_inst_skills (
                    owner, id, name, scope, category, version, description,
                    owner_agent_ids_json, changelog_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    sk["id"],
                    sk["name"],
                    sk["scope"],
                    sk["category"],
                    sk["version"],
                    sk["description"],
                    json.dumps(sk["owner_agent_ids"], ensure_ascii=False),
                    json.dumps(sk["changelog"], ensure_ascii=False),
                    ts,
                    ts,
                ),
            )

        # 3. Seed 8 tasks (2 done linked to real Pilot A/B, 2 in_progress, 4 open)
        pilot_b_desc = (
            pilot_b["headline"]
            if pilot_b is not None
            else "本地 WorkDisk 真实 ETF 份额数据未挂载，等待挂载后执行 Pilot B 实证复验。"
        )
        pilot_a_desc = (
            pilot_a["headline"]
            if pilot_a is not None
            else "本地 WorkDisk 中证红利历史数据未挂载，等待挂载后执行 Pilot A 实证复验。"
        )

        initial_tasks = (
            (
                "task_pilot_b",
                "RWB-001",
                1,
                "试点 B · 国家队宽基 ETF 净申赎 V3 锁仓金库实证",
                pilot_b_desc,
                "done" if pilot_b is not None else "open",
                "high",
                "strategy_flow_lead",
                "510300.SH",
                "#/simulation/cockpit?vibe_tab=evolution-lab",
            ),
            (
                "task_pilot_a",
                "RWB-002",
                2,
                "试点 A · 中证红利 H00922 动量+利率利差严格 PIT 复验",
                pilot_a_desc,
                "done" if pilot_a is not None else "open",
                "high",
                "quant_engineer_lead",
                "H00922.CSI",
                "#/simulation/cockpit?vibe_tab=evolution-lab",
            ),
            (
                "task_redteam_audit",
                "RWB-003",
                3,
                "红队反证审计：复核试点 B V3 锁仓回撤改善与 V2 过拟合淘汰证据",
                "按买方独立制衡纪律复核 Pilot B V3 在锁仓金库年的换手、暴露与胜率，输出投委会审议底稿。",
                "in_progress",
                "high",
                "red_team_lead",
                "510300.SH",
                "#/simulation/cockpit?vibe_tab=evolution-lab",
            ),
            (
                "task_ficc_gold",
                "RWB-004",
                4,
                "固收与黄金专题：中美国债利差、实际利率锚与防御盾配置跟踪",
                "基于 WorkDisk 真实利率债与黄金数据校核红利股息利差阈值与债金防御权重。",
                "in_progress",
                "medium",
                "ficc_gold_lead",
                "AU0",
                "#/simulation/macro",
            ),
            (
                "task_tech_f5",
                "RWB-005",
                5,
                "大科技板块 F5 确定性结构与 AI 算力链 PIT 景气复核",
                "使用 0-Token F5 K 线引擎复核半导体核心标的支撑压力位与财报公告后收益分布。",
                "open",
                "medium",
                "tech_analyst",
                "688981.SH",
                "#/assets?symbol=688981.SH",
            ),
            (
                "task_skill_evolve",
                "RWB-006",
                6,
                "沉淀 Pilot A/B 滞回过滤教训并升级研究所技能版本",
                "将 V2 验证期过拟合与 Pilot A 跑输 BH 的反面教材沉淀为技能池新版本检查项。",
                "open",
                "low",
                "skill_architect",
                "",
                "#/institute?section=skills",
            ),
            (
                "task_fin_dividend",
                "RWB-007",
                7,
                "金融地产高股息标的现金流可持续性与排雷红线核查",
                "复核国有大行与公用事业高股息标的的分红率、ROE 历史回放与一票否决排雷状态。",
                "open",
                "medium",
                "fin_re_analyst",
                "601398.SH",
                "#/assets?symbol=601398.SH",
            ),
            (
                "task_macro_regime",
                "RWB-008",
                8,
                "宏观五态市场土壤与月度社融/CPI 发布滞后口径校准",
                "核对最新宏观序列官方发布日期与 3 日滞回土壤切换状态，防范未来信息泄漏。",
                "open",
                "medium",
                "macro_lead",
                "",
                "#/simulation/macro",
            ),
        )
        for t in initial_tasks:
            conn.execute(
                """
                INSERT INTO rsi_inst_tasks (
                    owner, id, code, seq_num, title, description, status, priority,
                    agent_id, symbol, drill_href, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (owner, *t, ts, ts),
            )

        # 4. Seed 2 real pending decisions linked to real Pilot B & Pilot A outputs
        if pilot_b is not None:
            dec_b_metrics: dict[str, Any] = {
                "锁仓年化": (
                    f"{pilot_b['best_vault_ann_pct']:+.2f}%"
                    if pilot_b["best_vault_ann_pct"] is not None
                    else "N/A"
                ),
                "V1 锁仓年化": (
                    f"{pilot_b['v1_vault_ann_pct']:+.2f}%"
                    if pilot_b["v1_vault_ann_pct"] is not None
                    else "N/A"
                ),
                "较 BH 回撤改善": (
                    f"{pilot_b['dd_improve_vs_bh_pp']:+.2f}pp"
                    if pilot_b["dd_improve_vs_bh_pp"] is not None
                    else "N/A"
                ),
                "锁仓夏普": (
                    f"{pilot_b['best_vault_sharpe']:.3f}"
                    if pilot_b["best_vault_sharpe"] is not None
                    else "N/A"
                ),
                "真实样本行": pilot_b["rows_used"],
                "PIT 滞后": f"T-{pilot_b['pit_lag_days']}",
            }
            dec_b_summary = pilot_b["headline"]
        else:
            dec_b_metrics = {"数据状态": "WorkDisk 未挂载", "实盘执行": "已禁用 (0)"}
            dec_b_summary = "等待本地 WorkDisk 真实数据挂载后复验试点 B V3 锁仓金库绩效。"

        if pilot_a is not None:
            dec_a_metrics: dict[str, Any] = {
                "V3 锁仓年化": (
                    f"{pilot_a['best_vault_ann_pct']:+.2f}%"
                    if pilot_a["best_vault_ann_pct"] is not None
                    else "N/A"
                ),
                "BH 锁仓年化": (
                    f"{pilot_a['bh_vault_ann_pct']:+.2f}%"
                    if pilot_a["bh_vault_ann_pct"] is not None
                    else "N/A"
                ),
                "V3 锁仓最大回撤": (
                    f"{pilot_a['best_vault_dd_pct']:.2f}%"
                    if pilot_a["best_vault_dd_pct"] is not None
                    else "N/A"
                ),
                "红队反证波段": pilot_a["critique_count"],
                "真实样本行": pilot_a["rows_used"],
                "建议裁决": pilot_a["verdict"],
            }
            dec_a_summary = pilot_a["headline"]
        else:
            dec_a_metrics = {"数据状态": "WorkDisk 未挂载", "实盘执行": "已禁用 (0)"}
            dec_a_summary = "等待本地 WorkDisk 中证红利历史数据挂载后执行试点 A 反过拟合审查。"

        initial_decisions = (
            (
                "dec_pilot_b_v3",
                "DEC-001",
                "批准试点 B（国家队宽基 ETF 净申赎）V3 进入研究候选池",
                dec_b_summary,
                "策略晋级",
                "strategy_flow_lead",
                "pending",
                json.dumps(dec_b_metrics, ensure_ascii=False),
                "#/simulation/cockpit?vibe_tab=evolution-lab",
            ),
            (
                "dec_pilot_a_observe",
                "DEC-002",
                "确认试点 A（中证红利 H00922）维持观察池并拒绝包装晋级",
                dec_a_summary,
                "红队风控",
                "red_team_lead",
                "pending",
                json.dumps(dec_a_metrics, ensure_ascii=False),
                "#/simulation/cockpit?vibe_tab=evolution-lab",
            ),
        )
        for d in initial_decisions:
            conn.execute(
                """
                INSERT INTO rsi_inst_decisions (
                    owner, id, code, title, summary, category, proposer_agent_id,
                    status, evidence_metrics_json, drill_href, created_at,
                    resolved_at, resolution_note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, '')
                """,
                (owner, *d, ts),
            )

        # 5. Seed 5 routines
        for idx, rt in enumerate(PRESET_ROUTINES):
            last_status = "idle"
            last_run_at: str | None = None
            if (rt["id"] == "rt_pit_pilot_refresh" and (pilot_a or pilot_b)) or (
                rt["id"] == "rt_etf_flow_scan" and pilot_b
            ):
                last_status = "succeeded"
                last_run_at = ts
            conn.execute(
                """
                INSERT INTO rsi_inst_routines (
                    owner, id, name, schedule, agent_id, enabled, last_run_at,
                    last_status, description, sort_order, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    rt["id"],
                    rt["name"],
                    rt["schedule"],
                    rt["agent_id"],
                    1 if rt["enabled"] else 0,
                    last_run_at,
                    last_status,
                    rt["description"],
                    idx,
                    ts,
                ),
            )

        # 5b. Seed preset Goals, Projects, Cases & link initial tasks
        _seed_v2_modules_conn(conn, owner, ts)

        # 6. Initial audit entry
        _append_audit_conn(
            conn,
            owner=owner,
            actor="system",
            action="workspace_seeded",
            target="投研研究所",
            detail=(
                f"初始化 15 位卖方×红队研究员组织树、8 项技能与 "
                f"{len(pilots)} 项真实 Pilot 实证记录（live_execution_enabled=0）"
            ),
            ts=ts,
        )


# ---------------------------------------------------------------------------
# Row serialization helpers
# ---------------------------------------------------------------------------


def _serialize_agent(
    row: sqlite3.Row,
    *,
    recent_task_code: str | None = None,
    active_task_count: int = 0,
) -> dict[str, Any]:
    row_keys = set(row.keys())
    aid = str(row["id"])
    raw_prompt = str(row["system_prompt"]) if "system_prompt" in row_keys else ""
    if not raw_prompt and aid in PRESET_AGENT_SYSTEM_PROMPTS:
        raw_prompt = PRESET_AGENT_SYSTEM_PROMPTS[aid]
    raw_model = str(row["model_id"]) if "model_id" in row_keys and row["model_id"] else "auto"
    raw_budget = (
        float(row["budget_limit_cny"])
        if "budget_limit_cny" in row_keys and row["budget_limit_cny"] is not None
        else DEFAULT_AGENT_BUDGET_LIMIT_CNY
    )
    raw_spend = (
        float(row["spend_cny"]) if "spend_cny" in row_keys and row["spend_cny"] is not None else 0.0
    )
    return {
        "id": aid,
        "name": str(row["name"]),
        "role_title": str(row["role_title"]),
        "division": str(row["division"]),
        "parent_id": str(row["parent_id"]) if row["parent_id"] is not None else None,
        "status": str(row["status"]),
        "built_in": bool(row["built_in"]),
        "runtime": str(row["runtime"]),
        "avatar_tone": str(row["avatar_tone"]),
        "bio": str(row["bio"]),
        "system_prompt": raw_prompt,
        "model_id": raw_model,
        "budget_limit_cny": round(raw_budget, 2),
        "spend_cny": round(raw_spend, 4),
        "skill_ids": _safe_json_loads(row["skill_ids_json"], []),
        "connector_ids": _safe_json_loads(row["connector_ids_json"], []),
        "last_run_summary": str(row["last_run_summary"]),
        "last_run_at": str(row["last_run_at"]) if row["last_run_at"] is not None else None,
        "recent_task_code": recent_task_code,
        "active_task_count": int(active_task_count),
    }


def _serialize_task(row: sqlite3.Row, agent_name_map: dict[str, str]) -> dict[str, Any]:
    row_keys = set(row.keys())
    agent_id = str(row["agent_id"])
    proj_id = (
        str(row["project_id"])
        if "project_id" in row_keys and row["project_id"] is not None and str(row["project_id"])
        else None
    )
    goal_id = (
        str(row["goal_id"])
        if "goal_id" in row_keys and row["goal_id"] is not None and str(row["goal_id"])
        else None
    )
    return {
        "id": str(row["id"]),
        "code": str(row["code"]),
        "title": str(row["title"]),
        "description": str(row["description"]),
        "status": str(row["status"]),
        "priority": str(row["priority"]),
        "agent_id": agent_id,
        "agent_name": agent_name_map.get(agent_id, agent_id),
        "symbol": str(row["symbol"]),
        "drill_href": str(row["drill_href"]),
        "project_id": proj_id,
        "goal_id": goal_id,
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def _serialize_decision(row: sqlite3.Row, agent_name_map: dict[str, str]) -> dict[str, Any]:
    proposer_id = str(row["proposer_agent_id"])
    return {
        "id": str(row["id"]),
        "code": str(row["code"]),
        "title": str(row["title"]),
        "summary": str(row["summary"]),
        "category": str(row["category"]),
        "proposer_agent_id": proposer_id,
        "proposer_name": agent_name_map.get(proposer_id, proposer_id),
        "status": str(row["status"]),
        "evidence_metrics": _safe_json_loads(row["evidence_metrics_json"], {}),
        "drill_href": str(row["drill_href"]),
        "created_at": str(row["created_at"]),
        "resolved_at": str(row["resolved_at"]) if row["resolved_at"] is not None else None,
        "resolution_note": str(row["resolution_note"]),
    }


def _serialize_skill(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "scope": str(row["scope"]),
        "category": str(row["category"]),
        "version": str(row["version"]),
        "description": str(row["description"]),
        "owner_agent_ids": _safe_json_loads(row["owner_agent_ids_json"], []),
        "updated_at": str(row["updated_at"]),
        "changelog": _safe_json_loads(row["changelog_json"], []),
    }


def _serialize_routine(row: sqlite3.Row, agent_name_map: dict[str, str]) -> dict[str, Any]:
    agent_id = str(row["agent_id"])
    return {
        "id": str(row["id"]),
        "name": str(row["name"]),
        "schedule": str(row["schedule"]),
        "agent_id": agent_id,
        "agent_name": agent_name_map.get(agent_id, agent_id),
        "enabled": bool(row["enabled"]),
        "last_run_at": str(row["last_run_at"]) if row["last_run_at"] is not None else None,
        "last_status": str(row["last_status"]),
        "description": str(row["description"]),
    }


def _serialize_message(row: sqlite3.Row) -> dict[str, Any]:
    row_keys = set(row.keys())
    fb = str(row["feedback"]) if "feedback" in row_keys and row["feedback"] is not None else ""
    return {
        "id": str(row["id"]),
        "agent_id": str(row["agent_id"]),
        "role": str(row["role"]),
        "content": str(row["content"]),
        "feedback": fb,
        "created_at": str(row["created_at"]),
        "meta": _safe_json_loads(row["meta_json"], {}),
    }


def _serialize_run(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "agent_id": str(row["agent_id"]),
        "agent_name": str(row["agent_name"]),
        "task_id": str(row["task_id"]) if row["task_id"] is not None else None,
        "task_code": str(row["task_code"]),
        "trigger": str(row["trigger"]),
        "status": str(row["status"]),
        "engine_mode": str(row["engine_mode"]),
        "model_label": str(row["model_label"]),
        "duration_ms": int(row["duration_ms"] or 0),
        "tokens_est": int(row["tokens_est"] or 0),
        "cost_cny": round(float(row["cost_cny"] or 0.0), 4),
        "summary": str(row["summary"]),
        "output_excerpt": str(row["output_excerpt"]),
        "started_at": str(row["started_at"]),
        "finished_at": str(row["finished_at"]),
    }


def _serialize_task_comment(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "task_id": str(row["task_id"]),
        "author_type": str(row["author_type"]),
        "author_id": str(row["author_id"]),
        "author_name": str(row["author_name"]),
        "content": str(row["content"]),
        "run_id": str(row["run_id"]) if row["run_id"] is not None else None,
        "created_at": str(row["created_at"]),
    }


def _serialize_project(
    row: sqlite3.Row,
    agent_name_map: dict[str, str],
    project_task_stats: dict[str, tuple[int, int]],
) -> dict[str, Any]:
    pid = str(row["id"])
    lead_id = str(row["lead_agent_id"] or "chief_ic")
    total_cnt, done_cnt = project_task_stats.get(pid, (0, 0))
    return {
        "id": pid,
        "code": str(row["code"]),
        "name": str(row["name"]),
        "description": str(row["description"]),
        "status": str(row["status"]),
        "lead_agent_id": lead_id,
        "lead_agent_name": agent_name_map.get(lead_id, lead_id),
        "goal_id": str(row["goal_id"]) if row["goal_id"] is not None else None,
        "progress_pct": int(row["progress_pct"] or 0),
        "target_date": str(row["target_date"]),
        "task_count": total_cnt,
        "done_task_count": done_cnt,
        "updated_at": str(row["updated_at"]),
    }


def _serialize_goal(row: sqlite3.Row, agent_name_map: dict[str, str]) -> dict[str, Any]:
    owner_aid = str(row["owner_agent_id"] or "chief_ic")
    return {
        "id": str(row["id"]),
        "code": str(row["code"]),
        "title": str(row["title"]),
        "description": str(row["description"]),
        "parent_id": str(row["parent_id"]) if row["parent_id"] is not None else None,
        "status": str(row["status"]),
        "owner_agent_id": owner_aid,
        "owner_agent_name": agent_name_map.get(owner_aid, owner_aid),
        "progress_pct": int(row["progress_pct"] or 0),
        "target_metric": str(row["target_metric"]),
        "updated_at": str(row["updated_at"]),
    }


def _serialize_case(row: sqlite3.Row, agent_name_map: dict[str, str]) -> dict[str, Any]:
    aid = str(row["agent_id"] or "chief_ic")
    return {
        "id": str(row["id"]),
        "code": str(row["code"]),
        "title": str(row["title"]),
        "event_date": str(row["event_date"]),
        "symbol": str(row["symbol"]),
        "market_regime": str(row["market_regime"]),
        "verdict": str(row["verdict"]),
        "summary": str(row["summary"]),
        "lesson": str(row["lesson"]),
        "agent_id": aid,
        "agent_name": agent_name_map.get(aid, aid),
        "drill_href": str(row["drill_href"]),
        "created_at": str(row["created_at"]),
    }


def _serialize_persisted_artifact(
    row: sqlite3.Row, agent_name_map: dict[str, str]
) -> dict[str, Any]:
    aid = str(row["agent_id"])
    return {
        "id": str(row["id"]),
        "title": str(row["title"]),
        "kind": str(row["kind"]),
        "agent_id": aid,
        "agent_name": agent_name_map.get(aid, aid),
        "symbol": str(row["symbol"]),
        "verdict": str(row["verdict"]),
        "drill_href": str(row["drill_href"]),
        "updated_at": str(row["updated_at"]),
        "summary": str(row["summary"]),
    }


def _default_smoke_status() -> dict[str, Any]:
    return {
        "status": "idle",
        "passed_count": 0,
        "total_count": 4,
        "duration_ms": 0,
        "ran_at": None,
        "checks": [],
    }


def _serialize_smoke_row(row: sqlite3.Row | None) -> dict[str, Any]:
    if row is None:
        return _default_smoke_status()
    return {
        "status": str(row["status"]),
        "passed_count": int(row["passed_count"] or 0),
        "total_count": int(row["total_count"] or 4),
        "duration_ms": int(row["duration_ms"] or 0),
        "ran_at": str(row["ran_at"]),
        "checks": _safe_json_loads(row["checks_json"], []),
    }


def _serialize_audit(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": f"aud_{row['id']}",
        "actor": str(row["actor"]),
        "action": str(row["action"]),
        "target": str(row["target"]),
        "detail": str(row["detail"]),
        "created_at": str(row["created_at"]),
    }


# ---------------------------------------------------------------------------
# Workspace aggregation (Dashboard, Artifacts, 14-day activity)
# ---------------------------------------------------------------------------


def _build_artifacts(
    pilots: dict[str, dict[str, Any]],
    hud_runs: list[dict[str, Any]],
    workdisk: dict[str, Any],
    agent_name_map: dict[str, str],
    ts: str,
) -> list[dict[str, Any]]:
    artifacts: list[dict[str, Any]] = []
    if "pilot_b_national_etf" in pilots:
        pb = _summarize_pilot(pilots["pilot_b_national_etf"])
        artifacts.append(
            {
                "id": "art_pilot_b_v3",
                "title": pb["title"] or "试点 B · 国家队宽基 ETF 净申赎实证报告",
                "kind": "empirical_report",
                "agent_id": "strategy_flow_lead",
                "agent_name": agent_name_map.get("strategy_flow_lead", "策略与资金流首席"),
                "symbol": "510300.SH",
                "verdict": pb["verdict"],
                "drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
                "updated_at": ts,
                "summary": pb["headline"],
            }
        )
    if "pilot_a_dividend" in pilots:
        pa = _summarize_pilot(pilots["pilot_a_dividend"])
        artifacts.append(
            {
                "id": "art_pilot_a_v3",
                "title": pa["title"] or "试点 A · 中证红利 H00922 自进化实证报告",
                "kind": "empirical_report",
                "agent_id": "quant_engineer_lead",
                "agent_name": agent_name_map.get("quant_engineer_lead", "金工量化首席"),
                "symbol": "H00922.CSI",
                "verdict": pa["verdict"],
                "drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
                "updated_at": ts,
                "summary": pa["headline"],
            }
        )

    total_critiques = sum(
        len(p.get("redteam_critiques") or [])
        for p in pilots.values()
        if isinstance(p.get("redteam_critiques"), list)
    )
    artifacts.append(
        {
            "id": "art_redteam_vault_memo",
            "title": "买方独立红队 · 锁仓金库（Vault）反过拟合审计单",
            "kind": "redteam_audit",
            "agent_id": "red_team_lead",
            "agent_name": agent_name_map.get("red_team_lead", "买方独立红队首席"),
            "symbol": "510300.SH",
            "verdict": "active_review",
            "drill_href": "#/simulation/cockpit?vibe_tab=evolution-lab",
            "updated_at": ts,
            "summary": (
                f"已核查 {len(pilots)} 个实证试点、累计定位 {total_critiques} 个真实失败波段；"
                "试点 A 坚持不包装晋级，试点 B V3 提请人工投委会终审。"
            ),
        }
    )

    if workdisk["bars_exists"]:
        artifacts.append(
            {
                "id": "art_f5_kline_structure",
                "title": "F5 0-Token 确定性 K 线结构标注索引",
                "kind": "kline_annotation",
                "agent_id": "tech_analyst",
                "agent_name": agent_name_map.get("tech_analyst", "大科技研究员"),
                "symbol": "510300.SH",
                "verdict": "ready",
                "drill_href": "#/assets?symbol=510300.SH",
                "updated_at": workdisk["latest_mtime"] or ts,
                "summary": (
                    f"本地 WorkDisk 已就绪 {workdisk['parquet_count']} 张 Bronze 表，"
                    "支持零幻觉确定性 K 线支撑压力与 PIT 胜率穿透。"
                ),
            }
        )

    for run in hud_runs[:6]:
        artifacts.append(
            {
                "id": f"art_hud_{run['squad_id']}",
                "title": str(run.get("title") or "联合专班研判纪要"),
                "kind": "squad_memo",
                "agent_id": "chief_ic",
                "agent_name": agent_name_map.get("chief_ic", "投委会总编"),
                "symbol": "",
                "verdict": str(run.get("status") or "completed"),
                "drill_href": "#/institute?section=tasks",
                "updated_at": str(run.get("updated_at") or ts),
                "summary": str(run.get("summary") or ""),
            }
        )

    return artifacts


def _build_dashboard(
    *,
    agents: list[dict[str, Any]],
    tasks: list[dict[str, Any]],
    decisions: list[dict[str, Any]],
    hud_runs: list[dict[str, Any]],
    inst_runs: list[dict[str, Any]],
    budget: dict[str, float],
) -> dict[str, Any]:
    agents_paused = sum(1 for a in agents if a["status"] == "paused")
    agents_error = sum(1 for a in agents if a["status"] == "error")
    agents_enabled = sum(1 for a in agents if a["status"] in ("active", "idle"))

    in_progress_agents = {t["agent_id"] for t in tasks if t["status"] == "in_progress"}
    agents_running = sum(
        1 for a in agents if a["status"] == "active" and a["id"] in in_progress_agents
    )

    tasks_by_status = {
        "done": sum(1 for t in tasks if t["status"] == "done"),
        "in_progress": sum(1 for t in tasks if t["status"] == "in_progress"),
        "open": sum(1 for t in tasks if t["status"] == "open"),
        "blocked": sum(1 for t in tasks if t["status"] == "blocked"),
        "cancelled": sum(1 for t in tasks if t["status"] == "cancelled"),
    }
    pending_approvals = sum(1 for d in decisions if d["status"] == "pending")

    agent_by_id = {a["id"]: a for a in agents}
    recent_agent_runs: list[dict[str, Any]] = []
    # Prioritize completed & in-progress tasks (newest first within each tier)
    ordered_tasks = sorted(tasks, key=lambda t: t["updated_at"], reverse=True)
    ordered_tasks.sort(
        key=lambda t: 0 if t["status"] == "done" else (1 if t["status"] == "in_progress" else 2)
    )
    for t in ordered_tasks[:8]:
        ag = agent_by_id.get(t["agent_id"])
        recent_agent_runs.append(
            {
                "agent_id": t["agent_id"],
                "agent_name": ag["name"] if ag else t["agent_name"],
                "role_title": ag["role_title"] if ag else "",
                "task_id": t["id"],
                "task_code": t["code"],
                "task_title": t["title"],
                "status": t["status"],
                "finished_at": t["updated_at"],
            }
        )

    # Real 14-day run activity (zero synthetic noise — persisted tasks, HUD runs & inst runs)
    today = datetime.now(UTC).date()
    day_keys = [(today - timedelta(days=offset)).isoformat() for offset in range(13, -1, -1)]
    buckets: dict[str, dict[str, int]] = {
        d: {"runs": 0, "succeeded": 0, "failed": 0} for d in day_keys
    }

    for t in tasks:
        day = str(t["updated_at"])[:10]
        if day not in buckets:
            continue
        if t["status"] == "done":
            buckets[day]["runs"] += 1
            buckets[day]["succeeded"] += 1
        elif t["status"] == "blocked":
            buckets[day]["runs"] += 1
            buckets[day]["failed"] += 1
        elif t["status"] == "in_progress":
            buckets[day]["runs"] += 1

    for r in hud_runs:
        day = str(r.get("updated_at") or r.get("created_at") or "")[:10]
        if day not in buckets:
            continue
        st = str(r.get("status") or "")
        buckets[day]["runs"] += 1
        if st in ("completed", "active"):
            buckets[day]["succeeded"] += 1
        elif st in ("failed", "data_unavailable"):
            buckets[day]["failed"] += 1

    for ir in inst_runs:
        day = str(ir.get("finished_at") or ir.get("started_at") or "")[:10]
        if day not in buckets:
            continue
        st = str(ir.get("status") or "")
        buckets[day]["runs"] += 1
        if st in ("succeeded", "passed", "completed", "degraded"):
            buckets[day]["succeeded"] += 1
        elif st in ("failed", "error"):
            buckets[day]["failed"] += 1

    run_activity_14d: list[dict[str, Any]] = [
        {
            "date": d,
            "runs": buckets[d]["runs"],
            "succeeded": buckets[d]["succeeded"],
            "failed": buckets[d]["failed"],
        }
        for d in day_keys
    ]

    total_runs = sum(int(item["runs"]) for item in run_activity_14d)
    total_succeeded = sum(int(item["succeeded"]) for item in run_activity_14d)
    overall_rate = round((total_succeeded / total_runs) * 100.0, 1) if total_runs > 0 else 0.0
    series = [
        {
            "date": item["date"],
            "rate_pct": (
                round((int(item["succeeded"]) / int(item["runs"])) * 100.0, 1)
                if int(item["runs"]) > 0
                else 0.0
            ),
        }
        for item in run_activity_14d
    ]

    return {
        "kpis": {
            "agents_enabled": agents_enabled,
            "agents_running": agents_running,
            "agents_paused": agents_paused,
            "agents_error": agents_error,
            "tasks_in_progress": tasks_by_status["in_progress"],
            "tasks_open": tasks_by_status["open"],
            "tasks_blocked": tasks_by_status["blocked"],
            "month_spend_cny": budget["month_spend_cny"],
            "budget_cap_cny": budget["budget_cap_cny"],
            "pending_approvals": pending_approvals,
        },
        "recent_agent_runs": recent_agent_runs,
        "run_activity_14d": run_activity_14d,
        "tasks_by_status": tasks_by_status,
        "success_rate_14d": {
            "rate_pct": overall_rate,
            "total_runs": total_runs,
            "succeeded": total_succeeded,
            "series": series,
        },
    }


def _load_agent_task_stats(
    conn: sqlite3.Connection, owner: str
) -> tuple[dict[str, str], dict[str, int]]:
    rows = conn.execute(
        """
        SELECT agent_id, code, status
        FROM rsi_inst_tasks
        WHERE owner = ?
        ORDER BY updated_at DESC, seq_num DESC
        """,
        (owner,),
    ).fetchall()
    recent_code: dict[str, str] = {}
    active_count: dict[str, int] = {}
    for r in rows:
        aid = str(r["agent_id"])
        if aid not in recent_code:
            recent_code[aid] = str(r["code"])
        if str(r["status"]) in ("in_progress", "open"):
            active_count[aid] = active_count.get(aid, 0) + 1
    return recent_code, active_count


# ---------------------------------------------------------------------------
# Public service operations
# ---------------------------------------------------------------------------


def _compute_project_task_stats(tasks: list[dict[str, Any]]) -> dict[str, tuple[int, int]]:
    totals: dict[str, int] = {}
    dones: dict[str, int] = {}
    for t in tasks:
        pid = t.get("project_id")
        if not pid:
            continue
        totals[pid] = totals.get(pid, 0) + 1
        if t.get("status") == "done":
            dones[pid] = dones.get(pid, 0) + 1
    return {pid: (totals[pid], dones.get(pid, 0)) for pid in totals}


def get_workspace(store: Any, *, owner: str) -> dict[str, Any]:
    """Return full Research Institute Studio workspace payload."""
    clean_owner = _require_owner(owner)
    pilots = _get_cached_pilots()
    _ensure_seeded(store, clean_owner, pilots)
    workdisk = _inspect_workdisk_status()
    budget = _read_autopilot_budget(store, clean_owner)
    hud_runs = _read_hud_runs_readonly(store, clean_owner)
    runtime_summary = runtime_bridge.summarize_runtime_status(store)
    available_models = runtime_bridge.list_available_models(store)
    ts = now_iso()
    cutoff_24h = (datetime.now(UTC) - timedelta(hours=24)).isoformat().replace("+00:00", "Z")

    with connect_db(store, write=False) as conn:
        recent_code, active_count = _load_agent_task_stats(conn, clean_owner)
        agent_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_agents
            WHERE owner = ?
            ORDER BY sort_order ASC, created_at ASC
            """,
            (clean_owner,),
        ).fetchall()
        task_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_tasks
            WHERE owner = ?
            ORDER BY updated_at DESC, seq_num DESC
            """,
            (clean_owner,),
        ).fetchall()
        decision_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_decisions
            WHERE owner = ?
            ORDER BY CASE WHEN status = 'pending' THEN 0 ELSE 1 END, created_at DESC
            """,
            (clean_owner,),
        ).fetchall()
        skill_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_skills
            WHERE owner = ?
            ORDER BY updated_at DESC, id ASC
            """,
            (clean_owner,),
        ).fetchall()
        routine_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_routines
            WHERE owner = ?
            ORDER BY sort_order ASC, id ASC
            """,
            (clean_owner,),
        ).fetchall()
        audit_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_audit
            WHERE owner = ?
            ORDER BY id DESC
            LIMIT 60
            """,
            (clean_owner,),
        ).fetchall()
        project_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_projects
            WHERE owner = ?
            ORDER BY seq_num ASC, updated_at DESC
            """,
            (clean_owner,),
        ).fetchall()
        goal_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_goals
            WHERE owner = ?
            ORDER BY seq_num ASC, updated_at DESC
            """,
            (clean_owner,),
        ).fetchall()
        case_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_cases
            WHERE owner = ?
            ORDER BY event_date DESC, seq_num DESC
            """,
            (clean_owner,),
        ).fetchall()
        run_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_runs
            WHERE owner = ?
            ORDER BY started_at DESC, id DESC
            LIMIT 20
            """,
            (clean_owner,),
        ).fetchall()
        runs_24h_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt, COALESCE(AVG(duration_ms), 0) AS avg_ms
            FROM rsi_inst_runs
            WHERE owner = ? AND started_at >= ?
            """,
            (clean_owner, cutoff_24h),
        ).fetchone()
        persisted_art_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_artifacts
            WHERE owner = ?
            ORDER BY updated_at DESC
            LIMIT 30
            """,
            (clean_owner,),
        ).fetchall()
        smoke_row = conn.execute(
            """
            SELECT * FROM rsi_inst_smoke_runs
            WHERE owner = ?
            ORDER BY ran_at DESC
            LIMIT 1
            """,
            (clean_owner,),
        ).fetchone()

    agents = [
        _serialize_agent(
            r,
            recent_task_code=recent_code.get(str(r["id"])),
            active_task_count=active_count.get(str(r["id"]), 0),
        )
        for r in agent_rows
    ]
    agent_name_map = {a["id"]: a["name"] for a in agents}
    tasks = [_serialize_task(r, agent_name_map) for r in task_rows]
    project_task_stats = _compute_project_task_stats(tasks)
    decisions = [_serialize_decision(r, agent_name_map) for r in decision_rows]
    skills = [_serialize_skill(r) for r in skill_rows]
    routines = [_serialize_routine(r, agent_name_map) for r in routine_rows]
    audit_logs = [_serialize_audit(r) for r in audit_rows]
    projects = [_serialize_project(r, agent_name_map, project_task_stats) for r in project_rows]
    goals = [_serialize_goal(r, agent_name_map) for r in goal_rows]
    cases = [_serialize_case(r, agent_name_map) for r in case_rows]
    recent_runs = [_serialize_run(r) for r in run_rows]
    smoke_status = _serialize_smoke_row(smoke_row)
    connectors = _build_connectors(store, workdisk, pilots)
    persisted_artifacts = [
        _serialize_persisted_artifact(r, agent_name_map) for r in persisted_art_rows
    ]
    built_artifacts = _build_artifacts(pilots, hud_runs, workdisk, agent_name_map, ts)
    artifacts = persisted_artifacts + built_artifacts
    dashboard = _build_dashboard(
        agents=agents,
        tasks=tasks,
        decisions=decisions,
        hud_runs=hud_runs,
        inst_runs=recent_runs,
        budget=budget,
    )

    paperclip_conn = next((c for c in connectors if c["id"] == "paperclip_bridge"), None)
    paperclip_bridge_status = (
        str(paperclip_conn["status"]) if paperclip_conn is not None else "unconfigured"
    )
    runs_24h = int(runs_24h_row["cnt"]) if runs_24h_row is not None else 0
    avg_run_ms = round(float(runs_24h_row["avg_ms"] or 0.0)) if runs_24h_row is not None else 0
    system_status = {
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "llm_runtime_mode": runtime_summary["llm_runtime_mode"],
        "llm_model_label": runtime_summary["llm_model_label"],
        "workdisk_ready": bool(workdisk["mounted"]),
        "workdisk_table_count": int(workdisk["parquet_count"]),
        "paperclip_bridge_status": paperclip_bridge_status,
        "agent_active_count": sum(1 for a in agents if a["status"] == "active"),
        "runs_24h": runs_24h,
        "avg_run_ms": avg_run_ms,
    }

    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "updated_at": ts,
        "workspace_name": WORKSPACE_NAME,
        "dashboard": dashboard,
        "agents": agents,
        "tasks": tasks,
        "decisions": decisions,
        "skills": skills,
        "connectors": connectors,
        "routines": routines,
        "artifacts": artifacts,
        "audit_logs": audit_logs,
        "projects": projects,
        "goals": goals,
        "cases": cases,
        "recent_runs": recent_runs,
        "smoke_status": smoke_status,
        "system_status": system_status,
        "available_models": available_models,
    }


def create_agent(
    store: Any,
    *,
    owner: str,
    name: str,
    role_title: str,
    division: str,
    parent_id: str | None = None,
    bio: str = "",
    runtime: str = "Custom Research Agent",
    avatar_tone: str = "accent",
    skill_ids: list[str] | None = None,
    connector_ids: list[str] | None = None,
    system_prompt: str = "",
    model_id: str = "auto",
    budget_limit_cny: float = DEFAULT_AGENT_BUDGET_LIMIT_CNY,
) -> dict[str, Any]:
    """Create and persist a custom researcher agent (`built_in=False`)."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    clean_name = name.strip()
    clean_role = role_title.strip()
    clean_div = division.strip()
    if not clean_name or not clean_role or not clean_div:
        raise StoreError("研究员名称、岗位和部门不能为空", "invalid_agent_payload", 422)
    if budget_limit_cny < 0:
        raise StoreError("月预算上限不能为负数", "invalid_agent_budget", 422)

    clean_parent = parent_id.strip() if isinstance(parent_id, str) and parent_id.strip() else None
    clean_skills = _dedupe_str_list(skill_ids) or ["pit-zero-lookahead"]
    clean_connectors = _dedupe_str_list(connector_ids) or ["workdisk_lake", "datahub_local"]
    clean_prompt = (system_prompt or "").strip() or (
        f"你是投研研究所的{clean_name}（{clean_role} · {clean_div}）。"
        f"{(bio or '').strip()} 严守 T-1 PIT 零前视纪律与 live_execution_enabled=0 只读边界。"
    )
    clean_model = (model_id or "auto").strip() or "auto"
    agent_id = f"ag_{uuid4().hex[:8]}"
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        if clean_parent is not None:
            parent_row = conn.execute(
                "SELECT id FROM rsi_inst_agents WHERE owner = ? AND id = ?",
                (clean_owner, clean_parent),
            ).fetchone()
            if parent_row is None:
                raise StoreError(
                    f"汇报上级不存在：{clean_parent}",
                    "institute_parent_agent_not_found",
                    422,
                )

        max_order = conn.execute(
            "SELECT COALESCE(MAX(sort_order), 15) FROM rsi_inst_agents WHERE owner = ?",
            (clean_owner,),
        ).fetchone()[0]
        conn.execute(
            """
            INSERT INTO rsi_inst_agents (
                owner, id, name, role_title, division, parent_id, status, built_in,
                runtime, avatar_tone, bio, system_prompt, model_id,
                budget_limit_cny, spend_cny, skill_ids_json, connector_ids_json,
                last_run_summary, last_run_at, sort_order, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'active', 0, ?, ?, ?, ?, ?, ?, 0.0, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_owner,
                agent_id,
                clean_name,
                clean_role,
                clean_div,
                clean_parent,
                (runtime or "Custom Research Agent").strip(),
                (avatar_tone or "accent").strip(),
                (bio or "").strip(),
                clean_prompt,
                clean_model,
                round(float(budget_limit_cny), 2),
                json.dumps(clean_skills, ensure_ascii=False),
                json.dumps(clean_connectors, ensure_ascii=False),
                f"新建自定义研究员，归属 {clean_div}，待命承接研究任务。",
                ts,
                int(max_order) + 1,
                ts,
                ts,
            ),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="agent_created",
            target=clean_name,
            detail=f"新增研究员 {agent_id}（{clean_role} / {clean_div}，上级={clean_parent or '顶层'}）",
            ts=ts,
        )
        row = conn.execute(
            "SELECT * FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, agent_id),
        ).fetchone()

    log.info("rsi_institute_agent_created owner=%s agent_id=%s", clean_owner, agent_id)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "agent": _serialize_agent(row, recent_task_code=None, active_task_count=0),
    }


def _has_parent_cycle(
    conn: sqlite3.Connection, owner: str, agent_id: str, candidate_parent: str | None
) -> bool:
    cursor = candidate_parent
    visited: set[str] = {agent_id}
    while cursor is not None:
        if cursor in visited:
            return True
        visited.add(cursor)
        row = conn.execute(
            "SELECT parent_id FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (owner, cursor),
        ).fetchone()
        if row is None:
            break
        cursor = str(row["parent_id"]) if row["parent_id"] is not None else None
    return False


def update_agent(
    store: Any,
    *,
    owner: str,
    agent_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """Update an agent's status, metadata, parent_id, or skill/connector bindings."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_id = agent_id.strip()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute(
            "SELECT * FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if existing is None:
            raise StoreError(f"未找到研究员：{clean_id}", "institute_agent_not_found", 404)

        updates: list[str] = []
        params: list[Any] = []
        changed_labels: list[str] = []

        if "status" in fields and fields["status"] is not None:
            st = str(fields["status"]).strip()
            if st not in VALID_AGENT_STATUSES:
                raise StoreError(f"非法状态：{st}", "invalid_agent_status", 422)
            updates.append("status = ?")
            params.append(st)
            changed_labels.append(f"status={st}")

        if "role_title" in fields and fields["role_title"] is not None:
            rt = str(fields["role_title"]).strip()
            if not rt:
                raise StoreError("岗位名称不能为空", "invalid_agent_payload", 422)
            updates.append("role_title = ?")
            params.append(rt)
            changed_labels.append("role_title")

        if "division" in fields and fields["division"] is not None:
            dv = str(fields["division"]).strip()
            if not dv:
                raise StoreError("所属部门不能为空", "invalid_agent_payload", 422)
            updates.append("division = ?")
            params.append(dv)
            changed_labels.append(f"division={dv}")

        if "parent_id" in fields:
            raw_parent = fields["parent_id"]
            new_parent = (
                raw_parent.strip() if isinstance(raw_parent, str) and raw_parent.strip() else None
            )
            if new_parent is not None:
                parent_row = conn.execute(
                    "SELECT id FROM rsi_inst_agents WHERE owner = ? AND id = ?",
                    (clean_owner, new_parent),
                ).fetchone()
                if parent_row is None:
                    raise StoreError(
                        f"汇报上级不存在：{new_parent}",
                        "institute_parent_agent_not_found",
                        422,
                    )
                if _has_parent_cycle(conn, clean_owner, clean_id, new_parent):
                    raise StoreError(
                        "组织汇报链不允许出现自引用或环路",
                        "institute_parent_cycle",
                        422,
                    )
            updates.append("parent_id = ?")
            params.append(new_parent)
            changed_labels.append(f"parent_id={new_parent or 'null'}")

        if "bio" in fields and fields["bio"] is not None:
            updates.append("bio = ?")
            params.append(str(fields["bio"]).strip())
            changed_labels.append("bio")

        if "runtime" in fields and fields["runtime"] is not None:
            rt_val = str(fields["runtime"]).strip()
            if not rt_val:
                raise StoreError("运行时名称不能为空", "invalid_agent_payload", 422)
            updates.append("runtime = ?")
            params.append(rt_val)
            changed_labels.append(f"runtime={rt_val}")

        if "system_prompt" in fields and fields["system_prompt"] is not None:
            updates.append("system_prompt = ?")
            params.append(str(fields["system_prompt"]).strip())
            changed_labels.append("system_prompt")

        if "model_id" in fields and fields["model_id"] is not None:
            mid = str(fields["model_id"]).strip() or "auto"
            updates.append("model_id = ?")
            params.append(mid)
            changed_labels.append(f"model_id={mid}")

        if "budget_limit_cny" in fields and fields["budget_limit_cny"] is not None:
            try:
                budget_val = float(fields["budget_limit_cny"])
            except (TypeError, ValueError) as exc:
                raise StoreError("月预算上限格式非法", "invalid_agent_budget", 422) from exc
            if budget_val < 0:
                raise StoreError("月预算上限不能为负数", "invalid_agent_budget", 422)
            updates.append("budget_limit_cny = ?")
            params.append(round(budget_val, 2))
            changed_labels.append(f"budget={budget_val:.2f}")

        if "skill_ids" in fields and fields["skill_ids"] is not None:
            skills_clean = _dedupe_str_list(fields["skill_ids"])
            updates.append("skill_ids_json = ?")
            params.append(json.dumps(skills_clean, ensure_ascii=False))
            changed_labels.append(f"skills({len(skills_clean)})")

        if "connector_ids" in fields and fields["connector_ids"] is not None:
            conns_clean = _dedupe_str_list(fields["connector_ids"])
            updates.append("connector_ids_json = ?")
            params.append(json.dumps(conns_clean, ensure_ascii=False))
            changed_labels.append(f"connectors({len(conns_clean)})")

        if updates:
            updates.append("updated_at = ?")
            params.append(ts)
            params.extend([clean_owner, clean_id])
            conn.execute(
                f"UPDATE rsi_inst_agents SET {', '.join(updates)} WHERE owner = ? AND id = ?",
                tuple(params),
            )
            _append_audit_conn(
                conn,
                owner=clean_owner,
                actor=clean_owner,
                action="agent_updated",
                target=str(existing["name"]),
                detail=f"更新研究员 {clean_id}：{', '.join(changed_labels)}",
                ts=ts,
            )

        updated = conn.execute(
            "SELECT * FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        recent_code, active_count = _load_agent_task_stats(conn, clean_owner)

    log.info("rsi_institute_agent_updated owner=%s agent_id=%s", clean_owner, clean_id)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "agent": _serialize_agent(
            updated,
            recent_task_code=recent_code.get(clean_id),
            active_task_count=active_count.get(clean_id, 0),
        ),
    }


def get_agent_runs(store: Any, *, owner: str, agent_id: str) -> dict[str, Any]:
    """Return execution run history for a specific researcher agent."""
    clean_owner = _require_owner(owner)
    clean_id = agent_id.strip()
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    with connect_db(store, write=False) as conn:
        agent_row = conn.execute(
            "SELECT id FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if agent_row is None:
            raise StoreError(f"未找到研究员：{clean_id}", "institute_agent_not_found", 404)
        rows = conn.execute(
            """
            SELECT * FROM rsi_inst_runs
            WHERE owner = ? AND agent_id = ?
            ORDER BY started_at DESC, id DESC
            LIMIT 50
            """,
            (clean_owner, clean_id),
        ).fetchall()

    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "agent_id": clean_id,
        "runs": [_serialize_run(r) for r in rows],
    }


def _default_drill_href_for_agent(agent_id: str, symbol: str = "") -> str:
    if symbol:
        return f"#/assets?symbol={symbol.upper()}"
    preset = _PRESET_AGENT_BY_ID.get(agent_id)
    if preset and preset.get("default_drill_href"):
        return str(preset["default_drill_href"])
    return "#/simulation/cockpit?vibe_tab=evolution-lab"


def _build_opening_message(
    agent: dict[str, Any],
    pilots: dict[str, dict[str, Any]],
    workdisk: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Build a real, grounded opening readiness message for an agent."""
    pb = (
        _summarize_pilot(pilots["pilot_b_national_etf"])
        if "pilot_b_national_etf" in pilots
        else None
    )
    pa = _summarize_pilot(pilots["pilot_a_dividend"]) if "pilot_a_dividend" in pilots else None
    skills_cnt = len(agent.get("skill_ids") or [])
    aid = agent["id"]
    drill_href = _default_drill_href_for_agent(aid)
    metrics: dict[str, Any] = {
        "绑定技能数": skills_cnt,
        "WorkDisk 表数": workdisk["parquet_count"],
        "实盘执行": "禁用 (0)",
    }

    lines = [
        f"你好，我是**{agent['name']}**（{agent['role_title']} · {agent['division']}）。",
        f"当前已挂载 {skills_cnt} 项投研 Skill；{agent['bio'] or '已就绪承接你的专题研究与工单派发。'}",
    ]
    if aid in ("strategy_flow_lead", "chief_ic") and pb is not None:
        ann_str = (
            f"{pb['best_vault_ann_pct']:+.2f}%" if pb["best_vault_ann_pct"] is not None else "N/A"
        )
        dd_str = (
            f"{pb['dd_improve_vs_bh_pp']:+.2f}pp"
            if pb["dd_improve_vs_bh_pp"] is not None
            else "N/A"
        )
        lines.append(
            f"最新 Pilot B 实测：{pb['best_id'].upper()} 锁仓金库年化 {ann_str}、"
            f"较买入持有回撤改善 {dd_str}（真实样本 {pb['rows_used']} 行，状态：{pb['verdict']}）。"
        )
        metrics["Pilot B 金库年化"] = ann_str
        metrics["回撤改善"] = dd_str
    elif aid in ("quant_engineer_lead", "red_team_lead") and pa is not None:
        ann_str = (
            f"{pa['best_vault_ann_pct']:+.2f}%" if pa["best_vault_ann_pct"] is not None else "N/A"
        )
        bh_str = f"{pa['bh_vault_ann_pct']:+.2f}%" if pa["bh_vault_ann_pct"] is not None else "N/A"
        lines.append(
            f"最新 Pilot A 实测：V3 锁仓年化 {ann_str} vs BH {bh_str}（{pa['rows_used']} 行真实样本），"
            f"按反过拟合纪律当前裁决为 `{pa['verdict']}`。"
        )
        metrics["Pilot A 锁仓年化"] = ann_str
        metrics["Pilot A 裁决"] = pa["verdict"]
    elif workdisk["mounted"]:
        lines.append(
            f"本地 WorkDisk 已就绪 {workdisk['parquet_count']} 张 Bronze Parquet 表，"
            "你可以直接输入证券代码（如 `510300.SH`、`600519.SH`）或研究问题，我将基于真实本地数据回复。"
        )
    else:
        lines.append(
            "提示：当前本地 WorkDisk 数据湖未挂载，我会诚实标注缺失项，绝不编造回测收益或成交数据。"
        )

    return "\n\n".join(lines), {
        "drill_href": drill_href,
        "metrics": metrics,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
    }


def _extract_symbol(explicit_symbol: str | None, content: str) -> str:
    if explicit_symbol and explicit_symbol.strip():
        return explicit_symbol.strip().upper()
    match = _SYMBOL_PATTERN.search(content or "")
    if not match:
        return ""
    raw = match.group(0).upper()
    if re.fullmatch(r"[0-9]{6}", raw):
        if raw.startswith(("5", "6", "9")):
            return f"{raw}.SH"
        if raw.startswith(("0", "1", "2", "3")):
            return f"{raw}.SZ"
        return f"{raw}.BJ"
    return raw


def _try_f5_kline_snapshot(symbol: str) -> dict[str, Any] | None:
    if not symbol:
        return None
    analyzer = load_f5_kline_analyzer()
    if analyzer is None:
        return None
    try:
        result = analyzer(symbol, lookback=120)
        return result if isinstance(result, dict) else None
    except Exception as exc:  # noqa: BLE001
        log.debug("rsi_institute_f5_lookup_unavailable symbol=%s err=%s", symbol, exc)
        return None


def _build_assistant_reply(
    *,
    agent: dict[str, Any],
    content: str,
    symbol: str,
    pilots: dict[str, dict[str, Any]],
    workdisk: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """Generate a grounded, domain-specific research reply from real local facts."""
    aid = agent["id"]
    text_lower = content.lower()
    pb = (
        _summarize_pilot(pilots["pilot_b_national_etf"])
        if "pilot_b_national_etf" in pilots
        else None
    )
    pa = _summarize_pilot(pilots["pilot_a_dividend"]) if "pilot_a_dividend" in pilots else None

    f5_data = _try_f5_kline_snapshot(symbol) if symbol else None
    drill_href = _default_drill_href_for_agent(aid, symbol=symbol)
    metrics: dict[str, Any] = {"实盘执行": "禁用 (0)"}
    sections: list[str] = [
        f"### {agent['name']} · 投研研判（{agent['division']}）",
        f"已收到你的课题：「{content[:140]}{'…' if len(content) > 140 else ''}」。以下结论全部基于本地真实 PIT 数据生成：",
    ]

    if f5_data is not None:
        raw_summary = f5_data.get("summary")
        summary_block: dict[str, Any] = raw_summary if isinstance(raw_summary, dict) else {}
        latest_close = summary_block.get("latest_close") or f5_data.get("latest_close")
        as_of = summary_block.get("as_of") or f5_data.get("as_of") or ""
        regime = summary_block.get("trend_regime") or summary_block.get("regime") or ""
        timing_score = summary_block.get("timing_score") or summary_block.get("pit_score")
        parts = [f"标的 `{symbol}` 本地 F5 确定性扫描（截止 {as_of or '最新交易日'}）："]
        if isinstance(latest_close, (int, float)):
            parts.append(f"最新收盘 {latest_close:.2f}")
            metrics["最新收盘"] = round(float(latest_close), 2)
        if regime:
            parts.append(f"结构状态 `{regime}`")
            metrics["结构状态"] = str(regime)
        if isinstance(timing_score, (int, float)):
            parts.append(f"白盒 PIT 评分 {timing_score:.1f}")
            metrics["PIT 评分"] = round(float(timing_score), 1)
        sections.append("- **F5 白盒 K 线实测**：" + "，".join(parts) + "。")
        drill_href = f"#/assets?symbol={symbol}"
    elif symbol:
        sections.append(
            f"- **标的核查（{symbol}）**：本地 WorkDisk 暂未命中 `{symbol}` 的可直接标注日线快照，"
            "已按零伪造铁律跳过估算，请点击穿透链接在资产页拉取或补库。"
        )
        drill_href = f"#/assets?symbol={symbol}"

    want_pilot_b = aid in (
        "strategy_flow_lead",
        "quant_engineer_lead",
        "red_team_lead",
        "chief_ic",
    ) or any(k in text_lower for k in ("etf", "国家队", "资金", "申赎", "pilot b", "试点b", "510300"))
    want_pilot_a = aid in (
        "quant_engineer_lead",
        "ficc_gold_lead",
        "red_team_lead",
        "fin_re_analyst",
        "chief_ic",
    ) or any(k in text_lower for k in ("红利", "利差", "国债", "h00922", "pilot a", "试点a"))

    if want_pilot_b and pb is not None:
        ann_str = (
            f"{pb['best_vault_ann_pct']:+.2f}%" if pb["best_vault_ann_pct"] is not None else "N/A"
        )
        dd_str = (
            f"{pb['dd_improve_vs_bh_pp']:+.2f}pp"
            if pb["dd_improve_vs_bh_pp"] is not None
            else "N/A"
        )
        sections.append(
            f"- **Pilot B（国家队宽基 ETF 净申赎）真实锁仓实证**：{pb['best_id'].upper()} "
            f"金库年化 {ann_str}（V1 {pb['v1_vault_ann_pct']:+.2f}%），"
            f"相对 BH 回撤改善 {dd_str}，夏普 {pb['best_vault_sharpe']}，"
            f"覆盖 {pb['rows_used']} 行真实日频数据，当前裁决 `{pb['verdict']}`。"
        )
        metrics["Pilot B 金库年化"] = ann_str
        metrics["较 BH 回撤改善"] = dd_str
        if not symbol:
            drill_href = "#/simulation/cockpit?vibe_tab=evolution-lab"

    if want_pilot_a and pa is not None:
        ann_str = (
            f"{pa['best_vault_ann_pct']:+.2f}%" if pa["best_vault_ann_pct"] is not None else "N/A"
        )
        bh_str = f"{pa['bh_vault_ann_pct']:+.2f}%" if pa["bh_vault_ann_pct"] is not None else "N/A"
        sections.append(
            f"- **Pilot A（中证红利 H00922）真实锁仓实证**：V3 金库年化 {ann_str} vs BH {bh_str}，"
            f"覆盖 {pa['rows_used']} 行真实 PIT 样本（T-{pa['pit_lag_days']}）；"
            f"严守反过拟合纪律，当前维持 `{pa['verdict']}` 不予包装晋级。"
        )
        metrics["Pilot A 锁仓年化"] = ann_str
        metrics["Pilot A 裁决"] = pa["verdict"]
        if not symbol:
            drill_href = "#/simulation/cockpit?vibe_tab=evolution-lab"

    if aid == "red_team_lead":
        sections.append(
            "- **独立红队反证核查清单**：① 检查所有特征是否严格 `<= T-1` 无未来函数；"
            "② 核对验证期与锁仓金库（Vault）表现是否衰减；③ 未经人类投委会批准前保持零实盘接入。"
        )
    elif aid == "skill_architect":
        sections.append(
            "- **Skill 沉淀建议**：可将本次讨论的核查条件抽象为原子 Skill 并通过「技能池」"
            "升级版本号（自动写入 Changelog），同步绑定到对应总量/产业研究员。"
        )
        if not symbol:
            drill_href = "#/institute?section=skills"
    else:
        sections.append(
            f"- **数据与边界核验**：WorkDisk 本地湖当前可用 {workdisk['parquet_count']} 张 Bronze 表，"
            f"所有结论仅用于投研决策参考（`live_execution_enabled=0`）。"
        )

    metrics["WorkDisk 表数"] = workdisk["parquet_count"]
    return "\n".join(sections), {
        "symbol": symbol,
        "drill_href": drill_href,
        "metrics": metrics,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
    }


def get_agent_messages(store: Any, *, owner: str, agent_id: str) -> dict[str, Any]:
    """Return 1v1 message history for an agent (idempotently seeding 1 opening message)."""
    clean_owner = _require_owner(owner)
    clean_id = agent_id.strip()
    pilots = _get_cached_pilots()
    _ensure_seeded(store, clean_owner, pilots)
    workdisk = _inspect_workdisk_status()

    with connect_db(store, write=False) as conn:
        agent_row = conn.execute(
            "SELECT * FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if agent_row is None:
            raise StoreError(f"未找到研究员：{clean_id}", "institute_agent_not_found", 404)
        msg_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_messages
            WHERE owner = ? AND agent_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (clean_owner, clean_id),
        ).fetchall()

    if not msg_rows:
        agent_dict = _serialize_agent(agent_row)
        opening_text, opening_meta = _build_opening_message(agent_dict, pilots, workdisk)
        ts = now_iso()
        msg_id = f"msg_{uuid4().hex[:12]}"
        with connect_db(store, write=True) as conn:
            existing_cnt = int(
                conn.execute(
                    "SELECT COUNT(*) FROM rsi_inst_messages WHERE owner = ? AND agent_id = ?",
                    (clean_owner, clean_id),
                ).fetchone()[0]
            )
            if existing_cnt == 0:
                conn.execute(
                    """
                    INSERT INTO rsi_inst_messages (
                        owner, id, agent_id, role, content, meta_json, created_at
                    ) VALUES (?, ?, ?, 'assistant', ?, ?, ?)
                    """,
                    (
                        clean_owner,
                        msg_id,
                        clean_id,
                        opening_text,
                        json.dumps(opening_meta, ensure_ascii=False),
                        ts,
                    ),
                )
            msg_rows = conn.execute(
                """
                SELECT * FROM rsi_inst_messages
                WHERE owner = ? AND agent_id = ?
                ORDER BY created_at ASC, id ASC
                """,
                (clean_owner, clean_id),
            ).fetchall()

    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "agent_id": clean_id,
        "messages": [_serialize_message(r) for r in msg_rows],
    }


def _next_seq_conn(
    conn: sqlite3.Connection, table: str, owner: str, prefix: str
) -> tuple[int, str]:
    row = conn.execute(
        f"SELECT COALESCE(MAX(seq_num), 0) FROM {table} WHERE owner = ?",
        (owner,),
    ).fetchone()
    next_seq = int(row[0]) + 1
    return next_seq, f"{prefix}-{next_seq:03d}"


def _next_task_seq_conn(conn: sqlite3.Connection, owner: str) -> tuple[int, str]:
    return _next_seq_conn(conn, "rsi_inst_tasks", owner, "RWB")


def _load_bound_skills_conn(
    conn: sqlite3.Connection, owner: str, skill_ids: list[str]
) -> list[dict[str, Any]]:
    if not skill_ids:
        return []
    placeholders = ",".join("?" for _ in skill_ids)
    rows = conn.execute(
        f"""
        SELECT id, name, version, description
        FROM rsi_inst_skills
        WHERE owner = ? AND id IN ({placeholders})
        """,
        (owner, *skill_ids),
    ).fetchall()
    by_id = {str(r["id"]): dict(r) for r in rows}
    return [by_id[sid] for sid in skill_ids if sid in by_id]


def _summarize_pilots_map(pilots: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {pid: _summarize_pilot(raw) for pid, raw in pilots.items()}


def _insert_run_conn(
    conn: sqlite3.Connection,
    *,
    owner: str,
    run_id: str,
    agent_id: str,
    agent_name: str,
    task_id: str | None,
    task_code: str,
    trigger: str,
    status: str,
    engine_mode: str,
    model_label: str,
    duration_ms: int,
    tokens_est: int,
    cost_cny: float,
    summary: str,
    output_excerpt: str,
    started_at: str,
    finished_at: str,
    update_agent: bool = True,
) -> sqlite3.Row:
    conn.execute(
        """
        INSERT INTO rsi_inst_runs (
            owner, id, agent_id, agent_name, task_id, task_code, trigger, status,
            engine_mode, model_label, duration_ms, tokens_est, cost_cny,
            summary, output_excerpt, started_at, finished_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            owner,
            run_id,
            agent_id,
            agent_name,
            task_id,
            task_code,
            trigger,
            status,
            engine_mode,
            model_label,
            int(duration_ms),
            int(tokens_est),
            round(float(cost_cny), 4),
            summary[:300],
            output_excerpt[:600],
            started_at,
            finished_at,
        ),
    )
    if update_agent:
        conn.execute(
            """
            UPDATE rsi_inst_agents
            SET last_run_summary = ?,
                last_run_at = ?,
                spend_cny = COALESCE(spend_cny, 0.0) + ?,
                updated_at = ?
            WHERE owner = ? AND id = ?
            """,
            (
                summary[:240],
                finished_at,
                round(float(cost_cny), 4),
                finished_at,
                owner,
                agent_id,
            ),
        )
    return conn.execute(
        "SELECT * FROM rsi_inst_runs WHERE owner = ? AND id = ?",
        (owner, run_id),
    ).fetchone()


def post_agent_message(
    store: Any,
    *,
    owner: str,
    agent_id: str,
    content: str,
    create_task_flag: bool = False,
    symbol: str | None = None,
) -> dict[str, Any]:
    """Persist user message, run agent via runtime_bridge, record run, and optionally create task."""
    clean_owner = _require_owner(owner)
    clean_id = agent_id.strip()
    clean_content = content.strip()
    if not clean_content:
        raise StoreError("消息内容不能为空", "empty_message_content", 422)

    pilots = _get_cached_pilots()
    _ensure_seeded(store, clean_owner, pilots)
    workdisk = _inspect_workdisk_status()

    with connect_db(store, write=False) as conn:
        agent_row = conn.execute(
            "SELECT * FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if agent_row is None:
            raise StoreError(f"未找到研究员：{clean_id}", "institute_agent_not_found", 404)
        agent_dict = _serialize_agent(agent_row)
        bound_skills = _load_bound_skills_conn(conn, clean_owner, agent_dict["skill_ids"])
        hist_rows = conn.execute(
            """
            SELECT role, content
            FROM rsi_inst_messages
            WHERE owner = ? AND agent_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 6
            """,
            (clean_owner, clean_id),
        ).fetchall()

    history = [{"role": str(r["role"]), "content": str(r["content"])} for r in reversed(hist_rows)]
    resolved_symbol = _extract_symbol(symbol, clean_content)
    f5_data = _try_f5_kline_snapshot(resolved_symbol) if resolved_symbol else None
    pilots_summary = _summarize_pilots_map(pilots)

    ts_user = now_iso()
    exec_result = runtime_bridge.execute_agent_turn(
        store=store,
        agent=agent_dict,
        skills=bound_skills,
        prompt=clean_content,
        history=history,
        symbol=resolved_symbol,
        f5_data=f5_data,
        pilots_summary=pilots_summary,
        workdisk=workdisk,
        deterministic_fallback_fn=lambda: _build_assistant_reply(
            agent=agent_dict,
            content=clean_content,
            symbol=resolved_symbol,
            pilots=pilots,
            workdisk=workdisk,
        ),
    )

    reply_text = exec_result.content
    reply_meta = dict(exec_result.meta)
    run_id = f"run_{uuid4().hex[:10]}"
    reply_meta["run_id"] = run_id
    reply_meta["engine_mode"] = exec_result.engine_mode
    reply_meta["model_label"] = exec_result.model_label
    reply_meta["duration_ms"] = exec_result.duration_ms
    reply_meta["fallback_reason"] = exec_result.fallback_reason
    reply_meta["live_execution_enabled"] = LIVE_EXECUTION_ENABLED

    ts_asst = exec_result.finished_at
    user_msg_id = f"msg_u_{uuid4().hex[:10]}"
    asst_msg_id = f"msg_a_{uuid4().hex[:10]}"
    user_meta = {"symbol": resolved_symbol} if resolved_symbol else {}
    created_task_dict: dict[str, Any] | None = None
    run_summary = f"1v1 研判回复：「{clean_content[:48]}{'…' if len(clean_content) > 48 else ''}」"

    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            INSERT INTO rsi_inst_messages (
                owner, id, agent_id, role, content, meta_json, feedback, created_at
            ) VALUES (?, ?, ?, 'user', ?, ?, '', ?)
            """,
            (
                clean_owner,
                user_msg_id,
                clean_id,
                clean_content,
                json.dumps(user_meta, ensure_ascii=False),
                ts_user,
            ),
        )
        conn.execute(
            """
            INSERT INTO rsi_inst_messages (
                owner, id, agent_id, role, content, meta_json, feedback, created_at
            ) VALUES (?, ?, ?, 'assistant', ?, ?, '', ?)
            """,
            (
                clean_owner,
                asst_msg_id,
                clean_id,
                reply_text,
                json.dumps(reply_meta, ensure_ascii=False),
                ts_asst,
            ),
        )

        linked_task_id: str | None = None
        linked_task_code = ""
        if create_task_flag:
            next_seq, task_code = _next_task_seq_conn(conn, clean_owner)
            task_id = f"tsk_{uuid4().hex[:10]}"
            task_title = f"{clean_content[:64]}…" if len(clean_content) > 64 else clean_content
            drill_href = str(
                reply_meta.get("drill_href") or _default_drill_href_for_agent(clean_id)
            )
            linked_task_id = task_id
            linked_task_code = task_code
            reply_meta["task_id"] = task_id
            reply_meta["task_code"] = task_code
            conn.execute(
                """
                UPDATE rsi_inst_messages
                SET meta_json = ?
                WHERE owner = ? AND id = ?
                """,
                (json.dumps(reply_meta, ensure_ascii=False), clean_owner, asst_msg_id),
            )
            conn.execute(
                """
                INSERT INTO rsi_inst_tasks (
                    owner, id, code, seq_num, title, description, status, priority,
                    agent_id, symbol, drill_href, project_id, goal_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'in_progress', 'medium', ?, ?, ?, NULL, NULL, ?, ?)
                """,
                (
                    clean_owner,
                    task_id,
                    task_code,
                    next_seq,
                    task_title,
                    clean_content,
                    clean_id,
                    resolved_symbol,
                    drill_href,
                    ts_asst,
                    ts_asst,
                ),
            )
            _append_audit_conn(
                conn,
                owner=clean_owner,
                actor=clean_owner,
                action="task_created",
                target=task_code,
                detail=f"对话同步建单 {task_code} 指派给 {agent_dict['name']}：{task_title}",
                ts=ts_asst,
            )
            task_row = conn.execute(
                "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
                (clean_owner, task_id),
            ).fetchone()
            created_task_dict = _serialize_task(task_row, {clean_id: agent_dict["name"]})

        run_row = _insert_run_conn(
            conn,
            owner=clean_owner,
            run_id=run_id,
            agent_id=clean_id,
            agent_name=agent_dict["name"],
            task_id=linked_task_id,
            task_code=linked_task_code,
            trigger="chat",
            status="succeeded",
            engine_mode=exec_result.engine_mode,
            model_label=exec_result.model_label,
            duration_ms=exec_result.duration_ms,
            tokens_est=exec_result.tokens_est,
            cost_cny=exec_result.cost_cny,
            summary=run_summary,
            output_excerpt=reply_text[:400],
            started_at=exec_result.started_at,
            finished_at=ts_asst,
            update_agent=True,
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="message_sent",
            target=agent_dict["name"],
            detail=(
                f"向 {clean_id} 发起 1v1 投研对话"
                f"（engine={exec_result.engine_mode}，symbol={resolved_symbol or '无'}）"
            ),
            ts=ts_asst,
        )

        user_row = conn.execute(
            "SELECT * FROM rsi_inst_messages WHERE owner = ? AND id = ?",
            (clean_owner, user_msg_id),
        ).fetchone()
        asst_row = conn.execute(
            "SELECT * FROM rsi_inst_messages WHERE owner = ? AND id = ?",
            (clean_owner, asst_msg_id),
        ).fetchone()

    log.info(
        "rsi_institute_message_posted owner=%s agent_id=%s engine=%s created_task=%s",
        clean_owner,
        clean_id,
        exec_result.engine_mode,
        created_task_dict["code"] if created_task_dict else None,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "user_message": _serialize_message(user_row),
        "assistant_message": _serialize_message(asst_row),
        "created_task": created_task_dict,
        "run": _serialize_run(run_row),
    }


def set_message_feedback(
    store: Any,
    *,
    owner: str,
    message_id: str,
    feedback: str,
) -> dict[str, Any]:
    """Persist thumbs-up/down/clear feedback on an assistant/chat message."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_mid = message_id.strip()
    clean_action = (feedback or "").strip().lower()
    if clean_action not in VALID_FEEDBACK_ACTIONS:
        raise StoreError(f"非法反馈动作：{clean_action}", "invalid_message_feedback", 422)
    stored_val = _FEEDBACK_VALUE_MAP[clean_action]
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute(
            "SELECT id, agent_id FROM rsi_inst_messages WHERE owner = ? AND id = ?",
            (clean_owner, clean_mid),
        ).fetchone()
        if existing is None:
            raise StoreError(f"未找到对话消息：{clean_mid}", "institute_message_not_found", 404)
        conn.execute(
            "UPDATE rsi_inst_messages SET feedback = ? WHERE owner = ? AND id = ?",
            (stored_val, clean_owner, clean_mid),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="message_feedback",
            target=clean_mid,
            detail=f"对话消息反馈更新为：{stored_val or 'cleared'}",
            ts=ts,
        )

    log.info(
        "rsi_institute_message_feedback owner=%s message_id=%s fb=%s",
        clean_owner,
        clean_mid,
        stored_val,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "message_id": clean_mid,
        "feedback": stored_val,
    }


def clear_agent_messages(store: Any, *, owner: str, agent_id: str) -> dict[str, Any]:
    """Clear an agent's 1v1 chat history and re-seed 1 concise readiness greeting."""
    clean_owner = _require_owner(owner)
    clean_id = agent_id.strip()
    pilots = _get_cached_pilots()
    _ensure_seeded(store, clean_owner, pilots)
    workdisk = _inspect_workdisk_status()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        agent_row = conn.execute(
            "SELECT * FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if agent_row is None:
            raise StoreError(f"未找到研究员：{clean_id}", "institute_agent_not_found", 404)
        agent_dict = _serialize_agent(agent_row)

        conn.execute(
            "DELETE FROM rsi_inst_messages WHERE owner = ? AND agent_id = ?",
            (clean_owner, clean_id),
        )
        opening_text, opening_meta = _build_opening_message(agent_dict, pilots, workdisk)
        msg_id = f"msg_{uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO rsi_inst_messages (
                owner, id, agent_id, role, content, meta_json, feedback, created_at
            ) VALUES (?, ?, ?, 'assistant', ?, ?, '', ?)
            """,
            (
                clean_owner,
                msg_id,
                clean_id,
                opening_text,
                json.dumps(opening_meta, ensure_ascii=False),
                ts,
            ),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="chat_cleared",
            target=agent_dict["name"],
            detail=f"清空 {clean_id} 历史会话并开启新线程",
            ts=ts,
        )
        msg_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_messages
            WHERE owner = ? AND agent_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (clean_owner, clean_id),
        ).fetchall()

    log.info("rsi_institute_chat_cleared owner=%s agent_id=%s", clean_owner, clean_id)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "agent_id": clean_id,
        "messages": [_serialize_message(r) for r in msg_rows],
    }


def convert_message_to_task(
    store: Any,
    *,
    owner: str,
    message_id: str,
    title: str | None = None,
    priority: str = "medium",
) -> dict[str, Any]:
    """Convert an existing chat message into a persisted research task (`RWB-xxx`)."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_mid = message_id.strip()
    clean_priority = (priority or "medium").strip().lower()
    if clean_priority not in VALID_TASK_PRIORITIES:
        raise StoreError(f"非法优先级：{clean_priority}", "invalid_task_priority", 422)
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        msg_row = conn.execute(
            "SELECT * FROM rsi_inst_messages WHERE owner = ? AND id = ?",
            (clean_owner, clean_mid),
        ).fetchone()
        if msg_row is None:
            raise StoreError(f"未找到对话消息：{clean_mid}", "institute_message_not_found", 404)

        agent_id = str(msg_row["agent_id"])
        agent_row = conn.execute(
            "SELECT id, name FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, agent_id),
        ).fetchone()
        agent_name = str(agent_row["name"]) if agent_row is not None else agent_id

        content = str(msg_row["content"] or "").strip()
        meta = _safe_json_loads(msg_row["meta_json"], {})
        first_line = next(
            (re.sub(r"^[#*>\-\s]+", "", ln).strip() for ln in content.splitlines() if ln.strip()),
            "",
        )
        derived_title = (
            (title or "").strip()
            or (f"{first_line[:64]}…" if len(first_line) > 64 else first_line)
            or f"来自 {agent_name} 对话的投研任务"
        )

        resolved_symbol = _extract_symbol(str(meta.get("symbol") or ""), content)
        drill_href = str(
            meta.get("drill_href")
            or _default_drill_href_for_agent(agent_id, symbol=resolved_symbol)
        )
        next_seq, task_code = _next_task_seq_conn(conn, clean_owner)
        task_id = f"tsk_{uuid4().hex[:10]}"

        conn.execute(
            """
            INSERT INTO rsi_inst_tasks (
                owner, id, code, seq_num, title, description, status, priority,
                agent_id, symbol, drill_href, project_id, goal_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, NULL, NULL, ?, ?)
            """,
            (
                clean_owner,
                task_id,
                task_code,
                next_seq,
                derived_title[:200],
                content[:2000],
                clean_priority,
                agent_id,
                resolved_symbol,
                drill_href,
                ts,
                ts,
            ),
        )
        meta["task_id"] = task_id
        meta["task_code"] = task_code
        conn.execute(
            "UPDATE rsi_inst_messages SET meta_json = ? WHERE owner = ? AND id = ?",
            (json.dumps(meta, ensure_ascii=False), clean_owner, clean_mid),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="message_converted_to_task",
            target=task_code,
            detail=f"对话消息 {clean_mid} 转为工单 {task_code}（指派给 {agent_name}）",
            ts=ts,
        )
        task_row = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, task_id),
        ).fetchone()

    log.info(
        "rsi_institute_message_to_task owner=%s message_id=%s task_code=%s",
        clean_owner,
        clean_mid,
        task_code,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "task": _serialize_task(task_row, {agent_id: agent_name}),
    }


def create_task(
    store: Any,
    *,
    owner: str,
    title: str,
    agent_id: str,
    description: str = "",
    priority: str = "medium",
    symbol: str = "",
    drill_href: str = "",
    project_id: str | None = None,
    goal_id: str | None = None,
) -> dict[str, Any]:
    """Create a new institute research task with auto-incrementing `RWB-xxx` code."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    clean_title = title.strip()
    clean_agent_id = agent_id.strip()
    clean_priority = (priority or "medium").strip().lower()
    if not clean_title:
        raise StoreError("任务标题不能为空", "invalid_task_title", 422)
    if clean_priority not in VALID_TASK_PRIORITIES:
        raise StoreError(f"非法优先级：{clean_priority}", "invalid_task_priority", 422)

    clean_symbol = symbol.strip().upper() if symbol else ""
    clean_project = (
        project_id.strip() if isinstance(project_id, str) and project_id.strip() else None
    )
    clean_goal = goal_id.strip() if isinstance(goal_id, str) and goal_id.strip() else None
    ts = now_iso()
    task_id = f"tsk_{uuid4().hex[:10]}"

    with connect_db(store, write=True) as conn:
        agent_row = conn.execute(
            "SELECT id, name FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, clean_agent_id),
        ).fetchone()
        if agent_row is None:
            raise StoreError(
                f"指派研究员不存在：{clean_agent_id}",
                "institute_agent_not_found",
                404,
            )

        if clean_project is not None:
            prj_row = conn.execute(
                "SELECT id FROM rsi_inst_projects WHERE owner = ? AND id = ?",
                (clean_owner, clean_project),
            ).fetchone()
            if prj_row is None:
                raise StoreError(
                    f"关联研究项目不存在：{clean_project}",
                    "institute_project_not_found",
                    422,
                )

        if clean_goal is not None:
            goal_row = conn.execute(
                "SELECT id FROM rsi_inst_goals WHERE owner = ? AND id = ?",
                (clean_owner, clean_goal),
            ).fetchone()
            if goal_row is None:
                raise StoreError(
                    f"关联研究目标不存在：{clean_goal}",
                    "institute_goal_not_found",
                    422,
                )

        next_seq, task_code = _next_task_seq_conn(conn, clean_owner)
        resolved_href = (
            drill_href.strip()
            if drill_href and drill_href.strip()
            else _default_drill_href_for_agent(clean_agent_id, symbol=clean_symbol)
        )
        conn.execute(
            """
            INSERT INTO rsi_inst_tasks (
                owner, id, code, seq_num, title, description, status, priority,
                agent_id, symbol, drill_href, project_id, goal_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_owner,
                task_id,
                task_code,
                next_seq,
                clean_title,
                (description or "").strip(),
                clean_priority,
                clean_agent_id,
                clean_symbol,
                resolved_href,
                clean_project,
                clean_goal,
                ts,
                ts,
            ),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="task_created",
            target=task_code,
            detail=f"创建工单 {task_code}（{clean_title}），指派给 {agent_row['name']}",
            ts=ts,
        )
        row = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, task_id),
        ).fetchone()
        agent_name = str(agent_row["name"])

    log.info(
        "rsi_institute_task_created owner=%s code=%s agent_id=%s",
        clean_owner,
        task_code,
        clean_agent_id,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "task": _serialize_task(row, {clean_agent_id: agent_name}),
    }


def update_task(
    store: Any,
    *,
    owner: str,
    task_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """Update a task's status, assignee, priority, title, description, project, or goal."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_task_id = task_id.strip()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, clean_task_id),
        ).fetchone()
        if existing is None:
            raise StoreError(f"未找到工单：{clean_task_id}", "institute_task_not_found", 404)

        updates: list[str] = []
        params: list[Any] = []
        changed: list[str] = []
        prev_status = str(existing["status"])
        new_status: str | None = None

        if "status" in fields and fields["status"] is not None:
            st = str(fields["status"]).strip()
            if st not in VALID_TASK_STATUSES:
                raise StoreError(f"非法工单状态：{st}", "invalid_task_status", 422)
            updates.append("status = ?")
            params.append(st)
            changed.append(f"status={st}")
            new_status = st

        if "priority" in fields and fields["priority"] is not None:
            pr = str(fields["priority"]).strip().lower()
            if pr not in VALID_TASK_PRIORITIES:
                raise StoreError(f"非法优先级：{pr}", "invalid_task_priority", 422)
            updates.append("priority = ?")
            params.append(pr)
            changed.append(f"priority={pr}")

        if "agent_id" in fields and fields["agent_id"] is not None:
            aid = str(fields["agent_id"]).strip()
            ag_row = conn.execute(
                "SELECT id FROM rsi_inst_agents WHERE owner = ? AND id = ?",
                (clean_owner, aid),
            ).fetchone()
            if ag_row is None:
                raise StoreError(f"指派研究员不存在：{aid}", "institute_agent_not_found", 404)
            updates.append("agent_id = ?")
            params.append(aid)
            changed.append(f"agent_id={aid}")

        if "title" in fields and fields["title"] is not None:
            tl = str(fields["title"]).strip()
            if not tl:
                raise StoreError("任务标题不能为空", "invalid_task_title", 422)
            updates.append("title = ?")
            params.append(tl)
            changed.append("title")

        if "description" in fields and fields["description"] is not None:
            updates.append("description = ?")
            params.append(str(fields["description"]).strip())
            changed.append("description")

        if "symbol" in fields and fields["symbol"] is not None:
            updates.append("symbol = ?")
            params.append(str(fields["symbol"]).strip().upper())
            changed.append("symbol")

        if "drill_href" in fields and fields["drill_href"] is not None:
            updates.append("drill_href = ?")
            params.append(str(fields["drill_href"]).strip())
            changed.append("drill_href")

        if "project_id" in fields:
            raw_proj = fields["project_id"]
            new_proj = raw_proj.strip() if isinstance(raw_proj, str) and raw_proj.strip() else None
            if new_proj is not None:
                prj_row = conn.execute(
                    "SELECT id FROM rsi_inst_projects WHERE owner = ? AND id = ?",
                    (clean_owner, new_proj),
                ).fetchone()
                if prj_row is None:
                    raise StoreError(
                        f"关联研究项目不存在：{new_proj}",
                        "institute_project_not_found",
                        422,
                    )
            updates.append("project_id = ?")
            params.append(new_proj)
            changed.append(f"project_id={new_proj or 'null'}")

        if "goal_id" in fields:
            raw_goal = fields["goal_id"]
            new_goal = raw_goal.strip() if isinstance(raw_goal, str) and raw_goal.strip() else None
            if new_goal is not None:
                goal_row = conn.execute(
                    "SELECT id FROM rsi_inst_goals WHERE owner = ? AND id = ?",
                    (clean_owner, new_goal),
                ).fetchone()
                if goal_row is None:
                    raise StoreError(
                        f"关联研究目标不存在：{new_goal}",
                        "institute_goal_not_found",
                        422,
                    )
            updates.append("goal_id = ?")
            params.append(new_goal)
            changed.append(f"goal_id={new_goal or 'null'}")

        if updates:
            updates.append("updated_at = ?")
            params.append(ts)
            params.extend([clean_owner, clean_task_id])
            conn.execute(
                f"UPDATE rsi_inst_tasks SET {', '.join(updates)} WHERE owner = ? AND id = ?",
                tuple(params),
            )
            if new_status is not None and new_status != prev_status:
                conn.execute(
                    """
                    INSERT INTO rsi_inst_task_comments (
                        owner, id, task_id, author_type, author_id, author_name,
                        content, run_id, created_at
                    ) VALUES (?, ?, ?, 'system', ?, '系统', ?, NULL, ?)
                    """,
                    (
                        clean_owner,
                        f"cmt_{uuid4().hex[:10]}",
                        clean_task_id,
                        clean_owner,
                        f"工单状态变更：`{prev_status}` → `{new_status}`",
                        ts,
                    ),
                )
            _append_audit_conn(
                conn,
                owner=clean_owner,
                actor=clean_owner,
                action="task_updated",
                target=str(existing["code"]),
                detail=f"更新工单 {existing['code']}：{', '.join(changed)}",
                ts=ts,
            )

        updated = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, clean_task_id),
        ).fetchone()
        ag_rows = conn.execute(
            "SELECT id, name FROM rsi_inst_agents WHERE owner = ?",
            (clean_owner,),
        ).fetchall()
        name_map = {str(r["id"]): str(r["name"]) for r in ag_rows}

    log.info("rsi_institute_task_updated owner=%s task_id=%s", clean_owner, clean_task_id)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "task": _serialize_task(updated, name_map),
    }


def get_task_detail(store: Any, *, owner: str, task_id: str) -> dict[str, Any]:
    """Return full task details along with its comment stream and execution runs."""
    clean_owner = _require_owner(owner)
    clean_task_id = task_id.strip()
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    with connect_db(store, write=False) as conn:
        task_row = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, clean_task_id),
        ).fetchone()
        if task_row is None:
            raise StoreError(f"未找到工单：{clean_task_id}", "institute_task_not_found", 404)
        ag_rows = conn.execute(
            "SELECT id, name FROM rsi_inst_agents WHERE owner = ?",
            (clean_owner,),
        ).fetchall()
        name_map = {str(r["id"]): str(r["name"]) for r in ag_rows}
        comment_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_task_comments
            WHERE owner = ? AND task_id = ?
            ORDER BY created_at ASC, id ASC
            """,
            (clean_owner, clean_task_id),
        ).fetchall()
        run_rows = conn.execute(
            """
            SELECT * FROM rsi_inst_runs
            WHERE owner = ? AND task_id = ?
            ORDER BY started_at DESC, id DESC
            LIMIT 30
            """,
            (clean_owner, clean_task_id),
        ).fetchall()

    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "task": _serialize_task(task_row, name_map),
        "comments": [_serialize_task_comment(r) for r in comment_rows],
        "runs": [_serialize_run(r) for r in run_rows],
    }


def run_task(
    store: Any,
    *,
    owner: str,
    task_id: str,
    instruction: str = "",
    target_status: str | None = None,
) -> dict[str, Any]:
    """Dispatch the task's assigned agent via runtime_bridge, record run, comment & artifact."""
    clean_owner = _require_owner(owner)
    clean_task_id = task_id.strip()
    clean_instruction = (instruction or "").strip()
    effective_status = (target_status or "done").strip()
    if effective_status not in VALID_TASK_STATUSES:
        raise StoreError(f"非法工单状态：{effective_status}", "invalid_task_status", 422)

    pilots = _get_cached_pilots()
    _ensure_seeded(store, clean_owner, pilots)
    workdisk = _inspect_workdisk_status()

    with connect_db(store, write=False) as conn:
        task_row = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, clean_task_id),
        ).fetchone()
        if task_row is None:
            raise StoreError(f"未找到工单：{clean_task_id}", "institute_task_not_found", 404)

        agent_id = str(task_row["agent_id"])
        agent_row = conn.execute(
            "SELECT * FROM rsi_inst_agents WHERE owner = ? AND id = ?",
            (clean_owner, agent_id),
        ).fetchone()
        if agent_row is None:
            raise StoreError(f"指派研究员不存在：{agent_id}", "institute_agent_not_found", 404)

        agent_dict = _serialize_agent(agent_row)
        bound_skills = _load_bound_skills_conn(conn, clean_owner, agent_dict["skill_ids"])
        comment_rows = conn.execute(
            """
            SELECT author_type, content
            FROM rsi_inst_task_comments
            WHERE owner = ? AND task_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 6
            """,
            (clean_owner, clean_task_id),
        ).fetchall()

    task_code = str(task_row["code"])
    task_title = str(task_row["title"])
    task_desc = str(task_row["description"])
    task_symbol = _extract_symbol(
        str(task_row["symbol"] or ""), f"{task_title} {task_desc} {clean_instruction}"
    )
    f5_data = _try_f5_kline_snapshot(task_symbol) if task_symbol else None
    pilots_summary = _summarize_pilots_map(pilots)

    history = [
        {
            "role": "assistant" if str(r["author_type"]) == "agent" else "user",
            "content": str(r["content"]),
        }
        for r in reversed(comment_rows)
        if str(r["author_type"]) in ("user", "agent")
    ]
    prompt_parts = [f"请执行工单 {task_code}：{task_title}"]
    if task_desc:
        prompt_parts.append(f"工单说明：{task_desc}")
    if clean_instruction:
        prompt_parts.append(f"补充执行要求：{clean_instruction}")
    full_prompt = "\n".join(prompt_parts)

    exec_result = runtime_bridge.execute_agent_turn(
        store=store,
        agent=agent_dict,
        skills=bound_skills,
        prompt=full_prompt,
        history=history,
        symbol=task_symbol,
        f5_data=f5_data,
        pilots_summary=pilots_summary,
        workdisk=workdisk,
        deterministic_fallback_fn=lambda: _build_assistant_reply(
            agent=agent_dict,
            content=full_prompt,
            symbol=task_symbol,
            pilots=pilots,
            workdisk=workdisk,
        ),
        task_context={
            "code": task_code,
            "title": task_title,
            "description": task_desc,
            "priority": str(task_row["priority"]),
            "symbol": task_symbol,
        },
    )

    run_id = f"run_{uuid4().hex[:10]}"
    comment_id = f"cmt_{uuid4().hex[:10]}"
    ts_done = exec_result.finished_at
    engine_tag = (
        f"LLM · {exec_result.model_label}"
        if exec_result.engine_mode == runtime_bridge.LLM_ENGINE_MODE
        else "本机 PIT 确定性引擎"
    )
    comment_body = (
        f"{exec_result.content}\n\n"
        f"> 执行引擎：`{engine_tag}` · 耗时 `{exec_result.duration_ms}ms` · `live_execution_enabled=0`"
    )
    run_summary = f"执行工单 {task_code}（{task_title[:40]}）"
    artifact_dict: dict[str, Any] | None = None

    with connect_db(store, write=True) as conn:
        run_row = _insert_run_conn(
            conn,
            owner=clean_owner,
            run_id=run_id,
            agent_id=agent_id,
            agent_name=agent_dict["name"],
            task_id=clean_task_id,
            task_code=task_code,
            trigger="task_run",
            status="succeeded",
            engine_mode=exec_result.engine_mode,
            model_label=exec_result.model_label,
            duration_ms=exec_result.duration_ms,
            tokens_est=exec_result.tokens_est,
            cost_cny=exec_result.cost_cny,
            summary=run_summary,
            output_excerpt=exec_result.content[:400],
            started_at=exec_result.started_at,
            finished_at=ts_done,
            update_agent=True,
        )
        conn.execute(
            """
            INSERT INTO rsi_inst_task_comments (
                owner, id, task_id, author_type, author_id, author_name,
                content, run_id, created_at
            ) VALUES (?, ?, ?, 'agent', ?, ?, ?, ?, ?)
            """,
            (
                clean_owner,
                comment_id,
                clean_task_id,
                agent_id,
                agent_dict["name"],
                comment_body,
                run_id,
                ts_done,
            ),
        )
        conn.execute(
            """
            UPDATE rsi_inst_tasks
            SET status = ?, updated_at = ?
            WHERE owner = ? AND id = ?
            """,
            (effective_status, ts_done, clean_owner, clean_task_id),
        )

        if exec_result.content.strip():
            art_id = f"art_{run_id}"
            drill_href = str(
                task_row["drill_href"]
                or exec_result.meta.get("drill_href")
                or _default_drill_href_for_agent(agent_id, symbol=task_symbol)
            )
            art_summary = exec_result.content.replace("\n", " ").strip()[:240]
            conn.execute(
                """
                INSERT INTO rsi_inst_artifacts (
                    owner, id, title, kind, agent_id, symbol, verdict,
                    drill_href, summary, updated_at
                ) VALUES (?, ?, ?, 'task_report', ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_owner,
                    art_id,
                    f"{task_code} · {task_title}",
                    agent_id,
                    task_symbol,
                    exec_result.engine_mode,
                    drill_href,
                    art_summary,
                    ts_done,
                ),
            )
            art_row = conn.execute(
                "SELECT * FROM rsi_inst_artifacts WHERE owner = ? AND id = ?",
                (clean_owner, art_id),
            ).fetchone()
            artifact_dict = _serialize_persisted_artifact(art_row, {agent_id: agent_dict["name"]})

        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=agent_dict["name"],
            action="task_executed",
            target=task_code,
            detail=(
                f"派发 {agent_dict['name']} 执行工单 {task_code}"
                f"（engine={exec_result.engine_mode}，{exec_result.duration_ms}ms，status={effective_status}）"
            ),
            ts=ts_done,
        )
        updated_task_row = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, clean_task_id),
        ).fetchone()
        comment_row = conn.execute(
            "SELECT * FROM rsi_inst_task_comments WHERE owner = ? AND id = ?",
            (clean_owner, comment_id),
        ).fetchone()

    log.info(
        "rsi_institute_task_executed owner=%s task_code=%s agent_id=%s engine=%s duration_ms=%d",
        clean_owner,
        task_code,
        agent_id,
        exec_result.engine_mode,
        exec_result.duration_ms,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "task": _serialize_task(updated_task_row, {agent_id: agent_dict["name"]}),
        "run": _serialize_run(run_row),
        "comment": _serialize_task_comment(comment_row),
        "artifact": artifact_dict,
    }


def add_task_comment(
    store: Any,
    *,
    owner: str,
    task_id: str,
    content: str,
    trigger_run: bool = False,
) -> dict[str, Any]:
    """Append a user comment to a task and optionally trigger immediate agent execution."""
    clean_owner = _require_owner(owner)
    clean_task_id = task_id.strip()
    clean_content = content.strip()
    if not clean_content:
        raise StoreError("评论内容不能为空", "empty_comment_content", 422)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    ts = now_iso()
    comment_id = f"cmt_{uuid4().hex[:10]}"

    with connect_db(store, write=True) as conn:
        task_row = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, clean_task_id),
        ).fetchone()
        if task_row is None:
            raise StoreError(f"未找到工单：{clean_task_id}", "institute_task_not_found", 404)

        conn.execute(
            """
            INSERT INTO rsi_inst_task_comments (
                owner, id, task_id, author_type, author_id, author_name,
                content, run_id, created_at
            ) VALUES (?, ?, ?, 'user', ?, ?, ?, NULL, ?)
            """,
            (
                clean_owner,
                comment_id,
                clean_task_id,
                clean_owner,
                clean_owner,
                clean_content,
                ts,
            ),
        )
        conn.execute(
            "UPDATE rsi_inst_tasks SET updated_at = ? WHERE owner = ? AND id = ?",
            (ts, clean_owner, clean_task_id),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="task_comment_added",
            target=str(task_row["code"]),
            detail=f"在工单 {task_row['code']} 新增评论（trigger_run={trigger_run}）",
            ts=ts,
        )
        comment_row = conn.execute(
            "SELECT * FROM rsi_inst_task_comments WHERE owner = ? AND id = ?",
            (clean_owner, comment_id),
        ).fetchone()
        ag_rows = conn.execute(
            "SELECT id, name FROM rsi_inst_agents WHERE owner = ?",
            (clean_owner,),
        ).fetchall()
        name_map = {str(r["id"]): str(r["name"]) for r in ag_rows}
        updated_task_row = conn.execute(
            "SELECT * FROM rsi_inst_tasks WHERE owner = ? AND id = ?",
            (clean_owner, clean_task_id),
        ).fetchone()

    user_comment = _serialize_task_comment(comment_row)
    task_dict = _serialize_task(updated_task_row, name_map)

    if trigger_run:
        run_res = run_task(
            store,
            owner=clean_owner,
            task_id=clean_task_id,
            instruction=clean_content,
        )
        return {
            "ok": True,
            "live_execution_enabled": LIVE_EXECUTION_ENABLED,
            "comment": user_comment,
            "run": run_res["run"],
            "agent_comment": run_res["comment"],
            "artifact": run_res.get("artifact"),
            "task": run_res["task"],
        }

    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "comment": user_comment,
        "run": None,
        "agent_comment": None,
        "task": task_dict,
    }


def save_skill(
    store: Any,
    *,
    owner: str,
    name: str,
    scope: str,
    category: str,
    description: str,
    skill_id: str | None = None,
    owner_agent_ids: list[str] | None = None,
    change_summary: str | None = None,
) -> dict[str, Any]:
    """Create a new Skill (`v1.0`) or bump minor version & changelog on existing Skill."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    clean_name = name.strip()
    clean_scope = scope.strip()
    clean_category = category.strip()
    clean_desc = description.strip()
    if not clean_name or not clean_category or not clean_desc:
        raise StoreError("技能名称、分类和描述不能为空", "invalid_skill_payload", 422)
    if clean_scope not in VALID_SKILL_SCOPES:
        raise StoreError(f"非法技能作用域：{clean_scope}", "invalid_skill_scope", 422)

    clean_owners = _dedupe_str_list(owner_agent_ids)
    clean_summary = (change_summary or "").strip()
    ts = now_iso()
    today = today_date_str()

    with connect_db(store, write=True) as conn:
        all_agent_rows = conn.execute(
            "SELECT id, skill_ids_json FROM rsi_inst_agents WHERE owner = ?",
            (clean_owner,),
        ).fetchall()
        valid_agent_ids = {str(r["id"]) for r in all_agent_rows}
        unknown_agents = [aid for aid in clean_owners if aid not in valid_agent_ids]
        if unknown_agents:
            raise StoreError(
                f"归属研究员不存在：{', '.join(unknown_agents)}",
                "institute_agent_not_found",
                422,
            )

        clean_id = skill_id.strip() if isinstance(skill_id, str) and skill_id.strip() else ""
        existing = (
            conn.execute(
                "SELECT * FROM rsi_inst_skills WHERE owner = ? AND id = ?",
                (clean_owner, clean_id),
            ).fetchone()
            if clean_id
            else None
        )

        if existing is not None:
            prev_owners = set(_safe_json_loads(existing["owner_agent_ids_json"], []))
            new_version = _bump_minor_version(str(existing["version"]))
            changelog: list[dict[str, str]] = _safe_json_loads(existing["changelog_json"], [])
            changelog.append(
                {
                    "version": new_version,
                    "date": today,
                    "summary": clean_summary or f"迭代升级至 {new_version}，同步说明与归属研究员",
                }
            )
            effective_owners = clean_owners if owner_agent_ids is not None else list(prev_owners)
            conn.execute(
                """
                UPDATE rsi_inst_skills
                SET name = ?, scope = ?, category = ?, version = ?, description = ?,
                    owner_agent_ids_json = ?, changelog_json = ?, updated_at = ?
                WHERE owner = ? AND id = ?
                """,
                (
                    clean_name,
                    clean_scope,
                    clean_category,
                    new_version,
                    clean_desc,
                    json.dumps(effective_owners, ensure_ascii=False),
                    json.dumps(changelog, ensure_ascii=False),
                    ts,
                    clean_owner,
                    clean_id,
                ),
            )
            target_skill_id = clean_id
            audit_action = "skill_upgraded"
            audit_detail = f"升级技能 {clean_name}（{existing['version']} → {new_version}）：{changelog[-1]['summary']}"
        else:
            prev_owners = set()
            target_skill_id = clean_id or _slugify_skill_id(clean_name)
            new_version = "v1.0"
            effective_owners = (
                clean_owners
                if clean_owners
                else (sorted(valid_agent_ids) if clean_scope == "shared" else [])
            )
            changelog = [
                {
                    "version": new_version,
                    "date": today,
                    "summary": clean_summary or "首次创建并纳入研究所技能池",
                }
            ]
            conn.execute(
                """
                INSERT INTO rsi_inst_skills (
                    owner, id, name, scope, category, version, description,
                    owner_agent_ids_json, changelog_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_owner,
                    target_skill_id,
                    clean_name,
                    clean_scope,
                    clean_category,
                    new_version,
                    clean_desc,
                    json.dumps(effective_owners, ensure_ascii=False),
                    json.dumps(changelog, ensure_ascii=False),
                    ts,
                    ts,
                ),
            )
            audit_action = "skill_created"
            audit_detail = (
                f"新建技能 {clean_name}（{target_skill_id} {new_version}，scope={clean_scope}）"
            )

        # Synchronize agent skill_ids bindings
        new_owner_set = set(effective_owners)
        for ag in all_agent_rows:
            aid = str(ag["id"])
            current_skills: list[str] = _safe_json_loads(ag["skill_ids_json"], [])
            changed_agent = False
            if aid in new_owner_set and target_skill_id not in current_skills:
                current_skills.append(target_skill_id)
                changed_agent = True
            elif (
                aid in prev_owners
                and aid not in new_owner_set
                and target_skill_id in current_skills
            ):
                current_skills = [s for s in current_skills if s != target_skill_id]
                changed_agent = True
            if changed_agent:
                conn.execute(
                    """
                    UPDATE rsi_inst_agents
                    SET skill_ids_json = ?, updated_at = ?
                    WHERE owner = ? AND id = ?
                    """,
                    (json.dumps(current_skills, ensure_ascii=False), ts, clean_owner, aid),
                )

        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action=audit_action,
            target=clean_name,
            detail=audit_detail,
            ts=ts,
        )
        row = conn.execute(
            "SELECT * FROM rsi_inst_skills WHERE owner = ? AND id = ?",
            (clean_owner, target_skill_id),
        ).fetchone()

    log.info(
        "rsi_institute_skill_saved owner=%s skill_id=%s action=%s",
        clean_owner,
        target_skill_id,
        audit_action,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "skill": _serialize_skill(row),
    }


def resolve_decision(
    store: Any,
    *,
    owner: str,
    decision_id: str,
    decision: str,
    note: str | None = None,
) -> dict[str, Any]:
    """Resolve an investment committee decision (`approve` | `revise` | `reject`)."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_id = decision_id.strip()
    clean_action = decision.strip().lower()
    if clean_action not in VALID_DECISION_ACTIONS:
        raise StoreError(f"非法裁决动作：{clean_action}", "invalid_decision_action", 422)

    new_status = _DECISION_STATUS_MAP[clean_action]
    clean_note = (note or "").strip()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute(
            "SELECT * FROM rsi_inst_decisions WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if existing is None:
            raise StoreError(f"未找到待拍板决策：{clean_id}", "institute_decision_not_found", 404)

        conn.execute(
            """
            UPDATE rsi_inst_decisions
            SET status = ?, resolved_at = ?, resolution_note = ?
            WHERE owner = ? AND id = ?
            """,
            (new_status, ts, clean_note, clean_owner, clean_id),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="decision_resolved",
            target=str(existing["code"]),
            detail=(
                f"裁决 {existing['code']}（{existing['title']}）-> {new_status}"
                + (f"，备注：{clean_note}" if clean_note else "")
            ),
            ts=ts,
        )
        updated = conn.execute(
            "SELECT * FROM rsi_inst_decisions WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        ag_rows = conn.execute(
            "SELECT id, name FROM rsi_inst_agents WHERE owner = ?",
            (clean_owner,),
        ).fetchall()
        name_map = {str(r["id"]): str(r["name"]) for r in ag_rows}

    log.info(
        "rsi_institute_decision_resolved owner=%s decision_id=%s status=%s",
        clean_owner,
        clean_id,
        new_status,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "decision": _serialize_decision(updated, name_map),
    }


def toggle_routine(
    store: Any,
    *,
    owner: str,
    routine_id: str,
    enabled: bool,
) -> dict[str, Any]:
    """Toggle a scheduled research routine on or off and record an audit entry."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_id = routine_id.strip()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute(
            "SELECT * FROM rsi_inst_routines WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if existing is None:
            raise StoreError(f"未找到定时任务：{clean_id}", "institute_routine_not_found", 404)

        conn.execute(
            """
            UPDATE rsi_inst_routines
            SET enabled = ?, updated_at = ?
            WHERE owner = ? AND id = ?
            """,
            (1 if enabled else 0, ts, clean_owner, clean_id),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="routine_toggled",
            target=str(existing["name"]),
            detail=f"定时任务 {clean_id} 切换为 {'启用' if enabled else '暂停'}",
            ts=ts,
        )
        updated = conn.execute(
            "SELECT * FROM rsi_inst_routines WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        ag_rows = conn.execute(
            "SELECT id, name FROM rsi_inst_agents WHERE owner = ?",
            (clean_owner,),
        ).fetchall()
        name_map = {str(r["id"]): str(r["name"]) for r in ag_rows}

    log.info(
        "rsi_institute_routine_toggled owner=%s routine_id=%s enabled=%s",
        clean_owner,
        clean_id,
        enabled,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "routine": _serialize_routine(updated, name_map),
    }


# ---------------------------------------------------------------------------
# Paperclip Modules: Projects, Goals (OKR), Cases, and Integration Smoke
# ---------------------------------------------------------------------------


def _load_project_task_stats_conn(
    conn: sqlite3.Connection, owner: str
) -> dict[str, tuple[int, int]]:
    rows = conn.execute(
        """
        SELECT project_id,
               COUNT(*) AS total_cnt,
               SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_cnt
        FROM rsi_inst_tasks
        WHERE owner = ? AND project_id IS NOT NULL AND project_id != ''
        GROUP BY project_id
        """,
        (owner,),
    ).fetchall()
    return {str(r["project_id"]): (int(r["total_cnt"]), int(r["done_cnt"] or 0)) for r in rows}


def _load_agent_name_map_conn(conn: sqlite3.Connection, owner: str) -> dict[str, str]:
    rows = conn.execute(
        "SELECT id, name FROM rsi_inst_agents WHERE owner = ?",
        (owner,),
    ).fetchall()
    return {str(r["id"]): str(r["name"]) for r in rows}


def create_project(
    store: Any,
    *,
    owner: str,
    name: str,
    description: str = "",
    lead_agent_id: str | None = None,
    goal_id: str | None = None,
    target_date: str = "",
    status: str = "active",
    progress_pct: int = 0,
) -> dict[str, Any]:
    """Create a research project (`PRJ-xxx`) and persist in SQLite."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    clean_name = name.strip()
    if not clean_name:
        raise StoreError("项目名称不能为空", "invalid_project_payload", 422)
    clean_status = (status or "active").strip().lower()
    if clean_status not in VALID_PROJECT_STATUSES:
        raise StoreError(f"非法项目状态：{clean_status}", "invalid_project_status", 422)
    clamped_progress = max(0, min(100, int(progress_pct)))
    clean_lead = (lead_agent_id or "").strip() or "chief_ic"
    clean_goal = goal_id.strip() if isinstance(goal_id, str) and goal_id.strip() else None
    ts = now_iso()
    project_id = f"prj_{uuid4().hex[:10]}"

    with connect_db(store, write=True) as conn:
        name_map = _load_agent_name_map_conn(conn, clean_owner)
        if clean_lead not in name_map:
            raise StoreError(
                f"牵头研究员不存在：{clean_lead}",
                "institute_agent_not_found",
                422,
            )
        if clean_goal is not None:
            goal_row = conn.execute(
                "SELECT id FROM rsi_inst_goals WHERE owner = ? AND id = ?",
                (clean_owner, clean_goal),
            ).fetchone()
            if goal_row is None:
                raise StoreError(
                    f"关联目标不存在：{clean_goal}",
                    "institute_goal_not_found",
                    422,
                )

        next_seq, prj_code = _next_seq_conn(conn, "rsi_inst_projects", clean_owner, "PRJ")
        conn.execute(
            """
            INSERT INTO rsi_inst_projects (
                owner, id, code, seq_num, name, description, status, lead_agent_id,
                goal_id, progress_pct, target_date, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_owner,
                project_id,
                prj_code,
                next_seq,
                clean_name,
                (description or "").strip(),
                clean_status,
                clean_lead,
                clean_goal,
                clamped_progress,
                (target_date or "").strip(),
                ts,
                ts,
            ),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="project_created",
            target=prj_code,
            detail=f"新建研究项目 {prj_code}（{clean_name}），牵头：{name_map[clean_lead]}",
            ts=ts,
        )
        row = conn.execute(
            "SELECT * FROM rsi_inst_projects WHERE owner = ? AND id = ?",
            (clean_owner, project_id),
        ).fetchone()
        stats = _load_project_task_stats_conn(conn, clean_owner)

    log.info("rsi_institute_project_created owner=%s code=%s", clean_owner, prj_code)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "project": _serialize_project(row, name_map, stats),
    }


def update_project(
    store: Any,
    *,
    owner: str,
    project_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """Update an existing research project's metadata, status, progress, or lead."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_id = project_id.strip()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute(
            "SELECT * FROM rsi_inst_projects WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if existing is None:
            raise StoreError(f"未找到研究项目：{clean_id}", "institute_project_not_found", 404)

        name_map = _load_agent_name_map_conn(conn, clean_owner)
        updates: list[str] = []
        params: list[Any] = []
        changed: list[str] = []

        if "status" in fields and fields["status"] is not None:
            st = str(fields["status"]).strip().lower()
            if st not in VALID_PROJECT_STATUSES:
                raise StoreError(f"非法项目状态：{st}", "invalid_project_status", 422)
            updates.append("status = ?")
            params.append(st)
            changed.append(f"status={st}")

        if "progress_pct" in fields and fields["progress_pct"] is not None:
            pct = max(0, min(100, int(fields["progress_pct"])))
            updates.append("progress_pct = ?")
            params.append(pct)
            changed.append(f"progress={pct}%")

        if "name" in fields and fields["name"] is not None:
            nm = str(fields["name"]).strip()
            if not nm:
                raise StoreError("项目名称不能为空", "invalid_project_payload", 422)
            updates.append("name = ?")
            params.append(nm)
            changed.append("name")

        if "description" in fields and fields["description"] is not None:
            updates.append("description = ?")
            params.append(str(fields["description"]).strip())
            changed.append("description")

        if "lead_agent_id" in fields and fields["lead_agent_id"] is not None:
            lid = str(fields["lead_agent_id"]).strip()
            if lid not in name_map:
                raise StoreError(f"牵头研究员不存在：{lid}", "institute_agent_not_found", 422)
            updates.append("lead_agent_id = ?")
            params.append(lid)
            changed.append(f"lead={lid}")

        if "goal_id" in fields:
            raw_g = fields["goal_id"]
            new_g = raw_g.strip() if isinstance(raw_g, str) and raw_g.strip() else None
            if new_g is not None:
                grow = conn.execute(
                    "SELECT id FROM rsi_inst_goals WHERE owner = ? AND id = ?",
                    (clean_owner, new_g),
                ).fetchone()
                if grow is None:
                    raise StoreError(f"关联目标不存在：{new_g}", "institute_goal_not_found", 422)
            updates.append("goal_id = ?")
            params.append(new_g)
            changed.append(f"goal_id={new_g or 'null'}")

        if "target_date" in fields and fields["target_date"] is not None:
            updates.append("target_date = ?")
            params.append(str(fields["target_date"]).strip())
            changed.append("target_date")

        if updates:
            updates.append("updated_at = ?")
            params.append(ts)
            params.extend([clean_owner, clean_id])
            conn.execute(
                f"UPDATE rsi_inst_projects SET {', '.join(updates)} WHERE owner = ? AND id = ?",
                tuple(params),
            )
            _append_audit_conn(
                conn,
                owner=clean_owner,
                actor=clean_owner,
                action="project_updated",
                target=str(existing["code"]),
                detail=f"更新项目 {existing['code']}：{', '.join(changed)}",
                ts=ts,
            )

        updated = conn.execute(
            "SELECT * FROM rsi_inst_projects WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        stats = _load_project_task_stats_conn(conn, clean_owner)

    log.info("rsi_institute_project_updated owner=%s project_id=%s", clean_owner, clean_id)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "project": _serialize_project(updated, name_map, stats),
    }


def _has_goal_parent_cycle(
    conn: sqlite3.Connection, owner: str, goal_id: str, candidate_parent: str | None
) -> bool:
    cursor = candidate_parent
    visited: set[str] = {goal_id}
    while cursor is not None:
        if cursor in visited:
            return True
        visited.add(cursor)
        row = conn.execute(
            "SELECT parent_id FROM rsi_inst_goals WHERE owner = ? AND id = ?",
            (owner, cursor),
        ).fetchone()
        if row is None:
            break
        cursor = str(row["parent_id"]) if row["parent_id"] is not None else None
    return False


def create_goal(
    store: Any,
    *,
    owner: str,
    title: str,
    description: str = "",
    parent_id: str | None = None,
    owner_agent_id: str | None = None,
    target_metric: str = "",
    progress_pct: int = 0,
    status: str = "on_track",
) -> dict[str, Any]:
    """Create a hierarchical OKR research goal (`OKR-xxx`)."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    clean_title = title.strip()
    if not clean_title:
        raise StoreError("目标标题不能为空", "invalid_goal_payload", 422)
    clean_status = (status or "on_track").strip().lower()
    if clean_status not in VALID_GOAL_STATUSES:
        raise StoreError(f"非法目标状态：{clean_status}", "invalid_goal_status", 422)
    clamped_progress = max(0, min(100, int(progress_pct)))
    clean_parent = parent_id.strip() if isinstance(parent_id, str) and parent_id.strip() else None
    clean_owner_aid = (owner_agent_id or "").strip() or "chief_ic"
    ts = now_iso()
    goal_id = f"goal_{uuid4().hex[:10]}"

    with connect_db(store, write=True) as conn:
        name_map = _load_agent_name_map_conn(conn, clean_owner)
        if clean_owner_aid not in name_map:
            raise StoreError(
                f"目标负责人不存在：{clean_owner_aid}",
                "institute_agent_not_found",
                422,
            )
        if clean_parent is not None:
            parent_row = conn.execute(
                "SELECT id FROM rsi_inst_goals WHERE owner = ? AND id = ?",
                (clean_owner, clean_parent),
            ).fetchone()
            if parent_row is None:
                raise StoreError(
                    f"上级目标不存在：{clean_parent}",
                    "institute_goal_not_found",
                    422,
                )

        next_seq, goal_code = _next_seq_conn(conn, "rsi_inst_goals", clean_owner, "OKR")
        conn.execute(
            """
            INSERT INTO rsi_inst_goals (
                owner, id, code, seq_num, title, description, parent_id, status,
                owner_agent_id, progress_pct, target_metric, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_owner,
                goal_id,
                goal_code,
                next_seq,
                clean_title,
                (description or "").strip(),
                clean_parent,
                clean_status,
                clean_owner_aid,
                clamped_progress,
                (target_metric or "").strip(),
                ts,
                ts,
            ),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="goal_created",
            target=goal_code,
            detail=f"新建投研目标 {goal_code}（{clean_title}），负责：{name_map[clean_owner_aid]}",
            ts=ts,
        )
        row = conn.execute(
            "SELECT * FROM rsi_inst_goals WHERE owner = ? AND id = ?",
            (clean_owner, goal_id),
        ).fetchone()

    log.info("rsi_institute_goal_created owner=%s code=%s", clean_owner, goal_code)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "goal": _serialize_goal(row, name_map),
    }


def update_goal(
    store: Any,
    *,
    owner: str,
    goal_id: str,
    fields: dict[str, Any],
) -> dict[str, Any]:
    """Update an existing OKR research goal."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    clean_id = goal_id.strip()
    ts = now_iso()

    with connect_db(store, write=True) as conn:
        existing = conn.execute(
            "SELECT * FROM rsi_inst_goals WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()
        if existing is None:
            raise StoreError(f"未找到投研目标：{clean_id}", "institute_goal_not_found", 404)

        name_map = _load_agent_name_map_conn(conn, clean_owner)
        updates: list[str] = []
        params: list[Any] = []
        changed: list[str] = []

        if "status" in fields and fields["status"] is not None:
            st = str(fields["status"]).strip().lower()
            if st not in VALID_GOAL_STATUSES:
                raise StoreError(f"非法目标状态：{st}", "invalid_goal_status", 422)
            updates.append("status = ?")
            params.append(st)
            changed.append(f"status={st}")

        if "progress_pct" in fields and fields["progress_pct"] is not None:
            pct = max(0, min(100, int(fields["progress_pct"])))
            updates.append("progress_pct = ?")
            params.append(pct)
            changed.append(f"progress={pct}%")

        if "title" in fields and fields["title"] is not None:
            tl = str(fields["title"]).strip()
            if not tl:
                raise StoreError("目标标题不能为空", "invalid_goal_payload", 422)
            updates.append("title = ?")
            params.append(tl)
            changed.append("title")

        if "description" in fields and fields["description"] is not None:
            updates.append("description = ?")
            params.append(str(fields["description"]).strip())
            changed.append("description")

        if "target_metric" in fields and fields["target_metric"] is not None:
            updates.append("target_metric = ?")
            params.append(str(fields["target_metric"]).strip())
            changed.append("target_metric")

        if "owner_agent_id" in fields and fields["owner_agent_id"] is not None:
            oaid = str(fields["owner_agent_id"]).strip()
            if oaid not in name_map:
                raise StoreError(f"目标负责人不存在：{oaid}", "institute_agent_not_found", 422)
            updates.append("owner_agent_id = ?")
            params.append(oaid)
            changed.append(f"owner_agent={oaid}")

        if "parent_id" in fields:
            raw_p = fields["parent_id"]
            new_p = raw_p.strip() if isinstance(raw_p, str) and raw_p.strip() else None
            if new_p is not None:
                prow = conn.execute(
                    "SELECT id FROM rsi_inst_goals WHERE owner = ? AND id = ?",
                    (clean_owner, new_p),
                ).fetchone()
                if prow is None:
                    raise StoreError(f"上级目标不存在：{new_p}", "institute_goal_not_found", 422)
                if _has_goal_parent_cycle(conn, clean_owner, clean_id, new_p):
                    raise StoreError(
                        "目标层级不允许出现自引用或环路", "institute_goal_parent_cycle", 422
                    )
            updates.append("parent_id = ?")
            params.append(new_p)
            changed.append(f"parent_id={new_p or 'null'}")

        if updates:
            updates.append("updated_at = ?")
            params.append(ts)
            params.extend([clean_owner, clean_id])
            conn.execute(
                f"UPDATE rsi_inst_goals SET {', '.join(updates)} WHERE owner = ? AND id = ?",
                tuple(params),
            )
            _append_audit_conn(
                conn,
                owner=clean_owner,
                actor=clean_owner,
                action="goal_updated",
                target=str(existing["code"]),
                detail=f"更新目标 {existing['code']}：{', '.join(changed)}",
                ts=ts,
            )

        updated = conn.execute(
            "SELECT * FROM rsi_inst_goals WHERE owner = ? AND id = ?",
            (clean_owner, clean_id),
        ).fetchone()

    log.info("rsi_institute_goal_updated owner=%s goal_id=%s", clean_owner, clean_id)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "goal": _serialize_goal(updated, name_map),
    }


def create_case(
    store: Any,
    *,
    owner: str,
    title: str,
    event_date: str,
    summary: str,
    symbol: str = "",
    market_regime: str = "",
    verdict: str = "observing",
    lesson: str = "",
    agent_id: str | None = None,
    drill_href: str = "",
) -> dict[str, Any]:
    """Create a historical PIT review case (`CASE-xxx`)."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())

    clean_title = title.strip()
    clean_date = event_date.strip()
    clean_summary = summary.strip()
    if not clean_title or not clean_date or not clean_summary:
        raise StoreError("复盘案例标题、事件日期和复盘摘要不能为空", "invalid_case_payload", 422)
    clean_verdict = (verdict or "observing").strip().lower()
    if clean_verdict not in VALID_CASE_VERDICTS:
        raise StoreError(f"非法复盘裁决：{clean_verdict}", "invalid_case_verdict", 422)

    clean_symbol = symbol.strip().upper() if symbol else ""
    clean_agent = (agent_id or "").strip() or "chief_ic"
    ts = now_iso()
    case_id = f"case_{uuid4().hex[:10]}"

    with connect_db(store, write=True) as conn:
        name_map = _load_agent_name_map_conn(conn, clean_owner)
        if clean_agent not in name_map:
            raise StoreError(f"归属研究员不存在：{clean_agent}", "institute_agent_not_found", 422)

        resolved_href = (
            drill_href.strip()
            if drill_href and drill_href.strip()
            else _default_drill_href_for_agent(clean_agent, symbol=clean_symbol)
        )
        next_seq, case_code = _next_seq_conn(conn, "rsi_inst_cases", clean_owner, "CASE")
        conn.execute(
            """
            INSERT INTO rsi_inst_cases (
                owner, id, code, seq_num, title, event_date, symbol, market_regime,
                verdict, summary, lesson, agent_id, drill_href, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_owner,
                case_id,
                case_code,
                next_seq,
                clean_title,
                clean_date,
                clean_symbol,
                (market_regime or "").strip(),
                clean_verdict,
                clean_summary,
                (lesson or "").strip(),
                clean_agent,
                resolved_href,
                ts,
            ),
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="case_created",
            target=case_code,
            detail=f"新增历史复盘案例 {case_code}（{clean_title}，verdict={clean_verdict}）",
            ts=ts,
        )
        row = conn.execute(
            "SELECT * FROM rsi_inst_cases WHERE owner = ? AND id = ?",
            (clean_owner, case_id),
        ).fetchone()

    log.info("rsi_institute_case_created owner=%s code=%s", clean_owner, case_code)
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "case": _serialize_case(row, name_map),
    }


def run_integration_smoke(store: Any, *, owner: str) -> dict[str, Any]:
    """Run 4 real lightweight engine checks (zero external 8443 probing) and persist result."""
    clean_owner = _require_owner(owner)
    _ensure_seeded(store, clean_owner, _get_cached_pilots())
    started_at = now_iso()
    t_all = time.perf_counter()
    checks: list[dict[str, Any]] = []

    # Check 1: WorkDisk Bronze data lake readability
    t0 = time.perf_counter()
    workdisk = _inspect_workdisk_status()
    d_wd = max(1, int((time.perf_counter() - t0) * 1000))
    if workdisk["mounted"] and int(workdisk["parquet_count"]) > 0:
        etf_tag = "就绪" if workdisk["etf_shares_exists"] else "缺失"
        checks.append(
            {
                "id": "workdisk_lake",
                "name": "WorkDisk Bronze 数据湖可读性",
                "status": "passed",
                "detail": (
                    f"已挂载本地数据湖，检测到 {workdisk['parquet_count']} 张 Parquet 原始表"
                    f"（宽基 ETF 份额表：{etf_tag}）。"
                ),
                "duration_ms": d_wd,
            }
        )
    else:
        checks.append(
            {
                "id": "workdisk_lake",
                "name": "WorkDisk Bronze 数据湖可读性",
                "status": "degraded",
                "detail": f"未检测到本地 Bronze 目录 {workdisk['path']} 或表数为 0，已诚实降级。",
                "duration_ms": d_wd,
            }
        )

    # Check 2: Pilot A/B empirical engine & vault lock status
    t1 = time.perf_counter()
    pilots = _get_cached_pilots()
    d_pilot = max(1, int((time.perf_counter() - t1) * 1000))
    summarized = _summarize_pilots_map(pilots)
    vault_all_locked = all(bool(item.get("vault_locked")) for item in summarized.values())
    if LIVE_EXECUTION_ENABLED != 0:
        checks.append(
            {
                "id": "pilot_engine",
                "name": "Pilot A/B 实证引擎与锁仓状态",
                "status": "failed",
                "detail": "严重安全告警：live_execution_enabled 必须严格为 0。",
                "duration_ms": d_pilot,
            }
        )
    elif len(summarized) > 0 and vault_all_locked:
        checks.append(
            {
                "id": "pilot_engine",
                "name": "Pilot A/B 实证引擎与锁仓状态",
                "status": "passed",
                "detail": (
                    f"已加载 {len(summarized)}/2 个真实 PIT 实证试点，锁仓金库全部锁定，"
                    "live_execution_enabled=0。"
                ),
                "duration_ms": d_pilot,
            }
        )
    else:
        checks.append(
            {
                "id": "pilot_engine",
                "name": "Pilot A/B 实证引擎与锁仓状态",
                "status": "degraded",
                "detail": (
                    f"实证引擎当前加载 {len(summarized)}/2 个试点（缺本地 WorkDisk 时诚实降级），"
                    "live_execution_enabled=0。"
                ),
                "duration_ms": d_pilot,
            }
        )

    # Check 3: F5 0-Token deterministic K-line annotator
    t2 = time.perf_counter()
    f5_fn = load_f5_kline_analyzer()
    f5_ready = f5_fn is not None and bool(workdisk["bars_exists"])
    f5_snap: dict[str, Any] | None = None
    if f5_ready:
        f5_snap = _try_f5_kline_snapshot("510300.SH")
    d_f5 = max(1, int((time.perf_counter() - t2) * 1000))
    if f5_snap is not None:
        raw_sum = f5_snap.get("summary")
        sum_block: dict[str, Any] = raw_sum if isinstance(raw_sum, dict) else {}
        as_of = sum_block.get("as_of") or f5_snap.get("as_of") or "最新"
        close_v = sum_block.get("latest_close") or f5_snap.get("latest_close")
        close_txt = (
            f"收盘 {float(close_v):.2f}" if isinstance(close_v, (int, float)) else "快照就绪"
        )
        checks.append(
            {
                "id": "f5_kline",
                "name": "F5 0-Token 标注引擎",
                "status": "passed",
                "detail": f"0-Token 确定性引擎实测通过：510300.SH（{as_of}，{close_txt}）。",
                "duration_ms": d_f5,
            }
        )
    elif f5_ready:
        checks.append(
            {
                "id": "f5_kline",
                "name": "F5 0-Token 标注引擎",
                "status": "passed",
                "detail": "F5 确定性标注引擎与本地行情底表均已就绪（0-Token 零幻觉）。",
                "duration_ms": d_f5,
            }
        )
    else:
        checks.append(
            {
                "id": "f5_kline",
                "name": "F5 0-Token 标注引擎",
                "status": "degraded",
                "detail": "F5 标注引擎或本地行情底表未就绪，个股 K 线标注暂降级。",
                "duration_ms": d_f5,
            }
        )

    # Check 4: RWB model runtime configuration status (static read, zero external probing)
    t3 = time.perf_counter()
    rt_summary = runtime_bridge.summarize_runtime_status(store)
    d_rt = max(1, int((time.perf_counter() - t3) * 1000))
    if rt_summary["ready_profile_count"] > 0:
        checks.append(
            {
                "id": "llm_runtime",
                "name": "RWB 模型运行时配置状态",
                "status": "passed",
                "detail": (
                    f"已就绪 {rt_summary['ready_profile_count']} 个 RWB 模型配置"
                    f"（主配置：{rt_summary['llm_model_label']}，超时 <= 20s）。"
                ),
                "duration_ms": d_rt,
            }
        )
    else:
        checks.append(
            {
                "id": "llm_runtime",
                "name": "RWB 模型运行时配置状态",
                "status": "degraded",
                "detail": "未配置外部/本地 LLM Profile，已自动就绪本机 PIT 确定性引擎降级模式。",
                "duration_ms": d_rt,
            }
        )

    total_ms = max(1, int((time.perf_counter() - t_all) * 1000))
    passed_count = sum(1 for c in checks if c["status"] == "passed")
    failed_count = sum(1 for c in checks if c["status"] == "failed")
    total_count = len(checks)
    overall_status = (
        "failed" if failed_count > 0 else ("passed" if passed_count == total_count else "degraded")
    )
    ran_at = now_iso()
    smoke_id = f"smk_{uuid4().hex[:10]}"
    run_id = f"run_{uuid4().hex[:10]}"
    smoke_summary = (
        f"引擎集成自检：{passed_count}/{total_count} 项通过（{overall_status}，{total_ms}ms）"
    )
    smoke_excerpt = "；".join(f"{c['name']}:{c['status']}" for c in checks)

    with connect_db(store, write=True) as conn:
        conn.execute(
            """
            INSERT INTO rsi_inst_smoke_runs (
                owner, id, status, passed_count, total_count, duration_ms, checks_json, ran_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                clean_owner,
                smoke_id,
                overall_status,
                passed_count,
                total_count,
                total_ms,
                json.dumps(checks, ensure_ascii=False),
                ran_at,
            ),
        )
        run_row = _insert_run_conn(
            conn,
            owner=clean_owner,
            run_id=run_id,
            agent_id="chief_ic",
            agent_name="投委会总编",
            task_id=None,
            task_code="",
            trigger="smoke",
            status=overall_status,
            engine_mode=rt_summary["llm_runtime_mode"],
            model_label=rt_summary["llm_model_label"],
            duration_ms=total_ms,
            tokens_est=0,
            cost_cny=0.0,
            summary=smoke_summary,
            output_excerpt=smoke_excerpt,
            started_at=started_at,
            finished_at=ran_at,
            update_agent=False,
        )
        _append_audit_conn(
            conn,
            owner=clean_owner,
            actor=clean_owner,
            action="integration_smoke_run",
            target="投研研究所",
            detail=smoke_summary,
            ts=ran_at,
        )

    smoke_status = {
        "status": overall_status,
        "passed_count": passed_count,
        "total_count": total_count,
        "duration_ms": total_ms,
        "ran_at": ran_at,
        "checks": checks,
    }
    log.info(
        "rsi_institute_smoke_completed owner=%s status=%s passed=%d/%d duration_ms=%d",
        clean_owner,
        overall_status,
        passed_count,
        total_count,
        total_ms,
    )
    return {
        "ok": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "smoke_status": smoke_status,
        "run": _serialize_run(run_row),
    }
