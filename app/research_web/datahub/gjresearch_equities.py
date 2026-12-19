"""Read-only GJ equity joins. Keep native columns alongside standard display fields."""

from __future__ import annotations

import asyncio
import re
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core.observability import get_logger

from .providers import MAX_PAGES, MAX_QUERY_BYTES, MAX_ROWS, ProviderError, Result, numeric

log = get_logger(__name__)

# us_secu_main also lists foreign securities under the same ticker.
US_EXCHANGES = {
    "76": "AMEX",
    "77": "NASDAQ",
    "78": "NYSE",
    "360": "NYSE Arca",
    "370": "BATS",
    "460": "OTC",
    "480": "IEX",
    "500": "Cboe BZX",
}

# Public selectable fields verified via data.table_detail. No provider wildcard.
FIELD_NAMES = {
    "hk_eq_description": (
        "UID STOCK_CODE SYMBOL_CODE ISIN_CODE SYMBOL_NAME NAME_EN FULL_NAME COUNTRY_CODE "
        "LIST_BOARD COMP_CODE CURRENCY_CODE LIST_DATE DELIST_DATE UPDATE_TIME UPDATE_STATUS "
        "IS_H IS_HKSC ISTEMPORARYSYMBOL MIN_PRC_CHG_UNIT EXCH_MKT_NAME EXCH_MKT_NAME_EN "
        "FULLNAME_EN LIST_PRICE PAR STATUS UNITPERLOT SECURITYCLASS SECURITYSUBCLASS "
        "SECURITYTYPE "
    ),
    "hk_eq_daily_price": (
        "STOCK_CODE TRADE_DATE CURRENCY_CODE OPEN HIGH LOW CLOSE PRE_CLOSE VOLUME AMOUNT "
    ),
    "us_daily_quote": (
        "InnerCode TradingDay Open High Low Close PrevClosePrice Volume TurnoverValue "
    ),
    "us_secu_main": (
        "ID InnerCode SecuCode SecuAbbr ChiSpelling SecuCategory SecuMarket ListedSector "
        "ListedDate ListedState ISIN CompanyCode UpdateTime JSID DelistingDate InsertTime "
        "EngName ChiName "
    ),
    "us_concept_component": ("ID InnerCode ConceptCode InDate OutDate Flag UpdateTime JSID "),
    "hk_eq_income_stmt": (
        "COMP_CODE ANNOUNCE_DATE BEGIN_DATE END_DATE REPORT_TYPE STATEMENT_TYPE IS_CALC "
        "CURRENCY_CODE TOT_OPER_REV BUS_INC OTH_BUS_INC REV_COMM_INC PROV_LOAN_LOSS "
        "PREMIUMS_EARNED TRADE_INC_NET INT_INVERST_INC REV_RENT TENANT_REIM_EXP "
        "GAIN_SALE_REAL_ESTATE MTG_INC NET_INT_INC BROKER_COMM_INC UW_IB_INC AUM_INC TRADE_INC "
        "NET_FEE_INC FEE_INC FEE_EXP PREMIUMS_INC RESERVE_CHG PREMIUM_CEDED TOT_OPER_COST "
        "BUS_COST OPER_EXP POLICY_INT SGA_EXP DIST_EXP ADMIN_EXP RD_EXP OTH_BUS_EXP OPPROFIT "
        "GROSSMARGIN INT_INC INT_EXP INVEST_GAIN OTH_NONPO_INC NONRECURITEM_BEF_PROFITS "
        "UNUSUAL_ITEMS INC_PRETAX TAX MINORITY_INT_INC NONCONTINUOUS_NET_OP DISC_OPER "
        "OTH_SPEC_ITEM NET_PROFIT_CS DVD_PFD_ADJ NP_BELONGTO_COMMONSH CI_BELONGTO_COMMONSH "
        "TOT_CI INC_AFTTAX FAIRVALUE_CHG COMP_TYPE S_MEMO FISCAL_YEAR EBITDA "
        "EMPLOYEE_REMUNERATION DEPRECIATION_AMORTIZATION UID UPDATE_TIME UPDATE_STATUS "
    ),
    "hk_eq_balance_sheet": (
        "UID COMP_CODE ANNOUNCE_DATE PERIOD_END REPORT_TYPE STATEMENT_TYPE CURRENCY_CODE "
        "TOT_CUR_ASSETS TRADABLE_FIN_ASSETS OTH_RCV INVENTORIES OTHER_CUR_ASSET "
        "HELD_TO_MTY_INVEST GOODWILL TOT_ASSETS TAX_ES_SURCHARGES_PAYABLE TRADABLE_FIN_LIAB "
        "OTHER_CUR_LIAB OTHER_NON_CUR_LIAB MINORITY_INT LOANS_OTHER_BANKS AP_NOTE COMP_TYPE "
        "S_MEMO AR_TOTAL UPDATE_TIME UPDATE_STATUS AVAIL_FOR_SALE_INV CASH_CASH_EQU "
        "CASH_INTER_BAL COMSHARE CUR_LIAB DEFER_COST DEPOSIT_BANK DUE_BANK EQUITY_INV "
        "FUNDS_LENT GOODWILL_INTANG_ASSETS INSUR_LIAB INSUR_PRE_REC INVEST_LIAB "
        "MINORITY_INT_SUSTAINABLE_BOND MORT_SEC NET_LOANS NET_OTH_FIX_ASSETS NON_CUR_ASSETS "
        "NON_CUR_LIAB OTH_COM_INCOME OTH_INV OTH_LONG_INV OTH_NONCURRENT_ASSETS OTH_RESERVE "
        "OTH_SHORT_INV PARSH_INT PARSH_INT_SUSTAINABLE_BOND PREMIUM_STOCK PRFSHARE REINSUR_PAY "
        "REINSUR_RECE RESERVE RETAINED_EARN RIGHT_LAND_USAGE SALE_LOAN SECURED_FIN "
        "STLOANS_LTLOANS_CURDUE STM_BS SUSTAINABLE_BOND TOT_COM_EQUITY TOT_DEPOSITS "
        "TOT_LIAB_EQY TOT_SHRHLDR_EQY TOTAL_LIABILITIES TREASURYSHARE LT_BORROW OTH_ASSETS "
        "OTH_LIAB "
    ),
    "hk_eq_cashflow": (
        "UID COMP_CODE ANNOUNCE_DATE BEGIN_DATE END_DATE REPORT_TYPE STATEMENT_TYPE IS_CALC "
        "CURRENCY_CODE NET_CASH_FLOWS_OPER_ACT NET_PROFIT_CS NET_CASH_FLOWS_INV_ACT "
        "NET_INCR_CASH_EQU CASH_EQU_BEGIN_PERIOD COMP_TYPE UPDATE_TIME UPDATE_STATUS CAP_INCR "
        "CASH_RECP_FIXASSET_SELL DEBT_INCR E_CHANGE_EFFECT INV_DECR LESS_CAP_EXPENSE "
        "LESS_DEBT_DECR LESS_INV_INCR NET_CASH_FLOWS_FUND_ACT NET_OTH_FCF NET_OTH_ICF "
        "OP_CAP_CHANGE OTH_CF_ADJUST OTH_NONCASH_CHANGE PLUS_NET_CAP_DECR PLUS_NET_DA MENO "
        "TOT_DIV_PAID CASH_EQU_END_PERIOD "
    ),
    "hk_eq_financial_indicator": (
        "COMP_CODE REPORT_TYPE STATEMENT_TYPE BEGIN_DATE END_DATE EPS_BASIC EPS_DILUTED BPS "
        "GRPS CASH_FLOWS_OPERA_ACTIV_PER NET_PROFIT_RATE GROSS_PROFIT_MARGIN OPPROFIT_RATE "
        "PROFIT_BEF_TAX_RATE ROE ROA ROIC EFFE_INCOME_TAX_RATE OCFTOOR DEBT_TO_EQUITY "
        "ASSETS_TO_EQUITY DEBT_TO_ASSETS TOT_LIAB_INVESTCAPITAL PARSH_INT_INVESTCAPITAL "
        "QUICK_RATIO CURRENT_RATIO CASH_TO_LIQDEBT NON_CUR_ASSETS_TO_EQUITY FFO_TO_TOT_LIAB "
        "FFO_TO_TOT_CUR_LIAB INV_TURN CA_TURN FA_TURN ASSETS_TURN INPUT_COSTS CURRENCY_CODE "
        "ANNOUNCE_DATE DIV_PAYOUT_RATIO UID UPDATE_TIME UPDATE_STATUS "
    ),
}

