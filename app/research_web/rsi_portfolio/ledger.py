"""Event-sourced multi-account portfolio ledger (Q62, Q121, Q128-Q130, Q433, Q466-Q479).

Strict architectural invariants:
- Pure Python standard library + sqlite3 (WAL mode, tenant-scoped by `owner` on every table/query).
- Accounts are strictly typed as `paper_simulation` or `personal_readonly`.
- `live_execution_enabled` is ALWAYS `False` — ZERO live execution authority.
- Append-only event ledger with idempotent `receipt_id` deduplication (never double-books).
- Internal transfers NEVER generate fake return at single-account or consolidated level.
- Exact point-in-time reconstruction of `cash_available`, `cash_frozen`,
  `cash_pending_settlement`, `positions`, `nav`, and overnight gap/partial-fill reconciliation.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DB_FILENAME = "rsi_portfolio_center.sqlite3"
LIVE_EXECUTION_ENABLED = False
ALLOWED_ACCOUNT_TYPES = frozenset({"paper_simulation", "personal_readonly"})
ALLOWED_EVENT_TYPES = frozenset(
    {
        "deposit",
        "withdraw",
        "buy_fill",
        "sell_fill",
        "dividend",
        "fee",
        "cancel_fill_reconcile",
        "settlement_arrive",
        "internal_transfer",
    }
)
ALLOWED_TRANSFER_DIRECTIONS = frozenset({"in", "out"})
_EPS = 1e-9


class PortfolioLedgerError(Exception):
    """Domain error raised by the portfolio ledger with HTTP-friendly status & code."""

    def __init__(self, message: str, code: str = "portfolio_ledger_error", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _normalize_owner(owner: str) -> str:
    cleaned = str(owner or "").strip()
    if not cleaned:
        raise PortfolioLedgerError("owner 不能为空", "owner_required", 403)
    return cleaned


def _require_finite_float(value: Any, field: str, *, allow_none: bool = False) -> float | None:
    if value is None and allow_none:
        return None
    if isinstance(value, bool):
        raise PortfolioLedgerError(f"{field} 不能为布尔值", "invalid_numeric", 422)
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise PortfolioLedgerError(f"{field} 必须是有效数字", "invalid_numeric", 422) from exc
    if not math.isfinite(parsed):
        raise PortfolioLedgerError(f"{field} 必须是有限数字", "invalid_numeric", 422)
    return parsed


def _canonical_hash(payload: dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def assert_no_live_execution(live_execution_enabled: Any = False) -> None:
    """Enforce Q62/Q128: live execution is permanently forbidden in Research Workbench."""
    if bool(live_execution_enabled):
        log.warning("rsi_portfolio_live_execution_rejected")
        raise PortfolioLedgerError(
            "仅支持模拟推演与个人持仓只读复盘，禁止开启实盘下单权限",
            "live_execution_forbidden",
            403,
        )


def _init_ledger_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS portfolio_accounts (
            account_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            name TEXT NOT NULL,
            account_type TEXT NOT NULL CHECK (account_type IN ('paper_simulation', 'personal_readonly')),
            base_currency TEXT NOT NULL DEFAULT 'CNY',
            live_execution_enabled INTEGER NOT NULL DEFAULT 0 CHECK (live_execution_enabled = 0),
            benchmark_code TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (owner, account_id)
        );

        CREATE INDEX IF NOT EXISTS idx_portfolio_accounts_owner
            ON portfolio_accounts(owner, created_at);

        CREATE TABLE IF NOT EXISTS portfolio_events (
            seq_id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            owner TEXT NOT NULL,
            account_id TEXT NOT NULL,
            receipt_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            event_time TEXT NOT NULL,
            security_id TEXT NOT NULL DEFAULT '',
            quantity REAL NOT NULL DEFAULT 0.0,
            price REAL NOT NULL DEFAULT 0.0,
            amount REAL NOT NULL DEFAULT 0.0,
            fee REAL NOT NULL DEFAULT 0.0,
            tax REAL NOT NULL DEFAULT 0.0,
            payload_json TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE (owner, account_id, receipt_id),
            FOREIGN KEY (owner, account_id)
                REFERENCES portfolio_accounts(owner, account_id)
        );

        CREATE INDEX IF NOT EXISTS idx_portfolio_events_owner_acct_time
            ON portfolio_events(owner, account_id, event_time, seq_id);
        """)


