"""Vectorized Polars + NumPy factor purification engine (44 distinct methods across 5 families).

All cross-sectional methods execute strictly per-date (`date_col`) with zero lookahead.
All temporal smoothing / forward-fill methods execute strictly causally per-asset (`asset_col`)
ordered chronologically by `date_col`.
"""

from __future__ import annotations

import logging
import math
import time
from typing import Any

import numpy as np
import polars as pl

logger = logging.getLogger(__name__)

_EPS = 1e-12
_MAD_SCALE = 1.4826

PURIFICATION_FAMILIES: tuple[dict[str, str], ...] = (
    {"id": "winsorize", "label": "去极值 (Winsorize)", "scope": "cross_sectional"},
    {
        "id": "impute_clean",
        "label": "缺失值处理 (Impute & Clean)",
        "scope": "cross_sectional_or_causal",
    },
    {"id": "neutralize", "label": "中性化与正交 (Neutralize)", "scope": "cross_sectional"},
    {"id": "standardize", "label": "标准化与非线性变换 (Standardize)", "scope": "cross_sectional"},
    {
        "id": "temporal_smooth",
        "label": "时序平滑与差分 (Temporal Smooth)",
        "scope": "causal_per_asset",
    },
)

PURIFICATION_METHODS: tuple[dict[str, Any], ...] = (
    # ── 1. Winsorize (12 methods) ────────────────────────────────────────────
    {
        "id": "mad_3",
        "family": "winsorize",
        "label": "MAD 3× 去极值",
        "description": "按单日截面中位数 ± 3 × (1.4826 × MAD) 截断极端值",
        "requires": [],
    },
    {
        "id": "mad_5",
        "family": "winsorize",
        "label": "MAD 5× 去极值",
        "description": "按单日截面中位数 ± 5 × (1.4826 × MAD) 宽幅截断极端值",
        "requires": [],
    },
    {
        "id": "sigma_2",
        "family": "winsorize",
        "label": "2σ 均值标准差截断",
        "description": "按单日截面均值 ± 2.0 × 标准差截断",
        "requires": [],
    },
    {
        "id": "sigma_2_5",
        "family": "winsorize",
        "label": "2.5σ 均值标准差截断",
        "description": "按单日截面均值 ± 2.5 × 标准差截断",
        "requires": [],
    },
    {
        "id": "sigma_3",
        "family": "winsorize",
        "label": "3σ 均值标准差截断",
        "description": "按单日截面均值 ± 3.0 × 标准差截断",
        "requires": [],
    },
    {
        "id": "quantile_1_99",
        "family": "winsorize",
        "label": "分位数 1%–99% 截断",
        "description": "按单日截面 [1%, 99%] 分位数进行上下限缩尾",
        "requires": [],
    },
    {
        "id": "quantile_2_98",
        "family": "winsorize",
        "label": "分位数 2%–98% 截断",
        "description": "按单日截面 [2%, 98%] 分位数进行上下限缩尾",
        "requires": [],
    },
    {
        "id": "quantile_5_95",
        "family": "winsorize",
        "label": "分位数 5%–95% 截断",
        "description": "按单日截面 [5%, 95%] 分位数进行强缩尾",
        "requires": [],
    },
    {
        "id": "iqr_1_5",
        "family": "winsorize",
        "label": "IQR 1.5× 箱线图缩尾",
        "description": "按单日截面 [Q25 − 1.5·IQR, Q75 + 1.5·IQR] 截断",
        "requires": [],
    },
    {
        "id": "iqr_3_0",
        "family": "winsorize",
        "label": "IQR 3.0× 远端缩尾",
        "description": "按单日截面 [Q25 − 3.0·IQR, Q75 + 3.0·IQR] 截断远端异常点",
        "requires": [],
    },
    {
        "id": "huber_clip",
        "family": "winsorize",
        "label": "Huber M-估计稳健截断",
        "description": "迭代求单日 Huber 稳健中心 μ_H 与尺度 σ_H（δ=1.345），按 μ_H ± 2.5σ_H 截断",
        "requires": [],
    },
    {
        "id": "symmetric_cap_99",
        "family": "winsorize",
        "label": "99% 对称绝对偏离封顶",
        "description": "以单日 |x − median| 的 99% 分位作为对称半宽封顶",
        "requires": [],
    },
    # ── 2. Impute & Clean (6 methods) ────────────────────────────────────────
    {
        "id": "drop_nulls",
        "family": "impute_clean",
        "label": "剔除缺失行",
        "description": "过滤因子值为空或非有限值的样本行",
        "requires": [],
    },
    {
        "id": "fill_cross_median",
        "family": "impute_clean",
        "label": "截面中位数填充",
        "description": "使用同日横截面有效因子中位数填补缺失值",
        "requires": [],
    },
    {
        "id": "fill_cross_mean",
        "family": "impute_clean",
        "label": "截面均值填充",
        "description": "使用同日横截面有效因子均值填补缺失值",
        "requires": [],
    },
    {
        "id": "fill_industry_median",
        "family": "impute_clean",
        "label": "行业中位数填充",
        "description": "优先使用同日同行业中位数填补，缺失行业时回退同日截面中位数",
        "requires": ["industry"],
    },
    {
        "id": "fill_zero",
        "family": "impute_clean",
        "label": "零值填充",
        "description": "将缺失或非有限因子值填充为 0.0",
        "requires": [],
    },
    {
        "id": "ffill_by_asset",
        "family": "impute_clean",
        "label": "个股因果前向填充",
        "description": "按个股时间升序仅使用历史已观测值前向填充（严格零前视）",
        "requires": ["asset"],
    },
    # ── 3. Neutralize (10 methods) ───────────────────────────────────────────
    {
        "id": "industry_demean",
        "family": "neutralize",
        "label": "行业去均值",
        "description": "按单日同行业减去行业截面均值",
        "requires": ["industry"],
    },
    {
        "id": "industry_zscore",
        "family": "neutralize",
        "label": "行业内 Z-Score",
        "description": "按单日同行业进行均值归零与标准差归一化",
        "requires": ["industry"],
    },
    {
        "id": "mcap_ols",
        "family": "neutralize",
        "label": "市值线性 OLS 中性化",
        "description": "单日截面因子对 [1, market_cap] 回归取残差",
        "requires": ["market_cap"],
    },
    {
        "id": "log_mcap_ols",
        "family": "neutralize",
        "label": "对数市值 OLS 中性化",
        "description": "单日截面因子对 [1, ln(market_cap)] 回归取残差",
        "requires": ["market_cap"],
    },
    {
        "id": "industry_mcap_ols",
        "family": "neutralize",
        "label": "行业 + 对数市值 OLS 中性化",
        "description": "单日截面因子对行业哑变量与 ln(market_cap) 联合 OLS 回归取残差",
        "requires": ["industry", "market_cap"],
    },
    {
        "id": "industry_mcap_wls",
        "family": "neutralize",
        "label": "行业 + 对数市值 WLS 市值加权中性化",
        "description": "以 sqrt(market_cap) 为权重执行行业 + 对数市值加权最小二乘取残差",
        "requires": ["industry", "market_cap"],
    },
    {
        "id": "style_multi_ols",
        "family": "neutralize",
        "label": "多风格因子 OLS 中性化",
        "description": "单日截面因子对 ln(market_cap) 与风格暴露列联合 OLS 回归取残差",
        "requires": ["market_cap"],
    },
    {
        "id": "ridge_neutralize",
        "family": "neutralize",
        "label": "岭回归 (Ridge L2) 稳健中性化",
        "description": "对标准化行业/市值/风格风险矩阵施加 L2 正则 (α=1.0) 抑制共线性后取残差",
        "requires": ["industry", "market_cap"],
    },
    {
        "id": "lasso_soft_neutralize",
        "family": "neutralize",
        "label": "Lasso (L1) 稀疏软阈值中性化",
        "description": "坐标下降 L1 稀疏回归 (α=0.05) 剥离显著风险暴露后取残差",
        "requires": ["industry", "market_cap"],
    },
    {
        "id": "pca_orthogonalize",
        "family": "neutralize",
        "label": "PCA 主成分正交化",
        "description": "提取单日风险暴露矩阵前 k=3 主成分并对因子做正交投影去相关",
        "requires": ["industry", "market_cap"],
    },
    # ── 4. Standardize (10 methods) ──────────────────────────────────────────
    {
        "id": "zscore",
        "family": "standardize",
        "label": "截面 Z-Score 标准化",
        "description": "单日截面 (x − mean) / std",
        "requires": [],
    },
    {
        "id": "robust_zscore",
        "family": "standardize",
        "label": "稳健 MAD Z-Score",
        "description": "单日截面 (x − median) / (1.4826 × MAD)",
        "requires": [],
    },
    {
        "id": "rank_uniform",
        "family": "standardize",
        "label": "秩均匀分布变换 [0, 1]",
        "description": "按单日截面平均秩映射至均匀分位 (rank − 0.5) / N",
        "requires": [],
    },
    {
        "id": "rank_gauss",
        "family": "standardize",
        "label": "秩高斯正态化 (RankGauss)",
        "description": "将单日截面均匀秩经 Φ⁻¹ 逆正态映射为标准正态分布",
        "requires": [],
    },
    {
        "id": "minmax_0_1",
        "family": "standardize",
        "label": "Min-Max 归一化 [0, 1]",
        "description": "单日截面线性放缩至 [0, 1]",
        "requires": [],
    },
    {
        "id": "minmax_neg1_1",
        "family": "standardize",
        "label": "对称 Min-Max [-1, 1]",
        "description": "单日截面线性放缩至 [-1, 1]",
        "requires": [],
    },
    {
        "id": "cross_demean",
        "family": "standardize",
        "label": "截面去均值",
        "description": "单日截面减去均值，保持原始量纲",
        "requires": [],
    },
    {
        "id": "cross_l2_norm",
        "family": "standardize",
        "label": "截面 L2 单位范数归一化",
        "description": "单日截面向量除以其 L2 范数 sqrt(Σx²)",
        "requires": [],
    },
    {
        "id": "signed_log1p",
        "family": "standardize",
        "label": "保号对数压缩 sign(x)·ln(1+|x|)",
        "description": "平滑压缩厚尾因子并保留符号与零点",
        "requires": [],
    },
    {
        "id": "tanh_squash",
        "family": "standardize",
        "label": "双曲正切柔压 tanh(z/2)",
        "description": "对单日截面 Z-Score 施加 tanh(z/2) 映射至 (-1, 1)",
        "requires": [],
    },
    # ── 5. Temporal Smooth (6 methods) ───────────────────────────────────────
    {
        "id": "ema_3",
        "family": "temporal_smooth",
        "label": "个股 EMA-3 指数平滑",
        "description": "按个股时间升序计算 3 期因果指数移动平均",
        "requires": ["asset"],
    },
    {
        "id": "ema_5",
        "family": "temporal_smooth",
        "label": "个股 EMA-5 指数平滑",
        "description": "按个股时间升序计算 5 期因果指数移动平均",
        "requires": ["asset"],
    },
    {
        "id": "ema_10",
        "family": "temporal_smooth",
        "label": "个股 EMA-10 指数平滑",
        "description": "按个股时间升序计算 10 期因果指数移动平均",
        "requires": ["asset"],
    },
    {
        "id": "sma_5",
        "family": "temporal_smooth",
        "label": "个股 SMA-5 滚动均值",
        "description": "按个股时间升序计算 5 期因果简单移动平均",
        "requires": ["asset"],
    },
    {
        "id": "linear_decay_5",
        "family": "temporal_smooth",
        "label": "个股 5 期线性衰减加权",
        "description": "按个股近 5 期历史施加 [1, 2, 3, 4, 5] 线性递增权重（零前视）",
        "requires": ["asset"],
    },
    {
        "id": "diff_1",
        "family": "temporal_smooth",
        "label": "个股一阶差分 (Δ1)",
        "description": "计算个股当期与上一期因子变化量 x_t − x_{t-1}",
        "requires": ["asset"],
    },
)

