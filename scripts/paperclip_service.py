#!/usr/bin/env python3
"""Managed local Paperclip daemon controller for Research Workbench (127.0.0.1:8090).

Strictly isolated to the RWB-owned Paperclip data directory and loopback port.
Never touches Leon's Lab (port 8097 / ~/.paperclip) or production 8443.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8090
DEFAULT_DATA_DIR = Path.home() / ".research-workbench" / "paperclip"
DEFAULT_STARTUP_TIMEOUT_SEC = 45.0
DEFAULT_STOP_TIMEOUT_SEC = 10.0

# Hard safety rails: never touch production gateway or Leon's Lab Paperclip.
FORBIDDEN_PORTS = frozenset({8443, 8097})
FORBIDDEN_DATA_ROOTS = (Path.home() / ".paperclip",)

log = logging.getLogger("scripts.paperclip_service")


class PaperclipServiceError(RuntimeError):
    """Fail-closed error raised by the Paperclip service controller."""


def _configure_logging() -> None:
    if log.handlers:
        return
    log.setLevel(logging.INFO)
    log.propagate = False
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(handler)


def _validate_isolation(port: int, data_dir: Path) -> Path:
    if port in FORBIDDEN_PORTS or not (1024 <= port <= 65535):
        raise PaperclipServiceError(
            f"Refusing forbidden or invalid port {port} (forbidden={sorted(FORBIDDEN_PORTS)})"
        )
    resolved = data_dir.expanduser().resolve()
    for forbidden_root in FORBIDDEN_DATA_ROOTS:
        forbidden_resolved = forbidden_root.expanduser().resolve()
        if resolved == forbidden_resolved or forbidden_resolved in resolved.parents:
            raise PaperclipServiceError(
                f"Refusing forbidden Paperclip data_dir {resolved} "
                f"(overlaps protected root {forbidden_resolved})"
            )
    return resolved


def _pid_file(data_dir: Path, port: int) -> Path:
    return data_dir / f"rwb-paperclip-{port}.pid"


def _log_file(data_dir: Path, port: int) -> Path:
    return data_dir / f"rwb-paperclip-{port}.log"


def _runtime_info_file(data_dir: Path) -> Path:
    return data_dir / "instances" / "default" / "runtime-info.json"


def _base_url(port: int) -> str:
    return f"http://{DEFAULT_HOST}:{port}"


def _http_get_json(url: str, timeout: float = 3.0) -> tuple[int | None, Any]:
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(body) if body.strip() else None
        except json.JSONDecodeError:
            parsed = body
        return exc.code, parsed
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return None, None


def _is_pid_alive(pid: int) -> bool:
    if pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _list_processes() -> list[tuple[int, str]]:
    try:
        proc = subprocess.run(
            ["ps", "-axo", "pid=,command="],
            capture_output=True,
            text=True,
            check=True,
            timeout=5.0,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("ps_scan_failed err=%s", exc)
        return []
    entries: list[tuple[int, str]] = []
    for line in proc.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        entries.append((pid, parts[1]))
    return entries


def _cmdline_is_protected(cmdline: str) -> bool:
    home_dot_paperclip = str((Path.home() / ".paperclip").resolve())
    if home_dot_paperclip in cmdline or "/.paperclip" in cmdline:
        return True
    return "8097" in cmdline or "8443" in cmdline


def _cmdline_matches_managed_data_dir(cmdline: str, data_dir: Path) -> bool:
    if _cmdline_is_protected(cmdline):
        return False
    data_dir_str = str(data_dir)
    if f"--data-dir {data_dir_str}" in cmdline or f"--data-dir={data_dir_str}" in cmdline:
        return True
    return f"PAPERCLIP_HOME={data_dir_str}" in cmdline


def _is_paperclip_server_cmdline(cmdline: str) -> bool:
    lowered = cmdline.lower()
    if "paperclip_service.py" in lowered:
        return False
    if "postgres" in lowered and "-d " in lowered:
        return False
    return any(
        token in lowered
        for token in ("paperclipai", "/.bin/pc ", " pc ", "paperclip", "@paperclipai")
    )


def _read_pid_file(path: Path) -> int | None:
    if not path.is_file():
        return None
    try:
        raw = path.read_text(encoding="utf-8").strip()
        pid = int(raw)
        return pid if pid > 1 else None
    except (OSError, ValueError):
        return None


def _read_runtime_info(data_dir: Path) -> dict[str, Any] | None:
    info_path = _runtime_info_file(data_dir)
    if not info_path.is_file():
        return None
    try:
        parsed = json.loads(info_path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _find_managed_pids(data_dir: Path, port: int) -> list[int]:
    """Find PIDs strictly belonging to this managed Paperclip instance."""
    processes = _list_processes()
    cmdline_by_pid = dict(processes)
    current_pid = os.getpid()
    found: list[int] = []

    def _add(pid: int | None) -> None:
        if pid is None or pid <= 1 or pid == current_pid or pid in found:
            return
        if not _is_pid_alive(pid):
            return
        cmd = cmdline_by_pid.get(pid, "")
        if cmd and _cmdline_is_protected(cmd):
            return
        found.append(pid)

    # 1. Explicit PID file written by this controller.
    recorded_pid = _read_pid_file(_pid_file(data_dir, port))
    if recorded_pid is not None and _is_pid_alive(recorded_pid):
        cmd = cmdline_by_pid.get(recorded_pid, "")
        if not cmd or (
            not _cmdline_is_protected(cmd)
            and (
                _cmdline_matches_managed_data_dir(cmd, data_dir)
                or _is_paperclip_server_cmdline(cmd)
            )
        ):
            _add(recorded_pid)

    # 2. Paperclip's own runtime-info.json inside this isolated data_dir.
    runtime_info = _read_runtime_info(data_dir)
    if runtime_info is not None and runtime_info.get("port") == port:
        rt_pid = runtime_info.get("pid")
        if isinstance(rt_pid, int) and _is_pid_alive(rt_pid):
            cmd = cmdline_by_pid.get(rt_pid, "")
            if not cmd or (
                not _cmdline_is_protected(cmd)
                and (
                    _cmdline_matches_managed_data_dir(cmd, data_dir)
                    or _is_paperclip_server_cmdline(cmd)
                )
            ):
                _add(rt_pid)

    # 3. Process table scan restricted strictly to --data-dir <data_dir>.
    for pid, cmd in processes:
        if pid == current_pid:
            continue
        if _cmdline_matches_managed_data_dir(cmd, data_dir) and _is_paperclip_server_cmdline(cmd):
            _add(pid)

    return found


def _select_primary_pid(data_dir: Path, port: int) -> int | None:
    pids = _find_managed_pids(data_dir, port)
    if not pids:
        return None
    runtime_info = _read_runtime_info(data_dir)
    if runtime_info is not None and runtime_info.get("port") == port:
        rt_pid = runtime_info.get("pid")
        if isinstance(rt_pid, int) and rt_pid in pids:
            return rt_pid
    recorded = _read_pid_file(_pid_file(data_dir, port))
    if recorded is not None and recorded in pids:
        return recorded
    return pids[0]


def _resolve_paperclip_cli() -> list[str]:
    """Prefer locally cached npx paperclipai binary; fallback to npx."""
    npx_root = Path.home() / ".npm" / "_npx"
    candidates: list[Path] = []
    if npx_root.is_dir():
        for bin_path in npx_root.glob("*/node_modules/.bin/paperclipai"):
            if bin_path.exists() and os.access(bin_path, os.X_OK):
                candidates.append(bin_path)
    if candidates:
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return [str(candidates[0])]
    direct = shutil.which("paperclipai")
    if direct:
        return [direct]
    npx = shutil.which("npx") or "npx"
    return [npx, "-y", "paperclipai@latest"]


def get_status(port: int = DEFAULT_PORT, data_dir: Path = DEFAULT_DATA_DIR) -> dict[str, Any]:
    resolved_dir = _validate_isolation(port, data_dir)
    url = _base_url(port)
    health_code, health_payload = _http_get_json(f"{url}/api/health", timeout=3.0)
    running = (
        health_code == 200
        and isinstance(health_payload, dict)
        and (health_payload.get("status") == "ok")
    )
    version: str | None = None
    deployment_mode: str | None = None
    companies_count = 0
    if running and isinstance(health_payload, dict):
        raw_ver = health_payload.get("version") or health_payload.get("serverVersion")
        version = str(raw_ver) if raw_ver is not None else None
        raw_mode = health_payload.get("deploymentMode")
        deployment_mode = str(raw_mode) if raw_mode is not None else None
        comp_code, comp_payload = _http_get_json(f"{url}/api/companies", timeout=3.0)
        if comp_code == 200 and isinstance(comp_payload, list):
            companies_count = len(comp_payload)

    pid = _select_primary_pid(resolved_dir, port)
    return {
        "ok": running,
        "running": running,
        "url": url,
        "port": port,
        "data_dir": str(resolved_dir),
        "pid": pid,
        "version": version,
        "deployment_mode": deployment_mode,
        "companies_count": companies_count,
    }


def start_service(
    port: int = DEFAULT_PORT,
    data_dir: Path = DEFAULT_DATA_DIR,
    *,
    timeout_sec: float = DEFAULT_STARTUP_TIMEOUT_SEC,
) -> dict[str, Any]:
    resolved_dir = _validate_isolation(port, data_dir)
    current = get_status(port=port, data_dir=resolved_dir)
    if current["running"]:
        log.info("paperclip_already_running port=%s pid=%s", port, current["pid"])
        return {**current, "action": "start", "already_running": True}

    resolved_dir.mkdir(parents=True, exist_ok=True)
    cli_prefix = _resolve_paperclip_cli()
    cmd = [
        *cli_prefix,
        "run",
        "--data-dir",
        str(resolved_dir),
        "--bind",
        "loopback",
        "--no-repair",
    ]
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["PAPERCLIP_HOME"] = str(resolved_dir)
    env["PAPERCLIP_BIND"] = "loopback"
    env["PAPERCLIP_DEPLOYMENT_MODE"] = "local_trusted"
    path_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    for extra in ("/opt/homebrew/bin", "/usr/local/bin"):
        if extra not in path_parts and Path(extra).is_dir():
            path_parts.insert(0, extra)
    env["PATH"] = os.pathsep.join(path_parts)

    log_path = _log_file(resolved_dir, port)
    pid_path = _pid_file(resolved_dir, port)
    log.info("starting_paperclip cmd=%s port=%s data_dir=%s", cmd, port, resolved_dir)

    with log_path.open("ab") as log_handle:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(resolved_dir),
            start_new_session=True,
            close_fds=True,
        )

    pid_path.write_text(f"{proc.pid}\n", encoding="utf-8")

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        status = get_status(port=port, data_dir=resolved_dir)
        if status["running"]:
            if status["pid"] is None:
                status["pid"] = proc.pid
            log.info("paperclip_started port=%s pid=%s", port, status["pid"])
            return {
                **status,
                "action": "start",
                "already_running": False,
                "log_file": str(log_path),
                "pid_file": str(pid_path),
            }
        exit_code = proc.poll()
        if exit_code is not None:
            tail = _read_log_tail(log_path)
            raise PaperclipServiceError(
                f"Paperclip exited early with code {exit_code} while starting on port {port}. "
                f"Log ({log_path}):\n{tail}"
            )
        time.sleep(0.5)

    tail = _read_log_tail(log_path)
    raise PaperclipServiceError(
        f"Timed out after {timeout_sec:.0f}s waiting for {_base_url(port)}/api/health. "
        f"Log ({log_path}):\n{tail}"
    )


def _read_log_tail(log_path: Path, max_lines: int = 25) -> str:
    if not log_path.is_file():
        return "(log file not created)"
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-max_lines:])
    except OSError as exc:
        return f"(failed to read log: {exc})"


def stop_service(
    port: int = DEFAULT_PORT,
    data_dir: Path = DEFAULT_DATA_DIR,
    *,
    timeout_sec: float = DEFAULT_STOP_TIMEOUT_SEC,
) -> dict[str, Any]:
    resolved_dir = _validate_isolation(port, data_dir)
    pid_path = _pid_file(resolved_dir, port)
    target_pids = _find_managed_pids(resolved_dir, port)
    stopped_pids: list[int] = []

    for pid in target_pids:
        try:
            os.kill(pid, signal.SIGTERM)
            stopped_pids.append(pid)
            log.info("sent_sigterm pid=%s port=%s", pid, port)
        except ProcessLookupError:
            continue
        except PermissionError as exc:
            raise PaperclipServiceError(f"Permission denied stopping pid {pid}: {exc}") from exc

    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        alive = [pid for pid in stopped_pids if _is_pid_alive(pid)]
        if not alive:
            break
        time.sleep(0.25)

    still_alive = [pid for pid in stopped_pids if _is_pid_alive(pid)]
    for pid in still_alive:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGKILL)
            log.warning("sent_sigkill pid=%s port=%s", pid, port)

    if still_alive:
        kill_deadline = time.monotonic() + 3.0
        while time.monotonic() < kill_deadline and any(_is_pid_alive(p) for p in still_alive):
            time.sleep(0.2)

    with contextlib.suppress(OSError):
        if pid_path.exists():
            pid_path.unlink()

    post_status = get_status(port=port, data_dir=resolved_dir)
    return {
        **post_status,
        "ok": not post_status["running"],
        "action": "stop",
        "stopped_pids": stopped_pids,
    }


def restart_service(
    port: int = DEFAULT_PORT,
    data_dir: Path = DEFAULT_DATA_DIR,
    *,
    timeout_sec: float = DEFAULT_STARTUP_TIMEOUT_SEC,
) -> dict[str, Any]:
    stop_res = stop_service(port=port, data_dir=data_dir)
    if stop_res["running"]:
        raise PaperclipServiceError(
            f"Paperclip on port {port} is still responding after stop; refusing unsafe restart."
        )
    start_res = start_service(port=port, data_dir=data_dir, timeout_sec=timeout_sec)
    return {
        **start_res,
        "action": "restart",
        "stopped_pids": stop_res.get("stopped_pids", []),
    }


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Loopback Paperclip port (default: {DEFAULT_PORT}; forbidden: 8097, 8443)",
    )
    common.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help=f"Isolated Paperclip home/data directory (default: {DEFAULT_DATA_DIR})",
    )
    common.add_argument("--json", action="store_true", help="Emit JSON output to stdout")

    parser = argparse.ArgumentParser(
        description="Managed local Paperclip daemon controller (127.0.0.1:8090).",
        parents=[common],
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status", parents=[common], help="Check Paperclip health and metadata")
    start_p = sub.add_parser("start", parents=[common], help="Start Paperclip daemon if stopped")
    start_p.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_STARTUP_TIMEOUT_SEC,
        help=f"Health poll timeout in seconds (default: {DEFAULT_STARTUP_TIMEOUT_SEC})",
    )
    sub.add_parser("stop", parents=[common], help="Stop managed Paperclip instance safely")
    restart_p = sub.add_parser("restart", parents=[common], help="Restart managed Paperclip")
    restart_p.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_STARTUP_TIMEOUT_SEC,
        help=f"Health poll timeout in seconds (default: {DEFAULT_STARTUP_TIMEOUT_SEC})",
    )
    return parser


def _print_output(payload: dict[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    state = "RUNNING" if payload.get("running") else "STOPPED"
    print(
        f"Paperclip [{state}] url={payload.get('url')} pid={payload.get('pid')} "
        f"version={payload.get('version')} mode={payload.get('deployment_mode')} "
        f"companies={payload.get('companies_count')} data_dir={payload.get('data_dir')}"
    )


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "status":
            result = get_status(port=args.port, data_dir=args.data_dir)
            _print_output(result, args.json)
            return 0 if result["running"] else 1
        if args.command == "start":
            result = start_service(port=args.port, data_dir=args.data_dir, timeout_sec=args.timeout)
            _print_output(result, args.json)
            return 0 if result["ok"] else 1
        if args.command == "stop":
            result = stop_service(port=args.port, data_dir=args.data_dir)
            _print_output(result, args.json)
            return 0 if result["ok"] else 1
        if args.command == "restart":
            result = restart_service(
                port=args.port, data_dir=args.data_dir, timeout_sec=args.timeout
            )
            _print_output(result, args.json)
            return 0 if result["ok"] else 1
        raise PaperclipServiceError(f"Unsupported command: {args.command}")
    except PaperclipServiceError as exc:
        log.error("paperclip_service_error err=%s", exc)
        error_payload = {
            "ok": False,
            "error": str(exc),
            "port": getattr(args, "port", DEFAULT_PORT),
            "data_dir": str(getattr(args, "data_dir", DEFAULT_DATA_DIR)),
        }
        if getattr(args, "json", False):
            print(json.dumps(error_payload, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
