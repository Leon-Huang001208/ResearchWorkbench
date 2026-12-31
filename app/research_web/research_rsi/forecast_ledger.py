"""Tenant-isolated, append-only qualitative & fundamental forecast tracking ledger.

Stores original analyst thesis/metric forecasts (with Bull/Base/Bear scenarios,
qualitative fundamental assumptions, and evidence references) in an immutable
SQLite table (`forecasts`) and appends settlement records in a dedicated
`forecast_settlements` table so original forecasts are never overwritten.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import stat
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_forecast_ledger.sqlite3"

SUPPORTED_METRICS: tuple[str, ...] = (
    "revenue",
    "net_profit",
    "gross_margin",
    "order_backlog",
    "operating_cashflow",
    "target_price",
    "pe_multiple",
    "dividend_yield",
    "custom",
)
_SUPPORTED_METRIC_SET = frozenset(SUPPORTED_METRICS)

SUPPORTED_ATTRIBUTIONS: tuple[str, ...] = (
    "thesis_confirmed",
    "assumption_miss",
    "timing_delay",
    "macro_shock",
    "data_revision",
    "execution_slippage",
)
_SUPPORTED_ATTRIBUTION_SET = frozenset(SUPPORTED_ATTRIBUTIONS)

SUPPORTED_CONFIDENCES: tuple[str, ...] = ("low", "medium", "high")
_SUPPORTED_CONFIDENCE_SET = frozenset(SUPPORTED_CONFIDENCES)

KNOWN_ASSUMPTION_KEYS: tuple[str, ...] = (
    "order_acceptance_delay_days",
    "working_capital_note",
    "supply_chain_note",
    "catalyst",
    "invalidation_condition",
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ZERO_BASE_EPS = 1e-9
_SIGN_EPS = 1e-12
_MAX_LIMIT = 500

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS forecasts (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    draft_id TEXT,
    symbol TEXT NOT NULL,
    entity_name TEXT NOT NULL,
    metric TEXT NOT NULL,
    unit TEXT NOT NULL,
    horizon_date TEXT NOT NULL,
    base_value REAL NOT NULL,
    bull_value REAL,
    bear_value REAL,
    baseline_value REAL,
    thesis TEXT NOT NULL,
    assumptions_json TEXT NOT NULL,
    evidence_refs_json TEXT NOT NULL,
    confidence TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS forecast_settlements (
    id TEXT PRIMARY KEY,
    forecast_id TEXT NOT NULL UNIQUE REFERENCES forecasts(id),
    owner TEXT NOT NULL,
    actual_value REAL NOT NULL,
    observed_at TEXT NOT NULL,
    attribution TEXT NOT NULL,
    settlement_note TEXT NOT NULL,
    abs_error REAL NOT NULL,
    pct_error REAL,
    in_scenario_band INTEGER,
    direction_hit INTEGER,
    settled_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_forecasts_owner_created
    ON forecasts(owner, created_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_forecasts_owner_draft
    ON forecasts(owner, draft_id);

CREATE INDEX IF NOT EXISTS idx_forecasts_owner_symbol
    ON forecasts(owner, symbol);

CREATE INDEX IF NOT EXISTS idx_settlements_owner
    ON forecast_settlements(owner, settled_at DESC);

CREATE TRIGGER IF NOT EXISTS trg_forecasts_immutable_update
BEFORE UPDATE ON forecasts
BEGIN
    SELECT RAISE(ABORT, 'forecasts_table_is_append_only');
END;

CREATE TRIGGER IF NOT EXISTS trg_forecasts_immutable_delete
BEFORE DELETE ON forecasts
BEGIN
    SELECT RAISE(ABORT, 'forecasts_table_is_append_only');
END;

CREATE TRIGGER IF NOT EXISTS trg_settlements_immutable_update
BEFORE UPDATE ON forecast_settlements
BEGIN
    SELECT RAISE(ABORT, 'forecast_settlements_table_is_append_only');
END;

CREATE TRIGGER IF NOT EXISTS trg_settlements_immutable_delete
BEFORE DELETE ON forecast_settlements
BEGIN
    SELECT RAISE(ABORT, 'forecast_settlements_table_is_append_only');
END;
"""


