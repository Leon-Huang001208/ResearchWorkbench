"""DataHub-routed overnight markets, news, economic calendar, and midday pulse feeds."""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research
from research_engine.ops.briefs.common import (
    _INDEX_ALIAS_TO_CANONICAL,
    MIDDAY_INDEX_ORDER,
    OVERNIGHT_INDEX_ORDER,
    _beijing_now,
    _f,
    _resolve_datahub_client,
    _table_exists,
)
from research_engine.ops.briefs.queries import _query_cross_asset_perf

log = logging.getLogger("research_engine.ops.market_briefs")


def _normalize_datahub_index_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index DataHub `get_index_quote` / `get_commodity_spot` rows by canonical ID.

    Handles both single-snapshot quote rows (`index_id`/`symbol`) and ascending historical
    bar series returned by `get_commodity_spot` (`asset`/`date`/`close`), picking the latest
    bar and deriving `pct_chg` from the previous close when absent.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_id = str(
            row.get("index_id")
            or row.get("index")
            or row.get("symbol")
            or row.get("code")
            or row.get("asset")
            or row.get("代码")
            or ""
        ).strip()
        if not raw_id:
            continue
        canon = _INDEX_ALIAS_TO_CANONICAL.get(raw_id.upper(), raw_id.upper())
        price = _f(row.get("price") if row.get("price") is not None else row.get("close"))
        if price is None:
            price = _f(row.get("last") if row.get("last") is not None else row.get("latest_price"))
        pct = _f(
            row.get("pct_chg")
            if row.get("pct_chg") is not None
            else (
                row.get("change_pct")
                if row.get("change_pct") is not None
                else row.get("pct_change")
            )
        )
        if pct is None and price is not None:
            yclose = _f(
                row.get("yclose")
                if row.get("yclose") is not None
                else (
                    row.get("pre_close")
                    if row.get("pre_close") is not None
                    else row.get("previous_close")
                )
            )
            if yclose is not None and yclose > 0:
                pct = (price / yclose - 1.0) * 100.0
        as_of = str(
            row.get("as_of")
            or row.get("trade_date")
            or row.get("date")
            or row.get("timestamp")
            or row.get("时间")
            or ""
        )[:10]
        grouped.setdefault(canon, []).append(
            {
                "symbol": str(row.get("symbol") or row.get("asset") or row.get("代码") or canon),
                "canonical_id": canon,
                "name": str(row.get("name") or row.get("简称") or canon),
                "price": price,
                "pct_chg": round(pct, 2) if pct is not None else None,
                "as_of": as_of,
                "amount": _f(row.get("amount") or row.get("turnover")),
                "market_closed": bool(row.get("market_closed")),
            }
        )

    by_id: dict[str, dict[str, Any]] = {}
    for canon, items in grouped.items():
        if len(items) > 1:
            items.sort(key=lambda item: str(item.get("as_of") or ""))
        latest = dict(items[-1])
        if latest.get("pct_chg") is None and len(items) >= 2:
            cur_px = latest.get("price")
            prev_px = items[-2].get("price")
            if cur_px is not None and prev_px is not None and prev_px > 0:
                latest["pct_chg"] = round((cur_px / prev_px - 1.0) * 100.0, 2)
        by_id[canon] = latest
    return by_id


