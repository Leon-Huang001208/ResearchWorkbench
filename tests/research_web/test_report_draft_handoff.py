"""Tests for R29 Q6=C: Report-side idempotent draft intake, retry lookup, and authorization."""

from __future__ import annotations

import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.research_web.main import create_app
from app.research_web.report_workflows import draft_handoff
from app.research_web.service import ResearchService
from app.research_web.store import Store


class _NativeStub:
    async def rpc(self, method, _payload):
        if method == "host.describe":
            return {"version": "fixture", "provider": "fixture", "cwd": None}
        if method == "credentials.describe":
            return {"credentials": {}}
        return {"items": [], "entries": [], "skills": [], "accepted": True}

    async def history(self, _sid):
        return []

    async def close(self):
        return None

    async def frames(self, _channel):
        yield {"type": "connected", "channel": _channel}
        await asyncio.Event().wait()


@pytest.fixture(autouse=True)
def _isolated_keyring(monkeypatch):
    import keyring

    values: dict[tuple[str, str], str] = {}
    monkeypatch.setitem(sys.modules, "xlwings", None)
    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
    monkeypatch.delenv("RWB_TENANT_USER", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.setattr(keyring, "get_password", lambda s, a: values.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: values.__setitem__((s, a), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, a: values.pop((s, a), None))


def _make_app(state_dir: Path, *, principal_box: dict | None = None, source_checker=None):
    service = ResearchService(_NativeStub(), Store(state_dir))
    app = create_app(service)
    if principal_box is not None:
        app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id=principal_box["id"],
            principal_groups=tuple(principal_box.get("groups") or ()),
            is_admin=principal_box.get("is_admin") is True,
            is_primary=principal_box.get("is_primary") is True,
            auth_source="app_resolver",
        )
    elif not os.getenv("RWB_TENANT_USER"):
        app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id="owner_default", is_admin=True, is_primary=True, auth_source="app_resolver"
        )
    app.state.report_source_access_checker = source_checker or (
        lambda **kw: kw["source_kind"] == "strategy_run"
        and kw["source_run_id"]
        in {"strat_run_2026w50", "other_run_999", "nonexistent_strategy_run"}
    )
    return app, service


def _sample_payload(**overrides) -> dict:
    base = {
        "source_kind": "strategy_run",
        "source_run_id": "strat_run_2026w50",
        "source_version": "v3",
        "source_snapshot_ref": "snap_sha_abc123",
        "source_title": "宽基 ETF 轮动策略实验",
        "request_id": "req-handoff-001",
        "title": "宽基 ETF 策略配置周报草稿",
        "period": "2026-W50",
        "summary": "本周宽基动量占优，建议保持沪深300与中证500均衡配置。",
        "universe_version": "pool_core_v4",
        "claim_versions": ["claim_001@v2", "claim_002@v1"],
        "data_as_of": "2026-12-18",
        "sections": [
            {
                "id": "sec_perf",
                "heading": "一、策略回测核心指标",
                "markdown": "样本外年化收益 14.2%，最大回撤 -6.8%，夏普比率 1.52。",
                "citations": [
                    {
                        "source_kind": "strategy_run",
                        "source_id": "strat_run_2026w50",
                        "source_version": "v3",
                        "metric_key": "oos_annual_return",
                        "captured_value": "14.2%",
                        "captured_unit": "%",
                    }
                ],
            },
            {
                "id": "sec_alloc",
                "heading": "二、下周仓位与风险提示",
                "markdown": "权益预算维持 65%，重点关注成交额与北向资金变化。",
            },
        ],
    }
    base.update(overrides)
    return base


def test_preview_does_not_persist_or_enter_formal_report_list(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app) as client:
        res = client.post("/api/research/report-runs/handoffs/preview", json=_sample_payload())
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["persisted"] is False
        assert data["in_formal_report_list"] is False
        assert data["approved"] is False
        assert data["sent"] is False
        assert data["auto_delivery_triggered"] is False
        assert data["preview_id"].startswith("prev_")
        assert data["provenance"]["source_run_id"] == "strat_run_2026w50"
        assert len(data["sections"]) == 2

        # Formal report list and workflows must remain completely untouched
        assert client.get("/api/research/report-runs/editor/periods").json()["items"] == []
        assert client.get("/api/research/report-workflows").json()["items"] == []


def test_formal_draft_intake_persists_real_docx_and_never_approves_or_sends(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app) as client:
        # Missing explicit user action header is rejected fail-closed
        denied = client.post("/api/research/report-runs/handoffs/drafts", json=_sample_payload())
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "explicit_user_action_required"

        # Explicit user action persists real draft
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(),
            headers={"X-Research-User-Action": "?1"},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["created"] is True
        assert body["idempotent_replay"] is False
        assert body["persisted"] is True
        assert body["in_formal_report_list"] is True
        assert body["status"] == "editing"
        assert body["finalization_status"] == "pending"
        assert body["delivery_status"] == "pending"
        assert body["approved"] is False
        assert body["sent"] is False
        assert body["auto_delivery_triggered"] is False
        assert body["citations_count"] == 1
        draft_id = body["draft_id"]
        assert body["editor_url"] == f"#/reports?run={draft_id}&workflow={body['workflow_id']}"

        # Formal report list contains the created draft
        periods = client.get("/api/research/report-runs/editor/periods").json()["items"]
        assert [p["id"] for p in periods] == [draft_id]

        # Real .docx artifact is editable in Document Studio
        doc_res = client.get(f"/api/research/report-runs/{draft_id}/editor/report.docx")
        assert doc_res.status_code == 200, doc_res.text
        texts = [item["value"] for item in doc_res.json()["items"] if item["kind"] == "text"]
        assert any("样本外年化收益 14.2%" in t for t in texts)

        # Bidirectional traceability from report back to source
        trace_res = client.get(f"/api/research/report-runs/{draft_id}/handoff")
        assert trace_res.status_code == 200, trace_res.text
        trace = trace_res.json()
        assert trace["approved"] is False
        assert trace["sent"] is False
        assert trace["source_handoff"]["source_run_id"] == "strat_run_2026w50"
        assert trace["source_handoff"]["source_route"] == "#/strategy?run=strat_run_2026w50"
        assert trace["source_handoff"]["universe_version"] == "pool_core_v4"
        assert trace["source_handoff"]["claim_versions"] == ["claim_001@v2", "claim_002@v1"]


