"""Category 1 adapters (market_quotes_indices): daily/minute bars, factors, overview, calendar."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from ...datahub.connections import CredentialStoreError
from ...datahub.contracts import BusinessQuery
from ...datahub.providers import MAX_ROWS, ProviderError, Result
from ...datahub.providers import fetch as _default_datahub_fetch
from ...datahub.providers_market import MarketProvider as _DefaultMarketProvider
from ...datahub.providers_market import MarketProviderError
from ..models import DatasetSyncSpec, LocalRecord, canonical_json_bytes, sha256_hex
from .common import _check_source_readiness as _default_check_source_readiness
from .common import (
    _facade_attr,
    _result_raw_bytes,
    _safe_date_str,
    _safe_float,
    _safe_utc_iso,
    _sina_exchange_symbol,
    _strip_exchange_code,
    _utc_now,
    classify_failure,
)
from .registry import (
    _SHANGHAI_TZ,
    _TINYSOFT_UNVERIFIED_UNITS,
    DEFAULT_BOUNDED_SYMBOLS,
    IngestOutcome,
)


def _bars_units_for_source(spec: DatasetSyncSpec, source: str) -> str:
    if source == "tinysoft":
        return _TINYSOFT_UNVERIFIED_UNITS
    return spec.units_json


def _bars_daily_records_from_result(
    spec: DatasetSyncSpec,
    *,
    source: str,
    symbol: str,
    asset_type: str,
    result: Result,
    ingested_iso: str,
) -> tuple[list[LocalRecord], dict[str, bytes]]:
    raw_bytes = _result_raw_bytes(result, result.rows)
    raw_hash = sha256_hex(raw_bytes)
    payloads = {raw_hash: raw_bytes}
    units_json = _bars_units_for_source(spec, source)
    upstream_id = str((result.metadata or {}).get("upstream_id") or source)
    records: list[LocalRecord] = []
    for row in result.rows:
        day = _safe_date_str(row.get("date") or row.get("trade_date") or row.get("时间"))
        close_val = _safe_float(row.get("close"))
        if close_val is None and row.get("open") is None:
            continue
        extra = {
            k: v
            for k, v in row.items()
            if k
            not in {
                "asset",
                "code",
                "symbol",
                "date",
                "trade_date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "vol",
                "turnover",
                "amount",
                "turnover_rate_pct",
                "adjustment",
            }
        }
        records.append(
            LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="bars_daily",
                source=source,
                upstream_id=upstream_id,
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json=units_json,
                basis="vendor_native",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "symbol": symbol,
                    "trade_date": day,
                    "adjustment": spec.adjustment,
                    "asset_type": asset_type,
                    "open": _safe_float(row.get("open")),
                    "high": _safe_float(row.get("high")),
                    "low": _safe_float(row.get("low")),
                    "close": close_val,
                    "volume": _safe_float(row.get("volume") if "volume" in row else row.get("vol")),
                    "amount": _safe_float(
                        row.get("turnover") if "turnover" in row else row.get("amount")
                    ),
                    "turnover_rate_pct": _safe_float(row.get("turnover_rate_pct")),
                    "extra_json": extra,
                },
            )
        )
    return records, payloads


def _json_safe_df_value(value: Any) -> Any:
    """Normalize pandas/numpy scalars, NaN/Inf, and naive Timestamps before JSON/LocalRecord."""
    if value is None:
        return None
    if type(value).__name__ == "NaTType":
        return None
    if hasattr(value, "to_pydatetime") and callable(value.to_pydatetime):
        value = value.to_pydatetime()
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=_SHANGHAI_TZ) if value.tzinfo is None else value
        return dt.astimezone(UTC).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "item") and callable(value.item):
        value = value.item()
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return value
    return str(value)


def _fetch_akshare_minute_sync(
    *,
    symbol: str,
    asset_type: str,
    cycle: str,
    adjustment: str,
    start_date: str,
    end_date: str,
    ak_sdk: Any = None,
) -> tuple[list[dict[str, Any]], bytes, str]:
    if ak_sdk is None:
        import akshare as ak_sdk  # type: ignore[no-redef]

    period = cycle.removesuffix("m")
    code = _strip_exchange_code(symbol)
    start_dt = f"{start_date} 09:30:00"
    end_dt = f"{end_date} 15:00:00"
    adj = "" if adjustment == "none" else adjustment
    upstream = "akshare:stock_zh_a_hist_min_em"

    frame = None
    if asset_type == "etf":
        upstream = "akshare:fund_etf_hist_min_em"
        frame = ak_sdk.fund_etf_hist_min_em(
            symbol=code,
            start_date=start_dt,
            end_date=end_dt,
            period=period,
            adjust=adj,
        )
    else:
        try:
            frame = ak_sdk.stock_zh_a_hist_min_em(
                symbol=code,
                start_date=start_dt,
                end_date=end_dt,
                period=period,
                adjust=adj,
            )
        except Exception:  # noqa: BLE001 - AKShare SDK raises varied HTTP/JSON errors across feeds
            upstream = "akshare:stock_zh_a_minute"
            frame = ak_sdk.stock_zh_a_minute(
                symbol=_sina_exchange_symbol(symbol),
                period=period,
                adjust=adj,
            )

    raw_rows = frame.to_dict(orient="records") if hasattr(frame, "to_dict") else list(frame or [])
    if len(raw_rows) > MAX_ROWS:
        raw_rows = raw_rows[-MAX_ROWS:]
    rows = [
        {str(key): _json_safe_df_value(val) for key, val in row.items()}
        for row in raw_rows
        if isinstance(row, dict)
    ]
    raw_bytes = canonical_json_bytes({"upstream": upstream, "rows": rows})
    return rows, raw_bytes, upstream


async def _ingest_bars_minute(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    start_date: str,
    end_date: str,
    connections: Any = None,
    ak_sdk: Any = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    check_readiness = _facade_attr("_check_source_readiness", _default_check_source_readiness)
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    blocked = check_readiness(source, connections)
    if blocked is not None:
        status, code, msg = blocked
        return IngestOutcome(
            status=status, scope_key=",".join(items) or "*", error_code=code, error_message=msg
        )

    asset_type = "etf" if "etf_" in spec.dataset_id else "stock"
    cycle = spec.frequency
    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None

    for symbol in items:
        if source == "tinysoft":
            q = BusinessQuery(
                capability="market_bars",
                source="tinysoft",
                parameters={
                    "asset": symbol,
                    "asset_type": asset_type,
                    "start_date": start_date,
                    "end_date": end_date,
                    "frequency": cycle,
                    "adjustment": spec.adjustment,
                },
            )
            res = await datahub_fetch(q, connections=connections)
            if res.status == "failed":
                last_err = classify_failure("tinysoft", None, limitations=res.limitations)
                if len(items) == 1:
                    return IngestOutcome(
                        status=last_err[0],
                        scope_key=symbol,
                        error_code=last_err[1],
                        error_message=last_err[2],
                    )
                partial = True
                continue
            raw_bytes = _result_raw_bytes(res, res.rows)
            raw_hash = sha256_hex(raw_bytes)
            all_payloads[raw_hash] = raw_bytes
            units_json = _TINYSOFT_UNVERIFIED_UNITS
            upstream = "tinysoft:get_market_data"
            rows = res.rows
        else:
            try:
                rows, raw_bytes, upstream = await asyncio.to_thread(
                    _fetch_akshare_minute_sync,
                    symbol=symbol,
                    asset_type=asset_type,
                    cycle=cycle,
                    adjustment=spec.adjustment,
                    start_date=start_date,
                    end_date=end_date,
                    ak_sdk=ak_sdk,
                )
            except Exception as exc:  # noqa: BLE001 - AKShare SDK boundary
                last_err = classify_failure("akshare_minute", exc)
                if len(items) == 1:
                    return IngestOutcome(
                        status=last_err[0],
                        scope_key=symbol,
                        error_code=last_err[1],
                        error_message=last_err[2],
                    )
                partial = True
                continue
            raw_hash = sha256_hex(raw_bytes)
            all_payloads[raw_hash] = raw_bytes
            units_json = spec.units_json

        for row in rows:
            ts_raw = row.get("bar_ts") or row.get("时间") or row.get("day") or row.get("date")
            bar_ts = _safe_utc_iso(ts_raw, assume_tz=_SHANGHAI_TZ)
            if bar_ts is None:
                continue
            bar_day = datetime.fromisoformat(bar_ts).astimezone(_SHANGHAI_TZ).date().isoformat()
            if bar_day < start_date or bar_day > end_date:
                continue
            close_val = _safe_float(row.get("close") if "close" in row else row.get("收盘"))
            if close_val is None:
                continue
            all_records.append(
                LocalRecord(
                    dataset_id=spec.dataset_id,
                    table_name="bars_minute",
                    source=source,
                    upstream_id=upstream,
                    raw_hash=raw_hash,
                    ingested_at=ingested_iso,
                    units_json=units_json,
                    basis="vendor_native",
                    available_at=None,
                    historical_pit_verified=0,
                    fields={
                        "symbol": symbol,
                        "bar_ts": bar_ts,
                        "cycle": cycle,
                        "adjustment": spec.adjustment,
                        "trade_date": bar_day,
                        "open": _safe_float(row.get("open") if "open" in row else row.get("开盘")),
                        "high": _safe_float(row.get("high") if "high" in row else row.get("最高")),
                        "low": _safe_float(row.get("low") if "low" in row else row.get("最低")),
                        "close": close_val,
                        "volume": _safe_float(
                            row.get("volume")
                            if "volume" in row
                            else row.get("vol", row.get("成交量"))
                        ),
                        "amount": _safe_float(
                            row.get("amount") if "amount" in row else row.get("成交额")
                        ),
                        "vwap": _safe_float(row.get("vwap") if "vwap" in row else row.get("均价")),
                        "quality_flags_json": {"source_upstream": upstream},
                    },
                )
            )

    scope_key = items[0] if len(items) == 1 else "*"
    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key=scope_key,
            error_code=last_err[1],
            error_message=last_err[2],
        )
    status = "partial" if partial else ("succeeded" if all_records else "unchanged")
    return IngestOutcome(
        status=status,
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=scope_key,
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )


async def _ingest_bars_daily(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    start_date: str,
    end_date: str,
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    check_readiness = _facade_attr("_check_source_readiness", _default_check_source_readiness)
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    blocked = check_readiness(source, connections)
    if blocked is not None:
        return IngestOutcome(
            status=blocked[0],
            scope_key=items[0] if len(items) == 1 else "*",
            error_code=blocked[1],
            error_message=blocked[2],
        )

    asset_type = (
        "etf"
        if "etf_" in spec.dataset_id
        else ("index" if "index_" in spec.dataset_id else "stock")
    )
    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None

    # Wind enforces a 60-day history window; baostock/ext_finance_mcp only support adjustment="none".
    eff_start = start_date
    if source == "wind":
        end_dt = date.fromisoformat(end_date)
        min_start = (end_dt - timedelta(days=59)).isoformat()
        eff_start = max(eff_start, min_start)

    for symbol in items:
        try:
            q = BusinessQuery(
                capability="market_bars",
                source=source,
                parameters={
                    "asset": symbol,
                    "asset_type": asset_type,
                    "start_date": eff_start,
                    "end_date": end_date,
                    "frequency": "daily",
                    "adjustment": spec.adjustment,
                },
            )
            res = await datahub_fetch(q, transport=transport, connections=connections)
        except (
            ProviderError,
            CredentialStoreError,
            httpx.HTTPError,
            TimeoutError,
            ValueError,
        ) as exc:
            last_err = classify_failure(source, exc)
            if len(items) == 1:
                return IngestOutcome(
                    status=last_err[0],
                    scope_key=symbol,
                    error_code=last_err[1],
                    error_message=last_err[2],
                )
            partial = True
            continue

        if res.status == "failed":
            last_err = classify_failure(source, None, limitations=res.limitations)
            if len(items) == 1:
                return IngestOutcome(
                    status=last_err[0],
                    scope_key=symbol,
                    error_code=last_err[1],
                    error_message=last_err[2],
                )
            partial = True
            continue

        recs, payloads = _bars_daily_records_from_result(
            spec,
            source=source,
            symbol=symbol,
            asset_type=asset_type,
            result=res,
            ingested_iso=ingested_iso,
        )
        all_records.extend(recs)
        all_payloads.update(payloads)
        if res.status == "partial":
            partial = True

    scope_key = items[0] if len(items) == 1 else "*"
    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key=scope_key,
            error_code=last_err[1],
            error_message=last_err[2],
        )
    status = "partial" if partial else ("succeeded" if all_records else "unchanged")
    return IngestOutcome(
        status=status,
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=scope_key,
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )


async def _ingest_adjustment_factors(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    start_date: str,
    end_date: str,
    connections: Any = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    check_readiness = _facade_attr("_check_source_readiness", _default_check_source_readiness)
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    blocked = check_readiness(source, connections)
    if blocked is not None:
        return IngestOutcome(
            status=blocked[0],
            scope_key=items[0] if len(items) == 1 else "*",
            error_code=blocked[1],
            error_message=blocked[2],
        )

    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    dates = [end_date] if start_date == end_date else [start_date, end_date]
    def_sha = sha256_hex(b"tinysoft:adjustment_factors:v1")

    for symbol in items:
        q = BusinessQuery(
            capability="factor_macro",
            source=source,
            parameters={"series": "adjustment_factors", "assets": [symbol], "dates": dates},
        )
        res = await datahub_fetch(q, connections=connections)
        if res.status == "failed":
            err = classify_failure(source, None, limitations=res.limitations)
            return IngestOutcome(
                status=err[0],
                scope_key=symbol,
                error_code=err[1],
                error_message=err[2],
            )
        raw_bytes = _result_raw_bytes(res, res.rows)
        raw_hash = sha256_hex(raw_bytes)
        all_payloads[raw_hash] = raw_bytes
        for row in res.rows:
            factor_val = _safe_float(row.get("factor"))
            if factor_val is None:
                continue
            all_records.append(
                LocalRecord(
                    dataset_id=spec.dataset_id,
                    table_name="adjustment_factors",
                    source=source,
                    upstream_id=f"{source}:adjustment_factors",
                    raw_hash=raw_hash,
                    ingested_at=ingested_iso,
                    units_json=spec.units_json,
                    basis="derived_reference",
                    available_at=None,
                    historical_pit_verified=0,
                    fields={
                        "symbol": symbol,
                        "trade_date": _safe_date_str(row.get("date"), fallback=end_date),
                        "factor_contract": str(
                            (res.metadata or {}).get("adjustment_contract", {}).get("version")
                            or "tinysoft_hfq_v1"
                        ),
                        "listing_date": row.get("listing_date"),
                        "factor": factor_val,
                        "definition_sha256": def_sha,
                        "extra_json": row,
                    },
                )
            )
    return IngestOutcome(
        status="succeeded" if all_records else "unchanged",
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=items[0] if len(items) == 1 else "*",
    )


async def _ingest_market_overview(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    market_provider_cls = _facade_attr("MarketProvider", _DefaultMarketProvider)
    if source == "akshare":
        q = BusinessQuery(
            capability="market_snapshot",
            source="akshare",
            parameters={"assets": list(DEFAULT_BOUNDED_SYMBOLS), "asset_type": "stock"},
        )
        res = await datahub_fetch(q, transport=transport, connections=connections)
        if res.status == "failed":
            err = classify_failure("akshare", None, limitations=res.limitations)
            return IngestOutcome(
                status=err[0], scope_key="*", error_code=err[1], error_message=err[2]
            )
        ingested_iso = _utc_now(clock).isoformat()
        raw_bytes = _result_raw_bytes(res, res.rows)
        raw_hash = sha256_hex(raw_bytes)
        b_date = _safe_date_str(res.as_of, fallback=ingested_iso[:10])
        recs = [
            LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="market_snapshots",
                source="akshare",
                upstream_id="akshare:market_snapshot",
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json=spec.units_json,
                basis="first_observed",
                available_at=None,
                historical_pit_verified=0,
                fields={
                    "snapshot_key": "akshare_spot",
                    "business_date": _safe_date_str(row.get("as_of"), fallback=b_date),
                    "item_key": str(row.get("asset") or idx),
                    "snapshot_id": raw_hash[:16],
                    "payload_json": row,
                },
            )
            for idx, row in enumerate(res.rows)
        ]
        return IngestOutcome(
            status="succeeded" if recs else "unchanged",
            records=recs,
            raw_payloads={raw_hash: raw_bytes},
            scope_key="*",
        )

    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None

    async with market_provider_cls(transport=transport) as provider:
        for item in items:
            if item.startswith("indices:"):
                section, index_set = "indices", item.split(":", 1)[1]
                kind, period = "industry", "today"
            elif item.startswith("flows:"):
                parts = item.split(":")
                section = "flows"
                kind = parts[1] if len(parts) > 1 else "industry"
                period = parts[2] if len(parts) > 2 else "today"
                index_set = "core-v1"
            else:
                section, index_set, kind, period = item, "core-v1", "industry", "today"

            try:
                snap = await provider.fetch(section, kind=kind, period=period, index_set=index_set)
            except (MarketProviderError, httpx.HTTPError, TimeoutError, ValueError) as exc:
                last_err = classify_failure("eastmoney", exc)
                partial = True
                continue

            raw_bytes = canonical_json_bytes(snap)
            raw_hash = sha256_hex(raw_bytes)
            all_payloads[raw_hash] = raw_bytes
            snap_id = str(snap.get("snapshot_id") or raw_hash[:16])
            b_date = _safe_date_str(
                snap.get("quote_trade_date") or snap.get("as_of") or snap.get("retrieved_at"),
                fallback=ingested_iso[:10],
            )
            rows = snap.get("rows") or []
            if not rows and snap.get("summary"):
                rows = [{"summary": snap["summary"]}]
            for idx, row in enumerate(rows):
                item_key = str(
                    row.get("asset")
                    or row.get("board_id")
                    or row.get("index_id")
                    or row.get("code")
                    or f"row_{idx}"
                )
                row_date = _safe_date_str(row.get("as_of"), fallback=b_date)
                all_records.append(
                    LocalRecord(
                        dataset_id=spec.dataset_id,
                        table_name="market_snapshots",
                        source=source,
                        upstream_id=f"eastmoney:{item}",
                        raw_hash=raw_hash,
                        ingested_at=ingested_iso,
                        units_json=spec.units_json,
                        basis="first_observed",
                        available_at=None,
                        historical_pit_verified=0,
                        fields={
                            "snapshot_key": item,
                            "business_date": row_date,
                            "item_key": item_key,
                            "snapshot_id": snap_id,
                            "payload_json": row,
                        },
                    )
                )

    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key="*",
            error_code=last_err[1],
            error_message=last_err[2],
        )
    return IngestOutcome(
        status="partial" if partial else ("succeeded" if all_records else "unchanged"),
        records=all_records,
        raw_payloads=all_payloads,
        scope_key="*",
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )


async def _ingest_trading_calendar(
    spec: DatasetSyncSpec,
    *,
    source: str,
    start_date: str,
    end_date: str,
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    check_readiness = _facade_attr("_check_source_readiness", _default_check_source_readiness)
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    blocked = check_readiness(source, connections)
    if blocked is not None:
        return IngestOutcome(
            status=blocked[0], scope_key="CN", error_code=blocked[1], error_message=blocked[2]
        )

    q = BusinessQuery(
        capability="trading_calendar",
        source=source,
        parameters={"market": "CN", "start_date": start_date, "end_date": end_date},
    )
    res = await datahub_fetch(q, transport=transport, connections=connections)
    if res.status == "failed":
        err = classify_failure(source, None, limitations=res.limitations)
        return IngestOutcome(status=err[0], scope_key="CN", error_code=err[1], error_message=err[2])

    ingested_iso = _utc_now(clock).isoformat()
    raw_bytes = _result_raw_bytes(res, res.rows)
    raw_hash = sha256_hex(raw_bytes)
    records: list[LocalRecord] = []
    for row in res.rows:
        day_raw = row.get("date") or row.get("calendar_date") or row.get("trade_date")
        if day_raw is None:
            continue
        day = _safe_date_str(day_raw)
        is_open = row.get("is_trading_day")
        if is_open is None:
            is_open = row.get("is_open", 1)
        is_open_int = 1 if bool(is_open) and str(is_open) not in {"0", "false", "False"} else 0
        records.append(
            LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="trading_calendar",
                source=source,
                upstream_id=f"{source}:trading_calendar",
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json=spec.units_json,
                basis="official_release",
                available_at=None,
                historical_pit_verified=0,
                fields={"market": "CN", "trade_date": day, "is_trading_day": is_open_int},
            )
        )
    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads={raw_hash: raw_bytes},
        scope_key="CN",
    )
