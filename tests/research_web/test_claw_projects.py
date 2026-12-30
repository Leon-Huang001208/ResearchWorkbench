"""Project isolation and explicit file references without a second research engine."""

from types import SimpleNamespace

import pytest

from app.research_web.claw_projects import ClawProjects
from app.research_web.store import Store, StoreError
from tests.research_web.research_rsi_boundary_cases import RsiBoundaryCases
from tests.research_web.research_rsi_cases import RsiApiCases
from tests.research_web.research_rsi_flow_cases import RsiFlowCases, RsiRepairCases


class TestRsiRepair(RsiRepairCases):
    """Rejection and unwinding scenarios."""


class TestRsiBoundary(RsiBoundaryCases):
    """Cross-project and account boundaries."""


class TestRsi(RsiApiCases, RsiFlowCases):
    """Run the isolated research scenarios with the draft route guards below."""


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


_DRAFTS = "/api/research/research-drafts"
_A = {"source_id": "dividend-sample", "version": "A"}
_B = dict(_A, version="B")
_NEW = dict(_A, question=" 请核对原文月末减仓规则 ", as_of="2026-12-28", request_id="create")
_EDIT = {"question": "复核月末规则", "as_of": "2026-12-29T08:30:00+08:00", "request_id": "edit"}


@pytest.fixture
def draft_api(tmp_path, monkeypatch):
    """Exercise the public draft routes with a legacy index and no execution privileges."""
    from unittest.mock import Mock

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from app.research_web import research_draft_routes

    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(research_draft_routes.router)
    app.state.research = SimpleNamespace(store=Store(tmp_path))
    app.state.report_principal_resolver = lambda request: {"principal_id": "alice"}

    @app.exception_handler(StoreError)
    async def store_error(request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    # No native live broker exists here. Guard actual outbound tool/device and OS paths.
    boundaries = {
        "paid": ["mcp_runtime.authorization.AuthorizationManager.reserve_paid_call"],
        "dispatch": [
            "project_tasks.ProjectTasks.create",
            "project_tasks.ProjectTasks.assign",
            "project_tasks.ProjectTasks.claim",
            "project_tasks.ProjectTasks.manual_package",
            "report_workflows.external_harness.ExternalHarnessCoordinator.create_dispatched_run",
        ],
        "market": [
            "datahub.DataHub.query",
            "datahub.DataHub.query_system",
            "datahub.DataHub.execute_internal_business_query",
        ],
        "backtest": ["pit_cockpit_routes.run_pit_cockpit_etf_backtest"],
        "paper": [
            "services.paper_trading_service.PaperTradingService.run_replay_simulation",
            "services.paper_trading_service.PaperTradingService.rebalance",
            "services.paper_trading_service.PaperTradingService.create_paper_portfolio",
        ],
        "live": [
            "multiuser.data_bridge.LocalDataBridgeBroker.dispatch",
            "multiuser.data_bridge.LocalDataBridgeBroker.dispatch_with_device",
            "multiuser.data_bridge.LocalDataBridgeBroker.dispatch_to_devices",
            "mcp_runtime.service.MCPRuntimeService.call_tool",
            "socket.socket.connect",
            "subprocess.Popen",
        ],
    }
    guards = []
    for category, targets in boundaries.items():
        for target in targets:
            if not target.startswith(("services.", "socket.", "subprocess.")):
                target = "app.research_web." + target
            guard = Mock(name=f"{category}.{target}", side_effect=AssertionError(target))
            monkeypatch.setattr(target, guard)
            # Also catch attempts swallowed by the application.
            guards.append(guard)
    store = app.state.research.store
    store.save()
    with TestClient(app) as client:
        yield client
    for guard in guards:
        guard.assert_not_called()
    for data in (app.state.research.store.data, Store(tmp_path).data):
        for key in (
            "sessions",
            "receipts",
            "external_project_tasks",
            "data_queries",
            "report_runs",
            "automation_runs",
            "handoffs",
        ):
            assert not data.get(key), key


def test_draft_preview_resume_and_distinct_intents(draft_api):
    api = draft_api
    store = api.app.state.research.store
    before = store.index.read_bytes()
    preview = f"{_DRAFTS}/preview"
    a = api.post(preview, json=_A).json()
    b = api.post(preview, json=_B).json()
    assert a["matches"] == b["matches"] == []
    assert a["source"]["title"] == b["source"]["title"]
    assert b["source"] in a["alternatives"] and a["source"] in b["alternatives"]
    catalog = api.get(f"{_DRAFTS}/sources").json()["items"]
    for item, ref in ((a["source"], _A), (b["source"], _B)):
        assert item in catalog and item["sample"] is True
        assert {key: item[key] for key in ref} == ref
        assert item["origin"] and item["allowed_use"] and item["output_location"]
        assert (
            item["href"]
            == f"#/reports?view=local&source_id=dividend-sample&version={ref['version']}"
        )
    assert api.get(_DRAFTS).json()["items"] == [] and store.index.read_bytes() == before
    first = api.post(_DRAFTS, json=_NEW).json()
    assert first["id"] and first["source"] == a["source"]
    assert first["question"] == _NEW["question"].strip() and first["as_of"] == _NEW["as_of"]
    assert first["status"] == "draft" and first["next_step"] == "原文核验"
    assert api.post(preview, json=_A).json()["matches"] == [first]
    assert api.post(preview, json=_B).json()["matches"] == []
    detail = f"{_DRAFTS}/{first['id']}"
    api.app.state.research.store = Store(store.root)
    assert api.get(detail).json() == first
    edited = api.patch(detail, json=_EDIT).json()
    assert edited == dict(first, question=_EDIT["question"], as_of=_EDIT["as_of"])
    assert api.post(_DRAFTS, json=_NEW).json() == edited
    assert api.patch(detail, json=_EDIT).json() == edited
    another = dict(_NEW, question="另一个问题")
    assert api.post(_DRAFTS, json=another).status_code == 409
    assert api.patch(detail, json=dict(_EDIT, request_id="create")).status_code == 409
    second = api.post(_DRAFTS, json=dict(another, request_id="another")).json()
    assert second["id"] != first["id"] and second["source"] == first["source"]
    assert api.patch(f"{_DRAFTS}/{second['id']}", json=_EDIT).status_code == 409
    api.app.state.research.store = Store(store.root)
    assert api.get(detail).json() == edited
    assert {d["id"] for d in api.post(preview, json=_A).json()["matches"]} == {
        first["id"],
        second["id"],
    }


def test_draft_concurrent_lost_response(draft_api):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    ready = Barrier(4, timeout=10)

    def save(_):
        ready.wait()
        return draft_api.post(_DRAFTS, json=_NEW).json()

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(save, range(4)))
    assert results[0]["id"] and results == [results[0]] * 4
    research = draft_api.app.state.research
    research.store = Store(research.store.root)
    assert draft_api.post(_DRAFTS, json=_NEW).json() == results[0]
    assert draft_api.get(_DRAFTS).json()["items"] == results[:1]


