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
RULE_GF_FIVE_DIM = "gf_five_dim_dividend"
RULE_TECH_INDICATOR = "technical_indicator_timing"

SUPPORTED_STRATEGIES = (
    RULE_PB_LF_60,
    RULE_COMPOSITE_SCORE_TIMING,
    RULE_SECTOR_ROTATION_TOP_K,
    RULE_GF_FIVE_DIM,
    RULE_TECH_INDICATOR,
)

PB_WINDOW = 60
PB_REQUIRED_FIELDS = ("pb", "pb_lf")

TECH_INDICATORS = ("mfi_14", "rsi_14", "macd_hist", "ma_spread")
TECH_SIGNAL_MODES = ("threshold", "sign")
_TECH_BOUNDED_INDICATORS = frozenset({"mfi_14", "rsi_14"})
_TECH_INDICATOR_DEFAULTS: dict[str, dict[str, Any]] = {
    "mfi_14": {
        "signal_mode": "threshold",
        "lower_threshold": 20.0,
        "upper_threshold": 80.0,
        "bullish_weight": 1.0,
        "neutral_weight": 1.0,
        "bearish_weight": 0.0,
        "hold_in_band": False,
    },
    "rsi_14": {
        "signal_mode": "threshold",
        "lower_threshold": 30.0,
        "upper_threshold": 70.0,
        "bullish_weight": 1.0,
        "neutral_weight": 0.5,
        "bearish_weight": 0.0,
        "hold_in_band": False,
    },
    "macd_hist": {
        "signal_mode": "sign",
        "lower_threshold": 0.0,
        "upper_threshold": 0.0,
        "bullish_weight": 1.0,
        "neutral_weight": 0.5,
        "bearish_weight": 0.0,
        "hold_in_band": False,
    },
    "ma_spread": {
        "signal_mode": "sign",
        "lower_threshold": 0.0,
        "upper_threshold": 0.0,
        "bullish_weight": 1.0,
        "neutral_weight": 0.5,
        "bearish_weight": 0.0,
        "hold_in_band": False,
    },
}

GF_DIMENSIONS = (
    "macro",
    "valuation",
    "crowding",
    "volatility",
    "price_volume",
)
_GF_ROLLING_DIMENSIONS = frozenset({"macro", "valuation", "crowding", "volatility"})
_GF_DEFAULT_WINDOW = 60
_GF_DEFAULT_PCT_THRESHOLD = 0.8
_GF_DEFAULT_MFI_OVERSOLD = 20.0

_FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MARKET_RE = re.compile(r"^[A-Z0-9.]{1,32}$")
_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")

