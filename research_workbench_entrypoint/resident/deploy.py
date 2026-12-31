"""Immutable release-slot local deployment, rollback, recovery, and status."""

from __future__ import annotations

import copy
import errno
import hashlib
import http.client
import inspect
import json
import logging
import os
import plistlib
import re
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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

from .admission import file_lock, private_root
from .evidence import SHA, UpdateBlocked

log = logging.getLogger(__name__)

DEFAULT_WEB_PORT = 8088
DEFAULT_RUNTIME_PORT = 3081
DEFAULT_GATEWAY_PORT = 8089
DEFAULT_KEEP_RELEASES = 3
DEFAULT_WAIT_TIMEOUT = 300.0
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


def _discover_python312(preferred: Path | None = None) -> Path:
    expected = (RUNTIME_CONTRACT.python_major, RUNTIME_CONTRACT.python_minor)
    candidates: list[Path] = []
    if preferred is not None:
        candidates.append(preferred)
    env_py = os.environ.get("RESEARCH_PYTHON_BINARY")
    if env_py:
        candidates.append(Path(env_py).expanduser())
    if sys.version_info[:2] == expected:
        candidates.append(Path(sys.executable))
    which_312 = shutil.which(f"python{expected[0]}.{expected[1]}")
    if which_312:
        candidates.append(Path(which_312))
    candidates.extend(
        [
            Path(f"/opt/homebrew/bin/python{expected[0]}.{expected[1]}"),
            Path(
                f"/opt/homebrew/opt/python@{expected[0]}.{expected[1]}/bin/python{expected[0]}.{expected[1]}"
            ),
            Path(f"/usr/local/bin/python{expected[0]}.{expected[1]}"),
            Path(
                f"/Library/Frameworks/Python.framework/Versions/{expected[0]}.{expected[1]}/bin/python3"
            ),
        ]
    )
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = Path(os.path.abspath(candidate))
        if resolved in seen:
            continue
        seen.add(resolved)
        version = _command_version(candidate)
        if not version:
            continue
        match = re.search(r"(?<!\d)(\d+)\.(\d+)", version)
        if match and (int(match.group(1)), int(match.group(2))) == expected:
            return candidate
    raise UpdateBlocked("resident_python_missing")


def _discover_node24(home: Path, service_cfg: dict[str, Any] | None = None) -> Path:
    candidates: list[Path] = []
    env_node = os.environ.get("RESEARCH_NODE_BINARY")
    if env_node:
        candidates.append(Path(env_node).expanduser())
    if service_cfg and isinstance(service_cfg.get("node"), str) and service_cfg["node"]:
        candidates.append(Path(service_cfg["node"]).expanduser())
    candidates.append(
        Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
    )
    for base in (home,):
        toolchain = base / "toolchain"
        if toolchain.is_dir():
            for entry in sorted(toolchain.glob("node-v24.*"), reverse=True):
                candidates.append(entry / "bin/node")
    which_node = shutil.which("node")
    if which_node:
        candidates.append(Path(which_node))
    real_home = _resolve_real_user_home()
    if real_home is not None:
        real_toolchain = real_home / ".research-workbench/toolchain"
        if real_toolchain.is_dir():
            for entry in sorted(real_toolchain.glob("node-v24.*"), reverse=True):
                candidates.append(entry / "bin/node")
        candidates.append(
            real_home / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
        )
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if resolved in seen:
            continue
        seen.add(resolved)
        version = _command_version(resolved)
        if version and node_version_issue(version) is None:
            return resolved
    raise UpdateBlocked("resident_node_missing")


def _copy_dir_fast(src: Path, dst: Path) -> None:
    if dst.exists() or dst.is_symlink():
        raise UpdateBlocked("resident_staging_collision")
    if sys.platform == "darwin":
        completed = subprocess.run(
            ["/bin/cp", "-cR", str(src), str(dst)],
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        if completed.returncode == 0:
            return
        if dst.exists() or dst.is_symlink():
            shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst, symlinks=True)


def _plain_file_sha256(path: Path) -> str | None:
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        return None
    try:
        return _sha256_file(path)
    except OSError:
        return None


def _shell_node_modules_cache_root(home: Path) -> Path:
    runtime_dir = home / "runtime"
    private_root(runtime_dir)
    cache_root = runtime_dir / SHELL_NODE_MODULES_CACHE_DIR
    private_root(cache_root)
    return cache_root


def _shell_node_modules_cache_valid(
    cache_entry: Path, *, lock_sha256: str, node_version: str
) -> bool:
    try:
        entry_info = cache_entry.lstat()
        if stat.S_ISLNK(entry_info.st_mode) or not stat.S_ISDIR(entry_info.st_mode):
            return False
        nm_dir = cache_entry / "node_modules"
        nm_info = nm_dir.lstat()
        if stat.S_ISLNK(nm_info.st_mode) or not stat.S_ISDIR(nm_info.st_mode):
            return False
        meta = _read_private_json(cache_entry / SHELL_NODE_MODULES_CACHE_META)
    except (OSError, UpdateBlocked):
        return False
    return (
        meta.get("schema_version") == 1
        and meta.get("package_lock_sha256") == lock_sha256
        and meta.get("node_version") == node_version
    )


def _prune_shell_node_modules_caches(
    cache_root: Path,
    *,
    keep_entry: Path,
    keep: int = DEFAULT_KEEP_NODE_MODULES_CACHES,
) -> None:
    try:
        entries = sorted(
            (
                p
                for p in cache_root.iterdir()
                if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")
            ),
            key=lambda p: p.stat().st_mtime_ns,
            reverse=True,
        )
    except OSError:
        return
    kept: set[Path] = {keep_entry.resolve()}
    for entry in entries:
        if len(kept) >= max(keep, 1):
            break
        kept.add(entry.resolve())
    for entry in entries:
        if entry.resolve() not in kept:
            shutil.rmtree(entry, ignore_errors=True)


def _store_shell_node_modules_cache(
    cache_root: Path,
    workspace_node_modules: Path,
    *,
    lock_sha256: str,
    node_version: str,
) -> None:
    staging: Path | None = None
    try:
        nm_info = workspace_node_modules.lstat()
        if stat.S_ISLNK(nm_info.st_mode) or not stat.S_ISDIR(nm_info.st_mode):
            return
        target = cache_root / lock_sha256
        if _shell_node_modules_cache_valid(
            target, lock_sha256=lock_sha256, node_version=node_version
        ):
            _prune_shell_node_modules_caches(cache_root, keep_entry=target)
            return
        staging = cache_root / f".tmp-{lock_sha256[:12]}-{uuid4().hex}"
        staging.mkdir(mode=0o700)
        _copy_dir_fast(workspace_node_modules, staging / "node_modules")
        _atomic_json(
            staging / SHELL_NODE_MODULES_CACHE_META,
            {
                "schema_version": 1,
                "package_lock_sha256": lock_sha256,
                "node_version": node_version,
                "created_at": datetime.now(UTC).isoformat(),
            },
        )
        if target.exists() or target.is_symlink():
            if target.is_symlink() or target.is_file():
                target.unlink(missing_ok=True)
            else:
                shutil.rmtree(target, ignore_errors=True)
        try:
            os.replace(staging, target)
            staging = None
        except OSError:
            if not _shell_node_modules_cache_valid(
                target, lock_sha256=lock_sha256, node_version=node_version
            ):
                raise
        _prune_shell_node_modules_caches(cache_root, keep_entry=target)
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "resident_shell_node_modules_cache_store_failed lock_sha256=%s error=%s",
            lock_sha256[:12],
            type(exc).__name__,
        )
    finally:
        if staging is not None and (staging.exists() or staging.is_symlink()):
            shutil.rmtree(staging, ignore_errors=True)


