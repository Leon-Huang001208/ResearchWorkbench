"""Project isolation and explicit file references without a second research engine."""

from types import SimpleNamespace

import pytest

from app.research_web.claw_projects import ClawProjects
from app.research_web.store import Store, StoreError


@pytest.fixture
def projects(tmp_path):
    store = Store(tmp_path)
    return ClawProjects(
        SimpleNamespace(
            store=store, service_only=False, datahub=SimpleNamespace(summaries=lambda sid: [])
        )
    )


def test_legacy_sessions_default_and_archiving_preserves_members(projects):
    store = projects.store
    old = store.create("claw", "旧研究")
    assert projects.detail("default")["sessions"][0]["id"] == old["id"]
    project = projects.create("产业链")
    projects.move(old["id"], project["id"])
    assert store.session(old["id"])["workspace_id"] == "research"
    projects.update(project["id"], name="产业链研究", archived=True)
    assert projects.detail(project["id"])["sessions"][0]["id"] == old["id"]
    with pytest.raises(StoreError, match="归档"):
        projects.move(store.create("claw", "新研究")["id"], project["id"])
    assert Store(store.root).session(old["id"])["project_id"] == project["id"]


def test_explicit_reference_binds_hash_and_rejects_cross_project(projects):
    store = projects.store
    source = store.create("claw", "来源")
    target = store.create("claw", "当前研究")
    path = store.directory(source["id"]) / "outputs" / "report.md"
    path.write_text("研究证据", encoding="utf-8")
    file = store.files(source["id"])[0]
    aggregate = projects.detail("default")
    assert aggregate["files"][0]["session_id"] == source["id"]
    ref = projects.reference(
        target["id"], source["id"], file["id"], aggregate["files"][0]["sha256"]
    )
    assert ref["source_session_id"] == source["id"]
    assert store.file_path(target["id"], ref["id"]).read_text() == "研究证据"
    path.write_text("新内容", encoding="utf-8")
    with pytest.raises(StoreError, match="变化"):
        projects.reference(target["id"], source["id"], file["id"], aggregate["files"][0]["sha256"])
    projects.move(source["id"], projects.create("另一项目")["id"])
    with pytest.raises(StoreError, match="项目"):
        projects.reference(target["id"], source["id"], file["id"], aggregate["files"][0]["sha256"])


def test_deleted_and_fingpt_sessions_are_not_project_members(projects):
    deleted = projects.store.create("claw", "删除")
    projects.store.soft_delete(deleted["id"])
    projects.store.create("fingpt", "即时研究")
    assert projects.detail("default")["sessions"] == []


def test_reference_rejects_symlink_and_failed_save_rolls_back(projects, monkeypatch, tmp_path):
    store = projects.store
    source = store.create("claw", "来源")
    target = store.create("claw", "目标")
    path = store.directory(source["id"]) / "outputs" / "report.md"
    path.write_text("safe")
    file = projects.detail("default")["files"][0]
    path.unlink()
    path.symlink_to(tmp_path / "index.json")
    with pytest.raises(StoreError):
        projects.reference(target["id"], source["id"], file["id"], file["sha256"])
    before = projects.list()
    monkeypatch.setattr(store, "save", lambda: (_ for _ in ()).throw(StoreError("无法保存")))
    with pytest.raises(StoreError):
        projects.create("不会留下")
    assert projects.list() == before


def test_reference_root_open_failure_closes_source_and_returns_domain_error(projects, monkeypatch):
    import io
    import os

    source = projects.store.create("claw", "来源")
    target = projects.store.create("claw", "目标")
    stream = io.BytesIO(b"safe")
    monkeypatch.setattr(projects.store, "open_file", lambda *args: (stream, "report.md"))
    monkeypatch.setattr(
        os, "open", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("root unavailable"))
    )
    with pytest.raises(StoreError):
        projects.reference(target["id"], source["id"], "a" * 24, "b" * 64)
    assert stream.closed


