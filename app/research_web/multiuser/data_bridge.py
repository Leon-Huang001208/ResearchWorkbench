"""Per-user local DataHub bridge broker hosted by the multiuser gateway.

Each non-primary user runs a lightweight client on their own workstation using
their own credentials, terminals (Wind/Tinysoft/iFinD/etc.) and network IP.
The gateway matches external Bearer-PAT bridge clients to internal tenant
backend callbacks strictly by ``user_id`` without occupying tenant runtime
slots while idle.
"""

from __future__ import annotations

import asyncio
import json
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

BRIDGE_HEARTBEAT_TTL_SECONDS = 45.0
BRIDGE_POLL_WAIT_MAX_SECONDS = 25.0
BRIDGE_QUERY_TIMEOUT_SECONDS = 25.0
BRIDGE_MAX_PENDING_PER_USER = 4
BRIDGE_MAX_SOURCES = 128
BRIDGE_MAX_PAYLOAD_BYTES = 16 * 1024 * 1024

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,80}\Z", re.ASCII)
_SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z", re.ASCII)
_PLATFORM_ALLOWED = frozenset({"darwin", "windows", "linux"})
_MODE_ALLOWED = frozenset({"rwb", "standalone"})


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


@dataclass
class _PendingJob:
    job_id: str
    query: dict[str, Any]
    future: asyncio.Future[dict[str, Any]]
    created_at: float = field(default_factory=time.monotonic)


@dataclass
class _UserBridgeState:
    user_id: str
    client_id: str = ""
    host_platform: str = "darwin"
    mode: str = "standalone"
    sources: tuple[str, ...] = ()
    last_seen_monotonic: float = 0.0
    last_seen_epoch: float = 0.0
    connected: bool = False
    queue: deque[_PendingJob] = field(default_factory=deque)
    in_flight: dict[str, _PendingJob] = field(default_factory=dict)
    wakeup: asyncio.Event = field(default_factory=asyncio.Event)

    def is_live(self, now_monotonic: float | None = None) -> bool:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        return (
            self.connected
            and bool(self.client_id)
            and (now - self.last_seen_monotonic) <= BRIDGE_HEARTBEAT_TTL_SECONDS
        )

    def public_status(self, now_monotonic: float | None = None) -> dict[str, Any]:
        live = self.is_live(now_monotonic)
        return {
            "connected": live,
            "client_id": self.client_id if live else None,
            "host_platform": self.host_platform if live else None,
            "mode": self.mode if live else None,
            "sources": list(self.sources) if live else [],
            "last_seen_at": self.last_seen_epoch if live else None,
        }


