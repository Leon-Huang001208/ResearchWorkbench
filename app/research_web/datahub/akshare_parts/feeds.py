"""Direct HTTP feeds (fund flow guest, China macro, Sina income, Sina index) via provider_http."""

from __future__ import annotations

import json
import math
import re
import time
from calendar import monthrange
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from core.observability import get_logger

from ..contracts import BusinessQuery
from ..provider_http import (
    TimeoutBudget,
    log_provider_http_failure,
    sync_httpx_bytes_with_retry,
)
from ..providers import MAX_RESPONSE_BYTES, MAX_ROWS, ProviderError, cn_stock_identity
from ..providers_reference_evidence import (
    GDP_AMOUNT_FIELDS,
    GDP_GROWTH_FIELDS,
    enrich_sina_reference,
    gdp_reference_evidence,
    monthly_macro_reference,
    sina_reference_dictionary,
)
from .constants import (
    _AKSHARE_SYNC_RETRY_POLICY,
    CHINA_MACRO_CONTRACTS,
    CHINA_MACRO_SCHEMA,
    CHINA_MACRO_URL,
    FUND_FLOW_GUEST_URL,
    SINA_FINANCIAL_SCHEMA,
    SINA_FINANCIAL_URL,
    SINA_INDEX_DAILY_LIMIT,
    SINA_INDEX_DAILY_URL,
    _FeedNormalizer,
    _FinancialNormalizer,
    _MacroNormalizer,
)
from .normalizers import _normalize_activity, _normalize_bars
from .validation import (
    _date,
    _exchange_symbol,
    _iso_date,
    _macro_bounds,
    _native_json,
    _number,
    _sina_day,
    _slice_activity_frame,
    _validate_income_statement,
    validate_supported_query,
)

log = get_logger(__name__)


def _fund_flow_guest(
    query: BusinessQuery,
    *,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    datetime_cls: Any = datetime,
):
    """Same Eastmoney upstream, single bounded response; never historical coverage."""
    from pandas import DataFrame

    if query.purpose == "backtest" or query.as_of is not None:
        raise ProviderError("data_not_equivalent")
    identity = cn_stock_identity(query.parameters["asset"])
    code, exchange = identity.split(".")
    if exchange not in {"SH", "SZ"}:
        raise ProviderError("data_not_equivalent")
    market = 1 if exchange == "SH" else 0
    params = {
        "secid": f"{market}.{code}",
        "klt": "101",
        "lmt": "30",
        "fields1": "f1,f2,f3,f7",
        "fields2": ",".join(f"f{index}" for index in range(51, 66)),
        "ut": "b2884a393a59ad64002292a3e90d46a5",
    }
    started = time.perf_counter()
    try:
        try:
            raw, _headers, _encoding = sync_httpx_bytes_with_retry(
                "GET",
                FUND_FLOW_GUEST_URL,
                params=params,
                policy=_AKSHARE_SYNC_RETRY_POLICY,
                budget=TimeoutBudget(8.0),
                timeout=4.0,
                strip_proxy=True,
                max_bytes=max_response_bytes,
                provider="akshare_fund_flow_guest",
            )
        except ProviderError as exc:
            if str(exc) == "response_size_limit":
                log_provider_http_failure(
                    log,
                    "datahub_fund_flow_guest_response_limit",
                    provider="akshare",
                    exc=exc,
                    started_at=started,
                )
                raise ProviderError("vendor_schema_invalid") from None
            log_provider_http_failure(
                log,
                "datahub_fund_flow_guest_unreachable",
                provider="akshare",
                exc=exc,
                started_at=started,
            )
            raise ProviderError("vendor_unreachable") from None
        payload = json.loads(raw)
        data = payload["data"]
        if (
            type(payload.get("rc")) is not int
            or payload["rc"] != 0
            or data.get("code") != code
            or type(data.get("market")) is not int
            or data["market"] != market
        ):
            raise ValueError("identity_mismatch")
        lines = data["klines"]
        if not isinstance(lines, list) or not lines or len(lines) > MAX_ROWS:
            raise ValueError("invalid_lines")
        rows = []
        previous = None
        # Verified against the live endpoint (2026-11-27): each kline carries
        # 15 comma-separated values in the vendor's documented order
        # (date + f51..f65). Values are reordered by name, never positionally
        # mislabelled when the upstream stops sending the two trailing fields.
        names = (
            "日期",
            "主力净流入-净额",
            "小单净流入-净额",
            "中单净流入-净额",
            "大单净流入-净额",
            "超大单净流入-净额",
            "主力净流入-净占比",
            "小单净流入-净占比",
            "中单净流入-净占比",
            "大单净流入-净占比",
            "超大单净流入-净占比",
            "收盘价",
            "涨跌幅",
            "-",
            "-",
        )
        for line in lines:
            parts = line.split(",") if isinstance(line, str) else []
            if len(parts) != 15:
                raise ValueError("invalid_line")
            day = date.fromisoformat(parts[0])
            if (
                day.isoformat() != parts[0]
                or day > datetime_cls.now(UTC).date()
                or previous is not None
                and day <= previous
            ):
                raise ValueError("invalid_day")
            values = [float(value) for value in parts[1:]]
            if any(not math.isfinite(value) for value in values):
                raise ValueError("invalid_numeric")
            rows.append(dict(zip(names, [parts[0], *values], strict=True)))
            previous = day
        normalizer = _FeedNormalizer(
            _normalize_activity,
            "eastmoney",
            (
                {"upstream": "eastmoney", "endpoint": "akshare_sdk", "status": "failed"},
                {"upstream": "eastmoney", "endpoint": "webguest", "status": "snapshot"},
            ),
            raw=bytes(raw),
            source_url=str(httpx.URL(FUND_FLOW_GUEST_URL).copy_merge_params(params)),
            limited_history=True,
            provider_total=len(rows),
        )
        log.info("datahub_fund_flow_guest_received", rows=len(rows))
        return _slice_activity_frame(DataFrame(rows), query), normalizer
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        log_provider_http_failure(
            log,
            "datahub_fund_flow_guest_invalid",
            provider="akshare",
            exc=exc,
            started_at=started,
        )
        raise ProviderError("vendor_schema_invalid") from None
    except httpx.HTTPError as exc:
        log_provider_http_failure(
            log,
            "datahub_fund_flow_guest_unreachable",
            provider="akshare",
            exc=exc,
            started_at=started,
        )
        raise ProviderError("vendor_unreachable") from None


