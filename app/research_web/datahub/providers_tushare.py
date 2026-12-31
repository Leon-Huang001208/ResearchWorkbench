"""Pure-HTTP Tushare Pro DataHub provider (no third-party tushare SDK required)."""

from __future__ import annotations

import json
import re
import time
from datetime import UTC, date, datetime
from typing import Any

import httpx

from core.observability import get_logger

from .contracts import BusinessQuery
from .provider_http import (
    RetryPolicy,
    TimeoutBudget,
    async_stream_bytes_with_retry,
    build_httpx_client_kwargs,
    log_provider_http_failure,
)
from .providers import (
    DEADLINE,
    MAX_RESPONSE_BYTES,
    MAX_ROWS,
    ProviderError,
    Result,
    cn_stock_identity,
    numeric,
    valid_date,
)

log = get_logger(__name__)

TUSHARE_API_URL = "https://api.tushare.pro"
SEMANTICS_REVISION = "tushare-http-v1"
_MAX_DAYS = 1464
_VALID_MARKETS = frozenset({"CN", "A股", "沪深A股"})
_SUPPORTED_FINANCIAL_STATEMENTS = frozenset({"profitability", "indicators", "fina_indicator"})


def _normalize_ts_code(value: object) -> str:
    return cn_stock_identity(value, allow_bj=True)


def _format_ts_date(iso_day: str) -> str:
    return iso_day.replace("-", "")


def _parse_ts_date(raw: object) -> str | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if re.fullmatch(r"[0-9]{8}", text):
        candidate = f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        candidate = text
    else:
        return None
    try:
        date.fromisoformat(candidate)
    except ValueError:
        return None
    return candidate


def _validate_date_bounds(parameters: dict[str, Any]) -> tuple[str, str]:
    try:
        start = date.fromisoformat(valid_date(parameters["start_date"]))
        end = date.fromisoformat(valid_date(parameters["end_date"]))
    except (KeyError, ValueError, TypeError):
        raise ProviderError("invalid_date_range") from None
    if start > end or (end - start).days > _MAX_DAYS:
        raise ProviderError("invalid_date_range")
    return start.isoformat(), end.isoformat()


def validate_supported_query(query: BusinessQuery) -> None:
    """Validate whether a BusinessQuery falls within the reviewed Tushare HTTP boundary."""
    params = query.parameters
    if query.capability == "search_assets":
        if params.get("asset_type", "stock") != "stock":
            raise ProviderError("data_not_equivalent")
        if params.get("market", "CN") not in _VALID_MARKETS:
            raise ProviderError("data_not_equivalent")
        text = params.get("query", "")
        if not isinstance(text, str) or len(text) > 128:
            raise ProviderError("invalid_asset")
        return
    if query.capability == "trading_calendar":
        if params.get("market", "CN") not in _VALID_MARKETS:
            raise ProviderError("data_not_equivalent")
        _validate_date_bounds(params)
        return
    if query.capability == "market_bars":
        if query.as_of is not None or query.purpose == "backtest":
            raise ProviderError("data_not_equivalent")
        _normalize_ts_code(params.get("asset"))
        if params.get("asset_type", "stock") != "stock":
            raise ProviderError("data_not_equivalent")
        if params.get("adjustment", "none") != "none":
            raise ProviderError("invalid_adjustment")
        if params.get("frequency", "daily") not in {"daily", "day", "1d"}:
            raise ProviderError("invalid_frequency")
        _validate_date_bounds(params)
        return
    if query.capability == "financials":
        if query.as_of is not None or query.purpose == "backtest":
            raise ProviderError("data_not_equivalent")
        _normalize_ts_code(params.get("asset"))
        statements = params.get("statements")
        if statements is not None and (
            not isinstance(statements, list)
            or any(
                not isinstance(s, str) or s not in _SUPPORTED_FINANCIAL_STATEMENTS
                for s in statements
            )
        ):
            raise ProviderError("data_not_equivalent")
        periods = params.get("periods")
        if periods is not None:
            if isinstance(periods, bool):
                raise ProviderError("invalid_date_range")
            if isinstance(periods, int):
                if periods < 1 or periods > 20:
                    raise ProviderError("invalid_date_range")
            elif isinstance(periods, list):
                if len(periods) > 20:
                    raise ProviderError("invalid_date_range")
                for period in periods:
                    valid_date(period)
            else:
                raise ProviderError("invalid_date_range")
        return
    raise ProviderError("data_operation_unsupported")


