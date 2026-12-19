"""Read authorized HK index metadata and unadjusted daily observations."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from core.observability import get_logger

from .gjresearch_equities import read_pages
from .overseas_indices import _date, gj_index_catalog_args, gj_index_code, gj_index_daily_args
from .providers import ProviderError, numeric

log = get_logger(__name__)


async def fetch_index_data(query, result, call):
    p = query.parameters
    symbol = p.get("asset") or p.get("index")
    dataset = "daily" if query.capability == "market_bars" else p.get("dataset")
    if (
        dataset not in ("daily", "quotes", "basicinfo")
        or p.get("frequency", "daily") != "daily"
        or p.get("adjustment", "none") != "none"
        or {"count", "issusp", "afdate", "aftime"} & p.keys()
    ):
        raise ProviderError("gjresearch_index_dataset_unsupported")
    if symbol in ("NASDAQ", "SP500", "DJI") or str(symbol).endswith(".GI"):
        raise ProviderError("gjresearch_us_index_unavailable")
    result.metadata = {
        "tables": [],
        "asset": symbol,
        "historical_point_in_time": False,
        "formal_backtest_eligible": False,
    }
    result.limitations = ["historical_pit_not_verified"]
    catalog = []
    try:
        code = gj_index_code(symbol)
    except ProviderError as exc:
        if str(exc) != "gjresearch_index_unknown":
            raise
        code = None
    if not code or dataset == "basicinfo":
        catalog = await read_pages(call, result, gj_index_catalog_args())
        code = gj_index_code(symbol, catalog)
    result.metadata["source_symbol"] = code
    if dataset == "basicinfo":
        rows = [
            dict(r, asset=symbol, name=r.get("SYMBOL_NAME"))
            for r in catalog
            if r.get("INDEX_CODE") == code
        ]
        if not rows:
            result.limitations.append("gjresearch_index_description_missing")
    else:
        if dataset == "quotes":
            now = datetime.now(ZoneInfo("Asia/Hong_Kong"))
            end = now.date() - timedelta(days=int(now.time() < time(16, 20)))
            start = end - timedelta(days=21)
            result.limitations.append("daily_close_not_realtime")
        else:
            start, end = _date(p.get("start_date")), _date(p.get("end_date"))
        args = gj_index_daily_args(symbol, start.isoformat(), end.isoformat(), catalog=catalog)
        args.pop("limit")
        args["batch_size"] = 500
        data = await read_pages(call, result, args, ("INDEX_CODE", code))
        series = {}
        for r in data:
            day = _date(r.get("TRADE_DATE"))
            if day in series or not start <= day <= end:
                raise ProviderError("gjresearch_trade_date_mismatch")
            prices = {
                k: numeric(r.get(k.upper()), required=k == "close")
                for k in ("open", "high", "low", "close")
            }
            series[day] = {
                **r,
                **prices,
                "asset": symbol,
                "date": day.isoformat(),
                "trade_date": day.isoformat(),
                "quote_trade_date": day.isoformat(),
                "market": "HK",
                "previous_close": numeric(r.get("PRE_CLOSE")),
                "change": numeric(r.get("PRICE_CHANGE")),
                "currency": r.get("CURRENCY_CODE"),
                "price": prices["close"],
                "pre_close": numeric(r.get("PRE_CLOSE")),
                "change_pct": numeric(r.get("PRICE_PCTCHANGE")),
                "volume": numeric(r.get("VOLUME")),
                "amount": numeric(r.get("AMOUNT")),
                "realtime": False,
            }
        rows = [series[d] for d in sorted(series)]
        if dataset == "quotes":
            rows = rows[-1:]
            result.missing = [f for f in p.get("fields", []) if not rows or rows[0].get(f) is None]
        incomplete = [
            field for field in ("open", "high", "low") if any(row[field] is None for row in rows)
        ]
        if incomplete:
            result.missing = list(dict.fromkeys([*result.missing, *incomplete]))
            result.limitations.append("index_incomplete_ohlc")
        result.limitations.append("index_volume_amount_units_unverified")
        result.metadata.update(frequency="daily", adjustment="none", realtime=False)
    result.rows = rows
    result.provider_total = len(rows)
    result.pagination_complete = True
    result.status = ("partial" if result.missing else "snapshot") if rows else "empty"
    log.info("gjresearch_index_read", dataset=dataset, rows=len(rows), status=result.status)
    return result
