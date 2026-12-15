"""External & local multi-source calendar fetchers and user bookmark/custom store.

Covers:
1. Baidu Gushitong financecalendar (global Chinese macro indicators + US/HK/A earnings)
2. Eastmoney datacenter-web (A-share IPO, earnings forecasts, dividends, unlocks, suspensions)
3. CLS investment calendar (conferences, expos, sports/industry events, index adjustments, exchange holidays)
4. CN / US / HK public statutory holidays (Nager.Date + HKSAR 1823)
5. Curated upcoming cross-quarter major conferences/events (CES, Davos, Two Sessions, etc.)
6. Persistent user bookmarks & custom tracked calendar events
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from core.observability import get_logger

from .discovery.sources import string

log = get_logger(__name__)

_HTTP_TIMEOUT = 4.5
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_ALLOWED_HOSTS = frozenset(
    {
        "finance.pae.baidu.com",
        "datacenter-web.eastmoney.com",
        "www.cls.cn",
        "date.nager.at",
        "www.1823.gov.hk",
    }
)

_REGION_PREFIX_MAP: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("中国", "内地", "沪深", "央行", "LPR", "社融", "上交所", "深交所"), "CN", "中国"),
    (("香港", "港交所", "恒生", "南向"), "HK", "香港"),
    (("美国", "美联储", "FOMC", "纽交所", "纳斯达克", "EIA", "API", "ADP", "初请"), "US", "美国"),
    (("欧元区", "欧洲", "德国", "法国", "意大利", "西班牙", "瑞士"), "EU", "欧元区"),
    (("日本", "日央行", "东京"), "JP", "日本"),
    (("英国", "英央行", "伦敦"), "GB", "英国"),
)

_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")

_HOLIDAY_ZH_MAP: dict[str, str] = {
    "New Year's Day": "元旦",
    "Martin Luther King, Jr. Day": "马丁·路德·金纪念日",
    "Washington's Birthday": "总统日",
    "Presidents' Day": "总统日",
    "Good Friday": "耶稣受难节",
    "Memorial Day": "阵亡将士纪念日",
    "Juneteenth National Independence Day": "六月节",
    "Independence Day": "美国独立日",
    "Labor Day": "美国劳工节",
    "Labour Day": "劳动节",
    "Columbus Day": "哥伦布日",
    "Veterans Day": "退伍军人节",
    "Thanksgiving Day": "感恩节",
    "Christmas Day": "圣诞节",
    "Christmas Eve": "平安夜",
    "Chinese New Year": "春节",
    "Lunar New Year's Day": "农历年初一",
    "Qingming Festival": "清明节",
    "Dragon Boat Festival": "端午节",
    "Mid-Autumn Festival": "中秋节",
    "National Day": "国庆节",
    "HKSAR Establishment Day": "香港特别行政区成立纪念日",
    "Chung Yeung Festival": "重阳节",
    "The Birthday of the Buddha": "佛诞",
    "Boxing Day": "节礼日",
}

# Major global & China recurring catalysts across quarters (non-PIT calendar preview)
_CURATED_MAJOR_EVENTS: tuple[dict[str, Any], ...] = (
    {
        "id": "curated:2026-12:cewc",
        "date": "2026-12-15",
        "title": "中央经济工作会议定调窗口（2027 财政与扩内需政策）",
        "sub_category": "政策会议",
        "kind_badge": "政策",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "宏观政策",
        "summary": "年度最高级别经济定调会议窗口，关注赤字率、化债与消费/科技产业支持方向。",
    },
    {
        "id": "curated:2027-01:ces",
        "date": "2027-01-06",
        "end_date": "2027-01-09",
        "title": "CES 2027 国际消费电子展（拉斯维加斯）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "US",
        "region_label": "美国",
        "importance": "high",
        "sector_tag": "AI硬件/消费电子",
        "summary": "全球消费电子与 AI 终端风向标，关注 AI PC、机器人、智能眼镜与算力新品发布。",
    },
    {
        "id": "curated:2027-01:davos",
        "date": "2027-01-18",
        "end_date": "2027-01-22",
        "title": "2027 世界经济论坛年会（达沃斯）",
        "sub_category": "政策会议",
        "kind_badge": "峰会",
        "region": "EU",
        "region_label": "欧元区",
        "importance": "high",
        "sector_tag": "全球宏观/AI治理",
        "summary": "各国政要、央行官员与跨国科技领袖年度对话。",
    },
    {
        "id": "curated:2027-01:ausopen",
        "date": "2027-01-18",
        "end_date": "2027-01-31",
        "title": "2027 澳大利亚网球公开赛开赛",
        "sub_category": "赛事活动",
        "kind_badge": "赛事",
        "region": "GLOBAL",
        "region_label": "全球",
        "importance": "medium",
        "sector_tag": "体育/运动服饰",
        "summary": "年度四大满贯揭幕战，关注运动品牌曝光与体育传媒热度。",
    },
    {
        "id": "curated:2027-03:mwc",
        "date": "2027-03-01",
        "end_date": "2027-03-04",
        "title": "MWC 2027 世界移动通信大会（巴塞罗那）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "EU",
        "region_label": "欧元区",
        "importance": "high",
        "sector_tag": "通信/5G-A/端侧AI",
        "summary": "全球通信与终端新品密集发布窗口。",
    },
    {
        "id": "curated:2027-03:two-sessions",
        "date": "2027-03-04",
        "end_date": "2027-03-11",
        "title": "2027 全国两会召开窗口（政府工作报告与年度目标）",
        "sub_category": "政策会议",
        "kind_badge": "政策",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "财政/产业政策",
        "summary": "明确全年 GDP 目标、赤字率、特别国债与重点产业支持方向。",
    },
    {
        "id": "curated:2027-03:gtc",
        "date": "2027-03-15",
        "end_date": "2027-03-18",
        "title": "NVIDIA GTC 2027 全球 AI 开发者大会（预期窗口）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "US",
        "region_label": "美国",
        "importance": "high",
        "sector_tag": "AI算力/半导体",
        "summary": "新一代 GPU 架构路线图、液冷与光互联方案及具身智能重磅发布窗口。",
    },
    {
        "id": "curated:2027-06:wwdc",
        "date": "2027-06-07",
        "end_date": "2027-06-11",
        "title": "Apple WWDC 2027 全球开发者大会（预期窗口）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "US",
        "region_label": "美国",
        "importance": "high",
        "sector_tag": "果链/端侧AI",
        "summary": "关注 iOS/macOS 端侧 AI 升级与硬件生态催化。",
    },
    {
        "id": "curated:2027-06:lujiazui",
        "date": "2027-06-18",
        "end_date": "2027-06-19",
        "title": "2027 陆家嘴论坛（预期窗口）",
        "sub_category": "政策会议",
        "kind_badge": "政策",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "金融/资本市场改革",
        "summary": "一行一局一会高层发声与资本市场制度改革重要观察窗口。",
    },
    {
        "id": "curated:2027-07:waic",
        "date": "2027-07-08",
        "end_date": "2027-07-10",
        "title": "WAIC 2027 世界人工智能大会（上海 · 预期窗口）",
        "sub_category": "产业大会",
        "kind_badge": "大会",
        "region": "CN",
        "region_label": "中国",
        "importance": "high",
        "sector_tag": "国产AI/机器人",
        "summary": "国产大模型、算力芯片与人形机器人集中展示。",
    },
)


def _infer_region_from_text(
    text: str, default: tuple[str, str] = ("GLOBAL", "全球")
) -> tuple[str, str]:
    clean = text.strip()
    for keywords, code, label in _REGION_PREFIX_MAP:
        if any(k in clean for k in keywords):
            return code, label
    return default


def _parse_float(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = str(raw).replace(",", "").strip()
    if not cleaned or cleaned in {"—", "-", "--", "待公布", "null", "None"}:
        return None
    m = _NUM_RE.search(cleaned)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def compute_surprise_direction(
    actual: str | None, forecast: str | None, previous: str | None = None
) -> str:
    a = _parse_float(actual)
    if a is None:
        return "pending"
    ref = _parse_float(forecast)
    if ref is None:
        ref = _parse_float(previous)
    if ref is None:
        return "flat"
    if a > ref + 1e-9:
        return "up"
    if a < ref - 1e-9:
        return "down"
    return "flat"


def _clean_val(raw: Any) -> str | None:
    text = string(raw, 40).strip()
    if not text or text in {"-", "--", "—", "null", "None", "nan"}:
        return None
    return text


def _fetch_json_sync(url: str, *, timeout: float = _HTTP_TIMEOUT) -> Any:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in _ALLOWED_HOSTS:
        raise ValueError(f"calendar_host_not_allowed:{parsed.hostname}")
    req = urllib.request.Request(
        url, headers={"User-Agent": _USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8-sig", errors="ignore")
    return json.loads(raw)


def _cache_dir_from_research(research: Any) -> Path:
    store = getattr(research, "store", None)
    data_dir = getattr(store, "data_dir", None) or getattr(store, "root", None)
    if isinstance(data_dir, (str, Path)) and str(data_dir):
        base = Path(data_dir) / "calendar_cache"
    else:
        base = Path.home() / ".research-workbench" / "cache" / "calendar"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return base


def _read_disk_cache(cache_dir: Path, key: str, max_age_s: float) -> Any | None:
    path = cache_dir / f"{key}.json"
    if not path.is_file():
        return None
    try:
        stat = path.stat()
        if time.time() - stat.st_mtime > max_age_s:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_disk_cache_stale(cache_dir: Path, key: str) -> Any | None:
    path = cache_dir / f"{key}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_disk_cache(cache_dir: Path, key: str, payload: Any) -> None:
    path = cache_dir / f"{key}.json"
    tmp = cache_dir / f".{key}.{os.getpid()}.tmp"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        log.debug("calendar_disk_cache_write_failed", key=key, error_type=type(exc).__name__)


async def _cached_fetch(
    cache_dir: Path,
    cache_key: str,
    fetcher: Any,
    *,
    ttl_s: float = 900.0,
    refresh: bool = False,
) -> tuple[Any, str]:
    if not refresh:
        cached = _read_disk_cache(cache_dir, cache_key, ttl_s)
        if cached is not None:
            return cached, "cached"
    try:
        data = await asyncio.to_thread(fetcher)
        if data is not None:
            _write_disk_cache(cache_dir, cache_key, data)
            return data, "ready"
    except Exception as exc:  # noqa: BLE001
        log.warning("calendar_source_fetch_failed", key=cache_key, error_type=type(exc).__name__)
    stale = _read_disk_cache_stale(cache_dir, cache_key)
    if stale is not None:
        return stale, "cached"
    return None, "unavailable"


def _extract_watchlist_sets(store: Any) -> tuple[set[str], set[str]]:
    """Return (full_codes e.g. 600519.SH, bare_codes e.g. 600519 / AAPL / 00700)."""
    full_codes: set[str] = set()
    bare_codes: set[str] = set()
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return full_codes, bare_codes
    watchlists = data.get("watchlists")
    iter_wl = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else watchlists if isinstance(watchlists, list) else []
    )
    for wl in iter_wl:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            raw = string(entry.get("asset") or entry.get("code"), 32).strip().upper()
            if not raw:
                continue
            full_codes.add(raw)
            bare_codes.add(raw.split(".")[0])
    return full_codes, bare_codes


def _is_watchlist_match(code: str, full_codes: set[str], bare_codes: set[str]) -> bool:
    if not code:
        return False
    upper = code.strip().upper()
    return upper in full_codes or upper.split(".")[0] in bare_codes


# ---------------------------------------------------------------------------
# 1. Baidu Gushitong Economic Data & Earnings (CN / HK / US)
# ---------------------------------------------------------------------------


def _normalize_baidu_economic(raw_days: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_days, list):
        return []
    out: list[dict[str, Any]] = []
    for day_block in raw_days:
        if not isinstance(day_block, dict):
            continue
        day_iso = string(day_block.get("date"), 16).strip()[:10]
        rows = day_block.get("list")
        if not day_iso or len(day_iso) != 10 or not isinstance(rows, list):
            continue
        for idx, row in enumerate(rows[:150]):
            if not isinstance(row, dict):
                continue
            title = string(row.get("title"), 220).strip()
            if not title:
                continue
            t_str = string(row.get("time"), 16).strip()
            time_label = t_str[:5] if len(t_str) >= 5 and ":" in t_str else "全天"
            star_raw = str(row.get("star") or "1").strip()
            imp = (
                "high" if star_raw in {"3", "4", "5"} else ("medium" if star_raw == "2" else "low")
            )
            # Keep major regions or >=2-star items to suppress micro-country noise
            region, region_label = _infer_region_from_text(title)
            if region == "GLOBAL" and imp == "low":
                continue
            prev_v = _clean_val(row.get("formerVal"))
            fcst_v = _clean_val(row.get("indicateVal"))
            act_v = _clean_val(row.get("pubVal"))
            surprise = compute_surprise_direction(act_v, fcst_v, prev_v)
            parts = []
            if prev_v:
                parts.append(f"前值 {prev_v}")
            if fcst_v:
                parts.append(f"预期 {fcst_v}")
            if act_v:
                parts.append(f"公布 {act_v}")
            out.append(
                {
                    "id": f"baidu_eco:{day_iso}:{time_label}:{idx}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": time_label,
                    "title": title,
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": region,
                    "region_label": region_label,
                    "currency": "",
                    "importance": imp,
                    "previous": prev_v,
                    "forecast": fcst_v,
                    "actual": act_v,
                    "surprise_direction": surprise,
                    "metric_primary": act_v or "待公布",
                    "metric_secondary": (
                        f"预期 {fcst_v}" if fcst_v else (f"前值 {prev_v}" if prev_v else "")
                    ),
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "",
                    "source": "百度股市通财经日历",
                    "source_url": "https://gushitong.baidu.com/",
                    "summary": " · ".join(parts) if parts else "全球宏观经济指标排期。",
                    "event_study_hint": "可结合该指标历史公布窗口在「事件与日历研究」检验 T-5 ~ T+20 表现。",
                }
            )
    return out


def _normalize_baidu_earnings(
    raw_days: Any,
    *,
    market: str,
    full_wl: set[str],
    bare_wl: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(raw_days, list):
        return []
    mkt_region = {"us": ("US", "美国"), "hk": ("HK", "香港"), "ab": ("CN", "中国")}.get(
        market, ("GLOBAL", "全球")
    )
    out: list[dict[str, Any]] = []
    for day_block in raw_days:
        if not isinstance(day_block, dict):
            continue
        day_iso = string(day_block.get("date"), 16).strip()[:10]
        rows = day_block.get("list")
        if not day_iso or len(day_iso) != 10 or not isinstance(rows, list):
            continue

        # Sort by market cap descending so blue chips always rank first
        def _cap(item: Any) -> float:
            try:
                return float(item.get("capitalization") or 0) if isinstance(item, dict) else 0.0
            except (TypeError, ValueError):
                return 0.0

        sorted_rows = sorted(rows, key=_cap, reverse=True)
        kept = 0
        for row in sorted_rows:
            if not isinstance(row, dict):
                continue
            code = string(row.get("code"), 24).strip().upper()
            name = string(row.get("name"), 80).strip()
            if not code or not name:
                continue
            cap = _cap(row)
            if market == "hk" and code.isdigit():
                code_norm = f"{code.zfill(5)}.HK"
            elif market == "ab" and code.isdigit() and len(code) == 6:
                suffix = (
                    "SH"
                    if code.startswith(("6", "9"))
                    else ("BJ" if code.startswith(("4", "8")) else "SZ")
                )
                code_norm = f"{code}.{suffix}"
            else:
                code_norm = code
            is_wl = _is_watchlist_match(code_norm, full_wl, bare_wl)
            # Keep top 12 by cap per day per market plus any watchlist match
            if not is_wl and kept >= 12:
                continue
            kept += 1
            rpt_type = string(row.get("reportType"), 120).strip() or "财报发布"
            time_hint = "盘前" if "盘前" in rpt_type else ("盘后" if "盘后" in rpt_type else "财报")
            imp = "high" if (is_wl or cap >= 2e10) else "medium"
            out.append(
                {
                    "id": f"baidu_earn:{market}:{day_iso}:{code_norm}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": time_hint,
                    "title": f"{name} · 财报发布",
                    "original_title": None,
                    "category": "company",
                    "category_label": "公司",
                    "sub_category": "财报",
                    "kind_badge": "财报",
                    "region": mkt_region[0],
                    "region_label": mkt_region[1],
                    "currency": "USD" if market == "us" else ("HKD" if market == "hk" else "CNY"),
                    "importance": imp,
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": code_norm,
                    "metric_secondary": rpt_type[:22],
                    "is_watchlist": is_wl,
                    "stock_code": code_norm,
                    "stock_name": name,
                    "sector_tag": f"{mkt_region[1]}财报",
                    "source": "百度股市通财报日历",
                    "source_url": "https://gushitong.baidu.com/",
                    "summary": f"{name}（{code_norm}）{rpt_type}。",
                    "event_study_hint": f"可针对 {code_norm} 财报发布窗口开展 T-5 ~ T+20 历史超额收益检验。",
                }
            )
    return out


async def fetch_baidu_calendar(
    cache_dir: Path,
    *,
    start_iso: str,
    end_iso: str,
    full_wl: set[str],
    bare_wl: set[str],
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    eco_key = f"baidu_eco_{start_iso}_{end_iso}"
    us_key = f"baidu_earn_us_{start_iso}_{end_iso}"
    hk_key = f"baidu_earn_hk_{start_iso}_{end_iso}"

    def _get_baidu(cate: str, market: str) -> Any:
        # Baidu financecalendar rejects spans wider than ~14 days; split month windows into <=12-day chunks.
        try:
            d0 = date.fromisoformat(start_iso)
            d1 = date.fromisoformat(end_iso)
        except ValueError:
            return []
        merged: list[Any] = []
        cur = d0
        while cur <= d1:
            chunk_end = min(cur + timedelta(days=11), d1)
            qs = urllib.parse.urlencode(
                {
                    "start_date": cur.isoformat(),
                    "end_date": chunk_end.isoformat(),
                    "market": market,
                    "cate": cate,
                }
            )
            data = _fetch_json_sync(f"https://finance.pae.baidu.com/api/financecalendar?{qs}")
            res = data.get("Result") if isinstance(data, dict) else None
            if isinstance(res, list):
                merged.extend(res)
            cur = chunk_end + timedelta(days=1)
        return merged

    (eco_raw, eco_st), (us_raw, us_st), (hk_raw, hk_st) = await asyncio.gather(
        _cached_fetch(
            cache_dir, eco_key, lambda: _get_baidu("economic_data", ""), ttl_s=600, refresh=refresh
        ),
        _cached_fetch(
            cache_dir, us_key, lambda: _get_baidu("report_time", "us"), ttl_s=1800, refresh=refresh
        ),
        _cached_fetch(
            cache_dir, hk_key, lambda: _get_baidu("report_time", "hk"), ttl_s=1800, refresh=refresh
        ),
    )

    items = [
        *_normalize_baidu_economic(eco_raw),
        *_normalize_baidu_earnings(us_raw, market="us", full_wl=full_wl, bare_wl=bare_wl),
        *_normalize_baidu_earnings(hk_raw, market="hk", full_wl=full_wl, bare_wl=bare_wl),
    ]
    status = (
        "ready" if "ready" in {eco_st, us_st, hk_st} else ("cached" if items else "unavailable")
    )
    return items, {
        "id": "baidu_finance_calendar",
        "label": "百度股市通宏观与海外财报",
        "status": status,
        "count": len(items),
    }


# ---------------------------------------------------------------------------
# 2. Eastmoney Datacenter Calendar (A-share IPO, Forecasts, Dividends, Unlocks)
# ---------------------------------------------------------------------------


def _em_query(
    report_name: str, flt: str, sort_col: str, page_size: int = 80
) -> list[dict[str, Any]]:
    qs = urllib.parse.urlencode(
        {
            "reportName": report_name,
            "columns": "ALL",
            "filter": flt,
            "pageNumber": 1,
            "pageSize": page_size,
            "sortColumns": sort_col,
            "sortTypes": -1,
        }
    )
    data = _fetch_json_sync(f"https://datacenter-web.eastmoney.com/api/data/v1/get?{qs}")
    result = data.get("result") if isinstance(data, dict) else None
    rows = result.get("data") if isinstance(result, dict) else None
    return rows if isinstance(rows, list) else []


async def fetch_eastmoney_calendar(
    cache_dir: Path,
    *,
    start_iso: str,
    end_iso: str,
    full_wl: set[str],
    bare_wl: set[str],
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    key = f"em_cal_{start_iso}_{end_iso}"

    def _fetch_all_em() -> dict[str, list[dict[str, Any]]]:
        payload: dict[str, list[dict[str, Any]]] = {}
        queries = (
            (
                "ipo",
                "RPTA_APP_IPOAPPLY",
                f"(APPLY_DATE>='{start_iso}')(APPLY_DATE<='{end_iso}')",
                "APPLY_DATE",
                40,
            ),
            (
                "ipo_list",
                "RPTA_APP_IPOAPPLY",
                f"(LISTING_DATE>='{start_iso}')(LISTING_DATE<='{end_iso}')",
                "LISTING_DATE",
                40,
            ),
            (
                "predict",
                "RPT_PUBLIC_OP_NEWPREDICT",
                f"(NOTICE_DATE>='{start_iso}')(NOTICE_DATE<='{end_iso}')",
                "NOTICE_DATE",
                60,
            ),
            (
                "bonus",
                "RPT_SHAREBONUS_DET",
                f"(EX_DIVIDEND_DATE>='{start_iso}')(EX_DIVIDEND_DATE<='{end_iso}')",
                "EX_DIVIDEND_DATE",
                50,
            ),
            (
                "lift",
                "RPT_LIFT_STAGE",
                f"(FREE_DATE>='{start_iso}')(FREE_DATE<='{end_iso}')",
                "FREE_DATE",
                50,
            ),
        )
        for name, rpt, flt, sort_col, size in queries:
            try:
                payload[name] = _em_query(rpt, flt, sort_col, size)
            except Exception as exc:  # noqa: BLE001
                log.debug("em_calendar_sub_failed", report=rpt, error_type=type(exc).__name__)
                payload[name] = []
        return payload

    raw, status = await _cached_fetch(cache_dir, key, _fetch_all_em, ttl_s=1200, refresh=refresh)
    if not isinstance(raw, dict):
        return [], {
            "id": "eastmoney_calendar",
            "label": "东财 A 股新股与公司提醒",
            "status": status,
            "count": 0,
        }

    items: list[dict[str, Any]] = []

    # IPO Subscribe
    for row in raw.get("ipo") or []:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE") or row.get("SECURITY_CODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME") or row.get("SECURITY_NAME_ABBR"), 60).strip() or code
        day = string(row.get("APPLY_DATE"), 16)[:10]
        if not code or len(day) != 10:
            continue
        price = row.get("ISSUE_PRICE")
        price_str = (
            f"发行价 {price}元"
            if price not in (None, "")
            else (string(row.get("MARKET_TYPE_NEW"), 20) or "新股申购")
        )
        is_wl = _is_watchlist_match(code, full_wl, bare_wl)
        items.append(
            {
                "id": f"em_ipo_apply:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "09:30",
                "title": f"{name} · 今日新股申购",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "新股",
                "kind_badge": "新股",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": "medium",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "pending",
                "metric_primary": code,
                "metric_secondary": price_str,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": string(row.get("MARKET_TYPE_NEW"), 24) or "A股新股",
                "source": "东方财富新股日历",
                "source_url": f"https://data.eastmoney.com/xg/xg/detail/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）{price_str}，申购代码 {string(row.get('APPLY_CODE'), 16) or '—'}。",
                "event_study_hint": "新股申购日历提醒，可用于跟踪打新节奏与板块抽血效应。",
            }
        )

    # IPO Listing
    for row in raw.get("ipo_list") or []:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE") or row.get("SECURITY_CODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME") or row.get("SECURITY_NAME_ABBR"), 60).strip() or code
        day = string(row.get("LISTING_DATE"), 16)[:10]
        if not code or len(day) != 10:
            continue
        price = row.get("ISSUE_PRICE")
        price_str = f"发行价 {price}元" if price not in (None, "") else "今日上市"
        is_wl = _is_watchlist_match(code, full_wl, bare_wl)
        items.append(
            {
                "id": f"em_ipo_list:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "09:30",
                "title": f"{name} · 今日新股上市",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "新股",
                "kind_badge": "上市",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": "high",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "pending",
                "metric_primary": code,
                "metric_secondary": price_str,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": string(row.get("MARKET_TYPE_NEW"), 24) or "A股上市",
                "source": "东方财富新股日历",
                "source_url": f"https://data.eastmoney.com/xg/xg/detail/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）今日上市交易，{price_str}。",
                "event_study_hint": "新股上市首日情绪可作为次新板块与市场风险偏好参考。",
            }
        )

    # Earnings Forecasts (A-share)
    for row in (raw.get("predict") or [])[:30]:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME_ABBR"), 60).strip()
        day = string(row.get("NOTICE_DATE"), 16)[:10]
        if not code or not name or len(day) != 10:
            continue
        ptype = string(row.get("PREDICT_TYPE"), 24) or "业绩预告"
        amp_lo = row.get("ADD_AMP_LOWER")
        amp_hi = row.get("ADD_AMP_UPPER")
        amp_str = ""
        if isinstance(amp_lo, (int, float)) and isinstance(amp_hi, (int, float)):
            amp_str = f"{amp_lo:+.0f}%~{amp_hi:+.0f}%"
        elif isinstance(amp_lo, (int, float)):
            amp_str = f"{amp_lo:+.0f}%"
        is_wl = _is_watchlist_match(code, full_wl, bare_wl)
        imp = (
            "high" if (is_wl or ptype in {"预增", "扭亏", "预亏", "首亏", "大幅上升"}) else "medium"
        )
        items.append(
            {
                "id": f"em_predict:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "盘后",
                "title": f"{name} · 业绩预告（{ptype}）",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "财报",
                "kind_badge": "预告",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": imp,
                "previous": None,
                "forecast": None,
                "actual": amp_str or ptype,
                "surprise_direction": (
                    "up"
                    if ptype in {"预增", "略增", "续盈", "扭亏"}
                    else ("down" if ptype in {"预减", "略减", "首亏", "续亏"} else "flat")
                ),
                "metric_primary": code,
                "metric_secondary": amp_str or ptype,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": "业绩预告",
                "source": "东方财富业绩预告",
                "source_url": f"https://data.eastmoney.com/bbsj/yjyg/{code.split('.')[0]}.html",
                "summary": string(row.get("PREDICT_CONTENT"), 240)
                or f"{name} 披露 {ptype} 业绩预告。",
                "event_study_hint": f"可检验 {code} 业绩预告披露后 T-5 ~ T+20 的超额收益漂移。",
            }
        )

    # Dividends Ex-Date
    for row in (raw.get("bonus") or [])[:25]:
        if not isinstance(row, dict):
            continue
        code = string(row.get("SECUCODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME_ABBR"), 60).strip()
        day = string(row.get("EX_DIVIDEND_DATE"), 16)[:10]
        if not code or not name or len(day) != 10:
            continue
        plan = string(row.get("IMPL_PLAN_PROFILE"), 80)
        if not plan and row.get("PRETAX_BONUS_RMB") not in (None, ""):
            plan = f"10派{row.get('PRETAX_BONUS_RMB')}元"
        is_wl = _is_watchlist_match(code, full_wl, bare_wl)
        items.append(
            {
                "id": f"em_bonus:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "开盘",
                "title": f"{name} · 分红除权除息",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "交易提醒",
                "kind_badge": "分红",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": "high" if is_wl else "low",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": code,
                "metric_secondary": plan[:20] or "除权除息",
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": "分红除权",
                "source": "东方财富分红日历",
                "source_url": f"https://data.eastmoney.com/yjfp/detail/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）今日除权除息：{plan or '分红实施'}。",
                "event_study_hint": "可跟踪高股息标的填权表现与红利风格资金节奏。",
            }
        )

    # Restricted-Share Unlocks
    lift_rows = sorted(
        [r for r in (raw.get("lift") or []) if isinstance(r, dict)],
        key=lambda r: float(r.get("LIFT_MARKET_CAP") or 0),
        reverse=True,
    )
    for row in lift_rows[:25]:
        code = string(row.get("SECUCODE"), 24).strip().upper()
        name = string(row.get("SECURITY_NAME_ABBR"), 60).strip() or code
        day = string(row.get("FREE_DATE"), 16)[:10]
        if not code or len(day) != 10:
            continue
        cap_wan = float(row.get("LIFT_MARKET_CAP") or 0)
        cap_yi = cap_wan / 10000.0
        cap_str = (
            f"解禁 {cap_yi:.1f}亿"
            if cap_yi >= 1.0
            else (f"解禁 {cap_wan:.0f}万" if cap_wan > 0 else "限售解禁")
        )
        is_wl = _is_watchlist_match(code, full_wl, bare_wl)
        imp = "high" if (is_wl or cap_yi >= 10.0) else "medium"
        items.append(
            {
                "id": f"em_lift:{day}:{code}",
                "date": day,
                "end_date": None,
                "time_label": "开盘",
                "title": f"{name} · 限售股解禁",
                "original_title": None,
                "category": "company",
                "category_label": "公司",
                "sub_category": "交易提醒",
                "kind_badge": "解禁",
                "region": "CN",
                "region_label": "中国",
                "currency": "CNY",
                "importance": imp,
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": code,
                "metric_secondary": cap_str,
                "is_watchlist": is_wl,
                "stock_code": code,
                "stock_name": name,
                "sector_tag": "限售解禁",
                "source": "东方财富解禁日历",
                "source_url": f"https://data.eastmoney.com/dxf/q/{code.split('.')[0]}.html",
                "summary": f"{name}（{code}）{cap_str}（{string(row.get('FREE_SHARES_TYPE'), 60) or '限售流通'}）。",
                "event_study_hint": f"大额解禁窗口可结合 {code} 历史筹码与 T-5 ~ T+20 表现评估供给压力。",
            }
        )

    return items, {
        "id": "eastmoney_calendar",
        "label": "东财 A 股新股与公司提醒",
        "status": status if items else ("empty" if status in {"ready", "cached"} else status),
        "count": len(items),
    }


# ---------------------------------------------------------------------------
# 3. CLS Investment Calendar (Conferences, Events, Index Rebalance, Holidays)
# ---------------------------------------------------------------------------


def _classify_cls_event(title: str) -> tuple[str, str, str]:
    """Return (sub_category, kind_badge, sector_tag)."""
    if any(
        k in title
        for k in ("指数", "样本股", "调样", "沪深300", "创业板指", "中证", "富时", "MSCI")
    ):
        return "指数调样", "调样", "宽基/指数"
    if any(
        k in title
        for k in (
            "世界杯",
            "奥运",
            "亚运",
            "网球",
            "大满贯",
            "马拉松",
            "电竞",
            "赛事",
            "联赛",
            "锦标赛",
            "F1",
            "NBA",
            "欧洲杯",
        )
    ):
        return "赛事活动", "赛事", "体育/消费"
    if any(
        k in title
        for k in (
            "国务院",
            "央行",
            "发改委",
            "证监会",
            "工信部",
            "财政部",
            "政治局",
            "两会",
            "会议",
            "听证",
            "立法",
            "关税",
            "政策",
            "白皮书",
        )
    ):
        return "政策会议", "政策", "政策监管"
    if any(
        k in title
        for k in (
            "大会",
            "峰会",
            "论坛",
            "博览会",
            "交易会",
            "展会",
            "发布会",
            "展览",
            "CES",
            "MWC",
            "GTC",
            "WWDC",
            "WAIC",
        )
    ):
        return "产业大会", "大会", "产业催化"
    return "产业大会", "活动", "事件催化"


def _holiday_badge_for(region: str, title: str) -> str:
    prefix = {"CN": "A", "HK": "港", "US": "美"}.get(region, "")
    if "半日" in title:
        return f"{prefix}半日" if prefix else "半日市"
    if "提前" in title:
        return f"{prefix}早收" if prefix else "早收"
    return f"{prefix}休" if prefix else "休市"


async def fetch_cls_calendar(
    cache_dir: Path,
    *,
    anchor: date,
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    token_iso = anchor.replace(day=1).isoformat()
    key = f"cls_cal_{token_iso}"

    def _fetch_cls() -> list[dict[str, Any]]:
        # Fetch current month (flag=2) and default upcoming window (flag=0)
        collected: list[dict[str, Any]] = []
        urls = [
            f"https://www.cls.cn/api/calendar/web/list?app=CailianpressWeb&flag=2&os=web&sv=7.7.5&token={anchor.isoformat()}&type=0",
            "https://www.cls.cn/api/calendar/web/list?app=CailianpressWeb&flag=0&os=web&sv=7.7.5&type=0",
        ]
        seen_ids: set[str] = set()
        for url in urls:
            try:
                data = _fetch_json_sync(url)
                for day_block in (data.get("data") or []) if isinstance(data, dict) else []:
                    if not isinstance(day_block, dict):
                        continue
                    day_iso = string(day_block.get("calendar_day"), 16)[:10]
                    for it in day_block.get("items") or []:
                        if not isinstance(it, dict):
                            continue
                        cid = str(it.get("id") or "")
                        if cid and cid in seen_ids:
                            continue
                        if cid:
                            seen_ids.add(cid)
                        it["_calendar_day"] = day_iso
                        collected.append(it)
            except Exception as exc:  # noqa: BLE001
                log.debug("cls_calendar_part_failed", error_type=type(exc).__name__)
        return collected

    raw, status = await _cached_fetch(cache_dir, key, _fetch_cls, ttl_s=900, refresh=refresh)
    if not isinstance(raw, list):
        return [], {
            "id": "cls_calendar",
            "label": "财联社投资日历与休市",
            "status": status,
            "count": 0,
        }

    items: list[dict[str, Any]] = []
    for it in raw:
        if not isinstance(it, dict):
            continue
        day_iso = string(it.get("_calendar_day") or it.get("calendar_time"), 16)[:10]
        if len(day_iso) != 10:
            continue
        itype = it.get("type")
        cal_time = string(it.get("calendar_time"), 24)
        hhmm = cal_time[11:16] if len(cal_time) >= 16 and cal_time[11:16] != "00:00" else "全天"

        if itype == 2:
            ev = it.get("event")
            if not isinstance(ev, dict):
                ev = {}
            title = string(ev.get("title") or it.get("title"), 240).strip()
            if not title:
                continue
            sub_cat, kind_badge, sector_tag = _classify_cls_event(title)
            region, region_label = _infer_region_from_text(title, default=("CN", "中国"))
            imp = (
                "high" if (it.get("mark_red") or sub_cat in {"政策会议", "指数调样"}) else "medium"
            )
            items.append(
                {
                    "id": f"cls_evt:{it.get('id') or day_iso}:{hash(title) & 0xFFFF}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": hhmm,
                    "title": title,
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": sub_cat,
                    "kind_badge": kind_badge,
                    "region": region,
                    "region_label": region_label,
                    "currency": "",
                    "importance": imp,
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": sector_tag,
                    "metric_secondary": "",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": sector_tag,
                    "source": "财联社投资日历",
                    "source_url": "https://www.cls.cn/investCalender",
                    "summary": title,
                    "event_study_hint": "适合结合相关板块与主题 ETF 提前布局事件催化窗口。",
                }
            )
        elif itype == 3:
            hol = it.get("holiday")
            if not isinstance(hol, dict):
                hol = {}
            exch = string(hol.get("exchange_name"), 40).strip()
            country = string(hol.get("country"), 24).strip()
            title_body = string(hol.get("title") or it.get("title"), 220).strip()
            if not title_body:
                continue
            # Focus on China, Hong Kong, US exchanges per user preference
            full_text = f"{exch} {country} {title_body}"
            if "香港" in full_text or "港交所" in full_text:
                region, region_label = "HK", "香港"
            elif any(k in full_text for k in ("美国", "纽交所", "纳斯达克", "NYSE", "NASDAQ")):
                region, region_label = "US", "美国"
            elif any(
                k in full_text for k in ("上海", "深圳", "北京", "上交所", "深交所", "沪深", "中国")
            ):
                region, region_label = "CN", "中国"
            else:
                continue
            badge = _holiday_badge_for(region, title_body)
            state_txt = (
                "半日市"
                if "半日" in title_body
                else ("提前休市" if "提前" in title_body else "休市一日")
            )
            items.append(
                {
                    "id": f"cls_hol:{day_iso}:{region}:{it.get('id') or 0}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": state_txt[:4],
                    "title": f"{exch or region_label} · {title_body}",
                    "original_title": None,
                    "category": "holidays",
                    "category_label": "休市",
                    "sub_category": "节假休市",
                    "kind_badge": (
                        "半日"
                        if "半日" in title_body
                        else ("早收" if "提前" in title_body else "休市")
                    ),
                    "holiday_badge": badge,
                    "region": region,
                    "region_label": region_label,
                    "currency": "",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": state_txt,
                    "metric_secondary": exch or region_label,
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "交易所休市",
                    "source": "财联社休市日历",
                    "source_url": "https://www.cls.cn/investCalender",
                    "summary": f"{exch or region_label}：{title_body}",
                    "event_study_hint": "跨市场休市或南北向关闭窗口，注意港美/A股流动性切换。",
                }
            )
    return items, {
        "id": "cls_calendar",
        "label": "财联社投资日历与休市",
        "status": status if items else ("empty" if status in {"ready", "cached"} else status),
        "count": len(items),
    }


# ---------------------------------------------------------------------------
# 4. CN / US / HK Statutory Public Holidays (Nager.Date + HK 1823, 7d cached)
# ---------------------------------------------------------------------------


async def fetch_public_holidays_cn_us_hk(
    cache_dir: Path,
    *,
    years: set[int],
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    items: list[dict[str, Any]] = []
    any_ready = False
    any_cached = False

    async def _one_country(year: int, code: str, label: str) -> list[dict[str, Any]]:
        nonlocal any_ready, any_cached
        key = f"holidays_{code}_{year}"
        url = f"https://date.nager.at/api/v3/PublicHolidays/{year}/{code}"
        raw, st = await _cached_fetch(
            cache_dir, key, lambda: _fetch_json_sync(url), ttl_s=7 * 86400, refresh=refresh
        )
        if st == "ready":
            any_ready = True
        elif st == "cached":
            any_cached = True
        if not isinstance(raw, list):
            return []
        out: list[dict[str, Any]] = []
        for row in raw:
            if not isinstance(row, dict):
                continue
            day_iso = string(row.get("date"), 16)[:10]
            if len(day_iso) != 10:
                continue
            local_name = string(row.get("localName"), 80).strip()
            eng_name = string(row.get("name"), 80).strip()
            zh_name = (
                local_name
                if any("\u4e00" <= ch <= "\u9fff" for ch in local_name)
                else _HOLIDAY_ZH_MAP.get(eng_name)
                or _HOLIDAY_ZH_MAP.get(local_name)
                or eng_name
                or local_name
            )
            if not zh_name:
                continue
            badge = {"CN": "A休", "HK": "港休", "US": "美休"}.get(code, "休市")
            out.append(
                {
                    "id": f"pub_hol:{code}:{day_iso}:{zh_name}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": "全天",
                    "title": f"{label}法定节假日 · {zh_name}",
                    "original_title": eng_name if eng_name and eng_name != zh_name else None,
                    "category": "holidays",
                    "category_label": "休市",
                    "sub_category": "节假休市",
                    "kind_badge": "节假",
                    "holiday_badge": badge,
                    "region": code,
                    "region_label": label,
                    "currency": "",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": f"{label}节假",
                    "metric_secondary": zh_name[:12],
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "法定节假日",
                    "source": "公众假期日历（中/美/港）",
                    "source_url": "https://date.nager.at/",
                    "summary": f"{label}法定节假日「{zh_name}」，留意对应市场休市与消费/资金节奏。",
                    "event_study_hint": "节假日前后可观察消费旺季催化与跨市场流动性效应。",
                }
            )
        return out

    tasks = [
        _one_country(y, code, label)
        for y in sorted(years)
        for code, label in (("CN", "中国"), ("HK", "香港"), ("US", "美国"))
    ]
    settled = await asyncio.gather(*tasks, return_exceptions=True)
    for out in settled:
        if isinstance(out, list):
            items.extend(out)
    status = "ready" if any_ready else ("cached" if any_cached else "unavailable")
    return items, {
        "id": "public_holidays",
        "label": "中/美/港法定节假日",
        "status": status,
        "count": len(items),
    }


def curated_major_event_items() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for ev in _CURATED_MAJOR_EVENTS:
        out.append(
            {
                "id": ev["id"],
                "date": ev["date"],
                "end_date": ev.get("end_date"),
                "time_label": "全天",
                "title": ev["title"],
                "original_title": None,
                "category": "events",
                "category_label": "活动",
                "sub_category": ev["sub_category"],
                "kind_badge": ev["kind_badge"],
                "region": ev["region"],
                "region_label": ev["region_label"],
                "currency": "",
                "importance": ev["importance"],
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": ev["sector_tag"],
                "metric_secondary": "",
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "sector_tag": ev["sector_tag"],
                "source": "重大大会与赛事排期",
                "source_url": None,
                "summary": ev["summary"],
                "event_study_hint": "年度重磅大会/赛事窗口，适合提前跟踪主题资金与产业链预期。",
            }
        )
    return out


# ---------------------------------------------------------------------------
# 5. User Bookmarks & Custom Calendar Events Store
# ---------------------------------------------------------------------------


class CalendarUserStore:
    """Lightweight atomic JSON store for user calendar bookmarks & custom events."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _state_path(self, research: Any) -> Path:
        store = getattr(research, "store", None)
        data_dir = getattr(store, "data_dir", None) or getattr(store, "root", None)
        if isinstance(data_dir, (str, Path)) and str(data_dir):
            base = Path(data_dir)
        else:
            base = Path.home() / ".research-workbench"
        base.mkdir(parents=True, exist_ok=True)
        return base / "calendar_user_state.json"

    def _load(self, path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {"bookmarks": {}, "custom_events": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "bookmarks": (
                        data.get("bookmarks") if isinstance(data.get("bookmarks"), dict) else {}
                    ),
                    "custom_events": (
                        data.get("custom_events")
                        if isinstance(data.get("custom_events"), list)
                        else []
                    ),
                }
        except (OSError, ValueError):
            pass
        return {"bookmarks": {}, "custom_events": []}

    def _save(self, path: Path, payload: dict[str, Any]) -> None:
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def read_state(self, research: Any) -> tuple[set[str], list[dict[str, Any]]]:
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
        bm_ids = {str(k) for k in (state.get("bookmarks") or {})}
        custom_rows = [r for r in (state.get("custom_events") or []) if isinstance(r, dict)]
        return bm_ids, custom_rows

    def toggle_bookmark(
        self, research: Any, *, item_id: str, snapshot: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        clean_id = string(item_id, 180).strip()
        if not clean_id:
            raise ValueError("item_id_required")
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
            bookmarks = state["bookmarks"]
            if clean_id in bookmarks:
                del bookmarks[clean_id]
                bookmarked = False
            else:
                bookmarks[clean_id] = {
                    "saved_at": datetime.now(UTC).isoformat(),
                    "title": string((snapshot or {}).get("title"), 180),
                    "date": string((snapshot or {}).get("date"), 16),
                }
                bookmarked = True
            self._save(path, state)
        return {"item_id": clean_id, "bookmarked": bookmarked, "total_bookmarks": len(bookmarks)}

    def add_custom_event(
        self,
        research: Any,
        *,
        title: str,
        date_iso: str,
        category: str = "events",
        stock_code: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        clean_title = string(title, 200).strip()
        clean_date = string(date_iso, 16).strip()[:10]
        if not clean_title:
            raise ValueError("title_required")
        try:
            date.fromisoformat(clean_date)
        except ValueError as exc:
            raise ValueError("invalid_date") from exc

        cat = category if category in {"macro", "company", "events", "holidays"} else "events"
        cat_label = {"macro": "宏观", "company": "公司", "events": "活动", "holidays": "休市"}[cat]
        clean_code = string(stock_code, 24).strip().upper()
        clean_notes = string(notes, 400).strip()
        eid = f"custom:{uuid.uuid4().hex[:12]}"
        record = {
            "id": eid,
            "date": clean_date,
            "end_date": None,
            "time_label": "全天",
            "title": clean_title,
            "original_title": None,
            "category": cat,
            "category_label": cat_label,
            "sub_category": "自建日程",
            "kind_badge": "自建",
            "region": "CN",
            "region_label": "自定义",
            "currency": "",
            "importance": "high",
            "previous": None,
            "forecast": None,
            "actual": None,
            "surprise_direction": "flat",
            "metric_primary": clean_code or "自建日程",
            "metric_secondary": "",
            "is_watchlist": bool(clean_code),
            "stock_code": clean_code,
            "stock_name": "",
            "sector_tag": "自建日程",
            "source": "手动添加",
            "source_url": None,
            "summary": clean_notes or f"用户自建跟踪日程（{clean_date}）。",
            "event_study_hint": "可结合关联标的在「事件与日历研究」评估窗口影响。",
            "bookmarked": True,
            "is_custom": True,
            "created_at": datetime.now(UTC).isoformat(),
        }
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
            state["custom_events"].insert(0, record)
            state["bookmarks"][eid] = {
                "saved_at": record["created_at"],
                "title": clean_title,
                "date": clean_date,
            }
            self._save(path, state)
        return record

    def delete_custom_event(self, research: Any, *, event_id: str) -> dict[str, Any]:
        clean_id = string(event_id, 120).strip()
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
            before = len(state["custom_events"])
            state["custom_events"] = [
                r for r in state["custom_events"] if str(r.get("id") or "") != clean_id
            ]
            state["bookmarks"].pop(clean_id, None)
            deleted = len(state["custom_events"]) < before
            self._save(path, state)
        return {"id": clean_id, "deleted": deleted}
