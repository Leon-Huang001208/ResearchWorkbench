"""V3-A.2: Full-Market 5,584-Stock Resumable Commercial Data Lake Backfill & Coverage Audit.

Ingests managed commercial data via sanctioned RWB DataHub HTTP (`RWB_DATAHUB_HTTP_URL`) or
StreamableHTTP Harness MCP (`RWB_HARNESS_PAT`), with strict fail-closed security:
- NEVER bypasses OS Keychain, NEVER reads macOS `security`, NEVER logs or prints credentials.
- Fails closed with `status="MANUAL_REQUIRED"` & `keychain_bypass_forbidden=True` when neither
  `RWB_DATAHUB_HTTP_URL` nor `RWB_HARNESS_PAT` is configured.
- Uses `sync_checkpoints` (`lake_store.upsert_checkpoint`), `lake_write_lock`, adaptive exponential
  backoff on 429/timeout/`provider_busy`, and graceful `quiet_hours` deferral for Zhiqiu.
- Emits structured coverage & historical floor audit (`runs/v3_commercial_coverage_audit.{json,md}`),
  honestly labeling pre-floor years `"证据缺失"` (`EARLY_HISTORY_MISSING_LABEL`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import sqlite3
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH, LAKE_ROOT
from research_engine.ingest.backfill_macro_industry_pit import sync_bond_and_yield_curve_pit
from research_engine.ingest.export_duckdb_parquet import export_lake_to_parquet_and_duckdb
from research_engine.ingest.lake_store import (
    connect_knowledge,
    connect_research,
    ensure_databases,
    lake_write_lock,
    normalize_canonical_symbol,
    record_sync_gap,
    record_sync_run,
    refresh_data_catalog_stats,
    register_raw_original,
    update_watermark,
    upsert_checkpoint,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.rwb_commercial_adapter import (
    EARLY_HISTORY_MISSING_LABEL,
    MANUAL_REQUIRED_STATUS,
    _extract_payload_error,
    _extract_rows_from_payload,
    _f,
    _iso_date,
    _make_reusable_mcp_caller,
    _normalize_cne6_rows,
    _normalize_consensus_rows,
    _normalize_flow_margin_rows,
    _normalize_rotation_rows,
    probe_rwb_commercial_readiness,
)

log = logging.getLogger(__name__)

DEFAULT_COMMERCIAL_FLOORS: dict[str, int] = {
    "mysql_papers": 2010,
    "mysql_cne6": 2015,
    "mysql_factors": 2015,
    "gsdatabase_rotation": 2016,
    "zhiqiu_consensus": 2010,
    "zhiqiu_reports": 2020,
    "tinysoft_margin": 2010,
    "bond_yield_etf": 2010,
}

# Tinysoft contract rejects `(end_day - start_day).days >= 60` (`task_contracts.py:2099`)
TINYSOFT_MAX_INCLUSIVE_SPAN_DAYS = 54  # 55 calendar days inclusive -> delta.days == 54 < 60

QUANT_PAPER_COLS: list[str] = [
    "paper_id",
    "title",
    "title_zh",
    "authors",
    "source_type",
    "source_provider",
    "source_url",
    "publication_date",
    "journal",
    "primary_category",
    "market",
    "domain",
    "methodology",
    "citation_count",
    "concepts_json",
    "raw_json",
    "available_at",
    "pit_basis",
    "source",
    "updated_at",
]

DOC_METADATA_COLS: list[str] = [
    "doc_id",
    "doc_type",
    "symbol",
    "business_date",
    "available_at",
    "pit_basis",
    "title",
    "publisher",
    "url",
    "content_hash",
    "wiki_node_id",
    "metadata_json",
    "source",
]

FLOW_MARGIN_COLS: list[str] = [
    "symbol",
    "business_date",
    "available_at",
    "pit_basis",
    "record_type",
    "sub_key",
    "net_buy",
    "buy_amt",
    "sell_amt",
    "margin_balance",
    "short_balance",
    "reason",
    "interpretation",
    "raw_json",
    "source",
]

CONSENSUS_COLS: list[str] = [
    "symbol",
    "business_date",
    "available_at",
    "pit_basis",
    "forecast_year",
    "metric_key",
    "institution",
    "value_num",
    "rating",
    "raw_json",
    "source",
]

CNE6_COLS: list[str] = [
    "trade_date",
    "factor_name",
    "available_at",
    "pit_basis",
    "factor_return",
    "extra_json",
    "source",
]

ROTATION_COLS: list[str] = [
    "trade_date",
    "target_code",
    "target_type",
    "available_at",
    "pit_basis",
    "odds_score",
    "trend_score",
    "crowding_score",
    "composite_score",
    "extra_json",
    "source",
]


def _resolve_knowledge_db_path(db_path: Path, knowledge_path: Path | None) -> Path:
    if knowledge_path is not None:
        return Path(knowledge_path)
    if db_path == DB_PATH:
        return KNOWLEDGE_DB_PATH
    if db_path.parent.name == "lake":
        return db_path.parent.parent / "knowledge" / "knowledge.sqlite3"
    return db_path.parent / "knowledge.sqlite3"


def _in_shanghai_quiet_hours(now_utc: datetime | None = None) -> bool:
    sh = (now_utc or datetime.now(UTC)).astimezone(ZoneInfo("Asia/Shanghai"))
    hhmm = sh.hour * 60 + sh.minute
    return hhmm >= (22 * 60 + 30) or hhmm < (7 * 60 + 30)


def _is_quiet_hours_error(exc: BaseException) -> bool:
    if "quiet_hours" in str(exc).lower():
        return True
    return bool(
        isinstance(exc, httpx.HTTPStatusError)
        and exc.response.status_code == 500
        and _in_shanghai_quiet_hours()
    )


def _is_retryable_error(exc: BaseException) -> bool:
    if _is_quiet_hours_error(exc):
        return False
    if isinstance(exc, (httpx.TimeoutException, httpx.TransportError, TimeoutError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in (429, 502, 503)
    msg = str(exc).lower()
    if "data_query_deadline" in msg:
        return False
    return any(tok in msg for tok in ("429", "provider_busy", "vendor_timeout", "timeout"))


def _call_tool_with_backoff(
    caller: Callable[..., dict[str, Any]],
    url: str,
    token: str,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    max_retries: int = 3,
    base_backoff_s: float = 1.0,
) -> dict[str, Any]:
    """Invoke a DataHub tool with adaptive exponential backoff on 429/busy/timeout."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return caller(
                url,
                token,
                "rwb_datahub_execute_tool",
                {"tool_name": tool_name, "arguments": arguments},
            )
        except Exception as exc:
            last_exc = exc
            if attempt >= max_retries or not _is_retryable_error(exc):
                raise
            wait_s = min(base_backoff_s * (2**attempt), 16.0)
            if isinstance(exc, httpx.HTTPStatusError):
                ra = exc.response.headers.get("Retry-After")
                if ra:
                    try:
                        wait_s = min(max(float(ra), wait_s), 20.0)
                    except ValueError:
                        pass
            log.warning(
                "commercial_tool_retry tool=%s attempt=%d wait_s=%.1f err=%s",
                tool_name,
                attempt + 1,
                wait_s,
                type(exc).__name__,
            )
            if wait_s > 0:
                time.sleep(wait_s)
    assert last_exc is not None
    raise last_exc


def _load_completed_checkpoints(conn: sqlite3.Connection, prefix: str) -> dict[str, str | None]:
    rows = conn.execute(
        "SELECT checkpoint_key, cursor_value FROM sync_checkpoints "
        "WHERE checkpoint_key LIKE ? AND status = 'completed'",
        (f"{prefix}%",),
    ).fetchall()
    return {str(r[0]): (str(r[1]) if r[1] is not None else None) for r in rows}


def _load_stock_universe(
    db_path: Path, *, symbols: Sequence[str] | None = None, max_stocks: int | None = None
) -> list[tuple[str, str | None]]:
    if symbols:
        out: list[tuple[str, str | None]] = []
        for raw in symbols:
            try:
                out.append((normalize_canonical_symbol(raw), None))
            except ValueError:
                continue
        return out[:max_stocks] if max_stocks else out

    with connect_research(db_path=db_path, readonly=True) as conn:
        rows = conn.execute(
            "SELECT symbol, list_date FROM dim_assets WHERE asset_type = 'stock' ORDER BY symbol ASC"
        ).fetchall()
    universe = [(str(r[0]), str(r[1])[:10] if r[1] else None) for r in rows]
    return universe[:max_stocks] if max_stocks else universe


