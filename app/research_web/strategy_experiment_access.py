"""Trusted tenant-backend principal resolution and R29.8 project-resume verification adapter (R29.5 C).

Security boundary:
- Multi-user gateway (`multiuser/gateway.py`) and per-user tenant backend (`app/research_web/main.py`)
  run in separate processes. Gateway `request.state.user` NEVER crosses processes into tenant
  backends and is intentionally NEVER read or inherited by this module.
- When `RWB_TENANT_MODE=1`, trusted identity comes strictly from the live protected 0600
  `RWB_TENANT_GATEWAY_KEY_FILE` (matched against `X-RWB-Tenant-Gateway-Key` in constant time)
  combined with manager-injected process bindings (`RWB_TENANT_USER`, `RWB_TENANT_WORKSPACE`
  defaulting to `"research"`, `RWB_TENANT_GENERATION`, and `RWB_TENANT_MANAGER_INSTANCE`).
- Client-supplied headers (`X-RWB-Tenant-User`, `X-RWB-Page-User`, `X-Workspace-Id`,
  `X-Delegated-By`, `X-Acting-As`), query/body fields, and project plan `owner` labels are
  never accepted as principals or delegation grants.
- Provides stable public entrypoints for R29.8 (`project_plans`) without touching private
  internals of `strategy_experiments` or leaking restricted experiment titles/metadata.
"""

from __future__ import annotations

import hmac
import os
import re
import threading
import weakref
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any, Literal

from fastapi import Request

from core.observability import get_logger

from . import tenant_policy
from .store import StoreError

log = get_logger(__name__)

DEFAULT_WORKSPACE_ID = "research"
TENANT_MODE_ENV = "RWB_TENANT_MODE"
TENANT_USER_ENV = "RWB_TENANT_USER"
TENANT_WORKSPACE_ENV = "RWB_TENANT_WORKSPACE"
TENANT_GENERATION_ENV = "RWB_TENANT_GENERATION"
TENANT_MANAGER_ENV = "RWB_TENANT_MANAGER_INSTANCE"

_PRINCIPAL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:@/-]{0,127}$")
_EXPERIMENT_ID_RE = re.compile(r"^exp_[a-f0-9]{16}$")
_FROZEN_VERSION_RE = re.compile(r"^v[1-9][0-9]{0,9}:[a-f0-9]{64}$")

_ADAPTER_STORE_CACHE_LOCK = threading.Lock()
_ADAPTER_STORE_CACHE: weakref.WeakKeyDictionary[type[Any], dict[Path, Any]] = (
    weakref.WeakKeyDictionary()
)


class StrategyAccessError(Exception):
    """Fail-closed domain error for trusted principal & experiment resume checks."""

    def __init__(self, code: str, status: int = 403, message: str | None = None):
        super().__init__(message or code)
        self.code = code
        self.status = status
        self.message = message or code


@dataclass(frozen=True)
class TrustedTenantPrincipal:
    """Verified server/tenant-backend principal. Never supports sponsor/client delegation."""

    subject: str
    workspace_id: str = DEFAULT_WORKSPACE_ID
    granted_by: Literal["tenant_backend", "service_local"] = "tenant_backend"
    generation: str | None = None
    manager_instance: str | None = None

    def __post_init__(self) -> None:
        if (
            not isinstance(self.subject, str)
            or not _PRINCIPAL_ID_RE.fullmatch(self.subject)
            or not isinstance(self.workspace_id, str)
            or not _PRINCIPAL_ID_RE.fullmatch(self.workspace_id)
            or self.granted_by not in {"tenant_backend", "service_local"}
            or (
                self.generation is not None
                and (
                    not isinstance(self.generation, str)
                    or not _PRINCIPAL_ID_RE.fullmatch(self.generation)
                )
            )
            or (
                self.manager_instance is not None
                and (
                    not isinstance(self.manager_instance, str)
                    or not _PRINCIPAL_ID_RE.fullmatch(self.manager_instance)
                )
            )
        ):
            log.warning("strategy_access_principal_invalid")
            raise StrategyAccessError(
                "principal_invalid", 403, "Invalid trusted authorization principal"
            )

    def to_strategy_principal(self, api_module: Any) -> Any:
        """Convert into `strategy_experiments.AuthorizedPrincipal` when that module is present."""
        principal_cls = getattr(api_module, "AuthorizedPrincipal", None)
        if principal_cls is None:
            return self
        return principal_cls(
            subject=self.subject,
            workspace_id=self.workspace_id,
            granted_by=self.granted_by,
            generation=self.generation,
        )


