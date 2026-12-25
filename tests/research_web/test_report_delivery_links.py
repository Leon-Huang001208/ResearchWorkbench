"""Final research links must refer to exact Host-checked immutable bytes."""

import hashlib
import json
from dataclasses import replace
from types import SimpleNamespace

from app.research_web.report_workflows.correction_scope import (
    Citation,
    CorrectionEvidence,
    CorrectionResolver,
    Report,
    Source,
)
from app.research_web.research_quality_service import quality_versions, report_delivery
from app.research_web.resources.research_report import archive_report_version
from app.research_web.store import Store
from tests.research_web.delivery_access_cases import DeliveryAccessCases
from tests.research_web.delivery_corrections_cases import (
    DeliveryCorrectionsCases,
)
from tests.research_web.delivery_notifications_cases import (
    DeliveryNotificationsCases,
)
from tests.research_web.delivery_presend_cases import DeliveryPresendCases
from tests.research_web.delivery_tracking_cases import DeliveryTrackingCases


def fixture(tmp_path):
    store = Store(tmp_path)
    sid = store.create("fingpt", "links")["id"]
    output = store.directory(sid) / "outputs"
    payload = {
        "task_id": "a" * 24,
        "title": "报告",
        "sections": [{"id": "s", "heading": "结论", "text": "有限结论。", "citations": []}],
        "sources": [],
        "artifacts": [],
    }
    for fmt in ("html", "docx"):
        data = ("checked-" + fmt).encode()
        (output / ("research-report-test." + fmt)).write_bytes(data)
        payload["artifacts"].append(
            {"name": "research-report-test." + fmt, "sha256": hashlib.sha256(data).hexdigest()}
        )
    (output / "research-report.json").write_text(json.dumps(payload))
    digest = hashlib.sha256((output / "research-report.json").read_bytes()).hexdigest()
    anchor = archive_report_version(output, "a" * 24)
    receipt = {
        "research_contract": {"task_id": "a" * 24},
        "quality_checks": {"check": {"status": "incomplete", "report_content_sha256": digest}},
        "quality_archives": {anchor["version_id"]: {"anchor": anchor, "check_id": "check"}},
    }
    return SimpleNamespace(store=store), sid, output, receipt, digest


def test_only_matching_aliases_resolve_to_checked_archive(tmp_path):
    service, sid, output, receipt, digest = fixture(tmp_path)
    (output / "报告.html").write_bytes(b"stale-html")
    (output / "copy.docx").write_bytes(b"checked-docx")
    result = report_delivery(service, sid, receipt, digest)
    assert result["status"] == "bound"
    assert "outputs/报告.html" not in result["aliases"]
    assert "outputs/copy.docx" in result["aliases"]
    assert all("report-versions" in f["path"] for f in result["files"])
    assert all(f["sha256"] for f in result["files"])


def test_unchecked_changed_and_tampered_reports_have_no_delivery_links(tmp_path):
    service, sid, output, receipt, digest = fixture(tmp_path)
    assert report_delivery(service, sid, {}, digest)["files"] == []
    (output / "research-report.json").write_text("{}")
    assert report_delivery(service, sid, receipt, digest)["files"] == []


def test_tampered_archive_cannot_supply_links(tmp_path):
    service, sid, output, receipt, digest = fixture(tmp_path)
    anchor = next(iter(receipt["quality_archives"].values()))["anchor"]
    item = next(f for f in anchor["files"] if f["name"].endswith(".html"))
    path = output / anchor["directory"] / item["stored_name"]
    path.chmod(0o600)
    path.write_bytes(b"changed")
    assert report_delivery(service, sid, receipt, digest)["files"] == []


def test_version_list_includes_current_and_unbound_invalid_previous_draft(tmp_path):
    service, sid, output, receipt, _digest = fixture(tmp_path)
    old = next(iter(receipt["quality_archives"].values()))["anchor"]
    receipt["quality_archives"] = {}
    receipt["quality_checks"]["check"]["status"] = "invalid"
    current = json.loads((output / "research-report.json").read_text())
    current["title"] = "修订报告"
    (output / "research-report.json").write_text(json.dumps(current))
    new_digest = hashlib.sha256((output / "research-report.json").read_bytes()).hexdigest()
    new = archive_report_version(output, "a" * 24)
    receipt["quality_checks"]["new"] = {"status": "incomplete", "report_content_sha256": new_digest}
    receipt["quality_archives"][new["version_id"]] = {"anchor": new, "check_id": "new"}
    service.store.data["receipts"][sid + ":turn"] = receipt
    service.store.files(sid)
    versions = quality_versions(service, sid)
    assert len(versions) == 2
    prior = next(v for v in versions if v["version_id"] == old["version_id"])
    assert prior["quality_binding"] == "unbound" and not prior["is_current"]
    assert prior["quality"]["status"] == "invalid"
    assert "report_version_quality_unbound" in prior["quality"]["issues"]
    assert next(v for v in versions if v["is_current"])["quality"]["status"] == "incomplete"


