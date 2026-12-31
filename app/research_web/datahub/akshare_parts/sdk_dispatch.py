"""AKShare SDK capability dispatch (preserves generalized .SH/.SZ -> .CSI/.CNI fallback)."""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

from core.observability import get_logger

from ..contracts import BusinessQuery
from ..provider_http import log_provider_http_failure
from ..providers import ProviderError
from .constants import _FeedNormalizer
from .feeds import (
    _china_macro,
    _fund_flow_guest,
    _sina_income_statement,
    _sina_index_daily,
)
from .normalizers import (
    _normalize_activity,
    _normalize_assets,
    _normalize_bars,
    _normalize_cni_bars,
    _normalize_csindex_bars,
    _normalize_em_stock_bars,
    _normalize_financials,
    _normalize_sina_stock_bars,
    _normalize_snapshot,
)
from .validation import (
    _activity_bounds,
    _cni_index_code,
    _csi_index_code,
    _date,
    _direct_connection,
    _exchange_symbol,
    _frequency,
    _fund_flow_failure_code,
    _iso_date,
    _market_symbol,
    _slice_activity_frame,
    _symbol,
    validate_supported_query,
)

log = get_logger(__name__)


def _invoke_index_bars(
    ak: Any,
    parameters: dict[str, Any],
    start_date: str,
    end_date: str,
    *,
    sina_index_daily_fn: Callable[..., Any],
):
    raw_asset = str(parameters["asset"]).strip().upper()
    csi_code = _csi_index_code(raw_asset)
    if csi_code is not None:
        try:
            _csindex_fn = getattr(ak, "index_hist_csindex", None) or ak.stock_zh_index_hist_csindex
            csi_frame = _csindex_fn(
                symbol=csi_code,
                start_date=start_date,
                end_date=end_date,
            )
        except Exception as exc:  # noqa: BLE001 - upstream CSI endpoint drift
            log.warning(
                "datahub_akshare_csindex_failed",
                symbol=csi_code,
                error_type=type(exc).__name__,
            )
            raise ProviderError("vendor_unreachable") from None
        if csi_frame is None or csi_frame.empty:
            raise ProviderError("vendor_unreachable")
        return csi_frame, _FeedNormalizer(
            _normalize_csindex_bars,
            "csindex",
            ({"upstream": "csindex", "status": "complete"},),
        )
    cni_code = _cni_index_code(raw_asset)
    if cni_code is not None:
        try:
            cni_frame = ak.index_hist_cni(
                symbol=cni_code,
                start_date=start_date,
                end_date=end_date,
            )
        except Exception as exc:  # noqa: BLE001 - upstream CNI endpoint drift
            log.warning(
                "datahub_akshare_cni_failed",
                symbol=cni_code,
                error_type=type(exc).__name__,
            )
            raise ProviderError("vendor_unreachable") from None
        if cni_frame is None or cni_frame.empty:
            raise ProviderError("vendor_unreachable")
        return cni_frame, _FeedNormalizer(
            _normalize_cni_bars,
            "cnindex",
            ({"upstream": "cnindex", "status": "complete"},),
        )
    symbol = _exchange_symbol(raw_asset)
    start_iso, end_iso = _iso_date(start_date), _iso_date(end_date)
    frame = None
    seen_empty_in_range = False

    def _slice_index_frame(candidate):
        if candidate is None or candidate.empty or "date" not in candidate.columns:
            return None, False
        if start_iso and end_iso:
            dates = candidate["date"].astype(str).str[:10]
            sliced = candidate[(dates >= start_iso) & (dates <= end_iso)]
            if sliced.empty:
                return None, True
            return sliced, False
        return candidate, False

    # Leave time for both alternates within the owned public worker deadline.
    try:
        candidate = ak.stock_zh_index_daily(symbol=symbol)
    except Exception:  # noqa: BLE001 - upstream HTML or shape drift
        log.warning("datahub_akshare_index_feed_failed")
        candidate = None
    sliced, empty_in_range = _slice_index_frame(candidate)
    if sliced is not None:
        frame = sliced
    else:
        seen_empty_in_range = seen_empty_in_range or empty_in_range
        if not empty_in_range:
            backup = sina_index_daily_fn(symbol, start_date, end_date)
            if backup is not None:
                return backup
    if frame is None:
        try:
            candidate = ak.stock_zh_index_daily_em(symbol=symbol)
        except Exception:  # noqa: BLE001 - upstream busy payloads
            log.warning("datahub_akshare_index_fallback_failed")
            candidate = None
        sliced, empty_in_range = _slice_index_frame(candidate)
        if sliced is not None:
            frame = sliced
        else:
            seen_empty_in_range = seen_empty_in_range or empty_in_range
    if frame is None and re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.SH", raw_asset):
        _csindex_fn = getattr(ak, "index_hist_csindex", None) or getattr(
            ak, "stock_zh_index_hist_csindex", None
        )
        if _csindex_fn is not None:
            csi_started = time.perf_counter()
            try:
                csi_fallback = _csindex_fn(
                    symbol=raw_asset[:6],
                    start_date=start_date,
                    end_date=end_date,
                )
            except Exception as exc:  # noqa: BLE001 - optional CSI fallback
                log_provider_http_failure(
                    log,
                    "datahub_akshare_csindex_fallback_failed",
                    provider="akshare",
                    exc=exc,
                    started_at=csi_started,
                    symbol=raw_asset[:6],
                )
                csi_fallback = None
            if csi_fallback is not None and not csi_fallback.empty:
                return csi_fallback, _FeedNormalizer(
                    _normalize_csindex_bars,
                    "csindex",
                    (
                        {"upstream": "sina", "status": "failed"},
                        {"upstream": "eastmoney", "status": "failed"},
                        {"upstream": "csindex", "status": "complete"},
                    ),
                )
    if frame is None and re.fullmatch(r"399[0-9]{3}\.SZ", raw_asset):
        _cni_fn = getattr(ak, "index_hist_cni", None)
        if _cni_fn is not None:
            cni_started = time.perf_counter()
            try:
                cni_fallback = _cni_fn(
                    symbol=raw_asset[:6],
                    start_date=start_date,
                    end_date=end_date,
                )
            except Exception as exc:  # noqa: BLE001 - optional CNI fallback
                log_provider_http_failure(
                    log,
                    "datahub_akshare_cni_fallback_failed",
                    provider="akshare",
                    exc=exc,
                    started_at=cni_started,
                    symbol=raw_asset[:6],
                )
                cni_fallback = None
            if cni_fallback is not None and not cni_fallback.empty:
                return cni_fallback, _FeedNormalizer(
                    _normalize_cni_bars,
                    "cnindex",
                    (
                        {"upstream": "sina", "status": "failed"},
                        {"upstream": "eastmoney", "status": "failed"},
                        {"upstream": "cnindex", "status": "complete"},
                    ),
                )
    if frame is None:
        if seen_empty_in_range:
            from pandas import DataFrame

            return (
                DataFrame(columns=["date", "open", "high", "low", "close", "volume"]),
                _normalize_bars,
            )
        raise ProviderError("vendor_unreachable")
    return frame, _normalize_bars