@dataclass(frozen=True)
class ProjectExperimentResumeVerdict:
    """Redacted verdict for R29.8 project resume; never exposes restricted titles or payloads."""

    allowed: bool
    visible: bool
    valid: bool
    integrity_ok: bool
    reason: str
    experiment_id: str
    frozen_version: str
    reproducibility_status: str | None = None
    research_only: bool = True
    trading_authorized: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "visible": self.visible,
            "valid": self.valid,
            "integrity_ok": self.integrity_ok,
            "reason": self.reason,
            "experiment_id": self.experiment_id,
            "frozen_version": self.frozen_version,
            "reproducibility_status": self.reproducibility_status,
            "research_only": self.research_only,
            "trading_authorized": self.trading_authorized,
        }


def _read_live_gateway_key() -> str:
    """Read the tenant backend gateway key live from its protected 0600 file."""
    try:
        key = tenant_policy._gateway_key()
    except (OSError, ValueError, UnicodeError, TypeError) as exc:
        log.warning("strategy_access_gateway_key_revoked", error_type=type(exc).__name__)
        raise StrategyAccessError(
            "tenant_binding_revoked",
            403,
            "Tenant backend gateway binding is missing or revoked",
        ) from exc
    if not key:
        raise StrategyAccessError(
            "tenant_binding_revoked",
            403,
            "Tenant backend gateway binding is missing or revoked",
        )
    return key


def _read_tenant_process_binding() -> tuple[str, str, str | None, str | None]:
    """Read and validate authoritative tenant-backend process environment bindings."""
    tenant_user = os.environ.get(TENANT_USER_ENV, "").strip()
    if not tenant_user or not _PRINCIPAL_ID_RE.fullmatch(tenant_user):
        log.warning("strategy_access_tenant_subject_missing")
        raise StrategyAccessError(
            "tenant_subject_missing",
            403,
            "Tenant backend subject binding is missing",
        )

    raw_workspace = os.environ.get(TENANT_WORKSPACE_ENV, "").strip()
    workspace_id = raw_workspace if raw_workspace else DEFAULT_WORKSPACE_ID
    if not _PRINCIPAL_ID_RE.fullmatch(workspace_id):
        log.warning("strategy_access_tenant_workspace_invalid")
        raise StrategyAccessError(
            "tenant_workspace_mismatch",
            403,
            "Tenant backend workspace binding is invalid",
        )

    raw_generation = os.environ.get(TENANT_GENERATION_ENV, "").strip()
    generation = raw_generation if raw_generation else None
    if generation is not None and not _PRINCIPAL_ID_RE.fullmatch(generation):
        log.warning("strategy_access_tenant_generation_invalid")
        raise StrategyAccessError(
            "tenant_generation_mismatch",
            403,
            "Tenant backend generation binding is invalid",
        )

    raw_manager = os.environ.get(TENANT_MANAGER_ENV, "").strip()
    manager_instance = raw_manager if raw_manager else None
    if manager_instance is not None and not _PRINCIPAL_ID_RE.fullmatch(manager_instance):
        log.warning("strategy_access_tenant_manager_invalid")
        raise StrategyAccessError(
            "tenant_manager_mismatch",
            403,
            "Tenant backend manager binding is invalid",
        )
    return tenant_user, workspace_id, generation, manager_instance


