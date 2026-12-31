"""Shared facade lookup and lazy logger utilities for service_manager_parts."""

from __future__ import annotations

import sys
import threading
from typing import Any

_FACADE_MODULE_NAME = "app.research_web.service_manager"


def _facade() -> Any:
    """Return the service_manager facade module so monkeypatching always works."""
    return sys.modules[_FACADE_MODULE_NAME]


class _LazyLogger:
    """Defer importing core.observability (structlog/pydantic) until first log call."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._logger: Any = None
        self._lock = threading.Lock()

    def _resolve(self) -> Any:
        logger = self._logger
        if logger is None:
            with self._lock:
                logger = self._logger
                if logger is None:
                    from core.observability import get_logger

                    logger = get_logger(self._name)
                    self._logger = logger
        return logger

    def __getattr__(self, item: str) -> Any:
        return getattr(self._resolve(), item)
