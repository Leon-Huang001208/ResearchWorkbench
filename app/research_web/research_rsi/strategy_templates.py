"""Pluggable, strictly fail-closed strategy template registry for RSI reproduction."""

from __future__ import annotations

import math
import re
from copy import deepcopy
from typing import Any, TypeGuard

from core.observability import get_logger

from ..store import StoreError
from .contracts import digest

log = get_logger(__name__)

RULE_PB_LF_60 = "pb_lf_60_inclusive_full"
RULE_COMPOSITE_SCORE_TIMING = "composite_score_timing"
RULE_SECTOR_ROTATION_TOP_K = "sector_rotation_top_k"

SUPPORTED_STRATEGIES = (
    RULE_PB_LF_60,
    RULE_COMPOSITE_SCORE_TIMING,
    RULE_SECTOR_ROTATION_TOP_K,
)

PB_WINDOW = 60
PB_REQUIRED_FIELDS = ("pb", "pb_lf")

_FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MARKET_RE = re.compile(r"^[A-Z0-9.]{1,32}$")
_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")

_COMPOSITE_ALLOWED_PARAMS = frozenset(
    {
        "bullish_threshold",
        "bearish_threshold",
        "bullish_weight",
        "neutral_weight",
        "bearish_weight",
        "score_field",
        "factor_weights",
    }
)
_SECTOR_ALLOWED_PARAMS = frozenset({"top_k", "universe_fields", "min_score"})

STRATEGY_TEMPLATES: dict[str, dict[str, Any]] = {
    RULE_PB_LF_60: {
        "id": RULE_PB_LF_60,
        "label": "PB 分位择时",
        "description": (
            "近 60 个月含当期 PB(LF) 分位（按 ≤ 计数），分位 ≥ 80% 下期减仓 20 个百分点，其余满仓"
        ),
        "default_params": {
            "market": "H00922.CSI",
            "threshold": 0.8,
            "window": PB_WINDOW,
            "reduction": 0.2,
        },
        "required_fields_hint": "pb 或 pb_lf（满 60 个月连续月频，可选 volatility 仅展示）",
        "innovation_params": ("threshold", "reduction"),
    },
    RULE_COMPOSITE_SCORE_TIMING: {
        "id": RULE_COMPOSITE_SCORE_TIMING,
        "label": "多因子综合择时",
        "description": (
            "多因子综合打分月度择时（如红利风格 7 因子模型），按看多/中性/看空阈值映射目标仓位并输出逐期因子归因"
        ),
        "default_params": {
            "bullish_threshold": 0.5,
            "bearish_threshold": -0.5,
            "bullish_weight": 1.0,
            "neutral_weight": 0.5,
            "bearish_weight": 0.0,
            "score_field": "composite_score",
            "factor_weights": None,
        },
        "required_fields_hint": (
            "composite_score（单综合分字段）或 factor_weights 指定的全部因子字段（月频完整无缺口）"
        ),
        "innovation_params": ("bullish_threshold", "bearish_threshold", "neutral_weight"),
    },
    RULE_SECTOR_ROTATION_TOP_K: {
        "id": RULE_SECTOR_ROTATION_TOP_K,
        "label": "行业轮动 Top-K",
        "description": (
            "月度 Top-K 等权行业轮动（如“预期共振”行业轮动模型），按得分降序确定性排序，低于 min_score 留作现金"
        ),
        "default_params": {
            "top_k": 5,
            "universe_fields": [],
            "min_score": None,
        },
        "required_fields_hint": "universe_fields 对应的全部行业得分字段（数量 ≥ top_k，月频完整无缺口）",
        "innovation_params": ("top_k", "min_score"),
    },
}


def is_finite_number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and -1e308 < value < 1e308
    )


def _require(condition: object, message: str) -> None:
    if not condition:
        raise StoreError(message, "invalid_reproduction", 422)


def get_template_meta(strategy_id: str) -> dict[str, Any]:
    meta = STRATEGY_TEMPLATES.get(strategy_id)
    if meta is None:
        raise StoreError("未知策略模板", "invalid_strategy_template", 422)
    return deepcopy(meta)


def strategy_label(strategy_id: str | None) -> str:
    if strategy_id and strategy_id in STRATEGY_TEMPLATES:
        return str(STRATEGY_TEMPLATES[strategy_id]["label"])
    return "未知策略"


