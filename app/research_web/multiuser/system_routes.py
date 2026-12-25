"""Administrator-only, observational System gateway endpoints."""

import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..host_wiring import ProductionInventoryStore
from ..system_business import business_snapshot_reader
from ..system_diagnostics import diagnose
from ..system_impact import management_impact
from ..system_observation import gateway_snapshot_reader
from ..system_retention import RetentionSource, retention_preview
from .data_bridge import LocalDataBridgeBroker

router = APIRouter(prefix="/api/server/system")
log = get_logger(__name__)


def configure(app, accounts, pool, *, impact_source=None):
    """Mount production ServiceProbe, BusinessSnapshot, and SystemInventory readers on gateway."""
    base_snapshot = gateway_snapshot_reader(accounts, pool)
    app.state.system_base_snapshot = base_snapshot
    if impact_source is not None:
        business_reader = business_snapshot_reader(
            accounts, base_snapshot, impact_source, management_impact
        )
    else:
        business_reader = base_snapshot
    app.state.system_business_snapshot = business_reader
    app.state.system_snapshot = business_reader

    inventory_store = ProductionInventoryStore(pool)
    inventory_source = inventory_store.reader(accounts, pool)
    app.state.system_inventory_store = inventory_store
    app.state.system_inventory_source = inventory_source
    app.state.system_retention_source = inventory_source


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


def _require_admin(request: Request, headers: dict[str, str]):
    user = getattr(request.state, "user", None)
    identities = request.headers.getlist("X-RWB-Page-User") + request.query_params.getlist(
        "rwb_user"
    )
    if user is None or any(value != user.id for value in identities):
        return None, JSONResponse({"code": "login_required"}, status_code=401, headers=headers)
    if user.role != "admin":
        return None, JSONResponse(
            {"code": "administrator_required"}, status_code=403, headers=headers
        )
    return user, None


@router.get("/diagnostics")
async def system_diagnostics(request: Request):
    headers = {"Cache-Control": "no-store"}
    user, denied = _require_admin(request, headers)
    if denied is not None:
        return denied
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


@router.get("/business")
async def system_business(request: Request):
    headers = {"Cache-Control": "no-store"}
    user, denied = _require_admin(request, headers)
    if denied is not None:
        return denied
    try:
        reader = getattr(request.app.state, "system_business_snapshot", None) or getattr(
            request.app.state, "system_snapshot", None
        )
        snapshot = await reader(user.id) if reader else {}
    except PermissionError as exc:
        if exc.errno is None:
            return JSONResponse({"code": "access_denied"}, status_code=403, headers=headers)
        log.warning("system_business_unavailable")
        return JSONResponse({"code": "business_unavailable"}, status_code=503, headers=headers)
    except (OSError, RuntimeError, ValueError, TypeError):
        log.warning("system_business_unavailable")
        return JSONResponse({"code": "business_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(
        {
            "read_only": True,
            "environment": snapshot.get("environment", "unknown"),
            "services": snapshot.get("services", {}),
            "business": snapshot.get("business", {}),
        },
        headers=headers,
    )


@router.get("/inventory")
async def system_inventory(request: Request):
    headers = {"Cache-Control": "no-store"}
    user, denied = _require_admin(request, headers)
    if denied is not None:
        return denied
    reader = getattr(request.app.state, "system_inventory_source", None)
    if reader is None:
        return JSONResponse({"code": "inventory_unavailable"}, status_code=503, headers=headers)
    try:
        source = await reader(user.id)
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
        log.warning("system_inventory_route_unavailable")
        return JSONResponse({"code": "inventory_unavailable"}, status_code=503, headers=headers)
    return JSONResponse(result, headers=headers)
