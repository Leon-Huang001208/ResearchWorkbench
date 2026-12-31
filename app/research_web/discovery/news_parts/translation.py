"""Lightweight model resolution and headline/body translation helpers for News Center."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections import OrderedDict
from pathlib import Path
from typing import Any

import httpx

from core.observability import get_logger

from ...model_credentials import execute as execute_model_credential
from ...model_credentials import resolve_runtime_credential_context
from ...store import StoreError
from .constants import CODE_FENCE_RE, MAX_BODY_TRANSLATE_CACHE, WS_RE

log = get_logger(__name__)

_BODY_TRANSLATE_CACHE: OrderedDict[str, dict[str, str]] = OrderedDict()


def _facade() -> Any:
    from .. import news_center

    return news_center


def _resolve_model_credential(root: Path, ref: str) -> Any:
    resolved_root, backend = resolve_runtime_credential_context(root)
    return execute_model_credential(resolved_root, {"op": "resolve", "ref": ref}, backend)["value"]


async def _resolve_lightweight_model(research: Any) -> tuple[str, str, str | None] | None:
    """Resolve user's configured lightweight chat-completions endpoint without raising."""
    if research is None:
        return None
    store = getattr(research, "store", None)
    store_data = getattr(store, "data", None)
    store_root = getattr(store, "root", None)
    default_model = getattr(research, "default_model", None)
    if not isinstance(default_model, dict) or not isinstance(store_data, dict) or not store_root:
        return None

    provider = str(default_model.get("provider") or "").strip()
    model = str(default_model.get("model") or "").strip()
    if not provider or not model:
        return None

    nc = _facade()
    if provider == "deepseek-official":
        if store_data.get("model_configuration_uncertain") or store_data.get(
            "model_credential_cleared"
        ):
            return None
        try:
            key = await asyncio.to_thread(
                nc._resolve_model_credential, store_root, "RESEARCH_DSH_API_KEY"
            )
        except Exception:  # noqa: BLE001 - credential backend details are private
            return None
        if not key:
            return None
        light_model = "deepseek-chat" if "reasoner" in model.lower() else model
        return "https://api.deepseek.com/chat/completions", light_model, str(key)

    if provider == "openai-compatible":
        if store_data.get("compatible_model_configuration_uncertain"):
            return None
        compat_fn = getattr(research, "compatible_connection", None)
        if not callable(compat_fn):
            return None
        try:
            config = compat_fn()
        except Exception:  # noqa: BLE001 - invalid/unconfigured compatible connection
            return None
        if not isinstance(config, dict) or not config.get("base_url"):
            return None
        compat_key: str | None = None
        if config.get("credential_mode") == "api_key":
            if store_data.get("compatible_model_credential_cleared"):
                return None
            try:
                resolved = await asyncio.to_thread(
                    nc._resolve_model_credential, store_root, "RESEARCH_COMPAT_API_KEY"
                )
            except Exception:  # noqa: BLE001 - credential backend details are private
                return None
            if not resolved:
                return None
            compat_key = str(resolved)
        endpoint = str(config["base_url"]).rstrip("/") + "/chat/completions"
        return endpoint, str(config.get("model") or model), compat_key

    return None


def _strip_json_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        cleaned = CODE_FENCE_RE.sub("", cleaned).strip()
    return cleaned


async def _call_chat_json(
    endpoint: str,
    model: str,
    api_key: str | None,
    *,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 1200,
    timeout: float = 20.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": max_tokens,
        "stream": False,
    }
    client_kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(timeout, connect=8.0),
        "follow_redirects": False,
    }
    if transport is not None:
        client_kwargs["transport"] = transport
    async with httpx.AsyncClient(**client_kwargs) as client:
        resp = await client.post(endpoint, headers=headers, json=payload)
        resp.raise_for_status()
        body = resp.json()
    choices = body.get("choices") if isinstance(body, dict) else None
    if not isinstance(choices, list) or not choices:
        raise ValueError("empty_model_choices")
    content = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip()
    if not content:
        raise ValueError("empty_model_content")
    parsed = json.loads(_strip_json_fences(content))
    if not isinstance(parsed, dict):
        raise TypeError("invalid_json_object")
    return parsed


