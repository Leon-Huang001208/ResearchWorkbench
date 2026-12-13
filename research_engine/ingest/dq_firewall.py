"""DQ Firewall: 6 hard data-quality validation gates + quarantine persistence + calendar gap reconciliation.

Track A / M1 · V2-0.1 hard gates:
1. `DQ1_PRICE_VOLUME` — OHLC > 0, `low <= min(open, close) <= max(open, close) <= high`, finite & non-negative volume/amount.
2. `DQ2_ADJ_JUMP` — Non-ex-dividend date `adj_factor` / `cum_factor` jump > 0.5% without matching dividend/split event.
3. `DQ3_LIMIT_BREACH` — Daily `pct_chg` consistent with A-share board rules:
   MAIN 10% (tolerance 11.5%), ST 5% (6.0%), STAR/CHINEXT 20% (22.0%), BJ 30% (33.0%); IPO first 5 days &
   ex-dividend/resumption flagged days exempted when explicitly marked.
4. `DQ4_FIN_SCALE_PIT` — Financial PIT date conservation (`available_at >= business_date` and `available_at <= today`),
   plus >100x adjacent-quarter scale jump detection (yuan vs wan-yuan unit mix-up) for revenue/net_profit/net_assets.
5. `DQ5_MACRO_LAG` — Monthly macro releases (CPI/PPI/M1/M2/TSF/PMI) must carry official next-month disclosure lag
   (`available_at >= next_month_1st`, default minimum lag >= 1 day past month-end; configurable per series).
6. `DQ6_PK_CALENDAR` — Primary-key duplicate detection & `trading_calendar` gap reconciliation into `sync_gaps`.

Any record failing a hard gate is isolated into `dq_quarantine` and NEVER overwrites healthy live tables.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from research_engine.ingest.lake_store import (
    classify_a_share_board,
    normalize_canonical_symbol,
    record_sync_gap,
    utc_now_iso,
    validate_pit_basis,
)

log = logging.getLogger(__name__)

# Board daily price limit thresholds (percentage points, with small rounding/corporate-action tolerance)
BOARD_LIMIT_PCT: dict[str, float] = {
    "ST": 6.0,  # 5% nominal limit
    "MAIN": 11.5,  # 10% nominal limit
    "STAR": 22.0,  # 20% nominal limit
    "CHINEXT": 22.0,  # 20% nominal limit
    "BJ": 33.0,  # 30% nominal limit
}

# Monthly CN macro series requiring next-month official publication lag
MONTHLY_LAG_SERIES_PREFIXES: tuple[str, ...] = (
    "CN_CPI",
    "CN_PPI",
    "CN_M1",
    "CN_M2",
    "CN_TSF",
    "CN_SOCIAL_FIN",
    "CN_PMI",
    "CN_INDUSTRIAL",
    "CN_RETAIL",
    "CN_FAI",
)


@dataclass(frozen=True)
class DQViolation:
    """Single hard/warning DQ violation ready for `dq_quarantine`."""

    target_table: str
    rule_id: str
    severity: str
    symbol: str | None
    business_date: str | None
    reason: str
    payload: dict[str, Any]


@dataclass
class DQBatchOutcome:
    """Result of passing a batch through a DQ Firewall gate."""

    accepted: list[dict[str, Any]] = field(default_factory=list)
    violations: list[DQViolation] = field(default_factory=list)
    duplicate_pks: int = 0
    gaps_recorded: int = 0

    @property
    def passed(self) -> bool:
        return not any(v.severity == "hard" for v in self.violations)

    @property
    def hard_rejection_count(self) -> int:
        return sum(1 for v in self.violations if v.severity == "hard")


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _parse_iso_date(val: Any) -> date | None:
    if not val:
        return None
    text = str(val).strip()[:10]
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def _next_month_first(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def persist_quarantine(
    conn: sqlite3.Connection,
    violations: Sequence[DQViolation],
    *,
    run_id: str | None = None,
) -> int:
    """Persist DQ Firewall violations into `dq_quarantine`."""
    if not violations:
        return 0
    now = utc_now_iso()
    rows = [
        (
            run_id,
            v.target_table,
            v.rule_id,
            v.severity,
            v.symbol,
            v.business_date,
            v.reason,
            json.dumps(v.payload, ensure_ascii=False, default=str),
            now,
            "quarantined",
        )
        for v in violations
    ]
    conn.executemany(
        """
        INSERT INTO dq_quarantine
        (run_id, target_table, rule_id, severity, symbol, business_date, reason, payload_json, quarantined_at, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )
    log.warning(
        "dq_firewall_quarantined count=%d run_id=%s rules=%s",
        len(rows),
        run_id or "-",
        sorted({v.rule_id for v in violations}),
    )
    return len(rows)


