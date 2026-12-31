"""True performance & Human-vs-AI attribution engine (Q133-Q134, Q252, Q305-Q311, Q433-Q439).

Pure-Python implementation with ZERO external math dependencies:
- Net P&L (strictly excluding internal transfers).
- TWR (Time-Weighted Return) chaining sub-period returns cleanly across external cash flows.
- MWR / XIRR (Money-Weighted Return via deterministic Newton-Raphson + bisection safeguard).
- Benchmark comparison (active TWR & active MWR).
- Layered step-replacement attribution (`target_model_return`, `constraint_feasibility_drag`,
  `execution_slippage_drag`, `fee_drag`, `residual_unexplained`), reconciling strictly to
  actual net return within `1e-6`.
- Human vs AI independent initial-judgment contribution (`ai_initial` vs `human_initial` vs
  `final_executed` vs `rejected_feasible`, Q252/Q311/Q438).
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime
from typing import Any

log = logging.getLogger(__name__)

_EPS = 1e-12
RECONCILIATION_TOLERANCE = 1e-6


class AttributionError(Exception):
    """Domain error raised by portfolio performance & attribution calculations."""

    def __init__(self, message: str, code: str = "attribution_error", status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


def _parse_date(raw: Any) -> date:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    text = str(raw or "").strip()
    if not text:
        raise AttributionError("日期字段不能为空", "invalid_date", 422)
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return date.fromisoformat(text[:10])
        except ValueError as exc:
            raise AttributionError(f"无法解析日期: {text}", "invalid_date", 422) from exc


def _safe_float(value: Any, field: str, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        raise AttributionError(f"{field} 不能为布尔值", "invalid_numeric", 422)
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise AttributionError(f"{field} 必须是数字", "invalid_numeric", 422) from exc
    if not math.isfinite(parsed):
        raise AttributionError(f"{field} 必须是有限数字", "invalid_numeric", 422)
    return parsed


def _compute_twr(
    valuations: list[dict[str, Any]],
    *,
    flow_timing: str = "start",
) -> tuple[float, list[dict[str, Any]]]:
    """Compute chained Time-Weighted Return across valuation snapshots."""
    if len(valuations) < 2:
        raise AttributionError("至少需要 2 个估值时点才能计算 TWR", "insufficient_valuations", 422)

    factor = 1.0
    sub_periods: list[dict[str, Any]] = []
    for idx in range(1, len(valuations)):
        prev = valuations[idx - 1]
        curr = valuations[idx]
        v0 = prev["nav"]
        v1 = curr["nav"]
        flow = curr["external_flow"]

        if flow_timing == "end":
            denom = v0
            numer = v1 - flow
        else:
            denom = v0 + flow
            numer = v1

        if denom <= _EPS:
            sub_ret = 0.0
        else:
            sub_ret = (numer / denom) - 1.0

        factor *= 1.0 + sub_ret
        sub_periods.append(
            {
                "start_date": prev["date"].isoformat(),
                "end_date": curr["date"].isoformat(),
                "start_nav": round(v0, 6),
                "end_nav": round(v1, 6),
                "external_flow": round(flow, 6),
                "sub_return": round(sub_ret, 8),
            }
        )

    return factor - 1.0, sub_periods


def _xirr_npv(rate: float, timed_flows: list[tuple[float, float]]) -> float:
    total = 0.0
    base = 1.0 + rate
    if base <= 0:
        return float("inf")
    for years, amount in timed_flows:
        total += amount / (base**years)
    return total


def _xirr_dnpv(rate: float, timed_flows: list[tuple[float, float]]) -> float:
    total = 0.0
    base = 1.0 + rate
    if base <= 0:
        return float("nan")
    for years, amount in timed_flows:
        if years == 0.0:
            continue
        total -= years * amount / (base ** (years + 1.0))
    return total


def compute_xirr(
    cashflows: list[tuple[date, float]],
) -> dict[str, Any]:
    """Deterministic XIRR solver using Newton-Raphson with safeguarded bisection fallback.

    Sign convention:
    - Outflows (initial NAV invested, external deposits) are NEGATIVE.
    - Inflows (external withdrawals, ending NAV) are POSITIVE.
    """
    if len(cashflows) < 2:
        return {
            "mwr_annualized": 0.0,
            "mwr_period": 0.0,
            "converged": True,
            "method": "degenerate",
            "span_days": 0,
        }

    ordered = sorted(cashflows, key=lambda item: item[0])
    d0 = ordered[0][0]
    d_end = ordered[-1][0]
    span_days = (d_end - d0).days
    if span_days <= 0:
        inflows = sum(cf for _, cf in ordered if cf > 0)
        outflows = -sum(cf for _, cf in ordered if cf < 0)
        period_ret = ((inflows / outflows) - 1.0) if outflows > _EPS else 0.0
        return {
            "mwr_annualized": round(period_ret, 8),
            "mwr_period": round(period_ret, 8),
            "converged": True,
            "method": "same_day",
            "span_days": 0,
        }

    has_pos = any(cf > _EPS for _, cf in ordered)
    has_neg = any(cf < -_EPS for _, cf in ordered)
    if not (has_pos and has_neg):
        return {
            "mwr_annualized": 0.0,
            "mwr_period": 0.0,
            "converged": False,
            "method": "no_sign_change",
            "span_days": span_days,
        }

    timed = [((d - d0).days / 365.0, float(cf)) for d, cf in ordered]

    # 1. Try deterministic Newton-Raphson from a few clean starting guesses
    for guess in (0.10, 0.0, -0.20, 0.50):
        r = guess
        for _ in range(80):
            f_val = _xirr_npv(r, timed)
            if abs(f_val) < 1e-10:
                period_ret = (1.0 + r) ** (span_days / 365.0) - 1.0
                return {
                    "mwr_annualized": round(r, 8),
                    "mwr_period": round(period_ret, 8),
                    "converged": True,
                    "method": "newton",
                    "span_days": span_days,
                }
            df_val = _xirr_dnpv(r, timed)
            if not math.isfinite(df_val) or abs(df_val) < 1e-14:
                break
            nxt = r - f_val / df_val
            if not math.isfinite(nxt) or nxt <= -0.999999 or nxt > 1e5:
                break
            if abs(nxt - r) < 1e-11 and abs(_xirr_npv(nxt, timed)) < 1e-8:
                period_ret = (1.0 + nxt) ** (span_days / 365.0) - 1.0
                return {
                    "mwr_annualized": round(nxt, 8),
                    "mwr_period": round(period_ret, 8),
                    "converged": True,
                    "method": "newton",
                    "span_days": span_days,
                }
            r = nxt

    # 2. Safeguarded bisection over expanding bracket
    grid = [-0.999, -0.95, -0.8, -0.5, -0.2, 0.0, 0.2, 0.5, 1.0, 2.0, 5.0, 20.0, 100.0]
    lo: float | None = None
    hi: float | None = None
    prev_x = grid[0]
    prev_f = _xirr_npv(prev_x, timed)
    for cand in grid[1:]:
        curr_f = _xirr_npv(cand, timed)
        if prev_f == 0.0:
            lo = hi = prev_x
            break
        if math.isfinite(prev_f) and math.isfinite(curr_f) and (prev_f * curr_f <= 0):
            lo, hi = prev_x, cand
            break
        prev_x, prev_f = cand, curr_f

    if lo is not None and hi is not None:
        f_lo = _xirr_npv(lo, timed)
        mid = lo
        for _ in range(120):
            mid = 0.5 * (lo + hi)
            f_mid = _xirr_npv(mid, timed)
            if abs(f_mid) < 1e-10 or abs(hi - lo) < 1e-12:
                break
            if f_lo * f_mid <= 0:
                hi = mid
            else:
                lo = mid
                f_lo = f_mid
        period_ret = (1.0 + mid) ** (span_days / 365.0) - 1.0
        return {
            "mwr_annualized": round(mid, 8),
            "mwr_period": round(period_ret, 8),
            "converged": True,
            "method": "bisection",
            "span_days": span_days,
        }

    # 3. Fallback: Modified Dietz period return
    total_net_flow = sum(cf for _, cf in ordered[1:-1])
    initial_val = -ordered[0][1]
    ending_val = ordered[-1][1]
    weighted_flows = sum((-cf) * (1.0 - ((d - d0).days / span_days)) for d, cf in ordered[1:-1])
    denom = initial_val + weighted_flows
    dietz = ((ending_val - initial_val + total_net_flow) / denom) if denom > _EPS else 0.0
    ann = (1.0 + dietz) ** (365.0 / span_days) - 1.0 if (1.0 + dietz) > 0 else -1.0
    return {
        "mwr_annualized": round(ann, 8),
        "mwr_period": round(dietz, 8),
        "converged": False,
        "method": "dietz",
        "span_days": span_days,
    }


def _compute_human_vs_ai_attribution(
    decisions: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Compare frozen `ai_initial` vs `human_initial` vs `final_executed` vs `rejected_feasible`."""
    rows = list(decisions or [])
    if not rows:
        return {
            "decision_count": 0,
            "agreement_count": 0,
            "override_count": 0,
            "override_win_rate": 0.0,
            "rejected_feasible_count": 0,
            "ai_initial_return": 0.0,
            "human_initial_return": 0.0,
            "final_executed_return": 0.0,
            "human_override_alpha": 0.0,
            "ai_collaboration_alpha": 0.0,
            "rejected_feasible_opportunity_cost": 0.0,
            "items": [],
        }

    ai_total = 0.0
    human_total = 0.0
    final_total = 0.0
    rejected_opp_cost = 0.0
    agreement_count = 0
    override_count = 0
    override_wins = 0
    rejected_feasible_count = 0
    breakdown: list[dict[str, Any]] = []

    for idx, raw in enumerate(rows, start=1):
        dec_id = str(raw.get("decision_id") or f"dec_{idx}")
        sec_id = str(raw.get("security_id") or "")
        ai_init = dict(raw.get("ai_initial") or {})
        hum_init = dict(raw.get("human_initial") or {})
        final_exec = dict(raw.get("final_executed") or {})

        ai_w = _safe_float(ai_init.get("target_weight", ai_init.get("weight", 0.0)), "ai_weight")
        ai_r = _safe_float(ai_init.get("realized_return", 0.0), "ai_return")
        ai_action = str(ai_init.get("action") or "hold").strip().lower()

        hum_w = _safe_float(
            hum_init.get("target_weight", hum_init.get("weight", 0.0)), "human_weight"
        )
        hum_r = _safe_float(hum_init.get("realized_return", ai_r), "human_return")
        hum_action = str(hum_init.get("action") or "hold").strip().lower()

        fin_w = _safe_float(
            final_exec.get("executed_weight", final_exec.get("weight", 0.0)), "final_weight"
        )
        fin_r = _safe_float(final_exec.get("realized_return", ai_r), "final_return")
        fin_action = str(final_exec.get("action") or "hold").strip().lower()

        ai_contrib = ai_w * ai_r
        hum_contrib = hum_w * hum_r
        fin_contrib = fin_w * fin_r

        ai_total += ai_contrib
        human_total += hum_contrib
        final_total += fin_contrib

        override_delta = fin_contrib - ai_contrib
        agreed = (ai_action == fin_action) and (abs(ai_w - fin_w) <= 1e-6)
        if agreed:
            agreement_count += 1
        else:
            override_count += 1
            if override_delta > 1e-9:
                override_wins += 1

        rejected_feasible = bool(raw.get("rejected_feasible", False))
        rej_cost = 0.0
        if rejected_feasible:
            rejected_feasible_count += 1
            # Opportunity cost of rejecting a feasible proposal (defaults to AI proposal minus executed)
            rej_w = _safe_float(raw.get("rejected_weight", ai_w), "rejected_weight")
            rej_r = _safe_float(
                raw.get("rejected_realized_return", ai_r), "rejected_realized_return"
            )
            rej_cost = (rej_w * rej_r) - fin_contrib
            rejected_opp_cost += rej_cost

        breakdown.append(
            {
                "decision_id": dec_id,
                "security_id": sec_id,
                "ai_action": ai_action,
                "ai_weight": round(ai_w, 6),
                "ai_contribution": round(ai_contrib, 6),
                "human_action": hum_action,
                "human_weight": round(hum_w, 6),
                "human_contribution": round(hum_contrib, 6),
                "final_action": fin_action,
                "final_weight": round(fin_w, 6),
                "final_contribution": round(fin_contrib, 6),
                "human_override_alpha": round(override_delta, 6),
                "rejected_feasible": rejected_feasible,
                "rejected_opportunity_cost": round(rej_cost, 6),
            }
        )

    return {
        "decision_count": len(rows),
        "agreement_count": agreement_count,
        "override_count": override_count,
        "override_win_rate": (
            round(override_wins / override_count, 6) if override_count > 0 else 0.0
        ),
        "rejected_feasible_count": rejected_feasible_count,
        "ai_initial_return": round(ai_total, 6),
        "human_initial_return": round(human_total, 6),
        "final_executed_return": round(final_total, 6),
        "human_override_alpha": round(final_total - ai_total, 6),
        "ai_collaboration_alpha": round(final_total - human_total, 6),
        "rejected_feasible_opportunity_cost": round(rejected_opp_cost, 6),
        "items": breakdown,
    }


