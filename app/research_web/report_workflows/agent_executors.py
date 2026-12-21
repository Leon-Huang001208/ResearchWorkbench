"""Open pluggable external agent registry and real execution engine for Reports.

Supports zero-lock-in switching across any external agent:
- local_cli: auto-discovered CLIs (claude, codex, opencode, openclaw, agy, hermes-agent) + unlimited custom commands
- desktop_app: installed desktop AI apps (WorkBuddy, Claude Desktop, or any custom macOS .app) via app launch + MCP / prompt handoff
- webhook: any HTTP/HTTPS agent endpoint
- openai_compatible: any OpenAI-compatible chat/completions API (cloud or local Ollama/vLLM)
- mcp: personal Harness MCP connections
"""

from __future__ import annotations

import copy
import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import editor as report_editor
from . import smart_update as _smart_update
from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

_STORE_LOCK = threading.RLock()
_ACTIVE_PROCS_LOCK = threading.Lock()
_ACTIVE_PROCS: dict[str, subprocess.Popen[str]] = {}
_JOBS_MEM: dict[str, dict[str, Any]] = {}

_EXTRA_BIN_DIRS = (
    Path.home() / ".local" / "bin",
    Path.home() / ".npm-global" / "bin",
    Path("/opt/homebrew/bin"),
    Path("/usr/local/bin"),
    Path("/usr/bin"),
)

_NUMBER_RE = re.compile(
    r"(?:[+＋﹢−－﹣-][ \t\u00a0\u3000]*)?\d+(?:[,，]\d{3})*(?:[.．]\d+)?[%％]?"
)


def _search_path() -> str:
    parts = [os.environ.get("PATH", "")]
    for directory in _EXTRA_BIN_DIRS:
        text = str(directory)
        if text not in parts[0]:
            parts.append(text)
    return os.pathsep.join(part for part in parts if part)


def resolve_executable(command: str) -> str | None:
    cleaned = str(command or "").strip()
    if not cleaned:
        return None
    if os.path.sep in cleaned or (os.path.altsep and os.path.altsep in cleaned):
        candidate = Path(cleaned).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        return None
    found = shutil.which(cleaned, path=_search_path())
    return found


BUILTIN_CLI_AGENTS: list[dict[str, Any]] = [
    {
        "id": "builtin-claude",
        "name": "Claude Code",
        "kind": "local_cli",
        "builtin": True,
        "description": "本机 Claude Code CLI 非交互模式（claude -p）",
        "command": "claude",
        "args": ["-p", "{prompt}"],
        "input_mode": "arg",
        "model": "",
        "model_flag": "--model",
        "timeout_seconds": 150,
    },
    {
        "id": "builtin-codex",
        "name": "Codex CLI",
        "kind": "local_cli",
        "builtin": True,
        "description": "本机 Codex CLI 非交互模式（codex exec -）",
        "command": "codex",
        "args": ["exec", "-"],
        "input_mode": "stdin",
        "model": "",
        "model_flag": "-m",
        "timeout_seconds": 150,
    },
    {
        "id": "builtin-opencode",
        "name": "OpenCode",
        "kind": "local_cli",
        "builtin": True,
        "description": "本机 OpenCode CLI（opencode run）",
        "command": "opencode",
        "args": ["run", "{prompt}"],
        "input_mode": "arg",
        "model": "",
        "model_flag": "-m",
        "timeout_seconds": 150,
    },
    {
        "id": "builtin-openclaw",
        "name": "OpenClaw",
        "kind": "local_cli",
        "builtin": True,
        "description": "本机 OpenClaw Agent（openclaw agent --local -m）",
        "command": "openclaw",
        "args": ["agent", "--local", "-m", "{prompt}"],
        "input_mode": "arg",
        "model": "",
        "model_flag": "",
        "timeout_seconds": 150,
    },
    {
        "id": "builtin-agy",
        "name": "Antigravity (agy)",
        "kind": "local_cli",
        "builtin": True,
        "description": "本机 Antigravity CLI（agy -p --output-format text）",
        "command": "agy",
        "args": ["-p", "{prompt}", "--output-format", "text"],
        "input_mode": "arg",
        "model": "",
        "model_flag": "--model",
        "timeout_seconds": 150,
    },
    {
        "id": "builtin-hermes",
        "name": "Hermes Agent",
        "kind": "local_cli",
        "builtin": True,
        "description": "本机 Hermes Agent CLI（hermes-agent -q）",
        "command": "hermes-agent",
        "args": ["-q", "{prompt}"],
        "input_mode": "arg",
        "model": "",
        "model_flag": "--model",
        "timeout_seconds": 150,
    },
    {
        "id": "builtin-workbuddy",
        "name": "WorkBuddy",
        "kind": "desktop_app",
        "builtin": True,
        "description": "腾讯 WorkBuddy 桌面端（一键唤起应用并附带任务提示词 / MCP 接入）",
        "app_path": "/Applications/WorkBuddy.app",
        "url_scheme": "workbuddy://",
        "mcp_config_path": "~/.workbuddy/mcp.json",
        "timeout_seconds": 120,
    },
    {
        "id": "builtin-claude-desktop",
        "name": "Claude Desktop",
        "kind": "desktop_app",
        "builtin": True,
        "description": "Claude 桌面端（一键唤起应用并附带任务提示词 / MCP 接入）",
        "app_path": "/Applications/Claude.app",
        "url_scheme": "",
        "mcp_config_path": "~/Library/Application Support/Claude/claude_desktop_config.json",
        "timeout_seconds": 120,
    },
    {
        "id": "builtin-ollama",
        "name": "Ollama 本地模型",
        "kind": "openai_compatible",
        "builtin": True,
        "description": "本机 Ollama OpenAI 兼容服务（需填写已拉取的模型名）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "",
        "timeout_seconds": 180,
    },
]


class SaveAgentProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(default="", max_length=80)
    name: str = Field(..., min_length=1, max_length=120)
    kind: Literal["local_cli", "desktop_app", "webhook", "openai_compatible", "mcp"]
    description: str = Field(default="", max_length=400)
    command: str = Field(default="", max_length=260)
    args: list[str] = Field(default_factory=list, max_length=40)
    input_mode: Literal["arg", "stdin"] = "arg"
    app_path: str = Field(default="", max_length=400)
    url_scheme: str = Field(default="", max_length=120)
    mcp_config_path: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=120)
    model_flag: str = Field(default="--model", max_length=40)
    working_dir: str = Field(default="", max_length=400)
    url: str = Field(default="", max_length=500)
    base_url: str = Field(default="", max_length=500)
    api_key_env: str = Field(default="", max_length=80)
    api_key: str | None = Field(default=None, max_length=400)
    auth_env: str = Field(default="", max_length=80)
    auth_token: str | None = Field(default=None, max_length=400)
    system_prompt: str = Field(default="", max_length=4000)
    headers: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=120, ge=10, le=600)
    enabled: bool = True
    set_default: bool = False


class SetDefaultAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str = Field(..., min_length=1, max_length=120)
    workflow_id: str = Field(default="", max_length=80)


class ExecuteAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str = Field(..., min_length=1, max_length=120)
    filename: str = Field(..., min_length=1, max_length=160)
    revision: str = Field(default="", max_length=64)
    task_kind: Literal["rewrite_object", "section_review", "custom_prompt"] = "rewrite_object"
    object_id: str = Field(default="", max_length=512)
    section_group: str = Field(default="", max_length=200)
    instruction: str = Field(..., min_length=1, max_length=4000)
    preserve_numbers: bool = False
    model_override: str = Field(default="", max_length=120)
    wait_seconds: float = Field(default=0.0, ge=0.0, le=30.0)


class ApplyAgentJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(default="", max_length=64)
    override_text: str | None = Field(default=None, max_length=50000)
    preserve_numbers: bool = False


def _root_dir(request: Request) -> Path:
    manager = request.app.state.research.report_workflows
    return Path(manager.catalog.root).parent / "report-agents"


def _registry_path(root: Path) -> Path:
    return root / "registry.json"


def _secrets_path(root: Path) -> Path:
    return root / ".secrets.json"


def _jobs_path(root: Path) -> Path:
    return root / "jobs.json"


