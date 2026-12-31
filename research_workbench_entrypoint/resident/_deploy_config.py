"""Service configuration, runtime manifest sync, and snapshot restoration for resident deploy."""

from __future__ import annotations

import copy
import os
import sqlite3
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


def _facade():
    module = sys.modules.get(f"{__package__}.deploy")
    if module is not None:
        return module
    from . import deploy

    return deploy


def _resolve_ports(
    service_cfg: dict[str, Any],
    *,
    web_port: int | None,
    runtime_port: int | None,
    gateway_port: int | None,
) -> tuple[int, int, int]:
    _m = _facade()
    raw_ports = service_cfg.get("ports")
    ports = raw_ports if isinstance(raw_ports, dict) else {}
    resolved_web = web_port if web_port is not None else int(ports.get("web", _m.DEFAULT_WEB_PORT))
    resolved_runtime = (
        runtime_port
        if runtime_port is not None
        else int(ports.get("runtime", _m.DEFAULT_RUNTIME_PORT))
    )
    resolved_gateway = (
        gateway_port
        if gateway_port is not None
        else int(ports.get("gateway", _m.DEFAULT_GATEWAY_PORT))
    )
    for port in (resolved_web, resolved_runtime, resolved_gateway):
        if type(port) is not int or not 1 <= port <= 65535:
            raise _m.UpdateBlocked("resident_invalid_port")
    if len({resolved_web, resolved_runtime, resolved_gateway}) != 3:
        raise _m.UpdateBlocked("resident_port_collision")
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
    _m = _facade()
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise _m.UpdateBlocked("resident_openbb_python_invalid")
    if _has_control_chars(raw):
        raise _m.UpdateBlocked("resident_openbb_python_invalid")
    cleaned = raw.strip()
    if not cleaned:
        return ""
    normalized = _normalize_executable_file(cleaned)
    if not normalized:
        raise _m.UpdateBlocked("resident_openbb_python_invalid")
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
    _m = _facade()
    cfg_path = home / "resident" / _m.SERVICE_CONFIG_FILE
    if not (cfg_path.is_file() and not cfg_path.is_symlink()):
        return ""
    try:
        configured, ready = _configured_openbb_python(_m._read_private_json(cfg_path))
        return configured if ready else ""
    except _m.UpdateBlocked:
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
    _m = _facade()
    cfg_path = home / "resident" / _m.SERVICE_CONFIG_FILE
    if not (cfg_path.is_file() and not cfg_path.is_symlink()):
        return False
    try:
        return _configured_local_data_read(_m._read_private_json(cfg_path))
    except _m.UpdateBlocked:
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
    _m = _facade()
    path = home / "resident" / _m.SERVICE_CONFIG_FILE
    if path.exists() or path.is_symlink():
        cfg = _m._read_private_json(path)
        if cfg.get("schema_version") != 1:
            raise _m.UpdateBlocked("resident_service_config_invalid")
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
            "origin": f"http://127.0.0.1:{gateway_port or _m.DEFAULT_GATEWAY_PORT}",
            "ports": {
                "web": web_port or _m.DEFAULT_WEB_PORT,
                "runtime": runtime_port or _m.DEFAULT_RUNTIME_PORT,
                "gateway": gateway_port or _m.DEFAULT_GATEWAY_PORT,
            },
        }
    w_port, r_port, g_port = _m._resolve_ports(
        cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    cfg["ports"] = {"web": w_port, "runtime": r_port, "gateway": g_port}
    should_adopt_env = persist if adopt_env is None else adopt_env
    if openbb_python is not None:
        cfg["openbb_python"] = _validate_openbb_python(openbb_python)
    elif should_adopt_env:
        env_openbb = os.environ.get(_m.OPENBB_PYTHON_ENV)
        if env_openbb is not None and env_openbb.strip():
            cfg["openbb_python"] = _validate_openbb_python(env_openbb)
        elif "openbb_python" not in cfg or not isinstance(cfg.get("openbb_python"), str):
            cfg["openbb_python"] = ""
    elif "openbb_python" not in cfg or not isinstance(cfg.get("openbb_python"), str):
        cfg["openbb_python"] = ""
    if local_data_read_enabled is not None:
        cfg["local_data_read_enabled"] = bool(local_data_read_enabled)
    elif should_adopt_env:
        env_local_read = _parse_bool_env(os.environ.get(_m.LOCAL_DATA_READ_ENV))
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
        _m.private_root(home / "resident")
        _m._atomic_json(path, cfg)
    return cfg


def _discover_primary_user_id(home: Path, service_cfg: dict[str, Any]) -> str | None:
    _m = _facade()
    if isinstance(service_cfg.get("primary_user_id"), str) and service_cfg["primary_user_id"]:
        return service_cfg["primary_user_id"]
    rj_path = home / "server" / "resident.json"
    if rj_path.is_file() and not rj_path.is_symlink():
        try:
            rj = _m._read_private_json(rj_path)
            binding = rj.get("binding")
            if isinstance(binding, dict) and isinstance(binding.get("primary_user_id"), str):
                return binding["primary_user_id"]
        except _m.UpdateBlocked:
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
    _m = _facade()
    del dsh_state, dsh_source
    slot_resolved = slot.resolve(strict=True)
    data_root = home / "research-web"
    _m.private_root(data_root)
    _m.private_root(home / "install")
    _m.private_root(home / "server")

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
    _m._atomic_json(home / "install" / "manifest.json", manifest)

    slot_stat = slot_resolved.stat()
    data_stat = data_root.stat()
    primary_user_id = _m._discover_primary_user_id(home, service_cfg)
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
    _m._atomic_json(home / "server" / "resident.json", resident_json)


def _reconstruct_configs_for_slot(
    home: Path,
    slot: Path,
    revision: str,
    service_cfg: dict[str, Any],
    web_port: int,
    runtime_port: int,
    gateway_port: int,
) -> tuple[Path | None, Path]:
    _m = _facade()
    slot_resolved = slot.resolve(strict=True)
    py = _m._discover_python312(slot_resolved / ".venv/bin/python")
    node_bin = _m._discover_node24(home, service_cfg)
    lock_sha = _m._sha256_file(slot_resolved / "requirements/web.lock")
    py_ver = (
        _m._command_version(py)
        or f"{_m.RUNTIME_CONTRACT.python_major}.{_m.RUNTIME_CONTRACT.python_minor}"
    )
    node_ver = _m._command_version(node_bin) or "v24.0.0"
    _m._sync_runtime_configs(
        home,
        slot_resolved,
        revision,
        web_lock_sha256=lock_sha,
        cjpy_version=_m.CJPY_VERSION,
        cjpy_sha256=_m.CJPY_SHA256,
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
    _m = _facade()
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
            _m.log.info(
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
    _m = _facade()
    if isinstance(journal.get("manifest_snapshot"), dict) and isinstance(
        journal.get("resident_snapshot"), dict
    ):
        _m.private_root(home / "install")
        _m.private_root(home / "server")
        _m._atomic_json(home / "install" / "manifest.json", journal["manifest_snapshot"])
        restored_resident = _m._refresh_snapshot_binding_devices(
            home, prev_slot, journal["resident_snapshot"]
        )
        _m._atomic_json(home / "server" / "resident.json", restored_resident)
        if isinstance(journal.get("endpoints_snapshot"), dict):
            _m._atomic_json(home / "install" / "endpoints.json", journal["endpoints_snapshot"])
        node_bin = _m._discover_node24(home, service_cfg)
        return None, node_bin
    return _m._reconstruct_configs_for_slot(
        home,
        prev_slot,
        prev_revision,
        service_cfg,
        web_port,
        runtime_port,
        gateway_port,
    )