def _build_55d_windows(
    start_date: str, end_date: str, *, newest_first: bool = True
) -> list[tuple[str, str]]:
    """Split [start_date, end_date] into <=55-day windows (strictly <60d per contract)."""
    s_d = date.fromisoformat(start_date)
    e_d = date.fromisoformat(end_date)
    if s_d > e_d:
        return []
    windows: list[tuple[str, str]] = []
    cur = s_d
    while cur <= e_d:
        nxt = min(cur + timedelta(days=TINYSOFT_MAX_INCLUSIVE_SPAN_DAYS), e_d)
        windows.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt + timedelta(days=1)
    if newest_first:
        windows.reverse()
    return windows


def _extract_next_cursor(res: dict[str, Any]) -> str | None:
    if not isinstance(res, dict):
        return None
    for lim in res.get("limitations") or []:
        text = str(lim)
        if text.startswith("next_cursor:"):
            val = text.split(":", 1)[1].strip()
            if val:
                return val
    meta = res.get("provider_metadata") or res.get("metadata") or {}
    if isinstance(meta, dict) and meta.get("next_cursor"):
        return str(meta["next_cursor"])
    return None


def _unwrap_tool_rows(res: Any, *, tool_label: str) -> list[dict[str, Any]]:
    err_msg = _extract_payload_error(res)
    if err_msg is not None:
        raise RuntimeError(f"{tool_label}_error:{err_msg}")
    return _extract_rows_from_payload(res)


# ---------------------------------------------------------------------------
# Source 1: Huayuan MySQL (Quant Papers, Barra CNE6, 488 Quant Factors)
# ---------------------------------------------------------------------------


def sync_huayuan_quant_papers(
    *,
    url: str,
    token: str,
    caller: Callable[..., dict[str, Any]],
    db_path: Path = DB_PATH,
    knowledge_path: Path | None = None,
    lake_root: Path = LAKE_ROOT,
    resume: bool = True,
    max_queries: int = 80,
    today: date | None = None,
) -> dict[str, Any]:
    """Backfill Huayuan MySQL `quant_paper` catalog + concepts into knowledge & doc index."""
    t0 = time.monotonic()
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    kdb = _resolve_knowledge_db_path(db_path, knowledge_path)
    ensure_databases(db_path=db_path, knowledge_path=kdb)

    with connect_research(db_path=db_path, readonly=True) as conn:
        done_ckpts = _load_completed_checkpoints(conn, "mysql:papers:") if resume else {}

    papers_by_id: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    queries_run = 0

    # Discovery pass (top 500 by date & citations) + targeted domain/market/methodology shards
    # because search_quant_papers caps each query at limit<=500 with no offset.
    base_shards: list[tuple[str, dict[str, Any]]] = [
        ("all_date", {"view": "papers", "sort_by": "date", "limit": 500}),
        ("all_cit", {"view": "papers", "sort_by": "citations", "limit": 500}),
    ]
    for s_name, s_args in base_shards:
        ckpt_key = f"mysql:papers:{s_name}"
        if ckpt_key in done_ckpts and s_name != "all_date":
            continue
        try:
            res = _call_tool_with_backoff(caller, url, token, "search_quant_papers", s_args)
            queries_run += 1
            for row in _unwrap_tool_rows(res, tool_label="search_quant_papers"):
                pid = str(row.get("paper_id") or "").strip()
                if pid:
                    papers_by_id[pid] = row
        except Exception as exc:  # noqa: BLE001
            errors.append(f"papers:{s_name}:{type(exc).__name__}")

    domains = sorted(
        {str(r.get("domain")) for r in papers_by_id.values() if r.get("domain")}
        | {
            "asset-pricing",
            "credit-risk",
            "factor-mining",
            "fintech-risk",
            "high-frequency",
            "market-microstructure",
            "others",
            "portfolio-optimization",
            "return-prediction",
            "risk-modeling",
            "sentiment-analysis",
            "volatility-forecasting",
        }
    )
    markets = sorted(
        {str(r.get("market")) for r in papers_by_id.values() if r.get("market")}
        | {
            "china-a-share",
            "equity",
            "fixed-income",
            "futures",
            "global-equity",
            "multi-asset",
            "options",
            "others",
            "us-equity",
        }
    )
    methodologies = sorted(
        {str(r.get("methodology")) for r in papers_by_id.values() if r.get("methodology")}
        | {
            "deep-learning",
            "econometrics",
            "gnn",
            "llm",
            "machine-learning",
            "optimization",
            "reinforcement-learning",
            "statistical-model",
            "text-mining",
            "transformer",
            "xgboost",
            "others",
        }
    )

    shard_plan: list[tuple[str, dict[str, Any]]] = []
    for dom in domains:
        shard_plan.append(
            (f"dom:{dom}:date", {"view": "papers", "domain": dom, "sort_by": "date", "limit": 500})
        )
        shard_plan.append(
            (
                f"dom:{dom}:cit",
                {"view": "papers", "domain": dom, "sort_by": "citations", "limit": 500},
            )
        )
    for mkt in markets:
        shard_plan.append(
            (f"mkt:{mkt}:date", {"view": "papers", "market": mkt, "sort_by": "date", "limit": 500})
        )
        shard_plan.append(
            (
                f"mkt:{mkt}:cit",
                {"view": "papers", "market": mkt, "sort_by": "citations", "limit": 500},
            )
        )
    for meth in methodologies:
        shard_plan.append(
            (
                f"meth:{meth}:date",
                {"view": "papers", "methodology": meth, "sort_by": "date", "limit": 500},
            )
        )

    completed_shards: list[str] = []
    for s_name, s_args in shard_plan:
        if queries_run >= max_queries:
            break
        ckpt_key = f"mysql:papers:{s_name}"
        if ckpt_key in done_ckpts:
            continue
        try:
            res = _call_tool_with_backoff(caller, url, token, "search_quant_papers", s_args)
            queries_run += 1
            for row in _unwrap_tool_rows(res, tool_label="search_quant_papers"):
                pid = str(row.get("paper_id") or "").strip()
                if pid:
                    papers_by_id[pid] = row
            completed_shards.append(ckpt_key)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"papers:{s_name}:{type(exc).__name__}")

    # Concepts enrichment (top 500 concepts)
    concepts_by_paper: dict[str, list[dict[str, Any]]] = {}
    try:
        cres = _call_tool_with_backoff(
            caller, url, token, "search_quant_papers", {"view": "concepts", "limit": 500}
        )
        for crow in _unwrap_tool_rows(cres, tool_label="search_quant_papers_concepts"):
            pid = str(crow.get("paper_id") or "").strip()
            if pid:
                concepts_by_paper.setdefault(pid, []).append(crow)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"papers:concepts:{type(exc).__name__}")

    now_iso = utc_now_iso()
    paper_tuples: list[tuple[Any, ...]] = []
    doc_tuples: list[tuple[Any, ...]] = []
    for pid, p in papers_by_id.items():
        if not isinstance(p, dict):
            continue
        pub = _iso_date(p.get("publication_date")) or "2020-01-01"
        if pub > ref_today:
            continue
        avail = pub
        title = str(p.get("title") or p.get("title_zh") or pid).strip()
        raw_str = json.dumps(p, ensure_ascii=False)
        cit_val = _f(p.get("citation_count"))
        cjson = (
            json.dumps(concepts_by_paper[pid], ensure_ascii=False)
            if pid in concepts_by_paper
            else None
        )
        paper_tuples.append(
            (
                pid,
                title,
                p.get("title_zh"),
                p.get("authors"),
                p.get("source_type"),
                p.get("source_provider"),
                p.get("source_url"),
                pub,
                p.get("journal"),
                p.get("primary_category"),
                p.get("market"),
                p.get("domain"),
                p.get("methodology"),
                int(cit_val) if cit_val is not None else None,
                cjson,
                raw_str,
                avail,
                "first_observed",
                "mysql_quant_paper",
                now_iso,
            )
        )
        doc_tuples.append(
            (
                f"quant_paper:{pid}",
                "quant_paper",
                None,
                pub,
                avail,
                "first_observed",
                title,
                str(p.get("journal") or p.get("source_provider") or "arxiv"),
                p.get("source_url"),
                hashlib.sha256(raw_str.encode("utf-8")).hexdigest(),
                None,
                raw_str,
                "mysql_quant_paper",
            )
        )

    with lake_write_lock(lake_root):
        if paper_tuples:
            with connect_knowledge(db_path=kdb) as kconn:
                upsert_many(kconn, "quant_paper_catalog", QUANT_PAPER_COLS, paper_tuples)
        with connect_research(db_path=db_path) as conn:
            n_docs = upsert_many(conn, "doc_metadata_index", DOC_METADATA_COLS, doc_tuples)
            for ckpt_key in completed_shards:
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ckpt_key,
                    dataset_key="mysql:quant_papers",
                    cursor_value=ref_today,
                    completed_items=len(paper_tuples),
                    total_items=4190,
                    status="completed",
                )
            with connect_knowledge(db_path=kdb, readonly=True) as kconn:
                total_papers = int(
                    kconn.execute("SELECT COUNT(*) FROM quant_paper_catalog").fetchone()[0]
                )
            update_watermark(
                conn,
                "quant_paper_catalog:mysql",
                ref_today,
                total_papers,
                "ok" if not errors else "partial",
                f"unique_papers={total_papers}",
            )

    return {
        "source": "mysql_papers",
        "status": "succeeded" if not errors else ("partial" if paper_tuples else "failed"),
        "queries_run": queries_run,
        "papers_upserted": len(paper_tuples),
        "total_papers_in_knowledge_db": total_papers,
        "doc_metadata_upserted": n_docs,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "errors": errors[:20],
    }


