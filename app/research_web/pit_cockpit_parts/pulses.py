"""Macro PIT pulse and Barra CNE6 style factor pulse readers."""

from __future__ import annotations

import sqlite3
from typing import Any

from ._facade import _facade


def _read_macro_pit_pulse(conn: sqlite3.Connection) -> dict[str, Any]:
    """Read local PIT macro pulse series (latest value, deltas, 60D/250D series)."""
    fac = _facade()
    if not fac._table_exists(conn, "macro_series_pit"):
        return {"available": False, "as_of_date": None, "series": {}}
    cols = fac._table_columns(conn, "macro_series_pit")
    has_freq = "frequency" in cols
    select_sql = (
        "SELECT business_date, value, frequency FROM macro_series_pit"
        if has_freq
        else "SELECT business_date, value, NULL AS frequency FROM macro_series_pit"
    )
    series: dict[str, dict[str, Any]] = {}
    as_of_date: str | None = None
    for sid, label, group, unit in fac._MACRO_PULSE_SPECS:
        rows = conn.execute(
            f"{select_sql} WHERE series_id = ? AND value IS NOT NULL ORDER BY business_date DESC LIMIT 250",
            (sid,),
        ).fetchall()
        if not rows:
            continue
        pts: list[dict[str, Any]] = []
        freq = "daily"
        for r in reversed(rows):
            fv = fac._to_float(r["value"])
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
    fac = _facade()
    if not fac._table_exists(conn, "cne6_risk_daily"):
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
        fval = fac._to_float(r["factor_return"])
        if not fname or fval is None:
            continue
        by_factor.setdefault(fname, []).append(fval)

    if not by_factor:
        return {"available": False, "as_of_date": None, "factors": []}

    core_map = dict(fac._CNE6_CORE_STYLES)
    selected_names = [name for name, _ in fac._CNE6_CORE_STYLES if name in by_factor]
    if not selected_names:
        selected_names = sorted(by_factor.keys())

    factors: list[dict[str, Any]] = []
    for fname in selected_names:
        rets = by_factor[fname]
        factors.append(
            {
                "factor_name": fname,
                "label": core_map.get(fname, fname),
                "ret_5d_pct": fac._compound_return_pct(rets[-5:]) if len(rets) >= 5 else None,
                "ret_20d_pct": fac._compound_return_pct(rets[-20:]) if len(rets) >= 20 else None,
                "ret_60d_pct": fac._compound_return_pct(rets[-60:]) if len(rets) >= 60 else None,
            }
        )
    return {
        "available": bool(factors),
        "as_of_date": latest_dt,
        "factors": factors,
    }
