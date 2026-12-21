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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import fastapi
from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.observability import get_logger

from . import pit_lake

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

    try:
        with _open_ro(db_path) as conn:
            if _table_exists(conn, "market_regime_daily"):
                reg = conn.execute(
                    "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if reg is not None:
                    market_state = {
                        "as_of_date": str(reg["trade_date"]),
                        "regime_label": str(reg["regime_label"]),
                        "trend_score": reg["trend_score"],
                        "fan_rotation_speed": reg["fan_rotation_speed"],
                        "bubble_temp_score": reg["bubble_temp_score"],
                        "growth_vs_value_20d": reg["growth_vs_value_20d"],
                        "sentiment_phase": reg["sentiment_phase"],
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
                            "cash_period_ratio_pct": det.get("cash_period_ratio_pct"),
                            "with_kill_switch": {
                                "cagr_pct": with_ks.get("cagr_pct"),
                                "sharpe": with_ks.get("sharpe"),
                                "max_dd_pct": with_ks.get("max_dd_pct"),
                                "calmar": with_ks.get("calmar"),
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
        "intake_summary": _read_intake_summary(lake_root),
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
    sort_by: Literal["ret_20d", "ret_5d", "ret_60d", "max_dd_60d", "name"] = Query(
        "ret_20d",
        description="Sort field for Shenwan Level-1 industry cycle matrix.",
    ),
    limit: int = Query(
        31, ge=1, le=100, description="Maximum number of SW1 industry rows to return."
    ),
) -> dict[str, Any]:
    """Return Shenwan Level-1 (SW1) 31-industry return & drawdown cycle matrix plus PIT alt-series."""
    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "industries": [],
            "alt_series": [],
            "total": 0,
        }

    industries: list[dict[str, Any]] = []
    alt_series: list[dict[str, Any]] = []
    as_of_date: str | None = None

    try:
        with _open_ro(db_path) as conn:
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
                    industries.append(
                        {
                            "symbol": sym,
                            "name": str(lst[0]["name"] or sym),
                            "trade_date": latest_dt,
                            "latest_close": round(c0, 2),
                            "ret_5d_pct": ret_5d,
                            "ret_20d_pct": ret_20d,
                            "ret_60d_pct": ret_60d,
                            "max_dd_60d_pct": round(max_dd, 2),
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
    else:
        industries.sort(key=lambda x: _num_sort_key(x.get("ret_20d_pct")), reverse=True)

    total = len(industries)
    return {
        "available": True,
        "as_of_date": as_of_date,
        "industries": industries[:limit],
        "alt_series": alt_series,
        "total": total,
    }


def _evaluate_journal_entries(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    has_bars = _table_exists(conn, "bars_daily_raw")
    has_dim = _table_exists(conn, "dim_assets")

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

        entries.append(
            {
                "entry_id": str(r["entry_id"]),
                "symbol": sym,
                "name": name,
                "action": action,
                "trade_date": trade_date,
                "framework_id": r["framework_id"],
                "stop_loss_price": stop_px,
                "target_price": float(target_price) if target_price is not None else None,
                "position_size_pct": (
                    float(position_size_pct) if position_size_pct is not None else None
                ),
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
    """Return personal trade decision & intraday stop-loss journal entries plus post-mortem KPIs."""
    _, db_path = resolve_lake_db_path()
    if not db_path.is_file():
        return {
            "available": False,
            "reason": "pit_lake_not_found",
            "entries": [],
            "stats": {
                "total_decisions": 0,
                "open_count": 0,
                "closed_count": 0,
                "avg_slippage_bps": None,
                "logic_accuracy_pct": None,
                "avg_closed_pnl_pct": None,
                "discipline_violation_count": 0,
                "veto_violation_count": 0,
                "framework_red_violation_count": 0,
            },
        }

    try:
        with _open_ro(db_path) as conn:
            if not _table_exists(conn, "trade_decision_journal"):
                return {
                    "available": True,
                    "entries": [],
                    "stats": {
                        "total_decisions": 0,
                        "open_count": 0,
                        "closed_count": 0,
                        "avg_slippage_bps": None,
                        "logic_accuracy_pct": None,
                        "avg_closed_pnl_pct": None,
                        "discipline_violation_count": 0,
                        "veto_violation_count": 0,
                        "framework_red_violation_count": 0,
                    },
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
            "stats": {
                "total_decisions": 0,
                "open_count": 0,
                "closed_count": 0,
                "avg_slippage_bps": None,
                "logic_accuracy_pct": None,
                "avg_closed_pnl_pct": None,
                "discipline_violation_count": 0,
                "veto_violation_count": 0,
                "framework_red_violation_count": 0,
            },
        }

    logic_svc = getattr(getattr(request.app.state, "research", None), "logic", None)
    if logic_svc is not None and callable(getattr(logic_svc, "enrich_cockpit_journal", None)):
        entries = logic_svc.enrich_cockpit_journal(entries)

    return {"available": True, "entries": entries, "stats": stats}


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
