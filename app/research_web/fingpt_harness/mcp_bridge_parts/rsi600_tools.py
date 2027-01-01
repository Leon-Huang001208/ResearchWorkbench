"""Permission-checked, tenant-isolated MCP tool registry & dispatcher for all 8 RSI-600 pillars.

Connects FinGPT's local MCP bridge (`app/research_web/fingpt_harness/mcp_bridge_parts/`)
to all 8 RSI-600 pillars:
- Pillar 1 (`pillar_1_m1_m7_core`): Forecast Ledger (list / create / settle)
- Pillar 3 (`pillar_3_today_command`): Today Command Deck decision queue
- Pillar 4 (`pillar_4_strategy_studio`): Canonical Strategy IR 5-view inspector & Sector Rotation
- Pillar 5 (`pillar_5_knowledge_graph`): Tiered report intake & multi-hop shock propagation
- Pillar 6 (`pillar_6_deep_research`): Macro 4-cycle clock, 3-statement company valuation & order dedup
- Pillar 7 (`pillar_7_portfolio_decision`): Read-only portfolio snapshot & immutable decision memo
- Pillar 8 (`pillar_8_personal_exam`): Personal Investment Handbook red lines & active memory vault
- Matrix (`rsi_matrix`): Read-only 600-question runtime self-audit covering all 8 pillars (incl. Pillar 2)

Strict invariants:
- Fail-closed tenant isolation: missing/empty/unidentified `owner` raises `PermissionError("owner_required")`.
- Unknown tool raises `KeyError`.
- Invalid arguments or domain validation failures raise `ValueError`.
- ZERO live broker execution (`live_execution_enabled: False` invariant enforced globally).
"""

from __future__ import annotations

import copy
import logging
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ...research_rsi import forecast_ledger
from ...rsi_deep_research.company_valuation import (
    CompanyValuationStore,
    evaluate_company_valuation,
    reconcile_orders,
)
from ...rsi_deep_research.macro_clock import MacroClockStore, identify_four_cycles
from ...rsi_knowledge import graph_engine, intake_pipeline
from ...rsi_matrix import audit_runner
from ...rsi_personal_exam import handbook, memory_vault
from ...rsi_portfolio.decision_center import (
    ALLOWED_VERDICTS,
    DecisionCenterError,
    DecisionCenterStore,
)
from ...rsi_portfolio.ledger import PortfolioLedgerError, PortfolioLedgerStore
from ...rsi_portfolio.lookthrough_risk import LookthroughRiskError, compute_lookthrough_risk
from ...rsi_strategy_studio.schema import StrategyStudioStore
from ...rsi_strategy_studio.sector_rotation import (
    build_reference_sector_panels,
    run_sector_rotation_backtest,
)
from ...rsi_today import decision_queue

log = logging.getLogger(__name__)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")
_UNIDENTIFIED_TENANT = "__unidentified_tenant__"

