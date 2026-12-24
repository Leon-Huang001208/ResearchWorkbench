"""Administrator-only, observational System gateway endpoint."""

import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..system_diagnostics import diagnose
from .data_bridge import LocalDataBridgeBroker

router = APIRouter(prefix="/api/server/system")
log = get_logger(__name__)


async def _observe(broker: LocalDataBridgeBroker, user_id: str) -> dict:
    # Broker.status expires pending jobs. Only read live flags under its lock.
    async with broker._lock:
        account = broker._users.get(user_id)
        if account is None or not account.devices:
            return {}
        now = time.monotonic()
        rows = []
        for device in account.devices.values():
            rows.append(
                {
                    "client_id": device.client_id,
                    "host_platform": device.host_platform,
                    "connected": device.is_live(now),
                    "disk_free_bytes": device.disk_free_bytes,
                    "reports_mounted": device.reports_mounted,
                }
            )
        return {"connected": any(row["connected"] for row in rows), "devices": rows}


@router.get("/diagnostics")
async def system_diagnostics(request: Request):
    headers = {"Cache-Control": "no-store"}
    user = getattr(request.state, "user", None)
    identities = request.headers.getlist("X-RWB-Page-User") + request.query_params.getlist(
        "rwb_user"
    )
    if user is None or any(value != user.id for value in identities):
        return JSONResponse({"code": "login_required"}, status_code=401, headers=headers)
    if user.role != "admin":
        return JSONResponse({"code": "administrator_required"}, status_code=403, headers=headers)
    try:
        bridge = await _observe(request.app.state.data_bridge, user.id)
        reader = getattr(request.app.state, "system_snapshot", None)
        snapshot = await reader(user.id) if reader else {}
    except PermissionError as exc:
        if exc.errno is None:
            return JSONResponse({"code": "access_denied"}, status_code=403, headers=headers)
        log.warning("system_diagnostics_unavailable")
        return JSONResponse({"code": "diagnostics_unavailable"}, status_code=503, headers=headers)
    except (OSError, RuntimeError, ValueError):
        log.warning("system_diagnostics_unavailable")
        return JSONResponse({"code": "diagnostics_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(diagnose(bridge, snapshot), headers=headers)
