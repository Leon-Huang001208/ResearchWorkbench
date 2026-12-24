"""Per-view display projection for the pinned DSH session/follow transport."""

import asyncio
from contextlib import aclosing, asynccontextmanager, suppress

from websockets.exceptions import WebSocketException

from core.observability import get_logger

from .client import RuntimeFailure
from .projection import merge_event_records

log = get_logger(__name__)


class LiveAnswer:
    """An unfinished text block is never a persisted assistant message."""

    def __init__(self):
        self.attempt = None
        self.mid = ""
        self.index = 0
        self.blocks: dict[int, str] = {}

    def _text(self, chunk):
        index = chunk.get("index", 0)
        if not isinstance(index, int) or not 0 <= index < 512:
            return False
        if chunk.get("type") == "text-delta" and isinstance(chunk.get("text"), str):
            self.blocks[index] = (self.blocks.get(index, "") + chunk["text"])[:262144]
            return True
        if chunk.get("type") == "block-end":
            block = chunk.get("block") or {}
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                self.blocks[index] = block["text"][:262144]
                return True
        return False

    def accept(self, frame):
        kind = frame.get("type")
        if kind == "start":
            self.blocks.clear()
            self.attempt = frame["attemptId"]
            self.mid = f"assistant-{frame['turn']}-{frame['step']}"
            self.index = 0
            return True
        if not self.attempt or frame.get("attemptId") != self.attempt:
            return False
        if kind == "end" or frame.get("index") != self.index:
            self.attempt = None
            self.blocks.clear()
            return True
        if kind == "chunk":
            self.index += 1
            return self._text(frame["chunk"])
        return False

    def restore(self, baseline):
        active = baseline.get("activeAttempt")
        if active:
            self.accept({**active, "type": "start"})
            self.index = active["nextIndex"]
            for block in active["stream"]:
                if block.get("type") == "text-chunks":
                    self._text({"type": "text-delta", "index": block["index"], "text": "".join(block["texts"])})
                elif block.get("type") == "chunk":
                    self._text(block["chunk"])

    def overlay(self, detail):
        text = "".join(self.blocks[k] for k in sorted(self.blocks))
        if not text or not self.attempt or detail.get("status") != "running":
            return
        if not any(row["id"] == self.mid for row in detail["messages"]):
            detail["messages"].append(
                {"id": self.mid, "role": "assistant", "text": text, "streaming": True}
            )


async def _watch(service, sid, live, changed):
    try:
        async with aclosing(service.client.follow_answer(sid)) as stream:
            async for item in stream:
                kind = item.get("type")
                if kind == "assistant-stream":
                    if live.accept(item["frame"]):
                        changed.set()
                    continue
                if kind == "snapshot":
                    live.restore(item.get("assistantStream") or {})
                    entries = item.get("records", [])
                elif kind == "event":
                    entries = [item]
                else:
                    continue
                cache = service.events.get(sid)
                if cache is None:
                    cache = service.events.setdefault(sid, {})
                merge_event_records(cache, entries)
                if kind == "event" and item["event"]["type"] == "turn/end":
                    service.loaded.discard(sid)
                changed.set()
    except (RuntimeFailure, WebSocketException, OSError, TypeError, KeyError, ValueError, AttributeError):
        log.warning("fingpt_follow_disconnected")
    finally:
        live.blocks.clear()
        changed.set()


@asynccontextmanager
async def observe(service, sid, changed):
    """Subscribe only while an owned FinGPT session has a viewer."""
    live = LiveAnswer()
    task = None
    row = service.store.session(sid)
    if (
        row.get("fingpt_terminal")
        and row.get("session_family") != "external_harness"
        and row.get("execution_engine") not in {"alphadesk", "external_harness"}
        and hasattr(service.client, "follow_answer")
    ):
        task = asyncio.create_task(_watch(service, sid, live, changed))
    try:
        yield live
    finally:
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
