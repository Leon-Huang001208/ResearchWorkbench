"""Live external harness resolution, SSE streaming execution, and stream endpoint."""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import StreamingResponse

from core.observability import get_logger

from .. import editor, smart_update
from ._facade import _facade
from .models import _THREAD_LOCK, OfficeStreamRequest, _scrub, _validate_doc_key

log = get_logger(__name__)


def _resolve_live_harness_profile(
    request: Request,
    harness_id: str,
) -> tuple[dict[str, Any] | None, dict[str, str], str]:
    """Resolve an executable external Harness profile from unified HarnessRegistryService."""
    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    allow_in_tests = bool(getattr(request.app.state, "office_companion_allow_live_in_tests", False))
    if in_pytest and not allow_in_tests:
        return None, {}, ""

    try:
        from .. import agent_executors

        registry = agent_executors._registry_service(request)
        target_id = harness_id.strip()
        if target_id:
            profile, secrets = registry.get_report_agent_with_secrets(target_id)
        else:
            listing = agent_executors.list_agents(request)
            default_id = str(
                listing.get("effective_default_agent_id") or listing.get("default_agent_id") or ""
            )
            profile, secrets = (
                registry.get_report_agent_with_secrets(default_id) if default_id else (None, {})
            )
        if not profile:
            listing = agent_executors.list_agents(request)
            for item in listing.get("items") or []:
                if (
                    isinstance(item, dict)
                    and item.get("kind") in {"local_cli", "openai_compatible", "webhook"}
                    and item.get("available")
                ):
                    profile, secrets = registry.get_report_agent_with_secrets(str(item["id"]))
                    if profile:
                        break
        if not profile:
            return (
                None,
                {},
                "尚未配置可用的外置 Agent 底座，请前往「设置 → 外置 Agent」配置 Codex CLI、Claude Code 或模型 API。",
            )
        kind = str(profile.get("kind") or "")
        if kind not in {"local_cli", "openai_compatible", "webhook"}:
            return (
                None,
                {},
                f"当前底座「{profile.get('name') or target_id}」（{kind}）暂不支持侧栏实时改稿，请切换至 Codex CLI、Claude Code 或 OpenAI 兼容 API。",
            )
        if not profile.get("available"):
            return (
                None,
                {},
                f"外置底座「{profile.get('name') or target_id}」当前未就绪（{profile.get('status_label') or '离线'}），请前往「设置 → 外置 Agent」检查。",
            )
        return profile, secrets, ""
    except Exception as exc:  # noqa: BLE001
        log.warning("office_companion_resolve_harness_failed", error_type=type(exc).__name__)
        return None, {}, f"读取外置底座配置失败：{type(exc).__name__}"


async def _stream_openai_compatible_async(
    *,
    profile: dict[str, Any],
    secrets: dict[str, str],
    prompt: str,
    model_override: str,
    reasoning_effort: str,
) -> AsyncIterator[tuple[str, str]]:
    """Real SSE streaming against an OpenAI-compatible HTTP endpoint (1-3s TTFT)."""
    import httpx

    from .. import agent_executors

    base_url = agent_executors._validate_url(profile.get("base_url", ""), "API Base URL").rstrip(
        "/"
    )
    endpoint = (
        base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    )
    model = (
        model_override
        or str(profile.get("default_model") or "").strip()
        or str(profile.get("model") or "").strip()
    )
    if not model:
        raise RuntimeError("未配置模型名称")
    effort = agent_executors.normalize_reasoning_effort(reasoning_effort)
    headers = {"Content-Type": "application/json", **dict(profile.get("headers") or {})}
    token = agent_executors._resolve_secret_token(profile, secrets)
    if token and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {token}"
    messages: list[dict[str, str]] = []
    if profile.get("system_prompt"):
        messages.append({"role": "system", "content": str(profile["system_prompt"])})
    messages.append({"role": "user", "content": prompt})
    request_body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "stream": True,
    }
    if effort and effort not in {"off", "none"}:
        request_body["reasoning_effort"] = effort
    timeout_s = float(profile.get("timeout_seconds") or 120)

    collected: list[str] = []
    emitted_reply_len = 0
    facade = _facade()
    async with (
        httpx.AsyncClient(timeout=timeout_s, trust_env=False) as client,
        client.stream("POST", endpoint, json=request_body, headers=headers) as resp,
    ):
        if resp.status_code >= 400:
            err_body = (await resp.aread()).decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"模型 API 返回 HTTP {resp.status_code}：{err_body}")
        ctype = (resp.headers.get("content-type") or "").lower()
        if "event-stream" not in ctype:
            raw_json = json.loads((await resp.aread()).decode("utf-8", errors="replace"))
            choices = raw_json.get("choices") if isinstance(raw_json, dict) else None
            if isinstance(choices, list) and choices:
                msg = choices[0].get("message") if isinstance(choices[0], dict) else None
                content = msg.get("content") if isinstance(msg, dict) else None
                if isinstance(content, str) and content.strip():
                    yield ("final", agent_executors._clean_agent_output(content))
                    return
            raise RuntimeError("模型 API 响应中缺少 choices[0].message.content")
        async for raw_line in resp.aiter_lines():
            line = raw_line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload_str = line[5:].strip()
            if payload_str == "[DONE]":
                break
            try:
                chunk = json.loads(payload_str)
            except ValueError:
                continue
            choices = chunk.get("choices") if isinstance(chunk, dict) else None
            if not isinstance(choices, list) or not choices:
                continue
            delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
            piece = delta.get("content") if isinstance(delta, dict) else None
            if not isinstance(piece, str) or not piece:
                continue
            collected.append(piece)
            joined = "".join(collected)
            partial_reply = facade._extract_partial_json_reply(joined)
            if len(partial_reply) > emitted_reply_len:
                new_slice = partial_reply[emitted_reply_len:]
                emitted_reply_len = len(partial_reply)
                yield ("reply_delta", new_slice)

    full_raw = agent_executors._clean_agent_output("".join(collected))
    if not full_raw:
        raise RuntimeError("模型 API 未返回正文内容")
    yield ("final", full_raw)


