"""Bounded, cancellable reads of named endpoints from the external-source inventory."""

import asyncio
import csv
import hashlib
import hmac
import io
import json
import math
import re
import time
from datetime import UTC, datetime
from decimal import Decimal
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx

from core.observability import get_logger

from .contracts import BusinessQuery
from .external_sources import (
    EXTERNAL_SOURCES,
    credential_transport_blocked,
    inventory_rows,
    readable_endpoints,
)
from .provider_http import (
    RetryPolicy,
    TimeoutBudget,
    async_stream_bytes_with_retry,
    build_httpx_client_kwargs,
    log_provider_http_failure,
    sanitize_http_error,
)
from .providers import DEADLINE, MAX_RESPONSE_BYTES, MAX_ROWS, ProviderError, Result
from .providers_kapsarc import (
    KAPSARC_METADATA_URL,
    KAPSARC_NUMERIC_CONTRACT,
    KAPSARC_UNITS,
    kapsarc_fields,
    kapsarc_metadata,
    kapsarc_projection,
)
from .providers_nyfed_reference import (
    NYFED_RATES_CONTRACT,
    nyfed_fields,
    nyfed_metadata,
    nyfed_projection,
)
from .providers_phase6 import (
    ECONOMIC_CALENDAR,
    STOCK_NEWS,
    project_calendar,
    project_news,
    public_request,
)
from .providers_wgc import (
    WGC_DATASETS,
    WGC_NUMERIC_CONTRACT,
    WGC_UNITS,
    wgc_fields,
    wgc_projection,
)
from .providers_wscn import WSCN_DATASETS, wscn_projection

log = get_logger(__name__)
OFFICIAL_NUMERIC_CONTRACT = "official-numeric-v2"
EXTERNAL_ENVELOPE_CONTRACT = "external-envelope-v1"
SPDR_NUMERIC_CONTRACT = "spdr-gld-trust-snapshot-v1"
SPDR_METRIC_UNITS = {
    "total_nav_usd": "USD",
    "total_tonnes": "tonnes",
    "total_ounces": "ounces",
    "shares_outstanding": "shares",
}
_SPDR_MONTHS = {
    name: index
    for index, name in enumerate(
        (
            "January",
            "February",
            "March",
            "April",
            "May",
            "June",
            "July",
            "August",
            "September",
            "October",
            "November",
            "December",
        ),
        start=1,
    )
}
EXTERNAL_ENVELOPES = frozenset(
    {
        ("ext_nasdaq", "history"),
        ("ext_cls", "hot-list"),
        ("ext_danjuan", "history"),
        ("ext_kapsarc", "production"),
    }
)
OFFICIAL_NUMERIC = frozenset(
    {("ext_worldbank", "inflation"), ("ext_nyfed", "rates"), ("ext_treasury", "cash")}
)


def official_numeric_contract(source, dataset):
    """Version only the reviewed NYFed pair; other official contracts retain v2."""
    return (
        NYFED_RATES_CONTRACT
        if (source, dataset) == ("ext_nyfed", "rates")
        else OFFICIAL_NUMERIC_CONTRACT
    )


_CASH_FIELDS = ("close_today_bal", "open_today_bal", "open_month_bal", "open_fiscal_year_bal")
_RATE_PERCENT_FIELDS = frozenset(
    {
        "percentRate",
        "percentPercentile1",
        "percentPercentile25",
        "percentPercentile75",
        "percentPercentile99",
        "targetRateFrom",
        "targetRateTo",
        "intraDayLow",
        "intraDayHigh",
        "standardDeviation",
    }
)
_PRIVATE_KEYS = re.compile(
    r"(?:password|secret|token|api_?key|registration_?key|authorization|cookie|headers?|url|host|proxy|redirect|callback|path|module|sql)",
    re.IGNORECASE,
)


def arguments(value: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        raise ProviderError("external_arguments_invalid") from None
    if not isinstance(parsed, dict) or set(parsed) - {"params", "query", "body"}:
        raise ProviderError("external_arguments_invalid")

    def validate(item: Any, depth: int = 0) -> None:
        if depth > 8:
            raise ProviderError("external_arguments_invalid")
        if isinstance(item, dict):
            if len(item) > 50 or any(_PRIVATE_KEYS.search(key) for key in item):
                raise ProviderError("external_arguments_forbidden")
            for child in item.values():
                validate(child, depth + 1)
        elif isinstance(item, list):
            if len(item) > 100:
                raise ProviderError("external_arguments_invalid")
            for child in item:
                validate(child, depth + 1)
        elif item is not None and not isinstance(item, (str, int, float, bool)):
            raise ProviderError("external_arguments_invalid")

    validate(parsed)
    for key in ("params", "query", "body"):
        if key in parsed and not isinstance(parsed[key], dict):
            raise ProviderError("external_arguments_invalid")
    return parsed


def spdr_projection(raw: bytes) -> list[dict[str, Any]]:
    """Validate four source metrics; preserve source strings and each reference date."""
    try:
        body = json.loads(raw)
        if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
            raise TypeError("invalid_envelope")
        if (
            body.get("success") is False
            or body.get("error")
            or any(
                body.get(key) not in (None, 0, "0")
                for key in ("errorcode", "error_code", "errcode")
            )
            or body.get("code") not in (None, 0, "0", 200, "200")
        ):
            raise ValueError("error_envelope")
        rows = []
        for metric, unit in SPDR_METRIC_UNITS.items():
            item = body["data"][metric]
            source_value, source_date = item["value"], item["date"]
            if (
                not isinstance(source_value, str)
                or not 1 <= len(source_value) <= 128
                or not isinstance(source_date, str)
                or not 1 <= len(source_date) <= 64
            ):
                raise ValueError("invalid_metric_text")
            number_text = source_value
            if metric == "total_nav_usd":
                match = re.fullmatch(r"US\$ ?(.+)", source_value)
                if match is None:
                    raise ValueError("invalid_currency")
                number_text = match[1]
            grammar = r"(?:0|[1-9][0-9]*|[1-9][0-9]{0,2}(?:,[0-9]{3})+)"
            if metric != "shares_outstanding":
                grammar += r"(?:\.[0-9]+)?"
            if re.fullmatch(grammar, number_text) is None:
                raise ValueError("invalid_number")
            exact = number_text.replace(",", "")
            numeric = int(exact) if metric == "shares_outstanding" else float(Decimal(exact))
            if not math.isfinite(numeric):
                raise ValueError("nonfinite_number")
            match = re.fullmatch(r"([A-Za-z]+) ([0-9]{1,2}), ([0-9]{4})", source_date)
            if match is None:
                raise ValueError("invalid_reference_date")
            reference_date = (
                datetime(int(match[3]), _SPDR_MONTHS[match[1]], int(match[2])).date().isoformat()
            )
            rows.append(
                {
                    "metric": metric,
                    "value": numeric,
                    "value_decimal": exact,
                    "source_value": source_value,
                    "reference_date": reference_date,
                    "source_reference_date": source_date,
                    "unit": unit,
                    "currency": "USD" if metric == "total_nav_usd" else None,
                }
            )
        return rows
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError, RecursionError):
        log.warning("spdr_numeric_envelope_invalid", source="ext_spdr", dataset="gld")
        raise ProviderError("spdr_numeric_schema_invalid") from None


def spdr_fields() -> dict[str, dict[str, str]]:
    """Fresh field metadata for the bounded source-native projection."""
    return {
        "metric": {"type": "string", "unit": "source_metric"},
        "value": {"type": "number", "unit": "per_row"},
        "value_decimal": {"type": "string", "unit": "per_row", "role": "exact_decimal"},
        "source_value": {"type": "string", "unit": "per_row", "role": "source_original"},
        "reference_date": {
            "type": "date",
            "unit": "date",
            "role": "reference_period_not_available_at",
        },
        "source_reference_date": {"type": "string", "unit": "date", "role": "source_original"},
        "unit": {"type": "string", "unit": "source_unit"},
        "currency": {"type": "string", "unit": "source_currency"},
    }


def endpoint_request(
    source_id: str, dataset: str, args: dict[str, Any]
) -> tuple[dict[str, Any], str]:
    if source_id == "ext_alphadesk":
        raise ProviderError("external_dataset_unknown")
    endpoint = next((ep for ep in readable_endpoints(source_id) if ep["id"] == dataset), None)
    if endpoint is None:
        raise ProviderError("external_dataset_unknown")
    params = args.get("params", {})
    names = set(re.findall(r"\{(\w+)\}", endpoint["url"]))
    if set(params) != names:
        raise ProviderError("external_parameters_mismatch")
    url = endpoint["url"]
    for name, value in params.items():
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            raise ProviderError("external_parameters_invalid")
        text = str(value)
        if len(text) > 500 or any(ord(c) < 32 for c in text):
            raise ProviderError("external_parameters_invalid")
        if "{" + name + "}" in endpoint["url"].split("?", 1)[0] and (
            text in {".", ".."} or "/" in text or "\\" in text or "%" in text
        ):
            raise ProviderError("external_parameters_invalid")
        url = url.replace("{" + name + "}", quote(text, safe=""))
    original, rendered = urlsplit(endpoint["url"]), urlsplit(url)
    if original.netloc != rendered.netloc or rendered.username or rendered.fragment:
        raise ProviderError("external_destination_invalid")
    query = args.get("query", {})
    if any(not isinstance(value, (str, int, float, bool)) for value in query.values()):
        raise ProviderError("external_parameters_invalid")
    if endpoint["method"] == "GET" and args.get("body"):
        raise ProviderError("external_body_not_allowed")
    return endpoint, url


_EASTMONEY_STOCK_REPORTS = {
    "stock-holder-count-history": "END_DATE",
    "stock-financial-highlights": "REPORTDATE",
    "stock-free-float-holders": "END_DATE",
    "stock-billboard": "TRADE_DATE",
}
_EASTMONEY_TOPIC_POOLS: dict[str, tuple[str, ...]] = {
    "stock-limit-up-pool": ("c", "p", "lbc"),
    "stock-broken-limit-pool": ("c", "p", "zbc"),
    "stock-limit-down-pool": ("c", "p", "days"),
    "stock-prev-limit-up-pool": ("c", "p", "ylbc"),
}
_STOCK_SOURCE_DATASETS = {
    "ext_eastmoney": {
        *_EASTMONEY_STOCK_REPORTS,
        *_EASTMONEY_TOPIC_POOLS,
        "stock-daily-billboard",
        "stock-company-profile",
        "stock-company-operations",
        "stock-announcement-list",
        "stock-announcement-body",
    },
    "ext_sina": {
        "cn-stock-market-page",
        "cn-stock-daily-sample",
        "cn-stock-industry-raw",
        "cn-stock-quote",
    },
    "ext_tencent": {"cn-stock-qfq-daily", "overseas-stock-quote-batch"},
}


def stock_source_request(args, query):
    """Keep the case-study datasets bound to their named filters and source contracts."""
    if query.as_of is not None or query.purpose == "backtest" or query.required_semantics:
        raise ProviderError("stock_source_historical_semantics_unsupported")
    if args.get("query") or args.get("body"):
        raise ProviderError("stock_source_arguments_unsupported")
    patterns = {
        "code": r"(?:[036][0-9]{5})",
        "page": r"[1-9][0-9]{0,3}",
        "page_size": r"[1-9][0-9]{0,2}",
        "symbol": r"(?:sh6|sz[03])[0-9]{5}",
        "article_id": r"[A-Z]{1,4}[0-9]{8,30}",
        "date": r"[0-9]{8}",
        "trade_date": r"[0-9]{4}-[0-9]{2}-[0-9]{2}",
        "count": r"[1-9][0-9]{0,2}",
        "codes": r"(?:hk[0-9]{5}|us[A-Z][A-Z0-9.]{0,15})(?:,(?:hk[0-9]{5}|us[A-Z][A-Z0-9.]{0,15})){0,49}",
    }
    if (
        query.source == "ext_eastmoney"
        and query.parameters.get("dataset") == "stock-company-profile"
    ):
        patterns["symbol"] = r"(?:sh6[0-9]{5}|sz[03][0-9]{5}|bj920[0-9]{3})"
    for key, value in args.get("params", {}).items():
        if (
            isinstance(value, bool)
            or key not in patterns
            or not re.fullmatch(patterns[key], str(value), re.IGNORECASE)
        ):
            raise ProviderError("stock_source_arguments_invalid")
    if "date" in args.get("params", {}):
        try:
            datetime.strptime(str(args["params"]["date"]), "%Y%m%d")
        except ValueError:
            raise ProviderError("stock_source_arguments_invalid") from None
    if "trade_date" in args.get("params", {}):
        try:
            datetime.strptime(str(args["params"]["trade_date"]), "%Y-%m-%d")
        except ValueError:
            raise ProviderError("stock_source_arguments_invalid") from None
    if "page_size" in args.get("params", {}):
        ps = int(str(args["params"]["page_size"]))
        if not 1 <= ps <= 200:
            raise ProviderError("stock_source_arguments_invalid")
    if "codes" in args.get("params", {}):
        tokens = str(args["params"]["codes"]).split(",")
        if not 1 <= len(tokens) <= 50 or len(set(tokens)) != len(tokens):
            raise ProviderError("stock_source_arguments_invalid")
        prefixes = {tok[:2] for tok in tokens}
        if len(prefixes) != 1 or prefixes not in ({"hk"}, {"us"}):
            raise ProviderError("stock_source_arguments_invalid")
        if prefixes == {"us"} and any(tok[2:] != tok[2:].upper() for tok in tokens):
            raise ProviderError("stock_source_arguments_invalid")


def _eastmoney_report_row(dataset, row, code):
    if row["SECURITY_CODE"] != code:
        raise ValueError("unexpected_symbol")
    datetime.fromisoformat(row[_EASTMONEY_STOCK_REPORTS[dataset]])
    if dataset == "stock-holder-count-history":
        _nonnegative(row["HOLDER_NUM"])
        if row["HOLD_NOTICE_DATE"] is not None:
            datetime.fromisoformat(row["HOLD_NOTICE_DATE"])
        _number(row["HOLDER_NUM_RATIO"])
    elif dataset == "stock-financial-highlights":
        fields = ("TOTAL_OPERATE_INCOME", "PARENT_NETPROFIT", "WEIGHTAVG_ROE")
        available = tuple(_number(row[field]) for field in fields)
        if not any(available):
            raise ValueError("financial_values_missing")
    elif dataset == "stock-free-float-holders":
        _positive(row["HOLDER_RANK"])
        _nonnegative(row["HOLD_NUM"])
        _number(row["FREE_HOLDNUM_RATIO"])
        if not isinstance(row["HOLDER_NAME"], str) or not row["HOLDER_NAME"].strip():
            raise ValueError("holder_name_missing")
    elif not _number(row["BILLBOARD_NET_AMT"]):
        raise ValueError("billboard_values_missing")


def _opt_float(value: str | None) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in {"-", "--", "N/A", "null"}:
        return None
    try:
        parsed = float(text)
        return parsed if math.isfinite(parsed) else None
    except ValueError:
        return None


def _opt_yi_to_units(value: str | None) -> float | None:
    parsed = _opt_float(value)
    if parsed is None or parsed <= 0:
        return None
    return round(parsed * 1e8, 2)


