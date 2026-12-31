"""Market analysis and empirical-institute PIT built-in skill specs."""

MARKET_ANALYSIS_SPECS = (
    {
        "slug": "crowd-psychology-analysis",
        "name": "群体心理与叙事传播",
        "description": "分析《乌合之众》、信息级联、题材扩散和盘中退潮。",
        "category": "市场",
        "required_tools": [
            "web_search",
            "get_financial_news",
            "get_intel_feed",
            "get_stock_board",
            "get_stock_flow_margin",
            "get_index_profile",
        ],
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["市场叙事与题材热度实时补充"],
            }
        ],
    },
    {
        "slug": "behavioral-finance-analysis",
        "name": "行为金融与决策偏差",
        "description": "分析锚定、近期偏差、处置效应和过度自信。",
        "category": "研究框架",
        "required_tools": [
            "web_search",
            "get_stock_kline",
            "get_stock_holders_events",
            "get_stock_flow_margin",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["历史价格锚点与回撤序列补充"],
            }
        ],
    },
    {
        "slug": "market-game-theory",
        "name": "市场博弈论",
        "description": "用纳什均衡、占优策略、囚徒困境、智猪博弈及其他博弈推演行动。",
        "category": "研究框架",
        "required_tools": [
            "web_search",
            "get_stock_board",
            "get_stock_holders_events",
            "get_futures_positions",
            "get_option_chain",
            "get_prediction_market_odds",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["博弈参与者公开动向补充"],
            }
        ],
    },
    {
        "slug": "market-microstructure-analysis",
        "name": "市场微观结构",
        "description": "研究盘口、竞价、流动性和成交冲击。",
        "category": "市场",
        "required_tools": [
            "research_run_script",
            "get_stock_quote",
            "get_stock_kline",
            "get_stock_board",
            "get_stock_flow_margin",
            "get_option_chain",
        ],
        "data_requirements": [
            {
                "capability": "market_snapshot",
                "dataset": "quotes",
                "required": False,
                "omit_sections": ["盘口与涨停池实时行情补充"],
            }
        ],
    },
    {
        "slug": "flows-positioning-analysis",
        "name": "资金流与仓位约束",
        "description": "研究指数调仓、ETF 申赎、去杠杆、回补和对冲压力。",
        "category": "市场",
        "required_tools": [
            "research_run_script",
            "get_stock_flow_margin",
            "get_index_constituents",
            "get_index_profile",
            "get_global_fund_flows",
            "get_futures_positions",
            "get_option_chain",
            "get_stock_board",
        ],
        "data_requirements": [
            {
                "capability": "market_activity",
                "dataset": "fund_flow",
                "required": False,
                "omit_sections": ["个股与板块资金流实时补充"],
            }
        ],
    },
    {
        "slug": "expectation-gap-analysis",
        "name": "预期差与事件定价",
        "description": "研究事前共识、公告新增信息与事件窗口定价。",
        "category": "事件与政策",
        "required_tools": [
            "web_search",
            "search_announcements",
            "get_earnings_transcript",
            "search_research_reports",
            "read_research_report",
            "get_stock_kline",
            "get_stock_quote",
            "get_prediction_market_odds",
        ],
        "data_requirements": [
            {
                "capability": "search_research",
                "dataset": "report_search",
                "required": False,
                "omit_sections": ["卖方一致预期研报检索补充"],
            }
        ],
    },
    {
        "slug": "political-policy-analysis",
        "name": "政治与政策分析",
        "description": "研究选举、立法、监管权责、政策时间线跟踪与市场传导。",
        "category": "事件与政策",
        "required_tools": [
            "web_search",
            "get_financial_news",
            "get_intel_feed",
            "get_economic_calendar",
            "get_prediction_market_odds",
            "search_announcements",
        ],
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["政策快讯与日程实时补充"],
            }
        ],
    },
    {
        "slug": "cross-market-comparison",
        "name": "跨市场比较",
        "description": "对照 A 股、港股、美股在制度、参与者和信息环境上的差异。",
        "category": "市场",
        "required_tools": [
            "web_search",
            "get_index_quote",
            "get_index_kline",
            "get_stock_quote",
            "get_stock_kline",
            "get_stock_financials",
            "get_economic_series",
            "get_global_fund_flows",
        ],
        "data_requirements": [
            {
                "capability": "index_data",
                "dataset": "quotes",
                "required": False,
                "omit_sections": ["跨市场指数行情实时对比"],
            }
        ],
    },
    {
        "slug": "stock-resonance-analysis",
        "name": "个股多维共振分析",
        "description": "按基本面、景气度、资金筹码、政策催化、情绪题材、量化技术与系统性风险七维拆解个股投资逻辑与共振结构。",
        "category": "研究框架",
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_stock_quote",
            "get_stock_kline",
            "get_stock_financials",
            "get_stock_flow_margin",
            "get_stock_board",
            "get_stock_holders_events",
            "get_financial_news",
            "get_stock_risk_metrics",
        ],
        "data_requirements": [
            {
                "capability": "market_snapshot",
                "dataset": "quotes",
                "required": False,
                "omit_sections": ["实时行情快照补充"],
            },
            {
                "capability": "market_activity",
                "dataset": "fund_flow",
                "required": False,
                "omit_sections": ["个股资金筹码实时补充"],
            },
        ],
    },
    {
        "slug": "multifactor-rotation-framework",
        "name": "风格·行业·多因子轮动配置框架",
        "description": "整合风格轮动、行业景气拥挤度四象限、多因子轮动与 ETF 配置罗盘维度输出透明研究信号。",
        "category": "研究框架",
        "required_tools": [
            "research_run_script",
            "get_index_kline",
            "get_index_quote",
            "get_index_profile",
            "get_industry_classification",
            "get_stock_quote",
            "get_economic_series",
            "get_macro_allocation_signals",
            "get_quant_portfolios_signals",
            "get_global_fund_flows",
        ],
        "data_requirements": [
            {
                "capability": "index_data",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["风格与行业指数日频序列拉取"],
            }
        ],
    },
)


