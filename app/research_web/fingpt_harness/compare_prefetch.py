"""Deterministic parallel DataHub prefetcher & quantitative comparator for FinGPT `/compare` Studio V2."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from core.asset_registry import benchmark_display_names, overseas_index_meta
from core.observability import get_logger

from ..datahub.contract_policy import (
    ContractViolationError,
    prepare_business_tool_arguments,
    validate_business_tool_arguments,
)
from ..datahub.contracts import BusinessQuery
from ..store import StoreError
from .compare_metrics import (
    _MAX_CHART_POINTS,
    DEFAULT_RISK_FREE_RATE_ANNUAL,
    _align_benchmark_to_dates,
    _align_price_maps,
    _build_compare_chart_spec,
    _build_metric_rows,
    _compute_annual_returns,
    _compute_benchmark_relative_metrics,
    _compute_correlation_matrix,
    _compute_daily_returns,
    _compute_pearson_corr,
    _compute_series_analytics,
    _downsample_indices,
    _extract_cn_cashflow_supplement,
    _extract_cn_financials,
    _extract_cn_indicators_supplement,
    _extract_cn_profitability_supplement,
    _extract_consensus_expect,
    _extract_fund_profile,
    _extract_overseas_cashflow,
    _extract_overseas_financials,
    _fmt_metric_cell,
    format_compare_bundle_for_prompt,
)
from .compare_targets import (
    _BENCHMARK_DISPLAY_NAMES,
    _CN_BOND_RE,
    _CN_ETF_RE,
    _CN_FUND_OF_RE,
    _CN_FUTURES_META,
    _CN_INDEX_RE,
    _COMMODITY_CHUNK_DAYS,
    _FX_META,
    _GLOBAL_COMMODITY_META,
    _LEADING_NUM_RE,
    _NAMED_SYMBOL_ALTS,
    _OVERSEAS_INDEX_META,
    _SGE_SPOT_SYMBOLS,
    _TICKER_TOKEN_RE,
    COMPARE_DIMENSIONS,
    COMPARE_WINDOWS,
    DEFAULT_COMPARE_WINDOW,
    MAX_COMPARE_ASSETS,
    _default_currency_and_unit,
    _extract_bar_amount,
    _extract_bar_turnover_rate,
    _extract_date_str,
    _extract_price,
    _format_custom_window_label,
    _infer_market_and_type,
    _latest_completed_cn_session,
    _lookup_fallback_by_symbol,
    _normalize_asset_class,
    _normalize_symbol_key,
    _parse_cn_number,
    _parse_iso_date_str,
    _parse_yi_value,
    _resolve_compare_profile,
    _resolve_index_kline_candidates,
    _safe_float,
    _split_date_chunks,
    normalize_compare_options,
    resolve_compare_targets,
)
from .mentions import _FALLBACK_TICKERS
from .workspace import SessionWorkspace

log = get_logger(__name__)

_PRIMARY_CALL_TIMEOUT_SECONDS = 10.0
_SECONDARY_CALL_TIMEOUT_SECONDS = 7.0
_FLOW_LOOKBACK_CAL_DAYS = 25
_DEBT_CACHE_TTL_SECONDS = 3600.0
_DEBT_CACHE_MAX_ENTRIES = 256
# Bounded in-process cache of DataHub-verified CN `debt_to_asset_pct` per `(symbol, report_key)`
# so live window/benchmark switches do not repeatedly hit THS balance-ratio upstream.
_CN_DEBT_RATIO_CACHE: dict[tuple[str, str], tuple[float, float]] = {}

__all__ = [
    "COMPARE_DIMENSIONS",
    "COMPARE_WINDOWS",
    "DEFAULT_COMPARE_WINDOW",
    "DEFAULT_RISK_FREE_RATE_ANNUAL",
    "MAX_COMPARE_ASSETS",
    "_BENCHMARK_DISPLAY_NAMES",
    "_CN_BOND_RE",
    "_CN_DEBT_RATIO_CACHE",
    "_CN_ETF_RE",
    "_CN_FUND_OF_RE",
    "_CN_FUTURES_META",
    "_CN_INDEX_RE",
    "_COMMODITY_CHUNK_DAYS",
    "_DEBT_CACHE_MAX_ENTRIES",
    "_DEBT_CACHE_TTL_SECONDS",
    "_FALLBACK_TICKERS",
    "_FLOW_LOOKBACK_CAL_DAYS",
    "_FX_META",
    "_GLOBAL_COMMODITY_META",
    "_LEADING_NUM_RE",
    "_MAX_CHART_POINTS",
    "_NAMED_SYMBOL_ALTS",
    "_OVERSEAS_INDEX_META",
    "_PRIMARY_CALL_TIMEOUT_SECONDS",
    "_SECONDARY_CALL_TIMEOUT_SECONDS",
    "_SGE_SPOT_SYMBOLS",
    "_TICKER_TOKEN_RE",
    "_align_benchmark_to_dates",
    "_align_price_maps",
    "_build_compare_chart_spec",
    "_build_metric_rows",
    "_call_datahub",
    "_compute_annual_returns",
    "_compute_benchmark_relative_metrics",
    "_compute_correlation_matrix",
    "_compute_daily_returns",
    "_compute_pearson_corr",
    "_compute_series_analytics",
    "_default_currency_and_unit",
    "_downsample_indices",
    "_extract_bar_amount",
    "_extract_bar_turnover_rate",
    "_extract_cn_cashflow_supplement",
    "_extract_cn_financials",
    "_extract_cn_indicators_supplement",
    "_extract_cn_profitability_supplement",
    "_extract_consensus_expect",
    "_extract_date_str",
    "_extract_fund_profile",
    "_extract_overseas_cashflow",
    "_extract_overseas_financials",
    "_extract_price",
    "_fmt_metric_cell",
    "_format_custom_window_label",
    "_infer_market_and_type",
    "_latest_completed_cn_session",
    "_lookup_fallback_by_symbol",
    "_normalize_asset_class",
    "_normalize_symbol_key",
    "_parse_cn_number",
    "_parse_iso_date_str",
    "_parse_yi_value",
    "_resolve_compare_profile",
    "_resolve_index_kline_candidates",
    "_safe_float",
    "_split_date_chunks",
    "benchmark_display_names",
    "format_compare_bundle_for_prompt",
    "normalize_compare_options",
    "overseas_index_meta",
    "resolve_compare_targets",
    "run_compare_prefetch",
]


async def _call_datahub(
    datahub: Any,
    *,
    session_id: str,
    tool_name: str,
    raw_args: dict[str, Any],
    max_rows: int = 1200,
    timeout_seconds: float = _PRIMARY_CALL_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Execute one DataHub business tool with contract normalization and bounded timeout."""
    call_id = f"cmp-{uuid4().hex[:10]}"
    try:
        cleaned, _ = prepare_business_tool_arguments(tool_name, dict(raw_args))
        validate_business_tool_arguments(tool_name, cleaned, call_id=call_id)
    except ContractViolationError as exc:
        log.warning("compare_prefetch_contract_rejected", tool=tool_name, code=exc.code)
        return {"ok": False, "error": exc.message, "rows": [], "provider": ""}
    except (ValueError, TypeError, KeyError) as exc:
        log.warning("compare_prefetch_prepare_failed", tool=tool_name, error=str(exc))
        return {"ok": False, "error": str(exc), "rows": [], "provider": ""}

    try:
        outcome = await asyncio.wait_for(
            datahub.execute_tool(session_id, call_id, tool_name, cleaned),
            timeout=timeout_seconds,
        )
    except TimeoutError:
        log.warning("compare_prefetch_timeout", tool=tool_name, args=cleaned)
        return {"ok": False, "error": "请求超时", "rows": [], "provider": ""}
    except (StoreError, OSError, ValueError, TypeError, RuntimeError) as exc:
        log.warning("compare_prefetch_tool_error", tool=tool_name, error=str(exc))
        return {"ok": False, "error": str(exc), "rows": [], "provider": ""}

    if not isinstance(outcome, dict):
        return {"ok": False, "error": "返回结构异常", "rows": [], "provider": ""}

    status_low = str(outcome.get("status") or "").lower()
    err_code = str(outcome.get("error_code") or outcome.get("failure_code") or "")
    if (
        outcome.get("data_success") is False
        or status_low in {"failed", "error", "quiet_hours"}
        or err_code
    ):
        err_text = str(outcome.get("error") or outcome.get("message") or err_code or "数据不可用")
        return {
            "ok": False,
            "error": err_text,
            "rows": [],
            "provider": str(outcome.get("provider") or outcome.get("source") or ""),
        }

    dataset_id = str(outcome.get("dataset_id") or "")
    rows: list[dict[str, Any]] = []
    if dataset_id and callable(getattr(datahub, "rows", None)):
        page_size = min(100, max(1, max_rows))
        offset = 0
        try:
            while len(rows) < max_rows:
                page = datahub.rows(session_id, dataset_id, offset, page_size)
                items = page.get("items") if isinstance(page, dict) else None
                if not isinstance(items, list) or not items:
                    break
                batch = [r for r in items if isinstance(r, dict)]
                rows.extend(batch)
                total_available = page.get("total")
                if len(items) < page_size or (
                    isinstance(total_available, int) and offset + len(items) >= total_available
                ):
                    break
                offset += len(items)
        except (StoreError, OSError, ValueError, TypeError, RuntimeError) as exc:
            log.warning(
                "compare_prefetch_rows_read_failed",
                tool=tool_name,
                dataset_id=dataset_id,
                error=str(exc),
            )
    if not rows and isinstance(outcome.get("sample"), list):
        rows = [r for r in outcome["sample"] if isinstance(r, dict)]

    return {
        "ok": bool(rows),
        "rows": rows,
        "provider": str(outcome.get("provider") or outcome.get("source") or ""),
        "dataset_id": dataset_id,
        "as_of": str(outcome.get("as_of") or ""),
        "error": "" if rows else "未返回数据行",
    }


