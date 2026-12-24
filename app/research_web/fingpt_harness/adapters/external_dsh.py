"""External DSH adapter supporting standalone External DSH CLI or HTTP/SSE endpoint."""

from __future__ import annotations

import asyncio
import contextlib
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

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


class ExternalDSHAdapter(HarnessAdapter):
    """Streaming adapter for External DSH (CLI NDJSON or HTTP/SSE service), distinct from built-in DSH."""

    adapter_type = "external_dsh"
    supports_native_resume = True

    def _use_http(self, ctx: AdapterContext) -> bool:
        if ctx.transport == "http" and ctx.endpoint_url:
            return True
        return bool(ctx.endpoint_url and not ctx.command)

    def build_command(self, ctx: AdapterContext) -> list[str]:
        binary = resolve_binary(ctx.command, fallback_executable=ctx.executable_path)
        if not binary:
            raise HarnessRuntimeError(
                "外部 DSH 未配置可用的 CLI 命令或 HTTP 端点，请在设置中配置",
                "harness_unconfigured",
                503,
            )
        argv = [binary]
        if ctx.args:
            for arg in ctx.args:
                if "{prompt}" in arg:
                    argv.append(arg.replace("{prompt}", ctx.prompt))
                else:
                    argv.append(arg)
        else:
            argv.extend(["exec", "--json"])
        if ctx.model and ctx.model_flag:
            argv.extend([ctx.model_flag, ctx.model])
        if ctx.resume_session_id:
            argv.extend(["--resume", ctx.resume_session_id])
        return argv

    def parse_event(self, payload: dict[str, Any], *, event_hint: str = "") -> list[AdapterEvent]:
        events: list[AdapterEvent] = []
        etype = str(payload.get("type") or payload.get("event") or event_hint or "").strip().lower()
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload

        sid = data.get("session_id") or payload.get("session_id")
        if isinstance(sid, str) and sid.strip():
            events.append(AdapterEvent("native_session", {"session_id": sid.strip()}))

        usage = data.get("usage") or payload.get("usage")
        if usage:
            usage_ev = usage_event_if_present(usage)
            if usage_ev:
                events.append(usage_ev)

        if etype in {"todo/write", "todo_write", "plan", "plan_update"}:
            todos = data.get("todos") or data.get("items") or data.get("plan") or []
            events.append(AdapterEvent("plan", {"items": todos}))
            return events

        if etype in {"tool/call", "tool_call", "tool.start"}:
            name = str(data.get("tool") or data.get("tool_name") or data.get("name") or "tool")
            args = data.get("arguments") if "arguments" in data else data.get("input")
            if name == "todo_write" and isinstance(args, dict):
                events.append(
                    AdapterEvent("plan", {"items": args.get("todos") or args.get("items") or []})
                )
                return events
            events.append(
                AdapterEvent(
                    "tool_call",
                    {
                        "call_id": str(data.get("call_id") or data.get("id") or f"edsh-{name}"),
                        "tool_name": name,
                        "title": str(data.get("title") or name),
                        "arguments": args,
                        "status": "running",
                    },
                )
            )
            return events

        if etype in {"tool/result", "tool_result", "tool.end"}:
            name = str(data.get("tool") or data.get("tool_name") or data.get("name") or "tool")
            events.append(
                AdapterEvent(
                    "tool_result",
                    {
                        "call_id": str(data.get("call_id") or data.get("id") or f"edsh-{name}"),
                        "tool_name": name,
                        "title": str(data.get("title") or name),
                        "arguments": data.get("arguments"),
                        "result": data.get("result") if "result" in data else data.get("output"),
                        "status": (
                            "failed" if data.get("error") or data.get("is_error") else "completed"
                        ),
                        "duration_ms": data.get("duration_ms"),
                    },
                )
            )
            return events

        if etype in {"thinking", "reasoning", "reasoning-delta", "thinking_delta"}:
            text = str(data.get("text") or data.get("content") or "")
            if text:
                kind = "thinking_delta" if "delta" in etype else "thinking"
                events.append(
                    AdapterEvent(
                        kind,
                        {
                            "id": str(data.get("id") or "edsh-thinking"),
                            "title": str(data.get("title") or "思考过程"),
                            "text": text,
                            "status": "running" if "delta" in etype else "completed",
                        },
                    )
                )
            return events

        if etype in {"delta", "text-delta", "text_delta", "assistant/chunk"}:
            chunk = data.get("chunk") if isinstance(data.get("chunk"), dict) else data
            ctype = str(chunk.get("type") or "")
            if ctype == "reasoning-delta" and isinstance(chunk.get("text"), str):
                events.append(
                    AdapterEvent(
                        "thinking_delta",
                        {"id": "edsh-thinking", "title": "思考过程", "text": chunk["text"]},
                    )
                )
                return events
            text = str(chunk.get("text") or chunk.get("delta") or chunk.get("content") or "")
            if text:
                events.append(AdapterEvent("answer_delta", {"text": text}))
            return events

        if etype in {"source", "web_search", "citation"}:
            url = sanitize_url(data.get("url") or data.get("href"))
            events.append(
                AdapterEvent(
                    "source",
                    {
                        "source_kind": str(
                            data.get("source_kind")
                            or (
                                "datahub"
                                if data.get("dataset_id")
                                else "web" if url else "document"
                            )
                        ),
                        "title": str(data.get("title") or data.get("dataset_id") or url or "来源"),
                        "provider": str(data.get("provider") or "External DSH"),
                        "dataset_id": data.get("dataset_id"),
                        "as_of": data.get("as_of"),
                        "url": url,
                        "accessed_at": (
                            str(data.get("accessed_at") or utc_now_iso()) if url else None
                        ),
                        "excerpt": data.get("excerpt") or data.get("snippet"),
                    },
                )
            )
            return events

        if etype in {"assistant/message", "final", "result", "turn/end", "done"}:
            text = str(data.get("text") or data.get("result") or data.get("content") or "")
            if text:
                events.append(AdapterEvent("answer_final", {"text": text}))
            return events

        if etype == "error":
            msg = str(data.get("message") or data.get("error") or "外部 DSH 执行失败")
            events.append(AdapterEvent("error", {"message": msg[:1000]}))
        return events

    async def _stream_http(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        headers = {
            "Accept": "text/event-stream, application/x-ndjson, application/json",
            "Content-Type": "application/json",
            **ctx.headers,
        }
        if ctx.auth_token and "authorization" not in {k.lower() for k in headers}:
            headers["Authorization"] = f"Bearer {ctx.auth_token}"

        body: dict[str, Any] = {
            "session_id": ctx.resume_session_id or ctx.session_id,
            "turn_id": ctx.turn_id,
            "mode": ctx.mode,
            "model": ctx.model,
            "prompt": ctx.prompt,
            "system_instructions": ctx.system_instructions,
            "workspace_dir": str(ctx.workspace_dir),
            "stream": True,
        }
        if ctx.mcp_config is not None:
            body["mcp"] = {
                "name": ctx.mcp_config.server_name,
                "url": ctx.mcp_config.url,
                "headers": ctx.mcp_config.headers,
            }

        timeout = httpx.Timeout(connect=15.0, read=ctx.timeout_seconds, write=30.0, pool=15.0)
        try:
            async with (
                httpx.AsyncClient(timeout=timeout) as client,
                client.stream("POST", ctx.endpoint_url, headers=headers, json=body) as resp,
            ):
                if resp.status_code >= 400:
                    text = (await resp.aread()).decode("utf-8", errors="replace")[:500]
                    yield AdapterEvent(
                        "error",
                        {"message": f"外部 DSH HTTP {resp.status_code}：{text or '请求失败'}"},
                    )
                    return

                content_type = (resp.headers.get("content-type") or "").lower()
                if "application/json" in content_type and "ndjson" not in content_type:
                    raw = await resp.aread()
                    try:
                        obj = json.loads(raw.decode("utf-8", errors="replace"))
                    except ValueError:
                        yield AdapterEvent("error", {"message": "外部 DSH 返回非法 JSON"})
                        return
                    if isinstance(obj, dict):
                        for ev in self.parse_event(obj, event_hint="final"):
                            yield ev
                    return

                current_event = ""
                async for line in resp.aiter_lines():
                    stripped = line.strip()
                    if not stripped:
                        current_event = ""
                        continue
                    if stripped.startswith(":"):
                        continue
                    if stripped.startswith("event:"):
                        current_event = stripped[6:].strip()
                        continue
                    data_text = stripped[5:].strip() if stripped.startswith("data:") else stripped
                    if data_text == "[DONE]":
                        break
                    try:
                        obj = json.loads(data_text)
                    except ValueError:
                        yield AdapterEvent("answer_delta", {"text": data_text})
                        continue
                    if isinstance(obj, dict):
                        for ev in self.parse_event(obj, event_hint=current_event):
                            yield ev
        except httpx.HTTPError as exc:
            log.warning("fingpt_external_dsh_http_error", error_type=type(exc).__name__)
            yield AdapterEvent("error", {"message": f"外部 DSH 连接失败：{type(exc).__name__}"})

    async def _stream_cli(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        argv = self.build_command(ctx)
        env = build_child_env(ctx)
        proc = await spawn_isolated_process(argv, cwd=ctx.workspace_dir, env=env)
        self._active_proc = proc
        try:
            assert proc.stdin is not None and proc.stdout is not None
            payload = (
                ctx.prompt
                if ctx.resume_session_id or not ctx.system_instructions
                else f"{ctx.system_instructions}\n\n---\n用户研究请求：\n{ctx.prompt}"
            )
            proc.stdin.write(payload.encode("utf-8"))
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
                log.warning("fingpt_external_dsh_cli_nonzero", returncode=rc)
                yield AdapterEvent(
                    "error",
                    {"message": stderr_tail or f"外部 DSH CLI 退出码 {rc}"},
                )
        finally:
            await terminate_process_group(proc, grace_seconds=ctx.stop_grace_seconds)
            self._active_proc = None

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        if self._use_http(ctx):
            async for ev in self._stream_http(ctx):
                yield ev
        else:
            async for ev in self._stream_cli(ctx):
                yield ev
