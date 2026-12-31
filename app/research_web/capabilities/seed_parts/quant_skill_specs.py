"""Quant, fixed-income, timing, and sector-cycle built-in skill specs."""

QUANT_SKILL_SPECS = (
    {
        "slug": "fund-matcher",
        "name": "基金匹配",
        "description": "结合规范基金档案与业绩数据或候选表，按明确类别、目标指标与权重做确定性距离排序。",
        "category": "基金",
        "scenarios": ["基金候选匹配"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_fund_detail",
            "get_fund_kline",
        ],
        "data_requirements": [
            {
                "capability": "fund_data",
                "dataset": "fund_profile",
                "required": False,
                "omit_sections": ["在线拉取候选基金档案与业绩（可改用结构化文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "筛选类别、目标指标与权重",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "基金指标输入（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "fund-penetration",
        "name": "基金持仓穿透",
        "description": "拉取基金定期披露持仓或读取层级持仓表，统一权重单位、检测循环并聚合底层资产真实暴露。",
        "category": "基金",
        "scenarios": ["基金持仓穿透"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_fund_detail",
            "search_assets",
        ],
        "data_requirements": [
            {
                "capability": "fund_data",
                "dataset": "fund_holdings",
                "required": False,
                "omit_sections": ["在线拉取基金定期披露持仓（可改用层级持仓文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "基金代码、报告期与穿透要求",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "基金层级持仓（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "portfolio-overlap",
        "name": "组合重合度",
        "description": "拉取两只基金/组合披露持仓或读取结构化持仓表，归一化权重并计算逐资产共同权重与总体重合度。",
        "category": "组合",
        "scenarios": ["组合持仓重合分析"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_fund_detail",
            "query_database_table",
            "search_assets",
        ],
        "data_requirements": [
            {
                "capability": "fund_data",
                "dataset": "fund_holdings",
                "required": False,
                "omit_sections": ["在线拉取基金披露持仓（可改用组合持仓文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "待对比的两个组合或基金代码",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "两个组合持仓（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "portfolio-benchmark-deviation",
        "name": "组合基准偏离",
        "description": "结合指数成分、行业分类与财务指标，计算组合相对基准的行业权重差及市值、估值、增速标准差偏离。",
        "category": "组合",
        "scenarios": ["组合基准偏离监控"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_index_constituents",
            "get_index_profile",
            "get_stock_quote",
            "get_stock_financials",
            "get_industry_classification",
            "query_database_table",
        ],
        "data_requirements": [
            {
                "capability": "index_data",
                "dataset": "basicinfo",
                "required": False,
                "omit_sections": ["在线拉取基准成分与行业分类（可改用组合因子文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "组合持仓、对比基准与截止日",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "组合与基准持仓因子（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "industry-prosperity",
        "name": "行业景气度",
        "description": "对预聚合行业指标按明确方向和权重计算透明景气变化分数。",
        "category": "行业",
        "scenarios": ["行业景气度研究"],
        "default_formats": [],
        "required_tools": ["research_run_script", "query_database_table"],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "行业预聚合指标", "type": "file", "required": True}
        ],
    },
    {
        "slug": "industry-quadrant-monitor",
        "name": "行业象限监控",
        "description": "按显式水平和动量阈值，将预聚合行业景气分数划分四象限。",
        "category": "行业",
        "scenarios": ["行业景气象限监控"],
        "default_formats": [],
        "required_tools": ["research_run_script", "query_database_table"],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "行业景气分数", "type": "file", "required": True}
        ],
    },
    {
        "slug": "industry-crowding-monitor",
        "name": "行业拥挤度",
        "description": "用预聚合行业与全市场成交额计算滚动成交占比和历史经验分位数。",
        "category": "行业",
        "scenarios": ["行业成交拥挤度监控"],
        "default_formats": [],
        "required_tools": ["research_run_script", "query_database_table"],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "行业预聚合成交额", "type": "file", "required": True}
        ],
    },
    {
        "slug": "rate-ma-timing-research",
        "name": "利率均线择时研究",
        "description": "结合宏观利率/债券行情与资产指数序列，按显式均线、乖离阈值和滞后信号研究利率择时；仅输出研究信号。",
        "category": "量化研究",
        "scenarios": ["利率均线择时研究"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_economic_series",
            "get_bond_market_data",
            "get_bond_basicinfo",
            "get_index_kline",
            "get_futures_kline",
        ],
        "data_requirements": [
            {
                "capability": "factor_macro",
                "dataset": "cn_macro_data",
                "required": False,
                "omit_sections": ["在线拉取国债收益率与宏观利率序列（可改用结构化文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "目标资产/利率期限、均线窗口与截止日",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "指数与利率日频序列（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "equity-risk-premium-timing",
        "name": "股权风险溢价择时研究",
        "description": "结合指数估值与国债收益率序列，计算股权风险溢价（ERP）及滚动经验分位；仅输出研究信号。",
        "category": "量化研究",
        "scenarios": ["股权风险溢价择时研究"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_index_profile",
            "get_index_kline",
            "get_economic_series",
            "get_bond_market_data",
        ],
        "data_requirements": [
            {
                "capability": "factor_macro",
                "dataset": "cn_macro_data",
                "required": False,
                "omit_sections": ["在线拉取无风险收益率与指数估值序列（可改用结构化文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "目标宽基指数、利率基准与分位窗口",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "指数估值与债券收益率序列（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "style-rotation-research",
        "name": "风格轮动研究",
        "description": "按显式二选一规则比较两个风格指数的相对比值或相对强弱动量；仅输出研究信号。",
        "category": "量化研究",
        "scenarios": ["双风格指数轮动研究"],
        "default_formats": [],
        "required_tools": ["research_run_script", "get_index_kline"],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "input_file",
                "label": "两个风格指数日频序列",
                "type": "file",
                "required": True,
            }
        ],
    },
    {
        "slug": "platform-breakout",
        "name": "平台突破研究",
        "description": "拉取观察列表日线或读取结构化前复权序列，使用前置窗口阻力、支撑、触碰次数与收盘确认分类平台突破。",
        "category": "量化研究",
        "scenarios": ["有限观察列表平台突破研究"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_stock_kline",
            "get_stock_quote",
            "get_trading_calendar",
        ],
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "omit_sections": ["在线拉取观察列表日线行情（可改用前复权日线文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "观察列表标的、平台窗口与截止日",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "有限观察列表前复权日线（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "chanlun",
        "data_requirements": [
            {
                "capability": "market_bars",
                "dataset": "daily_quotes",
                "required": False,
                "frequency": "daily",
                "adjustment": "qfq",
                "currency": "CNY",
                "units": {"close": "currency_per_share"},
                "omit_sections": [
                    "在线自动拉取前复权日线（未配置前复权源时可改用本地前复权日线文件）"
                ],
            }
        ],
        "name": "缠论确认分型与笔研究",
        "description": "对单一标的日线做非递归严格分型和交替笔扫描；支持规范行情拉数或本地前复权日线输入。",
        "category": "量化研究",
        "scenarios": ["单标的确认分型与笔研究"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_stock_kline",
            "get_stock_quote",
            "get_trading_calendar",
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "目标证券代码与分析区间",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "单标的前复权日线（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "tech-capex-cycle",
        "name": "科技周期与资本开支跟踪",
        "description": "跟踪云厂商与半导体资本开支周期、库存与稼动率、产品代际渗透率与估值弹性。",
        "category": "行业",
        "scenarios": ["科技周期研究", "资本开支与算力链跟踪"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_stock_financials",
            "get_industry_classification",
            "get_industry_chain_metrics",
            "get_earnings_transcript",
            "search_announcements",
            "search_research_reports",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["多期资本开支与存货周转在线拉取"],
            }
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "manufacturing-capacity-cycle",
        "name": "制造产能周期与格局出清",
        "description": "分析制造业与新能源行业的在建工程周期、产能利用率、单位盈利与行业出清拐点。",
        "category": "行业",
        "scenarios": ["制造产能周期", "行业出清与供给收缩研究"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_stock_financials",
            "get_industry_classification",
            "get_industry_chain_metrics",
            "get_stock_flow_margin",
            "search_announcements",
            "search_research_reports",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["在建工程与资本开支多期拉取"],
            }
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "consumer-channel-pricing",
        "name": "消费渠道库存与量价拆解",
        "description": "拆解消费品与服务业的量价结构、批价与渠道库存周期、动销与预收款验证。",
        "category": "行业",
        "scenarios": ["消费量价拆解", "渠道库存与动销验证"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_stock_financials",
            "get_industry_classification",
            "get_industry_chain_metrics",
            "get_economic_series",
            "get_earnings_transcript",
            "search_research_reports",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["预收款与现金流质量多期拉取"],
            }
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "healthcare-pipeline-catalysts",
        "name": "医药管线与集采催化跟踪",
        "description": "跟踪创新药与医疗器械的研发管线进度、临床读出与获批催化、医保谈判与集采降价影响。",
        "category": "行业",
        "scenarios": ["医药管线跟踪", "集采与医保催化研究"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_stock_financials",
            "search_announcements",
            "get_stock_holders_events",
            "get_industry_classification",
            "search_research_reports",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["研发投入与现金跑道在线拉取"],
            }
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "commodity-supply-demand-curve",
        "name": "周期品供需平衡与成本曲线",
        "description": "构建大宗商品供需平衡表、行业成本曲线支撑、库存与期限结构及资源股股息定价分析。",
        "category": "行业",
        "scenarios": ["大宗商品供需平衡", "资源股成本曲线与股息定价"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "get_commodity_spot",
            "get_commodity_fundamentals",
            "get_futures_kline",
            "get_futures_positions",
            "get_stock_financials",
            "get_industry_chain_metrics",
            "get_economic_series",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["资源标的现金流与分红在线拉取"],
            }
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "financials-nim-asset-quality",
        "name": "金融息差资产质量与地产现金流",
        "description": "拆解银行净息差与资产质量、险企利差与 NBV、券商杠杆及地产销售回款与债务现金流。",
        "category": "行业",
        "scenarios": ["银行息差与资产质量", "险企与地产现金流研究"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_stock_financials",
            "get_bond_market_data",
            "get_bond_issuer_financials",
            "get_economic_series",
            "get_industry_classification",
            "search_announcements",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["金融与地产多期财报在线拉取"],
            }
        ],
        "evidence_protocol": False,
    },
)