RSI600_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "rwb_rsi_handbook_check",
        "description": (
            "按个人投资手册分层规则校验研究/决策上下文；硬红线（hard_red_line）命中立即阻断且永不自动放松。"
        ),
        "pillar": "pillar_8_personal_exam",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["context"],
            "properties": {
                "stage": {
                    "type": "string",
                    "enum": list(handbook.APPLICABILITY_STAGES),
                    "default": "pre_decision",
                    "description": "适用阶段：screening/research/valuation/pre_decision/review。",
                },
                "context": {
                    "type": "object",
                    "description": "待校验的决策上下文指标字典（如 position_weight、pe_ratio、symbol 等）。",
                },
                "target_scope": {
                    "type": "string",
                    "description": "可选目标范围（标的代码或项目 ID），用于匹配非硬规则的限时例外。",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_memory_list_active",
        "description": (
            "仅读取用户已确认且未撤销的个人长期记忆（严格遵守 Q45/Q589，永不返回未确认 AI 推断或已撤销记忆）。"
        ),
        "pillar": "pillar_8_personal_exam",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "origin_type": {
                    "type": "string",
                    "enum": list(memory_vault.ORIGIN_TYPES),
                    "description": "可选来源类型过滤。",
                },
                "tag": {
                    "type": "string",
                    "description": "可选标签精确过滤。",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_forecast_list",
        "description": "列出当前租户的未结/已结基本面与定性预测记录，并附诚实准确率与归因汇总。",
        "pillar": "pillar_1_m1_m7_core",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "draft_id": {"type": "string", "description": "可选关联研究草稿 ID。"},
                "symbol": {"type": "string", "description": "可选标的代码过滤。"},
                "status": {
                    "type": "string",
                    "enum": ["open", "settled", "all"],
                    "description": "可选状态过滤。",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 500,
                    "default": 100,
                },
                "as_of": {
                    "type": "string",
                    "description": "可选评估日期 YYYY-MM-DD（用于判断是否逾期）。",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_forecast_create",
        "description": "记录不可变多情景（Bull/Base/Bear）基本面或定性预测条目到 append-only 台账。",
        "pillar": "pillar_1_m1_m7_core",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["symbol", "metric", "horizon_date", "base_value"],
            "properties": {
                "symbol": {"type": "string", "description": "标的代码（如 600519.SH）。"},
                "entity_name": {"type": "string", "default": "", "description": "实体/公司名称。"},
                "metric": {
                    "type": "string",
                    "enum": list(forecast_ledger.SUPPORTED_METRICS),
                    "description": "预测指标类型。",
                },
                "unit": {
                    "type": "string",
                    "default": "",
                    "description": "指标单位（如 亿元/%/元）。",
                },
                "horizon_date": {"type": "string", "description": "预测到期日 YYYY-MM-DD。"},
                "base_value": {"type": "number", "description": "基准情景预测值。"},
                "bull_value": {"type": "number", "description": "乐观情景预测值。"},
                "bear_value": {"type": "number", "description": "悲观情景预测值。"},
                "baseline_value": {
                    "type": "number",
                    "description": "预测起点基线值（用于方向命中判断）。",
                },
                "thesis": {"type": "string", "default": "", "description": "核心投资逻辑。"},
                "assumptions": {"type": "object", "description": "结构化关键假设字典。"},
                "evidence_refs": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "证据引用 ID 列表。",
                },
                "confidence": {
                    "type": "string",
                    "enum": list(forecast_ledger.SUPPORTED_CONFIDENCES),
                    "default": "medium",
                },
                "draft_id": {"type": "string", "description": "可选关联研究草稿 ID。"},
            },
        },
    },
    {
        "name": "rwb_rsi_forecast_settle",
        "description": "对未结预测追加不可变真实结算与误差归因记录（绝不覆盖原始预测）。",
        "pillar": "pillar_1_m1_m7_core",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["forecast_id", "actual_value", "observed_at", "attribution"],
            "properties": {
                "forecast_id": {"type": "string", "description": "待结算预测 ID。"},
                "actual_value": {"type": "number", "description": "观测到的实际结果值。"},
                "observed_at": {
                    "type": "string",
                    "description": "观测日期 YYYY-MM-DD 或 ISO-8601。",
                },
                "attribution": {
                    "type": "string",
                    "enum": list(forecast_ledger.SUPPORTED_ATTRIBUTIONS),
                    "description": "结算归因标签。",
                },
                "settlement_note": {
                    "type": "string",
                    "default": "",
                    "description": "复盘结算备注。",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_deep_macro_analyze",
        "description": "执行宏观四周期（增长/库存/信用/流动性）与本土化投资时钟及政策四阶段传导分析。",
        "pillar": "pillar_6_deep_research",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["indicators"],
            "properties": {
                "indicators": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "object"},
                    "description": "PIT 宏观指标观测列表（含 indicator_code、value/prior_value/yoy_delta/momentum 等）。",
                },
                "region": {
                    "type": "string",
                    "default": "CN",
                    "description": "区域标识（如 CN / US）。",
                },
                "as_of": {"type": "string", "description": "分析截止日期 YYYY-MM-DD。"},
                "policy_events": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "政策传导四阶段事件列表（expectation/text/funding/real_effect）。",
                },
                "inflation_signal": {
                    "type": "number",
                    "description": "可选显式通胀轴信号（-1 到 +1）。",
                },
                "persist": {
                    "type": "boolean",
                    "default": True,
                    "description": "是否将分析快照落库至租户隔离 SQLite。",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_deep_company_model",
        "description": "运行个股三表联动预测（严格资产负债表配平）、DCF+相对估值交叉检验、隐含预期反推及双买价上限。",
        "pillar": "pillar_6_deep_research",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "required": ["symbol"],
            "properties": {
                "symbol": {"type": "string", "description": "标的代码（如 600519.SH）。"},
                "company_name": {"type": "string", "description": "公司名称。"},
                "as_of": {"type": "string", "description": "估值基准日 YYYY-MM-DD。"},
                "current_price": {"type": "number", "description": "当前股价。"},
                "diluted_shares": {"type": "number", "description": "稀释总股本。"},
                "horizon_years": {"type": "integer", "minimum": 1, "maximum": 15, "default": 5},
                "order_backlog": {"type": "number"},
                "order_growth_rate": {"type": "number"},
                "acceptance_rate": {"type": "number"},
                "asp": {"type": "number"},
                "gross_margin": {"type": "number"},
                "opex_ratio": {"type": "number"},
                "wacc": {"type": "number"},
                "terminal_growth": {"type": "number"},
                "exit_fcf_multiple": {"type": "number"},
                "required_mos": {"type": "number"},
                "required_irr": {"type": "number"},
                "holding_years": {"type": "integer", "minimum": 1, "maximum": 15},
                "evidence_complete": {"type": "boolean", "default": True},
                "persist": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "rwb_rsi_deep_orders_reconcile",
        "description": "对在手订单与补充协议执行重复剔除、净增量核查与缺失证据待核证区间审计（绝不将缺失值静默记为 0）。",
        "pillar": "pillar_6_deep_research",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["orders"],
            "properties": {
                "orders": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "object"},
                    "description": "订单及补充协议记录列表。",
                },
                "symbol": {"type": "string", "default": ""},
                "company_name": {"type": "string", "default": ""},
                "as_of": {"type": "string"},
                "persist": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "rwb_rsi_knowledge_ingest",
        "description": "按 L0–L3 分层与内容/规范化文本/元数据去重规则入库研报，严格执行全文可用性诚实门禁。",
        "pillar": "pillar_5_knowledge_graph",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["title", "category"],
            "properties": {
                "title": {"type": "string", "description": "研报标题。"},
                "category": {
                    "type": "string",
                    "enum": list(intake_pipeline.REPORT_CATEGORIES),
                    "description": "9 类研报分类之一。",
                },
                "author": {"type": "string", "default": ""},
                "institution": {"type": "string", "default": ""},
                "published_date": {"type": "string", "default": ""},
                "abstract": {"type": "string", "default": ""},
                "full_text": {"type": "string", "default": ""},
                "full_text_available": {"type": "boolean"},
                "tier": {
                    "type": "string",
                    "enum": list(intake_pipeline.REPORT_TIERS),
                    "default": "L0_indexed",
                },
                "exploration_budget": {
                    "type": "string",
                    "enum": list(intake_pipeline.EXPLORATION_BUDGETS),
                },
                "source_ref": {"type": "string", "default": ""},
                "cited_origin_ref": {"type": "string", "default": ""},
                "cited_origin_report_id": {"type": "string"},
                "supersedes_report_id": {"type": "string"},
            },
        },
    },
    {
        "name": "rwb_rsi_knowledge_propagate",
        "description": "执行产业链多层冲击传导推演，自动检出环路与重复计数，并在未知敞口或机制假设边自动中止数值外推。",
        "pillar": "pillar_5_knowledge_graph",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["start_entity_id"],
            "properties": {
                "start_entity_id": {"type": "string", "description": "冲击起始实体 ID。"},
                "shock_direction": {
                    "type": "string",
                    "enum": ["+1", "-1"],
                    "default": "+1",
                },
                "shock_magnitude": {"type": "number", "default": 1.0},
                "max_hops": {"type": "integer", "minimum": 1, "maximum": 6, "default": 3},
                "as_of": {"type": "string", "description": "可选有效日期过滤 YYYY-MM-DD。"},
            },
        },
    },
    {
        "name": "rwb_rsi_studio_strategy_view",
        "description": "查看规范策略 IR 及五视图投影（自然语言/画布/表单/代码/结果）；省略 strategy_id 时列出当前租户全部策略与预设。",
        "pillar": "pillar_4_strategy_studio",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "strategy_id": {
                    "type": "string",
                    "description": "策略 ID（如 dividend_five_dim_v1 或 sector_rotation_four_dim_v1）。",
                },
                "version": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "可选指定历史版本号。",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_studio_sector_rotation",
        "description": "运行严格 T-1 零前视四维行业轮动回测（景气/盈利上修/估值分位/动量），扣减真实换手费用并对比等权基准。",
        "pillar": "pillar_4_strategy_studio",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "sector_panels": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "行业面板数据；若省略且 use_reference_demo=true，则使用内置参考演示面板。",
                },
                "use_reference_demo": {
                    "type": "boolean",
                    "default": True,
                    "description": "未传 sector_panels 时是否运行显式标注 reference_demo 的基准面板。",
                },
                "top_k": {"type": "integer", "minimum": 1, "maximum": 15, "default": 3},
                "weights": {"type": "object", "description": "四维权重覆盖字典。"},
                "fee_bps": {"type": "number", "minimum": 0, "maximum": 500, "default": 15.0},
                "rebalance_freq": {
                    "type": "string",
                    "enum": ["monthly", "quarterly", "weekly"],
                    "default": "monthly",
                },
                "weighting_mode": {
                    "type": "string",
                    "enum": ["equal", "score_weighted"],
                    "default": "equal",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_portfolio_snapshot",
        "description": (
            "严格只读查看模拟账户或个人只读账本的现金分桶、持仓与 NAV（永不具备实盘下单权，live_execution_enabled 恒为 False）。"
        ),
        "pillar": "pillar_7_portfolio_decision",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "指定账户 ID；省略则返回该租户汇总账户视图。",
                },
                "as_of": {"type": "string", "description": "可选时间点快照过滤。"},
                "market_prices": {
                    "type": "object",
                    "description": "可选证券最新价覆盖映射 {security_id: price}。",
                },
                "include_lookthrough": {
                    "type": "boolean",
                    "default": False,
                    "description": "是否同时计算多层持仓穿透风险暴露。",
                },
                "lookthrough_map": {"type": "object"},
                "entity_metadata": {"type": "object"},
                "limits": {"type": "object"},
                "drawdown_pct": {"type": "number", "default": 0.0},
            },
        },
    },
    {
        "name": "rwb_rsi_portfolio_decision_memo",
        "description": (
            "起草不可变版本化决策书：强制要求填写最强反证 strongest_counter_evidence（Q198），并自动附带个人投资手册硬红线检查结果。"
        ),
        "pillar": "pillar_7_portfolio_decision",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["security_id", "verdict", "strongest_counter_evidence"],
            "properties": {
                "security_id": {"type": "string", "description": "标的代码。"},
                "verdict": {
                    "type": "string",
                    "enum": sorted(ALLOWED_VERDICTS),
                    "description": "决策结论。",
                },
                "strongest_counter_evidence": {
                    "type": "string",
                    "minLength": 1,
                    "description": "最强反证（强制必填，禁止留空）。",
                },
                "as_of": {"type": "string", "description": "冻结时间点（默认当日 UTC 日期）。"},
                "evidence_refs": {"type": "array", "default": []},
                "ai_recommendation": {"description": "AI 建议对象或摘要文本。"},
                "human_judgment": {"description": "人类判断对象或摘要文本。"},
                "tranches": {
                    "type": "array",
                    "items": {"type": "object"},
                    "description": "分批执行计划（buy_staged 必填，每批绑定价格/证据/撤单条件）。",
                },
                "exit_plan": {"description": "退出计划（buy_staged/hold 必填）。"},
                "restart_condition": {"type": "string", "default": ""},
                "account_id": {"type": "string", "default": ""},
                "memo_group_id": {"type": "string"},
                "parent_memo_id": {"type": "string"},
                "handbook_context": {
                    "type": "object",
                    "description": "自动手册红线校验附加指标上下文（如 position_weight、leverage 等）。",
                },
                "handbook_stage": {
                    "type": "string",
                    "enum": list(handbook.APPLICABILITY_STAGES),
                    "default": "pre_decision",
                },
            },
        },
    },
    {
        "name": "rwb_rsi_today_enqueue_decision",
        "description": "向今日页「等我决定」队列推送结构化三层阅读（1m/5m/deep）独立人类决策项。",
        "pillar": "pillar_3_today_command",
        "mutating": True,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["category", "title", "summary_1m"],
            "properties": {
                "category": {
                    "type": "string",
                    "enum": list(decision_queue.DECISION_CATEGORIES),
                    "description": "决策分类。",
                },
                "title": {"type": "string", "description": "决策标题。"},
                "summary_1m": {"type": "string", "description": "1 分钟核心摘要。"},
                "brief_5m": {"type": "string", "default": "", "description": "5 分钟详细简报。"},
                "deep_evidence": {"description": "深查层结构化证据对象。"},
                "as_of": {"type": "string"},
                "hard_risk_level": {"type": "integer", "minimum": 0, "maximum": 3},
                "impact_score": {"type": "integer", "minimum": 1, "maximum": 5, "default": 3},
                "evidence_reliability": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 1.0,
                    "default": 0.7,
                },
                "actionability_score": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "default": 3,
                },
                "estimated_minutes": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 240,
                    "default": 5,
                },
                "deadline_at": {"type": "string"},
                "default_consequence": {"type": "string", "default": ""},
                "restart_condition": {"type": "string", "default": ""},
                "impacted_links": {"type": "array", "items": {"type": "object"}},
                "source_event_key": {"type": "string"},
            },
        },
    },
    {
        "name": "rwb_rsi_matrix_audit",
        "description": "运行 100% 只读的 RSI-600 八大支柱与 600 项决策实时运行时自检，并支持可选问题分页检索。",
        "pillar": "rsi_matrix",
        "mutating": False,
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "pillar": {"type": "string", "description": "可选按支柱 ID 过滤 600 题清单。"},
                "status": {
                    "type": "string",
                    "enum": sorted(audit_runner.VALID_QUESTION_STATUSES),
                    "description": "可选按实时状态过滤。",
                },
                "q": {"type": "string", "description": "可选关键词检索。"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 600, "default": 50},
                "offset": {"type": "integer", "minimum": 0, "default": 0},
                "include_questions": {
                    "type": "boolean",
                    "default": False,
                    "description": "是否附带分页问题列表。",
                },
            },
        },
    },
]

