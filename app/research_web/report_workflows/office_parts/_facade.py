"""Shared facade module lookup for office_parts."""

from __future__ import annotations

import importlib
import sys
from typing import Any

_FACADE_MODULE_NAME = "app.research_web.report_workflows.office_companion"


def _facade() -> Any:
    """Return the office_companion facade module so monkeypatching always works."""
    mod = sys.modules.get(_FACADE_MODULE_NAME)
    if mod is None:
        mod = importlib.import_module(_FACADE_MODULE_NAME)
    return mod