def china_macro_projection(
    raw: bytes,
    query: BusinessQuery,
    *,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    datetime_cls: Any = datetime,
):
    """Reparse one bounded source original and derive its exact native rows."""
    validate_supported_query(query)
    if query.capability != "factor_macro":
        raise ProviderError("data_not_equivalent")
    try:
        payload = _native_json(raw, max_response_bytes=max_response_bytes)
        series = query.parameters["series"]
        columns = CHINA_MACRO_CONTRACTS[series][1]
        if (
            payload.get("success") is not True
            or type(payload.get("code")) is not int
            or payload["code"] != 0
        ):
            raise ValueError("vendor_rejected")
        envelope = payload["result"]
        observations = envelope["data"]
        pages = envelope["pages"]
        count = envelope["count"]
        if (
            type(pages) is not int
            or type(count) is not int
            or count < 0
            or pages != max(1, (count + 1999) // 2000)
            or not isinstance(observations, list)
            or len(observations) != min(count, 2000)
        ):
            raise ValueError("pagination_invalid")
        start, end = _macro_bounds(query)
        rows = []
        previous = None
        numeric = set(columns.split(",")) - {"TIME", "REPORT_DATE"}
        for original in observations:
            if not isinstance(original, dict) or set(original) != set(columns.split(",")):
                raise ValueError("columns_mismatch")
            stamp = datetime.strptime(original["REPORT_DATE"], "%Y-%m-%d %H:%M:%S")
            pattern = (
                r"(\d{4})年第1(?:-([234]))?季度" if series == "gdp" else r"(\d{4})年(\d{2})月份"
            )
            match = re.fullmatch(pattern, original["TIME"])
            if match is None:
                raise ValueError("reference_period_invalid")
            year = int(match[1])
            position = int(match[2] or 1)
            month = position * 3 if series == "gdp" else position
            day = date(year, month, monthrange(year, month)[1])
            if (
                day > datetime_cls.now(UTC).date()
                or stamp.strftime("%Y-%m-%d %H:%M:%S") != original["REPORT_DATE"]
                or stamp != datetime(year, month, 1)
                or previous is not None
                and day >= previous
            ):
                raise ValueError("reference_label_mismatch")
            for field in numeric:
                value = original[field]
                if value is not None and (
                    type(value) not in {int, float} or not math.isfinite(value)
                ):
                    raise ValueError("numeric_invalid")
            if start <= day <= end:
                rows.append(
                    {
                        **original,
                        "series": series,
                        "date": day.isoformat(),
                        "reference_period": (
                            f"{year}-Q{position}" if series == "gdp" else f"{year}-{month:02d}"
                        ),
                        "aggregation": "year_to_date" if series == "gdp" else "period",
                    }
                )
            previous = day
        return rows, count, pages == 1
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        log.warning("datahub_china_macro_projection_invalid")
        raise ProviderError("vendor_schema_invalid") from None


def china_macro_source_url(query: BusinessQuery) -> str:
    series = query.parameters["series"]
    report, columns = CHINA_MACRO_CONTRACTS[series]
    params = {
        "columns": columns,
        "pageNumber": "1",
        "pageSize": "2000",
        "sortColumns": "REPORT_DATE",
        "sortTypes": "-1",
        "source": "WEB",
        "client": "WEB",
        "reportName": report,
        "p": "1",
        "pageNo": "1",
        "pageNum": "1",
    }
    return str(httpx.URL(CHINA_MACRO_URL).copy_merge_params(params))


def _china_macro(
    query: BusinessQuery,
    *,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    datetime_cls: Any = datetime,
):
    """Closed SDK-equivalent requests retain the envelope the SDK discards."""
    from pandas import DataFrame

    series = query.parameters["series"]
    started = time.perf_counter()
    try:
        try:
            raw, _headers, _encoding = sync_httpx_bytes_with_retry(
                "GET",
                china_macro_source_url(query),
                policy=_AKSHARE_SYNC_RETRY_POLICY,
                budget=TimeoutBudget(8.0),
                timeout=4.0,
                strip_proxy=True,
                max_bytes=max_response_bytes,
                provider="akshare_china_macro",
            )
        except ProviderError as exc:
            if str(exc) == "response_size_limit":
                raise ValueError("response_limit") from None
            log_provider_http_failure(
                log,
                "datahub_china_macro_unreachable",
                provider="akshare",
                exc=exc,
                started_at=started,
                series=series,
            )
            raise ProviderError("vendor_unreachable") from None
        rows, count, pages_complete = china_macro_projection(
            bytes(raw),
            query,
            max_response_bytes=max_response_bytes,
            datetime_cls=datetime_cls,
        )
        normalizer = _MacroNormalizer(
            bytes(raw),
            china_macro_source_url(query),
            count,
            pages_complete,
            series,
        )
        log.info(
            "datahub_china_macro_received",
            series=series,
            rows=len(rows),
            provider_rows=count,
        )
        return DataFrame(rows), normalizer
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        log_provider_http_failure(
            log,
            "datahub_china_macro_invalid",
            provider="akshare",
            exc=exc,
            started_at=started,
            series=series,
        )
        raise ProviderError("vendor_schema_invalid") from None
    except httpx.HTTPError as exc:
        log_provider_http_failure(
            log,
            "datahub_china_macro_unreachable",
            provider="akshare",
            exc=exc,
            started_at=started,
            series=series,
        )
        raise ProviderError("vendor_unreachable") from None


def _sina_income_missing(rows, query: BusinessQuery):
    requested = query.parameters.get("periods", [])
    missing = []
    if (
        len(rows) < requested
        if type(requested) is int
        else bool(set(requested) - {row["report_period"] for row in rows})
    ):
        missing.append("requested_report_periods_missing")
    if any(row["publication_precision"] != "date" for row in rows):
        missing.append("publication_date_missing")
    if any(not any(item["item_value"] is not None for item in row["data"]) for row in rows):
        missing.append("financial_numeric_values_missing")
    return tuple(missing)


def sina_income_projection(
    raw: bytes,
    query: BusinessQuery,
    *,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    datetime_cls: Any = datetime,
):
    """Retain source report items, date precision and bounded period coverage."""
    _validate_income_statement(query)
    if query.capability != "financials" or query.parameters.get("statements") != [
        "income_statement"
    ]:
        raise ProviderError("data_not_equivalent")
    try:
        payload = _native_json(raw, max_response_bytes=max_response_bytes)
        result = payload["result"]
        if type(result["status"]["code"]) is not int or result["status"]["code"] != 0:
            raise ValueError("invalid_status")
        data = result["data"]
        count = data["report_count"]
        if not isinstance(count, str) or re.fullmatch(r"[0-9]+", count) is None:
            raise ValueError("invalid_count")
        total = int(count)
        dates, reports = data["report_date"], data["report_list"]
        if (
            not isinstance(dates, list)
            or not 1 <= len(dates) <= 8
            or not isinstance(reports, dict)
            or total < len(dates)
        ):
            raise ValueError("invalid_reports")
        rows, periods = [], []
        for entry in dates:
            key = entry["date_value"]
            period = _sina_day(key, datetime_cls=datetime_cls)
            if (period.month, period.day) not in {(3, 31), (6, 30), (9, 30), (12, 31)}:
                raise ValueError("invalid_period")
            if type(entry["date_type"]) is not int or entry["date_type"] != period.month // 3:
                raise ValueError("period_type_conflict")
            if key in periods:
                raise ValueError("duplicate_period")
            periods.append(key)
            report = reports[key]
            if report["rType"] != "合并期末" or report["rCurrency"] != "CNY":
                raise ValueError("report_identity_conflict")
            publication = report.get("publish_date")
            publication_day = (
                _sina_day(publication, datetime_cls=datetime_cls)
                if publication not in (None, "")
                else None
            )
            if publication_day is not None and publication_day < period:
                raise ValueError("publication_period_conflict")
            if (
                publication_day is not None
                and publication_day > datetime_cls.now(ZoneInfo("Asia/Shanghai")).date()
            ):
                raise ValueError("future_publication")
            updated = report["update_time"]
            if type(updated) is not int or not 0 < updated <= int(time.time()):
                raise ValueError("invalid_supplier_update")
            items = report["data"]
            if not isinstance(items, list) or not items or len(items) > MAX_ROWS:
                raise ValueError("invalid_items")
            seen = set()
            for item in items:
                field = item["item_field"]
                if (
                    not isinstance(field, str)
                    or not field
                    or field in seen
                    or not isinstance(item["item_title"], str)
                    or not item["item_title"]
                    or item["item_source"] != "lrb"
                ):
                    raise ValueError("invalid_item_identity")
                seen.add(field)
                value = item["item_value"]
                if value is not None and (
                    isinstance(value, bool)
                    or not isinstance(value, (str, int, float))
                    or isinstance(value, str)
                    and re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value) is None
                    or not math.isfinite(float(value))
                ):
                    raise ValueError("invalid_item_value")
            rows.append(
                enrich_sina_reference(
                    {
                        **report,
                        "asset": query.parameters["asset"],
                        "report_period": period.isoformat(),
                        "report_date": entry,
                        "publication_date": (
                            publication_day.isoformat() if publication_day else None
                        ),
                        "publication_precision": "date" if publication_day else "unknown",
                        "supplier_update_time": updated,
                    }
                )
            )
        if set(periods) != set(reports):
            raise ValueError("period_report_conflict")
        requested = query.parameters.get("periods", [])
        if type(requested) is int:
            rows = sorted(rows, key=lambda row: row["report_period"], reverse=True)[:requested]
        elif requested:
            rows = [row for row in rows if row["report_period"] in requested]
        return rows, total, _sina_income_missing(rows, query)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
        log.warning("datahub_sina_financial_projection_invalid")
        raise ProviderError("vendor_schema_invalid") from None


