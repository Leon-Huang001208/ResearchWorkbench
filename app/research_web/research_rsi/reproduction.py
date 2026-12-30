"""Pluggable strategy reproduction, month-end decisions and field-level version comparison."""

import math
import re
from copy import deepcopy
from datetime import UTC, datetime, time
from typing import TypeGuard

from core.observability import get_logger

from ..store import StoreError
from . import strategy_templates
from .data_adapter import month_end

log = get_logger(__name__)
WINDOW = strategy_templates.PB_WINDOW
RULE = strategy_templates.RULE_PB_LF_60
_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def require(condition: object, message: str) -> None:
    if not condition:
        raise StoreError(message, "invalid_reproduction", 422)


def record(context: dict, key: str, action: str) -> dict:
    for row in reversed(context["records"]):
        if row["id"] == key and row["action"] == action and row["mode"] == context["mode"]:
            return row
    raise StoreError("当前版本找不到所需记录", "missing_dependency", 404)


def assignment(context: dict, key: str) -> str:
    row = record(context, key, "assign_review")
    result = row["result"]
    reviewer = result["reviewer_id"]
    if row["actor"] != context["owner"] or reviewer == context["owner"] or not reviewer:
        raise StoreError("需要独立复核人", "review_conflict", 403)
    if result["status"] != "complete" or datetime.fromisoformat(
        result["expires_at"]
    ) <= datetime.fromisoformat(context["now"]):
        raise StoreError("复核委派已失效", "review_expired", 403)
    return reviewer


def _number(value: object) -> TypeGuard[int | float]:
    return strategy_templates.is_finite_number(value)


def _period_index(period: str) -> int | None:
    if not isinstance(period, str) or not _PERIOD_RE.fullmatch(period):
        return None
    return int(period[:4]) * 12 + int(period[5:7]) - 1


def _next_period(period: str) -> str | None:
    idx = _period_index(period)
    if idx is None:
        return None
    nxt = idx + 1
    return f"{nxt // 12:04d}-{nxt % 12 + 1:02d}"


