"""Source humanization, deduplication, and bibliography helpers for FinGPT exporters."""

from __future__ import annotations

import math
import re
from typing import Any

from .models import ExportContext, _facade

_SOURCE_TOOL_LABELS: dict[str, str] = {
    "get_bond_basicinfo": "债券档案",
    "get_bond_issuer_financials": "发债主体财报",
    "get_bond_market_data": "债券行情与估值",
    "get_commodity_fundamentals": "大宗商品基本面",
    "get_commodity_spot": "大宗商品现货",
    "get_database_schema": "数据库表结构",
    "get_earnings_transcript": "业绩会纪要",
    "get_economic_calendar": "财经日历",
    "get_economic_series": "宏观经济序列",
    "get_etf_kline": "ETF K 线",
    "get_etf_quote": "ETF 行情",
    "get_financial_news": "财经新闻",
    "get_fund_detail": "基金档案与持仓",
    "get_fund_kline": "基金 K 线",
    "get_fund_nav": "基金净值",
    "get_fund_quote": "基金行情",
    "search_fund_info": "基金检索",
    "get_futures_kline": "期货 K 线",
    "get_futures_positions": "期货持仓",
    "get_global_fund_flows": "全球资金流向",
    "get_index_constituents": "指数成分股",
    "get_index_kline": "指数 K 线",
    "get_index_profile": "指数档案",
    "get_index_quote": "指数行情",
    "get_industry_chain_metrics": "产业链指标",
    "get_industry_classification": "行业分类",
    "get_intel_feed": "市场情报",
    "get_macro_allocation_signals": "宏观配置信号",
    "get_option_chain": "期权链",
    "get_prediction_market_odds": "预测市场赔率",
    "get_quant_factor_values": "量化因子值",
    "get_quant_portfolios_signals": "量化组合信号",
    "get_risk_model": "风险模型",
    "get_stock_board": "板块行情",
    "get_stock_consensus": "一致预期与盈利预测",
    "get_stock_financials": "财务报表",
    "get_stock_flow_margin": "资金流向与两融",
    "get_stock_holders_events": "股东与重要事件",
    "get_stock_kline": "个股 K 线",
    "get_stock_profile": "公司概况",
    "get_stock_quote": "个股行情",
    "get_stock_risk_metrics": "个股风险指标",
    "get_trading_calendar": "交易日历",
    "query_database_table": "数据库表查询",
    "query_external_dataset": "外部数据集查询",
    "read_research_report": "研报正文",
    "search_announcements": "公司公告",
    "search_assets": "标的检索",
    "search_quant_factors": "量化因子检索",
    "search_quant_papers": "量化论文检索",
    "search_research_reports": "研报检索",
    "search_wechat_articles": "公众号文章检索",
    "rwb_pit_allocate": "PIT 宏观与风格配置",
    "rwb_pit_diagnose_stock": "PIT 个股诊断",
    "rwb_pit_dynamic_frameworks": "PIT 常胜框架库",
    "rwb_pit_industry_cycles": "PIT 行业与商品周期",
    "rwb_pit_pattern_probabilities": "PIT 形态与筹码概率",
    "rwb_pit_quant_factors": "PIT 量化因子货架",
    "rwb_pit_query_stock_waves": "PIT 个股波段归因",
    "rwb_pit_wisdom_audit": "PIT 研报与名家核验",
    "search_knowledge": "知识库检索",
    "read_knowledge_doc": "知识库文档",
    "search_report_library": "研报库检索",
    "read_report_artifact": "研报库读取",
    "get_consensus_estimates": "一致预期与盈利预测",
    "web_search": "联网搜索",
}

