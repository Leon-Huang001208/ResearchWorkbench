"""Frozen PB(LF) rule, month-end decisions and field-level version comparison."""

import math
import re
from datetime import datetime

from core.observability import get_logger

from ..store import StoreError

log = get_logger(__name__)
WINDOW = 60
RULE = "pb_lf_60_inclusive_full"
_REQUIRED_PB_FIELDS = ("pb", "pb_lf")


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
    return (
        isinstance(value, (int, float)) and not isinstance(value, bool) and -1e308 < value < 1e308
    )


def _parameters(variant: str, options: dict) -> dict:
    require(isinstance(options, dict), "需要参数对象")
    market, threshold = "H00922.CSI", 0.8
    if variant == "original":
        require(not options, "原文参数不可改动，请另存创新版")
    elif variant == "migration":
        market = options.get("market")
        require(
            set(options) == {"market"}
            and isinstance(market, str)
            and re.fullmatch(r"[A-Z0-9.]{1,32}", market)
            and market != "H00922.CSI",
            "请明确迁移目标市场",
        )
    elif variant == "innovation":
        threshold = options.get("threshold")
        require(
            set(options) == {"threshold"}
            and _number(threshold)
            and 0 < threshold <= 1
            and threshold != 0.8,
            "请指定不同的创新分位阈值",
        )
    else:
        raise StoreError("未知复现版本", "invalid_variant", 422)
    return {"market": market, "threshold": threshold, "window": WINDOW, "reduction": 0.2}


def _required_field_name(fields: list[dict]) -> str:
    """Select the single required strategy field (`pb` or `pb_lf`) consumed by `replay()`."""
    names = [f.get("field") for f in fields]
    require(len(names) == len(set(names)), "数据窗口有缺口或字段重复")
    matched = [name for name in _REQUIRED_PB_FIELDS if name in names]
    require(len(matched) == 1, "缺少策略必需的 PB 字段")
    return matched[0]


def _series(coverage: dict) -> list[dict]:
    """Validate and extract the required strategy series without blocking on display-only fields."""
    fields = coverage.get("fields", [])
    require(coverage.get("status") in ("complete", "partial") and fields, "完整核验数据后方可复算")
    required_name = _required_field_name(fields)
    required_field = next(f for f in fields if f["field"] == required_name)
    points = required_field["points"]
    require(
        len(points) == required_field["available"] == required_field["expected"]
        and not required_field["missing"],
        "必需策略字段存在缺口，禁止缩窗",
    )
    previous = None
    for point in points:
        period = point["period"]
        require(re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period), "需逐月数据")
        index = int(period[:4]) * 12 + int(period[-2:])
        require(previous is None or index == previous + 1, "存在重期或缺期")
        require(point["status"] == "ready" and _number(point["value"]), "存在未核实数值")
        previous = index
    require(len(points) >= WINDOW, "PB 未满 60 个月，不缩窗")
    return points


def replay(run_result: dict, coverage_result: dict) -> list[dict]:
    """Recompute immutable decisions, including corrections supplied by M7."""
    points = _series(coverage_result)
    parameters = run_result["parameters"]
    periods = []
    for end in range(WINDOW, len(points) + 1):
        window = points[end - WINDOW : end]
        current = window[-1]
        rank = sum(p["value"] <= current["value"] for p in window)
        percentile = rank / WINDOW
        triggered = percentile >= parameters["threshold"]
        periods.append(
            {
                "period": current["period"],
                "window_start": window[0]["period"],
                "cutoff": current["cutoff"],
                "version": current["version"],
                "pb": current["value"],
                "rank": rank,
                "percentile": percentile,
                "triggered": triggered,
                "target": 1 - parameters["reduction"] if triggered else 1.0,
                "effective": "next_tradable_time",
            }
        )
    return periods


