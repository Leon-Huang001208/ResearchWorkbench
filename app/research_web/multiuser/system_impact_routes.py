"""Account-scoped management home. No execution endpoints."""

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..system_impact import ImpactSource, management_impact
from .accounts import Account

router = APIRouter(prefix="/api/server/system")
log = get_logger(__name__)


def configure(app, pool, client):
    from ..tenant_policy import GATEWAY_HEADER

    async def read(user_id):
        backend_for_readonly = getattr(pool, "backend_for_readonly", None)
        if backend_for_readonly is None:
            raise RuntimeError("impact_backend_unavailable")
        backend = await backend_for_readonly(user_id)
        if not backend.key or backend.service_only:
            raise RuntimeError("impact_identity_unavailable")
        ticket = await pool.request_started(user_id, backend)
        try:
            response = await client.post(
                backend.url + "/api/research/internal/system-impact",
                headers={
                    GATEWAY_HEADER: backend.key,
                    "X-RWB-Impact-User": user_id,
                    "Origin": backend.url,
                },
                timeout=10,
                follow_redirects=False,
            )
            if response.status_code in (401, 403):
                raise PermissionError("impact_scope_denied")
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or not all(
                isinstance(data.get(k), dict) for k in ("runs", "reports")
            ):
                raise ValueError("impact_invalid")
            runs = data["runs"]

            def permits(actor, kind, key, action):
                if actor != user_id:
                    return False
                if kind == "run":
                    return key in runs and action in ("read", "diagnose")
                return False

            return ImpactSource(data["tenant_id"], runs, {}, permits, lambda _: None)
        finally:
            await pool.request_finished(user_id, ticket)

    app.state.system_impact_source = read


@router.get("/impact")
async def impact(request: Request):
    headers = {"Cache-Control": "no-store"}
    account = getattr(request.state, "user", None)
    if (
        not isinstance(account, Account)
        or not account.enabled
        or not account.id
        or request.headers.getlist("X-RWB-Page-User") != [account.id]
        or any(key != account.id for key in request.query_params.getlist("rwb_user"))
    ):
        return JSONResponse({"code": "login_required"}, status_code=401, headers=headers)
    reader = getattr(request.app.state, "system_impact_source", None)
    try:
        source = await reader(account.id) if reader else None
        if not isinstance(source, ImpactSource):
            raise TypeError("impact_missing")
        result = management_impact(account, source)
    except PermissionError:
        return JSONResponse({"code": "access_denied"}, status_code=403, headers=headers)
    except (httpx.HTTPError, OSError, ValueError, RuntimeError, LookupError, TypeError):
        log.warning("system_impact_unavailable")
        return JSONResponse({"code": "impact_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(result, headers=headers)
