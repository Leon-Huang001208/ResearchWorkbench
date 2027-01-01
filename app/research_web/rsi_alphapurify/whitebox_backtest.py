"""Polars white-box quantile backtesting engine with dynamic weight drift & exact attribution.

Strict zero-lookahead protocol:
- Cross-sectional quantile membership at date `t` is assigned solely from T-1 factor value `factor(t)`.
- Forward return `fwd_return(t)` is realized over `(t, t+1]`.
- Between rebalance dates (`idx % rebalance_every != 0`), weights drift dynamically with realized
  asset returns (`w_end[i] = w_start[i] * (1 + r_i) / sum(w_start * (1 + r))`).
- Every `(date, quantile)` and `(date, side)` snapshot exposes exact constituent weights,
  drifted weights, turnover deltas, asset returns, and return contributions such that
  `sum(return_contribution) == group_gross_return` within floating-point precision (`< 1e-12`).
"""

from __future__ import annotations

import logging
import math
import time
from datetime import date as date_cls
from typing import Any

import numpy as np
import polars as pl

logger = logging.getLogger(__name__)

_EPS = 1e-12
_VALID_SIDES = ("long", "short", "long_short")

_DEMO_INDUSTRIES = ("Tech", "Finance", "Healthcare", "Consumer", "Industrial", "Energy")


def _month_end_dates(n_dates: int, start_year: int = 2023, start_month: int = 1) -> list[str]:
    """Generate deterministic ISO month-end dates."""
    out: list[str] = []
    year = start_year
    month = start_month
    for _ in range(n_dates):
        if month == 12:
            next_y, next_m = year + 1, 1
        else:
            next_y, next_m = year, month + 1
        last_day = (date_cls(next_y, next_m, 1) - date_cls(year, month, 1)).days
        out.append(f"{year:04d}-{month:02d}-{last_day:02d}")
        year, month = next_y, next_m
    return out


def build_reference_factor_panel(
    *,
    n_dates: int = 36,
    n_assets: int = 30,
    seed: int = 42,
    include_outliers: bool = True,
) -> list[dict[str, Any]]:
    """Build a deterministic synthetic reference factor panel (mode='reference_demo').

    Includes realistic industry tilts, log-normal market caps, multi-style exposures,
    predictive alpha signal, and optional outliers/nulls so purification & white-box
    quantile backtesting can be demonstrated interactively without fabricating live quotes.
    """
    if n_dates < 3:
        raise ValueError("n_dates 至少为 3")
    if n_assets < 5:
        raise ValueError("n_assets 至少为 5")

    rng = np.random.default_rng(seed)
    dates = _month_end_dates(n_dates)
    assets = [f"SYN_{i + 1:03d}" for i in range(n_assets)]
    industries = [_DEMO_INDUSTRIES[i % len(_DEMO_INDUSTRIES)] for i in range(n_assets)]
    base_log_mcap = rng.normal(loc=22.5, scale=1.1, size=n_assets)
    ind_bias_map = {
        "Tech": 0.45,
        "Finance": -0.35,
        "Healthcare": 0.20,
        "Consumer": 0.15,
        "Industrial": -0.15,
        "Energy": -0.30,
    }

    records: list[dict[str, Any]] = []
    prev_alpha = rng.normal(0.0, 1.0, size=n_assets)

    for t_idx, dt in enumerate(dates):
        # Persistent cross-sectional alpha signal + noise
        alpha_signal = 0.55 * prev_alpha + np.sqrt(1.0 - 0.55**2) * rng.normal(
            0.0, 1.0, size=n_assets
        )
        prev_alpha = alpha_signal

        beta_exp = rng.normal(1.0, 0.25, size=n_assets)
        value_exp = rng.normal(0.0, 1.0, size=n_assets)
        mom_exp = rng.normal(0.0, 1.0, size=n_assets)
        vol_exp = np.abs(rng.normal(0.25, 0.08, size=n_assets))

        log_mcap = base_log_mcap + rng.normal(0.0, 0.08, size=n_assets)
        mcap = np.exp(log_mcap)
        log_mcap_z = (log_mcap - float(np.mean(log_mcap))) / max(float(np.std(log_mcap)), _EPS)
        ind_bias = np.array([ind_bias_map[ind] for ind in industries], dtype=np.float64)

        # Raw observed factor is contaminated by size + industry tilt + occasional outliers
        raw_factor = (
            alpha_signal
            + 0.40 * log_mcap_z
            + 0.50 * ind_bias
            + rng.normal(0.0, 0.35, size=n_assets)
        )

        # Realized forward return driven by true alpha + style premia + idiosyncratic noise
        mkt_shock = float(rng.normal(0.004, 0.025))
        fwd_ret = (
            mkt_shock
            + 0.014 * alpha_signal
            + 0.005 * value_exp
            + 0.004 * mom_exp
            - 0.003 * log_mcap_z
            - 0.006 * (vol_exp - 0.25)
            + rng.normal(0.0, 0.032, size=n_assets)
        )
        fwd_ret = np.clip(fwd_ret, -0.35, 0.45)

        for i in range(n_assets):
            f_val: float | None = float(raw_factor[i])
            if include_outliers:
                # Deterministic sparse outliers & missing entries for purification showcase
                if (t_idx + i) % 37 == 0:
                    f_val = float(raw_factor[i] + 18.0)
                elif (t_idx * 3 + i) % 53 == 0:
                    f_val = float(raw_factor[i] - 15.0)
                elif (t_idx * 5 + i) % 71 == 0:
                    f_val = None
            records.append(
                {
                    "date": dt,
                    "asset": assets[i],
                    "industry": industries[i],
                    "market_cap": round(float(mcap[i]), 2),
                    "beta": round(float(beta_exp[i]), 6),
                    "value": round(float(value_exp[i]), 6),
                    "momentum": round(float(mom_exp[i]), 6),
                    "volatility": round(float(vol_exp[i]), 6),
                    "factor": round(f_val, 6) if f_val is not None else None,
                    "fwd_return": round(float(fwd_ret[i]), 6),
                }
            )
    return records


