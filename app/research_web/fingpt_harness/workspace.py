"""Per-session isolated workspace manager with strict path traversal protection."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from core.observability import get_logger

from .events import HarnessRuntimeError, workspace_file_payload

log = get_logger(__name__)

WORKSPACE_SUBDIRS = ("uploads", "references", "artifacts")
MAX_PREVIEW_BYTES = 512 * 1024
MAX_SCAN_FILES = 500
IGNORED_NAMES = frozenset({".DS_Store", "__pycache__", ".git", ".pytest_cache", ".venv"})
TEXT_PREVIEW_EXTENSIONS = frozenset(
    {
        ".md",
        ".txt",
        ".py",
        ".csv",
        ".tsv",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".sql",
        ".html",
        ".htm",
        ".svg",
        ".js",
        ".ts",
        ".mjs",
        ".sh",
        ".log",
    }
)
IMAGE_PREVIEW_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"})


@dataclass(frozen=True)
class ModePermissionPolicy:
    mode: str
    allow_write_artifacts: bool
    allow_python_exec: bool
    codex_sandbox: str
    claude_permission_mode: str
    agy_mode: str
    description: str


def mode_permission_policy(mode: str) -> ModePermissionPolicy:
    normalized = str(mode or "quick").strip().lower()
    if normalized == "quick":
        return ModePermissionPolicy(
            mode="quick",
            allow_write_artifacts=False,
            allow_python_exec=False,
            codex_sandbox="read-only",
            claude_permission_mode="plan",
            agy_mode="plan",
            description="只读偏向：优先 DataHub 与联网直出结论，限制繁重写盘脚本。",
        )
    if normalized == "deep":
        return ModePermissionPolicy(
            mode="deep",
            allow_write_artifacts=True,
            allow_python_exec=True,
            codex_sandbox="workspace-write",
            claude_permission_mode="acceptEdits",
            agy_mode="accept-edits",
            description="研究模式：允许在会话工作区内编写 Python 验算、研究笔记与图表。",
        )
    if normalized == "agent":
        return ModePermissionPolicy(
            mode="agent",
            allow_write_artifacts=True,
            allow_python_exec=True,
            codex_sandbox="workspace-write",
            claude_permission_mode="acceptEdits",
            agy_mode="auto",
            description="Agent 模式：允许在会话工作区内执行多步骤计划、Python 验算、图表绘制与多文件报告生成。",
        )
    raise HarnessRuntimeError(f"不支持的研究模式：{mode}", "invalid_research_mode", 422)


def _is_reparse_or_symlink(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & reparse_flag)


def _guess_mime(path: Path) -> str:
    ext = path.suffix.lower()
    overrides = {
        ".md": "text/markdown; charset=utf-8",
        ".py": "text/x-python; charset=utf-8",
        ".csv": "text/csv; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    }
    if ext in overrides:
        return overrides[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _categorize_rel_path(rel_posix: str) -> str:
    head = PurePosixPath(rel_posix).parts[0] if rel_posix else ""
    if head in WORKSPACE_SUBDIRS:
        return head
    return "artifacts"


class SessionWorkspace:
    """Isolated <session_root>/workspace/{uploads,references,artifacts} manager."""

    def __init__(self, session_id: str, session_root: Path):
        self.session_id = session_id
        self.session_root = session_root.resolve()
        self.root = self.session_root / "workspace"
        self.ensure_layout()

    def ensure_layout(self) -> Path:
        if _is_reparse_or_symlink(self.session_root):
            raise HarnessRuntimeError("会话目录安全校验失败", "workspace_path_denied", 403)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if _is_reparse_or_symlink(self.root):
            raise HarnessRuntimeError("工作区目录非法链接", "workspace_path_denied", 403)
        for sub in WORKSPACE_SUBDIRS:
            child = self.root / sub
            child.mkdir(exist_ok=True, mode=0o700)
            if _is_reparse_or_symlink(child):
                raise HarnessRuntimeError("工作区子目录非法链接", "workspace_path_denied", 403)
        return self.root

    def resolve_safe_path(self, rel_path: str, *, must_exist: bool = True) -> Path:
        """Strictly validate a workspace-relative path against traversal, absolute paths, and symlinks."""
        if not isinstance(rel_path, str):
            raise HarnessRuntimeError("文件路径非法", "workspace_path_denied", 403)
        raw = rel_path.strip()
        if (
            not raw
            or "\x00" in raw
            or "\\" in raw
            or raw.startswith(("/", "~"))
            or re.match(r"^[A-Za-z]:", raw)
        ):
            log.warning("fingpt_workspace_path_rejected", session_id=self.session_id)
            raise HarnessRuntimeError("禁止访问会话工作区之外的路径", "workspace_path_denied", 403)

        posix = PurePosixPath(raw)
        parts = posix.parts
        if not parts or any(part in {"", ".", ".."} or part.startswith(".rwb-") for part in parts):
            log.warning("fingpt_workspace_traversal_rejected", session_id=self.session_id)
            raise HarnessRuntimeError("路径穿越被拒绝", "workspace_path_denied", 403)

        trusted_root = self.root.resolve(strict=True)
        current = trusted_root
        for part in parts:
            current = current / part
            if _is_reparse_or_symlink(current):
                log.warning("fingpt_workspace_symlink_rejected", session_id=self.session_id)
                raise HarnessRuntimeError("禁止读取符号链接文件", "workspace_path_denied", 403)

        resolved = current.resolve(strict=False)
        if not resolved.is_relative_to(trusted_root) or resolved == trusted_root:
            log.warning("fingpt_workspace_escape_rejected", session_id=self.session_id)
            raise HarnessRuntimeError("禁止越界访问工作区路径", "workspace_path_denied", 403)

        if must_exist:
            if not resolved.exists() or not resolved.is_file():
                raise HarnessRuntimeError("工作区文件不存在", "workspace_file_not_found", 404)
            info = resolved.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise HarnessRuntimeError("仅允许访问普通文件", "workspace_path_denied", 403)
        return resolved

    def _iter_workspace_files(self) -> list[tuple[str, Path, os.stat_result]]:
        self.ensure_layout()
        trusted_root = self.root.resolve(strict=True)
        found: list[tuple[str, Path, os.stat_result]] = []
        for dirpath, dirnames, filenames in os.walk(trusted_root, topdown=True, followlinks=False):
            current_dir = Path(dirpath)
            dirnames[:] = sorted(
                d
                for d in dirnames
                if d not in IGNORED_NAMES
                and not d.startswith(".")
                and not _is_reparse_or_symlink(current_dir / d)
            )
            for fname in sorted(filenames):
                if fname in IGNORED_NAMES or fname.startswith("."):
                    continue
                candidate = current_dir / fname
                if _is_reparse_or_symlink(candidate):
                    continue
                try:
                    info = candidate.lstat()
                except OSError:
                    continue
                if not stat.S_ISREG(info.st_mode):
                    continue
                rel = candidate.relative_to(trusted_root).as_posix()
                found.append((rel, candidate, info))
                if len(found) >= MAX_SCAN_FILES:
                    return found
        return found

    def snapshot(self) -> dict[str, tuple[int, int]]:
        """Capture lightweight (mtime_ns, size) signature for every file in workspace."""
        snap: dict[str, tuple[int, int]] = {}
        for rel, _, info in self._iter_workspace_files():
            snap[rel] = (info.st_mtime_ns, info.st_size)
        return snap

    def list_files(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for rel, path, info in self._iter_workspace_files():
            items.append(
                workspace_file_payload(
                    self.session_id,
                    rel_path=rel,
                    name=path.name,
                    category=_categorize_rel_path(rel),
                    size_bytes=info.st_size,
                    mime_type=_guess_mime(path),
                    modified_at=info.st_mtime,
                )
            )
        items.sort(key=lambda item: (item["category"], -item["modified_at"], item["path"]))
        return items

    def diff_since(self, before: dict[str, tuple[int, int]]) -> list[dict[str, Any]]:
        """Return workspace files created or modified since the given snapshot."""
        changed: list[dict[str, Any]] = []
        for rel, path, info in self._iter_workspace_files():
            prev = before.get(rel)
            sig = (info.st_mtime_ns, info.st_size)
            if prev is None:
                op = "created"
            elif prev != sig:
                op = "updated"
            else:
                continue
            changed.append(
                workspace_file_payload(
                    self.session_id,
                    rel_path=rel,
                    name=path.name,
                    category=_categorize_rel_path(rel),
                    size_bytes=info.st_size,
                    mime_type=_guess_mime(path),
                    modified_at=info.st_mtime,
                    op=op,
                )
            )
        return changed

    def read_preview(self, rel_path: str, *, max_bytes: int = MAX_PREVIEW_BYTES) -> dict[str, Any]:
        target = self.resolve_safe_path(rel_path, must_exist=True)
        info = target.lstat()
        mime = _guess_mime(target)
        ext = target.suffix.lower()
        rel_posix = target.relative_to(self.root.resolve(strict=True)).as_posix()
        base = workspace_file_payload(
            self.session_id,
            rel_path=rel_posix,
            name=target.name,
            category=_categorize_rel_path(rel_posix),
            size_bytes=info.st_size,
            mime_type=mime,
            modified_at=info.st_mtime,
        )
        if ext in TEXT_PREVIEW_EXTENSIONS:
            with target.open("rb") as stream:
                raw = stream.read(max_bytes + 1)
            truncated = len(raw) > max_bytes
            text = raw[:max_bytes].decode("utf-8", errors="replace")
            return {
                **base,
                "preview_kind": "text",
                "content": text,
                "truncated": truncated,
            }
        if ext in IMAGE_PREVIEW_EXTENSIONS:
            return {
                **base,
                "preview_kind": "image",
                "content": None,
                "truncated": False,
            }
        return {
            **base,
            "preview_kind": "binary",
            "content": None,
            "truncated": False,
        }

    def file_sha256(self, rel_path: str) -> str:
        target = self.resolve_safe_path(rel_path, must_exist=True)
        digest = hashlib.sha256()
        with target.open("rb") as stream:
            while chunk := stream.read(65536):
                digest.update(chunk)
        return digest.hexdigest()
