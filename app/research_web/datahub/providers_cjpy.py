"""Optional CJPY provider extracted from the legacy connector without its ingest lifecycle."""

from __future__ import annotations

import asyncio
import copy
import json
import math
import os
import re
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from core.observability import get_logger

from .adjustment_contract import (
    FACTOR_DEFINITIONS,
    contract_metadata,
    validate_adjustment_parameters,
)
from .contracts import BusinessQuery
from .providers import ProviderError, Result, cn_stock_identity

log = get_logger(__name__)
SOURCE_URL = "https://www.chinajoin.com/"
FIELD_DICTIONARY_VERSION = "tinysoft-stock-daily-fields-v1"
FIELD_DICTIONARY_SHA256 = "27df9e431be417c522e65151179dcc476822f38e792f8ea497bd19733ac4d829"
SNAPSHOT_FIELD_DICTIONARY_VERSION = "tinysoft-stock-daily-snapshot-fields-v1"
SNAPSHOT_FIELD_DICTIONARY_SHA256 = (
    "458a5aaf5495d776d9391ac246daa360808fe2ce5c35be057e235451b28b8705"
)
DEADLINE = 15
COALESCE_TTL = 3.0
QUEUE_WAIT_SECONDS = 4.0
_COALESCE_CAPABILITIES = frozenset({"market_snapshot", "market_bars", "index_data"})
MAX_ROWS = 5000
MINUTE_CYCLES = {"1m", "5m", "15m", "30m", "60m", "120m"}
SHANGHAI_TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")
_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="datahub-tinysoft")
_CAPACITY = threading.BoundedSemaphore(1)
_FUTURES: set[Future] = set()
_FUTURES_LOCK = threading.Lock()
_CACHE_LOCK = threading.Lock()
_SHORT_CACHE: dict[str, tuple[float, Result]] = {}
_INFLIGHT_BY_KEY: dict[str, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}
_WORK = threading.local()


def clear_short_cache() -> None:
    """Clear short-TTL market result coalescing cache (primarily for tests)."""
    with _CACHE_LOCK:
        _SHORT_CACHE.clear()
        _INFLIGHT_BY_KEY.clear()


def _coalesce_key(query: BusinessQuery, token: str | None) -> str | None:
    if query.capability not in _COALESCE_CAPABILITIES:
        return None
    try:
        params_json = json.dumps(query.parameters, sort_keys=True, ensure_ascii=False, default=str)
    except TypeError:
        return None
    sdk_mod = sys.modules.get("cjpy")
    sdk_ver = getattr(sdk_mod, "__version__", None) if sdk_mod is not None else None
    fn_id = id(getattr(sdk_mod, "get_market_data", None)) if sdk_mod is not None else 0
    return f"{query.capability}:{params_json}:{'tok' if token else 'env'}:{sdk_ver}:{fn_id}"


def _has_stopped_active_future() -> bool:
    for fut in active_futures():
        stop = getattr(fut, "_tinysoft_stop", None)
        if stop is not None and stop.is_set():
            return True
    return False


class _BoundedSDK:
    """Stop admitting follow-up SDK calls after the owner's budget ends."""

    def __init__(self, sdk):
        self.sdk = sdk

    def __getattr__(self, name):
        value = getattr(self.sdk, name)
        if not callable(value):
            return value

        def call(*args, **kwargs):
            stop = getattr(_WORK, "stop", None)
            if stop is not None and (stop.is_set() or time.monotonic() >= _WORK.deadline):
                log.info("tinysoft_followup_stopped")
                raise ProviderError("deadline")
            return value(*args, **kwargs)

        return call


def _stop_work(future):
    stop = getattr(future, "_tinysoft_stop", None)
    if stop is not None:
        stop.set()


def active_futures() -> tuple[Future, ...]:
    """Read-only witness of SDK work still occupying the single provider worker."""
    with _FUTURES_LOCK:
        return tuple(future for future in _FUTURES if not future.done())


async def wait_for_idle(*, timeout: float | None = None) -> bool:
    """Wait for actual SDK completion; timeout/cancellation never cancels threads."""
    futures = active_futures()
    if not futures:
        return True
    try:
        async with asyncio.timeout(timeout):
            await asyncio.shield(
                asyncio.gather(
                    *(asyncio.wrap_future(future) for future in futures),
                    return_exceptions=True,
                )
            )
    except TimeoutError:
        return False
    return not active_futures()


def _observe_async_future(future: asyncio.Future) -> None:
    """Retrieve late SDK exceptions even after the caller timed out or cancelled."""
    if not future.cancelled():
        future.exception()