def _build_shell_assets_with_cache(
    home: Path,
    slot_resolved: Path,
    installer: Any,
    *,
    node_version: str,
) -> bool:
    """Build shell assets while reusing an isolated node_modules cache keyed by package-lock.json SHA-256."""
    if not hasattr(installer, "build_shell_assets"):
        return False
    orig_run_checked = getattr(installer, "_run_checked", None)
    lock_file = slot_resolved / "app" / "research_web" / "ui_frontend" / "package-lock.json"
    lock_sha256 = _plain_file_sha256(lock_file)
    if not callable(orig_run_checked) or not lock_sha256:
        installer.build_shell_assets()
        return False

    cache_root = _shell_node_modules_cache_root(home)
    cache_entry = cache_root / lock_sha256
    state: dict[str, Any] = {"reused": False, "ci_call": None}

    def _cached_run_checked(
        command: list[str],
        *,
        cwd: Path,
        failure_code: str,
        timeout: int,
        environment: dict[str, str] | None = None,
    ) -> None:
        workspace = Path(cwd)
        if failure_code == "shell_dependency_install_failed" and "ci" in command:
            state["ci_call"] = (command, workspace, failure_code, timeout, environment)
            workspace_lock_sha = _plain_file_sha256(workspace / "package-lock.json")
            if workspace_lock_sha == lock_sha256 and _shell_node_modules_cache_valid(
                cache_entry, lock_sha256=lock_sha256, node_version=node_version
            ):
                target_nm = workspace / "node_modules"
                try:
                    _copy_dir_fast(cache_entry / "node_modules", target_nm)
                    state["reused"] = True
                    log.info(
                        "resident_shell_node_modules_cache_hit lock_sha256=%s",
                        lock_sha256[:12],
                    )
                    return
                except Exception as exc:  # noqa: BLE001
                    shutil.rmtree(target_nm, ignore_errors=True)
                    log.warning(
                        "resident_shell_node_modules_cache_copy_failed lock_sha256=%s error=%s",
                        lock_sha256[:12],
                        type(exc).__name__,
                    )
            orig_run_checked(
                command,
                cwd=workspace,
                failure_code=failure_code,
                timeout=timeout,
                environment=environment,
            )
            _store_shell_node_modules_cache(
                cache_root,
                workspace / "node_modules",
                lock_sha256=lock_sha256,
                node_version=node_version,
            )
            return

        if failure_code == "shell_frontend_build_failed":
            try:
                orig_run_checked(
                    command,
                    cwd=workspace,
                    failure_code=failure_code,
                    timeout=timeout,
                    environment=environment,
                )
                return
            except RuntimeError:
                if not state["reused"] or state["ci_call"] is None:
                    raise
                log.warning(
                    "resident_shell_node_modules_cache_build_fallback lock_sha256=%s",
                    lock_sha256[:12],
                )
                state["reused"] = False
                shutil.rmtree(workspace / "node_modules", ignore_errors=True)
                shutil.rmtree(cache_entry, ignore_errors=True)
                ci_cmd, ci_cwd, ci_fail, ci_timeout, ci_env = state["ci_call"]
                orig_run_checked(
                    ci_cmd,
                    cwd=ci_cwd,
                    failure_code=ci_fail,
                    timeout=ci_timeout,
                    environment=ci_env,
                )
                _store_shell_node_modules_cache(
                    cache_root,
                    ci_cwd / "node_modules",
                    lock_sha256=lock_sha256,
                    node_version=node_version,
                )
                orig_run_checked(
                    command,
                    cwd=workspace,
                    failure_code=failure_code,
                    timeout=timeout,
                    environment=environment,
                )
                return

        orig_run_checked(
            command,
            cwd=workspace,
            failure_code=failure_code,
            timeout=timeout,
            environment=environment,
        )

    installer._run_checked = _cached_run_checked
    try:
        installer.build_shell_assets()
    finally:
        installer._run_checked = orig_run_checked
    return bool(state["reused"])