def _atomic_write_json(path: Path, payload: Any, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            with suppress(OSError):
                os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            with suppress(OSError):
                os.unlink(tmp)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(default)


def _load_registry(root: Path) -> dict[str, Any]:
    data = _read_json(
        _registry_path(root),
        {"custom_agents": [], "overrides": {}, "default_agent_id": "", "workflow_defaults": {}},
    )
    if not isinstance(data, dict):
        data = {}
    data.setdefault("custom_agents", [])
    data.setdefault("overrides", {})
    data.setdefault("default_agent_id", "")
    data.setdefault("workflow_defaults", {})
    return data


def _load_secrets(root: Path) -> dict[str, str]:
    raw = _read_json(_secrets_path(root), {})
    return raw if isinstance(raw, dict) else {}


def _save_secret(root: Path, key: str, value: str | None) -> None:
    secrets = _load_secrets(root)
    if value:
        secrets[key] = value
    elif value == "":
        secrets.pop(key, None)
    _atomic_write_json(_secrets_path(root), secrets, mode=0o600)


def _load_jobs(root: Path) -> list[dict[str, Any]]:
    raw = _read_json(_jobs_path(root), [])
    return raw if isinstance(raw, list) else []


def _save_job(root: Path, job: dict[str, Any]) -> None:
    with _STORE_LOCK:
        _JOBS_MEM[job["job_id"]] = copy.deepcopy(job)
        jobs = _load_jobs(root)
        jobs = [item for item in jobs if item.get("job_id") != job["job_id"]]
        jobs.insert(0, copy.deepcopy(job))
        _atomic_write_json(_jobs_path(root), jobs[:80])


def _get_job(root: Path, job_id: str) -> dict[str, Any]:
    with _STORE_LOCK:
        if job_id in _JOBS_MEM:
            return copy.deepcopy(_JOBS_MEM[job_id])
        for item in _load_jobs(root):
            if item.get("job_id") == job_id:
                _JOBS_MEM[job_id] = copy.deepcopy(item)
                return copy.deepcopy(item)
    raise WorkflowError("未找到该外部 Agent 执行任务", "agent_job_not_found", 404)


def _validate_url(url: str, label: str) -> str:
    cleaned = str(url or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WorkflowError(f"{label}必须是合法的 http/https 地址", "invalid_agent_url", 422)
    return cleaned


def _public_profile(profile: dict[str, Any], secrets: dict[str, str]) -> dict[str, Any]:
    item = copy.deepcopy(profile)
    agent_id = item["id"]
    kind = item["kind"]
    if kind == "local_cli":
        resolved = resolve_executable(item.get("command", ""))
        item["resolved_command"] = resolved or ""
        item["available"] = bool(resolved) and item.get("enabled", True)
        item["status"] = "ready" if item["available"] else "missing_binary"
        item["status_label"] = (
            f"已就绪 · {resolved}" if resolved else f"未检测到命令：{item.get('command', '')}"
        )
    elif kind == "desktop_app":
        raw_app = str(item.get("app_path") or "").strip()
        expanded = Path(raw_app).expanduser() if raw_app else None
        exists = bool(expanded and expanded.exists())
        item["resolved_command"] = str(expanded) if exists and expanded else ""
        item["available"] = exists and item.get("enabled", True)
        item["status"] = "ready" if item["available"] else "missing_binary"
        item["status_label"] = (
            f"桌面端已安装 · {expanded}"
            if exists and expanded
            else f"未检测到应用：{raw_app or '未设置路径'}"
        )
    elif kind == "webhook":
        has_url = bool(item.get("url"))
        has_secret = bool(secrets.get(f"{agent_id}:auth_token")) or bool(
            item.get("auth_env") and os.environ.get(item["auth_env"])
        )
        item["has_secret"] = has_secret
        item["available"] = has_url and item.get("enabled", True)
        item["status"] = "ready" if item["available"] else "needs_config"
        item["status_label"] = f"Webhook · {urlsplit(item.get('url', '')).netloc or '待配置'}"
    elif kind == "openai_compatible":
        has_cfg = bool(item.get("base_url")) and bool(item.get("model"))
        has_key = bool(secrets.get(f"{agent_id}:api_key")) or bool(
            item.get("api_key_env") and os.environ.get(item["api_key_env"])
        )
        item["has_secret"] = has_key
        item["available"] = has_cfg and item.get("enabled", True)
        item["status"] = "ready" if item["available"] else "needs_config"
        item["status_label"] = (
            f"{item.get('model') or '未设模型'} · {urlsplit(item.get('base_url', '')).netloc or '待配置'}"
        )
    else:
        item["available"] = bool(item.get("enabled", True))
        item["status"] = "ready"
        item["status_label"] = "MCP 连接"
    item.pop("api_key", None)
    item.pop("auth_token", None)
    return item


def _all_profiles(root: Path) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
    reg = _load_registry(root)
    secrets = _load_secrets(root)
    overrides = reg.get("overrides") or {}
    merged: list[dict[str, Any]] = []
    for base in BUILTIN_CLI_AGENTS:
        entry = copy.deepcopy(base)
        override = overrides.get(entry["id"])
        if isinstance(override, dict):
            for key in (
                "name",
                "description",
                "command",
                "args",
                "input_mode",
                "app_path",
                "url_scheme",
                "mcp_config_path",
                "base_url",
                "url",
                "api_key_env",
                "auth_env",
                "system_prompt",
                "model",
                "model_flag",
                "working_dir",
                "timeout_seconds",
                "enabled",
            ):
                if key in override:
                    entry[key] = override[key]
        entry.setdefault("enabled", True)
        merged.append(_public_profile(entry, secrets))
    for custom in reg.get("custom_agents") or []:
        if not isinstance(custom, dict) or not custom.get("id"):
            continue
        entry = copy.deepcopy(custom)
        entry["builtin"] = False
        entry.setdefault("enabled", True)
        merged.append(_public_profile(entry, secrets))
    return merged, reg, secrets


def list_agents(request: Request, workflow_id: str = "") -> dict[str, Any]:
    root = _root_dir(request)
    with _STORE_LOCK:
        items, reg, _ = _all_profiles(root)
        default_id = str(reg.get("default_agent_id") or "")
        wf_default = (
            str((reg.get("workflow_defaults") or {}).get(workflow_id) or "") if workflow_id else ""
        )
        effective_default = wf_default or default_id
        if not effective_default or not any(it["id"] == effective_default for it in items):
            first_ready = next((it["id"] for it in items if it.get("available")), "")
            effective_default = first_ready or (items[0]["id"] if items else "")
        return {
            "items": items,
            "default_agent_id": default_id or effective_default,
            "workflow_default_agent_id": wf_default,
            "effective_default_agent_id": effective_default,
            "ready_count": sum(1 for it in items if it.get("available")),
        }


def save_agent(body: SaveAgentProfileRequest, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    if body.kind == "local_cli":
        if not body.command.strip():
            raise WorkflowError("本地 CLI Agent 必须填写可执行命令", "agent_command_required", 422)
    elif body.kind == "desktop_app":
        if not body.app_path.strip():
            raise WorkflowError(
                "桌面端 Agent 必须填写应用路径（如 /Applications/WorkBuddy.app）",
                "agent_app_path_required",
                422,
            )
    elif body.kind == "webhook":
        _validate_url(body.url, "Webhook 地址")
    elif body.kind == "openai_compatible":
        _validate_url(body.base_url, "API Base URL")
        if not body.model.strip():
            raise WorkflowError("OpenAI 兼容接口必须填写模型名称", "agent_model_required", 422)

    with _STORE_LOCK:
        reg = _load_registry(root)
        builtin_ids = {item["id"] for item in BUILTIN_CLI_AGENTS}
        agent_id = body.id.strip()
        if agent_id in builtin_ids:
            reg["overrides"][agent_id] = {
                "name": body.name,
                "description": body.description,
                "command": body.command,
                "args": list(body.args),
                "input_mode": body.input_mode,
                "app_path": body.app_path,
                "url_scheme": body.url_scheme,
                "mcp_config_path": body.mcp_config_path,
                "url": body.url,
                "base_url": body.base_url,
                "api_key_env": body.api_key_env,
                "auth_env": body.auth_env,
                "system_prompt": body.system_prompt,
                "model": body.model,
                "model_flag": body.model_flag,
                "working_dir": body.working_dir,
                "timeout_seconds": body.timeout_seconds,
                "enabled": body.enabled,
            }
        else:
            if not agent_id:
                slug = re.sub(r"[^a-z0-9]+", "-", body.name.lower()).strip("-")[:24] or "agent"
                agent_id = f"custom-{slug}-{uuid.uuid4().hex[:6]}"
            entry = {
                "id": agent_id,
                "name": body.name,
                "kind": body.kind,
                "builtin": False,
                "description": body.description,
                "command": body.command,
                "args": list(body.args),
                "input_mode": body.input_mode,
                "app_path": body.app_path,
                "url_scheme": body.url_scheme,
                "mcp_config_path": body.mcp_config_path,
                "model": body.model,
                "model_flag": body.model_flag,
                "working_dir": body.working_dir,
                "url": body.url,
                "base_url": body.base_url,
                "api_key_env": body.api_key_env,
                "auth_env": body.auth_env,
                "system_prompt": body.system_prompt,
                "headers": {
                    str(k).strip(): str(v).strip()
                    for k, v in body.headers.items()
                    if str(k).strip()
                },
                "timeout_seconds": body.timeout_seconds,
                "enabled": body.enabled,
                "updated_at": time.time(),
            }
            customs = [c for c in reg["custom_agents"] if c.get("id") != agent_id]
            customs.append(entry)
            reg["custom_agents"] = customs

        if body.api_key is not None:
            _save_secret(root, f"{agent_id}:api_key", body.api_key)
        if body.auth_token is not None:
            _save_secret(root, f"{agent_id}:auth_token", body.auth_token)
        if body.set_default:
            reg["default_agent_id"] = agent_id
        _atomic_write_json(_registry_path(root), reg)
        log.info("report_external_agent_saved", agent_id=agent_id, kind=body.kind)

    listing = list_agents(request)
    saved = next((it for it in listing["items"] if it["id"] == agent_id), None)
    return {"agent": saved, **listing}


def delete_agent(agent_id: str, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    builtin_ids = {item["id"] for item in BUILTIN_CLI_AGENTS}
    if agent_id in builtin_ids:
        raise WorkflowError(
            "内置 CLI 预设不可删除，可在编辑中停用或重置参数", "builtin_agent_protected", 409
        )
    with _STORE_LOCK:
        reg = _load_registry(root)
        before = len(reg["custom_agents"])
        reg["custom_agents"] = [c for c in reg["custom_agents"] if c.get("id") != agent_id]
        if len(reg["custom_agents"]) == before:
            raise WorkflowError("未找到要删除的外部 Agent", "agent_not_found", 404)
        if reg.get("default_agent_id") == agent_id:
            reg["default_agent_id"] = ""
        for wf_id, val in list((reg.get("workflow_defaults") or {}).items()):
            if val == agent_id:
                reg["workflow_defaults"].pop(wf_id, None)
        _save_secret(root, f"{agent_id}:api_key", "")
        _save_secret(root, f"{agent_id}:auth_token", "")
        _atomic_write_json(_registry_path(root), reg)
        log.info("report_external_agent_deleted", agent_id=agent_id)
    return list_agents(request)


def set_default_agent(body: SetDefaultAgentRequest, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    with _STORE_LOCK:
        items, reg, _ = _all_profiles(root)
        if not any(it["id"] == body.agent_id for it in items):
            raise WorkflowError("指定的外部 Agent 不存在", "agent_not_found", 404)
        if body.workflow_id:
            reg.setdefault("workflow_defaults", {})[body.workflow_id] = body.agent_id
        else:
            reg["default_agent_id"] = body.agent_id
        _atomic_write_json(_registry_path(root), reg)
    return list_agents(request, workflow_id=body.workflow_id)


def probe_agent(agent_id: str, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    with _STORE_LOCK:
        items, _, secrets = _all_profiles(root)
    profile = next((it for it in items if it["id"] == agent_id), None)
    if not profile:
        raise WorkflowError("指定的外部 Agent 不存在", "agent_not_found", 404)
    started = time.perf_counter()
    kind = profile["kind"]
    if kind == "local_cli":
        resolved = resolve_executable(profile.get("command", ""))
        if not resolved:
            return {
                "agent_id": agent_id,
                "status": "missing_binary",
                "available": False,
                "resolved_command": "",
                "version": "",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "message": f"本机未找到可执行命令：{profile.get('command', '')}",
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
                env={**os.environ, "PATH": _search_path()},
            )
            raw_out = (proc.stdout or proc.stderr or "").strip().splitlines()
            version_text = raw_out[0][:140] if raw_out else "已检测到可执行文件"
        except (OSError, subprocess.SubprocessError) as exc:
            version_text = f"可执行文件存在（版本探测跳过：{type(exc).__name__}）"
        return {
            "agent_id": agent_id,
            "status": "ready",
            "available": True,
            "resolved_command": resolved,
            "version": version_text,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"连通正常：{resolved}",
        }
    if kind == "desktop_app":
        raw_app = str(profile.get("app_path") or "").strip()
        expanded = Path(raw_app).expanduser() if raw_app else None
        exists = bool(expanded and expanded.exists())
        mcp_cfg = str(profile.get("mcp_config_path") or "").strip()
        mcp_exists = bool(mcp_cfg and Path(mcp_cfg).expanduser().exists())
        return {
            "agent_id": agent_id,
            "status": "ready" if exists else "missing_binary",
            "available": exists,
            "resolved_command": str(expanded) if exists and expanded else "",
            "version": "已检测到 MCP 配置" if mcp_exists else "桌面应用模式",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": (
                f"已安装：{expanded}"
                if exists and expanded
                else f"本机未找到桌面应用：{raw_app or '未设置'}"
            ),
        }
    if kind in {"webhook", "openai_compatible"}:
        target = (
            profile.get("url")
            if kind == "webhook"
            else f"{profile.get('base_url', '').rstrip('/')}/models"
        )
        headers: dict[str, str] = dict(profile.get("headers") or {})
        token = _resolve_secret_token(profile, secrets)
        if token and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {token}"
        try:
            with httpx.Client(timeout=6.0, trust_env=False) as client:
                resp = client.get(target, headers=headers)
            ok = resp.status_code < 500
            return {
                "agent_id": agent_id,
                "status": "ready" if ok else "unreachable",
                "available": ok,
                "resolved_command": target,
                "version": f"HTTP {resp.status_code}",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "message": (
                    f"端点已响应 HTTP {resp.status_code}"
                    if ok
                    else f"端点异常 HTTP {resp.status_code}"
                ),
            }
        except httpx.HTTPError as exc:
            return {
                "agent_id": agent_id,
                "status": "unreachable",
                "available": False,
                "resolved_command": target,
                "version": "",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "message": f"无法连接端点：{type(exc).__name__}",
            }
    return {
        "agent_id": agent_id,
        "status": "ready",
        "available": True,
        "resolved_command": "mcp",
        "version": "MCP",
        "latency_ms": 0,
        "message": "MCP 通道就绪",
    }


def _resolve_secret_token(profile: dict[str, Any], secrets: dict[str, str]) -> str:
    agent_id = profile["id"]
    if profile["kind"] == "openai_compatible":
        if secrets.get(f"{agent_id}:api_key"):
            return secrets[f"{agent_id}:api_key"]
        env_name = str(profile.get("api_key_env") or "").strip()
        return os.environ.get(env_name, "") if env_name else ""
    if profile["kind"] == "webhook":
        if secrets.get(f"{agent_id}:auth_token"):
            return secrets[f"{agent_id}:auth_token"]
        env_name = str(profile.get("auth_env") or "").strip()
        return os.environ.get(env_name, "") if env_name else ""
    return ""


def _build_prompt(
    *,
    task_kind: str,
    title: str,
    period: str,
    filename: str,
    section_group: str,
    object_label: str,
    original_text: str,
    context_excerpt: str,
    instruction: str,
    preserve_numbers: bool,
    style_rules: list[dict[str, Any]],
) -> str:
    rules_block = ""
    if style_rules:
        lines = [
            f"- {r.get('title')}: {r.get('rule_text')}"
            for r in style_rules[:6]
            if r.get("rule_text")
        ]
        if lines:
            rules_block = "\n[长期风格与口径规则]\n" + "\n".join(lines) + "\n"

    if task_kind == "rewrite_object":
        guard = (
            "严格保留原文中的所有数字、日期、百分比与顺序，不得编造或改动任何数值。"
            if preserve_numbers
            else "如需结合指示调整表述，请确保专业严谨、逻辑清晰，切勿编造未经提供的具体数据。"
        )
        return (
            f"你是资深卖方研究报告编辑助手。请根据用户要求改写下面这段研报正文。\n"
            f"报告：{title}（{period}） · 文件：{filename} · 章节：{section_group} · 位置：{object_label}\n"
            f"{rules_block}"
            f"\n[原文]\n{original_text}\n"
            f"\n[相邻上下文参考]\n{context_excerpt[:1200]}\n"
            f"\n[修改要求]\n{instruction}\n"
            f"\n[输出约束]\n{guard}\n"
            f"请直接输出修改后的纯正文内容，不要添加「修改后如下：」或 Markdown 代码块包裹。"
        )
    if task_kind == "section_review":
        return (
            f"你是投研质检与合规审阅专家。请对以下研报章节内容进行结构化审阅。\n"
            f"报告：{title}（{period}） · 章节：{section_group}\n"
            f"{rules_block}"
            f"\n[待审内容]\n{context_excerpt[:4500]}\n"
            f"\n[审阅重点]\n{instruction}\n"
            f"\n请分点列出：1) 核心问题或风险点（注明对应原句）；2) 可直接替换的优化建议；3) 需核验的数据或口径。"
        )
    return (
        f"你是投研报告写作专家。\n"
        f"报告：{title}（{period}） · 章节：{section_group}\n"
        f"{rules_block}"
        f"\n[当前段落/上下文]\n{(original_text or context_excerpt)[:4000]}\n"
        f"\n[任务要求]\n{instruction}\n"
        f"\n请输出清晰、可直接用于研报的中文结果。"
    )


def _clean_agent_output(text: str) -> str:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```") and cleaned.endswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2:
            cleaned = "\n".join(lines[1:-1]).strip()
    return cleaned


def _run_local_cli(
    job_id: str,
    profile: dict[str, Any],
    prompt: str,
    model_override: str,
) -> tuple[str, str]:
    resolved = resolve_executable(profile.get("command", ""))
    if not resolved:
        raise RuntimeError(f"本机未找到可执行命令：{profile.get('command', '')}")
    model = model_override or str(profile.get("model") or "").strip()
    model_flag = str(profile.get("model_flag") or "").strip()
    input_mode = profile.get("input_mode") or "arg"
    raw_args = list(profile.get("args") or [])
    argv: list[str] = [resolved]
    if model and model_flag and model_flag not in raw_args:
        argv.extend([model_flag, model])
    prompt_injected = False
    for token in raw_args:
        rendered = str(token).replace("{model}", model)
        if "{prompt}" in rendered:
            rendered = rendered.replace("{prompt}", prompt)
            prompt_injected = True
        argv.append(rendered)
    stdin_payload: str | None = None
    if input_mode == "stdin" or not prompt_injected:
        stdin_payload = prompt

    cwd = str(profile.get("working_dir") or "").strip() or None
    if cwd and not Path(cwd).is_dir():
        cwd = None
    timeout_s = int(profile.get("timeout_seconds") or 120)
    env = {**os.environ, "PATH": _search_path()}
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if stdin_payload is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
        cwd=cwd,
        env=env,
    )
    with _ACTIVE_PROCS_LOCK:
        _ACTIVE_PROCS[job_id] = proc
    try:
        stdout, stderr = proc.communicate(input=stdin_payload, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        with suppress(OSError):
            proc.kill()
        proc.communicate()
        raise RuntimeError(f"外部 CLI 执行超时（>{timeout_s} 秒）") from exc
    finally:
        with _ACTIVE_PROCS_LOCK:
            _ACTIVE_PROCS.pop(job_id, None)

    if proc.returncode != 0:
        err_snip = (stderr or stdout or "").strip()[:600]
        raise RuntimeError(f"外部 CLI 退出码 {proc.returncode}：{err_snip or '无错误详情'}")
    output_text = _clean_agent_output(stdout)
    if not output_text:
        raise RuntimeError(f"外部 CLI 未返回正文内容（stderr: {(stderr or '').strip()[:300]}）")
    return output_text, (stderr or "").strip()[:1000]


def _run_webhook(
    profile: dict[str, Any],
    secrets: dict[str, str],
    payload: dict[str, Any],
) -> tuple[str, str]:
    url = _validate_url(profile.get("url", ""), "Webhook 地址")
    headers = {"Content-Type": "application/json", **dict(profile.get("headers") or {})}
    token = _resolve_secret_token(profile, secrets)
    if token and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {token}"
    timeout_s = float(profile.get("timeout_seconds") or 120)
    with httpx.Client(timeout=timeout_s, trust_env=False) as client:
        resp = client.post(url, json=payload, headers=headers)
    if not resp.is_success:
        raise RuntimeError(f"Webhook 返回 HTTP {resp.status_code}：{resp.text[:300]}")
    try:
        data = resp.json()
    except ValueError:
        text = _clean_agent_output(resp.text)
        if text:
            return text, ""
        raise RuntimeError("Webhook 返回空内容")
    if isinstance(data, dict):
        for key in ("value", "output", "text", "content", "result"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return _clean_agent_output(val), ""
    raise RuntimeError("Webhook JSON 中未包含 value/output/text/content 字段")


def _run_openai_compatible(
    profile: dict[str, Any],
    secrets: dict[str, str],
    prompt: str,
    model_override: str,
) -> tuple[str, str]:
    base_url = _validate_url(profile.get("base_url", ""), "API Base URL").rstrip("/")
    endpoint = (
        base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    )
    model = model_override or str(profile.get("model") or "").strip()
    if not model:
        raise RuntimeError("未配置模型名称")
    headers = {"Content-Type": "application/json", **dict(profile.get("headers") or {})}
    token = _resolve_secret_token(profile, secrets)
    if token and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {token}"
    messages: list[dict[str, str]] = []
    if profile.get("system_prompt"):
        messages.append({"role": "system", "content": str(profile["system_prompt"])})
    messages.append({"role": "user", "content": prompt})
    timeout_s = float(profile.get("timeout_seconds") or 120)
    with httpx.Client(timeout=timeout_s, trust_env=False) as client:
        resp = client.post(
            endpoint,
            json={"model": model, "messages": messages, "temperature": 0.2},
            headers=headers,
        )
    if not resp.is_success:
        raise RuntimeError(f"模型 API 返回 HTTP {resp.status_code}：{resp.text[:300]}")
    data = resp.json()
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str) and content.strip():
            return _clean_agent_output(content), ""
    raise RuntimeError("模型 API 响应中缺少 choices[0].message.content")


def _compute_diff_summary(original: str, proposed: str) -> dict[str, Any]:
    orig_nums = _NUMBER_RE.findall(original or "")
    prop_nums = _NUMBER_RE.findall(proposed or "")
    diff_lines = list(
        difflib.unified_diff(
            (original or "").splitlines(),
            (proposed or "").splitlines(),
            fromfile="原文",
            tofile="Agent建议",
            lineterm="",
            n=2,
        )
    )
    return {
        "changed": (original or "").strip() != (proposed or "").strip(),
        "original_chars": len(original or ""),
        "proposed_chars": len(proposed or ""),
        "numbers_preserved": orig_nums == prop_nums,
        "original_numbers": orig_nums[:30],
        "proposed_numbers": prop_nums[:30],
        "unified_diff": "\n".join(diff_lines[:80]),
    }


def execute_agent_job(run_id: str, body: ExecuteAgentRequest, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    manager = request.app.state.research.report_workflows
    with _STORE_LOCK:
        items, _, secrets = _all_profiles(root)
    profile = next((it for it in items if it["id"] == body.agent_id), None)
    if not profile:
        raise WorkflowError(
            "指定的外部 Agent 不存在，请先在外部 Agent 管理中配置", "agent_not_found", 404
        )
    if profile["kind"] == "mcp":
        raise WorkflowError("MCP 代理请通过原有 MCP 派发入口执行", "agent_kind_unsupported", 422)
    if not profile.get("available"):
        raise WorkflowError(
            f"外部 Agent「{profile['name']}」当前不可用：{profile.get('status_label')}",
            "agent_unavailable",
            409,
        )

    with manager.catalog._exclusive():
        row = report_editor._run(manager, run_id, auto_attach=True)
        report_editor._writable(row)
        raw = report_editor._current(manager, row, body.filename, body.revision or None)
        revision = report_editor._digest(raw)
        doc = OfficeDocument(body.filename, raw)
        wf_row = manager.catalog._row(row["workflow_id"])
        title = str(wf_row.get("draft_manifest", {}).get("name") or row["workflow_id"])
        period = str(row.get("period_label") or "")

        original_text = ""
        object_label = ""
        section_group = body.section_group
        if body.task_kind == "rewrite_object":
            if not body.object_id or body.object_id not in doc.items:
                raise WorkflowError("请先选中一个正文段落再执行改稿", "report_object_required", 422)
            target = doc.items[body.object_id]
            if target.get("kind") not in {"text", "chart_text", "string"}:
                raise WorkflowError("当前选中项不是可改写的文本对象", "report_text_required", 422)
            original_text = str(target.get("value") or "")
            object_label = str(target.get("label") or body.object_id)
            section_group = section_group or str(target.get("group") or "")
        elif body.object_id and body.object_id in doc.items:
            target = doc.items[body.object_id]
            original_text = str(target.get("value") or "")
            object_label = str(target.get("label") or body.object_id)
            section_group = section_group or str(target.get("group") or "")

        section_items = [
            it
            for it in doc.items.values()
            if (not section_group or it.get("group") == section_group)
            and it.get("kind") in {"text", "chart_text", "string"}
            and str(it.get("value") or "").strip()
        ]
        context_excerpt = "\n\n".join(str(it["value"]) for it in section_items[:20])
        tpl_id = (row["editor"].get("creation") or {}).get("template_id")
        style_rules = _smart_update.active_rules_for_context(
            request,
            workflow_id=row.get("workflow_id"),
            template_id=str(tpl_id) if tpl_id else None,
        )

    prompt = _build_prompt(
        task_kind=body.task_kind,
        title=title,
        period=period,
        filename=body.filename,
        section_group=section_group or "正文",
        object_label=object_label or "当前章节",
        original_text=original_text,
        context_excerpt=context_excerpt,
        instruction=body.instruction,
        preserve_numbers=body.preserve_numbers,
        style_rules=style_rules,
    )

    job_id = uuid.uuid4().hex
    now = time.time()
    job: dict[str, Any] = {
        "job_id": job_id,
        "run_id": run_id,
        "workflow_id": row["workflow_id"],
        "filename": body.filename,
        "revision": revision,
        "task_kind": body.task_kind,
        "object_id": body.object_id,
        "object_label": object_label,
        "section_group": section_group,
        "instruction": body.instruction,
        "preserve_numbers": body.preserve_numbers,
        "agent_id": profile["id"],
        "agent_name": profile["name"],
        "agent_kind": profile["kind"],
        "model": body.model_override or profile.get("model") or "",
        "status": "running",
        "original_text": original_text,
        "proposed_text": "",
        "stderr_excerpt": "",
        "error": "",
        "diff": None,
        "applied": False,
        "applied_revision": "",
        "created_at": now,
        "started_at": now,
        "finished_at": None,
        "duration_ms": 0,
    }
    _save_job(root, job)
    log.info("report_agent_job_started", run_id=run_id, job_id=job_id, agent_id=profile["id"])

    if profile["kind"] == "desktop_app":
        app_path = str(profile.get("app_path") or "").strip()
        launched = False
        if app_path and Path(app_path).exists() and shutil.which("open"):
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.Popen(
                    ["open", "-a", app_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
                launched = True
        job["status"] = "handoff"
        job["handoff_prompt"] = prompt
        job["app_launched"] = launched
        job["finished_at"] = time.time()
        _save_job(root, job)
        log.info(
            "report_agent_desktop_handoff",
            run_id=run_id,
            job_id=job_id,
            agent_id=profile["id"],
            launched=launched,
        )
        return job

    done_event = threading.Event()
    webhook_payload = {
        "event": "rwb.report.agent_execute",
        "job_id": job_id,
        "run_id": run_id,
        "filename": body.filename,
        "revision": revision,
        "task_kind": body.task_kind,
        "object_id": body.object_id,
        "section_group": section_group,
        "original": original_text,
        "instruction": body.instruction,
        "prompt": prompt,
    }

    def _worker() -> None:
        t0 = time.perf_counter()
        try:
            if profile["kind"] == "local_cli":
                proposed, stderr_text = _run_local_cli(job_id, profile, prompt, body.model_override)
            elif profile["kind"] == "webhook":
                proposed, stderr_text = _run_webhook(profile, secrets, webhook_payload)
            else:
                proposed, stderr_text = _run_openai_compatible(
                    profile, secrets, prompt, body.model_override
                )
            current_job = _get_job(root, job_id)
            if current_job.get("status") == "cancelled":
                return
            current_job["status"] = "completed"
            current_job["proposed_text"] = proposed
            current_job["stderr_excerpt"] = stderr_text
            current_job["diff"] = _compute_diff_summary(original_text, proposed)
            current_job["finished_at"] = time.time()
            current_job["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            _save_job(root, current_job)
            log.info(
                "report_agent_job_completed",
                run_id=run_id,
                job_id=job_id,
                agent_id=profile["id"],
                duration_ms=current_job["duration_ms"],
            )
        except (
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            WorkflowError,
            httpx.HTTPError,
            subprocess.SubprocessError,
        ) as exc:
            current_job = _get_job(root, job_id)
            if current_job.get("status") == "cancelled":
                return
            current_job["status"] = "failed"
            current_job["error"] = str(exc)[:600]
            current_job["finished_at"] = time.time()
            current_job["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            _save_job(root, current_job)
            log.warning(
                "report_agent_job_failed",
                run_id=run_id,
                job_id=job_id,
                agent_id=profile["id"],
                error=str(exc)[:240],
            )
        finally:
            done_event.set()

    thread = threading.Thread(target=_worker, name=f"rwb-report-agent-{job_id[:8]}", daemon=True)
    thread.start()
    if body.wait_seconds > 0:
        done_event.wait(timeout=body.wait_seconds)
    return _get_job(root, job_id)


def get_agent_job(job_id: str, request: Request) -> dict[str, Any]:
    return _get_job(_root_dir(request), job_id)


def list_run_agent_jobs(run_id: str, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    with _STORE_LOCK:
        jobs = [j for j in _load_jobs(root) if j.get("run_id") == run_id]
        for j in jobs:
            mem = _JOBS_MEM.get(j["job_id"])
            if mem:
                j.update(mem)
    return {"items": jobs[:20]}


def cancel_agent_job(job_id: str, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    job = _get_job(root, job_id)
    if job.get("status") in {"completed", "failed", "cancelled"}:
        return job
    with _ACTIVE_PROCS_LOCK:
        proc = _ACTIVE_PROCS.pop(job_id, None)
    if proc is not None:
        with suppress(OSError):
            proc.terminate()
        with suppress(OSError, subprocess.SubprocessError):
            proc.wait(timeout=2)
        if proc.poll() is None:
            with suppress(OSError):
                proc.kill()
    job["status"] = "cancelled"
    job["error"] = "已由用户手动取消"
    job["finished_at"] = time.time()
    _save_job(root, job)
    log.info("report_agent_job_cancelled", job_id=job_id)
    return job


def apply_agent_job(job_id: str, body: ApplyAgentJobRequest, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    manager = request.app.state.research.report_workflows
    job = _get_job(root, job_id)
    if job.get("status") not in {"completed", "handoff"}:
        raise WorkflowError("任务尚未完成，无法写入稿件", "agent_job_not_completed", 409)
    object_id = str(job.get("object_id") or "")
    if not object_id:
        raise WorkflowError("该任务未绑定具体段落对象，请手动复制采纳", "agent_job_no_object", 422)
    final_text = (
        body.override_text if body.override_text is not None else job.get("proposed_text") or ""
    ).strip()
    if not final_text:
        raise WorkflowError("采纳内容不能为空", "report_text_required", 422)

    with manager.catalog._exclusive():
        row = report_editor._run(manager, job["run_id"])
        report_editor._writable(row)
        expected_rev = body.revision or job.get("revision") or None
        raw = report_editor._current(manager, row, job["filename"], expected_rev)
        doc = OfficeDocument(job["filename"], raw)
        item = doc.items.get(object_id)
        if not item:
            raise WorkflowError("目标段落在最新版稿件中已不存在", "report_object_missing", 409)
        if (body.preserve_numbers or job.get("preserve_numbers")) and (
            _NUMBER_RE.findall(str(item.get("value") or "")) != _NUMBER_RE.findall(final_text)
        ):
            raise WorkflowError(
                "改稿中的数字与原文不一致，请先取消「严格保留原数字」或核对数值",
                "report_numbers_changed",
                422,
            )
        doc.change(object_id, final_text)
        report_editor._save(
            manager,
            row,
            job["filename"],
            doc.render(),
            "agent",
            objects=[object_id],
            task_id=job_id,
        )
        new_revision = row["editor"]["versions"][job["filename"]][-1]["sha"]
        summary = report_editor._summary(manager.runtime.public_run(row))

    job["applied"] = True
    job["applied_revision"] = new_revision
    job["proposed_text"] = final_text
    _save_job(root, job)
    log.info(
        "report_agent_job_applied",
        run_id=job["run_id"],
        job_id=job_id,
        agent_id=job["agent_id"],
    )
    return {"job": job, "revision": new_revision, "run": summary}
