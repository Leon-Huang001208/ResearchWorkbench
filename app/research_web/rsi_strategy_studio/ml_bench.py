"""Pure-Python walk-forward grouped-by-period ML benchmark evaluator (Q75, Q113-Q120).

Guarantees:
- Strict period-level grouping: observations sharing a ``period`` never straddle train/test.
- Strict final holdout isolation (Q116): the last ``holdout_periods`` unique periods are
  carved out before any walk-forward folds run and evaluated once on a model fit solely on
  prior development periods.
- Honest baseline comparison: compares a simple equal-weight standardized-feature rank
  baseline against pure-stdlib L2-regularized logistic/ridge linear models on out-of-sample
  hit rate, Spearman RankIC, Brier calibration score, ECE, and calibration bins.
- Fails closed whenever sample periods cannot support at least one walk-forward fold plus
  the isolated holdout segment.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from .factor_factory import _spearman

logger = logging.getLogger(__name__)

VALID_MODEL_TYPES: tuple[str, ...] = ("ridge_logistic", "ridge_linear")


def _is_finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _sigmoid(z: float) -> float:
    if z >= 30.0:
        return 1.0 - 1e-13
    if z <= -30.0:
        return 1e-13
    return 1.0 / (1.0 + math.exp(-z))


def _solve_linear_system(matrix: list[list[float]], rhs: list[float]) -> list[float]:
    """Solve Ax = b via Gaussian elimination with partial pivoting (pure stdlib)."""
    n = len(rhs)
    aug = [list(matrix[i]) + [rhs[i]] for i in range(n)]
    for col in range(n):
        pivot_row = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[pivot_row][col]) < 1e-12:
            aug[pivot_row][col] = 1e-12
        if pivot_row != col:
            aug[col], aug[pivot_row] = aug[pivot_row], aug[col]
        pivot = aug[col][col]
        for j in range(col, n + 1):
            aug[col][j] /= pivot
        for r in range(n):
            if r == col:
                continue
            factor = aug[r][col]
            if factor != 0.0:
                for j in range(col, n + 1):
                    aug[r][j] -= factor * aug[col][j]
    return [aug[i][n] for i in range(n)]


def _fit_scaler(rows: Sequence[list[float]]) -> tuple[list[float], list[float]]:
    if not rows:
        return [], []
    p = len(rows[0])
    n = len(rows)
    means = [sum(row[j] for row in rows) / n for j in range(p)]
    stds = []
    for j in range(p):
        var = sum((row[j] - means[j]) ** 2 for row in rows) / max(1, n)
        std = math.sqrt(var)
        stds.append(std if std > 1e-9 else 1.0)
    return means, stds


def _apply_scaler(
    rows: Sequence[list[float]], means: Sequence[float], stds: Sequence[float]
) -> list[list[float]]:
    return [
        [max(-5.0, min(5.0, (row[j] - means[j]) / stds[j])) for j in range(len(means))]
        for row in rows
    ]


def _fit_ridge_linear(
    x_train: Sequence[list[float]], y_train: Sequence[float], alpha: float
) -> list[float]:
    """Fit L2-regularized linear model with unpenalized intercept (w[0])."""
    p = len(x_train[0])
    d = p + 1
    xtx = [[0.0] * d for _ in range(d)]
    xty = [0.0] * d
    for x, y in zip(x_train, y_train, strict=True):
        vec = [1.0, *x]
        for i in range(d):
            xty[i] += vec[i] * y
            for j in range(i, d):
                xtx[i][j] += vec[i] * vec[j]
    for i in range(d):
        for j in range(i):
            xtx[i][j] = xtx[j][i]
    for i in range(1, d):
        xtx[i][i] += max(1e-6, alpha)
    xtx[0][0] += 1e-8
    return _solve_linear_system(xtx, xty)


def _fit_ridge_logistic(
    x_train: Sequence[list[float]],
    y_bin: Sequence[int],
    alpha: float,
    *,
    max_iter: int = 20,
) -> list[float]:
    """Fit L2-regularized logistic regression via IRLS / damped Newton-Raphson."""
    p = len(x_train[0])
    d = p + 1
    weights = [0.0] * d
    lam = max(1e-4, alpha)
    for _ in range(max_iter):
        grad = [0.0] * d
        hess = [[0.0] * d for _ in range(d)]
        for x, y in zip(x_train, y_bin, strict=True):
            vec = [1.0, *x]
            z = sum(weights[i] * vec[i] for i in range(d))
            prob = _sigmoid(z)
            err = prob - float(y)
            w_curv = max(1e-5, prob * (1.0 - prob))
            for i in range(d):
                grad[i] += err * vec[i]
                for j in range(i, d):
                    hess[i][j] += w_curv * vec[i] * vec[j]
        for i in range(d):
            for j in range(i):
                hess[i][j] = hess[j][i]
        for i in range(1, d):
            grad[i] += lam * weights[i]
            hess[i][i] += lam
        hess[0][0] += 1e-6
        step = _solve_linear_system(hess, grad)
        max_delta = 0.0
        for i in range(d):
            weights[i] -= step[i]
            max_delta = max(max_delta, abs(step[i]))
        if max_delta < 1e-6:
            break
    return weights


def _predict_model(
    weights: Sequence[float],
    x_rows: Sequence[list[float]],
    *,
    model_type: str,
    target_scale: float = 0.05,
) -> tuple[list[float], list[float]]:
    """Return (raw_scores, probabilities) for each test row."""
    scores: list[float] = []
    probs: list[float] = []
    inv_scale = 1.0 / max(1e-4, target_scale)
    for x in x_rows:
        z = weights[0] + sum(weights[j + 1] * x[j] for j in range(len(x)))
        scores.append(z)
        if model_type == "ridge_logistic":
            probs.append(_sigmoid(z))
        else:
            probs.append(_sigmoid(z * inv_scale))
    return scores, probs


def _predict_baseline(x_rows: Sequence[list[float]]) -> tuple[list[float], list[float]]:
    """Simple equal-weight standardized feature score baseline."""
    scores: list[float] = []
    probs: list[float] = []
    for x in x_rows:
        score = sum(x) / max(1, len(x))
        scores.append(score)
        probs.append(_sigmoid(score))
    return scores, probs


def _evaluate_predictions(
    periods: Sequence[str],
    scores: Sequence[float],
    probs: Sequence[float],
    target_returns: Sequence[float],
    target_ups: Sequence[int],
    *,
    n_bins: int = 5,
) -> dict[str, Any]:
    n = len(target_returns)
    if n == 0:
        return {
            "n_samples": 0,
            "hit_rate": None,
            "rank_ic": None,
            "brier_score": None,
            "ece": None,
            "calibration_bins": [],
        }
    hits = sum(1 for p, y in zip(probs, target_ups, strict=True) if (1 if p >= 0.5 else 0) == y)
    hit_rate = hits / n
    brier = sum((p - float(y)) ** 2 for p, y in zip(probs, target_ups, strict=True)) / n

    # Period-level cross-sectional Spearman RankIC
    by_period: dict[str, tuple[list[float], list[float]]] = defaultdict(lambda: ([], []))
    for per, sc, ret in zip(periods, scores, target_returns, strict=True):
        by_period[per][0].append(sc)
        by_period[per][1].append(ret)
    ics: list[float] = []
    for per in sorted(by_period):
        p_scores, p_rets = by_period[per]
        if len(p_scores) >= 3:
            ic = _spearman(p_scores, p_rets)
            if ic is not None:
                ics.append(ic)
    mean_ic = (sum(ics) / len(ics)) if ics else None

    # Calibration bins
    bin_buckets: list[list[tuple[float, int]]] = [[] for _ in range(n_bins)]
    for p, y in zip(probs, target_ups, strict=True):
        idx = min(n_bins - 1, max(0, int(p * n_bins)))
        bin_buckets[idx].append((p, y))

    calibration_bins = []
    ece_acc = 0.0
    for idx, bucket in enumerate(bin_buckets):
        lo = idx / n_bins
        hi = (idx + 1) / n_bins
        if bucket:
            avg_p = sum(item[0] for item in bucket) / len(bucket)
            obs_rate = sum(item[1] for item in bucket) / len(bucket)
            gap = avg_p - obs_rate
            ece_acc += (len(bucket) / n) * abs(gap)
            calibration_bins.append(
                {
                    "bin_label": f"{lo:.1f}–{hi:.1f}",
                    "count": len(bucket),
                    "avg_pred_prob": round(avg_p, 4),
                    "observed_hit_rate": round(obs_rate, 4),
                    "calibration_gap": round(gap, 4),
                }
            )
        else:
            calibration_bins.append(
                {
                    "bin_label": f"{lo:.1f}–{hi:.1f}",
                    "count": 0,
                    "avg_pred_prob": None,
                    "observed_hit_rate": None,
                    "calibration_gap": None,
                }
            )

    return {
        "n_samples": n,
        "hit_rate": round(hit_rate, 4),
        "rank_ic": round(mean_ic, 6) if mean_ic is not None else None,
        "brier_score": round(brier, 5),
        "ece": round(ece_acc, 5),
        "calibration_bins": calibration_bins,
    }


def run_walkforward_benchmark(
    samples: Sequence[dict[str, Any]],
    *,
    train_periods: int = 12,
    test_periods: int = 3,
    holdout_periods: int = 6,
    ridge_alpha: float = 1.0,
    model_type: str = "ridge_logistic",
    n_calibration_bins: int = 5,
    mode: str = "custom",
) -> dict[str, Any]:
    """Run grouped-by-period walk-forward ML evaluation with isolated holdout (Q75, Q113-Q120).

    Fails closed (raises ``ValueError``) when sample periods cannot support at least one
    walk-forward fold plus the isolated holdout segment.
    """
    for name, val, min_v in (
        ("train_periods", train_periods, 2),
        ("test_periods", test_periods, 1),
        ("holdout_periods", holdout_periods, 1),
        ("n_calibration_bins", n_calibration_bins, 2),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or val < min_v:
            raise ValueError(f"{name} 必须为不小于 {min_v} 的整数")
    if (
        isinstance(ridge_alpha, bool)
        or not isinstance(ridge_alpha, (int, float))
        or ridge_alpha <= 0
    ):
        raise ValueError("ridge_alpha 必须为正数")
    if model_type not in VALID_MODEL_TYPES:
        raise ValueError(f"model_type 必须为 {VALID_MODEL_TYPES}")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    feature_names_set: set[str] = set()
    for row in samples:
        if not isinstance(row, dict):
            continue
        period = str(row.get("period") or row.get("date") or "").strip()
        feats = row.get("features")
        target_ret = row.get("target_return")
        if not period or not isinstance(feats, dict) or not feats or not _is_finite(target_ret):
            continue
        clean_feats = {str(k): float(v) for k, v in feats.items() if _is_finite(v)}
        if not clean_feats:
            continue
        feature_names_set.update(clean_feats.keys())
        raw_up = row.get("target_up")
        target_up = (
            int(raw_up)
            if isinstance(raw_up, int) and not isinstance(raw_up, bool) and raw_up in (0, 1)
            else (1 if float(target_ret) > 0 else 0)
        )
        grouped[period].append(
            {
                "period": period,
                "asset": str(row.get("asset") or row.get("symbol") or "UNKNOWN"),
                "features": clean_feats,
                "target_return": float(target_ret),
                "target_up": target_up,
            }
        )

    feature_names = sorted(feature_names_set)
    unique_periods = sorted(grouped.keys())
    min_required = train_periods + test_periods + holdout_periods
    if not feature_names:
        raise ValueError("insufficient_walkforward_samples: 未检测到有效数值特征列")
    if len(unique_periods) < min_required:
        raise ValueError(
            f"insufficient_walkforward_samples: 可用期数 {len(unique_periods)} "
            f"不足以支持 train({train_periods}) + test({test_periods}) + holdout({holdout_periods}) = {min_required} 期"
        )

    # Strictly isolate final holdout segment BEFORE walk-forward fold generation (Q116)
    dev_periods = unique_periods[:-holdout_periods]
    holdout_period_list = unique_periods[-holdout_periods:]
    holdout_set = set(holdout_period_list)

    def _extract_xy(
        period_slice: Sequence[str],
    ) -> tuple[list[str], list[list[float]], list[float], list[int]]:
        p_list: list[str] = []
        x_list: list[list[float]] = []
        y_ret: list[float] = []
        y_up: list[int] = []
        for per in period_slice:
            for item in grouped[per]:
                p_list.append(per)
                x_list.append([item["features"].get(fn, 0.0) for fn in feature_names])
                y_ret.append(item["target_return"])
                y_up.append(item["target_up"])
        return p_list, x_list, y_ret, y_up

    # Walk-forward folds strictly inside dev_periods
    folds_report: list[dict[str, Any]] = []
    wf_periods: list[str] = []
    wf_y_ret: list[float] = []
    wf_y_up: list[int] = []
    wf_base_scores: list[float] = []
    wf_base_probs: list[float] = []
    wf_ml_scores: list[float] = []
    wf_ml_probs: list[float] = []

    cross_boundary_overlap = 0
    holdout_overlap = 0
    fold_idx = 0
    start = 0
    while start + train_periods + test_periods <= len(dev_periods):
        fold_idx += 1
        tr_p = dev_periods[start : start + train_periods]
        te_p = dev_periods[start + train_periods : start + train_periods + test_periods]
        cross_boundary_overlap += len(set(tr_p) & set(te_p))
        holdout_overlap += len((set(tr_p) | set(te_p)) & holdout_set)

        _, x_tr_raw, y_tr_ret, y_tr_up = _extract_xy(tr_p)
        te_per_rows, x_te_raw, y_te_ret, y_te_up = _extract_xy(te_p)

        means, stds = _fit_scaler(x_tr_raw)
        x_tr = _apply_scaler(x_tr_raw, means, stds)
        x_te = _apply_scaler(x_te_raw, means, stds)

        base_sc, base_pr = _predict_baseline(x_te)
        if model_type == "ridge_logistic":
            weights = _fit_ridge_logistic(x_tr, y_tr_up, float(ridge_alpha))
            ml_sc, ml_pr = _predict_model(weights, x_te, model_type=model_type)
        else:
            weights = _fit_ridge_linear(x_tr, y_tr_ret, float(ridge_alpha))
            tr_std = math.sqrt(
                sum((r - sum(y_tr_ret) / len(y_tr_ret)) ** 2 for r in y_tr_ret)
                / max(1, len(y_tr_ret))
            )
            ml_sc, ml_pr = _predict_model(
                weights, x_te, model_type=model_type, target_scale=max(0.02, tr_std)
            )

        base_fold = _evaluate_predictions(
            te_per_rows, base_sc, base_pr, y_te_ret, y_te_up, n_bins=n_calibration_bins
        )
        ml_fold = _evaluate_predictions(
            te_per_rows, ml_sc, ml_pr, y_te_ret, y_te_up, n_bins=n_calibration_bins
        )
        folds_report.append(
            {
                "fold_index": fold_idx,
                "train_range": f"{tr_p[0]} → {tr_p[-1]}",
                "test_range": f"{te_p[0]} → {te_p[-1]}",
                "n_train_samples": len(x_tr),
                "n_test_samples": len(x_te),
                "baseline_hit_rate": base_fold["hit_rate"],
                "ml_hit_rate": ml_fold["hit_rate"],
                "baseline_rank_ic": base_fold["rank_ic"],
                "ml_rank_ic": ml_fold["rank_ic"],
                "baseline_brier": base_fold["brier_score"],
                "ml_brier": ml_fold["brier_score"],
            }
        )

        wf_periods.extend(te_per_rows)
        wf_y_ret.extend(y_te_ret)
        wf_y_up.extend(y_te_up)
        wf_base_scores.extend(base_sc)
        wf_base_probs.extend(base_pr)
        wf_ml_scores.extend(ml_sc)
        wf_ml_probs.extend(ml_pr)
        start += test_periods

    wf_baseline_summary = _evaluate_predictions(
        wf_periods, wf_base_scores, wf_base_probs, wf_y_ret, wf_y_up, n_bins=n_calibration_bins
    )
    wf_ml_summary = _evaluate_predictions(
        wf_periods, wf_ml_scores, wf_ml_probs, wf_y_ret, wf_y_up, n_bins=n_calibration_bins
    )

    # Final isolated holdout evaluation (fit strictly on dev_periods, NEVER on holdout!)
    _, x_dev_raw, y_dev_ret, y_dev_up = _extract_xy(dev_periods)
    ho_per_rows, x_ho_raw, y_ho_ret, y_ho_up = _extract_xy(holdout_period_list)
    dev_means, dev_stds = _fit_scaler(x_dev_raw)
    x_dev = _apply_scaler(x_dev_raw, dev_means, dev_stds)
    x_ho = _apply_scaler(x_ho_raw, dev_means, dev_stds)

    ho_base_sc, ho_base_pr = _predict_baseline(x_ho)
    if model_type == "ridge_logistic":
        final_weights = _fit_ridge_logistic(x_dev, y_dev_up, float(ridge_alpha))
        ho_ml_sc, ho_ml_pr = _predict_model(final_weights, x_ho, model_type=model_type)
    else:
        final_weights = _fit_ridge_linear(x_dev, y_dev_ret, float(ridge_alpha))
        dev_std = math.sqrt(
            sum((r - sum(y_dev_ret) / len(y_dev_ret)) ** 2 for r in y_dev_ret)
            / max(1, len(y_dev_ret))
        )
        ho_ml_sc, ho_ml_pr = _predict_model(
            final_weights, x_ho, model_type=model_type, target_scale=max(0.02, dev_std)
        )

    holdout_baseline = _evaluate_predictions(
        ho_per_rows, ho_base_sc, ho_base_pr, y_ho_ret, y_ho_up, n_bins=n_calibration_bins
    )
    holdout_ml = _evaluate_predictions(
        ho_per_rows, ho_ml_sc, ho_ml_pr, y_ho_ret, y_ho_up, n_bins=n_calibration_bins
    )

    # Honest verdict comparing OOS Brier & RankIC
    brier_delta = (wf_ml_summary["brier_score"] or 0.0) - (
        wf_baseline_summary["brier_score"] or 0.0
    )
    ic_delta = (wf_ml_summary["rank_ic"] or 0.0) - (wf_baseline_summary["rank_ic"] or 0.0)
    if brier_delta < -0.005 and ic_delta >= 0.0:
        verdict = "ml_outperforms_baseline"
        verdict_label = "正则化 ML 在样本外校准与排序均优于简单基准"
    elif brier_delta > 0.01 or ic_delta < -0.03:
        verdict = "ml_underperforms_baseline"
        verdict_label = "简单等权基准更稳健，暂不建议用 ML 替换规则基线"
    else:
        verdict = "baseline_competitive"
        verdict_label = "ML 与简单基准样本外表现接近，优先保留低复杂度基准"

    learned_weights = {
        "intercept": round(final_weights[0], 5),
        **{fn: round(final_weights[idx + 1], 5) for idx, fn in enumerate(feature_names)},
    }

    return {
        "status": "ok",
        "mode": mode,
        "model_type": model_type,
        "ridge_alpha": float(ridge_alpha),
        "feature_names": feature_names,
        "learned_weights": learned_weights,
        "config": {
            "total_periods": len(unique_periods),
            "dev_periods": len(dev_periods),
            "train_periods": train_periods,
            "test_periods": test_periods,
            "holdout_periods": holdout_periods,
            "fold_count": len(folds_report),
        },
        "leakage_checks": {
            "grouped_by_period": True,
            "cross_boundary_overlap": cross_boundary_overlap,
            "holdout_overlap": holdout_overlap,
            "passed": cross_boundary_overlap == 0 and holdout_overlap == 0,
        },
        "holdout_isolation": {
            "dev_range": f"{dev_periods[0]} → {dev_periods[-1]}",
            "holdout_range": f"{holdout_period_list[0]} → {holdout_period_list[-1]}",
            "holdout_periods": holdout_period_list,
            "notice": (
                f"最后 {holdout_periods} 期 ({holdout_period_list[0]} 至 {holdout_period_list[-1]}) "
                "已完全隔离为终检 Holdout，未参与任何滚动折拟合或标准化统计量估计。"
            ),
        },
        "walkforward_oos": {
            "baseline": wf_baseline_summary,
            "ml_model": wf_ml_summary,
            "brier_delta": round(brier_delta, 5),
            "rank_ic_delta": round(ic_delta, 6),
        },
        "holdout_summary": {
            "baseline": holdout_baseline,
            "ml_model": holdout_ml,
        },
        "verdict": verdict,
        "verdict_label": verdict_label,
        "folds": folds_report,
    }


def build_reference_ml_samples() -> list[dict[str, Any]]:
    """Deterministic 30-period x 8-asset multi-feature dataset for reference_demo mode."""
    assets = [
        "SW_POWER",
        "SW_BANK",
        "SW_COAL",
        "SW_ELECTRONICS",
        "SW_PHARMA",
        "SW_FOOD",
        "SW_METALS",
        "SW_TELECOM",
    ]
    samples: list[dict[str, Any]] = []
    for m in range(30):
        year = 2024 + (m // 12)
        month = (m % 12) + 1
        period = f"{year:04d}-{month:02d}"
        for idx, asset in enumerate(assets):
            prosperity = math.sin(m * 0.41 + idx * 0.85)
            earn_rev = math.cos(m * 0.33 + idx * 1.12)
            val_cheap = math.sin(m * 0.27 - idx * 0.65)
            mom = math.cos(m * 0.52 + idx * 0.48)
            noise = math.sin(m * 1.73 + idx * 2.41) * 0.032
            # True data generating process weights prosperity & earn_rev higher than mom
            target_ret = round(
                0.003
                + 0.022 * prosperity
                + 0.018 * earn_rev
                + 0.008 * val_cheap
                - 0.005 * mom
                + noise,
                6,
            )
            samples.append(
                {
                    "period": period,
                    "asset": asset,
                    "features": {
                        "prosperity": round(prosperity, 5),
                        "earnings_revision": round(earn_rev, 5),
                        "valuation_cheap": round(val_cheap, 5),
                        "momentum": round(mom, 5),
                    },
                    "target_return": target_ret,
                }
            )
    return samples