def compute_portfolio_attribution(
    *,
    valuations: list[dict[str, Any]],
    flow_timing: str = "start",
    benchmark_return: float = 0.0,
    target_model_return: float | None = None,
    feasible_portfolio_return: float | None = None,
    gross_executed_return: float | None = None,
    constraint_feasibility_drag: float | None = None,
    execution_slippage_drag: float | None = None,
    fee_drag: float = 0.0,
    actual_net_return: float | None = None,
    decisions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute Net P&L, TWR, MWR/XIRR, benchmark comparison, layered attribution & Human-vs-AI."""
    if not isinstance(valuations, list) or len(valuations) < 2:
        raise AttributionError(
            "valuations 至少需要 2 条按日期排列的净值记录", "insufficient_valuations", 422
        )

    parsed_vals: list[dict[str, Any]] = []
    for raw in valuations:
        dt = _parse_date(raw.get("date"))
        nav = _safe_float(raw.get("nav"), "nav")
        ext_flow = _safe_float(raw.get("external_flow", 0.0), "external_flow")
        internal_flow = _safe_float(raw.get("internal_transfer", 0.0), "internal_transfer")
        parsed_vals.append(
            {
                "date": dt,
                "nav": nav,
                "external_flow": ext_flow,
                "internal_transfer": internal_flow,
            }
        )
    parsed_vals.sort(key=lambda item: item["date"])

    # 1. Net P&L (internal transfers excluded from return/PnL)
    start_nav = parsed_vals[0]["nav"]
    end_nav = parsed_vals[-1]["nav"]
    net_external_flows = sum(v["external_flow"] for v in parsed_vals[1:])
    net_internal_flows = sum(v["internal_transfer"] for v in parsed_vals[1:])
    net_pnl = end_nav - start_nav - net_external_flows - net_internal_flows

    # 2. TWR
    twr, sub_periods = _compute_twr(parsed_vals, flow_timing=flow_timing)

    # 3. MWR / XIRR
    xirr_flows: list[tuple[date, float]] = [(parsed_vals[0]["date"], -start_nav)]
    for row in parsed_vals[1:]:
        if abs(row["external_flow"]) > _EPS:
            # Deposit (+external_flow) is cash outflow (-cf) from investor into portfolio
            xirr_flows.append((row["date"], -row["external_flow"]))
    xirr_flows.append((parsed_vals[-1]["date"], end_nav))
    mwr_result = compute_xirr(xirr_flows)

    # 4. Benchmark comparison
    bench_ret = _safe_float(benchmark_return, "benchmark_return", 0.0)
    active_twr = twr - bench_ret
    active_mwr = mwr_result["mwr_period"] - bench_ret

    # 5. Layered step-replacement attribution (strict reconciliation within 1e-6)
    actual_ret = (
        _safe_float(actual_net_return, "actual_net_return")
        if actual_net_return is not None
        else twr
    )
    model_ret = (
        _safe_float(target_model_return, "target_model_return")
        if target_model_return is not None
        else actual_ret
    )
    fee_d = _safe_float(fee_drag, "fee_drag", 0.0)

    if constraint_feasibility_drag is not None:
        feas_drag = _safe_float(constraint_feasibility_drag, "constraint_feasibility_drag")
    elif feasible_portfolio_return is not None:
        feas_drag = _safe_float(feasible_portfolio_return, "feasible_portfolio_return") - model_ret
    else:
        feas_drag = 0.0

    feasible_ret_level = model_ret + feas_drag

    if execution_slippage_drag is not None:
        slip_drag = _safe_float(execution_slippage_drag, "execution_slippage_drag")
    elif gross_executed_return is not None:
        slip_drag = _safe_float(gross_executed_return, "gross_executed_return") - feasible_ret_level
    else:
        slip_drag = 0.0

    residual = actual_ret - (model_ret + feas_drag + slip_drag + fee_d)
    reconciled_sum = model_ret + feas_drag + slip_drag + fee_d + residual
    reconciliation_diff = abs(reconciled_sum - actual_ret)
    reconciled = reconciliation_diff <= RECONCILIATION_TOLERANCE

    layered = {
        "target_model_return": round(model_ret, 8),
        "constraint_feasibility_drag": round(feas_drag, 8),
        "execution_slippage_drag": round(slip_drag, 8),
        "fee_drag": round(fee_d, 8),
        "residual_unexplained": round(residual, 8),
        "actual_net_return": round(actual_ret, 8),
        "reconciled_sum": round(reconciled_sum, 8),
        "reconciliation_diff": round(reconciliation_diff, 12),
        "reconciled": reconciled,
    }

    # 6. Human vs AI attribution
    human_vs_ai = _compute_human_vs_ai_attribution(decisions)

    log.info(
        "rsi_portfolio_attribution_computed",
        extra={
            "twr": round(twr, 6),
            "mwr_annualized": mwr_result["mwr_annualized"],
            "reconciled": reconciled,
            "decision_count": human_vs_ai["decision_count"],
        },
    )

    return {
        "period": {
            "start_date": parsed_vals[0]["date"].isoformat(),
            "end_date": parsed_vals[-1]["date"].isoformat(),
            "span_days": mwr_result["span_days"],
            "valuation_count": len(parsed_vals),
        },
        "performance": {
            "starting_nav": round(start_nav, 6),
            "ending_nav": round(end_nav, 6),
            "net_external_flows": round(net_external_flows, 6),
            "internal_transfers_excluded": round(net_internal_flows, 6),
            "net_pnl": round(net_pnl, 6),
            "twr": round(twr, 8),
            "mwr_annualized": mwr_result["mwr_annualized"],
            "mwr_period": mwr_result["mwr_period"],
            "mwr_converged": mwr_result["converged"],
            "mwr_method": mwr_result["method"],
            "benchmark_return": round(bench_ret, 8),
            "active_return_twr": round(active_twr, 8),
            "active_return_mwr": round(active_mwr, 8),
        },
        "sub_periods": sub_periods,
        "layered_attribution": layered,
        "human_vs_ai": human_vs_ai,
    }
