"""Read-only management home projection from current, tenant-scoped run snapshots."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from core.observability import get_logger

from .multiuser.accounts import Account

log = get_logger(__name__)


@dataclass(frozen=True)
class ImpactSource:
    tenant_id: str
    runs: Mapping[str, dict[str, Any]]
    reports: Mapping[str, dict[str, Any]]
    # Current object policy, never a role or an assignment supplied by the page.
    permits: Callable[[str, str, str, str], bool]
    responsible: Callable[[str], str | None]


def _report(run, source, allowed):
    ref = run.get("report_run_id")
    if not isinstance(ref, str) or not ref or not allowed("report", ref, "read"):
        return None
    report = source.reports.get(ref)
    snapshot = run.get("definition_snapshot")
    if not isinstance(report, dict) or not isinstance(snapshot, dict):
        return None
    target = snapshot.get("target")
    if (
        not isinstance(target, dict)
        or target.get("kind") != "report_workflow"
        or not isinstance(target.get("id"), str)
        or not target["id"]
        or type(target.get("version")) is not int
        or target["version"] < 1
        or type(report.get("version")) is not int
        or report.get("id") != ref
        or report.get("workflow_id") != target["id"]
        or report["version"] != target["version"]
    ):
        return None
    return report


def _impact_status(run):
    status = run.get("research_status")
    if status == "completed":
        if run.get("delivery_status") == "failed":
            return "failed"
        if (
            run.get("discovery_accepted") is False
            and run.get("discovery_notification") == "action_required"
        ):
            return "action_required"
    if status in (
        "blocked_version",
        "failed",
        "interrupted",
        "blocked",
        "incomplete",
        "invalid",
        "disconnected",
    ):
        return status
    return None


def _impact_reason(status, code):
    if code in ("service_stopped", "service_restarted"):
        return code
    if status == "action_required":
        return "discovery_not_accepted"
    if status == "blocked" and code in (
        "discovery_previous_run_unconfirmed",
        "discovery_daily_model_limit",
    ):
        return code
    if status == "interrupted" and code == "discovery_execution_unknown":
        return code
    if status == "failed" and code == "discovery_execution_not_accepted":
        return code
    if status == "blocked_version" and code == status:
        return status
    if code == f"session_{status}":
        return code
    return "unknown"


def management_impact(account: Account, source: ImpactSource) -> dict:
    """Call per request with the gateway account and matching backend snapshot."""
    if (
        not isinstance(account, Account)
        or account.enabled is not True
        or account.role not in ("admin", "user")
        or not account.id
        or account.id != source.tenant_id
    ):
        log.warning("system_impact_scope_denied")
        raise PermissionError("impact_scope_denied")

    def allowed(kind, key, action):
        return source.permits(account.id, kind, key, action) is True

    tasks = []
    for key, run in source.runs.items():
        if not isinstance(key, str) or not key or not isinstance(run, dict) or run.get("id") != key:
            continue
        if not allowed("run", key, "read"):
            continue
        status = _impact_status(run)
        if status is None:
            continue
        delivery = (
            run.get("research_status") == "completed" and run.get("delivery_status") == "failed"
        )
        code = run.get("delivery_failure_code" if delivery else "failure_code")
        reason = _impact_reason(status, code)
        report = _report(run, source, allowed)
        if (
            report
            and not delivery
            and status == "failed"
            and report.get("status") == "failed"
            and code == "report_failed"
        ):
            reason = "report_failed"
        owner = source.responsible(key) if allowed("run", key, "view_responsible") else None
        actions = []
        if report:
            actions.append("view_report")
        if not delivery and status == "failed" and allowed("run", key, "retry"):
            actions.append("retry")
        item = {
            "run_id": key,
            "stage": "delivery" if delivery else "research",
            "status": status,
            "reason": reason,
            "responsible": owner if isinstance(owner, str) and owner.strip() else None,
            "actions": actions,
        }
        if account.role == "admin" and allowed("run", key, "diagnose"):
            attempts = run.get("delivery_attempts")
            item["technical"] = {
                "report_link_verified": bool(report),
                "delivery_attempts": attempts if type(attempts) is int and attempts >= 0 else None,
            }
        tasks.append(item)
    return {"tasks": tasks}


def tenant_snapshot(user_id, automations):
    """Read only runs bound to the current tenant's approved tracking definitions."""
    runs = {}
    with automations.definition_lock:
        if automations.eligibility is None:
            raise PermissionError("impact_scope_denied")
        definitions = {
            row["id"]: automations._definition_snapshot(row)
            for row in automations.list()["items"]
            if row.get("workspace_id") == "research" and automations._eligible(row)
        }
        for row in automations.list_runs()["items"]:
            snapshot = row.get("definition_snapshot")
            if not isinstance(snapshot, dict) or snapshot != definitions.get(
                row.get("automation_id")
            ):
                continue
            if _impact_status(row) is None:
                continue
            run = {
                key: row.get(key)
                for key in (
                    "id",
                    "research_status",
                    "discovery_accepted",
                    "discovery_notification",
                    "delivery_status",
                    "failure_code",
                    "delivery_failure_code",
                    "delivery_attempts",
                )
            }
            runs[row["id"]] = run
    return {"tenant_id": user_id, "runs": runs, "reports": {}}
