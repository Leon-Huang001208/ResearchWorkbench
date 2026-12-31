"""Unit tests for Phase 7 Batch 4H dependency hygiene & extension governance auditor."""

from __future__ import annotations

from pathlib import Path

from scripts.check_dependency_hygiene import audit_dependency_hygiene

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_repo_dependency_hygiene_audit_surfaces_known_findings() -> None:
    report = audit_dependency_hygiene(REPO_ROOT)
    assert report["schemaVersion"] == 1
    assert report["declaredCounts"]["pyprojectBase"] >= 20
    assert report["declaredCounts"]["webIn"] >= 10
    # Only retired-legacy base dependencies awaiting authorized pyproject.toml cleanup
    # may appear in zeroImportDeclared; no active dependency may regress here.
    retired_pending_dep_cleanup = {"backtrader", "langgraph", "vectorbt"}
    assert set(report["zeroImportDeclared"]).issubset(retired_pending_dep_cleanup)
    assert retired_pending_dep_cleanup.issubset(set(report["zeroImportDeclared"]))
    # Implicit runtime/build dependencies are explicitly classified rather than misreported
    for implicit_dep in ("appscript", "hatchling", "python-multipart", "urllib3"):
        assert implicit_dep in report["implicitRuntimeOrBuildDeps"]
    # Active packages must NOT be false-flagged
    assert "pillow" not in report["zeroImportDeclared"]
    assert "anthropic" not in report["zeroImportDeclared"]
    # Logging overlap eliminated after removing python-json-logger
    assert "logging" not in report["overlappingCategories"]
    # Remaining overlapping categories still surfaced
    assert "http_clients" in report["overlappingCategories"]
    assert "backtesting" in report["overlappingCategories"]


def test_dependency_hygiene_synthetic_repo(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\ndependencies = ["httpx>=0.24", "anthropic>=0.39", "python-json-logger>=2.0", "python-multipart>=0.0.9"]\n',
        encoding="utf-8",
    )
    (tmp_path / "app/research_web").mkdir(parents=True)
    (tmp_path / "app/research_web/client.py").write_text(
        "import importlib\nimport httpx\nimportlib.import_module('anthropic')\n",
        encoding="utf-8",
    )
    report = audit_dependency_hygiene(tmp_path, scan_roots=("app",))
    assert report["zeroImportDeclared"] == ["python-json-logger"]
    assert "python-multipart" in report["implicitRuntimeOrBuildDeps"]
    assert report["usageSummary"]["httpx"]["activeCoreWebEngineFiles"] == 1
    assert report["usageSummary"]["anthropic"]["activeCoreWebEngineFiles"] == 1
