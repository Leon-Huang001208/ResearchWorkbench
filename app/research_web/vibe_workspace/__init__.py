"""Vibe Investing Persistent Workspace, Sandboxed HTML Dashboard & On-Demand Skill Router.

Provides:
- Tenant-isolated SQLite WAL workspace persistence with path-traversal/symlink-safe artifact
  storage (`store.py`).
- Deterministic, zero-CDN, XSS-safe interactive HTML dashboard compiler (`html_dashboard.py`).
- Concise Vibe-Trading on-demand skill router for minimal prompt budgets (`skill_router.py`).
- Fail-closed FastAPI router mounted at `/api/research/vibe-workspace` (`routes.py`).
"""

from __future__ import annotations

from .html_dashboard import generate_interactive_dashboard
from .routes import router
from .skill_router import SKILL_CATALOG, list_skill_catalog, route_query_to_skills
from .store import (
    create_workspace,
    get_workspace,
    list_artifacts,
    list_workspaces,
    read_artifact,
    register_subagent_run,
    save_artifact,
    steer_subagent_run,
    update_subagent_run,
    update_thesis,
)

__all__ = [
    "SKILL_CATALOG",
    "create_workspace",
    "generate_interactive_dashboard",
    "get_workspace",
    "list_artifacts",
    "list_skill_catalog",
    "list_workspaces",
    "read_artifact",
    "register_subagent_run",
    "route_query_to_skills",
    "router",
    "save_artifact",
    "steer_subagent_run",
    "update_subagent_run",
    "update_thesis",
]