def _parse_utc_instant(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.utcoffset() is None:
        return None
    return dt.astimezone(UTC)


def _period_target_weight(row: dict) -> float | None:
    for key in ("target_weight", "target"):
        val = row.get(key)
        if _number(val):
            w = float(val)
            if 0.0 <= w <= 1.0:
                return w
    return None


def _extract_index_returns(
    periods: list[dict],
    coverage: dict,
    *,
    input_market: str | None,
    target_market: str | None,
    sample: bool,
    context: dict,
) -> dict[str, float]:
    """Read verified monthly index_return values without fabricating or looking ahead."""
    fields = coverage.get("fields") or []
    index_field = next(
        (f for f in fields if isinstance(f, dict) and f.get("field") == "index_return"),
        None,
    )

    returns: dict[str, float] = {}
    if index_field is not None:
        for point in index_field.get("points") or []:
            if not isinstance(point, dict) or point.get("status") != "ready":
                continue
            period = point.get("period")
            if _period_index(str(period or "")) is None:
                continue
            if (
                not sample
                and input_market
                and "market" in point
                and point.get("market") != input_market
            ):
                continue
            val = point.get("value")
            if not _number(val):
                continue
            returns[str(period)] = float(val)
        return returns

    # When index_return is not part of the frozen coverage fields (e.g., 8-field full GF 5-dim),
    # optionally read bound, time-audited index_return facts via context readiness strictly <= frozen as_of.
    read = context.get("readiness")
    if sample or not callable(read) or not input_market:
        return returns

    frozen_as_of = _parse_utc_instant(coverage.get("as_of")) or _parse_utc_instant(
        context.get("now")
    )
    if frozen_as_of is None:
        return returns

    next_periods: list[str] = []
    seen: set[str] = set()
    for row in periods:
        nxt = _next_period(str(row.get("period") or ""))
        if nxt is not None and nxt not in seen:
            seen.add(nxt)
            next_periods.append(nxt)

    for nxt in next_periods:
        cutoff = datetime.combine(month_end(nxt), time.max, UTC)
        if cutoff > frozen_as_of:
            continue
        try:
            raw = (
                read("index_return", nxt, cutoff, target_market=target_market)
                if target_market
                else read("index_return", nxt, cutoff)
            )
        except Exception:  # noqa: BLE001 - optional performance metrics fail closed cleanly
            log.warning("rsi_performance_index_return_read_failed", period=nxt)
            return {}
        if not isinstance(raw, dict) or raw.get("status") != "ready":
            continue
        if raw.get("period", nxt) != nxt or raw.get("market") != input_market:
            continue
        if (
            raw.get("post_hoc_export_unverified") is True
            and raw.get("post_hoc_acknowledged") is not True
        ):
            continue
        val = raw.get("value")
        if _number(val):
            returns[nxt] = float(val)
    return returns


def compute_performance(
    periods: list[dict],
    coverage: dict,
    *,
    input_market: str | None = None,
    target_market: str | None = None,
    sample: bool = False,
    context: dict | None = None,
) -> dict | None:
    """Compute honest zero-lookahead theory performance vs 100% buy-and-hold.

    Decision at end of month t sets target_weight_t which earns index_return_{t+1}.
    Returns None (fail-closed) whenever real index_return data is absent, invalid,
    non-contiguous across matched return months, or covers fewer than 2 return periods.
    """
    if not periods:
        return None

    index_returns = _extract_index_returns(
        periods,
        coverage,
        input_market=input_market,
        target_market=target_market,
        sample=sample,
        context=context or {},
    )
    if len(index_returns) < 2:
        return None

    matched: list[tuple[str, str, float, float, float]] = []
    seen_return_periods: set[str] = set()
    for row in sorted(periods, key=lambda item: str(item.get("period") or "")):
        decision_period = str(row.get("period") or "")
        return_period = _next_period(decision_period)
        if return_period is None or return_period in seen_return_periods:
            continue
        if return_period not in index_returns:
            continue
        weight = _period_target_weight(row)
        if weight is None:
            return None
        bench_ret = index_returns[return_period]
        if not math.isfinite(bench_ret) or bench_ret < -1.0:
            return None
        strat_ret = weight * bench_ret
        if not math.isfinite(strat_ret) or strat_ret < -1.0:
            return None
        seen_return_periods.add(return_period)
        matched.append((decision_period, return_period, weight, bench_ret, strat_ret))

    n = len(matched)
    if n < 2:
        return None

    first_idx = _period_index(matched[0][1])
    last_idx = _period_index(matched[-1][1])
    if first_idx is None or last_idx is None or (last_idx - first_idx + 1) != n:
        return None

    strat_nav = 1.0
    bench_nav = 1.0
    strat_peak = 1.0
    bench_peak = 1.0
    strat_max_dd = 0.0
    bench_max_dd = 0.0

    strat_rets: list[float] = []
    bench_rets: list[float] = []
    annual_buckets: dict[str, list[tuple[float, float, float]]] = {}

    theory_curve: list[dict] = [
        {
            "period": matched[0][0],
            "strategy_nav": 1.0,
            "benchmark_nav": 1.0,
            "target_weight": round(matched[0][2], 6),
        }
    ]

    for _decision_period, return_period, weight, bench_ret, strat_ret in matched:
        strat_rets.append(strat_ret)
        bench_rets.append(bench_ret)

        strat_nav *= 1.0 + strat_ret
        bench_nav *= 1.0 + bench_ret
        if not (math.isfinite(strat_nav) and math.isfinite(bench_nav)):
            return None

        strat_peak = max(strat_peak, strat_nav)
        if strat_peak > 0.0:
            strat_dd = (strat_nav - strat_peak) / strat_peak
            strat_max_dd = min(strat_max_dd, strat_dd)

        bench_peak = max(bench_peak, bench_nav)
        if bench_peak > 0.0:
            bench_dd = (bench_nav - bench_peak) / bench_peak
            bench_max_dd = min(bench_max_dd, bench_dd)

        theory_curve.append(
            {
                "period": return_period,
                "strategy_nav": round(strat_nav, 6),
                "benchmark_nav": round(bench_nav, 6),
                "target_weight": round(weight, 6),
            }
        )

        year = return_period[:4]
        annual_buckets.setdefault(year, []).append((strat_ret, bench_ret, weight))

    cum_strat = strat_nav - 1.0
    cum_bench = bench_nav - 1.0
    excess_cum = cum_strat - cum_bench

    cagr = (strat_nav ** (12.0 / n) - 1.0) if strat_nav > 0.0 else None
    bench_cagr = (bench_nav ** (12.0 / n) - 1.0) if bench_nav > 0.0 else None

    mean_s = sum(strat_rets) / n
    var_s = sum((r - mean_s) ** 2 for r in strat_rets) / (n - 1)
    annual_vol = math.sqrt(max(0.0, var_s)) * math.sqrt(12.0)

    mean_b = sum(bench_rets) / n
    var_b = sum((r - mean_b) ** 2 for r in bench_rets) / (n - 1)
    bench_annual_vol = math.sqrt(max(0.0, var_b)) * math.sqrt(12.0)

    sharpe_zero_rf = (cagr / annual_vol) if (cagr is not None and annual_vol > 1e-12) else None
    drawdown_reduction_pct = (
        ((abs(bench_max_dd) - abs(strat_max_dd)) / abs(bench_max_dd))
        if bench_max_dd < -1e-12
        else None
    )

    annual_returns: list[dict] = []
    for year in sorted(annual_buckets):
        items = annual_buckets[year]
        yr_strat_nav = 1.0
        yr_bench_nav = 1.0
        weight_sum = 0.0
        for s_r, b_r, w in items:
            yr_strat_nav *= 1.0 + s_r
            yr_bench_nav *= 1.0 + b_r
            weight_sum += w
        yr_strat = yr_strat_nav - 1.0
        yr_bench = yr_bench_nav - 1.0
        annual_returns.append(
            {
                "year": year,
                "months": len(items),
                "strategy_return": round(yr_strat, 6),
                "benchmark_return": round(yr_bench, 6),
                "excess_return": round(yr_strat - yr_bench, 6),
                "avg_weight": round(weight_sum / len(items), 6),
            }
        )

    return {
        "return_periods": n,
        "annualized_months": n,
        "start_period": matched[0][1],
        "end_period": matched[-1][1],
        "cumulative_return": round(cum_strat, 6),
        "cagr": round(cagr, 6) if cagr is not None else None,
        "annual_volatility": round(annual_vol, 6),
        "max_drawdown": round(strat_max_dd, 6),
        "sharpe_zero_rf": round(sharpe_zero_rf, 6) if sharpe_zero_rf is not None else None,
        "benchmark_cumulative_return": round(cum_bench, 6),
        "benchmark_cagr": round(bench_cagr, 6) if bench_cagr is not None else None,
        "benchmark_annual_volatility": round(bench_annual_vol, 6),
        "benchmark_max_drawdown": round(bench_max_dd, 6),
        "excess_cumulative_return": round(excess_cum, 6),
        "drawdown_reduction_pct": (
            round(drawdown_reduction_pct, 6) if drawdown_reduction_pct is not None else None
        ),
        "annual_returns": annual_returns,
        "theory_curve": theory_curve,
    }


def _strategy_for_run(run_result: dict, coverage_result: dict | None = None) -> str:
    return (
        run_result.get("strategy_template")
        or run_result.get("rule")
        or ((coverage_result or {}).get("data_rule") or {}).get("strategy")
        or RULE
    )


def replay(run_result: dict, coverage_result: dict) -> list[dict]:
    """Recompute immutable decisions across all supported strategy templates."""
    strategy = _strategy_for_run(run_result, coverage_result)
    return strategy_templates.replay(strategy, run_result, coverage_result)


def _blocked_run(run: dict, blocked_reason: str, resume_hint: str) -> dict:
    run.update(
        status="blocked",
        gaps=[
            {
                "completed": "已登记数据快照、参数、容差和复核人",
                "blocked": blocked_reason,
                "impact": "无法计算该版本目标，不能晋升",
                "resume": resume_hint,
            }
        ],
    )
    return run


def _reproduce(payload: dict, context: dict) -> dict:
    require(
        set(payload)
        == {"coverage_id", "variant", "parameters", "tolerance", "sample_use", "assignment_id"},
        "复算需要数据、版本、参数、容差、样本用途和委派",
    )
    coverage = record(context, payload["coverage_id"], "check_data")["result"]
    reviewer = assignment(context, payload["assignment_id"])
    tolerance = payload["tolerance"]
    require(
        isinstance(tolerance, dict)
        and set(tolerance) == {"absolute", "relative"}
        and all(_number(n) and 0 <= n < 1 for n in tolerance.values()),
        "需冻结绝对与相对容差",
    )
    require(payload["sample_use"] in ("holdout", "tuning", "development"), "未知样本用途")

    rule = coverage.get("data_rule") or {}
    raw_strategy = rule.get("strategy")
    supported = (
        isinstance(raw_strategy, str) and raw_strategy in strategy_templates.STRATEGY_TEMPLATES
    )
    strategy: str = raw_strategy if supported else RULE

    params, param_errors = strategy_templates.resolve_parameters(
        strategy, payload["variant"], payload["parameters"], rule
    )
    run = {
        **payload,
        "parameters": params,
        "strategy_template": strategy if supported else (raw_strategy or RULE),
        "strategy_label": strategy_templates.strategy_label(strategy if supported else None),
        "template_params": deepcopy(params),
        "reviewer": reviewer,
        "frozen_at": context["now"],
        "source": {
            "source_id": context["draft"]["source"]["source_id"],
            "version": context["draft"]["source"]["version"],
            "as_of": context["draft"]["as_of"],
        },
        "status": "complete",
        "gaps": [],
        "periods": [],
        "effectiveness": "unverified",
        "attempt": 1 + sum(r["action"] == "reproduce" for r in context["records"]),
        "mode": context["mode"],
    }

    if not supported:
        return _blocked_run(
            run,
            "缺少已核实且匹配目标市场的可执行规则",
            "核实原文窗口、策略模板参数和目标市场数据后重算",
        )

    sample = context["mode"] == "sample"
    fields = coverage.get("fields", [])
    target = params["market"] if payload["variant"] == "migration" else None
    input_market = rule.get("market") if sample else coverage.get("input_market")

    # Preserve exact PB(LF) validation & error semantics (100% backward compatible).
    if strategy == RULE:
        if param_errors:
            return _blocked_run(
                run,
                "；".join(param_errors),
                "核实原文窗口、分位算法、模块规则和目标市场数据后重算",
            )
        require(coverage.get("status") in ("complete", "partial"), "数据核验未完成，禁止缩窗")
        required_name = strategy_templates.required_field_names(RULE, params, fields)[0]
        points = strategy_templates._pb_series(coverage)
        bound = (
            coverage.get("target_market") == target
            and input_market == params["market"]
            and all(
                point.get("market") == input_market
                for field in fields
                for point in field["points"]
                if field["field"] == required_name or point.get("status") == "ready"
            )
        )
        if rule.get("market") != "H00922.CSI" or (not sample and not bound):
            return _blocked_run(
                run,
                "缺少已核实且匹配目标市场的可执行规则",
                "核实原文窗口、分位算法、模块规则和目标市场数据后重算",
            )
        skipped_display = [
            field["field"]
            for field in fields
            if field["field"] != required_name and field.get("missing")
        ]
        run.update(
            rule=RULE,
            source_market=rule["market"],
            target_market=target,
            input_market=input_market,
            sample_market_proxy=sample and target is not None,
            sample_start=points[0]["period"],
            sample_end=points[-1]["period"],
            cutoff=points[-1]["cutoff"],
        )
        if skipped_display:
            run["incomplete_display_fields"] = skipped_display
        run["periods"] = replay(run, coverage)
        run["performance"] = compute_performance(
            run["periods"],
            coverage,
            input_market=input_market,
            target_market=target,
            sample=sample,
            context=context,
        )
        return run

    # Multi-asset / multi-dimension templates: composite_score_timing, sector_rotation_top_k, gf_five_dim_dividend.
    if param_errors:
        return _blocked_run(
            run,
            "；".join(param_errors),
            "核实策略模板阈值、维度、行业池及参数后重新复算",
        )

    series_by_field, period_order, cov_error = strategy_templates.validate_coverage_for_template(
        strategy, params, coverage
    )
    if cov_error:
        return _blocked_run(
            run,
            cov_error,
            "补齐全部必需因子、维度或行业月度核验数据后重新复算",
        )

    required_names = set(series_by_field)
    active_only = strategy == strategy_templates.RULE_GF_FIVE_DIM and bool(
        params.get("active_only_equal_weight", False)
    )
    bound = (
        bool(rule.get("market"))
        and coverage.get("target_market") == target
        and input_market == params.get("market")
        and all(
            point.get("market") == input_market
            for field in fields
            for point in field["points"]
            if (field["field"] in required_names and not active_only)
            or point.get("status") == "ready"
        )
    )
    if not rule.get("market") or (not sample and not bound):
        return _blocked_run(
            run,
            "缺少已核实且匹配目标市场的可执行规则",
            "核实原文市场代码、模板规则和目标市场数据后重算",
        )

    skipped_display = [
        field["field"]
        for field in fields
        if field["field"] not in required_names and field.get("missing")
    ]
    anchor_series = next(iter(series_by_field.values()))
    run.update(
        rule=strategy,
        source_market=rule["market"],
        target_market=target,
        input_market=input_market,
        sample_market_proxy=sample and target is not None,
        sample_start=period_order[0],
        sample_end=period_order[-1],
        cutoff=anchor_series[-1]["cutoff"],
    )
    if skipped_display:
        run["incomplete_display_fields"] = skipped_display
    run["periods"] = replay(run, coverage)
    run["performance"] = compute_performance(
        run["periods"],
        coverage,
        input_market=input_market,
        target_market=target,
        sample=sample,
        context=context,
    )
    return run


def _compare(payload: dict, context: dict) -> dict:
    ids = payload.get("run_ids")
    if not (
        set(payload) == {"run_ids"}
        and isinstance(ids, list)
        and 2 <= len(ids) <= 10
        and all(isinstance(k, str) for k in ids)
        and len(set(ids)) == len(ids)
    ):
        raise StoreError("请选择两至十个不同的复算记录", "invalid_reproduction", 422)
    runs = [record(context, key, "reproduce")["result"] for key in ids]
    require(all(r["status"] == "complete" for r in runs), "仅可比较已复算的版本")
    templates = [_strategy_for_run(r) for r in runs]
    primary_template = templates[0] if len(set(templates)) == 1 else "mixed"
    primary_label = (
        strategy_templates.strategy_label(primary_template)
        if primary_template in strategy_templates.STRATEGY_TEMPLATES
        else "跨模板对比"
    )
    series = [{p["period"]: p for p in r["periods"]} for r in runs]
    differences = []
    for period in sorted(set().union(*series)):
        base = series[0].get(period)
        for key, run, run_template, points in zip(ids[1:], runs[1:], templates[1:], series[1:]):
            other = points.get(period)
            if base is None and other is None:
                continue
            if not base or not other:
                fields = ["period"]
                action_changed = True
            else:
                pair_strategy = templates[0] if templates[0] == run_template else "mixed"
                fields, action_changed = strategy_templates.compare_period(
                    pair_strategy, base, other, runs[0]["tolerance"], run["tolerance"]
                )
            if fields:
                differences.append(
                    {
                        "period": period,
                        "run_id": key,
                        "fields": fields,
                        "values": {
                            field: [(base or {}).get(field), (other or {}).get(field)]
                            for field in fields
                        },
                        "action_changed": action_changed,
                    }
                )

    def _param_changes(base_params: dict, other_params: dict) -> dict:
        keys = list(dict.fromkeys([*base_params.keys(), *other_params.keys()]))
        return {
            name: [base_params.get(name), other_params.get(name)]
            for name in keys
            if base_params.get(name) != other_params.get(name)
        }

    return {
        "status": "complete",
        "gaps": [],
        "run_ids": ids,
        "strategy_template": primary_template,
        "strategy_label": primary_label,
        "template_params": deepcopy(runs[0].get("template_params") or runs[0]["parameters"]),
        "first_difference": differences[0]["period"] if differences else None,
        "reason": "、".join(differences[0]["fields"]) if differences else "冻结容差内一致",
        "parameter_differences": [
            {
                "run_id": key,
                "changes": _param_changes(runs[0]["parameters"], r["parameters"]),
            }
            for key, r in zip(ids[1:], runs[1:])
        ],
        "impact": differences,
        "effectiveness": "unverified",
        "versions": [
            {
                **{
                    k: r[k]
                    for k in (
                        "source",
                        "coverage_id",
                        "input_market",
                        "sample_market_proxy",
                        "variant",
                        "parameters",
                        "sample_use",
                        "tolerance",
                    )
                },
                "strategy_template": tmpl,
                "strategy_label": strategy_templates.strategy_label(tmpl),
                "template_params": deepcopy(r.get("template_params") or r["parameters"]),
            }
            for r, tmpl in zip(runs, templates)
        ],
    }


def apply(action: str, payload: dict, context: dict) -> dict:
    require(action in ("reproduce", "compare"), "未知复算操作")
    result = _reproduce(payload, context) if action == "reproduce" else _compare(payload, context)
    log.info("research_rsi_reproduction", action=action, status=result["status"])
    return result
