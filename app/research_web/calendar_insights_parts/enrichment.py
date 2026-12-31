"""Macro historical trend lookup, related local news matching, and push brief formatting."""

from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..datahub import pit_facade
from ..discovery.sources import safe_url, string
from .context_loaders import (
    _canonical_symbol,
    _sqlite_table_exists,
    _store_root_from_research,
)

log = get_logger(__name__)

# (region_hint_or_empty, keywords_any, series_id, display_name, unit)
_MACRO_SERIES_MAP: tuple[tuple[str, tuple[str, ...], str, str, str], ...] = (
    ("CN", ("财新", "服务业"), "CN_CAIXIN_PMI_SRV", "财新中国服务业 PMI", "点"),
    ("CN", ("财新", "pmi"), "CN_CAIXIN_PMI_MFG", "财新中国制造业 PMI", "点"),
    ("CN", ("非制造业", "pmi"), "CN_PMI_NON_MFG", "中国官方非制造业 PMI", "点"),
    ("CN", ("pmi", "制造业采购经理"), "CN_PMI_MFG", "中国官方制造业 PMI", "点"),
    ("CN", ("5年期", "lpr"), "CN_LPR_5Y", "中国 5 年期以上 LPR", "%"),
    ("CN", ("lpr", "贷款市场报价"), "CN_LPR_1Y", "中国 1 年期 LPR", "%"),
    ("CN", ("社融", "社会融资"), "CN_TSF_INCREMENT", "中国社会融资规模增量", "亿元"),
    ("CN", ("新增人民币贷款", "新增贷款"), "CN_TSF_RMB_LOAN", "中国新增人民币贷款", "亿元"),
    ("CN", ("m1",), "CN_M1_YOY", "中国 M1 同比", "%"),
    ("CN", ("m2",), "CN_M2_YOY", "中国 M2 同比", "%"),
    ("CN", ("cpi", "居民消费价格"), "CN_CPI_YOY", "中国 CPI 同比", "%"),
    ("CN", ("ppi", "工业生产者出厂"), "CN_PPI_YOY", "中国 PPI 同比", "%"),
    ("CN", ("gdp", "国内生产总值"), "CN_GDP_YOY", "中国 GDP 同比", "%"),
    (
        "CN",
        ("社零", "社会消费品零售", "零售总额"),
        "CN_RETAIL_SALES_YOY",
        "中国社会消费品零售同比",
        "%",
    ),
    (
        "CN",
        ("工业增加值", "规模以上工业"),
        "CN_INDUSTRIAL_VA_YOY",
        "中国规模以上工业增加值同比",
        "%",
    ),
    ("CN", ("固投", "固定资产投资"), "CN_FAI_YOY", "中国固定资产投资累计同比", "%"),
    ("CN", ("出口",), "CN_EXPORTS_YOY", "中国出口同比", "%"),
    ("CN", ("进口",), "CN_IMPORTS_YOY", "中国进口同比", "%"),
    ("CN", ("外汇储备",), "CN_FX_RESERVES_USD_100M", "中国外汇储备", "亿美元"),
    ("CN", ("失业率",), "CN_URBAN_UNEMPLOYMENT", "中国城镇调查失业率", "%"),
    ("CN", ("10年", "国债"), "CN_BOND_10Y", "中国 10 年期国债收益率", "%"),
    (
        "US",
        ("非农", "non-farm", "nonfarm", "payroll"),
        "US_NONFARM_PAYROLLS",
        "美国非农就业人数",
        "千人",
    ),
    ("US", ("失业率", "unemployment rate"), "US_UNEMPLOYMENT_RATE", "美国失业率", "%"),
    ("US", ("cpi", "通胀", "consumer price"), "US_CPI_INDEX", "美国 CPI 指数", "点"),
    (
        "US",
        ("fomc", "美联储", "联邦基金", "fed funds", "利率决议"),
        "US_FED_FUNDS_EFF",
        "美国联邦基金有效利率",
        "%",
    ),
    ("US", ("2年期", "2-year"), "US_BOND_2Y", "美国 2 年期国债收益率", "%"),
    (
        "US",
        ("10年期", "10-year", "美债", "国债", "treasury"),
        "US_BOND_10Y",
        "美国 10 年期国债收益率",
        "%",
    ),
    ("US", ("sofr",), "US_SOFR", "美国 SOFR 利率", "%"),
    ("US", ("tga", "财政部现金"), "US_TREASURY_TGA_CASH", "美国财政部 TGA 现金", "百万美元"),
)


