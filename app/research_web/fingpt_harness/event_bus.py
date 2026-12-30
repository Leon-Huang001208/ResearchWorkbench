"""FinGPT External Harness SSE ring-buffer event bus, live streaming, and completion notifications."""

from __future__ import annotations

import asyncio
import copy
import time
from collections import deque
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from core.observability import get_logger

from .adapters import HarnessAdapter

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)

MAX_EVENT_BUFFER_SIZE = 2000
EVENT_BUFFER_TTL_SECONDS = 3600.0
MAX_BUFFERED_SESSIONS = 128


@dataclass
class _SessionEventStream:
    last_seq: int = 0
    events: deque[tuple[int, str, dict[str, Any]]] = field(
        default_factory=lambda: deque(maxlen=MAX_EVENT_BUFFER_SIZE)
    )
    updated_at: float = field(default_factory=time.monotonic)


@dataclass
class _ActiveTurn:
    session_id: str
    turn_id: str
    harness_id: str
    adapter: HarnessAdapter | None
    task: asyncio.Task[None]
    cancel_requested: bool = False
    started_monotonic: float = field(default_factory=time.monotonic)
    sub_adapters: list[HarnessAdapter] = field(default_factory=list)
    sub_tasks: list[asyncio.Task[Any]] = field(default_factory=list)

    def register_adapter(self, adapter: HarnessAdapter) -> None:
        if adapter is not None and adapter is not self.adapter and adapter not in self.sub_adapters:
            self.sub_adapters.append(adapter)

    def register_task(self, task: asyncio.Task[Any]) -> None:
        if task is not None and task is not self.task and task not in self.sub_tasks:
            self.sub_tasks.append(task)

    def all_adapters(self) -> list[HarnessAdapter]:
        seen: list[HarnessAdapter] = []
        for ad in (self.adapter, *self.sub_adapters):
            if ad is not None and ad not in seen:
                seen.append(ad)
        return seen


def prune_event_buffers(
    event_streams: dict[str, _SessionEventStream],
    *,
    active_turns: dict[str, _ActiveTurn],
    subscribers: dict[str, set[asyncio.Queue[tuple[str, dict[str, Any]]]]],
    now_mono: float,
) -> None:
    """Evict expired or excess idle session event ring buffers."""
    if len(event_streams) <= 16:
        return
    expired = [
        key
        for key, st in event_streams.items()
        if key not in active_turns
        and key not in subscribers
        and (now_mono - st.updated_at) > EVENT_BUFFER_TTL_SECONDS
    ]
    for key in expired:
        event_streams.pop(key, None)
    if len(event_streams) > MAX_BUFFERED_SESSIONS:
        idle_keys = sorted(
            (key for key in event_streams if key not in active_turns and key not in subscribers),
            key=lambda k: event_streams[k].updated_at,
        )
        excess = len(event_streams) - MAX_BUFFERED_SESSIONS
        for key in idle_keys[:excess]:
            event_streams.pop(key, None)


def publish_session_event(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    event_name: str,
    payload: dict[str, Any],
) -> int:
    """Append event to session ring buffer and fan out to all live SSE subscriber queues."""
    now_mono = time.monotonic()
    stream = orch._get_event_stream(sid)
    stream.last_seq += 1
    seq = stream.last_seq
    stream.updated_at = now_mono

    enriched = dict(payload) if isinstance(payload, dict) else {"value": payload}
    enriched["seq"] = seq
    enriched.setdefault("session_id", sid)
    stream.events.append((seq, event_name, enriched))
    orch._prune_event_buffers(now_mono)

    queues = orch._subscribers.get(sid)
    if not queues:
        return seq
    for queue in list(queues):
        try:
            queue.put_nowait((event_name, enriched))
        except asyncio.QueueFull:
            try:
                queue.get_nowait()
                queue.put_nowait((event_name, enriched))
            except (asyncio.QueueEmpty, asyncio.QueueFull):
                pass
    return seq


async def dispatch_completion_notification(
    research_service: Any,
    *,
    session_id: str,
    title: str,
    summary: str,
    status: str,
    channel_ids: list[str],
    harness_name: str,
    model: str,
) -> None:
    """Fail-safe lazy completion notification dispatcher; never raises or blocks turn completion."""
    if not channel_ids:
        return
    try:
        from . import linkages as linkages_mod

        dispatcher = getattr(linkages_mod, "dispatch_completion_notification", None)
        if not callable(dispatcher):
            svc_cls = getattr(linkages_mod, "FinGPTLinkageService", None)
            dispatcher = (
                getattr(svc_cls, "dispatch_completion_notification", None)
                if svc_cls is not None
                else None
            )
        if not callable(dispatcher):
            log.debug(
                "fingpt_completion_notify_unavailable",
                session_id=session_id,
                channel_count=len(channel_ids),
            )
            return
        await asyncio.wait_for(
            dispatcher(
                research_service,
                session_id=session_id,
                title=title,
                summary=summary,
                status=status,
                channel_ids=list(channel_ids),
                harness_name=harness_name,
                model=model,
            ),
            timeout=10.0,
        )
    except Exception as exc:  # noqa: BLE001 - notification must never fail turn completion
        log.warning(
            "fingpt_completion_notify_failed",
            session_id=session_id,
            error_type=type(exc).__name__,
        )