_TOOL_SPEC_BY_NAME: dict[str, dict[str, Any]] = {spec["name"]: spec for spec in RSI600_TOOL_SPECS}
RSI600_TOOL_NAMES: frozenset[str] = frozenset(_TOOL_SPEC_BY_NAME.keys())


def list_rsi600_mcp_tools() -> list[dict[str, Any]]:
    """Return a defensive copy of all 16 RSI-600 MCP tool definitions."""
    return copy.deepcopy(RSI600_TOOL_SPECS)


def is_rsi600_mcp_tool(tool_name: str) -> bool:
    """Return True if `tool_name` is a registered RSI-600 MCP tool."""
    return isinstance(tool_name, str) and tool_name in _TOOL_SPEC_BY_NAME


def _validate_owner(owner: Any) -> str:
    if not isinstance(owner, str):
        raise PermissionError("owner_required")
    cleaned = owner.strip()
    if not cleaned or cleaned == _UNIDENTIFIED_TENANT or _CONTROL_CHAR_RE.search(cleaned):
        raise PermissionError("owner_required")
    return cleaned


def _resolve_store_root(store: Any) -> Path:
    if store is None:
        raise ValueError("store_required: store is required")
    root = getattr(store, "root", None)
    if root is None:
        raise ValueError("store_required: store.root is required")
    return Path(root)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _require_non_empty_str(args: dict[str, Any], key: str) -> str:
    raw = args.get(key)
    _require(
        isinstance(raw, str) and bool(raw.strip()),
        f"invalid_argument: {key} must be a non-empty string",
    )
    assert isinstance(raw, str)
    return raw.strip()


