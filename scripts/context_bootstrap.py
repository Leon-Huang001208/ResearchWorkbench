"""Fast, deterministic context-recovery CLI for new AI coding sessions (Phase 7 Batch 4E).

Reads authoritative repository metadata (stage, doc governance, architecture map)
and emits a compact (<8 KB) structured summary or topic-scoped slice so new
sessions do not have to load 500+ KB of append-only historical logs.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

SUBSYSTEM_CATALOG: dict[str, dict[str, Any]] = {
    "core": {
        "paths": [
            "core/financial_history.py",
            "core/roe_history.py",
            "core/observability/",
        ],
        "docs": ["docs/research-web-history-replay.md"],
        "tests": ["tests/research_web/test_phase4_skills_frameworks_audit.py"],
        "summary": "Pure-stdlib shared domain kernel (financial history, ROE, observability).",
    },
    "datahub": {
        "paths": ["app/research_web/datahub/", "app/research_web/local_store/"],
        "docs": [
            "docs/research-web-datahub.md",
            "docs/DATA_SOURCES.md",
            "docs/research-web-local-data-store.md",
        ],
        "tests": [
            "tests/research_web/test_datahub_planning.py",
            "tests/research_web/test_v2_lake_dq_and_readthrough.py",
        ],
        "summary": "10-domain DataHub providers, broker, read-through local store, and frozen snapshots.",
    },
    "pit": {
        "paths": [
            "app/research_web/pit_lake.py",
            "app/research_web/pit_cockpit_routes.py",
            "app/research_web/mcp_facade/pit_research_bridge.py",
            "research_engine/",
        ],
        "docs": ["docs/research-web-history-replay.md", "docs/research-web-mcp-facade.md"],
        "tests": [
            "tests/research_web/test_v3_pit_cockpit_ui.py",
            "tests/research_web/test_mcp_harness_pit_tools.py",
            "tests/unit/test_v3_alpha_regime_and_decay.py",
        ],
        "summary": "Strict PIT A-share research lake (offline engine) + stdlib read-only Web cockpit & MCP bridge.",
    },
    "valuation": {
        "paths": [
            "app/research_web/valuation.py",
            "app/research_web/multiuser/data_bridge.py",
            "app/research_web/multiuser/gateway.py",
            "scripts/rwb_data_bridge.py",
        ],
        "docs": [
            "docs/architecture/research-web/04-api.md",
            "docs/architecture/research-web/05-security-validation.md",
        ],
        "tests": [
            "tests/research_web/test_asset_workspace.py",
            "tests/research_web/test_local_data_bridge.py",
        ],
        "summary": "Multi-user stock valuation pilot (default-closed shared stock + personal local data bridge).",
    },
    "runtime": {
        "paths": [
            "app/research_web/service.py",
            "app/research_web/client.py",
            "app/research_web/runtime/",
            "app/research_web/specialists/",
            "app/research_web/qa_execution.py",
        ],
        "docs": [
            "docs/architecture/research-web/02-research-runtime.md",
            "docs/research-web-specialists.md",
        ],
        "tests": [
            "tests/research_web/test_specialists.py",
            "tests/research_web/test_alphadesk_qa.py",
        ],
        "summary": "ResearchService orchestration, DSH runtime client/Cordis plugins, specialists DAG, and AlphaDesk QA.",
    },
    "capabilities": {
        "paths": [
            "app/research_web/capabilities/",
            "app/research_web/skills/",
            "app/research_web/research_skills/",
            "app/research_web/plugins/",
        ],
        "docs": [
            "docs/architecture/research-web/07-capabilities.md",
            "docs/research-web-capabilities.md",
        ],
        "tests": [
            "tests/research_web/test_capabilities.py",
            "tests/research_web/test_institute_taxonomy.py",
        ],
        "summary": "Versioned skills, connectors, plugins, institute taxonomy, and capability admission.",
    },
    "ui": {
        "paths": [
            "app/research_web/ui_frontend/src/",
            "app/research_web/qa_frontend/",
            "app/research_web/ui/",
        ],
        "docs": ["UI_STANDARDS.md", "docs/research-web-ui.md"],
        "tests": [
            "tests/research_web/test_shell_assets.py",
            "tests/research_web/test_static_delivery.py",
        ],
        "summary": "React 19 shell & QA frontends + static ESM controllers; read UI_STANDARDS.md before editing.",
    },
    "mcp": {
        "paths": [
            "app/research_web/mcp_facade/",
            "app/research_web/mcp_runtime/",
            "app/research_web/mcp_registry/",
        ],
        "docs": ["docs/research-web-mcp-facade.md", "docs/research-web-finance-mcp.md"],
        "tests": [
            "tests/research_web/test_mcp_facade_harness.py",
            "tests/research_web/test_mcp_facade_datahub.py",
        ],
        "summary": "Inbound read-only OAuth/PAT MCP facade (/mcp, /mcp/harness) and outbound MCP runtime.",
    },
    "resident": {
        "paths": [
            "research_workbench_entrypoint/resident/",
            "app/research_web/service_manager.py",
            "app/research_web/multiuser/resident.py",
        ],
        "docs": ["docs/research-web-installation.md", "docs/research-web-gateway-upgrade.md"],
        "tests": [
            "tests/research_web/test_resident_deploy.py",
            "tests/research_web/test_resident.py",
        ],
        "summary": "Mac mini immutable release-slot resident deployment, supervisor, and gateway binding.",
    },
    "ci": {
        "paths": [
            "scripts/ci_scope.py",
            "scripts/select_ci_pytest_shard.py",
            "scripts/git_safety.mjs",
            ".agents/project-constraints.mjs",
        ],
        "docs": ["docs/actions-budget.md", "docs/AGENT_WORKFLOW.md"],
        "tests": ["tests/unit/test_ci_scope.py", "tests/unit/test_select_ci_pytest_shard.py"],
        "summary": "Tiered CI scope selector, 4-lane LPT sharding, managed GitSafety delivery, and project constraints.",
    },
}

CORE_DOCS: tuple[str, ...] = (
    "AGENTS.md",
    "docs/CONTEXT_INDEX.md",
    "docs/README.md",
    "UI_STANDARDS.md",
    "docs/ARCHITECTURE.md",
    "docs/DEVELOPMENT_MAP.md",
    "docs/AGENT_WORKFLOW.md",
    "docs/actions-budget.md",
)


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError) as exc:
        log.warning("context_bootstrap_json_read_failed path=%s error=%s", path, exc)
        return {}


def build_context_summary(repo_root: Path) -> dict[str, Any]:
    """Build a compact (<8 KB) context recovery payload for a new AI coding session."""
    root = repo_root.resolve()
    stage = _read_json(root / ".agents/research-web-stage.json")
    doc_sizes: dict[str, dict[str, int]] = {}
    for rel in CORE_DOCS:
        p = root / rel
        if p.is_file():
            raw = p.read_bytes()
            doc_sizes[rel] = {"bytes": len(raw), "lines": raw.count(b"\n") + 1}

    return {
        "schemaVersion": 1,
        "repoRoot": str(root),
        "deliveryStage": {
            "deliveryPlatform": stage.get("deliveryPlatform", "unknown"),
            "deferredPlatforms": stage.get("deferredPlatforms", []),
            "dockerVerification": bool(stage.get("dockerVerification", False)),
        },
        "fastStartCommands": {
            "testEnv": "python3 scripts/research_web_test_env.py --check --json",
            "docGovernance": "node scripts/check_documentation_governance.mjs --project .",
            "projectConstraints": "node .agents/project-constraints.mjs --project . --base <base-sha>",
            "pyIndexCheck": "python3 scripts/generate_py_file_index.py --check",
            "gitSafetyCheck": "node scripts/git_safety.mjs check --project .",
        },
        "coreDocSizes": doc_sizes,
        "subsystems": {
            name: {
                "summary": info["summary"],
                "paths": info["paths"],
                "docs": info["docs"],
                "tests": info["tests"],
            }
            for name, info in SUBSYSTEM_CATALOG.items()
        },
    }


def query_topic(repo_root: Path, topic: str) -> dict[str, Any]:
    """Return a focused context slice matching `topic` across subsystems and authorities."""
    root = repo_root.resolve()
    needle = topic.strip().lower()
    if not needle:
        raise ValueError("empty_topic")

    matched_subsystems: dict[str, Any] = {}
    for name, info in SUBSYSTEM_CATALOG.items():
        haystack = " ".join(
            [name, info["summary"], *info["paths"], *info["docs"], *info["tests"]]
        ).lower()
        if needle in haystack:
            matched_subsystems[name] = info

    gov = _read_json(root / "docs/documentation-governance.json")
    matched_authorities = [
        item
        for item in gov.get("authorities", [])
        if isinstance(item, dict)
        and needle
        in f"{item.get('topic', '')} {item.get('path', '')} {item.get('purpose', '')}".lower()
    ]

    return {
        "schemaVersion": 1,
        "topic": topic,
        "matchedSubsystems": matched_subsystems,
        "matchedAuthorities": matched_authorities,
    }


def find_large_file_hotspots(
    repo_root: Path,
    *,
    prefixes: tuple[str, ...] = ("app/research_web", "scripts", "docs"),
    top: int = 15,
) -> list[dict[str, Any]]:
    """List the largest non-generated source/doc files so sessions use targeted line-range reads."""
    root = repo_root.resolve()
    skip_parts = {"__pycache__", "node_modules", "shell-dist", "qa-dist", "generated", "archive"}
    suffixes = {".py", ".ts", ".tsx", ".mjs", ".js", ".md"}
    entries: list[dict[str, Any]] = []
    for prefix in prefixes:
        base = root / prefix
        if not base.is_dir():
            continue
        for candidate in base.rglob("*"):
            if not candidate.is_file() or candidate.suffix not in suffixes:
                continue
            if any(part in skip_parts for part in candidate.parts):
                continue
            try:
                raw = candidate.read_bytes()
            except OSError:
                continue
            entries.append(
                {
                    "path": candidate.relative_to(root).as_posix(),
                    "lines": raw.count(b"\n") + 1,
                    "kb": round(len(raw) / 1024.0, 1),
                }
            )
    entries.sort(key=lambda item: (-int(item["lines"]), str(item["path"])))
    return entries[: max(1, top)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--topic", default=None, help="Filter context to a subsystem/topic keyword")
    parser.add_argument(
        "--hotspots",
        action="store_true",
        help="List largest source/doc files requiring targeted line-range reads",
    )
    parser.add_argument("--top", type=int, default=15, help="Hotspot count (default: 15)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        if args.hotspots:
            payload: Any = {
                "schemaVersion": 1,
                "hotspots": find_large_file_hotspots(args.repo_root, top=args.top),
            }
        elif args.topic is not None:
            payload = query_topic(args.repo_root, args.topic)
        else:
            payload = build_context_summary(args.repo_root)
    except ValueError as exc:
        sys.stderr.write(f"context_bootstrap_error: {exc}\n")
        return 2

    if args.json:
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    elif args.hotspots:
        for item in payload["hotspots"]:
            sys.stdout.write(f"{item['lines']:6d} lines ({item['kb']:6.1f} KB)  {item['path']}\n")
    elif args.topic is not None:
        names = ", ".join(payload["matchedSubsystems"].keys()) or "none"
        sys.stdout.write(
            f"Topic '{payload['topic']}': subsystems=[{names}], "
            f"authorities={len(payload['matchedAuthorities'])}\n"
        )
    else:
        stage = payload["deliveryStage"]
        sys.stdout.write(
            f"Research Workbench context: platform={stage['deliveryPlatform']} "
            f"subsystems={len(payload['subsystems'])} coreDocs={len(payload['coreDocSizes'])}\n"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
