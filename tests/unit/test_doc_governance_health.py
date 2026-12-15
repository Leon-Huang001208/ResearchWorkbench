"""Unit tests for Phase 7 Batch 4F documentation governance & automated health checks."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.check_doc_health import _classify_path, audit_doc_health

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_documentation_governance_classifies_plans_manuals_and_encyclopedia() -> None:
    gov = json.loads((REPO_ROOT / "docs/documentation-governance.json").read_text(encoding="utf-8"))
    rules = gov["rules"]
    assert _classify_path("docs/plans/2026-12-13-example.md", rules) == "historical"
    assert _classify_path("docs/superpowers/plans/2026-09-22-example.md", rules) == "historical"
    assert _classify_path("docs/research_manuals/industry_cycles/sw1.md", rules) == "generated"
    assert _classify_path("docs/finance-encyclopedia/README.md", rules) == "package-internal"
    assert _classify_path("docs/super-agent/README.md", rules) == "package-internal"
    assert _classify_path("docs/ARCHITECTURE.md", rules) == "current"


def test_repo_passes_doc_health_size_ratchet() -> None:
    report = audit_doc_health(REPO_ROOT)
    assert report["violations"] == []
    assert report["docsClassification"].get("historical", 0) >= 50
    assert report["docsClassification"].get("generated", 0) >= 30
    assert report["docsClassification"].get("current", 0) < 160


def test_doc_health_ratchet_fails_closed_on_oversized_core_doc(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "docs/ARCHITECTURE.md").write_text("x" * 200, encoding="utf-8")
    report = audit_doc_health(tmp_path, ceilings={"docs/ARCHITECTURE.md": 100})
    assert len(report["violations"]) == 1
    assert report["violations"][0]["code"] == "core_doc_ceiling_exceeded"
