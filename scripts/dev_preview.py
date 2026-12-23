#!/usr/bin/env python3
"""Isolated local Dev Preview supervisor and pure ASGI wrapper for Research Web."""

from __future__ import annotations

import argparse
import base64
import contextlib
import csv
import errno
import fcntl
import gzip
import hashlib
import http.client
import io
import json
import logging
import math
import os
import re
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
PROD_HOME = Path.home() / ".research-workbench"
DEFAULT_DEV_HOME = Path.home() / ".research-workbench-dev"
DEFAULT_WEB_PORT = 18088
DEFAULT_RUNTIME_PORT = 13081
FORBIDDEN_PORTS = frozenset({8088, 3081, 8089})
DEFAULT_PROD_NODE = PROD_HOME / "toolchain" / "node-v24.19.0-darwin-arm64" / "bin" / "node"
DEFAULT_PROD_NPM_CACHE = PROD_HOME / "runtime" / "npm-cache"
STATE_FILENAME = "dev-preview.json"
STARTUP_TIMEOUT_SECONDS = 45.0
BOOTSTRAP_TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{43}")
DEV_PRIVATE_ORIGIN_ENV = "RWB_DEV_PREVIEW_PRIVATE_ORIGIN"
DEV_PRIVATE_ORIGIN_RE = re.compile(
    r"^https://([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.tail[a-z0-9]+\.ts\.net)(?::(\d{1,5}))?$"
)
HOST_HEADER_RE = re.compile(
    r"^(?:\[[0-9A-Fa-f:]+\]|[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)(?::([1-9]\d{0,4}))?$"
)
LOOPBACK_HOST_NAMES = frozenset({"127.0.0.1", "localhost", "::1", "testserver"})
STAGE2_BUFFERED_ROUTES = frozenset(
    {
        ("GET", "/"),
        ("GET", "/api/research/resident"),
        ("GET", "/api/research/runtime"),
        ("POST", "/api/research/runtime/refresh"),
    }
)
TITLE_ORIGINAL = "<title>Research Workbench · Research</title>"
FRONTEND_SUFFIXES = frozenset({".css", ".json", ".md", ".mjs", ".ts", ".tsx", ".txt"})
RELOAD_DIRS = (
    "app",
    "core",
    "data_layer",
    "services",
    "research_workbench_entrypoint",
    "scripts",
)
SUBPROCESS_MARKERS: dict[str, tuple[str, ...]] = {
    "runtime": ("app.research_web.launch_runtime", "apps/cli/lib/bin.js"),
    "web": ("uvicorn", "scripts.dev_preview:dev_app"),
    "watch": ("dev_preview.py", "_watch"),
}

log = logging.getLogger("scripts.dev_preview")


class DevPreviewError(RuntimeError):
    """Fail-closed operational error with a stable machine-readable code."""

    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


@dataclass(frozen=True, slots=True)
class DevPaths:
    dev_home: Path
    data_home: Path
    credential_home: Path
    log_dir: Path
    run_dir: Path
    runtime_state_dir: Path
    frontend_cache_dir: Path
    frontend_mirror_dir: Path
    state_file: Path


def _configure_cli_logging(log_dir: Path | None = None) -> None:
    root = logging.getLogger("scripts.dev_preview")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    root.propagate = False
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setFormatter(formatter)
    root.addHandler(stderr_handler)
    if log_dir is not None:
        with contextlib.suppress(OSError):
            log_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            file_handler = logging.FileHandler(log_dir / "supervisor.log", encoding="utf-8")
            file_handler.setFormatter(formatter)
            root.addHandler(file_handler)