def test_idempotent_retry_survives_user_edit_and_service_restart(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    payload = _sample_payload(request_id="req-lost-response-42")
    headers = {"X-Research-User-Action": "?1"}

    app1, _ = _make_app(state_dir)
    with TestClient(app1) as client1:
        first = client1.post(
            "/api/research/report-runs/handoffs/drafts", json=payload, headers=headers
        )
        assert first.status_code == 201, first.text
        draft_id = first.json()["draft_id"]

        # Simulate researcher manually editing the saved draft afterwards
        doc_resp = client1.get(f"/api/research/report-runs/{draft_id}/editor/report.docx").json()
        target_item = next(
            it for it in doc_resp["items"] if it["kind"] == "text" and "14.2%" in it["value"]
        )
        patch_res = client1.patch(
            f"/api/research/report-runs/{draft_id}/editor/report.docx",
            json={
                "revision": doc_resp["revision"],
                "edits": [{"id": target_item["id"], "value": "研究员补充手写批注与最新观点。"}],
            },
        )
        assert patch_res.status_code == 200, patch_res.text

    # Restart completely fresh app instance against same persisted state directory
    app2, _ = _make_app(state_dir)
    with TestClient(app2) as client2:
        # Retrying original lost-response request MUST still match original fingerprint & return SAME draft
        retry = client2.post(
            "/api/research/report-runs/handoffs/drafts", json=payload, headers=headers
        )
        assert retry.status_code == 200, retry.text
        retry_body = retry.json()
        assert retry_body["draft_id"] == draft_id
        assert retry_body["created"] is False
        assert retry_body["idempotent_replay"] is True

        # Still only 1 formal run exists
        periods = client2.get("/api/research/report-runs/editor/periods").json()["items"]
        assert len(periods) == 1

        # Retry lookup by request_id AND by source_run_id recovers the exact draft
        by_req = client2.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-lost-response-42"},
        ).json()
        assert by_req["found"] is True
        assert [it["draft_id"] for it in by_req["items"]] == [draft_id]

        by_src = client2.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        ).json()
        assert by_src["found"] is True
        assert [it["draft_id"] for it in by_src["items"]] == [draft_id]


def test_concurrent_retries_with_same_request_id_create_single_draft(tmp_path: Path) -> None:
    app, service = _make_app(tmp_path / "state")
    with TestClient(app):
        principal = draft_handoff.PrincipalContext(
            principal_id="alice", is_admin=True, is_primary=True
        )
        req_payload = draft_handoff.DraftHandoffPayload.model_validate(
            _sample_payload(request_id="req-concurrent-burst")
        )

        def _invoke(_idx: int):
            return draft_handoff.intake_handoff_draft(
                service.report_workflows, req_payload, principal=principal
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(_invoke, range(6)))

        draft_ids = {res[0]["draft_id"] for res in results}
        assert len(draft_ids) == 1
        created_count = sum(1 for body, code in results if body["created"] and code == 201)
        replay_count = sum(1 for body, code in results if body["idempotent_replay"] and code == 200)
        assert created_count == 1
        assert replay_count == 5
        assert len(service.report_workflows.catalog.data["runs"]) == 1


def test_conflicting_payload_same_request_id_rejected_409(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        first = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-conflict-01"),
            headers=headers,
        )
        assert first.status_code == 201

        mutated = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-conflict-01", summary="被篡改的不同摘要内容"),
            headers=headers,
        )
        assert mutated.status_code == 409
        assert mutated.json()["error"]["code"] == "handoff_idempotency_conflict"

        diff_source = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-conflict-01", source_run_id="other_run_999"),
            headers=headers,
        )
        assert diff_source.status_code == 409
        assert diff_source.json()["error"]["code"] == "handoff_idempotency_conflict"

        assert len(client.get("/api/research/report-runs/editor/periods").json()["items"]) == 1


def test_save_as_new_creates_distinct_draft_preserving_original(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        first = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-base-1"),
            headers=headers,
        )
        assert first.status_code == 201
        first_body = first.json()

        second = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-save-new-2",
                save_as_new=True,
                workflow_id=first_body["workflow_id"],
            ),
            headers=headers,
        )
        assert second.status_code == 201, second.text
        second_body = second.json()
        assert second_body["draft_id"] != first_body["draft_id"]
        assert second_body["workflow_id"] == first_body["workflow_id"]
        assert second_body["period"] != first_body["period"]

        listed = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        ).json()
        assert listed["count"] == 2
        assert {it["draft_id"] for it in listed["items"]} == {
            first_body["draft_id"],
            second_body["draft_id"],
        }


def test_cross_account_isolation_and_no_title_leakage(tmp_path: Path) -> None:
    principal_box = {"id": "alice", "groups": ["alpha_team"], "is_admin": True, "is_primary": True}
    app, _ = _make_app(tmp_path / "state", principal_box=principal_box)
    headers = {"X-Research-User-Action": "?1"}
    secret_title = "机密内部策略Alpha绝密标题"

    with TestClient(app) as client:
        saved = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-alice-secret",
                title=secret_title,
                source_title=secret_title,
                source_owner_id="alice",
            ),
            headers=headers,
        )
        assert saved.status_code == 201, saved.text
        alice_draft = saved.json()

        # Switch authenticated caller to bob
        principal_box["id"] = "bob"
        principal_box["groups"] = ["other_team"]

        # Bob cannot recover Alice's draft by request_id or source_run_id
        by_req = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-alice-secret"},
        )
        assert by_req.status_code == 200
        assert by_req.json()["found"] is False
        assert secret_title not in by_req.text

        by_src = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        )
        assert by_src.status_code == 200
        assert by_src.json()["found"] is False
        assert secret_title not in by_src.text

        # Bob cannot read Alice's run handoff provenance
        trace = client.get(f"/api/research/report-runs/{alice_draft['draft_id']}/handoff")
        assert trace.status_code == 403
        assert secret_title not in trace.text

        # Bob cannot write into Alice's personal workflow
        wf_write = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-bob-hijack",
                workflow_id=alice_draft["workflow_id"],
            ),
            headers=headers,
        )
        assert wf_write.status_code == 403
        assert wf_write.json()["error"]["code"] == "handoff_workflow_denied"
        assert secret_title not in wf_write.text

        # Bob cannot spoof expected_account_id="alice"
        spoof = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-bob-spoof", expected_account_id="alice"),
            headers=headers,
        )
        assert spoof.status_code == 403
        assert spoof.json()["error"]["code"] == "handoff_account_mismatch"

        # Bob cannot preview or save from Alice's private source without explicit grant
        src_denied = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(source_owner_id="alice", source_title=secret_title),
        )
        assert src_denied.status_code == 403
        assert src_denied.json()["error"]["code"] == "handoff_source_denied"
        assert secret_title not in src_denied.text


