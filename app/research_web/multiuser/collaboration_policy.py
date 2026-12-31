"""Pure standard-library collaboration RBAC, optimistic locking, and upload/CSV safety helpers.

Provides deterministic, zero-dependency primitives shared by multiuser collaboration and
gateway security boundaries:
- Unified ``Owner / Editor / Viewer`` workspace RBAC policy
- Optimistic-lock ``version`` assertion producing structured HTTP 409 conflict payloads
- Structured audit-entry builder (``actor_id / resource / action / timestamp``)
- Strict ``X-Request-Id`` validation/generation (``^[A-Za-z0-9._-]{1,64}$``)
- Excel/CSV formula injection sanitization
- File upload magic-byte verification (PDF/ZIP/DOCX/XLSX/PNG/JPEG/UTF-8 text)
"""

from __future__ import annotations

import io
import re
import secrets
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any

REQUEST_ID_HEADER = "X-Request-Id"
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}\Z", re.ASCII)

CSV_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r")

_TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".log"}
)
_ZIP_MAGICS: tuple[bytes, ...] = (
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"PK\x07\x08",
)
_BINARY_SIGNATURES: tuple[bytes, ...] = (
    b"%PDF-",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"PK\x07\x08",
    b"\x7fELF",
    b"MZ",
    b"\xca\xfe\xba\xbe",
    b"\xcf\xfa\xed\xfe",
    b"\xce\xfa\xed\xfe",
    b"\x1f\x8b\x08",
)

_READ_ACTIONS: frozenset[str] = frozenset({"read", "view", "list", "export", "audit"})
_EDIT_ACTIONS: frozenset[str] = frozenset(
    {"edit", "write", "create", "update", "accept", "decline", "execute", "comment"}
)
_ADMIN_ACTIONS: frozenset[str] = frozenset(
    {
        "admin",
        "delete",
        "soft_delete",
        "restore",
        "offer",
        "transfer",
        "manage_members",
        "approve",
        "offboard",
    }
)


class WorkspaceRole(str, Enum):
    """Canonical collaborative workspace roles ordered from highest to lowest privilege."""

    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


def normalize_role(role: WorkspaceRole | str | None) -> WorkspaceRole | None:
    """Normalize a role value to ``WorkspaceRole``, returning ``None`` for invalid inputs."""
    if isinstance(role, WorkspaceRole):
        return role
    if not isinstance(role, str):
        return None
    cleaned = role.strip().lower()
    try:
        return WorkspaceRole(cleaned)
    except ValueError:
        return None


def resolve_workspace_role(
    *,
    account_role: str | None = None,
    is_owner: bool = False,
    is_member: bool = False,
    explicit_role: WorkspaceRole | str | None = None,
) -> WorkspaceRole | None:
    """Resolve effective ``WorkspaceRole`` from account privilege, ownership, and explicit grant."""
    if isinstance(account_role, str) and account_role.strip().lower() == "admin":
        return WorkspaceRole.OWNER
    normalized_explicit = normalize_role(explicit_role)
    if normalized_explicit is not None:
        return normalized_explicit
    if is_owner:
        return WorkspaceRole.OWNER
    if is_member:
        return WorkspaceRole.EDITOR
    return None


def can_read(role: WorkspaceRole | str | None) -> bool:
    """Return True if ``role`` grants read access (Owner, Editor, or Viewer)."""
    normalized = normalize_role(role)
    return normalized in (WorkspaceRole.OWNER, WorkspaceRole.EDITOR, WorkspaceRole.VIEWER)


def can_edit(role: WorkspaceRole | str | None) -> bool:
    """Return True if ``role`` grants write/collaboration access (Owner or Editor)."""
    normalized = normalize_role(role)
    return normalized in (WorkspaceRole.OWNER, WorkspaceRole.EDITOR)


def can_admin(role: WorkspaceRole | str | None) -> bool:
    """Return True if ``role`` grants administrative/destructive access (Owner only)."""
    return normalize_role(role) is WorkspaceRole.OWNER


def can_perform(role: WorkspaceRole | str | None, action: str) -> bool:
    """Evaluate a named RBAC action fail-closed against ``WorkspaceRole``."""
    if not isinstance(action, str):
        return False
    normalized_action = action.strip().lower()
    if normalized_action in _READ_ACTIONS:
        return can_read(role)
    if normalized_action in _EDIT_ACTIONS:
        return can_edit(role)
    if normalized_action in _ADMIN_ACTIONS:
        return can_admin(role)
    return False


