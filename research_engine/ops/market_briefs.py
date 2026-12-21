"""Multi-frequency market briefs (Pre-Market, Midday, Post-Close) & shared PIT context.

Topic 0 architecture compliance:
- ZERO raw external `urllib` crawlers (Sina/Tencent/WSCN/CLS/Baidu/Eastmoney).
- All live external market, news, calendar, and quote fetches go through
  `research_engine.ops.datahub_client.DataHubToolClient` (local Research Web
  DataHub HTTP/MCP tool endpoint), strictly obeying `layer-boundaries.json`
  (zero imports of `app.research_web`).
- When DataHub is unreachable, callers fall back strictly to the latest local
  PIT lake snapshot with an explicit `data_degraded=True` flag so cards render
  the red degraded warning banner instead of silently crawling external sites.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    utc_now_iso,
    verify_workdisk_identity,
)
from research_engine.ops.feishu_cards import (
    DEFAULT_COCKPIT_URL,
    build_daily_post_close_card,
    build_journal_list_card,
    build_midday_card,
    build_pre_market_card,
    regime_zh,
)

log = logging.getLogger(__name__)

BEIJING_TZ_OFFSET = timedelta(hours=8)

CROSS_ASSET_SPECS: tuple[tuple[str, str, str], ...] = (
    ("000001.SH", "上证指数", "bars"),
    ("399006.SZ", "创业板指", "bars"),
    ("000680.SH", "科创综指", "bars"),
    ("HSI.HK", "恒生指数", "bars"),
    ("HSTECH.HK", "恒生科技", "bars"),
    ("IXIC.US", "纳斯达克", "bars"),
    ("GC.CMX", "COMEX黄金", "bars"),
    ("CN_BOND_10Y", "10Y国债收益率", "yield"),
)

OVERNIGHT_INDEX_ORDER: tuple[tuple[str, str, bool, bool], ...] = (
    ("FTSE_A50", "富时A50期指", False, False),
    ("NASDAQ", "纳斯达克", False, False),
    ("SP500", "标普500", False, False),
    ("DJI", "道琼斯", False, False),
    ("HXC", "纳斯达克金龙", False, False),
    ("HSI", "恒生指数", False, False),
    ("HSTECH", "恒生科技", False, False),
    ("XAUUSD", "现货黄金", False, False),
    ("WTI", "WTI 原油", False, False),
    ("USDCNH", "离岸人民币", False, True),
)

MIDDAY_INDEX_ORDER: tuple[tuple[str, str], ...] = (
    ("SSE", "上证指数"),
    ("SZSE", "深证成指"),
    ("CHINEXT", "创业板指"),
    ("STAR_ALL", "科创综指"),
    ("HSI", "恒生指数"),
    ("HSTECH", "恒生科技"),
)

_INDEX_ALIAS_TO_CANONICAL: dict[str, str] = {
    "000001.SH": "SSE",
    "SH000001": "SSE",
    "SSE": "SSE",
    "399001.SZ": "SZSE",
    "SZ399001": "SZSE",
    "SZSE": "SZSE",
    "399006.SZ": "CHINEXT",
    "SZ399006": "CHINEXT",
    "CHINEXT": "CHINEXT",
    "000680.SH": "STAR_ALL",
    "SH000680": "STAR_ALL",
    "STAR_ALL": "STAR_ALL",
    "HSI.HK": "HSI",
    "HKHSI": "HSI",
    "HSI": "HSI",
    "HSTECH.HK": "HSTECH",
    "HKHSTECH": "HSTECH",
    "HSTECH": "HSTECH",
    "IXIC.US": "NASDAQ",
    "USIXIC": "NASDAQ",
    "NASDAQ": "NASDAQ",
    "SPX.US": "SP500",
    "USINX": "SP500",
    "SP500": "SP500",
    "DJI.US": "DJI",
    "USDJI": "DJI",
    "DJI": "DJI",
    "HXC.US": "HXC",
    "USHXC": "HXC",
    "HXC": "HXC",
    "CHA50.SGX": "FTSE_A50",
    "FTSE_A50": "FTSE_A50",
    "GC.CMX": "XAUUSD",
    "COMEXGC": "XAUUSD",
    "XAUUSD": "XAUUSD",
    "XAU": "XAUUSD",
    "WTI": "WTI",
    "CL": "WTI",
    "USOIL": "WTI",
    "CRUDE_WTI": "WTI",
    "USDCNH": "USDCNH",
}


def _beijing_now() -> datetime:
    return datetime.now(UTC) + BEIJING_TZ_OFFSET


def _resolve_datahub_client(datahub_client: Any = None) -> Any:
    """Return injected DataHubToolClient or construct the official default client lazily."""
    if datahub_client is not None:
        return datahub_client
    try:
        from research_engine.ops.datahub_client import DataHubToolClient

        return DataHubToolClient()
    except Exception as exc:  # noqa: BLE001
        log.warning("datahub_client_unavailable error=%s", exc)
        return None


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, name: str) -> set[str]:
    if not _table_exists(conn, name):
        return set()
    try:
        return {str(r[1]) for r in conn.execute(f'PRAGMA table_info("{name}")').fetchall()}
    except sqlite3.Error:
        return set()


def _business_days_between(d_old: str, d_new: str) -> int:
    try:
        a = date.fromisoformat(d_old[:10])
        b = date.fromisoformat(d_new[:10])
    except ValueError:
        return 0
    if b <= a:
        return 0
    days = 0
    cur = a + timedelta(days=1)
    while cur <= b:
        if cur.weekday() < 5:
            days += 1
        cur += timedelta(days=1)
    return days


def is_a_share_trading_day(
    target_date: str | date | None = None,
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> bool:
    """Return True if `target_date` (default Beijing today) is an A-share trading day.

    Checks DataHub `get_trading_calendar` when a client is supplied, then local PIT
    `trading_calendar`, and always returns False on weekends.
    """
    if isinstance(target_date, date):
        dt = target_date
    elif isinstance(target_date, str) and len(target_date) >= 10:
        dt = date.fromisoformat(target_date[:10])
    else:
        dt = _beijing_now().date()
    if dt.weekday() >= 5:
        return False
    iso = dt.isoformat()

    if datahub_client is not None:
        try:
            env = datahub_client.execute_tool_sync(
                "get_trading_calendar",
                {"market": "CN", "start_date": iso, "end_date": iso},
            )
            if isinstance(env, dict) and env.get("ok"):
                rows = env.get("rows") or []
                for r in rows:
                    r_dt = str(r.get("trade_date") or r.get("date") or "")[:10]
                    if r_dt == iso:
                        flag = r.get("is_trading_day")
                        if flag is None:
                            flag = r.get("is_open")
                        if flag is not None:
                            return (
                                bool(int(flag))
                                if isinstance(flag, (int, float, str))
                                else bool(flag)
                            )
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_trading_calendar_check_failed date=%s error=%s", iso, exc)

    if db_path.is_file():
        try:
            with connect_research(db_path=db_path, readonly=True) as conn:
                if _table_exists(conn, "trading_calendar"):
                    row = conn.execute(
                        "SELECT is_trading_day FROM trading_calendar WHERE trade_date = ? ORDER BY market ASC LIMIT 1",
                        (iso,),
                    ).fetchone()
                    if row is not None:
                        return int(row[0]) == 1
        except sqlite3.Error as exc:
            log.warning("trading_calendar_check_failed date=%s error=%s", iso, exc)
    return True


def evaluate_data_freshness(
    as_of_date: str | None,
    *,
    ref_date: str | None = None,
    stale_after_bdays: int = 1,
) -> dict[str, Any]:
    ref = ref_date or _beijing_now().date().isoformat()
    if not as_of_date:
        return {
            "as_of_date": None,
            "ref_date": ref,
            "lag_business_days": None,
            "is_stale": True,
            "warning_text": "研究湖尚无可用行情日期，请先运行盘后增量同步。",
        }
    lag = _business_days_between(as_of_date, ref)
    is_stale = lag > stale_after_bdays
    warn = (
        f"A股行情停留在 {as_of_date}（较 {ref} 已滞后约 {lag} 个工作日），以下结论基于最近入库截面。"
        if is_stale
        else ""
    )
    return {
        "as_of_date": as_of_date,
        "ref_date": ref,
        "lag_business_days": lag,
        "is_stale": is_stale,
        "warning_text": warn,
    }


def compose_action_discipline(
    ms: dict[str, Any],
    *,
    regime_headline: str = "",
) -> str:
    """Synthesize a contradiction-free execution guideline combining soil + fan + bubble."""
    regime = str(ms.get("regime") or "range_chop")
    fan = _f(ms.get("fan_rotation_speed"))
    bub = _f(ms.get("bubble_temp_score"))
    gvv = _f(ms.get("growth_vs_value_20d"))

    parts: list[str] = []
    if regime == "bear_defensive":
        parts.append("熊市防御主导，严控权益暴露，以国债/黄金/现金盾保护本金")
    elif regime == "bubble_overheat" or (bub is not None and bub >= 85.0):
        parts.append("泡沫温度进入警戒区，锁定总仓位上限并逢高兑现高波仓位")
    elif regime == "bull_main_wave":
        parts.append("右侧主升浪确认，积极配置顺风主线与高弹性量化框架")
    elif regime == "rebound_rotation":
        parts.append("结构反弹轮动期，可保留右侧弹性与红利哑铃")
    else:
        parts.append("箱体震荡防抖，保持均衡仓位、高抛低吸不恋战")

    if fan is not None and fan >= 80.0:
        parts.append(
            f"但电风扇轮动高达 {fan:.1f}（≥80 警戒线），严禁追高打板，仅逢回踩低吸分批执行"
        )
    elif fan is not None and fan >= 70.0:
        parts.append(f"电风扇速度 {fan:.1f} 偏快，切忌追涨当日领涨板块")

    if gvv is not None and gvv <= -4.0 and regime in {"rebound_rotation", "range_chop"}:
        parts.append("近 20 日价值/红利明显占优，进攻仓位优先依托低波红利底仓")
    elif gvv is not None and gvv >= 4.0 and regime in {"bull_main_wave", "rebound_rotation"}:
        parts.append("成长风格占优，右侧弹性可适度向景气主线倾斜")

    if not parts and regime_headline:
        return regime_headline
    return "；".join(parts) + "。"


def _query_regime_and_deltas(
    conn: sqlite3.Connection,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if not _table_exists(conn, "market_regime_daily"):
        return {}, {}, {}
    rows = conn.execute(
        "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 30"
    ).fetchall()
    if not rows:
        return {}, {}, {}
    cur = dict(rows[0])
    raw_details = cur.get("details_json")
    details: dict[str, Any] = {}
    if isinstance(raw_details, str) and raw_details.strip():
        try:
            loaded = json.loads(raw_details)
            if isinstance(loaded, dict):
                details = loaded
        except ValueError:
            details = {}
    ms = {
        "as_of_date": str(cur["trade_date"]),
        "regime": str(cur["regime_label"]),
        "trend_score": _f(cur.get("trend_score")),
        "breadth_up_ratio": _f(cur.get("breadth_up_ratio")),
        "pct_above_ma20": _f(cur.get("pct_above_ma20")),
        "pct_above_ma60": _f(cur.get("pct_above_ma60")),
        "limit_up_count": cur.get("limit_up_count"),
        "limit_down_count": cur.get("limit_down_count"),
        "sentiment_phase": str(cur.get("sentiment_phase") or "unknown"),
        "fan_rotation_speed": _f(cur.get("fan_rotation_speed")),
        "bubble_temp_score": _f(cur.get("bubble_temp_score")),
        "erp_spread": _f(cur.get("erp_spread")),
        "growth_vs_value_20d": _f(cur.get("growth_vs_value_20d")),
        "large_vs_small_20d": _f(cur.get("large_vs_small_20d")),
        "volume_expansion_ratio": _f(details.get("volume_expansion_ratio")),
        "consec_limit_up_count": (
            int(details["consec_limit_up_count"])
            if details.get("consec_limit_up_count") is not None
            else None
        ),
        "broken_limit_up_count": (
            int(details["broken_limit_up_count"])
            if details.get("broken_limit_up_count") is not None
            else None
        ),
        "broken_board_rate": _f(details.get("broken_board_rate")),
        "median_pe": _f(details.get("median_pe")),
    }

    # Backfill live breadth / limit-up-down / MA20-MA60 / ERP / Dividend-vs-Micro from local bars
    as_of_dt = ms["as_of_date"]
    need_breadth = ms["breadth_up_ratio"] is None or (
        (ms.get("limit_up_count") or 0) == 0 and (ms.get("limit_down_count") or 0) == 0
    )
    need_ma = ms["pct_above_ma20"] is None or ms["pct_above_ma60"] is None
    need_erp = ms["erp_spread"] is None
    if _table_exists(conn, "bars_daily_raw"):
        bar_cols = _table_columns(conn, "bars_daily_raw")
        if need_breadth and "pct_chg" in bar_cols:
            has_hi_close = "high" in bar_cols and "close" in bar_cols
            broken_expr = (
                "SUM(CASE WHEN pct_chg < 9.5 AND close > 0 AND high > 0 "
                "AND (1.0 + pct_chg / 100.0) > 0 "
                "AND high >= (close / (1.0 + pct_chg / 100.0)) * 1.095 "
                "THEN 1 ELSE 0 END) AS broken_c"
                if has_hi_close
                else "0 AS broken_c"
            )
            brow = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS tot,
                    SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_c,
                    SUM(CASE WHEN pct_chg >= 9.5 THEN 1 ELSE 0 END) AS lu_c,
                    SUM(CASE WHEN pct_chg <= -9.5 THEN 1 ELSE 0 END) AS ld_c,
                    {broken_expr}
                FROM bars_daily_raw
                WHERE asset_type = 'stock' AND trade_date = ? AND pct_chg IS NOT NULL
                """,
                (as_of_dt,),
            ).fetchone()
            if brow and (brow["tot"] or 0) > 0:
                if ms["breadth_up_ratio"] is None:
                    ms["breadth_up_ratio"] = round(float(brow["up_c"] or 0) / float(brow["tot"]), 4)
                if (ms.get("limit_up_count") or 0) == 0 and (ms.get("limit_down_count") or 0) == 0:
                    lu_val = int(brow["lu_c"] or 0)
                    ld_val = int(brow["ld_c"] or 0)
                    ms["limit_up_count"] = lu_val
                    ms["limit_down_count"] = ld_val
                    if has_hi_close and (ms.get("broken_limit_up_count") or 0) == 0:
                        brk_val = int(brow["broken_c"] or 0)
                        ms["broken_limit_up_count"] = brk_val
                        denom = lu_val + brk_val
                        if denom > 0:
                            ms["broken_board_rate"] = round(brk_val / denom, 4)
        if need_ma:
            td_rows = conn.execute(
                """
                SELECT DISTINCT trade_date FROM bars_daily_raw
                WHERE asset_type = 'stock' AND trade_date <= ?
                ORDER BY trade_date DESC LIMIT 60
                """,
                (as_of_dt,),
            ).fetchall()
            if len(td_rows) >= 20:
                d20 = str(td_rows[19][0])
                d60 = str(td_rows[-1][0])
                ma_row = conn.execute(
                    """
                    WITH cur_px AS (
                        SELECT symbol, close FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date = ? AND close > 0
                    ),
                    ma_agg AS (
                        SELECT
                            symbol,
                            AVG(CASE WHEN trade_date >= ? THEN close END) AS ma20,
                            COUNT(CASE WHEN trade_date >= ? THEN 1 END) AS c20,
                            AVG(close) AS ma60,
                            COUNT(*) AS c60
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date >= ? AND trade_date <= ? AND close > 0
                        GROUP BY symbol
                    )
                    SELECT
                        SUM(CASE WHEN m.c20 >= 15 THEN 1 ELSE 0 END) AS n20,
                        SUM(CASE WHEN m.c20 >= 15 AND c.close > m.ma20 THEN 1 ELSE 0 END) AS a20,
                        SUM(CASE WHEN m.c60 >= 45 THEN 1 ELSE 0 END) AS n60,
                        SUM(CASE WHEN m.c60 >= 45 AND c.close > m.ma60 THEN 1 ELSE 0 END) AS a60
                    FROM cur_px c JOIN ma_agg m ON m.symbol = c.symbol
                    """,
                    (as_of_dt, d20, d20, d60, as_of_dt),
                ).fetchone()
                if ma_row:
                    if ms["pct_above_ma20"] is None and (ma_row["n20"] or 0) > 0:
                        ms["pct_above_ma20"] = round(
                            float(ma_row["a20"] or 0) / float(ma_row["n20"]), 4
                        )
                    if ms["pct_above_ma60"] is None and (ma_row["n60"] or 0) > 0:
                        ms["pct_above_ma60"] = round(
                            float(ma_row["a60"] or 0) / float(ma_row["n60"]), 4
                        )

        # Backfill median_pe & ERP = (100 / median_pe) - CN_BOND_10Y (matches market_regime_and_fan.py)
        if (need_erp or ms["median_pe"] is None) and "pe_ttm" in bar_cols:
            pe_row = conn.execute(
                """
                WITH vals AS (
                    SELECT pe_ttm FROM bars_daily_raw
                    WHERE asset_type = 'stock' AND trade_date = ? AND pe_ttm > 0 AND pe_ttm < 200
                    ORDER BY pe_ttm
                )
                SELECT (SELECT pe_ttm FROM vals LIMIT 1 OFFSET (SELECT COUNT(*) / 2 FROM vals)) AS med_pe
                """,
                (as_of_dt,),
            ).fetchone()
            med_pe = _f(pe_row["med_pe"]) if pe_row else None
            if med_pe and med_pe > 0 and ms["median_pe"] is None:
                ms["median_pe"] = round(med_pe, 2)
            if need_erp and med_pe and med_pe > 0:
                bond10 = None
                if _table_exists(conn, "macro_series_pit"):
                    br = conn.execute(
                        """
                        SELECT value FROM macro_series_pit
                        WHERE series_id = 'CN_BOND_10Y' AND business_date <= ? AND value IS NOT NULL
                        ORDER BY business_date DESC LIMIT 1
                        """,
                        (as_of_dt,),
                    ).fetchone()
                    bond10 = _f(br["value"]) if br else None
                if bond10 is not None:
                    ms["erp_spread"] = round((100.0 / med_pe) - bond10, 2)

        # Always compute local free daily 20D Dividend vs Micro-Cap style seesaw
        div_rows = conn.execute(
            """
            SELECT trade_date, close FROM bars_daily_raw
            WHERE symbol = '510880.SH' AND trade_date <= ? AND close > 0
            ORDER BY trade_date DESC LIMIT 21
            """,
            (as_of_dt,),
        ).fetchall()
        if len(div_rows) >= 21:
            div_ret20 = (float(div_rows[0]["close"]) / float(div_rows[20]["close"]) - 1.0) * 100.0
            d20_start = str(div_rows[20]["trade_date"])
            micro_ret20: float | None = None
            if "amount" in bar_cols and "turnover_rate_pct" in bar_cols:
                st_cond = "AND COALESCE(is_st, 0) = 0" if "is_st" in bar_cols else ""
                m_rows = conn.execute(
                    f"""
                    WITH small400 AS (
                        SELECT symbol, close AS c_now
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date = ?
                          AND close > 0 AND amount > 0 AND turnover_rate_pct > 0.05
                          {st_cond}
                        ORDER BY (amount / turnover_rate_pct) ASC
                        LIMIT 400
                    ),
                    prev_px AS (
                        SELECT symbol, close AS c_prev
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date = ? AND close > 0
                    )
                    SELECT AVG((s.c_now / p.c_prev - 1.0) * 100.0) AS avg_ret, COUNT(*) AS cnt
                    FROM small400 s JOIN prev_px p ON p.symbol = s.symbol
                    WHERE (s.c_now / p.c_prev - 1.0) BETWEEN -0.6 AND 2.0
                    """,
                    (as_of_dt, d20_start),
                ).fetchone()
                if m_rows and (m_rows["cnt"] or 0) >= 30 and _f(m_rows["avg_ret"]) is not None:
                    micro_ret20 = float(m_rows["avg_ret"])
            if micro_ret20 is None:
                z_rows = conn.execute(
                    """
                    SELECT close FROM bars_daily_raw
                    WHERE symbol = '000852.SH' AND trade_date <= ? AND close > 0
                    ORDER BY trade_date DESC LIMIT 21
                    """,
                    (as_of_dt,),
                ).fetchall()
                if len(z_rows) >= 21:
                    micro_ret20 = (
                        float(z_rows[0]["close"]) / float(z_rows[20]["close"]) - 1.0
                    ) * 100.0
            if micro_ret20 is not None:
                ms["dividend_vs_micro_20d"] = round(div_ret20 - micro_ret20, 2)

    streak = 1
    for r in rows[1:]:
        if str(r["regime_label"]) == ms["regime"]:
            streak += 1
        else:
            break

    def _diff(prev_row: dict[str, Any] | None) -> dict[str, Any]:
        if not prev_row:
            return {"regime_streak_days": streak}
        out: dict[str, Any] = {
            "prev_date": str(prev_row["trade_date"]),
            "prev_regime": str(prev_row["regime_label"]),
            "regime_streak_days": streak,
        }
        for key in (
            "trend_score",
            "fan_rotation_speed",
            "bubble_temp_score",
            "erp_spread",
            "pct_above_ma20",
        ):
            a = _f(cur.get(key))
            b = _f(prev_row.get(key))
            if a is not None and b is not None:
                out[key] = round(a - b, 4)
        return out

    prev_1d = dict(rows[1]) if len(rows) > 1 else None
    prev_5d = dict(rows[min(5, len(rows) - 1)]) if len(rows) > 1 else None
    return ms, _diff(prev_1d), _diff(prev_5d)


