"""Principal resolution, evidence partitioning, frozen-pool checks, and batched source ACL verification."""

from __future__ import annotations

import copy
import os
import re
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import Request

from core.observability import get_logger

from .. import collaboration_acl
from ..models import WorkflowError
from .schemas import (
    _EXPLICIT_USER_ACTION_HEADER,
    _WATCHLIST_EXECUTION_ID,
    DraftHandoffPayload,
    EvidenceRefInput,
    FrozenPoolSnapshotInput,
    PoolSnapshotChecker,
    PrincipalContext,
    SourceAccessChecker,
)

log = get_logger(__name__)


def resolve_request_principal(request: Request) -> PrincipalContext:
    """Resolve authenticated caller identity from server-owned context only."""
    raw_tenant_mode = os.environ.get("RWB_TENANT_MODE", "")
    if raw_tenant_mode not in {"", "0", "1"}:
        log.warning("report_handoff_tenant_mode_invalid")
        raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)
    if raw_tenant_mode == "1":
        actor = getattr(request.state, "report_primary_actor", None)
        authorize = getattr(request.state, "report_authorize", None)
        verified = bool(
            actor
            and actor == os.environ.get("RWB_TENANT_USER")
            and callable(authorize)
            and authorize() is True
        )
        return PrincipalContext(
            principal_id=actor or "__unidentified_tenant__",
            is_admin=verified,
            is_primary=verified,
            auth_source="tenant_gateway",
        )
    state_user = getattr(request.state, "user", None)
    if state_user is not None:
        uid = str(getattr(state_user, "id", "") or "").strip()
        if not uid:
            log.warning("report_handoff_principal_missing")
            raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)
        raw_groups = getattr(state_user, "groups", ()) or ()
        groups = tuple(str(g).strip() for g in raw_groups if str(g).strip())
        is_admin = bool(
            getattr(state_user, "is_admin", False) is True
            or str(getattr(state_user, "role", "")).strip().lower() == "admin"
        )
        raw_primary = getattr(state_user, "is_primary", None)
        if raw_primary is not None:
            is_primary: bool | None = raw_primary is True
        else:
            primary_uid = getattr(request.app.state, "primary_user_id", None)
            if primary_uid is None:
                pool = getattr(request.app.state, "pool", None)
                primary_uid = getattr(pool, "primary_user_id", None)
            is_primary = bool(primary_uid and uid == str(primary_uid))
        return PrincipalContext(
            principal_id=uid,
            principal_groups=groups,
            is_admin=is_admin,
            is_primary=is_primary,
            auth_source="request_state",
        )

    resolver = getattr(request.app.state, "report_principal_resolver", None)
    if resolver is not None:
        if not callable(resolver):
            log.warning("report_handoff_principal_missing")
            raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)
        resolved = resolver(request)
        if isinstance(resolved, PrincipalContext):
            return resolved
        if isinstance(resolved, dict) and str(resolved.get("principal_id") or "").strip():
            raw_primary = resolved.get("is_primary")
            return PrincipalContext(
                principal_id=str(resolved["principal_id"]).strip(),
                principal_groups=tuple(
                    str(g).strip()
                    for g in (resolved.get("principal_groups") or [])
                    if str(g).strip()
                ),
                is_admin=resolved.get("is_admin") is True,
                is_primary=raw_primary is True,
                auth_source="app_resolver",
            )
        log.warning("report_handoff_principal_missing")
        raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)

    tenant_env_present = any(
        (os.environ.get(name) or "").strip()
        for name in (
            "RWB_TENANT_USER",
            "RWB_TENANT_PRIMARY",
            "RWB_TENANT_SERVICE_ONLY",
            "RWB_TENANT_GATEWAY_KEY_FILE",
        )
    )
    research_service_only = (
        getattr(getattr(request.app.state, "research", None), "service_only", False) is True
    )
    if (
        not tenant_env_present
        and not research_service_only
        and getattr(request.app.state, "primary_user_id", None) is None
        and getattr(request.app.state, "pool", None) is None
    ):
        return PrincipalContext(
            principal_id="local_primary",
            is_admin=True,
            is_primary=True,
            auth_source="local_resident",
        )

    log.warning("report_handoff_principal_missing")
    raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)