def _parse_tencent_overseas_batch(raw: bytes, expected_codes: set[str]) -> list[dict[str, Any]]:
    text = raw.decode("gb18030", errors="replace").strip()
    if not text:
        raise ValueError("empty_quote_payload")
    line_re = re.compile(r'^v_((?:hk[0-9]{5})|(?:us[A-Z][A-Z0-9.]{0,15}))="([^"\r\n]*)";?$')
    rows: list[dict[str, Any]] = []
    matched_lines = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = line_re.fullmatch(stripped)
        if match is None:
            raise ValueError("unexpected_tencent_quote_line")
        token, body = match.group(1), match.group(2)
        if token not in expected_codes:
            raise ValueError("unexpected_symbol")
        matched_lines += 1
        if not body:
            continue
        parts = body.split("~")
        if len(parts) < 46:
            continue
        is_hk = token.startswith("hk")
        code = token[2:]
        price = _opt_float(parts[3])
        if price is None or price <= 0:
            continue
        quote_time_raw = parts[30].strip() if len(parts) > 30 else ""
        quote_time = quote_time_raw.replace("/", "-") if quote_time_raw else None
        if is_hk:
            turnover_pct = _opt_float(parts[59]) if len(parts) > 59 else None
            currency = parts[75].strip() if len(parts) > 75 and parts[75].strip() else "HKD"
        else:
            turnover_pct = _opt_float(parts[38]) if len(parts) > 38 else None
            currency = parts[35].strip() if len(parts) > 35 and parts[35].strip() else "USD"
        rows.append(
            {
                "symbol": f"{code}.{'HK' if is_hk else 'US'}",
                "code": code,
                "market": "HK" if is_hk else "US",
                "name": parts[1].strip() or code,
                "english_name": (
                    parts[46].strip() if len(parts) > 46 and parts[46].strip() else None
                ),
                "price": price,
                "prev_close": _opt_float(parts[4]),
                "open": _opt_float(parts[5]),
                "high": _opt_float(parts[33]) if len(parts) > 33 else None,
                "low": _opt_float(parts[34]) if len(parts) > 34 else None,
                "change": _opt_float(parts[31]) if len(parts) > 31 else None,
                "change_pct": _opt_float(parts[32]) if len(parts) > 32 else None,
                "amplitude_pct": _opt_float(parts[43]) if len(parts) > 43 else None,
                "volume": _opt_float(parts[36] if len(parts) > 36 and parts[36] else parts[6]),
                "amount": _opt_float(parts[37]) if len(parts) > 37 else None,
                "turnover_pct": turnover_pct,
                "pe_ttm": _opt_float(parts[39]) if len(parts) > 39 else None,
                "total_market_cap": _opt_yi_to_units(parts[45]) if len(parts) > 45 else None,
                "float_market_cap": _opt_yi_to_units(parts[44]) if len(parts) > 44 else None,
                "currency": currency,
                "quote_time": quote_time,
                "source": "tencent",
            }
        )
    if matched_lines == 0:
        raise ValueError("unexpected_tencent_quote_payload")
    return rows


def stock_source_projection(source, dataset, raw, args):
    params = args.get("params", {})
    try:
        if dataset == "cn-stock-industry-raw":
            text = raw.decode("gbk")
            if not text.startswith("var S_Finance_bankuai_sinaindustry = {"):
                raise ValueError("unexpected_source")
            return [{"text": text, "format": "source_text"}], 1, True

        if dataset == "cn-stock-quote":
            text = raw.decode("gb18030").strip()
            match = re.fullmatch(r'var hq_str_([a-z0-9]+)="([^"\r\n]*)";', text)
            if match is None or match.group(1) != params["symbol"]:
                raise ValueError("unexpected_symbol")
            fields = match.group(2).split(",")
            if len(fields) < 6 or not fields[0] or not _number(fields[3]):
                raise ValueError("quote_fields_missing")
            return [{"text": text, "format": "source_text"}], 1, True

        if dataset == "overseas-stock-quote-batch":
            expected_codes = set(str(params["codes"]).split(","))
            rows = _parse_tencent_overseas_batch(raw, expected_codes)
            return rows, len(rows), True

        payload = json.loads(raw)
        if dataset == "cn-stock-qfq-daily":
            if payload["code"] != 0:
                raise ProviderError("stock_source_upstream_failed")
            rows = payload["data"][params["symbol"]]["qfqday"]
            if (
                not isinstance(rows, list)
                or not rows
                or any(not isinstance(row, list) or len(row) < 6 for row in rows)
            ):
                raise ValueError("qfq_rows_missing")
            for row in rows:
                _day(row[0])
                if not all(_number(value) for value in row[1:6]):
                    raise ValueError("qfq_values_missing")
            return [{"data": {params["symbol"]: {"qfqday": rows}}}], None, None

        if source == "ext_sina":
            keys = ("code", "nmc") if dataset == "cn-stock-market-page" else ("day", "close")
            if not isinstance(payload, list) or any(
                not isinstance(row, dict) or any(key not in row for key in keys) for row in payload
            ):
                raise ValueError("unexpected_source")
            return payload, None, None

        if dataset in _EASTMONEY_STOCK_REPORTS:
            if payload["success"] is not True or payload["code"] != 0:
                raise ProviderError("stock_source_upstream_failed")
            report = payload["result"]
            if report is None:
                raise ValueError("report_coverage_unreported")
            rows, total = report["data"], _nonnegative(report["count"])
            page_size, page = 20, int(params["page"])
            keys = ("SECURITY_CODE", _EASTMONEY_STOCK_REPORTS[dataset])
            for row in rows:
                _eastmoney_report_row(dataset, row, str(params["code"]))
        elif dataset in _EASTMONEY_TOPIC_POOLS:
            if payload["rc"] != 0:
                raise ProviderError("stock_source_upstream_failed")
            data = payload["data"]
            if data is None:
                return [], None, None
            qdate = str(data.get("qdate") or "")
            req_date = str(params["date"])
            if not re.fullmatch(r"[0-9]{8}", qdate) or qdate < req_date:
                raise ValueError("unexpected_trade_date")
            rows, total = data["pool"], _nonnegative(data["tc"])
            keys = _EASTMONEY_TOPIC_POOLS[dataset]
            page_size, page = 400, 1
        elif dataset == "stock-daily-billboard":
            if payload.get("code") == 9201 and payload.get("result") is None:
                return [], 0, True
            if payload.get("success") is not True or payload.get("code") != 0:
                raise ProviderError("stock_source_upstream_failed")
            report = payload["result"]
            if report is None:
                raise ValueError("report_coverage_unreported")
            rows, total = report["data"], _nonnegative(report["count"])
            page_size, page = int(params["page_size"]), int(params["page"])
            req_trade_date = str(params["trade_date"])
            keys = ("SECURITY_CODE", "TRADE_DATE")
            for row in rows:
                if (
                    not isinstance(row, dict)
                    or not isinstance(row.get("SECURITY_CODE"), str)
                    or not row["SECURITY_CODE"].strip()
                    or not str(row.get("TRADE_DATE") or "").startswith(req_trade_date)
                ):
                    raise ValueError("unexpected_trade_date")
        elif dataset == "stock-company-operations":
            rows = payload["hxtc"]
            if not isinstance(rows, list) or any(
                not isinstance(row, dict)
                or row.get("SECURITY_CODE") != params["symbol"][2:]
                or not isinstance(row.get("MAINPOINT_CONTENT"), str)
                or not row["MAINPOINT_CONTENT"].strip()
                for row in rows
            ):
                raise ValueError("unexpected_source")
            return rows, None, None
        elif dataset == "stock-company-profile":
            rows = payload["jbzl"]
            if not isinstance(rows, list):
                raise TypeError("unexpected_source")
            for row in rows:
                if not isinstance(row, dict):
                    raise TypeError("unexpected_source")
                if "SECURITY_CODE" in row and row["SECURITY_CODE"] != params["symbol"][2:]:
                    raise ProviderError("stock_identity_mismatch")
                if not isinstance(row.get("ORG_PROFILE"), str) or not row["ORG_PROFILE"].strip():
                    raise ValueError("unexpected_source")
            return rows, len(rows), True
        elif dataset == "stock-announcement-list":
            if payload["success"] != 1:
                raise ProviderError("stock_source_upstream_failed")
            data = payload["data"]
            page, page_size = int(params["page"]), 20
            if data["page_index"] != page or data["page_size"] != page_size:
                raise ValueError("unexpected_page")
            rows, total, keys = (
                data["list"],
                _nonnegative(data["total_hits"]),
                (
                    "art_code",
                    "notice_date",
                    "title",
                ),
            )
            if any(
                row.get("codes")
                and not any(item["stock_code"] == str(params["code"]) for item in row["codes"])
                for row in rows
            ):
                raise ValueError("unexpected_symbol")
        else:
            if payload["success"] != 1:
                raise ProviderError("stock_source_upstream_failed")
            data = payload["data"]
            if (
                data["art_code"] != params["article_id"]
                or data.get("page_index", 1) != 1
                or not isinstance(data["notice_content"], str)
                or not data["notice_content"].strip()
            ):
                raise ValueError("unexpected_document")
            # This is one HTML page; attachments are still references.
            return [data], None, None

        expected = max(0, min(page_size, total - (page - 1) * page_size))
        if (
            not isinstance(rows, list)
            or len(rows) != expected
            or any(not isinstance(row, dict) or any(key not in row for key in keys) for row in rows)
        ):
            raise ValueError("unexpected_page")
        return rows, total, (page - 1) * page_size == 0 and len(rows) == total
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
        raise ProviderError("stock_source_payload_invalid") from None


