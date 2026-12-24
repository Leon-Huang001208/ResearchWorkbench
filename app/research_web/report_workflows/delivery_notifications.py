"""Project visible business events into notification groups without sending."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from .models import WorkflowError

log = get_logger(__name__)
Key = Annotated[str, Field(pattern=r"\S", max_length=512)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class _Match(_Input):
    event_id: Key
    revision: Key
    topic: Key
    urgency: Literal["routine", "urgent", "failure"]
    rule_id: Key
    task_id: Key
    status: Key
    changes: list[Key] = Field(default_factory=list)


class _Preference(_Input):
    mode: Literal["inbox", "immediate", "morning", "evening"]
    primary: Key | None = None
    fallback: Key | None = None
    interrupt_quiet: bool = False


class _Window(_Input):
    account: Key
    recipient: Key
    scope_digest: Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
    window_id: Key
    quiet: bool
    # Only channels authorized for every match in this exact scope.
    channels: dict[Key, Literal["available", "failed_before_send", "unknown"]]
    preferences: dict[Key, dict[Literal["routine", "urgent", "failure"], _Preference]]
    matches: list[_Match]


def _route(window, match):
    pref = window.preferences.get(match.topic, {}).get(match.urgency)
    if not pref or pref.mode == "inbox":
        return "inbox", None, None
    if (
        window.quiet
        and pref.mode == "immediate"
        and not (pref.interrupt_quiet and match.urgency in ("urgent", "failure"))
    ):
        return "deferred", None, None
    state = window.channels.get(pref.primary)
    if state == "available":
        return pref.mode, pref.primary, None
    if state == "failed_before_send":
        state = window.channels.get(pref.fallback)
        if state == "available":
            return pref.mode, pref.fallback, "primary_failed"
    return "inbox", None, "verify" if state == "unknown" else "channel_unavailable"


def notification_groups(batch: dict) -> list[dict]:
    """One pre-authorized account, recipient, scope and time window per call."""
    try:
        window = _Window.model_validate(batch)
    except ValidationError:
        log.warning("delivery_notification_invalid")
        raise WorkflowError("通知范围或偏好无法确认", "notification_invalid", 409) from None
    groups = {}
    for match in window.matches:
        mode, channel, issue = _route(window, match)
        key = (match.event_id, match.revision, mode, channel)
        group = groups.setdefault(
            key,
            {
                "account": window.account,
                "recipient": window.recipient,
                "scope_digest": window.scope_digest,
                "window_id": window.window_id,
                "event_id": match.event_id,
                "revision": match.revision,
                "mode": mode,
                "channel": channel,
                "matches": [],
            },
        )
        group["matches"].append({**match.model_dump(), "issue": issue})
    return list(groups.values())
