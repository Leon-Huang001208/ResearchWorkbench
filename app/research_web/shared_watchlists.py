"""Thread-safe atomic JSON store for team shared read-only watchlists (R2-D3)."""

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

MAX_TEAM_WATCHLISTS = 50
MAX_SYMBOLS_PER_POOL = 200
MAX_POOL_NAME_LEN = 80
MAX_POOL_DESC_LEN = 240
MAX_GROUP_NAME_LEN = 32
MAX_TARGET_GROUPS = 20


class SharedWatchlistsError(Exception):
    """API-safe error for team shared watchlist operations."""

    def __init__(self, code: str, status: int = 400, message: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.message = message or code


def _clean_text(value: Any, *, field: str, max_len: int, required: bool) -> str:
    if value is None:
        if required:
            raise SharedWatchlistsError("invalid_request", 422, f"{field} is required")
        return ""
    if not isinstance(value, str):
        raise SharedWatchlistsError("invalid_request", 422, f"{field} must be a string")
    cleaned = value.strip()
    if any(ord(ch) < 32 and ch not in {"\n", "\t"} for ch in cleaned):
        raise SharedWatchlistsError("invalid_request", 422, f"{field} contains control characters")
    if required and not cleaned:
        raise SharedWatchlistsError("invalid_request", 422, f"{field} cannot be empty")
    if len(cleaned) > max_len:
        raise SharedWatchlistsError("invalid_request", 422, f"{field} exceeds length limit")
    return cleaned


def _clean_groups(values: Any) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list):
        raise SharedWatchlistsError("invalid_request", 422, "target_groups must be a list")
    out: list[str] = []
    seen: set[str] = set()
    for raw in values:
        g = _clean_text(raw, field="group", max_len=MAX_GROUP_NAME_LEN, required=False)
        if g and g not in seen:
            seen.add(g)
            out.append(g)
        if len(out) > MAX_TARGET_GROUPS:
            raise SharedWatchlistsError("invalid_request", 422, "too many target_groups")
    return out


def _clean_symbols(values: Any) -> list[dict[str, str]]:
    if not isinstance(values, list):
        raise SharedWatchlistsError("invalid_request", 422, "symbols must be a list")
    if len(values) > MAX_SYMBOLS_PER_POOL:
        raise SharedWatchlistsError("invalid_request", 422, "too many symbols in pool")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in values:
        if isinstance(raw, str):
            sym = _clean_text(raw, field="symbol", max_len=32, required=False).upper()
            name = ""
            note = ""
        elif isinstance(raw, dict):
            sym = _clean_text(
                raw.get("symbol") or raw.get("asset") or raw.get("code"),
                field="symbol",
                max_len=32,
                required=False,
            ).upper()
            name = _clean_text(raw.get("name"), field="name", max_len=64, required=False)
            note = _clean_text(raw.get("note"), field="note", max_len=160, required=False)
        else:
            raise SharedWatchlistsError("invalid_request", 422, "invalid symbol entry")
        if sym and sym not in seen:
            seen.add(sym)
            out.append({"symbol": sym, "name": name, "note": note})
    return out


