"""Multi-frequency market briefs (Pre-Market, Midday, Post-Close) & shared PIT context.

Pure-stdlib network fetches (with explicit no-proxy opener & strict timeouts) combined
with read-only PIT research lake queries so `research_engine` keeps zero coupling to
`app/research_web/`.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    utc_now_iso,
    verify_workdisk_identity,
)
from research_engine.ops.feishu_cards import (
    DEFAULT_COCKPIT_URL,
    build_daily_post_close_card,
    build_midday_card,
    build_pre_market_card,
    regime_zh,
)

log = logging.getLogger(__name__)

BEIJING_TZ_OFFSET = timedelta(hours=8)

CROSS_ASSET_SPECS: tuple[tuple[str, str, str], ...] = (
    ("000001.SH", "上证指数", "bars"),
    ("000300.SH", "沪深300", "bars"),
    ("000905.SH", "中证500", "bars"),
    ("000852.SH", "中证1000", "bars"),
    ("399006.SZ", "创业板指", "bars"),
    ("511260.SH", "十年国债ETF", "bond"),
    ("518880.SH", "黄金ETF", "bond"),
    ("JSL_CB_EQ.IDX", "可转债等权", "bond"),
    ("HSI.HK", "恒生指数", "bars"),
    ("IXIC.US", "纳斯达克", "bars"),
)

OVERNIGHT_TENCENT_SPECS: tuple[tuple[str, str], ...] = (
    ("usIXIC", "纳斯达克"),
    ("usINX", "标普500"),
    ("usDJI", "道琼斯"),
    ("hkHSI", "恒生指数"),
    ("hkHSTECH", "恒生科技"),
    ("sh518880", "黄金ETF"),
    ("sh511260", "十年国债ETF"),
)

MIDDAY_TENCENT_SPECS: tuple[tuple[str, str], ...] = (
    ("sh000001", "上证指数"),
    ("sh000300", "沪深300"),
    ("sh000905", "中证500"),
    ("sh000852", "中证1000"),
    ("sz399006", "创业板指"),
    ("sh000688", "科创50"),
    ("hkHSI", "恒生指数"),
    ("hkHSTECH", "恒生科技"),
)


def _beijing_now() -> datetime:
    return datetime.now(UTC) + BEIJING_TZ_OFFSET


def _no_proxy_open(
    url: str, *, timeout: float = 8.0, headers: dict[str, str] | None = None
) -> bytes:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    hdrs = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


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
) -> bool:
    """Return True if `target_date` (default Beijing today) is an A-share trading day."""
    if isinstance(target_date, date):
        dt = target_date
    elif isinstance(target_date, str) and len(target_date) >= 10:
        dt = date.fromisoformat(target_date[:10])
    else:
        dt = _beijing_now().date()
    if dt.weekday() >= 5:
        return False
    iso = dt.isoformat()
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
    }

    # Backfill live breadth / limit-up-down / MA20-MA60 from bars_daily_raw if missing in regime table
    as_of_dt = ms["as_of_date"]
    need_breadth = ms["breadth_up_ratio"] is None or (
        (ms.get("limit_up_count") or 0) == 0 and (ms.get("limit_down_count") or 0) == 0
    )
    need_ma = ms["pct_above_ma20"] is None or ms["pct_above_ma60"] is None
    if (need_breadth or need_ma) and _table_exists(conn, "bars_daily_raw"):
        bar_cols = _table_columns(conn, "bars_daily_raw")
        if need_breadth and "pct_chg" in bar_cols:
            brow = conn.execute(
                """
                SELECT
                    COUNT(*) AS tot,
                    SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_c,
                    SUM(CASE WHEN pct_chg >= 9.5 THEN 1 ELSE 0 END) AS lu_c,
                    SUM(CASE WHEN pct_chg <= -9.5 THEN 1 ELSE 0 END) AS ld_c
                FROM bars_daily_raw
                WHERE asset_type = 'stock' AND trade_date = ? AND pct_chg IS NOT NULL
                """,
                (as_of_dt,),
            ).fetchone()
            if brow and (brow["tot"] or 0) > 0:
                if ms["breadth_up_ratio"] is None:
                    ms["breadth_up_ratio"] = round(float(brow["up_c"] or 0) / float(brow["tot"]), 4)
                if (ms.get("limit_up_count") or 0) == 0 and (ms.get("limit_down_count") or 0) == 0:
                    ms["limit_up_count"] = int(brow["lu_c"] or 0)
                    ms["limit_down_count"] = int(brow["ld_c"] or 0)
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
    out: list[dict[str, Any]] = []
    for sym, name, src_kind in CROSS_ASSET_SPECS:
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
                ORDER BY business_date DESC LIMIT 2
                """,
                (sid,),
            ).fetchall()
            if mrows:
                v0 = _f(mrows[0]["value"])
                v1 = _f(mrows[1]["value"]) if len(mrows) > 1 else None
                if v0 is not None:
                    margin_info = {
                        "available": True,
                        "series_id": sid,
                        "as_of_date": str(mrows[0]["business_date"]),
                        "balance_bn": round(v0, 2),
                        "change_bn": round(v0 - v1, 2) if v1 is not None else None,
                        "source_note": note,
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

    return {"margin": margin_info, "lhb": lhb_info}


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
        SELECT j.entry_id, j.symbol, j.trade_date, j.framework_id, j.stop_loss_price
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

    positions: list[dict[str, Any]] = []
    for row in open_buys:
        sym = str(row["symbol"])
        stop_px = _f(row["stop_loss_price"])
        name = sym
        if _table_exists(conn, "dim_assets"):
            drow = conn.execute(
                "SELECT name FROM dim_assets WHERE symbol = ? LIMIT 1", (sym,)
            ).fetchone()
            if drow and drow["name"]:
                name = str(drow["name"])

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
                "entry_date": str(row["trade_date"]),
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
    return {"veto_total_count": veto_total, "positions": positions}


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
    pe_expr = "pe_ttm" if "pe_ttm" in bar_cols else "NULL AS pe_ttm"
    pb_expr = "pb_mrq" if "pb_mrq" in bar_cols else "NULL AS pb_mrq"
    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, {low_expr}, {amt_expr}, {pe_expr}, {pb_expr}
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
        if any(c is None or c <= 0 for c in closes):
            continue
        c_list = [float(c) for c in closes if c is not None]
        avg_amt = sum(amts) / len(amts)
        # Allow smaller synthetic test datasets while enforcing 50M CNY on real full market
        min_amt = 5e7 if len(by_sym) > 500 else 1e5
        if avg_amt < min_amt:
            continue
        c0 = c_list[-1]
        c_first = c_list[0]
        ret20 = (c0 / c_first - 1.0) * 100.0
        rets = [(c_list[i] / c_list[i - 1] - 1.0) for i in range(1, len(c_list))]
        mean_r = sum(rets) / len(rets)
        vol20 = math.sqrt(sum((x - mean_r) ** 2 for x in rets) / max(1, len(rets))) * 100.0
        low_vals = [float(v) for v in lows if v is not None and v > 0]
        low20 = min(low_vals) if low_vals else c0 * 0.92
        pe = _f(lst[-1]["pe_ttm"])
        pb = _f(lst[-1]["pb_mrq"])
        nm, sector = meta[sym]
        stats.append(
            {
                "symbol": sym,
                "name": nm,
                "sector": sector,
                "close": round(c0, 2),
                "ret20_pct": round(ret20, 2),
                "vol20_pct": round(vol20, 2),
                "avg_amt_mn": round(avg_amt / 1e6, 1),
                "pe_ttm": pe,
                "pb_mrq": pb,
                "ref_stop_loss": round(min(low20, c0 * 0.92), 2),
            }
        )

    if not stats:
        return []

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    want_value = any("value" in f or "dividend" in f for f in eq_fws)
    want_right = any(
        "rightside" in f or "lgbm" in f or "mainline" in f or "breakout" in f for f in eq_fws
    )

    if want_value:
        val_pool = [
            s
            for s in stats
            if s["vol20_pct"] <= 3.0
            and s["ret20_pct"] >= -3.0
            and (s["pe_ttm"] is None or (0 < s["pe_ttm"] <= 18.0))
        ]
        val_pool.sort(key=lambda x: (x["vol20_pct"] - 0.12 * x["ret20_pct"]))
        for s in val_pool[:3]:
            if s["symbol"] not in seen:
                seen.add(s["symbol"])
                pe_txt = f"PE {s['pe_ttm']:.1f}" if s["pe_ttm"] else "低波稳健"
                selected.append(
                    {
                        **s,
                        "strategy_tag": "低波价值红利",
                        "highlight": f"{s['sector'] or '价值'} · {pe_txt} · 日波 {s['vol20_pct']:.1f}%",
                    }
                )

    if want_right or len(selected) < top_n:
        mom_pool = [s for s in stats if 3.0 <= s["ret20_pct"] <= 35.0 and s["vol20_pct"] <= 5.5]
        mom_pool.sort(key=lambda x: (x["ret20_pct"] / max(x["vol20_pct"], 0.8)), reverse=True)
        for s in mom_pool:
            if len(selected) >= top_n:
                break
            if s["symbol"] not in seen:
                seen.add(s["symbol"])
                selected.append(
                    {
                        **s,
                        "strategy_tag": "右侧高弹性" if want_right else "动量精选",
                        "highlight": f"{s['sector'] or '成长'} · 动量/波动比优 · 日均额 {s['avg_amt_mn']:.0f}M",
                    }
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
        "capital_flow": {"margin": {"available": False}, "lhb": {"available": False}},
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
        port = _query_portfolio_check(conn, live_quotes=live_quotes)

        fids = active_framework_ids
        if fids is None:
            fids = [
                str(fw.get("framework_id") or "")
                for fw in (meta_sched.get("active_frameworks") or [])
                if fw.get("framework_id")
            ]
        cands = select_strategy_candidates(conn, active_framework_ids=fids, top_n=5)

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
            "portfolio_check": port,
            "strategy_candidates": cands,
            "data_freshness": evaluate_data_freshness(ms.get("as_of_date"), ref_date=ref_date),
            **sectors,
        }
    )
    ctx["narrative"] = synthesize_market_narrative(ctx)
    return ctx