def _is_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & reparse_flag)


def ledger_db_path(store) -> Path:
    """Resolve the SQLite ledger path under `store.root`."""
    root = getattr(store, "root", None)
    if root is None:
        raise ValueError("store.root is required")
    root_path = Path(root)
    if _is_reparse(root_path):
        raise ValueError("store.root cannot be a symlink or reparse point")
    db_path = root_path / DB_FILENAME
    if _is_reparse(db_path):
        raise ValueError("forecast ledger database path cannot be a symlink")
    return db_path


@contextmanager
def _store_write_lock(store):
    lock_obj = getattr(store, "write_lock", None)
    if lock_obj is not None:
        lock_obj.acquire()
    try:
        yield
    finally:
        if lock_obj is not None:
            lock_obj.release()


@contextmanager
def _connect(store):
    db_path = ledger_db_path(store)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.executescript(_SCHEMA_SQL)
        yield conn
    except sqlite3.Error as exc:
        log.error("rsi_forecast_ledger_sqlite_error: %s", type(exc).__name__)
        raise
    finally:
        conn.close()


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _require_non_empty_text(value: Any, field_name: str, *, max_len: int = 128) -> str:
    _require(isinstance(value, str), f"{field_name} must be a string")
    cleaned = value.strip()
    _require(
        bool(cleaned) and len(cleaned) <= max_len and not _CONTROL_CHAR_RE.search(cleaned),
        f"invalid {field_name}",
    )
    return cleaned


def _clean_optional_text(
    value: Any,
    field_name: str,
    *,
    max_len: int = 4000,
    allow_newlines: bool = True,
) -> str:
    if value is None:
        return ""
    _require(isinstance(value, str), f"{field_name} must be a string")
    cleaned = value.strip()
    _require(len(cleaned) <= max_len, f"{field_name} exceeds maximum length ({max_len})")
    _require(
        not _CONTROL_CHAR_RE.search(cleaned),
        f"{field_name} contains disallowed control characters",
    )
    if not allow_newlines:
        _require("\n" not in cleaned and "\r" not in cleaned, f"{field_name} must be single-line")
    return cleaned


def _validate_iso_date(value: Any, field_name: str) -> str:
    _require(isinstance(value, str), f"{field_name} must be YYYY-MM-DD")
    cleaned = value.strip()
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"invalid {field_name}: expected YYYY-MM-DD") from exc
    _require(parsed.isoformat() == cleaned, f"invalid {field_name}: expected strict YYYY-MM-DD")
    return cleaned


def _validate_observed_at(value: Any) -> str:
    _require(
        isinstance(value, str),
        "observed_at must be a YYYY-MM-DD date or ISO-8601 timestamp",
    )
    cleaned = value.strip()
    _require(bool(cleaned) and len(cleaned) <= 64, "invalid observed_at")
    if len(cleaned) == 10:
        return _validate_iso_date(cleaned, "observed_at")
    try:
        datetime.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError("invalid observed_at: expected YYYY-MM-DD or ISO-8601") from exc
    return cleaned


def _validate_finite_float(value: Any, field_name: str, *, required: bool) -> float | None:
    if value is None:
        if required:
            raise ValueError(f"{field_name} is required")
        return None
    _require(
        not isinstance(value, bool) and isinstance(value, (int, float)),
        f"{field_name} must be a finite number",
    )
    num = float(value)
    _require(math.isfinite(num), f"{field_name} must be a finite number")
    return num