def test_old_alias_volume_does_not_hide_verified_current_archive(tmp_path):
    service, sid, output, receipt, digest = fixture(tmp_path)
    for i in range(70):
        (output / f"old-{i}.html").write_text("old")
    result = report_delivery(service, sid, receipt, digest)
    assert result["status"] == "bound"
    assert all(result["aliases"][f["url"]] == f["url"] for f in result["files"])


def test_removed_optional_alias_does_not_hide_checked_files(tmp_path):
    service, sid, output, receipt, digest = fixture(tmp_path)
    stale = output / "removed.html"
    stale.write_text("old")
    service.store.files(sid)
    stale.unlink()
    assert report_delivery(service, sid, receipt, digest)["status"] == "bound"


def test_current_archive_is_not_limited_by_history_display_window(tmp_path, monkeypatch):
    from app.research_web import research_quality_service

    service, sid, _output, receipt, digest = fixture(tmp_path)
    # The history API may legally omit the current version from its 20-row page.
    monkeypatch.setattr(research_quality_service, "list_report_versions", lambda *a: [])
    assert report_delivery(service, sid, receipt, digest)["status"] == "bound"


# The subject of the approved report and the actor reading its evidence are distinct.
REPORT = Report("account", "run", "a" * 64, "b" * 64)
OLD = Source("datahub", "margin", "v1")
OTHER = Source("datahub", "price", "v1")
PROOF = CorrectionEvidence(
    report=REPORT,
    actor_id="reviewer",
    correction_id="event",
    corrected=OLD,
    citations=(Citation("table", OTHER, ()),),
    evidence_id="snapshot",
    authorized=True,
    complete=True,
)


def _resolve(proof):
    def load(actor, report, correction):
        assert (actor, report, correction) == ("reviewer", REPORT, "event")
        return proof

    return CorrectionResolver("reviewer", load).resolve(REPORT, "event")


def test_direct_and_derived_corrections_identify_the_approved_citations():
    direct = Citation("table", OLD, ())
    derived = Citation("forecast", OTHER, (OLD,))
    for citations, reason in [
        ((direct,), "direct_reference"),
        ((derived,), "derived_reference"),
        ((derived, direct), "direct_and_derived"),
    ]:
        impact = _resolve(replace(PROOF, citations=citations))
        assert (impact.result, impact.reason, impact.complete) == ("hit", reason, True)
        assert impact.citation_ids == tuple(c.citation_id for c in citations)
        assert (impact.report, impact.correction_id, impact.evidence_id) == (
            REPORT,
            "event",
            "snapshot",
        )
        assert (impact.source_kind, impact.source_id, impact.old_version) == (
            "datahub",
            "margin",
            "v1",
        )


def test_exclusion_needs_positive_coverage_and_preserves_dispute():
    for source in (OTHER, replace(OLD, source_version="v2"), replace(OLD, source_kind="other")):
        impact = _resolve(replace(PROOF, citations=(Citation("table", source, ()),), disputed=True))
        assert impact.result == "excluded" and impact.complete and impact.disputed
        assert impact.reason == "no_matching_reference" and impact.citation_ids == ("table",)


def test_filtered_empty_or_incomplete_lineage_never_proves_exclusion():
    for proof in (
        None,
        replace(PROOF, citations=()),
        replace(PROOF, complete=False),
        replace(PROOF, citations=PROOF.citations * 2),
        replace(PROOF, citations=(Citation("private", OTHER, None),)),
        replace(PROOF, evidence_id=""),
        replace(PROOF, complete=1),
        replace(PROOF, disputed=None),
    ):
        impact = _resolve(proof)
        assert impact.result == "unknown" and not impact.complete and not impact.citation_ids


