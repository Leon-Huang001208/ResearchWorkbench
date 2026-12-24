"""Read-only, generation-bound snapshot for the System diagnostics router."""

import asyncio
import math
import sqlite3
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from core.observability import get_logger

from .accounts import AccountError
from .data_bridge import LocalDataBridgeBroker

log = get_logger(__name__)


@dataclass(frozen=True)
class Binding:
    user_id: str
    client_id: str
    generation: object = field(repr=False)
    grant_id: str = field(repr=False)
    sources: tuple[str, ...]
    version: str | None
    reports_mounted: bool
    platform: str
    mode: str
    role: str


@dataclass(frozen=True)
class DevicePolicy:
    binding: Binding
    approval: str
    maintenance: bool | None = None
    busy: bool | None = None
    service_ready: bool | None = None
    compatible: bool | None = None
    session_ready: bool | None = None
    licensed: bool | None = None
    task_allowed: bool | None = None
    location_allowed: bool | None = None
    required_source: str | None = None


def _bindings(broker, user_id):
    state = broker._users.get(user_id)
    if state is None:
        return {}
    if state.user_id != user_id or any(key != dev.client_id for key, dev in state.devices.items()):
        raise PermissionError("invalid_bridge_scope")
    return {
        key: Binding(
            user_id,
            key,
            d.generation,
            d.grant_id,
            d.sources,
            d.client_version,
            d.reports_mounted,
            d.host_platform,
            d.mode,
            d.device_role,
        )
        for key, d in state.devices.items()
    }


def _flag(value):
    return value if type(value) is bool else None


def _assessment(binding, policy, grants, now):
    if policy is not None and (not isinstance(policy, DevicePolicy) or policy.binding != binding):
        log.warning("system_device_scope_denied")
        raise PermissionError("device_scope_denied")
    if policy and policy.approval == "revoked":
        return {"grant": "revoked"}
    matches = [g for g in grants if binding.grant_id and g.id == binding.grant_id]
    if len(matches) != 1:
        return {"grant": "pending"} if policy and policy.approval == "pending" else {}
    grant = matches[0]
    expiry = grant.expires_at
    if grant.revoked is True:
        return {"grant": "revoked"}
    if expiry is not None:
        if type(expiry) not in (int, float) or not math.isfinite(expiry):
            return {}
        if expiry <= now:
            return {"grant": "revoked"}
    if policy is None or grant.revoked is not False:
        return {}
    if policy.approval == "pending":
        return {"grant": "pending"}
    if policy.approval != "approved":
        return {}
    checks = [
        policy.service_ready,
        policy.compatible,
        policy.session_ready,
        policy.licensed,
        policy.task_allowed,
        policy.location_allowed,
    ]
    if policy.required_source is not None:
        checks.append(bool(policy.required_source) and policy.required_source in binding.sources)
    capable = (
        all(value is True for value in checks)
        if all(type(value) is bool for value in checks)
        else None
    )
    if any(value is False for value in checks):
        capable = False
    return {
        "grant": "approved",
        "busy": _flag(policy.busy),
        "maintenance": _flag(policy.maintenance),
        "capable": capable,
    }


async def observe_devices(
    broker: LocalDataBridgeBroker,
    user_id: str,
    *,
    list_tokens: Callable,
    read_policy: Callable[[Binding], Awaitable[DevicePolicy | None]],
) -> tuple[dict, dict]:
    """Return paired bridge and assessments. Caller must authenticate the administrator."""
    if not isinstance(user_id, str) or not user_id.strip():
        raise PermissionError("missing_account")
    async with broker._lock:
        before = _bindings(broker, user_id)
    if not before:
        return {}, {}
    try:
        policies = {key: await read_policy(binding) for key, binding in before.items()}
        grants = tuple(await asyncio.to_thread(list_tokens, user_id))
        wrong_user = any(grant.user_id != user_id for grant in grants)
    except (AccountError, sqlite3.Error, TypeError, AttributeError, LookupError):
        log.warning("system_device_evidence_unavailable")
        raise RuntimeError("device_evidence_unavailable") from None
    if wrong_user:
        log.warning("system_device_grant_scope_denied")
        raise PermissionError("grant_scope_denied")
    async with broker._lock:
        current = _bindings(broker, user_id)
        now = time.time()
        tick = time.monotonic()
        rows = []
        assessments = {}
        for key, binding in current.items():
            device = broker._users[user_id].devices[key]
            connected = device.is_live(tick)
            rows.append(
                {
                    "client_id": key,
                    "connected": connected,
                    "host_platform": binding.platform,
                    "reports_mounted": binding.reports_mounted,
                    "disk_free_bytes": device.disk_free_bytes,
                }
            )
            if before.get(key) == binding:
                assessments[key] = _assessment(binding, policies[key], grants, now)
        if not rows:
            return {}, {}
        return {"connected": any(row["connected"] for row in rows), "devices": rows}, assessments
