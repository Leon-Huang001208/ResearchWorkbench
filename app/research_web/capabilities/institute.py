"""Institute taxonomy (5 Macro/Strategy/Quant + 6 Industry + Common + 33 Investors) and visibility."""

from __future__ import annotations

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
    # 固定收益
    "rate-ma-timing-research": "fixed_income",
    # 金工量化（含因子、形态择时、基金与组合）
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
    # 产业研究（6 个产业 Agent 首批专属技能）
    "tech-capex-cycle": "tech",
    "manufacturing-capacity-cycle": "manufacturing",
    "consumer-channel-pricing": "consumer",
    "healthcare-pipeline-catalysts": "healthcare",
    "commodity-supply-demand-curve": "energy_materials",
    "financials-nim-asset-quality": "financials",
    # 公共研究底座（跨行业通用的公司/行业/财报/研报/资料/框架能力）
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
