"""Zero-lookahead monthly Sector Rotation engine & Phase-2 multi-asset reuse case (Q19, Q183, Q584).

Scores sectors strictly on T-1 known 4 dimensions (``prosperity``, ``earnings_revision``,
``valuation_pct``, ``momentum``), selects Top-K equal or score-weighted sectors, deducts
real turnover transaction fees, compares against an all-sector equal-weight benchmark, and
records explicit component reuse provenance linking back to ``dividend_five_dim_v1``.
"""

from __future__ import annotations

import logging
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from .factor_factory import _average_ranks

logger = logging.getLogger(__name__)

FOUR_DIM_KEYS: tuple[str, ...] = (
    "prosperity",
    "earnings_revision",
    "valuation_pct",
    "momentum",
)

DEFAULT_SECTOR_WEIGHTS: dict[str, float] = {
    "prosperity": 0.30,
    "earnings_revision": 0.25,
    "valuation_pct": 0.25,
    "momentum": 0.20,
}

PERIODS_PER_YEAR: dict[str, int] = {
    "monthly": 12,
    "quarterly": 4,
    "weekly": 52,
}

SECTOR_ROTATION_REUSE_PROVENANCE: dict[str, Any] = {
    "source_strategy_id": "dividend_five_dim_v1",
    "source_strategy_title": "红利五维度择时 (一期基线)",
    "target_strategy_id": "sector_rotation_four_dim_v1",
    "target_strategy_title": "行业轮动四维复用版 (二期多资产复用)",
    "reuse_ratio_pct": 62.5,
    "reused_components": [
        {
            "component": "PIT T-1 零前视信号对齐器",
            "origin": "dividend_five_dim_v1",
            "status": "直接复用",
            "detail": "T 期交易严格消费 T-1 期截面可见因子快照，禁止当期前视",
        },
        {
            "component": "估值分位反转标准化模块",
            "origin": "dividend_five_dim_v1",
            "status": "直接复用",
            "detail": "低估值分位 (valuation_pct) 映射更高得分，保持与红利估值口径一致",
        },
        {
            "component": "动量趋势过滤因子",
            "origin": "dividend_five_dim_v1",
            "status": "直接复用",
            "detail": "复用中期动量计算口径，捕捉行业右侧景气延续",
        },
        {
            "component": "真实换手费用与回撤监控护栏",
            "origin": "dividend_five_dim_v1",
            "status": "直接复用",
            "detail": "按双边实际换手扣减 bps 交易成本并追踪最大回撤",
        },
        {
            "component": "五视图 Strategy IR 与不可变版本链",
            "origin": "dividend_five_dim_v1",
            "status": "直接复用",
            "detail": "策略画布、参数表单、代码投影与版本差异全链路复用",
        },
    ],
    "domain_adaptations": [
        {
            "component": "行业景气度 + 盈利上修双因子",
            "status": "二期新增",
            "detail": "替换宏观利率/红利拥挤度，捕捉行业间基本面边际加速",
        },
        {
            "component": "横截面 Top-K 行业优选与全行业等权基准",
            "status": "二期适配",
            "detail": "由单标的仓位择时升级为多行业横截面排序组合，并与全行业等权基准对照",
        },
        {
            "component": "单行业权重上限与分散度风控",
            "status": "二期适配",
            "detail": "避免单一行业过度集中，支持等权或得分加权配置",
        },
    ],
}