def _tushare_status_error(status_code: int) -> str:
    if status_code in {401, 403}:
        return "vendor_auth_failed"
    if status_code == 429:
        return "vendor_rate_limited"
    return "vendor_unreachable"


async def _post_tushare(
    *,
    api_name: str,
    token: str,
    params: dict[str, Any],
    fields: str,
    transport=None,
    timeout: float = DEADLINE,
    max_items: int | None = MAX_ROWS,
) -> tuple[list[dict[str, Any]], bytes]:
    body = {
        "api_name": api_name,
        "token": token,
        "params": params,
        "fields": fields,
    }
    started = time.perf_counter()
    budget = TimeoutBudget(float(timeout))
    try:
        async with httpx.AsyncClient(
            **build_httpx_client_kwargs(
                timeout=float(timeout),
                transport=transport,
                follow_redirects=False,
                strip_proxy=True,
            )
        ) as client:
            try:
                raw, _headers, _encoding = await async_stream_bytes_with_retry(
                    client,
                    "POST",
                    TUSHARE_API_URL,
                    json_body=body,
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    policy=RetryPolicy(max_attempts=2, base_delay=0.05, max_delay=0.2),
                    budget=budget,
                    per_attempt_cap=float(timeout),
                    max_bytes=MAX_RESPONSE_BYTES,
                    status_error_mapper=_tushare_status_error,
                    provider="tushare",
                )
            except ProviderError as exc:
                code = str(exc)
                if code in {"response_size_limit", "invalid_content_length"}:
                    raise ProviderError("vendor_schema_invalid") from None
                if code in {"provider_timeout", "deadline"}:
                    log_provider_http_failure(
                        log,
                        "datahub_tushare_timeout",
                        provider="tushare",
                        exc=exc,
                        started_at=started,
                        api_name=api_name,
                    )
                    raise ProviderError("deadline") from None
                if code == "redirect_denied":
                    raise ProviderError("vendor_unreachable") from None
                if code in {"vendor_auth_failed", "vendor_rate_limited", "vendor_unreachable"}:
                    raise
                log_provider_http_failure(
                    log,
                    "datahub_tushare_http_error",
                    provider="tushare",
                    exc=exc,
                    started_at=started,
                    api_name=api_name,
                )
                raise ProviderError("vendor_unreachable") from None
    except ProviderError:
        raise
    except httpx.TimeoutException as exc:
        log_provider_http_failure(
            log,
            "datahub_tushare_timeout",
            provider="tushare",
            exc=exc,
            started_at=started,
            api_name=api_name,
        )
        raise ProviderError("deadline") from exc
    except httpx.HTTPError as exc:
        log_provider_http_failure(
            log,
            "datahub_tushare_http_error",
            provider="tushare",
            exc=exc,
            started_at=started,
            api_name=api_name,
        )
        raise ProviderError("vendor_unreachable") from exc

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderError("vendor_schema_invalid") from exc
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    code = payload.get("code")
    if isinstance(code, bool) or code not in {0, "0"}:
        if not isinstance(code, bool) and code in {40101, "40101"}:
            raise ProviderError("vendor_auth_failed")
        if not isinstance(code, bool) and code in {40203, "40203"}:
            raise ProviderError("vendor_permission_denied")
        if not isinstance(code, bool) and code in {40204, "40204", 429, "429"}:
            raise ProviderError("vendor_rate_limited")
        log.warning("datahub_tushare_api_error", api_name=api_name, code=str(code))
        raise ProviderError("provider_error")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise ProviderError("vendor_schema_invalid")
    col_names = data.get("fields")
    items = data.get("items")
    if not isinstance(col_names, list) or not isinstance(items, list):
        raise ProviderError("vendor_schema_invalid")
    selected_items = items if max_items is None else items[:max_items]
    records: list[dict[str, Any]] = []
    for row in selected_items:
        if not isinstance(row, list) or len(row) != len(col_names):
            continue
        records.append(dict(zip(col_names, row, strict=False)))
    return records, raw