STATEMENTS = {
    "income_statement": "hk_eq_income_stmt",
    "balance_sheet": "hk_eq_balance_sheet",
    "cash_flow": "hk_eq_cashflow",
    "ratios": "hk_eq_financial_indicator",
    "indicators": "hk_eq_financial_indicator",
}


def _day(value: Any, *, optional=False) -> str | None:
    if optional and value in (None, "", "0000-00-00", "00000000"):
        return None
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}(?:[0-9]{4}|-[0-9]{2}-[0-9]{2})", value
    ):
        raise ProviderError("gjresearch_date_invalid")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ProviderError("gjresearch_date_invalid") from exc


def _key(row, field):
    value = row.get(field)
    if isinstance(value, bool) or not isinstance(value, (str, int)) or not str(value).strip():
        raise ProviderError("gjresearch_identity_missing")
    return str(value)


async def _table(call, result, table, key, value, *, dates=None):
    filters = [{"field": key, "operator": "eq", "value": value}]
    if dates:
        field, start, end = dates
        filters.append(
            {
                "field": field,
                "operator": "between",
                "value": [start.replace("-", ""), end.replace("-", "")],
            }
        )
    # Do not apply a user period limit to an unordered upstream page.
    fields = FIELD_NAMES[table].split()
    args = {
        "query_type": "table",
        "table": table,
        "fields": fields,
        "filters": filters,
        "batch_size": 100 if len(fields) > 30 else 500,
    }
    return await read_pages(call, result, args, (key, value))