def _day(value):
    if (
        not isinstance(value, str)
        or datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") != value
    ):
        raise ValueError("invalid_date")
    return value


def _positive(value):
    if isinstance(value, bool) or not re.fullmatch(r"[1-9][0-9]*", str(value)):
        raise ValueError("invalid_page")
    return int(value)


def _nonnegative(value):
    if isinstance(value, bool) or not re.fullmatch(r"0|[1-9][0-9]*", str(value)):
        raise ValueError("invalid_count")
    return int(value)


def official_numeric_request(source, dataset, args):
    """Validate only reviewed filter syntax; never fetch additional pages implicitly."""
    if (source, dataset) not in OFFICIAL_NUMERIC:
        return
    try:
        filters = args.get("query", {})
        allowed = (
            {"date", "page", "per_page", "format"}
            if source == "ext_worldbank"
            else (
                {"filter", "page[size]", "page[number]", "format"}
                if source == "ext_treasury"
                else set()
            )
        )
        if filters.keys() - allowed or args.get("body"):
            raise ValueError("unsupported_filter")
        if filters.get("format", "json") != "json":
            raise ValueError("invalid_format")
        for key in ("page", "per_page", "page[size]", "page[number]"):
            if key in filters:
                _positive(filters[key])
        if source == "ext_worldbank" and "date" in filters:
            years = str(filters["date"]).split(":")
            if (
                len(years) not in {1, 2}
                or any(re.fullmatch(r"[0-9]{4}", year) is None for year in years)
                or years[0] > years[-1]
            ):
                raise ValueError("invalid_year_range")
        if source == "ext_nyfed":
            start, end = (args["params"][key] for key in ("start", "end"))
            if _day(start) > _day(end):
                raise ValueError("invalid_date_range")
        if source == "ext_treasury" and "filter" in filters:
            lower, upper = [], []
            for clause in str(filters["filter"]).split(","):
                field, operation, value = clause.split(":")
                if field != "record_date" or operation not in {"eq", "gte", "lte"}:
                    raise ValueError("unsupported_filter")
                _day(value)
                if operation in {"eq", "gte"}:
                    lower.append(value)
                if operation in {"eq", "lte"}:
                    upper.append(value)
            if lower and upper and max(lower) > min(upper):
                raise ValueError("invalid_date_range")
    except (ValueError, TypeError, KeyError):
        log.warning("external_numeric_request_invalid", source=source, dataset=dataset)
        raise ProviderError("external_numeric_request_invalid") from None


def _number(value):
    if value is None or value == "null":
        return False
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise TypeError("invalid_numeric")
    if not math.isfinite(float(value)):
        raise ValueError("invalid_numeric")
    return True


def _official_rows(source, body, args):
    filters = args.get("query", {})
    if source == "ext_worldbank":
        if not isinstance(body, list) or len(body) != 2 or not isinstance(body[0], dict):
            raise ValueError("invalid_worldbank")
        header, rows = body
        page = _positive(header["page"])
        pages, total = _nonnegative(header["pages"]), _nonnegative(header["total"])
        size = _positive(header["per_page"])
        if page != _positive(filters.get("page", 1)) or size != _positive(
            filters.get("per_page", 100)
        ):
            raise ValueError("pagination_identity_mismatch")
        if rows is None and total == 0:
            rows = []
        if (
            not isinstance(rows, list)
            or total < 0
            or pages != (total + size - 1) // size
            or page > max(1, pages)
            or len(rows) != max(0, min(size, total - (page - 1) * size))
        ):
            raise ValueError("pagination_inconsistent")
        seen = set()
        for row in rows:
            year = row["date"]
            if (
                row["indicator"]["id"] != "FP.CPI.TOTL.ZG"
                or row["countryiso3code"] != "WLD"
                or row["country"]["id"] != "1W"
                or not isinstance(year, str)
                or re.fullmatch(r"[0-9]{4}", year) is None
                or year in seen
            ):
                raise ValueError("observation_identity_mismatch")
            years = str(filters.get("date", year)).split(":")
            if not years[0] <= year <= years[-1]:
                raise ValueError("date_filter_mismatch")
            _number(row["value"])
            seen.add(year)
        return rows, total, pages <= 1
    if (
        not isinstance(body, dict)
        or not {"data", "meta", "links"} <= body.keys()
        or not isinstance(body["data"], list)
    ):
        raise ValueError("invalid_treasury")
    rows, meta, links = body["data"], body["meta"], body["links"]
    count, total, pages = (
        _nonnegative(meta[key]) for key in ("count", "total-count", "total-pages")
    )
    size, page = _positive(filters.get("page[size]", 20)), _positive(filters.get("page[number]", 1))
    if (
        count != len(rows)
        or total < 0
        or pages != (total + size - 1) // size
        or page > max(1, pages)
        or count != max(0, min(size, total - (page - 1) * size))
        or bool(links.get("next")) != (page < pages)
        or bool(links.get("prev")) != (page > 1)
    ):
        raise ValueError("pagination_inconsistent")
    seen = set()
    for row in rows:
        day = _day(row["record_date"])
        key = (day, row["account_type"], row["src_line_nbr"])
        if (
            row["table_nbr"] != "I"
            or row["table_nm"] != "Operating Cash Balance"
            or not row["account_type"]
            or key in seen
        ):
            raise ValueError("cash_identity_mismatch")
        for clause in str(filters.get("filter", "")).split(","):
            if clause:
                _, operation, expected = clause.split(":")
                if not {"eq": day == expected, "gte": day >= expected, "lte": day <= expected}[
                    operation
                ]:
                    raise ValueError("date_filter_mismatch")
        for field in _CASH_FIELDS:
            if (
                meta["dataTypes"][field] != "CURRENCY0"
                or meta["dataFormats"][field] != "$1,000,000"
            ):
                raise ValueError("cash_unit_mismatch")
            _number(row[field])
        seen.add(key)
    return rows, total, pages <= 1


def _quantapi_history_body(args: dict[str, Any]) -> dict[str, Any]:
    """Wrap only the documented history contract, before reading credentials."""
    reason = "quantapi_history_contract_invalid"
    body = args.get("body", {})
    if args.get("query") or ("reqBody" in body and set(body) != {"reqBody"}):
        raise ProviderError(reason)
    payload = body.get("reqBody") if "reqBody" in body else body
    required = {"codes", "indicators", "startdate", "enddate"}
    if (
        not isinstance(payload, dict)
        or not required <= payload.keys()
        or payload.keys() - required - {"functionpara"}
    ):
        raise ProviderError(reason)
    for key in required:
        value = payload[key]
        if (
            not isinstance(value, str)
            or not 1 <= len(value) <= (10 if key.endswith("date") else 4096)
            or any(char.isspace() or ord(char) < 32 for char in value)
            or any(not part for part in value.split(","))
        ):
            raise ProviderError(reason)
        if key in {"codes", "indicators"}:
            pattern = r"[A-Za-z0-9._-]+" if key == "codes" else r"[A-Za-z0-9_]+"
            if any(re.fullmatch(pattern, part) is None for part in value.split(",")):
                raise ProviderError(reason)
    dates = []
    for key in ("startdate", "enddate"):
        value = payload[key]
        pattern = "%Y-%m-%d" if "-" in value else "%Y/%m/%d" if "/" in value else "%Y%m%d"
        try:
            day = datetime.strptime(value, pattern)
        except ValueError:
            raise ProviderError(reason) from None
        if day.strftime(pattern) != value:
            raise ProviderError(reason)
        dates.append(day)
    if dates[0] > dates[1]:
        raise ProviderError(reason)
    options = payload.get("functionpara", {})
    enums = {
        "Interval": {"D", "W", "M", "Q", "S", "Y"},
        "SampleInterval": {"D", "W", "M", "Q", "S", "Y"},
        "CPS": {"1", "2"},
        "PriceType": {"1", "2"},
        "Currency": {"RMB", "MHB", "GHB", "YSHB"},
    }
    if (
        not isinstance(options, dict)
        or options.keys() - enums.keys() - {"Fill", "BaseDate"}
        or {"Interval", "SampleInterval"} <= options.keys()
    ):
        raise ProviderError(reason)
    for key, value in options.items():
        if key in enums:
            if not isinstance(value, str) or value not in enums[key]:
                raise ProviderError(reason)
        elif key == "BaseDate":
            try:
                if (
                    not isinstance(value, str)
                    or datetime.strptime(value, "%Y-%m-%d").strftime("%Y-%m-%d") != value
                ):
                    raise ValueError
            except ValueError:
                raise ProviderError(reason) from None
        elif not isinstance(value, str) or value not in {"Previous", "Blank", "Omit"}:
            try:
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (str, int, float))
                    or not math.isfinite(float(value))
                ):
                    raise ValueError
            except (ValueError, OverflowError):
                raise ProviderError(reason) from None
    # Host safety budget, not vendor/account quota or the returned-row limit.
    cells = (
        len(payload["codes"].split(","))
        * len(payload["indicators"].split(","))
        * ((dates[1] - dates[0]).days + 1)
    )
    if cells > MAX_ROWS:
        raise ProviderError("quantapi_history_workload_limit")
    return {"reqBody": payload}


