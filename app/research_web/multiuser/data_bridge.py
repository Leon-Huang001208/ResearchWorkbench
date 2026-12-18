"""Per-user local DataHub bridge broker hosted by the multiuser gateway.

Each non-primary user runs a lightweight client on their own workstation using
their own credentials, terminals (Wind/Tinysoft/iFinD/etc.) and network IP.
The gateway matches external Bearer-PAT bridge clients to internal tenant
backend callbacks strictly by ``user_id`` without occupying tenant runtime
slots while idle.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import secrets
import time
import zipfile
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.observability import get_logger

from .. import valuation
from .data_bridge_installer import (
    BRIDGE_LATEST_VERSION,
    BRIDGE_MIN_SUPPORTED_VERSION,
    build_update_scripts,
)

log = get_logger(__name__)

BRIDGE_HEARTBEAT_TTL_SECONDS = 45.0
BRIDGE_POLL_WAIT_MAX_SECONDS = 25.0
BRIDGE_QUERY_TIMEOUT_SECONDS = 25.0
BRIDGE_MAX_PENDING_PER_USER = 4
PERSONAL_LIMIT_PER_MINUTE = 10
BRIDGE_MAX_SOURCES = 128
BRIDGE_MAX_PAYLOAD_BYTES = 24 * 1024 * 1024
MAX_DEVICES_PER_USER = 8

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,80}\Z", re.ASCII)
_SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z", re.ASCII)
_PLATFORM_ALLOWED = frozenset({"darwin", "windows", "linux"})
_MODE_ALLOWED = frozenset({"rwb", "standalone"})
_DEVICE_ROLE_ALLOWED = frozenset({"primary", "data", "compute"})
LOCAL_REPORTS_ERROR_STATUS: dict[str, int] = {
    "local_data_bridge_offline": 409,
    "bridge_device_offline": 409,
    "reports_dir_not_mounted": 400,
    "unsupported_extension": 400,
    "invalid_bridge_query": 400,
    "path_outside_mount": 403,
    "file_not_found": 404,
    "file_too_large": 413,
    "local_data_bridge_busy": 429,
    "local_data_bridge_timeout": 504,
}


class DataBridgeError(RuntimeError):
    """Stable, non-secret local bridge failure."""

    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code = code
        self.status = status


def _validate_client_id(value: str) -> str:
    if not isinstance(value, str) or not _CLIENT_ID_RE.fullmatch(value):
        raise DataBridgeError("invalid_bridge_client_id", 400)
    return value


def _validate_sources(values: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple)) or len(values) > BRIDGE_MAX_SOURCES:
        raise DataBridgeError("invalid_bridge_sources", 400)
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, str) or not _SOURCE_ID_RE.fullmatch(item):
            raise DataBridgeError("invalid_bridge_sources", 400)
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    return tuple(cleaned)


def _validate_platform(value: str) -> str:
    normalized = value.strip().lower() if isinstance(value, str) else ""
    if normalized not in _PLATFORM_ALLOWED:
        raise DataBridgeError("invalid_bridge_platform", 400)
    return normalized


def _validate_mode(value: str) -> str:
    normalized = value.strip().lower() if isinstance(value, str) else ""
    if normalized not in _MODE_ALLOWED:
        raise DataBridgeError("invalid_bridge_mode", 400)
    return normalized


def _validate_device_name(value: str | None, fallback: str) -> str:
    if value is None:
        return fallback[:64]
    if not isinstance(value, str):
        raise DataBridgeError("invalid_bridge_device_name", 400)
    cleaned = "".join(ch for ch in value.strip() if ord(ch) >= 32 and ord(ch) != 127)[:64].strip()
    return cleaned or fallback[:64]


def _validate_device_role(value: str | None) -> str:
    if value is None:
        return "data"
    if not isinstance(value, str):
        raise DataBridgeError("invalid_bridge_device_role", 400)
    normalized = value.strip().lower()
    if not normalized:
        return "data"
    if normalized not in _DEVICE_ROLE_ALLOWED:
        raise DataBridgeError("invalid_bridge_device_role", 400)
    return normalized


def _validate_reports_root_name(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise DataBridgeError("invalid_reports_root_name", 400)
    cleaned = value.strip()
    if not cleaned:
        return None
    if (
        len(cleaned) > 128
        or any(ord(ch) < 32 for ch in cleaned)
        or "/" in cleaned
        or "\\" in cleaned
    ):
        raise DataBridgeError("invalid_reports_root_name", 400)
    return cleaned


@dataclass
class _PendingJob:
    job_id: str
    query: dict[str, Any]
    future: asyncio.Future[dict[str, Any]]
    created_at: float = field(default_factory=time.monotonic)
    authorize: Callable[[], Awaitable[None]] | None = None
    confirmed: bool = False
    ephemeral_secret: bool = False

    def wipe_secret(self) -> None:
        if self.ephemeral_secret and isinstance(self.query, dict):
            self.query.clear()


def _sanitize_cache_stats(value: Any) -> dict[str, int] | None:
    if not isinstance(value, dict):
        return None
    out: dict[str, int] = {}
    for key in ("entries", "bytes", "hits", "misses", "max_bytes"):
        raw = value.get(key)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            continue
        out[key] = max(0, int(raw))
    return out or None


BRIDGE_CONFIG_MIN_VERSION = (2, 5)
BRIDGE_UPGRADE_MIN_VERSION = (2, 6)
BRIDGE_PICK_DIR_MIN_VERSION = (2, 6, 1)
BRIDGE_CONFIG_CAPABILITIES = frozenset(
    {"config.list", "config.save", "config.delete", "source.probe"}
)
BRIDGE_UPGRADE_CAPABILITIES = frozenset(
    {"bridge.self_update", "bridge.prefs.get", "bridge.prefs.set"}
)
BRIDGE_PICK_DIR_CAPABILITIES = frozenset({"bridge.prefs.pick_dir"})
_PERSONAL_ERRORS = {
    "permission_denied": 403,
    "quota_exceeded": 429,
    "cache_only": 409,
    "upstream_timeout": 504,
    "source_unavailable": 503,
    "invalid_bridge_result": 502,
}
_VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,2}\Z", re.ASCII)


def _validate_client_version(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or not _VERSION_RE.fullmatch(cleaned):
        return None
    return cleaned


def _version_tuple(value: str | None) -> tuple[int, ...] | None:
    if not value or not _VERSION_RE.fullmatch(value):
        return None
    parts = [int(part) for part in value.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _is_update_available(client_version: str | None) -> bool:
    if not client_version:
        return True
    cur = _version_tuple(client_version)
    latest = _version_tuple(BRIDGE_LATEST_VERSION)
    if cur is None or latest is None:
        return False
    return cur < latest


@dataclass
class _DeviceBridgeState:
    client_id: str
    device_name: str = ""
    device_role: str = "data"
    grant_id: str = ""
    generation: object = field(default_factory=object)
    client_version: str | None = None
    host_platform: str = "darwin"
    mode: str = "standalone"
    sources: tuple[str, ...] = ()
    cache_stats: dict[str, int] | None = None
    reports_mounted: bool = False
    reports_root_name: str | None = None
    disk_free_bytes: int | None = None
    last_seen_monotonic: float = 0.0
    last_seen_epoch: float = 0.0
    connected: bool = False
    queue: deque[_PendingJob] = field(default_factory=deque)
    in_flight: dict[str, _PendingJob] = field(default_factory=dict)
    wakeup: asyncio.Event = field(default_factory=asyncio.Event)

    def is_live(self, now_monotonic: float | None = None) -> bool:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        has_self_update = any(
            job.query.get("capability") == "bridge.self_update" for job in self.in_flight.values()
        )
        effective_ttl = 125.0 if has_self_update else BRIDGE_HEARTBEAT_TTL_SECONDS
        return (
            self.connected
            and bool(self.client_id)
            and (now - self.last_seen_monotonic) <= effective_ttl
        )

    def execution_identity(self) -> dict[str, str]:
        return {
            "client_id": self.client_id,
            "device_name": self.device_name or self.client_id,
            "device_role": self.device_role,
            "host_platform": self.host_platform,
        }

    def public_status(self, now_monotonic: float | None = None) -> dict[str, Any]:
        live = self.is_live(now_monotonic)
        mounted = bool(self.reports_mounted) if live else False
        version = self.client_version if live else None
        return {
            "connected": live,
            "client_id": self.client_id if live else None,
            "device_name": (self.device_name or self.client_id) if live else None,
            "device_role": self.device_role if live else None,
            "client_version": version,
            "latest_version": BRIDGE_LATEST_VERSION,
            "min_supported_version": BRIDGE_MIN_SUPPORTED_VERSION,
            "update_available": _is_update_available(version) if live else False,
            "host_platform": self.host_platform if live else None,
            "mode": self.mode if live else None,
            "sources": list(self.sources) if live else [],
            "cache_stats": dict(self.cache_stats) if live and self.cache_stats else None,
            "reports_mounted": mounted,
            "reports_root_name": self.reports_root_name if mounted else None,
            "disk_free_bytes": self.disk_free_bytes if live else None,
            "last_seen_at": self.last_seen_epoch if live else None,
            "pending_jobs": (len(self.queue) + len(self.in_flight)) if live else 0,
        }


@dataclass
class _UserBridgeState:
    user_id: str
    devices: dict[str, _DeviceBridgeState] = field(default_factory=dict)
    active_personal_client_id: str = ""
    # Per user, across device changes. Never store symbols, tokens or result data here.
    personal_starts: deque[float] = field(
        default_factory=lambda: deque(maxlen=PERSONAL_LIMIT_PER_MINUTE)
    )

    @property
    def queue(self) -> list[_PendingJob]:
        items: list[_PendingJob] = []
        for dev in self.devices.values():
            items.extend(dev.queue)
        return items

    @property
    def in_flight(self) -> dict[str, _PendingJob]:
        merged: dict[str, _PendingJob] = {}
        for dev in self.devices.values():
            merged.update(dev.in_flight)
        return merged

    def live_devices(self, now_monotonic: float | None = None) -> list[_DeviceBridgeState]:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        live = [dev for dev in self.devices.values() if dev.is_live(now)]
        live.sort(
            key=lambda d: (
                0 if d.device_role == "primary" else 1,
                -d.last_seen_monotonic,
                d.client_id,
            )
        )
        return live

    def public_status(self, now_monotonic: float | None = None) -> dict[str, Any]:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        live = self.live_devices(now)
        if not live:
            return {
                "connected": False,
                "device_count": 0,
                "primary_client_id": None,
                "client_id": None,
                "device_name": None,
                "device_role": None,
                "client_version": None,
                "latest_version": BRIDGE_LATEST_VERSION,
                "min_supported_version": BRIDGE_MIN_SUPPORTED_VERSION,
                "update_available": False,
                "host_platform": None,
                "mode": None,
                "sources": [],
                "cache_stats": None,
                "reports_mounted": False,
                "reports_root_name": None,
                "disk_free_bytes": None,
                "last_seen_at": None,
                "devices": [],
            }
        primary = live[0]
        all_sources = list(dict.fromkeys(src for dev in live for src in dev.sources))
        reports_dev = next((dev for dev in live if dev.reports_mounted), None)
        return {
            "connected": True,
            "device_count": len(live),
            "primary_client_id": primary.client_id,
            "client_id": primary.client_id,
            "device_name": primary.device_name or primary.client_id,
            "device_role": primary.device_role,
            "client_version": primary.client_version,
            "latest_version": BRIDGE_LATEST_VERSION,
            "min_supported_version": BRIDGE_MIN_SUPPORTED_VERSION,
            "update_available": any(_is_update_available(dev.client_version) for dev in live),
            "host_platform": primary.host_platform,
            "mode": primary.mode,
            "sources": all_sources,
            "cache_stats": dict(primary.cache_stats) if primary.cache_stats else None,
            "reports_mounted": reports_dev is not None,
            "reports_root_name": reports_dev.reports_root_name if reports_dev else None,
            "disk_free_bytes": primary.disk_free_bytes,
            "last_seen_at": max(dev.last_seen_epoch for dev in live),
            "devices": [dev.public_status(now) for dev in live],
        }


class LocalDataBridgeBroker:
    """In-memory per-user multi-device long-poll job dispatcher for local workstation DataHubs."""

    def __init__(self) -> None:
        self._users: dict[str, _UserBridgeState] = {}
        self._lock = asyncio.Lock()

    def _state_unlocked(self, user_id: str) -> _UserBridgeState:
        state = self._users.get(user_id)
        if state is None:
            state = _UserBridgeState(user_id=user_id)
            self._users[user_id] = state
        return state

    @staticmethod
    def _fail_device_unlocked(dev: _DeviceBridgeState, code: str) -> None:
        while dev.queue:
            job = dev.queue.popleft()
            job.wipe_secret()
            if not job.future.done():
                job.future.set_exception(DataBridgeError(code, 503))
        for job in list(dev.in_flight.values()):
            job.wipe_secret()
            if not job.future.done():
                job.future.set_exception(DataBridgeError(code, 503))
        dev.in_flight.clear()

    @staticmethod
    def _fail_personal_jobs_unlocked(
        state: _UserBridgeState, code: str, *, exclude_client_id: str | None = None
    ) -> None:
        for cid, dev in state.devices.items():
            if exclude_client_id is not None and cid == exclude_client_id:
                continue
            remaining: deque[_PendingJob] = deque()
            while dev.queue:
                job = dev.queue.popleft()
                if job.authorize is not None:
                    if not job.future.done():
                        job.future.set_exception(DataBridgeError(code, 503))
                else:
                    remaining.append(job)
            dev.queue = remaining
            for job_id, job in list(dev.in_flight.items()):
                if job.authorize is not None:
                    dev.in_flight.pop(job_id, None)
                    if not job.future.done():
                        job.future.set_exception(DataBridgeError(code, 503))

    def _prune_expired_unlocked(
        self, state: _UserBridgeState, now_monotonic: float | None = None
    ) -> None:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        for dev in list(state.devices.values()):
            if dev.connected and not dev.is_live(now):
                dev.connected = False
                self._fail_device_unlocked(dev, "local_data_bridge_offline")
                if state.active_personal_client_id == dev.client_id:
                    state.active_personal_client_id = ""
        if len(state.devices) > MAX_DEVICES_PER_USER * 2:
            offline_ids = [
                cid for cid, dev in state.devices.items() if not dev.connected and not dev.in_flight
            ]
            for cid in offline_ids:
                state.devices.pop(cid, None)

    async def status(self, user_id: str) -> dict[str, Any]:
        async with self._lock:
            state = self._users.get(user_id)
            if state is None:
                return _UserBridgeState(user_id=user_id).public_status()
            self._prune_expired_unlocked(state)
            return state.public_status()

    async def poll(
        self,
        user_id: str,
        *,
        client_id: str,
        host_platform: str,
        mode: str,
        sources: list[str] | tuple[str, ...],
        wait_seconds: float = BRIDGE_POLL_WAIT_MAX_SECONDS,
        cache_stats: dict[str, Any] | None = None,
        reports_mounted: bool = False,
        reports_root_name: str | None = None,
        client_version: str | None = None,
        grant_id: str = "",
        device_name: str | None = None,
        device_role: str | None = None,
        disk_free_bytes: int | None = None,
    ) -> dict[str, Any] | None:
        clean_client = _validate_client_id(client_id)
        clean_platform = _validate_platform(host_platform)
        clean_mode = _validate_mode(mode)
        clean_sources = _validate_sources(sources)
        clean_cache = _sanitize_cache_stats(cache_stats)
        clean_version = _validate_client_version(client_version)
        clean_name = _validate_device_name(device_name, clean_client)
        clean_role = _validate_device_role(device_role)
        clean_disk_free = (
            max(0, int(disk_free_bytes))
            if isinstance(disk_free_bytes, int) and not isinstance(disk_free_bytes, bool)
            else None
        )
        mounted_flag = bool(reports_mounted)
        clean_reports_root = (
            _validate_reports_root_name(reports_root_name) if mounted_flag else None
        )
        bounded_wait = max(0.0, min(float(wait_seconds), BRIDGE_POLL_WAIT_MAX_SECONDS))

        async with self._lock:
            state = self._state_unlocked(user_id)
            now_mono = time.monotonic()
            self._prune_expired_unlocked(state, now_mono)
            dev = state.devices.get(clean_client)
            if dev is None:
                live = state.live_devices(now_mono)
                if len(live) >= MAX_DEVICES_PER_USER:
                    raise DataBridgeError("bridge_device_limit_reached", 409)
                dev = _DeviceBridgeState(
                    client_id=clean_client,
                    device_name=clean_name,
                    device_role=clean_role,
                )
                state.devices[clean_client] = dev
                # Fail closed any pending personal_valuation job on another device when
                # another device joins for the same user, never reassigning personal jobs.
                self._fail_personal_jobs_unlocked(
                    state, "local_data_bridge_reconnected", exclude_client_id=clean_client
                )
                if "wind" in clean_sources:
                    state.active_personal_client_id = clean_client
            else:
                was_live = dev.is_live(now_mono)
                if not was_live and len(state.live_devices(now_mono)) >= MAX_DEVICES_PER_USER:
                    raise DataBridgeError("bridge_device_limit_reached", 409)
                if (
                    not was_live
                    or dev.grant_id != grant_id
                    or dev.client_version != clean_version
                    or ("wind" in dev.sources and "wind" not in clean_sources)
                ):
                    self._fail_device_unlocked(dev, "local_data_bridge_reconnected")
                    dev.wakeup.set()
                    dev.wakeup = asyncio.Event()
                    dev.generation = object()
                if "wind" in clean_sources and state.active_personal_client_id != clean_client:
                    self._fail_personal_jobs_unlocked(
                        state, "local_data_bridge_reconnected", exclude_client_id=clean_client
                    )
                    state.active_personal_client_id = clean_client
                elif (
                    "wind" not in clean_sources and state.active_personal_client_id == clean_client
                ):
                    state.active_personal_client_id = ""

            generation = dev.generation
            dev.device_name = clean_name
            dev.device_role = clean_role
            dev.grant_id = grant_id
            dev.client_version = clean_version
            dev.host_platform = clean_platform
            dev.mode = clean_mode
            dev.sources = clean_sources
            dev.reports_mounted = mounted_flag
            dev.reports_root_name = clean_reports_root
            if clean_disk_free is not None:
                dev.disk_free_bytes = clean_disk_free
            if clean_cache is not None:
                dev.cache_stats = clean_cache
            dev.connected = True
            dev.last_seen_monotonic = now_mono
            dev.last_seen_epoch = time.time()
            job = self._pop_live_job_unlocked(dev)
            event = dev.wakeup
            if job is None:
                event.clear()

        if job is not None:
            return await self._handoff(dev, job)
        if bounded_wait <= 0:
            return None
        try:
            await asyncio.wait_for(event.wait(), timeout=bounded_wait)
        except TimeoutError:
            async with self._lock:
                state = self._users.get(user_id)
                cur = state.devices.get(clean_client) if state is not None else None
                if cur is not None and cur.generation is generation and cur.connected:
                    cur.last_seen_monotonic = time.monotonic()
                    cur.last_seen_epoch = time.time()
            return None

        async with self._lock:
            state = self._users.get(user_id)
            cur = state.devices.get(clean_client) if state is not None else None
            if cur is None or not cur.connected or cur.generation is not generation:
                return None
            cur.last_seen_monotonic = time.monotonic()
            cur.last_seen_epoch = time.time()
            job = self._pop_live_job_unlocked(cur)
            if job is None:
                return None
        return await self._handoff(cur, job)

    async def _handoff(self, dev: _DeviceBridgeState, job: _PendingJob) -> dict[str, Any] | None:
        if job.authorize is not None:
            # Do not hold the shared broker lock during session/token database reads.
            try:
                await job.authorize()
            except DataBridgeError as exc:
                dev.in_flight.pop(job.job_id, None)
                job.wipe_secret()
                if not job.future.done():
                    job.future.set_exception(DataBridgeError(exc.code, exc.status))
                return None
            if job.future.done() or dev.in_flight.get(job.job_id) is not job:
                job.wipe_secret()
                return None
        payload = {"job_id": job.job_id, "query": dict(job.query)}
        job.wipe_secret()
        return payload

    @staticmethod
    def _pop_live_job_unlocked(dev: _DeviceBridgeState) -> _PendingJob | None:
        while dev.queue:
            job = dev.queue.popleft()
            if job.future.done():
                continue
            dev.in_flight[job.job_id] = job
            return job
        return None

    async def confirm(self, user_id: str, *, client_id: str, grant_id: str, job_id: str) -> None:
        """Authorize one vendor call for a claimed job, without replaying lost acks."""
        clean_client = _validate_client_id(client_id)
        async with self._lock:
            state = self._users.get(user_id)
            dev = state.devices.get(clean_client) if state is not None else None
            if dev is None or dev.grant_id != grant_id:
                raise DataBridgeError("bridge_job_not_found", 404)
            job = dev.in_flight.get(job_id)
            if job is None or job.authorize is None or job.confirmed or job.future.done():
                raise DataBridgeError("bridge_job_not_found", 404)
            generation = dev.generation

        # Session and PAT checks may suspend. Cancellation and replacement must win.
        try:
            await job.authorize()
        except DataBridgeError as exc:
            if not job.future.done():
                dev.in_flight.pop(job_id, None)
                job.future.set_exception(DataBridgeError(exc.code, exc.status))
            raise
        async with self._lock:
            if (
                dev.generation is not generation
                or dev.in_flight.get(job_id) is not job
                or job.confirmed
                or job.future.done()
            ):
                raise DataBridgeError("bridge_job_not_found", 404)
            job.confirmed = True
            assert state is not None
            state.personal_starts.append(time.monotonic())

    async def submit_result(
        self,
        user_id: str,
        *,
        client_id: str,
        job_id: str,
        ok: bool,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
        grant_id: str = "",
    ) -> None:
        clean_client = _validate_client_id(client_id)
        if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}\Z", job_id):
            raise DataBridgeError("invalid_bridge_job_id", 400)
        if ok:
            if not isinstance(result, dict):
                raise DataBridgeError("invalid_bridge_result", 400)
            encoded = json.dumps(result, ensure_ascii=False, default=str).encode("utf-8")
            if len(encoded) > BRIDGE_MAX_PAYLOAD_BYTES:
                raise DataBridgeError("bridge_payload_too_large", 413)

        async with self._lock:
            state = self._users.get(user_id)
            dev = state.devices.get(clean_client) if state is not None else None
            if dev is None or dev.grant_id != grant_id:
                raise DataBridgeError("bridge_job_not_found", 404)
            dev.last_seen_monotonic = time.monotonic()
            dev.last_seen_epoch = time.time()
            job = dev.in_flight.get(job_id)
            if (
                job is None
                or job.future.done()
                or (job.authorize is not None and not job.confirmed)
            ):
                raise DataBridgeError("bridge_job_not_found", 404)
            del dev.in_flight[job_id]
            if job.authorize is not None:
                if not ok and result is None and error_code in _PERSONAL_ERRORS:
                    assert error_code is not None
                    job.future.set_exception(
                        DataBridgeError(error_code, _PERSONAL_ERRORS[error_code])
                    )
                    return
                try:
                    if not ok or error_code is not None or len(encoded) > 4096:
                        raise ValueError
                    payload = valuation.personal_valuation(
                        job.query["symbol"], job.query["source"], result
                    )
                except (ValueError, TypeError, OverflowError):
                    job.future.set_exception(DataBridgeError("invalid_bridge_result", 502))
                    raise DataBridgeError("invalid_bridge_result", 400) from None
                job.future.set_result(payload)
                return
            if ok:
                assert result is not None
                job.future.set_result(result)
            else:
                reason = (
                    error_code
                    if isinstance(error_code, str)
                    and re.fullmatch(r"[a-z][a-z0-9_]{0,63}\Z", error_code)
                    else "local_data_bridge_error"
                )
                job.future.set_exception(DataBridgeError(reason, 502))

    async def disconnect(self, user_id: str, *, client_id: str | None = None) -> bool:
        if client_id is not None:
            client_id = _validate_client_id(client_id)
        async with self._lock:
            state = self._users.get(user_id)
            if state is None:
                return False
            if client_id is not None:
                dev = state.devices.get(client_id)
                if dev is None:
                    return False
                dev.connected = False
                dev.sources = ()
                dev.reports_mounted = False
                dev.reports_root_name = None
                dev.wakeup.set()
                self._fail_device_unlocked(dev, "local_data_bridge_offline")
                state.devices.pop(client_id, None)
                if state.active_personal_client_id == client_id:
                    state.active_personal_client_id = ""
                log.info("local_data_bridge_disconnected", client_id=client_id)
                return True
            disconnected_any = False
            for dev in list(state.devices.values()):
                disconnected_any = True
                dev.connected = False
                dev.sources = ()
                dev.reports_mounted = False
                dev.reports_root_name = None
                dev.wakeup.set()
                self._fail_device_unlocked(dev, "local_data_bridge_offline")
            state.devices.clear()
            state.active_personal_client_id = ""
            if disconnected_any:
                log.info("local_data_bridge_disconnected")
            return disconnected_any

    def _personal_device_unlocked(self, user_id: str) -> _DeviceBridgeState:
        state = self._users.get(user_id)
        if state is None:
            raise DataBridgeError("local_data_bridge_offline", 503)
        now = time.monotonic()
        dev: _DeviceBridgeState | None = None
        if state.active_personal_client_id:
            candidate = state.devices.get(state.active_personal_client_id)
            if candidate is not None and candidate.is_live(now):
                dev = candidate
        if dev is None:
            live = state.live_devices(now)
            if not live:
                raise DataBridgeError("local_data_bridge_offline", 503)
            dev = next((item for item in live if "wind" in item.sources), live[0])
        if not dev.grant_id or (_version_tuple(dev.client_version) or ()) < (2, 3):
            raise DataBridgeError("bridge_upgrade_required", 409)
        if "wind" not in dev.sources:
            raise DataBridgeError("source_unavailable", 503)
        return dev

    def personal_binding(self, user_id: str) -> tuple[str, object]:
        """Read a connection identity on the broker event loop, never a bearer secret."""
        dev = self._personal_device_unlocked(user_id)
        return dev.grant_id, dev.generation

    def _select_device_unlocked(
        self,
        state: _UserBridgeState,
        query: dict[str, Any],
        *,
        target_client_id: str | None = None,
        require_reports: bool = False,
        now_monotonic: float | None = None,
    ) -> _DeviceBridgeState:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        if target_client_id is not None:
            clean_target = _validate_client_id(target_client_id)
            dev = state.devices.get(clean_target)
            if dev is None or not dev.is_live(now):
                raise DataBridgeError("bridge_device_offline", 503)
            if require_reports and not dev.reports_mounted:
                raise DataBridgeError("reports_dir_not_mounted", 400)
            return dev
        live = state.live_devices(now)
        if not live:
            raise DataBridgeError("local_data_bridge_offline", 503)
        if require_reports:
            mounted = next((dev for dev in live if dev.reports_mounted), None)
            if mounted is None:
                raise DataBridgeError("reports_dir_not_mounted", 400)
            return mounted
        source = str(query.get("source") or "").strip().lower()
        if source and source != "auto":
            matched = next((dev for dev in live if source in dev.sources), None)
            if matched is not None:
                return matched
        return live[0]

    async def dispatch(
        self,
        user_id: str,
        query: dict[str, Any],
        *,
        timeout: float = BRIDGE_QUERY_TIMEOUT_SECONDS,
        authorize: Callable[[], Awaitable[None]] | None = None,
        target_client_id: str | None = None,
    ) -> dict[str, Any]:
        result, _executed_by = await self.dispatch_with_device(
            user_id,
            query,
            timeout=timeout,
            authorize=authorize,
            target_client_id=target_client_id,
        )
        return result

    async def dispatch_with_device(
        self,
        user_id: str,
        query: dict[str, Any],
        *,
        timeout: float = BRIDGE_QUERY_TIMEOUT_SECONDS,
        authorize: Callable[[], Awaitable[None]] | None = None,
        target_client_id: str | None = None,
        ephemeral_secret: bool = False,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        if not isinstance(query, dict) or not isinstance(query.get("capability"), str):
            raise DataBridgeError("invalid_bridge_query", 400)
        capability = str(query.get("capability") or "")
        is_config_task = capability in BRIDGE_CONFIG_CAPABILITIES
        is_upgrade_task = capability in BRIDGE_UPGRADE_CAPABILITIES
        is_pick_dir_task = capability in BRIDGE_PICK_DIR_CAPABILITIES
        is_control_task = is_config_task or is_upgrade_task or is_pick_dir_task
        personal = "personal_valuation" in (query.get("capability"), query.get("task"))
        if personal != (authorize is not None):
            raise DataBridgeError("permission_denied", 403)
        if authorize is not None:
            await authorize()
        max_timeout = 120.0 if capability == "bridge.self_update" else 60.0
        bounded_timeout = max(1.0, min(float(timeout), max_timeout))
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        job_id = secrets.token_urlsafe(18)
        job_query = dict(query)

        async with self._lock:
            state = self._users.get(user_id)
            if state is None:
                job_query.clear()
                raise DataBridgeError(
                    "bridge_device_offline" if target_client_id else "local_data_bridge_offline",
                    409 if is_control_task else 503,
                )
            now_mono = time.monotonic()
            self._prune_expired_unlocked(state, now_mono)
            total_pending = sum(len(d.queue) + len(d.in_flight) for d in state.devices.values())
            if personal:
                dev = self._personal_device_unlocked(user_id)
                if total_pending >= BRIDGE_MAX_PENDING_PER_USER:
                    job_query.clear()
                    raise DataBridgeError("local_data_bridge_busy", 429)
                if any(
                    item.authorize is not None
                    for d in state.devices.values()
                    for item in (*d.queue, *d.in_flight.values())
                ):
                    job_query.clear()
                    raise DataBridgeError("local_data_bridge_busy", 429)
                starts = state.personal_starts
                if len(starts) >= PERSONAL_LIMIT_PER_MINUTE and now_mono - starts[0] < 60:
                    job_query.clear()
                    raise DataBridgeError("rate_limited", 429)
            else:
                require_reports = capability in {"reports.list", "reports.read"}
                try:
                    dev = self._select_device_unlocked(
                        state,
                        job_query,
                        target_client_id=target_client_id,
                        require_reports=require_reports,
                        now_monotonic=now_mono,
                    )
                except DataBridgeError as exc:
                    job_query.clear()
                    if is_control_task and exc.code in {
                        "local_data_bridge_offline",
                        "bridge_device_offline",
                    }:
                        raise DataBridgeError(exc.code, 409) from exc
                    raise
                if (
                    is_config_task
                    and (_version_tuple(dev.client_version) or ()) < BRIDGE_CONFIG_MIN_VERSION
                ):
                    job_query.clear()
                    raise DataBridgeError("bridge_upgrade_required", 409)
                if (
                    is_upgrade_task
                    and (_version_tuple(dev.client_version) or ()) < BRIDGE_UPGRADE_MIN_VERSION
                ):
                    job_query.clear()
                    raise DataBridgeError("bridge_upgrade_required", 409)
                if (
                    is_pick_dir_task
                    and (_version_tuple(dev.client_version) or ()) < BRIDGE_PICK_DIR_MIN_VERSION
                ):
                    job_query.clear()
                    raise DataBridgeError("bridge_upgrade_required", 409)
                if total_pending >= BRIDGE_MAX_PENDING_PER_USER:
                    job_query.clear()
                    raise DataBridgeError("local_data_bridge_busy", 429)
            selected_client_id = dev.client_id
            executed_by = dev.execution_identity()
            job = _PendingJob(
                job_id=job_id,
                query=job_query,
                future=future,
                authorize=authorize,
                ephemeral_secret=ephemeral_secret or capability == "config.save",
            )
            dev.queue.append(job)
            dev.wakeup.set()

        try:
            return await asyncio.wait_for(future, timeout=bounded_timeout), executed_by
        except TimeoutError as exc:
            async with self._lock:
                state = self._users.get(user_id)
                cur = state.devices.get(selected_client_id) if state is not None else None
                if cur is not None:
                    removed = cur.in_flight.pop(job_id, None)
                    if removed is not None:
                        removed.wipe_secret()
                    remaining: deque[_PendingJob] = deque()
                    for item in cur.queue:
                        if item.job_id == job_id:
                            item.wipe_secret()
                        else:
                            remaining.append(item)
                    cur.queue = remaining
            job.wipe_secret()
            log.warning("local_data_bridge_timeout", capability=capability)
            raise DataBridgeError("local_data_bridge_timeout", 504) from exc
        except asyncio.CancelledError:
            async with self._lock:
                state = self._users.get(user_id)
                cur = state.devices.get(selected_client_id) if state is not None else None
                if cur is not None:
                    removed = cur.in_flight.pop(job_id, None)
                    if removed is not None:
                        removed.wipe_secret()
                    remaining_cancel: deque[_PendingJob] = deque()
                    for item in cur.queue:
                        if item.job_id == job_id:
                            item.wipe_secret()
                        else:
                            remaining_cancel.append(item)
                    cur.queue = remaining_cancel
            job.wipe_secret()
            raise
        finally:
            job.wipe_secret()

    async def dispatch_to_devices(
        self,
        user_id: str,
        query: dict[str, Any],
        *,
        target_client_id: str | None = None,
        broadcast: bool = False,
        timeout: float = 20.0,
        ephemeral_secret: bool = False,
    ) -> dict[str, Any]:
        """Dispatch a control task to one target device or fan out to all live devices."""
        if not broadcast or target_client_id:
            result, executed_by = await self.dispatch_with_device(
                user_id,
                query,
                timeout=timeout,
                target_client_id=target_client_id,
                ephemeral_secret=ephemeral_secret,
            )
            return {
                "result": result,
                "executed_by": executed_by,
                "synced_devices": [executed_by],
                "failed_devices": [],
            }
        async with self._lock:
            state = self._users.get(user_id)
            now_mono = time.monotonic()
            if state is not None:
                self._prune_expired_unlocked(state, now_mono)
            live = state.live_devices(now_mono) if state is not None else []
            targets = [(dev.client_id, dev.execution_identity()) for dev in live]
        if not targets:
            raise DataBridgeError("local_data_bridge_offline", 409)

        async def _run_one(cid: str, identity: dict[str, str]) -> dict[str, Any]:
            local_copy = dict(query)
            try:
                res, exec_by = await self.dispatch_with_device(
                    user_id,
                    local_copy,
                    timeout=timeout,
                    target_client_id=cid,
                    ephemeral_secret=ephemeral_secret,
                )
                return {"ok": True, "result": res, "executed_by": exec_by}
            except DataBridgeError as exc:
                return {
                    "ok": False,
                    "error_code": exc.code,
                    "status": exc.status,
                    "executed_by": identity,
                }
            finally:
                local_copy.clear()

        outcomes = await asyncio.gather(*(_run_one(cid, ident) for cid, ident in targets))
        synced = [item["executed_by"] for item in outcomes if item["ok"]]
        failed = [
            {"device": item["executed_by"], "error_code": item["error_code"]}
            for item in outcomes
            if not item["ok"]
        ]
        first_ok = next((item for item in outcomes if item["ok"]), None)
        if first_ok is None:
            first_err = outcomes[0]
            raise DataBridgeError(
                str(first_err.get("error_code") or "local_data_bridge_error"),
                int(first_err.get("status") or 502),
            )
        return {
            "result": first_ok["result"],
            "executed_by": first_ok["executed_by"],
            "synced_devices": synced,
            "failed_devices": failed,
        }

    async def call_reports_task(
        self,
        user_id: str,
        task_kind: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float = BRIDGE_QUERY_TIMEOUT_SECONDS,
        target_client_id: str | None = None,
    ) -> dict[str, Any]:
        if task_kind not in {"reports.list", "reports.read"}:
            raise DataBridgeError("invalid_bridge_query", 400)
        if payload is not None and not isinstance(payload, dict):
            raise DataBridgeError("invalid_bridge_query", 400)
        async with self._lock:
            state = self._users.get(user_id)
            if state is None:
                raise DataBridgeError(
                    "bridge_device_offline" if target_client_id else "local_data_bridge_offline",
                    409,
                )
            now_mono = time.monotonic()
            self._prune_expired_unlocked(state, now_mono)
            try:
                self._select_device_unlocked(
                    state,
                    {"capability": task_kind},
                    target_client_id=target_client_id,
                    require_reports=True,
                    now_monotonic=now_mono,
                )
            except DataBridgeError as exc:
                mapped_status = LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status)
                raise DataBridgeError(exc.code, mapped_status) from exc
        query: dict[str, Any] = {
            "capability": task_kind,
            "task": task_kind,
            "parameters": dict(payload or {}),
            **dict(payload or {}),
        }
        try:
            result, executed_by = await self.dispatch_with_device(
                user_id, query, timeout=timeout, target_client_id=target_client_id
            )
            if isinstance(result, dict):
                return {**result, "executed_by": executed_by}
            return result
        except DataBridgeError as exc:
            mapped_status = LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status)
            if mapped_status != exc.status:
                raise DataBridgeError(exc.code, mapped_status) from exc
            raise


_BUNDLE_CJPY_REL = Path("vendor/cjpy/0.5.2/cjpy-0.5.2-py3-none-any.whl")
_BUNDLE_SCRIPT_REL = Path("scripts/rwb_data_bridge.py")


def _safe_repo_bytes(root: Path, rel: Path, *, max_bytes: int = 2 * 1024 * 1024) -> bytes | None:
    path = root / rel
    if not path.exists() or path.is_symlink() or not path.is_file():
        return None
    resolved = path.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError:
        return None
    if resolved.stat().st_size > max_bytes:
        return None
    return resolved.read_bytes()


def build_client_bundle_zip(
    base_url: str,
    project_root: Path,
    *,
    preset_token: str | None = None,
) -> bytes:
    """Build a self-contained Windows/macOS local data bridge starter zip."""
    clean_url = base_url.strip().rstrip("/")
    if not re.fullmatch(
        r"https?://[A-Za-z0-9._:-]+(?:/[a-z0-9][a-z0-9_-]{0,31}){0,4}\Z", clean_url
    ):
        raise DataBridgeError("invalid_bridge_base_url", 400)
    clean_token = (
        preset_token.strip()
        if isinstance(preset_token, str)
        and re.fullmatch(r"rwb_pat_[A-Za-z0-9_-]{12,128}\Z", preset_token.strip())
        else None
    )
    script_bytes = _safe_repo_bytes(project_root, _BUNDLE_SCRIPT_REL)
    if script_bytes is None:
        raise DataBridgeError("bridge_bundle_unavailable", 503)
    cjpy_bytes = _safe_repo_bytes(project_root, _BUNDLE_CJPY_REL)

    pip_mirror = "https://pypi.tuna.tsinghua.edu.cn/simple"

    win_bat = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        'cd /d "%~dp0"\r\n'
        f'set "RWB_DEFAULT_URL={clean_url}"\r\n'
        'set "STATE_DIR=%USERPROFILE%\\.rwb-bridge"\r\n'
        'set "ENV_FILE=%USERPROFILE%\\.rwb-bridge.env"\r\n'
        'set "PRESET_ENV=%~dp0.rwb-bridge.preset.env"\r\n'
        'set "PID_FILE=%STATE_DIR%\\bridge.pid"\r\n'
        'set "LOG_FILE=%STATE_DIR%\\bridge.log"\r\n'
        'set "ERR_LOG_FILE=%STATE_DIR%\\bridge.err.log"\r\n'
        'set "BRIDGE_SCRIPT=%~dp0rwb_data_bridge.py"\r\n'
        'set "VENV_DIR=%STATE_DIR%\\venv"\r\n'
        'if not exist "%STATE_DIR%" mkdir "%STATE_DIR%"\r\n'
        "echo ======================================================\r\n"
        "echo   Research Workbench 本机数据源桥接客户端（Windows）\r\n"
        "echo ======================================================\r\n"
        'set "BASE_PY="\r\n'
        'python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1\r\n'
        "if not errorlevel 1 (\r\n"
        '  set "BASE_PY=python"\r\n'
        "  goto have_python\r\n"
        ")\r\n"
        'py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1\r\n'
        "if not errorlevel 1 (\r\n"
        '  set "BASE_PY=py -3"\r\n'
        "  goto have_python\r\n"
        ")\r\n"
        "echo [错误] 未找到可用的 Python 3.10+，请先安装 Python 并勾选 Add to PATH。\r\n"
        "pause\r\n"
        "exit /b 1\r\n"
        ":have_python\r\n"
        'if exist "%PRESET_ENV%" goto apply_preset_env\r\n'
        'if exist "%ENV_FILE%" goto env_ready\r\n'
        "echo.\r\n"
        'echo [首次配置] 凭据仅保存在你本机 "%ENV_FILE%"，不会上传服务器。\r\n'
        "setlocal enabledelayedexpansion\r\n"
        'set /p INPUT_TOKEN="1. 粘贴你在网页账号页生成的个人令牌（rwb_pat_...）: "\r\n'
        "(\r\n"
        "  echo RWB_BRIDGE_URL=%RWB_DEFAULT_URL%\r\n"
        "  echo RWB_BRIDGE_TOKEN=!INPUT_TOKEN!\r\n"
        ') > "%ENV_FILE%"\r\n'
        "endlocal\r\n"
        "goto env_ready\r\n"
        ":apply_preset_env\r\n"
        '%BASE_PY% "%BRIDGE_SCRIPT%" --merge-preset-env "%PRESET_ENV%" "%ENV_FILE%" >nul\r\n'
        "if errorlevel 1 (\r\n"
        '  echo [错误] 同步预设连接配置失败，请检查 "%ENV_FILE%" 权限或链接状态后重试。\r\n'
        "  pause\r\n"
        "  exit /b 1\r\n"
        ")\r\n"
        'echo [配置] 已安全写入/同步连接地址与令牌（保留本机已有数据源配置）: "%ENV_FILE%"\r\n'
        ":env_ready\r\n"
        'if not exist "%VENV_DIR%\\Scripts\\python.exe" (\r\n'
        "  echo [初始化] 创建独立虚拟环境（保留本机 WindPy）...\r\n"
        '  %BASE_PY% -m venv --system-site-packages "%VENV_DIR%"\r\n'
        "  if errorlevel 1 (\r\n"
        "    echo [错误] 创建虚拟环境失败，请检查 Python 安装与磁盘空间。\r\n"
        "    pause\r\n"
        "    exit /b 1\r\n"
        "  )\r\n"
        "  echo [初始化] 自动安装依赖（requests / cjpy / akshare / baostock）...\r\n"
        '  if exist "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl" (\r\n'
        f'    "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q -i {pip_mirror} requests "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl" || "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q requests "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl"\r\n'
        "  ) else (\r\n"
        f'    "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q -i {pip_mirror} requests || "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q requests\r\n'
        "  )\r\n"
        f'  "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q -i {pip_mirror} akshare baostock || "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q akshare baostock || echo [提示] 公开源扩展包安装未完全成功，不影响本机 Wind/天软桥接。\r\n'
        ")\r\n"
        'if exist "%PID_FILE%" (\r\n'
        '  for /f "usebackq delims=" %%P in ("%PID_FILE%") do taskkill /PID %%P /F >nul 2>&1\r\n'
        '  del /f /q "%PID_FILE%" >nul 2>&1\r\n'
        ")\r\n"
        'set "PY_BG=%VENV_DIR%\\Scripts\\pythonw.exe"\r\n'
        'if not exist "%PY_BG%" set "PY_BG=%VENV_DIR%\\Scripts\\python.exe"\r\n'
        "echo [启动] 正在后台启动本机数据源并连接 %RWB_DEFAULT_URL% ...\r\n"
        "powershell -NoProfile -NonInteractive -Command \"$ErrorActionPreference = 'Stop'; $q = [char]34; $p = Start-Process -FilePath $env:PY_BG -ArgumentList @($q + $env:BRIDGE_SCRIPT + $q, '--url', $q + $env:RWB_DEFAULT_URL + $q) -WindowStyle Hidden -RedirectStandardOutput $env:LOG_FILE -RedirectStandardError $env:ERR_LOG_FILE -PassThru; Set-Content -Encoding ASCII -LiteralPath $env:PID_FILE -Value $p.Id; Start-Sleep -Seconds 2; if (-not (Get-Process -Id $p.Id -ErrorAction SilentlyContinue)) { exit 1 }\"\r\n"
        "if errorlevel 1 goto start_failed\r\n"
        "echo [完成] 本机数据源已在后台常驻运行！（关闭此窗口不会断线）\r\n"
        'echo        缓存目录: "%STATE_DIR%\\cache"\r\n'
        'echo        日志文件: "%LOG_FILE%"\r\n'
        "echo        如需停止: 双击同目录 stop-windows.bat\r\n"
        'echo        如需配置天软/Tushare: 编辑 "%ENV_FILE%" 添加 CJ_KEY 或 TUSHARE_TOKEN 后重新运行。\r\n'
        "echo.\r\n"
        "pause\r\n"
        "exit /b 0\r\n"
        ":start_failed\r\n"
        "echo [错误] 本机数据源启动失败或已退出，最近日志如下：\r\n"
        'if exist "%ERR_LOG_FILE%" (\r\n'
        "  echo --- bridge.err.log ---\r\n"
        '  powershell -NoProfile -NonInteractive -Command "Get-Content -LiteralPath $env:ERR_LOG_FILE -Tail 20 -ErrorAction SilentlyContinue"\r\n'
        ")\r\n"
        'if exist "%LOG_FILE%" (\r\n'
        "  echo --- bridge.log ---\r\n"
        '  powershell -NoProfile -NonInteractive -Command "Get-Content -LiteralPath $env:LOG_FILE -Tail 20 -ErrorAction SilentlyContinue"\r\n'
        ")\r\n"
        "echo.\r\n"
        "pause\r\n"
        "exit /b 1\r\n"
    ).encode()

    win_stop = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        'set "PID_FILE=%USERPROFILE%\\.rwb-bridge\\bridge.pid"\r\n'
        'if exist "%PID_FILE%" (\r\n'
        '  for /f "usebackq delims=" %%P in ("%PID_FILE%") do taskkill /PID %%P /F >nul 2>&1\r\n'
        '  del /f /q "%PID_FILE%" >nul 2>&1\r\n'
        "  echo [已停止] Research Workbench 本机数据源已停止。\r\n"
        ") else (\r\n"
        "  echo [提示] 未检测到运行中的本机数据源。\r\n"
        ")\r\n"
        "pause\r\n"
    ).encode()

    mac_py_probe = (
        "find_rwb_python() {\n"
        "  local cand\n"
        "  for cand in \\\n"
        "    /opt/homebrew/bin/python3.12 \\\n"
        "    /opt/homebrew/bin/python3.11 \\\n"
        "    /opt/homebrew/bin/python3.10 \\\n"
        "    /opt/homebrew/bin/python3 \\\n"
        "    /usr/local/bin/python3.12 \\\n"
        "    /usr/local/bin/python3.11 \\\n"
        "    /usr/local/bin/python3.10 \\\n"
        "    /usr/local/bin/python3 \\\n"
        '    "$(command -v python3.12 2>/dev/null || true)" \\\n'
        '    "$(command -v python3.11 2>/dev/null || true)" \\\n'
        '    "$(command -v python3.10 2>/dev/null || true)" \\\n'
        '    "$(command -v python3 2>/dev/null || true)"; do\n'
        '    [ -n "$cand" ] && [ -f "$cand" ] && [ -x "$cand" ] || continue\n'
        '    if [ "$cand" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then\n'
        "      continue\n"
        "    fi\n"
        '    if "$cand" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; then\n'
        '      printf "%s\\n" "$cand"\n'
        "      return 0\n"
        "    fi\n"
        "  done\n"
        "  return 1\n"
        "}\n"
    )

    mac_cmd = (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")"\n'
        f'RWB_DEFAULT_URL="{clean_url}"\n'
        'STATE_DIR="$HOME/.rwb-bridge"\n'
        'ENV_FILE="$HOME/.rwb-bridge.env"\n'
        'PRESET_ENV="$(pwd)/.rwb-bridge.preset.env"\n'
        'PID_FILE="$STATE_DIR/bridge.pid"\n'
        'LOG_FILE="$STATE_DIR/bridge.log"\n'
        'VENV_DIR="$STATE_DIR/venv"\n'
        'mkdir -p "$STATE_DIR"\n'
        'chmod 700 "$STATE_DIR" 2>/dev/null || true\n'
        'echo "======================================================"\n'
        'echo "  Research Workbench 本机数据源桥接客户端 (macOS)"\n'
        'echo "======================================================"\n'
        f"{mac_py_probe}"
        'PY_BIN="$(find_rwb_python || true)"\n'
        'if [ -z "$PY_BIN" ]; then\n'
        '  echo "[错误] 未找到可用的 Python 3.10+（macOS 自带 /usr/bin/python3 通常为 3.9 或未安装命令行工具）。"\n'
        '  echo "       请通过 Homebrew (brew install python@3.12) 或 python.org 安装 Python 3.10+ 后重试。"\n'
        "  exit 1\n"
        "fi\n"
        'if [ -f "$PRESET_ENV" ]; then\n'
        '  if ! "$PY_BIN" "$(pwd)/rwb_data_bridge.py" --merge-preset-env "$PRESET_ENV" "$ENV_FILE" >/dev/null; then\n'
        '    echo "[错误] 同步预设连接配置失败，请检查 $ENV_FILE 权限或是否存在异常符号链接。"\n'
        "    exit 1\n"
        "  fi\n"
        '  echo "[配置] 已安全写入/同步连接地址与令牌（保留本机已有数据源配置）: $ENV_FILE"\n'
        'elif [ ! -e "$ENV_FILE" ] && [ ! -L "$ENV_FILE" ]; then\n'
        '  echo ""\n'
        '  echo "[首次配置] 凭据仅保存在你本机 $ENV_FILE (权限 600)，不会上传服务器。"\n'
        '  read -r -p "1. 粘贴你在网页账号页生成的个人令牌 (rwb_pat_...): " INPUT_TOKEN\n'
        "  umask 077\n"
        "  {\n"
        '    printf "RWB_BRIDGE_URL=%s\\n" "$RWB_DEFAULT_URL"\n'
        '    printf "RWB_BRIDGE_TOKEN=%s\\n" "$INPUT_TOKEN"\n'
        '  } > "$ENV_FILE"\n'
        '  chmod 600 "$ENV_FILE"\n'
        "fi\n"
        'if [ ! -x "$VENV_DIR/bin/python" ]; then\n'
        '  echo "[初始化] 创建独立虚拟环境 (保留本机 WindPy)..."\n'
        '  "$PY_BIN" -m venv --system-site-packages "$VENV_DIR"\n'
        '  echo "[初始化] 自动安装依赖 (requests / cjpy / akshare / baostock)..."\n'
        '  if [ -f "./wheels/cjpy-0.5.2-py3-none-any.whl" ]; then\n'
        f'    "$VENV_DIR/bin/python" -m pip install -q -i {pip_mirror} requests ./wheels/cjpy-0.5.2-py3-none-any.whl || "$VENV_DIR/bin/python" -m pip install -q requests ./wheels/cjpy-0.5.2-py3-none-any.whl\n'
        "  else\n"
        f'    "$VENV_DIR/bin/python" -m pip install -q -i {pip_mirror} requests || "$VENV_DIR/bin/python" -m pip install -q requests\n'
        "  fi\n"
        f'  "$VENV_DIR/bin/python" -m pip install -q -i {pip_mirror} akshare baostock || "$VENV_DIR/bin/python" -m pip install -q akshare baostock || true\n'
        "fi\n"
        'if [ -f "$PID_FILE" ]; then\n'
        '  OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"\n'
        '  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then\n'
        '    kill "$OLD_PID" 2>/dev/null || true\n'
        "    sleep 1\n"
        "  fi\n"
        "fi\n"
        'echo "[启动] 正在后台启动本机数据源并连接 $RWB_DEFAULT_URL ..."\n'
        'nohup "$VENV_DIR/bin/python" "$(pwd)/rwb_data_bridge.py" --url "$RWB_DEFAULT_URL" >> "$LOG_FILE" 2>&1 < /dev/null &\n'
        'NEW_PID="$!"\n'
        'echo "$NEW_PID" > "$PID_FILE"\n'
        "sleep 2\n"
        'if kill -0 "$NEW_PID" 2>/dev/null; then\n'
        '  echo "[完成] 本机数据源已在后台常驻运行 (PID $NEW_PID)，关闭终端窗口不会断线。"\n'
        '  echo "       缓存目录: $STATE_DIR/cache"\n'
        '  echo "       日志文件: $LOG_FILE"\n'
        '  echo "       如需停止: 运行 ./stop-macos.command"\n'
        '  echo "       如需配置天软/Tushare: 编辑 $ENV_FILE 添加 CJ_KEY 或 TUSHARE_TOKEN 后重新运行。"\n'
        "else\n"
        '  echo "[失败] 启动未成功，请查看日志: $LOG_FILE"\n'
        '  tail -n 20 "$LOG_FILE" || true\n'
        "  exit 1\n"
        "fi\n"
    ).encode()

    mac_stop = (
        "#!/bin/bash\n"
        'PID_FILE="$HOME/.rwb-bridge/bridge.pid"\n'
        'if [ -f "$PID_FILE" ]; then\n'
        '  OLD_PID="$(cat "$PID_FILE" 2>/dev/null || true)"\n'
        '  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then\n'
        '    kill "$OLD_PID" 2>/dev/null || true\n'
        '    echo "[已停止] Research Workbench 本机数据源 (PID $OLD_PID) 已停止。"\n'
        "  else\n"
        '    echo "[提示] 进程已不在运行。"\n'
        "  fi\n"
        '  rm -f "$PID_FILE"\n'
        "else\n"
        '  echo "[提示] 未检测到运行中的本机数据源。"\n'
        "fi\n"
    ).encode()

    win_autostart_on = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        'set "PY_BIN=%USERPROFILE%\\.rwb-bridge\\venv\\Scripts\\python.exe"\r\n'
        'if exist "%PY_BIN%" (\r\n'
        '  "%PY_BIN%" "%~dp0rwb_data_bridge.py" --install-autostart\r\n'
        "  goto autostart_on_done\r\n"
        ")\r\n"
        'python -c "import sys" >nul 2>&1 && (\r\n'
        '  python "%~dp0rwb_data_bridge.py" --install-autostart\r\n'
        "  goto autostart_on_done\r\n"
        ")\r\n"
        'py -3 "%~dp0rwb_data_bridge.py" --install-autostart\r\n'
        ":autostart_on_done\r\n"
        "echo [完成] 已开启 Windows 开机自启（无需再手动点击启动）。\r\n"
        "pause\r\n"
    ).encode()

    win_autostart_off = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        'set "PY_BIN=%USERPROFILE%\\.rwb-bridge\\venv\\Scripts\\python.exe"\r\n'
        'if exist "%PY_BIN%" (\r\n'
        '  "%PY_BIN%" "%~dp0rwb_data_bridge.py" --uninstall-autostart\r\n'
        "  goto autostart_off_done\r\n"
        ")\r\n"
        'python -c "import sys" >nul 2>&1 && (\r\n'
        '  python "%~dp0rwb_data_bridge.py" --uninstall-autostart\r\n'
        "  goto autostart_off_done\r\n"
        ")\r\n"
        'py -3 "%~dp0rwb_data_bridge.py" --uninstall-autostart\r\n'
        ":autostart_off_done\r\n"
        "echo [完成] 已取消 Windows 开机自启。\r\n"
        "pause\r\n"
    ).encode()

    mac_autostart_on = (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")"\n'
        f"{mac_py_probe}"
        'PY_BIN="$HOME/.rwb-bridge/venv/bin/python"\n'
        'if [ ! -x "$PY_BIN" ]; then\n'
        '  PY_BIN="$(find_rwb_python || true)"\n'
        "fi\n"
        'if [ -z "$PY_BIN" ]; then\n'
        '  echo "[错误] 未找到可用的 Python 3.10+，请先运行 start-macos.command 或通过 Homebrew 安装 Python 3.10+。"\n'
        "  exit 1\n"
        "fi\n"
        '"$PY_BIN" "$(pwd)/rwb_data_bridge.py" --install-autostart\n'
        'echo "[完成] 已开启 macOS 开机自启 (LaunchAgent)，重启电脑后自动静默连接。"\n'
    ).encode()

    mac_autostart_off = (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")"\n'
        f"{mac_py_probe}"
        'PY_BIN="$HOME/.rwb-bridge/venv/bin/python"\n'
        'if [ ! -x "$PY_BIN" ]; then\n'
        '  PY_BIN="$(find_rwb_python || true)"\n'
        "fi\n"
        'if [ -z "$PY_BIN" ]; then\n'
        '  echo "[错误] 未找到可用的 Python 3.10+，无法执行取消自启脚本。"\n'
        "  exit 1\n"
        "fi\n"
        '"$PY_BIN" "$(pwd)/rwb_data_bridge.py" --uninstall-autostart\n'
        'echo "[完成] 已取消 macOS 开机自启。"\n'
    ).encode()

    readme = (
        f"Research Workbench 本机数据源桥接客户端 (v{BRIDGE_LATEST_VERSION})\n"
        "========================================\n\n"
        f"预设服务器地址：{clean_url}\n\n"
        "使用步骤：\n"
        "1. 如需使用 Wind，请先在本机打开并登录你自己的 Wind 终端。\n"
        "2. 双击启动（已内置你的专属令牌与服务器地址，免手动粘贴）：\n"
        "   - Windows：双击 start-windows.bat（停止：stop-windows.bat；开机自启：enable-autostart-windows.bat / disable-autostart-windows.bat）\n"
        "   - macOS：右键「打开」start-macos.command，或直接用网页提供的一键终端命令（停止：stop-macos.command；开机自启：enable-autostart-macos.command / disable-autostart-macos.command）\n"
        "3. 首次运行会自动安装随包内置的 cjpy（天软）及公开源包 akshare / baostock，随后转入后台常驻运行（关闭终端窗口不会断线）。\n"
        "4. 行情与财报查询缓存保存在你本机 ~/.rwb-bridge/cache（默认上限 2 GB 自动淘汰），可在网页「设置 -> 数据源」一键清空或诊断各源状态。\n"
        "5. 如需启用天软 / Tushare / 本机研报目录或多设备角色，在本机 ~/.rwb-bridge.env 中追加 CJ_KEY / TUSHARE_TOKEN / RWB_BRIDGE_REPORTS_DIR / RWB_BRIDGE_DEVICE_NAME / RWB_BRIDGE_DEVICE_ROLE 后重启即可。\n"
    ).encode()

    mac_update, win_update = build_update_scripts(mac_py_probe)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("rwb-local-data-bridge/rwb_data_bridge.py", script_bytes)
        zf.writestr("rwb-local-data-bridge/start-windows.bat", win_bat)
        zf.writestr("rwb-local-data-bridge/stop-windows.bat", win_stop)
        zf.writestr("rwb-local-data-bridge/update-windows.bat", win_update)
        zf.writestr("rwb-local-data-bridge/enable-autostart-windows.bat", win_autostart_on)
        zf.writestr("rwb-local-data-bridge/disable-autostart-windows.bat", win_autostart_off)
        for name, content in (
            ("rwb-local-data-bridge/start-macos.command", mac_cmd),
            ("rwb-local-data-bridge/stop-macos.command", mac_stop),
            ("rwb-local-data-bridge/update-macos.command", mac_update),
            ("rwb-local-data-bridge/enable-autostart-macos.command", mac_autostart_on),
            ("rwb-local-data-bridge/disable-autostart-macos.command", mac_autostart_off),
        ):
            info_mac = zipfile.ZipInfo(name)
            info_mac.create_system = 3
            info_mac.external_attr = 0o100755 << 16
            zf.writestr(info_mac, content)
        zf.writestr("rwb-local-data-bridge/README.txt", readme)
        if clean_token is not None:
            preset_bytes = (
                f"RWB_BRIDGE_URL={clean_url}\nRWB_BRIDGE_TOKEN={clean_token}\n"
            ).encode()
            info_env = zipfile.ZipInfo("rwb-local-data-bridge/.rwb-bridge.preset.env")
            info_env.create_system = 3
            info_env.external_attr = 0o100600 << 16
            zf.writestr(info_env, preset_bytes)
        if cjpy_bytes is not None:
            zf.writestr("rwb-local-data-bridge/wheels/cjpy-0.5.2-py3-none-any.whl", cjpy_bytes)
    return buf.getvalue()


class _NullExistsPath:
    def __init__(self, present: bool) -> None:
        self._present = present

    def exists(self) -> bool:
        return self._present


class _RemoteBridgeConnectionView:
    """In-memory connection status view backed ONLY by a user's own online bridge."""

    def __init__(self, remote_configs: dict[str, dict[str, Any]] | None = None) -> None:
        from ..datahub.connections import SOURCE_ALIASES, SUPPORTED_CONFIGURATION_SOURCES

        self._aliases = SOURCE_ALIASES
        self._supported = SUPPORTED_CONFIGURATION_SOURCES
        self._statuses: dict[str, dict[str, Any]] = {}
        raw = remote_configs if isinstance(remote_configs, dict) else {}
        for canonical in self._supported:
            item = raw.get(canonical)
            if isinstance(item, dict):
                normalized = {
                    "configured": bool(item.get("configured")),
                    "secret_configured": bool(item.get("secret_configured")),
                    "storage": str(item.get("storage") or "local_bridge"),
                }
                for key in (
                    "label",
                    "host",
                    "port",
                    "user",
                    "charset",
                    "tls_mode",
                    "preferred_adapter",
                    "accounts",
                    "updated_at",
                ):
                    if key in item:
                        normalized[key] = item[key]
                self._statuses[canonical] = normalized
            else:
                self._statuses[canonical] = {
                    "configured": False,
                    "secret_configured": False,
                    "storage": "local_bridge",
                }
        for alias, canonical in self._aliases.items():
            self._statuses[alias] = dict(self._statuses[canonical])

    def statuses(self) -> dict[str, dict[str, Any]]:
        return {key: dict(value) for key, value in self._statuses.items()}

    def _path(self, canonical: str) -> _NullExistsPath:
        item = self._statuses.get(canonical) or {}
        return _NullExistsPath(bool(item.get("configured")))

    @staticmethod
    def migration_preview() -> dict[str, Any]:
        return {"available": False, "conflicts": [], "targets": []}


