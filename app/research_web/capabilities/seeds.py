"""Reviewed built-in Skills and explicitly non-executed workflow templates."""

from pathlib import Path

from .methods import METHOD_SPECS
from .pack_resources import pack_packages
from .packages import encode_file, frontmatter
from .scenario_method_packages import scenario_method_packages

QUESTION_INPUT = {
    "name": "question",
    "label": "研究问题与资料",
    "type": "text",
    "required": True,
}

# Metadata is declared here rather than inferred from directories. This keeps the
# product catalog stable while allowing each Skill to describe a narrow trigger.
LEGACY_DATA_SCOPE_DRAFTS = {
    "industry-research": "ce8771d20a9095fad7c82f47a055c23a8e1e8903d1ee22f2ab1c94bc72e6c139",
    "fund-evaluation": "72db44e495cbaa475f91a44422f27e617e4d6cbdd403b2ddaca61ae866f39cae",
    "chanlun": "8ac5b037768d5c52e9e60219a7b58af68ff5017c40ae5ac520af966abc0d86e1",
}

SKILL_SPECS = (
    {
        "slug": "document-reading",
        "name": "资料解读",
        "description": "基于实际材料开展资料解读，保留来源、口径及数据缺失，按需交付真实文件。",
        "category": "资料研究",
        "scenarios": ["资料解读"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_financial_news",
            "search_announcements",
            "read_research_report",
            "get_earnings_transcript",
        ],
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["实时财经快讯补充"],
            }
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "company-research",
        "name": "公司研究",
        "description": "基于实际材料与规范数据开展公司业务、财务、竞争力与风险深度研究，保留来源口径并按需交付真实文件。",
        "category": "公司",
        "scenarios": ["公司研究"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_stock_profile",
            "get_stock_quote",
            "get_stock_kline",
            "get_stock_financials",
            "get_stock_holders_events",
            "get_stock_consensus",
            "search_announcements",
            "get_financial_news",
            "search_research_reports",
            "read_research_report",
            "get_earnings_transcript",
            "search_wechat_articles",
        ],
        "data_requirements": [
            {
                "capability": "company_profile",
                "required": False,
                "omit_sections": ["公司F10档案实时补充"],
            },
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["多期财务报表在线拉取"],
            },
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "industry-research",
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["实时电报动态补充"],
            },
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["专业财务量化章节"],
            },
        ],
        "name": "行业研究",
        "description": "基于实际材料与规范行业/产业链数据开展供需、竞争格局与景气研究，按需交付真实文件。",
        "category": "行业",
        "scenarios": ["行业研究"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "get_index_profile",
            "get_industry_classification",
            "get_industry_chain_metrics",
            "get_stock_financials",
            "search_research_reports",
            "read_research_report",
            "get_financial_news",
            "get_economic_series",
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "fund-evaluation",
        "data_requirements": [
            {
                "capability": "fund_data",
                "dataset": "fund_nav",
                "required": False,
                "frequency": "daily",
                "adjustment": "none",
                "units": {"unit_nav": "currency/share"},
                "omit_sections": ["在线实时基金净值自动拉取（可改用上传净值表）"],
            }
        ],
        "name": "基金评价",
        "description": "基于净值、业绩、费率、持仓与基金经理档案开展系统化公募基金评价，按需交付真实文件。",
        "category": "基金",
        "scenarios": ["基金评价"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "search_assets",
            "get_fund_detail",
            "get_fund_kline",
            "get_fund_quote",
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "market-commentary",
        "name": "市场解读",
        "description": "整合大盘指数、全市场涨跌、涨停池、龙虎榜、资金流、两融与快讯证据，输出每日市场简报与全景解读。",
        "category": "市场",
        "scenarios": ["市场解读", "每日市场证据简报"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "get_index_quote",
            "get_index_kline",
            "get_index_profile",
            "get_stock_quote",
            "get_stock_board",
            "get_stock_flow_margin",
            "get_financial_news",
            "get_intel_feed",
            "get_trading_calendar",
        ],
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["实时财经电报与情报补充"],
            },
            {
                "capability": "index_data",
                "dataset": "quotes",
                "required": False,
                "omit_sections": ["大盘指数实时行情快照"],
            },
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "factor-database-research",
        "name": "因子库研究",
        "description": "直连因子库与规范行情/财务/风险指标，开展因子构建、分层检验与归因研究，按需交付真实文件。",
        "category": "因子研究",
        "scenarios": ["因子库研究"],
        "default_formats": ["docx", "html", "xlsx"],
        "required_tools": [
            "research_run_script",
            "get_database_schema",
            "query_database_table",
            "search_quant_factors",
            "get_quant_factor_values",
            "get_risk_model",
            "get_quant_portfolios_signals",
            "search_quant_papers",
            "get_stock_kline",
            "get_stock_financials",
            "get_stock_quote",
            "get_stock_risk_metrics",
            "get_trading_calendar",
        ],
        "data_requirements": [
            {
                "capability": "table_query",
                "dataset": "single_table_select",
                "required": False,
                "omit_sections": ["数据库因子表直连查询"],
            }
        ],
        "evidence_protocol": False,
    },
    {
        "slug": "sell-side-report-reader",
        "name": "研报增量分析",
        "description": "聚焦卖方研报或研究文章的增量、公开时序、可信度与证伪；不用于一般资料提取或个人买卖建议。",
        "category": "研报与资料",
        "scenarios": ["研报增量与公开时序研究"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "web_search",
            "search_research_reports",
            "read_research_report",
            "search_announcements",
            "get_stock_financials",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "search_research",
                "dataset": "report_search",
                "required": False,
                "omit_sections": ["卖方研报库在线检索补充"],
            }
        ],
        "evidence_protocol": True,
    },
    {
        "slug": "finance-news-event-research",
        "name": "金融事件研究",
        "description": "聚焦单一、有时间戳的金融事件，核验公告与快讯事实，评估事件窗口反应、传导链与失效信号。",
        "category": "事件与政策",
        "scenarios": ["单一金融事件影响研究", "标的事件窗口复盘"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "web_search",
            "get_financial_news",
            "get_intel_feed",
            "search_announcements",
            "get_stock_holders_events",
            "get_stock_kline",
            "get_stock_board",
            "get_prediction_market_odds",
        ],
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["实时财经事件快讯补充"],
            }
        ],
        "evidence_protocol": True,
    },
    {
        "slug": "industry-chain-research",
        "name": "产业链与主题研究",
        "description": "聚焦价值流、瓶颈、中观高频景气阶段与受益/受损映射；不替代覆盖供需与竞争格局的通用行业报告。",
        "category": "行业与主题",
        "scenarios": ["产业链与主题传导研究"],
        "default_formats": [],
        "required_tools": [
            "web_search",
            "get_industry_chain_metrics",
            "get_index_profile",
            "get_industry_classification",
            "get_stock_profile",
            "get_stock_financials",
            "search_research_reports",
            "read_research_report",
            "get_commodity_spot",
        ],
        "data_requirements": [
            {
                "capability": "industry_alt_data",
                "dataset": "fred_semi_ip",
                "required": False,
                "omit_sections": ["中观产业链高频指标补充"],
            }
        ],
        "evidence_protocol": True,
    },
    {
        "slug": "earnings-consensus-research",
        "name": "业绩与一致预期",
        "description": "聚焦单家公司财报披露、业绩预告区间、管理层指引、预期差与机构分歧；支持财务与电话会纪要交叉核验。",
        "category": "公司与业绩",
        "scenarios": ["业绩与一致预期差研究", "财报披露与业绩预告跟踪"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "web_search",
            "get_stock_financials",
            "get_stock_consensus",
            "search_announcements",
            "get_earnings_transcript",
            "search_research_reports",
            "read_research_report",
            "get_stock_quote",
            "get_stock_flow_margin",
        ],
        "data_requirements": [
            {
                "capability": "financials",
                "dataset": "financials",
                "required": False,
                "omit_sections": ["多期财务与业绩数据在线拉取"],
            }
        ],
        "evidence_protocol": True,
    },
    {
        "slug": "macro-asset-research",
        "name": "宏观与跨资产",
        "description": "结合中美宏观指标、经济日历、债券利率、大宗商品与全球资金流，研究宏观制度与跨资产传导。",
        "category": "宏观与资产",
        "scenarios": ["宏观政策与跨资产传导研究"],
        "default_formats": [],
        "required_tools": [
            "web_search",
            "get_economic_series",
            "get_economic_calendar",
            "get_macro_allocation_signals",
            "get_index_kline",
            "get_index_quote",
            "get_bond_market_data",
            "get_commodity_spot",
            "get_commodity_fundamentals",
            "get_global_fund_flows",
            "get_financial_news",
        ],
        "data_requirements": [
            {
                "capability": "factor_macro",
                "dataset": "cn_macro_data",
                "required": False,
                "omit_sections": ["中美宏观时序数据在线拉取"],
            }
        ],
        "evidence_protocol": True,
    },
    {
        "slug": "framework-research",
        "name": "框架深度验证",
        "description": "基于服务器绑定的版本化框架与快照补充证据，保留反证、日期、口径和数据缺口。",
        "category": "研究框架",
        "scenarios": ["框架页面显式深度验证"],
        "default_formats": [],
        "required_tools": [
            "web_search",
            "get_economic_series",
            "get_financial_news",
            "search_research_reports",
        ],
        "data_requirements": [
            {
                "capability": "search_news",
                "dataset": "telegram",
                "required": False,
                "omit_sections": ["实时新闻增量补证"],
            }
        ],
        "evidence_protocol": True,
    },
    {
        "slug": "daily-market-brief",
        "name": "每日市场简报",
        "description": "将市场快照、涨跌成交、行业主题与新闻证据编排为固定结构简报；不替代事件或政策分析。",
        "category": "市场监控",
        "scenarios": ["每日市场证据简报"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_index_quote",
            "get_stock_quote",
            "get_stock_flow_margin",
            "get_financial_news",
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "结构化市场输入", "type": "file", "required": True},
            {"name": "as_of", "label": "数据截止日", "type": "date", "required": True},
        ],
    },
    {
        "slug": "policy-sentinel",
        "name": "政策哨兵",
        "description": "按关键词和日期输出政策证据时间线、命中规则与来源已给出的潜在影响对象；不生成投资建议。",
        "category": "事件与政策",
        "scenarios": ["政策证据监控"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_financial_news",
            "search_announcements",
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "政策记录", "type": "file", "required": True},
            {"name": "as_of", "label": "数据截止日", "type": "date", "required": True},
        ],
    },
    {
        "slug": "event-review",
        "name": "事件复盘",
        "description": "确定性计算事件窗收益、超额表现、成交变化及可用的 beta/alpha；不使用默认 beta。",
        "category": "事件与政策",
        "scenarios": ["标的事件窗口复盘"],
        "default_formats": [],
        "required_tools": ["research_run_script", "get_stock_kline"],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "标的与基准日频序列", "type": "file", "required": True},
            {"name": "event_date", "label": "事件日期", "type": "date", "required": True},
        ],
    },
    {
        "slug": "etf-flow-monitor",
        "name": "ETF 资金流监控",
        "description": "通过规范基金与全球资金流数据或结构化文件，由 ETF 份额变化和 NAV 估算并按分类汇总资金流。",
        "category": "基金",
        "scenarios": ["ETF 份额资金流监控"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_fund_detail",
            "get_fund_kline",
            "get_fund_quote",
            "get_global_fund_flows",
            "query_database_table",
        ],
        "data_requirements": [
            {
                "capability": "fund_data",
                "dataset": "fund_nav",
                "required": False,
                "omit_sections": ["在线自动拉取 ETF 净值与份额（可改用结构化文件输入）"],
            }
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {
                "name": "question",
                "label": "目标 ETF / 分类口径与区间",
                "type": "text",
                "required": True,
            },
            {
                "name": "input_file",
                "label": "ETF 份额与分类输入（可选）",
                "type": "file",
                "required": False,
            },
        ],
    },
    {
        "slug": "earnings-report-monitor",
        "name": "财报披露监控",
        "description": "按证券、报告期、披露日及营收净利同比环比记录，计算披露进度和变化分布。",
        "category": "公司与业绩",
        "scenarios": ["财报披露进度监控"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_stock_financials",
            "query_database_table",
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "财报披露记录", "type": "file", "required": True}
        ],
    },
    {
        "slug": "earnings-preview-monitor",
        "name": "业绩预告监控",
        "description": "计算业绩预告利润和增速区间中值，仅汇总输入已提供的估值、资金与研究覆盖字段。",
        "category": "公司与业绩",
        "scenarios": ["业绩预告区间监控"],
        "default_formats": [],
        "required_tools": [
            "research_run_script",
            "get_stock_financials",
            "get_stock_quote",
            "get_stock_flow_margin",
            "search_research_reports",
            "query_database_table",
        ],
        "evidence_protocol": False,
        "cpu_profile": True,
        "inputs": [
            {"name": "input_file", "label": "业绩预告记录", "type": "file", "required": True}
        ],
    },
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