def _validate_field_name(name: object) -> bool:
    return isinstance(name, str) and bool(_FIELD_RE.fullmatch(name))


def _validate_composite_params(
    params: dict[str, Any], *, rule_fields: list[str] | None = None
) -> list[str]:
    errors: list[str] = []
    bull = params.get("bullish_threshold")
    bear = params.get("bearish_threshold")
    if not is_finite_number(bull) or not is_finite_number(bear):
        errors.append("多因子择时阈值必须为有限数值")
    elif bear >= bull:
        errors.append("看空阈值必须严格小于看多阈值（bearish_threshold < bullish_threshold）")

    for key in ("bullish_weight", "neutral_weight", "bearish_weight"):
        weight = params.get(key)
        if not is_finite_number(weight) or not (0.0 <= float(weight) <= 1.0):
            errors.append(f"仓位权重 {key} 必须在 [0, 1] 范围内")

    score_field = params.get("score_field")
    if not _validate_field_name(score_field):
        errors.append("score_field 必须为合法字段名")

    factor_weights = params.get("factor_weights")
    required_fields: list[str] = []
    if factor_weights is not None:
        if not isinstance(factor_weights, dict) or not factor_weights:
            errors.append("factor_weights 若提供则必须为非空字典")
        else:
            valid_weights = True
            for fname, fweight in factor_weights.items():
                if not _validate_field_name(fname) or not is_finite_number(fweight):
                    valid_weights = False
                    break
            if not valid_weights:
                errors.append("factor_weights 键必须为合法字段名且权重为有限数值")
            elif not any(abs(float(w)) > 0.0 for w in factor_weights.values()):
                errors.append("factor_weights 至少需包含一项非零权重")
            else:
                required_fields = list(factor_weights.keys())
    elif _validate_field_name(score_field):
        required_fields = [str(score_field)]

    if rule_fields is not None and required_fields:
        missing = [f for f in required_fields if f not in rule_fields]
        if missing:
            errors.append(f"数据规则字段缺少必需打分/因子字段: {', '.join(missing)}")
    return errors


def _validate_sector_params(
    params: dict[str, Any], *, rule_fields: list[str] | None = None
) -> list[str]:
    errors: list[str] = []
    top_k = params.get("top_k")
    if type(top_k) is not int or top_k < 1:
        errors.append("top_k 必须为大于等于 1 的整数")

    universe = params.get("universe_fields")
    if (
        not isinstance(universe, list)
        or not universe
        or len(set(universe)) != len(universe)
        or any(not _validate_field_name(f) for f in universe)
    ):
        errors.append("universe_fields 必须为非空且无重复的合法行业字段列表")
    elif type(top_k) is int and top_k >= 1 and len(universe) < top_k:
        errors.append(f"行业池字段数（{len(universe)}）少于 top_k（{top_k}）")

    if rule_fields is not None and isinstance(universe, list):
        missing = [f for f in universe if f not in rule_fields]
        if missing:
            errors.append(f"数据规则字段缺少行业池字段: {', '.join(missing)}")

    min_score = params.get("min_score")
    if min_score is not None and not is_finite_number(min_score):
        errors.append("min_score 必须为空或有限数值")
    return errors


