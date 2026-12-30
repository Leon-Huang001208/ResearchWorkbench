"""Explicit operator CLI for RSI persistent SQLite monthly facts & account bindings.

Usage examples:
  python scripts/rsi_monthly_ingest.py ingest-csv --store-root /tmp/rwb --csv data.csv \
      --market HSSCSOY --source-id hsscsoy_csv --source-origin hsscsoy_monthly.csv \
      --date-col date --field-map pb=pb_lf,volatility=tri_vol60d_pct \
      --provenance-mode historical_vintage --vintage-grade post_hoc_export_unverified --json

  python scripts/rsi_monthly_ingest.py ingest-hsscsoy-raw --store-root /tmp/rwb \
      --raw-dir /Volumes/WorkDisk/Data/RWB/hsscsoy-timing/20261223/raw --json

  python scripts/rsi_monthly_ingest.py grant-binding --store-root /tmp/rwb \
      --owner alice --market H00922.CSI --role original --source-id hsscsoy_raw \
      --fields pb,volatility --provenance-mode historical_vintage --json

  python scripts/rsi_monthly_ingest.py revoke-binding --store-root /tmp/rwb \
      --owner alice --market H00922.CSI --role original --json

  python scripts/rsi_monthly_ingest.py status --store-root /tmp/rwb --json

Never auto-runs on server startup, never mutates WorkDisk or prod 8088, and never
spoofs `ingested_at` / `recorded_at`.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import hashlib
import json
import math
import plistlib
import sqlite3
import subprocess
import sys
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.research_web.datahub.rsi_monthly_store import (
    RsiMonthlyStore,
    calendar_month_end,
)
from app.research_web.market_store import MarketStoreError

DEFAULT_WORKDISK_LAKE_DB = Path(
    "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3"
)
WORKDISK_MOUNT = "/Volumes/WorkDisk"
EXPECTED_WORKDISK_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
DISKUTIL_BIN = "/usr/sbin/diskutil"


def _parse_date(raw: str) -> date:
    clean = raw.strip()
    if len(clean) == 8 and clean.isdigit():
        return date(int(clean[:4]), int(clean[4:6]), int(clean[6:8]))
    return date.fromisoformat(clean[:10])


def _parse_float(raw: Any) -> float | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    val = float(text)
    if not math.isfinite(val):
        return None
    return val


def _parse_field_map(spec: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for item in spec.split(","):
        piece = item.strip()
        if not piece:
            continue
        if "=" not in piece:
            raise ValueError(f"invalid_field_map_entry:{piece}")
        target, column = (part.strip() for part in piece.split("=", 1))
        if not target or not column:
            raise ValueError(f"invalid_field_map_entry:{piece}")
        mapping[target] = column
    if not mapping:
        raise ValueError("empty_field_map")
    return mapping


def _close_utc(observed: date, close_hour_utc: int) -> datetime:
    if not 0 <= close_hour_utc <= 23:
        raise ValueError("invalid_close_hour_utc")
    return datetime.combine(observed, time(close_hour_utc, 0, 0), UTC)


def _ingest_csv(args: argparse.Namespace) -> dict[str, Any]:
    csv_path = Path(args.csv).resolve()
    if not csv_path.is_file():
        raise FileNotFoundError(f"csv_not_found:{csv_path}")
    field_map = _parse_field_map(args.field_map)
    raw_bytes = csv_path.read_bytes()
    rows = list(csv.DictReader(raw_bytes.decode("utf-8-sig").splitlines()))
    observations: list[dict[str, Any]] = []
    for row in rows:
        raw_date = (row.get(args.date_col) or "").strip()
        if not raw_date:
            continue
        obs_date = _parse_date(raw_date)
        period = obs_date.isoformat()[:7]
        if args.start_month and period < args.start_month:
            continue
        if args.end_month and period > args.end_month:
            continue
        values: dict[str, float | None] = {}
        for target_field, col_name in field_map.items():
            values[target_field] = _parse_float(row.get(col_name))
        if not any(v is not None for v in values.values()):
            continue
        observations.append(
            {
                "period": period,
                "observed_trading_date": obs_date,
                "available_at": _close_utc(obs_date, args.close_hour_utc),
                "values": values,
            }
        )
    store = RsiMonthlyStore(Path(args.store_root))
    is_post_hoc = args.vintage_grade == "post_hoc_export_unverified"
    return store.ingest_monthly_observations(
        market=args.market,
        source_id=args.source_id,
        source_origin=args.source_origin or csv_path.name,
        observations=observations,
        provenance_mode=args.provenance_mode,
        vintage_grade=args.vintage_grade,
        source_version=args.source_version,
        post_hoc_export_unverified=is_post_hoc,
        post_hoc_acknowledged=bool(args.acknowledge_post_hoc),
        acknowledgement_reason=args.ack_reason or "",
        raw_payload=raw_bytes,
        market_code=args.market_code,
    )


def _ingest_hsscsoy_raw(args: argparse.Namespace) -> dict[str, Any]:
    raw_dir = Path(args.raw_dir).resolve()
    val_path = raw_dir / "csi000922valuation.json"
    idx_path = raw_dir / "csih00922.json"
    if not val_path.is_file() or not idx_path.is_file():
        raise FileNotFoundError(f"hsscsoy_raw_files_missing:{val_path.name},{idx_path.name}")
    val_bytes = val_path.read_bytes()
    idx_bytes = idx_path.read_bytes()
    val_rows = json.loads(val_bytes.decode("utf-8"))
    idx_rows = json.loads(idx_bytes.decode("utf-8"))

    # Daily valuation map: YYYYMMDD -> pb_lf
    pb_by_day: dict[str, float] = {}
    for row in val_rows:
        d_raw = str(row.get("TRADE_DATE") or "").strip()
        pb_val = _parse_float(row.get("PB_LF"))
        if d_raw and pb_val is not None:
            pb_by_day[d_raw] = pb_val

    # Daily TRI close series sorted chronologically (exchange trading days).
    closes: list[tuple[date, str, float]] = []
    for row in idx_rows:
        d_raw = str(row.get("TRADE_DATE") or "").strip()
        close_val = _parse_float(row.get("CLOSE"))
        if d_raw and close_val is not None and close_val > 0:
            closes.append((_parse_date(d_raw), d_raw, close_val))
    closes.sort(key=lambda item: item[0])

    # Compute 60-trading-day sample std (ddof=1) of daily percentage returns.
    vol60_by_day: dict[str, float] = {}
    daily_rets: list[tuple[str, float]] = []
    for i in range(1, len(closes)):
        _, d_raw, c_cur = closes[i]
        c_prev = closes[i - 1][2]
        daily_rets.append((d_raw, (c_cur / c_prev - 1.0) * 100.0))
    for i in range(59, len(daily_rets)):
        window = [ret for _, ret in daily_rets[i - 59 : i + 1]]
        mean = sum(window) / len(window)
        std_ddof1 = math.sqrt(sum((x - mean) ** 2 for x in window) / (len(window) - 1))
        vol60_by_day[daily_rets[i][0]] = std_ddof1

    # Select last trading day of each calendar month.
    last_day_by_month: dict[str, tuple[date, str]] = {}
    for obs_date, d_raw, _ in closes:
        period = obs_date.isoformat()[:7]
        prev = last_day_by_month.get(period)
        if prev is None or obs_date > prev[0]:
            last_day_by_month[period] = (obs_date, d_raw)

    # By default skip an incomplete final calendar month unless --include-incomplete-last-month.
    latest_date = closes[-1][0] if closes else None
    observations: list[dict[str, Any]] = []
    for period in sorted(last_day_by_month):
        obs_date, d_raw = last_day_by_month[period]
        if (
            not args.include_incomplete_last_month
            and latest_date is not None
            and period == latest_date.isoformat()[:7]
            and obs_date < calendar_month_end(period)
            and (calendar_month_end(period) - obs_date).days > 4
        ):
            continue
        if args.start_month and period < args.start_month:
            continue
        if args.end_month and period > args.end_month:
            continue
        pb_val = pb_by_day.get(d_raw)
        vol_val = vol60_by_day.get(d_raw)
        if pb_val is None and vol_val is None:
            continue
        observations.append(
            {
                "period": period,
                "observed_trading_date": obs_date,
                "available_at": _close_utc(obs_date, args.close_hour_utc),
                "values": {"pb": pb_val, "volatility": vol_val},
            }
        )

    combined_raw = json.dumps(
        {
            "csi000922valuation_sha256": __import__("hashlib").sha256(val_bytes).hexdigest(),
            "csih00922_sha256": __import__("hashlib").sha256(idx_bytes).hexdigest(),
            "source_dir": str(raw_dir.name),
            "period_count": len(observations),
        },
        sort_keys=True,
    ).encode("utf-8")

    store = RsiMonthlyStore(Path(args.store_root))
    is_post_hoc = args.vintage_grade == "post_hoc_export_unverified"
    return store.ingest_monthly_observations(
        market=args.market,
        source_id=args.source_id,
        source_origin=args.source_origin,
        observations=observations,
        provenance_mode="historical_vintage",
        vintage_grade=args.vintage_grade,
        source_version=args.source_version,
        post_hoc_export_unverified=is_post_hoc,
        post_hoc_acknowledged=bool(args.acknowledge_post_hoc),
        acknowledgement_reason=args.ack_reason or "",
        raw_payload=combined_raw,
        market_code="CN",
    )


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


def _verify_workdisk_apfs_uuid_if_needed(target: Path) -> dict[str, Any]:
    """Verify WorkDisk APFS VolumeUUID whenever reading under `/Volumes/WorkDisk`."""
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
        proc = subprocess.run(cmd, capture_output=True, timeout=5, check=True)
        info = plistlib.loads(proc.stdout)
        vol_uuid = str(info.get("VolumeUUID") or "").strip().upper()
        fs_type = str(info.get("FilesystemType") or "").strip().lower()
    except (OSError, subprocess.SubprocessError, plistlib.InvalidFileException, ValueError) as exc:
        raise RuntimeError(f"workdisk_identity_unverified:{type(exc).__name__}") from exc

    if vol_uuid != EXPECTED_WORKDISK_UUID:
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


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (name,),
    ).fetchone()
    return row is not None


def _is_incomplete_final_month(
    period: str, obs_date: date, latest_date: date | None, include_incomplete: bool
) -> bool:
    return bool(
        not include_incomplete
        and latest_date is not None
        and period == latest_date.isoformat()[:7]
        and obs_date < calendar_month_end(period)
        and (calendar_month_end(period) - obs_date).days > 4
    )


def _filter_period(period: str, start_month: str | None, end_month: str | None) -> bool:
    if start_month and period < start_month:
        return False
    return not (end_month and period > end_month)


def _compute_mfi14_by_day(bars: list[tuple[date, float, float, float, float]]) -> dict[date, float]:
    """Compute standard 14-day Money Flow Index from daily (date, high, low, close, volume)."""
    if len(bars) < 15:
        return {}
    tps = [(h + l + c) / 3.0 for _, h, l, c, _ in bars]
    pos_mf: list[float] = [0.0]
    neg_mf: list[float] = [0.0]
    for i in range(1, len(bars)):
        rmf = tps[i] * bars[i][4]
        if tps[i] > tps[i - 1]:
            pos_mf.append(rmf)
            neg_mf.append(0.0)
        elif tps[i] < tps[i - 1]:
            pos_mf.append(0.0)
            neg_mf.append(rmf)
        else:
            pos_mf.append(0.0)
            neg_mf.append(0.0)
    out: dict[date, float] = {}
    for i in range(14, len(bars)):
        pos_sum = math.fsum(pos_mf[i - 13 : i + 1])
        neg_sum = math.fsum(neg_mf[i - 13 : i + 1])
        if pos_sum == 0.0 and neg_sum == 0.0:
            mfi = 50.0
        elif neg_sum == 0.0:
            mfi = 100.0
        else:
            mfr = pos_sum / neg_sum
            mfi = 100.0 - 100.0 / (1.0 + mfr)
        out[bars[i][0]] = round(mfi, 8)
    return out


def _ingest_workdisk_gf_dims(args: argparse.Namespace) -> dict[str, Any]:
    lake_db = Path(args.lake_db)
    workdisk_identity = _verify_workdisk_apfs_uuid_if_needed(lake_db)
    if not lake_db.is_file():
        raise FileNotFoundError(f"pit_lake_db_not_found:{lake_db}")
    cgb_lag = int(args.cgb_lag_days)
    if cgb_lag not in (0, 1):
        raise ValueError("cgb_lag_days_must_be_0_or_1")

    conn = sqlite3.connect(lake_db.resolve().as_uri() + "?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        has_macro = _table_exists(conn, "macro_series_pit")
        has_bond = _table_exists(conn, "bond_daily_raw")
        has_bars = _table_exists(conn, "bars_daily_raw")

        # 1. Macro -> cpi_yoy (respecting PIT available_at publication month lag)
        cpi_obs: list[dict[str, Any]] = []
        cpi_meta: dict[str, Any] = {
            "status": "absent",
            "table": "macro_series_pit",
            "series_id": "CN_CPI_YOY",
            "reason": "series_not_found",
        }
        if has_macro:
            rows = conn.execute("""
                SELECT business_date, available_at, value, source
                FROM macro_series_pit
                WHERE series_id = 'CN_CPI_YOY' AND value IS NOT NULL
                ORDER BY business_date ASC
                """).fetchall()
            by_period: dict[str, tuple[date, date, float]] = {}
            for row in rows:
                val = _parse_float(row["value"])
                avail_raw = str(row["available_at"] or "").strip()
                biz_raw = str(row["business_date"] or "").strip()
                if val is None or not avail_raw or not biz_raw:
                    continue
                avail_date = _parse_date(avail_raw)
                biz_date = _parse_date(biz_raw)
                period = avail_date.isoformat()[:7]
                prev = by_period.get(period)
                if prev is None or (biz_date, avail_date) >= (prev[0], prev[1]):
                    by_period[period] = (biz_date, avail_date, val)
            for period in sorted(by_period):
                if not _filter_period(period, args.start_month, args.end_month):
                    continue
                _, avail_date, val = by_period[period]
                cpi_obs.append(
                    {
                        "period": period,
                        "observed_trading_date": avail_date,
                        "available_at": _close_utc(avail_date, args.close_hour_utc),
                        "values": {"cpi_yoy": val},
                    }
                )
            if cpi_obs:
                cpi_meta = {
                    "status": "ready_to_ingest" if args.dry_run else "ingested",
                    "table": "macro_series_pit",
                    "series_id": "CN_CPI_YOY",
                    "pit_lag_rule": "mapped_by_official_available_at_month",
                    "count": len(cpi_obs),
                    "start_month": cpi_obs[0]["period"],
                    "end_month": cpi_obs[-1]["period"],
                }

        # 2. Macro -> cgb_1y_ytm (bond_daily_raw preferred, fallback macro_series_pit)
        cgb_obs: list[dict[str, Any]] = []
        cgb_meta: dict[str, Any] = {
            "status": "absent",
            "table": "bond_daily_raw",
            "symbol": "CN_BOND_1Y",
            "reason": "series_not_found",
        }
        cgb_daily: list[tuple[date, float]] = []
        cgb_source_table = ""
        if has_bond:
            rows = conn.execute("""
                SELECT trade_date, ytm
                FROM bond_daily_raw
                WHERE symbol = 'CN_BOND_1Y' AND ytm IS NOT NULL
                ORDER BY trade_date ASC
                """).fetchall()
            for row in rows:
                val = _parse_float(row["ytm"])
                d_raw = str(row["trade_date"] or "").strip()
                if val is not None and d_raw:
                    cgb_daily.append((_parse_date(d_raw), val))
            if cgb_daily:
                cgb_source_table = "bond_daily_raw"
        if not cgb_daily and has_macro:
            rows = conn.execute("""
                SELECT business_date, value
                FROM macro_series_pit
                WHERE series_id = 'CN_BOND_1Y' AND value IS NOT NULL
                ORDER BY business_date ASC
                """).fetchall()
            for row in rows:
                val = _parse_float(row["value"])
                d_raw = str(row["business_date"] or "").strip()
                if val is not None and d_raw:
                    cgb_daily.append((_parse_date(d_raw), val))
            if cgb_daily:
                cgb_source_table = "macro_series_pit"
        if cgb_daily:
            cgb_daily.sort(key=lambda item: item[0])
            latest_cgb = cgb_daily[-1][0]
            last_idx_by_month: dict[str, int] = {}
            for idx, (d_obs, _) in enumerate(cgb_daily):
                last_idx_by_month[d_obs.isoformat()[:7]] = idx
            for period in sorted(last_idx_by_month):
                pos = last_idx_by_month[period]
                obs_date = cgb_daily[pos][0]
                if _is_incomplete_final_month(
                    period, obs_date, latest_cgb, bool(args.include_incomplete_last_month)
                ):
                    continue
                if not _filter_period(period, args.start_month, args.end_month):
                    continue
                val_pos = pos - cgb_lag
                if val_pos < 0:
                    continue
                cgb_obs.append(
                    {
                        "period": period,
                        "observed_trading_date": obs_date,
                        "available_at": _close_utc(obs_date, args.close_hour_utc),
                        "values": {"cgb_1y_ytm": cgb_daily[val_pos][1]},
                    }
                )
            if cgb_obs:
                cgb_meta = {
                    "status": "ready_to_ingest" if args.dry_run else "ingested",
                    "table": cgb_source_table,
                    "symbol": "CN_BOND_1Y",
                    "lag_trading_days": cgb_lag,
                    "count": len(cgb_obs),
                    "start_month": cgb_obs[0]["period"],
                    "end_month": cgb_obs[-1]["period"],
                }

        # 3. Valuation -> pb (check bars_daily_raw for H00922.CSI / 000922.CSI pb_mrq; never fabricate)
        pb_obs: list[dict[str, Any]] = []
        pb_meta: dict[str, Any] = {
            "status": "absent",
            "table": "bars_daily_raw",
            "symbols_checked": ["H00922.CSI", "000922.CSI"],
            "reason": "no_pb_series_in_pit_lake",
        }
        if has_bars:
            for sym in ("H00922.CSI", "000922.CSI"):
                rows = conn.execute(
                    """
                    SELECT trade_date, pb_mrq
                    FROM bars_daily_raw
                    WHERE symbol = ? AND COALESCE(asset_type, '') != 'stock' AND pb_mrq IS NOT NULL
                    ORDER BY trade_date ASC
                    """,
                    (sym,),
                ).fetchall()
                pb_daily = [
                    (_parse_date(str(r["trade_date"])), val)
                    for r in rows
                    if (val := _parse_float(r["pb_mrq"])) is not None
                ]
                if not pb_daily:
                    continue
                pb_daily.sort(key=lambda item: item[0])
                latest_pb = pb_daily[-1][0]
                last_by_month: dict[str, tuple[date, float]] = {}
                for d_obs, val in pb_daily:
                    last_by_month[d_obs.isoformat()[:7]] = (d_obs, val)
                for period in sorted(last_by_month):
                    obs_date, val = last_by_month[period]
                    if _is_incomplete_final_month(
                        period, obs_date, latest_pb, bool(args.include_incomplete_last_month)
                    ):
                        continue
                    if not _filter_period(period, args.start_month, args.end_month):
                        continue
                    pb_obs.append(
                        {
                            "period": period,
                            "observed_trading_date": obs_date,
                            "available_at": _close_utc(obs_date, args.close_hour_utc),
                            "values": {"pb": val},
                        }
                    )
                if pb_obs:
                    pb_meta = {
                        "status": "ready_to_ingest" if args.dry_run else "ingested",
                        "table": "bars_daily_raw",
                        "symbol_used": sym,
                        "count": len(pb_obs),
                        "start_month": pb_obs[0]["period"],
                        "end_month": pb_obs[-1]["period"],
                    }
                    break

        # 4. Crowding -> dividend_fund_aum & dividend_fund_share (explicit macro_series_pit only)
        crowding_obs: dict[str, list[dict[str, Any]]] = {
            "dividend_fund_aum": [],
            "dividend_fund_share": [],
        }
        crowding_meta: dict[str, dict[str, Any]] = {
            "dividend_fund_aum": {
                "status": "absent",
                "table": "macro_series_pit",
                "series_id": "CN_DIVIDEND_FUND_AUM",
                "reason": "no_dividend_fund_aum_in_pit_lake",
            },
            "dividend_fund_share": {
                "status": "absent",
                "table": "macro_series_pit",
                "series_id": "CN_DIVIDEND_FUND_SHARE",
                "reason": "no_dividend_fund_share_in_pit_lake",
            },
        }
        if has_macro:
            for field_name, series_id in (
                ("dividend_fund_aum", "CN_DIVIDEND_FUND_AUM"),
                ("dividend_fund_share", "CN_DIVIDEND_FUND_SHARE"),
            ):
                rows = conn.execute(
                    """
                    SELECT business_date, available_at, value
                    FROM macro_series_pit
                    WHERE series_id = ? AND value IS NOT NULL
                    ORDER BY business_date ASC
                    """,
                    (series_id,),
                ).fetchall()
                by_p: dict[str, tuple[date, date, float]] = {}
                for row in rows:
                    val = _parse_float(row["value"])
                    avail_raw = str(row["available_at"] or "").strip()
                    biz_raw = str(row["business_date"] or "").strip()
                    if val is None or not avail_raw or not biz_raw:
                        continue
                    avail_date = _parse_date(avail_raw)
                    biz_date = _parse_date(biz_raw)
                    period = avail_date.isoformat()[:7]
                    prev = by_p.get(period)
                    if prev is None or (biz_date, avail_date) >= (prev[0], prev[1]):
                        by_p[period] = (biz_date, avail_date, val)
                for period in sorted(by_p):
                    if not _filter_period(period, args.start_month, args.end_month):
                        continue
                    _, avail_date, val = by_p[period]
                    crowding_obs[field_name].append(
                        {
                            "period": period,
                            "observed_trading_date": avail_date,
                            "available_at": _close_utc(avail_date, args.close_hour_utc),
                            "values": {field_name: val},
                        }
                    )
                if crowding_obs[field_name]:
                    crowding_meta[field_name] = {
                        "status": "ready_to_ingest" if args.dry_run else "ingested",
                        "table": "macro_series_pit",
                        "series_id": series_id,
                        "count": len(crowding_obs[field_name]),
                        "start_month": crowding_obs[field_name][0]["period"],
                        "end_month": crowding_obs[field_name][-1]["period"],
                    }

        # 5. Volatility (60d vol on H00922.CSI / 000922.CSI) & market_return (000985.CSI monthly return)
        vol_obs: list[dict[str, Any]] = []
        vol_meta: dict[str, Any] = {
            "status": "absent",
            "table": "bars_daily_raw",
            "symbols_checked": ["H00922.CSI", "000922.CSI"],
            "reason": "insufficient_or_missing_dividend_index_bars",
        }
        mfi_obs: list[dict[str, Any]] = []
        mfi_meta: dict[str, Any] = {
            "status": "absent",
            "table": "bars_daily_raw",
            "symbols_checked": ["H00922.CSI", "000922.CSI"],
            "reason": "insufficient_or_missing_dividend_index_ohlcv",
        }
        mkt_ret_obs: list[dict[str, Any]] = []
        mkt_ret_meta: dict[str, Any] = {
            "status": "absent",
            "table": "bars_daily_raw",
            "symbol": "000985.CSI",
            "reason": "000985_csi_absent_in_pit_lake",
        }
        if has_bars:
            for sym in ("H00922.CSI", "000922.CSI"):
                rows = conn.execute(
                    """
                    SELECT trade_date, high, low, close, volume
                    FROM bars_daily_raw
                    WHERE symbol = ? AND COALESCE(asset_type, '') != 'stock' AND close IS NOT NULL
                    ORDER BY trade_date ASC
                    """,
                    (sym,),
                ).fetchall()
                if not rows:
                    continue
                closes: list[tuple[date, float]] = []
                ohlcv: list[tuple[date, float, float, float, float]] = []
                for row in rows:
                    d_obs = _parse_date(str(row["trade_date"]))
                    c_val = _parse_float(row["close"])
                    if c_val is not None and c_val > 0:
                        closes.append((d_obs, c_val))
                    h_val = _parse_float(row["high"])
                    l_val = _parse_float(row["low"])
                    v_val = _parse_float(row["volume"])
                    if (
                        h_val is not None
                        and l_val is not None
                        and c_val is not None
                        and v_val is not None
                        and v_val >= 0
                    ):
                        ohlcv.append((d_obs, h_val, l_val, c_val, v_val))

                if closes and not vol_obs:
                    closes.sort(key=lambda item: item[0])
                    daily_rets: list[tuple[date, float]] = []
                    for i in range(1, len(closes)):
                        daily_rets.append(
                            (closes[i][0], (closes[i][1] / closes[i - 1][1] - 1.0) * 100.0)
                        )
                    vol60_by_day: dict[date, float] = {}
                    for i in range(59, len(daily_rets)):
                        win = [ret for _, ret in daily_rets[i - 59 : i + 1]]
                        mean = sum(win) / len(win)
                        vol60_by_day[daily_rets[i][0]] = math.sqrt(
                            sum((x - mean) ** 2 for x in win) / (len(win) - 1)
                        )
                    latest_d = closes[-1][0]
                    last_day_m: dict[str, date] = {}
                    for d_obs, _ in closes:
                        last_day_m[d_obs.isoformat()[:7]] = d_obs
                    for period in sorted(last_day_m):
                        obs_date = last_day_m[period]
                        if _is_incomplete_final_month(
                            period, obs_date, latest_d, bool(args.include_incomplete_last_month)
                        ):
                            continue
                        if not _filter_period(period, args.start_month, args.end_month):
                            continue
                        v = vol60_by_day.get(obs_date)
                        if v is None:
                            continue
                        vol_obs.append(
                            {
                                "period": period,
                                "observed_trading_date": obs_date,
                                "available_at": _close_utc(obs_date, args.close_hour_utc),
                                "values": {"volatility": v},
                            }
                        )
                    if vol_obs:
                        vol_meta = {
                            "status": "ready_to_ingest" if args.dry_run else "ingested",
                            "table": "bars_daily_raw",
                            "symbol_used": sym,
                            "daily_bars": len(closes),
                            "count": len(vol_obs),
                            "start_month": vol_obs[0]["period"],
                            "end_month": vol_obs[-1]["period"],
                        }
                    else:
                        vol_meta = {
                            "status": "absent",
                            "table": "bars_daily_raw",
                            "symbol_checked": sym,
                            "daily_bars": len(closes),
                            "reason": f"insufficient_daily_bars_for_60d_vol:{len(closes)}<61",
                        }

                if ohlcv and not mfi_obs:
                    ohlcv.sort(key=lambda item: item[0])
                    mfi_by_day = _compute_mfi14_by_day(ohlcv)
                    latest_d = ohlcv[-1][0]
                    last_day_m = {}
                    for d_obs, _, _, _, _ in ohlcv:
                        last_day_m[d_obs.isoformat()[:7]] = d_obs
                    for period in sorted(last_day_m):
                        obs_date = last_day_m[period]
                        if _is_incomplete_final_month(
                            period, obs_date, latest_d, bool(args.include_incomplete_last_month)
                        ):
                            continue
                        if not _filter_period(period, args.start_month, args.end_month):
                            continue
                        mfi_val = mfi_by_day.get(obs_date)
                        if mfi_val is None:
                            continue
                        mfi_obs.append(
                            {
                                "period": period,
                                "observed_trading_date": obs_date,
                                "available_at": _close_utc(obs_date, args.close_hour_utc),
                                "values": {"mfi_14": mfi_val},
                            }
                        )
                    if mfi_obs:
                        mfi_meta = {
                            "status": "ready_to_ingest" if args.dry_run else "ingested",
                            "table": "bars_daily_raw",
                            "symbol_used": sym,
                            "daily_bars": len(ohlcv),
                            "count": len(mfi_obs),
                            "start_month": mfi_obs[0]["period"],
                            "end_month": mfi_obs[-1]["period"],
                        }
                    else:
                        mfi_meta = {
                            "status": "absent",
                            "table": "bars_daily_raw",
                            "symbol_checked": sym,
                            "daily_bars": len(ohlcv),
                            "reason": f"insufficient_daily_bars_for_mfi14:{len(ohlcv)}<15",
                        }
                if vol_obs and mfi_obs:
                    break

            # 000985.CSI monthly return (strictly asset_type != 'stock' to exclude 000985.SZ stock!)
            mkt_rows = conn.execute("""
                SELECT trade_date, close
                FROM bars_daily_raw
                WHERE symbol = '000985.CSI' AND COALESCE(asset_type, '') != 'stock' AND close IS NOT NULL
                ORDER BY trade_date ASC
                """).fetchall()
            mkt_closes = [
                (_parse_date(str(r["trade_date"])), val)
                for r in mkt_rows
                if (val := _parse_float(r["close"])) is not None and val > 0
            ]
            if mkt_closes:
                mkt_closes.sort(key=lambda item: item[0])
                latest_mkt = mkt_closes[-1][0]
                month_closes: dict[str, tuple[date, float]] = {}
                for d_obs, c_val in mkt_closes:
                    month_closes[d_obs.isoformat()[:7]] = (d_obs, c_val)
                ordered_months = sorted(month_closes)
                prev_close: float | None = None
                for period in ordered_months:
                    obs_date, close_val = month_closes[period]
                    if _is_incomplete_final_month(
                        period, obs_date, latest_mkt, bool(args.include_incomplete_last_month)
                    ):
                        prev_close = close_val
                        continue
                    if prev_close is not None and _filter_period(
                        period, args.start_month, args.end_month
                    ):
                        mkt_ret_obs.append(
                            {
                                "period": period,
                                "observed_trading_date": obs_date,
                                "available_at": _close_utc(obs_date, args.close_hour_utc),
                                "values": {
                                    "market_return": round(close_val / prev_close - 1.0, 10)
                                },
                            }
                        )
                    prev_close = close_val
                if mkt_ret_obs:
                    mkt_ret_meta = {
                        "status": "ready_to_ingest" if args.dry_run else "ingested",
                        "table": "bars_daily_raw",
                        "symbol_used": "000985.CSI",
                        "count": len(mkt_ret_obs),
                        "start_month": mkt_ret_obs[0]["period"],
                        "end_month": mkt_ret_obs[-1]["period"],
                    }
    finally:
        conn.close()

    field_batches: dict[str, list[dict[str, Any]]] = {
        "cpi_yoy": cpi_obs,
        "cgb_1y_ytm": cgb_obs,
        "pb": pb_obs,
        "dividend_fund_aum": crowding_obs["dividend_fund_aum"],
        "dividend_fund_share": crowding_obs["dividend_fund_share"],
        "volatility": vol_obs,
        "market_return": mkt_ret_obs,
        "mfi_14": mfi_obs,
    }

    ingested_fields: dict[str, Any] = {}
    is_post_hoc = args.vintage_grade == "post_hoc_export_unverified"
    if not args.dry_run:
        store = RsiMonthlyStore(Path(args.store_root))
        for field_name, obs_list in field_batches.items():
            if not obs_list:
                continue
            raw_manifest = json.dumps(
                {
                    "kind": "workdisk_gf_dims_extract_v1",
                    "lake_db": str(lake_db.name),
                    "market": args.market,
                    "field": field_name,
                    "period_count": len(obs_list),
                    "start_month": obs_list[0]["period"],
                    "end_month": obs_list[-1]["period"],
                    "values_sha256": hashlib.sha256(
                        json.dumps(
                            [
                                [
                                    o["period"],
                                    o["observed_trading_date"].isoformat(),
                                    o["values"][field_name],
                                ]
                                for o in obs_list
                            ],
                            sort_keys=True,
                        ).encode("utf-8")
                    ).hexdigest(),
                },
                sort_keys=True,
            ).encode("utf-8")
            res = store.ingest_monthly_observations(
                market=args.market,
                source_id=args.source_id,
                source_origin=args.source_origin,
                observations=obs_list,
                provenance_mode="historical_vintage",
                vintage_grade=args.vintage_grade,
                source_version=args.source_version,
                post_hoc_export_unverified=is_post_hoc,
                post_hoc_acknowledged=bool(args.acknowledge_post_hoc),
                acknowledgement_reason=args.ack_reason or "",
                raw_payload=raw_manifest,
                market_code="CN",
            )
            ingested_fields[field_name] = res["fields"][field_name]

    def _dim_status(field_metas: dict[str, dict[str, Any]]) -> str:
        statuses = {m["status"] for m in field_metas.values()}
        ready_tags = {"ingested", "ready_to_ingest"}
        if statuses <= ready_tags:
            return "ready_to_ingest" if args.dry_run else "ingested"
        if statuses & ready_tags:
            return "partial"
        return "absent"

    dimensions_report: dict[str, dict[str, Any]] = {
        "macro": {
            "status": _dim_status({"cpi_yoy": cpi_meta, "cgb_1y_ytm": cgb_meta}),
            "fields": {"cpi_yoy": cpi_meta, "cgb_1y_ytm": cgb_meta},
        },
        "valuation": {
            "status": _dim_status({"pb": pb_meta}),
            "fields": {"pb": pb_meta},
        },
        "crowding": {
            "status": _dim_status(crowding_meta),
            "fields": crowding_meta,
        },
        "volatility": {
            "status": _dim_status({"volatility": vol_meta, "market_return": mkt_ret_meta}),
            "fields": {"volatility": vol_meta, "market_return": mkt_ret_meta},
        },
        "price_volume": {
            "status": _dim_status({"mfi_14": mfi_meta}),
            "fields": {"mfi_14": mfi_meta},
        },
    }

    ingested_dims = [
        d
        for d, info in dimensions_report.items()
        if info["status"] in ("ingested", "ready_to_ingest")
    ]
    partial_dims = [d for d, info in dimensions_report.items() if info["status"] == "partial"]
    absent_dims = [d for d, info in dimensions_report.items() if info["status"] == "absent"]

    return {
        "lake_db": str(lake_db),
        "workdisk_identity": workdisk_identity,
        "store_root": str(Path(args.store_root)),
        "market": args.market,
        "source_id": args.source_id,
        "provenance_mode": "historical_vintage",
        "vintage_grade": args.vintage_grade,
        "dry_run": bool(args.dry_run),
        "ingested_dimensions": ingested_dims,
        "partial_dimensions": partial_dims,
        "absent_dimensions": absent_dims,
        "dimensions": dimensions_report,
        "ingested_fields": ingested_fields,
    }


def _grant_binding(args: argparse.Namespace) -> dict[str, Any]:
    fields = tuple(f.strip() for f in args.fields.split(",") if f.strip())
    store = RsiMonthlyStore(Path(args.store_root))
    return store.grant_binding(
        args.owner,
        args.market,
        role=args.role,
        source_id=args.source_id,
        fields=fields,
        provenance_mode=args.provenance_mode,
        allow_post_hoc_acknowledged=bool(args.allow_post_hoc_acknowledged),
        granted_by=args.granted_by,
        market_code=args.market_code,
    )


def _revoke_binding(args: argparse.Namespace) -> dict[str, Any]:
    store = RsiMonthlyStore(Path(args.store_root))
    return store.revoke_binding(args.owner, args.market, role=args.role)


def _status(args: argparse.Namespace) -> dict[str, Any]:
    store_root = Path(args.store_root)
    db_path = store_root / "rsi_monthly_facts.sqlite3"
    if not db_path.is_file():
        return {"db_path": str(db_path), "exists": False, "datasets": [], "bindings": []}
    return RsiMonthlyStore(store_root).status()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Explicit operator CLI for RSI persistent SQLite monthly facts & bindings."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_csv = sub.add_parser("ingest-csv", help="Ingest a local monthly CSV dataset.")
    p_csv.add_argument("--store-root", required=True, help="Target Research Web store root")
    p_csv.add_argument("--csv", required=True, help="Path to local CSV file")
    p_csv.add_argument("--market", required=True, help="Market/index identifier (e.g. H00922.CSI)")
    p_csv.add_argument("--source-id", required=True, help="Source identifier (not 'auto')")
    p_csv.add_argument("--source-origin", default="", help="Human-readable origin provenance")
    p_csv.add_argument("--date-col", default="date", help="Date column name")
    p_csv.add_argument(
        "--field-map",
        default="pb=pb_lf,volatility=tri_vol60d_pct",
        help="Comma-separated target=column pairs",
    )
    p_csv.add_argument(
        "--provenance-mode",
        choices=("realtime_captured", "historical_vintage"),
        default="historical_vintage",
    )
    p_csv.add_argument(
        "--vintage-grade",
        choices=(
            "realtime_captured",
            "immutable_exchange_close",
            "official_vintage_archive",
            "post_hoc_export_unverified",
        ),
        default="post_hoc_export_unverified",
    )
    p_csv.add_argument("--source-version", default="v1")
    p_csv.add_argument("--market-code", default="CN")
    p_csv.add_argument("--close-hour-utc", type=int, default=7)
    p_csv.add_argument("--start-month", default=None)
    p_csv.add_argument("--end-month", default=None)
    p_csv.add_argument("--acknowledge-post-hoc", action="store_true")
    p_csv.add_argument("--ack-reason", default="")
    p_csv.add_argument("--json", action="store_true")

    p_raw = sub.add_parser(
        "ingest-hsscsoy-raw",
        help="Ingest CSI dividend raw JSONs (csi000922valuation.json + csih00922.json).",
    )
    p_raw.add_argument("--store-root", required=True, help="Target Research Web store root")
    p_raw.add_argument("--raw-dir", required=True, help="Directory containing raw JSON files")
    p_raw.add_argument("--market", default="H00922.CSI")
    p_raw.add_argument("--source-id", default="hsscsoy_raw")
    p_raw.add_argument("--source-origin", default="hsscsoy-timing/20261223/raw")
    p_raw.add_argument(
        "--vintage-grade",
        choices=(
            "immutable_exchange_close",
            "official_vintage_archive",
            "post_hoc_export_unverified",
        ),
        default="post_hoc_export_unverified",
    )
    p_raw.add_argument("--source-version", default="20261223")
    p_raw.add_argument("--close-hour-utc", type=int, default=7)
    p_raw.add_argument("--start-month", default=None)
    p_raw.add_argument("--end-month", default=None)
    p_raw.add_argument("--include-incomplete-last-month", action="store_true")
    p_raw.add_argument("--acknowledge-post-hoc", action="store_true")
    p_raw.add_argument("--ack-reason", default="")
    p_raw.add_argument("--json", action="store_true")

    p_wd = sub.add_parser(
        "ingest-workdisk-gf-dims",
        help=(
            "Read-only extract available GF 5-dimension monthly series from WorkDisk PIT lake "
            "(with APFS UUID check) into an explicit SQLite monthly store."
        ),
    )
    p_wd.add_argument("--store-root", required=True, help="Target Research Web store root")
    p_wd.add_argument(
        "--lake-db",
        default=str(DEFAULT_WORKDISK_LAKE_DB),
        help="Path to read-only PIT lake SQLite database",
    )
    p_wd.add_argument("--market", default="H00922.CSI")
    p_wd.add_argument("--source-id", default="workdisk_gf_dims")
    p_wd.add_argument("--source-origin", default="workdisk_pit_lake:research.sqlite3")
    p_wd.add_argument(
        "--vintage-grade",
        choices=(
            "immutable_exchange_close",
            "official_vintage_archive",
            "post_hoc_export_unverified",
        ),
        default="official_vintage_archive",
    )
    p_wd.add_argument("--source-version", default="pit_v1")
    p_wd.add_argument("--close-hour-utc", type=int, default=7)
    p_wd.add_argument("--cgb-lag-days", type=int, default=1, choices=(0, 1))
    p_wd.add_argument("--start-month", default=None)
    p_wd.add_argument("--end-month", default=None)
    p_wd.add_argument("--include-incomplete-last-month", action="store_true")
    p_wd.add_argument("--acknowledge-post-hoc", action="store_true")
    p_wd.add_argument("--ack-reason", default="")
    p_wd.add_argument("--dry-run", action="store_true")
    p_wd.add_argument("--json", action="store_true")

    p_grant = sub.add_parser("grant-binding", help="Grant account-scoped monthly binding.")
    p_grant.add_argument("--store-root", required=True)
    p_grant.add_argument("--owner", required=True, help="Account ID (rejects local_primary)")
    p_grant.add_argument("--market", required=True)
    p_grant.add_argument("--role", choices=("original", "target"), default="original")
    p_grant.add_argument("--source-id", required=True)
    p_grant.add_argument("--fields", default="pb,volatility")
    p_grant.add_argument(
        "--provenance-mode",
        choices=("realtime_captured", "historical_vintage"),
        default="realtime_captured",
    )
    p_grant.add_argument("--allow-post-hoc-acknowledged", action="store_true")
    p_grant.add_argument("--granted-by", default="operator")
    p_grant.add_argument("--market-code", default="CN")
    p_grant.add_argument("--json", action="store_true")

    p_rev = sub.add_parser("revoke-binding", help="Revoke account-scoped monthly binding.")
    p_rev.add_argument("--store-root", required=True)
    p_rev.add_argument("--owner", required=True)
    p_rev.add_argument("--market", required=True)
    p_rev.add_argument("--role", choices=("original", "target"), default="original")
    p_rev.add_argument("--json", action="store_true")

    p_stat = sub.add_parser("status", help="Show stored monthly datasets and bindings.")
    p_stat.add_argument("--store-root", required=True)
    p_stat.add_argument("--json", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "ingest-csv": _ingest_csv,
        "ingest-hsscsoy-raw": _ingest_hsscsoy_raw,
        "ingest-workdisk-gf-dims": _ingest_workdisk_gf_dims,
        "grant-binding": _grant_binding,
        "revoke-binding": _revoke_binding,
        "status": _status,
    }
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = dispatch[args.command](args)
    except (MarketStoreError, ValueError, FileNotFoundError, RuntimeError, OSError) as exc:
        err = {"ok": False, "error": str(exc)}
        if getattr(args, "json", False):
            sys.stdout.write(json.dumps(err, ensure_ascii=False) + "\n")
        else:
            sys.stderr.write(f"error: {exc}\n")
        return 1
    out = {"ok": True, **result}
    if getattr(args, "json", False):
        sys.stdout.write(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