def sync_huayuan_cne6_risk(
    *,
    url: str,
    token: str,
    caller: Callable[..., dict[str, Any]],
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    start_date: str = "2015-01-01",
    end_date: str | None = None,
    resume: bool = True,
    max_windows: int | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Backfill Huayuan Barra CNE6 daily factor returns (`cne6_risk_daily`) + info/exposure check."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = min(end_date or ref_today.isoformat(), ref_today.isoformat())
    ensure_databases(db_path=db_path)

    with connect_research(db_path=db_path, readonly=True) as conn:
        done_ckpts = _load_completed_checkpoints(conn, "mysql:cne6:") if resume else {}

    errors: list[str] = []
    # Fetch factor metadata dictionary (`info`)
    info_count = 0
    try:
        info_res = _call_tool_with_backoff(
            caller, url, token, "get_risk_model", {"view": "info", "limit": 500}
        )
        info_count = len(_unwrap_tool_rows(info_res, tool_label="get_risk_model_info"))
    except Exception as exc:  # noqa: BLE001
        errors.append(f"cne6:info:{type(exc).__name__}")

    # Step backward in 12-calendar-day windows (~9 trading days * ~35 factors <= 350 < 500 limit)
    s_d = date.fromisoformat(start_date)
    e_d = date.fromisoformat(cutoff)
    windows: list[tuple[str, str]] = []
    cur = e_d
    while cur >= s_d:
        w_start = max(s_d, cur - timedelta(days=11))
        windows.append((w_start.isoformat(), cur.isoformat()))
        cur = w_start - timedelta(days=1)

    if max_windows is not None:
        windows = windows[:max_windows]

    total_written = 0
    windows_processed = 0
    pending_rows: list[tuple[Any, ...]] = []
    pending_ckpts: list[str] = []

    def _flush() -> None:
        nonlocal total_written
        if not pending_rows and not pending_ckpts:
            return
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            if pending_rows:
                total_written += upsert_many(conn, "cne6_risk_daily", CNE6_COLS, pending_rows)
            for ck in pending_ckpts:
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ck,
                    dataset_key="mysql:cne6_risk_daily",
                    cursor_value=ck.rsplit(":", 1)[-1],
                    completed_items=total_written,
                    total_items=len(windows),
                    status="completed",
                )
        pending_rows.clear()
        pending_ckpts.clear()

    today_str = ref_today.isoformat()
    for w_start, w_end in windows:
        ckpt_key = f"mysql:cne6:{w_start}_{w_end}"
        # Skip completed historical windows; always refresh the newest 2 windows
        if ckpt_key in done_ckpts and w_end < (e_d - timedelta(days=24)).isoformat():
            continue
        try:
            res = _call_tool_with_backoff(
                caller,
                url,
                token,
                "get_risk_model",
                {"view": "return", "start_date": w_start, "end_date": w_end, "limit": 500},
            )
            norm = _normalize_cne6_rows(
                _unwrap_tool_rows(res, tool_label="get_risk_model_return"),
                source="mysql_hysc_cne6",
                today=ref_today,
            )
            pending_rows.extend(norm)
            if w_end < today_str:
                pending_ckpts.append(ckpt_key)
            windows_processed += 1
            if len(pending_rows) >= 5000:
                _flush()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cne6:{w_start}..{w_end}:{type(exc).__name__}")

    _flush()

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        cnt, min_dt, max_dt = conn.execute(
            "SELECT COUNT(*), MIN(trade_date), MAX(trade_date) FROM cne6_risk_daily"
        ).fetchone()
        update_watermark(
            conn,
            "cne6_risk_daily:mysql",
            max_dt,
            int(cnt),
            "ok" if not errors else "partial",
            f"info_factors={info_count}",
        )

    return {
        "source": "mysql_cne6",
        "status": "succeeded" if not errors else ("partial" if int(cnt) > 0 else "failed"),
        "info_factors": info_count,
        "windows_processed": windows_processed,
        "rows_written": total_written,
        "total_rows_in_db": int(cnt),
        "min_date": min_dt,
        "max_date": max_dt,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "errors": errors[:20],
    }


