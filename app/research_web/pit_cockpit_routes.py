"""Read/write API routes for the Research Workbench PIT Alpha Cockpit (`#/market?view=cockpit`).

Pure-stdlib SQLite (`mode=ro` for reads, POSIX `fcntl.flock` + WorkDisk APFS UUID guard for writes).
Zero top-level or runtime imports from `research_engine` so Clean Web Wheel installs remain isolated.
Query and ETF backtest computation engines live in `pit_cockpit_queries.py` and
`pit_cockpit_backtest.py`, with all helpers re-exported here for backward compatibility.
"""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # pragma: no cover - native Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

import errno
import json
import os
import plistlib
import sqlite3
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

import fastapi
from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.observability import get_logger

from .datahub import pit_facade
from .pit_cockpit_backtest import (
    _CANONICAL_REGIMES,
    _DEFAULT_REGIME_ASSETS,
    _DEFAULT_REGIME_WEIGHT_MATRICES,
    _ETF_CATEGORY_OVERRIDES,
    _ETF_GS_MAPPING_RULES,
    _ETF_KNOWN_UNADJUSTED_SPLITS,
    _ETF_MONEY_MARKET_OFF_PRICE,
    _ETF_STRESS_WINDOWS,
    _ETF_UNIVERSE_PRESETS,
    _REGIME_BUCKETS,
    _REGIME_LABEL_NORMALIZE,
    _REGIME_LABELS_ZH,
    _STATIC_COMPARISON_BASELINES,
    _bucket_weights_to_symbol_vector,
    _build_benchmark_nav,
    _build_etf_tr_series,
    _classify_etf_category,
    _compute_nav_core_stats,
    _compute_series_drawdown_core,
    _downsample_curve,
    _etf_universe_warnings,
    _normalize_etf_symbol,
    _normalize_regime_label,
    _simulate_portfolio,
    _simulate_regime_dynamic_portfolio,
    execute_pit_cockpit_etf_backtest,
    query_pit_cockpit_etf_universe,
)
from .pit_cockpit_queries import (
    _ALERT_SEVERITY_RANK,
    _ALERT_SEVERITY_TAG,
    _CNE6_CORE_STYLES,
    _DEFENSIVE_SHIELD_KEYWORDS,
    _MACRO_PULSE_SPECS,
    _REGIME_TO_LEGACY,
    _SW1_TO_CITIC_NAME,
    _build_alerts_markdown,
    _compound_return_pct,
    _compute_decay_light,
    _compute_industry_quadrant,
    _compute_pattern_status,
    _compute_portfolio_summary,
    _derive_asset_allocation,
    _empty_portfolio_summary,
    _evaluate_journal_entries,
    _extract_regime_win_rate,
    _fmt_num,
    _lookup_entry_context,
    _normalize_symbol,
    _num_sort_key,
    _read_cne6_style_pulse,
    _read_macro_pit_pulse,
    _read_target_equity_budget_pct,
    _resolve_stock_sw1_industry,
    _round_float,
    _safe_json_dict,
    _safe_json_loads,
    _table_columns,
    _table_exists,
    _to_float,
    _validate_iso_date,
    query_pit_cockpit_factors,
    query_pit_cockpit_industries,
    query_pit_cockpit_overview,
    query_pit_cockpit_patterns,
    query_pit_cockpit_veto_check,
    query_pit_cockpit_vetoes,
)

# Backward-compatible attribute alias for tests patching `pit_cockpit_routes.pit_lake`.
pit_lake = pit_facade

log = get_logger(__name__)

router = APIRouter(prefix="/api/research/pit-cockpit", tags=["pit-cockpit"])

EXPECTED_WORKDISK_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
WORKDISK_MOUNT = "/Volumes/WorkDisk"
WORKDISK_DEFAULT_ROOT = pit_lake.DEFAULT_ROOT
WORKDISK_WIKI_DEFAULT_ROOT = Path("/Volumes/WorkDisk/Data/RWB/research-wiki")

_VALID_ACTIONS = {"buy", "sell", "hold", "skip"}


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def resolve_lake_root() -> Path:
    """Resolve the PIT research lake root directory without importing `research_engine`."""
    try:
        return pit_lake.select_root()
    except pit_lake.LakeDenied as exc:
        log.warning("pit_cockpit_lake_denied")
        raise HTTPException(status_code=403, detail="pit_lake_forbidden") from exc


def resolve_lake_db_path() -> tuple[Path, Path]:
    """Return `(lake_root, sqlite_db_path)`."""
    root = resolve_lake_root()
    return root, root / "lake" / "research.sqlite3"


def resolve_wiki_root(lake_root: Path | None = None) -> Path:
    """Resolve the PIT research-wiki root directory (`00-intake/chart_specs/`)."""
    override = os.environ.get("RWB_RESEARCH_WIKI_ROOT", "").strip()
    if override:
        return Path(override)
    if lake_root is not None:
        if (lake_root / "00-intake" / "chart_specs").is_dir():
            return lake_root
        sibling = lake_root.parent / "research-wiki"
        if sibling.is_dir():
            return sibling
    return WORKDISK_WIKI_DEFAULT_ROOT


def _verify_workdisk_identity_if_needed(target: Path) -> None:
    """Verify APFS VolumeUUID whenever writing under `/Volumes/WorkDisk`."""
    try:
        resolved = target.resolve()
    except OSError:
        resolved = target
    target_str = str(resolved)
    raw_str = str(target)
    if not (target_str.startswith(WORKDISK_MOUNT) or raw_str.startswith(WORKDISK_MOUNT)):
        return
    if not Path(WORKDISK_MOUNT).exists():
        raise HTTPException(
            status_code=503,
            detail="workdisk_unmounted",
        )
    try:
        proc = subprocess.run(
            ["diskutil", "info", "-plist", WORKDISK_MOUNT],
            capture_output=True,
            timeout=5,
            check=True,
        )
        info = plistlib.loads(proc.stdout)
        vol_uuid = str(info.get("VolumeUUID") or "").strip().upper()
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException, ValueError) as exc:
        log.warning("pit_cockpit_workdisk_probe_failed error_type=%s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="workdisk_identity_unverified") from exc

    if vol_uuid != EXPECTED_WORKDISK_UUID:
        log.error(
            "pit_cockpit_workdisk_uuid_mismatch got=%s expected=%s",
            vol_uuid,
            EXPECTED_WORKDISK_UUID,
        )
        raise HTTPException(status_code=503, detail="workdisk_identity_mismatch")


@contextmanager
def _lake_write_lock(lake_root: Path, db_path: Path) -> Iterator[None]:
    """Acquire non-blocking/timed POSIX exclusive lock matching `lake_store.lake_write_lock`."""
    _verify_workdisk_identity_if_needed(db_path)
    lock_dir = lake_root if lake_root.is_dir() else db_path.parent
    lock_path = lock_dir / ".lake.lock"
    try:
        pit_lake.check_private_path(lock_path)
    except pit_lake.LakeDenied as exc:
        raise HTTPException(status_code=403, detail="pit_lake_forbidden") from exc
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.is_symlink():
        raise HTTPException(status_code=403, detail="pit_lake_forbidden")
    open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(lock_path), open_flags, 0o600)
    except OSError as exc:
        raise HTTPException(status_code=403, detail="pit_lake_forbidden") from exc
    locked = False
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
            locked = True
        elif msvcrt is not None:
            deadline = time.monotonic() + 30.0
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    locked = True
                    if os.fstat(fd).st_size == 0:
                        os.write(fd, b"0")
                    break
                except OSError as exc:
                    if exc.errno == errno.EBADF:
                        raise HTTPException(
                            status_code=503,
                            detail="lake_lock_unavailable",
                        ) from exc
                    if time.monotonic() >= deadline:
                        raise HTTPException(
                            status_code=503,
                            detail="lake_lock_timeout",
                        ) from None
                    time.sleep(0.02)
        else:
            raise HTTPException(status_code=503, detail="lake_lock_unavailable")
        yield
    finally:
        try:
            if locked:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                elif msvcrt is not None:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)


def _open_ro(db_path: Path) -> sqlite3.Connection:
    return pit_lake.open_readonly(db_path)