def _coerce_injected_principal(injected: Any) -> TrustedTenantPrincipal:
    """Accept only explicit server-injected principal objects, never raw dicts or `request.state.user`."""
    if isinstance(injected, TrustedTenantPrincipal):
        return injected
    # Support `strategy_experiments.AuthorizedPrincipal` without creating a hard import cycle.
    cls_name = type(injected).__name__
    cls_module = getattr(type(injected), "__module__", "")
    if cls_name == "AuthorizedPrincipal" and cls_module == f"{__package__}.strategy_experiments":
        return TrustedTenantPrincipal(
            subject=getattr(injected, "subject", ""),
            workspace_id=getattr(injected, "workspace_id", DEFAULT_WORKSPACE_ID),
            granted_by=getattr(injected, "granted_by", "tenant_backend"),
            generation=getattr(injected, "generation", None),
            manager_instance=getattr(injected, "manager_instance", None),
        )
    log.warning("strategy_access_principal_malformed")
    raise StrategyAccessError("principal_unauthenticated", 403, "Authentication required")


def _run_revocation_check(
    principal: TrustedTenantPrincipal,
    revocation_check: Callable[[TrustedTenantPrincipal], bool] | None,
) -> None:
    if revocation_check is None:
        return
    try:
        still_valid = bool(revocation_check(principal))
    except Exception as exc:
        log.warning("strategy_access_revocation_check_failed", error_type=type(exc).__name__)
        raise StrategyAccessError(
            "principal_revoked", 403, "Principal authorization could not be confirmed"
        ) from exc
    if not still_valid:
        log.warning("strategy_access_principal_revoked")
        raise StrategyAccessError(
            "principal_revoked", 403, "Principal authorization has been revoked"
        )


