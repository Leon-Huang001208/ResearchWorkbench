"""Verify retired legacy FinGPT/API/services/data_layer packages stay absent after cutover."""

from __future__ import annotations

import ast
import importlib
import importlib.util
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

RETIRED_DIRS = (
    "app/api",
    "data_layer",
    "cron_jobs",
    "workers",
    "benchmarks",
)

RETIRED_SERVICE_FILES = (
    "services/__init__.py",
    "services/fingpt_service.py",
    "services/runtime_registry.py",
    "services/runtime_workflow_service.py",
    "services/market_commentary_workflow.py",
    "services/daily_market_commentary_spec.py",
)

RETIRED_TOP_LEVEL_IMPORTS = frozenset(
    {
        "benchmarks",
        "cognitive_agents",
        "connectors",
        "cron_jobs",
        "data_layer",
        "data_sources",
        "ingestion",
        "knowledge_layer",
        "memory_learning",
        "reasoning",
        "reporting",
        "services",
        "signal_lab",
        "storage",
        "timing_engine",
        "workers",
    }
)


def _iter_imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    imported: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.append(node.module)
    return imported


def test_retired_legacy_packages_and_fingpt_routes_stay_absent() -> None:
    for rel in RETIRED_DIRS:
        assert not (REPO_ROOT / rel).exists(), f"Retired legacy directory still exists: {rel}"

    for rel in RETIRED_SERVICE_FILES:
        assert not (REPO_ROOT / rel).exists(), f"Retired legacy service file still exists: {rel}"

    # Node.js AI News service under services/ai_news/ must remain intact.
    assert (REPO_ROOT / "services/ai_news/server.mjs").is_file()

    for module_name in (
        "app.api",
        "data_layer",
        "cron_jobs",
        "workers",
        "benchmarks",
        "services.fingpt_service",
    ):
        assert importlib.util.find_spec(module_name) is None, f"Unexpected spec for {module_name}"


def test_research_web_fingpt_modules_have_zero_legacy_imports() -> None:
    targets = [
        REPO_ROOT / "app/research_web/fingpt_retirement.py",
        REPO_ROOT / "app/research_web/fingpt_live.py",
        REPO_ROOT / "app/research_web/multiuser/fingpt.py",
        REPO_ROOT / "app/research_web/multiuser/fingpt_config.py",
        *sorted((REPO_ROOT / "app/research_web/fingpt_harness").rglob("*.py")),
    ]
    existing = [path for path in targets if path.is_file()]
    assert len(existing) >= 4

    violations: list[str] = []
    for path in existing:
        rel = path.relative_to(REPO_ROOT).as_posix()
        for mod in _iter_imported_modules(path):
            top = mod.split(".", 1)[0]
            if top in RETIRED_TOP_LEVEL_IMPORTS or mod == "app.api" or mod.startswith("app.api."):
                violations.append(f"{rel} -> {mod}")
    assert violations == [], f"Legacy imports found in FinGPT modules: {violations}"


def test_research_web_fingpt_runs_cleanly_without_legacy_modules() -> None:
    retirement = importlib.import_module("app.research_web.fingpt_retirement")
    identity_mod = importlib.import_module("app.research_web.multiuser.fingpt")
    harness_mod = importlib.import_module("app.research_web.fingpt_harness")

    assert callable(retirement.retire_fingpt_history)
    assert identity_mod.FinGPTIdentity.digest(
        "cutover-check"
    ) == identity_mod.FinGPTIdentity.digest("cutover-check")
    assert harness_mod is not None
    assert "app.api" not in sys.modules
    assert "data_layer" not in sys.modules