def _query_dual_profiles_with_delta(
    conn: sqlite3.Connection,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (latest_meta_schedule, dual_profiles_with_delta)."""
    if not _table_exists(conn, "macro_allocation_signals"):
        return {}, {}
    rows = conn.execute(
        "SELECT trade_date, signals_json FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 2"
    ).fetchall()
    if not rows or not rows[0]["signals_json"]:
        return {}, {}
    try:
        latest = json.loads(rows[0]["signals_json"])
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}, {}
    prev: dict[str, Any] = {}
    if len(rows) > 1 and rows[1]["signals_json"]:
        try:
            prev = json.loads(rows[1]["signals_json"])
        except (json.JSONDecodeError, TypeError, ValueError):
            prev = {}

    profs = latest.get("profiles") or {}
    prev_profs = prev.get("profiles") or {}

    def _extract_profile(key: str, fallback_key: str) -> dict[str, Any]:
        p = profs.get(key) or profs.get(fallback_key) or {}
        if not p and key == "aggressive":
            p = {
                "equity_pct": round(
                    (1.0 - float(latest.get("cash_and_shield_weight", 1.0))) * 100.0, 1
                ),
                "bond_pct": 0.0,
                "gold_pct": 0.0,
                "cash_pct": round(float(latest.get("cash_and_shield_weight", 1.0)) * 100.0, 1),
                "risk_multiplier": 1.0,
                "cash_and_shield_weight": float(latest.get("cash_and_shield_weight", 1.0)),
                "active_frameworks": latest.get("active_frameworks") or [],
                "dormant_frameworks": latest.get("dormant_frameworks") or [],
            }
        pp = prev_profs.get(key) or prev_profs.get(fallback_key) or {}
        delta_map: dict[str, float] = {}
        for fld in ("equity_pct", "bond_pct", "gold_pct", "cash_pct"):
            a, b = _f(p.get(fld)), _f(pp.get(fld))
            if a is not None and b is not None:
                delta_map[fld] = round(a - b, 1)
        out = dict(p)
        out["delta"] = delta_map
        return out

    dual = {
        "aggressive": _extract_profile("aggressive", "right_side_high_beta"),
        "balanced": _extract_profile("balanced", "steady_balanced"),
    }
    return latest, dual


def _query_cross_asset_perf(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    has_bars = _table_exists(conn, "bars_daily_raw")
    has_bond = _table_exists(conn, "bond_daily_raw")
    has_macro = _table_exists(conn, "macro_series_pit")
    out: list[dict[str, Any]] = []
    for sym, name, src_kind in CROSS_ASSET_SPECS:
        if src_kind == "yield":
            if not has_macro:
                continue
            yrows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT 10
                """,
                (sym,),
            ).fetchall()
            vals = [float(r["value"]) for r in yrows if _f(r["value"]) is not None]
            if not vals:
                continue
            bp1 = round((vals[0] - vals[1]) * 100.0, 1) if len(vals) >= 2 else None
            bp5 = round((vals[0] - vals[5]) * 100.0, 1) if len(vals) >= 6 else None
            out.append(
                {
                    "symbol": sym,
                    "name": name,
                    "as_of": str(yrows[0]["business_date"]),
                    "close": round(vals[0], 2),
                    "pct_chg": bp1,
                    "ret5_pct": bp5,
                    "ret20_pct": None,
                    "is_yield": True,
                }
            )
            continue

        rows: list[Any] = []
        if src_kind == "bond" and has_bond:
            rows = conn.execute(
                "SELECT trade_date, close FROM bond_daily_raw WHERE symbol = ? AND close IS NOT NULL ORDER BY trade_date DESC LIMIT 25",
                (sym,),
            ).fetchall()
        elif has_bars:
            rows = conn.execute(
                "SELECT trade_date, close FROM bars_daily_raw WHERE symbol = ? AND close IS NOT NULL ORDER BY trade_date DESC LIMIT 25",
                (sym,),
            ).fetchall()
        if not rows:
            continue
        closes = [
            float(r["close"]) for r in rows if _f(r["close"]) is not None and float(r["close"]) > 0
        ]
        if not closes:
            continue
        c0 = closes[0]
        ret1 = None
        if len(closes) >= 2 and closes[1] > 0:
            ret1 = round((c0 / closes[1] - 1.0) * 100.0, 2)
        ret5 = (
            round((c0 / closes[5] - 1.0) * 100.0, 2) if len(closes) >= 6 and closes[5] > 0 else None
        )
        ret20 = (
            round((c0 / closes[20] - 1.0) * 100.0, 2)
            if len(closes) >= 21 and closes[20] > 0
            else None
        )
        out.append(
            {
                "symbol": sym,
                "name": name,
                "as_of": str(rows[0]["trade_date"]),
                "close": round(c0, 3 if c0 < 20 else 2),
                "pct_chg": ret1,
                "ret5_pct": ret5,
                "ret20_pct": ret20,
                "is_yield": False,
            }
        )
    return out


def _query_sector_and_etf_momentum(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Compute 1D / 5D / 20D momentum for SW1 31 industries and 20 core ETFs."""
    res: dict[str, list[dict[str, Any]]] = {
        "sw1_top5_20d": [],
        "sw1_bottom5_20d": [],
        "sw1_top5_1d": [],
        "sw1_bottom5_1d": [],
        "etf_top3_1d": [],
        "etf_bottom3_1d": [],
    }
    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute(
            "SELECT symbol, name FROM dim_assets WHERE asset_type IN ('sw1', 'etf')"
        ).fetchall():
            name_map[str(r["symbol"])] = str(r["name"])

    def _rank_group(asset_type: str) -> list[dict[str, Any]]:
        if _table_exists(conn, "bars_daily_raw"):
            rows = conn.execute(
                """
                SELECT symbol, trade_date, close FROM bars_daily_raw
                WHERE asset_type = ? AND close IS NOT NULL
                ORDER BY symbol, trade_date DESC
                """,
                (asset_type,),
            ).fetchall()
        elif _table_exists(conn, "index_daily_bars"):
            rows = conn.execute(
                """
                SELECT symbol, name, trade_date, close FROM index_daily_bars
                WHERE kind = ? AND close IS NOT NULL
                ORDER BY symbol, trade_date DESC
                """,
                (asset_type,),
            ).fetchall()
        else:
            return []

        by_s: dict[str, list[Any]] = {}
        for r in rows:
            sym = str(r["symbol"])
            lst = by_s.setdefault(sym, [])
            if len(lst) < 25:
                lst.append(r)
        items: list[dict[str, Any]] = []
        for sym, lst in by_s.items():
            cs = [
                float(x["close"])
                for x in lst
                if _f(x["close"]) is not None and float(x["close"]) > 0
            ]
            if len(cs) < 2:
                continue
            r1 = round((cs[0] / cs[1] - 1.0) * 100.0, 2)
            r5 = round((cs[0] / cs[5] - 1.0) * 100.0, 2) if len(cs) >= 6 else None
            r20 = round((cs[0] / cs[20] - 1.0) * 100.0, 2) if len(cs) >= 21 else None
            row0 = dict(lst[0])
            nm = name_map.get(sym) or (str(row0["name"]) if "name" in row0 else sym)
            items.append(
                {
                    "symbol": sym,
                    "name": nm,
                    "as_of": str(lst[0]["trade_date"]),
                    "ret1_pct": r1,
                    "ret5_pct": r5,
                    "ret20_pct": r20,
                }
            )
        return items

    sw_items = _rank_group("sw1")
    sw_20 = [x for x in sw_items if x["ret20_pct"] is not None]
    if sw_20:
        sw_20.sort(key=lambda x: float(x["ret20_pct"]), reverse=True)
        res["sw1_top5_20d"] = sw_20[:5]
        res["sw1_bottom5_20d"] = list(reversed(sw_20[-5:]))
    if sw_items:
        sw_1 = sorted(sw_items, key=lambda x: float(x["ret1_pct"]), reverse=True)
        res["sw1_top5_1d"] = sw_1[:5]
        res["sw1_bottom5_1d"] = list(reversed(sw_1[-5:]))

    etf_items = _rank_group("etf")
    if etf_items:
        etf_1 = sorted(etf_items, key=lambda x: float(x["ret1_pct"]), reverse=True)
        res["etf_top3_1d"] = etf_1[:3]
        res["etf_bottom3_1d"] = list(reversed(etf_1[-3:]))
    return res


def _query_style_rotation(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _table_exists(conn, "rotation_signals_daily"):
        return []
    rows = conn.execute("""
        SELECT trade_date, target_code, odds_score, trend_score, crowding_score, composite_score, extra_json
        FROM rotation_signals_daily
        WHERE target_type = 'style'
          AND trade_date = (SELECT MAX(trade_date) FROM rotation_signals_daily WHERE target_type = 'style')
        ORDER BY composite_score DESC
        LIMIT 5
        """).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        extra: dict[str, Any] = {}
        if r["extra_json"]:
            try:
                extra = json.loads(r["extra_json"])
            except (json.JSONDecodeError, ValueError, TypeError):
                extra = {}
        out.append(
            {
                "trade_date": str(r["trade_date"]),
                "code": str(r["target_code"]),
                "style_name": str(extra.get("style_name") or r["target_code"]),
                "composite_score": _f(r["composite_score"]),
                "crowding_score": _f(r["crowding_score"]),
            }
        )
    return out


def _query_capital_flow(conn: sqlite3.Connection) -> dict[str, Any]:
    margin_info: dict[str, Any] = {"available": False}
    if _table_exists(conn, "macro_series_pit"):
        for sid, note in (
            ("CN_MARGIN_BALANCE_TOTAL_YI", "沪深合计"),
            ("CN_MARGIN_BALANCE_SH_YI", "上交所"),
        ):
            mrows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT 12
                """,
                (sid,),
            ).fetchall()
            if mrows:
                v0 = _f(mrows[0]["value"])
                v1 = _f(mrows[1]["value"]) if len(mrows) > 1 else None
                if v0 is not None:
                    asc = list(reversed(mrows))
                    trend_10d: list[dict[str, Any]] = []
                    for idx_m in range(1, len(asc)):
                        cur_v = _f(asc[idx_m]["value"])
                        prv_v = _f(asc[idx_m - 1]["value"])
                        if cur_v is not None and prv_v is not None:
                            dt_m = str(asc[idx_m]["business_date"])
                            trend_10d.append(
                                {
                                    "date": dt_m[5:] if len(dt_m) >= 10 else dt_m,
                                    "chg": round(cur_v - prv_v, 1),
                                }
                            )
                    margin_info = {
                        "available": True,
                        "series_id": sid,
                        "as_of_date": str(mrows[0]["business_date"]),
                        "balance_bn": round(v0, 2),
                        "change_bn": round(v0 - v1, 2) if v1 is not None else None,
                        "source_note": note,
                        "trend_10d": trend_10d[-10:],
                    }
                    break

    lhb_info: dict[str, Any] = {"available": False}
    if _table_exists(conn, "flow_margin_pit"):
        latest_dt_row = conn.execute(
            "SELECT MAX(business_date) FROM flow_margin_pit WHERE record_type = 'lhb'"
        ).fetchone()
        latest_dt = str(latest_dt_row[0]) if latest_dt_row and latest_dt_row[0] else None
        if latest_dt:
            fm_cols = _table_columns(conn, "flow_margin_pit")
            pct_sel = "pct_chg" if "pct_chg" in fm_cols else "NULL AS pct_chg"
            rsn_sel = "reason" if "reason" in fm_cols else "'' AS reason"
            int_sel = "interpretation" if "interpretation" in fm_cols else "'' AS interpretation"
            lrows = conn.execute(
                f"""
                SELECT symbol, name, {pct_sel}, net_buy, {rsn_sel}, {int_sel}
                FROM flow_margin_pit
                WHERE record_type = 'lhb' AND business_date = ?
                """,
                (latest_dt,),
            ).fetchall()
            if lrows:
                by_sym: dict[str, dict[str, Any]] = {}
                total_net = 0.0
                for r in lrows:
                    nb = _f(r["net_buy"]) or 0.0
                    total_net += nb
                    sym = str(r["symbol"])
                    pct = _f(r["pct_chg"])
                    interp = str(r["interpretation"] or "").strip()
                    reason = str(r["reason"] or "").strip()
                    tag = _short_lhb_tag(interp, reason)
                    ent = by_sym.setdefault(
                        sym,
                        {
                            "symbol": sym,
                            "name": str(r["name"] or sym),
                            "pct_chg": pct,
                            "net_buy": 0.0,
                            "tag": tag,
                        },
                    )
                    ent["net_buy"] += nb
                    if tag and (not ent["tag"] or "机构" in tag):
                        ent["tag"] = tag
                ranked = sorted(by_sym.values(), key=lambda x: x["net_buy"], reverse=True)
                sells = sorted(
                    [x for x in by_sym.values() if x["net_buy"] < 0],
                    key=lambda x: x["net_buy"],
                )
                lhb_info = {
                    "available": True,
                    "as_of_date": latest_dt,
                    "row_count": len(lrows),
                    "stock_count": len(by_sym),
                    "net_buy_total_mn": round(total_net / 1e4, 1),
                    "top_net_buy": [
                        {
                            "symbol": x["symbol"],
                            "name": x["name"],
                            "pct_chg": x["pct_chg"],
                            "net_buy_mn": round(x["net_buy"] / 1e4, 1),
                            "tag": x["tag"] or "资金博弈",
                        }
                        for x in ranked[:5]
                    ],
                    "top_net_sell": [
                        {
                            "symbol": x["symbol"],
                            "name": x["name"],
                            "pct_chg": x["pct_chg"],
                            "net_buy_mn": round(x["net_buy"] / 1e4, 1),
                            "tag": x["tag"] or "资金兑现",
                        }
                        for x in sells[:3]
                    ],
                }

    etf_flow = _query_etf_capital_flow(conn)
    return {"margin": margin_info, "lhb": lhb_info, "etf_flow": etf_flow}


