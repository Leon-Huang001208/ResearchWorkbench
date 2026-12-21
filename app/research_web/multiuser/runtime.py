"""Bounded, privately authenticated Web/DSH pairs owned by this server process."""

from __future__ import annotations

import asyncio
import hmac
import http.client
import json
import math
import os
import re
import secrets
import signal
import socket
import stat
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

try:
    import fcntl
except ImportError:  # pragma: no cover - native Windows
    fcntl = None  # type: ignore[assignment]

import httpx

from core.observability import get_logger

from .. import PINNED_DSH_COMMIT
from ..process_spec import build_process_specs, build_web_process_spec
from ..qa_acceptance import ROOT_ENV as QA_ACCEPTANCE_ROOT_ENV
from ..runtime_auth import RuntimeAuthFileError, read_runtime_auth_record
from ..tenant_policy import GATEWAY_HEADER

log = get_logger(__name__)
START_TIMEOUT = 60.0


class RuntimeErrorSafe(RuntimeError):
    """Stable status without raw subprocess output, paths or credentials."""

    def __init__(self, code: str, status: int = 503):
        super().__init__(code)
        self.code, self.status = code, status


@dataclass(frozen=True)
class PrimaryStorage:
    user_id: str
    data_root: Path
    web_port: int
    assert_held: Callable[[], None] = field(repr=False, compare=False)
    retain_guard: Callable[[], int] = field(repr=False, compare=False)


@dataclass(frozen=True)
class RuntimeConfig:
    root: Path
    project: Path
    source: Path | None
    python: str
    node: str | None
    max_instances: int = 2
    service_only: bool = False
    alphadesk_qa: bool = False
    primary_storage: PrimaryStorage | None = None
    gateway_url: str | None = None
    gateway_host: str | None = None
    idle_timeout_seconds: float | None = None
    evict_lru_on_capacity: bool = False
    primary_user_id: str | None = None


@dataclass(frozen=True)
class Backend:
    url: str
    key: str = field(repr=False)
    generation: str = ""
    runtime_pid: int | None = None
    service_only: bool = False


@dataclass
class _Instance:
    user: str
    state: Path
    backend: Backend
    children: list
    generation: str = field(default_factory=lambda: uuid4().hex)
    last_activity_mono: float = field(default_factory=time.monotonic)
    last_activity_wall: float = field(default_factory=time.time)
    auth_before_spawn: tuple[int, ...] | None = field(default=None, repr=False)


def _auth_stamp(path: Path) -> tuple[int, ...] | None:
    """Observation only. Never substitute metadata for credential validation."""
    try:
        item = path.lstat()
    except FileNotFoundError:
        return ()
    except OSError:
        return None
    return item.st_dev, item.st_ino, item.st_ctime_ns


def _directory(path: Path, *, create=True) -> None:
    if not path.is_absolute() or ".." in path.parts:
        raise RuntimeErrorSafe("runtime_path_unsafe")
    try:
        for ancestor in (*reversed(path.parents), path):
            if ancestor.is_symlink():
                raise RuntimeErrorSafe("runtime_path_unsafe")
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        item = path.lstat()
        if (
            not stat.S_ISDIR(item.st_mode)
            or item.st_uid != os.getuid()
            or stat.S_IMODE(item.st_mode) != 0o700
        ):
            raise RuntimeErrorSafe("runtime_path_unsafe")
    except OSError as exc:
        raise RuntimeErrorSafe("runtime_path_unsafe") from exc


def _read_private(path: Path) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        item = os.fstat(descriptor)
        if (
            not stat.S_ISREG(item.st_mode)
            or item.st_uid != os.getuid()
            or item.st_nlink != 1
            or stat.S_IMODE(item.st_mode) != 0o600
            or item.st_size > 65536
        ):
            raise RuntimeErrorSafe("runtime_path_unsafe")
        return os.read(descriptor, 65537)
    finally:
        os.close(descriptor)


