"""End-to-end HTTP integration tests for Wave 11 RSI routes (Forecast Ledger, Evolution Center & Pre-Live Readiness)."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.research_rsi import sources
from app.research_web.store import Store, StoreError

DRAFTS = "/api/research/research-drafts"


def _build_client(
    store: Store,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(research_draft_routes.router)
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    sources.bind_request(SimpleNamespace(app=app))
    return TestClient(app)


def _create_sample_draft(client: TestClient, question: str = "验证红利质量研究") -> str:
    sources_res = client.get(f"{DRAFTS}/sources")
    assert sources_res.status_code == 200, sources_res.text
    first_source = sources_res.json()["items"][0]
    resp = client.post(
        f"{DRAFTS}/",
        json={
            "request_id": f"req-{abs(hash(question))}",
            "source_id": first_source["source_id"],
            "version": first_source["version"],
            "question": question,
            "as_of": "2026-12-31",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_wave11_static_routes_do_not_shadow_draft_id_and_enforce_auth(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    for method, path, payload in [
        ("GET", f"{DRAFTS}/rsi/forecasts", None),
        (
            "POST",
            f"{DRAFTS}/rsi/forecasts",
            {
                "symbol": "600519.SH",
                "metric": "revenue",
                "horizon_date": "2027-04-30",
                "base_value": 100.0,
            },
        ),
        (
            "POST",
            f"{DRAFTS}/rsi/forecasts/fc_missing/settle",
            {
                "actual_value": 100.0,
                "observed_at": "2027-04-30",
                "attribution": "thesis_confirmed",
            },
        ),
        ("GET", f"{DRAFTS}/rsi/evolution/summary", None),
        ("POST", f"{DRAFTS}/rsi/evolution/distill", {"draft_id": "d1"}),
        (
            "POST",
            f"{DRAFTS}/rsi/evolution/components",
            {"kind": "rule", "title": "test", "source_draft_id": "d1"},
        ),
        ("PATCH", f"{DRAFTS}/rsi/evolution/components/evc_missing", {"lifecycle": "verified"}),
        ("GET", f"{DRAFTS}/d1/rsi/prelive-readiness", None),
    ]:
        res = anon.request(method, path, json=payload)
        assert res.status_code == 403, f"{method} {path} returned {res.status_code}: {res.text}"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    # Static /rsi/forecasts and /rsi/evolution/summary must NOT match /{draft_id}
    r_fc = alice.get(f"{DRAFTS}/rsi/forecasts")
    assert r_fc.status_code == 200
    assert r_fc.json()["items"] == []
    assert r_fc.json()["summary"]["total"] == 0

    r_evo = alice.get(f"{DRAFTS}/rsi/evolution/summary")
    assert r_evo.status_code == 200
    assert r_evo.json()["components"] == []
    assert r_evo.json()["progress"]["maturity_status"] == "insufficient_history"


def test_wave11_forecast_ledger_http_lifecycle_and_tenant_isolation(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")
    draft_id = _create_sample_draft(alice, "跟踪宁德时代毛利率假设")

    # Reject bool numeric & invalid band (bear > bull)
    bad_bool = alice.post(
        f"{DRAFTS}/rsi/forecasts",
        json={
            "symbol": "300750.SZ",
            "metric": "gross_margin",
            "horizon_date": "2027-04-30",
            "base_value": True,
        },
    )
    assert bad_bool.status_code == 422

    bad_band = alice.post(
        f"{DRAFTS}/rsi/forecasts",
        json={
            "symbol": "300750.SZ",
            "metric": "gross_margin",
            "horizon_date": "2027-04-30",
            "base_value": 24.0,
            "bull_value": 22.0,
            "bear_value": 26.0,
        },
    )
    assert bad_band.status_code == 400

    # Bob cannot link a forecast to Alice's draft
    cross_draft = bob.post(
        f"{DRAFTS}/rsi/forecasts",
        json={
            "draft_id": draft_id,
            "symbol": "300750.SZ",
            "metric": "revenue",
            "horizon_date": "2027-04-30",
            "base_value": 4200.0,
        },
    )
    assert cross_draft.status_code == 404

    # Alice creates forecast
    created = alice.post(
        f"{DRAFTS}/rsi/forecasts",
        json={
            "draft_id": draft_id,
            "symbol": "300750.SZ",
            "entity_name": "宁德时代",
            "metric": "gross_margin",
            "unit": "%",
            "horizon_date": "2027-04-30",
            "base_value": 24.5,
            "bull_value": 26.5,
            "bear_value": 22.0,
            "baseline_value": 22.8,
            "thesis": "神行电池占比提升叠加碳酸锂低位支撑毛利率",
            "assumptions": {"order_acceptance_delay_days": 30, "catalyst": "Q1 排产超预期"},
            "evidence_refs": ["report:catl-q4-p12"],
            "confidence": "high",
        },
    )
    assert created.status_code == 201, created.text
    fc_id = created.json()["id"]
    assert created.json()["status"] == "open"

    # Tenant isolation on list & settle
    assert bob.get(f"{DRAFTS}/rsi/forecasts").json()["items"] == []
    bob_settle = bob.post(
        f"{DRAFTS}/rsi/forecasts/{fc_id}/settle",
        json={
            "actual_value": 25.1,
            "observed_at": "2027-04-28",
            "attribution": "thesis_confirmed",
            "settlement_note": "跨租户尝试",
        },
    )
    assert bob_settle.status_code == 404

    # Alice settles once -> 200; duplicate settle -> 409
    settled = alice.post(
        f"{DRAFTS}/rsi/forecasts/{fc_id}/settle",
        json={
            "actual_value": 25.1,
            "observed_at": "2027-04-28",
            "attribution": "thesis_confirmed",
            "settlement_note": "一季报披露毛利率 25.1%，落在乐观-基准区间内",
        },
    )
    assert settled.status_code == 200, settled.text
    s_body = settled.json()
    assert s_body["status"] == "settled"
    assert s_body["settlement"]["in_scenario_band"] is True
    assert s_body["settlement"]["direction_hit"] is True

    dup = alice.post(
        f"{DRAFTS}/rsi/forecasts/{fc_id}/settle",
        json={
            "actual_value": 25.1,
            "observed_at": "2027-04-28",
            "attribution": "thesis_confirmed",
        },
    )
    assert dup.status_code == 409

    listed = alice.get(
        f"{DRAFTS}/rsi/forecasts", params={"draft_id": draft_id, "status": "settled"}
    )
    assert listed.status_code == 200
    assert listed.json()["summary"]["settled_count"] == 1
    assert listed.json()["summary"]["direction_hit_rate"] == 1.0


def test_wave11_evolution_center_http_endpoints_and_tenant_isolation(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")
    draft_id = _create_sample_draft(alice, "广发五维趋势轮动蒸馏")
    target_draft_id = _create_sample_draft(alice, "新研报复用测试草稿")

    # Bare draft with no RSI entries fails closed with 400
    empty_distill = alice.post(f"{DRAFTS}/rsi/evolution/distill", json={"draft_id": draft_id})
    assert empty_distill.status_code == 400
    assert "draft_has_no_usable_rsi_entries" in empty_distill.text

    # Seed a confirmed RSI evidence record on alice's draft, then distill -> 200
    with store.write_lock:
        store.data.setdefault("research_rsi", {}).setdefault("alice", {})[draft_id] = {
            "revision": 1,
            "records": [
                {
                    "id": "rec_ev_1",
                    "action": "verify",
                    "actor": "alice",
                    "generation": 0,
                    "created_at": "2026-12-31T06:00:00+00:00",
                    "inputs": [],
                    "result": {
                        "status": "complete",
                        "version": "v1",
                        "items": [
                            {
                                "id": "item_rule_1",
                                "kind": "rule",
                                "rule": "高股息组合月末按 20 日波动率倒数加权并设单行业 25% 上限",
                                "quote": "月末再平衡控制单一行业暴露不超过 25%",
                                "page": 4,
                                "locator": "p.4",
                                "verification": {"decision": "confirmed"},
                            }
                        ],
                    },
                }
            ],
        }
        store.save()

    distill_res = alice.post(f"{DRAFTS}/rsi/evolution/distill", json={"draft_id": draft_id})
    assert distill_res.status_code == 200, distill_res.text
    assert distill_res.json()["draft_id"] == draft_id
    assert distill_res.json()["distilled_count"] >= 1

    # Cross-tenant distill denied (404)
    bob_distill = bob.post(f"{DRAFTS}/rsi/evolution/distill", json={"draft_id": draft_id})
    assert bob_distill.status_code == 404

    # Register L2 component
    reg = alice.post(
        f"{DRAFTS}/rsi/evolution/components",
        json={
            "kind": "risk_guard",
            "title": "月度缺期强制阻断护栏",
            "summary": "任一核心字段缺失月度观察点时自动暂停模拟运行并触发对账",
            "source_draft_id": draft_id,
            "template_id": "gf_five_dim_timing",
            "tags": ["prelive", "A06"],
        },
    )
    assert reg.status_code == 201, reg.text
    comp_id = reg.json()["component_id"]
    assert reg.json()["lifecycle"] == "candidate"

    # Cross-tenant register citing Alice's draft fails closed (404)
    bob_reg = bob.post(
        f"{DRAFTS}/rsi/evolution/components",
        json={
            "kind": "rule",
            "title": "越权登记",
            "source_draft_id": draft_id,
        },
    )
    assert bob_reg.status_code == 404

    # Cross-tenant PATCH denied (404)
    bob_patch = bob.patch(
        f"{DRAFTS}/rsi/evolution/components/{comp_id}",
        json={"lifecycle": "verified"},
    )
    assert bob_patch.status_code == 404

    # Alice verifies then adopts into target draft
    v_res = alice.patch(
        f"{DRAFTS}/rsi/evolution/components/{comp_id}",
        json={"lifecycle": "verified", "note": "人工复核通过"},
    )
    assert v_res.status_code == 200
    assert v_res.json()["lifecycle"] == "verified"

    adopt_res = alice.patch(
        f"{DRAFTS}/rsi/evolution/components/{comp_id}",
        json={
            "lifecycle": "adopted",
            "target_draft_id": target_draft_id,
            "note": "在新项目中复用",
        },
    )
    assert adopt_res.status_code == 200
    assert adopt_res.json()["adoption_count"] == 1
    assert adopt_res.json()["lifecycle"] == "adopted"

    # Summary reflects L2 assets (distilled rule + registered risk_guard) & L3 metrics; Bob sees zero
    summary = alice.get(f"{DRAFTS}/rsi/evolution/summary", params={"kind": "risk_guard"})
    assert summary.status_code == 200
    body = summary.json()
    assert len(body["components"]) == 1
    assert body["progress"]["reusable_components_total"] >= 2
    assert body["progress"]["total_adoptions"] == 1

    bob_summary = bob.get(f"{DRAFTS}/rsi/evolution/summary").json()
    assert bob_summary["components"] == []
    assert bob_summary["progress"]["reusable_components_total"] == 0


def test_wave11_prelive_readiness_http_endpoint_and_isolation(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")
    draft_id = _create_sample_draft(alice, "实盘自检红利样例")

    # Alice evaluates pre-live readiness (sample draft must fail closed as blocked on A03)
    res = alice.get(
        f"{DRAFTS}/{draft_id}/rsi/prelive-readiness",
        params={"min_months": 6},
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["report"]["overall_status"] == "blocked"
    assert payload["report"]["total_gates"] == 8
    assert payload["report"]["observation_progress"]["target_months"] == 6
    assert "仅供研究与模拟观察核对" in payload["json_pack"]["disclaimer"]
    assert "A03" in payload["markdown"]

    # Invalid min_months rejected (422)
    bad = alice.get(f"{DRAFTS}/{draft_id}/rsi/prelive-readiness", params={"min_months": 0})
    assert bad.status_code == 422

    # Cross-tenant access blocked (404)
    bob_res = bob.get(f"{DRAFTS}/{draft_id}/rsi/prelive-readiness")
    assert bob_res.status_code == 404