class SharedWatchlistsStore:
    """Gateway-level read-only team watchlist store at `<shared_root>/shared_watchlists.json`."""

    def __init__(self, root: Path, *, clock: Callable[[], float] = time.time):
        self.root = Path(root).absolute()
        self.path = self.root / "shared_watchlists.json"
        self.clock = clock
        self._lock = threading.Lock()

    def _ensure_safe_root(self) -> None:
        if ".." in self.root.parts:
            raise SharedWatchlistsError("shared_watchlists_unsafe", 503)
        for parent in (*reversed(self.root.parents), self.root):
            try:
                info = parent.lstat()
            except FileNotFoundError:
                continue
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise SharedWatchlistsError("shared_watchlists_unsafe", 503)

    def _load_locked(self) -> list[dict[str, Any]]:
        self._ensure_safe_root()
        if not self.path.exists() and not self.path.is_symlink():
            return []
        info = self.path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SharedWatchlistsError("shared_watchlists_unsafe", 503)
        try:
            raw = self.path.read_text(encoding="utf-8")
            data = json.loads(raw) if raw.strip() else []
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            log.error("shared_watchlists_read_failed", error_type=type(exc).__name__)
            raise SharedWatchlistsError("shared_watchlists_corrupt", 503) from exc
        items = data.get("items", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise SharedWatchlistsError("shared_watchlists_corrupt", 503)
        return [dict(item) for item in items if isinstance(item, dict)]

    def _save_locked(self, items: list[dict[str, Any]]) -> None:
        self._ensure_safe_root()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        if self.path.is_symlink():
            raise SharedWatchlistsError("shared_watchlists_unsafe", 503)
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
            os.replace(tmp_name, self.path)
        finally:
            if descriptor_open:
                with contextlib.suppress(OSError):
                    os.close(fd)
            with contextlib.suppress(OSError):
                if os.path.exists(tmp_name):
                    os.unlink(tmp_name)

    def list_watchlists(
        self,
        *,
        user_group: str | None = None,
        is_admin: bool = False,
    ) -> list[dict[str, Any]]:
        with self._lock:
            items = self._load_locked()
        if not is_admin:
            clean_group = (user_group or "").strip()
            items = [
                it
                for it in items
                if not it.get("target_groups")
                or (clean_group and clean_group in it["target_groups"])
            ]
        items.sort(
            key=lambda it: float(it.get("updated_at") or it.get("created_at") or 0.0), reverse=True
        )
        return items

    def create_watchlist(
        self,
        *,
        name: str,
        description: str = "",
        symbols: list[Any],
        target_groups: list[str] | None = None,
        created_by: str = "",
    ) -> dict[str, Any]:
        clean_name = _clean_text(name, field="name", max_len=MAX_POOL_NAME_LEN, required=True)
        clean_desc = _clean_text(
            description, field="description", max_len=MAX_POOL_DESC_LEN, required=False
        )
        clean_syms = _clean_symbols(symbols)
        clean_groups = _clean_groups(target_groups)
        now = float(self.clock())
        with self._lock:
            items = self._load_locked()
            if len(items) >= MAX_TEAM_WATCHLISTS:
                raise SharedWatchlistsError("shared_watchlists_limit_reached", 409)
            record = {
                "id": f"twl_{uuid.uuid4().hex[:12]}",
                "name": clean_name,
                "description": clean_desc,
                "target_groups": clean_groups,
                "symbols": clean_syms,
                "created_by": created_by[:64],
                "created_at": now,
                "updated_at": now,
            }
            items.insert(0, record)
            self._save_locked(items)
            return dict(record)

    def update_watchlist(
        self,
        pool_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        symbols: list[Any] | None = None,
        target_groups: list[str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            items = self._load_locked()
            target = next((it for it in items if it.get("id") == pool_id), None)
            if target is None:
                raise SharedWatchlistsError("shared_watchlist_not_found", 404)
            if name is not None:
                target["name"] = _clean_text(
                    name, field="name", max_len=MAX_POOL_NAME_LEN, required=True
                )
            if description is not None:
                target["description"] = _clean_text(
                    description, field="description", max_len=MAX_POOL_DESC_LEN, required=False
                )
            if symbols is not None:
                target["symbols"] = _clean_symbols(symbols)
            if target_groups is not None:
                target["target_groups"] = _clean_groups(target_groups)
            target["updated_at"] = float(self.clock())
            self._save_locked(items)
            return dict(target)

    def delete_watchlist(self, pool_id: str) -> None:
        with self._lock:
            items = self._load_locked()
            kept = [it for it in items if it.get("id") != pool_id]
            if len(kept) == len(items):
                raise SharedWatchlistsError("shared_watchlist_not_found", 404)
            self._save_locked(kept)
