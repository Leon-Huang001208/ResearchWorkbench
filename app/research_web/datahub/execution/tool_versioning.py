"""R11 tool major-versioning (tool_version), dual-major compatibility & impact analyzer."""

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

_MAJOR_VERSION_RE = re.compile(r"^v[1-9][0-9]*$")
ConsumerType = Literal[
    "report", "strategy", "workflow", "skill", "scheduled_job", "external_client"
]


class ToolVersioningError(ValueError):
    """Structured error raised by R11 tool versioning and migration governance."""

    def __init__(self, message: str, code: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class DeprecationMetadata:
    """Lifecycle deprecation and sunset notice for a major tool version."""

    deprecated_since: str
    sunset_date: str | None = None
    replacement_version: str = "v2"
    migration_guide: str = ""
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class ToolVersionContract:
    """Major-versioned DataHub business tool contract."""

    tool_id: str
    tool_version: str
    semver: str
    status: Literal["active", "deprecated", "sunset_pending", "retired"] = "active"
    required_params: tuple[str, ...] = ()
    optional_params: tuple[str, ...] = ()
    default_values: dict[str, Any] = field(default_factory=dict)
    output_fields: dict[str, str] = field(default_factory=dict)
    semantic_rules: dict[str, str] = field(default_factory=dict)
    deprecation: DeprecationMetadata | None = None
    breaking_changes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool_id": self.tool_id,
            "tool_version": self.tool_version,
            "semver": self.semver,
            "status": self.status,
            "required_params": list(self.required_params),
            "optional_params": list(self.optional_params),
            "default_values": dict(self.default_values),
            "output_fields": dict(self.output_fields),
            "semantic_rules": dict(self.semantic_rules),
            "deprecation": self.deprecation.to_dict() if self.deprecation else None,
            "breaking_changes": list(self.breaking_changes),
        }


@dataclass(frozen=True)
class DependentConsumer:
    """Registered downstream report, strategy, workflow, skill, or external caller."""

    consumer_id: str
    consumer_type: ConsumerType
    tool_id: str
    pinned_version: str
    used_params: tuple[str, ...] = ()
    consumed_fields: tuple[str, ...] = ()
    depends_on_defaults: bool = True
    critical_reproducibility: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "consumer_id": self.consumer_id,
            "consumer_type": self.consumer_type,
            "tool_id": self.tool_id,
            "pinned_version": self.pinned_version,
            "used_params": list(self.used_params),
            "consumed_fields": list(self.consumed_fields),
            "depends_on_defaults": self.depends_on_defaults,
            "critical_reproducibility": self.critical_reproducibility,
        }


