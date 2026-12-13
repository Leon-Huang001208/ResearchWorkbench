"""13 cleaned investment frameworks with dynamic routing, patch/major evolution, and wiki distillation."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class ResearchFramework:
    id: str
    name: str
    version: str
    category: str
    triggers: tuple[str, ...]
    datahub_tools: tuple[str, ...]
    checklist: tuple[str, ...]
    evolution_log: tuple[dict[str, str], ...] = field(default_factory=tuple)


BUILTIN_RESEARCH_FRAMEWORKS: tuple[ResearchFramework, ...] = (
    ResearchFramework(
        id="value-margin-of-safety",
        name="价值与安全边际框架",
        version="1.0.0",
        category="投资流派",
        triggers=("价值", "安全边际", "低估", "深度价值", "清算", "估值"),
        datahub_tools=("get_stock_financials", "get_stock_quote", "search_announcements"),
        checklist=("核验自由现金流与净现金", "测算下行风险与永久损失边界", "对比历史估值分位"),
    ),
    ResearchFramework(
        id="growth-moat-compounding",
        name="成长与护城河复利框架",
        version="1.0.0",
        category="投资流派",
        triggers=("成长", "护城河", "复利", "ROE", "高景气", "市占率"),
        datahub_tools=("get_stock_financials", "search_research_reports", "read_research_report"),
        checklist=("拆解营收与量价驱动", "评估竞争壁垒与定价权", "验证资本再投资回报率"),
    ),
    ResearchFramework(
        id="cyclical-supply-inflection",
        name="周期供需拐点框架",
        version="1.0.0",
        category="行业方法",
        triggers=("周期", "大宗", "供给", "产能出清", "库存", "涨价", "有色", "煤炭"),
        datahub_tools=("get_commodity_spot", "get_commodity_fundamentals", "get_futures_kline"),
        checklist=("追踪资本开支与在建产能", "核对库存周期与现货基差", "定位成本曲线边际产能"),
    ),
    ResearchFramework(
        id="consumer-channel-brand",
        name="消费品牌与渠道框架",
        version="1.0.0",
        category="行业方法",
        triggers=("消费", "白酒", "批价", "渠道库存", "品牌", "动销", "茅台"),
        datahub_tools=("get_stock_financials", "get_financial_news", "search_research_reports"),
        checklist=("跟踪终端动销与渠道库存天数", "核验批价与出厂价倒挂风险", "评估经销商现金流"),
    ),
    ResearchFramework(
        id="ai-semiconductor-chain",
        name="AI 与半导体七层科技链框架",
        version="1.0.0",
        category="行业方法",
        triggers=("AI", "半导体", "算力", "HBM", "晶圆", "光刻", "云厂", "CapEx"),
        datahub_tools=("get_industry_chain_metrics", "get_earnings_transcript", "get_stock_kline"),
        checklist=("对照北美云厂 CapEx 与指引", "核对上游设备/晶圆/存储景气度", "评估国产替代进度"),
    ),
    ResearchFramework(
        id="biotech-pipeline-rd",
        name="医药研发与管线框架",
        version="1.0.0",
        category="行业方法",
        triggers=("医药", "创新药", "管线", "临床", "FDA", "集采", "CXO"),
        datahub_tools=("search_announcements", "get_stock_financials", "search_research_reports"),
        checklist=(
            "拆解核心管线临床阶段与适应症空间",
            "核对现金跑道与研发费用率",
            "评估集采与医保谈判影响",
        ),
    ),
    ResearchFramework(
        id="financials-asset-quality",
        name="银行与保险资产质量框架",
        version="1.0.0",
        category="行业方法",
        triggers=("银行", "保险", "息差", "不良率", "拨备", "NBV", "内含价值"),
        datahub_tools=("get_stock_financials", "get_bond_market_data", "get_economic_series"),
        checklist=(
            "核验净息差与负债成本",
            "检查不良生成率与拨备覆盖率",
            "评估长端利率对利差损影响",
        ),
    ),
    ResearchFramework(
        id="dividend-cashflow-yield",
        name="红利与自由现金流框架",
        version="1.0.0",
        category="策略方法",
        triggers=("红利", "高股息", "分红", "自由现金流", "股息率", "公用事业"),
        datahub_tools=("get_stock_financials", "get_bond_market_data", "get_stock_quote"),
        checklist=(
            "计算股息率与十年国债利差",
            "核验分红覆盖率与资本开支峰值",
            "检查大股东分红诉求",
        ),
    ),
    ResearchFramework(
        id="event-driven-turnaround",
        name="困境反转与事件驱动框架",
        version="1.0.0",
        category="策略方法",
        triggers=("困境反转", "重组", "并购", "回购", "股权激励", "事件驱动"),
        datahub_tools=("search_announcements", "get_financial_news", "get_intel_feed"),
        checklist=(
            "识别催化剂时间表与兑现概率",
            "核验资产负债表生存底线",
            "跟踪管理层激励与增持动作",
        ),
    ),
    ResearchFramework(
        id="macro-liquidity-allocation",
        name="宏观流动性与大类资产框架",
        version="1.0.0",
        category="宏观策略",
        triggers=("宏观", "流动性", "美联储", "降息", "大类资产", "美债", "通胀"),
        datahub_tools=(
            "get_economic_series",
            "get_economic_calendar",
            "get_prediction_market_odds",
        ),
        checklist=(
            "核对通胀/就业与央行指引",
            "追踪全球流动性与美债曲线",
            "对照预测市场隐含降息路径",
        ),
    ),
    ResearchFramework(
        id="fund-manager-attribution",
        name="公募基金与经理归因框架",
        version="1.0.0",
        category="基金研究",
        triggers=("基金", "基金经理", "持仓", "归因", "风格漂移", "抱团", "ETF"),
        datahub_tools=("get_fund_detail", "get_fund_kline", "get_global_fund_flows"),
        checklist=(
            "核验超额收益与最大回撤",
            "检查行业/风格暴露与言行一致性",
            "评估规模容量与申赎流",
        ),
    ),
    ResearchFramework(
        id="earnings-review-comment",
        name="财报业绩点评框架",
        version="1.0.0",
        category="公司研究",
        triggers=("业绩点评", "季报", "年报", "超预期", "不及预期", "电话会"),
        datahub_tools=("get_stock_financials", "get_earnings_transcript", "read_research_report"),
        checklist=(
            "对比实际业绩与一致预期差异",
            "拆解毛利率与费用率变化",
            "摘录管理层最新指引与分歧",
        ),
    ),
    ResearchFramework(
        id="market-sentiment-crowding",
        name="市场情绪与拥挤度框架",
        version="1.0.0",
        category="交易择时",
        triggers=("拥挤度", "情绪", "龙虎榜", "资金流", "威科夫", "量价", "期权IV"),
        datahub_tools=("get_stock_board", "get_option_chain", "get_futures_positions"),
        checklist=(
            "核对行业成交占比与拥挤度分位",
            "跟踪期权隐含波动率与 PCR",
            "结合量价结构判断阶段位置",
        ),
    ),
)


def route_frameworks(
    question: str,
    *,
    top_k: int = 3,
    extra_frameworks: tuple[ResearchFramework, ...] = (),
) -> list[ResearchFramework]:
    """Dynamically select 1-3 best matching research frameworks for a user question."""
    pool = (*BUILTIN_RESEARCH_FRAMEWORKS, *extra_frameworks)
    lowered = question.strip().lower()
    scored: list[tuple[int, int, ResearchFramework]] = []
    for idx, fw in enumerate(pool):
        score = sum(1 for kw in fw.triggers if kw.lower() in lowered)
        if score > 0:
            scored.append((score, -idx, fw))
    scored.sort(reverse=True)
    selected = [item[2] for item in scored[: max(1, min(top_k, 3))]]
    if not selected:
        selected = [BUILTIN_RESEARCH_FRAMEWORKS[0]]
    log.info("framework_router_selected", count=len(selected), ids=[f.id for f in selected])
    return selected


def _bump_version(version: str, bump: Literal["patch", "major"]) -> str:
    parts = [int(p) for p in version.split(".")]
    while len(parts) < 3:
        parts.append(0)
    if bump == "major":
        return f"{parts[0] + 1}.0.0"
    return f"{parts[0]}.{parts[1]}.{parts[2] + 1}"


def evolve_framework(
    store_dir: Path,
    framework: ResearchFramework,
    *,
    bump: Literal["patch", "major"],
    note: str,
    added_rules: list[str],
) -> ResearchFramework:
    """Create a new versioned framework snapshot without overwriting prior versions."""
    store_dir.mkdir(parents=True, exist_ok=True)
    new_version = _bump_version(framework.version, bump)
    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    new_log = (
        *framework.evolution_log,
        {"from": framework.version, "to": new_version, "bump": bump, "note": note, "at": timestamp},
    )
    updated = ResearchFramework(
        id=framework.id,
        name=framework.name,
        version=new_version,
        category=framework.category,
        triggers=framework.triggers,
        datahub_tools=framework.datahub_tools,
        checklist=(*framework.checklist, *added_rules),
        evolution_log=new_log,
    )
    target = store_dir / f"{framework.id}_v{new_version}.json"
    target.write_text(json.dumps(asdict(updated), ensure_ascii=False, indent=2), encoding="utf-8")
    log.info(
        "framework_evolved",
        framework_id=framework.id,
        from_version=framework.version,
        to_version=new_version,
    )
    return updated


def _resolve_wiki_page_path(vault_root: Path, page_or_node_id: str) -> Path:
    """Resolve either V1 wiki/<page>.md or V2 research-wiki node_id across shallow domains."""
    v1_path = vault_root / "wiki" / f"{page_or_node_id}.md"
    if v1_path.is_file():
        return v1_path
    direct = vault_root / page_or_node_id
    if direct.is_file():
        return direct
    # V2 research-wiki lookup via wiki_index.sqlite or shallow directory scan
    index_db = vault_root / "wiki_index.sqlite"
    if index_db.is_file():
        import sqlite3

        with sqlite3.connect(f"file:{index_db}?mode=ro", uri=True) as conn:
            row = conn.execute(
                "SELECT rel_path FROM nodes WHERE node_id = ? LIMIT 1",
                (page_or_node_id,),
            ).fetchone()
            if row is not None:
                candidate = vault_root / str(row[0])
                if candidate.is_file():
                    return candidate
    for candidate in sorted(vault_root.glob(f"*/*{page_or_node_id}.md")):
        if candidate.stem == page_or_node_id:
            return candidate
    for candidate in sorted(vault_root.glob(f"*/*/{page_or_node_id}.md")):
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"wiki_page_missing:{v1_path}")


def distill_framework_from_wiki(
    vault_root: Path,
    *,
    framework_id: str,
    name: str,
    source_pages: list[str],
    triggers: list[str],
) -> ResearchFramework:
    """Distill a reusable framework from V1 llm_wiki pages or V2 research-wiki node_ids."""
    extracted: list[str] = []
    for page in source_pages:
        path = _resolve_wiki_page_path(vault_root, page)
        raw_text = path.read_text(encoding="utf-8")
        # Prefer V2 Current Active Thesis zone when present so historical Ledger noise is excluded
        active_marker = "## Current Active Thesis"
        ledger_marker = "## Thesis Evolution Ledger"
        if active_marker in raw_text:
            start = raw_text.find(active_marker)
            end = raw_text.find(ledger_marker, start)
            scope_text = raw_text[start:end] if end > start else raw_text[start:]
        else:
            scope_text = raw_text
        for line in scope_text.splitlines():
            stripped = line.strip()
            if stripped.startswith(("- ", "* ")) and len(stripped) > 4:
                item = stripped[2:].strip()
                if item and item not in extracted and not item.startswith("[["):
                    extracted.append(item)
    if not extracted:
        extracted = [f"参考自有 Wiki 页面：{', '.join(source_pages)}"]
    fw = ResearchFramework(
        id=framework_id,
        name=name,
        version="1.0.0",
        category="自有蒸馏框架",
        triggers=tuple(triggers),
        datahub_tools=("get_stock_financials", "search_research_reports"),
        checklist=tuple(extracted[:10]),
    )
    log.info("framework_distilled_from_wiki", framework_id=framework_id, rules=len(fw.checklist))
    return fw


def route_frameworks_with_wiki(
    question: str,
    *,
    wiki_root: Path | None = None,
    top_k: int = 3,
    extra_frameworks: tuple[ResearchFramework, ...] = (),
) -> dict[str, object]:
    """Route matching research frameworks and attach live research-wiki V2 Era hits."""
    selected = route_frameworks(question, top_k=top_k, extra_frameworks=extra_frameworks)
    wiki_nodes: list[dict[str, str]] = []
    if wiki_root is not None and (wiki_root / "wiki_index.sqlite").is_file():
        from ..llm_wiki.wiki_index import search_wiki_index

        db_file = wiki_root / "wiki_index.sqlite"
        hits = search_wiki_index(db_file, query=question, limit=4)
        if not hits and selected:
            # Fallback to matched trigger tokens from routed frameworks when natural-language query has no spaces
            matched_tokens = [
                kw for fw in selected for kw in fw.triggers if kw.lower() in question.lower()
            ]
            for token in matched_tokens[:3]:
                hits = search_wiki_index(db_file, query=token, limit=4)
                if hits:
                    break
        wiki_nodes = [
            {
                "node_id": hit.node_id,
                "title": hit.title,
                "domain": hit.domain,
                "sw1": hit.sw1,
                "active_era": hit.active_era,
                "rel_path": hit.rel_path,
            }
            for hit in hits
        ]
    return {
        "question": question,
        "frameworks": selected,
        "wiki_nodes": wiki_nodes,
    }