def _optional_str(args: dict[str, Any], key: str, default: str | None = None) -> str | None:
    if key not in args or args[key] is None:
        return default
    raw = args[key]
    _require(isinstance(raw, str), f"invalid_argument: {key} must be a string")
    assert isinstance(raw, str)
    return raw


def _optional_bool(args: dict[str, Any], key: str, default: bool = False) -> bool:
    if key not in args or args[key] is None:
        return default
    raw = args[key]
    _require(isinstance(raw, bool), f"invalid_argument: {key} must be a boolean")
    assert isinstance(raw, bool)
    return raw


def _optional_int(
    args: dict[str, Any],
    key: str,
    default: int | None = None,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int | None:
    if key not in args or args[key] is None:
        return default
    raw = args[key]
    _require(
        not isinstance(raw, bool) and isinstance(raw, int),
        f"invalid_argument: {key} must be an integer",
    )
    assert isinstance(raw, int)
    if min_value is not None and raw < min_value:
        raise ValueError(f"invalid_argument: {key} must be >= {min_value}")
    if max_value is not None and raw > max_value:
        raise ValueError(f"invalid_argument: {key} must be <= {max_value}")
    return raw


def _optional_float(args: dict[str, Any], key: str, default: float | None = None) -> float | None:
    if key not in args or args[key] is None:
        return default
    raw = args[key]
    _require(
        not isinstance(raw, bool) and isinstance(raw, (int, float)),
        f"invalid_argument: {key} must be a finite number",
    )
    val = float(raw)
    if not math.isfinite(val):
        raise ValueError(f"invalid_argument: {key} must be a finite number")
    return val


def _require_float(args: dict[str, Any], key: str) -> float:
    val = _optional_float(args, key, default=None)
    if val is None:
        raise ValueError(f"invalid_argument: {key} is required and must be a finite number")
    return val


def _optional_dict(
    args: dict[str, Any], key: str, default: dict[str, Any] | None = None
) -> dict[str, Any] | None:
    if key not in args or args[key] is None:
        return default
    raw = args[key]
    _require(isinstance(raw, dict), f"invalid_argument: {key} must be a JSON object")
    assert isinstance(raw, dict)
    return dict(raw)


def _require_list_of_dicts(
    args: dict[str, Any], key: str, *, non_empty: bool = True
) -> list[dict[str, Any]]:
    raw = args.get(key)
    _require(isinstance(raw, list), f"invalid_argument: {key} must be a list of objects")
    assert isinstance(raw, list)
    if non_empty and not raw:
        raise ValueError(f"invalid_argument: {key} must not be empty")
    if not all(isinstance(item, dict) for item in raw):
        raise ValueError(f"invalid_argument: every element in {key} must be a JSON object")
    return list(raw)


def _optional_list_of_dicts(args: dict[str, Any], key: str) -> list[dict[str, Any]] | None:
    if key not in args or args[key] is None:
        return None
    return _require_list_of_dicts(args, key, non_empty=False)


def _handle_handbook_check(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    context = args.get("context")
    _require(isinstance(context, dict), "invalid_argument: context must be a JSON object")
    assert isinstance(context, dict)
    stage = _optional_str(args, "stage", default="pre_decision") or "pre_decision"
    target_scope = _optional_str(args, "target_scope", default="") or ""
    try:
        return handbook.evaluate_against_handbook(
            store,
            owner=owner,
            stage=stage,
            context=context,
            target_scope=target_scope,
        )
    except handbook.HandbookError as exc:
        raise ValueError(f"{exc.code}: {exc}") from exc


def _handle_memory_list_active(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    origin_type = _optional_str(args, "origin_type", default=None)
    tag = _optional_str(args, "tag", default=None)
    try:
        items = memory_vault.active_memories(
            store,
            owner=owner,
            origin_type=origin_type,
            tag=tag,
        )
    except memory_vault.MemoryVaultError as exc:
        raise ValueError(f"{exc.code}: {exc}") from exc
    return {
        "items": items,
        "count": len(items),
        "active_only": True,
        "unconfirmed_excluded": True,
        "revoked_excluded": True,
    }


def _handle_forecast_list(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    draft_id = _optional_str(args, "draft_id", default=None)
    symbol = _optional_str(args, "symbol", default=None)
    status = _optional_str(args, "status", default=None)
    limit = _optional_int(args, "limit", default=100, min_value=1, max_value=500)
    as_of = _optional_str(args, "as_of", default=None)
    assert limit is not None
    return forecast_ledger.list_forecasts(
        store,
        owner=owner,
        draft_id=draft_id,
        symbol=symbol,
        status=status,
        limit=limit,
        as_of=as_of,
    )


def _handle_forecast_create(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    symbol = _require_non_empty_str(args, "symbol")
    metric = _require_non_empty_str(args, "metric")
    horizon_date = _require_non_empty_str(args, "horizon_date")
    base_value = _require_float(args, "base_value")
    entity_name = _optional_str(args, "entity_name", default="") or ""
    unit = _optional_str(args, "unit", default="") or ""
    draft_id = _optional_str(args, "draft_id", default=None)
    bull_value = _optional_float(args, "bull_value", default=None)
    bear_value = _optional_float(args, "bear_value", default=None)
    baseline_value = _optional_float(args, "baseline_value", default=None)
    thesis = _optional_str(args, "thesis", default="") or ""
    assumptions = _optional_dict(args, "assumptions", default=None)
    confidence = _optional_str(args, "confidence", default="medium") or "medium"
    evidence_refs = args.get("evidence_refs")
    if evidence_refs is not None and not isinstance(evidence_refs, list):
        raise ValueError("invalid_argument: evidence_refs must be a list of strings")

    return forecast_ledger.create_forecast(
        store,
        owner=owner,
        draft_id=draft_id,
        symbol=symbol,
        entity_name=entity_name,
        metric=metric,
        unit=unit,
        horizon_date=horizon_date,
        base_value=base_value,
        bull_value=bull_value,
        bear_value=bear_value,
        baseline_value=baseline_value,
        thesis=thesis,
        assumptions=assumptions,
        evidence_refs=evidence_refs,
        confidence=confidence,
    )


def _handle_forecast_settle(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    forecast_id = _require_non_empty_str(args, "forecast_id")
    actual_value = _require_float(args, "actual_value")
    observed_at = _require_non_empty_str(args, "observed_at")
    attribution = _require_non_empty_str(args, "attribution")
    settlement_note = _optional_str(args, "settlement_note", default="") or ""
    try:
        return forecast_ledger.settle_forecast(
            store,
            owner=owner,
            forecast_id=forecast_id,
            actual_value=actual_value,
            observed_at=observed_at,
            attribution=attribution,
            settlement_note=settlement_note,
        )
    except KeyError as exc:
        raise ValueError(f"forecast_not_found: {forecast_id}") from exc


def _handle_deep_macro_analyze(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    indicators = _require_list_of_dicts(args, "indicators", non_empty=True)
    region = _optional_str(args, "region", default="CN") or "CN"
    as_of = _optional_str(args, "as_of", default=None)
    policy_events = _optional_list_of_dicts(args, "policy_events")
    inflation_signal = _optional_float(args, "inflation_signal", default=None)
    persist = _optional_bool(args, "persist", default=True)

    if persist:
        store_root = _resolve_store_root(store)
        return MacroClockStore(store_root).analyze_and_persist(
            owner,
            region=region,
            as_of=as_of,
            indicators=indicators,
            policy_events=policy_events,
            inflation_signal=inflation_signal,
        )
    return identify_four_cycles(
        indicators,
        policy_events=policy_events,
        inflation_signal=inflation_signal,
        region=region,
        as_of=as_of,
    )


def _handle_deep_company_model(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _require_non_empty_str(args, "symbol")
    persist = _optional_bool(args, "persist", default=True)
    params = {k: v for k, v in args.items() if k != "persist"}
    try:
        if persist:
            store_root = _resolve_store_root(store)
            return CompanyValuationStore(store_root).run_and_persist_model(owner, params)
        return evaluate_company_valuation(params)
    except TypeError as exc:
        raise ValueError(f"invalid_company_model_arguments: {exc}") from exc


def _handle_deep_orders_reconcile(
    args: dict[str, Any], *, store: Any, owner: str
) -> dict[str, Any]:
    orders = _require_list_of_dicts(args, "orders", non_empty=True)
    symbol = _optional_str(args, "symbol", default="") or ""
    company_name = _optional_str(args, "company_name", default="") or ""
    as_of = _optional_str(args, "as_of", default=None)
    persist = _optional_bool(args, "persist", default=True)

    if persist:
        store_root = _resolve_store_root(store)
        return CompanyValuationStore(store_root).reconcile_and_persist_orders(
            owner,
            symbol=symbol,
            company_name=company_name,
            orders=orders,
            as_of=as_of,
        )
    return reconcile_orders(
        orders,
        symbol=symbol,
        company_name=company_name,
        as_of=as_of,
    )


def _handle_knowledge_ingest(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    title = _require_non_empty_str(args, "title")
    category = _require_non_empty_str(args, "category")
    full_text_available = args.get("full_text_available")
    if full_text_available is not None and not isinstance(full_text_available, bool):
        raise ValueError("invalid_argument: full_text_available must be a boolean")

    try:
        return intake_pipeline.ingest_report(
            store,
            owner=owner,
            title=title,
            category=category,
            author=_optional_str(args, "author", default="") or "",
            institution=_optional_str(args, "institution", default="") or "",
            published_date=_optional_str(args, "published_date", default="") or "",
            abstract=_optional_str(args, "abstract", default="") or "",
            full_text=_optional_str(args, "full_text", default="") or "",
            full_text_available=full_text_available,
            tier=_optional_str(args, "tier", default="L0_indexed") or "L0_indexed",
            exploration_budget=_optional_str(args, "exploration_budget", default=None),
            source_ref=_optional_str(args, "source_ref", default="") or "",
            cited_origin_ref=_optional_str(args, "cited_origin_ref", default="") or "",
            cited_origin_report_id=_optional_str(args, "cited_origin_report_id", default=None),
            supersedes_report_id=_optional_str(args, "supersedes_report_id", default=None),
        )
    except (KeyError, TypeError) as exc:
        raise ValueError(f"knowledge_ingest_error: {exc}") from exc


def _handle_knowledge_propagate(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    start_entity_id = _require_non_empty_str(args, "start_entity_id")
    shock_direction = _optional_str(args, "shock_direction", default="+1") or "+1"
    shock_magnitude = _optional_float(args, "shock_magnitude", default=1.0)
    max_hops = _optional_int(args, "max_hops", default=3, min_value=1, max_value=6)
    as_of = _optional_str(args, "as_of", default=None)
    assert shock_magnitude is not None and max_hops is not None
    try:
        return graph_engine.simulate_propagation(
            store,
            owner=owner,
            start_entity_id=start_entity_id,
            shock_direction=shock_direction,
            shock_magnitude=shock_magnitude,
            max_hops=max_hops,
            as_of=as_of,
        )
    except (KeyError, TypeError) as exc:
        raise ValueError(f"knowledge_propagate_error: {exc}") from exc


def _handle_studio_strategy_view(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    strategy_id = _optional_str(args, "strategy_id", default=None)
    version = _optional_int(args, "version", default=None, min_value=1)
    studio = StrategyStudioStore(store)
    if strategy_id is not None and strategy_id.strip():
        try:
            return studio.get_strategy(owner, strategy_id.strip(), version=version)
        except KeyError as exc:
            raise ValueError(f"strategy_not_found: {strategy_id.strip()}") from exc
    return studio.list_strategies(owner)


def _handle_studio_sector_rotation(
    args: dict[str, Any], *, store: Any, owner: str
) -> dict[str, Any]:
    del store, owner
    if "sector_panels" in args and args["sector_panels"] is not None:
        panels = _require_list_of_dicts(args, "sector_panels", non_empty=True)
        mode = "custom"
    else:
        use_demo = _optional_bool(args, "use_reference_demo", default=True)
        if not use_demo:
            raise ValueError(
                "invalid_argument: sector_panels is required when use_reference_demo=false"
            )
        panels = build_reference_sector_panels()
        mode = "reference_demo"

    top_k = _optional_int(args, "top_k", default=3, min_value=1, max_value=15)
    weights = _optional_dict(args, "weights", default=None)
    fee_bps = _optional_float(args, "fee_bps", default=15.0)
    rebalance_freq = _optional_str(args, "rebalance_freq", default="monthly") or "monthly"
    weighting_mode = _optional_str(args, "weighting_mode", default="equal") or "equal"
    assert top_k is not None and fee_bps is not None

    try:
        return run_sector_rotation_backtest(
            panels,
            top_k=top_k,
            weights=weights,
            fee_bps=fee_bps,
            rebalance_freq=rebalance_freq,
            weighting_mode=weighting_mode,
            mode=mode,
        )
    except TypeError as exc:
        raise ValueError(f"invalid_sector_rotation_arguments: {exc}") from exc


def _validate_market_prices(raw: Any) -> dict[str, float] | None:
    if raw is None:
        return None
    _require(isinstance(raw, dict), "invalid_argument: market_prices must be a JSON object")
    assert isinstance(raw, dict)
    parsed: dict[str, float] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not k.strip():
            raise ValueError("invalid_argument: market_prices keys must be non-empty strings")
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise ValueError(f"invalid_argument: market_prices[{k!r}] must be a finite number")
        parsed[k.strip()] = float(v)
    return parsed


def _handle_portfolio_snapshot(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    store_root = _resolve_store_root(store)
    account_id = _optional_str(args, "account_id", default=None)
    as_of = _optional_str(args, "as_of", default=None)
    market_prices = _validate_market_prices(args.get("market_prices"))
    include_lookthrough = _optional_bool(args, "include_lookthrough", default=False)
    lookthrough_map = _optional_dict(args, "lookthrough_map", default=None)
    entity_metadata = _optional_dict(args, "entity_metadata", default=None)
    limits = _optional_dict(args, "limits", default=None)
    drawdown_pct = _optional_float(args, "drawdown_pct", default=0.0)
    assert drawdown_pct is not None

    ledger_store = PortfolioLedgerStore(store_root)
    try:
        if account_id is not None and account_id.strip():
            payload = ledger_store.get_snapshot(
                owner,
                account_id.strip(),
                as_of=as_of,
                market_prices=market_prices,
            )
            if include_lookthrough:
                payload["lookthrough_risk"] = compute_lookthrough_risk(
                    payload["positions"],
                    lookthrough_map=lookthrough_map,
                    entity_metadata=entity_metadata,
                    limits=limits,
                    drawdown_pct=drawdown_pct,
                    portfolio_nav=payload["nav"],
                )
        else:
            payload = ledger_store.get_consolidated_overview(
                owner,
                as_of=as_of,
                market_prices=market_prices,
            )
            if include_lookthrough:
                combined_positions: list[dict[str, Any]] = []
                for acct_snap in payload.get("accounts", []):
                    combined_positions.extend(acct_snap.get("positions", []))
                payload["lookthrough_risk"] = compute_lookthrough_risk(
                    combined_positions,
                    lookthrough_map=lookthrough_map,
                    entity_metadata=entity_metadata,
                    limits=limits,
                    drawdown_pct=drawdown_pct,
                    portfolio_nav=payload["total_nav"],
                )
    except (PortfolioLedgerError, LookthroughRiskError) as exc:
        raise ValueError(f"{exc.code}: {exc}") from exc

    payload["read_only"] = True
    payload["live_execution_enabled"] = False
    return payload


def _handle_portfolio_decision_memo(
    args: dict[str, Any], *, store: Any, owner: str
) -> dict[str, Any]:
    store_root = _resolve_store_root(store)
    security_id = _require_non_empty_str(args, "security_id")
    verdict = _require_non_empty_str(args, "verdict")
    raw_counter = args.get("strongest_counter_evidence")
    if not isinstance(raw_counter, str) or not raw_counter.strip():
        raise ValueError(
            "counter_evidence_required: strongest_counter_evidence must be a non-empty string (Q198)"
        )
    strongest_counter_evidence = raw_counter.strip()

    as_of = _optional_str(args, "as_of", default=None)
    clean_as_of = as_of.strip() if as_of and as_of.strip() else datetime.now(UTC).date().isoformat()
    evidence_refs = args.get("evidence_refs")
    if evidence_refs is None:
        evidence_refs = []
    _require(isinstance(evidence_refs, list), "invalid_argument: evidence_refs must be a list")
    assert isinstance(evidence_refs, list)

    tranches = _optional_list_of_dicts(args, "tranches") or []
    account_id = _optional_str(args, "account_id", default="") or ""
    restart_condition = _optional_str(args, "restart_condition", default="") or ""
    memo_group_id = _optional_str(args, "memo_group_id", default=None)
    parent_memo_id = _optional_str(args, "parent_memo_id", default=None)
    handbook_context = _optional_dict(args, "handbook_context", default={}) or {}
    handbook_stage = _optional_str(args, "handbook_stage", default="pre_decision") or "pre_decision"

    eval_context = dict(handbook_context)
    eval_context.setdefault("security_id", security_id)
    eval_context.setdefault("symbol", security_id)
    eval_context.setdefault("verdict", verdict)
    eval_context.setdefault("account_id", account_id)

    try:
        handbook_check = handbook.evaluate_against_handbook(
            store,
            owner=owner,
            stage=handbook_stage,
            context=eval_context,
            target_scope=security_id,
        )
    except handbook.HandbookError as exc:
        raise ValueError(f"{exc.code}: {exc}") from exc

    ai_rec = args.get("ai_recommendation")
    if ai_rec is None:
        ai_rec = {}
    human_judg = args.get("human_judgment")
    if human_judg is None:
        human_judg = {}
    exit_plan = args.get("exit_plan")

    try:
        memo = DecisionCenterStore(store_root).create_decision_memo(
            owner,
            security_id=security_id,
            as_of=clean_as_of,
            evidence_refs=evidence_refs,
            strongest_counter_evidence=strongest_counter_evidence,
            ai_recommendation=ai_rec,
            human_judgment=human_judg,
            verdict=verdict,
            tranches=tranches,
            exit_plan=exit_plan,
            restart_condition=restart_condition,
            account_id=account_id,
            memo_group_id=memo_group_id,
            parent_memo_id=parent_memo_id,
        )
    except DecisionCenterError as exc:
        raise ValueError(f"{exc.code}: {exc}") from exc

    memo["handbook_check"] = handbook_check
    memo["handbook_red_line_triggered"] = bool(handbook_check.get("blocked"))
    memo["handbook_hard_blocks"] = list(handbook_check.get("hard_blocks") or [])
    memo["live_execution_enabled"] = False
    return memo


def _handle_today_enqueue_decision(
    args: dict[str, Any], *, store: Any, owner: str
) -> dict[str, Any]:
    _resolve_store_root(store)
    category = _require_non_empty_str(args, "category")
    title = _require_non_empty_str(args, "title")
    summary_1m = _require_non_empty_str(args, "summary_1m")
    brief_5m = _optional_str(args, "brief_5m", default="") or ""
    deep_evidence = args.get("deep_evidence")
    as_of = _optional_str(args, "as_of", default=None)
    hard_risk_level = _optional_int(args, "hard_risk_level", default=None, min_value=0, max_value=3)
    impact_score = _optional_int(args, "impact_score", default=3, min_value=1, max_value=5)
    evidence_reliability = _optional_float(args, "evidence_reliability", default=0.7)
    actionability_score = _optional_int(
        args, "actionability_score", default=3, min_value=1, max_value=5
    )
    estimated_minutes = _optional_int(
        args, "estimated_minutes", default=5, min_value=1, max_value=240
    )
    deadline_at = _optional_str(args, "deadline_at", default=None)
    default_consequence = _optional_str(args, "default_consequence", default="") or ""
    restart_condition = _optional_str(args, "restart_condition", default="") or ""
    impacted_links = _optional_list_of_dicts(args, "impacted_links")
    source_event_key = _optional_str(args, "source_event_key", default=None)

    assert impact_score is not None and evidence_reliability is not None
    assert actionability_score is not None and estimated_minutes is not None
    return decision_queue.enqueue_decision(
        store,
        owner=owner,
        category=category,
        title=title,
        summary_1m=summary_1m,
        brief_5m=brief_5m,
        deep_evidence=deep_evidence,
        as_of=as_of,
        hard_risk_level=hard_risk_level,
        impact_score=impact_score,
        evidence_reliability=evidence_reliability,
        actionability_score=actionability_score,
        estimated_minutes=estimated_minutes,
        deadline_at=deadline_at,
        default_consequence=default_consequence,
        restart_condition=restart_condition,
        impacted_links=impacted_links,
        source_event_key=source_event_key,
    )


def _handle_matrix_audit(args: dict[str, Any], *, store: Any, owner: str) -> dict[str, Any]:
    _resolve_store_root(store)
    pillar = _optional_str(args, "pillar", default=None)
    status = _optional_str(args, "status", default=None)
    q = _optional_str(args, "q", default=None)
    limit = _optional_int(args, "limit", default=50, min_value=1, max_value=600)
    offset = _optional_int(args, "offset", default=0, min_value=0)
    include_questions = _optional_bool(args, "include_questions", default=False)
    assert limit is not None and offset is not None

    audit = audit_runner.run_live_rsi600_audit(store, owner=owner)
    if include_questions or any(v is not None and v.strip() for v in (pillar, status, q)):
        audit["questions_page"] = audit_runner.query_rsi600_questions(
            store,
            owner=owner,
            pillar=pillar,
            status=status,
            q=q,
            limit=limit,
            offset=offset,
        )
    return audit


_TOOL_HANDLERS: dict[str, Callable[..., dict[str, Any]]] = {
    "rwb_rsi_handbook_check": _handle_handbook_check,
    "rwb_rsi_memory_list_active": _handle_memory_list_active,
    "rwb_rsi_forecast_list": _handle_forecast_list,
    "rwb_rsi_forecast_create": _handle_forecast_create,
    "rwb_rsi_forecast_settle": _handle_forecast_settle,
    "rwb_rsi_deep_macro_analyze": _handle_deep_macro_analyze,
    "rwb_rsi_deep_company_model": _handle_deep_company_model,
    "rwb_rsi_deep_orders_reconcile": _handle_deep_orders_reconcile,
    "rwb_rsi_knowledge_ingest": _handle_knowledge_ingest,
    "rwb_rsi_knowledge_propagate": _handle_knowledge_propagate,
    "rwb_rsi_studio_strategy_view": _handle_studio_strategy_view,
    "rwb_rsi_studio_sector_rotation": _handle_studio_sector_rotation,
    "rwb_rsi_portfolio_snapshot": _handle_portfolio_snapshot,
    "rwb_rsi_portfolio_decision_memo": _handle_portfolio_decision_memo,
    "rwb_rsi_today_enqueue_decision": _handle_today_enqueue_decision,
    "rwb_rsi_matrix_audit": _handle_matrix_audit,
}


def dispatch_rsi600_mcp_tool(
    tool_name: str,
    arguments: dict[str, Any] | None,
    *,
    store: Any,
    owner: str,
) -> dict[str, Any]:
    """Validate permissions and arguments, then dispatch a registered RSI-600 MCP tool.

    Raises:
        PermissionError: If `owner` is missing, empty, or unidentified (`"owner_required"`).
        KeyError: If `tool_name` is not registered in `RSI600_TOOL_SPECS`.
        ValueError: If `arguments` are malformed, fail domain validation, or attempt live execution.
    """
    clean_owner = _validate_owner(owner)

    if not isinstance(tool_name, str) or tool_name not in _TOOL_SPEC_BY_NAME:
        log.warning("rsi600_mcp_unknown_tool owner=%s tool=%r", clean_owner, tool_name)
        raise KeyError(f"unknown_rsi600_mcp_tool: {tool_name}")

    if arguments is None:
        args: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        args = dict(arguments)
    else:
        raise ValueError("invalid_argument: arguments must be a JSON object")

    if args.get("live_execution_enabled") is True:
        log.warning("rsi600_mcp_live_execution_rejected owner=%s tool=%s", clean_owner, tool_name)
        raise ValueError(
            "live_execution_forbidden: Research Workbench prohibits live broker execution"
        )

    spec = _TOOL_SPEC_BY_NAME[tool_name]
    handler = _TOOL_HANDLERS[tool_name]

    result = handler(args, store=store, owner=clean_owner)
    log.info(
        "rsi600_mcp_tool_dispatched owner=%s tool=%s pillar=%s mutating=%s",
        clean_owner,
        tool_name,
        spec["pillar"],
        spec["mutating"],
    )
    return {
        "tool_name": tool_name,
        "pillar": spec["pillar"],
        "mutating": spec["mutating"],
        "owner_scoped": True,
        "live_execution_enabled": False,
        "result": result,
    }
