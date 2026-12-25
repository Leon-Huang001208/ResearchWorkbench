"""R7 declarative onboarding, dynamic L4+ auto-routing, retirement approval & anti-rotation optimizer."""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

log = get_logger(__name__)

VALID_PROTOCOLS = frozenset({"api", "sdk", "mcp", "database", "web", "file", "plugin"})
VALID_AUTH_TYPES = frozenset({"none", "api_key", "oauth", "account", "credential_ref"})
VALID_HEALTH_STATES = frozenset({"healthy", "degraded", "paused", "retired"})
READINESS_ORDER = {"L1": 1, "L2": 2, "L3": 3, "L4": 4, "L5": 5}
FORBIDDEN_SECRET_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "secret",
        "secret_key",
        "password",
        "passwd",
        "token",
        "access_token",
        "refresh_token",
        "private_key",
    }
)
FORBIDDEN_ROTATION_STRATEGIES = frozenset(
    {
        "rotate_credentials",
        "credential_rotation",
        "account_rotation",
        "rate_limit_evasion",
        "round_robin_on_429",
        "bypass_rate_limit",
    }
)
_IDENTIFIER_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,95}$")
_PLUGIN_ENTRYPOINT_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_.]*:[a-zA-Z_][a-zA-Z0-9_]*$")


