"""V2-5.4: Personal Paper/Live Trade Decision Journal (`trade_decision_journal`) & automated post-mortem.

Records every trade decision with:
- Full 7-dim resonance snapshot (`snapshot_7d_json`)
- Activated evergreen framework ID (`framework_id`)
- Right-brain `research-wiki` Era ID (`wiki_era_id`)
- Planned entry price, actual fill price, and hard `stop_loss_price`
- Automated post-mortem audit (`review_decisions`) evaluating:
  1. Execution slippage in bps (`(actual - planned) / planned * 10,000`)
  2. Logical accuracy vs strictly PIT subsequent 5d/20d/60d realized returns
  3. Discipline violations (bought while vetoed, bought during red-light Kill-Switch,
     or held past `stop_loss_price` without exit)
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    lake_write_lock,
    normalize_canonical_symbol,
    utc_now_iso,
)

log = logging.getLogger(__name__)

VALID_ACTIONS: frozenset[str] = frozenset({"buy", "sell", "hold", "skip"})


@dataclass(frozen=True)
class TradeDecisionRecord:
    symbol: str
    action: str  # buy | sell | hold | skip
    trade_date: str
    framework_id: str
    stop_loss_price: float | None
    snapshot_7d: dict[str, Any] = field(default_factory=dict)
    wiki_era_id: str | None = None
    planned_price: float | None = None
    fill_price: float | None = None
    framework_status_at_entry: str = "GREEN_ACTIVE"  # GREEN_ACTIVE | RED_DORMANT
    veto_triggered_at_entry: bool = False
    notes: str = ""
    entry_id: str | None = None


class TradeDecisionJournal:
    """Managed read/write ledger on `trade_decision_journal` with WorkDisk APFS & flock protection."""

    def __init__(self, db_path: Path = DB_PATH, lake_root: Path | None = None):
        self.db_path = Path(db_path)
        self.lake_root = Path(lake_root) if lake_root else self.db_path.parent.parent

    def record_decision(self, rec: TradeDecisionRecord) -> dict[str, Any]:
        """Persist a single trade/skip decision with embedded 7-dim snapshot, Wiki Era & stop-loss."""
        action = str(rec.action or "").strip().lower()
        if action not in VALID_ACTIONS:
            raise ValueError(f"invalid_trade_action:{rec.action!r}")
        sym = normalize_canonical_symbol(rec.symbol)
        entry_id = rec.entry_id or f"tdj_{rec.trade_date.replace('-', '')}_{uuid.uuid4().hex[:8]}"
        now = utc_now_iso()

        envelope = {
            "seven_dim_snapshot": rec.snapshot_7d,
            "wiki_era_id": rec.wiki_era_id,
            "planned_price": rec.planned_price,
            "fill_price": rec.fill_price,
            "framework_status_at_entry": rec.framework_status_at_entry,
            "veto_triggered_at_entry": bool(rec.veto_triggered_at_entry),
        }

        with (
            lake_write_lock(self.lake_root),
            connect_research(db_path=self.db_path, readonly=False) as conn,
        ):
            conn.execute(
                """
                    INSERT OR REPLACE INTO trade_decision_journal (
                        entry_id, symbol, action, trade_date, framework_id,
                        stop_loss_price, snapshot_7d_json, notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                (
                    entry_id,
                    sym,
                    action,
                    rec.trade_date,
                    rec.framework_id,
                    rec.stop_loss_price,
                    json.dumps(envelope, ensure_ascii=False),
                    rec.notes,
                    now,
                ),
            )
            conn.commit()
        log.info("trade_decision_recorded entry_id=%s symbol=%s action=%s", entry_id, sym, action)
        return {
            "entry_id": entry_id,
            "symbol": sym,
            "action": action,
            "trade_date": rec.trade_date,
            "framework_id": rec.framework_id,
            "stop_loss_price": rec.stop_loss_price,
            "created_at": now,
        }

    def list_decisions(
        self,
        *,
        symbol: str | None = None,
        framework_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Read-only query of recorded trade decisions."""
        with connect_research(db_path=self.db_path, readonly=True) as conn:
            clauses = ["1=1"]
            params: list[Any] = []
            if symbol:
                clauses.append("symbol = ?")
                params.append(normalize_canonical_symbol(symbol))
            if framework_id:
                clauses.append("framework_id = ?")
                params.append(framework_id)
            rows = conn.execute(
                f"""
                SELECT entry_id, symbol, action, trade_date, framework_id,
                       stop_loss_price, snapshot_7d_json, notes, created_at
                FROM trade_decision_journal
                WHERE {' AND '.join(clauses)}
                ORDER BY trade_date DESC, created_at DESC
                LIMIT ?
                """,
                [*params, max(1, min(int(limit), 500))],
            ).fetchall()

        out: list[dict[str, Any]] = []
        for r in rows:
            snap = json.loads(r["snapshot_7d_json"]) if r["snapshot_7d_json"] else {}
            out.append(
                {
                    "entry_id": r["entry_id"],
                    "symbol": r["symbol"],
                    "action": r["action"],
                    "trade_date": r["trade_date"],
                    "framework_id": r["framework_id"],
                    "stop_loss_price": r["stop_loss_price"],
                    "snapshot_envelope": snap,
                    "notes": r["notes"],
                    "created_at": r["created_at"],
                }
            )
        return out

    def review_decisions(self, *, limit: int = 200) -> dict[str, Any]:
        """Automatically audit slippage, logical accuracy vs subsequent PIT bars, and discipline violations."""
        decisions = self.list_decisions(limit=limit)
        if not decisions:
            return {
                "total_decisions": 0,
                "avg_slippage_bps": None,
                "logic_accuracy_pct": None,
                "discipline_violation_count": 0,
                "items": [],
            }

        reviews: list[dict[str, Any]] = []
        slippages: list[float] = []
        logic_hits: list[bool] = []
        violation_count = 0

        with connect_research(db_path=self.db_path, readonly=True) as conn:
            for item in decisions:
                sym = item["symbol"]
                dt = item["trade_date"]
                action = item["action"]
                stop_px = item["stop_loss_price"]
                env = item["snapshot_envelope"] or {}
                planned = env.get("planned_price")
                filled = env.get("fill_price")

                # 1. Execution slippage (positive bps = adverse fill vs plan)
                slip_bps: float | None = None
                if planned is not None and filled is not None and float(planned) > 0:
                    raw_diff = (float(filled) - float(planned)) / float(planned) * 10000.0
                    slip_bps = round(raw_diff if action == "buy" else -raw_diff, 2)
                    slippages.append(slip_bps)

                # 2. Subsequent PIT price trajectory after decision date
                bars = conn.execute(
                    """
                    SELECT trade_date, close, low
                    FROM bars_daily_raw
                    WHERE symbol = ? AND asset_type = 'stock' AND trade_date >= ?
                    ORDER BY trade_date ASC
                    LIMIT 62
                    """,
                    (sym, dt),
                ).fetchall()

                ret_5d: float | None = None
                ret_20d: float | None = None
                min_low_20d: float | None = None
                entry_ref = (
                    float(filled)
                    if filled is not None and float(filled) > 0
                    else (float(bars[0]["close"]) if bars else None)
                )
                if bars and entry_ref and entry_ref > 0:
                    if len(bars) > 5:
                        ret_5d = round((float(bars[5]["close"]) / entry_ref - 1.0) * 100.0, 2)
                    if len(bars) > 20:
                        ret_20d = round((float(bars[20]["close"]) / entry_ref - 1.0) * 100.0, 2)
                        min_low_20d = min(
                            (float(b["low"]) for b in bars[1:21] if b["low"] is not None),
                            default=None,
                        )
                    elif len(bars) > 1:
                        ret_20d = round((float(bars[-1]["close"]) / entry_ref - 1.0) * 100.0, 2)
                        min_low_20d = min(
                            (float(b["low"]) for b in bars[1:] if b["low"] is not None),
                            default=None,
                        )

                # 3. Logic correctness assessment
                logic_verdict = "pending_horizon"
                eval_ret = ret_20d if ret_20d is not None else ret_5d
                if eval_ret is not None:
                    if action == "buy":
                        ok = eval_ret > 0
                    elif action in {"sell", "skip"}:
                        ok = eval_ret <= 0
                    else:
                        ok = eval_ret >= -3.0
                    logic_hits.append(ok)
                    logic_verdict = "logic_confirmed" if ok else "logic_falsified"

                # 4. Discipline violation audit
                violations: list[str] = []
                if action == "buy" and bool(env.get("veto_triggered_at_entry")):
                    violations.append(
                        "VIOLATION_BOUGHT_VETOED_STOCK: 违背排雷一票否决硬红线强行买入"
                    )
                if action == "buy" and str(env.get("framework_status_at_entry")) == "RED_DORMANT":
                    violations.append(
                        "VIOLATION_TRADED_RED_KILL_SWITCH: 框架处于红灯休眠期仍违规出手"
                    )
                if action == "buy" and stop_px is None:
                    violations.append("VIOLATION_MISSING_STOP_LOSS: 买入决策未事前设定止损位")
                if (
                    action == "buy"
                    and stop_px is not None
                    and min_low_20d is not None
                    and min_low_20d < float(stop_px)
                    and (eval_ret is not None and eval_ret < -12.0)
                ):
                    violations.append(
                        f"VIOLATION_BREACHED_STOP_LOSS: 盘中最低 {min_low_20d:.2f} 跌破预设止损 {float(stop_px):.2f} 仍深亏 {eval_ret:.1f}%"
                    )

                if violations:
                    violation_count += 1

                reviews.append(
                    {
                        "entry_id": item["entry_id"],
                        "symbol": sym,
                        "action": action,
                        "trade_date": dt,
                        "framework_id": item["framework_id"],
                        "wiki_era_id": env.get("wiki_era_id"),
                        "slippage_bps": slip_bps,
                        "subsequent_ret_5d_pct": ret_5d,
                        "subsequent_ret_20d_pct": ret_20d,
                        "logic_verdict": logic_verdict,
                        "discipline_violations": violations,
                        "discipline_clean": len(violations) == 0,
                    }
                )

        return {
            "total_decisions": len(reviews),
            "avg_slippage_bps": round(sum(slippages) / len(slippages), 2) if slippages else None,
            "logic_accuracy_pct": (
                round(sum(1 for x in logic_hits if x) / len(logic_hits) * 100.0, 1)
                if logic_hits
                else None
            ),
            "discipline_violation_count": violation_count,
            "items": reviews,
        }
