"""HTTP contract for the authorized snapshot provider, independent of gateway fixtures."""

import errno
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.multiuser.data_bridge import LocalDataBridgeBroker
from app.research_web.multiuser.system_routes import router


@pytest.mark.parametrize(
    ("result", "status"),
    [
        pytest.param(PermissionError("observation_denied"), 403, id="observation-scope"),
        pytest.param(PermissionError("impact_scope_denied"), 403, id="impact-scope"),
        pytest.param(PermissionError("private"), 403, id="impact-revoked"),
        pytest.param(OSError("private"), 503, id="io"),
        pytest.param(RuntimeError("private"), 503, id="runtime"),
        pytest.param(ValueError("private"), 503, id="value"),
        pytest.param({"environment": "testing"}, 200, id="environment-only"),
        pytest.param(PermissionError(errno.EACCES, "private"), 503, id="filesystem"),
    ],
)
def test_system_diagnostic_snapshot(result, status):
    app = FastAPI()
    app.include_router(router)
    app.state.data_bridge = LocalDataBridgeBroker()
    reader = AsyncMock(side_effect=[result])
    app.state.system_snapshot = reader

    @app.middleware("http")
    async def session(request, call_next):
        request.state.user = SimpleNamespace(id="current", role="admin")
        return await call_next(request)

    with TestClient(app) as client:
        response = client.get("/api/server/system/diagnostics")
    reader.assert_awaited_once_with("current")
    assert response.headers["cache-control"] == "no-store"
    assert response.status_code == status, response.status_code
    if status == 200:
        assert response.json()["facts"]["environment"] == "testing"
    else:
        assert response.json() == {
            "code": "access_denied" if status == 403 else "diagnostics_unavailable"
        }
