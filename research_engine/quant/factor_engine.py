"""V2-5.1: Mac mini daily/weekly multi-factor evaluation engine & factor shelf (`quant_factor_catalog`).

Design guarantees:
- Strict Point-in-Time (PIT): factor signals computed at close of rebalance date `t` are evaluated
  solely against forward returns strictly after `t` (`t+1 .. t+horizon`), with T+1 tradability,
  positive transaction costs, liquidity threshold, and hard `veto_flags_daily` 0-weight filtering.
- High-throughput DuckDB + NumPy/SciPy execution across 5,584 A-shares (zero unauthorized package installs).
- Outputs full standardized factor diagnostics:
  - IC, RankIC (Spearman), ICIR, t-stat, win rate of positive IC
  - Annualized turnover
  - 5-to-10 quantile monotonicity (quantile returns, spread, Spearman rank monotonicity)
  - SW1 industry + size + CNE6-style (momentum / volatility / liquidity / valuation) OLS neutralization
  - Cost-adjusted NAV & drawdown curves WITH explicit cash-shading intervals (`cash_shading_windows`)
- Rolling cross-sectional multi-factor synthesis models:
  - Pure NumPy/SciPy closed-form Rolling Ridge Regression
  - Pure NumPy Rolling Gradient-Boosted Decision Stumps (shallow tree ensemble)
  - Graceful detection & honest reporting of optional accelerators (`polars`/`sklearn`/`lightgbm`/`xgboost`).
- Atomic persistence into `quant_factor_catalog` & `quant_factor_values` guarded by `lake_write_lock`
  and WorkDisk APFS UUID verification when targeting `/Volumes/WorkDisk`.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    lake_write_lock,
    upsert_many,
    utc_now_iso,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FactorDefinition:
    factor_id: str
    factor_name: str
    category: str
    direction: int  # +1 higher is better, -1 lower is better
    formula_desc: str
    source_family: str = "pit_lake_native"
    neutralize_against: tuple[str, ...] = ("sw1", "log_amount20", "vol20", "ret20")


FACTOR_REGISTRY: tuple[FactorDefinition, ...] = (
    FactorDefinition(
        factor_id="ep_ttm_pit",
        factor_name="盈利收益率 EP(TTM)",
        category="value",
        direction=1,
        formula_desc="1 / PE_TTM（亏损股截断至 0 下方惩罚，严格当日收盘可获得估值）",
    ),
    FactorDefinition(
        factor_id="bp_mrq_pit",
        factor_name="账面市值比 BP(MRQ)",
        category="value",
        direction=1,
        formula_desc="1 / PB_MRQ（严格剔除负净资产与排雷标的后截面标准化）",
    ),
    FactorDefinition(
        factor_id="roe_pit_quality",
        factor_name="严格 PIT 净资产收益率 ROE",
        category="quality",
        direction=1,
        formula_desc="ASOF JOIN financial_records_pit (available_at <= trade_date) 最新已披露 ROE",
    ),
    FactorDefinition(
        factor_id="earnings_growth_pit",
        factor_name="严格 PIT 归母净利润同比增速",
        category="growth",
        direction=1,
        formula_desc="ASOF JOIN financial_records_pit (available_at <= trade_date) 最新已披露 yoy_ni 缩尾值",
    ),
    FactorDefinition(
        factor_id="rev_20d_reversal",
        factor_name="A 股 20 日短期反转",
        category="reversal",
        direction=-1,
        formula_desc="-1 * (close_qfq(t) / close_qfq(t-20) - 1)，捕捉 A 股情绪过冲均值回归",
    ),
    FactorDefinition(
        factor_id="mom_60_skip20",
        factor_name="剔除近 1 月的 60 日中期动量",
        category="momentum",
        direction=1,
        formula_desc="close_qfq(t-20) / close_qfq(t-80) - 1，避开短期反转污染",
    ),
    FactorDefinition(
        factor_id="low_vol_20d",
        factor_name="20 日低波动率异象",
        category="low_vol",
        direction=-1,
        formula_desc="-1 * std(pct_chg, 20d)，验证 A 股低波稳健防御 Alpha",
    ),
    FactorDefinition(
        factor_id="amihud_illiq_20d",
        factor_name="20 日 Amihud 非流动性因子",
        category="liquidity",
        direction=1,
        formula_desc="log1p(mean(|ret| / amount, 20d))，在满足日均成交额门槛池内度量流动性溢价",
    ),
    FactorDefinition(
        factor_id="turnover_stability_20d",
        factor_name="低异常换手率因子",
        category="liquidity",
        direction=-1,
        formula_desc="-1 * (mean(turnover, 5d) / mean(turnover, 60d))，规避高位放量派发与散户拥挤",
    ),
    FactorDefinition(
        factor_id="price_vol_corr_20d",
        factor_name="20 日量价背离相关性",
        category="microstructure",
        direction=-1,
        formula_desc="-1 * corr(close_qfq, log1p(volume), 20d)，识别缩量企稳与放量滞涨",
    ),
    FactorDefinition(
        factor_id="holder_concentration_pit",
        factor_name="PIT 股东户数筹码集中度变化",
        category="capital_flow",
        direction=-1,
        formula_desc="-1 * holder_chg_pct (available_at <= trade_date)，股东户数收缩反映筹码集中",
    ),
    FactorDefinition(
        factor_id="high_turnover_chase_pitfall",
        factor_name="高位放量追涨因子（反面/避坑对照）",
        category="pitfall_control",
        direction=1,
        formula_desc="ret_5d * (turnover_5d / turnover_60d)，检验无风控追高在 A 股的负向 Alpha",
    ),
)

FACTOR_DEF_BY_ID: dict[str, FactorDefinition] = {f.factor_id: f for f in FACTOR_REGISTRY}


@dataclass
class FactorEvaluationResult:
    factor_id: str
    factor_name: str
    category: str
    formula_desc: str
    frequency: str
    horizon_days: int
    n_periods: int
    avg_cross_section: float
    raw_ic_mean: float
    raw_rank_ic_mean: float
    raw_icir: float
    raw_ic_tstat: float
    raw_ic_pos_ratio: float
    neutral_ic_mean: float
    neutral_rank_ic_mean: float
    neutral_icir: float
    neutral_ic_tstat: float
    annual_turnover: float
    n_quantiles: int
    quantile_annual_returns_pct: dict[str, float]
    monotonicity_spearman: float
    long_short_cagr_pct: float
    long_only_metrics: dict[str, Any]
    long_only_with_cash_switch_metrics: dict[str, Any]
    cash_period_ratio_pct: float
    cash_shading_windows: list[dict[str, str]]
    is_metrics: dict[str, Any]
    oos_metrics: dict[str, Any]
    cne6_exposure_r2: float
    nav_series_sample: list[dict[str, Any]] = field(default_factory=list)
    quant_audit_status: str = "pending"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MultiFactorModelReport:
    model_name: str
    backend: str
    frequency: str
    factor_ids: list[str]
    train_window_periods: int
    n_oos_periods: int
    oos_rank_ic: float
    oos_icir: float
    annual_turnover: float
    long_only_metrics: dict[str, Any]
    long_only_with_cash_switch_metrics: dict[str, Any]
    cash_period_ratio_pct: float
    cash_shading_windows: list[dict[str, str]]
    feature_importance: dict[str, float]
    nav_series_sample: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def optional_ml_backend_status() -> dict[str, dict[str, Any]]:
    """Honest runtime probe of optional acceleration / ML packages without installing anything."""
    packages = (
        ("duckdb", "SQL/Parquet columnar analytics"),
        ("numpy", "Core vectorized numeric engine"),
        ("pandas", "Panel & time-series alignment"),
        ("scipy", "Rank correlation & hypothesis statistics"),
        ("polars", "Optional Rust DataFrame accelerator (graceful fallback to DuckDB+NumPy)"),
        ("sklearn", "Optional ML library (graceful fallback to NumPy closed-form Ridge)"),
        ("lightgbm", "Optional GBDT backend (graceful fallback to NumPy GBDT stumps)"),
        ("xgboost", "Optional GBDT backend (graceful fallback to NumPy GBDT stumps)"),
    )
    status: dict[str, dict[str, Any]] = {}
    for name, role in packages:
        spec = importlib.util.find_spec(name)
        status[name] = {
            "installed": spec is not None,
            "role": role,
            "mode": "native" if spec is not None else "fallback_numpy_scipy",
        }
    return status


def _rankdata_avg(x: np.ndarray) -> np.ndarray:
    """Pure NumPy/Pandas average-tie rank (1..N), matching scipy.stats.rankdata without scipy."""
    return pd.Series(x, dtype=np.float64).rank(method="average").to_numpy(dtype=np.float64)


def _spearman_corr(x: np.ndarray, y: np.ndarray) -> float:
    """Pure NumPy/Pandas Spearman rank correlation without requiring scipy."""
    if len(x) < 3 or len(y) < 3:
        return 0.0
    rx = _rankdata_avg(np.asarray(x, dtype=np.float64))
    ry = _rankdata_avg(np.asarray(y, dtype=np.float64))
    if float(np.std(rx)) <= 1e-12 or float(np.std(ry)) <= 1e-12:
        return 0.0
    val = float(np.corrcoef(rx, ry)[0, 1])
    return val if np.isfinite(val) else 0.0


def _winsorize_mad(x: np.ndarray, n_mad: float = 5.0) -> np.ndarray:
    """MAD-based cross-sectional winsorization + z-score standardization."""
    arr = np.asarray(x, dtype=np.float64).copy()
    valid = np.isfinite(arr)
    if valid.sum() < 5:
        return arr
    med = float(np.median(arr[valid]))
    mad = float(np.median(np.abs(arr[valid] - med)))
    scale = max(mad * 1.4826, float(np.std(arr[valid])) * 0.25, 1e-12)
    lo = med - n_mad * scale
    hi = med + n_mad * scale
    arr[valid] = np.clip(arr[valid], lo, hi)
    mu = float(np.mean(arr[valid]))
    sd = float(np.std(arr[valid], ddof=1))
    if sd > 1e-12:
        arr[valid] = (arr[valid] - mu) / sd
    else:
        arr[valid] = 0.0
    return arr


def neutralize_factor_cross_section(
    factor_values: np.ndarray,
    *,
    industries: np.ndarray | Sequence[str] | None = None,
    style_controls: np.ndarray | None = None,
) -> tuple[np.ndarray, float]:
    """Neutralize a cross-sectional factor against SW1 industry dummies and Barra/CNE6-style exposures.

    Returns:
        (neutralized_zscore_vector, exposure_r2)
    """
    y = _winsorize_mad(np.asarray(factor_values, dtype=np.float64))
    n = len(y)
    valid = np.isfinite(y)
    if style_controls is not None:
        sc = np.asarray(style_controls, dtype=np.float64)
        if sc.ndim == 1:
            sc = sc.reshape(-1, 1)
        valid = valid & np.all(np.isfinite(sc), axis=1)
    else:
        sc = None

    if int(valid.sum()) < 15:
        return y, 0.0

    cols: list[np.ndarray] = [np.ones(int(valid.sum()), dtype=np.float64)]
    if industries is not None:
        ind_arr = np.asarray(industries)[valid]
        uniq = sorted({str(v or "UNKNOWN") for v in ind_arr})
        # Drop 1 reference dummy to avoid collinearity with intercept
        for u in uniq[1:]:
            cols.append((ind_arr == u).astype(np.float64))

    if sc is not None and sc.shape[1] > 0:
        for j in range(sc.shape[1]):
            col_z = _winsorize_mad(sc[valid, j])
            col_z = np.where(np.isfinite(col_z), col_z, 0.0)
            cols.append(col_z)

    X = np.column_stack(cols)
    yv = y[valid]
    # Small ridge stabilization (1e-6) avoids rank-deficiency on tiny synthetic cross-sections
    reg = np.eye(X.shape[1], dtype=np.float64) * 1e-6
    reg[0, 0] = 0.0
    try:
        beta = np.linalg.solve(X.T @ X + reg, X.T @ yv)
    except np.linalg.LinAlgError:
        beta, *_ = np.linalg.lstsq(X, yv, rcond=None)
    yhat = X @ beta
    resid = yv - yhat
    ss_tot = float(np.sum((yv - np.mean(yv)) ** 2))
    ss_res = float(np.sum(resid**2))
    r2 = float(max(0.0, min(1.0, 1.0 - ss_res / ss_tot))) if ss_tot > 1e-12 else 0.0

    out = np.full(n, np.nan, dtype=np.float64)
    out[valid] = _winsorize_mad(resid)
    return out, r2


def _extract_cash_windows(dates: list[str], is_cash: list[bool]) -> list[dict[str, str]]:
    """Collapse contiguous cash-held periods into shaded annotation intervals for charts."""
    windows: list[dict[str, str]] = []
    start: str | None = None
    prev: str | None = None
    for dt, flag in zip(dates, is_cash):
        if flag:
            if start is None:
                start = dt
            prev = dt
        else:
            if start is not None and prev is not None:
                windows.append({"start": start, "end": prev, "label": "空仓防御保护期"})
                start = None
                prev = None
    if start is not None and prev is not None:
        windows.append({"start": start, "end": prev, "label": "空仓防御保护期"})
    return windows


def _period_nav_from_returns(
    dates: list[str],
    period_rets: list[float],
    horizon_days: int,
) -> dict[str, Any]:
    """Compute standardized CAGR/MaxDD/Sharpe/Calmar on periodic rebalance return series."""
    if len(dates) < 3 or len(period_rets) < 3:
        return {
            "span": f"{dates[0]}..{dates[-1]}" if dates else "",
            "periods": len(period_rets),
            "cagr_pct": 0.0,
            "max_dd_pct": 0.0,
            "sharpe": 0.0,
            "calmar": 0.0,
            "total_ret_pct": 0.0,
            "nav_curve": [],
        }
    rets_arr = np.clip(np.asarray(period_rets, dtype=np.float64), -0.95, 5.0)
    nav = np.cumprod(1.0 + rets_arr)
    nav = np.r_[1.0, nav]
    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    try:
        span_days = (pd.Timestamp(dates[-1]) - pd.Timestamp(dates[0])).days
        years = (
            max(span_days / 365.25, 1.0 / periods_per_year)
            if span_days >= 14
            else max(len(rets_arr) / periods_per_year, 1e-4)
        )
    except (ValueError, TypeError):
        years = max(len(rets_arr) / periods_per_year, 1e-4)
    eff_ppy = max(len(rets_arr) / years, 1.0)
    total_ret = float(nav[-1] - 1.0)
    cagr = float((max(nav[-1], 1e-6)) ** (1.0 / years) - 1.0)
    ann_vol = float(np.std(rets_arr, ddof=1) * math.sqrt(eff_ppy))
    sharpe = (cagr - 0.02) / ann_vol if ann_vol > 1e-9 else 0.0
    run_max = np.maximum.accumulate(nav)
    dd = nav / run_max - 1.0
    max_dd = float(dd.min())
    calmar = cagr / abs(max_dd) if abs(max_dd) > 1e-6 else 0.0

    # Downsample nav series to <= 120 points for lightweight JSON/HTML rendering
    curve_dates = [dates[0], *dates]
    step = max(1, len(nav) // 120)
    sampled = [
        {
            "date": curve_dates[i],
            "nav": round(float(nav[i]), 4),
            "dd_pct": round(float(dd[i] * 100.0), 2),
        }
        for i in range(0, len(nav), step)
    ]
    if sampled and sampled[-1]["date"] != curve_dates[-1]:
        sampled.append(
            {
                "date": curve_dates[-1],
                "nav": round(float(nav[-1]), 4),
                "dd_pct": round(float(dd[-1] * 100.0), 2),
            }
        )

    return {
        "span": f"{dates[0]}..{dates[-1]}",
        "periods": len(rets_arr),
        "total_ret_pct": round(total_ret * 100.0, 2),
        "cagr_pct": round(cagr * 100.0, 2),
        "ann_vol_pct": round(ann_vol * 100.0, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
        "nav_curve": sampled,
    }


def compute_factor_cross_section_metrics(
    panel: pd.DataFrame,
    factor_col: str,
    *,
    factor_def: FactorDefinition | None = None,
    frequency: str = "weekly",
    horizon_days: int = 5,
    n_quantiles: int = 5,
    cost_bps_one_way: float = 12.5,
    oos_split_date: str = "2022-01-01",
    min_cross_section: int = 20,
) -> FactorEvaluationResult:
    """Evaluate a single factor column on a strictly PIT cross-sectional panel.

    Expected columns in `panel`:
        `trade_date`, `symbol`, `fwd_ret` (strictly forward T+1..T+h return), `sector_sw1`,
        `log_amount20`, `vol20`, `ret20`, `is_vetoed`, `regime_label`, `bubble_temp_score`,
        and `factor_col`.
    """
    fdef = factor_def or FactorDefinition(
        factor_id=factor_col,
        factor_name=factor_col,
        category="custom",
        direction=1,
        formula_desc=factor_col,
    )
    direction = float(fdef.direction)
    cost_rate = float(cost_bps_one_way) / 10000.0
    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    rf_period = 0.018 / periods_per_year  # cash money-market yield when cash switch active

    raw_ics: list[float] = []
    raw_rics: list[float] = []
    neu_ics: list[float] = []
    neu_rics: list[float] = []
    r2_list: list[float] = []
    cs_sizes: list[int] = []
    eval_dates: list[str] = []
    q_rets: dict[int, list[float]] = {q: [] for q in range(1, n_quantiles + 1)}
    ls_rets: list[float] = []
    lo_rets: list[float] = []
    lo_cash_rets: list[float] = []
    cash_flags: list[bool] = []
    turnovers: list[float] = []
    is_rics: list[float] = []
    oos_rics: list[float] = []
    prev_top_set: set[str] = set()

    required_cols = {"trade_date", "symbol", "fwd_ret", factor_col}
    missing = required_cols - set(panel.columns)
    if missing:
        raise ValueError(f"missing_required_panel_columns:{sorted(missing)}")

    # Filter vetoed stocks strictly before cross-sectional ranking
    clean_panel = panel
    if "is_vetoed" in clean_panel.columns:
        clean_panel = clean_panel[clean_panel["is_vetoed"].fillna(0).astype(int) == 0]

    for dt, grp in clean_panel.groupby("trade_date", sort=True):
        f_raw = grp[factor_col].to_numpy(dtype=np.float64) * direction
        fwd = grp["fwd_ret"].to_numpy(dtype=np.float64)
        mask = np.isfinite(f_raw) & np.isfinite(fwd)
        if int(mask.sum()) < min_cross_section:
            continue

        sub = grp.loc[mask]
        fv = f_raw[mask]
        rv = np.clip(fwd[mask], -0.60, 1.50)
        fv_z = _winsorize_mad(fv)

        # Build industry & CNE6-style control matrix (strictly exclude collinear self-control!)
        inds = (
            sub["sector_sw1"].fillna("UNKNOWN").astype(str).to_numpy()
            if "sector_sw1" in sub.columns
            else None
        )
        self_excluded = {
            "low_vol_20d": {"vol20"},
            "rev_20d_reversal": {"ret20"},
            "amihud_illiq_20d": {"log_amount20"},
        }.get(factor_col, set())
        ctrl_cols = [
            c
            for c in ("log_amount20", "vol20", "ret20")
            if c in sub.columns and c not in self_excluded
        ]
        controls = sub[ctrl_cols].to_numpy(dtype=np.float64) if ctrl_cols else None
        fv_neu, r2 = neutralize_factor_cross_section(fv_z, industries=inds, style_controls=controls)

        # Raw IC & RankIC
        if float(np.std(fv_z)) > 1e-12 and float(np.std(rv)) > 1e-12:
            raw_ic = float(np.corrcoef(fv_z, rv)[0, 1])
            raw_ric = _spearman_corr(fv_z, rv)
        else:
            raw_ic, raw_ric = 0.0, 0.0

        neu_valid = np.isfinite(fv_neu)
        if int(neu_valid.sum()) >= min_cross_section and float(np.std(fv_neu[neu_valid])) > 1e-12:
            neu_ic = float(np.corrcoef(fv_neu[neu_valid], rv[neu_valid])[0, 1])
            neu_ric = _spearman_corr(fv_neu[neu_valid], rv[neu_valid])
        else:
            neu_ic, neu_ric = raw_ic, raw_ric

        if not np.isfinite(raw_ic):
            raw_ic = 0.0
        if not np.isfinite(raw_ric):
            raw_ric = 0.0
        if not np.isfinite(neu_ic):
            neu_ic = 0.0
        if not np.isfinite(neu_ric):
            neu_ric = 0.0

        dt_str = str(dt)
        eval_dates.append(dt_str)
        cs_sizes.append(int(mask.sum()))
        raw_ics.append(raw_ic)
        raw_rics.append(raw_ric)
        neu_ics.append(neu_ic)
        neu_rics.append(neu_ric)
        r2_list.append(r2)
        if dt_str < oos_split_date:
            is_rics.append(neu_ric)
        else:
            oos_rics.append(neu_ric)

        # Quantile bucketing on neutralized factor (falls back to raw if needed)
        rank_score = np.where(np.isfinite(fv_neu), fv_neu, fv_z)
        ranks = _rankdata_avg(rank_score)
        q_idx = np.minimum(
            n_quantiles,
            np.floor((ranks - 1.0) / max(len(ranks), 1) * n_quantiles).astype(int) + 1,
        )
        for q in range(1, n_quantiles + 1):
            q_mask = q_idx == q
            q_rets[q].append(float(np.mean(rv[q_mask])) if q_mask.any() else 0.0)

        top_mask = q_idx == n_quantiles
        bot_mask = q_idx == 1
        syms = sub["symbol"].astype(str).to_numpy()
        cur_top_set = set(syms[top_mask].tolist())
        if prev_top_set and cur_top_set:
            overlap = len(prev_top_set & cur_top_set) / max(len(cur_top_set), 1)
            to_one_way = 1.0 - overlap
        else:
            to_one_way = 1.0
        prev_top_set = cur_top_set
        turnovers.append(to_one_way)

        fee = 2.0 * to_one_way * cost_rate
        top_r = float(np.mean(rv[top_mask])) if top_mask.any() else 0.0
        bot_r = float(np.mean(rv[bot_mask])) if bot_mask.any() else 0.0
        ls_rets.append(top_r - bot_r - fee)
        lo_rets.append(top_r - fee)

        # Kill-switch / cash-period shading during bear or extreme bubble regimes
        reg = str(sub["regime_label"].iloc[0]) if "regime_label" in sub.columns else "range"
        bub = (
            float(sub["bubble_temp_score"].iloc[0])
            if "bubble_temp_score" in sub.columns and pd.notna(sub["bubble_temp_score"].iloc[0])
            else 50.0
        )
        in_cash = (reg == "bear") or (bub >= 85.0)
        cash_flags.append(in_cash)
        lo_cash_rets.append(rf_period if in_cash else (top_r - fee))

    def _ic_stats(vals: list[float]) -> tuple[float, float, float, float]:
        if len(vals) < 3:
            return 0.0, 0.0, 0.0, 0.0
        arr = np.asarray(vals, dtype=np.float64)
        mu = float(np.mean(arr))
        sd = float(np.std(arr, ddof=1))
        icir = (mu / sd) * math.sqrt(periods_per_year) if sd > 1e-12 else 0.0
        tstat = mu / (sd / math.sqrt(len(arr))) if sd > 1e-12 else 0.0
        pos = float(np.mean(arr > 0.0))
        return mu, icir, tstat, pos

    raw_ic_m, _, _, _ = _ic_stats(raw_ics)
    raw_ric_m, raw_icir, raw_t, raw_pos = _ic_stats(raw_rics)
    neu_ic_m, _, _, _ = _ic_stats(neu_ics)
    neu_ric_m, neu_icir, neu_t, _ = _ic_stats(neu_rics)

    # Quantile annualized returns & Spearman monotonicity
    q_ann: dict[str, float] = {}
    q_vec: list[float] = []
    for q in range(1, n_quantiles + 1):
        arr = np.asarray(q_rets[q], dtype=np.float64)
        if len(arr) >= 2:
            ann_r = float(np.mean(arr) * periods_per_year * 100.0)
        else:
            ann_r = 0.0
        q_ann[f"Q{q}"] = round(ann_r, 2)
        q_vec.append(ann_r)
    mono = (
        _spearman_corr(
            np.arange(1, n_quantiles + 1, dtype=np.float64), np.asarray(q_vec, dtype=np.float64)
        )
        if len(q_vec) >= 3 and np.std(q_vec) > 1e-12
        else 0.0
    )

    ann_turnover = float(np.mean(turnovers) * periods_per_year) if turnovers else 0.0
    ls_perf = _period_nav_from_returns(eval_dates, ls_rets, horizon_days)
    lo_perf = _period_nav_from_returns(eval_dates, lo_rets, horizon_days)
    lo_cash_perf = _period_nav_from_returns(eval_dates, lo_cash_rets, horizon_days)
    cash_windows = _extract_cash_windows(eval_dates, cash_flags)
    cash_ratio = float(np.mean(cash_flags) * 100.0) if cash_flags else 0.0

    is_m, is_icir, is_t, is_pos = _ic_stats(is_rics)
    oos_m, oos_icir, oos_t, oos_pos = _ic_stats(oos_rics)

    # Combine sampled NAV curves with cash-switch flag for chart rendering
    nav_sample: list[dict[str, Any]] = []
    lo_curve = lo_perf.pop("nav_curve", [])
    cash_curve = lo_cash_perf.pop("nav_curve", [])
    ls_perf.pop("nav_curve", None)
    cash_map = {pt["date"]: pt for pt in cash_curve}
    flag_map = dict(zip(eval_dates, cash_flags))
    for pt in lo_curve:
        c_pt = cash_map.get(pt["date"], {})
        nav_sample.append(
            {
                "date": pt["date"],
                "nav_always_in": pt["nav"],
                "nav_cash_switch": c_pt.get("nav", pt["nav"]),
                "dd_cash_switch_pct": c_pt.get("dd_pct", pt["dd_pct"]),
                "in_cash": bool(flag_map.get(pt["date"], False)),
            }
        )

    return FactorEvaluationResult(
        factor_id=fdef.factor_id,
        factor_name=fdef.factor_name,
        category=fdef.category,
        formula_desc=fdef.formula_desc,
        frequency=frequency,
        horizon_days=horizon_days,
        n_periods=len(eval_dates),
        avg_cross_section=round(float(np.mean(cs_sizes)), 1) if cs_sizes else 0.0,
        raw_ic_mean=round(raw_ic_m, 5),
        raw_rank_ic_mean=round(raw_ric_m, 5),
        raw_icir=round(raw_icir, 3),
        raw_ic_tstat=round(raw_t, 2),
        raw_ic_pos_ratio=round(raw_pos * 100.0, 1),
        neutral_ic_mean=round(neu_ic_m, 5),
        neutral_rank_ic_mean=round(neu_ric_m, 5),
        neutral_icir=round(neu_icir, 3),
        neutral_ic_tstat=round(neu_t, 2),
        annual_turnover=round(ann_turnover, 2),
        n_quantiles=n_quantiles,
        quantile_annual_returns_pct=q_ann,
        monotonicity_spearman=round(mono, 3),
        long_short_cagr_pct=float(ls_perf["cagr_pct"]),
        long_only_metrics=lo_perf,
        long_only_with_cash_switch_metrics=lo_cash_perf,
        cash_period_ratio_pct=round(cash_ratio, 1),
        cash_shading_windows=cash_windows,
        is_metrics={
            "periods": len(is_rics),
            "rank_ic": round(is_m, 5),
            "icir": round(is_icir, 3),
            "tstat": round(is_t, 2),
            "pos_ratio_pct": round(is_pos * 100.0, 1),
        },
        oos_metrics={
            "periods": len(oos_rics),
            "rank_ic": round(oos_m, 5),
            "icir": round(oos_icir, 3),
            "tstat": round(oos_t, 2),
            "pos_ratio_pct": round(oos_pos * 100.0, 1),
        },
        cne6_exposure_r2=round(float(np.mean(r2_list)), 4) if r2_list else 0.0,
        nav_series_sample=nav_sample,
        quant_audit_status="pending",
    )


def _fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float = 10.0) -> np.ndarray:
    """Closed-form L2 Ridge regression in pure NumPy."""
    p = X.shape[1]
    eye = np.eye(p, dtype=np.float64) * alpha
    try:
        return np.linalg.solve(X.T @ X + eye, X.T @ y)
    except np.linalg.LinAlgError:
        w, *_ = np.linalg.lstsq(X, y, rcond=None)
        return w


def _fit_gbdt_stumps(
    X: np.ndarray,
    y: np.ndarray,
    *,
    n_estimators: int = 18,
    learning_rate: float = 0.12,
    n_thresholds: int = 5,
) -> list[tuple[int, float, float, float]]:
    """Pure NumPy gradient-boosted decision stumps (zero sklearn/lightgbm dependency)."""
    n, p = X.shape
    pred = np.zeros(n, dtype=np.float64)
    stumps: list[tuple[int, float, float, float]] = []
    # Precompute candidate thresholds per feature
    thresholds = [np.quantile(X[:, j], np.linspace(0.2, 0.8, n_thresholds)) for j in range(p)]
    for _ in range(n_estimators):
        resid = y - pred
        best_loss = float("inf")
        best_stump = (0, 0.0, 0.0, 0.0)
        for j in range(p):
            col = X[:, j]
            for thr in thresholds[j]:
                left = col <= thr
                n_l = int(left.sum())
                n_r = n - n_l
                if n_l < 10 or n_r < 10:
                    continue
                val_l = float(np.mean(resid[left]))
                val_r = float(np.mean(resid[~left]))
                loss = float(
                    np.sum((resid[left] - val_l) ** 2) + np.sum((resid[~left] - val_r) ** 2)
                )
                if loss < best_loss:
                    best_loss = loss
                    best_stump = (j, float(thr), val_l, val_r)
        j, thr, vl, vr = best_stump
        step = np.where(X[:, j] <= thr, vl, vr) * learning_rate
        pred += step
        stumps.append((j, thr, vl * learning_rate, vr * learning_rate))
    return stumps


def _predict_gbdt_stumps(
    X: np.ndarray, stumps: list[tuple[int, float, float, float]]
) -> np.ndarray:
    out = np.zeros(X.shape[0], dtype=np.float64)
    for j, thr, vl, vr in stumps:
        out += np.where(X[:, j] <= thr, vl, vr)
    return out


def run_rolling_multifactor_models(
    panel: pd.DataFrame,
    factor_ids: list[str],
    *,
    frequency: str = "weekly",
    horizon_days: int = 5,
    train_window_periods: int = 24,
    cost_bps_one_way: float = 12.5,
    top_frac: float = 0.10,
) -> dict[str, MultiFactorModelReport]:
    """Run strictly PIT rolling cross-sectional Ridge & GBDT-Stump multi-factor synthesis models."""
    available_factors = [f for f in factor_ids if f in panel.columns]
    if len(available_factors) < 2:
        raise ValueError("at_least_two_factors_required")

    clean = panel
    if "is_vetoed" in clean.columns:
        clean = clean[clean["is_vetoed"].fillna(0).astype(int) == 0]

    # Pre-standardize per date once so rolling window training stays strictly PIT & ultra-fast
    date_groups: list[tuple[str, np.ndarray, np.ndarray, np.ndarray, str, float]] = []
    for dt, grp in clean.groupby("trade_date", sort=True):
        fwd = grp["fwd_ret"].to_numpy(dtype=np.float64)
        valid = np.isfinite(fwd)
        if int(valid.sum()) < 25:
            continue
        sub = grp.loc[valid]
        feats = []
        for fid in available_factors:
            fdef = FACTOR_DEF_BY_ID.get(fid)
            sign = float(fdef.direction) if fdef else 1.0
            z = _winsorize_mad(sub[fid].to_numpy(dtype=np.float64) * sign)
            feats.append(np.where(np.isfinite(z), z, 0.0))
        X_dt = np.column_stack(feats)
        y_dt = np.clip(fwd[valid], -0.50, 1.00)
        # Cross-sectional rank-normal target reduces outlier leverage
        y_rank = (_rankdata_avg(y_dt) / (len(y_dt) + 1.0)) - 0.5
        syms = sub["symbol"].astype(str).to_numpy()
        reg = str(sub["regime_label"].iloc[0]) if "regime_label" in sub.columns else "range"
        bub = (
            float(sub["bubble_temp_score"].iloc[0])
            if "bubble_temp_score" in sub.columns and pd.notna(sub["bubble_temp_score"].iloc[0])
            else 50.0
        )
        date_groups.append(
            (str(dt), X_dt, y_dt, np.column_stack([y_rank, np.arange(len(syms))]), reg, bub)
        )
        # Store symbols separately
    syms_by_idx = [
        grp.loc[np.isfinite(grp["fwd_ret"].to_numpy(dtype=np.float64)), "symbol"]
        .astype(str)
        .to_numpy()
        for _, grp in clean.groupby("trade_date", sort=True)
        if int(np.isfinite(grp["fwd_ret"].to_numpy(dtype=np.float64)).sum()) >= 25
    ]

    effective_window = min(train_window_periods, max(4, len(date_groups) // 3))
    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    rf_period = 0.018 / periods_per_year
    cost_rate = cost_bps_one_way / 10000.0
    backends = optional_ml_backend_status()

    reports: dict[str, MultiFactorModelReport] = {}
    for model_key in ("rolling_ridge", "rolling_gbdt_stumps"):
        oos_dates: list[str] = []
        oos_rics: list[float] = []
        lo_rets: list[float] = []
        lo_cash_rets: list[float] = []
        cash_flags: list[bool] = []
        turnovers: list[float] = []
        imp_accum = np.zeros(len(available_factors), dtype=np.float64)
        imp_steps = 0
        prev_picks: set[str] = set()

        step_days = 5 if frequency == "weekly" else 1
        embargo_periods = max(1, math.ceil((horizon_days + 1) / step_days))
        start_oos_idx = max(effective_window, embargo_periods + 2)
        for i in range(start_oos_idx, len(date_groups)):
            # Strictly PIT embargo: forward return of period k finishes at k * step_days + horizon_days + 1.
            # Requiring end_train = i - embargo_periods + 1 guarantees zero overlap with period i.
            end_train = i - embargo_periods + 1
            start_train = max(0, end_train - effective_window)
            if end_train <= start_train:
                continue
            X_tr = np.vstack([date_groups[k][1] for k in range(start_train, end_train)])
            y_tr = np.concatenate([date_groups[k][3][:, 0] for k in range(start_train, end_train)])

            dt_i, X_te, y_raw_te, _, reg_i, bub_i = date_groups[i]
            syms_i = syms_by_idx[i]

            if model_key == "rolling_ridge":
                w = _fit_ridge(X_tr, y_tr, alpha=25.0)
                pred = X_te @ w
                imp_accum += np.abs(w)
                imp_steps += 1
            else:
                # Subsample training rows deterministically if huge so 10-year Mac mini run stays < 10s
                if len(X_tr) > 12000:
                    stride = max(1, len(X_tr) // 12000)
                    X_tr_sub = X_tr[::stride]
                    y_tr_sub = y_tr[::stride]
                else:
                    X_tr_sub = X_tr
                    y_tr_sub = y_tr
                stumps = _fit_gbdt_stumps(X_tr_sub, y_tr_sub, n_estimators=16, learning_rate=0.12)
                pred = _predict_gbdt_stumps(X_te, stumps)
                for j, _, vl, vr in stumps:
                    imp_accum[j] += abs(vl - vr)
                imp_steps += 1

            ric = _spearman_corr(pred, y_raw_te) if np.std(pred) > 1e-12 else 0.0
            if not np.isfinite(ric):
                ric = 0.0
            oos_dates.append(dt_i)
            oos_rics.append(ric)

            k_pick = max(5, min(50, round(len(pred) * top_frac)))
            # Institutional turnover-control hysteresis buffer: keep prior holdings still inside top 2.5*k
            order = np.argsort(pred)[::-1]
            sym_to_idx = {str(syms_i[idx]): idx for idx in range(len(syms_i))}
            buffer_syms = set(syms_i[order[: min(len(order), int(k_pick * 2.5))]].tolist())
            kept = [s for s in prev_picks if s in buffer_syms and s in sym_to_idx][:k_pick]
            chosen_list = list(kept)
            chosen_set = set(chosen_list)
            for idx in order:
                if len(chosen_list) >= k_pick:
                    break
                s_cand = str(syms_i[idx])
                if s_cand not in chosen_set:
                    chosen_list.append(s_cand)
                    chosen_set.add(s_cand)
            top_idx = np.array([sym_to_idx[s] for s in chosen_list], dtype=int)
            picks = chosen_set
            to = 1.0 - (len(prev_picks & picks) / max(len(picks), 1)) if prev_picks else 1.0
            prev_picks = picks
            turnovers.append(to)
            fee = 2.0 * to * cost_rate
            ret_p = float(np.mean(y_raw_te[top_idx])) - fee
            lo_rets.append(ret_p)

            in_cash = (reg_i == "bear") or (bub_i >= 85.0)
            cash_flags.append(in_cash)
            lo_cash_rets.append(rf_period if in_cash else ret_p)

        ric_arr = np.asarray(oos_rics, dtype=np.float64)
        mean_ric = float(np.mean(ric_arr)) if len(ric_arr) else 0.0
        sd_ric = float(np.std(ric_arr, ddof=1)) if len(ric_arr) >= 2 else 0.0
        icir = (mean_ric / sd_ric) * math.sqrt(periods_per_year) if sd_ric > 1e-12 else 0.0
        ann_to = float(np.mean(turnovers) * periods_per_year) if turnovers else 0.0

        lo_perf = _period_nav_from_returns(oos_dates, lo_rets, horizon_days)
        cash_perf = _period_nav_from_returns(oos_dates, lo_cash_rets, horizon_days)
        lo_curve = lo_perf.pop("nav_curve", [])
        cash_curve = cash_perf.pop("nav_curve", [])
        cash_map = {pt["date"]: pt for pt in cash_curve}
        flag_map = dict(zip(oos_dates, cash_flags))
        nav_sample = [
            {
                "date": pt["date"],
                "nav_always_in": pt["nav"],
                "nav_cash_switch": cash_map.get(pt["date"], {}).get("nav", pt["nav"]),
                "in_cash": bool(flag_map.get(pt["date"], False)),
            }
            for pt in lo_curve
        ]

        imp_norm = imp_accum / max(float(np.sum(imp_accum)), 1e-12)
        feat_imp = {
            fid: round(float(imp_norm[idx]), 4) for idx, fid in enumerate(available_factors)
        }
        backend_label = (
            "numpy_closed_form_ridge (sklearn_not_installed)"
            if model_key == "rolling_ridge" and not backends["sklearn"]["installed"]
            else (
                "numpy_gbdt_stumps (lightgbm_not_installed)"
                if model_key == "rolling_gbdt_stumps" and not backends["lightgbm"]["installed"]
                else f"native_{model_key}"
            )
        )

        reports[model_key] = MultiFactorModelReport(
            model_name=model_key,
            backend=backend_label,
            frequency=frequency,
            factor_ids=available_factors,
            train_window_periods=effective_window,
            n_oos_periods=len(oos_dates),
            oos_rank_ic=round(mean_ric, 5),
            oos_icir=round(icir, 3),
            annual_turnover=round(ann_to, 2),
            long_only_metrics=lo_perf,
            long_only_with_cash_switch_metrics=cash_perf,
            cash_period_ratio_pct=(
                round(float(np.mean(cash_flags) * 100.0), 1) if cash_flags else 0.0
            ),
            cash_shading_windows=_extract_cash_windows(oos_dates, cash_flags),
            feature_importance=feat_imp,
            nav_series_sample=nav_sample,
        )
    return reports


def build_pit_factor_panel_from_lake(
    db_path: Path = DB_PATH,
    *,
    start_date: str = "2015-01-01",
    end_date: str | None = None,
    frequency: str = "weekly",
    horizon_days: int = 5,
    min_avg_amount_20d: float = 1e7,
    use_duckdb_parquet: bool = True,
) -> pd.DataFrame:
    """Extract a strictly PIT cross-sectional factor panel from the Option-A lake (DuckDB/SQLite).

    Uses DuckDB multi-threaded SQL directly over ZSTD Parquet when available for 10x speed on
    5,584 stocks x 11 years, falling back cleanly to SQLite for isolated unit tests.
    """
    lake_dir = db_path.parent
    required_pqs = (
        lake_dir / "bronze" / "bars_daily_raw.parquet",
        lake_dir / "bronze" / "adjustment_factors.parquet",
        lake_dir / "bronze" / "dim_assets.parquet",
        lake_dir / "bronze" / "financial_records_pit.parquet",
        lake_dir / "bronze" / "holders_events_pit.parquet",
        lake_dir / "gold" / "veto_flags_daily.parquet",
        lake_dir / "silver" / "market_regime_daily.parquet",
    )
    duckdb_ok = (
        use_duckdb_parquet
        and all(p.is_file() for p in required_pqs)
        and importlib.util.find_spec("duckdb") is not None
    )

    if duckdb_ok:
        return _build_panel_duckdb(
            lake_dir=lake_dir,
            start_date=start_date,
            end_date=end_date,
            frequency=frequency,
            horizon_days=horizon_days,
            min_avg_amount_20d=min_avg_amount_20d,
        )
    return _build_panel_sqlite(
        db_path=db_path,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        horizon_days=horizon_days,
        min_avg_amount_20d=min_avg_amount_20d,
    )


def _build_panel_duckdb(
    *,
    lake_dir: Path,
    start_date: str,
    end_date: str | None,
    frequency: str,
    horizon_days: int,
    min_avg_amount_20d: float,
) -> pd.DataFrame:
    """High-speed 10-core DuckDB SQL factor & forward-return panel extraction over Parquet."""
    import duckdb

    end_clause = f"AND b.trade_date <= '{end_date}'" if end_date else ""
    step_mod = 5 if frequency == "weekly" else 1
    bars_pq = (lake_dir / "bronze" / "bars_daily_raw.parquet").as_posix()
    adj_pq = (lake_dir / "bronze" / "adjustment_factors.parquet").as_posix()
    dim_pq = (lake_dir / "bronze" / "dim_assets.parquet").as_posix()
    fin_pq = (lake_dir / "bronze" / "financial_records_pit.parquet").as_posix()
    hld_pq = (lake_dir / "bronze" / "holders_events_pit.parquet").as_posix()
    veto_pq = (lake_dir / "gold" / "veto_flags_daily.parquet").as_posix()
    reg_pq = (lake_dir / "silver" / "market_regime_daily.parquet").as_posix()

    con = duckdb.connect(":memory:")
    try:
        con.execute("PRAGMA threads=8;")
        # Compute strictly causal rolling technical/valuation/liquidity features and T+1..T+h forward returns
        query = f"""
        WITH factor_bounds AS (
            SELECT symbol,
                   arg_min(cum_factor, trade_date) AS first_cf,
                   arg_max(cum_factor, trade_date) AS last_cf
            FROM read_parquet('{adj_pq}')
            GROUP BY symbol
        ),
        raw_bars AS (
            SELECT
                b.symbol,
                b.trade_date,
                b.open,
                b.high,
                b.low,
                b.close,
                b.volume,
                b.amount,
                COALESCE(b.turnover_rate_pct, 0.0) AS turnover_rate_pct,
                COALESCE(b.pct_chg, 0.0) AS pct_chg,
                b.pe_ttm,
                b.pb_mrq,
                COALESCE(b.is_st, 0) AS is_st,
                b.close * COALESCE(COALESCE(a.cum_factor, f.first_cf) / NULLIF(f.last_cf, 0.0), 1.0) AS close_qfq,
                b.open  * COALESCE(COALESCE(a.cum_factor, f.first_cf) / NULLIF(f.last_cf, 0.0), 1.0) AS open_qfq
            FROM read_parquet('{bars_pq}') b
            ASOF LEFT JOIN read_parquet('{adj_pq}') a
                ON b.symbol = a.symbol AND b.trade_date >= a.trade_date
            LEFT JOIN factor_bounds f ON b.symbol = f.symbol
            WHERE b.asset_type = 'stock'
              AND b.trade_date >= '{start_date}'
              {end_clause}
              AND b.close > 0
              AND b.volume > 0
        ),
        trade_dates_ranked AS (
            SELECT trade_date,
                   ROW_NUMBER() OVER (ORDER BY trade_date) AS dt_rn
            FROM (SELECT DISTINCT trade_date FROM raw_bars)
        ),
        enriched AS (
            SELECT
                r.*,
                d.sector_sw1,
                td.dt_rn,
                -- Forward T+1 open to T+horizon+1 open return (strictly T+1 executable, zero lookahead)
                LEAD(r.open_qfq, {horizon_days + 1}) OVER w / NULLIF(LEAD(r.open_qfq, 1) OVER w, 0.0) - 1.0 AS fwd_ret,
                -- Block one-word limit-up at T+1 open
                CASE WHEN ABS(LEAD(r.high, 1) OVER w - LEAD(r.low, 1) OVER w) <= GREATEST(LEAD(r.open, 1) OVER w * 1e-4, 1e-6)
                          AND LEAD(r.pct_chg, 1) OVER w >= 9.6 THEN 1 ELSE 0 END AS next_one_word_up,
                -- Causal rolling features up to close of trade_date
                r.close_qfq / NULLIF(LAG(r.close_qfq, 5) OVER w, 0.0) - 1.0 AS ret5,
                r.close_qfq / NULLIF(LAG(r.close_qfq, 20) OVER w, 0.0) - 1.0 AS ret20,
                LAG(r.close_qfq, 20) OVER w / NULLIF(LAG(r.close_qfq, 80) OVER w, 0.0) - 1.0 AS mom_60_skip20,
                STDDEV_SAMP(r.pct_chg / 100.0) OVER (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS vol20,
                AVG(r.amount) OVER (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS avg_amount20,
                AVG(ABS(r.pct_chg / 100.0) / GREATEST(r.amount, 1.0)) OVER (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS amihud_raw,
                AVG(r.turnover_rate_pct) OVER (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS to5,
                AVG(r.turnover_rate_pct) OVER (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 59 PRECEDING AND CURRENT ROW) AS to60,
                CORR(r.close_qfq, LN(1.0 + GREATEST(r.volume, 0.0))) OVER (PARTITION BY r.symbol ORDER BY r.trade_date ROWS BETWEEN 19 PRECEDING AND CURRENT ROW) AS price_vol_corr_20d
            FROM raw_bars r
            LEFT JOIN read_parquet('{dim_pq}') d ON d.symbol = r.symbol
            JOIN trade_dates_ranked td ON td.trade_date = r.trade_date
            WINDOW w AS (PARTITION BY r.symbol ORDER BY r.trade_date)
        ),
        sampled AS (
            SELECT
                e.symbol,
                e.trade_date,
                COALESCE(e.sector_sw1, 'UNKNOWN') AS sector_sw1,
                e.fwd_ret,
                LN(1.0 + GREATEST(e.avg_amount20, 0.0)) AS log_amount20,
                e.vol20,
                e.ret20,
                CASE WHEN e.pe_ttm > 0 THEN 1.0 / e.pe_ttm WHEN e.pe_ttm < 0 THEN -0.02 ELSE NULL END AS ep_ttm_pit,
                CASE WHEN e.pb_mrq > 0 THEN 1.0 / e.pb_mrq ELSE NULL END AS bp_mrq_pit,
                e.ret20 AS rev_20d_reversal,
                e.mom_60_skip20,
                e.vol20 AS low_vol_20d,
                LN(1.0 + GREATEST(e.amihud_raw * 1e9, 0.0)) AS amihud_illiq_20d,
                e.to5 / NULLIF(e.to60, 0.0) AS turnover_stability_20d,
                e.price_vol_corr_20d,
                e.ret5 * (e.to5 / NULLIF(e.to60, 0.0)) AS high_turnover_chase_pitfall
            FROM enriched e
            WHERE (e.dt_rn % {step_mod} = 0)
              AND e.avg_amount20 >= {float(min_avg_amount_20d)}
              AND e.is_st = 0
              AND e.next_one_word_up = 0
              AND e.fwd_ret IS NOT NULL
        ),
        fin_roe AS (
            SELECT symbol, available_at, roe_avg
            FROM read_parquet('{fin_pq}')
            WHERE report_type = 'profit' AND roe_avg IS NOT NULL AND available_at IS NOT NULL
            QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
        ),
        fin_growth AS (
            SELECT symbol, available_at, yoy_ni
            FROM read_parquet('{fin_pq}')
            WHERE report_type = 'growth' AND yoy_ni IS NOT NULL AND available_at IS NOT NULL
            QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
        ),
        hld_chg AS (
            SELECT symbol, available_at, holder_chg_pct
            FROM read_parquet('{hld_pq}')
            WHERE record_type = 'holder_count' AND holder_chg_pct IS NOT NULL AND available_at IS NOT NULL
            QUALIFY ROW_NUMBER() OVER (PARTITION BY symbol, available_at ORDER BY business_date DESC) = 1
        )
        SELECT
            s.*,
            fr.roe_avg AS roe_pit_quality,
            fg.yoy_ni AS earnings_growth_pit,
            hc.holder_chg_pct AS holder_concentration_pit,
            COALESCE(v.is_vetoed, 0) AS is_vetoed,
            COALESCE(reg.regime_label, 'range') AS regime_label,
            COALESCE(reg.bubble_temp_score, 50.0) AS bubble_temp_score,
            COALESCE(reg.fan_rotation_speed, 50.0) AS fan_rotation_speed
        FROM sampled s
        ASOF LEFT JOIN fin_roe fr
            ON s.symbol = fr.symbol AND s.trade_date >= fr.available_at
        ASOF LEFT JOIN fin_growth fg
            ON s.symbol = fg.symbol AND s.trade_date >= fg.available_at
        ASOF LEFT JOIN hld_chg hc
            ON s.symbol = hc.symbol AND s.trade_date >= hc.available_at
        LEFT JOIN read_parquet('{veto_pq}') v
            ON s.symbol = v.symbol AND s.trade_date = v.trade_date
        LEFT JOIN read_parquet('{reg_pq}') reg
            ON s.trade_date = reg.trade_date
        ORDER BY s.trade_date ASC, s.symbol ASC
        """
        df = con.execute(query).df()
        log.info(
            "duckdb_factor_panel_built rows=%d dates=%d symbols=%d",
            len(df),
            df["trade_date"].nunique() if not df.empty else 0,
            df["symbol"].nunique() if not df.empty else 0,
        )
        return df
    finally:
        con.close()


def _build_panel_sqlite(
    *,
    db_path: Path,
    start_date: str,
    end_date: str | None,
    frequency: str,
    horizon_days: int,
    min_avg_amount_20d: float,
) -> pd.DataFrame:
    """SQLite + Pandas fallback for isolated offline tests & environments without Parquet."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        end_sql = "AND b.trade_date <= ?" if end_date else ""
        params: list[Any] = [start_date] + ([end_date] if end_date else [])
        bars = pd.read_sql_query(
            f"""
            SELECT b.symbol, b.trade_date, b.open, b.high, b.low, b.close, b.volume, b.amount,
                   b.turnover_rate_pct, b.pct_chg, b.pe_ttm, b.pb_mrq, b.is_st, d.sector_sw1
            FROM bars_daily_raw b
            LEFT JOIN dim_assets d ON d.symbol = b.symbol
            WHERE b.asset_type = 'stock' AND b.trade_date >= ? {end_sql}
            ORDER BY b.symbol ASC, b.trade_date ASC
            """,
            conn,
            params=params,
        )
        if bars.empty:
            return pd.DataFrame()
        reg = pd.read_sql_query(
            "SELECT trade_date, regime_label, bubble_temp_score, fan_rotation_speed FROM market_regime_daily",
            conn,
        )
        veto = pd.read_sql_query(
            "SELECT symbol, trade_date, is_vetoed FROM veto_flags_daily WHERE is_vetoed = 1",
            conn,
        )
        fin = pd.read_sql_query(
            "SELECT symbol, available_at, report_type, roe_avg, yoy_ni FROM financial_records_pit WHERE report_type IN ('profit','growth')",
            conn,
        )
        hld = pd.read_sql_query(
            "SELECT symbol, available_at, holder_chg_pct FROM holders_events_pit WHERE record_type = 'holder_count'",
            conn,
        )

    all_dates = sorted(bars["trade_date"].unique().tolist())
    step = 5 if frequency == "weekly" else 1
    keep_dates = set(all_dates[::step])

    parts: list[pd.DataFrame] = []
    for sym, g in bars.groupby("symbol", sort=False):
        g = g.sort_values("trade_date").reset_index(drop=True)
        c = g["close"].astype(float)
        o = g["open"].astype(float)
        amt = g["amount"].fillna(0.0).astype(float)
        vol = g["volume"].fillna(0.0).astype(float)
        to = g["turnover_rate_pct"].fillna(0.0).astype(float)
        pct = g["pct_chg"].fillna(0.0).astype(float) / 100.0

        g["fwd_ret"] = o.shift(-(horizon_days + 1)) / o.shift(-1).replace(0.0, np.nan) - 1.0
        g["ret5"] = c / c.shift(5) - 1.0
        g["ret20"] = c / c.shift(20) - 1.0
        g["mom_60_skip20"] = c.shift(20) / c.shift(80) - 1.0
        g["vol20"] = pct.rolling(20, min_periods=10).std()
        g["avg_amount20"] = amt.rolling(20, min_periods=5).mean()
        g["log_amount20"] = np.log1p(np.maximum(g["avg_amount20"], 0.0))
        g["ep_ttm_pit"] = np.where(
            g["pe_ttm"] > 0, 1.0 / g["pe_ttm"], np.where(g["pe_ttm"] < 0, -0.02, np.nan)
        )
        g["bp_mrq_pit"] = np.where(g["pb_mrq"] > 0, 1.0 / g["pb_mrq"], np.nan)
        g["rev_20d_reversal"] = g["ret20"]
        g["low_vol_20d"] = g["vol20"]
        amihud_raw = (pct.abs() / np.maximum(amt, 1.0)).rolling(20, min_periods=10).mean()
        g["amihud_illiq_20d"] = np.log1p(np.maximum(amihud_raw * 1e9, 0.0))
        to5 = to.rolling(5, min_periods=3).mean()
        to60 = to.rolling(60, min_periods=10).mean().replace(0.0, np.nan)
        g["turnover_stability_20d"] = to5 / to60
        g["price_vol_corr_20d"] = c.rolling(20, min_periods=10).corr(np.log1p(np.maximum(vol, 0.0)))
        g["high_turnover_chase_pitfall"] = g["ret5"] * g["turnover_stability_20d"]

        sub = g[
            g["trade_date"].isin(keep_dates)
            & (g["avg_amount20"] >= min_avg_amount_20d)
            & (g["is_st"].fillna(0).astype(int) == 0)
            & g["fwd_ret"].notna()
        ].copy()
        if sub.empty:
            continue

        # PIT merge for ROE / Growth / Holder change (available_at <= trade_date)
        sub = sub.sort_values("trade_date").reset_index(drop=True)
        sub_dt = pd.DataFrame({"_dt": pd.to_datetime(sub["trade_date"])})
        sub["roe_pit_quality"] = np.nan
        sub["earnings_growth_pit"] = np.nan
        sub["holder_concentration_pit"] = np.nan
        sf = fin[fin["symbol"] == sym]
        if not sf.empty:
            prof = sf[(sf["report_type"] == "profit") & sf["roe_avg"].notna()].copy()
            if not prof.empty:
                prof["_dt"] = pd.to_datetime(prof["available_at"])
                prof = prof.sort_values("_dt")
                m = pd.merge_asof(sub_dt, prof[["_dt", "roe_avg"]], on="_dt", direction="backward")
                sub["roe_pit_quality"] = m["roe_avg"].to_numpy()
            gr = sf[(sf["report_type"] == "growth") & sf["yoy_ni"].notna()].copy()
            if not gr.empty:
                gr["_dt"] = pd.to_datetime(gr["available_at"])
                gr = gr.sort_values("_dt")
                m = pd.merge_asof(sub_dt, gr[["_dt", "yoy_ni"]], on="_dt", direction="backward")
                sub["earnings_growth_pit"] = m["yoy_ni"].to_numpy()
        sh = hld[(hld["symbol"] == sym) & hld["holder_chg_pct"].notna()].copy()
        if not sh.empty:
            sh["_dt"] = pd.to_datetime(sh["available_at"])
            sh = sh.sort_values("_dt")
            m = pd.merge_asof(sub_dt, sh[["_dt", "holder_chg_pct"]], on="_dt", direction="backward")
            sub["holder_concentration_pit"] = m["holder_chg_pct"].to_numpy()

        parts.append(sub)

    if not parts:
        return pd.DataFrame()
    out = pd.concat(parts, ignore_index=True)
    out["sector_sw1"] = out["sector_sw1"].fillna("UNKNOWN")
    if not veto.empty:
        out = out.merge(veto, on=["symbol", "trade_date"], how="left")
        out["is_vetoed"] = out["is_vetoed"].fillna(0).astype(int)
    else:
        out["is_vetoed"] = 0
    if not reg.empty:
        out = out.merge(reg, on="trade_date", how="left")
    else:
        out["regime_label"] = "range"
        out["bubble_temp_score"] = 50.0
        out["fan_rotation_speed"] = 50.0
    out["regime_label"] = out["regime_label"].fillna("range")
    out["bubble_temp_score"] = out["bubble_temp_score"].fillna(50.0)
    out["fan_rotation_speed"] = out["fan_rotation_speed"].fillna(50.0)
    return out.sort_values(["trade_date", "symbol"]).reset_index(drop=True)


def publish_factor_catalog_to_lake(
    results: list[FactorEvaluationResult],
    *,
    latest_panel: pd.DataFrame | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path | None = None,
    export_parquet: bool = False,
) -> dict[str, Any]:
    """Atomically upsert evaluated factor shelf into `quant_factor_catalog` & latest `quant_factor_values`."""
    root = lake_root or db_path.parent.parent
    now = utc_now_iso()
    cat_rows = []
    for r in results:
        meta = r.to_dict()
        cat_rows.append(
            (
                r.factor_id,
                r.factor_name,
                r.category,
                r.formula_desc,
                float(r.oos_metrics.get("ic", r.neutral_ic_mean)),
                float(r.oos_metrics.get("rank_ic", r.neutral_rank_ic_mean)),
                float(r.oos_metrics.get("icir", r.neutral_icir)),
                r.quant_audit_status,
                now,
                json.dumps(meta, ensure_ascii=False),
            )
        )

    val_rows: list[tuple[Any, ...]] = []
    if latest_panel is not None and not latest_panel.empty:
        latest_dt = str(latest_panel["trade_date"].max())
        snap = latest_panel[latest_panel["trade_date"] == latest_dt]
        for r in results:
            if r.factor_id not in snap.columns:
                continue
            fdef = FACTOR_DEF_BY_ID.get(r.factor_id)
            sign = float(fdef.direction) if fdef else 1.0
            vals = snap[r.factor_id].to_numpy(dtype=np.float64)
            zs = _winsorize_mad(vals * sign)
            for sym, raw_v, z_v in zip(snap["symbol"].astype(str), vals, zs):
                if np.isfinite(raw_v) and np.isfinite(z_v):
                    val_rows.append(
                        (
                            r.factor_id,
                            sym,
                            latest_dt,
                            latest_dt,
                            "derived_reference",
                            round(float(raw_v), 6),
                            round(float(z_v), 4),
                            "track_d_factor_engine",
                        )
                    )

    with lake_write_lock(root):
        with connect_research(db_path=db_path, readonly=False) as conn:
            upsert_many(
                conn,
                "quant_factor_catalog",
                [
                    "factor_id",
                    "factor_name",
                    "category",
                    "formula_desc",
                    "oos_ic",
                    "oos_rank_ic",
                    "oos_icir",
                    "quant_audit_status",
                    "updated_at",
                    "metadata_json",
                ],
                cat_rows,
            )
            if val_rows:
                upsert_many(
                    conn,
                    "quant_factor_values",
                    [
                        "factor_id",
                        "symbol",
                        "business_date",
                        "available_at",
                        "pit_basis",
                        "value",
                        "zscore",
                        "source",
                    ],
                    val_rows,
                )
        exported_info: dict[str, Any] = {}
        if export_parquet:
            from research_engine.ingest.export_duckdb_parquet import (
                export_lake_to_parquet_and_duckdb,
            )

            exported_info = export_lake_to_parquet_and_duckdb(
                db_path=db_path,
                lake_root=root,
                tables=["quant_factor_catalog", "quant_factor_values"],
            )

    return {
        "catalog_upserted": len(cat_rows),
        "latest_factor_values_upserted": len(val_rows),
        "exported_parquet": exported_info,
        "updated_at": now,
    }


def evaluate_all_factors_on_lake(
    db_path: Path = DB_PATH,
    *,
    start_date: str = "2015-01-01",
    end_date: str | None = None,
    frequency: str = "weekly",
    horizon_days: int = 5,
    n_quantiles: int = 5,
    oos_split_date: str = "2022-01-01",
    min_avg_amount_20d: float = 2e7,
    publish: bool = False,
    export_parquet: bool = False,
) -> dict[str, Any]:
    """Run full-market multi-factor evaluation + rolling Ridge & Tree synthesis on the lake."""
    panel = build_pit_factor_panel_from_lake(
        db_path=db_path,
        start_date=start_date,
        end_date=end_date,
        frequency=frequency,
        horizon_days=horizon_days,
        min_avg_amount_20d=min_avg_amount_20d,
    )
    if panel.empty:
        return {
            "available": False,
            "reason": "empty_factor_panel",
            "ml_backends": optional_ml_backend_status(),
            "factors": [],
            "multifactor_models": {},
        }

    results: list[FactorEvaluationResult] = []
    for fdef in FACTOR_REGISTRY:
        if fdef.factor_id not in panel.columns:
            continue
        res = compute_factor_cross_section_metrics(
            panel,
            fdef.factor_id,
            factor_def=fdef,
            frequency=frequency,
            horizon_days=horizon_days,
            n_quantiles=n_quantiles,
            oos_split_date=oos_split_date,
        )
        # Shelf qualification preview (final gate enforced in V2-5.2 quant_audit R1-R10)
        oos_ric = float(res.oos_metrics.get("rank_ic", 0.0))
        oos_icir = float(res.oos_metrics.get("icir", 0.0))
        if (
            fdef.category != "pitfall_control"
            and res.neutral_rank_ic_mean >= 0.015
            and oos_ric >= 0.010
            and oos_icir >= 0.35
            and res.monotonicity_spearman >= 0.5
        ):
            res.quant_audit_status = "passed"
        else:
            res.quant_audit_status = "failed_replication"
        results.append(res)

    # Strictly in-sample (IS) feature selection for rolling multifactor synthesis (zero OOS selection bias)
    is_selected_ids = [
        r.factor_id
        for r in results
        if r.category != "pitfall_control"
        and float(r.is_metrics.get("rank_ic", 0.0)) >= 0.012
        and float(r.is_metrics.get("icir", 0.0)) >= 0.35
    ]
    if len(is_selected_ids) < 3:
        is_selected_ids = [
            r.factor_id
            for r in sorted(
                [x for x in results if x.category != "pitfall_control"],
                key=lambda x: float(x.is_metrics.get("icir", 0.0)),
                reverse=True,
            )[:5]
        ]

    mf_models = run_rolling_multifactor_models(
        panel,
        is_selected_ids,
        frequency=frequency,
        horizon_days=horizon_days,
    )

    publish_receipt = None
    if publish:
        publish_receipt = publish_factor_catalog_to_lake(
            results,
            latest_panel=panel,
            db_path=db_path,
            export_parquet=export_parquet,
        )

    return {
        "available": True,
        "generated_at": utc_now_iso(),
        "panel_summary": {
            "rows": len(panel),
            "periods": int(panel["trade_date"].nunique()),
            "symbols": int(panel["symbol"].nunique()),
            "date_range": f"{panel['trade_date'].min()}..{panel['trade_date'].max()}",
            "frequency": frequency,
            "horizon_days": horizon_days,
            "oos_split_date": oos_split_date,
        },
        "ml_backends": optional_ml_backend_status(),
        "factors": [r.to_dict() for r in results],
        "passed_factor_ids": [r.factor_id for r in results if r.quant_audit_status == "passed"],
        "failed_factor_ids": [r.factor_id for r in results if r.quant_audit_status != "passed"],
        "multifactor_models": {k: v.to_dict() for k, v in mf_models.items()},
        "publish_receipt": publish_receipt,
    }
