"""Exercise real tenant stores, report ACLs and controlled file reads."""

import hashlib
from contextlib import nullcontext
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.delivery_center import router
from app.research_web.store import Store

URL = "/api/research/delivery-center"


def client_for(root):
    app = FastAPI()
    catalog = SimpleNamespace(data={"runs": {}}, root=root / "catalog", _exclusive=nullcontext)
    manager = SimpleNamespace(catalog=catalog, require_weekly_owner=lambda: {"id": "reader"})
    app.state.research = SimpleNamespace(
        store=Store(root), service_only=False, report_workflows=manager
    )
    app.include_router(router)
    return TestClient(app), app.state.research


def add(service, title):
    store = service.store
    session = store.create("research", title)
    sid = session["id"]
    task = hashlib.sha256(sid.encode()).hexdigest()[:24]
    files = []
    for fmt in ["pdf", "xlsx"]:
        path = f"outputs/行业跟踪.{fmt}"
        (store.directory(sid) / path).write_bytes(b"abc")
        fid = hashlib.sha256(path.encode()).hexdigest()[:24]
        session["files"][fid] = path
        files.append(
            {
                "id": fid,
                "path": path,
                "format": fmt,
                "valid": True,
                "sha256": hashlib.sha256(b"abc").hexdigest(),
            }
        )
    session["delivery_key"] = "key"
    store.data["receipts"][f"{sid}:key"] = {
        "delivery": {
            "task_id": task,
            "required_formats": ["pdf", "xlsx"],
            "status": "completed",
            "files": files,
        }
    }
    return session, task


def test_tenant_search_and_lineage(tmp_path):
    client, service = client_for(tmp_path / "one")
    session, task = add(service, "项目甲")
    add(service, "项目乙")
    params = {"q": "跟踪.PDF", "view": "files"}
    response = client.get(URL, params=params)
    assert "no-store" in response.headers["cache-control"]
    items = response.json()["items"]
    assert {i["title"] for i in items} == {"项目甲", "项目乙"}
    assert len(items) == 2 and "outputs/" not in response.text
    assert client.get(f"{URL}/{task}").json()["source"]["id"] == session["id"]
    other, _ = client_for(tmp_path / "two")
    assert other.get(f"{URL}/{task}").status_code == 404
    session["scenario_handoff_id"] = "revoked"
    assert "项目甲" not in client.get(URL, params=params).text
    assert client.get(f"{URL}/{task}").status_code == 404


def test_missing_and_replaced(tmp_path):
    client, service = client_for(tmp_path)
    session, task = add(service, "晨会")
    assert not client.get(URL, params={"status": "final"}).json()["items"]
    root = service.store.directory(session["id"]) / "outputs"
    (root / "行业跟踪.pdf").write_bytes(b"xyz")
    (root / "行业跟踪.xlsx").unlink()
    (row,) = client.get(URL, params={"status": "missing"}).json()["items"]
    assert row["missing"] == ["pdf", "xlsx"] and not row["files"]
    session["deleted_at"] = 1
    assert client.get(f"{URL}/{task}").status_code == 404


