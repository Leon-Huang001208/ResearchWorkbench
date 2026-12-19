"""Overseas index identities, official directory reconciliation and GJ read adapters."""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta, timezone
from typing import Any

from core.observability import get_logger

from . import providers_gjresearch as gj
from .contracts import BusinessQuery
from .providers import MAX_ROWS, ProviderError, Result

log = get_logger(__name__)
Row = dict[str, Any]
# Explicit observations, including identifiers absent from the description table.
HSI_PRICE_CODES = {
    "02033.00": ("HSHYLV", "hiHSHYLV"),
    "02053.00": ("HSMCHYI", "hiHSMCHYI"),
    "02055.00": ("HSSCHKY", "hiHSSCHKY"),
    "02096.00": ("HSTECH2L", "hiHSTECH2L"),
    "02222.00": ("HSIT", "hiHSIT"),
    "02223.00": ("HSITI", "hiHSITI"),
    "02238.00": ("HSSEHDE", "hiHSSEHDE"),
    "02284.00": ("HSBIO2L", "hiHSBIO2L"),
    "02285.00": ("HSBIOS", "hiHSBIOS"),
    "02286.00": ("HSB2SI", "hiHSB2SI"),
    "02287.00": ("HSB2LT", "hiHSB2LT"),
    "02288.00": ("HSCEISC", "hiHSCEISC"),
    "02289.00": ("HSTECHSC", "hiHSTECHSC"),
}
_HSI_LEGACY = {"HSI" + k.replace(".", "V"): v[0] for k, v in HSI_PRICE_CODES.items()}
HSI_PRICE_ASSETS = {
    alias + ".HI": symbol + ".HI" for old, symbol in _HSI_LEGACY.items() for alias in (old, symbol)
}
_GJ_CODES = {
    "HSI": "hiHSI",
    "HSCEI": "hiHSCEI",
    "HSTECH": "hiHSTECH",
    "HSCI": "hiHSCI",
    "HKEXAI": "hkHKEXAI",
    "HKEXSEMI": "hkHKEXSEMI",
    "HSTECHT": "hiHSTECHT",
    **dict(HSI_PRICE_CODES.values()),
}
_DESCRIPTION = "hk_eq_idx_description"
_DAILY = "hk_eq_idx_daily_price"
_MEMBERS = "hk_eq_idx_index_constituent"


def nasdaq_classic_rows(rows: Iterable[Row]) -> list[Row]:
    """Filter GIW ExportDirectory records. Entitlement does not imply US-only exposure."""
    return [
        row
        for row in rows
        if row["Asset Type"] == "EQ" and row["Entitlement"] == "U.S. Classic (NASDAQ / PHLX)"
    ]


def index_coverage(
    official: Iterable[str] | None,
    mapped: Mapping[str, str],
    **capabilities: Iterable[str],
) -> Row:
    """One publisher/series at a time. Capability sets contain local IDs with evidence."""
    if official is None:
        return {"baseline": None, "status": "unknown"}
    counts = Counter(official)
    if not counts or any(not isinstance(k, str) or not k.strip() for k in counts):
        raise ProviderError("invalid_index_baseline")
    targets = Counter(mapped[k] for k in counts if mapped.get(k))
    conflicts = {k for k in counts if counts[k] > 1 or targets[mapped.get(k, "")] > 1}
    ids = {k for k in counts if mapped.get(k)} - conflicts
    sets = {"mapped": ids}
    for name, evidence in capabilities.items():
        available = set(evidence)
        sets[name] = {k for k in ids if mapped[k] in available}
    return {
        "baseline": len(counts),
        "conflicts": sorted(conflicts),
        "counts": {key: len(values) for key, values in sets.items()},
        "missing": {key: sorted(counts.keys() - values) for key, values in sets.items()},
    }


def gj_index_code(symbol: str, catalog: Iterable[Row] = ()) -> str:
    """Resolve a public symbol or exact native code without deriving vendor prefixes."""
    if not isinstance(symbol, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,48}(?:\.[Hh][Ii])?", symbol
    ):
        raise ProviderError("gjresearch_index_invalid")
    key = symbol.upper().removesuffix(".HI")
    canonical = _HSI_LEGACY.get(key, key)
    matches = {v for k, v in _GJ_CODES.items() if canonical == k or symbol == v}
    for row in catalog:
        code = row.get("INDEX_CODE")
        if (
            isinstance(code, str)
            and code
            and (symbol == code or str(row.get("SYMBOL_CODE") or "").upper() in (key, canonical))
        ):
            matches.add(code)
    if len(matches) != 1:
        raise ProviderError("gjresearch_index_ambiguous" if matches else "gjresearch_index_unknown")
    return matches.pop()