def test_external_project_task_scope_and_receipt(projects):
    from base64 import b64decode
    from uuid import uuid4

    from app.research_web.project_tasks import ProjectTasks, TaskDraft

    store = projects.store
    sid = store.create("claw", "委托")["id"]
    source = store.create("claw", "同项目")["id"]
    folder = store.directory(source) / "inputs"
    path = folder / "chosen.txt"
    path.write_bytes(b"approved")
    (folder / "other.txt").write_bytes(b"private")
    item = next(f for f in projects.detail("default")["files"] if f["name"] == path.name)
    grant, other = str(uuid4()), str(uuid4())
    draft = TaskDraft(
        request_id=str(uuid4()),
        session_id=sid,
        project_id="default",
        goal="核对证据",
        as_of="2026-12-22",
        deliverable="结论与来源",
        grant_id=grant,
        files=[{"session_id": source, "file_id": item["id"], "sha256": item["sha256"]}],
    )
    tasks = ProjectTasks(projects.research)
    original = store.session(source)["files"][item["id"]]
    for protected in ("inputs/methods/guide.md", "inputs/web-" + "a" * 24 + ".txt"):
        store.session(source)["files"][item["id"]] = protected
        with pytest.raises(StoreError, match="须保留来源身份"):
            tasks.create(draft)
    store.session(source)["files"][item["id"]] = original
    row = tasks.create(draft)
    key = row["id"]
    assert tasks.create(draft)["id"] == key
    assert not tasks.queue(other)
    assert tasks.queue(grant)[0]["id"] == key
    with pytest.raises(StoreError):
        tasks.claim(key, other)
    path.write_bytes(b"changed")
    with pytest.raises(StoreError):
        tasks.claim(key, grant)
    assert tasks.queue(grant)[0]["status"] == "waiting"
    path.write_bytes(b"approved")
    claim = tasks.claim(key, grant)
    assert len(claim["files"]) == 1
    assert b64decode(claim["files"][0]["base64"]) == b"approved"
    assert "other.txt" not in str(claim) and grant not in str(claim)
    assert tasks.claim(key, grant) == claim
    receipt = str(uuid4())
    with pytest.raises(StoreError):
        tasks.submit(key, other, receipt, "冒领")
    result = tasks.submit(key, grant, receipt, "证据已核对")
    assert result["status"] == "received"
    reopened = ProjectTasks(SimpleNamespace(store=Store(store.root)))
    assert reopened.submit(key, grant, receipt, "证据已核对") == result
    with pytest.raises(StoreError):
        reopened.submit(key, grant, receipt, "改写")
    with pytest.raises(StoreError):
        reopened.claim(key, grant)


@pytest.mark.parametrize("manual", [False, True])
@pytest.mark.parametrize("decision", [None, "accepted", "rejected"])
def test_receipt_requires_current_source_access(projects, manual, decision):
    from uuid import uuid4

    from app.research_web.project_tasks import ManualResult, ProjectTasks, Review, TaskDraft

    store = projects.store
    source, target = [store.create("claw", label)["id"] for label in ("来源", "委托")]
    (store.directory(source) / "outputs" / "report.md").write_bytes(b"approved")
    item = projects.detail("default")["files"][0]
    ref = projects.reference(target, source, item["id"], item["sha256"])
    tasks = ProjectTasks(projects.research)
    key, grant, receipt = (str(uuid4()) for _ in range(3))
    draft = TaskDraft(
        request_id=key,
        session_id=target,
        project_id="default",
        goal="核对",
        as_of="今日",
        deliverable="摘要",
        grant_id=None if manual else grant,
        files=[{"session_id": target, "file_id": ref["id"], "sha256": item["sha256"]}],
    )
    tasks.create(draft)
    if manual:
        tasks.manual_package(key)
    else:
        tasks.claim(key, grant)

    def submit(text):
        if manual:
            return tasks.manual_result(key, ManualResult(submission_id=receipt, result=text))
        return tasks.submit(key, grant, receipt, text)

    original = submit("成果")
    if decision:
        tasks.review(key, Review(submission_id=receipt, decision=decision))
    before = tasks.rows[key].copy()
    store.soft_delete(source)
    for text in ("成果", "不同成果"):
        with pytest.raises(StoreError) as error:
            submit(text)
        assert error.value.code == "session_deleted"
    with pytest.raises(StoreError) as error:
        tasks.create(draft)
    assert error.value.code == "session_deleted"
    if decision:
        with pytest.raises(StoreError) as error:
            tasks.review(key, Review(submission_id=receipt, decision=decision))
        assert error.value.code == "session_deleted"
    store.restore(source)
    assert tasks.create(draft) == before
    if decision:
        assert tasks.review(key, Review(submission_id=receipt, decision=decision)) == before
    assert submit("成果") == original
    assert tasks.rows[key] == before