# ---------------------------------------------------------------------------
# Gate 1 + Gate 3 + Gate 6 (PK): Daily Raw Bars Validation
# ---------------------------------------------------------------------------


def validate_daily_bars_batch(
    rows: Iterable[dict[str, Any]],
    *,
    board_map: dict[str, str] | None = None,
    ipo_dates: dict[str, str] | None = None,
    ex_div_dates: set[tuple[str, str]] | None = None,
    today: date | None = None,
) -> DQBatchOutcome:
    """Apply DQ1 (price/volume validity), DQ3 (board pct_chg limit), and DQ6 (PK uniqueness) to daily bars."""
    outcome = DQBatchOutcome()
    seen_pks: set[tuple[str, str]] = set()
    ref_today = today or datetime.now(UTC).date()
    ex_divs = ex_div_dates or set()
    boards = board_map or {}
    ipos = ipo_dates or {}
    prev_close_by_sym: dict[str, float] = {}

    # Canonicalize symbol & trade_date first so chronological per-symbol checks work on mixed symbol inputs
    prepared_bars: list[tuple[str, date, dict[str, Any]]] = []
    for raw in rows:
        rec = dict(raw)
        sym_raw = rec.get("symbol")
        dt_raw = str(rec.get("trade_date") or "")[:10]
        try:
            sym = normalize_canonical_symbol(str(sym_raw or ""), asset_hint=rec.get("asset_type"))
            rec["symbol"] = sym
        except ValueError as exc:
            outcome.violations.append(
                DQViolation(
                    target_table="bars_daily_raw",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=str(sym_raw) if sym_raw is not None else None,
                    business_date=dt_raw or None,
                    reason=f"invalid_canonical_symbol:{exc}",
                    payload=rec,
                )
            )
            continue

        dt_obj = _parse_iso_date(dt_raw)
        if dt_obj is None:
            outcome.violations.append(
                DQViolation(
                    target_table="bars_daily_raw",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=sym,
                    business_date=dt_raw or None,
                    reason="invalid_trade_date",
                    payload=rec,
                )
            )
            continue
        if dt_obj > ref_today:
            outcome.violations.append(
                DQViolation(
                    target_table="bars_daily_raw",
                    rule_id="DQ1_PRICE_VOLUME",
                    severity="hard",
                    symbol=sym,
                    business_date=dt_raw,
                    reason=f"future_trade_date:{dt_raw}>{ref_today.isoformat()}",
                    payload=rec,
                )
            )
            continue
        rec["trade_date"] = dt_obj.isoformat()
        prepared_bars.append((sym, dt_obj, rec))

    prepared_bars.sort(key=lambda item: (item[0], item[1]))

    for sym, dt_obj, rec in prepared_bars:
        # DQ6: Primary Key uniqueness within batch
        pk = (sym, rec["trade_date"])
        if pk in seen_pks:
            outcome.duplicate_pks += 1
            outcome.violations.append(
                DQViolation(
                    target_table="bars_daily_raw",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=sym,
                    business_date=rec["trade_date"],
                    reason="duplicate_primary_key",
                    payload=rec,
                )
            )
            continue
        seen_pks.add(pk)

        # DQ1: OHLC positivity, OHLC envelope consistency, non-negative volume/amount
        o = _to_float(rec.get("open"))
        h = _to_float(rec.get("high"))
        lo = _to_float(rec.get("low"))
        c = _to_float(rec.get("close"))
        preclose_raw = rec.get("preclose")
        preclose = _to_float(preclose_raw)
        vol = _to_float(rec.get("volume"))
        amt = _to_float(rec.get("amount"))

        dq1_err: str | None = None
        if o is None or h is None or lo is None or c is None:
            dq1_err = "missing_or_non_finite_ohlc"
        elif o <= 0 or h <= 0 or lo <= 0 or c <= 0:
            dq1_err = f"non_positive_price:o={o},h={h},l={lo},c={c}"
        elif preclose_raw is not None and (preclose is None or preclose <= 0):
            dq1_err = f"non_positive_preclose:{preclose_raw}"
        elif lo > min(o, c) + 1e-8 or max(o, c) > h + 1e-8 or lo > h + 1e-8:
            dq1_err = f"ohlc_envelope_violated:o={o},h={h},l={lo},c={c}"
        elif vol is not None and vol < 0:
            dq1_err = f"negative_volume:{vol}"
        elif amt is not None and amt < 0:
            dq1_err = f"negative_amount:{amt}"

        if dq1_err is not None:
            outcome.violations.append(
                DQViolation(
                    target_table="bars_daily_raw",
                    rule_id="DQ1_PRICE_VOLUME",
                    severity="hard",
                    symbol=sym,
                    business_date=rec["trade_date"],
                    reason=dq1_err,
                    payload=rec,
                )
            )
            continue

        # DQ3: Board-specific price limit check (for A-share stocks only, excluding IPO first 5 trading days & ex-div days)
        asset_type = str(rec.get("asset_type") or "stock").lower()
        if asset_type == "stock" and not rec.get("is_ipo_unrestricted") and pk not in ex_divs:
            # Exempt IPO first 5 calendar weeks (~10 days) when listing date is known
            is_ipo_window = False
            ipo_str = ipos.get(sym)
            if ipo_str:
                ipo_d = _parse_iso_date(ipo_str)
                if ipo_d is not None and (dt_obj - ipo_d).days <= 10:
                    is_ipo_window = True
            if not is_ipo_window:
                board = boards.get(sym) or classify_a_share_board(
                    sym,
                    name=str(rec.get("name") or ""),
                    is_st=int(rec.get("is_st") or 0),
                )
                limit_cap = BOARD_LIMIT_PCT.get(board, 11.5)
                reported_pct = _to_float(rec.get("pct_chg"))
                ref_preclose = (
                    preclose
                    if (preclose is not None and preclose > 0)
                    else prev_close_by_sym.get(sym)
                )
                calc_pct = (
                    (c / ref_preclose - 1.0) * 100.0
                    if (ref_preclose is not None and ref_preclose > 0)
                    else None
                )
                # Always trust computed close/preclose over spoofed pct_chg; reject if EITHER breaches limit_cap
                dq3_reason: str | None = None
                if calc_pct is not None and abs(calc_pct) > limit_cap:
                    dq3_reason = (
                        f"calc_pct_chg_exceeds_board_limit:board={board},"
                        f"calc_pct_chg={calc_pct:.2f}%,cap={limit_cap:.1f}%"
                    )
                elif reported_pct is not None and abs(reported_pct) > limit_cap:
                    dq3_reason = (
                        f"pct_chg_exceeds_board_limit:board={board},"
                        f"pct_chg={reported_pct:.2f}%,cap={limit_cap:.1f}%"
                    )
                elif calc_pct is None and reported_pct is None:
                    # Neither preclose nor pct_chg available: guard against extreme intraday range exceeding limit-down->limit-up span
                    max_intraday_span_pct = (
                        2.0 * limit_cap / max(0.5, 1.0 - limit_cap / 100.0) + 2.0
                    )
                    intraday_span_pct = (h / lo - 1.0) * 100.0
                    if intraday_span_pct > max_intraday_span_pct:
                        dq3_reason = (
                            f"intraday_range_exceeds_board_limit_without_preclose:board={board},"
                            f"range={intraday_span_pct:.2f}%,cap={max_intraday_span_pct:.1f}%"
                        )
                if dq3_reason is not None:
                    outcome.violations.append(
                        DQViolation(
                            target_table="bars_daily_raw",
                            rule_id="DQ3_LIMIT_BREACH",
                            severity="hard",
                            symbol=sym,
                            business_date=rec["trade_date"],
                            reason=dq3_reason,
                            payload=rec,
                        )
                    )
                    continue

        prev_close_by_sym[sym] = c
        outcome.accepted.append(rec)

    return outcome


