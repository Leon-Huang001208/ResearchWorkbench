"""Research command admission, immutable snapshots and account-private replay."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from uuid import uuid4

from core.observability import get_logger

from ..research_drafts import ResearchDrafts
from ..store import StoreError
from . import (
    assignments,
    backtest,
    controls,
    coverage,
    data_adapter,
    evidence,
    improvement,
    ledger,
    reproduction,
    review,
    simulation,
    sources,
)
from .contracts import Command, canonical, digest, now, persist

log = get_logger(__name__)
_SECTION = "research_rsi"
_HANDLERS = {
    "extract": evidence,
    "verify": evidence,
    "check_data": coverage,
    "assign_review": assignments,
    "reproduce": reproduction,
    "compare": reproduction,
    "review": review,
    "decide": review,
    "backtest": backtest,
    "freeze": simulation,
    "approve": simulation,
    "start": simulation,
    "event": simulation,
    "reconcile": simulation,
    "resume": simulation,
    "correct": improvement,
    "improve": improvement,
}
# Only these payload fields are edges. IDs inside untrusted event data cannot
# introduce arbitrary dependencies or authorize a decision.
_LINKS = {
    "verify": {"extract_id": "extract"},
    "check_data": {"extract_id": "verify"},
    "reproduce": {"coverage_id": "check_data", "assignment_id": "assign_review"},
    "compare": {"run_ids": "reproduce"},
    "review": {"run_id": "reproduce"},
    "decide": {"review_id": "review"},
    "backtest": {"decision_id": "decide"},
    "freeze": {"backtest_id": "backtest"},
    "approve": {"freeze_id": "freeze"},
    "start": {"approval_id": "approve"},
    "event": {"start_id": "start"},
    "reconcile": {"start_id": "start"},
    "resume": {"start_id": "start", "reconciliation_id": "reconcile"},
    "correct": {"record_id": "check_data"},
    "improve": {
        "start_id": "start",
        "baseline_id": "reproduce",
        "candidate_id": "reproduce",
        "review_id": "review",
    },
}


def _inputs(command: Command, records: list) -> list:
    by_id = {r["id"]: r for r in records}
    inputs = []
    for key, kind in _LINKS.get(command.action, {}).items():
        value = command.payload.get(key)
        ids = value if key == "run_ids" else [value]
        if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
            raise StoreError("请指定前序记录", "invalid_dependency", 422)
        for rid in ids:
            if rid not in by_id or by_id[rid]["action"] != kind:
                raise StoreError("前序记录不存在或版本不符", "invalid_dependency", 409)
            inputs.append(rid)
    if command.action == "verify":
        previous = next(
            (r for r in reversed(records) if r["action"] == "verify" and inputs[0] in r["inputs"]),
            None,
        )
        if previous:
            inputs.append(previous["id"])
    if command.action == "backtest":
        verdict = by_id[inputs[0]]["result"]
        if verdict["status"] != "complete" or verdict["decision"] != "approve":
            raise StoreError("需先取得该版本研究批准", "approval_required", 409)
    return inputs


def _superseded(records: list, attempts: list) -> set:
    invalid = set()
    # A later tuning run may invalidate a previous pass without mutating its
    # original opinion. No attempt identifiers from other projects are exposed.
    runs = {r["id"]: r["result"] for r in records if r["action"] == "reproduce"}
    latest: dict[tuple[str, str], str] = {}
    for r in records:
        action = r["action"]
        if (
            action == "review"
            and r["result"]["conclusion"] == "pass"
            and review.contaminated(runs[r["result"]["run_id"]], attempts)
        ):
            invalid.add(r["id"])
        if action == "correct":
            invalid.update(r["inputs"] + r["result"]["affected"])
        elif action in ("verify", "review", "decide", "approve"):
            key = (action, r["inputs"][0])
            if key in latest:
                invalid.add(latest[key])
            latest[key] = r["id"]
    for r in records:
        if r["action"] not in ("correct", "verify") and invalid.intersection(r["inputs"]):
            invalid.add(r["id"])
    return invalid


@dataclass
class Snapshot:
    draft: dict
    generation: int
    project: dict
    stop: dict
    mode: str
    grant: dict | None
    isolated: set[str]
    attempts: list

    @property
    def revision(self):
        return self.generation + len(self.project["records"])

    @property
    def records(self):
        return [
            r
            for r in self.project["records"]
            if r["generation"] == self.generation and r["id"] not in self.isolated
        ]

    def view(self, count: int | None = None) -> dict:
        if "reason" in self.draft:
            return self.draft
        records = self.project["records"][:count]
        invalid = _superseded(
            [
                r
                for r in records
                if r["generation"] == self.generation and r["id"] not in self.isolated
            ],
            self.attempts,
        )
        history = [
            {**r, "current": r["generation"] == self.generation}
            for r in records
            if r["id"] not in self.isolated
        ]
        current = [r for r in history if r["current"] and r["id"] not in invalid]
        kinds = {r["action"] for r in current}
        allowed = [
            a for a in _HANDLERS if a != "review" and set(_LINKS.get(a, {}).values()) <= kinds
        ]
        if any(r["current"] and r["action"] == "start" for r in history):
            allowed.extend(a for a in ("event", "reconcile") if a not in allowed)
        if self.stop["research_paused"]:
            allowed = [a for a in allowed if a in ("reconcile", "event")]
        if self.draft["source"]["source_id"] == "dividend-sample":
            allowed = []
        view = {
            "draft_id": self.draft["id"],
            "mode": self.mode,
            "revision": self.generation + len(records),
            "records": history,
            "superseded": sorted(invalid),
            "isolated_count": len(records) - len(history),
            "allowed_actions": allowed,
            "controls": self.stop,
            "gaps": [g for r in current for g in r["result"]["gaps"]],
        }
        return assignments.limited(view, self.grant) if self.grant else view


class Research:
    def __init__(self, drafts: ResearchDrafts, daily_host=None):
        self.drafts = drafts
        self.store = drafts.store
        self.actor = drafts.owner
        self.host = {"daily_host": daily_host} if daily_host is not None else {}

    def _data_access(self, owner, records):
        for row in records:
            if row["mode"] != "real":
                continue
            result = row["result"]
            if row["action"] == "check_data":
                window = result
            elif row["action"] == "event" and "signal_window" in result:
                window = result["signal_window"]
            else:
                continue
            if not data_adapter.can_read(self.store, owner, window, **self.host):
                raise StoreError("无法核实数据读取权限", "data_denied", 403)

    def _snapshot(self, owner, draft_id, assignment_id=None) -> Snapshot:
        drafts = ResearchDrafts(self.store, owner)
        row = drafts._row(draft_id)
        draft = drafts._read(row)
        projects = self.store.data.get(_SECTION, {}).get(owner, {})
        project = projects.get(draft_id, {"records": [], "requests": {}})
        mode = "sample" if draft.get("source", {}).get("sample") is True else "real"
        # Snapshot references are immutable. Only the project itself is copied
        # for module execution, not the other projects' journals or documents.
        attempts = [
            r
            for p in projects.values()
            for r in p["records"]
            if r["action"] == "reproduce" and r["mode"] == mode
        ]
        snapshot = Snapshot(
            draft,
            row.get("generation", 0),
            project,
            controls.effective(self.store, owner, draft_id),
            mode,
            None,
            set(),
            attempts,
        )
        if "reason" in draft:
            if assignment_id:
                raise StoreError("复核材料不可用", "source_denied", 403)
            return snapshot
        if any("policy_digest" in r for r in project["records"]):
            policy = sources.extraction_policy(self.store, owner, draft)
            fingerprint = digest(policy) if _permitted(policy) else None
            for r in project["records"]:
                if (
                    "policy_digest" in r and r["policy_digest"] != fingerprint
                ) or snapshot.isolated.intersection(r["inputs"]):
                    snapshot.isolated.add(r["id"])
        self._data_access(
            owner, [r for r in project["records"] if r["id"] not in snapshot.isolated]
        )
        if assignment_id:
            grant = assignments.active(self.store, owner, draft, snapshot.records, assignment_id)
            if self.actor != grant["reviewer_id"]:
                raise StoreError("未获复核权限", "review_denied", 403)
            self._data_access(self.actor, snapshot.records)
            snapshot.grant = grant
        return snapshot

    def view(self, draft_id):
        with self.store.write_lock:
            return self._snapshot(self.actor, draft_id).view()

    def inbox(self):
        items = []
        with self.store.write_lock:
            for owner, draft_id, aid in assignments.find(self.store, self.actor):
                try:
                    snapshot = self._snapshot(owner, draft_id, aid)
                except StoreError:
                    continue
                items.append(
                    {
                        "draft_id": draft_id,
                        "revision": snapshot.revision,
                        "mode": snapshot.mode,
                        **snapshot.grant,
                    }
                )
        return items

    def assignment(self, assignment_id, command=None):
        with self.store.write_lock:
            match = next(assignments.find(self.store, self.actor, assignment_id), None)
            if not match:
                raise StoreError("未找到复核分配", "assignment_missing", 404)
            owner, draft_id, aid = match
            if not command:
                return self._snapshot(owner, draft_id, aid).view()
        return self.execute(draft_id, command, owner=owner, assignment_id=aid)

    def page(self, draft_id, page):
        draft = self.drafts.get(draft_id)
        if "reason" in draft:
            raise StoreError("材料不可读", "source_denied", 403)
        document = sources.read_source(self.store, self.actor, draft)
        with self.store.write_lock:
            if draft != self.drafts.get(draft_id):
                raise StoreError("材料权限或版本已变化", "source_changed", 409)
            for item in document["pages"]:
                if item["page"] == page:
                    return {
                        "source_id": document["source_id"],
                        "version": document["version"],
                        "page": page,
                        "text": item["text"],
                    }
        raise StoreError("未找到原文页", "page_missing", 404)

    def page_image(self, draft_id: str, page: int, *, scale: float = 2.0) -> bytes:
        draft = self.drafts.get(draft_id)
        if "reason" in draft:
            raise StoreError("材料不可读", "source_denied", 403)
        png = sources.render_page_image(self.store, self.actor, draft, page, scale=scale)
        with self.store.write_lock:
            if draft != self.drafts.get(draft_id):
                raise StoreError("材料权限或版本已变化", "source_changed", 409)
        return png

    def _admit(self, snapshot: Snapshot, owner: str, command: Command, key: str):
        if "reason" in snapshot.draft:
            raise StoreError("材料不可读", snapshot.draft["reason"], 403)
        action = command.action
        if action not in _HANDLERS:
            raise StoreError("未知研究操作", "invalid_action", 422)
        if (action == "review") != bool(snapshot.grant):
            raise StoreError("仅独立复核入口可提交复核意见", "review_denied", 403)
        if snapshot.draft["source"]["source_id"] == "dividend-sample":
            raise StoreError("草稿演示材料没有可提取的原文", "source_missing", 404)
        if snapshot.grant and command.payload.get("run_id") not in snapshot.grant["run_ids"]:
            raise StoreError("未获该版本的复核授权", "review_denied", 403)
        receipt = command.replay(snapshot.project["requests"], key, snapshot.revision)
        if receipt:
            return receipt
        records = snapshot.records
        controls.check(snapshot.stop, records, command)
        inputs = _inputs(command, records)
        if action == "review" and command.payload.get("conclusion") == "pass":
            run = next(r["result"] for r in records if r["id"] == inputs[0])
            if review.contaminated(run, snapshot.attempts):
                raise StoreError(
                    "重叠样本已用于调参或开发，不能通过独立复核", "invalid_review", 422
                )
        if action in ("resume", "event") and not controls.is_receipt(command):
            start = next(r["result"] for r in records if r["id"] == inputs[0])
            if ledger.instant(start["expires_at"]) <= datetime.now(UTC):
                raise StoreError(
                    "模拟批准已过期，仅可接收回执、对账或结束", "approval_expired", 409
                )
        if action == "start":
            approval = next(r["result"] for r in records if r["id"] == inputs[0])
            if approval["state"] != "approved" or ledger.instant(
                approval["expires_at"]
            ) <= datetime.now(UTC):
                raise StoreError("模拟批准已过期", "approval_expired", 409)
            for project in self.store.data.get(_SECTION, {}).get(owner, {}).values():
                same_mode = [r for r in project["records"] if r["mode"] == snapshot.mode]
                if simulation.unsettled(same_mode, approval["account"]):
                    raise StoreError(
                        "该模拟账户已有未结运行，请先结束并对账", "account_running", 409
                    )
        if _superseded(records, snapshot.attempts).intersection(inputs) and not controls.is_receipt(
            command
        ):
            raise StoreError("前序证据或批准已变更，请重新验证", "stale_input", 409)
        if action == "assign_review":
            assignments.authorize(self.store, owner, snapshot.draft, command.payload)
        if action in ("reproduce", "decide"):
            aid = (
                command.payload["assignment_id"]
                if action == "reproduce"
                else next(r["result"]["assignment_id"] for r in records if r["id"] == inputs[0])
            )
            grant = assignments.active(self.store, owner, snapshot.draft, records, aid)
            self._data_access(grant["reviewer_id"], records)
        return None

    def execute(self, draft_id, command: Command, *, owner=None, assignment_id=None):
        owner = owner or self.actor
        key = digest([self.actor, draft_id, command.request_id])
        with self.store.write_lock:
            snapshot = self._snapshot(owner, draft_id, assignment_id)
            receipt = self._admit(snapshot, owner, command, key)
            if receipt:
                return snapshot.view(receipt["count"])

        def recheck():
            current = self._snapshot(owner, draft_id, assignment_id)
            replay = self._admit(current, owner, command, key)
            if not replay and (
                current.draft != snapshot.draft
                or current.isolated != snapshot.isolated
                or (current.stop != snapshot.stop and not controls.is_receipt(command))
            ):
                raise StoreError("任务授权或停止范围已变化", "scope_changed", 409)
            return current, replay

        action = command.action
        inputs = _inputs(command, snapshot.records)
        extraction = _Extraction(self.store, owner, key, snapshot, recheck)

        def readiness(field, period, as_of, *, target_market=None):
            with self.store.write_lock:
                stop = controls.effective(self.store, owner, draft_id)
                row = self.drafts._row(draft_id)
                if (
                    stop != snapshot.stop
                    or row.get("generation", 0) != snapshot.generation
                    or self.drafts._read(row) != snapshot.draft
                ):
                    raise StoreError("任务停止范围已变化", "scope_changed", 409)
            return data_adapter.readiness(
                self.store, owner, field, period, as_of, target_market=target_market, **self.host
            )

        context = {
            "owner": owner,
            "actor": self.actor,
            "draft": snapshot.draft,
            "records": deepcopy(snapshot.records),
            "attempts": snapshot.attempts,
            "simulation_invalid": controls.is_receipt(command)
            and inputs[0] in _superseded(snapshot.records, snapshot.attempts),
            "now": now(),
            "mode": snapshot.mode,
            "read_source": partial(sources.read_source, self.store, owner),
            "extract": extraction,
            "readiness": readiness,
            "stop_at": snapshot.stop["stop_at"],
            "simulation_paused": controls.paused(
                snapshot.stop, snapshot.records, command.payload.get("start_id")
            ),
            "verify_account": getattr(self.store, "rsi_verify_account", None),
        }
        if action == "assign_review":
            result = {
                "status": "complete",
                "gaps": [],
                **assignments.authorize(self.store, owner, snapshot.draft, command.payload),
            }
        else:
            result = _HANDLERS[action].apply(action, command.payload, context)
        for link in result.get("inputs", []):
            if link not in inputs and any(r["id"] == link for r in snapshot.records):
                inputs.append(link)
        record = {
            "id": uuid4().hex,
            "action": action,
            "actor": self.actor,
            "created_at": context["now"],
            "mode": snapshot.mode,
            "generation": snapshot.generation,
            "inputs": inputs,
            "result": result,
            "as_of": snapshot.draft["as_of"],
            "question": snapshot.draft["question"],
        }
        if extraction.dispatched:
            record["policy_digest"] = digest(extraction.policy)
            record["dispatch_id"] = key
        size = len(canonical(record))
        with self.store.write_lock:
            current, receipt = recheck()
            if receipt:
                return current.view(receipt["count"])
            # A receipt still lands after a concurrent stop or loss of approval,
            # but cannot certify uninterrupted observation under the old grant.
            if controls.is_receipt(command):
                stopped = current.stop["stop_at"] != snapshot.stop["stop_at"]
                expired = ledger.instant(result["expires_at"]) <= datetime.now(UTC)
                invalid = expired or inputs[0] in _superseded(current.records, current.attempts)
                if invalid:
                    result["invalidated"] = True
                if stopped and result["state"] != "ended":
                    result.update(state="paused", external_stop_at=current.stop["stop_at"])
                elif stopped and result.get("event", {}).get("kind") == "end":
                    result.update(ended_from="paused", external_stop_at=current.stop["stop_at"])
                if stopped or invalid:
                    result.update(observation_complete=False, sample_complete=False)
                    size = len(canonical(record))
            extraction.reauthorize()
            self._data_access(owner, [record])
            project = current.project
            total = project.get("bytes", 0) + size
            # Reserve a separate tail for in-flight receipts and closure if
            # ordinary research fills the project. Emergency stops are stored
            # independently of both limits.
            cleanup = controls.is_receipt(command)
            if (
                size > 2 * 1024**2
                or total > (48 if cleanup else 32) * 1024**2
                or len(project["records"]) >= (12000 if cleanup else 10000)
            ):
                raise StoreError("研究记录容量已达上限", "rsi_capacity", 409)
            records = [*project["records"], record]
            receipt = {"count": len(records), "fingerprint": digest(command.model_dump())}
            updated = {
                "records": records,
                "requests": {**project["requests"], key: receipt},
                "bytes": total,
            }
            account = self.store.data.get(_SECTION, {}).get(owner, {})
            persist(self.store, _SECTION, owner, {**account, draft_id: updated})
            log.info(
                "research_rsi_saved", draft_id=draft_id, action=action, status=result["status"]
            )
            current.project = updated
            if action == "reproduce":
                current.attempts.append(record)
            return current.view()


class _Extraction:
    """Bind a single dispatch to the policy observed before building a prompt."""

    def __init__(self, store, owner, key, snapshot, recheck):
        self.store = store
        self.owner = owner
        self.key = key
        self.snapshot = snapshot
        self.recheck = recheck
        self.policy = None
        self.dispatched = False
        self.paid = False

    def reauthorize(self):
        if self.policy is None:
            return
        latest = sources.extraction_policy(self.store, self.owner, self.snapshot.draft)
        if latest != self.policy or not _permitted(latest):
            raise StoreError("接收方、权限、期限或偏好已变化，结果已隔离", "policy_changed", 403)

    def dispatch(self):
        with self.store.write_lock:
            _, receipt = self.recheck()
            if receipt or self.dispatched:
                raise StoreError("请求已派发", "dispatch_conflict", 409)
            self.reauthorize()
            controls.claim(self.store, self.owner, self.key, self.policy, self.snapshot.draft["id"])
            self.dispatched = True

    def __call__(self, document):
        if self.snapshot.mode == "sample":
            return sources.extract(self.store, self.owner, document)
        policy = sources.extraction_policy(self.store, self.owner, self.snapshot.draft)
        if not _permitted(policy):
            return []
        self.policy = deepcopy(policy)
        self.paid = policy.get("free") is not True
        try:
            if self.paid:
                controls.terms_for(
                    policy.get("limit"), policy.get("upper_bound"), policy.get("failure_charge")
                )
            result = sources.extract(
                self.store, self.owner, document, policy=policy, dispatch=self.dispatch
            )
        except Exception as exc:
            if self.dispatched and self.paid:
                outcome = (
                    "failed"
                    if isinstance(exc, StoreError) and exc.code == "extraction_failed"
                    else "unknown"
                )
                controls.settle(self.store, self.owner, self.key, outcome)
            if isinstance(exc, StoreError) and exc.code in (
                "budget_unset",
                "budget_exceeded",
                "extraction_failed",
                "extraction_unknown",
            ):
                return []
            if isinstance(exc, StoreError):
                raise
            log.warning("research_rsi_extraction_failed")
            return []
        if not self.dispatched:
            return []
        if self.paid:
            if (
                not isinstance(result, dict)
                or type(result.get("amount")) is not int
                or not 0 <= result["amount"] <= policy["upper_bound"]
            ):
                controls.settle(self.store, self.owner, self.key, "unknown")
                return []
            controls.settle(self.store, self.owner, self.key, "success", result["amount"])
            return result.get("items", [])
        return result


def _permitted(policy):
    try:
        return (
            policy["allowed"] is True
            and isinstance(policy["recipient"], str)
            and policy["recipient"].strip()
            and policy["preference_version"] not in (None, "")
            and datetime.fromisoformat(policy["expires_at"]) > datetime.now(UTC)
        )
    except (KeyError, ValueError, TypeError):
        return False
