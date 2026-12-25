"""Phase P3 platform depth package (R23.5, R25.5, R26.5, R32).

Strict lazy initialization: instantiating ``PlatformV3Service`` performs zero
filesystem I/O and creates no SQLite databases until an actual write occurs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any


class PlatformV3Error(Exception):
    """Structured domain error for P3 platform operations."""

    def __init__(
        self,
        message: str,
        code: str = "platform_v3_error",
        status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}


class PlatformV3Service:
    """Lazy facade unifying R23.5, R25.5, R26.5, and R32 controllers."""

    def __init__(self, root: Path) -> None:
        # Zero filesystem I/O in __init__.
        self.root = Path(root)
        self._knowledge: Any | None = None
        self._capabilities: Any | None = None
        self._scheduler: Any | None = None
        self._cutover: Any | None = None

    @property
    def knowledge(self):
        if self._knowledge is None:
            from .knowledge_depth import KnowledgeDepthService

            self._knowledge = KnowledgeDepthService(self.root)
        return self._knowledge

    @property
    def capabilities(self):
        if self._capabilities is None:
            from .capabilities_depth import CapabilitiesDepthService

            self._capabilities = CapabilitiesDepthService(self.root)
        return self._capabilities

    @property
    def scheduler(self):
        if self._scheduler is None:
            from .scheduler_router import SchedulerCapabilityRouter

            self._scheduler = SchedulerCapabilityRouter(self.root)
        return self._scheduler

    @property
    def cutover(self):
        if self._cutover is None:
            from .cutover_shadow import CutoverControlService

            self._cutover = CutoverControlService(self.root)
        return self._cutover


__all__ = ["PlatformV3Error", "PlatformV3Service"]
