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
        "www.treasurydirect.gov",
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
# 4b. Pure-Rule Market-Mechanics Key Days, Central Bank Schedules & Treasury Auctions
# ---------------------------------------------------------------------------

# Official ECB Governing Council monetary policy decision dates (2026-2027 published calendar)
_ECB_DECISION_DATES: tuple[str, ...] = (
    "2026-02-05",
    "2026-03-19",
    "2026-04-30",
    "2026-06-11",
    "2026-07-23",
    "2026-09-10",
    "2026-10-29",
    "2026-12-17",
    "2027-02-04",
    "2027-03-18",
    "2027-04-29",
    "2027-06-10",
    "2027-07-22",
    "2027-09-09",
    "2027-10-28",
    "2027-12-16",
)

# Official Bank of Japan (BoJ) Monetary Policy Meeting decision dates (2026-2027 published calendar)
_BOJ_DECISION_DATES: tuple[str, ...] = (
    "2026-01-23",
    "2026-03-19",
    "2026-04-28",
    "2026-06-16",
    "2026-07-31",
    "2026-09-18",
    "2026-10-30",
    "2026-12-18",
    "2027-01-22",
    "2027-03-19",
    "2027-04-28",
    "2027-06-18",
    "2027-07-30",
    "2027-09-17",
    "2027-10-29",
    "2027-12-17",
)


