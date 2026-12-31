"""10-Dimension Scenario Quality Scorer, Anomaly vs Error Classifier & Full-Universe Gap Reconciliation Engine (R6.2 & R18)."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

from core.observability import get_logger

from .semantic_master import MarketCode, TradingCalendarVerifier

log = get_logger(__name__)

QUALITY_DIMENSIONS: tuple[str, ...] = (
    "completeness",
    "timeliness",
    "accuracy",
    "consistency",
    "pit_fidelity",
    "universe_coverage",
    "schema_stability",
    "provenance",
    "license_compliance",
    "latency",
)
ScenarioPresetName = Literal[
    "intraday_monitor",
    "backtest_pit",
    "weekly_report",
    "fundamental_model",
]
SCORING_VERSION = "r18-quality-v1"


class QualityGovernanceError(ValueError):
    """Raised on invalid quality scoring, classification, or gap reconciliation inputs."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# ===========================================================================
# 1. 10-Dimension Weighted Scenario Quality Scorer (R6.2 & R18)
# ===========================================================================


@dataclass(frozen=True)
class ScenarioPreset:
    name: ScenarioPresetName
    weights: dict[str, float]
    hard_gates: dict[str, float]
    min_composite_score: float


SCENARIO_PRESETS: dict[ScenarioPresetName, ScenarioPreset] = {
    "intraday_monitor": ScenarioPreset(
        name="intraday_monitor",
        weights={
            "completeness": 0.12,
            "timeliness": 0.24,
            "accuracy": 0.12,
            "consistency": 0.06,
            "pit_fidelity": 0.04,
            "universe_coverage": 0.06,
            "schema_stability": 0.10,
            "provenance": 0.06,
            "license_compliance": 0.06,
            "latency": 0.14,
        },
        hard_gates={"license_compliance": 1.0, "timeliness": 0.70, "latency": 0.60},
        min_composite_score=75.0,
    ),
    "backtest_pit": ScenarioPreset(
        name="backtest_pit",
        weights={
            "completeness": 0.14,
            "timeliness": 0.04,
            "accuracy": 0.18,
            "consistency": 0.12,
            "pit_fidelity": 0.22,
            "universe_coverage": 0.10,
            "schema_stability": 0.05,
            "provenance": 0.09,
            "license_compliance": 0.04,
            "latency": 0.02,
        },
        hard_gates={
            "license_compliance": 1.0,
            "pit_fidelity": 0.90,
            "provenance": 0.85,
            "accuracy": 0.85,
        },
        min_composite_score=85.0,
    ),
    "weekly_report": ScenarioPreset(
        name="weekly_report",
        weights={
            "completeness": 0.16,
            "timeliness": 0.12,
            "accuracy": 0.20,
            "consistency": 0.14,
            "pit_fidelity": 0.08,
            "universe_coverage": 0.08,
            "schema_stability": 0.06,
            "provenance": 0.10,
            "license_compliance": 0.04,
            "latency": 0.02,
        },
        hard_gates={"license_compliance": 1.0, "accuracy": 0.85, "provenance": 0.80},
        min_composite_score=80.0,
    ),
    "fundamental_model": ScenarioPreset(
        name="fundamental_model",
        weights={
            "completeness": 0.14,
            "timeliness": 0.05,
            "accuracy": 0.22,
            "consistency": 0.18,
            "pit_fidelity": 0.14,
            "universe_coverage": 0.07,
            "schema_stability": 0.05,
            "provenance": 0.10,
            "license_compliance": 0.04,
            "latency": 0.01,
        },
        hard_gates={"license_compliance": 1.0, "accuracy": 0.90, "consistency": 0.85},
        min_composite_score=85.0,
    ),
}


