"""Pure-stdlib JSON-RPC 2.0 over stdio ACP (Agent Client Protocol) streaming adapter."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..events import AdapterEvent, HarnessRuntimeError, sanitize_url, utc_now_iso
from ..workspace import ModePermissionPolicy, SessionWorkspace
from .base import (
    DEFAULT_STOP_GRACE_SECONDS,
    AdapterContext,
    HarnessAdapter,
    build_child_env,
    make_cli_error_event,
    read_stderr_tail,
    resolve_binary,
    spawn_isolated_process,
    terminate_process_group,
    usage_event_if_present,
)

log = get_logger(__name__)

ACP_PROTOCOL_VERSION = 1
ACP_CLIENT_INFO = {"name": "research-workbench-fingpt", "version": "1.0.0"}
ACP_DEFAULT_IDLE_TTL_SECONDS = 300.0
ACP_HANDSHAKE_TIMEOUT_SECONDS = 25.0
ACP_ACCESS_DENIED_ERROR_CODE = -32001
ACP_METHOD_NOT_FOUND_CODE = -32601

_DESTRUCTIVE_CMD_RE = re.compile(
    r"(?:^|[;&|]\s*)(?:sudo\b|rm\s+-[a-zA-Z]*r[a-zA-Z]*f?\s+/|mkfs\b|dd\s+if=|shutdown\b|reboot\b|halt\b|kill\s+-9\s+1\b)",
    re.IGNORECASE,
)


class AcpHandshakeError(HarnessRuntimeError):
    """Raised when ACP startup/initialize/session/new fails before emitting any turn output."""

    def __init__(self, message: str, code: str = "acp_handshake_failed", status: int = 503):
        super().__init__(message, code, status)


@dataclass
class _PooledAcpSession:
    proc: asyncio.subprocess.Process
    acp_session_id: str
    workspace_dir: Path
    command_key: tuple[str, ...]
    next_req_id: int
    last_used_monotonic: float
    in_use: bool = False

    def next_id(self) -> int:
        val = self.next_req_id
        self.next_req_id += 1
        return val


class AcpProcessPool:
    """Pools persistent ACP stdio servers per `(rwb_session_id, harness_id)` with idle TTL & PGID cleanup."""

    def __init__(self, *, idle_ttl_seconds: float = ACP_DEFAULT_IDLE_TTL_SECONDS) -> None:
        self.idle_ttl_seconds = max(1.0, float(idle_ttl_seconds))
        self._entries: dict[tuple[str, str], _PooledAcpSession] = {}

    def has_alive(self, key: tuple[str, str]) -> bool:
        entry = self._entries.get(key)
        return entry is not None and entry.proc.returncode is None

    async def evict_idle(self) -> int:
        now = time.monotonic()
        expired = [
            key
            for key, entry in list(self._entries.items())
            if not entry.in_use
            and (
                entry.proc.returncode is not None
                or (now - entry.last_used_monotonic) > self.idle_ttl_seconds
            )
        ]
        for key in expired:
            await self.evict(key)
        return len(expired)

    async def acquire(
        self,
        key: tuple[str, str],
        *,
        command_key: tuple[str, ...],
        workspace_dir: Path,
    ) -> _PooledAcpSession | None:
        await self.evict_idle()
        entry = self._entries.get(key)
        if entry is None:
            return None
        if (
            entry.in_use
            or entry.proc.returncode is not None
            or entry.command_key != command_key
            or entry.workspace_dir != workspace_dir.resolve()
        ):
            await self.evict(key)
            return None
        entry.in_use = True
        entry.last_used_monotonic = time.monotonic()
        return entry

    def register(self, key: tuple[str, str], entry: _PooledAcpSession) -> None:
        entry.in_use = True
        entry.last_used_monotonic = time.monotonic()
        self._entries[key] = entry

    async def release(
        self,
        key: tuple[str, str],
        entry: _PooledAcpSession,
        *,
        healthy: bool = True,
    ) -> None:
        if not healthy or entry.proc.returncode is not None:
            await self.evict(key)
            return
        entry.in_use = False
        entry.last_used_monotonic = time.monotonic()

    async def evict(self, key: tuple[str, str], *, grace_seconds: float = 1.5) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            await terminate_process_group(entry.proc, grace_seconds=grace_seconds)

    async def close_all(self, *, grace_seconds: float = 1.0) -> None:
        keys = list(self._entries.keys())
        for key in keys:
            await self.evict(key, grace_seconds=grace_seconds)


def _normalize_acp_workspace_rel_path(workspace: SessionWorkspace, raw_path: str) -> str:
    """Convert an ACP path (workspace-relative or absolute inside workspace) into a safe relative path."""
    cleaned = str(raw_path or "").strip()
    if not cleaned:
        raise HarnessRuntimeError("文件路径不能为空", "workspace_path_denied", 403)
    if "\x00" in cleaned:
        raise HarnessRuntimeError("路径非法", "workspace_path_denied", 403)

    trusted_root = workspace.root.resolve(strict=True)
    # Reject explicit `..` components anywhere before resolving.
    if ".." in cleaned.replace("\\", "/").split("/"):
        raise HarnessRuntimeError("路径穿越被拒绝", "workspace_path_denied", 403)

    candidate = Path(cleaned)
    if candidate.is_absolute():
        # Check whether the absolute path is inside trusted_root (supporting macOS /var -> /private/var).
        try:
            rel = candidate.relative_to(trusted_root)
            return rel.as_posix()
        except ValueError:
            pass
        try:
            rel = candidate.relative_to(workspace.root)
            return rel.as_posix()
        except ValueError:
            pass
        # Check parent symlink resolution only for root prefix match (still validated by resolve_safe_path).
        try:
            resolved = candidate.resolve(strict=False)
            if resolved.is_relative_to(trusted_root) and resolved != trusted_root:
                return resolved.relative_to(trusted_root).as_posix()
        except OSError:
            pass
        raise HarnessRuntimeError("禁止访问会话工作区之外的路径", "workspace_path_denied", 403)
    return cleaned


def _extract_content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"]
        if isinstance(content.get("content"), (str, dict, list)):
            return _extract_content_text(content["content"])
        return ""
    if isinstance(content, list):
        return "".join(_extract_content_text(item) for item in content)
    return ""


def _evaluate_permission(
    params: dict[str, Any],
    *,
    workspace: SessionWorkspace,
    policy: ModePermissionPolicy,
) -> tuple[bool, str]:
    """Enforce RWB workspace isolation & mode-tiered permissions for ACP `session/request_permission`."""
    tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    kind = str(tool_call.get("kind") or params.get("kind") or "").strip().lower()
    title = str(tool_call.get("title") or "").strip()
    raw_input = tool_call.get("rawInput") if isinstance(tool_call.get("rawInput"), dict) else {}
    locations = tool_call.get("locations") if isinstance(tool_call.get("locations"), list) else []

    # Check any declared file locations or path arguments against workspace boundary.
    candidate_paths: list[str] = []
    for loc in locations:
        if isinstance(loc, dict) and isinstance(loc.get("path"), str):
            candidate_paths.append(loc["path"])
    for key in ("path", "file_path", "filePath", "target", "cwd", "directory"):
        val = raw_input.get(key)
        if isinstance(val, str) and val.strip():
            candidate_paths.append(val.strip())

    for path_str in candidate_paths:
        try:
            rel = _normalize_acp_workspace_rel_path(workspace, path_str)
            workspace.resolve_safe_path(rel, must_exist=False)
        except HarnessRuntimeError:
            return False, "path_outside_workspace"

    # Check command strings for destructive host operations or out-of-workspace escapes.
    cmd_str = str(raw_input.get("command") or raw_input.get("cmd") or title or "")
    if _DESTRUCTIVE_CMD_RE.search(cmd_str):
        return False, "destructive_host_command"
    if any(
        needle in cmd_str
        for needle in ("/etc/passwd", "/etc/shadow", "~/.ssh", ".research-workbench")
    ):
        return False, "sensitive_host_path"

    # Mode-tiered write/execute enforcement.
    is_write_or_exec = kind in {"edit", "write", "delete", "move", "execute", "bash", "shell"}
    if is_write_or_exec and not policy.allow_write_artifacts:
        return False, "readonly_quick_mode"

    return True, "allowed_in_workspace"


def _select_permission_outcome(params: dict[str, Any], *, allowed: bool) -> dict[str, Any]:
    options = params.get("options") if isinstance(params.get("options"), list) else []
    target_prefix = "allow" if allowed else "reject"
    for opt in options:
        if not isinstance(opt, dict):
            continue
        opt_kind = str(opt.get("kind") or "").strip().lower()
        opt_id = opt.get("optionId") or opt.get("id")
        if opt_id and opt_kind.startswith(target_prefix):
            return {"outcome": "selected", "optionId": str(opt_id)}
    if allowed and options and isinstance(options[0], dict):
        first_id = options[0].get("optionId") or options[0].get("id")
        if first_id:
            return {"outcome": "selected", "optionId": str(first_id)}
    return {"outcome": "cancelled"}


class AcpAdapter(HarnessAdapter):
    """Standard JSON-RPC 2.0 over stdio ACP adapter with persistent process pooling."""

    adapter_type = "acp"
    supports_native_resume = True

    def __init__(self, *, pool: AcpProcessPool | None = None) -> None:
        super().__init__()
        self._pool = pool
        self._active_pool_key: tuple[str, str] | None = None
        self._active_acp_session_id: str | None = None
        self._cancel_sent: bool = False
        self._cancel_event: asyncio.Event = asyncio.Event()
        self._turn_done_event: asyncio.Event = asyncio.Event()

    def build_command(self, ctx: AdapterContext) -> list[str]:
        binary = resolve_binary(
            ctx.acp_command or ctx.command,
            fallback_executable=ctx.resolved_acp_command or ctx.executable_path,
        )
        if not binary:
            raise AcpHandshakeError(
                f"未检测到 ACP 可执行文件：{ctx.acp_command or ctx.command or ctx.harness_id}",
                "acp_binary_missing",
                503,
            )
        return [binary, *list(ctx.acp_args or [])]

    async def _send_json(self, proc: asyncio.subprocess.Process, message: dict[str, Any]) -> None:
        if proc.stdin is None or proc.returncode is not None:
            raise AcpHandshakeError("ACP 进程标准输入不可用", "acp_pipe_closed", 503)
        raw = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        proc.stdin.write(raw)
        await proc.stdin.drain()

    async def _handle_client_request(
        self,
        proc: asyncio.subprocess.Process,
        msg: dict[str, Any],
        *,
        ctx: AdapterContext,
        workspace: SessionWorkspace,
    ) -> list[AdapterEvent]:
        req_id = msg.get("id")
        method = str(msg.get("method") or "")
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        emitted: list[AdapterEvent] = []

        if method == "fs/read_text_file":
            raw_path = str(params.get("path") or "")
            try:
                rel = _normalize_acp_workspace_rel_path(workspace, raw_path)
                target = workspace.resolve_safe_path(rel, must_exist=True)
                text = target.read_text(encoding="utf-8", errors="replace")
                line = params.get("line")
                limit = params.get("limit")
                if isinstance(line, int) and line >= 1:
                    lines = text.splitlines(keepends=True)
                    start = line - 1
                    end = start + limit if isinstance(limit, int) and limit > 0 else None
                    text = "".join(lines[start:end])
                await self._send_json(
                    proc, {"jsonrpc": "2.0", "id": req_id, "result": {"content": text}}
                )
            except HarnessRuntimeError as exc:
                log.warning(
                    "fingpt_acp_fs_read_denied",
                    session_id=ctx.session_id,
                    code=exc.code,
                )
                await self._send_json(
                    proc,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": ACP_ACCESS_DENIED_ERROR_CODE, "message": str(exc)},
                    },
                )
            except OSError as exc:
                await self._send_json(
                    proc,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32002, "message": f"Read failed: {type(exc).__name__}"},
                    },
                )
            return emitted

        if method == "fs/write_text_file":
            if not ctx.policy.allow_write_artifacts:
                log.warning("fingpt_acp_fs_write_denied_quick_mode", session_id=ctx.session_id)
                await self._send_json(
                    proc,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {
                            "code": ACP_ACCESS_DENIED_ERROR_CODE,
                            "message": "Write denied in quick read-only mode",
                        },
                    },
                )
                return emitted
            raw_path = str(params.get("path") or "")
            content = str(params.get("content") or "")
            try:
                rel = _normalize_acp_workspace_rel_path(workspace, raw_path)
                target = workspace.resolve_safe_path(rel, must_exist=False)
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                # Re-validate after creating parent directories to guarantee zero symlink races.
                target = workspace.resolve_safe_path(rel, must_exist=False)
                target.write_text(content, encoding="utf-8")
                with contextlib.suppress(OSError):
                    os.chmod(target, 0o600)
                emitted.append(AdapterEvent("workspace_file_hint", {"path": rel, "op": "updated"}))
                await self._send_json(proc, {"jsonrpc": "2.0", "id": req_id, "result": {}})
            except HarnessRuntimeError as exc:
                log.warning(
                    "fingpt_acp_fs_write_denied",
                    session_id=ctx.session_id,
                    code=exc.code,
                )
                await self._send_json(
                    proc,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": ACP_ACCESS_DENIED_ERROR_CODE, "message": str(exc)},
                    },
                )
            except OSError as exc:
                await self._send_json(
                    proc,
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32002, "message": f"Write failed: {type(exc).__name__}"},
                    },
                )
            return emitted

        if method == "session/request_permission":
            allowed, reason = _evaluate_permission(params, workspace=workspace, policy=ctx.policy)
            outcome = _select_permission_outcome(params, allowed=allowed)
            if not allowed:
                log.warning(
                    "fingpt_acp_permission_denied",
                    session_id=ctx.session_id,
                    reason=reason,
                )
            await self._send_json(
                proc,
                {"jsonrpc": "2.0", "id": req_id, "result": {"outcome": outcome}},
            )
            return emitted

        await self._send_json(
            proc,
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": ACP_METHOD_NOT_FOUND_CODE,
                    "message": f"Unsupported client method: {method}",
                },
            },
        )
        return emitted

    def _parse_session_update(
        self,
        params: dict[str, Any],
        *,
        tool_meta: dict[str, dict[str, Any]],
    ) -> list[AdapterEvent]:
        events: list[AdapterEvent] = []
        update = params.get("update") if isinstance(params.get("update"), dict) else params
        kind = (
            str(update.get("sessionUpdate") or update.get("type") or update.get("kind") or "")
            .strip()
            .lower()
        )

        if kind in {"agent_narration_chunk", "narration", "commentary", "progress"}:
            text = _extract_content_text(update.get("content") or update.get("text"))
            if text.strip():
                events.append(AdapterEvent("narration", {"text": text}))
            return events

        if kind == "agent_message_chunk":
            text = _extract_content_text(update.get("content") or update.get("text"))
            phase = str(update.get("phase") or "").strip().lower()
            if text:
                if phase in {"commentary", "narration", "preamble", "progress"}:
                    events.append(AdapterEvent("narration", {"text": text}))
                else:
                    events.append(AdapterEvent("answer_delta", {"text": text}))
            return events

        if kind == "agent_thought_chunk":
            text = _extract_content_text(update.get("content") or update.get("text"))
            if text:
                events.append(
                    AdapterEvent(
                        "thinking_delta",
                        {"id": "acp-thinking", "title": "思考过程", "text": text},
                    )
                )
            return events

        if kind == "plan":
            entries = update.get("entries") or update.get("items") or update.get("todos") or []
            events.append(AdapterEvent("plan", {"items": entries}))
            return events

        if kind in {"tool_call", "tool_call_update"}:
            call_id = str(
                update.get("toolCallId") or update.get("id") or f"acp-call-{len(tool_meta) + 1}"
            )
            prev = tool_meta.get(call_id, {})
            tool_name = str(
                update.get("toolName")
                or update.get("name")
                or prev.get("tool_name")
                or update.get("title")
                or update.get("kind")
                or "tool"
            )
            title = str(update.get("title") or prev.get("title") or tool_name)
            args = (
                update["rawInput"]
                if "rawInput" in update
                else update.get("arguments", prev.get("arguments"))
            )
            tool_meta[call_id] = {"tool_name": tool_name, "title": title, "arguments": args}

            status_raw = str(
                update.get("status") or ("running" if kind == "tool_call" else "")
            ).lower()
            is_done = status_raw in {"completed", "failed", "error", "done", "cancelled"}
            if kind == "tool_call" and not is_done:
                events.append(
                    AdapterEvent(
                        "tool_call",
                        {
                            "call_id": call_id,
                            "tool_name": tool_name,
                            "title": title,
                            "arguments": args,
                            "status": "running",
                        },
                    )
                )
            else:
                raw_out = (
                    update["rawOutput"]
                    if "rawOutput" in update
                    else (
                        update["result"]
                        if "result" in update
                        else _extract_content_text(update.get("content"))
                    )
                )
                events.append(
                    AdapterEvent(
                        "tool_result",
                        {
                            "call_id": call_id,
                            "tool_name": tool_name,
                            "title": title,
                            "arguments": args,
                            "result": raw_out,
                            "status": (
                                "failed" if status_raw in {"failed", "error"} else "completed"
                            ),
                            "duration_ms": update.get("durationMs") or update.get("duration_ms"),
                        },
                    )
                )
                for loc in update.get("locations") or []:
                    if isinstance(loc, dict) and isinstance(loc.get("path"), str):
                        events.append(
                            AdapterEvent(
                                "workspace_file_hint",
                                {"path": loc["path"], "op": "updated"},
                            )
                        )
            return events

        if kind == "usage_update" or isinstance(update.get("usage"), dict):
            usage_payload = update.get("usage") if isinstance(update.get("usage"), dict) else update
            usage_ev = usage_event_if_present(usage_payload)
            if usage_ev:
                events.append(usage_ev)
            return events

        if kind in {"source", "citation", "web_search"}:
            url = sanitize_url(update.get("url") or update.get("href"))
            events.append(
                AdapterEvent(
                    "source",
                    {
                        "source_kind": str(
                            update.get("source_kind")
                            or (
                                "datahub"
                                if update.get("dataset_id")
                                else "web" if url else "document"
                            )
                        ),
                        "title": str(update.get("title") or url or "来源"),
                        "provider": str(update.get("provider") or "ACP"),
                        "dataset_id": update.get("dataset_id"),
                        "as_of": update.get("as_of"),
                        "url": url,
                        "accessed_at": utc_now_iso() if url else None,
                        "excerpt": update.get("excerpt") or update.get("snippet"),
                    },
                )
            )
        return events

    async def _rpc_call(
        self,
        proc: asyncio.subprocess.Process,
        req_id: int,
        method: str,
        params: dict[str, Any],
        *,
        ctx: AdapterContext,
        workspace: SessionWorkspace,
        timeout: float,
    ) -> dict[str, Any]:
        assert proc.stdout is not None
        await self._send_json(
            proc,
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
        )
        deadline = time.monotonic() + timeout
        while True:
            remaining = max(0.05, deadline - time.monotonic())
            raw_line = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
            if not raw_line:
                raise AcpHandshakeError(
                    f"ACP 进程在 `{method}` 期间提前关闭",
                    "acp_eof",
                    503,
                )
            text = raw_line.decode("utf-8", errors="replace").strip()
            if not text or text[0] != "{":
                continue
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            if msg.get("id") == req_id and "method" not in msg:
                return msg
            if "id" in msg and "method" in msg:
                await self._handle_client_request(proc, msg, ctx=ctx, workspace=workspace)

    def _build_mcp_servers(self, ctx: AdapterContext) -> list[dict[str, Any]]:
        if ctx.mcp_config is None or not ctx.mcp_config.enabled:
            return []
        headers = [{"name": k, "value": v} for k, v in ctx.mcp_config.headers.items()]
        token = ctx.mcp_config.env.get("RWB_MCP_HARNESS_TOKEN")
        if token:
            headers.append({"name": "Authorization", "value": f"Bearer {token}"})
        return [
            {
                "name": ctx.mcp_config.server_name,
                "type": "http",
                "url": ctx.mcp_config.url,
                "headers": headers,
            }
        ]

    async def stop(self, *, grace_seconds: float = DEFAULT_STOP_GRACE_SECONDS) -> None:
        self._cancel_event.set()
        proc = self._active_proc
        acp_sid = self._active_acp_session_id
        if proc is not None and proc.returncode is None and acp_sid and not self._cancel_sent:
            self._cancel_sent = True
            with contextlib.suppress(Exception):
                await self._send_json(
                    proc,
                    {
                        "jsonrpc": "2.0",
                        "method": "session/cancel",
                        "params": {"sessionId": acp_sid},
                    },
                )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(
                    self._turn_done_event.wait(),
                    timeout=max(0.15, grace_seconds),
                )

        if proc is not None and proc.returncode is None and not self._turn_done_event.is_set():
            if self._pool is not None and self._active_pool_key is not None:
                await self._pool.evict(self._active_pool_key, grace_seconds=grace_seconds)
            else:
                await terminate_process_group(proc, grace_seconds=grace_seconds)

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        argv = self.build_command(ctx)
        command_key = tuple(argv)
        pool_key = (ctx.session_id, ctx.harness_id)
        workspace = SessionWorkspace(ctx.session_id, ctx.workspace_dir.parent)
        self._cancel_sent = False
        self._cancel_event.clear()
        self._turn_done_event.clear()
        self._active_pool_key = pool_key

        pooled: _PooledAcpSession | None = None
        reused_process = False
        healthy = True

        if self._pool is not None:
            pooled = await self._pool.acquire(
                pool_key,
                command_key=command_key,
                workspace_dir=ctx.workspace_dir,
            )
            if pooled is not None:
                reused_process = True

        if pooled is None:
            try:
                proc = await spawn_isolated_process(
                    argv,
                    cwd=ctx.workspace_dir,
                    env=build_child_env(ctx),
                )
            except HarnessRuntimeError as exc:
                raise AcpHandshakeError(str(exc), exc.code, exc.status) from exc

            self._active_proc = proc
            handshake_timeout = min(ctx.timeout_seconds, ACP_HANDSHAKE_TIMEOUT_SECONDS)
            try:
                init_resp = await self._rpc_call(
                    proc,
                    1,
                    "initialize",
                    {
                        "protocolVersion": ACP_PROTOCOL_VERSION,
                        "clientCapabilities": {
                            "fs": {"readTextFile": True, "writeTextFile": True},
                            "terminal": False,
                        },
                        "clientInfo": ACP_CLIENT_INFO,
                    },
                    ctx=ctx,
                    workspace=workspace,
                    timeout=handshake_timeout,
                )
                if "error" in init_resp:
                    err_msg = (
                        init_resp["error"].get("message")
                        if isinstance(init_resp["error"], dict)
                        else str(init_resp["error"])
                    )
                    raise AcpHandshakeError(f"ACP initialize 失败：{err_msg}")

                mcp_servers = self._build_mcp_servers(ctx)
                next_req_id = 3
                new_resp = await self._rpc_call(
                    proc,
                    2,
                    "session/new",
                    {
                        "cwd": str(ctx.workspace_dir),
                        "mcpServers": mcp_servers,
                    },
                    ctx=ctx,
                    workspace=workspace,
                    timeout=handshake_timeout,
                )
                if "error" in new_resp and mcp_servers:
                    # Some ACP servers (e.g. agy acp) reject HTTP mcpServers schema; retry cleanly without mcpServers.
                    log.warning(
                        "fingpt_acp_session_new_mcp_fallback",
                        harness_id=ctx.harness_id,
                        error=new_resp.get("error"),
                    )
                    new_resp = await self._rpc_call(
                        proc,
                        3,
                        "session/new",
                        {
                            "cwd": str(ctx.workspace_dir),
                            "mcpServers": [],
                        },
                        ctx=ctx,
                        workspace=workspace,
                        timeout=handshake_timeout,
                    )
                    next_req_id = 4
                if "error" in new_resp:
                    err_msg = (
                        new_resp["error"].get("message")
                        if isinstance(new_resp["error"], dict)
                        else str(new_resp["error"])
                    )
                    raise AcpHandshakeError(f"ACP session/new 失败：{err_msg}")
                result = new_resp.get("result") if isinstance(new_resp.get("result"), dict) else {}
                acp_sid = str(result.get("sessionId") or result.get("session_id") or "").strip()
                if not acp_sid:
                    raise AcpHandshakeError("ACP session/new 未返回有效的 sessionId")

                pooled = _PooledAcpSession(
                    proc=proc,
                    acp_session_id=acp_sid,
                    workspace_dir=ctx.workspace_dir.resolve(),
                    command_key=command_key,
                    next_req_id=next_req_id,
                    last_used_monotonic=time.monotonic(),
                    in_use=True,
                )
                if self._pool is not None:
                    self._pool.register(pool_key, pooled)
            except Exception as exc:
                await terminate_process_group(proc, grace_seconds=1.0)
                self._active_proc = None
                if isinstance(exc, AcpHandshakeError):
                    raise
                raise AcpHandshakeError(
                    f"ACP 握手失败：{type(exc).__name__}",
                    "acp_handshake_failed",
                    503,
                ) from exc

        assert pooled is not None
        proc = pooled.proc
        self._active_proc = proc
        self._active_acp_session_id = pooled.acp_session_id
        tool_meta: dict[str, dict[str, Any]] = {}

        try:
            yield AdapterEvent(
                "native_session",
                {"session_id": pooled.acp_session_id, "reused_process": reused_process},
            )

            # Optional model & reasoning_effort configuration (ignore -32601 / unsupported).
            if ctx.model:
                with contextlib.suppress(TimeoutError, AcpHandshakeError, OSError):
                    resp = await self._rpc_call(
                        proc,
                        pooled.next_id(),
                        "session/set_model",
                        {"sessionId": pooled.acp_session_id, "modelId": ctx.model},
                        ctx=ctx,
                        workspace=workspace,
                        timeout=10.0,
                    )
                    if "error" in resp:
                        log.debug(
                            "fingpt_acp_set_model_ignored",
                            harness_id=ctx.harness_id,
                            error=resp["error"],
                        )

            if ctx.reasoning_effort:
                with contextlib.suppress(TimeoutError, AcpHandshakeError, OSError):
                    resp = await self._rpc_call(
                        proc,
                        pooled.next_id(),
                        "session/set_config_option",
                        {
                            "sessionId": pooled.acp_session_id,
                            "configId": "reasoning_effort",
                            "value": ctx.reasoning_effort,
                        },
                        ctx=ctx,
                        workspace=workspace,
                        timeout=10.0,
                    )
                    if "error" in resp:
                        log.debug(
                            "fingpt_acp_set_reasoning_ignored",
                            harness_id=ctx.harness_id,
                            error=resp["error"],
                        )

            prompt_text = (
                ctx.prompt
                if reused_process or not ctx.system_instructions
                else f"{ctx.system_instructions}\n\n---\n用户研究请求：\n{ctx.prompt}"
            )
            prompt_req_id = pooled.next_id()
            await self._send_json(
                proc,
                {
                    "jsonrpc": "2.0",
                    "id": prompt_req_id,
                    "method": "session/prompt",
                    "params": {
                        "sessionId": pooled.acp_session_id,
                        "prompt": [{"type": "text", "text": prompt_text}],
                    },
                },
            )

            assert proc.stdout is not None
            while True:
                raw_line = await asyncio.wait_for(
                    proc.stdout.readline(),
                    timeout=ctx.timeout_seconds,
                )
                if not raw_line:
                    healthy = False
                    if not self._cancel_event.is_set():
                        stderr_tail = await read_stderr_tail(proc)
                        yield make_cli_error_event(
                            stderr_tail or "ACP 进程在回答完成前退出",
                            harness_name=ctx.harness_name or "ACP",
                        )
                    break

                line = raw_line.decode("utf-8", errors="replace").strip()
                if not line or line[0] != "{":
                    continue
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue

                # 1) Response matching our session/prompt request
                if msg.get("id") == prompt_req_id and "method" not in msg:
                    if "error" in msg:
                        err = msg["error"]
                        err_text = err.get("message") if isinstance(err, dict) else str(err)
                        if not self._cancel_event.is_set():
                            yield make_cli_error_event(
                                str(err_text),
                                harness_name=ctx.harness_name or "ACP",
                            )
                    else:
                        result = msg.get("result") if isinstance(msg.get("result"), dict) else {}
                        raw_usage = (
                            result.get("usage")
                            or result.get("tokenUsage")
                            or (
                                result.get("_meta", {}).get("usage")
                                if isinstance(result.get("_meta"), dict)
                                else None
                            )
                        )
                        usage_ev = usage_event_if_present(raw_usage)
                        if usage_ev:
                            yield usage_ev
                        final_text = _extract_content_text(
                            result.get("text") or result.get("content") or ""
                        )
                        if final_text:
                            yield AdapterEvent("answer_final", {"text": final_text})
                    break

                # 2) Bidirectional server -> client JSON-RPC request
                if "id" in msg and "method" in msg:
                    for ev in await self._handle_client_request(
                        proc, msg, ctx=ctx, workspace=workspace
                    ):
                        yield ev
                    continue

                # 3) Streaming notification (`session/update`)
                method = str(msg.get("method") or "")
                params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
                if method == "session/update":
                    for ev in self._parse_session_update(params, tool_meta=tool_meta):
                        yield ev
        except asyncio.CancelledError:
            healthy = False
            raise
        except TimeoutError:
            healthy = False
            yield make_cli_error_event(
                "timeout: ACP 响应超时",
                harness_name=ctx.harness_name or "ACP",
            )
        finally:
            self._turn_done_event.set()
            if self._cancel_event.is_set():
                healthy = False
            if self._pool is not None:
                await self._pool.release(pool_key, pooled, healthy=healthy)
            elif not healthy:
                await terminate_process_group(proc, grace_seconds=ctx.stop_grace_seconds)
            else:
                await terminate_process_group(proc, grace_seconds=1.0)
            self._active_proc = None
            self._active_acp_session_id = None
            self._active_pool_key = None
