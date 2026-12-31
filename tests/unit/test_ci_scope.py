"""Regression tests for Research Web Checks tiered PR routing."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import ci_scope, select_ci_pytest_shard

BASE = "a" * 40
HEAD = "b" * 40
LEAF = "app/research_web/asset_minute_k.py"
LEAF_TEST = "tests/research_web/test_asset_minute_k.py"
CSS = "app/research_web/ui/asset-chart.css"
UI_JS = "app/research_web/ui/app.mjs"
DOC = "docs/research-web-ui.md"


def test_supporting_docs_route_to_docs_only() -> None:
    decision = ci_scope.classify_scope(
        [
            DOC,
            "docs/desktop_packaging.md",
            ".ai/reports/2026-12-01-ci-gate-overhaul.md",
            "README.md",
        ],
        "pull_request",
    )
    assert decision.mode == "docs_only"
    assert decision.lanes == ()
    assert decision.targeted_tests == []
    assert decision.run_js is False


def test_pure_ui_and_js_changes_route_to_js_only() -> None:
    decision = ci_scope.classify_scope(
        [UI_JS, "tests/javascript/research_web_ui.test.mjs", DOC],
        "pull_request",
    )
    assert decision.mode == "js_only"
    assert decision.lanes == ("primary",)
    assert decision.targeted_tests == []
    assert decision.run_js is True
    assert decision.run_editorial is True
    assert decision.fetch_fixtures is False


def test_css_changes_route_to_scoped_static_delivery() -> None:
    for paths in ([CSS], [UI_JS, CSS, "tests/javascript/research_web_ui.test.mjs", DOC]):
        decision = ci_scope.classify_scope(paths, "pull_request")
        assert decision.mode == "scoped"
        assert decision.lanes == ("primary",)
        assert decision.targeted_tests == ["tests/research_web/test_static_delivery.py"]
        assert decision.run_js is True
        assert decision.fetch_fixtures is False


def test_automation_readiness_covers_warehouse_and_market_cancellation() -> None:
    for name in ("__init__", "operation"):
        store = ci_scope.classify_scope(
            [f"app/research_web/market_store/{name}.py"], "pull_request"
        )
        assert store.mode == "full"
        assert store.lanes == ci_scope.FULL_LANES
    assert (
        "tests/research_web/test_automation_schedule.py"
        in select_ci_pytest_shard.load_selectors(Path("."))
    )
    models = ci_scope.classify_scope(["app/research_web/market_store/models.py"], "pull_request")
    assert models.mode == "scoped"
    for name in ("__init__", "readiness"):
        automation = ci_scope.classify_scope(
            [f"app/research_web/automation/{name}.py"], "pull_request"
        )
        assert automation.mode == "scoped"
        assert "tests/research_web/test_datahub_warehouse.py" in automation.targeted_tests


def test_domain_and_leaf_changes_route_to_scoped() -> None:
    decision = ci_scope.classify_scope([LEAF, LEAF_TEST, DOC], "pull_request")
    assert decision.mode == "scoped"
    assert decision.lanes == ("primary",)
    assert decision.targeted_tests == [
        "tests/research_web/test_asset_loading.py",
        LEAF_TEST,
    ]
    assert decision.run_js is True
    assert decision.fetch_fixtures is False

    retention = ci_scope.classify_scope(["scripts/test_artifact_retention.py", DOC], "pull_request")
    assert retention.mode == "scoped"
    assert retention.targeted_tests == [
        "tests/research_web/test_iteration_resources.py",
        "tests/research_web/test_test_artifact_retention.py",
    ]
    assert retention.run_js is False

    mcp = ci_scope.classify_scope(["app/research_web/mcp_facade/tools.py"], "pull_request")
    assert mcp.mode == "scoped"
    assert "tests/research_web/test_mcp_facade_tools.py" in mcp.targeted_tests
    assert len(mcp.targeted_tests) <= ci_scope.MAX_SCOPED_MODULES


def test_wave2_and_wave3_split_modules_route_accurately() -> None:
    # Wave 3 scoped split packages & facades
    insights = ci_scope.classify_scope(
        ["app/research_web/insights_parts/constants.py"], "pull_request"
    )
    assert insights.mode == "scoped"
    assert "tests/research_web/test_research_insights.py" in insights.targeted_tests
    assert "tests/research_web/test_research_insights_phase2.py" in insights.targeted_tests

    strategy = ci_scope.classify_scope(
        ["app/research_web/strategy_parts/common.py"], "pull_request"
    )
    assert strategy.mode == "scoped"
    assert "tests/research_web/test_strategy_workspace_v2.py" in strategy.targeted_tests
    assert "tests/research_web/test_strategy_validation_api.py" in strategy.targeted_tests

    exports = ci_scope.classify_scope(
        ["app/research_web/fingpt_harness/export_parts/models.py"], "pull_request"
    )
    assert exports.mode == "scoped"
    assert "tests/research_web/test_fingpt_m3_exports.py" in exports.targeted_tests

    news = ci_scope.classify_scope(
        ["app/research_web/discovery/news_parts/constants.py"], "pull_request"
    )
    assert news.mode == "scoped"
    assert news.run_editorial is True
    assert "tests/research_web/test_news_center.py" in news.targeted_tests

    # Wave 3 high-risk splits stay full-force alongside their facades
    for full_path in (
        "app/research_web/multiuser/gateway_parts/static_shell.py",
        "app/research_web/service_manager_parts/models.py",
        "research_workbench_entrypoint/resident/_upgrade_review.py",
        "app/research_web/datahub/contract_domains/__init__.py",
        "app/research_web/datahub/ifind_client/http_client.py",
    ):
        decision = ci_scope.classify_scope([full_path], "pull_request")
        assert decision.mode == "full", full_path
        assert decision.lanes == ci_scope.FULL_LANES

    # Wave 2 scoped splits
    for wave2_path, expected_test in (
        (
            "app/research_web/fingpt_harness/compare_targets.py",
            "tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py",
        ),
        (
            "app/research_web/fingpt_harness/compare_metrics.py",
            "tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py",
        ),
        (
            "research_engine/ops/briefs/__init__.py",
            "tests/research_web/test_v2_track_d_skills_mcp_and_ops.py",
        ),
        (
            "research_engine/ops/diagnosis/__init__.py",
            "tests/research_web/test_v2_track_d_skills_mcp_and_ops.py",
        ),
    ):
        decision = ci_scope.classify_scope([wave2_path], "pull_request")
        assert decision.mode == "scoped", wave2_path
        assert expected_test in decision.targeted_tests


def test_wave4_split_modules_route_accurately(monkeypatch: pytest.MonkeyPatch) -> None:
    # Wave 4 docs index stays docs_only
    scripts_readme = ci_scope.classify_scope(["scripts/README.md"], "pull_request")
    assert scripts_readme.mode == "docs_only"

    # Wave 4 high-risk split packages stay full-force alongside their facades
    for full_path in (
        "app/research_web/capabilities/catalog_parts/__init__.py",
        "app/research_web/datahub/wind_client/client.py",
        "app/research_web/datahub/zhiqiu_client/client.py",
        "research_workbench_entrypoint/resident/_deploy_env.py",
    ):
        decision = ci_scope.classify_scope([full_path], "pull_request")
        assert decision.mode == "full", full_path
        assert decision.lanes == ci_scope.FULL_LANES

    # Wave 4 scoped split packages present on disk
    for scoped_path, expected_test in (
        (
            "app/research_web/automation/service_parts/__init__.py",
            "tests/research_web/test_automation_routes.py",
        ),
        (
            "app/research_web/logic/storage_parts/__init__.py",
            "tests/research_web/test_logic_os_backend.py",
        ),
        (
            "research_engine/ingest/multi_asset_parts/__init__.py",
            "tests/research_web/test_rsi_phase2_multi_asset.py",
        ),
        (
            "app/research_web/local_store/lake_reader/cache.py",
            "tests/research_web/test_local_store_integration.py",
        ),
        (
            "app/research_web/local_store/ingest_parts/common.py",
            "tests/research_web/test_local_store_integration.py",
        ),
    ):
        decision = ci_scope.classify_scope([scoped_path], "pull_request")
        assert decision.mode == "scoped", scoped_path
        assert expected_test in decision.targeted_tests
        assert len(decision.targeted_tests) <= ci_scope.MAX_SCOPED_MODULES

    # Sibling Wave 4 modules (created on parallel tracks D & E) route via EXACT_SCOPED_MODULES
    virtual_paths = {
        "app/research_web/runtime_telemetry.py",
        "app/research_web/multiuser/collaboration_policy.py",
    }
    orig_is_file = Path.is_file

    def _fake_is_file(self: Path) -> bool:
        if self.as_posix().lstrip("./") in virtual_paths:
            return True
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", _fake_is_file)
    telemetry = ci_scope.classify_scope(["app/research_web/runtime_telemetry.py"], "pull_request")
    assert telemetry.mode == "scoped"
    assert "tests/research_web/test_static_delivery.py" in telemetry.targeted_tests
    assert "tests/research_web/test_observability_type_contract.py" in telemetry.targeted_tests

    collab = ci_scope.classify_scope(
        ["app/research_web/multiuser/collaboration_policy.py"], "pull_request"
    )
    assert collab.mode == "scoped"
    assert "tests/research_web/test_multiuser_security.py" in collab.targeted_tests
    assert "tests/research_web/test_team_watchlists_and_groups.py" in collab.targeted_tests


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["app/research_web/unknown_future_module.py"],
        ["app/research_web/ui/unexpected.py"],
        ["app/research_web/datahub/planning.py"],
        ["app/research_web/datahub/providers_akshare.py"],
        ["app/research_web/service.py"],
        ["app/research_web/capabilities/catalog.py"],
        ["tests/research_web/conftest.py"],
        ["tests/research_web/test_not_in_inventory.py"],
        ["tests/javascript/unregistered_orphan.test.mjs"],
        [".github/workflows/research-web-checks.yml"],
        ["requirements/web.lock"],
        ["AGENTS.md"],
        ["scripts/ci_scope.py"],
        ["scripts/setup_web.py"],
        ["tests/javascript/actions_quota_governance.test.mjs"],
        ["not-a-doc.md"],
    ],
)
def test_high_risk_unknown_and_empty_changes_use_full_suite(paths: list[str]) -> None:
    decision = ci_scope.classify_scope(paths, "pull_request")
    assert decision.mode == "full"
    assert decision.lanes == ci_scope.FULL_LANES
    assert decision.run_js is True
    assert decision.run_editorial is True
    assert decision.fetch_fixtures is True


@pytest.mark.parametrize("event", ["push", "workflow_dispatch", "schedule", ""])
def test_only_pull_requests_can_narrow_scope(event: str) -> None:
    for paths in ([LEAF], [DOC], [UI_JS], ["setup-web.sh"]):
        decision = ci_scope.classify_scope(paths, event)
        assert decision.mode == "full"
        assert decision.lanes == ci_scope.FULL_LANES


@pytest.mark.parametrize(
    "payload,expected",
    [
        (b"M\0has spaces\0A\0new\0", ["has spaces", "new"]),
        (b"D\0old\0A\0new\0", []),
        (b"M\0truncated", []),
        (b"M\0\xff\0", []),
        (b"", []),
    ],
)
def test_changed_paths_include_exact_paths_or_promote_to_full(
    monkeypatch, payload, expected
) -> None:
    def fake_run(argv, **_kwargs):
        if "fetch" in argv:
            return SimpleNamespace(returncode=0)
        assert argv[1:5] == ["diff", "--name-status", "--no-renames", "-z"]
        return SimpleNamespace(returncode=0, stdout=payload)

    monkeypatch.setattr(ci_scope.subprocess, "run", fake_run)
    assert ci_scope.changed_pr_files(BASE, HEAD) == expected


def test_local_scope_preserves_history_and_fails_closed(monkeypatch) -> None:
    monkeypatch.setenv("RWB_SCOPE_LOCAL", "1")

    def local_diff(argv, **_kwargs):
        assert argv == ["git", "diff", "--name-status", "--no-renames", "-z", BASE, HEAD]
        return SimpleNamespace(returncode=0, stdout=b"M\0docs/README.md\0")

    monkeypatch.setattr(ci_scope.subprocess, "run", local_diff)
    assert ci_scope.changed_pr_files(BASE, HEAD) == ["docs/README.md"]
    monkeypatch.setattr(ci_scope.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=1))
    assert ci_scope.changed_pr_files(BASE, HEAD) == []


def test_invalid_or_failed_git_diff_keeps_the_full_scope(monkeypatch) -> None:
    def fake_run(*_args, **_kwargs):
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(ci_scope.subprocess, "run", fake_run)
    for base, head in ((BASE, HEAD), ("0" * 40, HEAD), (BASE, "")):
        assert ci_scope.changed_pr_files(base, head) == []


def test_all_javascript_tests_on_disk_are_executed_in_ci_workflows() -> None:
    root = Path(".")
    constraints_yml = (root / ".github/workflows/project-constraints.yml").read_text(
        encoding="utf-8"
    )
    checks_yml = (root / ".github/workflows/research-web-checks.yml").read_text(encoding="utf-8")
    js_tests = sorted(p.as_posix() for p in (root / "tests/javascript").glob("*.test.mjs"))
    assert js_tests

    orphaned: list[str] = []
    unclassified: list[str] = []
    for path in js_tests:
        name = Path(path).name
        in_constraints = name in constraints_yml
        in_checks = path in checks_yml or (
            name.startswith("research_web") and name != "research_web_architecture.test.mjs"
        )
        if not (in_constraints or in_checks):
            orphaned.append(path)
        if path in ci_scope.GOVERNANCE_JS_TESTS:
            assert ci_scope.classify_scope([path], "pull_request", root=root).mode == "full"
        elif ci_scope.is_js_only_file(path):
            assert in_constraints or in_checks, path
            assert ci_scope.classify_scope([path], "pull_request", root=root).mode == "js_only"
        else:
            unclassified.append(path)

    assert orphaned == []
    assert unclassified == []
    assert not ci_scope.is_js_only_file("tests/javascript/unregistered_orphan.test.mjs")


def test_scoped_mappings_cover_all_direct_ast_test_importers() -> None:
    root = Path(".")
    full_modules = select_ci_pytest_shard.load_selectors(root)

    def path_to_module(path_str: str) -> str:
        module = path_str.removesuffix(".py")
        if module.endswith("/__init__"):
            module = module.removesuffix("/__init__")
        return module.replace("/", ".")

    test_imports: dict[str, set[str]] = {}
    for test_path in full_modules:
        tree = ast.parse((root / test_path).read_text(encoding="utf-8"), filename=test_path)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported.add(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
                for alias in node.names:
                    if alias.name != "*":
                        imported.add(f"{node.module}.{alias.name}")
        test_imports[test_path] = imported

    def direct_importers(src_path: str) -> list[str]:
        mod_name = path_to_module(src_path)
        prefix = mod_name + "."
        return sorted(
            test_path
            for test_path, imported in test_imports.items()
            if mod_name in imported or any(item.startswith(prefix) for item in imported)
        )

    for src_path, mapped in ci_scope.EXACT_SCOPED_MODULES.items():
        assert len(set(mapped)) <= ci_scope.MAX_SCOPED_MODULES, src_path
        if src_path.endswith(".py"):
            missing = [test for test in direct_importers(src_path) if test not in mapped]
            assert missing == [], f"{src_path} omitted direct importers: {missing}"

    all_py = sorted(
        p.as_posix()
        for p in root.rglob("*.py")
        if ".venv" not in p.parts and "node_modules" not in p.parts
    )
    for prefix, _patterns in ci_scope.DOMAIN_PREFIX_PATTERNS:
        matched = set(ci_scope._match_domain_prefix(prefix + "probe.py", full_modules))
        assert len(matched) <= ci_scope.MAX_SCOPED_MODULES, prefix
        matching_srcs = [
            path
            for path in all_py
            if path.startswith(prefix)
            and path not in ci_scope.FULL_FORCE_PATHS
            and not path.startswith(ci_scope.FULL_FORCE_PREFIXES)
            and path not in ci_scope.EXACT_SCOPED_MODULES
        ]
        for src_path in matching_srcs:
            missing = [test for test in direct_importers(src_path) if test not in matched]
            assert missing == [], f"{prefix} ({src_path}) omitted direct importers: {missing}"


@pytest.mark.parametrize(
    ("src_path", "expected_test"),
    [
        ("app/research_web/pit_cockpit_queries.py", "tests/research_web/test_v3_pit_cockpit_ui.py"),
        (
            "app/research_web/pit_cockpit_backtest.py",
            "tests/research_web/test_strategy_workspace_v2.py",
        ),
        ("app/research_web/service_lifecycle.py", "tests/research_web/test_api.py"),
        (
            "app/research_web/service_capabilities.py",
            "tests/research_web/test_capabilities_admission.py",
        ),
    ],
)
def test_split_cockpit_and_service_modules_route_to_scoped(
    src_path: str, expected_test: str
) -> None:
    decision = ci_scope.classify_scope([src_path], "pull_request")
    assert decision.mode == "scoped"
    assert decision.lanes == ("primary",)
    assert expected_test in decision.targeted_tests
    assert len(decision.targeted_tests) <= ci_scope.MAX_SCOPED_MODULES
    assert decision.run_js is True


def test_wave5_split_packages_and_scripts_route_accurately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Wave 5 high-risk seed_parts split stays full-force alongside capabilities/seeds.py
    seed_part = ci_scope.classify_scope(
        ["app/research_web/capabilities/seed_parts/__init__.py"], "pull_request"
    )
    assert seed_part.mode == "full"
    assert seed_part.lanes == ci_scope.FULL_LANES

    # Wave 5 scoped split packages & new scripts (virtual_paths covers sibling tracks too)
    virtual_cases: list[tuple[str, str]] = [
        (
            "app/research_web/report_workflows/route_parts/__init__.py",
            "tests/research_web/test_report_workflows.py",
        ),
        (
            "app/research_web/report_workflows/office_parts/__init__.py",
            "tests/research_web/test_report_phase2_office_addin.py",
        ),
        (
            "app/research_web/local_integrations/verifier_parts/__init__.py",
            "tests/research_web/test_integration_coordinator.py",
        ),
        (
            "app/research_web/calendar_parts/__init__.py",
            "tests/research_web/test_market_financial_calendar.py",
        ),
        (
            "app/research_web/pit_cockpit_parts/__init__.py",
            "tests/research_web/test_v3_pit_cockpit_ui.py",
        ),
        (
            "research_engine/ingest/lake_store_parts/__init__.py",
            "tests/research_web/test_v2_lake_dq_and_readthrough.py",
        ),
        (
            "app/research_web/local_store/storage_parts/__init__.py",
            "tests/research_web/test_local_store_integration.py",
        ),
        (
            "app/research_web/fingpt_harness/event_parts/__init__.py",
            "tests/research_web/test_fingpt_harness_m1.py",
        ),
        (
            "scripts/sync_all_contracts.py",
            "tests/research_web/test_documentation_center.py",
        ),
        (
            "scripts/lake_hot_backup.py",
            "tests/research_web/test_v2_lake_dq_and_readthrough.py",
        ),
    ]
    virtual_set = {path for path, _ in virtual_cases}
    orig_is_file = Path.is_file

    def _fake_is_file(self: Path) -> bool:
        if self.as_posix().lstrip("./") in virtual_set:
            return True
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", _fake_is_file)
    for src_path, expected_test in virtual_cases:
        decision = ci_scope.classify_scope([src_path], "pull_request")
        assert decision.mode == "scoped", src_path
        assert expected_test in decision.targeted_tests, (src_path, expected_test)
        assert len(decision.targeted_tests) <= ci_scope.MAX_SCOPED_MODULES, src_path

    sync_decision = ci_scope.classify_scope(["scripts/sync_all_contracts.py"], "pull_request")
    assert "tests/unit/test_ci_scope.py" in sync_decision.unit_tests


def test_sync_all_contracts_cli_check_and_sync_behaviors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import json

    from scripts import sync_all_contracts

    for rel in (
        "scripts/documentation_center.py",
        "scripts/build_research_web_api_atlas.mjs",
        "scripts/generate_py_file_index.py",
        "scripts/check_layer_boundaries.py",
    ):
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("# stub\n", encoding="utf-8")

    recorded: list[list[str]] = []

    def fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        recorded.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

    monkeypatch.setattr(sync_all_contracts.subprocess, "run", fake_run)

    # --check runs only the 4 read-only verify steps
    buf = io.StringIO()
    monkeypatch.setattr(sync_all_contracts.sys, "stdout", buf)
    rc = sync_all_contracts.main(["--check", "--project", str(tmp_path), "--json"])
    assert rc == 0
    payload = json.loads(buf.getvalue())
    assert payload["ok"] is True
    assert payload["mode"] == "check"
    assert [s["phase"] for s in payload["steps"]] == ["verify", "verify", "verify", "verify"]
    assert len(recorded) == 4

    # --sync runs 3 sync steps + 4 verify steps
    recorded.clear()
    buf_sync = io.StringIO()
    monkeypatch.setattr(sync_all_contracts.sys, "stdout", buf_sync)
    rc_sync = sync_all_contracts.main(["--sync", "--project", str(tmp_path), "--json"])
    assert rc_sync == 0
    sync_payload = json.loads(buf_sync.getvalue())
    assert sync_payload["ok"] is True
    assert sync_payload["mode"] == "sync"
    assert [s["phase"] for s in sync_payload["steps"]] == [
        "sync",
        "sync",
        "sync",
        "verify",
        "verify",
        "verify",
        "verify",
    ]
    assert len(recorded) == 7

    # Any drift / non-zero exit causes non-zero exit code
    def fake_drift(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        if any("generate_py_file_index.py" in part for part in cmd):
            return SimpleNamespace(returncode=1, stdout="", stderr="Python file index is stale")
        return SimpleNamespace(returncode=0, stdout="ok\n", stderr="")

    monkeypatch.setattr(sync_all_contracts.subprocess, "run", fake_drift)
    buf_fail = io.StringIO()
    monkeypatch.setattr(sync_all_contracts.sys, "stdout", buf_fail)
    rc_fail = sync_all_contracts.main(["--check", "--project", str(tmp_path), "--json"])
    assert rc_fail == 1
    fail_payload = json.loads(buf_fail.getvalue())
    assert fail_payload["ok"] is False
    failed_names = [s["name"] for s in fail_payload["steps"] if not s["ok"]]
    assert failed_names == ["py_file_index"]
