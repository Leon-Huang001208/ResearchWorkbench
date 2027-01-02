"""Static MCP JSON-Schema tool specifications for the 16 RSI-600 pillar tools.

Split from ``rsi600_tools.py`` to keep every ``mcp_bridge_parts`` module under 1,000 lines
with zero reverse imports to the parent ``mcp_bridge`` facade.
"""

from __future__ import annotations

from typing import Any

from ...research_rsi import forecast_ledger
from ...rsi_knowledge import intake_pipeline
from ...rsi_matrix import audit_runner
from ...rsi_personal_exam import handbook, memory_vault
from ...rsi_portfolio.decision_center import ALLOWED_VERDICTS
from ...rsi_today import decision_queue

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
