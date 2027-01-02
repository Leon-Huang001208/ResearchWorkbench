"""Same-origin secure reverse proxy and theme bridge for embedded Paperclip (`127.0.0.1:8090`)."""

from __future__ import annotations

from .routes import (
    DEFAULT_PAPERCLIP_UPSTREAM_URL,
    UPSTREAM_URL_ENV,
    resolve_upstream_url,
    router,
)
from .theme_bridge import (
    MOUNT_PREFIX,
    build_bootstrap_snippet,
    rewrite_paperclip_css,
    rewrite_paperclip_html,
)

__all__ = [
    "DEFAULT_PAPERCLIP_UPSTREAM_URL",
    "MOUNT_PREFIX",
    "UPSTREAM_URL_ENV",
    "build_bootstrap_snippet",
    "resolve_upstream_url",
    "rewrite_paperclip_css",
    "rewrite_paperclip_html",
    "router",
]
