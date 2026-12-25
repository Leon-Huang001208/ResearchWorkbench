"""Production Host wiring for DailyHost, TeamHandoff (R33.3), CorrectionResolver (R34), and System Inventory."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path
from threading import RLock
from typing import Any

from core.observability import get_logger

from . import analytics_impact, analytics_lineage, system_retention
from .automation import handoff as automation_handoff
from .automation.correction_window import AttemptProof, Binding, ReportAuthority
from .datahub.correction_evidence import SourceRecord, TrustedCorrection
from .datahub.correction_registry import CorrectionRegistry
from .datahub.corroboration import Origin
from .datahub.daily_host import DailyHost
from .datahub.readiness_receipts import bind_readiness
from .knowledge_backend.report_citations import KnowledgeCitationChecker
from .market_store import (
    Batch,
    DatasetIdentity,
    Fact,
    InMemoryMarketStore,
    MarketStoreError,
    MarketStoreService,
    RawOriginal,
    StoreScope,
)
from .multiuser import system_inventory
from .multiuser.quota import resolve_user_storage_dir
from .multiuser.team_handoff import KEY as HANDOFF_KEY
from .multiuser.team_handoff import TeamHandoff
from .report_workflows import correction_impact, correction_scope
from .report_workflows.delivery_window import CorrectionWindows
from .store import StoreError

log = get_logger(__name__)

_DEFAULT_DAILY_DATASET = DatasetIdentity(
    "market_bars",
    "000001.SH",
    "CN",
    "daily",
    "CNY",
    "none",
    "raw",
    hashlib.sha256(b"rwb-production-daily-host-v1").hexdigest(),
    ("close",),
)


def _canonical_digest(payload: Any) -> str:
    def _encode(item: Any) -> Any:
        if isinstance(item, datetime):
            return item.astimezone(UTC).isoformat() if item.tzinfo else item.isoformat()
        if isinstance(item, date):
            return item.isoformat()
        raise TypeError(f"unsupported_digest_type:{type(item).__name__}")

    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False, allow_nan=False, default=_encode
        ).encode("utf-8")
    ).hexdigest()


def _resolve_live_actor(service) -> str:
    """Resolve authenticated account/owner identity without accepting request claims."""
    authorizer = getattr(service, "report_owner_authorizer", None)
    if callable(authorizer):
        try:
            user = authorizer()
            if isinstance(user, dict) and user.get("enabled") is True:
                uid = str(user.get("id") or "").strip()
                if uid:
                    return uid
        except Exception as exc:  # noqa: BLE001 - fail closed on owner lookup errors
            log.warning("host_wiring_owner_lookup_failed", error_type=type(exc).__name__)
    try:
        owner = service.report_workflows.require_weekly_owner()
        uid = str(owner.get("id") or "").strip()
        if uid:
            return uid
    except Exception as exc:  # noqa: BLE001 - fall back to local workspace owner when single-user
        log.debug("host_wiring_weekly_owner_fallback", error_type=type(exc).__name__)
    owner_id = str(getattr(service.store, "data", {}).get("owner_id") or "").strip()
    if owner_id:
        return owner_id
    return (
        "owner_"
        + hashlib.sha256(str(service.store.root.resolve()).encode("utf-8")).hexdigest()[:12]
    )


class ProductionDailyReadinessHost:
    """Live warehouse/DataHub-backed DailyHost registry for Automation readiness checks."""

    def __init__(
        self,
        service,
        *,
        primary_source: str = "baostock",
        reference_source: str = "akshare",
        dataset: DatasetIdentity = _DEFAULT_DAILY_DATASET,
    ) -> None:
        self._service = service
        self._lock = RLock()
        self._store = InMemoryMarketStore(emit_events=False)
        self._origins: dict[tuple[str, str, date], Origin] = {}
        self._denied: set[tuple[str, str]] = set()
        self._epoch = 0
        self._last_warehouse_digest: str | None = self._capture_warehouse_digest()
        self._plan_hosts: dict[
            tuple[str, int | None], tuple[DailyHost, Callable[[datetime], date]]
        ] = {}
        self._dataset = dataset
        self._primary_source = primary_source
        self._reference_source = reference_source
        self.default_host = self._build_host(
            actor=self._actor(),
            primary_source=primary_source,
            reference_source=reference_source,
            dataset=dataset,
        )

    def _actor(self) -> str:
        warehouse = getattr(getattr(self._service, "datahub", None), "warehouse", None)
        if warehouse is not None:
            try:
                identity = warehouse.capture_identity()
                if isinstance(identity, dict) and str(identity.get("owner") or "").strip():
                    return str(identity["owner"]).strip()
            except Exception as exc:  # noqa: BLE001 - fall back safely if warehouse unconfigured
                log.warning("daily_host_warehouse_identity_failed", error_type=type(exc).__name__)
        return _resolve_live_actor(self._service)

    def _capture_warehouse_digest(self) -> str | None:
        warehouse = getattr(getattr(self._service, "datahub", None), "warehouse", None)
        if warehouse is None:
            return None
        try:
            identity = warehouse.capture_identity()
            if isinstance(identity, dict):
                return _canonical_digest(identity)
            return None
        except Exception as exc:  # noqa: BLE001
            log.warning("daily_host_warehouse_capture_failed", error_type=type(exc).__name__)
            return "unavailable"

    def generation(self) -> int:
        """Advance generation automatically whenever live warehouse identity changes."""
        with self._lock:
            current = self._capture_warehouse_digest()
            if current != self._last_warehouse_digest:
                self._last_warehouse_digest = current
                self._epoch += 1
            return self._epoch

    def bump_generation(self) -> int:
        with self._lock:
            self._epoch += 1
            return self._epoch

    def set_denied(self, category: str, target: str, denied: bool = True) -> None:
        with self._lock:
            key = (category, target)
            if denied:
                self._denied.add(key)
            else:
                self._denied.discard(key)

    def _build_host(
        self,
        *,
        actor: str,
        primary_source: str,
        reference_source: str,
        dataset: DatasetIdentity,
    ) -> DailyHost:
        root_digest = hashlib.sha256(
            str(self._service.store.root.resolve()).encode("utf-8")
        ).hexdigest()

        def make_binding(source_name: str):
            scope = StoreScope(actor, "personal-research-v1", source_name, root_digest)
            market_service = MarketStoreService(
                self._store,
                lambda a, s, _op: a == actor and ("store", s.source) not in self._denied,
            )
            return bind_readiness(
                actor=actor,
                scope=scope,
                dataset=dataset,
                service=market_service,
                authorize=lambda a, s, _d, src=source_name: (
                    a == actor and ("policy", src) not in self._denied
                ),
                receipts=lambda *_: (),
            )

        primary = make_binding(primary_source)
        reference = make_binding(reference_source)

        def resolve_origin(
            _actor, scope: StoreScope, ds: DatasetIdentity, period: date, _version: str
        ):
            with self._lock:
                origin = self._origins.get((scope.key, ds.key, period))
            if origin is None:
                raise MarketStoreError("missing_origin")
            return origin

        def authorize_evidence(evidence) -> bool:
            with self._lock:
                return ("evidence", getattr(evidence, "role", "")) not in self._denied

        return DailyHost(
            primary,
            reference,
            resolve_origin=resolve_origin,
            authorize_evidence=authorize_evidence,
            generation=self.generation,
        )

    def seed_observation(
        self,
        *,
        period: date,
        source_role: str,
        value: float | str,
        revision: str,
        upstream: str | None = None,
        captured_at: datetime | None = None,
        host: DailyHost | None = None,
    ) -> None:
        """Seed one corroborated source observation into the live account store."""
        target_host = host or self.default_host
        binding = target_host._primary if source_role == "primary" else target_host._reference
        at = (captured_at or datetime.now(UTC)).astimezone(UTC)
        payload = f"{binding.scope.source}:{period.isoformat()}:{revision}:{value}".encode()
        raw = RawOriginal(payload)
        origin = Origin(upstream or binding.scope.source, revision, at, raw)
        value_json = value if isinstance(value, str) else json.dumps(value)
        facts = tuple(
            Fact(metric, period, "daily", value_json, at, at, revision, raw.sha256)
            for metric in binding.dataset.metrics
        )
        with self._lock:
            self._origins[(binding.scope.key, binding.dataset.key, period)] = origin
            self._store.commit_batch(binding.scope, binding.dataset, Batch(facts, (raw,)))

    def issue(self, target_period: date, *, host: DailyHost | None = None):
        return (host or self.default_host).issue(target_period)

    def register_plan(
        self,
        plan_id: str,
        *,
        version: int | None = None,
        host: DailyHost | None = None,
        period_resolver: Callable[[datetime], date] | None = None,
    ) -> DailyHost:
        selected = host or self.default_host
        if not isinstance(selected, DailyHost):
            raise MarketStoreError("invalid_daily_host")
        resolver = period_resolver or (lambda due: due.astimezone(UTC).date())
        with self._lock:
            self._plan_hosts[(plan_id, version)] = (selected, resolver)
        return selected

    def resolve(self, plan_id: str, version: int, due: datetime) -> tuple[DailyHost, date] | None:
        with self._lock:
            entry = self._plan_hosts.get((plan_id, version)) or self._plan_hosts.get(
                (plan_id, None)
            )
        if entry is None:
            return None
        host, period_resolver = entry
        return host, period_resolver(due)


class ProductionHandoffAuthority:
    """Production TeamHandoff + R33.3 approval continuity authority wired into Host & Delivery."""

    def __init__(self, service, *, journal_path: Path | None = None) -> None:
        self._service = service
        self._lock = RLock()
        self._actor_override: str | None = None
        path = journal_path or (service.store.root / "team-handoff" / "handoff.sqlite3")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.journal_path = path
        self.store = service.store
        self.store.data.setdefault("team_handoff_projects", {})
        self.store.data.setdefault("team_handoff_permissions", {})
        self.store.data.setdefault("team_handoff_revoked_actors", [])
        self.store.data.setdefault("team_handoff_approvals", {})
        self.team_handoff = TeamHandoff(
            path,
            current_actor=self.current_actor,
            directory=self._directory,
            permission=self._permission,
            mark_handoff=self._mark_handoff,
            knowledge=None,
        )

    def current_actor(self) -> str:
        with self._lock:
            if self._actor_override:
                return self._actor_override
        return _resolve_live_actor(self._service)

    def set_actor(self, actor_id: str | None) -> None:
        with self._lock:
            self._actor_override = (
                actor_id.strip() if isinstance(actor_id, str) and actor_id.strip() else None
            )

    def register_project(
        self,
        *,
        team_id: str,
        project_id: str,
        items: list[dict[str, Any]],
        origin: str = "local",
        user_id: str | None = None,
        workspace_id: str = "default",
    ) -> None:
        """Persist team-visible project handoff inventory (private items are rejected)."""
        filtered: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict) or item.get("visibility") != "team":
                continue
            filtered.append(dict(item))
        key = f"{team_id}:{project_id}"
        with self._lock:
            projects = self.store.data.setdefault("team_handoff_projects", {})
            projects[key] = {
                "team_id": team_id,
                "project_id": project_id,
                "origin": origin,
                "user_id": user_id or self.current_actor(),
                "workspace_id": workspace_id,
                "items": filtered,
            }
            self.store.save()

    def grant_permission(self, actor_id: str, actions: list[str] | set[str], **key: str) -> None:
        item_key = json.dumps([key[name] for name in HANDOFF_KEY])
        with self._lock:
            perms = self.store.data.setdefault("team_handoff_permissions", {})
            actor_map = perms.setdefault(actor_id, {})
            actor_map[item_key] = sorted({str(a) for a in actions})
            revoked = set(self.store.data.setdefault("team_handoff_revoked_actors", []))
            revoked.discard(actor_id)
            self.store.data["team_handoff_revoked_actors"] = sorted(revoked)
            self.store.save()

    def revoke_actor(self, actor_id: str) -> None:
        with self._lock:
            revoked = set(self.store.data.setdefault("team_handoff_revoked_actors", []))
            revoked.add(actor_id)
            self.store.data["team_handoff_revoked_actors"] = sorted(revoked)
            self.store.save()

    def is_actor_revoked(self, actor_id: str) -> bool:
        if not isinstance(actor_id, str) or not actor_id.strip():
            return True
        with self._lock:
            revoked = set(self.store.data.get("team_handoff_revoked_actors") or [])
        return actor_id in revoked

    def bind_plan_handoff(
        self,
        plan_id: str,
        *,
        execution_scope: str,
        independent: bool,
        team_id: str,
        project_id: str,
        kind: str,
        object_id: str,
        version: str,
        approver_id: str | None = None,
        approval_id: str | None = None,
        revision: int | None = None,
        expires_at: float | None = None,
    ) -> None:
        with self._lock:
            approvals = self.store.data.setdefault("team_handoff_approvals", {})
            approvals[plan_id] = {
                "execution_scope": execution_scope,
                "independent": bool(independent),
                "team_id": team_id,
                "project_id": project_id,
                "kind": kind,
                "object_id": object_id,
                "version": version,
                "approver_id": approver_id,
                "approval_id": approval_id,
                "revision": revision,
                "expires_at": expires_at,
            }
            self.store.save()

    def _directory(self, *, actor_id: str, team_id: str, project_id: str) -> dict[str, Any]:
        key = f"{team_id}:{project_id}"
        with self._lock:
            raw = (self.store.data.get("team_handoff_projects") or {}).get(key)
        if not isinstance(raw, dict):
            return {
                "actor_id": actor_id,
                "team_id": team_id,
                "project_id": project_id,
                "origin": "local",
                "user_id": actor_id,
                "workspace_id": "default",
                "items": [],
            }
        return {**raw, "actor_id": actor_id}

    def _permission(self, *, actor_id: str, action: str, **key: str) -> bool:
        if self.is_actor_revoked(actor_id):
            return False
        item_key = json.dumps([key[name] for name in HANDOFF_KEY])
        with self._lock:
            actor_map = (self.store.data.get("team_handoff_permissions") or {}).get(actor_id) or {}
            allowed = actor_map.get(item_key)
        return isinstance(allowed, list) and (action in allowed or "*" in allowed)

    def _mark_handoff(self, *, plan_id: str) -> None:
        automations = getattr(self._service, "automations", None)
        if automations is not None and plan_id in self.store.data.get("automations", {}):
            automation_handoff.mark_handoff(automations, plan_id)

    def __call__(self, step: automation_handoff.Step) -> automation_handoff.Grant | None:
        """Resolve fresh, action-specific Host Grant for AutomationService handoff gates."""
        with self._lock:
            binding = (self.store.data.get("team_handoff_approvals") or {}).get(step.plan_id)
        if not isinstance(binding, dict):
            return None
        actor = self.current_actor()
        if not actor or self.is_actor_revoked(actor):
            return automation_handoff.Grant(
                step=step,
                actor=actor or "unknown",
                identity=str(binding.get("execution_scope") or "unknown"),
                authorized=False,
                independent=bool(binding.get("independent", False)),
                approval=None,
            )
        scope = str(binding.get("execution_scope") or "unknown")
        independent = bool(binding.get("independent", False))
        item_key = {k: binding.get(k) for k in HANDOFF_KEY}
        if not all(isinstance(v, str) and v.strip() for v in item_key.values()):
            return None
        try:
            assignment = self.team_handoff.read_assignment(actor_id=actor, **item_key)
        except StoreError:
            log.warning("handoff_authority_assignment_denied", plan_id=step.plan_id)
            return automation_handoff.Grant(
                step=step,
                actor=actor,
                identity=scope,
                authorized=False,
                independent=independent,
                approval=None,
            )
        accepted = assignment["state"] == "accepted" and assignment["assignee_id"] == actor
        action_perm = "execute" if step.action in ("research", "send") else "view"
        authorized = accepted and self.team_handoff.authorized(
            actor_id=actor, action=action_perm, **item_key
        )
        approval = None
        if step.action == "send":
            approver_id = str(binding.get("approver_id") or "").strip()
            approval_id = str(binding.get("approval_id") or "").strip()
            expires_at = binding.get("expires_at")
            not_expired = expires_at is None or time.time() < float(expires_at)
            rev = binding.get("revision")
            expected_rev = assignment["revision"] if rev is None else rev
            if (
                authorized
                and scope == "team"
                and independent
                and approver_id
                and approval_id
                and not_expired
                and not self.is_actor_revoked(approver_id)
                and self.team_handoff.approval_current(
                    actor_id=actor,
                    approver_id=approver_id,
                    revision=expected_rev,
                    **item_key,
                )
            ):
                approval = approval_id
        return automation_handoff.Grant(
            step=step,
            actor=actor,
            identity=scope,
            authorized=authorized,
            independent=independent,
            approval=approval,
        )

    def verify_delivery_approval(
        self,
        *,
        actor_id: str,
        approver_id: str,
        team_id: str = "",
        project_id: str = "",
        kind: str = "report_workflow",
        object_id: str = "",
        version: str = "",
        handoff_revision: int | None = None,
    ) -> tuple[bool, str]:
        """Verify R33.3 live approver validity and TeamHandoff assignment continuity."""
        if not actor_id or self.is_actor_revoked(actor_id):
            return False, "actor_revoked_or_missing"
        if approver_id and self.is_actor_revoked(approver_id):
            return False, "approver_revoked"
        if team_id and project_id and object_id and version:
            item_key = {
                "team_id": team_id,
                "project_id": project_id,
                "kind": kind or "report_workflow",
                "object_id": object_id,
                "version": version,
            }
            if not approver_id:
                return False, "approver_missing"
            try:
                assignment = self.team_handoff.read_assignment(actor_id=actor_id, **item_key)
                rev = assignment["revision"] if handoff_revision is None else handoff_revision
                if not self.team_handoff.approval_current(
                    actor_id=actor_id,
                    approver_id=approver_id,
                    revision=rev,
                    **item_key,
                ):
                    return False, "handoff_approval_not_current"
            except StoreError as exc:
                log.warning("handoff_delivery_continuity_denied", code=exc.code)
                return False, "handoff_assignment_denied"
        return True, "ok"


class ProductionCorrectionHost:
    """Real R34 CorrectionResolver + CorrectionRegistry + Lineage + Knowledge + Sealing chain."""

    def __init__(self, service, *, account: str | None = None) -> None:
        self._service = service
        self._lock = RLock()
        self.store = service.store
        self.manager = service.report_workflows
        self.account = account or _resolve_live_actor(service)
        registry_path = self.store.root / "datahub-corrections" / "visibility.sqlite"
        registry_path.parent.mkdir(parents=True, exist_ok=True)
        self.registry = CorrectionRegistry(registry_path, lambda: datetime.now(UTC))
        self._market_store = InMemoryMarketStore(emit_events=False)
        self._denied_actors: set[str] = set()
        self._market_service = MarketStoreService(
            self._market_store,
            lambda actor, _scope, _op: actor not in self._denied_actors,
        )
        self._corrections: dict[tuple[str, str], TrustedCorrection] = {}
        self._correction_scopes: dict[str, StoreScope] = {}
        self._citation_records: dict[tuple[str, str], SourceRecord] = {}
        self._lineage_proofs: dict[
            tuple[str, str],
            tuple[
                analytics_impact.BoundInput,
                dict[analytics_impact.BoundInput, analytics_impact.InputProof],
                analytics_impact.CalculationContext,
            ],
        ] = {}
        self._drawdown_traces: dict[tuple[str, str], analytics_lineage.DrawdownTrace] = {}
        self._bindings: dict[tuple[str, str, str], list[Binding]] = {}
        self._receipts: dict[tuple[str, str], AttemptProof] = {}
        self._report_corrections: dict[str, list[str]] = {}
        self._disputed: set[tuple[str, str]] = set()
        self._revoked_approvals: set[str] = set()
        self._authorized_reviewers: set[str] = set()

        self.windows = CorrectionWindows(self.manager, self._authorize_window_action)
        self.resolver = correction_scope.CorrectionResolver(
            self._live_actor(), self.load_correction_evidence
        )
        self.report_authority = ReportAuthority(
            store=self.store,
            account=self.account,
            actor=self._live_actor(),
            frozen=self._frozen_bindings,
            corrections=self._active_corrections,
            load=self.load_correction_evidence,
            authorize=self._authorize_action,
            receipt=self._lookup_receipt,
        )

    def _live_actor(self) -> str:
        return _resolve_live_actor(self._service)

    def _authorize_window_action(
        self, run_id: str, revision: str, event_id: str, action: str
    ) -> str:
        actor = self._live_actor()
        if not actor or actor in self._denied_actors:
            return ""
        if action not in ("open", "review"):
            return ""
        return actor

    def set_actor_denied(self, actor: str, denied: bool = True) -> None:
        with self._lock:
            if denied:
                self._denied_actors.add(actor)
            else:
                self._denied_actors.discard(actor)

    def set_approval_revoked(self, approval_digest: str, revoked: bool = True) -> None:
        with self._lock:
            if revoked:
                self._revoked_approvals.add(approval_digest)
            else:
                self._revoked_approvals.discard(approval_digest)

    def authorize_reviewer(self, actor: str) -> None:
        with self._lock:
            self._authorized_reviewers.add(actor)

    def register_fact(
        self,
        scope: StoreScope,
        dataset: DatasetIdentity,
        fact: Fact,
        raw: RawOriginal,
        as_of: datetime,
    ) -> SourceRecord:
        with self._lock:
            self._market_store.commit_batch(scope, dataset, Batch((fact,), (raw,)))
        return SourceRecord.capture(scope, dataset, fact, as_of)

    def register_correction(
        self,
        scope: StoreScope,
        event: TrustedCorrection,
        *,
        disputed: bool = False,
    ) -> None:
        with self._lock:
            self._corrections[(scope.key, event.correction_id)] = event
            self._correction_scopes[event.correction_id] = scope
            if disputed:
                self._disputed.add((scope.key, event.correction_id))
            else:
                self._disputed.discard((scope.key, event.correction_id))
        self.registry.register(scope, event)

    def withdraw_correction(self, scope: StoreScope, correction_id: str) -> None:
        self.registry.withdraw(scope, correction_id)
        with self._lock:
            self._corrections.pop((scope.key, correction_id), None)

    def bind_citation_record(self, run_id: str, citation_id: str, record: SourceRecord) -> None:
        with self._lock:
            self._citation_records[(run_id, citation_id)] = record

    def bind_citation_lineage(
        self,
        run_id: str,
        citation_id: str,
        root: analytics_impact.BoundInput,
        proofs: dict[analytics_impact.BoundInput, analytics_impact.InputProof],
        context: analytics_impact.CalculationContext,
    ) -> None:
        with self._lock:
            self._lineage_proofs[(run_id, citation_id)] = (root, dict(proofs), context)

    def bind_drawdown_trace(
        self, run_id: str, citation_id: str, trace: analytics_lineage.DrawdownTrace
    ) -> None:
        with self._lock:
            self._drawdown_traces[(run_id, citation_id)] = trace

    def register_binding(self, binding: Binding) -> None:
        validated = Binding.model_validate(binding)
        key = (validated.account, validated.execution_id, validated.channel_id)
        with self._lock:
            self._bindings[key] = [validated]

    def record_attempt_proof(self, proof: AttemptProof) -> None:
        validated = AttemptProof.model_validate(proof)
        key = (validated.binding.execution_id, validated.attempt_id)
        with self._lock:
            self._receipts[key] = validated

    def _frozen_bindings(self, account: str, execution_id: str, channel_id: str) -> list[Binding]:
        with self._lock:
            return list(self._bindings.get((account, execution_id, channel_id), ()))

    def _active_corrections(self, binding: Binding) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._report_corrections.get(binding.run_id, ()))

    def _lookup_receipt(self, binding: Binding, attempt_id: str) -> AttemptProof:
        with self._lock:
            proof = self._receipts.get((binding.execution_id, attempt_id))
        if proof is None:
            raise LookupError("attempt_proof_missing")
        return proof

    def _authorize_action(self, action: str, reviewer: str | None, value: Any) -> bool:
        actor = reviewer or self._live_actor()
        if not actor or actor in self._denied_actors:
            return False
        approval_digest = getattr(value, "approval_digest", "")
        if approval_digest and approval_digest in self._revoked_approvals:
            return False
        if action == "review":
            with self._lock:
                return actor in self._authorized_reviewers or actor == self._live_actor()
        if action == "deliver":
            handoff = getattr(self._service, "handoff_authority", None)
            return not (handoff is not None and handoff.is_actor_revoked(actor))
        return False

    def _verify_knowledge_citation(self, actor_id: str, source_id: str) -> bool:
        knowledge = getattr(self._service, "knowledge", None)
        if knowledge is None:
            return False
        checker = KnowledgeCitationChecker(knowledge, principal_id=actor_id)
        try:
            asyncio.get_running_loop()
            return checker(
                principal=correction_impact.PrincipalContext(principal_id=actor_id),
                source_kind="knowledge_evidence",
                source_run_id=source_id,
            )
        except RuntimeError:
            return asyncio.run(checker.verify(actor_id, "knowledge_evidence", source_id))

    def load_correction_evidence(
        self, actor_id: str, report: correction_scope.Report, correction_id: str
    ) -> correction_scope.CorrectionEvidence | None:
        """Assemble live, unfiltered CorrectionEvidence from Registry, Lineage, Knowledge & Citations."""
        if not actor_id or actor_id in self._denied_actors:
            return None
        with self._lock:
            scope = self._correction_scopes.get(correction_id)
            event = self._corrections.get((scope.key, correction_id)) if scope else None
            disputed = bool(scope and (scope.key, correction_id) in self._disputed)
        if scope is None or event is None:
            return None

        def lookup(actor: str, lookup_scope: StoreScope, cid: str) -> TrustedCorrection | None:
            if actor in self._denied_actors:
                return None
            with self._lock:
                return self._corrections.get((lookup_scope.key, cid))

        try:
            cit_store = correction_impact._load_store(self.manager)
            raw_citations = list(cit_store.get("citations", {}).get(report.run_id) or [])
        except Exception as exc:  # noqa: BLE001
            log.warning("correction_host_citations_unavailable", error_type=type(exc).__name__)
            return None

        if not raw_citations:
            return None

        now = datetime.now(UTC)
        corrected_source: correction_scope.Source | None = None
        built_citations: list[correction_scope.Citation] = []
        evidence_parts: list[str] = [actor_id, report.run_id, correction_id]
        complete = True

        for row in raw_citations:
            cid = str(row.get("citation_id") or "").strip()
            skind = str(row.get("source_kind") or "").strip()
            sid = str(row.get("source_id") or "").strip()
            sver = str(row.get("source_version") or "").strip()
            if not cid or not skind:
                return None

            upstream: tuple[correction_scope.Source, ...] | None = ()
            with self._lock:
                lineage_entry = self._lineage_proofs.get((report.run_id, cid))
                drawdown_trace = self._drawdown_traces.get((report.run_id, cid))
                bound_record = self._citation_records.get((report.run_id, cid))

            if skind == "knowledge_evidence":
                if not self._verify_knowledge_citation(actor_id, sid):
                    return None
                leaf = correction_scope.Source("knowledge_evidence", sid, sver or "verified")
            elif bound_record is not None:
                verified = self.registry.verify(
                    self._market_service,
                    lookup,
                    actor=actor_id,
                    scope=scope,
                    correction_id=correction_id,
                    citation=bound_record,
                    as_of=now,
                )
                if verified is None:
                    return None
                corrected_source = correction_scope.Source(
                    "datahub", verified.source_id, verified.event.old.source_version
                )
                leaf = correction_scope.Source(
                    "datahub", verified.citation_source_id, verified.citation.source_version
                )
                evidence_parts.append(verified.evidence_id)
            else:
                if not sid or not sver:
                    return None
                leaf = correction_scope.Source(skind, sid, sver)

            if lineage_entry is not None:
                root, proofs, context = lineage_entry
                lin = analytics_impact.citation_lineage(root, proofs, context=context)
                if lin.upstream is None:
                    upstream = None
                    complete = False
                else:
                    upstream = tuple(correction_scope.Source(k, i, v) for (k, i, v) in lin.upstream)
                    if not lin.complete:
                        complete = False
            elif drawdown_trace is not None:
                try:
                    drawdown_trace.replay(scope=drawdown_trace.points[0].series.scope)
                    upstream = tuple(
                        correction_scope.Source(
                            "analytics_nav",
                            f"{p.series.subject}:{p.observed_at.isoformat()}",
                            p.revision,
                        )
                        for p in drawdown_trace.points
                    )
                except (PermissionError, ValueError, RuntimeError):
                    upstream = None
                    complete = False
            elif row.get("target_kind") == "report_level":
                upstream = None
                complete = False

            built_citations.append(correction_scope.Citation(cid, leaf, upstream))

        if corrected_source is None:
            # Verify the correction event itself against the registry even when citations are derived.
            verified_self = self.registry.verify(
                self._market_service,
                lookup,
                actor=actor_id,
                scope=scope,
                correction_id=correction_id,
                citation=event.old,
                as_of=now,
            )
            if verified_self is None:
                return None
            corrected_source = correction_scope.Source(
                "datahub", verified_self.source_id, verified_self.event.old.source_version
            )
            evidence_parts.append(verified_self.evidence_id)

        evidence_id = _canonical_digest([evidence_parts, asdict(event.old), asdict(event.new)])
        return correction_scope.CorrectionEvidence(
            report=report,
            actor_id=actor_id,
            correction_id=correction_id,
            corrected=corrected_source,
            citations=tuple(built_citations),
            evidence_id=evidence_id,
            authorized=True,
            complete=complete,
            disputed=disputed,
        )

    def observe_correction(
        self,
        report_run_id: str,
        correction_id: str,
        *,
        source_kind: str,
        source_id: str,
        old_version: str,
        seal_links: bool = True,
        basis: str = "上游数据源发生更正，受控链接临时封存待复核",
    ) -> dict[str, Any]:
        """Record correction hold in Automation and seal affected PDF controlled links (R34)."""
        with self._lock:
            existing = self._report_corrections.setdefault(report_run_id, [])
            if correction_id not in existing:
                existing.append(correction_id)
        window = getattr(getattr(self._service, "automations", None), "correction_window", None)
        if window is not None:
            window.observe(
                report_run_id,
                correction_id,
                source_kind=source_kind,
                source_id=source_id,
                old_version=old_version,
            )

        sealed_revisions: list[str] = []
        if seal_links:
            run = self.manager.catalog.data.get("runs", {}).get(report_run_id)
            if isinstance(run, dict):
                for artifact in run.get("artifacts") or []:
                    name = str(artifact.get("name") or "")
                    revision = str(artifact.get("sha256") or "")
                    if name.lower().endswith(".pdf") and len(revision) == 64:
                        try:
                            state, _seq = self.windows.open_window(
                                report_run_id, revision, correction_id, basis=basis
                            )
                            if state == "sealed":
                                sealed_revisions.append(revision)
                        except StoreError as exc:
                            log.warning(
                                "correction_link_seal_skipped",
                                run_id=report_run_id,
                                code=exc.code,
                            )
        return {
            "report_run_id": report_run_id,
            "correction_id": correction_id,
            "sealed_revisions": sealed_revisions,
        }


class ProductionInventoryStore:
    """Server-owned immutable publication store backing multiuser/system_inventory.py."""

    def __init__(self, pool) -> None:
        self._pool = pool
        self._lock = RLock()
        self.publications: dict[str, system_inventory.Publication] = {}
        self._grants: dict[str, system_inventory.Grant] = {}

    def publish(self, user_id: str, publication: system_inventory.Publication) -> None:
        if not isinstance(publication, system_inventory.Publication):
            raise TypeError("invalid_publication")
        if publication.grant.user_id != user_id:
            raise PermissionError("inventory_denied")
        with self._lock:
            self._grants[user_id] = publication.grant
            self.publications[user_id] = publication

    def revoke(self, user_id: str) -> None:
        with self._lock:
            self._grants.pop(user_id, None)
            self.publications.pop(user_id, None)

    def has_publication(self, user_id: str) -> bool:
        with self._lock:
            return user_id in self.publications

    def authorize(self, user_id: str) -> system_inventory.Grant:
        with self._lock:
            grant = self._grants.get(user_id)
        if grant is None:
            raise LookupError("inventory_unpublished")
        expected_root = resolve_user_storage_dir(self._pool, user_id)
        if grant.root != expected_root:
            raise PermissionError("inventory_scope_denied")
        return grant

    def reader(self, accounts, pool):
        read = system_inventory.inventory_reader(
            accounts, pool, self.authorize, self.publications, system_retention
        )
        # Mark as default gateway-mounted reader so retention_routes can safely preserve
        # cached-estimate fallback when no publication has been emitted yet.
        read._default_inventory_store = self  # type: ignore[attr-defined]
        return read
