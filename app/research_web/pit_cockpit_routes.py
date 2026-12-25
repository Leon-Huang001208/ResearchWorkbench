"""Read/write API routes for the Research Workbench PIT Alpha Cockpit (`#/market?view=cockpit`).

Pure-stdlib SQLite (`mode=ro` for reads, POSIX `fcntl.flock` + WorkDisk APFS UUID guard for writes).
Zero top-level or runtime imports from `research_engine` so Clean Web Wheel installs remain isolated.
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

import bisect
import errno
import json
import math
import os
import plistlib
import sqlite3
import statistics
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

import fastapi
from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.observability import get_logger

from .analytics_drawdown import MAX_DRAWDOWN
from .datahub import pit_facade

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


def _normalize_symbol(raw: str, *, strict: bool = False) -> str:
    from core.symbols import normalize_pit_symbol

    return normalize_pit_symbol(raw, strict=strict)


def _validate_iso_date(raw: str) -> str:
    from core.pit_time import validate_iso_date

    return validate_iso_date(raw)


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def _safe_json_dict(raw: Any) -> dict[str, Any]:
    parsed = _safe_json_loads(raw, {})
    return parsed if isinstance(parsed, dict) else {}


def _num_sort_key(val: Any) -> tuple[bool, float]:
    if val is None or val == "":
        return (False, 0.0)
    try:
        return (True, float(val))
    except (TypeError, ValueError):
        return (False, 0.0)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    return {str(c["name"]) for c in conn.execute(f"PRAGMA table_info({table_name})").fetchall()}


def _to_float(val: Any) -> float | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _round_float(val: Any, digits: int = 2) -> float | None:
    num = _to_float(val)
    return round(num, digits) if num is not None else None


_MACRO_PULSE_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("CN_BOND_10Y", "中债10Y收益率", "rates", "%"),
    ("CN_BOND_30Y", "中债30Y收益率", "rates", "%"),
    ("CN_BOND_10Y_2Y", "中债10Y-2Y利差", "rates", "%"),
    ("CN_US_10Y_SPREAD", "中美10Y利差", "rates", "%"),
    ("US_HY_CREDIT_OAS", "美高收益信用利差", "risk", "%"),
    ("US_VIX_INDEX", "VIX恐慌指数", "risk", ""),
    ("CN_M1_M2_SCISSORS", "M1-M2剪刀差", "liquidity", "%"),
    ("CN_MARGIN_BALANCE_TOTAL_YI", "两融余额", "liquidity", "亿元"),
    ("HK_SOUTHBOUND_NET_BUY", "南向资金净买入", "liquidity", "亿元"),
)

_CNE6_CORE_STYLES: tuple[tuple[str, str], ...] = (
    ("size", "市值 (Size)"),
    ("midcap", "中盘 (MidCap)"),
    ("momentum", "动量 (Momentum)"),
    ("btop", "价值 (BTOP)"),
    ("value", "价值 (Value)"),
    ("earnyild", "盈利收益 (EarnYield)"),
    ("dividend_yield", "股息率 (Dividend)"),
    ("growth", "成长 (Growth)"),
    ("profitability", "盈利质量 (Profit)"),
    ("beta", "贝塔 (Beta)"),
    ("resvol", "波动率 (ResVol)"),
    ("volatility", "波动率 (Volatility)"),
    ("liquidity", "流动性 (Liquidity)"),
    ("leverage", "杠杆 (Leverage)"),
    ("short_term_reversal", "短期反转 (STRev)"),
)

_REGIME_TO_LEGACY: dict[str, str] = {
    "bull_main_wave": "bull",
    "bubble_overheat": "bull",
    "bull": "bull",
    "rebound_rotation": "range",
    "range_chop": "range",
    "sideways_rotation": "range",
    "range": "range",
    "bear_defensive": "bear",
    "bear": "bear",
}

_SW1_TO_CITIC_NAME: dict[str, str] = {
    "家用电器": "家电",
    "纺织服饰": "纺织服装",
    "医药生物": "医药",
    "公用事业": "电力及公用事业",
    "房地产": "地产",
    "社会服务": "消费者服务",
    "建筑材料": "建材",
    "建筑装饰": "建筑",
    "电力设备": "电力设备及新能源",
    "非银金融": "非银",
    "机械设备": "机械",
}


def _compound_return_pct(daily_returns: list[float]) -> float | None:
    if not daily_returns:
        return None
    acc = 1.0
    for r in daily_returns:
        acc *= 1.0 + r
    if not math.isfinite(acc):
        return None
    return round((acc - 1.0) * 100.0, 2)


def _read_macro_pit_pulse(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read local PIT macro pulse series (latest value, deltas, 60D/250D series)."""
    if not _table_exists(conn, "macro_series_pit"):
        return {"available": False, "as_of_date": None, "series": {}}
    cols = _table_columns(conn, "macro_series_pit")
    has_freq = "frequency" in cols
    select_sql = (
        "SELECT business_date, value, frequency FROM macro_series_pit"
        if has_freq
        else "SELECT business_date, value, NULL AS frequency FROM macro_series_pit"
    )
    series: dict[str, dict[str, Any]] = {}
    as_of_date: str | None = None
    for sid, label, group, unit in _MACRO_PULSE_SPECS:
        rows = conn.execute(
            f"{select_sql} WHERE series_id = ? AND value IS NOT NULL ORDER BY business_date DESC LIMIT 250",
            (sid,),
        ).fetchall()
        if not rows:
            continue
        pts: list[dict[str, Any]] = []
        freq = "daily"
        for r in reversed(rows):
            fv = _to_float(r["value"])
            if fv is None:
                continue
            pts.append({"date": str(r["business_date"]), "value": round(fv, 4)})
            if r["frequency"]:
                freq = str(r["frequency"])
        if not pts:
            continue
        latest_dt = pts[-1]["date"]
        latest_val = pts[-1]["value"]
        if as_of_date is None or latest_dt > as_of_date:
            as_of_date = latest_dt
        prev_val = pts[-2]["value"] if len(pts) >= 2 else None
        delta_1p = round(latest_val - prev_val, 4) if prev_val is not None else None
        delta_20p = round(latest_val - pts[-21]["value"], 4) if len(pts) > 20 else None
        series[sid] = {
            "series_id": sid,
            "label": label,
            "group": group,
            "unit": unit,
            "frequency": freq,
            "latest_date": latest_dt,
            "latest_value": latest_val,
            "prev_value": prev_val,
            "delta": delta_1p,
            "delta_20d": delta_20p,
            "series_60d": pts[-60:],
            "series_250d": pts,
        }
    return {
        "available": bool(series),
        "as_of_date": as_of_date,
        "series": series,
    }


