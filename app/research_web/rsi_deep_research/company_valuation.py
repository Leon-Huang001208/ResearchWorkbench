"""Company linked 3-statement forecast, DCF/relative valuation, implied expectations reverse-solver, dual price ceiling & order deduplicator (Q185-Q192, Q276-Q288, Q393-Q416, Q529-Q542)."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_deep_research.sqlite3"
BALANCE_TOLERANCE = 1e-4

ACTION_GATE_LABELS: dict[str, str] = {
    "observe": "观察",
    "wait": "等待更好价格",
    "need_evidence": "待补充证据",
    "ready_for_deliberation": "可进入决策审议",
}


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _r4(val: float) -> float:
    return round(float(val), 4)


def _r2(val: float) -> float:
    return round(float(val), 2)


def _run_single_three_statement_scenario(
    *,
    scenario_name: str,
    horizon_years: int,
    order_backlog: float,
    order_growth_rate: float,
    acceptance_rate: float,
    asp: float,
    asp_growth_rate: float,
    gross_margin: float,
    opex_ratio: float,
    depreciation_rate: float,
    interest_rate: float,
    tax_rate: float,
    dividend_payout_ratio: float,
    ar_days: float,
    inv_days: float,
    ap_days: float,
    capex_ratio: float,
    opening_cash: float,
    opening_ar: float,
    opening_inventory: float,
    opening_ppe: float,
    opening_other_assets: float,
    opening_ap: float,
    opening_debt: float,
    opening_other_liabilities: float,
    opening_equity: float | None,
) -> dict[str, Any]:
    """Roll forward income statement, cash flow statement & balance sheet with exact accounting identity."""
    if horizon_years < 1 or horizon_years > 15:
        raise ValueError("预测年数必须在 1 到 15 年之间")
    if order_backlog <= 0 or asp <= 0:
        raise ValueError("期初在手订单与单价(ASP)必须为正数")
    if not (0.0 < acceptance_rate <= 1.0):
        raise ValueError("订单验收率必须在 (0, 1] 之间")

    init_assets = opening_cash + opening_ar + opening_inventory + opening_ppe + opening_other_assets
    init_liabilities = opening_ap + opening_debt + opening_other_liabilities
    if opening_equity is None:
        curr_equity = init_assets - init_liabilities
    else:
        if abs(init_assets - (init_liabilities + opening_equity)) >= BALANCE_TOLERANCE:
            raise ValueError(
                f"期初资产负债表未配平: 资产={init_assets:.4f}, 负债+权益={init_liabilities + opening_equity:.4f}"
            )
        curr_equity = float(opening_equity)

    curr_cash = float(opening_cash)
    curr_ar = float(opening_ar)
    curr_inv = float(opening_inventory)
    curr_ppe = float(opening_ppe)
    curr_other_assets = float(opening_other_assets)
    curr_ap = float(opening_ap)
    curr_debt = float(opening_debt)
    curr_other_liab = float(opening_other_liabilities)

    curr_backlog = float(order_backlog)
    curr_asp = float(asp)

    years: list[dict[str, Any]] = []
    max_balance_diff = 0.0
    min_cash = curr_cash
    max_leverage = curr_debt / max(curr_equity, 1e-6) if curr_equity > 0 else float("inf")

    for year_idx in range(1, horizon_years + 1):
        if year_idx > 1:
            curr_backlog = curr_backlog * (1.0 + order_growth_rate)
            curr_asp = curr_asp * (1.0 + asp_growth_rate)

        deliverable_volume = curr_backlog * acceptance_rate
        revenue = deliverable_volume * curr_asp
        cogs = revenue * (1.0 - gross_margin)
        gross_profit = revenue - cogs
        opex = revenue * opex_ratio
        da = curr_ppe * depreciation_rate
        ebit = gross_profit - opex - da
        ebitda = ebit + da
        interest_expense = curr_debt * interest_rate
        ebt = ebit - interest_expense
        tax = max(0.0, ebt * tax_rate)
        net_income = ebt - tax
        dividends = max(0.0, net_income * dividend_payout_ratio)

        next_ar = revenue * (ar_days / 365.0)
        next_inv = cogs * (inv_days / 365.0)
        next_ap = cogs * (ap_days / 365.0)

        delta_nwc = (next_ar - curr_ar) + (next_inv - curr_inv) - (next_ap - curr_ap)
        operating_cashflow = net_income + da - delta_nwc
        capex = revenue * capex_ratio
        fcf = operating_cashflow - capex
        financing_cashflow = -dividends
        net_cash_change = operating_cashflow - capex + financing_cashflow

        next_cash = curr_cash + net_cash_change
        next_ppe = curr_ppe + capex - da
        next_debt = curr_debt
        next_equity = curr_equity + net_income - dividends

        total_assets = next_cash + next_ar + next_inv + next_ppe + curr_other_assets
        total_liabilities = next_ap + next_debt + curr_other_liab
        liabilities_plus_equity = total_liabilities + next_equity
        balance_diff = total_assets - liabilities_plus_equity
        abs_diff = abs(balance_diff)
        max_balance_diff = max(max_balance_diff, abs_diff)

        min_cash = min(min_cash, next_cash)
        lev = next_debt / next_equity if next_equity > 0 else 999.0
        max_leverage = max(max_leverage, lev)

        years.append(
            {
                "year": year_idx,
                "order_backlog": _r4(curr_backlog),
                "deliverable_volume": _r4(deliverable_volume),
                "asp": _r4(curr_asp),
                "revenue": _r4(revenue),
                "cogs": _r4(cogs),
                "gross_profit": _r4(gross_profit),
                "opex": _r4(opex),
                "da": _r4(da),
                "ebit": _r4(ebit),
                "ebitda": _r4(ebitda),
                "interest_expense": _r4(interest_expense),
                "tax": _r4(tax),
                "net_income": _r4(net_income),
                "dividends": _r4(dividends),
                "ar": _r4(next_ar),
                "inventory": _r4(next_inv),
                "ap": _r4(next_ap),
                "delta_nwc": _r4(delta_nwc),
                "operating_cashflow": _r4(operating_cashflow),
                "capex": _r4(capex),
                "fcf": _r4(fcf),
                "cash": _r4(next_cash),
                "ppe": _r4(next_ppe),
                "debt": _r4(next_debt),
                "equity": _r4(next_equity),
                "total_assets": _r4(total_assets),
                "total_liabilities": _r4(total_liabilities),
                "liabilities_plus_equity": _r4(liabilities_plus_equity),
                "balance_diff": round(balance_diff, 8),
                "balance_check_ok": abs_diff < BALANCE_TOLERANCE,
            }
        )

        curr_cash = next_cash
        curr_ar = next_ar
        curr_inv = next_inv
        curr_ppe = next_ppe
        curr_ap = next_ap
        curr_debt = next_debt
        curr_equity = next_equity

    rev_y1 = years[0]["revenue"]
    rev_yn = years[-1]["revenue"]
    if horizon_years > 1 and rev_y1 > 0 and rev_yn > 0:
        revenue_cagr = (rev_yn / rev_y1) ** (1.0 / (horizon_years - 1)) - 1.0
    else:
        revenue_cagr = order_growth_rate

    avg_fcf_margin = sum(
        (y["fcf"] / y["revenue"]) if y["revenue"] > 0 else 0.0 for y in years
    ) / len(years)

    return {
        "scenario": scenario_name,
        "assumptions": {
            "order_backlog": _r4(order_backlog),
            "order_growth_rate": _r4(order_growth_rate),
            "acceptance_rate": _r4(acceptance_rate),
            "asp": _r4(asp),
            "asp_growth_rate": _r4(asp_growth_rate),
            "gross_margin": _r4(gross_margin),
            "opex_ratio": _r4(opex_ratio),
            "ar_days": _r2(ar_days),
            "inv_days": _r2(inv_days),
            "ap_days": _r2(ap_days),
            "capex_ratio": _r4(capex_ratio),
        },
        "years": years,
        "balance_check_ok": max_balance_diff < BALANCE_TOLERANCE,
        "max_balance_diff": round(max_balance_diff, 8),
        "revenue_cagr": _r4(revenue_cagr),
        "avg_fcf_margin": _r4(avg_fcf_margin),
        "min_cash": _r4(min_cash),
        "cash_runway_ok": min_cash >= 0.0,
        "max_debt_to_equity": _r4(max_leverage),
    }


def build_three_statement_model(params: dict[str, Any]) -> dict[str, Any]:
    """Build linked 3-statement operating forecast across frozen Base/Bull/Bear scenarios + Extreme Stress Test."""
    horizon_years = int(params.get("horizon_years", 5))
    order_backlog = float(params.get("order_backlog", 1000.0))
    order_growth_rate = float(params.get("order_growth_rate", 0.12))
    acceptance_rate = float(params.get("acceptance_rate", 0.85))
    asp = float(params.get("asp", 1.2))
    asp_growth_rate = float(params.get("asp_growth_rate", 0.01))
    gross_margin = float(params.get("gross_margin", 0.36))
    opex_ratio = float(params.get("opex_ratio", 0.14))
    depreciation_rate = float(params.get("depreciation_rate", 0.10))
    interest_rate = float(params.get("interest_rate", 0.04))
    tax_rate = float(params.get("tax_rate", 0.15))
    dividend_payout_ratio = float(params.get("dividend_payout_ratio", 0.30))
    ar_days = float(params.get("ar_days", 55.0))
    inv_days = float(params.get("inv_days", 65.0))
    ap_days = float(params.get("ap_days", 50.0))
    capex_ratio = float(params.get("capex_ratio", 0.06))

    opening_cash = float(params.get("opening_cash", 400.0))
    opening_ar = float(params.get("opening_ar", 160.0))
    opening_inventory = float(params.get("opening_inventory", 120.0))
    opening_ppe = float(params.get("opening_ppe", 520.0))
    opening_other_assets = float(params.get("opening_other_assets", 80.0))
    opening_ap = float(params.get("opening_ap", 100.0))
    opening_debt = float(params.get("opening_debt", 250.0))
    opening_other_liabilities = float(params.get("opening_other_liabilities", 30.0))
    opening_equity = params.get("opening_equity")
    if opening_equity is not None:
        opening_equity = float(opening_equity)

    base_kwargs: dict[str, Any] = {
        "horizon_years": horizon_years,
        "order_backlog": order_backlog,
        "order_growth_rate": order_growth_rate,
        "acceptance_rate": acceptance_rate,
        "asp": asp,
        "asp_growth_rate": asp_growth_rate,
        "gross_margin": gross_margin,
        "opex_ratio": opex_ratio,
        "depreciation_rate": depreciation_rate,
        "interest_rate": interest_rate,
        "tax_rate": tax_rate,
        "dividend_payout_ratio": dividend_payout_ratio,
        "ar_days": ar_days,
        "inv_days": inv_days,
        "ap_days": ap_days,
        "capex_ratio": capex_ratio,
        "opening_cash": opening_cash,
        "opening_ar": opening_ar,
        "opening_inventory": opening_inventory,
        "opening_ppe": opening_ppe,
        "opening_other_assets": opening_other_assets,
        "opening_ap": opening_ap,
        "opening_debt": opening_debt,
        "opening_other_liabilities": opening_other_liabilities,
        "opening_equity": opening_equity,
    }

    bull_overrides = params.get("bull_overrides") or {}
    bear_overrides = params.get("bear_overrides") or {}
    stress_overrides = params.get("stress_overrides") or {}

    bull_kwargs = {
        **base_kwargs,
        "order_growth_rate": float(
            bull_overrides.get("order_growth_rate", order_growth_rate + 0.04)
        ),
        "acceptance_rate": min(
            0.98, float(bull_overrides.get("acceptance_rate", acceptance_rate + 0.03))
        ),
        "asp_growth_rate": float(bull_overrides.get("asp_growth_rate", asp_growth_rate + 0.015)),
        "gross_margin": min(0.95, float(bull_overrides.get("gross_margin", gross_margin + 0.02))),
        "ar_days": max(5.0, float(bull_overrides.get("ar_days", ar_days - 5.0))),
    }

    bear_kwargs = {
        **base_kwargs,
        "order_growth_rate": float(
            bear_overrides.get("order_growth_rate", order_growth_rate - 0.05)
        ),
        "acceptance_rate": max(
            0.35, float(bear_overrides.get("acceptance_rate", acceptance_rate - 0.07))
        ),
        "asp_growth_rate": float(bear_overrides.get("asp_growth_rate", asp_growth_rate - 0.015)),
        "gross_margin": max(0.05, float(bear_overrides.get("gross_margin", gross_margin - 0.03))),
        "ar_days": float(bear_overrides.get("ar_days", ar_days + 15.0)),
    }

    stress_kwargs = {
        **base_kwargs,
        "order_growth_rate": float(
            stress_overrides.get("order_growth_rate", order_growth_rate - 0.15)
        ),
        "acceptance_rate": max(
            0.25, float(stress_overrides.get("acceptance_rate", acceptance_rate * 0.72))
        ),
        "asp_growth_rate": float(stress_overrides.get("asp_growth_rate", asp_growth_rate - 0.04)),
        "gross_margin": max(0.03, float(stress_overrides.get("gross_margin", gross_margin - 0.06))),
        "ar_days": float(stress_overrides.get("ar_days", ar_days + 35.0)),
        "inv_days": float(stress_overrides.get("inv_days", inv_days + 25.0)),
    }

    base_model = _run_single_three_statement_scenario(scenario_name="base", **base_kwargs)
    bull_model = _run_single_three_statement_scenario(scenario_name="bull", **bull_kwargs)
    bear_model = _run_single_three_statement_scenario(scenario_name="bear", **bear_kwargs)
    stress_model = _run_single_three_statement_scenario(scenario_name="stress", **stress_kwargs)

    scenarios = {
        "bear": bear_model,
        "base": base_model,
        "bull": bull_model,
    }
    all_balanced = all(m["balance_check_ok"] for m in (*scenarios.values(), stress_model))
    max_diff = max(m["max_balance_diff"] for m in (*scenarios.values(), stress_model))

    stress_test = {
        **stress_model,
        "survival_verdict": (
            "现金流安全垫充足，极端压力测试下未出现现金缺口"
            if stress_model["cash_runway_ok"]
            else "警告：极端压力测试下期末现金转负，需核查再融资/流动性缓冲"
        ),
    }

    return {
        "horizon_years": horizon_years,
        "scenarios": scenarios,
        "stress_test": stress_test,
        "balance_check_ok": all_balanced,
        "max_balance_diff": round(max_diff, 8),
    }


def _dcf_value_from_scenario(
    scenario_model: dict[str, Any],
    *,
    wacc: float,
    terminal_growth: float,
    exit_fcf_multiple: float,
    cash_and_non_operating_assets: float,
    total_debt: float,
    minority_interest: float,
    diluted_shares: float,
    terminal_method: str = "exit_multiple",
) -> dict[str, Any]:
    years = scenario_model["years"]
    n = len(years)
    pv_explicit_fcf = 0.0
    for y in years:
        t = int(y["year"])
        pv_explicit_fcf += float(y["fcf"]) / ((1.0 + wacc) ** t)

    terminal_fcf = float(years[-1]["fcf"])
    if terminal_method == "gordon":
        tv = max(0.0, terminal_fcf) * (1.0 + terminal_growth) / (wacc - terminal_growth)
    else:
        tv = max(0.0, terminal_fcf) * exit_fcf_multiple

    pv_terminal = tv / ((1.0 + wacc) ** n)
    enterprise_value = pv_explicit_fcf + pv_terminal
    equity_value = enterprise_value + cash_and_non_operating_assets - total_debt - minority_interest
    per_share = equity_value / diluted_shares

    return {
        "scenario": scenario_model["scenario"],
        "terminal_method": terminal_method,
        "pv_explicit_fcf": _r4(pv_explicit_fcf),
        "terminal_value": _r4(tv),
        "pv_terminal_value": _r4(pv_terminal),
        "enterprise_value": _r4(enterprise_value),
        "cash_and_non_operating_assets": _r4(cash_and_non_operating_assets),
        "total_debt": _r4(total_debt),
        "minority_interest": _r4(minority_interest),
        "equity_value": _r4(equity_value),
        "diluted_shares": _r4(diluted_shares),
        "per_share_value": _r4(per_share),
    }


def _forward_dcf_price(
    *,
    base_year1_revenue: float,
    horizon_years: int,
    cagr: float,
    fcf_margin: float,
    exit_multiple: float,
    wacc: float,
    net_bridge: float,
    diluted_shares: float,
) -> float:
    pv_fcf = 0.0
    rev = base_year1_revenue
    last_fcf = 0.0
    for t in range(1, horizon_years + 1):
        if t > 1:
            rev = rev * (1.0 + cagr)
        fcf = rev * fcf_margin
        last_fcf = fcf
        pv_fcf += fcf / ((1.0 + wacc) ** t)
    pv_tv = (last_fcf * exit_multiple) / ((1.0 + wacc) ** horizon_years)
    return (pv_fcf + pv_tv + net_bridge) / diluted_shares


def _bisect_root(
    fn,
    low: float,
    high: float,
    target: float,
    *,
    iterations: int = 80,
) -> tuple[bool, float | None, float]:
    f_low = fn(low) - target
    f_high = fn(high) - target
    if abs(f_low) < 1e-9:
        return True, low, abs(f_low)
    if abs(f_high) < 1e-9:
        return True, high, abs(f_high)
    if (f_low > 0 and f_high > 0) or (f_low < 0 and f_high < 0):
        return False, None, min(abs(f_low), abs(f_high))

    lo, hi = low, high
    flo = f_low
    for _ in range(iterations):
        mid = 0.5 * (lo + hi)
        fmid = fn(mid) - target
        if abs(fmid) < 1e-10:
            return True, mid, abs(fmid)
        if (flo <= 0 <= fmid) or (flo >= 0 >= fmid):
            hi = mid
        else:
            lo = mid
            flo = fmid
    best = 0.5 * (lo + hi)
    return True, best, abs(fn(best) - target)


def solve_market_implied_expectations(
    *,
    current_price: float,
    base_year1_revenue: float,
    horizon_years: int,
    base_cagr: float,
    base_fcf_margin: float,
    base_exit_multiple: float,
    wacc: float,
    net_bridge: float,
    diluted_shares: float,
) -> dict[str, Any]:
    """Reverse-solve conditional market-implied expectations via deterministic bisection (Q286/Q411)."""
    if current_price <= 0 or diluted_shares <= 0 or base_year1_revenue <= 0:
        raise ValueError("当前股价、稀释股本与首年营收必须为正数")

    solutions: list[dict[str, Any]] = []

    # Solution 1: Implied revenue/FCF CAGR holding FCF margin & exit multiple fixed
    if base_fcf_margin > 0.005:
        ok_cagr, solved_cagr, err_cagr = _bisect_root(
            lambda g: _forward_dcf_price(
                base_year1_revenue=base_year1_revenue,
                horizon_years=horizon_years,
                cagr=g,
                fcf_margin=base_fcf_margin,
                exit_multiple=base_exit_multiple,
                wacc=wacc,
                net_bridge=net_bridge,
                diluted_shares=diluted_shares,
            ),
            -0.45,
            1.50,
            current_price,
        )
    else:
        ok_cagr, solved_cagr, err_cagr = False, None, current_price

    if ok_cagr and solved_cagr is not None:
        reconstructed_cagr = _forward_dcf_price(
            base_year1_revenue=base_year1_revenue,
            horizon_years=horizon_years,
            cagr=solved_cagr,
            fcf_margin=base_fcf_margin,
            exit_multiple=base_exit_multiple,
            wacc=wacc,
            net_bridge=net_bridge,
            diluted_shares=diluted_shares,
        )
        cagr_gap = solved_cagr - base_cagr
        solutions.append(
            {
                "id": "implied_cagr",
                "label": "隐含营收/FCF复合增速 (固定FCF利润率与退出倍数)",
                "solved_variable": "fcf_revenue_cagr",
                "solvable": True,
                "solved_value": _r4(solved_cagr),
                "model_base_value": _r4(base_cagr),
                "gap": _r4(cagr_gap),
                "unit": "ratio",
                "fixed_assumptions": {
                    "fcf_margin": _r4(base_fcf_margin),
                    "exit_fcf_multiple": _r2(base_exit_multiple),
                    "wacc": _r4(wacc),
                },
                "reconstructed_price": _r4(reconstructed_cagr),
                "residual_error": round(err_cagr, 8),
                "verdict": (
                    "市场隐含增速高于基准假设，定价偏乐观"
                    if cagr_gap > 0.02
                    else (
                        "市场隐含增速低于基准假设，存在预期差空间"
                        if cagr_gap < -0.02
                        else "市场隐含增速与基准假设基本一致"
                    )
                ),
            }
        )
    else:
        solutions.append(
            {
                "id": "implied_cagr",
                "label": "隐含营收/FCF复合增速 (固定FCF利润率与退出倍数)",
                "solved_variable": "fcf_revenue_cagr",
                "solvable": False,
                "solved_value": None,
                "model_base_value": _r4(base_cagr),
                "gap": None,
                "unit": "ratio",
                "fixed_assumptions": {
                    "fcf_margin": _r4(base_fcf_margin),
                    "exit_fcf_multiple": _r2(base_exit_multiple),
                    "wacc": _r4(wacc),
                },
                "reconstructed_price": None,
                "residual_error": round(err_cagr, 6),
                "verdict": "在合理增速区间 [-45%, +150%] 内无解，说明当前定价隐含极端增速或利润率重估",
            }
        )

    # Solution 2: Implied Exit Multiple holding growth & FCF margin fixed
    if base_fcf_margin > 0.005:
        ok_mult, solved_mult, err_mult = _bisect_root(
            lambda m: _forward_dcf_price(
                base_year1_revenue=base_year1_revenue,
                horizon_years=horizon_years,
                cagr=base_cagr,
                fcf_margin=base_fcf_margin,
                exit_multiple=m,
                wacc=wacc,
                net_bridge=net_bridge,
                diluted_shares=diluted_shares,
            ),
            0.5,
            150.0,
            current_price,
        )
    else:
        ok_mult, solved_mult, err_mult = False, None, current_price

    if ok_mult and solved_mult is not None:
        reconstructed_mult = _forward_dcf_price(
            base_year1_revenue=base_year1_revenue,
            horizon_years=horizon_years,
            cagr=base_cagr,
            fcf_margin=base_fcf_margin,
            exit_multiple=solved_mult,
            wacc=wacc,
            net_bridge=net_bridge,
            diluted_shares=diluted_shares,
        )
        mult_gap = solved_mult - base_exit_multiple
        solutions.append(
            {
                "id": "implied_exit_multiple",
                "label": "隐含退出倍数 EV/FCF (固定增速与FCF利润率)",
                "solved_variable": "exit_fcf_multiple",
                "solvable": True,
                "solved_value": _r2(solved_mult),
                "model_base_value": _r2(base_exit_multiple),
                "gap": _r2(mult_gap),
                "unit": "x",
                "fixed_assumptions": {
                    "revenue_cagr": _r4(base_cagr),
                    "fcf_margin": _r4(base_fcf_margin),
                    "wacc": _r4(wacc),
                },
                "reconstructed_price": _r4(reconstructed_mult),
                "residual_error": round(err_mult, 8),
                "verdict": (
                    "市场隐含退出倍数高于基准估值中枢"
                    if mult_gap > 1.5
                    else (
                        "市场隐含退出倍数低于基准中枢，存在估值安全垫"
                        if mult_gap < -1.5
                        else "市场隐含退出倍数接近基准设定"
                    )
                ),
            }
        )
    else:
        solutions.append(
            {
                "id": "implied_exit_multiple",
                "label": "隐含退出倍数 EV/FCF (固定增速与FCF利润率)",
                "solved_variable": "exit_fcf_multiple",
                "solvable": False,
                "solved_value": None,
                "model_base_value": _r2(base_exit_multiple),
                "gap": None,
                "unit": "x",
                "fixed_assumptions": {
                    "revenue_cagr": _r4(base_cagr),
                    "fcf_margin": _r4(base_fcf_margin),
                    "wacc": _r4(wacc),
                },
                "reconstructed_price": None,
                "residual_error": round(err_mult, 6),
                "verdict": "在 [0.5x, 150x] 区间内无解，说明当前价格隐含显著不同的现金流轨迹",
            }
        )

    # Solution 3: Implied FCF Margin holding growth & exit multiple fixed
    ok_margin, solved_margin, err_margin = _bisect_root(
        lambda fm: _forward_dcf_price(
            base_year1_revenue=base_year1_revenue,
            horizon_years=horizon_years,
            cagr=base_cagr,
            fcf_margin=fm,
            exit_multiple=base_exit_multiple,
            wacc=wacc,
            net_bridge=net_bridge,
            diluted_shares=diluted_shares,
        ),
        0.005,
        0.85,
        current_price,
    )
    if ok_margin and solved_margin is not None:
        reconstructed_margin = _forward_dcf_price(
            base_year1_revenue=base_year1_revenue,
            horizon_years=horizon_years,
            cagr=base_cagr,
            fcf_margin=solved_margin,
            exit_multiple=base_exit_multiple,
            wacc=wacc,
            net_bridge=net_bridge,
            diluted_shares=diluted_shares,
        )
        margin_gap = solved_margin - base_fcf_margin
        solutions.append(
            {
                "id": "implied_fcf_margin",
                "label": "隐含稳态FCF利润率 (固定增速与退出倍数)",
                "solved_variable": "fcf_margin",
                "solvable": True,
                "solved_value": _r4(solved_margin),
                "model_base_value": _r4(base_fcf_margin),
                "gap": _r4(margin_gap),
                "unit": "ratio",
                "fixed_assumptions": {
                    "revenue_cagr": _r4(base_cagr),
                    "exit_fcf_multiple": _r2(base_exit_multiple),
                    "wacc": _r4(wacc),
                },
                "reconstructed_price": _r4(reconstructed_margin),
                "residual_error": round(err_margin, 8),
                "verdict": (
                    "市场要求更高的自由现金流利润率"
                    if margin_gap > 0.02
                    else (
                        "市场对现金流利润率预期较为保守"
                        if margin_gap < -0.02
                        else "市场隐含利润率与基准模型相符"
                    )
                ),
            }
        )

    return {
        "current_price": _r4(current_price),
        "method": "deterministic_bisection",
        "conditional_solutions": solutions,
        "implied_cagr": solutions[0]["solved_value"],
        "implied_exit_multiple": solutions[1]["solved_value"],
    }


def evaluate_company_valuation(params: dict[str, Any]) -> dict[str, Any]:
    """Run linked 3-statement model, DCF + relative cross-check, implied expectations & dual price ceiling."""
    symbol = str(params.get("symbol") or "").strip().upper()
    company_name = str(params.get("company_name") or symbol or "未命名公司").strip()
    if not symbol:
        raise ValueError("标的代码 symbol 不能为空")

    current_price = float(params.get("current_price", 20.0))
    diluted_shares = float(params.get("diluted_shares", 100.0))
    wacc = float(params.get("wacc", 0.095))
    terminal_growth = float(params.get("terminal_growth", 0.025))
    exit_fcf_multiple = float(params.get("exit_fcf_multiple", 15.0))
    terminal_method = str(params.get("terminal_method") or "exit_multiple").strip().lower()
    if terminal_method not in {"exit_multiple", "gordon"}:
        terminal_method = "exit_multiple"
    if wacc <= 0.01 or wacc >= 0.50:
        raise ValueError("WACC 必须在 (0.01, 0.50) 之间")
    if terminal_method == "gordon" and wacc <= terminal_growth + 0.005:
        raise ValueError("永续增长法要求 WACC 严格大于 terminal_growth + 0.5%")
    if current_price <= 0 or diluted_shares <= 0:
        raise ValueError("当前股价与稀释股本必须为正数")

    peer_pe_multiple = float(params.get("peer_pe_multiple", 18.0))
    peer_ev_ebitda_multiple = float(params.get("peer_ev_ebitda_multiple", 11.0))
    required_mos = float(params.get("required_mos", 0.25))
    required_irr = float(params.get("required_irr", 0.15))
    holding_years = int(params.get("holding_years", 3))
    evidence_complete = bool(params.get("evidence_complete", True))

    if not (0.0 <= required_mos < 0.85):
        raise ValueError("安全边际折扣 required_mos 必须在 [0, 0.85) 之间")
    if not (0.0 < required_irr < 1.0):
        raise ValueError("目标年化回报 required_irr 必须在 (0, 1) 之间")
    if holding_years < 1 or holding_years > 15:
        raise ValueError("持有期 holding_years 必须在 1 到 15 年之间")

    three_stmt = build_three_statement_model(params)
    opening_cash = float(params.get("opening_cash", 400.0))
    non_operating_assets = float(params.get("non_operating_assets", 0.0))
    cash_and_non_op = opening_cash + non_operating_assets
    total_debt = float(params.get("opening_debt", 250.0))
    minority_interest = float(params.get("minority_interest", 0.0))
    net_bridge = cash_and_non_op - total_debt - minority_interest

    dcf_by_scenario: dict[str, dict[str, Any]] = {}
    for key in ("bear", "base", "bull"):
        dcf_by_scenario[key] = _dcf_value_from_scenario(
            three_stmt["scenarios"][key],
            wacc=wacc,
            terminal_growth=terminal_growth,
            exit_fcf_multiple=exit_fcf_multiple,
            cash_and_non_operating_assets=cash_and_non_op,
            total_debt=total_debt,
            minority_interest=minority_interest,
            diluted_shares=diluted_shares,
            terminal_method=terminal_method,
        )

    base_model = three_stmt["scenarios"]["base"]
    base_y1 = base_model["years"][0]
    base_intrinsic = float(dcf_by_scenario["base"]["per_share_value"])
    bear_intrinsic = float(dcf_by_scenario["bear"]["per_share_value"])
    bull_intrinsic = float(dcf_by_scenario["bull"]["per_share_value"])

    # Independent relative multiple cross-check (Q285/Q410)
    pe_per_share = (
        (float(base_y1["net_income"]) * peer_pe_multiple) / diluted_shares
        if float(base_y1["net_income"]) > 0
        else None
    )
    ev_ebitda_ev = float(base_y1["ebitda"]) * peer_ev_ebitda_multiple
    ev_ebitda_per_share = (
        (ev_ebitda_ev + net_bridge) / diluted_shares if float(base_y1["ebitda"]) > 0 else None
    )
    valid_rel = [v for v in (pe_per_share, ev_ebitda_per_share) if v is not None and v > 0]
    relative_mid = sum(valid_rel) / len(valid_rel) if valid_rel else None

    if relative_mid and relative_mid > 0:
        divergence_pct = (base_intrinsic - relative_mid) / relative_mid
        if divergence_pct > 0.15:
            divergence_explanation = f"DCF 基准估值较相对估值高 {divergence_pct * 100:.1f}%，反映中长期订单复利增长与自由现金流释放尚未在首年盈利倍数中充分体现"
        elif divergence_pct < -0.15:
            divergence_explanation = f"DCF 基准估值较相对估值低 {abs(divergence_pct) * 100:.1f}%，提示可比公司倍数偏高或需复核资本开支/营运资金占用假设"
        else:
            divergence_explanation = (
                f"DCF 与相对估值偏离 {divergence_pct * 100:+.1f}%，处于交叉验证合理收敛区间"
            )
    else:
        divergence_pct = None
        divergence_explanation = (
            "首年盈利或 EBITDA 为负，相对倍数交叉验证暂不可用，请以现金流折现与压力测试为主"
        )

    relative_valuation = {
        "peer_pe_multiple": _r2(peer_pe_multiple),
        "peer_ev_ebitda_multiple": _r2(peer_ev_ebitda_multiple),
        "pe_implied_per_share": _r4(pe_per_share) if pe_per_share is not None else None,
        "ev_ebitda_implied_per_share": (
            _r4(ev_ebitda_per_share) if ev_ebitda_per_share is not None else None
        ),
        "relative_mid_per_share": _r4(relative_mid) if relative_mid is not None else None,
        "divergence_pct": _r4(divergence_pct) if divergence_pct is not None else None,
        "divergence_explanation": divergence_explanation,
    }

    # Market-implied expectations reverse-solver (Q286/Q411)
    implied_expectations = solve_market_implied_expectations(
        current_price=current_price,
        base_year1_revenue=float(base_y1["revenue"]),
        horizon_years=int(three_stmt["horizon_years"]),
        base_cagr=float(base_model["revenue_cagr"]),
        base_fcf_margin=float(base_model["avg_fcf_margin"]),
        base_exit_multiple=exit_fcf_multiple,
        wacc=wacc,
        net_bridge=net_bridge,
        diluted_shares=diluted_shares,
    )

    # Dual Price Ceiling (Q287/Q414)
    # 1. Margin-of-Safety ceiling
    mos_ceiling = max(0.0, base_intrinsic * (1.0 - required_mos))

    # 2. Target-Return (IRR) ceiling over holding_years
    exit_idx = min(holding_years, len(base_model["years"])) - 1
    exit_year = base_model["years"][exit_idx]
    projected_exit_ev = max(0.0, float(exit_year["fcf"])) * exit_fcf_multiple
    projected_exit_bridge = (
        float(exit_year["cash"])
        + non_operating_assets
        - float(exit_year["debt"])
        - minority_interest
    )
    projected_exit_per_share = max(
        0.0, (projected_exit_ev + projected_exit_bridge) / diluted_shares
    )
    pv_dividends_at_irr = 0.0
    for idx in range(exit_idx + 1):
        div_ps = float(base_model["years"][idx]["dividends"]) / diluted_shares
        pv_dividends_at_irr += div_ps / ((1.0 + required_irr) ** (idx + 1))

    target_return_ceiling = max(
        0.0,
        projected_exit_per_share / ((1.0 + required_irr) ** holding_years) + pv_dividends_at_irr,
    )

    effective_buy_ceiling = min(mos_ceiling, target_return_ceiling)
    binding_constraint = (
        "margin_of_safety" if mos_ceiling <= target_return_ceiling else "target_return"
    )

    # Action Gate
    if not evidence_complete or not three_stmt["balance_check_ok"] or base_intrinsic <= 0:
        action_gate = "need_evidence"
        gate_reason = "关键财务证据不全、三表未配平或内在价值非正，需补充核证"
    elif current_price <= effective_buy_ceiling:
        action_gate = "ready_for_deliberation"
        gate_reason = f"现价 {current_price:.2f} 不高于最终买价上限 {effective_buy_ceiling:.2f}，满足安全边际与目标回报双约束"
    elif current_price <= base_intrinsic:
        action_gate = "wait"
        gate_reason = f"现价 {current_price:.2f} 低于基准内在价值 {base_intrinsic:.2f}，但高于买价上限 {effective_buy_ceiling:.2f}，建议等待更佳赔率"
    else:
        action_gate = "observe"
        gate_reason = f"现价 {current_price:.2f} 高于基准内在价值 {base_intrinsic:.2f}，安全边际不足，保持观察"

    upside_to_base_pct = (
        (base_intrinsic - current_price) / current_price if current_price > 0 else 0.0
    )

    dual_price_ceiling = {
        "base_intrinsic": _r4(base_intrinsic),
        "required_mos": _r4(required_mos),
        "margin_of_safety_ceiling": _r4(mos_ceiling),
        "required_irr": _r4(required_irr),
        "holding_years": holding_years,
        "projected_exit_per_share": _r4(projected_exit_per_share),
        "target_return_ceiling": _r4(target_return_ceiling),
        "effective_buy_ceiling": _r4(effective_buy_ceiling),
        "binding_constraint": binding_constraint,
        "current_price": _r4(current_price),
        "upside_to_base_pct": _r4(upside_to_base_pct),
        "action_gate": action_gate,
        "action_gate_label": ACTION_GATE_LABELS[action_gate],
        "gate_reason": gate_reason,
    }

    return {
        "symbol": symbol,
        "company_name": company_name,
        "as_of": str(params.get("as_of") or _utc_now_iso()[:10]),
        "current_price": _r4(current_price),
        "three_statement_model": three_stmt,
        "dcf_valuation": {
            "bear": dcf_by_scenario["bear"],
            "base": dcf_by_scenario["base"],
            "bull": dcf_by_scenario["bull"],
            "per_share_range": {
                "bear": _r4(bear_intrinsic),
                "base": _r4(base_intrinsic),
                "bull": _r4(bull_intrinsic),
            },
        },
        "relative_valuation": relative_valuation,
        "implied_expectations": implied_expectations,
        "dual_price_ceiling": dual_price_ceiling,
        "balance_check_ok": three_stmt["balance_check_ok"],
        "action_gate": action_gate,
    }


def reconcile_orders(
    orders: list[dict[str, Any]],
    *,
    symbol: str = "",
    company_name: str = "",
    as_of: str | None = None,
) -> dict[str, Any]:
    """Deduplicate orders & compute net incremental obligations for supplemental contracts (Q529, Q538-Q542)."""
    seen_contract_ids: set[str] = set()
    # Maps (parent_or_contract_id, obligation_id) -> cumulative confirmed amount
    active_obligations: dict[tuple[str, str], float] = {}
    # Maps contract_id -> set of obligation_ids seen on that contract
    contract_obligations: dict[str, dict[str, float]] = {}
    # Maps signature (customer, obligation_id, amount, signed_date) for exact-duplicate fallback
    seen_signatures: set[tuple[str, str, float, str]] = set()

    audit_rows: list[dict[str, Any]] = []
    pending_items: list[dict[str, Any]] = []

    reported_gross_total = 0.0
    confirmed_net_total = 0.0
    duplicate_stripped_total = 0.0
    cancelled_total = 0.0
    deferred_total = 0.0
    pending_min_total = 0.0
    pending_max_total = 0.0

    counts = {
        "new_order": 0,
        "supplement_delta": 0,
        "duplicate_stripped": 0,
        "cancelled": 0,
        "deferred": 0,
        "pending_verification": 0,
    }

    for idx, raw in enumerate(orders):
        contract_id = str(raw.get("contract_id") or f"ORD-{idx + 1}").strip()
        parent_id = str(raw.get("parent_contract_id") or "").strip() or None
        obligation_id = str(raw.get("performance_obligation_id") or "OBL-DEFAULT").strip()
        customer = str(raw.get("customer") or "").strip()
        signed_date = str(raw.get("signed_date") or "").strip()
        payment_terms = str(raw.get("payment_terms") or "").strip()
        independent_payment = bool(raw.get("has_independent_payment_terms", False))
        event_type = str(raw.get("event_type") or "auto").strip().lower()
        evidence_status = str(raw.get("evidence_status") or "verified").strip().lower()
        note = str(raw.get("note") or "").strip()

        raw_amount = raw.get("amount")
        amount: float | None = (
            float(raw_amount)
            if isinstance(raw_amount, (int, float)) and not isinstance(raw_amount, bool)
            else None
        )
        if amount is not None and amount > 0:
            reported_gross_total += amount

        # 1. Missing/unverified evidence NEVER silently treated as zero
        if evidence_status == "missing" or amount is None:
            raw_min = raw.get("evidence_min_amount")
            raw_max = raw.get("evidence_max_amount")
            p_min = (
                float(raw_min)
                if isinstance(raw_min, (int, float)) and not isinstance(raw_min, bool)
                else 0.0
            )
            p_max = (
                float(raw_max)
                if isinstance(raw_max, (int, float)) and not isinstance(raw_max, bool)
                else (abs(amount) if amount is not None else 0.0)
            )
            if p_max < p_min:
                p_min, p_max = p_max, p_min
            pending_min_total += p_min
            pending_max_total += p_max
            counts["pending_verification"] += 1
            pending_row = {
                "contract_id": contract_id,
                "parent_contract_id": parent_id,
                "performance_obligation_id": obligation_id,
                "customer": customer,
                "reported_amount": _r4(amount) if amount is not None else None,
                "net_delta": None,
                "stripped_amount": 0.0,
                "pending_range": {"min": _r4(p_min), "max": _r4(p_max)},
                "classification": "pending_verification",
                "reason": "关键核验证据缺失，按原则不作零值处理，保留在待核证区间中单独列示",
                "note": note,
            }
            pending_items.append(pending_row)
            audit_rows.append(pending_row)
            continue

        # 2. Cancellation
        if event_type == "cancellation":
            target_root = parent_id or contract_id
            key = (target_root, obligation_id)
            prior_amt = active_obligations.get(key, 0.0)
            cancel_amt = min(abs(amount), prior_amt) if prior_amt > 0 else 0.0
            if prior_amt > 0:
                active_obligations[key] = prior_amt - cancel_amt
                if target_root in contract_obligations:
                    contract_obligations[target_root][obligation_id] = active_obligations[key]
            net_delta = -cancel_amt
            confirmed_net_total += net_delta
            cancelled_total += abs(amount)
            counts["cancelled"] += 1
            audit_rows.append(
                {
                    "contract_id": contract_id,
                    "parent_contract_id": parent_id,
                    "performance_obligation_id": obligation_id,
                    "customer": customer,
                    "reported_amount": _r4(amount),
                    "net_delta": _r4(net_delta),
                    "stripped_amount": 0.0,
                    "classification": "cancelled",
                    "reason": (
                        f"已核销主合同 {target_root} 履约义务 {obligation_id}，净扣减 {cancel_amt:.2f}"
                        if cancel_amt > 0
                        else "取消记录未对应已确认在手余额，净增量记 0"
                    ),
                    "note": note,
                }
            )
            continue

        # 3. Deferral (delivery deferred out of current window)
        if event_type == "deferral":
            deferred_total += abs(amount)
            counts["deferred"] += 1
            audit_rows.append(
                {
                    "contract_id": contract_id,
                    "parent_contract_id": parent_id,
                    "performance_obligation_id": obligation_id,
                    "customer": customer,
                    "reported_amount": _r4(amount),
                    "net_delta": 0.0,
                    "stripped_amount": 0.0,
                    "classification": "deferred",
                    "reason": "订单交付/验收递延至后续窗口，不计入当期新增确认净额",
                    "note": note,
                }
            )
            continue

        # 4. Exact duplicate check (same contract_id repeated, or identical customer+obligation+amount+date without independent terms)
        sig = (customer.lower(), obligation_id, round(amount, 4), signed_date)
        if contract_id in seen_contract_ids or (
            parent_id is None and not independent_payment and sig in seen_signatures
        ):
            duplicate_stripped_total += abs(amount)
            counts["duplicate_stripped"] += 1
            audit_rows.append(
                {
                    "contract_id": contract_id,
                    "parent_contract_id": parent_id,
                    "performance_obligation_id": obligation_id,
                    "customer": customer,
                    "reported_amount": _r4(amount),
                    "net_delta": 0.0,
                    "stripped_amount": _r4(abs(amount)),
                    "classification": "duplicate_stripped",
                    "reason": "与已入账合同/履约义务完全重复且无独立新增条款，已全额剔除重复口径",
                    "note": note,
                }
            )
            continue

        # 5. Supplemental / Amended contract reconciliation against parent_contract_id + obligation_id
        is_supplement = parent_id is not None or event_type in {"supplement", "amendment"}
        if is_supplement and parent_id is not None:
            parent_obls = contract_obligations.get(parent_id, {})
            parent_key = (parent_id, obligation_id)
            if obligation_id in parent_obls:
                prev_val = active_obligations.get(parent_key, parent_obls[obligation_id])
                if independent_payment:
                    # Explicit independent payment terms for an additional tranche on the same reference
                    net_delta = amount
                    stripped = 0.0
                    active_obligations[parent_key] = prev_val + net_delta
                    contract_obligations.setdefault(parent_id, {})[obligation_id] = (
                        active_obligations[parent_key]
                    )
                    confirmed_net_total += net_delta
                    counts["supplement_delta"] += 1
                    seen_contract_ids.add(contract_id)
                    audit_rows.append(
                        {
                            "contract_id": contract_id,
                            "parent_contract_id": parent_id,
                            "performance_obligation_id": obligation_id,
                            "customer": customer,
                            "reported_amount": _r4(amount),
                            "net_delta": _r4(net_delta),
                            "stripped_amount": _r4(stripped),
                            "classification": "supplement_delta",
                            "reason": f"补充协议具备独立付款条款({payment_terms or '已核验'})，全额计入净增量",
                            "note": note,
                        }
                    )
                elif amount > prev_val:
                    # Restated total contract value on same performance obligation -> ONLY real net delta
                    net_delta = amount - prev_val
                    stripped = prev_val
                    active_obligations[parent_key] = amount
                    contract_obligations.setdefault(parent_id, {})[obligation_id] = amount
                    confirmed_net_total += net_delta
                    duplicate_stripped_total += stripped
                    counts["supplement_delta"] += 1
                    seen_contract_ids.add(contract_id)
                    audit_rows.append(
                        {
                            "contract_id": contract_id,
                            "parent_contract_id": parent_id,
                            "performance_obligation_id": obligation_id,
                            "customer": customer,
                            "reported_amount": _r4(amount),
                            "net_delta": _r4(net_delta),
                            "stripped_amount": _r4(stripped),
                            "classification": "supplement_delta",
                            "reason": (
                                f"同履约义务 {obligation_id} 补充修订：剔除主合同已计基数 {stripped:.2f}，仅计真实净增量 {net_delta:.2f}"
                            ),
                            "note": note,
                        }
                    )
                else:
                    # Restated equal/smaller amount without cancellation -> duplicate stripped
                    duplicate_stripped_total += abs(amount)
                    counts["duplicate_stripped"] += 1
                    seen_contract_ids.add(contract_id)
                    audit_rows.append(
                        {
                            "contract_id": contract_id,
                            "parent_contract_id": parent_id,
                            "performance_obligation_id": obligation_id,
                            "customer": customer,
                            "reported_amount": _r4(amount),
                            "net_delta": 0.0,
                            "stripped_amount": _r4(abs(amount)),
                            "classification": "duplicate_stripped",
                            "reason": (
                                f"补充协议金额({amount:.2f})未超过主合同同履约义务基数({prev_val:.2f})且无独立付款条款，判定为重复口径"
                            ),
                            "note": note,
                        }
                    )
            else:
                # Distinct performance obligation under parent contract -> genuine incremental scope
                active_obligations[parent_key] = amount
                contract_obligations.setdefault(parent_id, {})[obligation_id] = amount
                confirmed_net_total += amount
                counts["supplement_delta"] += 1
                seen_contract_ids.add(contract_id)
                audit_rows.append(
                    {
                        "contract_id": contract_id,
                        "parent_contract_id": parent_id,
                        "performance_obligation_id": obligation_id,
                        "customer": customer,
                        "reported_amount": _r4(amount),
                        "net_delta": _r4(amount),
                        "stripped_amount": 0.0,
                        "classification": "supplement_delta",
                        "reason": f"主合同 {parent_id} 下新增独立履约义务 {obligation_id}，计入真实净增量",
                        "note": note,
                    }
                )
            continue

        # 6. Genuine new order
        seen_contract_ids.add(contract_id)
        seen_signatures.add(sig)
        active_obligations[(contract_id, obligation_id)] = amount
        contract_obligations.setdefault(contract_id, {})[obligation_id] = amount
        confirmed_net_total += amount
        counts["new_order"] += 1
        audit_rows.append(
            {
                "contract_id": contract_id,
                "parent_contract_id": parent_id,
                "performance_obligation_id": obligation_id,
                "customer": customer,
                "reported_amount": _r4(amount),
                "net_delta": _r4(amount),
                "stripped_amount": 0.0,
                "classification": "new_order",
                "reason": "独立新签主合同及履约义务，证据齐全，全额计入确认净额",
                "note": note,
            }
        )

    return {
        "symbol": symbol.strip().upper(),
        "company_name": company_name.strip(),
        "as_of": as_of or _utc_now_iso()[:10],
        "reported_gross_total": _r4(reported_gross_total),
        "confirmed_net_total": _r4(confirmed_net_total),
        "duplicate_stripped_total": _r4(duplicate_stripped_total),
        "cancelled_total": _r4(cancelled_total),
        "deferred_total": _r4(deferred_total),
        "pending_verification_range": {
            "min": _r4(pending_min_total),
            "max": _r4(pending_max_total),
            "item_count": len(pending_items),
            "note": (
                "存在证据缺失项，未按零值估算，已单独列示待核证区间"
                if pending_items
                else "全部订单条款均具备核验证据，无待核证缺口"
            ),
        },
        "effective_backlog_range": {
            "low": _r4(confirmed_net_total + pending_min_total),
            "high": _r4(confirmed_net_total + pending_max_total),
        },
        "counts_by_classification": counts,
        "audit_rows": audit_rows,
    }


def _connect_db(store_root: Path) -> sqlite3.Connection:
    db_path = Path(store_root) / DB_FILENAME
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS company_models (
            id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            symbol TEXT NOT NULL,
            company_name TEXT NOT NULL,
            as_of TEXT NOT NULL,
            current_price REAL NOT NULL,
            base_intrinsic REAL NOT NULL,
            bull_intrinsic REAL NOT NULL,
            bear_intrinsic REAL NOT NULL,
            effective_buy_ceiling REAL NOT NULL,
            action_gate TEXT NOT NULL,
            balance_check_ok INTEGER NOT NULL,
            request_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_company_models_owner_created
            ON company_models(owner, created_at DESC);

        CREATE TABLE IF NOT EXISTS order_reconciliations (
            id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            symbol TEXT NOT NULL,
            company_name TEXT NOT NULL,
            as_of TEXT NOT NULL,
            reported_gross_total REAL NOT NULL,
            confirmed_net_total REAL NOT NULL,
            duplicate_stripped_total REAL NOT NULL,
            pending_min REAL NOT NULL,
            pending_max REAL NOT NULL,
            request_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_order_reconciliations_owner_created
            ON order_reconciliations(owner, created_at DESC);
        """)
    return conn


