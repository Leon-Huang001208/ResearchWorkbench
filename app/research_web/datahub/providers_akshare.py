"""Bounded AKShare provider facade used by DataHub business contracts only."""

from __future__ import annotations

import asyncio
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from typing import Any

import httpx

from core.observability import get_logger

from .akshare_parts import feeds as _feeds
from .akshare_parts import materialize as _materialize_mod
from .akshare_parts import sdk_dispatch as _sdk_dispatch
from .akshare_parts import validation as _validation
from .akshare_parts.constants import (
    _AKSHARE_PROBE_RETRY_POLICY,
    _AKSHARE_SYNC_RETRY_POLICY,
    _CNI_INDEX_RE,
    _CSI_INDEX_RE,
    _FREQUENCIES,
    _SSI_INDEX_RE,
    _SW_INDEX_RE,
    CHINA_MACRO_CONTRACTS,
    CHINA_MACRO_SCHEMA,
    CHINA_MACRO_URL,
    DEADLINE,
    FUND_FLOW_FAILURE_CODES,
    FUND_FLOW_GUEST_URL,
    FUND_FLOW_SCHEMA,
    PROBE_DEADLINE,
    PROBE_MAX_BYTES,
    PROBE_URL,
    SEMANTICS_REVISION,
    SINA_FINANCIAL_SCHEMA,
    SINA_FINANCIAL_URL,
    SINA_INDEX_DAILY_LIMIT,
    SINA_INDEX_DAILY_URL,
    _FeedNormalizer,
    _FinancialNormalizer,
    _MacroNormalizer,
)
from .akshare_parts.feeds import (
    _sina_income_missing,
    china_macro_fields,
    china_macro_metadata,
    china_macro_source_url,
    sina_income_fields,
    sina_income_metadata,
    sina_income_source_url,
)
from .akshare_parts.normalizers import (
    _normalize_activity,
    _normalize_assets,
    _normalize_bars,
    _normalize_cni_bars,
    _normalize_csindex_bars,
    _normalize_em_stock_bars,
    _normalize_financials,
    _normalize_generic,
    _normalize_sina_stock_bars,
    _normalize_snapshot,
    _snapshot_assets,
)
from .akshare_parts.validation import (
    _activity_bounds,
    _clean,
    _cni_index_code,
    _csi_index_code,
    _date,
    _direct_connection,
    _exchange_symbol,
    _explicit_money,
    _financial_json_float,
    _financial_json_object,
    _frequency,
    _fund_flow_failure_code,
    _iso_date,
    _macro_bounds,
    _market_code,
    _market_symbol,
    _number,
    _pick,
    _probe_failure_code,
    _records,
    _slice_activity_frame,
    _ssi_index_code,
    _sw_index_code,
    _symbol,
    _validate_income_statement,
    validate_supported_query,
)
from .contracts import BusinessQuery
from .provider_http import (
    TimeoutBudget,
    acquire_async_client,
    async_stream_bytes_with_retry,
    log_provider_http_failure,
    sanitize_http_error,
)
from .providers import MAX_RESPONSE_BYTES, MAX_ROWS, ProviderError, Result

log = get_logger(__name__)

_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="datahub-akshare")
_CAPACITY = threading.BoundedSemaphore(1)
_FUTURES: set[Future] = set()
_FUTURES_LOCK = threading.Lock()


def active_futures() -> tuple[Future, ...]:
    """Witness actual SDK work independently of cancelled coroutine waiters."""
    with _FUTURES_LOCK:
        return tuple(future for future in _FUTURES if not future.done())


def _release_capacity(_future: Future) -> None:
    with _FUTURES_LOCK:
        _FUTURES.discard(_future)
    try:
        _CAPACITY.release()
    except ValueError:
        log.error("datahub_akshare_capacity_release_failed")


def _submit_work(function, *args) -> Future | None:
    if not _CAPACITY.acquire(blocking=False):
        return None
    try:
        future = _EXECUTOR.submit(function, *args)
    except Exception:
        _CAPACITY.release()
        raise
    with _FUTURES_LOCK:
        _FUTURES.add(future)
    future.add_done_callback(_release_capacity)
    return future


def _submit(query: BusinessQuery) -> Future | None:
    return _submit_work(_invoke, query)


def _invoke(query: BusinessQuery) -> Result:
    from .public_worker import invoke_worker

    return invoke_worker("akshare", query)


def _sina_day(value: Any):
    return _validation._sina_day(value, datetime_cls=datetime)


def _native_json(raw: Any):
    return _validation._native_json(raw, max_response_bytes=MAX_RESPONSE_BYTES)


