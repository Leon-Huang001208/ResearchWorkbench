"""Read-only WorkDisk local report PDF catalog and fail-closed per-account importer.

Strict safety invariants:
- Strictly read-only on WorkDisk / archive directories (never mutates source files).
- Verifies WorkDisk APFS VolumeUUID `2BC466D2-FD62-4395-86AC-45CFF653BC51` whenever
  accessing paths under `/Volumes/WorkDisk`.
- Rejects symlinks/reparse points, `..` traversal, non-`.pdf` files, invalid `%PDF-`
  headers, and files exceeding 30 MiB.
- Imports by reading raw bytes and persisting into the caller's own
  `research_rsi_uploads` via `sources.save_upload(store, owner, filename, raw)`,
  preserving A10 per-account upload isolation.
"""

from __future__ import annotations

import hashlib
import os
import plistlib
import stat
import subprocess
import threading
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from core.observability import get_logger

from ..store import StoreError
from . import sources

log = get_logger(__name__)

EXPECTED_WORKDISK_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
WORKDISK_MOUNT = "/Volumes/WorkDisk"
DEFAULT_WORKDISK_RWB_ROOT = Path("/Volumes/WorkDisk/Data/RWB")
DEFAULT_ARCHIVE_SUBDIR = Path("crawlers-zq-archive-20261127/pdfs")
DEFAULT_INBOX_SUBDIR = Path("knowledge-inbox")
_UUID_CACHE_TTL_SEC = 60.0
_MAX_SCAN_ITEMS = 20_000
_MAX_LIMIT = 200

_uuid_lock = threading.RLock()
_uuid_cache: dict[tuple[str, str], tuple[float, bool]] = {}


def clear_workdisk_uuid_cache() -> None:
    """Reset cached WorkDisk APFS VolumeUUID probe results (for isolated tests)."""
    with _uuid_lock:
        _uuid_cache.clear()


def _is_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except OSError:
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & reparse_flag)


def _verify_workdisk_uuid(
    target: Path,
    *,
    expected_uuid: str = EXPECTED_WORKDISK_UUID,
    workdisk_mount: str = WORKDISK_MOUNT,
) -> bool:
    """Enforce APFS VolumeUUID whenever reading under `/Volumes/WorkDisk`."""
    try:
        resolved = target.resolve()
    except OSError:
        resolved = target
    mount = str(workdisk_mount)
    if not (str(resolved).startswith(mount) or str(target).startswith(mount)):
        return True
    cache_key = (mount, expected_uuid.strip().upper())
    now = time.monotonic()
    with _uuid_lock:
        cached = _uuid_cache.get(cache_key)
        if cached and (now - cached[0]) < _UUID_CACHE_TTL_SEC:
            return cached[1]
    if not Path(mount).exists():
        with _uuid_lock:
            _uuid_cache[cache_key] = (now, False)
        return False
    ok = False
    try:
        proc = subprocess.run(
            ["diskutil", "info", "-plist", mount],
            capture_output=True,
            timeout=3,
            check=True,
        )
        info = plistlib.loads(proc.stdout)
        vol_uuid = str(info.get("VolumeUUID") or "").strip().upper()
        ok = vol_uuid == cache_key[1]
        if not ok:
            log.warning("rsi_local_catalog_workdisk_uuid_mismatch")
    except (
        OSError,
        subprocess.SubprocessError,
        plistlib.InvalidFileException,
        ValueError,
    ) as exc:
        log.warning("rsi_local_catalog_workdisk_probe_failed", error_type=type(exc).__name__)
        ok = False
    with _uuid_lock:
        _uuid_cache[cache_key] = (now, ok)
    return ok


