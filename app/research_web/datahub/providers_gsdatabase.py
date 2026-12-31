"""Guosheng Securities Financial Engineering (GSDatabase) official OpenAPI provider.

Provides read-only access to `https://gsdatabase.net:21985/api` covering four canonical
datasets under the `quant_factor_data` domain:
- `gs_factors`: 7 high-frequency L2/tick/orderbook factor clusters (115 alpha factors),
  7 composite signals, 275 legacy factors, Barra factor returns, ETF flow factors,
  daily IC/backtest series, performance summaries, and factor research PDF listings.
- `gs_portfolios`: 14 A-share index-enhancement portfolios & ETF flow rotation portfolios
  (metadata, performance, daily backtest NAV, actual holdings weights, and overview).
- `gs_rotation`: 16 style factors (odds/trend/crowding/composite rank) and industry
  rotation across 29 CITIC Level-1 industries and 50 sector ETFs.
- `gs_macro`: Six-cycle model, implied cycle, USD liquidity index, foreign sentiment
  (OFR FSI / Citi RAI / China CDS), multi-asset ETF allocation, and asset timing signals.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
from typing import Any

import httpx

from core.observability import get_logger

from .connections import CredentialStoreError
from .contracts import BusinessQuery
from .provider_http import (
    RetryPolicy,
    TimeoutBudget,
    async_request_with_retry,
    build_httpx_client_kwargs,
    log_provider_http_failure,
    sanitize_http_error,
)
from .providers import MAX_QUERY_BYTES, MAX_ROWS, ProviderError, Result

log = get_logger(__name__)

BASE_URL = "https://gsdatabase.net:21985/api"
TIMEOUT_SECONDS = 25.0
_GS_RETRY_POLICY = RetryPolicy(max_attempts=2, base_delay=0.1, max_delay=0.5)
TOKEN_TTL_SECONDS = 6 * 3600
DEFAULT_LIMIT = 100
MAX_GS_ROWS = min(2000, MAX_ROWS)

_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATE_COMPACT_RE = re.compile(r"^\d{8}$")
_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_.\u4e00-\u9fff-]{1,128}$")

_TOKEN_LOCK = threading.Lock()
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}

_FACTOR_VIEWS = frozenset(
    {
        "factor_list",
        "fc_list",
        "factor_meta",
        "fund_factor_list",
        "alpha_factor",
        "fc_factor",
        "legacy_factor",
        "fund_factor",
        "barra_factor_return",
        "factor_performance",
        "factor_ic_daily",
        "factor_backtest_daily",
        "reports",
    }
)
_PORTFOLIO_VIEWS = frozenset(
    {
        "portfolio_list",
        "portfolio_performance",
        "portfolio_backtest_daily",
        "portfolio_holdings",
        "fund_portfolio_list",
        "fund_portfolio_performance",
        "fund_portfolio_backtest_daily",
        "fund_portfolio_holdings",
        "overview",
    }
)
_ROTATION_VIEWS = frozenset(
    {
        "style",
        "industry",
        "style_latest",
        "industry_citic_latest",
        "industry_etf_latest",
    }
)
_MACRO_VIEWS = frozenset(
    {
        "six_cycle",
        "usd_liquidity",
        "foreign_sentiment",
        "multi_asset",
        "implied_cycle",
        "timing",
        "modules",
    }
)


def clear_token_cache() -> None:
    """Clear cached Bearer tokens (primarily for tests)."""
    with _TOKEN_LOCK:
        _TOKEN_CACHE.clear()


def _parse_limit(raw: Any, default: int = DEFAULT_LIMIT) -> int:
    if raw is None:
        return default
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= MAX_GS_ROWS:
        raise ProviderError("invalid_limit")
    return raw


def _fmt_yyyymmdd(raw: Any) -> str | None:
    if raw is None or raw == "":
        return None
    text = str(raw).strip()
    if _DATE_COMPACT_RE.fullmatch(text):
        return text
    if _DATE_ISO_RE.fullmatch(text):
        return text.replace("-", "")
    raise ProviderError("invalid_date_format")


def _fmt_iso_date(raw: Any) -> str | None:
    compact = _fmt_yyyymmdd(raw)
    if compact is None:
        return None
    return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"


def _clean_text(raw: Any, *, max_len: int = 128) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if len(text) > max_len or any(ord(ch) < 32 for ch in text):
        raise ProviderError("invalid_parameter")
    return text


def _format_symbols(asset: Any, symbols: Any) -> str | None:
    items: list[str] = []
    if asset:
        items.append(str(asset).strip().upper())
    if isinstance(symbols, str) and symbols.strip():
        items.extend(part.strip().upper() for part in symbols.split(",") if part.strip())
    elif isinstance(symbols, list):
        items.extend(str(part).strip().upper() for part in symbols if str(part).strip())
    if not items:
        return None
    deduped = list(dict.fromkeys(items))
    if len(deduped) > 200:
        raise ProviderError("too_many_symbols")
    return ",".join(deduped)


def _resolve_auth_credentials(connections: Any) -> tuple[str | None, str | None, str | None]:
    """Return (static_token, username, password) without ever logging secrets."""
    if connections is not None:
        try:
            accounts = connections.read_gsdatabase_accounts()
        except CredentialStoreError as exc:
            log.warning(
                "gsdatabase_credential_store_unavailable",
                provider="gsdatabase",
                error_code=str(sanitize_http_error(exc)),
                error_type=type(exc).__name__,
            )
            accounts = []
        if accounts:
            first = accounts[0]
            username = first.get("username", "").strip()
            password = first.get("password", "").strip()
            if username.lower() in {"token", "api_token", "bearer"} and password:
                return password, None, None
            if username and password:
                return None, username, password
    env_token = os.environ.get("GSDATABASE_TOKEN", "").strip()
    if env_token:
        return env_token, None, None
    env_user = os.environ.get("GSDATABASE_USERNAME", "").strip()
    env_pass = os.environ.get("GSDATABASE_PASSWORD", "").strip()
    if env_user and env_pass:
        return None, env_user, env_pass
    raise ProviderError("gsdatabase_credentials_missing")


def _client(transport: Any = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        **build_httpx_client_kwargs(
            timeout=TIMEOUT_SECONDS,
            transport=transport,
            base_url=BASE_URL,
            headers={"Accept": "application/json"},
            follow_redirects=False,
            strip_proxy=True,
            verify=True,
        )
    )


async def _obtain_token(
    client: httpx.AsyncClient,
    *,
    connections: Any,
    force_refresh: bool = False,
) -> str:
    static_token, username, password = await asyncio.to_thread(
        _resolve_auth_credentials, connections
    )
    if static_token:
        return static_token
    assert username and password
    now = time.monotonic()
    if not force_refresh:
        with _TOKEN_LOCK:
            cached = _TOKEN_CACHE.get(username)
            if cached and cached[1] > now:
                return cached[0]
    started = time.perf_counter()
    try:
        resp = await async_request_with_retry(
            client,
            "POST",
            "/auth/login",
            json_body={"username": username, "password": password},
            policy=_GS_RETRY_POLICY,
            budget=TimeoutBudget(TIMEOUT_SECONDS),
            passthrough_statuses=frozenset({401, 403}),
            status_error_mapper=lambda code: f"gsdatabase_login_http_{code}",
            provider="gsdatabase",
        )
    except ProviderError as exc:
        code = str(exc)
        if code.startswith("gsdatabase_"):
            raise
        log_provider_http_failure(
            log,
            "gsdatabase_login_network_error",
            provider="gsdatabase",
            exc=exc,
            started_at=started,
        )
        raise ProviderError("gsdatabase_network_error") from None
    except httpx.HTTPError as exc:
        log_provider_http_failure(
            log,
            "gsdatabase_login_network_error",
            provider="gsdatabase",
            exc=exc,
            started_at=started,
        )
        raise ProviderError("gsdatabase_network_error") from exc
    if resp.status_code in {401, 403}:
        raise ProviderError("gsdatabase_auth_failed")
    if resp.status_code != 200:
        raise ProviderError(f"gsdatabase_login_http_{resp.status_code}")
    try:
        payload = resp.json()
    except ValueError as exc:
        raise ProviderError("gsdatabase_invalid_response") from exc
    token = payload.get("token") or payload.get("access_token")
    if not isinstance(token, str) or not token.strip():
        raise ProviderError("gsdatabase_auth_failed")
    with _TOKEN_LOCK:
        _TOKEN_CACHE[username] = (token, now + TOKEN_TTL_SECONDS)
    return token


async def _request_json(
    client: httpx.AsyncClient,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    connections: Any,
) -> dict[str, Any]:
    token = await _obtain_token(client, connections=connections, force_refresh=False)
    for attempt in range(2):
        started = time.perf_counter()
        try:
            resp = await async_request_with_retry(
                client,
                "GET",
                path,
                params={k: v for k, v in (params or {}).items() if v is not None},
                headers={"Authorization": f"Bearer {token}"},
                policy=_GS_RETRY_POLICY,
                budget=TimeoutBudget(TIMEOUT_SECONDS),
                passthrough_statuses=frozenset({401, 403, 404, 422}),
                status_error_mapper=lambda code: f"gsdatabase_http_{code}",
                provider="gsdatabase",
            )
        except ProviderError as exc:
            code = str(exc)
            if code.startswith("gsdatabase_"):
                raise
            log_provider_http_failure(
                log,
                "gsdatabase_request_network_error",
                provider="gsdatabase",
                exc=exc,
                started_at=started,
                path=path,
            )
            raise ProviderError("gsdatabase_network_error") from None
        except httpx.HTTPError as exc:
            log_provider_http_failure(
                log,
                "gsdatabase_request_network_error",
                provider="gsdatabase",
                exc=exc,
                started_at=started,
                path=path,
            )
            raise ProviderError("gsdatabase_network_error") from exc
        if resp.status_code == 401 and attempt == 0:
            token = await _obtain_token(client, connections=connections, force_refresh=True)
            continue
        if resp.status_code in {401, 403}:
            raise ProviderError("gsdatabase_auth_failed")
        if resp.status_code == 422:
            try:
                detail = resp.json().get("msg") or "invalid_parameter"
            except ValueError:
                detail = "invalid_parameter"
            raise ProviderError(f"gsdatabase_invalid_parameter: {detail}")
        if resp.status_code == 404:
            raise ProviderError("gsdatabase_not_found")
        if resp.status_code != 200:
            raise ProviderError(f"gsdatabase_http_{resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError("gsdatabase_invalid_response") from exc
        if isinstance(data, dict) and data.get("code") not in (None, 0):
            raise ProviderError(f"gsdatabase_api_error: {data.get('msg') or data.get('code')}")
        return data
    raise ProviderError("gsdatabase_auth_failed")


def _zip_v1_rows(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], bool, str | None]:
    body = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(body, dict):
        return [], False, None
    fields = body.get("fields") or []
    items = body.get("items") or []
    rows = [
        dict(zip(fields, row))
        for row in items
        if isinstance(row, (list, tuple)) and len(row) == len(fields)
    ]
    return rows, bool(body.get("has_more")), body.get("next_cursor")


async def _fetch_dataset_dates(
    client: httpx.AsyncClient,
    dataset_id: str,
    *,
    extra_params: dict[str, Any] | None = None,
    connections: Any,
) -> list[str]:
    started = time.perf_counter()
    try:
        payload = await _request_json(
            client,
            f"/datasets/{dataset_id}/dates",
            params=extra_params,
            connections=connections,
        )
    except ProviderError as exc:
        log_provider_http_failure(
            log,
            "gsdatabase_dataset_dates_unavailable",
            provider="gsdatabase",
            exc=exc,
            started_at=started,
            dataset_id=dataset_id,
        )
        return []
    dates = payload.get("dates") if isinstance(payload, dict) else None
    if not isinstance(dates, list):
        return []
    return [str(d) for d in dates if d]


def _flatten_macro_latest(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    as_of = payload.get("as_of") if isinstance(payload, dict) else None
    raw_rows = payload.get("rows") if isinstance(payload, dict) else None
    if not isinstance(raw_rows, list):
        return [], as_of
    flattened: list[dict[str, Any]] = []
    for entry in raw_rows:
        if not isinstance(entry, dict):
            continue
        row: dict[str, Any] = {
            "as_of": as_of,
            "entity_key": entry.get("entity_key"),
            "display_name": entry.get("display_name"),
            "category": entry.get("category"),
            "code": entry.get("code"),
        }
        values = entry.get("values")
        if isinstance(values, dict):
            for metric_key, metric_obj in values.items():
                if isinstance(metric_obj, dict):
                    row[metric_key] = metric_obj.get("value")
                    if metric_obj.get("chg_1w") is not None:
                        row[f"{metric_key}_chg_1w"] = metric_obj.get("chg_1w")
                    if metric_obj.get("date") and not row.get("latest_date"):
                        row["latest_date"] = metric_obj.get("date")
                else:
                    row[metric_key] = metric_obj
        flattened.append(row)
    return flattened, as_of


def _build_result(
    rows: list[dict[str, Any]],
    *,
    source_url: str,
    as_of: str | None = None,
    has_more: bool = False,
    next_cursor: str | None = None,
    extra_limitations: list[str] | None = None,
) -> Result:
    serialized = json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8")
    if len(serialized) > MAX_QUERY_BYTES:
        raise ProviderError("response_too_large")
    limitations = [
        "gsdatabase_non_pit_vendor_data",
        *(extra_limitations or []),
    ]
    if has_more:
        limitations.append("truncated_has_more")
    if next_cursor:
        limitations.append(f"next_cursor:{next_cursor}")
    if as_of is None and rows:
        for key in ("date", "as_of", "end_date", "latest_date"):
            vals = [str(r[key]) for r in rows if isinstance(r, dict) and r.get(key)]
            if vals:
                as_of = max(vals)
                break
    return Result(
        rows=rows,
        raw=[serialized],
        status="complete" if rows else "empty",
        source_url=source_url,
        pages_fetched=1,
        pagination_complete=not has_more,
        as_of=as_of,
        fields={k: None for k in (rows[0].keys() if rows else ())},
        limitations=limitations,
        raw_bytes=len(serialized),
        provider_id="gsdatabase",
    )


async def _fetch_gs_factors(
    client: httpx.AsyncClient,
    params: dict[str, Any],
    *,
    connections: Any,
) -> Result:
    view = str(params.get("view") or "factor_list").strip()
    if view not in _FACTOR_VIEWS:
        raise ProviderError("invalid_gs_factors_view")
    limit = _parse_limit(params.get("limit"), DEFAULT_LIMIT)
    schema_name = _clean_text(params.get("schema_name"))
    factor_name = _clean_text(params.get("factor_name"))
    fc_name = _clean_text(params.get("fc_name"))
    factor_type = _clean_text(params.get("factor_type"))
    factor_table = _clean_text(params.get("factor_table"))
    universe = _clean_text(params.get("universe"))
    group_id = _clean_text(params.get("group_id"))
    query_kw = _clean_text(params.get("query"))
    symbols = _format_symbols(params.get("asset"), params.get("symbols"))
    trade_date = _fmt_yyyymmdd(params.get("trade_date"))
    start_date = _fmt_yyyymmdd(params.get("start_date")) or trade_date
    end_date = _fmt_yyyymmdd(params.get("end_date")) or trade_date
    cursor = _clean_text(params.get("cursor"), max_len=256)

    if view == "reports":
        if not schema_name or not _IDENTIFIER_RE.fullmatch(schema_name):
            raise ProviderError("schema_name_required")
        payload = await _request_json(
            client, f"/factors/{schema_name}/reports", connections=connections
        )
        items = payload if isinstance(payload, list) else payload.get("reports", [])
        rows = [
            {
                "schema_name": schema_name,
                "filename": item.get("filename"),
                "size_bytes": item.get("size"),
                "download_path": f"{BASE_URL}/factors/{schema_name}/reports/{item.get('filename')}",
            }
            for item in items
            if isinstance(item, dict)
        ][:limit]
        return _build_result(rows, source_url=f"{BASE_URL}/factors/{schema_name}/reports")

    api_params: dict[str, Any] = {"limit": limit, "cursor": cursor}
    if view in {"factor_list", "fc_list", "factor_meta", "fund_factor_list"}:
        if view == "factor_meta" and factor_table:
            api_params["factor_table"] = factor_table
        if query_kw or schema_name:
            api_params["limit"] = MAX_GS_ROWS
        payload = await _request_json(
            client, f"/v1/data/{view}", params=api_params, connections=connections
        )
        rows, has_more, next_cursor = _zip_v1_rows(payload)
        if schema_name:
            rows = [r for r in rows if str(r.get("schema_name", "")) == schema_name]
        if query_kw:
            kw_low = query_kw.lower()
            rows = [
                r
                for r in rows
                if kw_low
                in " ".join(
                    str(r.get(k, ""))
                    for k in (
                        "schema_name",
                        "factor_name",
                        "fc_name",
                        "description",
                        "schema_description",
                        "exp",
                    )
                ).lower()
            ]
        rows = rows[:limit]
        return _build_result(
            rows,
            source_url=f"{BASE_URL}/v1/data/{view}",
            has_more=has_more and not (query_kw or schema_name),
            next_cursor=None if (query_kw or schema_name) else next_cursor,
        )

    if view in {"alpha_factor", "fund_factor"}:
        if not schema_name or not factor_name:
            raise ProviderError("schema_and_factor_name_required")
        api_params.update({"schema_name": schema_name, "factor_name": factor_name})
        if not start_date and not end_date and not symbols:
            dates = await _fetch_dataset_dates(
                client,
                view,
                extra_params={"schema_name": schema_name, "factor_name": factor_name},
                connections=connections,
            )
            if dates:
                start_date = end_date = dates[-1]
    elif view == "fc_factor":
        if not fc_name:
            raise ProviderError("fc_name_required")
        api_params["fc_name"] = fc_name
        if not start_date and not end_date and not symbols:
            dates = await _fetch_dataset_dates(
                client, view, extra_params={"fc_name": fc_name}, connections=connections
            )
            if dates:
                start_date = end_date = dates[-1]
    elif view == "legacy_factor":
        if factor_type not in {"financial", "trading", "barra"}:
            raise ProviderError("invalid_legacy_factor_type")
        api_params["factor_type"] = factor_type
        if not start_date and not end_date and not symbols:
            dates = await _fetch_dataset_dates(
                client,
                view,
                extra_params={"factor_type": factor_type},
                connections=connections,
            )
            if dates:
                start_date = end_date = dates[-1]
    elif view in {"factor_ic_daily", "factor_backtest_daily"}:
        if not schema_name or not factor_name:
            raise ProviderError("schema_and_factor_name_required")
        api_params.update({"schema_name": schema_name, "factor_name": factor_name})
        if universe:
            api_params["universe"] = universe
        if group_id and view == "factor_backtest_daily":
            api_params["group_id"] = group_id
        if not start_date and not end_date:
            dates = await _fetch_dataset_dates(
                client,
                view,
                extra_params={"schema_name": schema_name, "factor_name": factor_name},
                connections=connections,
            )
            if dates:
                start_date = dates[-min(limit, len(dates))]
                end_date = dates[-1]
    elif view == "factor_performance":
        if universe:
            api_params["universe"] = universe
    elif view == "barra_factor_return" and not start_date and not end_date:
        dates = await _fetch_dataset_dates(client, view, connections=connections)
        if dates:
            start_date = dates[-min(limit, len(dates))]
            end_date = dates[-1]

    if start_date:
        api_params["start_date"] = start_date
    if end_date:
        api_params["end_date"] = end_date
    if symbols and view in {"alpha_factor", "fc_factor", "legacy_factor", "fund_factor"}:
        api_params["symbols"] = symbols

    payload = await _request_json(
        client, f"/v1/data/{view}", params=api_params, connections=connections
    )
    rows, has_more, next_cursor = _zip_v1_rows(payload)
    return _build_result(
        rows,
        source_url=f"{BASE_URL}/v1/data/{view}",
        has_more=has_more,
        next_cursor=next_cursor,
    )


async def _fetch_gs_portfolios(
    client: httpx.AsyncClient,
    params: dict[str, Any],
    *,
    connections: Any,
) -> Result:
    view = str(params.get("view") or "overview").strip()
    if view not in _PORTFOLIO_VIEWS:
        raise ProviderError("invalid_gs_portfolios_view")
    limit = _parse_limit(params.get("limit"), DEFAULT_LIMIT)
    portfolio_name = _clean_text(params.get("portfolio_name"))
    universe = _clean_text(params.get("universe"))
    symbols = _format_symbols(params.get("asset"), params.get("symbols"))
    trade_date = _fmt_yyyymmdd(params.get("trade_date"))
    start_date = _fmt_yyyymmdd(params.get("start_date")) or trade_date
    end_date = _fmt_yyyymmdd(params.get("end_date")) or trade_date
    cursor = _clean_text(params.get("cursor"), max_len=256)

    if view == "overview":
        payload = await _request_json(client, "/overview/portfolios", connections=connections)
        rows = payload.get("rows") or []
        if portfolio_name:
            rows = [r for r in rows if r.get("portfolio_name") == portfolio_name]
        if universe:
            rows = [r for r in rows if r.get("universe") == universe]
        return _build_result(
            rows[:limit],
            source_url=f"{BASE_URL}/overview/portfolios",
            as_of=payload.get("as_of"),
        )

    api_params: dict[str, Any] = {"limit": limit, "cursor": cursor}
    if view in {"portfolio_performance", "fund_portfolio_performance"}:
        if universe:
            api_params["universe"] = universe
    elif view in {"portfolio_backtest_daily", "fund_portfolio_backtest_daily"}:
        if not portfolio_name:
            raise ProviderError("portfolio_name_required")
        api_params["portfolio_name"] = portfolio_name
        if universe:
            api_params["universe"] = universe
        if not start_date and not end_date:
            dates = await _fetch_dataset_dates(
                client,
                view,
                extra_params={"portfolio_name": portfolio_name},
                connections=connections,
            )
            if dates:
                start_date = dates[-min(limit, len(dates))]
                end_date = dates[-1]
    elif view in {"portfolio_holdings", "fund_portfolio_holdings"}:
        if not portfolio_name or not universe:
            raise ProviderError("portfolio_name_and_universe_required")
        api_params.update({"portfolio_name": portfolio_name, "universe": universe})
        if symbols:
            api_params["symbols"] = symbols
        if not start_date and not end_date:
            dates = await _fetch_dataset_dates(
                client,
                view,
                extra_params={"portfolio_name": portfolio_name, "universe": universe},
                connections=connections,
            )
            if dates:
                start_date = end_date = dates[-1]

    if start_date:
        api_params["start_date"] = start_date
    if end_date:
        api_params["end_date"] = end_date

    payload = await _request_json(
        client, f"/v1/data/{view}", params=api_params, connections=connections
    )
    rows, has_more, next_cursor = _zip_v1_rows(payload)
    return _build_result(
        rows,
        source_url=f"{BASE_URL}/v1/data/{view}",
        has_more=has_more,
        next_cursor=next_cursor,
    )


async def _fetch_gs_rotation(
    client: httpx.AsyncClient,
    params: dict[str, Any],
    *,
    connections: Any,
) -> Result:
    view = str(params.get("view") or "style").strip()
    if view not in _ROTATION_VIEWS:
        raise ProviderError("invalid_gs_rotation_view")
    limit = _parse_limit(params.get("limit"), DEFAULT_LIMIT)
    trade_date = _fmt_yyyymmdd(params.get("trade_date"))
    start_date = _fmt_yyyymmdd(params.get("start_date"))
    end_date = _fmt_yyyymmdd(params.get("end_date"))
    style = _clean_text(params.get("style"))
    industry_type = _clean_text(params.get("industry_type")) or "citic"
    industry = _clean_text(params.get("industry"))
    cursor = _clean_text(params.get("cursor"), max_len=256)

    if view in {"style_latest", "industry_citic_latest", "industry_etf_latest"}:
        module_key = {
            "style_latest": "style",
            "industry_citic_latest": "industry_citic",
            "industry_etf_latest": "industry_etf",
        }[view]
        payload = await _request_json(
            client, f"/macro/{module_key}/latest", connections=connections
        )
        rows, as_of = _flatten_macro_latest(payload)
        return _build_result(
            rows[:limit],
            source_url=f"{BASE_URL}/macro/{module_key}/latest",
            as_of=as_of,
        )

    if view == "style":
        ds_id = "macro_style_factor"
        api_params: dict[str, Any] = {"limit": limit, "cursor": cursor}
        if style:
            api_params["style"] = style
        if trade_date:
            api_params["trade_date"] = trade_date
        elif start_date or end_date:
            if start_date:
                api_params["start_date"] = start_date
            if end_date:
                api_params["end_date"] = end_date
        else:
            dates = await _fetch_dataset_dates(client, ds_id, connections=connections)
            if dates:
                if style:
                    api_params["start_date"] = dates[-min(limit, len(dates))]
                    api_params["end_date"] = dates[-1]
                else:
                    api_params["trade_date"] = dates[-1]
        payload = await _request_json(
            client, f"/v1/data/{ds_id}", params=api_params, connections=connections
        )
        rows, has_more, next_cursor = _zip_v1_rows(payload)
        return _build_result(
            rows,
            source_url=f"{BASE_URL}/v1/data/{ds_id}",
            has_more=has_more,
            next_cursor=next_cursor,
        )

    if industry_type not in {"citic", "etf"}:
        raise ProviderError("invalid_industry_type")
    ds_id = "macro_industry_rotation"
    api_params = {"industry_type": industry_type, "limit": limit, "cursor": cursor}
    if industry:
        api_params["industry"] = industry
    if trade_date:
        api_params["trade_date"] = trade_date
    elif start_date or end_date:
        if start_date:
            api_params["start_date"] = start_date
        if end_date:
            api_params["end_date"] = end_date
    else:
        dates = await _fetch_dataset_dates(
            client,
            ds_id,
            extra_params={"industry_type": industry_type},
            connections=connections,
        )
        if dates:
            if industry:
                api_params["start_date"] = dates[-min(limit, len(dates))]
                api_params["end_date"] = dates[-1]
            else:
                api_params["trade_date"] = dates[-1]
    payload = await _request_json(
        client, f"/v1/data/{ds_id}", params=api_params, connections=connections
    )
    rows, has_more, next_cursor = _zip_v1_rows(payload)
    return _build_result(
        rows,
        source_url=f"{BASE_URL}/v1/data/{ds_id}",
        has_more=has_more,
        next_cursor=next_cursor,
    )


async def _fetch_gs_macro(
    client: httpx.AsyncClient,
    params: dict[str, Any],
    *,
    connections: Any,
) -> Result:
    view = str(params.get("view") or "six_cycle").strip()
    if view not in _MACRO_VIEWS:
        raise ProviderError("invalid_gs_macro_view")
    limit = _parse_limit(params.get("limit"), DEFAULT_LIMIT)
    trade_date = _fmt_yyyymmdd(params.get("trade_date"))
    start_date = _fmt_yyyymmdd(params.get("start_date"))
    end_date = _fmt_yyyymmdd(params.get("end_date"))
    cycle_type = _clean_text(params.get("cycle_type"))
    entity = _clean_text(params.get("entity"))
    metrics = _clean_text(params.get("metrics"), max_len=256)
    cursor = _clean_text(params.get("cursor"), max_len=256)

    if view == "modules":
        payload = await _request_json(client, "/macro/modules", connections=connections)
        mods = payload.get("modules") or []
        rows = [
            {
                "module_key": m.get("module_key"),
                "title": m.get("title"),
                "freq": m.get("freq"),
                "latest_date": m.get("latest_date"),
                "intro": m.get("intro"),
                "entity_count": len(m.get("entities") or []),
                "entities": [
                    e.get("entity_key") for e in (m.get("entities") or []) if isinstance(e, dict)
                ],
            }
            for m in mods
            if isinstance(m, dict)
        ][:limit]
        return _build_result(rows, source_url=f"{BASE_URL}/macro/modules")

    if view in {"multi_asset", "implied_cycle", "timing"}:
        if entity or start_date or end_date:
            series_params: dict[str, Any] = {}
            if entity:
                series_params["entity"] = entity
            elif view == "implied_cycle":
                series_params["entity"] = "model"
            if metrics:
                series_params["metrics"] = metrics
            iso_start = _fmt_iso_date(start_date)
            iso_end = _fmt_iso_date(end_date)
            if iso_start:
                series_params["start"] = iso_start
            if iso_end:
                series_params["end"] = iso_end
            payload = await _request_json(
                client, f"/macro/{view}/series", params=series_params, connections=connections
            )
            series_rows = payload.get("rows") or payload.get("series") or []
            if isinstance(series_rows, list):
                rows = [r for r in series_rows if isinstance(r, dict)][-limit:]
            else:
                rows = [{"module": view, "payload": payload}]
            return _build_result(rows, source_url=f"{BASE_URL}/macro/{view}/series")
        payload = await _request_json(client, f"/macro/{view}/latest", connections=connections)
        rows, as_of = _flatten_macro_latest(payload)
        return _build_result(
            rows[:limit], source_url=f"{BASE_URL}/macro/{view}/latest", as_of=as_of
        )

    ds_map = {
        "six_cycle": "macro_six_cycle",
        "usd_liquidity": "macro_usd_liquidity",
        "foreign_sentiment": "macro_foreign_sentiment",
    }
    ds_id = ds_map[view]
    api_params: dict[str, Any] = {"limit": limit, "cursor": cursor}
    if view == "six_cycle" and cycle_type:
        api_params["cycle_type"] = cycle_type
    if trade_date:
        api_params["trade_date"] = trade_date
    elif start_date or end_date:
        if start_date:
            api_params["start_date"] = start_date
        if end_date:
            api_params["end_date"] = end_date
    else:
        dates = await _fetch_dataset_dates(client, ds_id, connections=connections)
        if dates:
            api_params["start_date"] = dates[-min(limit, len(dates))]
            api_params["end_date"] = dates[-1]

    payload = await _request_json(
        client, f"/v1/data/{ds_id}", params=api_params, connections=connections
    )
    rows, has_more, next_cursor = _zip_v1_rows(payload)
    return _build_result(
        rows,
        source_url=f"{BASE_URL}/v1/data/{ds_id}",
        has_more=has_more,
        next_cursor=next_cursor,
    )


async def fetch(
    query: BusinessQuery,
    *,
    transport: Any = None,
    connections: Any = None,
) -> Result:
    """Execute a structured GSDatabase query under the quant_factor_data capability."""
    if query.capability != "quant_factor_data":
        raise ProviderError("unsupported_gsdatabase_capability")
    if query.purpose == "backtest" or query.as_of is not None:
        raise ProviderError("pit_not_certified")

    params = dict(query.parameters or {})
    dataset = str(params.get("dataset") or "").strip()
    async with _client(transport=transport) as client:
        if dataset == "gs_factors":
            result = await _fetch_gs_factors(client, params, connections=connections)
        elif dataset == "gs_portfolios":
            result = await _fetch_gs_portfolios(client, params, connections=connections)
        elif dataset == "gs_rotation":
            result = await _fetch_gs_rotation(client, params, connections=connections)
        elif dataset == "gs_macro":
            result = await _fetch_gs_macro(client, params, connections=connections)
        else:
            raise ProviderError("unsupported_gsdatabase_dataset")

    log.info(
        "datahub_gsdatabase_query_completed",
        dataset=dataset,
        view=params.get("view"),
        rows=len(result.rows),
        source_url=result.source_url,
    )
    return result


async def probe(*, transport: Any = None, connections: Any = None) -> dict[str, Any]:
    """Read-only probe validating GSDatabase auth and OpenAPI catalog availability."""
    started = time.perf_counter()
    try:
        async with _client(transport=transport) as client:
            me = await _request_json(client, "/auth/me", connections=connections)
            catalog = await _request_json(client, "/v1/catalog", connections=connections)
            datasets = (catalog.get("data") or {}).get("datasets") or []
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            log.info(
                "datahub_gsdatabase_probe_ok",
                dataset_count=len(datasets),
                company=me.get("company"),
                duration_ms=duration_ms,
            )
            return {
                "health": "healthy",
                "failure_code": None,
                "duration_ms": duration_ms,
                "details": {
                    "dataset_count": len(datasets),
                    "company": me.get("company"),
                },
            }
    except ProviderError as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        code = str(exc).split(":", 1)[0]
        log.warning("datahub_gsdatabase_probe_failed", failure_code=code, duration_ms=duration_ms)
        return {
            "health": "unavailable",
            "failure_code": code,
            "duration_ms": duration_ms,
        }
