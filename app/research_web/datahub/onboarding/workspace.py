"""Lazy SQLite-backed resumable Onboarding Workspace & explicit default-source approval (R1/R2/R19).

Design invariants:
- STRICT lazy SQLite initialization: `__init__` performs ZERO filesystem I/O (no mkdir,
  no stat, no sqlite3.connect). Read queries on a non-existent DB return empty results cleanly.
- Resumable state machine:
  `discovered` -> `triaged` -> `paused_for_decision` -> `mapped` -> `verified_l4` ->
  `awaiting_default_approval` -> `promoted` / `rejected`.
- Step checkpointing in `onboarding_step_history` ensures resume after interruption NEVER
  duplicates completed steps or decision items.
- Long-term default-source promotion ALWAYS requires explicit user approval with `actor` and
  `rationale`; unapproved auto-promotion attempts are strictly rejected (`403`), and unverified
  or unresolved tasks are rejected (`409`).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from .admission import evaluate_layered_gates, plan_implementation_tier
from .discovery_triage import (
    CandidateSourceSpec,
    triage_candidate_source,
)
from .doc_mapping import parse_doc_spec, propose_semantic_mappings, verify_equivalence
from .drift_monitor import check_drift

log = get_logger(__name__)

ONBOARDING_STATES: tuple[str, ...] = (
    "discovered",
    "triaged",
    "paused_for_decision",
    "mapped",
    "verified_l4",
    "awaiting_default_approval",
    "promoted",
    "rejected",
)

_SECRET_PATTERN = re.compile(
    r"(?i)(api[_-]?key|token|secret|password|cookie|authorization)\s*[:=]\s*\S+"
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _redact(text: str) -> str:
    return _SECRET_PATTERN.sub(r"\1=[REDACTED]", text)


def _digest_obj(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class OnboardingError(Exception):
    """Structured domain error mapped cleanly to HTTP 4xx responses."""

    def __init__(self, message: str, code: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code


class OnboardingWorkspace:
    """Lazy SQLite-backed resumable state machine for AI autonomous data-source onboarding."""

    def __init__(self, db_path: Path | str) -> None:
        # STRICT LAZY INIT: ZERO filesystem I/O in __init__!
        self._db_path = Path(db_path)
        self._initialized = False

    @property
    def db_path(self) -> Path:
        return self._db_path

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        parent = self._db_path.parent
        parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS onboarding_tasks (
                    task_id TEXT PRIMARY KEY,
                    source_id TEXT NOT NULL,
                    display_name TEXT NOT NULL,
                    state TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS onboarding_step_history (
                    task_id TEXT NOT NULL,
                    step_name TEXT NOT NULL,
                    input_digest TEXT NOT NULL,
                    completed_at TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    PRIMARY KEY (task_id, step_name)
                );
                CREATE TABLE IF NOT EXISTS onboarding_decisions (
                    decision_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    affected_capabilities_json TEXT NOT NULL,
                    blocking INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    resolved_by TEXT,
                    resolved_at TEXT,
                    resolution_note TEXT,
                    PRIMARY KEY (task_id, decision_id)
                );
                CREATE TABLE IF NOT EXISTS onboarding_drift_alerts (
                    alert_id TEXT NOT NULL,
                    task_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    capability_id TEXT NOT NULL,
                    drift_type TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    detected_at TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    PRIMARY KEY (task_id, alert_id)
                );
                CREATE TABLE IF NOT EXISTS default_source_approvals (
                    approval_id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    capability_ids_json TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    approved_at TEXT NOT NULL,
                    rationale TEXT NOT NULL
                );
                """)
            conn.commit()
        finally:
            conn.close()
        if os.name == "posix" and self._db_path.exists():
            try:
                os.chmod(self._db_path, 0o600)
            except OSError:
                pass
        self._initialized = True

    @contextmanager
    def _tx(self):
        self._ensure_initialized()
        conn = sqlite3.connect(str(self._db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=5000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _record_step(
        self,
        conn: sqlite3.Connection,
        task_id: str,
        step_name: str,
        input_digest: str,
        summary: str,
    ) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO onboarding_step_history
            (task_id, step_name, input_digest, completed_at, summary)
            VALUES (?, ?, ?, ?, ?)
            """,
            (task_id, step_name, input_digest, _now_iso(), _redact(summary)),
        )

    def _hydrate_task(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        task_id = str(row["task_id"])
        payload = json.loads(row["payload_json"])

        steps = [
            {
                "step_name": str(s["step_name"]),
                "input_digest": str(s["input_digest"]),
                "completed_at": str(s["completed_at"]),
                "summary": str(s["summary"]),
            }
            for s in conn.execute(
                "SELECT * FROM onboarding_step_history WHERE task_id = ? ORDER BY completed_at ASC",
                (task_id,),
            ).fetchall()
        ]
        decisions = [
            {
                "decision_id": str(d["decision_id"]),
                "category": str(d["category"]),
                "title": str(d["title"]),
                "reason": str(d["reason"]),
                "affected_capabilities": json.loads(d["affected_capabilities_json"]),
                "blocking": bool(d["blocking"]),
                "status": str(d["status"]),
                "resolved_by": d["resolved_by"],
                "resolved_at": d["resolved_at"],
                "resolution_note": d["resolution_note"],
            }
            for d in conn.execute(
                "SELECT * FROM onboarding_decisions WHERE task_id = ? ORDER BY decision_id ASC",
                (task_id,),
            ).fetchall()
        ]
        drift_alerts = [
            json.loads(a["payload_json"])
            for a in conn.execute(
                "SELECT payload_json FROM onboarding_drift_alerts WHERE task_id = ? ORDER BY detected_at DESC",
                (task_id,),
            ).fetchall()
        ]
        approval_row = conn.execute(
            "SELECT * FROM default_source_approvals WHERE task_id = ? ORDER BY approved_at DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        default_approval = (
            {
                "approval_id": str(approval_row["approval_id"]),
                "task_id": str(approval_row["task_id"]),
                "source_id": str(approval_row["source_id"]),
                "capability_ids": json.loads(approval_row["capability_ids_json"]),
                "approved_by": str(approval_row["approved_by"]),
                "approved_at": str(approval_row["approved_at"]),
                "rationale": str(approval_row["rationale"]),
            }
            if approval_row is not None
            else None
        )

        pending_decisions = sum(1 for d in decisions if d["status"] == "pending")
        return {
            "task_id": task_id,
            "source_id": str(row["source_id"]),
            "display_name": str(row["display_name"]),
            "state": str(row["state"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "candidate": payload.get("candidate", {}),
            "triage": payload.get("triage"),
            "doc_spec": payload.get("doc_spec"),
            "mappings": payload.get("mappings", []),
            "equivalence": payload.get("equivalence"),
            "implementation_plan": payload.get("implementation_plan"),
            "verification": payload.get("verification"),
            "decisions": decisions,
            "pending_decisions_count": pending_decisions,
            "drift_alerts": drift_alerts,
            "open_drift_alerts_count": sum(1 for a in drift_alerts if a.get("status") == "open"),
            "default_source_approval": default_approval,
            "completed_steps": steps,
            "last_resume": payload.get("last_resume"),
        }

    def list_tasks(
        self,
        *,
        state: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List onboarding tasks without touching disk if DB has not been created yet."""
        if not self._db_path.exists():
            return []
        bounded = max(1, min(int(limit), 200))
        with self._tx() as conn:
            if state:
                if state not in ONBOARDING_STATES:
                    raise OnboardingError("无效的任务状态筛选", "invalid_onboarding_state", 422)
                rows = conn.execute(
                    "SELECT * FROM onboarding_tasks WHERE state = ? ORDER BY updated_at DESC LIMIT ?",
                    (state, bounded),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM onboarding_tasks ORDER BY updated_at DESC LIMIT ?",
                    (bounded,),
                ).fetchall()
            return [self._hydrate_task(conn, row) for row in rows]

    def get_task(self, task_id: str) -> dict[str, Any]:
        """Return full detail for one onboarding task."""
        if not self._db_path.exists():
            raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?",
                (task_id,),
            ).fetchone()
            if row is None:
                raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
            return self._hydrate_task(conn, row)

    def discover_and_triage(
        self,
        candidate: CandidateSourceSpec,
        *,
        existing_capabilities: set[str] | frozenset[str] | None = None,
        task_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a new onboarding task: `discovered` -> `triaged` / `paused_for_decision` / `rejected`."""
        tid = task_id or f"onb-{uuid4().hex[:12]}"
        triage = triage_candidate_source(candidate, existing_capabilities=existing_capabilities)
        now = _now_iso()

        if triage.verdict == "blocked":
            state = "rejected"
        elif triage.verdict == "partial_pause_decision_queue":
            state = "paused_for_decision"
        else:
            state = "triaged"

        candidate_dict = {
            "source_id": candidate.source_id,
            "display_name": candidate.display_name,
            "doc_url": candidate.doc_url,
            "license_type": triage.license_type,
            "cost_tier": triage.cost_tier,
            "storage_rights": triage.storage_rights,
            "redistribution_rights": triage.redistribution_rights,
            "existing_authorization": candidate.existing_authorization,
            "credential_required": candidate.credential_required,
            "credential_configured": candidate.credential_configured,
            "research_question": _redact(candidate.research_question),
            "capabilities": [
                {
                    "capability_id": c.capability_id,
                    "dataset_name": c.dataset_name,
                    "markets": list(c.markets),
                    "frequency": c.frequency,
                    "adjustment": c.adjustment,
                    "historical_pit": c.historical_pit,
                    "cost_tier": c.cost_tier,
                    "license_type": c.license_type,
                    "requires_new_authorization": c.requires_new_authorization,
                    "independent_upstream": c.independent_upstream,
                    "quality_improvement": c.quality_improvement,
                    "storage_rights": c.storage_rights,
                }
                for c in candidate.capabilities
            ],
        }
        payload = {
            "candidate": candidate_dict,
            "triage": triage.to_dict(),
        }

        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO onboarding_tasks
                (task_id, source_id, display_name, state, created_at, updated_at, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    candidate.source_id,
                    candidate.display_name,
                    state,
                    now,
                    now,
                    json.dumps(payload, ensure_ascii=False),
                ),
            )
            self._record_step(
                conn,
                tid,
                "discover",
                _digest_obj({"source_id": candidate.source_id, "doc_url": candidate.doc_url}),
                f"已登记候选来源 {candidate.display_name}（{candidate.source_id}）",
            )
            self._record_step(
                conn,
                tid,
                "triage",
                _digest_obj(triage.to_dict()),
                triage.summary,
            )
            for item in triage.decision_queue:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO onboarding_decisions
                    (decision_id, task_id, category, title, reason, affected_capabilities_json,
                     blocking, status, resolved_by, resolved_at, resolution_note)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.decision_id,
                        tid,
                        item.category,
                        item.title,
                        item.reason,
                        json.dumps(list(item.affected_capabilities), ensure_ascii=False),
                        1 if item.blocking else 0,
                        item.status,
                        None,
                        None,
                        None,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (tid,)
            ).fetchone()
            assert row is not None
            return self._hydrate_task(conn, row)

    def resolve_decision(
        self,
        task_id: str,
        decision_id: str,
        *,
        action: str,
        actor: str,
        rationale: str = "",
    ) -> dict[str, Any]:
        """Resolve one pending decision item (`approve`, `reject`, `defer`) and advance state."""
        normalized_action = action.strip().lower()
        if normalized_action not in {"approve", "reject", "defer"}:
            raise OnboardingError(
                "决策动作必须为 approve、reject 或 defer", "invalid_decision_action", 422
            )
        actor_clean = actor.strip()
        if not actor_clean:
            raise OnboardingError("决策操作必须记录操作人", "decision_actor_required", 422)
        if not self._db_path.exists():
            raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)

        status_map = {"approve": "approved", "reject": "rejected", "defer": "deferred"}
        new_status = status_map[normalized_action]
        now = _now_iso()

        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
            dec_row = conn.execute(
                "SELECT * FROM onboarding_decisions WHERE task_id = ? AND decision_id = ?",
                (task_id, decision_id),
            ).fetchone()
            if dec_row is None:
                raise OnboardingError("待决事项不存在", "onboarding_decision_not_found", 404)

            conn.execute(
                """
                UPDATE onboarding_decisions
                SET status = ?, resolved_by = ?, resolved_at = ?, resolution_note = ?
                WHERE task_id = ? AND decision_id = ?
                """,
                (new_status, actor_clean, now, _redact(rationale.strip()), task_id, decision_id),
            )
            self._record_step(
                conn,
                task_id,
                f"decision:{decision_id}",
                _digest_obj({"decision_id": decision_id, "action": normalized_action}),
                f"用户 {actor_clean} 对决策项 {decision_id} 执行 {new_status}",
            )

            all_decs = conn.execute(
                "SELECT status, blocking FROM onboarding_decisions WHERE task_id = ?",
                (task_id,),
            ).fetchall()
            current_state = str(row["state"])
            any_rejected_blocking = any(
                d["status"] == "rejected" and d["blocking"] for d in all_decs
            )
            any_pending_blocking = any(
                d["status"] in {"pending", "deferred"} and d["blocking"] for d in all_decs
            )

            if any_rejected_blocking:
                next_state = "rejected"
            elif not any_pending_blocking and current_state == "paused_for_decision":
                next_state = "triaged"
            else:
                next_state = current_state

            conn.execute(
                "UPDATE onboarding_tasks SET state = ?, updated_at = ? WHERE task_id = ?",
                (next_state, now, task_id),
            )
            updated = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            assert updated is not None
            return self._hydrate_task(conn, updated)

    def resume_task(self, task_id: str) -> dict[str, Any]:
        """Resume an interrupted/paused task without duplicating already-completed steps."""
        if not self._db_path.exists():
            raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)

        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
            state = str(row["state"])
            if state == "rejected":
                raise OnboardingError("已拒绝的任务无法恢复推进", "onboarding_task_rejected", 409)

            completed = [
                str(r["step_name"])
                for r in conn.execute(
                    "SELECT step_name FROM onboarding_step_history WHERE task_id = ? ORDER BY completed_at ASC",
                    (task_id,),
                ).fetchall()
            ]
            pending_blocking = conn.execute(
                """
                SELECT COUNT(*) FROM onboarding_decisions
                WHERE task_id = ? AND blocking = 1 AND status IN ('pending', 'deferred')
                """,
                (task_id,),
            ).fetchone()[0]

            payload = json.loads(row["payload_json"])
            next_state = state
            if state == "paused_for_decision" and pending_blocking == 0:
                next_state = "triaged"

            next_recommended_step = "completed"
            if next_state == "paused_for_decision":
                next_recommended_step = "resolve_pending_decisions"
            elif "parse_docs_and_map" not in completed:
                next_recommended_step = "parse_docs_and_map"
            elif "verify_l4" not in completed:
                next_recommended_step = "verify_l4"
            elif next_state in {"verified_l4", "awaiting_default_approval"}:
                next_recommended_step = "explicit_default_approval_if_desired"

            payload["last_resume"] = {
                "resumed_at": _now_iso(),
                "skipped_completed_steps": completed,
                "pending_blocking_decisions": int(pending_blocking),
                "next_recommended_step": next_recommended_step,
            }
            conn.execute(
                "UPDATE onboarding_tasks SET state = ?, updated_at = ?, payload_json = ? WHERE task_id = ?",
                (next_state, _now_iso(), json.dumps(payload, ensure_ascii=False), task_id),
            )
            updated = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            assert updated is not None
            return self._hydrate_task(conn, updated)

    def run_doc_mapping_and_equivalence(
        self,
        task_id: str,
        *,
        capability_id: str,
        doc_url: str,
        doc_spec: dict[str, Any],
        candidate_samples: list[dict[str, Any]],
        golden_samples: list[dict[str, Any]],
        mapping_overrides: dict[str, str] | None = None,
        require_pit: bool = False,
    ) -> dict[str, Any]:
        """Parse docs with provenance, propose mappings, and run golden equivalence verification."""
        if not self._db_path.exists():
            raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)

        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
            state = str(row["state"])
            if state == "rejected":
                raise OnboardingError(
                    "已拒绝的任务不允许执行文档映射", "onboarding_task_rejected", 409
                )

            payload = json.loads(row["payload_json"])
            source_id = str(row["source_id"])

            # Verify whether capability is allowed to proceed (partial pause allows unblocked caps!)
            triage_data = payload.get("triage") or {}
            blocked_caps = set(triage_data.get("blocked_capabilities") or [])
            if capability_id in blocked_caps:
                raise OnboardingError(
                    f"能力 {capability_id} 处于受限拦截状态，不允许映射",
                    "capability_blocked_by_triage",
                    409,
                )

            parsed = parse_doc_spec(
                source_id=source_id,
                capability_id=capability_id,
                doc_url=doc_url,
                spec=doc_spec,
            )
            mappings = propose_semantic_mappings(parsed, overrides=mapping_overrides)
            eq_report = verify_equivalence(
                capability_id=capability_id,
                mappings=mappings,
                candidate_samples=candidate_samples,
                golden_samples=golden_samples,
                require_pit=require_pit,
            )

            payload["doc_spec"] = parsed.to_dict()
            payload["mappings"] = [m.to_dict() for m in mappings]
            payload["equivalence"] = eq_report.to_dict()

            pending_blocking = conn.execute(
                """
                SELECT COUNT(*) FROM onboarding_decisions
                WHERE task_id = ? AND blocking = 1 AND status IN ('pending', 'deferred')
                """,
                (task_id,),
            ).fetchone()[0]
            next_state = "mapped" if pending_blocking == 0 else state

            self._record_step(
                conn,
                task_id,
                "parse_docs_and_map",
                _digest_obj(
                    {
                        "capability_id": capability_id,
                        "doc_url": doc_url,
                        "fields": len(parsed.fields),
                    }
                ),
                f"解析文档 {len(parsed.fields)} 个字段并生成语义映射，{eq_report.summary}",
            )
            conn.execute(
                "UPDATE onboarding_tasks SET state = ?, updated_at = ?, payload_json = ? WHERE task_id = ?",
                (next_state, _now_iso(), json.dumps(payload, ensure_ascii=False), task_id),
            )
            updated = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            assert updated is not None
            return self._hydrate_task(conn, updated)

    def run_plan_and_l4_verification(
        self,
        task_id: str,
        *,
        capability_id: str,
        existing_provider_registered: bool = False,
        protocol: str = "https_rest",
        requires_custom_session: bool = False,
        requires_async_multistage: bool = False,
        requires_local_terminal: bool = False,
        contract_checks: dict[str, bool] | None = None,
    ) -> dict[str, Any]:
        """Select minimal implementation tier and evaluate L1-L4 layered admission gates."""
        if not self._db_path.exists():
            raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)

        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
            state = str(row["state"])
            if state == "rejected":
                raise OnboardingError(
                    "已拒绝的任务无法执行 L4 验证", "onboarding_task_rejected", 409
                )

            payload = json.loads(row["payload_json"])
            source_id = str(row["source_id"])
            doc_dict = payload.get("doc_spec")
            mappings_list = payload.get("mappings") or []
            eq_dict = payload.get("equivalence")

            # Reconstruct lightweight objects for deterministic planner & gate evaluation
            from .doc_mapping import (
                CandidateFieldMapping,
                DocProvenance,
                EquivalenceReport,
                ParsedDocSpec,
                ParsedFieldSpec,
            )

            parsed_doc = None
            if isinstance(doc_dict, dict):
                fields_obj = tuple(
                    ParsedFieldSpec(
                        source_field=f["source_field"],
                        field_type=f["field_type"],
                        unit=f["unit"],
                        currency=f["currency"],
                        description=f["description"],
                        nullable=bool(f["nullable"]),
                        semantic_qualifier=f.get("semantic_qualifier", ""),
                        provenance=DocProvenance(**f["provenance"]),
                    )
                    for f in doc_dict.get("fields", [])
                )
                prov_obj = tuple(DocProvenance(**p) for p in doc_dict.get("provenance_records", []))
                parsed_doc = ParsedDocSpec(
                    source_id=doc_dict["source_id"],
                    capability_id=doc_dict["capability_id"],
                    doc_url=doc_dict["doc_url"],
                    doc_version=doc_dict["doc_version"],
                    extracted_at=doc_dict["extracted_at"],
                    endpoint=doc_dict["endpoint"],
                    method=doc_dict["method"],
                    pagination=doc_dict["pagination"],
                    auth_scheme=doc_dict["auth_scheme"],
                    max_rows=doc_dict.get("max_rows"),
                    adjustment_declared=doc_dict.get("adjustment_declared", "unknown"),
                    pit_declared=doc_dict.get("pit_declared", "unknown"),
                    fields=fields_obj,
                    unknown_attributes=tuple(doc_dict.get("unknown_attributes", ())),
                    security_flags=tuple(doc_dict.get("security_flags", ())),
                    provenance_records=prov_obj,
                )

            mappings_obj = tuple(
                CandidateFieldMapping(
                    source_field=m["source_field"],
                    canonical_field=m["canonical_field"],
                    status=m["status"],
                    source_unit=m["source_unit"],
                    target_unit=m["target_unit"],
                    scale_factor=float(m["scale_factor"]),
                    retain_raw_value=bool(m["retain_raw_value"]),
                    confidence=float(m["confidence"]),
                    rationale=m["rationale"],
                    candidate_alternatives=tuple(m.get("candidate_alternatives", ())),
                    provenance=DocProvenance(**m["provenance"]),
                )
                for m in mappings_list
            )
            eq_obj = None
            if isinstance(eq_dict, dict):
                eq_obj = EquivalenceReport(
                    capability_id=eq_dict["capability_id"],
                    sample_count=int(eq_dict["sample_count"]),
                    field_match_rate=float(eq_dict["field_match_rate"]),
                    numeric_match_rate=float(eq_dict["numeric_match_rate"]),
                    passed=bool(eq_dict["passed"]),
                    matched_fields=tuple(eq_dict.get("matched_fields", ())),
                    missing_fields=tuple(eq_dict.get("missing_fields", ())),
                    unit_scale_mismatches=tuple(eq_dict.get("unit_scale_mismatches", ())),
                    value_mismatches=tuple(eq_dict.get("value_mismatches", ())),
                    pit_gaps=tuple(eq_dict.get("pit_gaps", ())),
                    field_scores=dict(eq_dict.get("field_scores", {})),
                    summary=str(eq_dict.get("summary", "")),
                )

            pending_blocking = conn.execute(
                """
                SELECT COUNT(*) FROM onboarding_decisions
                WHERE task_id = ? AND blocking = 1 AND status IN ('pending', 'deferred')
                """,
                (task_id,),
            ).fetchone()[0]

            plan = plan_implementation_tier(
                source_id=source_id,
                capability_id=capability_id,
                existing_provider_registered=existing_provider_registered,
                protocol=protocol,
                requires_custom_session=requires_custom_session,
                requires_async_multistage=requires_async_multistage,
                requires_local_terminal=requires_local_terminal,
                parsed_doc=parsed_doc,
            )
            report = evaluate_layered_gates(
                source_id=source_id,
                capability_id=capability_id,
                parsed_doc=parsed_doc,
                mappings=mappings_obj,
                equivalence=eq_obj,
                contract_checks=contract_checks,
                has_blocking_decisions=pending_blocking > 0,
            )

            payload["implementation_plan"] = plan.to_dict()
            payload["verification"] = report.to_dict()

            next_state = "verified_l4" if report.admitted_l4 else state
            self._record_step(
                conn,
                task_id,
                "verify_l4",
                _digest_obj({"tier": plan.tier, "verdict": report.verdict}),
                f"实现层级={plan.tier}；{report.summary}",
            )
            conn.execute(
                "UPDATE onboarding_tasks SET state = ?, updated_at = ?, payload_json = ? WHERE task_id = ?",
                (next_state, _now_iso(), json.dumps(payload, ensure_ascii=False), task_id),
            )
            updated = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            assert updated is not None
            return self._hydrate_task(conn, updated)

    def run_drift_check(
        self,
        task_id: str,
        *,
        capability_id: str,
        baseline_schema: dict[str, str],
        observed_schema: dict[str, str],
        baseline_null_rates: dict[str, float] | None = None,
        observed_null_rates: dict[str, float] | None = None,
        baseline_p95_ms: float = 400.0,
        observed_p95_ms: float | None = None,
        baseline_error_rate: float = 0.01,
        observed_error_rate: float | None = None,
        baseline_medians: dict[str, float] | None = None,
        observed_medians: dict[str, float] | None = None,
        official_rename_map: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Run drift monitor for a task and persist structured drift alerts."""
        if not self._db_path.exists():
            raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)

        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
            source_id = str(row["source_id"])

            report = check_drift(
                task_id=task_id,
                source_id=source_id,
                capability_id=capability_id,
                baseline_schema=baseline_schema,
                observed_schema=observed_schema,
                baseline_null_rates=baseline_null_rates,
                observed_null_rates=observed_null_rates,
                baseline_p95_ms=baseline_p95_ms,
                observed_p95_ms=observed_p95_ms,
                baseline_error_rate=baseline_error_rate,
                observed_error_rate=observed_error_rate,
                baseline_medians=baseline_medians,
                observed_medians=observed_medians,
                official_rename_map=official_rename_map,
            )
            for alert in report.alerts:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO onboarding_drift_alerts
                    (alert_id, task_id, source_id, capability_id, drift_type, severity,
                     detected_at, status, payload_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        alert.alert_id,
                        task_id,
                        source_id,
                        capability_id,
                        alert.drift_type,
                        alert.severity,
                        alert.detected_at,
                        alert.status,
                        json.dumps(alert.to_dict(), ensure_ascii=False),
                    ),
                )
            conn.execute(
                "UPDATE onboarding_tasks SET updated_at = ? WHERE task_id = ?",
                (_now_iso(), task_id),
            )
            updated = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            assert updated is not None
            return {
                "report": report.to_dict(),
                "task": self._hydrate_task(conn, updated),
            }

    def promote_default_source(
        self,
        task_id: str,
        *,
        mode: str = "approve",  # "request" | "approve"
        explicit_user_approval: bool = False,
        auto_promote: bool = False,
        actor: str = "",
        rationale: str = "",
        capability_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Request or explicitly approve promotion to long-term default source.

        Strict R1 Option C & R19 guardrails:
        - `auto_promote=True` or `mode == "approve"` without `explicit_user_approval=True` -> 403.
        - Missing `actor` or `rationale` on explicit approval -> 403.
        - Task not yet L4-verified (`verified_l4` / `awaiting_default_approval`) or with unresolved
          blocking decisions -> 409.
        """
        if auto_promote:
            log.warning("datahub_onboarding_auto_promote_rejected", task_id=task_id)
            raise OnboardingError(
                "禁止自动更改长期默认数据源：必须由用户显式审批并记录理由",
                "default_source_auto_promotion_forbidden",
                403,
            )

        if mode not in {"request", "approve"}:
            raise OnboardingError(
                "晋升模式必须为 request 或 approve", "invalid_promotion_mode", 422
            )

        if not self._db_path.exists():
            raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)

        with self._tx() as conn:
            row = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise OnboardingError("接入任务不存在", "onboarding_task_not_found", 404)
            state = str(row["state"])
            payload = json.loads(row["payload_json"])
            verification = payload.get("verification") or {}

            pending_blocking = conn.execute(
                """
                SELECT COUNT(*) FROM onboarding_decisions
                WHERE task_id = ? AND blocking = 1 AND status IN ('pending', 'deferred')
                """,
                (task_id,),
            ).fetchone()[0]

            if state == "rejected":
                raise OnboardingError(
                    "已拒绝的任务禁止晋升为默认数据源", "onboarding_task_rejected", 409
                )
            if pending_blocking > 0:
                raise OnboardingError(
                    "存在未解决的阻塞性授权/许可待决事项，无法晋升默认数据源",
                    "blocking_decisions_unresolved",
                    409,
                )
            if not verification.get("admitted_l4") or state not in {
                "verified_l4",
                "awaiting_default_approval",
                "promoted",
            }:
                raise OnboardingError(
                    "来源尚未通过 L4 准入验证，无法进入长期默认源审批",
                    "onboarding_not_verified_l4",
                    409,
                )

            now = _now_iso()
            if mode == "request":
                conn.execute(
                    "UPDATE onboarding_tasks SET state = ?, updated_at = ? WHERE task_id = ?",
                    ("awaiting_default_approval", now, task_id),
                )
                self._record_step(
                    conn,
                    task_id,
                    "request_default_approval",
                    _digest_obj({"task_id": task_id, "mode": "request"}),
                    "已提交长期默认数据源变更申请，等待用户显式审批。",
                )
                updated = conn.execute(
                    "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
                ).fetchone()
                assert updated is not None
                return self._hydrate_task(conn, updated)

            # mode == "approve"
            if not explicit_user_approval:
                log.warning("datahub_onboarding_unapproved_promotion_rejected", task_id=task_id)
                raise OnboardingError(
                    "未提供用户显式批准（explicit_user_approval=true），拒绝晋升长期默认数据源",
                    "default_source_explicit_approval_required",
                    403,
                )
            actor_clean = actor.strip()
            rationale_clean = rationale.strip()
            if not actor_clean or not rationale_clean:
                raise OnboardingError(
                    "长期默认源审批必须提供审批人（actor）与明确审批理由（rationale）",
                    "default_source_approval_metadata_required",
                    403,
                )

            caps = capability_ids or [str(verification.get("capability_id") or "default")]
            approval_id = f"apr-{uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO default_source_approvals
                (approval_id, task_id, source_id, capability_ids_json, approved_by, approved_at, rationale)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    approval_id,
                    task_id,
                    str(row["source_id"]),
                    json.dumps(caps, ensure_ascii=False),
                    actor_clean,
                    now,
                    _redact(rationale_clean),
                ),
            )
            self._record_step(
                conn,
                task_id,
                "approve_default_promotion",
                _digest_obj({"approval_id": approval_id, "actor": actor_clean, "caps": caps}),
                f"用户 {actor_clean} 显式批准将 {row['source_id']} 晋升为长期默认数据源（{approval_id}）。",
            )
            conn.execute(
                "UPDATE onboarding_tasks SET state = ?, updated_at = ? WHERE task_id = ?",
                ("promoted", now, task_id),
            )
            updated = conn.execute(
                "SELECT * FROM onboarding_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            assert updated is not None
            log.info(
                "datahub_onboarding_default_source_promoted",
                task_id=task_id,
                source_id=str(row["source_id"]),
                approval_id=approval_id,
                actor=actor_clean,
            )
            return self._hydrate_task(conn, updated)