def test_revoked_source_blocks_preview_save_replay_and_lookup(tmp_path: Path) -> None:
    principal_box = {"id": "alice", "groups": [], "is_admin": True, "is_primary": True}
    revoked_flag = {"revoked": False}

    def checker(*, principal, source_kind, source_run_id):
        if revoked_flag["revoked"]:
            return {"allowed": False, "code": "handoff_source_revoked"}
        return {"allowed": True}

    app, _ = _make_app(tmp_path / "state", principal_box=principal_box, source_checker=checker)
    headers = {"X-Research-User-Action": "?1"}
    secret_title = "授权后被撤回的敏感报告"

    with TestClient(app) as client:
        saved = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-revoke-test", title=secret_title),
            headers=headers,
        )
        assert saved.status_code == 201, saved.text
        draft_id = saved.json()["draft_id"]

        # Revoke source authorization
        revoked_flag["revoked"] = True

        # Preview denied
        prev = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(title=secret_title),
        )
        assert prev.status_code == 403
        assert secret_title not in prev.text

        # Even idempotent replay of same request_id MUST re-check current source authorization
        replay = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-revoke-test", title=secret_title),
            headers=headers,
        )
        assert replay.status_code == 403
        assert secret_title not in replay.text

        # Lookup by request_id denied without leaking title
        lookup = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-revoke-test"},
        )
        assert lookup.status_code == 403
        assert secret_title not in lookup.text

        # Direct run handoff read denied without leaking title
        trace = client.get(f"/api/research/report-runs/{draft_id}/handoff")
        assert trace.status_code == 403
        assert secret_title not in trace.text


def test_tenant_env_principal_and_header_idempotency_key(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RWB_TENANT_USER", "tenant_carol")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    app, service = _make_app(tmp_path / "state")
    headers = {
        "X-Research-User-Action": "?1",
        "Idempotency-Key": "hdr-key-carol-99",
    }
    with TestClient(app) as client:
        # Environment variables alone do not authenticate a loopback request.
        assert (
            client.post(
                _DRAFT_PATH, json=_sample_payload(request_id=""), headers=headers
            ).status_code
            == 403
        )
        identity = {"principal_id": "tenant_carol", "is_admin": True, "is_primary": True}
        app.state.report_principal_resolver = lambda req: identity
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id=""),
            headers=headers,
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["source_handoff"]["account_id"] == "tenant_carol"
        assert body["source_handoff"]["request_id"] == headers["Idempotency-Key"]

        # Workflow ACL owner was bound to tenant_carol
        pol = client.get(
            f"/api/research/report-workflows/{body['workflow_id']}/access-policy"
        ).json()["policy"]
        assert pol["owner_id"] == "tenant_carol"

        # Replay via header Idempotency-Key returns same draft
        replay = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id=""),
            headers=headers,
        )
        assert replay.status_code == 200
        assert replay.json()["draft_id"] == body["draft_id"]
        assert replay.json()["idempotent_replay"] is True

        # Non-primary ordinary tenant member MUST be blocked with 403 primary_administrator_required
        monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
        monkeypatch.setenv("RWB_TENANT_USER", "member_dave")
        identity.update(principal_id="member_dave", is_admin=False, is_primary=False)
        member_denied = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-member-bypass"),
            headers={"X-Research-User-Action": "?1"},
        )
        assert member_denied.status_code == 403
        assert member_denied.json()["error"]["code"] == "primary_administrator_required"

        # Verify request.state.user overrides tenant env when gateway sets authenticated user
        req_stub = SimpleNamespace(
            state=SimpleNamespace(
                user=SimpleNamespace(id="gw_user_1", role="admin", is_primary=True, groups=["g1"])
            ),
            app=app,
        )
        resolved = draft_handoff.resolve_request_principal(req_stub)  # type: ignore[arg-type]
        assert resolved.principal_id == "gw_user_1"
        assert resolved.is_admin is True
        assert resolved.is_primary is True
        assert resolved.principal_groups == ("g1",)
        assert (
            service.report_workflows.catalog.data["runs"][body["draft_id"]]["status"] == "editing"
        )