def sina_income_metadata():
    """Static source dictionary and first-observation contract, excluding clock time."""
    return {
        "schema_version": SINA_FINANCIAL_SCHEMA,
        "provider_semantics_revision": SINA_FINANCIAL_SCHEMA,
        "upstream_id": "sina",
        "transport": "direct_http_in_public_worker",
        "availability_basis": "first_observed",
        "historical_point_in_time": False,
        "formal_backtest_eligible": False,
        "reporting_basis": "unknown",
        "revision_policy": "first_observed_not_historical_vintage",
        "field_dictionary_evidence": {
            "schema_version": SINA_FINANCIAL_SCHEMA,
            "endpoint": SINA_FINANCIAL_URL,
            "statement": "lrb",
            "unit_status": "unverified",
            "currency_field": "rCurrency",
            "publication_field": "publish_date",
            "publication_precision": "date",
            "supplier_update_field": "update_time",
            "reference_evidence": sina_reference_dictionary(),
        },
    }


def sina_income_fields(rows):
    return {
        field: {
            "unit": None,
            "currency": None,
            "semantic": (
                "reference_evidence_metadata"
                if field in {"reference_evidence", "scoped_date_evidence", "publication_date_role"}
                else "provider_native"
            ),
        }
        for row in rows
        for field in row
    }


