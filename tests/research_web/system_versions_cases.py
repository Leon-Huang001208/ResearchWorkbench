import json
from copy import deepcopy
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.automation.models import AutomationCreate
from app.research_web.automation.service import AutomationService
from app.research_web.multiuser.accounts import Account
from app.research_web.multiuser.system_versions_routes import router
from app.research_web.store import Store
from app.research_web.system_versions import VersionSource, schedule_impact

ADMIN = Account("a", "private", "admin", True)
LOCK = {"kind": "report_workflow", "id": "private", "version": 2, "sha256": "a" * 64}
ROW = {"id": "schedule", "workspace_id": "research", "target": LOCK, "enabled": True}


def source(candidate):
    return VersionSource("a", "research", [ROW], lambda *_: True, Mock(return_value=candidate))


class SystemVersionsCases:
    def test_native_schedule(self, tmp_path, monkeypatch):
        service = AutomationService(
            Store(tmp_path), scheduler=False, target_resolver=lambda *_: LOCK
        )
        service.create(
            AutomationCreate.model_validate(
                {
                    "name": "private",
                    "target_kind": LOCK["kind"],
                    "target_id": LOCK["id"],
                    "target_version": 2,
                    "input_template": "private",
                    "schedule": {
                        "kind": "daily",
                        "timezone": "Asia/Shanghai",
                        "hour": 9,
                        "minute": 0,
                    },
                }
            )
        )
        rows = service.list()["items"]
        snapshot = deepcopy(rows)
        monkeypatch.setattr(service.store, "save", Mock(side_effect=AssertionError))
        catalog = {2: LOCK, 3: {**LOCK, "version": 3, "sha256": "b" * 64}}
        data = replace(source(None), schedules=rows, lookup=lambda kind, key, v: catalog[v])
        result = schedule_impact(ADMIN, data)
        assert result["items"][0]["lock"] == "unchanged"
        assert result["items"][0]["enabled"] is False
        assert "private" not in json.dumps(result) and LOCK["sha256"] not in json.dumps(result)
        assert (
            schedule_impact(ADMIN, data) == result and rows == snapshot == service.list()["items"]
        )

    def test_exact_evidence(self):
        for candidate, expected in [
            (None, "unknown"),
            ({**LOCK, "version": 3}, "unknown"),
            ({**LOCK, "id": "other"}, "unknown"),
            ({**LOCK, "kind": "skill"}, "unknown"),
            ({**LOCK, "removed": True}, "unknown"),
            ({**LOCK, "removed": True, "sha256": None}, "removed"),
            ({**LOCK, "sha256": "b" * 64}, "content_changed"),
            ({**LOCK, "sha256": "invalid"}, "unknown"),
        ]:
            data = source(candidate)
            assert schedule_impact(ADMIN, data)["items"][0]["lock"] == expected
            data.lookup.assert_called_once_with("report_workflow", "private", 2)

    def test_permissions(self):
        data = source(LOCK)
        for user in (
            replace(ADMIN, id="b"),
            replace(ADMIN, enabled=False),
            replace(ADMIN, role="user"),
        ):
            with pytest.raises(PermissionError):
                schedule_impact(user, data)
        for denied in ("workspace", "automation", "report_workflow"):

            def allow(_user, kind, _key, _action, blocked=denied):
                return kind != blocked

            restricted = replace(data, permits=allow)
            if denied == "workspace":
                with pytest.raises(PermissionError):
                    schedule_impact(ADMIN, restricted)
            else:
                assert schedule_impact(ADMIN, restricted)["items"] == []
        with pytest.raises(PermissionError):
            schedule_impact(ADMIN, replace(data, schedules=[{**ROW, "workspace_id": "other"}]))
        data.lookup.assert_not_called()

    def test_snapshot(self):
        data = source(LOCK)
        with pytest.raises(ValueError):
            schedule_impact(ADMIN, replace(data, schedules=[ROW, ROW]))
        for kind in ("skill", "workflow", "dossier_scan", "report_workflow"):
            target = {**LOCK, "kind": kind}
            current = replace(source(target), schedules=[{**ROW, "target": target}])
            assert schedule_impact(ADMIN, current)["items"][0]["lock"] == "unchanged"
        invalid = replace(source(LOCK), schedules=[{**ROW, "target": {**LOCK, "version": True}}])
        assert schedule_impact(ADMIN, invalid)["items"][0]["lock"] == "unknown"
        invalid.lookup.assert_not_called()

    def test_route(self):
        app = FastAPI()
        app.include_router(router)
        user = replace(ADMIN, role="user")

        @app.middleware("http")
        async def auth(request, call_next):
            request.state.user = user
            return await call_next(request)

        read = AsyncMock(side_effect=[source(LOCK), PermissionError("private"), None])
        app.state.system_versions_source = read
        url = "/api/server/system/versions"
        headers = {"X-RWB-Page-User": "a"}
        with TestClient(app) as client:
            assert client.get(url, headers=headers).status_code == 403
            user = ADMIN
            assert client.get(url + "?rwb_user=b&rwb_user=a", headers=headers).status_code == 401
            assert client.get(url, headers=list(headers.items()) * 2).status_code == 401
            read.assert_not_awaited()
            for code in (200, 403, 503):
                response = client.get(url, headers=headers)
                assert (
                    response.status_code == code and response.headers["cache-control"] == "no-store"
                )
                assert "private" not in response.text
            assert client.post(url, headers=headers).status_code == 405
        assert read.await_count == 3