_METHOD_REGISTRY: dict[str, dict[str, Any]] = {m["id"]: m for m in PURIFICATION_METHODS}


def list_purification_methods() -> list[dict[str, Any]]:
    """Return catalog of all 44 implemented factor purification methods."""
    return [dict(m) for m in PURIFICATION_METHODS]


def _norm_ppf(p: np.ndarray) -> np.ndarray:
    """Vectorized Acklam rational approximation of standard normal inverse CDF (error < 1.15e-9)."""
    u = np.clip(np.asarray(p, dtype=np.float64), 1e-9, 1.0 - 1e-9)
    a = np.array(
        [
            -3.969683028665376e01,
            2.209460984245205e02,
            -2.759285104469687e02,
            1.383577518672690e02,
            -3.066479806614716e01,
            2.506628277459239e00,
        ],
        dtype=np.float64,
    )
    b = np.array(
        [
            -5.447609879822406e01,
            1.615858368580409e02,
            -1.556989798598866e02,
            6.680131188771972e01,
            -1.328068155288572e01,
        ],
        dtype=np.float64,
    )
    c = np.array(
        [
            -7.784894002430293e-03,
            -3.223964580411365e-01,
            -2.400758277161838e00,
            -2.549732539343734e00,
            4.374664141464968e00,
            2.938163982698783e00,
        ],
        dtype=np.float64,
    )
    d = np.array(
        [
            7.784695709041462e-03,
            3.224671290700398e-01,
            2.445134137142996e00,
            3.754408661907416e00,
        ],
        dtype=np.float64,
    )
    plow = 0.02425
    phigh = 1.0 - plow
    out = np.empty_like(u)

    low_mask = u < plow
    if np.any(low_mask):
        q = np.sqrt(-2.0 * np.log(u[low_mask]))
        out[low_mask] = (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )

    mid_mask = (u >= plow) & (u <= phigh)
    if np.any(mid_mask):
        q = u[mid_mask] - 0.5
        r = q * q
        out[mid_mask] = (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
        ) / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)

    high_mask = u > phigh
    if np.any(high_mask):
        q = np.sqrt(-2.0 * np.log(1.0 - u[high_mask]))
        out[high_mask] = -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0
        )
    return out


