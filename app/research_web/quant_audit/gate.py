"""R1-R10 compliance audit gate and single-release OOS guard (inspired by auto-quant)."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any


class _StdlibStructLogger:
    """Minimal fallback logger when quant_audit runs inside the standalone offline lake venv."""

    def __init__(self, name: str) -> None:
        self._logger = logging.getLogger(name)

    def info(self, event: str, **kwargs: Any) -> None:
        self._logger.info("%s %s", event, kwargs)

    def warning(self, event: str, **kwargs: Any) -> None:
        self._logger.warning("%s %s", event, kwargs)


try:
    from core.observability import get_logger

    log: Any = get_logger(__name__)
except ImportError:
    log = _StdlibStructLogger(__name__)

AUDIT_RULES: tuple[str, ...] = (
    "R1_IS_OOS_SPLIT",
    "R2_NO_LOOKAHEAD_FEATURES",
    "R3_SURVIVORSHIP_BIAS_HANDLED",
    "R4_TRANSACTION_COSTS_POSITIVE",
    "R5_LIMIT_AND_SUSPENSION_FILTERED",
    "R6_TURNOVER_BOUNDED",
    "R7_BENCHMARK_DECLARED",
    "R8_PARAMETER_SEARCH_BOUNDED",
    "R9_PIT_DATA_VERIFIED",
    "R10_INDEPENDENT_AUDIT_CONTEXT",
)


class OosAlreadyReleasedError(RuntimeError):
    """Raised when an agent attempts to re-read or repeatedly tune against OOS results."""


@dataclass(frozen=True)
class StrategySpec:
    strategy_id: str
    is_start: str
    is_end: str
    oos_start: str
    oos_end: str
    author_context_id: str
    auditor_context_id: str
    uses_lookahead_features: bool = False
    includes_delisted_universe: bool = True
    commission_bps: float = 3.0
    slippage_bps: float = 5.0
    filters_limit_and_suspension: bool = True
    annual_turnover: float = 4.0
    max_allowed_turnover: float = 12.0
    benchmark: str = "000300.SH"
    parameter_trials: int = 10
    max_parameter_trials: int = 50
    pit_verified: bool = True


@dataclass(frozen=True)
class StrategyAuditReport:
    strategy_id: str
    passed: bool
    passed_rules: list[str] = field(default_factory=list)
    failed_rules: dict[str, str] = field(default_factory=dict)


def audit_strategy_spec(spec: StrategySpec) -> StrategyAuditReport:
    """Evaluate R1-R10 anti-overfitting and data-integrity gates in an independent context."""
    failed: dict[str, str] = {}

    try:
        is_start_d = date.fromisoformat(spec.is_start)
        is_end_d = date.fromisoformat(spec.is_end)
        oos_start_d = date.fromisoformat(spec.oos_start)
        oos_end_d = date.fromisoformat(spec.oos_end)
        if not (is_start_d < is_end_d < oos_start_d < oos_end_d):
            failed["R1_IS_OOS_SPLIT"] = "IS/OOS 时间窗口存在重叠或逆序"
    except ValueError:
        failed["R1_IS_OOS_SPLIT"] = "IS/OOS 日期格式非法"

    if spec.uses_lookahead_features:
        failed["R2_NO_LOOKAHEAD_FEATURES"] = "策略声明包含未来函数或未滞后披露特征"
    if not spec.includes_delisted_universe:
        failed["R3_SURVIVORSHIP_BIAS_HANDLED"] = "未包含退市/ST 股票池处理，存在生存者偏差"
    if spec.commission_bps <= 0 or spec.slippage_bps <= 0:
        failed["R4_TRANSACTION_COSTS_POSITIVE"] = "手续费与滑点必须严格大于 0"
    if not spec.filters_limit_and_suspension:
        failed["R5_LIMIT_AND_SUSPENSION_FILTERED"] = "未过滤涨跌停与停牌不可成交样本"
    if spec.annual_turnover <= 0 or spec.annual_turnover > spec.max_allowed_turnover:
        failed["R6_TURNOVER_BOUNDED"] = "年化换手率超出允许容量上限"
    if not spec.benchmark.strip():
        failed["R7_BENCHMARK_DECLARED"] = "缺少明确基准指数声明"
    if spec.parameter_trials < 1 or spec.parameter_trials > spec.max_parameter_trials:
        failed["R8_PARAMETER_SEARCH_BOUNDED"] = "参数搜索次数超限，存在数据窥探风险"
    if not spec.pit_verified:
        failed["R9_PIT_DATA_VERIFIED"] = "数据源未通过 PIT 历史时点认证，拒绝回测放行"
    if (
        not spec.auditor_context_id.strip()
        or spec.auditor_context_id.strip() == spec.author_context_id.strip()
    ):
        failed["R10_INDEPENDENT_AUDIT_CONTEXT"] = "审计上下文必须与策略生成上下文严格隔离"

    passed_rules = [rule for rule in AUDIT_RULES if rule not in failed]
    passed = not failed
    log.info(
        "quant_audit_evaluated",
        strategy_id=spec.strategy_id,
        passed=passed,
        failed_count=len(failed),
    )
    return StrategyAuditReport(
        strategy_id=spec.strategy_id,
        passed=passed,
        passed_rules=passed_rules,
        failed_rules=failed,
    )


class OosReleaseGate:
    """Persistently enforce single-release OOS evaluation only after R1-R10 audit passes."""

    def __init__(self, ledger_path: Path):
        self.ledger_path = ledger_path

    def _read_ledger(self) -> dict[str, Any]:
        if not self.ledger_path.is_file():
            return {}
        loaded = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else {}

    def release_oos_once(
        self,
        spec: StrategySpec,
        oos_metrics: dict[str, Any],
    ) -> dict[str, Any]:
        """Release OOS metrics exactly once if and only if R1-R10 compliance passes."""
        ledger = self._read_ledger()
        if spec.strategy_id in ledger:
            log.warning("quant_oos_release_blocked_duplicate", strategy_id=spec.strategy_id)
            raise OosAlreadyReleasedError(f"oos_already_released:{spec.strategy_id}")

        report = audit_strategy_spec(spec)
        if not report.passed:
            log.warning(
                "quant_oos_release_blocked_audit_failed",
                strategy_id=spec.strategy_id,
                failed=list(report.failed_rules),
            )
            raise PermissionError(f"quant_audit_failed:{','.join(report.failed_rules)}")

        receipt = {
            "strategy_id": spec.strategy_id,
            "released_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "auditor_context_id": spec.auditor_context_id,
            "passed_rules": report.passed_rules,
            "oos_metrics": oos_metrics,
        }
        ledger[spec.strategy_id] = receipt
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        self.ledger_path.write_text(
            json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        log.info("quant_oos_released_once", strategy_id=spec.strategy_id)
        return receipt


def verify_pit_source_against_unified_lake(
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Inspect Option-A unified lake PIT health to ground quant_audit R9 verification."""
    from ..research_skills.unified_store_adapter import UnifiedStoreAdapter

    adapter = UnifiedStoreAdapter(db_path=db_path)
    health = adapter.inspect_lake_pit_health()
    log.info(
        "quant_audit_unified_lake_checked",
        available=health.available,
        pit_verified=health.pit_verified,
        quarantine_rows=health.quarantine_rows,
    )
    return {
        "available": health.available,
        "db_path": health.db_path,
        "catalog_tables": health.catalog_tables,
        "quarantine_rows": health.quarantine_rows,
        "bars_rows": health.bars_rows,
        "pit_verified": health.pit_verified,
        "issues": health.issues,
    }


