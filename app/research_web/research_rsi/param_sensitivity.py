"""Read-only M3 2D parameter grid sensitivity matrix (Window x Threshold).

Strict invariants:
- Strictly read-only: never mutates draft records, ledger, revision, or store state.
- Strictly zero-lookahead & causal: every `(window, threshold)` cell evaluates decisions
  using only observations `<= t` (no window shrinking, no future leakage), and decision
  at month `t` strictly earns `index_return_{t+1}` via `reproduction.compute_performance`.
- Bounded grid: `1 <= len(windows) <= 5` and `1 <= len(thresholds) <= 5` (max 25 cells),
  deduplicated and sorted ascending; invalid/out-of-range inputs fail closed with
  `StoreError(..., "invalid_sensitivity_grid", 422)`.
- Zero direct `pit_lake` / `market_store` / `research_engine` imports.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from copy import deepcopy
from datetime import UTC, datetime, time
from typing import Any, TypeGuard

from core.observability import get_logger

from ..research_drafts import ResearchDrafts
from ..store import StoreError
from . import data_adapter, reproduction, strategy_templates
from .data_adapter import month_end
from .service import Research, _superseded

log = get_logger(__name__)

DEFAULT_WINDOWS: tuple[int, ...] = (36, 48, 60, 72)
DEFAULT_THRESHOLDS: tuple[int, ...] = (70, 75, 80, 85, 90)

_MIN_WINDOW = 2
_MAX_WINDOW = 240
_MAX_AXIS_LEN = 5
_MIN_THRESHOLD = 1.0
_MAX_THRESHOLD = 100.0
_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_VALID_VARIANTS = frozenset({"original", "migration", "innovation"})
_TEMPLATE_ALIASES: dict[str, str] = {
    "pb_percentile_timing": strategy_templates.RULE_PB_LF_60,
}


def _fail_grid(message: str) -> StoreError:
    return StoreError(message, "invalid_sensitivity_grid", 422)


def _is_finite_number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and -1e308 < float(value) < 1e308
    )


def _normalize_windows(windows: Sequence[int]) -> list[int]:
    if not isinstance(windows, (list, tuple)) or not windows or len(windows) > 25:
        raise _fail_grid("滚动窗口网格必须为 1 至 5 个整数")
    parsed: list[int] = []
    for raw in windows:
        if type(raw) is not int or not (_MIN_WINDOW <= raw <= _MAX_WINDOW):
            raise _fail_grid(f"滚动窗口必须为 {_MIN_WINDOW} 至 {_MAX_WINDOW} 之间的整数")
        parsed.append(raw)
    cleaned = sorted(set(parsed))
    if not (1 <= len(cleaned) <= _MAX_AXIS_LEN):
        raise _fail_grid("滚动窗口网格维度必须在 1 至 5 个之间")
    return cleaned


def _clean_threshold_num(value: float) -> int | float:
    rounded = round(float(value), 4)
    if rounded.is_integer():
        return int(rounded)
    return rounded


def _normalize_thresholds(thresholds: Sequence[int | float]) -> list[int | float]:
    if not isinstance(thresholds, (list, tuple)) or not thresholds or len(thresholds) > 25:
        raise _fail_grid("分位阈值网格必须为 1 至 5 个数值")
    parsed: list[int | float] = []
    for raw in thresholds:
        if not _is_finite_number(raw):
            raise _fail_grid("分位阈值必须为有限数值")
        val = float(raw)
        if not (_MIN_THRESHOLD <= val <= _MAX_THRESHOLD):
            raise _fail_grid("分位阈值必须在 1 至 100 范围内（百分比口径）")
        parsed.append(_clean_threshold_num(val))
    cleaned = sorted(set(parsed))
    if not (1 <= len(cleaned) <= _MAX_AXIS_LEN):
        raise _fail_grid("分位阈值网格维度必须在 1 至 5 个之间")
    return cleaned


def _normalize_period_opt(value: str | None, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _PERIOD_RE.fullmatch(value.strip()):
        raise _fail_grid(f"{label} 必须为 YYYY-MM 格式")
    return value.strip()


def _normalize_strategy_template(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise _fail_grid("策略模板标识无效")
    raw = value.strip()
    canonical = _TEMPLATE_ALIASES.get(raw, raw)
    if canonical not in strategy_templates.STRATEGY_TEMPLATES:
        raise _fail_grid(f"不支持的策略模板：{raw}")
    return canonical


def _pct_to_grid_threshold(value: Any, default: int = 80) -> int | float:
    if not _is_finite_number(value):
        return default
    num = float(value)
    if 0.0 < num <= 1.0:
        return _clean_threshold_num(num * 100.0)
    if _MIN_THRESHOLD <= num <= _MAX_THRESHOLD:
        return _clean_threshold_num(num)
    return default


def _slice_coverage_until(coverage_result: dict[str, Any], end_month: str | None) -> dict[str, Any]:
    """Return a deep-copied coverage strictly truncated at `period <= end_month`."""
    cov = deepcopy(coverage_result)
    if end_month is None:
        return cov

    sliced_fields: list[dict[str, Any]] = []
    for field_obj in cov.get("fields") or []:
        if not isinstance(field_obj, dict):
            continue
        points = [
            pt
            for pt in (field_obj.get("points") or [])
            if isinstance(pt, dict) and str(pt.get("period") or "") <= end_month
        ]
        available = sum(1 for pt in points if pt.get("status") == "ready")
        sliced_fields.append(
            {
                **field_obj,
                "points": points,
                "expected": len(points),
                "available": available,
                "missing": len(points) - available,
            }
        )
    cov["fields"] = sliced_fields

    # Cap coverage as_of at month_end(end_month) so readiness fallback cannot look past end_month.
    end_cutoff = datetime.combine(month_end(end_month), time.max, UTC)
    existing_as_of = reproduction._parse_utc_instant(cov.get("as_of"))
    if existing_as_of is None or end_cutoff < existing_as_of:
        cov["as_of"] = end_cutoff.isoformat()
    return cov


def _validate_pb_series_for_window(
    coverage_result: dict[str, Any], window: int
) -> tuple[list[dict[str, Any]], str | None]:
    fields = coverage_result.get("fields") or []
    if coverage_result.get("status") not in ("complete", "partial") or not fields:
        return [], "完整核验数据后方可评估敏感性"
    names = [f.get("field") for f in fields if isinstance(f, dict)]
    if len(names) != len(set(names)):
        return [], "数据窗口存在重复字段"
    matched = [name for name in strategy_templates.PB_REQUIRED_FIELDS if name in names]
    if len(matched) != 1:
        return [], "缺少策略必需的 PB 字段"
    pb_field = next(f for f in fields if isinstance(f, dict) and f.get("field") == matched[0])
    points, err = strategy_templates._validate_monthly_series(pb_field)
    if err:
        return [], err
    if len(points) < window:
        return [], f"有效月数（{len(points)}）少于滚动窗口（{window}），禁止缩窗"
    return points, None


def _replay_pb_causal(
    coverage_result: dict[str, Any],
    *,
    window: int,
    threshold_frac: float,
    reduction: float,
) -> tuple[list[dict[str, Any]], str | None]:
    """Strictly causal inclusive rolling percentile PB timing for arbitrary window."""
    if not (0.0 < reduction <= 1.0):
        return [], "PB 减仓幅度 reduction 必须在 (0, 1] 范围内"
    points, err = _validate_pb_series_for_window(coverage_result, window)
    if err:
        return [], err

    periods: list[dict[str, Any]] = []
    for end in range(window, len(points) + 1):
        win_slice = points[end - window : end]
        current = win_slice[-1]
        cur_val = float(current["value"])
        rank = sum(float(p["value"]) <= cur_val for p in win_slice)
        percentile = rank / window
        triggered = percentile >= threshold_frac
        target = strategy_templates._quantize_weight(1.0 - reduction) if triggered else 1.0
        periods.append(
            {
                "period": current["period"],
                "window_start": win_slice[0]["period"],
                "cutoff": current["cutoff"],
                "version": current["version"],
                "pb": cur_val,
                "rank": rank,
                "percentile": percentile,
                "triggered": triggered,
                "target": target,
                "target_weight": target,
                "effective": "next_tradable_time",
            }
        )
    return periods, None


def _replay_cell(
    strategy: str,
    base_params: dict[str, Any],
    coverage_result: dict[str, Any],
    *,
    window: int,
    threshold_pct: float,
) -> tuple[list[dict[str, Any]], str | None]:
    """Execute one strictly causal `(window, threshold)` cell for the active template."""
    threshold_frac = round(float(threshold_pct) / 100.0, 6)

    if strategy == strategy_templates.RULE_GF_FIVE_DIM:
        cell_params = deepcopy(base_params)
        cell_params["window_months"] = int(window)
        cell_params["pct_threshold"] = threshold_frac
        param_errors = strategy_templates._validate_gf_params(cell_params)
        if param_errors:
            return [], "；".join(param_errors)
        _, _, cov_error = strategy_templates.validate_coverage_for_template(
            strategy, cell_params, coverage_result
        )
        if cov_error:
            return [], cov_error
        try:
            periods = strategy_templates.replay(
                strategy,
                {"parameters": cell_params, "strategy_template": strategy},
                coverage_result,
            )
            return periods, None
        except StoreError as exc:
            return [], str(exc)

    if strategy == strategy_templates.RULE_PB_LF_60:
        raw_reduction = base_params.get("reduction", 0.2)
        reduction = float(raw_reduction) if _is_finite_number(raw_reduction) else 0.2
        return _replay_pb_causal(
            coverage_result,
            window=int(window),
            threshold_frac=threshold_frac,
            reduction=reduction,
        )

    if strategy == strategy_templates.RULE_TECH_INDICATOR:
        cell_params = deepcopy(base_params)
        signal_mode = str(cell_params.get("signal_mode") or "threshold")
        indicator = str(cell_params.get("indicator") or "mfi_14")
        series_by_field, period_order, cov_error = (
            strategy_templates.validate_coverage_for_template(
                strategy, cell_params, coverage_result
            )
        )
        if cov_error:
            return [], cov_error
        if len(period_order) < window:
            return [], f"有效月数（{len(period_order)}）少于滚动窗口（{window}），禁止缩窗"

        if signal_mode == "threshold" and indicator in ("mfi_14", "rsi_14"):
            cell_params["upper_threshold"] = float(threshold_pct)
            param_errors = strategy_templates._validate_tech_indicator_params(cell_params)
            if param_errors:
                return [], "；".join(param_errors)
            try:
                full_periods = strategy_templates.replay(
                    strategy,
                    {"parameters": cell_params, "strategy_template": strategy},
                    coverage_result,
                )
            except StoreError as exc:
                return [], str(exc)
            return full_periods[window - 1 :], None

        # For unbounded/sign technical indicators (macd_hist, ma_spread), use strictly causal
        # rolling window percentile against threshold_frac.
        points = series_by_field[indicator]
        bull_w = strategy_templates._quantize_weight(float(cell_params.get("bullish_weight", 1.0)))
        neut_w = strategy_templates._quantize_weight(float(cell_params.get("neutral_weight", 0.5)))
        bear_w = strategy_templates._quantize_weight(float(cell_params.get("bearish_weight", 0.0)))
        low_frac = round(1.0 - threshold_frac, 6)
        tech_periods: list[dict[str, Any]] = []
        for end in range(window, len(points) + 1):
            win_slice = points[end - window : end]
            current = win_slice[-1]
            cur_val = float(current["value"])
            rank = sum(float(p["value"]) <= cur_val for p in win_slice)
            pct = rank / window
            if pct >= threshold_frac:
                target_w = bull_w
                triggered = True
            elif pct <= low_frac:
                target_w = bear_w
                triggered = True
            else:
                target_w = neut_w
                triggered = False
            tech_periods.append(
                {
                    "period": current["period"],
                    "window_start": win_slice[0]["period"],
                    "cutoff": current["cutoff"],
                    "version": current["version"],
                    "indicator": indicator,
                    "indicator_value": cur_val,
                    "percentile": pct,
                    "triggered": triggered,
                    "target": target_w,
                    "target_weight": target_w,
                    "effective": "next_tradable_time",
                }
            )
        return tech_periods, None

    if strategy == strategy_templates.RULE_COMPOSITE_SCORE_TIMING:
        cell_params = deepcopy(base_params)
        param_errors = strategy_templates._validate_composite_params(cell_params)
        if param_errors:
            return [], "；".join(param_errors)
        try:
            base_periods = strategy_templates.replay(
                strategy,
                {"parameters": cell_params, "strategy_template": strategy},
                coverage_result,
            )
        except StoreError as exc:
            return [], str(exc)
        if len(base_periods) < window:
            return [], f"有效月数（{len(base_periods)}）少于滚动窗口（{window}），禁止缩窗"
        bull_w = strategy_templates._quantize_weight(float(cell_params.get("bullish_weight", 1.0)))
        neut_w = strategy_templates._quantize_weight(float(cell_params.get("neutral_weight", 0.5)))
        bear_w = strategy_templates._quantize_weight(float(cell_params.get("bearish_weight", 0.0)))
        low_frac = round(1.0 - threshold_frac, 6)
        periods = []
        for end in range(window, len(base_periods) + 1):
            win_slice = base_periods[end - window : end]
            current = win_slice[-1]
            cur_score = float(current["composite_score"])
            rank = sum(float(p["composite_score"]) <= cur_score for p in win_slice)
            pct = rank / window
            if pct >= threshold_frac:
                target_w = bull_w
                regime = "bullish"
            elif pct <= low_frac:
                target_w = bear_w
                regime = "bearish"
            else:
                target_w = neut_w
                regime = "neutral"
            periods.append(
                {
                    **current,
                    "window_start": win_slice[0]["period"],
                    "regime": regime,
                    "triggered": regime != "neutral",
                    "target": target_w,
                    "target_weight": target_w,
                }
            )
        return periods, None

    if strategy == strategy_templates.RULE_SECTOR_ROTATION_TOP_K:
        cell_params = deepcopy(base_params)
        param_errors = strategy_templates._validate_sector_params(cell_params)
        if param_errors:
            return [], "；".join(param_errors)
        try:
            full_periods = strategy_templates.replay(
                strategy,
                {"parameters": cell_params, "strategy_template": strategy},
                coverage_result,
            )
        except StoreError as exc:
            return [], str(exc)
        if len(full_periods) < window:
            return [], f"有效月数（{len(full_periods)}）少于滚动窗口（{window}），禁止缩窗"
        return full_periods[window - 1 :], None

    return [], f"不支持的策略模板：{strategy}"


def _empty_cell(
    window: int,
    threshold: float,
    error: str,
    *,
    avg_weight_pct: float | None = None,
) -> dict[str, Any]:
    return {
        "window": window,
        "threshold": threshold,
        "eligible": False,
        "return_periods": 0,
        "cagr_pct": None,
        "excess_cagr_pct": None,
        "cumulative_return_pct": None,
        "benchmark_cagr_pct": None,
        "max_drawdown_pct": None,
        "drawdown_reduction_pct": None,
        "sharpe_zero_rf": None,
        "avg_weight_pct": avg_weight_pct,
        "error": error,
    }


def _avg_weight_pct(periods: list[dict[str, Any]]) -> float | None:
    weights: list[float] = []
    for row in periods:
        w = reproduction._period_target_weight(row)
        if w is not None:
            weights.append(w)
    if not weights:
        return None
    return round((sum(weights) / len(weights)) * 100.0, 2)


def _select_best_cell(
    cells: list[dict[str, Any]],
    metric_key: str,
) -> dict[str, Any] | None:
    """Select deterministic best eligible cell (highest value for excess, sharpe, and drawdown)."""
    best: dict[str, Any] | None = None
    best_val: float | None = None
    for cell in cells:
        if not cell.get("eligible"):
            continue
        val = cell.get(metric_key)
        if not _is_finite_number(val):
            continue
        num = float(val)
        if best is None or best_val is None or num > best_val:
            best = cell
            best_val = num
    return deepcopy(best) if best is not None else None


def _resolve_baseline(
    strategy: str,
    effective_base_params: dict[str, Any],
) -> dict[str, int | float]:
    if strategy == strategy_templates.RULE_GF_FIVE_DIM:
        win = effective_base_params.get("window_months", 60)
        th = _pct_to_grid_threshold(effective_base_params.get("pct_threshold", 0.8), 80)
        return {"window": int(win) if type(win) is int else 60, "threshold": th}
    if strategy == strategy_templates.RULE_PB_LF_60:
        win = effective_base_params.get("window", strategy_templates.PB_WINDOW)
        th = _pct_to_grid_threshold(effective_base_params.get("threshold", 0.8), 80)
        return {"window": int(win) if type(win) is int else 60, "threshold": th}
    if strategy == strategy_templates.RULE_TECH_INDICATOR:
        win = effective_base_params.get("window", 60)
        th = _pct_to_grid_threshold(effective_base_params.get("upper_threshold", 80), 80)
        return {"window": int(win) if type(win) is int else 60, "threshold": th}
    win = effective_base_params.get("window", 60)
    th = _pct_to_grid_threshold(effective_base_params.get("threshold", 0.8), 80)
    return {"window": int(win) if type(win) is int else 60, "threshold": th}


def run_parameter_sensitivity(
    store: Any,
    draft_id: str,
    *,
    owner: str,
    windows: Sequence[int] = DEFAULT_WINDOWS,
    thresholds: Sequence[int | float] = DEFAULT_THRESHOLDS,
    variant: str = "original",
    strategy_template: str | None = None,
    base_params: dict[str, Any] | None = None,
    start_month: str | None = None,
    end_month: str | None = None,
    market: str | None = None,
    daily_host: Any = None,
) -> dict[str, Any]:
    """Evaluate a bounded read-only 2D parameter grid (Window x Threshold) for an RSI draft."""
    clean_windows = _normalize_windows(windows)
    clean_thresholds = _normalize_thresholds(thresholds)

    if not isinstance(variant, str) or variant not in _VALID_VARIANTS:
        raise _fail_grid("variant 必须为 original、migration 或 innovation")

    explicit_template = _normalize_strategy_template(strategy_template)
    clean_start = _normalize_period_opt(start_month, "start_month")
    clean_end = _normalize_period_opt(end_month, "end_month")
    if clean_start and clean_end and clean_start > clean_end:
        raise _fail_grid("start_month 不能晚于 end_month")

    if base_params is not None and not isinstance(base_params, dict):
        raise _fail_grid("base_params 必须为参数字典")
    if market is not None and (not isinstance(market, str) or not market.strip()):
        raise _fail_grid("market 必须为非空市场代码")
    clean_market = market.strip() if isinstance(market, str) else None

    if not isinstance(owner, str) or not owner.strip():
        raise StoreError("无法核实当前账号", "draft_identity_required", 403)
    resolved_owner = owner.strip()

    drafts = ResearchDrafts(store, resolved_owner)
    research = Research(drafts, daily_host=daily_host)
    with store.write_lock:
        snapshot = research._snapshot(resolved_owner, draft_id)

    if "reason" in snapshot.draft:
        raise StoreError("材料不可读", snapshot.draft["reason"], 403)

    invalid_ids = _superseded(snapshot.records, snapshot.attempts)
    active_records = [r for r in snapshot.records if r["id"] not in invalid_ids]

    repro_records = [r for r in active_records if r["action"] == "reproduce"]
    matched_repro = next(
        (
            r
            for r in reversed(repro_records)
            if r["result"].get("variant") == variant and r["result"].get("status") == "complete"
        ),
        None,
    )
    if matched_repro is None:
        matched_repro = next(
            (r for r in reversed(repro_records) if r["result"].get("status") == "complete"),
            None,
        )
    if matched_repro is None and repro_records:
        matched_repro = repro_records[-1]

    cov_by_id = {r["id"]: r for r in active_records if r["action"] == "check_data"}
    cov_record = None
    if matched_repro is not None:
        cid = matched_repro["result"].get("coverage_id")
        if isinstance(cid, str) and cid in cov_by_id:
            cov_record = cov_by_id[cid]
    if cov_record is None:
        cov_records = [r for r in active_records if r["action"] == "check_data"]
        if variant == "migration" and clean_market:
            cov_record = next(
                (
                    r
                    for r in reversed(cov_records)
                    if r["result"].get("target_market") == clean_market
                    or r["result"].get("input_market") == clean_market
                ),
                None,
            )
        if cov_record is None and cov_records:
            cov_record = cov_records[-1]

    if cov_record is None:
        raise StoreError(
            "当前项目缺少已核验的月度数据快照，请先完成 M2-B 数据核验",
            "missing_coverage",
            404,
        )

    raw_coverage = cov_record["result"]
    rule = raw_coverage.get("data_rule") or {}

    resolved_template: str = explicit_template or (
        reproduction._strategy_for_run(matched_repro["result"], raw_coverage)
        if matched_repro is not None
        else (
            str(rule.get("strategy"))
            if isinstance(rule.get("strategy"), str)
            and rule.get("strategy") in strategy_templates.STRATEGY_TEMPLATES
            else strategy_templates.RULE_PB_LF_60
        )
    )
    if resolved_template not in strategy_templates.STRATEGY_TEMPLATES:
        resolved_template = strategy_templates.RULE_PB_LF_60

    built_base, _ = strategy_templates.build_base_params(resolved_template, rule)
    effective_base_params: dict[str, Any] = deepcopy(built_base)
    if matched_repro is not None:
        run_res = matched_repro["result"]
        run_tmpl = reproduction._strategy_for_run(run_res, raw_coverage)
        if run_tmpl == resolved_template:
            effective_base_params.update(
                deepcopy(run_res.get("template_params") or run_res.get("parameters") or {})
            )
    if base_params:
        effective_base_params.update(deepcopy(base_params))

    sample = snapshot.mode == "sample"
    resolved_market = (
        clean_market
        or (
            str(effective_base_params.get("market")).strip()
            if effective_base_params.get("market")
            else None
        )
        or (
            str(raw_coverage.get("input_market")).strip()
            if raw_coverage.get("input_market")
            else None
        )
        or (str(rule.get("market")).strip() if rule.get("market") else None)
    )
    if resolved_market:
        effective_base_params["market"] = resolved_market

    target_market = raw_coverage.get("target_market")
    if variant == "migration" and resolved_market and target_market is None:
        target_market = resolved_market

    sliced_coverage = _slice_coverage_until(raw_coverage, clean_end)
    baseline = _resolve_baseline(resolved_template, effective_base_params)

    # Cached read-only readiness callback so index_return is fetched at most once per month.
    host_kw = {"daily_host": daily_host} if daily_host is not None else {}
    readiness_cache: dict[tuple[str, str, str, str | None], dict[str, Any]] = {}

    def cached_readiness(
        field: str, period: str, as_of: datetime, *, target_market: str | None = None
    ) -> dict[str, Any]:
        if clean_end is not None and period > clean_end:
            return {"status": "blocked", "reason": "after_end_month"}
        cache_key = (field, period, as_of.isoformat(), target_market)
        if cache_key not in readiness_cache:
            readiness_cache[cache_key] = data_adapter.readiness(
                store,
                resolved_owner,
                field,
                period,
                as_of,
                target_market=target_market,
                **host_kw,
            )
        return readiness_cache[cache_key]

    perf_context = {
        "owner": resolved_owner,
        "mode": snapshot.mode,
        "now": cov_record.get("created_at") or sliced_coverage.get("as_of"),
        "readiness": cached_readiness,
    }
    input_market = (
        rule.get("market") if sample else (raw_coverage.get("input_market") or resolved_market)
    )

    cells: list[dict[str, Any]] = []
    for win in clean_windows:
        for th in clean_thresholds:
            periods, replay_err = _replay_cell(
                resolved_template,
                effective_base_params,
                sliced_coverage,
                window=win,
                threshold_pct=th,
            )
            if replay_err:
                cells.append(_empty_cell(win, th, replay_err))
                continue

            eval_periods = periods
            if clean_start is not None:
                eval_periods = [
                    p for p in eval_periods if str(p.get("period") or "") >= clean_start
                ]
            if clean_end is not None:
                eval_periods = [p for p in eval_periods if str(p.get("period") or "") <= clean_end]

            avg_wt = _avg_weight_pct(eval_periods)
            if len(eval_periods) < 2:
                cells.append(
                    _empty_cell(
                        win,
                        th,
                        "所选评估区间内有效决策期数不足 2 期，无法计算理论绩效",
                        avg_weight_pct=avg_wt,
                    )
                )
                continue

            perf = reproduction.compute_performance(
                eval_periods,
                sliced_coverage,
                input_market=input_market,
                target_market=target_market,
                sample=sample,
                context=perf_context,
            )
            if perf is None:
                cells.append(
                    _empty_cell(
                        win,
                        th,
                        "缺少连续指数收益数据（index_return），无法计算理论绩效",
                        avg_weight_pct=avg_wt,
                    )
                )
                continue

            cagr = perf.get("cagr")
            bench_cagr = perf.get("benchmark_cagr")
            cum_ret = perf.get("cumulative_return")
            max_dd = perf.get("max_drawdown")
            dd_red = perf.get("drawdown_reduction_pct")
            sharpe = perf.get("sharpe_zero_rf")

            cagr_pct = round(float(cagr) * 100.0, 4) if _is_finite_number(cagr) else None
            benchmark_cagr_pct = (
                round(float(bench_cagr) * 100.0, 4) if _is_finite_number(bench_cagr) else None
            )
            excess_cagr_pct = (
                round((float(cagr) - float(bench_cagr)) * 100.0, 4)
                if (_is_finite_number(cagr) and _is_finite_number(bench_cagr))
                else None
            )
            cumulative_return_pct = (
                round(float(cum_ret) * 100.0, 4) if _is_finite_number(cum_ret) else None
            )
            max_drawdown_pct = (
                round(float(max_dd) * 100.0, 4) if _is_finite_number(max_dd) else None
            )
            drawdown_reduction_pct = (
                round(float(dd_red) * 100.0, 4) if _is_finite_number(dd_red) else None
            )
            sharpe_zero_rf = round(float(sharpe), 4) if _is_finite_number(sharpe) else None

            # Compute matched average weight from theory_curve (excluding base 1.0 seed point)
            curve = perf.get("theory_curve") or []
            matched_weights = [
                float(pt["target_weight"])
                for pt in curve[1:]
                if isinstance(pt, dict) and _is_finite_number(pt.get("target_weight"))
            ]
            matched_avg_wt = (
                round((sum(matched_weights) / len(matched_weights)) * 100.0, 2)
                if matched_weights
                else avg_wt
            )

            cells.append(
                {
                    "window": win,
                    "threshold": th,
                    "eligible": True,
                    "return_periods": int(perf["return_periods"]),
                    "cagr_pct": cagr_pct,
                    "excess_cagr_pct": excess_cagr_pct,
                    "cumulative_return_pct": cumulative_return_pct,
                    "benchmark_cagr_pct": benchmark_cagr_pct,
                    "max_drawdown_pct": max_drawdown_pct,
                    "drawdown_reduction_pct": drawdown_reduction_pct,
                    "sharpe_zero_rf": sharpe_zero_rf,
                    "avg_weight_pct": matched_avg_wt,
                    "error": None,
                }
            )

    best_excess_cell = _select_best_cell(cells, "excess_cagr_pct")
    best_sharpe_cell = _select_best_cell(cells, "sharpe_zero_rf")
    best_drawdown_cell = _select_best_cell(cells, "max_drawdown_pct")

    eligible_count = sum(1 for c in cells if c["eligible"])
    log.info(
        "research_rsi_param_sensitivity_completed",
        draft_id=draft_id,
        owner=resolved_owner,
        strategy_template=resolved_template,
        market=resolved_market,
        windows=len(clean_windows),
        thresholds=len(clean_thresholds),
        eligible_cells=eligible_count,
        total_cells=len(cells),
    )
    return {
        "strategy_template": resolved_template,
        "market": resolved_market,
        "windows": clean_windows,
        "thresholds": clean_thresholds,
        "baseline": baseline,
        "best_excess_cell": best_excess_cell,
        "best_sharpe_cell": best_sharpe_cell,
        "best_drawdown_cell": best_drawdown_cell,
        "cells": cells,
    }
