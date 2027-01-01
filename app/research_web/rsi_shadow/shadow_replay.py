"""Shadow Account Divergence Pinpointing & Single-Variable Rule Counterfactual Replay.

Strict architectural invariants:
- Pure Python stdlib + sqlite3 via `csv_importer` (ZERO third-party deps).
- `live_execution_enabled` is ALWAYS `False` (strictly read-only review & counterfactual replay).
- Reconstructs Actual Personal Path and Baseline Simulation Path from the EXACT same
  `initial_cash` and starting date.
- Pinpoints the earliest observable divergence across:
  `timing_delay`, `price_slippage`, `size_mismatch`, `missed_signal`, `extra_manual_trade`.
- Explicitly tags any date with missing market price for a held symbol as `insufficient_evidence`
  (NEVER fabricates or forward-fills missing prices).
- Single-variable rule counterfactual replay enforces changing strictly ONE rule at a time:
  `drop_top_holding` | `cap_single_weight` | `tighten_stop_loss` | `zero_timing_delay` | `halve_slippage`.
"""

from __future__ import annotations

import logging
import math
import re
from datetime import date, datetime
from typing import Any

from .csv_importer import LIVE_EXECUTION_ENABLED, ShadowAccountError, list_shadow_fills

log = logging.getLogger(__name__)

ALLOWED_RULE_KINDS = frozenset(
    {
        "drop_top_holding",
        "cap_single_weight",
        "tighten_stop_loss",
        "zero_timing_delay",
        "halve_slippage",
    }
)

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_EPS = 1e-9
_MAX_MATCH_WINDOW_DAYS = 10
_SIZE_REL_TOL = 0.01
_SLIPPAGE_BPS_THRESHOLD = 1.0


def _parse_iso_date(raw: Any, field: str) -> date:
    text = str(raw or "").strip().split()[0].split("T")[0]
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ShadowAccountError(
            f"{field} 必须是合法 YYYY-MM-DD 日期: {raw!r}",
            "invalid_date",
            422,
        ) from exc