def _compute_distribution_stats(df: pl.DataFrame, factor_col: str) -> dict[str, Any]:
    """Compute distribution diagnostics on a Polars DataFrame column."""
    total_rows = df.height
    if total_rows == 0 or factor_col not in df.columns:
        return {
            "row_count": total_rows,
            "valid_count": 0,
            "null_count": total_rows,
            "mean": None,
            "std": None,
            "median": None,
            "skew": None,
            "min": None,
            "max": None,
        }
    series = df.get_column(factor_col).cast(pl.Float64)
    finite_series = series.filter(series.is_finite())
    valid_count = int(finite_series.len())
    null_count = int(total_rows - valid_count)
    if valid_count == 0:
        return {
            "row_count": total_rows,
            "valid_count": 0,
            "null_count": null_count,
            "mean": None,
            "std": None,
            "median": None,
            "skew": None,
            "min": None,
            "max": None,
        }
    arr = finite_series.to_numpy()
    mean_val = float(np.mean(arr))
    std_val = float(np.std(arr, ddof=1)) if valid_count > 1 else 0.0
    median_val = float(np.median(arr))
    min_val = float(np.min(arr))
    max_val = float(np.max(arr))
    if valid_count >= 3 and std_val > _EPS:
        centered = (arr - mean_val) / std_val
        skew_val = float(np.mean(centered**3))
    else:
        skew_val = 0.0
    return {
        "row_count": total_rows,
        "valid_count": valid_count,
        "null_count": null_count,
        "mean": round(mean_val, 6),
        "std": round(std_val, 6),
        "median": round(median_val, 6),
        "skew": round(skew_val, 6),
        "min": round(min_val, 6),
        "max": round(max_val, 6),
    }