def _seed_contracts() -> list[ToolVersionContract]:
    return [
        ToolVersionContract(
            tool_id="get_stock_kline",
            tool_version="v1",
            semver="1.4.0",
            status="deprecated",
            required_params=("symbol", "start_date", "end_date"),
            optional_params=("period", "adjust"),
            default_values={"period": "daily", "adjust": "none"},
            output_fields={
                "trade_date": "string",
                "open": "float",
                "high": "float",
                "low": "float",
                "close": "float",
                "volume": "float",
            },
            semantic_rules={
                "adjustment_default": "none",
                "volume_unit": "shares",
                "pit_mode": "latest",
            },
            deprecation=DeprecationMetadata(
                deprecated_since="2026-10-01",
                sunset_date=None,
                replacement_version="v2",
                migration_guide="Explicitly pass adjustment_mode='none' or migrate to qfq_pit and rename period->frequency.",
                reason="v2 standardizes frequency naming, adds explicit PIT adjustment_mode, and returns canonical currency/unit metadata.",
            ),
        ),
        ToolVersionContract(
            tool_id="get_stock_kline",
            tool_version="v2",
            semver="2.0.0",
            status="active",
            required_params=("symbol", "start_date", "end_date"),
            optional_params=("frequency", "adjustment_mode", "as_of_date"),
            default_values={"frequency": "1d", "adjustment_mode": "qfq_pit"},
            output_fields={
                "trade_date": "string",
                "open": "float",
                "high": "float",
                "low": "float",
                "close": "float",
                "volume_shares": "float",
                "currency": "string",
            },
            semantic_rules={
                "adjustment_default": "qfq_pit",
                "volume_unit": "shares",
                "pit_mode": "point_in_time",
            },
            breaking_changes=(
                "param_renamed:period->frequency",
                "param_renamed:adjust->adjustment_mode",
                "field_renamed:volume->volume_shares",
                "semantic_default_changed:adjustment_default:none->qfq_pit",
            ),
        ),
        ToolVersionContract(
            tool_id="get_stock_financials",
            tool_version="v1",
            semver="1.2.0",
            status="deprecated",
            required_params=("symbol",),
            optional_params=("report_type", "periods"),
            default_values={"report_type": "annual", "periods": 4},
            output_fields={
                "report_date": "string",
                "revenue": "float",
                "net_profit": "float",
                "roe": "float",
            },
            semantic_rules={
                "amount_unit": "cny_yuan",
                "pit_mode": "latest_restated",
            },
            deprecation=DeprecationMetadata(
                deprecated_since="2026-11-01",
                sunset_date=None,
                replacement_version="v2",
                migration_guide="Adopt disclose_date PIT filtering and handle amount_unit metadata.",
                reason="v2 enforces PIT announce_date visibility and explicit accounting standard tags.",
            ),
        ),
        ToolVersionContract(
            tool_id="get_stock_financials",
            tool_version="v2",
            semver="2.0.0",
            status="active",
            required_params=("symbol", "as_of_date"),
            optional_params=("statement_type", "periods"),
            default_values={"statement_type": "annual", "periods": 8},
            output_fields={
                "report_date": "string",
                "announce_date": "string",
                "revenue": "float",
                "net_profit_attributable": "float",
                "roe_pct": "float",
                "amount_unit": "string",
            },
            semantic_rules={
                "amount_unit": "cny_yuan",
                "pit_mode": "point_in_time_announce_date",
            },
            breaking_changes=(
                "param_added_required:as_of_date",
                "param_renamed:report_type->statement_type",
                "field_renamed:net_profit->net_profit_attributable",
                "field_renamed:roe->roe_pct",
                "semantic_changed:pit_mode:latest_restated->point_in_time_announce_date",
            ),
        ),
    ]


