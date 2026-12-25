"""Last synchronous check for one fixed customer PDF. No transport or persistence."""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass

from core.observability import get_logger

from ..store import StoreError

log = get_logger(__name__)


@dataclass(frozen=True)
class LiveDelivery:
    scope: dict
    execution: dict
    report: dict
    authorized: bool
    group_ready: bool
    plan_target: dict


def _plan_digest(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def _matches(live: LiveDelivery, event: dict, filename: str, digest: str) -> bool:
    scope, execution, report = live.scope, live.execution, live.report
    manifest = scope["manifest"]
    target = execution["delivery_targets"][scope["channel_id"]]
    mode = report.get("execution_mode", "native")
    if (
        mode not in ("native", "external_harness")
        or report.get("execution_purpose", "formal") != "formal"
    ):
        return False
    if mode == "native" and not report.get("session_id"):
        return False
    binding = report[
        "external_finalization_binding" if mode == "external_harness" else "finalization_binding"
    ]
    if "attachments" in event and event["attachments"] != manifest["files"]:
        return False
    plan = live.plan_target
    if (
        plan["id"] != scope["target_id"]
        or plan["channel"] not in ("email", "feishu", "wecom")
        or plan["content_profile"] != "customer_final_pdf"
        or plan["version_mode"] != "pinned_version"
        or plan["formats"] != ["pdf"]
        or plan["require_finalized"] is not True
        or _plan_digest(plan) != manifest["scope_digest"]
        or (plan.get("expires_at") is not None and not time.time() < plan["expires_at"])
    ):
        return False
    event_hash = hashlib.sha256(
        json.dumps(
            event, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    return (
        live.authorized is True
        and live.group_ready is True
        and report["status"] == "completed"
        and report["finalization_status"] == "finalized"
        and report["id"] == manifest["run_id"] == execution["report_run_id"]
        and manifest["finalized"] is True
        and manifest["approval_digest"] == _plan_digest(binding)
        and manifest["files"] == [{"name": filename, "sha256": digest}]
        and all(
            [f["sha256"] for f in source["artifacts"] if f["name"] == filename] == [digest]
            for source in (binding, report)
        )
        and execution["research_status"] == "completed"
        and execution["id"] == scope["execution_id"]
        and event["event_id"] == "automation-event-" + execution["id"]
        and event_hash == execution["delivery_event_sha256"] == scope["event_sha256"]
        and all(target[k] == scope[k] for k in ("account", "target_id", "revision"))
    )


def check_pdf(
    approval: dict,
    event: dict,
    filename: str,
    *,
    attempt_id: str | None,
    resolve: Callable[[], LiveDelivery],
    read: Callable[[], bytes],
    track: Callable[[dict, dict, dict, str, float], dict],
) -> str:
    """Host holds the execution lock. Read exact staged bytes, then recheck live rights."""
    try:
        if not filename.lower().endswith(".pdf") or any(c in filename for c in ("/", "\\", "\x00")):
            return "blocked"
        frozen = deepcopy(approval)
        first = deepcopy(resolve())
        if first.authorized is not True or first.group_ready is not True:
            return "blocked"
        data = read()
        if not isinstance(data, bytes) or not data.startswith(b"%PDF-"):
            return "blocked"
        digest = hashlib.sha256(data).hexdigest()
        live = resolve()
        if first != live or frozen != approval or not _matches(live, event, filename, digest):
            return "blocked"
        scope, execution = live.scope, live.execution
        target = execution["delivery_targets"][scope["channel_id"]]
        review = track(frozen, scope, execution, execution["id"], time.time())
        if review["state"] != "unchanged":
            return "reapproval" if review["state"] == "reapproval" else "blocked"
        if attempt_id is None:
            if (
                target["status"] == "pending"
                and target["attempts"] == []
                and review["action"] == "verify"
            ):
                return "ready"
        elif (
            isinstance(attempt_id, str)
            and attempt_id.strip()
            and review["action"] == "retry_original"
            and review["attempt_id"] == attempt_id
            and target["attempts"]
            and target["attempts"][-1]["id"] == attempt_id
            and target["status"] == target["attempts"][-1]["status"]
            and all(a["status"] in ("not_sent", "not_delivered") for a in target["attempts"])
        ):
            return "ready"
        return "verify" if review["action"] == "verify" else "hold"
    except (
        StoreError,
        OSError,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        IndexError,
    ) as exc:
        log.warning("delivery_presend_unavailable", error_type=type(exc).__name__)
        return "blocked"


def prepare_pdf(
    manager,
    approval: dict,
    event: dict,
    filename: str,
    *,
    attempt_id: str | None,
    resolve: Callable[[], LiveDelivery],
    read: Callable[[], bytes],
) -> tuple[str, bytes | None]:
    """Host holds the execution lock. Never retain the catalog lock across file I/O."""
    from .delivery_tracking import assess, track
    from .delivery_window import window_state

    catalog = manager.catalog
    frozen = deepcopy(event)
    original = deepcopy(approval)
    try:
        with catalog._exclusive():
            initial = deepcopy(resolve())
            manifest = initial.scope["manifest"]
            run_id = manifest["run_id"]
            revision = manifest["files"][0]["sha256"]

            def clear():
                return window_state(catalog, run_id, revision) == ("clear", 0)

            if not clear() or not _matches(initial, frozen, filename, revision):
                return "blocked", None
            review = assess(original, initial.scope, time.time())
            if review["state"] != "unchanged":
                return review["state"], None
        data = read()
        if type(data) is not bytes or hashlib.sha256(data).hexdigest() != revision:
            return "blocked", None

        def current():
            with catalog._exclusive():
                live = deepcopy(resolve())
                if live != initial or not clear():
                    raise ValueError("delivery state changed")
                return live

        # Reopen the original only for comparison. Dispatch uses the first immutable bytes.
        def compare_original():
            latest = read()
            if type(latest) is not bytes or latest != data:
                raise ValueError("delivery original changed")
            return data

        state = check_pdf(
            original,
            frozen,
            filename,
            attempt_id=attempt_id,
            resolve=current,
            read=compare_original,
            track=track,
        )
        with catalog._exclusive():
            if state == "ready" and resolve() != initial:
                return "blocked", None
            if event != frozen or approval != original or not clear():
                return "blocked", None
            return state, data if state == "ready" else None
    except (
        StoreError,
        OSError,
        KeyError,
        ValueError,
        TypeError,
        AttributeError,
        IndexError,
    ) as exc:
        log.warning("delivery_prepare_unavailable", error_type=type(exc).__name__)
        return "blocked", None