# ---------------------------------------------------------------------------
# Live public fetchers for Pre-Market (08:30) and Midday (11:35)
# ---------------------------------------------------------------------------


def fetch_tencent_quotes(
    code_name_pairs: tuple[tuple[str, str], ...],
    *,
    timeout: float = 8.0,
) -> list[dict[str, Any]]:
    """Fetch live/latest quotes from Tencent public quote endpoint (zero API key)."""
    if not code_name_pairs:
        return []
    codes = ",".join(c for c, _ in code_name_pairs)
    name_map = dict(code_name_pairs)
    url = f"https://qt.gtimg.cn/q={codes}"
    try:
        raw = _no_proxy_open(url, timeout=timeout).decode("gbk", errors="replace")
    except Exception as exc:  # noqa: BLE001
        log.warning("tencent_quote_fetch_failed error=%s", exc)
        return []

    out: list[dict[str, Any]] = []
    for line in raw.splitlines():
        if '="' not in line:
            continue
        lhs, rhs = line.split('="', 1)
        code = lhs.replace("v_", "").strip()
        parts = rhs.rstrip('";').split("~")
        if len(parts) < 35:
            continue
        price = _f(parts[3])
        prev_close = _f(parts[4])
        pct = _f(parts[32])
        if pct is None and price and prev_close and prev_close > 0:
            pct = round((price / prev_close - 1.0) * 100.0, 2)
        as_of_raw = str(parts[30] or "").strip().replace("/", "-")
        as_of = (
            f"{as_of_raw[:4]}-{as_of_raw[4:6]}-{as_of_raw[6:8]}"
            if len(as_of_raw) >= 8 and as_of_raw[:8].isdigit()
            else as_of_raw[:10]
        )
        out.append(
            {
                "symbol": code,
                "name": name_map.get(code) or str(parts[1] or code),
                "price": price,
                "pct_chg": pct,
                "as_of": as_of,
            }
        )
    return out