def _query_etf_capital_flow(conn: sqlite3.Connection) -> dict[str, Any]:
    """Estimate institutional ETF volume surge & directional flow from local 20D ETF bars."""
    if not _table_exists(conn, "bars_daily_raw"):
        return {"available": False, "top_inflow": [], "top_outflow": []}
    bar_cols = _table_columns(conn, "bars_daily_raw")
    if "amount" not in bar_cols:
        return {"available": False, "top_inflow": [], "top_outflow": []}
    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute("SELECT symbol, name FROM dim_assets WHERE asset_type = 'etf'"):
            name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])
    rows = conn.execute("""
        SELECT symbol, trade_date, close, amount
        FROM bars_daily_raw
        WHERE asset_type = 'etf' AND close > 0 AND amount IS NOT NULL
        ORDER BY symbol, trade_date DESC
        """).fetchall()
    by_s: dict[str, list[Any]] = {}
    for r in rows:
        lst = by_s.setdefault(str(r["symbol"]), [])
        if len(lst) < 22:
            lst.append(r)
    inflows: list[dict[str, Any]] = []
    outflows: list[dict[str, Any]] = []
    latest_dt = ""
    for sym, lst in by_s.items():
        if len(lst) < 5:
            continue
        c0 = _f(lst[0]["close"])
        c1 = _f(lst[1]["close"])
        a0 = _f(lst[0]["amount"])
        if not c0 or not c1 or c1 <= 0 or a0 is None or a0 <= 0:
            continue
        dt0 = str(lst[0]["trade_date"])
        latest_dt = max(latest_dt, dt0)
        hist_amts = [_f(x["amount"]) for x in lst[1:21] if (_f(x["amount"]) or 0) > 0]
        avg_a = sum(float(x) for x in hist_amts) / len(hist_amts) if hist_amts else a0
        ratio = round(a0 / avg_a, 2) if avg_a > 0 else 1.0
        pct = round((c0 / c1 - 1.0) * 100.0, 2)
        amt_yi = round(a0 / 1e8, 1)
        ent = {
            "symbol": sym,
            "name": name_map.get(sym, sym),
            "pct_chg": pct,
            "amount_yi": amt_yi,
            "vol_ratio": ratio,
            "score": amt_yi * ratio,
        }
        if pct >= 0:
            inflows.append(ent)
        else:
            outflows.append(ent)
    inflows.sort(key=lambda x: (x["vol_ratio"] >= 1.15, x["score"]), reverse=True)
    outflows.sort(key=lambda x: (x["vol_ratio"] >= 1.15, x["score"]), reverse=True)
    return {
        "available": bool(inflows or outflows),
        "as_of_date": latest_dt,
        "top_inflow": inflows[:3],
        "top_outflow": outflows[:3],
    }


def _query_sentiment_cycle(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute short-term A-share sentiment cycle: streak height, promotion, broken board & premium."""
    empty = {"available": False}
    if not _table_exists(conn, "bars_daily_raw"):
        return empty
    bar_cols = _table_columns(conn, "bars_daily_raw")
    if "pct_chg" not in bar_cols:
        return empty
    dt_rows = conn.execute("""
        SELECT DISTINCT trade_date FROM bars_daily_raw
        WHERE asset_type = 'stock'
        ORDER BY trade_date DESC LIMIT 8
        """).fetchall()
    if len(dt_rows) < 2:
        return empty
    dates_desc = [str(r[0]) for r in dt_rows]
    d0, d1 = dates_desc[0], dates_desc[1]
    d_oldest = dates_desc[-1]

    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute("SELECT symbol, name FROM dim_assets WHERE asset_type = 'stock'"):
            name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])

    high_sel = "high" if "high" in bar_cols else "NULL AS high"
    pre_sel = "preclose" if "preclose" in bar_cols else "NULL AS preclose"
    st_cond = "AND COALESCE(is_st, 0) = 0" if "is_st" in bar_cols else ""
    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, {high_sel}, {pre_sel}, pct_chg
        FROM bars_daily_raw
        WHERE asset_type = 'stock' AND trade_date >= ? AND trade_date <= ?
          AND pct_chg IS NOT NULL {st_cond}
        """,
        (d_oldest, d0),
    ).fetchall()
    if not rows:
        return empty

    lu_by_date: dict[str, set[str]] = {d: set() for d in dates_desc}
    today_pct: dict[str, float] = {}
    touched_lu_today = 0
    sealed_lu_today = 0

    for r in rows:
        sym = str(r["symbol"])
        nm = name_map.get(sym, sym)
        if "ST" in nm.upper() or "退" in nm:
            continue
        dt = str(r["trade_date"])
        pct = _f(r["pct_chg"])
        if pct is None:
            continue
        is_20pct = sym.startswith(("300", "301", "688", "689"))
        lu_thresh = 19.5 if is_20pct else 9.5
        if pct >= lu_thresh and dt in lu_by_date:
            lu_by_date[dt].add(sym)
        if dt == d0:
            today_pct[sym] = pct
            hi = _f(r["high"])
            pre = _f(r["preclose"])
            touched = pct >= lu_thresh or (
                hi is not None
                and pre is not None
                and pre > 0
                and (hi / pre - 1.0) * 100.0 >= lu_thresh
            )
            if touched:
                touched_lu_today += 1
                if pct >= lu_thresh:
                    sealed_lu_today += 1

    # Max consecutive limit-up streak ending today
    today_lu = lu_by_date.get(d0, set())
    prev_lu = lu_by_date.get(d1, set())
    streaks: list[tuple[int, str]] = []
    for sym in today_lu:
        s_len = 0
        for d in dates_desc:
            if sym in lu_by_date[d]:
                s_len += 1
            else:
                break
        streaks.append((s_len, name_map.get(sym, sym)))
    streaks.sort(key=lambda t: t[0], reverse=True)
    max_streak = streaks[0][0] if streaks else 0
    streak_leaders = [nm for ln, nm in streaks if ln == max_streak][:2] if max_streak >= 2 else []

    # Yesterday limit-up promotion rate & today's average premium
    promoted = len(today_lu & prev_lu)
    promo_rate = round((promoted / len(prev_lu)) * 100.0, 1) if prev_lu else None
    prev_lu_rets = [today_pct[s] for s in prev_lu if s in today_pct]
    prev_lu_prem = round(sum(prev_lu_rets) / len(prev_lu_rets), 2) if prev_lu_rets else None
    broken_rate = (
        round(((touched_lu_today - sealed_lu_today) / touched_lu_today) * 100.0, 1)
        if touched_lu_today > 0
        else None
    )

    # Synthesize short-term cycle phase
    if max_streak >= 5 and (prev_lu_prem or 0) >= 2.0 and (broken_rate or 0) < 30:
        phase = "高潮"
    elif (broken_rate or 0) >= 40 or (prev_lu_prem is not None and prev_lu_prem <= -1.0):
        phase = "退潮"
    elif (broken_rate or 0) >= 30 and (prev_lu_prem or 0) < 1.0:
        phase = "分歧"
    elif len(today_lu) < 25 and max_streak <= 2:
        phase = "冰点"
    elif (prev_lu_prem or 0) >= 1.0 and max_streak >= 3:
        phase = "发酵"
    else:
        phase = "启动"

    consec_cnt = sum(1 for ln, _ in streaks if ln >= 2)
    broken_cnt = max(0, touched_lu_today - sealed_lu_today)
    return {
        "available": True,
        "as_of_date": d0,
        "limit_up_non_st": len(today_lu),
        "consec_limit_up_count": consec_cnt,
        "broken_limit_up_count": broken_cnt,
        "max_streak": max_streak,
        "streak_leaders": streak_leaders,
        "promotion_rate_pct": promo_rate,
        "broken_board_rate_pct": broken_rate,
        "prev_lu_premium_pct": prev_lu_prem,
        "cycle_phase": phase,
    }