def _open_rw(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def _require_user_action(x_research_user_action: str | None) -> None:
    if (x_research_user_action or "").strip() != "?1":
        raise HTTPException(status_code=403, detail="explicit_user_action_required")


def _read_intake_summary(lake_root: Path) -> dict[str, Any]:
    if pit_lake.private_home() is not None:
        # The operator's wiki and pipeline receipts are outside the tenant DB grant.
        return {
            "receipt_available": False,
            "as_of_date": None,
            "status": "not_found",
            "chart_specs_count": 0,
        }
    chart_specs_dir = resolve_wiki_root(lake_root) / "00-intake" / "chart_specs"
    receipt_candidates: list[Path] = [
        lake_root / "runs" / "latest_pipeline_receipt.json",
        lake_root / "latest_pipeline_receipt.json",
        lake_root / "00-intake" / "latest_pipeline_receipt.json",
    ]
    runs_dir = lake_root / "runs"
    if runs_dir.is_dir():
        extra = sorted(
            (p for p in runs_dir.glob("*receipt*.json") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for p in extra:
            if p not in receipt_candidates:
                receipt_candidates.append(p)
    chart_specs_count = 0
    if chart_specs_dir.is_dir():
        chart_specs_count = sum(1 for p in chart_specs_dir.iterdir() if p.suffix.lower() == ".json")

    receipt: dict[str, Any] = {}
    for candidate in receipt_candidates:
        if candidate.is_file():
            try:
                parsed = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    receipt = parsed
                    break
            except (OSError, ValueError):
                continue

    return {
        "receipt_available": bool(receipt),
        "as_of_date": receipt.get("as_of_date") or receipt.get("trade_date"),
        "status": receipt.get("status") or ("ready" if receipt else "not_found"),
        "chart_specs_count": chart_specs_count,
    }


@router.get("/overview")
async def get_pit_cockpit_overview(
    profile: Literal["aggressive", "balanced"] = Query(
        "aggressive",
        description="Risk allocation profile for the cockpit overview ('aggressive' or 'balanced').",
    ),
) -> dict[str, Any]:
    """Return market regime soil, weekly allocation brief, decay lights, Kill-Switch ablation, and veto summary."""
    lake_root, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "profile": profile,
        }
    return query_pit_cockpit_overview(
        db_path,
        open_ro=_open_ro,
        profile=profile,
        generated_at=_utc_now_iso(),
        intake_summary=_read_intake_summary(lake_root),
    )


@router.get("/patterns")
async def get_pit_cockpit_patterns(
    status: Literal["GREEN", "YELLOW", "RED"] | None = Query(
        None,
        description="Optional stability status filter for pattern probability cards ('GREEN', 'YELLOW', or 'RED').",
    ),
    q: str | None = Query(
        None,
        description="Optional case-insensitive substring filter on pattern ID, pattern name, or category.",
    ),
) -> dict[str, Any]:
    """Return PIT pattern probability cards with dynamic conditional win rates for the current market regime."""
    _, db_path = resolve_lake_db_path()
    empty_summary = {"total": 0, "green": 0, "yellow": 0, "red": 0}
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "current_regime_label": None,
            "summary": empty_summary,
            "total": 0,
            "patterns": [],
        }
    return query_pit_cockpit_patterns(
        db_path,
        open_ro=_open_ro,
        status=status,
        q=q,
        empty_summary=empty_summary,
    )


@router.get("/factors")
async def get_pit_cockpit_factors(
    category: str | None = Query(None, description="Optional quant factor category filter."),
    audit_status: str | None = Query(
        None,
        description="Optional quant audit status filter (e.g. 'passed', 'pending', 'failed_replication').",
    ),
    q: str | None = Query(
        None,
        description="Optional case-insensitive substring filter on factor ID, name, or formula description.",
    ),
    sort_by: Literal["oos_icir", "oos_ic", "oos_rank_ic", "oos_cagr", "factor_id"] = Query(
        "oos_icir",
        description="Sort field for quant factor shelf results.",
    ),
    limit: int = Query(50, ge=1, le=500, description="Maximum number of factor rows to return."),
) -> dict[str, Any]:
    """Return PIT quant factor shelf metrics with audit badges and filtering."""
    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "factors": [],
            "categories": [],
            "total": 0,
        }
    return query_pit_cockpit_factors(
        db_path,
        open_ro=_open_ro,
        category=category,
        audit_status=audit_status,
        q=q,
        sort_by=sort_by,
        limit=limit,
    )


@router.get("/industries")
async def get_pit_cockpit_industries(
    sort_by: Literal[
        "ret_20d",
        "ret_5d",
        "ret_60d",
        "max_dd_60d",
        "name",
        "odds_score",
        "trend_score",
        "crowding_score",
    ] = Query(
        "ret_20d",
        description="Sort field for Shenwan Level-1 industry cycle matrix.",
    ),
    limit: int = Query(
        31, ge=1, le=100, description="Maximum number of SW1 industry rows to return."
    ),
) -> dict[str, Any]:
    """Return Shenwan Level-1 (SW1) 31-industry return & drawdown cycle matrix, 3D rotation signals, divergences, and PIT alt-series."""
    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "industries": [],
            "divergences": [],
            "alt_series": [],
            "total": 0,
        }
    return query_pit_cockpit_industries(
        db_path,
        open_ro=_open_ro,
        sort_by=sort_by,
        limit=limit,
    )


@router.get("/vetoes")
async def get_pit_cockpit_vetoes(
    q: str | None = Query(
        None,
        description="Optional case-insensitive substring filter on symbol or security name.",
    ),
    reason: str | None = Query(
        None,
        description="Optional hard-veto redline reason filter.",
    ),
    limit: int = Query(
        50, ge=1, le=200, description="Maximum number of vetoed securities to return per page."
    ),
    offset: int = Query(0, ge=0, description="Zero-based pagination offset for vetoed securities."),
) -> dict[str, Any]:
    """Return full latest-date hard-veto radar with search, reason counts, pagination, and open journal overlap."""
    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "trade_date": None,
            "total": 0,
            "all_vetoed_count": 0,
            "limit": limit,
            "offset": offset,
            "reason_counts": {},
            "journal_overlap_symbols": [],
            "items": [],
        }
    return query_pit_cockpit_vetoes(
        db_path,
        open_ro=_open_ro,
        q=q,
        reason=reason,
        limit=limit,
        offset=offset,
    )


@router.get("/veto-check")
async def check_pit_cockpit_veto(
    symbol: str = Query(
        ...,
        min_length=2,
        max_length=20,
        description="Security symbol to verify against PIT hard-veto flags and latest price (6-digit code or canonical symbol).",
    ),
) -> dict[str, Any]:
    """Check single-symbol hard-veto status, latest close, and SW1 industry for pre-trade gating."""
    try:
        sym = _normalize_symbol(symbol, strict=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="invalid_symbol") from exc

    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "symbol": sym,
            "name": sym,
            "is_vetoed": False,
            "veto_reasons": [],
            "veto_trade_date": None,
            "latest_close": None,
            "latest_trade_date": None,
            "sw1_industry": None,
        }
    return query_pit_cockpit_veto_check(
        db_path,
        open_ro=_open_ro,
        sym=sym,
    )


@router.get("/journal")
async def list_pit_cockpit_journal(
    request: fastapi.Request,
    symbol: str | None = Query(
        None, description="Optional security symbol filter (6-digit code or canonical symbol)."
    ),
    limit: int = Query(
        50, ge=1, le=200, description="Maximum number of journal entries to return."
    ),
) -> dict[str, Any]:
    """Return personal trade decision & intraday stop-loss journal entries plus post-mortem KPIs and portfolio risk summary."""
    _, db_path = resolve_lake_db_path()
    empty_stats = {
        "total_decisions": 0,
        "open_count": 0,
        "closed_count": 0,
        "avg_slippage_bps": None,
        "logic_accuracy_pct": None,
        "avg_closed_pnl_pct": None,
        "discipline_violation_count": 0,
        "veto_violation_count": 0,
        "framework_red_violation_count": 0,
    }
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "entries": [],
            "stats": empty_stats,
            "portfolio_summary": _empty_portfolio_summary(),
        }

    target_equity_budget_pct: float | None = None
    latest_vetoed_symbols: set[str] = set()
    try:
        with _open_ro(db_path) as conn:
            target_equity_budget_pct = _read_target_equity_budget_pct(conn)
            if _table_exists(conn, "veto_flags_daily"):
                dt_row = conn.execute(
                    "SELECT MAX(trade_date) AS dt FROM veto_flags_daily"
                ).fetchone()
                latest_vdt = str(dt_row["dt"]) if dt_row and dt_row["dt"] else None
                if latest_vdt:
                    v_rows = conn.execute(
                        "SELECT symbol FROM veto_flags_daily WHERE trade_date = ? AND is_vetoed = 1",
                        (latest_vdt,),
                    ).fetchall()
                    latest_vetoed_symbols = {str(r["symbol"]) for r in v_rows}

            if not _table_exists(conn, "trade_decision_journal"):
                empty_summary = _empty_portfolio_summary()
                empty_summary["target_equity_budget_pct"] = target_equity_budget_pct
                if target_equity_budget_pct is not None:
                    empty_summary["budget_gap_pct"] = round(0.0 - target_equity_budget_pct, 2)
                return {
                    "available": True,
                    "entries": [],
                    "stats": empty_stats,
                    "portfolio_summary": empty_summary,
                }
            clauses = ["1=1"]
            params: list[Any] = []
            if symbol and symbol.strip():
                clauses.append("symbol = ?")
                params.append(_normalize_symbol(symbol))
            rows = conn.execute(
                f"""
                SELECT entry_id, symbol, action, trade_date, framework_id,
                       stop_loss_price, snapshot_7d_json, notes, created_at
                FROM trade_decision_journal
                WHERE {' AND '.join(clauses)}
                ORDER BY trade_date DESC, created_at DESC
                LIMIT ?
                """,
                [*params, limit],
            ).fetchall()
            entries, stats = _evaluate_journal_entries(conn, rows)
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_journal_list_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "entries": [],
            "stats": empty_stats,
            "portfolio_summary": _empty_portfolio_summary(),
        }

    logic_svc = getattr(getattr(request.app.state, "research", None), "logic", None)
    if logic_svc is not None and callable(getattr(logic_svc, "enrich_cockpit_journal", None)):
        entries = logic_svc.enrich_cockpit_journal(entries)

    portfolio_summary = _compute_portfolio_summary(
        entries,
        target_equity_budget_pct=target_equity_budget_pct,
        latest_vetoed_symbols=latest_vetoed_symbols,
    )

    return {
        "available": True,
        "entries": entries,
        "stats": stats,
        "portfolio_summary": portfolio_summary,
    }


