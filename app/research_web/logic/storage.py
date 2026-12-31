"""Account-scoped SQLite WAL storage for Logic OS with RLock + flock and optimistic locking."""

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
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from core.observability import get_logger

from ..store import StoreError
from . import adjudication
from .discovery_claims import condition_guard
from .models import normalize_logic_symbol
from .storage_parts import (
    _COMPLIANCE_FIELDS,
    _DDL_STATEMENTS,
    _TEMP_VIEWS_SQL,
    BUILTIN_THEME_DEFAULTS,
    BootstrapMixin,
    ClaimsSourcesMixin,
    EventsRadarJournalMixin,
    IntakeMixin,
    SerializersMixin,
    ThemesEntitiesMixin,
    _dumps,
    _loads,
    make_entity_id,
    starter_themes_payload,
    utc_now_iso,
)

log = get_logger(__name__)

__all__ = [
    "BUILTIN_THEME_DEFAULTS",
    "_COMPLIANCE_FIELDS",
    "_DDL_STATEMENTS",
    "LogicStore",
    "StoreError",
    "_dumps",
    "_loads",
    "adjudication",
    "condition_guard",
    "fcntl",
    "log",
    "make_entity_id",
    "msvcrt",
    "normalize_logic_symbol",
    "starter_themes_payload",
    "utc_now_iso",
]


class LogicStore(
    BootstrapMixin,
    SerializersMixin,
    ThemesEntitiesMixin,
    ClaimsSourcesMixin,
    IntakeMixin,
    EventsRadarJournalMixin,
):
    """Thread-safe, cross-process locked SQLite WAL store for Logic OS."""

    def __init__(self, root: Path, *, account=None) -> None:
        self._account = account
        self.root = Path(root)
        self.db_path = self.root / "logic.sqlite3"
        self.lock_path = self.root / ".logic.lock"
        self._rlock = threading.RLock()
        self._schema_ready = False

    def _ensure_dir(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    @contextmanager
    def _file_lock(self, *, exclusive: bool) -> Iterator[None]:
        self._ensure_dir()
        open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(self.lock_path), open_flags, 0o600)
        except OSError as exc:
            log.error("logic_lock_open_failed", error_type=type(exc).__name__)
            raise StoreError("逻辑库存储锁不可用", "logic_lock_unavailable", 503) from exc
        locked = False
        try:
            if fcntl is not None:
                mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
                fcntl.flock(fd, mode)
                locked = True
            elif msvcrt is not None:
                deadline = time.monotonic() + 15.0
                while True:
                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        locked = True
                        if os.fstat(fd).st_size == 0:
                            os.write(fd, b"0")
                        break
                    except OSError as exc:
                        if exc.errno == errno.EBADF:
                            raise StoreError("逻辑库锁异常", "logic_lock_unavailable", 503) from exc
                        if time.monotonic() >= deadline:
                            raise StoreError("逻辑库锁超时", "logic_lock_timeout", 503) from None
                        time.sleep(0.02)
            yield
        finally:
            try:
                if locked:
                    if fcntl is not None:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    elif msvcrt is not None:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            finally:
                os.close(fd)

    def _open_conn(self) -> sqlite3.Connection:
        self._ensure_dir()
        conn = sqlite3.connect(str(self.db_path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        # Connection-local views keep filters ahead of ordering, limits and aggregation.
        conn.executescript(_TEMP_VIEWS_SQL)
        return conn

    def _init_schema(self, conn: sqlite3.Connection) -> None:
        for stmt in _DDL_STATEMENTS:
            conn.execute(stmt)
        self._schema_ready = True

    @contextmanager
    def read_conn(self) -> Iterator[sqlite3.Connection]:
        if not self._schema_ready or not self.db_path.is_file():
            with self.write_tx():
                pass
        with self._rlock, self._file_lock(exclusive=False):
            conn = self._open_conn()
            try:
                yield conn
            finally:
                conn.close()

    @contextmanager
    def write_tx(self) -> Iterator[sqlite3.Connection]:
        with self._rlock, self._file_lock(exclusive=True):
            conn = self._open_conn()
            try:
                if not self._schema_ready:
                    conn.execute("BEGIN IMMEDIATE")
                    self._init_schema(conn)
                    conn.execute("COMMIT")
                conn.execute("BEGIN IMMEDIATE")
                yield conn
                conn.execute("COMMIT")
            except StoreError:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
            except sqlite3.IntegrityError as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                log.warning("logic_sqlite_integrity_error", error_type=type(exc).__name__)
                raise StoreError("记录已存在或外键约束不满足", "logic_conflict", 409) from exc
            except sqlite3.Error as exc:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                log.error("logic_sqlite_write_failed", error_type=type(exc).__name__)
                raise StoreError("逻辑库写入失败，请稍后重试", "logic_storage_error", 503) from exc
            finally:
                conn.close()