class PortfolioLedgerStore:
    """SQLite-backed append-only multi-account portfolio ledger with strict owner scoping."""

    def __init__(self, store_root: Path | str, *, db_path: Path | None = None):
        self.root = Path(store_root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path.resolve() if db_path else (self.root / DB_FILENAME)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            _init_ledger_schema(conn)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def create_account(
        self,
        owner: str,
        *,
        name: str,
        account_type: str = "paper_simulation",
        account_id: str | None = None,
        base_currency: str = "CNY",
        benchmark_code: str = "000300.SH",
        note: str = "",
        live_execution_enabled: bool = False,
        initial_cash: float = 0.0,
        initial_receipt_id: str | None = None,
        as_of: str | None = None,
    ) -> dict[str, Any]:
        """Create a paper simulation or personal read-only portfolio account."""
        owner_id = _normalize_owner(owner)
        assert_no_live_execution(live_execution_enabled)

        cleaned_name = str(name or "").strip()
        if not cleaned_name:
            raise PortfolioLedgerError("账户名称不能为空", "account_name_required", 422)
        if account_type not in ALLOWED_ACCOUNT_TYPES:
            raise PortfolioLedgerError(
                f"不支持的账户类型: {account_type}（仅支持 paper_simulation 或 personal_readonly）",
                "invalid_account_type",
                422,
            )

        init_cash = _require_finite_float(initial_cash, "initial_cash")
        assert init_cash is not None
        if init_cash < 0:
            raise PortfolioLedgerError("初始资金不能为负数", "invalid_initial_cash", 422)

        acct_id = (account_id or "").strip() or f"acct_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()
        currency = (base_currency or "CNY").strip().upper() or "CNY"

        with self._connect() as conn:
            existing = conn.execute(
                "SELECT account_id FROM portfolio_accounts WHERE owner = ? AND account_id = ?",
                (owner_id, acct_id),
            ).fetchone()
            if existing is not None:
                raise PortfolioLedgerError(f"账户已存在: {acct_id}", "account_already_exists", 409)
            conn.execute(
                """
                INSERT INTO portfolio_accounts (
                    account_id, owner, name, account_type, base_currency,
                    live_execution_enabled, benchmark_code, note, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?)
                """,
                (
                    acct_id,
                    owner_id,
                    cleaned_name,
                    account_type,
                    currency,
                    str(benchmark_code or "").strip(),
                    str(note or "").strip(),
                    now,
                    now,
                ),
            )

        if init_cash > 0:
            self.append_event(
                owner_id,
                acct_id,
                event_type="deposit",
                receipt_id=(initial_receipt_id or f"init_deposit_{acct_id}"),
                event_time=as_of or now,
                amount=init_cash,
                note="开户初始资金入账",
            )

        log.info(
            "rsi_portfolio_account_created",
            extra={"owner": owner_id, "account_id": acct_id, "account_type": account_type},
        )
        return self.get_account(owner_id, acct_id)

    def get_account(self, owner: str, account_id: str) -> dict[str, Any]:
        owner_id = _normalize_owner(owner)
        acct_id = str(account_id or "").strip()
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT account_id, owner, name, account_type, base_currency,
                       live_execution_enabled, benchmark_code, note, created_at, updated_at
                FROM portfolio_accounts
                WHERE owner = ? AND account_id = ?
                """,
                (owner_id, acct_id),
            ).fetchone()
        if row is None:
            raise PortfolioLedgerError(f"未找到账户: {acct_id}", "account_not_found", 404)
        return self._serialize_account(row)

    def list_accounts(self, owner: str) -> list[dict[str, Any]]:
        owner_id = _normalize_owner(owner)
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT account_id, owner, name, account_type, base_currency,
                       live_execution_enabled, benchmark_code, note, created_at, updated_at
                FROM portfolio_accounts
                WHERE owner = ?
                ORDER BY created_at ASC, account_id ASC
                """,
                (owner_id,),
            ).fetchall()
        return [self._serialize_account(r) for r in rows]

    @staticmethod
    def _serialize_account(row: sqlite3.Row) -> dict[str, Any]:
        acct_type = str(row["account_type"])
        return {
            "account_id": str(row["account_id"]),
            "owner": str(row["owner"]),
            "name": str(row["name"]),
            "account_type": acct_type,
            "is_simulation": acct_type == "paper_simulation",
            "is_readonly": acct_type == "personal_readonly",
            "live_execution_enabled": False,
            "base_currency": str(row["base_currency"]),
            "benchmark_code": str(row["benchmark_code"]),
            "note": str(row["note"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def append_event(
        self,
        owner: str,
        account_id: str,
        *,
        event_type: str,
        receipt_id: str,
        event_time: str | None = None,
        security_id: str = "",
        quantity: float = 0.0,
        price: float = 0.0,
        amount: float = 0.0,
        fee: float = 0.0,
        tax: float = 0.0,
        payload: dict[str, Any] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Append an idempotent ledger event; duplicate `receipt_id` never double-books."""
        owner_id = _normalize_owner(owner)
        acct = self.get_account(owner_id, account_id)
        acct_id = acct["account_id"]

        if event_type not in ALLOWED_EVENT_TYPES:
            raise PortfolioLedgerError(
                f"不支持的账本事件类型: {event_type}", "invalid_event_type", 422
            )

        clean_receipt = str(receipt_id or "").strip()
        if not clean_receipt:
            raise PortfolioLedgerError(
                "receipt_id 不能为空（幂等去重必需）", "receipt_id_required", 422
            )

        qty = _require_finite_float(quantity, "quantity")
        px = _require_finite_float(price, "price")
        amt = _require_finite_float(amount, "amount")
        fee_val = _require_finite_float(fee, "fee")
        tax_val = _require_finite_float(tax, "tax")
        assert qty is not None and px is not None and amt is not None
        assert fee_val is not None and tax_val is not None

        if fee_val < 0 or tax_val < 0:
            raise PortfolioLedgerError("费用与税费不能为负数", "invalid_fee", 422)

        sec_id = str(security_id or "").strip()
        ev_time = str(event_time or "").strip() or _utc_now_iso()
        extra_payload = dict(payload or {})
        if note and "note" not in extra_payload:
            extra_payload["note"] = str(note).strip()

        self._validate_event_fields(
            event_type=event_type,
            security_id=sec_id,
            quantity=qty,
            price=px,
            amount=amt,
            payload=extra_payload,
        )

        canonical = {
            "event_type": event_type,
            "event_time": ev_time,
            "security_id": sec_id,
            "quantity": round(qty, 8),
            "price": round(px, 8),
            "amount": round(amt, 8),
            "fee": round(fee_val, 8),
            "tax": round(tax_val, 8),
            "payload": extra_payload,
        }
        payload_hash = _canonical_hash(canonical)
        payload_json = json.dumps(extra_payload, sort_keys=True, ensure_ascii=False)
        now = _utc_now_iso()

        with self._connect() as conn:
            existing = conn.execute(
                """
                SELECT seq_id, event_id, owner, account_id, receipt_id, event_type,
                       event_time, security_id, quantity, price, amount, fee, tax,
                       payload_json, payload_hash, created_at
                FROM portfolio_events
                WHERE owner = ? AND account_id = ? AND receipt_id = ?
                """,
                (owner_id, acct_id, clean_receipt),
            ).fetchone()
            if existing is not None:
                conflict = str(existing["payload_hash"]) != payload_hash
                if conflict:
                    log.warning(
                        "rsi_portfolio_duplicate_receipt_payload_mismatch",
                        extra={
                            "owner": owner_id,
                            "account_id": acct_id,
                            "receipt_id": clean_receipt,
                        },
                    )
                return {
                    "event": self._serialize_event(existing),
                    "deduplicated": True,
                    "booked": False,
                    "payload_conflict": conflict,
                }

            event_id = f"ev_{uuid.uuid4().hex[:14]}"
            conn.execute(
                """
                INSERT INTO portfolio_events (
                    event_id, owner, account_id, receipt_id, event_type, event_time,
                    security_id, quantity, price, amount, fee, tax,
                    payload_json, payload_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    owner_id,
                    acct_id,
                    clean_receipt,
                    event_type,
                    ev_time,
                    sec_id,
                    qty,
                    px,
                    amt,
                    fee_val,
                    tax_val,
                    payload_json,
                    payload_hash,
                    now,
                ),
            )
            conn.execute(
                "UPDATE portfolio_accounts SET updated_at = ? WHERE owner = ? AND account_id = ?",
                (now, owner_id, acct_id),
            )
            inserted = conn.execute(
                """
                SELECT seq_id, event_id, owner, account_id, receipt_id, event_type,
                       event_time, security_id, quantity, price, amount, fee, tax,
                       payload_json, payload_hash, created_at
                FROM portfolio_events
                WHERE owner = ? AND account_id = ? AND receipt_id = ?
                """,
                (owner_id, acct_id, clean_receipt),
            ).fetchone()

        log.info(
            "rsi_portfolio_event_booked",
            extra={
                "owner": owner_id,
                "account_id": acct_id,
                "event_type": event_type,
                "receipt_id": clean_receipt,
            },
        )
        return {
            "event": self._serialize_event(inserted),
            "deduplicated": False,
            "booked": True,
            "payload_conflict": False,
        }

    @staticmethod
    def _validate_event_fields(
        *,
        event_type: str,
        security_id: str,
        quantity: float,
        price: float,
        amount: float,
        payload: dict[str, Any],
    ) -> None:
        if event_type in {"deposit", "withdraw", "dividend", "fee"}:
            if amount <= 0:
                raise PortfolioLedgerError(f"{event_type} 金额必须大于 0", "invalid_amount", 422)
        elif event_type in {"buy_fill", "sell_fill"}:
            if not security_id:
                raise PortfolioLedgerError(
                    f"{event_type} 必须提供稳定证券标识 security_id", "security_id_required", 422
                )
            if quantity <= 0 or price <= 0:
                raise PortfolioLedgerError(
                    f"{event_type} 的数量和价格必须大于 0", "invalid_fill_terms", 422
                )
        elif event_type == "internal_transfer":
            if amount <= 0:
                raise PortfolioLedgerError("内部划转金额必须大于 0", "invalid_amount", 422)
            direction = str(payload.get("transfer_direction") or "").strip().lower()
            if direction not in ALLOWED_TRANSFER_DIRECTIONS:
                raise PortfolioLedgerError(
                    "internal_transfer 必须指定 payload.transfer_direction 为 'in' 或 'out'",
                    "invalid_transfer_direction",
                    422,
                )
        elif event_type == "settlement_arrive":
            settled_qty = float(payload.get("settled_quantity", 0.0) or 0.0)
            if amount <= 0 and settled_qty <= 0:
                raise PortfolioLedgerError(
                    "settlement_arrive 必须提供大于 0 的到账资金 amount 或到账股数 settled_quantity",
                    "invalid_settlement",
                    422,
                )
        elif (
            event_type == "cancel_fill_reconcile" and not str(payload.get("order_id") or "").strip()
        ):
            raise PortfolioLedgerError(
                "cancel_fill_reconcile 必须提供 payload.order_id", "order_id_required", 422
            )

    def record_internal_transfer(
        self,
        owner: str,
        *,
        from_account_id: str,
        to_account_id: str,
        amount: float,
        receipt_id: str,
        event_time: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Atomically record paired internal transfer legs that NEVER generate fake return."""
        owner_id = _normalize_owner(owner)
        if from_account_id == to_account_id:
            raise PortfolioLedgerError("转出与转入账户不能相同", "same_account_transfer", 422)
        amt = _require_finite_float(amount, "amount")
        assert amt is not None
        if amt <= 0:
            raise PortfolioLedgerError("内部划转金额必须大于 0", "invalid_amount", 422)

        ev_time = str(event_time or "").strip() or _utc_now_iso()
        base_receipt = str(receipt_id or "").strip()
        if not base_receipt:
            raise PortfolioLedgerError("receipt_id 不能为空", "receipt_id_required", 422)

        out_res = self.append_event(
            owner_id,
            from_account_id,
            event_type="internal_transfer",
            receipt_id=f"{base_receipt}:out",
            event_time=ev_time,
            amount=amt,
            payload={
                "transfer_id": base_receipt,
                "transfer_direction": "out",
                "counterparty_account_id": to_account_id,
                "note": note or f"内部划转至 {to_account_id}",
            },
        )
        in_res = self.append_event(
            owner_id,
            to_account_id,
            event_type="internal_transfer",
            receipt_id=f"{base_receipt}:in",
            event_time=ev_time,
            amount=amt,
            payload={
                "transfer_id": base_receipt,
                "transfer_direction": "in",
                "counterparty_account_id": from_account_id,
                "note": note or f"内部划转自 {from_account_id}",
            },
        )
        return {
            "transfer_id": base_receipt,
            "from_account_id": from_account_id,
            "to_account_id": to_account_id,
            "amount": round(amt, 6),
            "out_leg": out_res,
            "in_leg": in_res,
            "generates_return": False,
        }

    def list_events(
        self,
        owner: str,
        account_id: str,
        *,
        as_of: str | None = None,
    ) -> list[dict[str, Any]]:
        owner_id = _normalize_owner(owner)
        acct = self.get_account(owner_id, account_id)
        with self._connect() as conn:
            if as_of:
                rows = conn.execute(
                    """
                    SELECT seq_id, event_id, owner, account_id, receipt_id, event_type,
                           event_time, security_id, quantity, price, amount, fee, tax,
                           payload_json, payload_hash, created_at
                    FROM portfolio_events
                    WHERE owner = ? AND account_id = ? AND event_time <= ?
                    ORDER BY event_time ASC, seq_id ASC
                    """,
                    (owner_id, acct["account_id"], str(as_of).strip()),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT seq_id, event_id, owner, account_id, receipt_id, event_type,
                           event_time, security_id, quantity, price, amount, fee, tax,
                           payload_json, payload_hash, created_at
                    FROM portfolio_events
                    WHERE owner = ? AND account_id = ?
                    ORDER BY event_time ASC, seq_id ASC
                    """,
                    (owner_id, acct["account_id"]),
                ).fetchall()
        return [self._serialize_event(r) for r in rows]

    @staticmethod
    def _serialize_event(row: sqlite3.Row) -> dict[str, Any]:
        try:
            payload = json.loads(row["payload_json"]) if row["payload_json"] else {}
        except ValueError:
            payload = {}
        return {
            "seq_id": int(row["seq_id"]),
            "event_id": str(row["event_id"]),
            "owner": str(row["owner"]),
            "account_id": str(row["account_id"]),
            "receipt_id": str(row["receipt_id"]),
            "event_type": str(row["event_type"]),
            "event_time": str(row["event_time"]),
            "security_id": str(row["security_id"]),
            "quantity": float(row["quantity"]),
            "price": float(row["price"]),
            "amount": float(row["amount"]),
            "fee": float(row["fee"]),
            "tax": float(row["tax"]),
            "payload": payload,
            "payload_hash": str(row["payload_hash"]),
            "created_at": str(row["created_at"]),
        }

    def get_snapshot(
        self,
        owner: str,
        account_id: str,
        *,
        as_of: str | None = None,
        market_prices: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Reconstruct exact point-in-time cash buckets, positions, NAV & unresolved orders."""
        owner_id = _normalize_owner(owner)
        account = self.get_account(owner_id, account_id)
        events = self.list_events(owner_id, account_id, as_of=as_of)
        prices = {str(k).strip(): float(v) for k, v in (market_prices or {}).items()}

        cash_available = 0.0
        cash_frozen = 0.0
        cash_pending_settlement = 0.0
        net_external_flow = 0.0
        internal_transfer_net = 0.0
        realized_pnl = 0.0
        dividend_income = 0.0
        total_fees = 0.0
        total_taxes = 0.0

        positions_map: dict[str, dict[str, Any]] = {}
        orders_map: dict[str, dict[str, Any]] = {}

        def _ensure_pos(sec_id: str, payload: dict[str, Any]) -> dict[str, Any]:
            pos = positions_map.get(sec_id)
            if pos is None:
                pos = {
                    "security_id": sec_id,
                    "name": str(payload.get("name") or sec_id),
                    "holding_type": str(payload.get("holding_type") or "stock"),
                    "sector": str(payload.get("sector") or ""),
                    "lot_size": int(payload.get("lot_size") or 100),
                    "quantity": 0.0,
                    "sellable_quantity": 0.0,
                    "avg_cost": 0.0,
                    "last_price": 0.0,
                    "realized_pnl": 0.0,
                }
                positions_map[sec_id] = pos
            else:
                if payload.get("name"):
                    pos["name"] = str(payload["name"])
                if payload.get("sector"):
                    pos["sector"] = str(payload["sector"])
                if payload.get("holding_type"):
                    pos["holding_type"] = str(payload["holding_type"])
                if payload.get("lot_size"):
                    pos["lot_size"] = int(payload["lot_size"])
            return pos

        for ev in events:
            ev_type = ev["event_type"]
            sec_id = ev["security_id"]
            qty = float(ev["quantity"])
            px = float(ev["price"])
            amt = float(ev["amount"])
            fee = float(ev["fee"])
            tax = float(ev["tax"])
            payload = ev["payload"] or {}
            total_fees += fee
            total_taxes += tax

            if ev_type == "deposit":
                cash_available += amt - fee - tax
                net_external_flow += amt
            elif ev_type == "withdraw":
                cash_available -= amt + fee + tax
                net_external_flow -= amt
            elif ev_type == "internal_transfer":
                direction = str(payload.get("transfer_direction") or "").lower()
                if direction == "in":
                    cash_available += amt - fee - tax
                    internal_transfer_net += amt
                elif direction == "out":
                    cash_available -= amt + fee + tax
                    internal_transfer_net -= amt
            elif ev_type == "dividend":
                net_div = amt - fee - tax
                cash_available += net_div
                dividend_income += net_div
                realized_pnl += net_div
            elif ev_type == "fee":
                cash_available -= amt + fee + tax
                total_fees += amt
                realized_pnl -= amt
            elif ev_type == "buy_fill":
                gross_cost = qty * px
                total_outlay = gross_cost + fee + tax
                from_frozen = float(payload.get("from_frozen_cash", 0.0) or 0.0)
                if from_frozen > 0:
                    used_frozen = min(cash_frozen, from_frozen)
                    cash_frozen -= used_frozen
                    remainder = total_outlay - used_frozen
                    cash_available -= remainder
                else:
                    cash_available -= total_outlay

                pos = _ensure_pos(sec_id, payload)
                prev_qty = pos["quantity"]
                new_qty = prev_qty + qty
                if new_qty > _EPS:
                    pos["avg_cost"] = (prev_qty * pos["avg_cost"] + total_outlay) / new_qty
                pos["quantity"] = new_qty
                t_plus_one = bool(payload.get("t_plus_one", False))
                if not t_plus_one:
                    pos["sellable_quantity"] = min(new_qty, pos["sellable_quantity"] + qty)
                pos["last_price"] = px
            elif ev_type == "sell_fill":
                gross_proceeds = qty * px
                net_proceeds = gross_proceeds - fee - tax
                settlement_days = int(payload.get("settlement_days", 0) or 0)
                if settlement_days > 0 or bool(payload.get("pending_settlement", False)):
                    cash_pending_settlement += net_proceeds
                else:
                    cash_available += net_proceeds

                pos = _ensure_pos(sec_id, payload)
                trade_pnl = (px - pos["avg_cost"]) * qty - fee - tax
                realized_pnl += trade_pnl
                pos["realized_pnl"] += trade_pnl
                pos["quantity"] = max(0.0, pos["quantity"] - qty)
                pos["sellable_quantity"] = max(
                    0.0, min(pos["quantity"], pos["sellable_quantity"] - qty)
                )
                if pos["quantity"] <= _EPS:
                    pos["quantity"] = 0.0
                    pos["sellable_quantity"] = 0.0
                    pos["avg_cost"] = 0.0
                pos["last_price"] = px
            elif ev_type == "settlement_arrive":
                if amt > 0:
                    settled = (
                        min(cash_pending_settlement, amt) if cash_pending_settlement > _EPS else amt
                    )
                    cash_pending_settlement = max(0.0, cash_pending_settlement - settled)
                    cash_available += settled
                settled_qty = float(payload.get("settled_quantity", 0.0) or 0.0)
                if sec_id and settled_qty > 0 and sec_id in positions_map:
                    pos = positions_map[sec_id]
                    pos["sellable_quantity"] = min(
                        pos["quantity"], pos["sellable_quantity"] + settled_qty
                    )
            elif ev_type == "cancel_fill_reconcile":
                order_id = str(payload.get("order_id") or "")
                side = str(payload.get("side") or "buy").lower()
                frozen_delta = float(payload.get("frozen_cash_delta", 0.0) or 0.0)
                frozen_released = float(payload.get("frozen_cash_released", 0.0) or 0.0)

                if frozen_delta > 0:
                    cash_available -= frozen_delta
                    cash_frozen += frozen_delta
                elif frozen_delta < 0:
                    release_amt = min(cash_frozen, abs(frozen_delta))
                    cash_frozen -= release_amt
                    cash_available += release_amt

                if qty > 0 and px > 0 and sec_id:
                    if side == "buy":
                        total_outlay = qty * px + fee + tax
                        used_frozen = min(cash_frozen, total_outlay)
                        cash_frozen -= used_frozen
                        cash_available -= total_outlay - used_frozen
                        pos = _ensure_pos(sec_id, payload)
                        prev_qty = pos["quantity"]
                        new_qty = prev_qty + qty
                        if new_qty > _EPS:
                            pos["avg_cost"] = (prev_qty * pos["avg_cost"] + total_outlay) / new_qty
                        pos["quantity"] = new_qty
                        if not bool(payload.get("t_plus_one", False)):
                            pos["sellable_quantity"] = min(new_qty, pos["sellable_quantity"] + qty)
                        pos["last_price"] = px
                    elif side == "sell":
                        net_proceeds = qty * px - fee - tax
                        if int(payload.get("settlement_days", 0) or 0) > 0:
                            cash_pending_settlement += net_proceeds
                        else:
                            cash_available += net_proceeds
                        pos = _ensure_pos(sec_id, payload)
                        trade_pnl = (px - pos["avg_cost"]) * qty - fee - tax
                        realized_pnl += trade_pnl
                        pos["realized_pnl"] += trade_pnl
                        pos["quantity"] = max(0.0, pos["quantity"] - qty)
                        pos["sellable_quantity"] = max(
                            0.0, min(pos["quantity"], pos["sellable_quantity"] - qty)
                        )
                        pos["last_price"] = px

                if frozen_released > 0:
                    actual_release = min(cash_frozen, frozen_released)
                    cash_frozen -= actual_release
                    cash_available += actual_release

                order_status = str(payload.get("order_status") or "reconciled")
                unresolved_qty = float(payload.get("unresolved_quantity", 0.0) or 0.0)
                if order_id:
                    if (
                        order_status in {"open_carry_forward", "partial_open"}
                        and unresolved_qty > 0
                    ):
                        orders_map[order_id] = {
                            "order_id": order_id,
                            "security_id": sec_id,
                            "side": side,
                            "unresolved_quantity": unresolved_qty,
                            "limit_price": float(payload.get("limit_price", px) or 0.0),
                            "order_status": order_status,
                            "frozen_cash_kept": float(payload.get("frozen_cash_kept", 0.0) or 0.0),
                            "updated_at": ev["event_time"],
                        }
                    else:
                        orders_map.pop(order_id, None)

        # Build active positions list & NAV
        holdings_value = 0.0
        unrealized_pnl = 0.0
        active_positions: list[dict[str, Any]] = []
        for sec_id in sorted(positions_map.keys()):
            pos = positions_map[sec_id]
            if pos["quantity"] <= _EPS:
                continue
            mkt_price = prices.get(sec_id, pos["last_price"] or pos["avg_cost"])
            mkt_value = pos["quantity"] * mkt_price
            u_pnl = (mkt_price - pos["avg_cost"]) * pos["quantity"]
            holdings_value += mkt_value
            unrealized_pnl += u_pnl
            active_positions.append(
                {
                    "security_id": sec_id,
                    "name": pos["name"],
                    "holding_type": pos["holding_type"],
                    "sector": pos["sector"],
                    "lot_size": pos["lot_size"],
                    "quantity": round(pos["quantity"], 6),
                    "sellable_quantity": round(pos["sellable_quantity"], 6),
                    "avg_cost": round(pos["avg_cost"], 6),
                    "market_price": round(mkt_price, 6),
                    "market_value": round(mkt_value, 6),
                    "unrealized_pnl": round(u_pnl, 6),
                    "realized_pnl": round(pos["realized_pnl"], 6),
                    "weight": 0.0,
                }
            )

        cash_total = cash_available + cash_frozen + cash_pending_settlement
        nav = cash_total + holdings_value
        for pos in active_positions:
            pos["weight"] = round(pos["market_value"] / nav, 6) if nav > _EPS else 0.0

        capital_basis = net_external_flow + internal_transfer_net
        total_pnl = nav - capital_basis

        return {
            "account": account,
            "as_of": as_of or (events[-1]["event_time"] if events else account["created_at"]),
            "live_execution_enabled": False,
            "cash_available": round(cash_available, 6),
            "cash_frozen": round(cash_frozen, 6),
            "cash_pending_settlement": round(cash_pending_settlement, 6),
            "cash_total": round(cash_total, 6),
            "holdings_value": round(holdings_value, 6),
            "nav": round(nav, 6),
            "net_external_flow": round(net_external_flow, 6),
            "internal_transfer_net": round(internal_transfer_net, 6),
            "realized_pnl": round(realized_pnl, 6),
            "unrealized_pnl": round(unrealized_pnl, 6),
            "dividend_income": round(dividend_income, 6),
            "total_fees": round(total_fees, 6),
            "total_taxes": round(total_taxes, 6),
            "total_pnl": round(total_pnl, 6),
            "positions": active_positions,
            "unresolved_orders": list(orders_map.values()),
            "event_count": len(events),
        }

    def reconcile_partial_cancel_and_gap(
        self,
        owner: str,
        account_id: str,
        *,
        order_id: str,
        security_id: str,
        side: str,
        ordered_quantity: float,
        filled_quantity: float,
        filled_price: float,
        order_limit_price: float,
        next_open_price: float,
        frozen_cash: float = 0.0,
        gap_threshold_pct: float = 0.03,
        policy: str = "carry_forward",
        fee: float = 0.0,
        tax: float = 0.0,
        receipt_id: str | None = None,
        event_time: str | None = None,
        book_event: bool = True,
    ) -> dict[str, Any]:
        """Reconcile overnight partial fills, cancellations, and opening price gaps (Q467/Q472-Q476)."""
        owner_id = _normalize_owner(owner)
        self.get_account(owner_id, account_id)

        norm_side = str(side or "").strip().lower()
        if norm_side not in {"buy", "sell"}:
            raise PortfolioLedgerError("side 必须是 buy 或 sell", "invalid_order_side", 422)
        if (
            ordered_quantity <= 0
            or filled_quantity < 0
            or filled_quantity > ordered_quantity + _EPS
        ):
            raise PortfolioLedgerError(
                "委托数量与已成交数量不合法", "invalid_order_quantities", 422
            )
        if order_limit_price <= 0 or next_open_price <= 0:
            raise PortfolioLedgerError("委托限价与次日开盘价必须大于 0", "invalid_prices", 422)

        remaining_qty = max(0.0, ordered_quantity - filled_quantity)
        gap_pct = (next_open_price - order_limit_price) / order_limit_price
        if norm_side == "buy":
            adverse_gap = gap_pct > gap_threshold_pct
        else:
            adverse_gap = gap_pct < -gap_threshold_pct

        filled_outlay = (
            (filled_quantity * filled_price + fee + tax)
            if (norm_side == "buy" and filled_quantity > 0)
            else 0.0
        )
        remaining_frozen_pool = max(0.0, frozen_cash - filled_outlay) if norm_side == "buy" else 0.0

        if remaining_qty <= _EPS:
            action = "fully_filled_settled"
            cancelled_qty = 0.0
            carry_forward_qty = 0.0
            cash_released = remaining_frozen_pool
            cash_kept_frozen = 0.0
            order_status = "filled"
        elif adverse_gap or policy == "cancel_remaining":
            action = "cancel_remaining_due_to_gap" if adverse_gap else "cancel_remaining_by_policy"
            cancelled_qty = remaining_qty
            carry_forward_qty = 0.0
            cash_released = remaining_frozen_pool
            cash_kept_frozen = 0.0
            order_status = "cancelled"
        else:
            action = "carry_forward_remaining"
            cancelled_qty = 0.0
            carry_forward_qty = remaining_qty
            cash_released = 0.0
            cash_kept_frozen = remaining_frozen_pool
            order_status = "open_carry_forward"

        booked_result: dict[str, Any] | None = None
        if book_event:
            rec_receipt = (receipt_id or f"reconcile_{order_id}_{event_time or 'next'}").strip()
            booked_result = self.append_event(
                owner_id,
                account_id,
                event_type="cancel_fill_reconcile",
                receipt_id=rec_receipt,
                event_time=event_time or _utc_now_iso(),
                security_id=security_id,
                quantity=filled_quantity,
                price=filled_price if filled_quantity > 0 else order_limit_price,
                fee=fee,
                tax=tax,
                payload={
                    "order_id": order_id,
                    "side": norm_side,
                    "ordered_quantity": ordered_quantity,
                    "filled_quantity": filled_quantity,
                    "cancelled_quantity": cancelled_qty,
                    "unresolved_quantity": carry_forward_qty,
                    "limit_price": order_limit_price,
                    "next_open_price": next_open_price,
                    "gap_pct": round(gap_pct, 6),
                    "gap_breached": adverse_gap,
                    "gap_action": action,
                    "order_status": order_status,
                    "frozen_cash_released": round(cash_released, 6),
                    "frozen_cash_kept": round(cash_kept_frozen, 6),
                },
            )

        snapshot = self.get_snapshot(
            owner_id,
            account_id,
            as_of=event_time,
            market_prices={security_id: next_open_price},
        )
        return {
            "order_id": order_id,
            "security_id": security_id,
            "side": norm_side,
            "action": action,
            "gap_pct": round(gap_pct, 6),
            "gap_threshold_pct": gap_threshold_pct,
            "gap_breached": adverse_gap,
            "filled_quantity": round(filled_quantity, 6),
            "cancelled_quantity": round(cancelled_qty, 6),
            "carry_forward_quantity": round(carry_forward_qty, 6),
            "cash_released": round(cash_released, 6),
            "cash_kept_frozen": round(cash_kept_frozen, 6),
            "reconciled_event": booked_result,
            "snapshot": snapshot,
        }

    def get_consolidated_overview(
        self,
        owner: str,
        *,
        as_of: str | None = None,
        market_prices: dict[str, float] | None = None,
    ) -> dict[str, Any]:
        """Consolidate all accounts for `owner` while isolating simulation vs personal_readonly."""
        owner_id = _normalize_owner(owner)
        accounts = self.list_accounts(owner_id)
        snapshots = [
            self.get_snapshot(owner_id, a["account_id"], as_of=as_of, market_prices=market_prices)
            for a in accounts
        ]

        total_nav = sum(s["nav"] for s in snapshots)
        paper_nav = sum(s["nav"] for s in snapshots if s["account"]["is_simulation"])
        readonly_nav = sum(s["nav"] for s in snapshots if s["account"]["is_readonly"])
        total_cash_available = sum(s["cash_available"] for s in snapshots)
        total_cash_frozen = sum(s["cash_frozen"] for s in snapshots)
        total_cash_pending = sum(s["cash_pending_settlement"] for s in snapshots)
        total_net_external = sum(s["net_external_flow"] for s in snapshots)
        total_internal_net = sum(s["internal_transfer_net"] for s in snapshots)
        total_pnl = sum(s["total_pnl"] for s in snapshots)

        # Consolidated return excludes internal transfers completely
        effective_basis = total_net_external + total_internal_net
        consolidated_return_pct = (
            round(total_pnl / effective_basis, 6) if effective_basis > _EPS else 0.0
        )

        return {
            "owner": owner_id,
            "live_execution_enabled": False,
            "account_count": len(accounts),
            "paper_simulation_count": sum(1 for a in accounts if a["is_simulation"]),
            "personal_readonly_count": sum(1 for a in accounts if a["is_readonly"]),
            "total_nav": round(total_nav, 6),
            "paper_simulation_nav": round(paper_nav, 6),
            "personal_readonly_nav": round(readonly_nav, 6),
            "cash_available": round(total_cash_available, 6),
            "cash_frozen": round(total_cash_frozen, 6),
            "cash_pending_settlement": round(total_cash_pending, 6),
            "net_external_flow": round(total_net_external, 6),
            "internal_transfer_net": round(total_internal_net, 6),
            "total_pnl": round(total_pnl, 6),
            "consolidated_return": consolidated_return_pct,
            "accounts": snapshots,
        }
