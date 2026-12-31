"""Private SQLite accounts and revocable opaque browser sessions.

Only password derivations and token digests are persisted. Each operation owns a
short-lived SQLite connection; account changes and session revocation commit in
the same transaction. The gateway supplies authorization for administration.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import stat
import threading
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn, TypeVar
from urllib.parse import quote

from core.observability import get_logger

from .collaboration_policy import build_audit_entry

log = get_logger(__name__)
_T = TypeVar("_T")
SESSION_TTL_SECONDS = 43200
MAX_ACCOUNTS = 128
DEFAULT_USER_QUOTA_BYTES = 524288000
MAX_SESSIONS_PER_USER = 16
LOGIN_WINDOW_SECONDS = 900
LOGIN_USERNAME_FAILURE_LIMIT = 5
LOGIN_GLOBAL_FAILURE_LIMIT = 100
SQLITE_BUSY_TIMEOUT_MS = 15000
LOCK_RETRY_ATTEMPTS = 5
LOCK_RETRY_BASE_DELAY_SECONDS = 0.02
LOCK_RETRY_MAX_DELAY_SECONDS = 0.25
_SQLITE_TRANSIENT_LOCK_CODES = frozenset({5, 6})  # SQLITE_BUSY, SQLITE_LOCKED
_SQLITE_TRANSIENT_LOCK_MESSAGES = (
    "database is locked",
    "database table is locked",
    "database schema is locked",
)
SCRYPT_N = 32768
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_BYTES = 32
SCRYPT_SALT_BYTES = 16
_USERNAME = re.compile(r"[a-z][a-z0-9_.-]{2,63}\Z", re.ASCII)
_EMAIL = re.compile(
    r"[a-z0-9][a-z0-9_.+-]{0,63}@[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+\Z",
    re.ASCII,
)
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z", re.ASCII)
_SESSION_ID_RE = re.compile(r"[a-f0-9-]{36}\Z", re.ASCII)
_DEVICE_TYPES = frozenset({"mobile", "tablet", "desktop", "unknown"})
_DUMMY_SALT = b"rwb-login-dummy!!"


def parse_user_agent_device(user_agent: str | None) -> tuple[str, str]:
    """Derive a safe, non-sensitive display label and device type from User-Agent."""
    if not isinstance(user_agent, str) or not user_agent.strip():
        return "未知设备 · 浏览器", "unknown"
    raw = "".join(ch for ch in user_agent[:512] if 32 <= ord(ch) < 127).lower()
    if not raw:
        return "未知设备 · 浏览器", "unknown"

    if "iphone" in raw:
        platform_label, device_type = "iPhone", "mobile"
    elif "ipad" in raw:
        platform_label, device_type = "iPad", "tablet"
    elif "android" in raw:
        if "mobile" in raw:
            platform_label, device_type = "Android 手机", "mobile"
        else:
            platform_label, device_type = "Android 平板", "tablet"
    elif "macintosh" in raw or "mac os x" in raw:
        platform_label, device_type = "macOS", "desktop"
    elif "windows" in raw:
        platform_label, device_type = "Windows", "desktop"
    elif "linux" in raw or "x11" in raw:
        platform_label, device_type = "Linux", "desktop"
    else:
        platform_label, device_type = "未知设备", "unknown"

    if "edg/" in raw or "edgios/" in raw or "edga/" in raw:
        browser = "Edge"
    elif "crios/" in raw or ("chrome/" in raw and "edg" not in raw):
        browser = "Chrome"
    elif "fxios/" in raw or "firefox/" in raw:
        browser = "Firefox"
    elif "safari/" in raw and "chrome/" not in raw and "crios/" not in raw:
        browser = "Safari"
    elif "curl/" in raw or "httpx" in raw or "python" in raw:
        browser = "CLI"
    else:
        browser = "浏览器"
    return f"{platform_label} · {browser}", device_type


def _clean_device_label(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = "".join(ch for ch in value.strip() if ord(ch) >= 32 and ord(ch) != 127)[:64].strip()
    return cleaned or None


def _clean_device_type(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    low = value.strip().lower()
    return low if low in _DEVICE_TYPES else None


_SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
    enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
    salt BLOB NOT NULL,
    password_hash BLOB NOT NULL,
    scrypt_n INTEGER NOT NULL,
    scrypt_r INTEGER NOT NULL,
    scrypt_p INTEGER NOT NULL,
    email TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id, created_at);
CREATE TABLE IF NOT EXISTS login_failures (
    bucket TEXT PRIMARY KEY,
    window_start REAL NOT NULL,
    failures INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS account_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_id TEXT NOT NULL,
    target_user_id TEXT NOT NULL,
    resource TEXT NOT NULL,
    action TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS account_audit_target ON account_audit_log(target_user_id, id);
"""


_REQUIRED_TABLES = frozenset({"accounts", "sessions", "login_failures", "account_audit_log"})
_REQUIRED_INDEXES = frozenset(
    {"sessions_user", "accounts_email", "sessions_session_id", "account_audit_target"}
)
_ACCOUNT_MIGRATIONS = (
    ("email", "ALTER TABLE accounts ADD COLUMN email TEXT"),
    (
        "last_active_at",
        "ALTER TABLE accounts ADD COLUMN last_active_at REAL DEFAULT NULL",
    ),
    (
        "quota_bytes",
        f"ALTER TABLE accounts ADD COLUMN quota_bytes INTEGER DEFAULT {DEFAULT_USER_QUOTA_BYTES}",
    ),
    (
        "allow_mcp_harness",
        "ALTER TABLE accounts ADD COLUMN allow_mcp_harness INTEGER DEFAULT 1",
    ),
    (
        "allow_custom_models",
        "ALTER TABLE accounts ADD COLUMN allow_custom_models INTEGER DEFAULT 1",
    ),
    ("expires_at", "ALTER TABLE accounts ADD COLUMN expires_at REAL DEFAULT NULL"),
    ("user_group", "ALTER TABLE accounts ADD COLUMN user_group TEXT DEFAULT NULL"),
    (
        "must_change_password",
        "ALTER TABLE accounts ADD COLUMN must_change_password INTEGER DEFAULT 0",
    ),
)
_SESSION_MIGRATIONS = (
    ("session_id", "ALTER TABLE sessions ADD COLUMN session_id TEXT DEFAULT NULL"),
    (
        "device_label",
        "ALTER TABLE sessions ADD COLUMN device_label TEXT DEFAULT NULL",
    ),
    (
        "device_type",
        "ALTER TABLE sessions ADD COLUMN device_type TEXT DEFAULT NULL",
    ),
    (
        "last_seen_at",
        "ALTER TABLE sessions ADD COLUMN last_seen_at REAL DEFAULT NULL",
    ),
)


def _is_transient_lock_error(exc: BaseException | None) -> bool:
    """Return True only for transient SQLite busy/locked contention errors."""
    if not isinstance(exc, sqlite3.OperationalError):
        return False
    code = getattr(exc, "sqlite_errorcode", None)
    if isinstance(code, int) and (code & 0xFF) in _SQLITE_TRANSIENT_LOCK_CODES:
        return True
    name = getattr(exc, "sqlite_errorname", None)
    if isinstance(name, str) and name.startswith(("SQLITE_BUSY", "SQLITE_LOCKED")):
        return True
    text = str(exc).lower()
    return any(marker in text for marker in _SQLITE_TRANSIENT_LOCK_MESSAGES)


def _lock_retry_delay(attempt: int) -> float:
    base = min(LOCK_RETRY_BASE_DELAY_SECONDS * (2**attempt), LOCK_RETRY_MAX_DELAY_SECONDS)
    if base <= 0:
        return 0.0
    jitter = secrets.randbelow(16) / 1000.0
    return base + jitter