def build_base_params(strategy: str, rule: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Merge template defaults with rule.strategy_params and validate structurally."""
    if strategy == RULE_PB_LF_60:
        raw = rule.get("strategy_params")
        errors: list[str] = []
        if raw not in (None, {}):
            errors.append("PB 分位择时原版不允许自定义 strategy_params")
        return deepcopy(STRATEGY_TEMPLATES[RULE_PB_LF_60]["default_params"]), errors

    raw = rule.get("strategy_params")
    if raw is not None and not isinstance(raw, dict):
        return {}, ["strategy_params 必须为对象"]
    raw_params = raw or {}
    rule_fields = rule.get("fields") if isinstance(rule.get("fields"), list) else None

    if strategy == RULE_COMPOSITE_SCORE_TIMING:
        unknown = sorted(set(raw_params) - _COMPOSITE_ALLOWED_PARAMS)
        if unknown:
            return {}, [f"composite_score_timing 含未知参数: {', '.join(unknown)}"]
        merged = deepcopy(STRATEGY_TEMPLATES[RULE_COMPOSITE_SCORE_TIMING]["default_params"])
        merged.update(deepcopy(raw_params))
        if rule.get("market"):
            merged["market"] = rule["market"]
        return merged, _validate_composite_params(merged, rule_fields=rule_fields)

    if strategy == RULE_SECTOR_ROTATION_TOP_K:
        unknown = sorted(set(raw_params) - _SECTOR_ALLOWED_PARAMS)
        if unknown:
            return {}, [f"sector_rotation_top_k 含未知参数: {', '.join(unknown)}"]
        merged = deepcopy(STRATEGY_TEMPLATES[RULE_SECTOR_ROTATION_TOP_K]["default_params"])
        merged.update(deepcopy(raw_params))
        if "universe_fields" not in raw_params and rule_fields:
            merged["universe_fields"] = list(rule_fields)
        if rule.get("market"):
            merged["market"] = rule["market"]
        return merged, _validate_sector_params(merged, rule_fields=rule_fields)

    return {}, ["未知策略模板"]


def validate_template_rule(rule: dict[str, Any]) -> list[str]:
    """Validate structured data_rule parameters for evidence confirmation."""
    strategy = rule.get("strategy")
    if strategy not in STRATEGY_TEMPLATES:
        return ["未知策略模板"]
    errors: list[str] = []
    if not rule.get("market"):
        errors.append("策略规则缺少市场代码")
    _, param_errors = build_base_params(strategy, rule)
    errors.extend(param_errors)
    return errors


def resolve_parameters(
    strategy: str,
    variant: str,
    options: dict[str, Any],
    rule: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    """Resolve parameters for original, migration, or single-parameter innovation."""
    _require(isinstance(options, dict), "需要参数对象")
    _require(variant in ("original", "migration", "innovation"), "未知复现版本")

    if strategy == RULE_PB_LF_60:
        market, threshold, reduction = "H00922.CSI", 0.8, 0.2
        if variant == "original":
            _require(not options, "原文参数不可改动，请另存创新版")
        elif variant == "migration":
            market = options.get("market")
            _require(
                set(options) == {"market"}
                and isinstance(market, str)
                and _MARKET_RE.fullmatch(market)
                and market != "H00922.CSI",
                "请明确迁移目标市场",
            )
        elif variant == "innovation":
            _require(
                len(options) == 1 and set(options) <= {"threshold", "reduction"},
                "请指定不同的创新分位阈值或减仓幅度（每次仅改一项）",
            )
            if "threshold" in options:
                threshold = options["threshold"]
                _require(
                    is_finite_number(threshold) and 0 < threshold <= 1 and threshold != 0.8,
                    "请指定不同的创新分位阈值",
                )
            else:
                reduction = options["reduction"]
                _require(
                    is_finite_number(reduction) and 0 < reduction <= 1 and reduction != 0.2,
                    "请指定不同的创新减仓幅度",
                )
        return (
            {
                "market": market,
                "threshold": threshold,
                "window": PB_WINDOW,
                "reduction": reduction,
            },
            [],
        )

    base, base_errors = build_base_params(strategy, rule)
    base_market = rule.get("market") or base.get("market")
    params = deepcopy(base)
    if base_market:
        params["market"] = base_market

    if variant == "original":
        _require(not options, "原文参数不可改动，请另存创新版")
    elif variant == "migration":
        target_market = options.get("market")
        _require(
            set(options) == {"market"}
            and isinstance(target_market, str)
            and _MARKET_RE.fullmatch(target_market)
            and target_market != base_market,
            "请明确迁移目标市场",
        )
        params["market"] = target_market
    elif variant == "innovation":
        allowed = set(STRATEGY_TEMPLATES[strategy]["innovation_params"])
        _require(
            len(options) == 1 and set(options) <= allowed,
            f"创新版仅允许单次改动以下一项参数: {', '.join(sorted(allowed))}",
        )
        key, val = next(iter(options.items()))
        if strategy == RULE_COMPOSITE_SCORE_TIMING:
            _require(is_finite_number(val), f"创新参数 {key} 必须为有限数值")
            _require(val != params.get(key), f"请指定不同的创新参数 {key}")
            if key == "neutral_weight":
                _require(0.0 <= float(val) <= 1.0, "neutral_weight 必须在 [0, 1] 范围内")
            params[key] = val
        elif strategy == RULE_SECTOR_ROTATION_TOP_K:
            if key == "top_k":
                _require(type(val) is int, "创新参数 top_k 必须为整数")
                _require(val != params.get("top_k"), "请指定不同的创新参数 top_k")
                params["top_k"] = val
            else:
                _require(
                    val is None or is_finite_number(val), "创新参数 min_score 必须为空或有限数值"
                )
                _require(val != params.get("min_score"), "请指定不同的创新参数 min_score")
                params["min_score"] = val

    # Re-validate after applying overrides so invalid combinations (e.g. bearish >= bullish,
    # top_k < 1, top_k > len(universe_fields)) fail closed cleanly.
    rule_fields = rule.get("fields") if isinstance(rule.get("fields"), list) else None
    if base_errors:
        return params, base_errors
    if strategy == RULE_COMPOSITE_SCORE_TIMING:
        return params, _validate_composite_params(params, rule_fields=rule_fields)
    if strategy == RULE_SECTOR_ROTATION_TOP_K:
        return params, _validate_sector_params(params, rule_fields=rule_fields)
    return params, ["未知策略模板"]


def required_field_names(strategy: str, params: dict[str, Any], fields: list[dict]) -> list[str]:
    """Return the exact field names required to execute the template."""
    if strategy == RULE_PB_LF_60:
        names = [f.get("field") for f in fields]
        _require(len(names) == len(set(names)), "数据窗口有缺口或字段重复")
        matched = [name for name in PB_REQUIRED_FIELDS if name in names]
        _require(len(matched) == 1, "缺少策略必需的 PB 字段")
        return [matched[0]]

    if strategy == RULE_COMPOSITE_SCORE_TIMING:
        factor_weights = params.get("factor_weights")
        if isinstance(factor_weights, dict) and factor_weights:
            return list(factor_weights.keys())
        score_field = params.get("score_field", "composite_score")
        return [str(score_field)]

    if strategy == RULE_SECTOR_ROTATION_TOP_K:
        universe = params.get("universe_fields") or []
        return list(universe)

    raise StoreError("未知策略模板", "invalid_strategy_template", 422)


def _validate_monthly_series(field_obj: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """Validate one coverage field's monthly continuity and readiness."""
    points = field_obj.get("points")
    if not isinstance(points, list) or not points:
        return [], f"字段 {field_obj.get('field')} 缺少有效月度数据"
    if (
        len(points) != field_obj.get("available")
        or len(points) != field_obj.get("expected")
        or field_obj.get("missing")
    ):
        return [], f"必需字段 {field_obj.get('field')} 存在缺口，禁止缩窗或编造"
    previous = None
    for point in points:
        period = point.get("period")
        if not isinstance(period, str) or not _PERIOD_RE.fullmatch(period):
            return [], f"字段 {field_obj.get('field')} 需逐月数据"
        index = int(period[:4]) * 12 + int(period[-2:])
        if previous is not None and index != previous + 1:
            return [], f"字段 {field_obj.get('field')} 存在重期或缺期"
        if point.get("status") != "ready" or not is_finite_number(point.get("value")):
            return [], f"字段 {field_obj.get('field')} 在 {period} 存在未核实数值"
        previous = index
    return points, None


def validate_coverage_for_template(
    strategy: str,
    params: dict[str, Any],
    coverage: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], list[str], str | None]:
    """Validate coverage inputs for a non-PB template without mutating inputs.

    Returns `(series_by_field, period_order, error_reason)`.
    """
    fields = coverage.get("fields")
    if (
        coverage.get("status") not in ("complete", "partial")
        or not isinstance(fields, list)
        or not fields
    ):
        return {}, [], "完整核验数据后方可复算"

    names = [f.get("field") for f in fields]
    if len(names) != len(set(names)):
        return {}, [], "数据窗口存在重复字段"

    by_name = {f["field"]: f for f in fields}
    req_names = required_field_names(strategy, params, fields)
    if not req_names:
        return {}, [], "缺少策略必需字段定义"

    missing_fields = [name for name in req_names if name not in by_name]
    if missing_fields:
        return {}, [], f"数据快照缺少必需字段: {', '.join(missing_fields)}"

    series_by_field: dict[str, list[dict[str, Any]]] = {}
    period_order: list[str] | None = None

    for name in req_names:
        points, err = _validate_monthly_series(by_name[name])
        if err:
            return {}, [], err
        periods = [p["period"] for p in points]
        if period_order is None:
            period_order = periods
        elif periods != period_order:
            return {}, [], f"字段 {name} 与其他必需字段的月度期间不一致"
        series_by_field[name] = points

    if not period_order:
        return {}, [], "缺少可复算的月度期间"

    if strategy == RULE_SECTOR_ROTATION_TOP_K:
        top_k = params.get("top_k")
        if type(top_k) is not int or top_k < 1:
            return {}, [], "top_k 必须为大于等于 1 的整数"
        if len(req_names) < top_k:
            return {}, [], f"可用行业字段数（{len(req_names)}）少于 top_k（{top_k}）"

    return series_by_field, period_order, None


