"""Read-only WorkDisk PIT lake + authoritative statement receipt account verifier.

Implements the `store.rsi_verify_account` contract consumed by `ledger.references()`,
`backtest.py`, and `simulation.py`.

Strict safety invariants:
- Pure stdlib `sqlite3` strictly read-only (`file:...?mode=ro`, `uri=True` + `PRAGMA query_only=ON`).
- Accesses the PIT lake via `app.research_web.datahub.pit_facade` (no direct `pit_lake`,
  `market_store`, or `research_engine` imports).
- Enforces APFS VolumeUUID `2BC466D2-FD62-4395-86AC-45CFF653BC51` whenever reading under
  `/Volumes/WorkDisk` (supports explicit `lake_db_path` override for isolated test fixtures).
- Fails closed (`return None` -> `status="blocked"`) whenever WorkDisk is absent, UUID mismatches,
  symbol/date is missing, prices fall outside real daily bars/NAVs, or statement receipts mismatch.
- Never fabricates fills, prices, dividends, or statement receipts.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import plistlib
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
from calendar import monthrange
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from urllib.parse import quote

from core.observability import get_logger

from ..datahub import pit_facade
from .contracts import canonical, digest

log = get_logger(__name__)

EXPECTED_WORKDISK_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
WORKDISK_MOUNT = "/Volumes/WorkDisk"
RECEIPTS_DIRNAME = "rsi_account_receipts"
SOURCE_BROKER_STATEMENT = "broker_statement"
SOURCE_PIT_LAKE_REPLAY = "pit_lake_replay"
_MAX_PIT_REPLAY_ENTRIES = 50
_UUID_CACHE_TTL_SEC = 60.0
_PRICE_TOL = Decimal("0.0001")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")


def _dec(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None


def _close_enough(left: Any, right: Any, tol: Decimal = _PRICE_TOL) -> bool:
    a, b = _dec(left), _dec(right)
    if a is None or b is None:
        return False
    return abs(a - b) <= tol


def _safe_segment(value: Any) -> str | None:
    if not isinstance(value, str) or not _SAFE_ID_RE.fullmatch(value):
        return None
    if "/" in value or "\\" in value or ".." in value:
        return None
    return value


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _ref_id(prefix: str, *parts: str) -> str:
    h = hashlib.sha256(":".join(parts).encode("utf-8")).hexdigest()[:16]
    raw = f"{prefix}:{':'.join(parts[:2])}:{h}"
    return raw[:128]


def _normalize_date_str(value: Any) -> str | None:
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        return None
    try:
        parsed = date.fromisoformat(value)
        return parsed.isoformat() if parsed.isoformat() == value else None
    except ValueError:
        return None


def _context_today(context: dict[str, Any]) -> date:
    raw = context.get("now")
    if isinstance(raw, str) and raw:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is not None:
            return parsed.astimezone(UTC).date()
    return datetime.now(UTC).date()


def write_account_receipt_json(
    receipt_root: Path,
    owner: str,
    account_id: str,
    document: dict[str, Any],
) -> Path:
    """Operator/test helper to write an authoritative JSON statement receipt file."""
    clean_owner = _safe_segment(owner)
    clean_account = _safe_segment(account_id)
    if not clean_owner or clean_owner == "local_primary" or not clean_account:
        raise ValueError("invalid_account_receipt_identity")
    target = Path(receipt_root) / clean_owner / f"{clean_account}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "rsi-account-receipts-v1",
        "owner": clean_owner,
        "account_id": clean_account,
        **{k: v for k, v in document.items() if k not in ("schema", "owner", "account_id")},
    }
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return target


def write_pit_replay_receipt_json(
    receipt_root: Path,
    owner: str,
    account_id: str,
    backtest_entry: dict[str, Any],
) -> Path:
    """Atomically persist a tamper-evident `pit_lake_replay` receipt usable ONLY for M5 backtest.

    Stored separately from broker statements (`<account_id>.pit_replay.json`) so it never
    clobbers an operator's broker statement file and is never consulted by M6 simulation/reconcile.
    """
    clean_owner = _safe_segment(owner)
    clean_account = _safe_segment(account_id)
    if not clean_owner or clean_owner == "local_primary" or not clean_account:
        raise ValueError("invalid_account_receipt_identity")
    if not isinstance(backtest_entry, dict):
        raise TypeError("invalid_pit_replay_entry")
    events_sha = str(backtest_entry.get("events_sha256") or "").strip()
    symbol = str(backtest_entry.get("symbol") or "").strip()
    rid = str(backtest_entry.get("receipt_id") or "").strip()
    if not events_sha or not symbol or not rid:
        raise ValueError("incomplete_pit_replay_entry")

    account_dir = Path(receipt_root) / clean_owner
    account_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = account_dir / f"{clean_account}.pit_replay.json"

    existing_entries: list[dict[str, Any]] = []
    if target.is_file():
        try:
            prev = json.loads(target.read_text(encoding="utf-8"))
            if (
                isinstance(prev, dict)
                and prev.get("schema") == "rsi-account-receipts-v1"
                and prev.get("source") == SOURCE_PIT_LAKE_REPLAY
                and prev.get("owner") == clean_owner
                and prev.get("account_id") == clean_account
                and isinstance(prev.get("backtests"), list)
            ):
                existing_entries = [
                    e
                    for e in prev["backtests"]
                    if isinstance(e, dict) and e.get("events_sha256") != events_sha
                ]
        except (OSError, ValueError):
            existing_entries = []

    normalized_entry = {
        **backtest_entry,
        "source": SOURCE_PIT_LAKE_REPLAY,
        "account_id": clean_account,
        "symbol": symbol,
        "receipt_id": rid,
        "events_sha256": events_sha,
    }
    entries = [*existing_entries[-(_MAX_PIT_REPLAY_ENTRIES - 1) :], normalized_entry]
    payload = {
        "schema": "rsi-account-receipts-v1",
        "source": SOURCE_PIT_LAKE_REPLAY,
        "owner": clean_owner,
        "account_id": clean_account,
        "backtests": entries,
    }
    encoded = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    tmp_name: str | None = None
    try:
        fd, tmp_name = tempfile.mkstemp(prefix="pit-replay-", dir=account_dir)
        os.chmod(tmp_name, 0o600)
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, target)
        tmp_name = None
    finally:
        if tmp_name is not None and os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return target


class WorkDiskAccountVerifier:
    """Read-only PIT lake + authoritative statement verifier for M5/M6 real accounts."""

    def __init__(
        self,
        store_root: Path | str,
        *,
        lake_db_path: Path | str | None = None,
        receipt_root: Path | str | None = None,
        expected_workdisk_uuid: str = EXPECTED_WORKDISK_UUID,
        workdisk_mount: str = WORKDISK_MOUNT,
    ) -> None:
        self.store_root = Path(store_root)
        self.lake_db_path = Path(lake_db_path) if lake_db_path is not None else None
        self.receipt_root = (
            Path(receipt_root) if receipt_root is not None else (self.store_root / RECEIPTS_DIRNAME)
        )
        self.expected_workdisk_uuid = expected_workdisk_uuid.strip().upper()
        self.workdisk_mount = str(workdisk_mount)
        self._lock = threading.RLock()
        self._uuid_cache: tuple[float, bool] | None = None

    def _verify_workdisk_uuid(self, target: Path) -> bool:
        """Enforce APFS VolumeUUID whenever reading under `/Volumes/WorkDisk`."""
        try:
            resolved = target.resolve()
        except OSError:
            resolved = target
        mount = self.workdisk_mount
        if not (str(resolved).startswith(mount) or str(target).startswith(mount)):
            return True
        now = time.monotonic()
        with self._lock:
            if self._uuid_cache and (now - self._uuid_cache[0]) < _UUID_CACHE_TTL_SEC:
                return self._uuid_cache[1]
        if not Path(mount).exists():
            with self._lock:
                self._uuid_cache = (now, False)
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
            ok = vol_uuid == self.expected_workdisk_uuid
            if not ok:
                log.warning("rsi_account_workdisk_uuid_mismatch")
        except (
            OSError,
            subprocess.SubprocessError,
            plistlib.InvalidFileException,
            ValueError,
        ) as exc:
            log.warning("rsi_account_workdisk_probe_failed", error_type=type(exc).__name__)
            ok = False
        with self._lock:
            self._uuid_cache = (now, ok)
        return ok

    def _open_lake_ro(self) -> sqlite3.Connection | None:
        try:
            if self.lake_db_path is not None:
                db_path = self.lake_db_path
                if not self._verify_workdisk_uuid(db_path):
                    return None
                if not db_path.is_file():
                    return None
                uri = f"file:{quote(str(db_path.resolve()))}?mode=ro"
                conn = sqlite3.connect(uri, uri=True, timeout=5.0)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA query_only = ON")
                return conn
            _, db_path = pit_facade.resolve_lake_db_path()
            if not self._verify_workdisk_uuid(db_path):
                return None
            if not db_path.is_file():
                return None
            conn = pit_facade.open_readonly(db_path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            return conn
        except (pit_facade.LakeDenied, sqlite3.Error, OSError) as exc:
            log.warning("rsi_account_pit_lake_unavailable", error_type=type(exc).__name__)
            return None

    # ------------------------------------------------------------------
    # PIT lake market verification (strictly read-only)
    # ------------------------------------------------------------------

    def _symbol_known(self, conn: sqlite3.Connection, symbol: str) -> bool:
        for table in ("bars_daily_raw", "fund_records_pit", "dim_assets"):
            if not _table_exists(conn, table):
                continue
            row = conn.execute(
                f"SELECT 1 FROM {table} WHERE symbol = ? LIMIT 1", (symbol,)
            ).fetchone()
            if row is not None:
                return True
        return False

    def _first_bar_date(self, conn: sqlite3.Connection, symbol: str) -> str | None:
        if not _table_exists(conn, "bars_daily_raw"):
            return None
        row = conn.execute(
            "SELECT MIN(trade_date) AS first_date FROM bars_daily_raw WHERE symbol = ?",
            (symbol,),
        ).fetchone()
        if row is None or not row["first_date"]:
            return None
        return _normalize_date_str(str(row["first_date"]))

    def _fetch_bar(
        self, conn: sqlite3.Connection, symbol: str, trade_date: str, as_of_date: date
    ) -> dict[str, Any] | None:
        if not _table_exists(conn, "bars_daily_raw"):
            return None
        cols = {r[1] for r in conn.execute("PRAGMA table_info(bars_daily_raw)").fetchall()}
        pct_expr = "pct_chg" if "pct_chg" in cols else "NULL AS pct_chg"
        row = conn.execute(
            f"""
            SELECT symbol, trade_date, open, high, low, close, volume, {pct_expr}, available_at, source
            FROM bars_daily_raw
            WHERE symbol = ?
              AND trade_date = ?
              AND (available_at IS NULL OR substr(available_at, 1, 10) <= ?)
            ORDER BY available_at DESC
            LIMIT 1
            """,
            (symbol, trade_date, as_of_date.isoformat()),
        ).fetchone()
        if row is None:
            return None
        avail_raw = row["available_at"]
        if avail_raw:
            avail_date_str = str(avail_raw)[:10]
            parsed = _normalize_date_str(avail_date_str)
            if parsed is None or date.fromisoformat(parsed) > as_of_date:
                return None
        return dict(row)

    def _fetch_nav(
        self, conn: sqlite3.Connection, symbol: str, business_date: str, as_of_date: date
    ) -> dict[str, Any] | None:
        if not _table_exists(conn, "fund_records_pit"):
            return None
        row = conn.execute(
            """
            SELECT symbol, business_date, available_at, record_type, unit_nav, acc_nav, source
            FROM fund_records_pit
            WHERE symbol = ?
              AND business_date = ?
              AND unit_nav IS NOT NULL
              AND (available_at IS NULL OR substr(available_at, 1, 10) <= ?)
            ORDER BY available_at DESC
            LIMIT 1
            """,
            (symbol, business_date, as_of_date.isoformat()),
        ).fetchone()
        if row is None:
            return None
        avail_raw = row["available_at"]
        if avail_raw:
            avail_date_str = str(avail_raw)[:10]
            parsed = _normalize_date_str(avail_date_str)
            if parsed is None or date.fromisoformat(parsed) > as_of_date:
                return None
        return dict(row)

    def _check_trading_day(self, conn: sqlite3.Connection, trade_date: str) -> bool | None:
        if not _table_exists(conn, "trading_calendar"):
            return None
        row = conn.execute(
            """
            SELECT is_trading_day FROM trading_calendar
            WHERE trade_date = ?
            LIMIT 1
            """,
            (trade_date,),
        ).fetchone()
        if row is None or row["is_trading_day"] is None:
            return None
        return bool(row["is_trading_day"])

    def _verify_market_event(
        self,
        conn: sqlite3.Connection,
        symbol: str,
        event: dict[str, Any],
        as_of_date: date,
        *,
        default_date: str | None = None,
    ) -> str | None:
        kind = event.get("kind")
        ev_date = _normalize_date_str(event.get("date") or default_date)
        if not ev_date:
            return None
        if date.fromisoformat(ev_date) > as_of_date:
            return None

        if kind == "signal":
            d = date.fromisoformat(ev_date)
            if d.day != monthrange(d.year, d.month)[1]:
                return None
            return _ref_id("pit-signal", symbol, ev_date)

        if kind in ("fill", "order"):
            if event.get("adjusted", False) is not False or "index_price" in event:
                return None
            # For restricted/unexecuted fills in backtest, check calendar/listing/limit consistency.
            if kind == "fill" and (
                event.get("trading_day") is False
                or event.get("suspended") is True
                or event.get("eligible") is False
                or event.get("limit_locked") is True
            ):
                cal = self._check_trading_day(conn, ev_date)
                if event.get("trading_day") is False and cal is True:
                    return None
                if event.get("eligible") is False:
                    first_date = self._first_bar_date(conn, symbol)
                    if first_date is not None and ev_date >= first_date:
                        bar = self._fetch_bar(conn, symbol, ev_date, as_of_date)
                        if bar is not None:
                            return None
                    return _ref_id("pit-restricted", symbol, ev_date, "unlisted")
                if event.get("limit_locked") is True:
                    bar = self._fetch_bar(conn, symbol, ev_date, as_of_date)
                    if bar is None:
                        return None
                    pct = _dec(bar.get("pct_chg"))
                    low, high = _dec(bar.get("low")), _dec(bar.get("high"))
                    price = _dec(event.get("price"))
                    if (
                        price is not None
                        and low is not None
                        and high is not None
                        and not (low - _PRICE_TOL <= price <= high + _PRICE_TOL)
                    ):
                        return None
                    if pct is not None:
                        if abs(pct) < Decimal("9.9"):
                            return None
                    elif low is None or high is None or not _close_enough(low, high):
                        return None
                    return _ref_id("pit-restricted", symbol, ev_date, "limit_locked")
                return _ref_id("pit-restricted", symbol, ev_date, str(kind))
            bar = self._fetch_bar(conn, symbol, ev_date, as_of_date)
            if bar is None:
                return None
            vol = _dec(bar.get("volume"))
            if vol is not None and vol <= 0:
                return None
            price = _dec(event.get("price"))
            if price is None or price <= 0:
                return None
            low, high, close = _dec(bar.get("low")), _dec(bar.get("high")), _dec(bar.get("close"))
            if low is not None and high is not None:
                if not (low - _PRICE_TOL <= price <= high + _PRICE_TOL):
                    return None
            elif close is not None:
                if not _close_enough(price, close):
                    return None
            else:
                return None
            return _ref_id(
                "pit-bar",
                symbol,
                ev_date,
                str(bar.get("close")),
                str(bar.get("source") or "pit_lake"),
            )

        if kind == "mark":
            if event.get("adjusted", False) is not False or "index_price" in event:
                return None
            price = _dec(event.get("price"))
            if price is None or price <= 0:
                return None
            bar = self._fetch_bar(conn, symbol, ev_date, as_of_date)
            if bar is not None and _close_enough(price, bar.get("close")):
                return _ref_id(
                    "pit-mark",
                    symbol,
                    ev_date,
                    str(bar.get("close")),
                    str(bar.get("source") or "bars_daily_raw"),
                )
            nav = self._fetch_nav(conn, symbol, ev_date, as_of_date)
            if nav is not None and _close_enough(price, nav.get("unit_nav")):
                return _ref_id(
                    "pit-nav",
                    symbol,
                    ev_date,
                    str(nav.get("unit_nav")),
                    str(nav.get("source") or "fund_records_pit"),
                )
            return None

        # dividend, fee, fx, settle, cancel, pause are attested by statement receipts
        return ""

    # ------------------------------------------------------------------
    # Authoritative statement receipt loading & matching (JSON / CSV)
    # ------------------------------------------------------------------

    def _load_receipts(self, owner: str, account_id: str) -> dict[str, Any] | None:
        clean_owner = _safe_segment(owner)
        clean_account = _safe_segment(account_id)
        if not clean_owner or clean_owner == "local_primary" or not clean_account:
            return None
        base_dir = self.receipt_root / clean_owner
        json_path = base_dir / f"{clean_account}.json"
        csv_path = base_dir / f"{clean_account}.csv"

        if json_path.is_file():
            try:
                raw_bytes = json_path.read_bytes()
                doc = json.loads(raw_bytes.decode("utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                log.warning("rsi_account_receipt_json_invalid")
                return None
            if (
                not isinstance(doc, dict)
                or doc.get("schema") != "rsi-account-receipts-v1"
                or doc.get("owner") != clean_owner
                or doc.get("account_id") != clean_account
            ):
                log.warning("rsi_account_receipt_identity_mismatch")
                return None
            doc["_file_sha256"] = hashlib.sha256(raw_bytes).hexdigest()
            return doc

        if csv_path.is_file():
            try:
                raw_bytes = csv_path.read_bytes()
                text = raw_bytes.decode("utf-8-sig")
                rows = list(csv.DictReader(text.splitlines()))
            except (OSError, ValueError, UnicodeDecodeError, csv.Error):
                log.warning("rsi_account_receipt_csv_invalid")
                return None
            events_list: list[dict[str, Any]] = []
            statements_list: list[dict[str, Any]] = []
            for row in rows:
                kind = str(row.get("kind") or "").strip()
                if not kind:
                    continue
                if kind == "statement":
                    try:
                        positions = json.loads(row.get("positions_json") or "{}")
                        pending = json.loads(row.get("pending_json") or "[]")
                    except ValueError:
                        return None
                    statements_list.append(
                        {
                            "receipt_id": str(row.get("receipt_id") or "").strip(),
                            "as_of_date": str(row.get("date") or "").strip(),
                            "cash": float(row["cash"]),
                            "positions": positions,
                            "fees": float(row.get("fee") or row.get("fees") or 0),
                            "settlement": float(row.get("settlement") or 0),
                            "pending": pending,
                        }
                    )
                else:
                    entry: dict[str, Any] = {
                        "receipt_id": str(row.get("receipt_id") or "").strip(),
                        "date": str(row.get("date") or "").strip(),
                        "kind": kind,
                        "symbol": str(row.get("symbol") or "").strip(),
                    }
                    if row.get("event_id"):
                        entry["event_id"] = str(row["event_id"]).strip()
                    if row.get("order_id"):
                        entry["order_id"] = str(row["order_id"]).strip()
                    for num_col in ("price", "fee", "tax", "slippage", "per_share", "fx"):
                        if row.get(num_col) not in (None, ""):
                            entry[num_col] = float(row[num_col])
                    if row.get("quantity") not in (None, ""):
                        entry["quantity"] = int(row["quantity"])
                    events_list.append(entry)
            return {
                "schema": "rsi-account-receipts-v1",
                "owner": clean_owner,
                "account_id": clean_account,
                "backtests": [],
                "events": events_list,
                "statements": statements_list,
                "_file_sha256": hashlib.sha256(raw_bytes).hexdigest(),
            }
        return None

    def _event_matches_receipt(
        self,
        event: dict[str, Any],
        receipt_entry: dict[str, Any],
        *,
        symbol: str,
        event_id: str | None = None,
        default_date: str | None = None,
    ) -> bool:
        if not isinstance(receipt_entry, dict):
            return False
        rid = receipt_entry.get("receipt_id")
        if not isinstance(rid, str) or not rid.strip():
            return False
        if receipt_entry.get("kind") != event.get("kind"):
            return False
        ev_date = event.get("date") or default_date
        if receipt_entry.get("date") != ev_date:
            return False
        if receipt_entry.get("symbol") and receipt_entry["symbol"] != event.get("symbol", symbol):
            return False
        if (
            event_id is not None
            and receipt_entry.get("event_id") is not None
            and receipt_entry["event_id"] != event_id
        ):
            return False
        if "order_id" in event and receipt_entry.get("order_id") != event.get("order_id"):
            return False
        if "quantity" in event and receipt_entry.get("quantity") != event.get("quantity"):
            return False
        for key in ("price", "fee", "tax", "slippage", "per_share", "fx"):
            if key in event:
                if not _close_enough(
                    event[key],
                    receipt_entry.get(key, 0 if key in ("fee", "tax", "slippage") else None),
                    Decimal("1e-8"),
                ):
                    return False
            elif (
                key in ("fee", "tax", "slippage")
                and key in receipt_entry
                and receipt_entry[key] not in (None, 0)
                and not _close_enough(0, receipt_entry[key], Decimal("1e-8"))
            ):
                # Do not ignore unrecorded costs declared on the authoritative receipt.
                return False
        return True

    def _load_pit_replay_receipts(self, owner: str, account_id: str) -> dict[str, Any] | None:
        """Load M5-only `pit_lake_replay` receipts from `<account_id>.pit_replay.json`."""
        clean_owner = _safe_segment(owner)
        clean_account = _safe_segment(account_id)
        if not clean_owner or clean_owner == "local_primary" or not clean_account:
            return None
        path = self.receipt_root / clean_owner / f"{clean_account}.pit_replay.json"
        if not path.is_file():
            return None
        try:
            raw_bytes = path.read_bytes()
            doc = json.loads(raw_bytes.decode("utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            log.warning("rsi_account_pit_replay_receipt_invalid")
            return None
        if (
            not isinstance(doc, dict)
            or doc.get("schema") != "rsi-account-receipts-v1"
            or doc.get("source") != SOURCE_PIT_LAKE_REPLAY
            or doc.get("owner") != clean_owner
            or doc.get("account_id") != clean_account
        ):
            log.warning("rsi_account_pit_replay_identity_mismatch")
            return None
        doc["_file_sha256"] = hashlib.sha256(raw_bytes).hexdigest()
        return doc

    @staticmethod
    def _effective_source(doc: dict[str, Any], entry: dict[str, Any] | None = None) -> str:
        raw = (
            entry.get("source")
            if isinstance(entry, dict) and entry.get("source") not in (None, "")
            else doc.get("source")
        )
        if raw in (None, ""):
            return SOURCE_BROKER_STATEMENT
        return str(raw).strip()

    def _match_statement(self, statement: dict[str, Any], receipts: dict[str, Any]) -> str | None:
        if not isinstance(statement, dict):
            return None
        if self._effective_source(receipts) != SOURCE_BROKER_STATEMENT:
            return None
        file_sha = receipts.get("_file_sha256", "")
        for entry in receipts.get("statements") or []:
            if not isinstance(entry, dict):
                continue
            if self._effective_source(receipts, entry) != SOURCE_BROKER_STATEMENT:
                continue
            rid = entry.get("receipt_id")
            if not isinstance(rid, str) or not rid.strip():
                continue
            if (
                _close_enough(statement.get("cash"), entry.get("cash"), Decimal("1e-8"))
                and _close_enough(statement.get("fees"), entry.get("fees"), Decimal("1e-8"))
                and _close_enough(
                    statement.get("settlement"), entry.get("settlement"), Decimal("1e-8")
                )
                and statement.get("positions") == entry.get("positions")
                and statement.get("pending") == entry.get("pending")
            ):
                return _ref_id("stmt-rec", rid.strip(), file_sha[:16])
        return None

    # ------------------------------------------------------------------
    # Action handlers matching `ledger.references(action, payload, context)`
    # ------------------------------------------------------------------

    def _verify_backtest(
        self, payload: dict[str, Any], context: dict[str, Any]
    ) -> list[str] | None:
        owner = context.get("owner")
        if not owner or owner == "local_primary" or context.get("actor", owner) != owner:
            return None
        vehicle = payload.get("vehicle")
        account = payload.get("account")
        events = payload.get("events")
        if (
            not isinstance(vehicle, dict)
            or not isinstance(account, dict)
            or not isinstance(events, list)
            or not events
        ):
            return None
        symbol = vehicle.get("symbol")
        account_id = account.get("id")
        if not isinstance(symbol, str) or not symbol.strip() or not isinstance(account_id, str):
            return None

        receipts = self._load_receipts(owner, account_id)
        pit_replay_receipts = self._load_pit_replay_receipts(owner, account_id)
        if receipts is None and pit_replay_receipts is None:
            return None

        conn = self._open_lake_ro()
        if conn is None:
            return None
        try:
            if not self._symbol_known(conn, symbol):
                return None
            as_of_date = _context_today(context)
            refs: list[str] = []

            # 1. Verify market prices/dates of every event against read-only PIT lake.
            for event in events:
                if not isinstance(event, dict):
                    return None
                if event.get("symbol", symbol) != symbol:
                    return None
                mref = self._verify_market_event(conn, symbol, event, as_of_date)
                if mref is None:
                    return None
                if mref:
                    refs.append(mref)

            # 2. Verify account ledger events against broker statements OR M5-only pit_lake_replay receipts.
            events_digest = digest(events)
            bt_matched = False

            candidate_docs = [doc for doc in (receipts, pit_replay_receipts) if doc is not None]
            for doc in candidate_docs:
                file_sha = doc.get("_file_sha256", "")
                for entry in doc.get("backtests") or []:
                    if not isinstance(entry, dict):
                        continue
                    src = self._effective_source(doc, entry)
                    if src not in (SOURCE_BROKER_STATEMENT, SOURCE_PIT_LAKE_REPLAY):
                        continue
                    rid = entry.get("receipt_id")
                    if not isinstance(rid, str) or not rid.strip():
                        continue
                    if (
                        entry.get("account_id", account_id) != account_id
                        or entry.get("symbol") != symbol
                        or not _close_enough(
                            entry.get("opening_cash"), account.get("cash"), Decimal("1e-8")
                        )
                    ):
                        continue
                    if src == SOURCE_PIT_LAKE_REPLAY:
                        # Tamper-evident PIT replay receipts strictly require exact events_sha256 match.
                        if entry.get("events_sha256") != events_digest:
                            continue
                        refs.append(_ref_id("pit-replay-bt", rid.strip(), file_sha[:16]))
                        bt_matched = True
                        break
                    if entry.get("events_sha256") == events_digest or (
                        isinstance(entry.get("events"), list)
                        and canonical(entry["events"]) == canonical(events)
                    ):
                        refs.append(_ref_id("stmt-bt", rid.strip(), file_sha[:16]))
                        bt_matched = True
                        break
                if bt_matched:
                    break

            if not bt_matched:
                if receipts is None or self._effective_source(receipts) != SOURCE_BROKER_STATEMENT:
                    return None
                file_sha = receipts.get("_file_sha256", "")
                receipt_events = receipts.get("events") or []
                monetary_events = [
                    ev for ev in events if ev.get("kind") in ("fill", "dividend", "fee", "fx")
                ]
                if not monetary_events:
                    # Must still have an explicit authoritative statement or event match.
                    return None
                for ev in monetary_events:
                    matched = next(
                        (
                            entry
                            for entry in receipt_events
                            if self._effective_source(receipts, entry) == SOURCE_BROKER_STATEMENT
                            and self._event_matches_receipt(ev, entry, symbol=symbol)
                        ),
                        None,
                    )
                    if matched is None:
                        return None
                    refs.append(_ref_id("stmt-ev", matched["receipt_id"].strip(), file_sha[:16]))

            deduped = list(dict.fromkeys(refs))
            return deduped or None
        finally:
            conn.close()

    def _find_start(
        self, payload: dict[str, Any], context: dict[str, Any]
    ) -> dict[str, Any] | None:
        start_id = payload.get("start_id")
        if not isinstance(start_id, str) or not start_id:
            return None
        for row in reversed(context.get("records") or []):
            if row.get("id") == start_id and row.get("action") == "start":
                return row.get("result")
        return None

    def _verify_simulation_event(
        self, payload: dict[str, Any], context: dict[str, Any]
    ) -> list[str] | None:
        owner = context.get("owner")
        if not owner or owner == "local_primary" or context.get("actor", owner) != owner:
            return None
        start = self._find_start(payload, context)
        if not isinstance(start, dict):
            return None
        account_id = start.get("account")
        vehicle = start.get("vehicle") or {}
        symbol = vehicle.get("symbol")
        event = payload.get("event")
        event_id = payload.get("event_id")
        if (
            not isinstance(account_id, str)
            or not isinstance(symbol, str)
            or not isinstance(event, dict)
            or not isinstance(event_id, str)
        ):
            return None
        if event.get("symbol", symbol) != symbol:
            return None

        receipts = self._load_receipts(owner, account_id)
        if receipts is None or self._effective_source(receipts) != SOURCE_BROKER_STATEMENT:
            return None

        as_of_date = _context_today(context)
        default_date = as_of_date.isoformat()
        refs: list[str] = []

        # Verify authoritative broker statement receipt for this event (never pit_lake_replay).
        matched = next(
            (
                entry
                for entry in (receipts.get("events") or [])
                if self._effective_source(receipts, entry) == SOURCE_BROKER_STATEMENT
                and self._event_matches_receipt(
                    event,
                    entry,
                    symbol=symbol,
                    event_id=event_id,
                    default_date=default_date,
                )
            ),
            None,
        )
        if matched is None:
            return None
        file_sha = receipts.get("_file_sha256", "")
        refs.append(_ref_id("stmt-ev", matched["receipt_id"].strip(), file_sha[:16]))

        # Verify market price/date against PIT lake whenever price-bearing.
        if event.get("kind") in ("order", "fill", "mark"):
            conn = self._open_lake_ro()
            if conn is None:
                return None
            try:
                if not self._symbol_known(conn, symbol):
                    return None
                mref = self._verify_market_event(
                    conn, symbol, event, as_of_date, default_date=default_date
                )
                if not mref:
                    return None
                refs.append(mref)
            finally:
                conn.close()

        return list(dict.fromkeys(refs))

    def _verify_reconcile(
        self, payload: dict[str, Any], context: dict[str, Any]
    ) -> list[str] | None:
        owner = context.get("owner")
        if not owner or owner == "local_primary" or context.get("actor", owner) != owner:
            return None
        start = self._find_start(payload, context)
        if not isinstance(start, dict):
            return None
        account_id = start.get("account")
        statement = payload.get("statement")
        if not isinstance(account_id, str) or not isinstance(statement, dict):
            return None
        receipts = self._load_receipts(owner, account_id)
        if receipts is None or self._effective_source(receipts) != SOURCE_BROKER_STATEMENT:
            return None
        ref = self._match_statement(statement, receipts)
        if not ref:
            return None
        # Confirm read-only PIT lake is present when verifying held positions.
        positions = statement.get("positions") or {}
        if isinstance(positions, dict) and positions:
            conn = self._open_lake_ro()
            if conn is None:
                return None
            try:
                for sym in positions:
                    if not self._symbol_known(conn, str(sym)):
                        return None
            finally:
                conn.close()
        return [ref]

    def __call__(
        self, action: str, payload: dict[str, Any], context: dict[str, Any]
    ) -> dict[str, Any] | None:
        try:
            if not isinstance(payload, dict) or not isinstance(context, dict):
                return None
            if action == "backtest":
                refs = self._verify_backtest(payload, context)
            elif action == "event":
                refs = self._verify_simulation_event(payload, context)
            elif action == "reconcile":
                refs = self._verify_reconcile(payload, context)
            else:
                return None
            if not refs:
                return None
            return {**payload, "evidence_refs": refs}
        except Exception:  # noqa: BLE001 - fail closed without leaking account/DB payloads.
            log.warning("rsi_account_verifier_failed", action=action)
            return None


def build_default_account_verifier(
    store,
    *,
    lake_db_path: Path | str | None = None,
    receipt_root: Path | str | None = None,
) -> WorkDiskAccountVerifier:
    """Build default read-only WorkDisk PIT lake + statement account verifier for `service.py`."""
    store_root = getattr(store, "root", None)
    if store_root is None:
        raise ValueError("store_root_required")
    return WorkDiskAccountVerifier(
        store_root,
        lake_db_path=lake_db_path,
        receipt_root=receipt_root,
    )