class CreateJournalEntryRequest(BaseModel):
    """Strict payload for recording a new position / trade decision in the PIT journal."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(..., min_length=2, max_length=20)
    action: Literal["buy", "sell", "hold", "skip"] = "buy"
    trade_date: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    planned_price: float | None = Field(default=None, gt=0.0)
    fill_price: float | None = Field(default=None, gt=0.0)
    stop_loss_price: float | None = Field(default=None, gt=0.0)
    target_price: float | None = Field(default=None, gt=0.0)
    position_size_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    framework_id: str | None = Field(default=None, max_length=64)
    notes: str = Field(default="", max_length=2000)

    @field_validator("symbol")
    @classmethod
    def _check_symbol(cls, value: str) -> str:
        return _normalize_symbol(value, strict=True)

    @field_validator("trade_date")
    @classmethod
    def _check_trade_date(cls, value: str) -> str:
        return _validate_iso_date(value)


class UpdateJournalEntryRequest(BaseModel):
    """Strict payload for adjusting stop-loss, closing a trade, or recording post-mortem lessons."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["buy", "sell", "hold", "skip"] | None = None
    fill_price: float | None = Field(default=None, gt=0.0)
    stop_loss_price: float | None = Field(default=None, gt=0.0)
    target_price: float | None = Field(default=None, gt=0.0)
    position_size_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    status: Literal["OPEN", "CLOSED"] | None = None
    exit_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    exit_price: float | None = Field(default=None, gt=0.0)
    notes: str | None = Field(default=None, max_length=2000)
    lesson_learned: str | None = Field(default=None, max_length=2000)

    @field_validator("exit_date")
    @classmethod
    def _check_exit_date(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_iso_date(value)


@router.post("/journal", status_code=201)
async def create_pit_cockpit_journal_entry(
    payload: CreateJournalEntryRequest,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Explicit user action confirmation header ('?1') required for state-changing cockpit writes.",
    ),
) -> dict[str, Any]:
    """Create a trade decision / stop-loss journal entry under POSIX flock and explicit user action."""
    _require_user_action(x_research_user_action)
    lake_root, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        raise HTTPException(status_code=503, detail="pit_lake_not_found")

    sym = _normalize_symbol(payload.symbol)
    entry_id = f"tdj_{payload.trade_date.replace('-', '')}_{uuid.uuid4().hex[:8]}"
    now = _utc_now_iso()

    with _lake_write_lock(lake_root, db_path), _open_rw(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trade_decision_journal (
                entry_id TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                action TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                framework_id TEXT,
                stop_loss_price REAL,
                snapshot_7d_json TEXT,
                notes TEXT,
                created_at TEXT NOT NULL
            )
            """)
        ctx = _lookup_entry_context(conn, sym, payload.framework_id, payload.trade_date)
        envelope = {
            "seven_dim_snapshot": ctx["seven_dim_snapshot"],
            "wiki_era_id": ctx["wiki_era_id"],
            "planned_price": payload.planned_price,
            "fill_price": payload.fill_price,
            "target_price": payload.target_price,
            "position_size_pct": payload.position_size_pct,
            "status": "OPEN",
            "framework_status_at_entry": ctx["framework_status_at_entry"],
            "veto_triggered_at_entry": ctx["veto_triggered_at_entry"],
            "veto_reasons": ctx["veto_reasons"],
        }
        conn.execute(
            """
            INSERT INTO trade_decision_journal (
                entry_id, symbol, action, trade_date, framework_id,
                stop_loss_price, snapshot_7d_json, notes, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry_id,
                sym,
                payload.action,
                payload.trade_date,
                payload.framework_id,
                payload.stop_loss_price,
                json.dumps(envelope, ensure_ascii=False),
                payload.notes,
                now,
            ),
        )
        conn.commit()
        row = conn.execute(
            """
            SELECT entry_id, symbol, action, trade_date, framework_id,
                   stop_loss_price, snapshot_7d_json, notes, created_at
            FROM trade_decision_journal
            WHERE entry_id = ?
            """,
            (entry_id,),
        ).fetchone()
        entries, _ = _evaluate_journal_entries(conn, [row] if row else [])

    log.info(
        "pit_cockpit_journal_created entry_id=%s symbol=%s action=%s", entry_id, sym, payload.action
    )
    return {
        "created": True,
        "entry": entries[0] if entries else {"entry_id": entry_id, "symbol": sym},
    }


@router.patch("/journal/{entry_id}")
async def update_pit_cockpit_journal_entry(
    payload: UpdateJournalEntryRequest,
    entry_id: str = fastapi.Path(
        ..., min_length=1, max_length=64, description="Target trade decision journal entry ID."
    ),
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Explicit user action confirmation header ('?1') required for state-changing cockpit writes.",
    ),
) -> dict[str, Any]:
    """Update stop-loss, target price, close status, or post-mortem lesson on an existing journal entry."""
    _require_user_action(x_research_user_action)
    lake_root, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        raise HTTPException(status_code=503, detail="pit_lake_not_found")

    with _lake_write_lock(lake_root, db_path), _open_rw(db_path) as conn:
        if not _table_exists(conn, "trade_decision_journal"):
            raise HTTPException(status_code=404, detail="journal_entry_not_found")
        existing = conn.execute(
            """
            SELECT entry_id, symbol, action, trade_date, framework_id,
                   stop_loss_price, snapshot_7d_json, notes, created_at
            FROM trade_decision_journal
            WHERE entry_id = ?
            """,
            (entry_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="journal_entry_not_found")

        env = _safe_json_dict(existing["snapshot_7d_json"])

        action = payload.action if payload.action is not None else str(existing["action"])
        stop_loss = (
            payload.stop_loss_price
            if payload.stop_loss_price is not None
            else existing["stop_loss_price"]
        )
        notes = payload.notes if payload.notes is not None else existing["notes"]

        if payload.fill_price is not None:
            env["fill_price"] = payload.fill_price
        if payload.target_price is not None:
            env["target_price"] = payload.target_price
        if payload.position_size_pct is not None:
            env["position_size_pct"] = payload.position_size_pct
        if payload.exit_date is not None:
            env["exit_date"] = payload.exit_date
        if payload.exit_price is not None:
            env["exit_price"] = payload.exit_price
            if payload.status != "OPEN":
                env["status"] = "CLOSED"
        if payload.status is not None:
            env["status"] = payload.status
            if payload.status == "OPEN":
                env.pop("exit_price", None)
                env.pop("exit_date", None)
                env.pop("realized_pnl_pct", None)
        if payload.lesson_learned is not None:
            env["lesson_learned"] = payload.lesson_learned

        fill_px = env.get("fill_price") or env.get("planned_price")
        if env.get("exit_price") is not None and fill_px is not None and float(fill_px) > 0:
            mult = 1.0 if str(action).lower() == "buy" else -1.0
            env["realized_pnl_pct"] = round(
                ((float(env["exit_price"]) / float(fill_px)) - 1.0) * 100.0 * mult,
                2,
            )

        conn.execute(
            """
            UPDATE trade_decision_journal
            SET action = ?, stop_loss_price = ?, snapshot_7d_json = ?, notes = ?
            WHERE entry_id = ?
            """,
            (action, stop_loss, json.dumps(env, ensure_ascii=False), notes, entry_id),
        )
        conn.commit()
        updated = conn.execute(
            """
            SELECT entry_id, symbol, action, trade_date, framework_id,
                   stop_loss_price, snapshot_7d_json, notes, created_at
            FROM trade_decision_journal
            WHERE entry_id = ?
            """,
            (entry_id,),
        ).fetchone()
        entries, _ = _evaluate_journal_entries(conn, [updated] if updated else [])

    log.info("pit_cockpit_journal_updated entry_id=%s status=%s", entry_id, env.get("status"))
    return {"updated": True, "entry": entries[0] if entries else {"entry_id": entry_id}}


@router.delete("/journal/{entry_id}")
async def delete_pit_cockpit_journal_entry(
    entry_id: str = fastapi.Path(
        ...,
        min_length=1,
        max_length=64,
        description="Target trade decision journal entry ID to delete.",
    ),
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Explicit user action confirmation header ('?1') required for state-changing cockpit writes.",
    ),
) -> dict[str, Any]:
    """Delete a journal entry under POSIX flock and explicit user action."""
    _require_user_action(x_research_user_action)
    lake_root, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        raise HTTPException(status_code=503, detail="pit_lake_not_found")

    with _lake_write_lock(lake_root, db_path), _open_rw(db_path) as conn:
        if not _table_exists(conn, "trade_decision_journal"):
            raise HTTPException(status_code=404, detail="journal_entry_not_found")
        cur = conn.execute("DELETE FROM trade_decision_journal WHERE entry_id = ?", (entry_id,))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="journal_entry_not_found")

    log.info("pit_cockpit_journal_deleted entry_id=%s", entry_id)
    return {"deleted": True, "entry_id": entry_id}