def china_macro_metadata(series):
    """Static native dictionary: reference periods never establish publication time."""
    return {
        "schema_version": CHINA_MACRO_SCHEMA,
        "provider_semantics_revision": CHINA_MACRO_SCHEMA,
        "upstream_id": "eastmoney",
        "availability_basis": "first_observed",
        "formal_backtest_eligible": False,
        "historical_point_in_time": False,
        "revision_policy": "first_observed_not_historical_vintage",
        "field_dictionary_evidence": {
            "schema_version": CHINA_MACRO_SCHEMA,
            "endpoint": CHINA_MACRO_URL,
            "report_name": CHINA_MACRO_CONTRACTS[series][0],
            "columns": CHINA_MACRO_CONTRACTS[series][1].split(","),
            "reference_period_field": "TIME",
            "reference_label_field": "REPORT_DATE",
            "publication_time": "unavailable",
            "aggregation": "year_to_date" if series == "gdp" else "period",
            "cross_source_equivalence": "unverified",
            "reference_evidence": (
                gdp_reference_evidence() if series == "gdp" else monthly_macro_reference(series)
            ),
        },
    }


def china_macro_fields(rows, series):
    fields = dict.fromkeys(field for row in rows for field in row)
    reference_fields = {} if series == "gdp" else monthly_macro_reference(series)["field_mapping"]
    for field in fields:
        semantic = "provider_native"
        if field.endswith("_SAME"):
            semantic = (
                "year_to_date_year_over_year_change" if series == "gdp" else "year_over_year_change"
            )
        elif field.endswith("_SEQUENTIAL"):
            semantic = "month_over_month_change"
        elif series == "cpi" and field.endswith("_ACCUMULATE"):
            semantic = "year_to_date_index_level"
        elif field.endswith("_INDEX") or series == "cpi" and field.endswith("_BASE"):
            semantic = "index_level"
        elif series == "gdp" and field.endswith("_BASE"):
            semantic = "year_to_date_amount"
        elif field in {"REPORT_DATE", "TIME"}:
            semantic = "vendor_reference_label_not_publication"
        elif field == "date":
            semantic = "derived_reference_period_end"
        if series == "m2" and field in {"BASIC_CURRENCY", "CURRENCY", "FREE_CASH"}:
            semantic = "month_end_stock"
        unit = (
            "CNY_100million"
            if series == "m2"
            and field in {"BASIC_CURRENCY", "CURRENCY", "FREE_CASH"}
            or series == "gdp"
            and field in GDP_AMOUNT_FIELDS
            else "percent" if series == "gdp" and field in GDP_GROWTH_FIELDS else None
        )
        if series != "gdp":
            unit = reference_fields.get(field, {}).get("unit")
        fields[field] = {
            "unit": unit,
            "currency": "CNY" if unit == "CNY_100million" else None,
            "semantic": semantic,
            **(
                {
                    "price_basis": (
                        "current_prices" if field in GDP_AMOUNT_FIELDS else "comparable_prices"
                    )
                }
                if series == "gdp" and field in (*GDP_AMOUNT_FIELDS, *GDP_GROWTH_FIELDS)
                else {}
            ),
        }
    return fields


