"""Read-only projection of account-scoped observations. No collection or dispatch."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

log = get_logger(__name__)
ZONES = (
    "core",
    "sources",
    "warehouse",
    "knowledge",
    "analytics",
    "artifacts",
    "runtime",
    "cache",
    "temporary",
    "logs",
    "backup",
)
ENVIRONMENTS = ("development", "testing", "production", "sandbox")
COMPONENTS = (
    "web",
    "runtime",
    "scheduler",
    "connector",
    "executor",
    "knowledge",
    "harness",
    "renderer",
)
WORK = ("dataset", "watchlist", "analysis", "automation", "report", "history", "delivery")


def _record(value):
    return value if isinstance(value, dict) else {}


def _choice(value, allowed):
    return value if isinstance(value, str) and value in allowed else "unknown"


def _flag(value, yes, no):
    return yes if value is True else no if value is False else "unknown"


def _size(value):
    return value if type(value) is int and 0 <= value < 2**63 else None


def _device(row):
    grant = _choice(row.get("grant"), ("approved", "pending", "revoked"))
    connected = _flag(row.get("connected"), "online", "offline")
    if grant in ("revoked", "pending"):
        state = grant
    elif row.get("maintenance") is True:
        state = "maintenance"
    elif connected != "online":
        state = connected
    elif grant != "approved":
        state = "unknown"
    elif row.get("busy") is True:
        state = "busy"
    elif row.get("maintenance") is not False or row.get("busy") is not False:
        state = "unknown"
    else:
        state = _flag(row.get("capable"), "available", "restricted")
    return {
        "platform": _choice(row.get("host_platform"), ("darwin", "windows", "linux")),
        "connection": connected,
        "grant": grant,
        "state": state,
        "free_bytes": _size(row.get("disk_free_bytes")) if connected == "online" else None,
        "reports": (
            _flag(row.get("reports_mounted"), "mounted", "unmounted")
            if connected == "online"
            else "unknown"
        ),
    }


def _storage(row):
    state = _flag(row.get("mounted"), "mounted", "offline")
    if state == "mounted":
        state = _flag(row.get("identity_verified"), "verified", "mismatch")
    free = _size(row.get("free_bytes")) if state == "verified" else None
    reserve = _size(row.get("reserve_bytes"))
    if free is not None and reserve is not None and free < reserve:
        state = "low_space"
    return {"state": state, "free_bytes": free}


def diagnose(bridge: dict, snapshot: dict) -> dict:
    """Use only current, already authorized observations from the same account."""
    bridge = _record(bridge)
    snapshot = _record(snapshot)
    devices = bridge.get("devices")
    rows = devices if isinstance(devices, list) else []
    storage = _record(snapshot.get("storage"))
    services = _record(snapshot.get("services"))
    facts = {"bridge": _flag(bridge.get("connected"), "online", "offline")}
    if facts["bridge"] == "online" and not rows:
        facts["devices"] = "unknown"
    aliases: dict[str, str | None] = {}
    equipment = []
    assessments = _record(snapshot.get("assessments"))
    for index, row in enumerate(rows):
        row = _record(row)
        client = row.get("client_id")
        policy = _record(assessments.get(client)) if isinstance(client, str) and client else {}
        device = _device(
            {**row, **{key: policy.get(key) for key in ("grant", "capable", "busy", "maintenance")}}
        )
        if isinstance(client, str) and client:
            aliases[client] = None if client in aliases else f"device.{index}"
        equipment.append(device)
        facts[f"device.{index}"] = device["state"]
    zones = {key: _storage(_record(storage[key])) for key in ZONES if key in storage}
    for key, zone in zones.items():
        facts[f"storage.{key}"] = zone["state"]
    for key in COMPONENTS:
        if key in services or key in ("web", "runtime"):
            facts[f"service.{key}"] = _flag(
                _record(services.get(key)).get("ready"), "ready", "not_ready"
            )
    environment = _choice(snapshot.get("environment"), ENVIRONMENTS)
    facts["environment"] = environment
    if not zones:
        facts["storage"] = "unknown"
    problems = {
        key
        for key, state in facts.items()
        if state
        in (
            "revoked",
            "pending",
            "maintenance",
            "busy",
            "restricted",
            "offline",
            "low_space",
            "mismatch",
            "not_ready",
        )
    }
    unknown = [key for key, state in facts.items() if state == "unknown"]
    impacts = []
    business = _record(snapshot.get("business"))
    for kind in WORK:
        if kind not in business:
            continue
        row = _record(business[kind])
        dependencies = row.get("depends_on")
        valid = isinstance(dependencies, list) and all(isinstance(d, str) for d in dependencies)
        refs = {d for d in dependencies if not d.startswith("device.")} if valid else set()
        valid = valid and len(refs) == len(set(dependencies))
        if "client_id" in row:
            client = row["client_id"]
            alias = aliases.get(client) if isinstance(client, str) else None
            if alias:
                refs.add(alias)
            else:
                valid = False
        observed = _choice(
            row.get("state"),
            ("current", "delayed", "failed", "waiting", "accessible", "unavailable"),
        )
        if (
            observed == "unknown"
            or not valid
            or refs.difference(facts)
            or refs.intersection(unknown)
        ):
            unknown.append(f"business.{kind}")
        impacts.append(
            {
                "kind": kind,
                "observed": observed,
                "count": _size(row.get("count")),
                "possible_blockers": sorted(problems.intersection(refs)),
            }
        )
    if not impacts:
        unknown.append("business")
    degraded = problems or any(
        item["observed"] in ("delayed", "failed", "waiting", "unavailable") for item in impacts
    )
    return {
        "health": "attention" if degraded else "unknown" if unknown else "healthy",
        "facts": facts,
        "devices": equipment,
        "storage": zones,
        "impact": impacts,
        "unknown": unknown,
        "check_first": sorted(problems),
    }


def register_system_diagnostics(app: FastAPI, *, admin, data_bridge, read_snapshot=None) -> None:
    """Mount in the authenticated gateway. Providers must return account-local facts only."""

    @app.get("/api/server/system/diagnostics")
    async def system_diagnostics(request: Request):
        user = admin(request)
        try:
            bridge = await data_bridge.status(user.id)
            snapshot = await read_snapshot(user.id) if read_snapshot else {}
        except (OSError, RuntimeError, ValueError):
            log.warning("system_diagnostics_unavailable")
            return JSONResponse(
                {"code": "diagnostics_unavailable"},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(diagnose(bridge, snapshot), headers={"Cache-Control": "no-store"})
