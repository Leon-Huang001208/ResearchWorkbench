"""Base HarnessAdapter abstraction with POSIX process-group isolation and real usage parsing."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import sys
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..events import AdapterEvent, HarnessRuntimeError, normalize_token_usage
from ..mcp_bridge import TurnMCPConfig
from ..workspace import ModePermissionPolicy

log = get_logger(__name__)

_EXTRA_BIN_DIRS = (
    Path.home() / ".local" / "bin",
    Path.home() / ".npm-global" / "bin",
    Path("/opt/homebrew/bin"),
    Path("/usr/local/bin"),
    Path("/usr/bin"),
)
MAX_STREAM_LINE_BYTES = 2 * 1024 * 1024
DEFAULT_STOP_GRACE_SECONDS = 2.0


def build_search_path() -> str:
    base = os.environ.get("PATH", "")
    parts = [base] if base else []
    for folder in _EXTRA_BIN_DIRS:
        text = str(folder)
        if text not in parts and (not base or text not in base.split(os.pathsep)):
            parts.append(text)
    return os.pathsep.join(parts)


def resolve_binary(command: str, *, fallback_executable: str = "") -> str | None:
    for candidate in (fallback_executable, command):
        cleaned = str(candidate or "").strip()
        if not cleaned:
            continue
        if os.path.sep in cleaned or (os.path.altsep and os.path.altsep in cleaned):
            path = Path(cleaned).expanduser()
            if path.is_file() and os.access(path, os.X_OK):
                return str(path)
            continue
        found = shutil.which(cleaned, path=build_search_path())
        if found:
            return found
    return None


@dataclass
class AdapterContext:
    """Self-contained execution request passed to a HarnessAdapter for a single turn."""

    session_id: str
    turn_id: str
    harness_id: str
    harness_name: str
    adapter_type: str
    model: str
    mode: str
    prompt: str
    system_instructions: str
    workspace_dir: Path
    policy: ModePermissionPolicy
    reasoning_effort: str = ""
    mcp_config: TurnMCPConfig | None = None
    resume_session_id: str | None = None
    command: str = ""
    executable_path: str = ""
    args: list[str] = field(default_factory=list)
    input_mode: str = "stdin"
    model_flag: str = "--model"
    endpoint_url: str = ""
    transport: str = "cli"
    preferred_transport: str = "auto"
    effective_transport: str = "cli"
    acp_command: str = ""
    acp_args: list[str] = field(default_factory=list)
    resolved_acp_command: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    auth_token: str | None = None
    timeout_seconds: float = 600.0
    stop_grace_seconds: float = DEFAULT_STOP_GRACE_SECONDS
    extra_env: dict[str, str] = field(default_factory=dict)


def build_child_env(ctx: AdapterContext) -> dict[str, str]:
    env = dict(os.environ)
    base_path = build_search_path()
    # Do NOT call .resolve() on sys.executable: venv bin/python symlinks to base Python.
    py_bin_dir = str(Path(sys.executable).parent) if sys.executable else ""
    if py_bin_dir:
        existing_parts = [p for p in base_path.split(os.pathsep) if p and p != py_bin_dir]
        env["PATH"] = os.pathsep.join([py_bin_dir, *existing_parts])
        if sys.prefix != sys.base_prefix and not env.get("VIRTUAL_ENV"):
            env["VIRTUAL_ENV"] = sys.prefix
    else:
        env["PATH"] = base_path
    env["PYTHONUNBUFFERED"] = "1"
    env["RWB_FINGPT_MODE"] = ctx.mode
    env["RWB_FINGPT_WORKSPACE"] = str(ctx.workspace_dir)
    if ctx.reasoning_effort:
        env["RWB_FINGPT_REASONING_EFFORT"] = ctx.reasoning_effort
    if ctx.mcp_config is not None:
        env.update(ctx.mcp_config.env)
    env.update(ctx.extra_env)
    return env


async def spawn_isolated_process(
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
) -> asyncio.subprocess.Process:
    """Spawn external CLI in its own process group (start_new_session=True) for orphan-free stop."""
    try:
        return await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=str(cwd),
            env=env,
            start_new_session=True,
            limit=MAX_STREAM_LINE_BYTES,
        )
    except FileNotFoundError as exc:
        raise HarnessRuntimeError(
            f"未找到外置 Harness 可执行文件：{argv[0]}",
            "harness_binary_missing",
            503,
        ) from exc
    except OSError as exc:
        log.error("fingpt_harness_spawn_failed", command=argv[0], error_type=type(exc).__name__)
        raise HarnessRuntimeError(
            f"启动外置 Harness 失败：{type(exc).__name__}",
            "harness_spawn_failed",
            503,
        ) from exc


async def terminate_process_group(
    proc: asyncio.subprocess.Process | None,
    *,
    grace_seconds: float = DEFAULT_STOP_GRACE_SECONDS,
) -> None:
    """Send SIGTERM -> grace wait -> SIGKILL to the entire POSIX process group (zero orphans)."""
    if proc is None:
        return
    if proc.returncode is not None:
        return
    pid = proc.pid
    pgid: int | None = None
    if os.name == "posix" and pid:
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            pgid = os.getpgid(pid)

    def _signal_group(sig: int) -> None:
        if pgid is not None and os.name == "posix":
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                os.killpg(pgid, sig)
        elif proc.returncode is None:
            with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
                if sig == signal.SIGKILL:
                    proc.kill()
                else:
                    proc.terminate()

    _signal_group(signal.SIGTERM)
    try:
        await asyncio.wait_for(proc.wait(), timeout=max(0.1, grace_seconds))
        return
    except TimeoutError:
        log.warning("fingpt_harness_sigterm_timeout_escalating_sigkill", pid=pid, pgid=pgid)
    except asyncio.CancelledError:
        _signal_group(signal.SIGKILL)
        with contextlib.suppress(Exception):
            await asyncio.wait_for(proc.wait(), timeout=1.0)
        raise

    _signal_group(signal.SIGKILL)
    with contextlib.suppress(TimeoutError, OSError):
        await asyncio.wait_for(proc.wait(), timeout=2.0)


async def read_stderr_tail(proc: asyncio.subprocess.Process, max_bytes: int = 8192) -> str:
    if proc.stderr is None:
        return ""
    try:
        data = await asyncio.wait_for(proc.stderr.read(max_bytes), timeout=1.0)
        return data.decode("utf-8", errors="replace").strip()
    except (TimeoutError, OSError):
        return ""


def parse_json_line(raw: bytes) -> dict[str, Any] | None:
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    if text.startswith("data:"):
        text = text[5:].strip()
    if not text or text == "[DONE]" or text[0] != "{":
        return None
    try:
        obj = json.loads(text)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SECRET_REDACT_RE = re.compile(
    r"(?:Bearer\s+[A-Za-z0-9._~+/=-]{8,}|(?:sk|rwb_pat|rwb_turn|ghp|gho|xoxb)-[A-Za-z0-9._-]{8,})",
    re.IGNORECASE,
)

_MISSING_CREDENTIAL_RE = re.compile(
    r"(?:MISSING_CREDENTIAL|missing[\s_-]*api[\s_-]*key|no[\s_-]*api[\s_-]*key|"
    r"api[\s_-]*key[\s_-]*(?:is[\s_-]*)?(?:missing|required|not[\s_-]*set)|"
    r"OPENAI_API_KEY|ANTHROPIC_API_KEY|DEEPSEEK_API_KEY|GEMINI_API_KEY|"
    r"credentials?[\s_-]*(?:missing|not[\s_-]*found|required))",
    re.IGNORECASE,
)
_AUTH_EXPIRED_RE = re.compile(
    r"(?:\b401\b|\b403\b|unauthorized|invalid[\s_-]*api[\s_-]*key|authentication[\s_-]*error|"
    r"token[\s_-]*expired|session[\s_-]*expired|login[\s_-]*required|not[\s_-]*logged[\s_-]*in|"
    r"please[\s_-]*(?:login|log[\s_-]*in|sign[\s_-]*in)|auth(?:entication)?[\s_-]*(?:failed|expired))",
    re.IGNORECASE,
)
_QUOTA_RATE_RE = re.compile(
    r"(?:\b429\b|rate[\s_-]*limit|too[\s_-]*many[\s_-]*requests|quota|insufficient[\s_-]*quota|"
    r"billing|credit[\s_-]*(?:balance|exhausted)|usage[\s_-]*limit|capacity[\s_-]*exhausted|"
    r"overloaded_error)",
    re.IGNORECASE,
)
_NETWORK_TIMEOUT_RE = re.compile(
    r"(?:timed?[\s_-]*out|timeout|econnrefused|econnreset|enotfound|etimedout|"
    r"connection[\s_-]*(?:refused|reset|failed|closed)|network[\s_-]*error|"
    r"dns[\s_-]*(?:error|lookup)|proxy[\s_-]*error|ssl[\s_-]*error|tls[\s_-]*error)",
    re.IGNORECASE,
)
_BINARY_MISSING_RE = re.compile(
    r"(?:enoent|command[\s_-]*not[\s_-]*found|no[\s_-]*such[\s_-]*file[\s_-]*or[\s_-]*directory)",
    re.IGNORECASE,
)


def _sanitize_error_snippet(raw_message: str, *, max_len: int = 240) -> str:
    cleaned = _ANSI_ESCAPE_RE.sub("", str(raw_message or ""))
    cleaned = _SECRET_REDACT_RE.sub("[REDACTED]", cleaned)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    if not lines:
        return ""
    joined = " | ".join(lines[:3])
    return joined[:max_len]


def translate_cli_error(
    raw_message: str = "",
    *,
    harness_name: str = "",
    returncode: int | None = None,
) -> tuple[str, str]:
    """Translate raw CLI/adapter errors into structured `(code, chinese_message)` with `#/settings/agents` guidance."""
    label = str(harness_name or "外置 Harness").strip()
    raw = str(raw_message or "").strip()
    snippet = _sanitize_error_snippet(raw)
    settings_hint = "「设置 → 接入与 Agent」（#/settings/agents）"

    if raw and _MISSING_CREDENTIAL_RE.search(raw):
        return (
            "cli_missing_credential",
            f"{label}缺少认证凭据或 API Key（MISSING_CREDENTIAL）。请前往{settings_hint}检查登录状态或本机环境变量配置。",
        )
    if raw and _AUTH_EXPIRED_RE.search(raw):
        return (
            "cli_auth_expired",
            f"{label}登录状态已失效或认证未通过。请在本机重新登录对应 CLI，或在{settings_hint}重新探活后再试。",
        )
    if raw and _QUOTA_RATE_RE.search(raw):
        return (
            "cli_quota_exhausted",
            f"{label}当前额度不足或触发限流。请稍后重试、切换其他模型，或前往{settings_hint}切换可用底座。",
        )
    if raw and _NETWORK_TIMEOUT_RE.search(raw):
        return (
            "cli_network_timeout",
            f"{label}网络连接异常或响应超时。请检查本机网络与代理配置，或在{settings_hint}重新探活。",
        )
    if raw and _BINARY_MISSING_RE.search(raw):
        return (
            "harness_binary_missing",
            f"未找到 {label} 可执行文件，请前往{settings_hint}核对安装路径。",
        )
    if snippet:
        return (
            "cli_execution_failed",
            f"{label}执行异常：{snippet}（可前往{settings_hint}排查）",
        )
    if returncode is not None:
        return (
            "cli_execution_failed",
            f"{label}异常退出（退出码 {returncode}），未返回详细错误输出。请前往{settings_hint}运行探活检查。",
        )
    return (
        "cli_execution_failed",
        f"{label}执行失败，请前往{settings_hint}检查连接与凭据状态。",
    )


def make_cli_error_event(
    raw_message: str = "",
    *,
    harness_name: str = "",
    returncode: int | None = None,
) -> AdapterEvent:
    code, msg = translate_cli_error(
        raw_message,
        harness_name=harness_name,
        returncode=returncode,
    )
    return AdapterEvent(
        "error",
        {
            "message": msg,
            "code": code,
            "settings_route": "#/settings/agents",
        },
    )


def usage_event_if_present(raw_usage: Any) -> AdapterEvent | None:
    normalized = normalize_token_usage(raw_usage)
    if any(v is not None for v in normalized.values()):
        return AdapterEvent("usage", {"token_usage": normalized})
    return None


class HarnessAdapter(ABC):
    """Unified streaming protocol interface implemented by every external harness adapter."""

    adapter_type: str = "generic_cli"
    supports_native_resume: bool = False

    def __init__(self) -> None:
        self._active_proc: asyncio.subprocess.Process | None = None

    async def stop(self, *, grace_seconds: float = DEFAULT_STOP_GRACE_SECONDS) -> None:
        await terminate_process_group(self._active_proc, grace_seconds=grace_seconds)

    @abstractmethod
    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        """Run one turn and yield normalized AdapterEvent items."""
        if False:  # pragma: no cover - typing helper for async generator ABC
            yield AdapterEvent("noop", {})