# Retired overlapping calculator stubs remain receipt-gated and hidden from the public catalog.
# The 9 standalone quant/fixed-income/fund skills have been promoted to live DataHub dual-mode skills.
RECEIPT_GATED_SKILLS = frozenset(
    {
        "daily-market-brief",
        "policy-sentinel",
        "event-review",
        "earnings-report-monitor",
        "earnings-preview-monitor",
        "industry-prosperity",
        "industry-quadrant-monitor",
        "industry-crowding-monitor",
        "style-rotation-research",
    }
)

PROMOTED_DATAHUB_SKILLS = frozenset(
    {
        "etf-flow-monitor",
        "fund-matcher",
        "fund-penetration",
        "portfolio-overlap",
        "portfolio-benchmark-deviation",
        "rate-ma-timing-research",
        "equity-risk-premium-timing",
        "platform-breakout",
        "chanlun",
    }
)

# Exact scripts shipped by the first Stage 2 seed commit. Only these known
# immutable built-ins are eligible for the one-way safety migration.
LEGACY_STAGE2_SCRIPT_SHA256 = {
    "daily-market-brief": "d63e3750cfb28c2be5e3c492e2ba5bed73fe6914e8fa41033e19613fe330b05e",
    "policy-sentinel": "a78ae122087231c72b95d98749c1e6a0e764b89336d8c413538025b6faac75d9",
    "event-review": "6519b155074b9cc57af7bd6410e7379793d338b51bef67cc23682416415b9a8d",
    "etf-flow-monitor": "3b9d77321f185a570c8d481ec86021c65ac813ad393f6ee293645b2cdeb776c9",
    "earnings-report-monitor": "fa5c5f36119380028cb4bcb170cb80b84c7c0aaf8f9296939e25410a287d2c59",
    "earnings-preview-monitor": "189e96f9fcde39a388cf765196eea6e38d9fb25a224fe8a8fcb98668b5a304f1",
}

