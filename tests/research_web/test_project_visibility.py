import hashlib
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.research_web.claw_projects import ClawProjects
from app.research_web.store import Store, StoreError


@pytest.fixture
def workspace(tmp_path):
    store = Store(tmp_path)
    research = SimpleNamespace(
        store=store,
        service_only=False,
        datahub=SimpleNamespace(summaries=lambda sid: [{"id": sid}]),
    )
    return ClawProjects(research)


def test_visibility_is_rechecked_before_collecting_titles_and_files(workspace, monkeypatch):
    store = workspace.store
    hidden = store.create("claw", "受限标题")["id"]
    visible = store.create("claw", "公开标题")["id"]
    (store.directory(hidden) / "outputs" / "private.md").write_text("受限资料")
    assert len(workspace.detail("default")["sessions"]) == 2
    store.session(hidden)["scenario_handoff_id"] = str(uuid4())
    files = store.files

    def visible_only(sid):
        assert sid == visible
        return files(sid)

    monkeypatch.setattr(store, "files", visible_only)
    detail = workspace.detail("default")
    assert [s["title"] for s in detail["sessions"]] == ["公开标题"]
    assert detail["files"] == []
    assert [d["session_id"] for d in detail["datasets"]] == [visible]
    assert workspace.list()["items"][0]["session_count"] == 1
    assert not store.data.get("claw_projects")


@pytest.mark.parametrize("revoked", ["source", "target"])
def test_reference_requires_both_current_grants(workspace, revoked):
    store = workspace.store
    source = store.create("claw", "来源")["id"]
    target = store.create("claw", "目标")["id"]
    (store.directory(source) / "outputs" / "private.md").write_bytes(b"private")
    file_id = store.files(source)[0]["id"]
    store.session(source if revoked == "source" else target)["scenario_handoff_id"] = str(uuid4())
    with pytest.raises(StoreError) as error:
        workspace.reference(target, source, file_id, hashlib.sha256(b"private").hexdigest())
    assert error.value.code == "scenario_handoff_unready"
    assert not store.files(target)


def test_hidden_origin_cannot_be_copied_again(workspace):
    store = workspace.store
    origin, middle, target = [
        store.create("claw", title)["id"] for title in ("来源", "中转", "目标")
    ]
    (store.directory(origin) / "outputs" / "private.md").write_bytes(b"private")
    item = workspace.detail("default")["files"][0]
    copy = workspace.reference(middle, origin, item["id"], item["sha256"])
    store.session(origin)["scenario_handoff_id"] = str(uuid4())
    assert not workspace.detail("default")["files"]
    with pytest.raises(StoreError):
        workspace.reference(target, middle, copy["id"], item["sha256"])
    assert not store.files(target)


def test_project_storage_failure_is_not_an_empty_list(workspace, monkeypatch):
    workspace.store.create("claw", "研究")

    def failed(*args, **kwargs):
        raise StoreError("存储不可用", "storage_unavailable", 503)

    monkeypatch.setattr(workspace.store, "session", failed)
    with pytest.raises(StoreError) as error:
        workspace.list()
    assert error.value.status == 503


def test_cycle_does_not_hide_other_files(workspace):
    store = workspace.store
    origin, middle = [store.create("claw", title)["id"] for title in ("来源", "中转")]
    (store.directory(origin) / "outputs" / "sample.md").write_bytes(b"sample")
    item = workspace.detail("default")["files"][0]
    ref = workspace.reference(middle, origin, item["id"], item["sha256"])
    store.session(middle)["file_references"][ref["id"]].update(
        source_session_id=middle, source_file_id=ref["id"]
    )
    assert workspace.detail("default")["files"] == [item]
