"""Server-injected authorization principals, tenant bindings, and access verdict models."""

from __future__ import annotations

import hmac
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import Request

from core.observability import get_logger

from .common import (
    _PRINCIPAL_ID_RE,
    DEFAULT_WORKSPACE_ID,
    TENANT_GENERATION_ENV,
    TENANT_USER_ENV,
    TENANT_WORKSPACE_ENV,
    ReproducibilityStatus,
    StrategyExperimentError,
)

if TYPE_CHECKING:
    from ..strategy_experiments import AuthorizedPrincipal

log = get_logger(__name__)


def _facade() -> Any:
    from .. import strategy_experiments

    return strategy_experiments


def _read_tenant_gateway_key_live() -> str:
    """Read the tenant backend's gateway key live from its protected 0600 file."""
    tp = _facade().tenant_policy
    try:
        key = tp._gateway_key()
    except (OSError, ValueError, UnicodeError, TypeError) as exc:
        log.warning(
            "strategy_experiment_tenant_key_unavailable",
            error_type=type(exc).__name__,
        )
        raise StrategyExperimentError(
            "tenant_binding_revoked",
            403,
            "Tenant backend gateway binding is missing or revoked",
        ) from exc
    if not key:
        raise StrategyExperimentError(
            "tenant_binding_revoked",
            403,
            "Tenant backend gateway binding is missing or revoked",
        )
    return key


def _tenant_backend_binding() -> tuple[str, str, str | None]:
    """Return `(tenant_user, workspace_id, generation)` from process-level tenant env.

    Fails closed when `RWB_TENANT_MODE=1` is active and any mandatory binding is missing
    or malformed, or when the protected gateway key file has been revoked/removed.
    """
    _facade()._read_tenant_gateway_key_live()
    tenant_user = os.environ.get(TENANT_USER_ENV, "").strip()
    if not tenant_user or not _PRINCIPAL_ID_RE.fullmatch(tenant_user):
        log.warning("strategy_experiment_tenant_subject_missing")
        raise StrategyExperimentError(
            "tenant_subject_missing",
            403,
            "Tenant backend subject binding is missing",
        )
    raw_ws = os.environ.get(TENANT_WORKSPACE_ENV, "").strip()
    workspace_id = raw_ws if raw_ws else DEFAULT_WORKSPACE_ID
    if not _PRINCIPAL_ID_RE.fullmatch(workspace_id):
        log.warning("strategy_experiment_tenant_workspace_invalid")
        raise StrategyExperimentError(
            "tenant_workspace_mismatch",
            403,
            "Tenant backend workspace binding is invalid",
        )
    raw_gen = os.environ.get(TENANT_GENERATION_ENV, "").strip()
    generation = raw_gen if raw_gen else None
    if generation is not None and not _PRINCIPAL_ID_RE.fullmatch(generation):
        log.warning("strategy_experiment_tenant_generation_invalid")
        raise StrategyExperimentError(
            "tenant_generation_mismatch",
            403,
            "Tenant backend generation binding is invalid",
        )
    return tenant_user, workspace_id, generation


def _enforce_tenant_binding(principal: AuthorizedPrincipal) -> None:
    """Verify `principal` matches live tenant-backend process bindings when tenant mode is on."""
    se = _facade()
    if not se.tenant_policy.enabled():
        return
    tenant_user, expected_workspace, expected_generation = se._tenant_backend_binding()
    if not hmac.compare_digest(principal.subject, tenant_user):
        log.warning("strategy_experiment_tenant_principal_mismatch")
        raise StrategyExperimentError(
            "tenant_principal_mismatch",
            403,
            "Principal subject does not match tenant backend binding",
        )
    if not hmac.compare_digest(principal.workspace_id, expected_workspace):
        log.warning("strategy_experiment_tenant_workspace_mismatch")
        raise StrategyExperimentError(
            "tenant_workspace_mismatch",
            403,
            "Principal workspace does not match tenant backend binding",
        )
    if expected_generation is not None and (
        principal.generation is None
        or not hmac.compare_digest(principal.generation, expected_generation)
    ):
        log.warning("strategy_experiment_tenant_generation_mismatch")
        raise StrategyExperimentError(
            "tenant_generation_mismatch",
            403,
            "Principal generation does not match active tenant backend",
        )