def sync_huayuan_quant_factors(
    *,
    url: str,
    token: str,
    caller: Callable[..., dict[str, Any]],
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    max_factors_for_values: int = 30,
    resume: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    """Sync all 488 Huayuan MySQL factor definitions (`quant_factor_catalog`) & latest values."""
    t0 = time.monotonic()
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    ensure_databases(db_path=db_path)
    errors: list[str] = []

    factors: list[dict[str, Any]] = []
    try:
        res = _call_tool_with_backoff(
            caller, url, token, "search_quant_factors", {"source": "mysql", "limit": 500}
        )
        factors = _unwrap_tool_rows(res, tool_label="search_quant_factors")
    except Exception as exc:  # noqa: BLE001
        errors.append(f"factors:catalog:{type(exc).__name__}")

    now_iso = utc_now_iso()
    cat_rows: list[tuple[Any, ...]] = []
    for f in factors:
        if not isinstance(f, dict):
            continue
        fid_num = f.get("FACTOR_ID")
        fname = str(f.get("FACTOR_NAME") or "").strip()
        if fid_num is None or not fname:
            continue
        cat_rows.append(
            (
                f"hy_mysql:{fid_num}",
                fname,
                "huayuan_mysql",
                str(f.get("DESCRIPTION") or "") or None,
                "pending",
                now_iso,
                json.dumps(f, ensure_ascii=False),
            )
        )

    with connect_research(db_path=db_path, readonly=True) as conn:
        done_ckpts = _load_completed_checkpoints(conn, "mysql:factor_val:") if resume else {}

    val_rows: list[tuple[Any, ...]] = []
    sampled_factors = 0
    done_factor_ckpts: list[tuple[str, str]] = []
    for f in factors[:max_factors_for_values]:
        if not isinstance(f, dict):
            continue
        fid_num = f.get("FACTOR_ID")
        fname = str(f.get("FACTOR_NAME") or "").strip()
        if fid_num is None or not fname:
            continue
        try:
            fid_int = int(fid_num)
        except (TypeError, ValueError):
            continue
        max_dt = _iso_date(f.get("MAX_TRADE_DT")) or ref_today
        ckpt_key = f"mysql:factor_val:{fid_num}:{max_dt}"
        if ckpt_key in done_ckpts:
            continue
        try:
            vres = _call_tool_with_backoff(
                caller,
                url,
                token,
                "get_quant_factor_values",
                {"source": "mysql", "factor_id": fid_int, "view": "values", "limit": 500},
            )
            for v in _unwrap_tool_rows(vres, tool_label="get_quant_factor_values"):
                dt = _iso_date(v.get("TRADE_DT"))
                raw_sym = str(v.get("S_INFO_WINDCODE") or "").strip()
                fval = _f(v.get("FACTOR_VALUE"))
                if not dt or not raw_sym or fval is None or dt > ref_today:
                    continue
                try:
                    sym = normalize_canonical_symbol(raw_sym)
                except ValueError:
                    continue
                val_rows.append(
                    (
                        f"hy_mysql:{fid_num}",
                        sym,
                        dt,
                        dt,
                        "vendor_native",
                        fval,
                        None,
                        "mysql_astock_factor_value",
                    )
                )
            sampled_factors += 1
            done_factor_ckpts.append((ckpt_key, max_dt))
        except Exception as exc:  # noqa: BLE001
            errors.append(f"factor_val:{fid_num}:{type(exc).__name__}")

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        if cat_rows:
            conn.executemany(
                """
                INSERT INTO quant_factor_catalog
                (factor_id, factor_name, category, formula_desc, quant_audit_status, updated_at, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(factor_id) DO UPDATE SET
                    factor_name = excluded.factor_name,
                    formula_desc = excluded.formula_desc,
                    updated_at = excluded.updated_at,
                    metadata_json = excluded.metadata_json
                """,
                cat_rows,
            )
        n_vals = upsert_many(
            conn,
            "quant_factor_values",
            [
                "factor_id",
                "symbol",
                "business_date",
                "available_at",
                "pit_basis",
                "value",
                "zscore",
                "source",
            ],
            val_rows,
        )
        for ck, mdt in done_factor_ckpts:
            upsert_checkpoint(
                conn,
                checkpoint_key=ck,
                dataset_key="mysql:quant_factor_values",
                cursor_value=mdt,
                completed_items=1,
                total_items=1,
                status="completed",
            )
        cat_cnt = int(conn.execute("SELECT COUNT(*) FROM quant_factor_catalog").fetchone()[0])
        val_cnt = int(conn.execute("SELECT COUNT(*) FROM quant_factor_values").fetchone()[0])
        update_watermark(
            conn,
            "quant_factor_catalog:mysql",
            ref_today,
            cat_cnt,
            "ok" if not errors else "partial",
            f"huayuan_factors={len(cat_rows)}",
        )

    return {
        "source": "mysql_factors",
        "status": "succeeded" if not errors else ("partial" if cat_rows else "failed"),
        "catalog_synced": len(cat_rows),
        "values_written": n_vals,
        "sampled_factors": sampled_factors,
        "total_catalog_in_db": cat_cnt,
        "total_values_in_db": val_cnt,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "errors": errors[:20],
    }


# ---------------------------------------------------------------------------
# Source 2: Guosheng GSDatabase (Style + CITIC Industry + ETF Rotation Signals)
# ---------------------------------------------------------------------------


def sync_guosheng_rotation(
    *,
    url: str,
    token: str,
    caller: Callable[..., dict[str, Any]],
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    start_date: str = "2016-01-01",
    end_date: str | None = None,
    resume: bool = True,
    max_pages_per_chunk: int = 25,
    max_seconds: float | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Backfill Guosheng style + CITIC industry + ETF rotation signals (`rotation_signals_daily`)."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = min(end_date or ref_today.isoformat(), ref_today.isoformat())
    ensure_databases(db_path=db_path)

    with connect_research(db_path=db_path, readonly=True) as conn:
        done_ckpts = _load_completed_checkpoints(conn, "gs:rotation:") if resume else {}

    errors: list[str] = []
    pending_rows: dict[tuple[Any, Any, Any], tuple[Any, ...]] = {}
    pending_ckpts: list[tuple[str, str]] = []
    written_total = 0

    def _flush(total_items: int) -> None:
        nonlocal written_total
        if not pending_rows and not pending_ckpts:
            return
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            if pending_rows:
                written_total += upsert_many(
                    conn, "rotation_signals_daily", ROTATION_COLS, list(pending_rows.values())
                )
            for ck, dt_val in pending_ckpts:
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ck,
                    dataset_key="gs:rotation_signals_daily",
                    cursor_value=dt_val,
                    completed_items=written_total,
                    total_items=total_items,
                    status="completed",
                )
        pending_rows.clear()
        pending_ckpts.clear()

    # 1. Always fetch latest snapshots (style_latest, industry_citic_latest, industry_etf_latest)
    for rot_view, rot_type in (
        ("style_latest", "style"),
        ("industry_citic_latest", "citic_industry"),
        ("industry_etf_latest", "etf"),
    ):
        try:
            res = _call_tool_with_backoff(
                caller,
                url,
                token,
                "get_quant_portfolios_signals",
                {"view": rot_view, "limit": 500},
            )
            enriched = [
                {**dict(it), "target_type": rot_type}
                for it in _unwrap_tool_rows(res, tool_label=f"gs_{rot_view}")
            ]
            for row in _normalize_rotation_rows(
                enriched, source="gsdatabase_latest", today=ref_today
            ):
                pending_rows[(row[0], row[1], row[2])] = row
        except Exception as exc:  # noqa: BLE001
            errors.append(f"gs:{rot_view}:{type(exc).__name__}")

    # 2. Historical paginated backfill in 30-day chunks (interleaved by chunk across views)
    s_d = date.fromisoformat(start_date)
    e_d = date.fromisoformat(cutoff)
    chunks: list[tuple[str, str]] = []
    cur = e_d
    while cur >= s_d:
        c_start = max(s_d, cur - timedelta(days=29))
        chunks.append((c_start.isoformat(), cur.isoformat()))
        cur = c_start - timedelta(days=1)

    views_cfg: list[tuple[str, dict[str, Any], str]] = [
        ("style", {"view": "style"}, "style"),
        ("industry_citic", {"view": "industry", "industry_type": "citic"}, "citic_industry"),
        ("industry_etf", {"view": "industry", "industry_type": "etf"}, "etf"),
    ]
    total_ckpts = len(chunks) * len(views_cfg)
    _flush(total_ckpts)

    consec_empty_by_tag: dict[str, int] = {tag: 0 for tag, _, _ in views_cfg}
    stopped_tags: set[str] = set()
    budget_exhausted = False
    recent_refresh_floor = (e_d - timedelta(days=14)).isoformat()

    for c_start, c_end in chunks:
        if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
            budget_exhausted = True
            break
        for tag, base_args, rot_type in views_cfg:
            if tag in stopped_tags:
                continue
            if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
                budget_exhausted = True
                break
            ckpt_key = f"gs:rotation:{tag}:{c_start}_{c_end}"
            if ckpt_key in done_ckpts and c_end < recent_refresh_floor:
                continue
            cursor: str | None = None
            chunk_ok = True
            chunk_rows = 0
            for _ in range(max_pages_per_chunk):
                args = {
                    **base_args,
                    "start_date": c_start,
                    "end_date": c_end,
                    "limit": 2000,
                }
                if cursor:
                    args["cursor"] = cursor
                try:
                    res = _call_tool_with_backoff(
                        caller, url, token, "get_quant_portfolios_signals", args
                    )
                    raw_items = _unwrap_tool_rows(res, tool_label=f"gs_{tag}")
                    enriched = [{**dict(it), "target_type": rot_type} for it in raw_items]
                    norm = _normalize_rotation_rows(
                        enriched, source=f"gsdatabase_{tag}", today=ref_today
                    )
                    for row in norm:
                        pending_rows[(row[0], row[1], row[2])] = row
                    chunk_rows += len(norm)
                    cursor = _extract_next_cursor(res)
                    if not cursor or not raw_items:
                        break
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"gs:{tag}:{c_start}..{c_end}:{type(exc).__name__}")
                    chunk_ok = False
                    break
            if chunk_ok and c_end < ref_today.isoformat():
                pending_ckpts.append((ckpt_key, c_end))
            if chunk_rows == 0:
                consec_empty_by_tag[tag] += 1
                if c_end < "2020-01-01" and consec_empty_by_tag[tag] >= 2:
                    stopped_tags.add(tag)
            else:
                consec_empty_by_tag[tag] = 0
        if len(pending_rows) >= 1000 or len(pending_ckpts) >= 6:
            _flush(total_ckpts)
        if budget_exhausted or len(stopped_tags) == len(views_cfg):
            break

    _flush(total_ckpts)

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        cnt, min_dt, max_dt = conn.execute(
            "SELECT COUNT(*), MIN(trade_date), MAX(trade_date) FROM rotation_signals_daily"
        ).fetchone()
        update_watermark(
            conn,
            "rotation_signals_daily:gsdatabase",
            max_dt,
            int(cnt),
            "ok" if not (errors or budget_exhausted) else "partial",
            f"written={written_total}",
        )

    return {
        "source": "gsdatabase_rotation",
        "status": (
            "succeeded"
            if not (errors or budget_exhausted)
            else ("partial" if int(cnt) > 0 else "failed")
        ),
        "budget_exhausted": budget_exhausted,
        "rows_written": written_total,
        "total_rows_in_db": int(cnt),
        "min_date": min_dt,
        "max_date": max_dt,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "errors": errors[:20],
    }


# ---------------------------------------------------------------------------
# Source 3: Zhiqiu (Consensus PIT + Research Reports Metadata)
# ---------------------------------------------------------------------------


