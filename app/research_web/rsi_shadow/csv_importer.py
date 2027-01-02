"""Persistent Shadow Account Broker CSV Importer.

Strict architectural invariants:
- Pure Python stdlib + sqlite3 (WAL mode, tenant-scoped by `owner` on every table/query).
- `live_execution_enabled = 0` enforced at both Python constant and SQLite CHECK constraint.
- Auto-decodes UTF-8-SIG / UTF-8 / GBK / GB18030 cleanly.
- Auto-maps Chinese and English broker fill headers.
- Rejects malformed or negative qty/price/fee/tax rows cleanly with exact 1-based line numbers.
- Deduplicates identical fills via deterministic SHA-256 `fill_hash`.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import math
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_shadow_accounts.sqlite3"
LIVE_EXECUTION_ENABLED = False

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "trade_date": (
        "成交日期",
        "发生日期",
        "交易日期",
        "日期",
        "委托日期",
        "trade_date",
        "date",
        "tradedate",
        "fill_date",
    ),
    "symbol": (
        "证券代码",
        "股票代码",
        "标的代码",
        "代码",
        "symbol",
        "ticker",
        "code",
        "security_id",
    ),
    "name": (
        "证券名称",
        "股票名称",
        "标的名称",
        "名称",
        "name",
        "security_name",
    ),
    "side": (
        "买卖方向",
        "买卖标志",
        "业务名称",
        "操作",
        "方向",
        "side",
        "action",
        "direction",
    ),
    "qty": (
        "成交数量",
        "发生数量",
        "成交股数",
        "数量",
        "qty",
        "quantity",
        "volume",
        "shares",
    ),
    "price": (
        "成交均价",
        "成交价格",
        "成交价",
        "价格",
        "price",
        "avg_price",
        "fill_price",
    ),
    "fee": (
        "手续费",
        "佣金",
        "净佣金",
        "交易费用",
        "fee",
        "commission",
    ),
    "tax": (
        "印花税",
        "税费",
        "过户费及印花税",
        "tax",
        "stamp_duty",
    ),
}

_REQUIRED_CANONICAL_FIELDS = ("trade_date", "symbol", "side", "qty", "price")

_BUY_VALUES = frozenset(
    {
        "买入",
        "买",
        "证券买入",
        "担保品买入",
        "融资买入",
        "etf申购",
        "b",
        "buy",
    }
)
_SELL_VALUES = frozenset(
    {
        "卖出",
        "卖",
        "证券卖出",
        "担保品卖出",
        "融券卖出",
        "etf赎回",
        "s",
        "sell",
    }
)

_EXCEL_WRAPPER_RE = re.compile(r'^=\s*"(.*)"\s*$')
_CURRENCY_RE = re.compile(r"[¥￥$,\s]")


class ShadowAccountError(Exception):
    """Domain error for shadow account operations with HTTP status and machine code."""

    def __init__(self, message: str, code: str = "shadow_account_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _normalize_owner(owner: str) -> str:
    cleaned = str(owner or "").strip()
    if not cleaned:
        raise ShadowAccountError("owner 不能为空", "owner_required", 403)
    return cleaned


def resolve_shadow_db_path(store: Any) -> Path:
    """Resolve `Path(store.root) / 'rsi_shadow_accounts.sqlite3'` from a Store or Path."""
    if isinstance(store, (str, Path)):
        root = Path(store)
    elif hasattr(store, "root"):
        root = Path(store.root)
    else:
        raise ShadowAccountError("无效的 store 参数", "invalid_store", 500)
    root.mkdir(parents=True, exist_ok=True)
    return root / DB_FILENAME


def _init_shadow_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS shadow_accounts (
            account_id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            account_name TEXT NOT NULL,
            live_execution_enabled INTEGER NOT NULL DEFAULT 0 CHECK (live_execution_enabled = 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(owner, account_name)
        );

        CREATE TABLE IF NOT EXISTS shadow_fills (
            fill_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            fill_hash TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            symbol TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            side TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
            qty REAL NOT NULL CHECK (qty > 0),
            price REAL NOT NULL CHECK (price > 0),
            fee REAL NOT NULL DEFAULT 0.0 CHECK (fee >= 0),
            tax REAL NOT NULL DEFAULT 0.0 CHECK (tax >= 0),
            raw_line INTEGER NOT NULL DEFAULT 0,
            imported_at TEXT NOT NULL,
            UNIQUE(owner, account_id, fill_hash),
            FOREIGN KEY (account_id) REFERENCES shadow_accounts(account_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS shadow_import_batches (
            batch_id TEXT PRIMARY KEY,
            account_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            encoding_detected TEXT NOT NULL,
            total_rows INTEGER NOT NULL,
            inserted_count INTEGER NOT NULL,
            duplicate_skipped_count INTEGER NOT NULL,
            rejected_count INTEGER NOT NULL,
            imported_at TEXT NOT NULL,
            FOREIGN KEY (account_id) REFERENCES shadow_accounts(account_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_shadow_accounts_owner
            ON shadow_accounts (owner, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_shadow_fills_owner_account_date
            ON shadow_fills (owner, account_id, trade_date ASC, raw_line ASC);
        CREATE INDEX IF NOT EXISTS idx_shadow_batches_owner_account
            ON shadow_import_batches (owner, account_id, imported_at DESC);
        """)


