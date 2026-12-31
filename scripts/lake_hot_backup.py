#!/usr/bin/env python3
"""Pure-stdlib SQLite online hot-backup, integrity check, optimize, and rolling retention CLI.

Design invariants:
- 100% pure Python stdlib (zero `pydantic`, zero `research_engine`, zero third-party deps) so it runs
  cleanly in both the shared RWB test environment and the minimal WorkDisk `.venv`.
- Opens the source SQLite database strictly read-only (`mode=ro`) and uses `sqlite3.Connection.backup()`
  with bounded page steps so concurrent readers and WAL writers are never blocked and the source DB is
  never mutated.
- Verifies `PRAGMA integrity_check` (or `quick_check`), runs `PRAGMA optimize` on the backup snapshot,
  computes streaming SHA-256 and per-table row counts, and atomically writes a JSON receipt.
- Enforces rolling `keep` retention strictly on managed `<stem>.backup-YYYYMMDDTHHMMSSZ-<hex>.sqlite3`
  backups (and their matching `.receipt.json` files), NEVER touching unknown files or symlinks.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import os
import re
import sqlite3
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger("rwb.lake_hot_backup")

DEFAULT_SOURCE_DB = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3")
DEFAULT_KEEP = 7
DEFAULT_PAGES = 256
DEFAULT_SLEEP = 0.005

_SAFE_TABLE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_TIMESTAMP_HEX_RE = re.compile(r"^(?P<ts>\d{8}T\d{6}Z)-(?P<uid>[0-9a-f]{8})$")


class HotBackupError(RuntimeError):
    """Structured error raised when online hot-backup validation or integrity checks fail."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _managed_backup_regex(db_stem: str) -> re.Pattern[str]:
    escaped_stem = re.escape(db_stem)
    return re.compile(
        rf"^{escaped_stem}\.backup-(?P<ts>\d{{8}}T\d{{6}}Z)-(?P<uid>[0-9a-f]{{8}})\.sqlite3$"
    )


def _receipt_path_for_backup(backup_path: Path) -> Path:
    stem = backup_path.name[: -len(".sqlite3")]
    return backup_path.parent / f"{stem}.receipt.json"


def _sha256_file(path: Path, chunk_bytes: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_bytes)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    if target.is_symlink():
        raise HotBackupError("symlink_refused", f"refusing to write receipt symlink: {target}")
    tmp_path = target.parent / f".tmp-{target.name}-{uuid.uuid4().hex[:8]}"
    if tmp_path.is_symlink():
        raise HotBackupError("symlink_refused", f"refusing temp symlink: {tmp_path}")
    data = (json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8"
    )
    fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        written = 0
        while written < len(view):
            written += os.write(fd, view[written:])
        os.fsync(fd)
    except Exception:
        os.close(fd)
        tmp_path.unlink(missing_ok=True)
        raise
    os.close(fd)
    os.replace(tmp_path, target)


def _list_managed_backups(backup_dir: Path, db_stem: str) -> list[tuple[str, Path]]:
    """Return managed backups sorted newest-first as `(timestamp_token, path)`."""
    if not backup_dir.exists():
        return []
    if backup_dir.is_symlink() or not backup_dir.is_dir():
        raise HotBackupError(
            "invalid_backup_dir", f"backup_dir is not a real directory: {backup_dir}"
        )
    pattern = _managed_backup_regex(db_stem)
    found: list[tuple[str, Path]] = []
    for entry in backup_dir.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        match = pattern.fullmatch(entry.name)
        if match is not None:
            found.append((match.group("ts"), entry))
    found.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    return found


def _collect_table_row_counts(conn: sqlite3.Connection) -> dict[str, int]:
    tables = [
        str(row[0])
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    ]
    counts: dict[str, int] = {}
    for tbl in tables:
        if not _SAFE_TABLE_IDENT_RE.fullmatch(tbl):
            continue
        row = conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()
        counts[tbl] = int(row[0]) if row is not None else 0
    return counts


