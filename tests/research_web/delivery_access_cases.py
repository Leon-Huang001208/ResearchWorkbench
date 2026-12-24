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
