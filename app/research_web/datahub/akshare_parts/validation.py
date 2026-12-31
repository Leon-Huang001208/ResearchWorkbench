"""Query validation, symbol/date/number parsing, and transport helpers for AKShare."""

from __future__ import annotations

import json
import math
import os
import re
from contextlib import contextmanager
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from core.observability import get_logger

from ..contracts import BusinessQuery
from ..provider_http import no_proxy_env
from ..providers import MAX_RESPONSE_BYTES, MAX_ROWS, ProviderError, cn_stock_identity
from .constants import (
    _CNI_INDEX_RE,
    _CSI_INDEX_RE,
    _FREQUENCIES,
    _SSI_INDEX_RE,
    _SW_INDEX_RE,
    CHINA_MACRO_CONTRACTS,
)

log = get_logger(__name__)


def _csi_index_code(value: str) -> str | None:
    match = _CSI_INDEX_RE.fullmatch(str(value or "").strip().upper())
    return match.group(1) if match else None


def _cni_index_code(value: str) -> str | None:
    match = _CNI_INDEX_RE.fullmatch(str(value or "").strip().upper())
    return match.group(1) if match else None


def _ssi_index_code(value: str) -> str | None:
    match = _SSI_INDEX_RE.fullmatch(str(value or "").strip().upper())
    return match.group(1) if match else None


def _sw_index_code(value: str) -> str | None:
    match = _SW_INDEX_RE.fullmatch(str(value or "").strip().upper())
    return match.group(1) if match else None


def _symbol(value: str) -> str:
    upper = value.upper()
    match = re.fullmatch(r"([0-9]{6})(?:\.(?:SH|SZ|BJ))?", upper)
    if match:
        return match.group(1)
    csi = _csi_index_code(upper)
    if csi:
        return csi
    cni = _cni_index_code(upper)
    if cni:
        return cni
    ssi = _ssi_index_code(upper)
    if ssi:
        return ssi
    sw = _sw_index_code(upper)
    if sw:
        return sw
    raise ProviderError("invalid_asset")


def _market_code(symbol: str) -> str:
    if symbol.startswith("920"):
        return "BJ"
    if symbol.startswith(("5", "6", "9")):
        return "SH"
    if symbol.startswith(("4", "8")):
        return "BJ"
    return "SZ"


def _market_symbol(value: str) -> str:
    return _exchange_symbol(value)


def _exchange_symbol(value: str) -> str:
    match = re.fullmatch(r"([0-9]{6})(?:\.(SH|SZ|BJ))?", value.upper())
    if not match:
        raise ProviderError("invalid_asset")
    code = match.group(1)
    # An explicit suffix wins: prefix guessing sends 000300.SH to the Shenzhen
    # feed, whose payload decodes to an empty frame.
    market = (match.group(2) or _market_code(code)).lower()
    return f"{market}{code}"


def _frequency(parameters: dict) -> str:
    value = parameters.get("frequency", "daily")
    if not isinstance(value, str) or value not in _FREQUENCIES:
        raise ProviderError("invalid_frequency")
    return _FREQUENCIES[value]


