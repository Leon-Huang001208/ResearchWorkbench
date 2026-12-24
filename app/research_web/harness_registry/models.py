"""Data models, builtin catalog, and validation helpers for External Harness Registry."""

from __future__ import annotations

import os
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ..store import StoreError

HarnessKind = Literal[
    "local_cli",
    "external_dsh",
    "desktop_app",
    "webhook",
    "openai_compatible",
    "mcp",
]
HarnessTransport = Literal["", "cli", "acp", "http", "ws"]
PreferredTransport = Literal["auto", "acp", "cli", "http", "ws"]
EffectiveTransport = Literal["acp", "cli", "http", "ws"]
HarnessTier = Literal["first_class", "extensible", "custom", "reports_only"]
HarnessScope = Literal["fingpt", "reports", "all"]
HarnessMode = Literal["quick", "deep", "agent"]
HarnessStatus = Literal["ready", "not_installed", "unconfigured", "disabled", "error"]

FIRST_CLASS_FINGPT_IDS: tuple[str, ...] = (
    "builtin-codex",
    "builtin-claude",
    "builtin-agy",
    "builtin-external-dsh",
)

# WorkBuddy and T3 Code are explicitly excluded from FinGPT harnesses (Spec Section 2.1).
_FINGPT_EXCLUDED_RE = re.compile(
    r"(?:work[\s_-]*buddy|t3[\s_-]*code|t3code|claude[\s_-]*desktop)",
    re.IGNORECASE,
)


class HarnessRegistryError(StoreError):
    """Domain error for the shared External Harness Registry."""

    def __init__(
        self,
        message: str,
        code: str = "harness_registry_error",
        status: int = 400,
    ) -> None:
        super().__init__(message, code, status)


class HarnessAccessDenied(HarnessRegistryError):
    """Fail-closed 403 when a non-primary tenant or disabled policy accesses external harnesses."""

    def __init__(
        self,
        message: str = "仅主管理员或本机受信账户可使用外置 Harness",
        code: str = "external_harness_forbidden",
        status: int = 403,
    ) -> None:
        super().__init__(message, code, status)


def is_legacy_engines_enabled() -> bool:
    """Return False when RWB_FINGPT_LEGACY_ENGINES_ENABLED explicitly disables legacy built-in engines."""
    raw = os.environ.get("RWB_FINGPT_LEGACY_ENGINES_ENABLED", "true").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def is_fingpt_excluded(
    *,
    harness_id: str = "",
    name: str = "",
    command: str = "",
    app_path: str = "",
    kind: str = "",
) -> bool:
    """Return True if a harness profile must NEVER be exposed as a FinGPT harness."""
    if kind in {"desktop_app", "webhook", "openai_compatible", "mcp"}:
        return True
    for value in (harness_id, name, command, app_path):
        if value and _FINGPT_EXCLUDED_RE.search(str(value)):
            return True
    return False


def dedupe_models(values: list[str] | tuple[str, ...] | None) -> list[str]:
    """Return cleaned, order-preserving unique model identifiers."""
    seen: set[str] = set()
    result: list[str] = []
    for raw in values or ():
        cleaned = str(raw or "").strip()
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        result.append(cleaned)
    return result