class ScenarioQualityScorer:
    """10-dimension weighted scenario quality scorer enforcing hard gates & unverified separation."""

    def score(
        self,
        *,
        source_id: str,
        capability_id: str,
        scenario: ScenarioPresetName,
        metrics: Mapping[str, float | None],
        sample_size: int = 0,
        verified_scope: str = "",
    ) -> dict[str, Any]:
        if scenario not in SCENARIO_PRESETS:
            raise QualityGovernanceError("invalid_scenario", f"未知评分场景: {scenario}")
        unknown_keys = set(metrics.keys()) - set(QUALITY_DIMENSIONS)
        if unknown_keys:
            raise QualityGovernanceError(
                "unknown_quality_dimensions",
                f"包含未定义的质量维度: {', '.join(sorted(unknown_keys))}",
            )
        if type(sample_size) is not int or sample_size < 0:
            raise QualityGovernanceError("invalid_sample_size", "sample_size 须为非负整数")

        preset = SCENARIO_PRESETS[scenario]
        normalized: dict[str, float | None] = {}
        unverified_dims: list[str] = []

        for dim in QUALITY_DIMENSIONS:
            raw = metrics.get(dim)
            if raw is None:
                normalized[dim] = None
                unverified_dims.append(dim)
                continue
            if type(raw) not in {int, float} or not math.isfinite(float(raw)):
                raise QualityGovernanceError("invalid_metric_value", f"维度 {dim} 数值非法")
            val = float(raw)
            if not 0.0 <= val <= 1.0:
                raise QualityGovernanceError(
                    "metric_out_of_range", f"维度 {dim} 必须在 [0.0, 1.0] 范围内"
                )
            normalized[dim] = val

        # Check hard gates first (R18: high composite score NEVER overrides a hard gate failure!).
        failed_hard_gates: list[dict[str, Any]] = []
        unverified_hard_gates: list[str] = []
        for gate_dim, threshold in preset.hard_gates.items():
            val = normalized[gate_dim]
            if val is None:
                unverified_hard_gates.append(gate_dim)
            elif val < threshold:
                failed_hard_gates.append(
                    {
                        "dimension": gate_dim,
                        "actual": round(val, 4),
                        "threshold": threshold,
                    }
                )

        observed_weight = sum(
            preset.weights[dim] for dim in QUALITY_DIMENSIONS if normalized[dim] is not None
        )
        if observed_weight == 0.0:
            composite_score: float | None = None
        else:
            weighted_sum = sum(
                preset.weights[dim] * (normalized[dim] or 0.0)
                for dim in QUALITY_DIMENSIONS
                if normalized[dim] is not None
            )
            composite_score = round((weighted_sum / observed_weight) * 100.0, 2)

        hard_gate_passed = (not failed_hard_gates) and (not unverified_hard_gates)

        if failed_hard_gates:
            status = "gate_failed"
            recommended = False
        elif composite_score is None or unverified_hard_gates:
            status = "unverified"
            recommended = False
        elif composite_score < preset.min_composite_score:
            status = "low_quality"
            recommended = False
        else:
            status = "verified"
            recommended = True

        breakdown = {
            dim: {
                "weight": preset.weights[dim],
                "score": (
                    round(dim_val * 100.0, 2) if (dim_val := normalized[dim]) is not None else None
                ),
                "raw": normalized[dim],
                "hard_gate": preset.hard_gates.get(dim),
                "verified": normalized[dim] is not None,
            }
            for dim in QUALITY_DIMENSIONS
        }

        log.info(
            "quality_scenario_scored",
            source_id=source_id,
            capability_id=capability_id,
            scenario=scenario,
            status=status,
            composite_score=composite_score,
        )
        return {
            "source_id": source_id,
            "capability_id": capability_id,
            "scenario": scenario,
            "scoring_version": SCORING_VERSION,
            "status": status,
            "composite_score": composite_score,
            "min_composite_score": preset.min_composite_score,
            "hard_gate_passed": hard_gate_passed,
            "failed_hard_gates": failed_hard_gates,
            "unverified_hard_gates": unverified_hard_gates,
            "unverified_dimensions": unverified_dims,
            "observed_weight_ratio": round(observed_weight, 4),
            "recommended_for_scenario": recommended,
            "sample_size": sample_size,
            "verified_scope": verified_scope,
            "dimension_breakdown": breakdown,
        }


