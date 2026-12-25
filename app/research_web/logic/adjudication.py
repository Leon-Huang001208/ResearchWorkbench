"""Server-owned promotion identity, PIT observations and human decisions."""

import hashlib
import itertools
import json
import math
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..store import StoreError

log = get_logger(__name__)
RULE = "gross_margin_two_increases"
STATE_KEY = "_rwb_logic_condition_v1"


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    expected_version: str = Field(pattern="^[a-f0-9]{64}$")
    decision: Literal["maintain", "revise", "withdraw", "archive_invalid"]
    reason: str = Field(min_length=1, max_length=1000)
    revised_body: str | None = Field(default=None, min_length=1, max_length=8000)


def fingerprint(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def deny():
    log.warning("logic_asset_promotion_denied")
    raise StoreError("资产笔记尚未匹配或无权限", "logic_asset_denied", 403)


def promote(store, body, ref, space_id, authorize, *, account_root, existing_id=None, patch=None):
    if (
        not isinstance(account_root, Path)
        or store.root.resolve() != account_root.resolve() / "logic"
    ):
        deny()
    account = fingerprint(str(account_root.resolve()))
    note = body.intake_batch_id
    if (
        not isinstance(space_id, str)
        or not space_id.strip()
        or not note
        or not note.strip()
        or body.target_kind != "entity"
    ):
        deny()
    if not isinstance(ref, dict) or set(ref) != {
        "scope",
        "issuer_id",
        "security_id",
        "fund_id",
        "match_status",
        "reference_version",
    }:
        deny()
    scope = ref["scope"]
    if scope not in ("issuer", "security", "fund") or ref["match_status"] != "matched":
        deny()
    for k in ("issuer_id", "security_id", "fund_id", "reference_version"):
        if ref[k] is None and k not in (scope + "_id", "reference_version"):
            continue
        if (
            k not in (scope + "_id", "security_id", "reference_version")
            or not isinstance(ref[k], str)
            or not ref[k].strip()
        ):
            deny()
    data = body.model_dump(mode="json")
    legacy_key = "asset_" + fingerprint([space_id, note])[:40]
    key = "asset_" + fingerprint([account, space_id, note])[:40]
    if existing_id is not None and existing_id != key:
        deny()
    ref = dict(ref)
    original = fingerprint([data, ref])
    with store.write_tx() as conn:
        try:
            allowed = authorize(space_id)
        except Exception as exc:
            log.warning("logic_asset_authorization_failed", error_type=type(exc).__name__)
            raise StoreError("无法确认笔记权限", "logic_asset_denied", 403) from exc
        if allowed is not True:
            deny()
        if conn.execute("SELECT 1 FROM logic_claims WHERE id=?", (legacy_key,)).fetchone():
            deny()
        entity = store._find_entity_row(conn, data["target_id"])
        if entity is None:
            raise StoreError("目标标的不存在", "logic_entity_not_found", 404)
        binding = {
            "account": account,
            "space_id": space_id,
            "note_id": note,
            "target_id": entity["id"],
            "symbol": entity["symbol"],
            "asset_ref": ref,
            "original": original,
        }
        row = conn.execute("SELECT * FROM logic_claims WHERE id=?", (key,)).fetchone()
        if row:
            try:
                saved = json.loads(row["metrics_snapshot_json"])["_promotion"]
            except (KeyError, TypeError, ValueError):
                deny()
            if (
                not isinstance(saved, dict)
                or saved.get("account") != binding["account"]
                or saved.get("space_id") != space_id
                or saved.get("note_id") != note
                or row["intake_batch_id"] != note
                or row["target_kind"] != "entity"
                or row["target_id"] != entity["id"]
                or row["source_id"] is not None
                or row["source_label"] != data["source_label"]
                or row["conflict_group_id"]
            ):
                deny()
            if saved != binding:
                raise StoreError("笔记内容或冻结引用已变化", "logic_asset_conflict", 409)
            if patch is None:
                return store._serialize_claim(row)
            return store._update_claim_in_tx(
                conn, row, patch.model_dump(mode="json", exclude_unset=True), promoted=True
            )
        if existing_id is not None or patch is not None:
            deny()
        data.update(id=key, target_id=entity["id"])
        return store._insert_claim_in_tx(conn, data, promotion=binding)


def available(value, cutoff):
    if not isinstance(value, str):
        return False
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        return False
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant <= cutoff


def observation(layer):
    cutoff = datetime.now(UTC)
    periods = layer.get("financial_periods") or {}
    points = []
    for day in sorted(periods, reverse=True):
        try:
            end = date.fromisoformat(day)
        except ValueError:
            continue
        if end.strftime("%m-%d") not in ("03-31", "06-30", "09-30", "12-31"):
            continue
        item = periods[day]
        value = item.get("gross_margin_pct")
        valid = (
            type(value) in (int, float)
            and math.isfinite(value)
            and available(item.get("margin_available_at"), cutoff)
        )
        points.append(
            {
                "period": day,
                "quarter": end.year * 4 + end.month // 3,
                "value": value if valid else None,
                "source": item.get("margin_source"),
                "available_at": item.get("margin_available_at"),
            }
        )
        if len(points) == 3:
            break
    points.reverse()
    support = []
    opposition = []
    for a, b in itertools.pairwise(points):
        if b["quarter"] - a["quarter"] != 1 or not all(
            p["value"] is not None and p["source"] and p["available_at"] for p in (a, b)
        ):
            continue
        (support if b["value"] > a["value"] else opposition).append([a["period"], b["period"]])
    result = "insufficient"
    if layer.get("available") and len(support) + len(opposition) == 2:
        result = "unmet" if opposition else "met"
    return {
        "rule": RULE,
        "result": result,
        "points": points,
        "support": support,
        "opposition": opposition,
    }


def condition_state(snapshot):
    state = snapshot.get(STATE_KEY) if isinstance(snapshot, dict) else None
    if not isinstance(state, dict):
        return None
    obs = state.get("observation")
    seq = state.get("check_seq")
    if (
        type(state.get("pending")) is not bool
        or not isinstance(state.get("history"), list)
        or not isinstance(state.get("superseded", []), list)
        or not isinstance(state.get("checked_at"), str)
        or (seq is not None and (type(seq) is not int or seq < 1))
        or not isinstance(obs, dict)
        or obs.get("rule") != RULE
        or obs.get("result") not in ("met", "unmet", "insufficient")
        or not all(isinstance(obs.get(k), list) for k in ("points", "support", "opposition"))
    ):
        return None
    return state


def version(claim):
    return fingerprint(
        [
            claim["id"],
            claim["title"],
            claim["body"],
            claim["stance"],
            claim["status"],
            claim["verify_metric"],
            condition_state(claim["metrics_snapshot"]),
        ]
    )


def transition(claim, observed, review, now):
    snap = claim["metrics_snapshot"]
    state = condition_state(snap)
    if state is None:
        state = snap[STATE_KEY] = {"history": []}
    updates = {}
    if review:
        if not state.get("pending") or review.expected_version != version(claim):
            raise StoreError("复核版本已变化", "logic_review_conflict", 409)
        if (review.decision == "revise") != (review.revised_body is not None):
            raise StoreError("修订时须提交新正文", "logic_review_invalid", 422)
        if review.decision == "archive_invalid":
            archived_entry = {
                "at": now,
                "reason": review.reason,
                "checked_at": state["checked_at"],
                "observation": state["observation"],
                "previous_body": claim["body"],
            }
            if "check_seq" in state:
                archived_entry["check_seq"] = state["check_seq"]
            state.setdefault("archived_invalid", []).append(archived_entry)
            state.update(pending=False, invalidated=True)
            return {}
        state["history"].append(
            {
                "at": now,
                "decision": review.decision,
                "reason": review.reason,
                "observation": state["observation"],
                "previous_body": claim["body"],
                "revised_body": review.revised_body,
            }
        )
        state["pending"] = False
        updates["status_reason"] = review.reason
        if review.decision == "withdraw":
            updates["status"] = "dismissed"
        if review.decision == "revise":
            updates.update(body=review.revised_body, status="open")
    else:
        if (
            claim["target_kind"] != "entity"
            or claim["verify_metric"] != RULE
            or claim["status"] == "dismissed"
        ):
            raise StoreError("主张未启用此条件", "logic_condition_invalid", 409)
        if not state.pop("invalidated", False) and state.get("observation") == observed:
            return None
        if state.get("pending"):
            superseded_entry = {
                "checked_at": state["checked_at"],
                "observation": state["observation"],
            }
            if "check_seq" in state:
                superseded_entry["check_seq"] = state["check_seq"]
            state.setdefault("superseded", []).append(superseded_entry)
        state.update(
            observation=observed,
            pending=True,
            checked_at=now,
            check_seq=state.get("check_seq", 0) + 1,
        )
    return updates