def _read_cne6_style_pulse(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read Barra CNE6 core style factor 5D / 20D / 60D compounded returns."""
    if not _table_exists(conn, "cne6_risk_daily"):
        return {"available": False, "as_of_date": None, "factors": []}
    date_rows = conn.execute(
        "SELECT DISTINCT trade_date FROM cne6_risk_daily ORDER BY trade_date DESC LIMIT 60"
    ).fetchall()
    if not date_rows:
        return {"available": False, "as_of_date": None, "factors": []}
    latest_dt = str(date_rows[0]["trade_date"])
    min_dt = str(date_rows[-1]["trade_date"])
    rows = conn.execute(
        """
        SELECT trade_date, factor_name, factor_return
        FROM cne6_risk_daily
        WHERE trade_date >= ?
          AND factor_name NOT LIKE 'ind_%'
          AND factor_name != 'country'
        ORDER BY trade_date ASC
        """,
        (min_dt,),
    ).fetchall()
    by_factor: dict[str, list[float]] = {}
    for r in rows:
        fname = str(r["factor_name"] or "").strip()
        fval = _to_float(r["factor_return"])
        if not fname or fval is None:
            continue
        by_factor.setdefault(fname, []).append(fval)

    if not by_factor:
        return {"available": False, "as_of_date": None, "factors": []}

    core_map = dict(_CNE6_CORE_STYLES)
    selected_names = [name for name, _ in _CNE6_CORE_STYLES if name in by_factor]
    if not selected_names:
        selected_names = sorted(by_factor.keys())

    factors: list[dict[str, Any]] = []
    for fname in selected_names:
        rets = by_factor[fname]
        factors.append(
            {
                "factor_name": fname,
                "label": core_map.get(fname, fname),
                "ret_5d_pct": _compound_return_pct(rets[-5:]) if len(rets) >= 5 else None,
                "ret_20d_pct": _compound_return_pct(rets[-20:]) if len(rets) >= 20 else None,
                "ret_60d_pct": _compound_return_pct(rets[-60:]) if len(rets) >= 60 else None,
            }
        )
    return {
        "available": bool(factors),
        "as_of_date": latest_dt,
        "factors": factors,
    }


def _compute_pattern_status(
    *,
    oos_is_win_rate: float | None,
    oos_out_win_rate: float | None,
    oos_stability_pass: bool,
) -> Literal["GREEN", "YELLOW", "RED"]:
    delta = (
        (oos_out_win_rate - oos_is_win_rate)
        if (oos_is_win_rate is not None and oos_out_win_rate is not None)
        else 0.0
    )
    if not oos_stability_pass and delta <= -0.10:
        return "RED"
    if not oos_stability_pass:
        return "YELLOW"
    return "GREEN"


def _extract_regime_win_rate(
    regime_matrix: dict[str, Any],
    *,
    current_regime: str | None,
    legacy_regime: str | None,
) -> float | None:
    if not regime_matrix:
        return None
    candidates: list[str] = []
    for raw in (
        current_regime,
        legacy_regime,
        _REGIME_TO_LEGACY.get((current_regime or "").lower()),
    ):
        if raw and raw not in candidates:
            candidates.append(raw)
    lower_map = {str(k).lower(): v for k, v in regime_matrix.items()}
    for key in candidates:
        entry = regime_matrix.get(key)
        if entry is None:
            entry = lower_map.get(key.lower())
        if entry is None:
            continue
        direct = _to_float(entry)
        if direct is not None:
            return round(direct, 4)
        if isinstance(entry, dict):
            for field in ("win_20d", "win_rate_20d", "win_60d", "win_rate_60d", "win_rate"):
                fv = _to_float(entry.get(field))
                if fv is not None:
                    return round(fv, 4)
    return None


def _compute_industry_quadrant(
    ret_20d: float | None,
    ret_60d: float | None,
) -> str | None:
    if ret_20d is None or ret_60d is None:
        return None
    if ret_20d > 0 and ret_60d > 0:
        return "主升强势"
    if ret_20d > 0 and ret_60d <= 0:
        return "超跌反弹"
    if ret_20d <= 0 and ret_60d > 0:
        return "高位回撤"
    return "弱势寻底"


def _resolve_stock_sw1_industry(
    conn: sqlite3.Connection,
    symbol: str,
    *,
    has_ind_member: bool,
    has_dim_sector_sw1: bool,
    ind_member_cols: set[str] | None = None,
) -> str | None:
    if has_ind_member:
        cols = (
            ind_member_cols
            if ind_member_cols is not None
            else _table_columns(conn, "industry_membership_pit")
        )
        row = None
        if "taxonomy" in cols and "index_code" in cols:
            row = conn.execute(
                """
                SELECT industry_name
                FROM industry_membership_pit
                WHERE symbol = ?
                  AND industry_name IS NOT NULL AND industry_name != ''
                  AND (UPPER(COALESCE(taxonomy, '')) LIKE 'SW%' OR index_code LIKE '801%')
                ORDER BY effective_from DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        elif "taxonomy" in cols:
            row = conn.execute(
                """
                SELECT industry_name
                FROM industry_membership_pit
                WHERE symbol = ?
                  AND industry_name IS NOT NULL AND industry_name != ''
                  AND UPPER(COALESCE(taxonomy, '')) LIKE 'SW%'
                ORDER BY effective_from DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT industry_name
                FROM industry_membership_pit
                WHERE symbol = ? AND industry_name IS NOT NULL AND industry_name != ''
                ORDER BY effective_from DESC
                LIMIT 1
                """,
                (symbol,),
            ).fetchone()
        if row and row["industry_name"]:
            return str(row["industry_name"]).strip()
    if has_dim_sector_sw1:
        row = conn.execute(
            "SELECT sector_sw1 FROM dim_assets WHERE symbol = ? AND asset_type = 'stock' LIMIT 1",
            (symbol,),
        ).fetchone()
        if row and row["sector_sw1"]:
            val = str(row["sector_sw1"]).strip()
            if val:
                return val
    return None


def _empty_portfolio_summary() -> dict[str, Any]:
    return {
        "open_total_position_pct": 0.0,
        "target_equity_budget_pct": None,
        "budget_gap_pct": None,
        "total_stop_risk_pct": 0.0,
        "near_stop_count": 0,
        "logic_alert_count": 0,
        "veto_open_count": 0,
        "max_single_position_pct": 0.0,
        "top_industries": [],
        "top_themes": [],
        "behavior_audit": {
            "avg_post_exit_20d_pct": None,
            "missed_gain_count": 0,
            "avg_stop_breach_extra_dd_pct": None,
            "stop_breach_count": 0,
            "skip_count": 0,
            "skip_avg_20d_ret_pct": None,
        },
        "framework_attribution": [],
    }


def _read_target_equity_budget_pct(conn: sqlite3.Connection) -> float | None:
    if not _table_exists(conn, "macro_allocation_signals"):
        return None
    sig_cols = _table_columns(conn, "macro_allocation_signals")
    select_cols = ["trade_date"]
    for col in (
        "signals_json",
        "regime_label",
        "equity_weight",
        "bond_weight",
        "gold_weight",
        "cash_weight",
    ):
        if col in sig_cols:
            select_cols.append(col)
    sig = conn.execute(
        f"SELECT {', '.join(select_cols)} FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
    ).fetchone()
    if sig is None:
        return None
    meta_schedule = _safe_json_dict(sig["signals_json"]) if "signals_json" in sig_cols else {}
    db_weights = {
        "equity_weight": sig["equity_weight"] if "equity_weight" in sig_cols else None,
        "bond_weight": sig["bond_weight"] if "bond_weight" in sig_cols else None,
        "gold_weight": sig["gold_weight"] if "gold_weight" in sig_cols else None,
        "cash_weight": sig["cash_weight"] if "cash_weight" in sig_cols else None,
    }
    alloc = _derive_asset_allocation(
        profile="aggressive",
        meta_schedule=meta_schedule,
        db_weights=db_weights,
    )
    return _round_float(alloc.get("equity_pct"), 1)


def _compute_portfolio_summary(
    entries: list[dict[str, Any]],
    *,
    target_equity_budget_pct: float | None,
    latest_vetoed_symbols: set[str],
) -> dict[str, Any]:
    if not entries:
        summary = _empty_portfolio_summary()
        summary["target_equity_budget_pct"] = target_equity_budget_pct
        if target_equity_budget_pct is not None:
            summary["budget_gap_pct"] = round(0.0 - target_equity_budget_pct, 2)
        return summary

    open_entries = [e for e in entries if str(e.get("status") or "").upper() != "CLOSED"]
    open_positions = [
        float(e["position_size_pct"])
        for e in open_entries
        if _to_float(e.get("position_size_pct")) is not None
    ]
    open_total_position_pct = round(float(sum(open_positions)), 2)
    max_single_position_pct = round(float(max(open_positions)), 2) if open_positions else 0.0
    budget_gap_pct = (
        round(open_total_position_pct - target_equity_budget_pct, 2)
        if target_equity_budget_pct is not None
        else None
    )

    stop_risks = [
        float(e["single_trade_risk_pct"])
        for e in open_entries
        if _to_float(e.get("single_trade_risk_pct")) is not None
    ]
    total_stop_risk_pct = round(float(sum(stop_risks)), 2)

    near_stop_count = sum(
        1
        for e in open_entries
        if _to_float(e.get("distance_to_stop_pct")) is not None
        and float(e["distance_to_stop_pct"]) <= 3.0
    )
    logic_alert_count = sum(
        1
        for e in open_entries
        if isinstance(e.get("logic_alert"), dict)
        and str(e["logic_alert"].get("tone") or "").lower() in {"danger", "warning"}
    )
    veto_open_count = sum(
        1
        for e in open_entries
        if bool(e.get("veto_triggered_at_entry"))
        or str(e.get("symbol") or "") in latest_vetoed_symbols
    )

    ind_agg: dict[str, dict[str, Any]] = {}
    theme_agg: dict[str, dict[str, Any]] = {}
    for e in open_entries:
        pos = _to_float(e.get("position_size_pct")) or 0.0
        risk = _to_float(e.get("single_trade_risk_pct")) or 0.0
        ind_name = str(e.get("sw1_industry") or "").strip()
        if ind_name:
            bucket = ind_agg.setdefault(ind_name, {"name": ind_name, "weight_pct": 0.0, "count": 0})
            bucket["weight_pct"] = round(bucket["weight_pct"] + pos, 2)
            bucket["count"] += 1

        ll = e.get("logic_link")
        if isinstance(ll, dict) and ll.get("theme_slug"):
            tslug = str(ll["theme_slug"]).strip()
            tname = str(ll.get("theme_name") or tslug).strip()
            tb = theme_agg.setdefault(
                tslug,
                {
                    "theme_slug": tslug,
                    "theme_name": tname,
                    "weight_pct": 0.0,
                    "stop_risk_pct": 0.0,
                    "count": 0,
                    "alert": False,
                },
            )
            tb["weight_pct"] = round(tb["weight_pct"] + pos, 2)
            tb["stop_risk_pct"] = round(tb["stop_risk_pct"] + risk, 2)
            tb["count"] += 1
            tb["alert"] = tb["weight_pct"] > 30.0 or tb["stop_risk_pct"] > 4.0

    top_industries = sorted(
        ind_agg.values(),
        key=lambda x: (-x["weight_pct"], -x["count"], x["name"]),
    )[:3]
    top_themes = sorted(
        theme_agg.values(),
        key=lambda x: (-x["weight_pct"], -x["stop_risk_pct"], -x["count"], x["theme_slug"]),
    )[:5]

    post_exit_vals = [
        float(e["post_exit_20d_ret_pct"])
        for e in entries
        if str(e.get("status") or "").upper() == "CLOSED"
        and _to_float(e.get("post_exit_20d_ret_pct")) is not None
    ]
    stop_breach_vals = [
        float(e["stop_breach_extra_dd_pct"])
        for e in entries
        if _to_float(e.get("stop_breach_extra_dd_pct")) is not None
    ]
    skip_entries = [e for e in entries if str(e.get("action") or "").lower() == "skip"]
    skip_20d_vals = [
        float(e["subsequent_ret_20d_pct"])
        for e in skip_entries
        if _to_float(e.get("subsequent_ret_20d_pct")) is not None
    ]
    behavior_audit = {
        "avg_post_exit_20d_pct": (
            round(sum(post_exit_vals) / len(post_exit_vals), 2) if post_exit_vals else None
        ),
        "missed_gain_count": sum(1 for v in post_exit_vals if v > 0.0),
        "avg_stop_breach_extra_dd_pct": (
            round(sum(stop_breach_vals) / len(stop_breach_vals), 2) if stop_breach_vals else None
        ),
        "stop_breach_count": len(stop_breach_vals),
        "skip_count": len(skip_entries),
        "skip_avg_20d_ret_pct": (
            round(sum(skip_20d_vals) / len(skip_20d_vals), 2) if skip_20d_vals else None
        ),
    }

    fw_buckets: dict[str, dict[str, Any]] = {}
    for e in entries:
        fid = str(e.get("framework_id") or "").strip() or "unassigned"
        b = fw_buckets.setdefault(
            fid,
            {
                "framework_id": fid,
                "count": 0,
                "closed_count": 0,
                "pnls": [],
                "alphas": [],
            },
        )
        b["count"] += 1
        if str(e.get("status") or "").upper() == "CLOSED":
            b["closed_count"] += 1
            pnl = _to_float(e.get("realized_pnl_pct"))
            if pnl is not None:
                b["pnls"].append(pnl)
        ba = e.get("beta_alpha")
        if isinstance(ba, dict):
            alpha = _to_float(ba.get("alpha_return_pct"))
            if alpha is not None:
                b["alphas"].append(alpha)

    framework_attribution: list[dict[str, Any]] = []
    for fid, b in fw_buckets.items():
        pnls: list[float] = b["pnls"]
        alphas: list[float] = b["alphas"]
        framework_attribution.append(
            {
                "framework_id": fid,
                "count": b["count"],
                "closed_count": b["closed_count"],
                "win_rate_pct": (
                    round(sum(1 for p in pnls if p > 0.0) / len(pnls) * 100.0, 1) if pnls else None
                ),
                "avg_pnl_pct": round(sum(pnls) / len(pnls), 2) if pnls else None,
                "avg_alpha_pct": round(sum(alphas) / len(alphas), 2) if alphas else None,
            }
        )
    framework_attribution.sort(key=lambda x: (-x["count"], x["framework_id"]))

    return {
        "open_total_position_pct": open_total_position_pct,
        "target_equity_budget_pct": target_equity_budget_pct,
        "budget_gap_pct": budget_gap_pct,
        "total_stop_risk_pct": total_stop_risk_pct,
        "near_stop_count": near_stop_count,
        "logic_alert_count": logic_alert_count,
        "veto_open_count": veto_open_count,
        "max_single_position_pct": max_single_position_pct,
        "top_industries": top_industries,
        "top_themes": top_themes,
        "behavior_audit": behavior_audit,
        "framework_attribution": framework_attribution,
    }


_DEFENSIVE_SHIELD_KEYWORDS = (
    "bond_gold",
    "crisis_shield",
    "all_weather",
    "bond_shield",
    "危机避险",
    "宏观全天候",
    "债金",
)


def _compute_decay_light(
    *,
    oos_cagr: float | None,
    oos_sharpe: float | None,
    oos_max_dd: float | None,
    is_max_dd: float | None,
    audit_ok: bool,
    framework_id: str = "",
    school: str = "",
    risk_archetype: str | None = None,
) -> tuple[str, float, str]:
    cagr = float(oos_cagr) if oos_cagr is not None else 0.0
    sharpe = float(oos_sharpe) if oos_sharpe is not None else 0.0
    oos_dd = float(oos_max_dd) if oos_max_dd is not None else 0.0
    is_dd = float(is_max_dd) if is_max_dd is not None else (oos_dd or -10.0)
    abs_oos_dd = abs(oos_dd)
    dd_ratio = abs_oos_dd / max(abs(is_dd), 5.0)
    arch = risk_archetype
    if arch not in {"defensive_shield", "equity_offensive"}:
        blob = f"{framework_id} {school}".lower()
        arch = (
            "defensive_shield"
            if any(kw in blob for kw in _DEFENSIVE_SHIELD_KEYWORDS)
            else "equity_offensive"
        )
    if arch == "defensive_shield":
        if not audit_ok or sharpe < 0.0 or cagr <= -2.0 or abs_oos_dd > 16.0:
            return (
                "RED_SUSPEND",
                0.0,
                "【债金防御红灯】避险保护失效（负夏普或回撤 >16%），强制归零切换纯现金货币基金",
            )
        if sharpe < 0.30 or cagr <= 0.0 or abs_oos_dd > 12.0:
            return (
                "YELLOW_DECAY_WATCH",
                0.5,
                "【债金防御黄灯】绝对收益动能偏弱或回撤超 12%，防御预算降权 50% 并增配现金",
            )
        return (
            "GREEN_HEALTHY",
            1.0,
            "【债金防御绿灯】低回撤正夏普避险有效，维持全额防御/危机盾预算",
        )
    if not audit_ok or sharpe < 0.05 or cagr <= -3.0 or abs_oos_dd > 35.0:
        return (
            "RED_SUSPEND",
            0.0,
            "【权益进攻红灯】触发红灯停用：建议权重降至 0% 并切换现金/国债黄金盾，复核因子/逻辑是否结构性失效",
        )
    if (
        sharpe < 0.35
        or cagr <= 0.0
        or abs_oos_dd > 28.0
        or (abs_oos_dd > 18.0 and dd_ratio >= 1.45)
    ):
        return (
            "YELLOW_DECAY_WATCH",
            0.5,
            "【权益进攻黄灯】触发黄灯衰减观察：建议风险预算降权 50%，持续观察近 60 日样本外修复情况",
        )
    return (
        "GREEN_HEALTHY",
        1.0,
        "【权益进攻绿灯】绿灯健康：维持 Meta-Regime 正常动态风险预算",
    )


def _derive_asset_allocation(
    *,
    profile: Literal["aggressive", "balanced"],
    meta_schedule: dict[str, Any],
    db_weights: dict[str, float | None] | None = None,
) -> dict[str, Any]:
    profiles_map = meta_schedule.get("profiles")
    if isinstance(profiles_map, dict) and isinstance(profiles_map.get(profile), dict):
        chosen = profiles_map[profile]
        return {
            "profile": profile,
            "equity_pct": round(float(chosen.get("equity_pct", 0.0)), 1),
            "bond_pct": round(float(chosen.get("bond_pct", 0.0)), 1),
            "gold_pct": round(float(chosen.get("gold_pct", 0.0)), 1),
            "cash_pct": round(float(chosen.get("cash_pct", 0.0)), 1),
            "risk_multiplier": float(
                chosen.get("risk_multiplier", 1.0 if profile == "aggressive" else 0.7)
            ),
        }

    risk_mult = 1.0 if profile == "aggressive" else 0.70

    if isinstance(db_weights, dict):
        w_eq = db_weights.get("equity_weight")
        w_bd = db_weights.get("bond_weight")
        w_au = db_weights.get("gold_weight")
        w_cs = db_weights.get("cash_weight")
        if any(x is not None for x in (w_eq, w_bd, w_au, w_cs)):
            raw_eq = max(0.0, float(w_eq or 0.0))
            raw_bd = max(0.0, float(w_bd or 0.0))
            raw_au = max(0.0, float(w_au or 0.0))
            raw_cs = max(0.0, float(w_cs or 0.0))
            total_raw = raw_eq + raw_bd + raw_au + raw_cs
            scale = 100.0 if total_raw <= 1.5 else 1.0
            base_eq = raw_eq * scale
            base_bd = raw_bd * scale
            base_au = raw_au * scale
            base_cs = raw_cs * scale
            if profile == "aggressive":
                eq_pct = round(base_eq, 1)
                bd_pct = round(base_bd, 1)
                au_pct = round(base_au, 1)
                cs_pct = round(max(0.0, 100.0 - eq_pct - bd_pct - au_pct), 1)
            else:
                target_eq = base_eq * risk_mult
                delta_eq = max(0.0, base_eq - target_eq)
                shield_sum = base_bd + base_au + base_cs
                if shield_sum > 0:
                    grow = (shield_sum + delta_eq) / shield_sum
                    bd_pct = round(base_bd * grow, 1)
                    au_pct = round(base_au * grow, 1)
                else:
                    bd_pct = round(base_bd, 1)
                    au_pct = round(base_au, 1)
                eq_pct = round(target_eq, 1)
                cs_pct = round(max(0.0, 100.0 - eq_pct - bd_pct - au_pct), 1)
            return {
                "profile": profile,
                "equity_pct": eq_pct,
                "bond_pct": bd_pct,
                "gold_pct": au_pct,
                "cash_pct": cs_pct,
                "risk_multiplier": risk_mult,
            }

    raw_active = meta_schedule.get("active_frameworks") or []
    active_sum = sum(
        max(0.0, float(fw.get("suggested_weight") or 0.0))
        for fw in raw_active
        if isinstance(fw, dict)
    )
    if active_sum <= 0.0:
        cash_shield = float(meta_schedule.get("cash_and_shield_weight", 1.0))
        active_sum = max(0.0, min(1.0, 1.0 - cash_shield))
    equity_weight = round(min(1.0, active_sum * risk_mult), 4)
    shield_weight = max(0.0, round(1.0 - equity_weight, 4))

    bond_pct = round(shield_weight * 55.0, 1)
    gold_pct = round(shield_weight * 25.0, 1)
    cash_pct = round(max(0.0, 100.0 - round(equity_weight * 100.0, 1) - bond_pct - gold_pct), 1)
    equity_pct = round(100.0 - bond_pct - gold_pct - cash_pct, 1)
    return {
        "profile": profile,
        "equity_pct": equity_pct,
        "bond_pct": bond_pct,
        "gold_pct": gold_pct,
        "cash_pct": cash_pct,
        "risk_multiplier": risk_mult,
    }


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

    market_state: dict[str, Any] = {}
    meta_schedule: dict[str, Any] = {}
    db_weights: dict[str, float | None] | None = None
    veto_summary: dict[str, Any] = {"trade_date": None, "veto_count": 0, "items": []}
    frameworks: list[dict[str, Any]] = []
    patterns_summary = {"total": 0, "green": 0, "yellow": 0, "red": 0}
    macro_pit_pulse: dict[str, Any] = {"available": False, "as_of_date": None, "series": {}}
    cne6_style_pulse: dict[str, Any] = {"available": False, "as_of_date": None, "factors": []}

    try:
        with _open_ro(db_path) as conn:
            if _table_exists(conn, "market_regime_daily"):
                reg = conn.execute(
                    "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if reg is not None:
                    reg_cols = set(reg.keys())
                    reg_det = (
                        _safe_json_dict(reg["details_json"]) if "details_json" in reg_cols else {}
                    )
                    raw_idx_scores = reg_det.get("index_trend_scores")
                    index_trend_scores: dict[str, float] = {}
                    if isinstance(raw_idx_scores, dict):
                        for sym_k, score_v in raw_idx_scores.items():
                            fv = _to_float(score_v)
                            if fv is not None:
                                index_trend_scores[str(sym_k)] = round(fv, 2)

                    def _pick_reg_float(
                        col_name: str, det_key: str, digits: int = 2
                    ) -> float | None:
                        raw_v = (
                            reg[col_name]
                            if col_name in reg_cols and reg[col_name] is not None
                            else reg_det.get(det_key)
                        )
                        return _round_float(raw_v, digits)

                    hyst_raw = reg_det.get("hysteresis_confirm_days")
                    if hyst_raw is None and "hysteresis_confirm_days" in reg_cols:
                        hyst_raw = reg["hysteresis_confirm_days"]
                    hyst_f = _to_float(hyst_raw)
                    hysteresis_confirm_days = int(hyst_f) if hyst_f is not None else None

                    market_state = {
                        "as_of_date": str(reg["trade_date"]),
                        "regime_label": str(reg["regime_label"]),
                        "trend_score": reg["trend_score"],
                        "fan_rotation_speed": reg["fan_rotation_speed"],
                        "bubble_temp_score": reg["bubble_temp_score"],
                        "growth_vs_value_20d": reg["growth_vs_value_20d"],
                        "sentiment_phase": reg["sentiment_phase"],
                        "breadth_score": _pick_reg_float("breadth_score", "breadth_score", 2),
                        "money_effect_score": _pick_reg_float(
                            "money_effect_score", "money_effect_score", 2
                        ),
                        "large_vs_small_20d": _pick_reg_float(
                            "large_vs_small_20d", "large_vs_small_20d", 2
                        ),
                        "multi_idx_above_ma20_ratio": _pick_reg_float(
                            "multi_idx_above_ma20_ratio", "multi_idx_above_ma20_ratio", 4
                        ),
                        "multi_idx_above_ma60_ratio": _pick_reg_float(
                            "multi_idx_above_ma60_ratio", "multi_idx_above_ma60_ratio", 4
                        ),
                        "hysteresis_confirm_days": hysteresis_confirm_days,
                        "index_trend_scores": index_trend_scores,
                    }

            if _table_exists(conn, "macro_allocation_signals"):
                sig_cols = {
                    str(c["name"])
                    for c in conn.execute("PRAGMA table_info(macro_allocation_signals)").fetchall()
                }
                select_cols = ["trade_date", "signals_json"]
                for col in (
                    "regime_label",
                    "equity_weight",
                    "bond_weight",
                    "gold_weight",
                    "cash_weight",
                ):
                    if col in sig_cols:
                        select_cols.append(col)
                sig = conn.execute(
                    f"SELECT {', '.join(select_cols)} FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if sig is not None:
                    if sig["signals_json"]:
                        parsed = _safe_json_loads(sig["signals_json"], {})
                        if isinstance(parsed, dict):
                            meta_schedule = parsed
                    meta_schedule.setdefault("signal_trade_date", str(sig["trade_date"]))
                    if (
                        "regime_label" in sig_cols
                        and sig["regime_label"]
                        and not meta_schedule.get("regime_headline")
                    ):
                        meta_schedule["regime_headline"] = str(sig["regime_label"])
                    db_weights = {
                        "equity_weight": (
                            sig["equity_weight"] if "equity_weight" in sig_cols else None
                        ),
                        "bond_weight": sig["bond_weight"] if "bond_weight" in sig_cols else None,
                        "gold_weight": sig["gold_weight"] if "gold_weight" in sig_cols else None,
                        "cash_weight": sig["cash_weight"] if "cash_weight" in sig_cols else None,
                    }

            if _table_exists(conn, "veto_flags_daily"):
                latest_veto_dt_row = conn.execute(
                    "SELECT MAX(trade_date) AS dt FROM veto_flags_daily"
                ).fetchone()
                latest_veto_dt = latest_veto_dt_row["dt"] if latest_veto_dt_row else None
                if latest_veto_dt:
                    cnt_row = conn.execute(
                        "SELECT COUNT(*) AS cnt FROM veto_flags_daily WHERE trade_date = ? AND is_vetoed = 1",
                        (latest_veto_dt,),
                    ).fetchone()
                    veto_count = int(cnt_row["cnt"]) if cnt_row else 0
                    has_dim = _table_exists(conn, "dim_assets")
                    if has_dim:
                        v_rows = conn.execute(
                            """
                            SELECT v.symbol, COALESCE(d.name, v.symbol) AS name, v.trade_date, v.veto_reasons_json
                            FROM veto_flags_daily v
                            LEFT JOIN dim_assets d ON d.symbol = v.symbol AND d.asset_type = 'stock'
                            WHERE v.trade_date = ? AND v.is_vetoed = 1
                            ORDER BY v.symbol ASC
                            LIMIT 12
                            """,
                            (latest_veto_dt,),
                        ).fetchall()
                    else:
                        v_rows = conn.execute(
                            """
                            SELECT symbol, symbol AS name, trade_date, veto_reasons_json
                            FROM veto_flags_daily
                            WHERE trade_date = ? AND is_vetoed = 1
                            ORDER BY symbol ASC
                            LIMIT 12
                            """,
                            (latest_veto_dt,),
                        ).fetchall()
                    veto_items = []
                    for r in v_rows:
                        reasons = _safe_json_loads(r["veto_reasons_json"], [])
                        if not isinstance(reasons, list):
                            reasons = [str(reasons)] if reasons else []
                        veto_items.append(
                            {
                                "symbol": str(r["symbol"]),
                                "name": str(r["name"]),
                                "trade_date": str(r["trade_date"]),
                                "reasons": [str(x) for x in reasons],
                            }
                        )
                    veto_summary = {
                        "trade_date": str(latest_veto_dt),
                        "veto_count": veto_count,
                        "items": veto_items,
                    }

            if _table_exists(conn, "framework_backtest_ledgers"):
                fw_rows = conn.execute("""
                    SELECT framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd,
                           quant_audit_pass, details_json
                    FROM framework_backtest_ledgers
                    ORDER BY as_of_date DESC, rowid DESC
                    """).fetchall()
                seen_frameworks: set[str] = set()
                for r in fw_rows:
                    fid = str(r["framework_id"])
                    if fid in seen_frameworks:
                        continue
                    seen_frameworks.add(fid)
                    det = _safe_json_dict(r["details_json"])
                    if not det.get("selected_evergreen", False):
                        continue
                    oos_cagr = float(r["oos_cagr"]) if r["oos_cagr"] is not None else None
                    oos_sharpe = float(r["oos_sharpe"]) if r["oos_sharpe"] is not None else None
                    oos_dd = float(r["oos_max_dd"]) if r["oos_max_dd"] is not None else None
                    is_metrics = _safe_json_dict(det.get("is_metrics"))
                    is_dd = is_metrics.get("max_dd_pct")
                    audit_ok = bool(r["quant_audit_pass"])
                    light, weight_mult, action = _compute_decay_light(
                        oos_cagr=oos_cagr,
                        oos_sharpe=oos_sharpe,
                        oos_max_dd=oos_dd,
                        is_max_dd=float(is_dd) if is_dd is not None else None,
                        audit_ok=audit_ok,
                        framework_id=fid,
                        school=str(det.get("school") or ""),
                        risk_archetype=det.get("risk_archetype"),
                    )
                    with_ks = _safe_json_dict(det.get("with_kill_switch"))
                    always_in = _safe_json_dict(det.get("always_invested"))
                    ab = _safe_json_dict(det.get("kill_switch_ablation"))
                    dd_ref = (
                        float(is_dd)
                        if is_dd is not None
                        else (oos_dd if oos_dd is not None else -10.0)
                    )
                    dd_ratio = round(abs(oos_dd or 0.0) / max(abs(dd_ref), 5.0), 2)
                    cash_ratio_raw = det.get("cash_period_ratio_pct")
                    if cash_ratio_raw is None:
                        cash_ratio_raw = with_ks.get("cash_period_ratio_pct")
                    if cash_ratio_raw is None:
                        cash_ratio_raw = ab.get("cash_period_ratio_pct")
                    cash_period_ratio_pct = _round_float(cash_ratio_raw, 2)

                    ks_cagr = _to_float(with_ks.get("cagr_pct"))
                    ks_dd = _to_float(with_ks.get("max_dd_pct"))
                    ks_calmar = _to_float(with_ks.get("calmar"))
                    if (
                        ks_calmar is None
                        and ks_cagr is not None
                        and ks_dd is not None
                        and abs(ks_dd) > 0
                    ):
                        ks_calmar = round(ks_cagr / abs(ks_dd), 2)
                    elif ks_calmar is not None:
                        ks_calmar = round(ks_calmar, 2)

                    frameworks.append(
                        {
                            "framework_id": fid,
                            "name": str(det.get("name") or fid),
                            "school": str(det.get("school") or ""),
                            "as_of_date": str(r["as_of_date"]),
                            "status": light,
                            "recommended_weight_multiplier": weight_mult,
                            "action": action,
                            "quant_audit_pass": audit_ok,
                            "oos_cagr_pct": round(oos_cagr, 2) if oos_cagr is not None else None,
                            "oos_sharpe": round(oos_sharpe, 2) if oos_sharpe is not None else None,
                            "oos_max_dd_pct": round(oos_dd, 2) if oos_dd is not None else None,
                            "is_max_dd_pct": round(float(is_dd), 2) if is_dd is not None else None,
                            "dd_breach_ratio": dd_ratio,
                            "kill_switch_rule": det.get("kill_switch_rule") or "",
                            "cash_period_ratio_pct": cash_period_ratio_pct,
                            "with_kill_switch": {
                                "cagr_pct": with_ks.get("cagr_pct"),
                                "sharpe": with_ks.get("sharpe"),
                                "max_dd_pct": with_ks.get("max_dd_pct"),
                                "calmar": ks_calmar,
                            },
                            "always_invested": {
                                "cagr_pct": always_in.get("cagr_pct"),
                                "sharpe": always_in.get("sharpe"),
                                "max_dd_pct": always_in.get("max_dd_pct"),
                            },
                            "dd_reduction_pct": ab.get("dd_reduction_pct"),
                        }
                    )
                frameworks.sort(
                    key=lambda item: _num_sort_key(item.get("oos_sharpe")),
                    reverse=True,
                )

            if _table_exists(conn, "pattern_probability_cards"):
                pat_rows = conn.execute(
                    "SELECT oos_is_win_rate, oos_out_win_rate, oos_stability_pass FROM pattern_probability_cards"
                ).fetchall()
                p_green = p_yellow = p_red = 0
                for p in pat_rows:
                    is_w = float(p["oos_is_win_rate"]) if p["oos_is_win_rate"] is not None else None
                    out_w = (
                        float(p["oos_out_win_rate"]) if p["oos_out_win_rate"] is not None else None
                    )
                    stable = bool(p["oos_stability_pass"])
                    delta = (out_w - is_w) if (is_w is not None and out_w is not None) else 0.0
                    if not stable and delta <= -0.10:
                        p_red += 1
                    elif not stable:
                        p_yellow += 1
                    else:
                        p_green += 1
                patterns_summary = {
                    "total": len(pat_rows),
                    "green": p_green,
                    "yellow": p_yellow,
                    "red": p_red,
                }

            macro_pit_pulse = _read_macro_pit_pulse(conn)
            cne6_style_pulse = _read_cne6_style_pulse(conn)
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_overview_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "profile": profile,
        }

    asset_allocation = _derive_asset_allocation(
        profile=profile,
        meta_schedule=meta_schedule,
        db_weights=db_weights,
    )
    profiles_map = meta_schedule.get("profiles")
    raw_profile = profiles_map.get(profile) if isinstance(profiles_map, dict) else None
    prof_entry = raw_profile if isinstance(raw_profile, dict) else {}
    active_fws = (
        prof_entry.get("active_frameworks")
        if isinstance(prof_entry.get("active_frameworks"), list)
        else (meta_schedule.get("active_frameworks") or [])
    )
    dormant_fws = (
        prof_entry.get("dormant_frameworks")
        if isinstance(prof_entry.get("dormant_frameworks"), list)
        else (meta_schedule.get("dormant_frameworks") or [])
    )
    headline = str(prof_entry.get("regime_headline") or meta_schedule.get("regime_headline") or "")
    cash_shield_w = (
        prof_entry.get("cash_and_shield_weight")
        if prof_entry.get("cash_and_shield_weight") is not None
        else meta_schedule.get("cash_and_shield_weight")
    )
    decay_summary = {
        "frameworks_total": len(frameworks),
        "frameworks_green": sum(1 for x in frameworks if x["status"] == "GREEN_HEALTHY"),
        "frameworks_yellow": sum(1 for x in frameworks if x["status"] == "YELLOW_DECAY_WATCH"),
        "frameworks_red": sum(1 for x in frameworks if x["status"] == "RED_SUSPEND"),
        "patterns_total": patterns_summary["total"],
        "patterns_green": patterns_summary["green"],
        "patterns_yellow": patterns_summary["yellow"],
        "patterns_red": patterns_summary["red"],
    }

    return {
        "available": True,
        "generated_at": _utc_now_iso(),
        "profile": profile,
        "market_state": market_state,
        "allocation": {
            "profile": profile,
            "regime_headline": headline,
            "cash_and_shield_weight": cash_shield_w,
            "asset_bar": asset_allocation,
            "active_frameworks": active_fws,
            "dormant_frameworks": dormant_fws,
        },
        "veto_summary": veto_summary,
        "decay_monitor": {
            "summary": decay_summary,
            "frameworks": frameworks,
            "patterns_summary": patterns_summary,
        },
        "macro_pit_pulse": macro_pit_pulse,
        "cne6_style_pulse": cne6_style_pulse,
        "intake_summary": _read_intake_summary(lake_root),
    }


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

    current_regime_label: str | None = None
    legacy_regime: str | None = None
    all_patterns: list[dict[str, Any]] = []

    try:
        with _open_ro(db_path) as conn:
            if _table_exists(conn, "market_regime_daily"):
                reg_cols = _table_columns(conn, "market_regime_daily")
                reg_sql = (
                    "SELECT regime_label, details_json FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                    if "details_json" in reg_cols
                    else "SELECT regime_label, NULL AS details_json FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                )
                reg = conn.execute(reg_sql).fetchone()
                if reg is not None and reg["regime_label"]:
                    current_regime_label = str(reg["regime_label"])
                    reg_det = _safe_json_dict(reg["details_json"])
                    if reg_det.get("legacy_regime"):
                        legacy_regime = str(reg_det["legacy_regime"])

            if not _table_exists(conn, "pattern_probability_cards"):
                return {
                    "available": True,
                    "current_regime_label": current_regime_label,
                    "summary": empty_summary,
                    "total": 0,
                    "patterns": [],
                }

            pat_cols = _table_columns(conn, "pattern_probability_cards")
            desired_cols = (
                "pattern_id",
                "pattern_name",
                "category",
                "direction",
                "sample_count",
                "win_rate_5d",
                "win_rate_20d",
                "win_rate_60d",
                "payoff_ratio",
                "expectancy",
                "barrier_success_prob",
                "oos_is_win_rate",
                "oos_out_win_rate",
                "oos_stability_pass",
                "regime_matrix_json",
            )
            select_exprs = [col if col in pat_cols else f"NULL AS {col}" for col in desired_cols]
            rows = conn.execute(
                f"SELECT {', '.join(select_exprs)} FROM pattern_probability_cards"
            ).fetchall()

            for r in rows:
                pid = str(r["pattern_id"])
                pname = str(r["pattern_name"] or pid)
                cat = str(r["category"] or "")
                direction = str(r["direction"] or "")
                sample_f = _to_float(r["sample_count"])
                sample_count = int(sample_f) if sample_f is not None else 0
                is_w = _to_float(r["oos_is_win_rate"])
                out_w = _to_float(r["oos_out_win_rate"])
                stable = bool(r["oos_stability_pass"])
                st = _compute_pattern_status(
                    oos_is_win_rate=is_w,
                    oos_out_win_rate=out_w,
                    oos_stability_pass=stable,
                )
                reg_matrix = _safe_json_dict(r["regime_matrix_json"])
                curr_reg_win = _extract_regime_win_rate(
                    reg_matrix,
                    current_regime=current_regime_label,
                    legacy_regime=legacy_regime,
                )
                all_patterns.append(
                    {
                        "pattern_id": pid,
                        "pattern_name": pname,
                        "category": cat,
                        "direction": direction,
                        "sample_count": sample_count,
                        "is_small_sample": sample_count < 30,
                        "win_rate_5d": _round_float(r["win_rate_5d"], 4),
                        "win_rate_20d": _round_float(r["win_rate_20d"], 4),
                        "win_rate_60d": _round_float(r["win_rate_60d"], 4),
                        "payoff_ratio": _round_float(r["payoff_ratio"], 3),
                        "expectancy": _round_float(r["expectancy"], 4),
                        "barrier_success_prob": _round_float(r["barrier_success_prob"], 4),
                        "oos_is_win_rate": round(is_w, 4) if is_w is not None else None,
                        "oos_out_win_rate": round(out_w, 4) if out_w is not None else None,
                        "oos_stability_pass": stable,
                        "current_regime_label": current_regime_label,
                        "current_regime_win_rate": curr_reg_win,
                        "status": st,
                    }
                )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_patterns_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "current_regime_label": None,
            "summary": empty_summary,
            "total": 0,
            "patterns": [],
        }

    summary = {
        "total": len(all_patterns),
        "green": sum(1 for x in all_patterns if x["status"] == "GREEN"),
        "yellow": sum(1 for x in all_patterns if x["status"] == "YELLOW"),
        "red": sum(1 for x in all_patterns if x["status"] == "RED"),
    }

    q_norm = (q or "").strip().lower()
    filtered = [
        item
        for item in all_patterns
        if (not status or item["status"] == status)
        and (
            not q_norm
            or q_norm in item["pattern_id"].lower()
            or q_norm in item["pattern_name"].lower()
            or q_norm in item["category"].lower()
        )
    ]
    status_order = {"GREEN": 0, "YELLOW": 1, "RED": 2}
    filtered.sort(
        key=lambda item: (
            status_order.get(item["status"], 3),
            (
                -_num_sort_key(item.get("expectancy"))[1]
                if _num_sort_key(item.get("expectancy"))[0]
                else 1e9
            ),
            item["pattern_id"],
        )
    )
    return {
        "available": True,
        "current_regime_label": current_regime_label,
        "summary": summary,
        "total": len(filtered),
        "patterns": filtered,
    }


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

    factors: list[dict[str, Any]] = []
    categories: set[str] = set()
    try:
        with _open_ro(db_path) as conn:
            if not _table_exists(conn, "quant_factor_catalog"):
                return {"available": True, "factors": [], "categories": [], "total": 0}
            rows = conn.execute("""
                SELECT factor_id, factor_name, category, formula_desc,
                       oos_ic, oos_rank_ic, oos_icir, quant_audit_status, updated_at, metadata_json
                FROM quant_factor_catalog
                """).fetchall()
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_factors_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "factors": [],
            "categories": [],
            "total": 0,
        }

    q_norm = (q or "").strip().lower()
    cat_norm = (category or "").strip().lower()
    audit_norm = (audit_status or "").strip().lower()

    for r in rows:
        cat_val = str(r["category"] or "")
        if cat_val:
            categories.add(cat_val)
        status_val = str(r["quant_audit_status"] or "pending")
        if cat_norm and cat_val.lower() != cat_norm:
            continue
        if audit_norm and status_val.lower() != audit_norm:
            continue
        fid = str(r["factor_id"])
        fname = str(r["factor_name"])
        formula = str(r["formula_desc"] or "")
        if (
            q_norm
            and q_norm not in fid.lower()
            and q_norm not in fname.lower()
            and q_norm not in formula.lower()
        ):
            continue
        meta = _safe_json_dict(r["metadata_json"])
        cash_metrics = _safe_json_dict(meta.get("long_only_with_cash_switch_metrics"))
        long_metrics = _safe_json_dict(meta.get("long_only_metrics"))
        factors.append(
            {
                "factor_id": fid,
                "factor_name": fname,
                "category": cat_val,
                "formula_desc": formula,
                "oos_ic": round(float(r["oos_ic"]), 4) if r["oos_ic"] is not None else None,
                "oos_rank_ic": (
                    round(float(r["oos_rank_ic"]), 4) if r["oos_rank_ic"] is not None else None
                ),
                "oos_icir": round(float(r["oos_icir"]), 3) if r["oos_icir"] is not None else None,
                "neutral_rank_ic": meta.get("neutral_rank_ic_mean"),
                "neutral_icir": meta.get("neutral_icir"),
                "monotonicity_spearman": meta.get("monotonicity_spearman"),
                "annual_turnover": meta.get("annual_turnover"),
                "oos_cagr_pct": cash_metrics.get("cagr_pct"),
                "oos_max_dd_pct": cash_metrics.get("max_dd_pct"),
                "always_in_max_dd_pct": long_metrics.get("max_dd_pct"),
                "quant_audit_status": status_val,
                "updated_at": r["updated_at"],
            }
        )

    if sort_by == "factor_id":
        factors.sort(key=lambda item: item["factor_id"])
    elif sort_by == "oos_cagr":
        factors.sort(key=lambda item: _num_sort_key(item.get("oos_cagr_pct")), reverse=True)
    elif sort_by == "oos_ic":
        factors.sort(key=lambda item: _num_sort_key(item.get("oos_ic")), reverse=True)
    elif sort_by == "oos_rank_ic":
        factors.sort(key=lambda item: _num_sort_key(item.get("oos_rank_ic")), reverse=True)
    else:
        factors.sort(key=lambda item: _num_sort_key(item.get("oos_icir")), reverse=True)

    total = len(factors)
    return {
        "available": True,
        "factors": factors[:limit],
        "categories": sorted(categories),
        "total": total,
    }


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

    industries: list[dict[str, Any]] = []
    divergences: list[dict[str, Any]] = []
    alt_series: list[dict[str, Any]] = []
    as_of_date: str | None = None

    try:
        with _open_ro(db_path) as conn:
            rotation_by_code: dict[str, dict[str, Any]] = {}
            rotation_by_name: dict[str, dict[str, Any]] = {}
            if _table_exists(conn, "rotation_signals_daily"):
                rot_cols = _table_columns(conn, "rotation_signals_daily")
                comp_expr = (
                    "composite_score"
                    if "composite_score" in rot_cols
                    else "NULL AS composite_score"
                )
                extra_expr = "extra_json" if "extra_json" in rot_cols else "NULL AS extra_json"
                type_expr = (
                    "target_type" if "target_type" in rot_cols else "'industry' AS target_type"
                )
                rot_rows = conn.execute(f"""
                    SELECT trade_date, target_code, {type_expr},
                           odds_score, trend_score, crowding_score,
                           {comp_expr}, {extra_expr}
                    FROM rotation_signals_daily
                    ORDER BY trade_date DESC
                    """).fetchall()
                type_priority = {
                    "sw1": 0,
                    "sw1_industry": 1,
                    "industry": 2,
                    "citic_industry": 3,
                }
                latest_date_by_type: dict[str, str] = {}
                for r in rot_rows:
                    tt = str(r["target_type"] or "industry").lower()
                    if tt in {"style", "etf"}:
                        continue
                    dt = str(r["trade_date"])
                    if tt not in latest_date_by_type:
                        latest_date_by_type[tt] = dt
                    elif dt < latest_date_by_type[tt]:
                        continue
                    rec = {
                        "trade_date": dt,
                        "priority": type_priority.get(tt, 4),
                        "odds_score": _round_float(r["odds_score"], 2),
                        "trend_score": _round_float(r["trend_score"], 2),
                        "crowding_score": _round_float(r["crowding_score"], 2),
                        "composite_score": _round_float(r["composite_score"], 2),
                    }
                    code = str(r["target_code"] or "").strip()
                    if code:
                        prev_c = rotation_by_code.get(code)
                        if prev_c is None or rec["priority"] < prev_c["priority"]:
                            rotation_by_code[code] = rec
                    ex = _safe_json_dict(r["extra_json"])
                    disp_name = str(
                        ex.get("display_name")
                        or ex.get("industry_name")
                        or ex.get("sector_name")
                        or ex.get("name")
                        or ""
                    ).strip()
                    if disp_name:
                        prev_n = rotation_by_name.get(disp_name)
                        if prev_n is None or rec["priority"] < prev_n["priority"]:
                            rotation_by_name[disp_name] = rec

            sw1_name_by_code: dict[str, str] = {}
            if _table_exists(conn, "index_daily_bars"):
                rows = conn.execute("""
                    SELECT symbol, name, trade_date, close
                    FROM index_daily_bars
                    WHERE kind = 'sw1'
                    ORDER BY symbol ASC, trade_date DESC
                    """).fetchall()
                by_sym: dict[str, list[sqlite3.Row]] = {}
                for r in rows:
                    lst = by_sym.setdefault(str(r["symbol"]), [])
                    if len(lst) < 65:
                        lst.append(r)

                for sym, lst in by_sym.items():
                    closes = [float(x["close"]) for x in lst if x["close"] is not None]
                    if not closes:
                        continue
                    latest_dt = str(lst[0]["trade_date"])
                    if as_of_date is None or latest_dt > as_of_date:
                        as_of_date = latest_dt
                    ind_name = str(lst[0]["name"] or sym)
                    sw1_name_by_code[sym] = ind_name
                    c0 = closes[0]
                    ret_5d = (
                        round((c0 / closes[5] - 1.0) * 100.0, 2)
                        if len(closes) > 5 and closes[5] > 0
                        else None
                    )
                    ret_20d = (
                        round((c0 / closes[20] - 1.0) * 100.0, 2)
                        if len(closes) > 20 and closes[20] > 0
                        else None
                    )
                    ret_60d = (
                        round((c0 / closes[60] - 1.0) * 100.0, 2)
                        if len(closes) > 60 and closes[60] > 0
                        else None
                    )
                    window = list(reversed(closes[:60]))
                    peak = window[0]
                    max_dd = 0.0
                    for px in window:
                        peak = max(peak, px)
                        dd = (px / peak - 1.0) * 100.0 if peak > 0 else 0.0
                        max_dd = min(max_dd, dd)

                    rot = (
                        rotation_by_code.get(sym)
                        or rotation_by_name.get(ind_name)
                        or rotation_by_name.get(_SW1_TO_CITIC_NAME.get(ind_name, ""))
                    )
                    industries.append(
                        {
                            "symbol": sym,
                            "name": ind_name,
                            "trade_date": latest_dt,
                            "latest_close": round(c0, 2),
                            "ret_5d_pct": ret_5d,
                            "ret_20d_pct": ret_20d,
                            "ret_60d_pct": ret_60d,
                            "max_dd_60d_pct": round(max_dd, 2),
                            "odds_score": rot["odds_score"] if rot else None,
                            "trend_score": rot["trend_score"] if rot else None,
                            "crowding_score": rot["crowding_score"] if rot else None,
                            "composite_score": rot["composite_score"] if rot else None,
                            "rotation_trade_date": rot["trade_date"] if rot else None,
                            "quadrant": _compute_industry_quadrant(ret_20d, ret_60d),
                        }
                    )

            if _table_exists(conn, "sector_divergence_events"):
                div_cols = _table_columns(conn, "sector_divergence_events")
                has_dim = _table_exists(conn, "dim_assets")
                det_expr = (
                    "e.details_json" if "details_json" in div_cols else "NULL AS details_json"
                )
                if has_dim:
                    div_rows = conn.execute(f"""
                        SELECT e.event_id, e.sector_code, e.trade_date,
                               e.leader_symbol, e.laggard_symbol, e.spread_20d,
                               {det_expr},
                               COALESCE(dl.name, e.leader_symbol) AS leader_name,
                               COALESCE(dg.name, e.laggard_symbol) AS laggard_name
                        FROM sector_divergence_events e
                        LEFT JOIN dim_assets dl ON dl.symbol = e.leader_symbol AND dl.asset_type = 'stock'
                        LEFT JOIN dim_assets dg ON dg.symbol = e.laggard_symbol AND dg.asset_type = 'stock'
                        ORDER BY e.trade_date DESC, ABS(COALESCE(e.spread_20d, 0.0)) DESC
                        LIMIT 20
                        """).fetchall()
                else:
                    div_rows = conn.execute(f"""
                        SELECT e.event_id, e.sector_code, e.trade_date,
                               e.leader_symbol, e.laggard_symbol, e.spread_20d,
                               {det_expr},
                               e.leader_symbol AS leader_name,
                               e.laggard_symbol AS laggard_name
                        FROM sector_divergence_events e
                        ORDER BY e.trade_date DESC, ABS(COALESCE(e.spread_20d, 0.0)) DESC
                        LIMIT 20
                        """).fetchall()
                for r in div_rows:
                    det = _safe_json_dict(r["details_json"])
                    sec_code = str(r["sector_code"] or "")
                    sec_name = str(
                        det.get("sector_name") or sw1_name_by_code.get(sec_code) or sec_code
                    )
                    sp20 = _to_float(r["spread_20d"])
                    sp20_pct = (
                        round(sp20 * 100.0, 2)
                        if (sp20 is not None and abs(sp20) <= 5.0)
                        else (round(sp20, 2) if sp20 is not None else None)
                    )
                    sp60 = _to_float(det.get("spread_60d"))
                    sp60_pct = (
                        round(sp60 * 100.0, 2)
                        if (sp60 is not None and abs(sp60) <= 5.0)
                        else (round(sp60, 2) if sp60 is not None else None)
                    )
                    divergences.append(
                        {
                            "event_id": str(r["event_id"]),
                            "sector_code": sec_code,
                            "sector_name": sec_name,
                            "trade_date": str(r["trade_date"]),
                            "leader_symbol": str(r["leader_symbol"] or ""),
                            "leader_name": str(r["leader_name"] or r["leader_symbol"] or ""),
                            "laggard_symbol": str(r["laggard_symbol"] or ""),
                            "laggard_name": str(r["laggard_name"] or r["laggard_symbol"] or ""),
                            "spread_20d": round(sp20, 4) if sp20 is not None else None,
                            "spread_20d_pct": sp20_pct,
                            "spread_60d_pct": sp60_pct,
                            "laggard_vetoed": (
                                bool(det.get("laggard_vetoed"))
                                if det.get("laggard_vetoed") is not None
                                else None
                            ),
                        }
                    )

            if _table_exists(conn, "industry_alt_series_pit"):
                alt_rows = conn.execute("""
                    SELECT series_id, domain_tag, business_date, value, unit
                    FROM industry_alt_series_pit
                    WHERE (series_id, business_date) IN (
                        SELECT series_id, MAX(business_date)
                        FROM industry_alt_series_pit
                        GROUP BY series_id
                    )
                    ORDER BY domain_tag ASC, series_id ASC
                    LIMIT 20
                    """).fetchall()
                for r in alt_rows:
                    alt_series.append(
                        {
                            "series_id": str(r["series_id"]),
                            "domain_tag": str(r["domain_tag"]),
                            "business_date": str(r["business_date"]),
                            "value": r["value"],
                            "unit": str(r["unit"] or ""),
                        }
                    )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_industries_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "industries": [],
            "divergences": [],
            "alt_series": [],
            "total": 0,
        }

    if sort_by == "name":
        industries.sort(key=lambda x: x["name"])
    elif sort_by == "ret_5d":
        industries.sort(key=lambda x: _num_sort_key(x.get("ret_5d_pct")), reverse=True)
    elif sort_by == "ret_60d":
        industries.sort(key=lambda x: _num_sort_key(x.get("ret_60d_pct")), reverse=True)
    elif sort_by == "max_dd_60d":
        industries.sort(key=lambda x: _num_sort_key(x.get("max_dd_60d_pct")), reverse=True)
    elif sort_by == "odds_score":
        industries.sort(key=lambda x: _num_sort_key(x.get("odds_score")), reverse=True)
    elif sort_by == "trend_score":
        industries.sort(key=lambda x: _num_sort_key(x.get("trend_score")), reverse=True)
    elif sort_by == "crowding_score":
        industries.sort(key=lambda x: _num_sort_key(x.get("crowding_score")), reverse=True)
    else:
        industries.sort(key=lambda x: _num_sort_key(x.get("ret_20d_pct")), reverse=True)

    total = len(industries)
    return {
        "available": True,
        "as_of_date": as_of_date,
        "industries": industries[:limit],
        "divergences": divergences,
        "alt_series": alt_series,
        "total": total,
    }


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

    latest_dt: str | None = None
    all_items: list[dict[str, Any]] = []
    reason_counts: dict[str, int] = {}
    open_journal_symbols: set[str] = set()

    try:
        with _open_ro(db_path) as conn:
            if not _table_exists(conn, "veto_flags_daily"):
                return {
                    "available": True,
                    "trade_date": None,
                    "total": 0,
                    "all_vetoed_count": 0,
                    "limit": limit,
                    "offset": offset,
                    "reason_counts": {},
                    "journal_overlap_symbols": [],
                    "items": [],
                }
            dt_row = conn.execute("SELECT MAX(trade_date) AS dt FROM veto_flags_daily").fetchone()
            latest_dt = str(dt_row["dt"]) if dt_row and dt_row["dt"] else None

            if _table_exists(conn, "trade_decision_journal"):
                j_rows = conn.execute(
                    "SELECT symbol, snapshot_7d_json FROM trade_decision_journal"
                ).fetchall()
                for jr in j_rows:
                    env = _safe_json_dict(jr["snapshot_7d_json"])
                    st = str(
                        env.get("status")
                        or ("CLOSED" if env.get("exit_price") is not None else "OPEN")
                    ).upper()
                    if st != "CLOSED":
                        open_journal_symbols.add(str(jr["symbol"]))

            if latest_dt:
                dim_cols = _table_columns(conn, "dim_assets")
                has_dim = bool(dim_cols)
                has_sw1 = "sector_sw1" in dim_cols
                if has_dim:
                    sw1_expr = "d.sector_sw1" if has_sw1 else "NULL AS sector_sw1"
                    rows = conn.execute(
                        f"""
                        SELECT v.symbol, COALESCE(d.name, v.symbol) AS name,
                               v.trade_date, v.veto_reasons_json, {sw1_expr}
                        FROM veto_flags_daily v
                        LEFT JOIN dim_assets d ON d.symbol = v.symbol AND d.asset_type = 'stock'
                        WHERE v.trade_date = ? AND v.is_vetoed = 1
                        ORDER BY v.symbol ASC
                        """,
                        (latest_dt,),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT symbol, symbol AS name, trade_date,
                               veto_reasons_json, NULL AS sector_sw1
                        FROM veto_flags_daily
                        WHERE trade_date = ? AND is_vetoed = 1
                        ORDER BY symbol ASC
                        """,
                        (latest_dt,),
                    ).fetchall()

                for r in rows:
                    sym = str(r["symbol"])
                    parsed_reasons = _safe_json_loads(r["veto_reasons_json"], [])
                    reasons_list = (
                        [str(x) for x in parsed_reasons if x is not None and str(x).strip()]
                        if isinstance(parsed_reasons, list)
                        else ([str(parsed_reasons)] if parsed_reasons else [])
                    )
                    for rsn in reasons_list:
                        reason_counts[rsn] = reason_counts.get(rsn, 0) + 1
                    sw1_val = str(r["sector_sw1"]).strip() if r["sector_sw1"] else None
                    all_items.append(
                        {
                            "symbol": sym,
                            "name": str(r["name"] or sym),
                            "trade_date": str(r["trade_date"]),
                            "reasons": reasons_list,
                            "sw1_industry": sw1_val,
                            "in_open_journal": sym in open_journal_symbols,
                        }
                    )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_vetoes_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "trade_date": None,
            "total": 0,
            "all_vetoed_count": 0,
            "limit": limit,
            "offset": offset,
            "reason_counts": {},
            "journal_overlap_symbols": [],
            "items": [],
        }

    vetoed_symbol_set = {item["symbol"] for item in all_items}
    journal_overlap_symbols = sorted(vetoed_symbol_set & open_journal_symbols)

    q_norm = (q or "").strip().lower()
    reason_norm = (reason or "").strip().lower()
    filtered = [
        item
        for item in all_items
        if (not q_norm or q_norm in item["symbol"].lower() or q_norm in item["name"].lower())
        and (not reason_norm or any(r.lower() == reason_norm for r in item["reasons"]))
    ]

    return {
        "available": True,
        "trade_date": latest_dt,
        "total": len(filtered),
        "all_vetoed_count": len(all_items),
        "limit": limit,
        "offset": offset,
        "reason_counts": reason_counts,
        "journal_overlap_symbols": journal_overlap_symbols,
        "items": filtered[offset : offset + limit],
    }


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

    name = sym
    is_vetoed = False
    veto_reasons: list[str] = []
    veto_trade_date: str | None = None
    latest_close: float | None = None
    latest_trade_date: str | None = None
    sw1_industry: str | None = None

    try:
        with _open_ro(db_path) as conn:
            dim_cols = _table_columns(conn, "dim_assets")
            if dim_cols:
                drow = conn.execute(
                    "SELECT name FROM dim_assets WHERE symbol = ? ORDER BY CASE WHEN asset_type = 'stock' THEN 0 ELSE 1 END LIMIT 1",
                    (sym,),
                ).fetchone()
                if drow and drow["name"]:
                    name = str(drow["name"])

            if _table_exists(conn, "veto_flags_daily"):
                vrow = conn.execute(
                    """
                    SELECT trade_date, is_vetoed, veto_reasons_json
                    FROM veto_flags_daily
                    WHERE symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
                if vrow is not None:
                    veto_trade_date = str(vrow["trade_date"])
                    is_vetoed = int(vrow["is_vetoed"] or 0) == 1
                    if is_vetoed:
                        parsed = _safe_json_loads(vrow["veto_reasons_json"], [])
                        veto_reasons = (
                            [str(x) for x in parsed if x is not None and str(x).strip()]
                            if isinstance(parsed, list)
                            else ([str(parsed)] if parsed else [])
                        )

            if _table_exists(conn, "bars_daily_raw"):
                brow = conn.execute(
                    """
                    SELECT trade_date, close
                    FROM bars_daily_raw
                    WHERE symbol = ? AND asset_type = 'stock'
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
                if brow is None:
                    brow = conn.execute(
                        """
                        SELECT trade_date, close
                        FROM bars_daily_raw
                        WHERE symbol = ?
                        ORDER BY trade_date DESC
                        LIMIT 1
                        """,
                        (sym,),
                    ).fetchone()
                if brow is not None:
                    latest_trade_date = str(brow["trade_date"])
                    latest_close = _round_float(brow["close"], 4)

            sw1_industry = _resolve_stock_sw1_industry(
                conn,
                sym,
                has_ind_member=_table_exists(conn, "industry_membership_pit"),
                has_dim_sector_sw1="sector_sw1" in dim_cols,
            )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_veto_check_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "symbol": sym,
            "name": sym,
            "is_vetoed": False,
            "veto_reasons": [],
            "veto_trade_date": None,
            "latest_close": None,
            "latest_trade_date": None,
            "sw1_industry": None,
        }

    return {
        "available": True,
        "symbol": sym,
        "name": name,
        "is_vetoed": is_vetoed,
        "veto_reasons": veto_reasons,
        "veto_trade_date": veto_trade_date,
        "latest_close": latest_close,
        "latest_trade_date": latest_trade_date,
        "sw1_industry": sw1_industry,
    }


def _evaluate_journal_entries(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    has_bars = _table_exists(conn, "bars_daily_raw")
    dim_cols = _table_columns(conn, "dim_assets")
    has_dim = bool(dim_cols)
    has_dim_sector_sw1 = "sector_sw1" in dim_cols
    ind_member_cols = _table_columns(conn, "industry_membership_pit")
    has_ind_member = bool(ind_member_cols)

    slippages: list[float] = []
    logic_hits: list[bool] = []
    closed_pnls: list[float] = []
    veto_violation_count = 0
    framework_red_violation_count = 0
    discipline_violation_count = 0
    open_count = 0
    closed_count = 0
    entries: list[dict[str, Any]] = []

    for r in rows:
        sym = str(r["symbol"])
        action = str(r["action"] or "buy").lower()
        trade_date = str(r["trade_date"])
        stop_px = float(r["stop_loss_price"]) if r["stop_loss_price"] is not None else None
        env = _safe_json_loads(r["snapshot_7d_json"], {})
        if not isinstance(env, dict):
            env = {}

        name = sym
        if has_dim:
            drow = conn.execute(
                "SELECT name FROM dim_assets WHERE symbol = ? AND asset_type = 'stock' LIMIT 1",
                (sym,),
            ).fetchone()
            if drow and drow["name"]:
                name = str(drow["name"])

        planned = env.get("planned_price")
        filled = env.get("fill_price")
        target_price = env.get("target_price")
        position_size_pct = env.get("position_size_pct")
        exit_date = env.get("exit_date")
        exit_price = env.get("exit_price")
        lesson_learned = env.get("lesson_learned") or ""
        status_val = str(
            env.get("status") or ("CLOSED" if exit_price is not None else "OPEN")
        ).upper()
        if status_val == "CLOSED":
            closed_count += 1
        else:
            open_count += 1

        slip_bps: float | None = None
        if planned is not None and filled is not None and float(planned) > 0:
            raw_diff = (float(filled) - float(planned)) / float(planned) * 10000.0
            slip_bps = round(raw_diff if action == "buy" else -raw_diff, 2)
            slippages.append(slip_bps)

        bars: list[sqlite3.Row] = []
        latest_bar: sqlite3.Row | None = None
        if has_bars:
            bars = conn.execute(
                """
                SELECT trade_date, close, low
                FROM bars_daily_raw
                WHERE symbol = ? AND asset_type = 'stock' AND trade_date >= ?
                ORDER BY trade_date ASC
                LIMIT 62
                """,
                (sym, trade_date),
            ).fetchall()
            latest_bar = conn.execute(
                """
                SELECT trade_date, close
                FROM bars_daily_raw
                WHERE symbol = ? AND asset_type = 'stock'
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (sym,),
            ).fetchone()

        latest_close = (
            float(latest_bar["close"]) if latest_bar and latest_bar["close"] is not None else None
        )
        latest_trade_date = str(latest_bar["trade_date"]) if latest_bar else None

        ret_5d: float | None = None
        ret_20d: float | None = None
        min_low_20d: float | None = None
        entry_ref = (
            float(filled)
            if filled is not None and float(filled) > 0
            else (float(bars[0]["close"]) if bars and bars[0]["close"] is not None else None)
        )
        if bars and entry_ref and entry_ref > 0:
            if len(bars) > 5 and bars[5]["close"] is not None:
                ret_5d = round((float(bars[5]["close"]) / entry_ref - 1.0) * 100.0, 2)
            if len(bars) > 20 and bars[20]["close"] is not None:
                ret_20d = round((float(bars[20]["close"]) / entry_ref - 1.0) * 100.0, 2)
                min_low_20d = min(
                    (float(b["low"]) for b in bars[1:21] if b["low"] is not None),
                    default=None,
                )
            elif len(bars) > 1 and bars[-1]["close"] is not None:
                ret_20d = round((float(bars[-1]["close"]) / entry_ref - 1.0) * 100.0, 2)
                min_low_20d = min(
                    (float(b["low"]) for b in bars[1:] if b["low"] is not None),
                    default=None,
                )

        realized_pnl_pct: float | None = env.get("realized_pnl_pct")
        if realized_pnl_pct is None and exit_price is not None and entry_ref and entry_ref > 0:
            mult = 1.0 if action == "buy" else -1.0
            realized_pnl_pct = round(((float(exit_price) / entry_ref) - 1.0) * 100.0 * mult, 2)
        if realized_pnl_pct is not None:
            closed_pnls.append(float(realized_pnl_pct))

        mark_px = latest_close if latest_close is not None else entry_ref
        distance_to_stop_pct: float | None = None
        if mark_px is not None and mark_px > 0 and stop_px is not None and stop_px > 0:
            if action == "sell":
                distance_to_stop_pct = round((stop_px - mark_px) / mark_px * 100.0, 2)
            else:
                distance_to_stop_pct = round((mark_px - stop_px) / mark_px * 100.0, 2)

        logic_verdict = "pending_horizon"
        eval_ret = (
            realized_pnl_pct
            if realized_pnl_pct is not None
            else (ret_20d if ret_20d is not None else ret_5d)
        )
        if eval_ret is not None:
            if action == "buy":
                ok = eval_ret > 0
            elif action in {"sell", "skip"}:
                ok = eval_ret <= 0
            else:
                ok = eval_ret >= -3.0
            logic_hits.append(ok)
            logic_verdict = "logic_confirmed" if ok else "logic_falsified"

        violations: list[str] = []
        veto_triggered = bool(env.get("veto_triggered_at_entry"))
        fw_status_entry = str(env.get("framework_status_at_entry") or "GREEN_ACTIVE")
        if action == "buy" and veto_triggered:
            veto_violation_count += 1
            violations.append("VIOLATION_BOUGHT_VETOED_STOCK: 违背排雷一票否决硬红线强行买入")
        if action == "buy" and fw_status_entry in {"RED_DORMANT", "RED_SUSPEND"}:
            framework_red_violation_count += 1
            violations.append("VIOLATION_TRADED_RED_KILL_SWITCH: 框架处于红灯休眠期仍违规出手")
        if action == "buy" and stop_px is None:
            violations.append("VIOLATION_MISSING_STOP_LOSS: 买入决策未事前设定止损位")
        if (
            action == "buy"
            and stop_px is not None
            and min_low_20d is not None
            and min_low_20d < stop_px
            and (eval_ret is not None and eval_ret < -12.0)
        ):
            violations.append(
                f"VIOLATION_BREACHED_STOP_LOSS: 盘中最低 {min_low_20d:.2f} 跌破预设止损 {stop_px:.2f} 仍深亏 {eval_ret:.1f}%"
            )
        if violations:
            discipline_violation_count += 1

        pos_pct_f = _to_float(position_size_pct)
        single_trade_risk_pct: float | None = None
        if status_val == "OPEN" and pos_pct_f is not None and distance_to_stop_pct is not None:
            single_trade_risk_pct = round(pos_pct_f * max(0.0, distance_to_stop_pct) / 100.0, 2)

        sw1_industry = _resolve_stock_sw1_industry(
            conn,
            sym,
            has_ind_member=has_ind_member,
            has_dim_sector_sw1=has_dim_sector_sw1,
            ind_member_cols=ind_member_cols,
        )

        post_exit_20d_ret_pct: float | None = None
        if status_val == "CLOSED" and exit_date and has_bars:
            exit_bars = conn.execute(
                """
                SELECT trade_date, close
                FROM bars_daily_raw
                WHERE symbol = ? AND asset_type = 'stock' AND trade_date >= ?
                ORDER BY trade_date ASC
                LIMIT 22
                """,
                (sym, str(exit_date)),
            ).fetchall()
            exit_ref = (
                float(exit_price)
                if exit_price is not None and float(exit_price) > 0
                else (
                    float(exit_bars[0]["close"])
                    if exit_bars and exit_bars[0]["close"] is not None
                    else None
                )
            )
            if exit_bars and exit_ref and exit_ref > 0:
                target_bar = (
                    exit_bars[20]
                    if len(exit_bars) > 20
                    else (exit_bars[-1] if len(exit_bars) > 1 else None)
                )
                if target_bar is not None and target_bar["close"] is not None:
                    post_exit_20d_ret_pct = round(
                        (float(target_bar["close"]) / exit_ref - 1.0) * 100.0, 2
                    )

        stop_breach_extra_dd_pct: float | None = None
        if (
            action == "buy"
            and stop_px is not None
            and stop_px > 0
            and entry_ref is not None
            and entry_ref > 0
            and min_low_20d is not None
            and min_low_20d < stop_px
            and eval_ret is not None
            and eval_ret < 0.0
        ):
            stop_ret_pct = (stop_px / entry_ref - 1.0) * 100.0
            if eval_ret < stop_ret_pct:
                stop_breach_extra_dd_pct = round(eval_ret - stop_ret_pct, 2)
            else:
                stop_breach_extra_dd_pct = round((min_low_20d / stop_px - 1.0) * 100.0, 2)

        entries.append(
            {
                "entry_id": str(r["entry_id"]),
                "symbol": sym,
                "name": name,
                "sw1_industry": sw1_industry,
                "action": action,
                "trade_date": trade_date,
                "framework_id": r["framework_id"],
                "stop_loss_price": stop_px,
                "target_price": float(target_price) if target_price is not None else None,
                "position_size_pct": (
                    float(position_size_pct) if position_size_pct is not None else None
                ),
                "single_trade_risk_pct": single_trade_risk_pct,
                "planned_price": float(planned) if planned is not None else None,
                "fill_price": float(filled) if filled is not None else None,
                "slippage_bps": slip_bps,
                "latest_close": latest_close,
                "latest_trade_date": latest_trade_date,
                "distance_to_stop_pct": distance_to_stop_pct,
                "status": status_val,
                "exit_date": exit_date,
                "exit_price": float(exit_price) if exit_price is not None else None,
                "realized_pnl_pct": realized_pnl_pct,
                "post_exit_20d_ret_pct": post_exit_20d_ret_pct,
                "stop_breach_extra_dd_pct": stop_breach_extra_dd_pct,
                "lesson_learned": lesson_learned,
                "subsequent_ret_5d_pct": ret_5d,
                "subsequent_ret_20d_pct": ret_20d,
                "logic_verdict": logic_verdict,
                "discipline_violations": violations,
                "discipline_clean": len(violations) == 0,
                "framework_status_at_entry": fw_status_entry,
                "veto_triggered_at_entry": veto_triggered,
                "veto_reasons": env.get("veto_reasons") or [],
                "wiki_era_id": env.get("wiki_era_id"),
                "seven_dim_snapshot": env.get("seven_dim_snapshot") or {},
                "notes": r["notes"] or "",
                "created_at": str(r["created_at"]),
            }
        )

    stats = {
        "total_decisions": len(entries),
        "open_count": open_count,
        "closed_count": closed_count,
        "avg_slippage_bps": round(sum(slippages) / len(slippages), 2) if slippages else None,
        "logic_accuracy_pct": (
            round(sum(1 for x in logic_hits if x) / len(logic_hits) * 100.0, 1)
            if logic_hits
            else None
        ),
        "avg_closed_pnl_pct": (
            round(sum(closed_pnls) / len(closed_pnls), 2) if closed_pnls else None
        ),
        "discipline_violation_count": discipline_violation_count,
        "veto_violation_count": veto_violation_count,
        "framework_red_violation_count": framework_red_violation_count,
    }
    return entries, stats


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


def _lookup_entry_context(
    conn: sqlite3.Connection, symbol: str, framework_id: str | None, trade_date: str
) -> dict[str, Any]:
    """Pure-stdlib PIT context enrichment (veto status, framework kill-switch status, market regime era)."""
    veto_triggered = False
    veto_reasons: list[str] = []
    if _table_exists(conn, "veto_flags_daily"):
        vrow = conn.execute(
            """
            SELECT is_vetoed, veto_reasons_json
            FROM veto_flags_daily
            WHERE symbol = ? AND trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            (symbol, trade_date),
        ).fetchone()
        if vrow and int(vrow["is_vetoed"] or 0) == 1:
            veto_triggered = True
            parsed = _safe_json_loads(vrow["veto_reasons_json"], [])
            veto_reasons = [str(x) for x in parsed] if isinstance(parsed, list) else [str(parsed)]

    fw_status = "GREEN_ACTIVE"
    if framework_id and _table_exists(conn, "framework_backtest_ledgers"):
        frow = conn.execute(
            """
            SELECT oos_cagr, oos_sharpe, oos_max_dd, quant_audit_pass, details_json
            FROM framework_backtest_ledgers
            WHERE framework_id = ?
            ORDER BY as_of_date DESC
            LIMIT 1
            """,
            (framework_id,),
        ).fetchone()
        if frow is not None:
            det = _safe_json_loads(frow["details_json"], {})
            is_dd = (
                (det.get("is_metrics") or {}).get("max_dd_pct") if isinstance(det, dict) else None
            )
            light, _, _ = _compute_decay_light(
                oos_cagr=frow["oos_cagr"],
                oos_sharpe=frow["oos_sharpe"],
                oos_max_dd=frow["oos_max_dd"],
                is_max_dd=float(is_dd) if is_dd is not None else None,
                audit_ok=bool(frow["quant_audit_pass"]),
            )
            if light == "RED_SUSPEND":
                fw_status = "RED_DORMANT"
            elif light == "YELLOW_DECAY_WATCH":
                fw_status = "YELLOW_WATCH"

    wiki_era_id: str | None = None
    seven_dim: dict[str, Any] = {}
    if _table_exists(conn, "market_regime_daily"):
        reg = conn.execute(
            "SELECT trade_date, regime_label, trend_score, bubble_temp_score FROM market_regime_daily WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            (trade_date,),
        ).fetchone()
        if reg is not None:
            wiki_era_id = f"{reg['regime_label']}@{reg['trade_date']}"
            seven_dim["market_regime"] = {
                "regime_label": reg["regime_label"],
                "trend_score": reg["trend_score"],
                "bubble_temp_score": reg["bubble_temp_score"],
            }
    if _table_exists(conn, "bars_daily_raw"):
        brow = conn.execute(
            "SELECT trade_date, close FROM bars_daily_raw WHERE symbol = ? AND asset_type = 'stock' AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            (symbol, trade_date),
        ).fetchone()
        if brow is not None:
            seven_dim["pit_reference_close"] = brow["close"]
            seven_dim["pit_reference_date"] = brow["trade_date"]

    return {
        "veto_triggered_at_entry": veto_triggered,
        "veto_reasons": veto_reasons,
        "framework_status_at_entry": fw_status,
        "wiki_era_id": wiki_era_id,
        "seven_dim_snapshot": seven_dim,
    }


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


# ---------------------------------------------------------------------------
# Phase 2: ETF Portfolio Backtest & Universe (`#/simulation/etf`)
# Pure stdlib SQLite `mode=ro`, zero `research_engine` imports, zero disk writes.
# ---------------------------------------------------------------------------

_ETF_MONEY_MARKET_OFF_PRICE = frozenset({"511990.SH", "511880.SH"})
_ETF_KNOWN_UNADJUSTED_SPLITS = frozenset({"513100.SH", "513500.SH", "159941.SZ"})

_ETF_STRESS_WINDOWS: tuple[tuple[str, str, str, str], ...] = (
    ("2015_crash", "2015 股灾去杠杆", "2015-06-12", "2016-01-28"),
    ("2018_bear", "2018 贸易战与去杠杆熊市", "2018-01-24", "2019-01-03"),
    ("2020_covid", "2020 疫情流动性冲击", "2020-01-20", "2020-03-23"),
    ("2022_drawdown", "2022 联储加息与双杀回撤", "2021-12-13", "2022-10-31"),
    ("2024_q1_liq", "2024 初小微盘流动性冲击", "2023-12-29", "2024-02-05"),
    ("2025_tariff", "2025-04 关税冲击", "2025-04-02", "2025-04-09"),
)

_ETF_UNIVERSE_PRESETS: dict[str, Any] = {
    "pit_allocation_default": {
        "label": "PIT 大类配置默认映射（覆盖 2018+ 危机压力测试）",
        "bucket_map": {
            "equity": {"symbol": "510300.SH", "name": "沪深300ETF"},
            "bond": {"symbol": "511260.SH", "name": "十年国债ETF"},
            "gold": {"symbol": "518880.SH", "name": "黄金ETF"},
            "cash": {"symbol": "CASH_CN", "name": "现金货币（中债1Y收益）"},
        },
    },
    "pit_allocation_etf_only": {
        "label": "PIT 大类配置纯场内 ETF 映射（>=5Y）",
        "bucket_map": {
            "equity": {"symbol": "510300.SH", "name": "沪深300ETF"},
            "bond": {"symbol": "511260.SH", "name": "十年国债ETF"},
            "gold": {"symbol": "518880.SH", "name": "黄金ETF"},
            "cash": {"symbol": "511360.SH", "name": "短融ETF"},
        },
    },
    "benchmarks": [
        {"id": "000300.SH", "label": "沪深300"},
        {"id": "000905.SH", "label": "中证500"},
        {"id": "000852.SH", "label": "中证1000"},
        {"id": "399006.SZ", "label": "创业板指"},
        {"id": "60_40_CN", "label": "股债 60/40（510300 + 511010 月频再平衡）"},
    ],
}

_ETF_GS_MAPPING_RULES: list[dict[str, Any]] = [
    {
        "keywords": ["沪深300", "A股宽基", "大盘", "权益", "A股"],
        "symbol": "510300.SH",
        "name": "沪深300ETF",
        "warnings": [],
    },
    {
        "keywords": ["中证500", "中盘"],
        "symbol": "510500.SH",
        "name": "中证500ETF",
        "warnings": [],
    },
    {
        "keywords": ["中证1000", "中小盘", "小盘"],
        "symbol": "512100.SH",
        "name": "中证1000ETF",
        "warnings": [],
    },
    {
        "keywords": ["创业板", "成长"],
        "symbol": "159915.SZ",
        "name": "创业板ETF",
        "warnings": [],
    },
    {
        "keywords": ["红利", "高股息"],
        "symbol": "510880.SH",
        "name": "红利ETF",
        "warnings": [],
    },
    {
        "keywords": ["恒生科技"],
        "symbol": "513180.SH",
        "name": "恒生科技指数ETF",
        "warnings": [],
    },
    {
        "keywords": ["港股", "恒生"],
        "symbol": "159920.SZ",
        "name": "恒生ETF",
        "warnings": [],
    },
    {
        "keywords": ["纳指", "纳斯达克", "美股"],
        "symbol": "513100.SH",
        "name": "纳指ETF",
        "warnings": ["unadjusted_raw_price_only", "known_unadjusted_split"],
    },
    {
        "keywords": ["标普", "标普500"],
        "symbol": "513500.SH",
        "name": "标普500ETF",
        "warnings": ["unadjusted_raw_price_only", "known_unadjusted_split"],
    },
    {
        "keywords": ["日股", "日经"],
        "symbol": "513520.SH",
        "name": "日经ETF",
        "warnings": [],
    },
    {
        "keywords": ["30年国债", "超长债"],
        "symbol": "511090.SH",
        "name": "30年国债ETF",
        "warnings": [],
    },
    {
        "keywords": ["5年国债", "五年国债"],
        "symbol": "511010.SH",
        "name": "国债ETF",
        "warnings": [],
    },
    {
        "keywords": ["国债", "长债", "固收", "利率债", "债券"],
        "symbol": "511260.SH",
        "name": "十年国债ETF",
        "warnings": [],
    },
    {
        "keywords": ["可转债", "转债"],
        "symbol": "511380.SH",
        "name": "可转债ETF",
        "warnings": [],
    },
    {
        "keywords": ["黄金", "伦敦金", "金"],
        "symbol": "518880.SH",
        "name": "黄金ETF",
        "warnings": [],
    },
    {
        "keywords": ["能源化工", "大宗商品", "商品", "能源"],
        "symbol": "159981.SZ",
        "name": "能源化工ETF",
        "warnings": [],
    },
    {
        "keywords": ["农产品", "豆粕"],
        "symbol": "159985.SZ",
        "name": "豆粕ETF",
        "warnings": [],
    },
    {
        "keywords": ["现金", "货基", "货币", "短债", "短融"],
        "symbol": "CASH_CN",
        "name": "现金货币（中债1Y收益）",
        "warnings": [],
    },
]

_ETF_CATEGORY_OVERRIDES: dict[str, str] = {
    "CASH_CN": "cash",
    "511360.SH": "cash",
    "511990.SH": "cash",
    "511880.SH": "cash",
    "518880.SH": "gold",
    "159934.SZ": "gold",
    "511010.SH": "bond",
    "511260.SH": "bond",
    "511090.SH": "bond",
    "511380.SH": "bond",
    "511220.SH": "bond",
    "159981.SZ": "commodity",
    "159985.SZ": "commodity",
    "159980.SZ": "commodity",
    "159920.SZ": "overseas",
    "513180.SH": "overseas",
    "513520.SH": "overseas",
    "513100.SH": "overseas",
    "513500.SH": "overseas",
    "513050.SH": "overseas",
    "510880.SH": "dividend",
    "512890.SH": "dividend",
    "515080.SH": "dividend",
    "510300.SH": "core",
    "510500.SH": "core",
    "512100.SH": "core",
    "159915.SZ": "core",
    "588000.SH": "core",
    "510050.SH": "core",
}


def _classify_etf_category(symbol: str, name: str) -> str:
    if symbol in _ETF_CATEGORY_OVERRIDES:
        return _ETF_CATEGORY_OVERRIDES[symbol]
    nm = name or ""
    if any(k in nm for k in ("短融", "货币", "现金", "添益", "日利", "快线")):
        return "cash"
    if any(k in nm for k in ("黄金", "金ETF", "上海金")):
        return "gold"
    if any(
        k in nm for k in ("国债", "城投债", "转债", "信用债", "政金债", "地债", "债ETF", "债券")
    ):
        return "bond"
    if any(k in nm for k in ("豆粕", "能源化工", "有色期货", "商品", "原油", "白银")):
        return "commodity"
    if any(
        k in nm
        for k in (
            "恒生",
            "港股",
            "纳指",
            "纳斯达克",
            "标普",
            "日经",
            "德国",
            "法国",
            "中概",
            "东南亚",
            "沙特",
            "亚太",
            "印度",
            "美股",
            "道琼斯",
        )
    ):
        return "overseas"
    if any(k in nm for k in ("红利", "高股息")):
        return "dividend"
    if any(
        k in nm
        for k in (
            "沪深300",
            "中证500",
            "中证1000",
            "中证2000",
            "创业板",
            "科创50",
            "科创100",
            "科创综指",
            "上证50",
            "上证180",
            "深证100",
            "深证成指",
            "A500",
            "A50",
            "中证A",
            "双创50",
        )
    ):
        return "core"
    return "sector"


def _etf_universe_warnings(symbol: str, *, has_nav_tr: bool, return_tier: str) -> list[str]:
    warnings: list[str] = []
    if return_tier == "raw_close":
        warnings.append("unadjusted_raw_price_only")
    if symbol in _ETF_KNOWN_UNADJUSTED_SPLITS and return_tier == "raw_close" and not has_nav_tr:
        warnings.append("known_unadjusted_split")
    if symbol in _ETF_MONEY_MARKET_OFF_PRICE:
        warnings.append("money_market_off_price_yield")
    return warnings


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

    q_norm = (q or "").strip().lower()
    cat_norm = (category or "").strip().lower()
    if cat_norm == "all":
        cat_norm = ""

    items: list[dict[str, Any]] = []
    max_etf_dt: str | None = None

    try:
        with _open_ro(db_path) as conn:
            has_bars = _table_exists(conn, "bars_daily_raw")
            has_dim = _table_exists(conn, "dim_assets")
            has_adj = _table_exists(conn, "adjustment_factors")
            has_nav = _table_exists(conn, "fund_records_pit")
            has_bond = _table_exists(conn, "bond_daily_raw")

            # 1. Virtual CASH_CN from bond_daily_raw CN_BOND_1Y
            if has_bond:
                c_min = conn.execute(
                    "SELECT trade_date FROM bond_daily_raw WHERE symbol = 'CN_BOND_1Y' ORDER BY trade_date ASC LIMIT 1"
                ).fetchone()
                c_max = conn.execute(
                    "SELECT trade_date, close FROM bond_daily_raw WHERE symbol = 'CN_BOND_1Y' ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if c_min is not None and c_max is not None:
                    cash_name = "现金货币（中债1Y收益）"
                    if (not cat_norm or cat_norm == "cash") and (
                        not q_norm or q_norm in "cash_cn" or q_norm in cash_name.lower()
                    ):
                        items.append(
                            {
                                "symbol": "CASH_CN",
                                "name": cash_name,
                                "category": "cash",
                                "earliest_date": str(c_min["trade_date"]),
                                "latest_date": str(c_max["trade_date"]),
                                "latest_close": _round_float(c_max["close"], 4),
                                "latest_amount": None,
                                "has_nav_tr": True,
                                "return_tier": "cash_1y",
                                "warnings": [],
                            }
                        )

            # 2. In-lake ETFs from dim_assets + bars_daily_raw (contiguous index scan)
            if has_dim and has_bars:
                bars_cols = _table_columns(conn, "bars_daily_raw")
                has_amount = "amount" in bars_cols
                dt_row = conn.execute(
                    "SELECT MAX(trade_date) AS dt FROM bars_daily_raw WHERE asset_type = 'etf'"
                ).fetchone()
                max_etf_dt = str(dt_row["dt"]) if dt_row and dt_row["dt"] else None

                dim_rows = conn.execute(
                    "SELECT symbol, name FROM dim_assets WHERE asset_type = 'etf'"
                ).fetchall()

                latest_bars_by_sym: dict[str, tuple[str, float | None, float | None]] = {}
                if max_etf_dt:
                    amount_col = "amount" if has_amount else "NULL AS amount"
                    for br in conn.execute(
                        f"SELECT symbol, trade_date, close, {amount_col} FROM bars_daily_raw WHERE asset_type = 'etf' AND trade_date = ?",
                        (max_etf_dt,),
                    ).fetchall():
                        latest_bars_by_sym[str(br["symbol"])] = (
                            str(br["trade_date"]),
                            _round_float(br["close"], 4),
                            _round_float(br["amount"], 2),
                        )

                candidates: list[
                    tuple[str, str, str, tuple[str, float | None, float | None] | None]
                ] = []
                for r in dim_rows:
                    sym = str(r["symbol"])
                    nm = str(r["name"] or sym)
                    cat = _classify_etf_category(sym, nm)
                    if cat_norm and cat != cat_norm:
                        continue
                    if q_norm and q_norm not in sym.lower() and q_norm not in nm.lower():
                        continue
                    candidates.append((sym, nm, cat, latest_bars_by_sym.get(sym)))

                candidates.sort(
                    key=lambda row: (
                        -(row[3][2] if (row[3] is not None and row[3][2] is not None) else 0.0),
                        row[0],
                    )
                )

                # Resolve exact earliest/latest bar dates & NAV availability via PK seeks for returned page
                remaining_slots = max(0, limit - len(items))
                total_matching = len(items) + len(candidates)

                page_rows: list[
                    tuple[str, str, str, str, str | None, float | None, float | None]
                ] = []
                for sym, nm, cat, latest_info in candidates:
                    if remaining_slots <= 0:
                        break
                    first_bar = conn.execute(
                        "SELECT trade_date FROM bars_daily_raw WHERE symbol = ? AND +asset_type = 'etf' ORDER BY trade_date ASC LIMIT 1",
                        (sym,),
                    ).fetchone()
                    if first_bar is None:
                        total_matching -= 1
                        continue
                    latest_dt = latest_info[0] if latest_info else None
                    latest_close = latest_info[1] if latest_info else None
                    latest_amount = latest_info[2] if latest_info else None
                    if latest_dt is None:
                        last_bar = conn.execute(
                            "SELECT trade_date, close FROM bars_daily_raw WHERE symbol = ? AND +asset_type = 'etf' ORDER BY trade_date DESC LIMIT 1",
                            (sym,),
                        ).fetchone()
                        if last_bar is not None:
                            latest_dt = str(last_bar["trade_date"])
                            latest_close = _round_float(last_bar["close"], 4)
                    page_rows.append(
                        (
                            sym,
                            nm,
                            cat,
                            str(first_bar["trade_date"]),
                            latest_dt,
                            latest_close,
                            latest_amount,
                        )
                    )
                    remaining_slots -= 1

                adj_present_syms: set[str] = set()
                if has_adj and page_rows:
                    page_syms = [row[0] for row in page_rows]
                    placeholders = ", ".join("?" for _ in page_syms)
                    for ar in conn.execute(
                        f"SELECT DISTINCT symbol FROM adjustment_factors WHERE symbol IN ({placeholders})",
                        page_syms,
                    ).fetchall():
                        adj_present_syms.add(str(ar["symbol"]))

                nav_present_syms: set[str] = set()
                if has_nav and page_rows:
                    page_syms = [row[0] for row in page_rows]
                    placeholders = ", ".join("?" for _ in page_syms)
                    for nr in conn.execute(
                        f"SELECT DISTINCT symbol FROM fund_records_pit WHERE symbol IN ({placeholders}) AND record_type = 'nav'",
                        page_syms,
                    ).fetchall():
                        nav_present_syms.add(str(nr["symbol"]))

                for sym, nm, cat, earliest_dt, latest_dt, latest_close, latest_amount in page_rows:
                    has_adj_qfq = sym in adj_present_syms
                    has_nav_tr = sym in nav_present_syms
                    return_tier = (
                        "adj_qfq" if has_adj_qfq else ("nav_tr" if has_nav_tr else "raw_close")
                    )
                    items.append(
                        {
                            "symbol": sym,
                            "name": nm,
                            "category": cat,
                            "earliest_date": earliest_dt,
                            "latest_date": latest_dt,
                            "latest_close": latest_close,
                            "latest_amount": latest_amount,
                            "has_nav_tr": has_nav_tr,
                            "return_tier": return_tier,
                            "warnings": _etf_universe_warnings(
                                sym, has_nav_tr=has_nav_tr, return_tier=return_tier
                            ),
                        }
                    )
            else:
                total_matching = len(items)
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_etf_universe_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "as_of_date": None,
            "total": 0,
            "items": [],
            "presets": _ETF_UNIVERSE_PRESETS,
            "gs_mapping_rules": _ETF_GS_MAPPING_RULES,
        }

    return {
        "available": True,
        "as_of_date": max_etf_dt,
        "total": total_matching,
        "items": items[:limit],
        "presets": _ETF_UNIVERSE_PRESETS,
        "gs_mapping_rules": _ETF_GS_MAPPING_RULES,
    }


_CANONICAL_REGIMES: tuple[str, ...] = (
    "bull_main_wave",
    "rebound_rotation",
    "range_chop",
    "bubble_overheat",
    "bear_defensive",
)

_REGIME_LABELS_ZH: dict[str, str] = {
    "bull_main_wave": "主升浪进攻",
    "rebound_rotation": "结构反弹轮动",
    "range_chop": "箱体震荡",
    "bubble_overheat": "泡沫过热防御",
    "bear_defensive": "熊市主跌防御",
}

_REGIME_LABEL_NORMALIZE: dict[str, str] = {
    "bull_main_wave": "bull_main_wave",
    "bull": "bull_main_wave",
    "rebound_rotation": "rebound_rotation",
    "range_chop": "range_chop",
    "sideways_rotation": "range_chop",
    "range": "range_chop",
    "bubble_overheat": "bubble_overheat",
    "bear_defensive": "bear_defensive",
    "bear": "bear_defensive",
}

_REGIME_BUCKETS: tuple[str, ...] = ("equity", "bond", "gold", "cash")

_DEFAULT_REGIME_ASSETS: dict[str, str] = {
    "equity": "510300.SH",
    "bond": "511260.SH",
    "gold": "518880.SH",
    "cash": "CASH_CN",
}

_DEFAULT_REGIME_WEIGHT_MATRICES: dict[str, dict[str, dict[str, float]]] = {
    "aggressive": {
        "bull_main_wave": {"equity": 85.0, "bond": 5.0, "gold": 5.0, "cash": 5.0},
        "rebound_rotation": {"equity": 70.0, "bond": 12.0, "gold": 10.0, "cash": 8.0},
        "range_chop": {"equity": 40.0, "bond": 32.0, "gold": 18.0, "cash": 10.0},
        "bubble_overheat": {"equity": 20.0, "bond": 40.0, "gold": 25.0, "cash": 15.0},
        "bear_defensive": {"equity": 10.0, "bond": 48.0, "gold": 27.0, "cash": 15.0},
    },
    "balanced": {
        "bull_main_wave": {"equity": 65.0, "bond": 18.0, "gold": 10.0, "cash": 7.0},
        "rebound_rotation": {"equity": 52.0, "bond": 25.0, "gold": 13.0, "cash": 10.0},
        "range_chop": {"equity": 30.0, "bond": 38.0, "gold": 20.0, "cash": 12.0},
        "bubble_overheat": {"equity": 15.0, "bond": 45.0, "gold": 25.0, "cash": 15.0},
        "bear_defensive": {"equity": 5.0, "bond": 50.0, "gold": 28.0, "cash": 17.0},
    },
}

_STATIC_COMPARISON_BASELINES: dict[str, tuple[str, dict[str, float]]] = {
    "aggressive": (
        "固定权重基准 (60/25/10/5)",
        {"equity": 60.0, "bond": 25.0, "gold": 10.0, "cash": 5.0},
    ),
    "balanced": (
        "固定权重基准 (40/35/15/10)",
        {"equity": 40.0, "bond": 35.0, "gold": 15.0, "cash": 10.0},
    ),
}


def _normalize_regime_label(raw: str | None) -> str:
    key = str(raw or "").strip().lower()
    return _REGIME_LABEL_NORMALIZE.get(key, "range_chop")


def _normalize_etf_symbol(value: str) -> str:
    raw = str(value or "").strip().upper()
    if raw == "CASH_CN":
        return "CASH_CN"
    return _normalize_symbol(raw, strict=True)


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


def _build_etf_tr_series(
    conn: sqlite3.Connection,
    symbol: str,
    *,
    end_date: str | None,
    has_bars: bool,
    has_adj: bool,
    has_nav: bool,
    has_bond: bool,
) -> tuple[dict[str, float], str, list[str]]:
    """Build deterministic 3-tier Total Return NAV series for one ETF or virtual CASH_CN.

    Returns `(nav_by_date, return_tier, warnings)`.
    """
    end_clause = " AND trade_date <= ?" if end_date else ""
    end_params: tuple[Any, ...] = (end_date,) if end_date else ()

    if symbol == "CASH_CN":
        if not has_bond:
            return {}, "cash_1y", ["missing_bond_daily_raw"]
        rows = conn.execute(
            f"SELECT trade_date, close FROM bond_daily_raw WHERE symbol = 'CN_BOND_1Y'{end_clause} ORDER BY trade_date ASC",
            end_params,
        ).fetchall()
        nav: dict[str, float] = {}
        tr = 1.0
        first = True
        for r in rows:
            dt = str(r["trade_date"])
            yld = _to_float(r["close"])
            if yld is None:
                continue
            if first:
                nav[dt] = 1.0
                first = False
            else:
                daily_r = max(0.0, yld) / 100.0 / 252.0
                tr *= 1.0 + daily_r
                nav[dt] = tr
        return nav, "cash_1y", []

    if not has_bars:
        return {}, "raw_close", ["missing_bars_daily_raw"]

    bar_rows = conn.execute(
        f"""
        SELECT trade_date, close
        FROM bars_daily_raw
        WHERE symbol = ? AND +asset_type = 'etf'{end_clause}
        ORDER BY trade_date ASC
        """,
        (symbol, *end_params),
    ).fetchall()
    bars: list[tuple[str, float]] = []
    for r in bar_rows:
        px = _to_float(r["close"])
        if px is not None and px > 0.0:
            bars.append((str(r["trade_date"]), px))
    if not bars:
        return {}, "raw_close", ["missing_bars"]

    bar_dates_set = {dt for dt, _ in bars}
    min_bar_dt = bars[0][0]
    max_bar_dt = bars[-1][0]

    # Tier 1: adjustment_factors dynamic QFQ
    if has_adj:
        adj_rows = conn.execute(
            """
            SELECT trade_date, adj_factor, cum_factor
            FROM adjustment_factors
            WHERE symbol = ?
            ORDER BY trade_date ASC
            """,
            (symbol,),
        ).fetchall()
        factors: list[tuple[str, float, float]] = []
        for r in adj_rows:
            af = _to_float(r["adj_factor"])
            cf = _to_float(r["cum_factor"])
            if cf is None and af is not None and af > 0:
                cf = af
            if af is None and cf is not None and cf > 0:
                af = 1.0
            if af is not None and cf is not None and af > 0 and cf > 0:
                factors.append((str(r["trade_date"]), af, cf))
        if factors:
            f_dates = [f[0] for f in factors]
            f_adj = [f[1] for f in factors]
            f_cum = [f[2] for f in factors]
            step_adj: list[float] = []
            step_cum: list[float] = []
            for dt, _ in bars:
                pos = max(0, bisect.bisect_right(f_dates, dt) - 1)
                step_adj.append(f_adj[pos])
                step_cum.append(f_cum[pos])
            has_non_unit_tail = bool(step_adj and abs(step_adj[-1] - 1.0) > 1e-9)
            if has_non_unit_tail:
                mults = step_adj
            else:
                tail_cum = step_cum[-1] or 1.0
                mults = [c / tail_cum for c in step_cum]
            adj_closes = [px * m for (_, px), m in zip(bars, mults, strict=True)]
            base_px = adj_closes[0]
            nav_t1 = {dt: px / base_px for (dt, _), px in zip(bars, adj_closes, strict=True)}
            return nav_t1, "adj_qfq", []

    # Tier 2: fund_records_pit(record_type='nav') exact multiplicative TR + trailing bar stitch
    if has_nav:
        nav_end_clause = " AND business_date <= ?" if end_date else ""
        nav_rows = conn.execute(
            f"""
            SELECT business_date, unit_nav, acc_nav
            FROM fund_records_pit
            WHERE symbol = ? AND record_type = 'nav' AND business_date >= ?{nav_end_clause}
            ORDER BY business_date ASC
            """,
            (symbol, min_bar_dt, *end_params),
        ).fetchall()
        nav_pts: list[tuple[str, float, float]] = []
        for r in nav_rows:
            u = _to_float(r["unit_nav"])
            a = _to_float(r["acc_nav"])
            if u is not None and a is not None and u > 0.0 and a > 0.0:
                nav_pts.append((str(r["business_date"]), u, a))

        if len(nav_pts) >= 2:
            # Estimate initial split factor S from first <=15 clean moves before any split
            s_ratios: list[float] = []
            for min_move in (0.01, 0.001):
                s_ratios = []
                for idx in range(1, len(nav_pts)):
                    u_prev, a_prev = nav_pts[idx - 1][1], nav_pts[idx - 1][2]
                    u_cur, a_cur = nav_pts[idx][1], nav_pts[idx][2]
                    du = u_cur - u_prev
                    da = a_cur - a_prev
                    if abs(du / u_prev) > 0.12:
                        break
                    if abs(du) > 1e-9 and abs(du / u_prev) >= min_move:
                        ratio = da / du
                        if 0.001 <= ratio <= 200.0:
                            s_ratios.append(ratio)
                            if len(s_ratios) >= 15:
                                break
                if s_ratios:
                    break
            split_s = statistics.median(s_ratios) if s_ratios else (nav_pts[0][2] / nav_pts[0][1])
            cum_div_c = nav_pts[0][2] - split_s * nav_pts[0][1]

            tr = 1.0
            full_tr: dict[str, float] = {nav_pts[0][0]: 1.0}
            for idx in range(1, len(nav_pts)):
                dt_cur, u_cur, a_cur = nav_pts[idx]
                _, u_prev, a_prev = nav_pts[idx - 1]
                du = u_cur - u_prev
                da = a_cur - a_prev
                r_u = du / u_prev
                denom = split_s * u_prev
                r_acc = (da / denom) if denom > 1e-12 else r_u

                is_split = (abs(r_u) > 0.12 and abs(r_acc) < 0.12) or (
                    abs(r_u - r_acc) > 0.10 and abs(r_u) > 0.10
                )
                if is_split:
                    r_t = r_acc
                    new_s = (a_cur - cum_div_c) / u_cur
                    if 0.001 <= new_s <= 200.0:
                        split_s = new_s
                else:
                    d_c = da - split_s * du
                    if d_c > max(0.0025 * split_s * u_prev, 0.0015) and (r_acc - r_u) > 0.002:
                        r_t = r_acc
                        cum_div_c += d_c
                    else:
                        r_t = r_u
                tr = max(1e-9, tr * (1.0 + r_t))
                full_tr[dt_cur] = tr

            # Stitch trailing bars_daily_raw dates strictly > max(nav_date)
            last_nav_dt = nav_pts[-1][0]
            prev_bar_px: float | None = None
            for dt, px in bars:
                if dt <= last_nav_dt:
                    prev_bar_px = px
                else:
                    if prev_bar_px is not None and prev_bar_px > 0.0:
                        r_t = px / prev_bar_px - 1.0
                        tr = max(1e-9, tr * (1.0 + r_t))
                        full_tr[dt] = tr
                    prev_bar_px = px

            # Clamp strictly to listed tradable bar dates [min_bar_dt, max_bar_dt]
            clamped = {
                dt: val
                for dt, val in full_tr.items()
                if min_bar_dt <= dt <= max_bar_dt and dt in bar_dates_set
            }
            if len(clamped) >= 2:
                return clamped, "nav_tr", []

    # Tier 3: raw unadjusted bars_daily_raw.close + mandatory warnings
    warnings = ["unadjusted_raw_price_only"]
    if symbol in _ETF_MONEY_MARKET_OFF_PRICE:
        warnings.append("money_market_off_price_yield")
    suspected_split = False
    tr = 1.0
    nav_t3: dict[str, float] = {bars[0][0]: 1.0}
    for idx in range(1, len(bars)):
        dt_cur, px_cur = bars[idx]
        px_prev = bars[idx - 1][1]
        r_t = px_cur / px_prev - 1.0
        if abs(r_t) > 0.25:
            suspected_split = True
        tr = max(1e-9, tr * (1.0 + r_t))
        nav_t3[dt_cur] = tr
    if suspected_split:
        warnings.append("suspected_unadjusted_split")
    return nav_t3, "raw_close", warnings


def _compute_series_drawdown(
    dates: list[str],
    navs: list[float],
) -> tuple[list[float], float, str | None, str | None, int | None, int, int]:
    """Return `(dd_series_pct, max_dd_pct, peak_date, trough_date, recovery_days, peak_idx, trough_idx)`."""
    if not dates or not navs:
        return [], 0.0, None, None, None, 0, 0
    if len(dates) != len(navs):
        raise HTTPException(status_code=422, detail="drawdown_dates_mismatch")
    try:
        result = MAX_DRAWDOWN.calculate(navs, initial_nav=None, version="1.0.0")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="drawdown_nav_invalid") from exc
    dds = [round(ratio * 100.0, 2) for ratio in result.ratios]
    max_dd = result.signed_ratio * 100.0
    best_peak_idx = result.peak_index or 0
    best_trough_idx = result.trough_index

    if max_dd >= 0.0:
        return dds, 0.0, dates[0], dates[0], 0, 0, 0

    peak_target = navs[best_peak_idx]
    recovery_days: int | None = None
    for j in range(best_trough_idx + 1, len(navs)):
        if navs[j] >= peak_target:
            recovery_days = j - best_trough_idx
            break

    return (
        dds,
        round(max_dd, 2),
        dates[best_peak_idx],
        dates[best_trough_idx],
        recovery_days,
        best_peak_idx,
        best_trough_idx,
    )


def _simulate_portfolio(
    dates: list[str],
    holding_series: dict[str, dict[str, float]],
    symbols: list[str],
    weights: list[float],
    *,
    rebalance_freq: Literal["monthly", "quarterly", "none"],
    fee_bps: float,
) -> tuple[list[float], list[float], float, float]:
    """Run deterministic daily portfolio simulation with rebalance turnover & fee drag."""
    n_assets = len(symbols)
    shares_val = list(weights)
    contrib_acc = [0.0] * n_assets
    navs: list[float] = [1.0]
    total_turnover = 0.0
    total_fee_drag = 0.0
    fee_rate = fee_bps / 10000.0

    for t in range(1, len(dates)):
        dt_prev = dates[t - 1]
        dt_cur = dates[t]
        for i, sym in enumerate(symbols):
            p_prev = holding_series[sym][dt_prev]
            p_cur = holding_series[sym][dt_cur]
            r_i = (p_cur / p_prev - 1.0) if p_prev > 0.0 else 0.0
            delta_i = shares_val[i] * r_i
            contrib_acc[i] += delta_i
            shares_val[i] += delta_i

        nav_before = sum(shares_val)
        do_rebal = False
        if rebalance_freq == "monthly":
            do_rebal = dt_cur[:7] != dt_prev[:7]
        elif rebalance_freq == "quarterly":
            q_cur = (dt_cur[:4], (int(dt_cur[5:7]) - 1) // 3)
            q_prev = (dt_prev[:4], (int(dt_prev[5:7]) - 1) // 3)
            do_rebal = q_cur != q_prev

        nav_after = nav_before
        if do_rebal and nav_before > 0.0:
            traded_notional = 0.0
            for i in range(n_assets):
                target_i = nav_before * weights[i]
                traded_notional += abs(target_i - shares_val[i])
            one_way_turnover = (0.5 * traded_notional) / nav_before
            cost = traded_notional * fee_rate
            total_turnover += one_way_turnover
            total_fee_drag += cost / nav_before
            nav_after = max(1e-9, nav_before - cost)
            for i in range(n_assets):
                shares_val[i] = nav_after * weights[i]

        navs.append(nav_after)

    return navs, contrib_acc, total_turnover, total_fee_drag


def _build_benchmark_nav(
    conn: sqlite3.Connection,
    benchmark: str,
    eff_dates: list[str],
    *,
    has_bars: bool,
    has_adj: bool,
    has_nav: bool,
    has_bond: bool,
    warnings_out: list[str],
) -> list[float] | None:
    if not eff_dates:
        return None
    start_dt, end_dt = eff_dates[0], eff_dates[-1]

    if benchmark == "60_40_CN":
        eq_s, _, _ = _build_etf_tr_series(
            conn,
            "510300.SH",
            end_date=end_dt,
            has_bars=has_bars,
            has_adj=has_adj,
            has_nav=has_nav,
            has_bond=has_bond,
        )
        bd_s, _, _ = _build_etf_tr_series(
            conn,
            "511010.SH",
            end_date=end_dt,
            has_bars=has_bars,
            has_adj=has_adj,
            has_nav=has_nav,
            has_bond=has_bond,
        )
        if eq_s and bd_s and all(dt in eq_s and dt in bd_s for dt in eff_dates):
            navs, _, _, _ = _simulate_portfolio(
                eff_dates,
                {"510300.SH": eq_s, "511010.SH": bd_s},
                ["510300.SH", "511010.SH"],
                [0.6, 0.4],
                rebalance_freq="monthly",
                fee_bps=0.0,
            )
            return navs
        warnings_out.append("benchmark_60_40_fallback_to_000300")
        benchmark = "000300.SH"

    if not has_bars:
        return None
    rows = conn.execute(
        """
        SELECT trade_date, close
        FROM bars_daily_raw
        WHERE symbol = ? AND +asset_type = 'benchmark' AND trade_date <= ?
        ORDER BY trade_date ASC
        """,
        (benchmark, end_dt),
    ).fetchall()
    b_dates: list[str] = []
    b_closes: list[float] = []
    for r in rows:
        px = _to_float(r["close"])
        if px is not None and px > 0.0:
            b_dates.append(str(r["trade_date"]))
            b_closes.append(px)
    if not b_dates or b_dates[0] > start_dt:
        return None

    aligned: list[float] = []
    base_px: float | None = None
    for dt in eff_dates:
        pos = bisect.bisect_right(b_dates, dt) - 1
        if pos < 0:
            return None
        px = b_closes[pos]
        if base_px is None:
            base_px = px
        aligned.append(px / base_px)
    return aligned


def _downsample_curve(
    dates: list[str],
    port_navs: list[float],
    bench_navs: list[float] | None,
    dds: list[float],
    *,
    peak_idx: int,
    trough_idx: int,
    max_points: int = 400,
) -> list[dict[str, Any]]:
    n = len(dates)
    if n <= max_points:
        indices = list(range(n))
    else:
        step = (n - 1) / float(max_points - 1)
        idx_set = {0, n - 1, peak_idx, trough_idx}
        for k in range(max_points):
            idx_set.add(min(n - 1, round(k * step)))
        indices = sorted(idx_set)
        if len(indices) > max_points:
            # Trim interior non-anchor points to stay strictly <= max_points
            anchors = {0, n - 1, peak_idx, trough_idx}
            trimmed = [i for i in indices if i in anchors]
            extras = [i for i in indices if i not in anchors]
            budget = max_points - len(trimmed)
            if budget > 0 and extras:
                stride = len(extras) / float(budget)
                trimmed.extend(extras[min(len(extras) - 1, int(k * stride))] for k in range(budget))
            indices = sorted(set(trimmed))

    return [
        {
            "date": dates[i],
            "portfolio_nav": round(port_navs[i], 4),
            "benchmark_nav": round(bench_navs[i], 4) if bench_navs is not None else None,
            "drawdown_pct": dds[i],
        }
        for i in indices
    ]


def _compute_nav_core_stats(
    dates: list[str],
    navs: list[float],
) -> dict[str, Any]:
    """Compute core return/vol/Sharpe/Calmar/drawdown metrics for a NAV curve."""
    dds, max_dd_pct, peak_dt, trough_dt, recovery_days, peak_idx, trough_idx = (
        _compute_series_drawdown(dates, navs)
    )
    days_span = (date.fromisoformat(dates[-1]) - date.fromisoformat(dates[0])).days
    years = max(days_span / 365.25, 1.0 / 252.0)

    total_return_pct = round((navs[-1] - 1.0) * 100.0, 2)
    cagr_pct = round((navs[-1] ** (1.0 / years) - 1.0) * 100.0, 2) if navs[-1] > 0.0 else -100.0

    daily_rets = [navs[i] / navs[i - 1] - 1.0 for i in range(1, len(navs)) if navs[i - 1] > 0.0]
    if len(daily_rets) >= 2:
        daily_vol = statistics.stdev(daily_rets)
        ann_vol_pct = round(daily_vol * math.sqrt(252.0) * 100.0, 2)
        daily_mean = statistics.mean(daily_rets)
        sharpe = (
            round((daily_mean * 252.0) / (daily_vol * math.sqrt(252.0)), 2)
            if daily_vol > 1e-12
            else None
        )
    else:
        ann_vol_pct = 0.0
        sharpe = None

    calmar = round(cagr_pct / abs(max_dd_pct), 2) if abs(max_dd_pct) > 1e-6 else None
    return {
        "dds": dds,
        "years": years,
        "total_return_pct": total_return_pct,
        "cagr_pct": cagr_pct,
        "annualized_vol_pct": ann_vol_pct,
        "sharpe": sharpe,
        "calmar": calmar,
        "max_drawdown_pct": max_dd_pct,
        "max_dd_peak_date": peak_dt,
        "max_dd_trough_date": trough_dt,
        "max_dd_recovery_days": recovery_days,
        "peak_idx": peak_idx,
        "trough_idx": trough_idx,
    }


def _bucket_weights_to_symbol_vector(
    bucket_weights: dict[str, float],
    regime_assets: dict[str, str],
    symbols: list[str],
) -> list[float]:
    """Map 4-bucket percentage weights to normalized per-symbol target weights."""
    vec = [0.0] * len(symbols)
    sym_to_idx = {sym: idx for idx, sym in enumerate(symbols)}
    for bucket in _REGIME_BUCKETS:
        sym = regime_assets[bucket]
        vec[sym_to_idx[sym]] += float(bucket_weights.get(bucket, 0.0))
    total = sum(vec)
    if total <= 0.0:
        return [1.0 / len(symbols)] * len(symbols)
    return [w / total for w in vec]


def _simulate_regime_dynamic_portfolio(
    dates: list[str],
    holding_series: dict[str, dict[str, float]],
    symbols: list[str],
    regime_assets: dict[str, str],
    matrix_used: dict[str, dict[str, float]],
    reg_dates: list[str],
    reg_labels: list[str],
    *,
    rebalance_freq: Literal["monthly", "quarterly", "none"],
    fee_bps: float,
) -> tuple[
    list[float],
    list[float],
    list[float],
    float,
    float,
    list[dict[str, str]],
    list[dict[str, Any]],
]:
    """Strictly causal 5-state regime-switching ETF portfolio simulation (zero look-ahead).

    On trading day `t`, target weights strictly use the latest `market_regime_daily` label
    with `trade_date < dates[t]`, defaulting to `range_chop` if unavailable.
    """
    n_assets = len(symbols)
    weights_by_regime: dict[str, list[float]] = {
        reg: _bucket_weights_to_symbol_vector(matrix_used[reg], regime_assets, symbols)
        for reg in _CANONICAL_REGIMES
    }

    def _known_regime_before(dt: str) -> str:
        if not reg_dates:
            return "range_chop"
        pos = bisect.bisect_left(reg_dates, dt) - 1
        return reg_labels[pos] if pos >= 0 else "range_chop"

    active_reg = _known_regime_before(dates[0])
    shares_val = list(weights_by_regime[active_reg])
    contrib_acc = [0.0] * n_assets
    weight_sum_acc = [0.0] * n_assets
    navs: list[float] = [1.0]
    total_turnover = 0.0
    total_fee_drag = 0.0
    fee_rate = fee_bps / 10000.0
    switches: list[dict[str, str]] = []
    regime_days: dict[str, int] = {r: 0 for r in _CANONICAL_REGIMES}
    regime_cum: dict[str, float] = {r: 1.0 for r in _CANONICAL_REGIMES}

    for t in range(1, len(dates)):
        dt_prev = dates[t - 1]
        dt_cur = dates[t]
        reg_t = _known_regime_before(dt_cur)
        target_w = weights_by_regime[reg_t]
        regime_changed = reg_t != active_reg

        if regime_changed:
            switches.append(
                {
                    "date": dt_cur,
                    "from_regime": active_reg,
                    "to_regime": reg_t,
                }
            )
            nav_before_switch = sum(shares_val)
            if nav_before_switch > 0.0:
                traded_notional = sum(
                    abs(nav_before_switch * target_w[i] - shares_val[i]) for i in range(n_assets)
                )
                one_way_turnover = (0.5 * traded_notional) / nav_before_switch
                cost = traded_notional * fee_rate
                total_turnover += one_way_turnover
                total_fee_drag += cost / nav_before_switch
                nav_rebal = max(1e-9, nav_before_switch - cost)
                shares_val = [nav_rebal * target_w[i] for i in range(n_assets)]
            active_reg = reg_t

        nav_entering = sum(shares_val)
        if nav_entering > 0.0:
            for i in range(n_assets):
                weight_sum_acc[i] += shares_val[i] / nav_entering

        for i, sym in enumerate(symbols):
            p_prev = holding_series[sym][dt_prev]
            p_cur = holding_series[sym][dt_cur]
            r_i = (p_cur / p_prev - 1.0) if p_prev > 0.0 else 0.0
            delta_i = shares_val[i] * r_i
            contrib_acc[i] += delta_i
            shares_val[i] += delta_i

        nav_before = sum(shares_val)
        do_periodic = False
        if not regime_changed:
            if rebalance_freq == "monthly":
                do_periodic = dt_cur[:7] != dt_prev[:7]
            elif rebalance_freq == "quarterly":
                q_cur = (dt_cur[:4], (int(dt_cur[5:7]) - 1) // 3)
                q_prev = (dt_prev[:4], (int(dt_prev[5:7]) - 1) // 3)
                do_periodic = q_cur != q_prev

        nav_after = nav_before
        if do_periodic and nav_before > 0.0:
            traded_notional = sum(
                abs(nav_before * target_w[i] - shares_val[i]) for i in range(n_assets)
            )
            one_way_turnover = (0.5 * traded_notional) / nav_before
            cost = traded_notional * fee_rate
            total_turnover += one_way_turnover
            total_fee_drag += cost / nav_before
            nav_after = max(1e-9, nav_before - cost)
            shares_val = [nav_after * target_w[i] for i in range(n_assets)]

        day_ret = (nav_after / navs[-1] - 1.0) if navs[-1] > 0.0 else 0.0
        regime_days[active_reg] += 1
        regime_cum[active_reg] *= 1.0 + day_ret
        navs.append(nav_after)

    total_ret_days = max(1, len(dates) - 1)
    avg_weights = [w / total_ret_days for w in weight_sum_acc]
    regime_breakdown: list[dict[str, Any]] = []
    for reg in _CANONICAL_REGIMES:
        d_cnt = regime_days[reg]
        regime_breakdown.append(
            {
                "regime": reg,
                "label": _REGIME_LABELS_ZH.get(reg, reg),
                "days": d_cnt,
                "share_pct": round(d_cnt / total_ret_days * 100.0, 2),
                "cumulative_return_pct": round((regime_cum[reg] - 1.0) * 100.0, 2),
            }
        )

    return (
        navs,
        contrib_acc,
        avg_weights,
        total_turnover,
        total_fee_drag,
        switches,
        regime_breakdown,
    )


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

    is_dynamic = payload.mode == "regime_dynamic"
    regime_assets: dict[str, str] = {}
    matrix_used: dict[str, dict[str, float]] = {}

    if is_dynamic:
        regime_assets = dict(payload.regime_assets or _DEFAULT_REGIME_ASSETS)
        base_matrix = _DEFAULT_REGIME_WEIGHT_MATRICES[payload.regime_profile]
        for reg in _CANONICAL_REGIMES:
            override_row = (
                payload.regime_weights_override.get(reg)
                if payload.regime_weights_override
                else None
            )
            matrix_used[reg] = dict(override_row if override_row is not None else base_matrix[reg])
        symbols = list(dict.fromkeys(regime_assets[b] for b in _REGIME_BUCKETS))
        norm_weights: list[float] = []
    else:
        assert payload.holdings is not None
        symbols = [h.symbol for h in payload.holdings]
        raw_weights = [float(h.weight_pct) for h in payload.holdings]
        w_sum = sum(raw_weights)
        norm_weights = [w / w_sum for w in raw_weights]

    data_warnings: list[str] = []
    holding_series: dict[str, dict[str, float]] = {}
    holding_tiers: dict[str, str] = {}
    holding_warnings: dict[str, list[str]] = {}
    holding_names: dict[str, str] = {"CASH_CN": "现金货币（中债1Y收益）"}
    reg_dates: list[str] = []
    reg_labels: list[str] = []

    try:
        with _open_ro(db_path) as conn:
            has_bars = _table_exists(conn, "bars_daily_raw")
            has_adj = _table_exists(conn, "adjustment_factors")
            has_nav = _table_exists(conn, "fund_records_pit")
            has_bond = _table_exists(conn, "bond_daily_raw")
            has_dim = _table_exists(conn, "dim_assets")

            if has_dim:
                non_cash = [s for s in symbols if s != "CASH_CN"]
                if non_cash:
                    placeholders = ", ".join("?" for _ in non_cash)
                    for r in conn.execute(
                        f"SELECT symbol, name FROM dim_assets WHERE symbol IN ({placeholders})",
                        non_cash,
                    ).fetchall():
                        if r["name"]:
                            holding_names[str(r["symbol"])] = str(r["name"])

            missing_symbols: list[str] = []
            for sym in symbols:
                series, tier, warns = _build_etf_tr_series(
                    conn,
                    sym,
                    end_date=payload.end_date,
                    has_bars=has_bars,
                    has_adj=has_adj,
                    has_nav=has_nav,
                    has_bond=has_bond,
                )
                holding_series[sym] = series
                holding_tiers[sym] = tier
                holding_warnings[sym] = warns
                for w in warns:
                    tagged = f"{sym}:{w}"
                    if tagged not in data_warnings:
                        data_warnings.append(tagged)
                if len(series) < 2:
                    missing_symbols.append(sym)

            if missing_symbols:
                return {
                    "available": False,
                    "reason": "insufficient_holding_data",
                    "mode": payload.mode,
                    "regime_summary": None,
                    "missing_symbols": missing_symbols,
                    "data_warnings": data_warnings,
                }

            # Strict inner-join date alignment (NEVER forward-fill pre-listing history)
            earliest_by_sym = {sym: min(s.keys()) for sym, s in holding_series.items()}
            common_earliest = max(earliest_by_sym.values())
            limiting_symbol = max(earliest_by_sym.items(), key=lambda kv: (kv[1], kv[0]))[0]

            common_dates_all = sorted(
                set.intersection(*(set(s.keys()) for s in holding_series.values()))
            )
            if len(common_dates_all) < 2:
                return {
                    "available": False,
                    "reason": "insufficient_overlap_dates",
                    "mode": payload.mode,
                    "regime_summary": None,
                    "limiting_symbol": limiting_symbol,
                    "data_warnings": data_warnings,
                }

            max_common_dt = common_dates_all[-1]
            if payload.start_date is not None:
                req_start = payload.start_date
            elif payload.lookback == "1Y":
                req_start = (date.fromisoformat(max_common_dt) - timedelta(days=365)).isoformat()
            elif payload.lookback == "3Y":
                req_start = (
                    date.fromisoformat(max_common_dt) - timedelta(days=365 * 3)
                ).isoformat()
            elif payload.lookback == "5Y":
                req_start = (
                    date.fromisoformat(max_common_dt) - timedelta(days=365 * 5)
                ).isoformat()
            else:
                req_start = common_earliest

            eff_dates = [
                dt
                for dt in common_dates_all
                if dt >= req_start and (not payload.end_date or dt <= payload.end_date)
            ]
            if len(eff_dates) < 2:
                return {
                    "available": False,
                    "reason": "insufficient_window_dates",
                    "mode": payload.mode,
                    "regime_summary": None,
                    "limiting_symbol": limiting_symbol,
                    "data_warnings": data_warnings,
                }

            effective_start = eff_dates[0]
            effective_end = eff_dates[-1]
            union_in_window = {
                dt
                for s in holding_series.values()
                for dt in s
                if effective_start <= dt <= effective_end
            }
            missing_dates_dropped = max(0, len(union_in_window) - len(eff_dates))

            if req_start < common_earliest:
                data_warnings.append(
                    f"window_clamped_to_inception:{limiting_symbol}@{common_earliest}"
                )

            if is_dynamic:
                if _table_exists(conn, "market_regime_daily"):
                    reg_rows = conn.execute(
                        """
                        SELECT trade_date, regime_label
                        FROM market_regime_daily
                        WHERE trade_date < ?
                        ORDER BY trade_date ASC
                        """,
                        (effective_end,),
                    ).fetchall()
                    for r in reg_rows:
                        reg_dates.append(str(r["trade_date"]))
                        reg_labels.append(_normalize_regime_label(r["regime_label"]))
                if not reg_dates:
                    data_warnings.append("market_regime_daily_missing_defaulted_range_chop")

            bench_navs = _build_benchmark_nav(
                conn,
                payload.benchmark,
                eff_dates,
                has_bars=has_bars,
                has_adj=has_adj,
                has_nav=has_nav,
                has_bond=has_bond,
                warnings_out=data_warnings,
            )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_etf_backtest_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "mode": payload.mode,
            "regime_summary": None,
            "data_warnings": data_warnings,
        }

    regime_summary: dict[str, Any] | None = None
    if is_dynamic:
        (
            port_navs,
            contrib_acc,
            norm_weights,
            total_turnover,
            total_fee_drag,
            switches,
            regime_breakdown,
        ) = _simulate_regime_dynamic_portfolio(
            eff_dates,
            holding_series,
            symbols,
            regime_assets,
            matrix_used,
            reg_dates,
            reg_labels,
            rebalance_freq=payload.rebalance_freq,
            fee_bps=payload.fee_bps,
        )
    else:
        port_navs, contrib_acc, total_turnover, total_fee_drag = _simulate_portfolio(
            eff_dates,
            holding_series,
            symbols,
            norm_weights,
            rebalance_freq=payload.rebalance_freq,
            fee_bps=payload.fee_bps,
        )

    core_stats = _compute_nav_core_stats(eff_dates, port_navs)
    dds = core_stats["dds"]
    years = core_stats["years"]
    total_return_pct = core_stats["total_return_pct"]
    cagr_pct = core_stats["cagr_pct"]
    ann_vol_pct = core_stats["annualized_vol_pct"]
    sharpe = core_stats["sharpe"]
    calmar = core_stats["calmar"]
    max_dd_pct = core_stats["max_drawdown_pct"]
    peak_dt = core_stats["max_dd_peak_date"]
    trough_dt = core_stats["max_dd_trough_date"]
    recovery_days = core_stats["max_dd_recovery_days"]
    peak_idx = core_stats["peak_idx"]
    trough_idx = core_stats["trough_idx"]

    if is_dynamic:
        static_label, static_bucket_weights = _STATIC_COMPARISON_BASELINES[payload.regime_profile]
        static_vec = _bucket_weights_to_symbol_vector(static_bucket_weights, regime_assets, symbols)
        static_navs, _, _, _ = _simulate_portfolio(
            eff_dates,
            holding_series,
            symbols,
            static_vec,
            rebalance_freq=payload.rebalance_freq,
            fee_bps=payload.fee_bps,
        )
        static_stats = _compute_nav_core_stats(eff_dates, static_navs)
        static_comparison = {
            "label": static_label,
            "total_return_pct": static_stats["total_return_pct"],
            "cagr_pct": static_stats["cagr_pct"],
            "sharpe": static_stats["sharpe"],
            "max_drawdown_pct": static_stats["max_drawdown_pct"],
            "excess_cagr_pct": round(cagr_pct - static_stats["cagr_pct"], 2),
            "max_dd_improvement_pct": round(
                abs(static_stats["max_drawdown_pct"]) - abs(max_dd_pct), 2
            ),
        }
        regime_summary = {
            "profile": payload.regime_profile,
            "assets": regime_assets,
            "matrix_used": matrix_used,
            "switch_count": len(switches),
            "switches": switches[-40:],
            "regime_breakdown": regime_breakdown,
            "static_comparison": static_comparison,
        }

    bench_total_ret_pct: float | None = None
    bench_cagr_pct: float | None = None
    bench_max_dd_pct: float | None = None
    excess_ret_pct: float | None = None
    if bench_navs is not None and len(bench_navs) == len(eff_dates):
        bench_total_ret_pct = round((bench_navs[-1] - 1.0) * 100.0, 2)
        bench_cagr_pct = (
            round((bench_navs[-1] ** (1.0 / years) - 1.0) * 100.0, 2)
            if bench_navs[-1] > 0.0
            else -100.0
        )
        _, bench_max_dd_pct, _, _, _, _, _ = _compute_series_drawdown(eff_dates, bench_navs)
        excess_ret_pct = round(total_return_pct - bench_total_ret_pct, 2)

    metrics = {
        "total_return_pct": total_return_pct,
        "cagr_pct": cagr_pct,
        "annualized_vol_pct": ann_vol_pct,
        "sharpe": sharpe,
        "calmar": calmar,
        "max_drawdown_pct": max_dd_pct,
        "max_dd_peak_date": peak_dt,
        "max_dd_trough_date": trough_dt,
        "max_dd_recovery_days": recovery_days,
        "benchmark_total_return_pct": bench_total_ret_pct,
        "benchmark_cagr_pct": bench_cagr_pct,
        "benchmark_max_drawdown_pct": bench_max_dd_pct,
        "excess_return_pct": excess_ret_pct,
        "total_turnover_pct": round(total_turnover * 100.0, 2),
        "total_fee_drag_pct": round(total_fee_drag * 100.0, 2),
    }

    curve = _downsample_curve(
        eff_dates,
        port_navs,
        bench_navs,
        dds,
        peak_idx=peak_idx,
        trough_idx=trough_idx,
        max_points=400,
    )

    # Annual returns breakdown
    year_end_idx: dict[str, int] = {}
    years_ordered: list[str] = []
    for idx, dt in enumerate(eff_dates):
        yr = dt[:4]
        if yr not in year_end_idx:
            years_ordered.append(yr)
        year_end_idx[yr] = idx

    annual_returns: list[dict[str, Any]] = []
    prev_end_idx = 0
    for yr in years_ordered:
        end_idx = year_end_idx[yr]
        p_ret = round((port_navs[end_idx] / port_navs[prev_end_idx] - 1.0) * 100.0, 2)
        b_ret: float | None = None
        ex_ret: float | None = None
        if bench_navs is not None and bench_navs[prev_end_idx] > 0.0:
            b_ret = round((bench_navs[end_idx] / bench_navs[prev_end_idx] - 1.0) * 100.0, 2)
            ex_ret = round(p_ret - b_ret, 2)
        annual_returns.append(
            {
                "year": yr,
                "portfolio_pct": p_ret,
                "benchmark_pct": b_ret,
                "excess_pct": ex_ret,
            }
        )
        prev_end_idx = end_idx

    # Holding contributions
    holding_contributions: list[dict[str, Any]] = []
    for i, sym in enumerate(symbols):
        s_map = holding_series[sym]
        p0 = s_map[effective_start]
        p1 = s_map[effective_end]
        h_ret = round((p1 / p0 - 1.0) * 100.0, 2) if p0 > 0.0 else None
        holding_contributions.append(
            {
                "symbol": sym,
                "name": holding_names.get(sym, sym),
                "weight_pct": round(norm_weights[i] * 100.0, 2),
                "total_return_pct": h_ret,
                "contribution_pct": round(contrib_acc[i] * 100.0, 2),
                "return_tier": holding_tiers[sym],
                "warnings": holding_warnings[sym],
            }
        )

    # Crisis stress-test windows
    stress_windows: list[dict[str, Any]] = []
    for win_id, win_label, w_start, w_end in _ETF_STRESS_WINDOWS:
        if common_earliest > w_start:
            stress_windows.append(
                {
                    "window_id": win_id,
                    "label": win_label,
                    "start_date": w_start,
                    "end_date": w_end,
                    "status": "unavailable_before_inception",
                    "limiting_symbol": limiting_symbol,
                    "portfolio_return_pct": None,
                    "portfolio_max_dd_pct": None,
                    "benchmark_return_pct": None,
                    "excess_return_pct": None,
                }
            )
            continue

        if effective_start > w_start or effective_end < w_start:
            stress_windows.append(
                {
                    "window_id": win_id,
                    "label": win_label,
                    "start_date": w_start,
                    "end_date": w_end,
                    "status": "outside_selected_lookback",
                    "limiting_symbol": None,
                    "portfolio_return_pct": None,
                    "portfolio_max_dd_pct": None,
                    "benchmark_return_pct": None,
                    "excess_return_pct": None,
                }
            )
            continue

        win_indices = [i for i, dt in enumerate(eff_dates) if w_start <= dt <= w_end]
        if len(win_indices) < 2:
            outside_window = effective_end < w_end
            stress_windows.append(
                {
                    "window_id": win_id,
                    "label": win_label,
                    "start_date": w_start,
                    "end_date": w_end,
                    "status": (
                        "outside_selected_lookback"
                        if outside_window
                        else "unavailable_before_inception"
                    ),
                    "limiting_symbol": None if outside_window else limiting_symbol,
                    "portfolio_return_pct": None,
                    "portfolio_max_dd_pct": None,
                    "benchmark_return_pct": None,
                    "excess_return_pct": None,
                }
            )
            continue

        w_dates = [eff_dates[i] for i in win_indices]
        w_port = [port_navs[i] for i in win_indices]
        w_p_ret = round((w_port[-1] / w_port[0] - 1.0) * 100.0, 2)
        _, w_p_dd, _, _, _, _, _ = _compute_series_drawdown(w_dates, w_port)
        w_b_ret: float | None = None
        w_ex_ret: float | None = None
        if bench_navs is not None and bench_navs[win_indices[0]] > 0.0:
            w_b_ret = round(
                (bench_navs[win_indices[-1]] / bench_navs[win_indices[0]] - 1.0) * 100.0, 2
            )
            w_ex_ret = round(w_p_ret - w_b_ret, 2)
        stress_windows.append(
            {
                "window_id": win_id,
                "label": win_label,
                "start_date": w_dates[0],
                "end_date": w_dates[-1],
                "status": "evaluated",
                "limiting_symbol": None,
                "portfolio_return_pct": w_p_ret,
                "portfolio_max_dd_pct": w_p_dd,
                "benchmark_return_pct": w_b_ret,
                "excess_return_pct": w_ex_ret,
            }
        )

    return {
        "available": True,
        "mode": payload.mode,
        "regime_summary": regime_summary,
        "effective_start_date": effective_start,
        "effective_end_date": effective_end,
        "trading_days": len(eff_dates),
        "limiting_symbol": limiting_symbol,
        "missing_dates_dropped": missing_dates_dropped,
        "rebalance_freq": payload.rebalance_freq,
        "benchmark": payload.benchmark,
        "fee_bps": payload.fee_bps,
        "data_warnings": data_warnings,
        "metrics": metrics,
        "curve": curve,
        "annual_returns": annual_returns,
        "holding_contributions": holding_contributions,
        "stress_windows": stress_windows,
    }


# ---------------------------------------------------------------------------
# Phase 3: Strategy Risk Alerts, Controlled Channel Push & Weekly Report Draft Handoff
# Pure read-only SQLite `mode=ro`, zero LLM calls, zero secret exposure.
# ---------------------------------------------------------------------------

_ALERT_SEVERITY_RANK: dict[str, int] = {"critical": 0, "warning": 1, "info": 2}
_ALERT_SEVERITY_TAG: dict[str, str] = {"critical": "严重", "warning": "预警", "info": "提示"}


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


def _build_alerts_markdown(
    alerts_payload: dict[str, Any],
    filtered_alerts: list[dict[str, Any]],
    *,
    min_severity: str,
) -> tuple[str, str]:
    as_of = alerts_payload.get("as_of_date") or "最新"
    counts = alerts_payload.get("counts") or {}
    title = f"策略风控预警简报（{as_of} · {len(filtered_alerts)}条）"
    lines = [
        f"# {title}",
        "",
        (
            f"- **数据截至**：`{as_of}` ｜ **筛选阈值**：`>={min_severity}` ｜ "
            f"**全量统计**：严重 {counts.get('critical', 0)} / 预警 {counts.get('warning', 0)} / 提示 {counts.get('info', 0)}"
        ),
        "",
    ]
    if not filtered_alerts:
        lines.append("当前无满足阈值的策略风控预警，持仓止损、排雷与市场土壤均处于正常观察区间。")
    else:
        lines.append("## 预警明细")
        lines.append("")
        for idx, item in enumerate(filtered_alerts, start=1):
            sev = str(item.get("severity") or "info")
            sev_tag = _ALERT_SEVERITY_TAG.get(sev, sev)
            sym_part = f" `{item['symbol']}`" if item.get("symbol") else ""
            dt_part = f"（{item['trade_date']}）" if item.get("trade_date") else ""
            lines.append(f"{idx}. **[{sev_tag}]{sym_part} {item['title']}**{dt_part}")
            lines.append(f"   - {item['detail']}")
    return title, "\n".join(lines).strip()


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


def _fmt_num(val: Any, suffix: str = "", signed: bool = False, digits: int = 2) -> str:
    num = _to_float(val)
    if num is None:
        return "N/A"
    fmt = f"{num:+.{digits}f}" if signed else f"{num:.{digits}f}"
    return f"{fmt}{suffix}"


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