# Exact scripts shipped by the first Stage 3 seed commit and known published
# predecessors. Matching by immutable file digest prevents user or unknown
# later built-in versions from being rewritten by this one-way safety migration.
LEGACY_STAGE3_SCRIPT_SHA256 = {
    "fund-matcher": "e0d0b61aeae71ffd409f0cdddd42d459c874b06dfcb489524b1e49e2692b978f",
    "fund-penetration": (
        "ae4349dfbc3755b599eec265d70bce4e5470791c312c211f6f747900df11dc54",
        "d9721c43c5e89ebe43bed8a0e4da47ad86c663d319794b09f1839a33b0d913c7",
    ),
    "portfolio-overlap": "454419b2b58a720c364d3bf3883be3840adb35fdd38152f1204b0fe3e2c1df5f",
    "portfolio-benchmark-deviation": (
        "c216c3ea377ae6fa5ace72260ce60b909fdefa7fe813200f7988112801f2b80a",
        "13dbeb59c8240c6eabcd79acf857291b9781d30382eff56a75df0c1801133d16",
    ),
    "industry-prosperity": "31df916c150ea791f7581a817e1efc19f33f6581b4ca8967feff0a5ed1225da2",
    "industry-quadrant-monitor": "c3efd22876b06bacc39ba56cba411de1075fe5b0b884c15855be59a5d9175513",
    "industry-crowding-monitor": "418a7eb9003c3242202d772d5493ce6a7b36813db5c882f7c522953bdfaf33db",
}