def _match_macro_series(title: str, region: str = "") -> tuple[str, str, str] | None:
    text = string(title, 240).strip().lower()
    if not text:
        return None
    reg = string(region, 16).strip().upper()
    if not reg:
        if any(k in text for k in ("中国", "lpr", "社融", "财新", "国家统计局", "固投", "社零")):
            reg = "CN"
        elif any(
            k in text
            for k in ("美国", "美联储", "fomc", "非农", "美债", "treasury", "us ", "non-farm")
        ):
            reg = "US"

    for map_reg, keywords, series_id, display_name, unit in _MACRO_SERIES_MAP:
        if reg and map_reg != reg:
            continue
        if len(keywords) == 2 and keywords[0] in {"财新", "非制造业", "5年期"}:
            if all(k in text for k in keywords):
                return series_id, display_name, unit
        elif any(k in text for k in keywords):
            return series_id, display_name, unit
    return None


def get_macro_historical_trend(
    title: str,
    region: str = "",
    *,
    db_path: Path | None = None,
    limit: int = 6,
) -> dict[str, Any]:
    """Read-only lookup of the last N observations from WorkDisk PIT lake `macro_series_pit`."""
    bounded = max(2, min(int(limit or 6), 12))
    empty = {
        "available": False,
        "series_key": "",
        "series_name": "",
        "unit": "",
        "frequency": "",
        "latest_value": None,
        "previous_value": None,
        "delta": None,
        "points": [],
    }
    matched = _match_macro_series(title, region)
    if matched is None:
        return empty
    series_id, series_name, unit = matched

    try:
        resolved = db_path if db_path is not None else (pit_facade.select_root() / pit_facade.DB)
    except (pit_facade.LakeDenied, OSError):
        return empty
    if not resolved.is_file():
        return empty

    try:
        conn = pit_facade.open_readonly(resolved)
    except (pit_facade.LakeDenied, sqlite3.Error, OSError):
        return empty
    try:
        if not _sqlite_table_exists(conn, "macro_series_pit"):
            return empty
        rows = conn.execute(
            """
            SELECT business_date, value, frequency
            FROM macro_series_pit
            WHERE series_id = ? AND value IS NOT NULL
            ORDER BY business_date DESC
            LIMIT ?
            """,
            (series_id, bounded),
        ).fetchall()
    except sqlite3.Error as exc:
        log.warning(
            "calendar_macro_trend_read_failed", series_id=series_id, error_type=type(exc).__name__
        )
        return empty
    finally:
        conn.close()

    if len(rows) < 2:
        return empty
    ordered = list(reversed(rows))
    points: list[dict[str, Any]] = [
        {
            "date": str(r["business_date"])[:10],
            "value": round(float(r["value"]), 4),
        }
        for r in ordered
    ]
    latest_v = float(points[-1]["value"])
    prev_v = float(points[-2]["value"])
    return {
        "available": True,
        "series_key": series_id,
        "series_name": series_name,
        "unit": unit,
        "frequency": str(ordered[-1]["frequency"] or ""),
        "latest_value": latest_v,
        "previous_value": prev_v,
        "delta": round(latest_v - prev_v, 4),
        "points": points,
    }


_NEWS_QUERY_STOPWORDS = frozenset(
    {
        "发布",
        "公布",
        "窗口",
        "数据",
        "同比",
        "环比",
        "月率",
        "季率",
        "年率",
        "初值",
        "终值",
        "修正值",
        "财报",
        "预告",
        "公告",
        "会议",
        "预期",
        "今日",
        "官方",
        "日程",
        "中国",
        "美国",
        "全球",
        "市场",
        "指数",
        "行业",
        "公司",
    }
)


