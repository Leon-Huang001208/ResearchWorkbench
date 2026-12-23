"""Read-only assessment of an authorized backup and its independent drill."""

import re
from dataclasses import dataclass

from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class Target:
    tenant_id: str
    workspace: str
    level: str
    subject: str
    version: str


@dataclass(frozen=True)
class Drill:
    target: Target
    backup_id: str
    started: int
    finished: int
    isolated: bool
    restored: bool
    integrity: bool | None = None
    consistent: bool | None = None
    originals: bool | None = None
    reconciled: bool | None = None


@dataclass(frozen=True)
class RecoverySource:
    target: Target
    backup_succeeded: bool | None = None
    backup_id: str | None = None
    captured: int | None = None
    drill: Drill | None = None
    rpo_seconds: int | None = None
    rto_seconds: int | None = None
    authorized_again: bool | None = None
    scheduler_owners: tuple[str, ...] | None = None
    intended_device: str | None = None
    previous_fenced: bool | None = None
    receipt: dict | None = None
    expected_owner: str | None = None


def _seconds(value):
    return type(value) is int and 0 <= value < 2**63


def _state(value):
    return "passed" if value is True else "failed" if value is False else "unknown"


def _objective(actual, goal):
    return _state(actual <= goal) if _seconds(actual) and _seconds(goal) else "unknown"


def _coverage(source):
    row = source.receipt
    if row is None:
        return "unknown"
    if (
        source.target.level != "module"
        or not isinstance(row, dict)
        or not isinstance(source.backup_id, str)
        or not re.fullmatch("[0-9a-f]{64}", source.backup_id)
        or row.get("sha256") != source.backup_id
    ):
        raise ValueError("invalid_backup_receipt")
    if (
        source.target.subject == "dossiers"
        and row.get("format") == "sqlite-metadata-v1"
        and row.get("evidence_copied") is False
    ):
        return "metadata_only"
    if (
        source.target.subject == "event_timeline"
        and row.get("schema") == "event-backup-v1"
        and row.get("status") == "initialized"
    ):
        if (
            not isinstance(source.expected_owner, str)
            or not source.expected_owner.strip()
            or row.get("owner_binding") != source.expected_owner
        ):
            raise PermissionError("owner_mismatch")
        return "event_manifest"
    raise ValueError("unsupported_backup_receipt")


def _scheduler(source):
    owners = source.scheduler_owners
    if owners is None:
        return "unknown"
    if not isinstance(owners, tuple) or any(
        not isinstance(k, str) or not k.strip() for k in owners
    ):
        return "unknown"
    if len(owners) > 1:
        return "multiple_owners"
    if not owners:
        return "inactive"
    if not source.intended_device:
        return "unknown"
    if owners[0] != source.intended_device:
        return "wrong_device"
    if source.previous_fenced is False:
        return "previous_unfenced"
    return "exclusive" if source.previous_fenced is True else "unknown"


def assess_recovery(user_id: str, source: RecoverySource, *, now: int) -> dict:
    target = source.target
    drill = source.drill
    if (
        not user_id.strip()
        or target.tenant_id != user_id
        or (
            drill
            and (drill.target.tenant_id != user_id or drill.target.workspace != target.workspace)
        )
    ):
        log.warning("system_recovery_scope_denied")
        raise PermissionError("scope_denied")
    if (
        target.level not in ("object", "project", "module", "workspace", "system")
        or not all(value.strip() for value in (target.workspace, target.subject, target.version))
        or not _seconds(now)
    ):
        raise ValueError("invalid_recovery_target")
    coverage = _coverage(source)
    captured = source.captured
    age = None
    if (
        source.backup_succeeded is True
        and source.backup_id
        and source.backup_id.strip()
        and _seconds(captured)
        and captured <= now
    ):
        age = now - captured
    matched = bool(
        drill
        and age is not None
        and drill.target == target
        and drill.backup_id == source.backup_id
        and drill.isolated is True
        and _seconds(drill.started)
        and _seconds(drill.finished)
        and captured <= drill.started <= drill.finished <= now
    )
    verified = drill if matched else None
    elapsed = (
        verified.finished - verified.started if verified and verified.restored is True else None
    )
    checks = {
        name: _state(getattr(verified, name, None))
        for name in ("integrity", "consistent", "restored", "originals", "reconciled")
    }
    scheduler = _scheduler(source)
    reauth_state = _state(source.authorized_again)
    rpo = _objective(age, source.rpo_seconds)
    rto = _objective(elapsed, source.rto_seconds)
    required = (
        source.receipt.get("qualification_reconciliation_required")
        if coverage == "event_manifest"
        else None
    )
    return {
        "read_only": True,
        "level": target.level,
        "backup": _state(source.backup_succeeded),
        "coverage": coverage,
        "backup_age_seconds": age,
        "drill_age_seconds": now - verified.finished if verified else None,
        "drill_seconds": elapsed,
        "checks": checks,
        "rpo": rpo,
        "reconciliation_required_at_backup": required if isinstance(required, bool) else None,
        "drill_rto": rto,
        "authorization": reauth_state,
        "scheduler": scheduler,
        "needs_review": not (
            all(v == "passed" for v in checks.values())
            and scheduler == "exclusive"
            and reauth_state == "passed"
            and rpo == "passed"
            and rto == "passed"
        ),
    }