async def read_pages(call, result, args, identity=None):
    table = args["table"]
    seen = set()
    rows = []
    result.metadata["tables"].append(table)
    while result.pages_fetched < MAX_PAGES:
        payload, raw = await call(dict(args))
        if result.raw_bytes + len(raw) > MAX_QUERY_BYTES:
            raise ProviderError("gjresearch_response_too_large")
        result.raw.append(raw)
        result.raw_bytes += len(raw)
        result.pages_fetched += 1
        page = payload.get("result", payload)
        if not isinstance(page, dict) or page.get("table", table) != table:
            raise ProviderError("gjresearch_payload_invalid")
        batch = page.get("data")
        meta = page.get("meta", {})
        execution = page.get("execution", payload.get("execution", {}))
        if (
            not isinstance(batch, list)
            or not isinstance(meta, dict)
            or not isinstance(execution, dict)
        ):
            raise ProviderError("gjresearch_payload_invalid")
        if any(
            not isinstance(r, dict) or (identity and _key(r, identity[0]) != identity[1])
            for r in batch
        ):
            raise ProviderError("gjresearch_identity_mismatch")
        rows.extend(batch)
        total = meta.get("total_rows")
        if len(rows) > MAX_ROWS or (isinstance(total, int) and total > MAX_ROWS):
            raise ProviderError("gjresearch_row_limit")
        cursor = execution.get("continuation")
        if execution.get("complete", not (meta.get("has_more") or cursor)) is True:
            if (total is not None and len(rows) != total) or meta.get("has_more"):
                raise ProviderError("gjresearch_incomplete_page")
            return rows
        if (
            not batch
            or not isinstance(cursor, str)
            or not cursor
            or cursor in seen
            or execution.get("stop_reason") not in ("batch_limit", "response_size")
        ):
            raise ProviderError("gjresearch_incomplete_page")
        seen.add(cursor)
        args["continuation"] = cursor
    raise ProviderError("gjresearch_page_limit")


