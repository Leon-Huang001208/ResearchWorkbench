"""Exercise the public registration and retry endpoints with a synthetic final PDF."""

from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from app.research_web import report_workflow_routes as routes
from app.research_web.report_workflows import ReportWorkflowService
from app.research_web.report_workflows import collaboration_acl as acl
from app.research_web.report_workflows import delivery_plans as plans
from app.research_web.report_workflows.external_harness import ExternalHarnessCoordinator
from app.research_web.report_workflows.owner import resolve_primary_owner
from app.research_web.report_workflows.runtime import ReportWorkflowRuntime
from app.research_web.store import Store, StoreError


@pytest.fixture
def submitted(tmp_path):
    service = NS(store=Store(tmp_path))
    catalog = ReportWorkflowService(tmp_path)
    runtime = ReportWorkflowRuntime(service, catalog, None)
    manager = NS(
        catalog=catalog,
        service=service,
        runtime=runtime,
        harness=ExternalHarnessCoordinator(service, catalog, runtime),
    )
    service.report_workflows = manager
    request = NS(app=NS(state=NS(research=service)))
    principal = "bd0c7ff9-1017-4bd5-87dd-077415b66c75"
    service.report_owner_authorizer = lambda: {"id": principal, "role": "admin", "enabled": True}
    manager.require_weekly_owner = lambda: resolve_primary_owner(service)
    cat = manager.catalog
    rid = "f" * 32
    name = "approved.pdf"
    out = cat.root / "runs" / rid / "outputs"
    out.mkdir(parents=True)
    doc = Canvas(str(out / name))
    doc.drawString(80, 700, "Synthetic R27")
    doc.save()
    body = (out / name).read_bytes()
    with cat._exclusive():
        cat.data["workflows"]["weekly"] = {"id": "weekly"}
        cat.data["runs"][rid] = {
            "id": rid,
            "workflow_id": "weekly",
            "execution_mode": "external_harness",
            "status": "awaiting_review",
            "artifacts": [{"name": name, "valid": True}],
        }
        cat._save()
    run = manager.harness.review_run(rid, decision="approve")["run"]
    assert manager.harness.verify_external_finalization(run)
    app = FastAPI()
    app.include_router(routes.router)
    app.state.research = service

    @app.exception_handler(StoreError)
    async def denied(request, exc):
        return JSONResponse({"code": exc.code}, status_code=exc.status)

    client = TestClient(app)
    url = "/api/research/report-runs/" + rid + "/deliveries"

    def post(payload, key, action="execute", status=None):
        res = client.post(
            url + "/" + action, json=payload, headers={"Idempotency-Key": key} if key else {}
        )
        assert res.status_code == (status or (201 if action == "execute" else 200)), (
            res.status_code,
            res.text[:300],
        )
        return res.json()

    local = {"id": "L", "recipient": "owner", "label": "local", "formats": ["pdf"]}
    # A default personal policy does not grant its owner rights to an administrator.
    post({"targets": [local], "is_admin": True}, "unbound", status=403)
    acl.save_workflow_access_policy("weekly", acl.AccessPolicyUpdate(owner_id=principal), request)
    return NS(
        post=post, client=client, url=url, local=local, request=request, file=out / name, body=body
    )


def test_concurrent_registration_and_retry(submitted):
    s = submitted
    payload = {"targets": [s.local, dict(s.local, id="F")], "fail_target_ids": ["F"]}
    with ThreadPoolExecutor(2) as pool:
        pair = list(pool.map(lambda _: s.post(payload, "same"), range(2)))
    ex = pair[0]["execution"]
    assert pair[1]["execution"] == ex
    assert len(s.client.get(s.url).json()["executions"]) == 1
    retry = ex["id"] + "/retry-failed"
    with ThreadPoolExecutor(2) as pool:
        attempts = list(
            pool.map(lambda _: s.post({"fail_target_ids": ["F"]}, "attempt", retry), range(2))
        )
    assert sorted(len(r["retried_target_ids"]) for r in attempts) == [0, 1]
    assert all(r["execution"]["retry_count"] == 1 for r in attempts)
    s.post({}, "attempt", retry, 409)
    ok = s.post({}, "recover", retry)
    assert ok["retried_target_ids"] == ["F"]
    assert [r["attempt_count"] for r in ok["execution"]["results"]] == [1, 3]
    assert s.post({}, "recover", retry)["retried_target_ids"] == []
    noop = s.post({}, "noop", retry)
    assert noop["execution"]["retry_count"] == 2 and not noop["retried_target_ids"]
    assert s.post({}, "noop", retry)["replayed"]
    s.post(dict(payload, note="changed"), "same", status=409)
    assert s.post(payload, "new")["execution"]["id"] != ex["id"]
    assert s.post(payload, None)["execution"]["id"] != s.post(payload, None)["execution"]["id"]
    assert s.post(payload, "same")["replayed"]


@pytest.mark.parametrize("delete", [False, True])
def test_saved_plan_after_recovery(submitted, delete):
    s = submitted
    path = "/api/research/report-workflows/weekly/delivery-plans"
    plan = {"plan_id": "dplan_a", "name": "synthetic", "targets": [s.local]}
    assert s.client.post(path, json=plan).status_code == 201
    payload = {"plan_id": "dplan_a", "fail_target_ids": ["L"]}
    ex = s.post(payload, "plan")["execution"]
    retry = ex["id"] + "/retry-failed"
    assert s.post({}, "restore", retry)["retried_target_ids"] == ["L"]
    assert s.post({}, "restore", retry)["replayed"]
    if delete:
        assert s.client.delete(path + "/dplan_a").is_success
        s.post(payload, "fresh", status=404)
    else:
        plan["targets"][0]["recipient"] = "second"
        assert s.client.post(path, json=plan).status_code == 201
    s.post(payload, "plan", status=409)
    s.post({}, "restore", retry, 409)
    history = s.client.get(s.url).json()["executions"]
    assert len(history) == 1 and history[0]["retry_count"] == 1
    assert history[0]["results"][0]["attempt_count"] == 2


def test_recheck_source_and_owner(submitted):
    s = submitted
    payload = {"targets": [s.local], "fail_target_ids": ["L"]}
    ex = s.post(payload, "same")["execution"]
    retry = ex["id"] + "/retry-failed"
    s.post({}, "restore", retry)
    s.file.write_bytes(s.body + b"changed")
    s.post(payload, "same", status=409)
    s.post({}, "restore", retry, 409)
    s.file.write_bytes(s.body)
    acl.save_workflow_access_policy("weekly", acl.AccessPolicyUpdate(owner_id="other"), s.request)
    s.post(payload, "same", status=403)
    s.post({}, "restore", retry, 403)
    s.post(dict(payload, principal_id="other", is_admin=True), "forged", status=403)


def test_invalid_submission_key(submitted):
    s = submitted
    for values in [[" "], ["x" * 129], ["a", "b"]]:
        response = s.client.post(
            s.url + "/execute",
            json={"targets": [s.local]},
            headers=[("Idempotency-Key", v) for v in values],
        )
        assert response.status_code == 422
    assert not s.client.get(s.url).json()["executions"]


def test_corrupt_index_preserved(submitted):
    s = submitted
    payload = {"targets": [s.local]}
    s.post(payload, "index")
    path = plans._store_path(s.request.app.state.research.report_workflows)
    damaged = b'{"plans":{},"executions":{},"submissions":[]}'
    path.write_bytes(damaged)
    s.post(payload, "index", status=503)
    assert path.read_bytes() == damaged