class OptimisticLockConflictError(Exception):
    """Raised when an expected optimistic-lock version does not match current state."""

    code: str = "version_conflict"
    status: int = 409

    def __init__(
        self,
        *,
        current_version: int,
        expected_version: int,
        resource: str | None = None,
        message: str | None = None,
    ) -> None:
        self.current_version = current_version
        self.expected_version = expected_version
        self.resource = resource
        self.message = (
            message
            or f"版本冲突：当前版本为 {current_version}，期望版本为 {expected_version}，请刷新后重试。"
        )
        super().__init__(self.message)

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "current_version": self.current_version,
            "expected_version": self.expected_version,
        }
        if self.resource:
            payload["resource"] = self.resource
        return payload


def assert_optimistic_version(
    current: int,
    expected: int | None,
    *,
    resource: str | None = None,
) -> int:
    """Verify optimistic-lock ``expected`` matches ``current``; ``None`` preserves backward compat."""
    if type(current) is not int or current < 0:
        raise ValueError("current_version must be a non-negative integer")
    if expected is None:
        return current
    if type(expected) is not int or expected < 0 or current != expected:
        expected_val = expected if type(expected) is int else -1
        raise OptimisticLockConflictError(
            current_version=current,
            expected_version=expected_val,
            resource=resource,
        )
    return current


def next_optimistic_version(current: int) -> int:
    """Return the next monotonic optimistic-lock version number."""
    if type(current) is not int or current < 0:
        raise ValueError("current_version must be a non-negative integer")
    return current + 1


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class AuditEntry:
    """Structured collaboration/security audit record without secret fields."""

    actor_id: str
    resource: str
    action: str
    timestamp: str
    detail: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "actor_id": self.actor_id,
            "resource": self.resource,
            "action": self.action,
            "timestamp": self.timestamp,
        }
        if self.detail is not None:
            payload["detail"] = dict(self.detail)
        return payload


