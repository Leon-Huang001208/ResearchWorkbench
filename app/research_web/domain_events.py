"""Lightweight in-process domain event bus with fault-isolated subscribers.

Provides synchronous and asynchronous dispatch for Research Web domain lifecycle
events (`lake.sync.completed`, `report.published`, `watchlist.updated`,
`account.offboarded`) with thread-safe subscription management and a bounded
event history ring.
"""

from __future__ import annotations

import asyncio
import inspect
import threading
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from core.observability import get_logger

log = get_logger(__name__)

DomainEventType = Literal[
    "lake.sync.completed",
    "report.published",
    "watchlist.updated",
    "account.offboarded",
]

KNOWN_DOMAIN_EVENTS: frozenset[str] = frozenset(
    {
        "lake.sync.completed",
        "report.published",
        "watchlist.updated",
        "account.offboarded",
    }
)

WILDCARD_TOPIC = "*"

EventHandler = Callable[["DomainEvent"], Any]


@dataclass(frozen=True)
class DomainEvent:
    """Immutable domain event envelope stored in the history ring."""

    event_id: str
    event_type: str
    payload: dict[str, Any]
    source: str
    occurred_at: str
    sequence: int
    correlation_id: str | None = None
    tenant_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "payload": dict(self.payload),
            "source": self.source,
            "occurred_at": self.occurred_at,
            "sequence": self.sequence,
            "correlation_id": self.correlation_id,
            "tenant_id": self.tenant_id,
        }


@dataclass(frozen=True)
class SubscriberError:
    """Structured record of an isolated subscriber failure."""

    subscription_id: str
    subscriber_name: str
    event_id: str
    event_type: str
    error_type: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "subscription_id": self.subscription_id,
            "subscriber_name": self.subscriber_name,
            "event_id": self.event_id,
            "event_type": self.event_type,
            "error_type": self.error_type,
            "message": self.message,
        }


@dataclass(frozen=True)
class PublishResult:
    """Outcome of dispatching a single event across all matching subscribers."""

    event: DomainEvent
    delivered_count: int
    failed_count: int
    errors: tuple[SubscriberError, ...] = ()

    @property
    def ok(self) -> bool:
        return self.failed_count == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.event.to_dict(),
            "delivered_count": self.delivered_count,
            "failed_count": self.failed_count,
            "ok": self.ok,
            "errors": [err.to_dict() for err in self.errors],
        }


@dataclass(frozen=True)
class _SubscriberRecord:
    subscription_id: str
    topic: str
    handler: EventHandler
    name: str
    is_async: bool


@dataclass
class SubscriptionHandle:
    """Handle returned by `subscribe()` allowing idempotent unsubscribe."""

    subscription_id: str
    topic: str
    name: str
    _unsubscribe_fn: Callable[[str], bool] = field(repr=False)

    def unsubscribe(self) -> bool:
        return self._unsubscribe_fn(self.subscription_id)


def _validate_topic(topic: str, *, allow_wildcard: bool) -> str:
    cleaned = topic.strip()
    if not cleaned:
        raise ValueError("event topic must be a non-empty string")
    if cleaned == WILDCARD_TOPIC:
        if not allow_wildcard:
            raise ValueError("wildcard '*' cannot be used as a published event_type")
        return cleaned
    if any(ch.isspace() for ch in cleaned):
        raise ValueError(f"invalid event topic (contains whitespace): {topic!r}")
    return cleaned


def _handler_name(handler: EventHandler, explicit_name: str | None) -> str:
    if explicit_name and explicit_name.strip():
        return explicit_name.strip()
    qualname = getattr(handler, "__qualname__", None)
    if isinstance(qualname, str) and qualname:
        return qualname
    func_name = getattr(handler, "__name__", None)
    if isinstance(func_name, str) and func_name:
        return func_name
    return repr(handler)


