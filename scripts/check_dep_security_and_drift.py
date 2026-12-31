"""Offline dependency drift, lockfile integrity, and hygiene audit (Wave 6 Track I).

Pure Python standard-library CLI (zero pydantic, zero network calls) verifying:
1. `requirements/web.in` vs `requirements/web.lock` consistency:
   - Every direct requirement in `web.in` is locked in `web.lock`.
   - Every locked version satisfies its `web.in` PEP 440 specifier constraints.
   - Every entry in `web.lock` is strictly pinned (`==`) and hash-verified (`--hash=sha256:`).
   - Direct `# via -r requirements/web.in` provenance matches `web.in` (no stale direct pins).
2. Unpinned / unbounded package audit across `requirements/web.in`, `requirements/web.lock`,
   and `pyproject.toml`.
3. `package.json` vs `package-lock.json` integrity across the repository (root and
   `app/research_web/ui_frontend/`): lockfile presence, manifest drift, resolved version,
   subresource integrity (`sha512`/`sha256`), and disallowing floating/insecure specs.
4. Built-in offline minimum-version security floor check for critical Python packages.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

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
        "tests",
        "outputs",
    }
)

_PEP503_RE = re.compile(r"[-_.]+")
_REQ_LINE_RE = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[([^\]]+)\])?\s*([^;#]*?)(?:\s*;\s*(.+))?$"
)
_SPEC_CLAUSE_RE = re.compile(r"^(==|!=|>=|<=|~=|===|>|<)\s*(.+)$")
_VERSION_PART_RE = re.compile(r"^(\d+(?:\.\d+)*)(?:(a|b|rc|post|dev)(\d*))?", re.IGNORECASE)

# Offline minimum safe version floors for high-impact Python web/crypto dependencies.
OFFLINE_MIN_SAFE_VERSIONS: dict[str, tuple[str, str]] = {
    "cryptography": ("42.0.0", "Avoid legacy OpenSSL/PKCS12 CVEs in cryptography < 42"),
    "fastapi": ("0.100.0", "Require FastAPI >= 0.100 / Pydantic v2 security baseline"),
    "pillow": ("10.2.0", "Avoid Pillow < 10.2 image decoder vulnerabilities"),
    "requests": ("2.31.0", "Avoid Proxy-Authorization leak in requests < 2.31"),
    "urllib3": ("1.26.19", "Avoid redirect header/cookie leak CVEs in urllib3 < 1.26.19"),
}

_UNSAFE_NPM_SPEC_RE = re.compile(r"^(?:\*|latest|next|canary|http://|git\+|github:)", re.IGNORECASE)


def normalize_pkg_name(name: str) -> str:
    """Normalize a Python distribution name per PEP 503."""
    return _PEP503_RE.sub("-", name.strip()).lower()


def _parse_version_tuple(raw: str) -> tuple[tuple[int, ...], int, int]:
    """Parse a PEP 440-like version into a comparable `(release_tuple, stage_rank, stage_num)`."""
    cleaned = raw.strip().lstrip("vV")
    # Strip epoch and local suffix for comparison.
    if "!" in cleaned:
        cleaned = cleaned.split("!", 1)[1]
    cleaned = cleaned.split("+", 1)[0]
    m = _VERSION_PART_RE.match(cleaned)
    if not m:
        return ((0,), 0, 0)
    release = tuple(int(part) for part in m.group(1).split("."))
    stage = (m.group(2) or "").lower()
    stage_num = int(m.group(3)) if m.group(3) else 0
    stage_ranks = {"dev": -4, "a": -3, "b": -2, "rc": -1, "": 0, "post": 1}
    return (release, stage_ranks.get(stage, 0), stage_num)


def _pad_release(a: tuple[int, ...], b: tuple[int, ...]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)), b + (0,) * (n - len(b))


def compare_versions(v1: str, v2: str) -> int:
    """Return -1 if v1 < v2, 0 if equal, 1 if v1 > v2."""
    r1, s1, n1 = _parse_version_tuple(v1)
    r2, s2, n2 = _parse_version_tuple(v2)
    p1, p2 = _pad_release(r1, r2)
    t1 = (p1, s1, n1)
    t2 = (p2, s2, n2)
    if t1 < t2:
        return -1
    if t1 > t2:
        return 1
    return 0


def version_satisfies_spec(version: str, specifier: str) -> bool:
    """Evaluate a comma-separated PEP 440 specifier set against `version`."""
    spec = specifier.strip()
    if not spec:
        return True
    for raw_clause in spec.split(","):
        clause = raw_clause.strip()
        if not clause:
            continue
        m = _SPEC_CLAUSE_RE.match(clause)
        if not m:
            return False
        op, target = m.group(1), m.group(2).strip()
        if op == "==" and target.endswith(".*"):
            prefix = target[:-2]
            if not (version == prefix or version.startswith(prefix + ".")):
                return False
            continue
        cmp_val = compare_versions(version, target)
        if op in ("==", "===") and cmp_val != 0:
            return False
        if op == "!=" and cmp_val == 0:
            return False
        if op == ">=" and cmp_val < 0:
            return False
        if op == "<=" and cmp_val > 0:
            return False
        if op == ">" and cmp_val <= 0:
            return False
        if op == "<" and cmp_val >= 0:
            return False
        if op == "~=":
            # Compatible release: >= target and == prefix.*
            if cmp_val < 0:
                return False
            parts = target.split(".")
            if len(parts) >= 2:
                upper_parts = [int(p) for p in parts[:-1]]
                upper_parts[-1] += 1
                upper = ".".join(str(p) for p in upper_parts)
                if compare_versions(version, upper) >= 0:
                    return False
    return True


def parse_requirements_in(path: Path) -> list[dict[str, Any]]:
    """Parse `requirements/web.in` into normalized direct requirement entries."""
    entries: list[dict[str, Any]] = []
    if not path.is_file():
        return entries
    for lineno, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "--")):
            continue
        m = _REQ_LINE_RE.match(line)
        if not m:
            entries.append(
                {
                    "line": lineno,
                    "raw": line,
                    "name": "",
                    "specifier": "",
                    "marker": "",
                    "parseError": True,
                }
            )
            continue
        entries.append(
            {
                "line": lineno,
                "raw": line,
                "name": normalize_pkg_name(m.group(1)),
                "extras": m.group(2) or "",
                "specifier": (m.group(3) or "").strip(),
                "marker": (m.group(4) or "").strip(),
                "parseError": False,
            }
        )
    return entries


def parse_requirements_lock(path: Path) -> list[dict[str, Any]]:
    """Parse a uv/pip-compile hash-pinned `requirements/web.lock` file."""
    entries: list[dict[str, Any]] = []
    if not path.is_file():
        return entries

    lines = path.read_text(encoding="utf-8").splitlines()
    current: dict[str, Any] | None = None
    in_via = False

    def _flush() -> None:
        nonlocal current, in_via
        if current is not None:
            entries.append(current)
            current = None
        in_via = False

    for lineno, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            if current is not None:
                comment_body = stripped.lstrip("#").strip()
                if comment_body.startswith("via "):
                    via_val = comment_body[4:].strip()
                    if via_val:
                        current["via"].append(via_val)
                    in_via = False
                elif comment_body == "via":
                    in_via = True
                elif in_via and comment_body:
                    current["via"].append(comment_body)
            continue

        if stripped.startswith("--hash="):
            if current is not None:
                token = stripped.rstrip("\\").strip()
                current["hashes"].append(token.split("=", 1)[1])
            continue

        if stripped.startswith(("-", "--")):
            continue

        # New requirement line.
        _flush()
        body = stripped.rstrip("\\").strip()
        if " @" in body or body.startswith(("http://", "https://", "git+")):
            current = {
                "line": lineno,
                "raw": body,
                "name": normalize_pkg_name(body.split("@", 1)[0].strip()) if "@" in body else "",
                "version": "",
                "pinned": False,
                "directUrl": True,
                "insecureUrl": "http://" in body.lower(),
                "marker": "",
                "hashes": [],
                "via": [],
            }
            continue

        m = _REQ_LINE_RE.match(body)
        if not m:
            current = {
                "line": lineno,
                "raw": body,
                "name": "",
                "version": "",
                "pinned": False,
                "directUrl": False,
                "insecureUrl": False,
                "marker": "",
                "hashes": [],
                "via": [],
            }
            continue

        name = normalize_pkg_name(m.group(1))
        spec = (m.group(3) or "").strip()
        marker = (m.group(4) or "").strip()
        pinned = spec.startswith("==") and "," not in spec and "*" not in spec
        version = spec[2:].strip() if pinned else ""
        current = {
            "line": lineno,
            "raw": body,
            "name": name,
            "specifier": spec,
            "version": version,
            "pinned": pinned,
            "directUrl": False,
            "insecureUrl": False,
            "marker": marker,
            "hashes": [],
            "via": [],
        }

    _flush()
    return entries


def audit_python_requirements(repo_root: Path) -> dict[str, Any]:
    """Audit `requirements/web.in`, `requirements/web.lock`, and `pyproject.toml`."""
    web_in_path = repo_root / "requirements/web.in"
    web_lock_path = repo_root / "requirements/web.lock"
    pyproject_path = repo_root / "pyproject.toml"

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if not web_in_path.is_file():
        issues.append({"code": "missing_web_in", "message": "requirements/web.in not found"})
    if not web_lock_path.is_file():
        issues.append({"code": "missing_web_lock", "message": "requirements/web.lock not found"})

    in_entries = parse_requirements_in(web_in_path)
    lock_entries = parse_requirements_lock(web_lock_path)

    lock_by_name: dict[str, list[dict[str, Any]]] = {}
    for entry in lock_entries:
        if entry["name"]:
            lock_by_name.setdefault(entry["name"], []).append(entry)

    # 1. Check every `requirements/web.lock` entry is strictly pinned & hashed.
    unpinned_lock: list[str] = []
    missing_hashes: list[str] = []
    insecure_urls: list[str] = []
    offline_advisories: list[dict[str, Any]] = []

    for entry in lock_entries:
        pkg = entry["name"] or f"<line:{entry['line']}>"
        if not entry["pinned"]:
            unpinned_lock.append(pkg)
            issues.append(
                {
                    "code": "unpinned_lock_entry",
                    "package": pkg,
                    "line": entry["line"],
                    "message": f"requirements/web.lock line {entry['line']} is not strictly pinned with ==.",
                }
            )
        if not entry["hashes"]:
            missing_hashes.append(pkg)
            issues.append(
                {
                    "code": "missing_lock_hash",
                    "package": pkg,
                    "line": entry["line"],
                    "message": f"requirements/web.lock entry `{pkg}` has no --hash=sha256 digest.",
                }
            )
        if entry.get("insecureUrl"):
            insecure_urls.append(pkg)
            issues.append(
                {
                    "code": "insecure_http_url",
                    "package": pkg,
                    "line": entry["line"],
                    "message": f"requirements/web.lock entry `{pkg}` references an insecure http:// URL.",
                }
            )
        if entry["pinned"] and entry["name"] in OFFLINE_MIN_SAFE_VERSIONS:
            min_ver, reason = OFFLINE_MIN_SAFE_VERSIONS[entry["name"]]
            if compare_versions(entry["version"], min_ver) < 0:
                finding = {
                    "code": "offline_security_floor",
                    "package": entry["name"],
                    "lockedVersion": entry["version"],
                    "minSafeVersion": min_ver,
                    "message": f"{entry['name']}=={entry['version']} < {min_ver}: {reason}",
                }
                offline_advisories.append(finding)
                issues.append(finding)

    # 2. Check `requirements/web.in` -> `requirements/web.lock` consistency.
    in_names: set[str] = set()
    unbounded_web_in: list[str] = []
    range_pinned_web_in: list[str] = []
    missing_in_lock: list[str] = []
    specifier_mismatches: list[dict[str, Any]] = []

    for entry in in_entries:
        if entry.get("parseError"):
            issues.append(
                {
                    "code": "web_in_parse_error",
                    "line": entry["line"],
                    "message": f"Could not parse requirements/web.in line {entry['line']}: {entry['raw']}",
                }
            )
            continue
        pkg = entry["name"]
        spec = entry["specifier"]
        in_names.add(pkg)
        if not spec:
            unbounded_web_in.append(pkg)
            issues.append(
                {
                    "code": "unbounded_web_in_spec",
                    "package": pkg,
                    "line": entry["line"],
                    "message": f"Direct requirement `{pkg}` in requirements/web.in has no version bound.",
                }
            )
        elif not spec.startswith("=="):
            range_pinned_web_in.append(pkg)

        locked_list = lock_by_name.get(pkg, [])
        if not locked_list:
            missing_in_lock.append(pkg)
            issues.append(
                {
                    "code": "missing_in_web_lock",
                    "package": pkg,
                    "message": f"Direct requirement `{pkg}` from requirements/web.in is missing in requirements/web.lock.",
                }
            )
            continue

        for locked in locked_list:
            if locked["pinned"] and spec and not version_satisfies_spec(locked["version"], spec):
                mismatch = {
                    "code": "web_lock_specifier_mismatch",
                    "package": pkg,
                    "requiredSpec": spec,
                    "lockedVersion": locked["version"],
                    "message": (
                        f"Locked `{pkg}=={locked['version']}` does not satisfy "
                        f"requirements/web.in constraint `{spec}`."
                    ),
                }
                specifier_mismatches.append(mismatch)
                issues.append(mismatch)

    # 3. Check `# via -r requirements/web.in` provenance in lockfile for stale direct pins.
    orphaned_direct_via: list[str] = []
    for entry in lock_entries:
        via_web_in = any("requirements/web.in" in v for v in entry["via"])
        if via_web_in and entry["name"] and entry["name"] not in in_names:
            orphaned_direct_via.append(entry["name"])
            issues.append(
                {
                    "code": "orphaned_direct_via_in_lock",
                    "package": entry["name"],
                    "message": (
                        f"requirements/web.lock marks `{entry['name']}` as via requirements/web.in, "
                        "but it is no longer listed in requirements/web.in."
                    ),
                }
            )

    # 4. Advisory check on pyproject.toml unbounded deps.
    pyproject_unbounded: list[str] = []
    if pyproject_path.is_file():
        try:
            data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
            for item in data.get("project", {}).get("dependencies", []):
                if not isinstance(item, str):
                    continue
                m = _REQ_LINE_RE.match(item.strip())
                if m and not (m.group(3) or "").strip():
                    pkg = normalize_pkg_name(m.group(1))
                    pyproject_unbounded.append(pkg)
                    warnings.append(
                        {
                            "code": "unbounded_pyproject_dep",
                            "package": pkg,
                            "message": f"pyproject.toml dependency `{pkg}` has no version specifier.",
                        }
                    )
        except (OSError, tomllib.TOMLDecodeError) as exc:
            issues.append(
                {
                    "code": "pyproject_parse_error",
                    "message": f"Failed to parse pyproject.toml: {exc}",
                }
            )

    return {
        "webInCount": len(in_entries),
        "webLockCount": len(lock_entries),
        "missingInLock": sorted(missing_in_lock),
        "specifierMismatches": specifier_mismatches,
        "unpinnedInLock": sorted(unpinned_lock),
        "missingHashesInLock": sorted(missing_hashes),
        "orphanedDirectViaInLock": sorted(orphaned_direct_via),
        "unboundedWebIn": sorted(unbounded_web_in),
        "rangePinnedWebInCount": len(range_pinned_web_in),
        "pyprojectUnbounded": sorted(pyproject_unbounded),
        "insecureUrlsInLock": sorted(insecure_urls),
        "offlineAdvisoryFindings": offline_advisories,
        "issues": issues,
        "warnings": warnings,
    }


def _discover_package_manifests(repo_root: Path) -> list[Path]:
    manifests: list[Path] = []
    workspace_roots: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo_root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
        if "package.json" in filenames:
            pkg_path = Path(dirpath) / "package.json"
            # Skip child manifests inside an already-discovered npm workspaces root
            # (they share the workspace root's package-lock.json).
            if any(pkg_path.parent.is_relative_to(ws_root) for ws_root in workspace_roots):
                continue
            manifests.append(pkg_path)
            try:
                meta = json.loads(pkg_path.read_text(encoding="utf-8"))
                if isinstance(meta, dict) and meta.get("workspaces"):
                    workspace_roots.append(pkg_path.parent)
            except (OSError, json.JSONDecodeError):
                pass
    return sorted(manifests)


def audit_node_lockfiles(repo_root: Path) -> dict[str, Any]:
    """Audit every `package.json` and its companion `package-lock.json` offline."""
    manifests = _discover_package_manifests(repo_root)
    results: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    for pkg_path in manifests:
        rel_pkg = pkg_path.relative_to(repo_root).as_posix()
        lock_path = pkg_path.with_name("package-lock.json")
        rel_lock = lock_path.relative_to(repo_root).as_posix()

        try:
            pkg_data = json.loads(pkg_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            issues.append(
                {
                    "code": "package_json_parse_error",
                    "path": rel_pkg,
                    "message": f"Failed to parse {rel_pkg}: {exc}",
                }
            )
            continue

        deps = pkg_data.get("dependencies") or {}
        dev_deps = pkg_data.get("devDependencies") or {}
        all_declared = {**deps, **dev_deps}

        unsafe_specs: list[str] = []
        for dep_name, dep_spec in sorted(all_declared.items()):
            spec_str = str(dep_spec).strip()
            if not spec_str or _UNSAFE_NPM_SPEC_RE.match(spec_str):
                unsafe_specs.append(f"{dep_name}@{spec_str}")
                issues.append(
                    {
                        "code": "unsafe_npm_spec",
                        "path": rel_pkg,
                        "package": dep_name,
                        "spec": spec_str,
                        "message": f"{rel_pkg}: dependency `{dep_name}` uses unsafe/floating spec `{spec_str}`.",
                    }
                )

        if not lock_path.is_file():
            issues.append(
                {
                    "code": "missing_package_lock",
                    "path": rel_pkg,
                    "message": f"Missing companion lockfile {rel_lock} for {rel_pkg}.",
                }
            )
            results.append(
                {
                    "packageJson": rel_pkg,
                    "packageLock": rel_lock,
                    "lockfilePresent": False,
                    "declaredDepCount": len(all_declared),
                    "lockedPackageCount": 0,
                }
            )
            continue

        try:
            lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            issues.append(
                {
                    "code": "package_lock_parse_error",
                    "path": rel_lock,
                    "message": f"Failed to parse {rel_lock}: {exc}",
                }
            )
            continue

        lock_version = lock_data.get("lockfileVersion")
        if not isinstance(lock_version, int) or lock_version < 2:
            issues.append(
                {
                    "code": "unsupported_lockfile_version",
                    "path": rel_lock,
                    "message": f"{rel_lock}: expected lockfileVersion >= 2, got {lock_version!r}.",
                }
            )

        packages = lock_data.get("packages") or {}
        root_entry = packages.get("") if isinstance(packages, dict) else None
        if not isinstance(root_entry, dict):
            issues.append(
                {
                    "code": "missing_lock_root_entry",
                    "path": rel_lock,
                    "message": f"{rel_lock}: missing root `packages['']` manifest snapshot.",
                }
            )
            root_entry = {}

        # Verify manifest <-> lockfile root drift for name, version, dependencies, devDependencies.
        for field_name in ("name", "version"):
            if pkg_data.get(field_name) != root_entry.get(field_name):
                issues.append(
                    {
                        "code": "manifest_lock_metadata_drift",
                        "path": rel_lock,
                        "field": field_name,
                        "message": (
                            f"{rel_lock}: root `{field_name}` ({root_entry.get(field_name)!r}) "
                            f"differs from {rel_pkg} ({pkg_data.get(field_name)!r})."
                        ),
                    }
                )
        for dep_section in ("dependencies", "devDependencies"):
            pkg_map = pkg_data.get(dep_section) or {}
            lock_map = root_entry.get(dep_section) or {}
            if pkg_map != lock_map:
                issues.append(
                    {
                        "code": "manifest_lock_deps_drift",
                        "path": rel_lock,
                        "section": dep_section,
                        "message": (f"{rel_lock}: root `{dep_section}` does not match {rel_pkg}."),
                    }
                )

        # Verify each declared dependency exists in `packages["node_modules/<name>"]`
        # and verify every non-root package entry has integrity & HTTPS resolved URL.
        for dep_name in sorted(all_declared):
            node_key = f"node_modules/{dep_name}"
            if node_key not in packages:
                issues.append(
                    {
                        "code": "missing_lock_package_entry",
                        "path": rel_lock,
                        "package": dep_name,
                        "message": f"{rel_lock}: declared dependency `{dep_name}` missing `{node_key}` entry.",
                    }
                )

        missing_integrity = 0
        insecure_resolved = 0
        locked_pkg_count = 0
        for pkg_key, meta in sorted(packages.items()):
            if pkg_key == "" or not isinstance(meta, dict):
                continue
            # Local npm workspace member entries (e.g. `apps/api`, `packages/backend`)
            # do not live under `node_modules/` and have no tarball integrity hash.
            if not pkg_key.startswith("node_modules/") and "/node_modules/" not in pkg_key:
                continue
            locked_pkg_count += 1
            if meta.get("link") or meta.get("inBundle"):
                continue
            resolved = str(meta.get("resolved") or "")
            integrity = str(meta.get("integrity") or "")
            if resolved.lower().startswith("http://"):
                insecure_resolved += 1
                issues.append(
                    {
                        "code": "insecure_lock_resolved_url",
                        "path": rel_lock,
                        "package": pkg_key,
                        "message": f"{rel_lock}: `{pkg_key}` resolved over insecure http://.",
                    }
                )
            if not integrity.startswith(("sha512-", "sha256-", "sha384-")):
                missing_integrity += 1
                issues.append(
                    {
                        "code": "missing_lock_integrity",
                        "path": rel_lock,
                        "package": pkg_key,
                        "message": f"{rel_lock}: `{pkg_key}` missing valid subresource integrity hash.",
                    }
                )

        results.append(
            {
                "packageJson": rel_pkg,
                "packageLock": rel_lock,
                "lockfilePresent": True,
                "lockfileVersion": lock_version,
                "declaredDepCount": len(all_declared),
                "lockedPackageCount": locked_pkg_count,
                "missingIntegrityCount": missing_integrity,
                "insecureResolvedCount": insecure_resolved,
                "unsafeSpecs": unsafe_specs,
            }
        )

    return {
        "manifestsAudited": len(results),
        "manifests": results,
        "issues": issues,
    }


def run_dep_security_and_drift_audit(repo_root: Path) -> dict[str, Any]:
    """Run full offline Python + Node dependency drift and lockfile integrity audit."""
    root = repo_root.resolve()
    py_report = audit_python_requirements(root)
    node_report = audit_node_lockfiles(root)
    all_issues = [*py_report["issues"], *node_report["issues"]]
    return {
        "schemaVersion": 1,
        "repoRoot": str(root),
        "offlineOnly": True,
        "passed": len(all_issues) == 0,
        "issueCount": len(all_issues),
        "pythonRequirements": py_report,
        "nodeLockfiles": node_report,
        "issues": all_issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path("."), help="Repository root path")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON report")
    args = parser.parse_args(argv)

    try:
        report = run_dep_security_and_drift_audit(args.project)
    except (OSError, ValueError) as exc:
        log.error("dep_security_drift_audit_failed error=%s", exc)
        sys.stderr.write(f"dep_security_drift_audit_failed: {exc}\n")
        return 2

    if args.json:
        sys.stdout.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    else:
        py_info = report["pythonRequirements"]
        node_info = report["nodeLockfiles"]
        sys.stdout.write(
            f"Offline dep security & drift audit: {'PASS' if report['passed'] else 'FAIL'}\n"
            f"  requirements/web.in={py_info['webInCount']} "
            f"requirements/web.lock={py_info['webLockCount']} "
            f"py_issues={len(py_info['issues'])}\n"
            f"  package.json manifests={node_info['manifestsAudited']} "
            f"node_issues={len(node_info['issues'])}\n"
        )
        for item in report["issues"]:
            sys.stdout.write(f"  [ISSUE] {item['code']}: {item['message']}\n")

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