def _release_capacity(_future: Future) -> None:
    with _FUTURES_LOCK:
        _FUTURES.discard(_future)
    try:
        _CAPACITY.release()
    except ValueError:
        log.error("tinysoft_capacity_release_failed")


def _submit(query: BusinessQuery, token: str | None = None) -> Future | None:
    return _submit_work(_sync_query, query, token)


def _submit_work(operation, *arguments) -> Future | None:
    if not _CAPACITY.acquire(blocking=False):
        return None
    stop = threading.Event()
    deadline = time.monotonic() + DEADLINE

    def run():
        _WORK.stop, _WORK.deadline = stop, deadline
        try:
            return operation(*arguments)
        finally:
            del _WORK.stop
            del _WORK.deadline

    try:
        future = _EXECUTOR.submit(run)
        future._tinysoft_stop = stop
    except Exception:
        _CAPACITY.release()
        raise
    with _FUTURES_LOCK:
        _FUTURES.add(future)
    future.add_done_callback(_release_capacity)
    return future


def _json_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def canonical_vendor_code(value: str) -> str:
    text = value.strip().upper()
    match = re.fullmatch(r"([0-9]{6})\.(SH|SZ|BJ|OF)", text)
    if match:
        return f"{match[2]}{match[1]}"
    if re.fullmatch(r"(?:SH|SZ|BJ|OF)[0-9]{6}", text):
        return text
    raise ProviderError("invalid_asset_code")


_BARE_UUID_RE = re.compile(
    r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"
)


def _effective_token(token: str | None) -> str:
    value = token if token is not None else os.environ.get("CJ_KEY", "")
    value = value.strip()
    if not value:
        raise ProviderError("blocked_config")
    if _BARE_UUID_RE.fullmatch(value):
        value = f"{{{value}}}"
        log.info("tinysoft_token_braces_normalized")
    return value


def _required_date(parameters: dict, name: str) -> str:
    value = parameters.get(name)
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-?[0-9]{2}-?[0-9]{2}", value):
        raise ProviderError("invalid_date_range")
    try:
        compact = value.replace("-", "")
        parsed = date.fromisoformat(f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}")
    except ValueError as exc:
        raise ProviderError("invalid_date_range") from exc
    return parsed.isoformat()


def _required_date_range(parameters: dict) -> tuple[str, str]:
    start = _required_date(parameters, "start_date")
    end = _required_date(parameters, "end_date")
    if start > end:
        raise ProviderError("invalid_date_range")
    return start, end


def _rows(value: Any) -> list[dict]:
    if hasattr(value, "to_dict"):
        try:
            value = value.to_dict(orient="records")
        except TypeError:
            value = value.to_dict()
    if isinstance(value, dict):
        if all(not isinstance(item, (dict, list, tuple)) for item in value.values()):
            value = [{"code": key, "vendor_code": item} for key, item in value.items()]
        else:
            value = [value]
    if not isinstance(value, list):
        raise ProviderError("tinysoft_result_schema")
    rows = [item if isinstance(item, dict) else {"value": item} for item in value]
    if len(rows) > MAX_ROWS:
        raise ProviderError("row_limit")
    return [_json_value(row) for row in rows]


def _contains_secret(value: Any, secret: str) -> bool:
    if isinstance(value, str):
        if secret in value:
            return True
        if len(secret) > 2 and secret.startswith("{") and secret.endswith("}"):
            return secret[1:-1] in value
        return False
    if isinstance(value, dict):
        return any(
            _contains_secret(str(key), secret) or _contains_secret(item, secret)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_secret(item, secret) for item in value)
    return False


def _client(token: str | None = None):
    token = _effective_token(token)
    try:
        from cjpy.base import CjClient
    except ImportError as exc:
        raise ProviderError("blocked_dependency") from exc

    class DirectClient(CjClient):
        def _create_session(self):
            session = super()._create_session()
            session.trust_env = False
            return session

    return DirectClient(token=token, timeout=15, verify=True)


def _factor_date(value: Any, *, compact: bool = False) -> str:
    if not isinstance(value, str):
        raise ProviderError("factor_result_invalid")
    pattern = r"[0-9]{8}" if compact else r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
    if re.fullmatch(pattern, value) is None:
        raise ProviderError("factor_result_invalid")
    if compact:
        value = f"{value[:4]}-{value[4:6]}-{value[6:]}"
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ProviderError("factor_result_invalid") from exc
    if parsed > datetime.now(SHANGHAI_TZ).date():
        raise ProviderError("factor_result_invalid")
    return value


