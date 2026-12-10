"""Public read-only remote client for official https://aihot.news/api/mcp.

Kept strictly separate from ``aihot_routes.py`` (owned local AIHOT reader) so
local-isolation contracts remain untouched while Hot Insights and the remote
AIHOT digest drawer can consume live AI daily/weekly/monthly digests and Top 10
hot topics without running a local LLM curation service.
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import time
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any, Literal

import httpx

from core.observability import get_logger

log = get_logger(__name__)

AIHOT_MCP_URL = "https://aihot.news/api/mcp"
DEFAULT_TTL_SECONDS = 600
MAX_CACHE_ENTRIES = 32
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 12.0
_UUID_RE = re.compile(r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")


class AihotRemoteError(RuntimeError):
    """Structured error raised when remote aihot.news MCP fails."""

    def __init__(self, code: str, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _str(value: Any, limit: int = 240) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = " ".join(value.split())
    return cleaned[:limit]


def _safe_url(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if raw.startswith(("https://", "http://")):
        return raw[:600]
    return None


def _parse_mcp_payload(content_type: str, raw_text: str) -> dict[str, Any]:
    """Extract JSON-RPC result from either SSE ``event: message`` or JSON body."""
    parsed: dict[str, Any] | None = None
    mime = content_type.split(";", 1)[0].strip().lower()
    if mime == "application/json":
        obj = json.loads(raw_text)
        if isinstance(obj, dict):
            parsed = obj
    else:
        for line in raw_text.splitlines():
            if line.startswith("data: "):
                candidate = json.loads(line[6:])
                if isinstance(candidate, dict):
                    parsed = candidate
                    break
        if parsed is None:
            obj = json.loads(raw_text)
            if isinstance(obj, dict):
                parsed = obj
    if not isinstance(parsed, dict):
        raise AihotRemoteError("aihot_remote_invalid", "AIHOT 远程接口返回结构无效。")
    if parsed.get("error"):
        err = parsed["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise AihotRemoteError("aihot_remote_rpc_error", _str(msg, 200) or "AIHOT RPC 调用失败。")
    result = parsed.get("result")
    if not isinstance(result, dict):
        raise AihotRemoteError("aihot_remote_invalid", "AIHOT 远程结果缺失。")
    if result.get("isError"):
        content = result.get("content") or []
        err_text = (
            _str(content[0].get("text"), 200)
            if content and isinstance(content[0], dict)
            else "AIHOT 远端工具返回错误。"
        )
        raise AihotRemoteError("aihot_remote_tool_error", err_text)
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        return sc
    content = result.get("content") or []
    if content and isinstance(content[0], dict) and isinstance(content[0].get("text"), str):
        text = content[0]["text"]
        try:
            decoded = json.loads(text)
            if isinstance(decoded, dict):
                return decoded
        except ValueError:
            return {"text": text}
    raise AihotRemoteError("aihot_remote_empty", "AIHOT 远程结果为空。")


def _normalize_hot_topics(sc: dict[str, Any], retrieved_at: str) -> dict[str, Any]:
    raw_items = sc.get("items") if isinstance(sc.get("items"), list) else []
    topics: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items[:10], start=1):
        if not isinstance(item, dict):
            continue
        title = _str(item.get("title"), 200)
        if not title:
            continue
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        links = item.get("links") if isinstance(item.get("links"), dict) else {}
        source_names = [
            _str(name, 80) for name in (item.get("sourceNames") or [])[:6] if isinstance(name, str)
        ]
        topics.append(
            {
                "rank": int(item.get("rank") or idx),
                "id": _str(item.get("id"), 80),
                "story_id": _str(item.get("storyPublicId"), 80),
                "title": title,
                "source_name": _str(source.get("name"), 100) or "AIHOT",
                "source_count": int(item.get("sourceCount") or 0),
                "signal_count": int(item.get("signalCount") or 0),
                "participant_count": int(item.get("participantCount") or 0),
                "source_names": source_names,
                "latest_at": _str(item.get("latestAt"), 64) or None,
                "original_url": _safe_url(links.get("original")),
                "aihot_url": _safe_url(links.get("aihot")),
                "story_url": _safe_url(links.get("story")),
            }
        )
    return {
        "source": "aihot.news",
        "mode": "remote_mcp",
        "retrieved_at": retrieved_at,
        "count": len(topics),
        "items": topics,
    }


def _normalize_digest(
    kind: Literal["daily", "weekly", "monthly"], sc: dict[str, Any], retrieved_at: str
) -> dict[str, Any]:
    report = sc.get("report") if isinstance(sc.get("report"), dict) else sc
    lead_raw = report.get("lead") if isinstance(report.get("lead"), dict) else {}
    lead = {
        "title": _str(lead_raw.get("title"), 220),
        "summary": _str(lead_raw.get("leadParagraph") or lead_raw.get("summary"), 600),
    }
    sections: list[dict[str, Any]] = []
    for sec in (report.get("sections") or [])[:10]:
        if not isinstance(sec, dict):
            continue
        sec_items: list[dict[str, Any]] = []
        for it in (sec.get("items") or [])[:12]:
            if not isinstance(it, dict):
                continue
            title = _str(it.get("title"), 220)
            if not title:
                continue
            src = it.get("source") if isinstance(it.get("source"), dict) else {}
            links = it.get("links") if isinstance(it.get("links"), dict) else {}
            sec_items.append(
                {
                    "id": _str(it.get("id"), 80),
                    "title": title,
                    "summary": _str(it.get("summary"), 500),
                    "source_name": _str(src.get("name"), 100),
                    "original_url": _safe_url(links.get("original")),
                    "aihot_url": _safe_url(links.get("aihot")),
                }
            )
        if sec_items:
            sections.append({"label": _str(sec.get("label"), 80) or "精选", "items": sec_items})
    flashes: list[dict[str, Any]] = []
    for fl in (report.get("flashes") or [])[:15]:
        if not isinstance(fl, dict):
            continue
        title = _str(fl.get("title") or fl.get("summary"), 220)
        if not title:
            continue
        links = fl.get("links") if isinstance(fl.get("links"), dict) else {}
        flashes.append(
            {
                "id": _str(fl.get("id"), 80),
                "title": title,
                "summary": _str(fl.get("summary"), 360),
                "original_url": _safe_url(links.get("original")),
                "aihot_url": _safe_url(links.get("aihot")),
            }
        )
    links = report.get("links") if isinstance(report.get("links"), dict) else {}
    return {
        "source": "aihot.news",
        "mode": "remote_mcp",
        "kind": kind,
        "date": _str(report.get("date") or report.get("key") or report.get("period"), 40) or None,
        "generated_at": _str(report.get("generatedAt"), 64) or None,
        "retrieved_at": retrieved_at,
        "aihot_url": _safe_url(links.get("aihot")) or "https://aihot.news/",
        "lead": lead,
        "sections": sections,
        "flashes": flashes,
    }


def _normalize_story(story_id: str, sc: dict[str, Any], retrieved_at: str) -> dict[str, Any]:
    story = sc.get("story") if isinstance(sc.get("story"), dict) else sc
    timeline_raw = story.get("timeline") or story.get("developments") or []
    timeline: list[dict[str, Any]] = []
    if isinstance(timeline_raw, list):
        for entry in timeline_raw[:20]:
            if not isinstance(entry, dict):
                continue
            links = entry.get("links") if isinstance(entry.get("links"), dict) else {}
            timeline.append(
                {
                    "title": _str(entry.get("title") or entry.get("summary"), 240),
                    "summary": _str(entry.get("summary") or entry.get("description"), 500),
                    "published_at": _str(
                        entry.get("publishedAt") or entry.get("date") or entry.get("at"), 64
                    )
                    or None,
                    "source_name": _str(
                        (
                            entry.get("source", {}).get("name")
                            if isinstance(entry.get("source"), dict)
                            else entry.get("source")
                        ),
                        100,
                    ),
                    "original_url": _safe_url(links.get("original") or entry.get("url")),
                    "aihot_url": _safe_url(links.get("aihot")),
                }
            )
    links = story.get("links") if isinstance(story.get("links"), dict) else {}
    return {
        "source": "aihot.news",
        "mode": "remote_mcp",
        "story_id": story_id,
        "title": _str(story.get("title"), 240),
        "digest": _str(story.get("digest") or story.get("summary") or story.get("aiDigest"), 1200),
        "why_hot": _str(
            (
                story.get("whyHot", {}).get("summary")
                if isinstance(story.get("whyHot"), dict)
                else story.get("whyHot")
            ),
            400,
        ),
        "latest_at": _str(story.get("latestAt") or story.get("updatedAt"), 64) or None,
        "aihot_url": _safe_url(links.get("story") or links.get("aihot"))
        or f"https://aihot.news/story/{story_id}",
        "timeline": timeline,
        "retrieved_at": retrieved_at,
    }


class AihotRemoteClient:
    """Bounded TTL cache over official anonymous ``https://aihot.news/api/mcp``."""

    def __init__(
        self,
        endpoint: str = AIHOT_MCP_URL,
        *,
        ttl_seconds: int = DEFAULT_TTL_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.endpoint = endpoint
        self.ttl_seconds = ttl_seconds
        self._transport = transport
        self._lock = asyncio.Lock()
        self._cache: OrderedDict[str, dict[str, Any]] = OrderedDict()

    @staticmethod
    def is_enabled() -> bool:
        flag = os.environ.get("RWB_DISABLE_REMOTE_AIHOT", "").strip().lower()
        return flag not in {"1", "true", "yes", "on"}

    async def _call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "User-Agent": "ResearchWorkbench-AIHOT-Remote/1.0",
        }
        client_kwargs: dict[str, Any] = {
            "timeout": REQUEST_TIMEOUT_SECONDS,
            "follow_redirects": False,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport
        try:
            async with (
                httpx.AsyncClient(**client_kwargs) as client,
                client.stream("POST", self.endpoint, json=payload, headers=headers) as response,
            ):
                if response.status_code != 200:
                    raise AihotRemoteError(
                        "aihot_remote_http_error",
                        f"AIHOT 远程接口返回 HTTP {response.status_code}。",
                        status_code=502,
                    )
                buf = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(buf) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise AihotRemoteError(
                            "aihot_remote_too_large", "AIHOT 远程响应超过大小上限。"
                        )
                    buf.extend(chunk)
                raw_text = buf.decode("utf-8", errors="replace")
                return _parse_mcp_payload(response.headers.get("content-type", ""), raw_text)
        except AihotRemoteError:
            raise
        except httpx.TimeoutException as exc:
            raise AihotRemoteError("aihot_remote_timeout", "AIHOT 远程读取超时。", 504) from exc
        except httpx.HTTPError as exc:
            raise AihotRemoteError(
                "aihot_remote_unavailable", "无法连接 aihot.news 远程接口。", 502
            ) from exc
        except (ValueError, TypeError) as exc:
            raise AihotRemoteError("aihot_remote_invalid", "AIHOT 远程响应解析失败。", 502) from exc

    async def _cached(
        self,
        cache_key: str,
        tool_name: str,
        arguments: dict[str, Any],
        normalizer: Any,
        *,
        refresh: bool = False,
    ) -> dict[str, Any]:
        now_mono = time.monotonic()
        entry = self._cache.get(cache_key)
        if entry is not None and not refresh and now_mono - entry["ts"] < self.ttl_seconds:
            self._cache.move_to_end(cache_key)
            return copy.deepcopy(entry["data"])

        async with self._lock:
            now_mono = time.monotonic()
            entry = self._cache.get(cache_key)
            if entry is not None and not refresh and now_mono - entry["ts"] < self.ttl_seconds:
                self._cache.move_to_end(cache_key)
                return copy.deepcopy(entry["data"])
            try:
                sc = await self._call_tool(tool_name, arguments)
                retrieved_at = datetime.now(UTC).isoformat()
                data = normalizer(sc, retrieved_at)
                data["stale"] = False
                self._cache[cache_key] = {"ts": time.monotonic(), "data": data}
                self._cache.move_to_end(cache_key)
                while len(self._cache) > MAX_CACHE_ENTRIES:
                    self._cache.popitem(last=False)
                log.info("aihot_remote_fetched", tool=tool_name)
                return copy.deepcopy(data)
            except AihotRemoteError as exc:
                log.warning("aihot_remote_fetch_failed", tool=tool_name, code=exc.code)
                if entry is not None:
                    stale_copy = copy.deepcopy(entry["data"])
                    stale_copy["stale"] = True
                    return stale_copy
                raise

    async def get_hot_topics(self, *, refresh: bool = False) -> dict[str, Any]:
        return await self._cached(
            "hot_topics:zh",
            "aihot_get_hot_topics",
            {"lang": "zh"},
            _normalize_hot_topics,
            refresh=refresh,
        )

    async def get_digest(
        self,
        kind: Literal["daily", "weekly", "monthly"] = "daily",
        *,
        refresh: bool = False,
    ) -> dict[str, Any]:
        tool_map = {
            "daily": "aihot_get_daily",
            "weekly": "aihot_get_weekly",
            "monthly": "aihot_get_monthly",
        }
        tool_name = tool_map[kind]
        return await self._cached(
            f"digest:{kind}:zh",
            tool_name,
            {"lang": "zh"},
            lambda sc, ts: _normalize_digest(kind, sc, ts),
            refresh=refresh,
        )

    async def get_story(self, story_id: str, *, refresh: bool = False) -> dict[str, Any]:
        if not _UUID_RE.fullmatch(story_id):
            raise AihotRemoteError("aihot_invalid_story_id", "热点故事 ID 格式不正确。", 400)
        return await self._cached(
            f"story:{story_id}:zh",
            "aihot_get_story",
            {"public_id": story_id, "lang": "zh"},
            lambda sc, ts: _normalize_story(story_id, sc, ts),
            refresh=refresh,
        )

    async def summary(self, *, refresh: bool = False) -> dict[str, Any]:
        """Combined Top 10 AI hot topics + latest daily lead for Hot Insights sidebar."""
        topics_task = self.get_hot_topics(refresh=refresh)
        daily_task = self.get_digest("daily", refresh=refresh)
        topics_res, daily_res = await asyncio.gather(
            topics_task, daily_task, return_exceptions=True
        )
        topics_ok = isinstance(topics_res, dict)
        daily_ok = isinstance(daily_res, dict)
        if not topics_ok and not daily_ok:
            if isinstance(topics_res, AihotRemoteError):
                raise topics_res
            raise AihotRemoteError("aihot_remote_unavailable", "AIHOT 远程专题暂不可用。")
        topics = topics_res.get("items", []) if topics_ok else []
        lead = daily_res.get("lead", {}) if daily_ok else {}
        daily_date = daily_res.get("date") if daily_ok else None
        stale = bool(
            (topics_ok and topics_res.get("stale")) or (daily_ok and daily_res.get("stale"))
        )
        summary_text = (
            lead.get("title")
            or (topics[0]["title"] if topics else "")
            or "已直连 aihot.news 官方远程接口，实时同步 AI 行业热点与日报。"
        )
        return {
            "available": True,
            "mode": "remote_mcp",
            "source": "aihot.news",
            "source_url": "https://aihot.news/",
            "stale": stale,
            "retrieved_at": (
                topics_res.get("retrieved_at")
                if topics_ok
                else daily_res.get("retrieved_at") if daily_ok else datetime.now(UTC).isoformat()
            ),
            "daily_date": daily_date,
            "daily_lead": lead,
            "summary": summary_text,
            "hot_topics": topics,
            "badge": f"AI Top {len(topics)} · {daily_date or '实时'}",
            "items": [
                {
                    "event_id": t["story_id"] or t["id"],
                    "story_id": t["story_id"],
                    "rank": t["rank"],
                    "title": t["title"],
                    "quote": f"{t['source_name']} · {t['source_count']} 信源 / {t['signal_count']} 信号",
                    "reason": (
                        " · ".join(t["source_names"][:3]) if t["source_names"] else t["source_name"]
                    ),
                    "original_url": t["original_url"],
                    "aihot_url": t["story_url"] or t["aihot_url"],
                }
                for t in topics[:6]
            ],
        }


_SHARED_AIHOT_REMOTE = AihotRemoteClient()


def get_remote_aihot_client() -> AihotRemoteClient:
    return _SHARED_AIHOT_REMOTE
