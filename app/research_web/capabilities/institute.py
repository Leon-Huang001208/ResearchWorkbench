"""Institute taxonomy (5 Macro/Strategy/Quant + 6 Industry + Common + 33 Investors) and visibility."""

from __future__ import annotations

import re
from typing import Any

INSTITUTE_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "id": "macro",
        "name": "宏观经济",
        "division": "总量研究",
        "description": "经济增长、通胀（CPI/PPI）、财政与货币政策、社融流动性与跨资产宏观传导。",
    },
    {
        "id": "geopolitics",
        "name": "地缘政治与政策",
        "division": "总量研究",
        "description": "全球地缘冲突、大国博弈、关税制裁、选举与国内政策定调及事件时间线传导。",
    },
    {
        "id": "strategy",
        "name": "策略研究",
        "division": "总量研究",
        "description": "大盘择时、ERP、风格轮动、行业景气与拥挤度比较、市场心理与预期差定价。",
    },
    {
        "id": "fixed_income",
        "name": "固定收益",
        "division": "总量研究",
        "description": "利率债收益率曲线、资金面、利率均线择时、信用债排雷与可转债研究。",
    },
    {
        "id": "quant",
        "name": "金工量化",
        "division": "总量研究",
        "description": "多因子研究、形态学/缠论择时、公募基金评价、持仓穿透、组合重合度与 ETF 资金流。",
    },
    {
        "id": "tech",
        "name": "大科技（TMT）",
        "division": "产业研究",
        "description": "电子行业、信息技术、通信、文化传媒及 AI 产业链。",
    },
    {
        "id": "manufacturing",
        "name": "大制造与新能源",
        "division": "产业研究",
        "description": "机械设备、电气电力新能源、汽车零配、国防军工与机器人。",
    },
    {
        "id": "consumer",
        "name": "大消费",
        "division": "产业研究",
        "description": "食品饮料、家用电器、农林牧渔、纺织服装、造纸轻工、商业贸易、餐旅服劳。",
    },
    {
        "id": "healthcare",
        "name": "医药保健",
        "division": "产业研究",
        "description": "化学原料药、化学制剂、中药、医疗器械、生物制品、医药流通与医疗服务。",
    },
    {
        "id": "energy_materials",
        "name": "能源材料与基建公用",
        "division": "产业研究",
        "description": "煤炭开采、石油化工、基础化工、黑色金属、有色金属、建筑材料、建筑装饰、公用事业、交运物流。",
    },
    {
        "id": "financials",
        "name": "大金融与地产",
        "division": "产业研究",
        "description": "银行、非银金融（证券/保险/其他金融）与房地产。",
    },
    {
        "id": "common",
        "name": "公共研究底座",
        "division": "公共底座",
        "description": "跨组通用的公司财报、行业通用研究、卖方研报脱水、上传资料精读与框架补证。",
    },
    {
        "id": "investors",
        "name": "买方大师视角库",
        "division": "思维视角",
        "description": "33 位国内外投资大师公开方法论视角（统一第三人称框架应用，可叠加于各组结论审视）。",
    },
)

INSTITUTE_GROUP_BY_ID: dict[str, dict[str, Any]] = {
    group["id"]: group for group in INSTITUTE_GROUPS
}