def _query_soil_trend_20d(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Fetch last 20 trading days of market soil score for native Feishu VChart."""
    if not _table_exists(conn, "market_regime_daily"):
        return []
    rows = conn.execute("""
        SELECT trade_date, trend_score, fan_rotation_speed
        FROM market_regime_daily
        WHERE trend_score IS NOT NULL
        ORDER BY trade_date DESC LIMIT 20
        """).fetchall()
    out: list[dict[str, Any]] = []
    for r in reversed(rows):
        dt = str(r["trade_date"])
        sc = _f(r["trend_score"])
        if sc is None:
            continue
        out.append(
            {
                "date": dt[5:] if len(dt) >= 10 else dt,
                "score": round(sc, 1),
                "fan": round(_f(r["fan_rotation_speed"]) or 0.0, 1),
            }
        )
    return out


def _query_personal_risk_events(
    conn: sqlite3.Connection,
    symbols: list[str],
    *,
    as_of_date: str | None = None,
) -> list[dict[str, Any]]:
    """Query recent/upcoming risk & catalyst events bound to personal holdings + watchlist."""
    if not symbols or not _table_exists(conn, "event_timeline_pit"):
        return []
    uniq = list(dict.fromkeys(s for s in symbols if s))[:15]
    placeholders = ",".join("?" for _ in uniq)
    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute(
            f"SELECT symbol, name FROM dim_assets WHERE symbol IN ({placeholders})", uniq
        ):
            name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])

    # Look back 45 days / forward 14 days around as_of_date
    ref_d = (
        date.fromisoformat(as_of_date[:10])
        if as_of_date and len(as_of_date) >= 10
        else _beijing_now().date()
    )
    d_min = (ref_d - timedelta(days=45)).isoformat()
    d_max = (ref_d + timedelta(days=14)).isoformat()

    event_zh_map = {
        "unlock": "限售解禁",
        "high_pledge": "高比例质押",
        "earnings_shock_down": "业绩下修/预警",
        "earnings_shock_up": "业绩预增催化",
        "high_dividend": "高股息分红",
        "social_security_buy": "社保新进/增持",
        "national_team_buy": "汇金/国家队持仓",
    }
    rows = conn.execute(
        f"""
        SELECT symbol, event_type, business_date, title, severity
        FROM event_timeline_pit
        WHERE symbol IN ({placeholders})
          AND business_date >= ? AND business_date <= ?
        ORDER BY
            CASE WHEN event_type IN ('unlock', 'high_pledge', 'earnings_shock_down') THEN 0 ELSE 1 END,
            business_date DESC
        LIMIT 8
        """,
        (*uniq, d_min, d_max),
    ).fetchall()
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        sym = str(r["symbol"])
        etype = str(r["event_type"] or "")
        if (sym, etype) in seen:
            continue
        seen.add((sym, etype))
        is_risk = etype in {"unlock", "high_pledge", "earnings_shock_down"}
        out.append(
            {
                "symbol": sym,
                "name": name_map.get(sym, sym),
                "event_type": etype,
                "event_zh": event_zh_map.get(etype, etype),
                "date": str(r["business_date"] or "")[:10],
                "is_risk": is_risk,
                "title": str(r["title"] or "")[:36],
            }
        )
    return out[:6]


def _compute_anomaly_radar(ctx: dict[str, Any], conn: sqlite3.Connection) -> list[str]:
    """Diff-first anomaly detector highlighting only genuine shifts vs yesterday / last week."""
    alerts: list[str] = []
    ms = ctx.get("market_state") or {}
    dod = ctx.get("market_delta_dod") or {}
    wow = ctx.get("market_delta_wow") or {}
    cap = ctx.get("capital_flow") or {}
    sent = ctx.get("sentiment_cycle") or {}
    port = ctx.get("portfolio_check") or {}

    _regime_short = {
        "bull_main_wave": "主升",
        "rebound_rotation": "反弹",
        "range_chop": "箱体",
        "weak_bear": "弱势",
        "bear_defense": "防御",
        "bubble_overheat": "过热",
        "bull": "主升",
        "range": "箱体",
        "bear": "防御",
    }

    def _short_reg(code: str) -> str:
        return _regime_short.get(code.lower(), regime_zh(code)[:4])

    cur_reg = str(ms.get("regime") or "")
    prev_d_reg = str(dod.get("prev_regime") or "")
    prev_w_reg = str(wow.get("prev_regime") or "")
    if prev_d_reg and cur_reg and prev_d_reg != cur_reg:
        alerts.append(f"土壤切换：{_short_reg(prev_d_reg)}→{_short_reg(cur_reg)}")
    elif prev_w_reg and cur_reg and prev_w_reg != cur_reg:
        alerts.append(f"土壤切换：{_short_reg(prev_w_reg)}→{_short_reg(cur_reg)}")

    d_soil = _f(dod.get("trend_score"))
    if d_soil is not None and abs(d_soil) >= 3.0:
        alerts.append(f"土壤分单日 {d_soil:+.1f}")

    # SW1 5D rank jump detector
    if _table_exists(conn, "bars_daily_raw"):
        try:
            name_map: dict[str, str] = {}
            if _table_exists(conn, "dim_assets"):
                for r in conn.execute("SELECT symbol, name FROM dim_assets WHERE asset_type='sw1'"):
                    name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])
            sw_rows = conn.execute("""
                SELECT symbol, trade_date, close FROM bars_daily_raw
                WHERE asset_type = 'sw1' AND close > 0
                ORDER BY symbol, trade_date DESC
                """).fetchall()
            by_sw: dict[str, list[float]] = {}
            for r in sw_rows:
                lst = by_sw.setdefault(str(r["symbol"]), [])
                if len(lst) < 12:
                    lst.append(float(r["close"]))
            cur5 = {s: (v[0] / v[5] - 1.0) for s, v in by_sw.items() if len(v) >= 11 and v[5] > 0}
            prv5 = {s: (v[5] / v[10] - 1.0) for s, v in by_sw.items() if len(v) >= 11 and v[10] > 0}
            if len(cur5) >= 15 and len(prv5) >= 15:
                r_cur = {
                    s: i
                    for i, (s, _) in enumerate(
                        sorted(cur5.items(), key=lambda x: x[1], reverse=True), 1
                    )
                }
                r_prv = {
                    s: i
                    for i, (s, _) in enumerate(
                        sorted(prv5.items(), key=lambda x: x[1], reverse=True), 1
                    )
                }
                jumps = [(r_prv[s] - r_cur[s], s) for s in cur5 if s in r_prv]
                jumps.sort(reverse=True)
                if jumps and jumps[0][0] >= 10:
                    j_val, j_sym = jumps[0]
                    alerts.append(
                        f"{name_map.get(j_sym, j_sym)} 5日动量跃升 {j_val} 位(第{r_cur[j_sym]})"
                    )
        except sqlite3.Error:
            pass

    margin = cap.get("margin") or {}
    m_chg = _f(margin.get("change_bn"))
    if m_chg is not None and abs(m_chg) >= 100.0:
        alerts.append(f"两融单日 {m_chg:+.1f} 亿")
    lhb = cap.get("lhb") or {}
    l_net = _f(lhb.get("net_buy_total_mn"))
    if l_net is not None and abs(l_net) >= 80_000.0:
        alerts.append(f"龙虎榜净买 {l_net / 10_000.0:+.2f} 亿")

    if sent.get("available"):
        br = _f(sent.get("broken_board_rate_pct"))
        pm = _f(sent.get("prev_lu_premium_pct"))
        if br is not None and br >= 40.0:
            alerts.append(f"炸板率 {br:.1f}% 承压")
        elif pm is not None and pm <= -1.0:
            alerts.append(f"昨涨停溢价 {pm:+.2f}%")

    for p in port.get("positions") or []:
        if p.get("is_vetoed"):
            alerts.append(f"持仓 {p.get('name')} 触发排雷否决")
        elif p.get("stop_breached"):
            alerts.append(f"持仓 {p.get('name')} 跌破止损 {p.get('stop_loss_price')}")

    return alerts[:3]


def synthesize_cio_verdict(
    ctx: dict[str, Any],
    *,
    live_lead: str = "",
) -> dict[str, str]:
    """Generate 3-part CIO Strategist synthesis (deterministic + optional JSON-grounded LLM)."""
    ms = ctx.get("market_state") or {}
    nar = ctx.get("narrative") or {}
    sent = ctx.get("sentiment_cycle") or {}
    hot = ctx.get("hot_themes") or []
    sw_top = ctx.get("sw1_top5_1d") or []
    sw_bot = ctx.get("sw1_bottom5_1d") or []
    dual = ctx.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    cap = ctx.get("capital_flow") or {}
    lhb = cap.get("lhb") or {}

    # 1. Deterministic 3-sentence CIO synthesis (always available, zero hallucination)
    hot_s = "、".join(x["theme"] for x in hot[:2]) if hot else "防御主线"
    top_s = "、".join(x["name"] for x in sw_top[:2]) if sw_top else "低波防御"
    bot_s = "、".join(x["name"] for x in sw_bot[:2]) if sw_bot else "高位成长"
    lhb_net = _f(lhb.get("net_buy_total_mn"))
    anomalies = ctx.get("anomaly_radar") or []
    lhb_in_anomaly = any("龙虎榜" in str(a) for a in anomalies)
    if lhb_in_anomaly:
        mainline = f"日内防御回流{top_s}；微观涨停聚焦{hot_s}"
    else:
        lhb_hint = (
            f"龙虎榜净买 {lhb_net / 10_000.0:+.2f} 亿"
            if lhb_net is not None and abs(lhb_net) >= 10_000
            else "游资以结构博弈为主"
        )
        mainline = f"日内防御回流{top_s}；微观涨停聚焦{hot_s}（{lhb_hint}）"
    if live_lead:
        clean_lead = str(live_lead).replace(";", "；")
        mainline = f"{clean_lead}；A股{mainline}"

    up_r = _f(ms.get("breadth_up_ratio"))
    up_txt = f"涨家数仅 {up_r * 100:.0f}%" if up_r is not None else "个股分化"
    ms_bbr = _f(ms.get("broken_board_rate"))
    bbr_pct = (
        round(ms_bbr * 100.0, 1) if ms_bbr is not None else _f(sent.get("broken_board_rate_pct"))
    )
    bbr_s = f" / 炸板率 {bbr_pct:.1f}%" if bbr_pct is not None else ""
    sent_txt = (
        f"短线处于「{sent['cycle_phase']}」期（最高 {sent.get('max_streak', 0)} 板{bbr_s}）"
        if sent.get("available")
        else (f"炸板率 {bbr_pct:.1f}%" if bbr_pct is not None else "")
    )
    tension = f"{up_txt}，前期强势的{bot_s}回吐" + (f"，{sent_txt}" if sent_txt else "")

    eq_cap = _f(ctx.get("default_mandate_equity_cap"))
    if eq_cap is None:
        eq_cap = _f(agg.get("equity_pct"))
    pos_s = f"权益上限压至 {eq_cap:.0f}%" if eq_cap is not None else "严控权益敞口"
    risk_action = f"{pos_s}、债金盾压舱，拒绝追高昨日领涨，仅逢回踩低吸高共振标的并严守止损"

    det = {
        "mainline": mainline,
        "core_tension": tension,
        "risk_and_action": risk_action,
        "source": "deterministic",
    }

    # 2. Optional JSON-grounded LLM upgrade (strictly opt-in via RWB_ENABLE_CIO_LLM=1)
    if os.environ.get("RWB_ENABLE_CIO_LLM", "").strip() != "1":
        return det
    api_url = (
        os.environ.get("RWB_CIO_LLM_URL", "").strip()
        or "https://api.openai.com/v1/chat/completions"
    )
    api_key = (
        os.environ.get("RWB_CIO_LLM_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
        or os.environ.get("DEEPSEEK_API_KEY", "").strip()
    )
    model = os.environ.get("RWB_CIO_LLM_MODEL", "").strip() or "gpt-4o-mini"
    if not api_key:
        return det

    facts = {
        "as_of": ms.get("as_of_date"),
        "regime": regime_zh(ms.get("regime")),
        "soil": ms.get("trend_score"),
        "fan": ms.get("fan_rotation_speed"),
        "erp": ms.get("erp_spread"),
        "breadth_up_pct": round((up_r or 0) * 100, 1) if up_r is not None else None,
        "sentiment_cycle": sent if sent.get("available") else None,
        "top_sectors": [x["name"] for x in sw_top[:3]],
        "bot_sectors": [x["name"] for x in sw_bot[:3]],
        "hot_themes": [x["theme"] for x in hot[:3]],
        "agg_equity_pct": eq_cap,
        "anomalies": ctx.get("anomaly_radar") or [],
        "live_lead": live_lead,
        "narrative_tone": nar.get("market_tone"),
    }
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是顶级买方机构首席策略师(CIO)。严格仅基于给定 JSON 事实，禁止编造任何数字，"
                        "输出 JSON 对象含 3 个中文短句键（每句<=36字）：mainline(今日唯一主线)、"
                        "core_tension(核心矛盾)、risk_and_action(最大风险与应对)。"
                    ),
                },
                {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    try:
        with httpx.Client(trust_env=False, timeout=6.0) as client:
            resp = client.post(
                api_url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
            )
            resp.raise_for_status()
            parsed = resp.json()
        content = parsed["choices"][0]["message"]["content"]
        llm_out = json.loads(content)
        if all(
            isinstance(llm_out.get(k), str) and llm_out[k].strip()
            for k in ("mainline", "core_tension", "risk_and_action")
        ):
            return {
                "mainline": llm_out["mainline"].strip()[:60],
                "core_tension": llm_out["core_tension"].strip()[:60],
                "risk_and_action": llm_out["risk_and_action"].strip()[:60],
                "source": "llm",
            }
    except Exception as exc:  # noqa: BLE001
        log.warning("cio_llm_synthesis_fallback error=%s", exc)
    return det


def _query_portfolio_check(
    conn: sqlite3.Connection,
    *,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    veto_total = 0
    if _table_exists(conn, "veto_flags_daily"):
        vrow = conn.execute(
            "SELECT COUNT(*) FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)"
        ).fetchone()
        veto_total = int(vrow[0]) if vrow and vrow[0] is not None else 0

    if not _table_exists(conn, "trade_decision_journal"):
        return {"veto_total_count": veto_total, "positions": []}

    open_buys = conn.execute("""
        SELECT j.entry_id, j.symbol, j.trade_date, j.framework_id, j.stop_loss_price, j.snapshot_7d_json
        FROM trade_decision_journal j
        INNER JOIN (
            SELECT symbol, MAX(entry_id) AS latest_id
            FROM trade_decision_journal
            WHERE action IN ('buy', 'sell')
            GROUP BY symbol
        ) latest ON j.entry_id = latest.latest_id
        WHERE j.action = 'buy'
        ORDER BY j.trade_date DESC
        LIMIT 30
        """).fetchall()

    # Load latest HS300 close for excess-return benchmark
    hs300_latest: float | None = None
    if _table_exists(conn, "bars_daily_raw"):
        hrow = conn.execute(
            "SELECT close FROM bars_daily_raw WHERE symbol = '000300.SH' AND close > 0 ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
        hs300_latest = _f(hrow["close"]) if hrow else None

    positions: list[dict[str, Any]] = []
    sector_counts: dict[str, int] = {}
    pnl_list: list[float] = []
    excess_list: list[float] = []
    dim_cols = _table_columns(conn, "dim_assets") if _table_exists(conn, "dim_assets") else set()
    for row in open_buys:
        sym = str(row["symbol"])
        entry_dt = str(row["trade_date"] or "")
        stop_px = _f(row["stop_loss_price"])
        name = sym
        sector = ""
        if dim_cols:
            sec_q = "name, sector_sw1" if "sector_sw1" in dim_cols else "name, '' AS sector_sw1"
            drow = conn.execute(
                f"SELECT {sec_q} FROM dim_assets WHERE symbol = ? LIMIT 1", (sym,)
            ).fetchone()
            if drow:
                if drow["name"]:
                    name = str(drow["name"])
                sector = str(drow["sector_sw1"] or "")
        if sector:
            sector_counts[sector] = sector_counts.get(sector, 0) + 1

        cost_px = None
        snap_raw = dict(row).get("snapshot_7d_json")
        if snap_raw:
            try:
                snap = json.loads(snap_raw)
                cost_px = _f(snap.get("fill_price") or snap.get("planned_price"))
            except (json.JSONDecodeError, TypeError, ValueError):
                cost_px = None

        latest_close = None
        pct_chg = None
        price_date = None
        if live_quotes and sym in live_quotes:
            q = live_quotes[sym]
            latest_close = _f(q.get("price"))
            pct_chg = _f(q.get("pct_chg"))
            price_date = str(q.get("as_of") or "")
        elif _table_exists(conn, "bars_daily_raw"):
            bar_cols = _table_columns(conn, "bars_daily_raw")
            sel = "trade_date, close, pct_chg" if "pct_chg" in bar_cols else "trade_date, close"
            brows = conn.execute(
                f"SELECT {sel} FROM bars_daily_raw WHERE symbol = ? AND asset_type = 'stock' ORDER BY trade_date DESC LIMIT 2",
                (sym,),
            ).fetchall()
            if brows:
                latest_close = _f(brows[0]["close"])
                price_date = str(brows[0]["trade_date"])
                pct_chg = _f(brows[0]["pct_chg"]) if "pct_chg" in bar_cols else None
                if pct_chg is None and len(brows) >= 2:
                    c1 = _f(brows[1]["close"])
                    if latest_close and c1 and c1 > 0:
                        pct_chg = round((latest_close / c1 - 1.0) * 100.0, 2)

        pnl_pct = None
        excess_pct = None
        if latest_close and cost_px and cost_px > 0:
            pnl_pct = round((latest_close / cost_px - 1.0) * 100.0, 2)
            pnl_list.append(pnl_pct)
            if hs300_latest and entry_dt and _table_exists(conn, "bars_daily_raw"):
                h0 = conn.execute(
                    "SELECT close FROM bars_daily_raw WHERE symbol = '000300.SH' AND trade_date <= ? AND close > 0 ORDER BY trade_date DESC LIMIT 1",
                    (entry_dt,),
                ).fetchone()
                if h0 and _f(h0["close"]):
                    hs_ret = (hs300_latest / float(h0["close"]) - 1.0) * 100.0
                    excess_pct = round(pnl_pct - hs_ret, 2)
                    excess_list.append(excess_pct)

        is_vetoed = False
        veto_reasons = ""
        if _table_exists(conn, "veto_flags_daily"):
            vr = conn.execute(
                "SELECT is_vetoed, veto_reasons_json FROM veto_flags_daily WHERE symbol = ? ORDER BY trade_date DESC LIMIT 1",
                (sym,),
            ).fetchone()
            if vr and int(vr["is_vetoed"]) == 1:
                is_vetoed = True
                veto_reasons = str(vr["veto_reasons_json"] or "")

        cushion = None
        stop_breached = False
        stop_near = False
        if latest_close is not None and stop_px is not None and stop_px > 0:
            cushion = round((latest_close / stop_px - 1.0) * 100.0, 2)
            stop_breached = latest_close <= stop_px
            stop_near = (not stop_breached) and cushion < 3.0

        positions.append(
            {
                "symbol": sym,
                "name": name,
                "sector": sector,
                "entry_date": entry_dt,
                "cost_price": cost_px,
                "pnl_pct": pnl_pct,
                "excess_hs300_pct": excess_pct,
                "price_date": price_date,
                "latest_close": latest_close,
                "pct_chg": pct_chg,
                "stop_loss_price": stop_px,
                "stop_cushion_pct": cushion,
                "stop_breached": stop_breached,
                "stop_near": stop_near,
                "is_vetoed": is_vetoed,
                "veto_reasons": veto_reasons,
            }
        )

    top_sec, top_sec_pct = ("", 0.0)
    if sector_counts and positions:
        top_sec, top_cnt = max(sector_counts.items(), key=lambda kv: kv[1])
        top_sec_pct = round((top_cnt / len(positions)) * 100.0, 0)
    return {
        "veto_total_count": veto_total,
        "positions": positions,
        "summary": {
            "avg_pnl_pct": round(sum(pnl_list) / len(pnl_list), 2) if pnl_list else None,
            "avg_excess_hs300_pct": (
                round(sum(excess_list) / len(excess_list), 2) if excess_list else None
            ),
            "top_sector": top_sec,
            "top_sector_pct": top_sec_pct,
            "concentration_warning": len(positions) >= 2 and top_sec_pct >= 50.0,
        },
    }


def select_strategy_candidates(
    conn: sqlite3.Connection,
    *,
    active_framework_ids: list[str],
    top_n: int = 5,
) -> list[dict[str, Any]]:
    """Screen Top-N research watchlist candidates aligned with active equity frameworks.

    Enforces Hard Veto (`is_vetoed = 0`), non-ST, and >= 50M CNY trailing liquidity.
    """
    if not _table_exists(conn, "bars_daily_raw") or not _table_exists(conn, "dim_assets"):
        return []
    eq_fws = [
        fid
        for fid in active_framework_ids
        if not any(k in fid for k in ("bond_gold", "crisis_shield", "all_weather"))
    ]
    if not eq_fws:
        return []

    max_dt_row = conn.execute(
        "SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = 'stock'"
    ).fetchone()
    if not max_dt_row or not max_dt_row[0]:
        return []
    as_of = str(max_dt_row[0])

    dates_rows = conn.execute(
        """
        SELECT DISTINCT trade_date FROM bars_daily_raw
        WHERE asset_type = 'stock' AND trade_date <= ?
        ORDER BY trade_date DESC LIMIT 22
        """,
        (as_of,),
    ).fetchall()
    if len(dates_rows) < 5:
        return []
    d_start = str(dates_rows[-1][0])

    # Load latest vetoed symbols
    vetoed: set[str] = set()
    if _table_exists(conn, "veto_flags_daily"):
        for r in conn.execute(
            "SELECT symbol FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)"
        ).fetchall():
            vetoed.add(str(r[0]))

    # Load non-ST stock names & industries
    dim_cols = _table_columns(conn, "dim_assets")
    sec_expr = "sector_sw1" if "sector_sw1" in dim_cols else "'' AS sector_sw1"
    st_where = "AND COALESCE(is_st, 0) = 0" if "is_st" in dim_cols else ""
    meta: dict[str, tuple[str, str]] = {}
    for r in conn.execute(
        f"SELECT symbol, name, {sec_expr} FROM dim_assets WHERE asset_type = 'stock' {st_where}"
    ).fetchall():
        nm = str(r["name"] or r["symbol"])
        if "ST" in nm.upper() or "退" in nm:
            continue
        meta[str(r["symbol"])] = (nm, str(r["sector_sw1"] or ""))

    if not meta:
        return []

    # Pull recent 22d bars for all stocks in window
    bar_cols = _table_columns(conn, "bars_daily_raw")
    low_expr = "low" if "low" in bar_cols else "close AS low"
    amt_expr = "amount" if "amount" in bar_cols else "NULL AS amount"
    turn_expr = (
        "turnover_rate_pct" if "turnover_rate_pct" in bar_cols else "NULL AS turnover_rate_pct"
    )
    pe_expr = "pe_ttm" if "pe_ttm" in bar_cols else "NULL AS pe_ttm"
    pb_expr = "pb_mrq" if "pb_mrq" in bar_cols else "NULL AS pb_mrq"
    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, {low_expr}, {amt_expr}, {turn_expr}, {pe_expr}, {pb_expr}
        FROM bars_daily_raw
        WHERE asset_type = 'stock' AND trade_date >= ? AND trade_date <= ? AND close IS NOT NULL
        ORDER BY symbol, trade_date ASC
        """,
        (d_start, as_of),
    ).fetchall()

    by_sym: dict[str, list[Any]] = {}
    for r in rows:
        sym = str(r["symbol"])
        if sym in vetoed or sym not in meta:
            continue
        by_sym.setdefault(sym, []).append(r)

    stats: list[dict[str, Any]] = []
    for sym, lst in by_sym.items():
        if len(lst) < 5:
            continue
        if str(lst[-1]["trade_date"]) != as_of:
            continue
        closes = [_f(x["close"]) for x in lst]
        lows = [_f(x["low"]) for x in lst]
        amts = [_f(x["amount"]) or 0.0 for x in lst]
        turns = [v for v in (_f(x["turnover_rate_pct"]) for x in lst) if v is not None and v >= 0.0]
        if any(c is None or c <= 0 for c in closes):
            continue
        c_list = [float(c) for c in closes if c is not None]
        avg_amt = sum(amts) / len(amts)
        # Absolute turnover floor prevents illiquid micro-cap slippage traps
        min_amt = 5e7 if len(by_sym) > 500 else 1e5
        if avg_amt < min_amt:
            continue
        avg_turn = (sum(turns) / len(turns)) if turns else None
        c0 = c_list[-1]
        c_first = c_list[0]
        ret20 = (c0 / c_first - 1.0) * 100.0
        rets = [(c_list[i] / c_list[i - 1] - 1.0) for i in range(1, len(c_list))]
        mean_r = sum(rets) / len(rets)
        vol20 = math.sqrt(sum((x - mean_r) ** 2 for x in rets) / max(1, len(rets))) * 100.0
        ma20 = sum(c_list[-20:]) / len(c_list[-20:])
        high20 = max(c_list)
        low_vals = [float(v) for v in lows if v is not None and v > 0]
        low20 = min(low_vals) if low_vals else c0 * 0.92
        stop_px = round(min(low20, c0 * 0.92), 2)
        risk_dist = max(c0 - stop_px, c0 * 0.03)
        upside_target = max(high20 * 1.12, c0 * 1.18)
        rr_ratio = round((upside_target - c0) / risk_dist, 1)
        pe = _f(lst[-1]["pe_ttm"])
        pb = _f(lst[-1]["pb_mrq"])
        nm, sector = meta[sym]

        # 7-dim composite resonance heuristic (0..100, aligned with PIT cockpit dimensions)
        s_val = (
            82
            if (pe is not None and 0 < pe <= 15)
            else (70 if (pe is not None and pe <= 28) else 55)
        )
        s_mom = min(92, max(35, int(60 + ret20 * 1.1)))
        s_trend = 80 if c0 >= ma20 * 1.01 else (62 if c0 >= ma20 * 0.98 else 45)
        s_vol = 82 if vol20 <= 2.2 else (68 if vol20 <= 3.5 else 52)
        # Activity score normalized by float market cap via 20D turnover rate (fallback to amount)
        if avg_turn is not None:
            if 0.8 <= avg_turn <= 6.0:
                s_liq = 82
            elif (0.4 <= avg_turn < 0.8) or (6.0 < avg_turn <= 10.0):
                s_liq = 68
            else:
                s_liq = 52
        else:
            s_liq = 80 if avg_amt >= 3e8 else (70 if avg_amt >= 1e8 else 58)
        s_rr = 85 if rr_ratio >= 3.0 else (72 if rr_ratio >= 2.0 else 56)
        s_veto = 80  # Already passed Hard Veto + non-ST gate
        res_score = round((s_val + s_mom + s_trend + s_vol + s_liq + s_rr + s_veto) / 7.0)

        stats.append(
            {
                "symbol": sym,
                "name": nm,
                "sector": sector,
                "close": round(c0, 2),
                "ret20_pct": round(ret20, 2),
                "vol20_pct": round(vol20, 2),
                "avg_amt_mn": round(avg_amt / 1e6, 1),
                "avg_turnover_pct": round(avg_turn, 2) if avg_turn is not None else None,
                "pe_ttm": pe,
                "pb_mrq": pb,
                "ref_stop_loss": stop_px,
                "rr_ratio": rr_ratio,
                "resonance_score": res_score,
            }
        )

    if not stats:
        return []

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    seen_sectors: set[str] = set()
    want_value = any("value" in f or "dividend" in f for f in eq_fws)
    want_right = any(
        "rightside" in f or "lgbm" in f or "mainline" in f or "breakout" in f for f in eq_fws
    )

    def _try_pick(
        pool: list[dict[str, Any]], limit: int, strategy_tag: str, fallback_sec: str
    ) -> None:
        """Pick up to `limit` unique-sector candidates first; relax sector cap only if pool too small."""
        picked = 0
        for enforce_sector_cap in (True, False):
            for s in pool:
                if picked >= limit or len(selected) >= top_n:
                    return
                if s["symbol"] in seen:
                    continue
                sec_full = str(s.get("sector") or "").strip()
                if enforce_sector_cap and sec_full and sec_full in seen_sectors:
                    continue
                seen.add(s["symbol"])
                if sec_full:
                    seen_sectors.add(sec_full)
                sec = (sec_full or fallback_sec)[:4]
                if strategy_tag == "低波价值红利":
                    pe_txt = (
                        f"PE {s['pe_ttm']:.0f}" if s["pe_ttm"] else f"盈亏{s['rr_ratio']:.1f}:1"
                    )
                    hl = f"{sec}·共振{s['resonance_score']}·{pe_txt}"
                else:
                    hl = f"{sec}·共振{s['resonance_score']}·盈亏{s['rr_ratio']:.1f}:1"
                selected.append({**s, "strategy_tag": strategy_tag, "highlight": hl})
                picked += 1

    if want_value:
        val_pool = [
            s
            for s in stats
            if s["vol20_pct"] <= 3.0
            and s["ret20_pct"] >= -3.0
            and (s["pe_ttm"] is None or (0 < s["pe_ttm"] <= 18.0))
        ]
        val_pool.sort(key=lambda x: (x["resonance_score"], -x["vol20_pct"]), reverse=True)
        _try_pick(val_pool, 3, "低波价值红利", "价值")

    if want_right or len(selected) < top_n:
        mom_pool = [
            s
            for s in stats
            if 3.0 <= s["ret20_pct"] <= 35.0 and s["vol20_pct"] <= 5.5 and s["rr_ratio"] >= 1.5
        ]
        mom_pool.sort(
            key=lambda x: (x["resonance_score"], x["ret20_pct"] / max(x["vol20_pct"], 0.8)),
            reverse=True,
        )
        _try_pick(
            mom_pool, top_n - len(selected), "右侧高弹性" if want_right else "动量精选", "成长"
        )

    return selected[:top_n]