def test_draft_identity_and_server_owned_fields(draft_api, monkeypatch):
    api = draft_api
    for invalid in (
        {"owner": "bob"},
        {"href": "/spoof"},
        {"status": "running"},
        {"allowed_use": "all"},
        {"question": "   "},
        {"as_of": "today"},
        {"as_of": "2026-12-29T08:30:00"},
    ):
        assert api.post(_DRAFTS, json={**_NEW, **invalid}).status_code == 422
    assert api.get(_DRAFTS).json()["items"] == []
    alice = api.post(_DRAFTS, json=_NEW).json()
    detail = f"{_DRAFTS}/{alice['id']}"
    assert api.patch(detail, json=dict(_EDIT, version="B")).status_code == 422
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
    assert api.get(_DRAFTS).json()["items"] == []
    assert api.post(f"{_DRAFTS}/preview", json=_A).json()["matches"] == []
    assert api.get(detail).status_code == 404
    assert api.patch(detail, json=_EDIT).status_code == 404
    bob = api.post(_DRAFTS, json=_NEW).json()
    assert bob["id"] != alice["id"] and api.get(_DRAFTS).json()["items"] == [bob]
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    assert api.get(_DRAFTS).status_code == 403
    assert api.post(_DRAFTS, json=_NEW).status_code == 403