async def stream_session_events(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    after_seq: int = 0,
    turn_id: str | None = None,
    is_disconnected: Callable[[], Any] | None = None,
    heartbeat_seconds: float = 15.0,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    """Replay buffered events (seq > after_seq) and stream live events until turn completion."""
    orch._check_access()
    orch._assert_external_session_row(sid)
    watermark = max(0, int(after_seq))
    target_tid = str(turn_id).strip() if turn_id else None

    def _matches_turn(event_name: str, payload: dict[str, Any]) -> bool:
        if not target_tid:
            return True
        if event_name in {"steered", "snapshot"}:
            return True
        ev_tid = payload.get("turn_id")
        if ev_tid is None:
            return True
        return str(ev_tid) == target_tid

    # Subscribe BEFORE reading the ring buffer so no live events are missed across the handoff.
    queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=512)
    orch._subscribers.setdefault(sid, set()).add(queue)
    try:
        stream = orch._event_streams.get(sid)
        buffered = list(stream.events) if stream is not None else []
        last_yielded_seq = watermark
        saw_terminal = False

        for ev_seq, event_name, payload in buffered:
            if ev_seq <= watermark:
                continue
            if not _matches_turn(event_name, payload):
                continue
            last_yielded_seq = ev_seq
            yield (event_name, payload)
            if event_name == "done":
                saw_terminal = True

        active = orch._active_turns.get(sid)
        is_target_running = (
            active is not None
            and not active.task.done()
            and (not target_tid or active.turn_id == target_tid)
        )
        if not is_target_running:
            if not saw_terminal:
                snap = orch.detail(sid)
                turns = snap.get("turns") or []
                latest_meta = None
                if target_tid:
                    latest_meta = next(
                        (t for t in reversed(turns) if t.get("turn_id") == target_tid), None
                    )
                elif turns:
                    latest_meta = turns[-1]
                final_seq = orch._last_event_seq(sid)
                if latest_meta is not None:
                    yield (
                        "turn_meta",
                        {**copy.deepcopy(latest_meta), "session_id": sid, "seq": final_seq},
                    )
                yield (
                    "done",
                    {
                        "session_id": sid,
                        "turn_id": target_tid
                        or (latest_meta.get("turn_id") if isinstance(latest_meta, dict) else None),
                        "status": snap.get("status") or "idle",
                        "turn_meta": copy.deepcopy(latest_meta),
                        "seq": final_seq,
                        "replayed": True,
                    },
                )
            return

        while True:
            if is_disconnected is not None and await is_disconnected():
                break
            try:
                event_name, payload = await asyncio.wait_for(
                    queue.get(),
                    timeout=heartbeat_seconds,
                )
            except TimeoutError:
                yield ("heartbeat", None)
                cur_active = orch._active_turns.get(sid)
                if cur_active is None or cur_active.task.done():
                    break
                continue

            ev_seq = int(payload.get("seq") or 0)
            if ev_seq and ev_seq <= last_yielded_seq:
                continue
            if not _matches_turn(event_name, payload):
                continue
            if ev_seq:
                last_yielded_seq = ev_seq
            yield (event_name, payload)
            if event_name == "done":
                break
    finally:
        subs = orch._subscribers.get(sid)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                orch._subscribers.pop(sid, None)


async def subscribe_session_events(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    is_disconnected: Callable[[], Any] | None = None,
    heartbeat_seconds: float = 15.0,
) -> AsyncIterator[tuple[str, dict[str, Any] | None]]:
    """Async generator yielding ('snapshot', detail), granular events, or ('heartbeat', None)."""
    orch._check_access()
    orch._assert_external_session_row(sid)
    queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=256)
    orch._subscribers.setdefault(sid, set()).add(queue)
    try:
        yield ("snapshot", orch.detail(sid))
        while True:
            if is_disconnected is not None and await is_disconnected():
                break
            try:
                event_name, payload = await asyncio.wait_for(
                    queue.get(),
                    timeout=heartbeat_seconds,
                )
                yield (event_name, payload)
            except TimeoutError:
                yield ("heartbeat", None)
    finally:
        subs = orch._subscribers.get(sid)
        if subs is not None:
            subs.discard(queue)
            if not subs:
                orch._subscribers.pop(sid, None)
