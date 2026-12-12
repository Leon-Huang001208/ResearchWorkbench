"""Thread-safe atomic store for team shared read-only research reports (R2-D4)."""

from __future__ import annotations

import base64
import binascii
import contextlib
import json
import os
import re
import stat
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

MAX_TEAM_REPORTS = 300
MAX_MARKDOWN_BYTES = 2 * 1024 * 1024
MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_TITLE_LEN = 140
MAX_SUMMARY_LEN = 300
MAX_FILENAME_LEN = 140
MAX_SYMBOLS = 12
MAX_SYMBOL_LEN = 24
MAX_GROUP_NAME_LEN = 32
MAX_TARGET_GROUPS = 20

_SAFE_ID_RE = re.compile(r"^trep_[0-9a-f]{12}$")


class SharedReportsError(Exception):
    """API-safe error for team shared report operations."""

    def __init__(self, code: str, status: int = 400, message: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.message = message or code


def _clean_text(value: Any, *, field: str, max_len: int, required: bool) -> str:
    if value is None:
        if required:
            raise SharedReportsError("invalid_request", 422, f"{field} is required")
        return ""
    if not isinstance(value, str):
        raise SharedReportsError("invalid_request", 422, f"{field} must be a string")
    cleaned = value.strip()
    if any(ord(ch) < 32 and ch not in {"\n", "\t"} for ch in cleaned):
        raise SharedReportsError("invalid_request", 422, f"{field} contains control characters")
    if required and not cleaned:
        raise SharedReportsError("invalid_request", 422, f"{field} cannot be empty")
    if len(cleaned) > max_len:
        raise SharedReportsError("invalid_request", 422, f"{field} exceeds length limit")
    return cleaned


def _clean_symbols(values: Any) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise SharedReportsError("invalid_request", 422, "symbols must be a list")
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        sym = _clean_text(raw, field="symbol", max_len=MAX_SYMBOL_LEN, required=False).upper()
        if sym and sym not in seen:
            seen.add(sym)
            out.append(sym)
        if len(out) > MAX_SYMBOLS:
            raise SharedReportsError("invalid_request", 422, "too many symbols")
    return out


def _clean_groups(values: Any) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise SharedReportsError("invalid_request", 422, "target_groups must be a list")
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        g = _clean_text(raw, field="group", max_len=MAX_GROUP_NAME_LEN, required=False)
        if g and g not in seen:
            seen.add(g)
            out.append(g)
        if len(out) > MAX_TARGET_GROUPS:
            raise SharedReportsError("invalid_request", 422, "too many target_groups")
    return out


def _safe_filename(raw: str, *, fallback_stem: str, ext: str) -> str:
    base = Path(raw.replace("\\", "/")).name if raw else ""
    base = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", base).strip(" .")
    if not base:
        base = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", fallback_stem).strip(" .") or "report"
    if not base.lower().endswith(ext):
        stem = Path(base).stem or "report"
        base = f"{stem[: MAX_FILENAME_LEN - len(ext)]}{ext}"
    return base[:MAX_FILENAME_LEN]


def _can_view(item: dict[str, Any], *, user_group: str | None, is_admin: bool) -> bool:
    if is_admin:
        return True
    groups = item.get("target_groups") or []
    if not groups:
        return True
    clean_group = (user_group or "").strip()
    return bool(clean_group and clean_group in groups)


class SharedReportsStore:
    """Gateway-level read-only team report archive at `<shared_root>/shared_reports/`."""

    def __init__(self, root: Path, *, clock: Callable[[], float] = time.time):
        self.root = Path(root).absolute() / "shared_reports"
        self.index_path = self.root / "index.json"
        self.blobs_dir = self.root / "blobs"
        self.clock = clock
        self._lock = threading.Lock()

    def _ensure_safe_dir(self, directory: Path) -> None:
        if ".." in directory.parts:
            raise SharedReportsError("shared_reports_unsafe", 503)
        for parent in (*reversed(directory.parents), directory):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise SharedReportsError("shared_reports_unsafe", 503)

    def _load_locked(self) -> list[dict[str, Any]]:
        self._ensure_safe_dir(self.root)
        if not self.index_path.exists() and not self.index_path.is_symlink():
            return []
        info = self.index_path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SharedReportsError("shared_reports_unsafe", 503)
        try:
            raw = self.index_path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else []
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            log.error("shared_reports_read_failed", error_type=type(exc).__name__)
            raise SharedReportsError("shared_reports_corrupt", 503) from exc
        items = data.get("items", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise SharedReportsError("shared_reports_corrupt", 503)
        return [dict(item) for item in items if isinstance(item, dict)]

    def _save_locked(self, items: list[dict[str, Any]]) -> None:
        self._ensure_safe_dir(self.root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.index_path.is_symlink():
            raise SharedReportsError("shared_reports_unsafe", 503)
        fd, tmp_name = tempfile.mkstemp(prefix=".index-", dir=self.root)
        descriptor_open = True
        try:
            if os.name == "posix":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                descriptor_open = False
                json.dump({"items": items}, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, self.index_path)
        finally:
            if descriptor_open:
                with contextlib.suppress(OSError):
                    os.close(fd)
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)

    def _blob_path(self, report_id: str, ext: str) -> Path:
        if not _SAFE_ID_RE.match(report_id):
            raise SharedReportsError("shared_report_not_found", 404)
        clean_ext = ext if ext in {".md", ".txt", ".pdf"} else ".md"
        return self.blobs_dir / f"{report_id}{clean_ext}"

    def _write_blob_locked(self, report_id: str, ext: str, payload: bytes) -> None:
        self._ensure_safe_dir(self.blobs_dir)
        self.blobs_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        dest = self._blob_path(report_id, ext)
        if dest.is_symlink():
            raise SharedReportsError("shared_reports_unsafe", 503)
        fd, tmp_name = tempfile.mkstemp(prefix=f".{report_id}-", dir=self.blobs_dir)
        descriptor_open = True
        try:
            if os.name == "posix":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as stream:
                descriptor_open = False
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp_name, dest)
        finally:
            if descriptor_open:
                with contextlib.suppress(OSError):
                    os.close(fd)
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)

    def list_reports(
        self,
        *,
        user_group: str | None = None,
        is_admin: bool = False,
        query: str = "",
        symbol: str = "",
    ) -> list[dict[str, Any]]:
        with self._lock:
            items = self._load_locked()
        visible = [it for it in items if _can_view(it, user_group=user_group, is_admin=is_admin)]
        q = (query or "").strip().lower()
        sym = (symbol or "").strip().upper()
        if sym:
            visible = [
                it for it in visible if sym in [str(s).upper() for s in (it.get("symbols") or [])]
            ]
        if q:
            visible = [
                it
                for it in visible
                if q
                in " ".join(
                    [
                        str(it.get("title") or ""),
                        str(it.get("summary") or ""),
                        str(it.get("author_username") or ""),
                        " ".join(str(s) for s in (it.get("symbols") or [])),
                    ]
                ).lower()
            ]
        visible.sort(key=lambda it: float(it.get("published_at") or 0.0), reverse=True)
        return visible

    def get_report(
        self,
        report_id: str,
        *,
        user_group: str | None = None,
        is_admin: bool = False,
    ) -> tuple[dict[str, Any], bytes]:
        if not _SAFE_ID_RE.match(report_id):
            raise SharedReportsError("shared_report_not_found", 404)
        with self._lock:
            items = self._load_locked()
            target = next((it for it in items if it.get("id") == report_id), None)
            if target is None or not _can_view(target, user_group=user_group, is_admin=is_admin):
                raise SharedReportsError("shared_report_not_found", 404)
            blob = self._blob_path(report_id, str(target.get("ext") or ".md"))
            try:
                info = blob.lstat()
            except FileNotFoundError as exc:
                raise SharedReportsError("shared_report_blob_missing", 404) from exc
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                raise SharedReportsError("shared_reports_unsafe", 503)
            data = blob.read_bytes()
            return dict(target), data

    def publish_report(
        self,
        *,
        title: str,
        summary: str = "",
        symbols: list[str] | None = None,
        kind: str = "markdown",
        ext: str | None = None,
        filename: str = "",
        content_text: str | None = None,
        content_base64: str | None = None,
        content_bytes: bytes | None = None,
        target_groups: list[str] | None = None,
        author_id: str,
        author_username: str,
    ) -> dict[str, Any]:
        clean_kind = (kind or "markdown").strip().lower()
        if clean_kind not in {"markdown", "pdf"}:
            raise SharedReportsError(
                "unsupported_extension", 400, "only markdown and pdf supported"
            )

        if clean_kind == "pdf":
            clean_ext = ".pdf"
            if content_bytes is not None:
                raw_bytes = bytes(content_bytes)
            elif content_base64 is not None:
                try:
                    raw_bytes = base64.b64decode(content_base64, validate=True)
                except (ValueError, binascii.Error) as exc:
                    raise SharedReportsError(
                        "invalid_request", 422, "invalid base64 payload"
                    ) from exc
            else:
                raise SharedReportsError("invalid_request", 422, "pdf content is required")
            if not raw_bytes:
                raise SharedReportsError("invalid_request", 422, "pdf content is empty")
            if len(raw_bytes) > MAX_PDF_BYTES:
                raise SharedReportsError("file_too_large", 413, "PDF exceeds 15 MB limit")
            if not raw_bytes.startswith(b"%PDF-"):
                raise SharedReportsError("invalid_request", 422, "invalid PDF file header")
        else:
            raw_ext = (ext or "").strip().lower()
            clean_ext = ".txt" if raw_ext == ".txt" else ".md"
            if content_bytes is not None:
                raw_bytes = bytes(content_bytes)
            elif content_text is not None:
                raw_bytes = content_text.encode("utf-8")
            else:
                raise SharedReportsError("invalid_request", 422, "markdown content is required")
            if not raw_bytes.strip():
                raise SharedReportsError("invalid_request", 422, "markdown content is empty")
            if len(raw_bytes) > MAX_MARKDOWN_BYTES:
                raise SharedReportsError("file_too_large", 413, "Markdown exceeds 2 MB limit")

        fallback_title = Path(filename).stem if filename else ""
        clean_title = _clean_text(
            title or fallback_title, field="title", max_len=MAX_TITLE_LEN, required=True
        )
        clean_summary = _clean_text(
            summary, field="summary", max_len=MAX_SUMMARY_LEN, required=False
        )
        clean_symbols = _clean_symbols(symbols)
        clean_groups = _clean_groups(target_groups)
        safe_name = _safe_filename(filename, fallback_stem=clean_title, ext=clean_ext)
        report_id = f"trep_{uuid.uuid4().hex[:12]}"
        now = float(self.clock())

        with self._lock:
            items = self._load_locked()
            if len(items) >= MAX_TEAM_REPORTS:
                raise SharedReportsError("shared_reports_limit_reached", 409)
            self._write_blob_locked(report_id, clean_ext, raw_bytes)
            record = {
                "id": report_id,
                "title": clean_title,
                "summary": clean_summary,
                "symbols": clean_symbols,
                "kind": clean_kind,
                "ext": clean_ext,
                "filename": safe_name,
                "size": len(raw_bytes),
                "author_id": str(author_id)[:64],
                "author_username": str(author_username)[:64],
                "target_groups": clean_groups,
                "published_at": now,
            }
            items.insert(0, record)
            self._save_locked(items)
            log.info(
                "shared_report_published",
                report_id=report_id,
                kind=clean_kind,
                size=len(raw_bytes),
                author=author_username,
            )
            return dict(record)

    def delete_report(
        self,
        report_id: str,
        *,
        actor_id: str,
        is_admin: bool = False,
    ) -> None:
        if not _SAFE_ID_RE.match(report_id):
            raise SharedReportsError("shared_report_not_found", 404)
        with self._lock:
            items = self._load_locked()
            target = next((it for it in items if it.get("id") == report_id), None)
            if target is None:
                raise SharedReportsError("shared_report_not_found", 404)
            if not is_admin and str(target.get("author_id") or "") != str(actor_id):
                raise SharedReportsError("report_delete_forbidden", 403)
            kept = [it for it in items if it.get("id") != report_id]
            self._save_locked(kept)
            blob = self._blob_path(report_id, str(target.get("ext") or ".md"))
            with contextlib.suppress(OSError):
                if blob.exists() and not blob.is_symlink():
                    blob.unlink()
            log.info("shared_report_deleted", report_id=report_id, actor_id=actor_id)