@contextmanager
def connect_shadow_db(store: Any) -> Iterator[sqlite3.Connection]:
    """Open a WAL-mode SQLite connection to the shadow account database."""
    db_path = resolve_shadow_db_path(store)
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=5000;")
        _init_shadow_schema(conn)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _decode_csv_content(csv_content: str | bytes) -> tuple[str, str]:
    if isinstance(csv_content, str):
        if csv_content.startswith("\ufeff"):
            return csv_content.lstrip("\ufeff"), "utf-8-sig"
        return csv_content, "utf-8"

    if not isinstance(csv_content, (bytes, bytearray)):
        raise ShadowAccountError("csv_content 必须是字符串或字节串", "invalid_csv_type", 422)

    raw = bytes(csv_content)
    if raw.startswith(b"\xef\xbb\xbf"):
        try:
            return raw.decode("utf-8-sig"), "utf-8-sig"
        except UnicodeDecodeError as exc:
            raise ShadowAccountError("UTF-8-BOM 解码失败", "csv_decode_error", 422) from exc

    for enc in ("utf-8", "gbk", "gb18030"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue

    log.warning("shadow_csv_decode_failed", extra={"byte_length": len(raw)})
    raise ShadowAccountError(
        "无法识别交割单 CSV 编码（支持 UTF-8 / UTF-8-SIG / GBK / GB18030）",
        "csv_decode_error",
        422,
    )


def _clean_cell(value: str | None) -> str:
    if value is None:
        return ""
    text = value.strip()
    match = _EXCEL_WRAPPER_RE.match(text)
    if match:
        text = match.group(1).strip()
    if len(text) >= 2 and text[0] == "'" and text[-1] != "'":
        text = text[1:].strip()
    return text


def _detect_delimiter(text: str) -> str:
    first_non_empty = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped:
            first_non_empty = stripped
            break
    if not first_non_empty:
        return ","
    comma_count = first_non_empty.count(",")
    tab_count = first_non_empty.count("\t")
    semi_count = first_non_empty.count(";")
    if tab_count > comma_count:
        return "\t"
    if semi_count > comma_count and comma_count == 0:
        return ";"
    return ","


def _map_headers(raw_headers: list[str]) -> tuple[dict[str, int], dict[str, str]]:
    alias_lookup: dict[str, str] = {}
    for canonical, aliases in _HEADER_ALIASES.items():
        for alias in aliases:
            alias_lookup[alias.strip().lower()] = canonical

    col_index: dict[str, int] = {}
    col_names: dict[str, str] = {}
    for idx, raw_header in enumerate(raw_headers):
        cleaned = _clean_cell(raw_header).lstrip("\ufeff").strip()
        key = cleaned.lower()
        canonical = alias_lookup.get(key)
        if canonical and canonical not in col_index:
            col_index[canonical] = idx
            col_names[canonical] = cleaned

    missing = [f for f in _REQUIRED_CANONICAL_FIELDS if f not in col_index]
    if missing:
        raise ShadowAccountError(
            f"CSV 缺少必需列: {', '.join(missing)}",
            "missing_required_headers",
            422,
        )
    return col_index, col_names


def _parse_trade_date(raw: str) -> str | None:
    cleaned = _clean_cell(raw)
    if not cleaned:
        return None
    token = cleaned.split()[0].split("T")[0]
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y%m%d", "%Y.%m.%d"):
        try:
            dt = datetime.strptime(token, fmt).date()
            return dt.isoformat()
        except ValueError:
            continue
    return None


def _parse_side(raw: str) -> str | None:
    cleaned = _clean_cell(raw).lower()
    if cleaned in _BUY_VALUES:
        return "buy"
    if cleaned in _SELL_VALUES:
        return "sell"
    return None


def _parse_number(raw: str, *, allow_empty: bool = False) -> float | None:
    cleaned = _clean_cell(raw)
    if not cleaned:
        return 0.0 if allow_empty else None
    normalized = _CURRENCY_RE.sub("", cleaned)
    if not normalized:
        return 0.0 if allow_empty else None
    try:
        value = float(normalized)
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return value


def compute_fill_hash(
    *,
    trade_date: str,
    symbol: str,
    side: str,
    qty: float,
    price: float,
    fee: float,
    tax: float,
) -> str:
    """Compute a deterministic SHA-256 hash for fill deduplication."""
    canonical = f"{trade_date}|{symbol}|{side}|{qty:.6f}|{price:.6f}|{fee:.6f}|{tax:.6f}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def import_broker_csv(
    store: Any,
    *,
    owner: str,
    account_name: str,
    csv_content: str | bytes,
    account_id: str | None = None,
) -> dict[str, Any]:
    """Import broker trade fills from CSV with auto-decoding, header mapping, validation & dedup."""
    norm_owner = _normalize_owner(owner)
    norm_name = str(account_name or "").strip()
    if not norm_name:
        raise ShadowAccountError("account_name 不能为空", "account_name_required", 422)

    text, encoding_detected = _decode_csv_content(csv_content)
    if not text.strip():
        raise ShadowAccountError("CSV 内容不能为空", "empty_csv", 422)

    delimiter = _detect_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)

    header_row: list[str] | None = None
    header_line_no = 0
    for line_no, row in enumerate(reader, start=1):
        if any(cell.strip() for cell in row):
            header_row = row
            header_line_no = line_no
            break

    if header_row is None:
        raise ShadowAccountError("CSV 缺少表头行", "empty_csv", 422)

    col_index, col_names = _map_headers(header_row)

    parsed_rows: list[dict[str, Any]] = []
    rejected_rows: list[dict[str, Any]] = []
    total_rows = 0

    for line_no, row in enumerate(reader, start=header_line_no + 1):
        if not any(cell.strip() for cell in row):
            continue
        total_rows += 1

        def _get(field: str, current_row: list[str] = row) -> str:
            idx = col_index.get(field)
            if idx is None or idx >= len(current_row):
                return ""
            return current_row[idx]

        raw_trade_date = _get("trade_date")
        raw_symbol = _get("symbol")
        raw_name = _get("name")
        raw_side = _get("side")
        raw_qty = _get("qty")
        raw_price = _get("price")
        raw_fee = _get("fee")
        raw_tax = _get("tax")

        trade_date = _parse_trade_date(raw_trade_date)
        if trade_date is None:
            rejected_rows.append(
                {
                    "line": line_no,
                    "reason": "invalid_trade_date",
                    "detail": f"无法解析成交日期: {raw_trade_date!r}",
                }
            )
            continue

        symbol = _clean_cell(raw_symbol).upper()
        if not symbol:
            rejected_rows.append(
                {
                    "line": line_no,
                    "reason": "missing_symbol",
                    "detail": "证券代码为空",
                }
            )
            continue

        side = _parse_side(raw_side)
        if side is None:
            rejected_rows.append(
                {
                    "line": line_no,
                    "reason": "invalid_side",
                    "detail": f"无法识别买卖方向: {raw_side!r}",
                }
            )
            continue

        qty = _parse_number(raw_qty, allow_empty=False)
        if qty is None or qty <= 0.0:
            rejected_rows.append(
                {
                    "line": line_no,
                    "reason": "invalid_qty",
                    "detail": f"成交数量必须为正数: {raw_qty!r}",
                }
            )
            continue

        price = _parse_number(raw_price, allow_empty=False)
        if price is None or price <= 0.0:
            rejected_rows.append(
                {
                    "line": line_no,
                    "reason": "invalid_price",
                    "detail": f"成交价格必须为正数: {raw_price!r}",
                }
            )
            continue

        fee = _parse_number(raw_fee, allow_empty=True)
        if fee is None or fee < 0.0:
            rejected_rows.append(
                {
                    "line": line_no,
                    "reason": "invalid_fee",
                    "detail": f"手续费不能为负或非法值: {raw_fee!r}",
                }
            )
            continue

        tax = _parse_number(raw_tax, allow_empty=True)
        if tax is None or tax < 0.0:
            rejected_rows.append(
                {
                    "line": line_no,
                    "reason": "invalid_tax",
                    "detail": f"印花税不能为负或非法值: {raw_tax!r}",
                }
            )
            continue

        name = _clean_cell(raw_name)
        fill_hash = compute_fill_hash(
            trade_date=trade_date,
            symbol=symbol,
            side=side,
            qty=qty,
            price=price,
            fee=fee,
            tax=tax,
        )
        parsed_rows.append(
            {
                "trade_date": trade_date,
                "symbol": symbol,
                "name": name,
                "side": side,
                "qty": qty,
                "price": price,
                "fee": fee,
                "tax": tax,
                "raw_line": line_no,
                "fill_hash": fill_hash,
            }
        )

    now = _utc_now_iso()
    batch_id = f"batch_{uuid.uuid4().hex[:12]}"
    inserted_count = 0
    duplicate_skipped_count = 0

    with connect_shadow_db(store) as conn:
        resolved_account_id: str
        if account_id:
            requested_id = str(account_id).strip()
            existing = conn.execute(
                "SELECT account_id, owner, account_name FROM shadow_accounts WHERE account_id = ?",
                (requested_id,),
            ).fetchone()
            if existing is not None:
                if existing["owner"] != norm_owner:
                    raise ShadowAccountError(
                        "影子账户不存在或无权访问",
                        "shadow_account_not_found",
                        404,
                    )
                resolved_account_id = str(existing["account_id"])
                norm_name = str(existing["account_name"])
                conn.execute(
                    "UPDATE shadow_accounts SET updated_at = ? WHERE account_id = ? AND owner = ?",
                    (now, resolved_account_id, norm_owner),
                )
            else:
                resolved_account_id = requested_id
                conn.execute(
                    """
                    INSERT INTO shadow_accounts
                        (account_id, owner, account_name, live_execution_enabled, created_at, updated_at)
                    VALUES (?, ?, ?, 0, ?, ?)
                    """,
                    (resolved_account_id, norm_owner, norm_name, now, now),
                )
        else:
            existing_by_name = conn.execute(
                """
                SELECT account_id FROM shadow_accounts
                WHERE owner = ? AND account_name = ?
                """,
                (norm_owner, norm_name),
            ).fetchone()
            if existing_by_name is not None:
                resolved_account_id = str(existing_by_name["account_id"])
                conn.execute(
                    "UPDATE shadow_accounts SET updated_at = ? WHERE account_id = ? AND owner = ?",
                    (now, resolved_account_id, norm_owner),
                )
            else:
                resolved_account_id = f"shadow_{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO shadow_accounts
                        (account_id, owner, account_name, live_execution_enabled, created_at, updated_at)
                    VALUES (?, ?, ?, 0, ?, ?)
                    """,
                    (resolved_account_id, norm_owner, norm_name, now, now),
                )

        for item in parsed_rows:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO shadow_fills
                    (fill_id, account_id, owner, fill_hash, trade_date, symbol, name,
                     side, qty, price, fee, tax, raw_line, imported_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"fill_{uuid.uuid4().hex[:12]}",
                    resolved_account_id,
                    norm_owner,
                    item["fill_hash"],
                    item["trade_date"],
                    item["symbol"],
                    item["name"],
                    item["side"],
                    item["qty"],
                    item["price"],
                    item["fee"],
                    item["tax"],
                    item["raw_line"],
                    now,
                ),
            )
            if cur.rowcount == 1:
                inserted_count += 1
            else:
                duplicate_skipped_count += 1

        conn.execute(
            """
            INSERT INTO shadow_import_batches
                (batch_id, account_id, owner, encoding_detected, total_rows,
                 inserted_count, duplicate_skipped_count, rejected_count, imported_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                batch_id,
                resolved_account_id,
                norm_owner,
                encoding_detected,
                total_rows,
                inserted_count,
                duplicate_skipped_count,
                len(rejected_rows),
                now,
            ),
        )

        count_row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM shadow_fills WHERE owner = ? AND account_id = ?",
            (norm_owner, resolved_account_id),
        ).fetchone()
        fills_count_in_account = int(count_row["cnt"]) if count_row is not None else 0

    log.info(
        "shadow_csv_imported",
        extra={
            "owner": norm_owner,
            "account_id": resolved_account_id,
            "encoding": encoding_detected,
            "inserted": inserted_count,
            "duplicates": duplicate_skipped_count,
            "rejected": len(rejected_rows),
        },
    )

    return {
        "account_id": resolved_account_id,
        "account_name": norm_name,
        "owner": norm_owner,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "batch_id": batch_id,
        "encoding_detected": encoding_detected,
        "column_mapping": col_names,
        "total_rows": total_rows,
        "inserted_count": inserted_count,
        "duplicate_skipped_count": duplicate_skipped_count,
        "rejected_count": len(rejected_rows),
        "rejected_rows": rejected_rows,
        "fills_count_in_account": fills_count_in_account,
        "imported_at": now,
    }


