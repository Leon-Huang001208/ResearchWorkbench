"""Antigravity (`agy`) CLI streaming adapter (`agy -p --output-format stream-json`)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from typing import Any

from core.observability import get_logger

from ..events import AdapterEvent, HarnessRuntimeError, sanitize_url, utc_now_iso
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


class AntigravityAdapter(HarnessAdapter):
    """Streaming adapter for Antigravity CLI (`agy -p --output-format stream-json`)."""

    adapter_type = "antigravity"
    supports_native_resume = True

    def build_command(self, ctx: AdapterContext) -> list[str]:
        binary = resolve_binary(ctx.command or "agy", fallback_executable=ctx.executable_path)
        if not binary:
            raise HarnessRuntimeError(
                "未检测到 Antigravity CLI（agy），请在设置中检查安装路径",
                "harness_binary_missing",
                503,
            )

        argv = [
            binary,
            "-p",
            "--output-format",
            "stream-json",
        ]
        if ctx.model:
            argv.extend(["--model", ctx.model])
        if ctx.reasoning_effort and not ctx.model.lower().endswith(
            f"-{ctx.reasoning_effort.lower()}"
        ):
            argv.extend(["--effort", ctx.reasoning_effort])
        if ctx.policy.agy_mode:
            argv.extend(["--mode", ctx.policy.agy_mode])
        if ctx.resume_session_id:
            argv.extend(["--resume", ctx.resume_session_id])
        if ctx.mcp_config and ctx.mcp_config.config_path is not None:
            argv.extend(["--settings", str(ctx.mcp_config.config_path)])
        return argv

    def _compose_stdin_prompt(self, ctx: AdapterContext) -> str:
        if ctx.resume_session_id:
            return ctx.prompt
        if ctx.system_instructions:
            return f"{ctx.system_instructions}\n\n---\n用户研究请求：\n{ctx.prompt}"
        return ctx.prompt

    def parse_event(self, payload: dict[str, Any]) -> list[AdapterEvent]:
        events: list[AdapterEvent] = []
        etype = str(payload.get("type") or payload.get("event") or "").strip().lower()

        session_id = payload.get("conversation_id") or payload.get("session_id")
        if isinstance(session_id, str) and session_id.strip():
            events.append(AdapterEvent("native_session", {"session_id": session_id.strip()}))

        if payload.get("usage"):
            usage_ev = usage_event_if_present(payload.get("usage"))
            if usage_ev:
                events.append(usage_ev)

        if etype in {"plan", "steps", "update_steps", "todo_write", "plan_update"}:
            items = (
                payload.get("steps")
                or payload.get("todos")
                or payload.get("items")
                or payload.get("plan")
                or []
            )
            events.append(AdapterEvent("plan", {"items": items}))
            return events

        if etype in {"thinking", "reasoning", "thought", "thinking_delta", "reasoning_delta"}:
            text = str(
                payload.get("text") or payload.get("content") or payload.get("thinking") or ""
            )
            if text:
                kind = "thinking_delta" if "delta" in etype else "thinking"
                events.append(
                    AdapterEvent(
                        kind,
                        {
                            "id": str(payload.get("id") or "agy-thinking"),
                            "title": str(payload.get("title") or "思考过程"),
                            "text": text,
                            "status": str(payload.get("status") or "completed"),
                        },
                    )
                )
            return events

        if etype in {"tool_call", "tool_use", "tool.start"}:
            name = str(payload.get("tool_name") or payload.get("name") or "tool")
            args = payload.get("arguments") if "arguments" in payload else payload.get("input")
            if name in {"update_steps", "todo_write", "TodoWrite", "update_plan"} and isinstance(
                args, dict
            ):
                events.append(
                    AdapterEvent(
                        "plan",
                        {
                            "items": args.get("steps")
                            or args.get("todos")
                            or args.get("items")
                            or []
                        },
                    )
                )
                return events
            events.append(
                AdapterEvent(
                    "tool_call",
                    {
                        "call_id": str(
                            payload.get("call_id") or payload.get("id") or f"agy-{name}"
                        ),
                        "tool_name": name,
                        "title": str(payload.get("title") or name),
                        "arguments": args,
                        "status": "running",
                    },
                )
            )
            return events

        if etype in {"tool_result", "tool.end", "tool_output"}:
            name = str(payload.get("tool_name") or payload.get("name") or "tool")
            events.append(
                AdapterEvent(
                    "tool_result",
                    {
                        "call_id": str(
                            payload.get("call_id") or payload.get("id") or f"agy-{name}"
                        ),
                        "tool_name": name,
                        "title": str(payload.get("title") or name),
                        "arguments": payload.get("arguments"),
                        "result": (
                            payload.get("result") if "result" in payload else payload.get("output")
                        ),
                        "status": (
                            "failed"
                            if payload.get("is_error") or payload.get("error")
                            else "completed"
                        ),
                        "duration_ms": payload.get("duration_ms"),
                    },
                )
            )
            return events

        if etype in {"web_search", "source", "citation"}:
            url = sanitize_url(payload.get("url") or payload.get("href"))
            if url:
                events.append(
                    AdapterEvent(
                        "source",
                        {
                            "source_kind": str(payload.get("source_kind") or "web"),
                            "title": str(payload.get("title") or url),
                            "provider": str(payload.get("provider") or "外部网页"),
                            "url": url,
                            "accessed_at": str(payload.get("accessed_at") or utc_now_iso()),
                            "excerpt": payload.get("excerpt") or payload.get("snippet"),
                        },
                    )
                )
            elif isinstance(payload.get("results"), list):
                for entry in payload["results"]:
                    if not isinstance(entry, dict):
                        continue
                    entry_url = sanitize_url(entry.get("url") or entry.get("href"))
                    if entry_url:
                        events.append(
                            AdapterEvent(
                                "source",
                                {
                                    "source_kind": "web",
                                    "title": str(entry.get("title") or entry_url),
                                    "provider": str(entry.get("source") or "外部网页"),
                                    "url": entry_url,
                                    "accessed_at": str(entry.get("accessed_at") or utc_now_iso()),
                                    "excerpt": entry.get("snippet") or entry.get("excerpt"),
                                },
                            )
                        )
            return events

        if etype in {"narration", "commentary", "progress", "status_message"}:
            text = str(
                payload.get("text") or payload.get("content") or payload.get("message") or ""
            )
            if text.strip():
                events.append(AdapterEvent("narration", {"text": text}))
            return events

        if etype in {"delta", "text_delta", "text-delta", "assistant_delta", "chunk"}:
            text = str(payload.get("text") or payload.get("delta") or payload.get("content") or "")
            if text:
                events.append(AdapterEvent("answer_delta", {"text": text}))
            return events

        if etype in {"assistant", "message", "result", "final", "turn_end"}:
            phase = str(payload.get("phase") or "").strip().lower()
            is_narration = phase in {"commentary", "narration", "preamble", "progress"}
            text = str(payload.get("text") or payload.get("result") or payload.get("content") or "")
            if not text and isinstance(payload.get("message"), dict):
                msg = payload["message"]
                content = msg.get("content")
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list):
                    if any(
                        isinstance(part, dict)
                        and str(part.get("type") or "") in {"tool_use", "tool_call"}
                        for part in content
                    ):
                        is_narration = True
                    text = "".join(
                        str(part.get("text", ""))
                        for part in content
                        if isinstance(part, dict) and part.get("type") == "text"
                    )
                if msg.get("usage"):
                    usage_ev = usage_event_if_present(msg["usage"])
                    if usage_ev:
                        events.append(usage_ev)
            if text:
                events.append(
                    AdapterEvent("narration" if is_narration else "answer_final", {"text": text})
                )
            return events

        if etype == "error":
            err = payload.get("error")
            msg = (
                err.get("message")
                if isinstance(err, dict)
                else str(payload.get("message") or err or "")
            )
            events.append(make_cli_error_event(str(msg), harness_name="Antigravity"))
        return events

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        argv = self.build_command(ctx)
        env = build_child_env(ctx)
        proc = await spawn_isolated_process(argv, cwd=ctx.workspace_dir, env=env)
        self._active_proc = proc
        try:
            assert proc.stdin is not None and proc.stdout is not None
            proc.stdin.write(self._compose_stdin_prompt(ctx).encode("utf-8"))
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
                if parsed is not None:
                    for ev in self.parse_event(parsed):
                        yield ev
                else:
                    plain = raw_line.decode("utf-8", errors="replace")
                    if plain.strip():
                        yield AdapterEvent("answer_delta", {"text": plain})

            rc = await proc.wait()
            if rc != 0:
                stderr_tail = await read_stderr_tail(proc)
                log.warning("fingpt_agy_nonzero_exit", returncode=rc)
                yield make_cli_error_event(
                    stderr_tail,
                    harness_name=ctx.harness_name or "Antigravity",
                    returncode=rc,
                )
        finally:
            await terminate_process_group(proc, grace_seconds=ctx.stop_grace_seconds)
            self._active_proc = None