def builtin_initial_status(capability_id: str) -> str:
    """Keep uncalibrated calculators discoverable but non-executable."""
    return "disabled" if capability_id in RECEIPT_GATED_SKILLS else "enabled"


WORKFLOW_SPECS = (
    {
        "slug": "market-commentary-workflow",
        "name": "市场资料筛选与解读交付",
        "linked": "market-commentary",
        "preparation": "由父 Agent 经原生审批取得市场资讯快照，核对日期、覆盖和来源后再进行筛选。",
    },
    {
        "slug": "fund-research-workflow",
        "name": "基金资料准备与受限评价",
        "linked": "fund-evaluation",
        "preparation": "由父 Agent 经原生审批准备可用净值、基本资料、分红和持仓，核对 manifest。",
    },
    {
        "slug": "company-research-workflow",
        "name": "公司资料研究与报告交付",
        "linked": "company-research",
        "preparation": "确认公司身份、期间与用户上传资料；仅通过现有工具补充有来源的材料。",
    },
    {
        "slug": "report-production-workflow",
        "name": "报告项目资料准备与文件交付",
        "linked": "company-research",
        "preparation": "核对报告项目锁定版本、模板、底稿、数据配方和必需输出；先准备一份共享资料包。",
    },
)


def _skill_package(root, spec, protocol):
    folder = root / spec["slug"]
    files = [
        encode_file(path.relative_to(folder).as_posix(), path.read_bytes())
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.name != "SKILL.md" and "__pycache__" not in path.parts
    ]
    if spec["evidence_protocol"]:
        files.append(encode_file("references/evidence-protocol.md", protocol.read_bytes()))
    if spec.get("cpu_profile"):
        shared = root / "_shared"
        for source_name, package_name in (
            ("cpu-bounded-policy.md", "references/cpu-bounded-policy.md"),
            ("cpu-bounded-result-v1.md", "references/cpu-bounded-result-v1.md"),
            ("provenance-v1.md", "references/provenance-v1.md"),
            ("cpu_budget.py", "scripts/cpu_budget.py"),
            ("input_contract.py", "scripts/input_contract.py"),
        ):
            files.append(encode_file(package_name, (shared / source_name).read_bytes()))
    metadata = {
        "slug": spec["slug"],
        "name": spec["name"],
        "description": spec["description"],
        "category": spec["category"],
        "inputs": [dict(item) for item in spec.get("inputs", [QUESTION_INPUT])],
        "scenarios": list(spec["scenarios"]),
        "default_formats": list(spec["default_formats"]),
        "required_tools": list(spec["required_tools"]),
        "dependencies": [],
        "data_requirements": list(spec.get("data_requirements", [])),
        # Default routing stays empty until Research Evals show an observable
        # quality gain without a material latency or cost regression.
        "method_policy": {"required": [], "recommended": [], "excluded": []},
    }
    return (
        spec["slug"],
        {
            "kind": "skill",
            "metadata": metadata,
            "instructions": (folder / "SKILL.md").read_text(encoding="utf-8"),
            "files": files,
            "steps": [],
            "reviewed_scripts": [item["sha256"] for item in files if item["path"].endswith(".py")],
        },
    )


