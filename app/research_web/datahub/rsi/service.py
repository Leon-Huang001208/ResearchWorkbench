"""Thread-safe orchestration service for DataHub Tool-Contract RSI."""

from __future__ import annotations

import sqlite3
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from .diagnoser import diagnose_friction_events
from .models import (
    FRICTION_OUTCOMES,
    OUTCOMES,
    RsiError,
    RsiOverlaySnapshot,
    ToolFrictionEvent,
    now_iso,
    redact_text,
    sanitize_sample_args,
)
from .store import MAX_TELEMETRY_ROWS, RsiStore
from .verifier import verify_proposal

log = get_logger(__name__)

_OUTCOME_SET = frozenset(OUTCOMES)


def _normalize_str_tuple(items: Sequence[Any] | None) -> tuple[str, ...]:
    if not items:
        return ()
    out: list[str] = []
    for item in items:
        if isinstance(item, dict):
            text = str(item.get("field") or item.get("message") or "").strip()
        else:
            text = str(item).strip()
        if text:
            out.append(text[:120])
    return tuple(out)


class DataHubRSIService:
    """Lazy, thread-safe RSI service coordinating telemetry, diagnosis, verification & overlays."""

    def __init__(
        self,
        db_path: Path | str | None = None,
        *,
        auto_eval_cooldown_sec: float = 60.0,
        auto_eval_min_events: int = 3,
    ) -> None:
        # STRICT LAZY INIT: ZERO filesystem I/O in __init__!
        self._store = RsiStore(db_path)
        self._lock = threading.RLock()
        self._overlay_cache: RsiOverlaySnapshot | None = None
        self._revision: int = 0
        self._auto_eval_cooldown_sec = max(0.0, float(auto_eval_cooldown_sec))
        self._auto_eval_min_events = max(1, int(auto_eval_min_events))
        self._last_auto_eval_ts: dict[str, float] = {}
        self._friction_since_eval: dict[str, int] = defaultdict(int)

    @property
    def db_path(self) -> Path | None:
        return self._store.db_path

    def _invalidate_overlay_locked(self) -> None:
        self._revision += 1
        self._overlay_cache = None

    def get_overlay_snapshot(self) -> RsiOverlaySnapshot:
        """Return cached immutable snapshot of currently active RSI overlays."""
        with self._lock:
            if self._overlay_cache is not None:
                return self._overlay_cache

            active = self._store.list_proposals(status="active", limit=500)
            if not active:
                snap = RsiOverlaySnapshot(
                    alias_maps={},
                    drop_fields={},
                    instruction_notes={},
                    fallback_hints={},
                    active_proposal_ids={},
                    revision=self._revision,
                )
                self._overlay_cache = snap
                return snap

            alias_maps: dict[str, dict[str, str]] = {}
            drop_fields_acc: dict[str, list[str]] = defaultdict(list)
            notes_acc: dict[str, list[str]] = defaultdict(list)
            fallback_hints: dict[tuple[str, str], str] = {}
            active_ids_acc: dict[str, list[str]] = defaultdict(list)

            # Deterministic oldest-first ordering so newer activations don't randomly shuffle
            ordered = sorted(active, key=lambda p: (p.created_at, p.proposal_id))
            for prop in ordered:
                tool = prop.tool_name
                active_ids_acc[tool].append(prop.proposal_id)
                if prop.kind == "alias_mapping":
                    src = str(prop.patch.get("from_field") or "").strip()
                    dst = str(prop.patch.get("to_field") or "").strip()
                    if src and dst:
                        alias_maps.setdefault(tool, {})[src] = dst
                elif prop.kind == "drop_unknown_field":
                    fld = str(prop.patch.get("field") or "").strip()
                    if fld and fld not in drop_fields_acc[tool]:
                        drop_fields_acc[tool].append(fld)
                elif prop.kind == "instruction_note":
                    note = str(prop.patch.get("note") or "").strip()
                    if note and note not in notes_acc[tool]:
                        notes_acc[tool].append(note)
                elif prop.kind == "fallback_guidance":
                    code = str(prop.patch.get("error_code") or "").strip()
                    guidance = str(prop.patch.get("guidance") or "").strip()
                    if code and guidance:
                        fallback_hints[(tool, code)] = guidance

            snap = RsiOverlaySnapshot(
                alias_maps=alias_maps,
                drop_fields={k: tuple(v) for k, v in drop_fields_acc.items()},
                instruction_notes={k: tuple(v) for k, v in notes_acc.items()},
                fallback_hints=fallback_hints,
                active_proposal_ids={k: tuple(v) for k, v in active_ids_acc.items()},
                revision=self._revision,
            )
            self._overlay_cache = snap
            return snap

    def record_invocation(
        self,
        *,
        tool_name: str,
        outcome: str,
        error_code: str = "",
        missing_fields: Sequence[str] | None = None,
        unknown_fields: Sequence[str] | None = None,
        invalid_fields: Sequence[Any] | None = None,
        adjustments: Sequence[str] | None = None,
        arg_keys: Sequence[str] | None = None,
        sample_args: dict[str, Any] | None = None,
        provider: str = "",
        market_hint: str = "",
        client_hint: str = "",
        latency_ms: int = 0,
    ) -> ToolFrictionEvent | None:
        """Record a DataHub tool invocation telemetry event. Never raises."""
        try:
            clean_tool = str(tool_name or "").strip()
            if not clean_tool:
                return None
            clean_outcome = str(outcome or "runtime_error").strip()
            if clean_outcome not in _OUTCOME_SET:
                clean_outcome = "runtime_error"

            sanitized_args = sanitize_sample_args(sample_args)
            derived_keys = (
                _normalize_str_tuple(arg_keys)
                if arg_keys is not None
                else tuple(sorted(sanitized_args.keys()))
            )

            event = ToolFrictionEvent(
                event_id=f"evt-{uuid4().hex[:14]}",
                recorded_at=now_iso(),
                tool_name=clean_tool,
                outcome=clean_outcome,
                error_code=redact_text(str(error_code or "").strip(), max_len=120),
                missing_fields=_normalize_str_tuple(missing_fields),
                unknown_fields=_normalize_str_tuple(unknown_fields),
                invalid_fields=_normalize_str_tuple(invalid_fields),
                adjustments=_normalize_str_tuple(adjustments),
                arg_keys=derived_keys,
                sample_args=sanitized_args,
                provider=str(provider or "").strip()[:64],
                market_hint=str(market_hint or "").strip().upper()[:32],
                client_hint=str(client_hint or "").strip()[:64],
                latency_ms=max(0, int(latency_ms)),
            )
            self._store.append_event(event)
            if clean_outcome in FRICTION_OUTCOMES:
                with self._lock:
                    self._friction_since_eval[clean_tool] += 1
            return event
        except (
            OSError,
            sqlite3.Error,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
            RsiError,
        ) as exc:
            log.warning(
                "datahub_rsi_record_invocation_failed",
                tool_name=tool_name,
                error_type=type(exc).__name__,
            )
            return None

    def maybe_auto_evaluate(self, tool_name: str) -> bool:
        """Throttled auto-evaluation triggered after repeated friction on a tool. Never raises."""
        try:
            clean_tool = str(tool_name or "").strip()
            if not clean_tool:
                return False
            now_mono = time.monotonic()
            with self._lock:
                if self._friction_since_eval.get(clean_tool, 0) < self._auto_eval_min_events:
                    return False
                last_ts = self._last_auto_eval_ts.get(clean_tool)
                if last_ts is not None and (now_mono - last_ts) < self._auto_eval_cooldown_sec:
                    return False
                self._last_auto_eval_ts[clean_tool] = now_mono
                self._friction_since_eval[clean_tool] = 0

            self.evaluate_cycle(
                auto_apply_low_risk=True,
                min_occurrences=self._auto_eval_min_events,
                actor="rsi_auto",
                tool_name=clean_tool,
            )
            return True
        except (
            OSError,
            sqlite3.Error,
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
            RsiError,
        ) as exc:
            log.warning(
                "datahub_rsi_auto_evaluate_failed",
                tool_name=tool_name,
                error_type=type(exc).__name__,
            )
            return False

    def get_telemetry(
        self,
        tool_name: str | None = None,
        outcome: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        events = self._store.list_events(tool_name=tool_name, outcome=outcome, limit=limit)
        return [ev.to_dict() for ev in events]

    def list_proposals(
        self,
        status: str | None = None,
        tool_name: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        proposals = self._store.list_proposals(status=status, tool_name=tool_name, limit=limit)
        return [p.to_dict() for p in proposals]

    def get_proposal(self, proposal_id: str) -> dict[str, Any]:
        proposal = self._store.get_proposal(proposal_id)
        if proposal is None:
            raise RsiError("proposal_not_found", f"未找到自进化提案 `{proposal_id}`", 404)
        return proposal.to_dict()

    def get_status(self) -> dict[str, Any]:
        """Return aggregated RSI telemetry KPIs, friction leaderboard, and recent audits."""
        with self._lock:
            events = self._store.list_events(limit=MAX_TELEMETRY_ROWS)
            proposals = self._store.list_proposals(limit=1000)
            recent_audits = self._store.list_audit_log(limit=20)

        counts: Counter[str] = Counter()
        per_tool: dict[str, dict[str, Any]] = {}
        tool_errors: dict[str, Counter[str]] = defaultdict(Counter)

        for ev in events:
            counts[ev.outcome] += 1
            entry = per_tool.setdefault(
                ev.tool_name,
                {
                    "tool_name": ev.tool_name,
                    "calls": 0,
                    "violations": 0,
                    "normalized": 0,
                    "runtime_errors": 0,
                    "empty_count": 0,
                },
            )
            entry["calls"] += 1
            if ev.outcome == "contract_violation":
                entry["violations"] += 1
            elif ev.outcome == "normalized_ok":
                entry["normalized"] += 1
            elif ev.outcome == "runtime_error":
                entry["runtime_errors"] += 1
            elif ev.outcome == "empty_result":
                entry["empty_count"] += 1
            if ev.error_code:
                tool_errors[ev.tool_name][ev.error_code] += 1

        total_events = len(events)
        ok_count = counts["ok"]
        normalized_count = counts["normalized_ok"]
        violation_count = counts["contract_violation"]
        runtime_error_count = counts["runtime_error"]
        empty_count = counts["empty_result"]
        friction_total = violation_count + runtime_error_count + empty_count
        friction_rate = round(friction_total / total_events, 4) if total_events > 0 else 0.0

        top_friction_tools: list[dict[str, Any]] = []
        for tool_name, stats in per_tool.items():
            stats["top_error_codes"] = [code for code, _ in tool_errors[tool_name].most_common(5)]
            top_friction_tools.append(stats)

        top_friction_tools.sort(
            key=lambda item: (
                item["violations"] + item["runtime_errors"] + item["empty_count"],
                item["normalized"],
                item["calls"],
            ),
            reverse=True,
        )

        active_rules_count = sum(1 for p in proposals if p.status == "active")
        pending_proposals_count = sum(1 for p in proposals if p.status in {"pending", "verified"})
        rolled_back_count = sum(1 for p in proposals if p.status == "rolled_back")

        return {
            "total_events": total_events,
            "ok_count": ok_count,
            "normalized_count": normalized_count,
            "violation_count": violation_count,
            "runtime_error_count": runtime_error_count,
            "empty_count": empty_count,
            "friction_rate": friction_rate,
            "active_rules_count": active_rules_count,
            "pending_proposals_count": pending_proposals_count,
            "rolled_back_count": rolled_back_count,
            "top_friction_tools": top_friction_tools[:15],
            "recent_audits": recent_audits,
            "overlay_revision": self._revision,
        }

    def evaluate_cycle(
        self,
        auto_apply_low_risk: bool = True,
        min_occurrences: int = 2,
        actor: str = "rsi_engine",
        *,
        tool_name: str | None = None,
    ) -> dict[str, Any]:
        """Run diagnosis -> sandbox verification -> optional low-risk auto-activation cycle."""
        clean_actor = str(actor or "rsi_engine").strip() or "rsi_engine"
        with self._lock:
            events = self._store.list_events(tool_name=tool_name, limit=MAX_TELEMETRY_ROWS)
            # Chronological order for clustering
            events_chron = list(reversed(events))
            candidates = diagnose_friction_events(events_chron, min_occurrences=min_occurrences)

            created_list: list[dict[str, Any]] = []
            verified_list: list[dict[str, Any]] = []
            auto_activated_list: list[dict[str, Any]] = []
            pending_review_list: list[dict[str, Any]] = []
            failed_verification_list: list[dict[str, Any]] = []

            event_index = {ev.event_id: ev for ev in events_chron}
            snapshot = self.get_overlay_snapshot()

            for cand in candidates:
                existing = self._store.get_proposal_by_fingerprint(cand.fingerprint)
                now = now_iso()

                if existing is not None:
                    # Respect terminal/user-decided states: never silently re-activate
                    if existing.status in {"active", "rejected", "rolled_back"}:
                        continue
                    proposal = replace(
                        existing,
                        evidence_count=max(existing.evidence_count, cand.evidence_count),
                        sample_event_ids=cand.sample_event_ids or existing.sample_event_ids,
                        updated_at=now,
                    )
                    self._store.save_proposal(proposal)
                else:
                    proposal = cand
                    self._store.save_proposal(proposal)
                    self._store.append_audit(
                        proposal_id=proposal.proposal_id,
                        action="created",
                        actor=clean_actor,
                        rationale=proposal.summary,
                        details={
                            "tool_name": proposal.tool_name,
                            "kind": proposal.kind,
                            "risk_level": proposal.risk_level,
                            "evidence_count": proposal.evidence_count,
                        },
                    )
                    created_list.append(proposal.to_dict())

                sample_events = [
                    event_index[eid] for eid in proposal.sample_event_ids if eid in event_index
                ]
                report = verify_proposal(proposal, sample_events, snapshot)
                report_dict = report.to_dict()

                if report.passed:
                    if (
                        auto_apply_low_risk
                        and proposal.auto_eligible
                        and proposal.risk_level == "low"
                    ):
                        activated = replace(
                            proposal,
                            status="active",
                            verification=report_dict,
                            updated_at=now_iso(),
                            decided_by=clean_actor,
                            decided_at=now_iso(),
                            rationale="低风险提案经沙箱验证通过并自动生效",
                        )
                        self._store.save_proposal(activated)
                        self._store.append_audit(
                            proposal_id=activated.proposal_id,
                            action="verified",
                            actor=clean_actor,
                            rationale=report.summary,
                            details={
                                "replayed_samples": report.replayed_samples,
                                "passed_samples": report.passed_samples,
                            },
                        )
                        self._store.append_audit(
                            proposal_id=activated.proposal_id,
                            action="auto_activated",
                            actor=clean_actor,
                            rationale=activated.rationale,
                            details={"tool_name": activated.tool_name, "kind": activated.kind},
                        )
                        self._invalidate_overlay_locked()
                        snapshot = self.get_overlay_snapshot()
                        auto_activated_list.append(activated.to_dict())
                        verified_list.append(activated.to_dict())
                    else:
                        verified_prop = replace(
                            proposal,
                            status="verified",
                            verification=report_dict,
                            updated_at=now_iso(),
                        )
                        self._store.save_proposal(verified_prop)
                        self._store.append_audit(
                            proposal_id=verified_prop.proposal_id,
                            action="verified",
                            actor=clean_actor,
                            rationale=report.summary,
                            details={
                                "replayed_samples": report.replayed_samples,
                                "passed_samples": report.passed_samples,
                                "requires_approval": True,
                            },
                        )
                        verified_list.append(verified_prop.to_dict())
                        pending_review_list.append(verified_prop.to_dict())
                else:
                    failed_prop = replace(
                        proposal,
                        status="pending",
                        verification=report_dict,
                        updated_at=now_iso(),
                    )
                    self._store.save_proposal(failed_prop)
                    failed_verification_list.append(failed_prop.to_dict())

            all_proposals = self._store.list_proposals(limit=1000)
            active_count = sum(1 for p in all_proposals if p.status == "active")
            pending_count = sum(1 for p in all_proposals if p.status in {"pending", "verified"})

            log.info(
                "datahub_rsi_evaluate_cycle_completed",
                actor=clean_actor,
                scanned_events=len(events_chron),
                created_count=len(created_list),
                auto_activated=len(auto_activated_list),
                pending_review=len(pending_review_list),
                failed_verification=len(failed_verification_list),
            )
            return {
                "evaluated_at": now_iso(),
                "scanned_events": len(events_chron),
                "created": created_list,
                "verified": verified_list,
                "auto_activated": auto_activated_list,
                "pending_review": pending_review_list,
                "failed_verification": failed_verification_list,
                "active_rules_count": active_count,
                "pending_proposals_count": pending_count,
                "overlay_revision": self._revision,
            }

    def approve_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        rationale: str = "",
    ) -> dict[str, Any]:
        """Explicitly approve and activate a pending/verified RSI proposal."""
        clean_actor = str(actor or "").strip()
        if not clean_actor:
            raise RsiError("actor_required", "批准操作必须提供明确操作人 actor", 400)
        clean_rationale = redact_text(str(rationale or "").strip(), max_len=300)

        with self._lock:
            proposal = self._store.get_proposal(proposal_id)
            if proposal is None:
                raise RsiError("proposal_not_found", f"未找到自进化提案 `{proposal_id}`", 404)
            if proposal.status == "active":
                raise RsiError(
                    "proposal_already_active", f"提案 `{proposal_id}` 已处于生效状态", 409
                )
            if proposal.status not in {"pending", "verified"}:
                raise RsiError(
                    "proposal_invalid_state",
                    f"当前状态 `{proposal.status}` 不允许直接批准生效",
                    409,
                )

            sample_events = self._store.get_events_by_ids(proposal.sample_event_ids)
            snapshot = self.get_overlay_snapshot()
            report = verify_proposal(proposal, sample_events, snapshot)
            if not report.passed:
                updated_failed = replace(
                    proposal,
                    verification=report.to_dict(),
                    updated_at=now_iso(),
                )
                self._store.save_proposal(updated_failed)
                raise RsiError(
                    "proposal_verification_failed",
                    f"提案 `{proposal_id}` 未通过沙箱验证，拒绝激活：{report.summary}",
                    409,
                )

            now = now_iso()
            activated = replace(
                proposal,
                status="active",
                verification=report.to_dict(),
                updated_at=now,
                decided_by=clean_actor,
                decided_at=now,
                rationale=clean_rationale or "用户人工审批通过并激活",
            )
            self._store.save_proposal(activated)
            self._store.append_audit(
                proposal_id=activated.proposal_id,
                action="approved",
                actor=clean_actor,
                rationale=activated.rationale,
                details={
                    "tool_name": activated.tool_name,
                    "kind": activated.kind,
                    "risk_level": activated.risk_level,
                },
            )
            self._invalidate_overlay_locked()
            log.info(
                "datahub_rsi_proposal_approved",
                proposal_id=activated.proposal_id,
                tool_name=activated.tool_name,
                kind=activated.kind,
                actor=clean_actor,
            )
            return activated.to_dict()

    def reject_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        rationale: str = "",
    ) -> dict[str, Any]:
        """Reject a pending or verified proposal so it will not be auto-activated."""
        clean_actor = str(actor or "").strip()
        if not clean_actor:
            raise RsiError("actor_required", "拒绝操作必须提供明确操作人 actor", 400)
        clean_rationale = redact_text(str(rationale or "").strip(), max_len=300)

        with self._lock:
            proposal = self._store.get_proposal(proposal_id)
            if proposal is None:
                raise RsiError("proposal_not_found", f"未找到自进化提案 `{proposal_id}`", 404)
            if proposal.status == "active":
                raise RsiError(
                    "proposal_active_use_rollback",
                    f"提案 `{proposal_id}` 已生效，请使用回滚（rollback）操作停用",
                    409,
                )
            if proposal.status == "rejected":
                raise RsiError("proposal_already_rejected", f"提案 `{proposal_id}` 已被拒绝", 409)

            now = now_iso()
            rejected = replace(
                proposal,
                status="rejected",
                updated_at=now,
                decided_by=clean_actor,
                decided_at=now,
                rationale=clean_rationale or "用户人工拒绝",
            )
            self._store.save_proposal(rejected)
            self._store.append_audit(
                proposal_id=rejected.proposal_id,
                action="rejected",
                actor=clean_actor,
                rationale=rejected.rationale,
                details={"tool_name": rejected.tool_name, "kind": rejected.kind},
            )
            log.info(
                "datahub_rsi_proposal_rejected",
                proposal_id=rejected.proposal_id,
                tool_name=rejected.tool_name,
                actor=clean_actor,
            )
            return rejected.to_dict()

    def rollback_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        rationale: str = "",
    ) -> dict[str, Any]:
        """Roll back an active proposal and immediately invalidate compiled overlays."""
        clean_actor = str(actor or "").strip()
        if not clean_actor:
            raise RsiError("actor_required", "回滚操作必须提供明确操作人 actor", 400)
        clean_rationale = redact_text(str(rationale or "").strip(), max_len=300)

        with self._lock:
            proposal = self._store.get_proposal(proposal_id)
            if proposal is None:
                raise RsiError("proposal_not_found", f"未找到自进化提案 `{proposal_id}`", 404)
            if proposal.status != "active":
                raise RsiError(
                    "proposal_not_active",
                    f"仅已生效提案支持回滚（当前状态：`{proposal.status}`）",
                    409,
                )

            now = now_iso()
            rolled_back = replace(
                proposal,
                status="rolled_back",
                updated_at=now,
                decided_by=clean_actor,
                decided_at=now,
                rationale=clean_rationale or "用户回滚停用",
            )
            self._store.save_proposal(rolled_back)
            self._store.append_audit(
                proposal_id=rolled_back.proposal_id,
                action="rolled_back",
                actor=clean_actor,
                rationale=rolled_back.rationale,
                details={"tool_name": rolled_back.tool_name, "kind": rolled_back.kind},
            )
            self._invalidate_overlay_locked()
            log.info(
                "datahub_rsi_proposal_rolled_back",
                proposal_id=rolled_back.proposal_id,
                tool_name=rolled_back.tool_name,
                actor=clean_actor,
            )
            return rolled_back.to_dict()


__all__ = ["DataHubRSIService"]