def _query(table: str, fields: str, limit: int, *filters: tuple[str, str, str]) -> Row:
    if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        raise ProviderError("gjresearch_index_limit_invalid")
    return {
        "query_type": "table",
        "table": table,
        "fields": fields.split(),
        "limit": limit,
        "batch_size": limit,
        "filters": [{"field": k, "operator": op, "value": v} for k, op, v in filters],
    }


def gj_index_catalog_args() -> Row:
    return _query(
        _DESCRIPTION,
        "INDEX_CODE SYMBOL_CODE SYMBOL_NAME COMP_NAME INDEX_NAME_EN LIST_DATE EXPIRE_DATE "
        "PUBLISHER INDEX_BASEPER INDEX_BASEPT WEIGHT_TYPE INCOME_PROCESSING_METHOD UPDATE_TIME",
        1000,
    )


def _date(value: str) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{8}|\d{4}-\d{2}-\d{2}", value):
        raise ProviderError("gjresearch_index_date_invalid")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ProviderError("gjresearch_index_date_invalid") from exc


def gj_index_daily_args(
    code: str, start_date: str, end_date: str, limit: int = 1000, *, catalog: Iterable[Row] = ()
) -> Row:
    start, end = _date(start_date), _date(end_date)
    if start > end:
        raise ProviderError("gjresearch_index_date_invalid")
    return _query(
        _DAILY,
        "INDEX_CODE TRADE_DATE CURRENCY_CODE PRE_CLOSE OPEN HIGH LOW CLOSE PRICE_CHANGE "
        "PRICE_PCTCHANGE VOLUME AMOUNT UPDATE_TIME",
        limit,
        ("INDEX_CODE", "eq", gj_index_code(code, catalog)),
        ("TRADE_DATE", "gte", start.strftime("%Y%m%d")),
        ("TRADE_DATE", "lte", end.strftime("%Y%m%d")),
    )


def gj_index_constituents_call(
    arguments: Row, limit: int = 1000, *, catalog: Iterable[Row] = ()
) -> tuple[str, Row, Row]:
    """Build one bounded native read. Page only after identity checks and stable sorting."""
    keys = {"index", "asset", "index_code", "index_id", "symbol"} & arguments.keys()
    if len(keys) != 1 or arguments.keys() - keys - {"view", "as_of", "page", "page_size"}:
        raise ProviderError("gjresearch_arguments_invalid")
    view = arguments.get("view", "members")
    effective = None
    if view == "retrospective":
        effective = _date(arguments.get("as_of", ""))
        today = datetime.now(timezone(timedelta(hours=8))).date()
        if not date(2024, 12, 6) <= effective < today:
            raise ProviderError("gjresearch_index_date_out_of_scope")
    elif arguments.get("as_of") is not None:
        raise ProviderError("gjresearch_historical_semantics_unverified")
    if view == "weights":
        raise ProviderError("gjresearch_index_weights_unavailable")
    if view not in ("members", "changes", "retrospective"):
        raise ProviderError("gjresearch_index_view_invalid")
    page, size = arguments.get("page", 1), arguments.get("page_size", limit)
    if (
        type(page) is not int
        or type(size) is not int
        or type(limit) is not int
        or not 1 <= size <= limit <= MAX_ROWS
        or not 1 <= page <= 9999
    ):
        raise ProviderError("gjresearch_index_page_invalid")
    symbol = arguments[keys.pop()]
    code = gj_index_code(symbol, catalog)
    if effective and code not in {"hiHSI", "hiHSCEI", "hiHSTECH", "hiHSCI"}:
        raise ProviderError("gjresearch_index_history_unverified")
    filters = [("INDEX_CODE", "eq", code)]
    if view == "members":
        filters.append(("CSIGN", "eq", "1"))
    args = _query(
        _MEMBERS,
        "INDEX_CODE CON_STOCK_CODE CON_IN_DATE CON_OUT_DATE CSIGN UPDATE_TIME",
        3000,
        *filters,
    )
    return (
        "capability_execute",
        {
            "capability_id": "data.query",
            "capability_version": gj.DEFAULT_QUERY_VERSION,
            "arguments": args,
        },
        {
            "upstream_tool": "capability_execute",
            "upstream_capability": "data.query",
            "table": _MEMBERS,
            "index": symbol,
            "index_code": code,
            "view": view,
            **({"as_of": effective.isoformat()} if effective else {}),
            "page": page,
            "page_size": size,
        },
    )


