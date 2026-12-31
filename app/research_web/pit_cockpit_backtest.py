"""Pure-stdlib PIT ETF universe classification and backtest computation engine.

Strictly zero `research_engine`, `fastapi`, or direct `app.research_web.pit_lake` imports.
"""

from __future__ import annotations

import bisect
import math
import sqlite3
import statistics
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

from .analytics_drawdown import MAX_DRAWDOWN
from .pit_cockpit_queries import (
    _normalize_symbol,
    _round_float,
    _table_columns,
    _table_exists,
    _to_float,
)

log = get_logger(__name__)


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


def _compute_series_drawdown_core(
    dates: list[str],
    navs: list[float],
) -> tuple[list[float], float, str | None, str | None, int | None, int, int]:
    """Return `(dd_series_pct, max_dd_pct, peak_date, trough_date, recovery_days, peak_idx, trough_idx)`."""
    if not dates or not navs:
        return [], 0.0, None, None, None, 0, 0
    if len(dates) != len(navs):
        raise ValueError("drawdown_dates_mismatch")
    try:
        result = MAX_DRAWDOWN.calculate(navs, initial_nav=None, version="1.0.0")
    except ValueError as exc:
        raise ValueError("drawdown_nav_invalid") from exc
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
        _compute_series_drawdown_core(dates, navs)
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


def query_pit_cockpit_etf_universe(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    q: str | None,
    category: str | None,
    limit: int,
) -> dict[str, Any]:
    """Query in-lake ETF universe (plus virtual CASH_CN), presets, and GS mapping rules."""
    q_norm = (q or "").strip().lower()
    cat_norm = (category or "").strip().lower()
    if cat_norm == "all":
        cat_norm = ""

    items: list[dict[str, Any]] = []
    max_etf_dt: str | None = None

    try:
        with open_ro(db_path) as conn:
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


def execute_pit_cockpit_etf_backtest(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    payload: Any,
) -> dict[str, Any]:
    """Run pure read-only PIT ETF portfolio backtest (static or 5-state regime-dynamic)."""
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
        with open_ro(db_path) as conn:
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
        _, bench_max_dd_pct, _, _, _, _, _ = _compute_series_drawdown_core(eff_dates, bench_navs)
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
        _, w_p_dd, _, _, _, _, _ = _compute_series_drawdown_core(w_dates, w_port)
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
