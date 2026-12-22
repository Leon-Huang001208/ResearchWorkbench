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
        status = run.get("research_status")
        delivery = status == "completed" and run.get("delivery_status") == "failed"
        if not delivery and status not in ("blocked_version", "failed", "interrupted"):
            continue
        code = run.get("delivery_failure_code" if delivery else "failure_code")
        reason = "unknown"
        if code in ("service_stopped", "service_restarted"):
            reason = code
        elif status == "blocked_version" and code == status:
            reason = status
        report = _report(run, source, allowed)
        if (
            report
            and status == "failed"
            and report.get("status") == "failed"
            and code == "report_failed"
        ):
            reason = "report_failed"
        owner = source.responsible(key) if allowed("run", key, "view_responsible") else None
        actions = []
        if report:
            actions.append("view_report")
        if status == "failed" and allowed("run", key, "retry"):
            actions.append("retry")
        item = {
            "run_id": key,
            "stage": "delivery" if delivery else "research",
            "status": "failed" if delivery else status,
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