_NESTED_LIST_KEYS = (
    "refRates",
    "items",
    "data",
    "results",
    "records",
    "rows",
    "entries",
    "articles",
    "events",
    "series",
    "points",
    "values",
    "tables",
    "list",
)


def _list_payload(payload: Any) -> list[Any] | None:
    """Dict payloads with a primary list become real rows so samples stay small."""

    if not isinstance(payload, dict):
        return None
    results = payload.get("Results")
    if isinstance(results, dict) and isinstance(results.get("series"), list) and results["series"]:
        return results["series"]
    for key in _NESTED_LIST_KEYS:
        value = payload.get(key)
        if isinstance(value, list) and value:
            return value
    return None


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self.hidden += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data: str) -> None:
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def response_rows(raw: bytes, content_type: str, encoding: str = "utf-8") -> list[dict[str, Any]]:
    text = raw.decode(encoding, errors="replace")
    stripped = text.lstrip()
    if "json" in content_type or stripped.startswith(("{", "[")):
        try:
            payload = json.loads(text)
        except ValueError:
            raise ProviderError("external_invalid_json") from None
        if isinstance(payload, dict):
            for key in ("errorcode", "error_code", "errcode"):
                if key in payload and payload[key] not in (0, "0", None):
                    raise ProviderError("vendor_rejected")
            if payload.get("success") is False or payload.get("error"):
                raise ProviderError("vendor_rejected")
            if "code" in payload and payload["code"] not in (0, "0", 200, "200", None):
                raise ProviderError("vendor_rejected")
            if isinstance(payload.get("chart"), dict) and payload["chart"].get("error"):
                raise ProviderError("vendor_rejected")
        list_rows = _list_payload(payload)
        if list_rows is not None:
            return [row if isinstance(row, dict) else {"value": row} for row in list_rows]
        if isinstance(payload, list):
            return [row if isinstance(row, dict) else {"value": row} for row in payload]
        return [payload if isinstance(payload, dict) else {"value": payload}]
    if "csv" in content_type or stripped.startswith(("DATE,", "observation_date,")):
        return list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    if "xml" in content_type or stripped.startswith(("<?xml", "<rss", "<feed")):
        if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
            raise ProviderError("external_xml_invalid")
        try:
            root = ElementTree.fromstring(text)
        except ElementTree.ParseError:
            raise ProviderError("external_xml_invalid") from None
        entries = [
            item
            for item in root.iter()
            if item.tag.rsplit("}", 1)[-1] in {"item", "entry", "event"}
        ]
        return [
            {
                child.tag.rsplit("}", 1)[-1]: "".join(child.itertext()).strip() or child.get("href")
                for child in entry
            }
            for entry in entries
        ] or [{"text": text}]
    if "html" in content_type or stripped.lower().startswith(("<html", "<!doctype html")):
        parser = PageText()
        parser.feed(text)
        return [{"text": "\n".join(parser.parts), "format": "page_text"}]
    return [{"text": text, "format": "source_text"}]


def external_business_envelope(source, dataset, raw):
    """Only verified business envelopes; reference lines and error bodies are not rows."""
    selected = (source, dataset)
    if selected not in EXTERNAL_ENVELOPES:
        return None
    try:
        if selected == ("ext_kapsarc", "production"):
            records = csv.reader(io.StringIO(raw.decode("utf-8-sig")), delimiter=";", strict=True)
            fields = ["country", "sub_commodity", "year", "production"]
            if next(records, None) != fields:
                raise ValueError("header_mismatch")
            rows = []
            identities = set()
            for parts in records:
                if not parts:
                    continue
                if (
                    len(parts) != 4
                    or not all(part.strip() for part in parts)
                    or re.fullmatch(r"[0-9]{4}", parts[2]) is None
                ):
                    raise ValueError("invalid_csv_row")
                year = int(parts[2])
                value = float(parts[3])
                identity = tuple(parts[:3])
                if (
                    not 1 <= year <= datetime.now(UTC).year
                    or not math.isfinite(value)
                    or value < 0
                    or identity in identities
                ):
                    raise ValueError("invalid_production")
                identities.add(identity)
                rows.append(dict(zip(fields, parts, strict=True)))
            return rows, len(rows), None
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise TypeError("envelope_required")
        if selected == ("ext_nasdaq", "history"):
            code = body["status"]["rCode"]
            if type(code) is not int:
                raise TypeError("invalid_status")
            if code != 200:
                raise ProviderError("vendor_rejected")
            if body.get("data") is None:
                raise ValueError("missing_business_data")
        elif selected == ("ext_cls", "hot-list"):
            code = body["errno"]
            if type(code) not in {int, str}:
                raise TypeError("invalid_status")
            if code not in {0, "0"}:
                raise ProviderError("vendor_rejected")
        else:
            code = body["result_code"]
            if type(code) not in {int, str}:
                raise TypeError("invalid_status")
            if code not in {0, "0"}:
                raise ProviderError("vendor_rejected")
            history = body["data"]["index_eva_pe_growths"]
            if not isinstance(history, list):
                raise TypeError("invalid_history")
            if not history:
                return [], 0, None
        # No successful Nasdaq/CLS/Danjuan business schema has been verified.
        log.warning("external_business_schema_unverified", source=source, dataset=dataset)
        raise ProviderError("external_business_schema_unverified")
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        UnicodeError,
        csv.Error,
        OverflowError,
    ):
        log.warning("external_business_envelope_invalid", source=source, dataset=dataset)
        raise ProviderError("external_numeric_schema_invalid") from None


def numeric_envelope(source, dataset, raw, fallback_rows, args=None):
    """Closed official envelopes; original bytes retain publication/revision limits."""
    selected = (source, dataset)
    if selected not in {
        ("ext_worldbank", "inflation"),
        ("ext_bls", "series"),
        ("ext_ths", "cmd_history_quotation"),
        *OFFICIAL_NUMERIC,
    }:
        return fallback_rows, None, None
    try:
        if selected == ("ext_nyfed", "rates"):
            rows = nyfed_projection(raw, args or {})
            return rows, len(rows), True
        body = json.loads(raw)
        if selected in OFFICIAL_NUMERIC:
            return _official_rows(source, body, args or {})
        if selected == ("ext_bls", "series"):
            if not isinstance(body, dict) or body.get("status") != "REQUEST_SUCCEEDED":
                raise ValueError("invalid_bls_status")
            series = body["Results"]["series"]
            if not isinstance(series, list):
                raise ValueError("invalid_series")
            rows = []
            for item in series:
                if not isinstance(item.get("seriesID"), str) or not isinstance(
                    item.get("data"), list
                ):
                    raise TypeError("invalid_series")
                for row in item["data"]:
                    if (
                        not isinstance(row, dict)
                        or not {"year", "period", "value"} <= row.keys()
                        or "series_id" in row
                    ):
                        raise ValueError("invalid_observation")
                    rows.append({"series_id": item["seriesID"], **row})
            return rows, len(rows), True
        tables = body["tables"]
        if not isinstance(tables, list):
            raise TypeError("invalid_tables")
        rows = []
        for item in tables:
            times, fields, asset = item["time"], item["table"], item["thscode"]
            if (
                not isinstance(times, list)
                or not isinstance(fields, dict)
                or not fields
                or not isinstance(asset, str)
                or not asset
                or {"asset", "date"} & fields.keys()
                or any(not isinstance(t, str) or not t for t in times)
                or any(
                    not isinstance(values, list) or len(values) != len(times)
                    for values in fields.values()
                )
            ):
                raise ValueError("unaligned_history")
            for index, day in enumerate(times):
                rows.append(
                    {
                        "asset": asset,
                        "date": day,
                        **{key: values[index] for key, values in fields.items()},
                    }
                )
        return rows, len(rows), True
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        log.warning("external_numeric_envelope_invalid", source=source, dataset=dataset)
        raise ProviderError("external_numeric_schema_invalid") from None