_SOURCE_PROVIDER_LABELS: dict[str, str] = {
    "eastmoney_market": "东方财富",
    "eastmoney": "东方财富",
    "global_indices": "全球指数",
    "sina": "新浪财经",
    "tencent": "腾讯财经",
    "tinysoft": "天软",
    "zhiqiu_wechat": "知丘公众号",
    "gsdatabase": "国盛量化库",
    "baostock": "BaoStock",
    "akshare": "AKShare",
    "tushare": "Tushare",
    "wind": "Wind",
    "lixinger": "理杏仁",
    "ths": "同花顺",
    "cls": "财联社",
    "wallstreetcn": "华尔街见闻",
    "jin10": "金十数据",
    "cninfo": "巨潮资讯",
    "cnstock": "中证网",
    "csindex": "中证指数",
    "danjuan": "蛋卷基金",
    "etfrun": "ETF.run",
    "funddb": "韭圈儿",
    "cicc": "中金点睛",
    "aihot": "AI HOT",
    "daole": "道乐数据",
    "realfund": "RealFund",
    "tikhub": "TikHub",
    "golddata": "Golddata",
    "golddata-intel": "Golddata 情报",
    "fred": "美联储 FRED",
    "fed": "美联储",
    "nyfed": "纽约联储",
    "atlantafed": "亚特兰大联储",
    "treasury": "美国财政部",
    "bls": "美国劳工统计局",
    "worldbank": "世界银行",
    "wgc": "世界黄金协会",
    "lbma": "LBMA",
    "cftc": "CFTC",
    "cboe": "Cboe",
    "spdr": "SPDR",
    "moex": "MOEX",
    "yahoo": "Yahoo Finance",
    "nasdaq": "Nasdaq",
    "morningstar": "Morningstar",
    "tradingview": "TradingView",
    "forexfactory": "Forex Factory",
    "google-news": "Google News",
    "official-schedule": "官方日程",
    "rwb-pit": "RWB PIT 库",
    "rwb_pit": "RWB PIT 库",
    "alphadesk": "AlphaDesk",
}

_SOURCE_PARAM_LABELS: dict[str, str] = {
    "core-v1": "A 股核心宽基",
    "global-v1": "全球主要指数",
    "global-extended-v1": "全球扩展指数",
    "macro-tape-v1": "宏观资产看板",
    "terminal-v2": "终端核心指数",
    "overview": "总览",
    "summary": "摘要",
    "signals": "信号明细",
    "holdings": "持仓",
    "performance": "业绩表现",
    "valuation": "估值",
    "daily": "日频",
    "weekly": "周频",
    "quarter": "季报",
    "annual": "年报",
    "financial_highlights": "财务摘要",
    "indicators": "财务指标",
    "income": "利润表",
    "balance": "资产负债表",
    "cashflow": "现金流量表",
    "disclosure_body": "公告正文",
    "sina_market_page": "A 股全市场",
    "sina_source": "实时快照",
    "tencent_overseas": "港美股行情",
    "snapshot": "实时快照",
    "industry": "行业板块",
    "concept": "概念板块",
    "region": "地域板块",
    "northbound": "北向资金",
    "main_force": "主力资金",
    "china_calendar": "中国财经日历",
    "trading_economics": "全球宏观日历",
    "official_schedule": "官方日程",
    "forexfactory": "外汇财经日历",
}

_MACHINE_DUMP_RE = re.compile(
    r"(?:返回\s*\d+\s*条\s*DataHub\s*记录(?:\s*[·•]\s*字段[:：].*)?"
    r"|样例\s*\d+\s*条(?:\s*[·•]\s*字段[:：].*)?"
    r"|字段[:：]\s*[A-Za-z0-9_,\s./-]+"
    r"|\bcolumns\s*[:=]\s*\[[^\]]*\])",
    re.IGNORECASE,
)
_BIB_HEADING_KEYWORDS = (
    "参考文献与数据来源",
    "参考文献",
    "数据来源与参考",
    "参考来源",
    "参考资料",
    "数据来源",
    "references",
    "bibliography",
    "data sources",
    "sources",
)


def _humanize_source_param(raw_arg: str) -> str:
    ex = _facade()
    parts: list[str] = []
    for part in re.split(r"\s*[·•]\s*", raw_arg):
        clean = part.strip()
        if not clean:
            continue
        mapped = (
            ex._SOURCE_PARAM_LABELS.get(clean)
            or ex._SOURCE_PARAM_LABELS.get(clean.lower())
            or clean
        )
        parts.append(mapped)
    return " · ".join(parts)


