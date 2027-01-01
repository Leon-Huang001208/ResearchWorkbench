"""Virtual Research Institute Org, Edge Agent HUD & War Room backend (`rsi_agent_hud`).

Provides tenant-isolated SQLite runtime persistence (`rsi_agent_hud.sqlite3`),
real state integration with `rsi_evolution_lab` (optional dynamic import with
graceful degradation) and `rsi_autopilot` (real budget ledger, kill-switch &
mandates), strict `live_execution_enabled = 0` governance, and FastAPI routes
under `/api/research/agent-hud`.
"""

from .routes import router
from .service import (
    DB_FILENAME,
    HUD_DIVISION_SPECS,
    LIVE_EXECUTION_ENABLED,
    SUPPORTED_PRESET_IDS,
    dispatch_mission,
    get_snapshot,
    load_evolution_lab_runners,
    set_emergency_stop,
)

__all__ = [
    "DB_FILENAME",
    "HUD_DIVISION_SPECS",
    "LIVE_EXECUTION_ENABLED",
    "SUPPORTED_PRESET_IDS",
    "dispatch_mission",
    "get_snapshot",
    "load_evolution_lab_runners",
    "router",
    "set_emergency_stop",
]
