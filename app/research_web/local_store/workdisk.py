"""WorkDisk APFS/UUID guard, symlink checks, and POSIX flock coordination."""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # pragma: no cover - native Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

import errno
import os
import plistlib
import shutil
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Self

from core.observability import get_logger

from .models import LocalStoreError, WorkDiskStatus

log = get_logger(__name__)

WORKDISK_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
WORKDISK_MOUNT_POINT = Path("/Volumes/WorkDisk")
DEFAULT_WORKDISK_ROOT = Path("/Volumes/WorkDisk/Data/RWB/market-data")
DISKUTIL_BIN = "/usr/sbin/diskutil"
MANIFEST_FILENAME = ".rwb-market-data-manifest.json"
DEFAULT_MIN_FREE_BYTES = 2 * 1024**3

_DARWIN_SYSTEM_SYMLINKS = frozenset({Path("/var"), Path("/tmp"), Path("/etc")})

_CACHE_LOCK = threading.Lock()
_DISKUTIL_CACHE: dict[str, tuple[float, dict[str, str]]] = {}


def clear_workdisk_cache() -> None:
    """Clear the in-process TTL cache for diskutil verification (primarily for tests)."""
    with _CACHE_LOCK:
        _DISKUTIL_CACHE.clear()


def resolve_local_store_root(root: Path | str | None = None) -> Path:
    """Resolve local store root without collapsing symlinks via Path.resolve()."""
    if root is None:
        env_root = os.environ.get("RWB_LOCAL_DATA_ROOT", "").strip()
        raw = env_root if env_root else str(DEFAULT_WORKDISK_ROOT)
    else:
        raw = str(root).strip()
        if not raw:
            raise LocalStoreError("aborted_workdisk", "empty_local_store_root")
    expanded = os.path.expanduser(raw)
    return Path(os.path.abspath(expanded))


def _is_under_workdisk(root: Path) -> bool:
    normalized = Path(os.path.normpath(str(root)))
    return normalized == WORKDISK_MOUNT_POINT or WORKDISK_MOUNT_POINT in normalized.parents


def _check_no_symlinks(root: Path, *, allow_darwin_system_prefixes: bool) -> Path | None:
    """Inspect root and every existing ancestor with lstat; return deepest existing directory."""
    chain = list(reversed([root, *root.parents]))
    deepest_existing: Path | None = None
    for component in chain:
        try:
            st = component.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise LocalStoreError(
                "aborted_workdisk",
                f"lstat_failed:{component}",
                details={"path": str(component), "error": str(exc)},
            ) from exc

        if stat.S_ISLNK(st.st_mode):
            if (
                allow_darwin_system_prefixes
                and sys.platform == "darwin"
                and component in _DARWIN_SYSTEM_SYMLINKS
                and st.st_uid == 0
            ):
                deepest_existing = component
                continue
            raise LocalStoreError(
                "aborted_workdisk",
                f"symlink_not_allowed:{component}",
                details={"path": str(component)},
            )

        if not stat.S_ISDIR(st.st_mode):
            raise LocalStoreError(
                "aborted_workdisk",
                f"not_a_directory:{component}",
                details={"path": str(component)},
            )
        deepest_existing = component
    return deepest_existing


