"""End-to-end Batch B integration tests for RSI 600-Question Pillars 6-8 & Matrix routers.

Verifies that all four Batch B FastAPI routers (`rsi_deep_research`,
`rsi_portfolio`, `rsi_personal_exam`, `rsi_matrix`) mount cleanly via
`register_routers`, enforce fail-closed tenant authentication and isolation,
and interoperate in a cross-module research workflow whose live SQLite records
are reflected honestly by the 600-Question Traceability Matrix self-audit.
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

DEEP = "/api/research/rsi-deep"
PORTFOLIO = "/api/research/rsi-portfolio"
PERSONAL = "/api/research/rsi-personal"
MATRIX = "/api/research/rsi-matrix"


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
    store = Store(tmp_path / "batch_b_state.db")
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


def test_batch_b_routers_mounted_and_fail_closed(tmp_path: Path, monkeypatch) -> None:
    app, client = _build_mounted_client(tmp_path, monkeypatch, principal_id=None, tenant_mode=True)

    openapi_paths = set(app.openapi()["paths"].keys())
    assert f"{DEEP}/overview" in openapi_paths
    assert f"{DEEP}/macro/analyze" in openapi_paths
    assert f"{DEEP}/companies/model" in openapi_paths
    assert f"{DEEP}/companies/orders/reconcile" in openapi_paths
    assert f"{PORTFOLIO}/overview" in openapi_paths
    assert f"{PORTFOLIO}/accounts" in openapi_paths
    assert f"{PORTFOLIO}/risk/lookthrough" in openapi_paths
    assert f"{PORTFOLIO}/decisions" in openapi_paths
    assert f"{PORTFOLIO}/attribution/compute" in openapi_paths
    assert f"{PERSONAL}/overview" in openapi_paths
    assert f"{PERSONAL}/handbook/evaluate" in openapi_paths
    assert f"{PERSONAL}/memory" in openapi_paths
    assert f"{PERSONAL}/exams/blind-eval" in openapi_paths
    assert f"{PERSONAL}/templates" in openapi_paths
    assert f"{MATRIX}/audit" in openapi_paths
    assert f"{MATRIX}/questions" in openapi_paths

    for endpoint in (
        f"{DEEP}/overview",
        f"{PORTFOLIO}/overview",
        f"{PERSONAL}/overview",
        f"{MATRIX}/audit",
        f"{MATRIX}/questions",
    ):
        resp = client.get(endpoint)
        assert (
            resp.status_code == 403
        ), f"Expected 403 fail-closed on {endpoint}, got {resp.status_code}"


def test_batch_b_cross_module_e2e_flow_and_live_matrix_audit(tmp_path: Path, monkeypatch) -> None:
    _app, client = _build_mounted_client(tmp_path, monkeypatch, principal_id="alice")
    headers = {"X-Research-User-Action": "?1"}

    # 1. Pillar 6 Deep Research: macro 4-cycle + industry dossier + 3-statement valuation + order dedup
    r_macro = client.post(
        f"{DEEP}/macro/analyze",
        json={
            "region": "CN",
            "indicators": [
                {
                    "indicator_code": "pmi",
                    "value": 51.2,
                    "prior_value": 49.9,
                    "effective_at": "2026-11-30",
                    "published_at": "2026-12-01",
                    "revision_tag": "final",
                },
                {
                    "indicator_code": "cpi",
                    "yoy_delta": -0.2,
                    "effective_at": "2026-11-30",
                    "published_at": "2026-12-09",
                    "revision_tag": "final",
                },
            ],
            "policy_events": [{"stage": "funding", "summary": "专项债发行节奏加快"}],
        },
        headers=headers,
    )
    assert r_macro.status_code == 200, r_macro.text
    assert r_macro.headers.get("cache-control") == "private, no-store"
    assert r_macro.json()["investment_clock_phase"] == "recovery"

    r_ind = client.post(
        f"{DEEP}/industries/dossier",
        json={
            "industry_code": "IND-GRID-PWR",
            "industry_name": "特高压电网设备",
            "template_key": "manufacturing",
            "prosperity_dimensions": {
                "demand": {"score": 1.5, "trend": "up"},
                "price": {"score": 0.6, "trend": "up"},
                "earnings": {"score": 1.2, "trend": "up"},
            },
            "evidence_sources": ["国网招标批次统计", "主要厂商在手订单公告"],
        },
        headers=headers,
    )
    assert r_ind.status_code == 200, r_ind.text
    assert r_ind.json()["inflection_stage"] == "confirmed"

    r_cmp = client.post(
        f"{DEEP}/companies/model",
        json={
            "symbol": "600406.SH",
            "company_name": "国电南瑞",
            "current_price": 25.0,
            "order_backlog": 1800.0,
            "acceptance_rate": 0.88,
            "asp": 1.15,
        },
        headers=headers,
    )
    assert r_cmp.status_code == 200, r_cmp.text
    cmp_body = r_cmp.json()
    assert cmp_body["balance_check_ok"] is True

    r_ord = client.post(
        f"{DEEP}/companies/orders/reconcile",
        json={
            "symbol": "600406.SH",
            "company_name": "国电南瑞",
            "orders": [
                {"contract_id": "C-100", "performance_obligation_id": "PO-1", "amount": 300.0},
                {
                    "contract_id": "C-100-SUP",
                    "parent_contract_id": "C-100",
                    "performance_obligation_id": "PO-1",
                    "amount": 360.0,
                    "event_type": "supplement",
                },
            ],
        },
        headers=headers,
    )
    assert r_ord.status_code == 200, r_ord.text
    assert r_ord.json()["confirmed_net_total"] == 360.0
    assert r_ord.json()["duplicate_stripped_total"] == 300.0

    # 2. Pillar 7 Portfolio & Decision Center: simulation account (no live exec), lookthrough, memo, attribution
    r_acct = client.post(
        f"{PORTFOLIO}/accounts",
        json={
            "name": "模拟核心稳健组合",
            "account_type": "paper_simulation",
            "initial_cash": 1_000_000.0,
        },
        headers=headers,
    )
    assert r_acct.status_code == 201, r_acct.text
    assert r_acct.headers.get("cache-control") == "private, no-store"
    acct = r_acct.json()["account"]
    assert acct["live_execution_enabled"] is False
    acct_id = acct["account_id"]

    r_buy = client.post(
        f"{PORTFOLIO}/accounts/{acct_id}/events",
        json={
            "event_type": "buy_fill",
            "receipt_id": "batch-b-e2e-fill-1",
            "security_id": "600406.SH",
            "quantity": 10000,
            "price": 25.0,
            "fee": 80.0,
            "payload": {"sector": "电力设备"},
        },
        headers=headers,
    )
    assert r_buy.status_code == 201, r_buy.text

    r_lt = client.post(
        f"{PORTFOLIO}/risk/lookthrough", json={"account_id": acct_id}, headers=headers
    )
    assert r_lt.status_code == 200, r_lt.text
    assert r_lt.json()["auto_relax_allowed"] is False

    r_trim = client.post(
        f"{PORTFOLIO}/risk/trim-plan",
        json={"account_id": acct_id, "limits": {"max_single_company": 0.15}},
        headers=headers,
    )
    assert r_trim.status_code == 200, r_trim.text
    assert len(r_trim.json()["scenarios"]) == 3

    r_opp = client.post(
        f"{PORTFOLIO}/opportunities",
        json={"security_id": "600406.SH", "stage": "investable", "price_limit": 26.0},
        headers=headers,
    )
    assert r_opp.status_code == 201, r_opp.text

    r_memo = client.post(
        f"{PORTFOLIO}/decisions",
        json={
            "security_id": "600406.SH",
            "as_of": "2026-12-31",
            "strongest_counter_evidence": "若电网资本开支增速放缓至 3% 以下，估值中枢将承压。",
            "verdict": "buy_staged",
            "tranches": [
                {
                    "tranche_no": 1,
                    "weight_pct": 0.08,
                    "price_condition": "<= 25.5 元",
                    "evidence_condition": "中标金额同比正增长",
                    "cancel_condition": "单日高开超 3% 撤单",
                }
            ],
            "exit_plan": {
                "valuation_exit": "PE 超过 25x 分批减仓",
                "thesis_break": "电网投资增速转负立即退出",
            },
            "restart_condition": "回落至 25.0 元以下重新评估",
        },
        headers=headers,
    )
    assert r_memo.status_code == 201, r_memo.text
    assert r_memo.json()["memo"]["is_frozen"] is True

    r_attr = client.post(
        f"{PORTFOLIO}/attribution/compute",
        json={
            "valuations": [
                {"date": "2026-01-01", "nav": 1_000_000.0},
                {"date": "2026-12-31", "nav": 1_120_000.0},
            ],
            "benchmark_return": 0.06,
            "fee_drag": -0.001,
        },
        headers=headers,
    )
    assert r_attr.status_code == 200, r_attr.text
    assert r_attr.json()["layered_attribution"]["reconciled"] is True

    # 3. Pillar 8 Personal Handbook, Memory Vault, Blind Exam & Workflow Templates
    r_rule = client.post(
        f"{PERSONAL}/handbook/rules",
        json={
            "layer": "hard_red_line",
            "title": "单一标的穿透仓位硬上限 20%",
            "applicability_tags": ["pre_decision"],
            "condition": {"field": "single_weight", "op": "gt", "threshold": 0.20},
        },
        headers=headers,
    )
    assert r_rule.status_code == 201, r_rule.text
    assert r_rule.headers.get("cache-control") == "private, no-store"

    r_eval = client.post(
        f"{PERSONAL}/handbook/evaluate",
        json={"stage": "pre_decision", "context": {"single_weight": 0.25}},
        headers=headers,
    )
    assert r_eval.status_code == 200, r_eval.text
    assert r_eval.json()["evaluation"]["blocked"] is True

    r_mem = client.post(
        f"{PERSONAL}/memory",
        json={
            "origin_type": "ai_inference",
            "title": "电网周期资本开支敏感度",
            "content": "偏好在手订单覆盖未来 12 个月营收的龙头标的",
        },
        headers=headers,
    )
    assert r_mem.status_code == 201, r_mem.text
    mem_id = r_mem.json()["item"]["memory_id"]
    assert (
        client.post(
            f"{PERSONAL}/memory/{mem_id}/confirm", json={"note": "确认"}, headers=headers
        ).status_code
        == 200
    )

    r_q = client.post(
        f"{PERSONAL}/exams/questions",
        json={
            "pool": "independent_unseen",
            "source_cluster_id": "cluster_batch_b_1",
            "title": "核对补充合同净增量",
            "prompt": "计算主合同 300 与补充合同 360 的净确认金额",
            "expected_fields": [{"name": "net_total", "expected": 360.0, "tolerance": 0.5}],
            "is_critical": True,
        },
        headers=headers,
    )
    assert r_q.status_code == 201, r_q.text
    qid = r_q.json()["question"]["question_id"]

    r_be = client.post(
        f"{PERSONAL}/exams/blind-eval",
        json={
            "baseline_version": "prompt-v1",
            "candidate_version": "prompt-v2",
            "pool": "independent_unseen",
            "submissions": [
                {
                    "question_id": qid,
                    "baseline_answer": {"net_total": 360.0},
                    "candidate_answer": {"net_total": 360.0},
                }
            ],
        },
        headers=headers,
    )
    assert r_be.status_code == 201, r_be.text
    assert r_be.json()["run"]["promotion_blocked"] is False

    r_tpl = client.post(
        f"{PERSONAL}/templates",
        json={
            "name": "电网行业深度复盘模板",
            "natural_language_spec": "必须核平资产负债表\n1. 提取 {symbol} 订单与三表预测",
        },
        headers=headers,
    )
    assert r_tpl.status_code == 201, r_tpl.text
    tpl_id = r_tpl.json()["template"]["template_id"]
    r_dry = client.post(
        f"{PERSONAL}/templates/{tpl_id}/dry-run",
        json={"sample_inputs": {"symbol": "600406.SH"}},
        headers=headers,
    )
    assert r_dry.status_code == 200, r_dry.text
    assert r_dry.json()["dry_run"]["passed"] is True
    assert r_dry.json()["dry_run"]["live_side_effects_executed"] is False

    # 4. 600-Question Matrix Live Self-Audit: all 8 pillars present & reflect Alice's seeded SQLite rows
    r_audit = client.get(f"{MATRIX}/audit")
    assert r_audit.status_code == 200, r_audit.text
    assert r_audit.headers.get("cache-control") == "private, no-store"
    audit = r_audit.json()
    assert audit["total_questions"] == 600
    assert audit["pillars_total"] == 8
    assert audit["pillars_implemented"] == 8
    assert audit["pillars_missing"] == 0
    assert audit["status_counts"]["missing_module"] == 0
    assert (
        audit["status_counts"]["implemented_verified"] + audit["status_counts"]["boundary_guarded"]
        == 600
    )
    assert audit["owner_total_records"] > 0

    pillar_by_id = {p["pillar_id"]: p for p in audit["pillar_breakdown"]}
    assert pillar_by_id["pillar_6_deep_research"]["owner_record_count"] >= 4
    assert pillar_by_id["pillar_7_portfolio_decision"]["owner_record_count"] >= 3
    assert pillar_by_id["pillar_8_personal_exam"]["owner_record_count"] >= 4

    r_qs = client.get(
        f"{MATRIX}/questions", params={"pillar": "pillar_6_deep_research", "limit": 20}
    )
    assert r_qs.status_code == 200, r_qs.text
    qs_body = r_qs.json()
    assert qs_body["total_questions"] == 600
    assert qs_body["filtered_total"] > 0
    assert len(qs_body["items"]) <= 20
    assert all(item["pillar_id"] == "pillar_6_deep_research" for item in qs_body["items"])


def test_batch_b_strict_tenant_isolation(tmp_path: Path, monkeypatch) -> None:
    _app, client = _build_mounted_client(tmp_path, monkeypatch, principal_id="alice")
    alice_h = {"X-Test-User": "alice", "X-Research-User-Action": "?1"}
    bob_h = {"X-Test-User": "bob", "X-Research-User-Action": "?1"}

    # Seed private records for Alice across Pillars 6, 7, 8
    assert (
        client.post(
            f"{DEEP}/macro/analyze",
            json={
                "region": "CN",
                "indicators": [
                    {
                        "indicator_code": "pmi",
                        "value": 51.0,
                        "prior_value": 50.0,
                        "effective_at": "2026-11-30",
                        "published_at": "2026-12-01",
                    }
                ],
            },
            headers=alice_h,
        ).status_code
        == 200
    )
    acct_id = client.post(
        f"{PORTFOLIO}/accounts",
        json={"name": "Alice 私有模拟账户", "initial_cash": 200_000.0},
        headers=alice_h,
    ).json()["account"]["account_id"]
    mem_id = client.post(
        f"{PERSONAL}/memory",
        json={"origin_type": "user_verbatim", "title": "Alice 私有偏好", "content": "严控回撤"},
        headers=alice_h,
    ).json()["item"]["memory_id"]

    # Bob sees ZERO of Alice's data across all 4 Batch B routers (including Matrix owner record counts!)
    assert client.get(f"{DEEP}/overview", headers=bob_h).json()["macro"]["analysis_count"] == 0
    assert client.get(f"{PORTFOLIO}/accounts/{acct_id}/snapshot", headers=bob_h).status_code == 404
    assert (
        client.post(
            f"{PERSONAL}/memory/{mem_id}/revoke",
            json={"reason": "cross_tenant_attempt"},
            headers=bob_h,
        ).status_code
        == 404
    )

    alice_audit = client.get(f"{MATRIX}/audit", headers=alice_h).json()
    bob_audit = client.get(f"{MATRIX}/audit", headers=bob_h).json()
    assert alice_audit["owner_total_records"] >= 3
    assert bob_audit["owner_total_records"] == 0
