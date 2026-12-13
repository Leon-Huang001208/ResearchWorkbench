"""Topic dashboard builder powered by ResearchWorkbench DataHub snapshots and local datasets."""

from .engine import (
    DASHBOARD_TEMPLATES,
    DashboardAuditResult,
    DashboardCard,
    DashboardChart,
    DashboardSpec,
    audit_dashboard,
    build_dashboard_html,
)
from .providers import (
    LocalDatasetProvider,
    RwbDataHubProvider,
    SnapshotPayload,
    UnifiedLakeProvider,
)

__all__ = [
    "DASHBOARD_TEMPLATES",
    "DashboardAuditResult",
    "DashboardCard",
    "DashboardChart",
    "DashboardSpec",
    "LocalDatasetProvider",
    "RwbDataHubProvider",
    "SnapshotPayload",
    "UnifiedLakeProvider",
    "audit_dashboard",
    "build_dashboard_html",
]
