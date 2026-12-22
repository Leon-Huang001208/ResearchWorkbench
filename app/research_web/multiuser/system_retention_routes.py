"""Administrator-only retention preview. No file operations."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..system_retention import RetentionSource, retention_preview
from .accounts import Account

router = APIRouter(prefix="/api/server/system")
log = get_logger(__name__)


@router.get("/retention")
async def retention(request: Request):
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
        read = getattr(request.app.state, "system_retention_source", None)
        source = await read(user.id) if read else None
        if not isinstance(source, RetentionSource):
            raise TypeError("missing_inventory")
        result = retention_preview(user.id, source)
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
        log.warning("system_retention_unavailable")
        return JSONResponse({"code": "retention_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(result, headers=headers)
