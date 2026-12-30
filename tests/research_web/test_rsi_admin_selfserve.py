"""Tests for Wave 8 Track 1 — Admin-Only Self-Service RSI Grants & Monthly Data Binding API."""

from __future__ import annotations

import json
import stat
from contextlib import nullcontext
from datetime import UTC, date, datetime, time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.datahub.rsi_monthly_store import DB_FILENAME, RsiMonthlyStore
from app.research_web.research_rsi import grants
from app.research_web.store import Store, StoreError

ADMIN_BASE = "/api/research/research-drafts/rsi-admin"


def _make_app(
    tmp_path: Path,
    *,
    user_factory=None,
    principal_resolver=None,
    multiuser_pool: bool = True,
) -> tuple[FastAPI, Store]:
    store = Store(tmp_path / "store")
    store.save()

    app = FastAPI()
    app.include_router(research_draft_routes.router)
    app.state.research = SimpleNamespace(
        store=store,
        report_workflows=SimpleNamespace(
            catalog=SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
        ),
    )
    if multiuser_pool:
        app.state.pool = SimpleNamespace(primary_user_id="admin-1")
    if principal_resolver is not None:
        app.state.report_principal_resolver = principal_resolver

    if user_factory is not None:

        @app.middleware("http")
        async def _attach_user(request: Request, call_next):
            user = user_factory(request)
            if user is not None:
                request.state.user = user
            return await call_next(request)

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    return app, store


