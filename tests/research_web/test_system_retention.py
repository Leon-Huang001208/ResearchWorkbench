import json
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import Account
from app.research_web.multiuser.system_retention_routes import router
from app.research_web.operations import storage_projection
from app.research_web.system_retention import Asset, Inventory, RetentionSource, retention_preview

TEMP = Asset("private", "temporary", 10, True, True, True, True, True, True)
NOW = Inventory("a", "private", date(2026, 12, 22), (TEMP,))


def preview(*assets, budget=None):
    return retention_preview("a", RetentionSource(replace(NOW, assets=assets, cache_budget=budget)))


def test_protection():
    assert preview(TEMP)["temporary_candidate_bytes"] == 10
    for key in (
        "owner_verified",
        "unreferenced",
        "idle",
        "completed",
        "rebuildable",
        "policy_allows",
    ):
        for value in (False, None, 1):
            assert preview(replace(TEMP, **{key: value}))["protected_bytes"] == 10
    for kind in ("original", "report", "history", "unknown", "log", "failure", "dataset"):
        assert preview(replace(TEMP, kind=kind))["protected_bytes"] == 10


def test_budget():
    cache = replace(TEMP, key="cache", kind="cache")
    for limit in (None, 10, 11):
        assert preview(cache, budget=limit)["protected_bytes"] == 10
    result = preview(cache, TEMP, replace(cache, key="index", kind="index"), budget=9)
    assert result["cache_excess_bytes"] == 1 and result["review_bytes"] == 20
    assert result["temporary_candidate_bytes"] == 10 and result["protected_bytes"] == 0
    for assets in ((TEMP, TEMP), (replace(TEMP, size=True),), (replace(TEMP, size=-1),)):
        with pytest.raises(ValueError):
            preview(*assets)


def test_history():
    old = replace(NOW, day=NOW.day - timedelta(days=7), assets=(replace(TEMP, size=13),))
    empty = replace(NOW, day=NOW.day - timedelta(days=90), assets=())
    assert retention_preview("a", RetentionSource(NOW, (old, empty)))["growth_bytes"] == {
        "7": -3,
        "30": None,
        "90": 10,
    }
    for row in (replace(old, tenant_id="b"), replace(old, scope="else")):
        with pytest.raises(PermissionError):
            retention_preview("a", RetentionSource(NOW, (row,)))
    with pytest.raises(ValueError):
        retention_preview("a", RetentionSource(NOW, (old, old)))


def test_projection(tmp_path):
    root = tmp_path / "private"
    cache = root / "market-cache" / "private"
    report = root / "report-projects" / "private"
    for p in (cache, report):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"keep")
    ops = storage_projection(SimpleNamespace(store=SimpleNamespace(root=root)))
    assert ops["cleanable"]["reclaimable_bytes"] == 4
    usage = {
        "originals_bytes": 5,
        "partitions_bytes": 0,
        "catalog_bytes": 1,
        "staging_bytes": 2,
        "total_bytes": 8,
    }
    source = RetentionSource(replace(NOW, assets=()), operations=ops, disk_usage=usage)
    result = retention_preview("a", source)
    assert result["estimates"]["operations"]["report_projects"] == 4
    assert result["estimates"]["warehouse"]["staging_bytes"] == 2
    assert result["temporary_candidate_bytes"] == 0 and "private" not in json.dumps(result)
    assert cache.read_bytes() == report.read_bytes() == b"keep"
    with pytest.raises(ValueError):
        retention_preview("a", replace(source, disk_usage={**usage, "total_bytes": 0}))


def test_route():
    app = FastAPI()
    app.include_router(router)
    user = Account("a", "private", "user", True)

    @app.middleware("http")
    async def auth(request, call_next):
        request.state.user = user
        return await call_next(request)

    read = AsyncMock(
        side_effect=[
            RetentionSource(NOW),
            PermissionError("private"),
            RetentionSource(replace(NOW, tenant_id="b")),
            None,
        ]
    )
    app.state.system_retention_source = read
    url = "/api/server/system/retention"
    headers = {"X-RWB-Page-User": "a"}
    with TestClient(app) as client:
        assert client.get(url, headers=headers).status_code == 403
        user = replace(user, role="admin")
        assert client.get(url).status_code == 401
        assert client.get(url + "?rwb_user=b&rwb_user=a", headers=headers).status_code == 401
        assert client.get(url, headers=list(headers.items()) * 2).status_code == 401
        read.assert_not_awaited()
        for code in (200, 403, 403, 503):
            response = client.get(url, headers=headers)
            assert response.status_code == code and response.headers["cache-control"] == "no-store"
            assert "private" not in response.text
        assert client.post(url, headers=headers).status_code == 405
    assert read.await_count == 4