BUILTIN_HARNESSES: list[dict[str, Any]] = [
    {
        "id": "builtin-codex",
        "name": "Codex CLI",
        "kind": "local_cli",
        "adapter_type": "codex",
        "tier": "first_class",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": True,
        "reports_supported": True,
        "description": "本机 Codex CLI 非交互流式底座（codex exec --json / codex exec -）",
        "command": "codex",
        "args": ["exec", "-"],
        "input_mode": "stdin",
        "endpoint_url": "",
        "transport": "cli",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "model_flag": "-m",
        "working_dir": "",
        "timeout_seconds": 150,
        "supports_streaming": True,
        "supports_session_resume": True,
        "supports_mcp": True,
        "supports_web_search": True,
        "supports_acp": False,
        "acp_command": "",
        "acp_args": [],
        "preferred_transport": "auto",
    },
    {
        "id": "builtin-claude",
        "name": "Claude Code",
        "kind": "local_cli",
        "adapter_type": "claude_code",
        "tier": "first_class",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": True,
        "reports_supported": True,
        "description": "本机 Claude Code CLI 非交互流式底座（claude -p --output-format stream-json）",
        "command": "claude",
        "args": ["-p", "{prompt}"],
        "input_mode": "arg",
        "endpoint_url": "",
        "transport": "cli",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "model_flag": "--model",
        "working_dir": "",
        "timeout_seconds": 150,
        "supports_streaming": True,
        "supports_session_resume": True,
        "supports_mcp": True,
        "supports_web_search": True,
        "supports_acp": False,
        "acp_command": "",
        "acp_args": [],
        "preferred_transport": "auto",
    },
    {
        "id": "builtin-agy",
        "name": "Antigravity (agy)",
        "kind": "local_cli",
        "adapter_type": "antigravity",
        "tier": "first_class",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": True,
        "reports_supported": True,
        "description": "本机 Antigravity CLI 流式底座（agy -p / ACP 流式事件协议）",
        "command": "agy",
        "args": ["-p", "{prompt}", "--output-format", "text"],
        "input_mode": "arg",
        "endpoint_url": "",
        "transport": "cli",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "model_flag": "--model",
        "working_dir": "",
        "timeout_seconds": 150,
        "supports_streaming": True,
        "supports_session_resume": True,
        "supports_mcp": True,
        "supports_web_search": True,
        "supports_acp": True,
        "acp_command": "agy",
        "acp_args": ["acp"],
        "preferred_transport": "auto",
    },
    {
        "id": "builtin-external-dsh",
        "name": "DeepSeek Harness (dsh)",
        "kind": "external_dsh",
        "adapter_type": "external_dsh",
        "tier": "first_class",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": True,
        "reports_supported": False,
        "is_managed_builtin_dsh": False,
        "description": "本机已安装的 DeepSeek Harness (dsh) CLI 或自定义 HTTP/WS 实例（明确区别于 RWB 内置托管 DSH）",
        "command": "dsh",
        "args": ["--profile", "headless", "--json", "-"],
        "input_mode": "stdin",
        "endpoint_url": "",
        "transport": "cli",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "model_flag": "",
        "working_dir": "",
        "auth_env": "",
        "headers": {},
        "timeout_seconds": 180,
        "supports_streaming": True,
        "supports_session_resume": True,
        "supports_mcp": True,
        "supports_web_search": True,
        "supports_acp": False,
        "acp_command": "",
        "acp_args": [],
        "preferred_transport": "auto",
    },
    {
        "id": "builtin-opencode",
        "name": "OpenCode",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "tier": "extensible",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": True,
        "reports_supported": True,
        "description": "本机 OpenCode CLI（opencode run）",
        "command": "opencode",
        "args": ["run", "{prompt}"],
        "input_mode": "arg",
        "endpoint_url": "",
        "transport": "cli",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "model_flag": "-m",
        "working_dir": "",
        "timeout_seconds": 150,
        "supports_streaming": True,
        "supports_session_resume": False,
        "supports_mcp": True,
        "supports_web_search": True,
        "supports_acp": True,
        "acp_command": "opencode",
        "acp_args": ["acp"],
        "preferred_transport": "auto",
    },
    {
        "id": "builtin-openclaw",
        "name": "OpenClaw",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "tier": "extensible",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": True,
        "reports_supported": True,
        "description": "本机 OpenClaw Agent（openclaw agent --local -m）",
        "command": "openclaw",
        "args": ["agent", "--local", "-m", "{prompt}"],
        "input_mode": "arg",
        "endpoint_url": "",
        "transport": "cli",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "model_flag": "",
        "working_dir": "",
        "timeout_seconds": 150,
        "supports_streaming": True,
        "supports_session_resume": False,
        "supports_mcp": True,
        "supports_web_search": True,
        "supports_acp": False,
        "acp_command": "",
        "acp_args": [],
        "preferred_transport": "auto",
    },
    {
        "id": "builtin-hermes",
        "name": "Hermes Agent",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "tier": "extensible",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": True,
        "reports_supported": True,
        "description": "本机 Hermes Agent CLI（hermes-agent -q）",
        "command": "hermes-agent",
        "args": ["-q", "{prompt}"],
        "input_mode": "arg",
        "endpoint_url": "",
        "transport": "cli",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "model_flag": "--model",
        "working_dir": "",
        "timeout_seconds": 150,
        "supports_streaming": True,
        "supports_session_resume": False,
        "supports_mcp": True,
        "supports_web_search": True,
        "supports_acp": True,
        "acp_command": "hermes-acp",
        "acp_args": [],
        "preferred_transport": "auto",
    },
    {
        "id": "builtin-workbuddy",
        "name": "WorkBuddy",
        "kind": "desktop_app",
        "adapter_type": "desktop_app",
        "tier": "reports_only",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": False,
        "reports_supported": True,
        "description": "腾讯 WorkBuddy 桌面端（仅用于报告桌面端协同，不作为 FinGPT 外置 Harness）",
        "app_path": "/Applications/WorkBuddy.app",
        "url_scheme": "workbuddy://",
        "mcp_config_path": "~/.workbuddy/mcp.json",
        "timeout_seconds": 120,
        "supports_streaming": False,
        "supports_session_resume": False,
        "supports_mcp": True,
        "supports_web_search": False,
    },
    {
        "id": "builtin-claude-desktop",
        "name": "Claude Desktop",
        "kind": "desktop_app",
        "adapter_type": "desktop_app",
        "tier": "reports_only",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": False,
        "reports_supported": True,
        "description": "Claude 桌面端（仅用于报告桌面端协同，不作为 FinGPT 外置 Harness）",
        "app_path": "/Applications/Claude.app",
        "url_scheme": "",
        "mcp_config_path": "~/Library/Application Support/Claude/claude_desktop_config.json",
        "timeout_seconds": 120,
        "supports_streaming": False,
        "supports_session_resume": False,
        "supports_mcp": True,
        "supports_web_search": False,
    },
    {
        "id": "builtin-ollama",
        "name": "Ollama 本地模型",
        "kind": "openai_compatible",
        "adapter_type": "openai_compatible",
        "tier": "reports_only",
        "builtin": True,
        "enabled": True,
        "fingpt_supported": False,
        "reports_supported": True,
        "description": "本机 Ollama OpenAI 兼容服务（需填写已拉取的模型名）",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "",
        "default_model": "",
        "available_models": [],
        "custom_models": [],
        "timeout_seconds": 180,
        "supports_streaming": False,
        "supports_session_resume": False,
        "supports_mcp": False,
        "supports_web_search": False,
    },
]