def _strip_machine_dump(text: str) -> str:
    cleaned = _MACHINE_DUMP_RE.sub("", str(text or "")).strip()
    cleaned = re.sub(r"[\s·•\-—:：]+$", "", cleaned)
    cleaned = re.sub(r"^[\s·•\-—:：]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def humanize_source_title(raw_title: str, *, source_kind: str = "document") -> str:
    """Humanize machine tool/DataHub source titles and strip raw field dumps."""
    ex = _facade()
    stripped = ex._strip_machine_dump(raw_title)
    if source_kind == "datahub":
        stripped = re.sub(r"^DataHub\s*[·•:\-]\s*", "", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"^rwb_datahub/", "", stripped, flags=re.IGNORECASE).strip()
        m = re.match(r"^([a-z][a-z0-9_]*)(?:\s*[（(]([^）)]+)[）)])?$", stripped, re.IGNORECASE)
        if m:
            key = m.group(1).lower()
            mapped = ex._SOURCE_TOOL_LABELS.get(key)
            if mapped:
                arg = ex._humanize_source_param((m.group(2) or "").strip())
                return f"{mapped} · {arg}" if arg else mapped
    if stripped:
        return stripped
    return "DataHub 数据快照" if source_kind == "datahub" else "参考来源"


def humanize_source_provider(src: dict[str, Any]) -> str:
    """Convert internal provider codes (e.g. `eastmoney_market`, `ext_alphadesk`) into clean labels."""
    ex = _facade()
    raw = str(src.get("institution") or src.get("provider") or "").strip()
    low = raw.lower()
    without_ext = re.sub(r"^ext[_-]", "", low)
    without_dh = re.sub(r"^datahub\.", "", without_ext)
    mapped = (
        ex._SOURCE_PROVIDER_LABELS.get(raw)
        or ex._SOURCE_PROVIDER_LABELS.get(low)
        or ex._SOURCE_PROVIDER_LABELS.get(without_ext)
        or ex._SOURCE_PROVIDER_LABELS.get(without_dh)
        or raw
    )
    if src.get("local_lake_hit"):
        if not mapped or mapped.lower() == "datahub" or "本地" in mapped or "PIT" in mapped:
            return mapped if ("本地" in mapped or "PIT" in mapped) else "本地研究湖"
        return f"本地研究湖 · {mapped}"
    return mapped


def _format_source_date_short(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[T\s]", text)
    return m.group(1) if m else text[:32]


def _prepare_bibliography_sources(
    sources: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Deduplicate sources and build a 1:1 raw-ID -> sequential bibliography index `[1]..[N]` map."""
    ex = _facade()
    deduped_initial = ex.deduplicate_sources(sources)

    # Track web-source aliases merged by `deduplicate_sources` so inline citations keep resolving.
    url_to_primary_id: dict[str, str] = {}
    for item in deduped_initial:
        pid = str(item.get("id") or "").strip()
        if item.get("source_kind") == "web":
            nu = ex.normalize_web_url(item.get("url"))
            if nu and pid:
                url_to_primary_id[nu] = pid
            for alias in item.get("alias_urls") or []:
                au = ex.normalize_web_url(alias) if "://" in str(alias) else str(alias).strip()
                if au and pid:
                    url_to_primary_id[au] = pid

    final_sources: list[dict[str, Any]] = []
    seen_keys: dict[tuple[str, ...], int] = {}
    id_to_num: dict[str, int] = {}

    def _register_id(raw_id: Any, num: int) -> None:
        sid = str(raw_id or "").strip()
        if not sid:
            return
        id_to_num.setdefault(sid, num)
        id_to_num.setdefault(sid.upper(), num)
        if re.match(r"^S\d+$", sid, re.IGNORECASE):
            id_to_num.setdefault(sid[1:], num)
        elif sid.isdigit():
            id_to_num.setdefault(f"S{sid}", num)

    for src in deduped_initial:
        kind = str(src.get("source_kind") or "document").strip().lower()
        title_h = ex.humanize_source_title(
            str(src.get("title") or src.get("label") or src.get("dataset_id") or ""),
            source_kind=kind,
        )
        provider_h = ex.humanize_source_provider(src)
        date_s = ex._format_source_date_short(
            src.get("source_date") or src.get("as_of") or src.get("accessed_at")
        )
        norm_url = ex.normalize_web_url(src.get("url")) if kind == "web" else ""
        dataset_id = str(src.get("dataset_id") or "").strip()

        if kind == "web" and norm_url:
            dedup_key: tuple[str, ...] = ("web_url", norm_url)
        elif kind == "datahub" and dataset_id:
            dedup_key = ("datahub_ds", dataset_id)
        else:
            dedup_key = (kind, title_h.lower(), provider_h.lower(), date_s)

        existing_num = seen_keys.get(dedup_key)
        if existing_num is not None:
            _register_id(src.get("id"), existing_num)
            if src.get("citation_index"):
                _register_id(f"S{src['citation_index']}", existing_num)
            continue

        num = len(final_sources) + 1
        seen_keys[dedup_key] = num
        final_sources.append(src)
        _register_id(src.get("id"), num)
        if src.get("citation_index"):
            _register_id(f"S{src['citation_index']}", num)

    # Map any merged raw source IDs from the pre-deduplication ledger to their winning display index.
    for raw in sources:
        if not isinstance(raw, dict):
            continue
        rid = str(raw.get("id") or "").strip()
        if not rid or rid in id_to_num:
            continue
        if raw.get("source_kind") == "web":
            nu = ex.normalize_web_url(raw.get("url"))
            target_pid = url_to_primary_id.get(nu) if nu else None
            if target_pid and target_pid in id_to_num:
                _register_id(rid, id_to_num[target_pid])

    return final_sources, id_to_num


def _resolve_export_sources(ctx: ExportContext) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Ensure deduplicated bibliography sources & citation_map exist even for synthetic ExportContext."""
    ex = _facade()
    if not ctx.sources:
        return [], dict(ctx.citation_map)
    bib_sources, computed_map = ex._prepare_bibliography_sources(ctx.sources)
    merged_map = dict(computed_map)
    for k, v in ctx.citation_map.items():
        merged_map.setdefault(k, v)
    return bib_sources, merged_map


def _structured_source_entry(idx: int, src: dict[str, Any]) -> dict[str, str]:
    ex = _facade()
    kind = str(src.get("source_kind") or "document").strip().lower()
    kind_label = ex._SOURCE_KIND_LABELS.get(kind, kind)
    raw_title = str(src.get("title") or src.get("label") or src.get("dataset_id") or "")
    title = ex.humanize_source_title(raw_title, source_kind=kind)
    provider = ex.humanize_source_provider(src)
    date_label = ex._format_source_date_short(
        src.get("source_date") or src.get("as_of") or src.get("accessed_at")
    )
    url = str(src.get("url") or "").strip()

    meta_parts: list[str] = []
    if kind == "datahub":
        if provider and provider.lower() != "datahub":
            meta_parts.append(f"DataHub · {provider}")
        else:
            meta_parts.append("DataHub 权威数据")
    else:
        meta_parts.append(kind_label)
        if provider and provider.lower() not in {"web", "workspace", kind_label.lower()}:
            meta_parts.append(provider)
    if date_label:
        meta_parts.append(date_label)

    return {
        "num": str(idx),
        "title": title,
        "meta": " · ".join(p for p in meta_parts if p),
        "url": url,
    }


def _format_source_entry(idx: int, src: dict[str, Any]) -> str:
    ex = _facade()
    entry = ex._structured_source_entry(idx, src)
    extras = [p for p in (entry["meta"], entry["url"]) if p]
    if extras:
        return f"[{entry['num']}] {entry['title']}（{' · '.join(extras)}）"
    return f"[{entry['num']}] {entry['title']}"


def _markdown_has_equivalent_bibliography(
    markdown: str,
    sources: list[dict[str, Any]],
) -> bool:
    """Return True if the markdown already ends with an equivalent bibliography section."""
    ex = _facade()
    if not markdown or not sources:
        return False

    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    in_fence = False
    last_heading_idx = -1
    last_heading_text = ""

    for idx, line in enumerate(lines):
        s = line.strip()
        if s.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = ex._HEADING_RE.match(s)
        if m:
            last_heading_idx = idx
            last_heading_text = m.group(2).strip()

    if last_heading_idx < 0:
        return False

    norm_heading = re.sub(
        r"^(?:[一二三四五六七八九十百]+[、.．\s]+|\d+[.、)\s]+|第[一二三四五六七八九十\d]+[章部分节]\s*)",
        "",
        last_heading_text,
    ).strip()
    norm_heading_low = norm_heading.lower()
    is_bib_heading = any(
        norm_heading_low == kw or norm_heading_low.startswith(kw) for kw in ex._BIB_HEADING_KEYWORDS
    )
    if not is_bib_heading:
        return False

    tail_lines = [ln.strip() for ln in lines[last_heading_idx + 1 :] if ln.strip()]
    if not tail_lines:
        return False

    tail_blob = "\n".join(tail_lines)
    if norm_heading == "参考文献与数据来源":
        return True

    # For generic headings like `参考文献` / `References`, check whether entries overlap with sources.
    entry_lines = [
        ln
        for ln in tail_lines
        if re.match(r"^(?:[-*+]\s+|\d+\.\s+)?\[(?:S?\d+)\]", ln)
        or re.match(r"^(?:[-*+]\s+|\d+\.\s+)", ln)
    ]
    if not entry_lines:
        return False

    matched = 0
    for idx, src in enumerate(sources, start=1):
        entry = ex._structured_source_entry(idx, src)
        url = entry["url"]
        title = entry["title"]
        raw_title = str(src.get("title") or "").strip()
        if (
            (url and url in tail_blob)
            or (len(title) >= 4 and title in tail_blob)
            or (len(raw_title) >= 4 and raw_title in tail_blob)
        ):
            matched += 1

    required = 1 if len(sources) <= 2 else max(2, math.ceil(len(sources) * 0.5))
    return matched >= required