def resolve_service_principal(
    *,
    local_subject: str | None = None,
    workspace_id: str = DEFAULT_WORKSPACE_ID,
    gateway_key: str | None = None,
) -> AuthorizedPrincipal:
    """Construct a verified server-side `AuthorizedPrincipal` for in-process callers (e.g. Harness R29.8).

    - In tenant mode (`RWB_TENANT_MODE=1`): requires live gateway key match (`gateway_key`),
      reads the authoritative subject/workspace/generation from tenant backend bindings, and
      rejects any attempt to supply a differing `local_subject` or `workspace_id` (no delegation).
    - Outside tenant mode (single-user local process): requires an explicit non-empty
      `local_subject` supplied by the local server context.
    """
    se = _facade()
    if se.tenant_policy.enabled():
        expected_key = se._read_tenant_gateway_key_live()
        if (
            not isinstance(gateway_key, str)
            or not gateway_key
            or len(gateway_key) > 128
            or not hmac.compare_digest(gateway_key, expected_key)
        ):
            log.warning("strategy_experiment_service_gateway_key_denied")
            raise StrategyExperimentError(
                "tenant_backend_auth_denied",
                403,
                "Valid tenant gateway key is required",
            )
        tenant_user, expected_workspace, expected_generation = se._tenant_backend_binding()
        if local_subject is not None and not hmac.compare_digest(local_subject, tenant_user):
            log.warning("strategy_experiment_delegation_denied")
            raise StrategyExperimentError(
                "tenant_principal_mismatch",
                403,
                "Subject override or sponsor delegation is forbidden in tenant mode",
            )
        if not hmac.compare_digest(workspace_id, expected_workspace):
            log.warning("strategy_experiment_workspace_override_denied")
            raise StrategyExperimentError(
                "tenant_workspace_mismatch",
                403,
                "Workspace does not match tenant backend binding",
            )
        return se.AuthorizedPrincipal(
            subject=tenant_user,
            workspace_id=expected_workspace,
            granted_by="tenant_backend",
            generation=expected_generation,
        )

    if not isinstance(local_subject, str) or not local_subject.strip():
        raise StrategyExperimentError(
            "principal_unauthenticated",
            403,
            "Server-side local subject binding is required",
        )
    return se.AuthorizedPrincipal(
        subject=local_subject.strip(),
        workspace_id=workspace_id,
        granted_by="service_local",
    )


def resolve_authorized_principal(request: Request) -> AuthorizedPrincipal:
    """Resolve the verified server-side principal via `strategy_experiment_access` (fail-closed)."""
    from .. import strategy_experiment_access

    se = _facade()
    revocation_check = getattr(request.app.state, "strategy_principal_revocation_check", None)
    try:
        trusted = strategy_experiment_access.resolve_trusted_tenant_principal(
            request,
            revocation_check=revocation_check if callable(revocation_check) else None,
        )
    except strategy_experiment_access.StrategyAccessError as exc:
        raise StrategyExperimentError(exc.code, exc.status, exc.message) from exc
    return se.AuthorizedPrincipal(
        subject=trusted.subject,
        workspace_id=trusted.workspace_id,
        granted_by=trusted.granted_by,
        generation=trusted.generation,
    )


@dataclass(frozen=True)
class ExperimentAccessVerdict:
    """Server-side visibility & validity verdict returned to Harness R29.8 and API callers."""

    visible: bool
    valid: bool
    integrity_ok: bool
    reason: str
    experiment_id: str
    frozen_version: str
    reproducibility_status: ReproducibilityStatus | None = None
    input_manifest_sha256: str | None = None
    result_sha256: str | None = None
    known_as_of: str | None = None
    owner_subject: str | None = None
    workspace_id: str | None = None
    research_only: bool = True
    trading_authorized: bool = False
    checked_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "visible": self.visible,
            "valid": self.valid,
            "integrity_ok": self.integrity_ok,
            "reason": self.reason,
            "experiment_id": self.experiment_id,
            "frozen_version": self.frozen_version,
            "reproducibility_status": self.reproducibility_status,
            "input_manifest_sha256": self.input_manifest_sha256,
            "result_sha256": self.result_sha256,
            "known_as_of": self.known_as_of,
            "owner_subject": self.owner_subject,
            "workspace_id": self.workspace_id,
            "research_only": self.research_only,
            "trading_authorized": self.trading_authorized,
            "checked_at": self.checked_at,
        }


def _check_revocation(
    principal: AuthorizedPrincipal,
    revocation_check: Callable[[AuthorizedPrincipal], bool] | None,
) -> None:
    _facade()._enforce_tenant_binding(principal)
    if revocation_check is None:
        return
    try:
        still_authorized = bool(revocation_check(principal))
    except Exception as exc:
        log.warning(
            "strategy_experiment_revocation_check_failed",
            error_type=type(exc).__name__,
        )
        raise StrategyExperimentError(
            "principal_revoked", 403, "Principal authorization could not be confirmed"
        ) from exc
    if not still_authorized:
        log.warning("strategy_experiment_principal_revoked")
        raise StrategyExperimentError(
            "principal_revoked", 403, "Principal authorization has been revoked"
        )