DOMESTIC_INVESTOR_IDS = frozenset(
    {
        "dan-bin-perspective",
        "deng-xiaofeng-perspective",
        "duan-yongping-perspective",
        "feng-liu-perspective",
        "jiang-jinzhi-perspective",
        "li-lu-perspective",
        "qiu-guolu-perspective",
        "zhang-lei-perspective",
        "zhou-jintao-perspective",
    }
)


def _investor_packages(root, protocol):
    """Publish the RWB editions of the investor perspectives bundled with the product."""
    library = root / "investor-perspectives"
    for entry in sorted(library.glob("*/SKILL.md")):
        slug = entry.parent.name
        header, body = frontmatter(entry.read_text(encoding="utf-8"))
        heading = next((line for line in body.splitlines() if line.startswith("# ")), "")
        name = heading.removeprefix("# ").partition(" · ")[0]
        yield _skill_package(
            library,
            {
                "slug": slug,
                "name": name,
                "description": header.get("description", ""),
                "category": (
                    "投资大师 · 国内" if slug in DOMESTIC_INVESTOR_IDS else "投资大师 · 国外"
                ),
                "scenarios": [f"用{name}的公开投资方法分析指定问题"],
                "default_formats": [],
                "required_tools": ["research_run_script"],
                "evidence_protocol": False,
            },
            protocol,
        )