def _pearson_corr(x: np.ndarray, y: np.ndarray) -> float | None:
    if len(x) < 2:
        return None
    sx = float(np.std(x))
    sy = float(np.std(y))
    if sx <= _EPS or sy <= _EPS:
        return 0.0
    return float(np.corrcoef(x, y)[0, 1])


def _average_ranks(arr: np.ndarray) -> np.ndarray:
    """Average tie ranks (1..n) in pure NumPy."""
    n = len(arr)
    if n == 0:
        return np.empty(0, dtype=np.float64)
    order = np.argsort(arr, kind="mergesort")
    sorted_vals = arr[order]
    ranks = np.empty(n, dtype=np.float64)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and sorted_vals[j + 1] == sorted_vals[i]:
            j += 1
        avg_r = 0.5 * (i + j) + 1.0
        ranks[order[i : j + 1]] = avg_r
        i = j + 1
    return ranks


def _spearman_corr(x: np.ndarray, y: np.ndarray) -> float | None:
    if len(x) < 2:
        return None
    return _pearson_corr(_average_ranks(x), _average_ranks(y))


def _summarize_return_stream(
    gross_returns: list[float],
    net_returns: list[float],
    turnovers: list[float],
    fee_costs: list[float],
    *,
    periods_per_year: int,
) -> dict[str, Any]:
    """Compute cumulative, annualized, Sharpe, max drawdown, turnover & fee drag metrics."""
    n = len(net_returns)
    if n == 0:
        return {
            "periods": 0,
            "cumulative_gross_return": 0.0,
            "cumulative_net_return": 0.0,
            "annualized_net_return": 0.0,
            "annualized_volatility": 0.0,
            "sharpe_ratio": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "avg_one_way_turnover": 0.0,
            "total_fee_drag": 0.0,
            "final_nav": 1.0,
            "final_gross_nav": 1.0,
        }
    nav_gross = 1.0
    nav_net = 1.0
    peak_net = 1.0
    max_dd = 0.0
    for gr, nr in zip(gross_returns, net_returns, strict=False):
        nav_gross *= max(1.0 + gr, 1e-6)
        nav_net *= max(1.0 + nr, 1e-6)
        peak_net = max(peak_net, nav_net)
        dd = (nav_net / peak_net) - 1.0 if peak_net > _EPS else 0.0
        max_dd = min(max_dd, dd)

    arr_net = np.array(net_returns, dtype=np.float64)
    mean_net = float(np.mean(arr_net))
    std_net = float(np.std(arr_net, ddof=1)) if n > 1 else 0.0
    ann_ret = float(nav_net ** (periods_per_year / float(n)) - 1.0) if nav_net > 0.0 else -1.0
    ann_vol = std_net * math.sqrt(float(periods_per_year))
    sharpe = (mean_net / std_net) * math.sqrt(float(periods_per_year)) if std_net > _EPS else 0.0
    win_rate = float(np.mean(arr_net > 0.0))
    avg_turnover = float(np.mean(turnovers)) if turnovers else 0.0
    total_fee_drag = float(sum(fee_costs))

    return {
        "periods": n,
        "cumulative_gross_return": round(nav_gross - 1.0, 6),
        "cumulative_net_return": round(nav_net - 1.0, 6),
        "annualized_net_return": round(ann_ret, 6),
        "annualized_volatility": round(ann_vol, 6),
        "sharpe_ratio": round(sharpe, 4),
        "max_drawdown": round(max_dd, 6),
        "win_rate": round(win_rate, 4),
        "avg_one_way_turnover": round(avg_turnover, 6),
        "total_fee_drag": round(total_fee_drag, 6),
        "final_nav": round(nav_net, 6),
        "final_gross_nav": round(nav_gross, 6),
    }