def exchange_day(hk: bool) -> str:
    zone = ZoneInfo("Asia/Hong_Kong" if hk else "America/New_York")
    return datetime.now(zone).date().isoformat()


def delisting_date(row, hk: bool) -> str | None:
    return _day(row.get("DELIST_DATE" if hk else "DelistingDate"), optional=True)


def _profile(rows, hk, asset):
    if not rows:
        return None
    today = exchange_day(hk)
    if hk:
        # Match the HK stock directory before joining a security to issuer accounts.
        current = [
            r
            for r in rows
            if str(r.get("STATUS")) == "101001000"
            and r.get("SECURITYTYPE") == "ORD"
            and str(r.get("ISTEMPORARYSYMBOL")) != "1"
            and ((end := delisting_date(r, hk)) is None or today < end)
        ]
    else:
        current = [
            r
            for r in rows
            if str(r.get("ListedState")) == "1"
            and str(r.get("SecuMarket")) in US_EXCHANGES
            and str(r.get("SecuCategory")) in ("74", "75", "101", "201")
            and ((end := delisting_date(r, hk)) is None or today < end)
        ]
    if len(current) != 1:
        raise ProviderError(
            "gjresearch_security_ambiguous"
            if current
            else "gjresearch_security_inactive_or_unsupported"
        )
    row = current[0]
    name = (
        (row.get("SYMBOL_NAME") or row.get("FULL_NAME") or row.get("NAME_EN"))
        if hk
        else (row.get("SecuAbbr") or row.get("ChiName") or row.get("EngName"))
    )
    return {
        **row,
        "asset": asset,
        "name": name or asset,
        "company_code": row.get("COMP_CODE" if hk else "CompanyCode"),
        "listed_date": _day(row.get("LIST_DATE" if hk else "ListedDate"), optional=True),
        "currency": row.get("CURRENCY_CODE"),
    }


async def _bars(call, result, params, hk, asset, code):
    if (
        params.get("frequency", "daily") != "daily"
        or params.get("adjustment", "none") != "none"
        or {"aftime", "issusp", "afdate"} & params.keys()
    ):
        raise ProviderError("gjresearch_daily_unadjusted_only")
    start, end = _day(params.get("start_date")), _day(params.get("end_date"))
    if not start or not end or start > end:
        raise ProviderError("gjresearch_date_range_invalid")
    count = params.get("count")
    if count is not None and (type(count) is not int or not 1 <= count <= MAX_ROWS):
        raise ProviderError("gjresearch_count_invalid")
    table, key, day = (
        ("hk_eq_daily_price", "STOCK_CODE", "TRADE_DATE")
        if hk
        else ("us_daily_quote", "InnerCode", "TradingDay")
    )
    data = await _table(call, result, table, key, code, dates=(day, start, end))
    bars = {}
    for row in data:
        stamp = _day(row.get(day))
        if not stamp or not start <= stamp <= end or stamp in bars:
            raise ProviderError("gjresearch_trade_date_mismatch")
        amount = numeric(row.get("AMOUNT" if hk else "TurnoverValue"))
        bars[stamp] = {
            **row,
            "asset": asset,
            "date": stamp,
            "currency": row.get("CURRENCY_CODE"),
            **{
                k: numeric(row.get(k.upper() if hk else k.title()))
                for k in ("open", "high", "low", "close", "volume")
            },
            "pre_close": numeric(row.get("PRE_CLOSE" if hk else "PrevClosePrice")),
            "amount": None if amount is None else amount * (1000 if hk else 10000),
        }
    result.metadata.update(
        frequency="daily",
        adjustment="none",
        volume_unit="share" if hk else None,
        amount_multiplier=1000 if hk else 10000,
    )
    if not hk:
        result.limitations.extend(["currency_unverified", "volume_unit_unverified"])
    ordered = [bars[d] for d in sorted(bars)]
    return ordered[-count:] if count else ordered


