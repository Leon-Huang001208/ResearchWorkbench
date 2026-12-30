"""Pluggable strategy reproduction, month-end decisions and field-level version comparison."""

from copy import deepcopy
from datetime import datetime

from core.observability import get_logger

from ..store import StoreError
from . import strategy_templates

log = get_logger(__name__)
WINDOW = strategy_templates.PB_WINDOW
RULE = strategy_templates.RULE_PB_LF_60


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


def _number(value: object) -> bool:
    return strategy_templates.is_finite_number(value)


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
