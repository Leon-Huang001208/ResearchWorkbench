"""Thread-safe atomic JSON store for team shared read-only templates (skills & reports)."""

from __future__ import annotations

import contextlib
import json
import os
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

ALLOWED_TEMPLATE_KINDS = frozenset({"skill", "report_template"})
MAX_SHARED_TEMPLATES = 500
MAX_TITLE_LENGTH = 120
MAX_SUMMARY_LENGTH = 400
MAX_CATEGORY_LENGTH = 64
MAX_CONTENT_LENGTH = 131072


class SharedTemplatesError(Exception):
    """API-safe error for team shared templates operations."""

    def __init__(self, code: str, status: int = 400, message: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.message = message or code


def _clean_text(value: Any, *, field: str, max_len: int, required: bool) -> str:
    if value is None:
        if required:
            raise SharedTemplatesError("invalid_request", 422, f"{field} is required")
        return ""
    if not isinstance(value, str):
        raise SharedTemplatesError("invalid_request", 422, f"{field} must be a string")
    cleaned = value.strip()
    if required and not cleaned:
        raise SharedTemplatesError("invalid_request", 422, f"{field} cannot be empty")
    if len(cleaned) > max_len:
        raise SharedTemplatesError("invalid_request", 422, f"{field} exceeds length limit")
    return cleaned


class SharedTemplatesStore:
    """Gateway-level store at `<shared_root>/shared_templates.json`."""

    def __init__(self, root: Path, *, clock: Callable[[], float] = time.time):
        self.root = Path(root).absolute()
        self.path = self.root / "shared_templates.json"
        self.clock = clock
        self._lock = threading.Lock()

    def _ensure_safe_root(self) -> None:
        if ".." in self.root.parts:
            raise SharedTemplatesError("shared_templates_unsafe", 503)
        for parent in (*reversed(self.root.parents), self.root):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise SharedTemplatesError("shared_templates_unsafe", 503)

    def _validate_target_for_read(self) -> bool:
        self._ensure_safe_root()
        if not self.path.exists() and not self.path.is_symlink():
            return False
        info = self.path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SharedTemplatesError("shared_templates_unsafe", 503)
        return True

    def _load_locked(self) -> list[dict[str, Any]]:
        if not self._validate_target_for_read():
            return []
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else []
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            log.error("shared_templates_read_failed", error_type=type(exc).__name__)
            raise SharedTemplatesError("shared_templates_corrupt", 503) from exc
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            items = data["items"]
        elif isinstance(data, list):
            items = data
        else:
            raise SharedTemplatesError("shared_templates_corrupt", 503)
        return [dict(item) for item in items if isinstance(item, dict)]

    def _save_locked(self, items: list[dict[str, Any]]) -> None:
        self._ensure_safe_root()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.name == "posix":
            root_mode = stat.S_IMODE(self.root.lstat().st_mode)
            if root_mode & 0o077:
                os.chmod(self.root, 0o700)
        if self.path.is_symlink():
            raise SharedTemplatesError("shared_templates_unsafe", 503)

        fd, tmp_name = tempfile.mkstemp(prefix=f".{self.path.name}-", dir=self.root)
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
            if os.name != "posix":
                os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, self.path)
        except Exception as exc:
            if descriptor_open:
                with contextlib.suppress(OSError):
                    os.close(fd)
            with contextlib.suppress(OSError):
                Path(tmp_name).unlink(missing_ok=True)
            if isinstance(exc, SharedTemplatesError):
                raise
            log.error("shared_templates_write_failed", error_type=type(exc).__name__)
            raise SharedTemplatesError("shared_templates_write_failed", 503) from exc

    def list_templates(
        self,
        kind: str | None = None,
        *,
        user_group: str | None = None,
        is_admin: bool = True,
    ) -> list[dict[str, Any]]:
        if kind is not None and kind not in ALLOWED_TEMPLATE_KINDS:
            raise SharedTemplatesError("invalid_template_kind", 422)
        with self._lock:
            items = self._load_locked()
        if kind is not None:
            items = [item for item in items if item.get("kind") == kind]
        if not is_admin:
            clean_group = (user_group or "").strip()
            items = [
                item
                for item in items
                if not item.get("target_groups")
                or (clean_group and clean_group in item["target_groups"])
            ]
        items.sort(
            key=lambda item: (-float(item.get("updated_at") or 0.0), str(item.get("id") or ""))
        )
        return [dict(item) for item in items]

    def create_template(
        self,
        *,
        kind: str,
        title: str,
        content: str,
        summary: str = "",
        category: str = "",
        target_groups: list[str] | None = None,
        published_by: str,
    ) -> dict[str, Any]:
        if kind not in ALLOWED_TEMPLATE_KINDS:
            raise SharedTemplatesError("invalid_template_kind", 422)
        clean_title = _clean_text(title, field="title", max_len=MAX_TITLE_LENGTH, required=True)
        clean_summary = _clean_text(
            summary, field="summary", max_len=MAX_SUMMARY_LENGTH, required=False
        )
        clean_category = _clean_text(
            category, field="category", max_len=MAX_CATEGORY_LENGTH, required=False
        )
        clean_publisher = _clean_text(published_by, field="published_by", max_len=64, required=True)
        clean_groups: list[str] = []
        if target_groups:
            seen: set[str] = set()
            for raw in target_groups[:20]:
                g = _clean_text(raw, field="group", max_len=32, required=False)
                if g and g not in seen:
                    seen.add(g)
                    clean_groups.append(g)
        if not isinstance(content, str) or not content.strip():
            raise SharedTemplatesError("invalid_request", 422, "content cannot be empty")
        if len(content) > MAX_CONTENT_LENGTH:
            raise SharedTemplatesError("invalid_request", 422, "content exceeds length limit")

        now = float(self.clock())
        item = {
            "id": f"tpl_{uuid.uuid4().hex[:12]}",
            "kind": kind,
            "title": clean_title,
            "summary": clean_summary,
            "category": clean_category,
            "target_groups": clean_groups,
            "content": content,
            "published_by": clean_publisher,
            "updated_at": now,
        }
        with self._lock:
            items = self._load_locked()
            if len(items) >= MAX_SHARED_TEMPLATES:
                raise SharedTemplatesError("shared_templates_limit_reached", 409)
            items.insert(0, item)
            self._save_locked(items)
        log.info("shared_template_published", template_id=item["id"], kind=kind)
        return dict(item)

    def delete_template(self, template_id: str) -> bool:
        if (
            not isinstance(template_id, str)
            or not template_id.strip()
            or len(template_id) > 64
            or "/" in template_id
            or "\\" in template_id
        ):
            raise SharedTemplatesError("template_not_found", 404)
        target_id = template_id.strip()
        with self._lock:
            items = self._load_locked()
            remaining = [item for item in items if item.get("id") != target_id]
            if len(remaining) == len(items):
                raise SharedTemplatesError("template_not_found", 404)
            self._save_locked(remaining)
        log.info("shared_template_deleted", template_id=target_id)
        return True
