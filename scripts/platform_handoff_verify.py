#!/usr/bin/env python3
"""Cross-platform self-check CLI for macOS/Windows/Linux handoff evidence.

100% pure Python standard library (zero pydantic/FastAPI/third-party imports) so
it can run cleanly on bare host interpreters and offline virtualenvs across
macOS, Windows, and Linux.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MIN_PYTHON_VERSION = (3, 11)
REQUIRED_BOOTSTRAP_FILES: tuple[str, ...] = (
    "scripts/setup_web.py",
    "setup-web.sh",
    "setup-web.cmd",
    "requirements/web.in",
    "requirements/web.lock",
)


def _run_cmd(args: list[str], *, cwd: Path, timeout: float = 5.0) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(
            args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        return completed.returncode, completed.stdout.strip(), completed.stderr.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, "", str(exc)


def _collect_host_info() -> dict[str, Any]:
    return {
        "os_name": platform.system(),
        "os_release": platform.release(),
        "machine": platform.machine(),
        "sys_platform": sys.platform,
        "python_version": platform.python_version(),
        "python_version_info": list(sys.version_info[:3]),
        "python_executable": sys.executable,
        "filesystem_encoding": sys.getfilesystemencoding(),
        "default_encoding": sys.getdefaultencoding(),
        "utf8_mode": bool(getattr(sys.flags, "utf8_mode", 0)),
    }


def _collect_git_info(project_root: Path) -> dict[str, Any]:
    git_bin = shutil.which("git")
    if not git_bin:
        return {"available": False, "sha": None, "branch": None, "dirty_count": None}

    rc_sha, sha, err_sha = _run_cmd([git_bin, "rev-parse", "HEAD"], cwd=project_root)
    rc_branch, branch, _ = _run_cmd(
        [git_bin, "rev-parse", "--abbrev-ref", "HEAD"],
        cwd=project_root,
    )
    rc_status, status_out, _ = _run_cmd([git_bin, "status", "--porcelain"], cwd=project_root)
    dirty_lines = (
        [line for line in status_out.splitlines() if line.strip()] if rc_status == 0 else []
    )
    return {
        "available": rc_sha == 0 and bool(sha),
        "sha": sha if rc_sha == 0 else None,
        "branch": branch if rc_branch == 0 else None,
        "dirty_count": len(dirty_lines) if rc_status == 0 else None,
        "error": err_sha if rc_sha != 0 else None,
    }


def _collect_toolchains(project_root: Path) -> dict[str, Any]:
    node_bin = shutil.which("node")
    npm_bin = shutil.which("npm")
    node_version: str | None = None
    npm_version: str | None = None
    if node_bin:
        rc, out, _ = _run_cmd([node_bin, "--version"], cwd=project_root)
        if rc == 0 and out:
            node_version = out
    if npm_bin:
        rc, out, _ = _run_cmd([npm_bin, "--version"], cwd=project_root)
        if rc == 0 and out:
            npm_version = out
    return {
        "python": {
            "version": platform.python_version(),
            "meets_minimum": tuple(sys.version_info[:2]) >= MIN_PYTHON_VERSION,
            "min_required": ".".join(str(x) for x in MIN_PYTHON_VERSION),
        },
        "node": {
            "available": node_version is not None,
            "version": node_version,
        },
        "npm": {
            "available": npm_version is not None,
            "version": npm_version,
        },
    }


def _check_locking_compatibility() -> dict[str, Any]:
    is_windows = os.name == "nt" or sys.platform.startswith("win")
    has_fcntl = importlib.util.find_spec("fcntl") is not None
    has_msvcrt = importlib.util.find_spec("msvcrt") is not None
    if is_windows:
        ok = has_msvcrt
        mechanism = "msvcrt.locking" if has_msvcrt else "unavailable"
    else:
        ok = has_fcntl
        mechanism = "fcntl.flock" if has_fcntl else "unavailable"
    return {
        "name": "fcntl_and_locking",
        "status": "pass" if ok else "fail",
        "ok": ok,
        "detail": {
            "is_windows": is_windows,
            "has_fcntl": has_fcntl,
            "has_msvcrt": has_msvcrt,
            "mechanism": mechanism,
        },
    }


def _check_utf8_path_roundtrip() -> dict[str, Any]:
    sample_name = "投研验收_utf8_校验.json"
    sample_payload = {"probe": "跨平台编码校验", "ascii": "rwb-handoff"}
    try:
        with tempfile.TemporaryDirectory(prefix="rwb-platform-utf8-") as tmp_dir:
            target = Path(tmp_dir) / sample_name
            encoded = json.dumps(sample_payload, ensure_ascii=False, sort_keys=True)
            target.write_text(encoded, encoding="utf-8")
            roundtrip = json.loads(target.read_text(encoding="utf-8"))
            ok = target.name == sample_name and roundtrip == sample_payload
            return {
                "name": "utf8_path_roundtrip",
                "status": "pass" if ok else "fail",
                "ok": ok,
                "detail": {
                    "filename": sample_name,
                    "filesystem_encoding": sys.getfilesystemencoding(),
                },
            }
    except (OSError, UnicodeError, ValueError) as exc:
        log.warning("utf8_path_roundtrip_failed error=%s", exc)
        return {
            "name": "utf8_path_roundtrip",
            "status": "fail",
            "ok": False,
            "detail": {"error": str(exc)},
        }


def _check_setup_web_presence(project_root: Path) -> dict[str, Any]:
    present: list[str] = []
    missing: list[str] = []
    for rel in REQUIRED_BOOTSTRAP_FILES:
        candidate = project_root / rel
        if candidate.is_file():
            present.append(rel)
        else:
            missing.append(rel)
    ok = len(missing) == 0
    return {
        "name": "setup_web_present",
        "status": "pass" if ok else "fail",
        "ok": ok,
        "detail": {
            "present": present,
            "missing": missing,
        },
    }


def _check_health_url(health_url: str | None, *, timeout: float) -> dict[str, Any]:
    if not health_url:
        return {
            "name": "health_url",
            "status": "skip",
            "ok": True,
            "detail": {"reason": "not_requested"},
        }
    parsed = urllib.parse.urlsplit(health_url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return {
            "name": "health_url",
            "status": "fail",
            "ok": False,
            "detail": {"url": health_url, "error": "invalid_http_url"},
        }
    req = urllib.request.Request(
        health_url,
        headers={"Accept": "application/json", "User-Agent": "rwb-platform-handoff-verify/1"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status_code = int(getattr(resp, "status", 0))
            body_preview = resp.read(256).decode("utf-8", errors="replace")
            ok = 200 <= status_code < 300
            return {
                "name": "health_url",
                "status": "pass" if ok else "fail",
                "ok": ok,
                "detail": {
                    "url": health_url,
                    "status_code": status_code,
                    "body_bytes": len(body_preview.encode("utf-8")),
                },
            }
    except (urllib.error.URLError, OSError, ValueError) as exc:
        log.warning("health_url_check_failed url=%s error=%s", health_url, exc)
        return {
            "name": "health_url",
            "status": "fail",
            "ok": False,
            "detail": {
                "url": health_url,
                "error": str(exc),
            },
        }


def run_verification(
    *,
    project_root: Path | None = None,
    health_url: str | None = None,
    health_timeout: float = 5.0,
) -> dict[str, Any]:
    """Run all cross-platform handoff checks and return deterministic JSON-ready evidence."""
    root = (
        project_root.resolve() if project_root is not None else Path(__file__).resolve().parents[1]
    )
    host = _collect_host_info()
    git = _collect_git_info(root)
    toolchains = _collect_toolchains(root)

    python_check: dict[str, Any] = {
        "name": "python_version",
        "status": "pass" if toolchains["python"]["meets_minimum"] else "fail",
        "ok": bool(toolchains["python"]["meets_minimum"]),
        "detail": toolchains["python"],
    }
    git_check: dict[str, Any] = {
        "name": "git_exact_sha",
        "status": "pass" if git["available"] else "fail",
        "ok": bool(git["available"]),
        "detail": {"sha": git["sha"], "branch": git["branch"]},
    }

    checks: list[dict[str, Any]] = [
        python_check,
        git_check,
        _check_locking_compatibility(),
        _check_utf8_path_roundtrip(),
        _check_setup_web_presence(root),
        _check_health_url(health_url, timeout=health_timeout),
    ]
    overall_ok = all(bool(item["ok"]) for item in checks)

    return {
        "schema_version": 1,
        "overall_ok": overall_ok,
        "project_root": str(root),
        "host": host,
        "git": git,
        "toolchains": toolchains,
        "checks": checks,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Pure-stdlib cross-platform handoff verification CLI (macOS/Windows/Linux)."
    )
    parser.add_argument(
        "--project",
        default=None,
        help="Repository root path (defaults to parent of scripts/).",
    )
    parser.add_argument(
        "--health-url",
        default=None,
        help="Optional HTTP/HTTPS health endpoint URL to verify.",
    )
    parser.add_argument(
        "--health-timeout",
        type=float,
        default=5.0,
        help="Timeout in seconds for optional --health-url probe (default: 5.0).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="emit_json",
        help="Emit deterministic JSON evidence to stdout.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional path to write deterministic JSON evidence.",
    )
    args = parser.parse_args(argv)

    try:
        report = run_verification(
            project_root=Path(args.project) if args.project else None,
            health_url=args.health_url,
            health_timeout=float(args.health_timeout),
        )
    except (OSError, ValueError) as exc:
        log.error("platform_handoff_verify_failed error=%s", exc)
        sys.stderr.write(f"platform_handoff_verify_failed: {exc}\n")
        return 2

    rendered_json = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered_json, encoding="utf-8")

    if args.emit_json:
        sys.stdout.write(rendered_json)
    else:
        status_label = "PASS" if report["overall_ok"] else "FAIL"
        sys.stdout.write(
            f"Platform handoff verify: {status_label} "
            f"(os={report['host']['os_name']} arch={report['host']['machine']} "
            f"py={report['host']['python_version']} sha={report['git']['sha']})\n"
        )
        for chk in report["checks"]:
            sys.stdout.write(f"  - [{chk['status'].upper()}] {chk['name']}\n")

    return 0 if report["overall_ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
