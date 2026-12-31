"""Shared facade module lookup for lake_store_parts."""

from __future__ import annotations

import importlib
import sys
from typing import Any

_FACADE_MODULE_NAME = "research_engine.ingest.lake_store"


def _facade() -> Any:
    """Return the lake_store facade module so monkeypatching always works."""
    mod = sys.modules.get(_FACADE_MODULE_NAME)
    if mod is None:
        mod = importlib.import_module(_FACADE_MODULE_NAME)
    return mod