def _extract_related_news_tokens(q: str, stock_code: str) -> tuple[list[str], list[str]]:
    code_tokens: list[str] = []
    if stock_code:
        canon = _canonical_symbol(stock_code)
        if canon:
            code_tokens.append(canon.lower())
            bare = canon.split(".")[0].lower()
            if bare and bare != canon.lower():
                code_tokens.append(bare)
    raw = string(q, 200).strip()
    if not raw:
        return code_tokens, []
    raw_cleaned = re.sub(r"[（）()【】\[\]·:：,，。/\\|—–\-]+", " ", raw)
    tokens: list[str] = []
    seen: set[str] = set()
    for part in raw_cleaned.split():
        p = part.strip()
        if not p or p in _NEWS_QUERY_STOPWORDS:
            continue
        pl = p.lower()
        if len(pl) < 2:
            continue
        if pl not in seen:
            seen.add(pl)
            tokens.append(pl)
        for acr in re.findall(r"[A-Za-z]{2,8}", p):
            al = acr.lower()
            if al not in seen and al not in {"year", "week", "note", "bill", "month"}:
                seen.add(al)
                tokens.append(al)
    return code_tokens, tokens[:8]


def get_calendar_related_news(
    research: Any,
    *,
    q: str = "",
    stock_code: str = "",
    limit: int = 3,
    cache_path: Path | None = None,
) -> dict[str, Any]:
    """Read local `news-center-cache.json` (zero network I/O) and return up to `limit` matching flashes."""
    bounded = max(1, min(int(limit or 3), 6))
    clean_q = string(q, 200).strip()
    clean_code = _canonical_symbol(stock_code) if stock_code else ""
    empty = {"items": [], "query": clean_q, "stock_code": clean_code}

    code_tokens, text_tokens = _extract_related_news_tokens(clean_q, clean_code)
    if not code_tokens and not text_tokens:
        return empty

    resolved = cache_path
    if resolved is None:
        root = _store_root_from_research(research)
        if root is not None:
            preferred = root / "discovery" / "news-center-cache.json"
            resolved = preferred if preferred.is_file() else (root / "news-center-cache.json")
    if resolved is None or not resolved.is_file():
        return empty

    try:
        payload = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.debug("calendar_related_news_cache_read_failed", error_type=type(exc).__name__)
        return empty

    raw_items = payload.get("items") if isinstance(payload, dict) else []
    translations = payload.get("translations") if isinstance(payload, dict) else {}
    if not isinstance(raw_items, list):
        return empty
    if not isinstance(translations, dict):
        translations = {}

    cutoff_ms = int((time.time() - 48 * 3600) * 1000)
    scored: list[tuple[int, int, dict[str, Any]]] = []
    seen_titles: set[str] = set()
    for row in raw_items:
        if not isinstance(row, dict):
            continue
        ts = int(row.get("ts") or 0)
        if ts and ts < cutoff_ms:
            continue
        item_id = string(row.get("id"), 120).strip()
        raw_title = string(row.get("title"), 300).strip()
        zh_title = string(translations.get(item_id), 300).strip() if item_id else ""
        title = zh_title or raw_title
        text = string(row.get("text"), 600).strip()
        if not title:
            continue
        hay_title = f"{title} {raw_title}".lower()
        hay_text = text.lower()
        score = 0
        for ct in code_tokens:
            if ct in hay_title:
                score += 10
            elif ct in hay_text:
                score += 6
        for tt in text_tokens:
            if tt in hay_title:
                score += 4
            elif tt in hay_text:
                score += 2
        if score <= 0:
            continue
        norm_key = "".join(ch for ch in title.casefold() if ch.isalnum())[:36]
        if norm_key in seen_titles:
            continue
        seen_titles.add(norm_key)
        scored.append(
            (
                score,
                ts,
                {
                    "id": item_id or norm_key,
                    "title": title,
                    "ts": ts,
                    "src": string(row.get("src"), 40).strip() or "实时资讯",
                    "url": safe_url(row.get("url")) or "",
                    "text": text[:280],
                },
            )
        )

    scored.sort(key=lambda pair: (pair[0], pair[1]), reverse=True)
    return {
        "items": [entry for _, _, entry in scored[:bounded]],
        "query": clean_q,
        "stock_code": clean_code,
    }