# ---------------------------------------------------------------------------
# Gate 2: Adjustment Factor Non-Ex-Dividend Jump Detection
# ---------------------------------------------------------------------------


def validate_adjustment_factors_batch(
    rows: Iterable[dict[str, Any]],
    *,
    previous_factors: dict[str, tuple[str, float]] | None = None,
    known_ex_div_dates: set[tuple[str, str]] | None = None,
    jump_threshold_pct: float = 0.5,
) -> DQBatchOutcome:
    """Apply DQ2: reject >0.5% adj_factor jump on a non-ex-dividend date without corporate action match."""
    outcome = DQBatchOutcome()
    prev_map: dict[str, tuple[str, float]] = {}
    for k, v in (previous_factors or {}).items():
        try:
            prev_map[normalize_canonical_symbol(str(k))] = v
        except ValueError:
            prev_map[str(k)] = v
    known_ex: set[tuple[str, str]] = set()
    for ks, kd in known_ex_div_dates or set():
        try:
            known_ex.add((normalize_canonical_symbol(str(ks)), str(kd)[:10]))
        except ValueError:
            known_ex.add((str(ks), str(kd)[:10]))
    seen_pks: set[tuple[str, str]] = set()

    # Canonicalize symbols and dates FIRST, then sort chronologically per canonical symbol
    # so mixed inputs like '000001' and '000001.SZ' are grouped together cleanly.
    prepared: list[tuple[str, str, dict[str, Any]]] = []
    for raw in rows:
        rec = dict(raw)
        try:
            sym = normalize_canonical_symbol(str(rec.get("symbol") or ""))
            rec["symbol"] = sym
        except ValueError as exc:
            outcome.violations.append(
                DQViolation(
                    target_table="adjustment_factors",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=str(rec.get("symbol") or ""),
                    business_date=str(rec.get("trade_date") or ""),
                    reason=f"invalid_symbol:{exc}",
                    payload=rec,
                )
            )
            continue

        dt_obj = _parse_iso_date(rec.get("trade_date"))
        if dt_obj is None:
            outcome.violations.append(
                DQViolation(
                    target_table="adjustment_factors",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=sym,
                    business_date=str(rec.get("trade_date") or ""),
                    reason="invalid_trade_date",
                    payload=rec,
                )
            )
            continue
        dt_str = dt_obj.isoformat()
        rec["trade_date"] = dt_str
        prepared.append((sym, dt_str, rec))

    prepared.sort(key=lambda item: (item[0], item[1]))

    for sym, dt_str, rec in prepared:
        pk = (sym, dt_str)
        if pk in seen_pks:
            outcome.duplicate_pks += 1
            outcome.violations.append(
                DQViolation(
                    target_table="adjustment_factors",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=sym,
                    business_date=dt_str,
                    reason="duplicate_primary_key",
                    payload=rec,
                )
            )
            continue
        seen_pks.add(pk)

        fac = _to_float(rec.get("adj_factor"))
        cum = _to_float(rec.get("cum_factor"))
        check_val = cum if cum is not None else fac
        if fac is None or fac <= 0 or (cum is not None and cum <= 0):
            outcome.violations.append(
                DQViolation(
                    target_table="adjustment_factors",
                    rule_id="DQ2_ADJ_JUMP",
                    severity="hard",
                    symbol=sym,
                    business_date=dt_str,
                    reason=f"non_positive_adj_factor:adj={fac},cum={cum}",
                    payload=rec,
                )
            )
            continue

        split_raw = rec.get("split_ratio")
        split_val = _to_float(split_raw) if split_raw is not None else None
        div_raw = rec.get("div_cash_ps")
        div_val = _to_float(div_raw) if div_raw is not None else None
        bonus_raw = rec.get("bonus_share_ps")
        bonus_val = _to_float(bonus_raw) if bonus_raw is not None else None
        if (
            (split_raw is not None and (split_val is None or split_val <= 0))
            or (div_raw is not None and (div_val is None or div_val < 0))
            or (bonus_raw is not None and (bonus_val is None or bonus_val < 0))
        ):
            outcome.violations.append(
                DQViolation(
                    target_table="adjustment_factors",
                    rule_id="DQ2_ADJ_JUMP",
                    severity="hard",
                    symbol=sym,
                    business_date=dt_str,
                    reason=f"invalid_corporate_action_params:split={split_raw},div={div_raw},bonus={bonus_raw}",
                    payload=rec,
                )
            )
            continue

        ex_div_matched = (
            bool(rec.get("ex_div_date"))
            or pk in known_ex
            or (
                (div_val is not None and div_val > 0)
                or (bonus_val is not None and bonus_val > 0)
                or (split_val is not None and abs(split_val - 1.0) > 1e-9)
            )
        )

        prev = prev_map.get(sym)
        if prev is not None and check_val is not None:
            prev_dt, prev_val = prev
            if prev_val > 0 and dt_str > prev_dt:
                rel_change_pct = abs(check_val - prev_val) / prev_val * 100.0
                if rel_change_pct > jump_threshold_pct and not ex_div_matched:
                    outcome.violations.append(
                        DQViolation(
                            target_table="adjustment_factors",
                            rule_id="DQ2_ADJ_JUMP",
                            severity="hard",
                            symbol=sym,
                            business_date=dt_str,
                            reason=(
                                f"unmatched_adj_factor_jump:prev={prev_val:.6f}({prev_dt}),"
                                f"curr={check_val:.6f},delta={rel_change_pct:.2f}%>{jump_threshold_pct:.2f}%"
                            ),
                            payload=rec,
                        )
                    )
                    continue

        if check_val is not None:
            prev_map[sym] = (dt_str, check_val)
        outcome.accepted.append(rec)

    return outcome


