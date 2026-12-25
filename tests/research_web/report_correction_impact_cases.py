"""Tests for R29 Q7=C: Source correction impact tracing, selective partial updates, and finalized-version preservation."""

from __future__ import annotations

import asyncio
import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.research_web.main import create_app
from app.research_web.report_workflows import collaboration_acl, correction_impact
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


def _authorized_fixture_source(**kwargs):
    return kwargs["source_kind"] != "" and kwargs["source_run_id"] != ""


def _make_app(
    state_dir: Path, *, principal_box: dict | None = None, source_checker=_authorized_fixture_source
):
    service = ResearchService(_NativeStub(), Store(state_dir))
    app = create_app(service)
    if principal_box is not None:
        app.state.report_principal_resolver = lambda _req: correction_impact.PrincipalContext(
            principal_id=principal_box["id"],
            principal_groups=tuple(principal_box.get("groups") or ()),
            is_admin=bool(principal_box.get("is_admin", False)),
            auth_source="app_resolver",
        )
    if source_checker is not None:
        app.state.report_source_access_checker = source_checker
    return app, service


def _create_three_para_draft(
    client: TestClient,
    service: ResearchService,
    *,
    title: str = "ETF资金周报",
    owner_id: str = "owner_default",
    attach_source_handoff: bool = False,
) -> tuple[str, str, dict]:
    template_md = (
        "# 一、ETF资金流向\n"
        "本期核心宽基 ETF 净流入 12.5亿元，资金面延续偏暖格局。\n"
        "# 二、配置判断\n"
        "基于净流入 12.5亿元 的趋势，短期维持高配宽基观点。\n"
        "# 三、研究员独立观察\n"
        "人工补充：线下调研显示机构客户更看重低费率与流动性。\n"
    )
    res = client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "template",
            "title": title,
            "period": "2026-W50",
            "template_title": "周报标准结构",
            "template_content": template_md,
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    run_id = body["id"]
    workflow_id = body["workflow"]

    # Bind workflow owner in ACL policy
    if owner_id != "owner_default":
        pol_res = client.put(
            f"/api/research/report-workflows/{workflow_id}/access-policy",
            json={"space_type": "personal", "owner_id": owner_id},
        )
        assert pol_res.status_code == 200, pol_res.text

    if attach_source_handoff:
        mgr = service.report_workflows
        with mgr.catalog._exclusive():
            mgr.catalog.data["runs"][run_id]["source_handoff"] = {
                "draft_id": run_id,
                "workflow_id": workflow_id,
                "source_kind": "strategy_run",
                "source_run_id": "strat_weekly_01",
                "title": title,
            }
            mgr.catalog._save()

    doc = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx").json()
    para_map = {}
    for item in doc["items"]:
        if item["kind"] != "text":
            continue
        val = item["value"]
        if "核心宽基 ETF 净流入" in val:
            para_map["flow"] = item
        elif "基于净流入" in val:
            para_map["view"] = item
        elif "人工补充：线下调研" in val:
            para_map["human"] = item
    assert set(para_map.keys()) == {"flow", "view", "human"}
    return run_id, workflow_id, {"doc": doc, "paras": para_map}