# ===========================================================================
# 2. Market-Anomaly vs True Data-Error Classifier (R18 Q3)
# ===========================================================================


@dataclass(frozen=True)
class BarObservation:
    """Single OHLCV market bar observation for anomaly-vs-error separation."""

    symbol: str
    trade_date: str
    open: float
    high: float
    low: float
    close: float
    volume: float
    prev_close: float | None = None
    amount: float | None = None
    avg_volume_20d: float | None = None
    board: Literal["CN_MAIN", "CN_ST", "CN_CHINEXT", "CN_STAR", "CN_BSE", "HKEX", "US"] = "CN_MAIN"
    is_suspended: bool = False
    is_ipo_uncapped: bool = False


_BOARD_LIMIT_PCT: dict[str, float | None] = {
    "CN_MAIN": 0.10,
    "CN_ST": 0.05,
    "CN_CHINEXT": 0.20,
    "CN_STAR": 0.20,
    "CN_BSE": 0.30,
    "HKEX": None,
    "US": None,
}


class AnomalyErrorClassifier:
    """Separates genuine extreme market anomalies from structural/impossible data errors."""

    def classify_bar(self, bar: BarObservation) -> dict[str, Any]:
        errors: list[str] = []
        anomalies: list[str] = []

        # 1. Hard structural / arithmetic impossibilities -> TRUE DATA ERROR
        numeric_fields = {
            "open": bar.open,
            "high": bar.high,
            "low": bar.low,
            "close": bar.close,
            "volume": bar.volume,
        }
        for fname, fval in numeric_fields.items():
            if type(fval) not in {int, float} or not math.isfinite(float(fval)):
                errors.append(f"non_finite_{fname}")

        if not errors:
            if bar.volume < 0:
                errors.append("negative_volume")
            if bar.amount is not None and bar.amount < 0:
                errors.append("negative_amount")
            if bar.open <= 0 or bar.high <= 0 or bar.low <= 0 or bar.close <= 0:
                errors.append("non_positive_price")
            if bar.high < bar.low:
                errors.append("impossible_high_below_low")
            if bar.high < max(bar.open, bar.close) - 1e-9:
                errors.append("impossible_high_below_open_or_close")
            if bar.low > min(bar.open, bar.close) + 1e-9:
                errors.append("impossible_low_above_open_or_close")

        if errors:
            return {
                "symbol": bar.symbol,
                "trade_date": bar.trade_date,
                "classification": "data_error",
                "category": "structural_or_impossible_bar",
                "reasons": errors,
                "preserve_raw_record": True,
                "auto_mutate_forbidden": True,
                "action": "quarantine_error",
            }

        # 2. Trading suspension check -> genuine market state (market_anomaly, NOT error!)
        if bar.is_suspended:
            if bar.volume > 0:
                return {
                    "symbol": bar.symbol,
                    "trade_date": bar.trade_date,
                    "classification": "data_error",
                    "category": "suspended_bar_with_nonzero_volume",
                    "reasons": ["suspended_flag_conflicts_with_positive_volume"],
                    "preserve_raw_record": True,
                    "auto_mutate_forbidden": True,
                    "action": "quarantine_error",
                }
            return {
                "symbol": bar.symbol,
                "trade_date": bar.trade_date,
                "classification": "market_anomaly",
                "category": "trading_suspension",
                "reasons": ["full_day_trading_suspension"],
                "preserve_raw_record": True,
                "auto_mutate_forbidden": True,
                "action": "annotate_and_preserve",
            }

        # 3. Price move vs exchange board limit rules
        if bar.prev_close is not None:
            if bar.prev_close <= 0 or not math.isfinite(bar.prev_close):
                return {
                    "symbol": bar.symbol,
                    "trade_date": bar.trade_date,
                    "classification": "data_error",
                    "category": "invalid_prev_close",
                    "reasons": ["non_positive_prev_close"],
                    "preserve_raw_record": True,
                    "auto_mutate_forbidden": True,
                    "action": "quarantine_error",
                }
            pct_change = (bar.close - bar.prev_close) / bar.prev_close
            abs_change = abs(pct_change)
            limit = _BOARD_LIMIT_PCT.get(bar.board)

            if limit is not None and not bar.is_ipo_uncapped:
                # Allow 0.5% tick-rounding tolerance (especially on low-priced stocks).
                if abs_change > limit + 0.005:
                    return {
                        "symbol": bar.symbol,
                        "trade_date": bar.trade_date,
                        "classification": "data_error",
                        "category": "exceeds_exchange_price_limit",
                        "reasons": [
                            f"pct_change_{pct_change:.4f}_exceeds_{bar.board}_limit_{limit:.2f}"
                        ],
                        "preserve_raw_record": True,
                        "auto_mutate_forbidden": True,
                        "action": "quarantine_error",
                    }
                if abs_change >= limit - 0.005:
                    direction = "limit_up" if pct_change > 0 else "limit_down"
                    anomalies.append(f"{bar.board.lower()}_{direction}_{int(limit * 100)}pct")
            else:
                if abs_change >= 0.20:
                    anomalies.append("uncapped_extreme_market_move")

        # 4. Statistical volume surge -> market_anomaly (never auto-smoothed!)
        if bar.avg_volume_20d is not None and bar.avg_volume_20d > 0:
            ratio = bar.volume / bar.avg_volume_20d
            if ratio >= 10.0:
                anomalies.append(f"extreme_volume_surge_{ratio:.1f}x")

        if anomalies:
            return {
                "symbol": bar.symbol,
                "trade_date": bar.trade_date,
                "classification": "market_anomaly",
                "category": anomalies[0],
                "reasons": anomalies,
                "preserve_raw_record": True,
                "auto_mutate_forbidden": True,
                "action": "annotate_and_preserve",
            }

        return {
            "symbol": bar.symbol,
            "trade_date": bar.trade_date,
            "classification": "normal",
            "category": "clean_bar",
            "reasons": [],
            "preserve_raw_record": True,
            "auto_mutate_forbidden": True,
            "action": "accept",
        }