def _is_finite(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _normalize_weights(weights: Mapping[str, Any] | None) -> dict[str, float]:
    raw = (
        dict(DEFAULT_SECTOR_WEIGHTS)
        if not weights
        else {k: float(weights.get(k, DEFAULT_SECTOR_WEIGHTS[k])) for k in FOUR_DIM_KEYS}
    )
    for k, v in raw.items():
        if not _is_finite(v) or v < 0:
            raise ValueError(f"权重 {k} 必须为非负有限数值")
    total = sum(raw.values())
    if total <= 1e-12:
        raise ValueError("四维权重之和必须大于 0")
    return {k: round(v / total, 6) for k, v in raw.items()}


def _compute_return_metrics(
    returns: Sequence[float], *, periods_per_year: int
) -> dict[str, float | None]:
    n = len(returns)
    if n == 0:
        return {
            "cumulative_return": None,
            "annualized_return": None,
            "annualized_volatility": None,
            "max_drawdown": None,
            "sharpe_ratio": None,
        }
    nav = 1.0
    peak = 1.0
    max_dd = 0.0
    for r in returns:
        nav *= max(0.0001, 1.0 + r)
        peak = max(peak, nav)
        dd = (nav / peak) - 1.0
        max_dd = min(max_dd, dd)
    cum_ret = nav - 1.0
    ann_ret = (nav ** (periods_per_year / n)) - 1.0 if nav > 0 else -1.0
    mean_r = sum(returns) / n
    if n >= 2:
        var_r = sum((r - mean_r) ** 2 for r in returns) / (n - 1)
        std_r = math.sqrt(max(0.0, var_r))
        ann_vol = std_r * math.sqrt(periods_per_year)
        sharpe = (ann_ret / ann_vol) if ann_vol > 1e-12 else None
    else:
        ann_vol = None
        sharpe = None
    return {
        "cumulative_return": round(cum_ret, 6),
        "annualized_return": round(ann_ret, 6),
        "annualized_volatility": round(ann_vol, 6) if ann_vol is not None else None,
        "max_drawdown": round(max_dd, 6),
        "sharpe_ratio": round(sharpe, 4) if sharpe is not None else None,
    }


def _score_cross_section(
    rows: Sequence[dict[str, Any]], weights: Mapping[str, float]
) -> list[dict[str, Any]]:
    """Compute cross-sectional percentile rank composite score across 4 dimensions.

    Note: ``valuation_pct`` is inverted (cheaper valuation percentile -> higher score).
    """
    n = len(rows)
    if n == 0:
        return []
    dim_scores: dict[str, list[float]] = {}
    for dim in FOUR_DIM_KEYS:
        vals = [float(r[dim]) for r in rows]
        if dim == "valuation_pct":
            # Lower valuation_pct = cheaper = better
            vals = [-v for v in vals]
        ranks = _average_ranks(vals)
        denom = max(1.0, float(n))
        dim_scores[dim] = [rk / denom for rk in ranks]

    scored: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        comp = sum(weights[dim] * dim_scores[dim][idx] for dim in FOUR_DIM_KEYS)
        scored.append(
            {
                **row,
                "composite_score": round(comp, 6),
                "dim_scores": {dim: round(dim_scores[dim][idx], 4) for dim in FOUR_DIM_KEYS},
            }
        )
    scored.sort(key=lambda r: (-r["composite_score"], r["sector_code"]))
    return scored


def run_sector_rotation_backtest(
    sector_panels: Sequence[dict[str, Any]],
    *,
    top_k: int = 3,
    weights: Mapping[str, Any] | None = None,
    fee_bps: float = 15.0,
    rebalance_freq: str = "monthly",
    weighting_mode: str = "equal",
    mode: str = "custom",
) -> dict[str, Any]:
    """Run strict T-1 zero-lookahead sector rotation backtest against equal-weight benchmark.

    Input rows represent period snapshots:
    ``{period, sector_code, sector_name, prosperity, earnings_revision, valuation_pct, momentum, period_return}``.
    Strict zero-lookahead alignment:
    - To decide holdings for ``trade_period = periods[i]``, the engine ONLY reads the 4-dim
      factor snapshot from ``signal_period = periods[i - 1]``.
    - Realized return in ``trade_period`` is computed from ``periods[i]``'s ``period_return``.
    """
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1 or top_k > 15:
        raise ValueError("top_k 必须为 [1, 15] 的整数")
    if (
        isinstance(fee_bps, bool)
        or not isinstance(fee_bps, (int, float))
        or fee_bps < 0
        or fee_bps > 500
    ):
        raise ValueError("fee_bps 必须在 [0, 500] 区间内")
    freq = str(rebalance_freq or "monthly").strip().lower()
    if freq not in PERIODS_PER_YEAR:
        raise ValueError(f"rebalance_freq 必须为 {tuple(PERIODS_PER_YEAR.keys())}")
    w_mode = str(weighting_mode or "equal").strip().lower()
    if w_mode not in ("equal", "score_weighted"):
        raise ValueError("weighting_mode 必须为 'equal' 或 'score_weighted'")

    norm_weights = _normalize_weights(weights)

    by_period: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    for rec in sector_panels:
        if not isinstance(rec, dict):
            continue
        period = str(rec.get("period") or rec.get("date") or "").strip()
        code = str(rec.get("sector_code") or rec.get("sector") or "").strip()
        name = str(rec.get("sector_name") or code).strip()
        ret_raw = rec.get("period_return")
        if ret_raw is None:
            ret_raw = rec.get("return")
        if not period or not code or not _is_finite(ret_raw):
            continue
        if not all(_is_finite(rec.get(dim)) for dim in FOUR_DIM_KEYS):
            continue
        by_period[period][code] = {
            "period": period,
            "sector_code": code,
            "sector_name": name,
            "prosperity": float(rec["prosperity"]),
            "earnings_revision": float(rec["earnings_revision"]),
            "valuation_pct": float(rec["valuation_pct"]),
            "momentum": float(rec["momentum"]),
            "period_return": float(ret_raw),
        }

    periods = sorted(by_period.keys())
    if len(periods) < 2:
        raise ValueError("行业轮动回测至少需要 2 期面板以执行严格 T-1 零前视对齐")

    prev_weights: dict[str, float] = {}
    strat_returns: list[float] = []
    bench_returns: list[float] = []
    turnovers: list[float] = []
    total_fee_drag = 0.0
    strat_nav = 1.0
    bench_nav = 1.0
    nav_series: list[dict[str, Any]] = []
    holdings_log: list[dict[str, Any]] = []

    for i in range(1, len(periods)):
        signal_period = periods[i - 1]
        trade_period = periods[i]
        sig_map = by_period[signal_period]
        trade_map = by_period[trade_period]

        # Only consider sectors observable at T-1 and tradable at T
        tradable_codes = sorted(set(sig_map.keys()) & set(trade_map.keys()))
        if not tradable_codes:
            continue

        sig_rows = [sig_map[c] for c in tradable_codes]
        scored = _score_cross_section(sig_rows, norm_weights)
        k_eff = min(top_k, len(scored))
        selected = scored[:k_eff]

        if w_mode == "score_weighted":
            score_sum = sum(max(0.05, item["composite_score"]) for item in selected)
            new_weights = {
                item["sector_code"]: max(0.05, item["composite_score"]) / score_sum
                for item in selected
            }
        else:
            new_weights = {item["sector_code"]: 1.0 / k_eff for item in selected}

        # Real traded notional & transaction fee deduction
        all_codes = set(prev_weights) | set(new_weights)
        traded_notional = sum(
            abs(new_weights.get(c, 0.0) - prev_weights.get(c, 0.0)) for c in all_codes
        )
        one_way_turnover = 0.5 * traded_notional
        fee_cost = traded_notional * (float(fee_bps) / 10000.0)
        total_fee_drag += fee_cost
        prev_weights = new_weights

        gross_ret = sum(
            new_weights[item["sector_code"]] * trade_map[item["sector_code"]]["period_return"]
            for item in selected
        )
        net_ret = gross_ret - fee_cost
        bench_ret = sum(trade_map[c]["period_return"] for c in tradable_codes) / len(tradable_codes)

        strat_nav *= max(0.0001, 1.0 + net_ret)
        bench_nav *= max(0.0001, 1.0 + bench_ret)
        strat_returns.append(net_ret)
        bench_returns.append(bench_ret)
        turnovers.append(one_way_turnover)

        nav_series.append(
            {
                "period": trade_period,
                "signal_period": signal_period,
                "strategy_nav": round(strat_nav, 6),
                "benchmark_nav": round(bench_nav, 6),
                "strategy_return": round(net_ret, 6),
                "benchmark_return": round(bench_ret, 6),
                "excess_return": round(net_ret - bench_ret, 6),
                "turnover": round(one_way_turnover, 4),
                "fee_cost": round(fee_cost, 6),
            }
        )
        holdings_log.append(
            {
                "trade_period": trade_period,
                "signal_period": signal_period,
                "selected_sectors": [
                    {
                        "sector_code": item["sector_code"],
                        "sector_name": item["sector_name"],
                        "weight": round(new_weights[item["sector_code"]], 4),
                        "composite_score": item["composite_score"],
                        "realized_return": round(
                            trade_map[item["sector_code"]]["period_return"], 6
                        ),
                    }
                    for item in selected
                ],
                "turnover": round(one_way_turnover, 4),
                "fee_cost": round(fee_cost, 6),
                "portfolio_return": round(net_ret, 6),
                "benchmark_return": round(bench_ret, 6),
            }
        )

    if not strat_returns:
        raise ValueError("无连续可交易的行业截面数据")

    ppy = PERIODS_PER_YEAR[freq]
    strat_metrics = _compute_return_metrics(strat_returns, periods_per_year=ppy)
    bench_metrics = _compute_return_metrics(bench_returns, periods_per_year=ppy)
    excess_returns = [s - b for s, b in zip(strat_returns, bench_returns, strict=True)]
    win_rate = sum(1 for e in excess_returns if e > 0) / len(excess_returns)
    excess_cum = (strat_metrics["cumulative_return"] or 0.0) - (
        bench_metrics["cumulative_return"] or 0.0
    )
    excess_ann = (strat_metrics["annualized_return"] or 0.0) - (
        bench_metrics["annualized_return"] or 0.0
    )

    return {
        "status": "ok",
        "mode": mode,
        "pit_alignment": "strict_t_minus_1",
        "rebalance_freq": freq,
        "top_k": top_k,
        "fee_bps": float(fee_bps),
        "weighting_mode": w_mode,
        "weights": norm_weights,
        "trade_periods": len(strat_returns),
        "strategy_metrics": {
            **strat_metrics,
            "avg_turnover": round(sum(turnovers) / len(turnovers), 4),
            "total_fee_drag": round(total_fee_drag, 6),
        },
        "benchmark_metrics": bench_metrics,
        "excess_metrics": {
            "cumulative_excess": round(excess_cum, 6),
            "annualized_excess": round(excess_ann, 6),
            "win_rate_vs_benchmark": round(win_rate, 4),
        },
        "nav_series": nav_series,
        "holdings_log": holdings_log,
        "reuse_provenance": SECTOR_ROTATION_REUSE_PROVENANCE,
    }


def build_reference_sector_panels() -> list[dict[str, Any]]:
    """Deterministic 24-month x 10-sector reference demo dataset (explicitly labeled reference_demo)."""
    sectors = [
        ("SW_POWER", "电力公用"),
        ("SW_BANK", "银行"),
        ("SW_COAL", "煤炭"),
        ("SW_ELECTRONICS", "电子"),
        ("SW_PHARMA", "医药生物"),
        ("SW_FOOD", "食品饮料"),
        ("SW_NONBANK", "非银金融"),
        ("SW_METALS", "有色金属"),
        ("SW_DEFENSE", "国防军工"),
        ("SW_TELECOM", "通信"),
    ]
    rows: list[dict[str, Any]] = []
    # Pre-generate T-1 signals so T's return correlates realistically with T-1 factors
    prev_latent: dict[str, float] = {}
    for m in range(25):
        year = 2025 + (m // 12)
        month = (m % 12) + 1
        period = f"{year:04d}-{month:02d}"
        for idx, (code, name) in enumerate(sectors):
            prosperity = round(50.0 + 18.0 * math.sin(m * 0.42 + idx * 0.78), 3)
            earn_rev = round(0.08 * math.cos(m * 0.36 + idx * 0.95), 5)
            val_pct = round(max(0.05, min(0.95, 0.50 - 0.32 * math.sin(m * 0.29 + idx * 0.63))), 4)
            mom = round(0.14 * math.sin(m * 0.48 + idx * 0.55), 5)

            # Realized return in month m depends on month m-1's latent signal + market cycle + noise
            market_beta = 0.012 * math.sin(m * 0.55)
            lagged_alpha = prev_latent.get(code, 0.0)
            idiosyncratic = 0.024 * math.cos(m * 1.37 + idx * 2.13)
            period_ret = round(0.004 + market_beta + lagged_alpha + idiosyncratic, 6)

            # Store month m's latent signal to influence month m+1's realized return (zero lookahead!)
            latent_now = (
                0.014 * ((prosperity - 50.0) / 18.0)
                + 0.012 * (earn_rev / 0.08)
                + 0.010 * (0.50 - val_pct) / 0.32
                + 0.008 * (mom / 0.14)
            )
            prev_latent[code] = latent_now

            rows.append(
                {
                    "period": period,
                    "sector_code": code,
                    "sector_name": name,
                    "prosperity": prosperity,
                    "earnings_revision": earn_rev,
                    "valuation_pct": val_pct,
                    "momentum": mom,
                    "period_return": period_ret,
                }
            )
    return rows