def sync_zhiqiu_consensus_and_reports(
    *,
    url: str,
    token: str,
    caller: Callable[..., dict[str, Any]],
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    symbols: Sequence[str] | None = None,
    max_stocks: int | None = None,
    batch_size: int = 50,
    include_reports: bool = True,
    resume: bool = True,
    max_seconds: float | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Batched, resumable Zhiqiu consensus (`consensus_pit`) & reports (`doc_metadata_index`)."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    today_str = ref_today.isoformat()
    ensure_databases(db_path=db_path)

    universe = [
        sym for sym, _ in _load_stock_universe(db_path, symbols=symbols, max_stocks=max_stocks)
    ]
    with connect_research(db_path=db_path, readonly=True) as conn:
        done_ckpts = _load_completed_checkpoints(conn, "zhiqiu:stock:") if resume else {}

    pending_cons: list[tuple[Any, ...]] = []
    pending_docs: list[tuple[Any, ...]] = []
    pending_ckpts: list[str] = []
    written_cons = 0
    written_docs = 0
    stocks_done = 0
    quiet_hours_deferred = False
    errors: list[str] = []

    def _flush() -> None:
        nonlocal written_cons, written_docs
        if not pending_cons and not pending_docs and not pending_ckpts:
            return
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            if pending_cons:
                written_cons += upsert_many(conn, "consensus_pit", CONSENSUS_COLS, pending_cons)
            if pending_docs:
                written_docs += upsert_many(
                    conn, "doc_metadata_index", DOC_METADATA_COLS, pending_docs
                )
            for ck in pending_ckpts:
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ck,
                    dataset_key="zhiqiu:consensus_pit",
                    cursor_value=today_str,
                    completed_items=1,
                    total_items=len(universe),
                    status="completed",
                )
        pending_cons.clear()
        pending_docs.clear()
        pending_ckpts.clear()

    for sym in universe:
        if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
            break
        ckpt_key = f"zhiqiu:stock:{sym}"
        if ckpt_key in done_ckpts and done_ckpts[ckpt_key] == today_str:
            continue
        sym_ok = True
        try:
            res = _call_tool_with_backoff(
                caller,
                url,
                token,
                "get_stock_consensus",
                {"view": "expect", "asset": sym},
            )
            items = _unwrap_tool_rows(res, tool_label="get_stock_consensus")
            pending_cons.extend(
                _normalize_consensus_rows(
                    sym, items, source="zhiqiu_reports_expect", today=ref_today
                )
            )
        except Exception as exc:  # noqa: BLE001
            if _is_quiet_hours_error(exc):
                quiet_hours_deferred = True
                errors.append(f"zhiqiu:quiet_hours:{sym}")
                break
            sym_ok = False
            errors.append(f"consensus:{sym}:{type(exc).__name__}")

        if include_reports and not quiet_hours_deferred:
            try:
                rres = _call_tool_with_backoff(
                    caller,
                    url,
                    token,
                    "search_research_reports",
                    {"source": "zhiqiu", "asset": sym, "limit": 20},
                )
                for rrow in _unwrap_tool_rows(rres, tool_label="search_research_reports"):
                    did = str(rrow.get("doc_id") or rrow.get("attach_obj_id") or "").strip()
                    if not did:
                        continue
                    pub = _iso_date(rrow.get("published_at") or rrow.get("date")) or today_str
                    if pub > today_str:
                        continue
                    avail = _iso_date(rrow.get("available_at")) or pub
                    if avail > today_str or avail < pub:
                        continue
                    title = str(rrow.get("title") or did).strip()
                    raw_str = json.dumps(rrow, ensure_ascii=False)
                    pending_docs.append(
                        (
                            f"zhiqiu_report:{did}",
                            "report",
                            sym,
                            pub,
                            avail,
                            "first_observed",
                            title,
                            rrow.get("org"),
                            None,
                            hashlib.sha256(raw_str.encode("utf-8")).hexdigest(),
                            None,
                            raw_str,
                            "zhiqiu_reports",
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                if _is_quiet_hours_error(exc):
                    quiet_hours_deferred = True
                    errors.append(f"zhiqiu:quiet_hours:{sym}")
                    break
                sym_ok = False
                errors.append(f"reports:{sym}:{type(exc).__name__}")

        if sym_ok:
            pending_ckpts.append(ckpt_key)
            stocks_done += 1
        if len(pending_ckpts) >= batch_size:
            _flush()

    _flush()

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        cons_cnt, cons_syms, cons_min, cons_max = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT symbol), MIN(business_date), MAX(business_date) FROM consensus_pit"
        ).fetchone()
        doc_cnt = int(conn.execute("SELECT COUNT(*) FROM doc_metadata_index").fetchone()[0])
        if quiet_hours_deferred:
            record_sync_gap(
                conn,
                dataset_key="commercial:zhiqiu_consensus",
                symbol="__MARKET__",
                missing_date=today_str,
                reason="quiet_hours_deferred",
                detail="Zhiqiu active window is 07:30-22:30 Asia/Shanghai; queued for next active/17:30 sync",
            )
        update_watermark(
            conn,
            "consensus_pit:zhiqiu",
            cons_max,
            int(cons_cnt),
            "quiet_hours_deferred" if quiet_hours_deferred else ("ok" if not errors else "partial"),
            f"stocks={cons_syms}",
        )

    status = (
        "QUIET_HOURS_DEFERRED"
        if quiet_hours_deferred and stocks_done == 0
        else ("succeeded" if not errors else ("partial" if int(cons_cnt) > 0 else "failed"))
    )
    return {
        "source": "zhiqiu_reports",
        "status": status,
        "quiet_hours_deferred": quiet_hours_deferred,
        "stocks_completed_this_run": stocks_done,
        "consensus_written": written_cons,
        "reports_written": written_docs,
        "total_consensus_in_db": int(cons_cnt),
        "consensus_symbols_in_db": int(cons_syms),
        "total_docs_in_db": doc_cnt,
        "min_date": cons_min,
        "max_date": cons_max,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "errors": errors[:20],
    }


# ---------------------------------------------------------------------------
# Source 4: Tinysoft Margin Trading (55-day chunks across 5,584 stocks)
# ---------------------------------------------------------------------------


