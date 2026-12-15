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

log = get_logger(__name__)

BRIDGE_HEARTBEAT_TTL_SECONDS = 45.0
BRIDGE_POLL_WAIT_MAX_SECONDS = 25.0
BRIDGE_QUERY_TIMEOUT_SECONDS = 25.0
BRIDGE_MAX_PENDING_PER_USER = 4
PERSONAL_LIMIT_PER_MINUTE = 10
BRIDGE_MAX_SOURCES = 128
BRIDGE_MAX_PAYLOAD_BYTES = 24 * 1024 * 1024

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,80}\Z", re.ASCII)
_SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z", re.ASCII)
_PLATFORM_ALLOWED = frozenset({"darwin", "windows", "linux"})
_MODE_ALLOWED = frozenset({"rwb", "standalone"})
LOCAL_REPORTS_ERROR_STATUS: dict[str, int] = {
    "local_data_bridge_offline": 409,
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


BRIDGE_LATEST_VERSION = "2.3.0"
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
    return tuple(int(part) for part in value.split("."))


def _is_update_available(client_version: str | None) -> bool:
    if not client_version:
        return True
    cur = _version_tuple(client_version)
    latest = _version_tuple(BRIDGE_LATEST_VERSION)
    if cur is None or latest is None:
        return False
    return cur < latest


@dataclass
class _UserBridgeState:
    user_id: str
    client_id: str = ""
    grant_id: str = ""
    generation: object = field(default_factory=object)
    client_version: str | None = None
    host_platform: str = "darwin"
    mode: str = "standalone"
    sources: tuple[str, ...] = ()
    cache_stats: dict[str, int] | None = None
    reports_mounted: bool = False
    reports_root_name: str | None = None
    last_seen_monotonic: float = 0.0
    last_seen_epoch: float = 0.0
    connected: bool = False
    queue: deque[_PendingJob] = field(default_factory=deque)
    in_flight: dict[str, _PendingJob] = field(default_factory=dict)
    wakeup: asyncio.Event = field(default_factory=asyncio.Event)
    # Per user, across device changes. Never store symbols, tokens or result data here.
    personal_starts: deque[float] = field(
        default_factory=lambda: deque(maxlen=PERSONAL_LIMIT_PER_MINUTE)
    )

    def is_live(self, now_monotonic: float | None = None) -> bool:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        return (
            self.connected
            and bool(self.client_id)
            and (now - self.last_seen_monotonic) <= BRIDGE_HEARTBEAT_TTL_SECONDS
        )

    def public_status(self, now_monotonic: float | None = None) -> dict[str, Any]:
        live = self.is_live(now_monotonic)
        mounted = bool(self.reports_mounted) if live else False
        version = self.client_version if live else None
        return {
            "connected": live,
            "client_id": self.client_id if live else None,
            "client_version": version,
            "latest_version": BRIDGE_LATEST_VERSION,
            "update_available": _is_update_available(version) if live else False,
            "host_platform": self.host_platform if live else None,
            "mode": self.mode if live else None,
            "sources": list(self.sources) if live else [],
            "cache_stats": dict(self.cache_stats) if live and self.cache_stats else None,
            "reports_mounted": mounted,
            "reports_root_name": self.reports_root_name if mounted else None,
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
                    "client_version": None,
                    "latest_version": BRIDGE_LATEST_VERSION,
                    "update_available": False,
                    "host_platform": None,
                    "mode": None,
                    "sources": [],
                    "cache_stats": None,
                    "reports_mounted": False,
                    "reports_root_name": None,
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
        cache_stats: dict[str, Any] | None = None,
        reports_mounted: bool = False,
        reports_root_name: str | None = None,
        client_version: str | None = None,
        grant_id: str = "",
    ) -> dict[str, Any] | None:
        clean_client = _validate_client_id(client_id)
        clean_platform = _validate_platform(host_platform)
        clean_mode = _validate_mode(mode)
        clean_sources = _validate_sources(sources)
        clean_cache = _sanitize_cache_stats(cache_stats)
        clean_version = _validate_client_version(client_version)
        mounted_flag = bool(reports_mounted)
        clean_reports_root = (
            _validate_reports_root_name(reports_root_name) if mounted_flag else None
        )
        bounded_wait = max(0.0, min(float(wait_seconds), BRIDGE_POLL_WAIT_MAX_SECONDS))

        async with self._lock:
            state = self._state_unlocked(user_id)
            if state.client_id and (
                not state.is_live()
                or state.client_id != clean_client
                or state.grant_id != grant_id
                or state.client_version != clean_version
                or ("wind" in state.sources and "wind" not in clean_sources)
            ):
                self._fail_all_unlocked(state, "local_data_bridge_reconnected")
                state.wakeup.set()
                state.wakeup = asyncio.Event()
                state.generation = object()
            generation = state.generation
            state.grant_id = grant_id
            state.client_id = clean_client
            state.client_version = clean_version
            state.host_platform = clean_platform
            state.mode = clean_mode
            state.sources = clean_sources
            state.reports_mounted = mounted_flag
            state.reports_root_name = clean_reports_root
            if clean_cache is not None:
                state.cache_stats = clean_cache
            state.connected = True
            state.last_seen_monotonic = time.monotonic()
            state.last_seen_epoch = time.time()
            job = self._pop_live_job_unlocked(state)
            event = state.wakeup
            if job is None:
                event.clear()

        if job is not None:
            return await self._handoff(state, job)
        if bounded_wait <= 0:
            return None
        try:
            await asyncio.wait_for(event.wait(), timeout=bounded_wait)
        except TimeoutError:
            async with self._lock:
                state = self._users.get(user_id)
                if state is not None and state.generation is generation and state.connected:
                    state.last_seen_monotonic = time.monotonic()
                    state.last_seen_epoch = time.time()
            return None

        async with self._lock:
            state = self._users.get(user_id)
            if state is None or not state.connected or state.generation is not generation:
                return None
            state.last_seen_monotonic = time.monotonic()
            state.last_seen_epoch = time.time()
            job = self._pop_live_job_unlocked(state)
            if job is None:
                return None
        return await self._handoff(state, job)

    async def _handoff(self, state: _UserBridgeState, job: _PendingJob) -> dict[str, Any] | None:
        if job.authorize is not None:
            # Do not hold the shared broker lock during session/token database reads.
            try:
                await job.authorize()
            except DataBridgeError as exc:
                state.in_flight.pop(job.job_id, None)
                if not job.future.done():
                    job.future.set_exception(DataBridgeError(exc.code, exc.status))
                return None
            if job.future.done() or state.in_flight.get(job.job_id) is not job:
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

    async def confirm(self, user_id: str, *, client_id: str, grant_id: str, job_id: str) -> None:
        """Authorize one vendor call for a claimed job, without replaying lost acks."""
        clean_client = _validate_client_id(client_id)
        async with self._lock:
            state = self._users.get(user_id)
            if state is None or state.client_id != clean_client or state.grant_id != grant_id:
                raise DataBridgeError("bridge_job_not_found", 404)
            job = state.in_flight.get(job_id)
            if job is None or job.authorize is None or job.confirmed or job.future.done():
                raise DataBridgeError("bridge_job_not_found", 404)
            generation = state.generation

        # Session and PAT checks may suspend. Cancellation and replacement must win.
        try:
            await job.authorize()
        except DataBridgeError as exc:
            if not job.future.done():
                state.in_flight.pop(job_id, None)
                job.future.set_exception(DataBridgeError(exc.code, exc.status))
            raise
        async with self._lock:
            if (
                state.generation is not generation
                or state.in_flight.get(job_id) is not job
                or job.confirmed
                or job.future.done()
            ):
                raise DataBridgeError("bridge_job_not_found", 404)
            job.confirmed = True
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
            if state is None or state.client_id != clean_client or state.grant_id != grant_id:
                raise DataBridgeError("bridge_job_not_found", 404)
            state.last_seen_monotonic = time.monotonic()
            state.last_seen_epoch = time.time()
            job = state.in_flight.get(job_id)
            if (
                job is None
                or job.future.done()
                or (job.authorize is not None and not job.confirmed)
            ):
                raise DataBridgeError("bridge_job_not_found", 404)
            del state.in_flight[job_id]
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
            state.reports_mounted = False
            state.reports_root_name = None
            state.wakeup.set()
            self._fail_all_unlocked(state, "local_data_bridge_offline")
            log.info("local_data_bridge_disconnected")

    def personal_binding(self, user_id: str) -> tuple[str, object]:
        """Read a connection identity on the broker event loop, never a bearer secret."""
        state = self._users.get(user_id)
        if state is None or not state.is_live():
            raise DataBridgeError("local_data_bridge_offline", 503)
        if not state.grant_id or (_version_tuple(state.client_version) or ()) < (2, 3):
            raise DataBridgeError("bridge_upgrade_required", 409)
        if "wind" not in state.sources:
            raise DataBridgeError("source_unavailable", 503)
        return state.grant_id, state.generation

    async def dispatch(
        self,
        user_id: str,
        query: dict[str, Any],
        *,
        timeout: float = BRIDGE_QUERY_TIMEOUT_SECONDS,
        authorize: Callable[[], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(query, dict) or not isinstance(query.get("capability"), str):
            raise DataBridgeError("invalid_bridge_query", 400)
        personal = "personal_valuation" in (query.get("capability"), query.get("task"))
        if personal != (authorize is not None):
            raise DataBridgeError("permission_denied", 403)
        if authorize is not None:
            await authorize()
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
            if personal:
                self.personal_binding(user_id)
                if any(
                    item.authorize is not None for item in (*state.queue, *state.in_flight.values())
                ):
                    raise DataBridgeError("local_data_bridge_busy", 429)
                starts = state.personal_starts
                if len(starts) >= PERSONAL_LIMIT_PER_MINUTE and time.monotonic() - starts[0] < 60:
                    raise DataBridgeError("rate_limited", 429)
            job = _PendingJob(job_id=job_id, query=query, future=future, authorize=authorize)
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

    async def call_reports_task(
        self,
        user_id: str,
        task_kind: str,
        payload: dict[str, Any] | None = None,
        *,
        timeout: float = BRIDGE_QUERY_TIMEOUT_SECONDS,
    ) -> dict[str, Any]:
        if task_kind not in {"reports.list", "reports.read"}:
            raise DataBridgeError("invalid_bridge_query", 400)
        if payload is not None and not isinstance(payload, dict):
            raise DataBridgeError("invalid_bridge_query", 400)
        async with self._lock:
            state = self._users.get(user_id)
            if state is None or not state.is_live():
                if state is not None and state.connected:
                    state.connected = False
                    self._fail_all_unlocked(state, "local_data_bridge_offline")
                raise DataBridgeError("local_data_bridge_offline", 409)
            if not state.reports_mounted:
                raise DataBridgeError("reports_dir_not_mounted", 400)
        query: dict[str, Any] = {
            "capability": task_kind,
            "task": task_kind,
            "parameters": dict(payload or {}),
            **dict(payload or {}),
        }
        try:
            return await self.dispatch(user_id, query, timeout=timeout)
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
        "setlocal enabledelayedexpansion\r\n"
        'cd /d "%~dp0"\r\n'
        f'set "RWB_DEFAULT_URL={clean_url}"\r\n'
        'set "STATE_DIR=%USERPROFILE%\\.rwb-bridge"\r\n'
        'set "ENV_FILE=%USERPROFILE%\\.rwb-bridge.env"\r\n'
        'set "PRESET_ENV=%~dp0.rwb-bridge.preset.env"\r\n'
        'set "PID_FILE=%STATE_DIR%\\bridge.pid"\r\n'
        'set "LOG_FILE=%STATE_DIR%\\bridge.log"\r\n'
        'set "VENV_DIR=%STATE_DIR%\\venv"\r\n'
        'if not exist "%STATE_DIR%" mkdir "%STATE_DIR%"\r\n'
        "echo ======================================================\r\n"
        "echo   Research Workbench 本机数据源桥接客户端 (Windows)\r\n"
        "echo ======================================================\r\n"
        "where python >nul 2>&1 || (\r\n"
        "  echo [错误] 未找到 python，请先安装 Python 3.10+ 并勾选 Add to PATH。\r\n"
        "  pause\r\n"
        "  exit /b 1\r\n"
        ")\r\n"
        'if not exist "%ENV_FILE%" (\r\n'
        '  if exist "%PRESET_ENV%" (\r\n'
        '    copy /y "%PRESET_ENV%" "%ENV_FILE%" >nul\r\n'
        "    echo [配置] 已自动写入本机专属连接配置: %ENV_FILE%\r\n"
        "  ) else (\r\n"
        "    echo.\r\n"
        "    echo [首次配置] 凭据仅保存在你本机 %ENV_FILE%，不会上传服务器。\r\n"
        '    set /p INPUT_TOKEN="1. 粘贴你在网页账号页生成的个人令牌 (rwb_pat_...): "\r\n'
        "    (\r\n"
        "      echo RWB_BRIDGE_URL=%RWB_DEFAULT_URL%\r\n"
        "      echo RWB_BRIDGE_TOKEN=!INPUT_TOKEN!\r\n"
        '    ) > "%ENV_FILE%"\r\n'
        "  )\r\n"
        ")\r\n"
        'if not exist "%VENV_DIR%\\Scripts\\python.exe" (\r\n'
        "  echo [初始化] 创建独立虚拟环境 (保留本机 WindPy)...\r\n"
        '  python -m venv --system-site-packages "%VENV_DIR%"\r\n'
        "  echo [初始化] 自动安装依赖 (requests / cjpy / akshare / baostock)...\r\n"
        '  if exist "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl" (\r\n'
        f'    "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q -i {pip_mirror} requests "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl" || "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q requests "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl"\r\n'
        "  ) else (\r\n"
        f'    "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q -i {pip_mirror} requests || "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q requests\r\n'
        "  )\r\n"
        f'  "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q -i {pip_mirror} akshare baostock || "%VENV_DIR%\\Scripts\\python.exe" -m pip install -q akshare baostock\r\n'
        ")\r\n"
        'if exist "%PID_FILE%" (\r\n'
        '  for /f "usebackq delims=" %%P in ("%PID_FILE%") do taskkill /PID %%P /F >nul 2>&1\r\n'
        ")\r\n"
        'set "PY_BG=%VENV_DIR%\\Scripts\\pythonw.exe"\r\n'
        'if not exist "%PY_BG%" set "PY_BG=%VENV_DIR%\\Scripts\\python.exe"\r\n'
        "echo [启动] 正在后台启动本机数据源并连接 %RWB_DEFAULT_URL% ...\r\n"
        "powershell -NoProfile -Command \"$p = Start-Process -FilePath '%PY_BG%' -ArgumentList '\"%~dp0rwb_data_bridge.py\" --url \"%RWB_DEFAULT_URL%\"', '' -WindowStyle Hidden -RedirectStandardOutput '%LOG_FILE%' -RedirectStandardError '%STATE_DIR%\\bridge.err.log' -PassThru; Set-Content -Encoding ASCII '%PID_FILE%' $p.Id\"\r\n"
        "timeout /t 2 /nobreak >nul\r\n"
        "echo [完成] 本机数据源已在后台常驻运行！(关闭此窗口不会断线)\r\n"
        "echo        缓存目录: %STATE_DIR%\\cache\r\n"
        "echo        日志文件: %LOG_FILE%\r\n"
        "echo        如需停止: 双击同目录 stop-windows.bat\r\n"
        "echo        如需配置天软/Tushare: 编辑 %ENV_FILE% 添加 CJ_KEY 或 TUSHARE_TOKEN 后重新运行。\r\n"
        "echo.\r\n"
        "pause\r\n"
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
        'echo "======================================================"\n'
        'echo "  Research Workbench 本机数据源桥接客户端 (macOS)"\n'
        'echo "======================================================"\n'
        'PY_BIN="$(command -v python3 || true)"\n'
        'if [ -z "$PY_BIN" ]; then\n'
        '  echo "[错误] 未找到 python3，请先安装 Python 3.10+。"\n'
        "  exit 1\n"
        "fi\n"
        'if [ ! -f "$ENV_FILE" ]; then\n'
        '  if [ -f "$PRESET_ENV" ]; then\n'
        "    umask 077\n"
        '    cp "$PRESET_ENV" "$ENV_FILE"\n'
        '    chmod 600 "$ENV_FILE"\n'
        '    echo "[配置] 已自动写入本机专属连接配置: $ENV_FILE"\n'
        "  else\n"
        '    echo ""\n'
        '    echo "[首次配置] 凭据仅保存在你本机 $ENV_FILE (权限 600)，不会上传服务器。"\n'
        '    read -r -p "1. 粘贴你在网页账号页生成的个人令牌 (rwb_pat_...): " INPUT_TOKEN\n'
        "    umask 077\n"
        "    {\n"
        '      printf "RWB_BRIDGE_URL=%s\\n" "$RWB_DEFAULT_URL"\n'
        '      printf "RWB_BRIDGE_TOKEN=%s\\n" "$INPUT_TOKEN"\n'
        '    } > "$ENV_FILE"\n'
        '    chmod 600 "$ENV_FILE"\n'
        "  fi\n"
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
        'if not exist "%PY_BIN%" set "PY_BIN=python"\r\n'
        '"%PY_BIN%" "%~dp0rwb_data_bridge.py" --install-autostart\r\n'
        "echo [完成] 已开启 Windows 开机自启（无需再手动点击启动）。\r\n"
        "pause\r\n"
    ).encode()

    win_autostart_off = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        'set "PY_BIN=%USERPROFILE%\\.rwb-bridge\\venv\\Scripts\\python.exe"\r\n'
        'if not exist "%PY_BIN%" set "PY_BIN=python"\r\n'
        '"%PY_BIN%" "%~dp0rwb_data_bridge.py" --uninstall-autostart\r\n'
        "echo [完成] 已取消 Windows 开机自启。\r\n"
        "pause\r\n"
    ).encode()

    mac_autostart_on = (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")"\n'
        'PY_BIN="$HOME/.rwb-bridge/venv/bin/python"\n'
        '[ -x "$PY_BIN" ] || PY_BIN="$(command -v python3)"\n'
        '"$PY_BIN" "$(pwd)/rwb_data_bridge.py" --install-autostart\n'
        'echo "[完成] 已开启 macOS 开机自启 (LaunchAgent)，重启电脑后自动静默连接。"\n'
    ).encode()

    mac_autostart_off = (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        'cd "$(dirname "$0")"\n'
        'PY_BIN="$HOME/.rwb-bridge/venv/bin/python"\n'
        '[ -x "$PY_BIN" ] || PY_BIN="$(command -v python3)"\n'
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
        "5. 如需启用天软 / Tushare / 本机研报目录，在本机 ~/.rwb-bridge.env 中追加 CJ_KEY / TUSHARE_TOKEN / RWB_BRIDGE_REPORTS_DIR 后重启即可。\n"
    ).encode()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("rwb-local-data-bridge/rwb_data_bridge.py", script_bytes)
        zf.writestr("rwb-local-data-bridge/start-windows.bat", win_bat)
        zf.writestr("rwb-local-data-bridge/stop-windows.bat", win_stop)
        zf.writestr("rwb-local-data-bridge/enable-autostart-windows.bat", win_autostart_on)
        zf.writestr("rwb-local-data-bridge/disable-autostart-windows.bat", win_autostart_off)
        for name, content in (
            ("rwb-local-data-bridge/start-macos.command", mac_cmd),
            ("rwb-local-data-bridge/stop-macos.command", mac_stop),
            ("rwb-local-data-bridge/enable-autostart-macos.command", mac_autostart_on),
            ("rwb-local-data-bridge/disable-autostart-macos.command", mac_autostart_off),
        ):
            info_mac = zipfile.ZipInfo(name)
            info_mac.external_attr = 0o100755 << 16
            zf.writestr(info_mac, content)
        zf.writestr("rwb-local-data-bridge/README.txt", readme)
        if clean_token is not None:
            preset_bytes = (
                f"RWB_BRIDGE_URL={clean_url}\nRWB_BRIDGE_TOKEN={clean_token}\n"
            ).encode()
            info_env = zipfile.ZipInfo("rwb-local-data-bridge/.rwb-bridge.preset.env")
            info_env.external_attr = 0o100600 << 16
            zf.writestr(info_env, preset_bytes)
        if cjpy_bytes is not None:
            zf.writestr("rwb-local-data-bridge/wheels/cjpy-0.5.2-py3-none-any.whl", cjpy_bytes)
    return buf.getvalue()