class LocalDataBridgeBroker:
    """In-memory per-user long-poll job dispatcher for local workstation DataHubs."""

    def __init__(self) -> None:
        self._users: dict[str, _UserBridgeState] = {}
        self._lock = asyncio.Lock()

    def _state_unlocked(self, user_id: str) -> _UserBridgeState:
        state = self._users.get(user_id)
        if state is None:
            state = _UserBridgeState(user_id=user_id)
            self._users[user_id] = state
        return state

    def _fail_all_unlocked(self, state: _UserBridgeState, code: str) -> None:
        while state.queue:
            job = state.queue.popleft()
            if not job.future.done():
                job.future.set_exception(DataBridgeError(code, 503))
        for job in list(state.in_flight.values()):
            if not job.future.done():
                job.future.set_exception(DataBridgeError(code, 503))
        state.in_flight.clear()

    async def status(self, user_id: str) -> dict[str, Any]:
        async with self._lock:
            state = self._users.get(user_id)
            if state is None:
                return {
                    "connected": False,
                    "client_id": None,
                    "host_platform": None,
                    "mode": None,
                    "sources": [],
                    "last_seen_at": None,
                }
            if state.connected and not state.is_live():
                state.connected = False
                self._fail_all_unlocked(state, "local_data_bridge_offline")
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
    ) -> dict[str, Any] | None:
        clean_client = _validate_client_id(client_id)
        clean_platform = _validate_platform(host_platform)
        clean_mode = _validate_mode(mode)
        clean_sources = _validate_sources(sources)
        bounded_wait = max(0.0, min(float(wait_seconds), BRIDGE_POLL_WAIT_MAX_SECONDS))

        async with self._lock:
            state = self._state_unlocked(user_id)
            if state.client_id and state.client_id != clean_client and state.in_flight:
                # A newly started bridge client replaces an orphaned session.
                self._fail_all_unlocked(state, "local_data_bridge_reconnected")
            state.client_id = clean_client
            state.host_platform = clean_platform
            state.mode = clean_mode
            state.sources = clean_sources
            state.connected = True
            state.last_seen_monotonic = time.monotonic()
            state.last_seen_epoch = time.time()
            job = self._pop_live_job_unlocked(state)
            if job is not None:
                return {"job_id": job.job_id, "query": job.query}
            event = state.wakeup
            event.clear()

        if bounded_wait <= 0:
            return None
        try:
            await asyncio.wait_for(event.wait(), timeout=bounded_wait)
        except TimeoutError:
            async with self._lock:
                state = self._users.get(user_id)
                if state is not None and state.client_id == clean_client and state.connected:
                    state.last_seen_monotonic = time.monotonic()
                    state.last_seen_epoch = time.time()
            return None

        async with self._lock:
            state = self._users.get(user_id)
            if state is None or not state.connected or state.client_id != clean_client:
                return None
            state.last_seen_monotonic = time.monotonic()
            state.last_seen_epoch = time.time()
            job = self._pop_live_job_unlocked(state)
            if job is None:
                return None
            return {"job_id": job.job_id, "query": job.query}

    def _pop_live_job_unlocked(self, state: _UserBridgeState) -> _PendingJob | None:
        while state.queue:
            job = state.queue.popleft()
            if job.future.done():
                continue
            state.in_flight[job.job_id] = job
            return job
        return None

    async def submit_result(
        self,
        user_id: str,
        *,
        client_id: str,
        job_id: str,
        ok: bool,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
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
            if state is None or state.client_id != clean_client:
                raise DataBridgeError("bridge_job_not_found", 404)
            state.last_seen_monotonic = time.monotonic()
            state.last_seen_epoch = time.time()
            job = state.in_flight.pop(job_id, None)
            if job is None:
                raise DataBridgeError("bridge_job_not_found", 404)
            if job.future.done():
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

    async def disconnect(self, user_id: str, *, client_id: str | None = None) -> None:
        if client_id is not None:
            client_id = _validate_client_id(client_id)
        async with self._lock:
            state = self._users.get(user_id)
            if state is None:
                return
            if client_id is not None and state.client_id and state.client_id != client_id:
                return
            state.connected = False
            state.sources = ()
            state.wakeup.set()
            self._fail_all_unlocked(state, "local_data_bridge_offline")
            log.info("local_data_bridge_disconnected")

    async def dispatch(
        self,
        user_id: str,
        query: dict[str, Any],
        *,
        timeout: float = BRIDGE_QUERY_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        if not isinstance(query, dict) or not isinstance(query.get("capability"), str):
            raise DataBridgeError("invalid_bridge_query", 400)
        bounded_timeout = max(1.0, min(float(timeout), 60.0))
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        job_id = secrets.token_urlsafe(18)

        async with self._lock:
            state = self._users.get(user_id)
            if state is None or not state.is_live():
                if state is not None and state.connected:
                    state.connected = False
                    self._fail_all_unlocked(state, "local_data_bridge_offline")
                raise DataBridgeError("local_data_bridge_offline", 503)
            if len(state.queue) + len(state.in_flight) >= BRIDGE_MAX_PENDING_PER_USER:
                raise DataBridgeError("local_data_bridge_busy", 429)
            job = _PendingJob(job_id=job_id, query=query, future=future)
            state.queue.append(job)
            state.wakeup.set()

        try:
            return await asyncio.wait_for(future, timeout=bounded_timeout)
        except TimeoutError as exc:
            async with self._lock:
                state = self._users.get(user_id)
                if state is not None:
                    state.in_flight.pop(job_id, None)
                    state.queue = deque(item for item in state.queue if item.job_id != job_id)
            log.warning("local_data_bridge_timeout", capability=query.get("capability"))
            raise DataBridgeError("local_data_bridge_timeout", 504) from exc
        except asyncio.CancelledError:
            async with self._lock:
                state = self._users.get(user_id)
                if state is not None:
                    state.in_flight.pop(job_id, None)
                    state.queue = deque(item for item in state.queue if item.job_id != job_id)
            raise