def _apply_huber_clip_group(values: np.ndarray) -> np.ndarray:
    """Iterative Huber M-estimator clipping for one cross-section."""
    out = values.copy()
    mask = np.isfinite(out)
    if int(np.sum(mask)) < 3:
        return out
    x = out[mask]
    med = float(np.median(x))
    mad = float(np.median(np.abs(x - med)))
    scale = _MAD_SCALE * mad
    if scale <= _EPS:
        scale = float(np.std(x, ddof=0))
    if scale <= _EPS:
        return out
    delta = 1.345
    mu = med
    for _ in range(10):
        resid = (x - mu) / scale
        abs_r = np.abs(resid)
        weights = np.where(abs_r <= delta, 1.0, delta / np.maximum(abs_r, _EPS))
        w_sum = float(np.sum(weights))
        if w_sum <= _EPS:
            break
        mu = float(np.sum(weights * x) / w_sum)
    lo = mu - 2.5 * scale
    hi = mu + 2.5 * scale
    out[mask] = np.clip(x, lo, hi)
    return out


def _build_design_matrix(
    sub: pl.DataFrame,
    mask: np.ndarray,
    *,
    include_industry: bool,
    include_mcap: bool,
    log_mcap: bool,
    include_styles: bool,
    industry_col: str,
    mcap_col: str,
    style_cols: list[str],
) -> np.ndarray:
    """Build cross-sectional risk design matrix (without intercept) on masked finite rows."""
    n_valid = int(np.sum(mask))
    cols: list[np.ndarray] = []

    if include_mcap and mcap_col in sub.columns:
        raw_mcap = sub.get_column(mcap_col).cast(pl.Float64, strict=False).to_numpy()[mask]
        finite_mcap = np.isfinite(raw_mcap) & (raw_mcap > 0.0)
        if np.any(finite_mcap):
            fill_val = float(np.median(raw_mcap[finite_mcap]))
            clean_mcap = np.where(finite_mcap, raw_mcap, fill_val)
            mcap_feat = np.log(np.maximum(clean_mcap, 1e-6)) if log_mcap else clean_mcap
            if float(np.std(mcap_feat)) > _EPS:
                cols.append(mcap_feat)

    if include_industry and industry_col in sub.columns:
        ind_vals = (
            sub.get_column(industry_col).cast(pl.Utf8, strict=False).fill_null("__UNK__").to_list()
        )
        masked_ind = [ind_vals[i] for i in range(len(ind_vals)) if mask[i]]
        unique_ind = sorted(set(masked_ind))
        if len(unique_ind) >= 2:
            # Drop first category to avoid collinearity with intercept
            for cat in unique_ind[1:]:
                indicator = np.array(
                    [1.0 if v == cat else 0.0 for v in masked_ind], dtype=np.float64
                )
                if float(np.sum(indicator)) > 0.0:
                    cols.append(indicator)

    if include_styles:
        for scol in style_cols:
            if scol in sub.columns:
                raw_s = sub.get_column(scol).cast(pl.Float64, strict=False).to_numpy()[mask]
                finite_s = np.isfinite(raw_s)
                if np.any(finite_s):
                    med_s = float(np.median(raw_s[finite_s]))
                    clean_s = np.where(finite_s, raw_s, med_s)
                    if float(np.std(clean_s)) > _EPS:
                        cols.append(clean_s)

    if not cols:
        return np.empty((n_valid, 0), dtype=np.float64)
    return np.column_stack(cols)


def _standardize_columns(x_mat: np.ndarray) -> np.ndarray:
    """Zero-mean unit-variance column scaling with constant-column protection."""
    if x_mat.shape[1] == 0:
        return x_mat
    means = np.mean(x_mat, axis=0)
    stds = np.std(x_mat, axis=0)
    stds = np.where(stds > _EPS, stds, 1.0)
    return (x_mat - means) / stds


def _lasso_coordinate_descent(
    x_std: np.ndarray, y_centered: np.ndarray, alpha: float = 0.05
) -> np.ndarray:
    """Coordinate-descent L1 Lasso returning regression coefficients."""
    n_obs, n_feat = x_std.shape
    if n_feat == 0 or n_obs == 0:
        return np.zeros(n_feat, dtype=np.float64)
    beta = np.zeros(n_feat, dtype=np.float64)
    resid = y_centered.copy()
    col_norms = np.sum(x_std * x_std, axis=0) / float(n_obs)
    for _ in range(100):
        max_delta = 0.0
        for j in range(n_feat):
            denom = float(col_norms[j])
            if denom <= _EPS:
                continue
            xj = x_std[:, j]
            old_b = float(beta[j])
            resid += xj * old_b
            rho = float(np.dot(xj, resid)) / float(n_obs)
            if rho > alpha:
                new_b = (rho - alpha) / denom
            elif rho < -alpha:
                new_b = (rho + alpha) / denom
            else:
                new_b = 0.0
            beta[j] = new_b
            resid -= xj * new_b
            delta = abs(new_b - old_b)
            max_delta = max(max_delta, delta)
        if max_delta < 1e-7:
            break
    return beta