def normalize_index_constituents(result: Result, meta: Row, *, bound: int = 3000) -> Result:
    """Turn a complete set of native membership intervals into a stable business page."""
    if result.status == "failed":
        return result
    if (
        result.status not in ("snapshot", "empty")
        or not result.pagination_complete
        or len(result.rows) >= bound
        or result.provider_total not in (None, len(result.rows))
    ):
        raise ProviderError("gjresearch_index_incomplete")
    members = meta["view"] == "members"
    effective = meta.get("as_of")
    rows: list[Row] = []
    seen = set()
    for item in result.rows:
        if item.get("INDEX_CODE") != meta["index_code"]:
            raise ProviderError("gjresearch_index_identity_mismatch")
        stock = item.get("CON_STOCK_CODE")
        sign = item.get("CSIGN")
        if not isinstance(stock, str) or not stock or sign not in ("0", "1"):
            raise ProviderError("gjresearch_index_member_invalid")
        if members and sign != "1":
            raise ProviderError("gjresearch_index_member_invalid")
        start = _date(item.get("CON_IN_DATE", ""))
        end = _date(item["CON_OUT_DATE"]) if item.get("CON_OUT_DATE") else None
        if end and (end < start or (effective and end == start)):
            raise ProviderError("gjresearch_index_interval_invalid")
        hk = re.fullmatch(r"hk([0-9]{1,5})", stock)
        asset = hk[1].zfill(5) + ".HK" if hk else None
        if effective:
            if start.isoformat() > effective or (end and end.isoformat() <= effective):
                continue
            if sign == "0" and end is None:
                raise ProviderError("gjresearch_index_interval_invalid")
            if not asset or asset == "00000.HK":
                raise ProviderError("gjresearch_unmapped_constituents")
        key = (asset or stock, None if members or effective else start)
        if key in seen:
            raise ProviderError("gjresearch_index_duplicate_member")
        seen.add(key)
        rows.append(
            {
                "index": meta["index"],
                "index_code": meta["index_code"],
                "asset": asset,
                "source_asset": stock,
                "name": None,
                "weight": None,
                "weight_unit": None,
                "effective_from": start.isoformat(),
                "effective_to": end.isoformat() if end and not effective else None,
                "current": None if effective else sign == "1",
                "data_date": (
                    _date(item["UPDATE_TIME"]).isoformat() if item.get("UPDATE_TIME") else None
                ),
                "source": gj.SOURCE,
            }
        )
    rows.sort(key=lambda row: row["source_asset"])
    if effective and not rows:
        raise ProviderError("gjresearch_index_history_gap")
    if not members and not effective:
        rows.sort(key=lambda row: row["effective_from"], reverse=True)
    size = meta["page_size"]
    offset = (meta["page"] - 1) * size
    if effective:
        result.metadata.update(
            interval="[entry,exit)",
            revision_after_effective_date=sum(
                bool(r["data_date"] and r["data_date"] > effective) for r in rows
            ),
            missing_revision_dates=sum(r["data_date"] is None for r in rows),
        )
        result.limitations.append("retrospective_membership_not_point_in_time")
        # The native payload includes future exits and unrelated historical intervals.
        result.raw = []
        result.metadata.pop("raw_format", None)
    result.rows = rows[offset : offset + size]
    result.provider_total = len(rows)
    result.pagination_complete = offset + size >= len(rows)
    result.status = "snapshot" if result.rows else "empty"
    result.metadata.update(
        **meta,
        schema_version="gj-index-constituents-v1",
        weights_available=False,
        historical_point_in_time=False,
        formal_backtest_eligible=False,
        date_basis="effective_membership" if effective else "row_update_time",
        has_more=not result.pagination_complete,
        total=len(rows),
    )
    result.limitations.append("gjresearch_index_weights_unavailable")
    if not rows:
        result.limitations.append("gjresearch_index_no_records")
    if not result.pagination_complete:
        result.limitations.append("remaining_provider_pages")
    if any(row["asset"] is None for row in rows):
        result.limitations.append("gjresearch_unmapped_constituents")
    return result