@pytest.mark.parametrize(
    "reason,status", [("source_denied", 403), ("source_revoked", 403), ("source_missing", 404)]
)
def test_draft_rechecks_access_on_every_read_and_write(draft_api, monkeypatch, reason, status):
    from app.research_web import research_drafts

    api = draft_api
    original = research_drafts.resolve_source
    first = api.post(_DRAFTS, json=_NEW).json()
    second = api.post(_DRAFTS, json=dict(_NEW, **_B, request_id="second", question="B")).json()
    preview = f"{_DRAFTS}/preview"
    assert api.post(preview, json=_A).json()["matches"] == [first]
    detail = f"{_DRAFTS}/{first['id']}"
    store = api.app.state.research.store
    before = store.index.read_bytes()

    def restrict(owner, source_id, version):
        if version == "A":
            raise StoreError("无法读取", reason, status)
        return original(owner, source_id, version)

    monkeypatch.setattr(research_drafts, "resolve_source", restrict)
    api.app.state.research.store = Store(store.root)
    hidden = {"id": first["id"], "status": "draft", "reason": reason}
    assert api.get(detail).json() == hidden
    items = api.get(_DRAFTS).json()["items"]
    assert len(items) == 2 and hidden in items and second in items
    assert first["source"] not in api.get(f"{_DRAFTS}/sources").json()["items"]
    assert first["source"] not in api.post(preview, json=_B).json()["alternatives"]
    for response in (
        api.post(preview, json=_A),
        api.post(_DRAFTS, json=_NEW),
        api.post(_DRAFTS, json=dict(_NEW, request_id="new")),
        api.patch(detail, json=_EDIT),
    ):
        assert response.status_code == status and response.json()["error"]["code"] == reason
        assert (
            first["question"] not in response.text and first["source"]["href"] not in response.text
        )
    assert store.index.read_bytes() == before


def test_draft_write_interruption_rolls_back_before_retry(draft_api, monkeypatch):
    api = draft_api
    store = api.app.state.research.store

    def interrupt(*args):
        raise OSError("simulated write interruption")

    for save, path, body in ((api.post, _DRAFTS, _NEW), (api.patch, None, _EDIT)):
        existing = api.get(_DRAFTS).json()["items"]
        target = path or f"{_DRAFTS}/{existing[0]['id']}"
        before = store.index.read_bytes()
        with monkeypatch.context() as patch:
            patch.setattr("os.replace", interrupt)
            response = save(target, json=body)
        assert response.status_code == 503 and store.index.read_bytes() == before
        assert response.json()["error"]["code"] == "draft_save_failed"
        assert api.get(_DRAFTS).json()["items"] == existing
        saved = save(target, json=body).json()
        assert saved["question"] == body["question"].strip()
        assert save(target, json=body).json() == saved
        assert api.get(_DRAFTS).json()["items"] == [saved]
    api.app.state.research.store = Store(store.root)
    assert api.get(_DRAFTS).json()["items"] == [saved]


