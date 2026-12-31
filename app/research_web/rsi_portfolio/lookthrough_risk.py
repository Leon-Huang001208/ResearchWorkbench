"""Multi-layer look-through risk engine & optimal trim planner (Q124-Q127, Q294, Q419-Q420, Q457-Q463).

Strict invariants:
- Expands direct stocks + ETF/fund constituent weights down to `company`, `sector`,
  `shared_customer`, and `supply_chain_node`.
- Explicitly tracks `covered_weight` and `unknown_weight` — NEVER hides unmapped holdings.
- Hard risk limits are NEVER auto-relaxed (`auto_relax_allowed: False`).
- Optimal trim planner ranks eligible holdings by lowest forgone expected return per unit
  of risk reduced, respects integer lot sizes (`lot_size=100`), transaction fees, and
  sellable quantity, and returns ranked comparison scenarios (`no_action`,
  `min_trim_to_limit`, `buffered_trim`).
"""

from __future__ import annotations

import logging
import math
from typing import Any

log = logging.getLogger(__name__)

AUTO_RELAX_ALLOWED = False
DEFAULT_LIMITS: dict[str, float] = {
    "max_single_company": 0.15,
    "max_sector": 0.30,
    "max_shared_customer": 0.25,
    "max_supply_chain_node": 0.25,
    "max_drawdown_budget": 0.15,
}
_EPS = 1e-9


class LookthroughRiskError(Exception):
    """Domain error raised by look-through risk or trim planning."""

    def __init__(self, message: str, code: str = "lookthrough_risk_error", status: int = 422):
        super().__init__(message)
        self.code = code
        self.status = status


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None or isinstance(value, bool):
        return default
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed):
        return default
    return parsed


def _normalize_holdings(
    holdings: list[dict[str, Any]],
    *,
    portfolio_nav: float | None = None,
) -> tuple[list[dict[str, Any]], float]:
    if not isinstance(holdings, list):
        raise LookthroughRiskError("holdings 必须是列表", "invalid_holdings", 422)

    computed_mv_sum = 0.0
    prepared: list[dict[str, Any]] = []
    for raw in holdings:
        sec_id = str(raw.get("security_id") or "").strip()
        if not sec_id:
            raise LookthroughRiskError("持仓缺少 security_id", "security_id_required", 422)
        qty = max(0.0, _safe_float(raw.get("quantity"), 0.0))
        price = max(0.0, _safe_float(raw.get("price", raw.get("market_price")), 0.0))
        mv = _safe_float(raw.get("market_value"), -1.0)
        if mv < 0:
            mv = qty * price if (qty > 0 and price > 0) else 0.0
        weight = _safe_float(raw.get("weight"), -1.0)
        computed_mv_sum += mv
        sellable_raw = raw.get("sellable_quantity")
        sellable_qty = (
            qty if sellable_raw is None else max(0.0, min(qty, _safe_float(sellable_raw, 0.0)))
        )
        lot_size = max(1, int(_safe_float(raw.get("lot_size"), 100.0)))
        prepared.append(
            {
                "security_id": sec_id,
                "name": str(raw.get("name") or sec_id),
                "holding_type": str(raw.get("holding_type") or "stock").strip().lower(),
                "company_id": str(raw.get("company_id") or sec_id).strip(),
                "sector": str(raw.get("sector") or "").strip(),
                "shared_customers": list(raw.get("shared_customers") or []),
                "supply_chain_nodes": list(raw.get("supply_chain_nodes") or []),
                "quantity": qty,
                "sellable_quantity": sellable_qty,
                "price": price,
                "market_value": mv,
                "raw_weight": weight,
                "lot_size": lot_size,
                "expected_return": _safe_float(raw.get("expected_return"), 0.08),
                "fee_bps": max(0.0, _safe_float(raw.get("fee_bps"), 10.0)),
            }
        )

    nav = _safe_float(portfolio_nav, 0.0)
    if nav <= _EPS:
        nav = computed_mv_sum

    for item in prepared:
        if item["raw_weight"] >= 0:
            item["weight"] = item["raw_weight"]
            if item["market_value"] <= _EPS and nav > _EPS:
                item["market_value"] = item["weight"] * nav
        elif nav > _EPS:
            item["weight"] = item["market_value"] / nav
        else:
            item["weight"] = 0.0

    return prepared, nav


