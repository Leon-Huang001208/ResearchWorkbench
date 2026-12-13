"""A-share full-history strict PIT attribution, pattern probability & multi-asset research engine."""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_LAKE_ROOT = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake")


def resolve_research_lake_root() -> Path:
    """Resolve the active PIT research lake root honoring env overrides without touching disk."""
    for env_key in ("RWB_PIT_LAKE_ROOT", "RWB_RESEARCH_LAKE_ROOT"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return Path(val)
    return DEFAULT_LAKE_ROOT


LAKE_ROOT = resolve_research_lake_root()
DB_PATH = LAKE_ROOT / "lake" / "research.sqlite3"
KNOWLEDGE_DB_PATH = LAKE_ROOT / "knowledge" / "knowledge.sqlite3"
