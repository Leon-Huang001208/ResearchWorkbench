"""Tencent raw equity day bars. Never infer a US exchange from the ticker."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.observability import get_logger

from .providers import ProviderError, json_payload, numeric, response_bytes

log = get_logger(__name__)
_SYMBOL = re.compile(r"(?:[0-9]{5}\.HK|[A-Z][A-Z0-9]*(?:[.-][A-Z0-9]+)*\.US)")


def supports(params):
    asset = params.get("asset")
    return (
        isinstance(asset, str)
        and len(asset) <= 19
        and _SYMBOL.fullmatch(asset) is not None
        and params.get("asset_type") == "stock"
        and params.get("adjustment") == "none"
        and params.get("frequency") in ("daily", "day", "1d")
        and not set(params).difference(
            {"asset", "asset_type", "adjustment", "frequency", "start_date", "end_date"}
        )
    )


async def _read(client, result, url, symbol, window):
    raw = await response_bytes(
        client, result, url, {"param": f"{symbol},day,{window}"}, result.source_url
    )
    payload = json_payload(raw)
    try:
        if payload["code"] != 0 or set(payload["data"]) != {symbol}:
            raise ProviderError("stock_identity_mismatch")
        data = payload["data"][symbol]
        qt = data["qt"][symbol]
        if (
            not isinstance(qt, list)
            or not isinstance(qt[2], str)
            or not isinstance(data["day"], list)
        ):
            raise ProviderError("invalid_tencent_schema")
        return qt, data["day"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ProviderError("invalid_tencent_schema") from exc


def _valid_hk_note(note, trading_day):
    fields = {"cqr", "FHcontent", "HGcontent", "paixiri", "hgcgContent", "ggContent"}
    if not isinstance(note, dict) or note.keys() != fields:
        return False
    if note["cqr"] != trading_day or not all(isinstance(v, str) for v in note.values()):
        return False
    payout = note["paixiri"]
    try:
        return not payout or date.fromisoformat(payout).isoformat() == payout
    except ValueError:
        return False


def _parse(bar, previous, today, *, hk):
    if hk and isinstance(bar, list) and len(bar) == 7 and _valid_hk_note(bar[6], bar[0]):
        bar = bar[:6]
    if not isinstance(bar, list) or len(bar) != 6 or not isinstance(bar[0], str):
        raise ProviderError("invalid_series_shape")
    try:
        day = date.fromisoformat(bar[0])
    except ValueError as exc:
        raise ProviderError("invalid_date") from exc
    if day.isoformat() != bar[0] or day <= previous or day > today:
        raise ProviderError("invalid_series_dates")
    op, close, high, low, volume = (numeric(item, required=True) for item in bar[1:])
    if low <= 0 or low > min(op, close) or high < max(op, close) or volume < 0:
        raise ProviderError("invalid_ohlcv")
    return day, {
        "date": bar[0],
        "open": op,
        "close": close,
        "high": high,
        "low": low,
        "volume": volume,
    }


async def fetch_stock(client, result, query, url):
    params = query.parameters
    if not supports(params) or query.as_of is not None or query.required_semantics is not None:
        raise ProviderError("data_not_equivalent")
    try:
        start, end = (date.fromisoformat(params[key]) for key in ("start_date", "end_date"))
    except (ValueError, KeyError, TypeError) as exc:
        raise ProviderError("invalid_date_range") from exc
    if end < start or (end - start).days > 3653:
        raise ProviderError("invalid_date_range")
    asset = params["asset"]
    ticker, market = asset.rsplit(".", 1)
    hk = market == "HK"
    zone = ZoneInfo("Asia/Hong_Kong" if hk else "America/New_York")
    now = datetime.now(zone)
    if end > now.date():
        raise ProviderError("invalid_date_range")
    symbol = market.lower() + ticker
    if not hk:
        qt, _ = await _read(client, result, url, symbol, ",,1")
        if not re.fullmatch(re.escape(ticker) + r"\.(?:N|OQ|A|P|K)", qt[2]):
            raise ProviderError("stock_identity_mismatch")
        symbol = "us" + qt[2]
    rows = []
    previous = date.min
    cursor = start
    currency = None
    partial = False
    while cursor <= end:
        stop = min(cursor + timedelta(days=364), end)
        qt, bars = await _read(client, result, url, symbol, f"{cursor},{stop},600")
        if qt[2] != symbol[2:] or len(qt) <= (75 if hk else 35):
            raise ProviderError("stock_identity_mismatch")
        unit = qt[75 if hk else 35]
        if unit not in (("HKD", "CNY", "USD") if hk else ("USD",)) or (
            currency and currency != unit
        ):
            raise ProviderError("currency_mismatch")
        currency = unit
        for bar in bars:
            day, row = _parse(bar, previous, now.date(), hk=hk)
            if not cursor <= day <= stop:
                raise ProviderError("invalid_series_dates")
            previous = day
            if day == now.date() and now.time() < time(16, 20):
                partial = True
                continue
            rows.append(dict(row, asset=asset, currency=currency, adjustment="none"))
        cursor = stop + timedelta(days=1)
    result.rows = rows
    result.pagination_complete = True
    result.provider_total = len(rows)
    result.status = "complete" if rows else "empty"
    result.as_of = now.isoformat(timespec="seconds")
    result.fields = {
        k: {"unit": None, "currency": currency if k in ("open", "high", "low", "close") else None}
        for k in (rows[0] if rows else {})
    }
    result.metadata = {
        "asset": asset,
        "source": "tencent",
        "source_symbol": symbol,
        "timezone": zone.key,
        "currency": currency,
        "adjustment": "none",
        "volume_unit": None,
        "delayed": True if qt[0] == "delay" else None,
        "trade_date": rows[-1]["date"] if rows else None,
        "partial_day_excluded": partial,
    }
    result.limitations = [
        "腾讯公开日线仅供个人参考，成交量沿用来源单位，未认证历史 PIT 或连续交易日覆盖。"
    ]
    log.info("datahub_tencent_stock_read", market=market, rows=len(rows))
    return result