def build_unified_bridge_catalog(
    bridge_status: dict[str, Any],
    *,
    remote_configs: dict[str, dict[str, Any]] | None = None,
    active_client_id: str | None = None,
    upgrade_required: bool = False,
) -> dict[str, Any]:
    """Project the full 11-commercial + 52-public catalog strictly from a user's local bridge."""
    from ..datahub.catalog import build_catalog
    from ..datahub.connection_center import build_connection_center
    from ..datahub.connections import canonical_source_id

    connected = bool(bridge_status.get("connected"))
    devices = bridge_status.get("devices") if isinstance(bridge_status.get("devices"), list) else []
    selected_device = None
    if active_client_id:
        selected_device = next(
            (d for d in devices if isinstance(d, dict) and d.get("client_id") == active_client_id),
            None,
        )
    if selected_device is None and devices:
        selected_device = devices[0] if isinstance(devices[0], dict) else None
    ready_sources = set(
        (selected_device.get("sources") if isinstance(selected_device, dict) else None)
        or bridge_status.get("sources")
        or []
    )

    view = _RemoteBridgeConnectionView(remote_configs if connected else {})
    catalog = build_catalog(
        environ={},
        connection_statuses=view.statuses(),
        local_bridge_only=False,
    )
    center = build_connection_center(catalog, view)
    statuses = view.statuses()

    selected_platform = (
        str(selected_device.get("host_platform") or selected_device.get("platform") or "")
        .strip()
        .lower()
        if isinstance(selected_device, dict)
        else ""
    )
    center["platform"] = {
        "os": selected_platform or ("offline" if not connected else "unknown"),
        "wind_client_available": connected and "wind" in ready_sources,
        "excel_available": False,
        "ifind_available": connected and "ext_ths" in ready_sources,
        "execution_mode": "local_bridge",
    }

    for source in center.get("sources", []):
        source_id = str(source.get("id") or "")
        canonical = canonical_source_id(source_id)
        auth_kind = str(source.get("auth_kind") or "none")
        remote_item = statuses.get(canonical, {})
        source["execution_mode"] = "local_bridge"
        source["storage"] = "local_bridge"
        is_not_delivered = (
            source.get("integration_completed") is False or source.get("bucket") == "not_delivered"
        )
        # Never leak server-host dependency detection (e.g. xlwings/cjpy/pymysql/akshare).
        source["warnings"] = []
        if is_not_delivered:
            source["callable"] = False
            source["configured"] = False
            source["secret_configured"] = False
            source["execution_verified"] = False
            source["probe_status"] = "unconfigured"
            source["error_code"] = None
            continue
        if auth_kind == "none":
            if connected:
                is_ready = source_id in ready_sources
                source["callable"] = is_ready
                source["bucket"] = "available" if is_ready else "needs_setup"
                source["probe_status"] = "healthy" if is_ready else "degraded"
                source["execution_verified"] = is_ready
                source["error_code"] = None if is_ready else "local_bridge_adapter_unavailable"
            else:
                source["callable"] = False
                source["bucket"] = "needs_setup"
                source["probe_status"] = "unavailable"
                source["execution_verified"] = False
                source["error_code"] = "local_data_bridge_offline"
        else:
            wind_live = source_id == "wind" and connected and "wind" in ready_sources
            configured = bool(remote_item.get("configured")) or wind_live
            secret_configured = bool(remote_item.get("secret_configured"))
            source["configured"] = configured
            source["secret_configured"] = secret_configured
            if not connected:
                source["callable"] = False
                source["bucket"] = "needs_setup"
                source["probe_status"] = "unavailable"
                source["execution_verified"] = False
                source["error_code"] = "local_data_bridge_offline"
            elif wind_live or (
                configured and (source_id in ready_sources or canonical in ready_sources)
            ):
                source["callable"] = True
                source["bucket"] = "available"
                source["probe_status"] = "healthy"
                source["execution_verified"] = True
                source["error_code"] = None
            elif configured:
                source["callable"] = False
                source["bucket"] = "needs_setup"
                source["probe_status"] = "degraded"
                source["execution_verified"] = False
                source["error_code"] = None
            else:
                source["callable"] = False
                source["bucket"] = "needs_setup"
                source["probe_status"] = "unconfigured"
                source["execution_verified"] = False
                source["error_code"] = None

    center["bridge"] = bridge_status
    center["active_client_id"] = (
        selected_device.get("client_id")
        if isinstance(selected_device, dict)
        else bridge_status.get("primary_client_id")
    )
    center["upgrade_required"] = bool(upgrade_required)
    center["zero_server_secret"] = True
    return center