async def _financials(call, result, params, asset, company):
    statements = params.get("statements", ["income_statement"])
    if (
        not isinstance(statements, list)
        or not statements
        or any(not isinstance(s, str) or s not in STATEMENTS for s in statements)
    ):
        raise ProviderError("gjresearch_statement_invalid")
    periods = params.get("periods")
    requested = None
    if isinstance(periods, list):
        requested = {_day(p) for p in periods}
    elif periods is not None and (type(periods) is not int or not 1 <= periods <= MAX_ROWS):
        raise ProviderError("gjresearch_periods_invalid")
    result.limitations.append("financial_units_unverified")
    rows = []
    tables = dict.fromkeys(STATEMENTS[s] for s in statements)
    for table in tables:
        statement = next(s for s in statements if STATEMENTS[s] == table)
        period = "PERIOD_END" if statement == "balance_sheet" else "END_DATE"
        data = await _table(call, result, table, "COMP_CODE", company)
        cadence = params.get("period")
        if cadence is not None:
            # Balance sheets are point-in-time. For flows exclude YTD and half-year variants.
            if cadence == "annual":
                kinds = {"419007000", "年报"}
            elif cadence == "quarter":
                kinds = (
                    {"419009000", "419011000", "419008000", "419007000"}
                    if statement == "balance_sheet"
                    else {
                        "419009000",
                        "419003000",
                        "419004000",
                        "419005000",
                        "一季报",
                        "第二季报",
                        "第三季报",
                        "第四季报",
                    }
                )
            else:
                raise ProviderError("gjresearch_period_invalid")
            data = [r for r in data if str(r.get("REPORT_TYPE")) in kinds]
        selected = requested
        if isinstance(periods, int):
            selected = set(sorted({_day(r.get(period)) for r in data}, reverse=True)[:periods])
        before = len(rows)
        for r in data:
            stamp = _day(r.get(period))
            if selected and stamp not in selected:
                continue
            rows.append(
                {
                    **r,
                    "asset": asset,
                    "statement": statement,
                    "report_period": stamp,
                    "announcement_date": _day(r.get("ANNOUNCE_DATE"), optional=True),
                    "currency": r.get("CURRENCY_CODE"),
                    "report_type": r.get("REPORT_TYPE"),
                    "statement_type": r.get("STATEMENT_TYPE"),
                }
            )
        if len(rows) == before:
            result.missing.append(statement)
        elif requested:
            missing = requested.difference(r["report_period"] for r in rows[before:])
            result.missing.extend(f"{statement}:{day}" for day in sorted(missing))
    return sorted(
        rows,
        key=lambda r: (
            r["report_period"],
            r["announcement_date"] or "",
            r.get("UPDATE_TIME") or "",
            r.get("UID") or "",
        ),
        reverse=True,
    )


async def fetch_equity(query, result: Result, call, hk_code: str | None) -> Result:
    params = query.parameters
    hk = hk_code is not None
    if hk_code is not None:
        code = hk_code
        asset = code[2:].zfill(5) + ".HK"
    else:
        asset = str(params["asset"]).strip().upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,15}\.US", asset):
            raise ProviderError("gjresearch_us_code_invalid")
        code = asset[:-3]
    cap = query.capability
    dataset = params.get("dataset", "profile")
    if cap == "financials" and not hk:
        raise ProviderError("gjresearch_us_financials_unsupported")
    if cap == "company_profile" and dataset not in (
        ("profile",) if hk else ("profile", "concepts")
    ):
        raise ProviderError("gjresearch_dataset_unknown")
    result.metadata = {
        "schema_version": "gjresearch-equity-v1",
        "upstream_tool": "capability_execute",
        "upstream_capability": "data.query",
        "asset": asset,
        "market": "HK" if hk else "US",
        "tables": [],
        "raw_format": "mcp_tool_result_json",
        "historical_point_in_time": False,
        "formal_backtest_eligible": False,
    }
    result.limitations = ["historical_pit_not_verified", "provider_native_fields"]
    profile = None
    if not hk or cap != "market_bars":
        table, key = ("hk_eq_description", "STOCK_CODE") if hk else ("us_secu_main", "SecuCode")
        profile = _profile(await _table(call, result, table, key, code), hk, asset)
        if profile and not hk:
            code = _key(profile, "InnerCode")
    if cap == "market_bars" and (hk or profile):
        rows = await _bars(call, result, params, hk, asset, code)
    elif not profile:
        rows = []
    elif cap == "financials":
        rows = await _financials(call, result, params, asset, _key(profile, "COMP_CODE"))
    elif dataset == "concepts":
        data = await _table(call, result, "us_concept_component", "InnerCode", code)
        rows = [
            {
                **r,
                "asset": asset,
                "concept_code": _key(r, "ConceptCode"),
                "in_date": _day(r.get("InDate"), optional=True),
                "out_date": _day(r.get("OutDate"), optional=True),
            }
            for r in data
        ]
        result.limitations.append("concept_names_unavailable")
    else:
        rows = [profile]
        if not hk:
            result.limitations.append("us_company_info_requires_id")
    if len(rows) > MAX_ROWS:
        raise ProviderError("gjresearch_row_limit")
    result.metadata["table"] = result.metadata["tables"][-1]
    result.rows = rows
    result.provider_total = len(rows)
    result.pagination_complete = True
    result.status = ("partial" if result.missing else "snapshot") if rows else "empty"
    log.info(
        "gjresearch_equity_completed",
        capability=cap,
        rows=len(rows),
        pages=result.pages_fetched,
        status=result.status,
    )
    return result