def verify_backup_receipt(backup_path: Path, receipt_path: Path | None = None) -> dict[str, Any]:
    """Verify a backup SQLite file against its JSON receipt (SHA-256, size, integrity_check, row counts)."""
    bp = Path(backup_path)
    rp = Path(receipt_path) if receipt_path is not None else _receipt_path_for_backup(bp)
    if bp.is_symlink() or not bp.is_file():
        raise HotBackupError("backup_missing", f"backup file not found: {bp}")
    if rp.is_symlink() or not rp.is_file():
        raise HotBackupError("receipt_missing", f"receipt file not found: {rp}")

    receipt = json.loads(rp.read_text(encoding="utf-8"))
    actual_sha = _sha256_file(bp)
    expected_sha = str(receipt.get("sha256") or "")
    if actual_sha != expected_sha:
        raise HotBackupError(
            "sha256_mismatch",
            f"backup sha256 mismatch: expected={expected_sha} actual={actual_sha}",
        )

    actual_bytes = bp.stat().st_size
    if actual_bytes != int(receipt.get("backup_bytes", -1)):
        raise HotBackupError(
            "size_mismatch",
            f"backup byte size mismatch: expected={receipt.get('backup_bytes')} actual={actual_bytes}",
        )

    conn = sqlite3.connect(f"file:{bp}?mode=ro", uri=True, timeout=30.0)
    try:
        ic_rows = conn.execute("PRAGMA integrity_check").fetchall()
        ic_values = [str(r[0]) for r in ic_rows]
        if ic_values != ["ok"]:
            raise HotBackupError(
                "integrity_check_failed", f"integrity_check failed: {ic_values[:5]}"
            )
        actual_counts = _collect_table_row_counts(conn)
    finally:
        conn.close()

    expected_counts = receipt.get("table_row_counts")
    if isinstance(expected_counts, dict) and actual_counts != expected_counts:
        raise HotBackupError(
            "row_count_mismatch",
            f"table row counts differ from receipt: expected={expected_counts} actual={actual_counts}",
        )

    return {
        "verified": True,
        "backup_path": str(bp),
        "receipt_path": str(rp),
        "sha256": actual_sha,
        "backup_bytes": actual_bytes,
        "integrity_check": "ok",
        "table_row_counts": actual_counts,
    }