def _clean_theme_name(raw: str) -> str:
    txt = str(raw or "").strip()
    for suffix in ("III", "II", "Ⅲ", "Ⅱ"):
        if txt.endswith(suffix) and len(txt) > len(suffix) + 1:
            txt = txt[: -len(suffix)].strip()
    return txt


def _short_lhb_tag(interpretation: str, reason: str) -> str:
    blob = f"{interpretation} {reason}"
    if "机构" in blob and "买" in blob:
        return "机构净买"
    if "机构" in blob and "卖" in blob:
        return "机构净卖"
    if "实力游资" in blob or "知名游资" in blob:
        return "实力游资"
    if "北向" in blob or "深股通" in blob or "沪股通" in blob:
        return "外资席位"
    if "连续三个交易日" in reason:
        return "3日强势异动"
    if "换手率" in reason:
        return "高换手博弈"
    if "跌幅偏离" in reason:
        return "大跌异动"
    if "涨幅偏离" in reason:
        return "大涨上榜"
    if interpretation:
        return interpretation.split("，")[0].split(",")[0][:12]
    return "资金上榜"


def synthesize_market_narrative(ctx: dict[str, Any]) -> dict[str, str]:
    """Synthesize plain-Chinese executive market diagnosis so readers grasp the situation in 10s."""
    ms = ctx.get("market_state") or {}
    sw_top = ctx.get("sw1_top5_1d") or []
    sw_bot = ctx.get("sw1_bottom5_1d") or []
    hot = ctx.get("hot_themes") or []
    dual = ctx.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}

    regime = str(ms.get("regime") or "range_chop")
    soil = _f(ms.get("trend_score"))
    ma20 = _f(ms.get("pct_above_ma20"))
    lu = int(ms.get("limit_up_count") or 0)
    ld = int(ms.get("limit_down_count") or 0)
    fan = _f(ms.get("fan_rotation_speed"))
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))

    # 1. Headline characterization
    if regime == "bull_main_wave":
        tone = "多头主升 · 赚钱效应全面扩散"
    elif regime == "bear_defensive":
        tone = "弱势防御 · 收缩战线保本金"
    elif regime == "bubble_overheat":
        tone = "过热警戒 · 逢高兑现防回撤"
    elif regime == "rebound_rotation":
        tone = "结构反弹 · 轮动修复、切忌追高"
    else:
        if lu >= 45 and (ma20 is not None and ma20 < 0.45):
            tone = "箱体震荡 · 指数偏弱、题材局部活跃"
        else:
            tone = "箱体震荡 · 结构分化、控仓轮动"

    # 2. Rotation & structure plain-Chinese insight
    defensive_set = {
        "煤炭",
        "公用事业",
        "银行",
        "交通运输",
        "石油石化",
        "食品饮料",
        "家用电器",
        "电力",
    }
    top_names = [str(x.get("name") or "") for x in sw_top[:3]]
    bot_names = [str(x.get("name") or "") for x in sw_bot[:3]]
    bot_5d_pos = [x for x in sw_bot[:4] if (_f(x.get("ret5_pct")) or 0) > 1.0]
    def_hits = [n for n in top_names if n in defensive_set]

    insight_parts: list[str] = []
    if bot_5d_pos and def_hits:
        pullback_s = "、".join(x["name"] for x in bot_5d_pos[:2])
        def_s = "、".join(def_hits[:2])
        insight_parts.append(
            f"盘面呈明显高低切换：前期强势的{pullback_s}回调，资金日内回流{def_s}等低位防御"
        )
    elif top_names:
        insight_parts.append(
            f"日内领涨集中在{'、'.join(top_names)}，{'、'.join(bot_names[:2])}承压"
        )

    if hot:
        hot_names = "、".join(x["theme"] for x in hot[:3])
        insight_parts.append(f"微观涨停聚焦{hot_names}（全市场涨停 {lu} / 跌停 {ld}）")

    if gvv is not None and lvs is not None:
        style_str = ("成长" if gvv >= 0 else "价值") + "+" + ("大盘" if lvs >= 0 else "小盘")
        insight_parts.append(f"20日中期风格偏「{style_str}」")

    if ma20 is not None:
        pct_ma = ma20 * 100.0
        if pct_ma < 40:
            insight_parts.append(f"仅 {pct_ma:.0f}% 个股站上20日线，整体仍属存量博弈")
        elif pct_ma >= 65:
            insight_parts.append(f"{pct_ma:.0f}% 个股站上20日线，市场广度较强")

    structure_insight = (
        "；".join(insight_parts) + "。" if insight_parts else "市场处于常规轮动区间。"
    )

    # 3. Clear execution stance
    eq_agg = _f(agg.get("equity_pct"))
    eq_bal = _f(bal.get("equity_pct"))
    pos_txt = (
        f"进攻权益 {eq_agg:.0f}% / 稳健权益 {eq_bal:.0f}%"
        if eq_agg is not None and eq_bal is not None
        else "按模型风控权重控制权益敞口"
    )
    if fan is not None and fan >= 80:
        act_txt = f"{pos_txt}；电风扇 {fan:.0f} 触发防追高红线，只低吸不追涨。"
    elif soil is not None and soil < 40:
        act_txt = f"{pos_txt}；土壤偏弱，以债金盾压舱，权益端聚焦低波红利底仓 + 精选强势主线回踩。"
    else:
        act_txt = f"{pos_txt}；紧跟顺风激活框架分批执行，严守个股止损线。"

    return {
        "market_tone": tone,
        "structure_insight": structure_insight,
        "execution_stance": act_txt,
    }


def _query_hot_themes(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Aggregate latest trading day's limit-up / hot-sector themes (excluding ST & vetoed stocks)."""
    if not _table_exists(conn, "bars_daily_raw") or not _table_exists(conn, "dim_assets"):
        return []
    bar_cols = _table_columns(conn, "bars_daily_raw")
    dim_cols = _table_columns(conn, "dim_assets")
    if "pct_chg" not in bar_cols or "sector_sw1" not in dim_cols:
        return []
    max_dt_row = conn.execute(
        "SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = 'stock'"
    ).fetchone()
    if not max_dt_row or not max_dt_row[0]:
        return []
    as_of = str(max_dt_row[0])

    vetoed: set[str] = set()
    if _table_exists(conn, "veto_flags_daily"):
        for r in conn.execute(
            "SELECT symbol FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)"
        ).fetchall():
            vetoed.add(str(r[0]))

    sec_col = (
        "COALESCE(NULLIF(d.sector_sw2, ''), d.sector_sw1)"
        if "sector_sw2" in dim_cols
        else "d.sector_sw1"
    )
    st_filter = "AND COALESCE(d.is_st, 0) = 0" if "is_st" in dim_cols else ""
    rows = conn.execute(
        f"""
        SELECT b.symbol, d.name, {sec_col} AS theme, b.pct_chg
        FROM bars_daily_raw b
        JOIN dim_assets d ON d.symbol = b.symbol
        WHERE b.asset_type = 'stock'
          AND b.trade_date = ?
          AND b.pct_chg IS NOT NULL
          AND {sec_col} IS NOT NULL
          AND {sec_col} != ''
          {st_filter}
        """,
        (as_of,),
    ).fetchall()
    if not rows:
        return []
    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r["symbol"])
        nm = str(r["name"] or sym)
        if sym in vetoed or "ST" in nm.upper() or "退" in nm:
            continue
        theme = _clean_theme_name(str(r["theme"]))
        pct = _f(r["pct_chg"])
        if not theme or pct is None:
            continue
        ent = buckets.setdefault(
            theme, {"theme": theme, "as_of": as_of, "limit_up": 0, "strong_cnt": 0, "leaders": []}
        )
        if pct >= 9.5:
            ent["limit_up"] += 1
        if pct >= 5.0:
            ent["strong_cnt"] += 1
            ent["leaders"].append((pct, nm))

    ranked = [v for v in buckets.values() if v["limit_up"] > 0 or v["strong_cnt"] >= 2]
    ranked.sort(key=lambda x: (x["limit_up"], x["strong_cnt"]), reverse=True)
    out: list[dict[str, Any]] = []
    for item in ranked[:5]:
        top_leaders = [
            nm for _, nm in sorted(item["leaders"], key=lambda t: t[0], reverse=True)[:2]
        ]
        out.append(
            {
                "theme": item["theme"],
                "as_of": as_of,
                "limit_up": item["limit_up"],
                "strong_cnt": item["strong_cnt"],
                "leaders": top_leaders,
            }
        )
    return out