def _verify_factor_definitions(rows: list[dict]) -> None:
    selected = {}
    for row in rows:
        name = row.get("因子名称")
        if not isinstance(name, str):
            raise ProviderError("factor_contract_unverified")
        if name not in FACTOR_DEFINITIONS:
            continue
        if (
            name in selected
            or row.get("公式") != FACTOR_DEFINITIONS[name]
            or any(row.get(key, "") not in (None, "") for key in ("说明", "描述"))
        ):
            raise ProviderError("factor_contract_unverified")
        selected[name] = row
    if set(selected) != set(FACTOR_DEFINITIONS):
        raise ProviderError("factor_contract_unverified")


def _normalized_factor_rows(
    rows: list[dict], parameters: dict, requested_dates: list[str]
) -> list[dict]:
    asset = parameters["assets"][0]
    vendor_code = canonical_vendor_code(asset)
    requested = set(requested_dates)
    seen: set[str] = set()
    normalized = []
    listing_dates = set()
    series = parameters["series"]
    for row in rows:
        if set(row).difference({"截止日", "代码", "名称", "复权因子", "上市日期"}):
            raise ProviderError("factor_result_invalid")
        if row.get("代码") != vendor_code:
            raise ProviderError("factor_result_invalid")
        cutoff = _factor_date(row.get("截止日"), compact=True)
        listing = _factor_date(row.get("上市日期"))
        if cutoff not in requested or cutoff in seen or cutoff < listing:
            raise ProviderError("factor_result_invalid")
        seen.add(cutoff)
        listing_dates.add(listing)
        record = {"asset": asset, "listing_date": listing}
        if series == "adjustment_factors":
            value = row.get("复权因子")
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ProviderError("factor_result_invalid")
            factor = float(value)
            if not math.isfinite(factor) or factor <= 0 or (cutoff == listing and factor != 1.0):
                raise ProviderError("factor_result_invalid")
            record.update(date=cutoff, factor=factor)
        normalized.append(record)
    if seen != requested or len(listing_dates) != 1:
        raise ProviderError("factor_result_invalid")
    return sorted(normalized, key=lambda row: row.get("date", ""))


def _sync_adjustment_query(query: BusinessQuery, sdk: Any, client: Any, token: str) -> Result:
    try:
        validate_adjustment_parameters(query.parameters)
    except ValueError as exc:
        raise ProviderError(str(exc)) from exc
    metadata_call = getattr(sdk, "list_factors", None)
    if not callable(metadata_call):
        raise ProviderError("factor_contract_unverified")
    try:
        definitions = _rows(metadata_call(client=client))
    except ProviderError as exc:
        if str(exc) == "tinysoft_result_schema":
            raise ProviderError("factor_contract_unverified") from exc
        raise
    if _contains_secret(definitions, token):
        raise ProviderError("credential_reflection")
    _verify_factor_definitions(definitions)
    policy = contract_metadata()
    result = Result(
        source_url=SOURCE_URL,
        provider_id="tinysoft",
        metadata={"adjustment_contract": policy},
        raw=[json.dumps(definitions, ensure_ascii=False, allow_nan=False).encode()],
    )
    parameters = query.parameters
    series = parameters["series"]
    if series == "adjustment_metadata":
        result.rows = [dict(policy)]
        result.fields = {key: {"unit": None, "currency": None} for key in policy}
    else:
        dates = (
            parameters["dates"]
            if series == "adjustment_factors"
            else [datetime.now(SHANGHAI_TZ).date().isoformat()]
        )
        raw_rows = _rows(
            sdk.get_factor_data(
                code=canonical_vendor_code(parameters["assets"][0]),
                date=dates,
                factors=(
                    ["复权因子", "上市日期"] if series == "adjustment_factors" else ["上市日期"]
                ),
                client=client,
            )
        )
        if _contains_secret(raw_rows, token):
            raise ProviderError("credential_reflection")
        result.rows = _normalized_factor_rows(raw_rows, parameters, dates)
        result.raw.append(json.dumps(raw_rows, ensure_ascii=False, allow_nan=False).encode())
        result.fields = {
            key: {"unit": "dimensionless" if key == "factor" else None, "currency": None}
            for row in result.rows
            for key in row
        }
    log.info("tinysoft_adjustment_normalized", series=series, row_count=len(result.rows))
    return result


def _sync_query(query: BusinessQuery, token: str | None = None):
    effective_token = _effective_token(token)
    client = _client(effective_token)
    try:
        return _sync_query_with_client(query, client, effective_token)
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            try:
                close()
            except Exception as exc:
                log.warning("tinysoft_client_close_failed", error_type=type(exc).__name__)
                raise ProviderError("provider_close_failed") from exc


