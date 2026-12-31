"""Cohesive submodules extracted from `app.research_web.multiuser.gateway`."""

from __future__ import annotations

from .auth_admin_routes import register_auth_admin_routes, register_entry_routes
from .context import GatewayContext, gateway_facade, resolve_gateway_revision
from .data_bridge_routes import register_data_bridge_routes
from .middleware import register_boundary_middleware, register_exception_handlers
from .proxy_routes import register_proxy_routes
from .static_shell import (
    IMMUTABLE_CHUNK_CACHE_CONTROL,
    is_hashed_shell_chunk,
    register_static_shell_routes,
)
from .team_routes import register_team_routes

__all__ = [
    "IMMUTABLE_CHUNK_CACHE_CONTROL",
    "GatewayContext",
    "gateway_facade",
    "is_hashed_shell_chunk",
    "register_auth_admin_routes",
    "register_boundary_middleware",
    "register_data_bridge_routes",
    "register_entry_routes",
    "register_exception_handlers",
    "register_proxy_routes",
    "register_static_shell_routes",
    "register_team_routes",
    "resolve_gateway_revision",
]