def test_project_replay_requires_active_project_without_files(projects):
    from uuid import uuid4

    from app.research_web.project_tasks import ProjectTasks, Review, TaskDraft

    tasks = ProjectTasks(projects.research)
    project = projects.create("研究")
    sid = projects.store.create("claw", "委托")["id"]
    projects.move(sid, project["id"])
    key, grant, receipt = (str(uuid4()) for _ in range(3))
    draft = TaskDraft(
        request_id=key,
        session_id=sid,
        project_id=project["id"],
        goal="核对",
        as_of="今天",
        deliverable="摘要",
        grant_id=grant,
    )
    tasks.create(draft)
    tasks.claim(key, grant)
    tasks.submit(key, grant, receipt, "成果")
    decision = Review(submission_id=receipt, decision="accepted")
    before = tasks.review(key, decision)
    projects.update(project["id"], archived=True)
    for retry in (lambda: tasks.create(draft), lambda: tasks.review(key, decision)):
        with pytest.raises(StoreError) as error:
            retry()
        assert error.value.code == "project_archived"
    projects.update(project["id"], archived=False)
    assert tasks.create(draft) == tasks.review(key, decision) == before
    assert len(tasks.rows[key]["events"]) == 4


def test_external_project_task_wait_cancel_and_save_failure(projects, monkeypatch):
    from uuid import uuid4

    from app.research_web.project_tasks import ProjectTasks, TaskDraft

    store = projects.store
    sid = store.create("fingpt", "研究")["id"]
    tasks = ProjectTasks(projects.research)
    draft = TaskDraft(
        request_id=str(uuid4()),
        session_id=sid,
        project_id="default",
        goal="对比",
        as_of="2026",
        deliverable="表格",
    )
    grant = str(uuid4())
    row = tasks.create(draft)
    assert row["status"] == "waiting" and tasks.queue(grant) == []
    with pytest.raises(StoreError):
        tasks.claim(row["id"], grant)
    tasks.assign(row["id"], grant)
    with monkeypatch.context() as patch:

        def fail():
            raise StoreError("保存失败")

        patch.setattr(store, "save", fail)
        with pytest.raises(StoreError):
            tasks.claim(row["id"], grant)
    assert tasks.queue(grant)[0]["status"] == "waiting"
    ClawProjects(projects.research, "fingpt").move(
        sid, ClawProjects(projects.research, "fingpt").create("其他项目")["id"]
    )
    with pytest.raises(StoreError):
        tasks.claim(row["id"], grant)
    assert not tasks.queue(grant)
    tasks.cancel(row["id"])
    assert not tasks.queue(grant)
    store.soft_delete(sid)
    store.mark_native_deleted(sid)
    store.purge(sid)
    assert row["id"] not in Store(store.root).data["external_project_tasks"]


@pytest.mark.parametrize("manual", [True, False])
def test_handoff_rechecks_delivery_and_retirement(projects, manual, monkeypatch):
    from uuid import uuid4

    from app.research_web.project_tasks import ProjectTasks, Review, TaskDraft

    monkeypatch.delenv("RWB_ALPHADESK_QA", raising=False)
    store = projects.store
    sid = store.create("fingpt", "任务")["id"]
    source = store.create("fingpt", "资料")["id"]
    path = store.directory(source) / "outputs" / "chosen.txt"
    path.write_bytes(b"approved")
    item = ClawProjects(projects.research, "fingpt").detail("default")["files"][0]
    tasks = ProjectTasks(projects.research)
    key, grant = str(uuid4()), str(uuid4())
    tasks.create(
        TaskDraft(
            request_id=key,
            session_id=sid,
            project_id="default",
            goal="核对",
            as_of="今天",
            deliverable="摘要",
            grant_id=None if manual else grant,
            files=[{"session_id": source, "file_id": item["id"], "sha256": item["sha256"]}],
        )
    )

    def claim():
        return tasks.manual_package(key) if manual else tasks.claim(key, grant)

    row = store.session(source)
    row["delivery_key"] = "active"
    store.data["receipts"][source + ":active"] = {"research_contract": True}
    assert not tasks.queue(grant)
    with pytest.raises(StoreError, match="受控报告"):
        claim()
    del store.data["receipts"][source + ":active"]
    row["files"][item["id"]] = "outputs/report-versions/old.txt"
    assert not tasks.queue(grant)
    with pytest.raises(StoreError, match="受控报告"):
        claim()
    row["files"][item["id"]] = "outputs/chosen.txt"
    monkeypatch.setenv("RWB_ALPHADESK_QA", "1")
    store.session(sid)["execution_engine"] = "alphadesk"
    with pytest.raises(StoreError, match="退役"):
        claim()
    assert tasks.rows[key]["status"] == "waiting"
    monkeypatch.delenv("RWB_ALPHADESK_QA")
    claim()
    if manual:
        from app.research_web.project_tasks import ManualResult

        tasks.cancel(key)
        with pytest.raises(StoreError):
            claim()
        with pytest.raises(StoreError):
            tasks.manual_result(key, ManualResult(submission_id=key, result="撤回后录入"))
    else:
        tasks.submit(key, grant, key, "成果")
        path.write_bytes(b"changed")
        with pytest.raises(StoreError):
            tasks.review(key, Review(submission_id=key, decision="accepted"))
        with pytest.raises(StoreError):
            tasks.review(key, Review(submission_id=grant, decision="rejected"))
        assert (
            tasks.review(key, Review(submission_id=key, decision="rejected"))["status"]
            == "rejected"
        )


