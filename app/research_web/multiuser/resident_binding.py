"""Ownership and attachment of the original resident data for its administrator."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import subprocess
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from uuid import UUID

from core.observability import get_logger

from .accounts import AccountError, AccountStore
from .runtime import Backend, PrimaryStorage, RuntimeErrorSafe

log = get_logger(__name__)
_LEGACY_GUARD_BASE = "43589557276d2a96052feefb638ca209dc80a8be"


def read_json(path: Path) -> dict:
    """Configuration records are private, bounded, regular and never symlinked."""
    from .runtime import _read_private

    try:
        value = json.loads(_read_private(path))
        if not isinstance(value, dict):
            raise TypeError
        return value
    except (OSError, ValueError, TypeError) as exc:
        raise RuntimeErrorSafe("resident_record_invalid") from exc


def get_json(port: int, path: str) -> dict:
    """Only fixed owned loopback endpoints; proxy environment and redirects excluded."""
    import http.client

    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            raise ValueError
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise TypeError
        return value
    except (OSError, ValueError, TypeError, http.client.HTTPException) as exc:
        raise RuntimeErrorSafe("legacy_instance_unavailable") from exc
    finally:
        connection.close()


@dataclass(frozen=True)
class LegacyBinding:
    primary_user_id: str
    home: Path
    revision: str
    web_port: int
    runtime_port: int
    project: Path
    project_identity: tuple[int, int]
    data_identity: tuple[int, int]

    @property
    def data_root(self) -> Path:
        return self.home / "research-web"

    def public_config(self) -> dict:
        value = asdict(self)
        for key in ("home", "project"):
            value[key] = str(value[key])
        return value

    @classmethod
    def from_config(cls, value: dict) -> LegacyBinding:
        try:
            return cls(
                value["primary_user_id"],
                Path(value["home"]),
                value["revision"],
                value["web_port"],
                value["runtime_port"],
                Path(value["project"]),
                tuple(value["project_identity"]),
                tuple(value["data_identity"]),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeErrorSafe("legacy_binding_invalid") from exc

    @classmethod
    def discover(cls, home: Path, primary_user_id: str) -> LegacyBinding:
        config_path = home / "resident/config.json"
        service_path = home / "resident/service.json"
        config = read_json(config_path) if config_path.exists() or config_path.is_symlink() else {}
        service_cfg = (
            read_json(service_path) if service_path.exists() or service_path.is_symlink() else {}
        )
        if not config and not service_cfg:
            raise RuntimeErrorSafe("resident_record_invalid")
        current_link = home / "current"
        if current_link.is_symlink():
            project = current_link.resolve(strict=True)
        elif isinstance(config.get("project"), str):
            project = Path(config["project"])
        else:
            raise RuntimeErrorSafe("resident_record_invalid")
        raw_ports = service_cfg.get("ports")
        ports = raw_ports if isinstance(raw_ports, dict) else {}
        web_port = int(ports.get("web", config.get("web_port", 8088)))
        runtime_port = int(ports.get("runtime", config.get("runtime_port", 3081)))
        data = home / "research-web"
        revision = None
        release_meta = project / ".rwb-release.json"
        if release_meta.is_file() and not release_meta.is_symlink():
            try:
                meta = read_json(release_meta)
                if isinstance(meta.get("revision"), str):
                    revision = meta["revision"]
            except RuntimeErrorSafe:
                revision = None
        if not revision:
            manifest = read_json(home / "install/manifest.json")
            revision = manifest["code_commit"]
        return cls(
            primary_user_id,
            home,
            revision,
            web_port,
            runtime_port,
            project,
            (project.stat().st_dev, project.stat().st_ino),
            (data.stat().st_dev, data.stat().st_ino),
        )

    def _verify_storage_identity(self) -> None:
        if str(UUID(self.primary_user_id)) != self.primary_user_id:
            raise ValueError
        data_info = self.data_root.lstat()
        if (
            self.data_root.resolve() != self.data_root.absolute()
            or not stat.S_ISDIR(data_info.st_mode)
            or data_info.st_uid != os.getuid()
            or (data_info.st_dev, data_info.st_ino) != self.data_identity
        ):
            raise ValueError
        if self.project == self.home / "current" and self.project.is_symlink():
            resolved = self.project.resolve(strict=True)
            if resolved.parent != self.home / "releases":
                raise ValueError
            proj_info = resolved.lstat()
        else:
            if self.project.resolve() != self.project.absolute():
                raise ValueError
            proj_info = self.project.lstat()
        if (
            not stat.S_ISDIR(proj_info.st_mode)
            or proj_info.st_uid != os.getuid()
            or (proj_info.st_dev, proj_info.st_ino) != self.project_identity
        ):
            raise ValueError

    def _verified_manager(self):
        from ..service_manager import WebServiceManager

        self._verify_storage_identity()
        resolved_project = (
            self.project.resolve(strict=True)
            if (self.project == self.home / "current" and self.project.is_symlink())
            else self.project
        )
        config_path = self.home / "resident/config.json"
        service_path = self.home / "resident/service.json"
        config = read_json(config_path) if config_path.exists() or config_path.is_symlink() else {}
        service_cfg = (
            read_json(service_path) if service_path.exists() or service_path.is_symlink() else {}
        )
        if not config and not service_cfg:
            raise ValueError
        manifest = read_json(self.home / "install/manifest.json")
        if manifest.get("status") != "installed" or manifest.get("code_commit") != self.revision:
            raise ValueError
        if config and not service_cfg:
            if (
                config["project"] not in {str(self.project), str(resolved_project)}
                or config["web_port"] != self.web_port
                or config["runtime_port"] != self.runtime_port
            ):
                raise ValueError
            node = config["node"]
        else:
            ports = service_cfg.get("ports") if isinstance(service_cfg.get("ports"), dict) else {}
            if ports and (
                ports.get("web") != self.web_port or ports.get("runtime") != self.runtime_port
            ):
                raise ValueError
            node = service_cfg.get("node") or config.get("node")
        release_meta = resolved_project / ".rwb-release.json"
        if (
            release_meta.is_file()
            and not release_meta.is_symlink()
            and read_json(release_meta).get("revision") != self.revision
        ):
            raise ValueError
        actual = subprocess.check_output(
            ["/usr/bin/git", "-C", str(resolved_project), "rev-parse", "HEAD"],
            text=True,
            timeout=5,
        ).strip()
        if actual != self.revision:
            raise ValueError
        return WebServiceManager(
            project_root=resolved_project,
            data_root=self.data_root,
            python=str(resolved_project / ".venv/bin/python"),
            node=node,
            web_port=self.web_port,
            runtime_port=self.runtime_port,
        )

    @contextmanager
    def service_only_storage(self):
        """Fence the original supervisor and service manager before reusing its data root."""
        from research_workbench_entrypoint.resident.admission import MaintenanceBusy, file_lock

        from ..service_manager import ServiceManagerError

        active = False
        try:
            with file_lock(self.home / "resident", "supervisor.lock", exclusive=True):
                manager = self._verified_manager()
                guard = subprocess.run(
                    [
                        "/usr/bin/git",
                        "-C",
                        str(self.project),
                        "merge-base",
                        "--is-ancestor",
                        _LEGACY_GUARD_BASE,
                        self.revision,
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
                if guard.returncode != 0:
                    raise RuntimeErrorSafe("legacy_lifecycle_guard_unverified", 409)
                with manager._lifecycle_lock() as lease:
                    if not manager._other_runtime_quiescent():
                        raise RuntimeErrorSafe("legacy_other_runtime_must_be_stopped", 409)
                    if not manager._native_quiescent():
                        raise RuntimeErrorSafe("legacy_services_must_be_stopped", 409)

                    def assert_held():
                        try:
                            if not active:
                                raise ValueError
                            lease.assert_held()
                            self._verify_storage_identity()
                        except (OSError, ValueError, RuntimeError) as exc:
                            log.warning(
                                "primary_storage_lease_unverified", error_type=type(exc).__name__
                            )
                            raise RuntimeErrorSafe("primary_storage_lease_unverified") from exc

                    def retain_guard():
                        assert_held()
                        return lease.retain_for_posix_child()

                    active = True
                    try:
                        yield PrimaryStorage(
                            self.primary_user_id,
                            self.data_root,
                            self.web_port,
                            assert_held,
                            retain_guard,
                        )
                    finally:
                        active = False
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            MaintenanceBusy,
            ServiceManagerError,
            subprocess.SubprocessError,
        ) as exc:
            log.warning("primary_storage_unverified", error_type=type(exc).__name__)
            raise RuntimeErrorSafe("primary_storage_unverified") from exc

    def verify(self) -> dict:
        """Verify the actual original instance; never start, stop or adopt a process."""
        try:
            manager = self._verified_manager()
            services = manager.status()["services"]
            web_service = services.get("web")
            if not isinstance(web_service, dict) or not (
                web_service.get("ready") and web_service.get("running")
            ):
                raise ValueError
            runtime_service = services.get("runtime")
            if runtime_service is not None and not (
                isinstance(runtime_service, dict)
                and runtime_service.get("ready")
                and runtime_service.get("running")
            ):
                raise ValueError
            state = get_json(self.web_port, "/api/research/resident")
            runtime = get_json(self.web_port, "/api/research/runtime")
            external_harness_runtime = (
                runtime.get("execution_engine") == "external_harness"
                or runtime.get("execution_mode") == "external_harness"
            )
            runtime_ready = (
                runtime.get("connected") is True
                and runtime.get("health_check_passed") is True
                and (runtime.get("owned_runtime") is True or external_harness_runtime)
            )
            if (
                state.get("enabled") is not True
                or state.get("revision") != self.revision
                or not runtime_ready
            ):
                raise ValueError
            return state
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
            log.warning("multiuser_legacy_binding_unverified", error_type=type(exc).__name__)
            raise RuntimeErrorSafe("legacy_instance_unverified") from exc


class AttachedPool:
    """Primary keeps its original directory and key namespace; others use the private pool."""

    def __init__(self, accounts: AccountStore, private_pool, binding: LegacyBinding, revision: str):
        self.accounts, self.private_pool, self.binding, self.revision = (
            accounts,
            private_pool,
            binding,
            revision,
        )
        primary = accounts.get_user(binding.primary_user_id)
        if primary.role != "admin" or not primary.enabled:
            raise RuntimeErrorSafe("legacy_owner_account_invalid")
        self.primary_user_id = primary.id
        if getattr(private_pool, "primary_user_id", None) is None:
            private_pool.primary_user_id = primary.id
        self.service_only = getattr(getattr(private_pool, "config", None), "service_only", False)
        if self.service_only:
            storage = private_pool.config.primary_storage
            if (
                storage is None
                or storage.user_id != primary.id
                or storage.data_root != binding.data_root
            ):
                raise RuntimeErrorSafe("primary_storage_unverified")
        project = private_pool.config.project if self.service_only else binding.project
        self.primary_ui = project / "app/research_web/ui"
        self._verification_lock = asyncio.Lock()
        self._verified_at = 0.0

    async def _verify(self) -> None:
        async with self._verification_lock:
            if time.monotonic() - self._verified_at < 3:
                return
            if self.service_only:
                await self.private_pool.backend_for(self.primary_user_id)
            else:
                await asyncio.to_thread(self.binding.verify)
            self._verified_at = time.monotonic()

    async def start(self) -> None:
        for attempt in range(30):
            try:
                await self._verify()
                return
            except RuntimeErrorSafe:
                if attempt == 29:
                    raise
                await asyncio.sleep(2)

    async def backend_for(self, user_id: str) -> Backend:
        if user_id == self.primary_user_id and not self.service_only:
            await self._verify()
            # The original loopback service retains its resident authentication
            # contract. It is reachable externally only through this gateway.
            return Backend(f"http://127.0.0.1:{self.binding.web_port}", "")
        return await self.private_pool.backend_for(user_id)

    async def backend_for_readonly(self, user_id: str) -> Backend:
        """Reverify the existing primary or use the private pool's no-start lookup."""
        if user_id == self.primary_user_id and not self.service_only:
            async with self._verification_lock:
                await asyncio.to_thread(self.binding.verify)
            return Backend(f"http://127.0.0.1:{self.binding.web_port}", "")
        lookup = getattr(self.private_pool, "backend_for_readonly", None)
        if not callable(lookup):
            log.warning("multiuser_readonly_lookup_unavailable")
            raise RuntimeErrorSafe("readonly_runtime_lookup_required")
        return await lookup(user_id)

    async def health(self) -> dict:
        # Anonymous probes must never run subprocesses or touch the old runtime.
        return {
            "status": "ready" if self._verified_at else "starting",
            "revision": self.revision,
            "primary_last_verified": bool(self._verified_at),
            "alphadesk_qa": getattr(
                getattr(self.private_pool, "config", None), "alphadesk_qa", False
            ),
            **({"execution_mode": "external"} if self.service_only else {}),
        }

    def runtime_snapshots(self) -> dict[str, dict]:
        getter = getattr(self.private_pool, "runtime_snapshots", None)
        snaps = dict(getter()) if callable(getter) else {}
        if not self.service_only and self.primary_user_id not in snaps:
            snaps[self.primary_user_id] = {
                "runtime_status": "running" if self._verified_at else "stopped",
                "active_requests": 0,
                "last_used_at": None,
                "idle_seconds": None,
            }
        return snaps

    async def hibernate_user(self, user_id: str) -> dict:
        if user_id == self.primary_user_id:
            raise AccountError("primary_account_protected", 409)
        hibernate = getattr(self.private_pool, "hibernate_user", None)
        if not callable(hibernate):
            await self.private_pool.stop(user_id)
            return {"ok": True, "user_id": user_id, "runtime_status": "hibernated"}
        return await hibernate(user_id)

    async def stop(self, user_id: str) -> None:
        if user_id == self.primary_user_id:
            raise AccountError("primary_account_protected", 409)
        await self.private_pool.stop(user_id)

    async def request_started(self, user_id: str, backend: Backend) -> str | None:
        if user_id == self.primary_user_id and not self.service_only:
            return None
        starter = getattr(self.private_pool, "request_started", None)
        if callable(starter):
            return await starter(user_id, backend)
        return None

    async def request_finished(self, user_id: str, ticket: str | None) -> None:
        if ticket is None or (user_id == self.primary_user_id and not self.service_only):
            return
        finisher = getattr(self.private_pool, "request_finished", None)
        if callable(finisher):
            await finisher(user_id, ticket)

    async def sweep_idle(self) -> list[str]:
        sweeper = getattr(self.private_pool, "sweep_idle", None)
        if callable(sweeper):
            return await sweeper()
        return []

    def verify_tenant_key(self, user_id: str, provided_key: str) -> bool:
        verify = getattr(self.private_pool, "verify_tenant_key", None)
        return bool(callable(verify) and verify(user_id, provided_key))

    async def close(self) -> None:
        await self.private_pool.close()