def _fund_flow_guest(query: BusinessQuery):
    return _feeds._fund_flow_guest(
        query,
        max_response_bytes=MAX_RESPONSE_BYTES,
        datetime_cls=datetime,
    )


def china_macro_projection(raw: bytes, query: BusinessQuery):
    return _feeds.china_macro_projection(
        raw,
        query,
        max_response_bytes=MAX_RESPONSE_BYTES,
        datetime_cls=datetime,
    )


def _china_macro(query: BusinessQuery):
    return _feeds._china_macro(
        query,
        max_response_bytes=MAX_RESPONSE_BYTES,
        datetime_cls=datetime,
    )


def sina_income_projection(raw: bytes, query: BusinessQuery):
    return _feeds.sina_income_projection(
        raw,
        query,
        max_response_bytes=MAX_RESPONSE_BYTES,
        datetime_cls=datetime,
    )


def _sina_income_statement(query: BusinessQuery):
    return _feeds._sina_income_statement(
        query,
        max_response_bytes=MAX_RESPONSE_BYTES,
        datetime_cls=datetime,
    )


def _sina_index_daily(symbol: str, start_date: str, end_date: str):
    return _feeds._sina_index_daily(
        symbol,
        start_date,
        end_date,
        max_response_bytes=MAX_RESPONSE_BYTES,
        datetime_cls=datetime,
    )


def _invoke_sdk(query: BusinessQuery):
    return _sdk_dispatch.invoke_sdk(
        query,
        china_macro_fn=_china_macro,
        sina_income_fn=_sina_income_statement,
        fund_flow_guest_fn=_fund_flow_guest,
        sina_index_daily_fn=_sina_index_daily,
        direct_connection_fn=_direct_connection,
        datetime_cls=datetime,
    )


def _materialize(query: BusinessQuery, frame: Any, normalizer: Any) -> Result:
    return _materialize_mod.materialize_result(
        query,
        frame,
        normalizer,
        max_response_bytes=MAX_RESPONSE_BYTES,
        datetime_cls=datetime,
    )


def invoke_public(query: BusinessQuery) -> Result:
    return _materialize(query, *_invoke_sdk(query))