def _rows_reflect_credentials(rows: Any, secrets: list[str]) -> bool:
    """Inspect decoded strings before publishing; never log credential contents."""
    sensitive = tuple(secret for secret in secrets if secret)
    if not sensitive:
        return False
    pending: list[Any] = [rows]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            if any(secret in value for secret in sensitive):
                return True
        elif isinstance(value, dict):
            pending.extend(value.keys())
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    return False


_EXTERNAL_GET_RETRY_POLICY = RetryPolicy(max_attempts=2, base_delay=0.05, max_delay=0.25)
_EXTERNAL_NO_RETRY_POLICY = RetryPolicy(max_attempts=1)


def _external_status_error(status_code: int) -> str:
    if 300 <= status_code < 400:
        return "redirect_denied"
    return f"http_{status_code}"


async def bounded_response(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    budget: TimeoutBudget | None = None,
    policy: RetryPolicy | None = None,
    provider: str | None = None,
    **kwargs: Any,
) -> tuple[bytes, str, str]:
    eff_policy = policy or (
        _EXTERNAL_GET_RETRY_POLICY if method.upper() == "GET" else _EXTERNAL_NO_RETRY_POLICY
    )
    raw, resp_headers, encoding = await async_stream_bytes_with_retry(
        client,
        method,
        url,
        params=kwargs.get("params"),
        headers=kwargs.get("headers"),
        json_body=kwargs.get("json"),
        data=kwargs.get("data"),
        content=kwargs.get("content"),
        policy=eff_policy,
        budget=budget,
        max_bytes=MAX_RESPONSE_BYTES,
        status_error_mapper=_external_status_error,
        provider=provider,
    )
    return raw, resp_headers.get("content-type", ""), encoding


async def _source_secret(connections: Any, source_id: str) -> str:
    if connections is None:
        raise ProviderError("blocked_config")
    try:
        secret = await asyncio.to_thread(connections.read_source_secret, source_id)
    except Exception:  # noqa: BLE001 - credential backends must fail closed without secret details.
        raise ProviderError("blocked_config") from None
    if not isinstance(secret, str) or not secret:
        raise ProviderError("blocked_config")
    return secret


def _quantapi_configuration(secret: str) -> tuple[str | None, str | None]:
    """Accept bounded opaque tokens, without exposing configuration in errors."""
    try:
        if len(secret) > 16384:
            raise ValueError
        value = secret.strip()
        config = json.loads(value) if value.startswith(("{", "[")) else {"access_token": value}
        if not isinstance(config, dict):
            raise TypeError
        tokens = []
        for key in ("access_token", "refresh_token"):
            token = config.get(key)
            if token is not None and (
                not isinstance(token, str)
                or len(token) > 4096
                or any(ord(char) < 33 or ord(char) > 126 for char in token)
            ):
                raise ValueError
            tokens.append(token or None)
        if not any(tokens):
            raise ValueError
        return tokens[0], tokens[1]
    except (TypeError, ValueError):
        raise ProviderError("vendor_auth_failed") from None


async def _quantapi_credentials(client: httpx.AsyncClient, secret: str) -> tuple[str, list[str]]:
    token, refresh = _quantapi_configuration(secret)
    sensitive = [value for value in (secret, token, refresh) if value]
    if token:
        return token, sensitive
    try:
        raw, _, _ = await bounded_response(
            client,
            "POST",
            "https://quantapi.51ifind.com/api/v1/get_access_token",
            headers={"refresh_token": refresh},
        )
        body = json.loads(raw)
        if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
            raise TypeError
        token, _ = _quantapi_configuration(
            json.dumps({"access_token": body["data"].get("access_token")})
        )
        if body.get("errorcode", 0) != 0 or not token:
            raise ValueError
        return token, [*sensitive, token]
    except (KeyError, TypeError, ValueError):
        raise ProviderError("vendor_auth_failed") from None


async def credentials(
    client: httpx.AsyncClient, source_id: str, connections: Any
) -> tuple[str, list[str]]:
    secret = await _source_secret(connections, source_id)
    if source_id != "ext_ths":
        return secret, [secret]
    return await _quantapi_credentials(client, secret)


async def verify_quantapi_authorization(connections, *, transport=None):
    """Verify existing access via metadata, or exchange a refresh-only config."""
    started = time.perf_counter()
    try:
        async with (
            asyncio.timeout(12),
            httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    raw_timeout=8,
                    transport=transport,
                    follow_redirects=False,
                    strip_proxy=True,
                )
            ) as client,
        ):
            budget = TimeoutBudget(12.0)
            secret = await _source_secret(connections, "ext_ths")
            access, _refresh = _quantapi_configuration(secret)
            token, sensitive = await _quantapi_credentials(client, secret)
            if access:
                raw, _, _ = await bounded_response(
                    client,
                    "GET",
                    "https://quantapi.51ifind.com/ds_service_basic/api/v1/get_limit_policy",
                    headers={"access_token": token},
                    budget=budget,
                    policy=_EXTERNAL_NO_RETRY_POLICY,
                    provider="ext_ths",
                )
                policy = json.loads(raw)
                fields = {
                    "user_type",
                    "user_type_cn",
                    "qps_limit",
                    "request_data_limit",
                    "data_volume_limit",
                    "data_range_limit",
                }
                if (
                    not isinstance(policy, dict)
                    or set(policy) != fields
                    or any(
                        not isinstance(policy[key], str) or not policy[key]
                        for key in ("user_type", "user_type_cn")
                    )
                    or any(
                        not isinstance(policy[key], dict)
                        for key in fields - {"user_type", "user_type_cn"}
                    )
                    or _rows_reflect_credentials(policy, sensitive)
                ):
                    raise ProviderError("vendor_auth_failed")
    except (ProviderError, httpx.HTTPError, TimeoutError, ValueError) as exc:
        reason = (
            str(exc)
            if isinstance(exc, ProviderError)
            and str(exc) in {"blocked_config", "redirect_denied", "response_size_limit"}
            else "vendor_auth_failed"
        )
        log_provider_http_failure(
            log,
            "quantapi_authorization_failed",
            provider="ext_ths",
            exc=exc,
            started_at=started,
            reason=reason,
        )
        raise ProviderError(reason) from None
    log.info(
        "quantapi_authorization_verified", method="limit_policy" if access else "refresh_exchange"
    )
    return {
        "status": "authenticated",
        "data_permission_verified": False,
        "data_queries": 0,
        "token_rotated": False,
        "checked_at": datetime.now(UTC).isoformat(),
    }


async def cicc_request(
    client: httpx.AsyncClient, url: str, args: dict[str, Any], secret: str
) -> tuple[tuple[bytes, str, str], list[str]]:
    if urlsplit(url).scheme != "https":
        raise ProviderError("credential_transport_blocked")
    try:
        config = json.loads(secret)
        app_id, app_secret = config["app_id"], config["app_secret"]
        if (
            not isinstance(app_id, str)
            or not isinstance(app_secret, str)
            or not app_id
            or not app_secret
        ):
            raise ProviderError("blocked_config")
    except (ValueError, KeyError, TypeError):
        raise ProviderError("blocked_config") from None
    token_raw, _, _ = await bounded_response(
        client,
        "POST",
        "https://www.research.cicc.com/api/oauth2.0/accessToken",
        data={"grant_type": "client_credentials", "client_id": app_id, "client_secret": app_secret},
    )
    token_body = json.loads(token_raw)
    if not isinstance(token_body, dict) or not isinstance(token_body.get("data"), dict):
        raise ProviderError("vendor_auth_failed")
    if token_body.get("code") != 0:
        raise ProviderError("vendor_auth_failed")
    token = token_body.get("data", {}).get("accessToken")
    if not isinstance(token, str) or not token:
        raise ProviderError("vendor_auth_failed")
    body = json.dumps(args.get("body", {}))
    params = {"timestamp": str(int(time.time() * 1000))}
    signing = "\n".join(
        [
            "POST",
            "/llm/dianjing-agent/search/integration",
            "timestamp=" + params["timestamp"],
            hashlib.sha256(body.encode()).hexdigest(),
        ]
    )
    signature = hmac.new(app_secret.encode(), signing.encode(), hashlib.sha256).hexdigest()
    response = await bounded_response(
        client,
        "POST",
        url,
        params=params,
        content=body,
        headers={
            "Authorization": "Bearer " + token,
            "X-CICC-Signature": signature,
            "Content-Type": "application/json",
        },
    )
    return response, [app_secret, token]