@router.get("/etf-universe")
async def get_pit_cockpit_etf_universe(
    q: str | None = Query(
        None,
        description="Optional case-insensitive substring filter on ETF symbol or name.",
    ),
    category: str | None = Query(
        None,
        description="Optional ETF category filter (all, core, dividend, bond, cash, gold, commodity, sector, overseas).",
    ),
    limit: int = Query(
        200, ge=1, le=500, description="Maximum number of ETF universe items to return."
    ),
) -> dict[str, Any]:
    """Return in-lake ETF universe (plus virtual CASH_CN), presets, and GS multi-asset mapping rules."""
    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "as_of_date": None,
            "total": 0,
            "items": [],
            "presets": _ETF_UNIVERSE_PRESETS,
            "gs_mapping_rules": _ETF_GS_MAPPING_RULES,
        }
    return query_pit_cockpit_etf_universe(
        db_path,
        open_ro=_open_ro,
        q=q,
        category=category,
        limit=limit,
    )


class EtfHoldingInput(BaseModel):
    """Single ETF (or virtual CASH_CN) allocation leg for portfolio simulation."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(..., min_length=2, max_length=20)
    weight_pct: float = Field(..., gt=0.0, le=100.0)

    @field_validator("symbol")
    @classmethod
    def _check_etf_symbol(cls, value: str) -> str:
        return _normalize_etf_symbol(value)


class EtfBacktestRequest(BaseModel):
    """Strict read-only request payload for static or regime-dynamic PIT ETF portfolio backtest."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["static", "regime_dynamic"] = Field(
        default="static",
        description="Simulation mode: 'static' (fixed weights) or 'regime_dynamic' (causal 5-state PIT market regime switching).",
    )
    holdings: list[EtfHoldingInput] | None = Field(
        default=None,
        description="Static portfolio legs (required with 2..8 items when mode='static'; optional when mode='regime_dynamic').",
    )
    regime_profile: Literal["aggressive", "balanced"] = Field(
        default="aggressive",
        description="Default 5-state regime allocation matrix profile when mode='regime_dynamic'.",
    )
    regime_assets: dict[str, str] | None = Field(
        default=None,
        description="4-bucket asset mapping (equity, bond, gold, cash) used when mode='regime_dynamic'.",
    )
    regime_weights_override: dict[str, dict[str, float]] | None = Field(
        default=None,
        description="Optional per-regime bucket weight overrides (each regime row summing to 100%) when mode='regime_dynamic'.",
    )
    start_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Optional ISO start date (YYYY-MM-DD) overriding lookback.",
    )
    end_date: str | None = Field(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Optional ISO end date (YYYY-MM-DD).",
    )
    lookback: Literal["1Y", "3Y", "5Y", "MAX"] = Field(
        default="5Y",
        description="Lookback horizon when start_date is omitted ('1Y', '3Y', '5Y', or 'MAX').",
    )
    rebalance_freq: Literal["monthly", "quarterly", "none"] = Field(
        default="quarterly",
        description="Periodic rebalancing schedule ('monthly', 'quarterly', or 'none').",
    )
    benchmark: Literal["000300.SH", "000905.SH", "000852.SH", "399006.SZ", "60_40_CN"] = Field(
        default="000300.SH",
        description="Comparison benchmark index or synthetic 60/40 CN portfolio.",
    )
    fee_bps: float = Field(
        default=5.0,
        ge=0.0,
        le=100.0,
        description="One-way transaction fee in basis points applied to rebalance turnover.",
    )

    @field_validator("start_date", "end_date")
    @classmethod
    def _check_iso_dates(cls, value: str | None) -> str | None:
        return _validate_iso_date(value) if value is not None else None

    @model_validator(mode="after")
    def _validate_portfolio_constraints(self) -> EtfBacktestRequest:
        if self.start_date and self.end_date and self.start_date >= self.end_date:
            raise ValueError("start_date_must_precede_end_date")

        if self.mode == "static":
            if self.holdings is None or not (2 <= len(self.holdings) <= 8):
                raise ValueError("static_mode_requires_2_to_8_holdings")
            syms = [h.symbol for h in self.holdings]
            if len(set(syms)) != len(syms):
                raise ValueError("duplicate_holding_symbol")
            total_weight = sum(h.weight_pct for h in self.holdings)
            if not (99.9 <= total_weight <= 100.1):
                raise ValueError("weights_must_sum_to_100")
            return self

        # mode == "regime_dynamic"
        if self.regime_assets is not None:
            if set(self.regime_assets.keys()) != set(_REGIME_BUCKETS):
                raise ValueError("regime_assets_must_define_equity_bond_gold_cash")
            normalized_assets: dict[str, str] = {}
            for bucket in _REGIME_BUCKETS:
                normalized_assets[bucket] = _normalize_etf_symbol(self.regime_assets[bucket])
            self.regime_assets = normalized_assets

        if self.regime_weights_override is not None:
            valid_regimes = set(_CANONICAL_REGIMES)
            valid_buckets = set(_REGIME_BUCKETS)
            cleaned_override: dict[str, dict[str, float]] = {}
            for reg_key, bucket_weights in self.regime_weights_override.items():
                if reg_key not in valid_regimes:
                    raise ValueError(f"invalid_regime_key:{reg_key}")
                if not isinstance(bucket_weights, dict):
                    raise TypeError(f"invalid_regime_weights:{reg_key}")
                unknown_buckets = set(bucket_weights.keys()) - valid_buckets
                if unknown_buckets:
                    raise ValueError(f"invalid_regime_bucket:{min(unknown_buckets)}")
                row_clean: dict[str, float] = {}
                for b in _REGIME_BUCKETS:
                    raw_w = bucket_weights.get(b, 0.0)
                    w_val = _to_float(raw_w)
                    if w_val is None or w_val < 0.0 or w_val > 100.0:
                        raise ValueError(f"invalid_regime_weight_value:{reg_key}:{b}")
                    row_clean[b] = round(w_val, 4)
                row_sum = sum(row_clean.values())
                if not (99.9 <= row_sum <= 100.1):
                    raise ValueError(f"regime_weights_must_sum_to_100:{reg_key}")
                cleaned_override[reg_key] = row_clean
            self.regime_weights_override = cleaned_override

        return self


def _compute_series_drawdown(
    dates: list[str],
    navs: list[float],
) -> tuple[list[float], float, str | None, str | None, int | None, int, int]:
    """Return `(dd_series_pct, max_dd_pct, peak_date, trough_date, recovery_days, peak_idx, trough_idx)`."""
    try:
        return _compute_series_drawdown_core(dates, navs)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/etf-backtest")