def _pb_series(coverage: dict[str, Any]) -> list[dict[str, Any]]:
    """Preserve exact PB series validation & StoreError(422) semantics."""
    fields = coverage.get("fields", [])
    _require(coverage.get("status") in ("complete", "partial") and fields, "完整核验数据后方可复算")
    required_name = required_field_names(RULE_PB_LF_60, {}, fields)[0]
    required_field = next(f for f in fields if f["field"] == required_name)
    points = required_field["points"]
    _require(
        len(points) == required_field["available"] == required_field["expected"]
        and not required_field["missing"],
        "必需策略字段存在缺口，禁止缩窗",
    )
    previous = None
    for point in points:
        period = point["period"]
        _require(_PERIOD_RE.fullmatch(period), "需逐月数据")
        index = int(period[:4]) * 12 + int(period[-2:])
        _require(previous is None or index == previous + 1, "存在重期或缺期")
        _require(point["status"] == "ready" and is_finite_number(point["value"]), "存在未核实数值")
        previous = index
    _require(len(points) >= PB_WINDOW, "PB 未满 60 个月，不缩窗")
    return points


def _replay_pb(run_result: dict[str, Any], coverage_result: dict[str, Any]) -> list[dict[str, Any]]:
    points = _pb_series(coverage_result)
    parameters = run_result["parameters"]
    periods = []
    for end in range(PB_WINDOW, len(points) + 1):
        window = points[end - PB_WINDOW : end]
        current = window[-1]
        rank = sum(p["value"] <= current["value"] for p in window)
        percentile = rank / PB_WINDOW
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