def _create_private(path: Path, raw: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb", closefd=False) as stream:
            stream.write(raw)
            stream.flush()
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _reserve_port(preferred: int = 0) -> socket.socket:
    reserved = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if preferred:
            reserved.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        reserved.bind(("127.0.0.1", preferred))
        if preferred:
            # TIME_WAIT may outlive a graceful Web shutdown. Listening also
            # excludes a second reusable reservation on platforms allowing it.
            reserved.listen(1)
        return reserved
    except OSError as exc:
        reserved.close()
        raise RuntimeErrorSafe("runtime_port_unavailable") from exc
    except BaseException:
        reserved.close()
        raise


def _reserve_web_port(root: Path) -> socket.socket:
    """Reuse the authoritative callback origin without rotating any control token."""
    from ..control_origin import ControlOriginError, _decode

    control = root / ".control"
    if not control.exists() and not control.is_symlink():
        return _reserve_port()
    try:
        _directory(control, create=False)
        journal = control / "origin-transaction.json"
        if journal.exists() or journal.is_symlink():
            raise ValueError("pending_control_transaction")
        origins: list[str] = []
        for name in ("datahub.json", "mcp-runtime.json"):
            path = control / name
            if not path.exists() and not path.is_symlink():
                continue
            raw = _read_private(path)
            value = json.loads(raw)
            if not isinstance(value, dict):
                raise TypeError
            origin = value.get("url")
            if not isinstance(origin, str):
                raise TypeError
            _decode(name, raw, origin)
            origins.append(origin)
        if not origins:
            return _reserve_port()
        if len(set(origins)) != 1:
            raise ValueError("control_origins_differ")
        parsed = urlsplit(origins[0])
        port = parsed.port
        if port is None or origins[0] != f"http://127.0.0.1:{port}":
            raise ValueError("control_origin_not_ipv4")
        return _reserve_port(port)
    except RuntimeErrorSafe:
        raise
    except (OSError, ValueError, TypeError, ControlOriginError) as exc:
        log.warning("multiuser_runtime_control_rejected", error_type=type(exc).__name__)
        raise RuntimeErrorSafe("runtime_control_invalid") from exc


def _group_retired(pid: int) -> bool:
    try:
        os.killpg(pid, 0)
        return False
    except ProcessLookupError:
        return True
    except OSError as exc:
        raise RuntimeErrorSafe("runtime_stop_unverified") from exc


async def _probe_backend(backend: Backend) -> bool:
    try:
        async with httpx.AsyncClient(
            trust_env=False, timeout=2.0, follow_redirects=False
        ) as client:
            response = await client.get(
                backend.url + "/api/research/runtime", headers={GATEWAY_HEADER: backend.key}
            )
        if response.status_code != 200 or len(response.content) > 65536:
            return False
        result = response.json()
        if not isinstance(result, dict) or result.get("health_check_passed") is not True:
            return False
        if backend.service_only:
            return (
                result.get("execution_mode") == "external"
                and result.get("owned_runtime") is False
                and result.get("connected") is False
            )
        return result.get("owned_runtime") is True and result.get("connected") is True
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def _exchange_auth(port: int, token: str) -> str | None:
    """Use stdlib HTTP so a startup URL containing a token never enters HTTP logs."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", f"/?token={token}")
        response = connection.getresponse()
        response.read(4096)
        raw = response.getheader("Set-Cookie")
        if response.status != 303 or not raw:
            return None
        cookie = raw.split(";", 1)[0]
        if (
            cookie.startswith("dsh-auth-")
            and "\r" not in cookie
            and "\n" not in cookie
            and len(cookie) <= 4096
        ):
            return cookie
        return None
    except (OSError, http.client.HTTPException):
        return None
    finally:
        connection.close()


class RuntimePool:
    """Never adopt old processes or evict an active user's research for capacity."""

    def __init__(self, config: RuntimeConfig, *, recover=None, boot_id: str | None = None):
        if type(config.max_instances) is not int or not 1 <= config.max_instances <= 10:
            raise RuntimeErrorSafe("runtime_capacity_invalid", 400)
        if config.idle_timeout_seconds is not None and (
            type(config.idle_timeout_seconds) is bool
            or not isinstance(config.idle_timeout_seconds, (int, float))
            or not math.isfinite(config.idle_timeout_seconds)
            or config.idle_timeout_seconds <= 0
        ):
            raise RuntimeErrorSafe("runtime_configuration_invalid", 400)
        if type(config.evict_lru_on_capacity) is not bool:
            raise RuntimeErrorSafe("runtime_configuration_invalid", 400)
        required_paths = (config.root, config.project, config.python)
        if config.primary_storage is not None:
            if not config.service_only:
                raise RuntimeErrorSafe("runtime_configuration_invalid", 400)
            config.primary_storage.assert_held()
        if not config.service_only:
            required_paths += (config.source, config.node)
        if any(value is None or not Path(value).is_absolute() for value in required_paths):
            raise RuntimeErrorSafe("runtime_configuration_invalid", 400)
        self.config, self.instance = config, uuid4().hex
        self.boot_id = boot_id
        self.primary_user_id: str | None = config.primary_user_id or (
            config.primary_storage.user_id if config.primary_storage is not None else None
        )
        self._lock = asyncio.Lock()
        self._instances: dict[str, _Instance] = {}
        # Keep ownership and capacity until explicit stop/close proves retirement.
        self._pending_cleanup: dict[str, _Instance] = {}
        self._hibernated_users: set[str] = set()
        self._plugin_frozen: set[str] = set()
        self._request_tickets: dict[str, set[str]] = {}
        self._restart_results: dict[tuple[str, str, str], dict] = {}
        self.discovery_restoration: dict[str, dict] = {}
        self._reaper_task: asyncio.Task | None = None
        self._reaper_interval: float = 60.0
        self._closed = False
        self._closing = False
        self._lock_fd = None
        if fcntl is None or not hasattr(os, "getuid"):
            raise RuntimeErrorSafe("runtime_platform_unsupported")
        _directory(config.root)
        for folder in ("users", "run", "logs"):
            _directory(config.root / folder)
        self._directories = {
            path: (path.stat().st_dev, path.stat().st_ino)
            for path in (
                config.root,
                *(config.root / folder for folder in ("users", "run", "logs")),
            )
        }
        try:
            descriptor = os.open(
                config.root / "run/runtime-pool.lock",
                os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            self._lock_fd = descriptor
            item = os.fstat(descriptor)
            if (
                not stat.S_ISREG(item.st_mode)
                or item.st_uid != os.getuid()
                or item.st_nlink != 1
                or stat.S_IMODE(item.st_mode) != 0o600
            ):
                raise RuntimeErrorSafe("runtime_path_unsafe")
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeErrorSafe("runtime_pool_locked") from exc
            self._lock_identity = (item.st_dev, item.st_ino)
            for user_root in (config.root / "users").iterdir():
                _directory(user_root, create=False)
                if (user_root / "state/owner.json").exists() or (
                    user_root / "state/owner.json"
                ).is_symlink():
                    if recover is None:
                        raise RuntimeErrorSafe("runtime_stale_owner")
                    recover(user_root)
                    if (user_root / "state/owner.json").exists():
                        raise RuntimeErrorSafe("runtime_stale_owner")
        except BaseException:
            if self._lock_fd is not None:
                os.close(self._lock_fd)
                self._lock_fd = None
            raise

    def _assert_pool(self) -> None:
        if self.config.primary_storage is not None:
            self.config.primary_storage.assert_held()
        for path, identity in self._directories.items():
            _directory(path, create=False)
            actual = path.stat()
            if (actual.st_dev, actual.st_ino) != identity:
                raise RuntimeErrorSafe("runtime_path_unsafe")
        lock = (self.config.root / "run/runtime-pool.lock").lstat()
        if (
            self._lock_fd is None
            or (lock.st_dev, lock.st_ino) != self._lock_identity
            or not stat.S_ISREG(lock.st_mode)
        ):
            raise RuntimeErrorSafe("runtime_pool_lock_changed")

    def _audit(self, user: str, code: str) -> None:
        self._assert_pool()
        log.info("multiuser_runtime_lifecycle", user_id=user, code=code)
        path = self.config.root / "logs/runtime.jsonl"
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            item = os.fstat(descriptor)
            if (
                not stat.S_ISREG(item.st_mode)
                or item.st_uid != os.getuid()
                or item.st_nlink != 1
                or stat.S_IMODE(item.st_mode) != 0o600
            ):
                raise RuntimeErrorSafe("runtime_path_unsafe")
            os.write(
                descriptor,
                (json.dumps({"at": time.time(), "user_id": user, "code": code}) + "\n").encode(),
            )
        finally:
            os.close(descriptor)

    @staticmethod
    def _user(value: str) -> str:
        try:
            if not isinstance(value, str) or str(UUID(value)) != value:
                raise ValueError
        except (ValueError, TypeError, AttributeError) as exc:
            raise RuntimeErrorSafe("user_id_invalid", 400) from exc
        return value

    def _record(self, instance: _Instance, *, create=False) -> None:
        owner = instance.state / "owner.json"
        raw = json.dumps(
            {
                "version": 1,
                "instance": self.instance,
                "user": instance.user,
                "pids": [child.pid for child in instance.children],
                "generation": instance.generation,
                **({"execution_mode": "external"} if instance.backend.service_only else {}),
                **({"boot_id": self.boot_id} if self.boot_id else {}),
            }
        ).encode()
        if create:
            _create_private(owner, raw)
            return
        if json.loads(_read_private(owner)).get("instance") != self.instance:
            raise RuntimeErrorSafe("runtime_owner_changed")
        temporary = instance.state / f".owner-{self.instance}.tmp"
        _create_private(temporary, raw)
        os.replace(temporary, owner)

    def _environment(
        self,
        root: Path,
        state: Path,
        web_port: int,
        runtime_port: int | None,
        *,
        credentials_root: Path | None = None,
        is_primary: bool = False,
    ) -> dict[str, str]:
        return {
            "PATH": os.pathsep.join(
                dict.fromkeys(
                    (
                        str(Path(self.config.python).parent),
                        *((str(Path(self.config.node).parent),) if self.config.node else ()),
                        "/usr/bin",
                        "/bin",
                        "/usr/sbin",
                        "/sbin",
                    )
                )
            ),
            "LANG": "en_US.UTF-8",
            "HOME": str(root / "runtime/home"),
            "TMPDIR": str(root / "runtime/tmp"),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LOG_DIR": str(root / "logs"),
            "RESEARCH_DATA_HOME": str(root),
            **(
                {"RESEARCH_CREDENTIAL_HOME": str(credentials_root)}
                if credentials_root is not None
                else {}
            ),
            "RESEARCH_RUN_MODE": "web-prod",
            "RESEARCH_PROJECT_ROOT": str(self.config.project),
            "OBJECT_STORAGE_PATH": str(root / "objects"),
            "PDF_MARKDOWN_DIR": str(root / "markdown"),
            "PDF_RAW_TEXT_DIR": str(root / "raw_text"),
            "RESEARCH_WEB_INTERNAL_URL": f"http://127.0.0.1:{web_port}",
            **(
                {"RWB_TENANT_SERVICE_ONLY": "1"}
                if runtime_port is None
                else {
                    "RESEARCH_RUNTIME_URL": f"http://127.0.0.1:{runtime_port}",
                    "RESEARCH_RUNTIME_AUTH": str(state / "auth.json"),
                }
            ),
            "RWB_RUNTIME_STATE": str(state),
            "RWB_TENANT_MODE": "1",
            **({"RWB_ALPHADESK_QA": "1"} if self.config.alphadesk_qa else {}),
            **(
                {QA_ACCEPTANCE_ROOT_ENV: os.environ[QA_ACCEPTANCE_ROOT_ENV]}
                if QA_ACCEPTANCE_ROOT_ENV in os.environ
                else {}
            ),
            "RWB_TENANT_GATEWAY_KEY_FILE": str(state / "gateway.key"),
            **(
                {
                    "RWB_DATA_BRIDGE_URL": self.config.gateway_url,
                    "RWB_DATA_BRIDGE_HOST": self.config.gateway_host,
                }
                if self.config.gateway_url and self.config.gateway_host
                else {}
            ),
            "RWB_SHARED_PLUGINS_ROOT": str(self.config.root / "shared/plugin-approvals"),
            "RWB_PERSONAL_PLUGINS_ROOT": str(root.parent / "plugin-approvals"),
            "RESEARCH_AUTOMATIONS_ENABLED": "0",
            "RWB_DISCOVERY_TRACKING_ENABLED": "0" if self.config.service_only else "1",
            "RESEARCH_MCP_RUNTIME_ENABLED": "0" if self.config.service_only else "1",
            # Non-secret, operator-owned fixed origin; user requests cannot select endpoints.
            **(
                {"RESEARCH_WEKNORA_ORIGIN": os.environ["RESEARCH_WEKNORA_ORIGIN"]}
                if os.environ.get("RESEARCH_WEKNORA_ORIGIN")
                else {}
            ),
            # Optional operator-owned external OpenBB interpreter; primary tenant only.
            **(
                {"RWB_OPENBB_PYTHON": os.environ["RWB_OPENBB_PYTHON"].strip()}
                if is_primary and os.environ.get("RWB_OPENBB_PYTHON", "").strip()
                else {}
            ),
            # Optional operator-owned WorkDisk PIT research lake read-through; primary tenant only.
            **(
                {"RWB_LOCAL_DATA_READ_ENABLED": "1"}
                if is_primary
                and os.environ.get("RWB_LOCAL_DATA_READ_ENABLED", "").strip().lower()
                in {"1", "true", "yes", "on"}
                else {}
            ),
        }

    def _has_enabled_discovery(self, user_id: str) -> bool:
        """Read only an authorized owner's safe index, never enumerate unknown owners."""
        from ..automation.service import AutomationService, _canonical_sha

        self._assert_pool()
        user_root = self.config.root / "users" / self._user(user_id)
        if not user_root.exists() and not user_root.is_symlink():
            return False
        _directory(user_root, create=False)
        data_root = user_root / "research-web"
        if not data_root.exists() and not data_root.is_symlink():
            return False
        _directory(data_root, create=False)
        path = data_root / "index.json"
        if not path.exists() and not path.is_symlink():
            return False
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(descriptor)
            limit = 16 * 1024 * 1024
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_size > limit
            ):
                raise RuntimeErrorSafe("discovery_restore_index_unverified")
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                payload = json.loads(stream.read(limit + 1))
            if not isinstance(payload, dict):
                raise RuntimeErrorSafe("discovery_restore_index_unverified")
        except (OSError, ValueError, TypeError) as exc:
            raise RuntimeErrorSafe("discovery_restore_index_unverified") from exc
        finally:
            os.close(descriptor)
        tracks, automations = payload.get("discovery_tracks", {}), payload.get("automations", {})
        if not isinstance(tracks, dict) or not isinstance(automations, dict):
            raise RuntimeErrorSafe("discovery_restore_index_unverified")
        for automation_id, track in tracks.items():
            automation = automations.get(automation_id)
            if (
                isinstance(track, dict)
                and isinstance(automation, dict)
                and track.get("schema") == "discovery-tracking-v1"
                and track.get("automation_id") == automation_id
                and automation.get("id") == automation_id
                and automation.get("enabled") is True
                and automation.get("target", {}).get("kind") == "research_task"
                and automation.get("mcp_tools") == []
                and automation.get("delivery") == {"channel_ids": [], "include_attachments": False}
                and track.get("definition_sha256")
                == _canonical_sha(AutomationService._definition_snapshot(automation))
            ):
                return True
        return False

    async def restore_discovery_tracks(self, authorized_user_ids) -> dict:
        """Resume consenting registered owners through the existing capacity admission."""
        if self.config.service_only:
            return {"items": []}
        for raw_user_id in dict.fromkeys(authorized_user_ids):
            user = self._user(raw_user_id)
            try:
                if not await asyncio.to_thread(self._has_enabled_discovery, user):
                    continue
                await self.backend_for(user)
            except (RuntimeErrorSafe, OSError, ValueError, TypeError, AttributeError) as exc:
                code = getattr(exc, "code", "discovery_restore_index_unverified")
                status = "deferred_capacity" if code == "runtime_capacity_exceeded" else "blocked"
                self.discovery_restoration[user] = {"status": status, "code": code}
                log.warning("discovery_tracking_restore_deferred", user_id=user, code=code)
            else:
                self.discovery_restoration[user] = {"status": "restored"}
                log.info("discovery_tracking_owner_restored", user_id=user)
        return {
            "items": [
                {"user_id": key, **value} for key, value in self.discovery_restoration.items()
            ]
        }

    def _ensure_reaper(self) -> None:
        if (
            self.config.idle_timeout_seconds is None
            or self._closed
            or self._closing
            or (self._reaper_task is not None and not self._reaper_task.done())
        ):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._reaper_task = loop.create_task(self._reaper_loop())

    async def _reaper_loop(self) -> None:
        while not self._closed and not self._closing:
            await asyncio.sleep(self._reaper_interval)
            if self._closed or self._closing:
                break
            try:
                await self.sweep_idle()
            except asyncio.CancelledError:
                raise
            except (RuntimeErrorSafe, OSError, ValueError) as exc:
                log.warning(
                    "multiuser_runtime_reaper_failed",
                    code=getattr(exc, "code", type(exc).__name__),
                )

    async def _hibernate_entry_locked(self, user: str, entry: _Instance, *, event: str) -> None:
        cleanup = asyncio.create_task(self._dispose(entry))
        try:
            await asyncio.shield(cleanup)
        except asyncio.CancelledError:
            await cleanup
            self._instances.pop(user, None)
            raise
        except (OSError, ValueError) as exc:
            raise RuntimeErrorSafe("runtime_stop_unverified") from exc
        self._instances.pop(user, None)
        self._hibernated_users.add(user)
        log.info(event, user_id=user)

    async def _sweep_idle_locked(self) -> list[str]:
        timeout = self.config.idle_timeout_seconds
        if self._closed or self._closing or timeout is None:
            return []
        self._assert_pool()
        now_mono = time.monotonic()
        victims = [
            (user, entry)
            for user, entry in list(self._instances.items())
            if user not in self._plugin_frozen
            and not self._request_tickets.get(user)
            and (now_mono - entry.last_activity_mono) >= timeout
        ]
        hibernated: list[str] = []
        for user, entry in victims:
            await self._hibernate_entry_locked(
                user, entry, event="multiuser_runtime_idle_hibernated"
            )
            hibernated.append(user)
        return hibernated

    async def sweep_idle(self) -> list[str]:
        async with self._lock:
            return await self._sweep_idle_locked()

    async def backend_for(self, user_id: str) -> Backend:
        user = self._user(user_id)
        async with self._lock:
            if self._closed or self._closing:
                raise RuntimeErrorSafe("runtime_pool_closed")
            self._assert_pool()
            if user in self._pending_cleanup:
                raise RuntimeErrorSafe("runtime_start_cleanup_pending")
            if user in self._plugin_frozen:
                raise RuntimeErrorSafe("runtime_restart_deferred", 409)
            if existing := self._instances.get(user):
                if any(child.poll() is not None for child in existing.children):
                    raise RuntimeErrorSafe("runtime_process_exited")
                existing.last_activity_mono = time.monotonic()
                existing.last_activity_wall = time.time()
                self._hibernated_users.discard(user)
                if user in self.discovery_restoration:
                    self.discovery_restoration[user] = {"status": "restored"}
                self._ensure_reaper()
                return existing.backend
            if len(self._instances) + len(self._pending_cleanup) >= self.config.max_instances:
                if not self.config.evict_lru_on_capacity:
                    raise RuntimeErrorSafe("runtime_capacity_exceeded")
                await self._sweep_idle_locked()
                if len(self._instances) + len(self._pending_cleanup) >= self.config.max_instances:
                    primary_id = self.primary_user_id or (
                        self.config.primary_storage.user_id
                        if self.config.primary_storage is not None
                        else None
                    )
                    candidates = [
                        inst
                        for uid, inst in self._instances.items()
                        if uid not in self._plugin_frozen
                        and not self._request_tickets.get(uid)
                        and all(child.poll() is None for child in inst.children)
                    ]
                    if not candidates:
                        raise RuntimeErrorSafe("runtime_capacity_exceeded", 503)
                    victim = min(
                        candidates,
                        key=lambda inst: (inst.user == primary_id, inst.last_activity_mono),
                    )
                    await self._hibernate_entry_locked(
                        victim.user, victim, event="multiuser_runtime_lru_evicted"
                    )
            backend = await self._start(user)
            self._hibernated_users.discard(user)
            if user in self.discovery_restoration:
                self.discovery_restoration[user] = {"status": "restored"}
            self._ensure_reaper()
            return backend

    async def backend_for_readonly(self, user_id: str) -> Backend:
        """Return an already live owned backend; never start, restore, sweep or adopt.

        Cold startup can run consenting background work. A readonly caller must
        wait for the ordinary account lifecycle to establish the backend first.
        """
        user = self._user(user_id)
        async with self._lock:
            if self._closed or self._closing:
                raise RuntimeErrorSafe("runtime_pool_closed")
            self._assert_pool()
            if user in self._pending_cleanup:
                raise RuntimeErrorSafe("runtime_start_cleanup_pending")
            if user in self._plugin_frozen:
                raise RuntimeErrorSafe("runtime_restart_deferred", 409)
            entry = self._instances.get(user)
            if entry is None:
                code = (
                    "runtime_capacity_exceeded"
                    if len(self._instances) + len(self._pending_cleanup)
                    >= self.config.max_instances
                    else "runtime_not_running"
                )
                log.info("multiuser_readonly_runtime_unavailable", code=code)
                raise RuntimeErrorSafe(code)
            if any(child.poll() is not None for child in entry.children):
                raise RuntimeErrorSafe("runtime_process_exited")
            try:
                if entry.state != self.config.root / "users" / user / "state":
                    raise ValueError("state_identity")
                _directory(entry.state, create=False)
                owner = json.loads(_read_private(entry.state / "owner.json"))
                service_only = self.config.service_only
                if (
                    not isinstance(owner, dict)
                    or entry.user != user
                    or entry.backend.service_only != service_only
                    or len(entry.children) != (1 if service_only else 2)
                    or entry.backend.generation != entry.generation
                    or entry.backend.runtime_pid
                    != (None if service_only else entry.children[0].pid)
                    or owner.get("execution_mode") != ("external" if service_only else None)
                    or owner.get("instance") != self.instance
                    or owner.get("user") != user
                    or owner.get("generation") != entry.generation
                    or owner.get("pids") != [child.pid for child in entry.children]
                ):
                    raise ValueError("owner_identity")
            except (OSError, ValueError, TypeError) as exc:
                log.warning("multiuser_readonly_runtime_unverified")
                raise RuntimeErrorSafe("runtime_instance_unverified") from exc
            entry.last_activity_mono = time.monotonic()
            entry.last_activity_wall = time.time()
            return entry.backend

    async def _start(self, user: str) -> Backend:
        sockets = []
        entry = None
        record_owned = False
        try:
            _directory(self.config.root)
            _directory(self.config.root / "users")
            user_root = self.config.root / "users" / user
            _directory(user_root)
            root, state = user_root / "research-web", user_root / "state"
            primary = self.config.primary_storage
            if primary is not None and user == primary.user_id:
                if root.exists() or root.is_symlink():
                    raise RuntimeErrorSafe("primary_storage_shadow_exists")
                primary.assert_held()
                root = primary.data_root
                _directory(root, create=False)
                credentials_root: Path | None = None
            else:
                primary = None
                _directory(root)
                credentials_root = user_root / "credentials"
                _directory(credentials_root)
            _directory(state)
            if (state / "owner.json").exists() or (state / "owner.json").is_symlink():
                raise RuntimeErrorSafe("runtime_stale_owner")
            for path in (
                root / "runtime",
                root / "runtime/home",
                root / "runtime/tmp",
                root / "logs",
            ):
                _directory(path)
            sockets.append(_reserve_web_port(root))
            if not self.config.service_only:
                sockets.append(_reserve_port())
            web_port = sockets[0].getsockname()[1]
            if primary is not None and web_port != primary.web_port:
                raise RuntimeErrorSafe("primary_storage_web_port_changed")
            runtime_port = sockets[1].getsockname()[1] if len(sockets) == 2 else None
            entry = _Instance(
                user,
                state,
                Backend(
                    f"http://127.0.0.1:{web_port}",
                    secrets.token_urlsafe(32),
                    service_only=self.config.service_only,
                ),
                [],
            )
            self._record(entry, create=True)
            record_owned = True
            self._instances[user] = entry
            _create_private(state / "gateway.key", entry.backend.key.encode("ascii"))
            environment = self._environment(
                root,
                state,
                web_port,
                runtime_port,
                credentials_root=credentials_root,
                is_primary=primary is not None,
            )
            environment.pop("RWB_TENANT_PRIMARY", None)
            environment.update(
                RWB_TENANT_GENERATION=entry.generation,
                RWB_TENANT_MANAGER_INSTANCE=self.instance,
                RWB_TENANT_USER=user,
                **({"RWB_TENANT_PRIMARY": "1"} if primary is not None else {}),
            )
            self._audit(user, "runtime_starting")
            deadline = time.monotonic() + START_TIMEOUT
            if runtime_port is not None:
                source, node = self.config.source, self.config.node
                if source is None or node is None:
                    raise RuntimeErrorSafe("runtime_configuration_invalid", 400)
                specs = build_process_specs(
                    python=self.config.python,
                    node=node,
                    project_root=self.config.project,
                    data_root=root,
                    runtime_source=source,
                    state_root=state,
                    web_host="127.0.0.1",
                    web_port=web_port,
                    runtime_port=runtime_port,
                )
                sockets[1].close()
                entry.auth_before_spawn = _auth_stamp(state / "auth.json")
                entry.children.append(self._spawn(specs.runtime.command, environment))
                entry.backend = Backend(
                    entry.backend.url, entry.backend.key, entry.generation, entry.children[0].pid
                )
                self._record(entry)
                await self._wait_runtime(entry, runtime_port, root, deadline)
                web = specs.web
            else:
                web = build_web_process_spec(
                    python=self.config.python,
                    project_root=self.config.project,
                    web_host="127.0.0.1",
                    web_port=web_port,
                )
                entry.backend = Backend(
                    entry.backend.url, entry.backend.key, entry.generation, service_only=True
                )
            sockets[0].close()
            if primary is not None:
                entry.children.append(
                    self._spawn(web.command, environment, pass_fds=(primary.retain_guard(),))
                )
            else:
                entry.children.append(self._spawn(web.command, environment))
            self._record(entry)
            await self._wait_backend(entry, deadline)
            self._instances[user] = entry
            entry.last_activity_mono = time.monotonic()
            entry.last_activity_wall = time.time()
            self._hibernated_users.discard(user)
            self._audit(user, "runtime_ready")
            return entry.backend
        except BaseException as exc:
            if entry is not None and record_owned:
                self._pending_cleanup[user] = self._instances.pop(user)
                cleanup = asyncio.create_task(self._dispose(entry))
                try:
                    try:
                        await asyncio.shield(cleanup)
                    except asyncio.CancelledError:
                        await cleanup
                except (Exception, asyncio.CancelledError) as failure:
                    log.error(
                        "multiuser_runtime_start_cleanup_failed",
                        start_code=(
                            exc.code if isinstance(exc, RuntimeErrorSafe) else type(exc).__name__
                        ),
                        cleanup_code=(
                            failure.code
                            if isinstance(failure, RuntimeErrorSafe)
                            else type(failure).__name__
                        ),
                    )
                    if isinstance(exc, asyncio.CancelledError):
                        raise exc from failure
                    if isinstance(failure, (RuntimeErrorSafe, asyncio.CancelledError)):
                        raise
                    raise RuntimeErrorSafe("runtime_stop_unverified") from failure
                del self._pending_cleanup[user]
            if isinstance(exc, (asyncio.CancelledError, RuntimeErrorSafe)):
                raise
            log.warning("multiuser_runtime_start_failed", error_type=type(exc).__name__)
            raise RuntimeErrorSafe("runtime_start_failed") from exc
        finally:
            for reserved in sockets:
                reserved.close()

    def _spawn(self, command, environment, *, pass_fds=()):
        # Popen itself is a short atomic ownership boundary: cancellation cannot
        # lose the newly created child between a background spawn and registration.
        return subprocess.Popen(
            command,
            cwd=self.config.project,
            env=environment,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            **({"pass_fds": pass_fds} if pass_fds else {}),
        )

    async def _wait_runtime(self, entry: _Instance, port: int, root: Path, deadline: float) -> None:
        while time.monotonic() < deadline:
            if entry.children[0].poll() is not None:
                raise RuntimeErrorSafe("runtime_process_exited")
            try:
                auth = entry.state / "auth.json"
                before = _auth_stamp(auth)
                record = read_runtime_auth_record(auth)
                expected = {
                    "authority": f"127.0.0.1:{port}",
                    "cwd": str(root / "runtime/work"),
                    "source_commit": PINNED_DSH_COMMIT,
                    "pid": entry.children[0].pid,
                }
                mismatches = [
                    key
                    for key, value in expected.items()
                    if not isinstance(record, dict) or record.get(key) != value
                ]
                if mismatches:
                    observation = "unknown"
                    if before and entry.auth_before_spawn is not None:
                        after = _auth_stamp(auth)
                        if after is not None:
                            if before != after:
                                observation = "changed_during_read"
                            elif before == entry.auth_before_spawn:
                                observation = "preexisting_unchanged"
                            else:
                                observation = "changed_since_spawn"
                    log.warning(
                        "multiuser_runtime_auth_identity_invalid",
                        fields=mismatches,
                        publication=observation,
                    )
                    raise RuntimeErrorSafe("runtime_auth_identity_invalid")
                if (
                    isinstance(record.get("version"), str)
                    and isinstance(record.get("cookie"), str)
                    and record["cookie"].startswith("dsh-auth-")
                ):
                    return
                token = record.get("bootstrap_token")
                if isinstance(token, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                    cookie = await asyncio.to_thread(_exchange_auth, port, token)
                    if cookie is not None:
                        # Recheck the exact source bytes and owned PID before the
                        # private bootstrap record is atomically replaced.
                        if (
                            read_runtime_auth_record(entry.state / "auth.json") != record
                            or entry.children[0].poll() is not None
                        ):
                            raise RuntimeErrorSafe("runtime_auth_identity_invalid")
                        final = {
                            key: value for key, value in record.items() if key != "bootstrap_token"
                        }
                        final["cookie"] = cookie
                        temporary = entry.state / f".auth-{self.instance}.tmp"
                        _create_private(temporary, json.dumps(final).encode())
                        os.replace(temporary, entry.state / "auth.json")
                        return
            except (OSError, ValueError, RuntimeAuthFileError):
                pass  # Auth publication is polled only during this bounded owned start.
            await asyncio.sleep(0.1)
        raise RuntimeErrorSafe("runtime_start_timeout")

    async def _wait_backend(self, entry: _Instance, deadline: float) -> None:
        while time.monotonic() < deadline:
            if any(child.poll() is not None for child in entry.children):
                raise RuntimeErrorSafe("runtime_process_exited")
            if await _probe_backend(entry.backend):
                return
            await asyncio.sleep(0.1)
        raise RuntimeErrorSafe("runtime_start_timeout")

    @staticmethod
    async def _stop_child(child) -> None:
        if child.poll() is not None:
            # A reaped group leader does not establish that its tools are gone.
            # Do not signal a now-unverifiable group or erase its durable owner.
            if _group_retired(child.pid):
                return
            raise RuntimeErrorSafe("runtime_stop_unverified")
        try:
            if os.getpgid(child.pid) != child.pid:
                raise RuntimeErrorSafe("runtime_process_identity_changed")
            os.killpg(child.pid, signal.SIGTERM)
            try:
                await asyncio.to_thread(child.wait, timeout=4)
            except subprocess.TimeoutExpired:
                if child.poll() is None and os.getpgid(child.pid) == child.pid:
                    os.killpg(child.pid, signal.SIGKILL)
                await asyncio.to_thread(child.wait, timeout=2)
            for _ in range(10):
                if _group_retired(child.pid):
                    return
                await asyncio.sleep(0.05)
            raise RuntimeErrorSafe("runtime_stop_unverified")
        except ProcessLookupError:
            if child.poll() is None or not _group_retired(child.pid):
                raise RuntimeErrorSafe("runtime_stop_unverified") from None
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeErrorSafe("runtime_stop_unverified") from exc

    async def _dispose(self, entry: _Instance) -> None:
        self._assert_pool()
        for child in reversed(entry.children):
            await self._stop_child(child)
        _directory(entry.state, create=False)
        owner = entry.state / "owner.json"
        if json.loads(_read_private(owner)).get("instance") != self.instance:
            raise RuntimeErrorSafe("runtime_owner_changed")
        key = entry.state / "gateway.key"
        if key.exists() and _read_private(key).decode("ascii") == entry.backend.key:
            key.unlink()
        auth = entry.state / "auth.json"
        if not entry.backend.service_only and auth.exists():
            record = read_runtime_auth_record(auth)
            if not isinstance(record, dict) or record.get("pid") not in {
                child.pid for child in entry.children
            }:
                raise RuntimeErrorSafe("runtime_auth_identity_invalid")
            auth.unlink()
        owner.unlink()
        self._audit(entry.user, "runtime_stopped")

    async def request_started(self, user_id: str, backend: Backend) -> str:
        """A mutating gateway request holds a birth ticket through its response."""
        user = self._user(user_id)
        async with self._lock:
            entry = self._instances.get(user)
            if user in self._plugin_frozen or entry is None or entry.backend != backend:
                raise RuntimeErrorSafe("runtime_generation_changed", 409)
            ticket = uuid4().hex
            self._request_tickets.setdefault(user, set()).add(ticket)
            entry.last_activity_mono = time.monotonic()
            entry.last_activity_wall = time.time()
            return ticket

    async def request_finished(self, user_id: str, ticket: str) -> None:
        user = self._user(user_id)
        async with self._lock:
            self._request_tickets.setdefault(user, set()).discard(ticket)
            if entry := self._instances.get(user):
                entry.last_activity_mono = time.monotonic()
                entry.last_activity_wall = time.time()

    def _restart_identity(self, entry):
        self._assert_pool()
        owner = json.loads(_read_private(entry.state / "owner.json"))
        if (
            owner.get("instance") != self.instance
            or owner.get("user") != entry.user
            or owner.get("generation") != entry.generation
            or owner.get("pids") != [child.pid for child in entry.children]
            or _read_private(entry.state / "gateway.key").decode("ascii") != entry.backend.key
            or len(entry.children) != 2
            or any(child.poll() is not None for child in entry.children)
        ):
            raise RuntimeErrorSafe("runtime_restart_identity_unknown", 409)
        auth = read_runtime_auth_record(entry.state / "auth.json")
        if (
            auth.get("pid") != entry.children[0].pid
            or auth.get("source_commit") != PINNED_DSH_COMMIT
        ):
            raise RuntimeErrorSafe("runtime_restart_identity_unknown", 409)
        return auth

    async def _plugin_control(self, entry, action, body):
        from ..plugins.proof import sign

        path = f"/api/research/internal/plugin-runtime/{action}"
        raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        headers = sign(entry.backend.key, "POST", path, raw, entry.user, "manager")
        headers.update(
            {
                GATEWAY_HEADER: entry.backend.key,
                "Origin": entry.backend.url,
                "Content-Type": "application/json",
            }
        )
        async with httpx.AsyncClient(timeout=30, follow_redirects=False, trust_env=False) as client:
            response = await client.post(entry.backend.url + path, content=raw, headers=headers)
        if response.status_code != 200 or len(response.content) > 65536:
            raise RuntimeErrorSafe("runtime_restart_callback_unverified", 409)
        value = response.json()
        if not isinstance(value, dict):
            raise RuntimeErrorSafe("runtime_restart_callback_unverified", 409)
        return value

    async def _replace_dsh(self, entry, auth, *, allow_missing_auth=False):
        """Only the Pool's verified, idle DSH child; the Web child stays alive."""
        root = self.config.root / "users" / entry.user / "research-web"
        runtime_port = urlsplit("http://" + auth["authority"]).port
        web_port = urlsplit(entry.backend.url).port
        if runtime_port is None or web_port is None:
            raise RuntimeErrorSafe("runtime_restart_identity_unknown", 409)
        source, node = self.config.source, self.config.node
        if source is None or node is None:
            raise RuntimeErrorSafe("runtime_restart_identity_unknown", 409)
        old = entry.children[0]
        owner = json.loads(_read_private(entry.state / "owner.json"))
        if (
            owner.get("instance") != self.instance
            or owner.get("generation") != entry.generation
            or owner.get("pids") != [child.pid for child in entry.children]
            or _read_private(entry.state / "gateway.key").decode("ascii") != entry.backend.key
        ):
            raise RuntimeErrorSafe("runtime_restart_identity_unknown", 409)
        await self._stop_child(old)
        if not _group_retired(old.pid):
            raise RuntimeErrorSafe("runtime_restart_retirement_unknown", 409)
        auth_path = entry.state / "auth.json"
        if auth_path.exists() or auth_path.is_symlink():
            current_auth = read_runtime_auth_record(auth_path)
            if current_auth.get("pid") != old.pid:
                raise RuntimeErrorSafe("runtime_auth_identity_invalid", 409)
            auth_path.unlink()
        elif not allow_missing_auth:
            raise RuntimeErrorSafe("runtime_auth_identity_invalid", 409)
        specs = build_process_specs(
            python=self.config.python,
            node=node,
            project_root=self.config.project,
            data_root=root,
            runtime_source=source,
            state_root=entry.state,
            web_host="127.0.0.1",
            web_port=web_port,
            runtime_port=runtime_port,
        )
        credentials_root = self.config.root / "users" / entry.user / "credentials"
        _directory(credentials_root)
        environment = self._environment(
            root, entry.state, web_port, runtime_port, credentials_root=credentials_root
        )
        environment.update(
            RWB_TENANT_GENERATION=entry.generation,
            RWB_TENANT_MANAGER_INSTANCE=self.instance,
            RWB_TENANT_USER=entry.user,
        )
        entry.auth_before_spawn = _auth_stamp(entry.state / "auth.json")
        entry.children[0] = self._spawn(specs.runtime.command, environment)
        entry.backend = Backend(
            entry.backend.url, entry.backend.key, entry.generation, entry.children[0].pid
        )
        self._record(entry)
        deadline = time.monotonic() + START_TIMEOUT
        await self._wait_runtime(entry, runtime_port, root, deadline)
        await self._wait_plugin_guard(entry, root, deadline)
        return entry.children[0].pid

    async def _wait_plugin_guard(self, entry, root, deadline):
        path = root / "plugins/guard-state.json"
        while time.monotonic() < deadline:
            if entry.children[0].poll() is not None:
                raise RuntimeErrorSafe("runtime_process_exited")
            try:
                value = json.loads(_read_private(path))
                if (
                    value.get("pid") == entry.children[0].pid
                    and value.get("freeze_supported") is True
                ):
                    return
            except (OSError, ValueError, RuntimeErrorSafe):
                pass  # Only this newly spawned, owned DSH is polled until deadline.
            await asyncio.sleep(0.05)
        raise RuntimeErrorSafe("runtime_plugin_guard_unverified", 409)

    async def restart_runtime(
        self, user_id: str, expected: Backend, transaction_id: str | None = None
    ):
        """Freeze births, attest full idleness, replace own DSH, then commit.

        A missing/active/ambiguous participant is deferred without sending signals.
        Unknown recovery retains the fence and durable evidence for the operator.
        """
        if self.config.service_only:
            return {"status": "deferred", "reason": "embedded_research_disabled"}
        user = self._user(user_id)
        operation = transaction_id or uuid4().hex
        async with self._lock:
            cache_key = (user, expected.generation, operation)
            if cache_key in self._restart_results:
                return dict(self._restart_results[cache_key])
            entry = self._instances.get(user)
            if entry is None or entry.backend != expected or user in self._plugin_frozen:
                return {"status": "unknown", "reason": "runtime_generation_changed"}
            if self._request_tickets.get(user):
                return {"status": "deferred", "reason": "requests_inflight"}
            try:
                auth = self._restart_identity(entry)
            except (OSError, ValueError, RuntimeErrorSafe, RuntimeAuthFileError):
                return {"status": "unknown", "reason": "runtime_identity_unverified"}
            self._plugin_frozen.add(user)
        body = {
            "generation": entry.generation,
            "manager_instance": self.instance,
            "freeze_id": uuid4().hex,
            "dsh_pid": entry.children[0].pid,
            "new_dsh_pid": None,
            "transaction_id": transaction_id,
        }
        journal = entry.state / "plugin-restart.json"
        from ..plugins.service import _atomic

        frozen, stopped, completed, rolled_back = False, False, False, False
        try:
            _atomic(journal, {"state": "freezing", **body})
            # The request can take effect even if its HTTP acknowledgement is
            # lost. From this boundary onward the backend may already be fenced.
            frozen = True
            reply = await self._plugin_control(entry, "freeze", body)
            if (
                reply.get("status") != "ready"
                or reply.get("freeze_id") != body["freeze_id"]
                or reply.get("dsh_pid") != body["dsh_pid"]
            ):
                if reply.get("status") == "deferred":
                    frozen = False
                    _atomic(journal, {"state": "deferred", **body})
                    return {"status": "deferred", "reason": reply.get("reason", "backend_not_idle")}
                raise RuntimeErrorSafe("runtime_restart_callback_unverified", 409)
            self._restart_identity(entry)  # PID/key/owner rechecked after awaited callback.
            _atomic(journal, {"state": "restarting", **body})
            stopped = True
            body["new_dsh_pid"] = await self._replace_dsh(entry, auth)
            reply = await self._plugin_control(entry, "commit", body)
            if reply.get("status") != "ready":
                raise RuntimeErrorSafe("runtime_restart_commit_unverified", 409)
            released = await self._plugin_control(entry, "unfreeze", body)
            if released.get("status") != "ready":
                raise RuntimeErrorSafe("runtime_restart_unfreeze_unverified", 409)
            frozen = False
            completed = True
            result = {
                "status": "ready",
                "transaction_id": transaction_id,
                "generation": entry.generation,
                "runtime_pid": entry.children[0].pid,
            }
            _atomic(journal, {"state": "committed", **body})
            self._restart_results[cache_key] = result
            self._audit(user, "plugin_runtime_restarted")
            return result
        except BaseException as exc:
            log.warning("tenant_plugin_restart_failed", error_type=type(exc).__name__)
            if frozen:
                try:
                    rollback_reply = await self._plugin_control(entry, "rollback", body)
                    if rollback_reply.get("status") != "rolled_back":
                        raise RuntimeErrorSafe("runtime_restart_rollback_unverified", 409)
                    if stopped:
                        # The same owned slot remains fenced; rollback restores
                        # active bindings before a replacement is allowed to run.
                        body["new_dsh_pid"] = await self._replace_dsh(
                            entry, auth, allow_missing_auth=True
                        )
                    released = await self._plugin_control(entry, "unfreeze", body)
                    if released.get("status") != "ready":
                        raise RuntimeErrorSafe("runtime_restart_unfreeze_unverified", 409)
                    frozen = False
                    rolled_back = True
                    _atomic(journal, {"state": "rolled_back", **body})
                except BaseException as recovery:  # noqa: BLE001
                    log.error(
                        "tenant_plugin_restart_recovery_unknown", error_type=type(recovery).__name__
                    )
                    _atomic(journal, {"state": "unknown", **body})
            if isinstance(exc, asyncio.CancelledError):
                raise
            if frozen:
                return {"status": "unknown", "reason": "restart_recovery_required"}
            if completed:
                return {"status": "unknown", "reason": "restart_receipt_unavailable"}
            return {
                "status": "deferred",
                "reason": "restart_rolled_back" if rolled_back else "restart_not_started",
            }
        finally:
            if not frozen:
                async with self._lock:
                    self._plugin_frozen.discard(user)
            if not completed:
                self._audit(user, "plugin_runtime_restart_deferred")

    def runtime_snapshots(self) -> dict[str, dict]:
        now_mono = time.monotonic()
        snapshots: dict[str, dict] = {}
        for user, entry in list(self._instances.items()):
            alive = all(child.poll() is None for child in entry.children)
            active_requests = len(self._request_tickets.get(user, ()))
            idle_seconds = max(0.0, now_mono - entry.last_activity_mono)
            snapshots[user] = {
                "runtime_status": "running" if alive else "stopped",
                "active_requests": active_requests,
                "last_used_at": entry.last_activity_wall,
                "idle_seconds": round(idle_seconds, 2),
            }
        for user in self._pending_cleanup:
            snapshots[user] = {
                "runtime_status": "cleanup_pending",
                "active_requests": 0,
                "last_used_at": None,
                "idle_seconds": None,
            }
        for user in list(self._hibernated_users):
            if user not in snapshots:
                snapshots[user] = {
                    "runtime_status": "hibernated",
                    "active_requests": 0,
                    "last_used_at": None,
                    "idle_seconds": None,
                }
        return snapshots

    async def hibernate_user(self, user_id: str) -> dict:
        user = self._user(user_id)
        async with self._lock:
            if user in self._pending_cleanup:
                raise RuntimeErrorSafe("runtime_start_cleanup_pending")
            if user in self._plugin_frozen:
                raise RuntimeErrorSafe("runtime_restart_deferred", 409)
            entry = self._instances.get(user)
            if entry is None:
                status = "hibernated" if user in self._hibernated_users else "stopped"
                return {
                    "ok": True,
                    "user_id": user,
                    "runtime_status": status,
                    "already_stopped": True,
                }
            if self._request_tickets.get(user):
                raise RuntimeErrorSafe("runtime_busy", 409)
            await self._hibernate_entry_locked(user, entry, event="multiuser_runtime_hibernated")
            return {
                "ok": True,
                "user_id": user,
                "runtime_status": "hibernated",
                "already_stopped": False,
            }

    async def stop(self, user_id: str) -> None:
        user = self._user(user_id)
        async with self._lock:
            if user in self._plugin_frozen:
                raise RuntimeErrorSafe("runtime_restart_deferred", 409)
            self._hibernated_users.discard(user)
            owned = self._pending_cleanup if user in self._pending_cleanup else self._instances
            if entry := owned.get(user):
                cleanup = asyncio.create_task(self._dispose(entry))
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError:
                    await cleanup
                    del owned[user]
                    raise
                except (OSError, ValueError) as exc:
                    raise RuntimeErrorSafe("runtime_stop_unverified") from exc
                del owned[user]

    def verify_tenant_key(self, user_id: str, provided_key: str) -> bool:
        if not isinstance(user_id, str) or not isinstance(provided_key, str) or not provided_key:
            return False
        entry = self._instances.get(user_id)
        if entry is None or not entry.backend.key:
            return False
        return hmac.compare_digest(provided_key, entry.backend.key)

    async def close(self) -> None:
        reaper = self._reaper_task
        self._reaper_task = None
        if reaper is not None and not reaper.done():
            reaper.cancel()
        async with self._lock:
            if self._plugin_frozen:
                raise RuntimeErrorSafe("runtime_restart_in_progress", 409)
            if self._closed:
                return
            self._closing = True
            cleanup = asyncio.create_task(self._close_owned())
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                await cleanup
                raise
        if reaper is not None:
            await asyncio.gather(reaper, return_exceptions=True)

    async def _close_owned(self) -> None:
        failures = []
        for owned in (self._instances, self._pending_cleanup):
            for user, entry in list(owned.items()):
                try:
                    await self._dispose(entry)
                    del owned[user]
                except (RuntimeErrorSafe, OSError, ValueError) as exc:
                    failures.append(exc)
                    log.error(
                        "multiuser_runtime_stop_failed",
                        code=getattr(exc, "code", "runtime_stop_unverified"),
                    )
        if failures:
            raise RuntimeErrorSafe("runtime_shutdown_incomplete")
        self._closed = True
        if self._lock_fd is not None:
            os.close(self._lock_fd)
            self._lock_fd = None