def collect_shared_brief_context(
    db_path: Path = DB_PATH,
    *,
    ref_date: str | None = None,
    live_quotes: dict[str, dict[str, Any]] | None = None,
    active_framework_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Read-only collector feeding weekly, post-close, pre-market & midday briefs."""
    ctx: dict[str, Any] = {
        "market_state": {},
        "market_delta_dod": {},
        "market_delta_wow": {},
        "meta_schedule": {},
        "dual_profiles": {},
        "cross_asset_perf": [],
        "sw1_top5_20d": [],
        "sw1_bottom5_20d": [],
        "sw1_top5_1d": [],
        "sw1_bottom5_1d": [],
        "etf_top3_1d": [],
        "etf_bottom3_1d": [],
        "hot_themes": [],
        "style_rotation_top5": [],
        "capital_flow": {
            "margin": {"available": False},
            "lhb": {"available": False},
            "etf_flow": {"available": False},
        },
        "sentiment_cycle": {"available": False},
        "soil_trend_20d": [],
        "personal_risk_events": [],
        "anomaly_radar": [],
        "cio_verdict": {},
        "portfolio_check": {"veto_total_count": 0, "positions": []},
        "strategy_candidates": [],
        "data_freshness": evaluate_data_freshness(None, ref_date=ref_date),
    }
    if not db_path.is_file():
        return ctx

    with connect_research(db_path=db_path, readonly=True) as conn:
        ms, dod, wow = _query_regime_and_deltas(conn)
        meta_sched, dual = _query_dual_profiles_with_delta(conn)
        sectors = _query_sector_and_etf_momentum(conn)
        cross = _query_cross_asset_perf(conn)
        themes = _query_hot_themes(conn)
        styles = _query_style_rotation(conn)
        cap = _query_capital_flow(conn)
        sent_cycle = _query_sentiment_cycle(conn)
        soil_20d = _query_soil_trend_20d(conn)
        port = _query_portfolio_check(conn, live_quotes=live_quotes)

        fids = active_framework_ids
        if fids is None:
            fids = [
                str(fw.get("framework_id") or "")
                for fw in (meta_sched.get("active_frameworks") or [])
                if fw.get("framework_id")
            ]
        cands = select_strategy_candidates(conn, active_framework_ids=fids, top_n=5)
        watched_syms = [p["symbol"] for p in (port.get("positions") or [])] + [
            c["symbol"] for c in cands
        ]
        risk_events = _query_personal_risk_events(
            conn, watched_syms, as_of_date=ms.get("as_of_date")
        )
        # Reconcile target equity weight into portfolio summary
        agg_eq = _f((dual.get("aggressive") or {}).get("equity_pct"))
        if isinstance(port.get("summary"), dict):
            port["summary"]["target_equity_pct"] = agg_eq

        ctx.update(
            {
                "market_state": ms,
                "market_delta_dod": dod,
                "market_delta_wow": wow,
                "meta_schedule": meta_sched,
                "dual_profiles": dual,
                "cross_asset_perf": cross,
                "hot_themes": themes,
                "style_rotation_top5": styles,
                "capital_flow": cap,
                "sentiment_cycle": sent_cycle,
                "soil_trend_20d": soil_20d,
                "personal_risk_events": risk_events,
                "portfolio_check": port,
                "strategy_candidates": cands,
                "data_freshness": evaluate_data_freshness(ms.get("as_of_date"), ref_date=ref_date),
                **sectors,
            }
        )
        # Single source of truth: unify market_state limit-up & broken-board rate with canonical sentiment_cycle
        if sent_cycle.get("available"):
            if sent_cycle.get("limit_up_non_st") is not None:
                ms["limit_up_count"] = int(sent_cycle["limit_up_non_st"])
            if sent_cycle.get("broken_board_rate_pct") is not None:
                ms["broken_board_rate"] = round(
                    float(sent_cycle["broken_board_rate_pct"]) / 100.0, 4
                )
            if sent_cycle.get("broken_limit_up_count") is not None:
                ms["broken_limit_up_count"] = int(sent_cycle["broken_limit_up_count"])
            if sent_cycle.get("consec_limit_up_count") is not None and (
                ms.get("consec_limit_up_count") is None or int(ms["consec_limit_up_count"]) == 0
            ):
                ms["consec_limit_up_count"] = int(sent_cycle["consec_limit_up_count"])
        ctx["anomaly_radar"] = _compute_anomaly_radar(ctx, conn)

    # Attach user's default mandate anchor & weighted-average-cost portfolio state when available
    default_mandate_id = "equity_mixed"
    default_mandate_name = ""
    default_mandate_equity_cap: float | None = None
    try:
        from research_engine.ops.personal_state import (
            aggregate_journal_positions,
            get_default_mandate,
        )

        default_mandate_id = get_default_mandate(db_path=db_path)
        agg_pos = aggregate_journal_positions(
            db_path=db_path, live_quotes=live_quotes, include_closed=True
        )
        if isinstance(agg_pos, dict) and isinstance(agg_pos.get("open_positions"), list):
            # Merge enriched personal_state positions while keeping legacy veto counts & fields
            veto_by_sym = {
                str(p["symbol"]): bool(p.get("is_vetoed"))
                for p in (ctx["portfolio_check"].get("positions") or [])
            }
            for op in agg_pos["open_positions"]:
                op["is_vetoed"] = veto_by_sym.get(str(op.get("symbol") or ""), False)
            agg_pos["veto_total_count"] = ctx["portfolio_check"].get("veto_total_count", 0)
            agg_pos["positions"] = agg_pos["open_positions"]
            if isinstance(agg_pos.get("summary"), dict):
                agg_pos["summary"].setdefault(
                    "avg_excess_hs300_pct",
                    (ctx["portfolio_check"].get("summary") or {}).get("avg_excess_hs300_pct"),
                )
            ctx["portfolio_check"] = agg_pos
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("personal_state_context_enrich_failed error=%s", exc)

    try:
        from research_engine.ops.portfolio_mandates import evaluate_mandate

        m_eval = evaluate_mandate(
            default_mandate_id,
            db_path=db_path,
            holdings=(
                ctx["portfolio_check"].get("open_positions")
                or ctx["portfolio_check"].get("positions")
            ),
        )
        if m_eval.get("available"):
            default_mandate_name = str(m_eval.get("short_name") or m_eval.get("name") or "")
            default_mandate_equity_cap = _f(m_eval.get("equity_cap_pct"))
            if (
                isinstance(ctx["portfolio_check"].get("summary"), dict)
                and default_mandate_equity_cap is not None
            ):
                ctx["portfolio_check"]["summary"]["target_equity_pct"] = default_mandate_equity_cap
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("default_mandate_context_eval_failed error=%s", exc)

    ctx["default_mandate_id"] = default_mandate_id
    ctx["default_mandate_name"] = default_mandate_name
    ctx["default_mandate_equity_cap"] = default_mandate_equity_cap
    ctx["narrative"] = synthesize_market_narrative(ctx)
    ctx["cio_verdict"] = synthesize_cio_verdict(ctx)
    return ctx


# ---------------------------------------------------------------------------
# DataHub-Unified Live Fetchers for Pre-Market (08:30), Midday (11:35) & 14:30
# (Topic 0: ZERO raw external urllib crawlers; explicit degraded fallback to local lake)
# ---------------------------------------------------------------------------


def _normalize_datahub_index_rows(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index DataHub `get_index_quote` / `get_commodity_spot` rows by canonical ID.

    Handles both single-snapshot quote rows (`index_id`/`symbol`) and ascending historical
    bar series returned by `get_commodity_spot` (`asset`/`date`/`close`), picking the latest
    bar and deriving `pct_chg` from the previous close when absent.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_id = str(
            row.get("index_id")
            or row.get("index")
            or row.get("symbol")
            or row.get("code")
            or row.get("asset")
            or row.get("代码")
            or ""
        ).strip()
        if not raw_id:
            continue
        canon = _INDEX_ALIAS_TO_CANONICAL.get(raw_id.upper(), raw_id.upper())
        price = _f(row.get("price") if row.get("price") is not None else row.get("close"))
        if price is None:
            price = _f(row.get("last") if row.get("last") is not None else row.get("latest_price"))
        pct = _f(
            row.get("pct_chg")
            if row.get("pct_chg") is not None
            else (
                row.get("change_pct")
                if row.get("change_pct") is not None
                else row.get("pct_change")
            )
        )
        if pct is None and price is not None:
            yclose = _f(
                row.get("yclose")
                if row.get("yclose") is not None
                else (
                    row.get("pre_close")
                    if row.get("pre_close") is not None
                    else row.get("previous_close")
                )
            )
            if yclose is not None and yclose > 0:
                pct = (price / yclose - 1.0) * 100.0
        as_of = str(
            row.get("as_of")
            or row.get("trade_date")
            or row.get("date")
            or row.get("timestamp")
            or row.get("时间")
            or ""
        )[:10]
        grouped.setdefault(canon, []).append(
            {
                "symbol": str(row.get("symbol") or row.get("asset") or row.get("代码") or canon),
                "canonical_id": canon,
                "name": str(row.get("name") or row.get("简称") or canon),
                "price": price,
                "pct_chg": round(pct, 2) if pct is not None else None,
                "as_of": as_of,
                "amount": _f(row.get("amount") or row.get("turnover")),
                "market_closed": bool(row.get("market_closed")),
            }
        )

    by_id: dict[str, dict[str, Any]] = {}
    for canon, items in grouped.items():
        if len(items) > 1:
            items.sort(key=lambda item: str(item.get("as_of") or ""))
        latest = dict(items[-1])
        if latest.get("pct_chg") is None and len(items) >= 2:
            cur_px = latest.get("price")
            prev_px = items[-2].get("price")
            if cur_px is not None and prev_px is not None and prev_px > 0:
                latest["pct_chg"] = round((cur_px / prev_px - 1.0) * 100.0, 2)
        by_id[canon] = latest
    return by_id


def fetch_stock_quotes_via_datahub(
    symbols: list[str],
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> tuple[dict[str, dict[str, Any]], bool, str]:
    """Fetch live quotes for A-share holdings/watchlist via DataHub `get_stock_quote`.

    Returns ``(quotes_by_symbol, degraded, degraded_reason)``. Never crawls external URLs.
    """
    uniq = list(dict.fromkeys(str(s).strip() for s in symbols if str(s).strip()))
    if not uniq:
        return {}, False, ""
    client = _resolve_datahub_client(datahub_client)
    if client is None:
        return {}, True, "DataHub 客户端未就绪，已回退研究湖最近快照"

    try:
        env = client.execute_tool_sync("get_stock_quote", {"assets": uniq})
    except Exception as exc:  # noqa: BLE001
        log.warning("datahub_stock_quote_failed error=%s", exc)
        return {}, True, f"DataHub 行情接口异常（{type(exc).__name__}），已回退研究湖快照"

    if not isinstance(env, dict) or not env.get("ok") or env.get("degraded"):
        err = (env or {}).get("error") if isinstance(env, dict) else "unreachable"
        return {}, True, f"DataHub 实时行情暂不可达（{err or 'degraded'}），已回退研究湖快照"

    quotes: dict[str, dict[str, Any]] = {}
    for row in env.get("rows") or []:
        if not isinstance(row, dict):
            continue
        raw_sym = str(
            row.get("symbol") or row.get("asset") or row.get("code") or row.get("代码") or ""
        ).strip()
        if not raw_sym:
            continue
        m_pref = re.fullmatch(r"(SH|SZ|BJ)(\d{6})", raw_sym.upper())
        sym = f"{m_pref.group(2)}.{m_pref.group(1)}" if m_pref else raw_sym.upper()
        px = _f(row.get("price") if row.get("price") is not None else row.get("close"))
        if px is None:
            px = _f(row.get("last") if row.get("last") is not None else row.get("latest_price"))
        pct = _f(row.get("pct_chg") if row.get("pct_chg") is not None else row.get("change_pct"))
        if pct is None and px is not None:
            yclose = _f(
                row.get("yclose")
                if row.get("yclose") is not None
                else (
                    row.get("pre_close")
                    if row.get("pre_close") is not None
                    else row.get("previous_close")
                )
            )
            if yclose is not None and yclose > 0:
                pct = (px / yclose - 1.0) * 100.0
        quotes[sym] = {
            "symbol": sym,
            "price": px,
            "pct_chg": round(pct, 2) if pct is not None else None,
            "change_pct": round(pct, 2) if pct is not None else None,
            "as_of": str(
                row.get("as_of")
                or row.get("trade_date")
                or row.get("时间")
                or env.get("as_of")
                or ""
            )[:10],
            "source": "datahub_live",
        }
    if not quotes:
        return {}, True, "DataHub 返回空行情列表，已回退研究湖快照"
    return quotes, False, ""


def fetch_overnight_markets_via_datahub(
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> tuple[list[dict[str, Any]], bool, str]:
    """Fetch overnight global indices & macro benchmarks strictly via DataHub tools."""
    client = _resolve_datahub_client(datahub_client)
    degraded = False
    reasons: list[str] = []
    by_id: dict[str, dict[str, Any]] = {}

    if client is None:
        degraded = True
        reasons.append("DataHub 客户端未就绪")
    else:
        recent_start = (_beijing_now().date() - timedelta(days=21)).isoformat()
        calls = [
            {
                "key": "global_v1",
                "tool_name": "get_index_quote",
                "arguments": {"index_set": "global-v1", "refresh": True},
            },
            {
                "key": "hxc",
                "tool_name": "get_index_quote",
                "arguments": {"index": "HXC", "refresh": True},
            },
            {
                "key": "a50",
                "tool_name": "get_index_quote",
                "arguments": {"index": "FTSE_A50", "refresh": True},
            },
            {
                "key": "xau",
                "tool_name": "get_commodity_spot",
                "arguments": {"asset": "XAUUSD", "start_date": recent_start},
            },
            {
                "key": "wti",
                "tool_name": "get_commodity_spot",
                "arguments": {"asset": "WTI", "start_date": recent_start},
            },
            {
                "key": "cnh",
                "tool_name": "get_index_quote",
                "arguments": {"index": "USDCNH", "refresh": True},
            },
        ]
        try:
            res_map = client.execute_many_sync(calls)
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_overnight_fetch_failed error=%s", exc)
            res_map = {}
            degraded = True
            reasons.append(f"DataHub 隔夜接口异常（{type(exc).__name__}）")

        core_ok = False
        for key, env in (res_map or {}).items():
            if isinstance(env, dict) and env.get("ok") and not env.get("degraded"):
                rows = env.get("rows") or []
                if rows:
                    by_id.update(_normalize_datahub_index_rows(rows))
                    if key == "global_v1":
                        core_ok = True
            elif key == "global_v1":
                degraded = True
                err = (env or {}).get("error") if isinstance(env, dict) else "unreachable"
                reasons.append(f"DataHub 全球指数暂不可达（{err or 'degraded'}）")
        if not core_ok and not by_id:
            degraded = True

    out: list[dict[str, Any]] = []
    for canon_id, zh_name, is_y, is_fx in OVERNIGHT_INDEX_ORDER:
        item = by_id.get(canon_id)
        if item and item.get("price") is not None:
            sym_out = {
                "FTSE_A50": "CHA50.SGX",
                "XAUUSD": "XAUUSD",
                "WTI": "WTI",
                "USDCNH": "USDCNH",
            }.get(canon_id, item["symbol"])
            out.append(
                {
                    "symbol": sym_out,
                    "name": zh_name,
                    "price": round(float(item["price"]), 4 if is_fx else 2),
                    "pct_chg": item.get("pct_chg"),
                    "as_of": item.get("as_of") or "",
                    "is_yield": is_y,
                    "is_fx": is_fx,
                    "market_closed": bool(item.get("market_closed")),
                }
            )

    # Local PIT lake fallback when DataHub returned nothing (never raw external urllib!)
    if not out and db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            for item in _query_cross_asset_perf(conn):
                if item.get("is_yield"):
                    continue
                out.append(
                    {
                        "symbol": item["symbol"],
                        "name": item["name"],
                        "price": item["close"],
                        "pct_chg": item["pct_chg"],
                        "as_of": item["as_of"],
                        "is_yield": False,
                        "is_fx": False,
                    }
                )
        if out and not degraded:
            degraded = True
            reasons.append("已回退本地研究湖最近收盘快照")

    return out, degraded, "；".join(dict.fromkeys(reasons))


def _classify_news_topic(text: str) -> str:
    """Assign a concise 2-char Chinese investment topic tag to a financial flash."""
    rules: tuple[tuple[str, tuple[str, ...]], ...] = (
        (
            "宏观",
            (
                "GDP",
                "CPI",
                "PPI",
                "PMI",
                "通胀",
                "非农",
                "失业率",
                "社融",
                "利率",
                "汇率",
                "LPR",
                "降息",
                "加息",
                "美联储",
                "鲍威尔",
                "缩表",
                "国债",
                "流动性",
                "统计局",
                "美国经济",
                "衰退",
                "出口",
                "美元",
                "人民币",
                "原油",
                "黄金",
            ),
        ),
        (
            "政策",
            (
                "国务院",
                "财政",
                "发改",
                "证监会",
                "金融监管",
                "工信",
                "商务部",
                "国资",
                "部委",
                "央行",
                "科创中心",
                "规划",
                "会议",
                "反倾销",
                "关税",
                "政策",
                "补贴",
                "法案",
            ),
        ),
        (
            "科技",
            (
                "AI",
                "人工智能",
                "GPU",
                "算力",
                "芯片",
                "半导体",
                "大模型",
                "机器人",
                "具身智能",
                "英伟达",
                "OpenAI",
                "量产",
                "面板",
                "ViP",
                "数据局",
                "云计算",
                "公共云",
                "词元",
                "新能源",
                "电池",
                "锂电",
                "光伏",
                "储能",
                "医药",
                "创新药",
                "通信",
                "量子",
                "低空",
            ),
        ),
        (
            "公司",
            (
                "公告",
                "立案",
                "回购",
                "减持",
                "增持",
                "吞吐量",
                "业绩",
                "中标",
                "定增",
                "并购",
                "重组",
                "财报",
                "分红",
                "停牌",
                "复牌",
                "参股",
                "控股",
                "订单",
                "产销",
                "总投资",
                "茅台",
            ),
        ),
        (
            "海外",
            (
                "美股",
                "纳斯达克",
                "道指",
                "标普",
                "欧股",
                "日经",
                "港股",
            ),
        ),
        (
            "产业",
            (
                "电力",
                "军工",
                "航运",
                "房地产",
                "楼市",
                "汽车",
                "白酒",
                "消费",
                "零售",
                "旅游",
            ),
        ),
    )
    for tag, kws in rules:
        if any(kw in text for kw in kws):
            return tag
    return "市场"


def _extract_news_speaker(text: str) -> str | None:
    """Detect speaker/entity prefix before colon to prevent single-speaker flooding."""
    for sep in ("：", ":"):
        if sep in text[:20]:
            head = text.split(sep, 1)[0].strip()
            if 1 < len(head) <= 18:
                return head
    return None


_NEWS_CACHE_PATH = Path.home() / ".research-workbench" / "cache" / "overnight_news.json"
_NEWS_CACHE_TTL_SECONDS = 48 * 3600


def _load_news_cache(cache_path: Path, *, limit: int) -> list[dict[str, Any]]:
    try:
        if not cache_path.is_file():
            return []
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        saved_ts = float(raw.get("saved_at_epoch") or 0.0)
        if saved_ts <= 0 or (datetime.now(UTC).timestamp() - saved_ts) > _NEWS_CACHE_TTL_SECONDS:
            return []
        cached = raw.get("items") or []
        return [
            dict(item) for item in cached[:limit] if isinstance(item, dict) and item.get("title")
        ]
    except (OSError, ValueError, TypeError):
        return []


def _save_news_cache(cache_path: Path, items: list[dict[str, Any]]) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"saved_at_epoch": datetime.now(UTC).timestamp(), "items": items}
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(cache_path)
    except OSError as exc:
        log.debug("overnight_news_cache_write_skipped error=%s", exc)


def fetch_overnight_news(
    *,
    limit: int = 5,
    timeout: float = 6.0,
    datahub_client: Any = None,
    cache_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Fetch, rank, deduplicate & topic-tag high-signal financial flashes via DataHub `get_financial_news`."""
    resolved_cache = (
        cache_path
        if cache_path is not None
        else (_NEWS_CACHE_PATH if datahub_client is None else None)
    )
    client = _resolve_datahub_client(datahub_client)
    items: list[dict[str, Any]] = []
    if client is not None:
        for attempt in range(2):
            try:
                env = client.execute_tool_sync(
                    "get_financial_news",
                    {"limit": max(20, limit * 5)},
                    timeout=timeout,
                )
                if isinstance(env, dict):
                    rows = env.get("rows") or []
                    if rows and (env.get("ok") or env.get("error") == "partial"):
                        items = list(rows)
                        break
            except Exception as exc:  # noqa: BLE001
                log.warning("datahub_news_fetch_failed attempt=%d error=%s", attempt + 1, exc)
    if not items:
        return _load_news_cache(resolved_cache, limit=limit) if resolved_cache is not None else []

    fluff_kws = ("带队赴", "赴山东调研", "赴调研", "座谈会", "出席并致辞", "拜会", "考察调研")
    non_market_noise_re = re.compile(
        r"(袭击|致\d+人(?:死亡|遇难|受伤)|伤亡|车祸|坠毁|刑拘|遇难|身亡|枪击|爆炸案|"
        r"低温|高温|暴雨|大风|寒潮|降雪|大雾|沙尘|气象台|蓝色预警|黄色预警|橙色预警|红色预警|"
        r"空气质量|天气预报|地铁|景区|体育|足球|篮球|演艺|演唱会|濒死病猪|雨雪冰冻)"
    )
    market_anchor_kws = (
        "原油",
        "黄金",
        "油价",
        "金价",
        "美股",
        "A股",
        "港股",
        "国债",
        "汇率",
        "央行",
        "美联储",
        "OPEC",
        "航运",
        "半导体",
        "芯片",
        "关税",
        "制裁",
        "上市公司",
        "涨停",
        "跌停",
    )
    high_signal_kws = (
        "美联储",
        "央行",
        "LPR",
        "降息",
        "关税",
        "证监会",
        "财政",
        "发改委",
        "AI",
        "芯片",
        "半导体",
        "算力",
        "英伟达",
        "机器人",
        "国债",
        "黄金",
        "原油",
        "GDP",
        "CPI",
        "非农",
        "并购",
        "回购",
        "业绩",
        "茅台",
    )

    scored: list[tuple[int, int, dict[str, Any]]] = []
    demoted_noise: list[tuple[int, int, dict[str, Any]]] = []
    for idx, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        text = (
            str(
                it.get("title")
                or it.get("headline")
                or it.get("content_text")
                or it.get("summary")
                or ""
            )
            .strip()
            .replace("\n", " ")
        )
        text = re.sub(r"\s+", " ", text)
        if len(text) < 12:
            continue
        if any(k in text for k in fluff_kws):
            continue
        is_non_market_noise = bool(non_market_noise_re.search(text)) and not any(
            k in text for k in market_anchor_kws
        )
        tag = _classify_news_topic(text)
        base_score = int(_f(it.get("score") or it.get("importance")) or 1)
        sig_hits = sum(1 for k in high_signal_kws if k in text)
        tag_bonus = 6 if tag in {"宏观", "政策", "科技", "公司", "海外", "产业"} else 0
        priority = base_score * 10 + min(sig_hits, 3) * 4 + tag_bonus
        t_str = str(it.get("published_at") or it.get("time") or it.get("display_time") or "")[:16]
        entry = (
            priority,
            -idx,
            {
                "source": str(it.get("source") or "DataHub快讯"),
                "time": t_str,
                "tag": tag,
                "title": text[:92],
            },
        )
        if is_non_market_noise:
            demoted_noise.append(entry)
        else:
            scored.append(entry)

    scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
    if not scored and demoted_noise:
        demoted_noise.sort(key=lambda t: (t[0], t[1]), reverse=True)
        scored = demoted_noise
    out: list[dict[str, Any]] = []
    seen_prefix: set[str] = set()
    seen_speakers: set[str] = set()
    for _, _, item in scored:
        title = item["title"]
        key = title[:24]
        if key in seen_prefix:
            continue
        speaker = _extract_news_speaker(title)
        if speaker and speaker in seen_speakers:
            continue
        seen_prefix.add(key)
        if speaker:
            seen_speakers.add(speaker)
        out.append(item)
        if len(out) >= limit:
            break
    if out and resolved_cache is not None:
        _save_news_cache(resolved_cache, out)
    if not out and resolved_cache is not None:
        return _load_news_cache(resolved_cache, limit=limit)
    return out


def _clean_calendar_theme_title(raw: str) -> str:
    """Strip redundant trailing date/location boilerplate from CLS event titles."""
    txt = str(raw or "").strip()
    txt = re.sub(
        r"(将于|拟于|定于)\s*\d{1,2}月\d{1,2}日.*?(举行|召开|举办|开幕|启动|发布|上线).*$",
        "",
        txt,
    )
    txt = re.sub(r"^(202\d年?)\s*", "", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" ，,。；;")
    return txt[:30]


def fetch_today_calendar_summary(
    trade_date: str,
    *,
    horizon_days: int = 7,
    timeout: float = 5.0,
    datahub_client: Any = None,
    db_path: Path = DB_PATH,
) -> dict[str, list[str]]:
    """Fetch upcoming industry summits, macro events & IPOs strictly via DataHub `get_economic_calendar`."""
    macro: list[str] = []
    themes: list[str] = []
    corporate: list[str] = []
    try:
        start_d = date.fromisoformat(trade_date[:10])
    except ValueError:
        start_d = _beijing_now().date()
    end_d = start_d + timedelta(days=max(1, horizon_days))
    start_iso = start_d.isoformat()
    end_iso = end_d.isoformat()

    client = _resolve_datahub_client(datahub_client)
    rows: list[dict[str, Any]] = []
    official_rows: list[dict[str, Any]] = []
    if client is not None:
        calls = [
            {
                "key": "official_fomc",
                "tool_name": "get_economic_calendar",
                "arguments": {"scope": "official_schedule", "source_id": "fed_fomc"},
                "timeout": timeout,
            },
            {
                "key": "official_cpi",
                "tool_name": "get_economic_calendar",
                "arguments": {"scope": "official_schedule", "source_id": "bls_cpi"},
                "timeout": timeout,
            },
            {
                "key": "official_jobs",
                "tool_name": "get_economic_calendar",
                "arguments": {"scope": "official_schedule", "source_id": "bls_jobs"},
                "timeout": timeout,
            },
            {
                "key": "china",
                "tool_name": "get_economic_calendar",
                "arguments": {
                    "scope": "china_calendar",
                    "start_date": start_iso,
                    "end_date": end_iso,
                },
                "timeout": timeout,
            },
        ]
        try:
            res_map = client.execute_many_sync(calls)
            for key, env in (res_map or {}).items():
                if isinstance(env, dict) and env.get("ok"):
                    batch = env.get("rows") or []
                    if key.startswith("official_"):
                        official_rows.extend(batch)
                    else:
                        rows.extend(batch)
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_calendar_fetch_failed error=%s", exc)

    rows.extend(official_rows)
    if not rows:
        try:
            from research_engine.ops.datahub_client import load_lake_calendar_fallback

            fb = load_lake_calendar_fallback(
                start_date=start_iso, end_date=end_iso, db_path=db_path
            )
            if isinstance(fb, dict):
                rows.extend(fb.get("rows") or [])
        except Exception as exc:  # noqa: BLE001
            log.debug("lake_calendar_fallback_skipped error=%s", exc)

    def _collect_window(win_end_iso: str) -> tuple[list[str], list[str], list[str]]:
        w_macro: list[str] = []
        w_themes: list[str] = []
        w_corp: list[str] = []
        seen_t: set[str] = set()
        seen_m: set[str] = set()
        ipo_items: list[str] = []
        for ev in rows:
            if not isinstance(ev, dict):
                continue
            ev_dt = str(
                ev.get("occurrence_start")
                or ev.get("event_date")
                or ev.get("date")
                or ev.get("release_date")
                or ""
            )[:10]
            if ev_dt and (ev_dt < start_iso or ev_dt > win_end_iso):
                continue
            mmdd = ev_dt[5:] if len(ev_dt) >= 10 else ""
            raw_title = str(ev.get("title") or ev.get("event_name") or ev.get("name") or "").strip()
            if not raw_title:
                continue
            title = "美联储 FOMC 议息会议" if raw_title.lower() == "fomc meeting" else raw_title
            cat = str(
                ev.get("category") or ev.get("source_id") or ev.get("event_type") or ""
            ).lower()
            if "ipo" in cat or "新股" in title:
                clean_ipo = re.sub(r"^新股申购[：:]\s*", "", title).strip() or title
                lbl = f"{clean_ipo}({mmdd})" if mmdd else clean_ipo
                if lbl not in ipo_items:
                    ipo_items.append(lbl)
            elif "summit" in cat or "theme" in cat or "峰会" in title or "大会" in title:
                clean_t = _clean_calendar_theme_title(title)
                if clean_t and clean_t[:16] not in seen_t:
                    seen_t.add(clean_t[:16])
                    w_themes.append(f"{mmdd}  {clean_t}".strip())
            else:
                key = f"{mmdd}:{title[:16]}"
                if key not in seen_m:
                    seen_m.add(key)
                    w_macro.append(f"{mmdd}  {title[:30]}".strip())
        if ipo_items:
            w_corp.append("新股申购：" + "、".join(ipo_items[:4]))
        return w_macro, w_themes, w_corp

    macro, themes, corporate = _collect_window(end_iso)
    if not macro and not themes and not corporate and horizon_days < 14:
        ext_end_iso = (start_d + timedelta(days=14)).isoformat()
        macro, themes, corporate = _collect_window(ext_end_iso)

    next_anchors: list[str] = []
    if not macro and not themes and not corporate:
        anchor_end_iso = (start_d + timedelta(days=45)).isoformat()
        candidates: list[tuple[str, str]] = []
        seen_anchor: set[str] = set()
        for ev in rows:
            if not isinstance(ev, dict):
                continue
            ev_dt = str(
                ev.get("occurrence_start")
                or ev.get("event_date")
                or ev.get("date")
                or ev.get("release_date")
                or ""
            )[:10]
            if not ev_dt or ev_dt < start_iso or ev_dt > anchor_end_iso:
                continue
            raw_title = str(ev.get("title") or ev.get("event_name") or ev.get("name") or "").strip()
            if not raw_title:
                continue
            title = "美联储 FOMC 议息会议" if raw_title.lower() == "fomc meeting" else raw_title
            mmdd = ev_dt[5:] if len(ev_dt) >= 10 else ""
            key = f"{ev_dt}:{title[:16]}"
            if key in seen_anchor:
                continue
            seen_anchor.add(key)
            candidates.append((ev_dt, f"{mmdd} {title[:30]}".strip()))
        candidates.sort(key=lambda pair: pair[0])
        next_anchors = [label for _, label in candidates[:2]]

    return {
        "macro": macro[:4],
        "themes": themes[:5],
        "corporate": corporate[:2],
        "next_anchors": next_anchors,
    }


def fetch_midday_pulse_via_datahub(
    *,
    db_path: Path = DB_PATH,
    datahub_client: Any = None,
) -> tuple[
    list[dict[str, Any]], dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], bool, str
]:
    """Fetch midday 5 broad indices, breadth/turnover pulse & live sectors strictly via DataHub.

    Returns ``(indices, pulse, top_sectors, bottom_sectors, degraded, degraded_reason)``.
    Falls back strictly to latest local PIT lake snapshot with ``degraded=True`` on failure.
    """
    client = _resolve_datahub_client(datahub_client)
    indices: list[dict[str, Any]] = []
    pulse: dict[str, Any] = {}
    top_sec: list[dict[str, Any]] = []
    bot_sec: list[dict[str, Any]] = []
    degraded = False
    reasons: list[str] = []

    by_id: dict[str, dict[str, Any]] = {}
    if client is None:
        degraded = True
        reasons.append("DataHub 客户端未就绪")
    else:
        latest_td = _beijing_now().date().isoformat()
        if db_path.is_file():
            try:
                with connect_research(db_path=db_path, readonly=True) as conn:
                    if _table_exists(conn, "bars_daily_raw"):
                        r_td = conn.execute(
                            "SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type='stock'"
                        ).fetchone()
                        if r_td and r_td[0]:
                            latest_td = str(r_td[0])[:10]
            except sqlite3.Error:
                pass
        calls = [
            {
                "key": "global_v1",
                "tool_name": "get_index_quote",
                "arguments": {"index_set": "global-v1", "refresh": True},
            },
            {
                "key": "szse",
                "tool_name": "get_index_quote",
                "arguments": {"index": "399001.SZ", "refresh": True},
            },
            {
                "key": "star_all",
                "tool_name": "get_index_quote",
                "arguments": {"index": "STAR_ALL", "refresh": True},
            },
            {
                "key": "limit_up_pool",
                "tool_name": "get_stock_board",
                "arguments": {"dataset": "limit_up_pool", "date": latest_td},
            },
        ]
        try:
            res_map = client.execute_many_sync(calls)
        except Exception as exc:  # noqa: BLE001
            log.warning("datahub_midday_fetch_failed error=%s", exc)
            res_map = {}
            degraded = True
            reasons.append(f"DataHub 午盘接口异常（{type(exc).__name__}）")

        for key in ("global_v1", "szse", "star_all"):
            env = (res_map or {}).get(key)
            if isinstance(env, dict) and env.get("ok") and not env.get("degraded"):
                by_id.update(_normalize_datahub_index_rows(env.get("rows") or []))
            elif key == "global_v1":
                degraded = True
                err = (env or {}).get("error") if isinstance(env, dict) else "unreachable"
                reasons.append(f"DataHub 实时指数暂不可达（{err or 'degraded'}）")

        lu_env = (res_map or {}).get("limit_up_pool")
        if isinstance(lu_env, dict) and lu_env.get("ok") and not lu_env.get("degraded"):
            lu_rows = lu_env.get("rows") or []
            if lu_rows:
                pulse["limit_up_count"] = len(lu_rows)
            b_data = lu_env.get("data") if isinstance(lu_env.get("data"), dict) else {}
            for k in (
                "up_count",
                "down_count",
                "limit_up_count",
                "limit_down_count",
                "amount_bn",
                "estimated_full_day_bn",
                "volume_vs_yesterday_pct",
            ):
                if b_data.get(k) is not None:
                    pulse[k] = b_data[k]

    for canon_id, zh_name in MIDDAY_INDEX_ORDER:
        item = by_id.get(canon_id)
        if item and item.get("price") is not None:
            indices.append(
                {
                    "symbol": item["symbol"],
                    "name": zh_name,
                    "price": round(float(item["price"]), 2),
                    "pct_chg": item.get("pct_chg"),
                    "as_of": item.get("as_of") or "",
                }
            )

    # Estimate turnover from SSE + SZSE index quote rows if both returned by DataHub
    if (
        pulse.get("amount_bn") is None
        and by_id.get("SSE", {}).get("amount")
        and by_id.get("SZSE", {}).get("amount")
    ):
        amt_sum = float(by_id["SSE"]["amount"]) + float(by_id["SZSE"]["amount"])
        if amt_sum > 0:
            amt_bn = round(amt_sum / 1e8, 1) if amt_sum > 1e7 else round(amt_sum, 1)
            bj = _beijing_now()
            is_morning = bj.weekday() < 5 and (9 <= bj.hour < 13)
            pulse["amount_bn"] = amt_bn
            pulse["is_full_day_actual"] = not is_morning
            pulse["estimated_full_day_bn"] = round(amt_bn * 1.75, 1) if is_morning else amt_bn

    # Fallback strictly to local PIT lake snapshot (NEVER raw external urllib!)
    if not indices and db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            cross_by_sym = {x["symbol"]: x for x in _query_cross_asset_perf(conn)}
            for sym_code, zh_name in (
                ("000001.SH", "上证指数"),
                ("399001.SZ", "深证成指"),
                ("399006.SZ", "创业板指"),
                ("000680.SH", "科创综指"),
                ("HSI.HK", "恒生指数"),
            ):
                c_item = cross_by_sym.get(sym_code)
                if c_item:
                    indices.append(
                        {
                            "symbol": sym_code,
                            "name": zh_name,
                            "price": c_item["close"],
                            "pct_chg": c_item["pct_chg"],
                            "as_of": c_item["as_of"],
                        }
                    )
        degraded = True
        if not reasons:
            reasons.append("已回退本地研究湖最近收盘快照")

    return indices, pulse, top_sec, bot_sec, degraded, "；".join(dict.fromkeys(reasons))