def test_frozen_pool_evidence_segregation_and_gaps_contract(tmp_path: Path) -> None:
    pool_checks: list[dict] = []

    def pool_checker(*, principal, snapshot):
        pool_checks.append({"principal": principal.principal_id, "pool_id": snapshot["pool_id"]})
        if snapshot["pool_id"] == "pool_revoked":
            return {"allowed": False, "code": "pool_access_revoked"}
        return {"allowed": True}

    app, _ = _make_app(tmp_path / "state")
    app.state.report_pool_snapshot_checker = pool_checker
    headers = {"X-Research-User-Action": "?1"}

    with TestClient(app) as client:
        # 1. DataHub capture_ref MUST NEVER be accepted as a Knowledge Base original
        bad_ev = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-bad-capture-as-kb",
                evidence_refs=[
                    {
                        "evidence_id": "ev_cap_1",
                        "origin_kind": "knowledge_original",
                        "source_kind": "datahub",
                        "capture_ref": "capture_ref:dh_20261222_001",
                    }
                ],
            ),
            headers=headers,
        )
        assert bad_ev.status_code == 422
        assert bad_ev.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # Also rejected if origin_kind="datahub_capture" tries to set as_knowledge_original=True
        bad_flag = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[
                    {
                        "evidence_id": "ev_cap_2",
                        "origin_kind": "datahub_capture",
                        "capture_ref": "capture_ref:dh_20261222_002",
                        "as_knowledge_original": True,
                    }
                ]
            ),
        )
        assert bad_flag.status_code == 422
        assert bad_flag.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # 2. Revoked frozen pool snapshot denied fail-closed
        denied_pool = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-revoked-pool",
                frozen_pool_snapshot={
                    "pool_id": "pool_revoked",
                    "snapshot_id": "snap_99",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": ["510300.SH", "510500.SH"],
                },
            ),
            headers=headers,
        )
        assert denied_pool.status_code == 403
        assert denied_pool.json()["error"]["code"] == "pool_access_revoked"

        # 3. Valid frozen pool + DataHub capture (kept separate) surfaces explicit missing_kb_original gap
        cap_only = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-frozen-pool-with-gap",
                frozen_pool_snapshot={
                    "pool_id": "pool_core_etf",
                    "snapshot_id": "snap_pool_20261222",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": ["510300.SH", "510500.SH"],
                    "snapshot_sha256": "a" * 64,
                    "source_contract": "watchlist_run_snapshot",
                    "execution_id": "exec_report_001",
                },
                evidence_refs=[
                    {
                        "evidence_id": "ev_dh_1",
                        "origin_kind": "datahub_capture",
                        "source_kind": "datahub",
                        "capture_ref": "capture_ref:dh_20261222_001",
                        "as_of": "2026-12-22T15:00:00+08:00",
                    }
                ],
                declared_gaps=[
                    {
                        "code": "hk_quote_delayed",
                        "detail": "港股收盘数据延迟未到齐",
                        "severity": "warning",
                    }
                ],
            ),
            headers=headers,
        )
        assert cap_only.status_code == 201, cap_only.text
        cap_body = cap_only.json()
        handoff = cap_body["source_handoff"]
        assert handoff["frozen_pool_snapshot"]["members"] == ["510300.SH", "510500.SH"]
        assert handoff["knowledge_originals"] == []
        assert len(handoff["datahub_captures"]) == 1
        assert handoff["datahub_captures"][0]["usable_as_knowledge_original"] is False
        gap_codes = {g["code"] for g in cap_body["gaps"]}
        assert "knowledge_original_missing" in gap_codes
        assert "hk_quote_delayed" in gap_codes
        assert cap_body["has_gaps"] is True

        # 4. Complete frozen pool + real Knowledge Base original -> zero structural gaps
        complete = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-frozen-pool-complete",
                frozen_pool_snapshot={
                    "pool_id": "pool_core_etf",
                    "snapshot_id": "snap_pool_20261222",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": ["510300.SH", "510500.SH"],
                    "snapshot_sha256": "a" * 64,
                },
                evidence_refs=[
                    {
                        "evidence_id": "ev_kb_01",
                        "origin_kind": "knowledge_original",
                        "source_kind": "knowledge",
                        "source_ref": "knowledge://originals/sha256/" + ("b" * 64),
                        "sha256": "b" * 64,
                        "as_of": "2026-12-22T12:00:00+08:00",
                    }
                ],
            ),
            headers=headers,
        )
        assert complete.status_code == 201, complete.text
        comp_body = complete.json()
        assert comp_body["has_gaps"] is False
        assert comp_body["gaps"] == []
        assert len(comp_body["source_handoff"]["knowledge_originals"]) == 1
        assert (
            comp_body["source_handoff"]["knowledge_originals"][0]["usable_as_knowledge_original"]
            is True
        )
        assert len(pool_checks) >= 3


def test_verify_local_source_missing_fails_closed_without_creating_draft(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app) as client:
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-missing-local",
                source_run_id="nonexistent_strategy_run",
                verify_local_source=True,
            ),
            headers={"X-Research-User-Action": "?1"},
        )
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "handoff_source_not_found"
        assert client.get("/api/research/report-runs/editor/periods").json()["items"] == []


def test_revoked_frozen_pool_blocks_lookup_and_run_handoff_read(tmp_path: Path) -> None:
    revoked = {"pool": False}

    def pool_checker(*, principal, snapshot):
        if revoked["pool"]:
            return {"allowed": False, "code": "pool_access_revoked"}
        return {"allowed": True}

    app, _ = _make_app(tmp_path / "state")
    app.state.report_pool_snapshot_checker = pool_checker
    headers = {"X-Research-User-Action": "?1"}
    secret_member = "510300.SH"

    with TestClient(app) as client:
        saved = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-pool-revoke-read",
                frozen_pool_snapshot={
                    "pool_id": "pool_alpha",
                    "snapshot_id": "snap_alpha_1",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": [secret_member, "510500.SH"],
                    "snapshot_sha256": "c" * 64,
                },
            ),
            headers=headers,
        )
        assert saved.status_code == 201, saved.text
        draft_id = saved.json()["draft_id"]

        for invalid in ("false", {"allowed": "false"}):
            app.state.report_pool_snapshot_checker = lambda value=invalid, **kw: value
            denied = client.get(f"/api/research/report-runs/{draft_id}/handoff")
            assert denied.status_code == 403
            assert secret_member not in denied.text
        app.state.report_pool_snapshot_checker = pool_checker
        revoked["pool"] = True

        # Direct request_id lookup fails closed 403 and does not leak members
        by_req = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-pool-revoke-read"},
        )
        assert by_req.status_code == 403
        assert secret_member not in by_req.text

        # Broad list lookup omits the revoked-pool draft
        by_src = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        )
        assert by_src.status_code == 200
        assert by_src.json()["items"] == []
        assert secret_member not in by_src.text

        # Direct run handoff read fails closed 403 without leaking pool members
        trace = client.get(f"/api/research/report-runs/{draft_id}/handoff")
        assert trace.status_code == 403
        assert secret_member not in trace.text


def test_datahub_capture_smuggling_vectors_and_citation_boundary_rejected(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        # Smuggling capture_ref via evidence_id
        r1 = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[
                    {
                        "evidence_id": "capture_ref:dh_999",
                        "origin_kind": "knowledge_original",
                        "source_ref": "kb://doc/1",
                    }
                ]
            ),
        )
        assert r1.status_code == 422
        assert r1.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # Smuggling via datahub_mcp / /captures/ URL
        r2 = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[
                    {
                        "evidence_id": "ev_2",
                        "origin_kind": "knowledge_original",
                        "source_kind": "datahub_mcp",
                        "source_ref": "/api/research/data/captures/abc123",
                    }
                ]
            ),
        )
        assert r2.status_code == 422
        assert r2.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # Empty knowledge_original without source_ref or sha256 rejected
        r3 = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[{"evidence_id": "ev_empty_kb", "origin_kind": "knowledge_original"}]
            ),
        )
        assert r3.status_code == 422
        assert r3.json()["error"]["code"] == "knowledge_original_locator_required"

        # Smuggling via citations
        r4 = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-cit-smuggle",
                citations=[
                    {
                        "source_kind": "knowledge_original",
                        "source_id": "capture_ref:dh_sneak",
                    }
                ],
            ),
            headers=headers,
        )
        assert r4.status_code == 422
        assert r4.json()["error"]["code"] == "datahub_capture_not_knowledge_original"