def _sync_query_with_client(query: BusinessQuery, client, effective_token: str):
    try:
        import cjpy
    except ImportError as exc:
        raise ProviderError("blocked_dependency") from exc
    cjpy = _BoundedSDK(cjpy)
    parameters = query.parameters
    if query.capability in {"financials", "market_activity"} or (
        query.capability == "market_snapshot"
        and any(
            field in {"pe_ttm", "pb", "pb_mrq", "ps_ttm", "total_shares"}
            for field in parameters.get("fields", [])
        )
    ):
        from .providers_cjpy_assets import structured_query

        return structured_query(query, cjpy, client, effective_token)
    if query.capability == "factor_macro":
        return _sync_adjustment_query(query, cjpy, client, effective_token)
    elif query.capability == "search_assets":
        stocks = cjpy.get_stocks(client=client)
        if _contains_secret(stocks, effective_token):
            raise ProviderError("credential_reflection")
        if (
            not isinstance(stocks, list)
            or len(stocks) > 20000
            or any(
                not isinstance(code, str) or re.fullmatch(r"(?:SH|SZ|BJ)[0-9]{6}", code) is None
                for code in stocks
            )
        ):
            raise ProviderError("tinysoft_directory_invalid")
        needle = str(parameters.get("query", "")).strip().casefold()
        if needle and re.fullmatch(r"[a-z0-9.]+", needle) is None:
            # Chinese names live in the factor directory, not the code list.
            # Resolve them with one bounded batch call instead of rejecting the
            # query; the whole market is a single 1-2 second vendor response.
            today_iso = datetime.now(SHANGHAI_TZ).date().isoformat()
            frame = cjpy.get_factor_data(
                code=stocks,
                date=today_iso,
                factors=["上市日期"],
                client=client,
            )
            # The full A-share directory exceeds the generic 5000-row ceiling;
            # this is a bounded single response used only for name matching.
            if hasattr(frame, "to_dict"):
                directory = frame.to_dict(orient="records")
            elif isinstance(frame, list):
                directory = frame
            else:
                raise ProviderError("tinysoft_directory_invalid")
            if not isinstance(directory, list) or len(directory) > 20000:
                raise ProviderError("tinysoft_directory_invalid")
            if _contains_secret(directory, effective_token):
                raise ProviderError("credential_reflection")
            named = []
            for row in directory:
                code, name = row.get("代码"), row.get("名称")
                if not isinstance(code, str) or not isinstance(name, str):
                    raise ProviderError("tinysoft_directory_identity_invalid")
                if code not in stocks or not name.strip() or len(name) > 120:
                    raise ProviderError("tinysoft_directory_identity_invalid")
                named.append((code, name.strip()))
            if len(named) != len(stocks):
                raise ProviderError("tinysoft_directory_incomplete")
            selected_names = {
                code: name
                for code, name in named
                if needle in code.casefold()
                or needle in f"{code[2:]}.{code[:2]}".casefold()
                or needle in name.casefold()
            }
            codes = [code for code, _ in named if code in selected_names]
        else:
            selected_names = {}
            codes = [
                code
                for code in stocks
                if not needle
                or needle in code.casefold()
                or needle in f"{code[2:]}.{code[:2]}".casefold()
            ]
        selected = codes
        directory_rows = [
            {
                "asset": f"{code[2:]}.{code[:2]}",
                "code": code[2:],
                "name": selected_names.get(code),
                "exchange": code[:2],
                "asset_type": "stock",
            }
            for code in selected[:50]
        ]
        result = Result(
            rows=directory_rows,
            raw=[json.dumps(stocks, ensure_ascii=False).encode()],
            source_url=SOURCE_URL,
            provider_id="tinysoft",
            provider_total=len(selected),
            pagination_complete=len(selected) <= 50,
        )
        result.metadata["bounded_directory_sample"] = True
        result.limitations.append(
            "此业务查询仅返回最多50条代码目录样本；名称与简拼检索使用账号隔离的资产目录接口。"
        )
        return result
    elif query.capability == "trading_calendar":
        start, end = _required_date_range(parameters)
        trading = cjpy.get_trading_days(
            start=start,
            end=end,
            cycle="D",
            client=client,
        )
        if not isinstance(trading, list) or any(not isinstance(day, str) for day in trading):
            raise ProviderError("tinysoft_calendar_invalid")
        try:
            open_days = {
                date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}")
                for day in trading
                if re.fullmatch(r"[0-9]{8}", day)
            }
        except ValueError:
            raise ProviderError("tinysoft_calendar_invalid") from None
        if len(open_days) != len(trading):
            raise ProviderError("tinysoft_calendar_invalid")
        begin, finish = date.fromisoformat(start), date.fromisoformat(end)
        # The vendor returns only open sessions; the tool contract promises an
        # explicit open/closed verdict for every calendar day in the range.
        calendar_rows = [
            {
                "date": (begin + timedelta(days=offset)).isoformat(),
                "market": "CN",
                "is_trading_day": begin + timedelta(days=offset) in open_days,
            }
            for offset in range((finish - begin).days + 1)
        ]
        result = Result(
            rows=calendar_rows,
            raw=[json.dumps(trading, ensure_ascii=False).encode()],
            source_url=SOURCE_URL,
            provider_id="tinysoft",
            provider_total=len(calendar_rows),
            pagination_complete=True,
        )
        result.fields = {
            "date": {"unit": None, "currency": None},
            "market": {"unit": None, "currency": None},
            "is_trading_day": {"unit": None, "currency": None},
        }
        result.limitations.append(
            "天软只返回已发布开市日；区间内其余自然日按休市列出，未单独证明交易所临时安排。"
        )
        return result
    elif query.capability in {"market_bars", "market_snapshot"}:
        asset = parameters.get("asset")
        if asset is None:
            assets = parameters.get("assets")
            if not isinstance(assets, list) or len(assets) != 1:
                raise ProviderError("single_asset_required")
            asset = assets[0]
        if not isinstance(asset, str):
            raise ProviderError("invalid_asset_code")
        adjustment = str(parameters.get("adjustment", "forward"))
        if query.capability == "market_snapshot":
            today = datetime.now(SHANGHAI_TZ).date()
            start = (today - timedelta(days=14)).isoformat()
            end = today.isoformat()
        else:
            start, end = _required_date_range(parameters)
        frequency = parameters.get("frequency", "day")
        cycle = (
            {"daily": "day", "weekly": "W", "monthly": "M"}.get(frequency, frequency)
            if isinstance(frequency, str)
            else frequency
        )
        requested_fields = parameters.get("fields")
        if query.capability == "market_snapshot" and requested_fields == ["price"]:
            # CJPY returns price as native close. Keep its default columns for the
            # shared quote request so the overview still has activity and identity.
            requested_fields = None
        minute_dictionary_sha256 = None
        if cycle in MINUTE_CYCLES and parameters.get("asset_type") == "stock":
            from .intraday_contract import validate_definitions

            minute_dictionary_sha256 = validate_definitions(
                _rows(cjpy.list_market_fields(client=client))
            )
        rows = _rows(
            cjpy.get_market_data(
                code=canonical_vendor_code(asset),
                start=start,
                end=end,
                cycle=cycle,
                rate={
                    "none": "不复权",
                    "forward": "前复权",
                    "backward": "后复权",
                    "qfq": "前复权",
                    "hfq": "后复权",
                }.get(adjustment, adjustment),
                fields=(
                    [
                        "open",
                        "high",
                        "low",
                        "close",
                        "vol",
                        "amount",
                        "sectional_yclose",
                        "sectional_vol",
                        "sectional_amount",
                    ]
                    if cycle in MINUTE_CYCLES and parameters.get("asset_type") == "stock"
                    else requested_fields
                ),
                client=client,
            )
        )
        if query.capability == "market_snapshot" and rows:
            rows = rows[-1:]
    elif query.capability == "index_data":
        index = parameters.get("index")
        if (
            not isinstance(index, str)
            or re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.SH|399[0-9]{3}\.SZ", index) is None
        ):
            raise ProviderError("data_not_equivalent")
        if parameters.get("dataset") not in (None, "quotes"):
            raise ProviderError("data_not_equivalent")
        today = datetime.now(SHANGHAI_TZ).date()
        rows = _rows(
            cjpy.get_market_data(
                code=canonical_vendor_code(index),
                start=(today - timedelta(days=14)).isoformat(),
                end=today.isoformat(),
                cycle="day",
                rate="不复权",
                client=client,
            )
        )
        if rows:
            # Latest available close; identity is re-checked below.
            rows = rows[-1:]
            if any(
                str(row.get("代码", "")).upper() != canonical_vendor_code(index) for row in rows
            ):
                raise ProviderError("index_identity_mismatch")
    else:
        raise ProviderError("tinysoft_capability_unsupported")
    if _contains_secret(rows, effective_token):
        raise ProviderError("credential_reflection")
    if query.capability in {"market_bars", "market_snapshot"}:
        snapshot = query.capability == "market_snapshot"
        verified_sdk = getattr(cjpy, "__version__", None) == "0.5.2"
        applied = (
            verified_sdk
            and parameters.get("asset_type") == "stock"
            and cycle == "day"
            and (snapshot or parameters.get("frequency") == "daily")
        )
        identity_basis = "unverified"
        identities = ("asset", "code", "stock_code", "证券代码", "代码")
        response_identity_observed = any(any(name in row for name in identities) for row in rows)
        if applied:
            try:
                expected = cn_stock_identity(asset)
                allowed = {expected, expected[:6], expected[-2:] + expected[:6]}
                if not response_identity_observed:
                    applied = bool(rows)
                    identity_basis = "single_security_request" if applied else "unverified"
                else:
                    applied = bool(rows) and all(
                        any(name in row for name in identities)
                        and all(
                            isinstance(row[name], str) and row[name].strip().upper() in allowed
                            for name in identities
                            if name in row
                        )
                        for row in rows
                    )
                    if applied:
                        identity_basis = "row_aliases"
            except ProviderError:
                applied = False
        fields: dict[str, dict[str, str | None]] = {
            key: {"unit": None, "currency": None} for row in rows for key in row
        }
        if applied:
            if "vol" in fields:
                fields["vol"] = {"unit": "share", "currency": None}
            if "amount" in fields:
                fields["amount"] = {"unit": "元", "currency": None}
        minute_applied = False
        if verified_sdk and cycle in MINUTE_CYCLES and parameters.get("asset_type") == "stock":
            try:
                expected = cn_stock_identity(asset)
                minute_applied = all(
                    row.get("代码") in {expected, expected[-2:] + expected[:6]} for row in rows
                )
            except ProviderError:
                minute_applied = False
            if minute_applied:
                for key in ("vol", "sectional_vol"):
                    if key in fields:
                        fields[key] = {"unit": "share", "currency": None}
                for key in ("amount", "sectional_amount"):
                    if key in fields:
                        fields[key] = {"unit": "元", "currency": None}
        log.info(
            "tinysoft_field_dictionary_projected",
            applied=applied,
            sdk_verified=verified_sdk,
            capability=query.capability,
        )
        return Result(
            rows=rows,
            raw=[json.dumps(rows, ensure_ascii=False).encode()],
            source_url=SOURCE_URL,
            provider_id="tinysoft",
            fields=fields,
            metadata={
                **(
                    {
                        "intraday_field_dictionary": {
                            "contract_version": "tinysoft-stock-minute-fields-v1",
                            "dictionary_sha256": minute_dictionary_sha256,
                            "applied": minute_applied,
                            "runtime_sdk_version": "0.5.2" if verified_sdk else "unverified",
                            "quantity_basis": "per_period_share",
                            "amount_basis": "per_period_cny",
                            "previous_close_field": "sectional_yclose",
                            "price_currency_verified": False,
                        }
                    }
                    if cycle in MINUTE_CYCLES
                    else {}
                ),
                "field_dictionary_evidence": {
                    "contract_version": (
                        SNAPSHOT_FIELD_DICTIONARY_VERSION if snapshot else FIELD_DICTIONARY_VERSION
                    ),
                    "observed_sdk_version": "0.5.2",
                    "runtime_sdk_version": "0.5.2" if verified_sdk else "unverified",
                    "method": "markettable_columns",
                    "dictionary_sha256": (
                        SNAPSHOT_FIELD_DICTIONARY_SHA256 if snapshot else FIELD_DICTIONARY_SHA256
                    ),
                    "applied": applied,
                    "scope": (
                        "explicit_stock_latest_daily_native_vol_amount"
                        if snapshot
                        else "explicit_stock_daily_native_vol_amount"
                    ),
                    "price_currency_verified": False,
                    "identity_basis": identity_basis,
                    "response_identity_observed": response_identity_observed,
                },
            },
        )
    return rows