def _validate_assumptions(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    _require(isinstance(value, dict), "assumptions must be a dict")
    cleaned: dict[str, Any] = {}
    for raw_key, raw_val in value.items():
        key = _require_non_empty_text(raw_key, "assumptions key", max_len=64)
        if key == "order_acceptance_delay_days" and raw_val is not None:
            delay = _validate_finite_float(raw_val, "order_acceptance_delay_days", required=True)
            assert delay is not None
            _require(delay >= 0, "order_acceptance_delay_days must be >= 0")
            cleaned[key] = int(delay) if delay.is_integer() else delay
        elif isinstance(raw_val, str):
            cleaned[key] = _clean_optional_text(raw_val, f"assumptions.{key}", max_len=2000)
        else:
            cleaned[key] = raw_val
    try:
        encoded = json.dumps(cleaned, ensure_ascii=False, sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError("assumptions must be JSON-serializable without NaN/Inf") from exc
    _require(len(encoded.encode("utf-8")) <= 32 * 1024, "assumptions payload is too large")
    return cleaned


def _validate_evidence_refs(value: Any) -> list[str]:
    if value is None:
        return []
    _require(isinstance(value, list), "evidence_refs must be a list of strings")
    _require(len(value) <= 64, "evidence_refs cannot exceed 64 entries")
    refs: list[str] = []
    seen: set[str] = set()
    for item in value:
        ref = _require_non_empty_text(item, "evidence_ref", max_len=256)
        if ref not in seen:
            seen.add(ref)
            refs.append(ref)
    return refs


def _sign(value: float) -> int:
    if value > _SIGN_EPS:
        return 1
    if value < -_SIGN_EPS:
        return -1
    return 0


def _compute_settlement_metrics(
    *,
    base_value: float,
    bull_value: float | None,
    bear_value: float | None,
    baseline_value: float | None,
    actual_value: float,
) -> tuple[float, float | None, bool | None, bool | None]:
    abs_error = actual_value - base_value
    pct_error = abs_error / abs(base_value) if abs(base_value) > _ZERO_BASE_EPS else None
    in_scenario_band: bool | None = None
    if bear_value is not None and bull_value is not None:
        in_scenario_band = bool(bear_value <= actual_value <= bull_value)
    direction_hit: bool | None = None
    if baseline_value is not None:
        direction_hit = _sign(actual_value - baseline_value) == _sign(base_value - baseline_value)
    return abs_error, pct_error, in_scenario_band, direction_hit


def _row_to_forecast(row: sqlite3.Row, *, today_iso: str) -> dict[str, Any]:
    settlement: dict[str, Any] | None = None
    if row["settlement_id"] is not None:
        in_band = row["in_scenario_band"]
        dir_hit = row["direction_hit"]
        settlement = {
            "id": row["settlement_id"],
            "forecast_id": row["id"],
            "actual_value": float(row["actual_value"]),
            "observed_at": row["observed_at"],
            "attribution": row["attribution"],
            "settlement_note": row["settlement_note"],
            "abs_error": float(row["abs_error"]),
            "pct_error": None if row["pct_error"] is None else float(row["pct_error"]),
            "in_scenario_band": None if in_band is None else bool(in_band),
            "direction_hit": None if dir_hit is None else bool(dir_hit),
            "settled_at": row["settled_at"],
        }

    status = "settled" if settlement is not None else "open"
    horizon_date = row["horizon_date"]
    return {
        "id": row["id"],
        "owner": row["owner"],
        "draft_id": row["draft_id"],
        "symbol": row["symbol"],
        "entity_name": row["entity_name"],
        "metric": row["metric"],
        "unit": row["unit"],
        "horizon_date": horizon_date,
        "base_value": float(row["base_value"]),
        "bull_value": None if row["bull_value"] is None else float(row["bull_value"]),
        "bear_value": None if row["bear_value"] is None else float(row["bear_value"]),
        "baseline_value": None if row["baseline_value"] is None else float(row["baseline_value"]),
        "thesis": row["thesis"],
        "assumptions": json.loads(row["assumptions_json"]),
        "evidence_refs": json.loads(row["evidence_refs_json"]),
        "confidence": row["confidence"],
        "status": status,
        "overdue": bool(status == "open" and horizon_date < today_iso),
        "created_at": row["created_at"],
        "settlement": settlement,
    }


_SELECT_JOIN_SQL = """
SELECT
    f.id,
    f.owner,
    f.draft_id,
    f.symbol,
    f.entity_name,
    f.metric,
    f.unit,
    f.horizon_date,
    f.base_value,
    f.bull_value,
    f.bear_value,
    f.baseline_value,
    f.thesis,
    f.assumptions_json,
    f.evidence_refs_json,
    f.confidence,
    f.created_at,
    s.id AS settlement_id,
    s.actual_value,
    s.observed_at,
    s.attribution,
    s.settlement_note,
    s.abs_error,
    s.pct_error,
    s.in_scenario_band,
    s.direction_hit,
    s.settled_at
FROM forecasts f
LEFT JOIN forecast_settlements s ON s.forecast_id = f.id
"""


def create_forecast(
    store,
    *,
    owner: str,
    draft_id: str | None = None,
    symbol: str,
    entity_name: str,
    metric: str,
    unit: str,
    horizon_date: str,
    base_value: float,
    bull_value: float | None = None,
    bear_value: float | None = None,
    baseline_value: float | None = None,
    thesis: str = "",
    assumptions: dict[str, Any] | None = None,
    evidence_refs: list[str] | None = None,
    confidence: str = "medium",
) -> dict[str, Any]:
    """Create an immutable qualitative/fundamental forecast record for a tenant."""
    clean_owner = _require_non_empty_text(owner, "owner", max_len=128)
    clean_draft_id: str | None = None
    if draft_id is not None:
        if not isinstance(draft_id, str):
            raise ValueError("draft_id must be a string or None")
        stripped_draft = draft_id.strip()
        if stripped_draft:
            clean_draft_id = _require_non_empty_text(stripped_draft, "draft_id", max_len=128)
    clean_symbol = _require_non_empty_text(symbol, "symbol", max_len=64)
    clean_entity = _clean_optional_text(
        entity_name, "entity_name", max_len=160, allow_newlines=False
    )
    clean_metric = _require_non_empty_text(metric, "metric", max_len=64)
    if clean_metric not in _SUPPORTED_METRIC_SET:
        raise ValueError(f"unsupported metric: {clean_metric}")
    clean_unit = _clean_optional_text(unit, "unit", max_len=32, allow_newlines=False)
    clean_horizon = _validate_iso_date(horizon_date, "horizon_date")
    clean_base = _validate_finite_float(base_value, "base_value", required=True)
    assert clean_base is not None
    clean_bull = _validate_finite_float(bull_value, "bull_value", required=False)
    clean_bear = _validate_finite_float(bear_value, "bear_value", required=False)
    clean_baseline = _validate_finite_float(baseline_value, "baseline_value", required=False)
    if clean_bear is not None and clean_bull is not None and clean_bear > clean_bull:
        raise ValueError("bear_value must be less than or equal to bull_value")

    clean_thesis = _clean_optional_text(thesis, "thesis", max_len=4000, allow_newlines=True)
    clean_assumptions = _validate_assumptions(assumptions)
    clean_refs = _validate_evidence_refs(evidence_refs)

    clean_confidence = _require_non_empty_text(confidence, "confidence", max_len=16).lower()
    if clean_confidence not in _SUPPORTED_CONFIDENCE_SET:
        raise ValueError(f"unsupported confidence: {clean_confidence}")

    forecast_id = f"fc_{uuid4().hex[:16]}"
    created_at = _utc_now_iso()
    today_iso = datetime.now(UTC).date().isoformat()

    with _store_write_lock(store), _connect(store) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO forecasts (
                    id, owner, draft_id, symbol, entity_name, metric, unit,
                    horizon_date, base_value, bull_value, bear_value, baseline_value,
                    thesis, assumptions_json, evidence_refs_json, confidence, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    forecast_id,
                    clean_owner,
                    clean_draft_id,
                    clean_symbol,
                    clean_entity,
                    clean_metric,
                    clean_unit,
                    clean_horizon,
                    clean_base,
                    clean_bull,
                    clean_bear,
                    clean_baseline,
                    clean_thesis,
                    json.dumps(clean_assumptions, ensure_ascii=False, sort_keys=True),
                    json.dumps(clean_refs, ensure_ascii=False),
                    clean_confidence,
                    created_at,
                ),
            )
        row = conn.execute(
            f"{_SELECT_JOIN_SQL} WHERE f.id = ? AND f.owner = ?",
            (forecast_id, clean_owner),
        ).fetchone()

    log.info(
        "rsi_forecast_created owner=%s forecast_id=%s symbol=%s metric=%s horizon=%s",
        clean_owner,
        forecast_id,
        clean_symbol,
        clean_metric,
        clean_horizon,
    )
    assert row is not None
    return _row_to_forecast(row, today_iso=today_iso)


def settle_forecast(
    store,
    *,
    owner: str,
    forecast_id: str,
    actual_value: float,
    observed_at: str,
    attribution: str,
    settlement_note: str = "",
) -> dict[str, Any]:
    """Append an immutable settlement audit record against an open forecast."""
    clean_owner = _require_non_empty_text(owner, "owner", max_len=128)
    clean_forecast_id = _require_non_empty_text(forecast_id, "forecast_id", max_len=128)
    clean_actual = _validate_finite_float(actual_value, "actual_value", required=True)
    assert clean_actual is not None
    clean_observed = _validate_observed_at(observed_at)
    clean_attribution = _require_non_empty_text(attribution, "attribution", max_len=64)
    if clean_attribution not in _SUPPORTED_ATTRIBUTION_SET:
        raise ValueError(f"unsupported attribution: {clean_attribution}")
    clean_note = _clean_optional_text(
        settlement_note, "settlement_note", max_len=4000, allow_newlines=True
    )

    settlement_id = f"fs_{uuid4().hex[:16]}"
    settled_at = _utc_now_iso()
    today_iso = datetime.now(UTC).date().isoformat()

    with _store_write_lock(store), _connect(store) as conn:
        forecast_row = conn.execute(
            f"{_SELECT_JOIN_SQL} WHERE f.id = ? AND f.owner = ?",
            (clean_forecast_id, clean_owner),
        ).fetchone()
        if forecast_row is None:
            log.warning(
                "rsi_forecast_settle_not_found owner=%s forecast_id=%s",
                clean_owner,
                clean_forecast_id,
            )
            raise KeyError("forecast_not_found")
        if forecast_row["settlement_id"] is not None:
            raise ValueError("forecast_already_settled")

        abs_error, pct_error, in_band, direction_hit = _compute_settlement_metrics(
            base_value=float(forecast_row["base_value"]),
            bull_value=(
                None if forecast_row["bull_value"] is None else float(forecast_row["bull_value"])
            ),
            bear_value=(
                None if forecast_row["bear_value"] is None else float(forecast_row["bear_value"])
            ),
            baseline_value=(
                None
                if forecast_row["baseline_value"] is None
                else float(forecast_row["baseline_value"])
            ),
            actual_value=clean_actual,
        )

        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO forecast_settlements (
                        id, forecast_id, owner, actual_value, observed_at,
                        attribution, settlement_note, abs_error, pct_error,
                        in_scenario_band, direction_hit, settled_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        settlement_id,
                        clean_forecast_id,
                        clean_owner,
                        clean_actual,
                        clean_observed,
                        clean_attribution,
                        clean_note,
                        abs_error,
                        pct_error,
                        None if in_band is None else (1 if in_band else 0),
                        None if direction_hit is None else (1 if direction_hit else 0),
                        settled_at,
                    ),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("forecast_already_settled") from exc

        updated = conn.execute(
            f"{_SELECT_JOIN_SQL} WHERE f.id = ? AND f.owner = ?",
            (clean_forecast_id, clean_owner),
        ).fetchone()

    log.info(
        "rsi_forecast_settled owner=%s forecast_id=%s attribution=%s",
        clean_owner,
        clean_forecast_id,
        clean_attribution,
    )
    assert updated is not None
    return _row_to_forecast(updated, today_iso=today_iso)


def get_forecast(
    store, *, owner: str, forecast_id: str, as_of: str | None = None
) -> dict[str, Any]:
    """Fetch a single forecast strictly scoped to `owner`."""
    clean_owner = _require_non_empty_text(owner, "owner", max_len=128)
    clean_forecast_id = _require_non_empty_text(forecast_id, "forecast_id", max_len=128)
    today_iso = (
        datetime.now(UTC).date().isoformat()
        if as_of is None
        else _validate_iso_date(as_of, "as_of")
    )

    with _connect(store) as conn:
        row = conn.execute(
            f"{_SELECT_JOIN_SQL} WHERE f.id = ? AND f.owner = ?",
            (clean_forecast_id, clean_owner),
        ).fetchone()
    if row is None:
        raise KeyError("forecast_not_found")
    return _row_to_forecast(row, today_iso=today_iso)


def _summarize_forecasts(items: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(items)
    open_count = 0
    settled_count = 0
    overdue_count = 0
    direction_hits = 0
    direction_eval = 0
    abs_pct_errors: list[float] = []
    band_hits = 0
    band_eval = 0
    attribution_counts: dict[str, int] = {}

    for item in items:
        settlement = item["settlement"]
        if settlement is None:
            open_count += 1
            if item["overdue"]:
                overdue_count += 1
            continue

        settled_count += 1
        attr = settlement["attribution"]
        attribution_counts[attr] = attribution_counts.get(attr, 0) + 1

        if settlement["direction_hit"] is not None:
            direction_eval += 1
            if settlement["direction_hit"]:
                direction_hits += 1

        if settlement["pct_error"] is not None:
            abs_pct_errors.append(abs(float(settlement["pct_error"])))

        if settlement["in_scenario_band"] is not None:
            band_eval += 1
            if settlement["in_scenario_band"]:
                band_hits += 1

    return {
        "total": total,
        "open_count": open_count,
        "settled_count": settled_count,
        "overdue_count": overdue_count,
        "direction_hit_rate": (direction_hits / direction_eval) if direction_eval > 0 else None,
        "mean_abs_pct_error": (
            (sum(abs_pct_errors) / len(abs_pct_errors)) if abs_pct_errors else None
        ),
        "band_hit_rate": (band_hits / band_eval) if band_eval > 0 else None,
        "attribution_counts": dict(sorted(attribution_counts.items())),
    }


def list_forecasts(
    store,
    *,
    owner: str,
    draft_id: str | None = None,
    symbol: str | None = None,
    status: str | None = None,
    limit: int = 100,
    as_of: str | None = None,
) -> dict[str, Any]:
    """List tenant-scoped forecasts and honest aggregate summary metrics."""
    clean_owner = _require_non_empty_text(owner, "owner", max_len=128)
    clean_draft_id: str | None = None
    if draft_id is not None:
        if not isinstance(draft_id, str):
            raise ValueError("draft_id must be a string or None")
        if draft_id.strip():
            clean_draft_id = _require_non_empty_text(draft_id, "draft_id", max_len=128)
    clean_symbol: str | None = None
    if symbol is not None:
        if not isinstance(symbol, str):
            raise ValueError("symbol must be a string or None")
        if symbol.strip():
            clean_symbol = _require_non_empty_text(symbol, "symbol", max_len=64)

    clean_status: str | None = None
    if status is not None:
        if not isinstance(status, str):
            raise ValueError("status must be 'open', 'settled', or None")
        lowered = status.strip().lower()
        if lowered and lowered != "all":
            if lowered not in {"open", "settled"}:
                raise ValueError(f"unsupported status filter: {status}")
            clean_status = lowered

    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > _MAX_LIMIT:
        raise ValueError(f"limit must be an integer between 1 and {_MAX_LIMIT}")

    today_iso = (
        datetime.now(UTC).date().isoformat()
        if as_of is None
        else _validate_iso_date(as_of, "as_of")
    )

    clauses = ["f.owner = ?"]
    params: list[Any] = [clean_owner]
    if clean_draft_id is not None:
        clauses.append("f.draft_id = ?")
        params.append(clean_draft_id)
    if clean_symbol is not None:
        clauses.append("f.symbol = ?")
        params.append(clean_symbol)

    where_sql = " AND ".join(clauses)
    query = f"{_SELECT_JOIN_SQL} WHERE {where_sql} ORDER BY f.created_at DESC, f.id DESC"

    with _connect(store) as conn:
        rows = conn.execute(query, params).fetchall()

    scoped_items = [_row_to_forecast(row, today_iso=today_iso) for row in rows]
    summary = _summarize_forecasts(scoped_items)

    if clean_status is not None:
        filtered_items = [item for item in scoped_items if item["status"] == clean_status]
    else:
        filtered_items = scoped_items

    return {
        "items": filtered_items[:limit],
        "summary": summary,
    }