@pytest.mark.parametrize("manual", [True, False])
def test_handoff_rechecks_reference_chain(projects, manual):
    from uuid import uuid4

    from app.research_web.project_tasks import ProjectTasks, TaskDraft

    store = projects.store
    origin, middle, target = [
        store.create("claw", label)["id"] for label in ("来源", "引用", "委托")
    ]
    path = store.directory(origin) / "outputs" / "report.md"
    path.write_bytes(b"approved")
    file = projects.detail("default")["files"][0]
    first = projects.reference(middle, origin, file["id"], file["sha256"])
    copy = projects.reference(target, middle, first["id"], file["sha256"])
    key, grant = str(uuid4()), str(uuid4())
    tasks = ProjectTasks(projects.research)
    draft = TaskDraft(
        request_id=key,
        session_id=target,
        project_id="default",
        goal="核对",
        as_of="今天",
        deliverable="摘要",
        grant_id=None if manual else grant,
        files=[{"session_id": target, "file_id": copy["id"], "sha256": file["sha256"]}],
    )

    def claim():
        return tasks.manual_package(key) if manual else tasks.claim(key, grant)

    store.session(origin)["delivery_key"] = "active"
    receipts = store.data["receipts"]
    receipts[origin + ":active"] = {"research_contract": True}
    with pytest.raises(StoreError, match="受控报告"):
        tasks.create(draft)
    del receipts[origin + ":active"]
    tasks.create(draft)
    receipts[origin + ":active"] = {"research_contract": True}
    assert not tasks.queue(grant)
    with pytest.raises(StoreError, match="受控报告"):
        claim()
    del receipts[origin + ":active"]
    refs = store.session(middle)["file_references"]
    ref = refs.pop(first["id"])
    with pytest.raises(StoreError, match="来源无法确认"):
        claim()
    refs[first["id"]] = {**ref, "source_session_id": target, "source_file_id": copy["id"]}
    with pytest.raises(StoreError, match="循环"):
        claim()
    refs[first["id"]] = ref
    path.write_bytes(b"modified")
    with pytest.raises(StoreError, match="变化"):
        claim()
    assert tasks.rows[key]["status"] == "waiting"
    path.write_bytes(b"approved")
    assert len(claim()["files"]) == 1


@pytest.mark.parametrize("operation", ["create", "accepted", "rejected"])
def test_task_response_rechecks_session_after_deletion(projects, operation):
    from uuid import uuid4

    from app.research_web.project_tasks import ProjectTasks, Review, TaskDraft

    store = projects.store
    tasks = ProjectTasks(projects.research)
    key, grant, receipt = (str(uuid4()) for _ in range(3))
    sid = store.create("claw", "合成委托")["id"]
    draft = TaskDraft(
        request_id=key,
        session_id=sid,
        project_id="default",
        goal="核对",
        as_of="今天",
        deliverable="摘要",
        grant_id=grant,
    )
    tasks.create(draft)
    tasks.claim(key, grant)
    tasks.submit(key, grant, receipt, "合成成果")
    review = Review(
        submission_id=receipt, decision="rejected" if operation == "rejected" else "accepted"
    )
    tasks.review(key, review)

    def request():
        if operation == "create":
            return tasks.create(draft)
        return tasks.review(key, review)

    before = tasks.rows[key]
    store.soft_delete(sid)
    with pytest.raises(StoreError) as exc:
        request()
    assert exc.value.code == "session_deleted"
    assert tasks.rows[key] == before
    store.restore(sid)
    assert request() == before


