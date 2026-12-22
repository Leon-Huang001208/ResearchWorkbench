"""Personal SQLite state, position accounting & intraday alert cooldown in PIT lake.

Layering contract (docs/architecture/research-web/layer-boundaries.json):
- ZERO imports of ``app.research_web`` (strictly obeys ``research_engine_web_ratchet``).
- All SQLite writes acquire ``lake_write_lock`` from ``research_engine.ingest.lake_store``
  (POSIX exclusive ``flock`` + WorkDisk APFS UUID guard when targeting WorkDisk).
- Manages 3 dedicated tables inside PIT lake ``research.sqlite3``:
  1. ``personal_watchlist``: mixed watchlist (``stock``, ``index``, ``benchmark``, ``sector``)
     with ``target_buy_price``, ``alert_price``, and ``note``.
  2. ``portfolio_mandate_snapshots``: weekly weights history across the 7 standard model
     portfolios to compute real ``prev -> curr`` rebalance diffs.
  3. ``personal_preferences``: key-value JSON preferences (``default_mandate``,
     ``pinned_mandates``, ``enable_1430_push``, plus intraday alert cooldown state).
- Provides weighted-average-cost & partial-close aggregation over ``trade_decision_journal``
  (supporting explicit shares/amount or explicit equal-weight mode, live quote overlay,
  stop-loss safety cushion, sector concentration warnings, and archived closed trades with
  realized PnL%).
- Provides 60-minute intraday alert anti-spam cooldown state (bypassed ONLY when drawdown
  worsens by >= 2.0 percentage points or alert escalates to a hard stop breach).
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    lake_write_lock,
    normalize_canonical_symbol,
    utc_now_iso,
)

log = logging.getLogger(__name__)

VALID_WATCHLIST_ASSET_TYPES: frozenset[str] = frozenset({"stock", "index", "benchmark", "sector"})

VALID_MANDATE_IDS: tuple[str, ...] = (
    "macro_tactical",
    "all_weather",
    "global_multi_asset",
    "fixed_income_plus",
    "equity_mixed",
    "dividend_barbell",
    "sector_rotation",
)

DEFAULT_PREFERENCES: dict[str, Any] = {
    "default_mandate": "macro_tactical",
    "pinned_mandates": [
        "macro_tactical",
        "global_multi_asset",
        "all_weather",
        "sector_rotation",
    ],
    "enable_1430_push": True,
}

DEFAULT_ALERT_COOLDOWN_MINUTES = 60
ALERT_DRAWDOWN_BYPASS_PCT = 2.0
_ALERT_COOLDOWN_PREF_KEY = "intraday_alert_cooldown_state"

_HARD_STOP_LEVELS: frozenset[str] = frozenset(
    {
        "hard_stop",
        "hard_stop_breach",
        "stop_loss_breached",
        "breached",
        "high",
        "critical",
        "red",
    }
)

_WARNING_LEVELS: frozenset[str] = frozenset(
    {
        "warning",
        "approaching_stop",
        "near_stop",
        "stop_loss_warning",
        "medium",
        "amber",
        "orange",
    }
)

PERSONAL_STATE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS personal_watchlist (
    symbol TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    asset_type TEXT NOT NULL DEFAULT 'stock'
        CHECK (asset_type IN ('stock', 'index', 'benchmark', 'sector')),
    note TEXT NOT NULL DEFAULT '',
    target_buy_price REAL,
    alert_price REAL,
    added_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_personal_watchlist_type
    ON personal_watchlist(asset_type, added_at);

CREATE TABLE IF NOT EXISTS portfolio_mandate_snapshots (
    as_of_date TEXT NOT NULL,
    mandate_id TEXT NOT NULL,
    weights_json TEXT NOT NULL,
    regime TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    PRIMARY KEY (as_of_date, mandate_id)
);
CREATE INDEX IF NOT EXISTS idx_mandate_snap_id_date
    ON portfolio_mandate_snapshots(mandate_id, as_of_date DESC);

CREATE TABLE IF NOT EXISTS personal_preferences (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _resolve_lake_root(db_path: Path, lake_root: Path | None) -> Path:
    if lake_root is not None:
        return Path(lake_root)
    resolved = Path(db_path)
    if resolved.parent.name == "lake":
        return resolved.parent.parent
    return resolved.parent


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _normalize_watchlist_symbol(symbol: str, asset_type: str) -> str:
    raw = str(symbol or "").strip()
    if not raw:
        raise ValueError("watchlist_symbol_required")
    if asset_type == "stock":
        return normalize_canonical_symbol(raw)
    if asset_type == "sector":
        return raw
    # Index / benchmark: preserve Chinese labels, normalize ASCII codes/ids
    if re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ|SI)", raw, re.IGNORECASE):
        return raw.upper()
    if re.fullmatch(r"[A-Za-z0-9._^-]{1,32}", raw):
        return raw.upper()
    return raw


def _validate_asset_type(asset_type: str) -> str:
    val = str(asset_type or "").strip().lower()
    if val not in VALID_WATCHLIST_ASSET_TYPES:
        raise ValueError(f"invalid_watchlist_asset_type:{asset_type!r}")
    return val


def _validate_mandate_id(mandate_id: str) -> str:
    val = str(mandate_id or "").strip().lower()
    if val not in VALID_MANDATE_IDS:
        raise ValueError(f"invalid_mandate_id:{mandate_id!r}")
    return val


def _validate_optional_positive_price(value: Any, field_name: str) -> float | None:
    if value is None or value == "":
        return None
    num = _f(value)
    if num is None or num <= 0:
        raise ValueError(f"{field_name}_must_be_positive")
    return round(num, 4)


def _parse_iso_datetime(value: datetime | str | None) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if isinstance(value, str) and value.strip():
        parsed = datetime.fromisoformat(value.strip())
        return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
    return datetime.now(UTC)


def _ensure_tables_in_conn(conn: sqlite3.Connection) -> None:
    conn.executescript(PERSONAL_STATE_SCHEMA_SQL)


# ---------------------------------------------------------------------------
# Schema Initialization
# ---------------------------------------------------------------------------


def ensure_personal_state_tables(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Create the 3 personal state tables idempotently under ``lake_write_lock``."""
    resolved_db = Path(db_path)
    resolved_root = _resolve_lake_root(resolved_db, lake_root)
    with (
        lake_write_lock(resolved_root),
        connect_research(db_path=resolved_db, readonly=False) as conn,
    ):
        _ensure_tables_in_conn(conn)
        conn.commit()
    log.info("personal_state_tables_ensured db_path=%s", resolved_db)
    return {
        "ok": True,
        "db_path": str(resolved_db),
        "tables": [
            "personal_watchlist",
            "portfolio_mandate_snapshots",
            "personal_preferences",
        ],
    }


