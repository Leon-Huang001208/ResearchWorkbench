"""Owned Native Hot process lifecycle. Credentials stay in backend and private stdin."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from .hot import HotError
from .hot_manager_parts import (
    HotControlsMixin,
    HotLifecycleMixin,
    HotProjectionsMixin,
    HotResearchOpsMixin,
    rpc,
)

log = logging.getLogger(__name__)

__all__ = [
    "HotError",
    "HotManager",
    "rpc",
]


class HotManager(
    HotLifecycleMixin,
    HotControlsMixin,
    HotResearchOpsMixin,
    HotProjectionsMixin,
):
    """One project-owned process. Never stops a database or deletes a volume."""

    def __init__(self, project: Path, home: Path, credentials):
        self.project = project
        self.home = home
        self.credentials = credentials
        self.directory = home / "hot"
        self.state_path = self.directory / "process.json"
        self.service = (
            "ResearchWorkbench.Hot." + hashlib.sha256(str(home).encode()).hexdigest()[:24]
        )

    def _rpc(self, *args, **kwargs) -> dict | list:
        return rpc(*args, **kwargs)