def _require_positive_float(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ShadowAccountError(f"{field} 不能为布尔值", "invalid_numeric", 422)
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ShadowAccountError(f"{field} 必须是有效数字", "invalid_numeric", 422) from exc
    if not math.isfinite(parsed) or parsed <= 0.0:
        raise ShadowAccountError(f"{field} 必须大于 0", "invalid_numeric", 422)
    return parsed


def _require_non_negative_float(value: Any, field: str, default: float = 0.0) -> float:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ShadowAccountError(f"{field} 不能为布尔值", "invalid_numeric", 422)
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise ShadowAccountError(f"{field} 必须是有效数字", "invalid_numeric", 422) from exc
    if not math.isfinite(parsed) or parsed < 0.0:
        raise ShadowAccountError(f"{field} 不能为负数", "invalid_numeric", 422)
    return parsed


def _normalize_price_path(
    price_path: dict[str, dict[str, float]],
) -> dict[str, dict[str, float]]:
    """Normalize either `{date: {symbol: price}}` or `{symbol: {date: price}}` to `{date: {symbol: price}}`."""
    if not isinstance(price_path, dict):
        raise ShadowAccountError("price_path 必须是字典映射", "invalid_price_path", 422)
    if not price_path:
        return {}

    date_first_votes = 0
    symbol_first_votes = 0
    for outer_k, inner in price_path.items():
        if _ISO_DATE_RE.match(str(outer_k).strip()):
            date_first_votes += 1
        elif isinstance(inner, dict) and any(_ISO_DATE_RE.match(str(ik).strip()) for ik in inner):
            symbol_first_votes += 1

    normalized: dict[str, dict[str, float]] = {}
    if symbol_first_votes > date_first_votes:
        for sym, date_map in price_path.items():
            if not isinstance(date_map, dict):
                continue
            sym_clean = str(sym).strip().upper()
            for dt_key, px in date_map.items():
                dt_iso = _parse_iso_date(dt_key, "price_path.date").isoformat()
                if px is None or isinstance(px, bool):
                    continue
                try:
                    val = float(px)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(val) and val > 0.0:
                    normalized.setdefault(dt_iso, {})[sym_clean] = val
    else:
        for dt_key, sym_map in price_path.items():
            dt_iso = _parse_iso_date(dt_key, "price_path.date").isoformat()
            normalized.setdefault(dt_iso, {})
            if not isinstance(sym_map, dict):
                continue
            for sym, px in sym_map.items():
                sym_clean = str(sym).strip().upper()
                if px is None or isinstance(px, bool):
                    continue
                try:
                    val = float(px)
                except (TypeError, ValueError):
                    continue
                if math.isfinite(val) and val > 0.0:
                    normalized[dt_iso][sym_clean] = val
    return normalized


def _normalize_signals(signals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for idx, sig in enumerate(signals):
        if not isinstance(sig, dict):
            raise ShadowAccountError(f"simulation_signals[{idx}] 必须是对象", "invalid_signal", 422)
        raw_date = sig.get("trade_date") or sig.get("date")
        dt = _parse_iso_date(raw_date, f"simulation_signals[{idx}].date").isoformat()
        symbol = str(sig.get("symbol") or sig.get("security_id") or "").strip().upper()
        if not symbol:
            raise ShadowAccountError(
                f"simulation_signals[{idx}] 缺少 symbol", "invalid_signal", 422
            )
        side = str(sig.get("side") or sig.get("action") or "").strip().lower()
        if side not in ("buy", "sell"):
            raise ShadowAccountError(
                f"simulation_signals[{idx}].side 必须为 buy 或 sell", "invalid_signal", 422
            )
        qty = _require_positive_float(
            sig.get("qty") or sig.get("quantity"), f"simulation_signals[{idx}].qty"
        )
        price = _require_positive_float(sig.get("price"), f"simulation_signals[{idx}].price")
        fee = _require_non_negative_float(sig.get("fee"), f"simulation_signals[{idx}].fee", 0.0)
        tax = _require_non_negative_float(sig.get("tax"), f"simulation_signals[{idx}].tax", 0.0)
        out.append(
            {
                "trade_date": dt,
                "symbol": symbol,
                "name": str(sig.get("name") or "").strip(),
                "side": side,
                "qty": qty,
                "price": price,
                "fee": fee,
                "tax": tax,
            }
        )
    out.sort(key=lambda x: (x["trade_date"], 0 if x["side"] == "sell" else 1, x["symbol"]))
    return out


def _normalize_fills(fills: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for idx, f in enumerate(fills):
        dt = _parse_iso_date(
            f.get("trade_date") or f.get("date"), f"fills[{idx}].trade_date"
        ).isoformat()
        symbol = str(f.get("symbol") or "").strip().upper()
        side = str(f.get("side") or "").strip().lower()
        qty = _require_positive_float(f.get("qty"), f"fills[{idx}].qty")
        price = _require_positive_float(f.get("price"), f"fills[{idx}].price")
        fee = _require_non_negative_float(f.get("fee"), f"fills[{idx}].fee", 0.0)
        tax = _require_non_negative_float(f.get("tax"), f"fills[{idx}].tax", 0.0)
        out.append(
            {
                "trade_date": dt,
                "symbol": symbol,
                "name": str(f.get("name") or "").strip(),
                "side": side,
                "qty": qty,
                "price": price,
                "fee": fee,
                "tax": tax,
            }
        )
    out.sort(key=lambda x: (x["trade_date"], 0 if x["side"] == "sell" else 1, x["symbol"]))
    return out


def _latest_valid_price(
    price_by_date: dict[str, dict[str, float]],
    symbol: str,
) -> float | None:
    for dt in sorted(price_by_date.keys(), reverse=True):
        px = price_by_date[dt].get(symbol)
        if px is not None and math.isfinite(px) and px > 0.0:
            return px
    return None


def _reconstruct_path(
    *,
    trades: list[dict[str, Any]],
    all_dates: list[str],
    price_by_date: dict[str, dict[str, float]],
    initial_cash: float,
    clamp_sells: bool = False,
) -> dict[str, Any]:
    cash = float(initial_cash)
    positions: dict[str, float] = {}
    trades_by_date: dict[str, list[dict[str, Any]]] = {}
    for tr in trades:
        trades_by_date.setdefault(tr["trade_date"], []).append(tr)

    nav_series: list[dict[str, Any]] = []
    insufficient_evidence_dates: list[str] = []
    total_fees_and_taxes = 0.0
    executed_count = 0

    for dt in all_dates:
        day_trades = sorted(
            trades_by_date.get(dt, []),
            key=lambda x: (0 if x["side"] == "sell" else 1, x["symbol"]),
        )
        for tr in day_trades:
            sym = tr["symbol"]
            side = tr["side"]
            qty = float(tr["qty"])
            px = float(tr["price"])
            fee = float(tr["fee"])
            tax = float(tr["tax"])
            if side == "buy":
                cash -= qty * px + fee + tax
                positions[sym] = positions.get(sym, 0.0) + qty
                total_fees_and_taxes += fee + tax
                executed_count += 1
            else:
                held = positions.get(sym, 0.0)
                sell_qty = min(qty, held) if clamp_sells else qty
                if clamp_sells and sell_qty <= _EPS:
                    continue
                cash += sell_qty * px - fee - tax
                remaining = held - sell_qty
                if abs(remaining) <= _EPS:
                    positions.pop(sym, None)
                else:
                    positions[sym] = remaining
                total_fees_and_taxes += fee + tax
                executed_count += 1

        active_syms = sorted(sym for sym, qty in positions.items() if abs(qty) > _EPS)
        day_prices = price_by_date.get(dt, {})
        missing_symbols = [
            sym
            for sym in active_syms
            if sym not in day_prices or not math.isfinite(day_prices[sym]) or day_prices[sym] <= 0.0
        ]
        if missing_symbols:
            insufficient_evidence_dates.append(dt)
            nav_series.append(
                {
                    "date": dt,
                    "nav": None,
                    "cash": round(cash, 2),
                    "holdings_value": None,
                    "return_pct": None,
                    "status": "insufficient_evidence",
                    "missing_symbols": missing_symbols,
                }
            )
        else:
            holdings_value = sum(positions[sym] * day_prices[sym] for sym in active_syms)
            nav = cash + holdings_value
            ret_pct = (nav - initial_cash) / initial_cash * 100.0
            nav_series.append(
                {
                    "date": dt,
                    "nav": round(nav, 2),
                    "cash": round(cash, 2),
                    "holdings_value": round(holdings_value, 2),
                    "return_pct": round(ret_pct, 4),
                    "status": "ok",
                    "missing_symbols": [],
                }
            )

    valid_navs = [
        float(p["nav"]) for p in nav_series if p["status"] == "ok" and p["nav"] is not None
    ]
    final_nav = valid_navs[-1] if valid_navs else float(initial_cash)
    total_return_pct = (final_nav - initial_cash) / initial_cash * 100.0

    peak = float(initial_cash)
    max_dd = 0.0
    for nv in valid_navs:
        peak = max(peak, nv)
        if peak > _EPS:
            dd = (peak - nv) / peak * 100.0
            max_dd = max(max_dd, dd)

    return {
        "start_date": all_dates[0] if all_dates else None,
        "end_date": all_dates[-1] if all_dates else None,
        "initial_cash": round(initial_cash, 2),
        "final_nav": round(final_nav, 2),
        "total_return_pct": round(total_return_pct, 4),
        "max_drawdown_pct": round(max_dd, 4),
        "trade_count": executed_count,
        "total_fees_and_taxes": round(total_fees_and_taxes, 2),
        "insufficient_evidence_dates": insufficient_evidence_dates,
        "nav_series": nav_series,
    }


def _match_and_detect_divergences(
    *,
    sim_signals: list[dict[str, Any]],
    actual_fills: list[dict[str, Any]],
    price_by_date: dict[str, dict[str, float]],
) -> tuple[list[dict[str, Any]], dict[int, int]]:
    """Chronologically match actual fills to simulation signals and extract all divergences.

    Returns `(divergences, actual_to_sim_index_map)`.
    """
    matched_actual: set[int] = set()
    actual_to_sim: dict[int, int] = {}
    divergences: list[dict[str, Any]] = []

    for sim_idx, sig in enumerate(sim_signals):
        sig_dt = date.fromisoformat(sig["trade_date"])
        best_act_idx: int | None = None
        best_score: tuple[int, float] | None = None

        for act_idx, fill in enumerate(actual_fills):
            if act_idx in matched_actual:
                continue
            if fill["symbol"] != sig["symbol"] or fill["side"] != sig["side"]:
                continue
            act_dt = date.fromisoformat(fill["trade_date"])
            day_diff = (act_dt - sig_dt).days
            if abs(day_diff) > _MAX_MATCH_WINDOW_DAYS:
                continue
            # Prefer exact day match, then delayed match over early match, then closest qty
            score = (abs(day_diff), abs(fill["qty"] - sig["qty"]))
            if best_score is None or score < best_score:
                best_score = score
                best_act_idx = act_idx

        ref_end_px = _latest_valid_price(price_by_date, sig["symbol"])
        expected_desc = f"{sig['side']} {sig['qty']:g} @ {sig['price']:.2f}"

        if best_act_idx is None:
            impact: float | None = None
            if ref_end_px is not None:
                if sig["side"] == "buy":
                    impact = -sig["qty"] * (ref_end_px - sig["price"])
                else:
                    impact = sig["qty"] * (ref_end_px - sig["price"])
            divergences.append(
                {
                    "date": sig["trade_date"],
                    "expected_date": sig["trade_date"],
                    "actual_date": None,
                    "symbol": sig["symbol"],
                    "divergence_type": "missed_signal",
                    "expected_action": expected_desc,
                    "actual_action": "none (missed)",
                    "timing_delay_days": None,
                    "price_slippage_bps": None,
                    "estimated_pnl_impact": round(impact, 2) if impact is not None else None,
                    "evidence_status": "ok" if impact is not None else "insufficient_evidence",
                }
            )
            continue

        matched_actual.add(best_act_idx)
        actual_to_sim[best_act_idx] = sim_idx
        fill = actual_fills[best_act_idx]
        act_dt = date.fromisoformat(fill["trade_date"])
        delay_days = (act_dt - sig_dt).days

        if sig["side"] == "buy":
            slippage_bps = (fill["price"] - sig["price"]) / sig["price"] * 10_000.0
            price_impact = (sig["price"] - fill["price"]) * min(fill["qty"], sig["qty"])
        else:
            slippage_bps = (sig["price"] - fill["price"]) / sig["price"] * 10_000.0
            price_impact = (fill["price"] - sig["price"]) * min(fill["qty"], sig["qty"])

        rel_qty_diff = abs(fill["qty"] - sig["qty"]) / max(sig["qty"], _EPS)
        actual_desc = f"{fill['side']} {fill['qty']:g} @ {fill['price']:.2f}"

        div_type: str | None = None
        if delay_days != 0:
            div_type = "timing_delay"
        elif rel_qty_diff > _SIZE_REL_TOL:
            div_type = "size_mismatch"
        elif abs(slippage_bps) >= _SLIPPAGE_BPS_THRESHOLD:
            div_type = "price_slippage"

        if div_type is not None:
            qty_delta = fill["qty"] - sig["qty"]
            if abs(qty_delta) > _EPS:
                if ref_end_px is not None:
                    qty_impact = (
                        qty_delta * (ref_end_px - fill["price"])
                        if sig["side"] == "buy"
                        else -qty_delta * (ref_end_px - fill["price"])
                    )
                    total_impact: float | None = price_impact + qty_impact
                else:
                    total_impact = None
            else:
                total_impact = price_impact

            observable_date = min(sig["trade_date"], fill["trade_date"])
            divergences.append(
                {
                    "date": observable_date,
                    "expected_date": sig["trade_date"],
                    "actual_date": fill["trade_date"],
                    "symbol": sig["symbol"],
                    "divergence_type": div_type,
                    "expected_action": expected_desc,
                    "actual_action": actual_desc,
                    "timing_delay_days": delay_days,
                    "price_slippage_bps": round(slippage_bps, 2),
                    "estimated_pnl_impact": (
                        round(total_impact, 2) if total_impact is not None else None
                    ),
                    "evidence_status": (
                        "ok" if total_impact is not None else "insufficient_evidence"
                    ),
                }
            )

    for act_idx, fill in enumerate(actual_fills):
        if act_idx in matched_actual:
            continue
        ref_end_px = _latest_valid_price(price_by_date, fill["symbol"])
        extra_impact: float | None = None
        if ref_end_px is not None:
            if fill["side"] == "buy":
                extra_impact = (
                    fill["qty"] * (ref_end_px - fill["price"]) - fill["fee"] - fill["tax"]
                )
            else:
                extra_impact = (
                    -fill["qty"] * (ref_end_px - fill["price"]) - fill["fee"] - fill["tax"]
                )
        divergences.append(
            {
                "date": fill["trade_date"],
                "expected_date": None,
                "actual_date": fill["trade_date"],
                "symbol": fill["symbol"],
                "divergence_type": "extra_manual_trade",
                "expected_action": "none",
                "actual_action": f"{fill['side']} {fill['qty']:g} @ {fill['price']:.2f}",
                "timing_delay_days": 0,
                "price_slippage_bps": 0.0,
                "estimated_pnl_impact": (
                    round(extra_impact, 2) if extra_impact is not None else None
                ),
                "evidence_status": "ok" if extra_impact is not None else "insufficient_evidence",
            }
        )

    divergences.sort(key=lambda d: (d["date"], d["symbol"], d["divergence_type"]))
    return divergences, actual_to_sim


def _validate_single_rule_override(rule_override: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    if not isinstance(rule_override, dict):
        raise ShadowAccountError("rule_override 必须是对象", "invalid_rule_override", 422)
    if "rules" in rule_override or "overrides" in rule_override:
        raise ShadowAccountError(
            "单变量重演每次仅允许修改一条规则，禁止批量叠加多条规则",
            "single_variable_violation",
            422,
        )
    allowed_keys = {"kind", "param", "value", "max_weight", "stop_loss_pct", "factor"}
    extra_keys = set(rule_override.keys()) - allowed_keys
    if extra_keys:
        raise ShadowAccountError(
            f"rule_override 包含未支持字段: {', '.join(sorted(extra_keys))}",
            "invalid_rule_override",
            422,
        )
    kind = str(rule_override.get("kind") or "").strip()
    if kind not in ALLOWED_RULE_KINDS:
        raise ShadowAccountError(
            f"不支持的单变量规则类型: {kind!r}，可选: {', '.join(sorted(ALLOWED_RULE_KINDS))}",
            "unsupported_rule_kind",
            422,
        )

    raw_param = rule_override.get("param")
    if raw_param is None:
        raw_param = rule_override.get("value")

    if kind == "cap_single_weight":
        w = rule_override.get("max_weight", raw_param if raw_param is not None else 0.15)
        w_val = _require_positive_float(w, "rule_override.max_weight")
        if w_val > 1.0:
            raise ShadowAccountError(
                "max_weight 必须在 (0, 1] 区间内（例如 0.15 表示 15%）",
                "invalid_rule_param",
                422,
            )
        return kind, {"max_weight": round(w_val, 6)}

    if kind == "tighten_stop_loss":
        sl = rule_override.get("stop_loss_pct", raw_param if raw_param is not None else 0.08)
        sl_val = _require_positive_float(sl, "rule_override.stop_loss_pct")
        if sl_val >= 1.0:
            raise ShadowAccountError(
                "stop_loss_pct 必须在 (0, 1) 区间内（例如 0.08 表示 8% 止损）",
                "invalid_rule_param",
                422,
            )
        return kind, {"stop_loss_pct": round(sl_val, 6)}

    if kind == "halve_slippage":
        fac = rule_override.get("factor", raw_param if raw_param is not None else 0.5)
        fac_val = _require_non_negative_float(fac, "rule_override.factor", 0.5)
        if fac_val > 1.0:
            raise ShadowAccountError(
                "factor 必须在 [0, 1] 区间内（例如 0.5 表示滑点减半）",
                "invalid_rule_param",
                422,
            )
        return kind, {"factor": round(fac_val, 6)}

    return kind, {}


def _identify_top_holding_symbol(
    actual_fills: list[dict[str, Any]],
    price_by_date: dict[str, dict[str, float]],
) -> str | None:
    buy_notional: dict[str, float] = {}
    for fill in actual_fills:
        if fill["side"] == "buy":
            sym = fill["symbol"]
            buy_notional[sym] = buy_notional.get(sym, 0.0) + fill["qty"] * fill["price"]
    if buy_notional:
        return max(sorted(buy_notional.keys()), key=lambda s: buy_notional[s])
    if actual_fills:
        return actual_fills[0]["symbol"]
    return None


def _build_counterfactual_trades(
    *,
    kind: str,
    params: dict[str, Any],
    actual_fills: list[dict[str, Any]],
    sim_signals: list[dict[str, Any]],
    actual_to_sim: dict[int, int],
    all_dates: list[str],
    price_by_date: dict[str, dict[str, float]],
    initial_cash: float,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Transform actual fills under a single-variable counterfactual rule."""
    if kind == "drop_top_holding":
        top_sym = _identify_top_holding_symbol(actual_fills, price_by_date)
        filtered = [dict(f) for f in actual_fills if f["symbol"] != top_sym]
        return filtered, {"dropped_symbol": top_sym}

    if kind == "zero_timing_delay":
        transformed: list[dict[str, Any]] = []
        adjusted_count = 0
        for idx, fill in enumerate(actual_fills):
            item = dict(fill)
            sim_idx = actual_to_sim.get(idx)
            if sim_idx is not None:
                sig = sim_signals[sim_idx]
                if fill["trade_date"] != sig["trade_date"]:
                    item["trade_date"] = sig["trade_date"]
                    sig_date_px = price_by_date.get(sig["trade_date"], {}).get(fill["symbol"])
                    item["price"] = float(sig_date_px) if sig_date_px else float(sig["price"])
                    adjusted_count += 1
            transformed.append(item)
        transformed.sort(
            key=lambda x: (x["trade_date"], 0 if x["side"] == "sell" else 1, x["symbol"])
        )
        return transformed, {"adjusted_fills": adjusted_count}

    if kind == "halve_slippage":
        factor = float(params["factor"])
        transformed = []
        adjusted_count = 0
        for idx, fill in enumerate(actual_fills):
            item = dict(fill)
            sim_idx = actual_to_sim.get(idx)
            if sim_idx is not None:
                sig = sim_signals[sim_idx]
                if abs(fill["price"] - sig["price"]) > _EPS:
                    item["price"] = round(sig["price"] + (fill["price"] - sig["price"]) * factor, 6)
                    adjusted_count += 1
            transformed.append(item)
        return transformed, {"factor": factor, "adjusted_fills": adjusted_count}

    if kind == "cap_single_weight":
        max_weight = float(params["max_weight"])
        cash = float(initial_cash)
        positions: dict[str, float] = {}
        capped_trades: list[dict[str, Any]] = []
        capped_count = 0

        fills_by_date: dict[str, list[dict[str, Any]]] = {}
        for fill in actual_fills:
            fills_by_date.setdefault(fill["trade_date"], []).append(fill)

        for dt in all_dates:
            day_fills = sorted(
                fills_by_date.get(dt, []),
                key=lambda x: (0 if x["side"] == "sell" else 1, x["symbol"]),
            )
            day_prices = price_by_date.get(dt, {})
            for fill in day_fills:
                sym = fill["symbol"]
                px = float(fill["price"])
                if fill["side"] == "sell":
                    held = positions.get(sym, 0.0)
                    sell_qty = min(float(fill["qty"]), held)
                    if sell_qty <= _EPS:
                        continue
                    ratio = sell_qty / float(fill["qty"])
                    fee = float(fill["fee"]) * ratio
                    tax = float(fill["tax"]) * ratio
                    cash += sell_qty * px - fee - tax
                    remaining = held - sell_qty
                    if remaining <= _EPS:
                        positions.pop(sym, None)
                    else:
                        positions[sym] = remaining
                    capped_trades.append(
                        {
                            **fill,
                            "qty": round(sell_qty, 6),
                            "fee": round(fee, 4),
                            "tax": round(tax, 4),
                        }
                    )
                else:
                    # Compute current NAV using available prices on dt (falling back to fill px for this sym only)
                    holdings_val = 0.0
                    for h_sym, h_qty in positions.items():
                        h_px = day_prices.get(h_sym)
                        if h_px is None and h_sym == sym:
                            h_px = px
                        if h_px is not None:
                            holdings_val += h_qty * h_px
                    nav = max(cash + holdings_val, initial_cash * 0.01)
                    existing_val = positions.get(sym, 0.0) * px
                    max_allowed_val = nav * max_weight
                    room_val = max(0.0, max_allowed_val - existing_val)
                    allowed_qty = min(float(fill["qty"]), room_val / px)
                    if allowed_qty < float(fill["qty"]) - _EPS:
                        capped_count += 1
                    if allowed_qty <= _EPS:
                        continue
                    ratio = allowed_qty / float(fill["qty"])
                    fee = float(fill["fee"]) * ratio
                    tax = float(fill["tax"]) * ratio
                    cash -= allowed_qty * px + fee + tax
                    positions[sym] = positions.get(sym, 0.0) + allowed_qty
                    capped_trades.append(
                        {
                            **fill,
                            "qty": round(allowed_qty, 6),
                            "fee": round(fee, 4),
                            "tax": round(tax, 4),
                        }
                    )
        return capped_trades, {"max_weight": max_weight, "capped_buys": capped_count}

    # kind == "tighten_stop_loss"
    stop_loss_pct = float(params["stop_loss_pct"])
    positions = {}
    avg_cost: dict[str, float] = {}
    stop_trades: list[dict[str, Any]] = []
    stop_triggers: list[dict[str, Any]] = []

    fills_by_date = {}
    for fill in actual_fills:
        fills_by_date.setdefault(fill["trade_date"], []).append(fill)

    for dt in all_dates:
        day_fills = sorted(
            fills_by_date.get(dt, []),
            key=lambda x: (0 if x["side"] == "sell" else 1, x["symbol"]),
        )
        for fill in day_fills:
            sym = fill["symbol"]
            px = float(fill["price"])
            qty = float(fill["qty"])
            if fill["side"] == "buy":
                prev_qty = positions.get(sym, 0.0)
                prev_cost = avg_cost.get(sym, 0.0)
                new_qty = prev_qty + qty
                avg_cost[sym] = (
                    (prev_qty * prev_cost + qty * px) / new_qty if new_qty > _EPS else px
                )
                positions[sym] = new_qty
                stop_trades.append(dict(fill))
            else:
                held = positions.get(sym, 0.0)
                sell_qty = min(qty, held)
                if sell_qty <= _EPS:
                    continue
                ratio = sell_qty / qty
                remaining = held - sell_qty
                if remaining <= _EPS:
                    positions.pop(sym, None)
                    avg_cost.pop(sym, None)
                else:
                    positions[sym] = remaining
                stop_trades.append(
                    {
                        **fill,
                        "qty": round(sell_qty, 6),
                        "fee": round(float(fill["fee"]) * ratio, 4),
                        "tax": round(float(fill["tax"]) * ratio, 4),
                    }
                )

        # End-of-day stop-loss check on valid market prices (never fabricate prices)
        day_prices = price_by_date.get(dt, {})
        for sym in sorted(positions.keys()):
            held = positions.get(sym, 0.0)
            cost = avg_cost.get(sym, 0.0)
            mkt_px = day_prices.get(sym)
            if held <= _EPS or cost <= _EPS or mkt_px is None or mkt_px <= 0.0:
                continue
            drawdown_from_cost = (cost - mkt_px) / cost
            if drawdown_from_cost >= stop_loss_pct - _EPS:
                stop_trades.append(
                    {
                        "trade_date": dt,
                        "symbol": sym,
                        "name": "",
                        "side": "sell",
                        "qty": round(held, 6),
                        "price": float(mkt_px),
                        "fee": 0.0,
                        "tax": 0.0,
                    }
                )
                stop_triggers.append(
                    {
                        "date": dt,
                        "symbol": sym,
                        "avg_cost": round(cost, 4),
                        "stop_price": round(mkt_px, 4),
                        "drawdown_pct": round(drawdown_from_cost * 100.0, 2),
                    }
                )
                positions.pop(sym, None)
                avg_cost.pop(sym, None)

    return stop_trades, {"stop_loss_pct": stop_loss_pct, "stop_triggers": stop_triggers}


def compare_and_replay_shadow(
    store: Any,
    *,
    owner: str,
    account_id: str,
    simulation_signals: list[dict[str, Any]],
    price_path: dict[str, dict[str, float]],
    initial_cash: float = 1_000_000.0,
    rule_override: dict[str, Any] | None = None,
    actual_fills_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Reconstruct Actual vs Simulation paths, pinpoint first divergence, and run single-variable replay."""
    cash0 = _require_positive_float(initial_cash, "initial_cash")
    price_by_date = _normalize_price_path(price_path)
    sim_signals = _normalize_signals(simulation_signals)

    if actual_fills_override is not None:
        actual_fills = _normalize_fills(actual_fills_override)
    else:
        raw_fills = list_shadow_fills(store, owner=owner, account_id=account_id)
        actual_fills = _normalize_fills(raw_fills)

    date_set: set[str] = set(price_by_date.keys())
    for tr in actual_fills:
        date_set.add(tr["trade_date"])
    for tr in sim_signals:
        date_set.add(tr["trade_date"])
    all_dates = sorted(date_set)

    actual_path = _reconstruct_path(
        trades=actual_fills,
        all_dates=all_dates,
        price_by_date=price_by_date,
        initial_cash=cash0,
        clamp_sells=False,
    )
    sim_path = _reconstruct_path(
        trades=sim_signals,
        all_dates=all_dates,
        price_by_date=price_by_date,
        initial_cash=cash0,
        clamp_sells=True,
    )

    divergences, actual_to_sim = _match_and_detect_divergences(
        sim_signals=sim_signals,
        actual_fills=actual_fills,
        price_by_date=price_by_date,
    )
    first_divergence = divergences[0] if divergences else None

    counterfactual_path: dict[str, Any] | None = None
    single_variable_changed: dict[str, Any] | None = None
    delta_return_pct = 0.0
    delta_max_drawdown_pct = 0.0

    if rule_override is not None:
        kind, params = _validate_single_rule_override(rule_override)
        cf_trades, applied_details = _build_counterfactual_trades(
            kind=kind,
            params=params,
            actual_fills=actual_fills,
            sim_signals=sim_signals,
            actual_to_sim=actual_to_sim,
            all_dates=all_dates,
            price_by_date=price_by_date,
            initial_cash=cash0,
        )
        counterfactual_path = _reconstruct_path(
            trades=cf_trades,
            all_dates=all_dates,
            price_by_date=price_by_date,
            initial_cash=cash0,
            clamp_sells=True,
        )
        delta_return_pct = round(
            counterfactual_path["total_return_pct"] - actual_path["total_return_pct"],
            4,
        )
        delta_max_drawdown_pct = round(
            counterfactual_path["max_drawdown_pct"] - actual_path["max_drawdown_pct"],
            4,
        )
        single_variable_changed = {
            "kind": kind,
            "parameters": params,
            "applied": applied_details,
        }

    insufficient_union = sorted(
        set(actual_path["insufficient_evidence_dates"])
        | set(sim_path["insufficient_evidence_dates"])
        | set(counterfactual_path["insufficient_evidence_dates"] if counterfactual_path else [])
    )

    actual_vs_sim_return_gap_pct = round(
        actual_path["total_return_pct"] - sim_path["total_return_pct"],
        4,
    )

    log.info(
        "shadow_compare_replay_completed",
        extra={
            "owner": owner,
            "account_id": account_id,
            "divergences": len(divergences),
            "rule_kind": single_variable_changed["kind"] if single_variable_changed else None,
            "insufficient_dates": len(insufficient_union),
        },
    )

    return {
        "account_id": account_id,
        "owner": owner,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "start_date": all_dates[0] if all_dates else None,
        "end_date": all_dates[-1] if all_dates else None,
        "initial_cash": round(cash0, 2),
        "actual": actual_path,
        "simulation": sim_path,
        "counterfactual": counterfactual_path,
        "actual_vs_sim_return_gap_pct": actual_vs_sim_return_gap_pct,
        "delta_return_pct": delta_return_pct,
        "delta_max_drawdown_pct": delta_max_drawdown_pct,
        "single_variable_changed": single_variable_changed,
        "first_divergence": first_divergence,
        "divergences": divergences,
        "insufficient_evidence_dates": insufficient_union,
    }
