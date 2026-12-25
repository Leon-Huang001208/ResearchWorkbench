#!/usr/bin/env python3
"""One-command macOS Microsoft Office Add-in sideload CLI (Word / Excel / PowerPoint)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.research_web.report_workflows.office_companion import (
    render_office_manifest_xml,
    validate_manifest_origin,
)

MANIFEST_FILENAME = "rwb-office-addin-manifest.xml"

APP_CONTAINERS: dict[str, str] = {
    "word": "com.microsoft.Word",
    "excel": "com.microsoft.Excel",
    "powerpoint": "com.microsoft.Powerpoint",
}


def wef_directory(home: Path, app_key: str) -> Path:
    container = APP_CONTAINERS[app_key]
    return home / "Library" / "Containers" / container / "Data" / "Documents" / "wef"


def _parse_apps(raw: str) -> list[str]:
    selected: list[str] = []
    for tok in raw.split(","):
        key = tok.strip().lower()
        if not key:
            continue
        if key not in APP_CONTAINERS:
            raise ValueError(f"Unsupported Office app '{key}'. Expected: word,excel,powerpoint")
        if key not in selected:
            selected.append(key)
    if not selected:
        raise ValueError("At least one Office app must be specified.")
    return selected


def _assert_safe_dir(home: Path, target_dir: Path) -> None:
    resolved_home = home.resolve()
    current = home
    for part in target_dir.relative_to(home).parts:
        current = current / part
        if current.exists() and current.is_symlink():
            raise PermissionError(f"Refusing to follow symlink in path: {current}")
    if target_dir.exists() and not target_dir.resolve().is_relative_to(resolved_home):
        raise PermissionError(f"Target escapes home directory: {target_dir}")


def install_manifest(
    *,
    origin: str,
    apps: list[str],
    home: Path | None = None,
) -> dict[str, Any]:
    safe_origin = validate_manifest_origin(origin)
    xml_text = render_office_manifest_xml(safe_origin)
    base_home = Path(home) if home is not None else Path.home()
    installed: list[dict[str, str]] = []

    for app_key in apps:
        wef_dir = wef_directory(base_home, app_key)
        _assert_safe_dir(base_home, wef_dir)
        wef_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        dest = wef_dir / MANIFEST_FILENAME
        if dest.is_symlink():
            raise PermissionError(f"Refusing to overwrite symlink: {dest}")
        tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
        tmp.write_text(xml_text, encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest)
        installed.append({"app": app_key, "path": str(dest)})

    return {
        "ok": True,
        "action": "install",
        "origin": safe_origin,
        "installed": installed,
    }


def sideload_status(*, apps: list[str], home: Path | None = None) -> dict[str, Any]:
    base_home = Path(home) if home is not None else Path.home()
    items: list[dict[str, Any]] = []
    for app_key in apps:
        wef_dir = wef_directory(base_home, app_key)
        dest = wef_dir / MANIFEST_FILENAME
        present = dest.is_file() and not dest.is_symlink()
        items.append(
            {
                "app": app_key,
                "installed": present,
                "path": str(dest),
                "wef_exists": wef_dir.is_dir(),
            }
        )
    return {
        "ok": True,
        "action": "status",
        "items": items,
        "installed_count": sum(1 for item in items if item["installed"]),
    }


def uninstall_manifest(*, apps: list[str], home: Path | None = None) -> dict[str, Any]:
    base_home = Path(home) if home is not None else Path.home()
    removed: list[dict[str, Any]] = []
    for app_key in apps:
        wef_dir = wef_directory(base_home, app_key)
        _assert_safe_dir(base_home, wef_dir)
        dest = wef_dir / MANIFEST_FILENAME
        if dest.is_symlink():
            raise PermissionError(f"Refusing to remove symlink: {dest}")
        existed = dest.is_file()
        if existed:
            dest.unlink()
        removed.append({"app": app_key, "path": str(dest), "removed": existed})
    return {
        "ok": True,
        "action": "uninstall",
        "results": removed,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install, inspect, or uninstall Research Workbench Office Add-in manifest on macOS."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_install = sub.add_parser(
        "install", help="Write Office Add-in manifest into macOS wef folders"
    )
    p_install.add_argument(
        "--origin",
        required=True,
        help="HTTPS or localhost origin serving /office-addin/ (e.g. https://mac-mini.tail947973.ts.net:18088)",
    )
    p_install.add_argument(
        "--apps",
        default="word,excel,powerpoint",
        help="Comma-separated Office apps (word,excel,powerpoint)",
    )
    p_install.add_argument("--home", default=None, help="Override user home directory")
    p_install.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    p_status = sub.add_parser("status", help="Inspect sideload status for Office apps")
    p_status.add_argument("--apps", default="word,excel,powerpoint")
    p_status.add_argument("--home", default=None)
    p_status.add_argument("--json", action="store_true")

    p_uninstall = sub.add_parser("uninstall", help="Remove sideloaded manifest from wef folders")
    p_uninstall.add_argument("--apps", default="word,excel,powerpoint")
    p_uninstall.add_argument("--home", default=None)
    p_uninstall.add_argument("--json", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    apps = _parse_apps(args.apps)
    home = Path(args.home) if args.home else None

    if args.command == "install":
        result = install_manifest(origin=args.origin, apps=apps, home=home)
    elif args.command == "status":
        result = sideload_status(apps=apps, home=home)
    elif args.command == "uninstall":
        result = uninstall_manifest(apps=apps, home=home)
    else:
        parser.error(f"Unknown command: {args.command}")
        return 2

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if args.command == "install":
            print(
                f"Installed Research Workbench Office Add-in manifest (origin={result['origin']}):"
            )
            for item in result["installed"]:
                print(f"  - {item['app']}: {item['path']}")
        elif args.command == "status":
            for item in result["items"]:
                state = "INSTALLED" if item["installed"] else "NOT_INSTALLED"
                print(f"  - {item['app']}: {state} ({item['path']})")
        elif args.command == "uninstall":
            for item in result["results"]:
                state = "REMOVED" if item["removed"] else "NOT_FOUND"
                print(f"  - {item['app']}: {state} ({item['path']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
