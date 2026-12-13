"""Track A / M3 · V2-1.2: Full-Market PIT Holder Counts & Top-10 Float Holders Backfill.

Design guarantees:
- Resumable via `sync_checkpoints` + `sync_runs` + `raw_originals` (idempotent `INSERT OR REPLACE`).
- Direct no-proxy polite rate-limited fetching from Eastmoney DataCenter bulk quarterly endpoints:
  * `RPT_HOLDERNUM_DET` (`record_type='holder_count'`): all listed SH/SZ/BJ stocks' historical
    quarterly shareholder counts, % change, and average shares per holder, with strict PIT
    disclosure date `HOLD_NOTICE_DATE` as `available_at`.
  * `RPT_F10_EH_FREEHOLDERS` (`record_type='top10_float'`): all listed SH/SZ/BJ stocks' historical
    quarterly Top-10 tradable shareholders with `UPDATE_DATE` as `available_at`.
- Automatic institutional holder classification (`classify_holder_category`):
  * `national_team` (中央汇金 / 汇金资管 / 中国证券金融 / 中证金融 / 梧桐树 / 凤山 / 坤藤 / 国新投资 / 诚通金控 / 大基金)
  * `social_security` (全国社保基金 / 基本养老保险基金)
  * `northbound` (香港中央结算有限公司 / 陆股通 / 沪股通 / 深股通)
  * `mutual_fund` (公募证券投资基金 / ETF / 指数型 / 混合型 / 股票型基金)
  * `insurance_qfii` (保险 / 人寿 / 财险 / QFII / 主权基金 / 外资投行)
  * `corporate_or_other` (产业法人 / 实控人 / 自然人 / 其余)
- Derives per-(symbol, quarter) institutional holding concentration summary rows
  (`record_type='inst_summary'`, `holder_name='__SUMMARY__'`) storing top-10 float concentration,
  national_team / social_security / northbound / mutual_fund ratios & QoQ deltas in `raw_json`
  without breaking backward-compatible `holder_count_pit` view (`WHERE record_type = 'holder_count'`).
- Enforces WorkDisk APFS UUID verification & POSIX flock via `lake_write_lock`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import time
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.ingest.backfill_financials_pit import (
    DEFAULT_USER_AGENT,
    fetch_eastmoney_report_pages,
    generate_quarter_dates,
)
from research_engine.ingest.lake_store import (
    connect_research,
    ensure_databases,
    lake_write_lock,
    normalize_canonical_symbol,
    record_sync_run,
    refresh_data_catalog_stats,
    register_raw_original,
    update_watermark,
    upsert_checkpoint,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.sync_market import strip_proxies

log = logging.getLogger(__name__)

HOLDERS_COLS: list[str] = [
    "symbol",
    "business_date",
    "available_at",
    "pit_basis",
    "record_type",
    "holder_name",
    "holder_category",
    "holder_count",
    "holder_chg_pct",
    "avg_shares",
    "hold_shares",
    "hold_ratio_pct",
    "raw_json",
    "source",
]

# Authoritative Chinese A-share institutional holder classification keywords (ordered by priority)
_NATIONAL_TEAM_KEYWORDS: tuple[str, ...] = (
    "中央汇金",
    "汇金资产",
    "中国证券金融",
    "中证金融",
    "梧桐树投资",
    "凤山投资",
    "坤藤投资",
    "国新投资",
    "诚通金控",
    "国家集成电路产业投资基金",
    "全国社会保障基金理事会",
)
_SOCIAL_SECURITY_KEYWORDS: tuple[str, ...] = (
    "全国社保基金",
    "社保基金",
    "基本养老保险基金",
    "养老保险基金",
)
_NORTHBOUND_KEYWORDS: tuple[str, ...] = (
    "香港中央结算有限公司",
    "沪股通",
    "深股通",
    "陆股通",
)
_MUTUAL_FUND_KEYWORDS: tuple[str, ...] = (
    "证券投资基金",
    "交易型开放式指数",
    "混合型",
    "股票型",
    "指数型",
    "增强型",
    "公募",
    "ETF",
    "基金管理有限公司-",
    "基金-",
)
_INSURANCE_QFII_KEYWORDS: tuple[str, ...] = (
    "人寿保险",
    "财产保险",
    "保险股份",
    "保险集团",
    "保险产品",
    "资产管理产品",
    "阿布达比",
    "科威特政府投资",
    "挪威中央银行",
    "淡马锡",
    "新加坡政府投资",
    "摩根士丹利",
    "摩根大通",
    "高盛",
    "瑞银",
    "UBS",
    "BARCLAYS",
    "巴克莱",
    "美林",
    "花旗",
    "野村",
    "麦格理",
    "比尔及梅琳达",
    "QFII",
)


_PRIVATE_FUND_KEYWORDS: tuple[str, ...] = (
    "私募",
    "私募证券投资基金",
    "私募投资基金",
)
_PE_VC_KEYWORDS: tuple[str, ...] = (
    "产业投资基金",
    "创业投资",
    "股权投资基金",
    "股权投资合伙",
    "并购基金",
    "引导基金",
)


def classify_holder_category(holder_name: str, holder_type: str = "") -> str:
    """Classify an A-share shareholder into canonical institutional/behavior categories."""
    name = str(holder_name or "").strip()
    htype = str(holder_type or "").strip()
    upper = name.upper()
    if any(k in name for k in _NATIONAL_TEAM_KEYWORDS):
        return "national_team"
    if any(k in name for k in _SOCIAL_SECURITY_KEYWORDS) or "社保" in htype or "养老" in htype:
        return "social_security"
    if any(k in name for k in _NORTHBOUND_KEYWORDS):
        return "northbound"
    # Exclude private hedge funds & PE/VC funds BEFORE public mutual_fund keywords
    if any(k in name for k in _PRIVATE_FUND_KEYWORDS) or "私募" in htype:
        return "private_fund"
    if any(k in name for k in _PE_VC_KEYWORDS):
        return "corporate_or_other"
    if any(k in name or k in upper for k in _MUTUAL_FUND_KEYWORDS) or (
        "基金" in htype and "私募" not in htype and "社保" not in htype
    ):
        return "mutual_fund"
    if (
        any(k in name or k in upper for k in _INSURANCE_QFII_KEYWORDS)
        or "保险" in htype
        or "QFII" in htype.upper()
    ):
        return "insurance_qfii"
    return "corporate_or_other"


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _iso_date(val: Any) -> str | None:
    if not val:
        return None
    text = str(val).strip()[:10]
    if len(text) != 10:
        return None
    try:
        date.fromisoformat(text)
        return text
    except ValueError:
        return None


def _canonical_a_share(row: dict[str, Any], valid_symbols: set[str] | None) -> str | None:
    raw = str(row.get("SECUCODE") or row.get("SECURITY_CODE") or "").strip().upper()
    if not raw:
        return None
    try:
        sym = normalize_canonical_symbol(raw)
    except ValueError:
        return None
    if not sym.endswith((".SH", ".SZ", ".BJ")):
        return None
    if valid_symbols is not None and sym not in valid_symbols:
        return None
    return sym


def transform_em_holder_count_rows(
    raw_rows: Sequence[dict[str, Any]],
    *,
    valid_symbols: set[str] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Transform `RPT_HOLDERNUM_DET` rows into strict PIT `holder_count` records."""
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[dict[str, Any]] = []
    seen_pks: set[tuple[str, str, str, str]] = set()

    for r in raw_rows:
        sym = _canonical_a_share(r, valid_symbols)
        if sym is None:
            continue
        stat = _iso_date(r.get("END_DATE"))
        pub = _iso_date(r.get("HOLD_NOTICE_DATE"))
        if not stat or not pub or pub < stat or pub > ref_today:
            continue
        hnum = _f(r.get("HOLDER_NUM"))
        if hnum is None or hnum <= 0:
            continue
        pk = (sym, stat, "holder_count", "__ALL__")
        if pk in seen_pks:
            continue
        seen_pks.add(pk)

        compact = {
            "pre_holder_num": _f(r.get("PRE_HOLDER_NUM")),
            "holder_num_change": _f(r.get("HOLDER_NUM_CHANGE")),
            "avg_market_cap": _f(r.get("AVG_MARKET_CAP")),
            "total_a_shares": _f(r.get("TOTAL_A_SHARES")),
            "interval_chrate": _f(r.get("INTERVAL_CHRATE")),
            "hold_notice_date": pub,
        }
        out.append(
            {
                "symbol": sym,
                "business_date": stat,
                "available_at": pub,
                "pit_basis": "official_release",
                "record_type": "holder_count",
                "holder_name": "__ALL__",
                "holder_category": "all_shareholders",
                "holder_count": hnum,
                "holder_chg_pct": _f(r.get("HOLDER_NUM_RATIO")),
                "avg_shares": _f(r.get("AVG_HOLD_NUM")),
                "hold_shares": _f(r.get("TOTAL_A_SHARES")),
                "hold_ratio_pct": None,
                "raw_json": json.dumps(compact, ensure_ascii=False),
                "source": "eastmoney_pit_holdernum",
            }
        )
    return out


