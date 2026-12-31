"""Track D atomic institute skill specs (SW1 31 + GJ reports + thematic)."""

ATOMIC_SW31_SPECS = (
    ("sw1-cycle-agriculture", "农林牧渔行业周期专员（SW1）"),
    ("sw1-cycle-basic-chemicals", "基础化工行业周期专员（SW1）"),
    ("sw1-cycle-steel", "钢铁行业周期专员（SW1）"),
    ("sw1-cycle-nonferrous-metals", "有色金属行业周期专员（SW1）"),
    ("sw1-cycle-electronics", "电子行业周期专员（SW1）"),
    ("sw1-cycle-home-appliances", "家用电器行业周期专员（SW1）"),
    ("sw1-cycle-food-beverage", "食品饮料行业周期专员（SW1）"),
    ("sw1-cycle-textiles-apparel", "纺织服饰行业周期专员（SW1）"),
    ("sw1-cycle-light-manufacturing", "轻工制造行业周期专员（SW1）"),
    ("sw1-cycle-pharmaceuticals", "医药生物行业周期专员（SW1）"),
    ("sw1-cycle-utilities", "公用事业行业周期专员（SW1）"),
    ("sw1-cycle-transportation", "交通运输行业周期专员（SW1）"),
    ("sw1-cycle-real-estate", "房地产行业周期专员（SW1）"),
    ("sw1-cycle-commercial-trade", "商贸零售行业周期专员（SW1）"),
    ("sw1-cycle-social-services", "社会服务行业周期专员（SW1）"),
    ("sw1-cycle-conglomerates", "综合行业周期专员（SW1）"),
    ("sw1-cycle-building-materials", "建筑材料行业周期专员（SW1）"),
    ("sw1-cycle-construction-decoration", "建筑装饰行业周期专员（SW1）"),
    ("sw1-cycle-power-equipment", "电力设备行业周期专员（SW1）"),
    ("sw1-cycle-defense-military", "国防军工行业周期专员（SW1）"),
    ("sw1-cycle-computers", "计算机行业周期专员（SW1）"),
    ("sw1-cycle-media", "传媒行业周期专员（SW1）"),
    ("sw1-cycle-communications", "通信行业周期专员（SW1）"),
    ("sw1-cycle-banking", "银行行业周期专员（SW1）"),
    ("sw1-cycle-nonbank-financials", "非银金融行业周期专员（SW1）"),
    ("sw1-cycle-automobiles", "汽车行业周期专员（SW1）"),
    ("sw1-cycle-machinery", "机械设备行业周期专员（SW1）"),
    ("sw1-cycle-coal", "煤炭行业周期专员（SW1）"),
    ("sw1-cycle-petroleum-petrochem", "石油石化行业周期专员（SW1）"),
    ("sw1-cycle-environmental", "环保行业周期专员（SW1）"),
    ("sw1-cycle-beauty-care", "美容护理行业周期专员（SW1）"),
)