def _clean(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _records(frame) -> list[dict]:
    if frame is None or not hasattr(frame, "to_dict"):
        raise ProviderError("invalid_dataframe")
    rows = frame.to_dict(orient="records")
    if not isinstance(rows, list):
        raise ProviderError("invalid_dataframe")
    # Keep a sentinel row so a bounded response cannot claim full coverage.
    return [{str(key): _clean(value) for key, value in row.items()} for row in rows[: MAX_ROWS + 1]]


def _pick(row: dict, *names: str):
    for name in names:
        if name in row:
            return row[name]
    return None


def _date(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().replace("/", "-")
    if re.fullmatch(r"[0-9]{8}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        raise ProviderError("invalid_provider_date")
    return text


def _iso_date(value: str) -> str | None:
    return f"{value[:4]}-{value[4:6]}-{value[6:]}" if re.fullmatch(r"[0-9]{8}", value) else None


def _number(value: Any) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        number = float(str(value).replace(",", "").replace("%", ""))
    except (TypeError, ValueError) as exc:
        raise ProviderError("invalid_provider_number") from exc
    if not math.isfinite(number):
        return None
    return number


def _explicit_money(value):
    if isinstance(value, bool) or value is None or value in ("", "--", "-"):
        return None
    if value == 0 or value == "0":
        return 0.0
    text = str(value).strip().replace(",", "")
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(亿元|万元|元|亿|万)", text)
    if not match:
        return None  # A bare source amount does not establish its quantity scale.
    return float(match[1]) * {"亿元": 1e8, "亿": 1e8, "万元": 1e4, "万": 1e4, "元": 1}[match[2]]


def _activity_bounds(query: BusinessQuery) -> tuple[date | None, date | None]:
    bounds: list[date | None] = []
    for key in ("start_date", "end_date"):
        value = query.parameters.get(key)
        if value is None:
            bounds.append(None)
            continue
        if not isinstance(value, str):
            raise ProviderError("invalid_date_range")
        try:
            day = _date(value)
            bounds.append(date.fromisoformat(day) if day else None)
        except (ValueError, ProviderError):
            raise ProviderError("invalid_date_range") from None
    start, end = bounds
    if start is not None and end is not None and start > end:
        raise ProviderError("invalid_date_range")
    return start, end


def _macro_bounds(query: BusinessQuery) -> tuple[date, date]:
    try:
        values = [query.parameters[key] for key in ("start_date", "end_date")]
        if any(not isinstance(value, str) for value in values):
            raise TypeError("date_type")
        start, end = (date.fromisoformat(value) for value in values)
        if start.isoformat() != values[0] or end.isoformat() != values[1] or start > end:
            raise ValueError("date_range")
        return start, end
    except (TypeError, ValueError, KeyError):
        log.warning("datahub_china_macro_request_invalid")
        raise ProviderError("invalid_date_range") from None


def _validate_income_statement(query: BusinessQuery) -> None:
    parameters = query.parameters
    asset = parameters.get("asset")
    if (
        set(parameters) - {"asset", "statements", "periods"}
        or not isinstance(asset, str)
        or re.fullmatch(r"[0-9]{6}\.(SH|SZ)", asset) is None
        or cn_stock_identity(asset) != asset
        or query.purpose == "backtest"
        or query.as_of is not None
    ):
        raise ProviderError("data_not_equivalent")
    periods = parameters.get("periods", [])
    if type(periods) is int and 1 <= periods <= 8:
        return
    if not isinstance(periods, list) or len(periods) > 8:
        raise ProviderError("invalid_date_range")
    try:
        if len(set(periods)) != len(periods):
            raise ValueError("duplicate_period")
        for value in periods:
            parsed = date.fromisoformat(value)
            if parsed.isoformat() != value or (parsed.month, parsed.day) not in {
                (3, 31),
                (6, 30),
                (9, 30),
                (12, 31),
            }:
                raise ValueError("invalid_period")
    except (ValueError, TypeError):
        raise ProviderError("invalid_date_range") from None


def validate_supported_query(query: BusinessQuery, *, storage_read: bool = False) -> None:
    """Pure semantics check shared by selection/cache admission and execution."""
    parameters = query.parameters
    if parameters.get("question") is not None:
        raise ProviderError("data_not_equivalent")
    if query.capability == "factor_macro":
        if (
            set(parameters) != {"series", "start_date", "end_date"}
            or not isinstance(parameters.get("series"), str)
            or parameters.get("series") not in CHINA_MACRO_CONTRACTS
        ):
            raise ProviderError("data_not_equivalent")
        _macro_bounds(query)
        if query.purpose == "backtest" or query.as_of is not None:
            raise ProviderError("data_not_equivalent")
    if query.capability == "trading_calendar":
        start, end = _activity_bounds(query)
        if (
            parameters.get("market", "CN") != "CN"
            or start is None
            or end is None
            or start < date(1990, 12, 19)
            or (end - start).days > 1464
        ):
            raise ProviderError("invalid_date_range")
    if query.capability == "market_bars":
        if parameters.get("asset_type", "stock") not in {"stock", "index", "etf"}:
            raise ProviderError("data_not_equivalent")
        if parameters.get("asset_type", "stock") == "stock":
            asset_val = parameters.get("asset")
            is_bj_storage = bool(
                storage_read
                and isinstance(asset_val, str)
                and re.fullmatch(
                    r"(?:920|8[0-9]{2}|4[0-9]{2})[0-9]{3}\.BJ", asset_val.strip().upper()
                )
            )
            if not is_bj_storage:
                cn_stock_identity(asset_val, allow_bj=True)
        _frequency(parameters)
        if parameters.get("adjustment", "qfq") not in {"none", "qfq", "hfq"}:
            raise ProviderError("invalid_adjustment")
    if query.capability == "market_activity":
        if query.purpose == "backtest" or query.as_of is not None:
            log.info("datahub_fund_flow_pit_rejected", reason="historical_vintage_unavailable")
            raise ProviderError("data_not_equivalent")
        if parameters.get("dataset") != "fund_flow":
            raise ProviderError("data_not_equivalent")
        _activity_bounds(query)
        cn_stock_identity(parameters.get("asset"))
    if query.capability == "market_bars" and parameters.get("asset_type") == "index":
        if parameters.get("adjustment", "none") != "none":
            raise ProviderError("invalid_adjustment")
        if _frequency(parameters) != "daily":
            raise ProviderError("invalid_frequency")
        asset_val = str(parameters.get("asset") or "")
        if (
            _sw_index_code(asset_val) is not None or _ssi_index_code(asset_val) is not None
        ) and not storage_read:
            # SW1 (801xxx.SI) and Huazheng (.SSI) daily bars are served from the WorkDisk lake.
            raise ProviderError("data_not_equivalent")
    if query.capability == "market_snapshot":
        if parameters.get("asset_type", "stock") != "stock":
            raise ProviderError("data_not_equivalent")
        assets = parameters.get("assets")
        if not isinstance(assets, list) or not assets or len(assets) > 20:
            raise ProviderError("invalid_asset")
        identities: dict[str, str] = {}
        for asset in assets:
            if not isinstance(asset, str):
                raise ProviderError("invalid_asset")
            cn_stock_identity(asset, allow_bj=True)
            code = _symbol(asset)
            exchange = _exchange_symbol(asset)
            if code in identities and identities[code] != exchange:
                raise ProviderError("data_not_equivalent")
            identities[code] = exchange
    elif query.capability in {"market_activity", "market_bars", "financials"}:
        asset = parameters.get("asset")
        if not isinstance(asset, str):
            raise ProviderError("invalid_asset")
        _symbol(asset)
    if query.capability == "financials":
        if parameters.get("statements") == ["income_statement"]:
            _validate_income_statement(query)
            return
        if parameters.get("statements", ["metrics"]) not in (["metrics"], ["indicators"]):
            raise ProviderError("data_operation_unsupported")
        periods = parameters.get("periods", [])
        if type(periods) is int and 1 <= periods <= 100:
            return
        if not isinstance(periods, list) or len(periods) > 100:
            raise ProviderError("invalid_date_range")
        try:
            if any(
                not isinstance(value, str) or date.fromisoformat(value).isoformat() != value
                for value in periods
            ):
                raise ValueError("invalid_period")
        except (ValueError, TypeError):
            raise ProviderError("invalid_date_range") from None


def _slice_activity_frame(frame: Any, query: BusinessQuery) -> Any:
    """Filter provider dates before the shared row cap; unknown dates fail closed."""
    start, end = _activity_bounds(query)
    if frame is None or not hasattr(frame, "columns"):
        raise ProviderError("invalid_dataframe")
    if not frame.empty and (start is not None or end is not None):
        field = next((key for key in ("日期", "date") if key in frame.columns), None)
        if field is None:
            raise ProviderError("data_not_equivalent")

        def provider_day(value: Any) -> date:
            if isinstance(value, datetime):
                value = value.date()
            canonical = _date(value)
            if canonical is None:
                raise ProviderError("invalid_provider_date")
            try:
                return date.fromisoformat(canonical)
            except ValueError:
                raise ProviderError("invalid_provider_date") from None

        dates = frame[field].map(provider_day)
        mask = dates.map(
            lambda day: (start is None or day >= start) and (end is None or day <= end)
        )
        frame = frame[mask]
    if len(frame) > MAX_ROWS:
        raise ProviderError("row_limit")
    return frame


def _sina_day(value: Any, *, datetime_cls: Any = datetime) -> date:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{8}", value) is None:
        raise ValueError("invalid_day")
    parsed = date(int(value[:4]), int(value[4:6]), int(value[6:]))
    if parsed > datetime_cls.now(ZoneInfo("Asia/Shanghai")).date():
        raise ValueError("future_day")
    return parsed


def _financial_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _financial_json_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite_json_number")
    return number


def _native_json(raw: Any, *, max_response_bytes: int = MAX_RESPONSE_BYTES):
    if not isinstance(raw, bytes) or not raw or len(raw) > max_response_bytes:
        raise ValueError("invalid_raw_original")
    return json.loads(
        raw,
        object_pairs_hook=_financial_json_object,
        parse_float=_financial_json_float,
        parse_constant=_financial_json_float,
    )


@contextmanager
def _direct_connection():
    """Run a fixed SDK call without the host's possibly-stale system proxy."""
    previous_no_proxy = os.environ.get("NO_PROXY")
    with no_proxy_env():
        os.environ["NO_PROXY"] = "*"
        try:
            yield
        finally:
            if previous_no_proxy is None:
                os.environ.pop("NO_PROXY", None)
            else:
                os.environ["NO_PROXY"] = previous_no_proxy


def _fund_flow_failure_code(error: Exception) -> str:
    """Classify SDK HTTP failures without persisting messages, URLs or proxy settings."""
    names = {kind.__name__ for kind in type(error).__mro__}
    if "ProxyError" in names:
        return "proxy_error"
    if isinstance(error, (TimeoutError, httpx.TimeoutException)) or names & {
        "Timeout",
        "ConnectTimeout",
        "ReadTimeout",
    }:
        return "timeout"
    if isinstance(error, (ConnectionError, httpx.NetworkError)) or "ConnectionError" in names:
        return "connection_error"
    return "sdk_error"


def _probe_failure_code(exc: Exception) -> str:
    if isinstance(exc, ProviderError):
        code = str(exc)
        return code if re.fullmatch(r"[a-z0-9_]{1,64}", code) else "probe_failed"
    if isinstance(exc, TimeoutError):
        return "deadline"
    if isinstance(exc, ImportError):
        return "blocked_dependency"
    if isinstance(exc, OSError) or type(exc).__name__ in {
        "ConnectTimeout",
        "ConnectionError",
        "HTTPStatusError",
        "ProxyError",
        "ReadTimeout",
        "SSLError",
    }:
        return "vendor_unreachable"
    return "probe_failed"