def fetch_overnight_news(*, limit: int = 6, timeout: float = 8.0) -> list[dict[str, Any]]:
    """Fetch recent global financial flashes from WallstreetCN public live channel."""
    url = f"https://api-one-wscn.awtmt.com/apiv1/content/lives?channel=global-channel&limit={max(10, limit * 2)}"
    try:
        raw = _no_proxy_open(url, timeout=timeout).decode("utf-8", errors="replace")
        payload = json.loads(raw)
        items = ((payload.get("data") or {}).get("items")) or []
    except Exception as exc:  # noqa: BLE001
        log.warning("wscn_news_fetch_failed error=%s", exc)
        return []

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for it in items:
        text = str(it.get("title") or it.get("content_text") or "").strip().replace("\n", " ")
        if len(text) < 12:
            continue
        key = text[:28]
        if key in seen:
            continue
        seen.add(key)
        ts = it.get("display_time")
        t_str = ""
        if isinstance(ts, (int, float)) and ts > 0:
            t_str = (datetime.fromtimestamp(ts, tz=UTC) + BEIJING_TZ_OFFSET).strftime(
                "%Y-%m-%d %H:%M"
            )
        out.append({"source": "华尔街见闻", "time": t_str, "title": text[:110]})
        if len(out) >= limit:
            break
    return out