# ===========================================================================
# 3. Full-Universe Gap Reconciliation & Tiered Auto-Repair Engine (R18 Q5-Q6)
# ===========================================================================


@dataclass(frozen=True)
class UniverseMember:
    symbol: str
    list_date: str | None = None
    delist_date: str | None = None
    suspended_dates: tuple[str, ...] = ()
    authorized: bool = True


@dataclass(frozen=True)
class GapItem:
    symbol: str
    trade_date: str
    market: MarketCode
    gap_class: Literal[
        "catalog_index_drift",
        "ingestion_gap",
        "entitlement_gap",
        "quality_quarantine",
    ]
    repair_tier: Literal[
        "tier1_idempotent_retry",
        "tier2_fallback_source",
        "tier3_manual_escalation",
    ]
    recommended_action: str
    resolved: bool = False
    resolved_by_tier: str | None = None
    resolved_source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class GapReconciliationEngine:
    """Detects & reconciles full-universe gaps with tiered auto-repair (NEVER invents synthetic prices)."""

    def __init__(self, calendar: TradingCalendarVerifier | None = None) -> None:
        self._calendar = calendar or TradingCalendarVerifier()

    def reconcile(
        self,
        *,
        market: MarketCode,
        start_date: date,
        end_date: date,
        universe: Sequence[UniverseMember],
        catalog_present: Sequence[tuple[str, str]],
        raw_partition_present: Sequence[tuple[str, str]] = (),
        quarantined_records: Sequence[tuple[str, str]] = (),
        include_suspended_rows: bool = False,
        primary_source: str = "baostock",
        fallback_sources: Sequence[str] = ("akshare", "tushare"),
        locked_source_backtest: bool = False,
        extra_holidays: Sequence[str] = (),
        typhoon_closures: Sequence[str] = (),
        tier1_fetcher: Callable[[str, str], dict[str, Any] | None] | None = None,
        tier2_fetcher: Callable[[str, str, str], dict[str, Any] | None] | None = None,
    ) -> dict[str, Any]:
        """Reconcile theoretical vs authorized vs actual records and build/execute tiered repair plan."""
        expected_dates = self._calendar.expected_trading_dates(
            market,
            start_date,
            end_date,
            extra_holidays=extra_holidays,
            typhoon_closures=typhoon_closures,
        )
        catalog_set = {(str(sym), str(dt)) for sym, dt in catalog_present}
        raw_set = {(str(sym), str(dt)) for sym, dt in raw_partition_present}
        quarantine_set = {(str(sym), str(dt)) for sym, dt in quarantined_records}

        theoretical_total = 0
        authorized_total = 0
        actual_effective_total = 0
        excluded_non_gaps = 0
        gaps: list[GapItem] = []

        for member in universe:
            suspended_set = set(member.suspended_dates)
            for td in expected_dates:
                if member.list_date and td < member.list_date:
                    excluded_non_gaps += 1
                    continue
                if member.delist_date and td > member.delist_date:
                    excluded_non_gaps += 1
                    continue
                if td in suspended_set and not include_suspended_rows:
                    excluded_non_gaps += 1
                    continue

                theoretical_total += 1
                if not member.authorized:
                    gaps.append(
                        GapItem(
                            symbol=member.symbol,
                            trade_date=td,
                            market=market,
                            gap_class="entitlement_gap",
                            repair_tier="tier3_manual_escalation",
                            recommended_action="账号授权未覆盖该标的，禁止越权补采，请人工核对权限。",
                        )
                    )
                    continue

                authorized_total += 1
                key = (member.symbol, td)

                if key in quarantine_set:
                    gaps.append(
                        GapItem(
                            symbol=member.symbol,
                            trade_date=td,
                            market=market,
                            gap_class="quality_quarantine",
                            repair_tier="tier3_manual_escalation",
                            recommended_action="记录因质量异常隔离，须核验独立权威证据后再恢复。",
                        )
                    )
                    continue

                if key in catalog_set:
                    actual_effective_total += 1
                    continue

                # R18 BSE 4-day gap check: raw partition already has record, only catalog missed!
                if key in raw_set:
                    resolved = False
                    resolved_tier: str | None = None
                    resolved_src: str | None = None
                    if tier1_fetcher is not None:
                        # Re-index from existing raw partition without upstream re-download.
                        catalog_set.add(key)
                        actual_effective_total += 1
                        resolved = True
                        resolved_tier = "tier1_idempotent_retry"
                        resolved_src = "local_raw_reindex"
                    gaps.append(
                        GapItem(
                            symbol=member.symbol,
                            trade_date=td,
                            market=market,
                            gap_class="catalog_index_drift",
                            repair_tier="tier1_idempotent_retry",
                            recommended_action="原始分区已存在记录，执行目录重索引，避免重复下载。",
                            resolved=resolved,
                            resolved_by_tier=resolved_tier,
                            resolved_source=resolved_src,
                        )
                    )
                    continue

                # Genuine authorized ingestion gap -> Tier 1 retry -> Tier 2 fallback -> Tier 3 escalate
                resolved = False
                resolved_tier = None
                resolved_src = None
                assigned_tier: Literal[
                    "tier1_idempotent_retry",
                    "tier2_fallback_source",
                    "tier3_manual_escalation",
                ] = "tier1_idempotent_retry"
                action_text = f"Tier 1: 对主源 {primary_source} 发起幂等补采。"

                if tier1_fetcher is not None:
                    row = tier1_fetcher(member.symbol, td)
                    if row is not None and row.get("synthetic") is not True:
                        catalog_set.add(key)
                        actual_effective_total += 1
                        resolved = True
                        resolved_tier = "tier1_idempotent_retry"
                        resolved_src = primary_source
                        action_text = f"Tier 1 幂等重试主源 {primary_source} 补齐成功。"
                    elif (
                        not locked_source_backtest
                        and fallback_sources
                        and tier2_fetcher is not None
                    ):
                        assigned_tier = "tier2_fallback_source"
                        for fb in fallback_sources:
                            fb_row = tier2_fetcher(fb, member.symbol, td)
                            if fb_row is not None and fb_row.get("synthetic") is not True:
                                catalog_set.add(key)
                                actual_effective_total += 1
                                resolved = True
                                resolved_tier = "tier2_fallback_source"
                                resolved_src = fb
                                action_text = f"Tier 2 切换至已验证备源 {fb} 补齐成功。"
                                break
                        if not resolved:
                            assigned_tier = "tier3_manual_escalation"
                            action_text = "Tier 1 主源与 Tier 2 备源均无法补齐，升级至人工处理队列（严禁伪造合成价格）。"
                    else:
                        assigned_tier = "tier3_manual_escalation"
                        action_text = (
                            "锁定来源回测禁止自动换源，升级人工核查。"
                            if locked_source_backtest
                            else "Tier 1 补采失败且无可用备源，升级人工处理队列（严禁伪造合成价格）。"
                        )
                elif locked_source_backtest:
                    action_text = f"Tier 1 仅对锁定主源 {primary_source} 幂等重试；失败则直转 Tier 3 人工升级，禁止换源。"

                gaps.append(
                    GapItem(
                        symbol=member.symbol,
                        trade_date=td,
                        market=market,
                        gap_class="ingestion_gap",
                        repair_tier=assigned_tier,
                        recommended_action=action_text,
                        resolved=resolved,
                        resolved_by_tier=resolved_tier,
                        resolved_source=resolved_src,
                    )
                )

        unresolved = [g for g in gaps if not g.resolved]
        resolved_items = [g for g in gaps if g.resolved]
        tier_counts = {
            "tier1_idempotent_retry": sum(
                1 for g in gaps if g.repair_tier == "tier1_idempotent_retry"
            ),
            "tier2_fallback_source": sum(
                1 for g in gaps if g.repair_tier == "tier2_fallback_source"
            ),
            "tier3_manual_escalation": sum(
                1 for g in gaps if g.repair_tier == "tier3_manual_escalation"
            ),
        }
        coverage_ratio = (
            round(actual_effective_total / authorized_total, 6) if authorized_total > 0 else 1.0
        )

        log.info(
            "universe_gap_reconciled",
            market=market,
            authorized_total=authorized_total,
            actual_effective_total=actual_effective_total,
            detected_gaps=len(gaps),
            resolved_gaps=len(resolved_items),
            unresolved_gaps=len(unresolved),
        )
        return {
            "market": market,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "expected_trading_days": expected_dates,
            "theoretical_universe_records": theoretical_total,
            "authorized_universe_records": authorized_total,
            "actual_effective_records": actual_effective_total,
            "excluded_non_gaps": excluded_non_gaps,
            "authorized_coverage_ratio": coverage_ratio,
            "detected_gap_count": len(gaps),
            "resolved_gap_count": len(resolved_items),
            "unresolved_gap_count": len(unresolved),
            "synthetic_price_generation_forbidden": True,
            "synthetic_rows_inserted": 0,
            "tiered_repair_plan": {
                "order": [
                    "tier1_idempotent_retry",
                    "tier2_fallback_source",
                    "tier3_manual_escalation",
                ],
                "counts": tier_counts,
                "primary_source": primary_source,
                "fallback_sources": [] if locked_source_backtest else list(fallback_sources),
                "locked_source_backtest": locked_source_backtest,
            },
            "gaps": [g.to_dict() for g in gaps],
        }
