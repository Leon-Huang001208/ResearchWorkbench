"""Backfill official share-split adjustment factors for QDII ETFs in the PIT SQLite lake.

Targets:
- `513100.SH` (纳指ETF国泰): 2022-01-14 official 1-for-5 split (`split_ratio=5.0`)
- `513500.SH` (标普500ETF博时): 2022-03-30 official 1-for-2 split (`split_ratio=2.0`)
- `159941.SZ` (纳指ETF广发): 2022-07-05 official 1-for-4 split (`split_ratio=4.0`)

Factor contract (`qdii_official_split_v1`):
- Pure Python stdlib only (no `research_engine` or third-party imports).
- Piecewise-constant step rows matching `pit_cockpit_routes.py` Tier-1 (`_build_etf_tr_series`),
  `app/research_web/local_store/reader.py` (`_lake_dynamic_adjust_rows`), and
  `research_engine/ingest/lake_store.py` (`apply_dynamic_adjustment`):
  - Pre-split baseline anchor row at `earliest_bar_date`: `cum_factor = 1.0`,
    `adj_factor = 1.0 / total_split_ratio`, `available_at = earliest_bar_date`.
  - Split event row at `ex_div_date`: `cum_factor *= split_ratio`,
    `adj_factor = cum_factor / total_split_ratio` (reaching `1.0` on the final split),
    `available_at = ex_div_date`.
- WorkDisk APFS VolumeUUID guard (`2BC466D2-FD62-4395-86AC-45CFF653BC51`) and exclusive
  POSIX `fcntl.flock` on `<lake_root>/.lake.lock` whenever writing under `/Volumes/WorkDisk`.
- Built-in self-verification asserts `max(|adj_ret_1d|) < 0.20` and QFQ/HFQ return parity
  across the entire trading history of every target ETF before and after applying.
"""

from __future__ import annotations

try:
    import fcntl
except ImportError:  # pragma: no cover - native Windows
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

import argparse
import bisect
import errno
import json
import logging
import math
import os
import plistlib
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_LAKE_DB = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3")
WORKDISK_MOUNT = "/Volumes/WorkDisk"
EXPECTED_WORKDISK_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
DISKUTIL_BIN = "/usr/sbin/diskutil"

FACTOR_CONTRACT = "qdii_official_split_v1"
PIT_BASIS = "exchange_announcement"
SOURCE = "official_exchange_split"

DEFAULT_MAX_ADJ_RETURN = 0.20
RAW_JUMP_THRESHOLD = 0.20


@dataclass(frozen=True)
class OfficialSplitEvent:
    """Verified exchange-announced share split event."""

    ex_div_date: str
    split_ratio: float
    ratio_desc: str
    exchange: str
    etf_name: str
    announcement_ref: str


@dataclass(frozen=True)
class AdjustmentFactorRow:
    """Exact column payload for `adjustment_factors`."""

    symbol: str
    trade_date: str
    adj_factor: float
    cum_factor: float
    ex_div_date: str | None
    div_cash_ps: float | None
    bonus_share_ps: float | None
    split_ratio: float | None
    factor_contract: str
    available_at: str
    pit_basis: str
    source: str
    extra_json: str

    def to_sql_tuple(self) -> tuple[Any, ...]:
        return (
            self.symbol,
            self.trade_date,
            self.adj_factor,
            self.cum_factor,
            self.ex_div_date,
            self.div_cash_ps,
            self.bonus_share_ps,
            self.split_ratio,
            self.factor_contract,
            self.available_at,
            self.pit_basis,
            self.source,
            self.extra_json,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "trade_date": self.trade_date,
            "adj_factor": self.adj_factor,
            "cum_factor": self.cum_factor,
            "ex_div_date": self.ex_div_date,
            "div_cash_ps": self.div_cash_ps,
            "bonus_share_ps": self.bonus_share_ps,
            "split_ratio": self.split_ratio,
            "factor_contract": self.factor_contract,
            "available_at": self.available_at,
            "pit_basis": self.pit_basis,
            "source": self.source,
            "extra_json": self.extra_json,
        }


