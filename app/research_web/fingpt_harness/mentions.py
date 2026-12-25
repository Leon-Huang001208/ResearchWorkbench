"""Unified `@` Mentions search service for FinGPT V3-M2 (tickers, session files, knowledge, reports)."""

from __future__ import annotations

import asyncio
from typing import Any

from core.observability import get_logger

from ..asset_directory import pinyin_abbr
from ..store import StoreError

log = get_logger(__name__)

MAX_MENTION_LIMIT = 20
DEFAULT_MENTION_LIMIT = 8
_KNOWLEDGE_TIMEOUT_SECONDS = 2.5

# Compact built-in benchmark ticker catalog used when the online asset directory is offline/uninitialized
# or to ensure instant hits for major CN/HK/US equities, ETFs, and indices.
_FALLBACK_TICKERS: tuple[dict[str, Any], ...] = (
    # CN A-Share blue chips & popular research names
    {
        "symbol": "600519.SH",
        "code": "600519",
        "name": "贵州茅台",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("茅台", "gzmt", "moutai"),
    },
    {
        "symbol": "300750.SZ",
        "code": "300750",
        "name": "宁德时代",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("宁王", "ndsd", "catl"),
    },
    {
        "symbol": "300308.SZ",
        "code": "300308",
        "name": "中际旭创",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("旭创", "zjxc", "innolight"),
    },
    {
        "symbol": "000858.SZ",
        "code": "000858",
        "name": "五粮液",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("wly",),
    },
    {
        "symbol": "002594.SZ",
        "code": "002594",
        "name": "比亚迪",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("byd",),
    },
    {
        "symbol": "600036.SH",
        "code": "600036",
        "name": "招商银行",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("招行", "zsyh", "cmb"),
    },
    {
        "symbol": "601318.SH",
        "code": "601318",
        "name": "中国平安",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("平安", "zgpa", "pingan"),
    },
    {
        "symbol": "601899.SH",
        "code": "601899",
        "name": "紫金矿业",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("紫金", "zjky"),
    },
    {
        "symbol": "688256.SH",
        "code": "688256",
        "name": "寒武纪-U",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("寒武纪", "hwj", "cambricon"),
    },
    {
        "symbol": "601138.SH",
        "code": "601138",
        "name": "工业富联",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("富联", "gyfl"),
    },
    {
        "symbol": "300502.SZ",
        "code": "300502",
        "name": "新易盛",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("xys",),
    },
    {
        "symbol": "002475.SZ",
        "code": "002475",
        "name": "立讯精密",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("立讯", "lxjm"),
    },
    {
        "symbol": "300760.SZ",
        "code": "300760",
        "name": "迈瑞医疗",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("迈瑞", "mryl"),
    },
    {
        "symbol": "600900.SH",
        "code": "600900",
        "name": "长江电力",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("长电", "cjdl"),
    },
    {
        "symbol": "601088.SH",
        "code": "601088",
        "name": "中国神华",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("神华", "zgsh"),
    },
    {
        "symbol": "601398.SH",
        "code": "601398",
        "name": "工商银行",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("工行", "gsyh", "icbc"),
    },
    {
        "symbol": "300059.SZ",
        "code": "300059",
        "name": "东方财富",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("东财", "dfcf"),
    },
    {
        "symbol": "688981.SH",
        "code": "688981",
        "name": "中芯国际",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("中芯", "zxgj", "smic"),
    },
    {
        "symbol": "000333.SZ",
        "code": "000333",
        "name": "美的集团",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("美的", "mdjt", "midea"),
    },
    {
        "symbol": "600276.SH",
        "code": "600276",
        "name": "恒瑞医药",
        "market": "CN",
        "asset_type": "stock",
        "aliases": ("恒瑞", "hryy"),
    },
    # HK equities
    {
        "symbol": "00700.HK",
        "code": "00700",
        "name": "腾讯控股",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("腾讯", "txkg", "tencent", "700"),
    },
    {
        "symbol": "09988.HK",
        "code": "09988",
        "name": "阿里巴巴-W",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("阿里", "阿里巴巴", "albb", "alibaba", "9988"),
    },
    {
        "symbol": "03690.HK",
        "code": "03690",
        "name": "美团-W",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("美团", "mt", "meituan", "3690"),
    },
    {
        "symbol": "01810.HK",
        "code": "01810",
        "name": "小米集团-W",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("小米", "xm", "xiaomi", "1810"),
    },
    {
        "symbol": "01211.HK",
        "code": "01211",
        "name": "比亚迪股份",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("比亚迪港股", "byd", "1211"),
    },
    {
        "symbol": "00981.HK",
        "code": "00981",
        "name": "中芯国际",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("中芯港股", "smic", "981"),
    },
    {
        "symbol": "00883.HK",
        "code": "00883",
        "name": "中国海洋石油",
        "market": "HK",
        "asset_type": "stock",
        "aliases": ("中海油", "cnooc", "883"),
    },
    # US equities
    {
        "symbol": "AAPL.US",
        "code": "AAPL",
        "name": "苹果",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("apple", "aapl", "苹果公司"),
    },
    {
        "symbol": "NVDA.US",
        "code": "NVDA",
        "name": "英伟达",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("nvidia", "nvda", "ywd"),
    },
    {
        "symbol": "MSFT.US",
        "code": "MSFT",
        "name": "微软",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("microsoft", "msft", "wr"),
    },
    {
        "symbol": "GOOGL.US",
        "code": "GOOGL",
        "name": "谷歌",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("google", "alphabet", "googl", "goog"),
    },
    {
        "symbol": "AMZN.US",
        "code": "AMZN",
        "name": "亚马逊",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("amazon", "amzn", "ymx"),
    },
    {
        "symbol": "TSLA.US",
        "code": "TSLA",
        "name": "特斯拉",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("tesla", "tsla", "tsl"),
    },
    {
        "symbol": "META.US",
        "code": "META",
        "name": "Meta",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("meta", "facebook"),
    },
    {
        "symbol": "TSM.US",
        "code": "TSM",
        "name": "台积电",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("tsmc", "tsm", "tjd"),
    },
    {
        "symbol": "AVGO.US",
        "code": "AVGO",
        "name": "博通",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("broadcom", "avgo"),
    },
    {
        "symbol": "PDD.US",
        "code": "PDD",
        "name": "拼多多",
        "market": "US",
        "asset_type": "stock",
        "aliases": ("pdd", "pinduoduo"),
    },
    # Major ETFs
    {
        "symbol": "510300.SH",
        "code": "510300",
        "name": "沪深300ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("300etf", "hs300etf"),
    },
    {
        "symbol": "510500.SH",
        "code": "510500",
        "name": "中证500ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("500etf", "zz500etf"),
    },
    {
        "symbol": "159915.SZ",
        "code": "159915",
        "name": "创业板ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("cybetf",),
    },
    {
        "symbol": "588000.SH",
        "code": "588000",
        "name": "科创50ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("kc50etf",),
    },
    {
        "symbol": "513180.SH",
        "code": "513180",
        "name": "恒生科技ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("hskjetf", "恒科etf"),
    },
    {
        "symbol": "513100.SH",
        "code": "513100",
        "name": "纳指ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("nzetf", "纳斯达克etf"),
    },
    {
        "symbol": "510880.SH",
        "code": "510880",
        "name": "红利ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("hletf",),
    },
    {
        "symbol": "518880.SH",
        "code": "518880",
        "name": "黄金ETF",
        "market": "CN",
        "asset_type": "etf",
        "aliases": ("hjetf", "goldetf"),
    },
    # Major Indices
    {
        "symbol": "000001.SH",
        "code": "000001",
        "name": "上证指数",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("大盘", "上证", "szzs", "shcomp"),
    },
    {
        "symbol": "000300.SH",
        "code": "000300",
        "name": "沪深300",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("hs300", "csi300"),
    },
    {
        "symbol": "000905.SH",
        "code": "000905",
        "name": "中证500",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("zz500", "csi500"),
    },
    {
        "symbol": "000852.SH",
        "code": "000852",
        "name": "中证1000",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("zz1000", "csi1000"),
    },
    {
        "symbol": "399006.SZ",
        "code": "399006",
        "name": "创业板指",
        "market": "CN",
        "asset_type": "index",
        "aliases": ("cybz",),
    },
    {
        "symbol": "HSI.HI",
        "code": "HSI",
        "name": "恒生指数",
        "market": "HK",
        "asset_type": "index",
        "aliases": ("恒指", "hszs", "hangseng"),
    },
    {
        "symbol": "HSTECH.HI",
        "code": "HSTECH",
        "name": "恒生科技指数",
        "market": "HK",
        "asset_type": "index",
        "aliases": ("恒科", "hskj"),
    },
    {
        "symbol": "SP500.GI",
        "code": "SP500",
        "name": "标普500",
        "market": "US",
        "asset_type": "index",
        "aliases": ("spx", "bp500", "sp500"),
    },
    {
        "symbol": "NASDAQ.GI",
        "code": "NASDAQ",
        "name": "纳斯达克综合指数",
        "market": "US",
        "asset_type": "index",
        "aliases": ("纳指", "ixic", "nasdaq"),
    },
)


