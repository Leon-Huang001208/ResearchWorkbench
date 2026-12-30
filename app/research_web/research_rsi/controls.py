"""Account and project stops, and dispatch reservations in integer minor units."""

from core.observability import get_logger

from ..store import StoreError
from .contracts import Command, digest, now, persist

log = get_logger(__name__)
_SECTION = "research_rsi_controls"
_BUDGET = "research_rsi_budget"
_DEFAULT = {
    "research_paused": False,
    "simulation_paused": False,
    "revision": 0,
    "reason": "",
    "stop_at": None,
}


def state(store, owner: str) -> dict:
    account = store.data.get(_SECTION, {}).get(owner, {})
    return {
        "revision": account.get("revision", 0),
        "global": account.get("global", _DEFAULT),
        "projects": account.get("projects", {}),
    }


def audit(store, owner: str) -> dict:
    entries = store.data.get(_BUDGET, {}).get(owner, {})
    return {
        **state(store, owner),
        "budget": {
            "entries": entries,
            "reserved": sum(row["reserved"] for row in entries.values()),
            "charged": sum(row["charged"] for row in entries.values()),
        },
    }


def effective(store, owner: str, draft_id: str) -> dict:
    scope = state(store, owner)
    scopes = [scope["global"], scope["projects"].get(draft_id, _DEFAULT)]
    return {
        "revision": max(item["revision"] for item in scopes),
        "research_paused": any(item["research_paused"] for item in scopes),
        "simulation_paused": any(item["simulation_paused"] for item in scopes),
        "stop_at": max((item["stop_at"] for item in scopes if item["stop_at"]), default=None),
    }


def change(drafts, command: Command) -> dict:
    store, owner = drafts.store, drafts.owner
    payload = command.payload
    scope, reason = payload.get("scope"), payload.get("reason")
    draft_id = payload.get("draft_id")
    if (
        command.action not in ("stop", "resume_research")
        or scope not in ("global", "project")
        or not isinstance(reason, str)
        or not 1 <= len(reason.strip()) <= 500
        or set(payload)
        != ({"scope", "reason", "draft_id"} if scope == "project" else {"scope", "reason"})
        or (scope == "project" and not isinstance(draft_id, str))
    ):
        raise StoreError("请核实停止范围和原因", "invalid_control", 422)
    with store.write_lock:
        if scope == "project":
            drafts._row(draft_id)
        account = store.data.get(_SECTION, {}).get(owner, {})
        view = state(store, owner)
        requests = account.get("requests", {})
        if command.replay(requests, command.request_id, view["revision"]):
            return audit(store, owner)
        revision = view["revision"] + 1
        previous = view["global"] if scope == "global" else view["projects"].get(draft_id, _DEFAULT)
        entry = {
            **previous,
            "revision": revision,
            "reason": reason.strip(),
            "research_paused": command.action == "stop",
            "created_at": now(),
        }
        if command.action == "stop":
            entry.update(simulation_paused=True, stop_at=entry["created_at"])
        view["revision"] = revision
        if scope == "global":
            view["global"] = entry
        else:
            view["projects"] = {**view["projects"], draft_id: entry}
        receipt = {
            "fingerprint": digest(command.model_dump()),
            "action": command.action,
            "scope": scope,
            "draft_id": draft_id,
            **entry,
        }
        # Keep a bounded recent history. Older retries still carry a stale
        # revision and cannot replay a stop or a resume against new state.
        recent = {**requests, command.request_id: receipt}
        if len(recent) > 10000:
            recent.pop(min(recent, key=lambda key: recent[key]["revision"]))
        persist(store, _SECTION, owner, {**view, "requests": recent})
        log.info("research_rsi_control", action=command.action, scope=scope, revision=revision)
        return audit(store, owner)


def terms_for(limit, upper_bound, failure_charge) -> dict:
    if (
        not all(type(value) is int for value in (limit, upper_bound, failure_charge))
        or not 0 <= failure_charge <= upper_bound
        or upper_bound <= 0
        or limit <= 0
    ):
        raise StoreError("未设额度、计费上界或失败结算方式", "budget_unset", 409)
    return {"limit": limit, "upper_bound": upper_bound, "failure_charge": failure_charge}


