"""V2-5.4: Portfolio-level Risk Budgeter (SW1 sector cap, theme correlation cap, style deviation,
single-stock liquidity capacity, veto zero-weight gate & monthly drawdown circuit-breaker).
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RiskBudgetLimits:
    max_single_stock_weight: float = 0.10
    max_sw1_industry_weight: float = 0.25
    max_corr_cluster_weight: float = 0.30
    corr_cluster_threshold: float = 0.70
    max_style_z_deviation: float = 1.25
    max_adv_participation: float = 0.05  # position <= 5% of 20d avg daily turnover (ADV)
    dd_yellow_threshold: float = -0.05  # -5% monthly DD -> cap equity at 70%
    dd_orange_threshold: float = -0.08  # -8% monthly DD -> cap equity at 45%
    dd_red_threshold: float = -0.12  # -12% monthly DD -> cap equity at 20%


@dataclass(frozen=True)
class PositionCandidate:
    symbol: str
    raw_weight: float
    sector_sw1: str = "UNKNOWN"
    avg_amount_20d: float = 1e8  # CNY
    is_vetoed: bool = False
    style_exposures: dict[str, float] = field(
        default_factory=dict
    )  # e.g. size, vol, momentum, value


@dataclass
class RiskBudgetDecision:
    portfolio_capital_cny: float
    monthly_drawdown_pct: float
    circuit_breaker_level: str  # GREEN | YELLOW | ORANGE | RED
    effective_equity_cap: float
    final_weights: dict[str, float]
    cash_residual_weight: float
    industry_exposure: dict[str, float]
    style_exposure_after: dict[str, float]
    correlation_clusters: list[dict[str, Any]]
    adjustments: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class PortfolioRiskBudgeter:
    """Deterministic portfolio risk budget projector enforcing 6 institutional risk rails."""

    def __init__(self, limits: RiskBudgetLimits | None = None):
        self.limits = limits or RiskBudgetLimits()

    def evaluate_circuit_breaker(self, monthly_drawdown: float) -> tuple[str, float]:
        """Return (level, max_total_equity_weight) based on trailing monthly drawdown (negative float)."""
        dd = float(monthly_drawdown)
        if dd <= self.limits.dd_red_threshold:
            return "RED", 0.20
        if dd <= self.limits.dd_orange_threshold:
            return "ORANGE", 0.45
        if dd <= self.limits.dd_yellow_threshold:
            return "YELLOW", 0.70
        return "GREEN", 1.00

    def _find_corr_clusters(
        self,
        symbols: list[str],
        corr_matrix: dict[str, dict[str, float]] | None,
    ) -> list[list[str]]:
        """Connected components of symbols with pairwise correlation >= threshold (anti-fake-diversification)."""
        if not corr_matrix or len(symbols) < 2:
            return []
        thr = self.limits.corr_cluster_threshold
        visited: set[str] = set()
        clusters: list[list[str]] = []
        for sym in symbols:
            if sym in visited:
                continue
            comp: list[str] = []
            stack = [sym]
            visited.add(sym)
            while stack:
                cur = stack.pop()
                comp.append(cur)
                row = corr_matrix.get(cur) or {}
                for nxt in symbols:
                    if nxt in visited:
                        continue
                    c_val = row.get(nxt, (corr_matrix.get(nxt) or {}).get(cur, 0.0))
                    if abs(float(c_val)) >= thr:
                        visited.add(nxt)
                        stack.append(nxt)
            if len(comp) >= 2:
                clusters.append(sorted(comp))
        return clusters

    def enforce(
        self,
        candidates: list[PositionCandidate],
        *,
        portfolio_capital_cny: float = 2_000_000.0,
        monthly_drawdown: float = 0.0,
        corr_matrix: dict[str, dict[str, float]] | None = None,
    ) -> RiskBudgetDecision:
        """Project raw desired weights onto strictly feasible risk-budgeted weights."""
        if portfolio_capital_cny <= 0:
            raise ValueError("portfolio_capital_must_be_positive")

        cb_level, equity_cap = self.evaluate_circuit_breaker(monthly_drawdown)
        adjustments: list[dict[str, Any]] = []
        weights: dict[str, float] = {}
        by_sym: dict[str, PositionCandidate] = {}

        # 1. Hard Veto Gate + Single-stock cap + Liquidity ADV capacity
        for cand in candidates:
            sym = cand.symbol.strip().upper()
            by_sym[sym] = cand
            w = max(0.0, float(cand.raw_weight))
            if cand.is_vetoed:
                if w > 0:
                    adjustments.append(
                        {
                            "rule": "VETO_GATE",
                            "symbol": sym,
                            "from": round(w, 4),
                            "to": 0.0,
                            "reason": "触发排雷一票否决硬红线，强制清零",
                        }
                    )
                weights[sym] = 0.0
                continue

            if w > self.limits.max_single_stock_weight:
                adjustments.append(
                    {
                        "rule": "SINGLE_STOCK_CAP",
                        "symbol": sym,
                        "from": round(w, 4),
                        "to": self.limits.max_single_stock_weight,
                        "reason": f"单票权重超过上限 {self.limits.max_single_stock_weight:.0%}",
                    }
                )
                w = self.limits.max_single_stock_weight

            # Single-stock liquidity capacity: position_cny <= max_adv_participation * avg_amount_20d
            max_liq_cny = max(0.0, float(cand.avg_amount_20d)) * self.limits.max_adv_participation
            max_liq_w = max_liq_cny / float(portfolio_capital_cny)
            if w > max_liq_w:
                adjustments.append(
                    {
                        "rule": "LIQUIDITY_CAPACITY",
                        "symbol": sym,
                        "from": round(w, 4),
                        "to": round(max_liq_w, 4),
                        "reason": f"受 20 日均成交额({cand.avg_amount_20d:,.0f}元)流动性容量约束缩仓",
                    }
                )
                w = max_liq_w
            weights[sym] = w

        # 2. SW1 Industry Cap
        ind_groups: dict[str, list[str]] = {}
        for sym, w in weights.items():
            if w > 0:
                ind_groups.setdefault(by_sym[sym].sector_sw1 or "UNKNOWN", []).append(sym)
        for ind, syms in sorted(ind_groups.items()):
            tot = sum(weights[s] for s in syms)
            if tot > self.limits.max_sw1_industry_weight:
                scale = self.limits.max_sw1_industry_weight / tot
                for s in syms:
                    weights[s] *= scale
                adjustments.append(
                    {
                        "rule": "SW1_INDUSTRY_CAP",
                        "industry": ind,
                        "from": round(tot, 4),
                        "to": self.limits.max_sw1_industry_weight,
                        "reason": f"申万行业 {ind} 暴露超过上限 {self.limits.max_sw1_industry_weight:.0%}，等比压降",
                    }
                )

        # 3. Thematic Correlation Cluster Cap (anti-fake-diversification)
        active_syms = [s for s, w in weights.items() if w > 0]
        clusters = self._find_corr_clusters(active_syms, corr_matrix)
        cluster_reports: list[dict[str, Any]] = []
        for cl in clusters:
            tot = sum(weights[s] for s in cl)
            capped = False
            if tot > self.limits.max_corr_cluster_weight:
                scale = self.limits.max_corr_cluster_weight / tot
                for s in cl:
                    weights[s] *= scale
                capped = True
                adjustments.append(
                    {
                        "rule": "CORRELATION_CLUSTER_CAP",
                        "symbols": cl,
                        "from": round(tot, 4),
                        "to": self.limits.max_corr_cluster_weight,
                        "reason": f"高相关主题簇(|corr|>={self.limits.corr_cluster_threshold})超限，防假分散等比压降",
                    }
                )
            cluster_reports.append(
                {
                    "symbols": cl,
                    "weight_after": round(sum(weights[s] for s in cl), 4),
                    "capped": capped,
                }
            )

        # 4. Style Deviation Cap (total-capital basis where cash carries 0 style exposure)
        # Iteratively trim offending positions into cash so |sum(w_i * z_i)| <= max_style_z_deviation ALWAYS holds.
        style_keys = sorted({k for c in candidates for k in (c.style_exposures or {})})
        for sk in style_keys:
            initial_z = sum(
                weights[s] * float(by_sym[s].style_exposures.get(sk, 0.0)) for s in weights
            )
            if abs(initial_z) <= self.limits.max_style_z_deviation + 1e-9:
                continue
            for _ in range(6):
                port_z = sum(
                    weights[s] * float(by_sym[s].style_exposures.get(sk, 0.0)) for s in weights
                )
                if abs(port_z) <= self.limits.max_style_z_deviation + 1e-9:
                    break
                sign = 1.0 if port_z > 0 else -1.0
                offenders = [
                    s
                    for s, w in weights.items()
                    if w > 0 and float(by_sym[s].style_exposures.get(sk, 0.0)) * sign > 0.0
                ]
                if not offenders:
                    break
                off_contrib = sum(
                    weights[s] * float(by_sym[s].style_exposures.get(sk, 0.0)) * sign
                    for s in offenders
                )
                excess = abs(port_z) - self.limits.max_style_z_deviation
                if off_contrib <= 1e-9:
                    break
                keep_ratio = max(0.0, 1.0 - excess / off_contrib)
                for s in offenders:
                    weights[s] *= keep_ratio
            after_z = sum(
                weights[s] * float(by_sym[s].style_exposures.get(sk, 0.0)) for s in weights
            )
            adjustments.append(
                {
                    "rule": "STYLE_DEVIATION_CAP",
                    "style": sk,
                    "from_z": round(initial_z, 3),
                    "to_z": round(after_z, 3),
                    "limit_z": self.limits.max_style_z_deviation,
                    "reason": f"风格因子 {sk} 总组合暴露偏离超限，对同向暴露标的按比例降权至现金",
                }
            )

        # 5. Monthly Drawdown Circuit-Breaker / Gross Exposure Cap
        tot_w = sum(weights.values())
        if tot_w > equity_cap:
            scale = equity_cap / tot_w
            for s in weights:
                weights[s] *= scale
            if cb_level == "GREEN":
                adjustments.append(
                    {
                        "rule": "GROSS_EXPOSURE_CAP",
                        "level": cb_level,
                        "monthly_dd_pct": round(monthly_drawdown * 100.0, 2),
                        "from": round(tot_w, 4),
                        "to": round(equity_cap, 4),
                        "reason": f"常规总仓位上限约束，总权益仓位压降至 {equity_cap:.0%}",
                    }
                )
            else:
                adjustments.append(
                    {
                        "rule": "MONTHLY_DD_CIRCUIT_BREAKER",
                        "level": cb_level,
                        "monthly_dd_pct": round(monthly_drawdown * 100.0, 2),
                        "from": round(tot_w, 4),
                        "to": round(equity_cap, 4),
                        "reason": f"月度回撤熔断({cb_level})，总权益仓位强制降档至 {equity_cap:.0%}",
                    }
                )

        final_w = {s: round(w, 4) for s, w in sorted(weights.items()) if w > 1e-5}
        tot_final = round(sum(final_w.values()), 4)
        cash_res = round(max(0.0, 1.0 - tot_final), 4)

        ind_after: dict[str, float] = {}
        for s, w in final_w.items():
            ind = by_sym[s].sector_sw1 or "UNKNOWN"
            ind_after[ind] = round(ind_after.get(ind, 0.0) + w, 4)

        style_after: dict[str, float] = {}
        for sk in style_keys:
            val = sum(w * float(by_sym[s].style_exposures.get(sk, 0.0)) for s, w in final_w.items())
            style_after[sk] = round(float(val), 3)

        log.info(
            "risk_budget_enforced cb=%s total_w=%.4f adjustments=%d",
            cb_level,
            tot_final,
            len(adjustments),
        )
        return RiskBudgetDecision(
            portfolio_capital_cny=float(portfolio_capital_cny),
            monthly_drawdown_pct=round(monthly_drawdown * 100.0, 2),
            circuit_breaker_level=cb_level,
            effective_equity_cap=equity_cap,
            final_weights=final_w,
            cash_residual_weight=cash_res,
            industry_exposure=ind_after,
            style_exposure_after=style_after,
            correlation_clusters=cluster_reports,
            adjustments=adjustments,
        )
