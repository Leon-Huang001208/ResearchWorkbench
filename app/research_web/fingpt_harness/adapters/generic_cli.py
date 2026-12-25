"""Generic extensible CLI streaming adapter (OpenCode, OpenClaw, Hermes, custom local_cli)."""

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
    parse_json_line,
    read_stderr_tail,
    resolve_binary,
    spawn_isolated_process,
    terminate_process_group,
    usage_event_if_present,
)

log = get_logger(__name__)


class GenericCLIAdapter(HarnessAdapter):
    """Fallback adapter for extensible/custom local CLIs supporting JSONL or plain-text streaming."""

    adapter_type = "generic_cli"
    supports_native_resume = False

    def build_command(self, ctx: AdapterContext) -> tuple[list[str], bool]:
        binary = resolve_binary(ctx.command, fallback_executable=ctx.executable_path)
        if not binary:
            raise HarnessRuntimeError(
                f"未检测到外部 CLI 可执行文件：{ctx.command or ctx.harness_id}",
                "harness_binary_missing",
                503,
            )

        composed = (
            f"{ctx.system_instructions}\n\n---\n用户研究请求：\n{ctx.prompt}"
            if ctx.system_instructions
            else ctx.prompt
        )
        argv = [binary]
        used_arg_prompt = False
        for arg in ctx.args:
            if "{prompt}" in arg:
                argv.append(arg.replace("{prompt}", composed))
                used_arg_prompt = True
            else:
                argv.append(arg)
        if ctx.model and ctx.model_flag:
            argv.extend([ctx.model_flag, ctx.model])
        return argv, (ctx.input_mode == "stdin" or not used_arg_prompt)

    def _parse_json_event(self, payload: dict[str, Any]) -> list[AdapterEvent]:
        events: list[AdapterEvent] = []
        etype = str(payload.get("type") or payload.get("event") or "").strip().lower()
        if payload.get("usage"):
            usage_ev = usage_event_if_present(payload["usage"])
            if usage_ev:
                events.append(usage_ev)
        if etype in {"plan", "todo", "todo_write", "update_plan"}:
            items = payload.get("items") or payload.get("todos") or payload.get("plan") or []
            events.append(AdapterEvent("plan", {"items": items}))
        elif etype in {"thinking", "reasoning"}:
            text = str(payload.get("text") or payload.get("content") or "")
            if text:
                events.append(
                    AdapterEvent(
                        "thinking", {"id": "cli-thinking", "title": "思考过程", "text": text}
                    )
                )
        elif etype in {"tool_call", "tool_use"}:
            name = str(payload.get("tool_name") or payload.get("name") or "tool")
            events.append(
                AdapterEvent(
                    "tool_call",
                    {
                        "call_id": str(
                            payload.get("call_id") or payload.get("id") or f"cli-{name}"
                        ),
                        "tool_name": name,
                        "title": name,
                        "arguments": payload.get("arguments") or payload.get("input"),
                        "status": "running",
                    },
                )
            )
        elif etype == "tool_result":
            name = str(payload.get("tool_name") or payload.get("name") or "tool")
            events.append(
                AdapterEvent(
                    "tool_result",
                    {
                        "call_id": str(
                            payload.get("call_id") or payload.get("id") or f"cli-{name}"
                        ),
                        "tool_name": name,
                        "title": name,
                        "result": payload.get("result") or payload.get("output"),
                        "status": "failed" if payload.get("error") else "completed",
                        "duration_ms": payload.get("duration_ms"),
                    },
                )
            )
        elif etype in {"source", "web_search"}:
            url = sanitize_url(payload.get("url") or payload.get("href"))
            events.append(
                AdapterEvent(
                    "source",
                    {
                        "source_kind": str(
                            payload.get("source_kind") or ("web" if url else "document")
                        ),
                        "title": str(payload.get("title") or url or "来源"),
                        "provider": str(payload.get("provider") or ctx_name(payload)),
                        "dataset_id": payload.get("dataset_id"),
                        "as_of": payload.get("as_of"),
                        "url": url,
                        "accessed_at": utc_now_iso() if url else None,
                        "excerpt": payload.get("excerpt"),
                    },
                )
            )
        elif etype in {"delta", "text", "text_delta", "answer"}:
            text = str(payload.get("text") or payload.get("content") or "")
            if text:
                events.append(AdapterEvent("answer_delta", {"text": text}))
        elif etype in {"final", "result"}:
            text = str(payload.get("text") or payload.get("result") or payload.get("content") or "")
            if text:
                events.append(AdapterEvent("answer_final", {"text": text}))
        elif etype == "error":
            events.append(
                AdapterEvent(
                    "error",
                    {
                        "message": str(
                            payload.get("message") or payload.get("error") or "CLI 执行失败"
                        )[:1000]
                    },
                )
            )
        return events

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        argv, send_stdin = self.build_command(ctx)
        env = build_child_env(ctx)
        proc = await spawn_isolated_process(argv, cwd=ctx.workspace_dir, env=env)
        self._active_proc = proc
        try:
            assert proc.stdin is not None and proc.stdout is not None
            if send_stdin:
                composed = (
                    f"{ctx.system_instructions}\n\n---\n用户研究请求：\n{ctx.prompt}"
                    if ctx.system_instructions
                    else ctx.prompt
                )
                proc.stdin.write(composed.encode("utf-8"))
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
                    for ev in self._parse_json_event(parsed):
                        yield ev
                else:
                    text = raw_line.decode("utf-8", errors="replace")
                    if text:
                        yield AdapterEvent("answer_delta", {"text": text})

            rc = await proc.wait()
            if rc != 0:
                stderr_tail = await read_stderr_tail(proc)
                log.warning("fingpt_generic_cli_nonzero", command=ctx.command, returncode=rc)
                yield AdapterEvent(
                    "error",
                    {"message": stderr_tail or f"外部 CLI 退出码 {rc}"},
                )
        finally:
            await terminate_process_group(proc, grace_seconds=ctx.stop_grace_seconds)
            self._active_proc = None


def ctx_name(payload: dict[str, Any]) -> str:
    return str(payload.get("source") or "External CLI")