def _apply_neutralize_group(
    sub: pl.DataFrame,
    method: str,
    *,
    factor_col: str,
    industry_col: str,
    mcap_col: str,
    style_cols: list[str],
) -> np.ndarray:
    """Apply cross-sectional neutralization method on a single date partition."""
    y_all = sub.get_column(factor_col).cast(pl.Float64, strict=False).to_numpy().copy()
    mask = np.isfinite(y_all)
    n_valid = int(np.sum(mask))
    if n_valid < 3:
        return y_all
    y = y_all[mask]

    if method == "mcap_ols":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=False,
            include_mcap=True,
            log_mcap=False,
            include_styles=False,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        x_design = np.column_stack([np.ones(n_valid), _standardize_columns(x_mat)])
        coef, *_ = np.linalg.lstsq(x_design, y, rcond=None)
        y_all[mask] = y - x_design @ coef
        return y_all

    if method == "log_mcap_ols":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=False,
            include_mcap=True,
            log_mcap=True,
            include_styles=False,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        x_design = np.column_stack([np.ones(n_valid), _standardize_columns(x_mat)])
        coef, *_ = np.linalg.lstsq(x_design, y, rcond=None)
        y_all[mask] = y - x_design @ coef
        return y_all

    if method == "industry_mcap_ols":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=True,
            include_mcap=True,
            log_mcap=True,
            include_styles=False,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        x_design = np.column_stack([np.ones(n_valid), x_mat])
        coef, *_ = np.linalg.lstsq(x_design, y, rcond=None)
        y_all[mask] = y - x_design @ coef
        return y_all

    if method == "industry_mcap_wls":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=True,
            include_mcap=True,
            log_mcap=True,
            include_styles=False,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        if mcap_col in sub.columns:
            raw_mcap = sub.get_column(mcap_col).cast(pl.Float64, strict=False).to_numpy()[mask]
            finite_mcap = np.isfinite(raw_mcap) & (raw_mcap > 0.0)
            med_mcap = float(np.median(raw_mcap[finite_mcap])) if np.any(finite_mcap) else 1.0
            clean_mcap = np.where(finite_mcap, raw_mcap, med_mcap)
            weights = np.sqrt(np.maximum(clean_mcap, 1e-6))
        else:
            weights = np.ones(n_valid, dtype=np.float64)
        sqrt_w = np.sqrt(weights)
        x_design = np.column_stack([np.ones(n_valid), x_mat])
        coef, *_ = np.linalg.lstsq(x_design * sqrt_w[:, None], y * sqrt_w, rcond=None)
        y_all[mask] = y - x_design @ coef
        return y_all

    if method == "style_multi_ols":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=not bool(style_cols),
            include_mcap=True,
            log_mcap=True,
            include_styles=True,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        x_design = np.column_stack([np.ones(n_valid), _standardize_columns(x_mat)])
        coef, *_ = np.linalg.lstsq(x_design, y, rcond=None)
        y_all[mask] = y - x_design @ coef
        return y_all

    if method == "ridge_neutralize":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=True,
            include_mcap=True,
            log_mcap=True,
            include_styles=True,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        x_std = _standardize_columns(x_mat)
        y_mean = float(np.mean(y))
        y_c = y - y_mean
        alpha = 1.0
        gram = x_std.T @ x_std + alpha * np.eye(x_std.shape[1], dtype=np.float64)
        coef = np.linalg.solve(gram, x_std.T @ y_c)
        y_all[mask] = y_c - x_std @ coef
        return y_all

    if method == "lasso_soft_neutralize":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=True,
            include_mcap=True,
            log_mcap=True,
            include_styles=True,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        x_std = _standardize_columns(x_mat)
        y_c = y - float(np.mean(y))
        coef = _lasso_coordinate_descent(x_std, y_c, alpha=0.05)
        y_all[mask] = y_c - x_std @ coef
        return y_all

    if method == "pca_orthogonalize":
        x_mat = _build_design_matrix(
            sub,
            mask,
            include_industry=True,
            include_mcap=True,
            log_mcap=True,
            include_styles=True,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=style_cols,
        )
        if x_mat.shape[1] == 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        x_std = _standardize_columns(x_mat)
        u_mat, s_vals, _ = np.linalg.svd(x_std, full_matrices=False)
        nonzero_k = int(np.sum(s_vals > 1e-8))
        k = min(3, nonzero_k, max(1, n_valid - 2))
        if k <= 0:
            y_all[mask] = y - float(np.mean(y))
            return y_all
        basis = u_mat[:, :k]
        y_c = y - float(np.mean(y))
        proj = basis @ (basis.T @ y_c)
        y_all[mask] = y_c - proj
        return y_all

    raise ValueError(f"Unsupported neutralize method: {method}")


def _apply_date_numpy_transform(
    df: pl.DataFrame,
    date_col: str,
    factor_col: str,
    fn: Any,
) -> pl.DataFrame:
    """Partition DataFrame strictly by date_col (preserving exact row order) and apply fn(sub) -> np.ndarray."""
    indexed = df.with_row_index("__row_idx__")
    parts = indexed.partition_by(date_col, maintain_order=True)
    updated_parts: list[pl.DataFrame] = []
    for sub in parts:
        new_vals = np.asarray(fn(sub), dtype=np.float64)
        # Convert NaN/inf back to Polars null
        clean_list: list[float | None] = [
            float(v) if math.isfinite(float(v)) else None for v in new_vals
        ]
        updated_parts.append(
            sub.with_columns(pl.Series(name=factor_col, values=clean_list, dtype=pl.Float64))
        )
    if not updated_parts:
        return df
    combined = pl.concat(updated_parts, how="vertical").sort("__row_idx__").drop("__row_idx__")
    return combined


