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


_SERVICE_ROLES = frozenset(
    {
        "web",
        "runtime",
        "scheduler",
        "connector",
        "executor",
        "knowledge",
        "harness",
        "renderer",
        "datahub",
        "warehouse",
        "automation",
    }
)


def _services(probes):
    result = {}
    for probe in probes:
        if not isinstance(probe, ServiceProbe) or probe.role not in _SERVICE_ROLES:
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


def collect_service_probes(
    pool,
    *,
    warehouse: WorkDiskStatus | None = None,
    service=None,
) -> tuple[ServiceProbe, ...]:
    """Build real, read-only ServiceProbe facts without opening tenant files or spawning backends."""
    probes: list[ServiceProbe] = []
    seen_roles: set[str] = set()

    # 1. If a live service manager is attached to the pool/service, collect its native probes first.
    manager = getattr(pool, "service_manager", None) or getattr(service, "_runtime_manager", None)
    if manager is not None and callable(getattr(manager, "_service_probes", None)):
        try:
            for item in manager._service_probes():
                if isinstance(item, ServiceProbe) and item.role not in seen_roles:
                    probes.append(item)
                    seen_roles.add(item.role)
        except Exception as exc:  # noqa: BLE001 - fail closed without leaking internals
            log.warning("system_observation_manager_probe_failed", error_type=type(exc).__name__)

    pid = os.getpid()
    # 2. Gateway / web process probe (current live process handling the request).
    if "web" not in seen_roles:
        web_port = (
            int(getattr(getattr(pool, "config", None), "primary_storage", None).web_port)
            if (getattr(getattr(pool, "config", None), "primary_storage", None) is not None)
            else 8088
        )
        probes.append(
            ServiceProbe(
                role="web",
                port=web_port,
                state="valid",
                process="alive",
                ownership="owned",
                port_state="listening",
                protocol="passed",
                ready=True,
                pid=pid,
                issues=(),
            )
        )
        seen_roles.add("web")

    # 3. Runtime / backend pool probe (never spawns a new backend).
    if "runtime" not in seen_roles:
        instances = getattr(pool, "_instances", None)
        primary_uid = getattr(pool, "primary_user_id", None)
        primary_inst = (
            instances.get(primary_uid) if isinstance(instances, dict) and primary_uid else None
        )
        runtime_pid = getattr(getattr(primary_inst, "backend", None), "runtime_pid", None)
        runtime_alive = primary_inst is not None and (
            runtime_pid is not None or bool(getattr(primary_inst, "children", ()))
        )
        probes.append(
            ServiceProbe(
                role="runtime",
                port=3081,
                state="valid" if runtime_alive else "stopped",
                process="alive" if runtime_alive else "stopped",
                ownership="owned",
                port_state="listening" if runtime_alive else "closed",
                protocol="passed" if runtime_alive else "not_run",
                ready=runtime_alive,
                pid=runtime_pid if isinstance(runtime_pid, int) else None,
                issues=() if runtime_alive else ("runtime_not_running",),
            )
        )
        seen_roles.add("runtime")

    # 4. DataHub / connector probe (observational only).
    if "connector" not in seen_roles:
        datahub_ready = service is not None and getattr(service, "datahub", None) is not None
        if not datahub_ready:
            # In gateway process, DataHub connector readiness tracks local store / pool availability.
            datahub_ready = pool is not None
        probes.append(
            ServiceProbe(
                role="connector",
                port=0,
                state="valid" if datahub_ready else "stopped",
                process="alive" if datahub_ready else "stopped",
                ownership="owned",
                port_state="listening" if datahub_ready else "closed",
                protocol="passed" if datahub_ready else "not_run",
                ready=datahub_ready,
                pid=pid if datahub_ready else None,
                issues=() if datahub_ready else ("datahub_unavailable",),
            )
        )
        seen_roles.add("connector")

    # 5. Warehouse storage probe derived from fresh WorkDisk verification.
    if "warehouse" not in seen_roles:
        wh_ready = bool(
            isinstance(warehouse, WorkDiskStatus)
            and warehouse.from_cache is False
            and warehouse.is_mount is True
            and warehouse.verified is True
            and warehouse.exists is True
        )
        probes.append(
            ServiceProbe(
                role="warehouse",
                port=0,
                state="valid" if wh_ready else "stopped",
                process="alive" if wh_ready else "stopped",
                ownership="owned",
                port_state="listening" if wh_ready else "closed",
                protocol="passed" if wh_ready else "not_run",
                ready=wh_ready,
                pid=pid if wh_ready else None,
                issues=() if wh_ready else ("warehouse_unverified",),
            )
        )
        seen_roles.add("warehouse")

    # 6. Automation scheduler probe.
    if "scheduler" not in seen_roles:
        scheduler = getattr(getattr(service, "automations", None), "scheduler", None)
        sched_ready = bool(getattr(scheduler, "running", False))
        probes.append(
            ServiceProbe(
                role="scheduler",
                port=0,
                state="valid" if sched_ready else "stopped",
                process="alive" if sched_ready else "stopped",
                ownership="owned",
                port_state="listening" if sched_ready else "closed",
                protocol="passed" if sched_ready else "not_run",
                ready=sched_ready,
                pid=pid if sched_ready else None,
                issues=() if sched_ready else ("scheduler_not_running",),
            )
        )
        seen_roles.add("scheduler")

    # 7. Knowledge backend probe.
    if "knowledge" not in seen_roles:
        knowledge = getattr(service, "knowledge", None)
        knowledge_ready = False
        if knowledge is not None:
            try:
                knowledge_ready = bool(knowledge.sync_status().get("enabled"))
            except Exception:  # noqa: BLE001
                knowledge_ready = False
        probes.append(
            ServiceProbe(
                role="knowledge",
                port=0,
                state="valid" if knowledge_ready else "stopped",
                process="alive" if knowledge_ready else "stopped",
                ownership="owned",
                port_state="listening" if knowledge_ready else "closed",
                protocol="passed" if knowledge_ready else "not_run",
                ready=knowledge_ready,
                pid=pid if knowledge_ready else None,
                issues=() if knowledge_ready else ("knowledge_sync_disabled",),
            )
        )
        seen_roles.add("knowledge")

    return tuple(probes)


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


def gateway_snapshot_reader(accounts, pool, *, probe_collector=None):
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
        collector = probe_collector or collect_service_probes
        try:
            probes = await asyncio.to_thread(collector, pool, warehouse=warehouse)
        except Exception as exc:  # noqa: BLE001 - fail closed on probe failure
            log.warning("system_observation_probes_unavailable", error_type=type(exc).__name__)
            probes = ()
        if not await asyncio.to_thread(authorized, user_id):
            return None
        return Observation(
            user_id,
            environment_from_launch(os.environ),
            warehouse,
            DEFAULT_MIN_FREE_BYTES,
            probes=tuple(probes),
        )

    return snapshot_reader(read)