def build_audit_entry(
    actor_id: str,
    resource: str,
    action: str,
    *,
    timestamp: str | None = None,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construct a validated, JSON-serializable audit trail dictionary."""
    clean_actor = str(actor_id or "").strip()[:128]
    clean_resource = str(resource or "").strip()[:256]
    clean_action = str(action or "").strip()[:128]
    ts = timestamp.strip() if isinstance(timestamp, str) and timestamp.strip() else utc_now_iso()
    entry = AuditEntry(
        actor_id=clean_actor,
        resource=clean_resource,
        action=clean_action,
        timestamp=ts,
        detail=dict(detail) if detail is not None else None,
    )
    return entry.to_dict()


def resolve_request_id(raw: str | None) -> str:
    """Preserve a valid ``X-Request-Id`` header value or mint a safe replacement."""
    if isinstance(raw, str):
        candidate = raw.strip()
        if candidate and REQUEST_ID_PATTERN.fullmatch(candidate):
            return candidate
    return f"req-{secrets.token_hex(12)}"


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize Excel/spreadsheet formula injection by escaping dangerous leading chars."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if text[0] in CSV_FORMULA_PREFIXES:
        return "'" + text
    stripped = text.lstrip(" ")
    if stripped and stripped[0] in CSV_FORMULA_PREFIXES:
        return "'" + text
    return text


def sanitize_csv_row(row: Sequence[Any]) -> list[str]:
    """Sanitize every cell in a CSV row against formula injection."""
    return [sanitize_csv_cell(cell) for cell in row]


class UploadValidationError(ValueError):
    """Raised when uploaded file bytes fail magic-byte or format integrity verification."""

    status: int = 422

    def __init__(self, code: str, message: str, *, filename: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.filename = filename


@dataclass(frozen=True)
class UploadValidationResult:
    """Result of upload magic-byte inspection."""

    ok: bool
    detected_type: str
    extension: str
    reason: str | None = None


def _fail_upload(
    code: str,
    message: str,
    *,
    filename: str,
    extension: str,
    raise_on_error: bool,
) -> UploadValidationResult:
    if raise_on_error:
        raise UploadValidationError(code, message, filename=filename)
    return UploadValidationResult(
        ok=False,
        detected_type="invalid",
        extension=extension,
        reason=code,
    )


def _has_zip_magic(data: bytes) -> bool:
    return any(data.startswith(sig) for sig in _ZIP_MAGICS)


def _validate_ooxml_archive(data: bytes, expected_prefix: str) -> tuple[bool, str]:
    """Verify OOXML ZIP prefix and, when full archive bytes are supplied, internal structure."""
    if not _has_zip_magic(data):
        return False, "magic_byte_mismatch"
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            names = set(zf.namelist())
    except zipfile.BadZipFile:
        # Callers may pass only a leading header slice (e.g. first 64..512 bytes) without
        # the ZIP central directory at EOF. Accept truncated slices only if they lack EOCD.
        if b"PK\x05\x06" in data:
            return False, "invalid_ooxml_archive"
        return True, "ok"
    if "[Content_Types].xml" not in names:
        return False, "invalid_ooxml_archive"
    if not any(name.startswith(expected_prefix) for name in names):
        return False, "invalid_ooxml_archive"
    return True, "ok"


def validate_upload_magic_bytes(
    filename: str,
    head_bytes: bytes,
    *,
    raise_on_error: bool = True,
) -> UploadValidationResult:
    """Verify uploaded file header bytes match the declared extension (PDF/ZIP/DOCX/XLSX/PNG/JPEG/UTF-8)."""
    if not isinstance(filename, str) or not filename.strip():
        return _fail_upload(
            "invalid_filename",
            "文件名不能为空。",
            filename="",
            extension="",
            raise_on_error=raise_on_error,
        )
    clean_name = Path(filename.strip()).name
    extension = Path(clean_name).suffix.lower()
    if not isinstance(head_bytes, (bytes, bytearray)) or len(head_bytes) == 0:
        return _fail_upload(
            "empty_upload",
            "上传文件内容为空。",
            filename=clean_name,
            extension=extension,
            raise_on_error=raise_on_error,
        )
    raw = bytes(head_bytes)

    if extension == ".pdf":
        if not raw.startswith(b"%PDF-"):
            return _fail_upload(
                "magic_byte_mismatch",
                "文件头不符合 PDF 魔数签名。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        return UploadValidationResult(ok=True, detected_type="pdf", extension=extension)

    if extension == ".png":
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            return _fail_upload(
                "magic_byte_mismatch",
                "文件头不符合 PNG 魔数签名。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        return UploadValidationResult(ok=True, detected_type="png", extension=extension)

    if extension in (".jpg", ".jpeg"):
        if not raw.startswith(b"\xff\xd8\xff"):
            return _fail_upload(
                "magic_byte_mismatch",
                "文件头不符合 JPEG 魔数签名。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        return UploadValidationResult(ok=True, detected_type="jpeg", extension=extension)

    if extension == ".zip":
        if not _has_zip_magic(raw):
            return _fail_upload(
                "magic_byte_mismatch",
                "文件头不符合 ZIP 魔数签名。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        return UploadValidationResult(ok=True, detected_type="zip", extension=extension)

    if extension == ".docx":
        ok, code = _validate_ooxml_archive(raw, "word/")
        if not ok:
            return _fail_upload(
                code,
                "文件内容不符合 DOCX/OOXML 归档格式。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        return UploadValidationResult(ok=True, detected_type="docx", extension=extension)

    if extension == ".xlsx":
        ok, code = _validate_ooxml_archive(raw, "xl/")
        if not ok:
            return _fail_upload(
                code,
                "文件内容不符合 XLSX/OOXML 归档格式。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        return UploadValidationResult(ok=True, detected_type="xlsx", extension=extension)

    if extension in _TEXT_EXTENSIONS:
        if b"\x00" in raw or any(raw.startswith(sig) for sig in _BINARY_SIGNATURES):
            return _fail_upload(
                "magic_byte_mismatch",
                "文本文件包含二进制签名或空字节，已拒绝。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        sample = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
        try:
            sample.decode("utf-8")
        except UnicodeDecodeError:
            return _fail_upload(
                "invalid_utf8_text",
                "文本文件不是有效的 UTF-8 编码。",
                filename=clean_name,
                extension=extension,
                raise_on_error=raise_on_error,
            )
        return UploadValidationResult(ok=True, detected_type="text", extension=extension)

    return _fail_upload(
        "unsupported_file_type",
        f"不支持的上传文件类型：{extension or '(无扩展名)'}",
        filename=clean_name,
        extension=extension,
        raise_on_error=raise_on_error,
    )


__all__ = [
    "CSV_FORMULA_PREFIXES",
    "REQUEST_ID_HEADER",
    "REQUEST_ID_PATTERN",
    "AuditEntry",
    "OptimisticLockConflictError",
    "UploadValidationError",
    "UploadValidationResult",
    "WorkspaceRole",
    "assert_optimistic_version",
    "build_audit_entry",
    "can_admin",
    "can_edit",
    "can_perform",
    "can_read",
    "next_optimistic_version",
    "normalize_role",
    "resolve_request_id",
    "resolve_workspace_role",
    "sanitize_csv_cell",
    "sanitize_csv_row",
    "utc_now_iso",
    "validate_upload_magic_bytes",
]