def _load_runtime_contract_facts(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    contract_path = repo_root / "runtimes" / "research_web.json"
    try:
        data = json.loads(contract_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DevPreviewError(
            "runtime_contract_unreadable",
            f"无法读取运行时契约文件: {contract_path}",
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("dsh"), dict):
        raise DevPreviewError("runtime_contract_invalid", "运行时契约格式无效")
    return data


def _pinned_dsh_commit(repo_root: Path = REPO_ROOT) -> str:
    commit = _load_runtime_contract_facts(repo_root)["dsh"].get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise DevPreviewError("runtime_contract_invalid", "DSH 固定提交号无效")
    return commit


def _pinned_dsh_closure_files(repo_root: Path = REPO_ROOT) -> int:
    count = _load_runtime_contract_facts(repo_root)["dsh"].get("closure_files")
    if type(count) is not int or count <= 0:
        raise DevPreviewError("runtime_contract_invalid", "DSH 闭包文件数配置无效")
    return count


def validate_dev_home(
    dev_home: Path | str,
    *,
    prod_home: Path | str = PROD_HOME,
    create: bool = False,
) -> Path:
    """Validate and optionally initialize an isolated dev home outside production."""
    raw_dev = Path(dev_home).expanduser()
    if raw_dev.is_symlink():
        raise DevPreviewError("dev_home_symlink_rejected", f"开发目录不可为符号链接: {raw_dev}")
    resolved_prod = Path(prod_home).expanduser().resolve()
    resolved_dev = raw_dev.resolve()
    home_dir = Path.home().resolve()

    if resolved_dev == resolved_prod or resolved_dev.is_relative_to(resolved_prod):
        raise DevPreviewError(
            "dev_home_collides_with_prod",
            f"开发目录 {resolved_dev} 不可指向或位于正式目录 {resolved_prod} 内",
        )
    if resolved_dev == home_dir or resolved_prod.is_relative_to(resolved_dev):
        raise DevPreviewError(
            "dev_home_too_broad",
            f"开发目录 {resolved_dev} 不可包含用户主目录或正式目录",
        )

    managed_names = ("research-web", "credentials", "run", "logs")
    if create:
        _ensure_private_dir(resolved_dev)
        for name in managed_names:
            _ensure_private_dir(resolved_dev / name)
        _ensure_private_dir(resolved_dev / "frontend-cache")
        _ensure_private_dir(resolved_dev / "runtime")
    else:
        if resolved_dev.exists():
            _check_existing_private_dir(resolved_dev, require_0700=True)
        for name in managed_names:
            subdir = resolved_dev / name
            if subdir.is_symlink() or subdir.exists():
                _check_existing_private_dir(subdir, require_0700=True)
    return resolved_dev


def _check_existing_private_dir(path: Path, *, require_0700: bool = True) -> None:
    if path.is_symlink():
        raise DevPreviewError("unsafe_dev_directory", f"目录不可为符号链接: {path}")
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise DevPreviewError("unsafe_dev_directory", f"路径不是目录: {path}")
    if os.name != "nt":
        if info.st_uid != os.getuid():
            raise DevPreviewError("unsafe_dev_directory", f"目录属主不匹配: {path}")
        if require_0700 and stat.S_IMODE(info.st_mode) & 0o077:
            raise DevPreviewError(
                "unsafe_dev_directory_mode",
                f"目录权限必须为 0700（当前 {oct(stat.S_IMODE(info.st_mode))}）: {path}",
            )


def _ensure_private_dir(path: Path) -> Path:
    if path.is_symlink():
        raise DevPreviewError("unsafe_dev_directory", f"目录不可为符号链接: {path}")
    if path.exists() and not path.is_dir():
        raise DevPreviewError("unsafe_dev_directory", f"路径已存在且不是目录: {path}")
    try:
        path.mkdir(parents=True, exist_ok=True, mode=0o700)
    except (FileExistsError, NotADirectoryError, OSError) as exc:
        raise DevPreviewError("unsafe_dev_directory", f"无法创建私有目录 {path}: {exc}") from exc
    _check_existing_private_dir(path, require_0700=False)
    if os.name != "nt":
        current_mode = stat.S_IMODE(path.lstat().st_mode)
        if current_mode != 0o700:
            os.chmod(path, 0o700)
    return path


def build_dev_paths(dev_home: Path) -> DevPaths:
    return DevPaths(
        dev_home=dev_home,
        data_home=dev_home / "research-web",
        credential_home=dev_home / "credentials",
        log_dir=dev_home / "logs",
        run_dir=dev_home / "run",
        runtime_state_dir=dev_home / "research-web" / "runtime",
        frontend_cache_dir=dev_home / "frontend-cache",
        frontend_mirror_dir=dev_home / "frontend-cache" / "ui_frontend",
        state_file=dev_home / "run" / STATE_FILENAME,
    )


def validate_ports(web_port: int, runtime_port: int) -> None:
    for label, port in (("web_port", web_port), ("runtime_port", runtime_port)):
        if type(port) is not int or not 1 <= port <= 65535:
            raise DevPreviewError("invalid_port", f"{label} 超出有效范围 (1-65535): {port}")
        if port in FORBIDDEN_PORTS:
            raise DevPreviewError(
                "port_collides_with_prod",
                f"{label}={port} 与正式上线版保留端口 {sorted(FORBIDDEN_PORTS)} 冲突",
            )
    if web_port == runtime_port:
        raise DevPreviewError(
            "port_collision",
            f"web_port ({web_port}) 与 runtime_port ({runtime_port}) 不可相同",
        )


def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as conn_sock:
        conn_sock.settimeout(0.25)
        if conn_sock.connect_ex((host, port)) == 0:
            return True
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as bind_sock:
        bind_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            bind_sock.bind((host, port))
        except OSError as exc:
            if exc.errno in {errno.EADDRINUSE, errno.EACCES}:
                return True
            raise
    return False


def _is_forbidden_prod_python(candidate: Path, *, prod_home: Path = PROD_HOME) -> bool:
    raw_prod = Path(os.path.abspath(Path(prod_home).expanduser()))
    resolved_prod = raw_prod.resolve()
    forbidden_slots: list[Path] = []
    for base in (raw_prod, resolved_prod):
        for slot_name in ("current", "releases"):
            slot = base / slot_name
            forbidden_slots.append(Path(os.path.abspath(slot)))
            with contextlib.suppress(OSError):
                forbidden_slots.append(slot.resolve())

    def _in_forbidden_slot(path: Path) -> bool:
        abs_path = Path(os.path.abspath(path))
        variants = [abs_path]
        with contextlib.suppress(OSError):
            variants.append(abs_path.parent.resolve() / abs_path.name)
        with contextlib.suppress(OSError):
            variants.append(abs_path.resolve())
        for variant in variants:
            for slot in forbidden_slots:
                if variant == slot or variant.is_relative_to(slot):
                    return True
        return False

    current = Path(os.path.abspath(candidate.expanduser()))
    visited: set[str] = set()
    for _ in range(40):
        if _in_forbidden_slot(current):
            return True
        key = str(current)
        if key in visited:
            break
        visited.add(key)
        # Check intermediate ancestor symlinks in current as well.
        prefix = Path(current.anchor) if current.anchor else Path(".")
        for part in current.parts[1:] if current.anchor else current.parts:
            prefix = prefix / part
            if prefix.is_symlink() and _in_forbidden_slot(prefix):
                return True
        if not current.is_symlink():
            break
        try:
            target = os.readlink(current)
        except OSError:
            break
        current = Path(os.path.abspath(current.parent / target))
    return _in_forbidden_slot(current)


def _probe_python_interpreter(python_path: Path) -> bool:
    if not python_path.is_file() or not os.access(python_path, os.X_OK):
        return False
    probe = (
        "import sys; "
        "assert sys.version_info[:2] == (3, 12); "
        "import uvicorn, watchfiles, fastapi, numpy, pandas, matplotlib, openpyxl"
    )
    try:
        completed = subprocess.run(
            [str(python_path), "-B", "-c", probe],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
            check=False,
        )
        return completed.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def resolve_dev_python(
    explicit_python: str | Path | None = None,
    *,
    repo_root: Path = REPO_ROOT,
    prod_home: Path = PROD_HOME,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Resolve the dev Python 3.12 interpreter without coupling to prod release slots."""
    env = os.environ if environ is None else environ
    configured = explicit_python or env.get("RWB_DEV_PYTHON")
    if configured:
        candidate = Path(configured).expanduser()
        if _is_forbidden_prod_python(candidate, prod_home=prod_home):
            raise DevPreviewError(
                "forbidden_prod_python",
                f"禁止将开发预览绑定到正式 release slot 解释器: {candidate}",
            )
        if not _probe_python_interpreter(candidate):
            raise DevPreviewError(
                "invalid_dev_python",
                f"指定的 Python 解释器不可用或缺少 Web/预览依赖: {candidate}",
            )
        return candidate.absolute()

    venv_python = repo_root / ".venv" / "bin" / "python"
    if venv_python.exists() and _probe_python_interpreter(venv_python):
        return venv_python.absolute()

    helper = repo_root / "scripts" / "research_web_test_env.py"
    if not helper.is_file():
        raise DevPreviewError("test_env_helper_missing", f"缺少环境检查脚本: {helper}")
    try:
        completed = subprocess.run(
            [sys.executable, str(helper), "--check", "--json"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        payload = json.loads(completed.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise DevPreviewError(
            "dev_python_discovery_failed",
            "无法通过 scripts/research_web_test_env.py 发现共享 Python 3.12 环境",
        ) from exc
    if completed.returncode != 0 or not isinstance(payload, dict) or not payload.get("healthy"):
        raise DevPreviewError(
            "dev_python_unhealthy",
            "共享 Python 3.12 测试环境缺失或不健康；请先核对 scripts/research_web_test_env.py",
            details={"test_env": payload if isinstance(payload, dict) else {}},
        )
    resolved = Path(str(payload["python"]))
    if _is_forbidden_prod_python(resolved, prod_home=prod_home):
        raise DevPreviewError(
            "forbidden_prod_python", f"拒绝使用正式 release slot 解释器: {resolved}"
        )
    return resolved.absolute()


def validate_dev_private_origin(raw: str | None) -> str | None:
    """Validate and normalize an optional Tailscale HTTPS dev preview origin."""
    if raw is None or raw == "":
        return None
    if not isinstance(raw, str):
        raise DevPreviewError("invalid_private_origin", "私网访问来源格式无效")
    match = DEV_PRIVATE_ORIGIN_RE.fullmatch(raw)
    if match is None:
        raise DevPreviewError(
            "invalid_private_origin",
            "私网访问来源必须为 https://<device>.tail<id>.ts.net[:port] 格式且不含路径、查询或凭据",
        )
    host, port_str = match.group(1), match.group(2)
    if port_str is not None:
        if port_str.startswith("0"):
            raise DevPreviewError("invalid_private_origin", "私网访问来源端口格式无效")
        port = int(port_str)
        if not 1 <= port <= 65535:
            raise DevPreviewError(
                "invalid_private_origin", "私网访问来源端口超出有效范围 (1-65535)"
            )
        if port != 443:
            return f"https://{host}:{port}"
    return f"https://{host}"


def resolve_dev_private_origin(
    explicit_origin: str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    state: Mapping[str, Any] | None = None,
) -> str | None:
    """Resolve dev private origin from CLI flag, env var, or optional persisted state."""
    env = os.environ if environ is None else environ
    if explicit_origin is not None:
        return validate_dev_private_origin(explicit_origin)
    env_origin = env.get(DEV_PRIVATE_ORIGIN_ENV)
    if env_origin is not None and (env_origin != "" or state is None):
        return validate_dev_private_origin(env_origin)
    if state is not None:
        state_origin = state.get("private_origin")
        if state_origin is not None:
            if not isinstance(state_origin, str):
                raise DevPreviewError("invalid_private_origin", "状态文件中的私网访问来源格式无效")
            return validate_dev_private_origin(state_origin)
    return None


def build_dev_env(
    paths: DevPaths,
    *,
    web_port: int,
    runtime_port: int,
    dsh_source: Path,
    private_origin: str | None = None,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build an isolated environment for dev preview child processes."""
    env = dict(os.environ if base_env is None else base_env)
    for key in (
        "RESEARCH_CONFIG_FILE",
        "RESEARCH_RESIDENT_HOME",
        "RESEARCH_RESIDENT_REVISION",
        "RESEARCH_WEB_PRIVATE_ORIGIN",
        DEV_PRIVATE_ORIGIN_ENV,
        "RWB_RELEASE_MANAGED",
        "RESEARCH_DESKTOP",
        "RWB_TENANT_MODE",
        "RWB_TENANT_SERVICE_ONLY",
        "RWB_DSH_STAGED",
        "RWB_MODEL_BACKEND",
    ):
        env.pop(key, None)

    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        value = env.get(key)
        if value and urlsplit(value).scheme.lower() not in {"http", "https"}:
            env.pop(key, None)

    validated_origin = validate_dev_private_origin(private_origin)
    env.update(
        {
            "RESEARCH_HOME": str(paths.dev_home),
            "RESEARCH_DATA_HOME": str(paths.data_home),
            "RESEARCH_CREDENTIAL_HOME": str(paths.credential_home),
            "LOG_DIR": str(paths.log_dir),
            "RESEARCH_RUNTIME_URL": f"http://127.0.0.1:{runtime_port}",
            "RESEARCH_RUNTIME_AUTH": str(paths.runtime_state_dir / "auth.json"),
            "RESEARCH_DSH_SOURCE": str(dsh_source),
            "RESEARCH_WEB_INTERNAL_URL": f"http://127.0.0.1:{web_port}",
            "RESEARCH_RUN_MODE": "web-prod",
            "PYTHONUNBUFFERED": "1",
            "RWB_DEV_PREVIEW": "1",
            "RWB_DEV_PREVIEW_HOME": str(paths.dev_home),
            "RWB_DEV_PREVIEW_WEB_PORT": str(web_port),
            "RWB_DEV_PREVIEW_RUNTIME_PORT": str(runtime_port),
        }
    )
    if validated_origin is not None:
        env[DEV_PRIVATE_ORIGIN_ENV] = validated_origin
    return env


def _validate_node24_binary(node: Path, *, repo_root: Path = REPO_ROOT) -> str:
    """Enforce the reviewed package's Node engine floor without importing core.settings."""
    node_contract = _load_runtime_contract_facts(repo_root).get("node", {})
    node_major = int(node_contract.get("major", 24))
    node_min_minor = int(node_contract.get("minimum_minor", 0))
    try:
        version = subprocess.check_output([str(node), "--version"], text=True, timeout=5).strip()
        match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    except (OSError, subprocess.SubprocessError) as exc:
        raise DevPreviewError("node24_probe_failed", f"无法确认 Node.js 版本: {node}") from exc
    if match is None:
        raise DevPreviewError("node24_invalid_version", f"Node.js 版本格式无效: {version}")
    major, minor, _ = map(int, match.groups())
    if not ((major == node_major and minor >= node_min_minor) or (major == 22 and minor >= 19)):
        raise DevPreviewError(
            "node24_unsupported",
            f"Node.js {version} 不满足 22.19.x+ 或 {node_major}.{node_min_minor}.x+ 要求",
        )
    return version.removeprefix("v")


def resolve_node24(
    *,
    prod_home: Path = PROD_HOME,
    environ: Mapping[str, str] | None = None,
    repo_root: Path = REPO_ROOT,
) -> tuple[Path, str]:
    """Locate and validate Node 24.x (preferring pinned toolchain over system Node)."""
    env = os.environ if environ is None else environ
    candidates: list[Path] = []
    if configured := env.get("RESEARCH_NODE_BINARY"):
        candidates.append(Path(configured).expanduser())
    prod_node = prod_home / "toolchain" / "node-v24.19.0-darwin-arm64" / "bin" / "node"
    candidates.append(prod_node)
    if which_node := shutil.which("node"):
        candidates.append(Path(which_node))

    last_error = "未找到可用的 Node.js 24.x"
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate)
        if key in seen or not candidate.is_file():
            continue
        seen.add(key)
        try:
            version = _validate_node24_binary(candidate, repo_root=repo_root)
            return candidate.resolve(), version
        except DevPreviewError as exc:
            last_error = f"{candidate}: {exc.message}"
    raise DevPreviewError("node24_unavailable", last_error)


def _resolve_npm_cli(node_bin: Path) -> Path:
    candidates = [
        node_bin.parent.parent / "lib" / "node_modules" / "npm" / "bin" / "npm-cli.js",
        node_bin.parent / "node_modules" / "npm" / "bin" / "npm-cli.js",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    npm_which = shutil.which("npm")
    if npm_which:
        resolved = Path(npm_which).resolve()
        if resolved.is_file():
            return resolved
    raise DevPreviewError("npm_unavailable", f"未找到与 {node_bin} 配套的 npm-cli.js")


def calculate_build_closure(source: Path) -> tuple[str, int]:
    """Hash the platform-neutral DSH runtime build closure (matches launch_runtime)."""
    digest = hashlib.sha256()
    count = 0
    for root in (source / "packages", source / "apps" / "cli", source / "vendor"):
        for path in sorted(root.rglob("*")):
            if (
                path.is_file()
                and "node_modules" not in path.parts
                and ("lib" in path.parts or path.suffix in {".yml", ".json", ".ts"})
            ):
                digest.update(path.relative_to(source).as_posix().encode())
                digest.update(path.read_bytes())
                count += 1
    return digest.hexdigest(), count


def _verify_dsh_tree(
    source: Path,
    *,
    pinned_commit: str,
    expected_closure_files: int,
) -> dict[str, Any]:

    if source.is_symlink() or not source.is_dir():
        raise DevPreviewError("dsh_source_invalid", f"DSH 目录无效或为符号链接: {source}")
    resolved = source.resolve()
    bin_js = resolved / "apps" / "cli" / "lib" / "bin.js"
    pkg_json = resolved / "package.json"
    if not bin_js.is_file() or not pkg_json.is_file():
        raise DevPreviewError("dsh_build_missing", f"DSH 构建产物缺失: {bin_js}")
    try:
        commit = subprocess.check_output(
            ["/usr/bin/git", "-C", str(resolved), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=10,
        ).strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise DevPreviewError("dsh_git_invalid", f"无法读取 DSH Git HEAD: {resolved}") from exc
    if commit != pinned_commit:
        raise DevPreviewError(
            "dsh_commit_mismatch",
            f"DSH 提交号 {commit} 与固定版本 {pinned_commit} 不符",
        )
    closure_sha256, closure_files = calculate_build_closure(resolved)
    if closure_files != expected_closure_files:
        raise DevPreviewError(
            "dsh_closure_mismatch",
            f"DSH 闭包文件数 {closure_files} 与期望 {expected_closure_files} 不符",
        )
    marker = resolved / ".rwb-dsh-source.json"
    if marker.is_file():
        try:
            attestation = json.loads(marker.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise DevPreviewError("dsh_marker_invalid", f"DSH 校验文件无效: {marker}") from exc
        if (
            attestation.get("closure_sha256") != closure_sha256
            or attestation.get("closure_files") != closure_files
        ):
            raise DevPreviewError("dsh_closure_mismatch", "DSH 闭包摘要与标记不一致")
    return {
        "path": resolved,
        "commit": commit,
        "closure_sha256": closure_sha256,
        "closure_files": closure_files,
    }


def resolve_or_provision_dsh(
    paths: DevPaths,
    *,
    explicit_source: Path | None = None,
    provision_dsh: bool = False,
    node_bin: Path | None = None,
    repo_root: Path = REPO_ROOT,
    prod_home: Path = PROD_HOME,
) -> Path:
    """Resolve dev DSH source, cloning via APFS CoW from prod cache if needed."""
    pinned_commit = _pinned_dsh_commit(repo_root)
    expected_files = _pinned_dsh_closure_files(repo_root)

    if explicit_source is not None:
        verified = _verify_dsh_tree(
            explicit_source,
            pinned_commit=pinned_commit,
            expected_closure_files=expected_files,
        )
        return verified["path"]

    dev_dsh_root = _ensure_private_dir(paths.dev_home / "runtime" / "dsh")
    dev_dsh = dev_dsh_root / pinned_commit
    if dev_dsh.exists():
        verified = _verify_dsh_tree(
            dev_dsh,
            pinned_commit=pinned_commit,
            expected_closure_files=expected_files,
        )
        return verified["path"]

    prod_dsh = prod_home / "runtime" / "dsh" / pinned_commit
    if prod_dsh.exists():
        _verify_dsh_tree(
            prod_dsh,
            pinned_commit=pinned_commit,
            expected_closure_files=expected_files,
        )
        staging = dev_dsh_root / f".{pinned_commit}.cow-staging-{os.getpid()}-{int(time.time())}"
        if staging.exists():
            shutil.rmtree(staging)
        try:
            cow = subprocess.run(
                ["/bin/cp", "-cR", str(prod_dsh), str(staging)],
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if cow.returncode != 0:
                if staging.exists():
                    shutil.rmtree(staging, ignore_errors=True)
                shutil.copytree(prod_dsh, staging, symlinks=True)
            _verify_dsh_tree(
                staging,
                pinned_commit=pinned_commit,
                expected_closure_files=expected_files,
            )
            staging.replace(dev_dsh)
            log.info("dsh_cow_provisioned source=%s target=%s", prod_dsh, dev_dsh)
            return dev_dsh.resolve()
        except Exception:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    if provision_dsh:
        from scripts.setup_web import SetupWebInstaller

        installer = SetupWebInstaller(
            project_root=repo_root,
            data_home=paths.dev_home,
            node_executable=node_bin,
        )
        installer.provision_dsh()
        verified = _verify_dsh_tree(
            dev_dsh,
            pinned_commit=pinned_commit,
            expected_closure_files=expected_files,
        )
        return verified["path"]

    raise DevPreviewError(
        "dsh_source_missing",
        (
            f"开发目录 {dev_dsh} 与正式缓存 {prod_dsh} 均未找到固定 DSH ({pinned_commit})。"
            "请传入 --dsh-source <path> 或 --provision-dsh 以显式构建。"
        ),
    )


def _atomic_write_json(path: Path, payload: object, *, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}-", dir=path.parent)
    descriptor_open = True
    try:
        if os.name != "nt":
            os.fchmod(fd, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            descriptor_open = False
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except Exception:
        if descriptor_open:
            with contextlib.suppress(OSError):
                os.close(fd)
        with contextlib.suppress(OSError):
            Path(tmp_name).unlink(missing_ok=True)
        raise


def exchange_bootstrap_token_for_cookie(
    *,
    runtime_port: int,
    bootstrap_token: str,
    timeout: float = 2.0,
) -> str:
    """Exchange a DSH bootstrap token for an authenticated session cookie without redirects."""
    if not BOOTSTRAP_TOKEN_RE.fullmatch(bootstrap_token):
        raise DevPreviewError("runtime_bootstrap_token_invalid", "DSH bootstrap_token 格式无效")
    connection = http.client.HTTPConnection("127.0.0.1", runtime_port, timeout=timeout)
    try:
        connection.request("GET", f"/?token={bootstrap_token}")
        response = connection.getresponse()
        response.read(4096)
        raw_cookie = response.getheader("Set-Cookie")
        if response.status != 303 or raw_cookie is None:
            raise DevPreviewError(
                "runtime_cookie_exchange_failed",
                f"DSH token 换取 cookie 失败: status={response.status}",
            )
        cookie = raw_cookie.split(";", 1)[0]
        if (
            not cookie.startswith("dsh-auth-")
            or "\r" in cookie
            or "\n" in cookie
            or len(cookie) > 4096
        ):
            raise DevPreviewError("runtime_cookie_invalid", "DSH 返回了无效的认证 Cookie")
        return cookie
    except (OSError, http.client.HTTPException) as exc:
        raise DevPreviewError(
            "runtime_cookie_exchange_failed",
            f"连接 DSH 认证端点失败: {exc}",
        ) from exc
    finally:
        connection.close()


def write_exchanged_runtime_auth(
    *,
    auth_path: Path,
    runtime_port: int,
    cookie: str,
    expected_cwd: Path,
    dsh_source: Path,
    pinned_commit: str,
) -> dict[str, str]:
    """Atomically rewrite auth.json with cookie metadata and without bootstrap_token."""
    try:
        package = json.loads((dsh_source / "package.json").read_text(encoding="utf-8"))
        version = str(package["version"])
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise DevPreviewError(
            "dsh_package_json_invalid", f"无法读取 DSH package.json: {exc}"
        ) from exc

    record = {
        "authority": f"127.0.0.1:{runtime_port}",
        "cookie": cookie,
        "cwd": str(expected_cwd.resolve()),
        "source_commit": pinned_commit,
        "version": version,
    }
    _atomic_write_json(auth_path, record, mode=0o600)
    return record


def wait_and_exchange_runtime_auth(
    *,
    runtime_proc: subprocess.Popen[Any],
    auth_path: Path,
    runtime_port: int,
    expected_cwd: Path,
    dsh_source: Path,
    pinned_commit: str,
    timeout: float = STARTUP_TIMEOUT_SECONDS,
) -> dict[str, str]:
    """Poll auth.json for bootstrap_token, exchange for cookie, and rewrite auth.json."""
    from app.research_web.runtime_auth import RuntimeAuthFileError, read_runtime_auth_record

    deadline = time.monotonic() + timeout
    expected_authority = f"127.0.0.1:{runtime_port}"
    expected_cwd_str = str(expected_cwd.resolve())

    while time.monotonic() < deadline:
        if runtime_proc.poll() is not None:
            raise DevPreviewError(
                "runtime_process_exited",
                f"DSH Runtime 进程提前退出 (code={runtime_proc.returncode})",
            )
        try:
            record = read_runtime_auth_record(auth_path)
        except (FileNotFoundError, RuntimeAuthFileError, OSError, json.JSONDecodeError):
            time.sleep(0.15)
            continue

        if (
            isinstance(record, dict)
            and record.get("authority") == expected_authority
            and record.get("cwd") == expected_cwd_str
            and record.get("source_commit") == pinned_commit
            and isinstance(record.get("bootstrap_token"), str)
            and BOOTSTRAP_TOKEN_RE.fullmatch(record["bootstrap_token"])
        ):
            cookie = exchange_bootstrap_token_for_cookie(
                runtime_port=runtime_port,
                bootstrap_token=record["bootstrap_token"],
            )
            return write_exchanged_runtime_auth(
                auth_path=auth_path,
                runtime_port=runtime_port,
                cookie=cookie,
                expected_cwd=expected_cwd,
                dsh_source=dsh_source,
                pinned_commit=pinned_commit,
            )
        time.sleep(0.15)

    raise DevPreviewError(
        "runtime_bootstrap_timeout",
        f"等待 DSH Runtime 在 {timeout:.0f}s 内生成 bootstrap_token 超时",
    )


def sync_frontend_mirror(source: Path, mirror: Path) -> dict[str, int]:
    """Mirror ui_frontend source into external cache, handling additions, edits, and deletions."""
    if source.is_symlink() or not source.is_dir():
        raise DevPreviewError("frontend_source_missing", f"前端源码目录无效: {source}")
    if mirror.is_symlink():
        raise DevPreviewError("frontend_mirror_unsafe", f"前端缓存目录不可为符号链接: {mirror}")
    mirror.mkdir(parents=True, exist_ok=True, mode=0o700)

    desired_dirs: set[Path] = {Path(".")}
    desired_files: dict[Path, Path] = {}
    for root, dirs, files in os.walk(source, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d != "node_modules" and not d.startswith("."))
        rel_root = Path(root).relative_to(source)
        for d in dirs:
            src_dir = Path(root) / d
            if src_dir.is_symlink():
                raise DevPreviewError(
                    "frontend_source_unsafe", f"前端源码不可含符号链接: {src_dir}"
                )
            desired_dirs.add(rel_root / d)
        for name in sorted(files):
            if name.startswith("."):
                continue
            src_file = Path(root) / name
            if src_file.is_symlink() or not src_file.is_file():
                raise DevPreviewError(
                    "frontend_source_unsafe", f"前端源码不可含符号链接: {src_file}"
                )
            desired_files[rel_root / name] = src_file

    removed = 0
    copied = 0

    for root, dirs, files in os.walk(mirror, topdown=False, followlinks=False):
        rel_root = Path(root).relative_to(mirror)
        if rel_root == Path("."):
            dirs[:] = [d for d in dirs if d != "node_modules"]
        elif rel_root.parts[0] == "node_modules":
            continue

        for name in files:
            rel_file = rel_root / name
            dst_file = Path(root) / name
            if rel_file not in desired_files or dst_file.is_symlink():
                dst_file.unlink()
                removed += 1

        for name in dirs:
            if rel_root == Path(".") and name == "node_modules":
                continue
            rel_dir = rel_root / name
            dst_dir = Path(root) / name
            if rel_dir not in desired_dirs or dst_dir.is_symlink():
                if dst_dir.is_symlink():
                    dst_dir.unlink()
                else:
                    shutil.rmtree(dst_dir)
                removed += 1

    for rel_dir in sorted(desired_dirs):
        if rel_dir == Path("."):
            continue
        dst_dir = mirror / rel_dir
        if dst_dir.is_symlink() or dst_dir.is_file():
            dst_dir.unlink()
        dst_dir.mkdir(parents=True, exist_ok=True)

    for rel_file, src_file in sorted(desired_files.items()):
        dst_file = mirror / rel_file
        if dst_file.is_symlink() or dst_file.is_dir():
            if dst_file.is_dir() and not dst_file.is_symlink():
                shutil.rmtree(dst_file)
            else:
                dst_file.unlink()
        src_bytes = src_file.read_bytes()
        needs_write = True
        if dst_file.is_file():
            with contextlib.suppress(OSError):
                if dst_file.read_bytes() == src_bytes:
                    needs_write = False
        if needs_write:
            dst_file.write_bytes(src_bytes)
            copied += 1

    return {"copied": copied, "removed": removed, "total": len(desired_files)}


@contextlib.contextmanager
def _build_file_lock(lock_path: Path) -> Iterator[None]:
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def build_shell_ui(
    paths: DevPaths,
    *,
    no_install: bool = False,
    node_bin: Path | None = None,
    repo_root: Path = REPO_ROOT,
    prod_home: Path = PROD_HOME,
) -> dict[str, Any]:
    """Sync ui_frontend to external cache, run tsc + vite build, and atomically swap shell-dist."""
    from app.research_web.shell_assets import (
        SHELL_ASSET_PATH,
        SHELL_BUNDLE_FILES,
        SHELL_FRONTEND,
        SHELL_MANIFEST,
        shell_assets_root,
        shell_build_manifest,
    )

    component = repo_root / "app" / "research_web"
    source = component / SHELL_FRONTEND
    target = component / SHELL_ASSET_PATH
    if target.parent.is_symlink() or not target.parent.is_dir():
        raise DevPreviewError("shell_assets_target_unsafe", f"前端输出父目录无效: {target.parent}")
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise DevPreviewError("shell_assets_target_unsafe", f"前端输出目录无效: {target}")

    if node_bin is None:
        node_bin, _ = resolve_node24(prod_home=prod_home)
    npm_cli = _resolve_npm_cli(node_bin)

    npm_cache = prod_home / "runtime" / "npm-cache"
    if not npm_cache.is_dir():
        npm_cache = _ensure_private_dir(paths.frontend_cache_dir / "npm-cache")
    npm_logs = _ensure_private_dir(paths.frontend_cache_dir / "npm-logs")

    node_env = {
        "PATH": f"{node_bin.parent}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "LANG": "en_US.UTF-8",
        "HOME": str(paths.frontend_cache_dir),
        "npm_config_cache": str(npm_cache),
        "npm_config_logs_dir": str(npm_logs),
        "npm_config_update_notifier": "false",
    }

    lock_path = paths.run_dir / "frontend-build.lock"
    with _build_file_lock(lock_path):
        sync_stats = sync_frontend_mirror(source, paths.frontend_mirror_dir)
        mirror = paths.frontend_mirror_dir
        lockfile = mirror / "package-lock.json"
        if not lockfile.is_file():
            raise DevPreviewError(
                "frontend_lockfile_missing", f"缺少 package-lock.json: {lockfile}"
            )
        lock_sha256 = hashlib.sha256(lockfile.read_bytes()).hexdigest()
        stamp_file = paths.frontend_cache_dir / "package-lock.sha256"
        tsc_bin = mirror / "node_modules" / "typescript" / "bin" / "tsc"
        vite_bin = mirror / "node_modules" / "vite" / "bin" / "vite.js"
        installed_stamp = (
            stamp_file.read_text(encoding="utf-8").strip() if stamp_file.is_file() else ""
        )
        ran_npm_ci = False
        if not (
            (mirror / "node_modules").is_dir()
            and tsc_bin.is_file()
            and vite_bin.is_file()
            and installed_stamp == lock_sha256
        ):
            if no_install:
                raise DevPreviewError(
                    "frontend_cache_miss", "前端依赖缓存缺失或与锁文件不匹配，已禁止安装"
                )
            ran_npm_ci = True
            ci_proc = subprocess.run(
                [
                    str(node_bin),
                    str(npm_cli),
                    "ci",
                    "--ignore-scripts",
                    "--no-audit",
                    "--no-fund",
                ],
                cwd=mirror,
                env=node_env,
                capture_output=True,
                text=True,
                timeout=240,
                check=False,
            )
            if ci_proc.returncode != 0:
                raise DevPreviewError(
                    "shell_dependency_install_failed",
                    f"前端依赖安装失败 (npm ci code={ci_proc.returncode})",
                    details={"stderr": ci_proc.stderr[-2000:], "stdout": ci_proc.stdout[-2000:]},
                )
            stamp_file.write_text(lock_sha256 + "\n", encoding="utf-8")

        if not tsc_bin.is_file() or not vite_bin.is_file():
            raise DevPreviewError("shell_build_tools_missing", "tsc 或 vite 构建工具缺失")

        with tempfile.TemporaryDirectory(prefix=".shell-build-", dir=component) as temporary:
            staging = Path(temporary)
            assets = staging / "assets"
            assets.mkdir(mode=0o755)

            tsc_proc = subprocess.run(
                [str(node_bin), str(tsc_bin), "--noEmit"],
                cwd=mirror,
                env=node_env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if tsc_proc.returncode != 0:
                raise DevPreviewError(
                    "shell_typecheck_failed",
                    "前端 TypeScript 类型检查失败",
                    details={"stderr": tsc_proc.stderr[-2000:], "stdout": tsc_proc.stdout[-2000:]},
                )

            vite_proc = subprocess.run(
                [str(node_bin), str(vite_bin), "build", "--outDir", str(assets)],
                cwd=mirror,
                env=node_env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            if vite_proc.returncode != 0:
                raise DevPreviewError(
                    "shell_vite_build_failed",
                    "前端 Vite 打包失败",
                    details={
                        "stderr": vite_proc.stderr[-2000:],
                        "stdout": vite_proc.stdout[-2000:],
                    },
                )

            produced = {path.name for path in assets.iterdir()}
            if produced != set(SHELL_BUNDLE_FILES):
                raise DevPreviewError(
                    "shell_build_asset_set_invalid",
                    f"前端构建产物集合不匹配: {sorted(produced)}",
                )
            mirror_manifest = shell_build_manifest(mirror, assets)
            repo_manifest = shell_build_manifest(source, assets)
            if mirror_manifest != repo_manifest:
                raise DevPreviewError(
                    "shell_source_changed",
                    "前端源码在构建过程中发生变更，已放弃发布",
                )
            compact_manifest = json.dumps(repo_manifest, sort_keys=True, separators=(",", ":"))
            manifest_bytes = compact_manifest.encode("utf-8")
            if len(manifest_bytes) > 1024:
                raise DevPreviewError(
                    "shell_manifest_too_large",
                    f"build.json 字节数 {len(manifest_bytes)} 超过 1024 上限",
                )
            (assets / SHELL_MANIFEST).write_bytes(manifest_bytes)

            previous = staging / "previous"
            try:
                if target.exists():
                    target.replace(previous)
                assets.replace(target)
            except OSError as exc:
                if previous.exists() and not target.exists():
                    with contextlib.suppress(OSError):
                        previous.replace(target)
                raise DevPreviewError(
                    "shell_frontend_publish_failed",
                    f"原子替换 shell-dist 失败: {exc}",
                ) from exc

        verified_root = shell_assets_root(component)
        if verified_root is None:
            raise DevPreviewError("shell_assets_verification_failed", "shell-dist 发布后校验失败")

    return {
        "ok": True,
        "target": str(target),
        "source_sha256": repo_manifest["source_sha256"],
        "manifest_bytes": len(manifest_bytes),
        "ran_npm_ci": ran_npm_ci,
        "sync": sync_stats,
    }


def _frontend_watch_filter(_change: object, raw_path: str) -> bool:
    path = Path(raw_path)
    if any(part.startswith(".") or part == "node_modules" for part in path.parts):
        return False
    return path.suffix in FRONTEND_SUFFIXES


def run_frontend_watch(paths: DevPaths, *, repo_root: Path = REPO_ROOT) -> int:
    """Watch app/research_web/ui_frontend/ and rebuild shell-dist on changes."""
    import watchfiles

    _configure_cli_logging(paths.log_dir)
    source = repo_root / "app" / "research_web" / "ui_frontend"
    node_bin, _ = resolve_node24()
    stop_event = threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        log.info("frontend_watch_stopping signal=%s", signum)
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    log.info("frontend_watch_started source=%s", source)
    for changes in watchfiles.watch(
        source,
        watch_filter=_frontend_watch_filter,
        debounce=350,
        stop_event=stop_event,
    ):
        if stop_event.is_set():
            break
        changed_files = sorted(str(item[1]) for item in changes)
        log.info("frontend_watch_rebuild_triggered files=%s", changed_files[:10])
        try:
            result = build_shell_ui(paths, node_bin=node_bin, repo_root=repo_root)
            log.info(
                "frontend_watch_rebuild_succeeded source_sha256=%s",
                result["source_sha256"],
            )
        except Exception as exc:  # noqa: BLE001 - keep watcher alive across transient edit errors
            log.error("frontend_watch_rebuild_failed error=%s", exc)
    log.info("frontend_watch_stopped")
    return 0


class DevPreviewMiddleware:
    """Pure ASGI wrapper distinguishing Dev Preview without buffering SSE/WS/lifespan."""

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        *,
        web_port: int,
        runtime_port: int,
        dev_home: Path,
        private_origin: str | None = None,
    ) -> None:
        self.app = app
        self.web_port = web_port
        self.runtime_port = runtime_port
        self.dev_home = dev_home
        self.private_origin = validate_dev_private_origin(private_origin)
        if self.private_origin is not None:
            parsed = urlsplit(self.private_origin)
            assert parsed.hostname is not None
            self._expected_host: str | None = parsed.hostname
            self._expected_port: int | None = parsed.port or 443
            self._expected_authority: str | None = (
                self._expected_host
                if self._expected_port == 443
                else f"{self._expected_host}:{self._expected_port}"
            )
            self._base_private_origin: str | None = f"https://{self._expected_host}"
        else:
            self._expected_host = None
            self._expected_port = None
            self._expected_authority = None
            self._base_private_origin = None
        now_ts = time.time()
        self._dev_users: dict[str, dict[str, Any]] = {
            "dev-admin": {
                "id": "dev-admin",
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "enabled": True,
                "active": True,
                "primary": True,
                "mcp_readonly_enabled": True,
                "active_sessions": 1,
                "last_active_at": now_ts,
                "runtime_status": "running",
                "data_bridge": {
                    "online": False,
                    "connected": False,
                    "platform": None,
                    "sources_count": 0,
                    "sources": [],
                },
                "storage_bytes": 24 * 1024 * 1024,
                "quota_bytes": 524288000,
                "allow_mcp_harness": True,
                "allow_custom_models": True,
                "expires_at": None,
            },
            "dev-user": {
                "id": "dev-user",
                "username": "test",
                "email": "test@example.com",
                "role": "user",
                "enabled": True,
                "active": True,
                "primary": False,
                "mcp_readonly_enabled": True,
                "active_sessions": 1,
                "last_active_at": now_ts - 300.0,
                "runtime_status": "running",
                "data_bridge": {
                    "online": False,
                    "connected": False,
                    "platform": None,
                    "sources_count": 0,
                    "sources": [],
                },
                "storage_bytes": 12 * 1024 * 1024,
                "quota_bytes": 524288000,
                "allow_mcp_harness": True,
                "allow_custom_models": True,
                "expires_at": None,
            },
        }
        self._dev_mcp_tokens: dict[str, list[dict[str, Any]]] = {
            "dev-admin": [],
            "dev-user": [],
        }
        self._dev_mcp_raw_tokens: dict[str, str] = {}
        self._dev_mcp_raw_by_id: dict[str, str] = {}
        self._dev_user_model_profiles: list[dict[str, Any]] = []
        self._dev_user_active_profile_id: str | None = None
        self._dev_shared_templates: list[dict[str, Any]] = [
            {
                "id": "dev-tpl-skill-company",
                "kind": "skill",
                "title": "上市公司财报深度拆解",
                "summary": "基于营业收入、毛利率与现金流结构快速形成财报核查要点。",
                "category": "个股研究",
                "content": (
                    "# 上市公司财报深度拆解\n\n"
                    "1. 核对近三年营收增速、毛利率与净利率变化。\n"
                    "2. 对比经营性现金流净额与归母净利润匹配度。\n"
                    "3. 标出应收账款、存货周转及资本开支异动。\n"
                ),
                "published_by": "admin",
                "updated_at": round(now_ts - 3600.0, 3),
            },
            {
                "id": "dev-tpl-report-weekly",
                "kind": "report_template",
                "title": "周度行业跟踪简报模板",
                "summary": "适用于行业高频数据跟踪、核心标的估值对比与风险提示的标准结构。",
                "category": "行业周报",
                "content": (
                    "# 周度行业跟踪简报\n\n"
                    "## 一、本周核心结论\n- 景气度变化与边际催化\n\n"
                    "## 二、高频数据跟踪\n- 价格、库存与开工率对比\n\n"
                    "## 三、估值与风险提示\n- 同业估值分位及下行风险\n"
                ),
                "published_by": "admin",
                "updated_at": round(now_ts - 1800.0, 3),
            },
        ]
        from app.research_web.multiuser.alerts import AdminAlertNotifier
        from app.research_web.multiuser.data_bridge import LocalDataBridgeBroker
        from app.research_web.shared_reports import SharedReportsStore
        from app.research_web.shared_watchlists import SharedWatchlistsStore

        self._dev_data_bridge = LocalDataBridgeBroker()
        self._dev_admin_alerts = AdminAlertNotifier(
            sender=lambda _url, _payload: (True, "dev_preview_ok")
        )
        self._dev_watchlists_store = SharedWatchlistsStore(self.dev_home / "shared")
        self._dev_reports_store = SharedReportsStore(self.dev_home / "shared")
        self._dev_mcp_connectivity: dict[str, dict[str, Any]] = {
            "dev-admin": {
                "last_connected_at": round(now_ts - 180.0, 3),
                "last_client_hint": "ClaudeCode",
            },
            "dev-user": {
                "last_connected_at": None,
                "last_client_hint": None,
            },
        }
        self._dev_local_reports_tree = self._build_dev_local_reports_fixture(now_ts)
        self._dev_security: dict[str, Any] = {
            "active_bans": [
                {
                    "ip": "203.0.113.9",
                    "reason": "bearer_rate_limited",
                    "expires_at": round(now_ts + 840.0, 3),
                }
            ],
            "locked_accounts": [],
            "user_call_ranking_24h": [
                {"username": "admin", "harness_calls": 42, "datahub_calls": 18, "total": 60},
                {"username": "test", "harness_calls": 15, "datahub_calls": 9, "total": 24},
            ],
            "events": [
                {
                    "id": "dev-evt-001",
                    "ts": round(now_ts - 180.0, 3),
                    "kind": "scanner_blocked",
                    "ip": "192.0.2.44",
                    "username": None,
                    "path": "/.env",
                    "reason": "scanner_path_blocked",
                    "detail": "kind=path",
                },
                {
                    "id": "dev-evt-002",
                    "ts": round(now_ts - 90.0, 3),
                    "kind": "login_failed",
                    "ip": "198.51.100.14",
                    "username": "test",
                    "path": "/api/server/login",
                    "reason": "invalid_credentials",
                    "detail": "failures=2",
                },
                {
                    "id": "dev-evt-003",
                    "ts": round(now_ts - 30.0, 3),
                    "kind": "ip_banned",
                    "ip": "203.0.113.9",
                    "username": None,
                    "path": "/mcp/harness",
                    "reason": "bearer_rate_limited",
                    "detail": "failures=20,ban_seconds=600",
                },
            ],
        }

    @staticmethod
    def _parse_host_header(headers: Iterable[tuple[bytes, bytes]]) -> tuple[str, str] | None:
        host_values = [value for key, value in headers if key.lower() == b"host"]
        if len(host_values) != 1:
            return None
        try:
            raw_host = host_values[0].decode("ascii")
        except UnicodeDecodeError:
            return None
        if not raw_host or HOST_HEADER_RE.fullmatch(raw_host) is None:
            return None
        try:
            parsed = urlsplit(f"//{raw_host}")
            port = parsed.port
        except ValueError:
            return None
        if (
            parsed.username is not None
            or parsed.password is not None
            or parsed.path != ""
            or parsed.query != ""
            or parsed.fragment != ""
            or not parsed.hostname
        ):
            return None
        if port is not None and not 1 <= port <= 65535:
            return None
        return raw_host, parsed.hostname.lower()

    @staticmethod
    def _get_cookie(scope: dict[str, Any], name: str) -> str | None:
        for key, value in scope.get("headers", []):
            if key.lower() != b"cookie":
                continue
            for part in value.decode("latin-1").split(";"):
                k, sep, v = part.strip().partition("=")
                if sep and k.strip() == name:
                    return v.strip()
        return None

    @staticmethod
    def _has_cookie(scope: dict[str, Any], name: str, expected: str) -> bool:
        return DevPreviewMiddleware._get_cookie(scope, name) == expected

    def _current_dev_user(self, scope: dict[str, Any]) -> dict[str, Any]:
        uid = self._get_cookie(scope, "rwb_dev_user")
        if uid and uid in self._dev_users:
            return dict(self._dev_users[uid])
        return dict(self._dev_users["dev-admin"])

    @staticmethod
    def _is_dev_user_expired(user_dict: Mapping[str, Any]) -> bool:
        exp = user_dict.get("expires_at")
        return exp is not None and time.time() >= float(exp)

    @staticmethod
    def _dev_permissions(user_dict: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "allow_mcp_harness": bool(user_dict.get("allow_mcp_harness", True)),
            "allow_custom_models": bool(user_dict.get("allow_custom_models", True)),
            "expires_at": user_dict.get("expires_at"),
        }

    def _mint_dev_mcp_token(self, user_id: str, label: str) -> tuple[str, dict[str, Any]]:
        import secrets as _secrets

        token_id = f"devtok-{_secrets.token_hex(6)}"
        raw_token = f"rwb_pat_{_secrets.token_hex(24)}"
        now_ts = time.time()
        item = {
            "id": token_id,
            "label": label,
            "token_prefix": raw_token[:16],
            "prefix": raw_token[:16],
            "created_at": now_ts,
            "last_used_at": None,
            "expires_at": None,
            "revoked": False,
        }
        bucket = self._dev_mcp_tokens.setdefault(user_id, [])
        bucket.insert(0, item)
        self._dev_mcp_raw_tokens[raw_token] = user_id
        self._dev_mcp_raw_by_id[token_id] = raw_token
        return raw_token, item

    def _bearer_dev_user_id(self, scope: dict[str, Any]) -> str | None:
        for key, value in scope.get("headers", []):
            if key.lower() == b"authorization":
                raw = value.decode("latin-1").strip()
                if raw.lower().startswith("bearer "):
                    return self._dev_mcp_raw_tokens.get(raw[7:].strip())
        return None

    @staticmethod
    async def _read_json_body(
        receive: Callable[[], Awaitable[dict[str, Any]]],
    ) -> dict[str, Any]:
        chunks: list[bytes] = []
        while True:
            msg = await receive()
            chunks.append(msg.get("body", b""))
            if not msg.get("more_body", False):
                break
        if not chunks:
            return {}
        try:
            parsed = json.loads(b"".join(chunks).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _active_dev_tokens_count(self, user_id: str) -> int:
        now_ts = time.time()
        return sum(
            1
            for tok in self._dev_mcp_tokens.get(user_id, [])
            if not tok.get("revoked")
            and (tok.get("expires_at") is None or float(tok["expires_at"]) > now_ts)
        )

    @staticmethod
    def _dev_quota_summary(user_dict: Mapping[str, Any]) -> dict[str, Any]:
        from app.research_web.multiuser.quota import DEFAULT_USER_QUOTA_BYTES, quota_summary

        used = int(user_dict.get("storage_bytes", 0) or 0)
        quota = int(
            user_dict.get("quota_bytes", DEFAULT_USER_QUOTA_BYTES) or DEFAULT_USER_QUOTA_BYTES
        )
        return quota_summary(used, quota)

    async def _build_dev_users_payload(self) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        for uid, raw_user in self._dev_users.items():
            bridge_raw = await self._dev_data_bridge.status(uid)
            bridge_online = bool(bridge_raw.get("connected"))
            bridge_sources = list(bridge_raw.get("sources") or [])
            item = dict(raw_user)
            q_summary = self._dev_quota_summary(item)
            item["quota_status"] = q_summary["quota_status"]
            item["mcp_tokens_count"] = self._active_dev_tokens_count(uid)
            item["data_bridge"] = {
                "online": bridge_online,
                "connected": bridge_online,
                "platform": bridge_raw.get("host_platform"),
                "sources_count": len(bridge_sources),
                "sources": bridge_sources,
                "reports_mounted": bool(bridge_raw.get("reports_mounted")),
                "reports_root_name": bridge_raw.get("reports_root_name"),
            }
            items.append(item)
        running_count = sum(1 for item in items if item.get("runtime_status") == "running")
        hibernated_count = sum(1 for item in items if item.get("runtime_status") == "hibernated")
        bridge_online_count = sum(1 for item in items if item["data_bridge"]["online"])
        return {
            "items": items,
            "primary_user_id": "dev-admin",
            "pool": {
                "running_count": running_count,
                "hibernated_count": hibernated_count,
                "max_instances": 10,
                "bridge_online_count": bridge_online_count,
                "idle_timeout_seconds": 1800.0,
                "lru_evict": True,
            },
            "dev_preview": True,
        }

    @staticmethod
    def _build_dev_sample_pdf_bytes() -> bytes:
        stream_data = (
            b"BT /F1 14 Tf 56 720 Td (Research Workbench Sample Local PDF Report) Tj "
            b"0 -24 Td /F1 10 Tf (Read-only local workstation mount preview fixture.) Tj ET"
        )
        objs = [
            b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
            b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
            (
                b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
            ),
            (
                f"4 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
                + stream_data
                + b"\nendstream\nendobj\n"
            ),
            b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        ]
        out = bytearray(b"%PDF-1.4\n")
        offsets: list[int] = [0]
        for obj in objs:
            offsets.append(len(out))
            out.extend(obj)
        xref_offset = len(out)
        out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
        out.extend(b"0000000000 65535 f \n")
        for off in offsets[1:]:
            out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
        out.extend(
            (
                f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
                f"startxref\n{xref_offset}\n%%EOF\n"
            ).encode("ascii")
        )
        return bytes(out)

    @classmethod
    def _build_dev_local_reports_fixture(cls, now_ts: float) -> dict[str, Any]:
        strategy_md = (
            "# 季度策略配置观察（本机示例）\n\n"
            "## 核心观点\n"
            "- 盈利修复斜率与流动性环境维持温和改善。\n"
            "- 重点关注现金流稳健、股息率具备吸引力的核心资产。\n\n"
            "## 估值与风险\n"
            "| 维度 | 当前状态 | 备注 |\n"
            "| --- | --- | --- |\n"
            "| 权益风险溢价 | 中性偏高 | 具备配置性价比 |\n"
            "| 信用利差 | 温和收窄 | 关注高频社融变化 |\n"
        )
        macro_md = (
            "# 宏观高频跟踪简报\n\n"
            "- 工业生产与出口订单保持韧性。\n"
            "- 建议持续跟踪通胀读数及财政发力节奏。\n"
        )
        notes_txt = (
            "Research Workbench Local Reports Mount Notes\n"
            "==========================================\n"
            "All drafts and final files remain on the user workstation.\n"
        )
        pdf_bytes = cls._build_dev_sample_pdf_bytes()
        return {
            "root_name": "local-reports",
            "dirs": {
                "": [
                    {
                        "name": "macro",
                        "rel_path": "macro",
                        "kind": "dir",
                        "ext": "",
                        "size": 0,
                        "mtime": round(now_ts - 600.0, 3),
                    },
                    {
                        "name": "quarterly-strategy-note.md",
                        "rel_path": "quarterly-strategy-note.md",
                        "kind": "file",
                        "ext": ".md",
                        "size": len(strategy_md.encode("utf-8")),
                        "mtime": round(now_ts - 120.0, 3),
                    },
                    {
                        "name": "sector-brief.pdf",
                        "rel_path": "sector-brief.pdf",
                        "kind": "file",
                        "ext": ".pdf",
                        "size": len(pdf_bytes),
                        "mtime": round(now_ts - 240.0, 3),
                    },
                    {
                        "name": "notes.txt",
                        "rel_path": "notes.txt",
                        "kind": "file",
                        "ext": ".txt",
                        "size": len(notes_txt.encode("utf-8")),
                        "mtime": round(now_ts - 900.0, 3),
                    },
                ],
                "macro": [
                    {
                        "name": "macro-outlook.md",
                        "rel_path": "macro/macro-outlook.md",
                        "kind": "file",
                        "ext": ".md",
                        "size": len(macro_md.encode("utf-8")),
                        "mtime": round(now_ts - 360.0, 3),
                    }
                ],
            },
            "files": {
                "quarterly-strategy-note.md": {
                    "kind": "markdown",
                    "name": "quarterly-strategy-note.md",
                    "rel_path": "quarterly-strategy-note.md",
                    "ext": ".md",
                    "size": len(strategy_md.encode("utf-8")),
                    "content": strategy_md,
                },
                "macro/macro-outlook.md": {
                    "kind": "markdown",
                    "name": "macro-outlook.md",
                    "rel_path": "macro/macro-outlook.md",
                    "ext": ".md",
                    "size": len(macro_md.encode("utf-8")),
                    "content": macro_md,
                },
                "notes.txt": {
                    "kind": "markdown",
                    "name": "notes.txt",
                    "rel_path": "notes.txt",
                    "ext": ".txt",
                    "size": len(notes_txt.encode("utf-8")),
                    "content": notes_txt,
                },
                "sector-brief.pdf": {
                    "kind": "pdf",
                    "name": "sector-brief.pdf",
                    "rel_path": "sector-brief.pdf",
                    "ext": ".pdf",
                    "size": len(pdf_bytes),
                    "mime": "application/pdf",
                    "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
                    "_raw_bytes": pdf_bytes,
                },
            },
        }

    def _dev_request_origin(self, scope: Mapping[str, Any]) -> str:
        hdrs = {k.lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        xf_host = hdrs.get("x-forwarded-host", "").strip().lower()
        xf_proto = hdrs.get("x-forwarded-proto", "").strip().lower()
        prefix = hdrs.get("x-forwarded-prefix", "").strip().rstrip("/")
        if prefix and not re.fullmatch(r"(?:/[a-z0-9][a-z0-9_-]{0,31}){1,4}\Z", prefix):
            prefix = ""
        if xf_host and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", xf_host):
            scheme = xf_proto if xf_proto in {"http", "https"} else "https"
            return f"{scheme}://{xf_host}{prefix}"
        if self.private_origin:
            return f"{self.private_origin}{prefix}"
        host_hdr = hdrs.get("host", "").strip().lower()
        if host_hdr and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", host_hdr):
            scheme = xf_proto if xf_proto in {"http", "https"} else str(scope.get("scheme", "http"))
            return f"{scheme}://{host_hdr}{prefix}"
        return f"http://127.0.0.1:{self.web_port}{prefix}"

    @staticmethod
    def _validate_dev_report_rel_path(raw_path: str, *, allow_empty: bool) -> str | None:
        if not isinstance(raw_path, str) or "\x00" in raw_path or "\\" in raw_path:
            return None
        cleaned = raw_path.strip()
        if cleaned.startswith("/"):
            return None
        if len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha():
            return None
        parts = [part for part in cleaned.split("/") if part and part != "."]
        if any(part == ".." for part in parts):
            return None
        if not allow_empty and not parts:
            return None
        return "/".join(parts)

    def _build_dev_security_overview(self) -> dict[str, Any]:
        now_ts = time.time()
        active_bans: list[dict[str, Any]] = []
        for entry in self._dev_security.get("active_bans", []):
            exp = float(entry.get("expires_at") or 0.0)
            if exp > now_ts:
                active_bans.append(
                    {
                        "ip": str(entry["ip"]),
                        "reason": str(entry.get("reason") or "security_ip_temporarily_blocked"),
                        "remaining_seconds": max(1, int(exp - now_ts + 0.999)),
                        "expires_at": exp,
                    }
                )
        locked_accounts: list[dict[str, Any]] = []
        for entry in self._dev_security.get("locked_accounts", []):
            exp = float(entry.get("expires_at") or 0.0)
            if exp > now_ts:
                locked_accounts.append(
                    {
                        "username": str(entry["username"]),
                        "failures": int(entry.get("failures", 5)),
                        "remaining_seconds": max(1, int(exp - now_ts + 0.999)),
                        "expires_at": exp,
                    }
                )
        cutoff = now_ts - 86400.0
        raw_events = [dict(evt) for evt in self._dev_security.get("events", [])]
        recent_failures = sum(
            1
            for evt in raw_events
            if float(evt.get("ts") or 0.0) > cutoff
            and evt.get("kind") in {"login_failed", "login_locked", "bearer_failed"}
        )
        rate_limits = sum(
            1
            for evt in raw_events
            if float(evt.get("ts") or 0.0) > cutoff and evt.get("kind") == "rate_limited"
        )
        scanner_blocks = sum(
            1
            for evt in raw_events
            if float(evt.get("ts") or 0.0) > cutoff and evt.get("kind") == "scanner_blocked"
        )
        ranking = sorted(
            [dict(item) for item in self._dev_security.get("user_call_ranking_24h", [])],
            key=lambda item: (-int(item.get("total", 0)), str(item.get("username", ""))),
        )[:50]
        return {
            "summary": {
                "active_bans_count": len(active_bans),
                "locked_accounts_count": len(locked_accounts),
                "recent_failures_24h": recent_failures,
                "rate_limits_24h": rate_limits,
                "scanner_blocks_24h": scanner_blocks,
            },
            "active_bans": active_bans,
            "locked_accounts": locked_accounts,
            "user_call_ranking_24h": ranking,
            "events": list(reversed(raw_events))[:100],
            "dev_preview": True,
        }

    def _isolated_dev_user_response(
        self, method: str, path: str
    ) -> tuple[int, dict[str, Any]] | None:
        """Simulate a zero-config non-primary tenant in dev preview."""
        if method == "GET" and path == "/api/research/sessions":
            return 200, {"items": [], "dev_preview_isolated": True}
        if method == "GET" and path == "/api/research/delivery-channels":
            return 200, {"items": [], "dev_preview_isolated": True}
        if method == "GET" and path == "/api/research/operations/overview":
            return 200, {
                "range": "7d",
                "sessions": 0,
                "active_sessions": 0,
                "tokens": {"input": 0, "output": 0, "total": 0},
                "cost_usd": None,
                "dev_preview_isolated": True,
            }
        if method == "GET" and path == "/api/research/operations/storage":
            return 200, {
                "scope": "dev-preview-isolated/test",
                "categories": [
                    {
                        "id": "attachments",
                        "name": "附件",
                        "files": 0,
                        "bytes": 0,
                        "last_24h_bytes": 0,
                    },
                    {
                        "id": "datasets",
                        "name": "数据集",
                        "files": 0,
                        "bytes": 0,
                        "last_24h_bytes": 0,
                    },
                    {
                        "id": "artifacts",
                        "name": "报告与产物",
                        "files": 0,
                        "bytes": 0,
                        "last_24h_bytes": 0,
                    },
                    {
                        "id": "report_projects",
                        "name": "报告项目、模板与历史产物",
                        "files": 0,
                        "bytes": 0,
                        "last_24h_bytes": 0,
                    },
                ],
                "read_only": True,
                "dev_preview_isolated": True,
            }
        if method == "GET" and path == "/api/research/models":
            return 200, {"groups": [], "failures": [], "dev_preview_isolated": True}
        if method == "GET" and path == "/api/research/model-profiles":
            return 200, {
                "items": [dict(item) for item in self._dev_user_model_profiles],
                "active_id": self._dev_user_active_profile_id,
                "dev_preview_isolated": True,
            }
        if method == "GET" and path == "/api/research/runtime":
            return 200, {
                "connected": False,
                "health_check_passed": False,
                "execution_engine": "dsh",
                "provider": "",
                "runtime_provider": "DSH",
                "model": "",
                "version": "",
                "owned_runtime": True,
                "credential_required": True,
                "connection": {
                    "provider": "",
                    "protocol": "openai-completions",
                    "model": "",
                    "base_url": "",
                    "credential_mode": "api_key",
                    "revision": "",
                },
                "inference_verified": False,
                "credential_configured": False,
                "credential_code": "credential_missing",
                "credential_storage": "tenant_local",
                "configuration_saved": False,
                "runtime_applied": False,
                "configuration_uncertain": False,
                "model_application_scope": "new_sessions",
                "last_model_test": None,
                "last_successful_communication_at": None,
                "message": "尚未配置个人模型服务",
                "dev_preview_isolated": True,
            }
        if method == "GET" and path == "/api/research/watchlists":
            return 200, {"items": [], "dev_preview_isolated": True}
        if method == "GET" and path == "/api/research/plugins":
            return 200, {
                "items": [],
                "pending": [],
                "deferred_updates": [],
                "engine": "dsh",
                "dev_preview_isolated": True,
            }
        if method == "GET" and path == "/api/research/data/catalog":
            return 200, {
                "summary": {"total_sources": 0, "callable_sources": 0, "configured_sources": 0},
                "capabilities": [],
                "sources": [],
                "bindings": [],
                "business_domains": [],
                "runtime_health": {
                    "local_data_bridge_required": True,
                    "local_data_bridge_connected": False,
                },
                "dev_preview_isolated": True,
            }
        if method == "GET" and path == "/api/research/data/warehouse":
            return 200, {
                "configured": False,
                "enabled": False,
                "profile_id": None,
                "configuration": {},
                "password_configured": False,
                "scope": "personal",
                "shared_supported": False,
                "calendar_ready": False,
                "health": "untested",
                "failure_code": None,
                "dev_preview_isolated": True,
            }
        if method == "GET" and path == "/api/research/knowledge":
            return 200, {
                "enabled": False,
                "configured": False,
                "workspace_id": None,
                "user_id": None,
                "connectivity": "not_verified",
                "last_verified_at": None,
                "management_url": None,
                "credential_cleanup_pending": False,
                "sync": {"configured": False, "enabled": False},
                "dev_preview_isolated": True,
            }
        if (method == "GET" and path == "/api/research/discovery/feed") or (
            method == "POST"
            and path.startswith("/api/research/data/tools/")
            and path.endswith("/execute")
        ):
            return 503, {
                "error": {
                    "code": "local_data_bridge_offline",
                    "message": "尚未连接本机数据源，请前往「账号」下载并运行本机数据源启动包。",
                },
                "dev_preview_isolated": True,
            }
        return None

    @staticmethod
    async def _send_json_error(
        send: Callable[[dict[str, Any]], Awaitable[None]],
        status_code: int,
        payload: dict[str, Any],
        extra_headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"cache-control", b"no-store"),
            (b"x-content-type-options", b"nosniff"),
        ]
        if extra_headers:
            headers.extend(extra_headers)
        await send({"type": "http.response.start", "status": status_code, "headers": headers})
        await send({"type": "http.response.body", "body": body, "more_body": False})

    def _inject_html(self, body: bytes) -> bytes:
        html = body.decode("utf-8", errors="replace")
        dev_title = f"<title>Research Workbench · Research [DEV :{self.web_port}]</title>"
        if TITLE_ORIGINAL in html:
            html = html.replace(TITLE_ORIGINAL, dev_title, 1)
        else:
            html = re.sub(
                r"<title[^>]*>.*?</title>",
                lambda match: (
                    dev_title
                    if "Research Workbench · Research" in match.group(0)
                    else f"<title>Research Workbench · Research [DEV :{self.web_port}]</title>"
                ),
                html,
                count=1,
                flags=re.IGNORECASE | re.DOTALL,
            )

        account_styles = (
            '<link rel="stylesheet" href="/server-static/profile.css">'
            '<link rel="stylesheet" href="/server-static/account-menu.css">'
            '<link rel="stylesheet" href="/server-static/account-workspace.css">'
        )
        head_close = html.lower().find("</head>")
        if head_close != -1:
            html = html[:head_close] + account_styles + html[head_close:]
        else:
            html = account_styles + html

        app_script = '<script type="module" src="/static/app.mjs"></script>'
        if app_script in html:
            html = html.replace(
                app_script,
                '<script type="module" src="/server-static/dev-session.mjs"></script>',
                1,
            )

        badge = (
            "<style data-rwb-dev-badge>"
            ".rwb-dev-preview-pill{"
            "position:fixed;left:72px;bottom:12px;z-index:2147483647;"
            "pointer-events:none;padding:4px 10px;border-radius:999px;"
            'font:600 11px/1.4 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;'
            "letter-spacing:0.04em;color:#fff7ed;"
            "background:rgba(194,65,12,0.92);"
            "border:1px solid rgba(255,237,213,0.45);"
            "box-shadow:0 4px 12px rgba(0,0,0,0.22);"
            "}"
            "</style>"
            f'<div class="rwb-dev-preview-pill" aria-hidden="true">DEV PREVIEW :{self.web_port}</div>'
        )
        lower = html.lower()
        body_close = lower.rfind("</body>")
        if body_close != -1:
            html = html[:body_close] + badge + html[body_close:]
        else:
            html = html + badge
        return html.encode("utf-8")

    def _merge_resident_json(self, body: bytes) -> bytes:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body
        if not isinstance(payload, dict):
            return body
        payload["dev_preview"] = True
        payload["dev_ports"] = {"web": self.web_port, "runtime": self.runtime_port}
        payload["dev_home"] = str(self.dev_home)
        if self.private_origin is not None:
            payload["dev_private_origin"] = self.private_origin
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def _rewrite_runtime_json(self, body: bytes) -> tuple[bytes, bool]:
        if self.private_origin is None:
            return body, False
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body, False
        if not isinstance(payload, dict):
            return body, False
        web_access = payload.get("web_access")
        if isinstance(web_access, dict) and web_access.get("mode") == "tailscale":
            payload["web_access"] = {"mode": "tailscale", "origin": self.private_origin}
            return (
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                True,
            )
        return body, False

    def _rewrite_runtime_refresh_json(self, body: bytes) -> tuple[bytes, bool]:
        if self.private_origin is None:
            return body, False
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return body, False
        if not isinstance(payload, dict):
            return body, False
        runtime_doc = payload.get("runtime")
        if not isinstance(runtime_doc, dict):
            return body, False
        web_access = runtime_doc.get("web_access")
        if isinstance(web_access, dict) and web_access.get("mode") == "tailscale":
            runtime_doc["web_access"] = {"mode": "tailscale", "origin": self.private_origin}
            return (
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                True,
            )
        return body, False

    async def __call__(
        self,
        scope: dict[str, Any],
        receive: Callable[[], Awaitable[dict[str, Any]]],
        send: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        working_scope = scope
        if self.private_origin is not None:
            assert self._expected_host is not None
            assert self._expected_port is not None
            assert self._expected_authority is not None
            assert self._base_private_origin is not None
            headers = list(scope.get("headers", []))
            parsed_host = self._parse_host_header(headers)
            if parsed_host is None:
                await self._send_json_error(
                    send, 400, {"error": {"code": "private_transport_denied"}}
                )
                return
            raw_host, host_name = parsed_host
            if host_name in LOOPBACK_HOST_NAMES:
                working_scope = scope
            elif host_name == self._expected_host:
                client = scope.get("client")
                peer_ok = client is None or (
                    isinstance(client, (tuple, list))
                    and len(client) >= 1
                    and client[0] in {"127.0.0.1", "::1"}
                )
                xfp_values = [
                    value.decode("latin-1")
                    for key, value in headers
                    if key.lower() == b"x-forwarded-proto"
                ]
                xfp_first = xfp_values[0].split(",", 1)[0].strip().lower() if xfp_values else ""
                tls_ok = str(scope.get("scheme", "")).lower() == "https" or xfp_first == "https"
                raw_host_lower = raw_host.lower()
                if self._expected_port == 443:
                    authority_ok = raw_host_lower in {
                        self._expected_host,
                        f"{self._expected_host}:443",
                    }
                else:
                    authority_ok = raw_host_lower == self._expected_authority

                if not (peer_ok and tls_ok and authority_ok):
                    await self._send_json_error(
                        send, 400, {"error": {"code": "private_transport_denied"}}
                    )
                    return

                origin_values = [
                    value.decode("latin-1") for key, value in headers if key.lower() == b"origin"
                ]
                if self._expected_port != 443 and any(
                    origin == self._base_private_origin for origin in origin_values
                ):
                    await self._send_json_error(
                        send,
                        403,
                        {"error": {"code": "origin_denied", "message": "跨站请求被拒绝"}},
                    )
                    return

                rewrite_origin = len(origin_values) == 1 and origin_values[0] == self.private_origin
                rewritten_headers: list[tuple[bytes, bytes]] = []
                for key, value in headers:
                    low_key = key.lower()
                    if low_key == b"host":
                        rewritten_headers.append((key, self._expected_host.encode("ascii")))
                    elif low_key == b"origin" and rewrite_origin:
                        rewritten_headers.append((key, self._base_private_origin.encode("ascii")))
                    else:
                        rewritten_headers.append((key, value))
                working_scope = {**scope, "scheme": "https", "headers": rewritten_headers}
            else:
                working_scope = scope

        method = str(working_scope.get("method", "GET")).upper()
        path = str(working_scope.get("path", ""))

        if method == "GET" and path == "/server-static/dev-session.mjs":
            active_user = self._current_dev_user(working_scope)
            active_quota = self._dev_quota_summary(active_user)
            active_perms = self._dev_permissions(active_user)
            is_primary = "true" if active_user.get("primary") else "false"
            user_json = json.dumps(
                {**active_user, **active_quota, "permissions": active_perms},
                ensure_ascii=False,
            )
            js_content = (
                "import { mountLegacyAccountMenu } from './account-menu.mjs';\n"
                "import { mountLegacyAccountWorkspace } from './account-workspace.mjs';\n"
                "import { safeLog } from '/static/core.mjs';\n"
                f"const user = {user_json};\n"
                "globalThis.__RWB_USER_ID__ = user.id;\n"
                "globalThis.__RWB_FINGPT_WORKSPACE__ = false;\n"
                "globalThis.__RWB_USER_ROLE__ = user.role;\n"
                "globalThis.__RWB_ACCOUNT__ = Object.freeze({ "
                "username: user.username, "
                "email: user.email, "
                "role: user.role, "
                "primary: Boolean(user.primary), "
                "mcp_readonly_enabled: Boolean(user.mcp_readonly_enabled), "
                "storage_used_bytes: user.storage_used_bytes, "
                "storage_quota_bytes: user.storage_quota_bytes, "
                "quota_status: user.quota_status, "
                "permissions: Object.freeze({ ...user.permissions }) "
                "});\n"
                f"document.documentElement.dataset.rwbPrimary = '{is_primary}';\n"
                "await import('/static/app.mjs');\n"
                "mountLegacyAccountMenu({ root: document.querySelector('#app'), user, logger: safeLog });\n"
                "mountLegacyAccountWorkspace({ root: document.querySelector('#app'), user, logger: safeLog });\n"
            ).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"text/javascript; charset=utf-8"),
                        (b"cache-control", b"no-store"),
                        (b"content-length", str(len(js_content)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": js_content, "more_body": False})
            return

        if method == "GET" and path.startswith("/server-static/"):
            rel = path[len("/server-static/") :]
            if rel and "/" not in rel and "\\" not in rel and ".." not in rel:
                server_static_dir = (REPO_ROOT / "app" / "research_web" / "ui" / "server").resolve()
                target = (server_static_dir / rel).resolve()
                if target.parent == server_static_dir and target.is_file():
                    mime = (
                        b"text/css; charset=utf-8"
                        if rel.endswith(".css")
                        else (
                            b"text/javascript; charset=utf-8"
                            if rel.endswith((".js", ".mjs"))
                            else b"application/octet-stream"
                        )
                    )
                    content = target.read_bytes()
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 200,
                            "headers": [
                                (b"content-type", mime),
                                (b"cache-control", b"no-store"),
                                (b"content-length", str(len(content)).encode("ascii")),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": content, "more_body": False})
                    return

        logged_out = self._has_cookie(working_scope, "rwb_dev_logged_out", "1")
        dev_user = self._current_dev_user(working_scope)
        is_primary = bool(dev_user.get("primary"))
        if method == "GET" and path == "/" and logged_out:
            await send(
                {
                    "type": "http.response.start",
                    "status": 303,
                    "headers": [
                        (b"location", b"/auth"),
                        (b"cache-control", b"no-store"),
                        (b"content-length", b"0"),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return
        if method == "GET" and path == "/api/server/me":
            if logged_out:
                await self._send_json_error(
                    send,
                    401,
                    {
                        "error": {"code": "login_required", "message": "请先登录"},
                        "dev_preview": True,
                    },
                )
                return
            if self._is_dev_user_expired(dev_user):
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "account_expired",
                            "message": "账号已过期，请联系管理员续期。",
                        },
                        "dev_preview": True,
                    },
                )
                return
            await self._send_json_error(
                send,
                200,
                {
                    "user": dev_user,
                    "email": dev_user.get("email"),
                    "user_group": dev_user.get("user_group"),
                    "must_change_password": bool(dev_user.get("must_change_password", False)),
                    "primary": is_primary,
                    "fingpt_workspace": False,
                    "active_sessions": int(dev_user.get("active_sessions", 1)),
                    "mcp_readonly_enabled": True,
                    **self._dev_quota_summary(dev_user),
                    "permissions": self._dev_permissions(dev_user),
                    "dev_preview": True,
                },
            )
            return
        if method == "GET" and path == "/api/server/data-bridge/status":
            bearer_uid = self._bearer_dev_user_id(working_scope)
            if bearer_uid is None and logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            target_uid = bearer_uid or str(dev_user["id"])
            bridge_state = await self._dev_data_bridge.status(target_uid)
            await self._send_json_error(
                send,
                200,
                {
                    **bridge_state,
                    "required": target_uid != "dev-admin",
                    "dev_preview": True,
                },
            )
            return
        if method == "POST" and path in {
            "/api/server/data-bridge/clear-cache",
            "/api/server/data-bridge/diagnose",
        }:
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            from app.research_web.multiuser.data_bridge import DataBridgeError

            uid = str(dev_user["id"])
            task_kind = "bridge.clear_cache" if path.endswith("/clear-cache") else "bridge.diagnose"
            try:
                res = await self._dev_data_bridge.dispatch(
                    uid, {"capability": task_kind, "task": task_kind}, timeout=15.0
                )
                await self._send_json_error(
                    send, 200, {"ok": True, **(res if isinstance(res, dict) else {})}
                )
            except DataBridgeError as exc:
                await self._send_json_error(
                    send, exc.status, {"error": {"code": exc.code, "message": exc.code}}
                )
            return
        if method == "POST" and path in {
            "/api/server/data-bridge/poll",
            "/api/server/data-bridge/result",
            "/api/server/data-bridge/disconnect",
        }:
            bearer_uid = self._bearer_dev_user_id(working_scope)
            if bearer_uid is None:
                await self._send_json_error(
                    send,
                    401,
                    {"error": {"code": "invalid_mcp_token", "message": "invalid_mcp_token"}},
                )
                return
            chunks: list[bytes] = []
            while True:
                msg = await receive()
                chunks.append(msg.get("body", b""))
                if not msg.get("more_body", False):
                    break
            try:
                body = json.loads(b"".join(chunks).decode("utf-8")) if chunks else {}
            except (ValueError, UnicodeDecodeError):
                body = {}
            from app.research_web.multiuser.data_bridge import DataBridgeError

            try:
                if path.endswith("/poll"):
                    job = await self._dev_data_bridge.poll(
                        bearer_uid,
                        client_id=str(body.get("client_id") or ""),
                        client_version=body.get("client_version"),
                        host_platform=str(body.get("host_platform") or "darwin"),
                        mode=str(body.get("mode") or "standalone"),
                        sources=list(body.get("sources") or []),
                        wait_seconds=float(body.get("wait_seconds", 25.0)),
                        cache_stats=body.get("cache_stats"),
                        reports_mounted=bool(body.get("reports_mounted", False)),
                        reports_root_name=body.get("reports_root_name"),
                    )
                    if job is None:
                        await send(
                            {
                                "type": "http.response.start",
                                "status": 204,
                                "headers": [(b"cache-control", b"no-store")],
                            }
                        )
                        await send({"type": "http.response.body", "body": b"", "more_body": False})
                        return
                    await self._send_json_error(send, 200, job)
                    return
                if path.endswith("/result"):
                    await self._dev_data_bridge.submit_result(
                        bearer_uid,
                        client_id=str(body.get("client_id") or ""),
                        job_id=str(body.get("job_id") or ""),
                        ok=bool(body.get("ok")),
                        result=body.get("result"),
                        error_code=body.get("error_code"),
                    )
                    await self._send_json_error(send, 200, {"ok": True})
                    return
                await self._dev_data_bridge.disconnect(
                    bearer_uid, client_id=str(body.get("client_id") or "") or None
                )
                await self._send_json_error(send, 200, {"ok": True})
                return
            except DataBridgeError as exc:
                await self._send_json_error(
                    send, exc.status, {"error": {"code": exc.code, "message": exc.code}}
                )
                return
        if method == "GET" and path == "/api/server/data-bridge/client-bundle":
            bearer_uid = self._bearer_dev_user_id(working_scope)
            if bearer_uid is None and logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            from app.research_web.multiuser.data_bridge import build_client_bundle_zip

            query_str = working_scope.get("query_string", b"").decode("latin-1")
            auto_token = "auto_token=0" not in query_str
            preset_token: str | None = None
            if bearer_uid is None and auto_token:
                preset_token, _ = self._mint_dev_mcp_token(str(dev_user["id"]), "本机数据源启动包")
            bundle_origin = self.private_origin or f"http://127.0.0.1:{self.web_port}"
            bundle = build_client_bundle_zip(
                bundle_origin,
                REPO_ROOT,
                preset_token=preset_token,
            )
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [
                        (b"content-type", b"application/zip"),
                        (
                            b"content-disposition",
                            b'attachment; filename="rwb-local-data-bridge.zip"',
                        ),
                        (b"cache-control", b"no-store"),
                        (b"content-length", str(len(bundle)).encode("ascii")),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": bundle, "more_body": False})
            return
        if path == "/api/server/me/mcp-tokens" and method in {"GET", "POST"}:
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            if self._is_dev_user_expired(dev_user):
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "account_expired",
                            "message": "账号已过期，请联系管理员续期。",
                        },
                        "dev_preview": True,
                    },
                )
                return
            uid = str(dev_user["id"])
            bucket = self._dev_mcp_tokens.setdefault(uid, [])
            if method == "GET":
                conn = self._dev_mcp_connectivity.get(
                    uid, {"last_connected_at": None, "last_client_hint": None}
                )
                await self._send_json_error(
                    send,
                    200,
                    {
                        "items": list(bucket),
                        "allowed": bool(dev_user.get("allow_mcp_harness", True)),
                        "endpoint_url": f"{self._dev_request_origin(working_scope)}/mcp/harness",
                        "last_connected_at": conn.get("last_connected_at"),
                        "last_client_hint": conn.get("last_client_hint"),
                        "dev_preview": True,
                    },
                )
                return
            chunks = []
            while True:
                msg = await receive()
                chunks.append(msg.get("body", b""))
                if not msg.get("more_body", False):
                    break
            try:
                body = json.loads(b"".join(chunks).decode("utf-8")) if chunks else {}
            except (ValueError, UnicodeDecodeError):
                body = {}
            label = str(body.get("label") or "").strip()[:64] or "dev-preview-device"
            raw_token, item = self._mint_dev_mcp_token(uid, label)
            await self._send_json_error(
                send, 201, {"token": raw_token, "item": item, "dev_preview": True}
            )
            return
        if method == "DELETE" and path.startswith("/api/server/me/mcp-tokens/"):
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            token_id = path.removeprefix("/api/server/me/mcp-tokens/").strip()
            uid = str(dev_user["id"])
            bucket = self._dev_mcp_tokens.setdefault(uid, [])
            self._dev_mcp_tokens[uid] = [t for t in bucket if t.get("id") != token_id]
            await self._send_json_error(send, 200, {"ok": True, "dev_preview": True})
            return
        if method == "POST" and path == "/api/server/me/password":
            chunks: list[bytes] = []
            while True:
                msg = await receive()
                chunks.append(msg.get("body", b""))
                if not msg.get("more_body", False):
                    break
            try:
                body = json.loads(b"".join(chunks).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                body = {}
            cur_pw = str(body.get("current_password") or "")
            new_pw = str(body.get("new_password") or "")
            if not cur_pw:
                await self._send_json_error(
                    send,
                    401,
                    {"error": {"code": "invalid_credentials", "message": "请输入当前密码"}},
                )
                return
            if len(new_pw) < 8:
                await self._send_json_error(
                    send,
                    400,
                    {"error": {"code": "invalid_password", "message": "新密码至少需要 8 个字符"}},
                )
                return
            dev_user["must_change_password"] = False
            stored_user = self._dev_users.get(str(dev_user.get("id") or ""))
            if stored_user is not None:
                stored_user["must_change_password"] = False
            await self._send_json_error(
                send, 200, {"ok": True, "revoked_sessions": 0, "dev_preview": True}
            )
            return
        if method == "POST" and path == "/api/server/me/sessions/revoke-others":
            await self._send_json_error(
                send, 200, {"ok": True, "revoked": 0, "active_sessions": 1, "dev_preview": True}
            )
            return
        if path == "/api/server/users" or path.startswith("/api/server/users/"):
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            if dev_user.get("role") != "admin":
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "administrator_required",
                            "message": "administrator_required",
                        }
                    },
                )
                return
            if method == "GET" and path == "/api/server/users":
                await self._send_json_error(send, 200, await self._build_dev_users_payload())
                return
            if method == "POST" and path == "/api/server/users":
                body = await self._read_json_body(receive)
                username = str(body.get("username") or "").strip().lower()
                password = str(body.get("password") or "")
                role = str(body.get("role") or "user").strip() or "user"
                raw_email = body.get("email")
                email = (
                    str(raw_email).strip().lower()
                    if isinstance(raw_email, str) and raw_email.strip()
                    else None
                )
                if not re.fullmatch(r"[a-z][a-z0-9_.-]{2,63}", username):
                    await self._send_json_error(
                        send,
                        400,
                        {"error": {"code": "invalid_username", "message": "invalid_username"}},
                    )
                    return
                if len(password) < 8:
                    await self._send_json_error(
                        send,
                        400,
                        {"error": {"code": "invalid_password", "message": "invalid_password"}},
                    )
                    return
                if role not in {"admin", "user"}:
                    await self._send_json_error(
                        send, 400, {"error": {"code": "invalid_role", "message": "invalid_role"}}
                    )
                    return
                if any(u.get("username") == username for u in self._dev_users.values()):
                    await self._send_json_error(
                        send,
                        409,
                        {"error": {"code": "username_exists", "message": "username_exists"}},
                    )
                    return
                if email and any(u.get("email") == email for u in self._dev_users.values()):
                    await self._send_json_error(
                        send, 409, {"error": {"code": "email_exists", "message": "email_exists"}}
                    )
                    return
                uid = f"dev-{secrets.token_hex(6)}"
                new_user = {
                    "id": uid,
                    "username": username,
                    "email": email,
                    "role": role,
                    "enabled": True,
                    "active": True,
                    "primary": False,
                    "mcp_readonly_enabled": True,
                    "active_sessions": 0,
                    "last_active_at": None,
                    "runtime_status": "stopped",
                    "data_bridge": {
                        "online": False,
                        "connected": False,
                        "platform": None,
                        "sources_count": 0,
                        "sources": [],
                    },
                    "storage_bytes": 0,
                    "quota_bytes": 524288000,
                    "allow_mcp_harness": True,
                    "allow_custom_models": True,
                    "expires_at": None,
                    "must_change_password": bool(body.get("must_change_password", False)),
                }
                self._dev_users[uid] = new_user
                self._dev_mcp_tokens[uid] = []
                await self._send_json_error(
                    send, 201, {"user": dict(new_user), "dev_preview": True}
                )
                return
            if method == "POST" and path == "/api/server/users/batch":
                body = await self._read_json_body(receive)
                items_in = body.get("items")
                csv_text = body.get("csv_text")
                rows_to_create: list[tuple[int, str, str | None, str, str | None]] = []
                if isinstance(items_in, list) and csv_text is None:
                    if len(items_in) > 100:
                        await self._send_json_error(
                            send,
                            400,
                            {
                                "error": {
                                    "code": "batch_limit_exceeded",
                                    "message": "batch_limit_exceeded",
                                }
                            },
                        )
                        return
                    for idx, item in enumerate(items_in, start=1):
                        if not isinstance(item, dict):
                            rows_to_create.append((idx, "", None, "user", "__INVALID__"))
                            continue
                        uname = str(item.get("username") or "").strip().lower()
                        raw_em = item.get("email")
                        uemail = (
                            str(raw_em).strip().lower()
                            if isinstance(raw_em, str) and raw_em.strip()
                            else None
                        )
                        urole = str(item.get("role") or "user").strip() or "user"
                        upw = str(item.get("password")) if item.get("password") else None
                        rows_to_create.append((idx, uname, uemail, urole, upw))
                elif isinstance(csv_text, str) and items_in is None:
                    raw_lines = [
                        (idx, line.strip())
                        for idx, line in enumerate(csv_text.splitlines(), start=1)
                        if line.strip() and not line.strip().startswith("#")
                    ]
                    if raw_lines:
                        first_cols = next(csv.reader([raw_lines[0][1]]))
                        if first_cols and first_cols[0].strip().lower() == "username":
                            raw_lines = raw_lines[1:]
                    if len(raw_lines) > 100:
                        await self._send_json_error(
                            send,
                            400,
                            {
                                "error": {
                                    "code": "batch_limit_exceeded",
                                    "message": "batch_limit_exceeded",
                                }
                            },
                        )
                        return
                    for idx, line in raw_lines:
                        cols = next(csv.reader(io.StringIO(line)))
                        if not cols or len(cols) > 4:
                            rows_to_create.append((idx, "", None, "user", "__INVALID__"))
                            continue
                        uname = cols[0].strip().lower()
                        uemail = (
                            cols[1].strip().lower() if len(cols) >= 2 and cols[1].strip() else None
                        )
                        urole = cols[2].strip() if len(cols) >= 3 and cols[2].strip() else "user"
                        upw = cols[3].strip() if len(cols) >= 4 and cols[3].strip() else None
                        rows_to_create.append((idx, uname, uemail, urole, upw))
                else:
                    await self._send_json_error(
                        send,
                        400,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return

                created_batch: list[dict[str, Any]] = []
                errors_batch: list[dict[str, Any]] = []
                for line_no, uname, uemail, urole, upw in rows_to_create:
                    if upw == "__INVALID__":
                        errors_batch.append(
                            {"line": line_no, "username": uname, "error": "invalid_csv_columns"}
                        )
                        continue
                    if not re.fullmatch(r"[a-z][a-z0-9_.-]{2,63}", uname):
                        errors_batch.append(
                            {"line": line_no, "username": uname, "error": "invalid_username"}
                        )
                        continue
                    if urole not in {"admin", "user"}:
                        errors_batch.append(
                            {"line": line_no, "username": uname, "error": "invalid_role"}
                        )
                        continue
                    if any(u.get("username") == uname for u in self._dev_users.values()):
                        errors_batch.append(
                            {"line": line_no, "username": uname, "error": "username_exists"}
                        )
                        continue
                    if uemail and any(u.get("email") == uemail for u in self._dev_users.values()):
                        errors_batch.append(
                            {"line": line_no, "username": uname, "error": "email_exists"}
                        )
                        continue
                    temp_pw = upw if upw is not None else secrets.token_urlsafe(12)
                    if len(temp_pw) < 8:
                        errors_batch.append(
                            {"line": line_no, "username": uname, "error": "invalid_password"}
                        )
                        continue
                    uid = f"dev-{secrets.token_hex(6)}"
                    self._dev_users[uid] = {
                        "id": uid,
                        "username": uname,
                        "email": uemail,
                        "role": urole,
                        "enabled": True,
                        "active": True,
                        "primary": False,
                        "mcp_readonly_enabled": True,
                        "active_sessions": 0,
                        "last_active_at": None,
                        "runtime_status": "stopped",
                        "data_bridge": {
                            "online": False,
                            "connected": False,
                            "platform": None,
                            "sources_count": 0,
                            "sources": [],
                        },
                        "storage_bytes": 0,
                        "quota_bytes": 524288000,
                        "allow_mcp_harness": True,
                        "allow_custom_models": True,
                        "expires_at": None,
                        "must_change_password": bool(body.get("must_change_password", False)),
                    }
                    self._dev_mcp_tokens[uid] = []
                    created_batch.append(
                        {
                            "id": uid,
                            "username": uname,
                            "email": uemail,
                            "role": urole,
                            "temporary_password": temp_pw,
                        }
                    )
                await self._send_json_error(
                    send,
                    200,
                    {"created": created_batch, "errors": errors_batch, "dev_preview": True},
                )
                return

            rest = path.removeprefix("/api/server/users/")
            parts = [p for p in rest.split("/") if p]
            if not parts:
                await self._send_json_error(
                    send, 404, {"error": {"code": "not_found", "message": "not_found"}}
                )
                return
            target_uid = parts[0]
            target_user = self._dev_users.get(target_uid)
            if target_user is None:
                await self._send_json_error(
                    send,
                    404,
                    {"error": {"code": "account_not_found", "message": "account_not_found"}},
                )
                return

            if len(parts) == 1 and method == "PATCH":
                body = await self._read_json_body(receive)
                if "enabled" not in body and "email" not in body:
                    await self._send_json_error(
                        send,
                        400,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return
                if "enabled" in body:
                    if not isinstance(body["enabled"], bool):
                        await self._send_json_error(
                            send,
                            400,
                            {"error": {"code": "invalid_enabled", "message": "invalid_enabled"}},
                        )
                        return
                    if not body["enabled"] and target_uid == "dev-admin":
                        await self._send_json_error(
                            send,
                            409,
                            {
                                "error": {
                                    "code": "primary_account_protected",
                                    "message": "primary_account_protected",
                                }
                            },
                        )
                        return
                    target_user["enabled"] = body["enabled"]
                    target_user["active"] = body["enabled"]
                    if not body["enabled"]:
                        target_user["runtime_status"] = "stopped"
                        target_user["active_sessions"] = 0
                if "email" in body:
                    raw_email = body["email"]
                    new_email = (
                        str(raw_email).strip().lower()
                        if isinstance(raw_email, str) and raw_email.strip()
                        else None
                    )
                    if new_email and any(
                        uid != target_uid and u.get("email") == new_email
                        for uid, u in self._dev_users.items()
                    ):
                        await self._send_json_error(
                            send,
                            409,
                            {"error": {"code": "email_exists", "message": "email_exists"}},
                        )
                        return
                    target_user["email"] = new_email
                await self._send_json_error(
                    send, 200, {"user": dict(target_user), "dev_preview": True}
                )
                return

            if len(parts) == 1 and method == "DELETE":
                if target_uid == dev_user["id"]:
                    await self._send_json_error(
                        send,
                        409,
                        {"error": {"code": "cannot_delete_self", "message": "cannot_delete_self"}},
                    )
                    return
                if target_uid == "dev-admin":
                    await self._send_json_error(
                        send,
                        409,
                        {
                            "error": {
                                "code": "cannot_delete_primary",
                                "message": "cannot_delete_primary",
                            }
                        },
                    )
                    return
                self._dev_users.pop(target_uid, None)
                self._dev_mcp_tokens.pop(target_uid, None)
                await self._send_json_error(
                    send, 200, {"deleted": True, "id": target_uid, "dev_preview": True}
                )
                return

            if len(parts) == 2 and parts[1] == "force-logout" and method == "POST":
                if target_uid == dev_user["id"]:
                    await self._send_json_error(
                        send,
                        409,
                        {
                            "error": {
                                "code": "cannot_force_logout_self",
                                "message": "cannot_force_logout_self",
                            }
                        },
                    )
                    return
                revoked_sessions = int(target_user.get("active_sessions", 0))
                target_user["active_sessions"] = 0
                await self._send_json_error(
                    send,
                    200,
                    {"ok": True, "revoked_sessions": revoked_sessions, "dev_preview": True},
                )
                return

            if len(parts) == 2 and parts[1] == "password" and method == "POST":
                body = await self._read_json_body(receive)
                if len(str(body.get("password") or "")) < 8:
                    await self._send_json_error(
                        send,
                        400,
                        {"error": {"code": "invalid_password", "message": "invalid_password"}},
                    )
                    return
                target_user["active_sessions"] = 0
                target_user["must_change_password"] = bool(body.get("must_change_password", False))
                await self._send_json_error(send, 200, {"ok": True, "dev_preview": True})
                return

            if len(parts) == 2 and parts[1] == "stop" and method == "POST":
                if target_uid == "dev-admin":
                    await self._send_json_error(
                        send,
                        409,
                        {
                            "error": {
                                "code": "primary_account_protected",
                                "message": "primary_account_protected",
                            }
                        },
                    )
                    return
                target_user["runtime_status"] = "stopped"
                await self._send_json_error(send, 200, {"ok": True, "dev_preview": True})
                return

            if len(parts) == 2 and parts[1] == "hibernate" and method == "POST":
                if target_uid == "dev-admin":
                    await self._send_json_error(
                        send,
                        409,
                        {
                            "error": {
                                "code": "primary_account_protected",
                                "message": "primary_account_protected",
                            }
                        },
                    )
                    return
                if int(target_user.get("active_requests", 0) or 0) > 0:
                    await self._send_json_error(
                        send,
                        409,
                        {"error": {"code": "runtime_busy", "message": "runtime_busy"}},
                    )
                    return
                target_user["runtime_status"] = "hibernated"
                await self._send_json_error(
                    send,
                    200,
                    {
                        "ok": True,
                        "user_id": target_uid,
                        "runtime_status": "hibernated",
                        "already_stopped": False,
                        "snapshot": {
                            "runtime_status": "hibernated",
                            "active_requests": 0,
                            "last_used_at": target_user.get("last_active_at"),
                            "idle_seconds": 0.0,
                        },
                        "dev_preview": True,
                    },
                )
                return

            if len(parts) == 2 and parts[1] == "governance" and method == "PATCH":
                body = await self._read_json_body(receive)
                allowed_keys = {
                    "quota_mb",
                    "allow_mcp_harness",
                    "allow_custom_models",
                    "expires_at",
                    "user_group",
                    "must_change_password",
                }
                if not body or not set(body.keys()).issubset(allowed_keys):
                    await self._send_json_error(
                        send,
                        400,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return
                if "quota_mb" in body:
                    q_mb = body["quota_mb"]
                    if type(q_mb) is not int or not 50 <= q_mb <= 51200:
                        await self._send_json_error(
                            send,
                            422,
                            {"error": {"code": "invalid_request", "message": "invalid_request"}},
                        )
                        return
                    target_user["quota_bytes"] = q_mb * 1024 * 1024
                if "allow_mcp_harness" in body:
                    if type(body["allow_mcp_harness"]) is not bool:
                        await self._send_json_error(
                            send,
                            422,
                            {"error": {"code": "invalid_request", "message": "invalid_request"}},
                        )
                        return
                    if target_uid == "dev-admin" and not body["allow_mcp_harness"]:
                        await self._send_json_error(
                            send,
                            400,
                            {
                                "error": {
                                    "code": "primary_account_protected",
                                    "message": "primary_account_protected",
                                }
                            },
                        )
                        return
                    target_user["allow_mcp_harness"] = body["allow_mcp_harness"]
                if "allow_custom_models" in body:
                    if type(body["allow_custom_models"]) is not bool:
                        await self._send_json_error(
                            send,
                            422,
                            {"error": {"code": "invalid_request", "message": "invalid_request"}},
                        )
                        return
                    target_user["allow_custom_models"] = body["allow_custom_models"]
                if "user_group" in body:
                    raw_g = body["user_group"]
                    target_user["user_group"] = (
                        str(raw_g).strip()[:32]
                        if isinstance(raw_g, str) and raw_g.strip()
                        else None
                    )
                if "must_change_password" in body and isinstance(body["must_change_password"], bool):
                    target_user["must_change_password"] = body["must_change_password"]
                if "expires_at" in body:
                    exp = body["expires_at"]
                    if exp is not None and (
                        type(exp) is bool
                        or not isinstance(exp, (int, float))
                        or not math.isfinite(float(exp))
                        or exp <= 0
                    ):
                        await self._send_json_error(
                            send,
                            422,
                            {"error": {"code": "invalid_request", "message": "invalid_request"}},
                        )
                        return
                    if target_uid == "dev-admin" and exp is not None:
                        await self._send_json_error(
                            send,
                            400,
                            {
                                "error": {
                                    "code": "primary_account_protected",
                                    "message": "primary_account_protected",
                                }
                            },
                        )
                        return
                    target_user["expires_at"] = float(exp) if exp is not None else None
                q_summary = self._dev_quota_summary(target_user)
                await self._send_json_error(
                    send,
                    200,
                    {
                        "ok": True,
                        "user_id": target_uid,
                        "quota_bytes": target_user["quota_bytes"],
                        "quota_mb": round(target_user["quota_bytes"] / (1024 * 1024)),
                        **q_summary,
                        "allow_mcp_harness": target_user.get("allow_mcp_harness", True),
                        "allow_custom_models": target_user.get("allow_custom_models", True),
                        "expires_at": target_user.get("expires_at"),
                        "dev_preview": True,
                    },
                )
                return

            if len(parts) == 2 and parts[1] == "mcp-tokens" and method == "GET":
                await self._send_json_error(
                    send,
                    200,
                    {"items": list(self._dev_mcp_tokens.get(target_uid, [])), "dev_preview": True},
                )
                return

            if len(parts) == 2 and parts[1] == "mcp-tokens" and method == "POST":
                body = await self._read_json_body(receive)
                label = str(body.get("label") or "").strip()[:64] or "dev-preview-device"
                raw_token, item = self._mint_dev_mcp_token(target_uid, label)
                await self._send_json_error(
                    send, 201, {"token": raw_token, "item": item, "dev_preview": True}
                )
                return

            if (
                len(parts) == 3
                and parts[1] == "mcp-tokens"
                and parts[2] == "revoke-all"
                and method == "POST"
            ):
                bucket = self._dev_mcp_tokens.get(target_uid, [])
                revoked_count = 0
                for tok in bucket:
                    if not tok.get("revoked"):
                        tok["revoked"] = True
                        revoked_count += 1
                    raw_tok = self._dev_mcp_raw_by_id.pop(str(tok.get("id") or ""), None)
                    if raw_tok:
                        self._dev_mcp_raw_tokens.pop(raw_tok, None)
                await self._send_json_error(
                    send, 200, {"ok": True, "revoked": revoked_count, "dev_preview": True}
                )
                return

            if len(parts) == 3 and parts[1] == "mcp-tokens" and method == "DELETE":
                tok_id = parts[2]
                bucket = self._dev_mcp_tokens.get(target_uid, [])
                for tok in bucket:
                    if tok.get("id") == tok_id:
                        tok["revoked"] = True
                raw_tok = self._dev_mcp_raw_by_id.pop(tok_id, None)
                if raw_tok:
                    self._dev_mcp_raw_tokens.pop(raw_tok, None)
                await self._send_json_error(send, 200, {"ok": True, "dev_preview": True})
                return

            await self._send_json_error(
                send, 404, {"error": {"code": "not_found", "message": "not_found"}}
            )
            return
        if path == "/api/server/security/overview" or path.startswith("/api/server/security/"):
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            if dev_user.get("role") != "admin":
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "administrator_required",
                            "message": "administrator_required",
                        }
                    },
                )
                return
            if method == "GET" and path == "/api/server/security/overview":
                await self._send_json_error(send, 200, self._build_dev_security_overview())
                return
            if method == "GET" and path == "/api/server/security/alerts":
                state = self._dev_admin_alerts.get_public_state()
                await self._send_json_error(
                    send, 200, {**state, "expiring_soon": [], "dev_preview": True}
                )
                return
            if method == "PUT" and path == "/api/server/security/alerts":
                body = await self._read_json_body(receive)
                try:
                    updated = self._dev_admin_alerts.update_config(
                        enabled=body.get("enabled"),
                        provider=body.get("provider"),
                        webhook_url=body.get("webhook_url"),
                        clear_webhook=bool(body.get("clear_webhook", False)),
                        cooldown_seconds=body.get("cooldown_seconds"),
                        events=body.get("events"),
                    )
                except ValueError as exc:
                    await self._send_json_error(
                        send, 422, {"error": {"code": str(exc), "message": str(exc)}}
                    )
                    return
                await self._send_json_error(
                    send, 200, {"ok": True, "config": updated, "dev_preview": True}
                )
                return
            if method == "POST" and path == "/api/server/security/alerts/test":
                res = self._dev_admin_alerts.send_test()
                if not res.get("sent"):
                    code = str(res.get("reason") or "alert_delivery_failed")
                    await self._send_json_error(
                        send,
                        400 if code == "webhook_not_configured" else 502,
                        {"error": {"code": code, "message": code}},
                    )
                    return
                await self._send_json_error(send, 200, {"ok": True, **res, "dev_preview": True})
                return
            if method == "POST" and path == "/api/server/security/unban-ip":
                body = await self._read_json_body(receive)
                raw_ip = body.get("ip")
                if not isinstance(raw_ip, str) or not raw_ip.strip() or set(body.keys()) != {"ip"}:
                    await self._send_json_error(
                        send,
                        422,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return
                target_ip = raw_ip.strip()
                before = len(self._dev_security["active_bans"])
                self._dev_security["active_bans"] = [
                    item
                    for item in self._dev_security["active_bans"]
                    if item.get("ip") != target_ip
                ]
                unbanned = len(self._dev_security["active_bans"]) < before
                if unbanned:
                    self._dev_security["events"].append(
                        {
                            "id": f"dev-evt-{secrets.token_hex(4)}",
                            "ts": round(time.time(), 3),
                            "kind": "ip_unbanned",
                            "ip": target_ip,
                            "username": None,
                            "path": "/api/server/security/unban-ip",
                            "reason": "admin_unban",
                            "detail": None,
                        }
                    )
                overview = self._build_dev_security_overview()
                await self._send_json_error(
                    send,
                    200,
                    {
                        "ok": True,
                        "unbanned": unbanned,
                        "ip": target_ip,
                        "summary": overview["summary"],
                        "dev_preview": True,
                    },
                )
                return
            if method == "POST" and path == "/api/server/security/unlock-account":
                body = await self._read_json_body(receive)
                raw_user = body.get("username")
                if (
                    not isinstance(raw_user, str)
                    or not raw_user.strip()
                    or set(body.keys()) != {"username"}
                ):
                    await self._send_json_error(
                        send,
                        422,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return
                target_username = raw_user.strip().lower()
                before = len(self._dev_security["locked_accounts"])
                self._dev_security["locked_accounts"] = [
                    item
                    for item in self._dev_security["locked_accounts"]
                    if str(item.get("username", "")).lower() != target_username
                ]
                unlocked = len(self._dev_security["locked_accounts"]) < before
                if unlocked:
                    self._dev_security["events"].append(
                        {
                            "id": f"dev-evt-{secrets.token_hex(4)}",
                            "ts": round(time.time(), 3),
                            "kind": "account_unlocked",
                            "ip": "admin",
                            "username": target_username,
                            "path": "/api/server/security/unlock-account",
                            "reason": "admin_unlock",
                            "detail": None,
                        }
                    )
                overview = self._build_dev_security_overview()
                await self._send_json_error(
                    send,
                    200,
                    {
                        "ok": True,
                        "unlocked": unlocked,
                        "shield_unlocked": unlocked,
                        "db_cleared": 0,
                        "username": target_username,
                        "summary": overview["summary"],
                        "dev_preview": True,
                    },
                )
                return
            await self._send_json_error(
                send, 404, {"error": {"code": "not_found", "message": "not_found"}}
            )
            return
        if path == "/api/server/team-watchlists" or path.startswith("/api/server/team-watchlists/"):
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            if method == "GET" and path == "/api/server/team-watchlists":
                items = self._dev_watchlists_store.list_watchlists(
                    user_group=dev_user.get("user_group"),
                    is_admin=dev_user.get("role") == "admin",
                )
                await self._send_json_error(send, 200, {"items": items, "dev_preview": True})
                return
            if dev_user.get("role") != "admin":
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "administrator_required",
                            "message": "仅管理员可管理团队池",
                        }
                    },
                )
                return
            if method == "POST" and path == "/api/server/team-watchlists":
                body = await self._read_json_body(receive)
                item = self._dev_watchlists_store.create_watchlist(
                    name=str(body.get("name") or ""),
                    description=str(body.get("description") or ""),
                    symbols=list(body.get("symbols") or []),
                    target_groups=list(body.get("target_groups") or []),
                    created_by=str(dev_user.get("username") or "admin"),
                )
                await self._send_json_error(
                    send, 201, {"ok": True, "item": item, "dev_preview": True}
                )
                return
            if method == "DELETE" and path.startswith("/api/server/team-watchlists/"):
                pool_id = path.removeprefix("/api/server/team-watchlists/").strip()
                self._dev_watchlists_store.delete_watchlist(pool_id)
                await self._send_json_error(send, 200, {"ok": True, "deleted": True, "id": pool_id})
                return
        if path == "/api/server/team-reports" or path.startswith("/api/server/team-reports/"):
            from urllib.parse import quote as _quote

            from app.research_web.shared_reports import SharedReportsError

            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            try:
                if method == "GET" and path == "/api/server/team-reports":
                    qs = parse_qs(
                        working_scope.get("query_string", b"").decode("latin-1"),
                        keep_blank_values=True,
                    )
                    q_val = (qs.get("q") or [""])[0]
                    sym_val = (qs.get("symbol") or [""])[0]
                    items = self._dev_reports_store.list_reports(
                        user_group=dev_user.get("user_group"),
                        is_admin=dev_user.get("role") == "admin",
                        query=q_val,
                        symbol=sym_val,
                    )
                    await self._send_json_error(send, 200, {"items": items, "dev_preview": True})
                    return
                if method == "GET" and path.startswith("/api/server/team-reports/"):
                    rep_id = path.removeprefix("/api/server/team-reports/").strip()
                    qs = parse_qs(
                        working_scope.get("query_string", b"").decode("latin-1"),
                        keep_blank_values=True,
                    )
                    raw_flag = (qs.get("raw") or ["0"])[0] == "1"
                    dl_flag = (qs.get("download") or ["0"])[0] == "1"
                    meta, payload = self._dev_reports_store.get_report(
                        rep_id,
                        user_group=dev_user.get("user_group"),
                        is_admin=dev_user.get("role") == "admin",
                    )
                    if raw_flag:
                        fname = str(meta.get("filename") or f"{rep_id}.md")
                        disp_type = "attachment" if dl_flag else "inline"
                        ascii_name = re.sub(r"[^\x20-\x7e]", "_", fname).replace('"', "'")
                        cd = f"{disp_type}; filename=\"{ascii_name}\"; filename*=UTF-8''{_quote(fname)}"
                        is_pdf = meta.get("kind") == "pdf"
                        headers = [
                            (
                                b"content-type",
                                b"application/pdf" if is_pdf else b"text/markdown; charset=utf-8",
                            ),
                            (b"content-disposition", cd.encode("ascii")),
                            (b"x-content-type-options", b"nosniff"),
                            (b"cache-control", b"no-store"),
                            (b"content-length", str(len(payload)).encode("ascii")),
                        ]
                        if is_pdf:
                            headers.extend(
                                [
                                    (b"x-frame-options", b"SAMEORIGIN"),
                                    (
                                        b"content-security-policy",
                                        b"default-src 'self'; object-src 'self'; frame-ancestors 'self'",
                                    ),
                                ]
                            )
                        await send({"type": "http.response.start", "status": 200, "headers": headers})
                        await send(
                            {"type": "http.response.body", "body": payload, "more_body": False}
                        )
                        return
                    if meta.get("kind") == "pdf":
                        await self._send_json_error(send, 200, dict(meta))
                    else:
                        await self._send_json_error(
                            send, 200, {**meta, "content": payload.decode("utf-8", errors="replace")}
                        )
                    return
                if method == "POST" and path == "/api/server/team-reports":
                    body = await self._read_json_body(receive)
                    rel_path = str(body.get("local_rel_path") or "").strip()
                    kind = str(body.get("kind") or "markdown")
                    filename = str(body.get("filename") or "")
                    content_text = body.get("content")
                    content_b64 = body.get("content_base64")
                    content_bytes: bytes | None = None
                    ext: str | None = None
                    if rel_path:
                        uid = str(dev_user["id"])
                        bridge_state = await self._dev_data_bridge.status(uid)
                        if bridge_state.get("connected") and bridge_state.get("reports_mounted"):
                            file_payload = await self._dev_data_bridge.call_reports_task(
                                uid, "reports.read", {"rel_path": rel_path}
                            )
                            kind = str(file_payload.get("kind") or "markdown")
                            filename = str(file_payload.get("name") or Path(rel_path).name)
                            ext = Path(filename).suffix.lower() or None
                            if kind == "pdf":
                                content_b64 = str(file_payload.get("content_base64") or "")
                                content_text = None
                            else:
                                content_text = str(file_payload.get("content") or "")
                                content_b64 = None
                        else:
                            norm = self._validate_dev_report_rel_path(rel_path, allow_empty=False)
                            entry = (
                                self._dev_local_reports_tree["files"].get(norm) if norm else None
                            )
                            if entry is None:
                                await self._send_json_error(
                                    send,
                                    404,
                                    {"error": {"code": "file_not_found", "message": "file_not_found"}},
                                )
                                return
                            kind = str(entry.get("kind") or "markdown")
                            filename = str(entry.get("name") or Path(rel_path).name)
                            ext = Path(filename).suffix.lower() or None
                            if kind == "pdf":
                                content_bytes = bytes(entry.get("_raw_bytes") or b"")
                                content_text = None
                                content_b64 = None
                            else:
                                content_text = str(entry.get("content") or "")
                                content_b64 = None
                    elif filename:
                        ext = Path(filename).suffix.lower() or None
                    item = self._dev_reports_store.publish_report(
                        title=str(body.get("title") or ""),
                        summary=str(body.get("summary") or ""),
                        symbols=list(body.get("symbols") or []),
                        kind=kind,
                        ext=ext,
                        filename=filename,
                        content_text=content_text if isinstance(content_text, str) else None,
                        content_base64=content_b64 if isinstance(content_b64, str) else None,
                        content_bytes=content_bytes,
                        target_groups=list(body.get("target_groups") or []),
                        author_id=str(dev_user["id"]),
                        author_username=str(dev_user.get("username") or "admin"),
                    )
                    await self._send_json_error(
                        send, 201, {"ok": True, "item": item, "dev_preview": True}
                    )
                    return
                if method == "DELETE" and path.startswith("/api/server/team-reports/"):
                    rep_id = path.removeprefix("/api/server/team-reports/").strip()
                    self._dev_reports_store.delete_report(
                        rep_id,
                        actor_id=str(dev_user["id"]),
                        is_admin=dev_user.get("role") == "admin",
                    )
                    await self._send_json_error(
                        send, 200, {"ok": True, "deleted": True, "id": rep_id}
                    )
                    return
            except SharedReportsError as exc:
                await self._send_json_error(
                    send, exc.status, {"error": {"code": exc.code, "message": exc.message}}
                )
                return
        if path == "/api/server/shared-templates" or path.startswith(
            "/api/server/shared-templates/"
        ):
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            if self._is_dev_user_expired(dev_user):
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "account_expired",
                            "message": "账号已过期，请联系管理员续期。",
                        },
                        "dev_preview": True,
                    },
                )
                return
            if method == "GET" and path == "/api/server/shared-templates":
                qs = parse_qs(
                    working_scope.get("query_string", b"").decode("latin-1"),
                    keep_blank_values=True,
                )
                kind_vals = qs.get("kind")
                kind_filter = kind_vals[0] if kind_vals else None
                if kind_filter is not None and kind_filter not in {"skill", "report_template"}:
                    await self._send_json_error(
                        send,
                        422,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return
                items = [
                    dict(item)
                    for item in self._dev_shared_templates
                    if kind_filter is None or item.get("kind") == kind_filter
                ]
                await self._send_json_error(send, 200, {"items": items, "dev_preview": True})
                return
            if dev_user.get("role") != "admin":
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "administrator_required",
                            "message": "administrator_required",
                        }
                    },
                )
                return
            if method == "POST" and path == "/api/server/shared-templates":
                body = await self._read_json_body(receive)
                allowed_keys = {"kind", "title", "summary", "category", "content"}
                if not body or not set(body.keys()).issubset(allowed_keys):
                    await self._send_json_error(
                        send,
                        422,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return
                kind = body.get("kind")
                title = body.get("title")
                content = body.get("content")
                summary = body.get("summary", "")
                category = body.get("category", "")
                if (
                    kind not in {"skill", "report_template"}
                    or not isinstance(title, str)
                    or not title.strip()
                    or len(title.strip()) > 120
                    or not isinstance(content, str)
                    or not content.strip()
                    or len(content) > 131072
                    or (
                        summary is not None
                        and (not isinstance(summary, str) or len(summary.strip()) > 400)
                    )
                    or (
                        category is not None
                        and (not isinstance(category, str) or len(category.strip()) > 64)
                    )
                ):
                    await self._send_json_error(
                        send,
                        422,
                        {"error": {"code": "invalid_request", "message": "invalid_request"}},
                    )
                    return
                item = {
                    "id": f"dev-tpl-{secrets.token_hex(4)}",
                    "kind": kind,
                    "title": title.strip(),
                    "summary": summary.strip() if isinstance(summary, str) else "",
                    "category": category.strip() if isinstance(category, str) else "",
                    "content": content,
                    "published_by": str(dev_user.get("username") or "admin"),
                    "updated_at": round(time.time(), 3),
                }
                self._dev_shared_templates.insert(0, item)
                await self._send_json_error(
                    send, 201, {"ok": True, "item": dict(item), "dev_preview": True}
                )
                return
            if method == "DELETE" and path.startswith("/api/server/shared-templates/"):
                tpl_id = path.removeprefix("/api/server/shared-templates/").strip()
                before = len(self._dev_shared_templates)
                self._dev_shared_templates = [
                    item for item in self._dev_shared_templates if item.get("id") != tpl_id
                ]
                if len(self._dev_shared_templates) == before:
                    await self._send_json_error(
                        send,
                        404,
                        {"error": {"code": "template_not_found", "message": "template_not_found"}},
                    )
                    return
                await self._send_json_error(
                    send,
                    200,
                    {"ok": True, "deleted": True, "id": tpl_id, "dev_preview": True},
                )
                return
            await self._send_json_error(
                send, 404, {"error": {"code": "not_found", "message": "not_found"}}
            )
            return
        if method == "GET" and path == "/api/server/local-reports":
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            if self._is_dev_user_expired(dev_user):
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "account_expired",
                            "message": "账号已过期，请联系管理员续期。",
                        },
                        "dev_preview": True,
                    },
                )
                return
            qs = parse_qs(
                working_scope.get("query_string", b"").decode("latin-1"),
                keep_blank_values=True,
            )
            raw_subpath = (qs.get("subpath") or [""])[0]
            uid = str(dev_user["id"])
            bridge_state = await self._dev_data_bridge.status(uid)
            if bridge_state.get("connected") and bridge_state.get("reports_mounted"):
                from app.research_web.multiuser.data_bridge import (
                    LOCAL_REPORTS_ERROR_STATUS,
                    DataBridgeError,
                )

                try:
                    listed = await self._dev_data_bridge.call_reports_task(
                        uid, "reports.list", {"subpath": raw_subpath}
                    )
                    await self._send_json_error(send, 200, listed)
                except DataBridgeError as exc:
                    await self._send_json_error(
                        send,
                        LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status),
                        {"error": {"code": exc.code, "message": exc.code}},
                    )
                return
            norm_sub = self._validate_dev_report_rel_path(raw_subpath, allow_empty=True)
            if norm_sub is None:
                await self._send_json_error(
                    send,
                    403,
                    {"error": {"code": "path_outside_mount", "message": "path_outside_mount"}},
                )
                return
            dirs = self._dev_local_reports_tree["dirs"]
            if norm_sub not in dirs:
                await self._send_json_error(
                    send,
                    404,
                    {"error": {"code": "file_not_found", "message": "file_not_found"}},
                )
                return
            await self._send_json_error(
                send,
                200,
                {
                    "mounted": True,
                    "root_name": self._dev_local_reports_tree["root_name"],
                    "subpath": norm_sub,
                    "entries": [dict(e) for e in dirs[norm_sub]],
                    "dev_preview": True,
                },
            )
            return
        if method == "GET" and path == "/api/server/local-reports/file":
            if logged_out:
                await self._send_json_error(
                    send, 401, {"error": {"code": "login_required", "message": "login_required"}}
                )
                return
            if self._is_dev_user_expired(dev_user):
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "account_expired",
                            "message": "账号已过期，请联系管理员续期。",
                        },
                        "dev_preview": True,
                    },
                )
                return
            qs = parse_qs(
                working_scope.get("query_string", b"").decode("latin-1"),
                keep_blank_values=True,
            )
            raw_path = (qs.get("path") or [""])[0]
            raw_flag = (qs.get("raw") or ["0"])[0] == "1"
            uid = str(dev_user["id"])
            bridge_state = await self._dev_data_bridge.status(uid)
            if bridge_state.get("connected") and bridge_state.get("reports_mounted"):
                from app.research_web.multiuser.data_bridge import (
                    LOCAL_REPORTS_ERROR_STATUS,
                    DataBridgeError,
                )

                try:
                    file_payload = await self._dev_data_bridge.call_reports_task(
                        uid, "reports.read", {"rel_path": raw_path}
                    )
                except DataBridgeError as exc:
                    await self._send_json_error(
                        send,
                        LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status),
                        {"error": {"code": exc.code, "message": exc.code}},
                    )
                    return
                if raw_flag and file_payload.get("kind") == "pdf":
                    pdf_bytes = base64.b64decode(str(file_payload.get("content_base64") or ""))
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 200,
                            "headers": [
                                (b"content-type", b"application/pdf"),
                                (b"content-disposition", b"inline"),
                                (b"x-content-type-options", b"nosniff"),
                                (b"x-frame-options", b"SAMEORIGIN"),
                                (
                                    b"content-security-policy",
                                    b"default-src 'self'; object-src 'self'; frame-ancestors 'self'",
                                ),
                                (b"cache-control", b"no-store"),
                                (b"content-length", str(len(pdf_bytes)).encode("ascii")),
                            ],
                        }
                    )
                    await send(
                        {"type": "http.response.body", "body": pdf_bytes, "more_body": False}
                    )
                    return
                if raw_flag and file_payload.get("kind") == "markdown":
                    md_bytes = str(file_payload.get("content") or "").encode("utf-8")
                    await send(
                        {
                            "type": "http.response.start",
                            "status": 200,
                            "headers": [
                                (b"content-type", b"text/markdown; charset=utf-8"),
                                (b"content-disposition", b"inline"),
                                (b"x-content-type-options", b"nosniff"),
                                (b"cache-control", b"no-store"),
                                (b"content-length", str(len(md_bytes)).encode("ascii")),
                            ],
                        }
                    )
                    await send({"type": "http.response.body", "body": md_bytes, "more_body": False})
                    return
                await self._send_json_error(send, 200, file_payload)
                return
            norm_path = self._validate_dev_report_rel_path(raw_path, allow_empty=False)
            if norm_path is None:
                await self._send_json_error(
                    send,
                    403,
                    {"error": {"code": "path_outside_mount", "message": "path_outside_mount"}},
                )
                return
            files = self._dev_local_reports_tree["files"]
            entry = files.get(norm_path)
            if entry is None:
                ext = Path(norm_path).suffix.lower()
                if ext and ext not in {".md", ".markdown", ".pdf", ".txt"}:
                    await self._send_json_error(
                        send,
                        400,
                        {
                            "error": {
                                "code": "unsupported_extension",
                                "message": "unsupported_extension",
                            }
                        },
                    )
                    return
                await self._send_json_error(
                    send,
                    404,
                    {"error": {"code": "file_not_found", "message": "file_not_found"}},
                )
                return
            if raw_flag and entry.get("kind") == "pdf":
                pdf_bytes = entry["_raw_bytes"]
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"application/pdf"),
                            (b"content-disposition", b"inline"),
                            (b"x-content-type-options", b"nosniff"),
                            (b"x-frame-options", b"SAMEORIGIN"),
                            (
                                b"content-security-policy",
                                b"default-src 'self'; object-src 'self'; frame-ancestors 'self'",
                            ),
                            (b"cache-control", b"no-store"),
                            (b"content-length", str(len(pdf_bytes)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": pdf_bytes, "more_body": False})
                return
            if raw_flag and entry.get("kind") == "markdown":
                md_bytes = str(entry.get("content") or "").encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"text/markdown; charset=utf-8"),
                            (b"content-disposition", b"inline"),
                            (b"x-content-type-options", b"nosniff"),
                            (b"cache-control", b"no-store"),
                            (b"content-length", str(len(md_bytes)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": md_bytes, "more_body": False})
                return
            out_entry = {k: v for k, v in entry.items() if not k.startswith("_")}
            out_entry["dev_preview"] = True
            await self._send_json_error(send, 200, out_entry)
            return
        if method == "GET" and path == "/api/server/discovery-tracking-status":
            await self._send_json_error(
                send,
                200,
                {
                    "status": "resident_owned",
                    "mode": "multiuser",
                    "paused": False,
                    "detail": "开发预览模拟主账号态（仅本地预览，不影响正式服务）",
                    "dev_preview": True,
                },
            )
            return
        if method == "POST" and path == "/api/server/login":
            chunks: list[bytes] = []
            while True:
                msg = await receive()
                chunks.append(msg.get("body", b""))
                if not msg.get("more_body", False):
                    break
            try:
                body = json.loads(b"".join(chunks).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                body = {}
            username = str(body.get("username") or "").strip()
            password = str(body.get("password") or "")
            if not username or not password:
                await self._send_json_error(
                    send,
                    400,
                    {"error": {"code": "invalid_credentials", "message": "请输入账号和密码"}},
                )
                return
            low = username.lower()
            matched_user = None
            for candidate in self._dev_users.values():
                if low in {
                    str(candidate.get("username", "")).lower(),
                    str(candidate.get("email", "")).lower(),
                }:
                    matched_user = dict(candidate)
                    break
            if matched_user is None:
                matched_user = {**self._dev_users["dev-user"], "username": username}
            if not matched_user.get("enabled", True):
                await self._send_json_error(
                    send,
                    401,
                    {"error": {"code": "invalid_credentials", "message": "invalid_credentials"}},
                )
                return
            if self._is_dev_user_expired(matched_user):
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "account_expired",
                            "message": "账号已过期，请联系管理员续期。",
                        },
                        "dev_preview": True,
                    },
                )
                return
            raw_return = str(body.get("return_to") or "").strip()
            safe_return = (
                raw_return
                if raw_return.startswith("/") and not raw_return.startswith("//")
                else "/"
            )
            log.info(
                "dev_preview_login",
                extra={"username": matched_user["username"], "user_id": matched_user["id"]},
            )
            await self._send_json_error(
                send,
                200,
                {
                    "ok": True,
                    "user": matched_user,
                    "return_to": safe_return,
                    "dev_preview": True,
                },
                extra_headers=[
                    (
                        b"set-cookie",
                        b"rwb_dev_logged_out=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict",
                    ),
                    (
                        b"set-cookie",
                        f"rwb_dev_user={matched_user['id']}; Path=/; HttpOnly; SameSite=Strict".encode(
                            "ascii"
                        ),
                    ),
                ],
            )
            return
        if method == "POST" and path == "/api/server/logout":
            log.info("dev_preview_logout")
            await self._send_json_error(
                send,
                200,
                {"ok": True, "dev_preview": True},
                extra_headers=[
                    (
                        b"set-cookie",
                        b"rwb_dev_logged_out=1; Path=/; HttpOnly; SameSite=Strict",
                    )
                ],
            )
            return
        if path == "/api/server/plugins/candidate/seek-alpha":
            rewritten = dict(working_scope)
            rewritten["path"] = "/api/research/plugins/candidates/seek-alpha"
            await self.app(rewritten, receive, send)
            return
        if path.startswith(("/api/server/plugins/shared", "/api/server/plugins/personal")):
            suffix = path.split("/api/server/plugins/", 1)[1]
            rest = suffix.split("/", 1)[1] if "/" in suffix else ""
            if rest == "pending-native-reviews":
                await self._send_json_error(send, 200, {"items": [], "dev_preview": True})
                return
            rewritten = dict(working_scope)
            rewritten["path"] = f"/api/research/plugins/{rest}" if rest else "/api/research/plugins"
            await self.app(rewritten, receive, send)
            return
        if method == "GET" and path == "/auth":
            if logged_out:
                auth_html_path = REPO_ROOT / "app" / "research_web" / "ui" / "server-accounts.html"
                auth_html = auth_html_path.read_text(encoding="utf-8")
                auth_html = auth_html.replace(
                    "请使用管理员为你创建的账号。会话和文件保存在服务器的个人空间。",
                    f"开发预览模式（:{self.web_port}）：管理员用 admin，普通测试用户用 test（或 test@example.com），任意密码即可登录切换角色。",
                    1,
                )
                auth_bytes = auth_html.encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"text/html; charset=utf-8"),
                            (b"cache-control", b"no-store"),
                            (b"content-length", str(len(auth_bytes)).encode("ascii")),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": auth_bytes, "more_body": False})
                return
            await send(
                {
                    "type": "http.response.start",
                    "status": 302,
                    "headers": [(b"location", b"/"), (b"content-length", b"0")],
                }
            )
            await send({"type": "http.response.body", "body": b"", "more_body": False})
            return

        if (
            not logged_out
            and bool(dev_user.get("must_change_password", False))
            and path.startswith("/api/research/")
        ):
            await self._send_json_error(
                send,
                403,
                {
                    "error": {
                        "code": "password_change_required",
                        "message": "首次登录请先修改初始密码后再继续使用。",
                    },
                    "dev_preview": True,
                },
            )
            return

        if (
            not logged_out
            and self._is_dev_user_expired(dev_user)
            and path.startswith("/api/research/")
        ):
            await self._send_json_error(
                send,
                403,
                {
                    "error": {
                        "code": "account_expired",
                        "message": "账号已过期，请联系管理员续期。",
                    },
                    "dev_preview": True,
                },
            )
            return

        if (
            not logged_out
            and not bool(dev_user.get("allow_custom_models", True))
            and (
                (path == "/api/research/runtime/model" and method == "PUT")
                or (
                    path.startswith("/api/research/model-profiles")
                    and method in {"POST", "PUT"}
                    and not path.endswith("/activate")
                )
            )
        ):
            from app.research_web.store import StoreError
            from app.research_web.tenant_policy import enforce_model_configuration

            body = await self._read_json_body(receive)
            try:
                enforce_model_configuration(body)
            except StoreError:
                await self._send_json_error(
                    send,
                    403,
                    {
                        "error": {
                            "code": "server_capability_disabled",
                            "message": "服务器模式不允许此操作",
                        },
                        "dev_preview": True,
                    },
                )
                return
            await self._send_json_error(
                send, 200, {"configured": True, "dev_preview_isolated": True}
            )
            return

        if not logged_out and not is_primary and path.startswith("/api/research/"):
            if path == "/api/research/model-profiles" and method == "POST":
                chunks = []
                while True:
                    msg = await receive()
                    chunks.append(msg.get("body", b""))
                    if not msg.get("more_body", False):
                        break
                try:
                    body = json.loads(b"".join(chunks).decode("utf-8")) if chunks else {}
                except (ValueError, UnicodeDecodeError):
                    body = {}
                import secrets as _secrets

                pid = f"devmp-{_secrets.token_hex(4)}"
                item = {
                    "id": pid,
                    "name": str(body.get("name") or body.get("model") or "自定义模型").strip()[:64],
                    "provider": str(body.get("provider") or "openai-compatible"),
                    "model": str(body.get("model") or ""),
                    "base_url": str(body.get("base_url") or ""),
                    "credential_mode": str(body.get("credential_mode") or "api_key"),
                    "credential_required": str(body.get("credential_mode") or "api_key") != "none",
                    "credential_configured": bool(body.get("api_key"))
                    or str(body.get("credential_mode") or "") == "none",
                    "active": len(self._dev_user_model_profiles) == 0,
                }
                self._dev_user_model_profiles.append(item)
                if item["active"]:
                    self._dev_user_active_profile_id = pid
                await self._send_json_error(
                    send, 200, {"configured": True, "id": pid, "dev_preview_isolated": True}
                )
                return
            if (
                path.startswith("/api/research/model-profiles/")
                and path.endswith("/activate")
                and method == "POST"
            ):
                pid = (
                    path.removeprefix("/api/research/model-profiles/")
                    .removesuffix("/activate")
                    .strip("/")
                )
                self._dev_user_active_profile_id = pid
                for prof in self._dev_user_model_profiles:
                    prof["active"] = prof.get("id") == pid
                await self._send_json_error(
                    send, 200, {"configured": True, "id": pid, "dev_preview_isolated": True}
                )
                return
            if path.startswith("/api/research/model-profiles/") and method == "DELETE":
                pid = path.removeprefix("/api/research/model-profiles/").strip()
                self._dev_user_model_profiles = [
                    p for p in self._dev_user_model_profiles if p.get("id") != pid
                ]
                if self._dev_user_active_profile_id == pid:
                    self._dev_user_active_profile_id = (
                        self._dev_user_model_profiles[0]["id"]
                        if self._dev_user_model_profiles
                        else None
                    )
                await self._send_json_error(send, 200, {"ok": True, "dev_preview_isolated": True})
                return
            isolated_response = self._isolated_dev_user_response(method, path)
            if isolated_response is not None:
                status_code, payload = isolated_response
                await self._send_json_error(send, status_code, payload)
                return

        if (method, path) not in STAGE2_BUFFERED_ROUTES:
            await self.app(working_scope, receive, send)
            return

        filtered_headers = [
            (key, value)
            for key, value in working_scope.get("headers", [])
            if key.lower() != b"accept-encoding"
        ]
        new_scope = {**working_scope, "headers": filtered_headers}
        extensions = working_scope.get("extensions")
        if isinstance(extensions, dict) and "http.response.pathsend" in extensions:
            new_scope["extensions"] = {
                key: value for key, value in extensions.items() if key != "http.response.pathsend"
            }

        start_message: dict[str, Any] | None = None
        body_chunks: list[bytes] = []
        response_sent = False

        async def _flush() -> None:
            nonlocal start_message, response_sent
            if start_message is None or response_sent:
                return
            status = int(start_message.get("status", 500))
            headers = list(start_message.get("headers", []))
            raw_body = b"".join(body_chunks)

            content_type = b""
            content_encoding = b""
            for key, value in headers:
                low_key = key.lower()
                if low_key == b"content-type":
                    content_type = value.lower()
                elif low_key == b"content-encoding":
                    content_encoding = value.lower()

            decompressed = False
            if b"gzip" in content_encoding and raw_body:
                with contextlib.suppress(OSError, EOFError):
                    raw_body = gzip.decompress(raw_body)
                    decompressed = True

            modified = False
            new_body = raw_body
            if status == 200:
                if (method, path) == ("GET", "/") and b"text/html" in content_type:
                    new_body = self._inject_html(raw_body)
                    modified = True
                elif (method, path) == (
                    "GET",
                    "/api/research/resident",
                ) and b"application/json" in content_type:
                    new_body = self._merge_resident_json(raw_body)
                    modified = True
                elif (method, path) == (
                    "GET",
                    "/api/research/runtime",
                ) and b"application/json" in content_type:
                    new_body, modified = self._rewrite_runtime_json(raw_body)
                elif (method, path) == (
                    "POST",
                    "/api/research/runtime/refresh",
                ) and b"application/json" in content_type:
                    new_body, modified = self._rewrite_runtime_refresh_json(raw_body)

            if modified or decompressed:
                updated_headers = [
                    (key, value)
                    for key, value in headers
                    if key.lower() not in {b"content-length", b"etag", b"content-encoding"}
                ]
                updated_headers.append((b"content-length", str(len(new_body)).encode("ascii")))
                start_message = {**start_message, "headers": updated_headers}

            await send(start_message)
            await send({"type": "http.response.body", "body": new_body, "more_body": False})
            response_sent = True

        async def send_wrapper(message: dict[str, Any]) -> None:
            nonlocal start_message, response_sent
            msg_type = message.get("type")
            if msg_type == "http.response.start":
                start_message = message
                return
            if msg_type == "http.response.body":
                body_chunks.append(message.get("body", b""))
                if not message.get("more_body", False):
                    await _flush()
                return
            if start_message is not None and not response_sent:
                await send(start_message)
                start_message = None
                response_sent = True
            await send(message)

        await self.app(new_scope, receive, send_wrapper)


