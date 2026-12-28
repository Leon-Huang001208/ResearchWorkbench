"""Claude Code CLI streaming adapter (`claude -p --output-format stream-json --verbose`)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Any

from core.observability import get_logger

from ..events import AdapterEvent, HarnessRuntimeError
from .base import (
    AdapterContext,
    HarnessAdapter,
    build_child_env,
    make_cli_error_event,
    parse_json_line,
    read_stderr_tail,
    resolve_binary,
    spawn_isolated_process,
    terminate_process_group,
    usage_event_if_present,
)

log = get_logger(__name__)


class ClaudeCodeAdapter(HarnessAdapter):
    """Streaming adapter for Anthropic Claude Code CLI (`claude -p --output-format stream-json`)."""

    adapter_type = "claude_code"
    supports_native_resume = True

    def build_command(self, ctx: AdapterContext) -> list[str]:
        binary = resolve_binary(ctx.command or "claude", fallback_executable=ctx.executable_path)
        if not binary:
            raise HarnessRuntimeError(
                "未检测到 Claude Code CLI（claude），请在设置中检查安装路径",
                "harness_binary_missing",
                503,
            )

        argv = [
            binary,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--disallowedTools",
            "Agent,Task",
        ]
        if ctx.model:
            argv.extend(["--model", ctx.model])
        if ctx.reasoning_effort:
            argv.extend(["--effort", ctx.reasoning_effort])
        if ctx.policy.claude_permission_mode:
            argv.extend(["--permission-mode", ctx.policy.claude_permission_mode])
        if ctx.mcp_config and ctx.mcp_config.config_path is not None:
            argv.extend(["--mcp-config", str(ctx.mcp_config.config_path)])
        if ctx.resume_session_id:
            argv.extend(["--resume", ctx.resume_session_id])
        elif ctx.system_instructions:
            argv.extend(["--append-system-prompt", ctx.system_instructions])
        return argv

    def parse_event(
        self,
        payload: dict[str, Any],
        *,
        tool_calls_by_id: dict[str, dict[str, Any]],
        saw_deltas: list[bool],
    ) -> list[AdapterEvent]:
        events: list[AdapterEvent] = []
        etype = str(payload.get("type") or "").strip()

        if etype == "system":
            session_id = payload.get("session_id")
            if isinstance(session_id, str) and session_id.strip():
                events.append(AdapterEvent("native_session", {"session_id": session_id.strip()}))
            return events

        if etype == "stream_event":
            inner = payload.get("event")
            if isinstance(inner, dict) and inner.get("type") == "content_block_delta":
                delta = inner.get("delta") or {}
                if delta.get("type") == "text_delta" and isinstance(delta.get("text"), str):
                    saw_deltas[0] = True
                    events.append(AdapterEvent("answer_delta", {"text": delta["text"]}))
                elif delta.get("type") == "thinking_delta" and isinstance(
                    delta.get("thinking"), str
                ):
                    events.append(
                        AdapterEvent(
                            "thinking_delta",
                            {
                                "id": "claude-thinking",
                                "title": "思考过程",
                                "text": delta["thinking"],
                            },
                        )
                    )
            return events

        if etype in {"narration", "commentary"}:
            text = str(payload.get("text") or payload.get("content") or "")
            if text.strip():
                events.append(AdapterEvent("narration", {"text": text}))
            return events

        if etype == "assistant":
            message = payload.get("message")
            if not isinstance(message, dict):
                return events
            if message.get("usage"):
                usage_ev = usage_event_if_present(message["usage"])
                if usage_ev:
                    events.append(usage_ev)
            content = message.get("content")
            if isinstance(content, list):
                has_tool_use = any(
                    isinstance(b, dict) and str(b.get("type") or "") == "tool_use" for b in content
                )
                for idx, block in enumerate(content):
                    if not isinstance(block, dict):
                        continue
                    btype = str(block.get("type") or "")
                    if btype == "thinking":
                        text = str(block.get("thinking") or block.get("text") or "")
                        if text:
                            events.append(
                                AdapterEvent(
                                    "thinking",
                                    {
                                        "id": f"claude-thinking-{idx}",
                                        "title": "思考过程",
                                        "text": text,
                                        "status": "completed",
                                    },
                                )
                            )
                    elif btype == "text":
                        text = str(block.get("text") or "")
                        if text:
                            if has_tool_use:
                                events.append(AdapterEvent("narration", {"text": text}))
                            elif not saw_deltas[0]:
                                events.append(AdapterEvent("answer_delta", {"text": text}))
                    elif btype == "tool_use":
                        call_id = str(block.get("id") or f"claude-tool-{idx}")
                        name = str(block.get("name") or "tool")
                        inp = block.get("input") if isinstance(block.get("input"), dict) else {}
                        tool_calls_by_id[call_id] = {"name": name, "arguments": inp}
                        if name in {"TodoWrite", "todo_write", "update_plan"}:
                            todos = inp.get("todos") or inp.get("items") or []
                            events.append(AdapterEvent("plan", {"items": todos}))
                        else:
                            events.append(
                                AdapterEvent(
                                    "tool_call",
                                    {
                                        "call_id": call_id,
                                        "tool_name": name,
                                        "title": name,
                                        "arguments": inp,
                                        "status": "running",
                                    },
                                )
                            )
                if has_tool_use:
                    saw_deltas[0] = False
            return events

        if etype == "user":
            message = payload.get("message")
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_result":
                        continue
                    call_id = str(block.get("tool_use_id") or "")
                    call_info = tool_calls_by_id.get(call_id, {})
                    tool_name = str(call_info.get("name") or "tool")
                    if tool_name in {"TodoWrite", "todo_write", "update_plan"}:
                        continue
                    is_error = bool(block.get("is_error"))
                    raw_content = block.get("content")
                    if isinstance(raw_content, list):
                        text_parts = [
                            str(part.get("text", ""))
                            for part in raw_content
                            if isinstance(part, dict) and part.get("type") == "text"
                        ]
                        result_val: Any = "\n".join(text_parts) if text_parts else raw_content
                    else:
                        result_val = raw_content
                    events.append(
                        AdapterEvent(
                            "tool_result",
                            {
                                "call_id": call_id or f"result-{tool_name}",
                                "tool_name": tool_name,
                                "title": tool_name,
                                "arguments": call_info.get("arguments"),
                                "result": result_val,
                                "status": "failed" if is_error else "completed",
                            },
                        )
                    )
            return events

        if etype == "result":
            session_id = payload.get("session_id")
            if isinstance(session_id, str) and session_id.strip():
                events.append(AdapterEvent("native_session", {"session_id": session_id.strip()}))
            usage_ev = usage_event_if_present(payload.get("usage"))
            if usage_ev:
                events.append(usage_ev)
            if payload.get("is_error"):
                events.append(
                    make_cli_error_event(
                        str(payload.get("result") or ""),
                        harness_name="Claude Code",
                    )
                )
            elif isinstance(payload.get("result"), str) and payload["result"].strip():
                events.append(AdapterEvent("answer_final", {"text": payload["result"]}))
            return events

        if etype == "error":
            err = payload.get("error")
            msg = (
                err.get("message")
                if isinstance(err, dict)
                else str(payload.get("message") or err or "")
            )
            events.append(make_cli_error_event(str(msg), harness_name="Claude Code"))
        return events

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        argv = self.build_command(ctx)
        env = build_child_env(ctx)
        proc = await spawn_isolated_process(argv, cwd=ctx.workspace_dir, env=env)
        self._active_proc = proc
        tool_calls_by_id: dict[str, dict[str, Any]] = {}
        saw_deltas = [False]
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(ctx.prompt.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()
            with contextlib.suppress(Exception):
                await proc.stdin.wait_closed()

            while True:
                raw_line = await asyncio.wait_for(
                    proc.stdout.readline(),
                    timeout=ctx.timeout_seconds,
                )
                if not raw_line:
                    break
                parsed = parse_json_line(raw_line)
                if parsed is None:
                    continue
                for ev in self.parse_event(
                    parsed,
                    tool_calls_by_id=tool_calls_by_id,
                    saw_deltas=saw_deltas,
                ):
                    yield ev

            rc = await proc.wait()
            if rc != 0:
                stderr_tail = await read_stderr_tail(proc)
                log.warning("fingpt_claude_nonzero_exit", returncode=rc)
                yield make_cli_error_event(
                    stderr_tail,
                    harness_name=ctx.harness_name or "Claude Code",
                    returncode=rc,
                )
        finally:
            await terminate_process_group(proc, grace_seconds=ctx.stop_grace_seconds)
            self._active_proc = None