def run_whitebox_quantile_backtest(
    records: list[dict[str, Any]],
    *,
    n_quantiles: int = 5,
    fee_bps: float = 15.0,
    slippage_bps: float = 5.0,
    rebalance_every: int = 1,
    side_modes: tuple[str, ...] = ("long", "short", "long_short"),
    factor_col: str = "factor",
    return_col: str = "fwd_return",
    date_col: str = "date",
    asset_col: str = "asset",
    industry_col: str = "industry",
    periods_per_year: int = 12,
    mode: str = "custom",
) -> dict[str, Any]:
    """Run Polars quantile backtest with dynamic intra-period weight drift & white-box snapshots."""
    t0 = time.perf_counter()
    if not isinstance(records, list) or len(records) == 0:
        raise ValueError("records 不能为空")
    if n_quantiles < 2 or n_quantiles > 10:
        raise ValueError("n_quantiles 必须在 2 到 10 之间")
    if fee_bps < 0.0 or slippage_bps < 0.0:
        raise ValueError("fee_bps 与 slippage_bps 不能为负")
    if rebalance_every < 1:
        raise ValueError("rebalance_every 必须 >= 1")
    invalid_sides = [s for s in side_modes if s not in _VALID_SIDES]
    if invalid_sides:
        raise ValueError(f"不支持的 side_modes: {', '.join(invalid_sides)}")

    df = pl.DataFrame(records, infer_schema_length=max(len(records), 100))
    for req in (date_col, asset_col, factor_col, return_col):
        if req not in df.columns:
            raise ValueError(f"输入面板缺少必要字段: {req}")

    has_industry = industry_col in df.columns
    select_exprs: list[pl.Expr] = [
        pl.col(date_col).cast(pl.Utf8).alias("__date__"),
        pl.col(asset_col).cast(pl.Utf8).alias("__asset__"),
        pl.col(factor_col).cast(pl.Float64, strict=False).alias("__factor__"),
        pl.col(return_col).cast(pl.Float64, strict=False).alias("__fwd_return__"),
    ]
    if has_industry:
        select_exprs.append(pl.col(industry_col).cast(pl.Utf8, strict=False).alias("__industry__"))
    else:
        select_exprs.append(pl.lit(None, dtype=pl.Utf8).alias("__industry__"))

    clean_df = (
        df.select(select_exprs)
        .filter(pl.col("__factor__").is_finite() & pl.col("__fwd_return__").is_finite())
        .sort(["__date__", "__factor__", "__asset__"])
    )

    if clean_df.height == 0:
        raise ValueError("过滤缺失值后没有有效的 (factor, fwd_return) 样本")

    # Vectorized Polars cross-sectional deterministic quantile assignment (strictly per-date T-1)
    q_df = (
        clean_df.with_columns(
            pl.col("__factor__").rank(method="ordinal").over("__date__").alias("__ord_rank__"),
            pl.len().over("__date__").alias("__cs_n__"),
        )
        .filter(pl.col("__cs_n__") >= n_quantiles)
        .with_columns(
            ((pl.col("__ord_rank__") - 1) * n_quantiles // pl.col("__cs_n__") + 1)
            .clip(1, n_quantiles)
            .cast(pl.Int64)
            .alias("__quantile__")
        )
        .sort(["__date__", "__quantile__", "__asset__"])
    )

    if q_df.height == 0:
        raise ValueError(f"没有任何截面日期包含至少 {n_quantiles} 个有效标的")

    cost_rate = (fee_bps + slippage_bps) / 10_000.0
    q_labels = [f"Q{q}" for q in range(1, n_quantiles + 1)]
    prev_drifted: dict[str, dict[str, float]] = {ql: {} for ql in q_labels}
    q_gross_hist: dict[str, list[float]] = {ql: [] for ql in q_labels}
    q_net_hist: dict[str, list[float]] = {ql: [] for ql in q_labels}
    q_turnover_hist: dict[str, list[float]] = {ql: [] for ql in q_labels}
    q_fee_hist: dict[str, list[float]] = {ql: [] for ql in q_labels}
    q_nav: dict[str, float] = {ql: 1.0 for ql in q_labels}

    side_gross_hist: dict[str, list[float]] = {s: [] for s in side_modes}
    side_net_hist: dict[str, list[float]] = {s: [] for s in side_modes}
    side_turnover_hist: dict[str, list[float]] = {s: [] for s in side_modes}
    side_fee_hist: dict[str, list[float]] = {s: [] for s in side_modes}
    side_nav: dict[str, float] = {s: 1.0 for s in side_modes}
    ls_gross_nav = 1.0

    ic_series: list[dict[str, Any]] = []
    nav_series: list[dict[str, Any]] = []
    whitebox_snapshots: dict[str, dict[str, dict[str, Any]]] = {}

    date_parts = q_df.partition_by("__date__", maintain_order=True)
    dates_list: list[str] = []

    for t_idx, sub in enumerate(date_parts):
        dt = str(sub.get_column("__date__")[0])
        dates_list.append(dt)
        is_rebalance = (t_idx % rebalance_every) == 0

        # Cross-sectional IC & RankIC for date `dt`
        f_arr = sub.get_column("__factor__").to_numpy()
        r_arr = sub.get_column("__fwd_return__").to_numpy()
        p_ic = _pearson_corr(f_arr, r_arr)
        s_ic = _spearman_corr(f_arr, r_arr)
        ic_series.append(
            {
                "date": dt,
                "n_assets": int(sub.height),
                "pearson_ic": round(p_ic, 6) if p_ic is not None else None,
                "rank_ic": round(s_ic, 6) if s_ic is not None else None,
            }
        )

        # Lookup asset return, factor, industry on date `dt`
        asset_info: dict[str, tuple[float, float, str | None]] = {}
        q_members: dict[str, list[str]] = {ql: [] for ql in q_labels}
        for row in sub.iter_rows(named=True):
            a_id = str(row["__asset__"])
            f_val = float(row["__factor__"])
            r_val = float(row["__fwd_return__"])
            ind_val = str(row["__industry__"]) if row["__industry__"] is not None else None
            q_num = int(row["__quantile__"])
            asset_info[a_id] = (r_val, f_val, ind_val)
            q_members[f"Q{q_num}"].append(a_id)

        date_snaps: dict[str, dict[str, Any]] = {}

        for ql in q_labels:
            prev_w = prev_drifted[ql]
            if is_rebalance or not prev_w:
                members = q_members[ql]
                n_mem = len(members)
                target_w = {a: 1.0 / float(n_mem) for a in members} if n_mem > 0 else {}
            else:
                # Dynamic intra-period drift: carry forward prior drifted weights without rebalancing
                surviving = {a: w for a, w in prev_w.items() if a in asset_info and w > _EPS}
                if surviving:
                    total_surv = sum(surviving.values())
                    if abs(total_surv - 1.0) > 1e-12:
                        target_w = {a: w / total_surv for a, w in surviving.items()}
                    else:
                        target_w = dict(surviving)
                else:
                    members = q_members[ql]
                    n_mem = len(members)
                    target_w = {a: 1.0 / float(n_mem) for a in members} if n_mem > 0 else {}

            all_assets = sorted(set(prev_w.keys()) | set(target_w.keys()))
            two_way_turnover = sum(
                abs(target_w.get(a, 0.0) - prev_w.get(a, 0.0)) for a in all_assets
            )
            # Initial entry from 100% cash trades 1.0 notional (= 1.0 one-way); subsequent full swap trades 2.0 (= 1.0 one-way)
            one_way_turnover = two_way_turnover if not prev_w else 0.5 * two_way_turnover
            fee_cost = two_way_turnover * cost_rate

            # Realize period returns & dynamic drifted end weights
            raw_end_weights: dict[str, float] = {}
            gross_ret = 0.0
            for a, w_start in target_w.items():
                r_a = asset_info[a][0]
                gross_ret += w_start * r_a
                raw_end_weights[a] = w_start * (1.0 + r_a)

            total_end = sum(raw_end_weights.values())
            new_drifted: dict[str, float] = {}
            if total_end > _EPS:
                for a, rw in raw_end_weights.items():
                    new_drifted[a] = rw / total_end
            else:
                new_drifted = dict(target_w)

            constituents: list[dict[str, Any]] = []
            for a in sorted(target_w.keys()):
                w_start = target_w[a]
                w_end = new_drifted[a]
                r_a, f_a, ind_a = asset_info[a]
                contrib = w_start * r_a
                delta = w_start - prev_w.get(a, 0.0)
                constituents.append(
                    {
                        "asset": a,
                        "industry": ind_a,
                        "factor": round(f_a, 6),
                        "weight_start": round(w_start, 8),
                        "weight_end_drifted": round(w_end, 8),
                        "asset_return": round(r_a, 8),
                        "return_contribution": round(contrib, 10),
                        "turnover_delta": round(delta, 8),
                    }
                )
            constituents.sort(key=lambda c: abs(c["return_contribution"]), reverse=True)

            exited_assets: list[dict[str, Any]] = [
                {
                    "asset": a,
                    "prev_weight_drifted": round(prev_w[a], 8),
                    "turnover_delta": round(-prev_w[a], 8),
                }
                for a in sorted(prev_w.keys())
                if a not in target_w and prev_w[a] > _EPS
            ]

            net_ret = gross_ret - fee_cost
            q_gross_hist[ql].append(gross_ret)
            q_net_hist[ql].append(net_ret)
            q_turnover_hist[ql].append(one_way_turnover)
            q_fee_hist[ql].append(fee_cost)
            q_nav[ql] *= max(1.0 + net_ret, 1e-6)
            prev_drifted[ql] = new_drifted

            sum_contrib = sum(c["return_contribution"] for c in constituents)
            date_snaps[ql] = {
                "date": dt,
                "quantile": ql,
                "is_rebalance_date": is_rebalance,
                "constituent_count": len(constituents),
                "gross_return": round(gross_ret, 10),
                "fee_cost": round(fee_cost, 10),
                "net_return": round(net_ret, 10),
                "one_way_turnover": round(one_way_turnover, 8),
                "two_way_turnover": round(two_way_turnover, 8),
                "sum_weight_start": round(sum(c["weight_start"] for c in constituents), 8),
                "sum_weight_end_drifted": round(
                    sum(c["weight_end_drifted"] for c in constituents), 8
                ),
                "sum_return_contribution": round(sum_contrib, 10),
                "constituents": constituents,
                "exited_assets": exited_assets,
            }

        # Side views: long (top quantile Qn), short (-Q1), long_short (Qn - Q1)
        top_q = q_labels[-1]
        bot_q = q_labels[0]
        top_snap = date_snaps[top_q]
        bot_snap = date_snaps[bot_q]

        if "long" in side_modes:
            gr = float(top_snap["gross_return"])
            fc = float(top_snap["fee_cost"])
            nr = float(top_snap["net_return"])
            to = float(top_snap["one_way_turnover"])
            side_gross_hist["long"].append(gr)
            side_net_hist["long"].append(nr)
            side_turnover_hist["long"].append(to)
            side_fee_hist["long"].append(fc)
            side_nav["long"] *= max(1.0 + nr, 1e-6)
            date_snaps["long"] = {**top_snap, "quantile": "long", "source_quantile": top_q}

        if "short" in side_modes:
            gr = -float(bot_snap["gross_return"])
            fc = float(bot_snap["fee_cost"])
            nr = gr - fc
            to = float(bot_snap["one_way_turnover"])
            side_gross_hist["short"].append(gr)
            side_net_hist["short"].append(nr)
            side_turnover_hist["short"].append(to)
            side_fee_hist["short"].append(fc)
            side_nav["short"] *= max(1.0 + nr, 1e-6)
            short_constituents = [
                {
                    **c,
                    "weight_start": round(-float(c["weight_start"]), 8),
                    "weight_end_drifted": round(-float(c["weight_end_drifted"]), 8),
                    "return_contribution": round(-float(c["return_contribution"]), 10),
                    "turnover_delta": round(-float(c["turnover_delta"]), 8),
                }
                for c in bot_snap["constituents"]
            ]
            date_snaps["short"] = {
                "date": dt,
                "quantile": "short",
                "source_quantile": bot_q,
                "is_rebalance_date": is_rebalance,
                "constituent_count": len(short_constituents),
                "gross_return": round(gr, 10),
                "fee_cost": round(fc, 10),
                "net_return": round(nr, 10),
                "one_way_turnover": round(to, 8),
                "two_way_turnover": bot_snap["two_way_turnover"],
                "sum_weight_start": round(sum(c["weight_start"] for c in short_constituents), 8),
                "sum_weight_end_drifted": round(
                    sum(c["weight_end_drifted"] for c in short_constituents), 8
                ),
                "sum_return_contribution": round(
                    sum(c["return_contribution"] for c in short_constituents), 10
                ),
                "constituents": short_constituents,
                "exited_assets": bot_snap["exited_assets"],
            }

        if "long_short" in side_modes:
            gr = float(top_snap["gross_return"]) - float(bot_snap["gross_return"])
            fc = float(top_snap["fee_cost"]) + float(bot_snap["fee_cost"])
            nr = gr - fc
            to = 0.5 * (float(top_snap["one_way_turnover"]) + float(bot_snap["one_way_turnover"]))
            side_gross_hist["long_short"].append(gr)
            side_net_hist["long_short"].append(nr)
            side_turnover_hist["long_short"].append(to)
            side_fee_hist["long_short"].append(fc)
            side_nav["long_short"] *= max(1.0 + nr, 1e-6)
            ls_gross_nav *= max(1.0 + gr, 1e-6)
            ls_constituents = list(top_snap["constituents"]) + [
                {
                    **c,
                    "weight_start": round(-float(c["weight_start"]), 8),
                    "weight_end_drifted": round(-float(c["weight_end_drifted"]), 8),
                    "return_contribution": round(-float(c["return_contribution"]), 10),
                    "turnover_delta": round(-float(c["turnover_delta"]), 8),
                }
                for c in bot_snap["constituents"]
            ]
            ls_constituents.sort(key=lambda c: abs(c["return_contribution"]), reverse=True)
            date_snaps["long_short"] = {
                "date": dt,
                "quantile": "long_short",
                "long_leg": top_q,
                "short_leg": bot_q,
                "is_rebalance_date": is_rebalance,
                "constituent_count": len(ls_constituents),
                "gross_return": round(gr, 10),
                "fee_cost": round(fc, 10),
                "net_return": round(nr, 10),
                "one_way_turnover": round(to, 8),
                "two_way_turnover": round(
                    float(top_snap["two_way_turnover"]) + float(bot_snap["two_way_turnover"]), 8
                ),
                "sum_weight_start": round(sum(c["weight_start"] for c in ls_constituents), 8),
                "sum_weight_end_drifted": round(
                    sum(c["weight_end_drifted"] for c in ls_constituents), 8
                ),
                "sum_return_contribution": round(
                    sum(c["return_contribution"] for c in ls_constituents), 10
                ),
                "constituents": ls_constituents,
                "exited_assets": [],
            }

        whitebox_snapshots[dt] = date_snaps

        nav_point: dict[str, Any] = {"date": dt}
        for ql in q_labels:
            nav_point[ql] = round(q_nav[ql], 6)
        for s in side_modes:
            nav_point[s] = round(side_nav[s], 6)
        if "long_short" in side_modes:
            nav_point["long_short_gross"] = round(ls_gross_nav, 6)
        nav_point["pearson_ic"] = ic_series[-1]["pearson_ic"]
        nav_point["rank_ic"] = ic_series[-1]["rank_ic"]
        nav_series.append(nav_point)

    # Aggregate IC statistics
    p_ics = np.array(
        [row["pearson_ic"] for row in ic_series if row["pearson_ic"] is not None], dtype=np.float64
    )
    r_ics = np.array(
        [row["rank_ic"] for row in ic_series if row["rank_ic"] is not None], dtype=np.float64
    )
    ic_mean = float(np.mean(p_ics)) if len(p_ics) > 0 else 0.0
    ic_std = float(np.std(p_ics, ddof=1)) if len(p_ics) > 1 else 0.0
    ic_ir = (ic_mean / ic_std) if ic_std > _EPS else 0.0
    ic_win_rate = float(np.mean(p_ics > 0.0)) if len(p_ics) > 0 else 0.0

    rank_ic_mean = float(np.mean(r_ics)) if len(r_ics) > 0 else 0.0
    rank_ic_std = float(np.std(r_ics, ddof=1)) if len(r_ics) > 1 else 0.0
    rank_ic_ir = (rank_ic_mean / rank_ic_std) if rank_ic_std > _EPS else 0.0
    rank_ic_win_rate = float(np.mean(r_ics > 0.0)) if len(r_ics) > 0 else 0.0

    # Quantile summaries & monotonicity (Spearman correlation between quantile rank and mean gross return)
    quantile_metrics: dict[str, dict[str, Any]] = {}
    q_mean_rets: list[float] = []
    for ql in q_labels:
        quantile_metrics[ql] = _summarize_return_stream(
            q_gross_hist[ql],
            q_net_hist[ql],
            q_turnover_hist[ql],
            q_fee_hist[ql],
            periods_per_year=periods_per_year,
        )
        q_mean_rets.append(float(np.mean(q_gross_hist[ql])) if q_gross_hist[ql] else 0.0)

    mono_val = _spearman_corr(
        np.arange(1, n_quantiles + 1, dtype=np.float64),
        np.array(q_mean_rets, dtype=np.float64),
    )
    monotonicity = round(mono_val if mono_val is not None else 0.0, 4)

    side_metrics: dict[str, dict[str, Any]] = {}
    for s in side_modes:
        side_metrics[s] = _summarize_return_stream(
            side_gross_hist[s],
            side_net_hist[s],
            side_turnover_hist[s],
            side_fee_hist[s],
            periods_per_year=periods_per_year,
        )

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    logger.debug(
        "alphapurify_whitebox_backtest dates=%d quantiles=%d rebalance_every=%d rank_ic=%.4f elapsed_ms=%.3f",
        len(dates_list),
        n_quantiles,
        rebalance_every,
        rank_ic_mean,
        elapsed_ms,
    )

    return {
        "engine": "polars",
        "polars_version": pl.__version__,
        "mode": mode,
        "config": {
            "n_quantiles": n_quantiles,
            "fee_bps": fee_bps,
            "slippage_bps": slippage_bps,
            "rebalance_every": rebalance_every,
            "side_modes": list(side_modes),
            "periods_per_year": periods_per_year,
        },
        "dates": dates_list,
        "quantile_labels": q_labels,
        "ic_summary": {
            "ic_mean": round(ic_mean, 6),
            "ic_std": round(ic_std, 6),
            "ic_ir": round(ic_ir, 4),
            "ic_win_rate": round(ic_win_rate, 4),
            "rank_ic_mean": round(rank_ic_mean, 6),
            "rank_ic_std": round(rank_ic_std, 6),
            "rank_ic_ir": round(rank_ic_ir, 4),
            "rank_ic_win_rate": round(rank_ic_win_rate, 4),
            "monotonicity": monotonicity,
        },
        "ic_series": ic_series,
        "quantile_metrics": quantile_metrics,
        "side_metrics": side_metrics,
        "nav_series": nav_series,
        "whitebox_snapshots": whitebox_snapshots,
        "elapsed_ms": elapsed_ms,
    }


def inspect_whitebox_snapshot(
    backtest_result: dict[str, Any],
    *,
    date: str,
    quantile: str,
) -> dict[str, Any]:
    """Retrieve a single `(date, quantile_or_side)` white-box constituent snapshot."""
    snapshots = backtest_result.get("whitebox_snapshots")
    if not isinstance(snapshots, dict) or date not in snapshots:
        raise KeyError(f"未找到日期 {date} 的白盒持仓快照")
    date_map = snapshots[date]
    if not isinstance(date_map, dict) or quantile not in date_map:
        raise KeyError(f"日期 {date} 未找到分位/方向 {quantile} 的白盒快照")
    return date_map[quantile]
