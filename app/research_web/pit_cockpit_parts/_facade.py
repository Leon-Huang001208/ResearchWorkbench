"""Shared facade module lookup for pit_cockpit_parts."""

from __future__ import annotations

import importlib
import sys
from typing import Any

_FACADE_MODULE_NAME = "app.research_web.pit_cockpit_queries"


def _facade() -> Any:
    """Return the pit_cockpit_queries facade module so monkeypatching always works."""
    mod = sys.modules.get(_FACADE_MODULE_NAME)
    if mod is None:
        mod = importlib.import_module(_FACADE_MODULE_NAME)
    return mod
