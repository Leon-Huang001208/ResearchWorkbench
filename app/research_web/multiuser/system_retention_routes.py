"""Administrator-only retention preview. No file operations."""

import asyncio

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..system_retention import RetentionSource, retention_preview
from .accounts import Account
from .quota import resolve_user_quota_bytes

router = APIRouter(prefix="/api/server/system")
log = get_logger(__name__)


def _cached_estimate(state, user_id):
    usage = state.quota_tracker.cached_usage_estimate(user_id, state.pool)
    if usage is None:
        raise ValueError("missing_usage_estimate")
    policy = state.accounts.get_user_governance(user_id)
    return {
        "read_only": True,
        "inventory_bytes": None,
        "growth_bytes": {"7": None, "30": None, "90": None},
        "temporary_candidate_bytes": None,
        "review_bytes": None,
        "protected_bytes": None,
        "cache_excess_bytes": None,
        "estimates": {
            "operations": {},
            "warehouse": None,
            "account": {
                "storage_used_bytes": usage,
                "storage_quota_bytes": resolve_user_quota_bytes(policy["quota_bytes"]),
            },
        },
    }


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
        default_store = (
            getattr(read, "_default_inventory_store", None) if read is not None else None
        )
        if read is None or (
            default_store is not None and not default_store.has_publication(user.id)
        ):
            result = await asyncio.to_thread(_cached_estimate, request.app.state, user.id)
        else:
            source = await read(user.id)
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
