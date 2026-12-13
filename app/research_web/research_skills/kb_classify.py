"""Research text classification, 31-SW1 tagging, and 1-Hop leaf router for research-wiki V2."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from app.research_web.llm_wiki.graph_schema import (
    SW1_NAME_TO_ID,
    ChangeRoute,
    get_wiki_logger,
)

log = get_wiki_logger(__name__)

_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "company_research": ("财报", "季报", "年报", "归母净利", "营收", "毛利率", "订单", "产能"),
    "industry_research": ("产业链", "景气度", "渗透率", "出货量", "供给", "需求", "装机"),
    "macro_strategy": ("GDP", "CPI", "PMI", "降息", "美联储", "FOMC", "流动性", "汇率", "国债"),
    "meeting_note": ("电话会", "纪要", "调研", "路演", "交流", "Q&A"),
    "quant_factor": ("因子", "回测", "IC", "夏普", "拥挤度", "动量", "波动率"),
}

# Full 31 Shenwan (SW 2021) Level-1 industry keyword dictionary
_INDUSTRY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "农林牧渔": ("生猪", "养殖", "能繁母猪", "猪价", "饲料", "种业", "禽类", "农林牧渔"),
    "基础化工": ("化工", "MDI", "尿素", "化肥", "氟化工", "制冷剂", "磷化工", "钛白粉", "民爆"),
    "钢铁": ("钢铁", "螺纹钢", "铁矿石", "特钢", "粗钢", "钢厂"),
    "有色金属": ("黄金", "铜", "铝", "稀土", "锂矿", "电解铝", "锡", "钨", "钼", "贵金属", "有色"),
    "电子": (
        "半导体",
        "芯片",
        "晶圆",
        "存储",
        "HBM",
        "DRAM",
        "NAND",
        "光刻",
        "消费电子",
        "PCB",
        "面板",
    ),
    "家用电器": ("家电", "白电", "空调", "冰箱", "洗衣机", "扫地机器人", "黑电", "小家电"),
    "食品饮料": ("白酒", "茅台", "批价", "乳制品", "啤酒", "饮料", "调味品", "零食", "食品饮料"),
    "纺织服饰": ("纺织", "服装", "鞋服", "品牌服饰", "运动服饰", "户外", "箱包"),
    "轻工制造": ("造纸", "包装", "家居", "定制家居", "出口链", "轻工"),
    "医药生物": (
        "创新药",
        "CXO",
        "临床",
        "管线",
        "医疗器械",
        "集采",
        "ADC",
        "中药",
        "医药",
        "生物制药",
    ),
    "公用事业": ("电力", "火电", "水电", "核电", "绿电", "燃气", "公用事业", "用电量"),
    "交通运输": (
        "航运",
        "航空",
        "机场",
        "快递",
        "物流",
        "港口",
        "高铁",
        "油运",
        "集运",
        "交通运输",
    ),
    "房地产": ("房地产", "地产", "商品房", "二手房", "土拍", "房企", "保交楼", "按揭"),
    "商贸零售": ("零售", "电商", "跨境电商", "百货", "免税", "黄金珠宝", "商贸"),
    "社会服务": ("酒店", "旅游", "景区", "餐饮", "教培", "人力资源", "社会服务"),
    "综合": ("综合类", "多元控股"),
    "建筑材料": ("水泥", "玻璃", "玻纤", "消费建材", "防水", "管材", "建材"),
    "建筑装饰": ("基建", "建筑", "工程", "央企基建", "化学工程", "专业工程", "装饰"),
    "电力设备": (
        "光伏",
        "锂电",
        "储能",
        "风电",
        "电网",
        "特高压",
        "逆变器",
        "宁德时代",
        "固态电池",
        "电力设备",
    ),
    "国防军工": ("军工", "航发", "导弹", "无人机", "卫星", "军船", "航空装备", "国防"),
    "计算机": (
        "AI",
        "大模型",
        "算力",
        "软件",
        "云计算",
        "服务器",
        "信创",
        "数据要素",
        "智驾算法",
        "计算机",
    ),
    "传媒": ("游戏", "影视", "出版", "广告", "短剧", "传媒", "院线", "IP"),
    "通信": (
        "光模块",
        "光通信",
        "800G",
        "1.6T",
        "CPO",
        "中际旭创",
        "新易盛",
        "运营商",
        "通信",
        "5G",
        "算力网络",
        "交换机",
        "IDC",
        "光纤",
    ),
    "银行": ("银行", "息差", "不良率", "城商行", "存款", "国有大行", "净息差"),
    "非银金融": ("券商", "保险", "资管", "两融", "寿险", "财险", "NBV", "非银"),
    "汽车": ("汽车", "新能源车", "整车", "汽零", "智能驾驶", "智驾", "比亚迪", "重卡", "摩托车"),
    "机械设备": (
        "机器人",
        "人形机器人",
        "工程机械",
        "机床",
        "叉车",
        "轨交设备",
        "仪器仪表",
        "机械",
    ),
    "煤炭": ("煤炭", "动力煤", "焦煤", "焦炭", "煤价", "神华"),
    "石油石化": ("原油", "布伦特", "WTI", "炼化", "天然气", "油服", "聚烯烃", "石化", "石油"),
    "环保": ("环保", "固废", "水务", "垃圾焚烧", "环卫", "碳中和"),
    "美容护理": ("化妆品", "医美", "护肤", "个护", "胶原蛋白", "玻尿酸", "美容护理"),
}

_THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "theme_ai_compute": (
        "光模块",
        "800G",
        "1.6T",
        "HBM",
        "算力",
        "AIDC",
        "GPU",
        "云厂CapEx",
        "大模型",
    ),
    "theme_dividend_lowvol": ("红利", "高股息", "自由现金流", "央国企", "险资举牌", "低波"),
}

_ROUTE_KEYWORDS: dict[ChangeRoute, tuple[str, ...]] = {
    "Falsified": (
        "证伪",
        "不及预期",
        "下修指引",
        "逻辑破坏",
        "停产",
        "立案调查",
        "爆雷",
        "业绩变脸",
    ),
    "Regime_Shift": (
        "范式切换",
        "拐点确立",
        "定价锚切换",
        "周期反转",
        "供给侧出清",
        "结构性转向",
        "新周期",
    ),
    "Marginal_Delta": ("分歧", "边际变化", "环比波动", "短期承压", "博弈", "争议", "阶段性扰动"),
    "Reinforce": ("验证", "兑现", "超预期", "持续放量", "上修", "景气延续", "强化"),
}

_CODE_RE = re.compile(
    r"\b([036][0-9]{5}(?:\.(?:SH|SZ))?|920[0-9]{3}(?:\.BJ)?|0?[0-9]{4}\.HK)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ClassificationResult:
    category: str
    industries: list[str] = field(default_factory=list)
    detected_codes: list[str] = field(default_factory=list)
    wiki_template: str = "source_note"


@dataclass(frozen=True)
class LeafRouteDecision:
    """Strict 1-Hop routing plan mapping an atomic intel item to <=2 direct leaf node_ids."""

    target_node_ids: tuple[str, ...]
    suggested_route: ChangeRoute
    sw1: str = ""
    sw2: str = ""
    themes: tuple[str, ...] = ()
    detected_codes: tuple[str, ...] = ()
    category: str = "general_research"
    reason: str = ""


def classify_research_text(
    text: str,
    *,
    industry_lookup: Callable[[str], str | None] | None = None,
) -> ClassificationResult:
    """Classify research text and map codes to SW1 industries using an RWB lookup callback."""
    normalized = text.strip()
    lowered = normalized.lower()
    scores = {
        cat: sum(1 for kw in keywords if kw.lower() in lowered)
        for cat, keywords in _CATEGORY_KEYWORDS.items()
    }
    best_cat = max(scores, key=lambda key: scores[key])
    category = best_cat if scores[best_cat] > 0 else "general_research"

    codes = list(dict.fromkeys(_CODE_RE.findall(normalized)))
    industries: list[str] = []
    if industry_lookup is not None:
        for code in codes:
            resolved = industry_lookup(code)
            if resolved and resolved not in industries:
                industries.append(resolved)

    first_line = lowered.splitlines()[0] if lowered else ""
    ind_hits: list[tuple[int, str]] = []
    for ind, keywords in _INDUSTRY_KEYWORDS.items():
        body_cnt = sum(1 for kw in keywords if kw.lower() in lowered)
        title_bonus = sum(2 for kw in keywords if kw.lower() in first_line)
        score = body_cnt + title_bonus
        if score > 0:
            ind_hits.append((score, ind))
    ind_hits.sort(key=lambda pair: (-pair[0], pair[1]))
    for _cnt, ind in ind_hits:
        if ind not in industries:
            industries.append(ind)

    template_map = {
        "company_research": "company_onepager",
        "industry_research": "industry_chain",
        "macro_strategy": "pricing_framework",
        "meeting_note": "company_changes_divergence",
    }
    wiki_template = template_map.get(category, "source_note")
    log.info(
        "skill_kb_classify_completed",
        category=category,
        industries=len(industries),
        codes=len(codes),
    )
    return ClassificationResult(
        category=category,
        industries=industries,
        detected_codes=codes,
        wiki_template=wiki_template,
    )


def infer_change_route(text: str) -> ChangeRoute:
    """Heuristically suggest one of the 4 thesis change routes from atomic intel text."""
    lowered = text.lower()
    for route in ("Falsified", "Regime_Shift", "Marginal_Delta", "Reinforce"):
        if any(kw.lower() in lowered for kw in _ROUTE_KEYWORDS[route]):
            return route
    return "Reinforce"


def route_atom_to_leaf_nodes(
    text: str,
    *,
    available_nodes: set[str] | None = None,
    industry_lookup: Callable[[str], str | None] | None = None,
    max_targets: int = 2,
) -> LeafRouteDecision:
    """Deterministically route an atomic intel item to at most 1-2 direct leaf node_ids (1-Hop)."""
    classified = classify_research_text(text, industry_lookup=industry_lookup)
    lowered = text.lower()
    themes = tuple(
        tid for tid, kws in _THEME_KEYWORDS.items() if any(kw.lower() in lowered for kw in kws)
    )
    sw1 = classified.industries[0] if classified.industries else ""
    suggested_route = infer_change_route(text)

    candidates: list[str] = []
    # 1. Direct company leaf nodes first (co_<6digits>)
    for code in classified.detected_codes:
        digits = re.sub(r"\D", "", code)
        if len(digits) in (5, 6):
            co_id = f"co_{digits}"
            if available_nodes is None or co_id in available_nodes:
                candidates.append(co_id)

    # 2. Direct SW1 industry leaf node
    for ind_name in classified.industries:
        ind_id = SW1_NAME_TO_ID.get(ind_name)
        if ind_id and (available_nodes is None or ind_id in available_nodes):
            candidates.append(ind_id)

    # 3. Fallback to macro/strategy/theme leaf if no company or industry matched
    if not candidates:
        if any(k in lowered for k in ("美联储", "fomc", "美债", "美元")):
            candidates.append("macro_us_fed")
        elif any(k in lowered for k in ("黄金", "央行购金", "comex")):
            candidates.append("macro_gold_cb")
        elif any(k in lowered for k in ("社融", "m1", "m2", "降准", "国债", "流动性")):
            candidates.append("macro_cn_credit")
        elif themes:
            candidates.extend(themes)
        elif classified.category == "macro_strategy":
            candidates.append("strat_regime_cycle")
        elif classified.category == "quant_factor":
            candidates.append("meth_pit_rules")

    filtered = [
        cid
        for cid in dict.fromkeys(candidates)
        if available_nodes is None or cid in available_nodes
    ][:max_targets]

    return LeafRouteDecision(
        target_node_ids=tuple(filtered),
        suggested_route=suggested_route,
        sw1=sw1,
        themes=themes,
        detected_codes=tuple(classified.detected_codes),
        category=classified.category,
        reason=f"category={classified.category}, sw1={sw1 or 'none'}, targets={len(filtered)}",
    )