def _workflow_package(spec):
    linked = spec["linked"]
    return (
        spec["slug"],
        {
            "kind": "workflow",
            "metadata": {
                "slug": spec["slug"],
                "name": spec["name"],
                "description": "有序研究步骤模板；并不表示任何步骤已经执行。",
                "category": "研究流程",
                "inputs": [
                    {
                        "name": "question",
                        "label": "对象、期间与资料",
                        "type": "text",
                        "required": True,
                    }
                ],
                "scenarios": [spec["name"]],
                "default_formats": ["docx", "html", "xlsx"],
                "required_tools": ["research_run_script"],
                "dependencies": [],
                "method_policy": {"required": [], "recommended": [], "excluded": []},
            },
            "instructions": "",
            "files": [],
            "reviewed_scripts": [],
            "steps": [
                {
                    "title": "资料准备",
                    "instruction": spec["preparation"],
                    "tools": (
                        ["get_fund_detail"]
                        if linked == "fund-evaluation"
                        else (
                            ["get_financial_news"]
                            if linked == "market-commentary"
                            else ["web_search"]
                        )
                    ),
                },
                {
                    "title": "来源核对",
                    "instruction": "区分来源、日期与缺失；资料不足不补造。",
                    "skill_id": "document-reading",
                    "tools": ["research_run_script"],
                },
                {
                    "title": "分析与交付",
                    "instruction": "调用关联 Skill，实际生成所需文件并核验；显式输出格式优先。",
                    "skill_id": linked,
                    "tools": ["research_run_script"],
                },
            ],
        },
    )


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


def _empirical_institute_packages(root, protocol):
    """Publish the 17 empirical-institute PIT skills bundled with the product."""
    library = root / "empirical-institute"
    for spec in EMPIRICAL_INSTITUTE_SPECS:
        entry = library / spec["slug"] / "SKILL.md"
        header, _body = frontmatter(entry.read_text(encoding="utf-8"))
        yield _skill_package(
            library,
            {
                "description": header.get("description", ""),
                "default_formats": [],
                "evidence_protocol": False,
                **spec,
            },
            protocol,
        )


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


def _atomic_institute_packages(root, protocol):
    """Publish the 57 Track D atomic skills (31 SW1 + 4 GJ reports + 12 F5 + 10 thematic)."""
    library = root / "atomic-institute"
    for spec in ATOMIC_INSTITUTE_SPECS:
        entry = library / spec["slug"] / "SKILL.md"
        header, _body = frontmatter(entry.read_text(encoding="utf-8"))
        yield _skill_package(
            library,
            {
                "description": header.get("description", ""),
                "default_formats": [],
                "evidence_protocol": False,
                **spec,
            },
            protocol,
        )


def seed_packages():
    root = Path(__file__).parents[1] / "skills"
    protocol = root / "_shared" / "evidence-protocol.md"
    return [
        *(_skill_package(root, spec, protocol) for spec in SKILL_SPECS),
        *(
            _skill_package(
                root,
                {
                    "scenarios": [spec["name"]],
                    "default_formats": [],
                    "required_tools": [],
                    "data_requirements": [],
                    "evidence_protocol": True,
                    **spec,
                },
                protocol,
            )
            for spec in MARKET_ANALYSIS_SPECS
        ),
        *_empirical_institute_packages(root, protocol),
        *_atomic_institute_packages(root, protocol),
        *_investor_packages(root, protocol),
        *(_workflow_package(spec) for spec in WORKFLOW_SPECS),
        *(_method_package(spec) for spec in METHOD_SPECS),
        *pack_packages(),
        *scenario_method_packages(),
    ]


def _method_package(spec):
    return (
        spec.method_id,
        {
            "kind": "method",
            "metadata": {
                "name": spec.title,
                "slug": spec.method_id,
                "description": spec.description,
                "category": "推理方法",
                "inputs": [QUESTION_INPUT],
                "scenarios": spec.triggers,
                "default_formats": [],
                "required_tools": [],
                "dependencies": [],
                "method_policy": {},
            },
            "method_spec": spec.model_dump(),
            "instructions": "",
            "files": [],
            "reviewed_scripts": [],
            "steps": [],
        },
    )
