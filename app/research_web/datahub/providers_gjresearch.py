"""GJ-Research MCP upstream provider using DataHub's OS-owned credential store."""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from core.observability import get_logger

from ..store import StoreError
from .connections import CredentialStoreError
from .external_sources import inventory_rows
from .gjresearch_equities import fetch_closing_quotes, fetch_equity
from .provider_http import (
    build_httpx_client_kwargs,
    log_provider_http_failure,
    sanitize_http_error,
)
from .providers import MAX_RESPONSE_BYTES, MAX_ROWS, ProviderError, Result

log = get_logger(__name__)
SOURCE = "ext_gjresearch"
ENDPOINT = "https://gjquant.com.cn/gjresearch/mcp"
META_TOOLS = frozenset({"capability_browse", "capability_describe", "capability_execute"})
DEFAULT_BATCH_SIZE = 200
MAX_GJ_BATCH_SIZE = 500
REQUEST_TIMEOUT_SECONDS = 16
VERIFY_TIMEOUT_SECONDS = 10
DEFAULT_CATALOG_VERSION = "1-4535e14c963fb7277be3"
DEFAULT_TABLE_DETAIL_VERSION = "1-25fea735483eb94123f6"
DEFAULT_QUERY_VERSION = "1-485ec3564f67d4a87af8"
_CAPABILITY_VERSION_CACHE: dict[str, str] = {}
_TABLE_FIELDS_CACHE: dict[str, list[str]] = {}

_HK_CODE_PATTERN = re.compile(r"^(?:hk)?0*([0-9]{1,5})(?:\.HK)?$", re.IGNORECASE)
_CN_CODE_PATTERN = re.compile(r"^(?:(sh|sz|bj))?([0-9]{6})(?:\.(SH|SZ|BJ))?$", re.IGNORECASE)


def normalize_hk_code(value: object) -> str:
    """Translate standard HK symbols (e.g. 00700.HK) to GJ-Research's hk0700 format."""
    if not isinstance(value, str) or not value.strip():
        raise ProviderError("gjresearch_hk_code_invalid")
    match = _HK_CODE_PATTERN.fullmatch(value.strip())
    if match is None:
        raise ProviderError("gjresearch_hk_code_invalid")
    digits = match.group(1)
    padded = digits.zfill(4) if len(digits) <= 4 else digits
    return f"hk{padded}"


def normalize_cn_code(value: object) -> str:
    """Normalize A-share/CN security code to 6-digit.EXCHANGE format."""
    if not isinstance(value, str) or not value.strip():
        raise ProviderError("gjresearch_cn_code_invalid")
    match = _CN_CODE_PATTERN.fullmatch(value.strip())
    if match is None:
        raise ProviderError("gjresearch_cn_code_invalid")
    prefix, digits, suffix = match.groups()
    exchange = (suffix or prefix or "").upper()
    if not exchange:
        if digits.startswith("6"):
            exchange = "SH"
        elif digits.startswith(("0", "3")):
            exchange = "SZ"
        elif digits.startswith(("4", "8", "9")):
            exchange = "BJ"
        else:
            raise ProviderError("gjresearch_cn_code_invalid")
    return f"{digits}.{exchange}"