# Explicit mapping from built-in skill slug to institute group id.
SKILL_INSTITUTE_MAP: dict[str, str] = {
    # 宏观经济
    "macro-asset-research": "macro",
    "macro-bubbles-crises-liquidity": "macro",
    # 地缘政治与政策
    "policy-sentinel": "geopolitics",
    "political-policy-analysis": "geopolitics",
    "finance-news-event-research": "geopolitics",
    "event-review": "geopolitics",
    # 策略研究
    "market-commentary": "strategy",
    "daily-market-brief": "strategy",
    "equity-risk-premium-timing": "strategy",
    "style-rotation-research": "strategy",
    "industry-prosperity": "strategy",
    "industry-quadrant-monitor": "strategy",
    "industry-crowding-monitor": "strategy",
    "crowd-psychology-analysis": "strategy",
    "behavioral-finance-analysis": "strategy",
    "market-game-theory": "strategy",
    "market-microstructure-analysis": "strategy",
    "flows-positioning-analysis": "strategy",
    "expectation-gap-analysis": "strategy",
    "cross-market-comparison": "strategy",
    "l1-l3-asset-allocation-and-fan-shield": "strategy",
    "flow-hot-money-and-metaphysics": "strategy",
    "sector-divergence-recovery": "strategy",
    "industry-cycle-lead-lag": "strategy",
    # 固定收益
    "rate-ma-timing-research": "fixed_income",
    # 金工量化（含因子、形态择时、基金与组合、实证指标库）
    "factor-database-research": "quant",
    "fund-evaluation": "quant",
    "fund-matcher": "quant",
    "fund-penetration": "quant",
    "portfolio-overlap": "quant",
    "portfolio-benchmark-deviation": "quant",
    "etf-flow-monitor": "quant",
    "platform-breakout": "quant",
    "chanlun": "quant",
    "multifactor-rotation-framework": "quant",
    "indicator-chip-distribution": "quant",
    "indicator-bollinger-bands": "quant",
    "indicator-macd": "quant",
    "indicator-kdj-rsi-bias": "quant",
    "indicator-ma-ribbon-obv": "quant",
    "pattern-long-flat-and-breakout-library": "quant",
    # 产业研究（6 个产业 Agent 专属技能 + 周期实证专员）
    "tech-capex-cycle": "tech",
    "cycle-ai-semiconductor-optical": "tech",
    "manufacturing-capacity-cycle": "manufacturing",
    "consumer-channel-pricing": "consumer",
    "cycle-hog-agriculture": "consumer",
    "healthcare-pipeline-catalysts": "healthcare",
    "commodity-supply-demand-curve": "energy_materials",
    "cycle-energy-materials-lithium": "energy_materials",
    "cycle-gold-precious-metals": "energy_materials",
    "financials-nim-asset-quality": "financials",
    # 公共研究底座（跨行业通用的公司/行业/财报/研报/资料/框架/总控能力）
    "document-reading": "common",
    "company-research": "common",
    "stock-resonance-analysis": "common",
    "industry-research": "common",
    "industry-chain-research": "common",
    "earnings-consensus-research": "common",
    "earnings-report-monitor": "common",
    "earnings-preview-monitor": "common",
    "sell-side-report-reader": "common",
    "framework-research": "common",
    "fundamental-valuation-pe-pb-roe-dividend": "common",
    "chief-orchestrator-three-horizon-verdict": "common",
    # Track D V2-5.5: 31 申万一级行业周期专属 Skill
    "sw1-cycle-agriculture": "consumer",
    "sw1-cycle-basic-chemicals": "energy_materials",
    "sw1-cycle-steel": "energy_materials",
    "sw1-cycle-nonferrous-metals": "energy_materials",
    "sw1-cycle-electronics": "tech",
    "sw1-cycle-home-appliances": "consumer",
    "sw1-cycle-food-beverage": "consumer",
    "sw1-cycle-textiles-apparel": "consumer",
    "sw1-cycle-light-manufacturing": "consumer",
    "sw1-cycle-pharmaceuticals": "healthcare",
    "sw1-cycle-utilities": "energy_materials",
    "sw1-cycle-transportation": "energy_materials",
    "sw1-cycle-real-estate": "financials",
    "sw1-cycle-commercial-trade": "consumer",
    "sw1-cycle-social-services": "consumer",
    "sw1-cycle-conglomerates": "consumer",
    "sw1-cycle-building-materials": "energy_materials",
    "sw1-cycle-construction-decoration": "energy_materials",
    "sw1-cycle-power-equipment": "manufacturing",
    "sw1-cycle-defense-military": "manufacturing",
    "sw1-cycle-computers": "tech",
    "sw1-cycle-media": "tech",
    "sw1-cycle-communications": "tech",
    "sw1-cycle-banking": "financials",
    "sw1-cycle-nonbank-financials": "financials",
    "sw1-cycle-automobiles": "manufacturing",
    "sw1-cycle-machinery": "manufacturing",
    "sw1-cycle-coal": "energy_materials",
    "sw1-cycle-petroleum-petrochem": "energy_materials",
    "sw1-cycle-environmental": "energy_materials",
    "sw1-cycle-beauty-care": "consumer",
    # Track D / Track C-P2 合流：国金 PPTX S09-S12 四大报告 Skill
    "etf-index-valuation-report": "quant",
    "fund-six-module-analysis": "quant",
    "stock-review": "common",
    "earnings-comment": "common",
    # Track D V2-5.6：补齐 F5 全部 15 单指标原子 Skill（新增 12 项 + 原有 chip/boll/macd = 15）
    "indicator-kdj": "quant",
    "indicator-rsi": "quant",
    "indicator-bias": "quant",
    "indicator-ma-ribbon": "quant",
    "indicator-obv": "quant",
    "indicator-vr-volume-ratio": "quant",
    "indicator-ema-expma": "quant",
    "indicator-dmi-adx": "quant",
    "indicator-cci": "quant",
    "indicator-wr-williams": "quant",
    "indicator-atr-volatility": "quant",
    "indicator-psy-emotion": "quant",
    # Track D V2-5.6：高胜率细分形态与宏观/资金/量化原子专题 Skill（10 项）
    "pattern-vcp-volatility-contraction": "quant",
    "pattern-cup-and-handle-breakout": "quant",
    "pattern-limit-up-first-board-rebound": "quant",
    "pattern-top-distribution-warning": "quant",
    "quant-multifactor-ic-cne6-audit": "quant",
    "quant-paper-six-step-reproduction": "quant",
    "strategy-dynamic-framework-meta-regime": "strategy",
    "strategy-portfolio-risk-budget-and-journal": "strategy",
    "macro-liquidity-ipo-drain-monitor": "macro",
    "flow-institutional-and-northbound-tracking": "strategy",
}