BUILTIN_HARNESS_IDS: frozenset[str] = frozenset(item["id"] for item in BUILTIN_HARNESSES)


class CustomModelEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(..., min_length=1, max_length=160)
    label: str = Field(default="", max_length=160)


class SaveHarnessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(default="", max_length=80)
    name: str = Field(..., min_length=1, max_length=120)
    kind: HarnessKind = "local_cli"
    adapter_type: str = Field(default="", max_length=40)
    adapter: str = Field(default="", max_length=40)
    description: str = Field(default="", max_length=400)
    command: str = Field(default="", max_length=260)
    args: list[str] = Field(default_factory=list, max_length=40)
    input_mode: Literal["arg", "stdin"] = "arg"
    endpoint_url: str = Field(default="", max_length=500)
    transport: HarnessTransport = ""
    preferred_transport: PreferredTransport = "auto"
    supports_acp: bool | None = None
    acp_command: str = Field(default="", max_length=260)
    acp_args: list[str] = Field(default_factory=list, max_length=40)
    app_path: str = Field(default="", max_length=400)
    url_scheme: str = Field(default="", max_length=120)
    mcp_config_path: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=120)
    default_model: str | None = Field(default=None, max_length=120)
    models: list[str] | None = Field(default=None, max_length=64)
    available_models: list[str] | None = Field(default=None, max_length=64)
    custom_models: list[str] | None = Field(default=None, max_length=64)
    custom_model_entries: list[CustomModelEntry] | None = Field(default=None, max_length=128)
    hidden_models: list[str] | None = Field(default=None, max_length=256)
    model_order: list[str] | None = Field(default=None, max_length=256)
    favorite_models: list[str] | None = Field(default=None, max_length=256)
    model_labels_override: dict[str, str] | None = None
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
    timeout_seconds: int = Field(default=150, ge=10, le=600)
    enabled: bool = True
    fingpt_supported: bool | None = None
    supports_streaming: bool | None = None
    set_default: bool = False


class UpdateHarnessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=400)
    command: str | None = Field(default=None, max_length=260)
    args: list[str] | None = Field(default=None, max_length=40)
    input_mode: Literal["arg", "stdin"] | None = None
    endpoint_url: str | None = Field(default=None, max_length=500)
    transport: HarnessTransport | None = None
    preferred_transport: PreferredTransport | None = None
    supports_acp: bool | None = None
    acp_command: str | None = Field(default=None, max_length=260)
    acp_args: list[str] | None = Field(default=None, max_length=40)
    app_path: str | None = Field(default=None, max_length=400)
    url_scheme: str | None = Field(default=None, max_length=120)
    mcp_config_path: str | None = Field(default=None, max_length=400)
    model: str | None = Field(default=None, max_length=120)
    default_model: str | None = Field(default=None, max_length=120)
    models: list[str] | None = Field(default=None, max_length=64)
    available_models: list[str] | None = Field(default=None, max_length=64)
    custom_models: list[str] | None = Field(default=None, max_length=64)
    custom_model_entries: list[CustomModelEntry] | None = Field(default=None, max_length=128)
    hidden_models: list[str] | None = Field(default=None, max_length=256)
    model_order: list[str] | None = Field(default=None, max_length=256)
    favorite_models: list[str] | None = Field(default=None, max_length=256)
    model_labels_override: dict[str, str] | None = None
    model_flag: str | None = Field(default=None, max_length=40)
    working_dir: str | None = Field(default=None, max_length=400)
    url: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=500)
    api_key_env: str | None = Field(default=None, max_length=80)
    api_key: str | None = Field(default=None, max_length=400)
    auth_env: str | None = Field(default=None, max_length=80)
    auth_token: str | None = Field(default=None, max_length=400)
    system_prompt: str | None = Field(default=None, max_length=4000)
    headers: dict[str, str] | None = None
    timeout_seconds: int | None = Field(default=None, ge=10, le=600)
    enabled: bool | None = None
    fingpt_supported: bool | None = None
    supports_streaming: bool | None = None
    set_default: bool = False


class ReasoningLevelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(..., min_length=1, max_length=40)
    label: str = Field(..., min_length=1, max_length=80)
    model_id: str = Field(default="", max_length=160)


class UpdatePreferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    harness_id: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=120)
    mode: HarnessMode | None = None
    reasoning_effort: str | None = Field(default=None, max_length=40)


class HarnessProbeResult(BaseModel):
    harness_id: str
    agent_id: str
    status: HarnessStatus
    available: bool
    executable_path: str = ""
    resolved_command: str = ""
    version: str = ""
    latency_ms: int = 0
    message: str = ""
    checked_at: float = 0.0


class HarnessPreference(BaseModel):
    harness_id: str = ""
    model: str = ""
    mode: HarnessMode = "quick"
    reasoning_effort: str = ""
    effective_harness_id: str = ""
    effective_model: str = ""
    effective_reasoning_effort: str = ""
    updated_at: float = 0.0


class ResolvedHarnessSpec(BaseModel):
    """Runtime execution specification returned by `resolve_for_fingpt`."""

    harness_id: str
    name: str
    kind: Literal["local_cli", "external_dsh"]
    adapter: str
    adapter_type: str
    command: str = ""
    executable_path: str = ""
    resolved_command: str = ""
    args: list[str] = Field(default_factory=list)
    input_mode: Literal["arg", "stdin"] = "stdin"
    endpoint_url: str = ""
    transport: EffectiveTransport = "cli"
    preferred_transport: PreferredTransport = "auto"
    effective_transport: EffectiveTransport = "cli"
    supports_acp: bool = False
    acp_command: str = ""
    resolved_acp_command: str = ""
    acp_args: list[str] = Field(default_factory=list)
    model: str = ""
    base_model: str = ""
    reasoning_effort: str = ""
    model_flag: str = "--model"
    timeout_seconds: int = 150
    headers: dict[str, str] = Field(default_factory=dict)
    auth_token: str = ""
    supports_streaming: bool = True
    supports_session_resume: bool = False
    supports_mcp: bool = True
    supports_web_search: bool = True
    search_path: str = ""
    profile: dict[str, Any] = Field(default_factory=dict)
