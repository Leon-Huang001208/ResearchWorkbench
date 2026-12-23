"""Server-side model connection for the AlphaDesk worker."""

import asyncio
import json

import httpx

from core.observability import get_logger

from .client import RuntimeFailure
from .model_credentials import execute, resolve_runtime_credential_context
from .qa_acceptance import reserve, settle

log = get_logger(__name__)
MAX_MODEL_EVENT = 1024 * 1024
MAX_MODEL_OUTPUT = 256 * 1024


class StreamEndedEarly(ValueError):
    """An ordinary stream ended between frames without a completion marker."""


def _credential(root, ref):
    resolved_root, backend = resolve_runtime_credential_context(root)
    return execute(resolved_root, {"op": "resolve", "ref": ref}, backend)["value"]


async def connection(service, row):
    provider = row["model_provider"]
    service.assert_session_model_profile(row)
    ref, uncertain, cleared = service._model_plane(provider)
    if service.store.data.get(uncertain):
        raise RuntimeFailure("模型配置结果未知", "model_configuration_uncertain")
    if provider == "deepseek-official":
        base = "https://api.deepseek.com"
        model = row["model"]
        needs_key = True
    elif provider == "openai-compatible":
        config = service.compatible_connection()
        if not config or row.get("model_connection_binding") != {
            name: config[name] for name in ("base_url", "protocol", "credential_mode")
        }:
            raise RuntimeFailure("模型连接已改变，请新建问答", "model_connection_changed")
        base, model = config["base_url"], row["model"]
        needs_key = config["credential_mode"] == "api_key"
    else:
        raise RuntimeFailure("问答暂不支持该模型连接", "qa_model_unsupported")
    key = None
    if needs_key:
        if service.store.data.get(cleared):
            raise RuntimeFailure("模型凭据未配置", "model_credentials_missing")
        try:
            key = await asyncio.to_thread(_credential, service.store.root, ref)
        except Exception:  # noqa: BLE001 - credential backend details are private
            raise RuntimeFailure("模型凭据不可用", "model_credential_backend_unavailable") from None
        if not key:
            raise RuntimeFailure("模型凭据未配置", "model_credentials_missing")
    return base.rstrip("/") + "/chat/completions", model, key, provider


class _AnswerText:
    """Separate optional inline reasoning tags even across SSE frame boundaries."""

    def __init__(self):
        self.pending = ""
        self.hidden = False

    def consume(self, chunk: str) -> str:
        text = self.pending + chunk
        self.pending = ""
        parts = []
        while text:
            tag = "</think>" if self.hidden else "<think>"
            pos = text.lower().find(tag)
            if pos >= 0:
                if not self.hidden:
                    parts.append(text[:pos])
                text = text[pos + len(tag):]
                self.hidden = not self.hidden
                continue
            overlap = next(
                (n for n in range(min(len(text), len(tag) - 1), 0, -1)
                 if text[-n:].lower() == tag[:n]),
                0,
            )
            if overlap:
                self.pending = text[-overlap:]
                text = text[:-overlap]
            if not self.hidden:
                parts.append(text)
            break
        return "".join(parts)