EMPIRICAL_INSTITUTE_SPECS = (
    {
        "slug": "macro-bubbles-crises-liquidity",
        "name": "宏观四周期与流动性危机实证",
        "category": "宏观与资产",
        "scenarios": ["宏观四周期定位", "流动性枯竭与泡沫温度研判"],
        "required_tools": [
            "research_run_script",
            "get_economic_series",
            "get_index_kline",
            "get_macro_allocation_signals",
        ],
        "data_requirements": [
            {
                "capability": "index_data",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["实时跨市场指数与 ERP 序列补充"],
            }
        ],
    },
    {
        "slug": "l1-l3-asset-allocation-and-fan-shield",
        "name": "L1–L3 大类配置与电风扇降频实证",
        "category": "宏观与资产",
        "scenarios": ["周频股债金现金配置", "行业轮动电风扇降频保护"],
        "required_tools": [
            "research_run_script",
            "get_index_kline",
            "get_macro_allocation_signals",
            "get_global_fund_flows",
        ],
        "data_requirements": [
            {
                "capability": "index_data",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["实时核心宽基与黄金国债 ETF 趋势补充"],
            }
        ],
    },
    {
        "slug": "flow-hot-money-and-metaphysics",
        "name": "游资龙虎榜与玄学情绪实证",
        "category": "市场",
        "scenarios": ["龙虎榜游资画像", "无主线玄学题材退潮识别"],
        "required_tools": [
            "research_run_script",
            "get_stock_board",
            "get_stock_flow_margin",
            "get_stock_quote",
        ],
        "data_requirements": [
            {
                "capability": "market_activity",
                "dataset": "fund_flow",
                "required": False,
                "omit_sections": ["实时涨停池与龙虎榜资金流补充"],
            }
        ],
    },
    {
        "slug": "sector-divergence-recovery",
        "name": "同赛道大跌走势三分法实证",
        "category": "行业与主题",
        "scenarios": ["大幅回撤个股强反/死猫跳/阴跌判别"],
        "required_tools": [
            "research_run_script",
            "get_stock_kline",
            "get_stock_financials",
            "get_industry_classification",
        ],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["个股回撤区间与同业相对强弱补充"],
            }
        ],
    },
    {
        "slug": "industry-cycle-lead-lag",
        "name": "行业周期股价领先现货实证",
        "category": "行业与主题",
        "scenarios": ["大宗/农业/硬科技股价领先商品现货月数锚定"],
        "required_tools": [
            "research_run_script",
            "get_commodity_spot",
            "get_index_kline",
            "get_industry_classification",
        ],
        "data_requirements": [
            {
                "capability": "index_data",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["申万行业与商品主连最新走势补充"],
            }
        ],
    },
    {
        "slug": "indicator-chip-distribution",
        "name": "筹码峰分布纯视角实证",
        "category": "量化研究",
        "scenarios": ["筹码获利盘/套牢压制/集中度胜率诊断"],
        "required_tools": ["research_run_script", "get_stock_kline", "get_stock_flow_margin"],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["最新日线换手率与筹码峰更新"],
            }
        ],
    },
    {
        "slug": "indicator-bollinger-bands",
        "name": "布林带 BOLL(20,2) 纯视角实证",
        "category": "量化研究",
        "scenarios": ["布林缩口变盘、开口加速与贴下轨风险实证"],
        "required_tools": ["research_run_script", "get_stock_kline"],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["最新日线布林带轨道重算"],
            }
        ],
    },
    {
        "slug": "indicator-macd",
        "name": "MACD(12,26,9) 纯视角实证",
        "category": "量化研究",
        "scenarios": ["零轴上二次金叉与水下底背离牛熊胜率"],
        "required_tools": ["research_run_script", "get_stock_kline"],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["最新日线 MACD 序列重算"],
            }
        ],
    },
    {
        "slug": "indicator-kdj-rsi-bias",
        "name": "KDJ / RSI / BIAS 摆动指标实证",
        "category": "量化研究",
        "scenarios": ["短线超买超卖极值与牛熊边界核验"],
        "required_tools": ["research_run_script", "get_stock_kline"],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["最新日线摆动指标重算"],
            }
        ],
    },
    {
        "slug": "indicator-ma-ribbon-obv",
        "name": "均线系统与 OBV/VR 量能实证",
        "category": "量化研究",
        "scenarios": ["MA5–250 均线粘合发散与 OBV 量能先行检验"],
        "required_tools": ["research_run_script", "get_stock_kline"],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["最新日线均线簇与 OBV 序列重算"],
            }
        ],
    },
    {
        "slug": "pattern-long-flat-and-breakout-library",
        "name": "全谱系 42 形态历史概率库实证",
        "category": "量化研究",
        "scenarios": ["长横盘试盘涨停、VCP、杯柄与顶部预警形态概率检索"],
        "required_tools": ["research_run_script", "get_stock_kline"],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["最新日线形态触发检测"],
            }
        ],
    },
    {
        "slug": "cycle-ai-semiconductor-optical",
        "name": "硬科技周期与双链分化实证",
        "category": "行业",
        "scenarios": ["半导体/存储/光模块/AI 海外链与国产链周期研判"],
        "required_tools": [
            "research_run_script",
            "get_stock_kline",
            "get_stock_financials",
            "get_industry_chain_metrics",
        ],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["硬科技龙头行情与中观景气补充"],
            }
        ],
    },
    {
        "slug": "cycle-energy-materials-lithium",
        "name": "能源与中游材料周期实证",
        "category": "行业",
        "scenarios": ["原油/煤炭/钢铁/碳酸锂周期位置与阶段选股"],
        "required_tools": [
            "research_run_script",
            "get_commodity_spot",
            "get_stock_kline",
            "get_stock_financials",
        ],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["能源材料现货与标的走势补充"],
            }
        ],
    },
    {
        "slug": "cycle-gold-precious-metals",
        "name": "黄金与有色金属周期实证",
        "category": "行业",
        "scenarios": ["实际利率、央行购金与铜金周期领先滞后研判"],
        "required_tools": [
            "research_run_script",
            "get_commodity_spot",
            "get_economic_series",
            "get_stock_kline",
        ],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["黄金有色现货与关联标的走势补充"],
            }
        ],
    },
    {
        "slug": "cycle-hog-agriculture",
        "name": "猪周期与农业周期实证",
        "category": "行业",
        "scenarios": ["能繁母猪产能去化、股价领先现货与周期选股"],
        "required_tools": [
            "research_run_script",
            "get_commodity_spot",
            "get_stock_kline",
            "get_stock_financials",
        ],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["生猪现货与养殖龙头行情补充"],
            }
        ],
    },
    {
        "slug": "fundamental-valuation-pe-pb-roe-dividend",
        "name": "基本面估值与盈利修正实证",
        "category": "公司与业绩",
        "scenarios": ["严格 PIT 的 PE/PB/PS/PB-ROE/股息率安全垫评估"],
        "required_tools": [
            "research_run_script",
            "get_stock_financials",
            "get_stock_quote",
            "get_stock_consensus",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["多期财报与最新估值分位在线补充"],
            }
        ],
    },
    {
        "slug": "chief-orchestrator-three-horizon-verdict",
        "name": "首席投研总控裁决与多 Agent 路由",
        "category": "研究框架",
        "scenarios": ["按问题路由 Specialist 投委会并输出 L1–L4 短/中/长三维度仓位止损指令"],
        "required_tools": [
            "research_run_script",
            "get_stock_quote",
            "get_stock_kline",
            "get_stock_financials",
            "get_macro_allocation_signals",
            "get_stock_risk_metrics",
        ],
        "data_requirements": [
            {
                "capability": "market_snapshot",
                "dataset": "quotes",
                "required": False,
                "omit_sections": ["实时行情与市场温度快照补充"],
            }
        ],
    },
)