def fetch_stock_quotes_via_datahub(
    symbols: list[str],
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> tuple[dict[str, dict[str, Any]], bool, str]:
    """Fetch live quotes for A-share holdings/watchlist via DataHub `get_stock_quote`.

    Returns ``(quotes_by_symbol, degraded, degraded_reason)``. Never crawls external URLs.
    """
    uniq = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
    if not uniq:
        return {}, False, ""
    client = _resolve_datahub_client(datahub_client)
    if client is None:
        return {}, True, "DataHub 客户端未就绪，已回退研究湖最近快照"

    try:
        env = client.execute_tool_sync("get_stock_quote", {"assets": uniq})
    except Exception as exc:  # noqa: BLE001
        log.warning("datahub_stock_quote_failed error=%s", exc)
        return {}, True, f"DataHub 行情接口异常（{type(exc).__name__}），已回退研究湖快照"

    if not isinstance(env, dict) or not env.get("ok") or env.get("degraded"):
        err = (env or {}).get("error") if isinstance(env, dict) else "unreachable"
        return {}, True, f"DataHub 实时行情暂不可达（{err or 'degraded'}），已回退研究湖快照"

    quotes: dict[str, dict[str, Any]] = {}
    for row in env.get("rows") or []:
        if not isinstance(row, dict):
            continue
        raw_sym = str(
            row.get("symbol") or row.get("asset") or row.get("code") or row.get("代码") or ""
        ).strip()
        if not raw_sym:
            continue
        m_pref = re.fullmatch(r"(SH|SZ|BJ)(\d{6})", raw_sym.upper())
        sym = f"{m_pref.group(2)}.{m_pref.group(1)}" if m_pref else raw_sym.upper()
        px = _f(row.get("price") if row.get("price") is not None else row.get("close"))
        if px is None:
            px = _f(row.get("last") if row.get("last") is not None else row.get("latest_price"))
        pct = _f(row.get("pct_chg") if row.get("pct_chg") is not None else row.get("change_pct"))
        if pct is None and px is not None:
            yclose = _f(
                row.get("yclose")
                if row.get("yclose") is not None
                else (
                    row.get("pre_close")
                    if row.get("pre_close") is not None
                    else row.get("previous_close")
                )
            )
            if yclose is not None and yclose > 0:
                pct = (px / yclose - 1.0) * 100.0
        quotes[sym] = {
            "symbol": sym,
            "price": px,
            "pct_chg": round(pct, 2) if pct is not None else None,
            "change_pct": round(pct, 2) if pct is not None else None,
            "as_of": str(
                row.get("as_of")
                or row.get("trade_date")
                or row.get("时间")
                or env.get("as_of")
                or ""
            )[:10],
            "source": "datahub_live",
        }
    if not quotes:
        return {}, True, "DataHub 返回空行情列表，已回退研究湖快照"
    return quotes, False, ""


def fetch_overnight_markets_via_datahub(
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> tuple[list[dict[str, Any]], bool, str]:
    """Fetch overnight global indices & macro benchmarks strictly via DataHub tools."""
    client = _resolve_datahub_client(datahub_client)
    degraded = False
    reasons: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}

    if client is None:
        degraded = True
        reasons.append("DataHub 客户端未就绪")
    else:
        recent_start = (_beijing_now().date() - timedelta(days=21)).isoformat()
        calls = [
            {
                "key": "global_v1",
                "tool_name": "get_index_quote",
                "arguments": {"index_set": "global-v1", "refresh": True},
            },
            {
                "key": "hxc",
                "tool_name": "get_index_quote",
                "arguments": {"index": "HXC", "refresh": True},
            },
            {
                "key": "a50",
                "tool_name": "get_index_quote",
                "arguments": {"index": "FTSE_A50", "refresh": True},
            },
            {
                "key": "xau",
                "tool_name": "get_commodity_spot",
                "arguments": {"asset": "XAUUSD", "start_date": recent_start},
            },
            {
                "key": "wti",
                "tool_name": "get_commodity_spot",
                "arguments": {"asset": "WTI", "start_date": recent_start},
            },
            {
                "key": "cnh",
                "tool_name": "get_index_quote",
                "arguments": {"index": "USDCNH", "refresh": True},
            },
        ]
        try:
            res_map = client.execute_many_sync(calls)
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_overnight_fetch_failed error=%s", exc)
            res_map = {}
            degraded = True
            reasons.append(f"DataHub 隔夜接口异常（{type(exc).__name__}）")

        core_ok = False
        for key, env in (res_map or {}).items():
            if isinstance(env, dict) and env.get("ok") and not env.get("degraded"):
                rows = env.get("rows") or []
                if rows:
                    by_id.update(_normalize_datahub_index_rows(rows))
                    if key == "global_v1":
                        core_ok = True
            elif key == "global_v1":
                degraded = True
                err = (env or {}).get("error") if isinstance(env, dict) else "unreachable"
                reasons.append(f"DataHub 全球指数暂不可达（{err or 'degraded'}）")
        if not core_ok and not by_id:
            degraded = True

    out: list[dict[str, Any]] = []
    for canon_id, zh_name, is_y, is_fx in OVERNIGHT_INDEX_ORDER:
        item = by_id.get(canon_id)
        if item and item.get("price") is not None:
            sym_out = {
                "FTSE_A50": "CHA50.SGX",
                "XAUUSD": "XAUUSD",
                "WTI": "WTI",
                "USDCNH": "USDCNH",
            }.get(canon_id, item["symbol"])
            out.append(
                {
                    "symbol": sym_out,
                    "name": zh_name,
                    "price": round(float(item["price"]), 4 if is_fx else 2),
                    "pct_chg": item.get("pct_chg"),
                    "as_of": item.get("as_of") or "",
                    "is_yield": is_y,
                    "is_fx": is_fx,
                    "market_closed": bool(item.get("market_closed")),
                }
            )

    # Local PIT lake fallback when DataHub returned nothing (never raw external urllib!)
    if not out and db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            for item in _query_cross_asset_perf(conn):
                if item.get("is_yield"):
                    continue
                out.append(
                    {
                        "symbol": item["symbol"],
                        "name": item["name"],
                        "price": item["close"],
                        "pct_chg": item["pct_chg"],
                        "as_of": item["as_of"],
                        "is_yield": False,
                        "is_fx": False,
                    }
                )
        if out and not degraded:
            degraded = True
            reasons.append("已回退本地研究湖最近收盘快照")

    return out, degraded, "；".join(dict.fromkeys(reasons))


def _classify_news_topic(text: str) -> str:
    """Assign a concise 2-char Chinese investment topic tag to a financial flash."""
    rules: tuple[tuple[str, tuple[str, ...]], ...] = (
        (
            "宏观",
            (
                "GDP",
                "CPI",
                "PPI",
                "PMI",
                "通胀",
                "非农",
                "失业率",
                "社融",
                "利率",
                "汇率",
                "LPR",
                "降息",
                "加息",
                "美联储",
                "鲍威尔",
                "缩表",
                "国债",
                "流动性",
                "统计局",
                "美国经济",
                "衰退",
                "出口",
                "美元",
                "人民币",
                "原油",
                "黄金",
            ),
        ),
        (
            "政策",
            (
                "国务院",
                "财政",
                "发改",
                "证监会",
                "金融监管",
                "工信",
                "商务部",
                "国资",
                "部委",
                "央行",
                "科创中心",
                "规划",
                "会议",
                "反倾销",
                "关税",
                "政策",
                "补贴",
                "法案",
            ),
        ),
        (
            "科技",
            (
                "AI",
                "人工智能",
                "GPU",
                "算力",
                "芯片",
                "半导体",
                "大模型",
                "机器人",
                "具身智能",
                "英伟达",
                "OpenAI",
                "量产",
                "面板",
                "ViP",
                "数据局",
                "云计算",
                "公共云",
                "词元",
                "新能源",
                "电池",
                "锂电",
                "光伏",
                "储能",
                "医药",
                "创新药",
                "通信",
                "量子",
                "低空",
            ),
        ),
        (
            "公司",
            (
                "公告",
                "立案",
                "回购",
                "减持",
                "增持",
                "吞吐量",
                "业绩",
                "中标",
                "定增",
                "并购",
                "重组",
                "财报",
                "分红",
                "停牌",
                "复牌",
                "参股",
                "控股",
                "订单",
                "产销",
                "总投资",
                "茅台",
            ),
        ),
        (
            "海外",
            (
                "美股",
                "纳斯达克",
                "道指",
                "标普",
                "欧股",
                "日经",
                "港股",
            ),
        ),
        (
            "产业",
            (
                "电力",
                "军工",
                "航运",
                "房地产",
                "楼市",
                "汽车",
                "白酒",
                "消费",
                "零售",
                "旅游",
            ),
        ),
    )
    for tag, kws in rules:
        if any(kw in text for kw in kws):
            return tag
    return "市场"


def _extract_news_speaker(text: str) -> str | None:
    """Detect speaker/entity prefix before colon to prevent single-speaker flooding."""
    for sep in ("：", ":"):
        if sep in text[:20]:
            head = text.split(sep, 1)[0].strip()
            if 1 < len(head) <= 18:
                return head
    return None


_NEWS_CACHE_PATH = Path.home() / ".research-workbench" / "cache" / "overnight_news.json"


_NEWS_CACHE_TTL_SECONDS = 48 * 3600


def _load_news_cache(cache_path: Path, *, limit: int) -> list[dict[str, Any]]:
    try:
        if not cache_path.is_file():
            return []
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        saved_ts = float(raw.get("saved_at_epoch") or 0.0)
        if saved_ts <= 0 or (datetime.now(UTC).timestamp() - saved_ts) > _NEWS_CACHE_TTL_SECONDS:
            return []
        cached = raw.get("items") or []
        return [
            dict(item) for item in cached[:limit] if isinstance(item, dict) and item.get("title")
        ]
    except (OSError, ValueError, TypeError):
        return []


def _save_news_cache(cache_path: Path, items: list[dict[str, Any]]) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"saved_at_epoch": datetime.now(UTC).timestamp(), "items": items}
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache_path)
    except OSError as exc:
        log.debug("overnight_news_cache_write_skipped error=%s", exc)