def sync_tinysoft_margin_full_market(
    *,
    url: str,
    token: str,
    caller: Callable[..., dict[str, Any]],
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    symbols: Sequence[str] | None = None,
    start_date: str = "2010-03-31",
    end_date: str | None = None,
    max_stocks: int | None = None,
    max_windows_per_stock: int | None = None,
    max_seconds: float | None = None,
    resume: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    """Resumable Tinysoft margin_trading backfill chunked into <=55-day windows (<60d contract)."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = min(end_date or ref_today.isoformat(), ref_today.isoformat())
    floor_date = max(start_date, "2010-03-31")
    ensure_databases(db_path=db_path)

    universe = _load_stock_universe(db_path, symbols=symbols, max_stocks=max_stocks)
    with connect_research(db_path=db_path, readonly=True) as conn:
        done_ckpts = _load_completed_checkpoints(conn, "tinysoft:margin:") if resume else {}

    pending_rows: dict[tuple[Any, Any, Any, Any], tuple[Any, ...]] = {}
    pending_ckpts: list[tuple[str, str, int, int]] = []
    written = 0
    windows_queried = 0
    stocks_touched = 0
    errors: list[str] = []

    def _flush() -> None:
        nonlocal written
        if not pending_rows and not pending_ckpts:
            return
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            if pending_rows:
                written += upsert_many(
                    conn, "flow_margin_pit", FLOW_MARGIN_COLS, list(pending_rows.values())
                )
            for ck, cur_val, comp_cnt, tot_cnt in pending_ckpts:
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ck,
                    dataset_key="tinysoft:flow_margin_pit",
                    cursor_value=cur_val,
                    completed_items=comp_cnt,
                    total_items=tot_cnt,
                    status="completed",
                )
        pending_rows.clear()
        pending_ckpts.clear()

    budget_exhausted = False
    # Precompute per-stock 55-day windows and iterate breadth-first across the universe
    # so budgeted runs maximize 5,584-stock breadth before deepening older years.
    stock_windows: list[tuple[str, list[tuple[str, str]]]] = []
    max_win_count = 0
    for sym, list_dt in universe:
        eff_start = max(floor_date, list_dt) if list_dt else floor_date
        if eff_start > cutoff:
            continue
        wins = _build_55d_windows(eff_start, cutoff, newest_first=True)
        if max_windows_per_stock is not None:
            wins = wins[:max_windows_per_stock]
        if wins:
            stock_windows.append((sym, wins))
            max_win_count = max(max_win_count, len(wins))

    touched_syms: set[str] = set()
    recent_refresh_floor = (ref_today - timedelta(days=7)).isoformat()
    for w_idx in range(max_win_count):
        if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
            budget_exhausted = True
            break
        for sym, wins in stock_windows:
            if w_idx >= len(wins):
                continue
            if max_seconds is not None and (time.monotonic() - t0) >= max_seconds:
                budget_exhausted = True
                break
            w_start, w_end = wins[w_idx]
            ckpt_key = f"tinysoft:margin:{sym}:{w_start}_{w_end}"
            if ckpt_key in done_ckpts and w_end < recent_refresh_floor:
                continue
            try:
                res = _call_tool_with_backoff(
                    caller,
                    url,
                    token,
                    "get_stock_flow_margin",
                    {
                        "asset": sym,
                        "dataset": "margin_trading",
                        "start_date": w_start,
                        "end_date": w_end,
                    },
                )
                raw_rows = _unwrap_tool_rows(res, tool_label="get_stock_flow_margin")
                windows_queried += 1
                touched_syms.add(sym)
                norm = _normalize_flow_margin_rows(
                    raw_rows,
                    source="tinysoft_margin_trading",
                    today=ref_today,
                )
                for r in norm:
                    sub_k = str(r[5] or "default")
                    row_mapped = (
                        r[0],
                        r[1],
                        r[2],
                        r[3],
                        r[4],
                        sub_k,
                        r[6],
                        r[7],
                        r[8],
                        r[9],
                        r[10],
                        r[5] or None,
                        r[11],
                        r[12],
                        r[13],
                    )
                    pending_rows[(r[0], r[1], r[4], sub_k)] = row_mapped
                if w_end < cutoff:
                    pending_ckpts.append((ckpt_key, w_end, w_idx + 1, len(wins)))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{sym}[{w_start}..{w_end}]:{type(exc).__name__}")
            if len(pending_rows) >= 2000 or len(pending_ckpts) >= 200:
                _flush()
        if budget_exhausted:
            break
    stocks_touched = len(touched_syms)

    _flush()

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        tot_margin, syms_margin, min_dt, max_dt = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT symbol), MIN(business_date), MAX(business_date) "
            "FROM flow_margin_pit WHERE record_type = 'margin'"
        ).fetchone()
        update_watermark(
            conn,
            "flow_margin_pit:tinysoft_margin",
            max_dt,
            int(tot_margin),
            "partial" if (errors or budget_exhausted) else "ok",
            f"stocks_margin={syms_margin}",
        )

    tinysoft_status = (
        "failed"
        if (errors and written == 0 and not budget_exhausted)
        else ("partial" if (errors or budget_exhausted) else "succeeded")
    )
    return {
        "source": "tinysoft_margin",
        "status": tinysoft_status,
        "budget_exhausted": budget_exhausted,
        "stocks_touched": stocks_touched,
        "windows_queried": windows_queried,
        "rows_written": written,
        "total_margin_rows_in_db": int(tot_margin),
        "margin_symbols_in_db": int(syms_margin),
        "min_date": min_dt,
        "max_date": max_dt,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "errors": errors[:20],
    }


# ---------------------------------------------------------------------------
# Coverage & Historical Floor Audit (`runs/v3_commercial_coverage_audit.{json,md}`)
# ---------------------------------------------------------------------------


def build_commercial_coverage_audit(
    *,
    db_path: Path = DB_PATH,
    knowledge_path: Path | None = None,
    lake_root: Path = LAKE_ROOT,
    write_files: bool = True,
    floor_start_year: int = 2005,
    today: date | None = None,
) -> dict[str, Any]:
    """Audit live commercial & bond coverage and label pre-floor years '证据缺失'."""
    ref_today = today or datetime.now(UTC).date()
    end_year = ref_today.year
    kdb = _resolve_knowledge_db_path(db_path, knowledge_path)
    ensure_databases(db_path=db_path, knowledge_path=kdb)

    table_defs: list[tuple[str, str, str, str, int, str | None]] = [
        (
            "cne6_risk_daily",
            "trade_date",
            "factor_name",
            "",
            DEFAULT_COMMERCIAL_FLOORS["mysql_cne6"],
            None,
        ),
        (
            "quant_factor_values",
            "business_date",
            "symbol",
            "",
            DEFAULT_COMMERCIAL_FLOORS["mysql_factors"],
            None,
        ),
        (
            "rotation_signals_daily",
            "trade_date",
            "target_code",
            "",
            DEFAULT_COMMERCIAL_FLOORS["gsdatabase_rotation"],
            None,
        ),
        (
            "consensus_pit",
            "business_date",
            "symbol",
            "",
            DEFAULT_COMMERCIAL_FLOORS["zhiqiu_consensus"],
            None,
        ),
        (
            "flow_margin_pit",
            "business_date",
            "symbol",
            "WHERE record_type = 'margin'",
            DEFAULT_COMMERCIAL_FLOORS["tinysoft_margin"],
            "margin_only",
        ),
        (
            "bond_daily_raw",
            "trade_date",
            "symbol",
            "",
            DEFAULT_COMMERCIAL_FLOORS["bond_yield_etf"],
            None,
        ),
        (
            "doc_metadata_index",
            "business_date",
            "doc_id",
            "",
            DEFAULT_COMMERCIAL_FLOORS["zhiqiu_reports"],
            None,
        ),
    ]

    with connect_research(db_path=db_path, readonly=True) as conn:
        universe_cnt = int(
            conn.execute("SELECT COUNT(*) FROM dim_assets WHERE asset_type = 'stock'").fetchone()[0]
        )
        datasets_audit: list[dict[str, Any]] = []
        for tbl, dcol, entity_col, where_sql, floor_yr, note in table_defs:
            cnt, ent_cnt, min_d, max_d = conn.execute(
                f'SELECT COUNT(*), COUNT(DISTINCT "{entity_col}"), MIN("{dcol}"), MAX("{dcol}") '
                f'FROM "{tbl}" {where_sql}'
            ).fetchone()
            yr_rows = conn.execute(
                f'SELECT SUBSTR("{dcol}", 1, 4) AS yr, COUNT(*) '
                f'FROM "{tbl}" {where_sql} GROUP BY yr ORDER BY yr'
            ).fetchall()
            yr_map = {str(r[0]): int(r[1]) for r in yr_rows if r[0]}
            year_status: dict[str, Any] = {}
            for yr in range(floor_start_year, end_year + 1):
                y_str = str(yr)
                y_cnt = yr_map.get(y_str, 0)
                if yr < floor_yr and y_cnt == 0:
                    year_status[y_str] = EARLY_HISTORY_MISSING_LABEL
                elif y_cnt == 0:
                    year_status[y_str] = EARLY_HISTORY_MISSING_LABEL if yr < floor_yr else 0
                else:
                    year_status[y_str] = y_cnt

            datasets_audit.append(
                {
                    "table": tbl,
                    "scope": note or "full",
                    "rows": int(cnt),
                    "distinct_entities": int(ent_cnt),
                    "universe_stocks": universe_cnt,
                    "stock_coverage_pct": (
                        round(int(ent_cnt) / universe_cnt * 100.0, 2)
                        if universe_cnt > 0 and entity_col == "symbol"
                        else None
                    ),
                    "min_date": min_d,
                    "max_date": max_d,
                    "authentic_floor_year": floor_yr,
                    "early_history_label": EARLY_HISTORY_MISSING_LABEL,
                    "year_coverage": year_status,
                }
            )
        cat_cnt = int(conn.execute("SELECT COUNT(*) FROM quant_factor_catalog").fetchone()[0])

    with connect_knowledge(db_path=kdb, readonly=True) as kconn:
        paper_cnt = int(kconn.execute("SELECT COUNT(*) FROM quant_paper_catalog").fetchone()[0])

    audit = {
        "generated_at": utc_now_iso(),
        "universe_stocks": universe_cnt,
        "early_history_missing_label": EARLY_HISTORY_MISSING_LABEL,
        "quant_factor_catalog_count": cat_cnt,
        "quant_paper_catalog_count": paper_cnt,
        "datasets": datasets_audit,
    }

    if write_files:
        runs_dir = lake_root / "runs"
        runs_dir.mkdir(parents=True, exist_ok=True)
        json_path = runs_dir / "v3_commercial_coverage_audit.json"
        md_path = runs_dir / "v3_commercial_coverage_audit.md"
        json_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

        lines = [
            "# V3-A 商业数据源全市场覆盖率与真实历史起点审计表",
            "",
            f"- 生成时间：`{audit['generated_at']}`",
            f"- 全市场股票池：`{universe_cnt}` 股",
            f"- 量化因子目录（`quant_factor_catalog`）：`{cat_cnt}` 项",
            f"- 金工论文目录（`quant_paper_catalog`）：`{paper_cnt}` 篇",
            f"- 早年无商业源覆盖年份统一标注：`{EARLY_HISTORY_MISSING_LABEL}`",
            "",
            "| 数据表 | 口径 | 实盘行数 | 覆盖实体数 | 覆盖区间 | 真实起点年份 | 早年标注 |",
            "| :--- | :--- | ---: | ---: | :--- | ---: | :--- |",
        ]
        for ds in datasets_audit:
            span = f"{ds['min_date'] or '-'} ~ {ds['max_date'] or '-'}"
            lines.append(
                f"| `{ds['table']}` | {ds['scope']} | {ds['rows']:,} | {ds['distinct_entities']:,} "
                f"| {span} | {ds['authentic_floor_year']} | {EARLY_HISTORY_MISSING_LABEL} |"
            )
        md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        audit["audit_files"] = {"json": str(json_path), "md": str(md_path)}

    return audit


# ---------------------------------------------------------------------------
# Unified Orchestrators (Full Backfill & Daily 17:30 Incremental Hook)
# ---------------------------------------------------------------------------


def run_full_market_commercial_backfill(
    *,
    domains: Sequence[str] | None = None,
    symbols: Sequence[str] | None = None,
    start_date: str = "2010-01-01",
    end_date: str | None = None,
    harness_url: str | None = None,
    pat_token: str | None = None,
    db_path: Path = DB_PATH,
    knowledge_path: Path | None = None,
    lake_root: Path = LAKE_ROOT,
    mcp_call_fn: Callable[..., dict[str, Any]] | None = None,
    max_stocks: int | None = None,
    max_seconds_per_source: float | None = None,
    max_paper_queries: int = 80,
    max_factor_values: int = 30,
    resume: bool = True,
    export_parquet: bool = False,
    dry_run: bool = False,
    today: date | None = None,
) -> dict[str, Any]:
    """Run full-market resumable backfill across commercial sources + bond yield/ETF chain."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = min(end_date or ref_today.isoformat(), ref_today.isoformat())
    kdb = _resolve_knowledge_db_path(db_path, knowledge_path)

    active = (
        {d.strip().lower() for d in domains if d.strip()}
        if domains
        else {"mysql", "gsdatabase", "zhiqiu", "tinysoft", "bond"}
    )

    if dry_run:
        return {
            "status": "DRY_RUN",
            "dry_run": True,
            "domains": sorted(active),
            "start_date": start_date,
            "end_date": cutoff,
            "early_history_missing_label": EARLY_HISTORY_MISSING_LABEL,
        }

    needs_commercial = bool(active & {"mysql", "gsdatabase", "zhiqiu", "tinysoft"})
    readiness = (
        probe_rwb_commercial_readiness(
            harness_url=harness_url, pat_token=pat_token, mcp_call_fn=mcp_call_fn
        )
        if needs_commercial
        else {"authorized": True, "status": "READY", "keychain_bypass_forbidden": True}
    )

    if needs_commercial and not readiness.get("authorized"):
        return {
            "status": MANUAL_REQUIRED_STATUS,
            "keychain_bypass_forbidden": True,
            "readiness": readiness,
            "early_history_missing_label": EARLY_HISTORY_MISSING_LABEL,
            "elapsed_seconds": round(time.monotonic() - t0, 2),
        }

    ensure_databases(db_path=db_path, knowledge_path=kdb)
    url = str(readiness.get("harness_url") or "")
    token = (
        pat_token if pat_token is not None else (os.environ.get("RWB_HARNESS_PAT") or "")
    ).strip()
    caller = mcp_call_fn or _make_reusable_mcp_caller(timeout=45.0)

    run_id = f"v3_a2_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()
    results: dict[str, Any] = {}

    if "bond" in active:
        try:
            results["bond"] = sync_bond_and_yield_curve_pit(
                db_path=db_path,
                lake_root=lake_root,
                start_date=start_date,
                end_date=cutoff,
                today=ref_today,
            )
        except Exception as exc:  # noqa: BLE001
            results["bond"] = {"status": "failed", "error": f"{type(exc).__name__}:{exc}"}

    if "mysql" in active:
        results["mysql_papers"] = sync_huayuan_quant_papers(
            url=url,
            token=token,
            caller=caller,
            db_path=db_path,
            knowledge_path=kdb,
            lake_root=lake_root,
            resume=resume,
            max_queries=max_paper_queries,
            today=ref_today,
        )
        results["mysql_cne6"] = sync_huayuan_cne6_risk(
            url=url,
            token=token,
            caller=caller,
            db_path=db_path,
            lake_root=lake_root,
            start_date=max(start_date, "2015-01-01"),
            end_date=cutoff,
            resume=resume,
            today=ref_today,
        )
        results["mysql_factors"] = sync_huayuan_quant_factors(
            url=url,
            token=token,
            caller=caller,
            db_path=db_path,
            lake_root=lake_root,
            max_factors_for_values=max_factor_values,
            resume=resume,
            today=ref_today,
        )

    if "gsdatabase" in active:
        results["gsdatabase_rotation"] = sync_guosheng_rotation(
            url=url,
            token=token,
            caller=caller,
            db_path=db_path,
            lake_root=lake_root,
            start_date=max(start_date, "2016-01-01"),
            end_date=cutoff,
            resume=resume,
            max_seconds=max_seconds_per_source,
            today=ref_today,
        )

    if "zhiqiu" in active:
        results["zhiqiu"] = sync_zhiqiu_consensus_and_reports(
            url=url,
            token=token,
            caller=caller,
            db_path=db_path,
            lake_root=lake_root,
            symbols=symbols,
            max_stocks=max_stocks,
            resume=resume,
            max_seconds=max_seconds_per_source,
            today=ref_today,
        )

    if "tinysoft" in active:
        results["tinysoft_margin"] = sync_tinysoft_margin_full_market(
            url=url,
            token=token,
            caller=caller,
            db_path=db_path,
            lake_root=lake_root,
            symbols=symbols,
            start_date=max(start_date, "2010-03-31"),
            end_date=cutoff,
            max_stocks=max_stocks,
            max_seconds=max_seconds_per_source,
            resume=resume,
            today=ref_today,
        )

    audit = build_commercial_coverage_audit(
        db_path=db_path,
        knowledge_path=kdb,
        lake_root=lake_root,
        write_files=True,
        today=ref_today,
    )

    export_summary: dict[str, Any] | None = None
    if export_parquet:
        export_summary = export_lake_to_parquet_and_duckdb(
            db_path=db_path,
            knowledge_path=kdb,
            lake_root=lake_root,
        )

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        refresh_data_catalog_stats(
            conn,
            tables=[
                "cne6_risk_daily",
                "quant_factor_catalog",
                "quant_factor_values",
                "rotation_signals_daily",
                "consensus_pit",
                "flow_margin_pit",
                "bond_daily_raw",
                "doc_metadata_index",
                "macro_series_pit",
            ],
        )
        statuses = [str(v.get("status") or "") for v in results.values()]
        overall = (
            "succeeded"
            if statuses and all(s == "succeeded" for s in statuses)
            else (
                "partial"
                if any(s in ("succeeded", "partial", "QUIET_HOURS_DEFERRED") for s in statuses)
                else "failed"
            )
        )
        digest = json.dumps(results, ensure_ascii=False, sort_keys=True).encode("utf-8")
        register_raw_original(
            conn,
            dataset_key="commercial:v3_a2_full_market",
            source="datahub_commercial+akshare_bond",
            payload_bytes=digest,
            metadata={"run_id": run_id, "sha256": hashlib.sha256(digest).hexdigest()},
        )
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v3_a2_commercial_full_market",
            mode="backfill",
            status=overall,
            started_at=started_at,
            finished_at=utc_now_iso(),
            detail={"results": results, "audit_files": audit.get("audit_files")},
        )

    return {
        "run_id": run_id,
        "status": overall,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "results": results,
        "audit": audit,
        "export_summary": export_summary,
    }