async def stream_model(client, config, params, emit):
    endpoint, model, key, provider = config
    messages, max_tokens = params.get("messages"), params.get("maxTokens")
    if not isinstance(messages, list) or not messages or len(messages) > 100:
        raise ValueError("qa_model_messages_invalid")
    if type(max_tokens) is not int or not 1 <= max_tokens <= 8192:
        raise ValueError("qa_model_token_limit")
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "stream": True}
    if provider == "deepseek-official":
        body["thinking"] = {"type": "disabled"}
    if params.get("tools"):
        body["tools"] = params["tools"]
    headers = {"Authorization": "Bearer " + key} if key else {}
    reservation = reserve(config, max_tokens)
    if reservation is not None:
        body["stream_options"] = {"include_usage": True}
    elif provider == "openai-compatible" and model.lower().startswith("minimax-m3.1") and params.get("phase"):
        # The native AlphaDesk adapter budgets reasoning and visible text together.
        # Limit this parameter shape to the same model family and ordinary desk turns.
        body.pop("max_tokens")
        body["max_completion_tokens"] = 16000 if params["phase"] == "answer" else 8192
        body["reasoning_effort"] = "low"
    text, reasoning, tools, finished, size = [], [], {}, False, 0
    visible = _AnswerText()
    truncated = False
    done = False
    completion_id, usage = None, None
    usage_bound = True
    async with client.stream("POST", endpoint, headers=headers, json=body) as response:
        response.raise_for_status()
        pending = b""
        async for chunk in response.aiter_bytes():
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                if len(line) > MAX_MODEL_EVENT:
                    raise ValueError("qa_model_event_limit")
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    done = True
                    continue
                payload = json.loads(data)
                if payload.get("error"):
                    raise ValueError("qa_model_provider_error")
                if reservation is not None:
                    provider_id = payload.get("id")
                    if completion_id is None:
                        completion_id = provider_id
                    if (
                        provider_id != completion_id
                        or not isinstance(provider_id, str)
                        or payload.get("model") != model
                        or usage is not None
                        or done
                    ):
                        usage_bound = False
                    usage = payload.get("usage")
                choices = payload.get("choices", [])
                if not choices:
                    continue
                choice = choices[0]
                if choice.get("finish_reason") in {"stop", "tool_calls"}:
                    finished = True
                if choice.get("finish_reason") not in (None, "stop", "tool_calls", "length"):
                    raise ValueError("qa_model_response_incomplete")
                if choice.get("finish_reason") == "length":
                    if reservation is None and params.get("phase") in {"planning", "note", "outline", "review"}:
                        # Drop partial tool frames and notes. A failed auxiliary request
                        # must not erase evidence already captured by sibling tasks.
                        log.warning("fingpt_auxiliary_length_limit", phase=params["phase"])
                        return {"content": "", "toolCalls": [], "unavailable": True}
                    if params.get("phase") != "answer" or reservation is not None:
                        raise ValueError("qa_model_response_incomplete")
                    truncated = True
                delta = choice.get("delta") or {}
                for field, target in (("content", text), ("reasoning_content", reasoning)):
                    value = delta.get(field)
                    if value:
                        if not isinstance(value, str):
                            raise ValueError("qa_model_response_invalid")
                        size += len(value.encode("utf-8"))
                        if size > MAX_MODEL_OUTPUT:
                            raise ValueError("qa_model_output_limit")
                        if field == "content":
                            value = visible.consume(value)
                            if not value:
                                continue
                            await emit(value)
                        target.append(value)
                for item in delta.get("tool_calls", []):
                    index = item["index"]
                    if type(index) is not int or not 0 <= index < 8:
                        raise ValueError("qa_model_tool_limit")
                    call = tools.setdefault(
                        index,
                        {"id": "", "type": "function", "function": {"name": "", "arguments": ""}},
                    )
                    call["id"] += item.get("id") or ""
                    for field, value in (item.get("function") or {}).items():
                        if field not in call["function"] or not isinstance(value, str):
                            raise ValueError("qa_model_tool_invalid")
                        size += len(value.encode("utf-8"))
                        call["function"][field] += value
                    if size > MAX_MODEL_OUTPUT:
                        raise ValueError("qa_model_output_limit")
            if len(pending) > MAX_MODEL_EVENT:
                raise ValueError("qa_model_event_limit")
    tail = pending.strip()
    if truncated and not tools and not "".join(text).strip() and not tail:
        # The entire generation allowance went to the model's internal output.
        # Return no private text. The terminal may ask once for just the answer.
        log.info("fingpt_answer_budget_exhausted_before_text")
        return {"content": "", "toolCalls": [], "retryAnswer": True}
    if truncated and (tools or not "".join(text).strip() or visible.hidden):
        raise ValueError("qa_model_response_incomplete")
    if (reservation is None and not (finished or done or truncated or tail)
            and not visible.hidden and not tools and not visible.pending):
        raise StreamEndedEarly("qa_model_response_incomplete")
    if not (finished or done or truncated) or tail not in {b"", b"data: [DONE]"}:
        raise ValueError("qa_model_response_incomplete")
    if visible.pending and not visible.hidden:
        text.append(visible.pending)
        await emit(visible.pending)
    if visible.hidden and not tools:
        raise ValueError("qa_model_response_incomplete")
    if reservation is not None:
        if finished and (done or tail == b"data: [DONE]") and usage_bound and usage is not None:
            settle(reservation, completion_id, usage)
        else:
            log.warning(
                "research_qa_acceptance_usage_unsettled", code="qa_acceptance_usage_unverified"
            )
    result = {"content": "".join(text), "toolCalls": [tools[i] for i in sorted(tools)]}
    if truncated:
        log.info("fingpt_answer_needs_continuation")
        result["truncated"] = True
    if reasoning:
        result["reasoningContent"] = "".join(reasoning)
    return result


def model_client():
    return httpx.AsyncClient(timeout=httpx.Timeout(90, connect=10), follow_redirects=False)
