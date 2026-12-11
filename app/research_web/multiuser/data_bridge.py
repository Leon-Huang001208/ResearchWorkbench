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
from dataclasses import dataclass, field
from pathlib import Path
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


def build_client_bundle_zip(base_url: str, project_root: Path) -> bytes:
    """Build a self-contained Windows/macOS local data bridge starter zip."""
    clean_url = base_url.strip().rstrip("/")
    if not re.fullmatch(
        r"https?://[A-Za-z0-9._:-]+(?:/[a-z0-9][a-z0-9_-]{0,31}){0,4}\Z", clean_url
    ):
        raise DataBridgeError("invalid_bridge_base_url", 400)
    script_bytes = _safe_repo_bytes(project_root, _BUNDLE_SCRIPT_REL)
    if script_bytes is None:
        raise DataBridgeError("bridge_bundle_unavailable", 503)
    cjpy_bytes = _safe_repo_bytes(project_root, _BUNDLE_CJPY_REL)

    win_bat = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal enabledelayedexpansion\r\n"
        'cd /d "%~dp0"\r\n'
        f'set "RWB_DEFAULT_URL={clean_url}"\r\n'
        'set "ENV_FILE=%USERPROFILE%\\.rwb-bridge.env"\r\n'
        'set "VENV_DIR=%~dp0.rwb-bridge-venv"\r\n'
        "echo ======================================================\r\n"
        "echo   Research Workbench 本机数据源桥接客户端 (Windows)\r\n"
        "echo ======================================================\r\n"
        "where python >nul 2>&1 || (\r\n"
        "  echo [错误] 未找到 python，请先安装 Python 3.10+ 并勾选 Add to PATH。\r\n"
        "  pause\r\n"
        "  exit /b 1\r\n"
        ")\r\n"
        'if not exist "%ENV_FILE%" (\r\n'
        "  echo.\r\n"
        "  echo [首次配置] 凭据仅保存在你本机 %ENV_FILE%，不会上传服务器。\r\n"
        '  set /p INPUT_TOKEN="1. 粘贴你在网页账号页生成的个人令牌 (rwb_pat_...): "\r\n'
        '  set /p INPUT_CJ="2. 如使用天软，粘贴你的 CJ_KEY (不用请直接回车): "\r\n'
        '  set /p INPUT_TS="3. 如使用 Tushare，粘贴你的 TUSHARE_TOKEN (不用请直接回车): "\r\n'
        "  (\r\n"
        "    echo RWB_BRIDGE_URL=%RWB_DEFAULT_URL%\r\n"
        "    echo RWB_BRIDGE_TOKEN=!INPUT_TOKEN!\r\n"
        '    if not "!INPUT_CJ!"=="" echo CJ_KEY=!INPUT_CJ!\r\n'
        '    if not "!INPUT_TS!"=="" echo TUSHARE_TOKEN=!INPUT_TS!\r\n'
        '  ) > "%ENV_FILE%"\r\n'
        ")\r\n"
        'if not exist "%VENV_DIR%\\Scripts\\python.exe" (\r\n'
        "  echo [初始化] 创建独立虚拟环境 (保留本机 WindPy)...\r\n"
        '  python -m venv --system-site-packages "%VENV_DIR%"\r\n'
        '  if exist "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl" (\r\n'
        '    "%VENV_DIR%\\Scripts\\python.exe" -m pip install --quiet requests "%~dp0wheels\\cjpy-0.5.2-py3-none-any.whl"\r\n'
        "  )\r\n"
        '  set /p INSTALL_PUB="是否顺手安装公开源包 akshare + baostock? [Y/n]: "\r\n'
        '  if /i not "!INSTALL_PUB!"=="n" (\r\n'
        '    "%VENV_DIR%\\Scripts\\python.exe" -m pip install --quiet akshare baostock\r\n'
        "  )\r\n"
        ")\r\n"
        "echo [启动] 正在连接 %RWB_DEFAULT_URL% ...\r\n"
        '"%VENV_DIR%\\Scripts\\python.exe" "%~dp0rwb_data_bridge.py" --url "%RWB_DEFAULT_URL%"\r\n'
        "pause\r\n"
    ).encode()

    mac_cmd = (
        "#!/bin/bash\n"
        "set -e\n"
        'cd "$(dirname "$0")"\n'
        f'RWB_DEFAULT_URL="{clean_url}"\n'
        'ENV_FILE="$HOME/.rwb-bridge.env"\n'
        'VENV_DIR="$(pwd)/.rwb-bridge-venv"\n'
        'echo "======================================================"\n'
        'echo "  Research Workbench 本机数据源桥接客户端 (macOS)"\n'
        'echo "======================================================"\n'
        'PY_BIN="$(command -v python3 || true)"\n'
        'if [ -z "$PY_BIN" ]; then\n'
        '  echo "[错误] 未找到 python3，请先安装 Python 3.10+。"\n'
        "  exit 1\n"
        "fi\n"
        'if [ ! -f "$ENV_FILE" ]; then\n'
        '  echo ""\n'
        '  echo "[首次配置] 凭据仅保存在你本机 $ENV_FILE (权限 600)，不会上传服务器。"\n'
        '  read -r -p "1. 粘贴你在网页账号页生成的个人令牌 (rwb_pat_...): " INPUT_TOKEN\n'
        '  read -r -p "2. 如使用天软，粘贴你的 CJ_KEY (不用请直接回车): " INPUT_CJ\n'
        '  read -r -p "3. 如使用 Tushare，粘贴你的 TUSHARE_TOKEN (不用请直接回车): " INPUT_TS\n'
        "  umask 077\n"
        "  {\n"
        '    printf "RWB_BRIDGE_URL=%s\\n" "$RWB_DEFAULT_URL"\n'
        '    printf "RWB_BRIDGE_TOKEN=%s\\n" "$INPUT_TOKEN"\n'
        '    [ -n "$INPUT_CJ" ] && printf "CJ_KEY=%s\\n" "$INPUT_CJ"\n'
        '    [ -n "$INPUT_TS" ] && printf "TUSHARE_TOKEN=%s\\n" "$INPUT_TS"\n'
        '  } > "$ENV_FILE"\n'
        '  chmod 600 "$ENV_FILE"\n'
        "fi\n"
        'if [ ! -x "$VENV_DIR/bin/python" ]; then\n'
        '  echo "[初始化] 创建独立虚拟环境 (保留本机 WindPy)..."\n'
        '  "$PY_BIN" -m venv --system-site-packages "$VENV_DIR"\n'
        '  if [ -f "./wheels/cjpy-0.5.2-py3-none-any.whl" ]; then\n'
        '    "$VENV_DIR/bin/python" -m pip install --quiet requests ./wheels/cjpy-0.5.2-py3-none-any.whl\n'
        "  fi\n"
        '  read -r -p "是否顺手安装公开源包 akshare + baostock? [Y/n]: " INSTALL_PUB\n'
        '  if [ "$INSTALL_PUB" != "n" ] && [ "$INSTALL_PUB" != "N" ]; then\n'
        '    "$VENV_DIR/bin/python" -m pip install --quiet akshare baostock\n'
        "  fi\n"
        "fi\n"
        'echo "[启动] 正在连接 $RWB_DEFAULT_URL ..."\n'
        'exec "$VENV_DIR/bin/python" ./rwb_data_bridge.py --url "$RWB_DEFAULT_URL"\n'
    ).encode()

    readme = (
        "Research Workbench 本机数据源桥接客户端\n"
        "========================================\n\n"
        f"预设服务器地址：{clean_url}\n\n"
        "使用步骤：\n"
        "1. 在网页「账号资料」页点击「生成新令牌」并复制 rwb_pat_... 令牌。\n"
        "2. 如需使用 Wind，请先在本机打开并登录你自己的 Wind 终端。\n"
        "3. 双击启动：\n"
        "   - Windows：双击 start-windows.bat\n"
        "   - macOS：首次可右键「打开」start-macos.command（或在终端运行 bash start-macos.command）\n"
        "4. 首次运行会引导粘贴令牌及可选的个人 CJ_KEY / TUSHARE_TOKEN（仅保存在你本机 ~/.rwb-bridge.env），\n"
        "   并自动安装随包内置的 cjpy（天软）及可选公开源包。\n"
        "5. 启动成功后，回到网页「账号资料」页刷新即可看到绿灯「已连接」及本机可用数据源。\n"
    ).encode()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("rwb-local-data-bridge/rwb_data_bridge.py", script_bytes)
        zf.writestr("rwb-local-data-bridge/start-windows.bat", win_bat)
        info_mac = zipfile.ZipInfo("rwb-local-data-bridge/start-macos.command")
        info_mac.external_attr = 0o100755 << 16
        zf.writestr(info_mac, mac_cmd)
        zf.writestr("rwb-local-data-bridge/README.txt", readme)
        if cjpy_bytes is not None:
            zf.writestr("rwb-local-data-bridge/wheels/cjpy-0.5.2-py3-none-any.whl", cjpy_bytes)
    return buf.getvalue()