def run_hot_backup(
    source_db: Path,
    backup_dir: Path,
    *,
    keep: int = DEFAULT_KEEP,
    pages: int = DEFAULT_PAGES,
    sleep: float = DEFAULT_SLEEP,
    integrity_mode: str = "full",
    optimize: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute online SQLite `.backup()`, verify integrity, write JSON receipt, and prune old backups."""
    src = Path(source_db)
    bdir = Path(backup_dir)

    if keep < 1:
        raise HotBackupError("invalid_keep", f"keep must be >= 1, got {keep}")
    if pages < 1:
        raise HotBackupError("invalid_pages", f"pages must be >= 1, got {pages}")
    if sleep < 0:
        raise HotBackupError("invalid_sleep", f"sleep must be >= 0, got {sleep}")
    if integrity_mode not in {"full", "quick"}:
        raise HotBackupError(
            "invalid_integrity_mode", f"unsupported integrity_mode: {integrity_mode}"
        )

    if src.is_symlink():
        raise HotBackupError("symlink_refused", f"source db cannot be a symlink: {src}")
    if not src.is_file():
        raise HotBackupError("source_not_found", f"source db does not exist: {src}")
    if bdir.is_symlink():
        raise HotBackupError("symlink_refused", f"backup_dir cannot be a symlink: {bdir}")

    db_stem = src.stem
    now_utc = datetime.now(UTC)
    ts_token = now_utc.strftime("%Y%m%dT%H%M%SZ")
    uid = uuid.uuid4().hex[:8]
    backup_name = f"{db_stem}.backup-{ts_token}-{uid}.sqlite3"
    final_backup_path = bdir / backup_name
    final_receipt_path = _receipt_path_for_backup(final_backup_path)

    existing = _list_managed_backups(bdir, db_stem) if bdir.exists() else []
    source_bytes = src.stat().st_size

    if dry_run:
        # Read-only probe to ensure source SQLite is readable without mutating disk
        probe_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=10.0)
        try:
            tables = [
                str(row[0])
                for row in probe_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
        finally:
            probe_conn.close()

        projected = [(ts_token, final_backup_path), *existing]
        would_keep = [str(p) for _, p in projected[:keep]]
        would_prune = [str(p) for _, p in projected[keep:]]
        return {
            "status": "dry_run",
            "dry_run": True,
            "source_path": str(src),
            "source_bytes": source_bytes,
            "source_table_count": len(tables),
            "backup_dir": str(bdir),
            "would_create_backup": str(final_backup_path),
            "would_create_receipt": str(final_receipt_path),
            "keep": keep,
            "would_retain": would_keep,
            "would_prune": would_prune,
            "integrity_mode": integrity_mode,
            "optimize": optimize,
        }

    t0 = time.monotonic()
    bdir.mkdir(parents=True, exist_ok=True)
    tmp_backup = bdir / f".tmp-{backup_name}"
    if tmp_backup.is_symlink():
        raise HotBackupError("symlink_refused", f"refusing temp backup symlink: {tmp_backup}")

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(f"file:{src}?mode=ro", uri=True, timeout=30.0)
        src_conn.execute("PRAGMA busy_timeout=30000")
        dst_conn = sqlite3.connect(str(tmp_backup), timeout=30.0)
        dst_conn.execute("PRAGMA busy_timeout=30000")

        src_conn.backup(dst_conn, pages=pages, sleep=sleep)
        src_conn.close()
        src_conn = None

        if optimize:
            dst_conn.execute("PRAGMA optimize")
            dst_conn.commit()

        pragma_stmt = "PRAGMA integrity_check" if integrity_mode == "full" else "PRAGMA quick_check"
        ic_rows = dst_conn.execute(pragma_stmt).fetchall()
        ic_values = [str(r[0]) for r in ic_rows]
        if ic_values != ["ok"]:
            raise HotBackupError(
                "integrity_check_failed",
                f"{pragma_stmt} failed on backup: {ic_values[:5]}",
            )

        table_row_counts = _collect_table_row_counts(dst_conn)
        dst_conn.close()
        dst_conn = None

        backup_sha256 = _sha256_file(tmp_backup)
        backup_bytes = tmp_backup.stat().st_size
        os.replace(tmp_backup, final_backup_path)
    except Exception:
        if src_conn is not None:
            try:
                src_conn.close()
            except sqlite3.Error:
                pass
        if dst_conn is not None:
            try:
                dst_conn.close()
            except sqlite3.Error:
                pass
        tmp_backup.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm", "-journal"):
            Path(f"{tmp_backup}{suffix}").unlink(missing_ok=True)
        raise

    elapsed_seconds = round(time.monotonic() - t0, 4)
    receipt: dict[str, Any] = {
        "schema_version": 1,
        "status": "succeeded",
        "created_at_utc": now_utc.isoformat(timespec="seconds"),
        "source_path": str(src),
        "source_bytes": source_bytes,
        "backup_path": str(final_backup_path),
        "backup_filename": final_backup_path.name,
        "receipt_path": str(final_receipt_path),
        "backup_bytes": backup_bytes,
        "sha256": backup_sha256,
        "integrity_check": "ok",
        "integrity_mode": integrity_mode,
        "optimized": optimize,
        "table_count": len(table_row_counts),
        "total_rows": sum(table_row_counts.values()),
        "table_row_counts": table_row_counts,
        "elapsed_seconds": elapsed_seconds,
    }
    _atomic_write_json(final_receipt_path, receipt)

    # Enforce rolling retention ONLY on managed backup files matching `<db_stem>.backup-YYYYMMDDTHHMMSSZ-<hex>.sqlite3`
    managed_after = _list_managed_backups(bdir, db_stem)
    retained_paths = [p for _, p in managed_after[:keep]]
    to_prune = [p for _, p in managed_after[keep:]]
    pruned_paths: list[str] = []
    for old_backup in to_prune:
        if old_backup.is_symlink():
            continue
        old_backup.unlink(missing_ok=True)
        for suffix in ("-wal", "-shm", "-journal"):
            sidecar = Path(f"{old_backup}{suffix}")
            if not sidecar.is_symlink():
                sidecar.unlink(missing_ok=True)
        old_receipt = _receipt_path_for_backup(old_backup)
        if old_receipt.exists() and not old_receipt.is_symlink() and old_receipt.is_file():
            old_receipt.unlink(missing_ok=True)
        pruned_paths.append(str(old_backup))

    result = {
        **receipt,
        "keep": keep,
        "retained_count": len(retained_paths),
        "retained_backups": [str(p) for p in retained_paths],
        "pruned_count": len(pruned_paths),
        "pruned_backups": pruned_paths,
    }
    log.info(
        "lake_hot_backup_completed backup=%s bytes=%d tables=%d pruned=%d elapsed=%.3fs",
        final_backup_path.name,
        backup_bytes,
        len(table_row_counts),
        len(pruned_paths),
        elapsed_seconds,
    )
    return result


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Online SQLite hot-backup, integrity check, optimize & rolling retention tool."
    )
    parser.add_argument(
        "--source",
        "--db-path",
        dest="source",
        type=Path,
        default=DEFAULT_SOURCE_DB,
        help="Path to the source SQLite database (opened strictly read-only).",
    )
    parser.add_argument(
        "--backup-dir",
        type=Path,
        default=None,
        help="Directory to store managed backups & JSON receipts (default: <source.parent>/backups).",
    )
    parser.add_argument(
        "--keep",
        type=int,
        default=DEFAULT_KEEP,
        help=f"Number of most recent managed backups to retain (default: {DEFAULT_KEEP}).",
    )
    parser.add_argument(
        "--pages",
        type=int,
        default=DEFAULT_PAGES,
        help=f"SQLite pages per online backup step (default: {DEFAULT_PAGES}).",
    )
    parser.add_argument(
        "--sleep",
        type=float,
        default=DEFAULT_SLEEP,
        help=f"Seconds to sleep between backup page steps (default: {DEFAULT_SLEEP}).",
    )
    parser.add_argument(
        "--integrity-mode",
        choices=("full", "quick"),
        default="full",
        help="SQLite integrity verification mode: full (PRAGMA integrity_check) or quick.",
    )
    parser.add_argument(
        "--no-optimize",
        action="store_true",
        help="Skip PRAGMA optimize on the generated backup snapshot.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Inspect source DB and report planned backup/pruning without writing or deleting files.",
    )
    parser.add_argument(
        "--verify-backup",
        type=Path,
        default=None,
        help="Verify an existing managed backup file against its JSON receipt and exit.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="Emit machine-readable JSON output to stdout.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    try:
        if args.verify_backup is not None:
            payload = verify_backup_receipt(args.verify_backup)
        else:
            backup_dir = args.backup_dir or (args.source.parent / "backups")
            payload = run_hot_backup(
                args.source,
                backup_dir,
                keep=args.keep,
                pages=args.pages,
                sleep=args.sleep,
                integrity_mode=args.integrity_mode,
                optimize=not args.no_optimize,
                dry_run=args.dry_run,
            )
    except (HotBackupError, sqlite3.Error, OSError, ValueError) as exc:
        code = exc.code if isinstance(exc, HotBackupError) else type(exc).__name__
        err_payload = {"status": "failed", "error_code": code, "error": str(exc)}
        if args.as_json:
            print(json.dumps(err_payload, ensure_ascii=False, sort_keys=True))
        else:
            print(f"ERROR [{code}]: {exc}", file=sys.stderr)
        return 1

    if args.as_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        if payload.get("verified"):
            print(
                f"VERIFIED backup={payload['backup_path']} sha256={payload['sha256'][:16]}... "
                f"bytes={payload['backup_bytes']}"
            )
        elif payload.get("dry_run"):
            print(
                f"DRY-RUN source={payload['source_path']} -> {payload['would_create_backup']} "
                f"(would_prune={len(payload['would_prune'])})"
            )
        else:
            print(
                f"OK backup={payload['backup_path']} bytes={payload['backup_bytes']} "
                f"sha256={payload['sha256'][:16]}... tables={payload['table_count']} "
                f"rows={payload['total_rows']} pruned={payload['pruned_count']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
