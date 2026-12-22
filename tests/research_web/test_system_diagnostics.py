"""Offline gateway and system projection checks."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.multiuser.data_bridge import LocalDataBridgeBroker, _DeviceBridgeState
from app.research_web.multiuser.system_routes import router
from app.research_web.system_diagnostics import diagnose

URL = "/api/server/system/diagnostics"


def test_device_states_require_separate_evidence():
    trusted = {"grant": "approved", "capable": True, "busy": False, "maintenance": False}
    changes = [
        {},
        {"capable": False},
        {"busy": True},
        {},
        {"maintenance": True},
        {"grant": "pending"},
        {"grant": "revoked", "maintenance": True},
        {"grant": None},
        {"busy": 1},
    ]
    devices = [
        {"client_id": str(i), "connected": i != 3, "grant": "approved", "capable": True}
        for i in range(len(changes))
    ]
    result = diagnose(
        {"connected": True, "devices": devices},
        {"assessments": {str(i): trusted | change for i, change in enumerate(changes)}},
    )
    assert [d["state"] for d in result["devices"]] == [
        "available",
        "restricted",
        "busy",
        "offline",
        "maintenance",
        "pending",
        "revoked",
        "unknown",
        "unknown",
    ]
    assert diagnose({"devices": devices}, {})["devices"][0]["state"] == "unknown"


def test_zones_require_identity_before_reporting_capacity():
    base = {"free_bytes": 3, "reserve_bytes": 4, "mounted": True, "identity_verified": True}
    zones = diagnose(
        {},
        {
            "storage": {
                "cache": base,
                "warehouse": base | {"mounted": False},
                "core": base | {"identity_verified": False},
                "logs": base | {"identity_verified": 1},
                "backup": base | {"free_bytes": 4},
            }
        },
    )["storage"]
    assert zones["cache"] == {"state": "low_space", "free_bytes": 3}
    assert zones["warehouse"] == {"state": "offline", "free_bytes": None}
    assert zones["core"] == {"state": "mismatch", "free_bytes": None}
    assert zones["logs"]["state"] == "unknown"
    assert zones["backup"]["state"] == "verified"


def test_explicit_dependencies_only_and_unknown_is_not_failure():
    result = diagnose(
        {"connected": False},
        {
            "services": {"scheduler": {"ready": False}},
            "business": {
                "dataset": {
                    "state": "delayed",
                    "count": 36,
                    "depends_on": ["bridge", "service.connector"],
                },
                "report": {"state": "waiting", "depends_on": ["service.scheduler"]},
                "history": {"state": "accessible", "depends_on": []},
            },
        },
    )
    assert result["health"] == "attention"
    assert result["impact"][0] == {
        "kind": "dataset",
        "count": 36,
        "observed": "delayed",
        "possible_blockers": ["bridge"],
    }
    assert result["impact"][1]["possible_blockers"] == ["service.scheduler"]
    assert result["impact"][2]["possible_blockers"] == []
    assert "business.dataset" in result["unknown"]
    assert "business.history" not in result["unknown"]


def test_missing_evidence_and_environment():
    assert diagnose({}, {})["health"] == "unknown"
    for env in ("testing", "production", "development", "sandbox"):
        report = diagnose(
            {"connected": True, "devices": [{"client_id": "a", "connected": True}]},
            {
                "environment": env,
                "assessments": {
                    "a": {"grant": "approved", "capable": True, "maintenance": False, "busy": False}
                },
                "storage": {"core": {"mounted": True, "identity_verified": True}},
                "services": {"runtime": {"ready": True}, "web": {"ready": True}},
                "business": {"history": {"state": "accessible", "depends_on": ["storage.core"]}},
            },
        )
        assert report["health"] == "healthy"
        assert report["facts"]["environment"] == env


def test_private_fields_and_malformed_data_never_echo():
    secret = "private.invalid/path?token=hidden"
    report = diagnose(
        {
            "devices": [
                None,
                {
                    "client_id": secret,
                    "device_name": secret,
                    "host_platform": secret,
                    "disk_free_bytes": True,
                },
            ]
        },
        {
            "environment": secret,
            "storage": {secret: {}, "core": []},
            "services": {"web": {"ready": "false", "log": secret}},
            "business": {"report": {"state": secret, "count": False, "depends_on": [[secret]]}},
        },
    )
    assert secret not in json.dumps(report)
    assert report["impact"][0]["count"] is None
    assert report["facts"]["service.web"] == "unknown"


def test_gateway_scope_and_redaction():
    app = FastAPI()
    broker = LocalDataBridgeBroker()
    state = broker._state_unlocked("current")
    stale = _DeviceBridgeState(client_id="private-name", connected=True, last_seen_monotonic=-1000)
    marker = object()
    stale.queue.append(marker)
    state.devices[stale.client_id] = stale
    app.state.data_bridge = broker
    snapshot = AsyncMock(return_value={"environment": "testing"})
    app.state.system_snapshot = snapshot
    app.include_router(router)

    @app.middleware("http")
    async def session(request, call_next):
        role = request.headers.get("x-test-role")
        request.state.user = SimpleNamespace(id="current", role=role) if role else None
        return await call_next(request)

    with TestClient(app) as client:
        assert client.get(URL).status_code == 401
        assert client.get(URL, headers={"x-test-role": "member"}).status_code == 403
        assert (
            client.get(URL + "?rwb_user=other", headers={"x-test-role": "admin"}).status_code == 401
        )
        snapshot.assert_not_awaited()
        assert client.post(URL).status_code == 405
        response = client.get(URL + "?user_id=other", headers={"x-test-role": "admin"})
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert "private-name" not in response.text
        assert response.json()["devices"][0]["state"] == "offline"
        assert stale.connected and list(stale.queue) == [marker]
        assert set(broker._users) == {"current"}
        snapshot.assert_awaited_once_with("current")
        snapshot.side_effect = OSError("private-name")
        error = client.get(URL, headers={"x-test-role": "admin"})
        assert error.status_code == 503 and error.json() == {"code": "diagnostics_unavailable"}


def test_business_device_link_survives_reordering_and_rejects_ambiguity():
    device = {"client_id": "private-client", "connected": True}
    snapshot = {
        "assessments": {"private-client": {"grant": "revoked"}},
        "business": {
            "analysis": {"client_id": "private-client", "state": "waiting", "depends_on": []}
        },
    }
    result = diagnose({"connected": True, "devices": [{}, device]}, snapshot)
    assert result["impact"][0]["possible_blockers"] == ["device.1"]
    assert "private-client" not in json.dumps(result)
    ambiguous = diagnose({"devices": [device, device]}, snapshot)
    assert ambiguous["impact"][0]["possible_blockers"] == []
    assert "business.analysis" in ambiguous["unknown"]