def dev_app() -> DevPreviewMiddleware:
    """Uvicorn --factory entrypoint wrapping app.research_web.main:create_app."""
    os.environ.setdefault("RESEARCH_RUN_MODE", "web-prod")
    os.environ.pop("RESEARCH_CONFIG_FILE", None)

    web_port = int(os.environ.get("RWB_DEV_PREVIEW_WEB_PORT", str(DEFAULT_WEB_PORT)))
    runtime_port = int(os.environ.get("RWB_DEV_PREVIEW_RUNTIME_PORT", str(DEFAULT_RUNTIME_PORT)))
    dev_home = Path(os.environ.get("RWB_DEV_PREVIEW_HOME", str(DEFAULT_DEV_HOME))).expanduser()
    private_origin = validate_dev_private_origin(os.environ.get(DEV_PRIVATE_ORIGIN_ENV))

    if private_origin is not None:
        parsed = urlsplit(private_origin)
        os.environ["RESEARCH_WEB_PRIVATE_ORIGIN"] = f"https://{parsed.hostname}"
    else:
        os.environ.pop("RESEARCH_WEB_PRIVATE_ORIGIN", None)

    from app.research_web.main import create_app

    inner_app = create_app()
    return DevPreviewMiddleware(
        inner_app,
        web_port=web_port,
        runtime_port=runtime_port,
        dev_home=dev_home,
        private_origin=private_origin,
    )


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _pgid_alive(pgid: int) -> bool:
    if pgid <= 1:
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _pid_command(pid: int) -> str | None:
    if pid <= 0:
        return None
    try:
        completed = subprocess.run(
            ["/bin/ps", "-ww", "-p", str(pid), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if completed.returncode != 0:
            return None
        cmd = completed.stdout.strip()
        return cmd or None
    except (OSError, subprocess.SubprocessError):
        return None


def _pid_matches_marker(pid: int, marker: str | Iterable[str]) -> bool:
    if not _pid_alive(pid):
        return False
    cmd = _pid_command(pid)
    if not cmd:
        return False
    if isinstance(marker, str):
        return marker in cmd
    return any(item in cmd for item in marker)


def _terminate_process_group(
    pid: int,
    pgid: int,
    marker: str | Iterable[str],
    *,
    term_timeout: float = 5.0,
    kill_timeout: float = 2.0,
) -> bool:
    """Safely terminate an owned process group after verifying PID command identity."""
    if not _pid_matches_marker(pid, marker):
        return False
    if pgid <= 1 or pgid == os.getpgid(0):
        return False
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + term_timeout
    while time.monotonic() < deadline:
        if not _pgid_alive(pgid):
            return True
        time.sleep(0.1)
    if _pgid_alive(pgid):
        with contextlib.suppress(ProcessLookupError):
            os.killpg(pgid, signal.SIGKILL)
        kill_deadline = time.monotonic() + kill_timeout
        while time.monotonic() < kill_deadline:
            if not _pgid_alive(pgid):
                return True
            time.sleep(0.1)
    return not _pgid_alive(pgid)


def _read_state_file(state_file: Path) -> dict[str, Any] | None:
    if not state_file.exists():
        return None
    if state_file.is_symlink():
        raise DevPreviewError(
            "state_file_symlink_rejected", f"状态文件不可为符号链接: {state_file}"
        )
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DevPreviewError(
            "state_file_corrupt", f"无法解析状态文件 {state_file}: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise DevPreviewError("state_file_corrupt", f"状态文件格式无效: {state_file}")
    return data


def _recorded_processes_alive(state: dict[str, Any]) -> dict[str, bool]:
    processes = state.get("processes", {})
    result: dict[str, bool] = {}
    if not isinstance(processes, dict):
        return result
    for role, info in processes.items():
        if not isinstance(info, dict):
            continue
        pid = info.get("pid")
        markers: str | Iterable[str] | None = info.get("markers")
        if markers is None:
            raw_marker = info.get("marker")
            if isinstance(raw_marker, str) and raw_marker:
                markers = tuple(dict.fromkeys([raw_marker, *SUBPROCESS_MARKERS.get(role, ())]))
            else:
                markers = SUBPROCESS_MARKERS.get(role, ())
        result[role] = isinstance(pid, int) and bool(markers) and _pid_matches_marker(pid, markers)
    return result


def _http_get(
    port: int,
    path: str,
    *,
    host: str = "127.0.0.1",
    timeout: float = 2.0,
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        connection.request("GET", path, headers={"Host": f"{host}:{port}"})
        response = connection.getresponse()
        body = response.read(2 * 1024 * 1024)
        headers = {k.lower(): v for k, v in response.getheaders()}
        return response.status, headers, body
    finally:
        connection.close()


def _probe_web_endpoints(
    web_port: int,
    *,
    require_shell_dist: bool = True,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "index_ok": False,
        "resident_ok": False,
        "runtime_ok": False,
        "shell_ok": False,
        "ready": False,
    }
    try:
        status, _, body = _http_get(web_port, "/")
        text = body.decode("utf-8", errors="replace")
        report["index_status"] = status
        report["index_ok"] = (
            status == 200
            and "Research Workbench · Research" in text
            and f"[DEV :{web_port}]" in text
        )
    except (OSError, http.client.HTTPException) as exc:
        report["index_error"] = str(exc)

    try:
        status, _, body = _http_get(web_port, "/api/research/resident")
        report["resident_status"] = status
        if status == 200:
            resident = json.loads(body.decode("utf-8"))
            report["resident"] = resident
            report["resident_ok"] = (
                isinstance(resident, dict) and resident.get("dev_preview") is True
            )
    except (OSError, http.client.HTTPException, ValueError) as exc:
        report["resident_error"] = str(exc)

    try:
        status, _, body = _http_get(web_port, "/api/research/runtime")
        report["runtime_status"] = status
        if status == 200:
            runtime_doc = json.loads(body.decode("utf-8"))
            report["runtime"] = {
                "connected": runtime_doc.get("connected"),
                "health_check_passed": runtime_doc.get("health_check_passed"),
                "version": runtime_doc.get("version"),
                "owned_runtime": runtime_doc.get("owned_runtime"),
            }
            report["runtime_ok"] = (
                isinstance(runtime_doc, dict) and runtime_doc.get("connected") is True
            )
    except (OSError, http.client.HTTPException, ValueError) as exc:
        report["runtime_error"] = str(exc)

    try:
        status, _, _ = _http_get(web_port, "/static/shell-dist/shell.js")
        report["shell_status"] = status
        report["shell_ok"] = status == 200
    except (OSError, http.client.HTTPException) as exc:
        report["shell_error"] = str(exc)

    report["ready"] = (
        report["index_ok"]
        and report["resident_ok"]
        and report["runtime_ok"]
        and (report["shell_ok"] if require_shell_dist else True)
    )
    return report


def _wait_for_web_ready(
    *,
    web_proc: subprocess.Popen[Any],
    runtime_proc: subprocess.Popen[Any],
    web_port: int,
    require_shell_dist: bool,
    timeout: float = STARTUP_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last_probe: dict[str, Any] = {}
    while time.monotonic() < deadline:
        if runtime_proc.poll() is not None:
            raise DevPreviewError(
                "runtime_process_exited",
                f"DSH Runtime 在就绪前退出 (code={runtime_proc.returncode})",
            )
        if web_proc.poll() is not None:
            raise DevPreviewError(
                "web_process_exited",
                f"Web 服务在就绪前退出 (code={web_proc.returncode})",
            )
        last_probe = _probe_web_endpoints(web_port, require_shell_dist=require_shell_dist)
        if last_probe["ready"]:
            return last_probe
        time.sleep(0.35)

    raise DevPreviewError(
        "web_readiness_timeout",
        f"Web 服务未在 {timeout:.0f}s 内通过就绪探针",
        details={"probe": last_probe},
    )


def _tail_text(path: Path, lines: int = 40) -> str:
    if not path.is_file():
        return ""
    try:
        content = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    return "\n".join(content[-lines:])


def _spawn_logged_process(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    log_path: Path,
) -> subprocess.Popen[Any]:
    log_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stream = log_path.open("ab", buffering=0)
    try:
        return subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=stream,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    finally:
        stream.close()


def _rollback_spawned(spawned: list[tuple[str, subprocess.Popen[Any], tuple[str, ...]]]) -> None:
    for role, proc, marker in reversed(spawned):
        try:
            pgid = os.getpgid(proc.pid)
        except OSError:
            pgid = proc.pid
        terminated = _terminate_process_group(proc.pid, pgid, marker)
        if not terminated and proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.kill()
        log.warning("startup_rollback_terminated role=%s pid=%s", role, proc.pid)


def cmd_start(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    dev_home = validate_dev_home(args.home, create=True)
    paths = build_dev_paths(dev_home)
    _configure_cli_logging(paths.log_dir)
    validate_ports(args.web_port, args.runtime_port)
    private_origin = resolve_dev_private_origin(getattr(args, "private_origin", None))

    existing = _read_state_file(paths.state_file)
    if existing is not None:
        liveness = _recorded_processes_alive(existing)
        if any(liveness.values()):
            raise DevPreviewError(
                "dev_preview_already_running",
                "开发预览服务已在运行；请先执行 stop 或 restart",
                details={"liveness": liveness, "state_file": str(paths.state_file)},
            )
        old_web = int(existing.get("web_port", args.web_port))
        old_runtime = int(existing.get("runtime_port", args.runtime_port))
        for port in {args.web_port, args.runtime_port, old_web, old_runtime}:
            if is_port_in_use(port):
                raise DevPreviewError(
                    "port_in_use",
                    f"发现残留状态文件且端口 {port} 被未受管进程占用，已拒绝启动",
                )
        paths.state_file.unlink(missing_ok=True)
        log.info("cleaned_stale_state_file path=%s", paths.state_file)

    for port in (args.web_port, args.runtime_port):
        if is_port_in_use(port):
            raise DevPreviewError("port_in_use", f"端口 127.0.0.1:{port} 已被占用")

    target_python = resolve_dev_python(args.python)
    node_bin, node_version = resolve_node24()
    dsh_source = resolve_or_provision_dsh(
        paths,
        explicit_source=Path(args.dsh_source).expanduser() if args.dsh_source else None,
        provision_dsh=bool(args.provision_dsh),
        node_bin=node_bin,
    )
    pinned_commit = _pinned_dsh_commit()

    ui_build: dict[str, Any] | None = None
    if not args.no_build_ui:
        from app.research_web.shell_assets import shell_assets_root

        if shell_assets_root(REPO_ROOT / "app" / "research_web") is None:
            ui_build = build_shell_ui(paths, node_bin=node_bin)
        else:
            ui_build = {"ok": True, "reused": True}

    dev_env = build_dev_env(
        paths,
        web_port=args.web_port,
        runtime_port=args.runtime_port,
        dsh_source=dsh_source,
        private_origin=private_origin,
    )

    auth_path = paths.runtime_state_dir / "auth.json"
    _ensure_private_dir(paths.runtime_state_dir)
    if auth_path.is_symlink():
        raise DevPreviewError(
            "runtime_auth_symlink_rejected", f"auth.json 不可为符号链接: {auth_path}"
        )
    auth_path.unlink(missing_ok=True)

    spawned: list[tuple[str, subprocess.Popen[Any], tuple[str, ...]]] = []
    try:
        runtime_cmd = [
            str(target_python),
            "-m",
            "app.research_web.launch_runtime",
            "--source",
            str(dsh_source),
            "--data",
            str(paths.data_home),
            "--state",
            str(paths.runtime_state_dir),
            "--node",
            str(node_bin),
            "--port",
            str(args.runtime_port),
            "--datahub-url",
            f"http://127.0.0.1:{args.web_port}",
            "--research-tools",
        ]
        runtime_proc = _spawn_logged_process(
            runtime_cmd,
            cwd=REPO_ROOT,
            env=dev_env,
            log_path=paths.log_dir / "runtime.log",
        )
        spawned.append(("runtime", runtime_proc, SUBPROCESS_MARKERS["runtime"]))
        wait_and_exchange_runtime_auth(
            runtime_proc=runtime_proc,
            auth_path=auth_path,
            runtime_port=args.runtime_port,
            expected_cwd=paths.runtime_state_dir / "work",
            dsh_source=dsh_source,
            pinned_commit=pinned_commit,
        )

        web_cmd = [
            str(target_python),
            "-m",
            "uvicorn",
            "scripts.dev_preview:dev_app",
            "--factory",
            "--app-dir",
            str(REPO_ROOT),
            "--host",
            "127.0.0.1",
            "--port",
            str(args.web_port),
            "--no-proxy-headers",
            "--reload",
        ]
        for reload_dir in RELOAD_DIRS:
            web_cmd.extend(["--reload-dir", reload_dir])

        web_proc = _spawn_logged_process(
            web_cmd,
            cwd=REPO_ROOT,
            env=dev_env,
            log_path=paths.log_dir / "web.log",
        )
        spawned.append(("web", web_proc, SUBPROCESS_MARKERS["web"]))

        probe = _wait_for_web_ready(
            web_proc=web_proc,
            runtime_proc=runtime_proc,
            web_port=args.web_port,
            require_shell_dist=not args.no_build_ui,
        )

        watch_proc: subprocess.Popen[Any] | None = None
        if not args.no_watch:
            watch_cmd = [
                str(target_python),
                str(Path(__file__).resolve()),
                "_watch",
                "--home",
                str(paths.dev_home),
                "--python",
                str(target_python),
            ]
            watch_env = dict(dev_env)
            watch_env["RWB_DEV_PYTHON"] = str(target_python)
            watch_env["_RWB_DEV_PREVIEW_REEXECED"] = "1"
            watch_proc = _spawn_logged_process(
                watch_cmd,
                cwd=REPO_ROOT,
                env=watch_env,
                log_path=paths.log_dir / "watch.log",
            )
            spawned.append(("watch", watch_proc, SUBPROCESS_MARKERS["watch"]))

        processes_record: dict[str, Any] = {
            "runtime": {
                "pid": runtime_proc.pid,
                "pgid": os.getpgid(runtime_proc.pid),
                "marker": "apps/cli/lib/bin.js",
                "markers": list(SUBPROCESS_MARKERS["runtime"]),
            },
            "web": {
                "pid": web_proc.pid,
                "pgid": os.getpgid(web_proc.pid),
                "marker": "uvicorn",
                "markers": list(SUBPROCESS_MARKERS["web"]),
            },
        }
        if watch_proc is not None:
            processes_record["watch"] = {
                "pid": watch_proc.pid,
                "pgid": os.getpgid(watch_proc.pid),
                "marker": "dev_preview.py",
                "markers": list(SUBPROCESS_MARKERS["watch"]),
            }

        state_payload = {
            "schema_version": 1,
            "dev_home": str(paths.dev_home),
            "data_home": str(paths.data_home),
            "credential_home": str(paths.credential_home),
            "log_dir": str(paths.log_dir),
            "dsh_source": str(dsh_source),
            "node": str(node_bin),
            "node_version": node_version,
            "python": str(target_python),
            "web_port": args.web_port,
            "runtime_port": args.runtime_port,
            "private_origin": private_origin,
            "started_at": datetime.now(UTC).isoformat(),
            "processes": processes_record,
        }
        _atomic_write_json(paths.state_file, state_payload, mode=0o600)
    except Exception as exc:
        _rollback_spawned(spawned)
        paths.state_file.unlink(missing_ok=True)
        if isinstance(exc, DevPreviewError):
            exc.details.setdefault(
                "runtime_log_tail", _tail_text(paths.log_dir / "runtime.log", 25)
            )
            exc.details.setdefault("web_log_tail", _tail_text(paths.log_dir / "web.log", 25))
            raise
        raise DevPreviewError(
            "dev_preview_start_failed",
            f"开发预览启动失败: {exc}",
            details={
                "runtime_log_tail": _tail_text(paths.log_dir / "runtime.log", 25),
                "web_log_tail": _tail_text(paths.log_dir / "web.log", 25),
            },
        ) from exc

    result = {
        "status": "running",
        "url": f"http://127.0.0.1:{args.web_port}",
        "runtime_url": f"http://127.0.0.1:{args.runtime_port}",
        "dev_home": str(paths.dev_home),
        "state_file": str(paths.state_file),
        "processes": processes_record,
        "ui_build": ui_build,
        "probe": probe,
    }
    if private_origin is not None:
        result["private_url"] = private_origin

    if args.foreground:
        stop_requested = False

        def _fg_signal(_signum: int, _frame: Any) -> None:
            nonlocal stop_requested
            stop_requested = True

        signal.signal(signal.SIGTERM, _fg_signal)
        signal.signal(signal.SIGINT, _fg_signal)
        try:
            while not stop_requested:
                if runtime_proc.poll() is not None or web_proc.poll() is not None:
                    break
                time.sleep(0.5)
        finally:
            _rollback_spawned(spawned)
            paths.state_file.unlink(missing_ok=True)
        return (0 if stop_requested else 1), result

    return 0, result


def cmd_stop(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    dev_home = validate_dev_home(args.home, create=False)
    paths = build_dev_paths(dev_home)
    _configure_cli_logging(paths.log_dir if paths.log_dir.is_dir() else None)

    state = _read_state_file(paths.state_file)
    if state is None:
        return 0, {
            "status": "stopped",
            "already_stopped": True,
            "dev_home": str(paths.dev_home),
        }

    processes = state.get("processes", {})
    terminated: dict[str, bool] = {}
    for role in ("watch", "web", "runtime"):
        info = processes.get(role) if isinstance(processes, dict) else None
        if not isinstance(info, dict):
            continue
        pid = info.get("pid")
        pgid = info.get("pgid")
        markers: tuple[str, ...] | str = ()
        if isinstance(info.get("markers"), list):
            markers = tuple(str(item) for item in info["markers"] if item)
        elif isinstance(info.get("marker"), str) and info["marker"]:
            markers = tuple(dict.fromkeys([info["marker"], *SUBPROCESS_MARKERS.get(role, ())]))
        else:
            markers = SUBPROCESS_MARKERS.get(role, ())
        if isinstance(pid, int) and isinstance(pgid, int) and markers:
            terminated[role] = _terminate_process_group(pid, pgid, markers)

    ports_to_wait = [
        int(p)
        for p in (state.get("web_port"), state.get("runtime_port"))
        if isinstance(p, int) and 1 <= p <= 65535
    ]
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and any(is_port_in_use(p) for p in ports_to_wait):
        time.sleep(0.15)

    residual_ports = [p for p in ports_to_wait if is_port_in_use(p)]
    if residual_ports:
        raise DevPreviewError(
            "stop_residual_ports",
            f"停止后端口仍被占用: {residual_ports}",
            details={"terminated": terminated, "residual_ports": residual_ports},
        )
    paths.state_file.unlink(missing_ok=True)
    return 0, {
        "status": "stopped",
        "already_stopped": False,
        "dev_home": str(paths.dev_home),
        "terminated": terminated,
    }


def cmd_restart(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    validate_ports(args.web_port, args.runtime_port)
    resolve_dev_private_origin(getattr(args, "private_origin", None))
    cmd_stop(args)
    return cmd_start(args)


def cmd_status(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    dev_home = validate_dev_home(args.home, create=False)
    paths = build_dev_paths(dev_home)
    validate_ports(args.web_port, args.runtime_port)

    state = _read_state_file(paths.state_file)
    private_origin = resolve_dev_private_origin(
        getattr(args, "private_origin", None),
        state=state,
    )
    web_port = int(state.get("web_port", args.web_port)) if state else args.web_port
    runtime_port = int(state.get("runtime_port", args.runtime_port)) if state else args.runtime_port
    liveness = _recorded_processes_alive(state) if state else {}
    web_listening = is_port_in_use(web_port)
    runtime_listening = is_port_in_use(runtime_port)
    probe = (
        _probe_web_endpoints(web_port, require_shell_dist=True)
        if web_listening
        else {"ready": False}
    )

    running = bool(state) and any(liveness.values())
    healthy = (
        running
        and bool(liveness.get("runtime"))
        and bool(liveness.get("web"))
        and web_listening
        and runtime_listening
        and bool(probe.get("ready"))
    )
    payload: dict[str, Any] = {
        "status": "healthy" if healthy else ("degraded" if running else "stopped"),
        "healthy": healthy,
        "dev_home": str(paths.dev_home),
        "url": f"http://127.0.0.1:{web_port}",
        "runtime_url": f"http://127.0.0.1:{runtime_port}",
        "state_present": state is not None,
        "processes": liveness,
        "ports": {"web": web_listening, "runtime": runtime_listening},
        "probe": probe,
    }
    if private_origin is not None:
        payload["private_url"] = private_origin
    return (0 if healthy else 1), payload


def cmd_doctor(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    checks: dict[str, dict[str, Any]] = {}
    all_ok = True

    try:
        dev_home = validate_dev_home(args.home, create=False)
        paths = build_dev_paths(dev_home)
        checks["path_isolation"] = {"ok": True, "dev_home": str(dev_home)}
    except DevPreviewError as exc:
        all_ok = False
        checks["path_isolation"] = {"ok": False, "code": exc.code, "message": exc.message}
        return 1, {"healthy": False, "checks": checks}

    try:
        validate_ports(args.web_port, args.runtime_port)
        checks["port_isolation"] = {
            "ok": True,
            "web_port": args.web_port,
            "runtime_port": args.runtime_port,
        }
    except DevPreviewError as exc:
        all_ok = False
        checks["port_isolation"] = {"ok": False, "code": exc.code, "message": exc.message}

    validated_private_origin: str | None = None
    explicit_origin = getattr(args, "private_origin", None)
    if explicit_origin is not None or DEV_PRIVATE_ORIGIN_ENV in os.environ:
        raw_origin = (
            explicit_origin
            if explicit_origin is not None
            else os.environ.get(DEV_PRIVATE_ORIGIN_ENV)
        )
        try:
            validated_private_origin = validate_dev_private_origin(raw_origin)
            checks["private_origin"] = {"ok": True, "private_origin": validated_private_origin}
        except DevPreviewError as exc:
            all_ok = False
            checks["private_origin"] = {"ok": False, "code": exc.code, "message": exc.message}

    try:
        py = resolve_dev_python(args.python)
        checks["python_env"] = {"ok": True, "python": str(py)}
    except DevPreviewError as exc:
        all_ok = False
        checks["python_env"] = {"ok": False, "code": exc.code, "message": exc.message}

    try:
        node_bin, node_ver = resolve_node24()
        checks["node_toolchain"] = {"ok": True, "node": str(node_bin), "version": node_ver}
    except DevPreviewError as exc:
        all_ok = False
        checks["node_toolchain"] = {"ok": False, "code": exc.code, "message": exc.message}

    pinned_commit = _pinned_dsh_commit()
    expected_files = _pinned_dsh_closure_files()
    dev_dsh = paths.dev_home / "runtime" / "dsh" / pinned_commit
    prod_dsh = PROD_HOME / "runtime" / "dsh" / pinned_commit
    try:
        if dev_dsh.exists():
            info = _verify_dsh_tree(
                dev_dsh, pinned_commit=pinned_commit, expected_closure_files=expected_files
            )
            checks["dsh_source"] = {
                "ok": True,
                "location": "dev_home",
                "path": str(info["path"]),
                "commit": info["commit"],
            }
        elif prod_dsh.exists():
            info = _verify_dsh_tree(
                prod_dsh, pinned_commit=pinned_commit, expected_closure_files=expected_files
            )
            checks["dsh_source"] = {
                "ok": True,
                "location": "prod_cow_available",
                "path": str(info["path"]),
                "commit": info["commit"],
            }
        else:
            all_ok = False
            checks["dsh_source"] = {
                "ok": False,
                "code": "dsh_source_missing",
                "message": "需要 --dsh-source 或 --provision-dsh",
            }
    except DevPreviewError as exc:
        all_ok = False
        checks["dsh_source"] = {"ok": False, "code": exc.code, "message": exc.message}

    try:
        from app.research_web.shell_assets import shell_assets_diagnostic

        shell_diag = shell_assets_diagnostic(REPO_ROOT / "app" / "research_web")
        checks["shell_assets"] = {"ok": True, **shell_diag}
    except Exception as exc:  # noqa: BLE001
        all_ok = False
        checks["shell_assets"] = {"ok": False, "message": str(exc)}

    prod_resident: dict[str, Any] = {"reachable": False}
    try:
        status, _, body = _http_get(8088, "/api/research/resident", timeout=1.5)
        if status == 200:
            doc = json.loads(body.decode("utf-8"))
            prod_resident = {
                "reachable": True,
                "enabled": doc.get("enabled"),
                "revision": doc.get("revision"),
                "active": doc.get("active"),
            }
    except (OSError, http.client.HTTPException, ValueError):
        pass
    checks["production_resident"] = prod_resident

    state = _read_state_file(paths.state_file)
    checks["dev_service"] = {
        "state_present": state is not None,
        "processes": _recorded_processes_alive(state) if state else {},
    }
    payload: dict[str, Any] = {"healthy": all_ok, "checks": checks}
    if validated_private_origin is not None:
        payload["private_url"] = validated_private_origin
    return (0 if all_ok else 1), payload


def cmd_build_ui(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    dev_home = validate_dev_home(args.home, create=True)
    paths = build_dev_paths(dev_home)
    _configure_cli_logging(paths.log_dir)
    result = build_shell_ui(paths, no_install=args.no_install)
    return 0, result


def cmd_logs(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    dev_home = validate_dev_home(args.home, create=False)
    paths = build_dev_paths(dev_home)
    roles = ("web", "runtime", "watch", "supervisor") if args.role == "all" else (args.role,)
    output: dict[str, str] = {}
    for role in roles:
        log_path = paths.log_dir / f"{role}.log"
        output[role] = _tail_text(log_path, args.tail)
    return 0, {"dev_home": str(paths.dev_home), "logs": output}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Research Workbench isolated Dev Preview CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_home_flag(p: argparse.ArgumentParser) -> None:
        p.add_argument("--home", default=str(DEFAULT_DEV_HOME), help="Dev Preview RESEARCH_HOME")

    def add_port_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--web-port", type=int, default=DEFAULT_WEB_PORT)
        p.add_argument("--runtime-port", type=int, default=DEFAULT_RUNTIME_PORT)

    def add_private_origin_flag(p: argparse.ArgumentParser) -> None:
        p.add_argument(
            "--private-origin",
            default=None,
            help="Optional Tailscale HTTPS origin (e.g. https://mac-mini.tail947973.ts.net:18088)",
        )

    def add_json_flag(p: argparse.ArgumentParser) -> None:
        p.add_argument("--json", action="store_true", help="Emit JSON output")

    p_start = sub.add_parser("start", help="Start isolated Dev Preview stack")
    add_home_flag(p_start)
    add_port_flags(p_start)
    add_private_origin_flag(p_start)
    p_start.add_argument("--python", default=None, help="Explicit Python 3.12 interpreter")
    p_start.add_argument("--dsh-source", default=None, help="Explicit built DSH directory")
    p_start.add_argument("--provision-dsh", action="store_true")
    p_start.add_argument("--foreground", action="store_true")
    p_start.add_argument("--no-watch", action="store_true")
    p_start.add_argument("--no-build-ui", action="store_true")
    add_json_flag(p_start)

    p_stop = sub.add_parser("stop", help="Stop Dev Preview stack via owned PGIDs")
    add_home_flag(p_stop)
    add_json_flag(p_stop)

    p_restart = sub.add_parser("restart", help="Restart Dev Preview stack")
    add_home_flag(p_restart)
    add_port_flags(p_restart)
    add_private_origin_flag(p_restart)
    p_restart.add_argument("--python", default=None, help="Explicit Python 3.12 interpreter")
    p_restart.add_argument("--dsh-source", default=None, help="Explicit built DSH directory")
    p_restart.add_argument("--provision-dsh", action="store_true")
    p_restart.add_argument("--foreground", action="store_true")
    p_restart.add_argument("--no-watch", action="store_true")
    p_restart.add_argument("--no-build-ui", action="store_true")
    add_json_flag(p_restart)

    p_status = sub.add_parser("status", help="Inspect Dev Preview runtime & HTTP health")
    add_home_flag(p_status)
    add_port_flags(p_status)
    add_private_origin_flag(p_status)
    add_json_flag(p_status)

    p_doctor = sub.add_parser("doctor", help="Diagnose Dev Preview prerequisites & isolation")
    add_home_flag(p_doctor)
    add_port_flags(p_doctor)
    add_private_origin_flag(p_doctor)
    p_doctor.add_argument("--python", default=None, help="Explicit Python 3.12 interpreter")
    add_json_flag(p_doctor)

    p_build = sub.add_parser(
        "build-ui", help="Build shell-dist from ui_frontend via external cache"
    )
    p_build.add_argument("--no-install", action="store_true", help="Require cached dependencies")
    add_home_flag(p_build)
    add_json_flag(p_build)

    p_logs = sub.add_parser("logs", help="Show tail of Dev Preview logs")
    add_home_flag(p_logs)
    p_logs.add_argument(
        "--role",
        choices=("all", "web", "runtime", "watch", "supervisor"),
        default="all",
    )
    p_logs.add_argument("--tail", type=int, default=100)

    p_watch = sub.add_parser("_watch", help=argparse.SUPPRESS)
    add_home_flag(p_watch)
    p_watch.add_argument("--python", default=None, help="Explicit Python 3.12 interpreter")

    return parser


def _maybe_reexec_python(args: argparse.Namespace, raw_argv: list[str]) -> None:
    if args.command in {"stop", "status", "logs"}:
        return
    if os.environ.get("_RWB_DEV_PREVIEW_REEXECED") == "1":
        return
    explicit = getattr(args, "python", None)
    try:
        target = resolve_dev_python(explicit)
    except DevPreviewError:
        if args.command == "doctor":
            return
        raise
    current = Path(os.path.abspath(sys.executable))
    if current != Path(os.path.abspath(target)):
        env = os.environ.copy()
        env["_RWB_DEV_PREVIEW_REEXECED"] = "1"
        os.execve(str(target), [str(target), str(Path(__file__).absolute()), *raw_argv], env)


def _format_human(command: str, payload: dict[str, Any]) -> str:
    if command == "logs":
        sections = []
        for role, text in payload.get("logs", {}).items():
            sections.append(f"=== {role}.log ===\n{text or '(empty)'}")
        return "\n\n".join(sections)
    return json.dumps(payload, ensure_ascii=False, indent=2)


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = _build_parser()
    args = parser.parse_args(raw_argv)

    try:
        _maybe_reexec_python(args, raw_argv)
        if args.command == "_watch":
            dev_home = validate_dev_home(args.home, create=True)
            return run_frontend_watch(build_dev_paths(dev_home))

        dispatch = {
            "start": cmd_start,
            "stop": cmd_stop,
            "restart": cmd_restart,
            "status": cmd_status,
            "doctor": cmd_doctor,
            "build-ui": cmd_build_ui,
            "logs": cmd_logs,
        }
        code, payload = dispatch[args.command](args)
    except DevPreviewError as exc:
        err_payload = {
            "ok": False,
            "error": {"code": exc.code, "message": exc.message, **exc.details},
        }
        if getattr(args, "json", False):
            print(json.dumps(err_payload, ensure_ascii=False))
        else:
            print(f"[{exc.code}] {exc.message}", file=sys.stderr)
            if exc.details:
                print(json.dumps(exc.details, ensure_ascii=False, indent=2), file=sys.stderr)
        return 2

    if getattr(args, "json", False):
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(_format_human(args.command, payload))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