def audit_strategy_with_unified_lake(
    spec: StrategySpec,
    *,
    db_path: Path | None = None,
) -> StrategyAuditReport:
    """Evaluate R1-R10 while binding R9_PIT_DATA_VERIFIED directly to Option-A unified lake health."""
    lake_check = verify_pit_source_against_unified_lake(db_path=db_path)
    effective_pit = bool(spec.pit_verified and lake_check["pit_verified"])
    bound_spec = StrategySpec(
        strategy_id=spec.strategy_id,
        is_start=spec.is_start,
        is_end=spec.is_end,
        oos_start=spec.oos_start,
        oos_end=spec.oos_end,
        author_context_id=spec.author_context_id,
        auditor_context_id=spec.auditor_context_id,
        uses_lookahead_features=spec.uses_lookahead_features,
        includes_delisted_universe=spec.includes_delisted_universe,
        commission_bps=spec.commission_bps,
        slippage_bps=spec.slippage_bps,
        filters_limit_and_suspension=spec.filters_limit_and_suspension,
        annual_turnover=spec.annual_turnover,
        max_allowed_turnover=spec.max_allowed_turnover,
        benchmark=spec.benchmark,
        parameter_trials=spec.parameter_trials,
        max_parameter_trials=spec.max_parameter_trials,
        pit_verified=effective_pit,
    )
    return audit_strategy_spec(bound_spec)