def _combined_version(points_by_field: dict[str, dict[str, Any]]) -> str:
    if len(points_by_field) == 1:
        only = next(iter(points_by_field.values()))
        return str(only["version"])
    payload = {name: points_by_field[name]["version"] for name in sorted(points_by_field)}
    return "multi:" + digest(payload)[:24]


def _replay_composite_score_timing(
    run_result: dict[str, Any], coverage_result: dict[str, Any]
) -> list[dict[str, Any]]:
    params = run_result["parameters"]
    param_errors = _validate_composite_params(params)
    _require(not param_errors, "; ".join(param_errors))

    series_by_field, period_order, err = validate_coverage_for_template(
        RULE_COMPOSITE_SCORE_TIMING, params, coverage_result
    )
    _require(not err, err or "多因子数据校验失败")

    bull_th = float(params["bullish_threshold"])
    bear_th = float(params["bearish_threshold"])
    bull_w = float(params["bullish_weight"])
    neut_w = float(params["neutral_weight"])
    bear_w = float(params["bearish_weight"])
    factor_weights = params.get("factor_weights")
    score_field = str(params.get("score_field", "composite_score"))

    window_start = period_order[0]
    periods: list[dict[str, Any]] = []
    for idx, period in enumerate(period_order):
        period_points = {name: series_by_field[name][idx] for name in series_by_field}
        cutoffs = {p["cutoff"] for p in period_points.values()}
        _require(len(cutoffs) == 1, f"期间 {period} 各因子截止时点不一致")
        cutoff = next(iter(cutoffs))

        factor_breakdown: dict[str, float] = {}
        factor_values: dict[str, float] = {}
        if isinstance(factor_weights, dict) and factor_weights:
            contribs: list[float] = []
            for fname in sorted(factor_weights):
                val = float(period_points[fname]["value"])
                weight = float(factor_weights[fname])
                contrib = round(val * weight, 12)
                contribs.append(val * weight)
                factor_values[fname] = val
                factor_breakdown[fname] = contrib
            score = round(math.fsum(contribs), 12)
        else:
            val = float(period_points[score_field]["value"])
            score = round(val, 12)
            factor_values[score_field] = val
            factor_breakdown[score_field] = score

        if score >= bull_th:
            regime = "bullish"
            target_weight = bull_w
        elif score <= bear_th:
            regime = "bearish"
            target_weight = bear_w
        else:
            regime = "neutral"
            target_weight = neut_w

        periods.append(
            {
                "period": period,
                "window_start": window_start,
                "cutoff": cutoff,
                "version": _combined_version(period_points),
                "composite_score": score,
                "regime": regime,
                "triggered": regime != "neutral",
                "target": target_weight,
                "target_weight": target_weight,
                "factor_breakdown": factor_breakdown,
                "factor_values": factor_values,
                "effective": "next_tradable_time",
            }
        )
    return periods


