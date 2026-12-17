# Skill 参考条目源

按能力 ID 维护条目正文、内置输入和依赖快照。由文档中心构建器读取。

```json
{
  "crowd-psychology-analysis": {
    "kind": "skill",
    "name": "群体心理与叙事传播",
    "category": "市场",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "get_financial_news",
      "get_intel_feed",
      "get_stock_board",
      "get_stock_flow_margin",
      "get_index_profile"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "市场叙事与题材热度实时补充"
        ]
      }
    ],
    "purpose": "分析《乌合之众》、信息级联、题材扩散和盘中退潮。",
    "materials": "观察时间、主题成分、消息与同期行情。",
    "example": "题材只剩龙头在涨，叙事还在扩散吗？",
    "output": "传播时间线、广度与集中度、竞争解释和失效条件。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "市场叙事与题材热度实时补充"
      ]
    }
  },
  "behavioral-finance-analysis": {
    "kind": "skill",
    "name": "行为金融与决策偏差",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "get_stock_kline",
      "get_stock_holders_events",
      "get_stock_flow_margin",
      "get_financial_news"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "历史价格锚点与回撤序列补充"
        ]
      }
    ],
    "purpose": "分析锚定、近期偏差、处置效应和过度自信。",
    "materials": "决策及其时间、当时证据、可用交易或预测记录。",
    "example": "这次高开会不会让我锚定在原来的看多结论？",
    "output": "偏差假设、竞争解释、证据强弱和复核条件。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "历史价格锚点与回撤序列补充"
      ]
    }
  },
  "market-game-theory": {
    "kind": "skill",
    "name": "市场博弈论",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "get_stock_board",
      "get_stock_holders_events",
      "get_futures_positions",
      "get_option_chain",
      "get_prediction_market_odds",
      "get_financial_news"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "博弈参与者公开动向补充"
        ]
      }
    ],
    "purpose": "用纳什均衡、占优策略、囚徒困境、智猪博弈及其他博弈推演行动。",
    "materials": "参与者、候选行动、收益与约束证据。",
    "example": "各家基金拥挤持仓退出会构成囚徒困境吗？",
    "output": "收益排序或行动树、模型选择、竞争解释和失效条件。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "博弈参与者公开动向补充"
      ]
    }
  },
  "market-microstructure-analysis": {
    "kind": "skill",
    "name": "市场微观结构",
    "category": "市场",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_quote",
      "get_stock_kline",
      "get_stock_board",
      "get_stock_flow_margin",
      "get_option_chain"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_snapshot",
        "dataset": "quotes",
        "required": false,
        "omit_sections": [
          "盘口与涨停池实时行情补充"
        ]
      }
    ],
    "purpose": "研究盘口、竞价、流动性和成交冲击。",
    "materials": "交易市场、时间窗、分钟线或盘口、当日规则。",
    "example": "这次放量炸板是重新定价还是流动性突然收缩？",
    "output": "交易阶段、价差与深度、竞争机制及观察窗口。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_snapshot",
          "dataset": "quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "盘口与涨停池实时行情补充"
      ]
    }
  },
  "flows-positioning-analysis": {
    "kind": "skill",
    "name": "资金流与仓位约束",
    "category": "市场",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_flow_margin",
      "get_index_constituents",
      "get_index_profile",
      "get_global_fund_flows",
      "get_futures_positions",
      "get_option_chain",
      "get_stock_board"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_activity",
        "dataset": "fund_flow",
        "required": false,
        "omit_sections": [
          "个股与板块资金流实时补充"
        ]
      }
    ],
    "purpose": "研究指数调仓、ETF 申赎、去杠杆、回补和对冲压力。",
    "materials": "资金事件、流向或仓位、口径与披露时间。",
    "example": "调仓生效日哪类资金可能在尾盘集中交易？",
    "output": "参与者和触发时间、方向与可估区间、证据缺口。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_activity",
          "dataset": "fund_flow",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "个股与板块资金流实时补充"
      ]
    }
  },
  "expectation-gap-analysis": {
    "kind": "skill",
    "name": "预期差与事件定价",
    "category": "事件与政策",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "search_announcements",
      "get_earnings_transcript",
      "search_research_reports",
      "read_research_report",
      "get_stock_kline",
      "get_stock_quote",
      "get_prediction_market_odds"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_research",
        "dataset": "report_search",
        "required": false,
        "omit_sections": [
          "卖方一致预期研报检索补充"
        ]
      }
    ],
    "purpose": "研究事前共识、公告新增信息与事件窗口定价。",
    "materials": "原始披露、同口径事前预期、证券及基准表现。",
    "example": "财报超预期但指引下修，怎样解释高开回落？",
    "output": "预期对照、传导、市场反应及复核时点。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_research",
          "dataset": "report_search",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "卖方一致预期研报检索补充"
      ]
    }
  },
  "political-policy-analysis": {
    "kind": "skill",
    "name": "政治与政策分析",
    "category": "事件与政策",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "get_financial_news",
      "get_intel_feed",
      "get_economic_calendar",
      "get_prediction_market_odds",
      "search_announcements"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "政策快讯与日程实时补充"
        ]
      }
    ],
    "purpose": "研究选举、立法和监管的权责、执行及市场传导。",
    "materials": "发布原件、现行规则、市场敞口、明示假设。",
    "example": "这项补贴从草案到执行，谁真正拿到钱？",
    "output": "政策变更、节点、传导链及验证条件。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "政策快讯与日程实时补充"
      ]
    }
  },
  "cross-market-comparison": {
    "kind": "skill",
    "name": "跨市场比较",
    "category": "市场",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "get_index_quote",
      "get_index_kline",
      "get_stock_quote",
      "get_stock_kline",
      "get_stock_financials",
      "get_economic_series",
      "get_global_fund_flows"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "quotes",
        "required": false,
        "omit_sections": [
          "跨市场指数行情实时对比"
        ]
      }
    ],
    "purpose": "对照 A 股、港股、美股在制度、参与者和信息环境上的差异。",
    "materials": "配对证券、时间窗、汇率、基准及市场规则。",
    "example": "同一家公司 A/H 股对同一个政策为何反应不同？",
    "output": "可比性、对齐收益、竞争解释和验证窗口。",
    "limits": "可用所提供的资料独立分析，额外取数依赖会话授权；缺关键证据时输出条件式判断。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "跨市场指数行情实时对比"
      ]
    }
  },
  "document-reading": {
    "kind": "skill",
    "name": "资料解读",
    "category": "资料研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_financial_news",
      "search_announcements",
      "read_research_report",
      "get_earnings_transcript"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "实时财经快讯补充"
        ]
      }
    ],
    "purpose": "从指定材料提取事实、观点和待查问题，适合已有原件的阅读任务。",
    "materials": "提供原件、希望定位的段落或指标、时点及交付范围。",
    "example": "对照这两版产品公告，逐条指出条款变化和原文位置。",
    "output": "交付带来源定位的摘要、差异、口径和缺失项。",
    "limits": "种子缺少 `data_requirements`，当前准入返回 `data_contract_missing`。缺少原文时只能列出待补材料。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时财经快讯补充"
      ]
    }
  },
  "company-research": {
    "kind": "skill",
    "name": "公司研究",
    "category": "公司",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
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
      "search_wechat_articles"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "company_profile",
        "required": false,
        "omit_sections": [
          "公司F10档案实时补充"
        ]
      },
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "多期财务报表在线拉取"
        ]
      }
    ],
    "purpose": "研究一家公司的业务、财务、竞争力、估值和风险，适合完整的公司专题。",
    "materials": "指定证券和市场、报告期、估值基准日、关联材料及需要的章节。",
    "example": "用上传的年报和同业数据，拆解公司 A 的收入结构、利润率变化和估值差异。",
    "output": "交付可回查数据的公司报告，逐项标明期间、单位和资料缺口。",
    "limits": "种子缺少 `data_requirements`，当前准入返回 `data_contract_missing`。孤立的一次财报节点可用业绩与一致预期。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "company_profile",
          "dataset": null,
          "required": false,
          "code": "data_dependency_unavailable"
        },
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "公司F10档案实时补充",
        "多期财务报表在线拉取"
      ]
    }
  },
  "industry-research": {
    "kind": "skill",
    "name": "行业研究",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_profile",
      "get_industry_classification",
      "get_industry_chain_metrics",
      "get_stock_financials",
      "search_research_reports",
      "read_research_report",
      "get_financial_news",
      "get_economic_series"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "实时电报动态补充"
        ]
      },
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "专业财务量化章节"
        ]
      }
    ],
    "purpose": "系统梳理行业供需、竞争格局和关键指标。",
    "materials": "指明行业分类、地区、时段、比较对象及关键指标，提供已有行业数据。",
    "example": "梳理国内储能行业过去一年供需变化，区分招标、出货和实际装机。",
    "output": "交付供需与竞争框架、核心指标和后续验证项，各结论对应来源及统计范围。",
    "limits": "依赖授权的 `search_news` 电报数据，专业财务段为可选且要求 CNY 口径。不得混用不同统计边界。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        },
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时电报动态补充",
        "专业财务量化章节"
      ]
    }
  },
  "fund-evaluation": {
    "kind": "skill",
    "name": "基金评价",
    "category": "基金",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_assets",
      "get_fund_detail",
      "get_fund_kline",
      "get_fund_quote"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "fund_data",
        "dataset": "fund_nav",
        "required": false,
        "frequency": "daily",
        "adjustment": "none",
        "units": {
          "unit_nav": "currency/share"
        },
        "omit_sections": [
          "在线实时基金净值自动拉取（可改用上传净值表）"
        ]
      }
    ],
    "purpose": "评价指定基金的净值表现、风险和策略特征。",
    "materials": "提供基金代码、份额类别、观察窗口、业绩基准及可用分红和持仓资料。",
    "example": "比较同一基金 A/C 份额过去三年的表现，指出费用和分红口径差异。",
    "output": "交付有可比区间与数据覆盖的评价，标注缺失的归因或持仓信息。",
    "limits": "要求日频不复权 `fund_nav`，`unit_nav` 单位为 `currency/share`。未获分红数据时不可推定完整总回报。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "fund_data",
          "dataset": "fund_nav",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线实时基金净值自动拉取（可改用上传净值表）"
      ]
    }
  },
  "market-commentary": {
    "kind": "skill",
    "name": "市场解读",
    "category": "市场",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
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
      "get_trading_calendar"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "实时财经电报与情报补充"
        ]
      },
      {
        "capability": "index_data",
        "dataset": "quotes",
        "required": false,
        "omit_sections": [
          "大盘指数实时行情快照"
        ]
      }
    ],
    "purpose": "把指定市场的一段行情和已确认资讯组织成市场解读。",
    "materials": "填写市场、交易日或区间、指数基准、快照时刻和已有新闻材料。",
    "example": "解读指定交易日 A 股收盘表现，比较主要指数与行业宽度，并跟踪三条有出处的消息。",
    "output": "交付市场概览、结构分化、已核实事件和条件性解释。",
    "limits": "种子缺少 `data_requirements`，当前准入返回 `data_contract_missing`。同向发生的消息和行情不足以证明因果。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        },
        {
          "capability": "index_data",
          "dataset": "quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时财经电报与情报补充",
        "大盘指数实时行情快照"
      ]
    }
  },
  "factor-database-research": {
    "kind": "skill",
    "name": "因子库研究",
    "category": "因子研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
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
      "get_trading_calendar"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "table_query",
        "dataset": "single_table_select",
        "required": false,
        "omit_sections": [
          "数据库因子表直连查询"
        ]
      }
    ],
    "purpose": "在已知数据库中检查因子定义、覆盖与样本，回答可溯源的因子问题。",
    "materials": "提供库、表或因子名、日期区间、证券范围和允许查询的字段。",
    "example": "核对估值因子的计算口径和缺值率，再比较两个行业在指定日的分布。",
    "output": "交付字段说明、筛选条件、样本统计与缺失记录。",
    "limits": "种子缺少 `data_requirements`，当前准入返回 `data_contract_missing`。字段可读与查询可执行须分别核对。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "table_query",
          "dataset": "single_table_select",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "数据库因子表直连查询"
      ]
    }
  },
  "sell-side-report-reader": {
    "kind": "skill",
    "name": "研报增量分析",
    "category": "研报与资料",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "web_search",
      "search_research_reports",
      "read_research_report",
      "search_announcements",
      "get_stock_financials",
      "get_financial_news"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_research",
        "dataset": "report_search",
        "required": false,
        "omit_sections": [
          "卖方研报库在线检索补充"
        ]
      }
    ],
    "purpose": "识别研报相对公开信息的新增内容，核对发布时间、可信度和可证伪假设。",
    "materials": "提供研报原件、作者及日期、可比较旧版报告或更早的公告。",
    "example": "把这份盈利预测上调报告和前版及最新公告逐条对照，指出真正新增的证据。",
    "output": "交付事实、假设和预测变化表，注明谁先披露、何处可查、哪些证据可推翻结论。",
    "limits": "缺原件时保留缺口，转载时间不能替代首发时间。一般资料提取可用资料解读。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_research",
          "dataset": "report_search",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "卖方研报库在线检索补充"
      ]
    }
  },
  "finance-news-event-research": {
    "kind": "skill",
    "name": "金融事件研究",
    "category": "事件与政策",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "web_search",
      "get_financial_news",
      "get_intel_feed",
      "search_announcements",
      "get_stock_holders_events",
      "get_stock_kline",
      "get_stock_board",
      "get_prediction_market_odds"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "实时财经事件快讯补充"
        ]
      }
    ],
    "purpose": "核验单个有时间戳的金融事件并分析条件传导。",
    "materials": "指定事件、已知首次发布时间、原始出处及关心的标的或变量。",
    "example": "针对某次关税公告核对正文和生效日，推演对进口成本的影响并写明前提。",
    "output": "交付带时间线的事件事实、传导链、替代解释与后续证据。",
    "limits": "适合单事件，跨事件盘点使用市场解读。价格同步变化不能单独证明该事件的影响。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时财经事件快讯补充"
      ]
    }
  },
  "industry-chain-research": {
    "kind": "skill",
    "name": "产业链与主题研究",
    "category": "行业与主题",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "get_industry_chain_metrics",
      "get_index_profile",
      "get_industry_classification",
      "get_stock_profile",
      "get_stock_financials",
      "search_research_reports",
      "read_research_report",
      "get_commodity_spot"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "industry_alt_data",
        "dataset": "fred_semi_ip",
        "required": false,
        "omit_sections": [
          "中观产业链高频指标补充"
        ]
      }
    ],
    "purpose": "定位产业链中的价值流、瓶颈、阶段和受益或受损环节。",
    "materials": "给出主题、分析边界、地域、周期和待核对的产能、成本、价格来源。",
    "example": "绘制指定电池技术的上中下游，比较量产瓶颈和议价权，并列出反证。",
    "output": "交付环节图谱、瓶颈证据、传导条件和验证清单。",
    "limits": "主题相关度不能直接替代企业收入敞口。需要全面供需或竞争格局时用行业研究。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "industry_alt_data",
          "dataset": "fred_semi_ip",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "中观产业链高频指标补充"
      ]
    }
  },
  "earnings-consensus-research": {
    "kind": "skill",
    "name": "业绩与一致预期",
    "category": "公司与业绩",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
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
      "get_stock_flow_margin"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "多期财务与业绩数据在线拉取"
        ]
      }
    ],
    "purpose": "解释一家公司实际业绩、管理层指引与可比一致预期之间的差异。",
    "materials": "给定证券、报告期、实际披露、机构预期及各自可得日期、币种和指标。",
    "example": "比较公司 A 本季调整后 EPS 与披露前同口径预测，拆出一次性项目和机构分歧。",
    "output": "交付实际值、指引、可比预期、差异来源及后续跟踪项。",
    "limits": "披露后更新的预测不能计入披露前预期。缺可比样本时保留空缺。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "多期财务与业绩数据在线拉取"
      ]
    }
  },
  "macro-asset-research": {
    "kind": "skill",
    "name": "宏观与跨资产",
    "category": "宏观与资产",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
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
      "get_financial_news"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "factor_macro",
        "dataset": "cn_macro_data",
        "required": false,
        "omit_sections": [
          "中美宏观时序数据在线拉取"
        ]
      }
    ],
    "purpose": "分析政策、经济制度、流动性向多类资产传导的情景。",
    "materials": "明确地区、政策或宏观变量、截止日、资产清单和所用指标频率。",
    "example": "用最近一次政策声明和此前曲线快照分析利率、汇率与权益的条件传导。",
    "output": "交付因果假设、传导路径、情景分支、领先指标和反证。",
    "limits": "在缺少同步数据时保留期限和发布日期差异。表面相关不能证明传导机制。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "factor_macro",
          "dataset": "cn_macro_data",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "中美宏观时序数据在线拉取"
      ]
    }
  },
  "framework-research": {
    "kind": "skill",
    "name": "框架深度验证",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "web_search",
      "get_economic_series",
      "get_financial_news",
      "search_research_reports"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "search_news",
        "dataset": "telegram",
        "required": false,
        "omit_sections": [
          "实时新闻增量补证"
        ]
      }
    ],
    "purpose": "对已选研究框架中的判断补证据、反证和适用边界。",
    "materials": "从框架入口选择已绑定的版本和快照，注明待验证的观点、截止日和研究对象。",
    "example": "核查已选框架中「补库存领先利润改善」这一判断，补正反证与范围。",
    "output": "交付逐项证据、时间和口径、挑战项、数据缺口及需要调整的判断。",
    "limits": "需要服务端绑定框架与快照，搜索工具是否可用由当前数据和工具授权决定。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "search_news",
          "dataset": "telegram",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时新闻增量补证"
      ]
    }
  },
  "daily-market-brief": {
    "kind": "skill",
    "name": "每日市场简报",
    "category": "市场监控",
    "inputs": [
      {
        "name": "input_file",
        "label": "结构化市场输入",
        "type": "file",
        "required": true
      },
      {
        "name": "as_of",
        "label": "数据截止日",
        "type": "date",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_quote",
      "get_stock_quote",
      "get_stock_flow_margin",
      "get_financial_news"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "按固定版式整理指定市场的日内或收盘快照，币种为人民币。",
    "materials": "准备同一市场和截止日的指数快照、涨跌宽度、行业、主题与新闻，填写 `parameters.market` 并设置 `parameters.currency=CNY`。",
    "example": "提交某 A 股交易日的收盘快照与新闻出处，生成一份可核对的收盘简报。",
    "output": "交付市场快照、涨跌及成交结构、行业主题和新闻证据。",
    "limits": "各组件的时点和口径须一致，可用覆盖由输入决定。政策传导另用事件或政策能力。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "market_snapshot",
      "breadth",
      "sectors",
      "themes",
      "news"
    ],
    "parameters": [
      "market",
      "currency"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "policy-sentinel": {
    "kind": "skill",
    "name": "政策哨兵",
    "category": "事件与政策",
    "inputs": [
      {
        "name": "input_file",
        "label": "政策记录",
        "type": "file",
        "required": true
      },
      {
        "name": "as_of",
        "label": "数据截止日",
        "type": "date",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_financial_news",
      "search_announcements"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "按明确规则扫描给定政策记录，形成证据时间线。",
    "materials": "提供关键词与起止日、政策记录和来源位置，并保留原文明确列出的影响对象。",
    "example": "以「补贴」和「设备更新」扫描已收集文件，输出命中依据和发布时间。",
    "output": "交付命中记录、规则、来源和原文所列对象。",
    "limits": "没有命中只能说明本次输入范围内没有符合规则的记录，不能推定市场无相关政策。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "keywords",
      "start_date",
      "end_date"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "event-review": {
    "kind": "skill",
    "name": "事件复盘",
    "category": "事件与政策",
    "inputs": [
      {
        "name": "input_file",
        "label": "标的与基准日频序列",
        "type": "file",
        "required": true
      },
      {
        "name": "event_date",
        "label": "事件日期",
        "type": "date",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "计算单次事件窗口内的标的、基准和相对表现。",
    "materials": "提供 `event_date`、前后交易日数、截止日，及对齐的标的和基准价格与成交序列。",
    "example": "以公告对应交易日为中心，计算前 5、后 10 个交易日的收益和成交变化。",
    "output": "交付窗口收益、超额表现、成交变化，样本满足条件时再给 beta/alpha。",
    "limits": "日期为交易日，收盘价按声明合同，缺样本时不使用默认 beta。组合包同名条目只提供受限日期对齐。",
    "file_fields": [
      "as_of",
      "event_date",
      "parameters",
      "data_contract",
      "dataset_refs",
      "target_series",
      "benchmark_series"
    ],
    "parameters": [
      "pre_days",
      "post_days"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "etf-flow-monitor": {
    "kind": "skill",
    "name": "ETF 资金流监控",
    "category": "基金",
    "inputs": [
      {
        "name": "question",
        "label": "目标 ETF / 分类口径与区间",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "ETF 份额与分类输入（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_fund_detail",
      "get_fund_kline",
      "get_fund_quote",
      "get_global_fund_flows",
      "query_database_table"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "fund_data",
        "dataset": "fund_nav",
        "required": false,
        "omit_sections": [
          "在线自动拉取 ETF 净值与份额（可改用结构化文件输入）"
        ]
      }
    ],
    "purpose": "用 ETF 份额变动和 NAV 估算资金流。",
    "materials": "逐 ETF 提供正数的当期份额、前期份额、NAV 和价格，并填入类型、行业和主题标签。币种为 CNY，NAV 和价格单位为 `CNY_per_share`。",
    "example": "汇总所给 ETF 在同一交易日的估算净流入，并按已提供主题分组。",
    "output": "按 `(当期份额 - 前期份额) × 当期 NAV` 估算逐条资金流，再按所给标签汇总。",
    "limits": "缺少必填字段或数值不符合要求时拒绝输入。估算依赖所给份额和 NAV。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "rows"
    ],
    "parameters": [
      "currency"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "fund_data",
          "dataset": "fund_nav",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线自动拉取 ETF 净值与份额（可改用结构化文件输入）"
      ]
    }
  },
  "earnings-report-monitor": {
    "kind": "skill",
    "name": "财报披露监控",
    "category": "公司与业绩",
    "inputs": [
      {
        "name": "input_file",
        "label": "财报披露记录",
        "type": "file",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_financials",
      "query_database_table"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "追踪指定证券集合的实际财报披露和同比、环比变化。",
    "materials": "提供证券、报告期、披露日、营收净利变化记录以及 `expected_count`。",
    "example": "用覆盖名单和已披露报告统计本财报季披露进度、同比变化分布。",
    "output": "交付可复核的披露进度、变化分类与缺失项。",
    "limits": "披露进度依赖给出的预期总数，不能扩展到未覆盖证券，也不能由预告代替实际财报。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "expected_count"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "earnings-preview-monitor": {
    "kind": "skill",
    "name": "业绩预告监控",
    "category": "公司与业绩",
    "inputs": [
      {
        "name": "input_file",
        "label": "业绩预告记录",
        "type": "file",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_financials",
      "get_stock_quote",
      "get_stock_flow_margin",
      "search_research_reports",
      "query_database_table"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "汇总给定报告期的利润及增速预告区间。",
    "materials": "提供 `report_period`、证券、原始区间和可选估值、资金、研究覆盖字段。",
    "example": "整理已提供的本季度预告记录，核对每条利润和增速区间及其中值。",
    "output": "交付逐证券区间及中值，附上已提供的补充字段。",
    "limits": "各区间保留原始口径，中值仅为区间描述。未提供的资金、估值及研究覆盖不补造。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "report_period"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "fund-matcher": {
    "kind": "skill",
    "name": "基金匹配",
    "category": "基金",
    "inputs": [
      {
        "name": "question",
        "label": "筛选类别、目标指标与权重",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "基金指标输入（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_assets",
      "get_fund_detail",
      "get_fund_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "fund_data",
        "dataset": "fund_profile",
        "required": false,
        "omit_sections": [
          "在线拉取候选基金档案与业绩（可改用结构化文件输入）"
        ]
      }
    ],
    "purpose": "用明确指标与权重为已给定基金候选做可重复排序。",
    "materials": "提供单一基金类别、`top_n`，以及年化回报、最大回撤、波动率、费率、基金经理年限五项候选值、目标值和正数权重。",
    "example": "按五项指标对同类基金排序，取前五并核对波动率和费率对匹配距离的贡献。",
    "output": "交付距离排名及所用目标、权重和候选范围。",
    "limits": "仅覆盖提供的候选和定义的指标。类别、计量单位和报告期须可比。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "category",
      "top_n",
      "targets",
      "metric_weights"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "fund_data",
          "dataset": "fund_profile",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线拉取候选基金档案与业绩（可改用结构化文件输入）"
      ]
    }
  },
  "fund-penetration": {
    "kind": "skill",
    "name": "基金持仓穿透",
    "category": "基金",
    "inputs": [
      {
        "name": "question",
        "label": "基金代码、报告期与穿透要求",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "基金层级持仓（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_fund_detail",
      "search_assets"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "fund_data",
        "dataset": "fund_holdings",
        "required": false,
        "omit_sections": [
          "在线拉取基金定期披露持仓（可改用层级持仓文件输入）"
        ]
      }
    ],
    "purpose": "把多层基金权重穿透到可识别的底层资产。",
    "materials": "给出 `root_fund_id`、最大深度、各层持仓及权重单位，注明快照日期。",
    "example": "穿透一个 FOF 到二级基金层，合并重复出现的同一股票。",
    "output": "交付汇总底层暴露以及无法继续穿透或遇到循环的路径。",
    "limits": "覆盖依赖各层披露，剩余敞口不能推定为零。混合权重单位须按合同明确转换。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "root_fund_id",
      "max_depth"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "fund_data",
          "dataset": "fund_holdings",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线拉取基金定期披露持仓（可改用层级持仓文件输入）"
      ]
    }
  },
  "portfolio-overlap": {
    "kind": "skill",
    "name": "组合重合度",
    "category": "组合",
    "inputs": [
      {
        "name": "question",
        "label": "待对比的两个组合或基金代码",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "两个组合持仓（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_fund_detail",
      "query_database_table",
      "search_assets"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "fund_data",
        "dataset": "fund_holdings",
        "required": false,
        "omit_sections": [
          "在线拉取基金披露持仓（可改用组合持仓文件输入）"
        ]
      }
    ],
    "purpose": "衡量两个组合持仓的共同暴露。",
    "materials": "提供同一快照两组持仓、组合 ID、资产统一标识和正权重。",
    "example": "比较两个模型组合在同一日的重合度，列出共同权重最高的五项资产。",
    "output": "各组合归一化后逐资产取较小权重并求和，交付逐项和总重合度。",
    "limits": "不处理杠杆或空头输入，最多 5,000 条。不同快照或标识口径不可直接比较。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "left_portfolio_id",
      "right_portfolio_id"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "fund_data",
          "dataset": "fund_holdings",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线拉取基金披露持仓（可改用组合持仓文件输入）"
      ]
    }
  },
  "portfolio-benchmark-deviation": {
    "kind": "skill",
    "name": "组合基准偏离",
    "category": "组合",
    "inputs": [
      {
        "name": "question",
        "label": "组合持仓、对比基准与截止日",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "组合与基准持仓因子（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_constituents",
      "get_index_profile",
      "get_stock_quote",
      "get_stock_financials",
      "get_industry_classification",
      "query_database_table"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "basicinfo",
        "required": false,
        "omit_sections": [
          "在线拉取基准成分与行业分类（可改用组合因子文件输入）"
        ]
      }
    ],
    "purpose": "检查组合相对于指定基准的行业结构和因子偏离。",
    "materials": "提供组合与基准 ID、报告期、因子日期、行业映射版本、证券权重和因子数据。",
    "example": "计算模拟组合相对基准的行业主动权重，并核对估值偏离来自哪些已覆盖持仓。",
    "output": "交付行业权重差及市值、估值、增速的标准差偏离。",
    "limits": "使用输入声明的行业版本和因子日期。三个因子均须提供有效数值，基准样本不足会返回 `benchmark_sample_too_small`。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "portfolio_id",
      "benchmark_id",
      "report_period",
      "factor_date",
      "industry_mapping_version"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "basicinfo",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线拉取基准成分与行业分类（可改用组合因子文件输入）"
      ]
    }
  },
  "industry-prosperity": {
    "kind": "skill",
    "name": "行业景气度",
    "category": "行业",
    "inputs": [
      {
        "name": "input_file",
        "label": "行业预聚合指标",
        "type": "file",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "query_database_table"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "按可解释的指标方向与权重计算预聚合行业景气变化。",
    "materials": "提供期末日期、行业指标数、观察值及比较值、各指标方向和权重。",
    "example": "用已汇总的订单、库存和价格变化比较两个行业，检查每项贡献。",
    "output": "交付景气分数、贡献及实际可用指标范围。",
    "limits": "有效指标须达到设定下限。结果依赖已给的聚合数据和方向权重，不能替代原始产销证据。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "period_end",
      "minimum_indicators"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "industry-quadrant-monitor": {
    "kind": "skill",
    "name": "行业象限监控",
    "category": "行业",
    "inputs": [
      {
        "name": "input_file",
        "label": "行业景气分数",
        "type": "file",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "query_database_table"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用景气水平和动量阈值划分行业四象限。",
    "materials": "提供观察日期、两个阈值和预聚合的行业水平、动量分数。",
    "example": "按指定水平和动量门槛标注行业象限，列出临界点附近的行业。",
    "output": "交付四象限分类与每行业的水平、动量和阈值依据。",
    "limits": "比较依赖同口径输入。门槛变化可改变类别，象限不能单独给出未来回报判断。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "observation_date",
      "level_threshold",
      "momentum_threshold"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "industry-crowding-monitor": {
    "kind": "skill",
    "name": "行业拥挤度",
    "category": "行业",
    "inputs": [
      {
        "name": "input_file",
        "label": "行业预聚合成交额",
        "type": "file",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "query_database_table"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "量化行业成交额占市场的历史相对水平。",
    "materials": "提供逐日行业和全市场成交额、滚动窗口、分位窗口及高拥挤阈值。",
    "example": "比较行业近 20 日成交占比在其过去 120 个观察值中的位置。",
    "output": "交付滚动成交占比、经验分位及高拥挤标记。",
    "limits": "市场总额必须有效，缺历史窗口时不补分位。成交占比不是资金净流入。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "rolling_days",
      "percentile_days",
      "high_crowding_threshold"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "rate-ma-timing-research": {
    "kind": "skill",
    "name": "利率均线择时研究",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "目标资产/利率期限、均线窗口与截止日",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "指数与利率日频序列（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_economic_series",
      "get_bond_market_data",
      "get_bond_basicinfo",
      "get_index_kline",
      "get_futures_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "factor_macro",
        "dataset": "cn_macro_data",
        "required": false,
        "omit_sections": [
          "在线拉取国债收益率与宏观利率序列（可改用结构化文件输入）"
        ]
      }
    ],
    "purpose": "研究利率方向信号和滞后敞口。",
    "materials": "给定利率序列及身份、均线窗口、乖离阈值和敞口步长。",
    "example": "用已给国债收益率计算 20 日均线乖离，检查持久信号从哪天进入敞口。",
    "output": "交付逐日均线、乖离、持久信号与滞后敞口。",
    "limits": "敞口使用前一日信号以避免前视。输出是研究信号，输入中没有成交或成本证据时不能推定实盘收益。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records",
      "series_identity"
    ],
    "parameters": [
      "moving_average_window",
      "deviation_threshold",
      "position_step"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "factor_macro",
          "dataset": "cn_macro_data",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线拉取国债收益率与宏观利率序列（可改用结构化文件输入）"
      ]
    }
  },
  "equity-risk-premium-timing": {
    "kind": "skill",
    "name": "股权风险溢价择时研究",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "目标宽基指数、利率基准与分位窗口",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "指数估值与债券收益率序列（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_profile",
      "get_index_kline",
      "get_economic_series",
      "get_bond_market_data"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "factor_macro",
        "dataset": "cn_macro_data",
        "required": false,
        "omit_sections": [
          "在线拉取无风险收益率与指数估值序列（可改用结构化文件输入）"
        ]
      }
    ],
    "purpose": "以可比估值和利率序列研究股权风险溢价历史位置。",
    "materials": "提供对齐的 PE TTM、十年国债收益率（百分数）及分位窗口和上下阈值。",
    "example": "计算指数 ERP 的历史滚动分位，并标出低于 20%、高于 80% 的日期。",
    "output": "按 `1/PE_TTM − 10Y国债收益率/100` 计算 ERP，输出经验分位和研究信号。",
    "limits": "窗口不足或估值不可计算时保留缺失。收益率百分数与小数不可混用。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records",
      "series_identity"
    ],
    "parameters": [
      "quantile_window",
      "lower_quantile",
      "upper_quantile"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "factor_macro",
          "dataset": "cn_macro_data",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线拉取无风险收益率与指数估值序列（可改用结构化文件输入）"
      ]
    }
  },
  "style-rotation-research": {
    "kind": "skill",
    "name": "风格轮动研究",
    "category": "量化研究",
    "inputs": [
      {
        "name": "input_file",
        "label": "两个风格指数日频序列",
        "type": "file",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用指定方法比较两类风格指数的相对强弱。",
    "materials": "提供同交易日与调整口径的指数序列，选择 `moving_average_deviation` 或 `relative_strength_momentum`，设置对应窗口。",
    "example": "用成长与价值指数的相对强弱动量规则，列出方向切换日。",
    "output": "交付原始相对序列、计算结果和风格方向研究信号。",
    "limits": "按指定方法使用相应参数，保持日期和复权口径一致。缺足够历史时保留空缺。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records",
      "series_identity"
    ],
    "parameters": [
      "method",
      "moving_average_window",
      "deviation_threshold",
      "relative_strength_window",
      "relative_momentum_window"
    ],
    "initial_status": "disabled",
    "data_readiness": {
      "status": "unverified",
      "admitted": false,
      "missing": [
        {
          "code": "data_contract_missing"
        }
      ],
      "omitted_sections": []
    }
  },
  "platform-breakout": {
    "kind": "skill",
    "name": "平台突破研究",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "观察列表标的、平台窗口与截止日",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "有限观察列表前复权日线（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_stock_quote",
      "get_trading_calendar"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "在线拉取观察列表日线行情（可改用前复权日线文件输入）"
        ]
      }
    ],
    "purpose": "按预先界定的平台支撑、阻力和收盘确认检查突破。",
    "materials": "提供有限标的名单、价格观察序列、`lookback`、确认缓冲与阻力触碰次数。",
    "example": "检查给定 10 只证券是否在前置 20 个交易日的平台上发生收盘突破。",
    "output": "交付前置窗口高低点、触碰次数、收盘确认及分类。",
    "limits": "最多 50 标的、每只 1,000 行、总计 50,000 行。按前置窗口与收盘严格越界判定。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "lookback",
      "confirmation_buffer_pct",
      "minimum_resistance_touches"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线拉取观察列表日线行情（可改用前复权日线文件输入）"
      ]
    }
  },
  "chanlun": {
    "kind": "skill",
    "name": "缠论确认分型与笔研究",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "目标证券代码与分析区间",
        "type": "text",
        "required": true
      },
      {
        "name": "input_file",
        "label": "单标的前复权日线（可选）",
        "type": "file",
        "required": false
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_stock_quote",
      "get_trading_calendar"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "frequency": "daily",
        "adjustment": "qfq",
        "currency": "CNY",
        "units": {
          "close": "currency_per_share"
        },
        "omit_sections": [
          "在线自动拉取前复权日线（未配置前复权源时可改用本地前复权日线文件）"
        ]
      }
    ],
    "purpose": "对单一标的日线提取确认分型和交替笔。",
    "materials": "提供单标的日线、`pivot_span` 与最小间隔；来源须满足等价日行情合同。",
    "example": "对已验收的某标的前复权日线做确认分型与笔扫描，列出确认日期。",
    "output": "交付分型、交替笔及确认时点，结构不唯一时返回 `ambiguous_structure`。",
    "limits": "要求日频、qfq、CNY、`close=currency_per_share`，至多 5,000 行。范围限确认分型与笔，不扩展到中枢、线段或交易信号。",
    "file_fields": [
      "as_of",
      "parameters",
      "data_contract",
      "dataset_refs",
      "records"
    ],
    "parameters": [
      "pivot_span",
      "minimum_separation_bars"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在线自动拉取前复权日线（未配置前复权源时可改用本地前复权日线文件）"
      ]
    }
  },
  "benjamin-graham-perspective": {
    "kind": "skill",
    "name": "本杰明·格雷厄姆（Benjamin Graham）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用安全边际和防御型筛选检查价格与本金风险。",
    "materials": "需要价格、资产负债表、盈利和分红历史及同口径行业比较。",
    "example": "用安全边际视角审视这家净资产折价公司，重算保守价值。",
    "output": "交付防御条件检查、估值假设、价格缓冲和本金受损情景。",
    "limits": "资产账面值须考虑可实现性，缺财务历史时不能判定符合防御标准。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "bill-ackman-perspective": {
    "kind": "skill",
    "name": "比尔·阿克曼（Bill Ackman）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "检查集中持仓能否依靠可预测现金流与治理改变创造价值。",
    "materials": "需要分部现金流、资本配置记录、持股和治理权限、改革触发条件。",
    "example": "用该视角分析董事会能否推动一家连锁企业提高资本效率。",
    "output": "交付核心生意判断、治理路径、所需权限和改革失败损失。",
    "limits": "缺治理权或执行证据时，只可写条件情景。现金流集中和对冲成本应显式检查。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "chris-hohn-perspective": {
    "kind": "skill",
    "name": "克里斯·霍恩（Chris Hohn）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用资本配置纪律审视高质量公司的扩张与治理。",
    "materials": "提供自由现金流、资本开支、ROE、扩张项目及管理层历史。",
    "example": "比较回购、分红和扩张对一家成熟公司的长期现金回报。",
    "output": "交付各方案的资本回报、改进条件和低回报扩张反证。",
    "limits": "历史高 ROE 可能由杠杆或回购驱动，须同时核对现金流和投入资本。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "dan-bin-perspective": {
    "kind": "skill",
    "name": "但斌",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "以长期企业质地和持续成长衡量集中持有的逻辑。",
    "materials": "提供企业长期经营指标、行业空间、集中度、估值和回撤承受约束。",
    "example": "分析一家消费品牌能否长期扩大价值，并压力测试估值回落。",
    "output": "交付企业质量、长期假设及集中度和回撤情景。",
    "limits": "高估值与集中可能放大回撤。长期叙事不能代替跟踪市场份额和现金流。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "david-tepper-perspective": {
    "kind": "skill",
    "name": "大卫·泰珀（David Tepper）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "寻找流动性压力造成的极端折价和可能的非对称回报。",
    "materials": "提供信用利差、债务期限、资本结构、流动性和政策证据。",
    "example": "用困境债视角比较恐慌折价情景与发行人破产情景。",
    "output": "交付政策触发条件、资本结构回收情景及失败损失。",
    "limits": "流动性改善不能消除偿付能力问题，缺债权顺位不能估计回收率。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "deng-xiaofeng-perspective": {
    "kind": "skill",
    "name": "邓晓峰",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用产业指标识别外部冲击造成的错价及逆向布局条件。",
    "materials": "提供产业数据、企业关键经营指标、冲击起因和估值比较区间。",
    "example": "判断价格下跌源于短期库存调整还是公司竞争位置永久转弱。",
    "output": "交付跟踪指标、冲击归因假设、风险收益情景与退出条件。",
    "limits": "有利赔率依赖产业判断，关键指标恶化时须重新核算。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "duan-yongping-perspective": {
    "kind": "skill",
    "name": "段永平",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用消费者导向、能力圈和不为清单判断生意与价格。",
    "materials": "提供用户复购或留存、品牌与渠道证据、现金流、管理层做过的决定。",
    "example": "按本分和不为清单检验这家品牌重促销能否形成长期优势。",
    "output": "交付生意能否看懂、消费者价值、应避开的行为与价格前提。",
    "limits": "缺消费者与长期经营证据时保留判断，短期增长无法证明持续竞争力。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "feng-liu-perspective": {
    "kind": "skill",
    "name": "冯柳",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "承认信息劣势，从市场呈现、常识和赔率检查逆向机会。",
    "materials": "提供已知公开事实、价格变化、可能损失和可核对的先验假设。",
    "example": "研究冷门公司连续下跌后的赔率，列出自己可能没看到的风险。",
    "output": "交付市场呈现、赔率条件、关键未知和放弃条件。",
    "limits": "价格下跌不保证信息已消化。无法约束本金损失时应保留结论。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "george-soros-perspective": {
    "kind": "skill",
    "name": "乔治·索罗斯（George Soros）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "识别市场认知与基本面相互强化或逆转的反馈。",
    "materials": "提供叙事、价格、融资、投资或需求的时间序列与反向证据。",
    "example": "检验房价上涨能否通过抵押融资再推动开发并形成反身性。",
    "output": "交付双向反馈证据、阶段假设、转折触发条件和证伪指标。",
    "limits": "同时变化不足以证明双向反馈，阶段判断须绑定时间与证据。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "howard-marks-perspective": {
    "kind": "skill",
    "name": "霍华德·马克斯（Howard Marks）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用周期位置、钟摆和永久损失风险判断定价。",
    "materials": "提供信用利差、融资条件、投资者行为和发行人现金流。",
    "example": "用第二层思维比较信用市场乐观叙事与实际承销条件。",
    "output": "交付周期位置假设、共识隐含预期、下行与安全边际。",
    "limits": "周期定位不能给出精确顶部或底部日期，永久损失须结合具体债权结构。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "jesse-livermore-perspective": {
    "kind": "skill",
    "name": "杰西·利弗莫尔（Jesse Livermore）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "按关键点和趋势确认审视趋势交易逻辑。",
    "materials": "提供价格与成交序列、事前定义的关键点、确认和失效水平。",
    "example": "检视这次向上突破是否满足关键点确认，说明试探加码失效条件。",
    "output": "交付关键点证据、趋势与反转条件、潜在滑点和失效风险。",
    "limits": "事后画出的关键点不能代替事前规则，跳空和流动性会影响可执行性。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "jiang-jinzhi-perspective": {
    "kind": "skill",
    "name": "蒋锦志",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "以实业尽调、DCF 和全球可比公司研究企业经营价值。",
    "materials": "提供上下游与客户材料、现金流预测假设、折现率和同业口径。",
    "example": "按实业投资方法拆解公司 A 的单位经济，核对现金流和全球同业。",
    "output": "交付尽调证据矩阵、估值敏感性和核心假设反证。",
    "limits": "无客户或供应商原文就保留待查。全球比较须校正税制与业务结构。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "jim-simons-perspective": {
    "kind": "skill",
    "name": "吉姆·西蒙斯（Jim Simons）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "检查统计异常是否可重复，以及小额优势能否覆盖成本。",
    "materials": "提供因子定义、时间戳、训练与验证切分、成本和可成交约束。",
    "example": "审查某日频信号是否受幸存者偏差影响，比较样本外净收益。",
    "output": "交付验证方案、泄漏清单、成本敏感性和可复现证据。",
    "limits": "少量样本或事后调参不足以证明可交易优势，不推断私人模型参数。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "joel-greenblatt-perspective": {
    "kind": "skill",
    "name": "乔尔·格林布拉特（Joel Greenblatt）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用资本回报率和收益率双排序研究可比公司，也可分析更具体的特殊事件。",
    "materials": "提供可比经营利润、企业价值、投入资本，或事件条款与日期。",
    "example": "对同业名单做双排序，解释高分企业的投入资本是否可比。",
    "output": "交付原始指标、排序和异常值判断，特殊事件另列情景及限制。",
    "limits": "负企业价值或不可比资本结构需单独处理，不能由单个高排名推断收益。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "john-bogle-perspective": {
    "kind": "skill",
    "name": "约翰·博格（John Bogle）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用全市场分散、成本和持有纪律比较指数投资方案。",
    "materials": "提供指数覆盖、管理费、交易费用、跟踪差异和持有时长。",
    "example": "比较两种覆盖相近的指数产品十年持续持有的费用拖累。",
    "output": "交付覆盖、成本对照和净回报对费用变化的敏感性。",
    "limits": "历史跟踪差不能保证未来差距。窄行业指数与全市场指数的分散性不同。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "john-templeton-perspective": {
    "kind": "skill",
    "name": "约翰·邓普顿（John Templeton）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "在全球不同市场寻找极端悲观下的估值差异。",
    "materials": "提供全球可比估值、当地会计、汇率、市场可达性及负面事实。",
    "example": "检验一个低估值市场的折价是情绪还是资本长期受损。",
    "output": "交付估值与悲观证据、分散条件和折价无法收敛的情景。",
    "limits": "跨市场指标须校正币种、财务和退出限制，低估值不足以证明安全。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "li-lu-perspective": {
    "kind": "skill",
    "name": "李录",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用能力圈、企业所有权和安全边际检查长期价值。",
    "materials": "提供可理解的盈利来源、所有者现金流、治理以及结构性环境证据。",
    "example": "以企业所有者视角审阅一家制造商，区分行业成长与股东所得。",
    "output": "交付能力圈边界、所有者价值假设、安全边际和长期反证。",
    "limits": "宏观现代化趋势不能替代公司资本回报和治理证据。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "michael-burry-perspective": {
    "kind": "skill",
    "name": "迈克尔·伯里（Michael Burry）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "从原始资料找到共识遗漏并先估计下行。",
    "materials": "提供债务契约、原始财务与资产资料、市场共识和可承受等待期限。",
    "example": "从债务到期表核对一家折价公司能否撑到资产出售。",
    "output": "交付原文证据、下行回收估算、催化条件和时间成本。",
    "limits": "缺契约或融资证明时不推定资产可变现。较高赔率仍需承受反复波动和等待。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "munger-perspective": {
    "kind": "skill",
    "name": "查理·芒格（Charlie Munger）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用逆向推演、认知偏差、激励和跨学科因素审视决策。",
    "materials": "给出待决事项、既有论点、参与者激励、失败案例及可观察证据。",
    "example": "对并购提案做失败预演，检验管理层奖金和群体认同是否扭曲判断。",
    "output": "交付失败路径、可检验偏差、因素叠加条件及改判证据。",
    "limits": "不能仅凭结果倒推个人动机。跨学科类比都要对应到可核验事实。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "paul-tudor-jones-perspective": {
    "kind": "skill",
    "name": "保罗·都铎·琼斯（Paul Tudor Jones）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用潜在回报与风险比、长期均线和止损纪律检查交易设想。",
    "materials": "提供计划价格、退出水平、允许亏损、200 日价格历史和流动性。",
    "example": "根据已给数据核算 5:1 的假设能否成立，标出均线和不摊平的失效条件。",
    "output": "交付回报风险比、趋势条件和组合损失压力测试。",
    "limits": "跳空和滑点可能使实际亏损超出事前风险，历史阈值不能保证执行。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "peter-lynch-perspective": {
    "kind": "skill",
    "name": "彼得·林奇（Peter Lynch）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "先定股票类别，再用两分钟论点和可核验指标检查个股。",
    "materials": "提供业务类型、盈利驱动、增速、估值和一手观察。",
    "example": "判断处于行业复苏的零售商属于周期股还是成长股，并写两分钟论点。",
    "output": "交付分类、核心指标、PEG 适用性与论点失效线索。",
    "limits": "一次性或负增长会扭曲 PEG，消费者熟悉度不能替代财务分析。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "philip-fisher-perspective": {
    "kind": "skill",
    "name": "菲利普·费雪（Philip Fisher）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用多方一手证据检验成长公司的质量与持续性。",
    "materials": "提供客户、渠道、供应商等已取得的材料，以及研发和长期增长指标。",
    "example": "按成长股十五条整理一家设备公司的客户留存和研发有效性证据。",
    "output": "交付各检查项的证据与冲突、待访谈问题和反证。",
    "limits": "单一访谈易受样本偏差影响，未取得的访谈保留问题与证据缺口。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "prem-watsa-perspective": {
    "kind": "skill",
    "name": "普雷姆·瓦特萨（Prem Watsa）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "检查保险浮存金成本、集中风险和尾部保护是否支持复利。",
    "materials": "提供承保损益、浮存金规模、赔付期限、投资资产与对冲成本。",
    "example": "估计险企不同赔付假设下的浮存金成本及对冲拖累。",
    "output": "交付承保与投资分解、逆周期配置逻辑和压力情景。",
    "limits": "须区分真实承保利润和准备金调整，缺赔付口径时不能比较资金成本。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "qiu-guolu-perspective": {
    "kind": "skill",
    "name": "邱国鹭",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "从行业格局与定价权出发，检查龙头企业能否在便宜价格下提供价值。",
    "materials": "提供份额、价格变化、竞争成本、盈利与估值历史。",
    "example": "比较两家成熟行业龙头，核验哪家的提价能传导到利润。",
    "output": "交付行业格局、定价能力证据、买价敏感性和价值陷阱反证。",
    "limits": "龙头地位会变化，低估值需要结合结构性风险核验。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "ray-dalio-perspective": {
    "kind": "skill",
    "name": "瑞·达利欧（Ray Dalio）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用债务周期、去杠杆与风险平衡分析宏观和组合。",
    "materials": "提供债务、利率、信贷、增长、通胀及资产风险贡献相关数据。",
    "example": "比较通胀持续与衰退两种情景下债务压力及组合风险变化。",
    "output": "交付周期位置假设、政策路径和各类资产风险贡献。",
    "limits": "历史相关性可能发生变化，风险预算依赖波动、相关性和杠杆约束。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "seth-klarman-perspective": {
    "kind": "skill",
    "name": "赛思·克拉曼（Seth Klarman）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "以永久损失、安全边际、可选现金和事件走向审视资产。",
    "materials": "提供保守价值、兑现事件、债权顺序、流动性和可选方案。",
    "example": "比较持有现金与等待并购完成的下行，列出交易失败后的剩余价值。",
    "output": "交付下行情景、损失边界、价值兑现条件和现金机会成本。",
    "limits": "事件概率须由证据支持，报价波动不能替代永久损失分析。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "stanley-druckenmiller-perspective": {
    "kind": "skill",
    "name": "斯坦利·德鲁肯米勒（Stanley Druckenmiller）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "结合流动性和市场内部结构检查趋势与撤销条件。",
    "materials": "提供政策与流动性、市场宽度、领先资产、价格和风险限额。",
    "example": "检查流动性改善与小盘股走强是否在同一时期确认某个宏观判断。",
    "output": "交付流动性假设、市场确认、冲突信号和认错条件。",
    "limits": "宽度与价格可以背离，缺证据时保留多个情景，不从趋势推定仓位规模。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "taleb-perspective": {
    "kind": "skill",
    "name": "纳西姆·塔勒布（Nassim Nicholas Taleb）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用非对称风险、反脆弱和利益共担检查尾部暴露。",
    "materials": "提供损益曲线、极端情景、谁承担损失以及退出和减少暴露的选择。",
    "example": "对使用杠杆的策略做尾部压力测试，判断波动变大时谁受益。",
    "output": "交付损失上限、凸性条件、激励与可删除的脆弱环节。",
    "limits": "罕见事件概率通常难以估计，应区分可承受冲击、从冲击受益和损失不可逆。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "walter-schloss-perspective": {
    "kind": "skill",
    "name": "沃尔特·施洛斯（Walter Schloss）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用资产折价、低债务和分散寻找下跌保护。",
    "materials": "提供调整前后账面价值、债务与担保、价格和候选组合约束。",
    "example": "筛查三家公司净资产折价，减记难变现资产后重算折价。",
    "output": "交付资产折价、负债压力和分散假设。",
    "limits": "账面价值可能含无法变现的资产，不能只凭低市净率推定本金安全。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "warren-buffett-perspective": {
    "kind": "skill",
    "name": "沃伦·巴菲特（Warren Buffett）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用能力圈、护城河、管理层和价格评估企业长期价值。",
    "materials": "提供分部盈利、资本开支、定价或留存、资本配置历史和当前估值。",
    "example": "比较两家公司在提价和投入资本回报方面的证据，估计保守所有者收益。",
    "output": "交付竞争优势与持续条件、所有者收益假设、安全边际和反例。",
    "limits": "会计利润不能直接代替所有者收益，优势的持续性与价格应分别验证。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "william-oneil-perspective": {
    "kind": "skill",
    "name": "威廉·欧奈尔（William J. O’Neil）",
    "category": "投资大师 · 国外",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用 CAN SLIM 核对增长质量、市场方向、相对强度及放量突破。",
    "materials": "提供截至决策时点的日线与周线、可比成交量、基准与板块表现、已披露的可比 EPS 和营收。",
    "example": "判断成长股是否仍在有效买入区，并列出试仓、加仓和退出的条件。",
    "output": "交付动作、支持与反证、枢轴与实际成交价、风险线及复核条件。",
    "limits": "历史判断使用当时可得数据。规则数字需核对版本口径，跳空及流动性会影响成交。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "zhang-lei-perspective": {
    "kind": "skill",
    "name": "张磊",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用研究驱动的方法评估动态护城河和长期价值创造。",
    "materials": "提供商业模式演进、价值链、客户结果、再投资与管理层材料。",
    "example": "检查一家平台两次业务转型后是否仍为客户创造可度量价值。",
    "output": "交付价值创造机制、动态竞争优势、再投资质量和长期里程碑。",
    "limits": "长期叙事要对应经营证据，增长规模不能单独证明护城河。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "zhou-jintao-perspective": {
    "kind": "skill",
    "name": "周金涛",
    "category": "投资大师 · 国内",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用康波、地产、中周期和库存周期的嵌套检查资产阶段。",
    "materials": "提供可按发布日期排序的长周期历史、地产、库存、信用和资产数据。",
    "example": "从库存与地产的不同频率指标分析某资产当前可能所处相位。",
    "output": "交付各层周期证据、相位冲突、边界与更新条件。",
    "limits": "周期长度不固定，样本定义和结构变化会改变推断，不能给出精确买卖日期。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "market-commentary-workflow": {
    "kind": "workflow",
    "name": "市场资料筛选与解读交付",
    "category": "研究流程",
    "inputs": [
      {
        "name": "question",
        "label": "对象、期间与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [],
    "purpose": "把市场资料获取、来源核对和解读交付串成同一任务。",
    "materials": "指定市场、交易时点、覆盖指数和简报格式，注明可用资料。",
    "example": "准备指定交易日 A 股信息快照，校对后交付市场解读 HTML。",
    "output": "先准备并筛选快照，再核对出处，完成市场解读并验证文件。",
    "limits": "数据快照由父 Agent 依原生审批取得；资料解读和市场解读须分别通过准入。",
    "steps": [
      {
        "title": "资料准备",
        "tools": [
          "get_financial_news"
        ]
      },
      {
        "title": "来源核对",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "document-reading"
      },
      {
        "title": "分析与交付",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "market-commentary"
      }
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "fund-research-workflow": {
    "kind": "workflow",
    "name": "基金资料准备与受限评价",
    "category": "研究流程",
    "inputs": [
      {
        "name": "question",
        "label": "对象、期间与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [],
    "purpose": "在可用净值和基金资料有限时作有边界的评价并生成交付件。",
    "materials": "提供基金代码、份额、期间、基准和已有净值、分红与持仓。",
    "example": "对候选基金近一年净值做可比评价，说明缺失的持仓数据，交付 XLSX。",
    "output": "核对资料清单及净值覆盖，再调用关联基金评价并检查文件。",
    "limits": "工具授权和关联技能分别验收。缺分红或持仓时收窄结论。",
    "steps": [
      {
        "title": "资料准备",
        "tools": [
          "get_fund_detail"
        ]
      },
      {
        "title": "来源核对",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "document-reading"
      },
      {
        "title": "分析与交付",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "fund-evaluation"
      }
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "company-research-workflow": {
    "kind": "workflow",
    "name": "公司资料研究与报告交付",
    "category": "研究流程",
    "inputs": [
      {
        "name": "question",
        "label": "对象、期间与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [],
    "purpose": "从上传材料和有来源的补充资料走到完整公司专题。",
    "materials": "给出证券、期间、原件、需要的公司研究章节和交付格式。",
    "example": "从上传年报和已给公告整理公司 A 本年经营专题，交付 DOCX。",
    "output": "先确认公司身份与材料，再核对证据和口径，最终生成并检查报告。",
    "limits": "`web_search` 仅作有来源的补充；资料解读及公司研究的实际准入须分别通过。",
    "steps": [
      {
        "title": "资料准备",
        "tools": [
          "web_search"
        ]
      },
      {
        "title": "来源核对",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "document-reading"
      },
      {
        "title": "分析与交付",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "company-research"
      }
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "report-production-workflow": {
    "kind": "workflow",
    "name": "报告项目资料准备与文件交付",
    "category": "研究流程",
    "inputs": [
      {
        "name": "question",
        "label": "对象、期间与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [],
    "purpose": "按锁定报告项目的模板、底稿和数据配方准备资料和交付文件。",
    "materials": "提供项目版本、适用模板、原件、数据配方、报告对象与实际输出。",
    "example": "为已锁定的季度公司项目生成报告与底表，先检查共用资料的期间。",
    "output": "先形成共享资料，再核对来源，按模板走关联公司研究与文件检查。",
    "limits": "项目、模板和底稿须先对齐；每种文件都应实际生成并可打开，未执行步骤保留状态。",
    "steps": [
      {
        "title": "资料准备",
        "tools": [
          "web_search"
        ]
      },
      {
        "title": "来源核对",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "document-reading"
      },
      {
        "title": "分析与交付",
        "tools": [
          "research_run_script"
        ],
        "skill_id": "company-research"
      }
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "socratic-clarification": {
    "kind": "method",
    "name": "苏格拉底澄清",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "找出足以改变结论的需求歧义。",
    "materials": "提供原始问题、已知约束和表面矛盾点。",
    "example": "我说「最稳健的基金」时，是指最低波动、最大回撤最小，还是本金损失可控？",
    "output": "列关键歧义，提出最少的有效问题，记录确认后的可检验边界。",
    "limits": "目标和约束已确定时可直接执行。检查每个澄清是否会改变后续决策。",
    "procedure": [
      "列出关键歧义",
      "逐项提出最小澄清问题",
      "确认可检验的任务边界"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "dual-layer-explanation": {
    "kind": "method",
    "name": "双层解释",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "为决策者和复核者分别提供可独立阅读的解释。",
    "materials": "提供受众、所需决策、底层数据与一致的时间和单位口径。",
    "example": "先用三句话解释毛利下滑，再给复核者同比和分部贡献计算。",
    "output": "先给结论层，再给证据与机制层，核对两层数字和条件。",
    "limits": "用户只需一层短答时不必展开。验收两层结论和证据一致。",
    "procedure": [
      "先给决策层结论",
      "再给证据与机制层解释",
      "对齐两层口径"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "reverse-engineering": {
    "kind": "method",
    "name": "逆向拆解",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "从有材料可观察的结果反推产生它的机制。",
    "materials": "提供目标结果、原案例、对照样本或流程记录。",
    "example": "从两份已发布的高质量报告反推其来源核对流程，并找一个失败对照。",
    "output": "拆出结构、决定变量、可迁移机制和待验证因果。",
    "limits": "只有成果标签时缺乏可验证材料。外观相似不足以证明机制。",
    "procedure": [
      "界定目标结果",
      "拆出结构与关键选择",
      "验证因果而非模仿表象"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "horizontal-vertical-analysis": {
    "kind": "method",
    "name": "横纵分析",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "同时比较不同对象和同一对象的变化。",
    "materials": "提供多对象、多期观察及统一字段定义和单位。",
    "example": "比较三个行业近四季库存变化，解释两个序列在同一季度的断点。",
    "output": "统一对象口径，建立时间线，解释对象间差异及断点。",
    "limits": "只有单对象单时点时无需横纵分析。不可比口径和时间断点需明确。",
    "procedure": [
      "统一横向口径",
      "建立纵向时间线",
      "解释交叉差异与断点"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "fact-checking": {
    "kind": "method",
    "name": "事实核查",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "核对会影响结论的陈述、数字和时序。",
    "materials": "给出独立可核对的主张、出处、发布日期和已知反证。",
    "example": "查核「上季收入增长 20%」是否为合并口径、哪个披露期及是否经追溯。",
    "output": "逐条记录支持、反证和未决项，区分一手与二手来源。",
    "limits": "没有事实主张的创意任务不启用。验收时核对一手出处、时间和口径。",
    "procedure": [
      "拆分可核查主张",
      "区分一手与二手来源",
      "记录支持、反证和未决项"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "expert-perspectives": {
    "kind": "method",
    "name": "专家视角",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用互补的专业约束检查复杂决策。",
    "materials": "提供决策问题、涉及的约束、可用证据和可区分的专业角色。",
    "example": "让运营、会计和客户视角分别审视合同收费变更，再找出冲突点。",
    "output": "交付各视角判断、盲点、冲突以及能决定冲突的证据。",
    "limits": "结论已由单一专业约束确定时无需增加视角。视角分析不能充作真实专家证词。",
    "procedure": [
      "选择互补专家角色",
      "分别给出判断与盲点",
      "综合冲突而不投票平均"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "first-principles": {
    "kind": "method",
    "name": "第一性原理",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "从基础事实和不可变约束重建解释。",
    "materials": "提供目标、硬约束、可验证事实及待挑战的惯例。",
    "example": "不采用行业准备时长，从吞吐、排队、交接和返工重算处理上界。",
    "output": "列明其余假设，从约束推导候选解释和可检查预测。",
    "limits": "成熟标准流程已足够时无需重建。验收各推导环节可用证据检查。",
    "procedure": [
      "剥离惯例假设",
      "列出不可约束事实",
      "从约束重建候选解释"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "cross-domain-transfer": {
    "kind": "method",
    "name": "跨域迁移",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "检验其他领域的成熟机制能否迁移。",
    "materials": "提供源机制、目标问题、结构对应、差异与实施约束。",
    "example": "检验制造业的在制品限制是否可用于研究积压，明确吞吐与质量的对应。",
    "output": "列源机制、逐项映射、无法映射的约束和失效条件。",
    "limits": "只有表面相似或修辞时缺乏迁移基础，尤其要检查反馈结构。",
    "procedure": [
      "抽取源领域机制",
      "建立结构映射",
      "标出迁移失效条件"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "steelman-comparison": {
    "kind": "method",
    "name": "钢人比较",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "构造相互竞争方案的最强论证并公平比较。",
    "materials": "提供至少两个候选、同一决策问题、评估维度和各方证据。",
    "example": "用同一资本、现金流和风险约束比较扩产与回购的最强理由。",
    "output": "交付各方最强论点、共同判断标准和能改变选择的证据。",
    "limits": "仅一个候选且无需反证时不必使用。对每方应用相同证据标准。",
    "procedure": [
      "为各方构造最强论证",
      "统一评价维度",
      "找出决定胜负的证据"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "minimal-experiment": {
    "kind": "method",
    "name": "最小实验",
    "category": "推理方法",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "设计低成本可逆试验，降低关键判断的不确定性。",
    "materials": "提供可证伪假设、样本、成本、可观察指标、停止点与读数阈值。",
    "example": "用十个已知报告测试新分类口径，事前约定准确率和人工复核阈值。",
    "output": "交付实验条件、成功和停止判据、读数和下一步决策。",
    "limits": "缺可观察指标或行动不可逆时不适用。待执行计划应标为计划。",
    "procedure": [
      "定义最小可证伪假设",
      "限定样本、成本与停止条件",
      "预先规定读数与下一步"
    ],
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-position-risk": {
    "kind": "skill",
    "name": "持仓排雷（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "核验持仓覆盖，并将已获准事件与风险窗口连接。",
    "materials": "在持仓排雷场景选持仓、风险、解禁、内部人变动资料，声明截止日和覆盖范围。",
    "example": "对已有组合和未来 30 天窗口汇总已验证的解禁及风险事件。",
    "output": "交付已知和未知权重、缺权重计数、已连接或未连接事件及来源。",
    "limits": "覆盖是输入声明。无匹配事件不能当作无风险，未覆盖证券须显示。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-expectation-gap": {
    "kind": "skill",
    "name": "预期差（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "比较经资格核验的实际或指引同历史预期。",
    "materials": "选择同证券、报告期、指标、币种的披露和披露前快照。",
    "example": "比较实际 EPS 与财报前的已授权一致预期，检查两者时间。",
    "output": "交付可比记录、差异、比较数量和不合格样本。",
    "limits": "无可用历史快照时保留缺口，不生成 surprise score。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-short-sentiment": {
    "kind": "skill",
    "name": "短线情绪（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "按明确分层对符合资格的短线记录作计数。",
    "materials": "选已授权的计数记录、观察时段和分层口径，列明资金与席位覆盖。",
    "example": "对所选日和证券池按分层汇总可核验记录，标记缺失类别。",
    "output": "交付分层计数、覆盖、剔除项和来源。",
    "limits": "当前只算计数；资金、席位和情绪评分没有计算口径。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-research-prep": {
    "kind": "skill",
    "name": "调研前置（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "对选定的调研材料原件与版本作确定性去重。",
    "materials": "从调研前置场景选择原件、版本、已知转载关系和时间截止点。",
    "example": "提交同一公告原版、修订版和转载，列出版本差异与转载延迟。",
    "output": "按字节哈希分组，交付版本数、来源和可验证的转载时差。",
    "limits": "字节不同的近义内容不能认定重复。提问和情绪判读须另用获准的研究流程。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-event-review": {
    "kind": "skill",
    "name": "事件复盘（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "用给定交易日历把一个事件映射到适用交易日。",
    "materials": "提供原始事件时间、市场日历与关联标的、基准的覆盖资料。",
    "example": "用交易日历定位非交易日发布公告对应的事件日。",
    "output": "交付对齐后的事件日、来源和缺失或拒绝记录。",
    "limits": "收益计算需要独立对照回执，当前受限输出到日期对齐为止。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-global-opinion": {
    "kind": "skill",
    "name": "海内外舆情（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "整理国内外舆情的原始来源、版本和转载关系。",
    "materials": "选择国内外原文和版本、发布时间及已知的转载指向。",
    "example": "对同一事件的境内外原文做版本去重，列出转载延迟和覆盖缺口。",
    "output": "交付版本分组、原文定位和时间线。",
    "limits": "仅凭字节去重和已知转载关系无法认定立场，更不会生成舆情评分。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-valuation-check": {
    "kind": "skill",
    "name": "估值体检（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "在同口径估值样本里标示当前估值的经验位置。",
    "materials": "选择估值样本、当前观察值、指标口径和截止日期。",
    "example": "比较某证券当前 PE TTM 与同口径合格历史样本。",
    "output": "交付样本数、当前值和并列分位区间 `[count_less/n, count_less_or_equal/n]`。",
    "limits": "经验分位是样本描述，不代表回报概率。估值口径不一致的样本需剔除。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-ownership-structure": {
    "kind": "skill",
    "name": "筹码结构（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "汇总经授权的已披露持有人子集。",
    "materials": "选同证券和报告期的持股披露、流通盘及披露覆盖，说明重叠假设。",
    "example": "按报告期汇总已披露的股份数，核对持有人重复与流通盘口径。",
    "output": "交付已披露股份、报告期汇总和在条件成立时的占比。",
    "limits": "持有人互斥性为声明，未覆盖部分不能外推，基金穿透仍需独立对照回执。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "research-pack-earnings-preview": {
    "kind": "skill",
    "name": "财报季前瞻（确定性核验）",
    "category": "研究组合包",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script"
    ],
    "default_formats": [],
    "data_requirements": [],
    "purpose": "跟踪预期名单的实际披露进度并比较合格历史预期。",
    "materials": "选报告期、预期证券集合、日历、实际或指引与历史预期。",
    "example": "统计本财报季已披露数，再对确有披露前快照的公司比较差异。",
    "output": "交付预期及实际数量、披露占比和符合资格的对照记录。",
    "limits": "日历不是概率，缺历史预期时不造差值，增长监控仍需独立对照回执。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "owned-company-evidence": {
    "kind": "skill",
    "name": "公司资料核验",
    "category": "资料研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与已选材料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_read_source",
      "research_run_script",
      "research_check_quality"
    ],
    "default_formats": [
      "html",
      "docx"
    ],
    "data_requirements": [],
    "purpose": "核验已选公司原件和可复算财务观察。",
    "materials": "在公司资料核验场景中选择原件版本、证券及财务期间，确认币种和单位。",
    "example": "核对年报与更新公告的收入、净利和增速，标注零基数项目。",
    "output": "交付原件定位、期间与口径核验、由 observations 与 `report_plan` 复算的数字及待补资料。",
    "limits": "负增长保留方向，零或负基数不推造百分比。缺业务、竞争或估值原件时对应章节保留缺口。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "owned-news-evidence": {
    "kind": "skill",
    "name": "新闻事实与条件传导",
    "category": "资料研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与已选材料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_read_source",
      "research_run_script",
      "research_check_quality"
    ],
    "default_formats": [
      "html",
      "docx"
    ],
    "data_requirements": [],
    "purpose": "核验已取得新闻原文，随后分析条件传导与替代解释。",
    "materials": "选新闻事实与条件传导场景，提供已取原文、地域、关注事件及截止时点。",
    "example": "从已选原文确认政策的发布时间和适用范围，列出后续能够推翻传导假设的信号。",
    "output": "交付事实和出处、覆盖说明、条件路径和反证。",
    "limits": "CLS 仅为有限最新快照，先截取 `limit` 再做子串过滤。缺原文只记录标题线索，不推断发生概率。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "owned-research-prep": {
    "kind": "skill",
    "name": "调研材料准备",
    "category": "资料研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与已选材料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_read_source",
      "research_run_script",
      "research_check_quality"
    ],
    "default_formats": [
      "html",
      "docx"
    ],
    "data_requirements": [],
    "purpose": "从已选原件整理调研准备材料并识别冲突。",
    "materials": "选调研材料准备场景，选择原件版本、调研对象、关注问题及需要覆盖的期间。",
    "example": "对比上传的三份纪要和公告，列出需要向公司核实的产能和客户问题。",
    "output": "复用原件版本去重结果，交付原文位置、覆盖、冲突、缺口及由 DSH 据原文生成的问题。",
    "limits": "没有访谈材料时仅产出问题及资料缺口，不生成虚构回答或声称完成访谈。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "available",
      "admitted": true,
      "missing": [],
      "omitted_sections": []
    }
  },
  "stock-resonance-analysis": {
    "kind": "skill",
    "name": "个股多维共振分析",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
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
      "get_stock_risk_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_snapshot",
        "dataset": "quotes",
        "required": false,
        "omit_sections": [
          "实时行情快照补充"
        ]
      },
      {
        "capability": "market_activity",
        "dataset": "fund_flow",
        "required": false,
        "omit_sections": [
          "个股资金筹码实时补充"
        ]
      }
    ],
    "purpose": "将个股投资逻辑按基本面、行业景气度、资金筹码、政策催化、情绪题材、量化技术与系统性风险七个维度分立核验并研判共振结构。",
    "materials": "目标股票代码或名称、关注周期、已有财报/公告/盘口/新闻线索或当前会话授权的 DataHub 只读数据。",
    "example": "对 600519.SH 做七维共振拆解，区分当前是基本面驱动还是情绪/资金博弈，并给出证伪条件。",
    "output": "逐维方向判别（正向/中性/负向/待核验）、主导驱动归类、核心分歧清单与下一阶段可观测失效信号。",
    "limits": "严格区分事实、假设与未知，不凭记忆补造未查询的财务或资金数据，不构成下单指令。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_snapshot",
          "dataset": "quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        },
        {
          "capability": "market_activity",
          "dataset": "fund_flow",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时行情快照补充",
        "个股资金筹码实时补充"
      ]
    }
  },
  "multifactor-rotation-framework": {
    "kind": "skill",
    "name": "风格·行业·多因子轮动配置框架",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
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
      "get_global_fund_flows"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "风格与行业指数日频序列拉取"
        ]
      }
    ],
    "purpose": "整合风格轮动、行业景气拥挤度四象限、多因子轮动与 ETF 配置罗盘维度，输出透明的资产与行业轮动研究结论。",
    "materials": "分析截止日、比较基准及当前会话授权的宏观、风格指数、行业景气/拥挤度或 ETF 资金流数据。",
    "example": "结合当前利率趋势、ERP、行业拥挤度与 ETF 资金流，梳理未来一季度的风格倾向与行业优先/回避象限。",
    "output": "宏观状态 → 风格倾向 → 行业四象限 → 多因子与 ETF 映射链路，附截止日、冲突反例与失效条件。",
    "limits": "仅基于可核验数据与透明规则输出研究配置信号，不伪造未接入的外部模型得分或自动调仓指令。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "风格与行业指数日频序列拉取"
      ]
    }
  },
  "tech-capex-cycle": {
    "kind": "skill",
    "name": "科技周期与资本开支跟踪",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_assets",
      "get_stock_financials",
      "get_industry_classification",
      "get_industry_chain_metrics",
      "get_earnings_transcript",
      "search_announcements",
      "search_research_reports",
      "get_financial_news"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "多期资本开支与存货周转在线拉取"
        ]
      }
    ],
    "purpose": "跟踪云厂商与半导体资本开支周期、库存与稼动率、产品代际渗透率与估值弹性。",
    "materials": "目标科技子赛道或核心标的代码、分析窗口及当前会话授权的财务、产业链与纪要数据。",
    "example": "跟踪当前 AI 算力与半导体设备资本开支周期，对比龙头存货周转、稼动率与估值弹性。",
    "output": "周期定位结论、资本开支与库存证据表、产业链弹性对比与证伪清单。",
    "limits": "依赖公开财务、纪要与授权产业链数据，缺口如实标注，不虚构未披露订单指引。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "多期资本开支与存货周转在线拉取"
      ]
    }
  },
  "manufacturing-capacity-cycle": {
    "kind": "skill",
    "name": "制造产能周期与格局出清",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_assets",
      "get_stock_financials",
      "get_industry_classification",
      "get_industry_chain_metrics",
      "get_stock_flow_margin",
      "search_announcements",
      "search_research_reports",
      "get_financial_news"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "在建工程与资本开支多期拉取"
        ]
      }
    ],
    "purpose": "分析制造业与新能源行业的在建工程周期、产能利用率、单位盈利与行业出清拐点。",
    "materials": "目标细分制造赛道、龙头与二三线样本及多期财务与公告数据。",
    "example": "拆解锂电与光伏主材龙头在建工程占比、现金流压力与单位盈利剪刀差，判断供给侧出清位置。",
    "output": "供给周期定位、龙头与二三线财务/单位盈利对比表、出清触发指标与证伪清单。",
    "limits": "区分名义产能与有效产能，不把单周价格反弹等同于周期反转。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "在建工程与资本开支多期拉取"
      ]
    }
  },
  "consumer-channel-pricing": {
    "kind": "skill",
    "name": "消费渠道库存与量价拆解",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_assets",
      "get_stock_financials",
      "get_industry_classification",
      "get_industry_chain_metrics",
      "get_economic_series",
      "get_earnings_transcript",
      "search_research_reports",
      "get_financial_news"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "预收款与现金流质量多期拉取"
        ]
      }
    ],
    "purpose": "拆解消费品与服务业的量价结构、批价与渠道库存周期、动销与预收款验证。",
    "materials": "目标消费品类或品牌代码、分析窗口及多期财报、合同负债与宏观消费数据。",
    "example": "对头部白酒品牌做量价结构拆解，并结合合同负债、收现比与批价趋势核验渠道库存位置。",
    "output": "量价拆解表、渠道库存与现金流核验表、情景假设与高频跟踪指标。",
    "limits": "如实区分终端真实动销与向渠道压货的表观增长，不脱离需求大盘外推提价。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "预收款与现金流质量多期拉取"
      ]
    }
  },
  "healthcare-pipeline-catalysts": {
    "kind": "skill",
    "name": "医药管线与集采催化跟踪",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_assets",
      "get_stock_financials",
      "search_announcements",
      "get_stock_holders_events",
      "get_industry_classification",
      "search_research_reports",
      "get_financial_news"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "研发投入与现金跑道在线拉取"
        ]
      }
    ],
    "purpose": "跟踪创新药与医疗器械的研发管线进度、临床读出与获批催化、医保谈判与集采降价影响。",
    "materials": "目标药企或器械公司代码、核心管线/产品信息及临床进展与政策公告。",
    "example": "梳理目标创新药企未来 12 个月关键临床读出与医保谈判节点，并核验现金跑道与集采敞口。",
    "output": "管线里程碑时间表、政策/集采影响评估、财务与现金跑道核验表及证伪节点。",
    "limits": "仅作投资研究与透明敏感性分析，不虚构精确 rNPV，不构成任何医疗建议。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "研发投入与现金跑道在线拉取"
      ]
    }
  },
  "commodity-supply-demand-curve": {
    "kind": "skill",
    "name": "周期品供需平衡与成本曲线",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_commodity_spot",
      "get_commodity_fundamentals",
      "get_futures_kline",
      "get_futures_positions",
      "get_stock_financials",
      "get_industry_chain_metrics",
      "get_economic_series",
      "get_financial_news"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "资源标的现金流与分红在线拉取"
        ]
      }
    ],
    "purpose": "构建大宗商品供需平衡表、行业成本曲线支撑、库存与期限结构及资源股股息定价分析。",
    "materials": "商品品种、定价基准、资源标的代码及现货/期货、库存与资源企业财报数据。",
    "example": "分析当前铜与煤炭的全球供需平衡、90 分位现金成本支撑及头部资源股的股息率安全边际。",
    "output": "供需平衡与库存证据表、成本曲线与标的盈利弹性测算、股息/估值锚与风险清单。",
    "limits": "不作短期期货高频交易建议，成本曲线与储量假设须标注来源与口径。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "资源标的现金流与分红在线拉取"
      ]
    }
  },
  "financials-nim-asset-quality": {
    "kind": "skill",
    "name": "金融息差资产质量与地产现金流",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_assets",
      "get_stock_financials",
      "get_bond_market_data",
      "get_bond_issuer_financials",
      "get_economic_series",
      "get_industry_classification",
      "search_announcements",
      "get_financial_news"
    ],
    "default_formats": [
      "docx",
      "html",
      "xlsx"
    ],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "金融与地产多期财报在线拉取"
        ]
      }
    ],
    "purpose": "拆解银行净息差与资产质量、险企利差与 NBV、券商杠杆及地产销售回款与债务现金流。",
    "materials": "目标金融或地产机构代码、同业样本及财报、国债利率曲线与信用/宏观金融序列。",
    "example": "对比主要国有行与股份行的净息差、不良与拨备覆盖率变化，结合国债收益率曲线评估 PB-ROE 与股息安全边际。",
    "output": "子行业核心指标对比表、利率/信用压力情景、股息与估值锚及风险清单。",
    "limits": "采用金融子行业专有报表口径，输出非个性化研究判断，不构成信贷或投保建议。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "金融与地产多期财报在线拉取"
      ]
    }
  },
  "macro-bubbles-crises-liquidity": {
    "kind": "skill",
    "name": "宏观四周期与流动性危机实证",
    "category": "宏观与资产",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_economic_series",
      "get_index_kline",
      "get_macro_allocation_signals"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "实时跨市场指数与 ERP 序列补充"
        ]
      }
    ],
    "purpose": "整合康波/库兹涅茨/朱格拉/基钦四周期、ERP 股债性价比、泡沫温度计与流动性枯竭实证。",
    "materials": "研究时点、宽基/利率/社融/IPO 节奏及外置 PIT 市场状态。",
    "example": "当前 A 股是否处于泡沫过热或流动性抽血阶段？总仓位应锁定在什么上限？",
    "output": "宏观四周期定位、泡沫温度与流动性结论、仓位硬约束与证伪条件。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时跨市场指数与 ERP 序列补充"
      ]
    }
  },
  "l1-l3-asset-allocation-and-fan-shield": {
    "kind": "skill",
    "name": "L1–L3 大类配置与电风扇降频实证",
    "category": "宏观与资产",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_macro_allocation_signals",
      "get_global_fund_flows"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "实时核心宽基与黄金国债 ETF 趋势补充"
        ]
      }
    ],
    "purpose": "基于严格 PIT 全历史扣成本回测的股/债/黄金/现金周频配置与电风扇降频保护。",
    "materials": "大盘状态、电风扇轮动速度、成长价值跷跷板及三档风险偏好要求。",
    "example": "当前电风扇速度较高，稳健/平衡/进攻三档组合应如何配置股债金现金比例？",
    "output": "周频大类配置矩阵、行业轮动频率护栏、衰减监控与调整纪律。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时核心宽基与黄金国债 ETF 趋势补充"
      ]
    }
  },
  "flow-hot-money-and-metaphysics": {
    "kind": "skill",
    "name": "游资龙虎榜与玄学情绪实证",
    "category": "市场",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_board",
      "get_stock_flow_margin",
      "get_stock_quote"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_activity",
        "dataset": "fund_flow",
        "required": false,
        "omit_sections": [
          "实时涨停池与龙虎榜资金流补充"
        ]
      }
    ],
    "purpose": "基于 2015–2026 全市场龙虎榜实证的游资画像与无主线玄学字辈退潮识别。",
    "materials": "标的龙虎榜明细、流通市值、换手率与同期市场主线宽度。",
    "example": "该票连续上龙虎榜且伴随题材字辈跟风，当前处于接力发酵还是派发退潮？",
    "output": "游资资金画像、筹码承接与玄学聚集警报、短线博弈止盈止损纪律。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_activity",
          "dataset": "fund_flow",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时涨停池与龙虎榜资金流补充"
      ]
    }
  },
  "sector-divergence-recovery": {
    "kind": "skill",
    "name": "同赛道大跌走势三分法实证",
    "category": "行业与主题",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_stock_financials",
      "get_industry_classification"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "个股回撤区间与同业相对强弱补充"
        ]
      }
    ],
    "purpose": "针对大幅回撤（>=30%）个股，基于当下 PIT 业绩、估值锚与筹码压制给出强反/死猫跳/阴跌三分概率。",
    "materials": "回撤区间、最新已披露财报增速、估值分位与上方套牢盘比例。",
    "example": "该赛道龙头高位回撤 40% 后，更接近强反新高、弱反弹还是持续阴跌？",
    "output": "三分概率评估、核心区分因子核验与右侧确认/回避清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "个股回撤区间与同业相对强弱补充"
      ]
    }
  },
  "industry-cycle-lead-lag": {
    "kind": "skill",
    "name": "行业周期股价领先现货实证",
    "category": "行业与主题",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_commodity_spot",
      "get_index_kline",
      "get_industry_classification"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万行业与商品主连最新走势补充"
        ]
      }
    ],
    "purpose": "基于商品期货主连与申万行业全历史交叉相关，量化周期股价领先现货月数与阶段选股锚。",
    "materials": "目标商品/产业链品种、期货/现货价格与板块指数走势。",
    "example": "当前铜、锂或生猪价格处于周期什么阶段？股价一般领先现货几个月拐点？",
    "output": "领先滞后月数实证、周期阶段映射与细分龙头选股锚。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万行业与商品主连最新走势补充"
      ]
    }
  },
  "indicator-chip-distribution": {
    "kind": "skill",
    "name": "筹码峰分布纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_stock_flow_margin"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "最新日线换手率与筹码峰更新"
        ]
      }
    ],
    "purpose": "纯粹从 RWB F5 筹码峰模型评估获利盘、套牢压制、90% 集中度与筹码出清胜率。",
    "materials": "个股日线换手序列与当前筹码峰分布快照。",
    "example": "当前个股上方套牢压制是否过重？筹码集中度是否支持突破？",
    "output": "筹码获利/套牢/集中度诊断、历史胜率对照与解套抛压警示。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "最新日线换手率与筹码峰更新"
      ]
    }
  },
  "indicator-bollinger-bands": {
    "kind": "skill",
    "name": "布林带 BOLL(20,2) 纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "最新日线布林带轨道重算"
        ]
      }
    ],
    "purpose": "纯粹从 BOLL(20,2) 带宽缩口变盘、开口加速、中轨支撑与下轨阴跌评估历史胜率。",
    "materials": "个股日线收盘序列及 BOLL(20,2) 轨道位置。",
    "example": "该股布林带极度缩口后放量站上中轨，牛熊不同环境下的历史胜率如何？",
    "output": "布林轨道形态归类、不同大盘环境下的胜率/盈亏比与风控位。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "最新日线布林带轨道重算"
      ]
    }
  },
  "indicator-macd": {
    "kind": "skill",
    "name": "MACD(12,26,9) 纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "最新日线 MACD 序列重算"
        ]
      }
    ],
    "purpose": "1:1 复刻 RWB F5 MACD(12,26,9) 参数，量化零轴上二次金叉、水上翻红与水下底背离胜率。",
    "materials": "个股日线序列与 MACD(12,26,9) 指标状态。",
    "example": "当前出现零轴上二次金叉，结合大盘状态历史 20/60 日胜率表现如何？",
    "output": "MACD 纯视角信号诊断、牛/震荡/熊市条件概率与失效边界。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "最新日线 MACD 序列重算"
      ]
    }
  },
  "indicator-kdj-rsi-bias": {
    "kind": "skill",
    "name": "KDJ / RSI / BIAS 摆动指标实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "最新日线摆动指标重算"
        ]
      }
    ],
    "purpose": "1:1 复刻 RWB F5 KDJ(9,3,3)、RSI(6,12,24) 与 BIAS(6,12,24) 量化短线超买超卖边界。",
    "materials": "个股近期日线序列与摆动指标读数。",
    "example": "短线连续拉升后 RSI/BIAS 高位钝化，是否触发超买止盈警戒？",
    "output": "摆动指标极值判定、牛熊适用边界与短线反抽/回调纪律。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "最新日线摆动指标重算"
      ]
    }
  },
  "indicator-ma-ribbon-obv": {
    "kind": "skill",
    "name": "均线系统与 OBV/VR 量能实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "最新日线均线簇与 OBV 序列重算"
        ]
      }
    ],
    "purpose": "1:1 复刻 RWB F5 MA5–250 与 OBV/VR 量能体系，量化均线粘合发散、回踩 MA20 与量能先行胜率。",
    "materials": "个股日线量价序列与各周期均线排列状态。",
    "example": "股价回踩 MA20 且 OBV 率先新高，属于有效多头回踩还是假突破？",
    "output": "均线结构与量能配合诊断、历史胜率对照与破位止损参考。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "最新日线均线簇与 OBV 序列重算"
      ]
    }
  },
  "pattern-long-flat-and-breakout-library": {
    "kind": "skill",
    "name": "全谱系 42 形态历史概率库实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "最新日线形态触发检测"
        ]
      }
    ],
    "purpose": "基于严格 PIT 全历史扫描的 42 种底部潜伏、趋势突破、涨停反包与顶部预警形态概率库。",
    "materials": "个股近期 K 线形态特征或 PIT 触发形态列表。",
    "example": "长横盘叠加间歇试盘涨停或 VCP 收敛突破，在全市场 PIT 样本中的胜率与盈亏比是多少？",
    "output": "命中形态概率卡（N/20日与60日胜率/触及成功与失败率/样本外稳定性）与实战规则。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "最新日线形态触发检测"
      ]
    }
  },
  "cycle-ai-semiconductor-optical": {
    "kind": "skill",
    "name": "硬科技周期与双链分化实证",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "硬科技龙头行情与中观景气补充"
        ]
      }
    ],
    "purpose": "硬科技周期与海外链/国产链分化实证（半导体/存储/光模块/AI），量化资本开支与股价领先关系。",
    "materials": "硬科技细分环节、龙头财报与产业链景气指标。",
    "example": "光模块与国产半导体当前处于哪一阶段？海外算力链与国产替代链如何分化？",
    "output": "硬科技周期阶段定位、双链景气对比与核心观察/证伪指标。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "硬科技龙头行情与中观景气补充"
      ]
    }
  },
  "cycle-energy-materials-lithium": {
    "kind": "skill",
    "name": "能源与中游材料周期实证",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_commodity_spot",
      "get_stock_kline",
      "get_stock_financials"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "能源材料现货与标的走势补充"
        ]
      }
    ],
    "purpose": "能源与中游材料周期实证（原油/煤炭/钢铁/碳酸锂），结合期货与股价领先关系指导阶段选股。",
    "materials": "能源/材料品种价格、库存/资本开支与代表龙头行情。",
    "example": "碳酸锂与煤炭当前分别处于周期底部的产能出清还是盈利扩张期？",
    "output": "品种周期定位、股价领先窗口与阶段选股纪律。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "能源材料现货与标的走势补充"
      ]
    }
  },
  "cycle-gold-precious-metals": {
    "kind": "skill",
    "name": "黄金与有色金属周期实证",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_commodity_spot",
      "get_economic_series",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "黄金有色现货与关联标的走势补充"
        ]
      }
    ],
    "purpose": "黄金与有色金属周期实证（实际利率、央行购金与铜金周期领先滞后法则）。",
    "materials": "黄金/铜现货期货、实际利率宏观指标与矿企走势。",
    "example": "黄金与铜矿板块在当前实际利率与央行购金格局下处于什么位置？",
    "output": "贵金属与工业金属周期定位、领先滞后锚与仓位节奏。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "黄金有色现货与关联标的走势补充"
      ]
    }
  },
  "cycle-hog-agriculture": {
    "kind": "skill",
    "name": "猪周期与农业周期实证",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_commodity_spot",
      "get_stock_kline",
      "get_stock_financials"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "生猪现货与养殖龙头行情补充"
        ]
      }
    ],
    "purpose": "猪周期与农业周期实证（能繁母猪产能去化、股价领先猪价现货与阶段标的选择）。",
    "materials": "能繁母猪存栏、生猪现货/期货价格与养殖公司头均估值。",
    "example": "生猪养殖板块当前是否已进入产能去化右侧？股价领先现货几个季度？",
    "output": "猪周期阶段判定、头均市值与成本锚及风险退出信号。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "生猪现货与养殖龙头行情补充"
      ]
    }
  },
  "fundamental-valuation-pe-pb-roe-dividend": {
    "kind": "skill",
    "name": "基本面估值与盈利修正实证",
    "category": "公司与业绩",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_financials",
      "get_stock_quote",
      "get_stock_consensus"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "financials",
        "dataset": "financials",
        "required": false,
        "omit_sections": [
          "多期财报与最新估值分位在线补充"
        ]
      }
    ],
    "purpose": "严格遵循财报公告日 available_at <= T，基于 PB-ROE、PE/PS 分位与股息率评估长期底仓价值。",
    "materials": "标的已公告财报、ROE/增速、分红率与当前估值水平。",
    "example": "在严格 PIT 口径下，当前 PE/PB-ROE 与股息率是否构成中长期安全垫？",
    "output": "基本面与估值安全垫评估、盈利修正信号与长期持有证伪底线。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "financials",
          "dataset": "financials",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "多期财报与最新估值分位在线补充"
      ]
    }
  },
  "chief-orchestrator-three-horizon-verdict": {
    "kind": "skill",
    "name": "首席投研总控裁决与多 Agent 路由",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_quote",
      "get_stock_kline",
      "get_stock_financials",
      "get_macro_allocation_signals",
      "get_stock_risk_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_snapshot",
        "dataset": "quotes",
        "required": false,
        "omit_sections": [
          "实时行情与市场温度快照补充"
        ]
      }
    ],
    "purpose": "按问题路由 1 行业 + 4 微观 + 宏观/策略/风控 Specialist 投委会，执行 L1/L3 一票否决并输出短/中/长三维度仓位止损指令。",
    "materials": "标的/行业问题、PIT 实证诊断与各专员席位结构化判词。",
    "example": "请路由对应投委会专员对中际旭创做短/中/长三维度实战裁决并给出风控止损位。",
    "output": "投委会路由清单、7 档综合状态、短/中/长三维度判词、三档仓位建议与逻辑证伪止损位。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）统计口径；外置 PIT 仓与在线数据按账号可用性自动降级，统计概率仅供投研参考。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_snapshot",
          "dataset": "quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "实时行情与市场温度快照补充"
      ]
    }
  },
  "sw1-cycle-agriculture": {
    "kind": "skill",
    "name": "农林牧渔行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「农林牧渔(801010.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「农林牧渔行业周期专员（SW1）」完成对应场景（农林牧渔行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-basic-chemicals": {
    "kind": "skill",
    "name": "基础化工行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「基础化工(801030.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「基础化工行业周期专员（SW1）」完成对应场景（基础化工行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-steel": {
    "kind": "skill",
    "name": "钢铁行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「钢铁(801040.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「钢铁行业周期专员（SW1）」完成对应场景（钢铁行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-nonferrous-metals": {
    "kind": "skill",
    "name": "有色金属行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「有色金属(801050.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「有色金属行业周期专员（SW1）」完成对应场景（有色金属行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-electronics": {
    "kind": "skill",
    "name": "电子行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「电子(801080.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「电子行业周期专员（SW1）」完成对应场景（电子行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-home-appliances": {
    "kind": "skill",
    "name": "家用电器行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「家用电器(801110.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「家用电器行业周期专员（SW1）」完成对应场景（家用电器行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-food-beverage": {
    "kind": "skill",
    "name": "食品饮料行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「食品饮料(801120.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「食品饮料行业周期专员（SW1）」完成对应场景（食品饮料行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-textiles-apparel": {
    "kind": "skill",
    "name": "纺织服饰行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「纺织服饰(801130.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「纺织服饰行业周期专员（SW1）」完成对应场景（纺织服饰行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-light-manufacturing": {
    "kind": "skill",
    "name": "轻工制造行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「轻工制造(801140.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「轻工制造行业周期专员（SW1）」完成对应场景（轻工制造行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-pharmaceuticals": {
    "kind": "skill",
    "name": "医药生物行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「医药生物(801150.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「医药生物行业周期专员（SW1）」完成对应场景（医药生物行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-utilities": {
    "kind": "skill",
    "name": "公用事业行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「公用事业(801160.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「公用事业行业周期专员（SW1）」完成对应场景（公用事业行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-transportation": {
    "kind": "skill",
    "name": "交通运输行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「交通运输(801170.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「交通运输行业周期专员（SW1）」完成对应场景（交通运输行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-real-estate": {
    "kind": "skill",
    "name": "房地产行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「房地产(801180.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「房地产行业周期专员（SW1）」完成对应场景（房地产行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-commercial-trade": {
    "kind": "skill",
    "name": "商贸零售行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「商贸零售(801200.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「商贸零售行业周期专员（SW1）」完成对应场景（商贸零售行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-social-services": {
    "kind": "skill",
    "name": "社会服务行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「社会服务(801210.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「社会服务行业周期专员（SW1）」完成对应场景（社会服务行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-conglomerates": {
    "kind": "skill",
    "name": "综合行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「综合(801230.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「综合行业周期专员（SW1）」完成对应场景（综合行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-building-materials": {
    "kind": "skill",
    "name": "建筑材料行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「建筑材料(801710.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「建筑材料行业周期专员（SW1）」完成对应场景（建筑材料行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-construction-decoration": {
    "kind": "skill",
    "name": "建筑装饰行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「建筑装饰(801720.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「建筑装饰行业周期专员（SW1）」完成对应场景（建筑装饰行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-power-equipment": {
    "kind": "skill",
    "name": "电力设备行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「电力设备(801730.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「电力设备行业周期专员（SW1）」完成对应场景（电力设备行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-defense-military": {
    "kind": "skill",
    "name": "国防军工行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「国防军工(801740.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「国防军工行业周期专员（SW1）」完成对应场景（国防军工行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-computers": {
    "kind": "skill",
    "name": "计算机行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「计算机(801750.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「计算机行业周期专员（SW1）」完成对应场景（计算机行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-media": {
    "kind": "skill",
    "name": "传媒行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「传媒(801760.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「传媒行业周期专员（SW1）」完成对应场景（传媒行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-communications": {
    "kind": "skill",
    "name": "通信行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「通信(801770.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「通信行业周期专员（SW1）」完成对应场景（通信行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-banking": {
    "kind": "skill",
    "name": "银行行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「银行(801780.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「银行行业周期专员（SW1）」完成对应场景（银行行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-nonbank-financials": {
    "kind": "skill",
    "name": "非银金融行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「非银金融(801790.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「非银金融行业周期专员（SW1）」完成对应场景（非银金融行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-automobiles": {
    "kind": "skill",
    "name": "汽车行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「汽车(801880.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「汽车行业周期专员（SW1）」完成对应场景（汽车行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-machinery": {
    "kind": "skill",
    "name": "机械设备行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「机械设备(801890.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「机械设备行业周期专员（SW1）」完成对应场景（机械设备行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-coal": {
    "kind": "skill",
    "name": "煤炭行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「煤炭(801950.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「煤炭行业周期专员（SW1）」完成对应场景（煤炭行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-petroleum-petrochem": {
    "kind": "skill",
    "name": "石油石化行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「石油石化(801960.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「石油石化行业周期专员（SW1）」完成对应场景（石油石化行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-environmental": {
    "kind": "skill",
    "name": "环保行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「环保(801970.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「环保行业周期专员（SW1）」完成对应场景（环保行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "sw1-cycle-beauty-care": {
    "kind": "skill",
    "name": "美容护理行业周期专员（SW1）",
    "category": "行业",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_index_kline",
      "get_industry_classification",
      "get_stock_financials",
      "get_industry_chain_metrics"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "index_data",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "申万一级行业最新指数走势补充"
        ]
      }
    ],
    "purpose": "申万一级行业「美容护理(801980.SI)」专属周期研判 Skill：覆盖供需驱动、大小周期、股价领先月数、选股排序与证伪清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「美容护理行业周期专员（SW1）」完成对应场景（美容护理行业周期专员、申万一级行业周期研判）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "index_data",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "申万一级行业最新指数走势补充"
      ]
    }
  },
  "etf-index-valuation-report": {
    "kind": "skill",
    "name": "ETF / 指数投价报告（国金 S09）",
    "category": "基金",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_economic_series",
      "get_global_fund_flows",
      "search_research_reports"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "ETF / 指数投价报告（国金 S09）在线行情与数据补充"
        ]
      }
    ],
    "purpose": "对照国金 PPTX S09 六章体系，消费 Option-A 统一仓与 research-wiki 生成 ETF/宽基与行业指数投价报告。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「ETF / 指数投价报告（国金 S09）」完成对应场景（ETF 指数投价报告、宽基与行业估值分位报告）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "ETF / 指数投价报告（国金 S09）在线行情与数据补充"
      ]
    }
  },
  "fund-six-module-analysis": {
    "kind": "skill",
    "name": "基金 6 模块深度分析（国金 S10）",
    "category": "基金",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_fund_detail",
      "get_fund_kline",
      "get_global_fund_flows",
      "search_research_reports"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "基金 6 模块深度分析（国金 S10）在线行情与数据补充"
        ]
      }
    ],
    "purpose": "对照国金 PPTX S10 六大模块框架，基于本地 PIT 基金仓/DataHub 与知识图谱输出公募基金深度分析。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「基金 6 模块深度分析（国金 S10）」完成对应场景（基金 6 模块深度分析、基金持仓与风格归因报告）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "基金 6 模块深度分析（国金 S10）在线行情与数据补充"
      ]
    }
  },
  "stock-review": {
    "kind": "skill",
    "name": "个股 7 章深度复盘（国金 S11）",
    "category": "公司",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_profile",
      "get_stock_kline",
      "get_stock_financials",
      "get_stock_holders_events",
      "get_stock_board",
      "search_announcements"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "个股 7 章深度复盘（国金 S11）在线行情与数据补充"
        ]
      }
    ],
    "purpose": "对照国金 PPTX S11 七章深度复盘体系，打通统一仓行情/财报/龙虎榜/威科夫/大师评分与 research-wiki Era 链。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「个股 7 章深度复盘（国金 S11）」完成对应场景（个股 7 章深度复盘、个股多维历史复盘）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "个股 7 章深度复盘（国金 S11）在线行情与数据补充"
      ]
    }
  },
  "earnings-comment": {
    "kind": "skill",
    "name": "财报业绩点评（国金 S12）",
    "category": "公司与业绩",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_financials",
      "search_announcements",
      "get_earnings_transcript",
      "read_research_report"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "财报业绩点评（国金 S12）在线行情与数据补充"
        ]
      }
    ],
    "purpose": "对照国金 PPTX S12 业绩点评框架，严守 PIT 披露日期并对接公告龙虎榜、research-wiki 与 Excel 三表底稿。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「财报业绩点评（国金 S12）」完成对应场景（财报业绩点评、业绩超预期与盈利预测调整）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "财报业绩点评（国金 S12）在线行情与数据补充"
      ]
    }
  },
  "indicator-kdj": {
    "kind": "skill",
    "name": "KDJ(9,3,3) 纯单指标实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "KDJ(9,3,3) 纯单指标实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 KDJ(9,3,3) 低位金叉、高位钝化与 J 值极端背离评估短线赔率与牛熊边界。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「KDJ(9,3,3) 纯单指标实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "KDJ(9,3,3) 纯单指标实证在线行情与数据补充"
      ]
    }
  },
  "indicator-rsi": {
    "kind": "skill",
    "name": "RSI(6,12,24) 强弱指标纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "RSI(6,12,24) 强弱指标纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 RSI(6,12,24) 超买超卖区、顶底背离与中轴 50 强弱分水岭诊断趋势动能。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「RSI(6,12,24) 强弱指标纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "RSI(6,12,24) 强弱指标纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-bias": {
    "kind": "skill",
    "name": "BIAS(6,12,24) 乖离率纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "BIAS(6,12,24) 乖离率纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从股价偏离均线的正负乖离率历史分位识别短期过热回归与恐慌超跌反抽。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「BIAS(6,12,24) 乖离率纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "BIAS(6,12,24) 乖离率纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-ma-ribbon": {
    "kind": "skill",
    "name": "均线簇 MA5–250 纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "均线簇 MA5–250 纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 MA5/10/20/60/120/250 多空排列、粘合发散与回踩支撑评估中长期趋势结构。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「均线簇 MA5–250 纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "均线簇 MA5–250 纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-obv": {
    "kind": "skill",
    "name": "OBV 能量潮纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "OBV 能量潮纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 OBV 能量潮先行创新高与量价背离识别主力隐蔽吸筹与高位派发。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「OBV 能量潮纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "OBV 能量潮纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-vr-volume-ratio": {
    "kind": "skill",
    "name": "VR(26) 成交量变异率纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "VR(26) 成交量变异率纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 VR 成交量变异率低位枯竭区（<70）与过热警戒区（>350）判断交投冷热极值。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「VR(26) 成交量变异率纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "VR(26) 成交量变异率纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-ema-expma": {
    "kind": "skill",
    "name": "EXPMA(12,50) 指数平滑均线实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "EXPMA(12,50) 指数平滑均线实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 EXPMA 金叉/死叉与快慢线斜率过滤震荡假突破并跟踪机构趋势段。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「EXPMA(12,50) 指数平滑均线实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "EXPMA(12,50) 指数平滑均线实证在线行情与数据补充"
      ]
    }
  },
  "indicator-dmi-adx": {
    "kind": "skill",
    "name": "DMI / ADX(14) 趋势强度纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "DMI / ADX(14) 趋势强度纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 +DI/-DI 交叉与 ADX 趋势强度阈值区分单边主升段与无趋势电风扇箱体。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「DMI / ADX(14) 趋势强度纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "DMI / ADX(14) 趋势强度纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-cci": {
    "kind": "skill",
    "name": "CCI(14) 顺势指标纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "CCI(14) 顺势指标纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 CCI 突破 +100 强势加速区与跌破 -100 超跌拐点捕捉极端波段起爆。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「CCI(14) 顺势指标纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "CCI(14) 顺势指标纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-wr-williams": {
    "kind": "skill",
    "name": "WR(10,6) 威廉指标纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "WR(10,6) 威廉指标纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从威廉指标高位钝化与 80–100 冰点反抽定位短线择时窗口。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「W&R(10,6) 威廉指标纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "WR(10,6) 威廉指标纯视角实证在线行情与数据补充"
      ]
    }
  },
  "indicator-atr-volatility": {
    "kind": "skill",
    "name": "ATR(14) 真实波幅与动态止损实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "ATR(14) 真实波幅与动态止损实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 ATR 真实波幅收敛识别变盘前夜，并基于 2×ATR 动态设定防洗盘止损位。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「ATR(14) 真实波幅与动态止损实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "ATR(14) 真实波幅与动态止损实证在线行情与数据补充"
      ]
    }
  },
  "indicator-psy-emotion": {
    "kind": "skill",
    "name": "PSY(12,6) 心理线情绪纯视角实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "PSY(12,6) 心理线情绪纯视角实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "纯粹从 PSY 心理线极高（>=75）与极低（<=25）定位短期群体情绪过热或冰点。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「PSY(12,6) 心理线情绪纯视角实证」完成对应场景（F5 单指标纯视角诊断）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "PSY(12,6) 心理线情绪纯视角实证在线行情与数据补充"
      ]
    }
  },
  "pattern-vcp-volatility-contraction": {
    "kind": "skill",
    "name": "VCP 波动率逐级收敛突破实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "VCP 波动率逐级收敛突破实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "专注识别第二阶段多头趋势中的 VCP 波动率收敛（振幅与量能逐级递减）放量突破买点与失败止损边界。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「VCP 波动率逐级收敛突破实证」完成对应场景（VCP 波动率收敛突破）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "VCP 波动率逐级收敛突破实证在线行情与数据补充"
      ]
    }
  },
  "pattern-cup-and-handle-breakout": {
    "kind": "skill",
    "name": "杯柄形态与 250 日新高突破实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "杯柄形态与 250 日新高突破实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "专注检验杯柄结构与一年平台新高突破在非熊市、低上方套牢盘条件下的历史胜率与盈亏比。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「杯柄形态与 250 日新高突破实证」完成对应场景（杯柄形态突破）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "杯柄形态与 250 日新高突破实证在线行情与数据补充"
      ]
    }
  },
  "pattern-limit-up-first-board-rebound": {
    "kind": "skill",
    "name": "长横盘试盘涨停与首板反包实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_stock_board"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "长横盘试盘涨停与首板反包实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "专注区分底部缩量长横盘试盘涨停（主力建仓激活）与高位缩量一字/烂板派发陷阱，严格遵守 T+1 与一字板买不进约束。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「长横盘试盘涨停与首板反包实证」完成对应场景（试盘涨停识别）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "长横盘试盘涨停与首板反包实证在线行情与数据补充"
      ]
    }
  },
  "pattern-top-distribution-warning": {
    "kind": "skill",
    "name": "顶部派发与 A 杀预警形态实证",
    "category": "量化研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_kline",
      "get_stock_flow_margin"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "顶部派发与 A 杀预警形态实证在线行情与数据补充"
        ]
      }
    ],
    "purpose": "专注识别高位天量滞涨、长上影墓碑线、断板巨阴与获利盘 >=90% 放量派发信号，触发强制锁利与移动止盈。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「顶部派发与 A 杀预警形态实证」完成对应场景（顶部派发预警）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "顶部派发与 A 杀预警形态实证在线行情与数据补充"
      ]
    }
  },
  "quant-multifactor-ic-cne6-audit": {
    "kind": "skill",
    "name": "日周频多因子 IC 与 CNE6 中性化审计",
    "category": "因子研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_quant_factors",
      "get_quant_factor_values",
      "get_risk_model",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "日周频多因子 IC 与 CNE6 中性化审计在线行情与数据补充"
        ]
      }
    ],
    "purpose": "执行全市场横截面 IC/RankIC/ICIR、分层单调性、SW1+市值+CNE6 风格中性化及带空仓阴影净值检验，剔除伪 Alpha。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「日周频多因子 IC 与 CNE6 中性化审计」完成对应场景（多因子 IC 中性化审计）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "日周频多因子 IC 与 CNE6 中性化审计在线行情与数据补充"
      ]
    }
  },
  "quant-paper-six-step-reproduction": {
    "kind": "skill",
    "name": "金工研报与量化论文六步 PIT 复现",
    "category": "因子研究",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "search_quant_papers",
      "search_quant_factors",
      "get_risk_model"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "金工研报与量化论文六步 PIT 复现在线行情与数据补充"
        ]
      }
    ],
    "purpose": "按六步复现流水线（公式抽取→标准仓映射→IC/分层→CNE6 中性化→quant_audit R1-R10 门禁→上架/避坑库）独立复现金工研报与前沿论文。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「金工研报与量化论文六步 PIT 复现」完成对应场景（金工论文六步复现）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "金工研报与量化论文六步 PIT 复现在线行情与数据补充"
      ]
    }
  },
  "strategy-dynamic-framework-meta-regime": {
    "kind": "skill",
    "name": "Meta-Regime 动态常胜框架调度器",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_macro_allocation_signals",
      "get_index_kline",
      "get_quant_portfolios_signals"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "Meta-Regime 动态常胜框架调度器在线行情与数据补充"
        ]
      }
    ],
    "purpose": "每日/每周诊断大盘土壤（牛/震荡/熊、电风扇速度、泡沫温度、风格跷跷板），自动输出激活顺风框架权重与红灯强制休眠清单。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「Meta-Regime 动态常胜框架调度器」完成对应场景（Meta-Regime 动态框架调度）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "Meta-Regime 动态常胜框架调度器在线行情与数据补充"
      ]
    }
  },
  "strategy-portfolio-risk-budget-and-journal": {
    "kind": "skill",
    "name": "组合风险预算器与交易决策复盘账本",
    "category": "研究框架",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_risk_metrics",
      "get_industry_classification",
      "get_stock_kline"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "组合风险预算器与交易决策复盘账本在线行情与数据补充"
        ]
      }
    ],
    "purpose": "执行行业上限、主题相关性防假分散、风格偏离、流动性容量与月度回撤熔断，并记录 7 维快照与止损位自动复盘滑点与纪律违背。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「组合风险预算器与交易决策复盘账本」完成对应场景（组合级风险预算约束）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "组合风险预算器与交易决策复盘账本在线行情与数据补充"
      ]
    }
  },
  "macro-liquidity-ipo-drain-monitor": {
    "kind": "skill",
    "name": "宏观流动性、社融与 IPO 抽血监测",
    "category": "宏观与资产",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_economic_series",
      "get_global_fund_flows",
      "get_macro_allocation_signals"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "宏观流动性、社融与 IPO 抽血监测在线行情与数据补充"
        ]
      }
    ],
    "purpose": "跟踪 M1-M2 剪刀差、社融脉冲、中美利差、IPO/再融资抽血与南向资金分流，严守月度官方发布滞后（DQ5_MACRO_LAG）。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「宏观流动性、社融与 IPO 抽血监测」完成对应场景（宏观流动性与抽血监测）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "宏观流动性、社融与 IPO 抽血监测在线行情与数据补充"
      ]
    }
  },
  "flow-institutional-and-northbound-tracking": {
    "kind": "skill",
    "name": "机构持仓、北向与股东筹码集中追踪",
    "category": "市场",
    "inputs": [
      {
        "name": "question",
        "label": "研究问题与资料",
        "type": "text",
        "required": true
      }
    ],
    "required_tools": [
      "research_run_script",
      "get_stock_holders_events",
      "get_stock_flow_margin",
      "get_stock_board"
    ],
    "default_formats": [],
    "data_requirements": [
      {
        "capability": "market_bars",
        "dataset": "daily_quotes",
        "required": false,
        "omit_sections": [
          "机构持仓、北向与股东筹码集中追踪在线行情与数据补充"
        ]
      }
    ],
    "purpose": "基于严格公告日 PIT 股东户数变化、十大流通股东（国家队/社保/北向/公募/险资）打标与龙虎榜机构席位评估筹码定价权。",
    "materials": "研究问题、对应标的/行业代码与本地标准仓或 DataHub 可用数据。",
    "example": "请调用「机构持仓、北向与股东筹码集中追踪」完成对应场景（机构持仓与股东筹码追踪）的严格 PIT 研判。",
    "output": "结构化 PIT 结论、核心指标口径、操作纪律与证伪条件清单。",
    "limits": "严格遵循 Point-in-Time（available_at <= T）与排雷硬红线；外置仓或在线数据源缺失时诚实降级标注。",
    "initial_status": "enabled",
    "data_readiness": {
      "status": "limited",
      "admitted": true,
      "missing": [
        {
          "capability": "market_bars",
          "dataset": "daily_quotes",
          "required": false,
          "code": "data_dependency_unavailable"
        }
      ],
      "omitted_sections": [
        "机构持仓、北向与股东筹码集中追踪在线行情与数据补充"
      ]
    }
  }
}
```