async def _translate_headline_batch_via_llm(
    research: Any,
    batch: dict[str, str],
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, str] | None:
    """Translate ``{item_id: english_headline}`` into Chinese headlines; returns ``None`` if unconfigured."""
    if not batch:
        return {}
    nc = _facade()
    resolved = await nc._resolve_lightweight_model(research)
    if resolved is None:
        return None
    endpoint, model, api_key = resolved
    system_prompt = (
        "你是买方投研资讯编辑。请将输入的英文财经新闻标题逐条译为简洁、专业、准确的中文标题。"
        "保留公司名、机构名、代码和关键数字，不编造事实。"
        "仅返回一个 JSON 对象，键与输入 ID 完全一致，值为对应中文标题，不要输出任何额外文字。"
    )
    parsed = await nc._call_chat_json(
        endpoint,
        model,
        api_key,
        system_prompt=system_prompt,
        user_prompt=json.dumps(batch, ensure_ascii=False),
        max_tokens=1600,
        timeout=20.0,
        transport=transport,
    )
    out: dict[str, str] = {}
    for item_id in batch:
        val = parsed.get(item_id)
        if isinstance(val, str):
            clean = WS_RE.sub(" ", val).strip()[:160]
            if clean:
                out[item_id] = clean
    return out


async def translate_event_body(
    research: Any,
    title: str,
    text: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, str]:
    """On-demand fulltext translation helper for the News Center reader drawer."""
    clean_title = str(title or "").strip()[:500]
    clean_text = str(text or "").strip()[:6000]
    if not clean_title and not clean_text:
        raise StoreError("待翻译内容不能为空", "news_center_translate_empty", 422)

    nc = _facade()
    cache = nc._BODY_TRANSLATE_CACHE
    cache_key = hashlib.sha256(f"{clean_title}\n---\n{clean_text}".encode()).hexdigest()
    cached = cache.get(cache_key)
    if cached is not None:
        cache.move_to_end(cache_key)
        return dict(cached)

    resolved = await nc._resolve_lightweight_model(research)
    if resolved is None:
        return {
            "translated_title": clean_title,
            "translated_text": clean_text,
            "status": "unconfigured",
        }
    endpoint, model, api_key = resolved
    system_prompt = (
        "你是买方投研财经翻译编辑。请将给定的英文财经新闻标题与正文译为自然、准确、简洁的中文。"
        "保留公司名、机构名、股票代码、数值与时间，不增删事实。"
        '严格返回 JSON 对象：{"translated_title": "...", "translated_text": "..."}，不要输出多余说明。'
    )
    user_payload = json.dumps({"title": clean_title, "text": clean_text}, ensure_ascii=False)
    try:
        parsed = await nc._call_chat_json(
            endpoint,
            model,
            api_key,
            system_prompt=system_prompt,
            user_prompt=user_payload,
            max_tokens=2048,
            timeout=25.0,
            transport=transport,
        )
        tr_title = WS_RE.sub(" ", str(parsed.get("translated_title") or clean_title)).strip()[:500]
        tr_text = str(parsed.get("translated_text") or clean_text).strip()[:6000]
        result = {
            "translated_title": tr_title or clean_title,
            "translated_text": tr_text or clean_text,
            "status": "ok",
        }
        cache[cache_key] = result
        while len(cache) > MAX_BODY_TRANSLATE_CACHE:
            cache.popitem(last=False)
        return dict(result)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        status = "rate_limited" if code == 429 else "unavailable"
        log.warning("news_center_translate_body_http_failed", status_code=code)
        return {
            "translated_title": clean_title,
            "translated_text": clean_text,
            "status": status,
        }
    except (httpx.HTTPError, ValueError, TypeError, OSError) as exc:
        log.warning("news_center_translate_body_failed", error_type=type(exc).__name__)
        return {
            "translated_title": clean_title,
            "translated_text": clean_text,
            "status": "unavailable",
        }
