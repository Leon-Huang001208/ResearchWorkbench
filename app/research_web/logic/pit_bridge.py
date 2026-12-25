"""Read-only PIT lake bridge + global anchor & industry fallback reader for Logic OS.

Strict constraints:
- ZERO `research_engine` imports (enforced by `scripts/check_layer_boundaries.py`).
- Strictly read-only (`mode=ro`) SQLite access via `pit_lake.open_readonly`.
- APFS VolumeUUID guard when accessing `/Volumes/WorkDisk`.
- Graceful degradation to DataHub or honest `unavailable` / `L0_UNVERIFIED` / `manual_only`.
"""

from __future__ import annotations

import json
import math
import plistlib
import sqlite3
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..datahub import pit_facade
from .models import normalize_logic_symbol

log = get_logger(__name__)

EXPECTED_WORKDISK_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
WORKDISK_MOUNT = "/Volumes/WorkDisk"

_GLOBAL_CACHE_TTL_SEC = 900.0  # 15 minutes
_UUID_CACHE_TTL_SEC = 60.0
_MANUAL_ONLY_MARKETS = {"KR", "KS", "KQ", "JP", "T", "TW"}
_MANUAL_ONLY_SUFFIXES = (".KS", ".KQ", ".T", ".TW")

# Builtin minimal A-share alias dictionary used as offline fallback when PIT lake is absent.
_BUILTIN_COMPANY_ALIASES: dict[str, str] = {
    "禾盛新材": "002290.SZ",
    "锦和商管": "603682.SH",
    "艾芬达": "301575.SZ",
    "福赛科技": "301529.SZ",
    "斯菱股份": "301550.SZ",
    "斯菱智驱": "301550.SZ",
    "恒立液压": "601100.SH",
    "兆易创新": "603986.SH",
    "江波龙": "301308.SZ",
    "佰维存储": "688525.SH",
    "德明利": "001309.SZ",
    "澜起科技": "688008.SH",
    "中芯国际": "688981.SH",
    "寒武纪": "688256.SH",
    "拓普集团": "601689.SH",
    "三花智控": "002050.SZ",
    "绿的谐波": "688017.SH",
    "鸣志电器": "603728.SH",
    "贵州茅台": "600519.SH",
    "宁德时代": "300750.SZ",
}


def _safe_json_loads(raw: Any, default: Any) -> Any:
    if raw is None or raw == "":
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw))
    except (TypeError, ValueError):
        return default


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, name: str) -> set[str]:
    try:
        rows = conn.execute(f"PRAGMA table_info({name})").fetchall()
        return {str(r["name"]) for r in rows}
    except sqlite3.Error:
        return set()


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