class CompanyValuationStore:
    """Tenant-scoped SQLite store for 3-statement valuation models and order reconciliations."""

    def __init__(self, store_root: Path) -> None:
        self.store_root = Path(store_root)

    def run_and_persist_model(self, owner: str, params: dict[str, Any]) -> dict[str, Any]:
        result = evaluate_company_valuation(params)
        model_id = f"cmp_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()
        result["id"] = model_id
        result["owner"] = owner
        result["created_at"] = now

        val_range = result["dcf_valuation"]["per_share_range"]
        ceiling = result["dual_price_ceiling"]
        conn = _connect_db(self.store_root)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO company_models (
                        id, owner, symbol, company_name, as_of, current_price,
                        base_intrinsic, bull_intrinsic, bear_intrinsic,
                        effective_buy_ceiling, action_gate, balance_check_ok,
                        request_json, result_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        model_id,
                        owner,
                        result["symbol"],
                        result["company_name"],
                        result["as_of"],
                        float(result["current_price"]),
                        float(val_range["base"]),
                        float(val_range["bull"]),
                        float(val_range["bear"]),
                        float(ceiling["effective_buy_ceiling"]),
                        str(result["action_gate"]),
                        1 if result["balance_check_ok"] else 0,
                        json.dumps(params, ensure_ascii=False),
                        json.dumps(result, ensure_ascii=False),
                        now,
                    ),
                )
        finally:
            conn.close()

        log.info(
            "company_model_persisted owner=%s id=%s symbol=%s base=%s ceiling=%s gate=%s",
            owner,
            model_id,
            result["symbol"],
            val_range["base"],
            ceiling["effective_buy_ceiling"],
            result["action_gate"],
        )
        return result

    def list_models(
        self, owner: str, *, symbol: str | None = None, limit: int = 30
    ) -> list[dict[str, Any]]:
        conn = _connect_db(self.store_root)
        try:
            if symbol:
                rows = conn.execute(
                    """
                    SELECT result_json FROM company_models
                    WHERE owner = ? AND symbol = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, symbol.strip().upper(), max(1, min(limit, 100))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT result_json FROM company_models
                    WHERE owner = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, max(1, min(limit, 100))),
                ).fetchall()
            return [json.loads(r["result_json"]) for r in rows]
        finally:
            conn.close()

    def reconcile_and_persist_orders(
        self,
        owner: str,
        *,
        symbol: str,
        company_name: str,
        orders: list[dict[str, Any]],
        as_of: str | None = None,
    ) -> dict[str, Any]:
        result = reconcile_orders(
            orders,
            symbol=symbol,
            company_name=company_name,
            as_of=as_of,
        )
        audit_id = f"ord_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()
        result["id"] = audit_id
        result["owner"] = owner
        result["created_at"] = now

        pending = result["pending_verification_range"]
        conn = _connect_db(self.store_root)
        try:
            with conn:
                conn.execute(
                    """
                    INSERT INTO order_reconciliations (
                        id, owner, symbol, company_name, as_of,
                        reported_gross_total, confirmed_net_total, duplicate_stripped_total,
                        pending_min, pending_max, request_json, result_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        audit_id,
                        owner,
                        result["symbol"],
                        result["company_name"],
                        result["as_of"],
                        float(result["reported_gross_total"]),
                        float(result["confirmed_net_total"]),
                        float(result["duplicate_stripped_total"]),
                        float(pending["min"]),
                        float(pending["max"]),
                        json.dumps(
                            {
                                "symbol": symbol,
                                "company_name": company_name,
                                "as_of": as_of,
                                "orders": orders,
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(result, ensure_ascii=False),
                        now,
                    ),
                )
        finally:
            conn.close()

        log.info(
            "order_reconciliation_persisted owner=%s id=%s symbol=%s net=%s stripped=%s",
            owner,
            audit_id,
            result["symbol"],
            result["confirmed_net_total"],
            result["duplicate_stripped_total"],
        )
        return result

    def list_order_audits(
        self, owner: str, *, symbol: str | None = None, limit: int = 30
    ) -> list[dict[str, Any]]:
        conn = _connect_db(self.store_root)
        try:
            if symbol:
                rows = conn.execute(
                    """
                    SELECT result_json FROM order_reconciliations
                    WHERE owner = ? AND symbol = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, symbol.strip().upper(), max(1, min(limit, 100))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT result_json FROM order_reconciliations
                    WHERE owner = ?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (owner, max(1, min(limit, 100))),
                ).fetchall()
            return [json.loads(r["result_json"]) for r in rows]
        finally:
            conn.close()

    def overview(self, owner: str) -> dict[str, Any]:
        models = self.list_models(owner, limit=10)
        audits = self.list_order_audits(owner, limit=10)
        conn = _connect_db(self.store_root)
        try:
            model_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       SUM(CASE WHEN action_gate = 'ready_for_deliberation' THEN 1 ELSE 0 END) AS ready_cnt
                FROM company_models WHERE owner = ?
                """,
                (owner,),
            ).fetchone()
            audit_row = conn.execute(
                """
                SELECT COUNT(*) AS cnt,
                       COALESCE(SUM(confirmed_net_total), 0.0) AS net_sum,
                       COALESCE(SUM(duplicate_stripped_total), 0.0) AS stripped_sum,
                       COALESCE(SUM(pending_min), 0.0) AS pending_min_sum,
                       COALESCE(SUM(pending_max), 0.0) AS pending_max_sum
                FROM order_reconciliations WHERE owner = ?
                """,
                (owner,),
            ).fetchone()
        finally:
            conn.close()

        return {
            "model_count": int(model_row["cnt"] or 0),
            "ready_for_deliberation_count": int(model_row["ready_cnt"] or 0),
            "recent_models": models[:5],
            "order_audit_count": int(audit_row["cnt"] or 0),
            "confirmed_net_total": _r4(float(audit_row["net_sum"] or 0.0)),
            "duplicate_stripped_total": _r4(float(audit_row["stripped_sum"] or 0.0)),
            "pending_verification_range": {
                "min": _r4(float(audit_row["pending_min_sum"] or 0.0)),
                "max": _r4(float(audit_row["pending_max_sum"] or 0.0)),
            },
            "recent_order_audits": audits[:5],
        }