async def fetch_index_constituents(
    query: BusinessQuery, *, transport: Any = None, connections: Any = None
) -> Result:
    """Dispatch before generic GJ fetch. All network reads reuse its data_query guards."""

    async def read(args: Row) -> Result:
        native = query.model_copy(
            update={
                "parameters": {
                    "dataset": "data_query",
                    "arguments_json": json.dumps(args),
                    "limit": args["limit"],
                }
            }
        )
        return await gj.fetch(native, transport=transport, connections=connections)

    try:
        params = query.parameters
        if query.capability != "external_data" or params.get("dataset") != "index_constituents":
            raise ProviderError("gjresearch_dataset_unknown")
        if query.as_of is not None or query.purpose == "backtest" or query.required_semantics:
            raise ProviderError("gjresearch_historical_semantics_unverified")
        arguments = json.loads(params.get("arguments_json") or "{}")
        if not isinstance(arguments, dict):
            raise ProviderError("gjresearch_arguments_invalid")
        limit = params.get("limit", 1000)
        try:
            _, envelope, meta = gj_index_constituents_call(arguments, limit)
        except ProviderError as exc:
            if str(exc) != "gjresearch_index_unknown":
                raise
            catalog = await read(gj_index_catalog_args())
            if catalog.status == "failed":
                return catalog
            if (
                catalog.status != "snapshot"
                or not catalog.pagination_complete
                or len(catalog.rows) >= 1000
                or catalog.provider_total not in (None, len(catalog.rows))
            ):
                raise ProviderError("gjresearch_index_catalog_incomplete")
            _, envelope, meta = gj_index_constituents_call(arguments, limit, catalog=catalog.rows)
        result = await read(envelope["arguments"])
        return normalize_index_constituents(result, meta)
    except (ProviderError, ValueError, TypeError) as exc:
        code = str(exc) if isinstance(exc, ProviderError) else "gjresearch_arguments_invalid"
        log.warning("gjresearch_index_query_failed", code=code)
        return Result(provider_id=gj.SOURCE, source_url=gj.ENDPOINT, limitations=[code])


def hsi_catalog_comparison(
    official: Iterable[Row], descriptions: Iterable[Row], daily_codes: Iterable[str]
) -> Row:
    """Reproduce HK-listed candidate sets. Never promote name matches to live mappings."""
    baseline = [row for row in official if row["regionId"] == "hongkong"]
    verified = {
        "00001.00": "hiHSI",
        "00014.00": "hiHSCEI",
        "00011.00": "hiHSCI",
        "02083.00": "hiHSTECH",
        **{
            row["indexCode"]: HSI_PRICE_CODES[row["indexCode"]][1]
            for row in baseline
            if row["indexCode"] in HSI_PRICE_CODES
            and row["indexType"] == "PI"
            and row.get("indexShortName") == HSI_PRICE_CODES[row["indexCode"]][0]
        },
    }
    candidates: dict[str, set[str]] = {}
    for row in descriptions:
        if (
            row["PUBLISHER"] == "恒生指数有限公司"
            and not row["EXPIRE_DATE"]
            and row["INDEX_NAME_EN"]
        ):
            candidates.setdefault(row["INDEX_NAME_EN"], set()).add(row["INDEX_CODE"])
    exact = {}
    for row in baseline:
        matches = candidates.get(row["indexName"], set())
        if len(matches) == 1:
            exact[row["indexCode"]] = next(iter(matches))
    codes = [row["indexCode"] for row in baseline]
    daily = set(daily_codes)
    return {
        "verified": index_coverage(codes, verified, daily=daily),
        "exact_name_candidates": index_coverage(codes, exact, daily=daily),
        "candidate_codes": exact,
        "by_type": dict(Counter(row["indexType"] for row in baseline)),
    }
