"""Wave 6 Track I tests: RFC 8594 deprecation/sunset, static guards, dep drift, and smoke CLI."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.deprecation_sunset import (
    DeprecatedEndpointSpec,
    DeprecationSunsetMiddleware,
    DeprecationSunsetRegistry,
    build_default_registry,
    format_deprecation_header,
    format_successor_link,
    format_sunset_http_date,
)

dep_audit: Any = importlib.import_module("scripts.check_dep_security_and_drift")
sunset_guard: Any = importlib.import_module("scripts.check_legacy_sunset_guard")

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. RFC 8594 / RFC 9745 Deprecation & Sunset Registry + ASGI Middleware
# ---------------------------------------------------------------------------


def test_rfc8594_header_formatting_and_validation() -> None:
    dep_dt = datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)
    sunset_dt = datetime(2027, 6, 30, 0, 0, 0, tzinfo=UTC)

    assert format_deprecation_header(dep_dt) == f"@{int(dep_dt.timestamp())}"
    assert format_deprecation_header(None) == "true"
    assert format_sunset_http_date(sunset_dt) == "Wed, 30 Jun 2027 00:00:00 GMT"
    assert (
        format_successor_link("/api/research/v2/items")
        == '</api/research/v2/items>; rel="successor-version"'
    )

    spec = DeprecatedEndpointSpec(
        endpoint_id="legacy-items",
        method="get",
        path_pattern="/api/research/legacy/items/{item_id}",
        deprecated_since=dep_dt,
        sunset_at=sunset_dt,
        successor_path="/api/research/v2/items/{item_id}",
    )
    headers = spec.build_headers()
    assert headers["Deprecation"] == f"@{int(dep_dt.timestamp())}"
    assert headers["Sunset"] == "Wed, 30 Jun 2027 00:00:00 GMT"
    assert headers["Link"] == '</api/research/v2/items/{item_id}>; rel="successor-version"'

    with pytest.raises(ValueError):
        DeprecatedEndpointSpec(endpoint_id="", path_pattern="/a", sunset_at=sunset_dt)
    with pytest.raises(ValueError):
        DeprecatedEndpointSpec(endpoint_id="bad", path_pattern="no-slash", sunset_at=sunset_dt)
    with pytest.raises(ValueError):
        DeprecatedEndpointSpec(
            endpoint_id="bad-days",
            path_pattern="/a",
            sunset_at=sunset_dt,
            min_zero_traffic_days=-1,
        )


def test_deprecation_middleware_headers_hits_and_link_preservation() -> None:
    now = datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC)
    registry = DeprecationSunsetRegistry(
        specs=[
            DeprecatedEndpointSpec(
                endpoint_id="legacy-calendar",
                method="GET",
                path_pattern="/api/research/market/calendar",
                deprecated_since=datetime(2026, 12, 1, tzinfo=UTC),
                sunset_at=datetime(2027, 6, 30, tzinfo=UTC),
                successor_path="/api/research/events/calendar-feed",
            ),
            DeprecatedEndpointSpec(
                endpoint_id="legacy-item-detail",
                method="*",
                path_pattern="/api/research/legacy/{item_id}",
                sunset_at=datetime(2027, 6, 30, tzinfo=UTC),
                successor_path="/api/research/v2/items",
            ),
        ],
        clock=lambda: now,
    )

    app = FastAPI()
    app.add_middleware(DeprecationSunsetMiddleware, registry=registry)

    @app.get("/api/research/market/calendar")
    def legacy_calendar() -> JSONResponse:
        return JSONResponse(
            {"ok": True},
            headers={"Link": '</docs/calendar>; rel="describedby"'},
        )

    @app.post("/api/research/legacy/{item_id}")
    def legacy_item(item_id: str) -> dict[str, str]:
        return {"id": item_id}

    @app.get("/api/research/health")
    def health() -> dict[str, bool]:
        return {"healthy": True}

    client = TestClient(app)

    r1 = client.get("/api/research/market/calendar")
    assert r1.status_code == 200
    assert r1.headers["deprecation"].startswith("@")
    assert r1.headers["sunset"] == "Wed, 30 Jun 2027 00:00:00 GMT"
    link_values = r1.headers.get_list("link")
    assert any('rel="describedby"' in v for v in link_values)
    assert any(
        '</api/research/events/calendar-feed>; rel="successor-version"' in v for v in link_values
    )

    r2 = client.post("/api/research/legacy/abc-123")
    assert r2.status_code == 200
    assert r2.headers["deprecation"] == "true"
    assert r2.headers["sunset"] == "Wed, 30 Jun 2027 00:00:00 GMT"

    # Non-deprecated endpoint must NOT carry RFC 8594 headers.
    r3 = client.get("/api/research/health")
    assert r3.status_code == 200
    assert "deprecation" not in r3.headers
    assert "sunset" not in r3.headers

    m1 = registry.endpoint_metrics("legacy-calendar")
    assert m1["totalHits"] == 1
    assert m1["hitsByMethod"] == {"GET": 1}

    m2 = registry.endpoint_metrics("legacy-item-detail")
    assert m2["totalHits"] == 1
    assert m2["hitsByMethod"] == {"POST": 1}


def test_readiness_summary_14_day_zero_traffic_states() -> None:
    t0 = datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC)
    registry = DeprecationSunsetRegistry(clock=lambda: t0)

    registry.register(
        DeprecatedEndpointSpec(
            endpoint_id="ep-ready",
            path_pattern="/api/research/old-ready",
            sunset_at=t0 + timedelta(days=10),
        ),
        observation_started_at=t0,
    )
    registry.register(
        DeprecatedEndpointSpec(
            endpoint_id="ep-awaiting-sunset",
            path_pattern="/api/research/old-awaiting",
            sunset_at=t0 + timedelta(days=40),
        ),
        observation_started_at=t0,
    )
    registry.register(
        DeprecatedEndpointSpec(
            endpoint_id="ep-active",
            path_pattern="/api/research/old-active",
            sunset_at=t0 + timedelta(days=10),
        ),
        observation_started_at=t0,
    )
    registry.register(
        DeprecatedEndpointSpec(
            endpoint_id="ep-observing",
            path_pattern="/api/research/old-observing",
            sunset_at=t0 + timedelta(days=10),
        ),
        observation_started_at=t0 + timedelta(days=15),
    )

    # Record a hit on ep-active 3 days before evaluation (day 17 vs eval day 20).
    registry.record_hit("ep-active", method="GET", at=t0 + timedelta(days=17))

    summary = registry.readiness_summary(now=t0 + timedelta(days=20), zero_traffic_days=14)
    by_id = {item["endpointId"]: item for item in summary["endpoints"]}

    assert by_id["ep-ready"]["status"] == "ready_for_removal"
    assert by_id["ep-ready"]["readyForRemoval"] is True
    assert by_id["ep-ready"]["zeroTrafficWindowMet"] is True
    assert by_id["ep-ready"]["pastSunset"] is True

    assert by_id["ep-awaiting-sunset"]["status"] == "quiet_awaiting_sunset"
    assert by_id["ep-awaiting-sunset"]["zeroTrafficWindowMet"] is True
    assert by_id["ep-awaiting-sunset"]["pastSunset"] is False
    assert by_id["ep-awaiting-sunset"]["readyForRemoval"] is False

    assert by_id["ep-active"]["status"] == "active_traffic"
    assert by_id["ep-active"]["quietDays"] == pytest.approx(3.0, abs=0.01)
    assert by_id["ep-active"]["readyForRemoval"] is False

    assert by_id["ep-observing"]["status"] == "observing_zero_traffic"
    assert by_id["ep-observing"]["quietDays"] == pytest.approx(5.0, abs=0.01)
    assert by_id["ep-observing"]["readyForRemoval"] is False

    assert summary["summary"] == {
        "readyForRemoval": 1,
        "quietAwaitingSunset": 1,
        "activeTraffic": 1,
        "observingZeroTraffic": 1,
    }


def test_build_default_registry_catalog() -> None:
    reg = build_default_registry()
    specs = reg.list_specs()
    assert len(specs) >= 3
    summary = reg.readiness_summary()
    assert summary["totalEndpoints"] == len(specs)


# ---------------------------------------------------------------------------
# 2. Static Sunset & Dead-Config Guard (Zero-Pydantic)
# ---------------------------------------------------------------------------


def test_legacy_sunset_guard_zero_pydantic_import() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import scripts.check_legacy_sunset_guard; "
                "assert 'pydantic' not in sys.modules, 'pydantic imported!'"
            ),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_legacy_sunset_guard_detects_forbidden_core_imports_ghost_env_css_and_mjs(
    tmp_path: Path,
) -> None:
    # Build synthetic repo with 1 clean web module, 1 violating module, ghost env,
    # 1 provably 0-ref .mjs, 1 test-pinned .mjs, and 1 unreferenced CSS selector.
    (tmp_path / "app/research_web/ui").mkdir(parents=True)
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "tests/javascript").mkdir(parents=True)

    (tmp_path / "app/research_web/clean_mod.py").write_text(
        "import os\n"
        "from core.observability import get_logger\n"
        "from core.symbols import normalize_symbol\n"
        "VAL = os.getenv('RWB_LIVE_FLAG')\n",
        encoding="utf-8",
    )
    (tmp_path / "app/research_web/bad_mod.py").write_text(
        "import importlib\n"
        "from core.adapters import legacy_adapter\n"
        "import data_layer.old_store\n"
        "mod = importlib.import_module('core.services.old')\n",
        encoding="utf-8",
    )
    (tmp_path / "docs/guide.md").write_text(
        "# Guide\nSet `RWB_GHOST_ONLY_FLAG=1` in legacy setups.\n",
        encoding="utf-8",
    )
    (tmp_path / "app/research_web/ui/index.html").write_text(
        "<div class='used-card'></div><script type='module' src='/static/live.mjs'></script>\n",
        encoding="utf-8",
    )
    (tmp_path / "app/research_web/ui/live.mjs").write_text(
        "export const ok = true;\n", encoding="utf-8"
    )
    (tmp_path / "app/research_web/ui/dead-zero-ref.mjs").write_text(
        "export const dead = 1;\n", encoding="utf-8"
    )
    (tmp_path / "app/research_web/ui/test-pinned.mjs").write_text(
        "export const orphan = 2;\n", encoding="utf-8"
    )
    (tmp_path / "tests/javascript/orphan.test.mjs").write_text(
        "import '../../app/research_web/ui/test-pinned.mjs';\n", encoding="utf-8"
    )
    (tmp_path / "app/research_web/ui/sample.css").write_text(
        ".used-card { color: red; }\n.ghost-unused-panel { display: none; }\n",
        encoding="utf-8",
    )

    report = sunset_guard.run_legacy_sunset_guard(tmp_path)
    assert report["passed"] is False
    core_violations = report["legacyCoreImportGuard"]["violations"]
    assert len(core_violations) == 3
    violated_mods = {v["module"] for v in core_violations}
    assert violated_mods == {"core.adapters", "data_layer.old_store", "core.services.old"}

    ghost_vars = {item["envVar"] for item in report["ghostEnvAudit"]["ghostEnvFlags"]}
    assert "RWB_GHOST_ONLY_FLAG" in ghost_vars
    undoc_vars = {item["envVar"] for item in report["ghostEnvAudit"]["undocumentedRuntimeEnvFlags"]}
    assert "RWB_LIVE_FLAG" in undoc_vars

    zero_ref_paths = [f["path"] for f in report["legacyUiMjsAudit"]["provablyZeroRefFiles"]]
    assert zero_ref_paths == ["app/research_web/ui/dead-zero-ref.mjs"]
    orphan_paths = [f["path"] for f in report["legacyUiMjsAudit"]["runtimeOrphanedFiles"]]
    assert set(orphan_paths) == {
        "app/research_web/ui/dead-zero-ref.mjs",
        "app/research_web/ui/test-pinned.mjs",
    }

    unused_selectors = {s["selector"] for s in report["unreferencedCssAudit"]["unreferencedSample"]}
    assert ".ghost-unused-panel" in unused_selectors
    assert ".used-card" not in unused_selectors

    # Remove bad_mod.py -> guard passes without --fail-on-zero-ref-mjs, fails with it.
    (tmp_path / "app/research_web/bad_mod.py").unlink()
    assert sunset_guard.main(["--project", str(tmp_path), "--json"]) == 0
    assert sunset_guard.main(["--project", str(tmp_path), "--fail-on-zero-ref-mjs"]) == 1


def test_legacy_sunset_guard_real_repo_has_zero_legacy_core_imports() -> None:
    core_guard = sunset_guard.audit_legacy_core_imports(REPO_ROOT)
    assert core_guard["filesScanned"] > 100
    assert core_guard["violationCount"] == 0, core_guard["violations"]


# ---------------------------------------------------------------------------
# 3. Offline Dependency Drift & Hygiene Audit (Zero-Pydantic)
# ---------------------------------------------------------------------------


def test_dep_security_and_drift_zero_pydantic_import() -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import scripts.check_dep_security_and_drift; "
                "assert 'pydantic' not in sys.modules, 'pydantic imported!'"
            ),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr


def test_dep_security_and_drift_passes_on_real_repo() -> None:
    report = dep_audit.run_dep_security_and_drift_audit(REPO_ROOT)
    assert report["offlineOnly"] is True
    assert report["passed"] is True, report["issues"]
    assert report["pythonRequirements"]["webInCount"] >= 25
    assert report["pythonRequirements"]["webLockCount"] >= 50
    assert report["nodeLockfiles"]["manifestsAudited"] >= 2


def test_dep_security_and_drift_detects_python_and_node_drift(tmp_path: Path) -> None:
    (tmp_path / "requirements").mkdir(parents=True)
    (tmp_path / "requirements/web.in").write_text(
        "fastapi>=0.110\nurllib3>=1.26,<3\nmissingpkg>=1.0\n",
        encoding="utf-8",
    )
    (tmp_path / "requirements/web.lock").write_text(
        "fastapi==0.105.0 \\\n"
        "    --hash=sha256:aaa\n"
        "    # via -r requirements/web.in\n"
        "urllib3==1.26.10\n"
        "    # via -r requirements/web.in\n"
        "stale-pkg==1.0.0 \\\n"
        "    --hash=sha256:bbb\n"
        "    # via -r requirements/web.in\n",
        encoding="utf-8",
    )
    (tmp_path / "package.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "version": "1.0.0",
                "dependencies": {"react": "*", "zod": "3.23.0"},
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "package-lock.json").write_text(
        json.dumps(
            {
                "name": "demo",
                "version": "1.0.0",
                "lockfileVersion": 3,
                "packages": {
                    "": {
                        "name": "demo",
                        "version": "1.0.0",
                        "dependencies": {"react": "19.0.0"},
                    },
                    "node_modules/react": {
                        "version": "19.0.0",
                        "resolved": "http://registry.npmjs.org/react/-/react-19.0.0.tgz",
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    report = dep_audit.run_dep_security_and_drift_audit(tmp_path)
    assert report["passed"] is False
    codes = {item["code"] for item in report["issues"]}
    assert "missing_in_web_lock" in codes
    assert "web_lock_specifier_mismatch" in codes
    assert "missing_lock_hash" in codes
    assert "offline_security_floor" in codes
    assert "orphaned_direct_via_in_lock" in codes
    assert "unsafe_npm_spec" in codes
    assert "manifest_lock_deps_drift" in codes
    assert "missing_lock_package_entry" in codes
    assert "insecure_lock_resolved_url" in codes
    assert "missing_lock_integrity" in codes


# ---------------------------------------------------------------------------
# 4. Enhanced Playwright Perf & Compat Smoke CLI
# ---------------------------------------------------------------------------


def test_ui_perf_and_compat_smoke_help_dry_run_and_helpers() -> None:
    help_proc = subprocess.run(
        ["node", "scripts/ui_perf_and_compat_smoke.mjs", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0, help_proc.stderr
    for token in ("--dry-run", "--switches", "--max-heap-growth-pct", "390x844", "@media print"):
        assert token in help_proc.stdout

    dry_proc = subprocess.run(
        ["node", "scripts/ui_perf_and_compat_smoke.mjs", "--dry-run", "--json"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert dry_proc.returncode == 0, dry_proc.stderr
    dry_data = json.loads(dry_proc.stdout)
    assert dry_data["mode"] == "dry-run"
    assert dry_data["passed"] is True
    assert dry_data["plan"]["switches"] == 10
    assert len(dry_data["plan"]["switchSequence"]) == 10
    assert dry_data["plan"]["mobileViewport"] == {"width": 390, "height": 844}
    assert dry_data["plan"]["printMediaAudit"] is True
    assert dry_data["budgets"]["maxHeapGrowthPct"] == 15
    assert "playwright" in dry_data["discovery"]
    assert "chromium" in dry_data["discovery"]

    # Unit-test exported heap growth (<15%) and print audit helpers directly in Node.
    helper_script = (
        "import assert from 'node:assert/strict';"
        "import { evaluateHeapGrowth, evaluatePrintAudit, buildSwitchSequence } "
        "from './scripts/ui_perf_and_compat_smoke.mjs';"
        "assert.equal(buildSwitchSequence(['/', '#/market'], 10).length, 10);"
        "const okHeap = evaluateHeapGrowth(100_000_000, [{ usedJsHeapBytes: 112_000_000 }], "
        "{ maxHeapDeltaMb: 64, maxHeapGrowthPct: 15 });"
        "assert.equal(okHeap.heapOk, true);"
        "assert.equal(okHeap.heapGrowthPct, 12);"
        "const badHeap = evaluateHeapGrowth(100_000_000, [{ usedJsHeapBytes: 115_000_000 }], "
        "{ maxHeapDeltaMb: 64, maxHeapGrowthPct: 15 });"
        "assert.equal(badHeap.growthPctOk, false);"
        "assert.equal(badHeap.heapOk, false);"
        "const okPrint = evaluatePrintAudit({ bodyVisible: true, hasHorizontalOverflow: false, "
        "printRuleCount: 2, visibleChromeCount: 0 });"
        "assert.equal(okPrint.cleanPrintPage, true);"
        "assert.equal(okPrint.chromeSuppressed, true);"
        "const badPrint = evaluatePrintAudit({ bodyVisible: true, hasHorizontalOverflow: true, "
        "printRuleCount: 0, visibleChromeCount: 2 });"
        "assert.equal(badPrint.cleanPrintPage, false);"
    )
    helper_proc = subprocess.run(
        ["node", "--input-type=module", "-e", helper_script],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert helper_proc.returncode == 0, helper_proc.stderr


# ---------------------------------------------------------------------------
# 5. Audit Documentation Verification
# ---------------------------------------------------------------------------


def test_ghost_env_and_sunset_audit_doc_records_wave6_proof() -> None:
    doc_path = REPO_ROOT / "docs/ghost-env-and-sunset-audit.md"
    assert doc_path.is_file()
    content = doc_path.read_text(encoding="utf-8")
    for required in (
        "2661a90c539b15ac33b976f1749b2e59deee10c0",
        "asset-page-bridge.mjs",
        "skills-reports-bridge.mjs",
        "intel-bridge.mjs",
        "watchlist-boards.mjs",
        "check_legacy_sunset_guard.py",
        "check_dep_security_and_drift.py",
        "deprecation_sunset.py",
    ):
        assert required in content, f"Missing {required!r} in docs/ghost-env-and-sunset-audit.md"