QDII_OFFICIAL_SPLITS: dict[str, tuple[OfficialSplitEvent, ...]] = {
    "513100.SH": (
        OfficialSplitEvent(
            ex_div_date="2022-01-14",
            split_ratio=5.0,
            ratio_desc="1-for-5",
            exchange="SSE",
            etf_name="纳指ETF国泰",
            announcement_ref=(
                "SSE official share split 1:5 (announced 2022-01-10, "
                "suspended 2022-01-13, ex-split trading resumed 2022-01-14)"
            ),
        ),
    ),
    "513500.SH": (
        OfficialSplitEvent(
            ex_div_date="2022-03-30",
            split_ratio=2.0,
            ratio_desc="1-for-2",
            exchange="SSE",
            etf_name="标普500ETF博时",
            announcement_ref=(
                "SSE official share split 1:2 (announced 2022-03-25, "
                "suspended 2022-03-29, ex-split trading resumed 2022-03-30)"
            ),
        ),
    ),
    "159941.SZ": (
        OfficialSplitEvent(
            ex_div_date="2022-07-05",
            split_ratio=4.0,
            ratio_desc="1-for-4",
            exchange="SZSE",
            etf_name="纳指ETF广发",
            announcement_ref=(
                "SZSE official share split 1:4 (announced 2022-06-30, " "ex-split date 2022-07-05)"
            ),
        ),
    ),
}


def resolve_lake_root(db_path: Path) -> Path:
    """Resolve `<lake_root>` containing `.lake.lock` for a given SQLite DB path."""
    parent = db_path.parent
    if parent.name == "lake" and parent.parent != parent:
        return parent.parent
    return parent


def _is_under_workdisk(target: Path) -> bool:
    raw_str = str(target)
    try:
        resolved_str = str(target.resolve())
    except OSError:
        resolved_str = raw_str
    return any(
        candidate == WORKDISK_MOUNT or candidate.startswith(f"{WORKDISK_MOUNT}/")
        for candidate in (raw_str, resolved_str)
    )


def verify_workdisk_identity_if_needed(target: Path) -> dict[str, Any]:
    """Verify APFS VolumeUUID whenever writing under `/Volumes/WorkDisk`."""
    if not _is_under_workdisk(target):
        return {
            "workdisk_checked": False,
            "verified": True,
            "target": str(target),
        }

    mount_path = Path(WORKDISK_MOUNT)
    if not mount_path.exists():
        raise RuntimeError(f"workdisk_unmounted:{WORKDISK_MOUNT}")

    cmd = [
        DISKUTIL_BIN if Path(DISKUTIL_BIN).exists() else "diskutil",
        "info",
        "-plist",
        WORKDISK_MOUNT,
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=5,
            check=True,
        )
        info = plistlib.loads(proc.stdout)
        vol_uuid = str(info.get("VolumeUUID") or "").strip().upper()
        fs_type = str(info.get("FilesystemType") or "").strip().lower()
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException, ValueError) as exc:
        log.error("qdii_backfill_workdisk_probe_failed error_type=%s", type(exc).__name__)
        raise RuntimeError(f"workdisk_identity_unverified:{type(exc).__name__}") from exc

    if vol_uuid != EXPECTED_WORKDISK_UUID:
        log.error(
            "qdii_backfill_workdisk_uuid_mismatch got=%s expected=%s",
            vol_uuid,
            EXPECTED_WORKDISK_UUID,
        )
        raise RuntimeError(
            f"workdisk_identity_mismatch:got={vol_uuid},expected={EXPECTED_WORKDISK_UUID}"
        )
    if fs_type and fs_type != "apfs":
        raise RuntimeError(f"workdisk_unexpected_fs:got={fs_type}")

    return {
        "workdisk_checked": True,
        "verified": True,
        "volume_uuid": vol_uuid,
        "filesystem": fs_type or "apfs",
        "target": str(target),
    }