def test_primary_admin_boundary_and_mismatched_request_ids(tmp_path: Path, monkeypatch) -> None:
    app, service = _make_app(tmp_path / "state")
    app.state.primary_user_id = "primary_admin_1"

    # Real Account-like object without is_primary attribute: non-primary admin MUST be denied!
    non_primary_admin_req = SimpleNamespace(
        state=SimpleNamespace(user=SimpleNamespace(id="other_admin_2", role="admin")),
        app=app,
    )
    resolved_other = draft_handoff.resolve_request_principal(
        non_primary_admin_req  # type: ignore[arg-type]
    )
    assert resolved_other.is_admin is True
    assert resolved_other.is_primary is False
    with pytest.raises(draft_handoff.WorkflowError) as exc_info:
        draft_handoff.enforce_report_project_write_boundary(resolved_other)
    assert exc_info.value.code == "primary_administrator_required"
    assert exc_info.value.status == 403

    # Primary admin passes
    primary_admin_req = SimpleNamespace(
        state=SimpleNamespace(user=SimpleNamespace(id="primary_admin_1", role="admin")),
        app=app,
    )
    resolved_primary = draft_handoff.resolve_request_principal(
        primary_admin_req  # type: ignore[arg-type]
    )
    assert resolved_primary.is_primary is True
    draft_handoff.enforce_report_project_write_boundary(resolved_primary)

    # RWB_TENANT_MODE=1 without RWB_TENANT_USER / RWB_TENANT_PRIMARY fails closed!
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    bare_req = SimpleNamespace(
        state=SimpleNamespace(), app=SimpleNamespace(state=SimpleNamespace())
    )
    resolved_tenant_mode = draft_handoff.resolve_request_principal(bare_req)  # type: ignore[arg-type]
    assert resolved_tenant_mode.is_primary is False
    with pytest.raises(draft_handoff.WorkflowError) as tenant_exc:
        draft_handoff.enforce_report_project_write_boundary(resolved_tenant_mode)
    assert tenant_exc.value.code == "primary_administrator_required"
    assert tenant_exc.value.status == 403

    with TestClient(app) as client:
        denied = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-tenant-mode-no-user"),
            headers={"X-Research-User-Action": "?1"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] in {
            "primary_administrator_required",
            "tenant_backend_auth_denied",
        }

    # Mismatched body request_id vs Idempotency-Key header returns 422
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    with TestClient(app) as client:
        mismatch = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-body-1"),
            headers={"X-Research-User-Action": "?1", "Idempotency-Key": "req-header-2"},
        )
        assert mismatch.status_code == 422
        assert mismatch.json()["error"]["code"] == "handoff_request_id_mismatch"
        assert service.report_workflows.catalog.data["runs"] == {}


def test_rollback_atomicity_and_corrupt_ledger_fail_closed(tmp_path: Path, monkeypatch) -> None:
    app, service = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        # Inject failure on ledger save -> workflow, run, disk dir, and ACL policy must ALL roll back
        def boom(_manager, _payload):
            raise OSError("simulated disk write failure")

        monkeypatch.setattr(draft_handoff, "_save_ledger", boom)
        with pytest.raises(OSError, match="simulated disk write failure"):
            client.post(
                "/api/research/report-runs/handoffs/drafts",
                json=_sample_payload(request_id="req-rollback-check"),
                headers=headers,
            )

        mgr = service.report_workflows
        assert mgr.catalog.data["runs"] == {}
        assert mgr.catalog.data["workflows"] == {}
        acl_store = draft_handoff.collaboration_acl._load_store(mgr)
        assert acl_store["policies"] == {}
        # No orphaned workflow directory left under catalog.root (besides runs/ and index)
        workflow_dirs = [
            p.name for p in mgr.catalog.root.iterdir() if p.is_dir() and p.name != "runs"
        ]
        assert workflow_dirs == []

        # Corrupt ledger file MUST fail closed with 503 without overwriting the file
        monkeypatch.undo()
        ledger_file = draft_handoff._ledger_path(mgr)
        ledger_file.parent.mkdir(parents=True, exist_ok=True)
        ledger_file.write_text("{corrupt-json", encoding="utf-8")
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-after-corrupt"),
            headers=headers,
        )
        assert res.status_code == 503
        assert res.json()["error"]["code"] == "handoff_ledger_unavailable"
        assert ledger_file.read_text(encoding="utf-8") == "{corrupt-json"