# ---------------------------------------------------------------------------
# Public Brief Generators (Post-Close, Pre-Market, Midday)
# ---------------------------------------------------------------------------


def _render_daily_markdown(brief: dict[str, Any]) -> str:
    as_of = str(brief.get("as_of_date") or "--")
    ms = brief.get("market_state") or {}
    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
    lines = [
        f"# RWB 盘后全量复盘简报（{as_of}）",
        "",
        f"> **市场土壤**：{regime_zh(ms.get('regime'))} ｜ **土壤分**：{ms.get('trend_score', '--')} ｜ **电风扇**：{ms.get('fan_rotation_speed', '--')} ｜ **泡沫温度**：{ms.get('bubble_temp_score', '--')} ｜ **ERP**：{ms.get('erp_spread', '--')}%",
        f"> **风控与明日纪律**：{brief.get('risk_discipline', '--')}",
        "",
        "## 一、跨资产收盘（今日 / 近 5 日）",
        "| 资产 | 收盘 | 今日 | 近 5 日 |",
        "| :--- | ---: | ---: | ---: |",
    ]
    for x in (brief.get("cross_asset_perf") or [])[:10]:
        d1 = f"{x['pct_chg']:+.2f}%" if x.get("pct_chg") is not None else "--"
        d5 = f"{x['ret5_pct']:+.2f}%" if x.get("ret5_pct") is not None else "--"
        lines.append(f"| {x['name']} | {x.get('close', '--')} | {d1} | {d5} |")

    lines += [
        "",
        "## 二、申万行业强弱（今日 / 5 日）",
        "- **领涨 Top 5**："
        + "、".join(
            f"{x['name']}({x['ret1_pct']:+.2f}%)" for x in (brief.get("sw1_top5_1d") or [])[:5]
        ),
        "- **领跌 Bottom 5**："
        + "、".join(
            f"{x['name']}({x['ret1_pct']:+.2f}%)" for x in (brief.get("sw1_bottom5_1d") or [])[:5]
        ),
        "",
        "## 三、双档配置参考（股 / 债 / 金 / 现）",
        f"- **进攻主档**：股 {agg.get('equity_pct', '--')}% / 债 {agg.get('bond_pct', '--')}% / 金 {agg.get('gold_pct', '--')}% / 现 {agg.get('cash_pct', '--')}%",
        f"- **稳健均衡**：股 {bal.get('equity_pct', '--')}% / 债 {bal.get('bond_pct', '--')}% / 金 {bal.get('gold_pct', '--')}% / 现 {bal.get('cash_pct', '--')}%",
        "",
        "## 四、明日策略观察候选（Top 5）",
    ]
    cands = brief.get("strategy_candidates") or []
    if cands:
        for i, c in enumerate(cands[:5], 1):
            lines.append(
                f"{i}. **{c['name']}** (`{c['symbol']}`) [{c.get('strategy_tag', '')}] · 收 {c['close']} · 20D {c['ret20_pct']:+.1f}% · 参考止损 {c['ref_stop_loss']} — {c.get('highlight', '')}"
            )
    else:
        lines.append("- 当前无满足过滤条件的观察候选。")
    return "\n".join(lines) + "\n"