def test_missing_source_version_never_excludes_the_same_origin():
    missing = replace(OLD, source_version="")
    for proof in (
        replace(PROOF, corrected=missing),
        replace(PROOF, citations=(Citation("table", missing, ()),)),
        replace(PROOF, citations=(Citation("forecast", OTHER, (missing,)),)),
    ):
        impact = _resolve(proof)
        assert impact.result == "unknown" and not impact.complete and not impact.citation_ids


def test_wrong_actor_subject_version_or_approval_suppresses_evidence():
    for proof in (
        replace(PROOF, actor_id="account"),
        replace(PROOF, report=replace(REPORT, principal_id="other")),
        replace(PROOF, report=replace(REPORT, run_id="other")),
        replace(PROOF, report=replace(REPORT, version_sha256="e" * 64)),
        replace(PROOF, report=replace(REPORT, approval_digest="c" * 64)),
        replace(PROOF, correction_id="other"),
        replace(PROOF, authorized=1),
    ):
        impact = _resolve(proof)
        assert impact == _resolve(None)
        assert not impact.source_id and not impact.evidence_id and not impact.citation_ids


def test_recheck_access_after_revocation_preserves_no_hidden_ids():
    live = replace(PROOF, citations=(Citation("private", OLD, ()),))
    resolver = CorrectionResolver("reviewer", lambda *_: live)
    assert resolver.resolve(REPORT, "event").result == "hit"
    live = replace(live, authorized=False)
    assert resolver.resolve(REPORT, "event") == _resolve(None)


def test_evidence_read_failure_has_no_exception_details_or_stale_decision():
    def unavailable(*args):
        raise PermissionError("private-source")

    assert CorrectionResolver("reviewer", unavailable).resolve(REPORT, "event") == _resolve(None)


def test_incomplete_lineage_does_not_erase_a_known_direct_hit():
    impact = _resolve(replace(PROOF, citations=(Citation("table", OLD, None),)))
    assert impact.result == "hit" and not impact.complete and impact.citation_ids == ("table",)


def test_invalid_approval_never_reads_evidence():
    def unexpected(*args):
        raise AssertionError("missing approval")

    resolver = CorrectionResolver("reviewer", unexpected)
    for report in (replace(REPORT, approval_digest=""), replace(REPORT, version_sha256="invalid")):
        impact = resolver.resolve(report, "event")
        assert impact.result == "unknown" and impact.reason == "invalid_binding"


class TestDeliveryAccess(DeliveryAccessCases):
    """Recheck file grants before serving approved report bytes."""


class TestDeliveryCorrections(DeliveryCorrectionsCases):
    """Keep replacement approvals separate for each recipient."""


class TestDeliveryNotifications(DeliveryNotificationsCases):
    """Preserve matched rules and respect notification preferences."""


class TestDeliveryPresend(DeliveryPresendCases):
    """Validate authorization and retry evidence at delivery time."""


class TestDeliveryTracking(DeliveryTrackingCases):
    """Track each target without disclosing other recipients."""


