"""Virtual Research Institute Studio backend (`rsi_institute`).

Provides tenant-isolated SQLite persistence (`rsi_institute.sqlite3`), the
15-agent 3-tier Sell-Side × Buy-Side Red-Team org chart, real grounding against
`rsi_evolution_lab` (Pilot A/B), `rsi_kline_annotator` (F5 deterministic PIT),
`rsi_agent_hud`, `rsi_autopilot`, and WorkDisk bronze parquet availability,
with strict `live_execution_enabled = 0`, fail-closed 403 authentication, and
`X-Research-User-Action: ?1` CSRF protection on all mutating endpoints.
"""

from .routes import router
from .service import (
    DB_FILENAME,
    LIVE_EXECUTION_ENABLED,
    PRESET_AGENTS,
    WORKDISK_BRONZE_DIR,
    WORKSPACE_NAME,
    clear_pilot_cache,
    create_agent,
    create_task,
    get_agent_messages,
    get_workspace,
    load_evolution_lab_runners,
    load_f5_kline_analyzer,
    post_agent_message,
    resolve_decision,
    save_skill,
    toggle_routine,
    update_agent,
    update_task,
)

__all__ = [
    "DB_FILENAME",
    "LIVE_EXECUTION_ENABLED",
    "PRESET_AGENTS",
    "WORKDISK_BRONZE_DIR",
    "WORKSPACE_NAME",
    "clear_pilot_cache",
    "create_agent",
    "create_task",
    "get_agent_messages",
    "get_workspace",
    "load_evolution_lab_runners",
    "load_f5_kline_analyzer",
    "post_agent_message",
    "resolve_decision",
    "router",
    "save_skill",
    "toggle_routine",
    "update_agent",
    "update_task",
]
