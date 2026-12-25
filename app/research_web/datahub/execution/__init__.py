"""DataHub execution governance package (R5, R7, R11, R16, R17).

All sub-managers use strict lazy SQLite initialization (ZERO filesystem I/O in ``__init__``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .query_scheduler import (
    DOMAIN_SPEC_TABLE,
    LANE_RANK,
    RESOURCES_12,
    PriorityLane,
    QuerySchedulerError,
    ResourceType,
    ScheduledTask,
    SingleflightCoalescer,
    UnifiedResourceScheduler,
    VendorContractQuota,
    build_singleflight_key,
    estimate_query_cost,
    plan_multi_domain_query,
)
from .routing_lifecycle import (
    ConnectionOptimizationPolicy,
    DownstreamDependent,
    DynamicSourceRouter,
    LicensedConnection,
    RoutingLifecycleError,
    optimize_connection_selection,
    validate_declarative_source_spec,
)
from .tier_policy import (
    DEFAULT_TIER_SPECS,
    AutoEnrollmentCandidate,
    EnrollmentQuotaBudget,
    TierCode,
    TierPolicyError,
    TierPolicyManager,
    TierSpec,
)
from .tool_versioning import (
    DependentConsumer,
    DeprecationMetadata,
    ToolVersionContract,
    ToolVersioningError,
    ToolVersionRegistry,
)
from .version_manifest import (
    FORECAST_HORIZONS_DAYS,
    StorageObservation,
    StoreSnapshotState,
    VersionManifestError,
    VersionManifestManager,
    compute_manifest_checksum,
    forecast_storage_growth,
)


class DataHubExecutionFacade:
    """Unified lazy facade over R5/R7/R11/R16/R17 execution governance managers."""

    def __init__(self, data_root: Path | None = None) -> None:
        self._db_path = (data_root / "datahub_execution.sqlite3") if data_root is not None else None
        # Zero filesystem I/O in __init__: managers open SQLite only on first read/write.
        self.tiers = TierPolicyManager(db_path=self._db_path)
        self.routing = DynamicSourceRouter(db_path=self._db_path)
        self.tool_versions = ToolVersionRegistry(db_path=self._db_path)
        self.manifests = VersionManifestManager(db_path=self._db_path)
        self.scheduler = UnifiedResourceScheduler()

    def status(self) -> dict[str, Any]:
        return {
            "tiers": self.tiers.snapshot_summary(),
            "routing": self.routing.snapshot_summary(),
            "tool_versions": self.tool_versions.snapshot_summary(),
            "manifests": self.manifests.snapshot_summary(),
            "scheduler": self.scheduler.snapshot_status(),
        }


__all__ = [
    "DEFAULT_TIER_SPECS",
    "DOMAIN_SPEC_TABLE",
    "FORECAST_HORIZONS_DAYS",
    "LANE_RANK",
    "RESOURCES_12",
    "AutoEnrollmentCandidate",
    "ConnectionOptimizationPolicy",
    "DataHubExecutionFacade",
    "DependentConsumer",
    "DeprecationMetadata",
    "DownstreamDependent",
    "DynamicSourceRouter",
    "EnrollmentQuotaBudget",
    "LicensedConnection",
    "PriorityLane",
    "QuerySchedulerError",
    "ResourceType",
    "RoutingLifecycleError",
    "ScheduledTask",
    "SingleflightCoalescer",
    "StorageObservation",
    "StoreSnapshotState",
    "TierCode",
    "TierPolicyError",
    "TierPolicyManager",
    "TierSpec",
    "ToolVersionContract",
    "ToolVersionRegistry",
    "ToolVersioningError",
    "UnifiedResourceScheduler",
    "VendorContractQuota",
    "VersionManifestError",
    "VersionManifestManager",
    "build_singleflight_key",
    "compute_manifest_checksum",
    "estimate_query_cost",
    "forecast_storage_growth",
    "optimize_connection_selection",
    "plan_multi_domain_query",
    "validate_declarative_source_spec",
]