def _reproduce(payload: dict, context: dict) -> dict:
    require(
        set(payload)
        == {"coverage_id", "variant", "parameters", "tolerance", "sample_use", "assignment_id"},
        "复算需要数据、版本、参数、容差、样本用途和委派",
    )
    coverage = record(context, payload["coverage_id"], "check_data")["result"]
    reviewer = assignment(context, payload["assignment_id"])
    params = _parameters(payload["variant"], payload["parameters"])
    tolerance = payload["tolerance"]
    require(
        isinstance(tolerance, dict)
        and set(tolerance) == {"absolute", "relative"}
        and all(_number(n) and 0 <= n < 1 for n in tolerance.values()),
        "需冻结绝对与相对容差",
    )
    require(payload["sample_use"] in ("holdout", "tuning", "development"), "未知样本用途")
    # Display-only fields (e.g. volatility) may be incomplete without blocking
    # replay(), but the required strategy field (pb / pb_lf) must be 100% complete.
    require(coverage.get("status") in ("complete", "partial"), "数据核验未完成，禁止缩窗")
    fields = coverage.get("fields", [])
    required_name = _required_field_name(fields)
    points = _series(coverage)
    run = {
        **payload,
        "parameters": params,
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
    rule = coverage.get("data_rule") or {}
    sample = context["mode"] == "sample"
    target = params["market"] if payload["variant"] == "migration" else None
    input_market = rule.get("market") if sample else coverage.get("input_market")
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
    if (
        rule.get("strategy") != RULE
        or rule.get("market") != "H00922.CSI"
        or (not sample and not bound)
    ):
        run.update(
            status="blocked",
            gaps=[
                {
                    "completed": "已登记数据快照、参数、容差和复核人",
                    "blocked": "缺少已核实且匹配目标市场的可执行规则",
                    "impact": "无法计算该版本目标，不能晋升",
                    "resume": "核实原文窗口、分位算法、模块规则和目标市场数据后重算",
                }
            ],
        )
        return run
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
    series = [{p["period"]: p for p in r["periods"]} for r in runs]
    differences = []
    for period in sorted(set().union(*series)):
        base = series[0].get(period)
        for key, run, points in zip(ids[1:], runs[1:], series[1:]):
            other = points.get(period)
            fields = []
            if base is None and other is None:
                continue
            if not base or not other:
                fields.append("period")
            else:
                for name in (
                    "cutoff",
                    "window_start",
                    "version",
                    "rank",
                    "triggered",
                    "target",
                    "effective",
                ):
                    if base[name] != other[name]:
                        fields.append(name)
                for name in ("pb", "percentile"):
                    if not all(
                        math.isclose(
                            base[name], other[name], abs_tol=t["absolute"], rel_tol=t["relative"]
                        )
                        for t in (runs[0]["tolerance"], run["tolerance"])
                    ):
                        fields.append(name)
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
                        "action_changed": bool(
                            {"period", "triggered", "target", "effective"}.intersection(fields)
                        ),
                    }
                )
    return {
        "status": "complete",
        "gaps": [],
        "run_ids": ids,
        "first_difference": differences[0]["period"] if differences else None,
        "reason": "、".join(differences[0]["fields"]) if differences else "冻结容差内一致",
        "parameter_differences": [
            {
                "run_id": key,
                "changes": {
                    name: [runs[0]["parameters"][name], value]
                    for name, value in r["parameters"].items()
                    if runs[0]["parameters"][name] != value
                },
            }
            for key, r in zip(ids[1:], runs[1:])
        ],
        "impact": differences,
        "effectiveness": "unverified",
        "versions": [
            {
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
            }
            for r in runs
        ],
    }


def apply(action: str, payload: dict, context: dict) -> dict:
    require(action in ("reproduce", "compare"), "未知复算操作")
    result = _reproduce(payload, context) if action == "reproduce" else _compare(payload, context)
    log.info("research_rsi_reproduction", action=action, status=result["status"])
    return result
