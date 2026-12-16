"""Regression tests for Original Question 16 (center / model / DSH disconnect resilience).

Verifies three concrete offline / disconnected scenarios:
1. Local full instance with unreachable DSH runtime (``DSHClient("http://127.0.0.1:1")``),
   no model API keys, and no central gateway:
   - Local UI shell and deterministic read endpoints remain available without hanging
     on center authentication or model/DSH availability.
   - ``/api/research/runtime`` explicitly surfaces disconnected status instead of crashing.
2. ``service_only`` mode (``ExternalExecutionClient``):
   - Local UI shell loads (HTTP 200) while embedded AI session creation fails closed with
     ``403 embedded_research_disabled``.
3. Core financial calculation primitives (``core.symbols``, ``core.performance``,
   ``core.units``, ``core.pit_time``) execute 100% offline with zero network/center/model deps.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.research_web.client import DSHClient, ExternalExecutionClient
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store
from core.performance import cagr, max_drawdown
from core.pit_time import filter_rows_as_of, shanghai_cutoff
from core.symbols import normalize_a_share_symbol
from core.units import to_percent_by_unit_scale


def test_q16_local_instance_stays_usable_when_dsh_and_center_unreachable(tmp_path: Path) -> None:
    """With DSH unreachable and no center gateway/model keys, local reads stay responsive."""
    store = Store(tmp_path / "rwb-local-offline")
    # Port 1 on loopback is immediately refused (fast fail, no network hang)
    client_stub = DSHClient("http://127.0.0.1:1", auth_cookie="offline-test")
    service = ResearchService(client_stub, store)
    app = create_app(service=service)

    with TestClient(app) as client:
        # 1. Local UI shell loads without center authentication
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "html" in root_resp.headers.get("content-type", "").lower()

        # 2. Deterministic local read endpoints succeed without DSH/model/center
        for path in (
            "/api/research/release",
            "/api/research/workspaces",
            "/api/research/sessions",
            "/api/research/skills",
        ):
            resp = client.get(path)
            assert (
                resp.status_code == 200
            ), f"{path} failed with {resp.status_code}: {resp.text[:200]}"

        # 3. Runtime status explicitly surfaces disconnected / unhealthy runtime rather than 500
        rt_resp = client.get("/api/research/runtime")
        assert rt_resp.status_code in (200, 503)
        if rt_resp.status_code == 200:
            rt_payload = rt_resp.json()
            assert rt_payload.get("connected") is False or rt_payload.get("ok") is False

        # 4. PIT cockpit deterministic endpoints never 500 on missing DSH/center
        for pit_path in (
            "/api/research/pit-cockpit/overview",
            "/api/research/pit-cockpit/factors",
            "/api/research/pit-cockpit/industries",
        ):
            pit_resp = client.get(pit_path)
            assert pit_resp.status_code in (
                200,
                404,
                503,
            ), f"{pit_path} crashed with {pit_resp.status_code}: {pit_resp.text[:200]}"


def test_q16_service_only_mode_fails_closed_for_embedded_ai_while_serving_ui(
    tmp_path: Path,
) -> None:
    """In service_only mode, embedded AI session creation fails closed with 403."""
    store = Store(tmp_path / "rwb-service-only")
    service = ResearchService(ExternalExecutionClient(), store)
    app = create_app(service=service)

    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        create_resp = client.post(
            "/api/research/sessions",
            json={"title": "Offline AI Session Attempt", "mode": "fingpt"},
        )
        assert create_resp.status_code == 403
        payload = create_resp.json()
        assert payload.get("error", {}).get("code") == "embedded_research_disabled"
        # UI shell remains healthy after rejected AI call
        assert client.get("/").status_code == 200


def test_q16_core_financial_primitives_run_purely_offline() -> None:
    """Core financial calculation primitives execute deterministically with zero external deps."""
    assert normalize_a_share_symbol("600519") == "600519.SH"
    assert to_percent_by_unit_scale(0.125, "ratio") == 12.5
    dd, duration = max_drawdown([1.0, 1.2, 0.9, 1.1])
    assert abs(dd - (-0.25)) < 1e-9
    assert duration >= 1
    assert abs(cagr(0.21, 2.0) - 0.1) < 1e-9
    assert shanghai_cutoff("2026-04-20T18:00:00+08:00").utcoffset().total_seconds() == 8 * 3600
    rows = [
        {"available_at": "2026-04-20", "profit": 100},
        {"available_at": "2026-05-08", "profit": 80},
    ]
    before = filter_rows_as_of(rows, as_of="2026-04-19")
    after_first = filter_rows_as_of(rows, as_of="2026-04-21")
    after_revision = filter_rows_as_of(rows, as_of="2026-05-09")
    assert before == []
    assert [r["profit"] for r in after_first] == [100]
    assert [r["profit"] for r in after_revision] == [100, 80]