def _failure_code(exc: Exception) -> str:
    if isinstance(exc, ProviderError):
        code = str(exc)
        return code if re.fullmatch(r"[a-z0-9_]{1,64}", code) else "provider_error"
    error_name = type(exc).__name__
    if error_name == "CjConfigError":
        return "blocked_config"
    if error_name == "CjAPIError":
        return "vendor_schema_invalid"
    if error_name == "CjRequestError":
        message = str(exc)
        if re.search(r"HTTP\s+(?:401|407)\b", message):
            return "vendor_auth_failed"
        if re.search(r"HTTP\s+403\b", message):
            return "vendor_permission_denied"
        if re.search(r"HTTP\s+429\b", message):
            return "vendor_rate_limited"
        cause = exc.__cause__
        if cause is not None and type(cause).__name__ in {
            "ConnectTimeout",
            "ConnectionError",
            "ProxyError",
            "ReadTimeout",
            "SSLError",
            "Timeout",
        }:
            return "vendor_unreachable"
        return "vendor_request_failed"
    if isinstance(exc, (TypeError, ValueError)):
        return "provider_contract_error"
    return "provider_error"


async def fetch(query: BusinessQuery, *, token: str | None = None) -> Result:
    cache_key = _coalesce_key(query, token)
    loop = asyncio.get_running_loop()
    coalesced_owner: asyncio.Future | None = None

    if cache_key is not None:
        now = time.monotonic()
        waiter: asyncio.Future | None = None
        with _CACHE_LOCK:
            if not query.refresh:
                cached = _SHORT_CACHE.get(cache_key)
                if cached is not None and now - cached[0] <= COALESCE_TTL:
                    return copy.deepcopy(cached[1])
            existing = _INFLIGHT_BY_KEY.get(cache_key)
            if existing is not None and existing[0] is loop and not existing[1].done():
                waiter = existing[1]
        if waiter is not None and not _has_stopped_active_future():
            try:
                async with asyncio.timeout(DEADLINE):
                    shared = await asyncio.shield(waiter)
                return copy.deepcopy(shared)
            except TimeoutError:
                failed = Result(source_url=SOURCE_URL, provider_id="tinysoft")
                failed.status = "failed"
                failed.limitations = ["deadline"]
                return failed

    result = Result(source_url=SOURCE_URL, provider_id="tinysoft")
    try:
        future = _submit(query, token)
        if future is None and DEADLINE > 0.1 and not _has_stopped_active_future():
            wait_budget = min(QUEUE_WAIT_SECONDS, max(0.0, DEADLINE * 0.5))
            deadline_at = time.monotonic() + wait_budget
            while future is None and time.monotonic() < deadline_at:
                if _has_stopped_active_future():
                    break
                remaining = deadline_at - time.monotonic()
                if remaining <= 0:
                    break
                await wait_for_idle(timeout=min(remaining, 0.25))
                if _has_stopped_active_future():
                    break
                future = _submit(query, token)
    except Exception as exc:  # noqa: BLE001 - executor/provider submission can fail arbitrarily.
        result.status = "failed"
        result.limitations = ["provider_error"]
        log.warning("tinysoft_submit_failed", error_type=type(exc).__name__)
        return result
    if future is None:
        result.status = "failed"
        result.limitations = ["provider_busy"]
        log.warning("tinysoft_provider_busy", capability=query.capability)
        return result
    if cache_key is not None:
        coalesced_owner = loop.create_future()
        with _CACHE_LOCK:
            _INFLIGHT_BY_KEY[cache_key] = (loop, coalesced_owner)
    try:
        wrapped_future = asyncio.wrap_future(future)
        wrapped_future.add_done_callback(_observe_async_future)
        async with asyncio.timeout(DEADLINE):
            payload = await asyncio.shield(wrapped_future)
        if isinstance(payload, Result):
            result = payload
        else:
            result.rows = payload
            result.raw = [json.dumps(result.rows, ensure_ascii=False).encode()]
        result.raw_bytes = sum(len(part) for part in result.raw)
        result.pages_fetched = len(result.raw)
        if not result.metadata.get("bounded_directory_sample"):
            result.provider_total = len(result.rows)
            result.pagination_complete = True
        result.status = (
            "partial"
            if result.rows
            and (
                result.metadata.get("quality_partial")
                or result.provider_total is not None
                and result.provider_total > len(result.rows)
            )
            else "complete" if result.rows else "empty"
        )
        if not result.as_of and query.capability in {"market_snapshot", "index_data"}:
            days = [str(row.get("时间") or row.get("date") or "") for row in result.rows]
            result.as_of = max(
                (day for day in days if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day)), default=None
            )
        if query.capability != "index_data":
            result.as_of = result.as_of or datetime.now(UTC).isoformat()
        if not result.fields:
            result.fields = {
                key: {"unit": None, "currency": None} for row in result.rows for key in row
            }
        result.limitations.extend(
            [
                "天软返回字段保留供应商原值；未从元数据确认的单位不推断。",
                "专业数据权限和覆盖范围以当前本机账户为准。",
            ]
        )
        if cache_key is not None and result.status in {"complete", "partial"} and result.rows:
            with _CACHE_LOCK:
                if len(_SHORT_CACHE) >= 64:
                    oldest_key = min(_SHORT_CACHE.items(), key=lambda item: item[1][0])[0]
                    _SHORT_CACHE.pop(oldest_key, None)
                _SHORT_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(result))
    except TimeoutError:
        _stop_work(future)
        result.status = "failed"
        result.limitations = ["deadline"]
    except asyncio.CancelledError:
        _stop_work(future)
        raise
    except ProviderError as exc:
        result.status = "failed"
        result.limitations = [str(exc)]
    except Exception as exc:  # noqa: BLE001 - SDK exception types vary by installed version.
        result.status = "failed"
        failure_code = _failure_code(exc)
        result.limitations = [failure_code]
        log.warning(
            "tinysoft_query_failed",
            failure_code=failure_code,
            error_type=type(exc).__name__,
        )
    finally:
        if cache_key is not None and coalesced_owner is not None:
            with _CACHE_LOCK:
                if _INFLIGHT_BY_KEY.get(cache_key) == (loop, coalesced_owner):
                    _INFLIGHT_BY_KEY.pop(cache_key, None)
            if not coalesced_owner.done():
                coalesced_owner.set_result(result)
    return result