ATOMIC_GJ_AND_THEMATIC_SPECS = (
    # 4 GJ PPTX S09-S12 report skills (from report_skills.py::CAPABILITY_REGISTRATION_MANIFEST)
    {
        "slug": "etf-index-valuation-report",
        "name": "ETF / 指数投价报告（国金 S09）",
        "category": "基金",
        "scenarios": ["ETF 指数投价报告", "宽基与行业估值分位报告"],
        "required_tools": [
            "research_run_script",
            "get_stock_kline",
            "get_economic_series",
            "get_global_fund_flows",
            "search_research_reports",
        ],
    },
    {
        "slug": "fund-six-module-analysis",
        "name": "基金 6 模块深度分析（国金 S10）",
        "category": "基金",
        "scenarios": ["基金 6 模块深度分析", "基金持仓与风格归因报告"],
        "required_tools": [
            "research_run_script",
            "get_fund_detail",
            "get_fund_kline",
            "get_global_fund_flows",
            "search_research_reports",
        ],
    },
    {
        "slug": "stock-review",
        "name": "个股 7 章深度复盘（国金 S11）",
        "category": "公司",
        "scenarios": ["个股 7 章深度复盘", "个股多维历史复盘"],
        "required_tools": [
            "research_run_script",
            "get_stock_profile",
            "get_stock_kline",
            "get_stock_financials",
            "get_stock_holders_events",
            "get_stock_board",
            "search_announcements",
        ],
    },
    {
        "slug": "earnings-comment",
        "name": "财报业绩点评（国金 S12）",
        "category": "公司与业绩",
        "scenarios": ["财报业绩点评", "业绩超预期与盈利预测调整"],
        "required_tools": [
            "research_run_script",
            "get_stock_financials",
            "search_announcements",
            "get_earnings_transcript",
            "read_research_report",
        ],
    },
    # 12 F5 single-indicator atomic skills (completing all 15 F5 single indicators)
    {
        "slug": "indicator-kdj",
        "name": "KDJ(9,3,3) 纯单指标实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-rsi",
        "name": "RSI(6,12,24) 强弱指标纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-bias",
        "name": "BIAS(6,12,24) 乖离率纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-ma-ribbon",
        "name": "均线簇 MA5–250 纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-obv",
        "name": "OBV 能量潮纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-vr-volume-ratio",
        "name": "VR(26) 成交量变异率纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-ema-expma",
        "name": "EXPMA(12,50) 指数平滑均线实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-dmi-adx",
        "name": "DMI / ADX(14) 趋势强度纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-cci",
        "name": "CCI(14) 顺势指标纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-wr-williams",
        "name": "WR(10,6) 威廉指标纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-atr-volatility",
        "name": "ATR(14) 真实波幅与动态止损实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "indicator-psy-emotion",
        "name": "PSY(12,6) 心理线情绪纯视角实证",
        "category": "量化研究",
        "scenarios": ["F5 单指标纯视角诊断"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    # 10 High-win-rate patterns + quant / meta-regime / risk-budget / macro / flow atomic skills
    {
        "slug": "pattern-vcp-volatility-contraction",
        "name": "VCP 波动率逐级收敛突破实证",
        "category": "量化研究",
        "scenarios": ["VCP 波动率收敛突破"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "pattern-cup-and-handle-breakout",
        "name": "杯柄形态与 250 日新高突破实证",
        "category": "量化研究",
        "scenarios": ["杯柄形态突破"],
        "required_tools": ["research_run_script", "get_stock_kline"],
    },
    {
        "slug": "pattern-limit-up-first-board-rebound",
        "name": "长横盘试盘涨停与首板反包实证",
        "category": "量化研究",
        "scenarios": ["试盘涨停识别"],
        "required_tools": ["research_run_script", "get_stock_kline", "get_stock_board"],
    },
    {
        "slug": "pattern-top-distribution-warning",
        "name": "顶部派发与 A 杀预警形态实证",
        "category": "量化研究",
        "scenarios": ["顶部派发预警"],
        "required_tools": ["research_run_script", "get_stock_kline", "get_stock_flow_margin"],
    },
    {
        "slug": "quant-multifactor-ic-cne6-audit",
        "name": "日周频多因子 IC 与 CNE6 中性化审计",
        "category": "因子研究",
        "scenarios": ["多因子 IC 中性化审计"],
        "required_tools": [
            "research_run_script",
            "search_quant_factors",
            "get_quant_factor_values",
            "get_risk_model",
            "get_stock_kline",
        ],
    },
    {
        "slug": "quant-paper-six-step-reproduction",
        "name": "金工研报与量化论文六步 PIT 复现",
        "category": "因子研究",
        "scenarios": ["金工论文六步复现"],
        "required_tools": [
            "research_run_script",
            "search_quant_papers",
            "search_quant_factors",
            "get_risk_model",
        ],
    },
    {
        "slug": "strategy-dynamic-framework-meta-regime",
        "name": "Meta-Regime 动态常胜框架调度器",
        "category": "研究框架",
        "scenarios": ["Meta-Regime 动态框架调度"],
        "required_tools": [
            "research_run_script",
            "get_macro_allocation_signals",
            "get_index_kline",
            "get_quant_portfolios_signals",
        ],
    },
    {
        "slug": "strategy-portfolio-risk-budget-and-journal",
        "name": "组合风险预算器与交易决策复盘账本",
        "category": "研究框架",
        "scenarios": ["组合级风险预算约束"],
        "required_tools": [
            "research_run_script",
            "get_stock_risk_metrics",
            "get_industry_classification",
            "get_stock_kline",
        ],
    },
    {
        "slug": "macro-liquidity-ipo-drain-monitor",
        "name": "宏观流动性、社融与 IPO 抽血监测",
        "category": "宏观与资产",
        "scenarios": ["宏观流动性与抽血监测"],
        "required_tools": [
            "research_run_script",
            "get_economic_series",
            "get_global_fund_flows",
            "get_macro_allocation_signals",
        ],
    },
    {
        "slug": "flow-institutional-and-northbound-tracking",
        "name": "机构持仓、北向与股东筹码集中追踪",
        "category": "市场",
        "scenarios": ["机构持仓与股东筹码追踪"],
        "required_tools": [
            "research_run_script",
            "get_stock_holders_events",
            "get_stock_flow_margin",
            "get_stock_board",
        ],
    },
)

ATOMIC_INSTITUTE_SPECS = tuple(
    [
        {
            "slug": slug,
            "name": name,
            "category": "行业",
            "scenarios": [name.replace("（SW1）", ""), "申万一级行业周期研判"],
            "required_tools": [
                "research_run_script",
                "get_index_kline",
                "get_industry_classification",
                "get_stock_financials",
                "get_industry_chain_metrics",
            ],
            "data_requirements": [
                {
                    "capability": "index_data",
                    "dataset": "daily_quotes",
                    "required": False,
                    "omit_sections": ["申万一级行业最新指数走势补充"],
                }
            ],
        }
        for slug, name in ATOMIC_SW31_SPECS
    ]
    + [
        {
            "data_requirements": [
                {
                    "capability": "market_bars",
                    "dataset": "daily_quotes",
                    "required": False,
                    "omit_sections": [f"{spec['name']}在线行情与数据补充"],
                }
            ],
            **spec,
        }
        for spec in ATOMIC_GJ_AND_THEMATIC_SPECS
    ]
)