def require_explicit_user_action(request: Request) -> None:
    if request.headers.get(_EXPLICIT_USER_ACTION_HEADER) != "?1":
        raise WorkflowError(
            "保存正式报告草稿需要明确用户操作确认",
            "explicit_user_action_required",
            403,
        )


def _source_checker_from_request(request: Request) -> SourceAccessChecker:
    return _RequestSource(request)


@dataclass(frozen=True)
class _RequestSource:
    request: Request

    def __call__(self, *, principal, source_kind, source_run_id, source_version, snapshot):
        from ... import strategy_experiments as experiments

        checker = getattr(self.request.app.state, "report_source_access_checker", None)
        if callable(checker):
            decision = checker(
                principal=principal, source_kind=source_kind, source_run_id=source_run_id
            )
            if source_kind != "experiment":
                return decision
            if (decision.get("allowed") if isinstance(decision, dict) else decision) is not True:
                return False
        if source_kind in {"fingpt_session", "fingpt"}:
            if principal.is_primary is not True or principal.is_admin is not True:
                return False
            research = getattr(self.request.app.state, "research", None)
            orch = getattr(research, "fingpt_harness", None) if research is not None else None
            if orch is None:
                return False
            try:
                session_dir = orch.store.directory(source_run_id)
                return bool(session_dir and Path(session_dir).is_dir())
            except Exception:  # noqa: BLE001
                return False
        if source_kind != "experiment" or not source_version:
            return False
        actor = experiments.resolve_authorized_principal(self.request)
        if actor.subject != principal.principal_id:
            return False
        store = experiments._resolve_store(self.request)
        verdict = store.verify_experiment_access(
            principal=actor, experiment_id=source_run_id, frozen_version=source_version
        )
        if not (verdict.visible and verdict.valid):
            return False
        run = store.get_run(actor, source_run_id)
        locked = run["locked_inputs"]
        sample = locked["sample"]
        execution_id = locked["parameters"].get("watchlist_execution_id")
        if (
            not snapshot
            or not isinstance(execution_id, str)
            or not _WATCHLIST_EXECUTION_ID.fullmatch(execution_id)
            or execution_id == source_run_id
            or snapshot.get("execution_id") != execution_id
            or run.get("status") != "active"
            or run.get("frozen_version") != source_version
        ):
            return False
        return all(
            snapshot.get(k) == v
            for k, v in {
                "pool_id": sample["source_pool_id"],
                "snapshot_id": sample["pool_version"],
                "as_of": sample["frozen_at"],
                "members": [m["symbol"] for m in sample["members"]],
                "snapshot_sha256": sample["membership_sha256"],
                "source_contract": "watchlist_run_snapshot",
            }.items()
        )


def _pool_snapshot_checker_from_request(request: Request) -> PoolSnapshotChecker | None:
    if os.environ.get("RWB_TENANT_MODE") == "1":
        authorize = getattr(request.state, "report_authorize", None)

        def verify(*, principal, snapshot):
            return (
                principal.is_primary
                and principal.is_admin
                and principal.principal_id == getattr(request.state, "report_primary_actor", None)
                and callable(authorize)
                and authorize(snapshot=snapshot) is True
            )

        return verify
    checker = getattr(request.app.state, "report_pool_snapshot_checker", None)
    return checker if callable(checker) else None


def enforce_report_project_write_boundary(principal: PrincipalContext) -> None:
    """Mirror multiuser gateway primary-admin write boundary so ordinary members cannot bypass."""
    if (
        principal.is_primary is not True
        or principal.is_admin is not True
        or not principal.principal_id.strip()
    ):
        log.warning(
            "report_handoff_primary_admin_required",
            principal_id=principal.principal_id,
            auth_source=principal.auth_source,
        )
        raise WorkflowError(
            "当前网关策略限定仅主账号管理员可写入报告项目与正式草稿，普通成员不可绕过",
            "primary_administrator_required",
            403,
        )


_DATAHUB_CAPTURE_TOKEN_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:datahub|capture_ref|datahub_capture|datahub-capture)(?:$|[^a-z0-9])"
    r"|(?:/captures/|^capture:|^capture_ref:|^datahub:|^rwb://datahub/)",
    re.IGNORECASE,
)