def _clamp_limit(limit: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int):
        return DEFAULT_MENTION_LIMIT
    return max(1, min(MAX_MENTION_LIMIT, limit))


def _format_ticker_item(
    *,
    symbol: str,
    code: str,
    name: str,
    market: str,
    asset_type: str,
) -> dict[str, Any]:
    clean_symbol = str(symbol or "").strip()
    clean_code = str(code or clean_symbol.split(".")[0]).strip()
    clean_name = str(name or clean_symbol).strip()
    clean_market = str(market or "CN").strip().upper()
    clean_type = str(asset_type or "stock").strip().lower()
    return {
        "kind": "ticker",
        "id": clean_symbol,
        "symbol": clean_symbol,
        "code": clean_code,
        "name": clean_name,
        "market": clean_market,
        "asset_type": clean_type,
        "subtitle": f"{clean_symbol} · {clean_market}",
    }


def _score_fallback_ticker(row: dict[str, Any], q_low: str) -> int:
    if not q_low:
        return 10
    sym_low = str(row["symbol"]).lower()
    code_low = str(row["code"]).lower()
    name_low = str(row["name"]).lower()
    py = pinyin_abbr(str(row["name"])).lower()
    aliases = [str(a).lower() for a in row.get("aliases") or ()]

    if q_low in {sym_low, code_low, name_low} or q_low in aliases:
        return 1000
    if sym_low.startswith(q_low) or code_low.startswith(q_low):
        return 800
    if name_low.startswith(q_low):
        return 750
    if py and (py == q_low or py.startswith(q_low)):
        return 700
    if any(a.startswith(q_low) for a in aliases):
        return 650
    if q_low in name_low:
        return 500
    if q_low in sym_low or q_low in code_low:
        return 450
    if any(q_low in a for a in aliases):
        return 400
    if py and q_low in py:
        return 350
    return 0