def _iter_year_months(start_d: date, end_d: date) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    y, m = start_d.year, start_d.month
    while (y, m) <= (end_d.year, end_d.month):
        months.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Return the n-th occurrence (1-indexed) of weekday (Mon=0..Sun=6) in year-month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_day_of_month(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _next_business_day(d: date, holidays: set[str]) -> date:
    cur = d
    for _ in range(14):
        if cur.weekday() < 5 and cur.isoformat() not in holidays:
            return cur
        cur += timedelta(days=1)
    return cur


def _prev_business_day(d: date, holidays: set[str]) -> date:
    cur = d
    for _ in range(14):
        if cur.weekday() < 5 and cur.isoformat() not in holidays:
            return cur
        cur -= timedelta(days=1)
    return cur


def market_mechanics_event_items(
    start_iso: str,
    end_iso: str,
    *,
    cn_holidays: set[str] | None = None,
    hk_holidays: set[str] | None = None,
    us_holidays: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Pure deterministic market-mechanics key dates (zero external calls).

    Covers:
    1. A-share stock index futures expiry (3rd Friday monthly, CN holiday-adjusted)
    2. A-share ETF options expiry (4th Wednesday monthly, CN holiday-adjusted)
    3. US Quadruple Witching (3rd Friday of Mar/Jun/Sep/Dec, US holiday-adjusted)
    4. Southbound Stock Connect closures (HK holiday on weekday when A-share is open)
    5. Major index periodic rebalance effective windows (CSI Jun/Dec, HSI quarterly, MSCI quarterly)
    """
    try:
        start_d = date.fromisoformat(start_iso[:10])
        end_d = date.fromisoformat(end_iso[:10])
    except ValueError:
        return []
    if end_d < start_d:
        return []

    cn_hol = cn_holidays or set()
    hk_hol = hk_holidays or set()
    us_hol = us_holidays or set()
    items: list[dict[str, Any]] = []

    def _in_range(d: date) -> bool:
        return start_d <= d <= end_d

    # Extend month scan by 1 month on either side to handle holiday rollovers cleanly
    scan_start = (start_d.replace(day=1) - timedelta(days=1)).replace(day=1)
    scan_end = _last_day_of_month(end_d.year, end_d.month) + timedelta(days=1)
    for year, month in _iter_year_months(scan_start, scan_end):
        # 1. A-share Index Futures Expiry (3rd Friday, rolled forward on CN holiday)
        fut_raw = _nth_weekday(year, month, 4, 3)
        fut_d = _next_business_day(fut_raw, cn_hol)
        if _in_range(fut_d):
            items.append(
                {
                    "id": f"mech:cn_if_expiry:{year:04d}-{month:02d}",
                    "date": fut_d.isoformat(),
                    "end_date": None,
                    "time_label": "15:00",
                    "title": f"A 股股指期货交割日（{year}年{month}月合约）",
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": "交易机制",
                    "kind_badge": "交割",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": "IF/IH/IC/IM",
                    "metric_secondary": "期指交割",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "交易机制",
                    "source": "交易机制规则引擎",
                    "source_url": None,
                    "summary": (
                        f"沪深300/上证50/中证500/中证1000 股指期货当月合约最后交易日与交割日"
                        f"（每月第三个周五，遇法定节假日顺延；原定 {fut_raw.isoformat()}）。"
                    ),
                    "event_study_hint": "期指交割日前后留意基差收敛、尾盘权重异动与换月移仓波动。",
                }
            )

        # 2. A-share ETF Options Expiry (4th Wednesday, rolled forward on CN holiday)
        opt_raw = _nth_weekday(year, month, 2, 4)
        opt_d = _next_business_day(opt_raw, cn_hol)
        if _in_range(opt_d):
            items.append(
                {
                    "id": f"mech:cn_etf_opt_expiry:{year:04d}-{month:02d}",
                    "date": opt_d.isoformat(),
                    "end_date": None,
                    "time_label": "15:00",
                    "title": f"A 股 ETF 期权到期行权日（50/300/500 ETF · {month}月）",
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": "交易机制",
                    "kind_badge": "期权",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "medium",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": "50/300/500 ETF",
                    "metric_secondary": "期权到期",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "交易机制",
                    "source": "交易机制规则引擎",
                    "source_url": None,
                    "summary": (
                        f"上证50、沪深300、中证500 等股票 ETF 期权当月合约到期日"
                        f"（每月第四个周三，遇法定节假日顺延；原定 {opt_raw.isoformat()}）。"
                    ),
                    "event_study_hint": "关注平值期权 Gamma 钉住效应与末日轮隐含波动率回落。",
                }
            )

        # 3. US Quadruple Witching (3rd Friday of Mar/Jun/Sep/Dec)
        if month in {3, 6, 9, 12}:
            qw_raw = _nth_weekday(year, month, 4, 3)
            qw_d = _prev_business_day(qw_raw, us_hol)
            if _in_range(qw_d):
                items.append(
                    {
                        "id": f"mech:us_quad_witching:{year:04d}-{month:02d}",
                        "date": qw_d.isoformat(),
                        "end_date": None,
                        "time_label": "美股盘中",
                        "title": f"美股四巫日（{year}年Q{month // 3} 衍生品集中到期）",
                        "original_title": "US Quadruple Witching Day",
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "交易机制",
                        "kind_badge": "四巫日",
                        "region": "US",
                        "region_label": "美国",
                        "currency": "USD",
                        "importance": "high",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "美股四巫日",
                        "metric_secondary": "期指/期权到期",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "交易机制",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": "美股股指期货、股指期权、个股期货与个股期权同日到期，成交量与尾盘波动通常显著放大。",
                        "event_study_hint": "留意美股科技权重尾盘放量换手与次周 Gamma 释放方向。",
                    }
                )

        # 4. CSI / SSE Semi-Annual Index Rebalance (Jun & Dec: next CN trading day after 2nd Friday)
        if month in {6, 12}:
            second_fri = _nth_weekday(year, month, 4, 2)
            csi_eff = _next_business_day(second_fri + timedelta(days=1), cn_hol)
            if _in_range(csi_eff):
                items.append(
                    {
                        "id": f"mech:csi_rebalance:{year:04d}-{month:02d}",
                        "date": csi_eff.isoformat(),
                        "end_date": None,
                        "time_label": "开盘",
                        "title": f"中证 / 上证指数半年度定期调样生效日（{year}年{month}月）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "指数调样",
                        "kind_badge": "调样",
                        "region": "CN",
                        "region_label": "中国",
                        "currency": "CNY",
                        "importance": "high",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "沪深300/中证500",
                        "metric_secondary": "被动资金调仓",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "指数调样",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": (
                            "中证系列（沪深300/中证500/中证1000）与上证系列样本定期调整生效日"
                            "（6月/12月第二个周五后下一交易日）；被动 ETF 通常于前一交易日尾盘集中调仓。"
                        ),
                        "event_study_hint": "重点关注调入/调出个股在生效日前一交易日尾盘被动资金冲击。",
                    }
                )

        # 5. Hang Seng Index Quarterly Rebalance Window (Mar/Jun/Sep/Dec: Monday after 1st Friday)
        if month in {3, 6, 9, 12}:
            first_fri = _nth_weekday(year, month, 4, 1)
            hsi_eff = _next_business_day(first_fri + timedelta(days=1), hk_hol)
            if _in_range(hsi_eff):
                items.append(
                    {
                        "id": f"mech:hsi_rebalance:{year:04d}-{month:02d}",
                        "date": hsi_eff.isoformat(),
                        "end_date": None,
                        "time_label": "开盘",
                        "title": f"恒生系列指数季度检讨生效窗口（{year}年Q{month // 3}）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "指数调样",
                        "kind_badge": "恒指调样",
                        "region": "HK",
                        "region_label": "香港",
                        "currency": "HKD",
                        "importance": "medium",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "恒指/恒科/港股通",
                        "metric_secondary": "成分检讨生效",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "指数调样",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": "恒生指数、恒生科技及港股通标的定期调整通常于季末首周五盘后调仓、次一交易日生效。",
                        "event_study_hint": "新纳入港股通标的常在生效日前后呈现显著南向资金增量。",
                    }
                )

        # 6. MSCI Quarterly / Semi-Annual Index Rebalance (last business day of Feb/May/Aug/Nov)
        if month in {2, 5, 8, 11}:
            msci_d = _prev_business_day(_last_day_of_month(year, month), us_hol)
            if _in_range(msci_d):
                is_semi = month in {5, 11}
                items.append(
                    {
                        "id": f"mech:msci_rebalance:{year:04d}-{month:02d}",
                        "date": msci_d.isoformat(),
                        "end_date": None,
                        "time_label": "尾盘",
                        "title": f"MSCI {'半年度' if is_semi else '季度'}指数调样尾盘生效窗口（{year}年{month}月）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "指数调样",
                        "kind_badge": "MSCI",
                        "region": "GLOBAL",
                        "region_label": "全球",
                        "currency": "USD",
                        "importance": "high" if is_semi else "medium",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "MSCI 中国/全球",
                        "metric_secondary": "尾盘被动调仓",
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "指数调样",
                        "source": "交易机制规则引擎",
                        "source_url": None,
                        "summary": "MSCI 指数定期评审通常于 2/5/8/11 月最后一个交易日收盘后生效，外资被动基金尾盘集中调仓。",
                        "event_study_hint": "关注北向与港股核心成分在尾盘集合竞价的异常放量。",
                    }
                )

    # 7. Southbound Stock Connect Closures (A-share open on weekday, HK statutory holiday)
    for hol_iso in sorted(hk_hol):
        try:
            d = date.fromisoformat(hol_iso[:10])
        except ValueError:
            continue
        if not _in_range(d) or d.weekday() >= 5:
            continue
        if hol_iso in cn_hol:
            continue
        items.append(
            {
                "id": f"mech:southbound_closed:{hol_iso}",
                "date": hol_iso,
                "end_date": None,
                "time_label": "全天",
                "title": "港股通（南向）休市窗口 · A 股开市但港股休市",
                "original_title": None,
                "category": "holidays",
                "category_label": "休市",
                "sub_category": "南向休市",
                "kind_badge": "南向休",
                "holiday_badge": "南向休",
                "region": "HK",
                "region_label": "香港",
                "currency": "HKD",
                "importance": "high",
                "previous": None,
                "forecast": None,
                "actual": None,
                "surprise_direction": "flat",
                "metric_primary": "南向通道关闭",
                "metric_secondary": "A股正常开市",
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "sector_tag": "港股通休市",
                "source": "交易机制规则引擎（中/港节假日比对）",
                "source_url": None,
                "summary": f"{hol_iso} 港股法定节假日休市而 A 股正常交易，沪深港通南向与北向通道暂停交易，注意港股通 ETF 折溢价。",
                "event_study_hint": "南向通道关闭期间留意跨境港股 ETF 溢价波动及复市首日资金回流。",
            }
        )

    return items


def central_bank_and_china_macro_items(
    start_iso: str,
    end_iso: str,
    *,
    cn_holidays: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Deterministic China monthly macro schedule hints + official ECB & BoJ decision dates."""
    try:
        start_d = date.fromisoformat(start_iso[:10])
        end_d = date.fromisoformat(end_iso[:10])
    except ValueError:
        return []
    if end_d < start_d:
        return []

    cn_hol = cn_holidays or set()
    items: list[dict[str, Any]] = []

    def _in_range(d: date) -> bool:
        return start_d <= d <= end_d

    # 1. China fixed monthly macro & policy nodes
    for year, month in _iter_year_months(start_d.replace(day=1), end_d):
        # 20th LPR (rolled forward on CN holiday/weekend)
        lpr_d = _next_business_day(date(year, month, 20), cn_hol)
        if _in_range(lpr_d):
            items.append(
                {
                    "id": f"cb:cn_lpr:{year:04d}-{month:02d}",
                    "date": lpr_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:15",
                    "title": f"中国 1 年期 / 5 年期 LPR 报价公布（{month}月）",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "央行与流动性",
                    "kind_badge": "央行",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "LPR 报价",
                    "metric_secondary": "每月20日(顺延)",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国货币政策",
                    "source": "中国央行固定日程",
                    "source_url": "https://www.pbc.gov.cn/",
                    "summary": "全国银行间同业拆借中心每月 20 日（遇节假日顺延）09:15 公布 1 年期与 5 年期以上贷款市场报价利率（LPR）。",
                    "event_study_hint": "结合历史 LPR 走势观察地产、银行及宽基利率敏感度。",
                }
            )

        # Month-end Official NBS PMI (last day of month, 09:30)
        pmi_d = _last_day_of_month(year, month)
        if _in_range(pmi_d):
            items.append(
                {
                    "id": f"cb:cn_nbs_pmi:{year:04d}-{month:02d}",
                    "date": pmi_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:30",
                    "title": f"中国官方制造业 / 非制造业 PMI 发布（{month}月）",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "官方 PMI",
                    "metric_secondary": "50 荣枯线",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国景气度",
                    "source": "国家统计局固定日程",
                    "source_url": "https://www.stats.gov.cn/",
                    "summary": "国家统计局月底公布当月中国制造业采购经理指数（PMI）与非制造业商务活动指数。",
                    "event_study_hint": "重点跟踪新订单、新出口订单与产成品库存分项拐点。",
                }
            )

        # Early-month Caixin Manufacturing PMI (1st CN business day)
        caixin_d = _next_business_day(date(year, month, 1), cn_hol)
        if _in_range(caixin_d):
            items.append(
                {
                    "id": f"cb:cn_caixin_pmi:{year:04d}-{month:02d}",
                    "date": caixin_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:45",
                    "title": f"财新中国制造业 PMI 发布窗口（{month}月）",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "medium",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "财新 PMI",
                    "metric_secondary": "民企/出口景气",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国景气度",
                    "source": "中国宏观固定日程",
                    "source_url": None,
                    "summary": "财新制造业 PMI 侧重中小民营及沿海出口企业景气，与官方 PMI 交叉验证。",
                    "event_study_hint": "对比官方与财新 PMI 剪刀差判断内外需强弱。",
                }
            )

        # Mid-month CPI/PPI window (9th, adjusted to CN business day)
        cpi_d = _next_business_day(date(year, month, 9), cn_hol)
        if _in_range(cpi_d):
            items.append(
                {
                    "id": f"cb:cn_cpi_ppi:{year:04d}-{month:02d}",
                    "date": cpi_d.isoformat(),
                    "end_date": None,
                    "time_label": "09:30",
                    "title": "中国 CPI / PPI 通胀数据发布窗口",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "CPI / PPI",
                    "metric_secondary": "月中通胀窗口",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国通胀",
                    "source": "国家统计局固定日程",
                    "source_url": "https://www.stats.gov.cn/",
                    "summary": "国家统计局通常于每月 9–11 日 09:30 发布上月居民消费价格（CPI）与工业生产者出厂价格（PPI）。",
                    "event_study_hint": "跟踪 PPI 同比拐点与 CPI-PPI 剪刀差对中游制造毛利率的影响。",
                }
            )

        # Mid-month Activity Data (15th, adjusted to CN business day)
        act_d = _next_business_day(date(year, month, 15), cn_hol)
        if _in_range(act_d):
            items.append(
                {
                    "id": f"cb:cn_activity:{year:04d}-{month:02d}",
                    "date": act_d.isoformat(),
                    "end_date": None,
                    "time_label": "10:00",
                    "title": "中国规模以上工业 / 社零 / 固投月度经济数据窗口",
                    "original_title": None,
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "宏观数据",
                    "kind_badge": "宏观",
                    "region": "CN",
                    "region_label": "中国",
                    "currency": "CNY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "工业/社零/固投",
                    "metric_secondary": "月中经济窗口",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "中国宏观",
                    "source": "国家统计局固定日程",
                    "source_url": "https://www.stats.gov.cn/",
                    "summary": "国家统计局月中 10:00 集中发布上月工业增加值、社会消费品零售总额、固定资产投资及城镇调查失业率。",
                    "event_study_hint": "结合社融与高频景气验证顺周期板块盈利周期位置。",
                }
            )

        # Politburo Economic Meeting windows (Apr / Jul / Dec late month)
        if month in {4, 7, 12}:
            pb_d = _prev_business_day(date(year, month, 28), cn_hol)
            if _in_range(pb_d):
                label = {4: "一季度经济", 7: "年中经济", 12: "来年经济定调"}[month]
                items.append(
                    {
                        "id": f"cb:cn_politburo:{year:04d}-{month:02d}",
                        "date": pb_d.isoformat(),
                        "end_date": None,
                        "time_label": "全天",
                        "title": f"中央政治局会议窗口（{year}年{month}月 · {label}）",
                        "original_title": None,
                        "category": "events",
                        "category_label": "活动",
                        "sub_category": "政策会议",
                        "kind_badge": "政策",
                        "region": "CN",
                        "region_label": "中国",
                        "currency": "CNY",
                        "importance": "high",
                        "previous": None,
                        "forecast": None,
                        "actual": None,
                        "surprise_direction": "flat",
                        "metric_primary": "顶层政策窗口",
                        "metric_secondary": label,
                        "is_watchlist": False,
                        "stock_code": "",
                        "stock_name": "",
                        "sector_tag": "宏观政策",
                        "source": "中国政策固定窗口",
                        "source_url": None,
                        "summary": f"{month}月下旬通常召开分析研究当前经济形势与经济工作的政治局会议，关注财政、货币、地产与产业政策措辞变化。",
                        "event_study_hint": "政策定调前后留意顺周期、地产链与科技主线风险偏好切换。",
                    }
                )

    # 2. ECB Monetary Policy Decisions
    for iso in _ECB_DECISION_DATES:
        d = date.fromisoformat(iso)
        if _in_range(d):
            items.append(
                {
                    "id": f"cb:ecb:{iso}",
                    "date": iso,
                    "end_date": None,
                    "time_label": "20:15",
                    "title": "欧洲央行（ECB）货币政策利率决议与行长发布会",
                    "original_title": "ECB Governing Council Monetary Policy Decision",
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "央行与流动性",
                    "kind_badge": "央行",
                    "region": "EU",
                    "region_label": "欧元区",
                    "currency": "EUR",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "ECB 利率决议",
                    "metric_secondary": "欧央行官方排期",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "海外央行",
                    "source": "欧洲央行官方日程",
                    "source_url": "https://www.ecb.europa.eu/press/calendars/mgcgc/html/index.en.html",
                    "summary": f"欧洲央行管理委员会预定于 {iso} 公布利率决议（北京时间 20:15/21:15，冬夏令时略有差异），随后召开新闻发布会。",
                    "event_study_hint": "关注欧央行利率路径对美元指数、欧元汇率及全球流动性边际影响。",
                }
            )

    # 3. BoJ Monetary Policy Decisions
    for iso in _BOJ_DECISION_DATES:
        d = date.fromisoformat(iso)
        if _in_range(d):
            items.append(
                {
                    "id": f"cb:boj:{iso}",
                    "date": iso,
                    "end_date": None,
                    "time_label": "11:00",
                    "title": "日本央行（BoJ）货币政策利率决议",
                    "original_title": "Bank of Japan Monetary Policy Meeting Decision",
                    "category": "macro",
                    "category_label": "宏观",
                    "sub_category": "央行与流动性",
                    "kind_badge": "央行",
                    "region": "JP",
                    "region_label": "日本",
                    "currency": "JPY",
                    "importance": "high",
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "pending",
                    "metric_primary": "BoJ 利率决议",
                    "metric_secondary": "日央行官方排期",
                    "is_watchlist": False,
                    "stock_code": "",
                    "stock_name": "",
                    "sector_tag": "海外央行",
                    "source": "日本央行官方日程",
                    "source_url": "https://www.boj.or.jp/en/mopo/mpmsche_minu/index.htm",
                    "summary": f"日本央行货币政策委员会预定于 {iso} 午间公布目标利率决议与经济展望声明，警惕日元套息交易波动。",
                    "event_study_hint": "关注日债收益率与日元汇率急变引发的全球权益流动性外溢风险。",
                }
            )

    return items


def _format_treasury_term_zh(term: str, sec_type: str) -> str:
    clean = term.strip()
    m = re.match(r"^(\d+)-Year$", clean, re.IGNORECASE)
    if m:
        return f"{m.group(1)}年期"
    m = re.match(r"^(\d+)-Week$", clean, re.IGNORECASE)
    if m:
        return f"{m.group(1)}周"
    m = re.match(r"^(\d+)-Day$", clean, re.IGNORECASE)
    if m:
        return f"{m.group(1)}天"
    return clean or sec_type


def _format_usd_offering(raw_amount: Any) -> str:
    try:
        amt = float(str(raw_amount).replace(",", "").strip())
    except (TypeError, ValueError):
        return ""
    if amt <= 0:
        return ""
    billions = amt / 1e9
    if billions >= 1.0:
        return f"${billions:.0f}B" if billions >= 10 else f"${billions:.1f}B"
    return f"${amt / 1e6:.0f}M"


def _normalize_treasury_auctions(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw[:40]:
        if not isinstance(row, dict):
            continue
        sec_type = string(row.get("securityType"), 32).strip()
        term = string(row.get("securityTerm"), 32).strip()
        cusip = string(row.get("cusip"), 32).strip()
        raw_date = string(
            row.get("auctionDate") or row.get("issueDate") or row.get("announcementDate"), 24
        ).strip()
        day_iso = raw_date[:10]
        if len(day_iso) != 10 or not sec_type:
            continue
        dedup = f"{day_iso}:{sec_type}:{term}:{cusip}"
        if dedup in seen:
            continue
        seen.add(dedup)
        term_zh = _format_treasury_term_zh(term, sec_type)
        type_zh = {
            "Note": "中期国债",
            "Bond": "长期国债",
            "Bill": "短期国库券",
            "TIPS": "通胀保值债(TIPS)",
            "FRN": "浮息国债(FRN)",
        }.get(sec_type, sec_type)
        offering = _format_usd_offering(row.get("offeringAmount"))
        date_kind = "拍卖" if row.get("auctionDate") else "发行结算"
        is_long_tenor = sec_type in {"Note", "Bond", "TIPS"}
        out.append(
            {
                "id": f"treasury:{day_iso}:{cusip or term}",
                "date": day_iso,
                "end_date": None,
                "time_label": "美债发行",
                "title": f"美国财政部 {term_zh}{type_zh}{date_kind}"
                + (f"（规模 {offering}）" if offering else ""),
                "original_title": f"US Treasury {term} {sec_type} ({cusip})" if cusip else None,
                "category": "macro",
                "category_label": "宏观",
                "sub_category": "央行与流动性",
                "kind_badge": "美债拍卖",
                "region": "US",
                "region_label": "美国",
                "currency": "USD",
                "importance": "high" if is_long_tenor else "medium",
                "previous": None,
                "forecast": offering or None,
                "actual": None,
                "surprise_direction": "pending",
                "metric_primary": offering or f"{term_zh}{sec_type}",
                "metric_secondary": f"美债{date_kind}",
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "sector_tag": "美债流动性",
                "source": "美国财政部 TreasuryDirect",
                "source_url": "https://www.treasurydirect.gov/auctions/upcoming/",
                "summary": (
                    f"CUSIP {cusip or '—'} · {term} {sec_type}"
                    + (f" · 计划发行规模 {offering}" if offering else "")
                    + (
                        f" · 结算日 {string(row.get('issueDate'), 10)}"
                        if row.get("issueDate")
                        else ""
                    )
                    + "。"
                ),
                "event_study_hint": "中长期美债（2Y/5Y/7Y/10Y/30Y）投标倍数与尾部利差直接牵动美债收益率与美元流动性。",
            }
        )
    return out


async def fetch_treasury_auctions(
    cache_dir: Path,
    *,
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch upcoming US Treasury securities auctions from registered ext_treasury/upcoming."""
    url = "https://www.treasurydirect.gov/TA_WS/securities/upcoming?format=json"
    raw, status = await _cached_fetch(
        cache_dir,
        "treasury_upcoming",
        lambda: _fetch_json_sync(url),
        ttl_s=1800,
        refresh=refresh,
    )
    items = _normalize_treasury_auctions(raw)
    return items, {
        "id": "treasury_auctions",
        "label": "美国财政部发债日历",
        "status": status if items else ("empty" if status in {"ready", "cached"} else status),
        "count": len(items),
    }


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