def _looks_like_datahub_capture(*values: str) -> bool:
    return any(bool(v and _DATAHUB_CAPTURE_TOKEN_RE.search(v)) for v in values)


def _looks_like_knowledge_claim(*values: str) -> bool:
    for v in values:
        low = (v or "").strip().lower()
        if low in {"knowledge", "knowledge_original", "kb_original", "knowledge_evidence"}:
            return True
    return False


def _validate_citations_evidence_boundary(payload: DraftHandoffPayload) -> None:
    all_citations = list(payload.citations)
    for sec in payload.sections:
        all_citations.extend(sec.citations)
    for cit in all_citations:
        if _looks_like_knowledge_claim(cit.source_kind) and _looks_like_datahub_capture(
            cit.source_id, cit.source_label, cit.source_version
        ):
            log.warning(
                "report_handoff_citation_datahub_capture_as_kb_rejected",
                source_kind=cit.source_kind,
            )
            raise WorkflowError(
                "DataHub 的 capture_ref 不能用作知识库原件，请分别按抓取快照与知识库原件登记",
                "datahub_capture_not_knowledge_original",
                422,
            )


def _validate_and_partition_evidence(
    evidence_refs: list[EvidenceRefInput],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Enforce that DataHub capture_ref is NEVER accepted or labeled as a Knowledge original."""
    knowledge_originals: list[dict[str, Any]] = []
    datahub_captures: list[dict[str, Any]] = []
    other_evidence: list[dict[str, Any]] = []

    for ref in evidence_refs:
        is_datahub_capture = (
            ref.origin_kind == "datahub_capture"
            or bool(ref.capture_ref)
            or _looks_like_datahub_capture(
                ref.evidence_id, ref.source_kind, ref.source_ref, ref.capture_ref, ref.label
            )
        )
        claims_knowledge_original = (
            ref.origin_kind == "knowledge_original"
            or ref.as_knowledge_original
            or _looks_like_knowledge_claim(ref.source_kind)
        )
        if claims_knowledge_original and is_datahub_capture:
            log.warning(
                "report_handoff_datahub_capture_as_kb_rejected",
                evidence_id=ref.evidence_id,
            )
            raise WorkflowError(
                "DataHub 的 capture_ref 不能用作知识库原件，请分别按抓取快照与知识库原件登记",
                "datahub_capture_not_knowledge_original",
                422,
            )
        if ref.origin_kind == "knowledge_original" and not (ref.source_ref or ref.sha256):
            raise WorkflowError(
                "知识库原件引用必须提供可核验的 source_ref 或 sha256",
                "knowledge_original_locator_required",
                422,
            )

        item = {
            "evidence_id": ref.evidence_id,
            "origin_kind": ref.origin_kind,
            "source_kind": ref.source_kind or ref.origin_kind,
            "source_ref": ref.source_ref,
            "capture_ref": ref.capture_ref,
            "sha256": ref.sha256,
            "as_of": ref.as_of,
            "label": ref.label,
            "usable_as_knowledge_original": bool(
                ref.origin_kind == "knowledge_original" and not is_datahub_capture
            ),
        }
        if ref.origin_kind == "knowledge_original":
            knowledge_originals.append(item)
        elif ref.origin_kind == "datahub_capture" or is_datahub_capture:
            item["usable_as_knowledge_original"] = False
            datahub_captures.append(item)
        else:
            other_evidence.append(item)

    return knowledge_originals, datahub_captures, other_evidence


def _verify_frozen_pool_snapshot(
    snapshot: FrozenPoolSnapshotInput | None,
    *,
    principal: PrincipalContext,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    if pool_checker is None:
        raise WorkflowError("冻结池缺少权威执行核验", "handoff_pool_snapshot_denied", 403)
    try:
        verdict = pool_checker(principal=principal, snapshot=snapshot.model_dump(mode="json"))
    except WorkflowError:
        raise
    except Exception as exc:
        log.warning(
            "report_handoff_pool_snapshot_checker_failed",
            pool_id=snapshot.pool_id,
            error_type=type(exc).__name__,
        )
        raise WorkflowError(
            "冻结观察池快照核验失败，已拒绝交接",
            "handoff_pool_snapshot_denied",
            403,
        ) from exc
    allowed = verdict.get("allowed") if isinstance(verdict, dict) else verdict
    if allowed is not True:
        code = (
            str(verdict.get("code") or "handoff_pool_snapshot_denied")
            if isinstance(verdict, dict)
            else "handoff_pool_snapshot_denied"
        )
        raise WorkflowError("冻结观察池快照无权访问或校验未通过", code, 403)
    return {
        "pool_id": snapshot.pool_id,
        "snapshot_id": snapshot.snapshot_id,
        "as_of": snapshot.as_of,
        "members": list(snapshot.members),
        "member_count": len(snapshot.members),
        "snapshot_sha256": snapshot.snapshot_sha256,
        "source_contract": snapshot.source_contract,
        "execution_id": snapshot.execution_id,
    }


def _collect_handoff_gaps(
    payload: DraftHandoffPayload,
    *,
    frozen_pool: dict[str, Any] | None,
    knowledge_originals: list[dict[str, Any]],
    datahub_captures: list[dict[str, Any]],
) -> list[dict[str, str]]:
    gaps: list[dict[str, str]] = [
        {"code": g.code, "detail": g.detail, "severity": g.severity} for g in payload.declared_gaps
    ]
    if frozen_pool is None:
        if payload.universe_version:
            gaps.append(
                {
                    "code": "frozen_pool_members_missing",
                    "detail": (
                        f"已声明观察池版本 {payload.universe_version}，但未附带可信冻结成员快照"
                    ),
                    "severity": "warning",
                }
            )
        else:
            gaps.append(
                {
                    "code": "frozen_pool_snapshot_absent",
                    "detail": "本次草稿交接未附带冻结观察池成员快照",
                    "severity": "info",
                }
            )
    if not knowledge_originals:
        if datahub_captures:
            gaps.append(
                {
                    "code": "knowledge_original_missing",
                    "detail": (
                        "当前仅附带 DataHub capture_ref 抓取快照，缺少可核验的知识库原件"
                        "（capture_ref 不可替代知识库原件）"
                    ),
                    "severity": "warning",
                }
            )
        else:
            gaps.append(
                {
                    "code": "knowledge_original_missing",
                    "detail": "本次草稿交接未附带知识库原件引用",
                    "severity": "info",
                }
            )
    return gaps


_LOCAL_SOURCE_LOAD_ERROR = object()


def _build_local_source_index(
    manager: Any,
    source_kinds: set[str] | frozenset[str],
) -> dict[str, dict[str, dict[str, Any]] | object]:
    """Batch-load local source tables once per kind to eliminate N+1 store scans in lookup loops."""
    index: dict[str, dict[str, dict[str, Any]] | object] = {}
    service = getattr(manager, "service", None)
    if service is None:
        return index

    if source_kinds & {"strategy_run", "experiment"}:
        try:
            from ...strategy_validation.storage import StrategyStore

            listing = StrategyStore(service.store.root).list()
            strat_map: dict[str, dict[str, Any]] = {}
            for row in listing.get("runs") or []:
                if isinstance(row, dict):
                    rid = str(row.get("id") or "")
                    if rid and rid not in strat_map:
                        strat_map[rid] = row
            index["strategy_run"] = strat_map
            index["experiment"] = strat_map
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            log.warning(
                "report_handoff_local_source_batch_load_error",
                source_kind="strategy_run",
                error_type=type(exc).__name__,
            )
            index["strategy_run"] = _LOCAL_SOURCE_LOAD_ERROR
            index["experiment"] = _LOCAL_SOURCE_LOAD_ERROR

    if "dossier" in source_kinds:
        dossiers = getattr(service, "dossiers", None)
        if dossiers is not None:
            try:
                dossier_map: dict[str, dict[str, Any]] = {}
                for row in dossiers.list(include_archived=False, limit=200).get("items") or []:
                    if isinstance(row, dict):
                        rid = str(row.get("id") or "")
                        if rid and rid not in dossier_map:
                            dossier_map[rid] = row
                index["dossier"] = dossier_map
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
                log.warning(
                    "report_handoff_local_source_batch_load_error",
                    source_kind="dossier",
                    error_type=type(exc).__name__,
                )
                index["dossier"] = _LOCAL_SOURCE_LOAD_ERROR

    if "observation" in source_kinds:
        assets = getattr(service, "asset_workspace", None)
        if assets is not None:
            try:
                obs_map: dict[str, dict[str, Any]] = {}
                for row in assets.list_observations():
                    if isinstance(row, dict):
                        rid = str(row.get("id") or "")
                        if rid and rid not in obs_map:
                            obs_map[rid] = row
                index["observation"] = obs_map
            except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
                log.warning(
                    "report_handoff_local_source_batch_load_error",
                    source_kind="observation",
                    error_type=type(exc).__name__,
                )
                index["observation"] = _LOCAL_SOURCE_LOAD_ERROR

    return index


def _check_local_source_record(
    manager,
    *,
    principal: PrincipalContext,
    source_kind: str,
    source_run_id: str,
    require_exists: bool,
    local_source_index: dict[str, dict[str, dict[str, Any]] | object] | None = None,
) -> None:
    """Optionally validate local store source existence and ownership when present."""
    service = getattr(manager, "service", None)
    if service is None:
        if require_exists:
            raise WorkflowError("来源记录不存在或不可访问", "handoff_source_not_found", 404)
        return

    found_record: dict[str, Any] | None = None
    if local_source_index is not None and source_kind in local_source_index:
        indexed = local_source_index[source_kind]
        if indexed is _LOCAL_SOURCE_LOAD_ERROR:
            if require_exists:
                raise WorkflowError(
                    "来源记录核验失败，已拒绝交接", "handoff_source_unavailable", 403
                )
            return
        if isinstance(indexed, dict):
            found_record = indexed.get(source_run_id)
    else:
        try:
            if source_kind in {"strategy_run", "experiment"}:
                from ...strategy_validation.storage import StrategyStore

                listing = StrategyStore(service.store.root).list()
                for row in listing.get("runs") or []:
                    if isinstance(row, dict) and str(row.get("id") or "") == source_run_id:
                        found_record = row
                        break
            elif source_kind == "dossier":
                dossiers = getattr(service, "dossiers", None)
                if dossiers is not None:
                    for row in dossiers.list(include_archived=False, limit=200).get("items") or []:
                        if isinstance(row, dict) and str(row.get("id") or "") == source_run_id:
                            found_record = row
                            break
            elif source_kind == "observation":
                assets = getattr(service, "asset_workspace", None)
                if assets is not None:
                    for row in assets.list_observations():
                        if isinstance(row, dict) and str(row.get("id") or "") == source_run_id:
                            found_record = row
                            break
            elif source_kind in {"fingpt_session", "fingpt"}:
                orch = getattr(service, "fingpt_harness", None)
                if orch is not None:
                    sdir = orch.store.directory(source_run_id)
                    if sdir and Path(sdir).is_dir():
                        found_record = {"id": source_run_id, "owner_id": principal.principal_id}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
            log.warning(
                "report_handoff_local_source_check_error",
                source_kind=source_kind,
                error_type=type(exc).__name__,
            )
            if require_exists:
                raise WorkflowError(
                    "来源记录核验失败，已拒绝交接", "handoff_source_unavailable", 403
                ) from exc
            return

    if found_record is None:
        if require_exists:
            raise WorkflowError("来源记录不存在或不可访问", "handoff_source_not_found", 404)
        return

    if bool(found_record.get("revoked")):
        raise WorkflowError("所引用来源授权已撤销，拒绝访问", "handoff_source_revoked", 403)
    rec_owner = str(found_record.get("owner_id") or found_record.get("account_id") or "").strip()
    if rec_owner and rec_owner != principal.principal_id:
        rec_space = str(found_record.get("space_type") or "personal")
        rec_admin_access = str(found_record.get("admin_personal_access") or "explicit_only")
        admin_allowed = principal.is_admin and (
            rec_space != "personal" or rec_admin_access == "full"
        )
        if not admin_allowed:
            raise WorkflowError("无权访问该来源记录", "handoff_source_denied", 403)


def verify_source_authorization(
    manager,
    *,
    principal: PrincipalContext,
    source_kind: str,
    source_run_id: str,
    source_version: str = "",
    snapshot: dict | None = None,
    source_revoked: bool = False,
    source_owner_id: str | None = None,
    source_space_type: str = "personal",
    source_allowed_principals: list[str] | None = None,
    source_admin_access: str = "explicit_only",
    verify_local_source: bool = False,
    source_checker: SourceAccessChecker | None = None,
    local_source_index: dict[str, dict[str, dict[str, Any]] | object] | None = None,
) -> None:
    """Fail-closed source authorization; never echoes restricted titles or contents."""
    if source_revoked:
        log.warning(
            "report_handoff_source_revoked",
            source_kind=source_kind,
            principal_id=principal.principal_id,
        )
        raise WorkflowError("所引用来源授权已撤销，拒绝访问", "handoff_source_revoked", 403)

    if source_checker is not None:
        try:
            context = (
                {"source_version": source_version, "snapshot": snapshot}
                if isinstance(source_checker, _RequestSource)
                else {}
            )
            verdict = source_checker(
                **context,
                principal=principal,
                source_kind=source_kind,
                source_run_id=source_run_id,
            )
        except WorkflowError:
            raise
        except Exception as exc:
            log.warning(
                "report_handoff_source_checker_failed",
                source_kind=source_kind,
                error_type=type(exc).__name__,
            )
            raise WorkflowError(
                "来源授权核验未通过，拒绝访问", "handoff_source_denied", 403
            ) from exc

        allowed = verdict.get("allowed") if isinstance(verdict, dict) else verdict
        if allowed is not True:
            code = (
                str(verdict.get("code") or "handoff_source_denied")
                if isinstance(verdict, dict)
                else "handoff_source_denied"
            )
            log.warning(
                "report_handoff_source_denied",
                source_kind=source_kind,
                principal_id=principal.principal_id,
                code=code,
            )
            raise WorkflowError("无权访问所引用来源或来源授权已撤销", code, 403)

    clean_owner = (source_owner_id or "").strip()
    if clean_owner and clean_owner != principal.principal_id:
        allowed_set = {p.strip() for p in (source_allowed_principals or []) if p and p.strip()}
        principal_tokens = {principal.principal_id, *principal.principal_groups}
        admin_allowed = principal.is_admin and (
            source_space_type != "personal" or source_admin_access == "full"
        )
        if not (principal_tokens & allowed_set) and not admin_allowed:
            log.warning(
                "report_handoff_cross_account_source_denied",
                source_kind=source_kind,
                principal_id=principal.principal_id,
            )
            raise WorkflowError("无权访问所引用来源或来源授权已撤销", "handoff_source_denied", 403)

    if source_kind == "experiment" and isinstance(source_checker, _RequestSource):
        return
    _check_local_source_record(
        manager,
        principal=principal,
        source_kind=source_kind,
        source_run_id=source_run_id,
        require_exists=verify_local_source,
        local_source_index=local_source_index,
    )


def _verify_stored_pool_snapshot(
    handoff: dict[str, Any] | None,
    *,
    principal: PrincipalContext,
    pool_checker: PoolSnapshotChecker | None,
) -> None:
    if not isinstance(handoff, dict):
        return
    raw_pool = handoff.get("frozen_pool_snapshot")
    if not isinstance(raw_pool, dict):
        return
    if pool_checker is None:
        raise WorkflowError("冻结池缺少权威执行核验", "handoff_pool_snapshot_denied", 403)
    try:
        verdict = pool_checker(principal=principal, snapshot=copy.deepcopy(raw_pool))
    except WorkflowError:
        raise
    except Exception as exc:
        log.warning(
            "report_handoff_stored_pool_checker_failed",
            error_type=type(exc).__name__,
        )
        raise WorkflowError(
            "冻结观察池快照核验失败，已拒绝访问",
            "handoff_pool_snapshot_denied",
            403,
        ) from exc
    allowed = verdict.get("allowed") if isinstance(verdict, dict) else verdict
    if allowed is not True:
        code = (
            str(verdict.get("code") or "handoff_pool_snapshot_denied")
            if isinstance(verdict, dict)
            else "handoff_pool_snapshot_denied"
        )
        raise WorkflowError("冻结观察池快照无权访问或授权已撤销", code, 403)


def verify_workflow_write_access(
    manager,
    workflow_id: str,
    *,
    principal: PrincipalContext,
) -> None:
    """Ensure caller has edit/create permission on an existing target report project without existence oracle."""
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("无权向目标报告项目写入草稿", "handoff_workflow_denied", 403)
    policy = collaboration_acl._policy_for_workflow(manager, workflow_id)
    owner_id = str(policy.get("owner_id") or "")
    if principal.principal_id == owner_id:
        return
    if principal.is_admin and (
        policy.get("space_type") != "personal" or policy.get("admin_personal_access") == "full"
    ):
        return
    if policy.get("space_type") in {"team", "project"}:
        groups = set(principal.principal_groups)
        is_member = any(
            (m.get("principal_type") == "user" and m.get("principal_id") == principal.principal_id)
            or (m.get("principal_type") == "group" and m.get("principal_id") in groups)
            for m in (policy.get("members") or [])
        )
        default_actions = list(policy.get("default_member_actions") or [])
        if is_member and "edit" in default_actions:
            return
    log.warning(
        "report_handoff_workflow_denied",
        workflow_id=workflow_id,
        principal_id=principal.principal_id,
    )
    raise WorkflowError("无权向目标报告项目写入草稿", "handoff_workflow_denied", 403)


def _initialize_workflow_policy(
    manager,
    workflow_id: str,
    *,
    owner_id: str,
    space_type: Literal["personal", "team", "project"],
) -> None:
    with collaboration_acl._STORE_LOCK:
        store = collaboration_acl._load_store(manager)
        if workflow_id not in store["policies"]:
            store["policies"][workflow_id] = {
                "workflow_id": workflow_id,
                "space_type": space_type,
                "owner_id": owner_id,
                "admin_personal_access": "explicit_only",
                "default_member_actions": ["read"],
                "members": [],
                "updated_at": time.time(),
            }
            collaboration_acl._save_store(manager, store)


def _can_read_report(manager, row: dict[str, Any], principal: PrincipalContext) -> bool:
    """Evaluate current report rights without modifying catalog data or reading artifacts."""
    decision = collaboration_acl.evaluate_run_access(
        manager,
        copy.deepcopy(row),
        principal_id=principal.principal_id,
        principal_groups=list(principal.principal_groups),
        is_admin=principal.is_admin,
        action="read",
        resource_scope="report_body",
        include_excerpts=False,
    )
    return decision.get("allowed") is True


def _remove_workflow_policy_best_effort(manager, workflow_id: str) -> None:
    with collaboration_acl._STORE_LOCK:
        store = collaboration_acl._load_store(manager)
        if workflow_id in store["policies"]:
            store["policies"].pop(workflow_id, None)
            collaboration_acl._save_store(manager, store)


def _experiment_guard(source_checker: SourceAccessChecker | None, required: bool):
    """Take the experiment lock last, after any handoff and catalog locks."""
    if required and isinstance(source_checker, _RequestSource):
        from ... import strategy_experiments

        return strategy_experiments._resolve_store(source_checker.request)._lock
    return nullcontext()


def _refresh_request_authority(
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None,
    pool_checker: PoolSnapshotChecker | None,
) -> PoolSnapshotChecker | None:
    """Re-resolve HTTP authority after waiting for the operation's locks."""
    if not isinstance(source_checker, _RequestSource):
        return pool_checker
    request = source_checker.request
    current = resolve_request_principal(request)
    enforce_report_project_write_boundary(current)
    if current != principal:
        raise WorkflowError("交接身份已变化", "handoff_identity_changed", 403)
    return _pool_snapshot_checker_from_request(request)


@contextmanager
def _authorized_handoff(manager, handoff_meta, principal, source_checker, pool_checker):
    """Recheck live authority after lock acquisition and hold it through commit or replay."""
    if not handoff_meta:
        raise WorkflowError("报告交接尚未完成", "report_access_denied", 403)
    with _experiment_guard(source_checker, handoff_meta["source_kind"] == "experiment"):
        pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
        _verify_stored_pool_snapshot(handoff_meta, principal=principal, pool_checker=pool_checker)
        verify_source_authorization(
            manager,
            principal=principal,
            source_kind=handoff_meta["source_kind"],
            source_run_id=handoff_meta["source_run_id"],
            source_version=handoff_meta["source_version"],
            snapshot=handoff_meta.get("frozen_pool_snapshot"),
            source_checker=source_checker,
        )
        yield