def _replay_sector_rotation_top_k(
    run_result: dict[str, Any], coverage_result: dict[str, Any]
) -> list[dict[str, Any]]:
    params = run_result["parameters"]
    param_errors = _validate_sector_params(params)
    _require(not param_errors, "; ".join(param_errors))

    series_by_field, period_order, err = validate_coverage_for_template(
        RULE_SECTOR_ROTATION_TOP_K, params, coverage_result
    )
    _require(not err, err or "行业轮动数据校验失败")

    top_k = int(params["top_k"])
    universe_fields = list(params["universe_fields"])
    min_score = params.get("min_score")
    min_floor = float(min_score) if min_score is not None else None
    slot_weight = 1.0 / top_k

    window_start = period_order[0]
    periods: list[dict[str, Any]] = []
    for idx, period in enumerate(period_order):
        period_points = {name: series_by_field[name][idx] for name in universe_fields}
        cutoffs = {p["cutoff"] for p in period_points.values()}
        _require(len(cutoffs) == 1, f"期间 {period} 各行业截止时点不一致")
        cutoff = next(iter(cutoffs))

        # Deterministic ranking: highest score first, alphabetical field name tie-break.
        scored = [(name, float(period_points[name]["value"])) for name in universe_fields]
        scored.sort(key=lambda item: (-item[1], item[0]))
        ranked_sectors = [name for name, _ in scored]
        scores_map = {name: score for name, score in scored}

        top_candidates = scored[:top_k]
        if min_floor is not None:
            selected = [name for name, score in top_candidates if score >= min_floor]
        else:
            selected = [name for name, _ in top_candidates]

        sector_weights = {name: slot_weight for name in selected}
        target_weight = min(1.0, round(len(selected) / top_k, 12))
        cash_weight = max(0.0, round(1.0 - target_weight, 12))

        periods.append(
            {
                "period": period,
                "window_start": window_start,
                "cutoff": cutoff,
                "version": _combined_version(period_points),
                "ranked_sectors": ranked_sectors,
                "selected_sectors": selected,
                "sector_scores": scores_map,
                "sector_weights": sector_weights,
                "cash_weight": cash_weight,
                "triggered": bool(selected),
                "target": target_weight,
                "target_weight": target_weight,
                "effective": "next_tradable_time",
            }
        )
    return periods


def replay(
    strategy: str, run_result: dict[str, Any], coverage_result: dict[str, Any]
) -> list[dict[str, Any]]:
    """Dispatch deterministic monthly replay for any supported strategy template."""
    if strategy == RULE_PB_LF_60:
        return _replay_pb(run_result, coverage_result)
    if strategy == RULE_COMPOSITE_SCORE_TIMING:
        return _replay_composite_score_timing(run_result, coverage_result)
    if strategy == RULE_SECTOR_ROTATION_TOP_K:
        return _replay_sector_rotation_top_k(run_result, coverage_result)
    log.warning("rsi_unknown_strategy_template", strategy=strategy)
    raise StoreError("未知策略模板", "invalid_strategy_template", 422)


def _close_under_both(a: float, b: float, tol_a: dict[str, Any], tol_b: dict[str, Any]) -> bool:
    return all(
        math.isclose(a, b, abs_tol=t["absolute"], rel_tol=t["relative"]) for t in (tol_a, tol_b)
    )


