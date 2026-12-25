"""Explicit promotion of authorized Discovery tasks in the current account."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from ..discovery.sources import digest, safe_url, stamp
from ..store import StoreError

log = get_logger(__name__)
TABLE = "discovery_candidates"


class _TaskRef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    event_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,160}$")
    group_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    task_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    version: str = Field(pattern=r"^[a-f0-9]{64}$")


class DiscoveryClaim(_TaskRef):
    target_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=240)
    body: str = Field(min_length=1, max_length=8000)
    verify_metric: Literal["", "gross_margin_two_increases"] = ""


def _conflict():
    raise StoreError("待办、来源或请求已变化，请重新核对", "discovery_claim_conflict", 409)


def _published(value):
    parsed = stamp(value)
    return parsed and "T" in parsed and datetime.fromisoformat(parsed) <= datetime.now(UTC)


def _current(store, body):
    table = store.data.get(TABLE)
    event = table.get(body.event_id) if isinstance(table, dict) else None
    groups = event.get("groups") if isinstance(event, dict) else None
    if not isinstance(groups, list):
        groups = []
    matches = [g for g in groups if isinstance(g, dict) and g.get("id") == body.group_id]
    group = matches[0] if len(matches) == 1 else None
    if not group or group.get("authorized") is not True:
        raise StoreError("未授权该情报待办", "discovery_claim_denied", 403)
    task = group.get("task") or {}
    sources = group.get("sources") or []
    if (
        not isinstance(task, dict)
        or not isinstance(sources, list)
        or not all(isinstance(s, dict) and isinstance(s.get("title"), str) for s in sources)
        or event.get("event_id") != body.event_id
        or task.get("id") != body.task_id
        or task.get("status") != "open"
        or task.get("rule") != "verified_archive_v1"
        or task.get("version") != body.version
        or event.get("version") != body.version
        or group.get("reasons") != []
        or event.get("scheduled") is not False
        or event.get("stale") is not False
        or event.get("verified") is not True
        or not _published(event.get("first_public_at"))
        or not sources
        or task.get("source_ids") != [s.get("id") for s in sources]
        or not all(
            s.get("id")
            and s.get("content_sha256")
            and s.get("publisher")
            and (s.get("title") or "").strip()
            and safe_url(s.get("url"))
            and _published(s.get("published_at"))
            for s in sources
        )
    ):
        _conflict()
    return event, task, sources


@contextmanager
def condition_guard(account, claim_id):
    """Acquire the account lock before SQLite, just as promotion does."""
    if not claim_id.startswith("intel_"):
        yield None
        return
    if account is None:
        raise StoreError("无法核对情报授权", "discovery_claim_denied", 403)
    with account.write_lock:

        def validate(snapshot):
            origin = snapshot.get("_discovery") if isinstance(snapshot, dict) else None
            if not isinstance(origin, dict):
                _conflict()
            try:
                ref = _TaskRef.model_validate({k: origin.get(k) for k in _TaskRef.model_fields})
            except ValidationError:
                _conflict()
            event, task, sources = _current(account, ref)
            if (
                claim_id != "intel_" + ref.task_id
                or task.get("claim_id") != claim_id
                or origin.get("rule") != task["rule"]
                or origin.get("sources") != sources
                or origin.get("first_public_at") != event["first_public_at"]
            ):
                _conflict()

        yield validate


def promote(logic, body):
    account = logic.research.store
    key = "intel_" + body.task_id
    with account.write_lock:
        event, task, sources = _current(account, body)
        if task.get("claim_id") not in (None, key):
            _conflict()
        origin = {
            "event_id": body.event_id,
            "group_id": body.group_id,
            "task_id": body.task_id,
            "version": body.version,
            "sources": sources,
            "rule": task["rule"],
            "first_public_at": event["first_public_at"],
            "request_hash": digest(body.model_dump(mode="json")),
        }
        store = logic.store
        with store.write_tx() as conn:
            entity = store._find_entity_row(conn, body.target_id)
            if entity is None or entity["archived"]:
                raise StoreError("目标标的不存在或已归档", "logic_entity_not_found", 404)
            row = conn.execute("SELECT * FROM logic_claims WHERE id=?", (key,)).fetchone()
            if row:
                claim = store._serialize_claim(row)
                if (
                    claim["target_id"] != entity["id"]
                    or claim["metrics_snapshot"].get("_discovery") != origin
                ):
                    _conflict()
            else:
                if task.get("claim_id"):
                    _conflict()
                claim = store._insert_claim_in_tx(
                    conn,
                    {
                        "id": key,
                        "target_kind": "entity",
                        "target_id": entity["id"],
                        "title": body.title,
                        "body": body.body,
                        "verify_metric": body.verify_metric,
                        "metrics_snapshot": {"_discovery": origin},
                        "source_type": "media",
                        "source_label": "Golddata / Discovery",
                    },
                )
        if not task.get("claim_id"):
            updated = deepcopy(event)
            group = next(g for g in updated["groups"] if g["id"] == body.group_id)
            group["task"]["claim_id"] = key
            updated["revision"] += 1
            account.data[TABLE][body.event_id] = updated
            try:
                account.save()
            except Exception as exc:
                account.data[TABLE][body.event_id] = event
                log.error("discovery_claim_link_failed", error_type=type(exc).__name__)
                raise StoreError(
                    "主张已保存，请用原请求重试关联", "discovery_claim_link_pending", 503
                ) from exc
            log.info("discovery_claim_linked", claim_id=key)
        return claim