EMPIRICAL_INSTITUTE_SLUGS: frozenset[str] = frozenset(
    {
        "macro-bubbles-crises-liquidity",
        "l1-l3-asset-allocation-and-fan-shield",
        "flow-hot-money-and-metaphysics",
        "sector-divergence-recovery",
        "industry-cycle-lead-lag",
        "indicator-chip-distribution",
        "indicator-bollinger-bands",
        "indicator-macd",
        "indicator-kdj-rsi-bias",
        "indicator-ma-ribbon-obv",
        "pattern-long-flat-and-breakout-library",
        "cycle-ai-semiconductor-optical",
        "cycle-energy-materials-lithium",
        "cycle-gold-precious-metals",
        "cycle-hog-agriculture",
        "fundamental-valuation-pe-pb-roe-dividend",
        "chief-orchestrator-three-horizon-verdict",
    }
)

# Track D V2-5.5/5.6: 57 new atomic skills (31 SW1 industry cycles + 4 GJ PPTX reports + 12 F5 single indicators + 10 thematic)
GJ_REPORT_SKILL_SLUGS: frozenset[str] = frozenset(
    {
        "etf-index-valuation-report",
        "fund-six-module-analysis",
        "stock-review",
        "earnings-comment",
    }
)

SW31_INDUSTRY_SKILL_ROUTES: tuple[dict[str, Any], ...] = (
    {
        "index_code": "801010.SI",
        "name": "农林牧渔",
        "slug": "sw1-cycle-agriculture",
        "group_id": "consumer",
        "keywords": ("农林牧渔", "农林", "牧渔", "生猪", "猪周期", "养殖", "种业", "禽链"),
    },
    {
        "index_code": "801030.SI",
        "name": "基础化工",
        "slug": "sw1-cycle-basic-chemicals",
        "group_id": "energy_materials",
        "keywords": ("基础化工", "化工", "化学原料", "农化", "聚氨酯", "制冷剂", "氟化工", "纯碱"),
    },
    {
        "index_code": "801040.SI",
        "name": "钢铁",
        "slug": "sw1-cycle-steel",
        "group_id": "energy_materials",
        "keywords": ("钢铁", "普钢", "特钢", "铁矿石", "螺纹钢"),
    },
    {
        "index_code": "801050.SI",
        "name": "有色金属",
        "slug": "sw1-cycle-nonferrous-metals",
        "group_id": "energy_materials",
        "keywords": ("有色金属", "有色", "黄金", "贵金属", "铜", "铝", "锂", "碳酸锂", "稀土"),
    },
    {
        "index_code": "801080.SI",
        "name": "电子",
        "slug": "sw1-cycle-electronics",
        "group_id": "tech",
        "keywords": ("电子", "半导体", "芯片", "存储", "消费电子", "PCB", "面板", "光学"),
    },
    {
        "index_code": "801110.SI",
        "name": "家用电器",
        "slug": "sw1-cycle-home-appliances",
        "group_id": "consumer",
        "keywords": ("家用电器", "家电", "白电", "黑电", "小家电", "空调", "厨电"),
    },
    {
        "index_code": "801120.SI",
        "name": "食品饮料",
        "slug": "sw1-cycle-food-beverage",
        "group_id": "consumer",
        "keywords": ("食品饮料", "白酒", "啤酒", "乳制品", "调味品", "零食", "饮料", "茅台"),
    },
    {
        "index_code": "801130.SI",
        "name": "纺织服饰",
        "slug": "sw1-cycle-textiles-apparel",
        "group_id": "consumer",
        "keywords": ("纺织服饰", "纺织", "服装", "运动服饰", "棉花"),
    },
    {
        "index_code": "801140.SI",
        "name": "轻工制造",
        "slug": "sw1-cycle-light-manufacturing",
        "group_id": "consumer",
        "keywords": ("轻工制造", "轻工", "造纸", "家居", "包装", "文具"),
    },
    {
        "index_code": "801150.SI",
        "name": "医药生物",
        "slug": "sw1-cycle-pharmaceuticals",
        "group_id": "healthcare",
        "keywords": ("医药生物", "医药", "生物", "创新药", "CXO", "中药", "医疗器械", "疫苗"),
    },
    {
        "index_code": "801160.SI",
        "name": "公用事业",
        "slug": "sw1-cycle-utilities",
        "group_id": "energy_materials",
        "keywords": ("公用事业", "电力", "水电", "核电", "火电", "燃气", "绿电"),
    },
    {
        "index_code": "801170.SI",
        "name": "交通运输",
        "slug": "sw1-cycle-transportation",
        "group_id": "energy_materials",
        "keywords": ("交通运输", "交运", "航运", "油运", "集运", "航空", "快递", "港口", "物流"),
    },
    {
        "index_code": "801180.SI",
        "name": "房地产",
        "slug": "sw1-cycle-real-estate",
        "group_id": "financials",
        "keywords": ("房地产", "地产", "物业", "二手房", "房企"),
    },
    {
        "index_code": "801200.SI",
        "name": "商贸零售",
        "slug": "sw1-cycle-commercial-trade",
        "group_id": "consumer",
        "keywords": ("商贸零售", "商贸", "零售", "百货", "超市", "跨境电商", "免税"),
    },
    {
        "index_code": "801210.SI",
        "name": "社会服务",
        "slug": "sw1-cycle-social-services",
        "group_id": "consumer",
        "keywords": ("社会服务", "社服", "旅游", "酒店", "餐饮", "景区", "教育"),
    },
    {
        "index_code": "801230.SI",
        "name": "综合",
        "slug": "sw1-cycle-conglomerates",
        "group_id": "consumer",
        "keywords": ("综合", "综合类", "多元控股", "创投"),
    },
    {
        "index_code": "801710.SI",
        "name": "建筑材料",
        "slug": "sw1-cycle-building-materials",
        "group_id": "energy_materials",
        "keywords": ("建筑材料", "建材", "水泥", "玻璃", "玻纤", "防水", "涂料"),
    },
    {
        "index_code": "801720.SI",
        "name": "建筑装饰",
        "slug": "sw1-cycle-construction-decoration",
        "group_id": "energy_materials",
        "keywords": ("建筑装饰", "建筑", "基建", "建筑央企", "国际工程"),
    },
    {
        "index_code": "801730.SI",
        "name": "电力设备",
        "slug": "sw1-cycle-power-equipment",
        "group_id": "manufacturing",
        "keywords": (
            "电力设备",
            "电新",
            "新能源",
            "光伏",
            "风电",
            "锂电池",
            "电池",
            "储能",
            "电网",
            "特高压",
        ),
    },
    {
        "index_code": "801740.SI",
        "name": "国防军工",
        "slug": "sw1-cycle-defense-military",
        "group_id": "manufacturing",
        "keywords": (
            "国防军工",
            "军工",
            "航空装备",
            "导弹",
            "船舶",
            "军工电子",
            "低空经济",
            "商业航天",
        ),
    },
    {
        "index_code": "801750.SI",
        "name": "计算机",
        "slug": "sw1-cycle-computers",
        "group_id": "tech",
        "keywords": ("计算机", "软件", "信创", "AI应用", "大模型", "云计算", "网络安全", "SaaS"),
    },
    {
        "index_code": "801760.SI",
        "name": "传媒",
        "slug": "sw1-cycle-media",
        "group_id": "tech",
        "keywords": ("传媒", "游戏", "影视", "出版", "广告", "短剧"),
    },
    {
        "index_code": "801770.SI",
        "name": "通信",
        "slug": "sw1-cycle-communications",
        "group_id": "tech",
        "keywords": ("通信", "光模块", "算力", "CPO", "运营商", "交换机", "液冷", "光纤"),
    },
    {
        "index_code": "801780.SI",
        "name": "银行",
        "slug": "sw1-cycle-banking",
        "group_id": "financials",
        "keywords": ("银行", "国有大行", "股份行", "城商行", "农商行", "净息差"),
    },
    {
        "index_code": "801790.SI",
        "name": "非银金融",
        "slug": "sw1-cycle-nonbank-financials",
        "group_id": "financials",
        "keywords": ("非银金融", "非银", "券商", "证券", "保险", "金融科技", "多元金融"),
    },
    {
        "index_code": "801880.SI",
        "name": "汽车",
        "slug": "sw1-cycle-automobiles",
        "group_id": "manufacturing",
        "keywords": ("汽车", "整车", "新能源车", "汽车零部件", "智能驾驶", "重卡"),
    },
    {
        "index_code": "801890.SI",
        "name": "机械设备",
        "slug": "sw1-cycle-machinery",
        "group_id": "manufacturing",
        "keywords": (
            "机械设备",
            "机械",
            "工程机械",
            "机器人",
            "人形机器人",
            "机床",
            "自动化",
            "轨交",
        ),
    },
    {
        "index_code": "801950.SI",
        "name": "煤炭",
        "slug": "sw1-cycle-coal",
        "group_id": "energy_materials",
        "keywords": ("煤炭", "动力煤", "焦煤", "长协煤", "神华"),
    },
    {
        "index_code": "801960.SI",
        "name": "石油石化",
        "slug": "sw1-cycle-petroleum-petrochem",
        "group_id": "energy_materials",
        "keywords": ("石油石化", "石油", "石化", "原油", "炼化", "三桶油", "油气"),
    },
    {
        "index_code": "801970.SI",
        "name": "环保",
        "slug": "sw1-cycle-environmental",
        "group_id": "energy_materials",
        "keywords": ("环保", "水务", "固废", "垃圾焚烧", "环卫", "碳中和"),
    },
    {
        "index_code": "801980.SI",
        "name": "美容护理",
        "slug": "sw1-cycle-beauty-care",
        "group_id": "consumer",
        "keywords": ("美容护理", "美护", "化妆品", "护肤", "医美", "重组胶原蛋白"),
    },
)

