"""Attach authorized management observations to the administrator diagnostic snapshot."""

import asyncio
import sqlite3

import httpx

from core.observability import get_logger

from .multiuser.accounts import Account, AccountError

log = get_logger(__name__)


def _summary(tasks):
    groups = {}
    seen = set()
    for task in tasks:
        key = task["run_id"]
        if not isinstance(key, str) or not key.strip() or key in seen:
            raise ValueError("invalid_run_identity")
        seen.add(key)
        kind = {"research": "automation", "delivery": "delivery"}[task["stage"]]
        status = task["status"]
        if status == "failed":
            observed = "failed"
        elif status in ("action_required", "blocked", "blocked_version"):
            observed = "waiting"
        else:
            observed = "unknown"
        groups.setdefault(kind, []).append(observed)
    # No dependency evidence in the management projection. Leave it unconfirmed.
    return {
        kind: {"count": len(states), "state": states[0] if len(set(states)) == 1 else "unknown"}
        for kind, states in groups.items()
    }


def business_snapshot_reader(accounts, read_snapshot, read_impact, project):
    """Compose trusted server readers. The gateway still verifies the live session."""

    async def administrator(user_id):
        try:
            account = await asyncio.to_thread(accounts.get_user, user_id)
        except AccountError:
            raise PermissionError("account_unavailable") from None
        except sqlite3.Error:
            raise RuntimeError("account_store_unavailable") from None
        if (
            not isinstance(account, Account)
            or account.id != user_id
            or account.enabled is not True
            or account.role != "admin"
        ):
            raise PermissionError("administrator_required")
        return account

    async def read(user_id):
        if not isinstance(user_id, str) or not user_id.strip():
            raise PermissionError("account_required")
        await administrator(user_id)
        try:
            base = await read_snapshot(user_id)
            if not isinstance(base, dict) or not isinstance(base.get("business", {}), dict):
                raise TypeError("invalid_observation")
        except TypeError:
            log.warning("system_business_invalid_observation")
            raise RuntimeError("invalid_observation") from None
        try:
            source = await read_impact(user_id)
        except PermissionError:
            raise
        except (httpx.HTTPError, OSError, RuntimeError, ValueError, LookupError, TypeError):
            log.warning("system_business_source_unavailable")
            source = None
        account = await administrator(user_id)
        if source is None:
            return base
        if getattr(source, "tenant_id", None) != user_id:
            raise PermissionError("impact_scope_denied")
        try:
            tasks = project(account, source)["tasks"]
            if not isinstance(tasks, list):
                raise TypeError("invalid_tasks")
            business = _summary(tasks)
        except (TypeError, LookupError, ValueError, AttributeError):
            log.warning("system_business_invalid_snapshot")
            raise RuntimeError("invalid_impact_projection") from None
        # Explicit per-category observations take precedence over aggregates.
        existing = base.get("business", {})
        return {**base, "business": {**business, **existing}} if business else base

    return read
