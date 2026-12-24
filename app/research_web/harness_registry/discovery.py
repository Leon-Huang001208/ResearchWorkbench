"""Executable auto-discovery, URL validation, and live probing for External Harnesses."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx

from core.observability import get_logger

from .models import HarnessRegistryError

log = get_logger(__name__)

EXTRA_BIN_DIRS: tuple[Path, ...] = (
    Path.home() / ".local" / "bin",
    Path.home() / ".npm-global" / "bin",
    Path.home() / ".bun" / "bin",
    Path.home() / ".cargo" / "bin",
    Path("/opt/homebrew/bin"),
    Path("/usr/local/bin"),
    Path("/usr/bin"),
)


def search_path() -> str:
    """Return PATH augmented with standard user/Homebrew CLI installation directories."""
    existing_raw = os.environ.get("PATH", "")
    existing_parts = [part for part in existing_raw.split(os.pathsep) if part]
    seen = set(existing_parts)
    parts = list(existing_parts)
    for directory in EXTRA_BIN_DIRS:
        text = str(directory)
        if text not in seen:
            seen.add(text)
            parts.append(text)
    return os.pathsep.join(parts)


def resolve_executable(command: str) -> str | None:
    """Resolve an executable name or explicit path using the augmented search PATH."""
    cleaned = str(command or "").strip()
    if not cleaned:
        return None
    if os.path.sep in cleaned or (os.path.altsep and os.path.altsep in cleaned):
        candidate = Path(cleaned).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        return None
    return shutil.which(cleaned, path=search_path())


def validate_http_url(url: str, label: str = "地址") -> str:
    cleaned = str(url or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HarnessRegistryError(f"{label}必须是合法的 http/https 地址", "invalid_agent_url", 422)
    return cleaned


def validate_external_dsh_endpoint(url: str) -> tuple[str, Literal["http", "ws"]]:
    cleaned = str(url or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return cleaned, "http"
    if parsed.scheme in {"ws", "wss"} and parsed.netloc:
        return cleaned, "ws"
    raise HarnessRegistryError(
        "外部 DSH 端点必须是合法的 http/https/ws/wss 地址",
        "invalid_external_dsh_endpoint",
        422,
    )


def infer_external_dsh_transport(profile: dict[str, Any]) -> Literal["", "cli", "http", "ws"]:
    endpoint = str(
        profile.get("endpoint_url") or profile.get("base_url") or profile.get("url") or ""
    ).strip()
    command = str(profile.get("command") or "").strip()
    explicit = str(profile.get("transport") or "").strip().lower()
    if explicit in {"http", "ws"} and endpoint:
        return explicit  # type: ignore[return-value]
    if explicit == "cli" and command:
        return "cli"
    if endpoint:
        scheme = urlsplit(endpoint).scheme.lower()
        if scheme in {"ws", "wss"}:
            return "ws"
        if scheme in {"http", "https"}:
            return "http"
    if command:
        return "cli"
    return ""


def resolve_secret_token(profile: dict[str, Any], secrets: dict[str, str]) -> str:
    harness_id = str(profile.get("id") or "")
    kind = str(profile.get("kind") or "")
    if kind == "openai_compatible":
        if secrets.get(f"{harness_id}:api_key"):
            return secrets[f"{harness_id}:api_key"]
        env_name = str(profile.get("api_key_env") or "").strip()
        return os.environ.get(env_name, "") if env_name else ""
    if kind in {"webhook", "external_dsh"}:
        if secrets.get(f"{harness_id}:auth_token"):
            return secrets[f"{harness_id}:auth_token"]
        if secrets.get(f"{harness_id}:api_key"):
            return secrets[f"{harness_id}:api_key"]
        for env_field in ("auth_env", "api_key_env"):
            env_name = str(profile.get(env_field) or "").strip()
            if env_name and os.environ.get(env_name):
                return os.environ.get(env_name, "")
    return ""


def _probe_cli(harness_id: str, command: str, started: float) -> dict[str, Any]:
    resolved = resolve_executable(command)
    checked_at = time.time()
    if not resolved:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "not_installed",
            "available": False,
            "executable_path": "",
            "resolved_command": "",
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"本机未找到可执行命令：{command}",
            "checked_at": checked_at,
        }
    version_text = ""
    try:
        proc = subprocess.run(
            [resolved, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=6,
            shell=False,
            env={**os.environ, "PATH": search_path()},
        )
        raw_out = (proc.stdout or proc.stderr or "").strip().splitlines()
        version_text = raw_out[0][:140] if raw_out else "已检测到可执行文件"
    except (OSError, subprocess.SubprocessError) as exc:
        version_text = f"可执行文件存在（版本探测跳过：{type(exc).__name__}）"
    return {
        "harness_id": harness_id,
        "agent_id": harness_id,
        "status": "ready",
        "available": True,
        "executable_path": resolved,
        "resolved_command": resolved,
        "version": version_text,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "message": f"连通正常：{resolved}",
        "checked_at": time.time(),
    }


def _probe_http(
    harness_id: str,
    target: str,
    headers: dict[str, str],
    started: float,
) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=6.0, trust_env=False) as client:
            resp = client.get(target, headers=headers)
        ok = resp.status_code < 500
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "ready" if ok else "error",
            "available": ok,
            "executable_path": "",
            "resolved_command": target,
            "version": f"HTTP {resp.status_code}",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": (
                f"端点已响应 HTTP {resp.status_code}" if ok else f"端点异常 HTTP {resp.status_code}"
            ),
            "checked_at": time.time(),
        }
    except httpx.HTTPError as exc:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "error",
            "available": False,
            "executable_path": "",
            "resolved_command": target,
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"无法连接端点：{type(exc).__name__}",
            "checked_at": time.time(),
        }


def _probe_ws(harness_id: str, target: str, started: float) -> dict[str, Any]:
    parsed = urlsplit(target)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    if not host:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "unconfigured",
            "available": False,
            "executable_path": "",
            "resolved_command": target,
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": "WebSocket 地址缺少主机名",
            "checked_at": time.time(),
        }
    try:
        with socket.create_connection((host, port), timeout=5.0):
            pass
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "ready",
            "available": True,
            "executable_path": "",
            "resolved_command": target,
            "version": f"{parsed.scheme.upper()} TCP OK",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"WebSocket 端口可达：{host}:{port}",
            "checked_at": time.time(),
        }
    except OSError as exc:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "error",
            "available": False,
            "executable_path": "",
            "resolved_command": target,
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"无法连接 WebSocket 端点：{type(exc).__name__}",
            "checked_at": time.time(),
        }


def probe_profile(profile: dict[str, Any], secrets: dict[str, str]) -> dict[str, Any]:
    """Run a live executable or endpoint health probe for any registered harness/agent."""
    started = time.perf_counter()
    harness_id = str(profile["id"])
    kind = str(profile["kind"])

    if kind == "local_cli":
        return _probe_cli(harness_id, str(profile.get("command") or ""), started)

    if kind == "external_dsh":
        transport = infer_external_dsh_transport(profile)
        endpoint = str(
            profile.get("endpoint_url") or profile.get("base_url") or profile.get("url") or ""
        ).strip()
        command = str(profile.get("command") or "").strip()
        if transport == "http" and endpoint:
            headers = dict(profile.get("headers") or {})
            token = resolve_secret_token(profile, secrets)
            if token and "Authorization" not in headers:
                headers["Authorization"] = f"Bearer {token}"
            return _probe_http(harness_id, endpoint, headers, started)
        if transport == "ws" and endpoint:
            return _probe_ws(harness_id, endpoint, started)
        if transport == "cli" and command:
            return _probe_cli(harness_id, command, started)
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "unconfigured",
            "available": False,
            "executable_path": "",
            "resolved_command": "",
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": "请先配置外部 DSH 的 CLI 命令或 HTTP/WS 服务地址",
            "checked_at": time.time(),
        }

    if kind == "desktop_app":
        raw_app = str(profile.get("app_path") or "").strip()
        expanded = Path(raw_app).expanduser() if raw_app else None
        exists = bool(expanded and expanded.exists())
        mcp_cfg = str(profile.get("mcp_config_path") or "").strip()
        mcp_exists = bool(mcp_cfg and Path(mcp_cfg).expanduser().exists())
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "ready" if exists else "not_installed",
            "available": exists,
            "executable_path": str(expanded) if exists and expanded else "",
            "resolved_command": str(expanded) if exists and expanded else "",
            "version": "已检测到 MCP 配置" if mcp_exists else "桌面应用模式",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": (
                f"已安装：{expanded}"
                if exists and expanded
                else f"本机未找到桌面应用：{raw_app or '未设置'}"
            ),
            "checked_at": time.time(),
        }

    if kind in {"webhook", "openai_compatible"}:
        target = (
            str(profile.get("url") or "")
            if kind == "webhook"
            else f"{str(profile.get('base_url') or '').rstrip('/')}/models"
        )
        if not target or target == "/models":
            return {
                "harness_id": harness_id,
                "agent_id": harness_id,
                "status": "unconfigured",
                "available": False,
                "executable_path": "",
                "resolved_command": "",
                "version": "",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "message": "端点地址尚未配置",
                "checked_at": time.time(),
            }
        headers = dict(profile.get("headers") or {})
        token = resolve_secret_token(profile, secrets)
        if token and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {token}"
        return _probe_http(harness_id, target, headers, started)

    return {
        "harness_id": harness_id,
        "agent_id": harness_id,
        "status": "ready",
        "available": True,
        "executable_path": "",
        "resolved_command": "mcp",
        "version": "MCP",
        "latency_ms": 0,
        "message": "MCP 通道就绪",
        "checked_at": time.time(),
    }
