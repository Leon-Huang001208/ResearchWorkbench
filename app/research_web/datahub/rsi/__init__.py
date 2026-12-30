"""DataHub Tool-Contract Recursive Self-Improvement (RSI) engine package."""

from __future__ import annotations

from .diagnoser import KNOWN_FIELD_SYNONYMS, diagnose_friction_events
from .models import (
    AUDIT_ACTIONS,
    FRICTION_OUTCOMES,
    OUTCOMES,
    PROPOSAL_KINDS,
    PROPOSAL_STATUSES,
    RISK_LEVELS,
    RsiError,
    RsiOverlaySnapshot,
    RsiProposal,
    RsiVerificationReport,
    ToolFrictionEvent,
    contains_secret,
    now_iso,
    redact_text,
    sanitize_sample_args,
)
from .service import DataHubRSIService
from .store import MAX_TELEMETRY_ROWS, RsiStore
from .verifier import verify_proposal

__all__ = [
    "AUDIT_ACTIONS",
    "FRICTION_OUTCOMES",
    "KNOWN_FIELD_SYNONYMS",
    "MAX_TELEMETRY_ROWS",
    "OUTCOMES",
    "PROPOSAL_KINDS",
    "PROPOSAL_STATUSES",
    "RISK_LEVELS",
    "DataHubRSIService",
    "RsiError",
    "RsiOverlaySnapshot",
    "RsiProposal",
    "RsiStore",
    "RsiVerificationReport",
    "ToolFrictionEvent",
    "contains_secret",
    "diagnose_friction_events",
    "now_iso",
    "redact_text",
    "sanitize_sample_args",
    "verify_proposal",
]
