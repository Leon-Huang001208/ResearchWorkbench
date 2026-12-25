"""Failed published bindings must reach planning and running research tasks."""

import json
from copy import deepcopy

import pytest
from test_capabilities import api as api_fixture
from test_capabilities import candidate
from test_capabilities_admission import discovery

from app.research_web.capabilities.models import CapabilityError

api = api_fixture


def test_workflow_conflict_reaches_research_task(api, monkeypatch):
    client, native, service = api
    discovery(native, service)
    catalog = service.capabilities
    child = catalog.create(candidate())["id"]
    catalog.publish(child)
    value = candidate("组合核对", "task-links")
    value["metadata"]["required_tools"] = []
    step = {"title": "检查", "instruction": "核对材料", "skill_id": child}
    value.update(kind="workflow", instructions="", steps=[step, step])
    flow = catalog.create(value)["id"]
    catalog.publish(flow)
    release = catalog.row(flow)["versions"]["1"]
    frozen = deepcopy(catalog.selection(flow))
    original = release["bindings"]
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: False)
    del release["bindings"]
    native.calls.clear()
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        headers={"Idempotency-Key": "invalid-links"},
        json={"text": "核对材料", "capability_id": flow, "expected_formats": []},
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["code"] == "linked_version_conflict"
    assert not any(method == "session.prompt" for method, _ in native.calls)
    assert f"{sid}:invalid-links" not in service.store.data["receipts"]
    assert not (service.store.directory(sid) / "resources/capabilities").exists()
    release["bindings"] = original
    service.store.reserve(sid, "active", "a" * 64, {"status": "running"})
    receipt = service.store.receipt(sid, "active")
    receipt["capability"] = frozen
    snapshot = catalog.snapshot(frozen, service.store.directory(sid))
    saved = service.store.directory(sid) / "resources/capabilities" / flow / "1/SKILL.md"
    content = saved.read_bytes()
    for links in (None, [None], [], [dict(original[0], version=2), original[1]]):
        if links is None:
            del release["bindings"]
        else:
            release["bindings"] = links
        receipt["capability_readiness"] = {"admitted": True}
        planned = service._task_readiness_context(sid, [snapshot])["capabilities"][0]
        assert planned["status"] == "unavailable" and not planned["admitted"]
        assert planned["missing_codes"] == ["linked_version_conflict"]
        with pytest.raises(CapabilityError) as blocked:
            service.native_admission(sid, tool_name="agent_step")
        assert blocked.value.code == "linked_version_conflict"
        assert receipt["capability_readiness"] == {"admitted": True}
        with pytest.raises(CapabilityError) as denied:
            service._data_query_admission(sid, None, None)
        assert denied.value.code == "linked_version_conflict"
        persisted = json.loads(service.store.index.read_text())["receipts"][f"{sid}:active"]
        assert persisted["capability_readiness"] == catalog.data_readiness(flow, {})
        assert persisted["capability"] == frozen and saved.read_bytes() == content
    release["bindings"] = original
    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: True)
    catalog.transition(child, "disable")
    receipt["capability_readiness"] = {"admitted": True}
    with pytest.raises(CapabilityError) as disabled:
        service._data_query_admission(sid, None, None)
    assert disabled.value.code == "linked_version_conflict"
    assert receipt["capability_readiness"] == catalog.data_readiness(flow, {})
    catalog.transition(child, "enable")
    assert service.native_admission(sid, tool_name="agent_step")["admitted"]
    service._data_query_admission(sid, None, None)


def test_missing_bindings_precedes_unverified_model_tools(api, monkeypatch):
    _, _, service = api
    catalog = service.capabilities
    child = catalog.create(candidate())["id"]
    catalog.publish(child)
    value = candidate("服务层核验", "service-links")
    value["metadata"]["required_tools"] = []
    step = {"title": "核对", "instruction": "核对资料", "skill_id": child}
    value.update(kind="workflow", instructions="", steps=[step])
    flow = catalog.create(value)["id"]
    catalog.publish(flow)
    release = catalog.row(flow)["versions"]["1"]
    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: False)
    valid = service.capability_readiness(flow)
    assert valid["status"] == "unverified" and valid["admitted"] is False
    bindings = release.pop("bindings")
    scope = service.capability_readiness(flow)
    assert scope["status"] == "unavailable" and scope["admitted"] is False
    assert scope["missing"] == [{"code": "linked_version_conflict"}]
    assert scope["model_tools"] == "unverified" and "bindings" not in release
    release["bindings"] = bindings
    assert service.capability_readiness(flow) == valid
    catalog.transition(flow, "disable")
    del catalog.row(flow)["versions"]["1"]["bindings"]
    disabled = service.capability_readiness(flow)
    assert disabled["status"] == "unavailable" and disabled["admitted"] is False
    assert disabled["missing"] == [{"code": "capability_disabled"}]
