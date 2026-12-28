"""Per-session isolated workspace manager with strict path traversal protection."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import re
import stat
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from .events import HarnessRuntimeError, workspace_file_payload

log = get_logger(__name__)

WORKSPACE_SUBDIRS = ("uploads", "references", "artifacts")
INPUT_CATEGORIES = frozenset({"uploads", "references"})
INPUT_MANIFEST_FILENAME = "fingpt_inputs.json"
MAX_PREVIEW_BYTES = 512 * 1024
MAX_SCAN_FILES = 500
MAX_UPLOAD_FILES = 20
MAX_UPLOAD_FILE_BYTES = 30 * 1024 * 1024  # 30 MiB
ALLOWED_UPLOAD_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".xlsx",
        ".xls",
        ".csv",
        ".tsv",
        ".docx",
        ".pptx",
        ".md",
        ".markdown",
        ".txt",
        ".json",
        ".yaml",
        ".yml",
        ".py",
        ".html",
        ".htm",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".svg",
    }
)
_MANIFEST_LOCK = threading.RLock()
IGNORED_NAMES = frozenset(
    {
        ".DS_Store",
        "__pycache__",
        ".git",
        ".pytest_cache",
        ".venv",
        "venv",
        "lib",
        "lib64",
        "site-packages",
        "dist-packages",
        "node_modules",
        ".cache",
        ".matplotlib",
        ".mypy_cache",
        ".ruff_cache",
    }
)
IGNORED_DIR_SUFFIXES = (".dist-info", ".egg-info", ".egg")
IGNORED_EXTENSIONS = frozenset(
    {".so", ".dylib", ".dll", ".pyd", ".pyc", ".pyo", ".pyi", ".whl", ".o", ".a", ".log"}
)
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
LINEAGE_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})
LINEAGE_DATA_EXTENSIONS = frozenset({".csv", ".tsv", ".xlsx", ".json"})
MAX_LINEAGE_SCRIPTS = 40
MAX_LINEAGE_SCRIPT_BYTES = 256 * 1024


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


def _file_extension(name: str) -> str:
    lower = name.lower()
    if lower.endswith(".chart.json"):
        return ".chart.json"
    return PurePosixPath(lower).suffix


def _classify_file_kind(name: str) -> str:
    ext = _file_extension(name)
    if ext == ".chart.json":
        return "chart"
    if ext in {".xlsx", ".xlsm", ".xls", ".csv", ".tsv"}:
        return "spreadsheet"
    if ext in {".md", ".markdown"}:
        return "markdown"
    if ext in IMAGE_PREVIEW_EXTENSIONS:
        return "image"
    if ext == ".pdf":
        return "pdf"
    if ext in {
        ".py",
        ".js",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".jsx",
        ".css",
        ".scss",
        ".html",
        ".htm",
        ".sql",
        ".sh",
    }:
        return "code"
    if ext in {".json", ".yaml", ".yml", ".toml", ".xml"}:
        return "config"
    if ext in {".docx", ".doc", ".pptx", ".ppt", ".txt"}:
        return "document"
    return "binary"


def _format_utc_iso(timestamp: float) -> str:
    return datetime.fromtimestamp(float(timestamp), tz=UTC).isoformat().replace("+00:00", "Z")


def _enrich_file_metadata(payload: dict[str, Any], name: str, modified_at: float) -> dict[str, Any]:
    payload["updated_at"] = _format_utc_iso(modified_at)
    payload["extension"] = _file_extension(name)
    payload["file_kind"] = _classify_file_kind(name)
    return payload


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

    def ensure_artifact_subdir(self, rel_subdir: str) -> Path:
        """Safely create and return an isolated subdirectory strictly inside workspace/artifacts/."""
        self.ensure_layout()
        cleaned = str(rel_subdir or "").strip().strip("/")
        if not cleaned or not cleaned.startswith("artifacts/"):
            raise HarnessRuntimeError(
                "产物子目录必须位于 artifacts/ 内", "workspace_path_denied", 403
            )
        target = self.resolve_safe_path(cleaned, must_exist=False)
        target.mkdir(parents=True, exist_ok=True, mode=0o700)
        if _is_reparse_or_symlink(target):
            raise HarnessRuntimeError("产物子目录非法链接", "workspace_path_denied", 403)
        return target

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
                and not d.lower().endswith(IGNORED_DIR_SUFFIXES)
                and not _is_reparse_or_symlink(current_dir / d)
            )
            for fname in sorted(filenames):
                if (
                    fname in IGNORED_NAMES
                    or fname.startswith(".")
                    or Path(fname).suffix.lower() in IGNORED_EXTENSIONS
                ):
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

    def compute_artifact_lineage(
        self,
        all_files: list[dict[str, Any]],
    ) -> dict[str, dict[str, Any]]:
        """Deterministically link image and .chart.json artifacts to generating artifacts/*.py scripts & data files."""
        image_items = [
            item
            for item in all_files
            if item.get("category") == "artifacts"
            and (
                PurePosixPath(str(item.get("path") or "")).suffix.lower()
                in LINEAGE_IMAGE_EXTENSIONS
                or str(item.get("path") or "").lower().endswith(".chart.json")
            )
        ]
        if not image_items:
            return {}

        script_items = [
            item
            for item in all_files
            if item.get("category") == "artifacts"
            and PurePosixPath(str(item.get("path") or "")).suffix.lower() == ".py"
        ][:MAX_LINEAGE_SCRIPTS]
        if not script_items:
            return {}

        data_items = [
            item
            for item in all_files
            if PurePosixPath(str(item.get("path") or "")).suffix.lower() in LINEAGE_DATA_EXTENSIONS
        ]

        # Read each candidate Python script safely once.
        script_texts: list[tuple[str, str]] = []
        for s_item in script_items:
            s_rel = str(s_item.get("path") or "")
            try:
                target = self.resolve_safe_path(s_rel, must_exist=True)
                with target.open("rb") as stream:
                    raw = stream.read(MAX_LINEAGE_SCRIPT_BYTES)
                text = raw.decode("utf-8", errors="replace")
            except (HarnessRuntimeError, OSError):
                continue
            if text:
                script_texts.append((s_rel, text))

        if not script_texts:
            return {}

        def _mentions_file(script_src: str, rel_path: str, name: str) -> bool:
            if rel_path and rel_path in script_src:
                return True
            if not name:
                return False
            # Require filename boundary (quotes, slash, whitespace, or string delimiters)
            pattern = rf"(?<![A-Za-z0-9_.-]){re.escape(name)}(?![A-Za-z0-9_.-])"
            return bool(re.search(pattern, script_src))

        lineage_map: dict[str, dict[str, Any]] = {}
        for img in image_items:
            img_rel = str(img.get("path") or "")
            img_name = str(img.get("name") or "")
            matched_script: tuple[str, str] | None = None
            for s_rel, s_text in script_texts:
                if _mentions_file(s_text, img_rel, img_name):
                    matched_script = (s_rel, s_text)
                    break
            if matched_script is None:
                continue
            s_rel, s_text = matched_script
            data_paths: list[str] = []
            seen_data: set[str] = set()
            for d_item in data_items:
                d_rel = str(d_item.get("path") or "")
                d_name = str(d_item.get("name") or "")
                if d_rel not in seen_data and _mentions_file(s_text, d_rel, d_name):
                    seen_data.add(d_rel)
                    data_paths.append(d_rel)
            data_paths.sort()
            lineage_map[img_rel] = {
                "script_path": s_rel,
                "data_paths": data_paths,
            }
        return lineage_map

    def list_files(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for rel, path, info in self._iter_workspace_files():
            items.append(
                _enrich_file_metadata(
                    workspace_file_payload(
                        self.session_id,
                        rel_path=rel,
                        name=path.name,
                        category=_categorize_rel_path(rel),
                        size_bytes=info.st_size,
                        mime_type=_guess_mime(path),
                        modified_at=info.st_mtime,
                    ),
                    path.name,
                    info.st_mtime,
                )
            )
        items.sort(key=lambda item: (item["category"], -item["modified_at"], item["path"]))
        lineage_map = self.compute_artifact_lineage(items)
        if lineage_map:
            for item in items:
                lin = lineage_map.get(item["path"])
                if lin is not None:
                    item["lineage"] = lin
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
                _enrich_file_metadata(
                    workspace_file_payload(
                        self.session_id,
                        rel_path=rel,
                        name=path.name,
                        category=_categorize_rel_path(rel),
                        size_bytes=info.st_size,
                        mime_type=_guess_mime(path),
                        modified_at=info.st_mtime,
                        op=op,
                    ),
                    path.name,
                    info.st_mtime,
                )
            )
        return changed

    def read_preview(self, rel_path: str, *, max_bytes: int = MAX_PREVIEW_BYTES) -> dict[str, Any]:
        target = self.resolve_safe_path(rel_path, must_exist=True)
        info = target.lstat()
        mime = _guess_mime(target)
        ext = target.suffix.lower()
        rel_posix = target.relative_to(self.root.resolve(strict=True)).as_posix()
        base = _enrich_file_metadata(
            workspace_file_payload(
                self.session_id,
                rel_path=rel_posix,
                name=target.name,
                category=_categorize_rel_path(rel_posix),
                size_bytes=info.st_size,
                mime_type=mime,
                modified_at=info.st_mtime,
            ),
            target.name,
            info.st_mtime,
        )
        if rel_posix.lower().endswith(".chart.json"):
            from .chart_spec import CHART_SPEC_MAX_BYTES, validate_chart_spec

            chart_limit = max(max_bytes, CHART_SPEC_MAX_BYTES)
            with target.open("rb") as stream:
                raw = stream.read(chart_limit + 1)
            truncated = len(raw) > chart_limit
            text = raw[:chart_limit].decode("utf-8", errors="replace")
            chart_spec: dict[str, Any] | None = None
            if not truncated:
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        try:
                            chart_spec = validate_chart_spec(parsed)
                        except Exception:  # noqa: BLE001
                            chart_spec = parsed
                except ValueError:
                    chart_spec = None
            return {
                **base,
                "kind": "chart",
                "preview_kind": "chart_json",
                "chart_spec": chart_spec,
                "content": text,
                "truncated": truncated,
            }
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

    def _manifest_path(self) -> Path:
        return self.session_root / ".control" / INPUT_MANIFEST_FILENAME

    def _load_input_manifest(self) -> dict[str, dict[str, Any]]:
        with _MANIFEST_LOCK:
            path = self._manifest_path()
            if not path.is_file():
                return {}
            try:
                parsed = json.loads(path.read_text(encoding="utf-8"))
                return parsed if isinstance(parsed, dict) else {}
            except (OSError, ValueError):
                return {}

    def _save_input_manifest(self, data: dict[str, dict[str, Any]]) -> None:
        with _MANIFEST_LOCK:
            control_dir = self.session_root / ".control"
            control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self._manifest_path()
            encoded = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            fd, tmp_name = tempfile.mkstemp(prefix=".inputs-", dir=control_dir)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(tmp_name, 0o600)
                os.replace(tmp_name, target)
            except OSError as exc:
                log.error(
                    "fingpt_input_manifest_save_failed",
                    session_id=self.session_id,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError(
                    "保存会话材料清单失败", "input_manifest_save_failed", 500
                ) from exc
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

    def _input_file_entry(
        self,
        base_item: dict[str, Any],
        manifest: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        rel = base_item["path"]
        meta = manifest.get(rel) if isinstance(manifest.get(rel), dict) else {}
        default_source_type = "upload" if base_item["category"] == "uploads" else "knowledge"
        entry: dict[str, Any] = {
            **base_item,
            "included_in_turn": bool(meta.get("included_in_turn", True)),
            "source_type": str(meta.get("source_type") or default_source_type),
        }
        for key in ("source_id", "version", "sha256", "title"):
            val = meta.get(key)
            if isinstance(val, str) and val.strip():
                entry[key] = val.strip()
        if "title" not in entry:
            entry["title"] = base_item["name"]
        return entry

    def list_partitioned_files(
        self,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Scan workspace once and return (all_files, input_files, artifact_files).

        Only user uploads and explicitly manifested references (registered in
        `fingpt_inputs.json`) are treated as `input_files`. Unregistered files
        written by an agent into `references/` (e.g. downloaded reports/JSONs)
        are surfaced as `artifact_files` so they never masquerade as user-attached
        knowledge materials or auto-populate the composer; companion skill assets
        under `references/skills/` remain internal workspace references.
        """
        all_files = self.list_files()
        manifest = self._load_input_manifest()
        input_files: list[dict[str, Any]] = []
        artifact_files: list[dict[str, Any]] = []
        for item in all_files:
            cat = item["category"]
            rel = item["path"]
            if cat == "uploads":
                input_files.append(self._input_file_entry(item, manifest))
            elif cat == "references":
                if rel in manifest:
                    input_files.append(self._input_file_entry(item, manifest))
                elif rel.startswith("references/skills/"):
                    continue
                else:
                    artifact_files.append(item)
            elif cat == "artifacts":
                artifact_files.append(item)
        return all_files, input_files, artifact_files

    def list_input_files(self) -> list[dict[str, Any]]:
        _, input_files, _ = self.list_partitioned_files()
        return input_files

    def list_artifact_files(self) -> list[dict[str, Any]]:
        _, _, artifact_files = self.list_partitioned_files()
        return artifact_files

    def included_input_files(self) -> list[dict[str, Any]]:
        return [item for item in self.list_input_files() if item.get("included_in_turn", True)]

    def save_upload(self, filename: str, content: bytes) -> dict[str, Any]:
        """Save one uploaded file safely under workspace/uploads/ and record manifest metadata."""
        self.ensure_layout()
        raw_name = Path(str(filename or "")).name.strip()
        if not raw_name or raw_name in {".", ".."}:
            raise HarnessRuntimeError("上传文件名非法", "invalid_upload_filename", 422)
        ext = Path(raw_name).suffix.lower()
        if ext not in ALLOWED_UPLOAD_EXTENSIONS:
            raise HarnessRuntimeError(
                f"不支持的附件格式：{ext or '无扩展名'}",
                "unsupported_upload_format",
                422,
            )
        if len(content) > MAX_UPLOAD_FILE_BYTES:
            raise HarnessRuntimeError("单文件大小超过 30 MB 上限", "upload_too_large", 413)

        stem = re.sub(r"[^\w.\-\u4e00-\u9fff]", "_", Path(raw_name).stem).strip("._") or "file"
        safe_name = f"{stem[:100]}{ext}"
        uploads_dir = self.root / "uploads"
        candidate = uploads_dir / safe_name
        if candidate.exists() or _is_reparse_or_symlink(candidate):
            safe_name = f"{stem[:80]}-{uuid4().hex[:8]}{ext}"
            candidate = uploads_dir / safe_name

        rel_posix = f"uploads/{safe_name}"
        target = self.resolve_safe_path(rel_posix, must_exist=False)
        digest = hashlib.sha256(content).hexdigest()
        fd, tmp_name = tempfile.mkstemp(prefix=".upload-", dir=uploads_dir)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(tmp_name, 0o600)
            os.replace(tmp_name, target)
        except OSError as exc:
            log.error(
                "fingpt_upload_write_failed",
                session_id=self.session_id,
                error_type=type(exc).__name__,
            )
            raise HarnessRuntimeError("保存上传文件失败", "upload_write_failed", 500) from exc
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

        with _MANIFEST_LOCK:
            manifest = self._load_input_manifest()
            manifest[rel_posix] = {
                "included_in_turn": True,
                "source_type": "upload",
                "title": raw_name[:200],
                "sha256": digest,
                "added_at": time.time(),
            }
            self._save_input_manifest(manifest)

        info = target.lstat()
        base = workspace_file_payload(
            self.session_id,
            rel_path=rel_posix,
            name=target.name,
            category="uploads",
            size_bytes=info.st_size,
            mime_type=_guess_mime(target),
            modified_at=info.st_mtime,
            op="created",
        )
        return self._input_file_entry(base, manifest)

    def register_reference_metadata(self, ref_meta: dict[str, Any]) -> dict[str, Any]:
        """Register frozen library reference metadata in the session input manifest."""
        rel_path = str(ref_meta.get("path") or "").strip()
        target = self.resolve_safe_path(rel_path, must_exist=True)
        rel_posix = target.relative_to(self.root.resolve(strict=True)).as_posix()
        if _categorize_rel_path(rel_posix) not in INPUT_CATEGORIES:
            raise HarnessRuntimeError(
                "引用文件必须位于 references/ 目录内", "workspace_path_denied", 403
            )
        with _MANIFEST_LOCK:
            manifest = self._load_input_manifest()
            manifest[rel_posix] = {
                "included_in_turn": bool(ref_meta.get("included_in_turn", True)),
                "source_type": str(ref_meta.get("source_type") or "knowledge"),
                "source_id": str(ref_meta.get("source_id") or ""),
                "version": str(ref_meta.get("version") or ""),
                "sha256": str(ref_meta.get("sha256") or self.file_sha256(rel_posix)),
                "title": str(ref_meta.get("title") or target.name)[:240],
                "added_at": float(ref_meta.get("added_at") or time.time()),
            }
            self._save_input_manifest(manifest)
        info = target.lstat()
        base = workspace_file_payload(
            self.session_id,
            rel_path=rel_posix,
            name=target.name,
            category=_categorize_rel_path(rel_posix),
            size_bytes=info.st_size,
            mime_type=_guess_mime(target),
            modified_at=info.st_mtime,
            op="created",
        )
        return self._input_file_entry(base, manifest)

    def set_input_included(self, rel_path: str, included_in_turn: bool) -> dict[str, Any]:
        """Toggle whether an upload/reference file is injected into subsequent turns."""
        target = self.resolve_safe_path(rel_path, must_exist=True)
        rel_posix = target.relative_to(self.root.resolve(strict=True)).as_posix()
        cat = _categorize_rel_path(rel_posix)
        if cat not in INPUT_CATEGORIES:
            raise HarnessRuntimeError("仅允许对输入材料切换带入状态", "workspace_path_denied", 403)
        with _MANIFEST_LOCK:
            manifest = self._load_input_manifest()
            entry = dict(manifest.get(rel_posix) or {})
            entry["included_in_turn"] = bool(included_in_turn)
            entry.setdefault("source_type", "upload" if cat == "uploads" else "knowledge")
            manifest[rel_posix] = entry
            self._save_input_manifest(manifest)
        info = target.lstat()
        base = workspace_file_payload(
            self.session_id,
            rel_path=rel_posix,
            name=target.name,
            category=cat,
            size_bytes=info.st_size,
            mime_type=_guess_mime(target),
            modified_at=info.st_mtime,
        )
        return self._input_file_entry(base, manifest)

    def remove_input(self, rel_path: str) -> str:
        """Delete ONLY the session workspace copy under uploads/ or references/ (never touches original library)."""
        target = self.resolve_safe_path(rel_path, must_exist=True)
        rel_posix = target.relative_to(self.root.resolve(strict=True)).as_posix()
        cat = _categorize_rel_path(rel_posix)
        if cat not in INPUT_CATEGORIES:
            raise HarnessRuntimeError("仅允许移除会话输入材料", "workspace_path_denied", 403)
        try:
            target.unlink()
        except OSError as exc:
            log.warning(
                "fingpt_input_remove_failed",
                session_id=self.session_id,
                error_type=type(exc).__name__,
            )
            raise HarnessRuntimeError("移除输入材料失败", "input_remove_failed", 500) from exc
        with _MANIFEST_LOCK:
            manifest = self._load_input_manifest()
            if rel_posix in manifest:
                manifest.pop(rel_posix, None)
                self._save_input_manifest(manifest)
        return rel_posix

    def sync_skill_assets(
        self,
        skill_id: str,
        files: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Copy companion read-only Skill reference files safely into workspace/references/skills/<skill_id>/."""
        clean_skill = str(skill_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", clean_skill) or clean_skill in {".", ".."}:
            raise HarnessRuntimeError("Skill 标识非法", "workspace_path_denied", 403)
        self.ensure_layout()
        synced: list[dict[str, Any]] = []
        max_skill_files = 30
        max_skill_file_bytes = 2 * 1024 * 1024  # 2 MiB per reference file

        for entry in files[:max_skill_files]:
            if not isinstance(entry, dict):
                continue
            raw_rel = str(entry.get("path") or "").strip().replace("\\", "/")
            if not raw_rel or raw_rel.lower() == "skill.md":
                continue
            if raw_rel.startswith(("/", "~")) or ".." in PurePosixPath(raw_rel).parts:
                log.warning(
                    "fingpt_skill_asset_path_rejected",
                    session_id=self.session_id,
                    skill_id=clean_skill,
                )
                continue
            raw_bytes: bytes | None = None
            if isinstance(entry.get("bytes"), (bytes, bytearray)):
                raw_bytes = bytes(entry["bytes"])
            elif isinstance(entry.get("content"), str):
                raw_bytes = entry["content"].encode("utf-8")
            if raw_bytes is None or len(raw_bytes) > max_skill_file_bytes:
                continue

            dest_rel = f"references/skills/{clean_skill}/{raw_rel.lstrip('/')}"
            try:
                target = self.resolve_safe_path(dest_rel, must_exist=False)
            except HarnessRuntimeError:
                continue
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, tmp_name = tempfile.mkstemp(prefix=".skill-", dir=target.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(raw_bytes)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(tmp_name, 0o600)
                os.replace(tmp_name, target)
            except OSError as exc:
                log.warning(
                    "fingpt_skill_asset_write_failed",
                    session_id=self.session_id,
                    skill_id=clean_skill,
                    error_type=type(exc).__name__,
                )
                continue
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
            canonical_rel = target.relative_to(self.root.resolve(strict=True)).as_posix()
            synced.append({"path": canonical_rel, "size_bytes": len(raw_bytes)})
        return synced