async def run_pit_cockpit_etf_backtest(
    payload: EtfBacktestRequest,
) -> dict[str, Any]:
    """Run pure read-only PIT ETF portfolio backtest (static or causal 5-state regime-dynamic) with 3-tier TR and stress tests."""
    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "mode": payload.mode,
            "regime_summary": None,
            "data_warnings": [],
        }
    try:
        return execute_pit_cockpit_etf_backtest(
            db_path,
            open_ro=_open_ro,
            payload=payload,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _resolve_delivery_channel_store(request: fastapi.Request) -> Any | None:
    research = getattr(request.app.state, "research", None)
    if research is None:
        return None
    store = getattr(research, "delivery_channels", None)
    if store is not None:
        return store
    automations = getattr(research, "automations", None)
    if automations is None:
        return None
    return getattr(automations, "channels", None) or getattr(automations, "channel_store", None)


def _list_delivery_channels_safe(request: fastapi.Request) -> list[dict[str, Any]]:
    """Return read-only delivery channel metadata (`id`, `name`, `kind`, `enabled`) without secrets."""
    channel_store = _resolve_delivery_channel_store(request)
    if channel_store is None or not callable(getattr(channel_store, "list", None)):
        return []
    try:
        raw = channel_store.list()
    except Exception as exc:  # noqa: BLE001 - degrade cleanly if store unavailable
        log.warning("pit_cockpit_delivery_channels_list_failed error_type=%s", type(exc).__name__)
        return []
    items = raw.get("items") if isinstance(raw, dict) else []
    if not isinstance(items, list):
        return []
    safe_rows: list[dict[str, Any]] = []
    for row in items:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        safe_rows.append(
            {
                "id": str(row["id"]),
                "name": str(row.get("name") or row["id"]),
                "kind": str(row.get("kind") or "unknown"),
                "enabled": bool(row.get("enabled", False)),
            }
        )
    return safe_rows


def _collect_pit_cockpit_alerts(request: fastapi.Request) -> dict[str, Any]:
    """Run deterministic read-only strategy risk alert scan (PIT lake + Logic OS + delivery metadata)."""
    _, db_path = resolve_lake_db_path()
    generated_at = _utc_now_iso()
    channels = _list_delivery_channels_safe(request)
    empty_counts = {"critical": 0, "warning": 0, "info": 0, "total": 0}

    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "generated_at": generated_at,
            "as_of_date": None,
            "counts": empty_counts,
            "alerts": [],
            "channels": channels,
        }

    open_entries: list[dict[str, Any]] = []
    latest_veto_dt: str | None = None
    latest_veto_map: dict[str, list[str]] = {}
    recent_regimes: list[tuple[str, str]] = []
    target_equity_budget_pct: float | None = None
    as_of_candidates: list[str] = []

    try:
        with _open_ro(db_path) as conn:
            target_equity_budget_pct = _read_target_equity_budget_pct(conn)

            if _table_exists(conn, "market_regime_daily"):
                r_rows = conn.execute("""
                    SELECT trade_date, regime_label
                    FROM market_regime_daily
                    ORDER BY trade_date DESC
                    LIMIT 6
                    """).fetchall()
                for r in r_rows:
                    dt = str(r["trade_date"])
                    recent_regimes.append((dt, _normalize_regime_label(r["regime_label"])))
                if recent_regimes:
                    as_of_candidates.append(recent_regimes[0][0])

            if _table_exists(conn, "veto_flags_daily"):
                vdt_row = conn.execute(
                    "SELECT MAX(trade_date) AS dt FROM veto_flags_daily"
                ).fetchone()
                latest_veto_dt = str(vdt_row["dt"]) if vdt_row and vdt_row["dt"] else None
                if latest_veto_dt:
                    as_of_candidates.append(latest_veto_dt)
                    v_rows = conn.execute(
                        """
                        SELECT symbol, veto_reasons_json
                        FROM veto_flags_daily
                        WHERE trade_date = ? AND is_vetoed = 1
                        """,
                        (latest_veto_dt,),
                    ).fetchall()
                    for vr in v_rows:
                        parsed = _safe_json_loads(vr["veto_reasons_json"], [])
                        reasons_list = (
                            [str(x) for x in parsed if x is not None and str(x).strip()]
                            if isinstance(parsed, list)
                            else ([str(parsed)] if parsed else [])
                        )
                        latest_veto_map[str(vr["symbol"])] = reasons_list

            if _table_exists(conn, "trade_decision_journal"):
                j_rows = conn.execute("""
                    SELECT entry_id, symbol, action, trade_date, framework_id,
                           stop_loss_price, snapshot_7d_json, notes, created_at
                    FROM trade_decision_journal
                    ORDER BY trade_date DESC, created_at DESC
                    LIMIT 200
                    """).fetchall()
                evaluated, _ = _evaluate_journal_entries(conn, j_rows)
                open_entries = [
                    e for e in evaluated if str(e.get("status") or "").upper() != "CLOSED"
                ]
                for e in open_entries:
                    if e.get("latest_trade_date"):
                        as_of_candidates.append(str(e["latest_trade_date"]))
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_alerts_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "generated_at": generated_at,
            "as_of_date": None,
            "counts": empty_counts,
            "alerts": [],
            "channels": channels,
        }

    logic_svc = getattr(getattr(request.app.state, "research", None), "logic", None)
    if (
        open_entries
        and logic_svc is not None
        and callable(getattr(logic_svc, "enrich_cockpit_journal", None))
    ):
        open_entries = logic_svc.enrich_cockpit_journal(open_entries)

    alerts: list[dict[str, Any]] = []
    veto_alerted_symbols: set[str] = set()

    for entry in open_entries:
        entry_id = str(entry.get("entry_id") or "")
        sym = str(entry.get("symbol") or "")
        name = str(entry.get("name") or sym)
        entry_dt = str(entry.get("latest_trade_date") or entry.get("trade_date") or "")
        stop_px = _to_float(entry.get("stop_loss_price"))
        latest_close = _to_float(entry.get("latest_close"))
        dist_pct = _to_float(entry.get("distance_to_stop_pct"))

        # 1. Stop-loss breach (critical) & near stop-loss (warning, 0 <= distance <= 2.0%)
        if dist_pct is not None and stop_px is not None:
            px_text = f"{latest_close:.2f}" if latest_close is not None else "N/A"
            if dist_pct < 0.0:
                alerts.append(
                    {
                        "id": f"stop_loss_breach:{entry_id}",
                        "kind": "stop_loss_breach",
                        "severity": "critical",
                        "title": f"{name} ({sym}) 已跌破预设止损位",
                        "detail": (
                            f"最新价 {px_text} 已跌破预设止损位 {stop_px:.2f}（偏离 {dist_pct:+.2f}%），"
                            "请立即核查并按交易纪律执行风控处置。"
                        ),
                        "symbol": sym,
                        "trade_date": entry_dt or None,
                        "action_href": "#/simulation/journal",
                    }
                )
            elif 0.0 <= dist_pct <= 2.0:
                alerts.append(
                    {
                        "id": f"near_stop_loss:{entry_id}",
                        "kind": "near_stop_loss",
                        "severity": "warning",
                        "title": f"{name} ({sym}) 逼近预设止损位",
                        "detail": (
                            f"最新价 {px_text} 距预设止损位 {stop_px:.2f} 仅余 {dist_pct:.2f}%（<=2.0%），"
                            "请提前准备减仓或止损预案。"
                        ),
                        "symbol": sym,
                        "trade_date": entry_dt or None,
                        "action_href": "#/simulation/journal",
                    }
                )

        # 2. Holding veto triggered (critical)
        if sym and sym in latest_veto_map and sym not in veto_alerted_symbols:
            veto_alerted_symbols.add(sym)
            reasons = latest_veto_map[sym]
            reason_str = "、".join(reasons) if reasons else "PIT 排雷标记为命中"
            alerts.append(
                {
                    "id": f"holding_veto_triggered:{sym}",
                    "kind": "holding_veto_triggered",
                    "severity": "critical",
                    "title": f"持仓 {name} ({sym}) 触发 PIT 排雷硬否决",
                    "detail": f"最新排雷日 {latest_veto_dt or '最新'} 命中硬红线：{reason_str}。",
                    "symbol": sym,
                    "trade_date": latest_veto_dt,
                    "action_href": "#/simulation/journal",
                }
            )

        # 3. Logic OS holding alert (critical for danger, warning for warning)
        logic_alert = entry.get("logic_alert")
        if isinstance(logic_alert, dict):
            tone = str(logic_alert.get("tone") or "").lower()
            if tone in {"danger", "warning"}:
                sev = "critical" if tone == "danger" else "warning"
                label = str(
                    logic_alert.get("label") or logic_alert.get("title") or "逻辑证伪预警"
                ).strip()
                detail_msg = str(
                    logic_alert.get("detail")
                    or logic_alert.get("message")
                    or f"Logic OS 监测到持仓 {name} ({sym}) 处于「{label}」状态，请复核核心逻辑与证伪日历。"
                ).strip()
                alerts.append(
                    {
                        "id": f"holding_logic_alert:{entry_id}",
                        "kind": "holding_logic_alert",
                        "severity": sev,
                        "title": f"持仓 {name} ({sym}) Logic OS 预警：{label}",
                        "detail": detail_msg,
                        "symbol": sym,
                        "trade_date": entry_dt or None,
                        "action_href": "#/simulation/journal",
                    }
                )

    # 4. Regime shift within the last 5 trading days (warning)
    if len(recent_regimes) >= 2:
        max_steps = min(5, len(recent_regimes) - 1)
        for idx in range(max_steps):
            new_dt, new_reg = recent_regimes[idx]
            _, old_reg = recent_regimes[idx + 1]
            if new_reg != old_reg:
                old_zh = _REGIME_LABELS_ZH.get(old_reg, old_reg)
                new_zh = _REGIME_LABELS_ZH.get(new_reg, new_reg)
                eq_budget = (
                    target_equity_budget_pct
                    if target_equity_budget_pct is not None
                    else _DEFAULT_REGIME_WEIGHT_MATRICES["aggressive"][new_reg]["equity"]
                )
                alerts.append(
                    {
                        "id": f"regime_shift_alert:{new_dt}",
                        "kind": "regime_shift_alert",
                        "severity": "warning",
                        "title": f"市场土壤切换：{old_zh} → {new_zh}",
                        "detail": (
                            f"于 {new_dt} 由 {old_reg}（{old_zh}）切换至 {new_reg}（{new_zh}），"
                            f"进攻档参考权益预算 {eq_budget:.1f}%。"
                        ),
                        "symbol": None,
                        "trade_date": new_dt,
                        "action_href": "#/simulation/macro",
                    }
                )
                break

    def _neg_date_key(raw_dt: Any) -> int:
        if not raw_dt:
            return 0
        try:
            return -date.fromisoformat(str(raw_dt)[:10]).toordinal()
        except ValueError:
            return 0

    alerts.sort(
        key=lambda item: (
            _ALERT_SEVERITY_RANK.get(str(item.get("severity") or "info"), 3),
            _neg_date_key(item.get("trade_date")),
            str(item.get("id") or ""),
        )
    )

    counts = {
        "critical": sum(1 for a in alerts if a["severity"] == "critical"),
        "warning": sum(1 for a in alerts if a["severity"] == "warning"),
        "info": sum(1 for a in alerts if a["severity"] == "info"),
        "total": len(alerts),
    }
    as_of_date = max(as_of_candidates) if as_of_candidates else None

    return {
        "available": True,
        "generated_at": generated_at,
        "as_of_date": as_of_date,
        "counts": counts,
        "alerts": alerts,
        "channels": channels,
    }


