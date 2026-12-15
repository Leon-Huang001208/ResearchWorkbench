"""Unit tests for Phase 7 Batch 4E AI context-recovery bootstrap utility."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.context_bootstrap import (
    build_context_summary,
    find_large_file_hotspots,
    query_topic,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_context_summary_is_compact_and_complete() -> None:
    summary = build_context_summary(REPO_ROOT)
    encoded = json.dumps(summary, ensure_ascii=False)
    assert len(encoded.encode("utf-8")) < 8192
    assert summary["schemaVersion"] == 1
    assert "fastStartCommands" in summary
    assert "subsystems" in summary
    assert {"core", "datahub", "pit", "valuation", "runtime", "ui", "ci"} <= set(
        summary["subsystems"]
    )
    assert "AGENTS.md" in summary["coreDocSizes"]
    assert "docs/CONTEXT_INDEX.md" in summary["coreDocSizes"]
    assert summary["deliveryStage"]["deliveryPlatform"] == "macos-native"

    # Every catalog path/doc/test must actually exist in the repository
    for sub, info in summary["subsystems"].items():
        for rel in (*info["paths"], *info["docs"], *info["tests"]):
            assert (REPO_ROOT / rel).exists(), f"Missing catalog path in {sub}: {rel}"


def test_missing_or_malformed_stage_json_degrades_gracefully(tmp_path: Path) -> None:
    (tmp_path / ".agents").mkdir(parents=True)
    (tmp_path / ".agents/research-web-stage.json").write_text("{not valid json", encoding="utf-8")
    summary = build_context_summary(tmp_path)
    assert summary["deliveryStage"]["deliveryPlatform"] == "unknown"
    assert summary["deliveryStage"]["dockerVerification"] is False


def test_topic_query_matches_expected_subsystems_and_rejects_empty() -> None:
    res = query_topic(REPO_ROOT, "valuation")
    assert "valuation" in res["matchedSubsystems"]

    pit = query_topic(REPO_ROOT, "pit")
    assert "pit" in pit["matchedSubsystems"]

    none_res = query_topic(REPO_ROOT, "nonexistent_xyz_topic")
    assert none_res["matchedSubsystems"] == {}

    with pytest.raises(ValueError, match="empty_topic"):
        query_topic(REPO_ROOT, "   ")


def test_hotspots_finds_large_files_in_descending_order() -> None:
    spots = find_large_file_hotspots(REPO_ROOT, top=5)
    assert len(spots) == 5
    lines = [item["lines"] for item in spots]
    assert lines == sorted(lines, reverse=True)
    assert lines[0] > 1000