SW31_INDUSTRY_SKILL_SLUGS: frozenset[str] = frozenset(r["slug"] for r in SW31_INDUSTRY_SKILL_ROUTES)

F5_SINGLE_INDICATOR_SLUGS: frozenset[str] = frozenset(
    {
        "indicator-kdj",
        "indicator-rsi",
        "indicator-bias",
        "indicator-ma-ribbon",
        "indicator-obv",
        "indicator-vr-volume-ratio",
        "indicator-ema-expma",
        "indicator-dmi-adx",
        "indicator-cci",
        "indicator-wr-williams",
        "indicator-atr-volatility",
        "indicator-psy-emotion",
    }
)

THEMATIC_ATOMIC_SKILL_SLUGS: frozenset[str] = frozenset(
    {
        "pattern-vcp-volatility-contraction",
        "pattern-cup-and-handle-breakout",
        "pattern-limit-up-first-board-rebound",
        "pattern-top-distribution-warning",
        "quant-multifactor-ic-cne6-audit",
        "quant-paper-six-step-reproduction",
        "strategy-dynamic-framework-meta-regime",
        "strategy-portfolio-risk-budget-and-journal",
        "macro-liquidity-ipo-drain-monitor",
        "flow-institutional-and-northbound-tracking",
    }
)

ATOMIC_INSTITUTE_SLUGS: frozenset[str] = (
    SW31_INDUSTRY_SKILL_SLUGS
    | GJ_REPORT_SKILL_SLUGS
    | F5_SINGLE_INDICATOR_SLUGS
    | THEMATIC_ATOMIC_SKILL_SLUGS
)

