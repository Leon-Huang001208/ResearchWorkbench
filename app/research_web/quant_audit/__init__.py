"""Independent-context R1-R10 quantitative compliance audit and single-release OOS gate."""

from .gate import (
    AUDIT_RULES,
    OosAlreadyReleasedError,
    OosReleaseGate,
    StrategyAuditReport,
    StrategySpec,
    audit_strategy_spec,
    audit_strategy_with_unified_lake,
    verify_pit_source_against_unified_lake,
)

__all__ = [
    "AUDIT_RULES",
    "OosAlreadyReleasedError",
    "OosReleaseGate",
    "StrategyAuditReport",
    "StrategySpec",
    "audit_strategy_spec",
    "audit_strategy_with_unified_lake",
    "verify_pit_source_against_unified_lake",
]