# ---------------------------------------------------------------------------
# Gate 4: Financial Scale (>100x Yuan vs Wan-Yuan) & PIT Date Conservation
# ---------------------------------------------------------------------------


def validate_financials_pit_batch(
    rows: Iterable[dict[str, Any]],
    *,
    prior_magnitudes: dict[tuple[str, str], float] | None = None,
    scale_jump_ratio: float = 100.0,
    min_scale_baseline: float = 1e5,
    today: date | None = None,
) -> DQBatchOutcome:
    """Apply DQ4: PIT date conservation (`available_at >= business_date`, `<= today`) + >100x scale jump block."""
    outcome = DQBatchOutcome()
    ref_today = today or datetime.now(UTC).date()
    magnitudes: dict[tuple[str, str], float] = dict(prior_magnitudes or {})
    seen_pks: set[tuple[str, str, str, str, str]] = set()

    sorted_rows = sorted(
        (dict(r) for r in rows),
        key=lambda x: (
            str(x.get("symbol") or ""),
            str(x.get("business_date") or x.get("stat_date") or ""),
            str(x.get("available_at") or ""),
        ),
    )

    for rec in sorted_rows:
        try:
            sym = normalize_canonical_symbol(str(rec.get("symbol") or ""))
            rec["symbol"] = sym
        except ValueError as exc:
            outcome.violations.append(
                DQViolation(
                    target_table="financial_records_pit",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=str(rec.get("symbol") or ""),
                    business_date=str(rec.get("business_date") or rec.get("stat_date") or ""),
                    reason=f"invalid_symbol:{exc}",
                    payload=rec,
                )
            )
            continue

        biz_raw = rec.get("business_date") or rec.get("stat_date")
        avail_raw = rec.get("available_at")
        biz_d = _parse_iso_date(biz_raw)
        avail_d = _parse_iso_date(avail_raw)
        if biz_d is None or avail_d is None:
            outcome.violations.append(
                DQViolation(
                    target_table="financial_records_pit",
                    rule_id="DQ4_FIN_SCALE_PIT",
                    severity="hard",
                    symbol=sym,
                    business_date=str(biz_raw or ""),
                    reason=f"missing_pit_dates:business_date={biz_raw},available_at={avail_raw}",
                    payload=rec,
                )
            )
            continue

        # PIT basis check
        try:
            rec["pit_basis"] = validate_pit_basis(str(rec.get("pit_basis") or "official_release"))
        except ValueError as exc:
            outcome.violations.append(
                DQViolation(
                    target_table="financial_records_pit",
                    rule_id="DQ4_FIN_SCALE_PIT",
                    severity="hard",
                    symbol=sym,
                    business_date=biz_d.isoformat(),
                    reason=str(exc),
                    payload=rec,
                )
            )
            continue

        # PIT conservation: available_at <= today; and for regular statements available_at >= business_date
        # (earnings forecasts can be announced slightly before period end, so exempt report_type == 'forecast')
        report_type = str(rec.get("report_type") or "profit").strip().lower()
        if avail_d > ref_today:
            outcome.violations.append(
                DQViolation(
                    target_table="financial_records_pit",
                    rule_id="DQ4_FIN_SCALE_PIT",
                    severity="hard",
                    symbol=sym,
                    business_date=biz_d.isoformat(),
                    reason=f"future_available_at:{avail_d.isoformat()}>{ref_today.isoformat()}",
                    payload=rec,
                )
            )
            continue
        if report_type != "forecast" and avail_d < biz_d:
            outcome.violations.append(
                DQViolation(
                    target_table="financial_records_pit",
                    rule_id="DQ4_FIN_SCALE_PIT",
                    severity="hard",
                    symbol=sym,
                    business_date=biz_d.isoformat(),
                    reason=f"pit_lookahead_violation:available_at={avail_d.isoformat()}<business_date={biz_d.isoformat()}",
                    payload=rec,
                )
            )
            continue

        rec["business_date"] = biz_d.isoformat()
        rec["available_at"] = str(avail_raw).strip()
        metric_key = str(rec.get("metric_key") or "summary")
        rec["metric_key"] = metric_key

        pk = (sym, rec["business_date"], report_type, metric_key, rec["available_at"])
        if pk in seen_pks:
            outcome.duplicate_pks += 1
            outcome.violations.append(
                DQViolation(
                    target_table="financial_records_pit",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=sym,
                    business_date=rec["business_date"],
                    reason="duplicate_primary_key",
                    payload=rec,
                )
            )
            continue
        seen_pks.add(pk)

        # Scale jump check (>100x yuan vs wan-yuan mix-up) on major monetary scale fields
        scale_violation = False
        for field_name in ("net_profit", "revenue", "net_assets", "total_assets", "value_num"):
            if field_name == "value_num" and metric_key not in {
                "revenue",
                "operating_revenue",
                "net_profit",
                "net_assets",
                "total_assets",
                "total_equity",
            }:
                continue
            val = _to_float(rec.get(field_name))
            if val is None or abs(val) < 1e-6:
                continue
            mag = abs(val)
            mkey = (sym, f"{report_type}:{metric_key}:{field_name}")
            prev_mag = magnitudes.get(mkey)
            if prev_mag is not None and max(prev_mag, mag) >= min_scale_baseline:
                ratio = max(mag / prev_mag, prev_mag / mag)
                if ratio > scale_jump_ratio:
                    outcome.violations.append(
                        DQViolation(
                            target_table="financial_records_pit",
                            rule_id="DQ4_FIN_SCALE_PIT",
                            severity="hard",
                            symbol=sym,
                            business_date=rec["business_date"],
                            reason=(
                                f"financial_scale_jump_over_{scale_jump_ratio:.0f}x:"
                                f"field={field_name},prev={prev_mag:.2f},curr={mag:.2f},ratio={ratio:.1f}x"
                            ),
                            payload=rec,
                        )
                    )
                    scale_violation = True
                    break
            # Always retain finite non-zero baseline (even < min_scale_baseline) so a jump like 5e4 -> 5e8 (10,000x) cannot escape
            if mag >= 1.0:
                magnitudes[mkey] = mag

        if scale_violation:
            continue

        outcome.accepted.append(rec)

    return outcome