def generate_daily_post_close_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    sync_summary: dict[str, Any] | None = None,
    ref_date: str | None = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Markdown + Feishu Card 2.0 daily post-close review."""
    now = utc_now_iso()
    ctx = collect_shared_brief_context(db_path=db_path, ref_date=ref_date)
    ms = ctx["market_state"]
    as_of = str(ms.get("as_of_date") or now[:10])
    risk_discipline = compose_action_discipline(
        ms,
        regime_headline=str((ctx["meta_schedule"] or {}).get("regime_headline") or ""),
    )

    brief: dict[str, Any] = {
        "available": bool(ms),
        "brief_type": "daily_post_close",
        "as_of_date": as_of,
        "generated_at": now,
        "risk_discipline": risk_discipline,
        "sync_summary": sync_summary or {},
        **ctx,
    }
    markdown = _render_daily_markdown(brief)
    written_file: str | None = None
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"daily-review-{as_of}.md"
        out_path.write_text(markdown, encoding="utf-8")
        written_file = str(out_path)
    brief["written_file"] = written_file
    brief["markdown"] = markdown
    brief["feishu_card"] = build_daily_post_close_card(brief, cockpit_url=cockpit_url)
    return brief


def _query_overnight_yields(db_path: Path) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    out: list[dict[str, Any]] = []
    with connect_research(db_path=db_path, readonly=True) as conn:
        if not _table_exists(conn, "macro_series_pit"):
            return []
        for sid, label in (("US_BOND_10Y", "10Y美债收益率"), ("CN_BOND_10Y", "10Y国债收益率")):
            rows = conn.execute(
                "SELECT business_date, value FROM macro_series_pit WHERE series_id = ? AND value IS NOT NULL ORDER BY business_date DESC LIMIT 2",
                (sid,),
            ).fetchall()
            if not rows:
                continue
            v0 = _f(rows[0]["value"])
            v1 = _f(rows[1]["value"]) if len(rows) > 1 else None
            if v0 is None:
                continue
            bp = round((v0 - v1) * 100.0, 1) if v1 is not None else None
            out.append(
                {
                    "symbol": sid,
                    "name": label,
                    "price": round(v0, 2),
                    "pct_chg": bp,
                    "as_of": str(rows[0]["business_date"]),
                    "is_yield": True,
                }
            )
    return out


def generate_pre_market_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    trade_date: str | None = None,
    enable_live_network: bool = True,
    datahub_client: Any = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Feishu Card 2.0 pre-market overnight briefing via DataHub."""
    now = utc_now_iso()
    td = trade_date or _beijing_now().date().isoformat()
    ctx = collect_shared_brief_context(db_path=db_path, ref_date=td)
    ms = ctx["market_state"]

    data_degraded = False
    degraded_reason = ""
    if enable_live_network:
        overnight_markets, data_degraded, degraded_reason = fetch_overnight_markets_via_datahub(
            db_path=db_path, datahub_client=datahub_client
        )
        overnight_news = fetch_overnight_news(limit=5, datahub_client=datahub_client)
        today_calendar = fetch_today_calendar_summary(
            td, datahub_client=datahub_client, db_path=db_path
        )
    else:
        overnight_markets = []
        overnight_news = []
        today_calendar = {"macro": [], "themes": [], "corporate": []}

    overnight_markets.extend(_query_overnight_yields(db_path))

    opening_discipline = compose_action_discipline(
        ms,
        regime_headline=str((ctx["meta_schedule"] or {}).get("regime_headline") or ""),
    )
    nar = dict(ctx.get("narrative") or {})
    if overnight_markets:
        a50 = next((x for x in overnight_markets if x.get("symbol") == "CHA50.SGX"), None)
        hxc = next((x for x in overnight_markets if x.get("name") == "纳斯达克金龙"), None)
        cnh = next((x for x in overnight_markets if x.get("symbol") == "USDCNH"), None)
        us_items = [
            x for x in overnight_markets if x.get("name") in ("纳斯达克", "道琼斯", "标普500")
        ]
        parts_ov: list[str] = []
        cn_parts: list[str] = []
        if a50 and _f(a50.get("pct_chg")) is not None:
            cn_parts.append(f"A50 {_f(a50.get('pct_chg')):+.2f}%")
        if hxc and _f(hxc.get("pct_chg")) is not None:
            cn_parts.append(f"金龙 {_f(hxc.get('pct_chg')):+.2f}%")
        if cnh and _f(cnh.get("price")) is not None:
            cn_parts.append(f"CNH {_f(cnh.get('price')):.4f}")
        if cn_parts:
            parts_ov.append("中国资产风向（" + " / ".join(cn_parts) + "）")
        if us_items:
            us_avg = sum(_f(x.get("pct_chg")) or 0.0 for x in us_items) / len(us_items)
            mood = "偏暖" if us_avg >= 0.4 else ("承压" if us_avg <= -0.4 else "震荡")
            us_txt = " / ".join(
                f"{x['name']} {_f(x.get('pct_chg')) or 0.0:+.2f}%" for x in us_items[:2]
            )
            parts_ov.append(f"美股{mood}（{us_txt}）")
        if parts_ov:
            nar["live_lead"] = "；".join(parts_ov)

    cio = synthesize_cio_verdict(ctx, live_lead=str(nar.get("live_lead") or ""))
    brief: dict[str, Any] = {
        "available": True,
        "brief_type": "pre_market",
        "trade_date": td,
        "as_of_date": str(ms.get("as_of_date") or td),
        "generated_at": now,
        "data_degraded": data_degraded,
        "degraded_reason": degraded_reason,
        "opening_discipline": opening_discipline,
        "overnight_markets": overnight_markets,
        "overnight_news": overnight_news,
        "today_calendar": today_calendar,
        **ctx,
        "narrative": nar,
        "cio_verdict": cio,
    }
    written_file: str | None = None
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"pre-market-brief-{td}.json"
        out_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        written_file = str(out_path)
    brief["written_file"] = written_file
    brief["feishu_card"] = build_pre_market_card(brief, cockpit_url=cockpit_url)
    return brief


def generate_midday_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    enable_live_network: bool = True,
    datahub_client: Any = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Feishu Card 2.0 midday pulse & live stop-loss check via DataHub."""
    now = utc_now_iso()
    bj_now = _beijing_now().strftime("%Y-%m-%d %H:%M")

    data_degraded = False
    degraded_reasons: list[str] = []
    if enable_live_network:
        indices, pulse, top_sec, bot_sec, mid_deg, mid_reason = fetch_midday_pulse_via_datahub(
            db_path=db_path, datahub_client=datahub_client
        )
        if mid_deg:
            data_degraded = True
            if mid_reason:
                degraded_reasons.append(mid_reason)
    else:
        indices, pulse, top_sec, bot_sec = [], {}, [], []

    live_pos_quotes: dict[str, dict[str, Any]] = {}
    if enable_live_network and db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            port_raw = _query_portfolio_check(conn)
        pos_syms = [str(p["symbol"]) for p in (port_raw.get("positions") or []) if p.get("symbol")]
        if pos_syms:
            q_map, q_deg, q_reason = fetch_stock_quotes_via_datahub(
                pos_syms, db_path=db_path, datahub_client=datahub_client
            )
            live_pos_quotes.update(q_map)
            # Only flag whole midday market brief as degraded when indices ALSO failed.
            if q_deg and not indices:
                data_degraded = True
                if q_reason:
                    degraded_reasons.append(q_reason)

    ctx = collect_shared_brief_context(db_path=db_path, live_quotes=live_pos_quotes)
    ms = ctx["market_state"]
    if (pulse.get("up_count") is None or pulse.get("amount_bn") is None) and db_path.is_file():
        try:
            with connect_research(db_path=db_path, readonly=True) as conn:
                if _table_exists(conn, "bars_daily_raw") and "pct_chg" in _table_columns(
                    conn, "bars_daily_raw"
                ):
                    has_amt = "amount" in _table_columns(conn, "bars_daily_raw")
                    amt_expr = "ROUND(SUM(amount) / 1e8, 1)" if has_amt else "NULL"
                    row = conn.execute(f"""
                        SELECT
                            SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_c,
                            SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS dn_c,
                            SUM(CASE WHEN pct_chg >= 9.5 THEN 1 ELSE 0 END) AS lu_c,
                            SUM(CASE WHEN pct_chg <= -9.5 THEN 1 ELSE 0 END) AS ld_c,
                            {amt_expr} AS amt_yi,
                            MAX(trade_date) AS td
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock'
                          AND trade_date = (SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = 'stock')
                        """).fetchone()
                    if row and row[0] is not None:
                        pulse.setdefault("up_count", int(row[0]))
                        pulse.setdefault("down_count", int(row[1] or 0))
                        pulse.setdefault("limit_up_count", int(row[2] or 0))
                        pulse.setdefault("limit_down_count", int(row[3] or 0))
                        amt_yi = _f(row[4])
                        if amt_yi is not None and amt_yi > 0 and pulse.get("amount_bn") is None:
                            pulse["amount_bn"] = amt_yi
                            pulse["estimated_full_day_bn"] = amt_yi
                            pulse["is_baseline_turnover"] = True
                            pulse["turnover_as_of"] = str(row[5] or "")[:10]
        except sqlite3.Error as exc:
            log.debug("midday_breadth_fallback_failed error=%s", exc)

    sectors_is_baseline = False
    if not top_sec and not bot_sec:
        top_sec = list(ctx.get("sw1_top5_1d") or [])
        bot_sec = list(ctx.get("sw1_bottom5_1d") or [])
        if top_sec or bot_sec:
            sectors_is_baseline = True
    afternoon_discipline = compose_action_discipline(ms)
    nar_mid = dict(ctx.get("narrative") or {})
    mid_idx_parts: list[str] = []
    if indices:
        sh = next((x for x in indices if x.get("name") == "上证指数"), indices[0])
        cyb = next((x for x in indices if x.get("name") == "创业板指"), None)
        kc = next((x for x in indices if x.get("name") == "科创综指"), None)
        mid_idx_parts.append(f"{sh['name']} {_f(sh.get('pct_chg')) or 0.0:+.2f}%")
        if cyb:
            mid_idx_parts.append(f"创业板 {_f(cyb.get('pct_chg')) or 0.0:+.2f}%")
        if kc:
            mid_idx_parts.append(f"科创综指 {_f(kc.get('pct_chg')) or 0.0:+.2f}%")
    if mid_idx_parts:
        nar_mid["live_lead"] = " / ".join(mid_idx_parts)

    mid_struct_parts: list[str] = []
    if top_sec or bot_sec:
        up_s = "、".join(x["name"] for x in top_sec[:3])
        dn_s = "、".join(x["name"] for x in bot_sec[:2])
        if up_s and dn_s:
            mid_struct_parts.append(f"早盘领涨集中在{up_s}，{dn_s}承压走弱")
        elif up_s:
            mid_struct_parts.append(f"早盘领涨集中在{up_s}")
    up_c = pulse.get("up_count")
    dn_c = pulse.get("down_count")
    if up_c is not None and dn_c is not None:
        ratio_txt = (
            "普涨回暖" if up_c > dn_c * 1.4 else ("偏弱分化" if dn_c > up_c * 1.4 else "涨跌均衡")
        )
        mid_struct_parts.append(f"涨跌比 {up_c} / {dn_c}（{ratio_txt}）")
    est_bn = _f(pulse.get("estimated_full_day_bn") or pulse.get("amount_bn"))
    if est_bn is not None:
        vol_txt = "万亿活跃" if est_bn >= 10_000 else "温和缩量"
        mid_struct_parts.append(f"量能维持{vol_txt}")
    if mid_struct_parts:
        nar_mid["structure_insight"] = "；".join(mid_struct_parts) + "。"

    brief: dict[str, Any] = {
        "available": True,
        "brief_type": "midday",
        "as_of_time": bj_now,
        "generated_at": now,
        "data_degraded": data_degraded,
        "degraded_reason": "；".join(dict.fromkeys(degraded_reasons)),
        "indices": indices,
        "market_pulse": pulse,
        "sectors_top5": top_sec,
        "sectors_bottom5": bot_sec,
        "sectors_is_baseline": sectors_is_baseline,
        "dual_profiles": ctx["dual_profiles"],
        "default_mandate_id": ctx.get("default_mandate_id"),
        "default_mandate_name": ctx.get("default_mandate_name"),
        "default_mandate_equity_cap": ctx.get("default_mandate_equity_cap"),
        "afternoon_discipline": afternoon_discipline,
        "portfolio_check": ctx["portfolio_check"],
        "personal_risk_events": ctx.get("personal_risk_events") or [],
        "market_state": ms,
        "narrative": nar_mid,
    }
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"midday-brief-{bj_now[:10]}.json"
        out_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        brief["written_file"] = str(out_path)
    brief["feishu_card"] = build_midday_card(brief, cockpit_url=cockpit_url)
    return brief


def generate_live_portfolio_brief(
    *,
    db_path: Path = DB_PATH,
    enable_live_network: bool = True,
    datahub_client: Any = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate Topic 2 Live Portfolio P&L & Stop-Loss Safety Cushion payload & Feishu Card.

    Used by both trading-day `14:30` automated push (silent skip when 0 open positions)
    and `/rwb positions` / `positions` button callback.
    """
    now = utc_now_iso()
    bj_now = _beijing_now().strftime("%Y-%m-%d %H:%M")
    if not db_path.is_file():
        card = build_journal_list_card(
            [],
            degraded=False,
            as_of_time=bj_now,
            cockpit_url=cockpit_url,
        )
        return {
            "available": False,
            "open_count": 0,
            "portfolio": {"open_positions": [], "closed_trades": [], "summary": {"open_count": 0}},
            "feishu_card": card,
            "as_of_time": bj_now,
            "generated_at": now,
        }

    # First pass to identify open symbols
    with connect_research(db_path=db_path, readonly=True) as conn:
        raw_port = _query_portfolio_check(conn)
        open_syms = [str(p["symbol"]) for p in (raw_port.get("positions") or []) if p.get("symbol")]

    live_quotes: dict[str, dict[str, Any]] = {}
    degraded = False
    degraded_reason = ""
    if enable_live_network and open_syms:
        live_quotes, degraded, degraded_reason = fetch_stock_quotes_via_datahub(
            open_syms, db_path=db_path, datahub_client=datahub_client
        )

    ctx = collect_shared_brief_context(db_path=db_path, live_quotes=live_quotes)
    port = ctx.get("portfolio_check") or {}
    open_positions = port.get("open_positions") or port.get("positions") or []
    closed_trades = port.get("closed_trades") or []

    mandate_reconcile: dict[str, Any] | None = None
    default_mandate_id = str(ctx.get("default_mandate_id") or "equity_mixed")
    default_mandate_name = str(ctx.get("default_mandate_name") or "")
    target_eq = _f(ctx.get("default_mandate_equity_cap"))
    try:
        from research_engine.ops.portfolio_mandates import evaluate_mandate

        m_eval = evaluate_mandate(default_mandate_id, db_path=db_path, holdings=open_positions)
        if m_eval.get("available"):
            default_mandate_name = str(m_eval.get("short_name") or m_eval.get("name") or "")
            target_eq = _f(m_eval.get("equity_cap_pct"))
            mandate_reconcile = m_eval.get("holdings_deviation")
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("live_portfolio_mandate_reconcile_failed error=%s", exc)

    card = build_journal_list_card(
        portfolio=port,
        closed_trades=closed_trades,
        risk_events=ctx.get("personal_risk_events"),
        mandate_reconcile=mandate_reconcile,
        default_mandate_name=default_mandate_name,
        target_equity_cap=target_eq,
        degraded=degraded,
        degraded_reason=degraded_reason,
        as_of_time=bj_now,
        cockpit_url=cockpit_url,
    )
    return {
        "available": True,
        "open_count": len(open_positions),
        "closed_count": len(closed_trades),
        "data_degraded": degraded,
        "degraded_reason": degraded_reason,
        "portfolio": port,
        "mandate_reconcile": mandate_reconcile,
        "default_mandate_id": default_mandate_id,
        "default_mandate_name": default_mandate_name,
        "as_of_time": bj_now,
        "generated_at": now,
        "feishu_card": card,
    }
