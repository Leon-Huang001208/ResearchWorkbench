"""Account-local research handoffs. All calls run under the research service lock."""

import base64
import hashlib
import re
import time
from pathlib import PurePosixPath
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from .claw_projects import ClawProjects
from .store import StoreError

log = get_logger(__name__)
Identifier = Annotated[
    str, Field(pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Selection(Contract):
    session_id: Identifier
    file_id: str = Field(pattern=r"^[a-f0-9]{24}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TaskDraft(Contract):
    request_id: Identifier
    session_id: Identifier
    project_id: str = Field(min_length=1, max_length=64)
    goal: str = Field(min_length=1, max_length=4000)
    as_of: str = Field(min_length=1, max_length=100)
    deliverable: str = Field(min_length=1, max_length=1000)
    files: list[Selection] = Field(default_factory=list, max_length=16)
    grant_id: Identifier | None = None


class Assignment(Contract):
    grant_id: Identifier


class TaskKey(Contract):
    task_id: Identifier


class Review(Contract):
    submission_id: Identifier
    decision: Literal["accepted", "rejected"]


class ManualResult(Contract):
    submission_id: Identifier
    result: str = Field(min_length=1, max_length=10000)


class Submission(ManualResult, TaskKey):
    pass


class ProjectTasks:
    key = "external_project_tasks"

    def __init__(self, research):
        self.research = research
        self.store = research.store

    @property
    def rows(self):
        return self.store.data.get(self.key, {})

    def _save(self, row, status, **changes):
        previous = self.store.data.get(self.key)
        event = {"status": status, "at": time.time()}
        new = {**row, **changes, "status": status, "events": [*row.get("events", []), event]}
        self.store.data[self.key] = {**self.rows, row["id"]: new}
        try:
            self.store.save()
        except (StoreError, OSError) as exc:
            if previous is None:
                self.store.data.pop(self.key, None)
            else:
                self.store.data[self.key] = previous
            log.error("project_task_save_failed", task_id=row["id"])
            raise StoreError("任务保存失败", "project_task_save_failed", 500) from exc
        log.info("project_task_updated", task_id=row["id"], status=status)
        return new

    def session(self, sid):
        from .qa_execution import retired
        from .scenario_handoffs import trusted_context

        session = self.store.session(sid)
        if retired(self.research, session):
            raise StoreError("旧 FinGPT 会话已退役", "fingpt_retired", 410)
        trusted_context(
            self.research,
            sid,
            check_capabilities=False,
            read_only=getattr(self.research, "service_only", False),
        )
        return session

    def _project_session(self, row, sid):
        session = self.session(sid)
        if (
            session["mode"] != row["mode"]
            or session.get("project_id", "default") != row["project_id"]
        ):
            raise StoreError("会话所属项目已变化", "project_changed", 409)
        return session

    def _attachment_chain(self, row, item):
        from .research_web_sources import source_file_identifier

        sid, fid = item["session_id"], item["file_id"]
        chain = []
        seen = set()
        while True:
            if (sid, fid) in seen:
                raise StoreError("引用来源循环", "reference_unavailable", 409)
            seen.add((sid, fid))
            chain.append((sid, fid))
            source = self._project_session(row, sid)
            relative = source["files"].get(fid, "")
            if not relative:
                raise StoreError("引用来源无法确认", "reference_unavailable", 409)
            if PurePosixPath(relative).parts[:2] == ("inputs", "datasets"):
                raise StoreError(
                    "数据集须通过来源鉴权入口读取",
                    "dataset_file_requires_datahub_authorization",
                    403,
                )
            if PurePosixPath(relative).parts[:2] == ("inputs", "methods") or source_file_identifier(
                source, relative
            ):
                raise StoreError(
                    "内部方法和网页证据须保留来源身份，不能作为普通附件委托",
                    "dossier_evidence_alias_denied",
                    403,
                )
            receipt = self.store.data["receipts"].get(f"{sid}:{source.get('delivery_key', '')}", {})
            parts = PurePosixPath(relative).parts
            if parts[:2] == ("outputs", "report-versions") or (
                parts[:1] == ("outputs",) and receipt.get("research_contract")
            ):
                raise StoreError("受控报告请通过报告交付流程处理", "controlled_report_denied", 403)
            refs = source.get("file_references", {})
            if not isinstance(refs, dict):
                raise StoreError("引用来源无法确认", "reference_unavailable", 409)
            if fid not in refs and not re.fullmatch(
                r"inputs/reference-[0-9a-f]{32}\.[^/]+", relative
            ):
                return chain
            ref = refs.get(fid)
            if (
                not isinstance(ref, dict)
                or ref.get("id") != fid
                or ref.get("sha256") != item["sha256"]
                or not isinstance(ref.get("source_session_id"), str)
                or not isinstance(ref.get("source_file_id"), str)
            ):
                log.warning("project_task_reference_unavailable", session_id=sid)
                raise StoreError("引用来源无法确认", "reference_unavailable", 409)
            sid, fid = ref["source_session_id"], ref["source_file_id"]

    def _attachment(self, row, item, remaining):
        selected = None
        for sid, fid in self._attachment_chain(row, item):
            try:
                stream, name = self.store.open_file(sid, fid)
                with stream:
                    data = stream.read(remaining + 1)
            except OSError as exc:
                raise StoreError("资料无法读取", "reference_unavailable", 409) from exc
            if len(data) > remaining:
                raise StoreError("所选资料合计超过 96 KiB", "context_too_large", 413)
            if hashlib.sha256(data).hexdigest() != item["sha256"]:
                raise StoreError("资料已变化，请重新选择", "reference_changed", 409)
            if selected is None:
                selected = (data, name)
        return selected

    def _check_project(self, row):
        project = ClawProjects(self.research, row["mode"]).get(row["project_id"])
        if project["archived"]:
            raise StoreError("项目已归档", "project_archived", 409)
        self._project_session(row, row["session_id"])

    def _check_access(self, row):
        # Queue entries and receipts expose metadata only. Check every source
        # without reopening files or treating a content edit as revocation.
        self._check_project(row)
        for item in row["files"]:
            self._attachment_chain(row, item)

    def can_disclose(self, row):
        try:
            self._check_access(row)
        except StoreError as exc:
            if not 400 <= exc.status < 500:
                raise
            log.debug("project_task_content_hidden", code=exc.code)
            return False
        return True

    def _context(self, row):
        self._check_project(row)
        remaining = 96 * 1024
        files = []
        for item in row["files"]:
            data, name = self._attachment(row, item, remaining)
            remaining -= len(data)
            files.append(
                {
                    "name": name,
                    "sha256": item["sha256"],
                    "base64": base64.b64encode(data).decode("ascii"),
                }
            )
        return files

    def create(self, draft):
        key = draft.request_id
        fingerprint = hashlib.sha256(draft.model_dump_json().encode()).hexdigest()
        if key in self.rows:
            row = self.rows[key]
            if row["fingerprint"] != fingerprint:
                raise StoreError("请求对应其他内容", "task_request_conflict", 409)
            self._check_access(row)
            return row
        session = self.store.session(draft.session_id)
        row = {**draft.model_dump(), "id": key, "mode": session["mode"], "fingerprint": fingerprint}
        if len({(f["session_id"], f["file_id"]) for f in row["files"]}) != len(row["files"]):
            raise StoreError("请勿重复选择同一文件", "duplicate_task_file", 422)
        self._context(row)
        return self._save(row, "waiting")

    def _get(self, key):
        if key not in self.rows:
            raise StoreError("任务不可用", "task_unavailable", 404)
        return self.rows[key]

    def _owned(self, key, grant):
        row = self._get(key)
        if not grant or row["grant_id"] != grant:
            raise StoreError("任务不可用", "task_unavailable", 404)
        return row

    def assign(self, key, grant):
        row = self._get(key)
        if row["status"] != "waiting":
            raise StoreError("任务已领取或结束", "task_conflict", 409)
        self._context(row)
        return self._save(row, "waiting", grant_id=grant)

    def cancel(self, key):
        row = self._get(key)
        if row["status"] not in ("waiting", "claimed"):
            raise StoreError("任务已结束", "task_conflict", 409)
        return self._save_decision(row, "revoked", grant_id=None)

    def _save_decision(self, row, status, **changes):
        visible = self.can_disclose(row)
        saved = self._save(row, status, **changes)
        if visible:
            return saved
        return {
            "id": saved["id"],
            "status": saved["status"],
            "goal": "",
            "as_of": "",
            "deliverable": "",
            "grant_id": None,
            "files": [],
        }

    def queue(self, grant):
        items = []
        for row in self.rows.values():
            if not grant or row["grant_id"] != grant or row["status"] not in ("waiting", "claimed"):
                continue
            if not self.can_disclose(row):
                continue
            items.append({"id": row["id"], "status": row["status"]})
        return items

    def claim(self, key, grant):
        row = self._owned(key, grant)
        if row["status"] not in ("waiting", "claimed"):
            raise StoreError("任务已结束", "task_conflict", 409)
        return self._package(row, manual=False)

    def manual_package(self, key):
        row = self._get(key)
        if row["grant_id"] or not (
            row["status"] == "waiting" or (row["status"] == "claimed" and row.get("manual"))
        ):
            raise StoreError("仅未分配的任务可人工交接", "manual_handoff_conflict", 409)
        return self._package(row, manual=True)

    def _package(self, row, *, manual):
        files = self._context(row)
        if row["status"] == "waiting":
            row = self._save(row, "claimed", manual=manual)
        return {
            **{
                k: row[k]
                for k in ("id", "project_id", "mode", "goal", "as_of", "deliverable", "status")
            },
            "files": files,
        }

    def submit(self, key, grant, submission_id, result):
        return self._receive(self._owned(key, grant), submission_id, result)

    def manual_result(self, key, body):
        row = self._get(key)
        if row["grant_id"] or not row.get("manual"):
            raise StoreError("请先生成人工交接包", "manual_handoff_required", 409)
        return self._receive(row, body.submission_id, body.result)

    def _receive(self, row, submission_id, result):
        key = row["id"]
        if row["status"] in ("received", "accepted", "rejected"):
            self._check_access(row)
            if row["submission_id"] != submission_id or row["result"] != result:
                raise StoreError("已收到其他成果", "submission_conflict", 409)
        elif row["status"] == "claimed":
            self._context(row)
            row = self._save(row, "received", submission_id=submission_id, result=result)
        else:
            raise StoreError("请先领取任务", "task_conflict", 409)
        return {"id": key, "status": "received", "submission_id": submission_id}

    def review(self, key, body):
        row = self._get(key)
        if row.get("submission_id") != body.submission_id or row["status"] not in (
            "received",
            body.decision,
        ):
            raise StoreError("成果版本或核验状态已变化", "review_conflict", 409)
        if row["status"] == body.decision:
            self._check_access(row)
            return row
        if body.decision == "accepted":
            self._context(row)
            return self._save(row, body.decision)
        self.session(row["session_id"])
        return self._save_decision(row, body.decision)