# ---------------------------------------------------------------------------
# Gate 5: Monthly Macro Official Publication Lag Guard
# ---------------------------------------------------------------------------


def validate_macro_series_pit_batch(
    rows: Iterable[dict[str, Any]],
    *,
    min_monthly_lag_day: int = 1,
    today: date | None = None,
) -> DQBatchOutcome:
    """Apply DQ5: Monthly macro series must have official next-month disclosure lag (`available_at >= next_month`)."""
    outcome = DQBatchOutcome()
    ref_today = today or datetime.now(UTC).date()
    seen_pks: set[tuple[str, str]] = set()

    for raw in rows:
        rec = dict(raw)
        sid = str(rec.get("series_id") or "").strip().upper()
        biz_d = _parse_iso_date(rec.get("business_date"))
        avail_d = _parse_iso_date(rec.get("available_at"))
        val = _to_float(rec.get("value"))

        if not sid or biz_d is None or avail_d is None or val is None:
            outcome.violations.append(
                DQViolation(
                    target_table="macro_series_pit",
                    rule_id="DQ5_MACRO_LAG",
                    severity="hard",
                    symbol=sid or None,
                    business_date=str(rec.get("business_date") or ""),
                    reason="missing_series_date_or_value",
                    payload=rec,
                )
            )
            continue

        try:
            rec["pit_basis"] = validate_pit_basis(str(rec.get("pit_basis") or "official_release"))
        except ValueError as exc:
            outcome.violations.append(
                DQViolation(
                    target_table="macro_series_pit",
                    rule_id="DQ5_MACRO_LAG",
                    severity="hard",
                    symbol=sid,
                    business_date=biz_d.isoformat(),
                    reason=str(exc),
                    payload=rec,
                )
            )
            continue

        if avail_d > ref_today:
            outcome.violations.append(
                DQViolation(
                    target_table="macro_series_pit",
                    rule_id="DQ5_MACRO_LAG",
                    severity="hard",
                    symbol=sid,
                    business_date=biz_d.isoformat(),
                    reason=f"future_macro_available_at:{avail_d.isoformat()}>{ref_today.isoformat()}",
                    payload=rec,
                )
            )
            continue

        if avail_d < biz_d:
            outcome.violations.append(
                DQViolation(
                    target_table="macro_series_pit",
                    rule_id="DQ5_MACRO_LAG",
                    severity="hard",
                    symbol=sid,
                    business_date=biz_d.isoformat(),
                    reason=f"macro_available_before_business_date:{avail_d.isoformat()}<{biz_d.isoformat()}",
                    payload=rec,
                )
            )
            continue

        freq = str(rec.get("frequency") or "").strip().lower()
        is_monthly = freq == "monthly" or sid.startswith(MONTHLY_LAG_SERIES_PREFIXES)
        if is_monthly:
            earliest_release = _next_month_first(biz_d)
            if min_monthly_lag_day > 1:
                earliest_release = date(
                    earliest_release.year,
                    earliest_release.month,
                    min(min_monthly_lag_day, 28),
                )
            # PMI is released on the last day of the reference month (official NBS schedule, >= day 28),
            # while CPI/PPI/M1/M2/TSF are released in the next month.
            if sid.startswith("CN_PMI"):
                min_allowed = date(biz_d.year, biz_d.month, 28)
                if avail_d < min_allowed:
                    outcome.violations.append(
                        DQViolation(
                            target_table="macro_series_pit",
                            rule_id="DQ5_MACRO_LAG",
                            severity="hard",
                            symbol=sid,
                            business_date=biz_d.isoformat(),
                            reason=f"monthly_pmi_lag_violated:avail={avail_d.isoformat()}<min={min_allowed.isoformat()}",
                            payload=rec,
                        )
                    )
                    continue
            elif avail_d < earliest_release:
                outcome.violations.append(
                    DQViolation(
                        target_table="macro_series_pit",
                        rule_id="DQ5_MACRO_LAG",
                        severity="hard",
                        symbol=sid,
                        business_date=biz_d.isoformat(),
                        reason=(
                            f"monthly_macro_lag_violated:series={sid},"
                            f"biz={biz_d.isoformat()},avail={avail_d.isoformat()}<{earliest_release.isoformat()}"
                        ),
                        payload=rec,
                    )
                )
                continue

        pk = (sid, biz_d.isoformat())
        if pk in seen_pks:
            outcome.duplicate_pks += 1
            outcome.violations.append(
                DQViolation(
                    target_table="macro_series_pit",
                    rule_id="DQ6_PK_CALENDAR",
                    severity="hard",
                    symbol=sid,
                    business_date=biz_d.isoformat(),
                    reason="duplicate_primary_key",
                    payload=rec,
                )
            )
            continue
        seen_pks.add(pk)
        rec["series_id"] = sid
        rec["business_date"] = biz_d.isoformat()
        rec["available_at"] = avail_d.isoformat()
        rec["release_lag_days"] = (avail_d - biz_d).days
        outcome.accepted.append(rec)

    return outcome