async def fetch(
    query: BusinessQuery,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
) -> Result:
    source_id = query.source
    started = time.perf_counter()
    result = Result(provider_id=source_id)
    try:
        dataset = query.parameters.get("dataset", "catalog")
        if dataset == "catalog":
            result.rows = inventory_rows(source_id)
            result.status = "snapshot"
            result.limitations = ["目录信息不代表实时取数验证。"]
            return result
        if source_id == "ext_alphadesk":
            from .providers_alphadesk import fetch as local_fetch

            return await local_fetch(query, transport=transport)
        if source_id == "ext_golddata_intel":
            from .providers_intel import fetch as intel_fetch

            return await intel_fetch(query, transport=transport)
        if source_id == "ext_official_schedule":
            from .providers_event_sources import fetch as event_fetch

            return await event_fetch(query, transport=transport)
        if source_id not in EXTERNAL_SOURCES:
            raise ProviderError("external_source_required")
        args = arguments(query.parameters.get("arguments_json"))
        args, phase6_filter = public_request(source_id, dataset, args)
        endpoint_key = (source_id, dataset)
        stock_source = dataset in _STOCK_SOURCE_DATASETS.get(source_id, ())
        if stock_source:
            stock_source_request(args, query)
        if phase6_filter is not None and (
            query.as_of is not None or query.purpose == "backtest" or query.required_semantics
        ):
            raise ProviderError("phase6_historical_semantics_unsupported")
        if source_id == "ext_wgc" and dataset in WGC_DATASETS:
            if query.as_of is not None or query.purpose == "backtest" or query.required_semantics:
                log.warning("wgc_request_rejected", reason="historical_semantics_unsupported")
                raise ProviderError("wgc_historical_semantics_unsupported")
            if args:
                log.warning("wgc_request_rejected", reason="arguments_unsupported")
                raise ProviderError("wgc_arguments_unsupported")
        if (source_id, dataset) == ("ext_kapsarc", "production"):
            if query.as_of is not None or query.purpose == "backtest" or query.required_semantics:
                raise ProviderError("kapsarc_historical_semantics_unsupported")
            if args:
                raise ProviderError("kapsarc_arguments_unsupported")
        if (source_id, dataset) == ("ext_spdr", "gld"):
            if query.as_of is not None or query.purpose == "backtest" or query.required_semantics:
                log.warning("spdr_request_rejected", reason="historical_semantics_unsupported")
                raise ProviderError("spdr_historical_semantics_unsupported")
            if args:
                log.warning("spdr_request_rejected", reason="arguments_unsupported")
                raise ProviderError("spdr_arguments_unsupported")
        endpoint, url = endpoint_request(source_id, dataset, args)
        official_numeric_request(source_id, dataset, args)
        if (source_id, dataset) == ("ext_ths", "cmd_history_quotation"):
            args["body"] = _quantapi_history_body(args)
        if credential_transport_blocked(endpoint):
            raise ProviderError("credential_transport_blocked")
        limit = query.parameters.get("limit", MAX_ROWS)
        if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
            raise ProviderError("external_limit_invalid")
        reflected: list[str] = []
        metadata_raw = b""
        async with asyncio.timeout(DEADLINE):
            budget = TimeoutBudget(float(DEADLINE))
            async with httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=float(DEADLINE),
                    transport=transport,
                    follow_redirects=False,
                    strip_proxy=True,
                    headers={
                        "User-Agent": "Mozilla/5.0 ResearchWorkbench/1.0",
                        "Accept": "application/json,text/csv,application/xml,text/html",
                    },
                )
            ) as client:
                headers = dict(endpoint.get("headers", {}))
                if endpoint.get("specialAuth"):
                    secret, reflected = await credentials(client, source_id, connections)
                    (raw, content_type, encoding), exchanged = await cicc_request(
                        client, url, args, secret
                    )
                    reflected.extend(exchanged)
                else:
                    if endpoint.get("auth"):
                        secret, sensitive = await credentials(client, source_id, connections)
                        reflected.extend(sensitive)
                        auth = endpoint["auth"]
                        headers[auth["header"]] = auth.get("prefix", "") + secret
                    req_params: dict[str, Any] | None = None
                    if args.get("query"):
                        # Preserve fixed query parameters while applying explicit business filters.
                        combined: dict[str, Any] = dict(httpx.URL(url).params)
                        combined.update(args["query"])
                        req_params = combined
                    req_json = args.get("body", {}) if endpoint["method"] == "POST" else None
                    raw, content_type, encoding = await bounded_response(
                        client,
                        endpoint["method"],
                        url,
                        budget=budget,
                        provider=source_id,
                        headers=headers,
                        params=req_params,
                        json=req_json,
                    )
                if (source_id, dataset) == ("ext_kapsarc", "production"):
                    metadata_raw, _, _ = await bounded_response(
                        client,
                        "GET",
                        KAPSARC_METADATA_URL,
                        budget=budget,
                        provider=source_id,
                    )
        if any(value and value.encode() in raw for value in reflected):
            raise ProviderError("credential_reflection")
        if reflected:
            text = raw.decode(encoding, errors="replace")
            if "json" in content_type or text.lstrip().startswith(("{", "[")):
                try:
                    decoded = json.loads(text)
                except ValueError:
                    raise ProviderError("external_invalid_json") from None
                # Inspect envelope metadata and keys before selecting rows: a
                # JSON-escaped secret must never enter archived original bytes.
                if _rows_reflect_credentials(decoded, reflected):
                    raise ProviderError("credential_reflection")
        calendar_bounds = None
        if stock_source:
            business = stock_source_projection(source_id, dataset, raw, args)
        elif endpoint_key == STOCK_NEWS:
            projected = project_news(raw, phase6_filter)
            business = (projected, len(projected), True)
        elif endpoint_key == ECONOMIC_CALENDAR:
            projected, calendar_bounds = project_calendar(raw, phase6_filter)
            business = (projected, len(projected), True)
        elif endpoint_key == ("ext_nyfed", "rates"):
            projected = nyfed_projection(raw, args)
            business = (projected, len(projected), True)
        elif (source_id, dataset) == ("ext_kapsarc", "production"):
            projected = kapsarc_projection(raw, metadata_raw)
            business = (projected, len(projected), True)
        elif source_id == "ext_wgc" and dataset in WGC_DATASETS:
            projected = wgc_projection(raw, dataset)
            business = (projected, len(projected), True)
        elif source_id == "ext_wallstreetcn" and dataset in WSCN_DATASETS:
            business = wscn_projection(raw, dataset)
        else:
            business = (
                (spdr_projection(raw), 4, True)
                if (source_id, dataset) == ("ext_spdr", "gld")
                else external_business_envelope(source_id, dataset, raw)
            )
        if business is None:
            rows = response_rows(raw, content_type, encoding)
            rows, provider_total, complete_page = numeric_envelope(
                source_id, dataset, raw, rows, args
            )
        else:
            rows, provider_total, complete_page = business
        if _rows_reflect_credentials(rows, reflected):
            raise ProviderError("credential_reflection")
        result.rows = rows[:limit]
        result.status = (
            "partial"
            if len(rows) > limit or complete_page is False
            else "snapshot" if rows else "empty"
        )
        if (
            (source_id, dataset) == ("ext_ths", "cmd_history_quotation")
            and result.rows
            and all(
                value is None
                for row in result.rows
                for key, value in row.items()
                if key not in {"asset", "date"}
            )
        ):
            result.status = "partial"
            result.missing.append("history_values_missing")
        result.provider_total = provider_total
        result.pagination_complete = len(rows) <= limit and complete_page is True
        if complete_page is False:
            result.missing.append("remaining_provider_pages")
        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1
        result.source_url = url
        if (source_id, dataset) in OFFICIAL_NUMERIC:
            result.source_url = str(httpx.URL(url).copy_merge_params(args.get("query", {})))
        result.as_of = datetime.now(UTC).isoformat()
        result.fields = {
            key: {"type": "source", "unit": "provider_defined"}
            for row in result.rows
            for key in row
        }
        result.limitations = ["single_response_not_complete_history", "provider_native_fields"]
        if (source_id, dataset) == ("ext_spdr", "gld"):
            result.fields = spdr_fields()
            result.metadata = {
                "schema_version": SPDR_NUMERIC_CONTRACT,
                "provider_semantics_revision": SPDR_NUMERIC_CONTRACT,
                "upstream_id": "spdrgoldshares",
                "availability_basis": "first_observed",
                "revision_policy": "first_observed_not_historical_vintage",
                "historical_point_in_time": False,
                "formal_backtest_eligible": False,
                "units": dict(SPDR_METRIC_UNITS),
            }
        if stock_source:
            result.metadata = {
                "upstream_id": source_id.removeprefix("ext_"),
                "schema_version": "cn-stock-source-native-v1",
                "historical_point_in_time": False,
                "formal_backtest_eligible": False,
            }
            if complete_page is None:
                result.limitations.append("provider_coverage_unreported")
            if dataset in _EASTMONEY_STOCK_REPORTS or dataset == "stock-announcement-list":
                page = int(args["params"]["page"])
                result.metadata["page"] = page
                result.metadata["next_page"] = (
                    page + 1
                    if len(rows) <= limit and provider_total > page * 20 and page < 9999
                    else None
                )
                # A fully validated requested page is usable even when more pages exist.
                if len(rows) <= limit:
                    result.status = "snapshot" if rows else "empty"
                    result.missing = [
                        item for item in result.missing if item != "remaining_provider_pages"
                    ]
                    if result.metadata["next_page"] is not None:
                        result.limitations.append("remaining_provider_pages")
        if endpoint_key == STOCK_NEWS:
            result.status = "snapshot" if result.rows else "empty"
            result.metadata = {
                "schema_version": "golddata-stock-news-v1",
                "historical_point_in_time": False,
            }
            result.limitations = [
                "current_provider_snapshot",
                "keyword_association_only",
                "http_source",
            ]
        if calendar_bounds is not None:
            first, last = phase6_filter
            feed_first, feed_last = calendar_bounds
            inside = feed_first <= first <= last <= feed_last
            if not inside:
                result.status = "partial"
                result.missing.append("dates_outside_observed_feed")
            result.metadata = {
                "schema_version": "forexfactory-economic-calendar-v1",
                "observed_first_event_date": feed_first.isoformat(),
                "observed_last_event_date": feed_last.isoformat(),
                "historical_point_in_time": False,
            }
            result.limitations = [
                "current_week_feed",
                "market_coverage_not_exhaustive",
                "actual_values_unavailable",
            ]
        if source_id == "ext_wgc" and dataset in WGC_DATASETS:
            result.fields = wgc_fields()
            result.metadata = {
                "schema_version": WGC_NUMERIC_CONTRACT,
                "provider_semantics_revision": WGC_NUMERIC_CONTRACT,
                "upstream_id": "worldgoldcouncil",
                "availability_basis": "first_observed",
                "revision_policy": "first_observed_not_historical_vintage",
                "historical_point_in_time": False,
                "formal_backtest_eligible": False,
                "units": dict(WGC_UNITS),
                "projection_scope": "monthly_tonnes_four_regions",
            }
        if (source_id, dataset) in EXTERNAL_ENVELOPES and source_id != "ext_kapsarc":
            result.metadata["schema_version"] = EXTERNAL_ENVELOPE_CONTRACT
            if (source_id, dataset) == ("ext_danjuan", "history") or not result.rows:
                result.status = "partial"
                result.missing.append("no_observation_rows")
        if (source_id, dataset) in OFFICIAL_NUMERIC:
            result.metadata = {
                "schema_version": official_numeric_contract(source_id, dataset),
                "provider_semantics_revision": official_numeric_contract(source_id, dataset),
                "revision_policy": "first_observed_not_historical_vintage",
            }
            result.fields[
                (
                    "date"
                    if source_id == "ext_worldbank"
                    else "effectiveDate" if source_id == "ext_nyfed" else "record_date"
                )
            ] = {
                "type": "date",
                "unit": "year" if source_id == "ext_worldbank" else "date",
                "role": "reference_period_not_available_at",
            }
            numeric = (
                ("value",)
                if source_id == "ext_worldbank"
                else (
                    _CASH_FIELDS
                    if source_id == "ext_treasury"
                    else (
                        "percentRate",
                        "average30day",
                        "average90day",
                        "average180day",
                        "index",
                        "volumeInBillions",
                    )
                )
            )
            for field in numeric:
                if field in result.fields:
                    unit = (
                        "percent_per_year"
                        if source_id == "ext_worldbank"
                        else "USD_million" if source_id == "ext_treasury" else "provider_defined"
                    )
                    result.fields[field] = {"type": "number", "unit": unit}
            if source_id == "ext_nyfed":
                result.fields = nyfed_fields(result.rows)
                result.metadata = nyfed_metadata()
            if source_id == "ext_treasury":
                result.metadata["units"] = {field: "USD_million" for field in _CASH_FIELDS}
            missing_values = any(
                (
                    (not any(_number(row.get(field)) for field in numeric if field in row))
                    if source_id == "ext_treasury"
                    else any(
                        not _number(row[field])
                        for field in (
                            ("value",)
                            if source_id == "ext_worldbank"
                            else (
                                ("average30day", "average90day", "average180day", "index")
                                if row["type"] == "SOFRAI"
                                else ("percentRate", "volumeInBillions")
                            )
                        )
                    )
                )
                for row in result.rows
            )
            if missing_values:
                result.status = "partial"
                result.missing.append("numeric_values_missing")
        if (source_id, dataset) == ("ext_kapsarc", "production"):
            result.raw = [raw, metadata_raw]
            result.raw_bytes = len(raw) + len(metadata_raw)
            result.pages_fetched = 2
            result.fields = kapsarc_fields()
            result.metadata = {
                "schema_version": KAPSARC_NUMERIC_CONTRACT,
                "provider_semantics_revision": KAPSARC_NUMERIC_CONTRACT,
                "upstream_id": "bgs-via-kapsarc",
                "availability_basis": "first_observed",
                "revision_policy": "first_observed_not_historical_vintage",
                "historical_point_in_time": False,
                "formal_backtest_eligible": False,
                "units": dict(KAPSARC_UNITS),
                "independent_source": False,
                "projection_scope": "gold_mine_annual_kg_source_export",
                "field_dictionary_evidence": kapsarc_metadata(metadata_raw)[
                    "field_dictionary_evidence"
                ],
            }
            result.limitations = [
                "full_source_export_not_complete_global_country_year_coverage",
                "bgs_mirror_not_independent_source",
                "bgs_null_zero_estimated_symbols_lossy_no_kapsarc_footnotes",
                "metadata_modified_and_data_processed_not_observation_disclosure",
                "first_observed_not_historical_vintage",
            ]
        if len(rows) > limit:
            result.limitations.append("row_limit")
    except asyncio.CancelledError:
        log.info("external_source_cancelled", source=source_id)
        raise
    except (ProviderError, httpx.HTTPError, TimeoutError, ValueError, LookupError) as exc:
        reason = (
            str(exc)
            if isinstance(exc, ProviderError)
            else (
                "deadline"
                if isinstance(exc, TimeoutError)
                else "external_transport_or_schema_error"
            )
        )
        result.status = "failed"
        result.rows = []
        result.raw = []
        result.limitations = [reason]
        log.warning(
            "external_source_failed",
            provider=source_id,
            source=source_id,
            reason=reason,
            error_code=str(sanitize_http_error(exc)),
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            error_type=type(exc).__name__,
        )
    return result