class RoutingLifecycleError(ValueError):
    """Structured error raised by R7 onboarding, routing, retirement, or cost optimizer."""

    def __init__(self, message: str, code: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _find_plaintext_secret_paths(obj: Any, prefix: str = "") -> list[str]:
    findings: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            key_norm = str(key).strip().lower()
            path = f"{prefix}.{key}" if prefix else str(key)
            if key_norm in FORBIDDEN_SECRET_KEYS and (
                (isinstance(value, str) and value.strip() and not value.startswith("cred://"))
                or isinstance(value, (int, float))
            ):
                findings.append(path)
            findings.extend(_find_plaintext_secret_paths(value, path))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            findings.extend(_find_plaintext_secret_paths(item, f"{prefix}[{idx}]"))
    return findings


def validate_declarative_source_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Validate a declarative plugin/source manifest without executing untrusted code."""
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(spec, dict):
        return {
            "valid": False,
            "errors": ["spec_must_be_object"],
            "warnings": [],
            "normalized_spec": None,
        }

    source_id = str(spec.get("source_id") or "").strip()
    if not _IDENTIFIER_RE.fullmatch(source_id):
        errors.append("invalid_source_id")

    name = str(spec.get("name") or "").strip()
    if not name or len(name) > 120:
        errors.append("invalid_source_name")

    vendor = str(spec.get("vendor") or "").strip()
    if not vendor or len(vendor) > 120:
        errors.append("invalid_vendor")

    protocol = str(spec.get("protocol") or "").strip().lower()
    if protocol not in VALID_PROTOCOLS:
        errors.append(f"unsupported_protocol:{protocol or 'missing'}")

    auth_type = str(spec.get("auth_type") or "none").strip().lower()
    if auth_type not in VALID_AUTH_TYPES:
        errors.append(f"unsupported_auth_type:{auth_type}")

    if protocol == "plugin":
        entrypoint = str(spec.get("plugin_entrypoint") or "").strip()
        if not _PLUGIN_ENTRYPOINT_RE.fullmatch(entrypoint):
            errors.append("invalid_plugin_entrypoint")

    secret_paths = _find_plaintext_secret_paths(spec)
    for path in secret_paths:
        errors.append(f"plaintext_secret_forbidden:{path}")

    raw_caps = spec.get("capabilities")
    normalized_caps: list[dict[str, Any]] = []
    if not isinstance(raw_caps, list) or not raw_caps:
        errors.append("capabilities_required")
    else:
        seen_caps: set[str] = set()
        for idx, cap in enumerate(raw_caps):
            if not isinstance(cap, dict):
                errors.append(f"capability_not_object:{idx}")
                continue
            cap_id = str(cap.get("capability_id") or "").strip()
            domain = str(cap.get("domain") or "").strip().lower()
            readiness = str(cap.get("readiness_level") or "L1").strip().upper()
            if not _IDENTIFIER_RE.fullmatch(cap_id):
                errors.append(f"invalid_capability_id:{idx}")
                continue
            if cap_id in seen_caps:
                errors.append(f"duplicate_capability_id:{cap_id}")
                continue
            seen_caps.add(cap_id)
            if not domain:
                errors.append(f"capability_domain_missing:{cap_id}")
            if readiness not in READINESS_ORDER:
                errors.append(f"invalid_readiness_level:{cap_id}:{readiness}")
                continue
            if READINESS_ORDER[readiness] < 4:
                warnings.append(f"capability_below_l4_not_auto_routable:{cap_id}:{readiness}")
            cost_per_call = float(cap.get("cost_per_call", 0.0))
            if cost_per_call < 0:
                errors.append(f"negative_cost_per_call:{cap_id}")
            priority = int(cap.get("priority", 50))
            quality_score = float(cap.get("quality_score", 80.0))
            health = str(cap.get("health") or "healthy").strip().lower()
            if health not in VALID_HEALTH_STATES:
                errors.append(f"invalid_capability_health:{cap_id}:{health}")
            normalized_caps.append(
                {
                    "capability_id": cap_id,
                    "domain": domain,
                    "readiness_level": readiness,
                    "priority": priority,
                    "cost_per_call": round(cost_per_call, 6),
                    "quality_score": round(quality_score, 2),
                    "health": health,
                    "storage_license": str(cap.get("storage_license") or "cache_only"),
                    "unit_standard": str(cap.get("unit_standard") or "standard"),
                }
            )

    raw_conns = spec.get("connections") or []
    normalized_conns: list[dict[str, Any]] = []
    if not isinstance(raw_conns, list):
        errors.append("connections_must_be_list")
    else:
        for idx, conn in enumerate(raw_conns):
            if not isinstance(conn, dict):
                errors.append(f"connection_not_object:{idx}")
                continue
            conn_id = str(conn.get("connection_id") or "").strip()
            if not _IDENTIFIER_RE.fullmatch(conn_id):
                errors.append(f"invalid_connection_id:{idx}")
                continue
            normalized_conns.append(
                {
                    "connection_id": conn_id,
                    "source_id": source_id,
                    "vendor": vendor,
                    "account_group": str(conn.get("account_group") or "default"),
                    "license_seat_id": str(conn.get("license_seat_id") or conn_id),
                    "authorized_tenants": sorted(
                        str(t) for t in (conn.get("authorized_tenants") or ["default"])
                    ),
                    "authorized_purposes": sorted(
                        str(p) for p in (conn.get("authorized_purposes") or ["research"])
                    ),
                    "cost_per_call": round(max(0.0, float(conn.get("cost_per_call", 0.0))), 6),
                    "remaining_quota": max(0, int(conn.get("remaining_quota", 10000))),
                    "rate_limit_rpm": max(1, int(conn.get("rate_limit_rpm", 60))),
                    "status": str(conn.get("status") or "healthy").strip().lower(),
                    "credential_ref": str(
                        conn.get("credential_ref") or f"cred://{source_id}/{conn_id}"
                    ),
                }
            )

    valid = len(errors) == 0
    normalized = (
        {
            "source_id": source_id,
            "name": name,
            "vendor": vendor,
            "protocol": protocol,
            "auth_type": auth_type,
            "plugin_entrypoint": spec.get("plugin_entrypoint"),
            "capabilities": normalized_caps,
            "connections": normalized_conns,
            "status": "active",
        }
        if valid
        else None
    )
    return {
        "valid": valid,
        "errors": errors,
        "warnings": warnings,
        "normalized_spec": normalized,
    }


@dataclass(frozen=True)
class LicensedConnection:
    """One isolated licensed connection seat for a vendor source."""

    connection_id: str
    source_id: str
    vendor: str
    account_group: str = "default"
    license_seat_id: str = ""
    authorized_tenants: tuple[str, ...] = ("default",)
    authorized_purposes: tuple[str, ...] = ("research",)
    cost_per_call: float = 0.0
    remaining_quota: int = 10000
    rate_limit_rpm: int = 60
    status: Literal["healthy", "degraded", "rate_limited", "paused", "revoked"] = "healthy"
    credential_ref: str = ""


@dataclass(frozen=True)
class ConnectionOptimizationPolicy:
    """Policy parameters for multi-connection cost optimization."""

    tenant_id: str = "default"
    purpose: str = "research"
    required_calls: int = 1
    strategy: str = "min_cost_authorized"
    rotate_accounts: bool = False
    evade_rate_limit: bool = False
    round_robin_on_429: bool = False
    primary_connection_id: str | None = None


def optimize_connection_selection(
    connections: list[LicensedConnection],
    policy: ConnectionOptimizationPolicy,
) -> dict[str, Any]:
    """Select the lowest-cost authorized licensed connection while forbidding rotation bypass."""
    strategy_norm = str(policy.strategy or "").strip().lower()
    if (
        policy.rotate_accounts
        or policy.evade_rate_limit
        or policy.round_robin_on_429
        or strategy_norm in FORBIDDEN_ROTATION_STRATEGIES
    ):
        log.warning(
            "connection_rotation_bypass_rejected",
            tenant_id=policy.tenant_id,
            strategy=strategy_norm,
            rotate_accounts=policy.rotate_accounts,
            evade_rate_limit=policy.evade_rate_limit,
            round_robin_on_429=policy.round_robin_on_429,
        )
        raise RoutingLifecycleError(
            "Credential or account rotation to evade vendor rate limits is strictly forbidden",
            "rotation_bypass_forbidden",
            403,
        )

    if policy.required_calls <= 0:
        raise RoutingLifecycleError(
            "required_calls must be positive", "invalid_required_calls", 422
        )

    # Detect implicit rate-limit evasion: primary connection is rate_limited and caller
    # attempts to fail over to a different account_group/seat for the same vendor.
    if policy.primary_connection_id:
        primary = next(
            (c for c in connections if c.connection_id == policy.primary_connection_id), None
        )
        if primary is not None and primary.status == "rate_limited":
            sibling_other_account = any(
                c.vendor == primary.vendor
                and c.connection_id != primary.connection_id
                and c.account_group != primary.account_group
                and c.status == "healthy"
                and policy.tenant_id in c.authorized_tenants
                and policy.purpose in c.authorized_purposes
                for c in connections
            )
            if sibling_other_account:
                log.warning(
                    "connection_rate_limit_evasion_detected",
                    primary_connection_id=primary.connection_id,
                    vendor=primary.vendor,
                    tenant_id=policy.tenant_id,
                )
                raise RoutingLifecycleError(
                    "Switching to a sibling vendor account while primary connection is rate-limited is forbidden",
                    "rotation_bypass_forbidden",
                    403,
                )

    eligible: list[LicensedConnection] = []
    rejected: list[dict[str, Any]] = []
    for conn in connections:
        reasons: list[str] = []
        if policy.tenant_id not in conn.authorized_tenants:
            reasons.append("tenant_not_authorized")
        if policy.purpose not in conn.authorized_purposes:
            reasons.append("purpose_not_authorized")
        if conn.status != "healthy":
            reasons.append(f"connection_status_{conn.status}")
        if conn.remaining_quota < policy.required_calls:
            reasons.append("insufficient_connection_quota")
        if reasons:
            rejected.append({"connection_id": conn.connection_id, "reasons": reasons})
        else:
            eligible.append(conn)

    if not eligible:
        return {
            "selected": None,
            "estimated_total_cost": None,
            "eligible_count": 0,
            "rejected": rejected,
            "reason": "no_authorized_healthy_connection",
        }

    # If ANY authorized connection for the same vendor in another account is rate_limited
    # and caller did not pin an account_group, prevent silent cross-account rotation around 429s
    # when multiple account groups are mixed in the candidate set for the same vendor.
    rate_limited_vendors = {
        c.vendor
        for c in connections
        if c.status == "rate_limited" and policy.tenant_id in c.authorized_tenants
    }
    if rate_limited_vendors:
        for cand in eligible:
            if cand.vendor in rate_limited_vendors:
                limited_groups = {
                    c.account_group
                    for c in connections
                    if c.vendor == cand.vendor
                    and c.status == "rate_limited"
                    and policy.tenant_id in c.authorized_tenants
                }
                if cand.account_group not in limited_groups:
                    log.warning(
                        "connection_cross_account_rotation_blocked",
                        vendor=cand.vendor,
                        candidate_connection_id=cand.connection_id,
                    )
                    raise RoutingLifecycleError(
                        "Cannot rotate across vendor account groups while another account is rate-limited",
                        "rotation_bypass_forbidden",
                        403,
                    )

    eligible.sort(
        key=lambda c: (
            c.cost_per_call,
            -c.remaining_quota,
            c.connection_id,
        )
    )
    chosen = eligible[0]
    total_cost = round(chosen.cost_per_call * policy.required_calls, 6)
    return {
        "selected": {
            "connection_id": chosen.connection_id,
            "source_id": chosen.source_id,
            "vendor": chosen.vendor,
            "account_group": chosen.account_group,
            "license_seat_id": chosen.license_seat_id or chosen.connection_id,
            "cost_per_call": chosen.cost_per_call,
            "remaining_quota": chosen.remaining_quota,
        },
        "estimated_total_cost": total_cost,
        "eligible_count": len(eligible),
        "rejected": rejected,
        "rotation_policy_enforced": True,
    }


@dataclass
class DownstreamDependent:
    """Active consumer relying on a source before retirement."""

    dependent_id: str
    dependent_type: Literal["report", "strategy", "workflow", "skill", "scheduled_job"]
    source_id: str
    active: bool = True
    owner: str = "workspace"
    extra: dict[str, Any] = field(default_factory=dict)


class DynamicSourceRouter:
    """Declarative source registry, L4+ auto-router, retirement gate & connection optimizer.

    Strictly lazy SQLite initialization: performs ZERO filesystem I/O in ``__init__``.
    """

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._initialized = False
        self._sources: dict[str, dict[str, Any]] = {}
        self._defaults: dict[str, str] = {}
        self._dependents: dict[str, list[dict[str, Any]]] = {}
        self._retirement_requests: dict[str, dict[str, Any]] = {}

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS routing_sources (
                        source_id TEXT PRIMARY KEY,
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS routing_dependents (
                        dependent_id TEXT PRIMARY KEY,
                        source_id TEXT NOT NULL,
                        payload_json TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS routing_retirements (
                        source_id TEXT PRIMARY KEY,
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    """)
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM routing_sources"
                ).fetchall():
                    src = json.loads(payload_json)
                    self._sources[src["source_id"]] = src
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM routing_dependents"
                ).fetchall():
                    dep = json.loads(payload_json)
                    self._dependents.setdefault(dep["source_id"], []).append(dep)
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM routing_retirements"
                ).fetchall():
                    ret = json.loads(payload_json)
                    self._retirement_requests[ret["source_id"]] = ret
        self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        return sqlite3.connect(str(self._db_path), timeout=10.0)

    def _persist_source(self, source: dict[str, Any]) -> None:
        if self._db_path is None:
            return
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO routing_sources (source_id, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (source["source_id"], json.dumps(source, ensure_ascii=False, sort_keys=True), now),
            )

    def _persist_dependent(self, dep: dict[str, Any]) -> None:
        if self._db_path is None:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO routing_dependents (dependent_id, source_id, payload_json)
                VALUES (?, ?, ?)
                ON CONFLICT(dependent_id) DO UPDATE SET
                    source_id = excluded.source_id,
                    payload_json = excluded.payload_json
                """,
                (
                    dep["dependent_id"],
                    dep["source_id"],
                    json.dumps(dep, ensure_ascii=False, sort_keys=True),
                ),
            )

    def _persist_retirement(self, record: dict[str, Any]) -> None:
        if self._db_path is None:
            return
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO routing_retirements (source_id, payload_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (record["source_id"], json.dumps(record, ensure_ascii=False, sort_keys=True), now),
            )

    def register_source_spec(self, spec: dict[str, Any]) -> dict[str, Any]:
        """Validate and register a declarative source/plugin specification."""
        validation = validate_declarative_source_spec(spec)
        if not validation["valid"]:
            raise RoutingLifecycleError(
                f"Invalid source spec: {', '.join(validation['errors'])}",
                "invalid_source_spec",
                422,
            )
        normalized = validation["normalized_spec"]
        assert normalized is not None
        with self._lock:
            self._ensure_initialized()
            normalized["registered_at"] = datetime.now(UTC).isoformat()
            self._sources[normalized["source_id"]] = normalized
            self._persist_source(normalized)
            log.info(
                "declarative_source_registered",
                source_id=normalized["source_id"],
                protocol=normalized["protocol"],
                capabilities=len(normalized["capabilities"]),
            )
            return {
                "registered": True,
                "source": normalized,
                "warnings": validation["warnings"],
            }

    def set_domain_default(self, domain: str, source_id: str) -> dict[str, Any]:
        """Explicit user action to set the long-term default source for a domain."""
        with self._lock:
            self._ensure_initialized()
            if source_id not in self._sources:
                raise RoutingLifecycleError(
                    f"Unknown source_id: {source_id}", "source_not_found", 404
                )
            self._defaults[domain.strip().lower()] = source_id
            return {"domain": domain.strip().lower(), "default_source": source_id}

    def register_downstream_dependent(self, dependent: DownstreamDependent) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            payload = asdict(dependent)
            items = self._dependents.setdefault(dependent.source_id, [])
            items[:] = [d for d in items if d["dependent_id"] != dependent.dependent_id]
            items.append(payload)
            self._persist_dependent(payload)
            return payload

    def pause_capability(self, source_id: str, capability_id: str, reason: str) -> dict[str, Any]:
        """AI-allowed temporary pause of an unhealthy capability without retiring the source."""
        with self._lock:
            self._ensure_initialized()
            src = self._sources.get(source_id)
            if src is None:
                raise RoutingLifecycleError(
                    f"Unknown source_id: {source_id}", "source_not_found", 404
                )
            for cap in src["capabilities"]:
                if cap["capability_id"] == capability_id:
                    cap["health"] = "paused"
                    cap["pause_reason"] = reason
                    self._persist_source(src)
                    log.info(
                        "source_capability_paused",
                        source_id=source_id,
                        capability_id=capability_id,
                        reason=reason,
                    )
                    return {
                        "source_id": source_id,
                        "capability_id": capability_id,
                        "health": "paused",
                        "reason": reason,
                    }
            raise RoutingLifecycleError(
                f"Capability {capability_id} not found on {source_id}",
                "capability_not_found",
                404,
            )

    def select_route(
        self,
        *,
        domain: str,
        capability_id: str | None = None,
        required_source: str | None = None,
        tenant_id: str = "default",
        purpose: str = "research",
        required_calls: int = 1,
        connection_policy: ConnectionOptimizationPolicy | None = None,
    ) -> dict[str, Any]:
        """Dynamically select the best L4+ healthy source & lowest-cost authorized connection."""
        domain_norm = domain.strip().lower()
        policy = connection_policy or ConnectionOptimizationPolicy(
            tenant_id=tenant_id,
            purpose=purpose,
            required_calls=required_calls,
        )
        # Validate anti-rotation policy upfront even before scanning candidates.
        if (
            policy.rotate_accounts
            or policy.evade_rate_limit
            or policy.round_robin_on_429
            or str(policy.strategy or "").strip().lower() in FORBIDDEN_ROTATION_STRATEGIES
        ):
            raise RoutingLifecycleError(
                "Credential or account rotation to evade vendor rate limits is strictly forbidden",
                "rotation_bypass_forbidden",
                403,
            )

        with self._lock:
            self._ensure_initialized()
            candidates: list[
                tuple[tuple[int, float, float, str], dict[str, Any], dict[str, Any]]
            ] = []
            rejected: list[dict[str, Any]] = []

            for src in self._sources.values():
                if required_source and src["source_id"] != required_source:
                    continue
                if src.get("status") == "retired":
                    rejected.append({"source_id": src["source_id"], "reason": "source_retired"})
                    continue
                for cap in src["capabilities"]:
                    if cap["domain"] != domain_norm:
                        continue
                    if capability_id and cap["capability_id"] != capability_id:
                        continue
                    level_num = READINESS_ORDER.get(cap["readiness_level"], 0)
                    if level_num < 4:
                        rejected.append(
                            {
                                "source_id": src["source_id"],
                                "capability_id": cap["capability_id"],
                                "readiness_level": cap["readiness_level"],
                                "reason": "readiness_below_l4",
                            }
                        )
                        continue
                    if cap["health"] != "healthy":
                        rejected.append(
                            {
                                "source_id": src["source_id"],
                                "capability_id": cap["capability_id"],
                                "health": cap["health"],
                                "reason": f"capability_unhealthy:{cap['health']}",
                            }
                        )
                        continue

                    # Evaluate connections if declared on this source
                    conn_selection = None
                    effective_cost = float(cap["cost_per_call"])
                    if src.get("connections"):
                        conn_objs = [
                            LicensedConnection(
                                connection_id=c["connection_id"],
                                source_id=src["source_id"],
                                vendor=c["vendor"],
                                account_group=c["account_group"],
                                license_seat_id=c["license_seat_id"],
                                authorized_tenants=tuple(c["authorized_tenants"]),
                                authorized_purposes=tuple(c["authorized_purposes"]),
                                cost_per_call=float(c["cost_per_call"]),
                                remaining_quota=int(c["remaining_quota"]),
                                rate_limit_rpm=int(c["rate_limit_rpm"]),
                                status=c["status"],
                                credential_ref=c["credential_ref"],
                            )
                            for c in src["connections"]
                        ]
                        conn_selection = optimize_connection_selection(conn_objs, policy)
                        if conn_selection["selected"] is None:
                            rejected.append(
                                {
                                    "source_id": src["source_id"],
                                    "capability_id": cap["capability_id"],
                                    "reason": "no_authorized_healthy_connection",
                                }
                            )
                            continue
                        effective_cost = float(conn_selection["selected"]["cost_per_call"])

                    sort_key = (
                        int(cap["priority"]),
                        effective_cost,
                        -float(cap["quality_score"]),
                        src["source_id"],
                    )
                    candidates.append(
                        (
                            sort_key,
                            {
                                "source_id": src["source_id"],
                                "vendor": src["vendor"],
                                "capability_id": cap["capability_id"],
                                "domain": cap["domain"],
                                "readiness_level": cap["readiness_level"],
                                "priority": cap["priority"],
                                "cost_per_call": effective_cost,
                                "quality_score": cap["quality_score"],
                                "connection": (
                                    conn_selection["selected"] if conn_selection else None
                                ),
                                "estimated_total_cost": (
                                    conn_selection["estimated_total_cost"]
                                    if conn_selection
                                    else round(effective_cost * policy.required_calls, 6)
                                ),
                            },
                            src,
                        )
                    )

            if not candidates:
                return {
                    "selected": None,
                    "domain": domain_norm,
                    "default_source_preserved": self._defaults.get(domain_norm),
                    "rejected": rejected,
                    "reason": (
                        "required_source_unavailable"
                        if required_source
                        else "no_l4_healthy_candidate"
                    ),
                }

            candidates.sort(key=lambda item: item[0])
            selected = candidates[0][1]
            return {
                "selected": selected,
                "domain": domain_norm,
                "default_source_preserved": self._defaults.get(domain_norm),
                "alternatives": [item[1] for item in candidates[1:]],
                "rejected": rejected,
            }

    def request_or_execute_retirement(
        self,
        source_id: str,
        *,
        reason: str,
        user_confirmed: bool = False,
        acknowledge_dependents: bool = False,
        actor: str = "ai_agent",
    ) -> dict[str, Any]:
        """Retirement workflow checking active downstream dependents and requiring user approval."""
        with self._lock:
            self._ensure_initialized()
            src = self._sources.get(source_id)
            if src is None:
                raise RoutingLifecycleError(
                    f"Unknown source_id: {source_id}", "source_not_found", 404
                )

            active_deps = [d for d in self._dependents.get(source_id, []) if d.get("active", True)]
            now = datetime.now(UTC).isoformat()

            if not user_confirmed:
                proposal = {
                    "source_id": source_id,
                    "status": "pending_user_confirmation",
                    "reason": reason,
                    "requested_by": actor,
                    "active_dependents": active_deps,
                    "dependent_count": len(active_deps),
                    "can_retire_without_override": len(active_deps) == 0,
                    "updated_at": now,
                }
                self._retirement_requests[source_id] = proposal
                self._persist_retirement(proposal)
                return proposal

            if active_deps and not acknowledge_dependents:
                blocked = {
                    "source_id": source_id,
                    "status": "blocked_active_dependents",
                    "code": "downstream_dependents_active",
                    "reason": reason,
                    "active_dependents": active_deps,
                    "dependent_count": len(active_deps),
                    "updated_at": now,
                }
                self._retirement_requests[source_id] = blocked
                self._persist_retirement(blocked)
                raise RoutingLifecycleError(
                    f"Cannot retire {source_id}: {len(active_deps)} active downstream dependents remain",
                    "downstream_dependents_active",
                    409,
                )

            src["status"] = "retired"
            src["retired_at"] = now
            src["retirement_reason"] = reason
            for cap in src["capabilities"]:
                cap["health"] = "retired"
            self._persist_source(src)

            completed = {
                "source_id": source_id,
                "status": "retired",
                "reason": reason,
                "approved_by": actor,
                "lineage_preserved": True,
                "acknowledged_dependents": active_deps,
                "retired_at": now,
            }
            self._retirement_requests[source_id] = completed
            self._persist_retirement(completed)
            log.info(
                "source_retired",
                source_id=source_id,
                approved_by=actor,
                acknowledged_dependents=len(active_deps),
            )
            return completed

    def snapshot_summary(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            return {
                "sources": list(self._sources.values()),
                "defaults": dict(self._defaults),
                "retirements": list(self._retirement_requests.values()),
            }