# ---------------------------------------------------------------------------
# Gate 6: Trading Calendar Gap Reconciliation into `sync_gaps`
# ---------------------------------------------------------------------------


def reconcile_calendar_gaps(
    conn: sqlite3.Connection,
    *,
    symbols: Sequence[str],
    start_date: str,
    end_date: str,
    dataset_key: str = "bars_daily_raw",
    market: str = "CN",
    suspended_dates: set[tuple[str, str]] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Compare actual `bars_daily_raw` dates against `trading_calendar` and log genuine gaps into `sync_gaps`.

    Suspended trading days (when explicitly confirmed via `suspended_dates`) are excluded from genuine gaps.
    Only days on or after each symbol's first observed bar date (listing floor) are checked.
    """
    cal_rows = conn.execute(
        """
        SELECT trade_date FROM trading_calendar
        WHERE market = ? AND is_trading_day = 1 AND trade_date >= ? AND trade_date <= ?
        ORDER BY trade_date ASC
        """,
        (market, start_date, end_date),
    ).fetchall()
    expected_days = [str(r[0]) for r in cal_rows]
    if not expected_days:
        return {"checked_symbols": 0, "expected_days": 0, "gaps_detected": 0, "gaps_by_symbol": {}}

    susp = suspended_dates or set()
    gaps_by_symbol: dict[str, list[str]] = {}
    total_gaps = 0

    for raw_sym in symbols:
        sym = normalize_canonical_symbol(raw_sym)
        first_row = conn.execute(
            "SELECT MIN(trade_date) FROM bars_daily_raw WHERE symbol = ?",
            (sym,),
        ).fetchone()
        first_seen = str(first_row[0]) if (first_row and first_row[0]) else start_date

        present_rows = conn.execute(
            """
            SELECT trade_date FROM bars_daily_raw
            WHERE symbol = ? AND trade_date >= ? AND trade_date <= ?
            """,
            (sym, start_date, end_date),
        ).fetchall()
        present = {str(r[0]) for r in present_rows}

        missing: list[str] = []
        for day in expected_days:
            if day < first_seen:
                continue
            if day in present:
                continue
            if (sym, day) in susp:
                continue
            missing.append(day)
            record_sync_gap(
                conn,
                dataset_key=dataset_key,
                symbol=sym,
                missing_date=day,
                reason="missing_trading_day",
                run_id=run_id,
                detail=f"calendar_reconcile:{start_date}..{end_date}",
            )
            total_gaps += 1

        if missing:
            gaps_by_symbol[sym] = missing

    return {
        "checked_symbols": len(symbols),
        "expected_days": len(expected_days),
        "gaps_detected": total_gaps,
        "gaps_by_symbol": gaps_by_symbol,
    }