def _apply_single_step(
    df: pl.DataFrame,
    step: str,
    *,
    factor_col: str,
    date_col: str,
    asset_col: str,
    industry_col: str,
    mcap_col: str,
    style_cols: list[str],
) -> tuple[pl.DataFrame, int]:
    """Execute one validated purification step on Polars DataFrame; return (df, clipped_count)."""
    col = pl.col(factor_col)
    before_arr = df.get_column(factor_col).cast(pl.Float64, strict=False).to_numpy()
    method_meta = _METHOD_REGISTRY[step]
    family = method_meta["family"]

    # ── 1. Winsorize ─────────────────────────────────────────────────────────
    if step in ("mad_3", "mad_5"):
        k = 3.0 if step == "mad_3" else 5.0
        med_expr = col.median().over(date_col)
        mad_expr = (col - med_expr).abs().median().over(date_col) * _MAD_SCALE
        lo_expr = med_expr - k * mad_expr
        hi_expr = med_expr + k * mad_expr
        out_df = df.with_columns(
            pl.when(col.is_null() | mad_expr.is_null() | (mad_expr <= _EPS))
            .then(col)
            .otherwise(col.clip(lo_expr, hi_expr))
            .alias(factor_col)
        )
    elif step in ("sigma_2", "sigma_2_5", "sigma_3"):
        k = {"sigma_2": 2.0, "sigma_2_5": 2.5, "sigma_3": 3.0}[step]
        mean_expr = col.mean().over(date_col)
        std_expr = col.std().over(date_col)
        lo_expr = mean_expr - k * std_expr
        hi_expr = mean_expr + k * std_expr
        out_df = df.with_columns(
            pl.when(col.is_null() | std_expr.is_null() | (std_expr <= _EPS))
            .then(col)
            .otherwise(col.clip(lo_expr, hi_expr))
            .alias(factor_col)
        )
    elif step in ("quantile_1_99", "quantile_2_98", "quantile_5_95"):
        q_lo, q_hi = {
            "quantile_1_99": (0.01, 0.99),
            "quantile_2_98": (0.02, 0.98),
            "quantile_5_95": (0.05, 0.95),
        }[step]
        lo_expr = col.quantile(q_lo, interpolation="linear").over(date_col)
        hi_expr = col.quantile(q_hi, interpolation="linear").over(date_col)
        out_df = df.with_columns(
            pl.when(col.is_null() | lo_expr.is_null() | hi_expr.is_null())
            .then(col)
            .otherwise(col.clip(lo_expr, hi_expr))
            .alias(factor_col)
        )
    elif step in ("iqr_1_5", "iqr_3_0"):
        k = 1.5 if step == "iqr_1_5" else 3.0
        q25 = col.quantile(0.25, interpolation="linear").over(date_col)
        q75 = col.quantile(0.75, interpolation="linear").over(date_col)
        iqr = q75 - q25
        lo_expr = q25 - k * iqr
        hi_expr = q75 + k * iqr
        out_df = df.with_columns(
            pl.when(col.is_null() | iqr.is_null() | (iqr <= _EPS))
            .then(col)
            .otherwise(col.clip(lo_expr, hi_expr))
            .alias(factor_col)
        )
    elif step == "huber_clip":
        out_df = _apply_date_numpy_transform(
            df,
            date_col,
            factor_col,
            lambda sub: _apply_huber_clip_group(
                sub.get_column(factor_col).cast(pl.Float64, strict=False).to_numpy()
            ),
        )
    elif step == "symmetric_cap_99":
        med_expr = col.median().over(date_col)
        cap_expr = (col - med_expr).abs().quantile(0.99, interpolation="linear").over(date_col)
        lo_expr = med_expr - cap_expr
        hi_expr = med_expr + cap_expr
        out_df = df.with_columns(
            pl.when(col.is_null() | cap_expr.is_null() | (cap_expr <= _EPS))
            .then(col)
            .otherwise(col.clip(lo_expr, hi_expr))
            .alias(factor_col)
        )

    # ── 2. Impute & Clean ────────────────────────────────────────────────────
    elif step == "drop_nulls":
        out_df = df.filter(col.is_not_null() & col.is_finite())
    elif step == "fill_cross_median":
        out_df = df.with_columns(col.fill_null(col.median().over(date_col)).alias(factor_col))
    elif step == "fill_cross_mean":
        out_df = df.with_columns(col.fill_null(col.mean().over(date_col)).alias(factor_col))
    elif step == "fill_industry_median":
        if industry_col in df.columns:
            ind_med = col.median().over([date_col, industry_col])
            cross_med = col.median().over(date_col)
            out_df = df.with_columns(col.fill_null(ind_med).fill_null(cross_med).alias(factor_col))
        else:
            out_df = df.with_columns(col.fill_null(col.median().over(date_col)).alias(factor_col))
    elif step == "fill_zero":
        out_df = df.with_columns(col.fill_null(0.0).alias(factor_col))
    elif step == "ffill_by_asset":
        if asset_col in df.columns:
            out_df = (
                df.with_row_index("__row_idx__")
                .sort([asset_col, date_col, "__row_idx__"])
                .with_columns(col.forward_fill().over(asset_col).alias(factor_col))
                .sort("__row_idx__")
                .drop("__row_idx__")
            )
        else:
            out_df = df

    # ── 3. Neutralize ────────────────────────────────────────────────────────
    elif step == "industry_demean":
        if industry_col in df.columns:
            out_df = df.with_columns(
                (col - col.mean().over([date_col, industry_col])).alias(factor_col)
            )
        else:
            out_df = df.with_columns((col - col.mean().over(date_col)).alias(factor_col))
    elif step == "industry_zscore":
        group_keys: list[str] = (
            [date_col, industry_col] if industry_col in df.columns else [date_col]
        )
        mean_e = col.mean().over(group_keys)
        std_e = col.std().over(group_keys)
        out_df = df.with_columns(
            pl.when(col.is_null())
            .then(None)
            .when(std_e.is_null() | (std_e <= _EPS))
            .then(0.0)
            .otherwise((col - mean_e) / std_e)
            .alias(factor_col)
        )
    elif step in (
        "mcap_ols",
        "log_mcap_ols",
        "industry_mcap_ols",
        "industry_mcap_wls",
        "style_multi_ols",
        "ridge_neutralize",
        "lasso_soft_neutralize",
        "pca_orthogonalize",
    ):
        out_df = _apply_date_numpy_transform(
            df,
            date_col,
            factor_col,
            lambda sub: _apply_neutralize_group(
                sub,
                step,
                factor_col=factor_col,
                industry_col=industry_col,
                mcap_col=mcap_col,
                style_cols=style_cols,
            ),
        )

    # ── 4. Standardize ───────────────────────────────────────────────────────
    elif step == "zscore":
        mean_e = col.mean().over(date_col)
        std_e = col.std().over(date_col)
        out_df = df.with_columns(
            pl.when(col.is_null())
            .then(None)
            .when(std_e.is_null() | (std_e <= _EPS))
            .then(0.0)
            .otherwise((col - mean_e) / std_e)
            .alias(factor_col)
        )
    elif step == "robust_zscore":
        med_e = col.median().over(date_col)
        mad_e = (col - med_e).abs().median().over(date_col) * _MAD_SCALE
        std_e = col.std().over(date_col)
        denom_e = pl.when(mad_e > _EPS).then(mad_e).otherwise(std_e)
        out_df = df.with_columns(
            pl.when(col.is_null())
            .then(None)
            .when(denom_e.is_null() | (denom_e <= _EPS))
            .then(0.0)
            .otherwise((col - med_e) / denom_e)
            .alias(factor_col)
        )
    elif step == "rank_uniform":
        rk = col.rank(method="average").over(date_col)
        cnt = col.count().over(date_col).cast(pl.Float64)
        out_df = df.with_columns(
            pl.when(col.is_null() | (cnt <= 0.0))
            .then(None)
            .otherwise((rk - 0.5) / cnt)
            .alias(factor_col)
        )
    elif step == "rank_gauss":
        rk = col.rank(method="average").over(date_col)
        cnt = col.count().over(date_col).cast(pl.Float64)
        u_df = df.with_columns(
            pl.when(col.is_null() | (cnt <= 0.0))
            .then(None)
            .otherwise((rk - 0.5) / cnt)
            .alias("__u_rank__")
        )
        u_arr = u_df.get_column("__u_rank__").cast(pl.Float64, strict=False).to_numpy()
        valid_mask = np.isfinite(u_arr)
        gauss_vals: list[float | None] = [None] * len(u_arr)
        if np.any(valid_mask):
            mapped = _norm_ppf(u_arr[valid_mask])
            valid_indices = np.flatnonzero(valid_mask)
            for idx_pos, g_val in zip(valid_indices, mapped, strict=False):
                gauss_vals[int(idx_pos)] = float(g_val)
        out_df = df.with_columns(pl.Series(name=factor_col, values=gauss_vals, dtype=pl.Float64))
    elif step == "minmax_0_1":
        lo_e = col.min().over(date_col)
        hi_e = col.max().over(date_col)
        span_e = hi_e - lo_e
        out_df = df.with_columns(
            pl.when(col.is_null())
            .then(None)
            .when(span_e.is_null() | (span_e <= _EPS))
            .then(0.5)
            .otherwise((col - lo_e) / span_e)
            .alias(factor_col)
        )
    elif step == "minmax_neg1_1":
        lo_e = col.min().over(date_col)
        hi_e = col.max().over(date_col)
        span_e = hi_e - lo_e
        out_df = df.with_columns(
            pl.when(col.is_null())
            .then(None)
            .when(span_e.is_null() | (span_e <= _EPS))
            .then(0.0)
            .otherwise(2.0 * (col - lo_e) / span_e - 1.0)
            .alias(factor_col)
        )
    elif step == "cross_demean":
        out_df = df.with_columns((col - col.mean().over(date_col)).alias(factor_col))
    elif step == "cross_l2_norm":
        l2_e = (col * col).sum().over(date_col).sqrt()
        out_df = df.with_columns(
            pl.when(col.is_null())
            .then(None)
            .when(l2_e.is_null() | (l2_e <= _EPS))
            .then(0.0)
            .otherwise(col / l2_e)
            .alias(factor_col)
        )
    elif step == "signed_log1p":
        out_df = df.with_columns(
            pl.when(col.is_null())
            .then(None)
            .otherwise(col.sign() * col.abs().log1p())
            .alias(factor_col)
        )
    elif step == "tanh_squash":
        mean_e = col.mean().over(date_col)
        std_e = col.std().over(date_col)
        z_e = pl.when(std_e.is_null() | (std_e <= _EPS)).then(0.0).otherwise((col - mean_e) / std_e)
        out_df = df.with_columns(
            pl.when(col.is_null()).then(None).otherwise((z_e / 2.0).tanh()).alias(factor_col)
        )

    # ── 5. Temporal Smooth (strictly causal per asset) ───────────────────────
    elif step in ("ema_3", "ema_5", "ema_10"):
        span = {"ema_3": 3, "ema_5": 5, "ema_10": 10}[step]
        out_df = (
            df.with_row_index("__row_idx__")
            .sort([asset_col, date_col, "__row_idx__"])
            .with_columns(
                col.ewm_mean(span=span, adjust=False, ignore_nulls=True)
                .over(asset_col)
                .alias(factor_col)
            )
            .sort("__row_idx__")
            .drop("__row_idx__")
        )
    elif step == "sma_5":
        out_df = (
            df.with_row_index("__row_idx__")
            .sort([asset_col, date_col, "__row_idx__"])
            .with_columns(
                col.rolling_mean(window_size=5, min_samples=1).over(asset_col).alias(factor_col)
            )
            .sort("__row_idx__")
            .drop("__row_idx__")
        )
    elif step == "linear_decay_5":
        # Causal weighted average with weights [5, 4, 3, 2, 1] for lags [0, 1, 2, 3, 4]
        weights = (5.0, 4.0, 3.0, 2.0, 1.0)
        sorted_df = df.with_row_index("__row_idx__").sort([asset_col, date_col, "__row_idx__"])
        num_expr = pl.lit(0.0)
        den_expr = pl.lit(0.0)
        for lag, w in enumerate(weights):
            shifted = col.shift(lag).over(asset_col)
            num_expr = num_expr + pl.when(shifted.is_not_null()).then(shifted * w).otherwise(0.0)
            den_expr = den_expr + pl.when(shifted.is_not_null()).then(w).otherwise(0.0)
        out_df = (
            sorted_df.with_columns(
                pl.when(den_expr > _EPS).then(num_expr / den_expr).otherwise(None).alias(factor_col)
            )
            .sort("__row_idx__")
            .drop("__row_idx__")
        )
    elif step == "diff_1":
        out_df = (
            df.with_row_index("__row_idx__")
            .sort([asset_col, date_col, "__row_idx__"])
            .with_columns(col.diff(1).over(asset_col).alias(factor_col))
            .sort("__row_idx__")
            .drop("__row_idx__")
        )
    else:  # pragma: no cover - guarded by upfront step validation
        raise ValueError(f"Unknown purification step: {step}")

    clipped_count = 0
    if family == "winsorize" and out_df.height == len(before_arr):
        after_arr = out_df.get_column(factor_col).cast(pl.Float64, strict=False).to_numpy()
        both_finite = np.isfinite(before_arr) & np.isfinite(after_arr)
        clipped_count = int(
            np.sum(np.abs(after_arr[both_finite] - before_arr[both_finite]) > 1e-12)
        )

    return out_df, clipped_count


