"""Data models, redaction helpers, and domain errors for DataHub Tool-Contract RSI."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

OUTCOMES: tuple[str, ...] = (
    "ok",
    "normalized_ok",
    "contract_violation",
    "runtime_error",
    "empty_result",
)

FRICTION_OUTCOMES: frozenset[str] = frozenset(
    {"contract_violation", "runtime_error", "empty_result"}
)

PROPOSAL_KINDS: tuple[str, ...] = (
    "alias_mapping",
    "drop_unknown_field",
    "instruction_note",
    "fallback_guidance",
    "source_route_hint",
)

RISK_LEVELS: tuple[str, ...] = ("low", "medium", "high")

PROPOSAL_STATUSES: tuple[str, ...] = (
    "pending",
    "verified",
    "active",
    "rejected",
    "rolled_back",
)

AUDIT_ACTIONS: tuple[str, ...] = (
    "created",
    "verified",
    "auto_activated",
    "approved",
    "rejected",
    "rolled_back",
)

MAX_SAMPLE_ARG_KEYS = 12
MAX_SAMPLE_ARG_VALUE_LEN = 120

_SECRET_KV_RE = re.compile(
    r"""(?i)\b(api[_-]?key|apikey|access[_-]?key|secret[_-]?key|client[_-]?secret|"""
    r"""token|secret|password|passwd|cookie|authorization|private[_-]?key)["']?\s*[:=]\s*["']?[^\s,"'}\]\\]+"""
)
_SECRET_TOKEN_RE = re.compile(
    r"(?i)(?:bearer\s+[A-Za-z0-9._\-+/=]{8,}|"
    r"\bsk-[A-Za-z0-9_\-]{12,}\b|"
    r"\bgh[pousr]_[A-Za-z0-9]{16,}\b|"
    r"\bAKIA[0-9A-Z]{16}\b)"
)
_SECRET_KEY_NAME_RE = re.compile(
    r"(?i)(api[_-]?key|apikey|access[_-]?key|secret|token|password|passwd|"
    r"cookie|authorization|credential|private[_-]?key)"
)


def now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 Z format."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def contains_secret(text: str) -> bool:
    """Return True when ``text`` appears to contain credential or secret material."""
    if not text:
        return False
    return bool(_SECRET_KV_RE.search(text) or _SECRET_TOKEN_RE.search(text))


def redact_text(text: str, *, max_len: int | None = None) -> str:
    """Redact secret patterns from ``text`` and optionally clamp its length."""
    cleaned = _SECRET_KV_RE.sub(r"\1=[REDACTED]", text)
    cleaned = _SECRET_TOKEN_RE.sub("[REDACTED]", cleaned)
    if max_len is not None and len(cleaned) > max_len:
        if max_len <= 3:
            return cleaned[:max_len]
        return cleaned[: max_len - 3] + "..."
    return cleaned


def _sanitize_value(value: Any, *, max_val_len: int, depth: int = 0) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return redact_text(value, max_len=max_val_len)
    if isinstance(value, dict):
        if depth >= 3:
            return "[REDACTED]" if contains_secret(str(value)) else "[nested]"
        nested: dict[str, Any] = {}
        for k, v in value.items():
            if len(nested) >= MAX_SAMPLE_ARG_KEYS:
                break
            k_str = str(k).strip()[:64]
            if not k_str:
                continue
            if _SECRET_KEY_NAME_RE.search(k_str):
                nested[k_str] = "[REDACTED]"
            else:
                nested[k_str] = _sanitize_value(v, max_val_len=max_val_len, depth=depth + 1)
        return nested
    if isinstance(value, (list, tuple)):
        items: list[Any] = []
        budget = max_val_len
        for raw_item in value[:10]:
            if isinstance(raw_item, (bool, int, float)) or raw_item is None:
                item: Any = raw_item
                cost = len(str(raw_item)) + 2
            elif isinstance(raw_item, str):
                item = redact_text(raw_item, max_len=min(max_val_len, max(16, budget)))
                cost = len(item) + 4
            elif isinstance(raw_item, (dict, list, tuple)):
                item = _sanitize_value(
                    raw_item, max_val_len=min(max_val_len, max(16, budget)), depth=depth + 1
                )
                cost = len(str(item)) + 4
            else:
                item = redact_text(str(raw_item), max_len=min(max_val_len, max(16, budget)))
                cost = len(item) + 4
            if items and cost > budget:
                break
            items.append(item)
            budget = max(0, budget - cost)
        return items
    return redact_text(str(value), max_len=max_val_len)


def sanitize_sample_args(
    raw: dict[str, Any] | None,
    *,
    max_keys: int = MAX_SAMPLE_ARG_KEYS,
    max_val_len: int = MAX_SAMPLE_ARG_VALUE_LEN,
) -> dict[str, Any]:
    """Return a secret-redacted, size-bounded copy of tool arguments safe for storage & replay."""
    if not isinstance(raw, dict):
        return {}
    sanitized: dict[str, Any] = {}
    for key, val in raw.items():
        if len(sanitized) >= max_keys:
            break
        key_str = str(key).strip()
        if not key_str or key_str == "request_id":
            continue
        if len(key_str) > 64:
            key_str = key_str[:64]
        if _SECRET_KEY_NAME_RE.search(key_str):
            sanitized[key_str] = "[REDACTED]"
        else:
            sanitized[key_str] = _sanitize_value(val, max_val_len=max_val_len)
    return sanitized


class RsiError(Exception):
    """Structured domain error for DataHub RSI operations."""

    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ToolFrictionEvent:
    """Single recorded DataHub tool invocation telemetry event."""

    event_id: str
    recorded_at: str
    tool_name: str
    outcome: str
    error_code: str = ""
    missing_fields: tuple[str, ...] = ()
    unknown_fields: tuple[str, ...] = ()
    invalid_fields: tuple[str, ...] = ()
    adjustments: tuple[str, ...] = ()
    arg_keys: tuple[str, ...] = ()
    sample_args: dict[str, Any] = field(default_factory=dict)
    provider: str = ""
    market_hint: str = ""
    client_hint: str = ""
    latency_ms: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "sample_args", sanitize_sample_args(self.sample_args))
        object.__setattr__(self, "error_code", redact_text(str(self.error_code or ""), max_len=120))
        object.__setattr__(self, "latency_ms", max(0, int(self.latency_ms)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "recorded_at": self.recorded_at,
            "tool_name": self.tool_name,
            "outcome": self.outcome,
            "error_code": self.error_code,
            "missing_fields": list(self.missing_fields),
            "unknown_fields": list(self.unknown_fields),
            "invalid_fields": list(self.invalid_fields),
            "adjustments": list(self.adjustments),
            "arg_keys": list(self.arg_keys),
            "sample_args": dict(self.sample_args),
            "provider": self.provider,
            "market_hint": self.market_hint,
            "client_hint": self.client_hint,
            "latency_ms": self.latency_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolFrictionEvent:
        return cls(
            event_id=str(data.get("event_id") or ""),
            recorded_at=str(data.get("recorded_at") or ""),
            tool_name=str(data.get("tool_name") or ""),
            outcome=str(data.get("outcome") or "runtime_error"),
            error_code=str(data.get("error_code") or ""),
            missing_fields=tuple(str(x) for x in (data.get("missing_fields") or ())),
            unknown_fields=tuple(str(x) for x in (data.get("unknown_fields") or ())),
            invalid_fields=tuple(str(x) for x in (data.get("invalid_fields") or ())),
            adjustments=tuple(str(x) for x in (data.get("adjustments") or ())),
            arg_keys=tuple(str(x) for x in (data.get("arg_keys") or ())),
            sample_args=dict(data.get("sample_args") or {}),
            provider=str(data.get("provider") or ""),
            market_hint=str(data.get("market_hint") or ""),
            client_hint=str(data.get("client_hint") or ""),
            latency_ms=int(data.get("latency_ms") or 0),
        )


@dataclass(frozen=True)
class RsiVerificationReport:
    """Sandbox verification result for an RSI contract proposal."""

    passed: bool
    checked_at: str
    checks: tuple[dict[str, Any], ...]
    replayed_samples: int
    passed_samples: int
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "checked_at": self.checked_at,
            "checks": [dict(c) for c in self.checks],
            "replayed_samples": self.replayed_samples,
            "passed_samples": self.passed_samples,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class RsiProposal:
    """Candidate or active contract self-improvement proposal."""

    proposal_id: str
    fingerprint: str
    tool_name: str
    kind: str
    risk_level: str
    auto_eligible: bool
    status: str
    title: str
    summary: str
    patch: dict[str, Any]
    evidence_count: int
    sample_event_ids: tuple[str, ...]
    verification: dict[str, Any] | None
    created_at: str
    updated_at: str
    decided_by: str = ""
    decided_at: str = ""
    rationale: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "fingerprint": self.fingerprint,
            "tool_name": self.tool_name,
            "kind": self.kind,
            "risk_level": self.risk_level,
            "auto_eligible": self.auto_eligible,
            "status": self.status,
            "title": self.title,
            "summary": self.summary,
            "patch": dict(self.patch),
            "evidence_count": self.evidence_count,
            "sample_event_ids": list(self.sample_event_ids),
            "verification": dict(self.verification) if self.verification is not None else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "decided_by": self.decided_by,
            "decided_at": self.decided_at,
            "rationale": self.rationale,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RsiProposal:
        raw_ver = data.get("verification")
        return cls(
            proposal_id=str(data.get("proposal_id") or ""),
            fingerprint=str(data.get("fingerprint") or ""),
            tool_name=str(data.get("tool_name") or ""),
            kind=str(data.get("kind") or ""),
            risk_level=str(data.get("risk_level") or "high"),
            auto_eligible=bool(data.get("auto_eligible", False)),
            status=str(data.get("status") or "pending"),
            title=str(data.get("title") or ""),
            summary=str(data.get("summary") or ""),
            patch=dict(data.get("patch") or {}),
            evidence_count=int(data.get("evidence_count") or 0),
            sample_event_ids=tuple(str(x) for x in (data.get("sample_event_ids") or ())),
            verification=dict(raw_ver) if isinstance(raw_ver, dict) else None,
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            decided_by=str(data.get("decided_by") or ""),
            decided_at=str(data.get("decided_at") or ""),
            rationale=str(data.get("rationale") or ""),
        )


@dataclass(frozen=True)
class RsiOverlaySnapshot:
    """Immutable compiled snapshot of active RSI contract overlays."""

    alias_maps: dict[str, dict[str, str]]
    drop_fields: dict[str, tuple[str, ...]]
    instruction_notes: dict[str, tuple[str, ...]]
    fallback_hints: dict[tuple[str, str], str]
    active_proposal_ids: dict[str, tuple[str, ...]]
    revision: int = 0

    @classmethod
    def empty(cls) -> RsiOverlaySnapshot:
        return cls(
            alias_maps={},
            drop_fields={},
            instruction_notes={},
            fallback_hints={},
            active_proposal_ids={},
            revision=0,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "alias_maps": {k: dict(v) for k, v in self.alias_maps.items()},
            "drop_fields": {k: list(v) for k, v in self.drop_fields.items()},
            "instruction_notes": {k: list(v) for k, v in self.instruction_notes.items()},
            "fallback_hints": {
                f"{tool}:{code}": hint for (tool, code), hint in self.fallback_hints.items()
            },
            "active_proposal_ids": {k: list(v) for k, v in self.active_proposal_ids.items()},
            "revision": self.revision,
        }


__all__ = [
    "AUDIT_ACTIONS",
    "FRICTION_OUTCOMES",
    "MAX_SAMPLE_ARG_KEYS",
    "MAX_SAMPLE_ARG_VALUE_LEN",
    "OUTCOMES",
    "PROPOSAL_KINDS",
    "PROPOSAL_STATUSES",
    "RISK_LEVELS",
    "RsiError",
    "RsiOverlaySnapshot",
    "RsiProposal",
    "RsiVerificationReport",
    "ToolFrictionEvent",
    "contains_secret",
    "now_iso",
    "redact_text",
    "sanitize_sample_args",
]