def reserve(
    store,
    owner: str,
    request_id: str,
    limit: int,
    upper_bound: int,
    failure_charge: int,
    *,
    draft_id: str | None = None,
) -> dict:
    terms = terms_for(limit, upper_bound, failure_charge)
    with store.write_lock:
        entries = store.data.get(_BUDGET, {}).get(owner, {})
        previous = entries.get(request_id)
        if previous:
            if any(previous[k] != v for k, v in terms.items()):
                raise StoreError("预留约定不一致", "request_conflict", 409)
            return previous
        if len(entries) >= 10000:
            raise StoreError("费用流水已达上限，请核对归档", "budget_capacity", 409)
        if sum(row["reserved"] + row["charged"] for row in entries.values()) + upper_bound > limit:
            raise StoreError("剩余额度不足", "budget_exceeded", 409)
        entry = {
            **terms,
            "status": "reserved",
            "reserved": upper_bound,
            "charged": 0,
            "created_at": now(),
            "draft_id": draft_id,
        }
        persist(store, _BUDGET, owner, {**entries, request_id: entry})
        return entry


def settle(store, owner: str, request_id: str, outcome: str, amount: int | None = None) -> dict:
    with store.write_lock:
        entries = store.data.get(_BUDGET, {}).get(owner, {})
        previous = entries.get(request_id)
        if not previous:
            raise StoreError("缺少原预留", "reservation_missing", 404)
        if outcome == "failed":
            amount = previous["failure_charge"]
        elif outcome == "unknown":
            amount = 0
        elif (
            outcome != "success"
            or type(amount) is not int
            or not 0 <= amount <= previous["upper_bound"]
        ):
            raise StoreError("结算金额或状态不符", "invalid_settlement", 422)
        if previous["status"] == outcome and previous["charged"] == amount:
            return previous
        if previous["status"] in ("failed", "success", "free"):
            raise StoreError("已按其他回执结算", "settlement_conflict", 409)
        entry = {
            **previous,
            "status": outcome,
            "charged": amount,
            "reserved": previous["upper_bound"] if outcome == "unknown" else 0,
            "updated_at": now(),
        }
        persist(store, _BUDGET, owner, {**entries, request_id: entry})
        return entry


def paused(stop: dict, records: list, start_id: str | None) -> bool:
    return (
        bool(start_id)
        and stop["simulation_paused"]
        and not any(
            (
                (r["action"] == "resume" and start_id in r["inputs"])
                or (r["action"] == "start" and r["id"] == start_id)
            )
            and r["created_at"] > stop["stop_at"]
            and r["result"]["status"] == "complete"
            and r["result"]["state"] == "running"
            for r in records
        )
    )


def check(stop: dict, records: list, command: Command) -> None:
    action, payload = command.action, command.payload
    if is_receipt(command):
        return
    if stop["research_paused"] or (
        action == "event" and paused(stop, records, payload.get("start_id"))
    ):
        raise StoreError("当前范围已停止，请核实后单独恢复", "research_stopped", 409)
    if (
        action == "resume"
        and stop["stop_at"]
        and not any(
            r["id"] == payload.get("reconciliation_id")
            and r["action"] == "reconcile"
            and r["created_at"] > stop["stop_at"]
            for r in records
        )
    ):
        raise StoreError("停止后请重新对账", "reconciliation_required", 409)


def claim(store, owner, key, policy, draft_id):
    """A dropped response must never grant a second dispatch for a reserved key."""
    with store.write_lock:
        entries = store.data.get(_BUDGET, {}).get(owner, {})
        if key in entries:
            raise StoreError("该次费用已登记，请核对回执", "dispatch_conflict", 409)
        if policy.get("free") is True:
            if len(entries) >= 10000:
                raise StoreError("派发流水已达上限，请核对归档", "budget_capacity", 409)
            entry = {
                "status": "free",
                "draft_id": draft_id,
                "created_at": now(),
                "reserved": 0,
                "charged": 0,
                "upper_bound": 0,
                "failure_charge": 0,
                "limit": 0,
            }
            persist(store, _BUDGET, owner, {**entries, key: entry})
            return
        reserve(
            store,
            owner,
            key,
            policy.get("limit"),
            policy.get("upper_bound"),
            policy.get("failure_charge"),
            draft_id=draft_id,
        )


def is_receipt(command: Command) -> bool:
    event = command.payload.get("event")
    return command.action == "reconcile" or (
        command.action == "event"
        and isinstance(event, dict)
        and event.get("kind") in ("fill", "cancel", "settle", "end")
    )
