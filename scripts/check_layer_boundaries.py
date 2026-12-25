"""AST-based architectural layer & dependency boundary gate (Phase 7 Batch 4A).

Pure standard-library checker enforcing `docs/architecture/research-web/layer-boundaries.json`:
- Hard-deny rules: zero violations permitted (fails immediately on any import).
- Ratchet rules: exact per-file import ceilings for quarantined legacy debt (fails on
  any new file or increased import count).
"""

from __future__ import annotations

import argparse
import ast
import json
import logging
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_CONTRACT_REL = Path("docs/architecture/research-web/layer-boundaries.json")


def _module_from_relpath(rel_path: str) -> str:
    parts = list(Path(rel_path).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _resolve_relative_import(current_module: str, level: int, module: str | None) -> str:
    if level <= 0:
        return module or ""
    pkg_parts = [p for p in current_module.split(".") if p]
    # `current_module` is already the enclosing package path.
    up = level - 1
    base = pkg_parts[: max(0, len(pkg_parts) - up)] if pkg_parts else []
    if module:
        return ".".join([*base, module])
    return ".".join(base)


def extract_imports(py_path: Path, rel_path: str) -> list[tuple[int, tuple[str, ...]]]:
    """Return `(lineno, candidate_modules)` per static import or literal `import_module` call."""
    source = py_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=rel_path)
    is_init = py_path.name == "__init__.py"
    current_mod = _module_from_relpath(rel_path)
    pkg_mod = current_mod if is_init else ".".join(current_mod.split(".")[:-1])

    found: list[tuple[int, tuple[str, ...]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((node.lineno, (alias.name,)))
        elif isinstance(node, ast.ImportFrom):
            candidates: list[str] = []
            if node.level > 0:
                target = _resolve_relative_import(pkg_mod, node.level, node.module)
                if target:
                    candidates.append(target)
                    for alias in node.names:
                        if alias.name != "*":
                            candidates.append(f"{target}.{alias.name}")
            elif node.module:
                candidates.append(node.module)
                for alias in node.names:
                    if alias.name != "*":
                        candidates.append(f"{node.module}.{alias.name}")
            if candidates:
                found.append((node.lineno, tuple(candidates)))
        elif isinstance(node, ast.Call):
            func = node.func
            is_import_module = (
                isinstance(func, ast.Attribute) and func.attr == "import_module"
            ) or (isinstance(func, ast.Name) and func.id == "import_module")
            if is_import_module:
                name_node: ast.expr | None = node.args[0] if node.args else None
                pkg_node: ast.expr | None = node.args[1] if len(node.args) > 1 else None
                for kw in node.keywords:
                    if kw.arg == "name" and name_node is None:
                        name_node = kw.value
                    elif kw.arg == "package" and pkg_node is None:
                        pkg_node = kw.value
                if isinstance(name_node, ast.Constant) and isinstance(name_node.value, str):
                    raw_target = name_node.value
                    if raw_target.startswith("."):
                        dots = len(raw_target) - len(raw_target.lstrip("."))
                        remainder = raw_target[dots:] or None
                        base_pkg = (
                            pkg_node.value
                            if isinstance(pkg_node, ast.Constant)
                            and isinstance(pkg_node.value, str)
                            else pkg_mod
                        )
                        resolved = _resolve_relative_import(base_pkg, dots, remainder)
                        if resolved:
                            found.append((node.lineno, (resolved,)))
                    elif raw_target:
                        found.append((node.lineno, (raw_target,)))
    return found


def _matches_target(imported: str, forbidden: str) -> bool:
    return imported == forbidden or imported.startswith(f"{forbidden}.")


def _iter_rule_files(project_root: Path, rule: dict[str, Any]) -> list[tuple[Path, str]]:
    excluded_files = {str(p).rstrip("/") for p in rule.get("excludedFiles", [])}
    excluded_prefixes = tuple(
        str(p).rstrip("/") + "/" for p in rule.get("excludedPrefixes", []) if str(p).strip()
    )

    def _is_excluded(rel: str) -> bool:
        return rel in excluded_files or any(rel.startswith(pref) for pref in excluded_prefixes)

    matched: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for rel_file in rule.get("sourceFiles", []):
        candidate = project_root / rel_file
        if candidate.is_file():
            rel = candidate.relative_to(project_root).as_posix()
            if rel not in seen and not _is_excluded(rel):
                seen.add(rel)
                matched.append((candidate, rel))
    for prefix in rule.get("sourcePrefixes", []):
        base = project_root / prefix
        if not base.is_dir():
            continue
        for candidate in sorted(base.rglob("*.py")):
            if "__pycache__" in candidate.parts:
                continue
            rel = candidate.relative_to(project_root).as_posix()
            if rel not in seen and not _is_excluded(rel):
                seen.add(rel)
                matched.append((candidate, rel))
    return matched


def check_layer_boundaries(
    project_root: Path,
    *,
    contract_path: Path | None = None,
) -> dict[str, Any]:
    """Run all hard-deny and ratchet layer rules against `project_root`."""
    root = project_root.resolve()
    contract_file = contract_path.resolve() if contract_path else (root / DEFAULT_CONTRACT_REL)
    contract = json.loads(contract_file.read_text(encoding="utf-8"))

    violations: list[dict[str, Any]] = []
    rule_summaries: list[dict[str, Any]] = []
    scanned_files: set[str] = set()
    import_cache: dict[str, list[tuple[int, tuple[str, ...]]]] = {}

    for rule in contract.get("rules", []):
        rule_id = str(rule["id"])
        kind = str(rule["kind"])
        forbidden_targets = [str(t) for t in rule.get("forbiddenTargets", [])]
        allowlist: dict[str, int] = {
            str(k): int(v) for k, v in (rule.get("allowlist") or {}).items()
        }

        rule_files = _iter_rule_files(root, rule)
        rule_hits: dict[str, list[tuple[int, str]]] = {}

        for py_path, rel in rule_files:
            scanned_files.add(rel)
            if rel not in import_cache:
                try:
                    import_cache[rel] = extract_imports(py_path, rel)
                except SyntaxError as exc:
                    violations.append(
                        {
                            "rule": rule_id,
                            "kind": "syntax_error",
                            "path": rel,
                            "line": exc.lineno or 1,
                            "message": f"Failed to parse Python AST: {exc.msg}",
                        }
                    )
                    continue
            for lineno, candidates in import_cache[rel]:
                matched_target = next(
                    (
                        cand
                        for cand in candidates
                        if any(_matches_target(cand, forbid) for forbid in forbidden_targets)
                    ),
                    None,
                )
                if matched_target is not None:
                    rule_hits.setdefault(rel, []).append((lineno, matched_target))

        total_hits = sum(len(items) for items in rule_hits.values())
        rule_summaries.append(
            {
                "id": rule_id,
                "kind": kind,
                "filesChecked": len(rule_files),
                "matchingFiles": len(rule_hits),
                "matchingImports": total_hits,
            }
        )

        if kind == "hard_deny":
            for rel, hits in sorted(rule_hits.items()):
                for lineno, target in hits:
                    violations.append(
                        {
                            "rule": rule_id,
                            "kind": kind,
                            "path": rel,
                            "line": lineno,
                            "target": target,
                            "message": (
                                f"Forbidden import `{target}` in `{rel}:{lineno}` "
                                f"violates `{rule_id}` ({rule.get('reason', '')})"
                            ),
                        }
                    )
        elif kind == "ratchet":
            for rel, hits in sorted(rule_hits.items()):
                ceiling = allowlist.get(rel)
                if ceiling is None:
                    for lineno, target in hits:
                        violations.append(
                            {
                                "rule": rule_id,
                                "kind": kind,
                                "path": rel,
                                "line": lineno,
                                "target": target,
                                "message": (
                                    f"Unallowlisted legacy/cross-layer import `{target}` in "
                                    f"`{rel}:{lineno}` violates ratchet `{rule_id}`."
                                ),
                            }
                        )
                elif len(hits) > ceiling:
                    violations.append(
                        {
                            "rule": rule_id,
                            "kind": kind,
                            "path": rel,
                            "line": hits[-1][0],
                            "target": hits[-1][1],
                            "count": len(hits),
                            "ceiling": ceiling,
                            "message": (
                                f"Import count ({len(hits)}) exceeds ratchet ceiling ({ceiling}) "
                                f"for `{rel}` under `{rule_id}`."
                            ),
                        }
                    )

        else:
            raise ValueError(f"Unsupported layer boundary rule kind: {kind!r} (rule={rule_id})")

    return {
        "schemaVersion": 1,
        "projectRoot": str(root),
        "contract": (
            str(contract_file.relative_to(root))
            if contract_file.is_relative_to(root)
            else str(contract_file)
        ),
        "filesScanned": len(scanned_files),
        "rules": rule_summaries,
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check architectural layer & dependency boundaries."
    )
    parser.add_argument("--project", default=".", help="Repository root directory")
    parser.add_argument("--contract", default=None, help="Optional path to layer-boundaries.json")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    try:
        report = check_layer_boundaries(
            Path(args.project),
            contract_path=Path(args.contract) if args.contract else None,
        )
    except (OSError, ValueError, KeyError) as exc:
        log.error("layer_boundary_check_failed error=%s", exc)
        sys.stderr.write(f"layer_boundary_check_failed: {exc}\n")
        return 2

    if args.json:
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(
            f"Layer boundary check: scanned={report['filesScanned']} "
            f"rules={len(report['rules'])} violations={len(report['violations'])}\n"
        )
        for item in report["violations"]:
            sys.stdout.write(f"  - [{item['rule']}] {item['message']}\n")
    return 1 if report["violations"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