async def fetch_closing_quotes(query, result, call, hk_normalizer):
    """Report the last observed daily close in a bounded window, never a live tick."""
    from .contracts import stock_quote_query

    params = stock_quote_query(
        query.parameters.get("assets", []), query.parameters.get("fields")
    ).parameters
    assets = params["assets"]
    hk = assets[0].endswith(".HK")
    if not hk and not assets[0].endswith(".US"):
        raise ProviderError("gjresearch_market_unsupported")
    now = datetime.now(ZoneInfo("Asia/Hong_Kong" if hk else "America/New_York"))
    end = now.date() - timedelta(days=int(now.time() < time(16, 20)))
    gate = asyncio.Semaphore(4)

    async def latest(asset):
        bars = query.model_copy(
            update={
                "capability": "market_bars",
                "parameters": {
                    "asset": asset,
                    "start_date": (end - timedelta(days=21)).isoformat(),
                    "end_date": end.isoformat(),
                    "count": 1,
                },
            }
        )
        part = Result(provider_id=result.provider_id, source_url=result.source_url)
        async with gate:
            return await fetch_equity(bars, part, call, hk_normalizer(asset) if hk else None)

    async with asyncio.TaskGroup() as group:
        tasks = [group.create_task(latest(asset)) for asset in assets]
    result.metadata = {
        "price_type": "daily_close",
        "realtime": False,
        "market": "HK" if hk else "US",
        "historical_point_in_time": False,
        "formal_backtest_eligible": False,
    }
    result.limitations = ["daily_close_not_realtime"]
    for asset, task in zip(assets, tasks, strict=True):
        part = task.result()
        result.raw_bytes += part.raw_bytes
        if result.raw_bytes > MAX_QUERY_BYTES:
            raise ProviderError("gjresearch_response_too_large")
        result.pages_fetched += part.pages_fetched
        result.raw.extend(part.raw)
        result.limitations.extend(x for x in part.limitations if x not in result.limitations)
        if not part.rows or part.rows[0]["close"] is None:
            result.missing.append(asset)
            continue
        row = part.rows[0]
        prev = row["pre_close"]
        row.update(
            price=row["close"],
            turnover=row["amount"],
            trade_date=row["date"],
            realtime=False,
            change_pct=(row["close"] / prev - 1) * 100 if prev else None,
        )
        result.missing.extend(
            f"{asset}:{field}" for field in params["fields"] if row.get(field) is None
        )
        result.rows.append(row)
    result.provider_total = len(result.rows)
    result.pagination_complete = True
    result.status = ("partial" if result.missing else "snapshot") if result.rows else "empty"
    log.info("gjresearch_closing_quotes", rows=len(result.rows), status=result.status)
    return result