def compute_lookthrough_risk(
    holdings: list[dict[str, Any]],
    *,
    lookthrough_map: dict[str, list[dict[str, Any]]] | None = None,
    entity_metadata: dict[str, dict[str, Any]] | None = None,
    limits: dict[str, float] | None = None,
    drawdown_pct: float = 0.0,
    portfolio_nav: float | None = None,
) -> dict[str, Any]:
    """Expand direct stocks & ETF/fund constituents to multi-layer risk exposures.

    Explicitly separates `covered_weight` and `unknown_weight` so unmapped fund sleeves
    or missing metadata are NEVER silently hidden.
    """
    norm_holdings, nav = _normalize_holdings(holdings, portfolio_nav=portfolio_nav)
    lt_map = lookthrough_map or {}
    meta_map = entity_metadata or {}
    active_limits = dict(DEFAULT_LIMITS)
    if limits:
        for key, val in limits.items():
            if val is not None:
                parsed = _safe_float(val, -1.0)
                if parsed < 0:
                    raise LookthroughRiskError(f"风控上限 {key} 不能为负数", "invalid_limit", 422)
                active_limits[key] = parsed

    exposures: dict[str, dict[str, dict[str, Any]]] = {
        "company": {},
        "sector": {},
        "shared_customer": {},
        "supply_chain_node": {},
    }
    # Per-holding sensitivity map: holding_security_id -> { (dim, key): sensitivity_ratio }
    holding_sensitivities: dict[str, dict[tuple[str, str], float]] = {}

    def _add_exposure(
        dim: str,
        key: str,
        weight_contrib: float,
        source_sec_id: str,
        source_type: str,
        sensitivity_ratio: float,
    ) -> None:
        if weight_contrib <= _EPS or not key:
            return
        bucket = exposures[dim].setdefault(
            key,
            {
                "key": key,
                "exposure": 0.0,
                "direct_exposure": 0.0,
                "indirect_exposure": 0.0,
                "contributors": {},
            },
        )
        bucket["exposure"] += weight_contrib
        if source_type == "direct":
            bucket["direct_exposure"] += weight_contrib
        else:
            bucket["indirect_exposure"] += weight_contrib
        bucket["contributors"][source_sec_id] = (
            bucket["contributors"].get(source_sec_id, 0.0) + weight_contrib
        )
        sens = holding_sensitivities.setdefault(source_sec_id, {})
        sens[(dim, key)] = sens.get((dim, key), 0.0) + sensitivity_ratio

    covered_weight = 0.0
    unknown_weight = 0.0
    cash_weight = 0.0
    unmapped_details: list[dict[str, Any]] = []
    sector_unknown_weight = 0.0

    for h in norm_holdings:
        w = h["weight"]
        if w <= _EPS:
            continue
        sec_id = h["security_id"]
        h_type = h["holding_type"]

        if h_type == "cash":
            cash_weight += w
            continue

        if h_type in {"etf", "fund"}:
            constituents = lt_map.get(sec_id) or []
            if not constituents:
                unknown_weight += w
                sector_unknown_weight += w
                unmapped_details.append(
                    {
                        "security_id": sec_id,
                        "name": h["name"],
                        "unknown_weight": round(w, 6),
                        "reason": "missing_fund_constituent_lookthrough",
                    }
                )
                continue

            mapped_frac = 0.0
            for c in constituents:
                c_frac = max(0.0, _safe_float(c.get("weight"), 0.0))
                if c_frac <= _EPS:
                    continue
                mapped_frac += c_frac
                c_comp = str(c.get("company_id") or c.get("security_id") or "").strip()
                meta = meta_map.get(c_comp, {})
                c_sector = str(c.get("sector") or meta.get("sector") or "").strip()
                c_customers = list(c.get("shared_customers") or meta.get("shared_customers") or [])
                c_nodes = list(c.get("supply_chain_nodes") or meta.get("supply_chain_nodes") or [])

                eff_w = w * c_frac
                if c_comp:
                    _add_exposure("company", c_comp, eff_w, sec_id, "indirect", c_frac)
                if c_sector:
                    _add_exposure("sector", c_sector, eff_w, sec_id, "indirect", c_frac)
                else:
                    sector_unknown_weight += eff_w
                for cust in c_customers:
                    cust_key = str(cust).strip()
                    if cust_key:
                        _add_exposure(
                            "shared_customer", cust_key, eff_w, sec_id, "indirect", c_frac
                        )
                for node in c_nodes:
                    node_key = str(node).strip()
                    if node_key:
                        _add_exposure(
                            "supply_chain_node", node_key, eff_w, sec_id, "indirect", c_frac
                        )

            capped_mapped = min(1.0, mapped_frac)
            covered_weight += w * capped_mapped
            unmapped_frac = max(0.0, 1.0 - capped_mapped)
            if unmapped_frac > _EPS:
                u_w = w * unmapped_frac
                unknown_weight += u_w
                sector_unknown_weight += u_w
                unmapped_details.append(
                    {
                        "security_id": sec_id,
                        "name": h["name"],
                        "unknown_weight": round(u_w, 6),
                        "reason": "partial_fund_constituent_coverage",
                    }
                )
        else:
            # Direct equity/security holding
            comp_id = h["company_id"] or sec_id
            meta = meta_map.get(comp_id) or meta_map.get(sec_id) or {}
            sector = h["sector"] or str(meta.get("sector") or "").strip()
            customers = h["shared_customers"] or list(meta.get("shared_customers") or [])
            nodes = h["supply_chain_nodes"] or list(meta.get("supply_chain_nodes") or [])

            covered_weight += w
            _add_exposure("company", comp_id, w, sec_id, "direct", 1.0)
            if sector:
                _add_exposure("sector", sector, w, sec_id, "direct", 1.0)
            else:
                sector_unknown_weight += w
            for cust in customers:
                cust_key = str(cust).strip()
                if cust_key:
                    _add_exposure("shared_customer", cust_key, w, sec_id, "direct", 1.0)
            for node in nodes:
                node_key = str(node).strip()
                if node_key:
                    _add_exposure("supply_chain_node", node_key, w, sec_id, "direct", 1.0)

    # Evaluate hard limits (NEVER auto-relax)
    dim_to_limit_key = {
        "company": "max_single_company",
        "sector": "max_sector",
        "shared_customer": "max_shared_customer",
        "supply_chain_node": "max_supply_chain_node",
    }
    breaches: list[dict[str, Any]] = []
    formatted_exposures: dict[str, list[dict[str, Any]]] = {}

    for dim, limit_key in dim_to_limit_key.items():
        lim = active_limits.get(limit_key, 1.0)
        rows = sorted(
            exposures[dim].values(),
            key=lambda item: (-item["exposure"], item["key"]),
        )
        formatted_rows: list[dict[str, Any]] = []
        for item in rows:
            exp_val = item["exposure"]
            excess = max(0.0, exp_val - lim)
            breached = exp_val > lim + _EPS
            entry = {
                "dimension": dim,
                "key": item["key"],
                "exposure": round(exp_val, 6),
                "direct_exposure": round(item["direct_exposure"], 6),
                "indirect_exposure": round(item["indirect_exposure"], 6),
                "limit": round(lim, 6),
                "excess": round(excess, 6),
                "status": "breached" if breached else "ok",
                "contributors": {k: round(v, 6) for k, v in sorted(item["contributors"].items())},
            }
            formatted_rows.append(entry)
            if breached:
                breaches.append(entry)
        formatted_exposures[dim] = formatted_rows

    dd_val = max(0.0, _safe_float(drawdown_pct, 0.0))
    dd_limit = active_limits.get("max_drawdown_budget", 0.15)
    dd_breached = dd_val > dd_limit + _EPS
    drawdown_status = {
        "current_drawdown": round(dd_val, 6),
        "max_drawdown_budget": round(dd_limit, 6),
        "excess": round(max(0.0, dd_val - dd_limit), 6),
        "status": "breached" if dd_breached else "ok",
    }
    if dd_breached:
        breaches.append(
            {
                "dimension": "drawdown_budget",
                "key": "portfolio_drawdown",
                "exposure": round(dd_val, 6),
                "direct_exposure": round(dd_val, 6),
                "indirect_exposure": 0.0,
                "limit": round(dd_limit, 6),
                "excess": round(dd_val - dd_limit, 6),
                "status": "breached",
                "contributors": {},
            }
        )

    total_invested = covered_weight + unknown_weight
    coverage_ratio = (covered_weight / total_invested) if total_invested > _EPS else 1.0

    log.info(
        "rsi_portfolio_lookthrough_computed",
        extra={
            "holding_count": len(norm_holdings),
            "breach_count": len(breaches),
            "unknown_weight": round(unknown_weight, 6),
        },
    )

    return {
        "overall_status": "breached" if breaches else "compliant",
        "auto_relax_allowed": AUTO_RELAX_ALLOWED,
        "breach_count": len(breaches),
        "breaches": breaches,
        "limits": {k: round(v, 6) for k, v in active_limits.items()},
        "portfolio_nav": round(nav, 6),
        "covered_weight": round(covered_weight, 6),
        "unknown_weight": round(unknown_weight, 6),
        "sector_unknown_weight": round(sector_unknown_weight, 6),
        "cash_weight": round(cash_weight, 6),
        "coverage_ratio": round(coverage_ratio, 6),
        "unmapped_details": unmapped_details,
        "drawdown_status": drawdown_status,
        "exposures": formatted_exposures,
        "_holding_sensitivities": {
            sec: {f"{d}:{k}": round(v, 6) for (d, k), v in smap.items()}
            for sec, smap in holding_sensitivities.items()
        },
    }


