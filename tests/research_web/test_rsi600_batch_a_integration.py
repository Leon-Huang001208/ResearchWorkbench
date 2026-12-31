"""End-to-end Batch A integration tests for RSI 600-Question Pillars 1-5 routers.

Verifies that all four Batch A FastAPI routers (`rsi_autopilot`, `rsi_today`,
`rsi_strategy_studio`, `rsi_knowledge`) mount cleanly via `register_routers`,
enforce fail-closed tenant authentication and isolation, and interoperate in a
cross-module research workflow (Autopilot -> Today Deck -> Strategy Studio ->
Knowledge Graph).
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.main_parts.routers import register_routers
from app.research_web.store import Store, StoreError

AUTOPILOT = "/api/research/rsi-autopilot"
TODAY = "/api/research/rsi-today"
STUDIO = "/api/research/rsi-studio"
KNOWLEDGE = "/api/research/rsi-knowledge"


def _build_mounted_client(
    tmp_path: Path,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> tuple[FastAPI, TestClient]:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    store = Store(tmp_path / "batch_a_state.db")
    app = FastAPI()
    register_routers(app, service_only=True)

    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        report_workflows=SimpleNamespace(catalog=catalog),
    )

    if principal_id is None:
        app.state.report_principal_resolver = None
    else:
        app.state.report_principal_resolver = lambda request: {
            "principal_id": request.headers.get("X-Test-User") or principal_id
        }

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return app, TestClient(app)


def test_batch_a_routers_mounted_and_fail_closed(tmp_path: Path, monkeypatch) -> None:
    app, client = _build_mounted_client(tmp_path, monkeypatch, principal_id=None, tenant_mode=True)

    openapi_paths = set(app.openapi()["paths"].keys())
    assert f"{AUTOPILOT}/overview" in openapi_paths
    assert f"{AUTOPILOT}/mandates" in openapi_paths
    assert f"{TODAY}/command-deck" in openapi_paths
    assert f"{TODAY}/decisions" in openapi_paths
    assert f"{STUDIO}/strategies" in openapi_paths
    assert f"{STUDIO}/sector-rotation/backtest" in openapi_paths
    assert f"{KNOWLEDGE}/overview" in openapi_paths
    assert f"{KNOWLEDGE}/graph/propagate" in openapi_paths

    for endpoint in (
        f"{AUTOPILOT}/overview",
        f"{TODAY}/command-deck",
        f"{STUDIO}/strategies",
        f"{KNOWLEDGE}/overview",
    ):
        resp = client.get(endpoint)
        assert (
            resp.status_code == 403
        ), f"Expected 403 fail-closed on {endpoint}, got {resp.status_code}"


def test_batch_a_cross_module_e2e_flow(tmp_path: Path, monkeypatch) -> None:
    _app, client = _build_mounted_client(tmp_path, monkeypatch, principal_id="alice")
    headers = {"X-Research-User-Action": "?1"}

    # 1. Autopilot: create mandate, advance M1-M7, run independent IC review
    m_res = client.post(
        f"{AUTOPILOT}/mandates",
        json={
            "question": "验证高股息五维选股与科技行业轮动的组合相关性",
            "title": "红利与行业轮动自主研究",
            "trigger_type": "command",
            "sources": ["local_draft"],
            "budget_cap_cents": 25000,
            "currency": "CNY",
        },
        headers=headers,
    )
    assert m_res.status_code == 201, m_res.text
    mandate = m_res.json()
    mandate_id = mandate["mandate_id"]

    adv_res = client.post(
        f"{AUTOPILOT}/mandates/{mandate_id}/advance",
        json={"max_steps": 6},
        headers=headers,
    )
    assert adv_res.status_code == 200, adv_res.text

    ic_res = client.post(
        f"{AUTOPILOT}/mandates/{mandate_id}/ic-review",
        json={
            "votes": [
                {
                    "role_id": "red_team_auditor",
                    "reviewer_id": "reviewer_bob",
                    "vote": "defer",
                    "rationale": "需先核验高换手期流动性冲击与费率敏感度",
                },
                {
                    "role_id": "quant_engineer",
                    "reviewer_id": "reviewer_carol",
                    "vote": "approve",
                    "rationale": "样本外收益与回撤控制均达到基准要求",
                },
            ],
            "red_team_objection": "高股息板块在利率快速上行期存在估值收敛风险，需加设利率过滤。",
            "minority_opinions": ["建议保留 15% 现金期权缓冲以应对风格切换。"],
        },
        headers=headers,
    )
    assert ic_res.status_code == 201, ic_res.text
    ic_body = ic_res.json()
    assert ic_body["human_approval_required"] is True
    assert ic_body["live_or_sim_granted"] is False
    assert len(ic_body["minority_opinions"]) >= 1

    # 2. Today Command Deck: register decision linked to the mandate, inspect 4 zones, resolve
    d_res = client.post(
        f"{TODAY}/decisions",
        json={
            "category": "research_promotion",
            "title": f"裁决自主研究 {mandate['title']} 是否进入策略工坊回测",
            "summary_1m": "IC 评审已附带红队反对意见，待人工拍板是否晋升 R2 回测。",
            "brief_5m": f"关联任务 {mandate_id}，红队提示利率上行期估值风险。",
            "deadline_at": "2026-12-31T18:00:00Z",
            "default_consequence": "保持研究冻结，不触发任何自动交易或模拟盘。",
            "estimated_minutes": 10,
        },
        headers=headers,
    )
    assert d_res.status_code == 201, d_res.text
    decision_id = d_res.json()["decision_id"]

    ev_res = client.post(
        f"{TODAY}/events",
        json={
            "source_event_key": f"autopilot:{mandate_id}:ic-ready",
            "source_name": "rsi-autopilot",
            "category": "research",
            "severity": "high",
            "title": "自主研究任务完成 IC 评审，等待最终人工裁决",
            "summary_1m": "已完成多角色独立复核，红队提出利率敏感度警示。",
            "impacted_links": [
                {
                    "kind": "mandate",
                    "id": mandate_id,
                    "label": mandate["title"],
                    "href": "#/fingpt?view=projects&rsi=evidence&w11=autopilot",
                }
            ],
        },
        headers=headers,
    )
    assert ev_res.status_code == 201, ev_res.text

    deck_res = client.get(f"{TODAY}/command-deck?cadence=daily&depth=5m&available_minutes=30")
    assert deck_res.status_code == 200, deck_res.text
    deck = deck_res.json()
    for zone in ("critical_risks", "key_changes", "awaiting_my_decision", "continue_work"):
        assert zone in deck
    assert any(item["decision_id"] == decision_id for item in deck["awaiting_my_decision"]["items"])

    resolve_res = client.post(
        f"{TODAY}/decisions/{decision_id}/resolve",
        json={
            "status": "approved",
            "rationale": "同意进入策略工坊完成 PIT 因子检验与行业轮动回测",
        },
        headers=headers,
    )
    assert resolve_res.status_code == 200, resolve_res.text
    assert resolve_res.json()["status"] == "approved"
    assert len(resolve_res.json()["audit_log"]) == 1

    # 3. Strategy Studio: inspect presets, create immutable v2 patch, run factor/ML/sector-rotation
    list_res = client.get(f"{STUDIO}/strategies")
    assert list_res.status_code == 200, list_res.text
    strategies = list_res.json()["items"]
    assert len(strategies) >= 2
    target_strategy_id = strategies[0]["strategy_id"]

    patch_res = client.patch(
        f"{STUDIO}/strategies/{target_strategy_id}",
        json={
            "source_view": "form",
            "change_summary": f"承接自主任务 {mandate_id} 调优调仓频率",
            "rebalance_freq": "monthly",
        },
        headers=headers,
    )
    assert patch_res.status_code == 200, patch_res.text
    assert patch_res.json()["ir"]["version"] >= 2

    factor_eval = client.post(
        f"{STUDIO}/factors/evaluate",
        json={"factor_code": "val_pb_pct_60m", "use_reference_demo": True},
        headers=headers,
    )
    assert factor_eval.status_code == 200, factor_eval.text
    assert factor_eval.json()["mode"] == "reference_demo"

    ml_res = client.post(
        f"{STUDIO}/ml/walkforward",
        json={"use_reference_demo": True, "model_type": "ridge_logistic"},
        headers=headers,
    )
    assert ml_res.status_code == 200, ml_res.text
    assert ml_res.json()["leakage_checks"]["passed"] is True

    rot_res = client.post(
        f"{STUDIO}/sector-rotation/backtest",
        json={},
        headers=headers,
    )
    assert rot_res.status_code == 200, rot_res.text
    assert rot_res.json()["pit_alignment"] == "strict_t_minus_1"

    # 4. Knowledge Graph: ingest report, build shock graph, export Obsidian
    rep_res = client.post(
        f"{KNOWLEDGE}/reports",
        json={
            "title": "高股息五维筛选与利率周期敏感度研究",
            "category": "strategy",
            "author": "研究团队",
            "institution": "内部投研",
            "published_date": "2026-12-30",
            "abstract": "结合红利质量与长端利率变动检验防御收益。",
            "full_text": "正文：采用过去60个月PB分位、股息率与自由现金流覆盖率构建五维模型。",
        },
        headers=headers,
    )
    assert rep_res.status_code == 201, rep_res.text
    report_id = rep_res.json()["report_id"]

    e1 = client.post(
        f"{KNOWLEDGE}/graph/entities",
        json={"canonical_name": "长端国债收益率", "entity_type": "macro_indicator"},
        headers=headers,
    )
    e2 = client.post(
        f"{KNOWLEDGE}/graph/entities",
        json={"canonical_name": "高股息公用事业板块", "entity_type": "industry"},
        headers=headers,
    )
    assert e1.status_code == 201 and e2.status_code == 201, (e1.text, e2.text)
    e1_id = e1.json()["entity_id"]
    e2_id = e2.json()["entity_id"]

    edge_res = client.post(
        f"{KNOWLEDGE}/graph/edges",
        json={
            "source_entity_id": e1_id,
            "target_entity_id": e2_id,
            "relation_type": "macro_drives",
            "direction": "-1",
            "exposure_ratio": 0.45,
            "evidence_level": "statistical",
            "source_ref": report_id,
            "note": f"关联研报 {report_id}",
        },
        headers=headers,
    )
    assert edge_res.status_code == 201, edge_res.text

    prop_res = client.post(
        f"{KNOWLEDGE}/graph/propagate",
        json={"start_entity_id": e1_id, "shock_magnitude": 1.0, "max_hops": 2},
        headers=headers,
    )
    assert prop_res.status_code == 200, prop_res.text
    assert len(prop_res.json()["paths"]) >= 1

    obs_res = client.get(f"{KNOWLEDGE}/obsidian/export")
    assert obs_res.status_code == 200, obs_res.text
    assert obs_res.json()["note_count"] >= 1


def test_batch_a_strict_tenant_isolation(tmp_path: Path, monkeypatch) -> None:
    _app, client = _build_mounted_client(tmp_path, monkeypatch, principal_id="alice")
    alice_h = {"X-Test-User": "alice", "X-Research-User-Action": "?1"}
    bob_h = {"X-Test-User": "bob", "X-Research-User-Action": "?1"}

    m_id = client.post(
        f"{AUTOPILOT}/mandates",
        json={"question": "Alice 私有研究指令", "sources": ["local_draft"]},
        headers=alice_h,
    ).json()["mandate_id"]
    assert client.get(f"{AUTOPILOT}/mandates/{m_id}", headers=bob_h).status_code == 404

    d_id = client.post(
        f"{TODAY}/decisions",
        json={
            "category": "risk_override",
            "title": "Alice 私有风控裁决",
            "summary_1m": "仅限 Alice 可见",
            "deadline_at": "2026-12-31T18:00:00Z",
            "default_consequence": "维持暂停",
        },
        headers=alice_h,
    ).json()["decision_id"]
    assert (
        client.post(
            f"{TODAY}/decisions/{d_id}/resolve",
            json={"status": "approved", "rationale": "跨租户越权尝试"},
            headers=bob_h,
        ).status_code
        == 404
    )

    f_res = client.post(
        f"{STUDIO}/factors",
        json={"code": "alice_private_alpha", "name": "Alice 私有因子", "library_scope": "draft"},
        headers=alice_h,
    )
    assert f_res.status_code == 201
    bob_factors = client.get(f"{STUDIO}/factors", headers=bob_h).json()["items"]
    assert not any(f["code"] == "alice_private_alpha" for f in bob_factors)

    r_res = client.post(
        f"{KNOWLEDGE}/reports",
        json={
            "title": "Alice 私有研报",
            "category": "equity",
            "author": "Alice",
            "published_date": "2026-12-30",
        },
        headers=alice_h,
    )
    assert r_res.status_code == 201
    bob_reports = client.get(f"{KNOWLEDGE}/reports", headers=bob_h).json()["items"]
    assert not any(r["title"] == "Alice 私有研报" for r in bob_reports)