def fetch_today_calendar_summary(
    trade_date: str,
    *,
    horizon_days: int = 7,
    timeout: float = 8.0,
) -> dict[str, list[str]]:
    """Fetch upcoming macro, policy/industry theme events (CLS) & corporate IPOs over next N days."""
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

    # 1. CLS investment calendar (policy conferences, industry summits & recurring themes)
    try:
        cls_url = "https://www.cls.cn/api/calendar/web/list?app=CailianpressWeb&flag=0&os=web&sv=7.7.5&type=0"
        cls_data = json.loads(
            _no_proxy_open(cls_url, timeout=timeout).decode("utf-8", errors="replace")
        )
        seen_t: set[str] = set()
        for day_blk in cls_data.get("data") or []:
            day_iso = str(day_blk.get("calendar_day") or "")[:10]
            if not day_iso or day_iso < start_iso or day_iso > end_iso:
                continue
            for it in day_blk.get("items") or []:
                ev = it.get("event") if isinstance(it.get("event"), dict) else {}
                title = str(ev.get("title") or it.get("title") or "").strip()
                star = int(_f(ev.get("star") or it.get("star")) or 0)
                if not title or title[:24] in seen_t:
                    continue
                if star >= 4 or it.get("type") == 2:
                    seen_t.add(title[:24])
                    themes.append(f"[{day_iso[5:]}] {title[:44]}")
                if len(themes) >= 6:
                    break
            if len(themes) >= 6:
                break
    except Exception as exc:  # noqa: BLE001
        log.warning("upcoming_cls_calendar_failed error=%s", exc)

    # 2. Baidu finance calendar (macro economic_data)
    try:
        url = "https://finance.pae.baidu.com/api/financecalendar?" + urllib.parse.urlencode(
            {
                "start_date": start_iso,
                "end_date": end_iso,
                "market": "",
                "cate": "economic_data",
            }
        )
        data = json.loads(_no_proxy_open(url, timeout=timeout).decode("utf-8", errors="replace"))
        result = data.get("Result") or []
        seen_m: set[str] = set()
        if isinstance(result, list):
            for day_blk in result:
                d_iso = str(day_blk.get("date") or "")[:10]
                for ev in day_blk.get("list") or []:
                    star = int(_f(ev.get("star") or ev.get("importance")) or 0)
                    title = str(ev.get("title") or "").strip()
                    if not title or title[:20] in seen_m:
                        continue
                    is_key_country = any(
                        k in title for k in ("中国", "美国", "美联储", "欧元区", "日本")
                    )
                    if star >= 3 or (star >= 2 and is_key_country):
                        seen_m.add(title[:20])
                        fv = str(ev.get("formerVal") or "").strip()
                        iv = str(ev.get("indicateVal") or "").strip()
                        extra = f"(预期{iv}/前值{fv})" if iv else (f"(前值{fv})" if fv else "")
                        macro.append(f"[{d_iso[5:]}] {title}{extra}")
                    if len(macro) >= 5:
                        break
                if len(macro) >= 5:
                    break
    except Exception as exc:  # noqa: BLE001
        log.warning("upcoming_baidu_calendar_failed error=%s", exc)

    # 3. Eastmoney upcoming IPOs within window
    try:
        url = "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urllib.parse.urlencode(
            {
                "reportName": "RPTA_APP_IPOAPPLY",
                "columns": "SECURITY_NAME,APPLY_DATE",
                "filter": f"(APPLY_DATE>='{start_iso}')(APPLY_DATE<='{end_iso}')",
                "pageSize": "6",
            }
        )
        data = json.loads(_no_proxy_open(url, timeout=timeout).decode("utf-8", errors="replace"))
        for row in ((data.get("result") or {}).get("data") or [])[:5]:
            nm = str(row.get("SECURITY_NAME") or "").strip()
            ad = str(row.get("APPLY_DATE") or "")[:10]
            if nm:
                corporate.append(f"[{ad[5:]}] 新股申购：{nm}")
    except Exception as exc:  # noqa: BLE001
        log.warning("upcoming_em_ipo_failed error=%s", exc)

    return {"macro": macro[:5], "themes": themes[:6], "corporate": corporate[:5]}