class AlertsPushRequest(BaseModel):
    """Strict payload for previewing or pushing Strategy risk alerts to a configured delivery channel."""

    model_config = ConfigDict(extra="forbid")

    channel_id: str | None = Field(
        default=None,
        max_length=128,
        description="Optional delivery channel ID; defaults to the first enabled channel when omitted.",
    )
    min_severity: Literal["critical", "warning", "info"] = Field(
        default="warning",
        description="Minimum severity included in the alert brief ('critical', 'warning', or 'info').",
    )
    dry_run: bool = Field(
        default=True,
        description="When true, returns the formatted Markdown preview without performing outbound delivery.",
    )


@router.get("/alerts")
async def get_pit_cockpit_alerts(request: fastapi.Request) -> dict[str, Any]:
    """Return deterministic read-only strategy risk alerts (stop-loss, veto, Logic OS, regime shift) and delivery channel metadata."""
    return _collect_pit_cockpit_alerts(request)


@router.post("/alerts/push")
async def push_pit_cockpit_alerts(
    payload: AlertsPushRequest,
    request: fastapi.Request,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Explicit user action confirmation header ('?1') required for alert preview/push actions.",
    ),
) -> dict[str, Any]:
    """Preview (dry_run=true) or dispatch (dry_run=false) a Strategy risk alert brief to a configured delivery channel."""
    _require_user_action(x_research_user_action)
    alerts_payload = _collect_pit_cockpit_alerts(request)
    min_rank = _ALERT_SEVERITY_RANK[payload.min_severity]
    filtered = [
        item
        for item in alerts_payload.get("alerts") or []
        if _ALERT_SEVERITY_RANK.get(str(item.get("severity") or "info"), 3) <= min_rank
    ]
    title, markdown = _build_alerts_markdown(
        alerts_payload,
        filtered,
        min_severity=payload.min_severity,
    )

    channels = alerts_payload.get("channels") or []
    enabled_channels = [c for c in channels if c.get("enabled")]
    selected_channel_id = payload.channel_id or (
        str(enabled_channels[0]["id"]) if enabled_channels else None
    )

    if payload.dry_run:
        return {
            "pushed": False,
            "dry_run": True,
            "alert_count": len(filtered),
            "title": title,
            "markdown": markdown,
            "channel_id": selected_channel_id,
        }

    channel_store = _resolve_delivery_channel_store(request)
    if channel_store is None:
        return {
            "pushed": False,
            "dry_run": False,
            "alert_count": len(filtered),
            "title": title,
            "markdown": markdown,
            "channel_id": selected_channel_id,
            "reason": "channel_not_configured",
            "message": "当前运行实例未启用交付渠道存储，请前往设置页配置通知渠道。",
        }

    target_channel: dict[str, Any] | None = None
    if selected_channel_id:
        try:
            row = channel_store.get(selected_channel_id)
            if isinstance(row, dict) and row.get("enabled"):
                target_channel = row
        except Exception:  # noqa: BLE001 - handled cleanly as unconfigured
            target_channel = None

    if target_channel is None:
        return {
            "pushed": False,
            "dry_run": False,
            "alert_count": len(filtered),
            "title": title,
            "markdown": markdown,
            "channel_id": selected_channel_id,
            "reason": "channel_not_configured",
            "message": "未找到已启用的交付渠道，请先在「设置 → 投递渠道」完成配置并启用。",
        }

    from .automation.models import AutomationError
    from .automation.transport import DeliveryTransport

    research = getattr(request.app.state, "research", None)
    transport = getattr(
        getattr(getattr(research, "automations", None), "dispatcher", None),
        "transport",
        None,
    )
    active_transport = transport if transport is not None else DeliveryTransport(channel_store)

    event = {
        "event_id": f"pit-alerts-{uuid.uuid4().hex}",
        "kind": "strategy_risk_alerts",
        "status": title,
        "summary": markdown,
        "channel_name": str(target_channel.get("name") or target_channel["id"]),
        "sent_at": _utc_now_iso(),
    }

    try:
        await active_transport(target_channel, event)
    except AutomationError as exc:
        log.warning(
            "pit_cockpit_alerts_push_failed code=%s channel_kind=%s",
            exc.code,
            target_channel.get("kind"),
        )
        if exc.code in {
            "delivery_channel_unconfigured",
            "delivery_channel_not_found",
            "delivery_credential_store_unavailable",
        }:
            return {
                "pushed": False,
                "dry_run": False,
                "alert_count": len(filtered),
                "title": title,
                "markdown": markdown,
                "channel_id": str(target_channel["id"]),
                "reason": "channel_not_configured",
                "message": exc.message,
            }
        return {
            "pushed": False,
            "dry_run": False,
            "alert_count": len(filtered),
            "title": title,
            "markdown": markdown,
            "channel_id": str(target_channel["id"]),
            "reason": "delivery_failed",
            "message": exc.message,
        }
    except Exception as exc:  # noqa: BLE001 - outbound transport errors must not leak internals
        log.warning(
            "pit_cockpit_alerts_push_transport_error error_type=%s channel_kind=%s",
            type(exc).__name__,
            target_channel.get("kind"),
        )
        return {
            "pushed": False,
            "dry_run": False,
            "alert_count": len(filtered),
            "title": title,
            "markdown": markdown,
            "channel_id": str(target_channel["id"]),
            "reason": "delivery_failed",
            "message": "通知渠道推送失败，请检查网络连通性或渠道凭据配置。",
        }

    log.info(
        "pit_cockpit_alerts_pushed channel_kind=%s alert_count=%d",
        target_channel.get("kind"),
        len(filtered),
    )
    return {
        "pushed": True,
        "dry_run": False,
        "alert_count": len(filtered),
        "title": title,
        "markdown": markdown,
        "channel_id": str(target_channel["id"]),
        "channel_name": str(target_channel.get("name") or target_channel["id"]),
        "channel_kind": str(target_channel.get("kind") or "unknown"),
        "delivered_at": _utc_now_iso(),
        "message": f"已成功推送 {len(filtered)} 条风控预警至「{target_channel.get('name') or target_channel['id']}」。",
    }