def test_real_experiment_handoff_rechecks_frozen_source_and_actor(tmp_path, monkeypatch):
    from test_strategy_workspace_v2 import _base_r29_5_payload

    from app.research_web.strategy_experiments import AuthorizedPrincipal

    app = create_app(ResearchService(_NativeStub(), Store(tmp_path / "state")))
    principal = {}

    @app.middleware("http")
    async def verified_context(request, call_next):
        if principal:
            request.state.strategy_principal = AuthorizedPrincipal(subject=principal["actor"])
            request.state.user = SimpleNamespace(id="alice", role="admin", is_primary=True)
        return await call_next(request)

    base = "/api/research/report-runs/handoffs"
    runs = "/api/research/strategy-experiments/runs"
    headers = {"X-Research-User-Action": "?1", "X-RWB-Page-User": "alice"}
    with TestClient(app, headers=headers) as client:
        assert client.get(runs).status_code == 403
        assert client.post(base + "/drafts", json=_sample_payload()).status_code == 403
        principal["actor"] = "alice"
        sample = {
            "source_pool_id": "pool",
            "pool_name": "ETF",
            "pool_version": "w1",
            "frozen_at": "2026-12-23T07:00:00Z",
            "members": [{"symbol": "510300.SH"}, {"symbol": "510500.SH"}],
        }
        experiment = _base_r29_5_payload(sample)
        legacy = client.post(runs, json=experiment)
        assert legacy.status_code == 201
        first_key = "A._:-" + "1" * 123
        second_key = "b"
        experiment["parameters"]["watchlist_execution_id"] = first_key
        created = client.post(runs, json=experiment)
        assert created.status_code == 201, created.text
        run = created.json()
        sample = run["locked_inputs"]["sample"]
        snapshot = {
            "pool_id": "pool",
            "snapshot_id": "w1",
            "as_of": sample["frozen_at"],
            "members": [m["symbol"] for m in sample["members"]],
            "snapshot_sha256": sample["membership_sha256"],
            "execution_id": run["run_id"],
        }
        body = {
            "source_kind": "experiment",
            "source_run_id": run["run_id"],
            "source_version": run["frozen_version"],
            "request_id": "r1",
            "summary": "本次实验存在不可复现区间",
            "frozen_pool_snapshot": snapshot,
        }
        for changed in (
            {"source_version": "latest"},
            {"frozen_pool_snapshot": dict(snapshot, members=["510300.SH"])},
            {"source_kind": "strategy_run"},
        ):
            assert client.post(base + "/preview", json=body | changed).status_code == 403
        app.state.report_source_access_checker = lambda **kw: True
        assert (
            client.post(base + "/preview", json=body | {"source_version": "latest"}).status_code
            == 403
        )
        assert client.post(base + "/preview", json=body).status_code == 403
        app.state.report_pool_snapshot_checker = lambda **kw: True
        assert client.post(base + "/preview", json=body).status_code == 403
        snapshot["execution_id"] = first_key
        app.state.report_pool_snapshot_checker = lambda **kw: False
        assert client.post(base + "/preview", json=body).status_code == 403
        executions = {key: dict(snapshot, execution_id=key) for key in (first_key, second_key)}

        def verify_execution(*, principal, snapshot):
            frozen = executions.get(snapshot.get("execution_id"))
            return (
                principal.principal_id == "alice"
                and frozen is not None
                and all(snapshot.get(k) == v for k, v in frozen.items())
            )

        app.state.report_pool_snapshot_checker = verify_execution

        def reference(record, key):
            return body | {
                "source_run_id": record["run_id"],
                "source_version": record["frozen_version"],
                "frozen_pool_snapshot": dict(snapshot, execution_id=key),
            }

        def revise(key):
            revision = client.post(
                runs + "/" + run["run_id"] + "/revise",
                json={
                    "revision_note": "更新观察池执行号",
                    "parameters": experiment["parameters"] | {"watchlist_execution_id": key},
                },
            )
            assert revision.status_code == 201, revision.text
            revised = revision.json()
            assert revised["locked_inputs"]["sample"] == sample
            return revised

        revised = revise(second_key)
        assert client.get(runs + "/" + legacy.json()["run_id"]).status_code == 200
        assert (
            client.post(base + "/preview", json=reference(revised, second_key)).status_code == 200
        )
        assert client.post(base + "/preview", json=body).status_code == 200
        denied = [
            reference(run, second_key),
            reference(revised, first_key),
            reference(legacy.json(), first_key),
        ]
        outcomes = [client.post(base + "/preview", json=entry).status_code for entry in denied]
        assert outcomes == [403, 403, 403]
        for entry in denied:
            assert client.post(base + "/drafts", json=entry).status_code == 403
        app.state.report_pool_snapshot_checker = lambda **kw: True
        for key in ("a" * 129, "-invalid", "abc/def", "含中文"):
            assert (
                client.post(base + "/preview", json=reference(revise(key), key)).status_code == 403
            )
        assert client.post(base + "/preview", json=reference(revised, " b ")).status_code == 403
        app.state.report_pool_snapshot_checker = verify_execution
        saved = client.post(base + "/drafts", json=body)
        assert saved.status_code == 201, saved.text
        assert client.post(base + "/drafts", json=body).status_code == 200
        trace = f"/api/research/report-runs/{saved.json()['draft_id']}/handoff"
        assert client.get(trace).status_code == 200
        app.state.report_source_access_checker = lambda **kw: False
        assert client.get(trace).status_code == 403
        del app.state.report_source_access_checker
        principal["actor"] = "bob"
        assert client.get(trace).status_code == 403
        assert client.get(base + "/drafts?request_id=r1").status_code == 403
        assert client.post(base + "/drafts", json=body).status_code == 403

        principal["actor"] = "alice"
        store = app.state.strategy_experiments_store
        original = draft_handoff._build_handoff_docx_and_citations

        def revoke_experiment(*args, **kw):
            store.set_run_status(AuthorizedPrincipal(subject="alice"), run["run_id"], "revoked")
            return original(*args, **kw)

        monkeypatch.setattr(draft_handoff, "_build_handoff_docx_and_citations", revoke_experiment)
        assert client.post(base + "/drafts", json=body | {"request_id": "r2"}).status_code == 403
        assert client.get(trace).status_code == 403
        assert len(app.state.research.report_workflows.catalog.data["runs"]) == 1


def test_metrics_http_catalog_and_score_binding(tmp_path):
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app, headers={"X-Research-User-Action": "?1"}) as client:
        (metric,) = client.get(
            "/api/research/analytics/metrics?category=risk&scenario=strategy"
        ).json()
        component = {
            "metric_id": metric["metric_id"],
            "metric_version": metric["version"],
            "unit": metric["unit"],
            "weight": 1,
            "lower": -1,
            "upper": 0,
            "direction": "higher",
        }
        method = {
            "method_id": "risk",
            "version": "v1",
            "dimension": "risk",
            "applies_to": "fund",
            "missing": "require_all",
            "limitations": "test",
            "components": [component],
        }
        body = {
            "subject": "fund1",
            "subject_type": "fund",
            "methods": [method],
            "current": {"period": "2026", "observations": []},
            "method_id": "risk",
            "version": "v1",
        }
        url = "/api/research/analytics/scores/preview"
        assert client.post(url, json=body).status_code == 200
        component["metric_version"] = "latest"
        assert client.post(url, json=body).status_code == 422
        component["metric_id"] = "custom"
        assert client.post(url, json=body).status_code == 200


_DRAFT_PATH = "/api/research/report-runs/handoffs/drafts"
_ACTION = {"X-Research-User-Action": "?1"}


def test_save_new_requires_stable_request(tmp_path):
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        payload = _sample_payload(save_as_new=True, request_id="")
        assert client.post(_DRAFT_PATH, json=payload).status_code == 422


def test_resolver_requires_primary_admin(tmp_path):
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        for value in (False, None, "false"):
            app.state.report_principal_resolver = lambda req, flag=value: {
                "principal_id": "x",
                "is_admin": True,
                "is_primary": flag,
            }
            assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 403
            assert client.get(_DRAFT_PATH, params={"request_id": "x"}).status_code == 403