def purify_factor_panel(
    records: list[dict[str, Any]],
    *,
    steps: list[str],
    factor_col: str = "factor",
    date_col: str = "date",
    asset_col: str = "asset",
    industry_col: str = "industry",
    mcap_col: str = "market_cap",
    style_cols: list[str] | None = None,
) -> dict[str, Any]:
    """Run a multi-step Polars factor purification pipeline without lookahead."""
    t0 = time.perf_counter()
    if not isinstance(records, list) or len(records) == 0:
        raise ValueError("records 不能为空，需提供至少一条横截面因子记录")
    if not isinstance(steps, list) or len(steps) == 0:
        raise ValueError("steps 不能为空，请至少选择一个因子净化步骤")

    unknown = [s for s in steps if s not in _METHOD_REGISTRY]
    if unknown:
        raise ValueError(f"未知的因子净化方法: {', '.join(unknown)}")

    df = pl.DataFrame(records, infer_schema_length=max(len(records), 100))
    for required in (date_col, factor_col):
        if required not in df.columns:
            raise ValueError(f"输入面板缺少必要字段: {required}")

    # Normalize factor_col to Float64 and convert NaN/inf to null
    df = df.with_columns(
        pl.col(date_col).cast(pl.Utf8).alias(date_col),
        pl.when(pl.col(factor_col).cast(pl.Float64, strict=False).is_finite())
        .then(pl.col(factor_col).cast(pl.Float64, strict=False))
        .otherwise(None)
        .alias(factor_col),
    )

    resolved_styles: list[str]
    if style_cols is not None:
        resolved_styles = [c for c in style_cols if c in df.columns]
    else:
        excluded = {date_col, asset_col, industry_col, mcap_col, factor_col, "fwd_return"}
        resolved_styles = [
            c
            for c, dtype in zip(df.columns, df.dtypes, strict=False)
            if c not in excluded and dtype.is_numeric()
        ]

    before_stats = _compute_distribution_stats(df, factor_col)
    total_outliers_clipped = 0
    step_trace: list[dict[str, Any]] = []

    current_df = df
    for step in steps:
        step_t0 = time.perf_counter()
        current_df, clipped = _apply_single_step(
            current_df,
            step,
            factor_col=factor_col,
            date_col=date_col,
            asset_col=asset_col,
            industry_col=industry_col,
            mcap_col=mcap_col,
            style_cols=resolved_styles,
        )
        total_outliers_clipped += clipped
        step_stats = _compute_distribution_stats(current_df, factor_col)
        step_elapsed_ms = round((time.perf_counter() - step_t0) * 1000.0, 3)
        step_trace.append(
            {
                "step": step,
                "family": _METHOD_REGISTRY[step]["family"],
                "label": _METHOD_REGISTRY[step]["label"],
                "outliers_clipped": clipped,
                "elapsed_ms": step_elapsed_ms,
                "diagnostics": step_stats,
            }
        )

    after_stats = _compute_distribution_stats(current_df, factor_col)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    cleaned_records = current_df.to_dicts()

    logger.debug(
        "alphapurify_purify_complete rows=%d steps=%s clipped=%d elapsed_ms=%.3f",
        len(cleaned_records),
        steps,
        total_outliers_clipped,
        elapsed_ms,
    )

    return {
        "engine": "polars",
        "polars_version": pl.__version__,
        "factor_col": factor_col,
        "steps": list(steps),
        "before": before_stats,
        "after": after_stats,
        "outliers_clipped": total_outliers_clipped,
        "elapsed_ms": elapsed_ms,
        "step_trace": step_trace,
        "records": cleaned_records,
    }