_PB_ALLOWED_PARAMS = frozenset({"reduction"})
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
_GF_ALLOWED_PARAMS = frozenset(
    {
        "enabled_dimensions",
        "pct_threshold",
        "window_months",
        "mfi_oversold",
        "active_only_equal_weight",
    }
)
_TECH_ALLOWED_PARAMS = frozenset(
    {
        "indicator",
        "signal_mode",
        "lower_threshold",
        "upper_threshold",
        "bullish_weight",
        "neutral_weight",
        "bearish_weight",
        "hold_in_band",
    }
)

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
    RULE_GF_FIVE_DIM: {
        "id": RULE_GF_FIVE_DIM,
        "label": "广发五维度红利择时",
        "description": (
            "广发证券五维度等权红利绝对收益仓位管理（宏观/估值/资金/波动/价量各占 20%），"
            "触发维度的对应权重（双子指标各半）下期转为现金，支持子集维度与 active-only 等权"
        ),
        "default_params": {
            "enabled_dimensions": list(GF_DIMENSIONS),
            "pct_threshold": _GF_DEFAULT_PCT_THRESHOLD,
            "window_months": _GF_DEFAULT_WINDOW,
            "mfi_oversold": _GF_DEFAULT_MFI_OVERSOLD,
            "active_only_equal_weight": False,
        },
        "required_fields_hint": (
            "按 enabled_dimensions 需提供对应月度字段：macro(cpi_yoy, cgb_1y_ytm)、"
            "valuation(pb)、crowding(dividend_fund_aum, dividend_fund_share)、"
            "volatility(volatility, market_return)、price_volume(mfi_14 或 mfi_signal)"
        ),
        "innovation_params": ("pct_threshold", "window_months", "mfi_oversold"),
    },
    RULE_TECH_INDICATOR: {
        "id": RULE_TECH_INDICATOR,
        "label": "经典技术指标择时",
        "description": (
            "经典技术指标月度择时（覆盖广发 125 指标体系中的 MFI(14)/RSI(14)/MACD 柱状线/双均线偏离），"
            "支持区间阈值与正负符号两种信号模式，按月末信号下期执行"
        ),
        "default_params": {
            "indicator": "mfi_14",
            "signal_mode": "threshold",
            "lower_threshold": 20.0,
            "upper_threshold": 80.0,
            "bullish_weight": 1.0,
            "neutral_weight": 1.0,
            "bearish_weight": 0.0,
            "hold_in_band": False,
        },
        "required_fields_hint": (
            "与 indicator 一致的月度指标字段：mfi_14、rsi_14、macd_hist 或 ma_spread（月频完整无缺口）"
        ),
        "innovation_params": (
            "lower_threshold",
            "upper_threshold",
            "neutral_weight",
            "bearish_weight",
        ),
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


def _validate_gf_params(
    params: dict[str, Any], *, rule_fields: list[str] | None = None
) -> list[str]:
    errors: list[str] = []
    dims = params.get("enabled_dimensions")
    if (
        not isinstance(dims, list)
        or not dims
        or len(set(dims)) != len(dims)
        or any(not isinstance(d, str) or d not in GF_DIMENSIONS for d in dims)
    ):
        errors.append(
            "enabled_dimensions 必须为非空且无重复的合法维度列表（macro/valuation/crowding/volatility/price_volume）"
        )

    pct_th = params.get("pct_threshold")
    if not is_finite_number(pct_th) or not (0.0 < float(pct_th) <= 1.0):
        errors.append("pct_threshold 必须在 (0, 1] 范围内")

    win = params.get("window_months")
    if type(win) is not int or not (2 <= win <= 240):
        errors.append("window_months 必须为 2 至 240 之间的整数")

    mfi_os = params.get("mfi_oversold")
    if not is_finite_number(mfi_os) or not (0.0 <= float(mfi_os) <= 100.0):
        errors.append("mfi_oversold 必须在 [0, 100] 范围内")

    active_only = params.get("active_only_equal_weight")
    if not isinstance(active_only, bool):
        errors.append("active_only_equal_weight 必须为布尔值")

    if (
        rule_fields is not None
        and isinstance(dims, list)
        and all(d in GF_DIMENSIONS for d in dims)
        and active_only is False
    ):
        missing = _gf_missing_rule_fields(dims, rule_fields)
        if missing:
            errors.append(f"数据规则字段缺少启用维度必需字段: {', '.join(missing)}")
    return errors


def _gf_missing_rule_fields(dims: list[str], available_fields: list[str]) -> list[str]:
    present = set(available_fields)
    missing: list[str] = []
    for dim in dims:
        if dim == "macro":
            for fname in ("cpi_yoy", "cgb_1y_ytm"):
                if fname not in present:
                    missing.append(fname)
        elif dim == "valuation":
            if not any(fname in present for fname in PB_REQUIRED_FIELDS):
                missing.append("pb")
        elif dim == "crowding":
            for fname in ("dividend_fund_aum", "dividend_fund_share"):
                if fname not in present:
                    missing.append(fname)
        elif dim == "volatility":
            for fname in ("volatility", "market_return"):
                if fname not in present:
                    missing.append(fname)
        elif dim == "price_volume" and ("mfi_14" not in present and "mfi_signal" not in present):
            missing.append("mfi_14")
    return list(dict.fromkeys(missing))


def _validate_tech_indicator_params(
    params: dict[str, Any], *, rule_fields: list[str] | None = None
) -> list[str]:
    errors: list[str] = []
    indicator = params.get("indicator")
    if not isinstance(indicator, str) or indicator not in TECH_INDICATORS:
        errors.append("indicator 必须为 mfi_14、rsi_14、macd_hist 或 ma_spread 之一")

    signal_mode = params.get("signal_mode")
    if not isinstance(signal_mode, str) or signal_mode not in TECH_SIGNAL_MODES:
        errors.append("signal_mode 必须为 threshold 或 sign")

    lower = params.get("lower_threshold")
    upper = params.get("upper_threshold")
    if not is_finite_number(lower) or not is_finite_number(upper):
        errors.append("技术指标择时阈值 lower_threshold 与 upper_threshold 必须为有限数值")
    elif signal_mode == "threshold":
        if float(lower) >= float(upper):
            errors.append("threshold 模式下必须满足 lower_threshold < upper_threshold")
        elif indicator in _TECH_BOUNDED_INDICATORS and (float(lower) < 0.0 or float(upper) > 100.0):
            errors.append(f"{indicator} 在 threshold 模式下的阈值必须在 [0, 100] 范围内")
    elif signal_mode == "sign" and float(lower) > float(upper):
        errors.append("sign 模式下必须满足 lower_threshold <= upper_threshold")

    for key in ("bullish_weight", "neutral_weight", "bearish_weight"):
        weight = params.get(key)
        if not is_finite_number(weight) or not (0.0 <= float(weight) <= 1.0):
            errors.append(f"仓位权重 {key} 必须在 [0, 1] 范围内")

    hold_in_band = params.get("hold_in_band")
    if type(hold_in_band) is not bool:
        errors.append("hold_in_band 必须为布尔值")

    if (
        rule_fields is not None
        and isinstance(indicator, str)
        and indicator in TECH_INDICATORS
        and indicator not in rule_fields
    ):
        errors.append(f"数据规则字段缺少必需技术指标字段: {indicator}")
    return errors


def build_base_params(strategy: str, rule: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Merge template defaults with rule.strategy_params and validate structurally."""
    if strategy == RULE_PB_LF_60:
        raw = rule.get("strategy_params")
        merged = deepcopy(STRATEGY_TEMPLATES[RULE_PB_LF_60]["default_params"])
        errors: list[str] = []
        if raw in (None, {}):
            return merged, errors
        if not isinstance(raw, dict):
            errors.append("PB 分位择时 strategy_params 必须为对象")
            return merged, errors
        unknown = sorted(set(raw) - _PB_ALLOWED_PARAMS)
        if unknown:
            errors.append("PB 分位择时原版仅允许可选的 reduction 参数")
            return merged, errors
        if "reduction" in raw:
            red = raw["reduction"]
            if not is_finite_number(red) or not (0.0 < float(red) <= 1.0):
                errors.append("PB 分位择时减仓幅度 reduction 必须在 (0, 1] 范围内")
            else:
                merged["reduction"] = float(red)
        return merged, errors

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

    if strategy == RULE_GF_FIVE_DIM:
        unknown = sorted(set(raw_params) - _GF_ALLOWED_PARAMS)
        if unknown:
            return {}, [f"gf_five_dim_dividend 含未知参数: {', '.join(unknown)}"]
        merged = deepcopy(STRATEGY_TEMPLATES[RULE_GF_FIVE_DIM]["default_params"])
        merged.update(deepcopy(raw_params))
        if rule.get("market"):
            merged["market"] = rule["market"]
        return merged, _validate_gf_params(merged, rule_fields=rule_fields)

    if strategy == RULE_TECH_INDICATOR:
        unknown = sorted(set(raw_params) - _TECH_ALLOWED_PARAMS)
        if unknown:
            return {}, [f"technical_indicator_timing 含未知参数: {', '.join(unknown)}"]
        raw_indicator = raw_params.get("indicator", "mfi_14")
        if not isinstance(raw_indicator, str) or raw_indicator not in TECH_INDICATORS:
            return {}, ["indicator 必须为 mfi_14、rsi_14、macd_hist 或 ma_spread 之一"]
        merged = {
            "indicator": raw_indicator,
            **deepcopy(_TECH_INDICATOR_DEFAULTS[raw_indicator]),
        }
        merged.update(deepcopy(raw_params))
        if rule.get("market"):
            merged["market"] = rule["market"]
        return merged, _validate_tech_indicator_params(merged, rule_fields=rule_fields)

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
        base_pb, base_errors = build_base_params(RULE_PB_LF_60, rule)
        base_reduction = base_pb["reduction"]
        market, threshold, reduction = "H00922.CSI", 0.8, base_reduction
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
                    is_finite_number(reduction)
                    and 0 < reduction <= 1
                    and reduction != base_reduction,
                    "请指定不同的创新减仓幅度",
                )
        return (
            {
                "market": market,
                "threshold": threshold,
                "window": PB_WINDOW,
                "reduction": reduction,
            },
            base_errors,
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
        elif strategy == RULE_GF_FIVE_DIM:
            if key == "window_months":
                _require(type(val) is int, "创新参数 window_months 必须为整数")
                _require(val != params.get("window_months"), "请指定不同的创新参数 window_months")
                params["window_months"] = val
            elif key == "pct_threshold":
                _require(is_finite_number(val), "创新参数 pct_threshold 必须为有限数值")
                _require(val != params.get("pct_threshold"), "请指定不同的创新参数 pct_threshold")
                params["pct_threshold"] = val
            else:
                _require(is_finite_number(val), "创新参数 mfi_oversold 必须为有限数值")
                _require(val != params.get("mfi_oversold"), "请指定不同的创新参数 mfi_oversold")
                params["mfi_oversold"] = val
        elif strategy == RULE_TECH_INDICATOR:
            _require(is_finite_number(val), f"创新参数 {key} 必须为有限数值")
            _require(val != params.get(key), f"请指定不同的创新参数 {key}")
            if key in ("neutral_weight", "bearish_weight"):
                _require(0.0 <= float(val) <= 1.0, f"{key} 必须在 [0, 1] 范围内")
            params[key] = float(val)

    # Re-validate after applying overrides so invalid combinations (e.g. bearish >= bullish,
    # top_k < 1, top_k > len(universe_fields), window_months < 2) fail closed cleanly.
    rule_fields = rule.get("fields") if isinstance(rule.get("fields"), list) else None
    if base_errors:
        return params, base_errors
    if strategy == RULE_COMPOSITE_SCORE_TIMING:
        return params, _validate_composite_params(params, rule_fields=rule_fields)
    if strategy == RULE_SECTOR_ROTATION_TOP_K:
        return params, _validate_sector_params(params, rule_fields=rule_fields)
    if strategy == RULE_GF_FIVE_DIM:
        return params, _validate_gf_params(params, rule_fields=rule_fields)
    if strategy == RULE_TECH_INDICATOR:
        return params, _validate_tech_indicator_params(params, rule_fields=rule_fields)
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

    if strategy == RULE_GF_FIVE_DIM:
        dims = params.get("enabled_dimensions") or list(GF_DIMENSIONS)
        available = {f.get("field") for f in fields if isinstance(f, dict)}
        req: list[str] = []
        for dim in dims:
            if dim == "macro":
                req.extend(["cpi_yoy", "cgb_1y_ytm"])
            elif dim == "valuation":
                matched_pb = [name for name in PB_REQUIRED_FIELDS if name in available]
                req.append(matched_pb[0] if len(matched_pb) == 1 else "pb")
            elif dim == "crowding":
                req.extend(["dividend_fund_aum", "dividend_fund_share"])
            elif dim == "volatility":
                req.extend(["volatility", "market_return"])
            elif dim == "price_volume":
                if "mfi_14" in available:
                    req.append("mfi_14")
                elif "mfi_signal" in available:
                    req.append("mfi_signal")
                else:
                    req.append("mfi_14")
        return list(dict.fromkeys(req))

    if strategy == RULE_TECH_INDICATOR:
        indicator = params.get("indicator", "mfi_14")
        _require(
            isinstance(indicator, str) and indicator in TECH_INDICATORS,
            "未知技术指标字段",
        )
        return [str(indicator)]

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


def _validate_monthly_series_relaxed(
    field_obj: dict[str, Any],
) -> tuple[list[dict[str, Any]], str | None]:
    """Validate period continuity and finite ready values for active-only equal-weight mode."""
    points = field_obj.get("points")
    if not isinstance(points, list) or not points:
        return [], f"字段 {field_obj.get('field')} 缺少有效月度数据"
    previous = None
    for point in points:
        period = point.get("period")
        if not isinstance(period, str) or not _PERIOD_RE.fullmatch(period):
            return [], f"字段 {field_obj.get('field')} 需逐月数据"
        index = int(period[:4]) * 12 + int(period[-2:])
        if previous is not None and index != previous + 1:
            return [], f"字段 {field_obj.get('field')} 存在重期或缺期"
        if point.get("status") == "ready" and not is_finite_number(point.get("value")):
            return [], f"字段 {field_obj.get('field')} 在 {period} 存在非有限数值"
        previous = index
    return points, None


def _gf_field_ready_window(
    series_by_field: dict[str, list[dict[str, Any]]],
    field_name: str,
    idx: int,
    window: int,
) -> list[dict[str, Any]] | None:
    points = series_by_field.get(field_name)
    if points is None or idx + 1 < window:
        return None
    window_points = points[idx - window + 1 : idx + 1]
    if all(p.get("status") == "ready" and is_finite_number(p.get("value")) for p in window_points):
        return window_points
    return None


def _gf_field_ready_point(
    series_by_field: dict[str, list[dict[str, Any]]],
    field_name: str,
    idx: int,
) -> dict[str, Any] | None:
    points = series_by_field.get(field_name)
    if points is None or idx < 0 or idx >= len(points):
        return None
    point = points[idx]
    if point.get("status") == "ready" and is_finite_number(point.get("value")):
        return point
    return None


def _gf_active_dimensions_at(
    enabled_dims: list[str],
    series_by_field: dict[str, list[dict[str, Any]]],
    idx: int,
    window_months: int,
) -> list[str]:
    active: list[str] = []
    for dim in enabled_dims:
        if dim == "macro":
            if (
                _gf_field_ready_window(series_by_field, "cpi_yoy", idx, window_months) is not None
                and _gf_field_ready_window(series_by_field, "cgb_1y_ytm", idx, window_months)
                is not None
            ):
                active.append(dim)
        elif dim == "valuation":
            pb_field = "pb" if "pb" in series_by_field else "pb_lf"
            if _gf_field_ready_window(series_by_field, pb_field, idx, window_months) is not None:
                active.append(dim)
        elif dim == "crowding":
            if (
                _gf_field_ready_window(series_by_field, "dividend_fund_aum", idx, window_months)
                is not None
                and _gf_field_ready_window(
                    series_by_field, "dividend_fund_share", idx, window_months
                )
                is not None
            ):
                active.append(dim)
        elif dim == "volatility":
            if (
                _gf_field_ready_window(series_by_field, "volatility", idx, window_months)
                is not None
                and _gf_field_ready_point(series_by_field, "market_return", idx) is not None
            ):
                active.append(dim)
        elif dim == "price_volume" and (
            _gf_field_ready_point(series_by_field, "mfi_14", idx) is not None
            or _gf_field_ready_point(series_by_field, "mfi_signal", idx) is not None
        ):
            active.append(dim)
    return active


def _gf_candidate_field_names(enabled_dims: list[str], available_names: set[str]) -> list[str]:
    candidates: list[str] = []
    for dim in enabled_dims:
        if dim == "macro":
            candidates.extend(["cpi_yoy", "cgb_1y_ytm"])
        elif dim == "valuation":
            candidates.extend([n for n in PB_REQUIRED_FIELDS if n in available_names])
        elif dim == "crowding":
            candidates.extend(["dividend_fund_aum", "dividend_fund_share"])
        elif dim == "volatility":
            candidates.extend(["volatility", "market_return"])
        elif dim == "price_volume":
            candidates.extend([n for n in ("mfi_14", "mfi_signal") if n in available_names])
    return [n for n in dict.fromkeys(candidates) if n in available_names]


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

    if strategy == RULE_GF_FIVE_DIM:
        dims = list(params.get("enabled_dimensions") or GF_DIMENSIONS)
        window_months = int(params.get("window_months", _GF_DEFAULT_WINDOW))
        active_only = bool(params.get("active_only_equal_weight", False))

        if "valuation" in dims and "pb" in by_name and "pb_lf" in by_name:
            return {}, [], "valuation 维度不可同时包含 pb 与 pb_lf 字段"

        if active_only:
            cand_names = _gf_candidate_field_names(dims, set(by_name))
            if not cand_names:
                return {}, [], "数据快照缺少任意启用维度的字段（active_dimensions=0）"
            series_by_field: dict[str, list[dict[str, Any]]] = {}
            period_order: list[str] | None = None
            for name in cand_names:
                points, err = _validate_monthly_series_relaxed(by_name[name])
                if err:
                    return {}, [], err
                periods = [p["period"] for p in points]
                if period_order is None:
                    period_order = periods
                elif periods != period_order:
                    return {}, [], f"字段 {name} 与其他维度字段的月度期间不一致"
                series_by_field[name] = points
            if not period_order:
                return {}, [], "缺少可复算的月度期间"
            has_any_active = any(
                bool(_gf_active_dimensions_at(dims, series_by_field, idx, window_months))
                for idx in range(len(period_order))
            )
            if not has_any_active:
                return (
                    {},
                    [],
                    "启用维度均无满足完整历史窗口的有效数据（active_dimensions=0），禁止编造或缩窗",
                )
            return series_by_field, period_order, None

        req_names = required_field_names(strategy, params, fields)
        missing_fields = [name for name in req_names if name not in by_name]
        if missing_fields:
            return {}, [], f"数据快照缺少必需字段: {', '.join(missing_fields)}"

        series_by_field = {}
        period_order = None
        field_errors: list[str] = []
        for name in req_names:
            points, err = _validate_monthly_series(by_name[name])
            if err:
                field_errors.append(err)
                continue
            periods = [p["period"] for p in points]
            if period_order is None:
                period_order = periods
            elif periods != period_order:
                field_errors.append(f"字段 {name} 与其他必需字段的月度期间不一致")
                continue
            series_by_field[name] = points
        if field_errors:
            return {}, [], "；".join(field_errors)
        if not period_order:
            return {}, [], "缺少可复算的月度期间"
        needs_rolling = any(dim in _GF_ROLLING_DIMENSIONS for dim in dims)
        if needs_rolling and len(period_order) < window_months:
            return (
                {},
                [],
                f"有效月数（{len(period_order)}）少于滚动窗口 window_months（{window_months}），禁止缩窗",
            )
        return series_by_field, period_order, None

    req_names = required_field_names(strategy, params, fields)
    if not req_names:
        return {}, [], "缺少策略必需字段定义"

    missing_fields = [name for name in req_names if name not in by_name]
    if missing_fields:
        return {}, [], f"数据快照缺少必需字段: {', '.join(missing_fields)}"

    series_by_field = {}
    period_order = None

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


def _quantize_weight(value: float) -> float:
    """Quantize portfolio/dimension weights to 6 decimal places, clamped to [0.0, 1.0].

    Preserves exact finite decimals (0.0, 0.1, 0.2, 0.4, 0.5, 0.6, 0.8, 1.0) bit-for-bit
    while ensuring arbitrary N-dimension / Top-K weights (e.g. 1/3 -> 0.333333, 2/3 -> 0.666667)
    satisfy `ledger.amount()`'s strict 8-decimal accounting invariant.
    """
    return round(max(0.0, min(1.0, float(value))), 6)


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
        target = _quantize_weight(1.0 - float(parameters["reduction"])) if triggered else 1.0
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
                "target": target,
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
    bull_w = _quantize_weight(float(params["bullish_weight"]))
    neut_w = _quantize_weight(float(params["neutral_weight"]))
    bear_w = _quantize_weight(float(params["bearish_weight"]))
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
    slot_weight = _quantize_weight(1.0 / top_k)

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
        target_weight = _quantize_weight(len(selected) / top_k)
        cash_weight = _quantize_weight(1.0 - target_weight)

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


def _inclusive_percentile(values: list[float]) -> tuple[int, float]:
    current = values[-1]
    rank = sum(v <= current for v in values)
    return rank, rank / len(values)


def _replay_gf_five_dim_dividend(
    run_result: dict[str, Any], coverage_result: dict[str, Any]
) -> list[dict[str, Any]]:
    params = run_result["parameters"]
    param_errors = _validate_gf_params(params)
    _require(not param_errors, "; ".join(param_errors))

    series_by_field, period_order, err = validate_coverage_for_template(
        RULE_GF_FIVE_DIM, params, coverage_result
    )
    _require(not err, err or "五维度红利数据校验失败")

    enabled_dims = list(params["enabled_dimensions"])
    pct_threshold = float(params["pct_threshold"])
    window_months = int(params["window_months"])
    mfi_oversold = float(params["mfi_oversold"])
    active_only = bool(params.get("active_only_equal_weight", False))
    pb_field = "pb" if "pb" in series_by_field else "pb_lf"

    if active_only:
        indices = range(len(period_order))
    else:
        needs_rolling = any(dim in _GF_ROLLING_DIMENSIONS for dim in enabled_dims)
        start_idx = (window_months - 1) if needs_rolling else 0
        indices = range(start_idx, len(period_order))

    periods: list[dict[str, Any]] = []
    for idx in indices:
        period = period_order[idx]
        if active_only:
            active_dims = _gf_active_dimensions_at(
                enabled_dims, series_by_field, idx, window_months
            )
            if not active_dims:
                continue
        else:
            active_dims = enabled_dims

        dim_budget = 1.0 / len(active_dims)
        dim_budget_q = _quantize_weight(dim_budget)
        dimension_signals: dict[str, dict[str, Any]] = {}
        dimension_weights: dict[str, float] = {}
        raw_dimension_weights: dict[str, float] = {}
        active_points: dict[str, dict[str, Any]] = {}

        for dim in active_dims:
            if dim == "macro":
                cpi_pts = series_by_field["cpi_yoy"][idx - window_months + 1 : idx + 1]
                cgb_pts = series_by_field["cgb_1y_ytm"][idx - window_months + 1 : idx + 1]
                active_points["cpi_yoy"] = cpi_pts[-1]
                active_points["cgb_1y_ytm"] = cgb_pts[-1]
                cpi_vals = [float(p["value"]) for p in cpi_pts]
                cgb_vals = [float(p["value"]) for p in cgb_pts]
                cpi_rank, cpi_pct = _inclusive_percentile(cpi_vals)
                cgb_rank, cgb_pct = _inclusive_percentile(cgb_vals)
                cpi_trig = cpi_pct >= pct_threshold
                cgb_trig = cgb_pct >= pct_threshold
                cash_frac = (0.5 if cpi_trig else 0.0) + (0.5 if cgb_trig else 0.0)
                raw_w = dim_budget * (1.0 - cash_frac)
                w = _quantize_weight(raw_w)
                raw_dimension_weights[dim] = raw_w
                dimension_weights[dim] = w
                dimension_signals[dim] = {
                    "triggered": cpi_trig or cgb_trig,
                    "weight": w,
                    "detail": {
                        "cpi_yoy": cpi_vals[-1],
                        "cpi_rank": cpi_rank,
                        "cpi_percentile": round(cpi_pct, 12),
                        "cpi_triggered": cpi_trig,
                        "cgb_1y_ytm": cgb_vals[-1],
                        "cgb_rank": cgb_rank,
                        "cgb_percentile": round(cgb_pct, 12),
                        "cgb_triggered": cgb_trig,
                        "budget": dim_budget_q,
                    },
                }
            elif dim == "valuation":
                pb_pts = series_by_field[pb_field][idx - window_months + 1 : idx + 1]
                active_points[pb_field] = pb_pts[-1]
                pb_vals = [float(p["value"]) for p in pb_pts]
                pb_rank, pb_pct = _inclusive_percentile(pb_vals)
                pb_trig = pb_pct >= pct_threshold
                raw_w = 0.0 if pb_trig else dim_budget
                w = _quantize_weight(raw_w)
                raw_dimension_weights[dim] = raw_w
                dimension_weights[dim] = w
                dimension_signals[dim] = {
                    "triggered": pb_trig,
                    "weight": w,
                    "detail": {
                        "field": pb_field,
                        "pb": pb_vals[-1],
                        "rank": pb_rank,
                        "percentile": round(pb_pct, 12),
                        "budget": dim_budget_q,
                    },
                }
            elif dim == "crowding":
                aum_pts = series_by_field["dividend_fund_aum"][idx - window_months + 1 : idx + 1]
                shr_pts = series_by_field["dividend_fund_share"][idx - window_months + 1 : idx + 1]
                active_points["dividend_fund_aum"] = aum_pts[-1]
                active_points["dividend_fund_share"] = shr_pts[-1]
                aum_vals = [float(p["value"]) for p in aum_pts]
                shr_vals = [float(p["value"]) for p in shr_pts]
                aum_rank, aum_pct = _inclusive_percentile(aum_vals)
                shr_rank, shr_pct = _inclusive_percentile(shr_vals)
                aum_trig = aum_pct >= pct_threshold
                shr_trig = shr_pct >= pct_threshold
                cash_frac = (0.5 if aum_trig else 0.0) + (0.5 if shr_trig else 0.0)
                raw_w = dim_budget * (1.0 - cash_frac)
                w = _quantize_weight(raw_w)
                raw_dimension_weights[dim] = raw_w
                dimension_weights[dim] = w
                dimension_signals[dim] = {
                    "triggered": aum_trig or shr_trig,
                    "weight": w,
                    "detail": {
                        "dividend_fund_aum": aum_vals[-1],
                        "aum_rank": aum_rank,
                        "aum_percentile": round(aum_pct, 12),
                        "aum_triggered": aum_trig,
                        "dividend_fund_share": shr_vals[-1],
                        "share_rank": shr_rank,
                        "share_percentile": round(shr_pct, 12),
                        "share_triggered": shr_trig,
                        "budget": dim_budget_q,
                    },
                }
            elif dim == "volatility":
                vol_pts = series_by_field["volatility"][idx - window_months + 1 : idx + 1]
                mkt_pt = series_by_field["market_return"][idx]
                active_points["volatility"] = vol_pts[-1]
                active_points["market_return"] = mkt_pt
                vol_vals = [float(p["value"]) for p in vol_pts]
                vol_rank, vol_pct = _inclusive_percentile(vol_vals)
                vol_high = vol_pct >= pct_threshold
                mkt_ret = float(mkt_pt["value"])
                mkt_down = mkt_ret < 0.0
                vol_trig = vol_high and mkt_down
                raw_w = 0.0 if vol_trig else dim_budget
                w = _quantize_weight(raw_w)
                raw_dimension_weights[dim] = raw_w
                dimension_weights[dim] = w
                dimension_signals[dim] = {
                    "triggered": vol_trig,
                    "weight": w,
                    "detail": {
                        "volatility": vol_vals[-1],
                        "vol_rank": vol_rank,
                        "vol_percentile": round(vol_pct, 12),
                        "vol_high": vol_high,
                        "market_return": mkt_ret,
                        "market_down": mkt_down,
                        "budget": dim_budget_q,
                    },
                }
            elif dim == "price_volume":
                mfi_pt = _gf_field_ready_point(series_by_field, "mfi_14", idx)
                if mfi_pt is not None:
                    active_points["mfi_14"] = mfi_pt
                    mfi_val = float(mfi_pt["value"])
                    pv_trig = mfi_val <= mfi_oversold
                    pv_detail = {
                        "field": "mfi_14",
                        "mfi_14": mfi_val,
                        "mfi_oversold": mfi_oversold,
                        "budget": dim_budget_q,
                    }
                else:
                    sig_pt = _gf_field_ready_point(series_by_field, "mfi_signal", idx)
                    _require(sig_pt is not None, f"期间 {period} 缺少价量维度 MFI 信号")
                    assert sig_pt is not None
                    active_points["mfi_signal"] = sig_pt
                    sig_val = float(sig_pt["value"])
                    pv_trig = sig_val <= 0.0
                    pv_detail = {
                        "field": "mfi_signal",
                        "mfi_signal": sig_val,
                        "budget": dim_budget_q,
                    }
                raw_w = 0.0 if pv_trig else dim_budget
                w = _quantize_weight(raw_w)
                raw_dimension_weights[dim] = raw_w
                dimension_weights[dim] = w
                dimension_signals[dim] = {
                    "triggered": pv_trig,
                    "weight": w,
                    "detail": pv_detail,
                }

        cutoffs = {p["cutoff"] for p in active_points.values()}
        _require(len(cutoffs) == 1, f"期间 {period} 各维度截止时点不一致")
        cutoff = next(iter(cutoffs))

        has_rolling_active = any(dim in _GF_ROLLING_DIMENSIONS for dim in active_dims)
        win_start = (
            period_order[idx - window_months + 1]
            if has_rolling_active and idx + 1 >= window_months
            else period_order[0]
        )
        target_weight = _quantize_weight(math.fsum(raw_dimension_weights.values()))
        any_triggered = any(sig["triggered"] for sig in dimension_signals.values())

        periods.append(
            {
                "period": period,
                "window_start": win_start,
                "cutoff": cutoff,
                "version": _combined_version(active_points),
                "triggered": any_triggered,
                "target": target_weight,
                "target_weight": target_weight,
                "dimension_weights": dimension_weights,
                "dimension_signals": dimension_signals,
                "active_dimensions": list(active_dims),
                "effective": "next_tradable_time",
            }
        )

    _require(bool(periods), "无任何维度具备完整历史数据（active_dimensions=0），无法复算")
    return periods


def _replay_tech_indicator_timing(
    run_result: dict[str, Any], coverage_result: dict[str, Any]
) -> list[dict[str, Any]]:
    params = run_result["parameters"]
    param_errors = _validate_tech_indicator_params(params)
    _require(not param_errors, "; ".join(param_errors))

    series_by_field, period_order, err = validate_coverage_for_template(
        RULE_TECH_INDICATOR, params, coverage_result
    )
    _require(not err, err or "技术指标数据校验失败")

    indicator = str(params["indicator"])
    signal_mode = str(params["signal_mode"])
    lower_th = float(params["lower_threshold"])
    upper_th = float(params["upper_threshold"])
    bull_w = _quantize_weight(float(params["bullish_weight"]))
    neut_w = _quantize_weight(float(params["neutral_weight"]))
    bear_w = _quantize_weight(float(params["bearish_weight"]))
    hold_in_band = bool(params.get("hold_in_band", False))

    points = series_by_field[indicator]
    window_start = period_order[0]
    periods: list[dict[str, Any]] = []
    prev_regime: str | None = None
    prev_weight: float | None = None

    for idx, period in enumerate(period_order):
        pt = points[idx]
        val = float(pt["value"])

        if val <= lower_th:
            regime = "bearish"
            target_weight = bear_w
            triggered = True
        elif (signal_mode == "threshold" and val >= upper_th) or (
            signal_mode == "sign" and val > upper_th
        ):
            regime = "bullish"
            target_weight = bull_w
            triggered = True
        elif hold_in_band and prev_regime is not None and prev_weight is not None:
            regime = prev_regime
            target_weight = prev_weight
            triggered = False
        else:
            regime = "neutral"
            target_weight = neut_w
            triggered = False

        prev_regime = regime
        prev_weight = target_weight

        periods.append(
            {
                "period": period,
                "window_start": window_start,
                "cutoff": pt["cutoff"],
                "version": _combined_version({indicator: pt}),
                "indicator": indicator,
                "signal_mode": signal_mode,
                "indicator_value": val,
                "regime": regime,
                "triggered": triggered,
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
    if strategy == RULE_GF_FIVE_DIM:
        return _replay_gf_five_dim_dividend(run_result, coverage_result)
    if strategy == RULE_TECH_INDICATOR:
        return _replay_tech_indicator_timing(run_result, coverage_result)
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

    if strategy == RULE_GF_FIVE_DIM:
        for name in (
            "cutoff",
            "window_start",
            "version",
            "active_dimensions",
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
            base.get("dimension_weights") or {},
            other.get("dimension_weights") or {},
        ):
            fields.append("dimension_weights")
        base_sigs = base.get("dimension_signals") or {}
        other_sigs = other.get("dimension_signals") or {}
        if set(base_sigs) != set(other_sigs) or any(
            base_sigs[d].get("triggered") != other_sigs[d].get("triggered")
            or not math.isclose(
                float(base_sigs[d].get("weight", 0.0)),
                float(other_sigs[d].get("weight", 0.0)),
                abs_tol=1e-12,
                rel_tol=0.0,
            )
            for d in base_sigs
        ):
            fields.append("dimension_signals")
        action_changed = bool(
            {
                "period",
                "active_dimensions",
                "triggered",
                "target",
                "target_weight",
                "dimension_weights",
                "effective",
            }.intersection(fields)
        )
        return fields, action_changed

    if strategy == RULE_TECH_INDICATOR:
        for name in (
            "cutoff",
            "window_start",
            "version",
            "indicator",
            "signal_mode",
            "regime",
            "triggered",
            "effective",
        ):
            if base.get(name) != other.get(name):
                fields.append(name)
        if not _close_under_both(
            float(base["indicator_value"]),
            float(other["indicator_value"]),
            base_tol,
            other_tol,
        ):
            fields.append("indicator_value")
        if not math.isclose(
            float(base["target_weight"]),
            float(other["target_weight"]),
            abs_tol=1e-12,
            rel_tol=0.0,
        ):
            fields.append("target_weight")
        action_changed = bool(
            {
                "period",
                "regime",
                "triggered",
                "target",
                "target_weight",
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
    if _dicts_differ_weights(
        base.get("dimension_weights") or {},
        other.get("dimension_weights") or {},
    ):
        fields.append("dimension_weights")
    action_changed = bool(
        {
            "period",
            "triggered",
            "target",
            "target_weight",
            "sector_weights",
            "dimension_weights",
            "effective",
        }.intersection(fields)
    )
    return fields, action_changed
