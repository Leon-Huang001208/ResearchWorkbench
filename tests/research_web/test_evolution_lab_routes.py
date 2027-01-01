"""API router tests for `/api/research/evolution-lab/*` (Pilot A + Pilot B self-evolution lab)."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.main_parts.routers import register_routers
from app.research_web.rsi_evolution_lab import PILOT_A_ID, PILOT_B_ID
from app.research_web.rsi_evolution_lab import routes as evo_routes
from app.research_web.store import Store, StoreError

BASE = "/api/research/evolution-lab"


def _build_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> tuple[FastAPI, TestClient]:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    store = Store(tmp_path / "evo_lab_state.db")
    app = FastAPI()
    register_routers(app, service_only=True)
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        service_only=False,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    if principal_id is None:
        app.state.report_principal_resolver = None
    else:
        app.state.report_principal_resolver = lambda request: {
            "principal_id": request.headers.get("X-Test-User") or principal_id
        }

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request: Any, exc: StoreError) -> JSONResponse:
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "detail": str(exc)})

    return app, TestClient(app)


def _stub_pilot(
    pilot_id: str, *, entry_score: float = 65.0, exit_score: float = 45.0, horizon_days: int = 20
) -> dict[str, Any]:
    return {
        "pilot_id": pilot_id,
        "title": f"Stub {pilot_id}",
        "params": {
            "entry_score": entry_score,
            "exit_score": exit_score,
            "horizon_days": horizon_days,
        },
        "honest_meta": {
            "cost_bps": 0,
            "pit_lag_days": 1,
            "vault_locked": True,
        },
    }


def test_evolution_lab_routes_mounted_and_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, client = _build_client(tmp_path, monkeypatch, principal_id=None, tenant_mode=True)
    openapi_paths = set(app.openapi()["paths"].keys())
    assert f"{BASE}/pilots" in openapi_paths
    assert f"{BASE}/pilots/{{pilot_id}}/run" in openapi_paths

    r_get = client.get(f"{BASE}/pilots")
    assert r_get.status_code == 403
    assert r_get.json()["code"] == "evolution_lab_identity_required"

    r_post = client.post(f"{BASE}/pilots/{PILOT_A_ID}/run", json={})
    assert r_post.status_code == 403


def test_evolution_lab_get_pilots_and_live_rerun_contracts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _app, client = _build_client(tmp_path, monkeypatch, principal_id="alice")
    monkeypatch.setattr(
        evo_routes,
        "run_pilot_a",
        lambda **kw: _stub_pilot(PILOT_A_ID, **kw),
    )
    monkeypatch.setattr(
        evo_routes,
        "run_pilot_b",
        lambda **kw: _stub_pilot(PILOT_B_ID, **kw),
    )
    monkeypatch.setitem(evo_routes.PILOT_REGISTRY, PILOT_A_ID, evo_routes.run_pilot_a)
    monkeypatch.setitem(evo_routes.PILOT_REGISTRY, PILOT_B_ID, evo_routes.run_pilot_b)

    r_list = client.get(f"{BASE}/pilots")
    assert r_list.status_code == 200, r_list.text
    assert r_list.headers.get("cache-control") == "private, no-store"
    body = r_list.json()
    assert body["count"] == 2
    assert [p["pilot_id"] for p in body["pilots"]] == [PILOT_A_ID, PILOT_B_ID]

    r_run = client.post(
        f"{BASE}/pilots/{PILOT_B_ID}/run",
        json={"entry_score": 70.0, "exit_score": 40.0, "horizon_days": 60},
    )
    assert r_run.status_code == 200, r_run.text
    assert r_run.headers.get("cache-control") == "private, no-store"
    run_body = r_run.json()
    assert run_body["pilot_id"] == PILOT_B_ID
    assert run_body["params"] == {"entry_score": 70.0, "exit_score": 40.0, "horizon_days": 60}


def test_evolution_lab_unknown_pilot_404_and_invalid_thresholds_422(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _app, client = _build_client(tmp_path, monkeypatch, principal_id="alice")

    r_404 = client.post(f"{BASE}/pilots/nonexistent_pilot/run", json={})
    assert r_404.status_code == 404
    assert r_404.json()["code"] == "evolution_lab_pilot_not_found"

    r_422 = client.post(
        f"{BASE}/pilots/{PILOT_A_ID}/run",
        json={"entry_score": 50.0, "exit_score": 55.0, "horizon_days": 20},
    )
    assert r_422.status_code == 422
    assert r_422.json()["code"] == "invalid_evolution_params"

    r_bool = client.post(
        f"{BASE}/pilots/{PILOT_A_ID}/run",
        json={"entry_score": True, "exit_score": 45.0, "horizon_days": 20},
    )
    assert r_bool.status_code == 422


def test_evolution_lab_missing_workdisk_data_maps_to_503(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.research_web.rsi_evolution_lab.pilot_b_national_etf import PilotBDataError

    _app, client = _build_client(tmp_path, monkeypatch, principal_id="alice")

    def _missing_a(**_kw: Any) -> dict[str, Any]:
        raise FileNotFoundError("missing csi_dividend_daily.csv")

    def _missing_b(**_kw: Any) -> dict[str, Any]:
        raise PilotBDataError("missing etf_shares_pit.parquet")

    monkeypatch.setattr(evo_routes, "run_pilot_a", _missing_a)
    monkeypatch.setattr(evo_routes, "run_pilot_b", _missing_b)
    monkeypatch.setitem(evo_routes.PILOT_REGISTRY, PILOT_A_ID, _missing_a)
    monkeypatch.setitem(evo_routes.PILOT_REGISTRY, PILOT_B_ID, _missing_b)

    r_run_b = client.post(f"{BASE}/pilots/{PILOT_B_ID}/run", json={})
    assert r_run_b.status_code == 503
    assert r_run_b.json()["code"] == "evolution_lab_data_unavailable"

    r_get_both = client.get(f"{BASE}/pilots")
    assert r_get_both.status_code == 503
    assert r_get_both.json()["code"] == "evolution_lab_data_unavailable"
