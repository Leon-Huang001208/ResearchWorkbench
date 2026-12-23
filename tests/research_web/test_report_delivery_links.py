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
