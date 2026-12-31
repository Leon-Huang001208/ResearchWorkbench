"""Zero-pydantic static sunset & dead-config guard (Wave 6 Track I).

Pure Python standard-library CLI enforcing and auditing:
1. ZERO new imports from legacy `core.*` subpackages (and retired legacy top-level
   packages) inside `app/research_web/` — hard-enforced with non-zero exit code.
2. Ghost `RWB_*` environment flags referenced in `docs/` without any runtime reader,
   plus undocumented runtime `RWB_*` flags missing `docs/` coverage.
3. Unreferenced CSS class selectors across `app/research_web/ui/*.css`.
4. Dead / provably 0-reference and runtime-orphaned legacy `app/research_web/ui/**/*.mjs`
   files with exact blocker categorization.

Strictly zero third-party imports (never imports `pydantic`).
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Shared L0 kernel modules inside `core/` that `app/research_web/` is allowed to import.
# Any OTHER `core.<submod>` (including legacy `core.adapters`, `core.model_gateway`,
# `core.services`, `core.source_registry`, `core.utils`, `core.connectors`,
# `core.crawlers`, `core.ingestion`) is strictly forbidden inside `app/research_web/`.
ALLOWED_CORE_KERNEL_MODULES: frozenset[str] = frozenset(
    {
        "core.asset_registry",
        "core.contracts",
        "core.financial_history",
        "core.interfaces",
        "core.lake_common",
        "core.observability",
        "core.performance",
        "core.pit_time",
        "core.roe_history",
        "core.settings",
        "core.symbols",
        "core.units",
    }
)

LEGACY_CORE_SUBMODULES: frozenset[str] = frozenset(
    {
        "core.adapters",
        "core.connectors",
        "core.crawlers",
        "core.ingestion",
        "core.model_gateway",
        "core.services",
        "core.source_registry",
        "core.utils",
    }
)

RETIRED_LEGACY_TOP_LEVEL_PACKAGES: frozenset[str] = frozenset(
    {
        "cognitive_agents",
        "connectors",
        "data_layer",
        "data_sources",
        "ingestion",
        "knowledge_layer",
        "memory_learning",
        "reasoning",
        "reporting",
        "runtimes.dsh",
        "services",
        "signal_lab",
        "storage",
        "timing_engine",
    }
)

_SKIP_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "__pycache__",
        "node_modules",
        "shell-dist",
        "build",
        "dist",
        "backups",
        ".excel-relay",
        "outputs",
    }
)

_TEXT_EXTS: frozenset[str] = frozenset(
    {
        ".py",
        ".mjs",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".html",
        ".css",
        ".json",
        ".yml",
        ".yaml",
        ".toml",
        ".md",
        ".sh",
        ".cmd",
        ".txt",
        ".cfg",
        ".ini",
    }
)

_RWB_ENV_TOKEN_RE = re.compile(r"\bRWB_[A-Z0-9_]{2,}\b")
_RUNTIME_ENV_READ_RE = re.compile(
    r"""(?:os\.environ\.get|os\.getenv|environ\.get|os\.environ\s*\[)\s*\(?\s*["'](RWB_[A-Z0-9_]{2,})["']"""
)
_CSS_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_CSS_CLASS_SELECTOR_RE = re.compile(r"(?<![A-Za-z0-9_-])\.([a-zA-Z][a-zA-Z0-9_-]{2,})")


def _iter_python_imports(py_path: Path, rel_path: str) -> list[tuple[int, str]]:
    """Extract imported module paths from static AST imports and `import_module` calls."""
    source = py_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=rel_path)
    hits: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                hits.append((node.lineno, alias.name))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == "core":
                for alias in node.names:
                    if alias.name == "*":
                        hits.append((node.lineno, "core.*"))
                    else:
                        hits.append((node.lineno, f"core.{alias.name}"))
            else:
                hits.append((node.lineno, node.module))
        elif isinstance(node, ast.Call):
            func = node.func
            is_dyn = (isinstance(func, ast.Attribute) and func.attr == "import_module") or (
                isinstance(func, ast.Name) and func.id == "import_module"
            )
            if not is_dyn:
                continue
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
                hits.append((node.lineno, arg_node.value))
    return hits


def _is_forbidden_legacy_import(module_name: str) -> tuple[bool, str]:
    """Return `(is_violation, category)` for an import inside `app/research_web/`."""
    if module_name == "core" or module_name.startswith("core."):
        parts = module_name.split(".")
        if len(parts) < 2 or parts[1] == "*":
            return True, "legacy_core_wildcard_or_bare"
        prefix = f"core.{parts[1]}"
        if prefix in LEGACY_CORE_SUBMODULES:
            return True, "legacy_core_submodule"
        if prefix not in ALLOWED_CORE_KERNEL_MODULES:
            return True, "unallowlisted_core_submodule"
        return False, "allowed_core_kernel"

    for retired in RETIRED_LEGACY_TOP_LEVEL_PACKAGES:
        if module_name == retired or module_name.startswith(f"{retired}."):
            return True, "retired_legacy_package"
    return False, "other"


def audit_legacy_core_imports(repo_root: Path) -> dict[str, Any]:
    """Enforce zero legacy `core.*` and retired-package imports under `app/research_web/`."""
    web_root = repo_root / "app/research_web"
    violations: list[dict[str, Any]] = []
    allowed_core_usage: dict[str, int] = {}
    files_scanned = 0

    if not web_root.is_dir():
        return {
            "filesScanned": 0,
            "allowedCoreKernelImports": {},
            "violationCount": 0,
            "violations": [],
        }

    for py_path in sorted(web_root.rglob("*.py")):
        if any(part in _SKIP_DIRS for part in py_path.parts):
            continue
        files_scanned += 1
        rel = py_path.relative_to(repo_root).as_posix()
        try:
            imports = _iter_python_imports(py_path, rel)
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            violations.append(
                {
                    "path": rel,
                    "line": getattr(exc, "lineno", 1) or 1,
                    "module": "",
                    "category": "parse_error",
                    "message": f"Failed to parse Python file: {exc}",
                }
            )
            continue

        for lineno, mod in imports:
            is_bad, category = _is_forbidden_legacy_import(mod)
            if is_bad:
                violations.append(
                    {
                        "path": rel,
                        "line": lineno,
                        "module": mod,
                        "category": category,
                        "message": (
                            f"Forbidden legacy import `{mod}` in `{rel}:{lineno}` ({category})."
                        ),
                    }
                )
            elif category == "allowed_core_kernel":
                prefix = ".".join(mod.split(".")[:2])
                allowed_core_usage[prefix] = allowed_core_usage.get(prefix, 0) + 1

    return {
        "filesScanned": files_scanned,
        "allowedCoreKernelImports": dict(sorted(allowed_core_usage.items())),
        "violationCount": len(violations),
        "violations": violations,
    }


def _collect_repo_corpus(repo_root: Path) -> dict[str, str]:
    corpus: dict[str, str] = {}
    max_file_bytes = 2 * 1024 * 1024
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        for fn in filenames:
            p = Path(dirpath) / fn
            if p.suffix.lower() not in _TEXT_EXTS and fn not in {"Makefile", "Dockerfile"}:
                continue
            try:
                if p.stat().st_size > max_file_bytes:
                    continue
                rel = p.relative_to(repo_root).as_posix()
                corpus[rel] = p.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
    return corpus


def audit_ghost_env_flags(corpus: dict[str, str]) -> dict[str, Any]:
    """Detect `RWB_*` env flags mentioned in docs with 0 runtime readers, and undocumented flags."""
    runtime_prefixes = (
        "app/",
        "core/",
        "research_workbench_entrypoint/",
        "research_engine/",
        "scripts/",
        "docker/",
        "services/",
    )
    runtime_tokens: dict[str, set[str]] = {}
    runtime_direct_readers: dict[str, set[str]] = {}
    doc_tokens: dict[str, set[str]] = {}
    test_tokens: dict[str, set[str]] = {}
    ci_tokens: dict[str, set[str]] = {}

    for rel, text in corpus.items():
        if rel == "docs/ghost-env-and-sunset-audit.md":
            continue
        found = set(_RWB_ENV_TOKEN_RE.findall(text))
        if not found:
            continue
        if rel.startswith(runtime_prefixes):
            for tok in found:
                runtime_tokens.setdefault(tok, set()).add(rel)
            for tok in _RUNTIME_ENV_READ_RE.findall(text):
                runtime_direct_readers.setdefault(tok, set()).add(rel)
        elif rel.startswith("docs/"):
            for tok in found:
                doc_tokens.setdefault(tok, set()).add(rel)
        elif rel.startswith("tests/"):
            for tok in found:
                test_tokens.setdefault(tok, set()).add(rel)
        elif rel.startswith(".github/"):
            for tok in found:
                ci_tokens.setdefault(tok, set()).add(rel)

    ghost_in_docs: list[dict[str, Any]] = []
    for tok in sorted(doc_tokens):
        if tok not in runtime_tokens:
            ghost_in_docs.append(
                {
                    "envVar": tok,
                    "docFiles": sorted(doc_tokens[tok]),
                    "testFiles": sorted(test_tokens.get(tok, set())),
                    "ciFiles": sorted(ci_tokens.get(tok, set())),
                }
            )

    undocumented_runtime: list[dict[str, Any]] = []
    for tok in sorted(runtime_direct_readers):
        if tok not in doc_tokens:
            undocumented_runtime.append(
                {
                    "envVar": tok,
                    "runtimeFiles": sorted(runtime_direct_readers[tok]),
                }
            )

    return {
        "runtimeTokenCount": len(runtime_tokens),
        "runtimeDirectReaderCount": len(runtime_direct_readers),
        "docTokenCount": len(doc_tokens),
        "ghostEnvFlagCount": len(ghost_in_docs),
        "ghostEnvFlags": ghost_in_docs,
        "undocumentedRuntimeEnvCount": len(undocumented_runtime),
        "undocumentedRuntimeEnvFlags": undocumented_runtime,
    }


def _classify_ref_path(rel: str) -> str:
    if rel.startswith(("app/", "services/", "research_workbench_entrypoint/", "docker/")):
        return "runtime"
    if rel.startswith("tests/"):
        return "tests"
    if rel.startswith("scripts/"):
        return "scripts"
    if rel.startswith(".github/"):
        return "ci"
    if rel.startswith("docs/architecture/"):
        return "architecture"
    if rel == "docs/ghost-env-and-sunset-audit.md":
        return "audit_doc"
    if rel.startswith(("docs/", ".ai/", "outputs/")):
        return "docs"
    return "other"


def audit_legacy_ui_mjs(repo_root: Path, corpus: dict[str, str]) -> dict[str, Any]:
    """Identify provably 0-ref `.mjs` files and runtime-orphaned `.mjs` sunset candidates."""
    ui_dir = repo_root / "app/research_web/ui"
    if not ui_dir.is_dir():
        return {
            "totalMjsScanned": 0,
            "provablyZeroRefCount": 0,
            "provablyZeroRefFiles": [],
            "runtimeOrphanedCount": 0,
            "runtimeOrphanedFiles": [],
        }

    mjs_files = sorted(
        p for p in ui_dir.rglob("*.mjs") if not any(part in _SKIP_DIRS for part in p.parts)
    )
    mjs_rels = [p.relative_to(repo_root).as_posix() for p in mjs_files]
    mjs_set = set(mjs_rels)
    name_to_rels: dict[str, list[str]] = {}
    for rel in mjs_rels:
        name_to_rels.setdefault(Path(rel).name, []).append(rel)
    if not name_to_rels:
        return {
            "totalMjsScanned": 0,
            "liveReachableCount": 0,
            "provablyZeroRefCount": 0,
            "provablyZeroRefFiles": [],
            "runtimeOrphanedCount": 0,
            "runtimeOrphanedFiles": [],
        }

    # Single-pass regex index over the corpus avoids O(|corpus| * |mjs|) scans.
    mjs_name_re = re.compile(
        "|".join(re.escape(name) for name in sorted(name_to_rels, key=len, reverse=True))
    )
    mentions_by_file: dict[str, set[str]] = {}
    referrers_by_name: dict[str, list[str]] = {name: [] for name in name_to_rels}
    for cref, content in corpus.items():
        if ".mjs" not in content:
            continue
        matched = set(mjs_name_re.findall(content))
        if not matched:
            continue
        mentions_by_file[cref] = matched
        for name in matched:
            referrers_by_name[name].append(cref)

    # Compute transitive live reachability from non-.mjs runtime entrypoints
    # (HTML, Python servers/gateways, and ui_frontend TS/TSX).
    live_reachable: set[str] = set()
    queue: list[str] = []
    for cref, matched in mentions_by_file.items():
        if cref in mjs_set or _classify_ref_path(cref) != "runtime":
            continue
        for name in matched:
            for target_rel in name_to_rels[name]:
                if target_rel not in live_reachable:
                    live_reachable.add(target_rel)
                    queue.append(target_rel)

    while queue:
        current = queue.pop()
        for name in mentions_by_file.get(current, ()):
            for target_rel in name_to_rels[name]:
                if target_rel != current and target_rel not in live_reachable:
                    live_reachable.add(target_rel)
                    queue.append(target_rel)

    blocking_categories = ("runtime", "tests", "scripts", "ci", "architecture", "other")
    provably_zero_ref: list[dict[str, Any]] = []
    runtime_orphaned: list[dict[str, Any]] = []

    for rel in mjs_rels:
        name = Path(rel).name
        loc = len(corpus.get(rel, "").splitlines())
        refs_by_cat: dict[str, list[str]] = {}
        for cref in referrers_by_name.get(name, ()):
            if cref == rel:
                continue
            cat = _classify_ref_path(cref)
            refs_by_cat.setdefault(cat, []).append(cref)

        strict_blockers = {
            cat: sorted(refs_by_cat[cat]) for cat in blocking_categories if cat in refs_by_cat
        }
        if not strict_blockers:
            provably_zero_ref.append({"path": rel, "loc": loc})
        if rel not in live_reachable:
            runtime_orphaned.append(
                {
                    "path": rel,
                    "loc": loc,
                    "blockers": strict_blockers,
                }
            )

    return {
        "totalMjsScanned": len(mjs_files),
        "liveReachableCount": len(live_reachable),
        "provablyZeroRefCount": len(provably_zero_ref),
        "provablyZeroRefFiles": provably_zero_ref,
        "runtimeOrphanedCount": len(runtime_orphaned),
        "runtimeOrphanedFiles": runtime_orphaned,
    }


def audit_unreferenced_css_selectors(
    repo_root: Path,
    corpus: dict[str, str],
    *,
    sample_limit: int = 50,
) -> dict[str, Any]:
    """Find CSS class selectors in `app/research_web/ui/*.css` unreferenced in UI/web code."""
    ui_dir = repo_root / "app/research_web/ui"
    if not ui_dir.is_dir():
        return {
            "cssFilesScanned": 0,
            "totalUniqueClasses": 0,
            "unreferencedClassCount": 0,
            "unreferencedByFile": {},
            "unreferencedSample": [],
        }

    # Build searchable haystack from all non-CSS code/HTML under `app/research_web/`.
    haystack_parts: list[str] = []
    for rel, content in corpus.items():
        if not rel.startswith("app/research_web/"):
            continue
        if rel.endswith(".css"):
            continue
        haystack_parts.append(content)
    haystack = "\n".join(haystack_parts)

    css_files = sorted(
        p for p in ui_dir.rglob("*.css") if not any(part in _SKIP_DIRS for part in p.parts)
    )
    all_classes: dict[str, list[str]] = {}
    for css_path in css_files:
        rel = css_path.relative_to(repo_root).as_posix()
        raw = corpus.get(rel, "")
        cleaned = _CSS_COMMENT_RE.sub("", raw)
        # Only inspect selector text outside declaration blocks `{ ... }`.
        selector_chunks = re.sub(r"\{[^{}]*\}", " ", cleaned)
        for cls_name in set(_CSS_CLASS_SELECTOR_RE.findall(selector_chunks)):
            # Skip numeric-looking decimals or file extensions captured inside url(...)
            if cls_name in {"css", "svg", "png", "jpg", "jpeg", "woff", "woff2", "ttf", "eot"}:
                continue
            all_classes.setdefault(cls_name, []).append(rel)

    unreferenced_by_file: dict[str, int] = {}
    unreferenced_entries: list[dict[str, Any]] = []
    for cls_name in sorted(all_classes):
        if cls_name not in haystack:
            files = sorted(all_classes[cls_name])
            for f in files:
                unreferenced_by_file[f] = unreferenced_by_file.get(f, 0) + 1
            unreferenced_entries.append({"selector": f".{cls_name}", "files": files})

    return {
        "cssFilesScanned": len(css_files),
        "totalUniqueClasses": len(all_classes),
        "unreferencedClassCount": len(unreferenced_entries),
        "unreferencedByFile": dict(sorted(unreferenced_by_file.items())),
        "unreferencedSample": unreferenced_entries[:sample_limit],
    }


def run_legacy_sunset_guard(repo_root: Path) -> dict[str, Any]:
    """Run all static sunset & dead-config checks against `repo_root`."""
    root = repo_root.resolve()
    core_guard = audit_legacy_core_imports(root)
    corpus = _collect_repo_corpus(root)
    env_audit = audit_ghost_env_flags(corpus)
    mjs_audit = audit_legacy_ui_mjs(root, corpus)
    css_audit = audit_unreferenced_css_selectors(root, corpus)

    passed = core_guard["violationCount"] == 0
    return {
        "schemaVersion": 1,
        "repoRoot": str(root),
        "passed": passed,
        "legacyCoreImportGuard": core_guard,
        "ghostEnvAudit": env_audit,
        "legacyUiMjsAudit": mjs_audit,
        "unreferencedCssAudit": css_audit,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("."), help="Repository root path")
    parser.add_argument("--json", action="store_true", help="Emit JSON output to stdout")
    parser.add_argument(
        "--fail-on-zero-ref-mjs",
        action="store_true",
        help="Also exit non-zero if provably 0-ref legacy .mjs files exist.",
    )
    args = parser.parse_args(argv)

    try:
        report = run_legacy_sunset_guard(args.project)
    except (OSError, ValueError) as exc:
        log.error("legacy_sunset_guard_failed error=%s", exc)
        sys.stderr.write(f"legacy_sunset_guard_failed: {exc}\n")
        return 2

    failed = not report["passed"]
    if args.fail_on_zero_ref_mjs and report["legacyUiMjsAudit"]["provablyZeroRefCount"] > 0:
        failed = True
        report["passed"] = False

    if args.json:
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    else:
        core_info = report["legacyCoreImportGuard"]
        env_info = report["ghostEnvAudit"]
        mjs_info = report["legacyUiMjsAudit"]
        css_info = report["unreferencedCssAudit"]
        sys.stdout.write(
            f"Legacy sunset guard: {'PASS' if not failed else 'FAIL'}\n"
            f"  app/research_web scanned={core_info['filesScanned']} "
            f"legacy_core_violations={core_info['violationCount']}\n"
            f"  ghost_env_flags={env_info['ghostEnvFlagCount']} "
            f"undocumented_runtime_env={env_info['undocumentedRuntimeEnvCount']}\n"
            f"  ui_mjs_total={mjs_info['totalMjsScanned']} "
            f"provably_zero_ref={mjs_info['provablyZeroRefCount']} "
            f"runtime_orphaned={mjs_info['runtimeOrphanedCount']}\n"
            f"  ui_css_classes={css_info['totalUniqueClasses']} "
            f"unreferenced_css_classes={css_info['unreferencedClassCount']}\n"
        )
        for v in core_info["violations"]:
            sys.stdout.write(f"  [VIOLATION] {v['message']}\n")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