def run_daily_commercial_and_bond_incremental(
    *,
    db_path: Path = DB_PATH,
    knowledge_path: Path | None = None,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 5,
    source_timeout_seconds: float = 120.0,
    harness_url: str | None = None,
    pat_token: str | None = None,
    mcp_call_fn: Callable[..., dict[str, Any]] | None = None,
    dry_run: bool = False,
    export_parquet: bool = True,
    today: date | None = None,
) -> dict[str, Any]:
    """V3-A.4: Daily 17:30 post-close L0 commercial + bond incremental sync with per-source isolation."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = ref_today.isoformat()
    win_start = (ref_today - timedelta(days=max(1, lookback_days))).isoformat()
    planned_sources = [
        "bond_yield_etf",
        "mysql_cne6",
        "gsdatabase_rotation",
        "zhiqiu_reports",
        "tinysoft_margin",
    ]

    if dry_run:
        return {
            "status": "DRY_RUN",
            "dry_run": True,
            "window": f"{win_start}..{cutoff}",
            "planned_sources": planned_sources,
            "per_source_timeout_seconds": float(source_timeout_seconds),
            "export_parquet": bool(export_parquet),
        }

    kdb = _resolve_knowledge_db_path(db_path, knowledge_path)
    ensure_databases(db_path=db_path, knowledge_path=kdb)
    source_outcomes: dict[str, dict[str, Any]] = {}

    # 1. Bond & Yield Curve (public AKShare) — isolated
    try:
        source_outcomes["bond_yield_etf"] = sync_bond_and_yield_curve_pit(
            db_path=db_path,
            lake_root=lake_root,
            start_date=win_start,
            end_date=cutoff,
            today=ref_today,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("daily_l0_source_failed source=bond_yield_etf err=%s", exc)
        source_outcomes["bond_yield_etf"] = {
            "status": "failed_isolated",
            "error": f"{type(exc).__name__}:{exc}",
        }

    # 2. Commercial DataHub probe (fail-closed if unconfigured, never blocks bond or export)
    readiness = probe_rwb_commercial_readiness(
        harness_url=harness_url, pat_token=pat_token, mcp_call_fn=mcp_call_fn
    )
    if not readiness.get("authorized"):
        for src in ("mysql_cne6", "gsdatabase_rotation", "zhiqiu_reports", "tinysoft_margin"):
            source_outcomes[src] = {
                "status": MANUAL_REQUIRED_STATUS,
                "reason": readiness.get("reason"),
                "keychain_bypass_forbidden": True,
            }
    else:
        url = str(readiness["harness_url"])
        token = (
            pat_token if pat_token is not None else (os.environ.get("RWB_HARNESS_PAT") or "")
        ).strip()
        caller = mcp_call_fn or _make_reusable_mcp_caller(
            timeout=min(30.0, float(source_timeout_seconds))
        )
        per_src_budget = max(5.0, float(source_timeout_seconds))

        for src_name, fn in (
            (
                "mysql_cne6",
                lambda: sync_huayuan_cne6_risk(
                    url=url,
                    token=token,
                    caller=caller,
                    db_path=db_path,
                    lake_root=lake_root,
                    start_date=win_start,
                    end_date=cutoff,
                    max_windows=2,
                    today=ref_today,
                ),
            ),
            (
                "gsdatabase_rotation",
                lambda: sync_guosheng_rotation(
                    url=url,
                    token=token,
                    caller=caller,
                    db_path=db_path,
                    lake_root=lake_root,
                    start_date=win_start,
                    end_date=cutoff,
                    max_pages_per_chunk=5,
                    today=ref_today,
                ),
            ),
            (
                "zhiqiu_reports",
                lambda: sync_zhiqiu_consensus_and_reports(
                    url=url,
                    token=token,
                    caller=caller,
                    db_path=db_path,
                    lake_root=lake_root,
                    max_stocks=200,
                    max_seconds=per_src_budget,
                    today=ref_today,
                ),
            ),
            (
                "tinysoft_margin",
                lambda: sync_tinysoft_margin_full_market(
                    url=url,
                    token=token,
                    caller=caller,
                    db_path=db_path,
                    lake_root=lake_root,
                    start_date=win_start,
                    end_date=cutoff,
                    max_stocks=200,
                    max_windows_per_stock=1,
                    max_seconds=per_src_budget,
                    today=ref_today,
                ),
            ),
        ):
            try:
                source_outcomes[src_name] = fn()
            except Exception as exc:  # noqa: BLE001
                log.warning("daily_l0_source_failed source=%s err=%s", src_name, exc)
                source_outcomes[src_name] = {
                    "status": "failed_isolated",
                    "error": f"{type(exc).__name__}:{exc}",
                }

        # Auto-resolve historical open commercial sync_gaps for sources that succeeded
        gap_map = {
            "mysql_cne6": ("commercial:barra_cne6_risk_daily",),
            "gsdatabase_rotation": ("commercial:guosheng_rotation_signals",),
            "zhiqiu_reports": (
                "commercial:zhiqiu_consensus",
                "commercial:analyst_consensus_pit",
                "commercial:commercial_industry_hf_spot",
            ),
            "tinysoft_margin": ("commercial:stock_margin_and_capital_events",),
        }
        resolved_keys: list[str] = []
        for src_name, ds_keys in gap_map.items():
            out = source_outcomes.get(src_name) or {}
            if out.get("status") in ("succeeded", "partial", "up_to_date"):
                resolved_keys.extend(ds_keys)
        if resolved_keys:
            now_iso = utc_now_iso()
            with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
                placeholders = ",".join("?" for _ in resolved_keys)
                conn.execute(
                    f"""
                    UPDATE sync_gaps
                    SET state = 'resolved', resolved_at = ?
                    WHERE state = 'open' AND dataset_key IN ({placeholders})
                    """,
                    (now_iso, *resolved_keys),
                )
                conn.commit()

    # 3. Atomic Parquet / DuckDB export — always attempted even if one commercial source failed
    export_res: dict[str, Any]
    if export_parquet:
        try:
            exported = export_lake_to_parquet_and_duckdb(
                db_path=db_path,
                knowledge_path=kdb,
                lake_root=lake_root,
                tables=[
                    "bond_daily_raw",
                    "macro_series_pit",
                    "cne6_risk_daily",
                    "rotation_signals_daily",
                    "consensus_pit",
                    "flow_margin_pit",
                    "doc_metadata_index",
                ],
            )
            export_res = {"status": "succeeded", "tables": len(exported)}
        except Exception as exc:  # noqa: BLE001
            log.warning("daily_l0_export_failed err=%s", exc)
            export_res = {"status": "failed_isolated", "error": f"{type(exc).__name__}:{exc}"}
    else:
        export_res = {"status": "skipped"}

    ok_count = sum(
        1 for v in source_outcomes.values() if v.get("status") in ("succeeded", "partial")
    )
    overall = (
        "OK" if ok_count == len(source_outcomes) else ("PARTIAL" if ok_count > 0 else "DEGRADED")
    )
    return {
        "status": overall,
        "window": f"{win_start}..{cutoff}",
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "sources": source_outcomes,
        "parquet_duckdb_export": export_res,
    }


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("backfill", "incremental"), default="backfill")
    parser.add_argument("--domains", type=str, default="mysql,gsdatabase,zhiqiu,tinysoft,bond")
    parser.add_argument("--symbols", type=str, default="")
    parser.add_argument("--start-date", type=str, default="2010-01-01")
    parser.add_argument("--end-date", type=str, default=None)
    parser.add_argument("--max-stocks", type=int, default=None)
    parser.add_argument("--max-seconds-per-source", type=float, default=None)
    parser.add_argument("--max-paper-queries", type=int, default=80)
    parser.add_argument("--max-factor-values", type=int, default=30)
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--export", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--audit-only", action="store_true")
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.audit_only:
        res: dict[str, Any] = build_commercial_coverage_audit(write_files=True)
    elif args.mode == "incremental":
        res = run_daily_commercial_and_bond_incremental(
            dry_run=args.dry_run,
            export_parquet=args.export,
        )
    else:
        doms = [d.strip() for d in args.domains.split(",") if d.strip()]
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()] or None
        res = run_full_market_commercial_backfill(
            domains=doms,
            symbols=syms,
            start_date=args.start_date,
            end_date=args.end_date,
            max_stocks=args.max_stocks,
            max_seconds_per_source=args.max_seconds_per_source,
            max_paper_queries=args.max_paper_queries,
            max_factor_values=args.max_factor_values,
            resume=not args.no_resume,
            export_parquet=args.export,
            dry_run=args.dry_run,
        )
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("status") != MANUAL_REQUIRED_STATUS else 2


if __name__ == "__main__":
    raise SystemExit(main())