def test_handoff_public_metadata_and_document_revocation(tmp_path):
    app, _service = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        draft = client.post(_DRAFT_PATH, json=_sample_payload()).json()
        run_id = draft["draft_id"]
        base = f"/api/research/report-runs/{run_id}"
        public = client.get(base)
        assert public.status_code == 200
        assert "source_handoff" not in public.text and "source_citations" not in public.text
        assert "strat_run_2026w50" not in public.text
        app.state.report_source_access_checker = lambda **kw: False
        for suffix in (
            "/editor/report.docx",
            "/artifacts/report.docx",
            "/artifacts/report.docx/preview",
            "/brief",
        ):
            assert client.get(base + suffix).status_code == 403
        assert client.post(base + "/editor/open").status_code == 403
        assert (
            client.post(
                "/api/research/report-templates/extract",
                data={"workflow_id": draft["workflow_id"], "run_ids": run_id},
            ).status_code
            == 403
        )
        history = {
            "mode": "history",
            "workflow_id": draft["workflow_id"],
            "period": "new",
            "source": run_id,
        }
        assert (
            client.post("/api/research/report-runs/editor/create", json=history).status_code == 403
        )
        workflow = "/api/research/report-workflows/" + draft["workflow_id"]
        assert client.get(workflow + "/brief", params={"run_id": run_id}).status_code == 403
        assert (
            client.post(workflow + "/editor", json={"source": run_id, "period": "new"}).status_code
            == 403
        )


def test_catalog_commit_recovers_missing_handoff_ledger(tmp_path):
    root = tmp_path / "state"
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION) as client:
        saved = client.post(_DRAFT_PATH, json=_sample_payload()).json()
        draft_handoff._ledger_path(service.report_workflows).unlink()
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION) as client:
        retry = client.post(_DRAFT_PATH, json=_sample_payload())
        assert retry.status_code == 200
        assert retry.json()["draft_id"] == saved["draft_id"]
        assert len(service.report_workflows.catalog.data["runs"]) == 1


def test_failed_brief_rolls_back_run(tmp_path, monkeypatch):
    app, service = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        manager = service.report_workflows

        def fail(*args, **kwargs):
            raise OSError("brief write failed")

        with monkeypatch.context() as ctx:
            ctx.setattr(manager.harness, "build_brief", fail)
            with pytest.raises(OSError, match="brief write failed"):
                client.post(_DRAFT_PATH, json=_sample_payload())
        assert manager.catalog.data["runs"] == {}
        assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 201
        assert len(manager.catalog.data["runs"]) == 1


def test_source_revocation_during_document_build(tmp_path, monkeypatch):
    app, service = _make_app(tmp_path / "state")
    original = draft_handoff._build_handoff_docx_and_citations

    def revoke(*args, **kwargs):
        app.state.report_source_access_checker = lambda **kw: False
        return original(*args, **kwargs)

    monkeypatch.setattr(draft_handoff, "_build_handoff_docx_and_citations", revoke)
    with TestClient(app, headers=_ACTION) as client:
        assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 403
        assert service.report_workflows.catalog.data["runs"] == {}


def test_multihop_handoff_history_rechecks_every_source(tmp_path):
    app, service = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        saved = client.post(_DRAFT_PATH, json=_sample_payload()).json()
        wf = saved["workflow_id"]
        root = saved["draft_id"]
        history = "/api/research/report-runs/editor/create"
        begin = f"/api/research/report-workflows/{wf}/editor"

        def copy_history(source, period):
            return client.post(
                history,
                json={"workflow_id": wf, "mode": "history", "period": period, "source": source},
            )

        def copy_editor(source, period):
            return client.post(begin, json={"period": period, "source": source})

        child = copy_history(root, "B").json()["id"]
        leaf = copy_editor(child, "C").json()["id"]
        base = "/api/research/report-runs/"
        assert client.get(base + leaf + "/editor/report.docx").status_code == 200
        mgr = service.report_workflows
        assert all("source_handoff" not in mgr.catalog.data["runs"][item] for item in (child, leaf))
        checker = app.state.report_source_access_checker
        app.state.report_source_access_checker = lambda **kw: False
        for item in (child, leaf):
            for suffix in ("/artifacts/report.docx", "/editor/report.docx", "/handoff"):
                assert client.get(base + item + suffix).status_code == 403
            assert copy_history(item, "D").status_code == 403
            assert copy_editor(item, "E").status_code == 403
        app.state.report_source_access_checker = checker
        for invalid in (leaf, "0" * 32):
            with mgr.catalog._exclusive():
                mgr.catalog.data["runs"][child]["editor"]["source"] = invalid
                mgr.catalog._save()
            assert client.get(base + leaf + "/editor/report.docx").status_code == 403


def test_replay_waiting_for_lock_rechecks_current_access(tmp_path, monkeypatch):
    from threading import Event

    app, _ = _make_app(tmp_path / "state")
    body = _sample_payload(
        frozen_pool_snapshot={
            "pool_id": "p",
            "snapshot_id": "s",
            "as_of": "2026-12-22T15:00:00+08:00",
            "members": ["510500.SH"],
            "snapshot_sha256": "a" * 64,
        }
    )
    app.state.report_pool_snapshot_checker = lambda **kw: True
    lock = draft_handoff._HANDOFF_LOCK
    waiting = Event()

    class SignallingLock:
        def __enter__(self):
            waiting.set()
            return lock.__enter__()

        def __exit__(self, *args):
            return lock.__exit__(*args)

    with TestClient(app, headers=_ACTION) as client, ThreadPoolExecutor(max_workers=1) as executor:
        assert client.post(_DRAFT_PATH, json=body).status_code == 201
        monkeypatch.setattr(draft_handoff, "_HANDOFF_LOCK", SignallingLock())
        for name in (
            "report_source_access_checker",
            "report_pool_snapshot_checker",
            "report_principal_resolver",
        ):
            old = getattr(app.state, name)
            with lock:
                waiting.clear()
                future = executor.submit(client.post, _DRAFT_PATH, json=body)
                assert waiting.wait(timeout=6)
                setattr(app.state, name, lambda *args, **kwargs: False)
            response = future.result(timeout=6)
            assert response.status_code == 403
            assert "510500.SH" not in response.text
            setattr(app.state, name, old)


def test_pending_dispatch_rejects_duplicate_after_restart(tmp_path, monkeypatch):
    root = tmp_path / "state"
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION):
        manager = service.report_workflows

        class SimulatedExit(BaseException):
            pass

        def interrupt(*args, **kwargs):
            raise SimulatedExit()

        monkeypatch.setattr(manager.harness, "build_brief", interrupt)
        with pytest.raises(SimulatedExit):
            draft_handoff.intake_handoff_draft(
                manager,
                draft_handoff.DraftHandoffPayload.model_validate(_sample_payload()),
                principal=draft_handoff.PrincipalContext(
                    principal_id="owner_default", is_primary=True, is_admin=True
                ),
            )
        (run_id,) = manager.catalog.data["runs"]
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION) as client:
        manager = service.report_workflows
        assert manager.catalog.data["runs"][run_id]["handoff_pending"]
        for legacy in (False, True):
            if legacy:
                with manager.catalog._exclusive():
                    manager.catalog.data["runs"][run_id].pop("handoff_pending", None)
                    manager.catalog._save()
            assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 503
            assert list(manager.catalog.data["runs"]) == [run_id]
            for suffix in ("", "/handoff", "/brief"):
                assert client.get("/api/research/report-runs/" + run_id + suffix).status_code == 403
            assert (
                "handoff_pending" not in client.get("/api/research/report-runs/editor/periods").text
            )


