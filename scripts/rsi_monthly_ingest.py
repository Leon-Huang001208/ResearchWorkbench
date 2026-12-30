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
import json
import math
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
        "grant-binding": _grant_binding,
        "revoke-binding": _revoke_binding,
        "status": _status,
    }
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = dispatch[args.command](args)
    except (MarketStoreError, ValueError, FileNotFoundError, OSError) as exc:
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
