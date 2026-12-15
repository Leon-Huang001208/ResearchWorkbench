"""Unit and contract tests for architectural layer & dependency boundary governance (4A)."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.check_layer_boundaries import check_layer_boundaries

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = REPO_ROOT / "docs/architecture/research-web/layer-boundaries.json"


def test_repo_passes_layer_boundary_contract() -> None:
    report = check_layer_boundaries(REPO_ROOT)
    assert report["filesScanned"] > 100
    assert report["violations"] == [], json.dumps(report["violations"], indent=2)


def test_hard_deny_catches_web_importing_research_engine_and_legacy(tmp_path: Path) -> None:
    (tmp_path / "app/research_web").mkdir(parents=True)
    (tmp_path / "app/research_web/bad_web.py").write_text(
        "import research_engine.quant.factor_engine\n"
        "from services.legacy_foo import bar\n"
        "import importlib\n"
        "importlib.import_module('research_engine.ingest.lake_store')\n",
        encoding="utf-8",
    )
    report = check_layer_boundaries(tmp_path, contract_path=CONTRACT_PATH)
    rule_ids = {v["rule"] for v in report["violations"]}
    assert "web_no_research_engine" in rule_ids
    assert "web_no_retired_legacy_packages" in rule_ids
    assert len(report["violations"]) == 3


def test_hard_deny_catches_core_importing_app_and_valuation_isolation(tmp_path: Path) -> None:
    (tmp_path / "core").mkdir(parents=True)
    (tmp_path / "core/bad_kernel.py").write_text(
        "from app.research_web import service\n",
        encoding="utf-8",
    )
    (tmp_path / "app/research_web").mkdir(parents=True)
    (tmp_path / "app/research_web/valuation.py").write_text(
        "from . import datahub\n",
        encoding="utf-8",
    )
    report = check_layer_boundaries(tmp_path, contract_path=CONTRACT_PATH)
    rule_ids = {v["rule"] for v in report["violations"]}
    assert "core_no_upper_layers" in rule_ids
    assert "valuation_isolation" in rule_ids


def test_ratchet_blocks_new_legacy_or_cross_layer_file(tmp_path: Path) -> None:
    (tmp_path / "core").mkdir(parents=True)
    (tmp_path / "core/new_pure_module.py").write_text(
        "from services import something\n",
        encoding="utf-8",
    )
    (tmp_path / "research_engine/new_mod").mkdir(parents=True)
    (tmp_path / "research_engine/new_mod/worker.py").write_text(
        "from app.research_web.datahub import contracts\n",
        encoding="utf-8",
    )
    report = check_layer_boundaries(tmp_path, contract_path=CONTRACT_PATH)
    rule_ids = {v["rule"] for v in report["violations"]}
    assert "core_legacy_ratchet" in rule_ids
    assert "research_engine_web_ratchet" in rule_ids