class DomainEventBus:
    """Thread-safe sync/async domain event bus with bounded history and fault isolation."""

    def __init__(self, *, max_history: int = 256, strict_topics: bool = False) -> None:
        if max_history < 1:
            raise ValueError("max_history must be >= 1")
        self._max_history = int(max_history)
        self._strict_topics = bool(strict_topics)
        self._lock = threading.RLock()
        self._subscribers: dict[str, list[_SubscriberRecord]] = {}
        self._sub_index: dict[str, str] = {}
        self._history: deque[DomainEvent] = deque(maxlen=self._max_history)
        self._sequence = 0
        self._total_published = 0
        self._total_delivered = 0
        self._total_failed = 0

    @property
    def max_history(self) -> int:
        return self._max_history

    def subscribe(
        self,
        event_type: str,
        handler: EventHandler,
        *,
        name: str | None = None,
    ) -> SubscriptionHandle:
        """Register a sync or async listener for `event_type` (or `'*'`)."""
        if not callable(handler):
            raise TypeError("handler must be callable")
        topic = _validate_topic(event_type, allow_wildcard=True)
        if self._strict_topics and topic != WILDCARD_TOPIC and topic not in KNOWN_DOMAIN_EVENTS:
            raise ValueError(f"unknown domain event type: {topic!r}")

        sub_id = f"sub_{uuid4().hex[:12]}"
        sub_name = _handler_name(handler, name)
        record = _SubscriberRecord(
            subscription_id=sub_id,
            topic=topic,
            handler=handler,
            name=sub_name,
            is_async=inspect.iscoroutinefunction(handler),
        )
        with self._lock:
            self._subscribers.setdefault(topic, []).append(record)
            self._sub_index[sub_id] = topic
        return SubscriptionHandle(
            subscription_id=sub_id,
            topic=topic,
            name=sub_name,
            _unsubscribe_fn=self.unsubscribe,
        )

    def unsubscribe(self, subscription_id: str) -> bool:
        """Remove a subscriber by subscription id; returns True if removed."""
        with self._lock:
            topic = self._sub_index.pop(subscription_id, None)
            if topic is None:
                return False
            listeners = self._subscribers.get(topic)
            if not listeners:
                return False
            updated = [rec for rec in listeners if rec.subscription_id != subscription_id]
            if updated:
                self._subscribers[topic] = updated
            else:
                self._subscribers.pop(topic, None)
            return True

    def subscriber_count(self, event_type: str | None = None) -> int:
        with self._lock:
            if event_type is None:
                return len(self._sub_index)
            topic = _validate_topic(event_type, allow_wildcard=True)
            return len(self._subscribers.get(topic, ()))

    def _prepare_event(
        self,
        event_type: str,
        payload: dict[str, Any] | None,
        *,
        source: str,
        correlation_id: str | None,
        tenant_id: str | None,
    ) -> tuple[DomainEvent, list[_SubscriberRecord]]:
        topic = _validate_topic(event_type, allow_wildcard=False)
        if self._strict_topics and topic not in KNOWN_DOMAIN_EVENTS:
            raise ValueError(f"unknown domain event type: {topic!r}")
        if payload is not None and not isinstance(payload, dict):
            raise TypeError("payload must be a dict or None")

        safe_payload: dict[str, Any] = dict(payload) if payload is not None else {}
        with self._lock:
            self._sequence += 1
            self._total_published += 1
            event = DomainEvent(
                event_id=f"evt_{uuid4().hex[:16]}",
                event_type=topic,
                payload=safe_payload,
                source=source.strip() or "research_web",
                occurred_at=datetime.now(UTC).isoformat(),
                sequence=self._sequence,
                correlation_id=correlation_id,
                tenant_id=tenant_id,
            )
            self._history.append(event)
            matched = list(self._subscribers.get(topic, ()))
            if topic != WILDCARD_TOPIC:
                matched.extend(self._subscribers.get(WILDCARD_TOPIC, ()))
        return event, matched

    def _record_stats(self, delivered: int, failed: int) -> None:
        with self._lock:
            self._total_delivered += delivered
            self._total_failed += failed

    def _make_error(
        self, rec: _SubscriberRecord, event: DomainEvent, exc: BaseException
    ) -> SubscriberError:
        log.warning(
            "domain_event_subscriber_failed",
            event_type=event.event_type,
            event_id=event.event_id,
            subscription_id=rec.subscription_id,
            subscriber_name=rec.name,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        return SubscriberError(
            subscription_id=rec.subscription_id,
            subscriber_name=rec.name,
            event_id=event.event_id,
            event_type=event.event_type,
            error_type=type(exc).__name__,
            message=str(exc),
        )

    def publish(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        source: str = "research_web",
        correlation_id: str | None = None,
        tenant_id: str | None = None,
    ) -> PublishResult:
        """Synchronously publish an event to all matching listeners with fault isolation."""
        event, listeners = self._prepare_event(
            event_type,
            payload,
            source=source,
            correlation_id=correlation_id,
            tenant_id=tenant_id,
        )
        delivered = 0
        errors: list[SubscriberError] = []

        for rec in listeners:
            try:
                result = rec.handler(event)
                if inspect.isawaitable(result):
                    self._run_awaitable_sync(result, rec, event, errors)
                    if errors and errors[-1].subscription_id == rec.subscription_id:
                        continue
                delivered += 1
            except Exception as exc:  # noqa: BLE001 - intentional subscriber fault isolation
                errors.append(self._make_error(rec, event, exc))

        self._record_stats(delivered, len(errors))
        return PublishResult(
            event=event,
            delivered_count=delivered,
            failed_count=len(errors),
            errors=tuple(errors),
        )

    def _run_awaitable_sync(
        self,
        awaitable: Awaitable[Any],
        rec: _SubscriberRecord,
        event: DomainEvent,
        errors: list[SubscriberError],
    ) -> None:
        """Execute an awaitable returned inside sync `publish()` without leaking coroutines."""
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        async def _consume() -> None:
            await awaitable

        if running_loop is None:
            try:
                asyncio.run(_consume())
            except Exception as exc:  # noqa: BLE001 - isolate async handler failure
                errors.append(self._make_error(rec, event, exc))
            return

        # Inside a running event loop: schedule task with attached failure callback
        # so the coroutine is never abandoned unawaited.
        task = running_loop.create_task(_consume())

        def _on_done(done_task: asyncio.Task[None]) -> None:
            if done_task.cancelled():
                return
            exc = done_task.exception()
            if exc is not None:
                self._make_error(rec, event, exc)

        task.add_done_callback(_on_done)

    async def publish_async(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        source: str = "research_web",
        correlation_id: str | None = None,
        tenant_id: str | None = None,
    ) -> PublishResult:
        """Asynchronously publish an event, awaiting async listeners and isolating faults."""
        event, listeners = self._prepare_event(
            event_type,
            payload,
            source=source,
            correlation_id=correlation_id,
            tenant_id=tenant_id,
        )
        delivered = 0
        errors: list[SubscriberError] = []

        for rec in listeners:
            try:
                result = rec.handler(event)
                if inspect.isawaitable(result):
                    await result
                delivered += 1
            except Exception as exc:  # noqa: BLE001 - intentional subscriber fault isolation
                errors.append(self._make_error(rec, event, exc))

        self._record_stats(delivered, len(errors))
        return PublishResult(
            event=event,
            delivered_count=delivered,
            failed_count=len(errors),
            errors=tuple(errors),
        )

    def recent_events(
        self,
        *,
        event_type: str | None = None,
        limit: int | None = None,
    ) -> list[DomainEvent]:
        """Return recent events from the bounded ring buffer (oldest to newest)."""
        if limit is not None and limit < 0:
            raise ValueError("limit must be >= 0")
        with self._lock:
            items = list(self._history)
        if event_type is not None:
            topic = _validate_topic(event_type, allow_wildcard=False)
            items = [evt for evt in items if evt.event_type == topic]
        if limit is not None:
            if limit == 0:
                return []
            items = items[-limit:]
        return items

    def snapshot(self) -> dict[str, Any]:
        """Return live telemetry snapshot for diagnostics and observability."""
        with self._lock:
            topics = {topic: len(recs) for topic, recs in sorted(self._subscribers.items())}
            return {
                "max_history": self._max_history,
                "history_size": len(self._history),
                "sequence": self._sequence,
                "subscriber_count": len(self._sub_index),
                "subscribers_by_topic": topics,
                "total_published": self._total_published,
                "total_delivered": self._total_delivered,
                "total_failed": self._total_failed,
            }


_default_bus_lock = threading.Lock()
_default_bus: DomainEventBus | None = None


def get_domain_event_bus() -> DomainEventBus:
    """Return the process-wide default `DomainEventBus` instance."""
    global _default_bus
    with _default_bus_lock:
        if _default_bus is None:
            _default_bus = DomainEventBus()
        return _default_bus


def reset_domain_event_bus() -> DomainEventBus:
    """Replace and return a fresh default `DomainEventBus` (for tests)."""
    global _default_bus
    with _default_bus_lock:
        _default_bus = DomainEventBus()
        return _default_bus


__all__ = [
    "KNOWN_DOMAIN_EVENTS",
    "WILDCARD_TOPIC",
    "DomainEvent",
    "DomainEventBus",
    "DomainEventType",
    "PublishResult",
    "SubscriberError",
    "SubscriptionHandle",
    "get_domain_event_bus",
    "reset_domain_event_bus",
]