def test_report_scope_and_revocation(tmp_path, monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    client, service = client_for(tmp_path)
    session, task = add(service, "内部周报")
    session["report_workflow"] = {"workflow_id": "weekly", "run_id": "run"}
    grant = {
        "id": "grant",
        "principal_type": "user",
        "principal_id": "reader",
        "actions": ["read"],
        "status": "active",
        "resource_scope": "report_body",
    }
    service.report_workflows.catalog.data["runs"]["run"] = {
        "id": "run",
        "workflow_id": "weekly",
        "session_id": session["id"],
        "finalization_status": "finalized",
        "collaboration": {"grants": [grant]},
    }
    runtime = SimpleNamespace(public_run=lambda run: run)
    service.report_workflows.runtime = runtime
    (row,) = client.get(URL, params={"status": "final"}).json()["items"]
    assert row["source"] == {"id": "run", "kind": "report", "workflow": "weekly"}
    assert [f["format"] for f in row["files"]] == ["pdf"]
    assert row["missing_reasons"] == {}
    service.store.data["receipts"][session["id"] + ":key"]["delivery"]["files"][1]["valid"] = False
    assert "xlsx" not in client.get(f"{URL}/{task}").text
    runtime.public_run = lambda run: {**run, "finalization_status": "invalidated"}
    assert not client.get(URL, params={"status": "final"}).json()["items"]
    assert client.get(f"{URL}/{task}").json()["finalized"] is False
    with monkeypatch.context() as tenant:
        tenant.setenv("RWB_TENANT_MODE", "1")
        assert not client.get(URL).json()["items"]
        assert client.get(f"{URL}/{task}").status_code == 404
    grant["status"] = "revoked"
    assert client.get(URL, params={"principal_id": "owner_default", "is_admin": True}).json() == {
        "items": []
    }
    assert client.get(f"{URL}/{task}").status_code == 404
    grant["status"] = "active"
    service.report_workflows.require_weekly_owner = lambda: {"id": ""}
    assert not client.get(URL).json()["items"]


def test_live_reason_codes(tmp_path):
    client, service = client_for(tmp_path)
    session, task = add(service, "检查")
    data = service.store.data["receipts"][session["id"] + ":key"]["delivery"]
    pdf, _ = data["files"]
    pdf.update(reason="private-validation-detail", valid=False)
    data["reasons"] = ["private-validation-detail"]
    root = service.store.directory(session["id"]) / "outputs"
    (root / "行业跟踪.xlsx").unlink()

    def check(expected):
        response = client.get(URL + "/" + task)
        assert "private-validation-detail" not in response.text and "outputs/" not in response.text
        assert response.json()["missing_reasons"] == expected
        assert client.get(URL).json()["items"][0] == response.json()

    check({"pdf": "validation_failed", "xlsx": "unavailable"})
    pdf["valid"] = True
    (root / "行业跟踪.pdf").write_bytes(b"changed")
    check({"pdf": "content_changed", "xlsx": "unavailable"})
    data["files"] = [pdf]
    pdf["path"] = "outputs/other.pdf"
    check({"pdf": "source_changed", "xlsx": "missing"})
    pdf["path"] = session["files"][pdf["id"]]
    pdf.pop("sha256")
    check({"pdf": "unverified", "xlsx": "missing"})
    pdf["sha256"] = hashlib.sha256(b"changed").hexdigest()
    check({"xlsx": "missing"})


def test_delivery_center_notifications_and_tracking_are_non_dispatching(tmp_path):
    import json
    import time

    client, _service = client_for(tmp_path / "dc")
    pdf_sha = hashlib.sha256(b"%PDF-1.7\n1 0 obj<<>>endobj\n%%EOF\n").hexdigest()
    plan_target = {
        "id": "tgt_client",
        "channel": "email",
        "content_profile": "customer_final_pdf",
        "version_mode": "pinned_version",
        "formats": ["pdf"],
        "require_finalized": True,
        "expires_at": time.time() + 3600,
    }
    scope_digest = hashlib.sha256(
        json.dumps(plan_target, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    binding = {"artifacts": [{"name": "client.pdf", "sha256": pdf_sha}]}
    approval_digest = hashlib.sha256(
        json.dumps(binding, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    event_sha = hashlib.sha256(b'{"event_id":"automation-event-exec_1"}').hexdigest()
    scope = {
        "account": "acct_1",
        "execution_id": "exec_1",
        "target_id": "tgt_client",
        "channel_id": "ch_email",
        "revision": "rev_1",
        "members": ["client@example.com"],
        "sources": {"wind": "allow"},
        "license_digest": "a" * 64,
        "event_sha256": event_sha,
        "required": "delivered",
        "expires_at": plan_target["expires_at"],
        "manifest": {
            "principal": "owner",
            "run_id": "run_2026_w1",
            "period": "2026-W01",
            "finalized": True,
            "approved_at": time.time() - 10,
            "scope_digest": scope_digest,
            "approval_digest": approval_digest,
            "files": [{"name": "client.pdf", "sha256": pdf_sha}],
        },
    }
    execution = {
        "id": "exec_1",
        "report_run_id": "run_2026_w1",
        "research_status": "completed",
        "delivery_event_sha256": event_sha,
        "delivery_targets": {
            "ch_email": {
                "account": "acct_1",
                "target_id": "tgt_client",
                "revision": "rev_1",
                "status": "pending",
                "attempts": [],
            }
        },
    }

    now = time.time()
    approved = client.post(
        URL + "/tracking/status",
        json={"mode": "approve", "scope": scope, "now": now},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["dispatched"] is False
    approval = approved.json()["approval"]

    dc_track = client.post(
        URL + "/tracking/status",
        json={
            "mode": "track",
            "scope": scope,
            "approval": approval,
            "run": execution,
            "run_id": "exec_1",
            "now": now + 1,
        },
    )
    assert dc_track.status_code == 200, dc_track.text
    assert dc_track.json()["state"] == "unchanged"
    assert dc_track.json()["action"] == "verify"
    assert dc_track.json()["dispatched"] is False

    notif_batch = {
        "account": "acct_1",
        "recipient": "owner",
        "scope_digest": "b" * 64,
        "window_id": "win_1",
        "quiet": False,
        "channels": {"feishu": "failed_before_send", "email": "available"},
        "preferences": {
            "weekly_report": {
                "urgent": {"mode": "immediate", "primary": "feishu", "fallback": "email"}
            }
        },
        "matches": [
            {
                "event_id": "evt_1",
                "revision": "rev_1",
                "topic": "weekly_report",
                "urgency": "urgent",
                "rule_id": "r1",
                "task_id": "t1",
                "status": "ready",
            },
            {
                "event_id": "evt_1",
                "revision": "rev_1",
                "topic": "weekly_report",
                "urgency": "urgent",
                "rule_id": "r2",
                "task_id": "t2",
                "status": "ready",
            },
        ],
    }
    dc_notif = client.post(URL + "/notifications/summary", json={"batch": notif_batch})
    assert dc_notif.status_code == 200, dc_notif.text
    assert dc_notif.json()["count"] == 1
    assert dc_notif.json()["groups"][0]["channel"] == "email"
    assert dc_notif.json()["dispatched"] is False