def _directory_step(token: str, kind: str, codes=None, as_of=None):
    import cjpy

    cjpy = _BoundedSDK(cjpy)
    client = _client(token)
    try:
        if kind == "codes":
            _verify_factor_definitions(_rows(cjpy.list_factors(client=client)))
            values = cjpy.get_stocks(client=client)
            if _contains_secret(values, token):
                raise ProviderError("credential_reflection")
            if (
                not isinstance(values, list)
                or not 1 <= len(values) <= 20000
                or any(
                    not isinstance(value, str)
                    or re.fullmatch(r"(?:SH|SZ|BJ)[0-9]{6}", value) is None
                    for value in values
                )
                or len(set(values)) != len(values)
            ):
                raise ProviderError("tinysoft_directory_invalid")
            return sorted(values)
        rows = _rows(
            cjpy.get_factor_data(code=codes, date=as_of, factors=["上市日期"], client=client)
        )
        if _contains_secret(rows, token):
            raise ProviderError("credential_reflection")
        found = {}
        for row in rows:
            code, name = row.get("代码"), row.get("名称")
            if (
                not isinstance(code, str)
                or code not in codes
                or code in found
                or not isinstance(name, str)
                or not name.strip()
                or len(name) > 120
                or _factor_date(row.get("截止日"), compact=True) != as_of
            ):
                raise ProviderError("tinysoft_directory_identity_invalid")
            if _factor_date(row.get("上市日期")) > as_of:
                raise ProviderError("tinysoft_directory_listing_invalid")
            found[code] = {
                "asset": f"{code[2:]}.{code[:2]}",
                "code": code[2:],
                "name": name.strip(),
                "exchange": code[:2],
                "asset_type": "stock",
            }
        if set(found) != set(codes):
            raise ProviderError("tinysoft_directory_incomplete")
        return [found[code] for code in codes]
    finally:
        client.close()