@contextmanager
def lake_write_lock(db_path: Path, *, timeout_seconds: float = 30.0) -> Iterator[Path]:
    """Acquire exclusive POSIX `fcntl.flock` on `<lake_root>/.lake.lock` with WorkDisk UUID guard."""
    verify_workdisk_identity_if_needed(db_path)
    lake_root = resolve_lake_root(db_path)
    lock_dir = lake_root if lake_root.is_dir() else db_path.parent
    lock_path = lock_dir / ".lake.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.is_symlink():
        raise RuntimeError(f"lake_lock_symlink_forbidden:{lock_path}")

    open_flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(str(lock_path), open_flags, 0o600)
    locked = False
    try:
        if fcntl is not None:
            deadline = time.monotonic() + max(0.0, float(timeout_seconds))
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"lake_lock_timeout:{lock_path}") from None
                    time.sleep(0.05)
        elif msvcrt is not None:  # pragma: no cover - native Windows
            deadline = time.monotonic() + max(0.0, float(timeout_seconds))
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
                        raise RuntimeError(f"lake_lock_unavailable:{lock_path}") from exc
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"lake_lock_timeout:{lock_path}") from None
                    time.sleep(0.02)
        else:  # pragma: no cover
            raise RuntimeError(f"lake_lock_unavailable:{lock_path}")
        yield lock_path
    finally:
        try:
            if locked:
                if fcntl is not None:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                elif msvcrt is not None:  # pragma: no cover - native Windows
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)