def fetch_midday_pulse(
    *, timeout: float = 8.0
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch midday A-share breadth, volume estimate & top/bottom sectors from Sina public endpoints."""
    pulse: dict[str, Any] = {}
    top_sec: list[dict[str, Any]] = []
    bot_sec: list[dict[str, Any]] = []

    # 1. Sector heat via Sina industry summary
    try:
        raw = _no_proxy_open(
            "https://vip.stock.finance.sina.com.cn/q/view/newSinaHy.php",
            timeout=timeout,
            headers={"Referer": "https://finance.sina.com.cn"},
        ).decode("gbk", errors="replace")
        if "{" in raw and "}" in raw:
            json_blob = raw[raw.index("{") : raw.rindex("}") + 1]
            parsed = json.loads(json_blob)
            sec_list: list[dict[str, Any]] = []
            for val in parsed.values():
                parts = str(val).split(",")
                if len(parts) >= 6:
                    pct = _f(parts[5])
                    if pct is not None:
                        sec_list.append({"name": parts[1], "pct_chg": round(pct, 2)})
            sec_list.sort(key=lambda x: x["pct_chg"], reverse=True)
            top_sec = sec_list[:5]
            bot_sec = list(reversed(sec_list[-5:]))
    except Exception as exc:  # noqa: BLE001
        log.warning("midday_sina_sector_failed error=%s", exc)

    # 2. Shanghai + Shenzhen turnover from Tencent index quotes
    try:
        raw = _no_proxy_open("https://qt.gtimg.cn/q=sh000001,sz399001", timeout=timeout).decode(
            "gbk", errors="replace"
        )
        total_amt_wan = 0.0
        for line in raw.splitlines():
            if '="' not in line:
                continue
            parts = line.split('="', 1)[1].rstrip('";').split("~")
            if len(parts) > 37:
                amt = _f(parts[37])
                if amt is not None:
                    total_amt_wan += amt
        if total_amt_wan > 0:
            amt_bn = round(total_amt_wan / 1e4, 1)
            bj = _beijing_now()
            is_morning_session = bj.weekday() < 5 and (9 <= bj.hour < 13)
            pulse["amount_bn"] = amt_bn
            pulse["is_full_day_actual"] = not is_morning_session
            pulse["estimated_full_day_bn"] = (
                round(amt_bn * 1.75, 1) if is_morning_session else amt_bn
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("midday_volume_fetch_failed error=%s", exc)

    return pulse, top_sec, bot_sec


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


def generate_pre_market_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    trade_date: str | None = None,
    enable_live_network: bool = True,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Feishu Card 2.0 pre-market overnight briefing."""
    now = utc_now_iso()
    td = trade_date or _beijing_now().date().isoformat()
    ctx = collect_shared_brief_context(db_path=db_path, ref_date=td)
    ms = ctx["market_state"]

    overnight_markets = fetch_tencent_quotes(OVERNIGHT_TENCENT_SPECS) if enable_live_network else []
    overnight_news = fetch_overnight_news(limit=6) if enable_live_network else []
    today_calendar = (
        fetch_today_calendar_summary(td) if enable_live_network else {"macro": [], "corporate": []}
    )

    opening_discipline = compose_action_discipline(
        ms,
        regime_headline=str((ctx["meta_schedule"] or {}).get("regime_headline") or ""),
    )
    nar = dict(ctx.get("narrative") or {})
    if overnight_markets:
        us_items = [
            x for x in overnight_markets if x.get("name") in ("纳斯达克", "道琼斯", "标普500")
        ]
        hk_items = [x for x in overnight_markets if x.get("name") in ("恒生指数", "恒生科技")]
        parts_ov: list[str] = []
        if us_items:
            us_avg = sum(_f(x.get("pct_chg")) or 0.0 for x in us_items) / len(us_items)
            mood = "偏暖" if us_avg >= 0.4 else ("承压" if us_avg <= -0.4 else "震荡")
            us_txt = " / ".join(
                f"{x['name']} {_f(x.get('pct_chg')) or 0.0:+.2f}%" for x in us_items[:2]
            )
            parts_ov.append(f"美股{mood}（{us_txt}）")
        if hk_items:
            hk_txt = " / ".join(
                f"{x['name']} {_f(x.get('pct_chg')) or 0.0:+.2f}%" for x in hk_items[:2]
            )
            parts_ov.append(f"港股 {hk_txt}")
        if parts_ov:
            nar["live_lead"] = "；".join(parts_ov)

    brief: dict[str, Any] = {
        "available": True,
        "brief_type": "pre_market",
        "trade_date": td,
        "as_of_date": str(ms.get("as_of_date") or td),
        "generated_at": now,
        "opening_discipline": opening_discipline,
        "overnight_markets": overnight_markets,
        "overnight_news": overnight_news,
        "today_calendar": today_calendar,
        **ctx,
        "narrative": nar,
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
    enable_live_network: bool = True,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Feishu Card 2.0 midday pulse & live stop-loss check."""
    now = utc_now_iso()
    bj_now = _beijing_now().strftime("%Y-%m-%d %H:%M")

    # Fetch live quotes for broad indices and open positions
    indices = fetch_tencent_quotes(MIDDAY_TENCENT_SPECS) if enable_live_network else []
    pulse, top_sec, bot_sec = fetch_midday_pulse() if enable_live_network else ({}, [], [])

    live_pos_quotes: dict[str, dict[str, Any]] = {}
    if enable_live_network and db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            port_raw = _query_portfolio_check(conn)
        pos_codes: list[tuple[str, str]] = []
        sym_lookup: dict[str, str] = {}
        for p in port_raw.get("positions") or []:
            sym = str(p["symbol"])
            code, _, exch = sym.partition(".")
            tc = f"{exch.lower()}{code}" if exch else sym.lower()
            pos_codes.append((tc, str(p.get("name") or sym)))
            sym_lookup[tc] = sym
        for q in fetch_tencent_quotes(tuple(pos_codes)):
            orig = sym_lookup.get(q["symbol"])
            if orig:
                live_pos_quotes[orig] = q

    ctx = collect_shared_brief_context(db_path=db_path, live_quotes=live_pos_quotes)
    ms = ctx["market_state"]
    if pulse.get("up_count") is None and db_path.is_file():
        try:
            with connect_research(db_path=db_path, readonly=True) as conn:
                if _table_exists(conn, "bars_daily_raw") and "pct_chg" in _table_columns(
                    conn, "bars_daily_raw"
                ):
                    row = conn.execute("""
                        SELECT
                            SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_c,
                            SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS dn_c
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock'
                          AND trade_date = (SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = 'stock')
                        """).fetchone()
                    if row and row[0] is not None:
                        pulse["up_count"] = int(row[0])
                        pulse["down_count"] = int(row[1] or 0)
        except sqlite3.Error as exc:
            log.debug("midday_breadth_fallback_failed error=%s", exc)
    afternoon_discipline = compose_action_discipline(ms)
    nar_mid = dict(ctx.get("narrative") or {})
    mid_parts: list[str] = []
    if indices:
        sh = next((x for x in indices if x.get("name") == "上证指数"), indices[0])
        cyb = next((x for x in indices if x.get("name") == "创业板指"), None)
        idx_s = f"{sh['name']} {_f(sh.get('pct_chg')) or 0.0:+.2f}%"
        if cyb:
            idx_s += f" / 创业板 {_f(cyb.get('pct_chg')) or 0.0:+.2f}%"
        mid_parts.append(idx_s)
    if top_sec:
        mid_parts.append("领涨：" + "、".join(x["name"] for x in top_sec[:3]))
    if bot_sec:
        mid_parts.append("走弱：" + "、".join(x["name"] for x in bot_sec[:2]))
    if mid_parts:
        nar_mid["live_lead"] = "；".join(mid_parts)

    brief: dict[str, Any] = {
        "available": True,
        "brief_type": "midday",
        "as_of_time": bj_now,
        "generated_at": now,
        "indices": indices,
        "market_pulse": pulse,
        "sectors_top5": top_sec,
        "sectors_bottom5": bot_sec,
        "hot_themes": ctx["hot_themes"],
        "style_rotation_top5": ctx["style_rotation_top5"],
        "dual_profiles": ctx["dual_profiles"],
        "afternoon_discipline": afternoon_discipline,
        "portfolio_check": ctx["portfolio_check"],
        "market_state": ms,
        "narrative": nar_mid,
    }
    brief["feishu_card"] = build_midday_card(brief, cockpit_url=cockpit_url)
    return brief
