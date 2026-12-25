"""Persistent navigation remains independent of research execution and mode."""

import asyncio
import copy
import hashlib
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.research_web.claw_projects import ClawProjects
from app.research_web.navigation import (
    OPTIONAL_WORKSPACE_ROUTES,
    Navigation,
    purge_revoked_references,
    resolve_startup_route,
)
from app.research_web.store import Store, StoreError


@pytest.fixture
def research(tmp_path):
    return SimpleNamespace(store=Store(tmp_path), datahub=SimpleNamespace(summaries=lambda _: []))


def test_independent_projects_membership_moves_and_legacy_key(research):
    claw, fingpt = ClawProjects(research), ClawProjects(research, "fingpt")
    first, second = claw.create("Claw"), fingpt.create("FinGPT")
    session = research.store.create("fingpt", "研究")
    fingpt.move(session["id"], second["id"])
    assert fingpt.detail(second["id"])["sessions"][0]["mode"] == "fingpt"
    assert not claw.members("default")
    assert research.store.data["claw_projects"][first["id"]] == first
    assert Store(research.store.root).data["fingpt_projects"][second["id"]] == second
    with pytest.raises(StoreError):
        fingpt.move(session["id"], first["id"])
    with pytest.raises(StoreError, match="相同"):
        claw.move(session["id"], first["id"])
    with pytest.raises(StoreError) as error:
        claw.reference(session["id"], session["id"], "a" * 24, "b" * 64)
    assert error.value.code == "reference_project_mismatch"


@pytest.mark.parametrize("operation", ["get", "pin", "move"])
@pytest.mark.parametrize("mode", ["claw", "fingpt"])
def test_revoked_session_navigation_and_move(research, mode, operation):
    import asyncio
    import hashlib
    import json
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.research_web.claw_routes import router

    store = research.store
    research.service_only = False
    research.lock = asyncio.Lock()
    notifications = []
    research.notify = lambda: notifications.append(True)
    destination = ClawProjects(research, mode).create("目标")["id"]
    sid = store.create(mode, "受限研究")["id"]
    other = store.create(mode, "公开研究")["id"]
    handoff = str(uuid4())
    context = {"source_scope": ["uploads"], "references": [], "scenario": {"contract": {}}}
    raw = json.dumps({"context": context}).encode()
    path = store.directory(sid) / "inputs" / "context.json"
    path.write_bytes(raw)
    store.session(sid).update(scenario_handoff_id=handoff, source_scope=["uploads"])
    store.data["handoffs"][handoff] = {
        "state": "prepared",
        "session_id": sid,
        "scenario_context": context,
        "copied": [],
        "context_file": {"path": "inputs/context.json", "sha256": hashlib.sha256(raw).hexdigest()},
    }
    pins = [{"kind": "session", "id": key} for key in (sid, other)]
    nav = Navigation(research, mode)
    assert nav.update(revision=0, pinned=pins, project_order=[])["pinned"] == pins
    store.session(sid)["source_scope"] = []
    store.save()
    before = copy.deepcopy(store.data)
    disk = store.index.read_bytes()
    app = FastAPI()
    app.state.research = research
    app.include_router(router)
    url = f"/api/research/navigation/{mode}"
    with TestClient(app) as client:
        if operation == "get":
            assert client.get(url).json()["pinned"] == pins[1:]
        elif operation == "pin":
            with pytest.raises(StoreError) as error:
                client.patch(url, json={"revision": 1, "pinned": pins, "project_order": []})
            assert error.value.code == "invalid_navigation"
        else:
            with pytest.raises(StoreError) as error:
                client.put(
                    f"/api/research/sessions/{sid}/project", json={"project_id": destination}
                )
            assert error.value.code == "scenario_scope_changed"
    assert not notifications
    assert store.data == before and store.index.read_bytes() == disk
    assert path.read_bytes() == raw
    store.session(sid)["source_scope"] = ["uploads"]
    assert nav.get()["pinned"] == pins
    assert ClawProjects(research, mode).move(sid, destination)["project_id"] == destination