def search_tickers_for_mentions(
    query: str,
    *,
    research_service: Any = None,
    limit: int = DEFAULT_MENTION_LIMIT,
) -> list[dict[str, Any]]:
    """Search tickers via MarketDirectory when available, with compact offline benchmark fallback."""
    bounded = _clamp_limit(limit)
    q_clean = str(query or "").strip()
    q_low = q_clean.lower()
    results: list[dict[str, Any]] = []
    seen_symbols: set[str] = set()

    # 1. Try research_service.assets.directory (MarketDirectory.search) when query is non-empty
    directory = None
    if research_service is not None:
        assets = getattr(research_service, "assets", None)
        directory = getattr(assets, "directory", None) if assets is not None else None

    if directory is not None and callable(getattr(directory, "search", None)) and q_clean:
        try:
            payload = directory.search(q_clean, limit=bounded)
            raw_items = payload.get("items") if isinstance(payload, dict) else []
            for row in raw_items or []:
                if not isinstance(row, dict):
                    continue
                symbol = str(row.get("asset") or row.get("symbol") or "").strip()
                if not symbol:
                    continue
                sym_key = symbol.upper()
                if sym_key in seen_symbols:
                    continue
                seen_symbols.add(sym_key)
                results.append(
                    _format_ticker_item(
                        symbol=symbol,
                        code=str(row.get("code") or symbol.split(".")[0]),
                        name=str(row.get("name") or symbol),
                        market=str(row.get("market") or row.get("exchange") or "CN"),
                        asset_type=str(row.get("asset_type") or "stock"),
                    )
                )
                if len(results) >= bounded:
                    return results
        except Exception as exc:  # noqa: BLE001 - mentions search must degrade gracefully
            log.debug(
                "fingpt_mentions_directory_fallback",
                error_type=type(exc).__name__,
            )

    # 2. Supplement / fallback from built-in benchmark ticker catalog
    scored: list[tuple[int, int, dict[str, Any]]] = []
    for idx, row in enumerate(_FALLBACK_TICKERS):
        sym_key = str(row["symbol"]).upper()
        if sym_key in seen_symbols:
            continue
        score = _score_fallback_ticker(row, q_low)
        if score > 0:
            scored.append((score, -idx, row))
    scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    for _, _, row in scored:
        sym_key = str(row["symbol"]).upper()
        if sym_key in seen_symbols:
            continue
        seen_symbols.add(sym_key)
        results.append(
            _format_ticker_item(
                symbol=row["symbol"],
                code=row["code"],
                name=row["name"],
                market=row["market"],
                asset_type=row["asset_type"],
            )
        )
        if len(results) >= bounded:
            break
    return results