# ---------------------------------------------------------------------------
# 1. personal_watchlist CRUD
# ---------------------------------------------------------------------------


def upsert_watchlist_item(
    symbol: str,
    *,
    name: str = "",
    asset_type: str = "stock",
    note: str = "",
    target_buy_price: float | None = None,
    alert_price: float | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Insert or update an item in ``personal_watchlist`` under ``lake_write_lock``."""
    atype = _validate_asset_type(asset_type)
    sym = _normalize_watchlist_symbol(symbol, atype)
    target_px = _validate_optional_positive_price(target_buy_price, "target_buy_price")
    alert_px = _validate_optional_positive_price(alert_price, "alert_price")
    now = utc_now_iso()
    resolved_db = Path(db_path)
    resolved_root = _resolve_lake_root(resolved_db, lake_root)

    with (
        lake_write_lock(resolved_root),
        connect_research(db_path=resolved_db, readonly=False) as conn,
    ):
        _ensure_tables_in_conn(conn)
        existing = conn.execute(
            "SELECT added_at, name, note, target_buy_price, alert_price FROM personal_watchlist WHERE symbol = ?",
            (sym,),
        ).fetchone()
        added_at = str(existing["added_at"]) if existing else now
        eff_name = str(name).strip() or (str(existing["name"]) if existing else sym)
        eff_note = str(note).strip() if note else (str(existing["note"]) if existing else "")
        eff_target = (
            target_px
            if target_buy_price is not None
            else (_f(existing["target_buy_price"]) if existing else None)
        )
        eff_alert = (
            alert_px
            if alert_price is not None
            else (_f(existing["alert_price"]) if existing else None)
        )
        conn.execute(
            """
            INSERT INTO personal_watchlist (
                symbol, name, asset_type, note, target_buy_price, alert_price, added_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                name = excluded.name,
                asset_type = excluded.asset_type,
                note = excluded.note,
                target_buy_price = excluded.target_buy_price,
                alert_price = excluded.alert_price,
                updated_at = excluded.updated_at
            """,
            (sym, eff_name, atype, eff_note, eff_target, eff_alert, added_at, now),
        )
        conn.commit()
    log.info("personal_watchlist_upserted symbol=%s asset_type=%s", sym, atype)
    return {
        "symbol": sym,
        "name": eff_name,
        "asset_type": atype,
        "note": eff_note,
        "target_buy_price": eff_target,
        "alert_price": eff_alert,
        "added_at": added_at,
        "updated_at": now,
    }


def remove_watchlist_item(
    symbol: str,
    *,
    asset_type: str | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Delete an item from ``personal_watchlist`` under ``lake_write_lock``."""
    raw = str(symbol or "").strip()
    if not raw:
        raise ValueError("watchlist_symbol_required")
    candidates = {raw, raw.upper()}
    if asset_type:
        atype = _validate_asset_type(asset_type)
        candidates.add(_normalize_watchlist_symbol(raw, atype))
    else:
        try:
            candidates.add(normalize_canonical_symbol(raw))
        except ValueError:
            pass

    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return {"removed": False, "symbol": raw, "deleted_count": 0}
    resolved_root = _resolve_lake_root(resolved_db, lake_root)

    with (
        lake_write_lock(resolved_root),
        connect_research(db_path=resolved_db, readonly=False) as conn,
    ):
        _ensure_tables_in_conn(conn)
        placeholders = ",".join("?" for _ in candidates)
        cur = conn.execute(
            f"DELETE FROM personal_watchlist WHERE symbol IN ({placeholders})",
            tuple(sorted(candidates)),
        )
        deleted = int(cur.rowcount or 0)
        conn.commit()
    log.info("personal_watchlist_removed symbol=%s deleted=%d", raw, deleted)
    return {"removed": deleted > 0, "symbol": raw, "deleted_count": deleted}


def list_watchlist(
    *,
    asset_type: str | None = None,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """Read-only list of ``personal_watchlist`` items ordered by addition time."""
    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return []
    params: list[Any] = []
    where = ""
    if asset_type is not None:
        where = "WHERE asset_type = ?"
        params.append(_validate_asset_type(asset_type))
    with connect_research(db_path=resolved_db, readonly=True) as conn:
        if not _table_exists(conn, "personal_watchlist"):
            return []
        rows = conn.execute(
            f"""
            SELECT symbol, name, asset_type, note, target_buy_price, alert_price, added_at, updated_at
            FROM personal_watchlist
            {where}
            ORDER BY added_at ASC, symbol ASC
            """,
            params,
        ).fetchall()
    return [
        {
            "symbol": str(r["symbol"]),
            "name": str(r["name"] or r["symbol"]),
            "asset_type": str(r["asset_type"]),
            "note": str(r["note"] or ""),
            "target_buy_price": _f(r["target_buy_price"]),
            "alert_price": _f(r["alert_price"]),
            "added_at": str(r["added_at"]),
            "updated_at": str(r["updated_at"]),
        }
        for r in rows
    ]


def is_in_watchlist(
    symbol: str,
    *,
    asset_type: str | None = None,
    db_path: Path = DB_PATH,
) -> bool:
    """Return True if ``symbol`` exists in ``personal_watchlist``."""
    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return False
    raw = str(symbol or "").strip()
    if not raw:
        return False
    candidates = {raw, raw.upper()}
    if asset_type:
        candidates.add(_normalize_watchlist_symbol(raw, _validate_asset_type(asset_type)))
    else:
        try:
            candidates.add(normalize_canonical_symbol(raw))
        except ValueError:
            pass
    with connect_research(db_path=resolved_db, readonly=True) as conn:
        if not _table_exists(conn, "personal_watchlist"):
            return False
        placeholders = ",".join("?" for _ in candidates)
        row = conn.execute(
            f"SELECT 1 FROM personal_watchlist WHERE symbol IN ({placeholders}) LIMIT 1",
            tuple(sorted(candidates)),
        ).fetchone()
    return row is not None


def toggle_watchlist_item(
    symbol: str,
    *,
    name: str = "",
    asset_type: str = "stock",
    note: str = "",
    target_buy_price: float | None = None,
    alert_price: float | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Toggle watchlist membership for card button callbacks (``watch_toggle``)."""
    atype = _validate_asset_type(asset_type)
    sym = _normalize_watchlist_symbol(symbol, atype)
    if is_in_watchlist(sym, asset_type=atype, db_path=db_path):
        res = remove_watchlist_item(sym, asset_type=atype, db_path=db_path, lake_root=lake_root)
        return {
            "action": "removed",
            "in_watchlist": False,
            "symbol": sym,
            "deleted_count": res["deleted_count"],
            "item": None,
        }
    item = upsert_watchlist_item(
        sym,
        name=name,
        asset_type=atype,
        note=note,
        target_buy_price=target_buy_price,
        alert_price=alert_price,
        db_path=db_path,
        lake_root=lake_root,
    )
    return {
        "action": "added",
        "in_watchlist": True,
        "symbol": sym,
        "deleted_count": 0,
        "item": item,
    }


# ---------------------------------------------------------------------------
# 2. portfolio_mandate_snapshots & real prev -> curr Rebalance Diff
# ---------------------------------------------------------------------------


def save_mandate_snapshot(
    mandate_id: str,
    as_of_date: str,
    weights: Mapping[str, float],
    *,
    regime: str = "",
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Persist a dated model portfolio weight snapshot under ``lake_write_lock``."""
    mid = _validate_mandate_id(mandate_id)
    dt = str(as_of_date or "").strip()[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", dt):
        raise ValueError(f"invalid_as_of_date:{as_of_date!r}")
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("mandate_weights_required")
    clean_weights: dict[str, float] = {}
    for k, v in weights.items():
        num = _f(v)
        if num is None or num < 0:
            raise ValueError(f"invalid_mandate_weight:{k}={v!r}")
        clean_weights[str(k)] = round(num, 4)

    now = utc_now_iso()
    resolved_db = Path(db_path)
    resolved_root = _resolve_lake_root(resolved_db, lake_root)
    with (
        lake_write_lock(resolved_root),
        connect_research(db_path=resolved_db, readonly=False) as conn,
    ):
        _ensure_tables_in_conn(conn)
        conn.execute(
            """
            INSERT INTO portfolio_mandate_snapshots (
                as_of_date, mandate_id, weights_json, regime, created_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(as_of_date, mandate_id) DO UPDATE SET
                weights_json = excluded.weights_json,
                regime = excluded.regime,
                created_at = excluded.created_at
            """,
            (
                dt,
                mid,
                json.dumps(clean_weights, ensure_ascii=False, sort_keys=True),
                str(regime),
                now,
            ),
        )
        conn.commit()
    log.info("mandate_snapshot_saved mandate_id=%s as_of_date=%s", mid, dt)
    return {
        "as_of_date": dt,
        "mandate_id": mid,
        "weights": clean_weights,
        "regime": str(regime),
        "created_at": now,
    }


def get_latest_mandate_snapshot(
    mandate_id: str,
    *,
    before_date: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Load the latest stored snapshot for ``mandate_id`` (optionally strictly before ``before_date``)."""
    mid = _validate_mandate_id(mandate_id)
    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return None
    with connect_research(db_path=resolved_db, readonly=True) as conn:
        if not _table_exists(conn, "portfolio_mandate_snapshots"):
            return None
        if before_date:
            row = conn.execute(
                """
                SELECT as_of_date, mandate_id, weights_json, regime, created_at
                FROM portfolio_mandate_snapshots
                WHERE mandate_id = ? AND as_of_date < ?
                ORDER BY as_of_date DESC
                LIMIT 1
                """,
                (mid, str(before_date)[:10]),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT as_of_date, mandate_id, weights_json, regime, created_at
                FROM portfolio_mandate_snapshots
                WHERE mandate_id = ?
                ORDER BY as_of_date DESC
                LIMIT 1
                """,
                (mid,),
            ).fetchone()
    if row is None:
        return None
    return {
        "as_of_date": str(row["as_of_date"]),
        "mandate_id": str(row["mandate_id"]),
        "weights": json.loads(str(row["weights_json"])),
        "regime": str(row["regime"] or ""),
        "created_at": str(row["created_at"]),
    }


def list_mandate_snapshots(
    mandate_id: str,
    *,
    limit: int = 12,
    db_path: Path = DB_PATH,
) -> list[dict[str, Any]]:
    """List recent historical snapshots for ``mandate_id``, newest first."""
    mid = _validate_mandate_id(mandate_id)
    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return []
    with connect_research(db_path=resolved_db, readonly=True) as conn:
        if not _table_exists(conn, "portfolio_mandate_snapshots"):
            return []
        rows = conn.execute(
            """
            SELECT as_of_date, mandate_id, weights_json, regime, created_at
            FROM portfolio_mandate_snapshots
            WHERE mandate_id = ?
            ORDER BY as_of_date DESC
            LIMIT ?
            """,
            (mid, max(1, min(int(limit), 200))),
        ).fetchall()
    return [
        {
            "as_of_date": str(r["as_of_date"]),
            "mandate_id": str(r["mandate_id"]),
            "weights": json.loads(str(r["weights_json"])),
            "regime": str(r["regime"] or ""),
            "created_at": str(r["created_at"]),
        }
        for r in rows
    ]


def compute_mandate_rebalance_diff(
    mandate_id: str,
    current_weights: Mapping[str, float],
    *,
    as_of_date: str | None = None,
    prev_weights: Mapping[str, float] | None = None,
    db_path: Path = DB_PATH,
    tolerance_pct: float = 0.5,
) -> dict[str, Any]:
    """Compute real ``prev -> curr`` rebalance diffs using persisted weekly snapshots.

    Weight values can be either fractions (0..1) or percentages (0..100); if max <= 1.05
    they are automatically scaled to percentage points (0..100) for human-readable diffs.
    """
    mid = _validate_mandate_id(mandate_id)
    prev_date: str | None = None
    if prev_weights is None:
        snap = get_latest_mandate_snapshot(mid, before_date=as_of_date, db_path=db_path)
        if snap is not None:
            prev_weights = snap["weights"]
            prev_date = snap["as_of_date"]
        else:
            prev_weights = {}

    def _to_pct_map(raw: Mapping[str, float]) -> dict[str, float]:
        vals = {str(k): float(_f(v) or 0.0) for k, v in raw.items()}
        if not vals:
            return {}
        total = sum(vals.values())
        scale = 100.0 if (max(vals.values()) <= 1.05 and total <= 1.05) else 1.0
        return {k: round(v * scale, 2) for k, v in vals.items()}

    prev_pct = _to_pct_map(prev_weights)
    curr_pct = _to_pct_map(current_weights)
    all_keys = sorted(set(prev_pct) | set(curr_pct))

    items: list[dict[str, Any]] = []
    turnover_pct = 0.0
    for asset in all_keys:
        p = prev_pct.get(asset, 0.0)
        c = curr_pct.get(asset, 0.0)
        delta = round(c - p, 2)
        turnover_pct += abs(delta)
        if not prev_pct:
            action = "新建" if c > 0 else "维持"
        elif p == 0.0 and c >= tolerance_pct:
            action = "新建"
        elif c == 0.0 and p >= tolerance_pct:
            action = "清仓"
        elif delta >= tolerance_pct:
            action = "加仓"
        elif delta <= -tolerance_pct:
            action = "减仓"
        else:
            action = "维持"
        items.append(
            {
                "asset": asset,
                "prev_pct": p,
                "curr_pct": c,
                "delta_pct": delta,
                "action": action,
            }
        )

    items.sort(key=lambda x: (-x["curr_pct"], -abs(x["delta_pct"]), x["asset"]))
    return {
        "mandate_id": mid,
        "prev_as_of_date": prev_date,
        "curr_as_of_date": str(as_of_date)[:10] if as_of_date else None,
        "has_previous_snapshot": bool(prev_pct),
        "one_way_turnover_pct": round(turnover_pct / 2.0, 2),
        "items": items,
    }


# ---------------------------------------------------------------------------
# 3. personal_preferences CRUD
# ---------------------------------------------------------------------------


def get_preference(
    key: str,
    default: Any = None,
    *,
    db_path: Path = DB_PATH,
) -> Any:
    """Read a single preference value from ``personal_preferences``."""
    k = str(key or "").strip()
    if not k:
        raise ValueError("preference_key_required")
    fallback = DEFAULT_PREFERENCES.get(k, default) if default is None else default
    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return fallback
    with connect_research(db_path=resolved_db, readonly=True) as conn:
        if not _table_exists(conn, "personal_preferences"):
            return fallback
        row = conn.execute(
            "SELECT value_json FROM personal_preferences WHERE key = ? LIMIT 1",
            (k,),
        ).fetchone()
    if row is None:
        return fallback
    try:
        return json.loads(str(row["value_json"]))
    except (json.JSONDecodeError, TypeError):
        return fallback


def set_preference(
    key: str,
    value: Any,
    *,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Persist a JSON-serializable preference in ``personal_preferences`` under ``lake_write_lock``."""
    k = str(key or "").strip()
    if not k:
        raise ValueError("preference_key_required")
    if k == "default_mandate":
        value = _validate_mandate_id(str(value))
    elif k == "pinned_mandates":
        if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
            raise ValueError("pinned_mandates_must_be_list")
        validated = [_validate_mandate_id(str(item)) for item in value]
        deduped = list(dict.fromkeys(validated))
        if not 1 <= len(deduped) <= 7:
            raise ValueError("pinned_mandates_count_invalid")
        value = deduped
    elif k == "enable_1430_push" and not isinstance(value, bool):
        raise ValueError("enable_1430_push_must_be_bool")

    now = utc_now_iso()
    encoded = json.dumps(value, ensure_ascii=False)
    resolved_db = Path(db_path)
    resolved_root = _resolve_lake_root(resolved_db, lake_root)
    with (
        lake_write_lock(resolved_root),
        connect_research(db_path=resolved_db, readonly=False) as conn,
    ):
        _ensure_tables_in_conn(conn)
        conn.execute(
            """
            INSERT INTO personal_preferences (key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = excluded.updated_at
            """,
            (k, encoded, now),
        )
        conn.commit()
    log.info("personal_preference_updated key=%s", k)
    return {"key": k, "value": value, "updated_at": now}


def get_all_preferences(*, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Return merged default and persisted user preferences (excluding internal cooldown state)."""
    merged = dict(DEFAULT_PREFERENCES)
    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return merged
    with connect_research(db_path=resolved_db, readonly=True) as conn:
        if not _table_exists(conn, "personal_preferences"):
            return merged
        rows = conn.execute("SELECT key, value_json FROM personal_preferences").fetchall()
    for r in rows:
        k = str(r["key"])
        if k == _ALERT_COOLDOWN_PREF_KEY:
            continue
        try:
            merged[k] = json.loads(str(r["value_json"]))
        except (json.JSONDecodeError, TypeError):
            continue
    return merged


def get_default_mandate(*, db_path: Path = DB_PATH) -> str:
    val = str(
        get_preference("default_mandate", DEFAULT_PREFERENCES["default_mandate"], db_path=db_path)
    )
    return val if val in VALID_MANDATE_IDS else str(DEFAULT_PREFERENCES["default_mandate"])


def set_default_mandate(
    mandate_id: str,
    *,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    return set_preference("default_mandate", mandate_id, db_path=db_path, lake_root=lake_root)


def get_pinned_mandates(*, db_path: Path = DB_PATH) -> list[str]:
    val = get_preference("pinned_mandates", DEFAULT_PREFERENCES["pinned_mandates"], db_path=db_path)
    if isinstance(val, list) and val:
        valid = [str(x) for x in val if str(x) in VALID_MANDATE_IDS]
        if valid:
            return valid
    return list(DEFAULT_PREFERENCES["pinned_mandates"])


def set_pinned_mandates(
    mandate_ids: Sequence[str],
    *,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    return set_preference(
        "pinned_mandates", list(mandate_ids), db_path=db_path, lake_root=lake_root
    )


def is_1430_push_enabled(*, db_path: Path = DB_PATH) -> bool:
    return bool(get_preference("enable_1430_push", True, db_path=db_path))


def set_1430_push_enabled(
    enabled: bool,
    *,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    return set_preference("enable_1430_push", bool(enabled), db_path=db_path, lake_root=lake_root)


# ---------------------------------------------------------------------------
# 4. Weighted-Average-Cost & Partial-Close Position Aggregation
# ---------------------------------------------------------------------------


def parse_position_size_token(token: str) -> tuple[float | None, float | None]:
    """Parse optional share/amount token from ``/rwb buy`` or ``/rwb sell``.

    Returns ``(shares, amount_cny)``. Examples:
    - ``"100股"`` / ``"500"`` (when explicitly passed as size) -> ``(100.0, None)``
    - ``"5万"`` / ``"2.5万元"`` -> ``(None, 50000.0)`` / ``(None, 25000.0)``
    - ``"10000元"`` -> ``(None, 10000.0)``
    """
    raw = str(token or "").strip().replace(",", "")
    if not raw:
        return None, None
    m_wan = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:万元|万|w|W)", raw)
    if m_wan:
        val = float(m_wan.group(1)) * 10000.0
        return (None, round(val, 2)) if val > 0 else (None, None)
    m_yuan = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:元|块|cny|CNY)", raw)
    if m_yuan:
        val = float(m_yuan.group(1))
        return (None, round(val, 2)) if val > 0 else (None, None)
    m_shares = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:股|份|sh|SH)", raw)
    if m_shares:
        val = float(m_shares.group(1))
        return (round(val, 4), None) if val > 0 else (None, None)
    m_plain = re.fullmatch(r"\d+(?:\.\d+)?", raw)
    if m_plain:
        val = float(raw)
        return (round(val, 4), None) if val > 0 else (None, None)
    return None, None


def _extract_trade_fields(
    rec: Mapping[str, Any],
) -> tuple[float | None, float | None, float | None]:
    """Extract ``(price, shares, amount)`` from a ``trade_decision_journal`` row or dict."""
    snap = rec.get("snapshot_envelope")
    if snap is None and rec.get("snapshot_7d_json"):
        try:
            snap = json.loads(str(rec["snapshot_7d_json"]))
        except (json.JSONDecodeError, TypeError):
            snap = {}
    if not isinstance(snap, Mapping):
        snap = {}

    price = _f(
        rec.get("fill_price")
        or rec.get("price")
        or snap.get("fill_price")
        or snap.get("planned_price")
    )
    shares = _f(rec.get("shares") or snap.get("shares") or snap.get("quantity"))
    amount = _f(rec.get("amount") or snap.get("amount") or snap.get("notional_amount"))
    if shares is not None and shares <= 0:
        shares = None
    if amount is not None and amount <= 0:
        amount = None
    return price, shares, amount


def _classify_risk_light(stop_cushion_pct: float | None) -> str:
    if stop_cushion_pct is None:
        return "unknown"
    if stop_cushion_pct <= 0.0:
        return "red"
    if stop_cushion_pct < 3.0:
        return "amber"
    return "green"


def aggregate_journal_records(
    records: Sequence[Mapping[str, Any]],
    *,
    live_quotes: Mapping[str, Mapping[str, Any]] | None = None,
    asset_meta: Mapping[str, Mapping[str, Any]] | None = None,
    include_closed: bool = True,
) -> dict[str, Any]:
    """Pure chronological position aggregator with weighted-average cost & partial closes.

    Supports:
    - Multiple buys per symbol -> exact weighted-average cost.
    - Explicit shares/amount sizing OR implicit equal-weight mode (explicitly flagged).
    - Partial closes (reducing remaining shares while preserving avg cost and recording
      the realized slice in ``closed_trades``) and full closes (archiving to ``closed_trades``).
    - Live quote overlay for real-time unrealized PnL%, stop-loss safety cushion%, risk lights,
      and SW1 sector concentration warnings (> 40%).
    """
    ordered = sorted(
        (dict(r) for r in records),
        key=lambda r: (
            str(r.get("trade_date") or ""),
            str(r.get("created_at") or ""),
            int(r.get("_rowid") or 0),
            str(r.get("entry_id") or ""),
        ),
    )

    books: dict[str, dict[str, Any]] = {}
    closed_trades: list[dict[str, Any]] = []

    for rec in ordered:
        action = str(rec.get("action") or "").strip().lower()
        if action not in {"buy", "sell"}:
            continue
        sym_raw = str(rec.get("symbol") or "").strip()
        if not sym_raw:
            continue
        try:
            sym = normalize_canonical_symbol(sym_raw)
        except ValueError:
            sym = sym_raw

        trade_date = str(rec.get("trade_date") or "")[:10]
        entry_id = str(rec.get("entry_id") or "")
        framework_id = rec.get("framework_id")
        stop_px = _f(rec.get("stop_loss_price"))
        price, shares, amount = _extract_trade_fields(rec)

        state = books.setdefault(
            sym,
            {
                "symbol": sym,
                "open_qty": 0.0,
                "avg_cost": 0.0,
                "has_cost": False,
                "has_implicit_lot": False,
                "sized_by_amount": False,
                "stop_loss_price": None,
                "first_buy_date": "",
                "last_trade_date": "",
                "latest_entry_id": "",
                "framework_id": None,
                "buy_lots": 0,
                "partial_sells": 0,
            },
        )

        if action == "buy":
            if shares is not None:
                lot_qty = shares
            elif amount is not None and price and price > 0:
                lot_qty = amount / price
                state["sized_by_amount"] = True
            else:
                lot_qty = 1.0
                state["has_implicit_lot"] = True

            if price is not None and price > 0:
                if state["open_qty"] > 1e-9 and state["has_cost"]:
                    total_cost = state["open_qty"] * state["avg_cost"] + lot_qty * price
                    new_qty = state["open_qty"] + lot_qty
                    state["avg_cost"] = total_cost / new_qty
                    state["open_qty"] = new_qty
                else:
                    state["open_qty"] = state["open_qty"] + lot_qty
                    state["avg_cost"] = price
                    state["has_cost"] = True
            else:
                state["open_qty"] = state["open_qty"] + lot_qty

            if not state["first_buy_date"]:
                state["first_buy_date"] = trade_date
            state["last_trade_date"] = trade_date
            state["latest_entry_id"] = entry_id
            if framework_id:
                state["framework_id"] = str(framework_id)
            if stop_px is not None and stop_px > 0:
                state["stop_loss_price"] = stop_px
            state["buy_lots"] += 1

        elif action == "sell":
            if state["open_qty"] <= 1e-9:
                continue

            if shares is not None:
                sell_qty = min(shares, state["open_qty"])
            elif amount is not None and price and price > 0:
                sell_qty = min(amount / price, state["open_qty"])
            else:
                # Unspecified quantity on sell defaults to full close
                sell_qty = state["open_qty"]

            equal_weight = bool(state["has_implicit_lot"])
            avg_cost = (
                round(state["avg_cost"], 4) if state["has_cost"] and state["avg_cost"] > 0 else None
            )
            realized_pnl_pct: float | None = None
            realized_pnl_amount: float | None = None
            if price is not None and price > 0 and avg_cost and avg_cost > 0:
                realized_pnl_pct = round((price / avg_cost - 1.0) * 100.0, 2)
                if not equal_weight:
                    realized_pnl_amount = round((price - avg_cost) * sell_qty, 2)

            remaining = state["open_qty"] - sell_qty
            is_partial = remaining > 1e-6

            closed_trades.append(
                {
                    "symbol": sym,
                    "open_date": state["first_buy_date"],
                    "close_date": trade_date,
                    "avg_cost": avg_cost,
                    "close_price": round(price, 4) if price is not None else None,
                    "closed_shares": None if equal_weight else round(sell_qty, 4),
                    "closed_amount": (
                        None if equal_weight or price is None else round(sell_qty * price, 2)
                    ),
                    "realized_pnl_pct": realized_pnl_pct,
                    "realized_pnl_amount": realized_pnl_amount,
                    "equal_weight": equal_weight,
                    "partial_close": is_partial,
                    "entry_id": entry_id,
                    "framework_id": state["framework_id"],
                }
            )

            if is_partial:
                state["open_qty"] = remaining
                state["last_trade_date"] = trade_date
                state["partial_sells"] += 1
            else:
                # Full close: reset position book so re-entry starts cleanly
                state["open_qty"] = 0.0
                state["avg_cost"] = 0.0
                state["has_cost"] = False
                state["has_implicit_lot"] = False
                state["sized_by_amount"] = False
                state["stop_loss_price"] = None
                state["first_buy_date"] = ""
                state["last_trade_date"] = ""
                state["latest_entry_id"] = ""
                state["buy_lots"] = 0
                state["partial_sells"] = 0

    meta_map = asset_meta or {}
    quote_map = live_quotes or {}

    open_positions: list[dict[str, Any]] = []
    for sym, state in books.items():
        if state["open_qty"] <= 1e-9:
            continue
        equal_weight = bool(state["has_implicit_lot"])
        avg_cost = (
            round(state["avg_cost"], 4) if state["has_cost"] and state["avg_cost"] > 0 else None
        )
        rem_shares = None if equal_weight else round(state["open_qty"], 4)
        rem_amount = (
            None if (equal_weight or avg_cost is None) else round(state["open_qty"] * avg_cost, 2)
        )
        sizing_label = (
            "等权" if equal_weight else ("金额折算" if state["sized_by_amount"] else "实盘股数")
        )

        meta = meta_map.get(sym) or {}
        name = str(meta.get("name") or sym)
        sector = str(meta.get("sector_sw1") or "")

        q = quote_map.get(sym)
        if q is not None:
            curr_px = _f(q.get("price") or q.get("close"))
            day_chg = _f(
                q.get("change_pct") if q.get("change_pct") is not None else q.get("pct_chg")
            )
            px_as_of = str(q.get("as_of") or q.get("trade_date") or "") or None
            px_source = str(q.get("source") or "live")
        else:
            curr_px = _f(meta.get("latest_close"))
            day_chg = _f(meta.get("latest_pct_chg"))
            px_as_of = str(meta.get("latest_trade_date") or "") or None
            px_source = "lake" if curr_px is not None else "none"

        mkt_val = (
            round(state["open_qty"] * curr_px, 2)
            if (not equal_weight and curr_px is not None and curr_px > 0)
            else None
        )
        unrealized_pnl_pct = (
            round((curr_px / avg_cost - 1.0) * 100.0, 2)
            if (curr_px is not None and avg_cost and avg_cost > 0)
            else None
        )
        stop_px = _f(state["stop_loss_price"])
        stop_cushion_pct = (
            round((curr_px / stop_px - 1.0) * 100.0, 2)
            if (curr_px is not None and stop_px and stop_px > 0)
            else None
        )
        risk_light = _classify_risk_light(stop_cushion_pct)

        open_positions.append(
            {
                "symbol": sym,
                "name": name,
                "sector_sw1": sector,
                "avg_cost": avg_cost,
                "remaining_shares": rem_shares,
                "remaining_amount": rem_amount,
                "market_value": mkt_val,
                "equal_weight": equal_weight,
                "sizing_label": sizing_label,
                "stop_loss_price": stop_px,
                "current_price": round(curr_px, 4) if curr_px is not None else None,
                "day_change_pct": round(day_chg, 2) if day_chg is not None else None,
                "unrealized_pnl_pct": unrealized_pnl_pct,
                "stop_cushion_pct": stop_cushion_pct,
                "risk_light": risk_light,
                "first_buy_date": state["first_buy_date"],
                "last_trade_date": state["last_trade_date"],
                "latest_entry_id": state["latest_entry_id"],
                "framework_id": state["framework_id"],
                "buy_lots": state["buy_lots"],
                "partial_sells": state["partial_sells"],
                "price_as_of": px_as_of,
                "price_source": px_source,
            }
        )

    # Sort open positions by highest risk first (red -> amber -> green -> unknown), then cushion asc
    light_order = {"red": 0, "amber": 1, "green": 2, "unknown": 3}
    open_positions.sort(
        key=lambda p: (
            light_order.get(p["risk_light"], 9),
            p["stop_cushion_pct"] if p["stop_cushion_pct"] is not None else 9999.0,
            p["symbol"],
        )
    )

    # Enrich closed trades with display name if available
    for ct in closed_trades:
        meta = meta_map.get(ct["symbol"]) or {}
        ct["name"] = str(meta.get("name") or ct["symbol"])
    closed_trades.sort(key=lambda c: (c["close_date"], c["entry_id"]), reverse=True)

    # Portfolio summary metrics
    equal_weight_mode = any(p["equal_weight"] for p in open_positions)
    all_sized_with_val = bool(open_positions) and all(
        (not p["equal_weight"]) and p["remaining_amount"] is not None and p["remaining_amount"] > 0
        for p in open_positions
    )

    total_cost_amount: float | None = None
    total_market_value: float | None = None
    portfolio_pnl_pct: float | None = None
    today_pnl_pct: float | None = None

    if all_sized_with_val:
        total_cost_amount = round(sum(float(p["remaining_amount"]) for p in open_positions), 2)
        if all(p["market_value"] is not None for p in open_positions):
            total_market_value = round(sum(float(p["market_value"]) for p in open_positions), 2)
            if total_cost_amount > 0:
                portfolio_pnl_pct = round((total_market_value / total_cost_amount - 1.0) * 100.0, 2)
            day_items = [
                (float(p["market_value"]), float(p["day_change_pct"]))
                for p in open_positions
                if p["day_change_pct"] is not None
            ]
            if day_items and total_market_value and total_market_value > 0:
                today_pnl_pct = round(
                    sum(mv * dc for mv, dc in day_items) / sum(mv for mv, _ in day_items), 2
                )
    else:
        pnls = [
            p["unrealized_pnl_pct"] for p in open_positions if p["unrealized_pnl_pct"] is not None
        ]
        if pnls:
            portfolio_pnl_pct = round(sum(pnls) / len(pnls), 2)
        days = [p["day_change_pct"] for p in open_positions if p["day_change_pct"] is not None]
        if days:
            today_pnl_pct = round(sum(days) / len(days), 2)

    cushions = [p["stop_cushion_pct"] for p in open_positions if p["stop_cushion_pct"] is not None]
    min_cushion = min(cushions) if cushions else None
    if not open_positions:
        worst_light = "empty"
    elif any(p["risk_light"] == "red" for p in open_positions):
        worst_light = "red"
    elif any(p["risk_light"] == "amber" for p in open_positions):
        worst_light = "amber"
    elif any(p["risk_light"] == "green" for p in open_positions):
        worst_light = "green"
    else:
        worst_light = "unknown"

    # Sector concentration weights (> 40% warning)
    sector_totals: dict[str, float] = {}
    weight_denom = 0.0
    for p in open_positions:
        sec = p["sector_sw1"] or "未分类"
        w = (
            float(p["market_value"] or p["remaining_amount"] or 1.0)
            if not equal_weight_mode
            else 1.0
        )
        sector_totals[sec] = sector_totals.get(sec, 0.0) + w
        weight_denom += w
    sector_weights = (
        {
            sec: round(val / weight_denom * 100.0, 1)
            for sec, val in sorted(sector_totals.items(), key=lambda kv: -kv[1])
        }
        if weight_denom > 0
        else {}
    )
    concentration_warnings = [
        f"单行业集中度偏高：{sec} 占比 {pct:.1f}%（超过 40% 警戒线）"
        for sec, pct in sector_weights.items()
        if sec != "未分类" and pct > 40.0 and len(open_positions) >= 2
    ]

    return {
        "open_positions": open_positions,
        "closed_trades": closed_trades if include_closed else [],
        "summary": {
            "open_count": len(open_positions),
            "closed_count": len(closed_trades),
            "equal_weight_mode": equal_weight_mode,
            "portfolio_pnl_pct": portfolio_pnl_pct,
            "today_pnl_pct": today_pnl_pct,
            "min_stop_cushion_pct": min_cushion,
            "worst_risk_light": worst_light,
            "total_cost_amount": total_cost_amount,
            "total_market_value": total_market_value,
            "sector_weights": sector_weights,
            "concentration_warnings": concentration_warnings,
        },
    }


def aggregate_journal_positions(
    *,
    db_path: Path = DB_PATH,
    live_quotes: Mapping[str, Mapping[str, Any]] | None = None,
    include_closed: bool = True,
) -> dict[str, Any]:
    """Read ``trade_decision_journal`` from PIT SQLite and compute aggregated positions."""
    resolved_db = Path(db_path)
    if not resolved_db.is_file():
        return aggregate_journal_records([], live_quotes=live_quotes, include_closed=include_closed)

    with connect_research(db_path=resolved_db, readonly=True) as conn:
        if not _table_exists(conn, "trade_decision_journal"):
            return aggregate_journal_records(
                [], live_quotes=live_quotes, include_closed=include_closed
            )
        rows = conn.execute("""
            SELECT rowid AS _rowid, entry_id, symbol, action, trade_date,
                   framework_id, stop_loss_price, snapshot_7d_json, notes, created_at
            FROM trade_decision_journal
            WHERE action IN ('buy', 'sell')
            ORDER BY trade_date ASC, created_at ASC, rowid ASC
            """).fetchall()
        records = [dict(r) for r in rows]
        symbols = sorted({str(r["symbol"]) for r in records if r.get("symbol")})

        asset_meta: dict[str, dict[str, Any]] = {}
        has_dim = _table_exists(conn, "dim_assets")
        has_bars = _table_exists(conn, "bars_daily_raw")
        dim_cols = (
            {str(c["name"]) for c in conn.execute("PRAGMA table_info(dim_assets)").fetchall()}
            if has_dim
            else set()
        )
        bar_cols = (
            {str(c["name"]) for c in conn.execute("PRAGMA table_info(bars_daily_raw)").fetchall()}
            if has_bars
            else set()
        )

        for sym in symbols:
            info: dict[str, Any] = {"name": sym, "sector_sw1": ""}
            if has_dim:
                sec_col = "sector_sw1" if "sector_sw1" in dim_cols else "'' AS sector_sw1"
                drow = conn.execute(
                    f"SELECT name, {sec_col} FROM dim_assets WHERE symbol = ? LIMIT 1",
                    (sym,),
                ).fetchone()
                if drow:
                    if drow["name"]:
                        info["name"] = str(drow["name"])
                    info["sector_sw1"] = str(drow["sector_sw1"] or "")
            if has_bars:
                sel = "trade_date, close, pct_chg" if "pct_chg" in bar_cols else "trade_date, close"
                brows = conn.execute(
                    f"""
                    SELECT {sel}
                    FROM bars_daily_raw
                    WHERE symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 2
                    """,
                    (sym,),
                ).fetchall()
                if brows:
                    c0 = _f(brows[0]["close"])
                    pct0 = _f(brows[0]["pct_chg"]) if "pct_chg" in bar_cols else None
                    if pct0 is None and len(brows) >= 2:
                        c1 = _f(brows[1]["close"])
                        if c0 is not None and c1 and c1 > 0:
                            pct0 = round((c0 / c1 - 1.0) * 100.0, 2)
                    info["latest_close"] = c0
                    info["latest_pct_chg"] = pct0
                    info["latest_trade_date"] = str(brows[0]["trade_date"] or "")
            asset_meta[sym] = info

    return aggregate_journal_records(
        records,
        live_quotes=live_quotes,
        asset_meta=asset_meta,
        include_closed=include_closed,
    )


# ---------------------------------------------------------------------------
# 5. 60-Minute Intraday Alert Anti-Spam Cooldown State
# ---------------------------------------------------------------------------


def _normalize_alert_level(level: str) -> tuple[str, int]:
    raw = str(level or "").strip().lower()
    if raw in _HARD_STOP_LEVELS:
        return "hard_stop", 2
    if raw in _WARNING_LEVELS:
        return "warning", 1
    return raw or "warning", 1


def _load_cooldown_state(db_path: Path) -> dict[str, dict[str, Any]]:
    raw = get_preference(_ALERT_COOLDOWN_PREF_KEY, {}, db_path=db_path)
    if not isinstance(raw, dict):
        return {}
    return {str(k): dict(v) for k, v in raw.items() if isinstance(v, dict)}


def _save_cooldown_state(
    state: dict[str, dict[str, Any]],
    *,
    db_path: Path,
    lake_root: Path | None,
) -> None:
    set_preference(_ALERT_COOLDOWN_PREF_KEY, state, db_path=db_path, lake_root=lake_root)


def should_emit_intraday_alert(
    symbol: str,
    alert_level: str,
    *,
    drawdown_pct: float | None = None,
    now: datetime | str | None = None,
    cooldown_minutes: int = DEFAULT_ALERT_COOLDOWN_MINUTES,
    drawdown_bypass_pct: float = ALERT_DRAWDOWN_BYPASS_PCT,
    db_path: Path = DB_PATH,
    record_if_allowed: bool = True,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Evaluate 60-minute anti-spam cooldown for an intraday stop-loss/risk alert.

    Rules:
    - Same symbol within ``cooldown_minutes`` (default 60) is suppressed UNLESS:
      1. ``alert_level`` escalates to a hard stop breach (rank 1 -> rank 2), OR
      2. ``drawdown_pct`` worsens by ``>= drawdown_bypass_pct`` (default 2.0 percentage points;
         more negative means worse, e.g. ``-3.0 -> -5.1`` worsens by ``2.1%``).
    - When ``record_if_allowed=True`` and allowed, persists updated state under ``lake_write_lock``.
    """
    sym_raw = str(symbol or "").strip()
    if not sym_raw:
        raise ValueError("alert_symbol_required")
    try:
        sym = normalize_canonical_symbol(sym_raw)
    except ValueError:
        sym = sym_raw.upper()

    norm_level, level_rank = _normalize_alert_level(alert_level)
    curr_dt = _parse_iso_datetime(now)
    curr_dd = _f(drawdown_pct)
    cooldown_sec = max(1, int(cooldown_minutes)) * 60

    state = _load_cooldown_state(Path(db_path))
    prev = state.get(sym)

    should_send = True
    bypassed = False
    reason = "new_alert"
    remaining_s = 0.0

    if prev is not None:
        prev_dt = _parse_iso_datetime(prev.get("last_sent_at"))
        elapsed_s = max(0.0, (curr_dt - prev_dt).total_seconds())
        prev_rank = int(prev.get("level_rank") or 1)
        prev_dd = _f(prev.get("drawdown_pct"))

        if elapsed_s >= cooldown_sec:
            should_send = True
            reason = "cooldown_expired"
        elif level_rank > prev_rank and norm_level == "hard_stop":
            should_send = True
            bypassed = True
            reason = "escalated_to_hard_stop"
        elif (
            curr_dd is not None
            and prev_dd is not None
            and (prev_dd - curr_dd) >= float(drawdown_bypass_pct)
        ):
            should_send = True
            bypassed = True
            reason = "drawdown_worsened_ge_2pct"
        else:
            should_send = False
            reason = "cooldown_active"
            remaining_s = round(max(0.0, cooldown_sec - elapsed_s), 1)

    if should_send and record_if_allowed:
        state[sym] = {
            "symbol": sym,
            "alert_level": norm_level,
            "level_rank": level_rank,
            "drawdown_pct": curr_dd,
            "last_sent_at": curr_dt.isoformat(),
        }
        _save_cooldown_state(state, db_path=Path(db_path), lake_root=lake_root)

    return {
        "symbol": sym,
        "alert_level": norm_level,
        "should_send": should_send,
        "suppressed": not should_send,
        "bypassed_cooldown": bypassed,
        "reason": reason,
        "cooldown_remaining_seconds": remaining_s,
    }


def filter_intraday_alerts_with_cooldown(
    alerts: Sequence[Mapping[str, Any]],
    *,
    now: datetime | str | None = None,
    cooldown_minutes: int = DEFAULT_ALERT_COOLDOWN_MINUTES,
    drawdown_bypass_pct: float = ALERT_DRAWDOWN_BYPASS_PCT,
    db_path: Path = DB_PATH,
    record_sent: bool = True,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Filter a batch of alert dicts using the 60-minute anti-spam cooldown state."""
    curr_dt = _parse_iso_datetime(now)
    emit: list[dict[str, Any]] = []
    suppressed: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []

    for item in alerts:
        sym = str(item.get("symbol") or "").strip()
        if not sym:
            continue
        level = str(
            item.get("alert_level") or item.get("severity") or item.get("type") or "warning"
        )
        dd = _f(
            item.get("drawdown_pct")
            if item.get("drawdown_pct") is not None
            else (
                item.get("stop_cushion_pct")
                if item.get("stop_cushion_pct") is not None
                else item.get("day_change_pct")
            )
        )
        decision = should_emit_intraday_alert(
            sym,
            level,
            drawdown_pct=dd,
            now=curr_dt,
            cooldown_minutes=cooldown_minutes,
            drawdown_bypass_pct=drawdown_bypass_pct,
            db_path=db_path,
            record_if_allowed=record_sent,
            lake_root=lake_root,
        )
        decisions.append(decision)
        enriched = {**dict(item), "cooldown_decision": decision}
        if decision["should_send"]:
            emit.append(enriched)
        else:
            suppressed.append(enriched)

    return {
        "emit": emit,
        "suppressed": suppressed,
        "decisions": decisions,
    }


def reset_intraday_alert_cooldown(
    symbol: str | None = None,
    *,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
) -> dict[str, Any]:
    """Clear cooldown state for one symbol or all symbols under ``lake_write_lock``."""
    resolved_db = Path(db_path)
    state = _load_cooldown_state(resolved_db)
    if symbol is None:
        cleared = len(state)
        _save_cooldown_state({}, db_path=resolved_db, lake_root=lake_root)
        return {"cleared": cleared, "symbol": None}

    raw = str(symbol).strip()
    try:
        sym = normalize_canonical_symbol(raw)
    except ValueError:
        sym = raw.upper()
    existed = sym in state or raw in state
    state.pop(sym, None)
    state.pop(raw, None)
    _save_cooldown_state(state, db_path=resolved_db, lake_root=lake_root)
    return {"cleared": 1 if existed else 0, "symbol": sym}


__all__ = [
    "ALERT_DRAWDOWN_BYPASS_PCT",
    "DEFAULT_ALERT_COOLDOWN_MINUTES",
    "DEFAULT_PREFERENCES",
    "PERSONAL_STATE_SCHEMA_SQL",
    "VALID_MANDATE_IDS",
    "VALID_WATCHLIST_ASSET_TYPES",
    "aggregate_journal_positions",
    "aggregate_journal_records",
    "compute_mandate_rebalance_diff",
    "ensure_personal_state_tables",
    "filter_intraday_alerts_with_cooldown",
    "get_all_preferences",
    "get_default_mandate",
    "get_latest_mandate_snapshot",
    "get_pinned_mandates",
    "get_preference",
    "is_1430_push_enabled",
    "is_in_watchlist",
    "list_mandate_snapshots",
    "list_watchlist",
    "parse_position_size_token",
    "remove_watchlist_item",
    "reset_intraday_alert_cooldown",
    "save_mandate_snapshot",
    "set_1430_push_enabled",
    "set_default_mandate",
    "set_pinned_mandates",
    "set_preference",
    "should_emit_intraday_alert",
    "toggle_watchlist_item",
    "upsert_watchlist_item",
]