def sina_income_source_url(query: BusinessQuery) -> str:
    params = {
        "paperCode": _exchange_symbol(query.parameters["asset"]),
        "source": "lrb",
        "type": "0",
        "page": "1",
        "num": "8",
    }
    return str(httpx.URL(SINA_FINANCIAL_URL).copy_merge_params(params))


def _sina_income_statement(
    query: BusinessQuery,
    *,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    datetime_cls: Any = datetime,
):
    """One reviewed eight-period capture inside the existing public worker."""
    from pandas import DataFrame

    started = time.perf_counter()
    try:
        try:
            raw, _headers, _encoding = sync_httpx_bytes_with_retry(
                "GET",
                sina_income_source_url(query),
                policy=_AKSHARE_SYNC_RETRY_POLICY,
                budget=TimeoutBudget(8.0),
                timeout=4.0,
                strip_proxy=True,
                max_bytes=max_response_bytes,
                provider="akshare_sina_financial",
            )
        except ProviderError as exc:
            if str(exc) == "response_size_limit":
                log_provider_http_failure(
                    log,
                    "datahub_sina_financial_response_limit",
                    provider="akshare",
                    exc=exc,
                    started_at=started,
                )
                raise ProviderError("vendor_schema_invalid") from None
            log_provider_http_failure(
                log,
                "datahub_sina_financial_unreachable",
                provider="akshare",
                exc=exc,
                started_at=started,
            )
            raise ProviderError("vendor_unreachable") from None
        rows, total, _missing = sina_income_projection(
            bytes(raw),
            query,
            max_response_bytes=max_response_bytes,
            datetime_cls=datetime_cls,
        )
        periods = _native_json(bytes(raw), max_response_bytes=max_response_bytes)["result"]["data"][
            "report_list"
        ]
        normalizer = _FinancialNormalizer(
            bytes(raw),
            sina_income_source_url(query),
            total,
            tuple(_sina_day(key, datetime_cls=datetime_cls).isoformat() for key in periods),
        )
        log.info("datahub_sina_financial_received", rows=len(rows), captured=len(periods))
        return DataFrame(rows), normalizer
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        log_provider_http_failure(
            log,
            "datahub_sina_financial_invalid",
            provider="akshare",
            exc=exc,
            started_at=started,
        )
        raise ProviderError("vendor_schema_invalid") from None
    except httpx.HTTPError as exc:
        log_provider_http_failure(
            log,
            "datahub_sina_financial_unreachable",
            provider="akshare",
            exc=exc,
            started_at=started,
        )
        raise ProviderError("vendor_unreachable") from None