def _simulate_trim_scenario(
    *,
    scenario_id: str,
    label: str,
    norm_holdings: list[dict[str, Any]],
    nav: float,
    lookthrough_map: dict[str, list[dict[str, Any]]] | None,
    entity_metadata: dict[str, dict[str, Any]] | None,
    target_limits: dict[str, float],
    hard_limits: dict[str, float],
    drawdown_pct: float,
) -> dict[str, Any]:
    """Greedy optimal trim solver ordering by lowest forgone expected return per risk unit."""
    working = [dict(h) for h in norm_holdings]
    trades_by_sec: dict[str, dict[str, Any]] = {}

    if scenario_id != "no_action":
        max_iterations = 64
        for _ in range(max_iterations):
            current = compute_lookthrough_risk(
                working,
                lookthrough_map=lookthrough_map,
                entity_metadata=entity_metadata,
                limits=target_limits,
                drawdown_pct=drawdown_pct,
                portfolio_nav=nav,
            )
            actionable_breaches = [
                b for b in current["breaches"] if b["dimension"] != "drawdown_budget"
            ]
            if not actionable_breaches:
                break

            sens_map = current["_holding_sensitivities"]
            breach_keys = {f"{b['dimension']}:{b['key']}": b["excess"] for b in actionable_breaches}

            candidates: list[tuple[float, str, dict[str, Any], float, float]] = []
            for h in working:
                if h["holding_type"] == "cash" or h["weight"] <= _EPS:
                    continue
                sec_id = h["security_id"]
                sec_sens = sens_map.get(sec_id, {})
                total_risk_unit = sum(
                    sec_sens.get(bk, 0.0) for bk in breach_keys if sec_sens.get(bk, 0.0) > _EPS
                )
                if total_risk_unit <= _EPS:
                    continue

                lot_size = h["lot_size"]
                price = h["price"]
                sellable_qty = h["sellable_quantity"]
                if price > _EPS and nav > _EPS:
                    max_lots = math.floor((sellable_qty + _EPS) / lot_size)
                    if max_lots <= 0:
                        continue
                    max_sell_w = (max_lots * lot_size * price) / nav
                else:
                    max_sell_w = h["weight"]
                    if max_sell_w <= _EPS:
                        continue

                effective_forgone = h["expected_return"] + (h["fee_bps"] / 10000.0)
                cost_per_risk_unit = effective_forgone / total_risk_unit
                candidates.append((cost_per_risk_unit, sec_id, h, total_risk_unit, max_sell_w))

            if not candidates:
                break

            # Lowest forgone expected return per unit of risk reduced first
            candidates.sort(key=lambda item: (item[0], item[1]))
            cost_ratio, sec_id, chosen, risk_per_w, max_sell_w = candidates[0]
            sec_sens = sens_map.get(sec_id, {})

            # Determine required weight trim to resolve the most demanding breach touched by this holding
            needed_weights = [
                excess / sec_sens[bk]
                for bk, excess in breach_keys.items()
                if sec_sens.get(bk, 0.0) > _EPS
            ]
            req_w = min(max(needed_weights), max_sell_w)

            lot_size = chosen["lot_size"]
            price = chosen["price"]
            if price > _EPS and nav > _EPS:
                raw_shares = (req_w * nav) / price
                lots_needed = math.ceil((raw_shares - _EPS) / lot_size)
                max_lots = math.floor((chosen["sellable_quantity"] + _EPS) / lot_size)
                sell_lots = max(1, min(lots_needed, max_lots))
                sell_qty = float(sell_lots * lot_size)
                sell_val = sell_qty * price
                sell_w = sell_val / nav
            else:
                sell_w = min(req_w, chosen["weight"])
                sell_val = sell_w * nav
                sell_qty = 0.0

            if sell_w <= _EPS:
                break

            fee_amt = sell_val * (chosen["fee_bps"] / 10000.0)
            forgone_ret_weight = sell_w * chosen["expected_return"]
            risk_reduced = sell_w * risk_per_w

            # Mutate working holding & move proceeds into cash
            chosen["weight"] = max(0.0, chosen["weight"] - sell_w)
            chosen["raw_weight"] = chosen["weight"]
            chosen["market_value"] = max(0.0, chosen["market_value"] - sell_val)
            if sell_qty > 0:
                chosen["quantity"] = max(0.0, chosen["quantity"] - sell_qty)
                chosen["sellable_quantity"] = max(0.0, chosen["sellable_quantity"] - sell_qty)

            rec = trades_by_sec.setdefault(
                sec_id,
                {
                    "security_id": sec_id,
                    "name": chosen["name"],
                    "lot_size": lot_size,
                    "price": round(price, 6),
                    "sell_quantity": 0.0,
                    "sell_value": 0.0,
                    "sell_weight": 0.0,
                    "fee_bps": chosen["fee_bps"],
                    "fee_amount": 0.0,
                    "expected_return": chosen["expected_return"],
                    "forgone_expected_return": 0.0,
                    "risk_reduced": 0.0,
                    "forgone_return_per_risk_unit": round(cost_ratio, 6),
                },
            )
            rec["sell_quantity"] += sell_qty
            rec["sell_value"] += sell_val
            rec["sell_weight"] += sell_w
            rec["fee_amount"] += fee_amt
            rec["forgone_expected_return"] += forgone_ret_weight
            rec["risk_reduced"] += risk_reduced

    # Evaluate final compliance strictly against HARD limits
    post_risk = compute_lookthrough_risk(
        working,
        lookthrough_map=lookthrough_map,
        entity_metadata=entity_metadata,
        limits=hard_limits,
        drawdown_pct=drawdown_pct,
        portfolio_nav=nav,
    )
    post_risk.pop("_holding_sensitivities", None)

    trades = []
    for item in trades_by_sec.values():
        trades.append(
            {
                **item,
                "sell_quantity": round(item["sell_quantity"], 6),
                "sell_value": round(item["sell_value"], 6),
                "sell_weight": round(item["sell_weight"], 6),
                "fee_amount": round(item["fee_amount"], 6),
                "forgone_expected_return": round(item["forgone_expected_return"], 6),
                "risk_reduced": round(item["risk_reduced"], 6),
            }
        )
    trades.sort(key=lambda t: (t["forgone_return_per_risk_unit"], t["security_id"]))

    total_sell_value = sum(t["sell_value"] for t in trades)
    total_sell_weight = sum(t["sell_weight"] for t in trades)
    total_fees = sum(t["fee_amount"] for t in trades)
    total_forgone = sum(t["forgone_expected_return"] for t in trades)
    residual_breaches = [b for b in post_risk["breaches"] if b["dimension"] != "drawdown_budget"]
    resolved = len(residual_breaches) == 0

    infeasible_reason = ""
    if scenario_id != "no_action" and not resolved:
        infeasible_reason = "可卖份额或整数手数受限，无法完全消除所有穿透超限，禁止自动放宽风控上限"

    return {
        "scenario_id": scenario_id,
        "label": label,
        "trades": trades,
        "trade_count": len(trades),
        "total_sell_value": round(total_sell_value, 6),
        "total_sell_weight": round(total_sell_weight, 6),
        "total_fees": round(total_fees, 6),
        "total_forgone_expected_return": round(total_forgone, 6),
        "resolved_all_breaches": resolved,
        "remaining_breach_count": len(residual_breaches),
        "infeasible_reason": infeasible_reason,
        "post_risk": post_risk,
    }