def build_calendar_push_brief(
    items: list[dict[str, Any]],
    *,
    today: date,
    days: int = 7,
) -> tuple[str, str, int]:
    """Format next N days high-priority calendar items into a clean Markdown brief."""
    span = max(1, min(int(days or 7), 14))
    start_iso = today.isoformat()
    end_iso = (today + timedelta(days=span - 1)).isoformat()

    in_window = [it for it in items if start_iso <= str(it.get("date") or "") <= end_iso]

    holding_items = [it for it in in_window if it.get("is_holding")]
    watchlist_items = [
        it for it in in_window if it.get("is_watchlist") and not it.get("is_holding")
    ]
    logic_items = [it for it in in_window if it.get("is_logic_node") and not it.get("is_holding")]
    macro_mech_items = [
        it
        for it in in_window
        if not it.get("is_holding")
        and not it.get("is_watchlist")
        and not it.get("is_logic_node")
        and (
            it.get("importance") == "high"
            or it.get("category") == "holidays"
            or it.get("sub_category") in {"交易机制", "央行与流动性", "南向休市", "指数调样"}
        )
    ]

    seen_ids: set[str] = set()

    def _dedup(rows: list[dict[str, Any]], cap: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in rows:
            rid = str(r.get("id") or f"{r.get('date')}:{r.get('title')}")
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            out.append(r)
            if len(out) >= cap:
                break
        return out

    holding_items = _dedup(holding_items, 12)
    watchlist_items = _dedup(watchlist_items, 10)
    logic_items = _dedup(logic_items, 10)
    macro_mech_items = _dedup(macro_mech_items, 18)
    total_count = (
        len(holding_items) + len(watchlist_items) + len(logic_items) + len(macro_mech_items)
    )

    title = f"财经日历未来 {span} 天日程简报（{start_iso} ~ {end_iso}）"
    lines: list[str] = [f"### {title}", ""]

    def _fmt_row(it: dict[str, Any]) -> str:
        d = str(it.get("date") or "")
        t = str(it.get("time_label") or "全天")
        badge = str(it.get("kind_badge") or it.get("category_label") or "")
        head = f"- **{d} {t}** [{badge}] {it.get('title') or ''}"
        extras: list[str] = []
        if it.get("stock_code"):
            extras.append(str(it["stock_code"]))
        if it.get("logic_theme_name"):
            extras.append(f"主线:{it['logic_theme_name']}")
        if it.get("forecast"):
            extras.append(f"预期 {it['forecast']}")
        if it.get("previous"):
            extras.append(f"前值 {it['previous']}")
        return f"{head}（{' · '.join(extras)}）" if extras else head

    if holding_items:
        lines.append(f"**持仓防踩雷提醒（{len(holding_items)}）**")
        lines.extend(_fmt_row(it) for it in holding_items)
        lines.append("")
    if logic_items:
        lines.append(f"**Logic OS 逻辑验证节点（{len(logic_items)}）**")
        lines.extend(_fmt_row(it) for it in logic_items)
        lines.append("")
    if watchlist_items:
        lines.append(f"**自选公司日程（{len(watchlist_items)}）**")
        lines.extend(_fmt_row(it) for it in watchlist_items)
        lines.append("")
    if macro_mech_items:
        lines.append(f"**重磅宏观 / 央行流动性 / 交易机制与休市（{len(macro_mech_items)}）**")
        lines.extend(_fmt_row(it) for it in macro_mech_items)
        lines.append("")

    if total_count == 0:
        lines.append("未来窗口内暂无重磅宏观、持仓/自选或 Logic OS 验证日程。")

    return title, "\n".join(lines).strip(), total_count