def _sina_index_daily(
    symbol: str,
    start_date: str,
    end_date: str,
    *,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    datetime_cls: Any = datetime,
):
    """Keep the recent public feed separate from full-history SDK responses."""
    from pandas import DataFrame

    start, end = _iso_date(start_date), _iso_date(end_date)
    if (
        not start
        or not end
        or end >= datetime_cls.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        or not re.fullmatch(r"sh(?:000[0-9]{3}|93[0-9]{4})|sz399[0-9]{3}", symbol)
    ):
        return None
    started = time.perf_counter()
    try:
        raw, _headers, _encoding = sync_httpx_bytes_with_retry(
            "GET",
            SINA_INDEX_DAILY_URL,
            params={"symbol": symbol, "scale": 240, "ma": "no", "datalen": SINA_INDEX_DAILY_LIMIT},
            policy=_AKSHARE_SYNC_RETRY_POLICY,
            budget=TimeoutBudget(6.0),
            timeout=3.0,
            strip_proxy=True,
            max_bytes=max_response_bytes,
            provider="akshare_sina_index_daily",
        )
        payload = json.loads(raw)
        if not isinstance(payload, list) or not 0 < len(payload) <= SINA_INDEX_DAILY_LIMIT:
            raise ProviderError("vendor_schema_invalid")
        rows: list[dict[str, Any]] = []
        for item in payload:
            day = _date(item.get("day"))
            if day is None or (rows and day <= str(rows[-1]["date"])):
                raise ProviderError("vendor_schema_invalid")
            raw_prices = {key: _number(item.get(key)) for key in ("open", "close", "high", "low")}
            if any(value is None or value <= 0 for value in raw_prices.values()):
                raise ProviderError("vendor_schema_invalid")
            prices = {key: float(value) for key, value in raw_prices.items() if value is not None}
            if (
                not prices["low"]
                <= min(prices["open"], prices["close"])
                <= max(prices["open"], prices["close"])
                <= prices["high"]
            ):
                raise ProviderError("vendor_schema_invalid")
            rows.append({"date": day, **prices, "volume": _number(item.get("volume"))})
        if str(rows[0]["date"]) > start or str(rows[-1]["date"]) < end:
            log.info("datahub_sina_index_range_not_covered")
            return None
        return DataFrame(
            [row for row in rows if start <= str(row["date"]) <= end]
        ), _FeedNormalizer(
            _normalize_bars,
            "sina",
            ({"upstream": "sina", "endpoint": "direct_daily", "status": "complete"},),
            raw=bytes(raw),
            source_url=SINA_INDEX_DAILY_URL,
        )
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, ProviderError) as exc:
        log_provider_http_failure(
            log,
            "datahub_sina_index_daily_failed",
            provider="akshare",
            exc=exc,
            started_at=started,
            symbol=symbol,
        )
        return None
