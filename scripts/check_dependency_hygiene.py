"""AST-based dependency hygiene & overlap auditor (Phase 7 Batch 4H).

Pure standard-library utility auditing `pyproject.toml` and `requirements/web.in`
against actual Python imports across the repository to surface:
- Zero-import declared dependencies (candidates for removal with authorization)
- Overlapping library categories (HTTP, logging, backtesting, DB/ORM)
- Legacy-only heavy dependencies in base `pyproject.toml` unused by `app/research_web/`
  and `research_engine/`.
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Map PyPI distribution names (lowercased) to their top-level Python import module name(s).
DIST_TO_MODULES: dict[str, tuple[str, ...]] = {
    "beautifulsoup4": ("bs4",),
    "pillow": ("PIL",),
    "python-docx": ("docx",),
    "python-dotenv": ("dotenv",),
    "python-json-logger": ("pythonjsonlogger",),
    "python-multipart": ("multipart", "python_multipart"),
    "pyyaml": ("yaml",),
    "pydantic-settings": ("pydantic_settings",),
    "sentence-transformers": ("sentence_transformers",),
    "pymysql": ("pymysql",),
    "uvicorn": ("uvicorn",),
    "psycopg": ("psycopg",),
    "pgvector": ("pgvector",),
}

OVERLAP_GROUPS: dict[str, tuple[str, ...]] = {
    "http_clients": ("httpx", "httpx2", "requests", "urllib3"),
    "logging": ("structlog", "python-json-logger"),
    "backtesting": ("vectorbt", "backtrader"),
    "db_orm": ("sqlalchemy", "alembic", "psycopg", "pymysql"),
}

# Dependencies required implicitly at build/runtime without direct repository AST imports.
IMPLICIT_RUNTIME_OR_BUILD_DEPS: dict[str, str] = {
    "appscript": "macOS xlwings dynamic runtime compat (app/research_web/report_workflows/workbook.py)",
    "hatchling": "PEP 517 build-backend for --no-build-isolation installs (pyproject.toml)",
    "python-multipart": "FastAPI runtime dependency for UploadFile/Form routes (multiuser/plugin_routes.py)",
    "urllib3": "Explicitly asserted by TinySoft/requests install contract (scripts/setup_web.py)",
}

_DIST_NAME_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)")
_SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "node_modules", "build", "dist", "backups"}


def _parse_dist_name(spec: str) -> str | None:
    stripped = spec.split("#", 1)[0].strip()
    if not stripped or stripped.startswith(("-", "--")):
        return None
    m = _DIST_NAME_RE.match(stripped)
    if not m:
        return None
    return m.group(1).lower().replace("_", "-")


def _declared_from_pyproject(pyproject_path: Path) -> list[str]:
    if not pyproject_path.is_file():
        return []
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    deps = data.get("project", {}).get("dependencies", [])
    out: list[str] = []
    for item in deps:
        if isinstance(item, str):
            name = _parse_dist_name(item)
            if name and name not in out:
                out.append(name)
    return out


def _declared_from_requirements(req_path: Path) -> list[str]:
    if not req_path.is_file():
        return []
    out: list[str] = []
    for line in req_path.read_text(encoding="utf-8").splitlines():
        name = _parse_dist_name(line)
        if name and name not in out:
            out.append(name)
    return out


def _scan_top_level_imports(root: Path, scan_roots: tuple[str, ...]) -> dict[str, set[str]]:
    """Return `{top_level_module: set_of_importing_rel_paths}`."""
    importers: dict[str, set[str]] = {}
    for prefix in scan_roots:
        base = root / prefix
        if not base.is_dir():
            continue
        for py_file in base.rglob("*.py"):
            if any(part in _SKIP_DIRS for part in py_file.parts):
                continue
            rel = py_file.relative_to(root).as_posix()
            try:
                tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=rel)
            except (OSError, SyntaxError, UnicodeDecodeError):
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".", 1)[0]
                        importers.setdefault(top, set()).add(rel)
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    top = node.module.split(".", 1)[0]
                    importers.setdefault(top, set()).add(rel)
                elif isinstance(node, ast.Call):
                    func = node.func
                    is_dyn = (isinstance(func, ast.Attribute) and func.attr == "import_module") or (
                        isinstance(func, ast.Name) and func.id == "import_module"
                    )
                    if is_dyn:
                        arg_node: ast.expr | None = node.args[0] if node.args else None
                        if arg_node is None:
                            for kw in node.keywords:
                                if kw.arg == "name":
                                    arg_node = kw.value
                                    break
                        if (
                            isinstance(arg_node, ast.Constant)
                            and isinstance(arg_node.value, str)
                            and arg_node.value
                            and not arg_node.value.startswith(".")
                        ):
                            top = arg_node.value.split(".", 1)[0]
                            importers.setdefault(top, set()).add(rel)
    return importers


def _module_candidates(dist_name: str) -> tuple[str, ...]:
    if dist_name in DIST_TO_MODULES:
        return DIST_TO_MODULES[dist_name]
    return (dist_name.replace("-", "_"),)


def audit_dependency_hygiene(
    repo_root: Path,
    *,
    scan_roots: tuple[str, ...] = (
        "app",
        "core",
        "research_engine",
        "research_workbench_entrypoint",
        "scripts",
        "services",
        "signal_lab",
        "data_layer",
        "connectors",
        "data_sources",
        "ingestion",
        "knowledge_layer",
        "memory_learning",
        "reasoning",
        "reporting",
        "storage",
        "timing_engine",
        "cognitive_agents",
        "workers",
        "runtimes",
        "research_workbench_mcp_server",
        "tests",
    ),
) -> dict[str, Any]:
    """Audit declared dependencies against actual AST imports across the repository."""
    root = repo_root.resolve()
    pyproject_deps = _declared_from_pyproject(root / "pyproject.toml")
    web_in_deps = _declared_from_requirements(root / "requirements/web.in")
    all_declared = sorted(set(pyproject_deps) | set(web_in_deps))

    importers = _scan_top_level_imports(root, scan_roots)

    zero_import_declared: list[str] = []
    implicit_runtime_or_build: dict[str, str] = {}
    legacy_only_base_deps: list[str] = []
    usage_summary: dict[str, dict[str, int]] = {}

    for dist in all_declared:
        mods = _module_candidates(dist)
        files: set[str] = set()
        for mod in mods:
            files.update(importers.get(mod, set()))
        active_files = {
            f
            for f in files
            if f.startswith(
                ("app/research_web/", "research_engine/", "core/", "research_workbench_entrypoint/")
            )
        }
        usage_summary[dist] = {
            "totalFiles": len(files),
            "activeCoreWebEngineFiles": len(active_files),
        }
        if not files:
            if dist in IMPLICIT_RUNTIME_OR_BUILD_DEPS:
                implicit_runtime_or_build[dist] = IMPLICIT_RUNTIME_OR_BUILD_DEPS[dist]
            else:
                zero_import_declared.append(dist)
        elif dist in pyproject_deps and not active_files:
            legacy_only_base_deps.append(dist)

    overlaps = {
        group: [d for d in members if d in all_declared]
        for group, members in OVERLAP_GROUPS.items()
        if sum(1 for d in members if d in all_declared) >= 2
    }

    return {
        "schemaVersion": 1,
        "repoRoot": str(root),
        "declaredCounts": {
            "pyprojectBase": len(pyproject_deps),
            "webIn": len(web_in_deps),
            "union": len(all_declared),
        },
        "zeroImportDeclared": zero_import_declared,
        "implicitRuntimeOrBuildDeps": implicit_runtime_or_build,
        "legacyOnlyBaseDeps": legacy_only_base_deps,
        "overlappingCategories": overlaps,
        "usageSummary": usage_summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        report = audit_dependency_hygiene(args.project)
    except (OSError, ValueError) as exc:
        log.error("dependency_hygiene_audit_failed error=%s", exc)
        sys.stderr.write(f"dependency_hygiene_audit_failed: {exc}\n")
        return 2
    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