def _dicts_differ_weights(left: dict[str, float], right: dict[str, float]) -> bool:
    if set(left) != set(right):
        return True
    return any(not math.isclose(left[k], right[k], abs_tol=1e-12, rel_tol=0.0) for k in left)


def _breakdowns_differ(
    left: dict[str, Any],
    right: dict[str, Any],
    tol_a: dict[str, Any],
    tol_b: dict[str, Any],
) -> bool:
    if set(left) != set(right):
        return True
    for fname, l_entry in left.items():
        r_entry = right[fname]
        if is_finite_number(l_entry) and is_finite_number(r_entry):
            if not _close_under_both(float(l_entry), float(r_entry), tol_a, tol_b):
                return True
        elif l_entry != r_entry:
            return True
    return False


def _score_maps_differ(
    left: dict[str, float],
    right: dict[str, float],
    tol_a: dict[str, Any],
    tol_b: dict[str, Any],
) -> bool:
    if set(left) != set(right):
        return True
    return any(not _close_under_both(left[k], right[k], tol_a, tol_b) for k in left)


def compare_period(
    strategy: str,
    base: dict[str, Any],
    other: dict[str, Any],
    base_tol: dict[str, Any],
    other_tol: dict[str, Any],
) -> tuple[list[str], bool]:
    """Compare two period records and return `(diff_fields, action_changed)`."""
    fields: list[str] = []

    if strategy == RULE_PB_LF_60:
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
            if not _close_under_both(base[name], other[name], base_tol, other_tol):
                fields.append(name)
        action_changed = bool({"period", "triggered", "target", "effective"}.intersection(fields))
        return fields, action_changed

    if strategy == RULE_COMPOSITE_SCORE_TIMING:
        for name in ("cutoff", "window_start", "version", "regime", "triggered", "effective"):
            if base.get(name) != other.get(name):
                fields.append(name)
        if not _close_under_both(
            base["composite_score"], other["composite_score"], base_tol, other_tol
        ):
            fields.append("composite_score")
        if not math.isclose(
            float(base["target_weight"]),
            float(other["target_weight"]),
            abs_tol=1e-12,
            rel_tol=0.0,
        ):
            fields.append("target_weight")
        if _breakdowns_differ(
            base.get("factor_breakdown") or {},
            other.get("factor_breakdown") or {},
            base_tol,
            other_tol,
        ):
            fields.append("factor_breakdown")
        action_changed = bool(
            {"period", "regime", "triggered", "target", "target_weight", "effective"}.intersection(
                fields
            )
        )
        return fields, action_changed

    if strategy == RULE_SECTOR_ROTATION_TOP_K:
        for name in (
            "cutoff",
            "window_start",
            "version",
            "selected_sectors",
            "triggered",
            "effective",
        ):
            if base.get(name) != other.get(name):
                fields.append(name)
        if not math.isclose(
            float(base["target_weight"]),
            float(other["target_weight"]),
            abs_tol=1e-12,
            rel_tol=0.0,
        ):
            fields.append("target_weight")
        if _dicts_differ_weights(
            base.get("sector_weights") or {},
            other.get("sector_weights") or {},
        ):
            fields.append("sector_weights")
        if _score_maps_differ(
            base.get("sector_scores") or {},
            other.get("sector_scores") or {},
            base_tol,
            other_tol,
        ):
            fields.append("sector_scores")
        action_changed = bool(
            {
                "period",
                "selected_sectors",
                "triggered",
                "target",
                "target_weight",
                "sector_weights",
                "effective",
            }.intersection(fields)
        )
        return fields, action_changed

    # Mixed-template fallback: compare common decision fields safely.
    for name in ("cutoff", "window_start", "version", "triggered", "effective"):
        if base.get(name) != other.get(name):
            fields.append(name)
    b_target = base.get("target_weight", base.get("target"))
    o_target = other.get("target_weight", other.get("target"))
    if (
        b_target is None
        or o_target is None
        or not math.isclose(float(b_target), float(o_target), abs_tol=1e-12, rel_tol=0.0)
    ):
        fields.append("target_weight")
    if (base.get("sector_weights") or {}) != (other.get("sector_weights") or {}):
        fields.append("sector_weights")
    action_changed = bool(
        {
            "period",
            "triggered",
            "target",
            "target_weight",
            "sector_weights",
            "effective",
        }.intersection(fields)
    )
    return fields, action_changed
