"""Index-enforced read-only MySQL provider for the quant_factor_data domain.

Covers six high-value quantitative warehouse datasets stored in user-configured MySQL:
- `factor_catalog`: `astock.factor_info` (488 A-share alpha/fundamental factors)
- `factor_values`: `astock.factor_value` (7.39B rows, strictly indexed on FACTOR_ID + TRADE_DT)
  and `astock.factor_mfe_{portfolio,profit,turnover}`
- `cne6_risk`: `hysc_cne6_riskfac.{riskfactor_info,factor_exposure,factor_return,factor_cov,specific_return,specific_risk}`
- `ai_scores`: `deeplearning.{pred_alpha,score_v4_new,score_version5,score_1d,score_hk,scores,score_v4,indextiming}`
- `gold_timing`: `goldtiming.{signal_daily,signal_event,gold}`
- `quant_papers`: `quant_paper.{papers,paper_concepts,graph_nodes,graph_edges}`
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from core.observability import get_logger

from .contracts import BusinessQuery
from .providers import MAX_QUERY_BYTES, MAX_ROWS, ProviderError, Result
from .providers_mysql import (
    _CAPACITY,
    _EXECUTOR,
    DEADLINE,
    _connect,
    _json_value,
    _release_capacity,
    _validate_grants,
)

log = get_logger(__name__)

DEFAULT_LIMIT = 50
MAX_QUANT_ROWS = min(500, MAX_ROWS)

_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_COMPACT_RE = re.compile(r"^\d{8}$")
_ASSET_CODE_RE = re.compile(r"^[A-Za-z0-9._-]{2,24}$")

_DEEPLEARNING_MODELS = frozenset(
    {
        "pred_alpha",
        "score_v4_new",
        "score_version5",
        "score_1d",
        "score_hk",
        "scores",
        "score_v4",
        "indextiming",
    }
)
_CNE6_VIEWS = frozenset({"info", "exposure", "return", "cov", "specific_return", "specific_risk"})
_FACTOR_VIEWS = frozenset({"values", "mfe_portfolio", "mfe_profit", "mfe_turnover"})
_GOLD_VIEWS = frozenset({"daily", "events", "gold_kline"})
_PAPER_VIEWS = frozenset({"papers", "concepts", "graph"})


def _parse_limit(raw: Any, default: int = DEFAULT_LIMIT) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= MAX_QUANT_ROWS:
        raise ProviderError("invalid_limit")
    return raw


def _normalize_iso_date(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if _DATE_ISO_RE.fullmatch(text):
        return text
    if _DATE_COMPACT_RE.fullmatch(text):
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    raise ProviderError("invalid_date")


def _normalize_compact_date(raw: Any) -> str | None:
    iso = _normalize_iso_date(raw)
    return iso.replace("-", "") if iso else None


def _normalize_asset(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip().upper()
    if not text:
        return None
    if not _ASSET_CODE_RE.fullmatch(text):
        raise ProviderError("invalid_asset")
    return text


def _serialize_rows(raw_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{str(k): _json_value(v) for k, v in row.items()} for row in raw_rows]


def _query_factor_catalog(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    keyword = str(params.get("query") or "").strip()
    creator = str(params.get("creator") or "").strip()
    direction = params.get("direction")
    limit = _parse_limit(params.get("limit"), default=50)

    clauses: list[str] = []
    values: list[Any] = []
    if keyword:
        like = f"%{keyword}%"
        clauses.append("(FACTOR_NAME LIKE %s OR DESCRIPTION LIKE %s)")
        values.extend([like, like])
    if creator:
        clauses.append("CREATOR LIKE %s")
        values.append(f"%{creator}%")
    if direction is not None:
        if isinstance(direction, bool) or direction not in (-1, 0, 1):
            raise ProviderError("invalid_direction")
        clauses.append("DIRECTION = %s")
        values.append(int(direction))

    sql = (
        "SELECT FACTOR_ID, FACTOR_NAME, DESCRIPTION, DIRECTION, CREATOR, MAX_TRADE_DT, UPDATE_TIME "
        "FROM `astock`.`factor_info`"
    )
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY FACTOR_ID ASC LIMIT %s"
    values.append(limit)
    cursor.execute(sql, values)
    rows = _serialize_rows(cursor.fetchall())
    return rows, "mysql://astock/factor_info", {"dataset": "factor_catalog", "limit": limit}


def _resolve_factor_meta(cursor: Any, factor_id: Any, factor_name: str) -> dict[str, Any]:
    if factor_id is not None and not isinstance(factor_id, bool):
        try:
            fid = int(factor_id)
        except (TypeError, ValueError) as exc:
            raise ProviderError("invalid_factor_id") from exc
        cursor.execute(
            "SELECT FACTOR_ID, FACTOR_NAME, DESCRIPTION, DIRECTION, MAX_TRADE_DT "
            "FROM `astock`.`factor_info` WHERE FACTOR_ID = %s LIMIT 1",
            (fid,),
        )
        row = cursor.fetchone()
        if not row:
            raise ProviderError("factor_not_found")
        return {str(k): _json_value(v) for k, v in row.items()}

    if not factor_name:
        raise ProviderError("factor_identifier_required")
    cursor.execute(
        "SELECT FACTOR_ID, FACTOR_NAME, DESCRIPTION, DIRECTION, MAX_TRADE_DT "
        "FROM `astock`.`factor_info` WHERE FACTOR_NAME = %s LIMIT 1",
        (factor_name,),
    )
    row = cursor.fetchone()
    if not row:
        cursor.execute(
            "SELECT FACTOR_ID, FACTOR_NAME, DESCRIPTION, DIRECTION, MAX_TRADE_DT "
            "FROM `astock`.`factor_info` WHERE FACTOR_NAME LIKE %s OR DESCRIPTION LIKE %s "
            "ORDER BY FACTOR_ID ASC LIMIT 1",
            (f"%{factor_name}%", f"%{factor_name}%"),
        )
        row = cursor.fetchone()
    if not row:
        raise ProviderError("factor_not_found")
    return {str(k): _json_value(v) for k, v in row.items()}


def _query_factor_values(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    view = str(params.get("view") or "values").strip().lower()
    if view not in _FACTOR_VIEWS:
        raise ProviderError("unsupported_view")
    limit = _parse_limit(params.get("limit"), default=100)
    trade_date = _normalize_iso_date(params.get("trade_date"))
    start_date = _normalize_iso_date(params.get("start_date"))
    end_date = _normalize_iso_date(params.get("end_date"))
    asset = _normalize_asset(params.get("asset"))
    factor_name = str(params.get("factor_name") or "").strip()
    factor_id = params.get("factor_id")
    sort_order = str(params.get("sort_order") or "desc").strip().lower()
    if sort_order not in {"asc", "desc"}:
        raise ProviderError("invalid_sort_order")

    if view == "values":
        meta = _resolve_factor_meta(cursor, factor_id, factor_name)
        fid = int(meta["FACTOR_ID"])
        # Strictly enforce indexed prefix (FACTOR_ID, TRADE_DT): auto-bind MAX_TRADE_DT if no date given
        if not trade_date and not start_date and not end_date:
            max_dt = meta.get("MAX_TRADE_DT")
            if not max_dt:
                raise ProviderError("trade_date_required")
            trade_date = str(max_dt)[:10]

        clauses = ["FACTOR_ID = %s"]
        values: list[Any] = [fid]
        if trade_date:
            clauses.append("TRADE_DT = %s")
            values.append(trade_date)
        else:
            if start_date:
                clauses.append("TRADE_DT >= %s")
                values.append(start_date)
            if end_date:
                clauses.append("TRADE_DT <= %s")
                values.append(end_date)
        if asset:
            clauses.append("S_INFO_WINDCODE = %s")
            values.append(asset)

        order_sql = (
            "ORDER BY TRADE_DT DESC"
            if asset and not trade_date
            else f"ORDER BY FACTOR_VALUE {sort_order.upper()}"
        )
        sql = (
            "SELECT TRADE_DT, S_INFO_WINDCODE, FACTOR_ID, FACTOR_VALUE "
            "FROM `astock`.`factor_value` "
            f"WHERE {' AND '.join(clauses)} {order_sql} LIMIT %s"
        )
        values.append(limit)
        cursor.execute(sql, values)
        rows = _serialize_rows(cursor.fetchall())
        for row in rows:
            row["FACTOR_NAME"] = meta.get("FACTOR_NAME")
        return (
            rows,
            "mysql://astock/factor_value",
            {
                "dataset": "factor_values",
                "view": view,
                "factor": meta,
                "effective_trade_date": trade_date,
                "index_enforced": "PRIMARY(FACTOR_ID, TRADE_DT, S_INFO_WINDCODE)",
            },
        )

    # MFE portfolio / profit / turnover tables: PRIMARY(index_name, factor_name, date, ...)
    table_map = {
        "mfe_portfolio": (
            "factor_mfe_portfolio",
            "index_name, factor_name, date, wind_code, weight",
        ),
        "mfe_profit": ("factor_mfe_profit", "index_name, factor_name, date, profit"),
        "mfe_turnover": ("factor_mfe_turnover", "index_name, factor_name, date, turnover"),
    }
    tbl, cols = table_map[view]
    index_name = str(params.get("index_name") or "").strip()
    if not factor_name and factor_id is not None:
        meta = _resolve_factor_meta(cursor, factor_id, "")
        factor_name = str(meta.get("FACTOR_NAME") or "")
    if not factor_name and not index_name:
        raise ProviderError("factor_identifier_required")

    clauses = []
    values = []
    if index_name:
        clauses.append("index_name = %s")
        values.append(index_name)
    if factor_name:
        clauses.append("factor_name = %s")
        values.append(factor_name)
    if trade_date:
        clauses.append("date = %s")
        values.append(trade_date)
    else:
        if start_date:
            clauses.append("date >= %s")
            values.append(start_date)
        if end_date:
            clauses.append("date <= %s")
            values.append(end_date)
    if asset and view == "mfe_portfolio":
        clauses.append("wind_code = %s")
        values.append(asset)

    sql = f"SELECT {cols} FROM `astock`.`{tbl}` WHERE {' AND '.join(clauses)} ORDER BY date DESC LIMIT %s"
    values.append(limit)
    cursor.execute(sql, values)
    rows = _serialize_rows(cursor.fetchall())
    return rows, f"mysql://astock/{tbl}", {"dataset": "factor_values", "view": view}


def _query_cne6_risk(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    view = str(params.get("view") or "").strip().lower()
    if not view:
        view = "exposure" if (params.get("asset") or params.get("trade_date")) else "info"
    if view not in _CNE6_VIEWS:
        raise ProviderError("unsupported_view")
    limit = _parse_limit(params.get("limit"), default=50)

    if view == "info":
        category = str(params.get("category") or "").strip()
        sql = "SELECT factor, category, name_cn, model_version, note FROM `hysc_cne6_riskfac`.`riskfactor_info`"
        values: list[Any] = []
        if category:
            sql += " WHERE category = %s"
            values.append(category)
        sql += " ORDER BY category ASC, factor ASC LIMIT %s"
        values.append(limit)
        cursor.execute(sql, values)
        return (
            _serialize_rows(cursor.fetchall()),
            "mysql://hysc_cne6_riskfac/riskfactor_info",
            {"dataset": "cne6_risk", "view": "info"},
        )

    tbl_map = {
        "exposure": "factor_exposure",
        "return": "factor_return",
        "cov": "factor_cov",
        "specific_return": "specific_return",
        "specific_risk": "specific_risk",
    }
    tbl = tbl_map[view]
    trade_dt = _normalize_compact_date(params.get("trade_date"))
    start_dt = _normalize_compact_date(params.get("start_date"))
    end_dt = _normalize_compact_date(params.get("end_date"))
    asset = _normalize_asset(params.get("asset"))
    factor_name = str(params.get("factor_name") or "").strip()

    # Enforce indexed prefix `trade_dt` via MAX(trade_dt) when no date filter is provided
    if not trade_dt and not start_dt and not end_dt:
        cursor.execute(f"SELECT MAX(trade_dt) AS max_dt FROM `hysc_cne6_riskfac`.`{tbl}`")
        top = cursor.fetchone()
        if not top or not top.get("max_dt"):
            return [], f"mysql://hysc_cne6_riskfac/{tbl}", {"dataset": "cne6_risk", "view": view}
        trade_dt = str(top["max_dt"]).strip()

    clauses: list[str] = []
    values = []
    if trade_dt:
        clauses.append("trade_dt = %s")
        values.append(trade_dt)
    else:
        if start_dt:
            clauses.append("trade_dt >= %s")
            values.append(start_dt)
        if end_dt:
            clauses.append("trade_dt <= %s")
            values.append(end_dt)

    if view in {"exposure", "specific_return", "specific_risk"} and asset:
        clauses.append("stock_code = %s")
        values.append(asset)
    elif view == "return" and factor_name:
        clauses.append("factor = %s")
        values.append(factor_name)
    elif view == "cov" and factor_name:
        clauses.append("factor_i = %s")
        values.append(factor_name)

    sql = f"SELECT * FROM `hysc_cne6_riskfac`.`{tbl}` WHERE {' AND '.join(clauses)} ORDER BY trade_dt DESC LIMIT %s"
    values.append(limit)
    cursor.execute(sql, values)
    rows = _serialize_rows(cursor.fetchall())
    return (
        rows,
        f"mysql://hysc_cne6_riskfac/{tbl}",
        {"dataset": "cne6_risk", "view": view, "effective_trade_dt": trade_dt},
    )


def _query_ai_scores(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    from pymysql.err import OperationalError, ProgrammingError

    try:
        return _read_ai_scores(cursor, params)
    except (OperationalError, ProgrammingError) as exc:
        if not exc.args or exc.args[0] not in (1054, 1146):
            raise
        log.warning("datahub_ai_scores_schema_invalid", mysql_code=exc.args[0])
        raise ProviderError("vendor_schema_invalid") from None


def _read_ai_scores(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    model = str(params.get("model") or "pred_alpha").strip().lower()
    if model not in _DEEPLEARNING_MODELS:
        raise ProviderError("unsupported_model")
    limit = _parse_limit(params.get("limit"), default=50)
    trade_date = _normalize_iso_date(params.get("trade_date"))
    start_date = _normalize_iso_date(params.get("start_date"))
    end_date = _normalize_iso_date(params.get("end_date"))
    asset = _normalize_asset(params.get("asset"))
    sort_order = str(params.get("sort_order") or "desc").strip().lower()
    if sort_order not in {"asc", "desc"}:
        raise ProviderError("invalid_sort_order")

    # Wind stores Hong Kong tickers with a minimum width of four digits.
    if model == "score_hk" and asset and re.fullmatch(r"0[0-9]{4}\.HK", asset):
        asset = asset[1:]
        log.debug("datahub_score_hk_normalized_asset")

    if not trade_date and not start_date and not end_date:
        cursor.execute(f"SELECT MAX(TRADE_DT) AS max_dt FROM `deeplearning`.`{model}`")
        top = cursor.fetchone()
        if not top or not top.get("max_dt"):
            return [], f"mysql://deeplearning/{model}", {"dataset": "ai_scores", "model": model}
        trade_date = str(_json_value(top["max_dt"]))[:10]

    clauses: list[str] = []
    values: list[Any] = []
    if trade_date:
        clauses.append("TRADE_DT = %s")
        values.append(trade_date)
    else:
        if start_date:
            clauses.append("TRADE_DT >= %s")
            values.append(start_date)
        if end_date:
            clauses.append("TRADE_DT <= %s")
            values.append(end_date)
    if asset:
        clauses.append("S_INFO_WINDCODE = %s")
        values.append(asset)

    order_sql = (
        "ORDER BY TRADE_DT DESC"
        if asset and not trade_date
        else f"ORDER BY FACTOR_VALUE {sort_order.upper()}"
    )
    sql = (
        f"SELECT TRADE_DT, S_INFO_WINDCODE, FACTOR_VALUE FROM `deeplearning`.`{model}` "
        f"WHERE {' AND '.join(clauses)} {order_sql} LIMIT %s"
    )
    values.append(limit)
    cursor.execute(sql, values)
    rows = _serialize_rows(cursor.fetchall())
    for row in rows:
        row["model"] = model
    return (
        rows,
        f"mysql://deeplearning/{model}",
        {"dataset": "ai_scores", "model": model, "effective_trade_date": trade_date},
    )


def _query_gold_timing(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    view = str(params.get("view") or "daily").strip().lower()
    if view not in _GOLD_VIEWS:
        raise ProviderError("unsupported_view")
    limit = _parse_limit(params.get("limit"), default=60)
    start_date = _normalize_iso_date(params.get("start_date"))
    end_date = _normalize_iso_date(params.get("end_date"))

    tbl_map = {"daily": "signal_daily", "events": "signal_event", "gold_kline": "gold"}
    tbl = tbl_map[view]
    clauses: list[str] = []
    values: list[Any] = []
    if start_date:
        clauses.append("bar_date >= %s")
        values.append(start_date)
    if end_date:
        clauses.append("bar_date <= %s")
        values.append(end_date)

    sql = f"SELECT * FROM `goldtiming`.`{tbl}`"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY bar_date DESC LIMIT %s"
    values.append(limit)
    cursor.execute(sql, values)
    rows = _serialize_rows(cursor.fetchall())
    return rows, f"mysql://goldtiming/{tbl}", {"dataset": "gold_timing", "view": view}


def _query_gold_spot_kline(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    from .providers_public_phase2 import resolve_global_commodity

    raw_asset = params.get("asset") or "XAUUSD"
    resolved = resolve_global_commodity(raw_asset)
    if resolved is None or resolved[0] != "XAUUSD":
        raise ProviderError("mysql_commodity_spot_unsupported")
    limit = _parse_limit(params.get("limit"), default=200)
    start_date = _normalize_iso_date(params.get("start_date"))
    end_date = _normalize_iso_date(params.get("end_date"))
    clauses: list[str] = []
    values: list[Any] = []
    if start_date:
        clauses.append("bar_date >= %s")
        values.append(start_date)
    if end_date:
        clauses.append("bar_date <= %s")
        values.append(end_date)
    sql = "SELECT bar_date, bid_open, bid_high, bid_low, bid_close FROM `goldtiming`.`gold`"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY bar_date DESC LIMIT %s"
    values.append(limit)
    cursor.execute(sql, values)
    raw_rows = _serialize_rows(cursor.fetchall())
    normalized: list[dict[str, Any]] = []
    for row in reversed(raw_rows):
        day = str(row.get("bar_date") or "")[:10]
        close_val = row.get("bid_close")
        if not day or close_val is None:
            continue
        close_f = float(close_val)
        open_f = float(row["bid_open"]) if row.get("bid_open") is not None else close_f
        high_f = float(row["bid_high"]) if row.get("bid_high") is not None else close_f
        low_f = float(row["bid_low"]) if row.get("bid_low") is not None else close_f
        normalized.append(
            {
                **row,
                "asset": "XAUUSD",
                "code": "XAUUSD",
                "name": "伦敦金现 (XAU/USD)",
                "date": day,
                "trade_date": day,
                "open": open_f,
                "high": high_f,
                "low": low_f,
                "close": close_f,
                "price": close_f,
                "currency": "USD",
                "unit": "USD/盎司",
                "exchange": "LBMA/OTC",
                "realtime": False,
            }
        )
    return (
        normalized,
        "mysql://goldtiming/gold",
        {
            "dataset": "commodity_spot",
            "asset": "XAUUSD",
            "currency": "USD",
            "unit": "USD/盎司",
            "source_table": "goldtiming.gold",
            "realtime": False,
        },
    )


def _query_quant_papers(
    cursor: Any, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    view = str(params.get("view") or "papers").strip().lower()
    if view not in _PAPER_VIEWS:
        raise ProviderError("unsupported_view")
    limit = _parse_limit(params.get("limit"), default=20)
    keyword = str(params.get("query") or "").strip()

    if view == "papers":
        domain_filter = str(params.get("domain") or "").strip()
        market_filter = str(params.get("market") or "").strip()
        methodology = str(params.get("methodology") or "").strip()
        sort_by = str(params.get("sort_by") or "date").strip().lower()

        clauses: list[str] = []
        values: list[Any] = []
        if keyword:
            like = f"%{keyword}%"
            clauses.append("(title LIKE %s OR title_zh LIKE %s OR authors LIKE %s)")
            values.extend([like, like, like])
        if domain_filter:
            clauses.append("domain = %s")
            values.append(domain_filter)
        if market_filter:
            clauses.append("market = %s")
            values.append(market_filter)
        if methodology:
            clauses.append("methodology = %s")
            values.append(methodology)

        order_sql = (
            "ORDER BY citation_count DESC, publication_date DESC"
            if sort_by == "citations"
            else "ORDER BY publication_date DESC"
        )
        sql = (
            "SELECT paper_id, title, title_zh, authors, source_type, source_provider, source_url, "
            "publication_date, journal, primary_category, market, domain, methodology, citation_count "
            "FROM `quant_paper`.`papers`"
        )
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += f" {order_sql} LIMIT %s"
        values.append(limit)
        cursor.execute(sql, values)
        return (
            _serialize_rows(cursor.fetchall()),
            "mysql://quant_paper/papers",
            {"dataset": "quant_papers", "view": "papers"},
        )

    if view == "concepts":
        paper_id = str(params.get("paper_id") or "").strip()
        clauses = []
        values = []
        if paper_id:
            clauses.append("paper_id = %s")
            values.append(paper_id)
        if keyword:
            like = f"%{keyword}%"
            clauses.append("(concept_name LIKE %s OR concept_key LIKE %s)")
            values.extend([like, like])
        sql = (
            "SELECT concept_id, paper_id, concept_key, concept_name, concept_type, confidence, source "
            "FROM `quant_paper`.`paper_concepts`"
        )
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY confidence DESC LIMIT %s"
        values.append(limit)
        cursor.execute(sql, values)
        return (
            _serialize_rows(cursor.fetchall()),
            "mysql://quant_paper/paper_concepts",
            {"dataset": "quant_papers", "view": "concepts"},
        )

    # graph view
    node_type = str(params.get("node_type") or "").strip()
    clauses = []
    values = []
    if node_type:
        clauses.append("node_type = %s")
        values.append(node_type)
    if keyword:
        like = f"%{keyword}%"
        clauses.append("(label LIKE %s OR label_zh LIKE %s)")
        values.extend([like, like])
    sql = (
        "SELECT node_id, node_type, ref_id, label, label_zh, weight, community "
        "FROM `quant_paper`.`graph_nodes`"
    )
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY weight DESC LIMIT %s"
    values.append(limit)
    cursor.execute(sql, values)
    return (
        _serialize_rows(cursor.fetchall()),
        "mysql://quant_paper/graph_nodes",
        {"dataset": "quant_papers", "view": "graph"},
    )


def _execute_quant_sync(query: BusinessQuery, configuration: Any, password: str) -> Result:
    dataset = str(query.parameters.get("dataset") or "").strip().lower()
    dispatch = {
        "factor_catalog": _query_factor_catalog,
        "factor_values": _query_factor_values,
        "cne6_risk": _query_cne6_risk,
        "ai_scores": _query_ai_scores,
        "gold_timing": _query_gold_timing,
        "commodity_spot": _query_gold_spot_kline,
        "quant_papers": _query_quant_papers,
    }
    handler = dispatch.get(dataset)
    if handler is None:
        raise ProviderError("unsupported_dataset")
    if dataset == "commodity_spot" and (
        query.as_of is not None or query.purpose == "backtest" or query.required_semantics
    ):
        raise ProviderError("mysql_historical_semantics_unverified")

    connection = _connect(configuration, password)
    result = Result(
        source_url="mysql://",
        provider_id="mysql",
        limitations=[
            "tls_certificate_unverified",
            "read_only_index_enforced",
            *(["historical_pit_not_verified"] if dataset == "commodity_spot" else []),
        ],
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute("SHOW GRANTS FOR CURRENT_USER()")
            _validate_grants(cursor.fetchall())
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            cursor.execute("START TRANSACTION READ ONLY")
            rows, source_url, meta = handler(cursor, query.parameters)
            raw_bytes = json.dumps(rows, ensure_ascii=False).encode("utf-8")
            if len(raw_bytes) > MAX_QUERY_BYTES:
                raise ProviderError("response_size_limit")
            result.rows = rows
            result.raw = [raw_bytes]
            result.raw_bytes = len(raw_bytes)
            result.pages_fetched = 1
            result.pagination_complete = True
            result.source_url = source_url
            if dataset == "commodity_spot":
                result.status = "snapshot" if rows else "empty"
                result.metadata = {
                    **meta,
                    "row_count": len(rows),
                    "historical_point_in_time": False,
                    "formal_backtest_eligible": False,
                }
            else:
                result.status = "complete" if rows else "empty"
                result.metadata = {**meta, "row_count": len(rows)}
            log.info(
                "datahub_quant_mysql_query_completed",
                dataset=dataset,
                rows=len(rows),
                source_url=source_url,
            )
            return result
    finally:
        try:
            connection.rollback()
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_quant_mysql_rollback_failed", error_type=type(exc).__name__)
        try:
            connection.close()
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_quant_mysql_close_failed", error_type=type(exc).__name__)


async def fetch(query: BusinessQuery, configuration: Any, password: str) -> Result:
    if not _CAPACITY.acquire(blocking=False):
        raise ProviderError("provider_busy")
    future = _EXECUTOR.submit(_execute_quant_sync, query, configuration, password)
    future.add_done_callback(_release_capacity)
    try:
        return await asyncio.wait_for(asyncio.wrap_future(future), timeout=DEADLINE)
    except TimeoutError as exc:
        log.warning("datahub_quant_mysql_timeout", dataset=query.parameters.get("dataset"))
        raise ProviderError("vendor_timeout") from exc