def _seed_monthly_store(store: Store) -> RsiMonthlyStore:
    monthly = RsiMonthlyStore(store.root)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    observations = [
        {
            "period": "2024-11",
            "observed_trading_date": date(2024, 11, 29),
            "available_at": datetime.combine(date(2024, 11, 29), time(7, 0), UTC),
            "values": {"pb": 0.78, "volatility": 1.12, "cpi_yoy": 0.2},
        },
        {
            "period": "2024-12",
            "observed_trading_date": date(2024, 12, 31),
            "available_at": datetime.combine(date(2024, 12, 31), time(7, 0), UTC),
            "values": {"pb": 0.81, "volatility": 1.09, "cpi_yoy": 0.1},
        },
    ]
    monthly.ingest_monthly_observations(
        market="H00922.CSI",
        source_id="workdisk_gf_full",
        source_origin="csi_dividend_monthly.csv",
        observations=observations,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    return monthly


def _all_five_requests(client: TestClient, *, headers: dict[str, str] | None = None):
    hdrs = headers or {}
    return [
        client.get(f"{ADMIN_BASE}/grants", headers=hdrs),
        client.post(
            f"{ADMIN_BASE}/grants/extraction",
            json={
                "recipient": "harness://builtin-agy",
                "model": "gemini-4-neon-high",
                "limit_cents": 100,
            },
            headers=hdrs,
        ),
        client.delete(f"{ADMIN_BASE}/grants/extraction/grt_0123456789abcdef", headers=hdrs),
        client.post(
            f"{ADMIN_BASE}/grants/data-binding",
            json={"market": "H00922.CSI", "fields": ["pb", "volatility"]},
            headers=hdrs,
        ),
        client.delete(f"{ADMIN_BASE}/grants/data-binding/bnd_0123456789abcdef", headers=hdrs),
    ]


def test_non_admin_member_fails_closed_403_on_all_five_endpoints(tmp_path):
    app, store = _make_app(
        tmp_path,
        user_factory=lambda _req: SimpleNamespace(id="member-1", role="member", enabled=True),
    )
    _seed_monthly_store(store)

    with TestClient(app) as client:
        for resp in _all_five_requests(client):
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "administrator_required"


def test_unauthenticated_and_local_primary_fallback_fail_closed_403_on_all_five_endpoints(tmp_path):
    # Case 1: Local resident fallback (no pool, no user -> resolves to local_primary)
    app_local, _ = _make_app(tmp_path / "local", multiuser_pool=False)
    with TestClient(app_local) as client:
        for resp in _all_five_requests(client):
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "administrator_required"

    # Case 2: Multiuser pool active, no authenticated user -> 403 even with spoofed headers
    app_unauth, _ = _make_app(tmp_path / "unauth", multiuser_pool=True)
    spoof_headers = {
        "X-RWB-Page-User": "admin-1",
        "X-Account-Id": "admin-1",
        "X-User-Role": "admin",
    }
    with TestClient(app_unauth) as client:
        for resp in _all_five_requests(client, headers=spoof_headers):
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "administrator_required"


def test_disabled_admin_and_header_spoofing_fail_closed_403(tmp_path):
    # Disabled admin must be denied
    app_disabled, _ = _make_app(
        tmp_path / "disabled",
        user_factory=lambda _req: SimpleNamespace(id="admin-1", role="admin", enabled=False),
    )
    with TestClient(app_disabled) as client:
        for resp in _all_five_requests(client):
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "administrator_required"

    # Authenticated admin with mismatched X-RWB-Page-User header must be denied
    app_spoof, _ = _make_app(
        tmp_path / "spoof",
        user_factory=lambda _req: SimpleNamespace(id="admin-1", role="admin", enabled=True),
    )
    with TestClient(app_spoof) as client:
        for resp in _all_five_requests(client, headers={"X-RWB-Page-User": "other-user"}):
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "administrator_required"
        resp_q = client.get(f"{ADMIN_BASE}/grants?rwb_user=other-user")
        assert resp_q.status_code == 403


def test_admin_extraction_grant_list_revoke_roundtrip_and_no_secret_leak(tmp_path):
    app, store = _make_app(
        tmp_path,
        user_factory=lambda _req: SimpleNamespace(id="admin-1", role="admin", enabled=True),
    )

    with TestClient(app) as client:
        # Initial list when no sidecar and no monthly SQLite exist (must NOT auto-create SQLite!)
        initial = client.get(f"{ADMIN_BASE}/grants")
        assert initial.status_code == 200
        body = initial.json()
        assert body["admin_owner"] == "admin-1"
        assert body["extraction_grants"] == []
        assert body["data_bindings"] == []
        assert body["monthly_store"]["available"] is False
        assert not (store.root / DB_FILENAME).exists()

        # Grant AGY Neon preset with budget cap
        created = client.post(
            f"{ADMIN_BASE}/grants/extraction",
            json={
                "recipient": "harness://builtin-agy",
                "model": "gemini-4-neon-high",
                "limit_cents": 250,
            },
        )
        assert created.status_code == 201
        grant = created.json()["grant"]
        grant_id = grant["id"]
        assert grant_id.startswith("grt_")
        assert grant["owner"] == "admin-1"
        assert grant["recipient"] == "harness://builtin-agy"
        assert grant["model"] == "gemini-4-neon-high"
        assert grant["limit_cents"] == 250
        assert grant["active"] is True
        assert grant["created_at"]

        # Verify atomic 0o600 sidecar permissions on disk
        sidecar_path = grants.grants_file_path(store)
        assert sidecar_path.is_file()
        assert stat.S_IMODE(sidecar_path.stat().st_mode) == 0o600

        # Account-level grant resolves for real uploaded PDFs
        sample_sha = "a" * 64
        resolved = grants.read_grant(store, "admin-1", f"upload:{sample_sha}", sample_sha)
        assert resolved is not None
        assert resolved["allowed"] is True
        assert resolved["recipient"] == "harness://builtin-agy"
        assert resolved["model"] == "gemini-4-neon-high"

        # Even if raw sidecar had an unexpected secret key, GET strips it via allowlist serializer
        raw = json.loads(sidecar_path.read_text(encoding="utf-8"))
        raw["admin-1"]["upload:*"]["*"]["api_token"] = "sk-never-leak-this-secret"
        raw["admin-1"]["upload:*"]["*"]["authorization"] = "Bearer top-secret"
        sidecar_path.write_text(json.dumps(raw), encoding="utf-8")

        listed = client.get(f"{ADMIN_BASE}/grants")
        assert listed.status_code == 200
        listed_text = listed.text
        assert "sk-never-leak-this-secret" not in listed_text
        assert "top-secret" not in listed_text
        items = listed.json()["extraction_grants"]
        assert len(items) == 1
        assert items[0]["id"] == grant_id
        assert items[0]["limit_cents"] == 250
        assert items[0]["active"] is True

        # Revoke by grant_id
        revoked = client.delete(f"{ADMIN_BASE}/grants/extraction/{grant_id}")
        assert revoked.status_code == 200
        assert revoked.json()["revoked"] is True
        assert revoked.json()["grant"]["active"] is False

        # Revocation takes effect immediately on read_grant and GET
        assert grants.read_grant(store, "admin-1", f"upload:{sample_sha}", sample_sha) is None
        after_list = client.get(f"{ADMIN_BASE}/grants").json()["extraction_grants"]
        assert after_list == []

        # Idempotent re-revoke returns 200; unknown grant_id returns 404
        assert client.delete(f"{ADMIN_BASE}/grants/extraction/{grant_id}").status_code == 200
        missing = client.delete(f"{ADMIN_BASE}/grants/extraction/grt_doesnotexist00")
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "grant_not_found"


@pytest.mark.parametrize(
    "bad_recipient",
    [
        "https://evil.example.com/v1/chat/completions",
        "http://169.254.169.254/latest/meta-data",
        "http://127.0.0.1:9999/exfil",
        "harness://unlisted-custom",
        "harness://../escape",
        "ftp://example.com/model",
        "file:///etc/passwd",
        "javascript:alert(1)",
    ],
)
def test_admin_extraction_grant_rejects_arbitrary_or_invalid_recipient_urls(
    tmp_path, bad_recipient
):
    app, _ = _make_app(
        tmp_path,
        user_factory=lambda _req: SimpleNamespace(id="admin-1", role="admin", enabled=True),
    )

    with TestClient(app) as client:
        resp = client.post(
            f"{ADMIN_BASE}/grants/extraction",
            json={
                "recipient": bad_recipient,
                "model": "gemini-4-neon-high",
                "limit_cents": 100,
            },
        )
        assert resp.status_code == 422


def test_admin_extraction_grant_validates_limit_bounds_and_owner(tmp_path):
    app, _ = _make_app(
        tmp_path,
        user_factory=lambda _req: SimpleNamespace(id="admin-1", role="admin", enabled=True),
    )

    with TestClient(app) as client:
        for bad_limit in (0, -10, 100001, True):
            resp = client.post(
                f"{ADMIN_BASE}/grants/extraction",
                json={
                    "recipient": "harness://builtin-agy",
                    "model": "gemini-4-neon-high",
                    "limit_cents": bad_limit,
                },
            )
            assert resp.status_code == 422, f"limit_cents={bad_limit!r} should be rejected"

        local_owner = client.post(
            f"{ADMIN_BASE}/grants/extraction",
            json={
                "owner": "local_primary",
                "recipient": "harness://builtin-agy",
                "model": "gemini-4-neon-high",
                "limit_cents": 100,
            },
        )
        assert local_owner.status_code == 422


def test_admin_data_binding_fail_closed_and_bind_revoke_roundtrip(tmp_path):
    app, store = _make_app(
        tmp_path,
        user_factory=lambda _req: SimpleNamespace(id="admin-1", role="admin", enabled=True),
    )

    with TestClient(app) as client:
        # 1. Fail closed 404 when local SQLite monthly store does not exist yet
        no_store = client.post(
            f"{ADMIN_BASE}/grants/data-binding",
            json={"market": "H00922.CSI", "fields": ["pb", "volatility"]},
        )
        assert no_store.status_code == 404
        assert no_store.json()["error"]["code"] == "monthly_store_missing"
        assert not (store.root / DB_FILENAME).exists()

        # 2. Seed real monthly observations in SQLite store
        monthly = _seed_monthly_store(store)

        # 3. Fail closed on nonexistent market (404), missing fields (422), empty fields (422),
        #    and mismatched provenance_mode (422)
        unknown_market = client.post(
            f"{ADMIN_BASE}/grants/data-binding",
            json={"market": "UNKNOWN.CSI", "fields": ["pb"]},
        )
        assert unknown_market.status_code == 404
        assert unknown_market.json()["error"]["code"] == "market_not_found"

        missing_field = client.post(
            f"{ADMIN_BASE}/grants/data-binding",
            json={"market": "H00922.CSI", "fields": ["pb", "nonexistent_metric"]},
        )
        assert missing_field.status_code == 422
        assert missing_field.json()["error"]["code"] == "fields_not_found"

        empty_fields = client.post(
            f"{ADMIN_BASE}/grants/data-binding",
            json={"market": "H00922.CSI", "fields": []},
        )
        assert empty_fields.status_code == 422

        wrong_mode = client.post(
            f"{ADMIN_BASE}/grants/data-binding",
            json={
                "market": "H00922.CSI",
                "fields": ["pb", "volatility"],
                "provenance_mode": "realtime_captured",
            },
        )
        assert wrong_mode.status_code == 422
        assert wrong_mode.json()["error"]["code"] == "provenance_mode_mismatch"

        # 4. Happy bind roundtrip (auto-selects all stored fields when omitted)
        bound = client.post(
            f"{ADMIN_BASE}/grants/data-binding",
            json={"market": "H00922.CSI"},
        )
        assert bound.status_code == 201
        binding = bound.json()["binding"]
        binding_id = binding["id"]
        assert binding_id.startswith("bnd_")
        assert binding["owner"] == "admin-1"
        assert binding["market"] == "H00922.CSI"
        assert set(binding["fields"]) == {"cpi_yoy", "pb", "volatility"}
        assert binding["field_count"] == 3
        assert binding["provenance_mode"] == "historical_vintage"
        assert binding["active"] is True

        # Live store immediately resolves the binding for admin-1
        assert monthly.resolve_binding("admin-1", "pb") is not None

        # GET returns both monthly_store coverage summary and active data_bindings
        overview = client.get(f"{ADMIN_BASE}/grants").json()
        assert overview["monthly_store"]["available"] is True
        assert overview["monthly_store"]["market_count"] == 1
        mkt = overview["monthly_store"]["markets"][0]
        assert mkt["market"] == "H00922.CSI"
        assert mkt["field_count"] == 3
        assert mkt["min_periods"] == 2
        assert mkt["max_periods"] == 2
        assert len(overview["data_bindings"]) == 1
        assert overview["data_bindings"][0]["id"] == binding_id

        # 5. Revoke binding cleanly
        unbound = client.delete(f"{ADMIN_BASE}/grants/data-binding/{binding_id}")
        assert unbound.status_code == 200
        assert unbound.json()["revoked"] is True
        assert unbound.json()["binding"]["active"] is False
        assert monthly.resolve_binding("admin-1", "pb") is None

        # Active list is now empty; unknown binding_id returns 404
        assert client.get(f"{ADMIN_BASE}/grants").json()["data_bindings"] == []
        missing_b = client.delete(f"{ADMIN_BASE}/grants/data-binding/bnd_doesnotexist00")
        assert missing_b.status_code == 404
        assert missing_b.json()["error"]["code"] == "binding_not_found"
