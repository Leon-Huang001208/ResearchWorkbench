"""Audit and refresh `scripts/ci_pytest_weights.json` from real JUnit XML durations.

Pure standard-library utility for Phase 7 Batch 4G:
- `--audit`: report how many `FULL_CI_SELECTORS` modules lack measured timing weights.
- `--junit <file_or_dir>`: aggregate per-module durations from JUnit XML reports and
  optionally `--write` updated weights into `scripts/ci_pytest_weights.json`.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts.select_ci_pytest_shard import DEFAULT_SECONDS, load_selectors

log = logging.getLogger(__name__)

WEIGHTS_REL = Path("scripts/ci_pytest_weights.json")


def load_weights_document(repo_root: Path) -> dict[str, Any]:
    """Load the raw `scripts/ci_pytest_weights.json` document."""
    path = repo_root / WEIGHTS_REL
    if not path.is_file():
        return {"seconds": {}}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return {"seconds": {}}
    return raw


def load_weights(repo_root: Path) -> dict[str, float]:
    """Return the `{selector: seconds}` mapping from `scripts/ci_pytest_weights.json`."""
    doc = load_weights_document(repo_root)
    seconds = doc.get("seconds")
    if not isinstance(seconds, dict):
        return {}
    return {str(k): float(v) for k, v in seconds.items() if isinstance(v, (int, float))}


def _module_from_testcase(elem: ET.Element, known_modules: set[str]) -> str | None:
    nodeid = elem.attrib.get("rwb_nodeid") or ""
    if "::" in nodeid:
        candidate = nodeid.split("::", 1)[0].strip()
        if candidate in known_modules:
            return candidate
    classname = elem.attrib.get("classname") or ""
    if classname:
        parts = classname.split(".")
        for end in range(len(parts), 0, -1):
            candidate = "/".join(parts[:end]) + ".py"
            if candidate in known_modules:
                return candidate
    return None


def parse_junit_durations(paths: list[Path], known_modules: set[str]) -> dict[str, float]:
    """Sum per-module testcase durations across one or more JUnit XML files or directories."""
    xml_files: list[Path] = []
    for p in paths:
        if p.is_dir():
            xml_files.extend(sorted(p.rglob("*.xml")))
        elif p.is_file():
            xml_files.append(p)

    totals: dict[str, float] = {}
    for xml_path in xml_files:
        try:
            tree = ET.parse(xml_path)
        except (OSError, ET.ParseError) as exc:
            log.warning("junit_parse_failed path=%s error=%s", xml_path, exc)
            continue
        root = tree.getroot()
        for tc in root.iter("testcase"):
            module = _module_from_testcase(tc, known_modules)
            if module is None:
                continue
            raw_time = tc.attrib.get("time")
            try:
                sec = float(raw_time) if raw_time is not None else 0.0
            except ValueError:
                continue
            if sec < 0.0:
                continue
            totals[module] = totals.get(module, 0.0) + sec
    return {k: round(v, 2) for k, v in sorted(totals.items())}


def audit_weights(repo_root: Path) -> dict[str, Any]:
    """Compute weight coverage statistics against `FULL_CI_SELECTORS`."""
    selectors = load_selectors(repo_root)
    weights = load_weights(repo_root)
    missing = [m for m in selectors if m not in weights]
    stale = [m for m in weights if m not in set(selectors)]
    return {
        "schemaVersion": 1,
        "totalSelectors": len(selectors),
        "weightedSelectors": len(selectors) - len(missing),
        "missingCount": len(missing),
        "missingRatio": round(len(missing) / len(selectors), 4) if selectors else 0.0,
        "staleCount": len(stale),
        "defaultFallbackSeconds": DEFAULT_SECONDS,
        "missingModulesSample": missing[:20],
    }


def merge_weights(
    existing: dict[str, float],
    measured: dict[str, float],
    *,
    min_seconds: float = 0.5,
) -> dict[str, float]:
    """Merge measured durations into existing weights without dropping unmeasured entries."""
    merged = dict(existing)
    for mod, sec in measured.items():
        merged[mod] = round(max(float(sec), min_seconds), 2)
    return dict(sorted(merged.items()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    parser.add_argument("--audit", action="store_true", help="Report weight coverage JSON")
    parser.add_argument(
        "--junit",
        type=Path,
        action="append",
        default=[],
        help="JUnit XML file or directory to aggregate",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="Write merged weights back to scripts/ci_pytest_weights.json",
    )
    args = parser.parse_args(argv)

    root = args.repo_root.resolve()
    if args.audit and not args.junit:
        print(json.dumps(audit_weights(root), indent=2, ensure_ascii=False))
        return 0

    selectors = set(load_selectors(root))
    existing = load_weights(root)
    measured = parse_junit_durations(args.junit, selectors)
    merged = merge_weights(existing, measured)

    if args.write and measured:
        target = root / WEIGHTS_REL
        doc = load_weights_document(root)
        doc["seconds"] = merged
        target.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    summary = {
        "measuredModules": len(measured),
        "totalWeightsAfterMerge": len(merged),
        "written": bool(args.write and measured),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