def invoke_sdk(
    query: BusinessQuery,
    *,
    china_macro_fn: Callable[[BusinessQuery], Any] = _china_macro,
    sina_income_fn: Callable[[BusinessQuery], Any] = _sina_income_statement,
    fund_flow_guest_fn: Callable[[BusinessQuery], Any] = _fund_flow_guest,
    sina_index_daily_fn: Callable[..., Any] = _sina_index_daily,
    direct_connection_fn: Callable[[], Any] = _direct_connection,
    datetime_cls: Any = datetime,
):
    validate_supported_query(query)
    import akshare as ak

    capability = query.capability
    parameters = query.parameters
    if capability == "factor_macro":
        return china_macro_fn(query)
    if capability == "trading_calendar":
        from pandas import DataFrame

        frame = ak.tool_trade_date_hist_sina()
        records = frame.to_dict(orient="records") if hasattr(frame, "to_dict") else list(frame)
        if not records or len(records) > 20000:
            raise ProviderError("vendor_schema_invalid")
        try:
            days = set()
            for row in records:
                day = _date(row["trade_date"])
                if day is None:
                    raise ValueError("invalid_calendar_day")
                days.add(date.fromisoformat(day))
        except (ValueError, TypeError, KeyError):
            raise ProviderError("vendor_schema_invalid") from None
        start, end = _activity_bounds(query)
        if start is None or end is None or min(days) > start or max(days) < end:
            raise ProviderError("vendor_schema_invalid")
        rows = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "market": "CN",
                "is_trading_day": start + timedelta(days=index) in days,
            }
            for index in range((end - start).days + 1)
        ]
        return DataFrame(rows), lambda values, _query: values
    if capability == "search_assets":
        return ak.stock_info_a_code_name(), _normalize_assets
    if capability == "market_bars":
        frequency = _frequency(parameters)
        adjustment = parameters.get("adjustment", "qfq")
        asset_type = str(parameters.get("asset_type", "stock"))
        start_date = str(parameters.get("start_date", "")).replace("-", "")
        end_date = str(parameters.get("end_date", "")).replace("-", "")
        # Index and ETF codes must not fall through to the stock endpoint: it
        # maps bare codes into the stock pool and returns wrong instruments.
        if asset_type == "index":
            return _invoke_index_bars(
                ak,
                parameters,
                start_date,
                end_date,
                sina_index_daily_fn=sina_index_daily_fn,
            )
        if asset_type == "etf":
            frame = ak.fund_etf_hist_em(
                symbol=_symbol(str(parameters["asset"])),
                period=frequency,
                start_date=start_date,
                end_date=end_date,
                adjust="" if adjustment == "none" else adjustment,
            )
            return frame, _normalize_bars
        if frequency == "daily":
            try:
                frame = ak.stock_zh_a_daily(
                    symbol=_exchange_symbol(str(parameters["asset"])),
                    start_date=start_date,
                    end_date=end_date,
                    adjust="" if adjustment == "none" else adjustment,
                )
                return frame, _FeedNormalizer(
                    _normalize_sina_stock_bars,
                    "sina",
                    ({"upstream": "sina", "status": "complete"},),
                )
            except Exception as exc:
                if adjustment != "none":
                    raise
                log.warning("datahub_sina_raw_fallback", error_type=type(exc).__name__)
                frame = ak.stock_zh_a_hist(
                    symbol=_symbol(str(parameters["asset"])),
                    period="daily",
                    start_date=start_date,
                    end_date=end_date,
                    adjust="",
                    timeout=4,
                )
                return frame, _FeedNormalizer(
                    _normalize_em_stock_bars,
                    "eastmoney",
                    (
                        {"upstream": "sina", "status": "failed"},
                        {"upstream": "eastmoney", "status": "complete"},
                    ),
                )
        return (
            ak.stock_zh_a_hist(
                symbol=_symbol(str(parameters["asset"])),
                period=frequency,
                start_date=start_date,
                end_date=end_date,
                adjust="" if adjustment == "none" else adjustment,
                timeout=10,
            ),
            _normalize_em_stock_bars,
        )
    if capability == "market_snapshot":
        import pandas as pd

        snapshots = []
        now_utc = datetime_cls.now(UTC)
        for asset in parameters.get("assets", [])[:20]:
            frame = ak.stock_zh_a_daily(
                symbol=_market_symbol(str(asset)),
                start_date=(now_utc - timedelta(days=14)).strftime("%Y%m%d"),
                end_date=now_utc.strftime("%Y%m%d"),
                adjust="qfq",
            )
            if frame is None or frame.empty:
                continue
            latest = frame.iloc[-1].to_dict()
            previous = frame.iloc[-2].to_dict() if len(frame) > 1 else {}
            symbol = _symbol(str(asset))
            close = latest.get("close")
            prior_close = previous.get("close")
            # Daily bars already carry close/volume/amount and (for this source)
            # outstanding_share, so percentages and market cap are derivable.
            # Leaving them as None made the snapshot tool claim a field it never
            # filled; compute only when both inputs exist, never guess.
            change_pct = None
            if close is not None and prior_close:
                change_pct = round((close - prior_close) / prior_close * 100, 4)
            outstanding = latest.get("outstanding_share")
            market_cap = (
                round(close * outstanding, 2)
                if close is not None and outstanding is not None
                else None
            )
            snapshots.append(
                {
                    "代码": symbol,
                    "名称": None,
                    "最新价": close,
                    "涨跌幅": change_pct,
                    "成交量": latest.get("volume"),
                    "成交额": latest.get("amount"),
                    "总市值": market_cap,
                    "市盈率-动态": None,
                    "as_of": _date(latest.get("date")),
                }
            )
        return pd.DataFrame(snapshots), _normalize_snapshot
    if capability == "financials":
        if parameters.get("statements") == ["income_statement"]:
            return sina_income_fn(query)
        return (
            ak.stock_financial_abstract_ths(
                symbol=_symbol(str(parameters["asset"])), indicator="按报告期"
            ),
            _normalize_financials,
        )
    if capability == "market_activity":
        symbol = _symbol(str(parameters["asset"]))
        market = _exchange_symbol(str(parameters["asset"]))[:2]
        # ``akshare`` calls ``requests`` without a timeout and inherits the
        # system proxy, which can block far past the shared deadline. Bound the
        # SDK call and bypass a stale proxy; the guest endpoint stays a fallback
        # only, so a working SDK still keeps its reviewed field validation.
        try:
            with direct_connection_fn():
                frame = ak.stock_individual_fund_flow(stock=symbol, market=market)
        except Exception as exc:  # noqa: BLE001 - fixed SDK boundary.
            error_code = _fund_flow_failure_code(exc)
            log.warning("datahub_fund_flow_sdk_failed", error_code=error_code)
            guest_frame, normalizer = fund_flow_guest_fn(query)
            return guest_frame, replace(
                normalizer,
                attempts=(
                    {**normalizer.attempts[0], "error_code": error_code},
                    *normalizer.attempts[1:],
                ),
            )
        return _slice_activity_frame(frame, query), _FeedNormalizer(
            _normalize_activity,
            "eastmoney",
            ({"upstream": "eastmoney", "endpoint": "akshare_sdk", "status": "snapshot"},),
        )
    raise ProviderError("capability_not_implemented")