def _rewrite_venv_paths(old_venv: Path, new_venv: Path, new_slot: Path) -> None:
    old_variants = list(dict.fromkeys([str(old_venv), str(old_venv.resolve())]))
    new_venv_str = str(new_venv)
    bin_dir = new_venv / "bin"
    if bin_dir.is_dir():
        for entry in bin_dir.iterdir():
            if entry.is_symlink() or not entry.is_file():
                continue
            raw = entry.read_bytes()
            if not raw.startswith(b"#!"):
                continue
            newline = raw.find(b"\n")
            first_line = raw if newline == -1 else raw[:newline]
            updated_first = first_line
            for old_str in old_variants:
                old_bytes = old_str.encode("utf-8")
                if old_bytes in updated_first:
                    updated_first = updated_first.replace(old_bytes, new_venv_str.encode("utf-8"))
            if updated_first != first_line:
                entry.write_bytes(updated_first + (b"" if newline == -1 else raw[newline:]))
    pyvenv_cfg = new_venv / "pyvenv.cfg"
    if pyvenv_cfg.is_file() and not pyvenv_cfg.is_symlink():
        text = pyvenv_cfg.read_text(encoding="utf-8", errors="replace")
        updated = text
        for old_str in old_variants:
            updated = updated.replace(old_str, new_venv_str)
        if updated != text:
            pyvenv_cfg.write_text(updated, encoding="utf-8")
    marker_path = new_venv / ENVIRONMENT_MARKER
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    marker["project_root_sha256"] = hashlib.sha256(str(new_slot.resolve()).encode()).hexdigest()
    marker["created_at"] = datetime.now(UTC).isoformat()
    marker_path.write_text(
        json.dumps(marker, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _seed_local_caches(home: Path) -> dict[str, str]:
    runtime_dir = home / "runtime"
    private_root(runtime_dir)
    real_home = _resolve_real_user_home()
    pip_cache = runtime_dir / "pip-cache"
    if not pip_cache.exists():
        if real_home is not None:
            host_pip = real_home / "Library/Caches/pip"
            if host_pip.is_dir():
                try:
                    _copy_dir_fast(host_pip, pip_cache)
                except Exception:  # noqa: BLE001
                    shutil.rmtree(pip_cache, ignore_errors=True)
                    pip_cache.mkdir(mode=0o700, exist_ok=True)
            else:
                pip_cache.mkdir(mode=0o700, exist_ok=True)
        else:
            pip_cache.mkdir(mode=0o700, exist_ok=True)
    if real_home is not None:
        for name in ("npm-cache", "corepack"):
            target = runtime_dir / name
            source = real_home / ".research-workbench/runtime" / name
            if not target.exists() and source.is_dir():
                try:
                    _copy_dir_fast(source, target)
                except Exception:  # noqa: BLE001
                    shutil.rmtree(target, ignore_errors=True)
    return {"PIP_CACHE_DIR": str(pip_cache)}


@contextmanager
def _temp_environ(updates: dict[str, str]):
    previous = {key: os.environ.get(key) for key in updates}
    os.environ.update(updates)
    try:
        yield
    finally:
        for key, old in previous.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def _resolve_ports(
    service_cfg: dict[str, Any],
    *,
    web_port: int | None,
    runtime_port: int | None,
    gateway_port: int | None,
) -> tuple[int, int, int]:
    raw_ports = service_cfg.get("ports")
    ports = raw_ports if isinstance(raw_ports, dict) else {}
    resolved_web = web_port if web_port is not None else int(ports.get("web", DEFAULT_WEB_PORT))
    resolved_runtime = (
        runtime_port
        if runtime_port is not None
        else int(ports.get("runtime", DEFAULT_RUNTIME_PORT))
    )
    resolved_gateway = (
        gateway_port
        if gateway_port is not None
        else int(ports.get("gateway", DEFAULT_GATEWAY_PORT))
    )
    for port in (resolved_web, resolved_runtime, resolved_gateway):
        if type(port) is not int or not 1 <= port <= 65535:
            raise UpdateBlocked("resident_invalid_port")
    if len({resolved_web, resolved_runtime, resolved_gateway}) != 3:
        raise UpdateBlocked("resident_port_collision")
    return resolved_web, resolved_runtime, resolved_gateway


def _has_control_chars(raw: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)


def _normalize_executable_file(raw: str) -> str:
    if not raw or _has_control_chars(raw):
        return ""
    cleaned = raw.strip()
    if not cleaned:
        return ""
    try:
        path = Path(cleaned).expanduser()
        if path.is_absolute() and path.is_file() and os.access(path, os.X_OK):
            return str(path)
    except (OSError, RuntimeError, ValueError):
        return ""
    return ""


def _is_executable_file(raw: str) -> bool:
    return bool(_normalize_executable_file(raw))


def _validate_openbb_python(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise UpdateBlocked("resident_openbb_python_invalid")
    if _has_control_chars(raw):
        raise UpdateBlocked("resident_openbb_python_invalid")
    cleaned = raw.strip()
    if not cleaned:
        return ""
    normalized = _normalize_executable_file(cleaned)
    if not normalized:
        raise UpdateBlocked("resident_openbb_python_invalid")
    return normalized


def _configured_openbb_python(service_cfg: dict[str, Any]) -> tuple[str, bool]:
    raw = service_cfg.get("openbb_python")
    if not isinstance(raw, str):
        return "", False
    if _has_control_chars(raw):
        return raw, False
    cleaned = raw.strip()
    if not cleaned:
        return "", False
    normalized = _normalize_executable_file(cleaned)
    return (normalized or cleaned), bool(normalized)


def _configured_openbb_python_from_home(home: Path) -> str:
    cfg_path = home / "resident" / SERVICE_CONFIG_FILE
    if not (cfg_path.is_file() and not cfg_path.is_symlink()):
        return ""
    try:
        configured, ready = _configured_openbb_python(_read_private_json(cfg_path))
        return configured if ready else ""
    except UpdateBlocked:
        return ""


def _parse_bool_env(raw: str | None) -> bool | None:
    if raw is None:
        return None
    cleaned = raw.strip().lower()
    if cleaned in {"1", "true", "yes", "on"}:
        return True
    if cleaned in {"0", "false", "no", "off"}:
        return False
    return None


def _configured_local_data_read(service_cfg: dict[str, Any]) -> bool:
    return service_cfg.get("local_data_read_enabled") is True


def _configured_local_data_read_from_home(home: Path) -> bool:
    cfg_path = home / "resident" / SERVICE_CONFIG_FILE
    if not (cfg_path.is_file() and not cfg_path.is_symlink()):
        return False
    try:
        return _configured_local_data_read(_read_private_json(cfg_path))
    except UpdateBlocked:
        return False


def load_or_init_service_config(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
    openbb_python: str | None = None,
    local_data_read_enabled: bool | None = None,
    persist: bool = False,
    adopt_env: bool | None = None,
) -> dict[str, Any]:
    path = home / "resident" / SERVICE_CONFIG_FILE
    if path.exists() or path.is_symlink():
        cfg = _read_private_json(path)
        if cfg.get("schema_version") != 1:
            raise UpdateBlocked("resident_service_config_invalid")
    else:
        cfg = {
            "schema_version": 1,
            "alphadesk_qa": True,
            "weknora_origin": "",
            "weknora_oauth_origin": "",
            "openbb_python": "",
            "local_data_read_enabled": False,
            "mcp_readonly_enabled": True,
            "max_additional_instances": 2,
            "origin": f"http://127.0.0.1:{gateway_port or DEFAULT_GATEWAY_PORT}",
            "ports": {
                "web": web_port or DEFAULT_WEB_PORT,
                "runtime": runtime_port or DEFAULT_RUNTIME_PORT,
                "gateway": gateway_port or DEFAULT_GATEWAY_PORT,
            },
        }
    w_port, r_port, g_port = _resolve_ports(
        cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    cfg["ports"] = {"web": w_port, "runtime": r_port, "gateway": g_port}
    should_adopt_env = persist if adopt_env is None else adopt_env
    if openbb_python is not None:
        cfg["openbb_python"] = _validate_openbb_python(openbb_python)
    elif should_adopt_env:
        env_openbb = os.environ.get(OPENBB_PYTHON_ENV)
        if env_openbb is not None and env_openbb.strip():
            cfg["openbb_python"] = _validate_openbb_python(env_openbb)
        elif "openbb_python" not in cfg or not isinstance(cfg.get("openbb_python"), str):
            cfg["openbb_python"] = ""
    elif "openbb_python" not in cfg or not isinstance(cfg.get("openbb_python"), str):
        cfg["openbb_python"] = ""
    if local_data_read_enabled is not None:
        cfg["local_data_read_enabled"] = bool(local_data_read_enabled)
    elif should_adopt_env:
        env_local_read = _parse_bool_env(os.environ.get(LOCAL_DATA_READ_ENV))
        if env_local_read is not None:
            cfg["local_data_read_enabled"] = env_local_read
        elif not isinstance(cfg.get("local_data_read_enabled"), bool):
            cfg["local_data_read_enabled"] = False
    elif not isinstance(cfg.get("local_data_read_enabled"), bool):
        cfg["local_data_read_enabled"] = False
    origin = cfg.get("origin")
    if (
        not isinstance(origin, str)
        or not origin
        or (gateway_port is not None and origin.startswith("http://127.0.0.1:"))
    ):
        cfg["origin"] = f"http://127.0.0.1:{g_port}"
    if persist:
        private_root(home / "resident")
        _atomic_json(path, cfg)
    return cfg


def _discover_primary_user_id(home: Path, service_cfg: dict[str, Any]) -> str | None:
    if isinstance(service_cfg.get("primary_user_id"), str) and service_cfg["primary_user_id"]:
        return service_cfg["primary_user_id"]
    rj_path = home / "server" / "resident.json"
    if rj_path.is_file() and not rj_path.is_symlink():
        try:
            rj = _read_private_json(rj_path)
            binding = rj.get("binding")
            if isinstance(binding, dict) and isinstance(binding.get("primary_user_id"), str):
                return binding["primary_user_id"]
        except UpdateBlocked:
            pass
    db_path = home / "server" / "accounts.sqlite3"
    if db_path.is_file() and not db_path.is_symlink():
        try:
            with sqlite3.connect(str(db_path)) as conn:
                row = conn.execute(
                    "SELECT id FROM accounts WHERE role='admin' AND enabled=1 ORDER BY rowid ASC LIMIT 1"
                ).fetchone()
                if row and isinstance(row[0], str):
                    return row[0]
        except sqlite3.Error:
            pass
    return None


def _sync_runtime_configs(
    home: Path,
    slot: Path,
    revision: str,
    *,
    web_lock_sha256: str,
    cjpy_version: str,
    cjpy_sha256: str,
    python_version: str,
    node_version: str,
    node_bin: Path,
    service_cfg: dict[str, Any],
    web_port: int,
    runtime_port: int,
    gateway_port: int,
    dsh_state: dict[str, Any] | None = None,
    dsh_source: Path | None = None,
) -> None:
    del dsh_state, dsh_source
    slot_resolved = slot.resolve(strict=True)
    data_root = home / "research-web"
    private_root(data_root)
    private_root(home / "install")
    private_root(home / "server")

    weknora_origin = service_cfg.get("weknora_origin")
    weknora_oauth_origin = service_cfg.get("weknora_oauth_origin")

    manifest: dict[str, Any] = {
        "schema_version": 1,
        "status": "installed",
        "code_commit": revision,
        "python_version": python_version,
        "node_version": node_version,
        "web_lock_sha256": web_lock_sha256,
        "cjpy_version": cjpy_version,
        "cjpy_sha256": cjpy_sha256,
        "installed_at": datetime.now(UTC).isoformat(),
        "last_diagnosis": "installed",
    }
    if isinstance(weknora_origin, str) and weknora_origin.strip():
        manifest["weknora_origin"] = weknora_origin.strip()
    _atomic_json(home / "install" / "manifest.json", manifest)

    slot_stat = slot_resolved.stat()
    data_stat = data_root.stat()
    primary_user_id = _discover_primary_user_id(home, service_cfg)
    resident_json: dict[str, Any] = {
        "version": 1,
        "revision": revision,
        "project": str(slot_resolved),
        "port": gateway_port,
        "node": str(node_bin),
        "origin": service_cfg.get("origin") or f"http://127.0.0.1:{gateway_port}",
        "service_only": bool(service_cfg.get("service_only", False)),
        "mcp_readonly_enabled": bool(service_cfg.get("mcp_readonly_enabled", False)),
        "max_additional_instances": int(service_cfg.get("max_additional_instances", 2)),
    }
    if isinstance(weknora_origin, str) and weknora_origin.strip():
        resident_json["weknora_origin"] = weknora_origin.strip()
    if isinstance(weknora_oauth_origin, str) and weknora_oauth_origin.strip():
        resident_json["weknora_oauth_origin"] = weknora_oauth_origin.strip()
    if "weknora_cookie_isolated" in service_cfg:
        resident_json["weknora_cookie_isolated"] = bool(service_cfg["weknora_cookie_isolated"])
    if primary_user_id:
        resident_json["binding"] = {
            "primary_user_id": primary_user_id,
            "home": str(home),
            "revision": revision,
            "web_port": web_port,
            "runtime_port": runtime_port,
            "project": str(slot_resolved),
            "project_identity": [slot_stat.st_dev, slot_stat.st_ino],
            "data_identity": [data_stat.st_dev, data_stat.st_ino],
        }
    _atomic_json(home / "server" / "resident.json", resident_json)


def _record_state(home: Path, status: str, **fields: Any) -> dict[str, Any]:
    payload = {"status": status, "checked_at": datetime.now(UTC).isoformat(), **fields}
    _atomic_json(home / "resident" / "state.json", payload)
    return payload


def _http_get_json(
    port: int, path: str, *, host_header: str | None = None, timeout: float = 3.0
) -> tuple[int, dict[str, Any]] | None:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        headers: dict[str, str] = {}
        if host_header:
            headers["Host"] = host_header
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(128 * 1024).decode("utf-8", errors="replace")
        data = json.loads(raw) if raw.strip() else {}
        return resp.status, data if isinstance(data, dict) else {}
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()


def _is_transient_public_probe_only(payload: dict[str, Any]) -> bool:
    if payload.get("active") is not True:
        return False
    witness = payload.get("activity_witness")
    if not isinstance(witness, dict):
        return False
    checks = witness.get("checks")
    sources = witness.get("sources")
    if not isinstance(checks, dict) or not isinstance(sources, dict):
        return False
    transient_checks = {"sdk_aggregate", "datahub_tasks"}
    has_datahub_task = checks.get("datahub_tasks") is True
    has_sdk_probe = checks.get("sdk_aggregate") is True
    if not (has_datahub_task or has_sdk_probe):
        return False
    for name, val in checks.items():
        if name not in transient_checks and val is not False:
            return False
    public_running = False
    for src_name, row in sources.items():
        if not isinstance(row, dict):
            return False
        if row.get("cleanup_unconfirmed") is not False:
            return False
        running = row.get("running")
        if running is None:
            return False
        if running is True:
            if src_name not in {"baostock", "akshare", "openbb"}:
                return False
            public_running = True
    return has_datahub_task or public_running


def _is_resident_busy_detail(home: Path, web_port: int, runtime_port: int) -> tuple[bool, bool]:
    idx_path = home / "research-web" / "index.json"
    try:
        info = idx_path.lstat()
    except FileNotFoundError:
        info = None
    except OSError:
        return True, False
    if info is not None:
        if (
            stat.S_ISLNK(info.st_mode)
            or not stat.S_ISREG(info.st_mode)
            or info.st_size > 64 * 1024 * 1024
        ):
            return True, False
        try:
            idx = json.loads(idx_path.read_text(encoding="utf-8"))
            if not isinstance(idx, dict):
                return True, False
            if "automation_runs" in idx:
                auto_runs = idx["automation_runs"]
                if not isinstance(auto_runs, dict):
                    return True, False
                for row in auto_runs.values():
                    if not isinstance(row, dict):
                        return True, False
                    if row.get("research_status") in {"queued", "running"}:
                        return True, False
            if "asset_history_jobs" in idx:
                history_jobs = idx["asset_history_jobs"]
                if not isinstance(history_jobs, dict):
                    return True, False
                for row in history_jobs.values():
                    if not isinstance(row, dict):
                        return True, False
                    if "state" in row and "status" in row and row["state"] != row["status"]:
                        return True, False
                    state = row.get("state", row.get("status"))
                    if state not in {"completed", "failed", "cancelled", "interrupted"}:
                        return True, False
        except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
            return True, False

    web_transient_only = False
    web_listener = listener_pids(web_port)
    if web_listener.state == "listening" and web_listener.pids:
        res = _http_get_json(web_port, "/api/research/resident", timeout=3.0)
        if res is None:
            return True, False
        status_code, payload = res
        if status_code != 200:
            return True, False
        if payload.get("active") is not False:
            if _is_transient_public_probe_only(payload):
                web_transient_only = True
            else:
                return True, False
    elif web_listener.state not in {"closed"}:
        return True, False

    rt_listener = listener_pids(runtime_port)
    if rt_listener.state == "listening" and rt_listener.pids:
        current = home / "current"
        if current.is_symlink():
            try:
                slot = current.resolve(strict=True)
            except OSError:
                return True, False
            if not slot.is_dir():
                return True, False
            py = slot / ".venv/bin/python"
            if not py.is_file():
                return True, False
            script = (
                "from pathlib import Path\n"
                "from app.research_web.service_manager import WebServiceManager\n"
                f"m = WebServiceManager(project_root=Path({str(slot)!r}), data_root=Path({str(home / 'research-web')!r}), web_port={web_port}, runtime_port={runtime_port})\n"
                "probes = m._service_probes()\n"
                "rt = next(p for p in probes if p.role == 'runtime')\n"
                "print('BUSY' if (m._is_owned_alive(rt) and m._active_research_read_only(rt)) else 'IDLE')\n"
            )
            busy_env = dict(os.environ)
            busy_env.pop("PYTHONPATH", None)
            try:
                completed = subprocess.run(
                    [str(py), "-B", "-c", script],
                    cwd=slot,
                    env=busy_env,
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
            except (OSError, subprocess.SubprocessError):
                return True, False
            if completed.returncode != 0 or completed.stdout.strip() != "IDLE":
                return True, False
    return (True, True) if web_transient_only else (False, False)


def _is_resident_busy(home: Path, web_port: int, runtime_port: int) -> bool:
    return _is_resident_busy_detail(home, web_port, runtime_port)[0]


def _port_in_use(port: int) -> bool:
    listener = listener_pids(port)
    if listener.state != "closed" or listener.pids:
        return True
    for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as sock:
                if os.name != "nt":
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind((address, port))
        except OSError as error:
            if error.errno in (errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL):
                continue
            return True
    return False


def _wait_ports_closed(ports: tuple[int, ...], timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(_port_in_use(p) for p in ports):
            return
        time.sleep(0.15)
    raise UpdateBlocked("resident_ports_not_released")


def _stop_gateway(home: Path, gateway_port: int, *, no_launchd: bool) -> None:
    server_root = home / "server"
    pid_path = server_root / "run" / "gateway.pid"
    if not no_launchd and sys.platform == "darwin":
        subprocess.run(
            ["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{GATEWAY_LABEL}"],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
    pids: set[int] = set()
    if pid_path.is_file() and not pid_path.is_symlink():
        try:
            raw = pid_path.read_text(encoding="utf-8").strip()
            if raw.isdigit():
                pids.add(int(raw))
        except OSError:
            pass
    listener = listener_pids(gateway_port)
    for pid in listener.pids:
        fact = probe_process(pid)
        if (
            fact.argv
            and any("app.research_web.multiuser.resident" in a for a in fact.argv)
            and str(server_root) in fact.argv
        ):
            pids.add(pid)
    for pid in sorted(pids):
        fact = probe_process(pid)
        if fact.state != "alive":
            continue
        if fact.argv and str(server_root) not in fact.argv and not pid_path.exists():
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline and any(probe_process(pid).state == "alive" for pid in pids):
        time.sleep(0.15)
    for pid in sorted(pids):
        if probe_process(pid).state == "alive":
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    pid_path.unlink(missing_ok=True)
    _wait_ports_closed((gateway_port,), timeout=10.0)


def _stop_web_and_runtime(
    home: Path,
    slot_candidates: list[Path],
    web_port: int,
    runtime_port: int,
    node_bin: Path | None,
) -> None:
    stopped = False
    for slot in slot_candidates:
        if not slot.is_dir():
            continue
        py = slot / ".venv/bin/python"
        if not py.is_file():
            continue
        script = (
            "from pathlib import Path\n"
            "from app.research_web.service_manager import WebServiceManager\n"
            f"m = WebServiceManager(project_root=Path({str(slot.resolve())!r}), data_root=Path({str(home / 'research-web')!r}), python={str(py)!r}, node={str(node_bin or 'node')!r}, web_port={web_port}, runtime_port={runtime_port})\n"
            "m.stop()\n"
        )
        stop_env = os.environ.copy()
        stop_env.pop("PYTHONPATH", None)
        stop_env["RESEARCH_HOME"] = str(home)
        stop_env["RESEARCH_DATA_HOME"] = str(home / "research-web")
        stop_env["PYTHONDONTWRITEBYTECODE"] = "1"
        completed = subprocess.run(
            [str(py), "-B", "-c", script],
            cwd=slot.resolve(),
            env=stop_env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if completed.returncode == 0:
            stopped = True
            break
    if not stopped:
        for role in ("web", "runtime"):
            state_file = home / "run" / f"{role}.json"
            if state_file.is_file() and not state_file.is_symlink():
                try:
                    data = json.loads(state_file.read_text(encoding="utf-8"))
                    pid = data.get("pid")
                    if isinstance(pid, int) and pid > 0:
                        fact = probe_process(pid)
                        if fact.state == "alive":
                            os.kill(pid, signal.SIGTERM)
                            time.sleep(0.5)
                            if probe_process(pid).state == "alive":
                                os.kill(pid, signal.SIGKILL)
                except (OSError, ValueError):
                    pass
                state_file.unlink(missing_ok=True)
    _wait_ports_closed((web_port, runtime_port), timeout=15.0)


def _start_web_and_runtime(
    home: Path,
    slot: Path,
    dsh_source: Path | None,
    node_bin: Path,
    web_port: int,
    runtime_port: int,
    target_sha: str,
    *,
    openbb_python: str | None = None,
    local_data_read_enabled: bool | None = None,
) -> None:
    del dsh_source, runtime_port
    slot_resolved = slot.resolve(strict=True)
    py = slot_resolved / ".venv/bin/python"
    if not py.is_file():
        raise UpdateBlocked("resident_slot_python_missing")
    script = (
        "from pathlib import Path\n"
        "from app.research_web.service_manager import WebServiceManager\n"
        f"m = WebServiceManager(project_root=Path({str(slot_resolved)!r}), data_root=Path({str(home / 'research-web')!r}), python={str(py)!r}, node={str(node_bin)!r}, web_port={web_port})\n"
        "m.start(open_browser=False)\n"
    )
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env.pop("RESEARCH_RESIDENT_REVISION", None)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env["RESEARCH_HOME"] = str(home)
    env["RESEARCH_DATA_HOME"] = str(home / "research-web")
    env["RESEARCH_RESIDENT_HOME"] = str(home / "resident")
    env["RESEARCH_NODE_BINARY"] = str(node_bin)
    resolved_openbb = (
        _configured_openbb_python_from_home(home)
        if openbb_python is None
        else _normalize_executable_file(openbb_python)
    )
    if resolved_openbb:
        env[OPENBB_PYTHON_ENV] = resolved_openbb
    else:
        env.pop(OPENBB_PYTHON_ENV, None)
    resolved_local_read = (
        _configured_local_data_read_from_home(home)
        if local_data_read_enabled is None
        else bool(local_data_read_enabled)
    )
    if resolved_local_read:
        env[LOCAL_DATA_READ_ENV] = "1"
    else:
        env.pop(LOCAL_DATA_READ_ENV, None)
    env.update(_sandbox_credential_env(home))
    completed = subprocess.run(
        [str(py), "-c", script],
        cwd=slot_resolved,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0:
        log.error("resident_web_start_failed stderr=%s", completed.stderr[-1000:])
        raise UpdateBlocked("resident_web_start_failed")

    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        res = _http_get_json(web_port, "/api/research/resident", timeout=2.0)
        if res is not None:
            status_code, payload = res
            if status_code == 200 and payload.get("revision") == target_sha:
                return
        time.sleep(0.2)
    raise UpdateBlocked("resident_web_health_failed")


def _start_gateway(
    home: Path,
    current_link: Path,
    node_bin: Path,
    gateway_port: int,
    origin: str,
    target_sha: str,
    *,
    no_launchd: bool,
    openbb_python: str | None = None,
    local_data_read_enabled: bool | None = None,
) -> None:
    server_root = home / "server"
    if not (server_root / "accounts.sqlite3").is_file():
        return
    private_root(server_root / "run")
    private_root(home / "logs")
    current_resolved = current_link.resolve(strict=True)
    py = current_resolved / ".venv/bin/python"
    log_path = home / "logs" / "gateway.log"
    valid_openbb = (
        _configured_openbb_python_from_home(home)
        if openbb_python is None
        else _normalize_executable_file(openbb_python)
    )
    valid_local_read = (
        _configured_local_data_read_from_home(home)
        if local_data_read_enabled is None
        else bool(local_data_read_enabled)
    )

    if no_launchd:
        env = os.environ.copy()
        env.pop("PYTHONPATH", None)
        env.pop("RESEARCH_RESIDENT_REVISION", None)
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        env["RESEARCH_HOME"] = str(home)
        env["RESEARCH_DATA_HOME"] = str(home / "research-web")
        env["RESEARCH_NODE_BINARY"] = str(node_bin)
        env["PYTHONUNBUFFERED"] = "1"
        if valid_openbb:
            env[OPENBB_PYTHON_ENV] = valid_openbb
        else:
            env.pop(OPENBB_PYTHON_ENV, None)
        if valid_local_read:
            env[LOCAL_DATA_READ_ENV] = "1"
        else:
            env.pop(LOCAL_DATA_READ_ENV, None)
        env.update(_sandbox_credential_env(home, no_launchd=no_launchd))
        with log_path.open("ab", buffering=0) as stream:
            child = subprocess.Popen(
                [
                    str(py),
                    "-m",
                    "app.research_web.multiuser.resident",
                    "--root",
                    str(server_root),
                ],
                cwd=str(current_resolved),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
        pid_file = server_root / "run" / "gateway.pid"
        pid_file.write_text(f"{child.pid}\n", encoding="utf-8")
        os.chmod(pid_file, 0o600)
    else:
        agents_dir = Path.home() / "Library/LaunchAgents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        plist_path = agents_dir / f"{GATEWAY_LABEL}.plist"
        plist_payload = {
            "Label": GATEWAY_LABEL,
            "ProgramArguments": [
                str(py),
                "-B",
                "-m",
                "app.research_web.multiuser.resident",
                "--root",
                str(server_root),
            ],
            "RunAtLoad": True,
            "KeepAlive": True,
            "WorkingDirectory": str(current_resolved),
            "StandardOutPath": str(home / "logs" / "gateway-stdout.log"),
            "StandardErrorPath": str(home / "logs" / "gateway-stderr.log"),
            "EnvironmentVariables": {
                "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                "RESEARCH_HOME": str(home),
                "RESEARCH_DATA_HOME": str(home / "research-web"),
                "RESEARCH_NODE_BINARY": str(node_bin),
                **({OPENBB_PYTHON_ENV: valid_openbb} if valid_openbb else {}),
                **({LOCAL_DATA_READ_ENV: "1"} if valid_local_read else {}),
            },
        }
        tmp_plist = agents_dir / f".{GATEWAY_LABEL}.{uuid4().hex}.plist"
        try:
            with tmp_plist.open("wb") as stream:
                plistlib.dump(plist_payload, stream)
            os.chmod(tmp_plist, 0o600)
            os.replace(tmp_plist, plist_path)
        finally:
            tmp_plist.unlink(missing_ok=True)
        subprocess.run(
            ["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{GATEWAY_LABEL}"],
            capture_output=True,
            check=False,
            timeout=20,
        )
        subprocess.run(
            ["/bin/launchctl", "enable", f"gui/{os.getuid()}/{GATEWAY_LABEL}"],
            capture_output=True,
            check=False,
            timeout=20,
        )
        boot = subprocess.run(
            ["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist_path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        if boot.returncode != 0:
            raise UpdateBlocked("resident_gateway_launchd_failed")

    host_header = urlsplit(origin).netloc or f"127.0.0.1:{gateway_port}"
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        res = _http_get_json(
            gateway_port, "/api/server/health", host_header=host_header, timeout=2.0
        )
        if res is not None:
            status_code, payload = res
            if (
                status_code == 200
                and payload.get("status") == "ready"
                and payload.get("revision") == target_sha
            ):
                return
        if no_launchd:
            pid_file = server_root / "run" / "gateway.pid"
            if pid_file.is_file():
                pid_raw = pid_file.read_text(encoding="utf-8").strip()
                if pid_raw.isdigit() and probe_process(int(pid_raw)).state != "alive":
                    raise UpdateBlocked("resident_gateway_exited")
        time.sleep(0.25)
    raise UpdateBlocked("resident_gateway_health_failed")


def _prune_releases(home: Path, keep_releases: int) -> list[str]:
    releases_dir = home / "releases"
    if not releases_dir.is_dir():
        return []
    protected: set[Path] = set()
    for name in ("current", "previous"):
        link = home / name
        if link.is_symlink():
            try:
                protected.add(link.resolve(strict=True))
            except OSError:
                pass
    slots = sorted(
        (p for p in releases_dir.iterdir() if p.is_dir() and not p.is_symlink()),
        key=lambda p: p.stat().st_mtime_ns,
        reverse=True,
    )
    kept: set[Path] = set(protected)
    for slot in slots:
        if len(kept) >= max(keep_releases, len(protected)):
            break
        kept.add(slot.resolve())
    removed: list[str] = []
    for slot in slots:
        if slot.resolve() not in kept:
            shutil.rmtree(slot, ignore_errors=True)
            removed.append(slot.name)
    return removed


def _slot_revision(slot: Path) -> str | None:
    meta_path = slot / RELEASE_META_FILE
    if meta_path.is_file() and not meta_path.is_symlink():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            rev = meta.get("revision") if isinstance(meta, dict) else None
            if isinstance(rev, str) and SHA.fullmatch(rev):
                return rev
        except (OSError, ValueError):
            pass
    if (slot / ".git").exists():
        try:
            rev = _run_git(slot, "rev-parse", "HEAD")
            if SHA.fullmatch(rev):
                return rev
        except UpdateBlocked:
            pass
    return None


def _verify_ci_for_revision(source: Path, target_sha: str) -> None:
    gh = shutil.which("gh") or "/opt/homebrew/bin/gh"
    if not os.access(gh, os.X_OK):
        raise UpdateBlocked("resident_gh_missing")
    remote_url = _run_git(source, "remote", "get-url", "origin")
    match = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", remote_url)
    if not match:
        raise UpdateBlocked("resident_remote_unrecognized")
    repo_slug = match.group(1)
    completed = subprocess.run(
        [gh, "api", f"repos/{repo_slug}/commits/{target_sha}/check-runs"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if completed.returncode != 0:
        raise UpdateBlocked("resident_ci_check_failed")
    payload = json.loads(completed.stdout)
    runs = payload.get("check_runs") if isinstance(payload, dict) else None
    if not isinstance(runs, list) or not runs:
        raise UpdateBlocked("resident_ci_missing")
    bad = [
        run.get("name")
        for run in runs
        if run.get("status") != "completed"
        or run.get("conclusion") not in {"success", "neutral", "skipped"}
    ]
    if bad:
        raise UpdateBlocked("resident_ci_not_green")


def status(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
) -> dict[str, Any]:
    result = _slot_status(
        home, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    journal = home.expanduser() / "resident" / DEPLOY_JOURNAL_FILE
    pending = journal.exists() or journal.is_symlink()
    result["deploy_journal_pending"] = pending
    if pending:
        result["status"] = "recovery_required"
    return result


def _slot_status(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
) -> dict[str, Any]:
    home = home.expanduser().absolute()
    current_link = home / "current"
    previous_link = home / "previous"
    active_release: str | None = None
    current_revision: str | None = None
    if current_link.is_symlink():
        try:
            resolved = current_link.resolve(strict=True)
            active_release = str(resolved)
            current_revision = _slot_revision(resolved)
        except OSError:
            active_release = None
    previous_release: str | None = None
    previous_revision: str | None = None
    if previous_link.is_symlink():
        try:
            prev_resolved = previous_link.resolve(strict=True)
            previous_release = str(prev_resolved)
            previous_revision = _slot_revision(prev_resolved)
        except OSError:
            previous_release = None
    if active_release is None:
        state_path = home / "resident" / "state.json"
        if state_path.is_file() and not state_path.is_symlink():
            try:
                legacy_state = _read_private_json(state_path)
                return {
                    **legacy_state,
                    "active_release": None,
                    "current_revision": None,
                    "revision": None,
                    "current": None,
                    "previous": None,
                    "releases": [],
                }
            except UpdateBlocked:
                pass
        return {
            "status": "not_installed",
            "active_release": None,
            "current_revision": None,
            "revision": None,
            "current": None,
            "previous": None,
            "releases": [],
        }

    releases_dir = home / "releases"
    releases = (
        sorted(p.name for p in releases_dir.iterdir() if p.is_dir() and not p.is_symlink())
        if releases_dir.is_dir()
        else []
    )
    service_cfg: dict[str, Any] = {}
    service_path = home / "resident" / SERVICE_CONFIG_FILE
    if service_path.is_file() and not service_path.is_symlink():
        try:
            service_cfg = _read_private_json(service_path)
        except UpdateBlocked:
            service_cfg = {}
    w_port, r_port, g_port = _resolve_ports(
        service_cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    manifest: dict[str, Any] = {}
    manifest_path = home / "install" / "manifest.json"
    if manifest_path.is_file() and not manifest_path.is_symlink():
        try:
            manifest = _read_private_json(manifest_path)
        except UpdateBlocked:
            manifest = {}
    resident_json: dict[str, Any] = {}
    rj_path = home / "server" / "resident.json"
    if rj_path.is_file() and not rj_path.is_symlink():
        try:
            resident_json = _read_private_json(rj_path)
        except UpdateBlocked:
            resident_json = {}
    state_json: dict[str, Any] = {}
    state_path = home / "resident" / "state.json"
    if state_path.is_file() and not state_path.is_symlink():
        try:
            state_json = _read_private_json(state_path)
        except UpdateBlocked:
            state_json = {}

    openbb_cfg, openbb_ready = _configured_openbb_python(service_cfg)
    local_data_read = _configured_local_data_read(service_cfg)
    return {
        "status": state_json.get("status") or "ready",
        "active_release": active_release,
        "current": active_release,
        "current_revision": current_revision,
        "revision": current_revision,
        "previous": previous_release,
        "previous_revision": previous_revision,
        "releases": releases,
        "ports": {"web": w_port, "runtime": r_port, "gateway": g_port},
        "manifest_commit": manifest.get("code_commit"),
        "gateway_revision": resident_json.get("revision"),
        "openbb_python_configured": bool(openbb_cfg),
        "openbb_python_ready": openbb_ready,
        "local_data_read_enabled": local_data_read,
    }


def _reconstruct_configs_for_slot(
    home: Path,
    slot: Path,
    revision: str,
    service_cfg: dict[str, Any],
    web_port: int,
    runtime_port: int,
    gateway_port: int,
) -> tuple[Path | None, Path]:
    slot_resolved = slot.resolve(strict=True)
    py = _discover_python312(slot_resolved / ".venv/bin/python")
    node_bin = _discover_node24(home, service_cfg)
    lock_sha = _sha256_file(slot_resolved / "requirements/web.lock")
    py_ver = (
        _command_version(py) or f"{RUNTIME_CONTRACT.python_major}.{RUNTIME_CONTRACT.python_minor}"
    )
    node_ver = _command_version(node_bin) or "v24.0.0"
    _sync_runtime_configs(
        home,
        slot_resolved,
        revision,
        web_lock_sha256=lock_sha,
        cjpy_version=CJPY_VERSION,
        cjpy_sha256=CJPY_SHA256,
        python_version=py_ver,
        node_version=node_ver,
        node_bin=node_bin,
        service_cfg=service_cfg,
        web_port=web_port,
        runtime_port=runtime_port,
        gateway_port=gateway_port,
    )
    return None, node_bin


def _refresh_snapshot_binding_devices(
    home: Path,
    prev_slot: Path,
    resident_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Refresh APFS st_dev in restored resident binding only when st_ino and ownership match.

    On macOS, APFS dynamically assigns ``st_dev`` across host reboots while keeping directory
    inodes (``st_ino``) and ownership invariant. Refreshing a changed ``st_dev`` during recovery
    unblocks cross-reboot ``rwb resident recover`` without relaxing inode, symlink, or UID checks.
    """
    snapshot = copy.deepcopy(resident_snapshot)
    binding = snapshot.get("binding")
    if not isinstance(binding, dict):
        return snapshot

    def _same_dir_refreshed_identity(
        target: Path,
        saved: Any,
        *,
        label: str,
    ) -> list[int] | None:
        if (
            type(saved) is not list
            or len(saved) != 2
            or any(type(v) is not int or v <= 0 for v in saved)
        ):
            return None
        try:
            if not target.is_absolute():
                return None
            st = target.lstat()
            if (
                stat.S_ISLNK(st.st_mode)
                or not stat.S_ISDIR(st.st_mode)
                or st.st_uid != os.getuid()
                or target.resolve(strict=True) != target
            ):
                return None
        except OSError:
            return None
        if saved[1] != st.st_ino:
            return None
        if saved[0] != st.st_dev:
            log.info(
                "resident_recover_refreshed_binding_st_dev target=%s old_dev=%s new_dev=%s ino=%s",
                label,
                saved[0],
                st.st_dev,
                st.st_ino,
            )
            return [st.st_dev, st.st_ino]
        return None

    proj = binding.get("project")
    if isinstance(proj, str) and proj in (str(prev_slot), str(home / "current")):
        refreshed_proj = _same_dir_refreshed_identity(
            prev_slot, binding.get("project_identity"), label="project"
        )
        if refreshed_proj is not None:
            binding["project_identity"] = refreshed_proj

    b_home = binding.get("home")
    if isinstance(b_home, str) and b_home == str(home):
        refreshed_data = _same_dir_refreshed_identity(
            home / "research-web", binding.get("data_identity"), label="data"
        )
        if refreshed_data is not None:
            binding["data_identity"] = refreshed_data

    return snapshot


def _restore_snapshot_or_reconstruct(
    home: Path,
    prev_slot: Path,
    prev_revision: str,
    journal: dict[str, Any],
    service_cfg: dict[str, Any],
    web_port: int,
    runtime_port: int,
    gateway_port: int,
) -> tuple[Path | None, Path]:
    if isinstance(journal.get("manifest_snapshot"), dict) and isinstance(
        journal.get("resident_snapshot"), dict
    ):
        private_root(home / "install")
        private_root(home / "server")
        _atomic_json(home / "install" / "manifest.json", journal["manifest_snapshot"])
        restored_resident = _refresh_snapshot_binding_devices(
            home, prev_slot, journal["resident_snapshot"]
        )
        _atomic_json(home / "server" / "resident.json", restored_resident)
        if isinstance(journal.get("endpoints_snapshot"), dict):
            _atomic_json(home / "install" / "endpoints.json", journal["endpoints_snapshot"])
        node_bin = _discover_node24(home, service_cfg)
        return None, node_bin
    return _reconstruct_configs_for_slot(
        home,
        prev_slot,
        prev_revision,
        service_cfg,
        web_port,
        runtime_port,
        gateway_port,
    )


def _check_gateway_children(home: Path) -> None:
    """Veto an unsafe stop. PID presence never authorizes ownership or cleanup."""
    users = home / "server/users"
    try:
        try:
            users.lstat()
        except FileNotFoundError:
            return
        if users.resolve(strict=True) != users.absolute():
            raise ValueError
        for user in users.iterdir():
            state = user / "state"
            if user.is_symlink() or not user.is_dir() or state.is_symlink():
                raise ValueError
            owner = state / "owner.json"
            try:
                owner.lstat()
            except FileNotFoundError:
                continue
            record = _read_private_json(owner)
            pids = record.get("pids")
            if (
                record.get("user") != user.name
                or not isinstance(pids, list)
                or not 1 <= len(pids) <= 2
                or any(type(pid) is not int or not 1 < pid <= 2147483647 for pid in pids)
            ):
                raise ValueError
            if any(probe_process(pid).state != "alive" for pid in pids):
                raise ValueError
    except (OSError, ValueError, RuntimeError) as exc:
        log.warning("resident_gateway_owner_unverified")
        raise UpdateBlocked("resident_gateway_owner_unverified") from exc


def _acquire_cutover_idle(
    home: Path,
    resident_root: Path,
    web_port: int,
    runtime_port: int,
    *,
    wait: bool,
    wait_timeout: float | None,
) -> bool:
    """Poll until idle under admission.lock; return True if admitted, False if deferred (no --wait)."""
    timeout_val = float(
        os.environ.get("RWB_RESIDENT_WAIT_TIMEOUT")
        or (wait_timeout if wait_timeout is not None else DEFAULT_WAIT_TIMEOUT)
    )
    deadline = time.monotonic() + timeout_val
    probe_deadline = time.monotonic() + 45.0
    while True:
        with file_lock(resident_root, "admission.lock", exclusive=True):
            busy, transient_probe = _is_resident_busy_detail(home, web_port, runtime_port)
            if not busy:
                return True
        if not wait:
            if transient_probe and time.monotonic() < probe_deadline:
                time.sleep(0.4)
                continue
            return False
        if time.monotonic() >= deadline:
            raise UpdateBlocked("resident_wait_timeout")
        time.sleep(0.4)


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
        completed = subprocess.run(
            [
                "/usr/bin/git",
                "clone",
                "--no-local",
                "--no-checkout",
                str(source),
                str(slot),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if completed.returncode != 0:
            raise UpdateBlocked("resident_clone_failed")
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
            },
            0,
        )


def rollback(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
    no_launchd: bool = False,
    wait: bool = False,
    wait_timeout: float | None = None,
) -> tuple[dict[str, Any], int]:
    home = home.expanduser().absolute()
    _validate_home_tree(home)
    resident_root = home / "resident"
    private_root(resident_root)
    for jname in (DEPLOY_JOURNAL_FILE, "transaction.json"):
        jpath = resident_root / jname
        if jpath.exists() or jpath.is_symlink():
            raise UpdateBlocked("resident_recovery_required")

    prev_link = home / "previous"
    current_link = home / "current"
    if not prev_link.is_symlink():
        raise UpdateBlocked("resident_no_previous_release")
    try:
        prev_slot = prev_link.resolve(strict=True)
    except OSError as exc:
        raise UpdateBlocked("resident_no_previous_release") from exc
    prev_sha = _slot_revision(prev_slot)
    if not prev_sha:
        raise UpdateBlocked("resident_previous_revision_missing")

    service_cfg = load_or_init_service_config(
        home,
        web_port=web_port,
        runtime_port=runtime_port,
        gateway_port=gateway_port,
        persist=False,
    )
    w_port, r_port, g_port = _resolve_ports(
        service_cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    origin = str(service_cfg.get("origin") or f"http://127.0.0.1:{g_port}")

    with file_lock(resident_root, "supervisor.lock", exclusive=True):
        old_current: Path | None = None
        old_sha: str | None = None
        if current_link.is_symlink():
            try:
                old_current = current_link.resolve(strict=True)
                old_sha = _slot_revision(old_current)
            except OSError:
                old_current = None

        try:
            admitted = _acquire_cutover_idle(
                home, resident_root, w_port, r_port, wait=wait, wait_timeout=wait_timeout
            )
        except UpdateBlocked as exc:
            if str(exc) == "resident_wait_timeout":
                return (
                    {
                        "ok": False,
                        "status": "deferred",
                        "reason": "resident_wait_timeout",
                        "revision": old_sha,
                    },
                    1,
                )
            raise
        if not admitted:
            return (
                {
                    "ok": False,
                    "status": "deferred",
                    "reason": "resident_busy",
                    "revision": old_sha,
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
        journal_path = resident_root / DEPLOY_JOURNAL_FILE
        journal = {
            "schema_version": 1,
            "phase": "switching",
            "previous_release": str(prev_slot),
            "target_release": str(prev_slot),
            "previous_revision": prev_sha,
            "target_revision": old_sha,
            "manifest_snapshot": manifest_snap,
            "resident_snapshot": resident_snap,
            "endpoints_snapshot": endpoints_snap,
            "started_at": datetime.now(UTC).isoformat(),
        }
        with file_lock(resident_root, "admission.lock", exclusive=True):
            _check_gateway_children(home)
            _atomic_json(journal_path, journal)
            node_bin = _discover_node24(home, service_cfg)
            try:
                _stop_gateway(home, g_port, no_launchd=no_launchd)
                _stop_web_and_runtime(
                    home,
                    [p for p in (old_current, prev_slot) if p is not None],
                    w_port,
                    r_port,
                    node_bin,
                )
                _atomic_symlink(prev_slot, current_link)
                if old_current is not None and old_current != prev_slot:
                    _atomic_symlink(old_current, prev_link)
                dsh_source, node_bin = _reconstruct_configs_for_slot(
                    home, prev_slot, prev_sha, service_cfg, w_port, r_port, g_port
                )
                _start_web_and_runtime(
                    home, prev_slot, dsh_source, node_bin, w_port, r_port, prev_sha
                )
                _start_gateway(
                    home, current_link, node_bin, g_port, origin, prev_sha, no_launchd=no_launchd
                )
            except Exception as exc:
                log.exception("resident_rollback_cutover_failed")
                if (
                    old_current is not None
                    and old_sha is not None
                    and old_current.is_dir()
                    and old_current != prev_slot
                ):
                    try:
                        _stop_gateway(home, g_port, no_launchd=no_launchd)
                        _stop_web_and_runtime(
                            home, [prev_slot, old_current], w_port, r_port, node_bin
                        )
                        _atomic_symlink(old_current, current_link)
                        _atomic_symlink(prev_slot, prev_link)
                        restored_dsh, restored_node = _restore_snapshot_or_reconstruct(
                            home,
                            old_current,
                            old_sha,
                            journal,
                            service_cfg,
                            w_port,
                            r_port,
                            g_port,
                        )
                        _start_web_and_runtime(
                            home,
                            old_current,
                            restored_dsh,
                            restored_node,
                            w_port,
                            r_port,
                            old_sha,
                        )
                        _start_gateway(
                            home,
                            current_link,
                            restored_node,
                            g_port,
                            origin,
                            old_sha,
                            no_launchd=no_launchd,
                        )
                        journal_path.unlink(missing_ok=True)
                        _sync_directory(resident_root)
                        _record_state(
                            home,
                            "blocked",
                            deployed=old_sha,
                            failed_candidate=prev_sha,
                            reason=str(exc),
                        )
                    except Exception:
                        log.exception("resident_rollback_recovery_failed_keeping_journal")
                        raise UpdateBlocked("resident_auto_rollback_failed") from exc
                else:
                    try:
                        _stop_gateway(home, g_port, no_launchd=no_launchd)
                        _stop_web_and_runtime(home, [prev_slot], w_port, r_port, node_bin)
                    except Exception:
                        log.warning("resident_rollback_cleanup_failed", exc_info=True)
                    raise UpdateBlocked(
                        str(exc) if isinstance(exc, UpdateBlocked) else "resident_rollback_failed"
                    ) from exc
                raise UpdateBlocked(
                    str(exc) if isinstance(exc, UpdateBlocked) else "resident_rollback_failed"
                ) from exc
            journal_path.unlink(missing_ok=True)
            _sync_directory(resident_root)

        _record_state(home, "rolled_back", deployed=prev_sha, failed_candidate=old_sha)
        return (
            {
                "ok": True,
                "status": "rolled_back",
                "revision": prev_sha,
                "current": str(prev_slot),
                "previous": str(old_current) if old_current and old_current != prev_slot else None,
            },
            0,
        )


def recover(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
    no_launchd: bool = False,
) -> tuple[dict[str, Any], int]:
    home = home.expanduser().absolute()
    _validate_home_tree(home)
    resident_root = home / "resident"
    private_root(resident_root)
    journal_path = resident_root / DEPLOY_JOURNAL_FILE
    if not journal_path.exists() and not journal_path.is_symlink():
        cur_rev = None
        if (home / "current").is_symlink():
            try:
                cur_rev = _slot_revision((home / "current").resolve(strict=True))
            except OSError:
                cur_rev = None
        return (
            {"ok": True, "status": "noop", "revision": cur_rev},
            0,
        )

    journal = _read_private_json(journal_path)
    prev_raw = journal.get("previous_release")
    prev_rev = journal.get("previous_revision")
    if (
        not isinstance(prev_raw, str)
        or not prev_raw
        or not isinstance(prev_rev, str)
        or not SHA.fullmatch(prev_rev)
    ):
        raise UpdateBlocked("resident_journal_invalid")
    prev_slot = Path(prev_raw)
    if not prev_slot.is_dir():
        raise UpdateBlocked("resident_journal_invalid")
    target_raw = journal.get("target_release")
    target_slot = Path(target_raw) if isinstance(target_raw, str) and target_raw else None

    service_cfg = load_or_init_service_config(
        home,
        web_port=web_port,
        runtime_port=runtime_port,
        gateway_port=gateway_port,
        persist=False,
    )
    w_port, r_port, g_port = _resolve_ports(
        service_cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    origin = str(service_cfg.get("origin") or f"http://127.0.0.1:{g_port}")

    with (
        file_lock(resident_root, "supervisor.lock", exclusive=True),
        file_lock(resident_root, "admission.lock", exclusive=True),
    ):
        _check_gateway_children(home)
        node_bin = _discover_node24(home, service_cfg)
        _stop_gateway(home, g_port, no_launchd=no_launchd)
        _stop_web_and_runtime(
            home,
            [p for p in (target_slot, prev_slot) if p is not None],
            w_port,
            r_port,
            node_bin,
        )
        _atomic_symlink(prev_slot, home / "current")
        prev_link = home / "previous"
        if prev_link.is_symlink():
            try:
                if target_slot is not None and prev_link.resolve() == target_slot.resolve():
                    prev_link.unlink(missing_ok=True)
            except OSError:
                prev_link.unlink(missing_ok=True)

        svc_snap = journal.get("service_config_snapshot")
        if isinstance(svc_snap, dict) and svc_snap.get("schema_version") == 1:
            _atomic_json(resident_root / SERVICE_CONFIG_FILE, svc_snap)
            service_cfg = svc_snap
        dsh_source, node_bin = _restore_snapshot_or_reconstruct(
            home, prev_slot, prev_rev, journal, service_cfg, w_port, r_port, g_port
        )
        _start_web_and_runtime(home, prev_slot, dsh_source, node_bin, w_port, r_port, prev_rev)
        _start_gateway(
            home, home / "current", node_bin, g_port, origin, prev_rev, no_launchd=no_launchd
        )
        if (
            target_slot is not None
            and target_slot.resolve() != prev_slot.resolve()
            and target_slot.resolve().parent == (home / "releases").resolve()
        ):
            shutil.rmtree(target_slot, ignore_errors=True)
        journal_path.unlink(missing_ok=True)
        _sync_directory(resident_root)

    _record_state(home, "rolled_back", deployed=prev_rev)
    return (
        {
            "ok": True,
            "status": "rolled_back",
            "revision": prev_rev,
            "current": str(prev_slot),
        },
        0,
    )