def _normalize_roots(
    roots: Sequence[tuple[str, Path | str]] | Path | str | None = None,
    *,
    store: Any = None,
) -> tuple[list[tuple[str, Path]], str]:
    """Resolve configured `(prefix, directory)` roots and human-readable label."""
    if roots is None and store is not None:
        override = getattr(store, "rsi_local_catalog_roots", None)
        if override is not None:
            roots = override
    if roots is None:
        return (
            [
                ("archive", DEFAULT_WORKDISK_RWB_ROOT / DEFAULT_ARCHIVE_SUBDIR),
                ("inbox", DEFAULT_WORKDISK_RWB_ROOT / DEFAULT_INBOX_SUBDIR),
            ],
            "WorkDisk 本地研报库（archive + knowledge-inbox）",
        )
    if isinstance(roots, (Path, str)):
        base = Path(roots)
        archive_dir = base / DEFAULT_ARCHIVE_SUBDIR
        inbox_dir = base / DEFAULT_INBOX_SUBDIR
        if archive_dir.is_dir() or inbox_dir.is_dir():
            return (
                [("archive", archive_dir), ("inbox", inbox_dir)],
                f"本地研报库（{base.name}）",
            )
        return ([("local", base)], f"本地研报库（{base.name}）")
    normalized: list[tuple[str, Path]] = []
    for prefix, raw_path in roots:
        clean_prefix = str(prefix).strip()
        if (
            not clean_prefix
            or "/" in clean_prefix
            or "\\" in clean_prefix
            or clean_prefix in (".", "..")
        ):
            continue
        normalized.append((clean_prefix, Path(raw_path)))
    label = (
        "本地研报库（" + " + ".join(p for p, _ in normalized) + "）" if normalized else "本地研报库"
    )
    return normalized, label


def _owner_upload_shas_by_size(store: Any, owner: str) -> dict[int, set[str]]:
    """Index caller's own valid upload SHA-256 digests by byte size (A10 isolated)."""
    by_size: dict[int, set[str]] = {}
    if store is None or not owner or owner == "local_primary":
        return by_size
    owner_uploads = store.data.get(sources.UPLOAD_SECTION, {}).get(owner, {})
    if not isinstance(owner_uploads, dict):
        return by_size
    for sha, receipt in owner_uploads.items():
        validated = sources._valid_upload_receipt(store, owner, sha, receipt)
        if validated is None:
            continue
        size_bytes = receipt["size_bytes"]
        by_size.setdefault(size_bytes, set()).add(sha)
    return by_size


