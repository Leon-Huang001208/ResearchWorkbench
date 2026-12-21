"""Logic OS: active-adjudication research brain for Research Workbench."""

from __future__ import annotations

from .routes import router
from .service import LogicService

__all__ = ["LogicService", "router"]