def test_navigation_persistence_mode_isolation_and_reorder(research):
    nav = Navigation(research, "fingpt")
    session = research.store.create("fingpt", "研究")
    project = ClawProjects(research, "fingpt").create("项目")
    pins = [{"kind": "session", "id": session["id"]}, {"kind": "project", "id": project["id"]}]
    assert nav.get() == {"mode": "fingpt", "revision": 0, "pinned": [], "project_order": []}
    first = nav.update(revision=0, pinned=pins, project_order=[project["id"], "default"])
    second = nav.update(revision=1, pinned=list(reversed(pins)), project_order=["default"])
    assert second["revision"] == 2
    assert second["pinned"] == list(reversed(pins))
    reopened = SimpleNamespace(store=Store(research.store.root))
    assert Navigation(reopened, "fingpt").get() == second
    assert Navigation(research, "claw").get()["revision"] == 0
    with pytest.raises(StoreError) as error:
        nav.update(revision=first["revision"], pinned=[], project_order=[])
    assert error.value.code == "navigation_changed"
    assert nav.get() == second


def test_retired_ids_filtered_without_get_writes_and_rejected_on_patch(research, monkeypatch):
    nav = Navigation(research, "claw")
    session = research.store.create("claw", "研究")
    project = ClawProjects(research).create("项目")
    nav.update(
        revision=0,
        pinned=[{"kind": "session", "id": session["id"]}, {"kind": "project", "id": project["id"]}],
        project_order=[project["id"]],
    )
    research.store.soft_delete(session["id"])
    ClawProjects(research).update(project["id"], archived=True)
    before = copy.deepcopy(research.store.data)
    disk = research.store.index.read_bytes()
    monkeypatch.setattr(research.store, "save", lambda: pytest.fail("GET must not save"))
    assert nav.get() == {"mode": "claw", "revision": 1, "pinned": [], "project_order": []}
    assert research.store.data == before
    assert research.store.index.read_bytes() == disk
    for pin in before["session_navigation"]["claw"]["pinned"]:
        with pytest.raises(StoreError) as error:
            nav.update(revision=1, pinned=[pin], project_order=[])
        assert error.value.code == "invalid_navigation"


@pytest.mark.parametrize(
    "pinned,order",
    [
        ([{"kind": "project", "id": "default"}] * 2, []),
        ([], ["default", "default"]),
        ([], ["missing"]),
        ([{"kind": "unknown", "id": "default"}], []),
        ([{"kind": "project", "id": "default", "extra": 1}], []),
        ([{"kind": "session", "id": []}], []),
    ],
)
def test_invalid_navigation_preserves_store(research, pinned, order):
    before = copy.deepcopy(research.store.data)
    with pytest.raises(StoreError):
        Navigation(research, "claw").update(revision=0, pinned=pinned, project_order=order)
    assert research.store.data == before


@pytest.mark.parametrize("failure", [StoreError, OSError])
def test_navigation_cross_mode_and_failed_save_rollback(research, monkeypatch, failure):
    nav = Navigation(research, "claw")
    foreign = research.store.create("fingpt", "另一模式")
    with pytest.raises(StoreError):
        nav.update(revision=0, pinned=[{"kind": "session", "id": foreign["id"]}], project_order=[])
    before = copy.deepcopy(research.store.data)

    def fail():
        raise failure("无法保存")

    monkeypatch.setattr(research.store, "save", fail)
    with pytest.raises(StoreError):
        nav.update(revision=0, pinned=[], project_order=["default"])
    assert research.store.data == before
    research.store.data["session_navigation"] = {
        "claw": {"revision": 3, "pinned": [], "project_order": []},
        "fingpt": {"revision": 1, "pinned": [], "project_order": ["default"]},
    }
    before = copy.deepcopy(research.store.data)
    with pytest.raises(StoreError):
        nav.update(revision=3, pinned=[], project_order=["default"])
    assert research.store.data == before


def test_fingpt_reference_keeps_hash_and_move_failure_restores_membership(research, monkeypatch):
    projects = ClawProjects(research, "fingpt")
    source = research.store.create("fingpt", "来源")
    target = research.store.create("fingpt", "目标")
    path = research.store.directory(source["id"]) / "outputs" / "evidence.md"
    path.write_text("固定来源", encoding="utf-8")
    file = projects.detail("default")["files"][0]
    result = projects.reference(target["id"], source["id"], file["id"], file["sha256"])
    assert result["source_session_id"] == source["id"]
    assert result["sha256"] == file["sha256"]
    assert research.store.file_path(target["id"], result["id"]).read_text() == "固定来源"
    project = projects.create("移动目标")
    before = copy.deepcopy(research.store.data)

    def fail():
        raise StoreError("无法保存")

    monkeypatch.setattr(research.store, "save", fail)
    with pytest.raises(StoreError):
        projects.move(source["id"], project["id"])
    assert research.store.data == before


