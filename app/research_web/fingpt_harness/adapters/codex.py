"""Codex CLI streaming adapter (`codex exec --json` and `codex exec resume --json`)."""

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


class CodexAdapter(HarnessAdapter):
    """Streaming adapter for OpenAI Codex CLI (`codex exec --json`)."""

    adapter_type = "codex"
    supports_native_resume = True

    def build_command(self, ctx: AdapterContext) -> list[str]:
        binary = resolve_binary(ctx.command or "codex", fallback_executable=ctx.executable_path)
        if not binary:
            raise HarnessRuntimeError(
                "未检测到 Codex CLI（codex），请在设置中检查安装路径",
                "harness_binary_missing",
                503,
            )

        if ctx.resume_session_id:
            argv = [
                binary,
                "exec",
                "resume",
                "--json",
                "--skip-git-repo-check",
                "--web-search",
                "live",
                "--disable",
                "multi_agent",
                "-c",
                "features.multi_agent=false",
            ]
            if ctx.model:
                argv.extend(["-m", ctx.model])
            if ctx.reasoning_effort:
                argv.extend(["-c", f'model_reasoning_effort="{ctx.reasoning_effort}"'])
            if ctx.mcp_config and ctx.mcp_config.codex_config_args:
                argv.extend(ctx.mcp_config.codex_config_args)
            argv.extend([ctx.resume_session_id, "-"])
            return argv

        argv = [
            binary,
            "exec",
            "--json",
            "--skip-git-repo-check",
            "--web-search",
            "live",
            "--disable",
            "multi_agent",
            "-c",
            "features.multi_agent=false",
            "-s",
            ctx.policy.codex_sandbox,
            "-C",
            str(ctx.workspace_dir),
        ]
        if ctx.model:
            argv.extend(["-m", ctx.model])
        if ctx.reasoning_effort:
            argv.extend(["-c", f'model_reasoning_effort="{ctx.reasoning_effort}"'])
        if ctx.mcp_config and ctx.mcp_config.codex_config_args:
            argv.extend(ctx.mcp_config.codex_config_args)
        argv.append("-")
        return argv

    def _compose_stdin_prompt(self, ctx: AdapterContext) -> str:
        if ctx.resume_session_id:
            return ctx.prompt
        if ctx.system_instructions:
            return f"{ctx.system_instructions}\n\n---\n用户研究请求：\n{ctx.prompt}"
        return ctx.prompt

    def parse_event(self, payload: dict[str, Any]) -> list[AdapterEvent]:
        events: list[AdapterEvent] = []
        etype = str(payload.get("type") or "").strip()

        if etype == "thread.started":
            thread_id = payload.get("thread_id") or payload.get("session_id")
            if isinstance(thread_id, str) and thread_id.strip():
                events.append(AdapterEvent("native_session", {"session_id": thread_id.strip()}))
            return events

        if etype in {"turn.completed", "response.completed"}:
            usage = payload.get("usage") or (payload.get("response") or {}).get("usage")
            usage_ev = usage_event_if_present(usage)
            if usage_ev:
                events.append(usage_ev)
            return events

        if etype in {"turn.failed", "error"}:
            err = payload.get("error")
            msg = (
                err.get("message")
                if isinstance(err, dict)
                else str(payload.get("message") or err or "")
            )
            events.append(make_cli_error_event(str(msg), harness_name="Codex CLI"))
            return events

        if etype in {"narration", "commentary"}:
            text = str(payload.get("text") or payload.get("content") or "")
            if text.strip():
                events.append(AdapterEvent("narration", {"text": text}))
            return events

        if etype in {"item.started", "item.updated", "item.completed"}:
            item = payload.get("item")
            if not isinstance(item, dict):
                return events
            itype = str(item.get("type") or "").strip().lower()
            item_id = str(item.get("id") or f"codex-{itype}")
            completed = etype == "item.completed"

            if itype in {"agent_message", "message"}:
                text = str(item.get("text") or item.get("content") or "")
                phase = str(item.get("phase") or payload.get("phase") or "").strip().lower()
                is_narration = phase in {"commentary", "narration", "preamble", "progress"} or bool(
                    item.get("is_narration")
                )
                if text:
                    if is_narration:
                        if completed:
                            events.append(AdapterEvent("narration", {"text": text}))
                    else:
                        kind = "answer_final" if completed else "answer_delta"
                        events.append(AdapterEvent(kind, {"text": text}))
                return events

            if itype == "reasoning":
                text = str(item.get("text") or item.get("summary") or "")
                if text:
                    events.append(
                        AdapterEvent(
                            "thinking",
                            {
                                "id": item_id,
                                "title": "推理思考",
                                "text": text,
                                "status": "completed" if completed else "running",
                            },
                        )
                    )
                return events

            if itype in {"todo_list", "plan", "update_plan"}:
                raw_items = item.get("items") or item.get("todos") or item.get("plan") or []
                events.append(AdapterEvent("plan", {"items": raw_items}))
                return events

            if itype in {"mcp_tool_call", "function_call", "tool_call"}:
                tool_name = str(
                    item.get("tool") or item.get("name") or item.get("tool_name") or "tool_call"
                )
                server = str(item.get("server") or "").strip()
                qualified = (
                    f"mcp__{server}__{tool_name}" if server and "__" not in tool_name else tool_name
                )
                args = item.get("arguments")
                if tool_name in {"update_plan", "todo_write", "TodoWrite"} and isinstance(
                    args, dict
                ):
                    raw_plan = args.get("plan") or args.get("todos") or args.get("items") or []
                    if raw_plan:
                        events.append(AdapterEvent("plan", {"items": raw_plan}))
                        return events
                if etype == "item.started":
                    events.append(
                        AdapterEvent(
                            "tool_call",
                            {
                                "call_id": item_id,
                                "tool_name": qualified,
                                "title": tool_name,
                                "arguments": args,
                                "status": "running",
                            },
                        )
                    )
                else:
                    status = str(item.get("status") or ("completed" if completed else "running"))
                    err = item.get("error")
                    if err:
                        status = "failed"
                    result = item.get("result") if "result" in item else item.get("output")
                    events.append(
                        AdapterEvent(
                            "tool_result",
                            {
                                "call_id": item_id,
                                "tool_name": qualified,
                                "title": tool_name,
                                "arguments": args,
                                "result": result,
                                "error": str(err) if err else None,
                                "status": (
                                    "failed"
                                    if status == "failed"
                                    else "completed" if completed else "running"
                                ),
                                "duration_ms": item.get("duration_ms"),
                            },
                        )
                    )
                return events

            if itype == "command_execution":
                cmd = str(item.get("command") or "")
                exit_code = item.get("exit_code")
                output = str(item.get("aggregated_output") or item.get("output") or "")
                status = (
                    "running"
                    if not completed
                    else "failed" if isinstance(exit_code, int) and exit_code != 0 else "completed"
                )
                events.append(
                    AdapterEvent(
                        "tool_result" if completed else "tool_call",
                        {
                            "call_id": item_id,
                            "tool_name": "shell",
                            "title": f"执行命令 · {cmd[:80]}" if cmd else "执行命令",
                            "arguments": {"command": cmd},
                            "result": output[:2000] if completed else None,
                            "status": status,
                            "duration_ms": item.get("duration_ms"),
                        },
                    )
                )
                return events

            if itype == "web_search":
                query = str(item.get("query") or "")
                results = item.get("results") or item.get("sources") or []
                if etype == "item.started":
                    events.append(
                        AdapterEvent(
                            "tool_call",
                            {
                                "call_id": item_id,
                                "tool_name": "web_search",
                                "title": f"联网搜索 · {query[:80]}" if query else "联网搜索",
                                "arguments": {"query": query},
                                "status": "running",
                            },
                        )
                    )
                else:
                    events.append(
                        AdapterEvent(
                            "tool_result",
                            {
                                "call_id": item_id,
                                "tool_name": "web_search",
                                "title": f"联网搜索 · {query[:80]}" if query else "联网搜索",
                                "arguments": {"query": query},
                                "result": {"results": results},
                                "status": "completed" if completed else "running",
                                "duration_ms": item.get("duration_ms"),
                            },
                        )
                    )
                    if isinstance(results, list):
                        for entry in results:
                            if not isinstance(entry, dict):
                                continue
                            url = sanitize_url(entry.get("url") or entry.get("href"))
                            if url:
                                events.append(
                                    AdapterEvent(
                                        "source",
                                        {
                                            "source_kind": "web",
                                            "title": str(entry.get("title") or url),
                                            "provider": str(entry.get("source") or "外部网页"),
                                            "url": url,
                                            "accessed_at": str(
                                                entry.get("accessed_at") or utc_now_iso()
                                            ),
                                            "excerpt": entry.get("snippet") or entry.get("excerpt"),
                                        },
                                    )
                                )
                return events

            if itype == "file_change":
                changes = item.get("changes") or []
                if isinstance(changes, list):
                    for ch in changes:
                        if isinstance(ch, dict) and ch.get("path"):
                            events.append(
                                AdapterEvent(
                                    "workspace_file_hint",
                                    {
                                        "path": str(ch["path"]),
                                        "op": str(ch.get("kind") or "updated"),
                                    },
                                )
                            )
                return events

        # Handle direct update_plan or delta fallback shapes.
        if etype in {"plan", "update_plan"}:
            events.append(
                AdapterEvent("plan", {"items": payload.get("plan") or payload.get("items") or []})
            )
        elif etype in {"text_delta", "delta"} and isinstance(payload.get("text"), str):
            events.append(AdapterEvent("answer_delta", {"text": payload["text"]}))
        return events

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        argv = self.build_command(ctx)
        env = build_child_env(ctx)
        proc = await spawn_isolated_process(argv, cwd=ctx.workspace_dir, env=env)
        self._active_proc = proc
        try:
            assert proc.stdin is not None and proc.stdout is not None
            prompt_bytes = self._compose_stdin_prompt(ctx).encode("utf-8")
            proc.stdin.write(prompt_bytes)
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
                for ev in self.parse_event(parsed):
                    yield ev

            rc = await proc.wait()
            if rc != 0:
                stderr_tail = await read_stderr_tail(proc)
                log.warning("fingpt_codex_nonzero_exit", returncode=rc)
                yield make_cli_error_event(
                    stderr_tail,
                    harness_name=ctx.harness_name or "Codex CLI",
                    returncode=rc,
                )
        finally:
            await terminate_process_group(proc, grace_seconds=ctx.stop_grace_seconds)
            self._active_proc = None