def _query_diskutil_plist(mount_point: Path) -> dict[str, Any]:
    """Run `/usr/sbin/diskutil info -plist <mount>` and fail closed on any error."""
    try:
        proc = subprocess.run(
            [DISKUTIL_BIN, "info", "-plist", str(mount_point)],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except FileNotFoundError as exc:
        raise LocalStoreError(
            "aborted_workdisk",
            "diskutil_unavailable",
            details={"binary": DISKUTIL_BIN},
        ) from exc
    except (OSError, subprocess.SubprocessError, TimeoutError) as exc:
        raise LocalStoreError(
            "aborted_workdisk",
            f"diskutil_failed:{exc}",
            details={"mount_point": str(mount_point)},
        ) from exc

    if proc.returncode != 0 or not proc.stdout:
        raise LocalStoreError(
            "aborted_workdisk",
            "diskutil_nonzero_exit",
            details={"mount_point": str(mount_point), "returncode": proc.returncode},
        )
    if len(proc.stdout) > 262_144:
        raise LocalStoreError("aborted_workdisk", "diskutil_output_too_large")
    try:
        parsed = plistlib.loads(proc.stdout)
    except Exception as exc:
        raise LocalStoreError("aborted_workdisk", f"diskutil_plist_invalid:{exc}") from exc
    if not isinstance(parsed, dict):
        raise LocalStoreError("aborted_workdisk", "diskutil_plist_not_dict")
    return parsed


def _verify_workdisk_volume(
    *, use_cache: bool, cache_ttl_seconds: float
) -> tuple[str, str, str, bool]:
    """Verify /Volumes/WorkDisk mount, APFS filesystem, and exact VolumeUUID."""
    if not WORKDISK_MOUNT_POINT.exists():
        raise LocalStoreError(
            "aborted_workdisk",
            "workdisk_mount_missing",
            details={"mount_point": str(WORKDISK_MOUNT_POINT)},
        )
    try:
        mount_lstat = WORKDISK_MOUNT_POINT.lstat()
    except OSError as exc:
        raise LocalStoreError("aborted_workdisk", f"workdisk_lstat_failed:{exc}") from exc
    if stat.S_ISLNK(mount_lstat.st_mode) or not stat.S_ISDIR(mount_lstat.st_mode):
        raise LocalStoreError("aborted_workdisk", "workdisk_mount_invalid_type")
    if not os.path.ismount(str(WORKDISK_MOUNT_POINT)):
        raise LocalStoreError(
            "aborted_workdisk",
            "workdisk_not_mounted",
            details={"mount_point": str(WORKDISK_MOUNT_POINT)},
        )

    cache_key = str(WORKDISK_MOUNT_POINT)
    now = time.monotonic()
    if use_cache and cache_ttl_seconds > 0:
        with _CACHE_LOCK:
            cached = _DISKUTIL_CACHE.get(cache_key)
            if cached is not None and (now - cached[0]) <= cache_ttl_seconds:
                meta = cached[1]
                return (
                    meta["volume_uuid"],
                    meta["filesystem_type"],
                    meta["mount_point"],
                    True,
                )

    plist = _query_diskutil_plist(WORKDISK_MOUNT_POINT)
    volume_uuid = str(plist.get("VolumeUUID", "")).strip().upper()
    fs_type = str(plist.get("FilesystemType", "")).strip().lower()
    mount_point = str(plist.get("MountPoint", "")).strip()

    if volume_uuid != WORKDISK_UUID:
        raise LocalStoreError(
            "aborted_workdisk",
            "workdisk_uuid_mismatch",
            details={"expected": WORKDISK_UUID, "actual": volume_uuid or None},
        )
    if fs_type != "apfs":
        raise LocalStoreError(
            "aborted_workdisk",
            "workdisk_filesystem_not_apfs",
            details={"expected": "apfs", "actual": fs_type or None},
        )
    if mount_point != str(WORKDISK_MOUNT_POINT):
        raise LocalStoreError(
            "aborted_workdisk",
            "workdisk_mount_point_mismatch",
            details={"expected": str(WORKDISK_MOUNT_POINT), "actual": mount_point or None},
        )

    with _CACHE_LOCK:
        _DISKUTIL_CACHE[cache_key] = (
            now,
            {
                "volume_uuid": volume_uuid,
                "filesystem_type": fs_type,
                "mount_point": mount_point,
            },
        )
    return volume_uuid, fs_type, mount_point, False


def verify_workdisk_root(
    root: Path | str,
    *,
    require_workdisk: bool | None = None,
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    use_cache: bool = False,
    cache_ttl_seconds: float = 30.0,
) -> WorkDiskStatus:
    """Verify root safety (no symlinks, optional APFS+UUID check, free space gate)."""
    resolved_root = resolve_local_store_root(root)
    is_workdisk_required = (
        bool(require_workdisk)
        if require_workdisk is not None
        else _is_under_workdisk(resolved_root)
    )

    deepest_existing = _check_no_symlinks(
        resolved_root,
        allow_darwin_system_prefixes=not is_workdisk_required,
    )

    volume_uuid: str | None = None
    fs_type: str | None = None
    mount_point: str | None = None
    from_cache = False
    is_mount = False

    if is_workdisk_required:
        volume_uuid, fs_type, mount_point, from_cache = _verify_workdisk_volume(
            use_cache=use_cache,
            cache_ttl_seconds=cache_ttl_seconds,
        )
        is_mount = True

    usage_target = deepest_existing if deepest_existing is not None else Path("/")
    try:
        usage = shutil.disk_usage(usage_target)
    except OSError as exc:
        raise LocalStoreError(
            "aborted_workdisk",
            f"disk_usage_failed:{exc}",
            details={"path": str(usage_target)},
        ) from exc

    if usage.free < min_free_bytes:
        log.warning(
            "local_store_low_disk_space",
            root=str(resolved_root),
            free_bytes=usage.free,
            min_free_bytes=min_free_bytes,
        )
        raise LocalStoreError(
            "aborted_workdisk",
            f"insufficient_free_space: {usage.free} < {min_free_bytes}",
            details={"free_bytes": usage.free, "min_free_bytes": min_free_bytes},
        )

    exists = resolved_root.exists()
    if is_workdisk_required:
        is_mount = os.path.ismount(str(WORKDISK_MOUNT_POINT))
    else:
        is_mount = os.path.ismount(str(usage_target))

    return WorkDiskStatus(
        root=str(resolved_root),
        exists=exists,
        is_mount=is_mount,
        is_workdisk_required=is_workdisk_required,
        volume_uuid=volume_uuid,
        filesystem_type=fs_type,
        mount_point=mount_point,
        total_bytes=int(usage.total),
        free_bytes=int(usage.free),
        verified=True,
        from_cache=from_cache,
        message="verified",
    )


class WorkDiskLock:
    """POSIX fcntl.flock exclusive write lock on `<root>/.lock`.

    Never deletes `.lock` and never kills competing processes.
    """

    def __init__(self, root: Path | str, *, timeout_seconds: float | None = 30.0) -> None:
        self.root = resolve_local_store_root(root)
        self.lock_path = self.root / ".lock"
        self.timeout_seconds = timeout_seconds
        self._fd: int | None = None

    def acquire(self) -> Self:
        if self._fd is not None:
            return self
        if not self.root.is_dir():
            raise LocalStoreError(
                "aborted_workdisk",
                f"lock_root_missing:{self.root}",
                details={"root": str(self.root)},
            )
        try:
            self.root.lstat()
        except OSError as exc:
            raise LocalStoreError("aborted_workdisk", f"lock_root_unverified:{exc}") from exc

        if self.lock_path.is_symlink():
            raise LocalStoreError(
                "aborted_workdisk",
                f"symlink_not_allowed:{self.lock_path}",
                details={"lock_path": str(self.lock_path)},
            )

        open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(
                self.lock_path,
                open_flags,
                0o600,
            )
        except OSError as exc:
            raise LocalStoreError(
                "aborted_workdisk",
                f"lock_open_failed:{exc}",
                details={"lock_path": str(self.lock_path)},
            ) from exc

        try:
            if fcntl is not None:
                if self.timeout_seconds is None:
                    fcntl.flock(fd, fcntl.LOCK_EX)
                else:
                    deadline = time.monotonic() + max(0.0, float(self.timeout_seconds))
                    while True:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            if time.monotonic() >= deadline:
                                raise LocalStoreError(
                                    "aborted_workdisk",
                                    "workdisk_lock_timeout",
                                    details={"lock_path": str(self.lock_path)},
                                ) from None
                            time.sleep(0.02)
            elif msvcrt is not None:
                deadline = (
                    None
                    if self.timeout_seconds is None
                    else time.monotonic() + max(0.0, float(self.timeout_seconds))
                )
                while True:
                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        if os.fstat(fd).st_size == 0:
                            os.write(fd, b"0")
                        break
                    except OSError as exc:
                        if exc.errno == errno.EBADF:
                            raise LocalStoreError(
                                "aborted_workdisk",
                                f"workdisk_lock_failed:{exc}",
                                details={"lock_path": str(self.lock_path)},
                            ) from exc
                        if deadline is not None and time.monotonic() >= deadline:
                            raise LocalStoreError(
                                "aborted_workdisk",
                                "workdisk_lock_timeout",
                                details={"lock_path": str(self.lock_path)},
                            ) from None
                        time.sleep(0.02)
            else:
                raise LocalStoreError(
                    "aborted_workdisk",
                    "file_lock_unavailable",
                    details={"lock_path": str(self.lock_path)},
                )
        except BaseException:
            os.close(fd)
            raise

        self._fd = fd
        return self

    def release(self) -> None:
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        try:
            if fcntl is not None:
                fcntl.flock(fd, fcntl.LOCK_UN)
            elif msvcrt is not None:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)

    def __enter__(self) -> Self:
        return self.acquire()

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.release()
