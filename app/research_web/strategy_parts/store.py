"""Thread-safe atomic JSON store and server-side access verification for strategy experiments."""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import stat
import tempfile
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.observability import get_logger

from .auth import ExperimentAccessVerdict
from .common import (
    _FROZEN_VERSION_RE,
    _KEY_RE,
    _PRINCIPAL_ID_RE,
    MAX_DRAFTS,
    MAX_IDEMPOTENCY_KEYS,
    MAX_RUNS,
    SCHEMA_VERSION,
    WATCHLIST_EXECUTION_PARAM,
    ReproducibilityStatus,
    RunLifecycleStatus,
    StrategyExperimentError,
    WatchlistReplayFn,
    _canonical_json,
    _sha256_canonical,
    _utc_now_iso,
)
from .models import (
    DraftCreateRequest,
    DraftUpdateRequest,
    FormalExperimentCreateRequest,
    FormalExperimentRevisionRequest,
    _sample_identity_tuple,
    _validate_watchlist_execution_id,
    _verify_watchlist_sample_against_market,
)

if TYPE_CHECKING:
    from ..strategy_experiments import AuthorizedPrincipal

log = get_logger(__name__)


def _facade() -> Any:
    from .. import strategy_experiments

    return strategy_experiments


class StrategyExperimentStore:
    """Atomic JSON store for drafts and immutable formal strategy experiments."""

    def __init__(self, root: Path, *, clock: Callable[[], float] = time.time):
        self.root = Path(root).absolute()
        self.path = self.root / "strategy_experiments.json"
        self.clock = clock
        self._lock = threading.RLock()

    def _ensure_safe_root(self) -> None:
        if ".." in self.root.parts:
            raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)
        for parent in (*reversed(self.root.parents), self.root):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)

    def _load_locked(self) -> dict[str, Any]:
        self._ensure_safe_root()
        if not self.path.exists() and not self.path.is_symlink():
            return {
                "schema_version": SCHEMA_VERSION,
                "bound_subject": None,
                "drafts": {},
                "runs": {},
                "idempotency": {},
            }
        info = self.path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            log.error("strategy_experiments_read_failed", error_type=type(exc).__name__)
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503) from exc
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("drafts", {}), dict)
            or not isinstance(data.get("runs", {}), dict)
            or not isinstance(data.get("idempotency", {}), dict)
        ):
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503)
        drafts = dict(data.get("drafts", {}))
        runs = dict(data.get("runs", {}))
        idempotency = dict(data.get("idempotency", {}))
        if (
            not all(isinstance(v, dict) for v in drafts.values())
            or not all(isinstance(v, dict) for v in runs.values())
            or not all(isinstance(v, dict) for v in idempotency.values())
        ):
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503)
        bound = data.get("bound_subject")
        if bound is not None and (
            not isinstance(bound, str) or not _PRINCIPAL_ID_RE.fullmatch(bound)
        ):
            raise StrategyExperimentError("strategy_experiments_storage_corrupt", 503)
        return {
            "schema_version": SCHEMA_VERSION,
            "bound_subject": bound,
            "drafts": drafts,
            "runs": runs,
            "idempotency": idempotency,
        }

    def _enforce_store_tenant_binding(
        self, state: dict[str, Any], principal: AuthorizedPrincipal
    ) -> None:
        if not _facade().tenant_policy.enabled():
            return
        bound = state.get("bound_subject")
        if bound is None:
            for collection in (state.get("drafts", {}), state.get("runs", {})):
                for record in collection.values():
                    owner = record.get("owner_subject")
                    if isinstance(owner, str) and not hmac.compare_digest(owner, principal.subject):
                        log.warning("strategy_experiment_store_subject_mismatch")
                        raise StrategyExperimentError(
                            "tenant_store_mismatch",
                            403,
                            "Experiment store contains records belonging to a different tenant subject",
                        )
            state["bound_subject"] = principal.subject
        elif not hmac.compare_digest(bound, principal.subject):
            log.warning("strategy_experiment_store_subject_mismatch")
            raise StrategyExperimentError(
                "tenant_store_mismatch",
                403,
                "Experiment store belongs to a different tenant subject",
            )

    def _save_locked(self, state: dict[str, Any]) -> None:
        self._ensure_safe_root()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.is_symlink():
            raise StrategyExperimentError("strategy_experiments_storage_unsafe", 503)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.path.name}-", dir=self.root)
        descriptor_open = True
        try:
            if os.name == "posix":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                descriptor_open = False
                json.dump(state, stream, ensure_ascii=False, indent=2, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, self.path)
        finally:
            if descriptor_open:
                with contextlib.suppress(OSError):
                    os.close(fd)
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)

    @staticmethod
    def _owns(record: Mapping[str, Any], principal: AuthorizedPrincipal) -> bool:
        return (
            record.get("owner_subject") == principal.subject
            and record.get("workspace_id") == principal.workspace_id
        )

    @staticmethod
    def _check_principal(principal: Any) -> AuthorizedPrincipal:
        se = _facade()
        if not isinstance(principal, se.AuthorizedPrincipal):
            log.warning("strategy_experiment_principal_rejected")
            raise StrategyExperimentError(
                "principal_invalid", 403, "Server-injected AuthorizedPrincipal is required"
            )
        se._enforce_tenant_binding(principal)
        return principal

    # -- Working drafts (mutable, follow live upstream objects) --

    def create_draft(
        self, principal: AuthorizedPrincipal, payload: DraftCreateRequest
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        now = _utc_now_iso(self.clock)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            if len(state["drafts"]) >= MAX_DRAFTS:
                raise StrategyExperimentError("strategy_draft_limit_reached", 409)
            draft_id = f"drf_{uuid.uuid4().hex[:16]}"
            record = {
                "draft_id": draft_id,
                "owner_subject": principal.subject,
                "workspace_id": principal.workspace_id,
                "title": payload.title,
                "description": payload.description,
                "watchlist_pool_id": payload.watchlist_pool_id,
                "claims": [c.model_dump() for c in payload.claims],
                "rule_mappings": [r.model_dump() for r in payload.rule_mappings],
                "metrics": [m.model_dump() for m in payload.metrics],
                "parameters": payload.parameters,
                "default_known_as_of": payload.default_known_as_of,
                "revision": 1,
                "created_at": now,
                "updated_at": now,
                "research_only": True,
            }
            state["drafts"][draft_id] = record
            self._save_locked(state)
            log.info("strategy_experiment_draft_created", draft_id=draft_id)
            return json.loads(_canonical_json(record))

    def list_drafts(self, principal: AuthorizedPrincipal) -> list[dict[str, Any]]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        items = [
            json.loads(_canonical_json(rec))
            for rec in state["drafts"].values()
            if self._owns(rec, principal)
        ]
        items.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
        return items

    def get_draft(self, principal: AuthorizedPrincipal, draft_id: str) -> dict[str, Any]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        rec = state["drafts"].get(draft_id)
        if not rec or not self._owns(rec, principal):
            raise StrategyExperimentError("strategy_draft_not_found", 404)
        return json.loads(_canonical_json(rec))

    def update_draft(
        self, principal: AuthorizedPrincipal, draft_id: str, patch: DraftUpdateRequest
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        now = _utc_now_iso(self.clock)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            rec = state["drafts"].get(draft_id)
            if not rec or not self._owns(rec, principal):
                raise StrategyExperimentError("strategy_draft_not_found", 404)
            updated = dict(rec)
            if patch.title is not None:
                updated["title"] = patch.title
            if patch.description is not None:
                updated["description"] = patch.description
            if patch.watchlist_pool_id is not None:
                updated["watchlist_pool_id"] = patch.watchlist_pool_id
            if patch.claims is not None:
                updated["claims"] = [c.model_dump() for c in patch.claims]
            if patch.rule_mappings is not None:
                updated["rule_mappings"] = [r.model_dump() for r in patch.rule_mappings]
            if patch.metrics is not None:
                updated["metrics"] = [m.model_dump() for m in patch.metrics]
            if patch.parameters is not None:
                updated["parameters"] = patch.parameters
            if patch.default_known_as_of is not None:
                updated["default_known_as_of"] = patch.default_known_as_of
            updated["revision"] = int(updated.get("revision", 1)) + 1
            updated["updated_at"] = now
            state["drafts"][draft_id] = updated
            self._save_locked(state)
            log.info(
                "strategy_experiment_draft_updated",
                draft_id=draft_id,
                revision=updated["revision"],
            )
            return json.loads(_canonical_json(updated))

    # -- Formal immutable runs (6 locked inputs) --

    def _create_run_locked(
        self,
        state: dict[str, Any],
        *,
        principal: AuthorizedPrincipal,
        request: FormalExperimentCreateRequest,
        parent_run_id: str | None,
        root_run_id: str | None,
        run_sequence: int,
        revision_note: str | None,
        idempotency_scope: str | None,
        idempotency_key: str | None,
        before_persist_check: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        se = _facade()
        manifest = se._build_canonical_manifest(request)
        manifest_sha = _sha256_canonical(manifest)
        req_fingerprint = _sha256_canonical(
            {
                "title": request.title,
                "draft_id": request.draft_id,
                "parent_run_id": parent_run_id,
                "revision_note": revision_note,
                "manifest_sha256": manifest_sha,
            }
        )

        idem_slot: str | None = None
        if idempotency_key is not None:
            clean_key = idempotency_key.strip()
            if not clean_key or len(clean_key) > 128 or any(ord(ch) < 32 for ch in clean_key):
                raise StrategyExperimentError("idempotency_key_invalid", 422)
            idem_slot = _sha256_canonical(
                {
                    "subject": principal.subject,
                    "workspace_id": principal.workspace_id,
                    "scope": idempotency_scope or "create_run",
                    "key": clean_key,
                }
            )
            existing_idem = state["idempotency"].get(idem_slot)
            if existing_idem is not None:
                if existing_idem["fingerprint"] != req_fingerprint:
                    raise StrategyExperimentError("idempotency_key_conflict", 409)
                prior = state["runs"].get(existing_idem["run_id"])
                if prior and self._owns(prior, principal):
                    return json.loads(_canonical_json(prior))
                raise StrategyExperimentError("idempotency_key_conflict", 409)

        if len(state["runs"]) >= MAX_RUNS:
            raise StrategyExperimentError("strategy_run_limit_reached", 409)

        result = se._evaluate_manifest(manifest)
        result_sha = _sha256_canonical(result)
        run_id = f"exp_{uuid.uuid4().hex[:16]}"
        frozen_version = f"v{run_sequence}:{manifest_sha}"
        now = _utc_now_iso(self.clock)

        if before_persist_check is not None:
            before_persist_check()

        record = {
            "run_id": run_id,
            "root_run_id": root_run_id or run_id,
            "parent_run_id": parent_run_id,
            "run_sequence": run_sequence,
            "frozen_version": frozen_version,
            "status": "active",
            "title": request.title,
            "draft_id": request.draft_id,
            "revision_note": revision_note,
            "owner_subject": principal.subject,
            "workspace_id": principal.workspace_id,
            "created_at": now,
            "locked_inputs": manifest,
            "input_manifest_sha256": manifest_sha,
            "result": result,
            "result_sha256": result_sha,
            "reproducibility_status": result["reproducibility_status"],
            "research_only": True,
            "trading_authorized": False,
            "formal_backtest_certified": False,
        }
        state["runs"][run_id] = record
        if idem_slot is not None:
            if len(state["idempotency"]) >= MAX_IDEMPOTENCY_KEYS:
                oldest = next(iter(state["idempotency"]))
                state["idempotency"].pop(oldest, None)
            state["idempotency"][idem_slot] = {
                "fingerprint": req_fingerprint,
                "run_id": run_id,
                "created_at": now,
            }
        self._save_locked(state)
        log.info(
            "strategy_experiment_run_created",
            run_id=run_id,
            parent_run_id=parent_run_id,
            run_sequence=run_sequence,
            reproducibility_status=result["reproducibility_status"],
        )
        return json.loads(_canonical_json(record))

    def create_run(
        self,
        principal: AuthorizedPrincipal,
        request: FormalExperimentCreateRequest,
        *,
        idempotency_key: str | None = None,
        watchlist_resolver: WatchlistReplayFn | None = None,
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        effective_request = request
        before_persist_check: Callable[[], None] | None = None
        if WATCHLIST_EXECUTION_PARAM in request.parameters:
            execution_id = _validate_watchlist_execution_id(
                request.parameters[WATCHLIST_EXECUTION_PARAM]
            )
            authoritative = _verify_watchlist_sample_against_market(
                principal=principal,
                sample=request.sample,
                execution_id=execution_id,
                watchlist_resolver=watchlist_resolver,
            )
            effective_request = request.model_copy(update={"sample": authoritative})

            def _recheck_watchlist_before_persist() -> None:
                _verify_watchlist_sample_against_market(
                    principal=principal,
                    sample=authoritative,
                    execution_id=execution_id,
                    watchlist_resolver=watchlist_resolver,
                )

            before_persist_check = _recheck_watchlist_before_persist

        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            if effective_request.draft_id is not None:
                draft = state["drafts"].get(effective_request.draft_id)
                if not draft or not self._owns(draft, principal):
                    raise StrategyExperimentError("strategy_draft_not_found", 404)
            return self._create_run_locked(
                state,
                principal=principal,
                request=effective_request,
                parent_run_id=None,
                root_run_id=None,
                run_sequence=1,
                revision_note=None,
                idempotency_scope="create_run",
                idempotency_key=idempotency_key,
                before_persist_check=before_persist_check,
            )

    def list_runs(
        self, principal: AuthorizedPrincipal, *, root_run_id: str | None = None
    ) -> list[dict[str, Any]]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        items = []
        for rec in state["runs"].values():
            if not self._owns(rec, principal):
                continue
            if root_run_id and rec.get("root_run_id") != root_run_id:
                continue
            items.append(json.loads(_canonical_json(rec)))
        items.sort(key=lambda r: (r.get("created_at", ""), r.get("run_sequence", 0)), reverse=True)
        return items

    def get_run(self, principal: AuthorizedPrincipal, run_id: str) -> dict[str, Any]:
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
        rec = state["runs"].get(run_id)
        if not rec or not self._owns(rec, principal):
            raise StrategyExperimentError("strategy_run_not_found", 404)
        return json.loads(_canonical_json(rec))

    def set_run_status(
        self,
        principal: AuthorizedPrincipal,
        run_id: str,
        status: RunLifecycleStatus,
    ) -> dict[str, Any]:
        """Transition lifecycle status (`active` / `archived` / `revoked`) without altering frozen inputs/results."""
        principal = self._check_principal(principal)
        if status not in {"active", "archived", "revoked"}:
            raise StrategyExperimentError("invalid_run_status", 422)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            rec = state["runs"].get(run_id)
            if not rec or not self._owns(rec, principal):
                raise StrategyExperimentError("strategy_run_not_found", 404)
            updated = dict(rec)
            updated["status"] = status
            state["runs"][run_id] = updated
            self._save_locked(state)
            log.info("strategy_experiment_run_status_updated", run_id=run_id, status=status)
            return json.loads(_canonical_json(updated))

    def replay_run(self, principal: AuthorizedPrincipal, run_id: str) -> dict[str, Any]:
        principal = self._check_principal(principal)
        rec = self.get_run(principal, run_id)
        return _facade().replay_experiment(rec, clock=self.clock)

    def revise_and_rerun(
        self,
        principal: AuthorizedPrincipal,
        base_run_id: str,
        revision: FormalExperimentRevisionRequest,
        *,
        idempotency_key: str | None = None,
        watchlist_resolver: WatchlistReplayFn | None = None,
    ) -> dict[str, Any]:
        """Create a brand-new immutable experiment linked to `base_run_id`, leaving `base_run` untouched."""
        principal = self._check_principal(principal)
        with self._lock:
            state = self._load_locked()
            self._enforce_store_tenant_binding(state, principal)
            base = state["runs"].get(base_run_id)
            if not base or not self._owns(base, principal):
                raise StrategyExperimentError("strategy_run_not_found", 404)
            base_in = base["locked_inputs"]

            merged_claims = (
                [c.model_dump() for c in revision.claims]
                if revision.claims is not None
                else base_in["claims"]
            )
            merged_rules = (
                [r.model_dump() for r in revision.rule_mappings]
                if revision.rule_mappings is not None
                else base_in["rule_mappings"]
            )
            merged_sample = (
                revision.sample.model_dump() if revision.sample is not None else base_in["sample"]
            )
            merged_metrics = (
                [m.model_dump() for m in revision.metrics]
                if revision.metrics is not None
                else base_in["metrics"]
            )
            merged_params = (
                revision.parameters if revision.parameters is not None else base_in["parameters"]
            )
            merged_cutoff = (
                revision.known_as_of if revision.known_as_of is not None else base_in["known_as_of"]
            )
            if revision.intervals is not None:
                merged_intervals = [it.model_dump() for it in revision.intervals]
            else:
                merged_intervals = [
                    {
                        "interval_id": it["interval_id"],
                        "symbol": it["symbol"],
                        "start_date": it["start_date"],
                        "end_date": it["end_date"],
                        "observations": [
                            {
                                "observation_id": o["observation_id"],
                                "revision": o["revision"],
                                "metric_id": o["metric_id"],
                                "metric_version": o["metric_version"],
                                "unit": o["unit"],
                                "value": o["raw_value"],
                                "observed_at": o["observed_at"],
                                "published_at": o["published_at"],
                                "known_at": o["known_at"],
                            }
                            for o in it["observations"]
                        ],
                    }
                    for it in base_in["intervals"]
                ]

            try:
                new_req = FormalExperimentCreateRequest.model_validate(
                    {
                        "title": revision.title or base["title"],
                        "draft_id": base.get("draft_id"),
                        "claims": merged_claims,
                        "rule_mappings": merged_rules,
                        "sample": merged_sample,
                        "metrics": merged_metrics,
                        "parameters": merged_params,
                        "known_as_of": merged_cutoff,
                        "intervals": merged_intervals,
                    }
                )
            except Exception as exc:
                raise StrategyExperimentError("strategy_revision_invalid", 422, str(exc)) from exc

            base_has_wl = WATCHLIST_EXECUTION_PARAM in base_in["parameters"]
            merged_has_wl = WATCHLIST_EXECUTION_PARAM in new_req.parameters
            before_persist_check: Callable[[], None] | None = None

            if base_has_wl:
                if not merged_has_wl or new_req.parameters.get(WATCHLIST_EXECUTION_PARAM) is None:
                    log.warning(
                        "strategy_experiment_revision_missing_watchlist_execution_id",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_id_required",
                        422,
                        "Revising a watchlist-backed experiment cannot drop watchlist_execution_id",
                    )
                merged_exec_id = _validate_watchlist_execution_id(
                    new_req.parameters[WATCHLIST_EXECUTION_PARAM]
                )
                base_exec_id = _validate_watchlist_execution_id(
                    base_in["parameters"][WATCHLIST_EXECUTION_PARAM]
                )
                switching_execution = not hmac.compare_digest(merged_exec_id, base_exec_id)
                if switching_execution and revision.sample is None:
                    log.warning(
                        "strategy_experiment_revision_impersonation_denied",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_impersonation",
                        409,
                        "Cannot substitute another watchlist_execution_id for the inherited sample",
                    )
                authoritative = _verify_watchlist_sample_against_market(
                    principal=principal,
                    sample=new_req.sample,
                    execution_id=merged_exec_id,
                    watchlist_resolver=watchlist_resolver,
                )
                if switching_execution and _sample_identity_tuple(
                    authoritative.model_dump()
                ) == _sample_identity_tuple(base_in["sample"]):
                    log.warning(
                        "strategy_experiment_revision_impersonation_denied",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_impersonation",
                        409,
                        "Cannot impersonate the original frozen sample with another watchlist_execution_id",
                    )
                new_req = new_req.model_copy(update={"sample": authoritative})

                def _recheck_revised_watchlist() -> None:
                    _verify_watchlist_sample_against_market(
                        principal=principal,
                        sample=authoritative,
                        execution_id=merged_exec_id,
                        watchlist_resolver=watchlist_resolver,
                    )

                before_persist_check = _recheck_revised_watchlist
            elif merged_has_wl:
                merged_exec_id = _validate_watchlist_execution_id(
                    new_req.parameters[WATCHLIST_EXECUTION_PARAM]
                )
                if revision.sample is None:
                    log.warning(
                        "strategy_experiment_revision_impersonation_denied",
                        base_run_id=base_run_id,
                    )
                    raise StrategyExperimentError(
                        "watchlist_execution_impersonation",
                        409,
                        "Cannot attach a watchlist_execution_id without providing its frozen sample",
                    )
                authoritative = _verify_watchlist_sample_against_market(
                    principal=principal,
                    sample=new_req.sample,
                    execution_id=merged_exec_id,
                    watchlist_resolver=watchlist_resolver,
                )
                new_req = new_req.model_copy(update={"sample": authoritative})

                def _recheck_attached_watchlist() -> None:
                    _verify_watchlist_sample_against_market(
                        principal=principal,
                        sample=authoritative,
                        execution_id=merged_exec_id,
                        watchlist_resolver=watchlist_resolver,
                    )

                before_persist_check = _recheck_attached_watchlist

            lineage_runs = [
                r
                for r in state["runs"].values()
                if self._owns(r, principal) and r.get("root_run_id") == base["root_run_id"]
            ]
            next_seq = max((int(r.get("run_sequence", 1)) for r in lineage_runs), default=1) + 1
            return self._create_run_locked(
                state,
                principal=principal,
                request=new_req,
                parent_run_id=base["run_id"],
                root_run_id=base["root_run_id"],
                run_sequence=next_seq,
                revision_note=revision.revision_note,
                idempotency_scope=f"revise:{base_run_id}",
                idempotency_key=idempotency_key,
                before_persist_check=before_persist_check,
            )

    def compare_runs(
        self, principal: AuthorizedPrincipal, base_run_id: str, target_run_id: str
    ) -> dict[str, Any]:
        principal = self._check_principal(principal)
        base_run = self.get_run(principal, base_run_id)
        target_run = self.get_run(principal, target_run_id)
        return _facade().compare_runs(base_run, target_run)

    def verify_experiment_access(
        self,
        *,
        principal: AuthorizedPrincipal,
        experiment_id: str,
        frozen_version: str,
        require_fully_reproducible: bool = False,
        revocation_check: Callable[[AuthorizedPrincipal], bool] | None = None,
    ) -> ExperimentAccessVerdict:
        """Delegate to the public server-side verification entrypoint."""
        return _facade().verify_experiment_access(
            self,
            principal=principal,
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            require_fully_reproducible=require_fully_reproducible,
            revocation_check=revocation_check,
        )


def verify_experiment_access(
    store: StrategyExperimentStore,
    *,
    principal: AuthorizedPrincipal,
    experiment_id: str,
    frozen_version: str,
    require_fully_reproducible: bool = False,
    revocation_check: Callable[[AuthorizedPrincipal], bool] | None = None,
) -> ExperimentAccessVerdict:
    """Public server-side verification entrypoint for Harness R29.8 and downstream services.

    Verifies visibility and validity of a formal strategy experiment for a verified
    server-side `AuthorizedPrincipal` (`subject`, `workspace_id`, optional `generation`),
    `experiment_id`, and exact `frozen_version`.

    Security guarantees (fail-closed):
    - `principal` must be an `AuthorizedPrincipal` constructed from server/tenant-backend
      bindings; client-supplied identity or sponsor/owner delegation is rejected (403).
    - In tenant mode (`RWB_TENANT_MODE=1`), checks live `RWB_TENANT_GATEWAY_KEY_FILE`,
      `RWB_TENANT_USER`, `RWB_TENANT_WORKSPACE` (default `"research"`), `RWB_TENANT_GENERATION`,
      and store `bound_subject` both before lookup and before returning the verdict.
    - Optional `revocation_check(principal)` runs before and after replay to catch mid-flight
      account/grant revocation; returning False or raising fails closed with 403 `principal_revoked`.
    - Non-existent experiments, other-subject experiments, and other-workspace experiments all
      return the identical fail-closed verdict (`visible=False, valid=False,
      reason="experiment_not_visible"`) with zero metadata leakage.
    - For visible records, checks lifecycle status (`active`), constant-time `frozen_version`
      match, full deterministic `replay_experiment()` integrity verification, and reproducibility.
    """
    se = _facade()
    if not isinstance(principal, se.AuthorizedPrincipal):
        log.warning("strategy_experiment_verify_principal_invalid")
        raise StrategyExperimentError(
            "principal_invalid", 403, "Server-injected AuthorizedPrincipal is required"
        )
    se._check_revocation(principal, revocation_check)
    checked_at = _utc_now_iso(store.clock)

    if (
        not isinstance(experiment_id, str)
        or not _KEY_RE.fullmatch(experiment_id)
        or not isinstance(frozen_version, str)
        or not _FROZEN_VERSION_RE.fullmatch(frozen_version)
    ):
        return ExperimentAccessVerdict(
            visible=False,
            valid=False,
            integrity_ok=False,
            reason="invalid_reference",
            experiment_id=str(experiment_id or ""),
            frozen_version=str(frozen_version or ""),
            checked_at=checked_at,
        )

    with store._lock:
        state = store._load_locked()
        store._enforce_store_tenant_binding(state, principal)
        raw_record = state["runs"].get(experiment_id)
        if not raw_record or not store._owns(raw_record, principal):
            return ExperimentAccessVerdict(
                visible=False,
                valid=False,
                integrity_ok=False,
                reason="experiment_not_visible",
                experiment_id=experiment_id,
                frozen_version=frozen_version,
                checked_at=checked_at,
            )
        record = json.loads(_canonical_json(raw_record))

    if record.get("status", "active") != "active":
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=False,
            reason="experiment_inactive",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=record.get("reproducibility_status"),
            input_manifest_sha256=record.get("input_manifest_sha256"),
            result_sha256=record.get("result_sha256"),
            known_as_of=record.get("locked_inputs", {}).get("known_as_of"),
            owner_subject=record.get("owner_subject"),
            workspace_id=record.get("workspace_id"),
            checked_at=checked_at,
        )

    stored_version = str(record.get("frozen_version") or "")
    if not hmac.compare_digest(stored_version, frozen_version):
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=False,
            reason="frozen_version_mismatch",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=record.get("reproducibility_status"),
            input_manifest_sha256=record.get("input_manifest_sha256"),
            result_sha256=record.get("result_sha256"),
            known_as_of=record.get("locked_inputs", {}).get("known_as_of"),
            owner_subject=record.get("owner_subject"),
            workspace_id=record.get("workspace_id"),
            checked_at=checked_at,
        )

    try:
        replayed = se.replay_experiment(record, clock=store.clock)
    except StrategyExperimentError:
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=False,
            reason="experiment_integrity_invalid",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=record.get("reproducibility_status"),
            input_manifest_sha256=record.get("input_manifest_sha256"),
            result_sha256=record.get("result_sha256"),
            known_as_of=record.get("locked_inputs", {}).get("known_as_of"),
            owner_subject=record.get("owner_subject"),
            workspace_id=record.get("workspace_id"),
            checked_at=checked_at,
        )

    # Second revocation & tenant-binding check after replay (prevents TOCTOU revocation bypass)
    se._check_revocation(principal, revocation_check)

    repro_status: ReproducibilityStatus = replayed["reproducibility_status"]
    if repro_status == "irreproducible":
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=True,
            reason="experiment_irreproducible",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=repro_status,
            input_manifest_sha256=replayed["input_manifest_sha256"],
            result_sha256=replayed["result_sha256"],
            known_as_of=record["locked_inputs"]["known_as_of"],
            owner_subject=record["owner_subject"],
            workspace_id=record["workspace_id"],
            checked_at=checked_at,
        )

    if require_fully_reproducible and repro_status != "reproducible":
        return ExperimentAccessVerdict(
            visible=True,
            valid=False,
            integrity_ok=True,
            reason="experiment_partially_reproducible",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            reproducibility_status=repro_status,
            input_manifest_sha256=replayed["input_manifest_sha256"],
            result_sha256=replayed["result_sha256"],
            known_as_of=record["locked_inputs"]["known_as_of"],
            owner_subject=record["owner_subject"],
            workspace_id=record["workspace_id"],
            checked_at=checked_at,
        )

    return ExperimentAccessVerdict(
        visible=True,
        valid=True,
        integrity_ok=True,
        reason="ok",
        experiment_id=experiment_id,
        frozen_version=frozen_version,
        reproducibility_status=repro_status,
        input_manifest_sha256=replayed["input_manifest_sha256"],
        result_sha256=replayed["result_sha256"],
        known_as_of=record["locked_inputs"]["known_as_of"],
        owner_subject=record["owner_subject"],
        workspace_id=record["workspace_id"],
        checked_at=checked_at,
    )