def _compact_date(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ProviderError("gjresearch_date_invalid")
    text = value.strip()
    if re.fullmatch(r"[0-9]{8}", text):
        return text
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return text.replace("-", "")
    raise ProviderError("gjresearch_date_invalid")


def _iso_date(value: object) -> str | None:
    compact = _compact_date(value)
    if compact is None:
        return None
    return f"{compact[:4]}-{compact[4:6]}-{compact[6:]}"


def extract_mcp_payload(response: dict[str, Any]) -> dict[str, Any]:
    """Extract and validate JSON payload from a GJ-Research MCP tool call."""
    if not isinstance(response, dict):
        raise ProviderError("gjresearch_payload_invalid")
    tool_failed = response.get("isError")
    invalid = "gjresearch_tool_failed" if tool_failed else "gjresearch_payload_invalid"
    value = response.get("structuredContent")
    if value is None:
        content = response.get("content")
        if not isinstance(content, list):
            raise ProviderError(invalid)
        texts = [
            item["text"]
            for item in content
            if isinstance(item, dict)
            and item.get("type") == "text"
            and isinstance(item.get("text"), str)
        ]
        if len(texts) != 1:
            raise ProviderError(invalid)
        try:
            value = json.loads(texts[0])
        except ValueError as exc:
            raise ProviderError(invalid) from exc
    if not isinstance(value, dict):
        raise ProviderError(invalid)
    if tool_failed or value.get("ok") is False or value.get("error"):
        error_obj = value.get("error")
        code = error_obj.get("code") if isinstance(error_obj, dict) else error_obj
        if code == "DATA_ACCESS_DENIED":
            raise ProviderError("gjresearch_data_access_denied")
        raise ProviderError(
            "gjresearch_tool_failed" if tool_failed else "gjresearch_upstream_failed"
        )
    return value


def _extract_rows(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], int | None, bool]:
    """Normalize heterogeneous GJ-Research capability responses into row lists."""
    result = payload.get("result")
    envelope = result if isinstance(result, dict) else payload
    data = envelope.get("data", envelope)
    if isinstance(data, list):
        rows = [item if isinstance(item, dict) else {"value": item} for item in data]
        return rows, len(rows), True
    if isinstance(data, dict):
        for key in ("rows", "items", "records", "reports", "results", "tables", "capabilities"):
            candidate = data.get(key)
            if isinstance(candidate, list):
                rows = [item if isinstance(item, dict) else {"value": item} for item in candidate]
                total = data.get("total")
                provider_total = total if isinstance(total, int) else len(rows)
                continuation = data.get("continuation") or payload.get("execution", {}).get(
                    "continuation"
                )
                complete = continuation is None and len(rows) >= provider_total
                return rows, provider_total, complete
        if (
            "columns" in data
            and "values" in data
            and isinstance(data["columns"], list)
            and isinstance(data["values"], list)
        ):
            columns = data["columns"]
            values = data["values"]
            if all(isinstance(col, str) for col in columns) and all(
                isinstance(row, list) and len(row) == len(columns) for row in values
            ):
                rows = [dict(zip(columns, row, strict=True)) for row in values]
                total = data.get("total")
                provider_total = total if isinstance(total, int) else len(rows)
                return rows, provider_total, len(rows) >= provider_total
        return [data], 1, True
    return [{"value": data}], 1, True


def _is_us_statement(params: dict, arguments: dict) -> bool:
    """A source override retains the compiled Nasdaq request, but not the tool name."""
    from .contracts import us_stock_symbol
    from .providers_openbb import FUNDAMENTAL_DATASETS

    if (
        set(params) != {"dataset", "arguments_json"}
        or params["dataset"] not in FUNDAMENTAL_DATASETS
    ):
        return False
    fields = arguments.get("params")
    if set(arguments) != {"params"} or not isinstance(fields, dict):
        return False
    if set(fields) != {"symbol", "provider", "period", "limit"}:
        return False
    symbol = fields["symbol"]
    return (
        fields["provider"] == "nasdaq"
        and fields["period"] in ("annual", "quarter")
        and type(fields["limit"]) is int
        and 1 <= fields["limit"] <= 20
        and isinstance(symbol, str)
        and not symbol.endswith((".US", ".HK", ".SH", ".SZ", ".BJ"))
        and us_stock_symbol(f"{symbol}.US") == symbol
    )


