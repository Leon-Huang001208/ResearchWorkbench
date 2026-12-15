"""Automated documentation health, index coverage, and size-ratchet checker (Phase 7 Batch 4F).

Pure standard-library utility complementing `scripts/check_documentation_governance.mjs`:
- Audits root `docs/*.md` coverage in `docs/README.md`.
- Enforces byte-size ratchet ceilings on core onboarding documents so append-only
  bloat cannot grow silently.
- Summarizes Markdown classification distribution under `docs/documentation-governance.json`.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Ratchet byte ceilings for core onboarding docs (current baseline + small safety buffer).
# These ceilings should only shrink as historical logs are archived.
CORE_DOC_BYTE_CEILINGS: dict[str, int] = {
    "AGENTS.md": 24_000,
    "UI_STANDARDS.md": 48_000,
    "docs/ARCHITECTURE.md": 100_000,
    "docs/DEVELOPMENT_MAP.md": 190_000,
    "docs/AGENT_WORKFLOW.md": 135_000,
    "docs/actions-budget.md": 135_000,
}

_MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def _classify_path(rel_path: str, rules: list[dict[str, Any]]) -> str:
    for rule in rules:
        exact = rule.get("exact")
        if exact and rel_path == exact:
            return str(rule["status"])
        prefix = rule.get("prefix")
        if prefix and rel_path.startswith(prefix):
            return str(rule["status"])
    return "unclassified"


def audit_doc_health(
    repo_root: Path,
    *,
    ceilings: dict[str, int] | None = None,
) -> dict[str, Any]:
    """Inspect doc governance classification, root index coverage, and core doc size ceilings."""
    root = repo_root.resolve()
    gov_path = root / "docs/documentation-governance.json"
    gov = json.loads(gov_path.read_text(encoding="utf-8")) if gov_path.is_file() else {}
    rules = gov.get("rules", []) if isinstance(gov, dict) else []

    # 1. Classification distribution across docs/**/*.md
    counts_by_status: dict[str, int] = {}
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        for md in sorted(docs_dir.rglob("*.md")):
            rel = md.relative_to(root).as_posix()
            status = _classify_path(rel, rules)
            counts_by_status[status] = counts_by_status.get(status, 0) + 1

    # 2. Root docs/*.md link coverage in docs/README.md
    readme_path = docs_dir / "README.md"
    linked_names: set[str] = set()
    if readme_path.is_file():
        readme_text = readme_path.read_text(encoding="utf-8")
        for target in _MD_LINK_RE.findall(readme_text):
            cleaned = target.split("#", 1)[0].strip()
            if cleaned and not cleaned.startswith(("http://", "https://", "mailto:")):
                linked_names.add(Path(cleaned).name)
    root_docs = (
        sorted(p.name for p in docs_dir.glob("*.md") if p.name != "README.md")
        if docs_dir.is_dir()
        else []
    )
    unindexed_root_docs = [name for name in root_docs if name not in linked_names]

    # 3. Core doc byte-size ratchet check
    active_ceilings = ceilings if ceilings is not None else CORE_DOC_BYTE_CEILINGS
    core_docs: dict[str, dict[str, int]] = {}
    violations: list[dict[str, Any]] = []
    for rel, limit in active_ceilings.items():
        p = root / rel
        if not p.is_file():
            continue
        size = p.stat().st_size
        core_docs[rel] = {"bytes": size, "ceiling": limit}
        if size > limit:
            violations.append(
                {
                    "code": "core_doc_ceiling_exceeded",
                    "path": rel,
                    "bytes": size,
                    "ceiling": limit,
                    "message": (
                        f"`{rel}` ({size} B) exceeds ratchet ceiling ({limit} B); "
                        "archive dated history instead of appending."
                    ),
                }
            )

    return {
        "schemaVersion": 1,
        "repoRoot": str(root),
        "docsClassification": dict(sorted(counts_by_status.items())),
        "rootDocsTotal": len(root_docs),
        "rootDocsIndexed": len(root_docs) - len(unindexed_root_docs),
        "rootDocsUnindexedCount": len(unindexed_root_docs),
        "rootDocsUnindexedSample": unindexed_root_docs[:20],
        "coreDocs": core_docs,
        "violations": violations,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("."))
    parser.add_argument(
        "--enforce-ratchet",
        action="store_true",
        help="Exit non-zero if any core onboarding doc exceeds its byte ceiling.",
    )
    args = parser.parse_args(argv)

    try:
        report = audit_doc_health(args.project)
    except (OSError, ValueError) as exc:
        log.error("doc_health_audit_failed error=%s", exc)
        sys.stderr.write(f"doc_health_audit_failed: {exc}\n")
        return 2

    sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    if args.enforce_ratchet and report["violations"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