def resolve_trusted_tenant_principal(
    request: Request,
    *,
    revocation_check: Callable[[TrustedTenantPrincipal], bool] | None = None,
) -> TrustedTenantPrincipal:
    """Resolve the authoritative server principal for HTTP requests; never inherits `request.state.user`.

    Rules (fail-closed):
    1. Rejects malformed `RWB_TENANT_MODE` values (must be unset, `""`, `"0"`, or `"1"`).
    2. Never reads `request.state.user` (gateway state does not cross processes into tenant backends).
    3. Never trusts client headers (`X-RWB-Tenant-User`, `X-RWB-Page-User`, `X-Workspace-Id`,
       `X-Delegated-By`, `X-Acting-As`), query params, JSON body fields, or plan `owner` labels.
    4. When `RWB_TENANT_MODE=1`:
       - Verifies `X-RWB-Tenant-Gateway-Key` against the live protected `RWB_TENANT_GATEWAY_KEY_FILE`.
       - Binds strictly to `RWB_TENANT_USER`, `RWB_TENANT_WORKSPACE` (default `"research"`),
         `RWB_TENANT_GENERATION`, and `RWB_TENANT_MANAGER_INSTANCE`.
       - If `request.state.strategy_principal` is also present, enforces exact match on every
         active tenant binding field (blocks in-process override or sponsor delegation).
    5. Outside tenant mode: accepts only explicit server-injected `request.state.strategy_principal`.
    6. Runs optional live `revocation_check(principal)` before returning.
    """
    raw_mode = os.environ.get(TENANT_MODE_ENV, "")
    if raw_mode not in {"", "0", "1"}:
        log.warning("strategy_access_tenant_mode_invalid")
        raise StrategyAccessError("tenant_mode_invalid", 403, "Invalid tenant mode configuration")

    injected = getattr(request.state, "strategy_principal", None)
    coerced_injected = _coerce_injected_principal(injected) if injected is not None else None

    if tenant_policy.enabled():
        expected_key = _read_live_gateway_key()
        provided_key = request.headers.get(tenant_policy.GATEWAY_HEADER, "")
        if (
            not isinstance(provided_key, str)
            or len(provided_key) > 128
            or not provided_key.isascii()
            or not expected_key.isascii()
            or not hmac.compare_digest(provided_key, expected_key)
        ):
            log.warning("strategy_access_gateway_key_denied")
            raise StrategyAccessError(
                "tenant_backend_auth_denied",
                403,
                "Tenant backend gateway authentication failed",
            )
        tenant_user, workspace_id, generation, manager_instance = _read_tenant_process_binding()
        resolved = TrustedTenantPrincipal(
            subject=tenant_user,
            workspace_id=workspace_id,
            granted_by="tenant_backend",
            generation=generation,
            manager_instance=manager_instance,
        )
        if coerced_injected is not None:
            if not hmac.compare_digest(coerced_injected.subject, resolved.subject):
                log.warning("strategy_access_tenant_principal_mismatch")
                raise StrategyAccessError(
                    "tenant_principal_mismatch",
                    403,
                    "Injected principal subject does not match tenant backend binding",
                )
            if not hmac.compare_digest(coerced_injected.workspace_id, resolved.workspace_id):
                log.warning("strategy_access_tenant_workspace_mismatch")
                raise StrategyAccessError(
                    "tenant_workspace_mismatch",
                    403,
                    "Injected principal workspace does not match tenant backend binding",
                )
            if resolved.generation is not None and (
                coerced_injected.generation is None
                or not hmac.compare_digest(coerced_injected.generation, resolved.generation)
            ):
                log.warning("strategy_access_tenant_generation_mismatch")
                raise StrategyAccessError(
                    "tenant_generation_mismatch",
                    403,
                    "Injected principal generation does not match tenant backend binding",
                )
            if (
                resolved.manager_instance is not None
                and coerced_injected.manager_instance is not None
                and not hmac.compare_digest(
                    coerced_injected.manager_instance, resolved.manager_instance
                )
            ):
                log.warning("strategy_access_tenant_manager_mismatch")
                raise StrategyAccessError(
                    "tenant_manager_mismatch",
                    403,
                    "Injected principal manager instance does not match tenant backend binding",
                )
        _run_revocation_check(resolved, revocation_check)
        return resolved

    if coerced_injected is not None:
        _run_revocation_check(coerced_injected, revocation_check)
        return coerced_injected

    log.warning("strategy_access_principal_missing")
    raise StrategyAccessError("principal_unauthenticated", 403, "Authentication required")


def _load_strategy_experiments(api_module: Any = None) -> Any | None:
    if api_module is not None:
        return api_module
    try:
        return import_module(".strategy_experiments", __package__)
    except ModuleNotFoundError as exc:
        if exc.name != f"{__package__}.strategy_experiments":
            raise
        log.warning("strategy_access_experiments_module_unavailable")
        return None


def resolve_experiment_store(request: Request, *, api_module: Any = None) -> Any:
    """Public, lock-safe `StrategyExperimentStore` resolver for R29.8 and downstream callers."""
    api = _load_strategy_experiments(api_module)
    if api is None:
        raise StrategyAccessError(
            "strategy_experiments_unavailable",
            503,
            "Strategy experiments module is not installed",
        )
    injected_store = getattr(request.app.state, "strategy_experiments_store", None)
    store_cls = getattr(api, "StrategyExperimentStore", None)
    if injected_store is not None and (store_cls is None or isinstance(injected_store, store_cls)):
        return injected_store

    domain_error_cls = getattr(api, "StrategyExperimentError", StrategyAccessError)
    for resolver_name in ("resolve_experiment_store", "_resolve_store"):
        delegate = getattr(api, resolver_name, None)
        if callable(delegate):
            try:
                return delegate(request)
            except StrategyAccessError:
                raise
            except domain_error_cls as exc:
                status = int(getattr(exc, "status", 503))
                code = str(getattr(exc, "code", "strategy_experiments_store_unavailable"))
                message = str(getattr(exc, "message", code))
                raise StrategyAccessError(code, status, message) from exc

    research = getattr(request.app.state, "research", None)
    research_store = getattr(research, "store", None)
    root = getattr(research_store, "root", None)
    if root is None or store_cls is None:
        raise StrategyAccessError(
            "strategy_experiments_store_unavailable",
            503,
            "Strategy experiment store root is unavailable",
        )
    resolved_root = Path(root).absolute()
    with _ADAPTER_STORE_CACHE_LOCK:
        per_class = _ADAPTER_STORE_CACHE.setdefault(store_cls, {})
        cached = per_class.get(resolved_root)
        if cached is None:
            cached = store_cls(resolved_root)
            per_class[resolved_root] = cached
        request.app.state.strategy_experiments_store = cached
        return cached


