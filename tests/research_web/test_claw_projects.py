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


def test_resume_rechecks_references_and_never_redelivers(projects):
    from uuid import uuid4

    from app.research_web.project_plans import Plan, ProjectPlan
    from app.research_web.project_tasks import ProjectTasks, TaskDraft

    pid = projects.create("长期")["id"]
    sid = projects.store.create("claw", "私有会话标题")["id"]
    projects.move(sid, pid)
    source = projects.store.create("claw", "受限来源")["id"]
    projects.move(source, pid)
    path = projects.store.directory(source) / "inputs" / "evidence.txt"
    path.write_text("initial")
    file = projects.detail(pid)["files"][0]
    tasks = ProjectTasks(projects.research)
    grant, key, receipt = (str(uuid4()) for _ in range(3))
    tasks.create(
        TaskDraft(
            request_id=key,
            session_id=sid,
            project_id=pid,
            goal="私有委托",
            as_of="today",
            deliverable="摘要",
            grant_id=grant,
            files=[{"session_id": source, "file_id": file["id"], "sha256": file["sha256"]}],
        )
    )
    tasks.claim(key, grant)
    plan = ProjectPlan(projects.research, "claw", pid)
    draft = Plan(
        revision=0,
        owner="甲",
        goal="核实假设",
        milestones=["复核"],
        todos=["跟进"],
        sessions=[sid],
        tasks=[key],
    )
    assert plan.save(draft)["revision"] == 1
    assert "核实假设" not in str(projects.list())
    assert plan.read()["receipts"] == [{"id": key, "status": "claimed"}]
    tasks.submit(key, grant, receipt, "私有结果")
    projects.research.store = Store(projects.store.root)
    plan = ProjectPlan(projects.research, "claw", pid)
    before = projects.research.store.index.read_bytes()
    recovered = plan.read()
    assert recovered["receipts"] == [{"id": key, "status": "received", "submission_id": receipt}]
    assert "私有" not in str(recovered) and grant not in str(recovered)
    assert plan.read() == recovered and projects.research.store.index.read_bytes() == before
    with pytest.raises(StoreError) as conflict:
        plan.save(draft)
    assert conflict.value.status == 409
    path.write_text("changed")
    assert plan.read()["sessions"] == [sid] and not plan.read()["receipts"]
    path.write_text("initial")
    assert plan.read() == recovered
    projects.research.store.soft_delete(sid)
    hidden = plan.read()
    assert hidden["needs_review"] and not hidden["sessions"] and not hidden["receipts"]
    assert sid not in str(hidden) and key not in str(hidden)
    with pytest.raises(StoreError):
        plan.save(draft.model_copy(update={"owner": "乙", "revision": 1}))
    assert plan.read()["owner"] == "甲"


def test_resume_revalidates_frozen_experiment(projects):
    from pydantic import ValidationError

    from app.research_web.project_plans import Plan, ProjectPlan

    pid = projects.create("研究")["id"]
    ref = {"experiment_id": "exp_" + "1" * 16, "frozen_version": "v1:" + "a" * 64}
    draft = Plan(revision=0, owner="甲", goal="检验", experiments=[ref])
    with pytest.raises(ValidationError):
        Plan.model_validate({**draft.model_dump(), "principal": "伪造"})
    with pytest.raises(StoreError):
        ProjectPlan(projects.research, "claw", "default").save(draft)
    calls = []

    def check(item):
        calls.append(item.model_dump())
        return len(calls) <= 2

    plan = ProjectPlan(projects.research, "claw", pid, check)
    assert plan.save(draft)["experiments"] == [ref]
    assert not plan.read()["needs_review"]
    result = plan.read()
    assert result["needs_review"] and ref["experiment_id"] not in str(result)
    with pytest.raises(StoreError):
        plan.save(draft.model_copy(update={"owner": "乙", "revision": 1}))
    assert calls == [ref] * 4


def test_resume_rollback_and_mode_isolation(projects, monkeypatch):
    from app.research_web.project_plans import Plan, ProjectPlan

    pid = projects.create("研究")["id"]
    plan = ProjectPlan(projects.research, "claw", pid)
    draft = Plan(revision=0, owner="甲", goal="检验")
    with pytest.raises(StoreError):
        ProjectPlan(projects.research, "fingpt", pid).read()
    assert plan.read() == {"revision": 0}

    def fail():
        raise OSError("write failed")

    monkeypatch.setattr(projects.store, "save", fail)
    with pytest.raises(StoreError) as error:
        plan.save(draft)
    assert error.value.status == 500 and plan.read() == {"revision": 0}


def test_resume_http_uses_current_server_principal(projects, monkeypatch):
    import asyncio

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.research_web import project_plans
    from app.research_web.project_task_routes import router

    app = FastAPI()
    app.state.research = projects.research
    projects.research.lock = asyncio.Lock()
    app.include_router(router)
    pid = projects.create("研究")["id"]
    url = f"/api/research/projects/{pid}/plan?mode=claw"
    actor = "alice"
    ref = {"experiment_id": "exp_" + "1" * 16, "frozen_version": "v1:" + "c" * 64}

    @app.middleware("http")
    async def identify(request, call_next):
        request.state.user = actor
        return await call_next(request)

    def verify(store, *, principal, experiment_id, frozen_version, revocation_check):
        assert revocation_check(principal) and not revocation_check("other")
        assert store is projects.store
        return SimpleNamespace(
            visible=principal == "alice",
            valid=True,
            integrity_ok=True,
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            title="受限实验",
        )

    api = SimpleNamespace(
        resolve_authorized_principal=lambda request: request.state.user,
        _resolve_store=lambda request: request.app.state.research.store,
        verify_experiment_access=verify,
    )
    monkeypatch.setattr(project_plans, "import_module", lambda *args: api)
    with TestClient(app) as client:
        body = {"revision": 0, "owner": "甲", "goal": "核实", "experiments": [ref]}
        assert client.put(url, json={**body, "principal": "alice"}).status_code == 422
        response = client.put(url, json=body)
        assert response.json()["experiments"] == [ref] and "受限实验" not in response.text
        actor = "bob"
        hidden = client.get(url, headers={"X-RWB-Tenant-User": "alice"}).json()
        assert hidden["needs_review"] and ref["experiment_id"] not in str(hidden)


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
    with pytest.raises(StoreError, match="受控报告"):
        claim()
    del store.data["receipts"][source + ":active"]
    row["files"][item["id"]] = "outputs/report-versions/old.txt"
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