async def fetch(
    query: BusinessQuery,
    *,
    token: str | None = None,
    transport=None,
) -> Result:
    """Execute a validated Tushare Pro HTTP query."""
    validate_supported_query(query)
    clean_token = (token or "").strip()
    if not clean_token:
        return Result(
            source_url=TUSHARE_API_URL,
            provider_id="tushare",
            status="failed",
            limitations=["blocked_config"],
            as_of=datetime.now(UTC).isoformat(),
        )

    result = Result(
        source_url=TUSHARE_API_URL,
        provider_id="tushare",
        as_of=datetime.now(UTC).isoformat(),
    )
    params = query.parameters

    try:
        if query.capability == "search_assets":
            # Fetch full stock_basic list (A-shares > 5,000) before applying local filter.
            records, raw = await _post_tushare(
                api_name="stock_basic",
                token=clean_token,
                params={"list_status": "L"},
                fields="ts_code,symbol,name,area,industry,market,exchange,list_date",
                transport=transport,
                max_items=None,
            )
            needle = str(params.get("query") or "").strip().lower()
            rows: list[dict[str, Any]] = []
            for item in records:
                ts_code = str(item.get("ts_code") or "").strip()
                symbol = str(item.get("symbol") or "").strip()
                name = str(item.get("name") or "").strip()
                if needle and (
                    needle not in ts_code.lower()
                    and needle not in symbol.lower()
                    and needle not in name.lower()
                ):
                    continue
                rows.append(
                    {
                        "asset": ts_code,
                        "code": symbol,
                        "name": name,
                        "market": str(item.get("market") or "CN"),
                        "exchange": str(item.get("exchange") or ""),
                        "industry": str(item.get("industry") or ""),
                        "area": str(item.get("area") or ""),
                        "list_date": _parse_ts_date(item.get("list_date")),
                    }
                )
                if len(rows) >= MAX_ROWS:
                    break
            result.rows = rows
            result.raw = [raw]
            result.raw_bytes = len(raw)
            result.pages_fetched = 1
            result.pagination_complete = True
            result.status = "complete" if rows else "empty"
            return result

        if query.capability == "trading_calendar":
            start_iso, end_iso = _validate_date_bounds(params)
            records, raw = await _post_tushare(
                api_name="trade_cal",
                token=clean_token,
                params={
                    "exchange": "SSE",
                    "start_date": _format_ts_date(start_iso),
                    "end_date": _format_ts_date(end_iso),
                },
                fields="exchange,cal_date,is_open",
                transport=transport,
            )
            rows = []
            for item in records:
                iso = _parse_ts_date(item.get("cal_date"))
                if not iso or iso < start_iso or iso > end_iso:
                    continue
                rows.append(
                    {
                        "date": iso,
                        "is_open": str(item.get("is_open") or "0") == "1",
                        "market": "CN",
                        "exchange": str(item.get("exchange") or "SSE"),
                    }
                )
            rows.sort(key=lambda r: r["date"])
            result.rows = rows
            result.raw = [raw]
            result.raw_bytes = len(raw)
            result.pages_fetched = 1
            result.pagination_complete = True
            result.status = "complete" if rows else "empty"
            return result

        if query.capability == "market_bars":
            ts_code = _normalize_ts_code(params.get("asset"))
            start_iso, end_iso = _validate_date_bounds(params)
            records, raw = await _post_tushare(
                api_name="daily",
                token=clean_token,
                params={
                    "ts_code": ts_code,
                    "start_date": _format_ts_date(start_iso),
                    "end_date": _format_ts_date(end_iso),
                },
                fields="ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount",
                transport=transport,
            )
            rows = []
            for item in records:
                iso = _parse_ts_date(item.get("trade_date"))
                if not iso or iso < start_iso or iso > end_iso:
                    continue
                vol_lots = numeric(item.get("vol"))
                amount_k = numeric(item.get("amount"))
                rows.append(
                    {
                        "date": iso,
                        "asset": str(item.get("ts_code") or ts_code),
                        "open": numeric(item.get("open")),
                        "high": numeric(item.get("high")),
                        "low": numeric(item.get("low")),
                        "close": numeric(item.get("close")),
                        "prev_close": numeric(item.get("pre_close")),
                        "change": numeric(item.get("change")),
                        "pct_change": numeric(item.get("pct_chg")),
                        "volume": round(vol_lots * 100.0, 2) if vol_lots is not None else None,
                        "turnover": round(amount_k * 1000.0, 2) if amount_k is not None else None,
                    }
                )
            rows.sort(key=lambda r: r["date"])
            result.rows = rows
            result.raw = [raw]
            result.raw_bytes = len(raw)
            result.pages_fetched = 1
            result.pagination_complete = True
            result.fields = {
                "open": {"unit": "currency_per_share", "currency": "CNY"},
                "high": {"unit": "currency_per_share", "currency": "CNY"},
                "low": {"unit": "currency_per_share", "currency": "CNY"},
                "close": {"unit": "currency_per_share", "currency": "CNY"},
                "prev_close": {"unit": "currency_per_share", "currency": "CNY"},
                "change": {"unit": "currency_per_share", "currency": "CNY"},
                "pct_change": {"unit": "percent"},
                "volume": {"unit": "share"},
                "turnover": {"unit": "currency", "currency": "CNY"},
            }
            result.metadata = {
                "adjustment": "none",
                "frequency": "daily",
                "semantics_revision": SEMANTICS_REVISION,
            }
            result.status = "complete" if rows else "empty"
            return result

        # financials (fina_indicator)
        ts_code = _normalize_ts_code(params.get("asset"))
        req_params: dict[str, Any] = {"ts_code": ts_code}
        periods = params.get("periods")
        if isinstance(periods, list) and len(periods) == 1:
            req_params["period"] = _format_ts_date(periods[0])
        records, raw = await _post_tushare(
            api_name="fina_indicator",
            token=clean_token,
            params=req_params,
            fields=(
                "ts_code,ann_date,end_date,eps,bps,roe,roa,"
                "grossprofit_margin,netprofit_margin,debt_to_assets,current_ratio"
            ),
            transport=transport,
        )
        period_filter = set(periods) if isinstance(periods, list) and periods else None
        rows = []
        for item in records:
            end_iso = _parse_ts_date(item.get("end_date"))
            if not end_iso:
                continue
            if period_filter is not None and end_iso not in period_filter:
                continue
            rows.append(
                {
                    "asset": str(item.get("ts_code") or ts_code),
                    "ann_date": _parse_ts_date(item.get("ann_date")),
                    "end_date": end_iso,
                    "eps": numeric(item.get("eps")),
                    "bps": numeric(item.get("bps")),
                    "roe": numeric(item.get("roe")),
                    "roa": numeric(item.get("roa")),
                    "grossprofit_margin": numeric(item.get("grossprofit_margin")),
                    "netprofit_margin": numeric(item.get("netprofit_margin")),
                    "debt_to_assets": numeric(item.get("debt_to_assets")),
                    "current_ratio": numeric(item.get("current_ratio")),
                }
            )
        rows.sort(key=lambda r: r["end_date"], reverse=True)
        if isinstance(periods, int) and not isinstance(periods, bool):
            rows = rows[:periods]
        result.rows = rows
        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1
        result.pagination_complete = True
        result.status = "complete" if rows else "empty"
        return result
    except ProviderError as exc:
        result.status = "failed"
        result.limitations.append(str(exc))
        return result


async def probe(*, token: str | None = None, transport=None) -> dict[str, Any]:
    """Verify a Tushare Pro token with a minimal single-day trade_cal call."""
    clean_token = (token or "").strip()
    if not clean_token:
        return {"health": "unavailable", "failure_code": "blocked_config"}
    try:
        records, _raw = await _post_tushare(
            api_name="trade_cal",
            token=clean_token,
            params={"exchange": "SSE", "start_date": "20250102", "end_date": "20250102"},
            fields="exchange,cal_date,is_open",
            transport=transport,
            timeout=10.0,
        )
    except ProviderError as exc:
        return {"health": "unavailable", "failure_code": str(exc)}
    if not records:
        return {"health": "degraded", "failure_code": "partial_or_empty"}
    return {"health": "healthy", "failure_code": None, "rows": len(records)}
