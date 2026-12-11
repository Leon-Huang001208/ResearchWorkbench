"""Keyless public overseas, tech-chain, commodity, and dashboard external providers (Phase 2)."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlsplit

import httpx

from core.observability import get_logger

from .external_sources import inventory_rows
from .providers import MAX_RESPONSE_BYTES, MAX_ROWS, ProviderError, Result

log = get_logger(__name__)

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
    }
)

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


def _parse_csv_rows(raw: bytes, limit: int) -> list[dict[str, Any]]:
    text = raw.decode("utf-8", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    rows: list[dict[str, Any]] = []
    for row in reader:
        rows.append(dict(row))
        if len(rows) >= limit:
            break
    return rows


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
        indicator = str(params.get("indicator") or "CRUDE_BRENT").strip()
        if not _SERIES_PATTERN.fullmatch(indicator):
            raise ProviderError("commodity_indicator_invalid")
        url = f"https://api.worldbank.org/v2/country/WLD/indicator/{indicator}"
        query_params = {"format": "json", "per_page": min(int(params.get("limit", 100)), 500)}
        return url, query_params, headers, "json"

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
        return url, query_params, headers, "csv"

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

        url, query_params, headers, parser_kind = _build_request(source, query)
        validate_public_https_url(url)
        result.source_url = url

        async with (
            asyncio.timeout(REQUEST_TIMEOUT_SECONDS),
            httpx.AsyncClient(
                transport=transport,
                timeout=REQUEST_TIMEOUT_SECONDS,
                trust_env=False,
                follow_redirects=False,
                headers=headers,
            ) as client,
        ):
            response = await client.get(url, params=query_params)
            if response.is_redirect:
                raise ProviderError("redirect_denied")
            if response.status_code != 200:
                raise ProviderError(f"http_{response.status_code}")
            raw = response.content
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ProviderError("response_size_limit")

        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1

        if parser_kind == "rss":
            rows = _parse_rss_xml(raw, limit)
        elif parser_kind == "csv":
            rows = _parse_csv_rows(raw, limit)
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
        code = str(exc) if isinstance(exc, ProviderError) else "public_source_request_failed"
        result.status = "failed"
        result.limitations.append(code)
        log.warning(
            "phase2_public_query_failed",
            source=source,
            code=code,
            error_type=type(exc).__name__,
        )
    return result