def _build_capability_call(query: Any) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Map a DataHub BusinessQuery onto a GJ-Research MCP meta-tool call."""
    params = dict(query.parameters or {})
    cap = query.capability
    limit = params.get("limit", DEFAULT_BATCH_SIZE)
    if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
        limit = DEFAULT_BATCH_SIZE
    bounded_batch = min(limit, MAX_GJ_BATCH_SIZE)

    if cap == "external_data":
        dataset = params.get("dataset", "catalog")
        arguments = json.loads(params.get("arguments_json") or "{}")
        if not isinstance(arguments, dict):
            raise ProviderError("gjresearch_arguments_invalid")
        if dataset in META_TOOLS:
            return dataset, arguments, {"upstream_tool": dataset}
        if dataset == "data_catalog":
            return (
                "capability_execute",
                {
                    "capability_id": "data.catalog",
                    "capability_version": DEFAULT_CATALOG_VERSION,
                    "arguments": arguments,
                },
                {"upstream_tool": "capability_execute", "upstream_capability": "data.catalog"},
            )
        if dataset == "data_query":
            query_args = dict(arguments)
            query_args.setdefault("batch_size", bounded_batch)
            return (
                "capability_execute",
                {
                    "capability_id": "data.query",
                    "capability_version": DEFAULT_QUERY_VERSION,
                    "arguments": query_args,
                },
                {"upstream_tool": "capability_execute", "upstream_capability": "data.query"},
            )
        if _is_us_statement(params, arguments):
            raise ProviderError("gjresearch_us_financials_unsupported")
        raise ProviderError("gjresearch_dataset_unknown")

    if cap == "market_bars":
        asset = params.get("asset")
        asset_type = params.get("asset_type", "stock")
        start = _compact_date(params.get("start_date"))
        end = _compact_date(params.get("end_date"))
        if asset_type == "index" or (isinstance(asset, str) and asset.upper().endswith(".HI")):
            table = "hk_eq_idx_daily_price"
            code = str(asset).strip()
        else:
            table = "cn_eq_daily_price"
            code = normalize_cn_code(asset)
        cap_args: dict[str, Any] = {
            "action": "query",
            "table": table,
            "code": code,
            "batch_size": bounded_batch,
        }
        if start:
            cap_args["start_date"] = start
        if end:
            cap_args["end_date"] = end
        return (
            "capability_execute",
            {"capability": "data.query", "arguments": cap_args},
            {
                "upstream_tool": "capability_execute",
                "upstream_capability": "data.query",
                "table": table,
            },
        )

    if cap == "financials":
        asset = params.get("asset")
        statements = params.get("statements") or []
        stmt = statements[0] if isinstance(statements, list) and statements else "income_statement"
        table_map = {
            "income_statement": "cn_eq_income_statement",
            "balance_sheet": "cn_eq_balance_sheet",
            "cash_flow": "cn_eq_cash_flow",
            "ratios": "cn_eq_financial_indicator",
        }
        table = table_map.get(str(stmt), "cn_eq_financial_indicator")
        code = normalize_cn_code(asset)
        cap_args = {"action": "query", "table": table, "code": code, "batch_size": bounded_batch}
        return (
            "capability_execute",
            {"capability": "data.query", "arguments": cap_args},
            {
                "upstream_tool": "capability_execute",
                "upstream_capability": "data.query",
                "table": table,
            },
        )

    if cap == "bond_data":
        dataset = str(params.get("dataset") or "bond_market_data")
        code = params.get("asset") or params.get("code")
        table_map = {
            "bond_basicinfo": "cn_bond_description",
            "bond_issuer_info": "cn_bond_issuer_info",
            "bond_market_data": "cn_bond_treasury_valuation_cnbd",
            "bond_financial_data": "cn_bond_issuer_financial",
            "convertible_bond": "cn_cb_daily_valuation",
            "yield_curve": "cn_bond_yield_curve_cnbd",
        }
        table = table_map.get(dataset, "cn_bond_treasury_valuation_cnbd")
        cap_args = {"action": "query", "table": table, "batch_size": bounded_batch}
        if isinstance(code, str) and code.strip():
            cap_args["code"] = code.strip()
        if params.get("start_date"):
            cap_args["start_date"] = _compact_date(params["start_date"])
        if params.get("end_date"):
            cap_args["end_date"] = _compact_date(params["end_date"])
        return (
            "capability_execute",
            {"capability": "data.query", "arguments": cap_args},
            {
                "upstream_tool": "capability_execute",
                "upstream_capability": "data.query",
                "table": table,
            },
        )

    if cap == "search_news":
        cap_args = {"action": "query", "table": "cls_news", "batch_size": bounded_batch}
        if params.get("start_date"):
            cap_args["start_date"] = _iso_date(params["start_date"])
        if params.get("end_date"):
            cap_args["end_date"] = _iso_date(params["end_date"])
        keyword = params.get("query") or params.get("keyword")
        if isinstance(keyword, str) and keyword.strip():
            cap_args["text_filters"] = {"CONTENT": keyword.strip()}
        return (
            "capability_execute",
            {"capability": "data.query", "arguments": cap_args},
            {
                "upstream_tool": "capability_execute",
                "upstream_capability": "data.query",
                "table": "cls_news",
            },
        )

    if cap == "search_research":
        dataset = str(params.get("dataset") or "report_search")
        report_source = str(params.get("report_source") or "domestic")
        if dataset == "report_read":
            report_id = params.get("report_id")
            if not isinstance(report_id, str) or not report_id.strip():
                raise ProviderError("gjresearch_report_id_required")
            cap_args = {
                "action": "report_read",
                "report_source": report_source,
                "report_id": report_id.strip(),
            }
            return (
                "capability_execute",
                {"capability": "data.query", "arguments": cap_args},
                {
                    "upstream_tool": "capability_execute",
                    "upstream_capability": "data.query",
                    "action": "report_read",
                    "report_source": report_source,
                },
            )
        cap_args = {
            "action": "report_search",
            "report_source": report_source,
            "batch_size": min(bounded_batch, 100),
        }
        if params.get("asset") or params.get("query"):
            cap_args["query"] = str(params.get("asset") or params.get("query")).strip()
        if params.get("start_date"):
            cap_args["start_date"] = _iso_date(params["start_date"])
        if params.get("end_date"):
            cap_args["end_date"] = _iso_date(params["end_date"])
        return (
            "capability_execute",
            {"capability": "data.query", "arguments": cap_args},
            {
                "upstream_tool": "capability_execute",
                "upstream_capability": "data.query",
                "action": "report_search",
                "report_source": report_source,
            },
        )

    if cap == "factor_macro":
        factor_name = params.get("factor")
        if isinstance(factor_name, str) and factor_name.strip():
            cap_args = {
                "query_type": "factor",
                "factor": factor_name.strip(),
                "limit": bounded_batch,
            }
            if params.get("code") or params.get("asset"):
                cap_args["code"] = normalize_cn_code(params.get("code") or params.get("asset"))
            if params.get("start_date"):
                cap_args["start_date"] = _compact_date(params["start_date"])
            if params.get("end_date"):
                cap_args["end_date"] = _compact_date(params["end_date"])
            return (
                "capability_execute",
                {
                    "capability_id": "data.query",
                    "capability_version": DEFAULT_QUERY_VERSION,
                    "arguments": cap_args,
                },
                {
                    "upstream_tool": "capability_execute",
                    "upstream_capability": "data.query",
                    "data_source": "gjquant",
                    "factor": factor_name.strip(),
                },
            )
        series = params.get("series") or params.get("metric_ids")
        table = (
            "global_macro_indicator_data"
            if str(series or "").lower().startswith(("us_", "global_"))
            else "cn_macro_indicator_data"
        )
        cap_args = {
            "query_type": "table",
            "table": table,
            "fields": ["*"],
            "limit": bounded_batch,
        }
        return (
            "capability_execute",
            {
                "capability_id": "data.query",
                "capability_version": _CAPABILITY_VERSION_CACHE.get(
                    "data.query", DEFAULT_QUERY_VERSION
                ),
                "arguments": cap_args,
            },
            {
                "upstream_tool": "capability_execute",
                "upstream_capability": "data.query",
                "table": table,
            },
        )

    if cap == "derivatives_data":
        dataset = str(params.get("dataset") or "futures_kline")
        code = params.get("asset") or params.get("code") or params.get("underlying")
        code_upper = code.strip().upper() if isinstance(code, str) else ""
        asset_type = str(params.get("asset_type") or "all").lower()
        if dataset == "search_derivatives":
            table = "cn_option_description" if asset_type == "options" else "cn_futures_description"
        elif dataset == "futures_kline":
            if code_upper.startswith(("IF", "IC", "IH", "IM")):
                table = "cn_futures_index_daily_price"
            elif code_upper.startswith(("TS", "TF", "TL")) or (
                code_upper.startswith("T") and len(code_upper) >= 5 and code_upper[1].isdigit()
            ):
                table = "cn_futures_daily_price_bond"
            else:
                table = "cn_futures_daily_price_commodity"
        elif dataset == "futures_positions":
            table = (
                "cn_futures_position_index"
                if code_upper.startswith(("IF", "IC", "IH", "IM"))
                else "cn_futures_position_commodity"
            )
        else:
            table_map = {
                "option_chain": "cn_option_daily_price",
                "option_iv": "cn_option_implied_volatility",
                "commodity_spot": "cn_gold_spot_daily_price",
            }
            table = table_map.get(dataset)
        if table is None:
            raise ProviderError("gjresearch_derivatives_dataset_unknown")
        cap_args = {
            "query_type": "table",
            "table": table,
            "fields": ["*"],
            "limit": bounded_batch,
        }
        return (
            "capability_execute",
            {
                "capability_id": "data.query",
                "capability_version": _CAPABILITY_VERSION_CACHE.get(
                    "data.query", DEFAULT_QUERY_VERSION
                ),
                "arguments": cap_args,
            },
            {
                "upstream_tool": "capability_execute",
                "upstream_capability": "data.query",
                "table": table,
            },
        )

    raise ProviderError("gjresearch_capability_unsupported")


def _is_version_mismatch(response: dict[str, Any]) -> bool:
    if not response.get("isError"):
        return False
    for item in response.get("content", []):
        if isinstance(item, dict) and "CAPABILITY_VERSION_MISMATCH" in str(item.get("text", "")):
            return True
    return False


async def _execute_with_version_refresh(
    session: ClientSession,
    cap_id: str,
    arguments: dict[str, Any],
    default_version: str,
) -> dict[str, Any]:
    call_args = {
        "capability_id": cap_id,
        "capability_version": _CAPABILITY_VERSION_CACHE.get(cap_id, default_version),
        "arguments": arguments,
    }
    called = await session.call_tool("capability_execute", call_args)
    response = called.model_dump(mode="json", by_alias=True)
    if _is_version_mismatch(response):
        desc_call = await session.call_tool("capability_describe", {"capability_id": cap_id})
        desc_payload = extract_mcp_payload(desc_call.model_dump(mode="json", by_alias=True))
        live_ver = desc_payload.get("capability_version") or desc_payload.get("version")
        if isinstance(live_ver, str) and live_ver.strip():
            _CAPABILITY_VERSION_CACHE[cap_id] = live_ver.strip()
            call_args["capability_version"] = live_ver.strip()
            called = await session.call_tool("capability_execute", call_args)
            response = called.model_dump(mode="json", by_alias=True)
    return response


async def _resolve_table_fields(session: ClientSession, table: str) -> list[str]:
    cached = _TABLE_FIELDS_CACHE.get(table)
    if cached:
        return list(cached)
    detail_resp = await _execute_with_version_refresh(
        session,
        "data.table_detail",
        {"table": table},
        DEFAULT_TABLE_DETAIL_VERSION,
    )
    payload = extract_mcp_payload(detail_resp)
    inner = payload.get("result") if isinstance(payload.get("result"), dict) else payload
    raw_fields = inner.get("fields") if isinstance(inner, dict) else None
    resolved: list[str] = []
    if isinstance(raw_fields, list):
        for item in raw_fields:
            if isinstance(item, dict) and isinstance(item.get("name"), str):
                if item.get("selectable", True):
                    resolved.append(item["name"])
            elif isinstance(item, str):
                resolved.append(item)
    selected = resolved[:15]
    if selected:
        _TABLE_FIELDS_CACHE[table] = selected
    return list(selected)


async def _call_mcp(
    token: str,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: int = REQUEST_TIMEOUT_SECONDS,
) -> tuple[dict[str, Any], bytes]:
    call_args = dict(arguments)
    cap_id = call_args.get("capability_id") or call_args.get("capability")
    async with (
        asyncio.timeout(timeout),
        httpx.AsyncClient(
            **build_httpx_client_kwargs(
                timeout=float(timeout),
                transport=transport,
                headers={"Authorization": "Bearer " + token},
                follow_redirects=False,
                strip_proxy=True,
            )
        ) as http,
        streamable_http_client(ENDPOINT, http_client=http) as (read, write),  # type: ignore[arg-type]
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        if tool_name == "capability_execute" and isinstance(cap_id, str) and cap_id:
            inner_args = dict(call_args.get("arguments") or {})
            if (
                cap_id == "data.query"
                and inner_args.get("query_type") == "table"
                and inner_args.get("fields") == ["*"]
                and isinstance(inner_args.get("table"), str)
            ):
                resolved_fields = await _resolve_table_fields(session, inner_args["table"])
                if resolved_fields:
                    inner_args["fields"] = resolved_fields
            default_ver = (
                DEFAULT_CATALOG_VERSION
                if cap_id == "data.catalog"
                else (
                    DEFAULT_TABLE_DETAIL_VERSION
                    if cap_id == "data.table_detail"
                    else DEFAULT_QUERY_VERSION
                )
            )
            response = await _execute_with_version_refresh(session, cap_id, inner_args, default_ver)
        else:
            called = await session.call_tool(tool_name, call_args)
            response = called.model_dump(mode="json", by_alias=True)
    raw = json.dumps(response, ensure_ascii=False).encode("utf-8")
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderError("gjresearch_response_too_large")
    return response, raw


def _request_failure(exc: BaseException) -> str:
    if isinstance(exc, ExceptionGroup):
        codes = {_request_failure(child) for child in exc.exceptions}
        if len(codes) == 1:
            return codes.pop()
    # TaskGroup wraps quote failures. Only expose exact, non-sensitive identity codes.
    if isinstance(exc, ProviderError) and (code := str(exc)) in (
        "gjresearch_security_inactive_or_unsupported",
        "gjresearch_security_ambiguous",
        "gjresearch_identity_mismatch",
    ):
        return code
    if isinstance(exc, httpx.HTTPStatusError) and exc.request.url == httpx.URL(ENDPOINT):
        if exc.response.status_code == 401:
            return "gjresearch_credential_missing"
        if exc.response.status_code == 403:
            return "gjresearch_data_access_denied"
    return "gjresearch_request_failed"


async def fetch(
    query: Any,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
) -> Result:
    """Execute a read-only GJ-Research MCP query with strict PIT and size gates."""
    started = time.perf_counter()
    result = Result(provider_id=SOURCE, source_url=ENDPOINT)
    if (
        query.capability == "external_data"
        and query.parameters.get("dataset", "catalog") == "catalog"
    ):
        result.rows = inventory_rows(SOURCE)
        result.status = "snapshot"
        result.limitations = ["catalog_not_live_data"]
        return result

    try:
        if query.as_of is not None or query.purpose == "backtest" or query.required_semantics:
            raise ProviderError("gjresearch_historical_semantics_unverified")
        if connections is None:
            raise ProviderError("gjresearch_credential_missing")
        token = await asyncio.to_thread(connections.read_source_secret, SOURCE)
        if not isinstance(token, str) or not token.strip():
            raise ProviderError("gjresearch_credential_missing")

        if query.capability == "search_assets":
            from ..asset_global_directory import search_gj_assets

            return await search_gj_assets(query, transport=transport, connections=connections)
        if (
            query.capability == "external_data"
            and query.parameters.get("dataset") == "index_constituents"
        ):
            from .overseas_indices import fetch_index_constituents

            return await fetch_index_constituents(
                query, transport=transport, connections=connections
            )

        async def read_table(params):
            arguments = {
                "capability_id": "data.query",
                "capability_version": DEFAULT_QUERY_VERSION,
                "arguments": params,
            }
            response, raw = await _call_mcp(
                token, "capability_execute", arguments, transport=transport
            )
            return extract_mcp_payload(response), raw

        if query.capability == "index_data" or (
            query.capability == "market_bars" and query.parameters.get("asset_type") == "index"
        ):
            from .gjresearch_index_data import fetch_index_data

            return await fetch_index_data(query, result, read_table)
        if query.capability == "market_snapshot":
            return await fetch_closing_quotes(query, result, read_table, normalize_hk_code)

        if query.capability == "derivatives_data" and query.parameters.get(
            "dataset", "futures_kline"
        ) in {"commodity_spot", "futures_kline"}:
            from .gjresearch_derivatives import fetch_derivatives

            return await fetch_derivatives(query, result, read_table)
        if (query.capability == "market_bars" and query.parameters.get("asset_type") == "bond") or (
            query.capability == "bond_data"
            and not query.parameters.get("question")
            and query.parameters.get("dataset", "bond_market_data")
            in {"bond_market_data", "bond_basicinfo", "convertible_bond"}
        ):
            from .gjresearch_derivatives import fetch_bond, is_cn_exchange_bond_code

            if query.capability == "market_bars" or is_cn_exchange_bond_code(
                query.parameters.get("asset") or query.parameters.get("code")
            ):
                return await fetch_bond(query, result, read_table)

        asset = str(query.parameters.get("asset", "")).strip().upper()
        hk = asset.endswith(".HK") or bool(
            _HK_CODE_PATTERN.fullmatch(asset) and asset.startswith("HK")
        )
        if (
            query.capability in ("market_bars", "financials", "company_profile")
            and query.parameters.get("asset_type", "stock") == "stock"
            and (hk or asset.endswith(".US"))
        ):

            return await fetch_equity(
                query, result, read_table, normalize_hk_code(asset) if hk else None
            )

        tool_name, arguments, meta = _build_capability_call(query)
        response, raw = await _call_mcp(token, tool_name, arguments, transport=transport)
        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1
        payload = extract_mcp_payload(response)

        if meta.get("action") == "report_read":
            data = payload.get("data", payload)
            status = data.get("status") if isinstance(data, dict) else None
            content = data.get("content", "") if isinstance(data, dict) else ""
            row = dict(data) if isinstance(data, dict) else {"content": str(data)}
            result.rows = [row]
            result.provider_total = 1
            result.pagination_complete = True
            if status == "empty" or not content:
                result.status = "partial"
                result.limitations.append("fulltext_empty_fallback_abstract")
            else:
                result.status = "snapshot"
            result.metadata = {
                "schema_version": "gjresearch-report-read-v1",
                **meta,
                "raw_format": "mcp_tool_result_json",
                "historical_point_in_time": False,
                "formal_backtest_eligible": False,
            }
            log.info(
                "gjresearch_report_read_completed",
                report_source=meta.get("report_source"),
                status=result.status,
            )
            return result

        rows, provider_total, complete = _extract_rows(payload)
        limit = query.parameters.get("limit", DEFAULT_BATCH_SIZE)
        if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
            limit = DEFAULT_BATCH_SIZE
        result.rows = rows[:limit]
        result.provider_total = provider_total
        result.pagination_complete = complete and len(rows) <= limit
        result.status = "snapshot" if result.rows else "empty"
        result.limitations = [
            "provider_native_fields",
            "historical_pit_not_verified",
        ]
        if not result.pagination_complete:
            result.limitations.append("remaining_provider_pages")
        result.metadata = {
            "schema_version": "gjresearch-mcp-v1",
            **meta,
            "raw_format": "mcp_tool_result_json",
            "historical_point_in_time": False,
            "formal_backtest_eligible": False,
        }
        log.info(
            "gjresearch_query_completed",
            capability=query.capability,
            rows=len(result.rows),
            status=result.status,
        )
    except asyncio.CancelledError:
        log.info("gjresearch_query_cancelled", capability=query.capability)
        raise
    except (
        ProviderError,
        CredentialStoreError,
        httpx.HTTPError,
        TimeoutError,
        ValueError,
        TypeError,
        ExceptionGroup,
    ) as exc:
        code = str(exc) if isinstance(exc, ProviderError) else _request_failure(exc)
        result.status = "failed"
        # Audit and history read the first code before any data coverage notes.
        result.limitations.insert(0, code)
        log.warning(
            "gjresearch_query_failed",
            provider=SOURCE,
            capability=query.capability,
            code=code,
            error_code=str(sanitize_http_error(exc)),
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            error_type=type(exc).__name__,
        )
    return result


async def verify_gjresearch_authorization(
    connections: Any,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Verify ext_gjresearch API key with bounded handshake and root catalog browse only."""
    started = time.perf_counter()
    try:
        if connections is None:
            raise ProviderError("gjresearch_credential_missing")
        token = await asyncio.to_thread(connections.read_source_secret, SOURCE)
        if not isinstance(token, str) or not token.strip():
            raise ProviderError("gjresearch_credential_missing")
        async with (
            asyncio.timeout(VERIFY_TIMEOUT_SECONDS),
            httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=float(VERIFY_TIMEOUT_SECONDS),
                    transport=transport,
                    headers={"Authorization": "Bearer " + token},
                    follow_redirects=False,
                    strip_proxy=True,
                )
            ) as http,
            streamable_http_client(ENDPOINT, http_client=http) as (read, write),  # type: ignore[arg-type]
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            listed = await session.list_tools()
            tools = getattr(listed, "tools", None) or []
            tool_names = {getattr(item, "name", "") for item in tools}
            tool_count = len(tools)
            if not META_TOOLS.issubset(tool_names):
                raise ProviderError("gjresearch_meta_tools_missing")
            called = await session.call_tool("capability_browse", {"path": "/", "recursive": False})
            extract_mcp_payload(called.model_dump(mode="json", by_alias=True))
    except (
        ProviderError,
        CredentialStoreError,
        httpx.HTTPError,
        TimeoutError,
        ValueError,
        TypeError,
        ExceptionGroup,
    ) as exc:
        log_provider_http_failure(
            log,
            "gjresearch_verify_failed",
            provider=SOURCE,
            exc=exc,
            started_at=started,
            source_id=SOURCE,
        )
        raise StoreError(
            "国金金工 GJ-Research MCP 授权未验证，请核对 API Key 或网络连接",
            "source_authorization_unverified",
            409,
        ) from None
    log.info("gjresearch_authorization_verified", source_id=SOURCE, tool_count=tool_count)
    return {
        "status": "authenticated",
        "source_id": SOURCE,
        "checked_at": datetime.now(UTC).isoformat(),
        "tool_count": tool_count,
        "message": "国金金工 GJ-Research MCP 授权与目录握手验证通过（未下载业务数据）",
    }