@pytest.mark.parametrize("loss", ["source", "archive", "move"])
@pytest.mark.parametrize("operation", ["history", "reject", "revoke"])
def test_project_task_web_visibility(tmp_path, loss, operation):
    import asyncio
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from app.research_web.project_task_routes import router
    from app.research_web.project_tasks import ProjectTasks, TaskDraft

    store = Store(tmp_path)
    service = SimpleNamespace(
        store=store,
        lock=asyncio.Lock(),
        service_only=False,
        datahub=SimpleNamespace(summaries=lambda sid: []),
    )
    app = FastAPI()
    app.state.research = service
    app.include_router(router)

    @app.exception_handler(StoreError)
    async def handle(request, exc):
        return JSONResponse({"code": exc.code}, status_code=exc.status)

    projects = ClawProjects(service)
    tasks = ProjectTasks(service)
    source, target = [store.create("claw", label)["id"] for label in ("来源", "委托")]
    project = projects.create("研究")["id"]
    for sid in (source, target):
        projects.move(sid, project)
    (store.directory(source) / "outputs" / "report.md").write_bytes(b"approved")
    item = projects.detail(project)["files"][0]
    ref = projects.reference(target, source, item["id"], item["sha256"])
    key, grant, receipt, other = (str(uuid4()) for _ in range(4))
    draft = TaskDraft(
        request_id=key,
        session_id=target,
        project_id=project,
        goal="原始委托",
        as_of="今日",
        deliverable="摘要",
        grant_id=grant,
        files=[{"session_id": target, "file_id": ref["id"], "sha256": item["sha256"]}],
    )
    tasks.create(draft)
    tasks.create(draft.model_copy(update={"request_id": other, "goal": "独立委托", "files": []}))
    tasks.claim(key, grant)
    if operation != "revoke":
        tasks.submit(key, grant, receipt, "原始成果")
    root = "/api/research/project-tasks"
    review = f"{root}/{key}/review"
    decision = {"submission_id": receipt, "decision": "rejected"}
    with TestClient(app) as client:

        def history():
            response = client.get(root, params={"session_id": target})
            assert response.status_code == 200
            return {row["id"]: row for row in response.json()["items"]}

        original = history()[key]
        assert original["goal"] == "原始委托" and "fingerprint" not in original
        if operation != "revoke":
            assert original["result"] == "原始成果"
        if loss == "source":
            store.soft_delete(source)
        elif loss == "archive":
            projects.update(project, archived=True)
        else:
            projects.move(target, "default")
        if operation == "history":
            assert set(history()) == ({other} if loss == "source" else set())
        else:
            if operation == "revoke":
                response = client.post(f"{root}/{key}/revoke")
                with pytest.raises(StoreError):
                    tasks.submit(key, grant, receipt, "迟到成果")
            else:
                assert (
                    client.post(review, json={**decision, "submission_id": other}).status_code
                    == 409
                )
                assert (
                    400
                    <= client.post(review, json={**decision, "decision": "accepted"}).status_code
                    < 500
                )
                assert tasks.rows[key]["status"] == "received"
                response = client.post(review, json=decision)
            assert response.status_code == 200
            assert response.json() == {
                "id": key,
                "status": "revoked" if operation == "revoke" else "rejected",
                "files": [],
                "goal": "",
                "as_of": "",
                "deliverable": "",
                "grant_id": None,
            }
            if operation == "reject":
                assert 400 <= client.post(review, json=decision).status_code < 500
            assert key not in history()
        if loss == "source":
            store.restore(source)
        elif loss == "archive":
            projects.update(project, archived=False)
        else:
            projects.move(target, project)
        restored = history()[key]
        if operation == "revoke":
            assert restored["status"] == "revoked" and restored["grant_id"] is None
            assert client.post(f"{root}/{key}/revoke").status_code == 409
            with pytest.raises(StoreError):
                tasks.submit(key, grant, receipt, "迟到成果")
        elif operation == "reject":
            assert restored["status"] == "rejected"
            assert client.post(review, json=decision).json() == restored
        else:
            assert restored == original
            assert client.post(review, json=decision).json()["result"] == "原始成果"
        saved = Store(store.root).data[tasks.key][key]
        assert saved.get("result") == original.get("result") and saved["files"] == original["files"]
        assert saved["goal"] == original["goal"]
        ending = ["revoked"] if operation == "revoke" else ["received", "rejected"]
        assert [e["status"] for e in saved["events"]] == ["waiting", "claimed", *ending]
        assert client.post(f"{root}/{other}/revoke").json()["goal"] == "独立委托"
        store.soft_delete(target)
        assert client.get(root, params={"session_id": target}).json() == {"code": "session_deleted"}


def test_visibility_propagates_store_failure(tmp_path, monkeypatch):
    from app.research_web.project_tasks import ProjectTasks

    store = Store(tmp_path)
    tasks = ProjectTasks(SimpleNamespace(store=store))

    def unavailable(row):
        raise StoreError("服务不可用", "store_unavailable", 503)

    monkeypatch.setattr(tasks, "_check_access", unavailable)
    with pytest.raises(StoreError) as error:
        tasks.can_disclose({})
    assert error.value.status == 503
