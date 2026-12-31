"""Immutable release-slot local deployment, rollback, recovery, and status."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from app.research_web import RUNTIME_CONTRACT
from research_workbench_entrypoint.web_contract import (
    environment_marker_valid,
    listener_pids,
    node_version_issue,
    probe_process,
)

from ._deploy_config import (
    _configured_local_data_read,
    _configured_local_data_read_from_home,
    _configured_openbb_python,
    _configured_openbb_python_from_home,
    _discover_primary_user_id,
    _has_control_chars,
    _is_executable_file,
    _normalize_executable_file,
    _parse_bool_env,
    _reconstruct_configs_for_slot,
    _refresh_snapshot_binding_devices,
    _resolve_ports,
    _restore_snapshot_or_reconstruct,
    _sync_runtime_configs,
    _validate_openbb_python,
    load_or_init_service_config,
)
from ._deploy_env import (
    _build_shell_assets_with_cache,
    _clone_source_slot,
    _copy_dir_fast,
    _count_loose_git_objects,
    _discover_node24,
    _discover_python312,
    _plain_file_sha256,
    _preflight_source_clone_check,
    _prune_shell_node_modules_caches,
    _resolve_clone_timeout,
    _resolve_loose_object_warn_threshold,
    _rewrite_venv_paths,
    _seed_local_caches,
    _shell_node_modules_cache_root,
    _shell_node_modules_cache_valid,
    _store_shell_node_modules_cache,
    _temp_environ,
)
from ._deploy_ops import _verify_deployed_live_smoke, recover, rollback
from ._deploy_process import (
    _acquire_cutover_idle,
    _check_gateway_children,
    _http_get_json,
    _is_resident_busy,
    _is_resident_busy_detail,
    _is_transient_public_probe_only,
    _port_in_use,
    _prune_releases,
    _record_state,
    _slot_revision,
    _slot_status,
    _start_gateway,
    _start_web_and_runtime,
    _stop_gateway,
    _stop_web_and_runtime,
    _verify_ci_for_revision,
    _wait_ports_closed,
    status,
)
from .admission import file_lock, private_root
from .evidence import SHA, UpdateBlocked

log = logging.getLogger(__name__)

DEFAULT_WEB_PORT = 8088
DEFAULT_RUNTIME_PORT = 3081
DEFAULT_GATEWAY_PORT = 8089
DEFAULT_KEEP_RELEASES = 3
DEFAULT_WAIT_TIMEOUT = 300.0
DEFAULT_CLONE_TIMEOUT = 300
CLONE_TIMEOUT_ENV = "RWB_RESIDENT_CLONE_TIMEOUT"
LOOSE_OBJECT_WARN_THRESHOLD = 5000
LOOSE_OBJECT_WARN_ENV = "RWB_RESIDENT_LOOSE_OBJECT_WARN"
GATEWAY_LABEL = "com.research-workbench.multiuser-server"
RELEASE_META_FILE = ".rwb-release.json"
DEPLOY_JOURNAL_FILE = "deploy-journal.json"
SERVICE_CONFIG_FILE = "service.json"
ENVIRONMENT_MARKER = ".rwb-web-environment.json"
SHELL_NODE_MODULES_CACHE_DIR = "shell-node-modules-cache"
SHELL_NODE_MODULES_CACHE_META = ".rwb-cache-meta.json"
DEFAULT_KEEP_NODE_MODULES_CACHES = 3
OPENBB_PYTHON_ENV = "RWB_OPENBB_PYTHON"
LOCAL_DATA_READ_ENV = "RWB_LOCAL_DATA_READ_ENABLED"
CJPY_VERSION = RUNTIME_CONTRACT.cjpy_version
CJPY_WHEEL = f"cjpy-{CJPY_VERSION}-py3-none-any.whl"
CJPY_SHA256 = RUNTIME_CONTRACT.cjpy_sha256

__all__ = [
    "CJPY_SHA256",
    "CJPY_VERSION",
    "CJPY_WHEEL",
    "CLONE_TIMEOUT_ENV",
    "DEFAULT_CLONE_TIMEOUT",
    "DEFAULT_GATEWAY_PORT",
    "DEFAULT_KEEP_NODE_MODULES_CACHES",
    "DEFAULT_KEEP_RELEASES",
    "DEFAULT_RUNTIME_PORT",
    "DEFAULT_WAIT_TIMEOUT",
    "DEFAULT_WEB_PORT",
    "DEPLOY_JOURNAL_FILE",
    "ENVIRONMENT_MARKER",
    "GATEWAY_LABEL",
    "LOCAL_DATA_READ_ENV",
    "LOOSE_OBJECT_WARN_ENV",
    "LOOSE_OBJECT_WARN_THRESHOLD",
    "OPENBB_PYTHON_ENV",
    "RELEASE_META_FILE",
    "RUNTIME_CONTRACT",
    "SERVICE_CONFIG_FILE",
    "SHA",
    "SHELL_NODE_MODULES_CACHE_DIR",
    "SHELL_NODE_MODULES_CACHE_META",
    "UpdateBlocked",
    "_acquire_cutover_idle",
    "_atomic_json",
    "_atomic_symlink",
    "_build_shell_assets_with_cache",
    "_check_gateway_children",
    "_clone_source_slot",
    "_command_version",
    "_configured_local_data_read",
    "_configured_local_data_read_from_home",
    "_configured_openbb_python",
    "_configured_openbb_python_from_home",
    "_copy_dir_fast",
    "_count_loose_git_objects",
    "_discover_node24",
    "_discover_primary_user_id",
    "_discover_python312",
    "_has_control_chars",
    "_http_get_json",
    "_is_executable_file",
    "_is_resident_busy",
    "_is_resident_busy_detail",
    "_is_transient_public_probe_only",
    "_normalize_executable_file",
    "_parse_bool_env",
    "_plain_file_sha256",
    "_port_in_use",
    "_preflight_source_clone_check",
    "_prune_releases",
    "_prune_shell_node_modules_caches",
    "_read_private_json",
    "_reconstruct_configs_for_slot",
    "_record_state",
    "_refresh_snapshot_binding_devices",
    "_resolve_clone_timeout",
    "_resolve_loose_object_warn_threshold",
    "_resolve_ports",
    "_resolve_real_user_home",
    "_restore_snapshot_or_reconstruct",
    "_rewrite_venv_paths",
    "_run_git",
    "_sandbox_credential_env",
    "_seed_local_caches",
    "_sha256_file",
    "_shell_node_modules_cache_root",
    "_shell_node_modules_cache_valid",
    "_slot_revision",
    "_slot_status",
    "_start_gateway",
    "_start_web_and_runtime",
    "_stop_gateway",
    "_stop_web_and_runtime",
    "_store_shell_node_modules_cache",
    "_sync_directory",
    "_sync_runtime_configs",
    "_temp_environ",
    "_validate_home_tree",
    "_validate_openbb_python",
    "_verify_ci_for_revision",
    "_verify_deployed_live_smoke",
    "_wait_ports_closed",
    "default_research_home",
    "deploy",
    "environment_marker_valid",
    "file_lock",
    "listener_pids",
    "load_or_init_service_config",
    "node_version_issue",
    "private_root",
    "probe_process",
    "recover",
    "rollback",
    "status",
]


def default_research_home() -> Path:
    configured = os.environ.get("RESEARCH_HOME")
    if configured:
        return Path(configured).expanduser()
    return Path.home() / ".research-workbench"


def _resolve_real_user_home() -> Path | None:
    if os.name != "posix":
        return None
    try:
        import pwd

        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, OSError):
        return None


def _sandbox_credential_env(home: Path, *, no_launchd: bool = False) -> dict[str, str]:
    if os.environ.get("RESEARCH_CREDENTIAL_HOME"):
        return {}
    real_home = _resolve_real_user_home()
    home_resolved = home.expanduser().resolve()
    is_live_home = (
        real_home is not None and home_resolved == (real_home / ".research-workbench").resolve()
    )
    keychain_dir = (
        (real_home / "Library/Keychains")
        if is_live_home and real_home is not None
        else (Path.home() / "Library/Keychains")
    )
    keychain_missing = sys.platform == "darwin" and not keychain_dir.is_dir()
    if no_launchd or keychain_missing or not is_live_home:
        cred_dir = home_resolved / "credentials"
        private_root(cred_dir)
        return {"RESEARCH_CREDENTIAL_HOME": str(cred_dir)}
    return {}


def _sync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_json(path: Path, value: dict[str, Any]) -> None:
    private_root(path.parent)
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_name, 0o600)
        os.replace(temp_name, path)
        _sync_directory(path.parent)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _atomic_symlink(target: Path, link_path: Path) -> None:
    private_root(link_path.parent)
    temp_link = link_path.parent / f".{link_path.name}.tmp-{uuid4().hex}"
    try:
        os.symlink(str(target), temp_link)
        os.replace(temp_link, link_path)
        _sync_directory(link_path.parent)
    finally:
        if temp_link.is_symlink() or temp_link.exists():
            temp_link.unlink(missing_ok=True)


def _read_private_json(path: Path, *, max_bytes: int = 256 * 1024) -> dict[str, Any]:
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise UpdateBlocked("resident_record_missing") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise UpdateBlocked("resident_record_unsafe")
    if os.name == "posix" and (
        info.st_uid != os.getuid() or info.st_nlink != 1 or bool(info.st_mode & 0o022)
    ):
        raise UpdateBlocked("resident_record_unsafe")
    if info.st_size > max_bytes:
        raise UpdateBlocked("resident_record_too_large")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise UpdateBlocked("resident_record_invalid") from exc
    if not isinstance(value, dict):
        raise UpdateBlocked("resident_record_invalid")
    return value


def _validate_home_tree(home: Path) -> None:
    private_root(home)
    for sub in (
        "resident",
        "server",
        "install",
        "research-web",
        "releases",
        "run",
        "logs",
        "credentials",
        "runtime",
        "toolchain",
    ):
        candidate = home / sub
        if candidate.exists() or candidate.is_symlink():
            private_root(candidate)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _run_git(cwd: Path, *args: str, timeout: int = 60) -> str:
    try:
        completed = subprocess.run(
            ["/usr/bin/git", "-c", "gc.auto=0", "-c", "maintenance.auto=false", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise UpdateBlocked("resident_git_unavailable") from exc
    if completed.returncode != 0:
        raise UpdateBlocked("resident_git_failed")
    return completed.stdout.strip()


def _command_version(path: Path) -> str | None:
    if not path.is_file() or not os.access(path, os.X_OK):
        return None
    try:
        completed = subprocess.run(
            [str(path), "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return (completed.stdout or completed.stderr).strip() or None


def deploy(
    home: Path,
    *,
    source: Path,
    ref: str = "HEAD",
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
    openbb_python: str | None = None,
    local_data_read_enabled: bool | None = None,
    no_launchd: bool = False,
    verify_ci: bool = False,
    allow_unpushed: bool = False,
    wait: bool = False,
    wait_timeout: float | None = None,
    keep_releases: int = DEFAULT_KEEP_RELEASES,
) -> tuple[dict[str, Any], int]:
    home = home.expanduser().absolute()
    _validate_home_tree(home)
    resident_root = home / "resident"
    private_root(resident_root)

    for jname in (DEPLOY_JOURNAL_FILE, "transaction.json"):
        jpath = resident_root / jname
        if jpath.exists() or jpath.is_symlink():
            raise UpdateBlocked("resident_recovery_required")

    source = source.expanduser().resolve()
    if not source.is_dir() or not (source / ".git").exists():
        raise UpdateBlocked("resident_source_invalid")
    if _run_git(source, "status", "--porcelain=v1", "--untracked-files=all"):
        raise UpdateBlocked("resident_source_dirty")

    try:
        target_sha = _run_git(source, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    except UpdateBlocked as exc:
        raise UpdateBlocked("resident_invalid_ref") from exc
    if not SHA.fullmatch(target_sha):
        raise UpdateBlocked("resident_invalid_ref")

    if not allow_unpushed:
        remotes = _run_git(source, "remote")
        if remotes:
            branches = _run_git(source, "branch", "-r", "--contains", target_sha)
            if not branches:
                raise UpdateBlocked("resident_revision_not_pushed")
    if verify_ci:
        _verify_ci_for_revision(source, target_sha)

    previous_service_cfg: dict[str, Any] | None = None
    previous_service_openbb = ""
    previous_local_data_read = False
    service_cfg_path = home / "resident" / SERVICE_CONFIG_FILE
    if service_cfg_path.is_file() and not service_cfg_path.is_symlink():
        try:
            previous_service_cfg = _read_private_json(service_cfg_path)
            previous_service_openbb, _ = _configured_openbb_python(previous_service_cfg)
            previous_local_data_read = _configured_local_data_read(previous_service_cfg)
        except UpdateBlocked:
            previous_service_cfg = None
            previous_service_openbb = ""
            previous_local_data_read = False
    service_cfg = load_or_init_service_config(
        home,
        web_port=web_port,
        runtime_port=runtime_port,
        gateway_port=gateway_port,
        openbb_python=openbb_python,
        local_data_read_enabled=local_data_read_enabled,
        persist=False,
        adopt_env=True,
    )
    configured_openbb, _ = _configured_openbb_python(service_cfg)
    openbb_changed = configured_openbb != previous_service_openbb
    configured_local_data_read = _configured_local_data_read(service_cfg)
    local_data_read_changed = configured_local_data_read != previous_local_data_read
    w_port, r_port, g_port = _resolve_ports(
        service_cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    origin = str(service_cfg.get("origin") or f"http://127.0.0.1:{g_port}")

    # Short-circuit idempotent same-SHA redeploy if already active & healthy
    current_link = home / "current"
    if not openbb_changed and not local_data_read_changed and current_link.is_symlink():
        try:
            active_slot = current_link.resolve(strict=True)
            if _slot_revision(active_slot) == target_sha:
                web_res = _http_get_json(w_port, "/api/research/resident", timeout=2.0)
                host_hdr = urlsplit(origin).netloc or f"127.0.0.1:{g_port}"
                gw_ok = True
                if (home / "server" / "accounts.sqlite3").is_file():
                    gw_res = _http_get_json(g_port, "/api/server/health", host_header=host_hdr)
                    gw_ok = bool(
                        gw_res is not None
                        and gw_res[0] == 200
                        and gw_res[1].get("status") == "ready"
                        and gw_res[1].get("revision") == target_sha
                    )
                if (
                    web_res is not None
                    and web_res[0] == 200
                    and web_res[1].get("revision") == target_sha
                    and gw_ok
                ):
                    return (
                        {
                            "ok": True,
                            "status": "deployed",
                            "unchanged": True,
                            "revision": target_sha,
                            "slot": active_slot.name,
                            "current": str(active_slot),
                            "previous": (
                                str((home / "previous").resolve())
                                if (home / "previous").is_symlink()
                                else None
                            ),
                            "venv_reused": True,
                            "install_mode": "unchanged",
                        },
                        0,
                    )
        except OSError:
            pass

    # Pre-check cutover idle / wait budget before spending time cloning & building Phase 1
    pre_old_revision: str | None = None
    if current_link.is_symlink():
        try:
            pre_old_revision = _slot_revision(current_link.resolve(strict=True))
        except OSError:
            pre_old_revision = None
    try:
        pre_admitted = _acquire_cutover_idle(
            home, resident_root, w_port, r_port, wait=wait, wait_timeout=wait_timeout
        )
    except UpdateBlocked as exc:
        if str(exc) == "resident_wait_timeout":
            return (
                {
                    "ok": False,
                    "status": "deferred",
                    "reason": "resident_wait_timeout",
                    "revision": pre_old_revision,
                },
                1,
            )
        raise
    if not pre_admitted:
        return (
            {
                "ok": False,
                "status": "deferred",
                "reason": "resident_busy",
                "revision": pre_old_revision,
            },
            0,
        )

    # Phase 1: Online pre-staging while existing services remain online
    releases_dir = home / "releases"
    private_root(releases_dir)
    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    slot_name = f"{target_sha[:8]}-{ts}"
    slot = releases_dir / slot_name
    suffix = 1
    while slot.exists() or slot.is_symlink():
        suffix += 1
        slot_name = f"{target_sha[:8]}-{ts}_{suffix}"
        slot = releases_dir / slot_name

    from scripts.setup_web import SetupWebInstaller

    py312 = _discover_python312()
    node_bin = _discover_node24(home, service_cfg)
    cache_env = _seed_local_caches(home)

    try:
        _clone_source_slot(source, slot)
        os.chmod(slot, 0o700)
        _run_git(slot, "checkout", "--detach", target_sha)
        _run_git(slot, "config", "gc.auto", "0")
        _run_git(slot, "config", "maintenance.auto", "false")
        exclude_path = slot / ".git" / "info" / "exclude"
        exclude_path.parent.mkdir(parents=True, exist_ok=True)
        existing_exclude = (
            exclude_path.read_text(encoding="utf-8") if exclude_path.is_file() else ""
        )
        if RELEASE_META_FILE not in existing_exclude.splitlines():
            with exclude_path.open("a", encoding="utf-8") as stream:
                if existing_exclude and not existing_exclude.endswith("\n"):
                    stream.write("\n")
                stream.write(f"{RELEASE_META_FILE}\n")

        slot_resolved = slot.resolve(strict=True)
        with _temp_environ(cache_env):
            installer = SetupWebInstaller(
                project_root=slot_resolved,
                data_home=home,
                python_executable=py312,
                node_executable=node_bin,
                web_port=w_port,
            )

            new_lock_sha = _sha256_file(slot_resolved / "requirements/web.lock")
            bundle = installer.verify_cjpy_bundle()
            prev_active: Path | None = None
            prev_venv: Path | None = None
            can_fast_reuse = False
            if current_link.is_symlink():
                try:
                    prev_active = current_link.resolve(strict=True)
                    prev_venv = prev_active / ".venv"
                    prev_lock = prev_active / "requirements/web.lock"
                    prev_meta_path = prev_active / RELEASE_META_FILE
                    prev_meta = (
                        _read_private_json(prev_meta_path)
                        if prev_meta_path.is_file() and not prev_meta_path.is_symlink()
                        else {}
                    )
                    prev_lock_sha = prev_meta.get("web_lock_sha256") or (
                        _sha256_file(prev_lock) if prev_lock.is_file() else None
                    )
                    prev_cjpy = (
                        prev_meta.get("cjpy_version", CJPY_VERSION),
                        prev_meta.get("cjpy_sha256", CJPY_SHA256),
                    )
                    can_fast_reuse = bool(
                        prev_lock_sha == new_lock_sha
                        and prev_cjpy == (bundle["version"], bundle["sha256"])
                        and environment_marker_valid(prev_venv, prev_active)
                        and (prev_venv / "bin/python").is_file()
                    )
                except (OSError, UpdateBlocked):
                    can_fast_reuse = False

            node_ver_for_cache = _command_version(node_bin) or "v24.0.0"

            def _prepare_node_assets() -> bool:
                reused = _build_shell_assets_with_cache(
                    home,
                    slot_resolved,
                    installer,
                    node_version=node_ver_for_cache,
                )
                installer.install_ai_news_dependencies()
                return reused

            prepared_env_py: Path | None = None
            preinstalled_py_state: dict[str, str] | None = None
            with ThreadPoolExecutor(max_workers=2) as pool:
                node_future = pool.submit(_prepare_node_assets)

                def _prepare_and_install_python() -> tuple[Path, dict[str, str] | None]:
                    env_py_local = installer.prepare_environment()
                    sig = inspect.signature(installer.install_python_dependencies)
                    if "before_root_install" in sig.parameters:
                        py_state_local = installer.install_python_dependencies(
                            env_py_local,
                            before_root_install=node_future.result,
                        )
                        return env_py_local, py_state_local
                    return env_py_local, None

                env_future = None if can_fast_reuse else pool.submit(_prepare_and_install_python)
                shell_node_modules_reused = bool(node_future.result())
                if env_future is not None:
                    prepared_env_py, preinstalled_py_state = env_future.result()

            venv_reused = False
            install_mode = "full_install"

            if can_fast_reuse and prev_venv is not None:
                try:
                    _copy_dir_fast(prev_venv, slot_resolved / ".venv")
                    _rewrite_venv_paths(prev_venv, slot_resolved / ".venv", slot_resolved)
                    env_py = slot_resolved / ".venv/bin/python"
                    py_env = installer._python_subprocess_environment()
                    for cmd, fail_code in (
                        (
                            [
                                str(env_py),
                                "-m",
                                "pip",
                                "uninstall",
                                "--yes",
                                "research-workbench",
                            ],
                            "resident_fast_reuse_uninstall_failed",
                        ),
                        (
                            [
                                str(env_py),
                                "-m",
                                "pip",
                                "install",
                                "--no-index",
                                "--no-deps",
                                "--no-build-isolation",
                                str(slot_resolved),
                            ],
                            "resident_fast_reuse_install_failed",
                        ),
                    ):
                        res = subprocess.run(
                            cmd,
                            cwd=slot_resolved,
                            env=py_env,
                            capture_output=True,
                            text=True,
                            timeout=180,
                            check=False,
                        )
                        if res.returncode != 0:
                            raise UpdateBlocked(fail_code)
                    venv_reused = True
                    install_mode = "fast_reuse"
                except UpdateBlocked:
                    raise
                except Exception as exc:  # noqa: BLE001
                    log.warning("resident_fast_venv_reuse_fallback error=%s", type(exc).__name__)
                    shutil.rmtree(slot_resolved / ".venv", ignore_errors=True)
                    venv_reused = False

            if not venv_reused:
                if preinstalled_py_state is not None:
                    py_state = preinstalled_py_state
                else:
                    env_py = prepared_env_py or installer.prepare_environment()
                    py_state = installer.install_python_dependencies(env_py)
                new_lock_sha = py_state["lock_sha256"]

            smoke_env = installer._python_subprocess_environment()
            smoke_env.pop("PYTHONDONTWRITEBYTECODE", None)
            smoke_env.pop("PYTHONPATH", None)
            smoke = subprocess.run(
                [
                    str(slot_resolved / ".venv/bin/python"),
                    "-c",
                    "from app.research_web.main import app; assert app is not None",
                ],
                cwd=slot_resolved,
                env=smoke_env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if smoke.returncode != 0:
                log.error("resident_smoke_import_failed stderr=%s", smoke.stderr[-1000:])
                raise UpdateBlocked("resident_smoke_import_failed")

            release_meta = {
                "schema_version": 1,
                "revision": target_sha,
                "short_revision": target_sha[:8],
                "slot": slot_name,
                "source": str(source),
                "web_lock_sha256": new_lock_sha,
                "cjpy_version": bundle["version"],
                "cjpy_sha256": bundle["sha256"],
                "install_mode": install_mode,
                "created_at": datetime.now(UTC).isoformat(),
            }
            _atomic_json(slot_resolved / RELEASE_META_FILE, release_meta)
    except Exception:
        shutil.rmtree(slot, ignore_errors=True)
        raise

    py_ver = (
        _command_version(py312)
        or f"{RUNTIME_CONTRACT.python_major}.{RUNTIME_CONTRACT.python_minor}"
    )
    node_ver = _command_version(node_bin) or "v24.0.0"

    # Phase 2: Fenced cutover
    with file_lock(resident_root, "supervisor.lock", exclusive=True):
        old_slot: Path | None = None
        old_revision: str | None = None
        if current_link.is_symlink():
            try:
                old_slot = current_link.resolve(strict=True)
                old_revision = _slot_revision(old_slot)
            except OSError:
                old_slot = None

        try:
            admitted = _acquire_cutover_idle(
                home, resident_root, w_port, r_port, wait=wait, wait_timeout=wait_timeout
            )
        except UpdateBlocked as exc:
            if str(exc) == "resident_wait_timeout":
                shutil.rmtree(slot, ignore_errors=True)
                return (
                    {
                        "ok": False,
                        "status": "deferred",
                        "reason": "resident_wait_timeout",
                        "revision": old_revision,
                    },
                    1,
                )
            shutil.rmtree(slot, ignore_errors=True)
            raise
        if not admitted:
            shutil.rmtree(slot, ignore_errors=True)
            return (
                {
                    "ok": False,
                    "status": "deferred",
                    "reason": "resident_busy",
                    "revision": old_revision,
                },
                0,
            )

        manifest_snap = (
            _read_private_json(home / "install" / "manifest.json")
            if (home / "install" / "manifest.json").is_file()
            else None
        )
        resident_snap = (
            _read_private_json(home / "server" / "resident.json")
            if (home / "server" / "resident.json").is_file()
            else None
        )
        endpoints_snap = (
            _read_private_json(home / "install" / "endpoints.json")
            if (home / "install" / "endpoints.json").is_file()
            else None
        )
        prev_link = home / "previous"
        old_previous_target: Path | None = None
        if prev_link.is_symlink():
            try:
                old_previous_target = prev_link.resolve(strict=True)
            except OSError:
                old_previous_target = None

        journal_path = resident_root / DEPLOY_JOURNAL_FILE
        journal = {
            "schema_version": 1,
            "phase": "switching",
            "previous_release": str(old_slot) if old_slot else None,
            "target_release": str(slot_resolved),
            "previous_revision": old_revision,
            "target_revision": target_sha,
            "manifest_snapshot": manifest_snap,
            "resident_snapshot": resident_snap,
            "endpoints_snapshot": endpoints_snap,
            "service_config_snapshot": previous_service_cfg,
            "started_at": datetime.now(UTC).isoformat(),
        }

        with file_lock(resident_root, "admission.lock", exclusive=True):
            try:
                _check_gateway_children(home)
            except UpdateBlocked:
                shutil.rmtree(slot, ignore_errors=True)
                raise
            _atomic_json(journal_path, journal)
            try:
                _stop_gateway(home, g_port, no_launchd=no_launchd)
                _stop_web_and_runtime(
                    home,
                    [p for p in (old_slot, slot_resolved) if p is not None],
                    w_port,
                    r_port,
                    node_bin,
                )
                if old_slot is not None and old_slot != slot_resolved:
                    _atomic_symlink(old_slot, prev_link)
                _atomic_symlink(slot_resolved, current_link)
                _atomic_json(service_cfg_path, service_cfg)
                _sync_runtime_configs(
                    home,
                    slot_resolved,
                    target_sha,
                    web_lock_sha256=new_lock_sha,
                    cjpy_version=bundle["version"],
                    cjpy_sha256=bundle["sha256"],
                    python_version=py_ver,
                    node_version=node_ver,
                    node_bin=node_bin,
                    service_cfg=service_cfg,
                    web_port=w_port,
                    runtime_port=r_port,
                    gateway_port=g_port,
                )
                _start_web_and_runtime(
                    home, slot_resolved, None, node_bin, w_port, r_port, target_sha
                )
                _start_gateway(
                    home,
                    current_link,
                    node_bin,
                    g_port,
                    origin,
                    target_sha,
                    no_launchd=no_launchd,
                )
                live_smoke = _verify_deployed_live_smoke(
                    f"http://127.0.0.1:{w_port}",
                    target_sha,
                )
            except Exception as exc:
                log.exception("resident_cutover_failed_rolling_back")
                if old_slot is not None and old_revision is not None and old_slot.is_dir():
                    try:
                        _stop_gateway(home, g_port, no_launchd=no_launchd)
                        _stop_web_and_runtime(
                            home, [slot_resolved, old_slot], w_port, r_port, node_bin
                        )
                        _atomic_symlink(old_slot, current_link)
                        if old_previous_target is not None and old_previous_target.is_dir():
                            _atomic_symlink(old_previous_target, prev_link)
                        elif prev_link.is_symlink():
                            prev_link.unlink(missing_ok=True)
                        if previous_service_cfg is not None:
                            _atomic_json(service_cfg_path, previous_service_cfg)
                        restored_dsh, restored_node = _restore_snapshot_or_reconstruct(
                            home,
                            old_slot,
                            old_revision,
                            journal,
                            previous_service_cfg or service_cfg,
                            w_port,
                            r_port,
                            g_port,
                        )
                        _start_web_and_runtime(
                            home,
                            old_slot,
                            restored_dsh,
                            restored_node,
                            w_port,
                            r_port,
                            old_revision,
                        )
                        _start_gateway(
                            home,
                            current_link,
                            restored_node,
                            g_port,
                            origin,
                            old_revision,
                            no_launchd=no_launchd,
                        )
                        shutil.rmtree(slot_resolved, ignore_errors=True)
                        journal_path.unlink(missing_ok=True)
                        _sync_directory(resident_root)
                        _record_state(
                            home,
                            "rolled_back",
                            deployed=old_revision,
                            failed_candidate=target_sha,
                            reason=str(exc),
                        )
                    except Exception:
                        log.exception("resident_auto_rollback_failed_keeping_journal")
                        raise UpdateBlocked("resident_auto_rollback_failed") from exc
                else:
                    try:
                        _stop_gateway(home, g_port, no_launchd=no_launchd)
                        _stop_web_and_runtime(home, [slot_resolved], w_port, r_port, node_bin)
                    except Exception:
                        log.warning("resident_initial_deploy_cleanup_failed", exc_info=True)
                    if previous_service_cfg is not None:
                        _atomic_json(service_cfg_path, previous_service_cfg)
                    elif service_cfg_path.is_file() and not service_cfg_path.is_symlink():
                        service_cfg_path.unlink(missing_ok=True)
                    if current_link.is_symlink() and current_link.resolve() == slot_resolved:
                        current_link.unlink(missing_ok=True)
                    shutil.rmtree(slot_resolved, ignore_errors=True)
                    journal_path.unlink(missing_ok=True)
                    _sync_directory(resident_root)
                raise UpdateBlocked(
                    str(exc) if isinstance(exc, UpdateBlocked) else "resident_cutover_failed"
                ) from exc

            journal_path.unlink(missing_ok=True)
            _sync_directory(resident_root)

        pruned = _prune_releases(home, keep_releases)
        _record_state(home, "ready", deployed=target_sha, slot=slot_name)
        return (
            {
                "ok": True,
                "status": "deployed",
                "revision": target_sha,
                "slot": slot_name,
                "current": str(slot_resolved),
                "previous": str(old_slot) if old_slot and old_slot != slot_resolved else None,
                "venv_reused": venv_reused,
                "shell_node_modules_reused": shell_node_modules_reused,
                "install_mode": install_mode,
                "pruned": pruned,
                "live_smoke": live_smoke,
            },
            0,
        )
