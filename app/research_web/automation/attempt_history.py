"""Classify persisted delivery evidence without manufacturing receipts or retry intent."""


def history_kind(row: dict, *, allow_handoff: bool = False) -> str | None:
    snapshot = row.get("definition_snapshot") or {}
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("delivery"), dict):
        return None
    channels = snapshot["delivery"].get("channel_ids", [])
    if (
        not isinstance(channels, list)
        or not all(isinstance(k, str) and k for k in channels)
        or len(set(channels)) != len(channels)
    ):
        return None
    targets = row.get("delivery_targets")
    guarded = "readiness_wait_minutes" in snapshot
    if "delivery_receipts" in row:
        receipts = row["delivery_receipts"]
        if (
            "delivery_event_sha256" in row
            or not isinstance(receipts, dict)
            or not set(receipts) <= set(channels)
        ):
            return None
        if guarded:
            if (
                not isinstance(targets, dict)
                or set(targets) != set(channels)
                or not all(isinstance(v, str) and len(v) == 64 for v in targets.values())
            ):
                return None
        elif (not allow_handoff and "delivery_retry_target" in row) or (
            "delivery_targets" in row
            and (
                not isinstance(targets, dict)
                or not set(targets) <= set(channels)
                or not all(isinstance(v, str) and len(v) == 64 for v in targets.values())
            )
        ):
            return None
        if any(
            not isinstance(t, dict)
            or type(t.get("attempts")) is not int
            or t.get("status")
            not in (
                "pending",
                "sending",
                "delivered",
                "failed",
                "unknown",
                "not_delivered",
                "accepted",
                "paused",
            )
            for t in receipts.values()
        ):
            return None
        return "receipts"
    if (
        guarded
        or "delivery_retry_target" in row
        or not row.get("delivery_event_sha256")
        or not isinstance(targets, dict)
        or not targets
        or set(targets) != set(channels)
    ):
        return None
    ids = set()
    for t in targets.values():
        if not isinstance(t, dict) or not isinstance(t.get("attempts"), list):
            return None
        attempts = t["attempts"]
        state = t.get("status")
        if state not in (
            "pending",
            "sending",
            "unknown",
            "accepted",
            "delivered",
            "signed",
            "not_sent",
            "not_delivered",
            "failed",
        ):
            return None
        if not attempts and state not in ("pending", "failed"):
            return None
        for a in attempts:
            if (
                not isinstance(a, dict)
                or not isinstance(a.get("id"), str)
                or not a["id"]
                or a["id"] in ids
            ):
                return None
            ids.add(a["id"])
        if attempts and (
            any(a.get("status") not in ("not_sent", "not_delivered") for a in attempts[:-1])
            or attempts[-1].get("status") != state
        ):
            return None
    return "attempts"


def resumable(row: dict) -> bool:
    if (
        row.get("delivery_status") == "unknown"
        and row.get("delivery_failure_code") == "delivery_history_missing"
    ):
        return history_kind(row) == "receipts" and "delivery_retry_target" not in row
    if row.get("delivery_status") != "failed":
        return False
    kind = history_kind(row)
    if kind == "attempts":
        return (
            row.get("delivery_failure_code")
            in (None, "delivery_failed", "storage_unavailable", "delivery_unconfirmed")
            and any(t["status"] in ("pending", "sending") for t in row["delivery_targets"].values())
            and any(t["attempts"] for t in row["delivery_targets"].values())
        )
    if (
        kind == "receipts"
        and "readiness_wait_minutes" not in row["definition_snapshot"]
        and row.get("delivery_failure_code") == "storage_unavailable"
        and "delivery_retry_target" not in row
    ):
        receipts = row["delivery_receipts"]
        return bool(receipts) and set(receipts) < set(
            row["definition_snapshot"]["delivery"]["channel_ids"]
        )
    return False


def summarize_delivery(run: dict) -> None:
    targets = list(run["delivery_targets"].values())
    states = {target["status"] for target in targets}
    if states & {"pending", "sending"}:
        state = "pending"
    elif "unknown" in states:
        state = "unknown"
    elif states <= {"accepted", "delivered", "signed"}:
        state = (
            "signed"
            if states == {"signed"}
            else ("accepted" if "accepted" in states else "delivered")
        )
    else:
        state = "failed"
    run.update(
        delivery_status=state,
        delivery_attempts=max((len(t["attempts"]) for t in targets), default=0),
        delivery_failure_code=(
            "delivery_unknown"
            if state == "unknown"
            else next((t["failure_code"] for t in targets if t.get("failure_code")), None)
        ),
    )
