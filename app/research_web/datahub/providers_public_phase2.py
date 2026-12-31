"""Keyless public overseas, tech-chain, commodity, and dashboard external providers (Phase 2)."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlsplit

import httpx

from core.observability import get_logger

from .external_sources import inventory_rows
from .provider_http import (
    RetryPolicy,
    TimeoutBudget,
    async_request_with_retry,
    build_httpx_client_kwargs,
    sanitize_http_error,
)
from .providers import MAX_RESPONSE_BYTES, MAX_ROWS, ProviderError, Result

log = get_logger(__name__)
_PHASE2_RETRY_POLICY = RetryPolicy(max_attempts=2, base_delay=0.1, max_delay=0.5)
_PHASE2_OPTIONAL_QUOTE_POLICY = RetryPolicy(max_attempts=1, base_delay=0.0, max_delay=0.0)

PHASE2_PUBLIC_SOURCES = frozenset(
    {
        "ext_sec_edgar",
        "ext_earnings_transcripts",
        "ext_fed_text",
        "ext_global_commodity",
        "ext_tech_industry",
        "ext_polymarket",
        "ext_ici_fund_flows",
        "ext_trading_economics",
        "ext_sw_crowding",
        "ext_rss_feeds",
    }
)

ALLOWED_PUBLIC_HOSTS = frozenset(
    {
        "data.sec.gov",
        "efts.sec.gov",
        "stockanalysis.com",
        "www.federalreserve.gov",
        "www.ecb.europa.eu",
        "api.worldbank.org",
        "publicreporting.cftc.gov",
        "fred.stlouisfed.org",
        "gamma-api.polymarket.com",
        "www.ici.org",
        "tradingeconomics.com",
        "www.swsresearch.com",
        "hq.sinajs.cn",
        "stock2.finance.sina.com.cn",
    }
)

# Canonical international spot & benchmark commodities -> (sina_symbol, name, unit, exchange, currency)
GLOBAL_COMMODITY_SPECS: dict[str, tuple[str, str, str, str, str]] = {
    "XAUUSD": ("XAU", "伦敦金现 (XAU/USD)", "USD/盎司", "LBMA/OTC", "USD"),
    "XAGUSD": ("XAG", "伦敦银现 (XAG/USD)", "USD/盎司", "LBMA/OTC", "USD"),
    "WTI": ("CL", "WTI 纽约原油", "USD/桶", "NYMEX", "USD"),
    "BRENT": ("OIL", "布伦特原油", "USD/桶", "ICE", "USD"),
    "LMECU": ("CAD", "LME 伦铜", "USD/吨", "LME", "USD"),
    "COMEXGC": ("GC", "COMEX 黄金", "USD/盎司", "COMEX", "USD"),
    "COMEXSI": ("SI", "COMEX 白银", "USD/盎司", "COMEX", "USD"),
    "COMEXHG": ("HG", "COMEX 美铜", "美分/磅", "COMEX", "USD"),
}

GLOBAL_COMMODITY_ALIASES: dict[str, str] = {
    "XAU": "XAUUSD",
    "XAU/USD": "XAUUSD",
    "GOLD": "XAUUSD",
    "SPOTGOLD": "XAUUSD",
    "HF_XAU": "XAUUSD",
    "伦敦金": "XAUUSD",
    "伦敦金现": "XAUUSD",
    "现货黄金": "XAUUSD",
    "XAG": "XAGUSD",
    "XAG/USD": "XAGUSD",
    "SILVER": "XAGUSD",
    "SPOTSILVER": "XAGUSD",
    "HF_XAG": "XAGUSD",
    "伦敦银": "XAGUSD",
    "伦敦银现": "XAGUSD",
    "现货白银": "XAGUSD",
    "CL": "WTI",
    "USOIL": "WTI",
    "CRUDE_WTI": "WTI",
    "HF_CL": "WTI",
    "纽约原油": "WTI",
    "美原油": "WTI",
    "OIL": "BRENT",
    "UKOIL": "BRENT",
    "CRUDE_BRENT": "BRENT",
    "HF_OIL": "BRENT",
    "布伦特": "BRENT",
    "布伦特原油": "BRENT",
    "CAD": "LMECU",
    "COPPER": "LMECU",
    "HF_CAD": "LMECU",
    "伦铜": "LMECU",
    "LME铜": "LMECU",
    "GC": "COMEXGC",
    "HF_GC": "COMEXGC",
    "纽约黄金": "COMEXGC",
    "SI": "COMEXSI",
    "HF_SI": "COMEXSI",
    "纽约白银": "COMEXSI",
    "HG": "COMEXHG",
    "HF_HG": "COMEXHG",
    "美铜": "COMEXHG",
}

FRED_COMMODITY_SERIES: dict[str, tuple[str, str, str]] = {
    "CRUDE_BRENT": ("DCOILBRENTEU", "布伦特原油现货日频 (FRED)", "USD/桶"),
    "BRENT": ("DCOILBRENTEU", "布伦特原油现货日频 (FRED)", "USD/桶"),
    "CRUDE_WTI": ("DCOILWTICO", "WTI 原油现货日频 (FRED)", "USD/桶"),
    "WTI": ("DCOILWTICO", "WTI 原油现货日频 (FRED)", "USD/桶"),
    "COPPER": ("PCOPPUSDM", "全球铜价基准月频 (FRED/IMF)", "USD/吨"),
    "LMECU": ("PCOPPUSDM", "全球铜价基准月频 (FRED/IMF)", "USD/吨"),
    "IRON_ORE": ("PIORECRUSDM", "全球铁矿石价格月频 (FRED/IMF)", "USD/吨"),
    "NATURAL_GAS": ("PNGASUSUSDM", "美国天然气基准月频 (FRED/IMF)", "USD/MMBtu"),
    "WHEAT": ("PWHEAMTUSDM", "全球小麦基准月频 (FRED/IMF)", "USD/吨"),
    "SOYBEANS": ("PSOYBUSDM", "全球大豆基准月频 (FRED/IMF)", "USD/吨"),
}

SINA_REFERER_HEADERS = {
    "Referer": "https://finance.sina.com.cn",
    "User-Agent": "Mozilla/5.0 (compatible; ResearchWorkbench/1.0)",
    "Accept": "*/*",
}


def resolve_global_commodity(raw: object) -> tuple[str, str, str, str, str, str] | None:
    """Resolve a canonical global commodity symbol or alias -> (canonical, sina_sym, name, unit, exchange, currency)."""
    text = str(raw or "").strip()
    if not text:
        return None
    key = text.upper()
    canonical = (
        key
        if key in GLOBAL_COMMODITY_SPECS
        else GLOBAL_COMMODITY_ALIASES.get(key) or GLOBAL_COMMODITY_ALIASES.get(text)
    )
    if canonical is None:
        return None
    sina_sym, name, unit, exchange, currency = GLOBAL_COMMODITY_SPECS[canonical]
    return canonical, sina_sym, name, unit, exchange, currency


def is_global_commodity_symbol(raw: object) -> bool:
    return resolve_global_commodity(raw) is not None


TECH_CHAIN_FRED_SERIES: dict[str, tuple[str, str]] = {
    "semi_ip": ("IPG3344S", "美国半导体及电子元件工业产出指数"),
    "computer_ip": ("IPG3341S", "美国计算机与外设工业产出指数"),
    "elec_orders": ("A34SNO", "美国计算机与电子产品新订单"),
    "semi_ppi": ("PCU33443344", "美国半导体制造 PPI"),
    "data_center_const": ("TLNRESCONS", "美国非住宅建设支出（含数据中心参考）"),
}

SEC_USER_AGENT = "ResearchWorkbench/1.0 (readonly-research-datahub)"
REQUEST_TIMEOUT_SECONDS = 15

_CIK_PATTERN = re.compile(r"^[0-9]{1,10}$")
_SERIES_PATTERN = re.compile(r"^[A-Z0-9_.\-]{2,40}$")
_SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9.\-]{1,16}$")


def normalize_cik(value: object) -> str:
    if not isinstance(value, str) or not _CIK_PATTERN.fullmatch(value.strip()):
        raise ProviderError("sec_cik_invalid")
    return value.strip().zfill(10)


def validate_public_https_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_PUBLIC_HOSTS:
        raise ProviderError("public_source_host_not_allowed")
    return url


def _parse_rss_xml(raw: bytes, limit: int) -> list[dict[str, Any]]:
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ProviderError("rss_xml_invalid") from exc
    rows: list[dict[str, Any]] = []
    for item in root.findall(".//item")[:limit]:
        rows.append(
            {
                "title": (item.findtext("title") or "").strip(),
                "link": (item.findtext("link") or "").strip(),
                "published_at": (item.findtext("pubDate") or "").strip(),
                "summary": (item.findtext("description") or "").strip()[:1000],
            }
        )
    if not rows:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        for entry in root.findall(".//atom:entry", ns)[:limit]:
            link_el = entry.find("atom:link", ns)
            rows.append(
                {
                    "title": (entry.findtext("atom:title", default="", namespaces=ns)).strip(),
                    "link": (link_el.attrib.get("href", "") if link_el is not None else "").strip(),
                    "published_at": (
                        entry.findtext("atom:updated", default="", namespaces=ns)
                    ).strip(),
                    "summary": (entry.findtext("atom:summary", default="", namespaces=ns)).strip()[
                        :1000
                    ],
                }
            )
    return rows


def _parse_csv_rows(raw: bytes, limit: int, *, tail: bool = False) -> list[dict[str, Any]]:
    text = raw.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if tail:
        all_rows = [dict(row) for row in reader]
        return all_rows[-limit:] if len(all_rows) > limit else all_rows
    rows: list[dict[str, Any]] = []
    for row in reader:
        rows.append(dict(row))
        if len(rows) >= limit:
            break
    return rows


_MAX_SINA_DAILY_BYTES = 2 * 1024 * 1024
_SINA_JSONP_ARRAY_RE = re.compile(r"\[.*\]", re.DOTALL)
_SINA_HQ_RE = re.compile(r'hq_str_hf_[A-Za-z0-9_]+="([^"]*)"')
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _safe_float(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in {"-", "--", "null", "None", "."}:
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _parse_sina_daily_jsonp(raw: bytes) -> list[dict[str, Any]]:
    text = raw.decode("utf-8", errors="replace")
    match = _SINA_JSONP_ARRAY_RE.search(text)
    if not match:
        raise ProviderError("global_commodity_daily_parse_failed")
    try:
        parsed = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise ProviderError("global_commodity_daily_parse_failed") from exc
    if not isinstance(parsed, list):
        raise ProviderError("global_commodity_daily_parse_failed")
    return [row for row in parsed if isinstance(row, dict)]


def _validate_iso_date(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if not _ISO_DATE_RE.fullmatch(text):
        raise ProviderError("commodity_date_invalid")
    from datetime import date as _date

    try:
        _date.fromisoformat(text)
    except ValueError as exc:
        raise ProviderError("commodity_date_invalid") from exc
    return text


def _parse_sina_hf_quote(raw: bytes) -> dict[str, Any] | None:
    text = raw.decode("gb18030", errors="replace")
    match = _SINA_HQ_RE.search(text)
    if not match or not match.group(1):
        return None
    parts = match.group(1).split(",")
    if len(parts) < 13:
        return None
    price = _safe_float(parts[0])
    if price is None:
        return None
    quote_date = parts[12].strip()
    if not _ISO_DATE_RE.fullmatch(quote_date):
        return None
    from datetime import date as _date

    try:
        _date.fromisoformat(quote_date)
    except ValueError:
        return None
    return {
        "price": price,
        "bid": _safe_float(parts[2]),
        "ask": _safe_float(parts[3]),
        "high": _safe_float(parts[4]),
        "low": _safe_float(parts[5]),
        "quote_time": parts[6].strip() or None,
        "pre_close": _safe_float(parts[7]),
        "open": _safe_float(parts[8]),
        "quote_date": quote_date,
        "vendor_name": parts[13].strip() if len(parts) > 13 else None,
    }


async def _fetch_global_commodity_spot(
    query: Any,
    result: Result,
    *,
    limit: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Result:
    params = dict(query.parameters or {})
    resolved = resolve_global_commodity(params.get("asset") or params.get("commodity") or "XAUUSD")
    if resolved is None:
        raise ProviderError("global_commodity_symbol_unsupported")
    canonical, sina_sym, display_name, unit, exchange, currency = resolved
    start_date = _validate_iso_date(params.get("start_date")) or ""
    end_date = _validate_iso_date(params.get("end_date")) or ""
    if start_date and end_date and start_date > end_date:
        raise ProviderError("commodity_date_range_invalid")

    daily_url = (
        "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
        "var%20_rwb=/GlobalFuturesService.getGlobalFuturesDailyKLine"
    )
    quote_url = f"https://hq.sinajs.cn/list=hf_{sina_sym}"
    validate_public_https_url(daily_url)
    validate_public_https_url(quote_url)
    result.source_url = daily_url

    quote_info: dict[str, Any] | None = None
    quote_raw: bytes | None = None
    limitations: list[str] = ["public_source_native_fields", "historical_pit_not_verified"]

    budget = TimeoutBudget(REQUEST_TIMEOUT_SECONDS)
    client_kwargs = build_httpx_client_kwargs(
        timeout=REQUEST_TIMEOUT_SECONDS,
        transport=transport,
        headers=SINA_REFERER_HEADERS,
        follow_redirects=False,
        strip_proxy=True,
    )
    async with (
        asyncio.timeout(REQUEST_TIMEOUT_SECONDS),
        httpx.AsyncClient(**client_kwargs) as client,
    ):
        daily_resp = await async_request_with_retry(
            client,
            "GET",
            daily_url,
            params={"symbol": sina_sym},
            policy=_PHASE2_RETRY_POLICY,
            budget=budget,
            max_bytes=_MAX_SINA_DAILY_BYTES,
        )
        daily_raw = daily_resp.content

        try:
            q_resp = await async_request_with_retry(
                client,
                "GET",
                quote_url,
                policy=_PHASE2_OPTIONAL_QUOTE_POLICY,
                budget=budget,
                max_bytes=MAX_RESPONSE_BYTES,
            )
            quote_raw = q_resp.content
            quote_info = _parse_sina_hf_quote(quote_raw)
        except (ProviderError, httpx.HTTPError, TimeoutError, ValueError):
            limitations.append("realtime_quote_unavailable")

    raw_items = _parse_sina_daily_jsonp(daily_raw)
    by_date: dict[str, dict[str, Any]] = {}
    for item in raw_items:
        day = str(item.get("date") or "").strip()[:10]
        if not _ISO_DATE_RE.fullmatch(day):
            continue
        if start_date and day < start_date:
            continue
        if end_date and day > end_date:
            continue
        close_v = _safe_float(item.get("close"))
        if close_v is None:
            continue
        open_v = _safe_float(item.get("open"))
        high_v = _safe_float(item.get("high"))
        low_v = _safe_float(item.get("low"))
        vol_v = _safe_float(item.get("volume"))
        by_date[day] = {
            "asset": canonical,
            "code": canonical,
            "name": display_name,
            "date": day,
            "trade_date": day,
            "open": open_v if open_v is not None else close_v,
            "high": high_v if high_v is not None else close_v,
            "low": low_v if low_v is not None else close_v,
            "close": close_v,
            "price": close_v,
            "volume": vol_v,
            "currency": currency,
            "unit": unit,
            "exchange": exchange,
            "source_symbol": f"hf_{sina_sym}",
            "realtime": False,
        }

    ordered_dates = sorted(by_date)
    rows = [by_date[d] for d in ordered_dates]

    if quote_info is not None:
        q_price = quote_info["price"]
        q_pre = quote_info.get("pre_close")
        q_date = quote_info["quote_date"]
        q_open = quote_info.get("open")
        q_high = quote_info.get("high")
        q_low = quote_info.get("low")
        q_change = round(q_price - q_pre, 4) if q_pre is not None else None
        q_pct = (
            round(((q_price - q_pre) / q_pre) * 100.0, 4)
            if q_pre is not None and q_pre > 0
            else None
        )
        last_bar = rows[-1] if rows else None
        # Distinguish live new-session quote from post-close overnight mirror of Friday's close
        from datetime import date as _date

        q_weekday = _date.fromisoformat(q_date).weekday()
        q_time_str = str(quote_info.get("quote_time") or "")
        overnight_weekend = (
            last_bar is not None
            and q_weekday >= 5
            and (_date.fromisoformat(q_date) - _date.fromisoformat(last_bar["date"])).days <= 2
            and (not q_time_str or q_time_str < "08:30:00")
        )
        same_as_last = last_bar is not None and (
            (
                abs(float(last_bar["close"]) - q_price) < 1e-6
                and (q_high is None or abs(float(last_bar["high"]) - q_high) < 1e-6)
                and (q_low is None or abs(float(last_bar["low"]) - q_low) < 1e-6)
            )
            or overnight_weekend
        )
        if last_bar is not None and (q_date == last_bar["date"] or same_as_last):
            last_bar.update(
                price=q_price,
                close=q_price,
                pre_close=q_pre,
                change=q_change,
                change_pct=q_pct,
                bid=quote_info.get("bid"),
                ask=quote_info.get("ask"),
                quote_time=quote_info.get("quote_time"),
                quote_date=q_date,
                realtime=True,
            )
        elif (not end_date or q_date <= end_date) and (not start_date or q_date >= start_date):
            rows.append(
                {
                    "asset": canonical,
                    "code": canonical,
                    "name": display_name,
                    "date": q_date,
                    "trade_date": q_date,
                    "open": q_open if q_open is not None else q_price,
                    "high": q_high if q_high is not None else q_price,
                    "low": q_low if q_low is not None else q_price,
                    "close": q_price,
                    "price": q_price,
                    "pre_close": q_pre,
                    "change": q_change,
                    "change_pct": q_pct,
                    "bid": quote_info.get("bid"),
                    "ask": quote_info.get("ask"),
                    "quote_time": quote_info.get("quote_time"),
                    "quote_date": q_date,
                    "volume": None,
                    "currency": currency,
                    "unit": unit,
                    "exchange": exchange,
                    "source_symbol": f"hf_{sina_sym}",
                    "realtime": True,
                }
            )

    total_rows = len(rows)
    sliced = rows[-limit:] if total_rows > limit else rows
    compact_raw = json.dumps(sliced, ensure_ascii=False).encode("utf-8")
    result.raw = [compact_raw] if quote_raw is None else [compact_raw, quote_raw]
    result.raw_bytes = sum(len(chunk) for chunk in result.raw)
    result.pages_fetched = 2 if quote_raw is not None else 1
    result.rows = sliced
    result.provider_total = total_rows
    result.pagination_complete = total_rows <= limit
    result.status = "snapshot" if sliced else "empty"
    result.limitations = limitations
    result.metadata = {
        "schema_version": "rwb-public-global-commodity-v1",
        "parser_kind": "sina_global_futures",
        "asset": canonical,
        "source_symbol": f"hf_{sina_sym}",
        "currency": currency,
        "unit": unit,
        "exchange": exchange,
        "realtime": quote_info is not None,
        "quote_time": quote_info.get("quote_time") if quote_info else None,
        "quote_date": quote_info.get("quote_date") if quote_info else None,
        "historical_point_in_time": False,
        "formal_backtest_eligible": False,
    }
    log.info(
        "phase2_global_commodity_spot_completed",
        asset=canonical,
        rows=len(sliced),
        realtime=quote_info is not None,
    )
    return result


def _build_request(source: str, query: Any) -> tuple[str, dict[str, Any], dict[str, str], str]:
    params = dict(query.parameters or {})
    dataset = str(params.get("dataset") or "")
    headers = {"User-Agent": SEC_USER_AGENT, "Accept": "application/json, text/xml, text/csv, */*"}
    query_params: dict[str, Any] = {}

    if source == "ext_sec_edgar":
        if dataset == "fulltext_search":
            url = "https://efts.sec.gov/LATEST/search-index"
            query_params = {"q": str(params.get("query") or params.get("asset") or "").strip()}
            if params.get("start_date"):
                query_params["startdt"] = str(params["start_date"])
            if params.get("end_date"):
                query_params["enddt"] = str(params["end_date"])
            return url, query_params, headers, "json"
        cik = normalize_cik(
            params.get("cik") or params.get("code") or params.get("asset") or "0000320193"
        )
        if dataset == "companyfacts":
            url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
        else:
            url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        return url, query_params, headers, "json"

    if source == "ext_earnings_transcripts":
        symbol = str(params.get("asset") or params.get("symbol") or "").strip().upper()
        symbol = symbol.removesuffix(".US").removesuffix(".HK")
        if not symbol or not _SYMBOL_PATTERN.fullmatch(symbol):
            raise ProviderError("transcript_symbol_invalid")
        url = f"https://stockanalysis.com/stocks/{symbol.lower()}/transcripts/"
        return url, query_params, headers, "html_summary"

    if source == "ext_fed_text":
        feed_map = {
            "fed_speeches": "https://www.federalreserve.gov/feeds/speeches.xml",
            "fed_press_monetary": "https://www.federalreserve.gov/feeds/press_monetary.xml",
            "ecb_press": "https://www.ecb.europa.eu/rss/press.html",
        }
        url = feed_map.get(dataset or "fed_press_monetary")
        if url is None:
            raise ProviderError("fed_text_dataset_unknown")
        return url, query_params, headers, "rss"

    if source == "ext_global_commodity":
        if dataset == "cftc_disaggregated":
            url = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
            limit = min(int(params.get("limit", 100)), 500)
            query_params = {"$limit": limit}
            commodity = params.get("asset") or params.get("commodity")
            if isinstance(commodity, str) and commodity.strip():
                query_params["$q"] = commodity.strip()
            return url, query_params, headers, "json"
        if dataset == "worldbank_pink_sheet":
            indicator = str(params.get("indicator") or "CRUDE_BRENT").strip()
            if not _SERIES_PATTERN.fullmatch(indicator):
                raise ProviderError("commodity_indicator_invalid")
            url = f"https://api.worldbank.org/v2/country/WLD/indicator/{indicator}"
            query_params = {"format": "json", "per_page": min(int(params.get("limit", 100)), 500)}
            return url, query_params, headers, "json"
        # Default: FRED commodity spot/benchmark series (verified HTTP 200 keyless CSV)
        raw_ind = (
            str(params.get("indicator") or params.get("commodity") or "CRUDE_WTI").strip().upper()
        )
        series_entry = FRED_COMMODITY_SERIES.get(raw_ind)
        if series_entry is not None:
            series_id = series_entry[0]
        elif _SERIES_PATTERN.fullmatch(raw_ind):
            series_id = raw_ind
        else:
            raise ProviderError("commodity_indicator_invalid")
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv"
        query_params = {"id": series_id}
        start_iso = _validate_iso_date(params.get("start_date"))
        end_iso = _validate_iso_date(params.get("end_date"))
        if start_iso and end_iso and start_iso > end_iso:
            raise ProviderError("commodity_date_range_invalid")
        if start_iso:
            query_params["cosd"] = start_iso
        if end_iso:
            query_params["coed"] = end_iso
        return url, query_params, headers, "csv_tail"

    if source == "ext_tech_industry":
        metric = str(params.get("metric") or params.get("series") or "semi_ip").strip()
        if metric in TECH_CHAIN_FRED_SERIES:
            series_id = TECH_CHAIN_FRED_SERIES[metric][0]
        elif _SERIES_PATTERN.fullmatch(metric):
            series_id = metric
        else:
            raise ProviderError("tech_industry_metric_invalid")
        url = "https://fred.stlouisfed.org/graph/fredgraph.csv"
        query_params = {"id": series_id}
        if params.get("start_date"):
            query_params["cosd"] = str(params["start_date"])
        if params.get("end_date"):
            query_params["coed"] = str(params["end_date"])
        return url, query_params, headers, "fred_industry"

    if source == "ext_polymarket":
        endpoint = "events" if dataset == "events" else "markets"
        url = f"https://gamma-api.polymarket.com/{endpoint}"
        query_params = {
            "limit": min(int(params.get("limit", 50)), 200),
            "closed": "false",
        }
        if params.get("query") or params.get("category"):
            query_params["tag"] = str(params.get("category") or params.get("query")).strip()
        return url, query_params, headers, "json"

    if source == "ext_ici_fund_flows":
        url = "https://www.ici.org/research/stats/flows"
        return url, query_params, headers, "html_summary"

    if source == "ext_trading_economics":
        url = "https://tradingeconomics.com/calendar"
        return url, query_params, headers, "html_summary"

    if source == "ext_sw_crowding":
        url = "https://www.swsresearch.com/institute-sw/api/index_publish/current/"
        query_params = {"page": 1, "pageSize": min(int(params.get("limit", 50)), 100)}
        return url, query_params, headers, "json"

    if source == "ext_rss_feeds":
        feed_url = str(
            params.get("feed_url") or "https://www.federalreserve.gov/feeds/press_all.xml"
        ).strip()
        validate_public_https_url(feed_url)
        return feed_url, query_params, headers, "rss"

    raise ProviderError("phase2_public_source_unknown")


async def fetch(
    query: Any,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Result:
    """Fetch bounded read-only data from allowlisted keyless public sources."""
    source = str(query.source or "")
    result = Result(provider_id=source)
    if (
        query.capability == "external_data"
        and query.parameters.get("dataset", "catalog") == "catalog"
        and source in PHASE2_PUBLIC_SOURCES
    ):
        result.rows = inventory_rows(source)
        result.status = "snapshot"
        result.limitations = ["catalog_not_live_data"]
        return result

    try:
        if source not in PHASE2_PUBLIC_SOURCES:
            raise ProviderError("phase2_public_source_unknown")
        if query.as_of is not None or query.purpose == "backtest" or query.required_semantics:
            raise ProviderError("public_source_historical_semantics_unverified")
        limit = query.parameters.get("limit", 100)
        if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
            limit = 100

        if source == "ext_global_commodity" and query.parameters.get("dataset") == "commodity_spot":
            return await _fetch_global_commodity_spot(
                query, result, limit=limit, transport=transport
            )

        url, query_params, headers, parser_kind = _build_request(source, query)
        validate_public_https_url(url)
        result.source_url = url

        budget = TimeoutBudget(REQUEST_TIMEOUT_SECONDS)
        client_kwargs = build_httpx_client_kwargs(
            timeout=REQUEST_TIMEOUT_SECONDS,
            transport=transport,
            headers=headers,
            follow_redirects=False,
            strip_proxy=True,
        )
        async with (
            asyncio.timeout(REQUEST_TIMEOUT_SECONDS),
            httpx.AsyncClient(**client_kwargs) as client,
        ):
            response = await async_request_with_retry(
                client,
                "GET",
                url,
                params=query_params,
                policy=_PHASE2_RETRY_POLICY,
                budget=budget,
                max_bytes=MAX_RESPONSE_BYTES,
            )
            raw = response.content

        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1

        if parser_kind == "rss":
            rows = _parse_rss_xml(raw, limit)
        elif parser_kind == "csv":
            rows = _parse_csv_rows(raw, limit)
        elif parser_kind == "csv_tail":
            rows = _parse_csv_rows(raw, limit, tail=True)
        elif parser_kind == "fred_industry":
            # FRED exports oldest first. Apply the requested window before the
            # row limit, including when the upstream ignores cosd/coed.
            series = query_params["id"]
            observations = {}
            for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))):
                stamp = _validate_iso_date(row.get("observation_date") or row.get("DATE"))
                if not stamp or _safe_float(row.get(series)) is None:
                    continue
                if query_params.get("cosd", "") <= stamp <= query_params.get("coed", "9999-12-31"):
                    observations[stamp] = {**row, "observation_date": stamp}
            rows = [observations[key] for key in sorted(observations, reverse=True)]
            if rows:
                result.as_of = rows[0]["observation_date"]
        elif parser_kind == "json":
            payload = json.loads(raw.decode("utf-8"))
            if isinstance(payload, list):
                rows = [
                    item if isinstance(item, dict) else {"value": item} for item in payload[:limit]
                ]
            elif isinstance(payload, dict):
                data_list = (
                    payload.get("data")
                    or payload.get("results")
                    or payload.get("hits", {}).get("hits")
                )
                if isinstance(data_list, list):
                    rows = [
                        item if isinstance(item, dict) else {"value": item}
                        for item in data_list[:limit]
                    ]
                else:
                    rows = [payload]
            else:
                rows = [{"value": payload}]
        else:
            text = re.sub(r"<[^>]+>", " ", raw.decode("utf-8", errors="replace"))
            text = re.sub(r"\s+", " ", text).strip()
            rows = [{"source": source, "url": url, "excerpt": text[:4000]}]

        result.rows = rows[:limit]
        result.provider_total = len(rows)
        result.pagination_complete = len(rows) <= limit
        result.status = "snapshot" if result.rows else "empty"
        result.limitations = ["public_source_native_fields", "historical_pit_not_verified"]
        result.metadata = {
            "schema_version": "rwb-public-phase2-v1",
            "parser_kind": parser_kind,
            "historical_point_in_time": False,
            "formal_backtest_eligible": False,
        }
        log.info("phase2_public_query_completed", source=source, rows=len(result.rows))
    except asyncio.CancelledError:
        log.info("phase2_public_query_cancelled", source=source)
        raise
    except (ProviderError, httpx.HTTPError, TimeoutError, ValueError, TypeError) as exc:
        code = (
            str(exc)
            if isinstance(exc, ProviderError)
            else (
                str(sanitize_http_error(exc))
                if isinstance(exc, (httpx.HTTPError, TimeoutError))
                else "public_source_request_failed"
            )
        )
        result.status = "failed"
        result.limitations.append(code)
        log.warning(
            "phase2_public_query_failed",
            source=source,
            code=code,
            error_type=type(exc).__name__,
        )
    return result