# Problem -> Specialist domain routing matrix for chief-orchestrator-three-horizon-verdict.
# Rule: NEVER dump the full skill catalog into a single AI; wake ONLY 1 matching industry
# specialist + 4 focused micro specialists + macro/strategy/risk-veto seats (<= 3 skills/agent).
SPECIALIST_INDUSTRY_ROUTES: tuple[dict[str, Any], ...] = (
    {
        "group_id": "tech",
        "keywords": (
            "电子",
            "半导体",
            "芯片",
            "存储",
            "光模块",
            "算力",
            "通信",
            "计算机",
            "软件",
            "传媒",
            "AI",
            "人工智能",
            "TMT",
        ),
        "skills": ("cycle-ai-semiconductor-optical", "tech-capex-cycle"),
    },
    {
        "group_id": "energy_materials",
        "keywords": (
            "煤炭",
            "石油",
            "石化",
            "原油",
            "化工",
            "钢铁",
            "黑色",
            "有色",
            "黄金",
            "贵金属",
            "铜",
            "铝",
            "锂",
            "碳酸锂",
            "建材",
            "建筑",
            "公用",
            "电力",
            "交运",
            "航运",
        ),
        "skills": (
            "cycle-energy-materials-lithium",
            "cycle-gold-precious-metals",
            "commodity-supply-demand-curve",
        ),
    },
    {
        "group_id": "consumer",
        "keywords": (
            "食品",
            "饮料",
            "白酒",
            "家电",
            "农林",
            "牧渔",
            "生猪",
            "猪周期",
            "养殖",
            "农业",
            "纺织",
            "服装",
            "轻工",
            "商贸",
            "零售",
            "社会服务",
            "旅游",
            "美容",
            "消费",
        ),
        "skills": ("cycle-hog-agriculture", "consumer-channel-pricing"),
    },
    {
        "group_id": "manufacturing",
        "keywords": (
            "机械",
            "电力设备",
            "新能源",
            "光伏",
            "风电",
            "电池",
            "储能",
            "汽车",
            "零部件",
            "国防",
            "军工",
            "机器人",
            "制造",
        ),
        "skills": ("manufacturing-capacity-cycle", "industry-cycle-lead-lag"),
    },
    {
        "group_id": "healthcare",
        "keywords": ("医药", "生物", "创新药", "中药", "器械", "医疗", "CXO", "保健"),
        "skills": ("healthcare-pipeline-catalysts", "industry-research"),
    },
    {
        "group_id": "financials",
        "keywords": ("银行", "非银", "券商", "证券", "保险", "地产", "房地产", "金融"),
        "skills": ("financials-nim-asset-quality", "industry-research"),
    },
)