def list_shadow_accounts(store: Any, *, owner: str) -> list[dict[str, Any]]:
    """List shadow accounts belonging strictly to `owner`."""
    norm_owner = _normalize_owner(owner)
    with connect_shadow_db(store) as conn:
        rows = conn.execute(
            """
            SELECT
                a.account_id,
                a.owner,
                a.account_name,
                a.live_execution_enabled,
                a.created_at,
                a.updated_at,
                COUNT(f.fill_id) AS fill_count,
                MIN(f.trade_date) AS first_trade_date,
                MAX(f.trade_date) AS last_trade_date
            FROM shadow_accounts a
            LEFT JOIN shadow_fills f
                ON f.account_id = a.account_id AND f.owner = a.owner
            WHERE a.owner = ?
            GROUP BY a.account_id
            ORDER BY a.updated_at DESC
            """,
            (norm_owner,),
        ).fetchall()
    return [
        {
            "account_id": str(r["account_id"]),
            "owner": str(r["owner"]),
            "account_name": str(r["account_name"]),
            "live_execution_enabled": False,
            "fill_count": int(r["fill_count"] or 0),
            "first_trade_date": r["first_trade_date"],
            "last_trade_date": r["last_trade_date"],
            "created_at": str(r["created_at"]),
            "updated_at": str(r["updated_at"]),
        }
        for r in rows
    ]