async def run_compare_prefetch(
    *,
    research_service: Any,
    workspace: SessionWorkspace | None,
    session_id: str,
    referenced_tickers: list[dict[str, Any]] | None,
    prompt: str,
    compare_options: dict[str, Any] | None = None,
    as_of: str | None = None,
) -> dict[str, Any] | None:
    """Concurrently prefetch aligned multi-asset bars, quotes, financials, consensus, flow, fund profiles, and benchmark."""
    datahub = getattr(research_service, "datahub", None) if research_service is not None else None
    if datahub is None or not callable(getattr(datahub, "execute_tool", None)):
        return None

    targets = resolve_compare_targets(referenced_tickers, prompt)
    if len(targets) < 2:
        return None

    opts = normalize_compare_options(compare_options)
    window = opts["window"]
    window_days, window_label = COMPARE_WINDOWS[window]
    dimensions = opts["dimensions"]
    custom_start_str = opts.get("start_date")
    custom_end_str = opts.get("end_date")
    requested_benchmark = opts.get("benchmark_symbol")
    requested_base = opts.get("base_symbol")

    today = date.today()
    latest_completed_day = _latest_completed_cn_session(today)
    if as_of:
        try:
            ceiling_dt = min(date.fromisoformat(as_of), today)
        except ValueError:
            ceiling_dt = today
    else:
        ceiling_dt = today

    if window == "custom" and custom_start_str:
        start_dt = date.fromisoformat(custom_start_str)
        if custom_end_str:
            end_dt = min(date.fromisoformat(custom_end_str), ceiling_dt)
            is_historical_pit = end_dt < today
            kline_end_dt = min(end_dt, latest_completed_day) if end_dt >= today else end_dt
        else:
            end_dt = ceiling_dt
            is_historical_pit = end_dt < today
            kline_end_dt = min(end_dt, latest_completed_day) if end_dt >= today else end_dt
        if start_dt >= kline_end_dt:
            start_dt = kline_end_dt - timedelta(days=31)
        window_label = _format_custom_window_label(
            start_dt.isoformat(),
            end_dt.isoformat() if custom_end_str else None,
        )
    else:
        end_dt = ceiling_dt
        is_historical_pit = end_dt < today
        kline_end_dt = min(end_dt, latest_completed_day) if end_dt >= today else end_dt
        if window == "ytd":
            start_dt = date(kline_end_dt.year, 1, 1)
            if start_dt >= kline_end_dt:
                start_dt = kline_end_dt - timedelta(days=31)
        else:
            start_dt = kline_end_dt - timedelta(days=window_days)

    start_str = start_dt.isoformat()
    kline_end_str = kline_end_dt.isoformat()
    cutoff_str = end_dt.isoformat()
    span_days = max(1, (kline_end_dt - start_dt).days)

    providers_seen: list[str] = []
    sources_meta: list[dict[str, Any]] = []
    gaps: list[str] = []

    def _record_source(title: str, provider: str, dataset_id: str = "", excerpt: str = "") -> None:
        if provider and provider not in providers_seen:
            providers_seen.append(provider)
        sources_meta.append(
            {
                "source_kind": "datahub",
                "title": title,
                "provider": provider or "DataHub",
                "dataset_id": dataset_id or None,
                "excerpt": excerpt,
            }
        )

    def _collect_bars_from_rows(
        rows: list[dict[str, Any]],
        bar_map: dict[str, dict[str, Any]],
        meta: dict[str, Any],
    ) -> None:
        for row in rows:
            d = _extract_date_str(row)
            p = _extract_price(row)
            if d and p is not None and d <= cutoff_str:
                bar_map[d] = {
                    "close": p,
                    "amount": _extract_bar_amount(row),
                    "turnover_rate_pct": _extract_bar_turnover_rate(row),
                    "change_pct": _safe_float(row.get("change_pct")),
                }
            if not meta.get("currency") and isinstance(row.get("currency"), str):
                cur_txt = row["currency"].strip()
                if cur_txt:
                    meta["currency"] = cur_txt
            if not meta.get("unit") and isinstance(row.get("unit"), str):
                unit_txt = row["unit"].strip()
                if unit_txt:
                    meta["unit"] = unit_txt

    async def _fetch_index_bars(
        index_symbol: str,
        display_name: str,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, Any], str]:
        bar_map: dict[str, dict[str, Any]] = {}
        meta: dict[str, Any] = {}
        last_err = "无数据"
        last_provider = ""
        for cand in _resolve_index_kline_candidates(index_symbol, span_days):
            res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_index_kline",
                raw_args={"index": cand, "start_date": start_str, "end_date": kline_end_str},
                max_rows=6000,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            if res["ok"]:
                _collect_bars_from_rows(res["rows"], bar_map, meta)
                if bar_map:
                    last_provider = res.get("provider", "")
                    _record_source(
                        f"{display_name}({index_symbol}) 指数日线 ({start_str}~{kline_end_str})",
                        last_provider,
                        res.get("dataset_id", ""),
                        f"{len(bar_map)} 个交易日",
                    )
                    return bar_map, meta, last_provider
            last_err = res.get("error") or last_err
        meta["error"] = last_err
        return bar_map, meta, last_provider

    async def _fetch_kline(
        target: dict[str, Any],
    ) -> tuple[str, dict[str, dict[str, Any]], dict[str, Any], str]:
        sym = target["symbol"]
        atype = target["asset_type"]
        market = target["market"]
        bar_map: dict[str, dict[str, Any]] = {}
        meta: dict[str, Any] = {}

        if atype == "fx":
            gaps.append(f"{target['name']}({sym}) 暂缺历史日线（DataHub 仅提供实时汇率快照）")
            return sym, bar_map, meta, ""

        if atype == "commodity":
            chunks = _split_date_chunks(start_dt, kline_end_dt, max_days=_COMMODITY_CHUNK_DAYS)
            provider = ""
            last_err = "无数据"
            for c_start, c_end in chunks:
                res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_commodity_spot",
                    raw_args={
                        "asset": sym,
                        "start_date": c_start,
                        "end_date": c_end,
                        "limit": 500,
                    },
                    max_rows=600,
                    timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
                )
                if res["ok"]:
                    _collect_bars_from_rows(res["rows"], bar_map, meta)
                    if res.get("provider"):
                        provider = res["provider"]
                else:
                    last_err = res.get("error") or last_err
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) 商品日线 ({start_str}~{kline_end_str})",
                    provider,
                    "",
                    f"{len(bar_map)} 个交易日",
                )
            else:
                gaps.append(f"{target['name']}({sym}) 商品行情暂缺（{last_err}）")
            return sym, bar_map, meta, provider

        if atype == "futures":
            chunks = _split_date_chunks(start_dt, kline_end_dt, max_days=_COMMODITY_CHUNK_DAYS)
            provider = ""
            last_err = "无数据"
            for c_start, c_end in chunks:
                res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_futures_kline",
                    raw_args={
                        "asset": sym,
                        "start_date": c_start,
                        "end_date": c_end,
                        "limit": 500,
                    },
                    max_rows=600,
                    timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
                )
                if res["ok"]:
                    _collect_bars_from_rows(res["rows"], bar_map, meta)
                    if res.get("provider"):
                        provider = res["provider"]
                else:
                    last_err = res.get("error") or last_err
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) 期货主连日线 ({start_str}~{kline_end_str})",
                    provider,
                    "",
                    f"{len(bar_map)} 个交易日",
                )
            else:
                gaps.append(f"{target['name']}({sym}) 期货行情暂缺（{last_err}）")
            return sym, bar_map, meta, provider

        if atype == "etf":
            # Prefer `period="day"` for CN ETFs to unlock OHLC + turnover + turnover_rate_pct, fallback to NAV
            res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_fund_kline",
                raw_args={
                    "windcode": sym,
                    "start_date": start_str,
                    "end_date": kline_end_str,
                    "period": "day",
                },
                max_rows=6000,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            if res["ok"]:
                _collect_bars_from_rows(res["rows"], bar_map, meta)
            if not bar_map:
                res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_fund_kline",
                    raw_args={"windcode": sym, "start_date": start_str, "end_date": kline_end_str},
                    max_rows=6000,
                    timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
                )
                if res["ok"]:
                    _collect_bars_from_rows(res["rows"], bar_map, meta)
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) ETF 日线 ({start_str}~{kline_end_str})",
                    res.get("provider", ""),
                    res.get("dataset_id", ""),
                    f"{len(bar_map)} 个交易日",
                )
            else:
                gaps.append(
                    f"{target['name']}({sym}) 历史行情暂缺（{res.get('error') or '无数据'}）"
                )
            return sym, bar_map, meta, res.get("provider", "")

        if atype == "fund":
            code6 = sym.split(".")[0]
            res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_fund_kline",
                raw_args={"code": code6, "start_date": start_str, "end_date": kline_end_str},
                max_rows=6000,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            if res["ok"]:
                _collect_bars_from_rows(res["rows"], bar_map, meta)
                if bar_map:
                    _record_source(
                        f"{target['name']}({sym}) 基金净值 ({start_str}~{kline_end_str})",
                        res.get("provider", ""),
                        res.get("dataset_id", ""),
                        f"{len(bar_map)} 个净值日",
                    )
            if not bar_map:
                gaps.append(
                    f"{target['name']}({sym}) 基金净值暂缺（{res.get('error') or '无数据'}）"
                )
            return sym, bar_map, meta, res.get("provider", "")

        if atype == "index":
            bar_map, meta, provider = await _fetch_index_bars(sym, target["name"])
            if not bar_map:
                gaps.append(
                    f"{target['name']}({sym}) 指数行情暂缺（{meta.get('error') or '无数据'}）"
                )
            return sym, bar_map, meta, provider

        # Default: Stock K-line
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_kline",
            raw_args={
                "asset": sym,
                "start_date": start_str,
                "end_date": kline_end_str,
                "adjustment": "qfq" if market == "CN" else "none",
            },
            max_rows=6000,
            timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
        )
        if res["ok"]:
            _collect_bars_from_rows(res["rows"], bar_map, meta)
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) 日线行情 ({start_str}~{kline_end_str})",
                    res.get("provider", ""),
                    res.get("dataset_id", ""),
                    f"{len(bar_map)} 个交易日",
                )
        if not bar_map:
            gaps.append(f"{target['name']}({sym}) 历史行情暂缺（{res.get('error') or '无数据'}）")
        return sym, bar_map, meta, res.get("provider", "")

    # Single-flight gate for CN akshare/tinysoft upstream calls so we never trip
    # `tinysoft_provider_busy` or `datahub_akshare_incomplete`.
    cn_market_sem = asyncio.Semaphore(1)
    baostock_sem = asyncio.Semaphore(1)

    async def _fetch_quotes() -> dict[str, dict[str, Any]]:
        if is_historical_pit:
            return {}
        quote_map: dict[str, dict[str, Any]] = {}
        cn_stocks = [
            t["symbol"] for t in targets if t["market"] == "CN" and t["asset_type"] == "stock"
        ]
        hk_stocks = [
            t["symbol"] for t in targets if t["market"] == "HK" and t["asset_type"] == "stock"
        ]
        us_stocks = [
            t["symbol"] for t in targets if t["market"] == "US" and t["asset_type"] == "stock"
        ]
        cn_indices = [
            t["symbol"] for t in targets if t["asset_type"] == "index" and t["market"] == "CN"
        ]
        fx_targets = [t["symbol"] for t in targets if t["asset_type"] == "fx"]

        cn_jobs: list[tuple[str, dict[str, Any], str]] = []
        # Single-asset CN quote calls unlock `tinysoft` pe_ttm/pb_mrq/ps_ttm/market_cap,
        # and MUST execute sequentially to avoid tripping `tinysoft_provider_busy`.
        for sym in cn_stocks:
            cn_jobs.append(
                (
                    "get_stock_quote",
                    {
                        "assets": [sym],
                        "indexes": "price,pe_ttm,pb,pb_mrq,ps_ttm,total_shares,market_cap,turnover_rate_pct",
                    },
                    f"{sym} A股实时快照",
                )
            )
        if cn_indices:
            cn_jobs.append(("get_index_quote", {"assets": cn_indices}, "指数实时快照"))

        other_jobs: list[tuple[str, dict[str, Any], str]] = []
        if hk_stocks:
            other_jobs.append(
                (
                    "get_stock_quote",
                    {"assets": hk_stocks, "view": "tencent_overseas"},
                    "港股实时快照",
                )
            )
        if us_stocks:
            other_jobs.append(
                (
                    "get_stock_quote",
                    {"assets": us_stocks, "view": "tencent_overseas"},
                    "美股实时快照",
                )
            )
        for fx_sym in fx_targets:
            other_jobs.append(("get_index_quote", {"index": fx_sym}, f"{fx_sym} 实时汇率快照"))

        def _ingest_quote_result(label: str, res: Any) -> None:
            if isinstance(res, Exception) or not isinstance(res, dict) or not res.get("ok"):
                return
            provider_name = str(res.get("provider") or "")
            _record_source(
                label,
                provider_name,
                res.get("dataset_id", ""),
                f"{len(res['rows'])} 只标的",
            )
            for row in res["rows"]:
                sym = _normalize_symbol_key(
                    row.get("asset")
                    or row.get("symbol")
                    or row.get("index_id")
                    or row.get("code")
                    or ""
                )
                if sym:
                    enriched_row = dict(row)
                    enriched_row["_provider"] = provider_name
                    quote_map[sym] = enriched_row

        async def _run_cn_quotes_seq() -> None:
            async with cn_market_sem:
                for tool, args, label in cn_jobs:
                    res = await _call_datahub(
                        datahub,
                        session_id=session_id,
                        tool_name=tool,
                        raw_args=args,
                        max_rows=50,
                        timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                    )
                    _ingest_quote_result(label, res)

        async def _run_other_quotes() -> None:
            if not other_jobs:
                return
            results = await asyncio.gather(
                *[
                    _call_datahub(
                        datahub,
                        session_id=session_id,
                        tool_name=tool,
                        raw_args=args,
                        max_rows=50,
                        timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                    )
                    for tool, args, _ in other_jobs
                ],
                return_exceptions=True,
            )
            for (_, _, label), res in zip(other_jobs, results, strict=False):
                _ingest_quote_result(label, res)

        await asyncio.gather(_run_cn_quotes_seq(), _run_other_quotes())
        return quote_map

    async def _fetch_primary_financials(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Phase 1 financials: non-akshare/tinysoft sources (`ext_eastmoney` highlights & overseas ratios/cf)."""
        sym = target["symbol"]
        if target["asset_class"] != "stock":
            return sym, {}
        if target["market"] == "CN":
            hl_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_financials",
                raw_args={"asset": sym, "dataset": "financial_highlights"},
                max_rows=40,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            parsed: dict[str, Any] = {}
            if isinstance(hl_res, dict) and hl_res.get("ok"):
                parsed = _extract_cn_financials(hl_res["rows"], cutoff_date=cutoff_str)
                if parsed:
                    _record_source(
                        f"{target['name']}({sym}) 财务摘要",
                        hl_res.get("provider", ""),
                        hl_res.get("dataset_id", ""),
                        f"报告期 {parsed.get('report_date') or '--'}",
                    )
            return sym, parsed

        # Overseas stocks (HK / US)
        ratios_coro = _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_financials",
            raw_args={"asset": sym, "dataset": "ratios", "periods": 4},
            max_rows=20,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        cf_coro = _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_financials",
            raw_args={"asset": sym, "dataset": "cash_flow", "periods": 4},
            max_rows=20,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        overseas_results: list[dict[str, Any] | BaseException] = list(
            await asyncio.gather(ratios_coro, cf_coro, return_exceptions=True)
        )
        ratios_res, cf_res = overseas_results[0], overseas_results[1]
        parsed = {}
        if isinstance(ratios_res, dict) and ratios_res.get("ok"):
            parsed = _extract_overseas_financials(ratios_res["rows"], cutoff_date=cutoff_str)
            if parsed:
                _record_source(
                    f"{target['name']}({sym}) 海外财务比率",
                    ratios_res.get("provider", ""),
                    ratios_res.get("dataset_id", ""),
                    f"报告期 {parsed.get('report_date') or '--'}",
                )
        if isinstance(cf_res, dict) and cf_res.get("ok"):
            cf_parsed = _extract_overseas_cashflow(cf_res["rows"], cutoff_date=cutoff_str)
            if cf_parsed.get("ocf_raw") is not None:
                parsed["ocf_raw"] = cf_parsed["ocf_raw"]
            if (
                cf_parsed.get("ocf_to_net_profit") is not None
                and parsed.get("ocf_to_net_profit") is None
            ):
                parsed["ocf_to_net_profit"] = cf_parsed["ocf_to_net_profit"]
        return sym, parsed

    async def _enrich_cn_financials_secondary(
        target: dict[str, Any],
        parsed: dict[str, Any],
    ) -> dict[str, Any]:
        """Phase 2 CN financial enrichment (`indicators` via akshare + `profitability`/`cash_flow` via baostock)."""
        sym = target["symbol"]
        if target["asset_class"] != "stock" or target["market"] != "CN":
            return parsed

        async with cn_market_sem:
            ind_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_financials",
                raw_args={"asset": sym, "dataset": "indicators", "periods": 8},
                max_rows=16,
                timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
            )
        if isinstance(ind_res, dict) and ind_res.get("ok"):
            ind_supp = _extract_cn_indicators_supplement(ind_res["rows"], cutoff_date=cutoff_str)
            if ind_supp:
                for key in (
                    "debt_to_asset_pct",
                    "bps",
                    "ocf_per_share",
                    "ocf_raw",
                    "gross_margin_pct",
                    "net_margin_pct",
                    "roe_pct",
                ):
                    if ind_supp.get(key) is not None and parsed.get(key) is None:
                        parsed[key] = ind_supp[key]
                _record_source(
                    f"{target['name']}({sym}) 核心财务指标",
                    ind_res.get("provider", ""),
                    ind_res.get("dataset_id", ""),
                    "资产负债率 / 每股净资产 / 现金流",
                )

        # WorkDisk `financial_records_pit` (`eastmoney_pit_cpd`) lacks balance-sheet debt ratio;
        # enrich real `资产负债率` from DataHub `akshare` THS `stock_financial_abstract_ths` with bounded TTL cache.
        if parsed.get("debt_to_asset_pct") is None:
            debt_cache_key = (sym, str(parsed.get("report_date") or cutoff_str))
            now_mono = time.monotonic()
            cached_debt = _CN_DEBT_RATIO_CACHE.get(debt_cache_key)
            if cached_debt is not None and (now_mono - cached_debt[1]) < _DEBT_CACHE_TTL_SECONDS:
                parsed["debt_to_asset_pct"] = cached_debt[0]
            elif callable(getattr(datahub, "execute_internal_business_query", None)):
                ths_query = BusinessQuery(
                    capability="financials",
                    source="akshare",
                    allow_fallback=False,
                    parameters={"asset": sym, "statements": ["indicators"], "periods": 8},
                    refresh=True,
                )
                try:
                    async with cn_market_sem:
                        ths_out = await asyncio.wait_for(
                            datahub.execute_internal_business_query(
                                session_id, f"cmp-ths-{uuid4().hex[:8]}", ths_query
                            ),
                            timeout=_SECONDARY_CALL_TIMEOUT_SECONDS,
                        )
                except (
                    TimeoutError,
                    StoreError,
                    OSError,
                    ValueError,
                    TypeError,
                    RuntimeError,
                ) as exc:
                    log.debug("compare_prefetch_ths_debt_skipped", symbol=sym, error=str(exc))
                    ths_out = None
                if isinstance(ths_out, dict) and str(ths_out.get("status") or "").lower() not in {
                    "failed",
                    "error",
                    "quiet_hours",
                }:
                    ths_rows: list[dict[str, Any]] = []
                    ths_ds_id = str(ths_out.get("dataset_id") or "")
                    if ths_ds_id and callable(getattr(datahub, "rows", None)):
                        try:
                            page = datahub.rows(session_id, ths_ds_id, 0, 16)
                            items = page.get("items") if isinstance(page, dict) else None
                            if isinstance(items, list):
                                ths_rows = [r for r in items if isinstance(r, dict)]
                        except (StoreError, OSError, ValueError, TypeError, RuntimeError):
                            ths_rows = []
                    if not ths_rows and isinstance(ths_out.get("sample"), list):
                        ths_rows = [r for r in ths_out["sample"] if isinstance(r, dict)]
                    if ths_rows:
                        ths_supp = _extract_cn_indicators_supplement(
                            ths_rows, cutoff_date=cutoff_str
                        )
                        debt_val = ths_supp.get("debt_to_asset_pct")
                        if debt_val is not None:
                            parsed["debt_to_asset_pct"] = debt_val
                            if len(_CN_DEBT_RATIO_CACHE) >= _DEBT_CACHE_MAX_ENTRIES:
                                _CN_DEBT_RATIO_CACHE.clear()
                            _CN_DEBT_RATIO_CACHE[debt_cache_key] = (debt_val, now_mono)
                            _record_source(
                                f"{target['name']}({sym}) 资产负债率 (同花顺摘要)",
                                str(ths_out.get("provider") or ths_out.get("source") or "akshare"),
                                ths_ds_id,
                                f"资产负债率 {debt_val:.2f}%",
                            )

        report_period = str(parsed.get("report_date") or "").strip()
        if report_period:
            async with baostock_sem:
                prof_res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_stock_financials",
                    raw_args={
                        "asset": sym,
                        "dataset": "profitability",
                        "periods": [report_period],
                    },
                    max_rows=10,
                    timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                )
                cf_res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_stock_financials",
                    raw_args={
                        "asset": sym,
                        "dataset": "cash_flow",
                        "periods": [report_period],
                    },
                    max_rows=10,
                    timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                )
            if prof_res["ok"]:
                supp = _extract_cn_profitability_supplement(prof_res["rows"])
                for key in ("gross_margin_pct", "net_margin_pct", "roe_pct"):
                    if supp.get(key) is not None and parsed.get(key) is None:
                        parsed[key] = supp[key]
                if supp.get("eps_ttm") is not None:
                    parsed["eps_ttm"] = supp["eps_ttm"]
                if supp.get("total_share") is not None:
                    parsed["total_share"] = supp["total_share"]
                _record_source(
                    f"{target['name']}({sym}) 盈利能力与股本 ({report_period})",
                    prof_res.get("provider", ""),
                    prof_res.get("dataset_id", ""),
                    "毛利率 / EPS(TTM) / 总股本",
                )
            if cf_res["ok"]:
                cf_supp = _extract_cn_cashflow_supplement(cf_res["rows"])
                if cf_supp.get("ocf_to_net_profit") is not None:
                    parsed["ocf_to_net_profit"] = cf_supp["ocf_to_net_profit"]
                    _record_source(
                        f"{target['name']}({sym}) 现金流质量 ({report_period})",
                        cf_res.get("provider", ""),
                        cf_res.get("dataset_id", ""),
                        "收现比 CFOToNP",
                    )

        if not parsed:
            gaps.append(f"{target['name']}({sym}) 财务摘要暂缺")
        return parsed

    async def _fetch_consensus(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        sym = target["symbol"]
        if target["asset_class"] != "stock" or target["market"] != "CN":
            return sym, {}
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_consensus",
            raw_args={"asset": sym, "view": "expect"},
            max_rows=10,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        if not res["ok"]:
            return sym, {}
        parsed = _extract_consensus_expect(
            res["rows"], cutoff_date=cutoff_str, is_historical_pit=is_historical_pit
        )
        if parsed:
            _record_source(
                f"{target['name']}({sym}) 一致预期",
                res.get("provider", ""),
                res.get("dataset_id", ""),
                f"FY{parsed['fy1']} 一致预期",
            )
        return sym, parsed

    async def _fetch_flow_margin(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Phase 2 CN flow & margin enrichment, strictly serialized behind `cn_market_sem`."""
        sym = target["symbol"]
        if target["asset_class"] != "stock" or target["market"] != "CN":
            return sym, {}
        flow_start = (kline_end_dt - timedelta(days=_FLOW_LOOKBACK_CAL_DAYS)).isoformat()
        async with cn_market_sem:
            ff_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_flow_margin",
                raw_args={
                    "asset": sym,
                    "dataset": "fund_flow",
                    "start_date": flow_start,
                    "end_date": kline_end_str,
                },
                max_rows=60,
                timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
            )
            mg_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_flow_margin",
                raw_args={
                    "asset": sym,
                    "dataset": "margin_trading",
                    "start_date": flow_start,
                    "end_date": kline_end_str,
                },
                max_rows=60,
                timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
            )
        out: dict[str, Any] = {}
        if isinstance(ff_res, dict) and ff_res.get("ok"):
            valid_nets: list[float] = []
            for row in ff_res["rows"]:
                d = _extract_date_str(row)
                if d and d > cutoff_str:
                    continue
                net = _safe_float(
                    row.get("main_net")
                    if row.get("main_net") is not None
                    else row.get("main_force_inflow")
                )
                if net is not None:
                    valid_nets.append(net)
            if valid_nets:
                out["net_inflow_yi"] = round(sum(valid_nets) / 1e8, 2)
                _record_source(
                    f"{target['name']}({sym}) 主力资金流 ({flow_start}~{kline_end_str})",
                    ff_res.get("provider", ""),
                    ff_res.get("dataset_id", ""),
                    f"{len(valid_nets)} 日累计",
                )
        if isinstance(mg_res, dict) and mg_res.get("ok"):
            dated_mg: list[tuple[str, float]] = []
            for row in mg_res["rows"]:
                d = _extract_date_str(row) or ""
                if d and d > cutoff_str:
                    continue
                bal = _safe_float(
                    row.get("financing_balance")
                    if row.get("financing_balance") is not None
                    else row.get("margin_balance")
                )
                if bal is not None and bal > 0:
                    dated_mg.append((d, bal))
            if dated_mg:
                dated_mg.sort(key=lambda pair: pair[0], reverse=True)
                out["margin_balance_yi"] = round(dated_mg[0][1] / 1e8, 2)
                _record_source(
                    f"{target['name']}({sym}) 融资余额",
                    mg_res.get("provider", ""),
                    mg_res.get("dataset_id", ""),
                    f"截至 {dated_mg[0][0] or kline_end_str}",
                )
        return sym, out

    async def _fetch_fund_profile(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        sym = target["symbol"]
        if target["asset_class"] not in {"etf", "fund"}:
            return sym, {}
        code6 = sym.split(".")[0]
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_fund_detail",
            raw_args={"code": code6, "dataset": "profile"},
            max_rows=50,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        if not res["ok"]:
            return sym, {}
        parsed = _extract_fund_profile(res["rows"])
        if any(v is not None for v in parsed.values()):
            _record_source(
                f"{target['name']}({sym}) 基金概况",
                res.get("provider", ""),
                res.get("dataset_id", ""),
                "规模 / 费率 / 跟踪标的 / 基金经理",
            )
        return sym, parsed

    # Batch read-through from Option-A local lake when prefetching multiple CN A-share/index symbols
    # (eliminates N+1 SQLite queries while preserving exact output schema and per-symbol fallback).
    prefetched_lake_bars: dict[str, tuple[dict[str, dict[str, Any]], dict[str, Any], str]] = {}
    prefetched_lake_benchmark: tuple[dict[str, dict[str, Any]], dict[str, Any], str] | None = None

    def _lake_batch_rows_cover_window(rows: list[dict[str, Any]]) -> bool:
        present = [d for row in rows if (d := _extract_date_str(row)) and d <= cutoff_str]
        if len(present) < 2:
            return False
        try:
            first_dt = date.fromisoformat(min(present))
            last_dt = date.fromisoformat(max(present))
        except ValueError:
            return False
        if (kline_end_dt - last_dt).days > 10:
            return False
        return not (span_days > 20 and (first_dt - start_dt).days > 14 and len(present) < 10)

    async def _try_batch_prefetch_cn_lake() -> None:
        nonlocal prefetched_lake_benchmark
        from ..tenant_policy import local_data_bridge_required

        if local_data_bridge_required():
            return
        local_reader = getattr(datahub, "local_reader", None) or getattr(
            research_service, "local_reader", None
        )
        batch_fn = getattr(local_reader, "read_bars_batch", None)
        if (
            local_reader is None
            or not callable(batch_fn)
            or not getattr(local_reader, "enabled", True)
        ):
            return

        cn_stock_targets = [
            t for t in targets if t["market"] == "CN" and t["asset_type"] == "stock"
        ]
        cn_index_targets = [
            t for t in targets if t["market"] == "CN" and t["asset_type"] == "index"
        ]
        bm_is_cn_index = bool(
            requested_benchmark
            and requested_benchmark.endswith((".SH", ".SZ", ".BJ", ".CSI", ".CNI", ".SI"))
        )
        total_eligible = (
            len(cn_stock_targets) + len(cn_index_targets) + (1 if bm_is_cn_index else 0)
        )
        if total_eligible < 2:
            return

        lake_as_of = cutoff_str if is_historical_pit else None
        try:
            if cn_stock_targets:
                stock_syms = [t["symbol"] for t in cn_stock_targets]
                stock_batch = await asyncio.to_thread(
                    batch_fn,
                    stock_syms,
                    start_str,
                    kline_end_str,
                    adjust="qfq",
                    as_of=lake_as_of,
                    asset_types=("stock",),
                )
                if isinstance(stock_batch, dict):
                    for target in cn_stock_targets:
                        sym = target["symbol"]
                        rows = stock_batch.get(sym)
                        if isinstance(rows, list) and _lake_batch_rows_cover_window(rows):
                            bmap: dict[str, dict[str, Any]] = {}
                            bmeta: dict[str, Any] = {}
                            _collect_bars_from_rows(rows, bmap, bmeta)
                            if bmap:
                                prov = str(rows[-1].get("source") or "unified_lake")
                                _record_source(
                                    f"{target['name']}({sym}) 日线行情 ({start_str}~{kline_end_str})",
                                    prov,
                                    "",
                                    f"{len(bmap)} 个交易日",
                                )
                                prefetched_lake_bars[sym] = (bmap, bmeta, prov)

            index_syms: list[str] = [t["symbol"] for t in cn_index_targets]
            if bm_is_cn_index and requested_benchmark and requested_benchmark not in index_syms:
                index_syms.append(requested_benchmark)
            if index_syms:
                idx_batch = await asyncio.to_thread(
                    batch_fn,
                    index_syms,
                    start_str,
                    kline_end_str,
                    adjust="none",
                    as_of=lake_as_of,
                    asset_types=("benchmark", "sw1", "global_index", "index"),
                )
                if isinstance(idx_batch, dict):
                    for target in cn_index_targets:
                        sym = target["symbol"]
                        rows = idx_batch.get(sym)
                        if isinstance(rows, list) and _lake_batch_rows_cover_window(rows):
                            bmap = {}
                            bmeta = {}
                            _collect_bars_from_rows(rows, bmap, bmeta)
                            if bmap:
                                prov = str(rows[-1].get("source") or "unified_lake")
                                _record_source(
                                    f"{target['name']}({sym}) 指数日线 ({start_str}~{kline_end_str})",
                                    prov,
                                    "",
                                    f"{len(bmap)} 个交易日",
                                )
                                prefetched_lake_bars[sym] = (bmap, bmeta, prov)
                    if bm_is_cn_index and requested_benchmark:
                        bm_rows = idx_batch.get(requested_benchmark)
                        if isinstance(bm_rows, list) and _lake_batch_rows_cover_window(bm_rows):
                            bm_map: dict[str, dict[str, Any]] = {}
                            bm_meta: dict[str, Any] = {}
                            _collect_bars_from_rows(bm_rows, bm_map, bm_meta)
                            if bm_map:
                                bm_name = _BENCHMARK_DISPLAY_NAMES.get(
                                    requested_benchmark, requested_benchmark
                                )
                                prov = str(bm_rows[-1].get("source") or "unified_lake")
                                _record_source(
                                    f"{bm_name}({requested_benchmark}) 指数日线 ({start_str}~{kline_end_str})",
                                    prov,
                                    "",
                                    f"{len(bm_map)} 个交易日",
                                )
                                prefetched_lake_benchmark = (bm_map, bm_meta, prov)
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            log.warning("compare_prefetch_lake_batch_failed", error=str(exc))

    await _try_batch_prefetch_cn_lake()

    async def _fetch_kline_guarded(
        target: dict[str, Any],
    ) -> tuple[str, dict[str, dict[str, Any]], dict[str, Any], str]:
        sym = target["symbol"]
        if sym in prefetched_lake_bars:
            bmap, bmeta, prov = prefetched_lake_bars[sym]
            return sym, bmap, bmeta, prov
        if target["market"] == "CN" and target["asset_type"] in {"stock", "index", "etf"}:
            async with cn_market_sem:
                return await _fetch_kline(target)
        return await _fetch_kline(target)

    async def _fetch_benchmark_guarded() -> tuple[dict[str, dict[str, Any]], dict[str, Any], str]:
        if not requested_benchmark:
            return {}, {}, ""
        if prefetched_lake_benchmark is not None:
            return prefetched_lake_benchmark
        bm_name = _BENCHMARK_DISPLAY_NAMES.get(requested_benchmark, requested_benchmark)
        if requested_benchmark.endswith((".SH", ".SZ", ".BJ")):
            async with cn_market_sem:
                return await _fetch_index_bars(requested_benchmark, bm_name)
        return await _fetch_index_bars(requested_benchmark, bm_name)

    # Phase 1: Primary K-lines + Benchmark (CN serialized on `cn_market_sem`),
    # concurrently with non-conflicting providers (Eastmoney highlights, overseas financials,
    # Eastmoney fund profile, Zhiqiu consensus).
    (
        kline_results,
        primary_fin_results,
        consensus_results,
        fund_profile_results,
        benchmark_res,
    ) = await asyncio.gather(
        asyncio.gather(*[_fetch_kline_guarded(t) for t in targets], return_exceptions=True),
        asyncio.gather(*[_fetch_primary_financials(t) for t in targets], return_exceptions=True),
        asyncio.gather(*[_fetch_consensus(t) for t in targets], return_exceptions=True),
        asyncio.gather(*[_fetch_fund_profile(t) for t in targets], return_exceptions=True),
        _fetch_benchmark_guarded(),
    )

    fin_map: dict[str, dict[str, Any]] = {}
    for item in primary_fin_results:
        if isinstance(item, tuple) and len(item) == 2 and item[1]:
            fin_map[item[0]] = item[1]

    # Phase 2: Secondary CN vendor enrichments (quotes, indicators/profitability/cash_flow,
    # flow/margin) run strictly AFTER primary K-lines complete and serialized on `cn_market_sem`,
    # eliminating `tinysoft_provider_busy` and `datahub_akshare_incomplete` bursts.
    quote_map = await _fetch_quotes()
    for t in targets:
        if t["asset_class"] == "stock" and t["market"] == "CN":
            enriched = await _enrich_cn_financials_secondary(t, fin_map.get(t["symbol"]) or {})
            if enriched:
                fin_map[t["symbol"]] = enriched

    flow_map: dict[str, dict[str, Any]] = {}
    for t in targets:
        if t["asset_class"] == "stock" and t["market"] == "CN":
            sym_f, flow_data = await _fetch_flow_margin(t)
            if flow_data:
                flow_map[sym_f] = flow_data

    bar_maps: dict[str, dict[str, dict[str, Any]]] = {}
    bar_meta_map: dict[str, dict[str, Any]] = {}
    price_maps: dict[str, dict[str, float]] = {}
    for item in kline_results:
        if isinstance(item, tuple) and len(item) == 4:
            sym, bmap, bmeta, _ = item
            bar_meta_map[sym] = bmeta
            if bmap:
                bar_maps[sym] = bmap
                price_maps[sym] = {d: row["close"] for d, row in bmap.items()}

    consensus_map: dict[str, dict[str, Any]] = {}
    for item in consensus_results:
        if isinstance(item, tuple) and len(item) == 2 and item[1]:
            consensus_map[item[0]] = item[1]

    fund_profile_map: dict[str, dict[str, Any]] = {}
    for item in fund_profile_results:
        if isinstance(item, tuple) and len(item) == 2 and item[1]:
            fund_profile_map[item[0]] = item[1]

    if not price_maps and not quote_map and not fin_map and not fund_profile_map:
        return None

    aligned_dates, aligned_prices, alignment_mode = _align_price_maps(price_maps)
    daily_returns_by_symbol: dict[str, list[float]] = {
        sym: _compute_daily_returns(prices)
        for sym, prices in aligned_prices.items()
        if len(prices) >= 2
    }

    target_symbols = [t["symbol"] for t in targets]
    if requested_base and requested_base in target_symbols:
        base_symbol: str | None = requested_base
    else:
        base_symbol = target_symbols[0] if target_symbols else None
    base_returns = daily_returns_by_symbol.get(base_symbol or "") or []

    sample_idxs = _downsample_indices(len(aligned_dates), _MAX_CHART_POINTS)
    benchmark_payload: dict[str, Any] | None = None
    bm_aligned_prices: list[float | None] = []
    if requested_benchmark:
        bm_bmap, bm_meta, _ = benchmark_res
        bm_name = _BENCHMARK_DISPLAY_NAMES.get(requested_benchmark, requested_benchmark)
        if bm_bmap and aligned_dates:
            bm_pmap = {d: row["close"] for d, row in bm_bmap.items()}
            benchmark_payload, bm_aligned_prices = _align_benchmark_to_dates(
                aligned_dates,
                sample_idxs,
                bm_pmap,
                symbol=requested_benchmark,
                name=bm_name,
            )
            if (
                benchmark_payload is not None
                and benchmark_payload["trading_days"] < len(aligned_dates) * 0.75
            ):
                gaps.append(
                    f"基准 {bm_name}({requested_benchmark}) 数据源仅覆盖 "
                    f"{benchmark_payload['start_date']} 至 {benchmark_payload['end_date']}"
                    f"（{benchmark_payload['trading_days']} 个交易日）"
                )
        if benchmark_payload is None:
            gaps.append(
                f"基准 {bm_name}({requested_benchmark}) 行情暂缺（{bm_meta.get('error') or '无数据'}）"
            )

    nav_by_symbol: dict[str, list[float]] = {}
    asset_summaries: list[dict[str, Any]] = []

    for target in targets:
        sym = target["symbol"]
        asset_class = target["asset_class"]
        is_stock = asset_class == "stock"
        is_fund = asset_class in {"etf", "fund"}

        q = quote_map.get(sym) or {}
        q_provider = str(q.get("_provider") or "").lower()
        fin = fin_map.get(sym) or {}
        cons = consensus_map.get(sym) or {}
        flow = flow_map.get(sym) or {}
        fprof = fund_profile_map.get(sym) or {}
        bmap = bar_maps.get(sym) or {}
        bmeta = bar_meta_map.get(sym) or {}

        display_name = target["name"]
        if display_name == sym and isinstance(q.get("name"), str) and q["name"].strip():
            display_name = q["name"].strip()

        def_currency, def_unit = _default_currency_and_unit(
            sym, target["market"], target["asset_type"], asset_class
        )
        currency = str(q.get("currency") or bmeta.get("currency") or def_currency)
        unit = str(bmeta.get("unit") or def_unit)

        prices = aligned_prices.get(sym) or []
        analytics = (
            _compute_series_analytics(
                aligned_dates, prices, rf_annual=DEFAULT_RISK_FREE_RATE_ANNUAL
            )
            if prices
            else {
                "nav_series": [],
                "period_return_pct": None,
                "annualized_return_pct": None,
                "annualized_vol_pct": None,
                "max_drawdown_pct": None,
                "return_drawdown_ratio": None,
                "sharpe_ratio": None,
                "calmar_ratio": None,
                "win_rate_pct": None,
                "last_day_change_pct": None,
            }
        )
        if analytics["nav_series"]:
            nav_by_symbol[sym] = analytics["nav_series"]

        fallback_last_close = (
            prices[-1]
            if prices
            else (price_maps[sym][max(price_maps[sym])] if price_maps.get(sym) else None)
        )
        # Note: tinysoft snapshot returns price in `close`, other providers in `price`
        latest_price = (
            _safe_float(q.get("price") if q.get("price") is not None else q.get("close"))
            if q
            else None
        )
        if latest_price is None:
            latest_price = fallback_last_close
        change_pct = _safe_float(q.get("change_pct")) if q else None
        if change_pct is None and bmap:
            latest_bar = bmap.get(max(bmap.keys()))
            if isinstance(latest_bar, dict):
                change_pct = _safe_float(latest_bar.get("change_pct"))
        if change_pct is None:
            change_pct = analytics["last_day_change_pct"]

        # Liquidity metrics computed strictly from real K-line bars
        bar_dates_for_liq = (
            [d for d in aligned_dates if d in bmap] if aligned_dates else sorted(bmap.keys())
        )
        valid_amts = [
            bmap[d]["amount"]
            for d in bar_dates_for_liq
            if isinstance(bmap[d].get("amount"), (int, float)) and bmap[d]["amount"] > 0
        ]
        avg_daily_amount_yi = (
            round((sum(valid_amts) / len(valid_amts)) / 1e8, 2) if valid_amts else None
        )
        valid_trs = [
            bmap[d]["turnover_rate_pct"]
            for d in bar_dates_for_liq
            if isinstance(bmap[d].get("turnover_rate_pct"), (int, float))
            and bmap[d]["turnover_rate_pct"] > 0
        ]
        period_turnover_pct = round(sum(valid_trs) / len(valid_trs), 2) if valid_trs else None

        # Stock-only valuation, consensus & financial quality (strictly None for non-stocks)
        mcap_yi: float | None = None
        pe_ttm: float | None = None
        pb: float | None = None
        ps_ttm: float | None = None
        dividend_yield_pct: float | None = None
        forward_pe: float | None = None
        consensus_growth_pct: float | None = None
        peg: float | None = None
        rev_yi: float | None = None
        np_yi: float | None = None
        ocf_yi: float | None = None
        ocf_to_np: float | None = None
        debt_to_asset_pct: float | None = None

        if is_stock:
            raw_mcap = (
                _safe_float(
                    q.get("market_cap")
                    or q.get("total_market_cap")
                    or q.get("total_mv")
                    or q.get("market_value")
                    or q.get("mktcap")
                )
                if q
                else None
            )
            if raw_mcap is not None and raw_mcap > 0 and q_provider == "tinysoft":
                # tinysoft returns market_cap in 万元 -> convert to 元
                raw_mcap *= 1e4

            total_share = _safe_float(fin.get("total_share")) or (
                _safe_float(q.get("total_shares")) if q else None
            )
            if (
                (raw_mcap is None or raw_mcap <= 0)
                and latest_price
                and latest_price > 0
                and total_share
                and total_share > 0
            ):
                raw_mcap = latest_price * total_share
            mcap_yi = round(raw_mcap / 1e8, 2) if raw_mcap and raw_mcap > 0 else None

            pe_ttm = _safe_float(q.get("pe_ttm")) if q else None
            if pe_ttm is None:
                pe_ttm = _safe_float(fin.get("pe_ttm"))
            eps_ttm = _safe_float(fin.get("eps_ttm"))
            if pe_ttm is None and latest_price and latest_price > 0 and eps_ttm and eps_ttm > 0:
                pe_ttm = round(latest_price / eps_ttm, 2)

            pb = (
                _safe_float(q.get("pb") if q.get("pb") is not None else q.get("pb_mrq"))
                if q
                else None
            )
            if pb is None:
                pb = _safe_float(fin.get("pb"))
            bps = _safe_float(fin.get("bps"))
            if pb is None and latest_price and latest_price > 0 and bps and bps > 0:
                pb = round(latest_price / bps, 2)

            ps_ttm = _safe_float(q.get("ps_ttm")) if q else None
            if ps_ttm is None:
                ps_ttm = _safe_float(fin.get("ps_ttm"))
            rev_ttm = _safe_float(fin.get("revenue_ttm"))
            if ps_ttm is None and raw_mcap and raw_mcap > 0 and rev_ttm and rev_ttm > 0:
                ps_ttm = round(raw_mcap / rev_ttm, 2)

            # Strictly real dividend yield only (never proxied by payout ratio)
            dividend_yield_pct = (
                _safe_float(
                    q.get("dividend_yield_pct") or q.get("dividend_yield") or q.get("dv_ttm")
                )
                if q
                else None
            )
            if dividend_yield_pct is None:
                dividend_yield_pct = _safe_float(fin.get("dividend_yield_pct"))

            # Forward consensus (CN A-shares via zhiqiu_reports)
            if cons:
                ref_price = latest_price or _safe_float(cons.get("consensus_price"))
                eps_fy1 = _safe_float(cons.get("eps_fy1"))
                eps_fy2 = _safe_float(cons.get("eps_fy2"))
                prof_fy1 = _safe_float(cons.get("profit_fy1"))
                prof_fy2 = _safe_float(cons.get("profit_fy2"))
                if ref_price and ref_price > 0 and eps_fy1 and eps_fy1 > 0:
                    forward_pe = round(ref_price / eps_fy1, 2)
                if eps_fy1 and eps_fy1 > 0 and eps_fy2 is not None:
                    consensus_growth_pct = round(((eps_fy2 / eps_fy1) - 1.0) * 100.0, 2)
                elif prof_fy1 and prof_fy1 > 0 and prof_fy2 is not None:
                    consensus_growth_pct = round(((prof_fy2 / prof_fy1) - 1.0) * 100.0, 2)
                if (
                    forward_pe is not None
                    and forward_pe > 0
                    and consensus_growth_pct is not None
                    and consensus_growth_pct > 0
                ):
                    peg = round(forward_pe / consensus_growth_pct, 2)

            rev_raw = _safe_float(fin.get("revenue"))
            np_raw = _safe_float(fin.get("net_profit"))
            rev_yi = round(rev_raw / 1e8, 2) if rev_raw is not None else None
            np_yi = round(np_raw / 1e8, 2) if np_raw is not None else None

            ocf_raw = _safe_float(fin.get("ocf_raw"))
            ocf_ps = _safe_float(fin.get("ocf_per_share"))
            if ocf_raw is not None:
                ocf_yi = round(ocf_raw / 1e8, 2)
            elif ocf_ps is not None and total_share and total_share > 0:
                ocf_yi = round((ocf_ps * total_share) / 1e8, 2)

            ocf_to_np = _safe_float(fin.get("ocf_to_net_profit"))
            if ocf_to_np is None and ocf_yi is not None and np_yi is not None and np_yi > 0:
                ocf_to_np = round(ocf_yi / np_yi, 2)

            debt_to_asset_pct = _safe_float(fin.get("debt_to_asset_pct"))

        corr_vs_base: float | None = None
        if len(base_returns) >= 5 and sym in daily_returns_by_symbol:
            if sym == base_symbol:
                corr_vs_base = 1.0
            else:
                corr_vs_base = _compute_pearson_corr(base_returns, daily_returns_by_symbol[sym])

        excess_return_pct: float | None = None
        beta_vs_bm: float | None = None
        info_ratio_vs_bm: float | None = None
        if benchmark_payload is not None and prices and bm_aligned_prices:
            excess_return_pct, beta_vs_bm, info_ratio_vs_bm = _compute_benchmark_relative_metrics(
                prices,
                bm_aligned_prices,
                bm_total_return_pct=benchmark_payload.get("total_return_pct"),
            )

        asset_summaries.append(
            {
                "symbol": sym,
                "name": display_name,
                "market": target["market"],
                "asset_type": target["asset_type"],
                "asset_class": asset_class,
                "currency": currency,
                "unit": unit,
                "latest_price": round(latest_price, 2) if latest_price is not None else None,
                "change_pct": round(change_pct, 2) if change_pct is not None else None,
                "period_return_pct": analytics["period_return_pct"],
                "annualized_return_pct": analytics["annualized_return_pct"],
                "annualized_vol_pct": analytics["annualized_vol_pct"],
                "max_drawdown_pct": analytics["max_drawdown_pct"],
                "return_drawdown_ratio": analytics["return_drawdown_ratio"],
                "sharpe_ratio": analytics["sharpe_ratio"],
                "calmar_ratio": analytics["calmar_ratio"],
                "win_rate_pct": analytics["win_rate_pct"],
                "corr_vs_base": corr_vs_base,
                "excess_return_pct": excess_return_pct,
                "beta": beta_vs_bm,
                "information_ratio": info_ratio_vs_bm,
                "avg_daily_amount_yi": avg_daily_amount_yi,
                "period_turnover_pct": period_turnover_pct,
                "net_inflow_yi": flow.get("net_inflow_yi") if is_stock else None,
                "margin_balance_yi": flow.get("margin_balance_yi") if is_stock else None,
                "market_cap_yi": mcap_yi,
                "pe_ttm": round(pe_ttm, 2) if pe_ttm is not None else None,
                "pb": round(pb, 2) if pb is not None else None,
                "ps_ttm": round(ps_ttm, 2) if ps_ttm is not None else None,
                "dividend_yield_pct": (
                    round(dividend_yield_pct, 2) if dividend_yield_pct is not None else None
                ),
                "forward_pe": forward_pe,
                "consensus_growth_pct": consensus_growth_pct,
                "peg": peg,
                # DataHub does not expose daily historical PE/PB series -> strictly None (never fabricated)
                "pe_percentile_3y": None,
                "pb_percentile_3y": None,
                "report_date": fin.get("report_date") if is_stock else None,
                "revenue_yi": rev_yi,
                "net_profit_yi": np_yi,
                "revenue_yoy_pct": fin.get("revenue_yoy_pct") if is_stock else None,
                "net_profit_yoy_pct": fin.get("net_profit_yoy_pct") if is_stock else None,
                "gross_margin_pct": fin.get("gross_margin_pct") if is_stock else None,
                "net_margin_pct": fin.get("net_margin_pct") if is_stock else None,
                "roe_pct": fin.get("roe_pct") if is_stock else None,
                "ocf_yi": ocf_yi,
                "ocf_to_net_profit": round(ocf_to_np, 2) if ocf_to_np is not None else None,
                "debt_to_asset_pct": (
                    round(debt_to_asset_pct, 2) if debt_to_asset_pct is not None else None
                ),
                "fund_aum_yi": fprof.get("fund_aum_yi") if is_fund else None,
                "management_fee_pct": fprof.get("management_fee_pct") if is_fund else None,
                "custody_fee_pct": fprof.get("custody_fee_pct") if is_fund else None,
                "total_fee_pct": fprof.get("total_fee_pct") if is_fund else None,
                "tracking_target": fprof.get("tracking_target") if is_fund else None,
                "fund_benchmark": fprof.get("fund_benchmark") if is_fund else None,
                "fund_manager": fprof.get("fund_manager") if is_fund else None,
            }
        )

    compare_profile = _resolve_compare_profile(asset_summaries)
    annual_returns = _compute_annual_returns(
        aligned_dates, aligned_prices, target_symbols, current_year=today.year
    )
    correlation_matrix = _compute_correlation_matrix(target_symbols, daily_returns_by_symbol)

    pairwise_corr: float | None = None
    if len(asset_summaries) == 2:
        peer_asset = next((a for a in asset_summaries if a["symbol"] != base_symbol), None)
        if peer_asset is not None:
            pairwise_corr = peer_asset.get("corr_vs_base")

    sources_label = " / ".join(providers_seen[:3]) if providers_seen else "DataHub"
    chart_spec = _build_compare_chart_spec(
        assets=asset_summaries,
        aligned_dates=aligned_dates,
        sample_idxs=sample_idxs,
        nav_by_symbol=nav_by_symbol,
        base_symbol=base_symbol,
        benchmark=benchmark_payload,
        window_label=window_label,
        alignment_mode=alignment_mode,
        sources_label=sources_label,
    )
    metrics = _build_metric_rows(
        asset_summaries,
        dimensions=dimensions,
        compare_profile=compare_profile,
        has_benchmark=(benchmark_payload is not None),
    )

    chart_rel_path: str | None = None
    bundle_rel_path: str | None = None
    written_files: list[str] = []
    bundle_payload: dict[str, Any] = {
        "version": 2,
        "compare_profile": compare_profile,
        "window": window,
        "window_label": window_label,
        "start_date": start_str if window == "custom" else None,
        "end_date": cutoff_str if (window == "custom" and custom_end_str) else None,
        "dimensions": dimensions,
        "as_of": as_of or cutoff_str,
        "base_symbol": base_symbol,
        "benchmark_symbol": requested_benchmark,
        "risk_free_rate_pct": round(DEFAULT_RISK_FREE_RATE_ANNUAL * 100.0, 2),
        "pairwise_correlation": pairwise_corr,
        "date_range": {
            "start": aligned_dates[0] if aligned_dates else start_str,
            "end": aligned_dates[-1] if aligned_dates else kline_end_str,
            "trading_days": len(aligned_dates),
            "alignment_mode": alignment_mode,
        },
        "assets": asset_summaries,
        "metrics": metrics,
        "annual_returns": annual_returns,
        "correlation_matrix": correlation_matrix,
        "benchmark": benchmark_payload,
        "chart_path": None,
        "chart_spec": chart_spec,
        "providers": providers_seen,
        "gaps": gaps[:8],
    }
    if workspace is not None:
        try:
            artifacts_dir = workspace.root / "artifacts"
            artifacts_dir.mkdir(parents=True, exist_ok=True)
            if chart_spec is not None:
                chart_rel_path = "artifacts/compare_nav.chart.json"
                (workspace.root / chart_rel_path).write_text(
                    json.dumps(chart_spec, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                written_files.append(chart_rel_path)
                bundle_payload["chart_path"] = chart_rel_path

            bundle_rel_path = "artifacts/compare_bundle.json"
            (workspace.root / bundle_rel_path).write_text(
                json.dumps(bundle_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            written_files.append(bundle_rel_path)
        except OSError as exc:
            log.warning(
                "compare_prefetch_artifact_write_failed", session_id=session_id, error=str(exc)
            )

    bundle_payload["bundle_path"] = bundle_rel_path
    return {
        "compare_bundle": bundle_payload,
        "sources": sources_meta,
        "written_files": written_files,
        "prompt_block": format_compare_bundle_for_prompt(bundle_payload),
    }