SPECIALIST_MAX_SKILLS_PER_AGENT = 3


def _keyword_matches(keyword: str, text: str, text_upper: str) -> bool:
    if not text:
        return False
    if keyword.isascii():
        return bool(
            re.search(
                rf"(?<![A-Z0-9]){re.escape(keyword.upper())}(?![A-Z0-9])",
                text_upper,
            )
        )
    return keyword in text


def _best_industry_route(text: str) -> tuple[dict[str, Any], str] | None:
    if not text:
        return None
    text_upper = text.upper()
    best_route: dict[str, Any] | None = None
    best_kw = ""
    for route in SPECIALIST_INDUSTRY_ROUTES:
        for kw in route["keywords"]:
            if _keyword_matches(kw, text, text_upper) and len(kw) > len(best_kw):
                best_route = route
                best_kw = kw
    if best_route is None:
        return None
    return best_route, best_kw


def _best_sw31_route(text: str) -> tuple[dict[str, Any], str] | None:
    if not text:
        return None
    text_upper = text.upper()
    best_route: dict[str, Any] | None = None
    best_kw = ""
    for route in SW31_INDUSTRY_SKILL_ROUTES:
        for kw in route["keywords"]:
            if _keyword_matches(kw, text, text_upper) and len(kw) > len(best_kw):
                best_route = route
                best_kw = kw
    if best_route is None:
        return None
    return best_route, best_kw


