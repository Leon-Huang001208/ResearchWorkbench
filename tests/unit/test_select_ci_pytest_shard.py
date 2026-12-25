"""Regression tests for weighted Research Web Checks LPT sharding."""

import subprocess
import sys
from pathlib import Path

import pytest

from scripts import select_ci_pytest_shard as sharder

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_four_lanes_cover_the_full_ci_suite_without_overlap() -> None:
    baseline = sharder.load_selectors(REPO_ROOT)
    assert len(baseline) == len(sharder.FULL_CI_SELECTORS) == 361
    assert "tests/research_web/test_delivery_center.py" in baseline
    assert "tests/research_web/test_fingpt_terminal.py" in baseline
    assert "tests/research_web/test_shell_assets.py" in baseline
    assert len(set(baseline)) == len(baseline)
    assert not (set(sharder.FULL_CI_SELECTORS) & set(sharder.EXCLUDED_CI_MODULES))

    disk_tests = {
        f"tests/research_web/{p.name}" for p in (REPO_ROOT / "tests/research_web").glob("test_*.py")
    }
    accounted = set(sharder.FULL_CI_SELECTORS) | set(sharder.EXCLUDED_CI_MODULES)
    assert disk_tests == accounted

    expected = set(baseline) - set(sharder.SPLIT_MODULES)
    for split_mod in sharder.SPLIT_MODULES:
        expected.update(sharder.extract_ast_selectors(split_mod, REPO_ROOT))

    units = sharder.weighted_selectors(REPO_ROOT)
    shards, loads = sharder.assign_shards_lpt(units)
    assert len(shards) == 4 and all(shards)
    flattened = [selector for shard in shards for selector in shard]
    assert len(flattened) == len(expected)
    assert set(flattened) == expected
    assert all(
        any(name.startswith(f"{sharder.API_MODULE}::") for name in shard) for shard in shards
    )
    assert max(loads) - min(loads) < 30
    assert sharder.assign_shards_lpt(list(reversed(units))) == (shards, loads)


def test_ast_extracts_functions_async_methods_and_parameter_roots(tmp_path: Path) -> None:
    module = "test_example.py"
    (tmp_path / module).write_text(
        """
from unittest import TestCase
import pytest

@pytest.mark.parametrize('value', [1, 2])
async def test_parameterized(value): pass

def helper():
    def test_nested(): pass

class LegacyCase(TestCase):
    def test_unittest(self): pass

class TestExample:
    async def test_async_method(self): pass

class Helper:
    def test_not_collected(self): pass
""",
        encoding="utf-8",
    )
    assert sharder.extract_ast_selectors(module, tmp_path) == [
        f"{module}::test_parameterized",
        f"{module}::LegacyCase::test_unittest",
        f"{module}::TestExample::test_async_method",
    ]
    (tmp_path / module).write_text("def helper(): pass", encoding="utf-8")
    with pytest.raises(ValueError, match="missing or duplicate"):
        sharder.extract_ast_selectors(module, tmp_path)


def test_cli_emits_only_selectors_and_rejects_unknown_lanes() -> None:
    command = [sys.executable, "scripts/select_ci_pytest_shard.py", "--lane"]
    result = subprocess.run(
        [*command, "tertiary"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    expected, _ = sharder.assign_shards_lpt(sharder.weighted_selectors(REPO_ROOT))
    assert result.stdout.splitlines() == expected[2]
    invalid = subprocess.run(
        [*command, "unknown"], cwd=REPO_ROOT, capture_output=True, text=True, check=False
    )
    assert invalid.returncode == 2
    assert invalid.stdout == ""
