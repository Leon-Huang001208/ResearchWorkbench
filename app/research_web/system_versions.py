"""Read-only schedule lock checks against one proposed catalog snapshot."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from core.observability import get_logger

from .automation.models import DIGEST_PATTERN, IDENTIFIER_PATTERN
from .multiuser.accounts import Account

log = get_logger(__name__)


@dataclass(frozen=True)
class VersionSource:
    tenant_id: str
    workspace_id: str
    schedules: list[dict]
    permits: Callable[[str, str, str, str], bool]
    # Exact candidate lookup. Missing evidence is distinct from confirmed removal.
    lookup: Callable[[str, str, int], dict | None]


def _positive(value):
    return type(value) is int and value > 0


def _digest(value):
    return isinstance(value, str) and re.fullmatch(DIGEST_PATTERN, value) is not None


def _compare(target, lookup):
    version = target.get("version")
    digest = target.get("sha256")
    if not _positive(version) or not _digest(digest):
        return "unknown"
    kind, key = target["kind"], target["id"]
    candidate = lookup(kind, key, version)
    if (
        not isinstance(candidate, dict)
        or candidate.get("kind") != kind
        or candidate.get("id") != key
        or not _positive(candidate.get("version"))
        or candidate["version"] != version
    ):
        return "unknown"
    observed = candidate.get("sha256")
    if candidate.get("removed") is True and observed is None:
        return "removed"
    if candidate.get("removed", False) is not False or not _digest(observed):
        return "unknown"
    return "unchanged" if digest == observed else "content_changed"


def schedule_impact(account: Account, source: VersionSource) -> dict:
    if (
        not isinstance(account, Account)
        or account.enabled is not True
        or account.role != "admin"
        or not account.id.strip()
        or account.id != source.tenant_id
        or source.workspace_id != "research"
        or source.permits(account.id, "workspace", source.workspace_id, "read") is not True
    ):
        log.warning("system_version_scope_denied")
        raise PermissionError("scope_denied")
    items = []
    seen = set()
    for row in source.schedules:
        key = row.get("id")
        if row.get("workspace_id") != source.workspace_id:
            raise PermissionError("workspace_mismatch")
        if not isinstance(key, str) or not re.fullmatch(IDENTIFIER_PATTERN, key) or key in seen:
            raise ValueError("invalid_schedule_snapshot")
        seen.add(key)
        if source.permits(account.id, "automation", key, "read") is not True:
            continue
        target = row.get("target")
        if not isinstance(target, dict):
            raise TypeError("invalid_schedule_target")
        kind, ref = target.get("kind"), target.get("id")
        if kind == "research_task":
            continue  # Embedded definitions have no catalog lookup.
        if (
            kind not in ("report_workflow", "skill", "workflow", "dossier_scan")
            or not isinstance(ref, str)
            or not re.fullmatch(IDENTIFIER_PATTERN, ref)
        ):
            raise ValueError("invalid_catalog_target")
        if source.permits(account.id, kind, ref, "read") is not True:
            continue
        result = _compare(target, source.lookup)
        items.append(
            {
                "automation_id": key,
                "kind": kind,
                "locked_version": (
                    target.get("version") if _positive(target.get("version")) else None
                ),
                "enabled": row.get("enabled") if isinstance(row.get("enabled"), bool) else None,
                "lock": result,
            }
        )
    return {"read_only": True, "scope": "visible_catalog_schedules", "items": items}
