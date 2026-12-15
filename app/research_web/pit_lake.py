"""PIT lake selection for the current Web backend, independent of research_engine."""

from __future__ import annotations

import os
import sqlite3
import stat
from pathlib import Path

ROOT_KEYS = ("RWB_PIT_LAKE_ROOT", "RWB_RESEARCH_LAKE_ROOT")
DEFAULT_ROOT = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake")
LOCAL_ROOT = Path(__file__).resolve().parents[2] / "data" / "a_share_research_lake"
DB = Path("lake/research.sqlite3")


class LakeDenied(PermissionError):
    """The tenant has no grant for this lake."""


def private_home() -> Path | None:
    # Same manager-controlled profile as tenant_policy.local_data_bridge_required.
    if os.environ.get("RWB_TENANT_MODE") != "1" or os.environ.get("RWB_TENANT_PRIMARY") == "1":
        return None
    home = Path(os.environ.get("RESEARCH_DATA_HOME", ""))
    if not home.is_absolute() or not home.name or not os.environ.get("RWB_TENANT_USER"):
        raise LakeDenied
    return home


def check_private_path(path: Path) -> None:
    home = private_home()
    if home is None:
        return
    if not path.is_relative_to(home) or ".." in path.parts:
        raise LakeDenied
    # Never follow a tenant-controlled link out of the manager-owned home.
    if path == home:
        raise LakeDenied
    current = home
    try:
        for part in path.relative_to(home).parts:
            current /= part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise LakeDenied
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise LakeDenied
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = path.with_name(path.name + suffix)
            try:
                side_info = sidecar.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISREG(side_info.st_mode) or side_info.st_nlink != 1:
                raise LakeDenied
    except FileNotFoundError:
        return
    except OSError as exc:
        raise LakeDenied from exc


def select_root() -> Path:
    home = private_home()
    for key in ROOT_KEYS:
        value = os.environ.get(key, "").strip()
        if value:
            root = Path(value)
            check_private_path(root / DB)
            return root
    if home is not None:
        root = home / "a_share_research_lake"
        check_private_path(root / DB)
        return root
    if (DEFAULT_ROOT / DB).is_file():
        return DEFAULT_ROOT
    return LOCAL_ROOT if (LOCAL_ROOT / DB).is_file() else DEFAULT_ROOT


def open_readonly(path: Path) -> sqlite3.Connection:
    check_private_path(path)
    conn = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn
