"""Explicit long-term plans in the current account. Reading never dispatches work."""

from importlib import import_module
from typing import Annotated

from pydantic import Field

from core.observability import get_logger

from .claw_projects import ClawProjects
from .project_tasks import Contract, Identifier, ProjectTasks
from .store import StoreError

log = get_logger(__name__)
Line = Annotated[str, Field(min_length=1, max_length=500)]


class ExperimentRef(Contract):
    experiment_id: str = Field(pattern=r"^exp_[a-f0-9]{16}$")
    frozen_version: str = Field(pattern=r"^v[1-9][0-9]{0,9}:[a-f0-9]{64}$")


class Plan(Contract):
    revision: int = Field(ge=0)
    goal: str = Field(min_length=1, max_length=4000)
    # A label in this account, never a principal or an access grant.
    owner: str = Field(min_length=1, max_length=120)
    milestones: list[Line] = Field(default_factory=list, max_length=50)
    todos: list[Line] = Field(default_factory=list, max_length=100)
    sessions: list[Identifier] = Field(default_factory=list, max_length=50)
    tasks: list[Identifier] = Field(default_factory=list, max_length=50)
    experiments: list[ExperimentRef] = Field(default_factory=list, max_length=8)


def verify_experiment(request, ref):
    try:
        api = import_module(".strategy_experiments", __package__)
    except ModuleNotFoundError as exc:
        if exc.name != f"{__package__}.strategy_experiments":
            raise
        log.warning("project_experiment_module_unavailable")
        return False
    try:
        principal = api.resolve_authorized_principal(request)
        verdict = api.verify_experiment_access(
            api._resolve_store(request),
            principal=principal,
            revocation_check=lambda current: api.resolve_authorized_principal(request) == current,
            **ref.model_dump(),
        )
    except api.StrategyExperimentError as exc:
        if exc.status >= 500:
            log.error("project_experiment_check_failed")
            raise StoreError("实验校验暂不可用", "experiment_check_failed", 503) from exc
        return False
    return (
        verdict.visible
        and verdict.valid
        and verdict.integrity_ok
        and verdict.experiment_id == ref.experiment_id
        and verdict.frozen_version == ref.frozen_version
    )


class ProjectPlan:
    key = "research_project_plans"

    def __init__(self, research, mode, pid, verify=None):
        self.projects = ClawProjects(research, mode)
        self.tasks = ProjectTasks(research)
        self.store = research.store
        self.pid = pid
        self.slot = f"{mode}:{pid}"
        self.verify = verify

    def _current(self):
        if self.pid == "default" or self.projects.get(self.pid)["archived"]:
            raise StoreError("请选择未归档的长期项目", "project_plan_unavailable", 409)
        return self.store.data.get(self.key, {}).get(self.slot, {"revision": 0})

    def _reference(self, key, *, task):
        try:
            row = self.tasks.rows.get(key) if task else None
            if task and (
                not row or row["project_id"] != self.pid or row["mode"] != self.projects.mode
            ):
                return None
            if not row:
                session = self.tasks.session(key)
                if session["mode"] != self.projects.mode or session.get("project_id") != self.pid:
                    return None
                return key
            # Revalidate the original attachments and their entire provenance chain.
            self.tasks._context(row)
            return {
                field: row[field] for field in ("id", "status", "submission_id") if field in row
            }
        except StoreError as exc:
            if exc.status >= 500:
                raise
            return None

    def _view(self, plan):
        sessions = [sid for sid in plan.sessions if self._reference(sid, task=False)]
        receipts = [row for key in plan.tasks if (row := self._reference(key, task=True))]
        experiments = [
            ref.model_dump() for ref in plan.experiments if self.verify and self.verify(ref)
        ]
        return {
            **plan.model_dump(exclude={"sessions", "tasks", "experiments"}),
            "sessions": sessions,
            "tasks": [row["id"] for row in receipts],
            "receipts": receipts,
            "experiments": experiments,
            "needs_review": len(sessions) != len(plan.sessions)
            or len(receipts) != len(plan.tasks)
            or len(experiments) != len(plan.experiments),
        }

    def read(self):
        row = self._current()
        return self._view(Plan.model_validate(row)) if row["revision"] else row

    def save(self, plan):
        if self._current()["revision"] != plan.revision:
            raise StoreError("项目计划已变化", "project_plan_changed", 409)
        for ids in (plan.sessions, plan.tasks, [ref.experiment_id for ref in plan.experiments]):
            if len(set(ids)) != len(ids):
                raise StoreError("请勿重复引用", "duplicate_project_reference", 422)
        updated = plan.model_copy(update={"revision": plan.revision + 1})
        view = self._view(updated)
        if view["needs_review"]:
            raise StoreError("引用不可用，请重新选择", "project_reference_unavailable", 409)
        previous = self.store.data.get(self.key)
        self.store.data[self.key] = {**(previous or {}), self.slot: updated.model_dump()}
        try:
            self.store.save()
        except (StoreError, OSError) as exc:
            if previous is None:
                self.store.data.pop(self.key, None)
            else:
                self.store.data[self.key] = previous
            log.error("research_project_plan_save_failed")
            raise StoreError("项目计划保存失败", "project_plan_save_failed", 500) from exc
        log.info("research_project_plan_saved", revision=updated.revision)
        return view
