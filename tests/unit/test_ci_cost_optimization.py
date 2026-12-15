"""Unit tests for Phase 7 Batch 4G CI scope & pytest weight optimization."""

from __future__ import annotations

from pathlib import Path

from scripts.ci_scope import classify_scope
from scripts.update_ci_pytest_weights import (
    audit_weights,
    merge_weights,
    parse_junit_durations,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_ui_frontend_src_routes_to_scoped_instead_of_full() -> None:
    decision = classify_scope(
        ["app/research_web/ui_frontend/src/StockValuation.tsx"],
        "pull_request",
        root=REPO_ROOT,
    )
    assert decision.mode == "scoped"
    assert decision.lanes == ("primary",)
    assert decision.run_js is True
    assert "tests/research_web/test_shell_assets.py" in decision.targeted_tests
    assert "tests/research_web/test_static_delivery.py" in decision.targeted_tests


def test_ui_frontend_package_json_still_forces_full() -> None:
    decision = classify_scope(
        ["app/research_web/ui_frontend/package.json"],
        "pull_request",
        root=REPO_ROOT,
    )
    assert decision.mode == "full"
    assert len(decision.lanes) == 4


def test_qa_frontend_src_routes_to_scoped() -> None:
    decision = classify_scope(
        ["app/research_web/qa_frontend/entry.tsx"],
        "pull_request",
        root=REPO_ROOT,
    )
    assert decision.mode == "scoped"
    assert decision.run_js is True
    assert "tests/research_web/test_alphadesk_qa.py" in decision.targeted_tests
    assert "tests/research_web/test_static_delivery.py" in decision.targeted_tests


def test_weight_audit_and_junit_aggregation(tmp_path: Path) -> None:
    audit = audit_weights(REPO_ROOT)
    assert audit["totalSelectors"] >= 300
    assert audit["weightedSelectors"] > 0

    xml_file = tmp_path / "junit.xml"
    xml_file.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<testsuite>"
        '<testcase classname="tests.research_web.test_shell_assets" name="t1" time="1.25" />'
        '<testcase classname="tests.research_web.test_shell_assets" name="t2" time="2.75" />'
        '<testcase rwb_nodeid="tests/research_web/test_static_delivery.py::test_x" time="0.2" />'
        "</testsuite>",
        encoding="utf-8",
    )
    known = {
        "tests/research_web/test_shell_assets.py",
        "tests/research_web/test_static_delivery.py",
    }
    measured = parse_junit_durations([xml_file], known)
    assert measured["tests/research_web/test_shell_assets.py"] == 4.0
    assert measured["tests/research_web/test_static_delivery.py"] == 0.2

    merged = merge_weights({"tests/research_web/test_api.py": 100.0}, measured, min_seconds=0.5)
    assert merged["tests/research_web/test_shell_assets.py"] == 4.0
    assert merged["tests/research_web/test_static_delivery.py"] == 0.5
    assert merged["tests/research_web/test_api.py"] == 100.0
