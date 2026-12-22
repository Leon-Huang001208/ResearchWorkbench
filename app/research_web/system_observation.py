"""Account-bound adapters for System. Never open a store or initiate a probe."""

import asyncio
import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TypeGuard

from core.observability import get_logger

from .local_store import (
    DEFAULT_MIN_FREE_BYTES,
    WORKDISK_MOUNT_POINT,
    WORKDISK_UUID,
    LocalStoreError,
    WorkDiskStatus,
    resolve_local_store_root,
    verify_workdisk_root,
)
from .multiuser.accounts import AccountError
from .service_diagnostics import ServiceProbe

log = get_logger(__name__)


def environment_from_launch(env: Mapping[str, str], declared: str | None = None) -> str:
    """Use trusted deployment metadata, never the port or the web-prod run mode."""
    if "RWB_DEV_PREVIEW" in env or "RWB_DEV_PREVIEW_HOME" in env:
        home = env.get("RESEARCH_HOME", "")
        if (
            env.get("RWB_DEV_PREVIEW") == "1"
            and isinstance(home, str)
            and home == env.get("RWB_DEV_PREVIEW_HOME")
            and Path(home).is_absolute()
            and ".." not in Path(home).parts
            and Path(home) != Path("/")
            and declared in (None, "development")
        ):
            return "development"
        return "unknown"
    return (
        declared if declared in ("development", "production", "testing", "sandbox") else "unknown"
    )


@dataclass(frozen=True)
class Observation:
    tenant_id: str
    environment: str = "unknown"
    warehouse: WorkDiskStatus | None = None
    reserve_bytes: int | None = None
    probes: tuple[ServiceProbe, ...] = ()


def _size(value: object) -> TypeGuard[int]:
    return type(value) is int and 0 <= value < 2**63


def _warehouse(status: WorkDiskStatus, reserve: int | None) -> dict:
    if status.from_cache is not False or status.is_workdisk_required is not True:
        return {}
    if status.is_mount is False:
        return {"mounted": False}
    if status.is_mount is not True:
        return {}
    result: dict[str, bool | int] = {"mounted": True}
    identity = (status.volume_uuid, status.filesystem_type, status.mount_point)
    expected = (WORKDISK_UUID, "apfs", str(WORKDISK_MOUNT_POINT))
    if any(actual and actual != want for actual, want in zip(identity, expected, strict=True)):
        return {**result, "identity_verified": False}
    if (
        identity != expected
        or status.verified is not True
        or status.exists is not True
        or not isinstance(status.root, str)
        or WORKDISK_MOUNT_POINT not in Path(status.root).parents
        or ".." in Path(status.root).parts
    ):
        return result
    result["identity_verified"] = True
    if (
        _size(status.free_bytes)
        and _size(status.total_bytes)
        and status.free_bytes <= status.total_bytes
    ):
        result["free_bytes"] = status.free_bytes
    if _size(reserve):
        result["reserve_bytes"] = reserve
    return result


def _services(probes):
    result = {}
    for probe in probes:
        if not isinstance(probe, ServiceProbe) or probe.role not in ("web", "runtime"):
            continue
        role = probe.role
        if role in result:
            result[role] = {}
            continue
        result[role] = {}
        if probe.ready is False:
            result[role] = {"ready": False}
        elif (
            probe.ready is True
            and probe.ownership == "owned"
            and probe.process == "alive"
            and probe.port_state == "listening"
            and probe.protocol == "passed"
        ):
            result[role] = {"ready": True}
    return result


def snapshot_reader(read: Callable[[str], Awaitable[Observation | None]]):
    """read must recheck permissions and supply fresh, authorized facts per request."""

    async def snapshot(user_id: str) -> dict:
        if not isinstance(user_id, str) or not user_id.strip():
            raise PermissionError("observation_denied")
        current = await read(user_id)
        if current is None:
            return {}
        if not isinstance(current, Observation) or current.tenant_id != user_id:
            log.warning("system_observation_scope_denied")
            raise PermissionError("observation_denied")
        result = {
            "environment": environment_from_launch({}, current.environment),
            "services": _services(current.probes),
        }
        if isinstance(current.warehouse, WorkDiskStatus):
            result["storage"] = {"warehouse": _warehouse(current.warehouse, current.reserve_bytes)}
        return result

    return snapshot


def gateway_snapshot_reader(accounts, pool):
    """Only the enabled primary administrator may see this host's warehouse."""

    def authorized(user_id: str) -> bool:
        if user_id != getattr(pool, "primary_user_id", None):
            return False
        try:
            user = accounts.get_user(user_id)
        except AccountError:
            log.warning("system_observation_account_unavailable")
            return False
        return user.id == user_id and user.enabled and user.role == "admin"

    async def read(user_id: str) -> Observation | None:
        if not await asyncio.to_thread(authorized, user_id):
            return None
        warehouse = None
        root = resolve_local_store_root()
        if WORKDISK_MOUNT_POINT in root.parents:
            try:
                warehouse = await asyncio.to_thread(
                    verify_workdisk_root,
                    root,
                    require_workdisk=True,
                    min_free_bytes=0,
                    use_cache=False,
                )
            except (LocalStoreError, OSError, ValueError):
                log.warning("system_observation_warehouse_unavailable")
        if not await asyncio.to_thread(authorized, user_id):
            return None
        return Observation(
            user_id, environment_from_launch(os.environ), warehouse, DEFAULT_MIN_FREE_BYTES
        )

    return snapshot_reader(read)
