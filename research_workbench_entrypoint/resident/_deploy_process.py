"""Process lifecycle, health checks, status inspection, and admission for resident deploy."""

from __future__ import annotations

import errno
import http.client
import json
import os
import plistlib
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4


def _facade():
    module = sys.modules.get(f"{__package__}.deploy")
    if module is not None:
        return module
    from . import deploy

    return deploy


def _record_state(home: Path, status_value: str, **fields: Any) -> dict[str, Any]:
    _m = _facade()
    payload = {"status": status_value, "checked_at": datetime.now(UTC).isoformat(), **fields}
    _m._atomic_json(home / "resident" / "state.json", payload)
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
    _m = _facade()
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
    web_listener = _m.listener_pids(web_port)
    if web_listener.state == "listening" and web_listener.pids:
        res = _m._http_get_json(web_port, "/api/research/resident", timeout=3.0)
        if res is None:
            return True, False
        status_code, payload = res
        if status_code != 200:
            return True, False
        if payload.get("active") is not False:
            if _m._is_transient_public_probe_only(payload):
                web_transient_only = True
            else:
                return True, False
    elif web_listener.state not in {"closed"}:
        return True, False

    rt_listener = _m.listener_pids(runtime_port)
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
                completed = _m.subprocess.run(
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
    _m = _facade()
    return _m._is_resident_busy_detail(home, web_port, runtime_port)[0]


def _port_in_use(port: int) -> bool:
    _m = _facade()
    listener = _m.listener_pids(port)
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
    _m = _facade()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(_m._port_in_use(p) for p in ports):
            return
        time.sleep(0.15)
    raise _m.UpdateBlocked("resident_ports_not_released")


def _stop_gateway(home: Path, gateway_port: int, *, no_launchd: bool) -> None:
    _m = _facade()
    server_root = home / "server"
    pid_path = server_root / "run" / "gateway.pid"
    if not no_launchd and sys.platform == "darwin":
        _m.subprocess.run(
            ["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{_m.GATEWAY_LABEL}"],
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
    listener = _m.listener_pids(gateway_port)
    for pid in listener.pids:
        fact = _m.probe_process(pid)
        if (
            fact.argv
            and any("app.research_web.multiuser.resident" in a for a in fact.argv)
            and str(server_root) in fact.argv
        ):
            pids.add(pid)
    for pid in sorted(pids):
        fact = _m.probe_process(pid)
        if fact.state != "alive":
            continue
        if fact.argv and str(server_root) not in fact.argv and not pid_path.exists():
            continue
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    deadline = time.monotonic() + 8.0
    while time.monotonic() < deadline and any(
        _m.probe_process(pid).state == "alive" for pid in pids
    ):
        time.sleep(0.15)
    for pid in sorted(pids):
        if _m.probe_process(pid).state == "alive":
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    pid_path.unlink(missing_ok=True)
    _m._wait_ports_closed((gateway_port,), timeout=10.0)


def _stop_web_and_runtime(
    home: Path,
    slot_candidates: list[Path],
    web_port: int,
    runtime_port: int,
    node_bin: Path | None,
) -> None:
    _m = _facade()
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
        completed = _m.subprocess.run(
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
                        fact = _m.probe_process(pid)
                        if fact.state == "alive":
                            os.kill(pid, signal.SIGTERM)
                            time.sleep(0.5)
                            if _m.probe_process(pid).state == "alive":
                                os.kill(pid, signal.SIGKILL)
                except (OSError, ValueError):
                    pass
                state_file.unlink(missing_ok=True)
    _m._wait_ports_closed((web_port, runtime_port), timeout=15.0)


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
    _m = _facade()
    del dsh_source, runtime_port
    slot_resolved = slot.resolve(strict=True)
    py = slot_resolved / ".venv/bin/python"
    if not py.is_file():
        raise _m.UpdateBlocked("resident_slot_python_missing")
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
        _m._configured_openbb_python_from_home(home)
        if openbb_python is None
        else _m._normalize_executable_file(openbb_python)
    )
    if resolved_openbb:
        env[_m.OPENBB_PYTHON_ENV] = resolved_openbb
    else:
        env.pop(_m.OPENBB_PYTHON_ENV, None)
    resolved_local_read = (
        _m._configured_local_data_read_from_home(home)
        if local_data_read_enabled is None
        else bool(local_data_read_enabled)
    )
    if resolved_local_read:
        env[_m.LOCAL_DATA_READ_ENV] = "1"
    else:
        env.pop(_m.LOCAL_DATA_READ_ENV, None)
    env.update(_m._sandbox_credential_env(home))
    completed = _m.subprocess.run(
        [str(py), "-c", script],
        cwd=slot_resolved,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if completed.returncode != 0:
        _m.log.error("resident_web_start_failed stderr=%s", completed.stderr[-1000:])
        raise _m.UpdateBlocked("resident_web_start_failed")

    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        res = _m._http_get_json(web_port, "/api/research/resident", timeout=2.0)
        if res is not None:
            status_code, payload = res
            if status_code == 200 and payload.get("revision") == target_sha:
                return
        time.sleep(0.2)
    raise _m.UpdateBlocked("resident_web_health_failed")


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
    _m = _facade()
    server_root = home / "server"
    if not (server_root / "accounts.sqlite3").is_file():
        return
    _m.private_root(server_root / "run")
    _m.private_root(home / "logs")
    current_resolved = current_link.resolve(strict=True)
    py = current_resolved / ".venv/bin/python"
    log_path = home / "logs" / "gateway.log"
    valid_openbb = (
        _m._configured_openbb_python_from_home(home)
        if openbb_python is None
        else _m._normalize_executable_file(openbb_python)
    )
    valid_local_read = (
        _m._configured_local_data_read_from_home(home)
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
            env[_m.OPENBB_PYTHON_ENV] = valid_openbb
        else:
            env.pop(_m.OPENBB_PYTHON_ENV, None)
        if valid_local_read:
            env[_m.LOCAL_DATA_READ_ENV] = "1"
        else:
            env.pop(_m.LOCAL_DATA_READ_ENV, None)
        env.update(_m._sandbox_credential_env(home, no_launchd=no_launchd))
        with log_path.open("ab", buffering=0) as stream:
            child = _m.subprocess.Popen(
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
        agents_dir = _m.Path.home() / "Library/LaunchAgents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        plist_path = agents_dir / f"{_m.GATEWAY_LABEL}.plist"
        plist_payload = {
            "Label": _m.GATEWAY_LABEL,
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
                **({_m.OPENBB_PYTHON_ENV: valid_openbb} if valid_openbb else {}),
                **({_m.LOCAL_DATA_READ_ENV: "1"} if valid_local_read else {}),
            },
        }
        tmp_plist = agents_dir / f".{_m.GATEWAY_LABEL}.{uuid4().hex}.plist"
        try:
            with tmp_plist.open("wb") as stream:
                plistlib.dump(plist_payload, stream)
            os.chmod(tmp_plist, 0o600)
            os.replace(tmp_plist, plist_path)
        finally:
            tmp_plist.unlink(missing_ok=True)
        _m.subprocess.run(
            ["/bin/launchctl", "bootout", f"gui/{os.getuid()}/{_m.GATEWAY_LABEL}"],
            capture_output=True,
            check=False,
            timeout=20,
        )
        _m.subprocess.run(
            ["/bin/launchctl", "enable", f"gui/{os.getuid()}/{_m.GATEWAY_LABEL}"],
            capture_output=True,
            check=False,
            timeout=20,
        )
        boot = _m.subprocess.run(
            ["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist_path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        if boot.returncode != 0:
            raise _m.UpdateBlocked("resident_gateway_launchd_failed")

    host_header = urlsplit(origin).netloc or f"127.0.0.1:{gateway_port}"
    deadline = time.monotonic() + 45.0
    while time.monotonic() < deadline:
        res = _m._http_get_json(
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
                if pid_raw.isdigit() and _m.probe_process(int(pid_raw)).state != "alive":
                    raise _m.UpdateBlocked("resident_gateway_exited")
        time.sleep(0.25)
    raise _m.UpdateBlocked("resident_gateway_health_failed")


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
    _m = _facade()
    meta_path = slot / _m.RELEASE_META_FILE
    if meta_path.is_file() and not meta_path.is_symlink():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            rev = meta.get("revision") if isinstance(meta, dict) else None
            if isinstance(rev, str) and _m.SHA.fullmatch(rev):
                return rev
        except (OSError, ValueError):
            pass
    if (slot / ".git").exists():
        try:
            rev = _m._run_git(slot, "rev-parse", "HEAD")
            if _m.SHA.fullmatch(rev):
                return rev
        except _m.UpdateBlocked:
            pass
    return None


def _verify_ci_for_revision(source: Path, target_sha: str) -> None:
    _m = _facade()
    gh = shutil.which("gh") or "/opt/homebrew/bin/gh"
    if not os.access(gh, os.X_OK):
        raise _m.UpdateBlocked("resident_gh_missing")
    remote_url = _m._run_git(source, "remote", "get-url", "origin")
    match = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$", remote_url)
    if not match:
        raise _m.UpdateBlocked("resident_remote_unrecognized")
    repo_slug = match.group(1)
    completed = _m.subprocess.run(
        [gh, "api", f"repos/{repo_slug}/commits/{target_sha}/check-runs"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if completed.returncode != 0:
        raise _m.UpdateBlocked("resident_ci_check_failed")
    payload = json.loads(completed.stdout)
    runs = payload.get("check_runs") if isinstance(payload, dict) else None
    if not isinstance(runs, list) or not runs:
        raise _m.UpdateBlocked("resident_ci_missing")
    bad = [
        run.get("name")
        for run in runs
        if run.get("status") != "completed"
        or run.get("conclusion") not in {"success", "neutral", "skipped"}
    ]
    if bad:
        raise _m.UpdateBlocked("resident_ci_not_green")


def status(
    home: Path,
    *,
    web_port: int | None = None,
    runtime_port: int | None = None,
    gateway_port: int | None = None,
) -> dict[str, Any]:
    _m = _facade()
    result = _m._slot_status(
        home, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    journal = home.expanduser() / "resident" / _m.DEPLOY_JOURNAL_FILE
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
    _m = _facade()
    home = home.expanduser().absolute()
    current_link = home / "current"
    previous_link = home / "previous"
    active_release: str | None = None
    current_revision: str | None = None
    if current_link.is_symlink():
        try:
            resolved = current_link.resolve(strict=True)
            active_release = str(resolved)
            current_revision = _m._slot_revision(resolved)
        except OSError:
            active_release = None
    previous_release: str | None = None
    previous_revision: str | None = None
    if previous_link.is_symlink():
        try:
            prev_resolved = previous_link.resolve(strict=True)
            previous_release = str(prev_resolved)
            previous_revision = _m._slot_revision(prev_resolved)
        except OSError:
            previous_release = None

    if active_release is None:
        state_path = home / "resident" / "state.json"
        if state_path.is_file() and not state_path.is_symlink():
            try:
                legacy_state = _m._read_private_json(state_path)
                return {
                    **legacy_state,
                    "active_release": None,
                    "current_revision": None,
                    "revision": None,
                    "current": None,
                    "previous": None,
                    "releases": [],
                }
            except _m.UpdateBlocked:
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
    service_path = home / "resident" / _m.SERVICE_CONFIG_FILE
    if service_path.is_file() and not service_path.is_symlink():
        try:
            service_cfg = _m._read_private_json(service_path)
        except _m.UpdateBlocked:
            service_cfg = {}
    w_port, r_port, g_port = _m._resolve_ports(
        service_cfg, web_port=web_port, runtime_port=runtime_port, gateway_port=gateway_port
    )
    manifest: dict[str, Any] = {}
    manifest_path = home / "install" / "manifest.json"
    if manifest_path.is_file() and not manifest_path.is_symlink():
        try:
            manifest = _m._read_private_json(manifest_path)
        except _m.UpdateBlocked:
            manifest = {}
    resident_json: dict[str, Any] = {}
    rj_path = home / "server" / "resident.json"
    if rj_path.is_file() and not rj_path.is_symlink():
        try:
            resident_json = _m._read_private_json(rj_path)
        except _m.UpdateBlocked:
            resident_json = {}
    state_json: dict[str, Any] = {}
    state_path = home / "resident" / "state.json"
    if state_path.is_file() and not state_path.is_symlink():
        try:
            state_json = _m._read_private_json(state_path)
        except _m.UpdateBlocked:
            state_json = {}

    openbb_cfg, openbb_ready = _m._configured_openbb_python(service_cfg)
    local_data_read = _m._configured_local_data_read(service_cfg)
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


def _check_gateway_children(home: Path) -> None:
    """Veto an unsafe stop. PID presence never authorizes ownership or cleanup."""
    _m = _facade()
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
            record = _m._read_private_json(owner)
            pids = record.get("pids")
            if (
                record.get("user") != user.name
                or not isinstance(pids, list)
                or not 1 <= len(pids) <= 2
                or any(type(pid) is not int or not 1 < pid <= 2147483647 for pid in pids)
            ):
                raise ValueError
            if any(_m.probe_process(pid).state != "alive" for pid in pids):
                raise ValueError
    except (OSError, ValueError, RuntimeError) as exc:
        _m.log.warning("resident_gateway_owner_unverified")
        raise _m.UpdateBlocked("resident_gateway_owner_unverified") from exc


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
    _m = _facade()
    timeout_val = float(
        os.environ.get("RWB_RESIDENT_WAIT_TIMEOUT")
        or (wait_timeout if wait_timeout is not None else _m.DEFAULT_WAIT_TIMEOUT)
    )
    deadline = time.monotonic() + timeout_val
    probe_deadline = time.monotonic() + 45.0
    while True:
        with _m.file_lock(resident_root, "admission.lock", exclusive=True):
            busy, transient_probe = _m._is_resident_busy_detail(home, web_port, runtime_port)
            if not busy:
                return True
        if not wait:
            if transient_probe and time.monotonic() < probe_deadline:
                time.sleep(0.4)
                continue
            return False
        if time.monotonic() >= deadline:
            raise _m.UpdateBlocked("resident_wait_timeout")
        time.sleep(0.4)