def resolve_specialist_committee(
    *,
    sector: str = "",
    question: str = "",
    include_macro: bool = True,
) -> dict[str, Any]:
    """Select a bounded multi-agent committee (1 SW31+group industry + 4 micro + macro/strategy/verdict)."""
    sector_clean = str(sector or "").strip()
    question_clean = str(question or "").strip()
    haystack = f"{sector_clean} {question_clean}".strip()
    haystack_upper = haystack.upper()

    selected_industry: dict[str, Any] = SPECIALIST_INDUSTRY_ROUTES[0]
    matched_reason = "default_fallback_tech"
    matched_sw31: dict[str, Any] | None = None

    # First match exact 31 SW1 industry (explicit sector takes strict priority over question buzzwords)
    sw_hit = _best_sw31_route(sector_clean) or _best_sw31_route(question_clean)
    if sw_hit is not None:
        matched_sw31, sw_kw = sw_hit
        group_id = matched_sw31["group_id"]
        selected_industry = next(
            (r for r in SPECIALIST_INDUSTRY_ROUTES if r["group_id"] == group_id),
            SPECIALIST_INDUSTRY_ROUTES[0],
        )
        matched_reason = f"sw1:{matched_sw31['name']}:{sw_kw}"
    else:
        sector_hit = _best_industry_route(sector_clean)
        if sector_hit is not None:
            selected_industry, matched_kw = sector_hit
            matched_reason = f"sector:{matched_kw}"
        else:
            question_hit = _best_industry_route(question_clean)
            if question_hit is not None:
                selected_industry, matched_kw = question_hit
                matched_reason = f"question:{matched_kw}"

    # Narrow energy_materials skills to <= 2 when gold vs energy is unambiguous.
    base_group_skills = list(selected_industry["skills"])
    if selected_industry["group_id"] == "energy_materials":
        gold_hit = any(k in haystack for k in ("黄金", "贵金属", "白银", "铜", "有色"))
        lithium_hit = any(k in haystack for k in ("锂", "原油", "煤炭", "钢铁", "石化", "化工"))
        if gold_hit and not lithium_hit:
            base_group_skills = ["cycle-gold-precious-metals", "commodity-supply-demand-curve"]
        elif lithium_hit and not gold_hit:
            base_group_skills = ["cycle-energy-materials-lithium", "commodity-supply-demand-curve"]
        else:
            base_group_skills = base_group_skills[:2]

    if matched_sw31 is not None:
        # Pair the exact SW1 industry cycle skill with the primary parent-group skill (strictly <= 2 skills)
        industry_skills = [matched_sw31["slug"], base_group_skills[0]]
    else:
        industry_skills = base_group_skills[:SPECIALIST_MAX_SKILLS_PER_AGENT]

    # Pick <= 3 technical skills tailored to indicators mentioned in question (word-bounded ASCII).
    tech_skills: list[str] = ["pattern-long-flat-and-breakout-library"]
    if any(
        _keyword_matches(k, haystack, haystack_upper)
        for k in ("KDJ", "RSI", "BIAS", "超买", "超卖")
    ):
        tech_skills.append("indicator-kdj-rsi-bias")
    elif any(
        _keyword_matches(k, haystack, haystack_upper) for k in ("均线", "MA", "OBV", "VR", "量能")
    ):
        tech_skills.append("indicator-ma-ribbon-obv")
    else:
        tech_skills.append("indicator-bollinger-bands")
    tech_skills.append("indicator-macd")

    industry_label = INSTITUTE_GROUP_BY_ID[selected_industry["group_id"]]["name"]
    agents: list[dict[str, Any]] = [
        {
            "seat": "industry_specialist",
            "role": f"{industry_label}专员",
            "institute_group": selected_industry["group_id"],
            "skills": industry_skills[:SPECIALIST_MAX_SKILLS_PER_AGENT],
            "routing_reason": matched_reason,
        },
        {
            "seat": "micro_fundamental",
            "role": "微观基本面与估值专员",
            "institute_group": "common",
            "skills": ["fundamental-valuation-pe-pb-roe-dividend", "company-research"],
        },
        {
            "seat": "micro_capital_chip",
            "role": "微观资金筹码与游资专员",
            "institute_group": "quant",
            "skills": ["indicator-chip-distribution", "flow-hot-money-and-metaphysics"],
        },
        {
            "seat": "micro_technical_pattern",
            "role": "微观形态与量价技术专员",
            "institute_group": "quant",
            "skills": tech_skills[:SPECIALIST_MAX_SKILLS_PER_AGENT],
        },
        {
            "seat": "micro_divergence_cycle",
            "role": "微观赛道分化与领先滞后专员",
            "institute_group": "strategy",
            "skills": ["sector-divergence-recovery", "industry-cycle-lead-lag"],
        },
    ]

    if include_macro:
        agents.extend(
            [
                {
                    "seat": "macro_liquidity",
                    "role": "L1 宏观流动性与危机风控席",
                    "institute_group": "macro",
                    "skills": ["macro-bubbles-crises-liquidity"],
                },
                {
                    "seat": "strategy_allocation",
                    "role": "L1–L3 配置与电风扇降频席",
                    "institute_group": "strategy",
                    "skills": ["l1-l3-asset-allocation-and-fan-shield"],
                },
            ]
        )

    agents.append(
        {
            "seat": "chief_orchestrator",
            "role": "首席总控裁决与风控一票否决席",
            "institute_group": "common",
            "skills": ["chief-orchestrator-three-horizon-verdict"],
        }
    )

    unique_skills = sorted({s for agent in agents for s in agent["skills"]})
    return {
        "orchestrator": "chief-orchestrator-three-horizon-verdict",
        "policy": "bounded_specialist_committee_v2_sw31",
        "max_skills_per_agent": SPECIALIST_MAX_SKILLS_PER_AGENT,
        "industry_group": selected_industry["group_id"],
        "industry_group_label": industry_label,
        "sw1_industry": matched_sw31["name"] if matched_sw31 else None,
        "sw1_industry_skill": matched_sw31["slug"] if matched_sw31 else None,
        "agents": agents,
        "agent_count": len(agents),
        "unique_skill_count": len(unique_skills),
        "unique_skills": unique_skills,
    }


