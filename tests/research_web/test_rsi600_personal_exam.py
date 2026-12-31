"""Comprehensive unit & HTTP integration tests for Pillar 8 (RSI-600 Track B3):
Personal Investment Handbook, Revocable Memory Vault, Independent AI Blind Exam Center,
and Personal Research Workflow Template Studio.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_personal_exam import (
    ExamCenterError,
    HandbookError,
    MemoryVaultError,
    active_memories,
    branch_workflow_template,
    confirm_memory,
    create_exam_question,
    create_handbook_rule,
    create_memory_item,
    create_workflow_template,
    diff_workflow_templates,
    dry_run_template,
    evaluate_against_handbook,
    get_rule_versions,
    grade_objective_exam,
    list_handbook_audit,
    mark_question_exposed,
    register_handbook_exception,
    register_memory_derivation,
    revoke_memory,
    rollback_memory_version,
    router,
    run_blind_paired_eval,
    update_handbook_rule,
    update_memory_item,
)
from app.research_web.store import Store, StoreError

BASE = "/api/research/rsi-personal"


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
    app.include_router(router)
    app.state.research = SimpleNamespace(store=store)
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return TestClient(app)


# ── Pillar 8.1: Personal Investment Handbook (Q137-Q144, Q257-Q264) ──────────


def test_handbook_layers_hard_red_line_blocks_and_never_relaxes(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")

    hard_rule = create_handbook_rule(
        store,
        owner="alice",
        layer="hard_red_line",
        title="资产负债率超过 60% 严禁建仓",
        applicability_tags=["pre_decision", "valuation"],
        condition={"field": "leverage_ratio", "op": "gt", "threshold": 0.60},
        action_guidance="立即终止建仓流程",
    )
    assert hard_rule["version"] == 1
    assert hard_rule["waivable"] is False

    # Updating bumps version and records immutable history
    updated = update_handbook_rule(
        store,
        owner="alice",
        rule_id=hard_rule["rule_id"],
        title="资产负债率超过 60% 严禁建仓（含永续债）",
        change_note="clarify perpetual debt",
    )
    assert updated["version"] == 2
    versions = get_rule_versions(store, owner="alice", rule_id=hard_rule["rule_id"])
    assert len(versions) == 2
    assert versions[0]["version"] == 1
    assert versions[1]["version"] == 2

    # Hard red line can NEVER receive an exception
    future_iso = (datetime.now(UTC) + timedelta(days=3)).isoformat()
    with pytest.raises(HandbookError) as exc_info:
        register_handbook_exception(
            store,
            owner="alice",
            rule_id=hard_rule["rule_id"],
            target_scope="600519.SH",
            reason="临时放宽一次",
            expires_at=future_iso,
        )
    assert exc_info.value.code == "hard_red_line_non_waivable"

    # Evaluation blocks and logs usage audit
    eval_res = evaluate_against_handbook(
        store,
        owner="alice",
        stage="pre_decision",
        context={"symbol": "600519.SH", "leverage_ratio": 0.72},
    )
    assert eval_res["blocked"] is True
    assert eval_res["decision"] == "blocked"
    assert len(eval_res["hard_blocks"]) == 1
    assert eval_res["hard_blocks"][0]["rule_id"] == hard_rule["rule_id"]

    audits = list_handbook_audit(store, owner="alice")
    assert len(audits) == 1
    assert audits[0]["blocked"] is True
    assert hard_rule["rule_id"] in audits[0]["violated_rule_ids"]


def test_handbook_non_hard_scoped_expiring_exception(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    soft_rule = create_handbook_rule(
        store,
        owner="alice",
        layer="pre_check_rule",
        title="PE 超过 35 需二次复核",
        applicability_tags=["valuation"],
        condition={"field": "pe_ttm", "op": "gt", "threshold": 35.0},
    )
    assert soft_rule["waivable"] is True

    # Before exception -> warning
    res1 = evaluate_against_handbook(
        store,
        owner="alice",
        stage="valuation",
        context={"symbol": "300750.SZ", "pe_ttm": 42.0},
    )
    assert res1["blocked"] is False
    assert res1["decision"] == "warning"
    assert len(res1["warnings"]) == 1

    # Register scoped exception for 300750.SZ
    future_iso = (datetime.now(UTC) + timedelta(days=5)).isoformat()
    exc_obj = register_handbook_exception(
        store,
        owner="alice",
        rule_id=soft_rule["rule_id"],
        target_scope="300750.SZ",
        reason="高成长周期切换特批复核窗口",
        expires_at=future_iso,
    )
    assert exc_obj["active"] is True

    # Matching scope -> waived, decision pass
    res2 = evaluate_against_handbook(
        store,
        owner="alice",
        stage="valuation",
        context={"symbol": "300750.SZ", "pe_ttm": 42.0},
    )
    assert res2["decision"] == "pass"
    assert len(res2["waived_rules"]) == 1
    assert res2["waived_rules"][0]["exception_id"] == exc_obj["exception_id"]

    # Different scope -> still warns (strict scoping)
    res3 = evaluate_against_handbook(
        store,
        owner="alice",
        stage="valuation",
        context={"symbol": "000858.SZ", "pe_ttm": 42.0},
    )
    assert res3["decision"] == "warning"
    assert len(res3["warnings"]) == 1


# ── Pillar 8.2: Confirmed & Revocable Personal Memory Vault (Q45/Q144/Q589) ──


def test_memory_vault_unconfirmed_ai_inference_isolation_and_revocation_propagation(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")

    # Q45: ai_inference NEVER auto-confirms even if user_confirmed=True is passed
    ai_mem = create_memory_item(
        store,
        owner="alice",
        origin_type="ai_inference",
        title="推测用户偏好高股息银行股",
        content="AI 从历史会话推断用户偏好银行股",
        user_confirmed=True,
    )
    assert ai_mem["confirmation_status"] == "pending_user_confirm"
    assert ai_mem["active_for_injection"] is False
    assert active_memories(store, owner="alice") == []

    # Cannot derive downstream summary from unconfirmed AI inference
    with pytest.raises(MemoryVaultError) as unconf_exc:
        register_memory_derivation(
            store,
            owner="alice",
            memory_id=ai_mem["memory_id"],
            artifact_type="summary",
            artifact_id="sum_001",
            artifact_title="周度偏好摘要",
        )
    assert unconf_exc.value.code == "memory_unconfirmed_citation_blocked"

    # Explicit user confirmation activates the memory
    confirmed = confirm_memory(store, owner="alice", memory_id=ai_mem["memory_id"], note="ok")
    assert confirmed["confirmation_status"] == "confirmed"
    assert confirmed["active_for_injection"] is True
    assert len(active_memories(store, owner="alice")) == 1

    # Update once so version history exists (v1 -> v2 -> v3)
    edited = update_memory_item(
        store,
        owner="alice",
        memory_id=ai_mem["memory_id"],
        content="用户明确偏好自由现金流充沛的红利资产",
        change_note="refine wording",
    )
    assert edited["version"] == 3

    # Register downstream derivations (summary + report + rule)
    d1 = register_memory_derivation(
        store,
        owner="alice",
        memory_id=ai_mem["memory_id"],
        artifact_type="summary",
        artifact_id="sum_001",
        artifact_title="个人投资画像摘要",
    )
    d2 = register_memory_derivation(
        store,
        owner="alice",
        memory_id=ai_mem["memory_id"],
        artifact_type="report",
        artifact_id="rpt_2026q4",
        artifact_title="2026Q4 配置建议草稿",
    )
    assert d1["status"] == "active"
    assert d2["status"] == "active"

    # Q589: Revoking propagates to ALL downstream derivations
    revoked = revoke_memory(
        store,
        owner="alice",
        memory_id=ai_mem["memory_id"],
        reason="该偏好假设已过时，严禁继续引用",
    )
    assert revoked["confirmation_status"] == "revoked"
    assert revoked["permanently_revoked"] is True
    assert revoked["propagated_count"] == 2
    assert revoked["active_derivation_count"] == 0
    assert revoked["revocation_required_count"] == 2
    statuses = {d["artifact_id"]: d["status"] for d in revoked["propagated_derivations"]}
    assert statuses["sum_001"] == "invalidated"
    assert statuses["rpt_2026q4"] == "revocation_required"

    # Active memories no longer contains the revoked item
    assert active_memories(store, owner="alice") == []

    # Re-citation is blocked
    with pytest.raises(MemoryVaultError) as cite_exc:
        register_memory_derivation(
            store,
            owner="alice",
            memory_id=ai_mem["memory_id"],
            artifact_type="rule",
            artifact_id="rule_99",
        )
    assert cite_exc.value.code == "memory_citation_blocked"

    # Re-confirmation is blocked
    with pytest.raises(MemoryVaultError) as reconfirm_exc:
        confirm_memory(store, owner="alice", memory_id=ai_mem["memory_id"])
    assert reconfirm_exc.value.code == "memory_revoked_immutable"

    # Q144: Version rollback NEVER resurrects revoked memory!
    with pytest.raises(MemoryVaultError) as rb_exc:
        rollback_memory_version(
            store,
            owner="alice",
            memory_id=ai_mem["memory_id"],
            target_version=2,
        )
    assert rb_exc.value.code == "revoked_memory_cannot_resurrect"
    assert active_memories(store, owner="alice") == []


# ── Pillar 8.3: Independent AI Blind Exam Center (Q31, Q237-Q248, Q317-Q328) ─


def test_exam_objective_grading_localizes_exact_first_error_field() -> None:
    question = {
        "question_id": "exq_demo",
        "source_cluster_id": "cluster_fin_01",
        "is_critical": True,
        "expected_fields": [
            {"name": "revenue", "expected": 1000.0, "tolerance": 1.0, "tolerance_mode": "abs"},
            {
                "name": "gross_margin",
                "expected": 0.42,
                "tolerance": 0.01,
                "tolerance_mode": "rel",
                "critical": True,
            },
            {"name": "net_profit", "expected": 210.0, "tolerance": 2.0, "tolerance_mode": "abs"},
        ],
    }

    # Exact within tolerance -> pass
    ok = grade_objective_exam(
        question,
        {"revenue": 1000.5, "gross_margin": 0.422, "net_profit": 209.0},
    )
    assert ok["passed"] is True
    assert ok["first_error_field"] is None
    assert ok["critical_error"] is False

    # Diverges at 2nd field AND 3rd field -> localizes exact FIRST diverging field
    bad = grade_objective_exam(
        question,
        {"revenue": 1000.0, "gross_margin": 0.35, "net_profit": 100.0},
    )
    assert bad["passed"] is False
    assert bad["first_error_field"] == "gross_margin"
    assert bad["first_error_detail"]["reason"] == "tolerance_exceeded"
    assert bad["critical_error"] is True

    # Bool rejected as numeric
    bad_bool = grade_objective_exam(
        question,
        {"revenue": True, "gross_margin": 0.42, "net_profit": 210.0},
    )
    assert bad_bool["passed"] is False
    assert bad_bool["first_error_field"] == "revenue"
    assert bad_bool["first_error_detail"]["reason"] == "type_mismatch"


def test_exam_blind_paired_eval_excludes_exposed_and_blocks_critical_regression(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")

    q1 = create_exam_question(
        store,
        owner="alice",
        pool="independent_unseen",
        source_cluster_id="cluster_A",
        title="关键现金流复算",
        prompt="计算自由现金流",
        expected_fields=[{"name": "fcf", "expected": 500.0, "tolerance": 5.0, "critical": True}],
        is_critical=True,
    )
    q2 = create_exam_question(
        store,
        owner="alice",
        pool="independent_unseen",
        source_cluster_id="cluster_B",
        title="常规毛利率复算",
        prompt="计算毛利率",
        expected_fields=[{"name": "gm", "expected": 0.30, "tolerance": 0.01}],
        is_critical=False,
    )
    q3_exposed = create_exam_question(
        store,
        owner="alice",
        pool="independent_unseen",
        source_cluster_id="cluster_C",
        title="已泄露调优题",
        prompt="曾用于 prompt 调优的题目",
        expected_fields=[{"name": "roe", "expected": 0.18, "tolerance": 0.01}],
        is_critical=False,
    )
    # Q245: Mark q3 exposed to tuning -> automatically retired from independent_unseen
    marked = mark_question_exposed(
        store, owner="alice", question_id=q3_exposed["question_id"], reason="prompt_tuning_round_2"
    )
    assert marked["exposed_to_tuning"] is True
    assert marked["eligible_for_unseen"] is False

    # Case 1: Candidate improves q2, keeps q1 passing, and q3 (exposed) must be excluded!
    pass_run = run_blind_paired_eval(
        store,
        owner="alice",
        baseline_version="v1.0",
        candidate_version="v1.1",
        pool="independent_unseen",
        submissions=[
            {
                "question_id": q1["question_id"],
                "baseline_answer": {"fcf": 500.0},
                "candidate_answer": {"fcf": 501.0},
                "baseline_cost_usd": 0.02,
                "candidate_cost_usd": 0.018,
            },
            {
                "question_id": q2["question_id"],
                "baseline_answer": {"gm": 0.10},
                "candidate_answer": {"gm": 0.30},
                "baseline_cost_usd": 0.02,
                "candidate_cost_usd": 0.018,
            },
            {
                "question_id": q3_exposed["question_id"],
                "baseline_answer": {"roe": 0.18},
                "candidate_answer": {"roe": 0.99},  # would fail if not excluded!
                "baseline_cost_usd": 0.02,
                "candidate_cost_usd": 0.02,
            },
        ],
        seed="fixed-seed-1",
    )
    assert pass_run["included_count"] == 2
    assert pass_run["excluded_exposed_question_ids"] == [q3_exposed["question_id"]]
    assert "blind_slot_A" in pass_run["blind_slots"]
    assert "blind_slot_B" in pass_run["blind_slots"]
    assert pass_run["metrics"]["baseline"]["accuracy"] == 0.5
    assert pass_run["metrics"]["candidate"]["accuracy"] == 1.0
    assert pass_run["promotion_blocked"] is False

    # Case 2 (Q238/Q366): Candidate regresses on critical question q1 -> MUST block promotion!
    blocked_run = run_blind_paired_eval(
        store,
        owner="alice",
        baseline_version="v1.0",
        candidate_version="v1.2-bad",
        pool="independent_unseen",
        submissions=[
            {
                "question_id": q1["question_id"],
                "baseline_answer": {"fcf": 500.0},
                "candidate_answer": {"fcf": 100.0},  # critical regression!
            },
            {
                "question_id": q2["question_id"],
                "baseline_answer": {"gm": 0.10},
                "candidate_answer": {"gm": 0.30},
            },
        ],
        seed="fixed-seed-2",
    )
    assert blocked_run["promotion_blocked"] is True
    assert "critical_regression_detected" in blocked_run["promotion_block_reasons"]
    assert len(blocked_run["critical_regressions"]) == 1
    assert blocked_run["critical_regressions"][0]["candidate_first_error_field"] == "fcf"

    # Cross-tenant question reference must fail with 404
    with pytest.raises(ExamCenterError) as cross_exc:
        run_blind_paired_eval(
            store,
            owner="bob",
            baseline_version="v1",
            candidate_version="v2",
            submissions=[
                {
                    "question_id": q1["question_id"],
                    "baseline_answer": {"fcf": 500.0},
                    "candidate_answer": {"fcf": 500.0},
                }
            ],
        )
    assert cross_exc.value.status == 404


# ── Pillar 8.4: Personal Research Workflow Templates & 3-Stage Dry-Run ───────


def test_workflow_templates_nl_parse_dry_run_branch_and_diff(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")

    # Q377: NL creation separates fixed_rules, per_run_inputs, open_ambiguities, and steps
    tpl = create_workflow_template(
        store,
        owner="alice",
        name="季报深度复盘流程",
        natural_language_spec=(
            "必须使用原始合并报表口径\n"
            "1. 提取 {symbol} 截至 {as_of} 的现金流与毛利率\n"
            "2. 推送复盘简报到外部通知通道\n"
            "是否纳入港股可比公司估值？"
        ),
    )
    assert tpl["source_mode"] == "natural_language"
    assert len(tpl["fixed_rules"]) == 1
    assert {inp["name"] for inp in tpl["per_run_inputs"]} == {"symbol", "as_of"}
    assert len(tpl["open_ambiguities"]) == 1
    assert len(tpl["steps"]) == 2
    assert tpl["steps"][1]["side_effect"] is True

    # Q382: Dry-run with missing input catches missing_inputs in stage 1
    dry_missing = dry_run_template(
        store,
        owner="alice",
        template_id=tpl["template_id"],
        sample_inputs={"symbol": "600519.SH"},
    )
    assert dry_missing["passed"] is False
    assert dry_missing["live_side_effects_executed"] is False
    assert dry_missing["missing_inputs"] == ["as_of"]
    assert [s["stage"] for s in dry_missing["stages"]] == [
        "schema_dependency_check",
        "boundary_simulation",
        "snapshot_replay",
    ]
    assert dry_missing["stages"][0]["passed"] is False

    # Q382: Dry-run with complete inputs passes all 3 stages and suppresses side effects
    dry_ok = dry_run_template(
        store,
        owner="alice",
        template_id=tpl["template_id"],
        sample_inputs={"symbol": "600519.SH", "as_of": "2026-12-31"},
        snapshot_data={"financials_v1": {"revenue": 1500}},
    )
    assert dry_ok["passed"] is True
    assert dry_ok["live_side_effects_executed"] is False
    assert dry_ok["estimated_total_cost_usd"] > 0
    assert dry_ok["stages"][1]["suppressed_side_effects"] == ["step_2"]
    assert dry_ok["stages"][2]["replayed_steps"] == 2

    # Cycle detection in schema_dependency_check
    cyclic_tpl = create_workflow_template(
        store,
        owner="alice",
        name="含循环依赖模板",
        steps=[
            {"step_id": "a", "title": "Step A", "depends_on": ["b"]},
            {"step_id": "b", "title": "Step B", "depends_on": ["a"]},
        ],
    )
    dry_cycle = dry_run_template(store, owner="alice", template_id=cyclic_tpl["template_id"])
    assert dry_cycle["passed"] is False
    assert any("循环依赖" in err for err in dry_cycle["dependency_errors"])

    # Q383: Branching and selective diff
    branch = branch_workflow_template(
        store,
        owner="alice",
        parent_template_id=tpl["template_id"],
        branch_name="hk-comps",
        fixed_rules=[*tpl["fixed_rules"], "严禁使用未经复权的历史价格"],
        open_ambiguities=[],
        change_note="resolve HK comps ambiguity",
    )
    assert branch["parent_template_id"] == tpl["template_id"]
    diff_res = diff_workflow_templates(
        store,
        owner="alice",
        base_template_id=tpl["template_id"],
        target_template_id=branch["template_id"],
        sections=["fixed_rules", "open_ambiguities"],
    )
    assert diff_res["has_changes"] is True
    assert len(diff_res["diff"]["fixed_rules"]["added"]) == 1
    assert len(diff_res["diff"]["open_ambiguities"]["removed"]) == 1
    assert "steps" not in diff_res["diff"]


# ── End-to-End HTTP API, Auth, Cache-Control & Tenant Isolation ──────────────


def test_http_routes_auth_cache_headers_and_tenant_isolation(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    for method, path, payload in [
        ("GET", f"{BASE}/overview", None),
        ("GET", f"{BASE}/handbook", None),
        (
            "POST",
            f"{BASE}/handbook/rules",
            {"layer": "hard_red_line", "title": "红线"},
        ),
        ("POST", f"{BASE}/handbook/evaluate", {"stage": "pre_decision", "context": {}}),
        ("GET", f"{BASE}/memory", None),
        (
            "POST",
            f"{BASE}/memory",
            {"origin_type": "ai_inference", "title": "t", "content": "c"},
        ),
        ("GET", f"{BASE}/exams", None),
        ("GET", f"{BASE}/templates", None),
    ]:
        resp = anon.request(method, path, json=payload)
        assert resp.status_code == 403, f"{method} {path} returned {resp.status_code}"
        assert resp.json()["code"] == "personal_exam_identity_required"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # Handbook HTTP flow
    r_rule = alice.post(
        f"{BASE}/handbook/rules",
        json={
            "layer": "hard_red_line",
            "title": "单股仓位不得超过 25%",
            "applicability_tags": ["pre_decision"],
            "condition": {"field": "position_pct", "op": "gt", "threshold": 0.25},
        },
    )
    assert r_rule.status_code == 201, r_rule.text
    assert r_rule.headers.get("cache-control") == "private, no-store"
    rule_id = r_rule.json()["rule"]["rule_id"]

    # Hard red line exception rejected via HTTP 409
    r_bad_exc = alice.post(
        f"{BASE}/handbook/exceptions",
        json={
            "rule_id": rule_id,
            "target_scope": "600519.SH",
            "reason": "test",
            "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    )
    assert r_bad_exc.status_code == 409

    r_eval = alice.post(
        f"{BASE}/handbook/evaluate",
        json={"stage": "pre_decision", "context": {"position_pct": 0.35}},
    )
    assert r_eval.status_code == 200
    assert r_eval.json()["evaluation"]["blocked"] is True

    # Memory HTTP flow: create -> confirm -> derivation -> revoke -> rollback rejected
    r_mem = alice.post(
        f"{BASE}/memory",
        json={
            "origin_type": "ai_inference",
            "title": "偏好低估值红利",
            "content": "偏好股息率 > 4% 的龙头",
        },
    )
    assert r_mem.status_code == 201
    mem_id = r_mem.json()["item"]["memory_id"]
    assert r_mem.json()["item"]["confirmation_status"] == "pending_user_confirm"

    assert alice.get(f"{BASE}/memory", params={"active_only": "true"}).json()["items"] == []

    r_conf = alice.post(f"{BASE}/memory/{mem_id}/confirm", json={"note": "ok"})
    assert r_conf.status_code == 200
    assert r_conf.json()["item"]["confirmation_status"] == "confirmed"

    r_der = alice.post(
        f"{BASE}/memory/{mem_id}/derivations",
        json={"artifact_type": "summary", "artifact_id": "sum_http_1", "artifact_title": "摘要"},
    )
    assert r_der.status_code == 201

    r_rev = alice.post(f"{BASE}/memory/{mem_id}/revoke", json={"reason": "不再适用"})
    assert r_rev.status_code == 200
    assert r_rev.json()["item"]["propagated_count"] == 1

    r_rb = alice.post(f"{BASE}/memory/{mem_id}/rollback", json={"target_version": 2})
    assert r_rb.status_code == 409

    # Exams HTTP flow
    r_q = alice.post(
        f"{BASE}/exams/questions",
        json={
            "pool": "independent_unseen",
            "source_cluster_id": "cluster_http_1",
            "title": "营收复算",
            "prompt": "复算 2026Q3 营收",
            "expected_fields": [{"name": "rev", "expected": 100.0, "tolerance": 1.0}],
            "is_critical": True,
        },
    )
    assert r_q.status_code == 201
    qid = r_q.json()["question"]["question_id"]

    r_be = alice.post(
        f"{BASE}/exams/blind-eval",
        json={
            "baseline_version": "v1",
            "candidate_version": "v2",
            "pool": "independent_unseen",
            "submissions": [
                {
                    "question_id": qid,
                    "baseline_answer": {"rev": 100.0},
                    "candidate_answer": {"rev": 100.5},
                }
            ],
        },
    )
    assert r_be.status_code == 201
    assert r_be.json()["run"]["promotion_blocked"] is False

    r_exp = alice.post(
        f"{BASE}/exams/questions/{qid}/mark-exposed",
        json={"reason": "leaked_in_demo"},
    )
    assert r_exp.status_code == 200
    assert r_exp.json()["question"]["exposed_to_tuning"] is True

    # Templates HTTP flow
    r_tpl = alice.post(
        f"{BASE}/templates",
        json={
            "name": "财报快评模板",
            "natural_language_spec": "必须核验现金流\n1. 读取 {symbol} 季报",
        },
    )
    assert r_tpl.status_code == 201
    tpl_id = r_tpl.json()["template"]["template_id"]

    r_dr = alice.post(
        f"{BASE}/templates/{tpl_id}/dry-run",
        json={"sample_inputs": {"symbol": "600519.SH"}},
    )
    assert r_dr.status_code == 200
    assert r_dr.json()["dry_run"]["passed"] is True
    assert r_dr.json()["dry_run"]["live_side_effects_executed"] is False

    r_br = alice.post(
        f"{BASE}/templates/{tpl_id}/branch",
        json={"branch_name": "v2-exp", "fixed_rules": ["必须核验现金流", "增加同业对比"]},
    )
    assert r_br.status_code == 201
    br_id = r_br.json()["template"]["template_id"]

    r_diff = alice.get(
        f"{BASE}/templates/diff",
        params={"base_id": tpl_id, "target_id": br_id, "sections": "fixed_rules"},
    )
    assert r_diff.status_code == 200
    assert r_diff.json()["diff"]["has_changes"] is True

    # Overview reflects Alice's counts, while Bob sees completely isolated empty state
    alice_ov = alice.get(f"{BASE}/overview").json()
    assert alice_ov["kpis"]["hard_red_line_count"] == 1
    assert alice_ov["kpis"]["workflow_template_count"] == 2
    assert alice_ov["exams"]["exposed_retired_count"] == 1

    bob_ov = bob.get(f"{BASE}/overview").json()
    assert bob_ov["kpis"] == {
        "hard_red_line_count": 0,
        "confirmed_memory_count": 0,
        "independent_unseen_unexposed": 0,
        "workflow_template_count": 0,
    }
    assert bob.post(f"{BASE}/memory/{mem_id}/revoke", json={"reason": "cross"}).status_code == 404
    assert bob.post(f"{BASE}/exams/questions/{qid}/mark-exposed", json={}).status_code == 404
    assert bob.post(f"{BASE}/templates/{tpl_id}/dry-run", json={}).status_code == 404
