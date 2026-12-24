"""Account-scoped recovery evidence, without a restore or scheduler command."""

import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..system_recovery import RecoverySource, assess_recovery
from .accounts import Account

router = APIRouter(prefix="/api/server/system")
log = get_logger(__name__)


@router.get("/recovery")
async def recovery(request: Request):
    headers = {"Cache-Control": "no-store"}
    user = getattr(request.state, "user", None)
    if (
        not isinstance(user, Account)
        or not user.enabled
        or not user.id.strip()
        or request.headers.getlist("X-RWB-Page-User") != [user.id]
        or any(value != user.id for value in request.query_params.getlist("rwb_user"))
    ):
        return JSONResponse({"code": "login_required"}, status_code=401, headers=headers)
    try:
        if user.role != "admin":
            raise PermissionError("administrator_required")
        read = getattr(request.app.state, "system_recovery_source", None)
        source = await read(user.id) if read else None
        if not isinstance(source, RecoverySource):
            raise TypeError("missing_recovery_source")
        result = assess_recovery(user.id, source, now=int(time.time()))
    except PermissionError:
        return JSONResponse({"code": "access_denied"}, status_code=403, headers=headers)
    except (
        OSError,
        RuntimeError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        OverflowError,
    ):
        log.warning("system_recovery_unavailable")
        return JSONResponse({"code": "recovery_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(result, headers=headers)