class TestCorrectionLinks:
    """Controlled PDF link sealing, minor-notice reading, and concurrent revocation."""

    delivery = DeliveryAccessCases.delivery

    @staticmethod
    def _client_for(d, shown):
        from fastapi import FastAPI
        from fastapi.responses import JSONResponse
        from fastapi.testclient import TestClient

        from app.research_web import report_workflow_routes as routes
        from app.research_web.store import StoreError

        app = FastAPI()
        app.include_router(routes.router)
        app.state.research = d.manager.runtime.service
        app.state.delivery_session_valid = lambda *_: True
        app.state.report_principal_resolver = lambda *_: {"principal_id": "reader"}
        app.state.delivery_retention_resolver = d.links.resolve
        app.state.delivery_notice_sequence = lambda req, actor, key: shown.get((actor, key), 0)

        @app.exception_handler(StoreError)
        async def fail(req, e):
            return JSONResponse({"code": e.code}, status_code=e.status)

        return TestClient(app)

    @staticmethod
    def _minor(w, run_id, rev, event, n):
        return w.review_window(
            run_id, rev, event, impact="minor", basis="format", expected_sequence=n
        )

    @staticmethod
    def _consts():
        from tests.research_web.delivery_access_cases import NAME, PDF, RUN, grant

        rev = hashlib.sha256(PDF).hexdigest()
        url = f"/api/research/report-runs/{RUN}/artifacts/{NAME}"
        return NAME, PDF, RUN, grant, rev, url, "X-RWB-Delivery-Link"

    def test_concurrent_read(self, delivery, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor

        from app.research_web.report_workflows import collaboration_acl as acl
        from app.research_web.report_workflows import weekly_quality
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        _, pdf, run_id, grant, rev, url, header = self._consts()
        for change in ("seal", "revoke", "notice"):
            d = delivery
            w = CorrectionWindows(d.manager, lambda *_: "reviewer")
            gid = grant(d)
            key = d.links.issue(run_id, gid, "reader", d.deadline)
            _, seq = w.open_window(run_id, rev, f"first-{change}", basis="changed")
            assert self._minor(w, run_id, rev, f"first-{change}", seq) == ("notice", seq + 1)
            target_seq = seq + 1
            shown = {}
            client = self._client_for(d, shown)
            headers = {header: key}
            assert (
                client.get(f"{url}?shown_sequence={target_seq}", headers=headers).status_code == 403
            )
            shown["reader", key] = target_seq
            assert client.get(url, headers=headers).content == pdf
            original = weekly_quality._read
            completed = []

            def change_state(ch=change, g=gid, ctx=d, win=w, state=shown, done=completed):
                if ch == "revoke":
                    acl.revoke_share_grant(run_id, g, acl.RevokeShareGrantRequest(), ctx.request)
                elif ch == "seal":
                    win.open_window(run_id, rev, f"second-{ch}", basis="changed")
                else:
                    state.clear()
                done.append(ch)

            with ThreadPoolExecutor(max_workers=1) as pool:

                def read(*a, _orig=original, _pool=pool, _fn=change_state, **kw):
                    body = _orig(*a, **kw)
                    _pool.submit(_fn).result(timeout=5)
                    return body

                monkeypatch.setattr(weekly_quality, "_read", read)
                response = client.get(url + "/preview", headers=headers)
                monkeypatch.setattr(weekly_quality, "_read", original)
                assert completed == [change]
                assert response.status_code == 403 and pdf not in response.content
            if change == "seal":
                _, cur = w.review_window(
                    run_id,
                    rev,
                    f"second-{change}",
                    impact="minor",
                    basis="ok",
                    expected_sequence=target_seq + 1,
                )
                assert cur == target_seq + 2

    def test_protected_without_live_link(self, delivery):
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        _, pdf, run_id, grant, rev, url, _ = self._consts()
        d = delivery
        c = d.manager.catalog
        key = d.links.issue(run_id, grant(d), "reader", d.deadline)
        CorrectionWindows(d.manager, lambda *_: "reviewer").open_window(
            run_id, rev, "first", basis="changed"
        )
        with c._exclusive():
            c.data["delivery_links"].pop(key)
            c._save()
        client = self._client_for(d, {})
        for suffix in ("", "/preview", "?preview=true"):
            response = client.get(url + suffix)
            assert response.status_code == 403 and pdf not in response.content

    def test_protected_before_link_issued(self, delivery):
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        _, pdf, run_id, _, rev, url, _ = self._consts()
        d = delivery
        CorrectionWindows(d.manager, lambda *_: "reviewer").open_window(
            run_id, rev, "first", basis="changed"
        )
        client = self._client_for(d, {})
        for suffix in ("", "/preview", "?preview=true"):
            response = client.get(url + suffix)
            assert response.status_code == 403 and pdf not in response.content

    def test_multi_pdf(self, delivery):
        import pytest

        from app.research_web.report_workflows import WorkflowError
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        name, pdf, run_id, grant, rev, url, header = self._consts()
        d = delivery
        c = d.manager.catalog
        w = CorrectionWindows(d.manager, lambda *_: "reviewer")
        second = pdf + b" appendix"
        digest = hashlib.sha256(second).hexdigest()
        d.path.with_name("other.pdf").write_bytes(second)
        with c._exclusive():
            row = c.data["runs"][run_id]
            files = row["artifacts"] + [{"name": "other.pdf", "sha256": digest}]
            row.update(artifacts=files, external_finalization_binding={"artifacts": files})
            c._save()
        key = d.links.issue(run_id, grant(d), "reader", d.deadline)
        other = d.links.issue(run_id, grant(d, filename="other.pdf"), "reader", d.deadline)
        w.open_window(run_id, rev, "first", basis="changed")
        with pytest.raises(WorkflowError):
            d.links.download(other, "reader")
        assert self._minor(w, run_id, rev, "first", 1) == ("notice", 2)
        w.open_window(run_id, digest, "second", basis="changed")
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader", shown_sequence=2)
        assert self._minor(w, run_id, digest, "second", 3) == ("notice", 4)
        client = self._client_for(d, {("reader", key): 4})
        assert client.get(url, headers={header: key}).content == pdf
        assert (
            client.get(url.replace(name, "other.pdf"), headers={header: other}).status_code == 403
        )
        assert d.links.download(other, "reader", shown_sequence=4) == second

    def test_changed_finalization(self, delivery):
        import pytest

        from app.research_web.report_workflows import WorkflowError
        from app.research_web.report_workflows.delivery_window import (
            CorrectionWindows,
            window_state,
        )

        name, pdf, run_id, grant, rev, _, _ = self._consts()
        d = delivery
        c = d.manager.catalog
        key = d.links.issue(run_id, grant(d), "reader", d.deadline)
        w = CorrectionWindows(d.manager, lambda *_: "reviewer")
        w.open_window(run_id, rev, "first", basis="changed")
        self._minor(w, run_id, rev, "first", 1)
        data = pdf + b"changed"
        d.path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        with c._exclusive():
            files = [{"name": name, "sha256": digest}]
            c.data["runs"][run_id].update(
                artifacts=files,
                external_finalization_binding={"artifacts": files, "approval": "changed"},
            )
            c._save()
            assert window_state(c, run_id, digest) == ("sealed", 2)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader", shown_sequence=2)
        with pytest.raises(WorkflowError):
            d.links.issue(run_id, grant(d), "reader", d.deadline)

    def test_new_run(self, delivery):
        from copy import deepcopy

        from app.research_web.report_workflows import collaboration_acl as acl
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        name, pdf, run_id, grant, rev, url, header = self._consts()
        d = delivery
        c = d.manager.catalog
        new = "b" * 32
        data = pdf + b" changed"
        f = c.root / "runs" / new / "outputs" / name
        f.parent.mkdir(parents=True)
        f.write_bytes(data)
        with c._exclusive():
            row = deepcopy(c.data["runs"][run_id])
            files = [{"name": name, "sha256": hashlib.sha256(data).hexdigest()}]
            row.update(
                id=new,
                revision_of=run_id,
                editor={"source": run_id},
                trigger="correction_revision",
                artifacts=files,
                external_finalization_binding={"artifacts": files},
            )
            c.data["runs"][new] = row
            c._save()
        gid = grant(d)
        old = d.links.issue(run_id, gid, "reader", d.deadline)
        CorrectionWindows(d.manager, lambda *_: "reviewer").open_window(
            run_id, rev, "first", basis="changed"
        )
        body = acl.CreateShareGrantRequest(
            principal_type="user",
            principal_id="reader",
            filename=name,
            actions=["read", "download"],
        )
        fresh = d.links.issue(
            new, acl.create_share_grant(new, body, d.request)["grant"]["id"], "reader", d.deadline
        )
        client = self._client_for(d, {})
        new_url = url.replace(run_id, new)
        assert client.get(new_url, headers={header: old}).status_code == 403
        assert client.get(url, headers={header: fresh}).status_code == 403
        acl.revoke_share_grant(run_id, gid, acl.RevokeShareGrantRequest(), d.request)
        assert client.get(new_url, headers={header: fresh}).content == data
        assert client.get(url, headers={header: old}).status_code == 403

    def test_http_revoke_same_loop(self, delivery, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from app.research_web.report_workflows import weekly_quality

        _, pdf, run_id, grant, _, url, header = self._consts()
        for suffix in ("", "/preview"):
            d = delivery
            gid = grant(d)
            key = d.links.issue(run_id, gid, "reader", d.deadline)
            started = Event()
            committed = Event()
            original = weekly_quality._read

            def read(*args, _orig=original, _started=started, _committed=committed, **kwargs):
                data = _orig(*args, **kwargs)
                _started.set()
                assert _committed.wait(4), "revoke request delayed by PDF read"
                return data

            monkeypatch.setattr(weekly_quality, "_read", read)
            with self._client_for(d, {}) as client, ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(client.get, url + suffix, headers={header: key})
                assert started.wait(4)
                try:
                    response = client.post(
                        f"/api/research/report-runs/{run_id}/shares/{gid}/revoke", json={}
                    )
                    assert (
                        response.status_code == 200
                        and response.json()["grant"]["status"] == "revoked"
                    )
                finally:
                    committed.set()
                result = pending.result(timeout=5)
                monkeypatch.setattr(weekly_quality, "_read", original)
                assert result.status_code == 403 and pdf not in result.content

    def test_no_window_reissue(self, delivery):
        import pytest

        from app.research_web.report_workflows import WorkflowError
        from app.research_web.report_workflows.delivery_window import window_state

        name, pdf, run_id, grant, _, _, _ = self._consts()
        d = delivery
        key = d.links.issue(run_id, grant(d), "reader", d.deadline)
        c = d.manager.catalog
        data = pdf + b" updated"
        d.path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        with c._exclusive():
            c.data["delivery_links"].pop(key)
            files = [{"name": name, "sha256": digest}]
            c.data["runs"][run_id].update(
                artifacts=files,
                external_finalization_binding={"artifacts": files, "approval": "new"},
            )
            c._save()
        gid = grant(d)
        with pytest.raises(WorkflowError):
            d.links.issue(run_id, gid, "reader", d.deadline)
        with c._exclusive():
            assert window_state(c, run_id, digest) == ("sealed", 0)

    def test_notice_session(self, delivery):
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        _, pdf, run_id, grant, rev, url, header = self._consts()
        d = delivery
        key = d.links.issue(run_id, grant(d), "reader", d.deadline)
        w = CorrectionWindows(d.manager, lambda *_: "reviewer")
        w.open_window(run_id, rev, "first", basis="changed")
        self._minor(w, run_id, rev, "first", 1)
        client = self._client_for(d, {})
        session = ["one"]
        shown = {("one", "reader", key): 2}
        client.app.state.delivery_notice_sequence = lambda req, actor, k: shown.get(
            (session[0], actor, k), 0
        )
        assert client.get(url, headers={header: key}).content == pdf
        session[0] = "two"
        assert client.get(url, headers={header: key}).status_code == 403


def test_report_run_delivery_lifecycle_wired_routes_non_dispatching(tmp_path):
    import hashlib
    import json
    import time
    from contextlib import nullcontext
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from app.research_web.report_workflow_routes import router as report_workflow_router
    from app.research_web.report_workflows.models import WorkflowError
    from app.research_web.store import Store

    app = FastAPI()
    run_id = "run_2026_w1"
    run_dir = tmp_path / "runs" / run_id
    (run_dir / "outputs").mkdir(parents=True)
    pdf_bytes = b"%PDF-1.7\n1 0 obj<<>>endobj\n%%EOF\n"
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    (run_dir / "outputs" / "client.pdf").write_bytes(pdf_bytes)

    plan_target = {
        "id": "tgt_client",
        "channel": "email",
        "content_profile": "customer_final_pdf",
        "version_mode": "pinned_version",
        "formats": ["pdf"],
        "require_finalized": True,
        "expires_at": time.time() + 3600,
    }
    scope_digest = hashlib.sha256(
        json.dumps(plan_target, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    binding = {"artifacts": [{"name": "client.pdf", "sha256": pdf_sha}]}
    approval_digest = hashlib.sha256(
        json.dumps(binding, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()
    event = {
        "event_id": "automation-event-exec_1",
        "attachments": [{"name": "client.pdf", "sha256": pdf_sha}],
    }
    event_sha = hashlib.sha256(
        json.dumps(
            event, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()
    run_record = {
        "id": run_id,
        "workflow_id": "wf_weekly",
        "status": "completed",
        "finalization_status": "finalized",
        "execution_mode": "native",
        "execution_purpose": "formal",
        "session_id": "sess_1",
        "finalization_binding": binding,
        "artifacts": [{"name": "client.pdf", "sha256": pdf_sha}],
    }
    catalog = SimpleNamespace(
        data={"runs": {run_id: run_record}, "correction_windows": {}},
        root=tmp_path / "catalog",
        _exclusive=nullcontext,
        run_path=lambda rid: tmp_path / "runs" / rid,
    )
    manager = SimpleNamespace(catalog=catalog, require_weekly_owner=lambda: {"id": "owner"})
    app.state.research = SimpleNamespace(
        store=Store(tmp_path / "store"), service_only=False, report_workflows=manager
    )

    @app.exception_handler(WorkflowError)
    async def _wf_err(_request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    app.include_router(report_workflow_router)
    client = TestClient(app)

    scope = {
        "account": "acct_1",
        "execution_id": "exec_1",
        "target_id": "tgt_client",
        "channel_id": "ch_email",
        "revision": "rev_1",
        "members": ["client@example.com"],
        "sources": {"wind": "allow"},
        "license_digest": "a" * 64,
        "event_sha256": event_sha,
        "required": "delivered",
        "expires_at": plan_target["expires_at"],
        "manifest": {
            "principal": "owner",
            "run_id": run_id,
            "period": "2026-W01",
            "finalized": True,
            "approved_at": time.time() - 10,
            "scope_digest": scope_digest,
            "approval_digest": approval_digest,
            "files": [{"name": "client.pdf", "sha256": pdf_sha}],
        },
    }
    execution = {
        "id": "exec_1",
        "report_run_id": run_id,
        "research_status": "completed",
        "delivery_event_sha256": event_sha,
        "delivery_targets": {
            "ch_email": {
                "account": "acct_1",
                "target_id": "tgt_client",
                "revision": "rev_1",
                "status": "pending",
                "attempts": [],
            }
        },
    }

    now = time.time()
    approve_resp = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/tracking",
        json={"mode": "approve", "scope": scope, "now": now},
    )
    assert approve_resp.status_code == 200, approve_resp.text
    approval = approve_resp.json()["approval"]
    assert approve_resp.json()["dispatched"] is False

    presend_ok = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/presend-verify",
        json={
            "filename": "client.pdf",
            "approval": approval,
            "scope": scope,
            "execution": execution,
            "event": event,
            "plan_target": plan_target,
        },
    )
    assert presend_ok.status_code == 200, presend_ok.text
    assert presend_ok.json()["state"] == "ready"
    assert presend_ok.json()["ready"] is True
    assert presend_ok.json()["bytes_verified"] is True
    assert presend_ok.json()["sha256"] == pdf_sha
    assert presend_ok.json()["dispatched"] is False

    (run_dir / "outputs" / "client.pdf").write_bytes(b"%PDF-1.7\ntampered\n%%EOF\n")
    presend_tampered = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/presend-verify",
        json={
            "filename": "client.pdf",
            "approval": approval,
            "scope": scope,
            "execution": execution,
            "event": event,
            "plan_target": plan_target,
        },
    )
    assert presend_tampered.status_code == 200, presend_tampered.text
    assert presend_tampered.json()["state"] == "blocked"
    assert presend_tampered.json()["ready"] is False

    corr_resp = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/correction-plan",
        json={
            "before": {
                "account": "acct_1",
                "workflow": "wf_weekly",
                "period": "2026-W01",
                "run_id": run_id,
                "approval_digest": "1" * 64,
                "blocks": {"summary": "2" * 64, "old_chart": "3" * 64},
                "original": "available",
            },
            "after": {
                "account": "acct_1",
                "workflow": "wf_weekly",
                "period": "2026-W01",
                "run_id": "run_2026_w1_rev2",
                "approval_digest": "4" * 64,
                "blocks": {"summary": "5" * 64, "new_table": "6" * 64},
                "original": "available",
            },
            "history": [
                {
                    "account": "acct_1",
                    "target_id": "tgt_client",
                    "run_id": run_id,
                    "approval_digest": "1" * 64,
                    "medium": "attachment",
                    "evidence": "delivered",
                }
            ],
            "decisions": {},
        },
    )
    assert corr_resp.status_code == 200, corr_resp.text
    cdata = corr_resp.json()
    assert cdata["added"] == ["new_table"]
    assert cdata["removed"] == ["old_chart"]
    assert cdata["changed"] == ["summary"]
    assert cdata["outstanding"] == ["tgt_client"]
    assert cdata["dispatched"] is False

    notif_batch = {
        "account": "acct_1",
        "recipient": "owner",
        "scope_digest": "b" * 64,
        "window_id": "win_1",
        "quiet": False,
        "channels": {"feishu": "failed_before_send", "email": "available"},
        "preferences": {
            "weekly_report": {
                "urgent": {"mode": "immediate", "primary": "feishu", "fallback": "email"}
            }
        },
        "matches": [
            {
                "event_id": "evt_1",
                "revision": "rev_1",
                "topic": "weekly_report",
                "urgency": "urgent",
                "rule_id": "r1",
                "task_id": "t1",
                "status": "ready",
            },
        ],
    }
    run_notif = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/notifications/summary",
        json={"batch": notif_batch},
    )
    assert run_notif.status_code == 200, run_notif.text
    assert run_notif.json()["count"] == 1
    assert run_notif.json()["dispatched"] is False