def _extract_reference(
    ref: Any,
    *,
    experiment_id: str | None = None,
    frozen_version: str | None = None,
) -> tuple[str, str]:
    if ref is not None:
        if isinstance(ref, Mapping):
            exp_id = str(ref.get("experiment_id") or "")
            ver = str(ref.get("frozen_version") or "")
        else:
            exp_id = str(getattr(ref, "experiment_id", "") or "")
            ver = str(getattr(ref, "frozen_version", "") or "")
        return exp_id, ver
    return str(experiment_id or ""), str(frozen_version or "")


def verify_project_experiment_reference(
    request: Request,
    *,
    experiment_id: str,
    frozen_version: str,
    require_fully_reproducible: bool = False,
    revocation_check: Callable[[TrustedTenantPrincipal], bool] | None = None,
    api_module: Any = None,
) -> ProjectExperimentResumeVerdict:
    """Public R29.8 project-resume verification entrypoint bound to trusted tenant principal.

    Performs pre-lookup and post-replay live tenant principal & revocation checks so mid-flight
    gateway key revocation, tenant generation switches, or account revocation fail closed.
    Raises `StrategyAccessError(..., status=503)` only for backend storage/infra failures; all
    auth/visibility/version/revocation denials return a redacted `ProjectExperimentResumeVerdict`
    with `allowed=False` and zero restricted title/content disclosure.
    """
    if (
        not isinstance(experiment_id, str)
        or not _EXPERIMENT_ID_RE.fullmatch(experiment_id)
        or not isinstance(frozen_version, str)
        or not _FROZEN_VERSION_RE.fullmatch(frozen_version)
    ):
        return ProjectExperimentResumeVerdict(
            allowed=False,
            visible=False,
            valid=False,
            integrity_ok=False,
            reason="invalid_reference",
            experiment_id=str(experiment_id or ""),
            frozen_version=str(frozen_version or ""),
        )

    try:
        principal_before = resolve_trusted_tenant_principal(
            request, revocation_check=revocation_check
        )
    except StrategyAccessError as exc:
        return ProjectExperimentResumeVerdict(
            allowed=False,
            visible=False,
            valid=False,
            integrity_ok=False,
            reason=exc.code,
            experiment_id=experiment_id,
            frozen_version=frozen_version,
        )

    api = _load_strategy_experiments(api_module)
    if api is None:
        return ProjectExperimentResumeVerdict(
            allowed=False,
            visible=False,
            valid=False,
            integrity_ok=False,
            reason="strategy_experiments_unavailable",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
        )

    store = resolve_experiment_store(request, api_module=api)
    strategy_principal = principal_before.to_strategy_principal(api)
    domain_error_cls = getattr(api, "StrategyExperimentError", StrategyAccessError)

    def _live_recheck(current: Any) -> bool:
        try:
            refreshed = resolve_trusted_tenant_principal(request, revocation_check=revocation_check)
        except StrategyAccessError:
            return False
        return (
            refreshed == principal_before
            and hmac.compare_digest(refreshed.subject, str(getattr(current, "subject", "")))
            and hmac.compare_digest(
                refreshed.workspace_id, str(getattr(current, "workspace_id", ""))
            )
            and refreshed.generation == getattr(current, "generation", None)
        )

    try:
        verdict = api.verify_experiment_access(
            store,
            principal=strategy_principal,
            experiment_id=experiment_id,
            frozen_version=frozen_version,
            require_fully_reproducible=require_fully_reproducible,
            revocation_check=_live_recheck,
        )
    except domain_error_cls as exc:
        status = int(getattr(exc, "status", 403))
        code = str(getattr(exc, "code", "experiment_access_denied"))
        if status >= 500:
            log.error("strategy_access_resume_backend_failed", code=code)
            raise StrategyAccessError(
                "experiment_check_failed", 503, "Experiment verification unavailable"
            ) from exc
        return ProjectExperimentResumeVerdict(
            allowed=False,
            visible=False,
            valid=False,
            integrity_ok=False,
            reason=code,
            experiment_id=experiment_id,
            frozen_version=frozen_version,
        )

    # Independent post-check guards against TOCTOU revocation even if an injected `api_module`
    # does not invoke `revocation_check` twice.
    try:
        principal_after = resolve_trusted_tenant_principal(
            request, revocation_check=revocation_check
        )
    except StrategyAccessError as exc:
        return ProjectExperimentResumeVerdict(
            allowed=False,
            visible=False,
            valid=False,
            integrity_ok=False,
            reason=exc.code,
            experiment_id=experiment_id,
            frozen_version=frozen_version,
        )
    if principal_after != principal_before:
        log.warning("strategy_access_principal_changed_mid_check")
        return ProjectExperimentResumeVerdict(
            allowed=False,
            visible=False,
            valid=False,
            integrity_ok=False,
            reason="principal_revoked",
            experiment_id=experiment_id,
            frozen_version=frozen_version,
        )

    visible = bool(getattr(verdict, "visible", False))
    valid = bool(getattr(verdict, "valid", False))
    integrity_ok = bool(getattr(verdict, "integrity_ok", False))
    exact_match = (
        getattr(verdict, "experiment_id", None) == experiment_id
        and getattr(verdict, "frozen_version", None) == frozen_version
    )
    allowed = visible and valid and integrity_ok and exact_match
    reason = str(getattr(verdict, "reason", "ok" if allowed else "experiment_not_visible"))
    if not exact_match and allowed is False and reason == "ok":
        reason = "frozen_version_mismatch"

    return ProjectExperimentResumeVerdict(
        allowed=allowed,
        visible=visible,
        valid=valid and exact_match,
        integrity_ok=integrity_ok,
        reason=reason,
        experiment_id=experiment_id,
        frozen_version=frozen_version,
        reproducibility_status=(
            getattr(verdict, "reproducibility_status", None) if visible else None
        ),
        research_only=True,
        trading_authorized=False,
    )


def make_project_experiment_verifier(
    request: Request,
    *,
    require_fully_reproducible: bool = False,
    revocation_check: Callable[[TrustedTenantPrincipal], bool] | None = None,
    api_module: Any = None,
) -> Callable[[Any], bool]:
    """Build a `ProjectPlan(..., verify=...)` callback compatible with R29.8 `project_plans.py`."""

    def _verify(ref: Any) -> bool:
        experiment_id, frozen_version = _extract_reference(ref)
        try:
            verdict = verify_project_experiment_reference(
                request,
                experiment_id=experiment_id,
                frozen_version=frozen_version,
                require_fully_reproducible=require_fully_reproducible,
                revocation_check=revocation_check,
                api_module=api_module,
            )
        except StrategyAccessError as exc:
            if exc.status >= 500:
                raise StoreError("实验校验暂不可用", "experiment_check_failed", 503) from exc
            return False
        return verdict.allowed

    return _verify
