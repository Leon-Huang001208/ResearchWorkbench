import hashlib
import time
from types import SimpleNamespace

import pytest

from app.research_web.report_workflows import (
    ReportWorkflowService,
    WorkflowError,
)
from app.research_web.report_workflows import collaboration_acl as acl
from app.research_web.report_workflows.delivery_access import DeliveryLinks, Retention
from app.research_web.report_workflows.external_harness import ExternalHarnessCoordinator
from app.research_web.report_workflows.runtime import ReportWorkflowRuntime
from app.research_web.store import Store

RUN = "a" * 32
PDF = b"%PDF-1.7\ntest fixture"
NAME = "approved.pdf"


def grant(d, **changes):
    fields = {
        "principal_type": "user",
        "principal_id": "reader",
        "filename": NAME,
        "actions": ["read", "download"],
    }
    body = acl.CreateShareGrantRequest(**{**fields, **changes})
    return acl.create_share_grant(RUN, body, d.request)["grant"]["id"]


class DeliveryAccessCases:
    @pytest.fixture
    def delivery(self, tmp_path):
        catalog = ReportWorkflowService(tmp_path)
        service = SimpleNamespace()
        runtime = ReportWorkflowRuntime(service, catalog, None)
        manager = SimpleNamespace(
            catalog=catalog,
            runtime=runtime,
            harness=ExternalHarnessCoordinator(service, catalog, runtime),
        )
        service.report_workflows = manager
        request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(research=service)))
        directory = catalog.root / "runs" / RUN / "outputs"
        directory.mkdir(parents=True)
        (directory / NAME).write_bytes(PDF)
        artifact = {"name": NAME, "sha256": hashlib.sha256(PDF).hexdigest()}
        with catalog._exclusive():
            catalog.data["runs"][RUN] = {
                "id": RUN,
                "workflow_id": "weekly",
                "execution_mode": "external_harness",
                "status": "completed",
                "finalization_status": "finalized",
                "artifacts": [artifact],
                "external_finalization_binding": {"artifacts": [artifact]},
            }
            catalog._save()
        deadline = time.time() + 3600
        policy = {"current": Retention(original=deadline)}
        links = DeliveryLinks(manager, lambda *_: policy["current"])
        return SimpleNamespace(
            manager=manager,
            request=request,
            links=links,
            policy=policy,
            deadline=deadline,
            path=directory / NAME,
        )

    def test_revoked_link_stays_closed_after_new_grant(self, delivery):
        d = delivery
        original = grant(d)
        key = d.links.issue(RUN, original, "reader", d.deadline)
        assert d.links.download(key, "reader") == PDF
        with pytest.raises(WorkflowError):
            d.links.download(key, "another")
        acl.revoke_share_grant(RUN, original, acl.RevokeShareGrantRequest(), d.request)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")
        fresh = d.links.issue(RUN, grant(d), "reader", d.deadline)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")
        assert d.links.download(fresh, "reader") == PDF

    @pytest.mark.parametrize(
        "change",
        [
            {"actions": ["read"]},
            {"principal_type": "group"},
            {"version_mode": "subscribe_future"},
            {"resource_scope": "section"},
            {"section_ref": "heading"},
            {"filename": "other.pdf"},
        ],
    )
    def test_only_exact_pdf_grant(self, delivery, change):
        d = delivery
        with pytest.raises(WorkflowError):
            d.links.issue(RUN, grant(d, **change), "reader", d.deadline)

    def test_expiry_and_source_recheck(self, delivery, monkeypatch):
        d = delivery
        key = d.links.issue(RUN, grant(d), "reader", d.deadline - 1)
        d.policy["current"] = Retention(audit=d.deadline)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")
        d.policy["current"] = Retention(original=d.deadline)
        monkeypatch.setattr(time, "time", lambda: d.deadline - 1)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")

    def test_modified_original_or_unbound_file(self, delivery):
        d = delivery
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        d.path.write_bytes(b"%PDF-changed")
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")
        d.path.write_bytes(PDF)
        with d.manager.catalog._exclusive():
            d.manager.catalog.data["runs"][RUN]["external_finalization_binding"]["artifacts"] = []
            d.manager.catalog._save()
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")

    def test_layer_expiry_never_extends_original_permission(self):
        initial = Retention(original=10, summary=20, audit=30)
        live = Retention(original=40, summary=15, audit=30)
        assert initial.visible(live, 10) == {"summary", "audit"}
        assert initial.visible(live, 15) == {"audit"}
        assert not initial.visible(live, 30)
        assert not initial.visible(Retention(), 1)
        assert not initial.visible(live, float("nan"))

    def test_failed_registration_rolls_back(self, delivery, monkeypatch):
        d = delivery
        grant_id = grant(d)

        def fail():
            raise OSError("fixture")

        monkeypatch.setattr(d.manager.catalog, "_save", fail)
        with pytest.raises(OSError):
            d.links.issue(RUN, grant_id, "reader", d.deadline)
        assert not d.manager.catalog.data.get("delivery_links")

    def test_link_is_local_to_account_catalog(self, delivery, tmp_path):
        d = delivery
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        other = SimpleNamespace(catalog=ReportWorkflowService(tmp_path / "other"))
        with pytest.raises(WorkflowError):
            DeliveryLinks(other, d.links.resolve).download(key, "reader")

    def test_permission_lost_during_read_returns_no_bytes(self, delivery):
        d = delivery
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        policies = iter([d.policy["current"], Retention()])
        links = DeliveryLinks(d.manager, lambda *_: next(policies))
        with pytest.raises(WorkflowError):
            links.download(key, "reader")
        assert next(policies, None) is None

    def test_external_verifier_required(self, delivery):
        d = delivery
        original = grant(d)
        key = d.links.issue(RUN, original, "reader", d.deadline)
        d.manager.harness = None
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")
        with pytest.raises(WorkflowError):
            d.links.issue(RUN, original, "reader", d.deadline)

    @pytest.mark.parametrize("directory", [True, False])
    def test_reject_symlink_even_with_identical_content(self, delivery, directory):
        d = delivery
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        path = d.path.parent if directory else d.path
        moved = path.rename(path.with_name("moved"))
        path.symlink_to(moved, target_is_directory=directory)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")

    def test_native_weekly_uses_bound_session(self, delivery, tmp_path, monkeypatch):
        d = delivery
        sid = "b" * 36
        store = Store(tmp_path)
        store.data["sessions"][sid] = {}
        d.manager.runtime.service.store = store
        outputs = store.directory(sid) / "outputs"
        outputs.mkdir(parents=True)
        original = d.path.rename(outputs / NAME)
        with d.manager.catalog._exclusive():
            row = d.manager.catalog.data["runs"][RUN]
            binding = row.pop("external_finalization_binding")
            row.update(execution_mode="native", session_id=sid, finalization_binding=binding)
            d.manager.catalog._save()
        monkeypatch.setattr(
            "app.research_web.report_workflows.runtime.finalization_binding",
            lambda service, session: binding,
        )
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        assert d.links.download(key, "reader") == PDF
        original.write_bytes(b"%PDF-changed")
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")
        original.write_bytes(PDF)
        with d.manager.catalog._exclusive():
            d.manager.catalog.data["runs"][RUN]["session_id"] = "c" * 36
            d.manager.catalog._save()
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")

    def test_owner_cannot_use_grant_revoked_in_last_resolve(self, delivery):
        d = delivery
        owner = "owner_default"
        original = grant(d, principal_id=owner)
        key = d.links.issue(RUN, original, owner, d.deadline)
        calls = []

        def resolve(*args):
            calls.append(args)
            if len(calls) == 2:
                acl.revoke_share_grant(RUN, original, acl.RevokeShareGrantRequest(), d.request)
            return d.policy["current"]

        with pytest.raises(WorkflowError):
            DeliveryLinks(d.manager, resolve).download(key, owner)
        assert len(calls) == 2

    def test_initial_retention_snapshot_survives_reused_resolver(self, delivery, monkeypatch):
        d = delivery
        cutoff = d.deadline - 60
        policy = Retention(original=cutoff)
        deadlines = iter([cutoff, d.deadline, d.deadline, d.deadline])

        def resolve(*_):
            policy.original = next(deadlines)
            return policy

        links = DeliveryLinks(d.manager, resolve)
        key = links.issue(RUN, grant(d), "reader", d.deadline)
        monkeypatch.setattr(time, "time", lambda: cutoff)
        with pytest.raises(WorkflowError):
            links.download(key, "reader")

    @pytest.mark.parametrize("impact", ["core_numbers", "conclusion", "unknown"])
    def test_window_requires_all_events_minor_and_current_notice(self, delivery, impact):
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        d = delivery
        gid = grant(d)
        key = d.links.issue(RUN, gid, "reader", d.deadline)
        assert d.links.notice(key, "reader") == ("", 0)
        assert d.links.download(key, "reader") == PDF
        windows = CorrectionWindows(d.manager, lambda *args: "reviewer")
        rev = hashlib.sha256(PDF).hexdigest()
        args = (RUN, rev, "event-a")
        assert windows.open_window(*args, basis="来源更正") == ("sealed", 1)
        assert windows.open_window(*args, basis="来源更正") == ("sealed", 1)
        assert windows.review_window(
            *args, impact=impact, basis="核查原始表格", expected_sequence=1
        ) == ("sealed", 2)
        with pytest.raises(WorkflowError):
            d.links.issue(RUN, gid, "reader", d.deadline)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader", shown_sequence=2)
        assert windows.review_window(
            *args, impact="minor", basis="仅排版", expected_sequence=2
        ) == (
            "notice",
            3,
        )
        notice, sequence = d.links.notice(key, "reader")
        assert "轻微" in notice and sequence == 3
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")
        assert d.links.download(key, "reader", shown_sequence=sequence) == PDF
        windows.open_window(RUN, rev, "event-b", basis="另一项来源更正")
        with pytest.raises(WorkflowError):
            windows.review_window(*args, impact="minor", basis="过时操作", expected_sequence=3)
        assert windows.review_window(*args, impact="minor", basis="复查", expected_sequence=4) == (
            "sealed",
            5,
        )
        windows.review_window(
            RUN, rev, "event-b", impact="minor", basis="仅标题", expected_sequence=5
        )
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader", shown_sequence=sequence)
        assert d.links.download(key, "reader", shown_sequence=6) == PDF
        history = d.manager.catalog.data["delivery_windows"][f"{RUN}:{rev}"]
        assert history[1]["impact"] == impact and history[1]["basis"] == "核查原始表格"
        assert all(r["actor_id"] == "reviewer" and r["at"] > 0 for r in history)
        acl.revoke_share_grant(RUN, gid, acl.RevokeShareGrantRequest(), d.request)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader", shown_sequence=6)

    def test_window_save_failure_keeps_seal(self, delivery, monkeypatch):
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        d = delivery
        args = (RUN, hashlib.sha256(PDF).hexdigest(), "event")
        windows = CorrectionWindows(d.manager, lambda *args: "reviewer")
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        windows.open_window(*args, basis="待核实")
        for actor, basis in [(None, "有依据"), ("reviewer", " ")]:
            with pytest.raises(WorkflowError):
                CorrectionWindows(d.manager, lambda *_, actor=actor: actor).review_window(
                    *args, impact="minor", basis=basis, expected_sequence=1
                )

        def fail():
            raise OSError("fixture")

        monkeypatch.setattr(d.manager.catalog, "_save", fail)
        with pytest.raises(OSError):
            windows.review_window(*args, impact="minor", basis="文字", expected_sequence=1)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")

    def test_window_opens_during_final_source_check(self, delivery):
        from app.research_web.report_workflows.delivery_window import CorrectionWindows

        d = delivery
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        calls = []

        def resolve(*args):
            calls.append(args)
            if len(calls) == 2:
                windows = CorrectionWindows(d.manager, lambda *_: "reviewer")
                windows.open_window(RUN, hashlib.sha256(PDF).hexdigest(), "event", basis="更正")
            return d.policy["current"]

        with pytest.raises(WorkflowError):
            DeliveryLinks(d.manager, resolve).download(key, "reader")
        assert len(calls) == 2

    def test_issue_rejects_matching_digest_without_pdf_header(self, delivery):
        d = delivery
        bad = b"document without PDF header"
        d.path.write_bytes(bad)
        with d.manager.catalog._exclusive():
            row = d.manager.catalog.data["runs"][RUN]
            for source in (row, row["external_finalization_binding"]):
                source["artifacts"][0]["sha256"] = hashlib.sha256(bad).hexdigest()
            d.manager.catalog._save()
        with pytest.raises(WorkflowError):
            d.links.issue(RUN, grant(d), "reader", d.deadline)
        assert not d.manager.catalog.data.get("delivery_links")

    def test_link_rejects_replaced_file_even_with_identical_bytes(self, delivery):
        d = delivery
        key = d.links.issue(RUN, grant(d), "reader", d.deadline)
        replacement = d.path.with_suffix(".new")
        replacement.write_bytes(PDF)
        replacement.replace(d.path)
        with pytest.raises(WorkflowError):
            d.links.download(key, "reader")

    @pytest.mark.parametrize("phase", ["issue", "download"])
    @pytest.mark.parametrize("change", ["revoke", "seal"])
    def test_link_rechecks_concurrent_change(self, delivery, monkeypatch, phase, change):
        from concurrent.futures import ThreadPoolExecutor

        from app.research_web.report_workflows import delivery_window, weekly_quality

        d = delivery
        gid = grant(d)
        key = d.links.issue(RUN, gid, "reader", d.deadline) if phase == "download" else None
        original = weekly_quality._read
        completed = []

        def update():
            if change == "revoke":
                acl.revoke_share_grant(RUN, gid, acl.RevokeShareGrantRequest(), d.request)
            else:
                delivery_window.CorrectionWindows(d.manager, lambda *_: "reviewer").open_window(
                    RUN, hashlib.sha256(PDF).hexdigest(), "event", basis="原文更正"
                )
            completed.append(change)

        with ThreadPoolExecutor(max_workers=1) as executor:

            def read(*args, **kwargs):
                data = original(*args, **kwargs)
                executor.submit(update).result(timeout=5)
                return data

            monkeypatch.setattr(weekly_quality, "_read", read)
            with pytest.raises(WorkflowError):
                if key is None:
                    d.links.issue(RUN, gid, "reader", d.deadline)
                else:
                    d.links.download(key, "reader")
            assert completed == [change]