def list_shadow_fills(store: Any, *, owner: str, account_id: str) -> list[dict[str, Any]]:
    """Load persisted fills for `(owner, account_id)` in chronological order."""
    norm_owner = _normalize_owner(owner)
    norm_acct = str(account_id or "").strip()
    if not norm_acct:
        raise ShadowAccountError("account_id 不能为空", "account_id_required", 422)

    with connect_shadow_db(store) as conn:
        acct = conn.execute(
            "SELECT account_id FROM shadow_accounts WHERE owner = ? AND account_id = ?",
            (norm_owner, norm_acct),
        ).fetchone()
        if acct is None:
            raise ShadowAccountError("影子账户不存在或无权访问", "shadow_account_not_found", 404)

        rows = conn.execute(
            """
            SELECT fill_id, fill_hash, trade_date, symbol, name, side, qty, price, fee, tax, raw_line
            FROM shadow_fills
            WHERE owner = ? AND account_id = ?
            ORDER BY trade_date ASC, raw_line ASC, fill_id ASC
            """,
            (norm_owner, norm_acct),
        ).fetchall()

    return [
        {
            "fill_id": str(r["fill_id"]),
            "fill_hash": str(r["fill_hash"]),
            "trade_date": str(r["trade_date"]),
            "symbol": str(r["symbol"]),
            "name": str(r["name"] or ""),
            "side": str(r["side"]),
            "qty": float(r["qty"]),
            "price": float(r["price"]),
            "fee": float(r["fee"]),
            "tax": float(r["tax"]),
            "raw_line": int(r["raw_line"]),
        }
        for r in rows
    ]


def get_shadow_overview(store: Any, *, owner: str) -> dict[str, Any]:
    """Build tenant-scoped shadow account overview."""
    norm_owner = _normalize_owner(owner)
    accounts = list_shadow_accounts(store, owner=norm_owner)
    total_fills = sum(int(a["fill_count"]) for a in accounts)
    latest_updated = accounts[0]["updated_at"] if accounts else None
    return {
        "owner": norm_owner,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "disclaimer": "仅只读对账与单变量重演，禁止实盘下单",
        "account_count": len(accounts),
        "total_fills": total_fills,
        "latest_import_at": latest_updated,
        "accounts": accounts,
    }