async def _run_local_cli_async(
    *,
    profile: dict[str, Any],
    prompt: str,
    model_override: str,
    reasoning_effort: str,
) -> tuple[str, str]:
    """Cancellable async local CLI execution so Stop immediately terminates the subprocess."""
    from .. import agent_executors

    resolved = agent_executors.resolve_executable(profile.get("command", ""))
    if not resolved:
        raise RuntimeError(f"本机未找到可执行命令：{profile.get('command', '')}")
    model = (
        model_override
        or str(profile.get("default_model") or "").strip()
        or str(profile.get("model") or "").strip()
    )
    effort = agent_executors.normalize_reasoning_effort(reasoning_effort)
    model_flag = str(profile.get("model_flag") or "").strip()
    input_mode = profile.get("input_mode") or "arg"
    raw_args = list(profile.get("args") or [])
    argv: list[str] = [resolved]
    if model and model_flag and model_flag not in raw_args:
        argv.extend([model_flag, model])

    effort_injected = False
    prompt_injected = False
    for token in raw_args:
        rendered = str(token).replace("{model}", model)
        if "{reasoning_effort}" in rendered:
            rendered = rendered.replace("{reasoning_effort}", effort)
            effort_injected = True
        if "{prompt}" in rendered:
            rendered = rendered.replace("{prompt}", prompt)
            prompt_injected = True
        argv.append(rendered)

    if effort and not effort_injected:
        hid = str(profile.get("id") or "").strip().lower()
        cmd_base = Path(str(profile.get("command") or "")).name.strip().lower()
        is_codex = "codex" in hid or cmd_base == "codex"
        is_claude_or_agy = hid in {
            "claude_code",
            "claude",
            "builtin-claude",
            "antigravity",
            "agy",
            "builtin-agy",
        } or cmd_base in {"claude", "agy"}
        if is_claude_or_agy and effort not in {"off", "none"}:
            if "--effort" not in argv:
                argv.extend(["--effort", effort])
        elif is_codex and not any("model_reasoning_effort" in str(a) for a in argv):
            codex_effort = "none" if effort in {"off", "none"} else effort
            argv.extend(["-c", f'model_reasoning_effort="{codex_effort}"'])

    stdin_bytes: bytes | None = (
        prompt.encode("utf-8") if (input_mode == "stdin" or not prompt_injected) else None
    )
    cwd = str(profile.get("working_dir") or "").strip() or None
    if cwd and not Path(cwd).is_dir():
        cwd = None
    timeout_s = float(profile.get("timeout_seconds") or 120)
    env = {**os.environ, "PATH": agent_executors._search_path()}
    if effort:
        env["RWB_FINGPT_REASONING_EFFORT"] = effort
        env["RWB_REPORT_REASONING_EFFORT"] = effort

    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd,
        env=env,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(input=stdin_bytes),
            timeout=timeout_s,
        )
    except TimeoutError as exc:
        with suppress(OSError):
            proc.kill()
        with suppress(Exception):
            await proc.communicate()
        raise RuntimeError(f"外部 CLI 执行超时（>{int(timeout_s)} 秒）") from exc
    except asyncio.CancelledError:
        with suppress(OSError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except Exception:  # noqa: BLE001
            with suppress(OSError):
                proc.kill()
            with suppress(Exception):
                await asyncio.wait_for(proc.wait(), timeout=1.0)
        raise

    stdout = (stdout_b or b"").decode("utf-8", errors="replace")
    stderr = (stderr_b or b"").decode("utf-8", errors="replace")
    if proc.returncode != 0:
        err_snip = (stderr or stdout or "").strip()[:600]
        raise RuntimeError(f"外部 CLI 退出码 {proc.returncode}：{err_snip or '无错误详情'}")
    output_text = agent_executors._clean_agent_output(stdout)
    if not output_text:
        raise RuntimeError(f"外部 CLI 未返回正文内容（stderr: {stderr.strip()[:300]}）")
    return output_text, stderr.strip()[:1000]


def _execute_live_harness_sync(
    *,
    profile: dict[str, Any],
    secrets: dict[str, str],
    prompt: str,
    model_override: str,
    reasoning_effort: str,
    doc_key: str,
    instruction: str,
) -> tuple[str, str]:
    from .. import agent_executors

    kind = str(profile.get("kind") or "")
    job_id = f"companion_{uuid.uuid4().hex[:10]}"
    if kind == "local_cli":
        return agent_executors._run_local_cli(
            job_id,
            profile,
            prompt,
            model_override,
            reasoning_effort,
        )
    if kind == "openai_compatible":
        return agent_executors._run_openai_compatible(
            profile,
            secrets,
            prompt,
            model_override,
            reasoning_effort,
        )
    if kind == "webhook":
        return agent_executors._run_webhook(
            profile,
            secrets,
            {
                "job_id": job_id,
                "doc_key": doc_key,
                "instruction": instruction,
                "prompt": prompt,
                "model": model_override or str(profile.get("model") or ""),
                "reasoning_effort": reasoning_effort,
            },
        )
    raise RuntimeError(f"不支持的外置底座类型：{kind}")


_DEFAULT_EXECUTE_LIVE_HARNESS_SYNC = _execute_live_harness_sync


def _sse_frame(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _run_office_stream(
    body: OfficeStreamRequest,
    request: Request,
) -> AsyncIterator[str]:
    facade = _facade()
    started = time.perf_counter()
    clean_key = _validate_doc_key(body.doc_key)
    manager = editor._manager(request)
    assistant_turn_id = f"turn_{uuid.uuid4().hex[:12]}"
    user_turn_id = f"turn_{uuid.uuid4().hex[:12]}"
    steps_log: list[dict[str, Any]] = []

    def _emit_step(stage: str, label: str, detail: str = "") -> str:
        ev = {
            "turn_id": assistant_turn_id,
            "stage": stage,
            "label": label,
            "detail": detail,
            "at": time.time(),
        }
        steps_log.append(ev)
        return _sse_frame("step", ev)

    harnesses, default_harness = facade._discover_harnesses_readonly(request)
    harness_id = body.harness_id.strip() or default_harness
    matched_h = next((h for h in harnesses if h["id"] == harness_id), None)
    model_override = body.model_override.strip() or body.model.strip()
    model = model_override or (matched_h["model"] if matched_h else "default")
    default_effort = (
        str(matched_h.get("default_reasoning_effort") or "").strip() if matched_h else ""
    )
    reasoning_effort = body.reasoning_effort.strip() or default_effort

    workflow_id, run_paragraphs, wb_snippets = facade._read_linked_run_context(
        manager,
        body.run_id,
        attach_workbook=body.attach_run_workbook,
    )
    style_rules = smart_update.active_rules_for_context(request, workflow_id=workflow_id)

    with _THREAD_LOCK:
        thread = facade._load_thread(manager, clean_key)
        prior_turns = list(thread.get("turns") or [])[-8:]

    para_count = len((body.document_context or {}).get("paragraphs") or run_paragraphs)
    ctx_parts = [f"宿主：{body.host}"]
    if para_count:
        ctx_parts.append(f"{para_count} 段正文")
    if wb_snippets:
        ctx_parts.append(f"{len(wb_snippets)} 项底稿指标")
    if style_rules:
        ctx_parts.append(f"{len(style_rules)} 条写作规则")
    if body.referenced_materials:
        ctx_parts.append(f"{len(body.referenced_materials)} 份 @引用")
    if body.referenced_tickers:
        ctx_parts.append(f"{len(body.referenced_tickers)} 个 $标的")
    if body.selected_skills:
        ctx_parts.append(f"{len(body.selected_skills)} 项 $技能")
    if reasoning_effort:
        ctx_parts.append(f"思考：{reasoning_effort}")
    yield _emit_step("context", f"已读取{' · '.join(ctx_parts)}")

    custom_executor = getattr(request.app.state, "office_companion_executor", None)
    token_usage: dict[str, int | None] = {
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
    }
    reply_chunks: list[str] = []
    raw_operations: list[dict[str, Any]] = []

    try:
        if callable(custom_executor):
            exec_ctx = {
                "host": body.host,
                "doc_key": clean_key,
                "run_id": body.run_id,
                "instruction": body.instruction,
                "harness_id": harness_id,
                "model": model,
                "model_override": model_override,
                "reasoning_effort": reasoning_effort,
                "selection": body.selection.model_dump() if body.selection else None,
                "document_context": body.document_context,
                "run_paragraphs": run_paragraphs,
                "workbook_snippets": wb_snippets,
                "style_rules": style_rules,
                "prior_turns": prior_turns,
                "referenced_materials": list(body.referenced_materials),
                "referenced_tickers": list(body.referenced_tickers),
                "selected_skills": list(body.selected_skills),
                "slash_command": body.slash_command.strip(),
            }
            res = custom_executor(exec_ctx)
            if hasattr(res, "__aiter__"):
                async for item in res:
                    if not isinstance(item, dict):
                        continue
                    itype = item.get("type")
                    if itype == "step":
                        yield _emit_step(
                            str(item.get("stage") or "harness"),
                            str(item.get("label") or ""),
                            str(item.get("detail") or ""),
                        )
                    elif itype == "delta" and item.get("text"):
                        txt = _scrub(str(item["text"]))
                        reply_chunks.append(txt)
                        yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": txt})
                    elif itype == "operations" and isinstance(item.get("operations"), list):
                        raw_operations = item["operations"]
                    elif itype == "usage" and isinstance(item.get("usage"), dict):
                        token_usage.update(item["usage"])
            else:
                if asyncio.iscoroutine(res):
                    res = await res
                if isinstance(res, dict):
                    txt = _scrub(str(res.get("reply") or res.get("text") or ""))
                    if txt:
                        reply_chunks.append(txt)
                        yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": txt})
                    if isinstance(res.get("operations"), list):
                        raw_operations = res["operations"]
                    if isinstance(res.get("token_usage"), dict):
                        token_usage.update(res["token_usage"])
        else:
            live_profile, live_secrets, unavail_reason = facade._resolve_live_harness_profile(
                request, harness_id
            )
            if unavail_reason:
                yield _sse_frame(
                    "error",
                    {
                        "turn_id": assistant_turn_id,
                        "code": "office_companion_harness_unavailable",
                        "message": unavail_reason,
                    },
                )
                return

            if live_profile is not None:
                live_name = str(live_profile.get("name") or harness_id or "外置底座")
                live_kind = str(live_profile.get("kind") or "")
                live_model = (
                    model_override
                    or model
                    or str(live_profile.get("default_model") or live_profile.get("model") or "")
                )
                channel_tag = "直连流式" if live_kind == "openai_compatible" else live_name
                yield _emit_step(
                    "harness",
                    f"正在调用 {channel_tag}" + (f"（{live_model}）" if live_model else ""),
                )
                prompt_text = facade._build_companion_prompt(
                    host=body.host,
                    instruction=body.instruction,
                    selection=body.selection,
                    document_context=body.document_context,
                    run_paragraphs=run_paragraphs,
                    workbook_snippets=wb_snippets,
                    style_rules=style_rules,
                    prior_turns=prior_turns,
                    slash_command=body.slash_command,
                    referenced_materials=list(body.referenced_materials),
                    referenced_tickers=list(body.referenced_tickers),
                    selected_skills=list(body.selected_skills),
                )
                streamed_live_reply = False
                raw_output = ""
                exec_sync = facade._execute_live_harness_sync
                if live_kind == "openai_compatible":
                    async for ev_kind, ev_payload in facade._stream_openai_compatible_async(
                        profile=live_profile,
                        secrets=live_secrets,
                        prompt=prompt_text,
                        model_override=live_model,
                        reasoning_effort=reasoning_effort,
                    ):
                        if ev_kind == "reply_delta" and ev_payload:
                            piece = _scrub(ev_payload)
                            reply_chunks.append(piece)
                            streamed_live_reply = True
                            yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": piece})
                        elif ev_kind == "final":
                            raw_output = ev_payload
                elif (
                    live_kind == "local_cli"
                    and exec_sync is facade._DEFAULT_EXECUTE_LIVE_HARNESS_SYNC
                ):
                    raw_output, _stderr = await facade._run_local_cli_async(
                        profile=live_profile,
                        prompt=prompt_text,
                        model_override=live_model,
                        reasoning_effort=reasoning_effort,
                    )
                else:
                    raw_output, _stderr = await asyncio.to_thread(
                        exec_sync,
                        profile=live_profile,
                        secrets=live_secrets,
                        prompt=prompt_text,
                        model_override=live_model,
                        reasoning_effort=reasoning_effort,
                        doc_key=clean_key,
                        instruction=body.instruction,
                    )
                reply_text, raw_operations = facade._parse_companion_llm_output(
                    raw_output,
                    run_paragraphs=run_paragraphs,
                    document_context=body.document_context,
                    selection=body.selection,
                )
                if streamed_live_reply:
                    reply_text = ""
            else:
                reply_text, raw_operations = facade._synthesize_operations(
                    host=body.host,
                    instruction=body.instruction,
                    selection=body.selection,
                    document_context=body.document_context,
                    run_paragraphs=run_paragraphs,
                    style_rules=style_rules,
                    evidence_texts=wb_snippets,
                    slash_command=body.slash_command,
                    referenced_materials=body.referenced_materials,
                    referenced_tickers=body.referenced_tickers,
                )
            if reply_text:
                chunk_sz = max(14, len(reply_text) // 4)
                for i in range(0, len(reply_text), chunk_sz):
                    piece = reply_text[i : i + chunk_sz]
                    reply_chunks.append(piece)
                    yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": piece})
                    await asyncio.sleep(0)
    except asyncio.CancelledError:
        log.info("office_companion_stream_cancelled", doc_key=clean_key, turn_id=assistant_turn_id)
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "office_companion_stream_failed",
            doc_key=clean_key,
            harness_id=harness_id,
            error_type=type(exc).__name__,
        )
        err_detail = _scrub(str(exc)).strip()[:240]
        yield _sse_frame(
            "error",
            {
                "turn_id": assistant_turn_id,
                "code": "office_companion_failed",
                "message": f"FinGPT 执行失败：{err_detail or type(exc).__name__}",
            },
        )
        return

    operations, numeric_check = facade._enrich_operations_with_checks(
        raw_operations,
        evidence_texts=wb_snippets,
    )
    yield _sse_frame(
        "operations",
        {
            "turn_id": assistant_turn_id,
            "operations": operations,
            "numeric_check": numeric_check,
        },
    )

    duration_ms = int((time.perf_counter() - started) * 1000)
    now_ts = time.time()
    reply_full = "".join(reply_chunks).strip()
    user_turn: dict[str, Any] = {
        "turn_id": user_turn_id,
        "role": "user",
        "host": body.host,
        "content": _scrub(body.instruction.strip()),
        "selection_location": body.selection.location if body.selection else "",
        "harness_id": harness_id,
        "model": model,
        "model_override": model_override,
        "reasoning_effort": reasoning_effort,
        "slash_command": body.slash_command.strip(),
        "duration_ms": 0,
        "token_usage": {},
        "steps": [],
        "operations": [],
        "numeric_check": None,
        "created_at": now_ts,
    }
    assistant_turn = {
        "turn_id": assistant_turn_id,
        "role": "assistant",
        "host": body.host,
        "content": reply_full,
        "harness_id": harness_id,
        "model": model,
        "model_override": model_override,
        "reasoning_effort": reasoning_effort,
        "duration_ms": duration_ms,
        "token_usage": token_usage,
        "steps": steps_log,
        "operations": operations,
        "numeric_check": numeric_check,
        "created_at": now_ts,
    }

    with _THREAD_LOCK:
        latest = facade._load_thread(manager, clean_key)
        # Append-only: historical turns' harness_id/model/reasoning_effort remain strictly immutable!
        latest.setdefault("turns", []).extend([user_turn, assistant_turn])
        facade._save_thread(manager, clean_key, latest)
        thread_len = len(latest["turns"])

    log.info(
        "office_companion_turn_completed",
        doc_key=clean_key,
        host_kind=body.host,
        harness_id=harness_id,
        model=model,
        reasoning_effort=reasoning_effort,
        op_count=len(operations),
        numeric_status=numeric_check["status"],
        duration_ms=duration_ms,
    )
    yield _sse_frame(
        "done",
        {
            "turn_id": assistant_turn_id,
            "turn": assistant_turn,
            "thread_length": thread_len,
        },
    )


def stream_route(body: OfficeStreamRequest, request: Request) -> StreamingResponse:
    _validate_doc_key(body.doc_key)
    return StreamingResponse(
        _facade()._run_office_stream(body, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