@pytest.mark.parametrize("operation", ["lookup", "provenance"])
def test_handoff_read_rechecks_access_after_wait(tmp_path, monkeypatch, operation):
    from threading import Event

    app, service = _make_app(tmp_path / "state")
    body = _sample_payload(
        frozen_pool_snapshot={
            "pool_id": "p",
            "snapshot_id": "s",
            "as_of": "2026-12-22T15:00:00+08:00",
            "members": ["510500.SH"],
            "snapshot_sha256": "a" * 64,
        }
    )
    app.state.report_pool_snapshot_checker = lambda **kw: True
    with TestClient(app, headers=_ACTION) as client, ThreadPoolExecutor(max_workers=1) as executor:
        created = client.post(_DRAFT_PATH, json=body)
        assert created.status_code == 201
        run_id = created.json()["draft_id"]
        url = (
            _DRAFT_PATH + "?request_id=" + body["request_id"]
            if operation == "lookup"
            else f"/api/research/report-runs/{run_id}/handoff"
        )
        assert client.get(url).status_code == 200
        owner, attribute = (
            (draft_handoff, "_HANDOFF_LOCK")
            if operation == "lookup"
            else (service.report_workflows.catalog, "_thread_lock")
        )
        lock = getattr(owner, attribute)
        resolved, proceed, waiting = Event(), Event(), Event()
        resolver = app.state.report_principal_resolver

        def signal_resolution(request):
            principal = resolver(request)
            resolved.set()
            assert proceed.wait(timeout=6)
            return principal

        class SignallingLock:
            def __enter__(self):
                if resolved.is_set():
                    waiting.set()
                return lock.__enter__()

            def __exit__(self, *args):
                return lock.__exit__(*args)

        monkeypatch.setattr(owner, attribute, SignallingLock())
        app.state.report_principal_resolver = signal_resolution
        results = []
        for name in ("report_pool_snapshot_checker", "report_principal_resolver"):
            old = getattr(app.state, name)
            resolved.clear()
            proceed.clear()
            waiting.clear()
            future = executor.submit(client.get, url)
            assert resolved.wait(timeout=6)
            with lock:
                proceed.set()
                assert waiting.wait(timeout=6)
                setattr(app.state, name, lambda *args, **kwargs: False)
            response = future.result(timeout=6)
            results.append((response.status_code, "510500.SH" in response.text))
            setattr(app.state, name, old)
        assert results == [(403, False), (403, False)]


def test_experiment_read_and_preview_recheck_after_store_lock(tmp_path, monkeypatch):
    from threading import Event

    from test_strategy_workspace_v2 import _base_r29_5_payload

    from app.research_web.strategy_experiments import AuthorizedPrincipal

    app, _ = _make_app(tmp_path / "state", source_checker=lambda **kw: True)

    @app.middleware("http")
    async def verified_context(request, call_next):
        request.state.strategy_principal = AuthorizedPrincipal(subject="owner_default")
        return await call_next(request)

    app.state.report_pool_snapshot_checker = (
        lambda **kw: kw["snapshot"]["execution_id"] == "frozen-1"
    )
    with TestClient(app, headers=_ACTION) as client, ThreadPoolExecutor(max_workers=1) as executor:
        experiment = _base_r29_5_payload(
            {
                "source_pool_id": "pool",
                "pool_name": "ETF",
                "pool_version": "w1",
                "frozen_at": "2026-12-23T07:00:00Z",
                "members": [{"symbol": "510300.SH"}, {"symbol": "510500.SH"}],
            }
        )
        experiment["parameters"]["watchlist_execution_id"] = "frozen-1"
        created = client.post("/api/research/strategy-experiments/runs", json=experiment)
        assert created.status_code == 201, created.text
        run = created.json()
        sample = run["locked_inputs"]["sample"]
        body = {
            "source_kind": "experiment",
            "source_run_id": run["run_id"],
            "source_version": run["frozen_version"],
            "request_id": "race-1",
            "summary": "仅限有权成员",
            "frozen_pool_snapshot": {
                "pool_id": "pool",
                "snapshot_id": "w1",
                "as_of": sample["frozen_at"],
                "members": [m["symbol"] for m in sample["members"]],
                "snapshot_sha256": sample["membership_sha256"],
                "execution_id": "frozen-1",
            },
        }
        saved = client.post(_DRAFT_PATH, json=body)
        assert saved.status_code == 201, saved.text
        body["workflow_id"] = saved.json()["workflow_id"]
        paths = [
            ("GET", _DRAFT_PATH + "?request_id=race-1", {}),
            ("GET", f"/api/research/report-runs/{saved.json()['draft_id']}/handoff", {}),
            ("POST", "/api/research/report-runs/handoffs/preview", {"json": body}),
            ("GET", _DRAFT_PATH, {}),
        ]
        store = app.state.strategy_experiments_store
        lock = store._lock
        waiting = Event()

        class SignallingLock:
            def __enter__(self):
                waiting.set()
                return lock.__enter__()

            def __exit__(self, *args):
                return lock.__exit__(*args)

        monkeypatch.setattr(store, "_lock", SignallingLock())
        outcomes = []
        for method, url, params in paths:
            allowed = client.request(method, url, **params)
            assert allowed.status_code == 200 and "510500.SH" in allowed.text
            for name in ("report_principal_resolver", "report_pool_snapshot_checker"):
                old = getattr(app.state, name)
                with lock:
                    waiting.clear()
                    future = executor.submit(client.request, method, url, **params)
                    assert waiting.wait(timeout=6)
                    setattr(app.state, name, lambda *args, **kwargs: False)
                response = future.result(timeout=6)
                setattr(app.state, name, old)
                outcomes.append((response.status_code, "510500.SH" in response.text))
                if (
                    url == _DRAFT_PATH
                    and response.status_code == 200
                    and "510500.SH" not in response.text
                ):
                    assert response.json()["items"] == []
        assert outcomes == [(403, False)] * 7 + [(200, False)]
