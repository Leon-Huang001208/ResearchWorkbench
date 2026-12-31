"""Fixed public economic schedules projected from reviewed official parsers.

Preserves the frozen 3-source ``OFFICIAL_SOURCES`` (``fed_fomc``, ``bls_cpi``, ``bls_jobs``)
contract while exposing bounded China macro/LPR, CLS industry summit, Eastmoney IPO
calendar, and midday sector/turnover pulse parsers for DataHub adapters.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from typing import Any
from urllib.parse import urlencode

import httpx

from core.observability import get_logger

from ..event_timeline import sources
from ..store import StoreError
from .provider_http import (
    RetryPolicy,
    TimeoutBudget,
    async_stream_bytes_with_retry,
    build_httpx_client_kwargs,
    log_provider_http_failure,
)
from .providers import ProviderError
from .providers_event_sources import fetch_raw

log = get_logger(__name__)
OFFICIAL_SOURCES = ("fed_fomc", "bls_cpi", "bls_jobs")
CHINA_CALENDAR_SOURCES = ("cn_macro_lpr", "cn_industry_summit", "cn_ipo_schedule")
MAX_CAPTURE_BYTES = 2 * 1024 * 1024

_CLS_CALENDAR_URL = (
    "https://www.cls.cn/api/calendar/web/list?app=CailianpressWeb&flag=0&os=web&sv=7.7.5&type=0"
)
_BAIDU_MACRO_CALENDAR_URL = "https://finance.pae.baidu.com/api/financecalendar"
_EASTMONEY_IPO_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"

_MACRO_NOISE_KEYWORDS: tuple[str, ...] = (
    "钻井总数",
    "汽油库存",
    "精炼油",
    "天然气库存",
    "抵押贷款",
    "红皮书",
    "API原油",
    "EIA原油",
    "库欣",
    "商业原油",
)

_MACRO_FOCUS_KEYWORDS: tuple[str, ...] = (
    "LPR",
    "贷款市场报价利率",
    "PMI",
    "CPI",
    "PPI",
    "GDP",
    "社融",
    "M2",
    "美联储",
    "利率决议",
    "非农",
    "PCE",
    "零售销售",
    "贸易帐",
    "工业增加值",
    "央行",
    "失业率",
    "初请失业金",
    "耐用品订单",
    "消费者信心",
)

_KEY_COUNTRIES: tuple[str, ...] = ("中国", "美国", "美联储", "欧元区", "日本")


@dataclass(frozen=True)
class CalendarEvent:
    id: str
    date: str
    title: str
    end_date: str | None


@dataclass(frozen=True)
class CalendarCapture:
    source_id: str
    observed_at: str
    items: tuple[CalendarEvent, ...]
    raw_sha256: str | None = None
    captured_at: str | None = None
    parsed_at: str | None = None


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _clean_summit_title(raw: str) -> str:
    text = re.sub(r"\s+", " ", str(raw or "").strip())
    text = re.sub(r"^【[^】]{1,16}】", "", text).strip()
    return text[:80]


def _decode_json_payload(raw: bytes | str | dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, bytes):
        parsed = json.loads(raw.decode("utf-8", errors="replace"))
    else:
        parsed = json.loads(str(raw))
    if not isinstance(parsed, dict):
        raise TypeError("calendar_payload_not_object")
    return parsed


def parse_china_macro_calendar(
    raw: bytes | str | dict[str, Any],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[CalendarEvent, ...]:
    """Parse China/global key macro calendar: merge same-day 1Y/5Y LPR and strip drilling noise."""
    payload = _decode_json_payload(raw)
    result = payload.get("Result") or payload.get("result") or []
    if not isinstance(result, list):
        return ()

    start_iso = str(start_date)[:10] if start_date else None
    end_iso = str(end_date)[:10] if end_date else None

    seen: set[str] = set()
    lpr_by_day: dict[str, dict[str, str]] = {}
    collected: list[tuple[str, CalendarEvent]] = []

    for day_blk in result:
        if not isinstance(day_blk, dict):
            continue
        day_iso = str(day_blk.get("date") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day_iso):
            continue
        if start_iso and day_iso < start_iso:
            continue
        if end_iso and day_iso > end_iso:
            continue
        for idx, ev in enumerate(day_blk.get("list") or []):
            if not isinstance(ev, dict):
                continue
            title = str(ev.get("title") or "").strip()
            if not title or any(nk in title for nk in _MACRO_NOISE_KEYWORDS):
                continue
            star = int(_safe_float(ev.get("star") or ev.get("importance")) or 0)
            former_val = str(ev.get("formerVal") or "").strip()
            indicate_val = str(ev.get("indicateVal") or "").strip()

            if "LPR" in title and "中国" in title:
                slot = lpr_by_day.setdefault(day_iso, {})
                if "一年期" in title or "1年期" in title:
                    slot["1y"] = former_val
                elif "五年期" in title or "5年期" in title:
                    slot["5y"] = former_val
                continue

            is_key_country = any(k in title for k in _KEY_COUNTRIES)
            is_focus = any(fk in title for fk in _MACRO_FOCUS_KEYWORDS)
            if not is_key_country or not (is_focus or star >= 4):
                continue
            dedupe_key = f"{day_iso}:{title[:16]}"
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            short_title = re.sub(r"\(%?\)|\(亿元\)|\(亿美元\)|\(口\)", "", title).strip()
            extra = (
                f"（预{indicate_val}/前{former_val}）"
                if indicate_val
                else (f"（前{former_val}）" if former_val else "")
            )
            collected.append(
                (
                    day_iso,
                    CalendarEvent(
                        id=f"cn_macro_lpr:{day_iso}:{idx}",
                        date=day_iso,
                        title=f"{short_title[:36]}{extra}",
                        end_date=day_iso,
                    ),
                )
            )

    for day_iso, slot in sorted(lpr_by_day.items()):
        parts_lpr: list[str] = []
        if slot.get("1y"):
            parts_lpr.append(f"1Y前{slot['1y']}%")
        if slot.get("5y"):
            parts_lpr.append(f"5Y前{slot['5y']}%")
        suffix = f"（{' / '.join(parts_lpr)}）" if parts_lpr else ""
        collected.append(
            (
                day_iso,
                CalendarEvent(
                    id=f"cn_macro_lpr:{day_iso}:lpr",
                    date=day_iso,
                    title=f"中国 LPR 报价{suffix}",
                    end_date=day_iso,
                ),
            )
        )

    collected.sort(key=lambda pair: (pair[0], pair[1].id))
    return tuple(ev for _, ev in collected)


def parse_cls_summit_calendar(
    raw: bytes | str | dict[str, Any],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[CalendarEvent, ...]:
    """Parse CLS investment/summit calendar into deduplicated ``CalendarEvent`` items."""
    payload = _decode_json_payload(raw)
    data = payload.get("data") or []
    if not isinstance(data, list):
        return ()

    start_iso = str(start_date)[:10] if start_date else None
    end_iso = str(end_date)[:10] if end_date else None

    seen: set[str] = set()
    events: list[CalendarEvent] = []
    for day_blk in data:
        if not isinstance(day_blk, dict):
            continue
        day_iso = str(day_blk.get("calendar_day") or "")[:10]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day_iso):
            continue
        if start_iso and day_iso < start_iso:
            continue
        if end_iso and day_iso > end_iso:
            continue
        for idx, item in enumerate(day_blk.get("items") or []):
            if not isinstance(item, dict):
                continue
            raw_ev = item.get("event")
            ev: dict[str, Any] = raw_ev if isinstance(raw_ev, dict) else {}
            raw_title = str(ev.get("title") or item.get("title") or "").strip()
            star = int(_safe_float(ev.get("star") or item.get("star")) or 0)
            clean_title = _clean_summit_title(raw_title)
            if not clean_title or clean_title[:16] in seen:
                continue
            if star >= 4 or item.get("type") == 2:
                seen.add(clean_title[:16])
                events.append(
                    CalendarEvent(
                        id=f"cn_industry_summit:{day_iso}:{idx}",
                        date=day_iso,
                        title=clean_title,
                        end_date=day_iso,
                    )
                )
    return tuple(events)


def parse_eastmoney_ipo_schedule(
    raw: bytes | str | dict[str, Any],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> tuple[CalendarEvent, ...]:
    """Parse Eastmoney upcoming A-share IPO subscription rows into ``CalendarEvent`` items."""
    payload = _decode_json_payload(raw)
    raw_result = payload.get("result")
    result: dict[str, Any] = raw_result if isinstance(raw_result, dict) else {}
    rows = result.get("data") or []
    if not isinstance(rows, list):
        return ()

    start_iso = str(start_date)[:10] if start_date else None
    end_iso = str(end_date)[:10] if end_date else None

    events: list[CalendarEvent] = []
    seen: set[str] = set()
    for idx, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        name = str(row.get("SECURITY_NAME") or "").strip()
        code = str(row.get("SECURITY_CODE") or "").strip()
        apply_date = str(row.get("APPLY_DATE") or "")[:10]
        if not name or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", apply_date):
            continue
        if start_iso and apply_date < start_iso:
            continue
        if end_iso and apply_date > end_iso:
            continue
        key = f"{apply_date}:{name}"
        if key in seen:
            continue
        seen.add(key)
        label = f"新股申购：{name}（{code}）" if code else f"新股申购：{name}"
        events.append(
            CalendarEvent(
                id=f"cn_ipo_schedule:{apply_date}:{code or idx}",
                date=apply_date,
                title=label,
                end_date=apply_date,
            )
        )
    return tuple(events)


def parse_midday_sina_sectors(raw_text: str, *, top_n: int = 5) -> dict[str, list[dict[str, Any]]]:
    """Parse Sina intraday sector summary payload into top gainers and losers."""
    text = str(raw_text or "")
    if "{" not in text or "}" not in text:
        return {"top_sectors": [], "bottom_sectors": []}
    blob = text[text.index("{") : text.rindex("}") + 1]
    parsed = json.loads(blob)
    if not isinstance(parsed, dict):
        return {"top_sectors": [], "bottom_sectors": []}
    sectors: list[dict[str, Any]] = []
    for val in parsed.values():
        parts = str(val).split(",")
        if len(parts) >= 6:
            pct = _safe_float(parts[5])
            name = str(parts[1]).strip()
            if name and pct is not None:
                sectors.append({"name": name, "pct_chg": round(pct, 2)})
    sectors.sort(key=lambda x: x["pct_chg"], reverse=True)
    n = max(1, int(top_n))
    return {
        "top_sectors": sectors[:n],
        "bottom_sectors": list(reversed(sectors[-n:])) if sectors else [],
    }


def parse_tencent_index_turnover(
    raw_text: str,
    *,
    elapsed_minutes: int = 120,
    total_session_minutes: int = 240,
) -> dict[str, Any]:
    """Parse Tencent ``qt.gtimg.cn`` SH+SZ index quotes to compute turnover & full-day estimate."""
    total_amt_wan = 0.0
    matched = 0
    for line in str(raw_text or "").splitlines():
        if '="' not in line:
            continue
        parts = line.split('="', 1)[1].rstrip('";').split("~")
        if len(parts) > 37:
            amt_wan = _safe_float(parts[37])
            if amt_wan is not None and amt_wan > 0:
                total_amt_wan += amt_wan
                matched += 1
    amt_yi = round(total_amt_wan / 10000.0, 2) if total_amt_wan > 0 else None
    ratio = max(1, int(total_session_minutes)) / max(1, int(elapsed_minutes))
    est_yi = round(amt_yi * ratio, 2) if amt_yi is not None else None
    return {
        "matched_indices": matched,
        "morning_turnover_yi": amt_yi,
        "estimated_full_day_turnover_yi": est_yi,
    }


async def fetch_china_calendar(
    source_id: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> CalendarCapture:
    """Bounded async fetch for China macro LPR, CLS summit, and Eastmoney IPO calendars."""
    if source_id not in CHINA_CALENDAR_SOURCES:
        log.warning("china_calendar_source_rejected", source=source_id)
        raise StoreError("未开放该中国财经日历来源", "china_calendar_source_rejected", 422)

    today = date.today()
    start_iso = str(start_date)[:10] if start_date else today.isoformat()
    end_iso = str(end_date)[:10] if end_date else (today + timedelta(days=7)).isoformat()

    if source_id == "cn_macro_lpr":
        url = (
            _BAIDU_MACRO_CALENDAR_URL
            + "?"
            + urlencode(
                {
                    "start_date": start_iso,
                    "end_date": end_iso,
                    "market": "",
                    "cate": "economic_data",
                }
            )
        )
    elif source_id == "cn_industry_summit":
        url = _CLS_CALENDAR_URL
    else:
        url = (
            _EASTMONEY_IPO_URL
            + "?"
            + urlencode(
                {
                    "reportName": "RPTA_APP_IPOAPPLY",
                    "columns": "SECURITY_CODE,SECURITY_NAME,APPLY_DATE",
                    "filter": f"(APPLY_DATE>='{start_iso}')(APPLY_DATE<='{end_iso}')",
                    "pageSize": "12",
                }
            )
        )

    started = time.perf_counter()
    budget = TimeoutBudget(10.0)
    try:
        async with (
            asyncio.timeout(10),
            httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=10.0,
                    connect_timeout=5.0,
                    transport=transport,
                    follow_redirects=False,
                    strip_proxy=True,
                )
            ) as client,
        ):
            raw_bytes, _headers, _encoding = await async_stream_bytes_with_retry(
                client,
                "GET",
                url,
                headers={"User-Agent": "Mozilla/5.0 ResearchWorkbench personal reference"},
                policy=RetryPolicy(max_attempts=2, base_delay=0.05, max_delay=0.2),
                budget=budget,
                per_attempt_cap=10.0,
                max_bytes=MAX_CAPTURE_BYTES,
                provider=source_id,
            )
    except StoreError:
        raise
    except ProviderError as exc:
        if str(exc) == "response_size_limit":
            raise StoreError("财经日历响应大小超限", "china_calendar_response_limit", 502) from None
        log_provider_http_failure(
            log,
            "china_calendar_fetch_failed",
            provider=source_id,
            exc=exc,
            started_at=started,
            source=source_id,
        )
        raise StoreError("中国财经日历公开来源暂不可用", "china_calendar_unavailable", 502) from exc
    except (TimeoutError, httpx.HTTPError) as exc:
        log_provider_http_failure(
            log,
            "china_calendar_fetch_failed",
            provider=source_id,
            exc=exc,
            started_at=started,
            source=source_id,
        )
        raise StoreError("中国财经日历公开来源暂不可用", "china_calendar_unavailable", 502) from exc

    captured_at = datetime.now(UTC)
    try:
        if source_id == "cn_macro_lpr":
            items = parse_china_macro_calendar(raw_bytes, start_date=start_iso, end_date=end_iso)
        elif source_id == "cn_industry_summit":
            items = parse_cls_summit_calendar(raw_bytes, start_date=start_iso, end_date=end_iso)
        else:
            items = parse_eastmoney_ipo_schedule(raw_bytes, start_date=start_iso, end_date=end_iso)
    except (ValueError, TypeError) as exc:
        log.warning("china_calendar_parse_failed", source=source_id, error_type=type(exc).__name__)
        raise StoreError("中国财经日历解析失败", "china_calendar_parse_failed", 502) from exc

    parsed_at = datetime.now(UTC)
    if parsed_at < captured_at:
        raise StoreError("日历采集时钟倒退", "schedule_clock_regressed", 502)
    observed_at = parsed_at.isoformat()
    log.info("china_calendar_schedule_observed", source=source_id, rows=len(items))
    return CalendarCapture(
        source_id,
        observed_at,
        items,
        sha256(raw_bytes).hexdigest(),
        captured_at.isoformat(),
        observed_at,
    )


async def fetch_official_schedule(source_id: str, *, transport=None) -> CalendarCapture:
    if source_id not in OFFICIAL_SOURCES:
        log.warning("market_calendar_source_rejected")
        raise StoreError("未开放该财经日历来源", "market_calendar_source_rejected", 422)

    try:
        url, raw = await fetch_raw(source_id, transport=transport)
    except ProviderError as exc:
        log.warning("market_calendar_fetch_failed", source=source_id, code=str(exc))
        raise StoreError(
            "公开事件来源本次不可用，检查点已保留", "event_source_unavailable", 502
        ) from exc
    captured_at = datetime.now(UTC)
    if url != sources.endpoint(source_id) or len(raw) > MAX_CAPTURE_BYTES:
        log.warning("market_calendar_source_contract_mismatch", source=source_id)
        raise StoreError("财经日历来源或响应大小异常", "market_calendar_source_invalid", 502)
    parsed = sources.parse(source_id, raw)
    items = tuple(
        CalendarEvent(
            id=f"{source_id}:{row['external_id']}",
            date=row["occurrence_start"],
            title=row["title"],
            end_date=row["occurrence_end"],
        )
        for row in parsed["events"]
    )
    parsed_at = datetime.now(UTC)
    if parsed_at < captured_at:
        raise StoreError("日历采集时钟倒退", "schedule_clock_regressed", 502)
    log.info("market_calendar_schedule_observed", source=source_id, rows=len(items))
    return CalendarCapture(
        source_id,
        captured_at.isoformat(),
        items,
        sha256(raw).hexdigest(),
        captured_at.isoformat(),
        parsed_at.isoformat(),
    )