def search_session_files_for_mentions(
    orch: Any,
    *,
    session_id: str | None,
    query: str,
    limit: int = DEFAULT_MENTION_LIMIT,
) -> list[dict[str, Any]]:
    """List matching files in the specified external-harness session workspace (empty on missing/invalid sid)."""
    bounded = _clamp_limit(limit)
    sid = str(session_id or "").strip()
    if not sid or orch is None:
        return []
    try:
        orch._assert_external_session_row(sid)
        files = orch._workspace(sid).list_files()
    except (StoreError, OSError, ValueError, AttributeError):
        return []

    q_low = str(query or "").strip().lower()
    matched: list[tuple[int, float, dict[str, Any]]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        rel_path = str(item.get("path") or "").strip()
        name = str(item.get("name") or rel_path).strip()
        if not rel_path:
            continue
        score = 10
        if q_low:
            name_low = name.lower()
            path_low = rel_path.lower()
            if name_low == q_low or path_low == q_low:
                score = 100
            elif name_low.startswith(q_low):
                score = 80
            elif q_low in name_low:
                score = 60
            elif q_low in path_low:
                score = 40
            else:
                continue
        matched.append(
            (
                score,
                float(item.get("modified_at") or 0.0),
                {
                    "kind": "session_file",
                    "id": rel_path,
                    "path": rel_path,
                    "name": name,
                    "title": name,
                    "category": str(item.get("category") or "artifacts"),
                    "size_bytes": max(0, int(item.get("size_bytes") or 0)),
                    "subtitle": rel_path,
                },
            )
        )
    matched.sort(key=lambda tup: (tup[0], tup[1]), reverse=True)
    return [entry for _, _, entry in matched[:bounded]]


async def search_mentions(
    orch: Any,
    *,
    query: str = "",
    session_id: str | None = None,
    limit: int = DEFAULT_MENTION_LIMIT,
    research_service: Any = None,
    request: Any = None,
) -> dict[str, Any]:
    """Unified `@` mentions search across tickers, session files, private knowledge, and internal reports."""
    bounded = _clamp_limit(limit)
    q_clean = str(query or "").strip()[:120]
    effective_research = research_service or getattr(orch, "_research_service", None)

    tickers = search_tickers_for_mentions(
        q_clean,
        research_service=effective_research,
        limit=bounded,
    )
    session_files = search_session_files_for_mentions(
        orch,
        session_id=session_id,
        query=q_clean,
        limit=bounded,
    )

    knowledge_items: list[dict[str, Any]] = []
    report_items: list[dict[str, Any]] = []
    picker = None
    try:
        picker = orch.get_library_picker(research_service=effective_research)
    except Exception as exc:  # noqa: BLE001 - degrade gracefully
        log.debug("fingpt_mentions_picker_unavailable", error_type=type(exc).__name__)
        picker = None

    if picker is not None:
        try:
            kb_res = await asyncio.wait_for(
                picker.search_knowledge(q_clean, limit=bounded),
                timeout=_KNOWLEDGE_TIMEOUT_SECONDS,
            )
            for row in (kb_res or {}).get("items") or []:
                if not isinstance(row, dict):
                    continue
                sid_val = str(row.get("source_id") or "").strip()
                if not sid_val:
                    continue
                kb_name = str(row.get("kb_name") or "").strip()
                fmt = str(row.get("format") or "document").strip().lower()
                subtitle = (
                    " · ".join(bit for bit in (kb_name, fmt.upper() if fmt else "") if bit)
                    or "私有知识库"
                )
                knowledge_items.append(
                    {
                        "kind": "knowledge",
                        "id": sid_val,
                        "source_id": sid_val,
                        "title": str(row.get("title") or sid_val),
                        "version": str(row.get("version") or "1"),
                        "kb_name": kb_name,
                        "format": fmt,
                        "subtitle": subtitle,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_knowledge_skipped", error_type=type(exc).__name__)

        try:
            rep_res = picker.search_reports(q_clean, limit=bounded, request=request)
            for row in (rep_res or {}).get("items") or []:
                if not isinstance(row, dict):
                    continue
                sid_val = str(row.get("source_id") or "").strip()
                if not sid_val:
                    continue
                period = str(row.get("period_label") or "").strip()
                fmt = str(row.get("format") or "md").strip().lower()
                subtitle = (
                    " · ".join(bit for bit in (period, fmt.upper() if fmt else "") if bit)
                    or "内部研报库"
                )
                report_items.append(
                    {
                        "kind": "report",
                        "id": sid_val,
                        "source_id": sid_val,
                        "title": str(row.get("title") or sid_val),
                        "version": str(row.get("version") or "draft"),
                        "period_label": period,
                        "format": fmt,
                        "subtitle": subtitle,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_reports_skipped", error_type=type(exc).__name__)

    return {
        "query": q_clean,
        "tickers": tickers[:bounded],
        "session_files": session_files[:bounded],
        "knowledge": knowledge_items[:bounded],
        "reports": report_items[:bounded],
    }
