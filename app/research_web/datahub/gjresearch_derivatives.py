"""Read authorized GJ-Research SGE precious-metal spot, domestic futures, and exchange bond data."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from core.observability import get_logger

from .gjresearch_equities import read_pages
from .providers import MAX_ROWS, ProviderError, numeric

log = get_logger(__name__)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_COMPACT_DATE_RE = re.compile(r"^\d{8}$")
_BOND_SYMBOL_RE = re.compile(r"^(?:(\d{6})\.(SH|SZ)|(SH|SZ)(\d{6}))$", re.IGNORECASE)
_SGE_RAW_CODE_RE = re.compile(r"^sge[A-Za-z0-9()+._-]{1,29}$", re.IGNORECASE)
_FUTURES_EXACT_RE = re.compile(r"^([A-Z]{1,3})(\d{3,4})(?:\.[A-Z]{2,5})?$")
_FUTURES_CONTI_RE = re.compile(r"^([A-Z]{1,3})(?:0|M|88|99)?(?:\.[A-Z]{2,5})?$")
_GJ_NATIVE_FUTURES_RE = re.compile(r"^(shf|dce|czc|ine|gfe|cfe)[A-Za-z0-9_]+$")

# Canonical SGE spot symbols -> (GJ SPOT_CODE, display name, price unit)
SGE_SPOT_CATALOG: dict[str, tuple[str, str, str]] = {
    "AU9999": ("sgeAu9999", "黄金现货 AU9999", "元/克"),
    "AU99.99": ("sgeAu9999", "黄金现货 AU9999", "元/克"),
    "SGEAU9999": ("sgeAu9999", "黄金现货 AU9999", "元/克"),
    "AUTD": ("sgeAu(T+D)", "黄金延期 Au(T+D)", "元/克"),
    "AU(T+D)": ("sgeAu(T+D)", "黄金延期 Au(T+D)", "元/克"),
    "SGEAU(T+D)": ("sgeAu(T+D)", "黄金延期 Au(T+D)", "元/克"),
    "MAUTD": ("sgemAu(T+D)", "迷你黄金延期 mAu(T+D)", "元/克"),
    "MAU(T+D)": ("sgemAu(T+D)", "迷你黄金延期 mAu(T+D)", "元/克"),
    "SGEMAU(T+D)": ("sgemAu(T+D)", "迷你黄金延期 mAu(T+D)", "元/克"),
    "SHAU": ("sgeSHAU", "上海金 SHAU", "元/克"),
    "SGESHAU": ("sgeSHAU", "上海金 SHAU", "元/克"),
    "PT9995": ("sgePt9995", "铂金现货 PT9995", "元/克"),
    "PT99.95": ("sgePt9995", "铂金现货 PT9995", "元/克"),
    "SGEPT9995": ("sgePt9995", "铂金现货 PT9995", "元/克"),
    "IAU9999": ("sgeiAu9999", "国际板黄金 iAu9999", "元/克"),
    "SGEIAU9999": ("sgeiAu9999", "国际板黄金 iAu9999", "元/克"),
    "AU9995": ("sgeAu9995", "黄金现货 AU9995", "元/克"),
    "SGEAU9995": ("sgeAu9995", "黄金现货 AU9995", "元/克"),
    "AGTD": ("sgeAg(T+D)", "白银延期 Ag(T+D)", "元/千克"),
    "AG(T+D)": ("sgeAg(T+D)", "白银延期 Ag(T+D)", "元/千克"),
    "SGEAG(T+D)": ("sgeAg(T+D)", "白银延期 Ag(T+D)", "元/千克"),
}

# Standard contract root -> (exchange prefix, display name, table_kind)
FUTURES_ROOT_SPECS: dict[str, tuple[str, str, str]] = {
    # SHFE / INE / DCE / CZCE / GFEX Commodity Futures
    "AU": ("shf", "沪金主连", "commodity"),
    "AG": ("shf", "沪银主连", "commodity"),
    "CU": ("shf", "沪铜主连", "commodity"),
    "AL": ("shf", "沪铝主连", "commodity"),
    "ZN": ("shf", "沪锌主连", "commodity"),
    "NI": ("shf", "沪镍主连", "commodity"),
    "SN": ("shf", "沪锡主连", "commodity"),
    "RB": ("shf", "螺纹钢主连", "commodity"),
    "HC": ("shf", "热卷主连", "commodity"),
    "FU": ("shf", "燃油主连", "commodity"),
    "BU": ("shf", "沥青主连", "commodity"),
    "RU": ("shf", "橡胶主连", "commodity"),
    "SC": ("ine", "原油主连", "commodity"),
    "EC": ("ine", "集运欧线主连", "commodity"),
    "I": ("dce", "铁矿石主连", "commodity"),
    "J": ("dce", "焦炭主连", "commodity"),
    "JM": ("dce", "焦煤主连", "commodity"),
    "M": ("dce", "豆粕主连", "commodity"),
    "Y": ("dce", "豆油主连", "commodity"),
    "P": ("dce", "棕榈油主连", "commodity"),
    "C": ("dce", "玉米主连", "commodity"),
    "LH": ("dce", "生猪主连", "commodity"),
    "PP": ("dce", "聚丙烯主连", "commodity"),
    "V": ("dce", "PVC主连", "commodity"),
    "EG": ("dce", "乙二醇主连", "commodity"),
    "EB": ("dce", "苯乙烯主连", "commodity"),
    "TA": ("czc", "PTA主连", "commodity"),
    "MA": ("czc", "甲醇主连", "commodity"),
    "FG": ("czc", "玻璃主连", "commodity"),
    "SA": ("czc", "纯碱主连", "commodity"),
    "SR": ("czc", "白糖主连", "commodity"),
    "CF": ("czc", "棉花主连", "commodity"),
    "LC": ("gfe", "碳酸锂主连", "commodity"),
    "SI": ("gfe", "工业硅主连", "commodity"),
    "PS": ("gfe", "多晶硅主连", "commodity"),
    # CFFEX Equity Index Futures
    "IF": ("cfe", "沪深300期指主连", "index"),
    "IH": ("cfe", "上证50期指主连", "index"),
    "IC": ("cfe", "中证500期指主连", "index"),
    "IM": ("cfe", "中证1000期指主连", "index"),
    # CFFEX Treasury Bond Futures
    "TL": ("cfe", "30年期国债主连", "bond"),
    "T": ("cfe", "10年期国债主连", "bond"),
    "TF": ("cfe", "5年期国债主连", "bond"),
    "TS": ("cfe", "2年期国债主连", "bond"),
}

_SPOT_FIELDS = [
    "SPOT_CODE",
    "TRADE_DATE",
    "OPEN",
    "HIGH",
    "LOW",
    "CLOSE",
    "AVG_PRICE",
    "VOLUME",
    "AMOUNT",
    "SETTLE_PRICE",
    "PCT_CHG",
]
_FUTURES_COMMON_FIELDS = [
    "TRADE_DATE",
    "PRE_SETTLE_PRICE",
    "OPEN",
    "HIGH",
    "LOW",
    "CLOSE",
    "SETTLE_PRICE",
    "VOLUME",
    "AMOUNT",
    "INVENTORY",
    "PRICE_CHANGE",
    "FS_TYPE",
]
_BOND_DAILY_FIELDS = [
    "BOND_CODE",
    "TRADE_DATE",
    "CURRENCY_CODE",
    "PRE_CLOSE",
    "OPEN",
    "HIGH",
    "LOW",
    "CLOSE",
    "PRICE_CHANGE",
    "PRICE_PCTCHANGE",
    "VOLUME",
    "AMOUNT",
    "AVG_PRICE",
    "TRADE_STATUS",
]
_BOND_DESC_FIELDS = [
    "BOND_CODE",
    "SYMBOL_NAME",
    "FULL_NAME",
    "EXCHANGE_MKT_CODE",
    "ISSUER",
    "LIST_DATE",
    "DELIST_DATE",
    "MATURITY_DATE",
    "COUPON_RATE",
    "CURRENCY_CODE",
    "BOND_PAR",
]
_CB_VAL_FIELDS = [
    "BOND_CODE",
    "TRADE_DATE",
    "CONV_VALUE_ANAL",
    "CONVPREMIUM_ANAL",
    "CONVPREMIUMRATIO_ANAL",
    "CONV_PRICE_ANAL",
    "CONVRATIO_ANAL",
    "YTM_ANAL",
    "STRB_VALUE_ANAL",
    "PTM_ANAL",
]


def _compact_date(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if _ISO_DATE_RE.fullmatch(text):
        return text.replace("-", "")
    if _COMPACT_DATE_RE.fullmatch(text):
        return text
    raise ProviderError("gjresearch_date_invalid")


def _iso_date(raw: object) -> str:
    text = str(raw or "").strip()
    if _COMPACT_DATE_RE.fullmatch(text):
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    if _ISO_DATE_RE.fullmatch(text):
        return text
    raise ProviderError("gjresearch_trade_date_invalid")


def _default_date_window(start_raw: object, end_raw: object) -> tuple[str, str]:
    end = _compact_date(end_raw) or date.today().strftime("%Y%m%d")
    if start_raw is not None:
        start = _compact_date(start_raw) or end
    else:
        end_dt = date.fromisoformat(_iso_date(end))
        start = (end_dt - timedelta(days=180)).strftime("%Y%m%d")
    if start > end:
        raise ProviderError("gjresearch_date_range_invalid")
    return start, end


def resolve_sge_spot(asset: object) -> tuple[str, str, str, str]:
    """Return (canonical_symbol, gj_spot_code, display_name, price_unit)."""
    raw = str(asset or "").strip()
    if not raw:
        raise ProviderError("gjresearch_spot_code_required")
    key = raw.upper().removesuffix(".SGE")
    hit = SGE_SPOT_CATALOG.get(key)
    if hit is not None:
        canonical = key.replace("SGE", "", 1) if key.startswith("SGE") and len(key) > 3 else key
        canonical = {
            "AU99.99": "AU9999",
            "AU(T+D)": "AUTD",
            "MAU(T+D)": "MAUTD",
            "PT99.95": "PT9995",
            "AG(T+D)": "AGTD",
        }.get(canonical, canonical)
        return canonical, hit[0], hit[1], hit[2]
    if _SGE_RAW_CODE_RE.fullmatch(raw):
        return raw, raw, raw, "元/克"
    raise ProviderError("gjresearch_spot_code_unsupported")


def resolve_futures_contract(asset: object) -> tuple[str, str, str, str, str]:
    """Return (canonical_symbol, gj_code, table, code_col, display_name)."""
    raw = str(asset or "").strip()
    if not raw:
        raise ProviderError("gjresearch_futures_code_required")
    if _GJ_NATIVE_FUTURES_RE.fullmatch(raw):
        prefix = raw[:3].lower()
        body = raw[3:].upper()
        root = re.match(r"^([A-Z]{1,3})", body)
        root_key = root.group(1) if root else body
        spec = FUTURES_ROOT_SPECS.get(root_key)
        kind = (
            spec[2]
            if spec
            else (
                "index"
                if prefix == "cfe" and root_key in {"IF", "IH", "IC", "IM"}
                else "bond" if prefix == "cfe" else "commodity"
            )
        )
        table, col = _futures_table_and_col(kind)
        return raw, raw, table, col, (spec[1] if spec else raw)

    upper = raw.upper()
    exact_match = _FUTURES_EXACT_RE.fullmatch(upper)
    if exact_match:
        root_key, ym = exact_match.group(1), exact_match.group(2)
        spec = FUTURES_ROOT_SPECS.get(root_key)
        if spec is None:
            raise ProviderError("gjresearch_futures_code_unsupported")
        prefix, name, kind = spec
        table, col = _futures_table_and_col(kind)
        return (
            f"{root_key}{ym}",
            f"{prefix}{root_key}{ym}",
            table,
            col,
            f"{name.removesuffix('主连')} {root_key}{ym}",
        )

    conti_match = _FUTURES_CONTI_RE.fullmatch(upper)
    if conti_match:
        root_key = conti_match.group(1)
        spec = FUTURES_ROOT_SPECS.get(root_key)
        if spec is None:
            raise ProviderError("gjresearch_futures_code_unsupported")
        prefix, name, kind = spec
        table, col = _futures_table_and_col(kind)
        return f"{root_key}0", f"{prefix}{root_key}", table, col, name

    raise ProviderError("gjresearch_futures_code_unsupported")


def _futures_table_and_col(kind: str) -> tuple[str, str]:
    if kind == "index":
        return "cn_futures_index_daily_price", "INDEX_CODE"
    if kind == "bond":
        return "cn_futures_daily_price_bond", "FUTURE_CODE"
    return "cn_futures_daily_price_commodity", "FUTURE_CODE"


def is_cn_exchange_bond_code(asset: object) -> bool:
    return bool(_BOND_SYMBOL_RE.fullmatch(str(asset or "").strip().upper()))


def normalize_cn_bond_code(asset: object) -> tuple[str, str]:
    """Return (canonical_symbol, gj_bond_code), e.g. ('113052.SH', 'sh113052')."""
    raw = str(asset or "").strip().upper()
    m = _BOND_SYMBOL_RE.fullmatch(raw)
    if not m:
        raise ProviderError("gjresearch_bond_code_invalid")
    if m.group(1) and m.group(2):
        digits, exch = m.group(1), m.group(2).upper()
    else:
        exch, digits = m.group(3).upper(), m.group(4)
    return f"{digits}.{exch}", f"{exch.lower()}{digits}"


def _bounded_limit(raw: object, default: int = 200) -> int:
    if type(raw) is int and 1 <= raw <= MAX_ROWS:
        return raw
    return default


def _build_table_args(
    table: str,
    fields: list[str],
    filters: list[tuple[str, str, str]],
    *,
    batch_size: int = 500,
) -> dict[str, Any]:
    return {
        "query_type": "table",
        "table": table,
        "fields": fields,
        "batch_size": batch_size,
        "filters": [{"field": k, "operator": op, "value": v} for k, op, v in filters],
    }


async def fetch_derivatives(query: Any, result: Any, call: Any) -> Any:
    """Fetch SGE precious-metal spot or domestic futures daily bars with indexed filters."""
    params = dict(query.parameters or {})
    dataset = str(params.get("dataset") or "futures_kline")
    limit = _bounded_limit(params.get("limit"), default=200)
    asset = params.get("asset") or params.get("code") or params.get("underlying")

    result.metadata = {
        "schema_version": "gjresearch-derivatives-v1",
        "tables": [],
        "dataset": dataset,
        "historical_point_in_time": False,
        "formal_backtest_eligible": False,
    }
    result.limitations = ["historical_pit_not_verified"]

    if dataset == "commodity_spot":
        canonical, native_code, display_name, price_unit = resolve_sge_spot(asset or "AU9999")
        start, end = _default_date_window(params.get("start_date"), params.get("end_date"))
        args = _build_table_args(
            "cn_gold_spot_daily_price",
            list(_SPOT_FIELDS),
            [
                ("SPOT_CODE", "eq", native_code),
                ("TRADE_DATE", "gte", start),
                ("TRADE_DATE", "lte", end),
            ],
        )
        raw_rows = await read_pages(call, result, args, ("SPOT_CODE", native_code))
        by_date: dict[str, dict[str, Any]] = {}
        for row in raw_rows:
            close_val = numeric(row.get("CLOSE"))
            if close_val is None:
                continue
            day = _iso_date(row.get("TRADE_DATE"))
            open_val = numeric(row.get("OPEN"))
            high_val = numeric(row.get("HIGH"))
            low_val = numeric(row.get("LOW"))
            by_date[day] = {
                **row,
                "asset": canonical,
                "code": canonical,
                "name": display_name,
                "date": day,
                "trade_date": day,
                "open": open_val if open_val is not None else close_val,
                "high": high_val if high_val is not None else close_val,
                "low": low_val if low_val is not None else close_val,
                "close": close_val,
                "price": close_val,
                "settle_price": numeric(row.get("SETTLE_PRICE")),
                "volume": numeric(row.get("VOLUME")),
                "amount": numeric(row.get("AMOUNT")),
                "change_pct": numeric(row.get("PCT_CHG")),
                "currency": "CNY",
                "unit": price_unit,
                "exchange": "SGE",
                "realtime": False,
            }
        ordered = [by_date[d] for d in sorted(by_date)]
        rows = ordered[-limit:] if len(ordered) > limit else ordered
        result.rows = rows
        result.provider_total = len(ordered)
        result.pagination_complete = len(ordered) <= limit
        result.status = "snapshot" if rows else "empty"
        result.metadata.update(
            asset=canonical,
            source_symbol=native_code,
            table="cn_gold_spot_daily_price",
            currency="CNY",
            unit=price_unit,
            realtime=False,
        )
        log.info("gjresearch_spot_completed", asset=canonical, native=native_code, rows=len(rows))
        return result

    if dataset == "futures_kline":
        canonical, native_code, table, code_col, display_name = resolve_futures_contract(asset)
        start, end = _default_date_window(params.get("start_date"), params.get("end_date"))
        args = _build_table_args(
            table,
            [code_col, *_FUTURES_COMMON_FIELDS],
            [
                (code_col, "eq", native_code),
                ("TRADE_DATE", "gte", start),
                ("TRADE_DATE", "lte", end),
            ],
        )
        raw_rows = await read_pages(call, result, args, (code_col, native_code))
        by_date = {}
        for row in raw_rows:
            close_val = numeric(row.get("CLOSE"))
            if close_val is None:
                continue
            day = _iso_date(row.get("TRADE_DATE"))
            open_val = numeric(row.get("OPEN"))
            high_val = numeric(row.get("HIGH"))
            low_val = numeric(row.get("LOW"))
            pre_settle = numeric(row.get("PRE_SETTLE_PRICE"))
            change_val = numeric(row.get("PRICE_CHANGE"))
            change_pct = (
                round(((close_val - pre_settle) / pre_settle) * 100.0, 4)
                if pre_settle is not None and pre_settle > 0
                else None
            )
            by_date[day] = {
                **row,
                "asset": canonical,
                "code": canonical,
                "name": display_name,
                "date": day,
                "trade_date": day,
                "open": open_val if open_val is not None else close_val,
                "high": high_val if high_val is not None else close_val,
                "low": low_val if low_val is not None else close_val,
                "close": close_val,
                "price": close_val,
                "pre_settle_price": pre_settle,
                "settle_price": numeric(row.get("SETTLE_PRICE")),
                "change": change_val,
                "change_pct": change_pct,
                "volume": numeric(row.get("VOLUME")),
                "amount": numeric(row.get("AMOUNT")),
                "open_interest": numeric(row.get("INVENTORY")),
                "currency": "CNY",
                "realtime": False,
            }
        ordered = [by_date[d] for d in sorted(by_date)]
        rows = ordered[-limit:] if len(ordered) > limit else ordered
        result.rows = rows
        result.provider_total = len(ordered)
        result.pagination_complete = len(ordered) <= limit
        result.status = "snapshot" if rows else "empty"
        result.metadata.update(
            asset=canonical,
            source_symbol=native_code,
            table=table,
            currency="CNY",
            realtime=False,
        )
        log.info(
            "gjresearch_futures_completed", asset=canonical, native=native_code, rows=len(rows)
        )
        return result

    raise ProviderError("gjresearch_derivatives_dataset_unsupported")


async def fetch_bond(query: Any, result: Any, call: Any) -> Any:
    """Fetch domestic exchange bond daily bars, basic info, or convertible bond valuation."""
    params = dict(query.parameters or {})
    dataset = (
        "bond_market_data"
        if query.capability == "market_bars"
        else str(params.get("dataset") or "bond_market_data")
    )
    limit = _bounded_limit(params.get("limit"), default=200)
    asset = params.get("asset") or params.get("code")
    canonical, native_code = normalize_cn_bond_code(asset)

    result.metadata = {
        "schema_version": "gjresearch-bond-v1",
        "tables": [],
        "dataset": dataset,
        "asset": canonical,
        "source_symbol": native_code,
        "historical_point_in_time": False,
        "formal_backtest_eligible": False,
    }
    result.limitations = ["historical_pit_not_verified"]

    if dataset == "bond_basicinfo":
        args = _build_table_args(
            "cn_bond_description",
            list(_BOND_DESC_FIELDS),
            [("BOND_CODE", "eq", native_code)],
            batch_size=20,
        )
        raw_rows = await read_pages(call, result, args, ("BOND_CODE", native_code))
        rows = [
            {
                **row,
                "asset": canonical,
                "code": canonical,
                "name": row.get("SYMBOL_NAME") or row.get("FULL_NAME") or canonical,
                "简称": row.get("SYMBOL_NAME") or canonical,
                "exchange": row.get("EXCHANGE_MKT_CODE"),
                "currency": row.get("CURRENCY_CODE") or "CNY",
            }
            for row in raw_rows[:limit]
        ]
        result.rows = rows
        result.provider_total = len(raw_rows)
        result.pagination_complete = len(raw_rows) <= limit
        result.status = "snapshot" if rows else "empty"
        result.metadata["table"] = "cn_bond_description"
        log.info("gjresearch_bond_info_completed", asset=canonical, rows=len(rows))
        return result

    if dataset == "convertible_bond":
        start, end = _default_date_window(params.get("start_date"), params.get("end_date"))
        args = _build_table_args(
            "cn_convert_bond_valuation",
            list(_CB_VAL_FIELDS),
            [
                ("BOND_CODE", "eq", native_code),
                ("TRADE_DATE", "gte", start),
                ("TRADE_DATE", "lte", end),
            ],
        )
        raw_rows = await read_pages(call, result, args, ("BOND_CODE", native_code))
        by_date = {}
        for row in raw_rows:
            day = _iso_date(row.get("TRADE_DATE"))
            by_date[day] = {
                **row,
                "asset": canonical,
                "code": canonical,
                "date": day,
                "trade_date": day,
                "conversion_value": numeric(row.get("CONV_VALUE_ANAL")),
                "conversion_premium": numeric(row.get("CONVPREMIUM_ANAL")),
                "conversion_premium_ratio": numeric(row.get("CONVPREMIUMRATIO_ANAL")),
                "ytm": numeric(row.get("YTM_ANAL")),
            }
        ordered = [by_date[d] for d in sorted(by_date)]
        rows = ordered[-limit:] if len(ordered) > limit else ordered
        result.rows = rows
        result.provider_total = len(ordered)
        result.pagination_complete = len(ordered) <= limit
        result.status = "snapshot" if rows else "empty"
        result.metadata["table"] = "cn_convert_bond_valuation"
        log.info("gjresearch_cb_val_completed", asset=canonical, rows=len(rows))
        return result

    # Default: bond_market_data (daily price OHLCV)
    start, end = _default_date_window(params.get("start_date"), params.get("end_date"))
    args = _build_table_args(
        "cn_bond_daily_price",
        list(_BOND_DAILY_FIELDS),
        [
            ("BOND_CODE", "eq", native_code),
            ("TRADE_DATE", "gte", start),
            ("TRADE_DATE", "lte", end),
        ],
    )
    raw_rows = await read_pages(call, result, args, ("BOND_CODE", native_code))
    by_date = {}
    for row in raw_rows:
        close_val = numeric(row.get("CLOSE"))
        if close_val is None:
            continue
        day = _iso_date(row.get("TRADE_DATE"))
        open_val = numeric(row.get("OPEN"))
        high_val = numeric(row.get("HIGH"))
        low_val = numeric(row.get("LOW"))
        by_date[day] = {
            **row,
            "asset": canonical,
            "code": canonical,
            "date": day,
            "trade_date": day,
            "open": open_val if open_val is not None else close_val,
            "high": high_val if high_val is not None else close_val,
            "low": low_val if low_val is not None else close_val,
            "close": close_val,
            "price": close_val,
            "pre_close": numeric(row.get("PRE_CLOSE")),
            "change": numeric(row.get("PRICE_CHANGE")),
            "change_pct": numeric(row.get("PRICE_PCTCHANGE")),
            "volume": numeric(row.get("VOLUME")),
            "amount": numeric(row.get("AMOUNT")),
            "currency": row.get("CURRENCY_CODE") or "CNY",
            "realtime": False,
        }
    ordered = [by_date[d] for d in sorted(by_date)]
    rows = ordered[-limit:] if len(ordered) > limit else ordered
    result.rows = rows
    result.provider_total = len(ordered)
    result.pagination_complete = len(ordered) <= limit
    result.status = "snapshot" if rows else "empty"
    result.metadata.update(
        table="cn_bond_daily_price",
        frequency="daily",
        adjustment="none",
        currency="CNY",
        realtime=False,
    )
    log.info("gjresearch_bond_daily_completed", asset=canonical, rows=len(rows))
    return result