class LogicPitBridge:
    """Read-only bridge to WorkDisk PIT lake and safe degradation helpers."""

    def __init__(self, research: Any | None = None) -> None:
        self.research = research
        self._lock = threading.RLock()
        self._uuid_check_cache: tuple[float, bool] | None = None
        self._anchor_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._company_dict_cache: tuple[float, dict[str, str]] | None = None

    def _verify_workdisk_ro(self, target: Path) -> bool:
        """Verify APFS VolumeUUID whenever reading under `/Volumes/WorkDisk`."""
        try:
            resolved = target.resolve()
        except OSError:
            resolved = target
        target_str = str(resolved)
        raw_str = str(target)
        if not (target_str.startswith(WORKDISK_MOUNT) or raw_str.startswith(WORKDISK_MOUNT)):
            return True
        now = time.monotonic()
        with self._lock:
            if self._uuid_check_cache and (now - self._uuid_check_cache[0]) < _UUID_CACHE_TTL_SEC:
                return self._uuid_check_cache[1]
        if not Path(WORKDISK_MOUNT).exists():
            with self._lock:
                self._uuid_check_cache = (now, False)
            return False
        ok = False
        try:
            proc = subprocess.run(
                ["diskutil", "info", "-plist", WORKDISK_MOUNT],
                capture_output=True,
                timeout=3,
                check=True,
            )
            info = plistlib.loads(proc.stdout)
            vol_uuid = str(info.get("VolumeUUID") or "").strip().upper()
            ok = vol_uuid == EXPECTED_WORKDISK_UUID
            if not ok:
                log.warning("logic_pit_workdisk_uuid_mismatch")
        except (
            OSError,
            subprocess.SubprocessError,
            plistlib.InvalidFileException,
            ValueError,
        ) as exc:
            log.warning("logic_pit_workdisk_probe_failed", error_type=type(exc).__name__)
            ok = False
        with self._lock:
            self._uuid_check_cache = (now, ok)
        return ok

    def _open_lake_ro(self) -> tuple[sqlite3.Connection | None, str | None]:
        try:
            root = pit_facade.select_root()
        except pit_facade.LakeDenied:
            log.warning("logic_pit_lake_denied")
            return None, "pit_lake_forbidden"
        db_path = root / pit_facade.DB
        if not self._verify_workdisk_ro(db_path):
            return None, "workdisk_unavailable"
        if not db_path.is_file():
            return None, "pit_lake_not_found"
        try:
            conn = pit_facade.open_readonly(db_path)
            return conn, None
        except (pit_facade.LakeDenied, sqlite3.Error, OSError) as exc:
            log.warning("logic_pit_open_failed", error_type=type(exc).__name__)
            return None, "pit_lake_read_error"

    def lookup_company_dictionary(self) -> dict[str, str]:
        """Return `{company_name: canonical_symbol}` from PIT `dim_assets` + builtin aliases."""
        now = time.monotonic()
        with self._lock:
            if (
                self._company_dict_cache is not None
                and (now - self._company_dict_cache[0]) < _GLOBAL_CACHE_TTL_SEC
            ):
                return dict(self._company_dict_cache[1])

        mapping: dict[str, str] = dict(_BUILTIN_COMPANY_ALIASES)
        conn, _ = self._open_lake_ro()
        if conn is not None:
            try:
                if _table_exists(conn, "dim_assets"):
                    rows = conn.execute(
                        "SELECT symbol, name FROM dim_assets WHERE asset_type = 'stock' AND name IS NOT NULL"
                    ).fetchall()
                    for r in rows:
                        name = str(r["name"] or "").strip()
                        sym = str(r["symbol"] or "").strip().upper()
                        if len(name) >= 2 and sym:
                            mapping[name] = sym
            except sqlite3.Error as exc:
                log.warning("logic_pit_company_dict_failed", error_type=type(exc).__name__)
            finally:
                conn.close()

        # Re-apply explicit aliases (e.g. renamed names like 斯菱智驱 -> 301550.SZ)
        for alias, sym in _BUILTIN_COMPANY_ALIASES.items():
            mapping.setdefault(alias, sym)

        with self._lock:
            self._company_dict_cache = (now, mapping)
        return dict(mapping)

    def get_layer1_forensic(self, symbol: str) -> dict[str, Any]:
        """Read Layer-1 PIT forensic data (`veto_flags_daily`, `financial_records_pit`, `holders_events_pit`, `bars_daily_raw`)."""
        try:
            sym = normalize_logic_symbol(symbol)
        except ValueError:
            return {
                "available": False,
                "source": "unavailable",
                "l0_status": "L0_UNVERIFIED",
                "reason": "invalid_symbol",
                "symbol": symbol,
            }

        conn, err = self._open_lake_ro()
        if conn is None:
            return {
                "available": False,
                "source": "unavailable",
                "l0_status": "L0_UNVERIFIED",
                "reason": err or "pit_lake_not_found",
                "symbol": sym,
                "veto": {"is_vetoed": False, "reasons": [], "trade_date": None},
                "financial_periods": {},
                "holders": [],
                "market": {},
                "red_flags": [],
            }

        asset_meta: dict[str, Any] = {}
        veto_info: dict[str, Any] = {"is_vetoed": False, "reasons": [], "trade_date": None}
        fin_periods: dict[str, dict[str, Any]] = {}
        holders_list: list[dict[str, Any]] = []
        market_info: dict[str, Any] = {}
        red_flags: list[dict[str, Any]] = []

        try:
            if _table_exists(conn, "dim_assets"):
                d_row = conn.execute(
                    "SELECT symbol, name, sector_sw1, sector_sw2, board_type, is_st FROM dim_assets WHERE symbol = ? LIMIT 1",
                    (sym,),
                ).fetchone()
                if d_row:
                    asset_meta = {
                        "symbol": str(d_row["symbol"]),
                        "name": str(d_row["name"] or sym),
                        "sector_sw1": str(d_row["sector_sw1"] or ""),
                        "sector_sw2": str(d_row["sector_sw2"] or ""),
                        "board_type": str(d_row["board_type"] or ""),
                        "is_st": bool(d_row["is_st"]),
                    }

            if _table_exists(conn, "veto_flags_daily"):
                v_row = conn.execute(
                    """
                    SELECT trade_date, is_vetoed, veto_reasons_json
                    FROM veto_flags_daily
                    WHERE symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
                if v_row:
                    reasons = _safe_json_loads(v_row["veto_reasons_json"], [])
                    if not isinstance(reasons, list):
                        reasons = [str(reasons)] if reasons else []
                    veto_info = {
                        "is_vetoed": bool(v_row["is_vetoed"]),
                        "reasons": [str(x) for x in reasons],
                        "trade_date": str(v_row["trade_date"]),
                    }
                    if veto_info["is_vetoed"]:
                        red_flags.append(
                            {
                                "code": "pit_veto_flag",
                                "severity": "danger",
                                "label": "PIT 一票否决红线触发",
                                "detail": " / ".join(veto_info["reasons"]) or "触发风控硬红线",
                            }
                        )

            if _table_exists(conn, "financial_records_pit"):
                cols = _table_columns(conn, "financial_records_pit")
                select_fields = [
                    c
                    for c in (
                        "business_date",
                        "available_at",
                        "report_type",
                        "value_num",
                        "roe_avg",
                        "net_profit",
                        "np_margin",
                        "gp_margin",
                        "yoy_ni",
                        "cash_div_ps",
                        "forecast_type",
                        "raw_json",
                        "source",
                    )
                    if c in cols
                ]
                if select_fields:
                    f_rows = conn.execute(
                        f"""
                        SELECT {', '.join(select_fields)}, julianday(available_at) AS instant
                        FROM financial_records_pit
                        WHERE symbol = ? AND julianday(available_at) <= julianday('now')
                        ORDER BY business_date DESC, instant DESC, available_at DESC
                        LIMIT 49
                        """,
                        (sym,),
                    ).fetchall()
                    # A tie across the row budget cannot establish a unique value.
                    boundary = None
                    if len(f_rows) > 48:
                        extra = f_rows.pop()
                        boundary = (extra["business_date"], extra["instant"])
                    margin_times = {}
                    for r in f_rows:
                        bdate = str(r["business_date"] or "")
                        if not bdate:
                            continue
                        raw = _safe_json_loads(r["raw_json"] if "raw_json" in cols else None, {})
                        if not isinstance(raw, dict):
                            raw = {}
                        entry = fin_periods.setdefault(
                            bdate,
                            {
                                "business_date": bdate,
                                "report_date": bdate,
                                "available_at": (
                                    str(r["available_at"] or "") if "available_at" in cols else ""
                                ),
                                "qdate": str(raw.get("qdate") or ""),
                                "revenue_yuan": None,
                                "revenue_yi": None,
                                "net_profit_yuan": None,
                                "net_profit_yi": None,
                                "deduct_net_profit_yi": None,
                                "roe_pct": None,
                                "gross_margin_pct": None,
                                "yoy_rev_pct": None,
                                "yoy_ni_pct": None,
                                "cash_div_ps": None,
                                "forecast_type": None,
                                "source": (
                                    str(r["source"] or "pit_lake")
                                    if "source" in cols
                                    else "pit_lake"
                                ),
                            },
                        )
                        rev_raw = _to_float(raw.get("revenue"))
                        if rev_raw is not None and entry["revenue_yuan"] is None:
                            entry["revenue_yuan"] = rev_raw
                            entry["revenue_yi"] = round(rev_raw / 1e8, 4)

                        np_raw = _to_float(raw.get("parent_netprofit"))
                        if np_raw is None and "net_profit" in cols:
                            np_raw = _to_float(r["net_profit"])
                        if np_raw is not None and entry["net_profit_yuan"] is None:
                            entry["net_profit_yuan"] = np_raw
                            entry["net_profit_yi"] = round(np_raw / 1e8, 4)

                        deduct_raw = _to_float(raw.get("deduct_netprofit"))
                        if deduct_raw is not None and entry["deduct_net_profit_yi"] is None:
                            entry["deduct_net_profit_yi"] = round(deduct_raw / 1e8, 4)

                        roe_pct = _to_float(raw.get("weightavg_roe_pct"))
                        if roe_pct is None and "roe_avg" in cols:
                            rv = _to_float(r["roe_avg"])
                            if rv is not None:
                                roe_pct = round(rv * 100.0, 2) if abs(rv) <= 2.0 else round(rv, 2)
                        if roe_pct is not None and entry["roe_pct"] is None:
                            entry["roe_pct"] = round(roe_pct, 2)

                        gm_pct = _to_float(raw.get("gross_margin_pct"))
                        if gm_pct is None and "gp_margin" in cols:
                            gv = _to_float(r["gp_margin"])
                            if gv is not None:
                                gm_pct = round(gv * 100.0, 2) if abs(gv) <= 2.0 else round(gv, 2)
                        if gm_pct is not None:
                            instant = r["instant"]
                            value = round(gm_pct, 2)
                            source = str(r["source"] or "").strip() if "source" in cols else ""
                            if bdate not in margin_times:
                                margin_times[bdate] = instant
                                entry["gross_margin_pct"] = value
                                entry["margin_source"] = source
                                entry["margin_available_at"] = str(r["available_at"] or "")
                            elif (
                                margin_times[bdate] == instant
                                and entry["gross_margin_pct"] == value
                                and source
                                and (not entry["margin_source"] or source < entry["margin_source"])
                            ):
                                # Equal facts must cite the same source regardless of insertion order.
                                entry["margin_source"] = source
                                entry["margin_available_at"] = str(r["available_at"] or "")
                            if margin_times[bdate] == instant and (
                                (bdate, instant) == boundary or entry["gross_margin_pct"] != value
                            ):
                                entry["gross_margin_pct"] = None
                                entry["margin_source"] = None

                        yoy_rev = _to_float(raw.get("yoy_rev_pct"))
                        if yoy_rev is not None and entry["yoy_rev_pct"] is None:
                            entry["yoy_rev_pct"] = round(yoy_rev, 2)

                        yoy_ni = _to_float(raw.get("yoy_ni_pct"))
                        if yoy_ni is None and "yoy_ni" in cols:
                            yv = _to_float(r["yoy_ni"])
                            if yv is not None:
                                yoy_ni = round(yv * 100.0, 2) if abs(yv) <= 5.0 else round(yv, 2)
                        if yoy_ni is not None and entry["yoy_ni_pct"] is None:
                            entry["yoy_ni_pct"] = round(yoy_ni, 2)

                        if "cash_div_ps" in cols and r["cash_div_ps"] is not None:
                            entry["cash_div_ps"] = _to_float(r["cash_div_ps"])
                        if "forecast_type" in cols and r["forecast_type"]:
                            entry["forecast_type"] = str(r["forecast_type"])

            if _table_exists(conn, "holders_events_pit"):
                h_rows = conn.execute(
                    """
                    SELECT record_type, business_date, holder_name, holder_count, holder_chg_pct, hold_ratio_pct
                    FROM holders_events_pit
                    WHERE symbol = ?
                    ORDER BY business_date DESC
                    LIMIT 12
                    """,
                    (sym,),
                ).fetchall()
                for hr in h_rows:
                    holders_list.append(
                        {
                            "record_type": str(hr["record_type"] or ""),
                            "business_date": str(hr["business_date"] or ""),
                            "holder_name": str(hr["holder_name"] or ""),
                            "holder_count": _to_float(hr["holder_count"]),
                            "holder_chg_pct": (
                                round(float(hr["holder_chg_pct"]), 2)
                                if hr["holder_chg_pct"] is not None
                                else None
                            ),
                            "hold_ratio_pct": (
                                round(float(hr["hold_ratio_pct"]), 2)
                                if hr["hold_ratio_pct"] is not None
                                else None
                            ),
                        }
                    )

            if _table_exists(conn, "bars_daily_raw"):
                b_rows = conn.execute(
                    """
                    SELECT trade_date, close, pct_chg, volume, turnover_rate_pct, pe_ttm, pb_mrq, ps_ttm, is_st
                    FROM bars_daily_raw
                    WHERE symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 65
                    """,
                    (sym,),
                ).fetchall()
                if b_rows:
                    latest = b_rows[0]
                    closes = [
                        float(x["close"])
                        for x in b_rows
                        if x["close"] is not None and float(x["close"]) > 0
                    ]
                    ret20 = (
                        round((closes[0] / closes[20] - 1.0) * 100.0, 2)
                        if len(closes) > 20
                        else None
                    )
                    ret60 = (
                        round((closes[0] / closes[60] - 1.0) * 100.0, 2)
                        if len(closes) > 60
                        else None
                    )
                    market_info = {
                        "as_of_date": str(latest["trade_date"]),
                        "close": (
                            round(float(latest["close"]), 2)
                            if latest["close"] is not None
                            else None
                        ),
                        "pct_chg": (
                            round(float(latest["pct_chg"]), 2)
                            if latest["pct_chg"] is not None
                            else None
                        ),
                        "turnover_rate_pct": (
                            round(float(latest["turnover_rate_pct"]), 2)
                            if latest["turnover_rate_pct"] is not None
                            else None
                        ),
                        "pe_ttm": (
                            round(float(latest["pe_ttm"]), 2)
                            if latest["pe_ttm"] is not None
                            else None
                        ),
                        "pb_mrq": (
                            round(float(latest["pb_mrq"]), 2)
                            if latest["pb_mrq"] is not None
                            else None
                        ),
                        "ps_ttm": (
                            round(float(latest["ps_ttm"]), 2)
                            if latest["ps_ttm"] is not None
                            else None
                        ),
                        "is_st": bool(latest["is_st"]),
                        "ret20_pct": ret20,
                        "ret60_pct": ret60,
                    }
        except sqlite3.Error as exc:
            log.warning("logic_pit_forensic_read_failed", symbol=sym, error_type=type(exc).__name__)
        finally:
            conn.close()

        # Derive Layer-1 deterministic red flags from PIT data
        if asset_meta.get("is_st") or market_info.get("is_st"):
            red_flags.append(
                {
                    "code": "is_st",
                    "severity": "danger",
                    "label": "ST/退市风险警示",
                    "detail": "PIT 底盘标记为 ST 风险警示标的",
                }
            )
        sorted_periods = sorted(
            fin_periods.values(), key=lambda x: x["business_date"], reverse=True
        )
        latest_fin = sorted_periods[0] if sorted_periods else None
        if latest_fin:
            np_yi = latest_fin.get("net_profit_yi")
            yoy_ni = latest_fin.get("yoy_ni_pct")
            if np_yi is not None and np_yi < 0:
                red_flags.append(
                    {
                        "code": "loss_making",
                        "severity": "danger",
                        "label": "最新报告期亏损",
                        "detail": f"{latest_fin['business_date']} 归母净利润 {np_yi:.2f} 亿元",
                    }
                )
            elif yoy_ni is not None and yoy_ni <= -40.0:
                red_flags.append(
                    {
                        "code": "profit_plunge",
                        "severity": "warn",
                        "label": "业绩大幅下滑",
                        "detail": f"{latest_fin['business_date']} 归母净利润同比 {yoy_ni:+.1f}%",
                    }
                )
        for h in holders_list[:2]:
            chg = h.get("holder_chg_pct")
            if h.get("record_type") == "holder_count" and chg is not None and chg >= 35.0:
                red_flags.append(
                    {
                        "code": "holder_count_surge",
                        "severity": "warn",
                        "label": "股东户数大幅发散",
                        "detail": f"{h['business_date']} 股东户数环比 +{chg:.1f}%，筹码趋于分散",
                    }
                )
                break

        has_any = bool(asset_meta or fin_periods or market_info or veto_info.get("trade_date"))
        holders_summary = None
        if holders_list:
            latest_h = holders_list[0]
            h_parts = []
            if latest_h.get("holder_count") is not None:
                h_parts.append(f"股东户数 {int(latest_h['holder_count'])}")
            if latest_h.get("holder_chg_pct") is not None:
                h_parts.append(f"环比 {latest_h['holder_chg_pct']:+.1f}%")
            if latest_h.get("business_date"):
                h_parts.append(f"截至 {latest_h['business_date']}")
            holders_summary = " · ".join(h_parts) or None
        return {
            "available": has_any,
            "found": has_any,
            "source": "pit_lake" if has_any else "unavailable",
            "l0_status": "L0_VERIFIED" if fin_periods else "L0_UNVERIFIED",
            "symbol": sym,
            "is_st": bool(asset_meta.get("is_st") or market_info.get("is_st")),
            "asset": asset_meta,
            "veto": veto_info,
            "veto_triggered": bool(veto_info.get("is_vetoed")),
            "veto_reasons": list(veto_info.get("reasons") or []),
            "latest_financial": latest_fin,
            "financial_periods": fin_periods,
            "holders": holders_list[:6],
            "holders_summary": holders_summary,
            "market": market_info,
            "red_flags": red_flags,
        }

    def get_global_anchor_quotes(self, anchors: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Return quotes/trends for global anchors with 15-min cache and honest `manual_only`/`unavailable`."""
        now = time.monotonic()
        results: list[dict[str, Any]] = []
        pit_needed: list[tuple[int, dict[str, Any]]] = []

        for idx, raw_anchor in enumerate(anchors):
            anchor = dict(raw_anchor)
            sym = str(anchor.get("symbol") or "").strip().upper()
            market = str(anchor.get("market") or "").strip().upper()
            is_manual = (
                bool(anchor.get("manual_only"))
                or market in _MANUAL_ONLY_MARKETS
                or any(sym.endswith(suf) for suf in _MANUAL_ONLY_SUFFIXES)
            )
            if is_manual:
                results.append(
                    {
                        **anchor,
                        "status": "manual_only",
                        "source": "manual_only",
                        "close": None,
                        "pct_chg": None,
                        "ret20_pct": None,
                        "above_ma60": None,
                        "as_of_date": None,
                    }
                )
                continue

            with self._lock:
                cached = self._anchor_cache.get(sym)
            if cached and (now - cached[0]) < _GLOBAL_CACHE_TTL_SEC:
                results.append({**anchor, **cached[1]})
            else:
                results.append({**anchor, "status": "unavailable", "source": "unavailable"})
                pit_needed.append((idx, anchor))

        if pit_needed:
            conn, _ = self._open_lake_ro()
            if conn is not None:
                try:
                    if _table_exists(conn, "bars_daily_raw"):
                        for idx, anchor in pit_needed:
                            sym = str(anchor.get("symbol") or "").strip().upper()
                            candidates = [sym]
                            if sym.endswith(".US"):
                                candidates.append(sym[:-3])
                            rows = []
                            for cand in candidates:
                                rows = conn.execute(
                                    """
                                    SELECT trade_date, close, pct_chg
                                    FROM bars_daily_raw
                                    WHERE symbol = ?
                                    ORDER BY trade_date DESC
                                    LIMIT 65
                                    """,
                                    (cand,),
                                ).fetchall()
                                if rows:
                                    break
                            if rows:
                                closes = [
                                    float(r["close"])
                                    for r in rows
                                    if r["close"] is not None and float(r["close"]) > 0
                                ]
                                if closes:
                                    ma60 = sum(closes[:60]) / min(60, len(closes))
                                    ret20 = (
                                        round((closes[0] / closes[20] - 1.0) * 100.0, 2)
                                        if len(closes) > 20
                                        else None
                                    )
                                    quote_payload = {
                                        "status": "live",
                                        "source": "pit_lake",
                                        "as_of_date": str(rows[0]["trade_date"]),
                                        "close": round(closes[0], 2),
                                        "pct_chg": (
                                            round(float(rows[0]["pct_chg"]), 2)
                                            if rows[0]["pct_chg"] is not None
                                            else None
                                        ),
                                        "ret20_pct": ret20,
                                        "above_ma60": bool(closes[0] > ma60),
                                    }
                                    with self._lock:
                                        self._anchor_cache[sym] = (now, quote_payload)
                                    results[idx] = {**anchor, **quote_payload}
                except sqlite3.Error as exc:
                    log.warning("logic_pit_global_anchor_failed", error_type=type(exc).__name__)
                finally:
                    conn.close()

        return results

    def get_industry_metrics(self, sw1_industries: list[str]) -> dict[str, Any]:
        """Return PIT SW1 momentum metrics and honest GSDatabase crowding degradation."""
        wanted = [str(x).strip() for x in sw1_industries if str(x).strip()]
        sw1_items: list[dict[str, Any]] = []
        pit_available = False

        if wanted:
            conn, _ = self._open_lake_ro()
            if conn is not None:
                try:
                    if _table_exists(conn, "index_daily_bars"):
                        pit_available = True
                        for name in wanted:
                            rows = conn.execute(
                                """
                                SELECT symbol, name, trade_date, close
                                FROM index_daily_bars
                                WHERE kind = 'sw1' AND name = ?
                                ORDER BY trade_date DESC
                                LIMIT 65
                                """,
                                (name,),
                            ).fetchall()
                            closes = [
                                float(r["close"])
                                for r in rows
                                if r["close"] is not None and float(r["close"]) > 0
                            ]
                            if len(closes) >= 21:
                                ma60 = sum(closes[:60]) / min(60, len(closes))
                                ret20 = round((closes[0] / closes[20] - 1.0) * 100.0, 2)
                                base60 = closes[min(60, len(closes) - 1)]
                                ret60 = round((closes[0] / base60 - 1.0) * 100.0, 2)
                                sw1_items.append(
                                    {
                                        "name": name,
                                        "symbol": str(rows[0]["symbol"]),
                                        "as_of_date": str(rows[0]["trade_date"]),
                                        "trade_date": str(rows[0]["trade_date"]),
                                        "latest_close": round(closes[0], 2),
                                        "ret20_pct": ret20,
                                        "ret_20d_pct": ret20,
                                        "ret60_pct": ret60,
                                        "ret_60d_pct": ret60,
                                        "above_ma60": bool(closes[0] > ma60),
                                        "available": True,
                                        "source": "pit_lake",
                                        "status": "live",
                                    }
                                )
                            else:
                                sw1_items.append(
                                    {"name": name, "available": False, "status": "unavailable"}
                                )
                except sqlite3.Error as exc:
                    log.warning("logic_pit_industry_metrics_failed", error_type=type(exc).__name__)
                finally:
                    conn.close()

        gs_status = {
            "available": False,
            "status": "unavailable",
            "reason": "gsdatabase_unconfigured",
        }
        datahub = getattr(self.research, "datahub", None)
        if datahub is not None:
            connections = getattr(datahub, "connections", None)
            if connections is not None and callable(getattr(connections, "configured", None)):
                try:
                    if connections.configured("gsdatabase"):
                        gs_status = {
                            "available": True,
                            "status": "configured_standby",
                            "reason": "on_demand_query",
                        }
                except Exception as exc:  # noqa: BLE001 - safe degradation
                    log.debug("logic_pit_gsdatabase_probe_skipped", error_type=type(exc).__name__)

        for item in sw1_items:
            item.setdefault("crowding_status", gs_status["status"])

        return {
            "pit_available": pit_available,
            "status": "live" if pit_available else "unavailable",
            "items": sw1_items,
            "sw1_momentum": sw1_items,
            "gs_crowding": gs_status,
        }

    def get_pit_diagnose(self, symbol: str) -> dict[str, Any]:
        """Safely invoke `pit_diagnose_stock` for 7D resonance backfill."""
        from ..mcp_facade.pit_research_bridge import pit_diagnose_stock

        try:
            return pit_diagnose_stock(symbol)
        except Exception as exc:  # noqa: BLE001
            log.warning("logic_pit_diagnose_failed", error_type=type(exc).__name__)
            return {"available": False, "found": False, "reason": "pit_diagnose_unavailable"}
