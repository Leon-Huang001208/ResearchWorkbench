"""WorkDisk APFS identity guard, POSIX flock write lock, PIT basis validation, and utilities."""

from __future__ import annotations

import fcntl
import math
import os
import plistlib
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.lake_common import is_under_workdisk
from research_engine import LAKE_ROOT

from ._facade import _facade


def validate_pit_basis(basis: str) -> str:
    fac = _facade()
    text = str(basis or "").strip()
    if text not in fac.VALID_PIT_BASES:
        raise ValueError(f"invalid_pit_basis:{basis!r}")
    return text


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _is_finite_number(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


_is_under_workdisk = is_under_workdisk


def verify_workdisk_identity(
    target_path: Path, *, require_workdisk: bool | None = None
) -> dict[str, Any]:
    """Verify /Volumes/WorkDisk APFS Volume UUID before any write on WorkDisk."""
    fac = _facade()
    resolved = Path(os.path.abspath(str(target_path)))
    must_check = (
        fac._is_under_workdisk(resolved) if require_workdisk is None else bool(require_workdisk)
    )
    if not must_check:
        return {"verified": True, "workdisk_required": False, "path": str(resolved)}

    mount_point = fac.WORKDISK_MOUNT_POINT
    if not mount_point.exists() or not os.path.ismount(str(mount_point)):
        raise RuntimeError(f"workdisk_not_mounted:{mount_point}")

    proc = subprocess.run(
        [fac.DISKUTIL_BIN, "info", "-plist", str(mount_point)],
        capture_output=True,
        timeout=5,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"workdisk_diskutil_failed:rc={proc.returncode}")
    plist = plistlib.loads(proc.stdout)
    vol_uuid = str(plist.get("VolumeUUID", "")).strip().upper()
    fs_type = str(plist.get("FilesystemType", "")).strip().lower()
    if vol_uuid != fac.WORKDISK_APFS_UUID:
        raise RuntimeError(
            f"workdisk_uuid_mismatch:expected={fac.WORKDISK_APFS_UUID},actual={vol_uuid}"
        )
    if fs_type != "apfs":
        raise RuntimeError(f"workdisk_not_apfs:actual={fs_type}")
    usage = shutil.disk_usage(mount_point)
    return {
        "verified": True,
        "workdisk_required": True,
        "volume_uuid": vol_uuid,
        "filesystem": fs_type,
        "free_gb": round(usage.free / (1024**3), 2),
        "path": str(resolved),
    }


_LAKE_THREAD_LOCKS_GUARD = threading.Lock()
_LAKE_THREAD_LOCKS: dict[str, threading.Lock] = {}


def _get_lake_thread_lock(lock_path: Path) -> threading.Lock:
    key = os.path.abspath(str(lock_path))
    with _LAKE_THREAD_LOCKS_GUARD:
        lock = _LAKE_THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _LAKE_THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def lake_write_lock(lake_root: Path = LAKE_ROOT, *, timeout_seconds: float = 60.0):
    """Thread-safe + POSIX flock exclusive write lock for WorkDisk lake mutations."""
    fac = _facade()
    fac.verify_workdisk_identity(lake_root)
    lake_root.mkdir(parents=True, exist_ok=True)
    lock_path = lake_root / ".lake.lock"
    timeout = max(0.0, float(timeout_seconds))
    deadline = time.monotonic() + timeout
    thread_lock = fac._get_lake_thread_lock(lock_path)
    if not thread_lock.acquire(timeout=timeout):
        raise TimeoutError(f"lake_write_lock_timeout:{lock_path}")
    fd: int | None = None
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"lake_write_lock_timeout:{lock_path}") from None
                time.sleep(0.05)
        yield lock_path
    finally:
        try:
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                finally:
                    os.close(fd)
        finally:
            thread_lock.release()
