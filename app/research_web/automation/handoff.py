"""Host-only team transfer gates. Credentials and approval rules stay with their owners."""

from __future__ import annotations

from dataclasses import dataclass

from core.observability import get_logger

from ..market_store import MarketStoreCancelled
from .models import AutomationError

log = get_logger(__name__)


@dataclass(frozen=True)
class Step:
    plan_id: str
    version: int
    run_id: str
    action: str
    channel_id: str | None
    revision: str | None
    attempt_id: str | None


@dataclass(frozen=True)
class Grant:
    step: Step
    actor: str
    identity: str
    authorized: bool
    independent: bool
    approval: str | None = None


@dataclass(frozen=True)
class Confirmation:
    step: Step
    status: str


def mark_handoff(service, plan_id: str) -> None:
    """Authenticated Host records the affected plan before changing its operator."""
    with service.definition_lock:
        plan = service._row(plan_id)
        service._require_eligible(plan)
        plan["team_handoff"] = True
        # Keep the fence in memory on storage failure. The Host must not proceed.
        service.store.save()


def affected(service, row):
    return "team_handoff" in service._row(row["automation_id"]) or "handoff_steps" in row


def decide(service, row, action, channel=None, attempt=None):
    """Resolve a fresh, action-specific Host grant. Never persist reusable authority."""
    plan = service._row(row["automation_id"])
    service._require_eligible(plan)
    revision = row.get("delivery_targets", {}).get(channel) if channel else None
    step = Step(
        plan["id"], row["definition_version"], row["id"], action, channel, revision, attempt
    )
    key = action if not channel else f"{action}:{channel}"
    steps = row.setdefault("handoff_steps", {})
    grant = None
    try:
        if service.handoff_authority is not None:
            grant = service.handoff_authority(step)
    except MarketStoreCancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - missing authority pauses this action.
        log.warning("automation_handoff_authority_unavailable", error_type=type(exc).__name__)
    reason = None
    if (
        not isinstance(grant, Grant)
        or grant.step != step
        or not isinstance(grant.actor, str)
        or not grant.actor.strip()
    ):
        reason = "identity_unknown"
    elif grant.identity != "team" or grant.independent is not True:
        reason = (
            "personal_dependency" if grant.identity in ("personal", "team") else "identity_unknown"
        )
    elif grant.authorized is not True:
        reason = "permission_required"
    elif channel and (not isinstance(revision, str) or not revision):
        reason = "target_unverified"
    elif action == "send" and (not isinstance(grant.approval, str) or not grant.approval.strip()):
        reason = "delivery_review_required"
    elif action != "lookup" and plan["definition_version"] != step.version:
        reason = "definition_changed"
    if reason:
        steps[key] = {"version": step.version, "paused": reason}
        log.info("automation_handoff_paused", action=action, reason=reason)
        return None
    steps[key] = {"version": step.version, "actor": grant.actor, "approval": grant.approval}
    return grant


def allow_research(service, row, action="research"):
    if not affected(service, row):
        return True
    grant = decide(service, row, action)
    service.store.save()
    return grant is not None


def can_guard(service):
    from .delivery import DeliveryDispatcher

    return isinstance(service.dispatcher, DeliveryDispatcher) and callable(
        getattr(service.dispatcher.transport, "deliver_guarded", None)
    )


def send_authority(service, row, channel, receipt):
    if not affected(service, row):
        return
    grant = decide(service, row, "send", channel, receipt.get("attempt_id"))
    if not grant:
        raise AutomationError("交接后需复核交付", "delivery_review_required", 409)
    if not can_guard(service):
        raise AutomationError("渠道无法在发送前复核", "delivery_review_required", 409)
    return grant.actor, grant.approval


def review_send(service, row, channel, receipt, *, starting=False, retry=False, pinned=None):
    authority = send_authority(service, row, channel, receipt)
    if retry and authority != pinned:
        raise AutomationError("补发授权已变化", "delivery_review_required", 409)
    if authority is None:
        return
    if not starting:
        if (receipt.get("actor"), receipt.get("approval")) != authority:
            raise AutomationError("交接执行人或审批已变化", "delivery_review_required", 409)
    else:
        receipt["actor"], receipt["approval"] = authority


def lookup(service, row, channel, attempt):
    if not isinstance(attempt, str) or not attempt.strip():
        return None
    grant = decide(service, row, "lookup", channel, attempt)
    if grant is None:
        return None
    evidence = service.delivery_lookup(row["id"], channel, attempt)
    if (
        isinstance(evidence, Confirmation)
        and evidence.step == grant.step
        and row["delivery_receipts"][channel].get("attempt_id") == attempt
        and decide(service, row, "lookup", channel, attempt) == grant
    ):
        row["handoff_steps"][f"lookup:{channel}"]["attempt_id"] = attempt
        return evidence.status
    return None


class Paused(Exception):
    """An internal step stopped before any submission."""


def needs_lookup(receipt):
    return receipt.get("status") in ("sending", "unknown") or (
        receipt.get("status") == "not_delivered" and receipt.get("retry_requires_action") is True
    )


def restore_paused_retry(receipt, original=None):
    """Keep lookup anchored to the actual send, never a blocked connection."""
    if receipt.get("status") != "paused" or receipt.get("unsent") is not True:
        return
    if original is None:
        # Older paused attempts had no explicit retry flag. Only a previous
        # negative receipt distinguishes a retry from an unsent initial call.
        history = receipt.get("previous_attempts", [])
        if (
            receipt.get("retry_requires_action") is False
            or not history
            or history[-1].get("status") != "not_delivered"
        ):
            return
        original = {**history[-1], "previous_attempts": history[:-1]}
    blocked = {
        key: receipt[key]
        for key in ("attempt_id", "actor", "approval", "status", "unsent")
        if key in receipt
    }
    attempts = receipt["attempts"]
    receipt.clear()
    receipt.update(original)
    receipt.setdefault("blocked_retries", []).append(blocked)
    receipt.update(
        attempts=attempts, retry_requires_action=True, failure_code="delivery_review_required"
    )
