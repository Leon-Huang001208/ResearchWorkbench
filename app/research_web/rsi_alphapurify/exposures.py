"""Polars + NumPy factor correlation matrix & Fama-MacBeth return attribution engine."""

from __future__ import annotations

import logging
import math
import time
from typing import Any

import numpy as np
import polars as pl

logger = logging.getLogger(__name__)

_EPS = 1e-12


def _safe_corr_matrix(mat: np.ndarray) -> np.ndarray:
    """Compute correlation matrix robustly even when a column has zero variance."""
    n_cols = mat.shape[1]
    out = np.eye(n_cols, dtype=np.float64)
    if mat.shape[0] < 2:
        return out
    stds = np.std(mat, axis=0)
    means = np.mean(mat, axis=0)
    centered = mat - means
    for i in range(n_cols):
        for j in range(i + 1, n_cols):
            if stds[i] <= _EPS or stds[j] <= _EPS:
                val = 0.0
            else:
                val = float(
                    np.dot(centered[:, i], centered[:, j]) / (mat.shape[0] * stds[i] * stds[j])
                )
                val = max(-1.0, min(1.0, val))
            out[i, j] = val
            out[j, i] = val
    return out


def compute_factor_exposures(
    records: list[dict[str, Any]],
    *,
    factor_cols: list[str],
    return_col: str = "fwd_return",
    date_col: str = "date",
    standardize_factors: bool = True,
    mode: str = "custom",
) -> dict[str, Any]:
    """Compute Pearson & Spearman factor correlations and Fama-MacBeth return attribution."""
    t0 = time.perf_counter()
    if not isinstance(records, list) or len(records) == 0:
        raise ValueError("records 不能为空")
    if not isinstance(factor_cols, list) or len(factor_cols) == 0:
        raise ValueError("factor_cols 不能为空，需至少指定一个因子列")

    # Deduplicate while preserving order
    unique_factors: list[str] = list(dict.fromkeys(factor_cols))

    df = pl.DataFrame(records, infer_schema_length=max(len(records), 100))
    missing = [c for c in [date_col, return_col, *unique_factors] if c not in df.columns]
    if missing:
        raise ValueError(f"输入面板缺少字段: {', '.join(missing)}")

    cast_exprs = [pl.col(date_col).cast(pl.Utf8).alias(date_col)]
    for col_name in [return_col, *unique_factors]:
        cast_exprs.append(pl.col(col_name).cast(pl.Float64, strict=False).alias(col_name))

    clean_df = df.select(cast_exprs)
    finite_cond = pl.col(return_col).is_finite()
    for fcol in unique_factors:
        finite_cond = finite_cond & pl.col(fcol).is_finite()
    clean_df = clean_df.filter(finite_cond).sort(date_col)

    if clean_df.height < len(unique_factors) + 2:
        raise ValueError("有效样本数不足，无法计算因子相关性与 Fama-MacBeth 归因")

    # Pooled Pearson correlation matrix via Polars -> NumPy
    raw_mat = clean_df.select(unique_factors).to_numpy().astype(np.float64)
    pearson_mat = _safe_corr_matrix(raw_mat)

    # Pooled Spearman rank correlation matrix using Polars cross-sectional/pooled rank
    ranked_df = clean_df.select([pl.col(c).rank(method="average").alias(c) for c in unique_factors])
    rank_mat = ranked_df.to_numpy().astype(np.float64)
    spearman_mat = _safe_corr_matrix(rank_mat)

    # Cross-sectional Fama-MacBeth two-pass factor return attribution
    date_parts = clean_df.partition_by(date_col, maintain_order=True)
    n_factors = len(unique_factors)
    factor_ret_series: dict[str, list[float]] = {c: [] for c in unique_factors}
    intercept_series: list[float] = []
    r2_series: list[float] = []
    var_explained_share: dict[str, list[float]] = {c: [] for c in unique_factors}
    period_attributions: list[dict[str, Any]] = []

    for sub in date_parts:
        n_obs = sub.height
        if n_obs <= n_factors + 1:
            continue
        dt = str(sub.get_column(date_col)[0])
        y = sub.get_column(return_col).to_numpy().astype(np.float64)
        x = sub.select(unique_factors).to_numpy().astype(np.float64)

        if standardize_factors:
            means = np.mean(x, axis=0)
            stds = np.std(x, axis=0)
            stds = np.where(stds > _EPS, stds, 1.0)
            x_reg = (x - means) / stds
        else:
            x_reg = x

        x_design = np.column_stack([np.ones(n_obs, dtype=np.float64), x_reg])
        coef, *_ = np.linalg.lstsq(x_design, y, rcond=None)
        y_hat = x_design @ coef
        resid = y - y_hat

        ss_tot = float(np.sum((y - float(np.mean(y))) ** 2))
        ss_res = float(np.sum(resid**2))
        r2 = max(0.0, min(1.0, 1.0 - (ss_res / ss_tot))) if ss_tot > _EPS else 0.0

        alpha_t = float(coef[0])
        intercept_series.append(alpha_t)
        r2_series.append(r2)

        # Variance decomposition: Cov(y, b_k * x_k) / Var(y)
        period_row: dict[str, Any] = {
            "date": dt,
            "n_assets": n_obs,
            "r_squared": round(r2, 6),
            "residual_alpha": round(alpha_t, 6),
            "factor_returns": {},
        }
        y_c = y - float(np.mean(y))
        for k, fname in enumerate(unique_factors):
            f_ret = float(coef[k + 1])
            factor_ret_series[fname].append(f_ret)
            period_row["factor_returns"][fname] = round(f_ret, 6)
            contrib_vec = f_ret * x_reg[:, k]
            contrib_c = contrib_vec - float(np.mean(contrib_vec))
            v_share = float(np.dot(y_c, contrib_c) / ss_tot) if ss_tot > _EPS else 0.0
            var_explained_share[fname].append(v_share)

        period_attributions.append(period_row)

    n_periods = len(period_attributions)
    if n_periods == 0:
        raise ValueError("没有任何截面期具备足够观测值执行横截面回归归因")

    attribution_rows: list[dict[str, Any]] = []
    for fname in unique_factors:
        arr = np.array(factor_ret_series[fname], dtype=np.float64)
        mean_r = float(np.mean(arr))
        std_r = float(np.std(arr, ddof=1)) if n_periods > 1 else 0.0
        t_stat = (mean_r / (std_r / math.sqrt(float(n_periods)))) if std_r > _EPS else 0.0
        win_rate = float(np.mean(arr > 0.0))
        cum_comp = float(np.prod(np.maximum(1.0 + arr, 1e-6)) - 1.0)
        cum_add = float(np.sum(arr))
        mean_v_share = float(np.mean(var_explained_share[fname]))
        attribution_rows.append(
            {
                "factor": fname,
                "mean_factor_return": round(mean_r, 6),
                "std_factor_return": round(std_r, 6),
                "t_stat": round(t_stat, 4),
                "win_rate": round(win_rate, 4),
                "cumulative_contribution": round(cum_comp, 6),
                "additive_contribution": round(cum_add, 6),
                "variance_share": round(mean_v_share, 6),
            }
        )

    alpha_arr = np.array(intercept_series, dtype=np.float64)
    alpha_mean = float(np.mean(alpha_arr))
    alpha_std = float(np.std(alpha_arr, ddof=1)) if n_periods > 1 else 0.0
    alpha_t = (alpha_mean / (alpha_std / math.sqrt(float(n_periods)))) if alpha_std > _EPS else 0.0
    alpha_cum = float(np.prod(np.maximum(1.0 + alpha_arr, 1e-6)) - 1.0)
    avg_r2 = float(np.mean(r2_series))

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    logger.debug(
        "alphapurify_exposures_complete factors=%d periods=%d avg_r2=%.4f elapsed_ms=%.3f",
        n_factors,
        n_periods,
        avg_r2,
        elapsed_ms,
    )

    return {
        "engine": "polars",
        "polars_version": pl.__version__,
        "mode": mode,
        "factor_cols": unique_factors,
        "return_col": return_col,
        "standardize_factors": standardize_factors,
        "periods": n_periods,
        "total_observations": int(clean_df.height),
        "pearson_correlation": {
            "labels": unique_factors,
            "matrix": [[round(float(v), 6) for v in row] for row in pearson_mat],
        },
        "spearman_correlation": {
            "labels": unique_factors,
            "matrix": [[round(float(v), 6) for v in row] for row in spearman_mat],
        },
        "attribution": attribution_rows,
        "residual": {
            "mean_residual": round(alpha_mean, 6),
            "std_residual": round(alpha_std, 6),
            "t_stat": round(alpha_t, 4),
            "cumulative_residual": round(alpha_cum, 6),
            "avg_r_squared": round(avg_r2, 6),
            "unexplained_variance_ratio": round(max(0.0, 1.0 - avg_r2), 6),
        },
        "period_attributions": period_attributions,
        "elapsed_ms": elapsed_ms,
    }