def fetch_overnight_news(
    *,
    limit: int = 5,
    timeout: float = 6.0,
    datahub_client: Any = None,
    cache_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch, rank, deduplicate & topic-tag high-signal financial flashes via DataHub `get_financial_news`."""
    resolved_cache = (
        cache_path
        if cache_path is not None
        else (_NEWS_CACHE_PATH if datahub_client is None else None)
    )
    client = _resolve_datahub_client(datahub_client)
    items: list[dict[str, Any]] = []
    if client is not None:
        for attempt in range(2):
            try:
                env = client.execute_tool_sync(
                    "get_financial_news",
                    {"limit": max(20, limit * 5)},
                    timeout=timeout,
                )
                if isinstance(env, dict):
                    rows = env.get("rows") or []
                    if rows and (env.get("ok") or env.get("error") == "partial"):
                        items = list(rows)
                        break
            except Exception as exc:  # noqa: BLE001
                log.warning("datahub_news_fetch_failed attempt=%d error=%s", attempt + 1, exc)
    if not items:
        return _load_news_cache(resolved_cache, limit=limit) if resolved_cache is not None else []

    fluff_kws = ("带队赴", "赴山东调研", "赴调研", "座谈会", "出席并致辞", "拜会", "考察调研")
    non_market_noise_re = re.compile(
        r"(袭击|致\d+人(?:死亡|遇难|受伤)|伤亡|车祸|坠毁|刑拘|遇难|身亡|枪击|爆炸案|"
        r"低温|高温|暴雨|大风|寒潮|降雪|大雾|沙尘|气象台|蓝色预警|黄色预警|橙色预警|红色预警|"
        r"空气质量|天气预报|地铁|景区|体育|足球|篮球|演艺|演唱会|濒死病猪|雨雪冰冻)"
    )
    market_anchor_kws = (
        "原油",
        "黄金",
        "油价",
        "金价",
        "美股",
        "A股",
        "港股",
        "国债",
        "汇率",
        "央行",
        "美联储",
        "OPEC",
        "航运",
        "半导体",
        "芯片",
        "关税",
        "制裁",
        "上市公司",
        "涨停",
        "跌停",
    )
    high_signal_kws = (
        "美联储",
        "央行",
        "LPR",
        "降息",
        "关税",
        "证监会",
        "财政",
        "发改委",
        "AI",
        "芯片",
        "半导体",
        "算力",
        "英伟达",
        "机器人",
        "国债",
        "黄金",
        "原油",
        "GDP",
        "CPI",
        "非农",
        "并购",
        "回购",
        "业绩",
        "茅台",
    )

    scored: list[tuple[int, int, dict[str, Any]]] = []
    demoted_noise: list[tuple[int, int, dict[str, Any]]] = []
    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        text = (
            str(
                it.get("title")
                or it.get("headline")
                or it.get("content_text")
                or it.get("summary")
                or ""
            )
            .strip()
            .replace("\n", " ")
        )
        text = re.sub(r"\s+", " ", text)
        if len(text) < 12:
            continue
        if any(k in text for k in fluff_kws):
            continue
        is_non_market_noise = bool(non_market_noise_re.search(text)) and not any(
            k in text for k in market_anchor_kws
        )
        tag = _classify_news_topic(text)
        base_score = int(_f(it.get("score") or it.get("importance")) or 1)
        sig_hits = sum(1 for k in high_signal_kws if k in text)
        tag_bonus = 6 if tag in {"宏观", "政策", "科技", "公司", "海外", "产业"} else 0
        priority = base_score * 10 + min(sig_hits, 3) * 4 + tag_bonus
        t_str = str(it.get("published_at") or it.get("time") or it.get("display_time") or "")[:16]
        entry = (
            priority,
            -idx,
            {
                "source": str(it.get("source") or "DataHub快讯"),
                "time": t_str,
                "tag": tag,
                "title": text[:92],
            },
        )
        if is_non_market_noise:
            demoted_noise.append(entry)
        else:
            scored.append(entry)

    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    if not scored and demoted_noise:
        demoted_noise.sort(key=lambda t: (t[0], t[1]), reverse=True)
        scored = demoted_noise
    out: list[dict[str, Any]] = []
    seen_prefix: set[str] = set()
    seen_speakers: set[str] = set()
    for _, _, item in scored:
        title = item["title"]
        key = title[:24]
        if key in seen_prefix:
            continue
        speaker = _extract_news_speaker(title)
        if speaker and speaker in seen_speakers:
            continue
        seen_prefix.add(key)
        if speaker:
            seen_speakers.add(speaker)
        out.append(item)
        if len(out) >= limit:
            break
    if out and resolved_cache is not None:
        _save_news_cache(resolved_cache, out)
    if not out and resolved_cache is not None:
        return _load_news_cache(resolved_cache, limit=limit)
    return out


def _clean_calendar_theme_title(raw: str) -> str:
    """Strip redundant trailing date/location boilerplate from CLS event titles."""
    txt = str(raw or "").strip()
    txt = re.sub(
        r"(将于|拟于|定于)\s*\d{1,2}月\d{1,2}日.*?(举行|召开|举办|开幕|启动|发布|上线).*$",
        "",
        txt,
    )
    txt = re.sub(r"^(202\d年?)\s*", "", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" ，,。；;")
    return txt[:30]


def fetch_today_calendar_summary(
    trade_date: str,
    *,
    horizon_days: int = 7,
    timeout: float = 5.0,
    datahub_client: Any = None,
    db_path: Path = DB_PATH,
) -> dict[str, list[str]]:
    """Fetch upcoming industry summits, macro events & IPOs strictly via DataHub `get_economic_calendar`."""
    macro: list[str] = []
    themes: list[str] = []
    corporate: list[str] = []
    try:
        start_d = date.fromisoformat(trade_date[:10])
    except ValueError:
        start_d = _beijing_now().date()
    end_d = start_d + timedelta(days=max(1, horizon_days))
    start_iso = start_d.isoformat()
    end_iso = end_d.isoformat()

    client = _resolve_datahub_client(datahub_client)
    rows: list[dict[str, Any]] = []
    official_rows: list[dict[str, Any]] = []
    if client is not None:
        calls = [
            {
                "key": "official_fomc",
                "tool_name": "get_economic_calendar",
                "arguments": {"scope": "official_schedule", "source_id": "fed_fomc"},
                "timeout": timeout,
            },
            {
                "key": "official_cpi",
                "tool_name": "get_economic_calendar",
                "arguments": {"scope": "official_schedule", "source_id": "bls_cpi"},
                "timeout": timeout,
            },
            {
                "key": "official_jobs",
                "tool_name": "get_economic_calendar",
                "arguments": {"scope": "official_schedule", "source_id": "bls_jobs"},
                "timeout": timeout,
            },
            {
                "key": "china",
                "tool_name": "get_economic_calendar",
                "arguments": {
                    "scope": "china_calendar",
                    "start_date": start_iso,
                    "end_date": end_iso,
                },
                "timeout": timeout,
            },
        ]
        try:
            res_map = client.execute_many_sync(calls)
            for key, env in (res_map or {}).items():
                if isinstance(env, dict) and env.get("ok"):
                    batch = env.get("rows") or []
                    if key.startswith("official_"):
                        official_rows.extend(batch)
                    else:
                        rows.extend(batch)
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_calendar_fetch_failed error=%s", exc)

    rows.extend(official_rows)
    if not rows:
        try:
            from research_engine.ops.datahub_client import load_lake_calendar_fallback

            fb = load_lake_calendar_fallback(
                start_date=start_iso, end_date=end_iso, db_path=db_path
            )
            if isinstance(fb, dict):
                rows.extend(fb.get("rows") or [])
        except Exception as exc:  # noqa: BLE001
            log.debug("lake_calendar_fallback_skipped error=%s", exc)

    def _collect_window(win_end_iso: str) -> tuple[list[str], list[str], list[str]]:
        w_macro: list[str] = []
        w_themes: list[str] = []
        w_corp: list[str] = []
        seen_t: set[str] = set()
        seen_m: set[str] = set()
        ipo_items: list[str] = []
        for ev in rows:
            if not isinstance(ev, dict):
                continue
            ev_dt = str(
                ev.get("occurrence_start")
                or ev.get("event_date")
                or ev.get("date")
                or ev.get("release_date")
                or ""
            )[:10]
            if ev_dt and (ev_dt < start_iso or ev_dt > win_end_iso):
                continue
            mmdd = ev_dt[5:] if len(ev_dt) >= 10 else ""
            raw_title = str(ev.get("title") or ev.get("event_name") or ev.get("name") or "").strip()
            if not raw_title:
                continue
            title = "美联储 FOMC 议息会议" if raw_title.lower() == "fomc meeting" else raw_title
            cat = str(
                ev.get("category") or ev.get("source_id") or ev.get("event_type") or ""
            ).lower()
            if "ipo" in cat or "新股" in title:
                clean_ipo = re.sub(r"^新股申购[：:]\s*", "", title).strip() or title
                lbl = f"{clean_ipo}({mmdd})" if mmdd else clean_ipo
                if lbl not in ipo_items:
                    ipo_items.append(lbl)
            elif "summit" in cat or "theme" in cat or "峰会" in title or "大会" in title:
                clean_t = _clean_calendar_theme_title(title)
                if clean_t and clean_t[:16] not in seen_t:
                    seen_t.add(clean_t[:16])
                    w_themes.append(f"{mmdd}  {clean_t}".strip())
            else:
                key = f"{mmdd}:{title[:16]}"
                if key not in seen_m:
                    seen_m.add(key)
                    w_macro.append(f"{mmdd}  {title[:30]}".strip())
        if ipo_items:
            w_corp.append("新股申购：" + "、".join(ipo_items[:4]))
        return w_macro, w_themes, w_corp

    macro, themes, corporate = _collect_window(end_iso)
    if not macro and not themes and not corporate and horizon_days < 14:
        ext_end_iso = (start_d + timedelta(days=14)).isoformat()
        macro, themes, corporate = _collect_window(ext_end_iso)

    next_anchors: list[str] = []
    if not macro and not themes and not corporate:
        anchor_end_iso = (start_d + timedelta(days=45)).isoformat()
        candidates: list[tuple[str, str]] = []
        seen_anchor: set[str] = set()
        for ev in rows:
            if not isinstance(ev, dict):
                continue
            ev_dt = str(
                ev.get("occurrence_start")
                or ev.get("event_date")
                or ev.get("date")
                or ev.get("release_date")
                or ""
            )[:10]
            if not ev_dt or ev_dt < start_iso or ev_dt > anchor_end_iso:
                continue
            raw_title = str(ev.get("title") or ev.get("event_name") or ev.get("name") or "").strip()
            if not raw_title:
                continue
            title = "美联储 FOMC 议息会议" if raw_title.lower() == "fomc meeting" else raw_title
            mmdd = ev_dt[5:] if len(ev_dt) >= 10 else ""
            key = f"{ev_dt}:{title[:16]}"
            if key in seen_anchor:
                continue
            seen_anchor.add(key)
            candidates.append((ev_dt, f"{mmdd} {title[:30]}".strip()))
        candidates.sort(key=lambda pair: pair[0])
        next_anchors = [label for _, label in candidates[:2]]

    return {
        "macro": macro[:4],
        "themes": themes[:5],
        "corporate": corporate[:2],
        "next_anchors": next_anchors,
    }


def fetch_midday_pulse_via_datahub(
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> tuple[
    list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], bool, str
]:
    """Fetch midday 5 broad indices, breadth/turnover pulse & live sectors strictly via DataHub.

    Returns ``(indices, pulse, top_sectors, bottom_sectors, degraded, degraded_reason)``.
    Falls back strictly to latest local PIT lake snapshot with ``degraded=True`` on failure.
    """
    client = _resolve_datahub_client(datahub_client)
    indices: list[dict[str, Any]] = []
    pulse: dict[str, Any] = {}
    top_sec: list[dict[str, Any]] = []
    bot_sec: list[dict[str, Any]] = []
    degraded = False
    reasons: list[str] = []

    by_id: dict[str, dict[str, Any]] = {}
    if client is None:
        degraded = True
        reasons.append("DataHub 客户端未就绪")
    else:
        latest_td = _beijing_now().date().isoformat()
        if db_path.is_file():
            try:
                with connect_research(db_path=db_path, readonly=True) as conn:
                    if _table_exists(conn, "bars_daily_raw"):
                        r_td = conn.execute(
                            "SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type='stock'"
                        ).fetchone()
                        if r_td and r_td[0]:
                            latest_td = str(r_td[0])[:10]
            except sqlite3.Error:
                pass
        calls = [
            {
                "key": "global_v1",
                "tool_name": "get_index_quote",
                "arguments": {"index_set": "global-v1", "refresh": True},
            },
            {
                "key": "szse",
                "tool_name": "get_index_quote",
                "arguments": {"index": "399001.SZ", "refresh": True},
            },
            {
                "key": "star_all",
                "tool_name": "get_index_quote",
                "arguments": {"index": "STAR_ALL", "refresh": True},
            },
            {
                "key": "limit_up_pool",
                "tool_name": "get_stock_board",
                "arguments": {"dataset": "limit_up_pool", "date": latest_td},
            },
        ]
        try:
            res_map = client.execute_many_sync(calls)
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_midday_fetch_failed error=%s", exc)
            res_map = {}
            degraded = True
            reasons.append(f"DataHub 午盘接口异常（{type(exc).__name__}）")

        for key in ("global_v1", "szse", "star_all"):
            env = (res_map or {}).get(key)
            if isinstance(env, dict) and env.get("ok") and not env.get("degraded"):
                by_id.update(_normalize_datahub_index_rows(env.get("rows") or []))
            elif key == "global_v1":
                degraded = True
                err = (env or {}).get("error") if isinstance(env, dict) else "unreachable"
                reasons.append(f"DataHub 实时指数暂不可达（{err or 'degraded'}）")

        lu_env = (res_map or {}).get("limit_up_pool")
        if isinstance(lu_env, dict) and lu_env.get("ok") and not lu_env.get("degraded"):
            lu_rows = lu_env.get("rows") or []
            if lu_rows:
                pulse["limit_up_count"] = len(lu_rows)
            raw_b_data = lu_env.get("data")
            b_data: dict[str, Any] = raw_b_data if isinstance(raw_b_data, dict) else {}
            for k in (
                "up_count",
                "down_count",
                "limit_up_count",
                "limit_down_count",
                "amount_bn",
                "estimated_full_day_bn",
                "volume_vs_yesterday_pct",
            ):
                if b_data.get(k) is not None:
                    pulse[k] = b_data[k]

    for canon_id, zh_name in MIDDAY_INDEX_ORDER:
        item = by_id.get(canon_id)
        if item and item.get("price") is not None:
            indices.append(
                {
                    "symbol": item["symbol"],
                    "name": zh_name,
                    "price": round(float(item["price"]), 2),
                    "pct_chg": item.get("pct_chg"),
                    "as_of": item.get("as_of") or "",
                }
            )

    # Estimate turnover from SSE + SZSE index quote rows if both returned by DataHub
    sse_item = by_id.get("SSE")
    szse_item = by_id.get("SZSE")
    if (
        pulse.get("amount_bn") is None
        and isinstance(sse_item, dict)
        and isinstance(szse_item, dict)
        and sse_item.get("amount")
        and szse_item.get("amount")
    ):
        amt_sum = float(sse_item["amount"]) + float(szse_item["amount"])
        if amt_sum > 0:
            amt_bn = round(amt_sum / 1e8, 1) if amt_sum > 1e7 else round(amt_sum, 1)
            bj = _beijing_now()
            is_morning = bj.weekday() < 5 and (9 <= bj.hour < 13)
            pulse["amount_bn"] = amt_bn
            pulse["is_full_day_actual"] = not is_morning
            pulse["estimated_full_day_bn"] = round(amt_bn * 1.75, 1) if is_morning else amt_bn

    # Fallback strictly to local PIT lake snapshot (NEVER raw external urllib!)
    if not indices and db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            cross_by_sym = {x["symbol"]: x for x in _query_cross_asset_perf(conn)}
            for sym_code, zh_name in (
                ("000001.SH", "上证指数"),
                ("399001.SZ", "深证成指"),
                ("399006.SZ", "创业板指"),
                ("000680.SH", "科创综指"),
                ("HSI.HK", "恒生指数"),
            ):
                c_item = cross_by_sym.get(sym_code)
                if c_item:
                    indices.append(
                        {
                            "symbol": sym_code,
                            "name": zh_name,
                            "price": c_item["close"],
                            "pct_chg": c_item["pct_chg"],
                            "as_of": c_item["as_of"],
                        }
                    )
        degraded = True
        if not reasons:
            reasons.append("已回退本地研究湖最近收盘快照")

    return indices, pulse, top_sec, bot_sec, degraded, "；".join(dict.fromkeys(reasons))