class StrategyReportDraftRequest(BaseModel):
    """Strict payload for synthesizing a Strategy weekly allocation report draft for Reports handoff."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(
        default=None,
        max_length=160,
        description="Optional custom title for the weekly allocation report draft.",
    )
    profile: Literal["aggressive", "balanced"] = Field(
        default="aggressive",
        description="Allocation risk profile ('aggressive' or 'balanced') used to pull PIT soil budgets.",
    )
    include_macro: bool = Field(
        default=True,
        description="Include market regime soil, 4-index trends, and macro PIT pulse section.",
    )
    include_frameworks: bool = Field(
        default=True,
        description="Include active evergreen frameworks and SW1 top/bottom 5 industry rotation section.",
    )
    include_journal: bool = Field(
        default=True,
        description="Include open journal portfolio summary and active deterministic risk alerts section.",
    )
    etf_backtest_snapshot: dict[str, Any] | None = Field(
        default=None,
        description="Optional ETF portfolio backtest result snapshot (static or regime_dynamic) to include in the draft.",
    )


@router.post("/handoff/report-draft", status_code=201)
async def handoff_pit_cockpit_report_draft(
    payload: StrategyReportDraftRequest,
    request: fastapi.Request,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="Explicit user action confirmation header ('?1') required for report draft handoff.",
    ),
) -> dict[str, Any]:
    """Synthesize a structured Chinese Markdown weekly allocation report draft from live PIT Strategy state."""
    _require_user_action(x_research_user_action)

    draft_id = f"strdrf_{uuid.uuid4().hex[:16]}"
    generated_at = _utc_now_iso()
    profile_zh = "进攻档" if payload.profile == "aggressive" else "均衡档"

    overview = await get_pit_cockpit_overview(profile=payload.profile)
    industries_resp = (
        await get_pit_cockpit_industries(sort_by="ret_20d", limit=31)
        if payload.include_frameworks
        else None
    )
    journal_resp = (
        await list_pit_cockpit_journal(request=request, symbol=None, limit=200)
        if payload.include_journal
        else None
    )
    alerts_resp = _collect_pit_cockpit_alerts(request) if payload.include_journal else None

    market_state = overview.get("market_state") if overview.get("available") else {}
    allocation = overview.get("allocation") if overview.get("available") else {}
    as_of_date = (
        (market_state or {}).get("as_of_date")
        or (industries_resp or {}).get("as_of_date")
        or (alerts_resp or {}).get("as_of_date")
    )
    date_tag = as_of_date or generated_at[:10]
    title = (
        payload.title or ""
    ).strip() or f"PIT 策略大类配置周报草稿（{date_tag} · {profile_zh}）"

    sections: list[dict[str, str]] = []
    summary_parts: list[str] = []

    if payload.include_macro:
        if overview.get("available") and isinstance(market_state, dict) and market_state:
            canon_reg = _normalize_regime_label(market_state.get("regime_label"))
            reg_zh = _REGIME_LABELS_ZH.get(canon_reg, canon_reg)
            asset_bar = (allocation or {}).get("asset_bar") or {}
            headline = str((allocation or {}).get("regime_headline") or "").strip()
            macro_lines = [
                f"- **当前市场土壤**：`{market_state.get('regime_label')}`（{reg_zh}）｜ 趋势分 {_fmt_num(market_state.get('trend_score'))} ｜ 广度分 {_fmt_num(market_state.get('breadth_score'))} ｜ 赚钱效应 {_fmt_num(market_state.get('money_effect_score'))} ｜ 泡沫温度 {_fmt_num(market_state.get('bubble_temp_score'))}",
                f"- **风格剪刀差**：成长/价值20D {_fmt_num(market_state.get('growth_vs_value_20d'), '%', signed=True)} ｜ 大盘/小盘20D {_fmt_num(market_state.get('large_vs_small_20d'), '%', signed=True)} ｜ 情绪阶段 `{market_state.get('sentiment_phase') or 'N/A'}`",
                (
                    f"- **{profile_zh}建议配置预算**：权益 {_fmt_num(asset_bar.get('equity_pct'), '%', digits=1)} / "
                    f"债券 {_fmt_num(asset_bar.get('bond_pct'), '%', digits=1)} / "
                    f"黄金 {_fmt_num(asset_bar.get('gold_pct'), '%', digits=1)} / "
                    f"现金 {_fmt_num(asset_bar.get('cash_pct'), '%', digits=1)}"
                ),
            ]
            if headline:
                macro_lines.append(f"- **土壤总纲**：{headline}")

            idx_scores = market_state.get("index_trend_scores")
            if isinstance(idx_scores, dict) and idx_scores:
                idx_labels = {
                    "000300.SH": "沪深300",
                    "000905.SH": "中证500",
                    "000852.SH": "中证1000",
                    "399006.SZ": "创业板指",
                }
                idx_parts = [f"{idx_labels.get(k, k)} {_fmt_num(v)}" for k, v in idx_scores.items()]
                macro_lines.append(f"- **四大宽基趋势分**：{' ｜ '.join(idx_parts)}")

            pulse = overview.get("macro_pit_pulse") or {}
            pulse_series = pulse.get("series") if isinstance(pulse, dict) else {}
            if isinstance(pulse_series, dict) and pulse_series:
                macro_lines.append("")
                macro_lines.append("### 宏观 PIT 脉冲快照")
                for sid in (
                    "CN_BOND_10Y",
                    "CN_US_10Y_SPREAD",
                    "US_VIX_INDEX",
                    "CN_M1_M2_SCISSORS",
                    "CN_MARGIN_BALANCE_TOTAL_YI",
                    "HK_SOUTHBOUND_NET_BUY",
                ):
                    row = pulse_series.get(sid)
                    if not isinstance(row, dict):
                        continue
                    unit = row.get("unit") or ""
                    macro_lines.append(
                        f"- **{row.get('label', sid)}**：{_fmt_num(row.get('latest_value'), unit)}（日变动 {_fmt_num(row.get('delta'), unit, signed=True)}，截至 {row.get('latest_date') or 'N/A'}）"
                    )
            summary_parts.append(
                f"土壤={reg_zh}，{profile_zh}权益预算 {_fmt_num(asset_bar.get('equity_pct'), '%', digits=1)}"
            )
        else:
            macro_lines = ["- 本地 PIT 数据湖当前不可用，暂未读取宏观与市场土壤数据。"]

        sections.append(
            {
                "id": "macro_soil",
                "heading": "一、市场土壤与宏观大类配置",
                "markdown": "\n".join(macro_lines),
            }
        )

    if payload.include_frameworks:
        fw_lines: list[str] = []
        active_fws = (allocation or {}).get("active_frameworks") or []
        decay_fws = (
            ((overview.get("decay_monitor") or {}).get("frameworks") or [])
            if overview.get("available")
            else []
        )
        decay_by_id = {
            str(f.get("framework_id")): f
            for f in decay_fws
            if isinstance(f, dict) and f.get("framework_id")
        }

        if active_fws:
            fw_lines.append("### 激活常青策略框架")
            for fw in active_fws:
                if not isinstance(fw, dict):
                    continue
                fid = str(fw.get("framework_id") or "")
                fname = str(fw.get("name") or fid)
                w = _to_float(fw.get("suggested_weight"))
                w_pct = (
                    f"{w * 100.0:.1f}%"
                    if w is not None and w <= 1.5
                    else _fmt_num(w, "%", digits=1)
                )
                dm = decay_by_id.get(fid)
                if dm:
                    fw_lines.append(
                        f"- **{fname}**（建议权重 {w_pct}，状态 `{dm.get('status')}`，OOS Sharpe {_fmt_num(dm.get('oos_sharpe'))} / MaxDD {_fmt_num(dm.get('oos_max_dd_pct'), '%')}）"
                    )
                else:
                    fw_lines.append(f"- **{fname}**（建议权重 {w_pct}）")
        elif decay_fws:
            fw_lines.append("### 常青框架衰减监控摘要")
            for dm in decay_fws[:6]:
                fw_lines.append(
                    f"- **{dm.get('name', dm.get('framework_id'))}**（`{dm.get('status')}`，OOS CAGR {_fmt_num(dm.get('oos_cagr_pct'), '%')} / Sharpe {_fmt_num(dm.get('oos_sharpe'))} / MaxDD {_fmt_num(dm.get('oos_max_dd_pct'), '%')}）"
                )
        else:
            fw_lines.append("- 暂无已激活常青策略框架记录。")

        inds = (industries_resp or {}).get("industries") or []
        if inds:
            valid_inds = [x for x in inds if _to_float(x.get("ret_20d_pct")) is not None]
            valid_inds.sort(key=lambda x: float(x["ret_20d_pct"]), reverse=True)
            top5 = valid_inds[:5]
            bot5 = list(reversed(valid_inds[-5:])) if len(valid_inds) > 5 else []
            fw_lines.append("")
            fw_lines.append("### 申万一级行业 20D 强弱前/后五名")
            if top5:
                fw_lines.append("**领涨前五**：")
                for row in top5:
                    fw_lines.append(
                        f"- {row['name']}：20D {_fmt_num(row.get('ret_20d_pct'), '%', signed=True)} / 60D {_fmt_num(row.get('ret_60d_pct'), '%', signed=True)}（象限：{row.get('quadrant') or 'N/A'}，赔率分 {_fmt_num(row.get('odds_score'))}）"
                    )
            if bot5:
                fw_lines.append("**落后后五**：")
                for row in bot5:
                    fw_lines.append(
                        f"- {row['name']}：20D {_fmt_num(row.get('ret_20d_pct'), '%', signed=True)} / 60D {_fmt_num(row.get('ret_60d_pct'), '%', signed=True)}（象限：{row.get('quadrant') or 'N/A'}，赔率分 {_fmt_num(row.get('odds_score'))}）"
                    )

        sections.append(
            {
                "id": "frameworks_industries",
                "heading": "二、常青策略框架与申万一级行业轮动",
                "markdown": "\n".join(fw_lines),
            }
        )

    if payload.include_journal:
        j_lines: list[str] = []
        ps = (journal_resp or {}).get("portfolio_summary") or {}
        if journal_resp and journal_resp.get("available"):
            j_lines.append(
                f"- **实盘敞口对比**：当前持仓 {_fmt_num(ps.get('open_total_position_pct'), '%')} vs 目标权益预算 {_fmt_num(ps.get('target_equity_budget_pct'), '%')}（偏离 {_fmt_num(ps.get('budget_gap_pct'), '%', signed=True)}）"
            )
            j_lines.append(
                f"- **风险敞口审计**：组合止损风险合计 {_fmt_num(ps.get('total_stop_risk_pct'), '%')} ｜ 逼近止损 {ps.get('near_stop_count', 0)} 笔 ｜ 排雷命中 {ps.get('veto_open_count', 0)} 笔 ｜ Logic OS 预警 {ps.get('logic_alert_count', 0)} 笔"
            )
            top_ind = ps.get("top_industries") or []
            if top_ind:
                ind_txt = "、".join(
                    f"{x.get('name')}({_fmt_num(x.get('weight_pct'), '%', digits=1)})"
                    for x in top_ind
                    if isinstance(x, dict)
                )
                j_lines.append(f"- **行业集中度前三**：{ind_txt}")
            summary_parts.append(
                f"实盘仓位 {_fmt_num(ps.get('open_total_position_pct'), '%', digits=1)}"
            )
        else:
            j_lines.append("- 交易日志数据湖暂不可用，未载入持仓风险汇总。")

        alert_list = (alerts_resp or {}).get("alerts") or []
        alert_counts = (alerts_resp or {}).get("counts") or {}
        if alert_list:
            j_lines.append("")
            j_lines.append(
                f"### 实时风控预警（严重 {alert_counts.get('critical', 0)} / 预警 {alert_counts.get('warning', 0)}）"
            )
            for a in alert_list[:10]:
                tag = _ALERT_SEVERITY_TAG.get(str(a.get("severity") or "info"), "提示")
                j_lines.append(f"- **[{tag}] {a.get('title')}**：{a.get('detail')}")
            summary_parts.append(f"风控预警 {alert_counts.get('total', 0)} 条")
        else:
            j_lines.append("- 当前无触发中的实时风控预警。")

        sections.append(
            {
                "id": "journal_risk",
                "heading": "三、实盘持仓风险审计与实时预警",
                "markdown": "\n".join(j_lines),
            }
        )

    if isinstance(payload.etf_backtest_snapshot, dict) and payload.etf_backtest_snapshot:
        snap = payload.etf_backtest_snapshot
        snap_metrics = snap.get("metrics") if isinstance(snap.get("metrics"), dict) else {}
        snap_mode = str(snap.get("mode") or "static")
        mode_zh = "PIT 土壤动态择时" if snap_mode == "regime_dynamic" else "固定权重再平衡"
        etf_lines = [
            f"- **回测模式**：{mode_zh}（`{snap_mode}`）｜ 区间 `{snap.get('effective_start_date') or 'N/A'} ~ {snap.get('effective_end_date') or 'N/A'}`（{snap.get('trading_days') or 'N/A'} 个交易日）",
            (
                f"- **核心绩效**：累计收益 {_fmt_num(snap_metrics.get('total_return_pct'), '%', signed=True)} ｜ "
                f"年化 CAGR {_fmt_num(snap_metrics.get('cagr_pct'), '%', signed=True)} ｜ "
                f"夏普 {_fmt_num(snap_metrics.get('sharpe'))} ｜ "
                f"最大回撤 {_fmt_num(snap_metrics.get('max_drawdown_pct'), '%')} ｜ "
                f"卡玛 {_fmt_num(snap_metrics.get('calmar'))}"
            ),
        ]
        reg_sum = snap.get("regime_summary")
        if isinstance(reg_sum, dict):
            sc = (
                reg_sum.get("static_comparison")
                if isinstance(reg_sum.get("static_comparison"), dict)
                else {}
            )
            etf_lines.append(
                f"- **动态择时归因**：土壤切换 {reg_sum.get('switch_count', 0)} 次 ｜ 对比 {sc.get('label', '静态基准')} 超额 CAGR {_fmt_num(sc.get('excess_cagr_pct'), '%', signed=True)}，最大回撤改善 {_fmt_num(sc.get('max_dd_improvement_pct'), 'pp', signed=True)}"
            )
            rb = reg_sum.get("regime_breakdown")
            if isinstance(rb, list) and rb:
                for row in rb:
                    if isinstance(row, dict) and (row.get("days") or 0) > 0:
                        etf_lines.append(
                            f"  - {row.get('label', row.get('regime'))}：{row.get('days')} 日（占比 {_fmt_num(row.get('share_pct'), '%', digits=1)}），区间累计收益 {_fmt_num(row.get('cumulative_return_pct'), '%', signed=True)}"
                        )
        contribs = snap.get("holding_contributions")
        if isinstance(contribs, list) and contribs:
            etf_lines.append("- **资产贡献拆分**：")
            for c in contribs[:8]:
                if isinstance(c, dict):
                    etf_lines.append(
                        f"  - {c.get('name') or c.get('symbol')} (`{c.get('symbol')}`)：均权 {_fmt_num(c.get('weight_pct'), '%', digits=1)}，标的收益 {_fmt_num(c.get('total_return_pct'), '%', signed=True)}，组合贡献 {_fmt_num(c.get('contribution_pct'), '%', signed=True)}"
                    )
        summary_parts.append(
            f"ETF 回测 CAGR {_fmt_num(snap_metrics.get('cagr_pct'), '%', signed=True)}"
        )
        sections.append(
            {
                "id": "etf_backtest",
                "heading": "四、ETF 组合与动态择时回测快照",
                "markdown": "\n".join(etf_lines),
            }
        )

    md_parts = [
        f"# {title}",
        "",
        f"> 来源：策略工作台（`strategy_workbench`）｜ 生成时间：{generated_at} ｜ 数据截至：{as_of_date or 'N/A'} ｜ 档位：{profile_zh}",
        "",
    ]
    for sec in sections:
        md_parts.extend([f"## {sec['heading']}", "", sec["markdown"], ""])
    markdown = "\n".join(md_parts).strip()
    summary = (
        " ｜ ".join(summary_parts)
        if summary_parts
        else f"策略工作台配置周报草稿（{profile_zh}，含 {len(sections)} 个章节）。"
    )

    log.info(
        "pit_cockpit_report_draft_generated draft_id=%s profile=%s sections=%d",
        draft_id,
        payload.profile,
        len(sections),
    )
    return {
        "draft_id": draft_id,
        "source": "strategy_workbench",
        "title": title,
        "generated_at": generated_at,
        "as_of_date": as_of_date,
        "summary": summary,
        "sections": sections,
        "markdown": markdown,
    }


__all__ = [
    "EXPECTED_WORKDISK_UUID",
    "WORKDISK_DEFAULT_ROOT",
    "WORKDISK_MOUNT",
    "WORKDISK_WIKI_DEFAULT_ROOT",
    "_ALERT_SEVERITY_RANK",
    "_ALERT_SEVERITY_TAG",
    "_CANONICAL_REGIMES",
    "_CNE6_CORE_STYLES",
    "_DEFAULT_REGIME_ASSETS",
    "_DEFAULT_REGIME_WEIGHT_MATRICES",
    "_DEFENSIVE_SHIELD_KEYWORDS",
    "_ETF_CATEGORY_OVERRIDES",
    "_ETF_GS_MAPPING_RULES",
    "_ETF_KNOWN_UNADJUSTED_SPLITS",
    "_ETF_MONEY_MARKET_OFF_PRICE",
    "_ETF_STRESS_WINDOWS",
    "_ETF_UNIVERSE_PRESETS",
    "_MACRO_PULSE_SPECS",
    "_REGIME_BUCKETS",
    "_REGIME_LABELS_ZH",
    "_REGIME_LABEL_NORMALIZE",
    "_REGIME_TO_LEGACY",
    "_STATIC_COMPARISON_BASELINES",
    "_SW1_TO_CITIC_NAME",
    "AlertsPushRequest",
    "CreateJournalEntryRequest",
    "EtfBacktestRequest",
    "EtfHoldingInput",
    "StrategyReportDraftRequest",
    "UpdateJournalEntryRequest",
    "_bucket_weights_to_symbol_vector",
    "_build_alerts_markdown",
    "_build_benchmark_nav",
    "_build_etf_tr_series",
    "_classify_etf_category",
    "_collect_pit_cockpit_alerts",
    "_compound_return_pct",
    "_compute_decay_light",
    "_compute_industry_quadrant",
    "_compute_nav_core_stats",
    "_compute_pattern_status",
    "_compute_portfolio_summary",
    "_compute_series_drawdown",
    "_compute_series_drawdown_core",
    "_derive_asset_allocation",
    "_downsample_curve",
    "_empty_portfolio_summary",
    "_etf_universe_warnings",
    "_evaluate_journal_entries",
    "_extract_regime_win_rate",
    "_fmt_num",
    "_lake_write_lock",
    "_lookup_entry_context",
    "_normalize_etf_symbol",
    "_normalize_regime_label",
    "_normalize_symbol",
    "_num_sort_key",
    "_open_ro",
    "_open_rw",
    "_read_cne6_style_pulse",
    "_read_macro_pit_pulse",
    "_read_target_equity_budget_pct",
    "_resolve_stock_sw1_industry",
    "_round_float",
    "_safe_json_dict",
    "_safe_json_loads",
    "_simulate_portfolio",
    "_simulate_regime_dynamic_portfolio",
    "_table_columns",
    "_table_exists",
    "_to_float",
    "_validate_iso_date",
    "_verify_workdisk_identity_if_needed",
    "execute_pit_cockpit_etf_backtest",
    "pit_lake",
    "query_pit_cockpit_etf_universe",
    "query_pit_cockpit_factors",
    "query_pit_cockpit_industries",
    "query_pit_cockpit_overview",
    "query_pit_cockpit_patterns",
    "query_pit_cockpit_veto_check",
    "query_pit_cockpit_vetoes",
    "resolve_lake_db_path",
    "resolve_lake_root",
    "resolve_wiki_root",
    "router",
]
