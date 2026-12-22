"""Account-local event candidates from server-read Discovery archives."""

from copy import deepcopy
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from .models import UUID_PATTERN, DiscoveryError, Horizon
from .sources import digest, evidence_projection, safe_url, stamp, string

log = get_logger(__name__)
TABLE = "discovery_candidates"


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    feed_id: str = Field(pattern=UUID_PATTERN)
    theme_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,160}$")
    horizon: Horizon = "medium"


class Action(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: int = Field(ge=1)
    group_id: str = Field(pattern="^[a-f0-9]{32}$")
    action: Literal["read", "processed", "split", "authorize", "revoke"]
    source_ids: list[str] = Field(default_factory=list, max_length=100)


def reject(code):
    log.warning("discovery_candidate_rejected", code=code)
    raise DiscoveryError("请核对事件来源、分组和版本", code, 409)


def archive(detail):
    proof = evidence_projection(detail)
    event = proof["event"]
    if len(proof["articles"]) > 100:
        reject("candidate_source_limit")
    sources = {}
    for item in proof["articles"]:
        url = safe_url(item.get("url"))
        publisher = string(item.get("source"), 160).strip()
        key = digest([publisher, item.get("id") or url or digest(item)])
        row = {
            "id": key,
            "publisher": publisher,
            "url": url,
            "title": string(item.get("title"), 300),
            "published_at": stamp(item.get("published_at")),
            "content_sha256": digest(item),
        }
        if key in sources and sources[key] != row:
            reject("candidate_source_conflict")
        sources[key] = row
    verification = event.get("verification")
    verified = (
        isinstance(verification, dict)
        and verification.get("closed_loop") is True
        and verification.get("blockers") == []
    )
    return {
        "title": string(event.get("title"), 300),
        "first_public_at": stamp(event.get("first_public_at")),
        "version": digest(proof),
        "sources": sources,
        "verified": verified,
        "stale": detail.get("cache_stale", False) is not False,
        "scheduled": event.get("lifecycle")
        in ("announced", "scenario", "scheduled", "postponed", "cancelled"),
    }


def group():
    return {
        "id": uuid4().hex,
        "authorized": False,
        "read": False,
        "processed": False,
        "task": None,
        "sources": [],
    }


def published(value):
    return bool(value and "T" in value and datetime.fromisoformat(value) <= datetime.now(UTC))


def evaluate(row, trigger):
    for g in row["groups"]:
        reasons = []
        if not g["authorized"]:
            reasons.append("rule_not_authorized")
        if row["scheduled"] or not published(row["first_public_at"]):
            reasons.append("check_only")
        if row["stale"] or not row["verified"]:
            reasons.append("unverified_archive")
        if not g["sources"] or not all(
            s["publisher"] and s["url"] and s["title"].strip() and published(s["published_at"])
            for s in g["sources"]
        ):
            reasons.append("incomplete_sources")
        g["reasons"] = reasons
        if (
            trigger == g["id"]
            and not reasons
            and g["task"]
            and g["task"]["status"] == "needs_review"
        ):
            g.setdefault("task_history", []).append(g["task"])
            g["task"] = None
        if trigger in ("refresh", g["id"]) and not reasons and not g["task"]:
            g["task"] = {
                "id": uuid4().hex,
                "status": "open",
                "version": row["version"],
                "source_ids": [s["id"] for s in g["sources"]],
                "rule": "verified_archive_v1",
            }
        if g["task"] and (
            g["task"]["version"] != row["version"]
            or g["task"]["source_ids"] != [s["id"] for s in g["sources"]]
            or reasons
        ):
            g["task"]["status"] = "needs_review"


def save(store, event_id, row, trigger):
    old = store.data.get(TABLE, {})
    evaluate(row, trigger)
    if row == old.get(event_id):
        return row
    row["revision"] += 1
    table = {**old, event_id: row}
    if len(table) > 500:
        reject("candidate_limit")
    existed = TABLE in store.data
    store.data[TABLE] = table
    try:
        store.save()
    except Exception:
        if existed:
            store.data[TABLE] = old
        else:
            store.data.pop(TABLE, None)
        raise
    log.info("discovery_candidate_updated", revision=row["revision"])
    return row


async def collect(service, body):
    feed = service.cached_preview(body.feed_id, body.horizon)
    event_id = body.theme_id
    if not any(
        t["id"] == event_id and [m.get("event_id") for m in t["materials"]] == [event_id]
        for t in feed["themes"]
    ):
        reject("candidate_preview_invalid")
    async with service.lock:
        fresh = await service.refresh_theme(body.horizon, event_id, [event_id], candidate=True)
        sources = fresh.pop("sources")
        store = service.store
        with store.write_lock:
            row = deepcopy(store.data.get(TABLE, {}).get(event_id)) or {
                "event_id": event_id,
                "revision": 0,
                "first_seen_at": datetime.now(UTC).isoformat(),
                "groups": [group()],
                "assignments": {},
            }
            changed = row.get("version") != fresh["version"]
            if changed and row["revision"]:
                row["previous_version"] = row["version"]
            row.update(fresh)
            for i, g in enumerate(row["groups"]):
                g["sources"] = [
                    sources[k] for k in sorted(sources) if row["assignments"].get(k, 0) == i
                ]
                if changed:
                    g.update(read=False, processed=False)
            return save(store, event_id, row, "refresh")


def act(store, event_id, body):
    with store.write_lock:
        row = deepcopy(store.data.get(TABLE, {}).get(event_id))
        if not row or row["revision"] != body.expected_revision:
            reject("candidate_revision_conflict")
        g = next((x for x in row["groups"] if x["id"] == body.group_id), None)
        if not g or (body.action != "split" and body.source_ids):
            reject("candidate_action_invalid")
        if body.action == "split":
            keys = set(body.source_ids)
            if (
                not keys
                or len(keys) != len(body.source_ids)
                or not keys < {s["id"] for s in g["sources"]}
                or len(row["groups"]) >= 100
            ):
                reject("candidate_split_invalid")
            child = group()
            child["sources"] = [s for s in g["sources"] if s["id"] in keys]
            row["assignments"].update(dict.fromkeys(keys, len(row["groups"])))
            row["groups"].append(child)
            g.update(
                read=False,
                processed=False,
                authorized=False,
                sources=[s for s in g["sources"] if s["id"] not in keys],
            )
        elif body.action in ("authorize", "revoke"):
            g["authorized"] = body.action == "authorize"
        else:
            g[body.action] = True
        return save(store, event_id, row, g["id"] if body.action == "authorize" else None)