def _open_ro(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    return conn


def _open_rw(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def _fetch_etf_bars(conn: sqlite3.Connection, symbol: str) -> list[tuple[str, float]]:
    rows = conn.execute(
        """
        SELECT trade_date, close
        FROM bars_daily_raw
        WHERE symbol = ? AND +asset_type = 'etf'
        ORDER BY trade_date ASC
        """,
        (symbol,),
    ).fetchall()
    bars: list[tuple[str, float]] = []
    for row in rows:
        raw_close = row["close"]
        if raw_close is None:
            continue
        px = float(raw_close)
        if math.isfinite(px) and px > 0.0:
            bars.append((str(row["trade_date"]), px))
    return bars


def build_factor_rows_for_symbol(
    symbol: str,
    bars: Sequence[tuple[str, float]],
    splits: Sequence[OfficialSplitEvent],
) -> list[AdjustmentFactorRow]:
    """Build piecewise-constant pre-split anchor and split-event rows for `adjustment_factors`."""
    if len(bars) < 2:
        raise ValueError(f"insufficient_bars:{symbol}:count={len(bars)}")
    if not splits:
        raise ValueError(f"missing_official_splits:{symbol}")

    ordered_splits = sorted(splits, key=lambda ev: ev.ex_div_date)
    earliest_bar_date = bars[0][0]
    latest_bar_date = bars[-1][0]

    total_split_ratio = 1.0
    for ev in ordered_splits:
        if not math.isfinite(ev.split_ratio) or ev.split_ratio <= 0.0:
            raise ValueError(f"invalid_split_ratio:{symbol}:{ev.split_ratio}")
        if ev.ex_div_date <= earliest_bar_date:
            raise ValueError(
                f"split_before_or_on_first_bar:{symbol}:split={ev.ex_div_date}:first={earliest_bar_date}"
            )
        if ev.ex_div_date > latest_bar_date:
            raise ValueError(
                f"split_after_last_bar:{symbol}:split={ev.ex_div_date}:last={latest_bar_date}"
            )
        total_split_ratio *= ev.split_ratio

    etf_name = ordered_splits[0].etf_name
    rows: list[AdjustmentFactorRow] = [
        AdjustmentFactorRow(
            symbol=symbol,
            trade_date=earliest_bar_date,
            adj_factor=1.0 / total_split_ratio,
            cum_factor=1.0,
            ex_div_date=None,
            div_cash_ps=None,
            bonus_share_ps=None,
            split_ratio=None,
            factor_contract=FACTOR_CONTRACT,
            available_at=earliest_bar_date,
            pit_basis=PIT_BASIS,
            source=SOURCE,
            extra_json=json.dumps(
                {
                    "event": "pre_split_anchor",
                    "etf_name": etf_name,
                    "first_bar_date": earliest_bar_date,
                    "total_split_ratio": total_split_ratio,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
        )
    ]

    running_cum = 1.0
    for ev in ordered_splits:
        running_cum *= ev.split_ratio
        adj_factor = running_cum / total_split_ratio
        rows.append(
            AdjustmentFactorRow(
                symbol=symbol,
                trade_date=ev.ex_div_date,
                adj_factor=adj_factor,
                cum_factor=running_cum,
                ex_div_date=ev.ex_div_date,
                div_cash_ps=None,
                bonus_share_ps=None,
                split_ratio=ev.split_ratio,
                factor_contract=FACTOR_CONTRACT,
                available_at=ev.ex_div_date,
                pit_basis=PIT_BASIS,
                source=SOURCE,
                extra_json=json.dumps(
                    {
                        "event": "share_split",
                        "etf_name": ev.etf_name,
                        "exchange": ev.exchange,
                        "ratio_desc": ev.ratio_desc,
                        "announcement_ref": ev.announcement_ref,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ),
            )
        )

    return rows


def compute_dynamic_adjusted_closes(
    bars: Sequence[tuple[str, float]],
    factors: Sequence[tuple[str, float, float]],
    *,
    mode: str = "qfq",
) -> list[float]:
    """Mirror `pit_cockpit_routes.py` Tier-1 and `local_store/reader.py` step lookup exactly."""
    if not bars:
        return []
    if not factors:
        return [px for _, px in bars]

    ordered_factors = sorted(factors, key=lambda item: item[0])
    f_dates = [f[0] for f in ordered_factors]
    f_adj = [f[1] for f in ordered_factors]
    f_cum = [f[2] for f in ordered_factors]

    step_adj: list[float] = []
    step_cum: list[float] = []
    for dt, _ in bars:
        pos = max(0, bisect.bisect_right(f_dates, dt) - 1)
        step_adj.append(f_adj[pos])
        step_cum.append(f_cum[pos])

    if mode == "hfq":
        mults = step_cum
    elif mode == "qfq":
        has_non_unit_tail = bool(step_adj and abs(step_adj[-1] - 1.0) > 1e-9)
        if has_non_unit_tail:
            mults = step_adj
        else:
            tail_cum = step_cum[-1] or 1.0
            mults = [c / tail_cum for c in step_cum]
    else:
        raise ValueError(f"unsupported_adjust_mode:{mode}")

    return [px * m for (_, px), m in zip(bars, mults, strict=True)]


def verify_symbol_adjusted_returns(
    symbol: str,
    bars: Sequence[tuple[str, float]],
    factors: Sequence[tuple[str, float, float]],
    splits: Sequence[OfficialSplitEvent],
    *,
    max_allowed_adj_return: float = DEFAULT_MAX_ADJ_RETURN,
) -> dict[str, Any]:
    """Verify full-history 1-day adjusted returns and split-day continuity for a symbol."""
    if len(bars) < 2:
        raise ValueError(f"insufficient_bars_for_verification:{symbol}")

    qfq_closes = compute_dynamic_adjusted_closes(bars, factors, mode="qfq")
    hfq_closes = compute_dynamic_adjusted_closes(bars, factors, mode="hfq")

    split_dates = {ev.ex_div_date: ev for ev in splits}
    raw_jumps: list[dict[str, Any]] = []
    split_day_checks: list[dict[str, Any]] = []

    max_abs_raw = 0.0
    max_raw_info: dict[str, Any] | None = None
    max_abs_adj = 0.0
    max_adj_info: dict[str, Any] | None = None
    max_qfq_hfq_diff = 0.0

    for idx in range(1, len(bars)):
        prev_dt, prev_raw = bars[idx - 1]
        cur_dt, cur_raw = bars[idx]
        raw_ret = cur_raw / prev_raw - 1.0
        qfq_ret = qfq_closes[idx] / qfq_closes[idx - 1] - 1.0
        hfq_ret = hfq_closes[idx] / hfq_closes[idx - 1] - 1.0
        parity_diff = abs(qfq_ret - hfq_ret)
        max_qfq_hfq_diff = max(max_qfq_hfq_diff, parity_diff)

        if abs(raw_ret) > max_abs_raw:
            max_abs_raw = abs(raw_ret)
            max_raw_info = {
                "prev_date": prev_dt,
                "trade_date": cur_dt,
                "raw_ret_1d": round(raw_ret, 6),
                "raw_ret_1d_pct": round(raw_ret * 100.0, 2),
            }

        if abs(qfq_ret) > max_abs_adj:
            max_abs_adj = abs(qfq_ret)
            max_adj_info = {
                "prev_date": prev_dt,
                "trade_date": cur_dt,
                "adj_ret_1d": round(qfq_ret, 6),
                "adj_ret_1d_pct": round(qfq_ret * 100.0, 2),
            }

        if abs(raw_ret) > RAW_JUMP_THRESHOLD:
            raw_jumps.append(
                {
                    "prev_date": prev_dt,
                    "trade_date": cur_dt,
                    "prev_close": prev_raw,
                    "close": cur_raw,
                    "raw_ret_1d": round(raw_ret, 6),
                    "raw_ret_1d_pct": round(raw_ret * 100.0, 2),
                    "adj_ret_1d": round(qfq_ret, 6),
                    "adj_ret_1d_pct": round(qfq_ret * 100.0, 2),
                }
            )

        if cur_dt in split_dates:
            ev = split_dates[cur_dt]
            split_day_checks.append(
                {
                    "ex_div_date": cur_dt,
                    "prev_date": prev_dt,
                    "split_ratio": ev.split_ratio,
                    "ratio_desc": ev.ratio_desc,
                    "prev_raw_close": prev_raw,
                    "split_raw_close": cur_raw,
                    "prev_qfq_close": round(qfq_closes[idx - 1], 6),
                    "split_qfq_close": round(qfq_closes[idx], 6),
                    "raw_ret_1d": round(raw_ret, 6),
                    "raw_ret_1d_pct": round(raw_ret * 100.0, 2),
                    "adj_ret_1d": round(qfq_ret, 6),
                    "adj_ret_1d_pct": round(qfq_ret * 100.0, 2),
                }
            )

    passed = (
        max_abs_adj < max_allowed_adj_return
        and max_qfq_hfq_diff < 1e-12
        and len(split_day_checks) == len(splits)
    )
    return {
        "symbol": symbol,
        "bar_count": len(bars),
        "first_bar_date": bars[0][0],
        "last_bar_date": bars[-1][0],
        "raw_jumps_over_20pct": raw_jumps,
        "split_day_checks": split_day_checks,
        "max_abs_raw_ret_1d": round(max_abs_raw, 6),
        "max_abs_raw_ret_info": max_raw_info,
        "max_abs_adj_ret_1d": round(max_abs_adj, 6),
        "max_abs_adj_ret_pct": round(max_abs_adj * 100.0, 2),
        "max_abs_adj_ret_info": max_adj_info,
        "qfq_hfq_max_diff": max_qfq_hfq_diff,
        "threshold": max_allowed_adj_return,
        "passed": passed,
    }


def _upsert_factor_rows(
    conn: sqlite3.Connection,
    rows: Sequence[AdjustmentFactorRow],
) -> int:
    by_symbol: dict[str, set[str]] = {}
    for row in rows:
        by_symbol.setdefault(row.symbol, set()).add(row.trade_date)

    for sym, keep_dates in by_symbol.items():
        placeholders = ", ".join("?" for _ in keep_dates)
        conn.execute(
            f"""
            DELETE FROM adjustment_factors
            WHERE symbol = ?
              AND factor_contract = ?
              AND trade_date NOT IN ({placeholders})
            """,
            (sym, FACTOR_CONTRACT, *sorted(keep_dates)),
        )

    conn.executemany(
        """
        INSERT OR REPLACE INTO adjustment_factors (
            symbol, trade_date, adj_factor, cum_factor,
            ex_div_date, div_cash_ps, bonus_share_ps, split_ratio,
            factor_contract, available_at, pit_basis, source, extra_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [row.to_sql_tuple() for row in rows],
    )
    return len(rows)


def _read_persisted_factors(
    conn: sqlite3.Connection,
    symbol: str,
) -> list[tuple[str, float, float]]:
    rows = conn.execute(
        """
        SELECT trade_date, adj_factor, cum_factor
        FROM adjustment_factors
        WHERE symbol = ?
        ORDER BY trade_date ASC
        """,
        (symbol,),
    ).fetchall()
    return [(str(r["trade_date"]), float(r["adj_factor"]), float(r["cum_factor"])) for r in rows]


def run_backfill(
    *,
    db_path: Path = DEFAULT_LAKE_DB,
    apply: bool = False,
    symbols: Sequence[str] | None = None,
    max_allowed_adj_return: float = DEFAULT_MAX_ADJ_RETURN,
) -> dict[str, Any]:
    """Compute, self-verify, and optionally apply QDII ETF split adjustment factors."""
    if not db_path.is_file():
        raise FileNotFoundError(f"pit_lake_db_not_found:{db_path}")

    target_symbols = list(symbols) if symbols else list(QDII_OFFICIAL_SPLITS.keys())
    unknown = [s for s in target_symbols if s not in QDII_OFFICIAL_SPLITS]
    if unknown:
        raise ValueError(f"unsupported_qdii_symbols:{','.join(unknown)}")

    planned_rows: list[AdjustmentFactorRow] = []
    bars_by_symbol: dict[str, list[tuple[str, float]]] = {}
    pre_verifications: dict[str, dict[str, Any]] = {}
    existing_counts: dict[str, int] = {}

    with _open_ro(db_path) as ro_conn:
        tbl_check = ro_conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'adjustment_factors'"
        ).fetchone()
        if tbl_check is None:
            raise RuntimeError("missing_table:adjustment_factors")

        for sym in target_symbols:
            bars = _fetch_etf_bars(ro_conn, sym)
            bars_by_symbol[sym] = bars
            splits = QDII_OFFICIAL_SPLITS[sym]
            sym_rows = build_factor_rows_for_symbol(sym, bars, splits)
            planned_rows.extend(sym_rows)

            existing_cnt = int(
                ro_conn.execute(
                    "SELECT COUNT(*) FROM adjustment_factors WHERE symbol = ?",
                    (sym,),
                ).fetchone()[0]
            )
            existing_counts[sym] = existing_cnt

            factors_tuple = [(r.trade_date, r.adj_factor, r.cum_factor) for r in sym_rows]
            pre_verifications[sym] = verify_symbol_adjusted_returns(
                sym,
                bars,
                factors_tuple,
                splits,
                max_allowed_adj_return=max_allowed_adj_return,
            )

    all_pre_passed = all(v["passed"] for v in pre_verifications.values())
    if not all_pre_passed:
        log.error("qdii_backfill_pre_verification_failed")
        return {
            "mode": "apply" if apply else "dry_run",
            "applied": False,
            "verified": False,
            "db_path": str(db_path),
            "factor_contract": FACTOR_CONTRACT,
            "pit_basis": PIT_BASIS,
            "source": SOURCE,
            "symbols": target_symbols,
            "existing_factor_rows": existing_counts,
            "planned_row_count": len(planned_rows),
            "planned_rows": [r.to_dict() for r in planned_rows],
            "verifications": pre_verifications,
        }

    if not apply:
        return {
            "mode": "dry_run",
            "applied": False,
            "verified": True,
            "db_path": str(db_path),
            "factor_contract": FACTOR_CONTRACT,
            "pit_basis": PIT_BASIS,
            "source": SOURCE,
            "symbols": target_symbols,
            "existing_factor_rows": existing_counts,
            "planned_row_count": len(planned_rows),
            "planned_rows": [r.to_dict() for r in planned_rows],
            "verifications": pre_verifications,
        }

    workdisk_info: dict[str, Any] = {}
    post_verifications: dict[str, dict[str, Any]] = {}
    written_rows = 0
    with lake_write_lock(db_path) as lock_path:
        workdisk_info = verify_workdisk_identity_if_needed(db_path)
        workdisk_info["lock_path"] = str(lock_path)
        with _open_rw(db_path) as rw_conn:
            with rw_conn:
                written_rows = _upsert_factor_rows(rw_conn, planned_rows)
            for sym in target_symbols:
                persisted = _read_persisted_factors(rw_conn, sym)
                post_verifications[sym] = verify_symbol_adjusted_returns(
                    sym,
                    bars_by_symbol[sym],
                    persisted,
                    QDII_OFFICIAL_SPLITS[sym],
                    max_allowed_adj_return=max_allowed_adj_return,
                )

    all_post_passed = all(v["passed"] for v in post_verifications.values())
    if not all_post_passed:
        raise RuntimeError("qdii_backfill_post_verification_failed")

    log.info(
        "qdii_backfill_applied db=%s symbols=%s rows=%d",
        db_path,
        ",".join(target_symbols),
        written_rows,
    )
    return {
        "mode": "apply",
        "applied": True,
        "verified": True,
        "db_path": str(db_path),
        "workdisk_guard": workdisk_info,
        "factor_contract": FACTOR_CONTRACT,
        "pit_basis": PIT_BASIS,
        "source": SOURCE,
        "symbols": target_symbols,
        "existing_factor_rows": existing_counts,
        "written_row_count": written_rows,
        "planned_rows": [r.to_dict() for r in planned_rows],
        "verifications": post_verifications,
    }


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Backfill official 2022 share-split adjustment factors for QDII ETFs "
            "(513100.SH, 513500.SH, 159941.SZ) into the PIT SQLite lake."
        )
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_LAKE_DB,
        help=f"Path to research.sqlite3 (default: {DEFAULT_LAKE_DB})",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        help="Read-only plan and self-verification without modifying the database (default).",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Acquire WorkDisk UUID + .lake.lock guard, upsert rows, and post-verify.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output machine-readable JSON summary.",
    )
    parser.add_argument(
        "--symbols",
        default="",
        help="Optional comma-separated subset of symbols (default: 513100.SH,513500.SH,159941.SZ).",
    )
    parser.add_argument(
        "--max-adj-return",
        type=float,
        default=DEFAULT_MAX_ADJ_RETURN,
        help="Maximum allowed |adj_ret_1d| threshold for self-verification (default: 0.20).",
    )
    return parser.parse_args(argv)


def _format_human_summary(report: dict[str, Any]) -> str:
    lines = [
        (
            f"QDII ETF Adjustment Backfill [{report['mode']}] "
            f"applied={report['applied']} verified={report['verified']}"
        ),
        f"DB: {report['db_path']}",
        f"Contract: {report['factor_contract']} | pit_basis={report['pit_basis']} | source={report['source']}",
    ]
    for sym, ver in report["verifications"].items():
        splits = ", ".join(
            f"{s['ex_div_date']} ({s['ratio_desc']}: raw {s['raw_ret_1d_pct']:+.2f}% -> adj {s['adj_ret_1d_pct']:+.2f}%)"
            for s in ver["split_day_checks"]
        )
        lines.append(
            f"  - {sym}: bars={ver['bar_count']} ({ver['first_bar_date']}..{ver['last_bar_date']}) | "
            f"{splits} | max|adj_ret_1d|={ver['max_abs_adj_ret_pct']:.2f}% | passed={ver['passed']}"
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _parse_args(argv)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()] or None
    try:
        report = run_backfill(
            db_path=args.db,
            apply=bool(args.apply),
            symbols=symbols,
            max_allowed_adj_return=float(args.max_adj_return),
        )
    except Exception as exc:  # noqa: BLE001
        log.error("qdii_backfill_failed error=%s", exc)
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        else:
            print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_format_human_summary(report))
    return 0 if report.get("verified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