@pytest.mark.parametrize("mode", ["claw", "fingpt"])
@pytest.mark.parametrize("operation", ["create", "move", "reference"])
@pytest.mark.parametrize("existing_reference", [False, True])
def test_project_raw_tempfile_failure_restores_memory_disk_and_files(
    research, monkeypatch, mode, operation, existing_reference
):
    import tempfile

    projects = ClawProjects(research, mode)
    project = projects.create("目标项目") if operation != "create" else None
    source = research.store.create(mode, "来源")
    target = research.store.create(mode, "目标")
    source_path = research.store.directory(source["id"]) / "outputs" / "source.md"
    source_path.write_text("保留原文件", encoding="utf-8")
    file = projects.detail("default")["files"][0]
    # Also prove an existing reference survives a failed subsequent copy.
    if operation == "reference" and existing_reference:
        projects.reference(target["id"], source["id"], file["id"], file["sha256"])
    before = copy.deepcopy(research.store.data)
    disk_before = research.store.index.read_bytes()
    input_root = research.store.directory(target["id"]) / "inputs"
    files_before = {path.name: path.read_bytes() for path in input_root.iterdir()}

    def fail(*args, **kwargs):
        raise OSError("temporary index unavailable")

    monkeypatch.setattr(tempfile, "mkstemp", fail)
    with pytest.raises(StoreError) as error:
        if operation == "create":
            projects.create("不会留下")
        elif operation == "move":
            projects.move(source["id"], project["id"])
        else:
            projects.reference(target["id"], source["id"], file["id"], file["sha256"])
    assert isinstance(error.value.__cause__, OSError)
    assert research.store.data == before
    assert research.store.index.read_bytes() == disk_before
    assert {path.name: path.read_bytes() for path in input_root.iterdir()} == files_before
    assert source_path.read_text(encoding="utf-8") == "保留原文件"


@pytest.mark.parametrize("mode", ["claw", "fingpt"])
def test_reference_name_collision_preserves_existing_attachment(research, monkeypatch, mode):
    from app.research_web import claw_projects

    projects = ClawProjects(research, mode)
    source = research.store.create(mode, "来源")
    target = research.store.create(mode, "目标")
    source_path = research.store.directory(source["id"]) / "outputs" / "source.md"
    source_path.write_text("来源", encoding="utf-8")
    destination = research.store.directory(target["id"]) / "inputs" / "reference-fixed.md"
    destination.write_text("既有附件", encoding="utf-8")
    file = next(
        item for item in projects.detail("default")["files"] if item["session_id"] == source["id"]
    )
    before = copy.deepcopy(research.store.data)
    disk_before = research.store.index.read_bytes()
    monkeypatch.setattr(claw_projects, "uuid4", lambda: SimpleNamespace(hex="fixed"))
    with pytest.raises(StoreError):
        projects.reference(target["id"], source["id"], file["id"], file["sha256"])
    assert destination.read_text(encoding="utf-8") == "既有附件"
    assert research.store.data == before
    assert research.store.index.read_bytes() == disk_before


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


