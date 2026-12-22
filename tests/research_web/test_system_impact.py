from copy import deepcopy
from dataclasses import replace

import pytest

from app.research_web.multiuser.accounts import Account
from app.research_web.system_impact import ImpactSource, management_impact

USER = Account("a", "alice", "user", True)
ADMIN = replace(USER, role="admin")


def source():
    run = {
        "id": "r",
        "research_status": "failed",
        "failure_code": "report_failed",
        "report_run_id": "p",
        "definition_snapshot": {"target": {"id": "w", "kind": "report_workflow", "version": 1}},
        "delivery_attempts": 0,
        "summary": "private",
    }
    report = {"id": "p", "workflow_id": "w", "version": 1, "status": "failed"}
    return ImpactSource("a", {"r": run}, {"p": report}, lambda *args: True, lambda key: "Alice")


def test_current_scope_and_revocation():
    data = source()
    for account in (replace(USER, enabled=False), replace(ADMIN, id="b"), None):
        with pytest.raises(PermissionError):
            management_impact(account, data)
    permissions = {("a", "run", "r", "read")}
    data = replace(
        data, permits=lambda *args: args in permissions, responsible=lambda key: pytest.fail()
    )
    for account in (USER, ADMIN):
        (row,) = management_impact(account, data)["tasks"]
        assert row["actions"] == [] and row["responsible"] is None and "technical" not in row
        assert row["reason"] == "unknown"
    permissions.clear()
    assert management_impact(ADMIN, data) == {"tasks": []}


def test_admin_drill_down_and_no_write():
    data = source()
    before = deepcopy(data)
    (row,) = management_impact(USER, data)["tasks"]
    assert row == {
        "run_id": "r",
        "stage": "research",
        "status": "failed",
        "reason": "report_failed",
        "responsible": "Alice",
        "actions": ["view_report", "retry"],
    }
    (admin,) = management_impact(ADMIN, data)["tasks"]
    assert admin.pop("technical") == {"report_link_verified": True, "delivery_attempts": 0}
    assert admin == row and before == data


def test_incomplete_or_unrelated_evidence():
    for patch in ({"id": "other"}, {"workflow_id": "other"}, {"version": 2}, {"version": True}):
        data = source()
        data.reports["p"].update(patch)
        (row,) = management_impact(USER, data)["tasks"]
        assert row["reason"] == "unknown" and row["actions"] == ["retry"]
    data = source()
    data.runs["r"]["failure_code"] = "private"
    assert management_impact(USER, data)["tasks"][0]["reason"] == "unknown"


def test_delivery_not_research_and_no_implicit_retry():
    data = source()
    data.runs["r"].update(
        research_status="completed",
        delivery_status="failed",
        delivery_failure_code="service_stopped",
    )
    (row,) = management_impact(USER, data)["tasks"]
    assert (
        row["stage"] == "delivery"
        and row["reason"] == "service_stopped"
        and "retry" not in row["actions"]
    )
    data.runs["r"]["delivery_status"] = "delivered"
    assert management_impact(USER, data)["tasks"] == []


def test_gateway_rechecks_scope_and_permissions():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.research_web.multiuser.system_impact_routes import router

    app = FastAPI()
    app.include_router(router)
    account = USER
    data = source()
    calls = []

    @app.middleware("http")
    async def identify(request, call_next):
        request.state.user = account
        return await call_next(request)

    async def read(key):
        calls.append(key)
        return data

    url = "/api/server/system/impact"
    with TestClient(app, headers={"X-RWB-Page-User": "a"}) as client:
        assert client.get(url).status_code == 503
        app.state.system_impact_source = read
        assert client.get(url + "?rwb_user=b&rwb_user=a").status_code == 401
        assert client.get(url, headers={"X-RWB-Page-User": "b"}).status_code == 401
        assert calls == []
        result = client.get(url + "?is_admin=true")
        assert result.headers["cache-control"] == "no-store" and "technical" not in result.text
        account = ADMIN
        assert "technical" in client.get(url).json()["tasks"][0]
        data = replace(data, permits=lambda *args: False)
        assert client.get(url).json() == {"tasks": []}
        data = replace(data, tenant_id="b")
        assert client.get(url).status_code == 403
        account = None
        assert client.get(url).status_code == 401
        assert calls == ["a"] * 4