# Internal scaffolding packages hidden from default user-facing skill views:
# - 9 research-pack-* + 3 owned-* + 4 empty workflow templates + 10 stub reasoning methods
# - framework-research (framework-page-only scoped verifier)
# - 9 retired overlapping calculator stubs whose responsibilities are consolidated into main skills
INTERNAL_CAPABILITY_PREFIXES: tuple[str, ...] = ("research-pack-", "owned-")

RETIRED_OVERLAPPING_SKILLS: frozenset[str] = frozenset(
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

INTERNAL_EXPLICIT_SLUGS: frozenset[str] = (
    frozenset({"framework-research"}) | RETIRED_OVERLAPPING_SKILLS
)

SHARED_INSTITUTE_GROUPS: frozenset[str] = frozenset({"common", "investors"})


def resolve_institute_metadata(
    slug: str,
    *,
    kind: str = "skill",
    category: str = "",
) -> dict[str, str]:
    """Return canonical institute group, Swarm scope, and catalog visibility metadata."""
    if (
        kind in {"workflow", "method"}
        or slug.startswith(INTERNAL_CAPABILITY_PREFIXES)
        or slug in INTERNAL_EXPLICIT_SLUGS
    ):
        visibility = "internal"
    else:
        visibility = "public"

    if category.startswith("投资大师") or slug.endswith("-perspective"):
        group_id = "investors"
    else:
        group_id = SKILL_INSTITUTE_MAP.get(slug, "common")

    group = INSTITUTE_GROUP_BY_ID[group_id]
    if group_id == "common":
        skill_scope = "shared"
        skill_scope_label = "全 Agent 共用"
    elif group_id == "investors":
        skill_scope = "shared"
        skill_scope_label = "跨 Agent 审视视角"
    else:
        skill_scope = "dedicated"
        skill_scope_label = f"{group['name']} Agent 专属"

    return {
        "institute_group": group_id,
        "institute_group_label": group["name"],
        "institute_division": group["division"],
        "skill_scope": skill_scope,
        "skill_scope_label": skill_scope_label,
        "catalog_visibility": visibility,
    }