class ToolVersionRegistry:
    """Concurrent major-version tool registry, dual-major router & impact analyzer.

    Strictly lazy SQLite initialization: performs ZERO filesystem I/O in ``__init__``.
    """

    def __init__(self, db_path: Path | None = None, *, load_seeds: bool = True) -> None:
        self._db_path = db_path
        self._load_seeds = load_seeds
        self._lock = threading.RLock()
        self._initialized = False
        self._contracts: dict[tuple[str, str], ToolVersionContract] = {}
        self._dependents: dict[str, DependentConsumer] = {}

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        if self._load_seeds:
            for item in _seed_contracts():
                self._contracts[(item.tool_id, item.tool_version)] = item
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS tool_version_contracts (
                        tool_id TEXT NOT NULL,
                        tool_version TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY (tool_id, tool_version)
                    );
                    CREATE TABLE IF NOT EXISTS tool_version_dependents (
                        consumer_id TEXT PRIMARY KEY,
                        tool_id TEXT NOT NULL,
                        payload_json TEXT NOT NULL
                    );
                    """)
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM tool_version_contracts"
                ).fetchall():
                    raw = json.loads(payload_json)
                    dep = (
                        DeprecationMetadata(**raw["deprecation"])
                        if raw.get("deprecation")
                        else None
                    )
                    contract = ToolVersionContract(
                        tool_id=raw["tool_id"],
                        tool_version=raw["tool_version"],
                        semver=raw["semver"],
                        status=raw["status"],
                        required_params=tuple(raw.get("required_params") or ()),
                        optional_params=tuple(raw.get("optional_params") or ()),
                        default_values=dict(raw.get("default_values") or {}),
                        output_fields=dict(raw.get("output_fields") or {}),
                        semantic_rules=dict(raw.get("semantic_rules") or {}),
                        deprecation=dep,
                        breaking_changes=tuple(raw.get("breaking_changes") or ()),
                    )
                    self._contracts[(contract.tool_id, contract.tool_version)] = contract
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM tool_version_dependents"
                ).fetchall():
                    raw = json.loads(payload_json)
                    consumer = DependentConsumer(
                        consumer_id=raw["consumer_id"],
                        consumer_type=raw["consumer_type"],
                        tool_id=raw["tool_id"],
                        pinned_version=raw["pinned_version"],
                        used_params=tuple(raw.get("used_params") or ()),
                        consumed_fields=tuple(raw.get("consumed_fields") or ()),
                        depends_on_defaults=bool(raw.get("depends_on_defaults", True)),
                        critical_reproducibility=bool(raw.get("critical_reproducibility", False)),
                    )
                    self._dependents[consumer.consumer_id] = consumer
        self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        return sqlite3.connect(str(self._db_path), timeout=10.0)

    def _persist_contract(self, contract: ToolVersionContract) -> None:
        if self._db_path is None:
            return
        now = datetime.now(UTC).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_version_contracts (tool_id, tool_version, payload_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(tool_id, tool_version) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    updated_at = excluded.updated_at
                """,
                (
                    contract.tool_id,
                    contract.tool_version,
                    json.dumps(contract.to_dict(), ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )

    def _persist_dependent(self, consumer: DependentConsumer) -> None:
        if self._db_path is None:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_version_dependents (consumer_id, tool_id, payload_json)
                VALUES (?, ?, ?)
                ON CONFLICT(consumer_id) DO UPDATE SET
                    tool_id = excluded.tool_id,
                    payload_json = excluded.payload_json
                """,
                (
                    consumer.consumer_id,
                    consumer.tool_id,
                    json.dumps(consumer.to_dict(), ensure_ascii=False, sort_keys=True),
                ),
            )

    def register_contract(self, contract: ToolVersionContract) -> dict[str, Any]:
        if not _MAJOR_VERSION_RE.fullmatch(contract.tool_version):
            raise ToolVersioningError(
                f"Invalid tool_version '{contract.tool_version}' (expected v1, v2, ...)",
                "invalid_tool_version",
                422,
            )
        with self._lock:
            self._ensure_initialized()
            self._contracts[(contract.tool_id, contract.tool_version)] = contract
            self._persist_contract(contract)
            log.info(
                "tool_version_registered",
                tool_id=contract.tool_id,
                tool_version=contract.tool_version,
                status=contract.status,
            )
            return contract.to_dict()

    def deprecate_version(
        self,
        tool_id: str,
        tool_version: str,
        deprecation: DeprecationMetadata,
    ) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            existing = self._contracts.get((tool_id, tool_version))
            if existing is None:
                raise ToolVersioningError(
                    f"Unknown contract {tool_id}@{tool_version}", "tool_version_not_found", 404
                )
            updated = ToolVersionContract(
                tool_id=existing.tool_id,
                tool_version=existing.tool_version,
                semver=existing.semver,
                status="sunset_pending" if deprecation.sunset_date else "deprecated",
                required_params=existing.required_params,
                optional_params=existing.optional_params,
                default_values=dict(existing.default_values),
                output_fields=dict(existing.output_fields),
                semantic_rules=dict(existing.semantic_rules),
                deprecation=deprecation,
                breaking_changes=existing.breaking_changes,
            )
            self._contracts[(tool_id, tool_version)] = updated
            self._persist_contract(updated)
            return updated.to_dict()

    def register_dependent(self, consumer: DependentConsumer) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            if (consumer.tool_id, consumer.pinned_version) not in self._contracts:
                raise ToolVersioningError(
                    f"Dependent references unknown tool version {consumer.tool_id}@{consumer.pinned_version}",
                    "tool_version_not_found",
                    404,
                )
            self._dependents[consumer.consumer_id] = consumer
            self._persist_dependent(consumer)
            return consumer.to_dict()

    def list_contracts(self, tool_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            items = list(self._contracts.values())
            if tool_id:
                items = [c for c in items if c.tool_id == tool_id]
            items.sort(key=lambda c: (c.tool_id, int(c.tool_version[1:])))
            return [c.to_dict() for c in items]

    def resolve_tool_invocation(
        self,
        tool_id: str,
        *,
        tool_version: str | None = None,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Dual-major compatibility router preserving v1 and v2 concurrently."""
        args = dict(arguments or {})
        with self._lock:
            self._ensure_initialized()
            if tool_version is None:
                available = [
                    c
                    for c in self._contracts.values()
                    if c.tool_id == tool_id and c.status == "active"
                ]
                if not available:
                    raise ToolVersioningError(
                        f"No active version found for tool {tool_id}",
                        "tool_version_not_found",
                        404,
                    )
                available.sort(key=lambda c: int(c.tool_version[1:]), reverse=True)
                contract = available[0]
            else:
                contract = self._contracts.get((tool_id, tool_version))
                if contract is None:
                    raise ToolVersioningError(
                        f"Tool version {tool_id}@{tool_version} not registered",
                        "tool_version_not_found",
                        404,
                    )

            if contract.status == "retired":
                raise ToolVersioningError(
                    f"Tool version {tool_id}@{contract.tool_version} is retired",
                    "tool_version_retired",
                    410,
                )

            allowed_params = set(contract.required_params) | set(contract.optional_params)
            missing_required = [p for p in contract.required_params if p not in args]
            unknown_params = sorted(k for k in args if k not in allowed_params)
            if missing_required:
                raise ToolVersioningError(
                    f"Missing required params for {tool_id}@{contract.tool_version}: {', '.join(missing_required)}",
                    "missing_required_params",
                    422,
                )
            if unknown_params:
                raise ToolVersioningError(
                    f"Unsupported params for {tool_id}@{contract.tool_version}: {', '.join(unknown_params)}",
                    "unsupported_params_for_version",
                    422,
                )

            resolved_args = {**contract.default_values, **args}
            warnings: list[dict[str, Any]] = []
            if contract.status in {"deprecated", "sunset_pending"} and contract.deprecation:
                warnings.append(
                    {
                        "code": "tool_version_deprecated",
                        "tool_id": contract.tool_id,
                        "tool_version": contract.tool_version,
                        "deprecated_since": contract.deprecation.deprecated_since,
                        "sunset_date": contract.deprecation.sunset_date,
                        "replacement_version": contract.deprecation.replacement_version,
                        "migration_guide": contract.deprecation.migration_guide,
                    }
                )

            concurrent_majors = sorted(
                (
                    c.tool_version
                    for c in self._contracts.values()
                    if c.tool_id == tool_id and c.status != "retired"
                ),
                key=lambda v: int(v[1:]),
            )
            return {
                "tool_id": contract.tool_id,
                "tool_version": contract.tool_version,
                "semver": contract.semver,
                "status": contract.status,
                "concurrent_major_versions": concurrent_majors,
                "resolved_arguments": resolved_args,
                "semantic_rules": dict(contract.semantic_rules),
                "output_fields": dict(contract.output_fields),
                "deprecation_warnings": warnings,
            }

    def analyze_major_bump_impact(
        self,
        tool_id: str,
        from_version: str,
        to_version: str,
    ) -> dict[str, Any]:
        """Identify breaking downstream reports/strategies/workflows & generate migration actions."""
        with self._lock:
            self._ensure_initialized()
            old_c = self._contracts.get((tool_id, from_version))
            new_c = self._contracts.get((tool_id, to_version))
            if old_c is None or new_c is None:
                raise ToolVersioningError(
                    f"Both {tool_id}@{from_version} and {tool_id}@{to_version} must exist",
                    "tool_version_not_found",
                    404,
                )

            old_params = set(old_c.required_params) | set(old_c.optional_params)
            new_params = set(new_c.required_params) | set(new_c.optional_params)
            removed_params = sorted(old_params - new_params)
            added_required_params = sorted(
                set(new_c.required_params) - set(old_c.required_params) - set(old_c.optional_params)
            )
            removed_fields = sorted(set(old_c.output_fields) - set(new_c.output_fields))
            type_changed_fields = sorted(
                k
                for k in (set(old_c.output_fields) & set(new_c.output_fields))
                if old_c.output_fields[k] != new_c.output_fields[k]
            )
            changed_defaults = {
                k: {"from": old_c.default_values.get(k), "to": new_c.default_values.get(k)}
                for k in (set(old_c.default_values) | set(new_c.default_values))
                if old_c.default_values.get(k) != new_c.default_values.get(k)
            }
            changed_semantics = {
                k: {"from": old_c.semantic_rules.get(k), "to": new_c.semantic_rules.get(k)}
                for k in (set(old_c.semantic_rules) | set(new_c.semantic_rules))
                if old_c.semantic_rules.get(k) != new_c.semantic_rules.get(k)
            }

            # Parse rename hints from breaking_changes for concrete migration guidance
            param_renames: dict[str, str] = {}
            field_renames: dict[str, str] = {}
            for tag in new_c.breaking_changes:
                if tag.startswith("param_renamed:") and "->" in tag:
                    src, dst = tag.split(":", 1)[1].split("->", 1)
                    param_renames[src] = dst
                elif tag.startswith("field_renamed:") and "->" in tag:
                    src, dst = tag.split(":", 1)[1].split("->", 1)
                    field_renames[src] = dst

            consumers = [
                c
                for c in self._dependents.values()
                if c.tool_id == tool_id and c.pinned_version == from_version
            ]
            impacted_consumers: list[dict[str, Any]] = []
            breaking_count = 0
            semantic_review_count = 0

            for consumer in sorted(consumers, key=lambda c: c.consumer_id):
                actions: list[dict[str, Any]] = []
                severity = "compatible"

                for param in consumer.used_params:
                    if param in removed_params:
                        severity = "breaking"
                        replacement = param_renames.get(param)
                        actions.append(
                            {
                                "action_type": "rename_param" if replacement else "remove_param",
                                "target": param,
                                "before": param,
                                "after": replacement,
                                "auto_migratable": bool(
                                    replacement and not consumer.critical_reproducibility
                                ),
                                "requires_user_confirmation": consumer.critical_reproducibility
                                or consumer.consumer_type in {"strategy", "external_client"},
                                "instruction": (
                                    f"Rename parameter '{param}' to '{replacement}' in {consumer.consumer_id}."
                                    if replacement
                                    else f"Remove obsolete parameter '{param}' in {consumer.consumer_id}."
                                ),
                            }
                        )

                for req in added_required_params:
                    if req not in consumer.used_params:
                        severity = "breaking"
                        actions.append(
                            {
                                "action_type": "supply_required_param",
                                "target": req,
                                "before": None,
                                "after": req,
                                "auto_migratable": False,
                                "requires_user_confirmation": True,
                                "instruction": f"Supply newly required parameter '{req}' for {consumer.consumer_id}.",
                            }
                        )

                for fld in consumer.consumed_fields:
                    if fld in removed_fields or fld in type_changed_fields:
                        severity = "breaking"
                        replacement = field_renames.get(fld)
                        actions.append(
                            {
                                "action_type": (
                                    "rename_output_field"
                                    if replacement
                                    else "update_output_schema_binding"
                                ),
                                "target": fld,
                                "before": old_c.output_fields.get(fld),
                                "after": replacement or new_c.output_fields.get(fld),
                                "auto_migratable": bool(
                                    replacement and not consumer.critical_reproducibility
                                ),
                                "requires_user_confirmation": consumer.critical_reproducibility
                                or consumer.consumer_type
                                in {"strategy", "report", "external_client"},
                                "instruction": (
                                    f"Map output field '{fld}' -> '{replacement}' in {consumer.consumer_id}."
                                    if replacement
                                    else f"Update handling of changed/removed output field '{fld}' in {consumer.consumer_id}."
                                ),
                            }
                        )

                if changed_semantics and (
                    consumer.depends_on_defaults or consumer.critical_reproducibility
                ):
                    if severity == "compatible":
                        severity = "semantic_review_required"
                    for rule_key, diff in sorted(changed_semantics.items()):
                        actions.append(
                            {
                                "action_type": "verify_semantic_change",
                                "target": rule_key,
                                "before": diff["from"],
                                "after": diff["to"],
                                "auto_migratable": False,
                                "requires_user_confirmation": True,
                                "instruction": (
                                    f"Validate semantic change '{rule_key}' ({diff['from']} -> {diff['to']}) "
                                    f"for {consumer.consumer_type} '{consumer.consumer_id}' before bumping to {to_version}."
                                ),
                            }
                        )

                if severity == "breaking":
                    breaking_count += 1
                elif severity == "semantic_review_required":
                    semantic_review_count += 1

                impacted_consumers.append(
                    {
                        "consumer_id": consumer.consumer_id,
                        "consumer_type": consumer.consumer_type,
                        "pinned_version": consumer.pinned_version,
                        "critical_reproducibility": consumer.critical_reproducibility,
                        "impact_severity": severity,
                        "migration_actions": actions,
                    }
                )

            return {
                "tool_id": tool_id,
                "from_version": from_version,
                "to_version": to_version,
                "contract_diff": {
                    "removed_params": removed_params,
                    "added_required_params": added_required_params,
                    "removed_output_fields": removed_fields,
                    "type_changed_output_fields": type_changed_fields,
                    "changed_defaults": changed_defaults,
                    "changed_semantics": changed_semantics,
                },
                "total_pinned_consumers": len(consumers),
                "breaking_consumers": breaking_count,
                "semantic_review_consumers": semantic_review_count,
                "can_retire_from_version": len(consumers) == 0,
                "consumers": impacted_consumers,
            }

    def retire_version(
        self,
        tool_id: str,
        tool_version: str,
        *,
        user_confirmed: bool = False,
    ) -> dict[str, Any]:
        """Retire a major version only after user confirmation and zero pinned dependents."""
        with self._lock:
            self._ensure_initialized()
            existing = self._contracts.get((tool_id, tool_version))
            if existing is None:
                raise ToolVersioningError(
                    f"Unknown contract {tool_id}@{tool_version}", "tool_version_not_found", 404
                )
            if not user_confirmed:
                raise ToolVersioningError(
                    "Explicit user confirmation is required to retire a major tool version",
                    "user_confirmation_required",
                    403,
                )
            pinned = [
                c.consumer_id
                for c in self._dependents.values()
                if c.tool_id == tool_id and c.pinned_version == tool_version
            ]
            if pinned:
                raise ToolVersioningError(
                    f"Cannot retire {tool_id}@{tool_version}: unmigrated consumers {pinned}",
                    "active_dependents_block_retirement",
                    409,
                )
            retired = ToolVersionContract(
                tool_id=existing.tool_id,
                tool_version=existing.tool_version,
                semver=existing.semver,
                status="retired",
                required_params=existing.required_params,
                optional_params=existing.optional_params,
                default_values=dict(existing.default_values),
                output_fields=dict(existing.output_fields),
                semantic_rules=dict(existing.semantic_rules),
                deprecation=existing.deprecation,
                breaking_changes=existing.breaking_changes,
            )
            self._contracts[(tool_id, tool_version)] = retired
            self._persist_contract(retired)
            return retired.to_dict()

    def snapshot_summary(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            return {
                "contracts": self.list_contracts(),
                "dependents": [c.to_dict() for c in self._dependents.values()],
            }