_UNSET = object()


class AccountError(Exception):
    """An API-safe error without database paths or submitted credentials."""

    def __init__(self, code: str, status: int = 400, message: str | None = None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.message = message or code


@dataclass(frozen=True)
class Account:
    id: str
    username: str
    role: str
    enabled: bool
    email: str | None = None

    def public(self) -> dict[str, str | bool]:
        data: dict[str, str | bool] = {
            "id": self.id,
            "username": self.username,
            "role": self.role,
            "enabled": self.enabled,
        }
        if self.email is not None:
            data["email"] = self.email
        return data


def _username(value: str) -> str:
    if not isinstance(value, str) or len(value) > 64:
        raise AccountError("invalid_username")
    result = value.lower()
    if not value.isascii() or not _USERNAME.fullmatch(result):
        raise AccountError("invalid_username")
    return result


def _email(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 254:
        raise AccountError("invalid_email")
    result = value.lower()
    if not value.isascii() or not _EMAIL.fullmatch(result):
        raise AccountError("invalid_email")
    return result


def _password(value: str) -> bytes:
    if not isinstance(value, str) or not 8 <= len(value) <= 1024:
        raise AccountError("invalid_password")
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise AccountError("invalid_password") from exc
    if len(encoded) > 1024:
        raise AccountError("invalid_password")
    return encoded


def _derive(password: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password,
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        dklen=SCRYPT_BYTES,
        maxmem=64 * 1024 * 1024,
    )


def _account(row: sqlite3.Row) -> Account:
    return Account(row["id"], row["username"], row["role"], bool(row["enabled"]), row["email"])


class AccountStore:
    """One server's private account database; never stores research transcripts."""

    def __init__(self, root: Path, *, clock: Callable[[], float] = time.time):
        self.root = Path(root).absolute()
        self.path = self.root / "accounts.sqlite3"
        self.clock = clock
        self._root_identity: tuple[int, int] | None = None
        self._db_identity: tuple[int, int] | None = None
        self._write_lock = threading.RLock()
        self._touch_lock = threading.Lock()
        self._last_active_touched: dict[str, float] = {}
        self._last_active_in_flight: set[str] = set()
        self._session_last_touched: dict[str, float] = {}
        self._session_touch_in_flight: set[str] = set()
        self._session_device_known: set[str] = set()
        try:
            self._prepare_root()
            try:
                descriptor = os.open(
                    self.path,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
            except FileExistsError:
                self._validate_paths()
            else:
                os.close(descriptor)
            self._validate_paths()
            self._db_identity = self._identity(self.path.lstat())
            if not self._run_read("init_check", self._check_schema_ready):
                self._migrate_and_verify()
        except AccountError:
            raise
        except (OSError, sqlite3.Error, ValueError) as exc:
            self._failed(exc, operation="init")

    @staticmethod
    def _verify_integrity(db: sqlite3.Connection) -> None:
        quick = db.execute("PRAGMA quick_check").fetchone()
        if (
            quick is None
            or quick[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone() is not None
        ):
            raise AccountError("account_store_failed", 503)

    @classmethod
    def _check_schema_ready(cls, db: sqlite3.Connection) -> bool:
        cls._verify_integrity(db)
        tables = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if not _REQUIRED_TABLES.issubset(tables):
            return False
        indexes = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        if not _REQUIRED_INDEXES.issubset(indexes):
            return False
        account_cols = {row[1] for row in db.execute("PRAGMA table_info(accounts)").fetchall()}
        if any(col not in account_cols for col, _ in _ACCOUNT_MIGRATIONS):
            return False
        session_cols = {row[1] for row in db.execute("PRAGMA table_info(sessions)").fetchall()}
        if any(col not in session_cols for col, _ in _SESSION_MIGRATIONS):
            return False
        legacy = db.execute("SELECT 1 FROM sessions WHERE session_id IS NULL LIMIT 1").fetchone()
        return legacy is None

    def _migrate_and_verify(self) -> None:
        with self._connection(write=True, operation="init_migrate") as db:
            for statement in _SCHEMA.split(";"):
                if statement.strip():
                    db.execute(statement)
            columns = {row[1] for row in db.execute("PRAGMA table_info(accounts)").fetchall()}
            for column_name, ddl in _ACCOUNT_MIGRATIONS:
                if column_name not in columns:
                    db.execute(ddl)
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS accounts_email "
                "ON accounts(email) WHERE email IS NOT NULL"
            )
            session_columns = {
                row[1] for row in db.execute("PRAGMA table_info(sessions)").fetchall()
            }
            for column_name, ddl in _SESSION_MIGRATIONS:
                if column_name not in session_columns:
                    db.execute(ddl)
            legacy_rows = db.execute(
                "SELECT token_hash, created_at FROM sessions WHERE session_id IS NULL"
            ).fetchall()
            for legacy in legacy_rows:
                db.execute(
                    "UPDATE sessions SET session_id=?, last_seen_at=COALESCE(last_seen_at, ?) "
                    "WHERE token_hash=?",
                    (str(uuid.uuid4()), legacy["created_at"], legacy["token_hash"]),
                )
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS sessions_session_id "
                "ON sessions(session_id) WHERE session_id IS NOT NULL"
            )
            self._verify_integrity(db)

    def health_check(self) -> dict[str, Any]:
        """Run a non-mutating integrity and readiness check without logging secrets."""

        def _probe(db: sqlite3.Connection) -> dict[str, Any]:
            self._verify_integrity(db)
            mode_row = db.execute("PRAGMA journal_mode").fetchone()
            count_row = db.execute("SELECT COUNT(*) FROM accounts").fetchone()
            return {
                "ok": True,
                "journal_mode": str(mode_row[0]).lower() if mode_row else "unknown",
                "accounts": int(count_row[0]) if count_row else 0,
            }

        return self._run_read("health_check", _probe)

    @staticmethod
    def _identity(info: os.stat_result) -> tuple[int, int]:
        return info.st_dev, info.st_ino

    @staticmethod
    def _failed(
        exc: Exception,
        *,
        operation: str = "store",
        attempts: int = 1,
    ) -> NoReturn:
        fields: dict[str, Any] = {
            "error_type": type(exc).__name__,
            "operation": operation,
        }
        code = getattr(exc, "sqlite_errorcode", None)
        if isinstance(code, int):
            fields["sqlite_errorcode"] = code
        name = getattr(exc, "sqlite_errorname", None)
        if isinstance(name, str):
            fields["sqlite_errorname"] = name
        err_no = getattr(exc, "errno", None)
        if isinstance(err_no, int):
            fields["errno"] = err_no
        if attempts > 1:
            fields["attempts"] = attempts
        log.error("multiuser_account_store_failed", **fields)
        raise AccountError("account_store_failed", 503) from exc

    def _prepare_root(self) -> None:
        if ".." in self.root.parts:
            raise AccountError("account_store_unsafe", 503)
        # Check ancestors before creating any child: mkdir(parents=True) alone
        # would follow an ancestor symlink and write outside the chosen root.
        for path in (*reversed(self.root.parents), self.root):
            try:
                info = path.lstat()
            except FileNotFoundError:
                try:
                    path.mkdir(mode=0o700)
                except FileExistsError:
                    pass
                info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise AccountError("account_store_unsafe", 503)
        self._validate_paths()
        self._root_identity = self._identity(self.root.lstat())

    def _validate_paths(self) -> None:
        for path in (*reversed(self.root.parents), self.root):
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise AccountError("account_store_unsafe", 503)
        root_info = self.root.lstat()
        if os.name == "posix" and (
            root_info.st_uid != os.getuid() or stat.S_IMODE(root_info.st_mode) != 0o700
        ):
            raise AccountError("account_store_unsafe", 503)
        if self._root_identity is not None and self._identity(root_info) != self._root_identity:
            raise AccountError("account_store_unsafe", 503)
        for name in (
            "accounts.sqlite3",
            "accounts.sqlite3-journal",
            "accounts.sqlite3-wal",
            "accounts.sqlite3-shm",
        ):
            path = self.root / name
            try:
                info = path.lstat()
            except FileNotFoundError:
                if name == "accounts.sqlite3" and self._db_identity is not None:
                    raise AccountError("account_store_unsafe", 503) from None
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise AccountError("account_store_unsafe", 503)
            if os.name == "posix" and (
                info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
            ):
                raise AccountError("account_store_unsafe", 503)
            if (
                name == "accounts.sqlite3"
                and self._db_identity is not None
                and self._identity(info) != self._db_identity
            ):
                raise AccountError("account_store_unsafe", 503)

    def _open_single_connection(self, *, write: bool) -> sqlite3.Connection:
        self._validate_paths()
        busy_timeout_ms = max(0, int(SQLITE_BUSY_TIMEOUT_MS))
        timeout_seconds = busy_timeout_ms / 1000.0
        db = sqlite3.connect(
            f"file:{quote(str(self.path))}?mode=rw",
            uri=True,
            timeout=timeout_seconds,
            isolation_level=None,
        )
        try:
            db.row_factory = sqlite3.Row
            db.execute(f"PRAGMA busy_timeout={busy_timeout_ms}")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            if write:
                db.execute("PRAGMA secure_delete=ON")
            else:
                db.execute("PRAGMA query_only=ON")
            self._validate_paths()
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            return db
        except BaseException:
            self._rollback(db)
            self._close_ignoring_errors(db)
            raise

    def _open_connection(self, *, write: bool, operation: str) -> sqlite3.Connection:
        max_attempts = max(1, int(LOCK_RETRY_ATTEMPTS))
        for attempt in range(max_attempts):
            try:
                db = self._open_single_connection(write=write)
                if attempt > 0:
                    log.warning(
                        "multiuser_account_store_lock_recovered",
                        operation=operation,
                        phase="begin",
                        attempts=attempt + 1,
                    )
                return db
            except AccountError:
                raise
            except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
                if _is_transient_lock_error(exc) and attempt + 1 < max_attempts:
                    time.sleep(_lock_retry_delay(attempt))
                    continue
                self._failed(exc, operation=operation, attempts=attempt + 1)
        raise AccountError("account_store_failed", 503)  # pragma: no cover

    def _commit_connection(self, db: sqlite3.Connection, *, operation: str) -> None:
        max_attempts = max(1, int(LOCK_RETRY_ATTEMPTS))
        for attempt in range(max_attempts):
            try:
                self._validate_paths()
                if db.in_transaction:
                    db.execute("COMMIT")
                if attempt > 0:
                    log.warning(
                        "multiuser_account_store_lock_recovered",
                        operation=operation,
                        phase="commit",
                        attempts=attempt + 1,
                    )
                return
            except AccountError:
                raise
            except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
                if (
                    _is_transient_lock_error(exc)
                    and db.in_transaction
                    and attempt + 1 < max_attempts
                ):
                    time.sleep(_lock_retry_delay(attempt))
                    continue
                self._failed(exc, operation=operation, attempts=attempt + 1)

    @contextmanager
    def _connection(
        self, *, write: bool = True, operation: str | None = None
    ) -> Iterator[sqlite3.Connection]:
        op = operation or ("write" if write else "read")
        lock_ctx = self._write_lock if write else nullcontext()
        with lock_ctx:
            db: sqlite3.Connection | None = None
            failed = False
            try:
                db = self._open_connection(write=write, operation=op)
                yield db
                if write:
                    self._commit_connection(db, operation=op)
                else:
                    self._validate_paths()
                    self._rollback(db)
            except AccountError:
                failed = True
                if db is not None:
                    self._rollback(db)
                raise
            except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
                failed = True
                if db is not None:
                    self._rollback(db)
                self._failed(exc, operation=op)
            except BaseException:
                failed = True
                if db is not None:
                    self._rollback(db)
                raise
            finally:
                if db is not None:
                    try:
                        db.close()
                    except (OSError, sqlite3.Error) as exc:
                        if failed:
                            log.error(
                                "multiuser_account_close_failed",
                                error_type=type(exc).__name__,
                                operation=op,
                            )
                        else:
                            self._failed(exc, operation=f"{op}_close")

    def _run_read(self, operation: str, fn: Callable[[sqlite3.Connection], _T]) -> _T:
        max_attempts = max(1, int(LOCK_RETRY_ATTEMPTS))
        for attempt in range(max_attempts):
            db: sqlite3.Connection | None = None
            close_error: Exception | None = None
            try:
                db = self._open_single_connection(write=False)
                result = fn(db)
                self._validate_paths()
                self._rollback(db)
            except AccountError:
                if db is not None:
                    self._rollback(db)
                    self._close_ignoring_errors(db)
                raise
            except (OSError, sqlite3.Error, ValueError, OverflowError) as exc:
                if db is not None:
                    self._rollback(db)
                    self._close_ignoring_errors(db)
                if _is_transient_lock_error(exc) and attempt + 1 < max_attempts:
                    time.sleep(_lock_retry_delay(attempt))
                    continue
                self._failed(exc, operation=operation, attempts=attempt + 1)
            except BaseException:
                if db is not None:
                    self._rollback(db)
                    self._close_ignoring_errors(db)
                raise
            else:
                try:
                    db.close()
                except (OSError, sqlite3.Error) as exc:
                    close_error = exc
                if close_error is not None:
                    self._failed(close_error, operation=f"{operation}_close")
                if attempt > 0:
                    log.warning(
                        "multiuser_account_store_lock_recovered",
                        operation=operation,
                        phase="read",
                        attempts=attempt + 1,
                    )
                return result
        raise AccountError("account_store_failed", 503)  # pragma: no cover

    @staticmethod
    def _close_ignoring_errors(db: sqlite3.Connection) -> None:
        try:
            db.close()
        except (OSError, sqlite3.Error) as exc:
            log.error("multiuser_account_close_failed", error_type=type(exc).__name__)

    @staticmethod
    def _rollback(db: sqlite3.Connection) -> None:
        try:
            if db.in_transaction:
                db.execute("ROLLBACK")
        except (OSError, sqlite3.Error) as exc:
            # Closing below still releases the connection. Preserve the original
            # safe failure while recording that rollback could not be confirmed.
            log.error("multiuser_account_rollback_failed", error_type=type(exc).__name__)

    def _now(self) -> float:
        try:
            now = float(self.clock())
        except (OSError, TypeError, ValueError, OverflowError) as exc:
            self._failed(exc)
        if not math.isfinite(now):
            raise AccountError("account_store_failed", 503)
        return now

    @staticmethod
    def _find(db: sqlite3.Connection, user_id: str) -> sqlite3.Row:
        if not isinstance(user_id, str) or len(user_id) != 36:
            raise AccountError("account_not_found", 404)
        row = db.execute("SELECT * FROM accounts WHERE id=?", (user_id,)).fetchone()
        if row is None:
            raise AccountError("account_not_found", 404)
        return row

    def create_user(
        self,
        username: str,
        password: str,
        role: str = "user",
        *,
        email: str | None = None,
        must_change_password: bool = False,
    ) -> Account:
        normalized = _username(username)
        normalized_email = _email(email)
        encoded = _password(password)
        if role not in ("admin", "user"):
            raise AccountError("invalid_role")
        try:
            salt = secrets.token_bytes(SCRYPT_SALT_BYTES)
            derived = _derive(encoded, salt)
            account = Account(str(uuid.uuid4()), normalized, role, True, normalized_email)
            with self._connection() as db:
                if db.execute("SELECT 1 FROM accounts WHERE username=?", (normalized,)).fetchone():
                    raise AccountError("username_exists", 409)
                if (
                    normalized_email is not None
                    and db.execute(
                        "SELECT 1 FROM accounts WHERE email=?", (normalized_email,)
                    ).fetchone()
                ):
                    raise AccountError("email_exists", 409)
                if db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] >= MAX_ACCOUNTS:
                    raise AccountError("account_limit_reached", 409)
                db.execute(
                    "INSERT INTO accounts "
                    "(id, username, role, enabled, salt, password_hash, "
                    "scrypt_n, scrypt_r, scrypt_p, email, must_change_password) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        account.id,
                        normalized,
                        role,
                        1,
                        salt,
                        derived,
                        SCRYPT_N,
                        SCRYPT_R,
                        SCRYPT_P,
                        normalized_email,
                        1 if must_change_password else 0,
                    ),
                )
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)
        log.info("multiuser_account_created", account_id=account.id, role=role)
        return account

    def set_email(self, user_id: str, email: str | None) -> Account:
        normalized_email = _email(email)
        with self._connection() as db:
            self._find(db, user_id)
            if (
                normalized_email is not None
                and db.execute(
                    "SELECT 1 FROM accounts WHERE email=? AND id!=?", (normalized_email, user_id)
                ).fetchone()
            ):
                raise AccountError("email_exists", 409)
            db.execute("UPDATE accounts SET email=? WHERE id=?", (normalized_email, user_id))
            account = _account(self._find(db, user_id))
        log.info(
            "multiuser_account_email_updated",
            account_id=user_id,
            has_email=normalized_email is not None,
        )
        return account

    def list_users(self) -> list[Account]:
        return self._run_read(
            "list_users",
            lambda db: [
                _account(row) for row in db.execute("SELECT * FROM accounts ORDER BY username")
            ],
        )

    def get_user(self, user_id: str) -> Account:
        return self._run_read("get_user", lambda db: _account(self._find(db, user_id)))

    @staticmethod
    def _governance_from_row(row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        raw_quota = row["quota_bytes"] if "quota_bytes" in keys else None
        quota_bytes = (
            int(raw_quota)
            if raw_quota is not None and int(raw_quota) > 0
            else DEFAULT_USER_QUOTA_BYTES
        )
        raw_last_active = row["last_active_at"] if "last_active_at" in keys else None
        raw_mcp = row["allow_mcp_harness"] if "allow_mcp_harness" in keys else 1
        raw_models = row["allow_custom_models"] if "allow_custom_models" in keys else 1
        raw_expires = row["expires_at"] if "expires_at" in keys else None
        raw_group = row["user_group"] if "user_group" in keys else None
        raw_must_change = row["must_change_password"] if "must_change_password" in keys else 0
        return {
            "email": row["email"],
            "last_active_at": float(raw_last_active) if raw_last_active is not None else None,
            "quota_bytes": quota_bytes,
            "allow_mcp_harness": bool(1 if raw_mcp is None else raw_mcp),
            "allow_custom_models": bool(1 if raw_models is None else raw_models),
            "expires_at": float(raw_expires) if raw_expires is not None else None,
            "user_group": str(raw_group).strip() if raw_group else None,
            "must_change_password": bool(raw_must_change),
        }

    def get_user_governance(self, user_id: str) -> dict[str, Any]:
        return self._run_read(
            "get_user_governance",
            lambda db: self._governance_from_row(self._find(db, user_id)),
        )

    def list_governance_map(self) -> dict[str, dict[str, Any]]:
        def _query(db: sqlite3.Connection) -> dict[str, dict[str, Any]]:
            rows = db.execute("SELECT * FROM accounts ORDER BY username").fetchall()
            return {str(row["id"]): self._governance_from_row(row) for row in rows}

        return self._run_read("list_governance_map", _query)

    def update_user_governance(
        self,
        user_id: str,
        *,
        quota_bytes: Any = _UNSET,
        allow_mcp_harness: bool | None = None,
        allow_custom_models: bool | None = None,
        expires_at: Any = _UNSET,
        user_group: Any = _UNSET,
        must_change_password: bool | None = None,
    ) -> dict[str, Any]:
        updates: list[str] = []
        params: list[Any] = []
        if quota_bytes is not _UNSET:
            if quota_bytes is None:
                updates.append("quota_bytes=NULL")
            else:
                if type(quota_bytes) is not int or quota_bytes <= 0:
                    raise AccountError("invalid_quota", 422)
                updates.append("quota_bytes=?")
                params.append(quota_bytes)
        if allow_mcp_harness is not None:
            if type(allow_mcp_harness) is not bool:
                raise AccountError("invalid_governance_flag", 422)
            updates.append("allow_mcp_harness=?")
            params.append(1 if allow_mcp_harness else 0)
        if allow_custom_models is not None:
            if type(allow_custom_models) is not bool:
                raise AccountError("invalid_governance_flag", 422)
            updates.append("allow_custom_models=?")
            params.append(1 if allow_custom_models else 0)
        if expires_at is not _UNSET:
            if expires_at is None:
                updates.append("expires_at=NULL")
            else:
                if (
                    type(expires_at) is bool
                    or not isinstance(expires_at, (int, float))
                    or not math.isfinite(float(expires_at))
                    or float(expires_at) <= 0
                ):
                    raise AccountError("invalid_expires_at", 422)
                updates.append("expires_at=?")
                params.append(float(expires_at))
        if user_group is not _UNSET:
            if user_group is None or (isinstance(user_group, str) and not user_group.strip()):
                updates.append("user_group=NULL")
            else:
                if not isinstance(user_group, str):
                    raise AccountError("invalid_user_group", 422)
                cleaned_group = user_group.strip()
                if len(cleaned_group) > 32 or any(ord(ch) < 32 for ch in cleaned_group):
                    raise AccountError("invalid_user_group", 422)
                updates.append("user_group=?")
                params.append(cleaned_group)
        if must_change_password is not None:
            if type(must_change_password) is not bool:
                raise AccountError("invalid_governance_flag", 422)
            updates.append("must_change_password=?")
            params.append(1 if must_change_password else 0)

        with self._connection() as db:
            self._find(db, user_id)
            if updates:
                params.append(user_id)
                db.execute(f"UPDATE accounts SET {', '.join(updates)} WHERE id=?", params)
            gov = self._governance_from_row(self._find(db, user_id))
        log.info("multiuser_account_governance_updated", account_id=user_id)
        return gov

    def touch_last_active(
        self, user_id: str, now: float | None = None, min_interval: float = 60.0
    ) -> None:
        if not isinstance(user_id, str) or len(user_id) != 36:
            return
        ts = self._now() if now is None else float(now)
        if not math.isfinite(ts):
            return
        coalesce = min_interval > 0
        with self._touch_lock:
            prev = self._last_active_touched.get(user_id)
            if coalesce and (
                user_id in self._last_active_in_flight
                or (prev is not None and (ts - prev) < min_interval)
            ):
                return
            if coalesce:
                self._last_active_in_flight.add(user_id)
        try:
            with self._connection(write=True, operation="touch_last_active") as db:
                cur = db.execute("UPDATE accounts SET last_active_at=? WHERE id=?", (ts, user_id))
                if cur.rowcount:
                    with self._touch_lock:
                        if len(self._last_active_touched) > MAX_ACCOUNTS * 2:
                            self._last_active_touched.clear()
                        self._last_active_touched[user_id] = ts
        except AccountError as exc:
            if (
                coalesce
                and exc.code == "account_store_failed"
                and _is_transient_lock_error(exc.__cause__)
            ):
                log.warning(
                    "multiuser_account_touch_deferred",
                    operation="touch_last_active",
                    error_type=type(exc.__cause__).__name__,
                )
                return
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc, operation="touch_last_active")
        finally:
            if coalesce:
                with self._touch_lock:
                    self._last_active_in_flight.discard(user_id)

    def delete_user(
        self, user_id: str, actor_user_id: str, *, primary_user_id: str | None = None
    ) -> bool:
        if user_id == actor_user_id:
            raise AccountError("cannot_delete_self", 409)
        if primary_user_id is not None and user_id == primary_user_id:
            raise AccountError("cannot_delete_primary", 409)
        try:
            with self._connection() as db:
                row = self._find(db, user_id)
                if row["role"] == "admin" and row["enabled"]:
                    count = db.execute(
                        "SELECT COUNT(*) FROM accounts WHERE role='admin' AND enabled=1"
                    ).fetchone()[0]
                    if count <= 1:
                        raise AccountError("last_active_admin", 409)
                db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
                self._revoke_oauth(db, user_id)
                buckets = [self._bucket(row["username"])]
                if row["email"]:
                    buckets.append(self._bucket(row["email"]))
                for bucket_name in buckets:
                    db.execute("DELETE FROM login_failures WHERE bucket=?", (bucket_name,))
                db.execute("DELETE FROM accounts WHERE id=?", (user_id,))
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)
        with self._touch_lock:
            self._last_active_touched.pop(user_id, None)
        log.info("multiuser_account_deleted", account_id=user_id, actor_id=actor_user_id)
        return True

    @staticmethod
    def _revoke_oauth_with_counts(db: sqlite3.Connection, user_id: str) -> tuple[int, int]:
        # Older stores have no facade schema. Once any OAuth table exists,
        # partial/corrupt schema must fail the enclosing account transaction.
        revoked_oauth = 0
        revoked_mcp = 0
        exists = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name GLOB 'mcp_oauth_*' LIMIT 1"
        ).fetchone()
        if exists is not None:
            cur_grants = db.execute(
                "UPDATE mcp_oauth_grants SET revoked=1 WHERE user_id=? AND revoked=0",
                (user_id,),
            )
            revoked_oauth = max(0, int(cur_grants.rowcount or 0))
            db.execute("UPDATE mcp_oauth_requests SET consumed=1 WHERE user_id=?", (user_id,))
        pat_table = db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='mcp_api_tokens' LIMIT 1"
        ).fetchone()
        if pat_table is not None:
            cur_pats = db.execute(
                "UPDATE mcp_api_tokens SET revoked=1 WHERE user_id=? AND revoked=0",
                (user_id,),
            )
            revoked_mcp = max(0, int(cur_pats.rowcount or 0))
        return revoked_oauth, revoked_mcp

    @classmethod
    def _revoke_oauth(cls, db: sqlite3.Connection, user_id: str) -> None:
        cls._revoke_oauth_with_counts(db, user_id)

    def _handover_team_handoff_resources(
        self, *, actor_id: str, target_user_id: str, successor_user_id: str
    ) -> int:
        handoff_db = self.root / "shared" / "team-handoff-projects.sqlite3"
        try:
            info = handoff_db.lstat()
        except FileNotFoundError:
            return 0
        if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            return 0
        reassigned = 0
        try:
            with closing(sqlite3.connect(handoff_db)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                has_items = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='project_items' LIMIT 1"
                ).fetchone()
                if has_items is None:
                    return 0
                cols = {row[1] for row in db.execute("PRAGMA table_info(project_items)").fetchall()}
                where_deleted = "AND deleted_at IS NULL" if "deleted_at" in cols else ""
                rows = db.execute(
                    f"SELECT team_id, project_id, kind, object_id FROM project_items "
                    f"WHERE owner_id=? {where_deleted}",
                    (target_user_id,),
                ).fetchall()
                if not rows:
                    return 0
                if "lock_version" in cols:
                    cur = db.execute(
                        f"UPDATE project_items SET owner_id=?, lock_version=lock_version+1 "
                        f"WHERE owner_id=? {where_deleted}",
                        (successor_user_id, target_user_id),
                    )
                else:
                    cur = db.execute(
                        f"UPDATE project_items SET owner_id=? WHERE owner_id=? {where_deleted}",
                        (successor_user_id, target_user_id),
                    )
                reassigned = max(0, int(cur.rowcount or 0))
                has_audit = db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='handoff_audit_log' LIMIT 1"
                ).fetchone()
                if has_audit is not None:
                    for row in rows:
                        entry = build_audit_entry(
                            actor_id=actor_id,
                            resource=f"item:{row[0]}/{row[1]}/{row[2]}/{row[3]}",
                            action="owner.handover",
                            detail={
                                "from_user_id": target_user_id,
                                "to_user_id": successor_user_id,
                            },
                        )
                        db.execute(
                            "INSERT INTO handoff_audit_log "
                            "(team_id, project_id, actor_id, resource, action, timestamp, detail) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (
                                row[0],
                                row[1],
                                entry["actor_id"],
                                entry["resource"],
                                entry["action"],
                                entry["timestamp"],
                                json.dumps(entry.get("detail") or {}),
                            ),
                        )
        except (OSError, sqlite3.Error) as exc:
            log.warning(
                "multiuser_offboard_team_handover_failed",
                account_id=target_user_id,
                error_type=type(exc).__name__,
            )
            raise AccountError("offboard_handover_failed", 503) from exc
        return reassigned

    def offboard_user(
        self,
        actor_id: str,
        target_user_id: str,
        *,
        successor_user_id: str | None = None,
        reason: str = "",
        primary_user_id: str | None = None,
        resource_handover: Callable[[str, str], Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically disable account, revoke sessions/MCP tokens, audit, and hand over resources."""
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise AccountError("invalid_actor", 400)
        if not isinstance(reason, str):
            raise AccountError("invalid_offboard_reason", 422)
        clean_actor_id = actor_id.strip()[:128]
        clean_reason = "".join(ch for ch in reason.strip() if ord(ch) >= 32 and ord(ch) != 127)[
            :256
        ]
        if target_user_id == clean_actor_id:
            raise AccountError("cannot_offboard_self", 409)
        if primary_user_id is not None and target_user_id == primary_user_id:
            raise AccountError("cannot_offboard_primary", 409)
        if successor_user_id is not None and successor_user_id == target_user_id:
            raise AccountError("invalid_successor", 422)

        revoked_sessions = 0
        revoked_oauth = 0
        revoked_mcp = 0
        try:
            with self._connection(write=True, operation="offboard_user") as db:
                if len(clean_actor_id) == 36:
                    actor_row = self._find(db, clean_actor_id)
                    if not actor_row["enabled"] or actor_row["role"] != "admin":
                        raise AccountError("administrator_required", 403)
                target_row = self._find(db, target_user_id)
                if target_row["role"] == "admin" and target_row["enabled"]:
                    active_admins = db.execute(
                        "SELECT COUNT(*) FROM accounts WHERE role='admin' AND enabled=1"
                    ).fetchone()[0]
                    if active_admins <= 1:
                        raise AccountError("last_active_admin", 409)
                if successor_user_id is not None:
                    successor_row = self._find(db, successor_user_id)
                    if not successor_row["enabled"]:
                        raise AccountError("successor_disabled", 409)

                db.execute("UPDATE accounts SET enabled=0 WHERE id=?", (target_user_id,))
                cur_sessions = db.execute("DELETE FROM sessions WHERE user_id=?", (target_user_id,))
                revoked_sessions = max(0, int(cur_sessions.rowcount or 0))
                revoked_oauth, revoked_mcp = self._revoke_oauth_with_counts(db, target_user_id)
                buckets = [self._bucket(target_row["username"])]
                if target_row["email"]:
                    buckets.append(self._bucket(target_row["email"]))
                for bucket_name in buckets:
                    db.execute("DELETE FROM login_failures WHERE bucket=?", (bucket_name,))

                audit_entry = build_audit_entry(
                    actor_id=actor_id,
                    resource=f"account:{target_user_id}",
                    action="account.offboard",
                    detail={
                        "target_username": target_row["username"],
                        "successor_user_id": successor_user_id,
                        "reason": clean_reason,
                        "revoked_sessions": revoked_sessions,
                        "revoked_oauth_grants": revoked_oauth,
                        "revoked_mcp_tokens": revoked_mcp,
                    },
                )
                db.execute(
                    "INSERT INTO account_audit_log "
                    "(actor_id, target_user_id, resource, action, timestamp, detail) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        audit_entry["actor_id"],
                        target_user_id,
                        audit_entry["resource"],
                        audit_entry["action"],
                        audit_entry["timestamp"],
                        json.dumps(audit_entry.get("detail") or {}),
                    ),
                )
                disabled_account = _account(self._find(db, target_user_id))
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc, operation="offboard_user")

        with self._touch_lock:
            self._last_active_touched.pop(target_user_id, None)

        handover_summary: dict[str, Any] = {
            "successor_user_id": successor_user_id,
            "reassigned_handoff_items": 0,
            "custom_handover": None,
        }
        if successor_user_id is not None:
            handover_summary["reassigned_handoff_items"] = self._handover_team_handoff_resources(
                actor_id=actor_id,
                target_user_id=target_user_id,
                successor_user_id=successor_user_id,
            )
            if resource_handover is not None:
                try:
                    handover_summary["custom_handover"] = resource_handover(
                        target_user_id, successor_user_id
                    )
                except AccountError:
                    raise
                except Exception as exc:
                    log.warning(
                        "multiuser_offboard_custom_handover_failed",
                        account_id=target_user_id,
                        error_type=type(exc).__name__,
                    )
                    raise AccountError("offboard_handover_failed", 503) from exc

        log.info(
            "multiuser_account_offboarded",
            account_id=target_user_id,
            actor_id=actor_id,
            successor_id=successor_user_id,
            revoked_sessions=revoked_sessions,
            revoked_oauth_grants=revoked_oauth,
            revoked_mcp_tokens=revoked_mcp,
        )
        return {
            "account": disabled_account.public(),
            "offboarded_by": actor_id,
            "successor_user_id": successor_user_id,
            "reason": clean_reason,
            "revoked_sessions": revoked_sessions,
            "revoked_oauth_grants": revoked_oauth,
            "revoked_mcp_tokens": revoked_mcp,
            "handover": handover_summary,
            "audit": audit_entry,
        }

    def list_audit_events(
        self, *, target_user_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        bounded = max(1, min(int(limit), 500))

        def _query(db: sqlite3.Connection) -> list[dict[str, Any]]:
            if target_user_id is not None:
                rows = db.execute(
                    "SELECT id, actor_id, target_user_id, resource, action, timestamp, detail "
                    "FROM account_audit_log WHERE target_user_id=? ORDER BY id DESC LIMIT ?",
                    (target_user_id, bounded),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, actor_id, target_user_id, resource, action, timestamp, detail "
                    "FROM account_audit_log ORDER BY id DESC LIMIT ?",
                    (bounded,),
                ).fetchall()
            items: list[dict[str, Any]] = []
            for row in rows:
                item: dict[str, Any] = {
                    "id": int(row["id"]),
                    "actor_id": str(row["actor_id"]),
                    "target_user_id": str(row["target_user_id"]),
                    "resource": str(row["resource"]),
                    "action": str(row["action"]),
                    "timestamp": str(row["timestamp"]),
                }
                if row["detail"]:
                    item["detail"] = json.loads(row["detail"])
                items.append(item)
            return items

        return self._run_read("list_audit_events", _query)

    def set_enabled(self, user_id: str, enabled: bool) -> Account:
        if not isinstance(enabled, bool):
            raise AccountError("invalid_enabled")
        with self._connection() as db:
            row = self._find(db, user_id)
            if not enabled and row["role"] == "admin" and row["enabled"]:
                count = db.execute(
                    "SELECT COUNT(*) FROM accounts WHERE role='admin' AND enabled=1"
                ).fetchone()[0]
                if count <= 1:
                    raise AccountError("last_active_admin", 409)
            db.execute("UPDATE accounts SET enabled=? WHERE id=?", (int(enabled), user_id))
            if not enabled:
                db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
                self._revoke_oauth(db, user_id)
            account = _account(self._find(db, user_id))
        log.info("multiuser_account_enabled_changed", account_id=user_id, enabled=enabled)
        return account

    def reset_password(
        self, user_id: str, password: str, *, must_change_password: bool = False
    ) -> None:
        encoded = _password(password)
        try:
            salt = secrets.token_bytes(SCRYPT_SALT_BYTES)
            derived = _derive(encoded, salt)
            with self._connection() as db:
                row = self._find(db, user_id)
                db.execute(
                    "UPDATE accounts SET salt=?,password_hash=?,scrypt_n=?,scrypt_r=?,scrypt_p=?,must_change_password=? WHERE id=?",
                    (
                        salt,
                        derived,
                        SCRYPT_N,
                        SCRYPT_R,
                        SCRYPT_P,
                        1 if must_change_password else 0,
                        user_id,
                    ),
                )
                db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
                self._revoke_oauth(db, user_id)
                buckets = [self._bucket(row["username"])]
                if row["email"]:
                    buckets.append(self._bucket(row["email"]))
                for bucket_name in buckets:
                    db.execute("DELETE FROM login_failures WHERE bucket=?", (bucket_name,))
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)
        log.info("multiuser_account_password_reset", account_id=user_id)

    def change_password(
        self, user_id: str, current_password: str, new_password: str, *, keep_token: str = ""
    ) -> int:
        try:
            current_encoded = _password(current_password)
        except AccountError:
            current_encoded = b""
        new_encoded = _password(new_password)
        keep_hash = self._token_hash(keep_token)
        revoked = 0
        try:
            salt = secrets.token_bytes(SCRYPT_SALT_BYTES)
            derived = _derive(new_encoded, salt)
            with self._connection() as db:
                row = self._find(db, user_id)
                if not current_encoded or not self._verify(row, current_encoded):
                    raise AccountError("invalid_credentials", 401)
                db.execute(
                    "UPDATE accounts SET salt=?,password_hash=?,scrypt_n=?,scrypt_r=?,scrypt_p=?,must_change_password=0 WHERE id=?",
                    (salt, derived, SCRYPT_N, SCRYPT_R, SCRYPT_P, user_id),
                )
                if keep_hash:
                    cur = db.execute(
                        "DELETE FROM sessions WHERE user_id=? AND token_hash!=?",
                        (user_id, keep_hash),
                    )
                else:
                    cur = db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
                revoked = max(0, int(cur.rowcount or 0))
                self._revoke_oauth(db, user_id)
                buckets = [self._bucket(row["username"])]
                if row["email"]:
                    buckets.append(self._bucket(row["email"]))
                for bucket_name in buckets:
                    db.execute("DELETE FROM login_failures WHERE bucket=?", (bucket_name,))
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)
        log.info("multiuser_account_password_changed", account_id=user_id, revoked=revoked)
        return revoked

    def active_session_count(self, user_id: str) -> int:
        now = self._now()

        def _query(db: sqlite3.Connection) -> int:
            row = db.execute(
                "SELECT COUNT(*) FROM sessions WHERE user_id=? AND expires_at>?",
                (user_id, now),
            ).fetchone()
            return int(row[0]) if row else 0

        return self._run_read("active_session_count", _query)

    def active_session_counts(self) -> dict[str, int]:
        now = self._now()

        def _query(db: sqlite3.Connection) -> dict[str, int]:
            rows = db.execute(
                "SELECT user_id, COUNT(*) AS cnt FROM sessions WHERE expires_at>? GROUP BY user_id",
                (now,),
            ).fetchall()
            return {str(row["user_id"]): int(row["cnt"]) for row in rows}

        return self._run_read("active_session_counts", _query)

    def revoke_all_sessions(self, user_id: str) -> int:
        now = self._now()
        try:
            with self._connection() as db:
                self._find(db, user_id)
                db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
                cur = db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
                revoked = max(0, int(cur.rowcount or 0))
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)
        log.info("multiuser_account_all_sessions_revoked", account_id=user_id, revoked=revoked)
        return revoked

    def revoke_other_sessions(self, user_id: str, current_token: str) -> int:
        keep_hash = self._token_hash(current_token)
        now = self._now()
        try:
            with self._connection() as db:
                db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
                if keep_hash:
                    cur = db.execute(
                        "DELETE FROM sessions WHERE user_id=? AND token_hash!=?",
                        (user_id, keep_hash),
                    )
                else:
                    cur = db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
                revoked = max(0, int(cur.rowcount or 0))
        except (OSError, ValueError) as exc:
            self._failed(exc)
        log.info("multiuser_account_other_sessions_revoked", account_id=user_id, revoked=revoked)
        return revoked

    def touch_session(
        self,
        token: str,
        *,
        now: float | None = None,
        min_interval: float = 60.0,
        user_agent: str | None = None,
    ) -> None:
        token_hash = self._token_hash(token)
        if token_hash is None:
            return
        ts = self._now() if now is None else float(now)
        if not math.isfinite(ts):
            return
        parsed_label, parsed_type = (
            parse_user_agent_device(user_agent) if user_agent else ("", "unknown")
        )
        has_known_ua = bool(
            user_agent
            and (parsed_type != "unknown" or (parsed_label and parsed_label != "未知设备 · 浏览器"))
        )
        coalesce = min_interval > 0
        with self._touch_lock:
            prev = self._session_last_touched.get(token_hash)
            needs_backfill = has_known_ua and token_hash not in self._session_device_known
            if coalesce and (
                token_hash in self._session_touch_in_flight
                or (not needs_backfill and prev is not None and (ts - prev) < min_interval)
            ):
                return
            if coalesce:
                self._session_touch_in_flight.add(token_hash)
        try:
            with self._connection(write=True, operation="touch_session") as db:
                if has_known_ua:
                    cur = db.execute(
                        "UPDATE sessions "
                        "SET last_seen_at=?, "
                        "device_label = CASE "
                        "  WHEN device_label IS NULL OR device_label = '' OR device_label = '未知设备 · 浏览器' "
                        "  THEN ? ELSE device_label END, "
                        "device_type = CASE "
                        "  WHEN device_type IS NULL OR device_type = '' OR device_type = 'unknown' "
                        "  THEN ? ELSE device_type END "
                        "WHERE token_hash=? AND expires_at>?",
                        (ts, parsed_label, parsed_type, token_hash, ts),
                    )
                else:
                    cur = db.execute(
                        "UPDATE sessions SET last_seen_at=? WHERE token_hash=? AND expires_at>?",
                        (ts, token_hash, ts),
                    )
                if cur.rowcount:
                    with self._touch_lock:
                        if len(self._session_last_touched) > MAX_ACCOUNTS * MAX_SESSIONS_PER_USER:
                            self._session_last_touched.clear()
                            self._session_device_known.clear()
                        self._session_last_touched[token_hash] = ts
                        if has_known_ua:
                            self._session_device_known.add(token_hash)
        except AccountError as exc:
            if (
                coalesce
                and exc.code == "account_store_failed"
                and _is_transient_lock_error(exc.__cause__)
            ):
                log.warning(
                    "multiuser_account_touch_deferred",
                    operation="touch_session",
                    error_type=type(exc.__cause__).__name__,
                )
                return
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc, operation="touch_session")
        finally:
            if coalesce:
                with self._touch_lock:
                    self._session_touch_in_flight.discard(token_hash)

    def list_sessions(self, user_id: str, *, current_token: str = "") -> list[dict[str, Any]]:
        current_hash = self._token_hash(current_token)
        now = self._now()
        try:
            with self._connection() as db:
                self._find(db, user_id)
                db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
                rows = db.execute(
                    "SELECT token_hash, session_id, device_label, device_type, "
                    "created_at, last_seen_at, expires_at "
                    "FROM sessions WHERE user_id=? AND expires_at>? "
                    "ORDER BY COALESCE(last_seen_at, created_at) DESC, created_at DESC",
                    (user_id, now),
                ).fetchall()
                items: list[dict[str, Any]] = []
                for row in rows:
                    sid = row["session_id"]
                    if not sid:
                        sid = str(uuid.uuid4())
                        db.execute(
                            "UPDATE sessions SET session_id=? WHERE token_hash=?",
                            (sid, row["token_hash"]),
                        )
                    created = float(row["created_at"])
                    last_seen = (
                        float(row["last_seen_at"]) if row["last_seen_at"] is not None else created
                    )
                    items.append(
                        {
                            "session_id": str(sid),
                            "device_label": row["device_label"] or "未知设备 · 浏览器",
                            "device_type": row["device_type"] or "unknown",
                            "created_at": created,
                            "last_seen_at": last_seen,
                            "expires_at": float(row["expires_at"]),
                            "is_current": bool(
                                current_hash
                                and hmac.compare_digest(str(row["token_hash"]), current_hash)
                            ),
                        }
                    )
                return items
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)

    def revoke_session(self, user_id: str, session_id: str, *, current_token: str = "") -> bool:
        if not isinstance(session_id, str) or not _SESSION_ID_RE.fullmatch(session_id):
            raise AccountError("session_not_found", 404)
        current_hash = self._token_hash(current_token)
        now = self._now()
        removed_hash: str | None = None
        try:
            with self._connection() as db:
                self._find(db, user_id)
                db.execute("DELETE FROM sessions WHERE expires_at<=?", (now,))
                row = db.execute(
                    "SELECT token_hash FROM sessions WHERE user_id=? AND session_id=? AND expires_at>?",
                    (user_id, session_id, now),
                ).fetchone()
                if row is None:
                    raise AccountError("session_not_found", 404)
                token_hash = str(row["token_hash"])
                if current_hash and hmac.compare_digest(token_hash, current_hash):
                    raise AccountError(
                        "cannot_revoke_current_session",
                        409,
                        "当前设备请使用「退出登录」下线。",
                    )
                db.execute(
                    "DELETE FROM sessions WHERE user_id=? AND session_id=?",
                    (user_id, session_id),
                )
                removed_hash = token_hash
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)
        if removed_hash is not None:
            with self._touch_lock:
                self._session_last_touched.pop(removed_hash, None)
        log.info("multiuser_account_session_revoked", account_id=user_id, session_id=session_id)
        return True

    def clear_login_failures(self, username: str) -> int:
        if not isinstance(username, str) or not username.strip():
            return 0
        raw = username.strip().lower()
        try:
            with self._connection() as db:
                buckets: set[str] = {self._bucket(raw)}
                row = db.execute(
                    "SELECT username, email FROM accounts WHERE username=? OR email=?",
                    (raw, raw),
                ).fetchone()
                if row is not None:
                    buckets.add(self._bucket(row["username"]))
                    if row["email"]:
                        buckets.add(self._bucket(row["email"]))
                cleared = 0
                for bucket_name in buckets:
                    cur = db.execute("DELETE FROM login_failures WHERE bucket=?", (bucket_name,))
                    cleared += max(0, int(cur.rowcount or 0))
        except AccountError:
            raise
        except (OSError, ValueError) as exc:
            self._failed(exc)
        log.info("multiuser_account_login_failures_cleared", cleared=cleared)
        return cleared

    @staticmethod
    def _bucket(username: str) -> str:
        return "user:" + hashlib.sha256(username.encode("utf-8")).hexdigest()

    @staticmethod
    def _token_hash(token: str) -> str | None:
        if not isinstance(token, str) or not _TOKEN.fullmatch(token):
            return None
        return hashlib.sha256(token.encode("ascii")).hexdigest()

    @staticmethod
    def _verify(row: sqlite3.Row | None, password: bytes) -> bool:
        if row is None:
            _derive(password, _DUMMY_SALT)
            return False
        if (
            (row["scrypt_n"], row["scrypt_r"], row["scrypt_p"]) != (SCRYPT_N, SCRYPT_R, SCRYPT_P)
            or not isinstance(row["salt"], bytes)
            or len(row["salt"]) != SCRYPT_SALT_BYTES
            or not isinstance(row["password_hash"], bytes)
            or len(row["password_hash"]) != SCRYPT_BYTES
        ):
            raise AccountError("account_store_failed", 503)
        return hmac.compare_digest(_derive(password, row["salt"]), row["password_hash"])

    def login(
        self,
        username: str,
        password: str,
        *,
        user_agent: str | None = None,
        device_label: str | None = None,
        device_type: str | None = None,
    ) -> tuple[str, Account]:
        lookup_column = "username"
        if isinstance(username, str) and "@" in username:
            try:
                normalized = _email(username) or "!invalid"
                lookup_column = "email"
            except AccountError:
                normalized = "!invalid"
        else:
            try:
                normalized = _username(username)
            except AccountError:
                normalized = "!invalid"
        try:
            encoded = _password(password)
        except AccountError:
            encoded = b""
        bucket = self._bucket(normalized)
        now = self._now()
        result = None
        expired_account_id: str | None = None
        with self._connection() as db:
            # Future-dated buckets remain limiting if the system clock moves
            # backwards. Expired rows are removed so arbitrary names stay bounded.
            db.execute(
                "DELETE FROM login_failures WHERE window_start <= ?", (now - LOGIN_WINDOW_SECONDS,)
            )
            for name, limit in (
                ("global", LOGIN_GLOBAL_FAILURE_LIMIT),
                (bucket, LOGIN_USERNAME_FAILURE_LIMIT),
            ):
                failure = db.execute(
                    "SELECT failures FROM login_failures WHERE bucket=?", (name,)
                ).fetchone()
                if failure is not None and failure[0] >= limit:
                    raise AccountError("login_rate_limited", 429)
            if lookup_column == "email":
                row = db.execute("SELECT * FROM accounts WHERE email=?", (normalized,)).fetchone()
            else:
                row = db.execute(
                    "SELECT * FROM accounts WHERE username=?", (normalized,)
                ).fetchone()
            account_bucket = self._bucket(row["username"]) if row is not None else None
            if account_bucket is not None and account_bucket != bucket:
                failure = db.execute(
                    "SELECT failures FROM login_failures WHERE bucket=?", (account_bucket,)
                ).fetchone()
                if failure is not None and failure[0] >= LOGIN_USERNAME_FAILURE_LIMIT:
                    raise AccountError("login_rate_limited", 429)
            verified = self._verify(row, encoded) if encoded else False
            if verified and row is not None and row["enabled"]:
                keys = row.keys()
                raw_expires = row["expires_at"] if "expires_at" in keys else None
                if raw_expires is not None and now >= float(raw_expires):
                    expired_account_id = str(row["id"])
                else:
                    token = secrets.token_urlsafe(32)
                    db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
                    # Keep the newest 15 before inserting the sixteenth session.
                    db.execute(
                        "DELETE FROM sessions WHERE token_hash IN (SELECT token_hash FROM sessions "
                        "WHERE user_id=? ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?)",
                        (row["id"], MAX_SESSIONS_PER_USER - 1),
                    )
                    parsed_label, parsed_type = parse_user_agent_device(user_agent)
                    resolved_label = _clean_device_label(device_label) or parsed_label
                    resolved_type = _clean_device_type(device_type) or parsed_type
                    session_id = str(uuid.uuid4())
                    token_hash = self._token_hash(token)
                    db.execute(
                        "INSERT INTO sessions "
                        "(token_hash, user_id, created_at, expires_at, "
                        "session_id, device_label, device_type, last_seen_at) "
                        "VALUES (?,?,?,?,?,?,?,?)",
                        (
                            token_hash,
                            row["id"],
                            now,
                            now + SESSION_TTL_SECONDS,
                            session_id,
                            resolved_label,
                            resolved_type,
                            now,
                        ),
                    )
                    db.execute("UPDATE accounts SET last_active_at=? WHERE id=?", (now, row["id"]))
                    db.execute("DELETE FROM login_failures WHERE bucket=?", (bucket,))
                    if account_bucket is not None and account_bucket != bucket:
                        db.execute("DELETE FROM login_failures WHERE bucket=?", (account_bucket,))
                    with self._touch_lock:
                        self._last_active_touched[row["id"]] = now
                        if token_hash:
                            self._session_last_touched[token_hash] = now
                    result = (token, _account(row))
            else:
                failure_buckets = ["global", bucket]
                if account_bucket is not None and account_bucket != bucket:
                    failure_buckets.append(account_bucket)
                for name in failure_buckets:
                    db.execute(
                        "INSERT INTO login_failures VALUES (?,?,1) ON CONFLICT(bucket) "
                        "DO UPDATE SET failures=failures+1",
                        (name, now),
                    )
        if expired_account_id is not None:
            log.info("multiuser_login_expired", account_id=expired_account_id)
            raise AccountError("account_expired", 403, "账号已过期，请联系管理员续期。")
        if result is None:
            log.info("multiuser_login_rejected")
            raise AccountError("invalid_credentials", 401)
        log.info("multiuser_login_accepted", account_id=result[1].id)
        return result

    def authenticate(self, token: str, *, require_current_password: bool = False) -> Account | None:
        token_hash = self._token_hash(token)
        if token_hash is None:
            return None
        now = self._now()

        def _query(db: sqlite3.Connection) -> Account | None:
            row = db.execute(
                "SELECT accounts.* FROM sessions JOIN accounts ON accounts.id=sessions.user_id "
                "WHERE sessions.token_hash=? AND sessions.expires_at>? "
                "AND sessions.created_at<=? AND accounts.enabled=1",
                (token_hash, now, now),
            ).fetchone()
            if row is None:
                return None
            keys = row.keys()
            raw_expires = row["expires_at"] if "expires_at" in keys else None
            if raw_expires is not None and now >= float(raw_expires):
                raise AccountError("account_expired", 403, "账号已过期，请联系管理员续期。")
            if require_current_password and row["must_change_password"]:
                raise AccountError("password_change_required", 403)
            return _account(row)

        return self._run_read("authenticate", _query)

    def logout(self, token: str) -> None:
        token_hash = self._token_hash(token)
        if token_hash is None:
            return
        with self._connection() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))
        with self._touch_lock:
            self._session_last_touched.pop(token_hash, None)
        log.info("multiuser_logout")