@pytest.mark.parametrize(
    ("mode", "code", "status"),
    [("claw", "scenario_handoff_unready", 409), ("fingpt", "fingpt_retired", 410)],
)
def test_move_rechecks_session_before_saving(workspace, monkeypatch, mode, code, status):
    from app.research_web.claw_routes import ProjectMove, move_session

    service = workspace.research
    store = service.store
    project = ClawProjects(service, mode).create("目标项目")
    sid = store.create(mode, "受限会话")["id"]
    if mode == "claw":
        store.session(sid)["scenario_handoff_id"] = str(uuid4())
        store.save()
    else:
        monkeypatch.setenv("RWB_ALPHADESK_QA", "1")
    before = copy.deepcopy(store.data)
    disk_before = store.index.read_bytes()
    save = Mock(wraps=store.save)
    monkeypatch.setattr(store, "save", save)
    service.lock = asyncio.Lock()
    service.notify = Mock()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(research=service)))
    with pytest.raises(StoreError) as error:
        asyncio.run(move_session(sid, ProjectMove(project_id=project["id"]), request))
    assert (error.value.code, error.value.status) == (code, status)
    save.assert_not_called()
    service.notify.assert_not_called()
    assert store.data == before
    assert store.index.read_bytes() == disk_before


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
    copied = workspace.reference(middle, origin, item["id"], item["sha256"])
    store.session(origin)["scenario_handoff_id"] = str(uuid4())
    assert not workspace.detail("default")["files"]
    with pytest.raises(StoreError):
        workspace.reference(target, middle, copied["id"], item["sha256"])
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


def test_moved_origin_blocks_reference_chain(workspace):
    store = workspace.store
    origin, middle, target = [
        store.create("claw", title)["id"] for title in ("来源", "中转", "目标")
    ]
    (store.directory(origin) / "outputs" / "sample.md").write_bytes(b"sample")
    item = workspace.detail("default")["files"][0]
    ref = workspace.reference(middle, origin, item["id"], item["sha256"])
    workspace.move(origin, workspace.create("其他项目")["id"])
    assert not workspace.detail("default")["files"]
    with pytest.raises(StoreError) as error:
        workspace.reference(target, middle, ref["id"], item["sha256"])
    assert error.value.code == "reference_unavailable"
    assert not store.files(target)


def test_optional_today_route_and_startup_priority():
    assert any(
        item["page"] == "today" and item["href"] == "#/today" and item["optional"] is True
        for item in OPTIONAL_WORKSPACE_ROUTES
    )
    # 1. Valid deep link beats restore_last and default_home
    deep = resolve_startup_route(
        initial_hash="#/frameworks/themes",
        startup_mode="restore_last",
        default_home="#/today",
        restore_last_view=True,
        last_visited_route="#/reports/weekly-1",
    )
    assert deep["source"] == "deep_link"
    assert deep["target_hash"] == "#/frameworks/themes"

    # 2. Restore last view requires passing permission re-check
    restored = resolve_startup_route(
        startup_mode="restore_last",
        default_home="#/today",
        restore_last_view=True,
        last_visited_route="#/reports/weekly-1",
        can_access_route=lambda href: href == "#/reports/weekly-1",
    )
    assert restored["source"] == "restore_last"
    assert restored["target_hash"] == "#/reports/weekly-1"

    # Revoked last view falls back safely to optional Today default
    revoked = resolve_startup_route(
        startup_mode="restore_last",
        default_home="#/today",
        restore_last_view=True,
        last_visited_route="#/reports/secret-1",
        can_access_route=lambda href: href != "#/reports/secret-1",
    )
    assert revoked["source"] == "today"
    assert revoked["target_hash"] == "#/today"
    assert revoked["denied_fallback"] is True


def test_purge_revoked_references_scrubs_titles_hints_and_recent():
    payload = {
        "pinned_favorites": [
            {"id": "f1", "label": "涉密标的", "href": "#/frameworks/entities/secret-ent"},
            {"id": "f2", "label": "市场全景", "href": "#/market"},
        ],
        "recent_items": [
            {"resource_id": "revoked-rep", "label": "已撤权周报", "href": "#/reports/revoked-rep"},
            {"resource_id": "ok-rep", "label": "公开周报", "href": "#/reports/ok-rep"},
        ],
        "search_hints": [
            {
                "resource_id": "revoked-sess",
                "label": "涉密搜索提示",
                "href": "#/fingpt?session=revoked-sess",
            },
        ],
        "last_visited_route": "#/reports/revoked-rep",
    }
    cleaned = purge_revoked_references(payload, allowed_ids=["ok-rep"])
    assert cleaned["purged_count"] == 4
    assert [item["href"] for item in cleaned["pinned_favorites"]] == ["#/market"]
    assert [item["resource_id"] for item in cleaned["recent_items"]] == ["ok-rep"]
    assert cleaned["search_hints"] == []
    assert cleaned["last_visited_route"] is None
