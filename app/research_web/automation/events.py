"""Account-local event journal. Consumers execute in their owning modules."""

import hashlib
import json
import time
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
from itertools import islice
from typing import Annotated, Literal

from pydantic import Field, model_validator

from core.observability import get_logger

from ..store import Store
from .models import IDENTIFIER_PATTERN, AutomationError, StrictModel

log = get_logger(__name__)
Identifier = Annotated[str, Field(pattern=IDENTIFIER_PATTERN)]
Subscriber = Literal["archive", "analysis", "notify"]
_KEY = "automation_events"
_MAX_DEPTH = 16


class SubscriptionDependency(StrictModel):
    subscriber: Subscriber
    # Omission refers to another subscription on the same event.
    event_id: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None


class BusinessEvent(StrictModel):
    kind: Literal["announcement", "data_update", "research_update"]
    source: Identifier
    object_id: Identifier
    revision: Identifier
    parent_id: Identifier | None = None
    rule_id: Identifier | None = None
    subscribers: list[Subscriber] = Field(min_length=1, max_length=3)

    dependencies: dict[Subscriber, Annotated[list[SubscriptionDependency], Field(min_length=1)]] = (
        Field(default_factory=dict)
    )

    @model_validator(mode="after")
    def validate_links(self):
        if bool(self.parent_id) != bool(self.rule_id):
            raise ValueError("派生事件须同时指定父事件和规则")
        if len(set(self.subscribers)) != len(self.subscribers):
            raise ValueError("订阅不能重复")
        graph = TopologicalSorter()
        for name, refs in self.dependencies.items():
            if name not in self.subscribers:
                raise ValueError("依赖目标必须是已声明的订阅")
            if len({(ref.event_id, ref.subscriber) for ref in refs}) != len(refs):
                raise ValueError("前置订阅不能重复")
            local = [ref.subscriber for ref in refs if ref.event_id is None]
            if not set(local).issubset(self.subscribers):
                raise ValueError("同一事件的前置订阅不存在")
            graph.add(name, *local)
        try:
            graph.prepare()
        except CycleError as exc:
            raise ValueError("订阅依赖不能成环") from exc
        return self


class RetrySubscription(StrictModel):
    attempt: int = Field(ge=1)


class EventJournal:
    def __init__(self, store: Store):
        self.store = store

    def _get(self, event_id: str) -> dict:
        row = self.store.data.get(_KEY, {}).get(event_id)
        if not row:
            raise AutomationError("事件不存在", "event_missing", 404)
        return row

    def _save(self, row: dict) -> dict:
        # Caller holds the Store RLock. Do not mutate the previous snapshot.
        previous = self.store.data.get(_KEY)
        self.store.data[_KEY] = {**(previous or {}), row["id"]: row}
        try:
            self.store.save()
        except Exception:
            if previous is None:
                del self.store.data[_KEY]
            else:
                self.store.data[_KEY] = previous
            log.error("automation_event_save_failed")
            raise
        log.info("automation_event_saved", event_id=row["id"], blocked=bool(row["blocked"]))
        return deepcopy(row)

    def _prerequisite(self, event_id: str, subscriber: Subscriber) -> dict:
        upstream = self._get(event_id)
        item = upstream["subscriptions"].get(subscriber)
        if upstream["blocked"] or not item:
            raise AutomationError("前置订阅不可用", "dependency_unavailable", 409)
        return item

    def publish(self, event: BusinessEvent) -> dict:
        event = BusinessEvent.model_validate(event.model_dump())
        identity = [event.kind, event.source, event.object_id, event.revision]
        event_id = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        with self.store.write_lock:
            chain = []
            blocked = None
            if event.parent_id:
                parent = self._get(event.parent_id)
                if parent["blocked"]:
                    raise AutomationError("父事件已拦截", "parent_blocked", 409)
                chain = [*parent["rules"], event.rule_id]
                if event.rule_id in parent["rules"]:
                    blocked = "rule_cycle"
                elif len(chain) > _MAX_DEPTH:
                    blocked = "depth_limit"
                # A blocked edge must never replace or suppress the original event.
                if blocked:
                    event_id = hashlib.sha256(
                        json.dumps([event_id, event.parent_id, event.rule_id]).encode()
                    ).hexdigest()
            dependencies = (
                {
                    name: [
                        ref.model_dump()
                        for ref in sorted(refs, key=lambda x: (x.event_id or "", x.subscriber))
                    ]
                    for name, refs in event.dependencies.items()
                }
                if not blocked
                else {}
            )
            existing = self.store.data.get(_KEY, {}).get(event_id)
            if existing:
                if existing.get("dependencies", {}) != dependencies:
                    log.warning("automation_dependency_conflict", event_id=event_id)
                    raise AutomationError("同一事件的订阅依赖已冻结", "dependency_conflict", 409)
                return {"duplicate": True, "event": deepcopy(existing)}
            # Earlier events are immutable in identity and cannot point forward.
            if not blocked:
                for refs in event.dependencies.values():
                    for ref in refs:
                        if ref.event_id is not None:
                            self._prerequisite(ref.event_id, ref.subscriber)
            row = {
                **event.model_dump(exclude={"subscribers", "dependencies"}),
                **({"dependencies": dependencies} if dependencies else {}),
                "id": event_id,
                "created_at": time.time(),
                "rules": chain,
                "blocked": blocked,
                "subscriptions": (
                    {}
                    if blocked
                    else {name: {"status": "pending", "attempt": 0} for name in event.subscribers}
                ),
            }
            return {"duplicate": False, "event": self._save(row)}

    def list(self, offset: int, limit: int) -> dict:
        with self.store.write_lock:
            events = self.store.data.get(_KEY, {})
            items = islice(reversed(events.values()), offset, offset + limit)
            return {"items": deepcopy(list(items)), "total": len(events)}

    def transition(
        self,
        event_id: str,
        subscriber: Subscriber,
        action: Literal["claim", "succeed", "fail", "retry"],
        attempt: int,
    ) -> dict:
        """Compare both state and attempt so stale receipts cannot finish a retry."""
        before, after = {
            "claim": ("pending", "running"),
            "succeed": ("running", "succeeded"),
            "fail": ("running", "failed"),
            "retry": ("failed", "pending"),
        }[action]
        with self.store.write_lock:
            row = deepcopy(self._get(event_id))
            item = row["subscriptions"].get(subscriber)
            if not item:
                raise AutomationError("订阅不存在", "subscription_missing", 404)
            if item["status"] != before or item["attempt"] != attempt:
                raise AutomationError("订阅状态已改变，请刷新", "subscription_conflict", 409)
            if action == "claim":
                for ref in row.get("dependencies", {}).get(subscriber, []):
                    prerequisite = self._prerequisite(
                        ref["event_id"] or event_id, ref["subscriber"]
                    )
                    if prerequisite["status"] != "succeeded":
                        log.info(
                            "automation_subscription_waiting",
                            event_id=event_id,
                            subscriber=subscriber,
                        )
                        raise AutomationError("前置订阅尚未成功", "dependency_pending", 409)
            item.update(
                status=after, attempt=attempt + int(action == "claim"), updated_at=time.time()
            )
            return self._save(row)