def test_draft_preview_accounts_and_stale_tabs(draft_api, tmp_path):
    from fastapi.testclient import TestClient

    from scripts.dev_preview import DevPreviewMiddleware

    preview = DevPreviewMiddleware(draft_api.app, web_port=18088, dev_home=tmp_path)
    origin = "http://127.0.0.1:18088"
    with TestClient(preview, base_url=origin, headers={"Origin": origin}) as api:
        api.cookies.set("rwb_dev_user", "dev-admin")
        assert api.post(_DRAFTS, json=_NEW).status_code == 401
        api.headers["X-RWB-Page-User"] = "dev-admin"
        admin = api.post(_DRAFTS, json=_NEW).json()
        detail = f"{_DRAFTS}/{admin['id']}"
        api.cookies.set("rwb_dev_user", "dev-user")
        assert api.get(detail).status_code == 401
        assert api.post(_DRAFTS, json=_NEW).status_code == 401
        assert api.patch(detail, json=_EDIT).status_code == 401
        api.headers["X-RWB-Page-User"] = "dev-user"
        assert api.get(_DRAFTS).json()["items"] == []
        assert api.get(detail).status_code == 404
        assert api.patch(detail, json=_EDIT).status_code == 404
        user = api.post(_DRAFTS, json=_NEW).json()
        assert user["id"] != admin["id"]
        api.cookies.set("rwb_dev_user", "dev-admin")
        api.headers["X-RWB-Page-User"] = "dev-admin"
        assert api.get(_DRAFTS).json()["items"] == [admin]


def test_draft_capacity_keeps_prior_receipts_replayable(draft_api, monkeypatch):
    from app.research_web import research_drafts

    assert research_drafts.MAX_DRAFT_REQUESTS == 10_000
    api = draft_api
    first = api.post(_DRAFTS, json=_NEW).json()
    detail = f"{_DRAFTS}/{first['id']}"
    store = api.app.state.research.store
    # Preload completed requests so only the boundary edit needs a disk write.
    receipts = store.data["research_drafts"]["alice"]["requests"]
    receipts.update({f"old-{i}": receipts[_NEW["request_id"]] for i in range(9_998)})
    assert len(receipts) == 9_999
    edited = api.patch(detail, json=_EDIT).json()
    assert edited["id"] == first["id"] and edited["question"] == _EDIT["question"]
    assert len(store.data["research_drafts"]["alice"]["requests"]) == 10_000
    before = store.index.read_bytes()
    api.app.state.research.store = Store(store.root)
    for save, target, body in ((api.post, _DRAFTS, _NEW), (api.patch, detail, _EDIT)):
        assert save(target, json=body).json() == edited
        response = save(target, json=dict(body, request_id="overflow", question="新问题"))
        assert response.status_code == 409 and response.json()["error"]["code"] == "draft_capacity"
        assert api.get(_DRAFTS).json()["items"] == [edited]
        assert store.index.read_bytes() == before

    conflict = api.post(_DRAFTS, json=dict(_NEW, question="另一意图"))
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "request_conflict"

    def revoked(owner, source_id, version):
        raise StoreError("已撤权", "source_revoked", 403)

    with monkeypatch.context() as patch:
        patch.setattr(research_drafts, "resolve_source", revoked)
        for response in (api.post(_DRAFTS, json=_NEW), api.patch(detail, json=_EDIT)):
            assert (
                response.status_code == 403 and response.json()["error"]["code"] == "source_revoked"
            )
    assert api.app.state.research.store.data == Store(store.root).data
    assert store.index.read_bytes() == before
    api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
    other = api.post(_DRAFTS, json=_NEW).json()
    assert other["id"] != first["id"] and api.get(_DRAFTS).json()["items"] == [other]


def test_draft_rechecks_revocation_before_request_conflict(draft_api, monkeypatch):
    from app.research_web import research_drafts

    api = draft_api
    first = api.post(_DRAFTS, json=_NEW).json()
    detail = f"{_DRAFTS}/{first['id']}"
    assert api.patch(detail, json=_EDIT).json()["question"] == _EDIT["question"]
    store = api.app.state.research.store
    before = store.index.read_bytes()

    def revoked(owner, source_id, version):
        raise StoreError("已撤权", "source_revoked", 403)

    for save, target, body in ((api.post, _DRAFTS, _NEW), (api.patch, detail, _EDIT)):
        changed = dict(body, question="同一请求键下的新问题")
        conflict = save(target, json=changed)
        assert (
            conflict.status_code == 409 and conflict.json()["error"]["code"] == "request_conflict"
        )
        with monkeypatch.context() as patch:
            patch.setattr(research_drafts, "resolve_source", revoked)
            denied = save(target, json=changed)
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "source_revoked"
        assert store.index.read_bytes() == before