class ReportCorrectionImpactCases:
    @pytest.fixture(autouse=True)
    def _isolated_keyring(self, monkeypatch):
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

    def test_citations_bind_and_validate_document_objects(self, tmp_path: Path) -> None:
        app, service = _make_app(tmp_path / "state")
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            run_id, _wf_id, info = _create_three_para_draft(client, service)
            flow_id = info["paras"]["flow"]["id"]

            # Missing explicit user action header is rejected
            no_hdr = client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={"citations": []},
            )
            assert no_hdr.status_code == 403
            assert no_hdr.json()["error"]["code"] == "explicit_user_action_required"

            # Invalid object_id is rejected
            bad = client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": "nonexistent_object_999",
                            "source_kind": "announcement",
                            "source_id": "ann_2026q3",
                        }
                    ]
                },
                headers=headers,
            )
            assert bad.status_code == 422
            assert bad.json()["error"]["code"] == "citation_object_not_found"

            # Valid object_id succeeds and persists
            ok = client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "target_kind": "paragraph",
                            "section_label": "一、ETF资金流向",
                            "source_kind": "announcement",
                            "source_id": "ann_2026q3",
                            "source_version": "v1",
                            "metric_key": "net_inflow",
                            "captured_value": "12.5亿元",
                        }
                    ]
                },
                headers=headers,
            )
            assert ok.status_code == 200, ok.text
            assert ok.json()["count"] == 1

            got = client.get(f"/api/research/report-runs/{run_id}/citations").json()
            assert got["count"] == 1
            assert got["citations"][0]["object_id"] == flow_id

    def test_localized_correction_selective_update_preserves_human_text_and_annotations(
        self,
        tmp_path: Path,
    ) -> None:
        app, service = _make_app(tmp_path / "state")
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            run_id, _wf_id, info = _create_three_para_draft(client, service)
            flow_id = info["paras"]["flow"]["id"]
            view_id = info["paras"]["view"]["id"]
            human_id = info["paras"]["human"]["id"]
            human_orig = info["paras"]["human"]["value"]
            view_orig = info["paras"]["view"]["value"]

            bind = client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "target_kind": "paragraph",
                            "section_label": "一、ETF资金流向",
                            "source_kind": "announcement",
                            "source_id": "ann_etf_flow",
                            "source_version": "v1",
                            "metric_key": "etf_net_flow",
                            "captured_value": "12.5亿元",
                        },
                        {
                            "filename": "report.docx",
                            "object_id": view_id,
                            "target_kind": "judgment",
                            "section_label": "二、配置判断",
                            "source_kind": "announcement",
                            "source_id": "ann_etf_flow",
                            "source_version": "v1",
                            "metric_key": "etf_net_flow",
                            "captured_value": "12.5亿元",
                        },
                    ]
                },
                headers=headers,
            )
            assert bind.status_code == 200, bind.text

            ann_res = client.post(
                f"/api/research/report-runs/{run_id}/annotations",
                json={
                    "filename": "report.docx",
                    "object_id": flow_id,
                    "label": "资金流向段落",
                    "comment": "请复核交易所口径是否包含跨境ETF",
                    "author": "资深研究员",
                },
            )
            assert ann_res.status_code == 201, ann_res.text

            ana_res = client.post(
                "/api/research/report-runs/corrections/analyze",
                json={
                    "correction_id": "corr_etf_001",
                    "source_kind": "announcement",
                    "source_id": "ann_etf_flow",
                    "source_label": "交易所资金流更正公告",
                    "old_version": "v1",
                    "new_version": "v2",
                    "old_value": "12.5亿元",
                    "new_value": "-4.2亿元",
                    "diff_summary": "剔除重复统计的申赎份额后，净流入更正为净流出 4.2 亿元",
                    "affected_keys": ["etf_net_flow"],
                },
            )
            assert ana_res.status_code == 200, ana_res.text
            ana_data = ana_res.json()
            assert ana_data["affected_run_count"] == 1
            assert ana_data["correction_notice_sent"] is False
            assert ana_data["auto_delivery_triggered"] is False

            impact = ana_data["impacts"][0]
            assert impact["impact_scope"] == "localized"
            assert impact["whole_report_review_required"] is False
            assert impact["unaffected_sections_confirmed"] is True
            assert impact["affected_count"] == 2
            flow_target = next(t for t in impact["targets"] if t["object_id"] == flow_id)
            view_target = next(t for t in impact["targets"] if t["object_id"] == view_id)
            assert flow_target["old_value"] == "12.5亿元"
            assert flow_target["new_value"] == "-4.2亿元"
            assert flow_target["diff_source"] == "交易所资金流更正公告"
            assert flow_target["sign_flipped"] is True
            assert "净流入→净流出" in flow_target["direction_flips"]
            assert "净流出 4.2亿元" in flow_target["suggested_text"]

            # Select ONLY flow_target (skip view_target!)
            apply_res = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [flow_target["target_id"]],
                },
                headers=headers,
            )
            assert apply_res.status_code == 200, apply_res.text
            applied = apply_res.json()
            assert applied["created_new_version"] is False
            assert applied["target_run_id"] == run_id
            assert applied["applied_target_ids"] == [flow_target["target_id"]]
            assert applied["skipped_target_ids"] == [view_target["target_id"]]
            assert applied["preserved_annotations_count"] == 1
            assert applied["correction_notice_sent"] is False
            assert applied["auto_delivery_triggered"] is False
            assert (
                applied["correction_notice_handoff"]["status"] == "pending_delivery_authorization"
            )
            assert applied["correction_notice_handoff"]["auto_sent"] is False

            updated_doc = client.get(
                f"/api/research/report-runs/{run_id}/editor/report.docx"
            ).json()
            by_oid = {it["id"]: it["value"] for it in updated_doc["items"]}
            assert "净流出 4.2亿元" in by_oid[flow_id]
            assert by_oid[view_id] == view_orig
            assert by_oid[human_id] == human_orig

            pack = client.get(f"/api/research/report-runs/{run_id}/review-pack").json()
            assert len(pack["annotations"]) == 1
            assert pack["annotations"][0]["comment"] == "请复核交易所口径是否包含跨境ETF"

    def test_finalized_report_creates_new_revision_preserving_original_intact(
        self, tmp_path: Path
    ) -> None:
        app, service = _make_app(tmp_path / "state")
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            run_id, _wf_id, info = _create_three_para_draft(client, service, title="正式定稿周报")
            flow_id = info["paras"]["flow"]["id"]
            human_id = info["paras"]["human"]["id"]
            human_orig = info["paras"]["human"]["value"]

            client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "target_kind": "paragraph",
                            "section_label": "一、ETF资金流向",
                            "source_kind": "data",
                            "source_id": "etf_flow_series",
                            "source_version": "2026-12-18T18:00",
                            "captured_value": "12.5亿元",
                        }
                    ]
                },
                headers=headers,
            )
            client.post(
                f"/api/research/report-runs/{run_id}/annotations",
                json={
                    "filename": "report.docx",
                    "object_id": flow_id,
                    "comment": "定稿前已核对原始底稿",
                    "author": "复核人",
                },
            )

            sub = client.post(
                f"/api/research/report-runs/{run_id}/editor/submit",
                json={"report.docx": info["doc"]["revision"]},
            )
            assert sub.status_code == 200, sub.text
            rev = client.post(
                f"/api/research/report-runs/{run_id}/review",
                json={
                    "decision": "approve",
                    "notes": "同意正式定稿",
                    "expected_updated_at": sub.json()["updated"],
                },
            )
            assert rev.status_code == 200, rev.text
            assert rev.json()["run"]["finalization_status"] == "finalized"

            orig_path, _ = service.report_workflows.harness.artifact_file(run_id, "report.docx")
            orig_bytes = orig_path.read_bytes()
            orig_sha = hashlib.sha256(orig_bytes).hexdigest()

            mut_cit = client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={"citations": []},
                headers=headers,
            )
            assert mut_cit.status_code == 409
            assert mut_cit.json()["error"]["code"] == "run_already_finalized"

            ana = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={
                    "correction_id": "corr_fin_002",
                    "source_kind": "data",
                    "source_id": "etf_flow_series",
                    "old_version": "2026-12-18T18:00",
                    "new_version": "2026-12-19T09:00",
                    "old_value": "12.5亿元",
                    "new_value": "8.0亿元",
                    "diff_summary": "修正尾盘大宗申购数据",
                },
            ).json()
            impact = ana["impacts"][0]
            assert impact["is_finalized"] is True
            assert impact["requires_new_version"] is True
            assert impact["original_finalized_preserved"] is True

            applied = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [impact["targets"][0]["target_id"]],
                },
                headers=headers,
            ).json()
            new_run_id = applied["target_run_id"]
            assert applied["created_new_version"] is True
            assert new_run_id != run_id
            assert applied["original_finalized_preserved"] is True
            assert applied["requires_recheck"] is True
            assert applied["requires_reapproval"] is True
            assert applied["finalization_status"] == "pending"
            assert applied["delivery_status"] == "pending"
            assert applied["correction_notice_sent"] is False
            assert applied["preserved_annotations_count"] == 1

            # Original finalized run bytes, SHA, and finalized status are 100% intact!
            assert orig_path.read_bytes() == orig_bytes
            assert hashlib.sha256(orig_path.read_bytes()).hexdigest() == orig_sha
            orig_row = service.report_workflows.catalog.data["runs"][run_id]
            assert (
                service.report_workflows.runtime.public_run(orig_row)["finalization_status"]
                == "finalized"
            )

            # New revision run has updated paragraph, preserved human text, and revision_of link
            new_row = service.report_workflows.catalog.data["runs"][new_run_id]
            assert new_row["revision_of"] == run_id
            assert new_row["finalization_status"] == "pending"
            new_doc = client.get(
                f"/api/research/report-runs/{new_run_id}/editor/report.docx"
            ).json()
            by_oid = {it["id"]: it["value"] for it in new_doc["items"]}
            assert "8.0亿元" in by_oid[flow_id]
            assert by_oid[human_id] == human_orig

    def test_unlocalizable_and_report_level_citations_flag_whole_report_review(
        self, tmp_path: Path
    ) -> None:
        app, service = _make_app(tmp_path / "state")
        app.state.report_principal_resolver = lambda _req: {
            "principal_id": "owner_default",
            "is_admin": True,
            "is_primary": True,
        }
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            run_id, _wf_id, info = _create_three_para_draft(
                client, service, title="仅整篇引用周报", attach_source_handoff=True
            )

            ana_a = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={
                    "source_kind": "strategy_run",
                    "source_id": "strat_weekly_01",
                    "diff_summary": "策略样本期基准修正",
                },
            ).json()["impacts"][0]
            assert ana_a["impact_scope"] == "whole_report_review_required"
            assert ana_a["whole_report_review_required"] is True
            assert ana_a["unaffected_sections_confirmed"] is False
            assert "整份报告" in ana_a["review_warning"]

            reject = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={"analysis_id": ana_a["analysis_id"], "selected_target_ids": []},
                headers=headers,
            )
            assert reject.status_code == 422

            ack = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": ana_a["analysis_id"],
                    "selected_target_ids": [],
                    "acknowledge_whole_report_review": True,
                },
                headers=headers,
            )
            assert ack.status_code == 200, ack.text
            assert ack.json()["whole_report_review_required"] is True
            assert ack.json()["unaffected_sections_confirmed"] is False
            assert ack.json()["correction_notice_sent"] is False

            # Object-level citation exists, but correction marks unlocalizable=True
            flow_id = info["paras"]["flow"]["id"]
            client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "source_kind": "claim",
                            "source_id": "claim_macro_01",
                            "captured_value": "宽松",
                        }
                    ]
                },
                headers=headers,
            )
            ana_b = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={
                    "source_kind": "claim",
                    "source_id": "claim_macro_01",
                    "old_value": "宽松",
                    "new_value": "中性偏紧",
                    "unlocalizable": True,
                    "diff_summary": "宏观假设整体调整影响多章节推演",
                },
            ).json()["impacts"][0]
            assert ana_b["impact_scope"] == "whole_report_review_required"
            assert ana_b["whole_report_review_required"] is True
            assert ana_b["unaffected_sections_confirmed"] is False

    def test_correction_acl_isolation_read_only_deny_and_source_revocation(
        self, tmp_path: Path
    ) -> None:
        principal_box = {"id": "alice", "groups": ["team_a"], "is_admin": False}
        revoked = {"flag": False}

        def checker(*, principal, source_kind, source_run_id):
            if revoked["flag"]:
                return {"allowed": False, "code": "correction_source_revoked"}
            return {"allowed": True}

        app, service = _make_app(
            tmp_path / "state", principal_box=principal_box, source_checker=checker
        )
        headers = {"X-Research-User-Action": "?1"}
        secret_title = "绝密私享财报分析"

        with TestClient(app) as client:
            run_id, _wf_id, info = _create_three_para_draft(
                client, service, title=secret_title, owner_id="alice"
            )
            flow_id = info["paras"]["flow"]["id"]
            client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "source_kind": "announcement",
                            "source_id": "ann_secret_09",
                            "captured_value": "12.5亿元",
                        }
                    ]
                },
                headers=headers,
            )

            # Switch to unauthorized Bob
            principal_box["id"] = "bob"
            principal_box["groups"] = ["team_b"]

            global_bob = client.post(
                "/api/research/report-runs/corrections/analyze",
                json={
                    "source_kind": "announcement",
                    "source_id": "ann_secret_09",
                    "new_value": "9.0亿元",
                },
            )
            assert global_bob.status_code == 200
            assert global_bob.json()["affected_run_count"] == 0
            assert secret_title not in global_bob.text
            assert run_id not in global_bob.text

            direct_bob = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={"source_kind": "announcement", "source_id": "ann_secret_09"},
            )
            assert direct_bob.status_code == 403
            assert secret_title not in direct_bob.text

            # Grant Bob read-only report_body access -> Bob can analyze, CANNOT apply!
            grant_res = client.post(
                f"/api/research/report-runs/{run_id}/shares",
                json={
                    "principal_type": "user",
                    "principal_id": "bob",
                    "role_preset": "custom",
                    "actions": ["read"],
                    "resource_scope": "report_body",
                },
            )
            assert grant_res.status_code == 201, grant_res.text

            bob_ana = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={
                    "source_kind": "announcement",
                    "source_id": "ann_secret_09",
                    "old_value": "12.5亿元",
                    "new_value": "9.0亿元",
                },
            )
            assert bob_ana.status_code == 200
            bob_impact = bob_ana.json()["impacts"][0]
            bob_apply = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": bob_impact["analysis_id"],
                    "selected_target_ids": [bob_impact["targets"][0]["target_id"]],
                },
                headers=headers,
            )
            assert bob_apply.status_code == 403
            assert bob_apply.json()["error"]["code"] == "report_edit_denied"

            # Switch back to Alice and revoke source -> analyze and apply both fail closed 403
            principal_box["id"] = "alice"
            alice_ana = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={
                    "source_kind": "announcement",
                    "source_id": "ann_secret_09",
                    "old_value": "12.5亿元",
                    "new_value": "9.0亿元",
                },
            ).json()["impacts"][0]

            revoked["flag"] = True
            rev_ana = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={"source_kind": "announcement", "source_id": "ann_secret_09"},
            )
            assert rev_ana.status_code == 403
            assert secret_title not in rev_ana.text

            rev_apply = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": alice_ana["analysis_id"],
                    "selected_target_ids": [alice_ana["targets"][0]["target_id"]],
                },
                headers=headers,
            )
            assert rev_apply.status_code == 403
            assert secret_title not in rev_apply.text
            assert isinstance(collaboration_acl.evaluate_run_access, object)

    def test_apply_custom_override_revision_conflict_and_corrupt_store_fail_closed(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        app, service = _make_app(tmp_path / "state")
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            run_id, _wf_id, info = _create_three_para_draft(client, service, title="自定义覆盖周报")
            flow_id = info["paras"]["flow"]["id"]
            client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "source_kind": "data",
                            "source_id": "series_01",
                            "captured_value": "12.5亿元",
                        }
                    ]
                },
                headers=headers,
            )
            impact = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={
                    "source_kind": "data",
                    "source_id": "series_01",
                    "old_value": "12.5亿元",
                    "new_value": "10.0亿元",
                },
            ).json()["impacts"][0]
            target = impact["targets"][0]

            # Stale expected_revision fails 409
            stale = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [target["target_id"]],
                    "expected_revision": "0" * 64,
                },
                headers=headers,
            )
            assert stale.status_code == 409
            assert stale.json()["error"]["code"] == "report_revision_conflict"

            # Matching revision + custom user override applies exact override text
            custom_text = "经人工复核更正公告后确认：本期宽基 ETF 净流入修订为 10.0 亿元。"
            ok = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [target["target_id"]],
                    "expected_revision": target["revision"],
                    "overrides": {target["target_id"]: custom_text},
                },
                headers=headers,
            )
            assert ok.status_code == 200, ok.text
            doc = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx").json()
            by_oid = {it["id"]: it["value"] for it in doc["items"]}
            assert by_oid[flow_id] == custom_text

            # Non-primary tenant member cannot bypass write boundary
            monkeypatch.setenv("RWB_TENANT_USER", "ordinary_member")
            denied_member = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [target["target_id"]],
                },
                headers=headers,
            )
            assert denied_member.status_code == 403
            assert denied_member.json()["error"]["code"] == "primary_administrator_required"
            monkeypatch.delenv("RWB_TENANT_USER", raising=False)

            # Corrupt correction store MUST fail closed with 503 without overwriting file
            store_file = correction_impact._store_path(service.report_workflows)
            store_file.write_text("{corrupt", encoding="utf-8")
            corrupt_res = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={"source_kind": "data", "source_id": "series_01"},
            )
            assert corrupt_res.status_code == 503
            assert corrupt_res.json()["error"]["code"] == "correction_store_unavailable"
            assert store_file.read_text(encoding="utf-8") == "{corrupt"

    def test_mid_apply_rollback_preserves_finalized_and_draft_atomicity(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        app, service = _make_app(tmp_path / "state")
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            # 1. Draft mid-apply failure must restore original docx and catalog row
            draft_id, _wf_id, info = _create_three_para_draft(client, service, title="草稿回滚测试")
            flow_id = info["paras"]["flow"]["id"]
            orig_flow_text = info["paras"]["flow"]["value"]
            client.put(
                f"/api/research/report-runs/{draft_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "source_kind": "data",
                            "source_id": "rb_series",
                            "captured_value": "12.5亿元",
                        }
                    ]
                },
                headers=headers,
            )
            ana_draft = client.post(
                f"/api/research/report-runs/{draft_id}/corrections/analyze",
                json={
                    "source_kind": "data",
                    "source_id": "rb_series",
                    "old_value": "12.5亿元",
                    "new_value": "9.9亿元",
                },
            ).json()["impacts"][0]

            def boom(_mgr, _payload):
                raise OSError("simulated store write error")

            monkeypatch.setattr(correction_impact, "_save_store", boom)
            with pytest.raises(OSError, match="simulated store write error"):
                client.post(
                    f"/api/research/report-runs/{draft_id}/corrections/apply",
                    json={
                        "analysis_id": ana_draft["analysis_id"],
                        "selected_target_ids": [ana_draft["targets"][0]["target_id"]],
                    },
                    headers=headers,
                )
            monkeypatch.undo()
            after_doc = client.get(
                f"/api/research/report-runs/{draft_id}/editor/report.docx"
            ).json()
            by_oid = {it["id"]: it["value"] for it in after_doc["items"]}
            assert by_oid[flow_id] == orig_flow_text

            # 2. Finalized mid-apply failure must remove spawned revision dir/catalog & keep finalized intact
            sub = client.post(
                f"/api/research/report-runs/{draft_id}/editor/submit",
                json={"report.docx": after_doc["revision"]},
            )
            assert sub.status_code == 200
            rev = client.post(
                f"/api/research/report-runs/{draft_id}/review",
                json={"decision": "approve", "expected_updated_at": sub.json()["updated"]},
            )
            assert rev.status_code == 200
            orig_runs_before = set(service.report_workflows.catalog.data["runs"].keys())

            ana_fin = client.post(
                f"/api/research/report-runs/{draft_id}/corrections/analyze",
                json={
                    "source_kind": "data",
                    "source_id": "rb_series",
                    "old_value": "12.5亿元",
                    "new_value": "7.7亿元",
                },
            ).json()["impacts"][0]
            monkeypatch.setattr(correction_impact, "_save_store", boom)
            with pytest.raises(OSError, match="simulated store write error"):
                client.post(
                    f"/api/research/report-runs/{draft_id}/corrections/apply",
                    json={
                        "analysis_id": ana_fin["analysis_id"],
                        "selected_target_ids": [ana_fin["targets"][0]["target_id"]],
                    },
                    headers=headers,
                )
            monkeypatch.undo()

            assert set(service.report_workflows.catalog.data["runs"].keys()) == orig_runs_before
            orig_row = service.report_workflows.catalog.data["runs"][draft_id]
            assert (
                service.report_workflows.runtime.public_run(orig_row)["finalization_status"]
                == "finalized"
            )
            runs_dir = service.report_workflows.catalog.root / "runs"
            assert {p.name for p in runs_dir.iterdir() if p.is_dir()} == orig_runs_before

    def test_missing_object_id_explicit_report_level_and_cancelled_run_guards(
        self, tmp_path: Path
    ) -> None:
        app, service = _make_app(tmp_path / "state")
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            run_id, _wf_id, _info = _create_three_para_draft(client, service, title="缺失定位测试")

            # Explicit report_level citation (empty object_id) forces whole-report review
            put_res = client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": "",
                            "target_kind": "report_level",
                            "source_kind": "announcement",
                            "source_id": "ann_broad_01",
                        }
                    ]
                },
                headers=headers,
            )
            assert put_res.status_code == 200
            imp1 = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={"source_kind": "announcement", "source_id": "ann_broad_01"},
            ).json()["impacts"][0]
            assert imp1["whole_report_review_required"] is True
            assert imp1["unaffected_sections_confirmed"] is False

            # Missing/deleted object_id in stored citations ALSO forces whole-report review
            mgr = service.report_workflows
            with mgr.catalog._exclusive():
                mgr.catalog.data["runs"][run_id]["source_citations"] = [
                    {
                        "citation_id": "cit_deleted_obj",
                        "filename": "report.docx",
                        "object_id": "word/document.xml:p999",
                        "target_kind": "paragraph",
                        "source_kind": "announcement",
                        "source_id": "ann_missing_obj",
                    }
                ]
                mgr.catalog._save()
            imp2 = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={"source_kind": "announcement", "source_id": "ann_missing_obj"},
            ).json()["impacts"][0]
            assert imp2["whole_report_review_required"] is True
            assert imp2["unaffected_sections_confirmed"] is False

            # Cancelled runs cannot edit citations or apply corrections
            with mgr.catalog._exclusive():
                mgr.catalog.data["runs"][run_id]["status"] = "cancelled"
                mgr.catalog._save()
            c_cit = client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={"citations": []},
                headers=headers,
            )
            assert c_cit.status_code == 409
            assert c_cit.json()["error"]["code"] == "report_run_cancelled"

            c_app = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": imp2["analysis_id"],
                    "selected_target_ids": [],
                    "acknowledge_whole_report_review": True,
                },
                headers=headers,
            )
            assert c_app.status_code == 409
            assert c_app.json()["error"]["code"] == "report_run_cancelled"

    def test_citations_acl_existence_oracle_and_primary_admin_enforcement(
        self, tmp_path: Path
    ) -> None:
        principal_box = {"id": "alice", "groups": [], "is_admin": False}
        app, service = _make_app(tmp_path / "state", principal_box=principal_box)
        app.state.primary_user_id = "primary_admin"
        headers = {"X-Research-User-Action": "?1"}

        with TestClient(app) as client:
            alice_run, _wf_id, info = _create_three_para_draft(
                client, service, title="私密引用测试", owner_id="alice"
            )
            flow_id = info["paras"]["flow"]["id"]
            client.put(
                f"/api/research/report-runs/{alice_run}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "source_kind": "data",
                            "source_id": "s_priv",
                            "captured_value": "12.5亿元",
                        }
                    ]
                },
                headers=headers,
            )
            alice_ana = client.post(
                f"/api/research/report-runs/{alice_run}/corrections/analyze",
                json={"source_kind": "data", "source_id": "s_priv", "new_value": "8.8亿元"},
            ).json()["impacts"][0]

            # Switch to Bob: missing run vs Alice's private run BOTH return uniform 403 (no oracle!)
            principal_box["id"] = "bob"
            bob_run, _bob_wf, _bob_info = _create_three_para_draft(
                client, service, title="Bob自己的报告", owner_id="bob"
            )
            g_missing = client.get("/api/research/report-runs/nonexistent_run_xyz/citations")
            g_private = client.get(f"/api/research/report-runs/{alice_run}/citations")
            assert g_missing.status_code == 403
            assert g_private.status_code == 403
            assert g_missing.json()["error"]["code"] == g_private.json()["error"]["code"]

            # Probing Alice's analysis_id vs nonexistent analysis_id from Bob's run returns uniform 403
            p_missing = client.post(
                f"/api/research/report-runs/{bob_run}/corrections/apply",
                json={"analysis_id": "ana_nonexistent", "selected_target_ids": []},
                headers=headers,
            )
            p_alice = client.post(
                f"/api/research/report-runs/{bob_run}/corrections/apply",
                json={"analysis_id": alice_ana["analysis_id"], "selected_target_ids": []},
                headers=headers,
            )
            assert p_missing.status_code == 403
            assert p_alice.status_code == 403
            assert p_missing.json()["error"]["code"] == p_alice.json()["error"]["code"]

            # Read-only grant allows GET /citations but blocks PUT /citations
            client.post(
                f"/api/research/report-runs/{alice_run}/shares",
                json={
                    "principal_type": "user",
                    "principal_id": "bob",
                    "role_preset": "custom",
                    "actions": ["read"],
                    "resource_scope": "report_body",
                },
            )
            assert client.get(f"/api/research/report-runs/{alice_run}/citations").status_code == 200
            put_ro = client.put(
                f"/api/research/report-runs/{alice_run}/citations",
                json={"citations": []},
                headers=headers,
            )
            assert put_ro.status_code == 403

            # Real request.state.user non-primary admin MUST be rejected by primary-admin write boundary
            non_primary_req = SimpleNamespace(
                state=SimpleNamespace(user=SimpleNamespace(id="other_admin", role="admin")),
                app=app,
            )
            resolved = correction_impact.resolve_request_principal(
                non_primary_req  # type: ignore[arg-type]
            )
            assert resolved.is_primary is False
            with pytest.raises(correction_impact.WorkflowError) as exc_info:
                correction_impact.enforce_report_write_boundary(resolved)
            assert exc_info.value.code == "primary_administrator_required"

    def test_overrides_validation_intervening_edit_and_invalid_utf8_store(
        self, tmp_path: Path
    ) -> None:
        app, service = _make_app(tmp_path / "state")
        headers = {"X-Research-User-Action": "?1"}
        with TestClient(app) as client:
            run_id, _wf_id, info = _create_three_para_draft(client, service, title="并发与覆盖校验")
            flow_id = info["paras"]["flow"]["id"]
            client.put(
                f"/api/research/report-runs/{run_id}/citations",
                json={
                    "citations": [
                        {
                            "filename": "report.docx",
                            "object_id": flow_id,
                            "source_kind": "data",
                            "source_id": "s_ov",
                            "captured_value": "12.5亿元",
                        }
                    ]
                },
                headers=headers,
            )
            impact = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={
                    "source_kind": "data",
                    "source_id": "s_ov",
                    "old_value": "12.5亿元",
                    "new_value": "11.0亿元",
                },
            ).json()["impacts"][0]
            target = impact["targets"][0]

            # Unknown override target_id rejected 422
            bad_ov = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [target["target_id"]],
                    "overrides": {"imp_not_selected": "文本"},
                },
                headers=headers,
            )
            assert bad_ov.status_code == 422
            assert bad_ov.json()["error"]["code"] == "correction_override_target_invalid"

            # Oversized override (>24000 chars) rejected 422
            huge_ov = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [target["target_id"]],
                    "overrides": {target["target_id"]: "x" * 24001},
                },
                headers=headers,
            )
            assert huge_ov.status_code == 422

            # Intervening edit between analyze and apply is caught EVEN WITHOUT expected_revision!
            patch_res = client.patch(
                f"/api/research/report-runs/{run_id}/editor/report.docx",
                json={
                    "revision": info["doc"]["revision"],
                    "edits": [{"id": flow_id, "value": "期间研究员已手动修改此段落。"}],
                },
            )
            assert patch_res.status_code == 200
            intervening = client.post(
                f"/api/research/report-runs/{run_id}/corrections/apply",
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [target["target_id"]],
                },
                headers=headers,
            )
            assert intervening.status_code == 409
            assert intervening.json()["error"]["code"] == "report_revision_conflict"

            # Invalid UTF-8 bytes in analyses.json fails closed 503 (never 500)
            store_file = correction_impact._store_path(service.report_workflows)
            store_file.write_bytes(b"\xff\xfe\x00\x80")
            utf8_res = client.post(
                f"/api/research/report-runs/{run_id}/corrections/analyze",
                json={"source_kind": "data", "source_id": "s_ov"},
            )
            assert utf8_res.status_code == 503
            assert utf8_res.json()["error"]["code"] == "correction_store_unavailable"

    def test_citation_source_rechecked_and_private(self, tmp_path):
        app, service = _make_app(tmp_path / "state", source_checker=lambda **kw: True)
        with TestClient(app) as client:
            rid, wid, _ = _create_three_para_draft(client, service)
            url = f"/api/research/report-runs/{rid}"
            headers = {"X-Research-User-Action": "?1"}
            item = {
                "source_kind": "announcement",
                "source_id": "a1",
                "source_label": "restricted-title",
                "citation_id": "c1",
            }

            def save():
                return client.put(url + "/citations", json={"citations": [item]}, headers=headers)

            assert save().status_code == 200
            del app.state.report_source_access_checker
            for path in (url, f"/api/research/report-workflows/{wid}/runs"):
                response = client.get(path)
                assert response.status_code == 200
                assert "restricted-title" not in response.text
            assert client.get(url + "/citations").status_code == 403
            assert save().status_code == 403
            assert (
                client.post(
                    url + "/corrections/analyze",
                    json={"source_kind": "announcement", "source_id": "a1"},
                ).status_code
                == 403
            )
            for verdict in (False, "yes", {"allowed": 1}):
                app.state.report_source_access_checker = lambda result=verdict, **kw: result
                assert client.get(url + "/citations").status_code == 403
                assert save().status_code == 403

    def test_citation_rebinding_invalidates_analysis(self, tmp_path):
        app, service = _make_app(tmp_path / "state")
        with TestClient(app) as client:
            rid, _, _ = _create_three_para_draft(client, service)
            url = f"/api/research/report-runs/{rid}"
            headers = {"X-Research-User-Action": "?1"}
            event = {"source_kind": "announcement", "source_id": "a1"}
            entry = dict(**event, citation_id="same")

            def save(*items):
                return client.put(url + "/citations", json={"citations": items}, headers=headers)

            assert save(entry, entry).status_code == 422
            assert save(entry).status_code == 200
            impact = client.post(url + "/corrections/analyze", json=event).json()["impacts"][0]
            assert save(dict(entry, source_id="a2")).status_code == 200
            result = client.post(
                url + "/corrections/apply",
                headers=headers,
                json={
                    "analysis_id": impact["analysis_id"],
                    "selected_target_ids": [],
                    "acknowledge_whole_report_review": True,
                },
            )
            assert result.status_code == 409
            assert result.json()["error"]["code"] == "citation_binding_changed"

    def test_scoped_shares_do_not_authorize_report_wide_corrections(self, tmp_path):
        principal = {"id": "alice"}
        app, service = _make_app(tmp_path / "state", principal_box=principal)
        with TestClient(app) as client:
            rid, _, _ = _create_three_para_draft(client, service, owner_id="alice")
            url = f"/api/research/report-runs/{rid}"
            event = {"source_kind": "announcement", "source_id": "a1"}
            headers = {"X-Research-User-Action": "?1"}
            assert (
                client.put(
                    url + "/citations", json={"citations": [event]}, headers=headers
                ).status_code
                == 200
            )
            grant = {
                "principal_type": "user",
                "principal_id": "bob",
                "role_preset": "custom",
                "actions": ["read"],
                "resource_scope": "report_body",
            }
            for scope in ({"section_ref": "summary"}, {"filename": "report.docx"}):
                principal["id"] = "alice"
                assert client.post(url + "/shares", json={**grant, **scope}).status_code == 201
                principal["id"] = "bob"
                assert client.get(url + "/citations").status_code == 403
                assert client.post(url + "/corrections/analyze", json=event).status_code == 403
                scan = client.post("/api/research/report-runs/corrections/analyze", json=event)
                assert scan.json()["affected_run_count"] == 0
            principal["id"] = "alice"
            assert client.post(url + "/shares", json=grant).status_code == 201
            principal["id"] = "bob"
            assert client.get(url + "/citations").status_code == 200

    def test_correction_version_limits_targets(self, tmp_path):
        app, service = _make_app(tmp_path / "state")
        with TestClient(app, headers={"X-Research-User-Action": "?1"}) as client:
            rid, _, info = _create_three_para_draft(client, service)
            url = f"/api/research/report-runs/{rid}"
            source = {"source_kind": "announcement", "source_id": "same"}
            entries = [
                dict(
                    source,
                    object_id=info["paras"][name]["id"],
                    source_version=version,
                    citation_id=name,
                )
                for name, version in [("flow", "v1"), ("view", "v2")]
            ]
            assert client.put(url + "/citations", json={"citations": entries}).status_code == 200
            for old, expected in [("v0", []), ("v2", ["view"]), ("", ["flow", "view"])]:
                event = dict(source, old_version=old, new_version="v3")
                result = client.post(url + "/corrections/analyze", json=event)
                assert result.status_code == 200, result.text
                impacts = result.json()["impacts"]
                assert [
                    t["citation_id"] for i in impacts for t in i["targets"]
                ] == expected, impacts
                if not expected:
                    assert not impacts

    def test_legacy_analysis_with_wrong_source_version_cannot_apply(self, tmp_path):
        app, service = _make_app(tmp_path / "state")
        with TestClient(app, headers={"X-Research-User-Action": "?1"}) as client:
            rid, _, info = _create_three_para_draft(client, service)
            url = f"/api/research/report-runs/{rid}"
            source = {"source_kind": "announcement", "source_id": "same"}
            entry = dict(source, object_id=info["paras"]["flow"]["id"], source_version="v2")
            assert client.put(url + "/citations", json={"citations": [entry]}).status_code == 200
            event = dict(source, new_version="v3", old_value="12.5亿元", new_value="15亿元")
            impact = client.post(url + "/corrections/analyze", json=event).json()["impacts"][0]
            analysis_id = impact["analysis_id"]
            manager = service.report_workflows
            store = correction_impact._load_store(manager)
            # Older versions copied the requested version even if the citation differed.
            analysis = store["analyses"][analysis_id]
            analysis["old_version"] = analysis["targets"][0]["old_version"] = "v1"
            correction_impact._save_store(manager, store)
            before = client.get(url + "/editor/report.docx").json()["revision"]
            result = client.post(
                url + "/corrections/apply",
                json={
                    "analysis_id": analysis_id,
                    "selected_target_ids": [impact["targets"][0]["target_id"]],
                },
            )
            assert result.status_code == 409, result.text
            assert result.json()["error"]["code"] == "citation_binding_changed"
            assert client.get(url + "/editor/report.docx").json()["revision"] == before

    def test_same_object_corrections_require_consistent_text(self, tmp_path):
        app, service = _make_app(tmp_path / "state")
        with TestClient(app, headers={"X-Research-User-Action": "?1"}) as client:
            rid, _, info = _create_three_para_draft(client, service)
            url = f"/api/research/report-runs/{rid}"
            oid = info["paras"]["flow"]["id"]
            source = {"source_kind": "announcement", "source_id": "same"}
            entries = [
                dict(
                    source,
                    object_id=oid,
                    citation_id=key,
                    captured_value=value,
                    source_version="v1",
                )
                for key, value in [("amount", "12.5亿元"), ("number", "12.5")]
            ]
            assert client.put(url + "/citations", json={"citations": entries}).status_code == 200
            event = dict(source, old_version="v1", new_version="v2", new_value="15亿元")
            impact = client.post(url + "/corrections/analyze", json=event).json()["impacts"][0]
            first, second = impact["targets"]
            assert first["suggested_text"] != second["suggested_text"]
            ids = [first["target_id"], second["target_id"]]
            payload = {"analysis_id": impact["analysis_id"], "selected_target_ids": ids}
            before = client.get(url + "/editor/report.docx").json()["revision"]
            citations = client.get(url + "/citations").json()
            for overrides in ({}, {ids[0]: "甲", ids[1]: "乙"}):
                result = client.post(
                    url + "/corrections/apply", json=dict(payload, overrides=overrides)
                )
                assert result.status_code == 409, result.text
                assert result.json()["error"]["code"] == "correction_object_conflict"
                assert client.get(url + "/editor/report.docx").json()["revision"] == before
                assert client.get(url + "/citations").json() == citations
            payload["overrides"] = dict.fromkeys(ids, "核定为 15亿元")
            result = client.post(url + "/corrections/apply", json=payload)
            assert result.status_code == 200, result.text
            items = client.get(url + "/editor/report.docx").json()["items"]
            assert next(i["value"] for i in items if i["id"] == oid) == "核定为 15亿元"
            updated = client.get(url + "/citations").json()["citations"]
            assert len(updated) == 2
            assert all(c["source_version"] == "v2" and c["status"] == "updated" for c in updated)