async def fetch_directory(token: str | None = None) -> dict:
    """Full code universe, then <=500 names per real, bounded SDK Future."""
    effective_token = _effective_token(token)

    async def step(kind, codes=None, as_of=None):
        future = _submit_work(_directory_step, effective_token, kind, codes, as_of)
        if future is None:
            raise ProviderError("provider_busy")
        wrapped = asyncio.wrap_future(future)
        wrapped.add_done_callback(_observe_async_future)
        try:
            async with asyncio.timeout(DEADLINE):
                return await asyncio.shield(wrapped)
        except asyncio.CancelledError:
            _stop_work(future)
            await wait_for_idle()
            raise
        except TimeoutError as exc:
            _stop_work(future)
            await wait_for_idle()
            raise ProviderError("deadline") from exc

    try:
        codes = await step("codes")
        as_of = datetime.now(SHANGHAI_TZ).date().isoformat()
        items = []
        for offset in range(0, len(codes), 500):
            items.extend(await step("names", codes[offset : offset + 500], as_of))
        log.info("tinysoft_directory_completed", rows=len(items), batches=(len(codes) + 499) // 500)
        return {
            "items": items,
            "provider": "tinysoft",
            "as_of": as_of,
            "retrieved_at": datetime.now(UTC).isoformat(),
            "total_count": len(items),
            "limitations": ["天软当日沪深北A股目录；名称为本次读取截面，不代表历史简称。"],
        }
    except Exception as exc:
        log.warning("tinysoft_directory_failed", error_type=type(exc).__name__)
        raise


async def probe(*, token: str | None = None) -> dict:
    query = BusinessQuery(capability="search_assets", source="tinysoft", parameters={})
    result = await fetch(query, token=token)
    return {
        "health": "healthy" if result.status in {"complete", "partial", "empty"} else "unavailable",
        "failure_code": result.limitations[-1] if result.status == "failed" else None,
    }
