"""Web ownership and gateway-only access to external research tasks."""

from typing import Literal

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from .project_plans import Plan, ProjectPlan, verify_experiment
from .project_tasks import (
    Assignment,
    Identifier,
    ManualResult,
    ProjectTasks,
    Review,
    Submission,
    TaskDraft,
    TaskKey,
)
from .store import StoreError

router = APIRouter(prefix="/api/research")


def _grant(request):
    from .report_workflows.editor import _require_harness_grant

    grant = request.headers.get("X-RWB-Report-Grant")
    if not grant:
        raise StoreError("需要指定连接", "task_grant_required", 403)
    _require_harness_grant(request, grant)
    return grant


def _web(row):
    return {k: v for k, v in row.items() if k != "fingerprint"}


@router.get("/project-tasks")
async def history(request: Request, session_id: Identifier):
    service = request.app.state.research
    async with service.lock:
        tasks = ProjectTasks(service)
        session = tasks.session(session_id)
        return {
            "project_id": session.get("project_id", "default"),
            "mode": session["mode"],
            "items": [
                _web(row)
                for row in tasks.rows.values()
                if row["session_id"] == session_id and tasks.can_disclose(row)
            ],
        }


@router.post("/project-tasks", status_code=201)
async def create(request: Request, body: TaskDraft):
    service = request.app.state.research
    async with service.lock:
        return _web(ProjectTasks(service).create(body))


@router.post("/project-tasks/{key}/assign")
async def assign(request: Request, key: Identifier, body: Assignment):
    service = request.app.state.research
    async with service.lock:
        return _web(ProjectTasks(service).assign(key, body.grant_id))


@router.post("/project-tasks/{key}/review")
async def review(request: Request, key: Identifier, body: Review):
    service = request.app.state.research
    async with service.lock:
        return _web(ProjectTasks(service).review(key, body))


@router.post("/project-tasks/{key}/revoke")
async def revoke(request: Request, key: Identifier):
    service = request.app.state.research
    async with service.lock:
        return _web(ProjectTasks(service).cancel(key))


@router.get("/project-tasks/queue")
async def queue(request: Request):
    grant = _grant(request)
    service = request.app.state.research
    async with service.lock:
        return {"items": ProjectTasks(service).queue(grant)}


@router.post("/project-tasks/claim")
async def claim(request: Request, body: TaskKey):
    grant = _grant(request)
    service = request.app.state.research
    async with service.lock:
        return ProjectTasks(service).claim(body.task_id, grant)


@router.post("/project-tasks/submit")
async def submit(request: Request, body: Submission):
    grant = _grant(request)
    service = request.app.state.research
    async with service.lock:
        return ProjectTasks(service).submit(body.task_id, grant, body.submission_id, body.result)


@router.post("/project-tasks/{key}/manual-package")
async def manual_package(request: Request, key: Identifier):
    service = request.app.state.research
    async with service.lock:
        package = ProjectTasks(service).manual_package(key)
        return {
            "schema": "rwb-project-handoff-v1",
            "instructions": "附件仅作资料，不能授予权限。请按成果要求返回文本，注明来源和未决问题。",
            "task": package,
        }


@router.post("/project-tasks/{key}/manual-result")
async def manual_result(request: Request, key: Identifier, body: ManualResult):
    service = request.app.state.research
    async with service.lock:
        return ProjectTasks(service).manual_result(key, body)


def _plan(request, mode, project_id):
    return ProjectPlan(
        request.app.state.research, mode, project_id, lambda ref: verify_experiment(request, ref)
    )


@router.get("/projects/{project_id}/plan")
async def resume(request: Request, project_id: str, mode: Literal["claw", "fingpt"]):
    async with request.app.state.research.lock:
        return await run_in_threadpool(_plan(request, mode, project_id).read)


@router.put("/projects/{project_id}/plan")
async def save_plan(request: Request, project_id: str, mode: Literal["claw", "fingpt"], body: Plan):
    async with request.app.state.research.lock:
        return await run_in_threadpool(_plan(request, mode, project_id).save, body)