def _hash_pdf_if_safe(path: Path, expected_size: int) -> str | None:
    """Compute SHA-256 of a regular non-symlink PDF without following symlinks."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_size != expected_size
            or st.st_size > sources._MAX_BYTES
        ):
            return None
        hasher = hashlib.sha256()
        total = 0
        with os.fdopen(fd, "rb", closefd=True) as stream:
            fd = -1
            while True:
                chunk = stream.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > sources._MAX_BYTES:
                    return None
                hasher.update(chunk)
        return hasher.hexdigest() if total == expected_size else None
    except OSError:
        return None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _scan_root(prefix: str, root_dir: Path) -> list[dict[str, Any]]:
    """Non-symlink-following walk collecting PDF metadata under a single root."""
    if not root_dir.exists() or _is_reparse(root_dir) or not root_dir.is_dir():
        return []
    try:
        resolved_root = root_dir.resolve()
    except OSError:
        return []
    found: list[dict[str, Any]] = []
    stack: list[tuple[Path, tuple[str, ...]]] = [(root_dir, ())]
    while stack and len(found) < _MAX_SCAN_ITEMS:
        cur_dir, rel_parts = stack.pop()
        try:
            with os.scandir(cur_dir) as it:
                entries = list(it)
        except OSError:
            continue
        for entry in entries:
            name = entry.name
            if not name or name.startswith("."):
                continue
            entry_path = cur_dir / name
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            if stat.S_ISLNK(st.st_mode) or bool(
                getattr(st, "st_file_attributes", 0) & reparse_flag
            ):
                continue
            if stat.S_ISDIR(st.st_mode):
                stack.append((entry_path, (*rel_parts, name)))
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            if not name.lower().endswith(".pdf"):
                continue
            if st.st_size <= 0 or st.st_size > sources._MAX_BYTES:
                continue
            try:
                if not entry_path.resolve().is_relative_to(resolved_root):
                    continue
            except OSError:
                continue
            rel_path = PurePosixPath(prefix, *rel_parts, name).as_posix()
            if rel_parts:
                broker = rel_parts[0]
            elif prefix == "inbox":
                broker = "knowledge-inbox"
            else:
                broker = prefix
            modified_at = datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat(timespec="seconds")
            found.append(
                {
                    "rel_path": rel_path,
                    "broker": broker,
                    "filename": name,
                    "size_bytes": int(st.st_size),
                    "modified_at": modified_at,
                    "_abs_path": entry_path,
                }
            )
            if len(found) >= _MAX_SCAN_ITEMS:
                break
    return found


def list_catalog(
    store: Any,
    owner: str,
    *,
    q: str = "",
    broker: str = "",
    limit: int = 50,
    roots: Sequence[tuple[str, Path | str]] | Path | str | None = None,
    expected_workdisk_uuid: str = EXPECTED_WORKDISK_UUID,
    workdisk_mount: str = WORKDISK_MOUNT,
) -> dict[str, Any]:
    """List readable local PDF reports with per-account `imported` state."""
    root_pairs, root_label = _normalize_roots(roots, store=store)
    clamped_limit = max(1, min(int(limit), _MAX_LIMIT))

    active_roots: list[tuple[str, Path]] = []
    for prefix, root_dir in root_pairs:
        if not _verify_workdisk_uuid(
            root_dir,
            expected_uuid=expected_workdisk_uuid,
            workdisk_mount=workdisk_mount,
        ):
            continue
        if root_dir.exists() and not _is_reparse(root_dir) and root_dir.is_dir():
            active_roots.append((prefix, root_dir))

    if not active_roots:
        return {
            "available": False,
            "root_label": root_label,
            "brokers": [],
            "items": [],
        }

    all_rows: list[dict[str, Any]] = []
    for prefix, root_dir in active_roots:
        all_rows.extend(_scan_root(prefix, root_dir))

    brokers = sorted({row["broker"] for row in all_rows})

    q_clean = str(q or "").strip().lower()
    broker_clean = str(broker or "").strip()

    filtered: list[dict[str, Any]] = []
    for row in all_rows:
        if broker_clean and row["broker"] != broker_clean:
            continue
        if q_clean:
            haystack = f"{row['filename']} {row['broker']} {row['rel_path']}".lower()
            if q_clean not in haystack:
                continue
        filtered.append(row)

    filtered.sort(key=lambda r: (r["modified_at"], r["rel_path"]), reverse=True)
    page = filtered[:clamped_limit]

    owner_shas_by_size = _owner_upload_shas_by_size(store, owner)
    items: list[dict[str, Any]] = []
    for row in page:
        size_bytes = row["size_bytes"]
        imported = False
        candidate_shas = owner_shas_by_size.get(size_bytes)
        if candidate_shas:
            file_sha = _hash_pdf_if_safe(row["_abs_path"], size_bytes)
            if file_sha is not None and file_sha in candidate_shas:
                imported = True
        items.append(
            {
                "rel_path": row["rel_path"],
                "broker": row["broker"],
                "filename": row["filename"],
                "size_bytes": size_bytes,
                "modified_at": row["modified_at"],
                "imported": imported,
            }
        )

    log.info(
        "rsi_local_catalog_listed",
        owner=owner,
        total=len(all_rows),
        matched=len(filtered),
        returned=len(items),
    )
    return {
        "available": True,
        "root_label": root_label,
        "brokers": brokers,
        "items": items,
    }


def _resolve_catalog_target(
    rel_path: str,
    root_pairs: list[tuple[str, Path]],
    *,
    expected_workdisk_uuid: str = EXPECTED_WORKDISK_UUID,
    workdisk_mount: str = WORKDISK_MOUNT,
) -> Path:
    """Strictly validate and resolve a catalog `rel_path` without following symlinks."""
    if (
        not isinstance(rel_path, str)
        or not rel_path.strip()
        or "\x00" in rel_path
        or "\\" in rel_path
        or rel_path.startswith("/")
    ):
        raise StoreError("研报路径无效", "invalid_catalog_path", 422)

    raw_parts = rel_path.split("/")
    if len(raw_parts) < 2 or any(part in ("", ".", "..") for part in raw_parts):
        raise StoreError("不允许路径穿越或空路径段", "path_traversal_denied", 422)

    posix = PurePosixPath(rel_path)
    if posix.is_absolute() or posix.as_posix() != rel_path:
        raise StoreError("研报路径格式无效", "invalid_catalog_path", 422)

    prefix = raw_parts[0]
    root_map = dict(root_pairs)
    root_dir = root_map.get(prefix)
    if root_dir is None:
        raise StoreError("未知的本地研报库根目录", "invalid_catalog_path", 422)

    if not _verify_workdisk_uuid(
        root_dir,
        expected_uuid=expected_workdisk_uuid,
        workdisk_mount=workdisk_mount,
    ):
        raise StoreError("本地研报库当前不可用或未通过卷校验", "local_catalog_unavailable", 503)

    if not root_dir.exists():
        raise StoreError("本地研报库目录不存在", "local_catalog_unavailable", 503)
    if _is_reparse(root_dir) or not root_dir.is_dir():
        raise StoreError("本地研报库根目录非法", "symlink_denied", 403)

    current = root_dir
    for segment in raw_parts[1:]:
        current = current / segment
        try:
            info = current.lstat()
        except FileNotFoundError as exc:
            raise StoreError("本地研报文件不存在", "catalog_file_not_found", 404) from exc
        except OSError as exc:
            raise StoreError("无法访问本地研报文件", "catalog_read_denied", 403) from exc
        reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        if stat.S_ISLNK(info.st_mode) or bool(
            getattr(info, "st_file_attributes", 0) & reparse_flag
        ):
            raise StoreError("禁止导入符号链接或重解析点文件", "symlink_denied", 403)

    try:
        resolved_root = root_dir.resolve()
        resolved_target = current.resolve()
    except OSError as exc:
        raise StoreError("无法解析本地研报路径", "catalog_read_denied", 403) from exc

    if not resolved_target.is_relative_to(resolved_root):
        raise StoreError("研报路径越界", "path_traversal_denied", 403)

    if not current.name.lower().endswith(".pdf"):
        raise StoreError("仅支持导入 PDF 原件（.pdf）", "invalid_upload_extension", 422)

    return current


def import_catalog_pdf(
    store: Any,
    owner: str,
    rel_path: str,
    *,
    roots: Sequence[tuple[str, Path | str]] | Path | str | None = None,
    expected_workdisk_uuid: str = EXPECTED_WORKDISK_UUID,
    workdisk_mount: str = WORKDISK_MOUNT,
) -> dict[str, Any]:
    """Read a verified local catalog PDF read-only and save it into caller's private uploads."""
    if (
        not isinstance(owner, str)
        or not owner.strip()
        or owner in ("local_primary", "__unidentified_tenant__")
    ):
        raise StoreError("导入本地研报需要已核实的独立账号", "upload_identity_required", 403)

    root_pairs, _ = _normalize_roots(roots, store=store)
    target = _resolve_catalog_target(
        rel_path,
        root_pairs,
        expected_workdisk_uuid=expected_workdisk_uuid,
        workdisk_mount=workdisk_mount,
    )

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(str(target), flags)
    except FileNotFoundError as exc:
        raise StoreError("本地研报文件不存在", "catalog_file_not_found", 404) from exc
    except OSError as exc:
        log.warning("rsi_local_catalog_open_denied", error_type=type(exc).__name__)
        raise StoreError("无法安全读取本地研报文件", "symlink_denied", 403) from exc

    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise StoreError("目标不是普通文件", "invalid_catalog_path", 422)
        if st.st_size == 0:
            raise StoreError("上传的 PDF 文件为空", "empty_upload", 422)
        if st.st_size > sources._MAX_BYTES:
            raise StoreError("单个 PDF 不得超过 30 MB", "file_too_large", 413)
        with os.fdopen(fd, "rb", closefd=True) as stream:
            fd = -1
            raw = stream.read(sources._MAX_BYTES + 1)
    except StoreError:
        raise
    except OSError as exc:
        log.warning("rsi_local_catalog_read_failed", error_type=type(exc).__name__)
        raise StoreError("读取本地研报文件失败", "catalog_read_failed", 503) from exc
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass

    if len(raw) == 0:
        raise StoreError("上传的 PDF 文件为空", "empty_upload", 422)
    if len(raw) > sources._MAX_BYTES:
        raise StoreError("单个 PDF 不得超过 30 MB", "file_too_large", 413)
    if not raw.startswith(b"%PDF-"):
        raise StoreError("文件内容不是有效的 PDF（缺少 %PDF- 文件头）", "invalid_pdf_header", 422)

    saved = sources.save_upload(store, owner, target.name, raw)
    receipt = saved["upload"]
    log.info(
        "rsi_local_catalog_imported",
        owner=owner,
        rel_path=rel_path,
        sha256=receipt["sha256"][:12],
        size_bytes=receipt["size_bytes"],
    )
    return {
        "source": saved["source"],
        "upload": {
            "owner": receipt["owner"],
            "sha256": receipt["sha256"],
            "filename": receipt["filename"],
            "size_bytes": receipt["size_bytes"],
            "uploaded_at": receipt["uploaded_at"],
        },
    }