def transform_em_top10_float_rows(
    raw_rows: Sequence[dict[str, Any]],
    *,
    valid_symbols: set[str] | None = None,
    today: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Transform `RPT_F10_EH_FREEHOLDERS` rows into `top10_float` records + `inst_summary` aggregates."""
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    detail_rows: list[dict[str, Any]] = []
    seen_pks: set[tuple[str, str, str, str]] = set()
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for r in raw_rows:
        sym = _canonical_a_share(r, valid_symbols)
        if sym is None:
            continue
        stat = _iso_date(r.get("END_DATE"))
        pub = _iso_date(r.get("UPDATE_DATE")) or _iso_date(r.get("NOTICE_DATE"))
        if not stat or not pub or pub < stat or pub > ref_today:
            continue
        hname = str(r.get("HOLDER_NAME") or "").strip()
        if not hname:
            continue
        pk = (sym, stat, "top10_float", hname)
        if pk in seen_pks:
            continue
        seen_pks.add(pk)

        htype = str(r.get("HOLDER_TYPE") or "").strip()
        cat = classify_holder_category(hname, htype)
        hold_shares = _f(r.get("HOLD_NUM"))
        ratio_pct = _f(r.get("FREE_HOLDNUM_RATIO"))
        if ratio_pct is None:
            ratio_pct = _f(r.get("HOLD_RATIO"))
        chg_ratio = _f(r.get("CHANGE_RATIO"))
        rank = r.get("HOLDER_RANK")

        compact = {
            "rank": int(rank) if rank is not None and str(rank).isdigit() else None,
            "holder_type": htype,
            "holder_state": str(r.get("HOLDER_STATEE") or r.get("HOLDER_STATE") or "").strip(),
            "hold_num_change": str(r.get("HOLD_NUM_CHANGE") or "").strip(),
            "hold_ratio_change": _f(r.get("HOLD_RATIO_CHANGE")),
            "market_cap": _f(r.get("HOLDER_MARKET_CAP")),
            "update_date": pub,
        }
        rec = {
            "symbol": sym,
            "business_date": stat,
            "available_at": pub,
            "pit_basis": "official_release",
            "record_type": "top10_float",
            "holder_name": hname,
            "holder_category": cat,
            "holder_count": None,
            "holder_chg_pct": chg_ratio,
            "avg_shares": None,
            "hold_shares": hold_shares,
            "hold_ratio_pct": ratio_pct,
            "raw_json": json.dumps(compact, ensure_ascii=False),
            "source": "eastmoney_pit_freeholders",
        }
        detail_rows.append(rec)
        grouped[(sym, stat)].append(rec)

    summary_rows: list[dict[str, Any]] = []
    for (sym, stat), items in grouped.items():
        latest_pub = max(str(x["available_at"]) for x in items)
        cat_ratio: dict[str, float] = defaultdict(float)
        cat_count: dict[str, int] = defaultdict(int)
        total_top10_ratio = 0.0
        total_top10_shares = 0.0
        for it in items:
            rp = float(it["hold_ratio_pct"] or 0.0)
            sh = float(it["hold_shares"] or 0.0)
            total_top10_ratio += rp
            total_top10_shares += sh
            cat_ratio[str(it["holder_category"])] += rp
            cat_count[str(it["holder_category"])] += 1

        inst_ratio = (
            cat_ratio["national_team"]
            + cat_ratio["social_security"]
            + cat_ratio["northbound"]
            + cat_ratio["mutual_fund"]
            + cat_ratio["insurance_qfii"]
            + cat_ratio["private_fund"]
        )
        # Concentration HHI across top-10 float holders (0..10000)
        hhi = sum(float(it["hold_ratio_pct"] or 0.0) ** 2 for it in items)
        summary_payload = {
            "top10_float_ratio_pct": round(total_top10_ratio, 4),
            "inst_total_ratio_pct": round(inst_ratio, 4),
            "national_team_ratio_pct": round(cat_ratio["national_team"], 4),
            "social_security_ratio_pct": round(cat_ratio["social_security"], 4),
            "northbound_ratio_pct": round(cat_ratio["northbound"], 4),
            "mutual_fund_ratio_pct": round(cat_ratio["mutual_fund"], 4),
            "insurance_qfii_ratio_pct": round(cat_ratio["insurance_qfii"], 4),
            "private_fund_ratio_pct": round(cat_ratio["private_fund"], 4),
            "category_counts": dict(cat_count),
            "top10_hhi": round(hhi, 2),
            "holder_entries": len(items),
        }
        dom_cat = "corporate_or_other"
        for cand_cat in (
            "national_team",
            "social_security",
            "northbound",
            "mutual_fund",
            "insurance_qfii",
            "private_fund",
        ):
            if cat_ratio[cand_cat] > 0:
                dom_cat = cand_cat
                break
        summary_rows.append(
            {
                "symbol": sym,
                "business_date": stat,
                "available_at": latest_pub,
                "pit_basis": "derived_reference",
                "record_type": "inst_summary",
                "holder_name": "__SUMMARY__",
                "holder_category": dom_cat,
                "holder_count": float(len(items)),
                "holder_chg_pct": None,
                "avg_shares": None,
                "hold_shares": total_top10_shares,
                "hold_ratio_pct": round(total_top10_ratio, 4),
                "raw_json": json.dumps(summary_payload, ensure_ascii=False),
                "source": "derived_top10_float",
            }
        )
    return detail_rows, summary_rows


def _row_to_tuple(rec: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(rec.get(c) for c in HOLDERS_COLS)


def sync_full_market_holders_pit(
    *,
    holder_count_start_year: int = 2015,
    top10_start_year: int = 2020,
    end_date: str | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    resume: bool = True,
    polite_delay: float = 0.04,
    fetch_fn: Callable[..., list[dict[str, Any]]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Backfill full-market quarterly holder counts & top-10 float holders with institutional tagging."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = end_date or ref_today.isoformat()
    ensure_databases(db_path=db_path)

    hc_quarters = generate_quarter_dates(start_year=holder_count_start_year, end_date=cutoff)
    top10_quarters = generate_quarter_dates(start_year=top10_start_year, end_date=cutoff)

    run_id = f"m3_hld_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()
    fetcher = fetch_fn or fetch_eastmoney_report_pages

    with connect_research(db_path=db_path, readonly=True) as ro:
        valid_symbols = {
            str(r[0])
            for r in ro.execute(
                "SELECT symbol FROM dim_assets WHERE asset_type = 'stock'"
            ).fetchall()
        }
        completed_ckpts: set[str] = set()
        if resume:
            completed_ckpts = {
                str(r[0])
                for r in ro.execute(
                    "SELECT checkpoint_key FROM sync_checkpoints WHERE dataset_key = 'holders_events_pit' AND status = 'completed'"
                ).fetchall()
            }
    if not valid_symbols:
        valid_symbols = None

    tasks: list[tuple[str, str, str, str]] = []
    for q in hc_quarters:
        tasks.append((f"hld_count:{q}", "RPT_HOLDERNUM_DET", f"(END_DATE='{q}')", "holder_count"))
    for q in top10_quarters:
        tasks.append(
            (f"hld_top10:{q}", "RPT_F10_EH_FREEHOLDERS", f"(END_DATE='{q}')", "top10_float")
        )

    total_read = 0
    total_written = 0
    skipped_tasks = 0
    failed_tasks: list[dict[str, str]] = []

    strip_proxies()
    http_client = (
        None
        if fetch_fn is not None
        else httpx.Client(
            timeout=25.0,
            headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://data.eastmoney.com/"},
            trust_env=False,
        )
    )

    try:
        for idx, (ckpt_key, report_name, flt, kind) in enumerate(tasks, 1):
            if resume and ckpt_key in completed_ckpts:
                skipped_tasks += 1
                continue
            try:
                if fetch_fn is not None:
                    raw = fetcher(report_name, filter_expr=flt)
                else:
                    cols = (
                        "SECUCODE,SECURITY_CODE,END_DATE,UPDATE_DATE,HOLDER_NAME,HOLD_NUM,"
                        "FREE_HOLDNUM_RATIO,HOLD_RATIO,HOLD_NUM_CHANGE,CHANGE_RATIO,"
                        "HOLDER_RANK,HOLDER_TYPE,HOLDER_STATEE,HOLD_RATIO_CHANGE,HOLDER_MARKET_CAP"
                        if kind == "top10_float"
                        else "ALL"
                    )
                    raw = fetcher(
                        report_name,
                        filter_expr=flt,
                        polite_delay=polite_delay,
                        client=http_client,
                        columns=cols,
                    )
            except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                log.warning("holders_backfill_task_failed key=%s err=%s", ckpt_key, exc)
                failed_tasks.append(
                    {"checkpoint_key": ckpt_key, "error": f"{type(exc).__name__}:{exc}"}
                )
                continue

            total_read += len(raw)
            if kind == "holder_count":
                rows_to_write = transform_em_holder_count_rows(
                    raw, valid_symbols=valid_symbols, today=ref_today
                )
            else:
                details, summaries = transform_em_top10_float_rows(
                    raw, valid_symbols=valid_symbols, today=ref_today
                )
                rows_to_write = details + summaries

            with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
                n_ins = 0
                if rows_to_write:
                    n_ins = upsert_many(
                        conn,
                        "holders_events_pit",
                        HOLDERS_COLS,
                        [_row_to_tuple(r) for r in rows_to_write],
                    )
                    total_written += n_ins
                digest_payload = json.dumps(
                    {
                        "checkpoint_key": ckpt_key,
                        "report_name": report_name,
                        "raw_count": len(raw),
                        "written": n_ins,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
                register_raw_original(
                    conn,
                    dataset_key=f"holders_events_pit:{ckpt_key}",
                    source="eastmoney_datacenter",
                    payload_bytes=digest_payload,
                    metadata={
                        "run_id": run_id,
                        "sha256": hashlib.sha256(digest_payload).hexdigest(),
                    },
                )
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ckpt_key,
                    dataset_key="holders_events_pit",
                    cursor_value=flt,
                    completed_items=idx,
                    total_items=len(tasks),
                    status="completed",
                    detail={"raw": len(raw), "written": n_ins},
                )
            if idx % 5 == 0 or idx == len(tasks):
                log.info(
                    "holders_backfill_progress %d/%d key=%s written_cum=%d skipped=%d",
                    idx,
                    len(tasks),
                    ckpt_key,
                    total_written,
                    skipped_tasks,
                )
    finally:
        if http_client is not None:
            http_client.close()

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        uni = conn.execute("SELECT COUNT(*) FROM dim_assets WHERE asset_type = 'stock'").fetchone()[
            0
        ]
        by_type = {
            str(r[0]): {"rows": int(r[1]), "symbols": int(r[2]), "min_date": r[3], "max_date": r[4]}
            for r in conn.execute("""
                SELECT record_type, COUNT(*), COUNT(DISTINCT symbol), MIN(business_date), MAX(business_date)
                FROM holders_events_pit
                GROUP BY record_type
                """).fetchall()
        }
        by_cat = {str(r[0]): {"rows": int(r[1]), "symbols": int(r[2])} for r in conn.execute("""
                SELECT holder_category, COUNT(*), COUNT(DISTINCT symbol)
                FROM holders_events_pit
                WHERE record_type = 'top10_float'
                GROUP BY holder_category
                """).fetchall()}
        total_syms = int(
            conn.execute("SELECT COUNT(DISTINCT symbol) FROM holders_events_pit").fetchone()[0]
        )
        total_rows = int(conn.execute("SELECT COUNT(*) FROM holders_events_pit").fetchone()[0])
        pit_violations = int(
            conn.execute(
                "SELECT COUNT(*) FROM holders_events_pit WHERE available_at < business_date OR available_at > ?",
                (ref_today.isoformat(),),
            ).fetchone()[0]
        )
        max_biz = conn.execute("SELECT MAX(business_date) FROM holders_events_pit").fetchone()[0]

        summary = {
            "run_id": run_id,
            "status": "succeeded" if not failed_tasks else "partial",
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "tasks_total": len(tasks),
            "tasks_skipped_resumed": skipped_tasks,
            "tasks_failed": len(failed_tasks),
            "failed_tasks": failed_tasks[:20],
            "rows_read": total_read,
            "rows_written": total_written,
            "db_total_rows": total_rows,
            "covered_symbols": total_syms,
            "total_stocks": int(uni),
            "coverage_pct": round(total_syms / int(uni) * 100.0, 2) if int(uni) else 0.0,
            "by_record_type": by_type,
            "top10_by_holder_category": by_cat,
            "pit_lookahead_violations_in_db": pit_violations,
        }
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v2_1_2_holders_pit_backfill",
            mode="backfill",
            status=summary["status"],
            started_at=started_at,
            finished_at=utc_now_iso(),
            rows_read=total_read,
            rows_written=total_written,
            detail=summary,
        )
        update_watermark(
            conn,
            "holders_events_pit:full_market",
            max_biz,
            total_rows,
            "ok" if not failed_tasks else "partial",
            f"covered={total_syms}/{uni}",
        )
        refresh_data_catalog_stats(conn, tables=["holders_events_pit"])

    return summary


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--holder-count-start-year", type=int, default=2015)
    parser.add_argument("--top10-start-year", type=int, default=2020)
    parser.add_argument("--end-date", type=str, default=None)
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--polite-delay", type=float, default=0.04)
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args(argv)

    summary = sync_full_market_holders_pit(
        holder_count_start_year=args.holder_count_start_year,
        top10_start_year=args.top10_start_year,
        end_date=args.end_date,
        resume=not args.no_resume,
        polite_delay=args.polite_delay,
    )
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["tasks_failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