def plan_risk_trim(
    holdings: list[dict[str, Any]],
    *,
    lookthrough_map: dict[str, list[dict[str, Any]]] | None = None,
    entity_metadata: dict[str, dict[str, Any]] | None = None,
    limits: dict[str, float] | None = None,
    drawdown_pct: float = 0.0,
    portfolio_nav: float | None = None,
    buffer_ratio: float = 0.05,
) -> dict[str, Any]:
    """Generate ranked trim comparison scenarios (`no_action`, `min_trim_to_limit`, `buffered_trim`)."""
    if buffer_ratio < 0 or buffer_ratio >= 0.5:
        raise LookthroughRiskError(
            "buffer_ratio 必须在 [0, 0.5) 范围内", "invalid_buffer_ratio", 422
        )

    norm_holdings, nav = _normalize_holdings(holdings, portfolio_nav=portfolio_nav)
    hard_limits = dict(DEFAULT_LIMITS)
    if limits:
        for key, val in limits.items():
            if val is not None:
                hard_limits[key] = _safe_float(val, hard_limits.get(key, 1.0))

    buffered_limits = {
        key: (val * (1.0 - buffer_ratio) if key != "max_drawdown_budget" else val)
        for key, val in hard_limits.items()
    }

    baseline = compute_lookthrough_risk(
        norm_holdings,
        lookthrough_map=lookthrough_map,
        entity_metadata=entity_metadata,
        limits=hard_limits,
        drawdown_pct=drawdown_pct,
        portfolio_nav=nav,
    )
    baseline.pop("_holding_sensitivities", None)

    no_action = _simulate_trim_scenario(
        scenario_id="no_action",
        label="维持现状（不减仓）",
        norm_holdings=norm_holdings,
        nav=nav,
        lookthrough_map=lookthrough_map,
        entity_metadata=entity_metadata,
        target_limits=hard_limits,
        hard_limits=hard_limits,
        drawdown_pct=drawdown_pct,
    )
    min_trim = _simulate_trim_scenario(
        scenario_id="min_trim_to_limit",
        label="最小合规减仓（压至上限）",
        norm_holdings=norm_holdings,
        nav=nav,
        lookthrough_map=lookthrough_map,
        entity_metadata=entity_metadata,
        target_limits=hard_limits,
        hard_limits=hard_limits,
        drawdown_pct=drawdown_pct,
    )
    buffered_trim = _simulate_trim_scenario(
        scenario_id="buffered_trim",
        label=f"安全垫减仓（预留 {round(buffer_ratio * 100)}% 缓冲）",
        norm_holdings=norm_holdings,
        nav=nav,
        lookthrough_map=lookthrough_map,
        entity_metadata=entity_metadata,
        target_limits=buffered_limits,
        hard_limits=hard_limits,
        drawdown_pct=drawdown_pct,
    )

    scenarios = [min_trim, buffered_trim, no_action]
    # Rank: compliant scenarios first, then lower forgone expected return + fees
    scenarios.sort(
        key=lambda s: (
            0 if s["resolved_all_breaches"] else 1,
            s["remaining_breach_count"],
            s["total_forgone_expected_return"] + (s["total_fees"] / nav if nav > _EPS else 0.0),
            0 if s["scenario_id"] == "min_trim_to_limit" else 1,
        )
    )
    for idx, sc in enumerate(scenarios, start=1):
        sc["rank"] = idx

    return {
        "auto_relax_allowed": AUTO_RELAX_ALLOWED,
        "buffer_ratio": buffer_ratio,
        "baseline_risk": baseline,
        "recommended_scenario_id": scenarios[0]["scenario_id"],
        "scenarios": scenarios,
    }
