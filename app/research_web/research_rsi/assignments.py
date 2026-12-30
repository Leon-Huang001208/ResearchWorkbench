"""Independent review grants limited to the frozen research evidence."""

from datetime import UTC, datetime

from ..research_drafts import ResearchDrafts
from ..store import StoreError

_VISIBLE = {"extract", "verify", "check_data", "assign_review", "reproduce", "compare", "review"}


def authorize(store, owner: str, draft: dict, payload: dict) -> dict:
    reviewer = payload.get("reviewer_id")
    try:
        expires = datetime.fromisoformat(payload["expires_at"])
        if expires.tzinfo is None or set(payload) != {"reviewer_id", "expires_at"}:
            raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise StoreError("请填写独立复核账号和带时区的截止时间", "invalid_assignment", 422) from exc
    if expires <= datetime.now(UTC):
        raise StoreError("复核期限已过", "assignment_expired", 403)
    # Samples are public, so they need separate evidence of a signed-in account.
    # Real material instead requires the reviewer's own authenticated upload.
    source = draft["source"]
    if (
        not isinstance(reviewer, str)
        or not reviewer
        or owner == reviewer
        or (
            source["sample"]
            and not store.data.get("research_drafts", {}).get(reviewer, {}).get("items")
        )
    ):
        raise StoreError("请指定已核实的独立账号", "reviewer_required", 403)
    ResearchDrafts(store, reviewer).resolve(source["source_id"], source["version"])
    return {"reviewer_id": reviewer, "expires_at": expires.astimezone(UTC).isoformat()}


def active(store, owner: str, draft: dict, records: list, assignment_id: str) -> dict:
    latest = next((r for r in reversed(records) if r["action"] == "assign_review"), None)
    if not latest or latest["id"] != assignment_id:
        raise StoreError("复核分配已失效", "assignment_stale", 409)
    result = latest["result"]
    grant = authorize(store, owner, draft, {k: result[k] for k in ("reviewer_id", "expires_at")})
    return {
        "assignment_id": assignment_id,
        **grant,
        "run_ids": [
            r["id"]
            for r in records
            if r["action"] == "reproduce"
            and assignment_id in r["inputs"]
            and r["result"]["status"] == "complete"
        ],
    }


def find(store, actor: str, assignment_id: str | None = None):
    for owner, projects in store.data.get("research_rsi", {}).items():
        for draft_id, project in projects.items():
            grant = next(
                (r for r in reversed(project["records"]) if r["action"] == "assign_review"), None
            )
            if (
                grant
                and grant["result"]["reviewer_id"] == actor
                and (assignment_id is None or assignment_id == grant["id"])
            ):
                yield owner, draft_id, grant["id"]


def limited(view: dict, grant: dict) -> dict:
    # Follow the assigned runs back to their frozen inputs. A subsequent
    # extraction does not implicitly extend the reviewer's access.
    visible = {grant["assignment_id"], *grant["run_ids"]}
    for row in reversed(view["records"]):
        if row["id"] in visible:
            visible.update(row["inputs"])
        elif (
            row["action"] == "review"
            and row["actor"] == grant["reviewer_id"]
            and row["result"]["run_id"] in grant["run_ids"]
        ):
            visible.add(row["id"])
    records = [
        {k: v for k, v in r.items() if k not in ("question", "policy_digest", "dispatch_id")}
        for r in view["records"]
        if r["current"]
        and r["action"] in _VISIBLE
        and (r["id"] in visible or r["action"] == "reproduce")
    ]
    return {
        "draft_id": view["draft_id"],
        "revision": view["revision"],
        "mode": view["mode"],
        "assignment_id": grant["assignment_id"],
        "run_ids": grant["run_ids"],
        "expires_at": grant["expires_at"],
        "records": records,
        "allowed_actions": (
            ["review"] if grant["run_ids"] and not view["controls"]["research_paused"] else []
        ),
        "gaps": [gap for row in records for gap in row["result"]["gaps"]],
    }
