"""External DSH adapter supporting standalone DeepSeek Harness (`dsh`) CLI or HTTP/SSE endpoint."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import yaml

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

_SAFE_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,160}\Z")
_SAFE_EFFORT_RE = re.compile(r"^[a-z0-9_-]{1,24}\Z")
_SAFE_PROFILE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\Z")
_YAML_JS_TAG_RE = re.compile(r"!!js(?:/[a-zA-Z0-9_-]+)?\s+")
_MAX_CORDIS_YAML_BYTES = 2 * 1024 * 1024
_DSH_VALID_EFFORTS: frozenset[str] = frozenset(
    {"off", "minimal", "low", "medium", "high", "xhigh", "max"}
)
# Verified against `@deepseek-ai/dsh-llm-deepseek` (dsh 0.3.0-rc.4):
# official DeepSeek models reject `"medium"` with `UNSUPPORTED_REASONING_EFFORT`.
_DSH_OFFICIAL_MODEL_IDS: frozenset[str] = frozenset({"deepseek-flash", "deepseek-v4-pro"})
_DSH_OFFICIAL_EFFORTS: frozenset[str] = frozenset({"off", "low", "high", "max"})


def _normalize_dsh_reasoning_effort(raw_effort: Any, *, model_name: str = "") -> str:
    """Validate and normalize `reasoning_effort` for DeepSeek Harness (`dsh`)."""
    cleaned = str(raw_effort or "").strip().lower()
    if not cleaned:
        return ""
    if cleaned == "none":
        cleaned = "off"
    if not _SAFE_EFFORT_RE.fullmatch(cleaned) or cleaned not in _DSH_VALID_EFFORTS:
        return ""
    base_model = (
        model_name.split("/", 1)[1].strip().lower()
        if "/" in model_name
        else model_name.strip().lower()
    )
    if base_model in _DSH_OFFICIAL_MODEL_IDS and cleaned not in _DSH_OFFICIAL_EFFORTS:
        return ""
    return cleaned


def _extract_dsh_profile_name(args: list[str]) -> str:
    for idx, token in enumerate(args):
        if token == "--profile" and idx + 1 < len(args):
            cand = str(args[idx + 1] or "").strip()
            if _SAFE_PROFILE_RE.fullmatch(cand):
                return cand
    return "headless"


def _find_agent_default_model_in_cordis(node: Any) -> tuple[str, str]:
    """Recursively locate `agent-default-model.config.{provider,model}` in parsed Cordis YAML."""
    provider = ""
    model_name = ""
    if isinstance(node, list):
        for item in node:
            p, m = _find_agent_default_model_in_cordis(item)
            if p:
                provider = p
            if m:
                model_name = m
        return provider, model_name
    if isinstance(node, dict):
        eid = str(node.get("id") or "").strip().lower()
        ename = str(node.get("name") or "").strip().lower()
        cfg = node.get("config")
        if (eid == "agent-default-model" or "agent-default-model" in ename) and isinstance(
            cfg, dict
        ):
            raw_p = str(cfg.get("provider") or "").strip()
            raw_m = str(cfg.get("model") or "").strip()
            if raw_p and _SAFE_MODEL_RE.fullmatch(raw_p):
                provider = raw_p
            if raw_m and _SAFE_MODEL_RE.fullmatch(raw_m):
                model_name = raw_m
        nested = node.get("insert")
        if isinstance(nested, list):
            p, m = _find_agent_default_model_in_cordis(nested)
            if p and not provider:
                provider = p
            if m and not model_name:
                model_name = m
    return provider, model_name


def _resolve_dsh_profile_defaults(binary: str, profile_name: str = "headless") -> tuple[str, str]:
    """Read `(provider, model)` from non-secret Cordis YAML overlays without spawning a subprocess.

    Cordis `--patch` replaces `agent-default-model.config` wholesale, and `@deepseek-ai/dsh-agent-default-model`
    requires both `provider` and `model`; preserving the active profile's configured values prevents
    startup `ValidationError` when patching `model` or `reasoningEffort`.
    """
    if not _SAFE_PROFILE_RE.fullmatch(profile_name):
        return "", ""

    env_dsh_home = os.environ.get("DSH_HOME", "").strip()
    dsh_home = Path(env_dsh_home).expanduser() if env_dsh_home else (Path.home() / ".dsh")
    candidates: list[Path] = []
    profile_dir = dsh_home / "profiles" / profile_name
    if profile_dir.is_dir():
        for fname in ("cordis.patch.yml", "cordis.patch.yaml", "cordis.yml", "cordis.yaml"):
            candidates.append(profile_dir / fname)

    if binary:
        with contextlib.suppress(OSError):
            pkg_root = Path(binary).resolve().parent.parent
            candidates.append(
                pkg_root / "node_modules" / "@deepseek-ai" / "dsh-base" / "cordis.patch.yml"
            )

    provider = ""
    model_name = ""
    for path in candidates:
        if provider and model_name:
            break
        try:
            if not path.is_file() or path.stat().st_size > _MAX_CORDIS_YAML_BYTES:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            parsed = yaml.safe_load(_YAML_JS_TAG_RE.sub("", text))
        except (OSError, yaml.YAMLError):
            continue
        p, m = _find_agent_default_model_in_cordis(parsed)
        if p and not provider:
            provider = p
        if m and not model_name:
            model_name = m
    return provider, model_name


def _dsh_permission_preset(ctx: AdapterContext) -> str:
    return "read-only" if ctx.mode == "quick" else "workspace-write"


def _is_dsh_headless_invocation(binary: str, args: list[str]) -> bool:
    if not args:
        return True
    if "headless" in args:
        return True
    return Path(binary).name.lower() == "dsh"


def _write_model_patch_file(
    ctx: AdapterContext,
    *,
    fallback_provider: str = "",
    fallback_model: str = "",
) -> Path | None:
    """Create a private 0600 Cordis --patch YAML overriding agent-default-model for `dsh headless`."""
    raw_model = str(ctx.model or "").strip()
    provider = ""
    model_name = ""
    if raw_model:
        if not _SAFE_MODEL_RE.fullmatch(raw_model):
            return None
        if "/" in raw_model:
            provider, model_name = raw_model.split("/", 1)
            if not provider or not model_name:
                return None
        else:
            model_name = raw_model

    clean_fb_provider = str(fallback_provider or "").strip()
    clean_fb_model = str(fallback_model or "").strip()
    if not provider and clean_fb_provider and _SAFE_MODEL_RE.fullmatch(clean_fb_provider):
        provider = clean_fb_provider
    if not model_name and clean_fb_model and _SAFE_MODEL_RE.fullmatch(clean_fb_model):
        model_name = clean_fb_model

    effort = _normalize_dsh_reasoning_effort(
        ctx.reasoning_effort,
        model_name=model_name or raw_model,
    )
    if not raw_model and not effort:
        return None

    config_lines: list[str] = []
    if provider:
        config_lines.append(f"    provider: {json.dumps(provider)}\n")
    if model_name:
        config_lines.append(f"    model: {json.dumps(model_name)}\n")
    if effort:
        # Must emit `"off"` explicitly — omitting `reasoningEffort` falls back to `"high"` in `dsh`.
        config_lines.append(f"    reasoningEffort: {json.dumps(effort)}\n")
    if not config_lines:
        return None

    control_dir = ctx.workspace_dir.parent / ".control"
    control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    yaml_body = "- id: agent-default-model\n  config:\n" + "".join(config_lines)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f"dsh-patch-{ctx.turn_id[:12]}-",
        suffix=".yml",
        dir=control_dir,
    )
    patch_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(yaml_body)
            stream.flush()
        os.chmod(patch_path, 0o600)
        return patch_path
    except OSError as exc:
        patch_path.unlink(missing_ok=True)
        log.warning("fingpt_dsh_patch_write_failed", error_type=type(exc).__name__)
        return None


class ExternalDSHAdapter(HarnessAdapter):
    """Streaming adapter for DeepSeek Harness (`dsh` CLI NDJSON or custom HTTP/SSE), distinct from built-in DSH."""

    adapter_type = "external_dsh"
    supports_native_resume = True

    def _use_http(self, ctx: AdapterContext) -> bool:
        if ctx.transport == "http" and ctx.endpoint_url:
            return True
        return bool(ctx.endpoint_url and not ctx.command)

    def build_command(
        self,
        ctx: AdapterContext,
        *,
        patch_path: Path | None = None,
    ) -> tuple[list[str], bool]:
        binary = resolve_binary(ctx.command or "dsh", fallback_executable=ctx.executable_path)
        if not binary:
            raise HarnessRuntimeError(
                "未检测到 DeepSeek Harness CLI 或自定义 HTTP 端点，请在设置中检查安装或配置",
                "harness_unconfigured",
                503,
            )

        raw_args = list(ctx.args or [])
        prompt_in_args = any("{prompt}" in arg for arg in raw_args)
        expanded_args = [
            arg.replace("{prompt}", ctx.prompt) if "{prompt}" in arg else arg for arg in raw_args
        ]
        is_dsh_headless = _is_dsh_headless_invocation(binary, expanded_args)

        if not is_dsh_headless:
            argv = [binary, *expanded_args]
            if ctx.model and ctx.model_flag and ctx.model_flag not in argv:
                argv.extend([ctx.model_flag, ctx.model])
            if ctx.resume_session_id and "--session-id" not in argv and "--resume" not in argv:
                argv.extend(["--session-id", ctx.resume_session_id])
            return argv, not prompt_in_args

        # Real `dsh 0.3.0-rc.4` headless invocation:
        # `dsh --profile headless [--patch <yml>] --json --permission-mode <preset> --approval-policy never [--session-id <id>] -`
        args_work = expanded_args if expanded_args else ["--profile", "headless", "--json", "-"]
        trailing_stdin = False
        if not prompt_in_args and args_work and args_work[-1] == "-":
            trailing_stdin = True
            args_work = args_work[:-1]

        # Insert launcher `--patch` right after `--profile <name>` (or `<name>`), before app flags.
        if patch_path is not None and "--patch" not in args_work:
            insert_at = 0
            if len(args_work) >= 2 and args_work[0] == "--profile":
                insert_at = 2
            elif args_work and not args_work[0].startswith("-"):
                insert_at = 1
            args_work = [
                *args_work[:insert_at],
                "--patch",
                str(patch_path),
                *args_work[insert_at:],
            ]

        if "--json" not in args_work:
            args_work.append("--json")
        if "--permission-mode" not in args_work:
            args_work.extend(["--permission-mode", _dsh_permission_preset(ctx)])
        if "--approval-policy" not in args_work:
            args_work.extend(["--approval-policy", "never"])
        if ctx.resume_session_id and "--session-id" not in args_work:
            args_work.extend(["--session-id", ctx.resume_session_id])
        # Real `dsh` headless rejects `--model` (uses `--patch` YAML); only honor explicit non-`--model` custom flags.
        if (
            patch_path is None
            and ctx.model
            and ctx.model_flag
            and ctx.model_flag != "--model"
            and ctx.model_flag not in args_work
        ):
            args_work.extend([ctx.model_flag, ctx.model])

        if not prompt_in_args:
            args_work.append("-")
            trailing_stdin = True

        return [binary, *args_work], (trailing_stdin or not prompt_in_args)

    def parse_event(self, payload: dict[str, Any], *, event_hint: str = "") -> list[AdapterEvent]:
        events: list[AdapterEvent] = []

        # Unwrap nested DSH record envelope `{"event": {"type": "...", "data": {...}}}` if present.
        if isinstance(payload.get("event"), dict) and isinstance(payload["event"].get("type"), str):
            envelope_sid = payload.get("session_id") or payload.get("sessionId")
            inner = payload["event"]
            if envelope_sid and "sessionId" not in inner and "session_id" not in inner:
                inner = {**inner, "sessionId": envelope_sid}
            payload = inner

        etype = str(payload.get("type") or payload.get("event") or event_hint or "").strip().lower()
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload

        sid = (
            data.get("session_id")
            or data.get("sessionId")
            or payload.get("session_id")
            or payload.get("sessionId")
        )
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
            name = str(
                data.get("tool")
                or data.get("toolName")
                or data.get("tool_name")
                or data.get("name")
                or "tool"
            )
            args = data.get("arguments") if "arguments" in data else data.get("input")
            if name in {"todo_write", "TodoWrite", "update_plan", "update_steps"} and isinstance(
                args, dict
            ):
                events.append(
                    AdapterEvent(
                        "plan",
                        {
                            "items": args.get("todos")
                            or args.get("plan")
                            or args.get("items")
                            or args.get("steps")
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
                            data.get("call_id")
                            or data.get("toolCallId")
                            or data.get("callId")
                            or data.get("id")
                            or f"edsh-{name}"
                        ),
                        "tool_name": name,
                        "title": str(data.get("title") or name),
                        "arguments": args,
                        "status": "running",
                    },
                )
            )
            return events

        if etype in {"tool/result", "tool_result", "tool.end"}:
            name = str(
                data.get("tool")
                or data.get("toolName")
                or data.get("tool_name")
                or data.get("name")
                or "tool"
            )
            events.append(
                AdapterEvent(
                    "tool_result",
                    {
                        "call_id": str(
                            data.get("call_id")
                            or data.get("toolCallId")
                            or data.get("callId")
                            or data.get("id")
                            or f"edsh-{name}"
                        ),
                        "tool_name": name,
                        "title": str(data.get("title") or name),
                        "arguments": data.get("arguments"),
                        "result": data.get("result") if "result" in data else data.get("output"),
                        "status": (
                            "failed"
                            if data.get("error") or data.get("is_error") or data.get("isError")
                            else "completed"
                        ),
                        "duration_ms": (
                            data.get("duration_ms")
                            if data.get("duration_ms") is not None
                            else data.get("durationMs")
                        ),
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
            if ctype == "block-end" and isinstance(chunk.get("block"), dict):
                blk = chunk["block"]
                if blk.get("type") == "text" and isinstance(blk.get("text"), str) and blk["text"]:
                    events.append(AdapterEvent("answer_final", {"text": blk["text"]}))
                return events
            text = str(chunk.get("text") or chunk.get("delta") or chunk.get("content") or "")
            if text:
                events.append(AdapterEvent("answer_delta", {"text": text}))
            return events

        if etype in {"narration", "commentary", "assistant/narration", "progress"}:
            text = str(data.get("text") or data.get("content") or "")
            if text.strip():
                events.append(AdapterEvent("narration", {"text": text}))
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
                        "provider": str(data.get("provider") or "DeepSeek Harness"),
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
            phase = str(data.get("phase") or payload.get("phase") or "").strip().lower()
            is_narration = phase in {"commentary", "narration", "preamble", "progress"}
            msg_obj = data.get("message") if isinstance(data.get("message"), dict) else None
            if msg_obj is not None and msg_obj.get("usage") and not usage:
                msg_usage_ev = usage_event_if_present(msg_obj.get("usage"))
                if msg_usage_ev:
                    events.append(msg_usage_ev)
            if msg_obj is not None and isinstance(msg_obj.get("content"), list):
                reasoning_parts: list[str] = []
                text_parts: list[str] = []
                has_tool_use = False
                for block in msg_obj["content"]:
                    if not isinstance(block, dict):
                        continue
                    btype = str(block.get("type") or "")
                    if btype == "reasoning" and isinstance(block.get("text"), str):
                        reasoning_parts.append(block["text"])
                    elif btype == "text" and isinstance(block.get("text"), str):
                        text_parts.append(block["text"])
                    elif btype in {"tool_use", "tool_call", "tool-call"}:
                        has_tool_use = True
                if reasoning_parts:
                    events.append(
                        AdapterEvent(
                            "thinking",
                            {
                                "id": "edsh-thinking",
                                "title": "思考过程",
                                "text": "\n".join(reasoning_parts),
                                "status": "completed",
                            },
                        )
                    )
                if text_parts:
                    events.append(
                        AdapterEvent(
                            "narration" if (is_narration or has_tool_use) else "answer_final",
                            {"text": "\n".join(text_parts)},
                        )
                    )
                return events
            reason_obj = data.get("reason") if isinstance(data.get("reason"), dict) else None
            if reason_obj is not None and str(reason_obj.get("kind") or "").strip().lower() in {
                "error",
                "aborted",
            }:
                raw_err = reason_obj.get("error") or reason_obj.get("failure")
                err_dict = raw_err if isinstance(raw_err, dict) else {}
                err_code = str(err_dict.get("code") or data.get("code") or "").strip()
                err_text = str(
                    err_dict.get("message")
                    or (raw_err if isinstance(raw_err, str) else "")
                    or reason_obj.get("message")
                    or data.get("message")
                    or data.get("error")
                    or ""
                ).strip()
                combined = ": ".join(part for part in (err_code, err_text) if part)
                events.append(make_cli_error_event(combined, harness_name="DeepSeek Harness"))
                return events
            text = str(data.get("text") or data.get("result") or data.get("content") or "")
            if text:
                events.append(
                    AdapterEvent("narration" if is_narration else "answer_final", {"text": text})
                )
            return events

        if etype == "error":
            err_code = str(data.get("code") or payload.get("code") or "").strip()
            err_text = str(data.get("message") or data.get("error") or "").strip()
            msg = ": ".join(part for part in (err_code, err_text) if part)
            events.append(make_cli_error_event(msg, harness_name="DeepSeek Harness"))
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
        effort = _normalize_dsh_reasoning_effort(ctx.reasoning_effort, model_name=ctx.model)
        if effort:
            body["reasoning_effort"] = effort
        if ctx.mcp_config is not None:
            mcp_headers = dict(ctx.mcp_config.headers)
            mcp_token = ctx.mcp_config.env.get("RWB_MCP_HARNESS_TOKEN")
            if mcp_token and "authorization" not in {k.lower() for k in mcp_headers}:
                mcp_headers["Authorization"] = f"Bearer {mcp_token}"
            body["mcp"] = {
                "name": ctx.mcp_config.server_name,
                "url": ctx.mcp_config.url,
                "headers": mcp_headers,
            }

        timeout = httpx.Timeout(connect=15.0, read=ctx.timeout_seconds, write=30.0, pool=15.0)
        try:
            async with (
                httpx.AsyncClient(timeout=timeout) as client,
                client.stream("POST", ctx.endpoint_url, headers=headers, json=body) as resp,
            ):
                if resp.status_code >= 400:
                    text = (await resp.aread()).decode("utf-8", errors="replace")[:500]
                    yield make_cli_error_event(
                        f"HTTP {resp.status_code}: {text or '请求失败'}",
                        harness_name=ctx.harness_name or "DeepSeek Harness",
                    )
                    return

                content_type = (resp.headers.get("content-type") or "").lower()
                if "application/json" in content_type and "ndjson" not in content_type:
                    raw = await resp.aread()
                    try:
                        obj = json.loads(raw.decode("utf-8", errors="replace"))
                    except ValueError:
                        yield AdapterEvent("error", {"message": "DeepSeek Harness 返回非法 JSON"})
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
            yield make_cli_error_event(
                f"network error: {type(exc).__name__}",
                harness_name=ctx.harness_name or "DeepSeek Harness",
            )

    async def _stream_cli(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        binary = resolve_binary(ctx.command or "dsh", fallback_executable=ctx.executable_path)
        patch_path: Path | None = None
        raw_args = list(ctx.args or [])
        if (
            binary
            and _is_dsh_headless_invocation(binary, raw_args)
            and (ctx.model or ctx.reasoning_effort)
            and (not ctx.model_flag or ctx.model_flag == "--model")
            and "--patch" not in raw_args
        ):
            fb_provider = ""
            fb_model = ""
            needs_provider = "/" not in str(ctx.model or "").strip()
            needs_model = not str(ctx.model or "").strip()
            if needs_provider or needs_model:
                profile_name = _extract_dsh_profile_name(raw_args)
                fb_provider, fb_model = _resolve_dsh_profile_defaults(binary, profile_name)
            patch_path = _write_model_patch_file(
                ctx,
                fallback_provider=fb_provider,
                fallback_model=fb_model,
            )

        proc: asyncio.subprocess.Process | None = None
        saw_error_event = False
        try:
            argv, send_stdin = self.build_command(ctx, patch_path=patch_path)
            env = build_child_env(ctx)
            proc = await spawn_isolated_process(argv, cwd=ctx.workspace_dir, env=env)
            self._active_proc = proc
            assert proc.stdin is not None and proc.stdout is not None
            if send_stdin:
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
                        if ev.kind == "error":
                            saw_error_event = True
                        yield ev
                else:
                    plain = raw_line.decode("utf-8", errors="replace")
                    if plain.strip():
                        yield AdapterEvent("answer_delta", {"text": plain})

            rc = await proc.wait()
            if rc != 0 and not saw_error_event:
                stderr_tail = await read_stderr_tail(proc)
                log.warning("fingpt_external_dsh_cli_nonzero", returncode=rc)
                yield make_cli_error_event(
                    stderr_tail,
                    harness_name=ctx.harness_name or "DeepSeek Harness",
                    returncode=rc,
                )
        finally:
            await terminate_process_group(proc, grace_seconds=ctx.stop_grace_seconds)
            self._active_proc = None
            if patch_path is not None:
                with contextlib.suppress(OSError):
                    patch_path.unlink(missing_ok=True)

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        if self._use_http(ctx):
            async for ev in self._stream_http(ctx):
                yield ev
        else:
            async for ev in self._stream_cli(ctx):
                yield ev