async def _fetch_probe_payload(
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bytes:
    async with acquire_async_client(
        "akshare_probe",
        transport=transport,
        timeout=8.0,
        connect_timeout=3.0,
        strip_proxy=True,
    ) as client:
        try:
            raw, _headers, _encoding = await async_stream_bytes_with_retry(
                client,
                "GET",
                PROBE_URL,
                policy=_AKSHARE_PROBE_RETRY_POLICY,
                budget=TimeoutBudget(8.0),
                per_attempt_cap=8.0,
                max_bytes=PROBE_MAX_BYTES,
                provider="akshare_probe",
            )
        except ProviderError as exc:
            if str(exc) == "response_size_limit":
                raise ProviderError("response_too_large") from None
            raise
    return raw


async def _probe_remote() -> int:
    """Probe AKShare's fixed Sina calendar upstream with a cancellable stream."""
    try:
        import akshare  # noqa: F401 - dependency presence is part of probe readiness.
    except ImportError as exc:
        raise ProviderError("blocked_dependency") from exc
    payload = await _fetch_probe_payload()
    if not payload.startswith(b'var datelist="') or not payload.rstrip().endswith(
        b'";var KLC_TD_SH=datelist;'
    ):
        raise ProviderError("vendor_schema_invalid")
    return 1


async def fetch(query: BusinessQuery) -> Result:
    started = time.perf_counter()
    result = Result(provider_id="akshare")
    result.source_url = "https://akshare.akfamily.xyz/"
    result.limitations = [
        "AKShare 是公开聚合库；上游字段与可用性可能变化。",
        "当前快照不代表交易所级实时行情。",
    ]
    try:
        future = _submit(query)
    except Exception as exc:  # noqa: BLE001 - executor/provider submission can fail arbitrarily.
        result.status = "failed"
        result.limitations.append("provider_error")
        log_provider_http_failure(
            log,
            "datahub_akshare_submit_failed",
            provider="akshare",
            exc=exc,
            started_at=started,
            capability=query.capability,
        )
        return result
    if future is None:
        result.status = "failed"
        result.limitations.append("provider_busy")
        log.warning("datahub_akshare_busy", provider="akshare", capability=query.capability)
        return result
    try:
        async with asyncio.timeout(DEADLINE):
            payload = await asyncio.shield(asyncio.wrap_future(future))
            if isinstance(payload, Result):
                return payload
            frame, normalizer = payload
            return _materialize(query, frame, normalizer)
    except asyncio.CancelledError:
        log.info("datahub_akshare_cancelled", provider="akshare", capability=query.capability)
        raise
    except TimeoutError as exc:
        result.status = "failed"
        result.limitations.append("deadline")
        log_provider_http_failure(
            log,
            "datahub_akshare_deadline",
            provider="akshare",
            exc=exc,
            started_at=started,
            capability=query.capability,
        )
    except Exception as exc:
        if isinstance(exc, asyncio.CancelledError):
            raise
        result.status = "partial" if result.rows else "failed"
        reason = _probe_failure_code(exc)
        if reason == "probe_failed":
            reason = "provider_error"
        result.limitations.append(reason)
        log.warning(
            "datahub_akshare_incomplete",
            provider="akshare",
            capability=query.capability,
            error_code=str(sanitize_http_error(exc)),
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            error_type=type(exc).__name__,
        )
    return result


async def probe() -> dict:
    started = time.perf_counter()
    if not _CAPACITY.acquire(blocking=False):
        log.info("datahub_akshare_probe_busy", provider="akshare")
        return {"health": "unavailable", "failure_code": "provider_busy"}
    try:
        async with asyncio.timeout(PROBE_DEADLINE):
            row_count = await _probe_remote()
            return {
                "health": "healthy" if row_count else "degraded",
                "failure_code": None,
            }
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # noqa: BLE001 - probe must contain arbitrary HTTP/provider failures.
        failure_code = _probe_failure_code(exc)
        log.warning(
            "datahub_akshare_probe_failed",
            provider="akshare",
            failure_code=failure_code,
            error_code=str(sanitize_http_error(exc)),
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            error_type=type(exc).__name__,
        )
        return {"health": "unavailable", "failure_code": failure_code}
    finally:
        try:
            _CAPACITY.release()
        except ValueError:
            log.error("datahub_akshare_probe_capacity_release_failed")


__all__ = [
    "CHINA_MACRO_CONTRACTS",
    "CHINA_MACRO_SCHEMA",
    "CHINA_MACRO_URL",
    "DEADLINE",
    "FUND_FLOW_FAILURE_CODES",
    "FUND_FLOW_GUEST_URL",
    "FUND_FLOW_SCHEMA",
    "MAX_RESPONSE_BYTES",
    "MAX_ROWS",
    "PROBE_DEADLINE",
    "PROBE_MAX_BYTES",
    "PROBE_URL",
    "SEMANTICS_REVISION",
    "SINA_FINANCIAL_SCHEMA",
    "SINA_FINANCIAL_URL",
    "SINA_INDEX_DAILY_LIMIT",
    "SINA_INDEX_DAILY_URL",
    "_AKSHARE_PROBE_RETRY_POLICY",
    "_AKSHARE_SYNC_RETRY_POLICY",
    "_CNI_INDEX_RE",
    "_CSI_INDEX_RE",
    "_FREQUENCIES",
    "_SSI_INDEX_RE",
    "_SW_INDEX_RE",
    "_FeedNormalizer",
    "_FinancialNormalizer",
    "_MacroNormalizer",
    "_activity_bounds",
    "_china_macro",
    "_clean",
    "_cni_index_code",
    "_csi_index_code",
    "_date",
    "_direct_connection",
    "_exchange_symbol",
    "_explicit_money",
    "_fetch_probe_payload",
    "_financial_json_float",
    "_financial_json_object",
    "_frequency",
    "_fund_flow_failure_code",
    "_fund_flow_guest",
    "_invoke",
    "_invoke_sdk",
    "_iso_date",
    "_macro_bounds",
    "_market_code",
    "_market_symbol",
    "_materialize",
    "_native_json",
    "_normalize_activity",
    "_normalize_assets",
    "_normalize_bars",
    "_normalize_cni_bars",
    "_normalize_csindex_bars",
    "_normalize_em_stock_bars",
    "_normalize_financials",
    "_normalize_generic",
    "_normalize_sina_stock_bars",
    "_normalize_snapshot",
    "_number",
    "_pick",
    "_probe_failure_code",
    "_probe_remote",
    "_records",
    "_sina_day",
    "_sina_income_missing",
    "_sina_income_statement",
    "_sina_index_daily",
    "_slice_activity_frame",
    "_snapshot_assets",
    "_ssi_index_code",
    "_sw_index_code",
    "_symbol",
    "_validate_income_statement",
    "active_futures",
    "china_macro_fields",
    "china_macro_metadata",
    "china_macro_projection",
    "china_macro_source_url",
    "fetch",
    "invoke_public",
    "probe",
    "sina_income_fields",
    "sina_income_metadata",
    "sina_income_projection",
    "sina_income_source_url",
    "validate_supported_query",
]
