"""100% read-only local PIT lake & WorkDisk data adapters for RSI-600 engines.

Connects local PIT SQLite lake (`lake/research.sqlite3` via `datahub.pit_facade`),
local monthly fact store (`rsi_monthly_facts.sqlite3`), and tenant-isolated forecast
ledger (`rsi_forecast_ledger.sqlite3`) into:
- P6 Company 3-Statement Valuation & Implied Expectations prefill
- P4 Zero-Lookahead Monthly Sector Rotation panel loading & backtesting
- P1 Open Forecast read-only settlement hints (NEVER mutates ledger or auto-settles)

Honesty & Fail-Closed Guarantees:
- Strictly read-only (`?mode=ro` SQLite URI, never creates or writes DB files).
- Explicit `data_origin`: `"local_pit_lake"` | `"workdisk_monthly"` | `"unavailable"`.
- Missing prices/financials/sector history are reported explicitly and NEVER fabricated.
"""

from __future__ import annotations

import inspect
import json
import logging
import math
import os
import re
import sqlite3
import stat
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ..datahub import pit_facade
from ..rsi_strategy_studio import sector_rotation

log = logging.getLogger(__name__)

MONTHLY_DB_FILENAME = "rsi_monthly_facts.sqlite3"
FORECAST_LEDGER_DB_FILENAME = "rsi_forecast_ledger.sqlite3"

VALID_DATA_ORIGINS: frozenset[str] = frozenset(
    {"local_pit_lake", "workdisk_monthly", "unavailable"}
)

REQUIRED_COMPANY_FIELDS: tuple[str, ...] = (
    "current_price",
    "diluted_shares",
    "revenue",
    "gross_margin",
    "operating_cashflow",
    "net_debt",
)

DEFAULT_TRACKED_SECTORS: tuple[str, ...] = (
    "SW_POWER",
    "SW_BANK",
    "SW_COAL",
    "SW_NONFERROUS",
    "SW_ELECTRONICS",
    "SW_PHARMA",
    "SW_FOOD_BEV",
    "SW_MACHINERY",
    "SW_AUTO",
    "SW_TELECOM",
)

_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")


def _utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_reparse(path: Path) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & reparse_flag)


def _store_root(store: Any) -> Path | None:
    root = getattr(store, "root", None)
    if root is None:
        return None
    root_path = Path(root)
    if _is_reparse(root_path):
        log.warning("rsi_live_bridge_reparse_store_root")
        return None
    return root_path


def _open_ro_sqlite(db_path: Path) -> sqlite3.Connection | None:
    """Open an existing local SQLite file strictly read-only without creating files."""
    if _is_reparse(db_path) or not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(
            db_path.absolute().as_uri() + "?mode=ro",
            uri=True,
            timeout=5.0,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON;")
        return conn
    except sqlite3.Error as exc:
        log.warning(
            "rsi_live_bridge_sqlite_ro_open_failed file=%s err=%s",
            db_path.name,
            type(exc).__name__,
        )
        return None


def _list_tables(conn: sqlite3.Connection) -> set[str]:
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall()
        return {str(r["name"]) for r in rows if r["name"]}
    except sqlite3.Error as exc:
        log.warning("rsi_live_bridge_list_tables_failed err=%s", type(exc).__name__)
        return set()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _validate_iso_date(value: Any, field_name: str) -> str:
    _require(isinstance(value, str), f"{field_name} must be YYYY-MM-DD")
    cleaned = value.strip()
    try:
        parsed = date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"invalid {field_name}: expected YYYY-MM-DD") from exc
    _require(parsed.isoformat() == cleaned, f"invalid {field_name}: expected strict YYYY-MM-DD")
    return cleaned


def _validate_symbol(symbol: Any) -> str:
    _require(isinstance(symbol, str), "symbol must be a non-empty string")
    cleaned = symbol.strip().upper()
    _require(
        bool(cleaned) and len(cleaned) <= 64 and not _CONTROL_CHAR_RE.search(cleaned),
        "invalid symbol",
    )
    return cleaned


def _validate_owner(owner: Any) -> str:
    _require(isinstance(owner, str), "owner must be a non-empty string")
    cleaned = owner.strip()
    _require(
        bool(cleaned)
        and len(cleaned) <= 128
        and cleaned != "__unidentified_tenant__"
        and not _CONTROL_CHAR_RE.search(cleaned),
        "invalid owner",
    )
    return cleaned


def _opt_finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None
        try:
            num = float(stripped)
            return num if math.isfinite(num) else None
        except ValueError:
            return None
    return None


def _normalize_margin_ratio(value: Any, *, is_pct_hint: bool = False) -> float | None:
    num = _opt_finite_float(value)
    if num is None:
        return None
    if is_pct_hint or num > 1.0:
        num = num / 100.0
    if 0.0 <= num <= 1.0:
        return round(num, 6)
    return None


def _resolve_candidate_pit_db_paths(store: Any) -> tuple[list[Path], bool]:
    """Return ordered candidate read-only PIT lake SQLite paths and tenant-denied flag."""
    candidates: list[Path] = []
    seen: set[str] = set()
    denied = False

    def _add(path: Path) -> None:
        key = str(path)
        if key not in seen:
            seen.add(key)
            candidates.append(path)

    root_path = _store_root(store)
    if root_path is not None:
        _add(root_path / "lake" / "research.sqlite3")
        _add(root_path / "a_share_research_lake" / "lake" / "research.sqlite3")

    data_home_raw = os.environ.get("RESEARCH_DATA_HOME", "").strip()
    if data_home_raw:
        data_home = Path(data_home_raw).expanduser()
        if not _is_reparse(data_home):
            _add(data_home / "lake" / "research.sqlite3")
            _add(data_home / "a_share_research_lake" / "lake" / "research.sqlite3")

    try:
        _, facade_db = pit_facade.resolve_lake_db_path()
        _add(facade_db)
    except pit_facade.LakeDenied:
        denied = True
        log.warning("rsi_live_bridge_pit_lake_denied")
    except (OSError, RuntimeError, ValueError) as exc:
        log.warning("rsi_live_bridge_pit_facade_resolve_failed err=%s", type(exc).__name__)

    return candidates, denied


def _open_best_pit_connection(store: Any) -> tuple[sqlite3.Connection | None, Path | None, bool]:
    """Open the first readable local PIT SQLite database strictly in read-only mode."""
    candidates, denied = _resolve_candidate_pit_db_paths(store)
    root_path = _store_root(store)

    for db_path in candidates:
        if _is_reparse(db_path) or not db_path.is_file():
            continue
        is_store_local = root_path is not None and db_path.is_relative_to(root_path)
        if is_store_local:
            conn = _open_ro_sqlite(db_path)
            if conn is not None:
                return conn, db_path, denied
            continue
        try:
            conn = pit_facade.open_pit_read_connection(db_path)
        except pit_facade.LakeDenied:
            denied = True
            log.warning("rsi_live_bridge_pit_open_denied file=%s", db_path.name)
            continue
        except (sqlite3.Error, OSError) as exc:
            log.warning("rsi_live_bridge_pit_open_failed err=%s", type(exc).__name__)
            continue
        if conn is not None:
            try:
                conn.execute("PRAGMA query_only=ON;")
            except sqlite3.Error:
                pass
            return conn, db_path, denied

    return None, None, denied


def _count_parquet_files(base_dirs: Sequence[Path]) -> int:
    count = 0
    seen_dirs: set[str] = set()
    for base in base_dirs:
        if _is_reparse(base) or not base.is_dir():
            continue
        key = str(base)
        if key in seen_dirs:
            continue
        seen_dirs.add(key)
        for sub in (base, base / "parquet", base / "lake" / "parquet"):
            if _is_reparse(sub) or not sub.is_dir():
                continue
            try:
                for entry in sub.rglob("*.parquet"):
                    if not _is_reparse(entry) and entry.is_file():
                        count += 1
                        if count >= 5000:
                            return count
            except OSError:
                continue
    return count


def _probe_monthly_store(root_path: Path | None) -> dict[str, Any]:
    info: dict[str, Any] = {
        "source_id": "workdisk_monthly",
        "label": "本地月度事实库",
        "ready": False,
        "db_present": False,
        "batch_count": 0,
        "receipt_count": 0,
        "markets": [],
        "latest_period": None,
        "detail": "未检测到本地月度事实库",
    }
    if root_path is None:
        return info

    db_path = root_path / MONTHLY_DB_FILENAME
    if _is_reparse(db_path) or not db_path.is_file():
        return info

    conn = _open_ro_sqlite(db_path)
    if conn is None:
        info["detail"] = "本地月度事实库不可读"
        return info

    info["db_present"] = True
    try:
        tables = _list_tables(conn)
        batch_count = 0
        receipt_count = 0
        markets: list[str] = []
        latest_period: str | None = None

        if "monthly_batches" in tables:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM monthly_batches").fetchone()
            batch_count = int(row["cnt"]) if row is not None else 0
            market_rows = conn.execute(
                "SELECT DISTINCT market FROM monthly_batches ORDER BY market LIMIT 50"
            ).fetchall()
            markets = [str(r["market"]) for r in market_rows if r["market"]]
        if "monthly_receipts" in tables:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM monthly_receipts").fetchone()
            receipt_count = int(row["cnt"]) if row is not None else 0
            p_row = conn.execute(
                "SELECT MAX(target_period) AS max_period FROM monthly_receipts"
            ).fetchone()
            if p_row is not None and p_row["max_period"]:
                latest_period = str(p_row["max_period"])

        info["batch_count"] = batch_count
        info["receipt_count"] = receipt_count
        info["markets"] = markets
        info["latest_period"] = latest_period
        info["ready"] = bool(batch_count > 0 or receipt_count > 0)
        if info["ready"]:
            info["detail"] = f"本地月度库 {batch_count} 批次 · {receipt_count} 条回执"
        else:
            info["detail"] = "本地月度库已建立但暂无批次数据"
    except sqlite3.Error as exc:
        log.warning("rsi_live_bridge_monthly_probe_failed err=%s", type(exc).__name__)
        info["detail"] = "本地月度库读取失败"
    finally:
        conn.close()
    return info


def probe_live_data_sources(store: Any) -> dict[str, Any]:
    """Probe available local PIT lake and monthly fact stores strictly read-only."""
    root_path = _store_root(store)
    monthly_info = _probe_monthly_store(root_path)

    pit_info: dict[str, Any] = {
        "source_id": "local_pit_lake",
        "label": "本地 PIT 湖",
        "ready": False,
        "db_present": False,
        "denied": False,
        "parquet_files": 0,
        "tables": [],
        "latest_trade_date": None,
        "has_bars": False,
        "has_financials": False,
        "has_sector_data": False,
        "detail": "未检测到本地 PIT 湖数据库",
    }

    parquet_dirs: list[Path] = []
    if root_path is not None:
        parquet_dirs.append(root_path)
    data_home_raw = os.environ.get("RESEARCH_DATA_HOME", "").strip()
    if data_home_raw:
        parquet_dirs.append(Path(data_home_raw).expanduser())

    conn, db_path, denied = _open_best_pit_connection(store)
    pit_info["denied"] = denied
    if db_path is not None:
        parquet_dirs.append(db_path.parent.parent)
    pit_info["parquet_files"] = _count_parquet_files(parquet_dirs)

    if conn is not None:
        pit_info["db_present"] = True
        try:
            tables = _list_tables(conn)
            pit_info["tables"] = sorted(tables)
            has_bars = False
            latest_trade_date: str | None = None
            if "bars_daily_raw" in tables:
                bar_row = conn.execute(
                    "SELECT MAX(trade_date) AS max_d, COUNT(*) AS cnt FROM bars_daily_raw"
                ).fetchone()
                if bar_row is not None and int(bar_row["cnt"] or 0) > 0:
                    has_bars = True
                    if bar_row["max_d"]:
                        latest_trade_date = str(bar_row["max_d"])

            has_financials = False
            if "financial_records_pit" in tables:
                fin_row = conn.execute("SELECT 1 FROM financial_records_pit LIMIT 1").fetchone()
                has_financials = fin_row is not None

            has_sector_data = False
            for sec_table in (
                "sector_monthly_panel",
                "rotation_signals_daily",
                "industry_membership_pit",
            ):
                if sec_table in tables:
                    sec_row = conn.execute(f"SELECT 1 FROM {sec_table} LIMIT 1").fetchone()
                    if sec_row is not None:
                        has_sector_data = True
                        break

            pit_info["has_bars"] = has_bars
            pit_info["has_financials"] = has_financials
            pit_info["has_sector_data"] = has_sector_data
            pit_info["latest_trade_date"] = latest_trade_date
            pit_info["ready"] = bool(
                has_bars or has_financials or has_sector_data or pit_info["parquet_files"] > 0
            )
            if pit_info["ready"]:
                suffix = f"（最新交易日 {latest_trade_date}）" if latest_trade_date else ""
                pit_info["detail"] = f"PIT 湖就绪{suffix}"
            else:
                pit_info["detail"] = "本地 PIT 湖已连接但暂无行情/财务记录"
        except sqlite3.Error as exc:
            log.warning("rsi_live_bridge_pit_probe_failed err=%s", type(exc).__name__)
            pit_info["detail"] = "本地 PIT 湖读取失败"
        finally:
            conn.close()
    elif pit_info["parquet_files"] > 0:
        pit_info["ready"] = True
        pit_info["detail"] = f"本地 Parquet 湖就绪（{pit_info['parquet_files']} 个文件）"
    elif denied:
        pit_info["detail"] = "当前租户无本地 PIT 湖访问权限"

    forecast_ledger_present = False
    if root_path is not None:
        ledger_path = root_path / FORECAST_LEDGER_DB_FILENAME
        forecast_ledger_present = not _is_reparse(ledger_path) and ledger_path.is_file()

    pit_ready = bool(pit_info["ready"])
    monthly_ready = bool(monthly_info["ready"])
    if pit_ready:
        status = "ready"
        primary_origin = "local_pit_lake"
    elif monthly_ready:
        status = "partial"
        primary_origin = "workdisk_monthly"
    else:
        status = "unavailable"
        primary_origin = "unavailable"

    return {
        "status": status,
        "primary_origin": primary_origin,
        "available_sources": [pit_info, monthly_info],
        "readiness": {
            "local_pit_lake": pit_ready,
            "workdisk_monthly": monthly_ready,
            "company_prefill": bool(pit_info["has_bars"] or pit_info["has_financials"]),
            "sector_rotation": bool(pit_info["has_sector_data"] or monthly_ready),
            "forecast_hints": bool(forecast_ledger_present and (pit_ready or monthly_ready)),
        },
        "pit_lake_ready": pit_ready,
        "pit_lake_latest_trade_date": pit_info["latest_trade_date"],
        "monthly_batch_count": int(monthly_info["batch_count"]),
        "monthly_receipt_count": int(monthly_info["receipt_count"]),
        "forecast_ledger_present": forecast_ledger_present,
        "checked_at": _utc_now_iso(),
        "read_only": True,
    }


def _invoke_callable(fn: Callable[..., Any], **kwargs: Any) -> Any:
    """Invoke an injectable callback with flexible keyword or positional support."""
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return fn(**kwargs)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if has_var_kw:
        return fn(**kwargs)
    accepted = {k: v for k, v in kwargs.items() if k in params}
    if accepted:
        return fn(**accepted)
    positional_vals = list(kwargs.values())[: len(params)]
    return fn(*positional_vals)


def _query_company_from_local_pit(
    store: Any, *, symbol: str, as_of: str | None
) -> dict[str, Any] | None:
    """Read real latest close price and disclosed financials from local PIT SQLite."""
    conn, _db_path, _denied = _open_best_pit_connection(store)
    if conn is None:
        return None

    result: dict[str, Any] = {
        "data_origin": "local_pit_lake",
        "provenance": [],
    }
    found_any = False
    try:
        tables = _list_tables(conn)

        if "dim_assets" in tables:
            name_row = conn.execute(
                "SELECT name FROM dim_assets WHERE symbol = ? LIMIT 1",
                (symbol,),
            ).fetchone()
            if name_row is not None and name_row["name"]:
                result["company_name"] = str(name_row["name"]).strip()

        if "bars_daily_raw" in tables:
            clauses = ["symbol = ?"]
            sql_params: list[Any] = [symbol]
            if as_of is not None:
                clauses.append("trade_date <= ?")
                clauses.append("(available_at IS NULL OR available_at <= ?)")
                sql_params.extend([as_of, as_of])
            bar_row = conn.execute(
                f"""
                SELECT trade_date, close, pe_ttm, pb_mrq, source, available_at
                FROM bars_daily_raw
                WHERE {' AND '.join(clauses)}
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                sql_params,
            ).fetchone()
            if bar_row is not None:
                close_px = _opt_finite_float(bar_row["close"])
                if close_px is not None and close_px > 0:
                    result["current_price"] = close_px
                    result["price_date"] = str(bar_row["trade_date"])
                    found_any = True
                    result["provenance"].append(
                        {
                            "field": "current_price",
                            "source": "local_pit_lake:bars_daily_raw",
                            "observed_at": str(bar_row["trade_date"]),
                            "raw_source": str(bar_row["source"] or ""),
                        }
                    )
                pe_val = _opt_finite_float(bar_row["pe_ttm"])
                if pe_val is not None and pe_val > 0:
                    result["pe_ttm"] = pe_val
                pb_val = _opt_finite_float(bar_row["pb_mrq"])
                if pb_val is not None and pb_val > 0:
                    result["pb_mrq"] = pb_val

        if "financial_records_pit" in tables:
            fin_clauses = ["symbol = ?"]
            fin_params: list[Any] = [symbol]
            if as_of is not None:
                fin_clauses.append("available_at <= ?")
                fin_clauses.append("business_date <= ?")
                fin_params.extend([as_of, as_of])
            fin_rows = conn.execute(
                f"""
                SELECT business_date, available_at, report_type, roe_avg,
                       net_profit, np_margin, gp_margin, eps_ttm, raw_json, source
                FROM financial_records_pit
                WHERE {' AND '.join(fin_clauses)}
                ORDER BY business_date DESC, available_at DESC
                LIMIT 12
                """,
                fin_params,
            ).fetchall()

            for row in fin_rows:
                rj: dict[str, Any] = {}
                raw_txt = row["raw_json"]
                if isinstance(raw_txt, str) and raw_txt.strip():
                    try:
                        parsed = json.loads(raw_txt)
                        if isinstance(parsed, dict):
                            rj = parsed
                    except ValueError:
                        rj = {}

                obs = str(row["available_at"] or row["business_date"] or "")
                period = str(row["business_date"] or "")
                raw_src = str(row["source"] or "")

                if "revenue" not in result:
                    rev = _opt_finite_float(rj.get("revenue")) or _opt_finite_float(
                        rj.get("total_revenue")
                    )
                    if rev is not None and rev > 0:
                        result["revenue"] = rev
                        found_any = True
                        result["provenance"].append(
                            {
                                "field": "revenue",
                                "source": "local_pit_lake:financial_records_pit",
                                "report_period": period,
                                "observed_at": obs,
                                "raw_source": raw_src,
                            }
                        )

                if "gross_margin" not in result:
                    gm = _normalize_margin_ratio(rj.get("gross_margin_pct"), is_pct_hint=True)
                    if gm is None:
                        gm = _normalize_margin_ratio(rj.get("gross_margin"))
                    if gm is None:
                        gm = _normalize_margin_ratio(row["gp_margin"])
                    if gm is not None:
                        result["gross_margin"] = gm
                        found_any = True
                        result["provenance"].append(
                            {
                                "field": "gross_margin",
                                "source": "local_pit_lake:financial_records_pit",
                                "report_period": period,
                                "observed_at": obs,
                                "raw_source": raw_src,
                            }
                        )

                if "diluted_shares" not in result:
                    shares = (
                        _opt_finite_float(rj.get("diluted_shares"))
                        or _opt_finite_float(rj.get("total_shares"))
                        or _opt_finite_float(rj.get("shares"))
                    )
                    if shares is not None and shares > 0:
                        result["diluted_shares"] = shares
                        found_any = True
                        result["provenance"].append(
                            {
                                "field": "diluted_shares",
                                "source": "local_pit_lake:financial_records_pit",
                                "report_period": period,
                                "observed_at": obs,
                                "raw_source": raw_src,
                            }
                        )

                if "operating_cashflow" not in result:
                    ocf = _opt_finite_float(rj.get("operating_cashflow")) or _opt_finite_float(
                        rj.get("ocf")
                    )
                    if ocf is None:
                        ocf_ps = _opt_finite_float(rj.get("ocf_ps"))
                        shares_known = _opt_finite_float(result.get("diluted_shares"))
                        if ocf_ps is not None and shares_known is not None and shares_known > 0:
                            ocf = ocf_ps * shares_known
                    if ocf is not None:
                        result["operating_cashflow"] = ocf
                        found_any = True
                        result["provenance"].append(
                            {
                                "field": "operating_cashflow",
                                "source": "local_pit_lake:financial_records_pit",
                                "report_period": period,
                                "observed_at": obs,
                                "raw_source": raw_src,
                            }
                        )

                if "opening_cash" not in result:
                    cash = (
                        _opt_finite_float(rj.get("opening_cash"))
                        or _opt_finite_float(rj.get("cash_and_equivalents"))
                        or _opt_finite_float(rj.get("cash"))
                    )
                    if cash is not None and cash >= 0:
                        result["opening_cash"] = cash

                if "opening_debt" not in result:
                    debt = _opt_finite_float(rj.get("opening_debt")) or _opt_finite_float(
                        rj.get("total_debt")
                    )
                    if debt is not None and debt >= 0:
                        result["opening_debt"] = debt

                if "net_debt" not in result:
                    nd = _opt_finite_float(rj.get("net_debt"))
                    if nd is None and "opening_debt" in result and "opening_cash" in result:
                        nd = float(result["opening_debt"]) - float(result["opening_cash"])
                    if nd is not None:
                        result["net_debt"] = nd
                        found_any = True
                        result["provenance"].append(
                            {
                                "field": "net_debt",
                                "source": "local_pit_lake:financial_records_pit",
                                "report_period": period,
                                "observed_at": obs,
                                "raw_source": raw_src,
                            }
                        )

    except sqlite3.Error as exc:
        log.warning(
            "rsi_live_bridge_company_pit_query_failed symbol=%s err=%s",
            symbol,
            type(exc).__name__,
        )
        return None
    finally:
        conn.close()

    return result if found_any else None


def prefill_company_valuation_from_local(
    store: Any,
    *,
    symbol: str,
    as_of: str | None = None,
    pit_lookup: Callable[..., Mapping[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Look up real local PIT close price & financials for P6 3-statement valuation.

    NEVER invents fake prices or financials when local records are missing.
    """
    norm_symbol = _validate_symbol(symbol)
    clean_as_of = _validate_iso_date(as_of, "as_of") if as_of is not None else None

    raw_snapshot: Mapping[str, Any] | None = None
    if pit_lookup is not None:
        raw_snapshot = _invoke_callable(pit_lookup, symbol=norm_symbol, as_of=clean_as_of)
    else:
        raw_snapshot = _query_company_from_local_pit(store, symbol=norm_symbol, as_of=clean_as_of)

    if not isinstance(raw_snapshot, Mapping) or not raw_snapshot:
        return {
            "symbol": norm_symbol,
            "as_of": clean_as_of,
            "data_origin": "unavailable",
            "found": False,
            "complete": False,
            "missing_fields": list(REQUIRED_COMPANY_FIELDS),
            "model_inputs": {},
            "provenance": [],
        }

    model_inputs: dict[str, Any] = {}
    provenance: list[dict[str, Any]] = []
    raw_prov = raw_snapshot.get("provenance")
    if isinstance(raw_prov, Sequence) and not isinstance(raw_prov, (str, bytes)):
        for item in raw_prov:
            if isinstance(item, Mapping):
                provenance.append(dict(item))

    # 1. current_price (must be strictly positive)
    price = (
        _opt_finite_float(raw_snapshot.get("current_price"))
        or _opt_finite_float(raw_snapshot.get("close"))
        or _opt_finite_float(raw_snapshot.get("close_price"))
    )
    if price is not None and price > 0:
        model_inputs["current_price"] = round(price, 4)

    # 2. diluted_shares (must be strictly positive)
    shares = (
        _opt_finite_float(raw_snapshot.get("diluted_shares"))
        or _opt_finite_float(raw_snapshot.get("total_shares"))
        or _opt_finite_float(raw_snapshot.get("shares"))
    )
    if shares is not None and shares > 0:
        model_inputs["diluted_shares"] = round(shares, 4)

    # 3. revenue (must be strictly positive)
    revenue = _opt_finite_float(raw_snapshot.get("revenue")) or _opt_finite_float(
        raw_snapshot.get("total_revenue")
    )
    if revenue is not None and revenue > 0:
        model_inputs["revenue"] = round(revenue, 4)

    # 4. gross_margin (normalized ratio in [0, 1])
    gross_margin = _normalize_margin_ratio(raw_snapshot.get("gross_margin"))
    if gross_margin is None and "gross_margin_pct" in raw_snapshot:
        gross_margin = _normalize_margin_ratio(
            raw_snapshot.get("gross_margin_pct"), is_pct_hint=True
        )
    if gross_margin is None and "gp_margin" in raw_snapshot:
        gross_margin = _normalize_margin_ratio(raw_snapshot.get("gp_margin"))
    if gross_margin is not None:
        model_inputs["gross_margin"] = round(gross_margin, 6)

    # 5. operating_cashflow
    ocf = (
        _opt_finite_float(raw_snapshot.get("operating_cashflow"))
        or _opt_finite_float(raw_snapshot.get("operating_cash_flow"))
        or _opt_finite_float(raw_snapshot.get("ocf"))
    )
    if ocf is None and "diluted_shares" in model_inputs:
        ocf_ps = _opt_finite_float(raw_snapshot.get("ocf_per_share")) or _opt_finite_float(
            raw_snapshot.get("ocf_ps")
        )
        if ocf_ps is not None:
            ocf = ocf_ps * float(model_inputs["diluted_shares"])
    if ocf is not None:
        model_inputs["operating_cashflow"] = round(ocf, 4)

    # 6. net_debt (direct or total_debt - cash)
    opening_cash = _opt_finite_float(raw_snapshot.get("opening_cash"))
    if opening_cash is None:
        opening_cash = _opt_finite_float(raw_snapshot.get("cash"))
    opening_debt = _opt_finite_float(raw_snapshot.get("opening_debt"))
    if opening_debt is None:
        opening_debt = _opt_finite_float(raw_snapshot.get("total_debt"))

    net_debt = _opt_finite_float(raw_snapshot.get("net_debt"))
    if net_debt is None and opening_debt is not None and opening_cash is not None:
        net_debt = opening_debt - opening_cash
    if net_debt is not None:
        model_inputs["net_debt"] = round(net_debt, 4)

    if opening_cash is not None and opening_cash >= 0:
        model_inputs["opening_cash"] = round(opening_cash, 4)
    if opening_debt is not None and opening_debt >= 0:
        model_inputs["opening_debt"] = round(opening_debt, 4)

    company_name = raw_snapshot.get("company_name")
    if isinstance(company_name, str) and company_name.strip():
        model_inputs["company_name"] = company_name.strip()

    missing_fields = [f for f in REQUIRED_COMPANY_FIELDS if f not in model_inputs]
    found_core_count = len(REQUIRED_COMPANY_FIELDS) - len(missing_fields)
    found = found_core_count > 0
    complete = len(missing_fields) == 0

    raw_origin = str(raw_snapshot.get("data_origin") or "").strip()
    if not found:
        data_origin = "unavailable"
    elif raw_origin in VALID_DATA_ORIGINS and raw_origin != "unavailable":
        data_origin = raw_origin
    else:
        data_origin = "local_pit_lake"

    if found and not provenance:
        observed_default = str(
            raw_snapshot.get("observed_at") or raw_snapshot.get("price_date") or clean_as_of or ""
        )
        source_default = str(raw_snapshot.get("source_ref") or f"{data_origin}:{norm_symbol}")
        for field in REQUIRED_COMPANY_FIELDS:
            if field in model_inputs:
                provenance.append(
                    {
                        "field": field,
                        "source": source_default,
                        "observed_at": observed_default or None,
                    }
                )

    return {
        "symbol": norm_symbol,
        "as_of": clean_as_of
        or (
            str(raw_snapshot["price_date"])
            if isinstance(raw_snapshot.get("price_date"), str)
            else None
        ),
        "data_origin": data_origin,
        "found": found,
        "complete": complete,
        "missing_fields": missing_fields,
        "model_inputs": model_inputs,
        "provenance": provenance,
    }


def _load_sector_panels_from_local_store(
    store: Any, *, months: int
) -> tuple[list[dict[str, Any]], str]:
    """Read real monthly sector panels from local PIT SQLite or monthly facts DB."""
    # 1. Local PIT lake dedicated table `sector_monthly_panel` if present
    conn, _db_path, _denied = _open_best_pit_connection(store)
    if conn is not None:
        try:
            tables = _list_tables(conn)
            if "sector_monthly_panel" in tables:
                rows = conn.execute("""
                    SELECT period, sector_code, sector_name, prosperity,
                           earnings_revision, valuation_pct, momentum,
                           period_return, available_at
                    FROM sector_monthly_panel
                    ORDER BY period ASC, sector_code ASC
                    """).fetchall()
                if rows:
                    return [dict(r) for r in rows], "local_pit_lake"
        except sqlite3.Error as exc:
            log.warning("rsi_live_bridge_sector_pit_query_failed err=%s", type(exc).__name__)
        finally:
            conn.close()

    # 2. Local monthly facts SQLite (`rsi_monthly_facts.sqlite3`)
    root_path = _store_root(store)
    if root_path is not None:
        monthly_db = root_path / MONTHLY_DB_FILENAME
        m_conn = _open_ro_sqlite(monthly_db)
        if m_conn is not None:
            try:
                tables = _list_tables(m_conn)
                if "monthly_batches" in tables:
                    b_rows = m_conn.execute(
                        "SELECT market, field, batch_json FROM monthly_batches ORDER BY id ASC"
                    ).fetchall()
                    # Reassemble per-(period, market) records if all 5 fields exist
                    bucket: dict[tuple[str, str], dict[str, Any]] = {}
                    for b_row in b_rows:
                        market = str(b_row["market"] or "").strip()
                        field = str(b_row["field"] or "").strip()
                        if field not in (
                            "prosperity",
                            "earnings_revision",
                            "valuation_pct",
                            "momentum",
                            "period_return",
                        ):
                            continue
                        try:
                            doc = json.loads(str(b_row["batch_json"] or "{}"))
                        except ValueError:
                            continue
                        facts = doc.get("facts") if isinstance(doc, dict) else None
                        if not isinstance(facts, list):
                            continue
                        for fact in facts:
                            if not isinstance(fact, Mapping):
                                continue
                            raw_date = str(
                                fact.get("effective_date") or fact.get("business_date") or ""
                            ).strip()
                            period = raw_date[:7]
                            if not _PERIOD_RE.fullmatch(period):
                                continue
                            val = _opt_finite_float(fact.get("value"))
                            if val is None:
                                continue
                            rec = bucket.setdefault(
                                (period, market),
                                {
                                    "period": period,
                                    "sector_code": market,
                                    "sector_name": market,
                                },
                            )
                            rec[field] = val
                            if fact.get("available_at"):
                                rec["available_at"] = str(fact["available_at"])
                    if bucket:
                        ordered = [bucket[k] for k in sorted(bucket.keys())]
                        return ordered, "workdisk_monthly"
            except sqlite3.Error as exc:
                log.warning(
                    "rsi_live_bridge_sector_monthly_query_failed err=%s",
                    type(exc).__name__,
                )
            finally:
                m_conn.close()

    return [], "unavailable"


def _row_has_lookahead_leak(rec: Mapping[str, Any], period: str) -> bool:
    """Reject any row whose disclosure timestamp lies strictly after the trade period."""
    available_at = rec.get("available_at")
    if not isinstance(available_at, str) or not available_at.strip():
        return False
    avail_ym = available_at.strip()[:7]
    return bool(_PERIOD_RE.fullmatch(avail_ym) and avail_ym > period)


def load_live_sector_rotation_panel(
    store: Any,
    *,
    months: int = 24,
    panel_loader: Callable[..., Any] | None = None,
    run_backtest: bool = True,
    top_k: int = 3,
    fee_bps: float = 15.0,
    weighting_mode: str = "equal",
    weights: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Load real monthly sector rotation panels, verify T-1 structure, and optionally backtest.

    If insufficient real sector history exists on disk, honestly returns
    `status="insufficient_local_data"` with exact `available_months` and `missing_sectors`,
    and NEVER silently substitutes synthetic/demo data as live data.
    """
    if isinstance(months, bool) or not isinstance(months, int) or months < 2 or months > 120:
        raise ValueError("months must be an integer between 2 and 120")

    data_origin = "unavailable"
    raw_rows: list[dict[str, Any]] = []
    expected_sectors: list[str] = []

    if panel_loader is not None:
        loaded = _invoke_callable(panel_loader, store=store, months=months)
        if isinstance(loaded, Mapping):
            maybe_origin = str(loaded.get("data_origin") or "").strip()
            if maybe_origin in VALID_DATA_ORIGINS:
                data_origin = maybe_origin
            maybe_rows = loaded.get("panels") or loaded.get("rows") or []
            if isinstance(maybe_rows, Sequence) and not isinstance(maybe_rows, (str, bytes)):
                raw_rows = [dict(r) for r in maybe_rows if isinstance(r, Mapping)]
            maybe_expected = loaded.get("expected_sectors") or []
            if isinstance(maybe_expected, Sequence) and not isinstance(
                maybe_expected, (str, bytes)
            ):
                expected_sectors = [str(s).strip() for s in maybe_expected if str(s).strip()]
            if data_origin == "unavailable" and raw_rows:
                data_origin = "local_pit_lake"
        elif isinstance(loaded, Sequence) and not isinstance(loaded, (str, bytes)):
            raw_rows = [dict(r) for r in loaded if isinstance(r, Mapping)]
            if raw_rows:
                data_origin = "local_pit_lake"
    else:
        raw_rows, data_origin = _load_sector_panels_from_local_store(store, months=months)

    by_period: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    observed_sectors: set[str] = set()
    incomplete_sectors: set[str] = set()
    lookahead_rejected = 0

    for rec in raw_rows:
        period = str(rec.get("period") or rec.get("date") or "").strip()
        if len(period) >= 7:
            period_ym = period[:7]
        else:
            period_ym = period
        code = str(rec.get("sector_code") or rec.get("sector") or "").strip()
        name = str(rec.get("sector_name") or code).strip()
        if code:
            observed_sectors.add(code)
        if not period_ym or not code:
            continue
        if _row_has_lookahead_leak(rec, period_ym):
            lookahead_rejected += 1
            incomplete_sectors.add(code)
            continue

        ret_raw = rec.get("period_return")
        if ret_raw is None:
            ret_raw = rec.get("return")
        ret_val = _opt_finite_float(ret_raw)
        dim_vals = {dim: _opt_finite_float(rec.get(dim)) for dim in sector_rotation.FOUR_DIM_KEYS}
        if ret_val is None or any(v is None for v in dim_vals.values()):
            incomplete_sectors.add(code)
            continue

        by_period[period_ym][code] = {
            "period": period_ym,
            "sector_code": code,
            "sector_name": name,
            "prosperity": float(dim_vals["prosperity"]),  # type: ignore[arg-type]
            "earnings_revision": float(dim_vals["earnings_revision"]),  # type: ignore[arg-type]
            "valuation_pct": float(dim_vals["valuation_pct"]),  # type: ignore[arg-type]
            "momentum": float(dim_vals["momentum"]),  # type: ignore[arg-type]
            "period_return": float(ret_val),
        }

    all_periods = sorted(by_period.keys())
    selected_periods = all_periods[-months:] if len(all_periods) > months else all_periods
    available_months = len(selected_periods)

    # Identify sectors missing coverage across selected periods or absent from expected list
    universe_check = set(expected_sectors) if expected_sectors else set(observed_sectors)
    if not universe_check:
        missing_sectors = list(DEFAULT_TRACKED_SECTORS)
    else:
        missing_set = set(incomplete_sectors)
        for sec in universe_check:
            covered = sum(1 for p in selected_periods if sec in by_period[p])
            if covered < available_months or available_months == 0:
                missing_set.add(sec)
        missing_sectors = sorted(missing_set)

    valid_panels: list[dict[str, Any]] = []
    complete_sectors: set[str] = set()
    if selected_periods:
        common = set(by_period[selected_periods[0]].keys())
        for p in selected_periods[1:]:
            common &= set(by_period[p].keys())
        complete_sectors = common
        for p in selected_periods:
            for code in sorted(by_period[p].keys()):
                valid_panels.append(by_period[p][code])

    # Insufficient real data gate — NEVER fabricate synthetic panels
    if available_months < months or available_months < 2 or len(complete_sectors) < 2:
        return {
            "status": "insufficient_local_data",
            "data_origin": data_origin if raw_rows else "unavailable",
            "pit_alignment": "strict_t_minus_1",
            "required_months": months,
            "available_months": available_months,
            "sector_count": len(complete_sectors),
            "missing_sectors": missing_sectors,
            "lookahead_rejected_rows": lookahead_rejected,
            "periods": selected_periods,
            "sector_panels": valid_panels,
            "backtest": None,
            "synthetic_fallback_used": False,
        }

    backtest_result: dict[str, Any] | None = None
    if run_backtest:
        effective_top_k = min(int(top_k), len(complete_sectors))
        backtest_result = sector_rotation.run_sector_rotation_backtest(
            valid_panels,
            top_k=max(1, effective_top_k),
            weights=weights,
            fee_bps=fee_bps,
            rebalance_freq="monthly",
            weighting_mode=weighting_mode,
            mode="live_local_pit",
        )

    return {
        "status": "ok",
        "data_origin": data_origin,
        "pit_alignment": "strict_t_minus_1",
        "required_months": months,
        "available_months": available_months,
        "sector_count": len(complete_sectors),
        "sectors": sorted(complete_sectors),
        "missing_sectors": missing_sectors,
        "lookahead_rejected_rows": lookahead_rejected,
        "periods": selected_periods,
        "sector_panels": valid_panels,
        "backtest": backtest_result,
        "synthetic_fallback_used": False,
    }


def _lookup_metric_from_local_pit(
    conn: sqlite3.Connection | None,
    tables: set[str],
    *,
    symbol: str,
    metric: str,
    after_date: str,
    as_of: str,
) -> dict[str, Any] | None:
    """Strictly read-only PIT lookup for a forecast metric observed strictly after `after_date`."""
    if conn is None:
        return None
    norm_symbol = symbol.strip().upper()
    try:
        if metric in ("target_price", "pe_multiple") and "bars_daily_raw" in tables:
            col = "close" if metric == "target_price" else "pe_ttm"
            row = conn.execute(
                f"""
                SELECT trade_date, {col} AS val, source
                FROM bars_daily_raw
                WHERE symbol = ?
                  AND trade_date > ?
                  AND trade_date <= ?
                  AND (available_at IS NULL OR available_at <= ?)
                  AND {col} IS NOT NULL
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (norm_symbol, after_date, as_of, as_of),
            ).fetchone()
            if row is not None:
                val = _opt_finite_float(row["val"])
                if val is not None:
                    obs = str(row["trade_date"])
                    return {
                        "actual_value": val,
                        "observed_at": obs,
                        "source_ref": f"local_pit_lake:bars_daily_raw:{norm_symbol}:{obs}",
                        "data_origin": "local_pit_lake",
                    }

        if (
            metric
            in (
                "revenue",
                "net_profit",
                "gross_margin",
                "operating_cashflow",
                "dividend_yield",
            )
            and "financial_records_pit" in tables
        ):
            rows = conn.execute(
                """
                SELECT business_date, available_at, net_profit, gp_margin,
                       cash_div_ps, raw_json, source
                FROM financial_records_pit
                WHERE symbol = ?
                  AND available_at > ?
                  AND available_at <= ?
                ORDER BY available_at DESC, business_date DESC
                LIMIT 8
                """,
                (norm_symbol, after_date, as_of),
            ).fetchall()
            for row in rows:
                rj: dict[str, Any] = {}
                raw_txt = row["raw_json"]
                if isinstance(raw_txt, str) and raw_txt.strip():
                    try:
                        parsed = json.loads(raw_txt)
                        if isinstance(parsed, dict):
                            rj = parsed
                    except ValueError:
                        rj = {}
                obs = str(row["available_at"])
                bdate = str(row["business_date"])
                val: float | None = None
                if metric == "revenue":
                    val = _opt_finite_float(rj.get("revenue")) or _opt_finite_float(
                        rj.get("total_revenue")
                    )
                elif metric == "net_profit":
                    val = _opt_finite_float(rj.get("parent_netprofit")) or _opt_finite_float(
                        row["net_profit"]
                    )
                elif metric == "gross_margin":
                    val = _normalize_margin_ratio(rj.get("gross_margin_pct"), is_pct_hint=True)
                    if val is None:
                        val = _normalize_margin_ratio(rj.get("gross_margin"))
                    if val is None:
                        val = _normalize_margin_ratio(row["gp_margin"])
                elif metric == "operating_cashflow":
                    val = _opt_finite_float(rj.get("operating_cashflow")) or _opt_finite_float(
                        rj.get("ocf")
                    )
                elif metric == "dividend_yield":
                    val = _opt_finite_float(rj.get("dividend_yield"))
                if val is not None:
                    return {
                        "actual_value": val,
                        "observed_at": obs,
                        "source_ref": f"local_pit_lake:financial_records_pit:{norm_symbol}:{bdate}",
                        "data_origin": "local_pit_lake",
                    }
    except sqlite3.Error as exc:
        log.warning(
            "rsi_live_bridge_forecast_pit_lookup_failed symbol=%s metric=%s err=%s",
            norm_symbol,
            metric,
            type(exc).__name__,
        )
        return None
    return None


def _is_strictly_after_creation(observed_at: str, created_at: str, as_of: str) -> bool:
    """Enforce zero-lookahead & post-creation observation timing."""
    obs_date = observed_at.strip()[:10]
    created_date = created_at.strip()[:10]
    try:
        date.fromisoformat(obs_date)
    except ValueError:
        return False
    if obs_date > as_of:
        return False
    if obs_date > created_date:
        return True
    if obs_date == created_date and len(observed_at.strip()) > 10 and len(created_at.strip()) > 10:
        return observed_at.strip() > created_at.strip()
    return False


def scan_forecast_settlement_hints(
    store: Any,
    *,
    owner: str,
    as_of: str | None = None,
    metric_lookup: Callable[..., Mapping[str, Any] | None] | None = None,
) -> dict[str, Any]:
    """Scan an owner's open forecasts and propose read-only settlement hints.

    Strictly tenant-isolated (`WHERE f.owner = ?`), 100% read-only (`?mode=ro`),
    and NEVER auto-settles or mutates `rsi_forecast_ledger.sqlite3`.
    """
    clean_owner = _validate_owner(owner)
    today_iso = (
        datetime.now(UTC).date().isoformat()
        if as_of is None
        else _validate_iso_date(as_of, "as_of")
    )

    root_path = _store_root(store)
    ledger_path = (root_path / FORECAST_LEDGER_DB_FILENAME) if root_path is not None else None

    if ledger_path is None or _is_reparse(ledger_path) or not ledger_path.is_file():
        return {
            "status": "ok",
            "owner": clean_owner,
            "as_of": today_iso,
            "data_origin": "unavailable",
            "open_forecast_count": 0,
            "overdue_count": 0,
            "hint_ready_count": 0,
            "auto_settled": False,
            "requires_human_confirm": True,
            "hints": [],
        }

    ledger_conn = _open_ro_sqlite(ledger_path)
    if ledger_conn is None:
        return {
            "status": "ok",
            "owner": clean_owner,
            "as_of": today_iso,
            "data_origin": "unavailable",
            "open_forecast_count": 0,
            "overdue_count": 0,
            "hint_ready_count": 0,
            "auto_settled": False,
            "requires_human_confirm": True,
            "hints": [],
        }

    open_rows: list[sqlite3.Row] = []
    try:
        tables = _list_tables(ledger_conn)
        if "forecasts" in tables and "forecast_settlements" in tables:
            open_rows = ledger_conn.execute(
                """
                SELECT f.id, f.owner, f.symbol, f.entity_name, f.metric, f.unit,
                       f.horizon_date, f.base_value, f.bull_value, f.bear_value,
                       f.baseline_value, f.created_at
                FROM forecasts f
                LEFT JOIN forecast_settlements s ON s.forecast_id = f.id
                WHERE f.owner = ? AND s.id IS NULL
                ORDER BY f.horizon_date ASC, f.created_at ASC
                """,
                (clean_owner,),
            ).fetchall()
    except sqlite3.Error as exc:
        log.warning(
            "rsi_live_bridge_forecast_scan_failed owner=%s err=%s",
            clean_owner,
            type(exc).__name__,
        )
        open_rows = []
    finally:
        ledger_conn.close()

    pit_conn: sqlite3.Connection | None = None
    pit_tables: set[str] = set()
    if metric_lookup is None and open_rows:
        pit_conn, _pit_path, _denied = _open_best_pit_connection(store)
        if pit_conn is not None:
            pit_tables = _list_tables(pit_conn)

    hints: list[dict[str, Any]] = []
    overdue_count = 0
    hint_ready_count = 0
    origins_seen: set[str] = set()

    try:
        for row in open_rows:
            forecast_id = str(row["id"])
            symbol = str(row["symbol"])
            metric = str(row["metric"])
            horizon_date = str(row["horizon_date"])
            created_at = str(row["created_at"])
            created_date = created_at[:10]
            overdue = bool(horizon_date < today_iso)
            if overdue:
                overdue_count += 1

            raw_match: Mapping[str, Any] | None = None
            if metric_lookup is not None:
                raw_match = _invoke_callable(
                    metric_lookup,
                    symbol=symbol,
                    metric=metric,
                    after_date=created_date,
                    as_of=today_iso,
                    forecast_id=forecast_id,
                )
            else:
                raw_match = _lookup_metric_from_local_pit(
                    pit_conn,
                    pit_tables,
                    symbol=symbol,
                    metric=metric,
                    after_date=created_date,
                    as_of=today_iso,
                )

            suggested_actual: float | None = None
            observed_at: str | None = None
            source_ref: str | None = None
            item_origin = "unavailable"
            reason = "local_data_unavailable"

            if isinstance(raw_match, Mapping):
                val = _opt_finite_float(
                    raw_match.get("suggested_actual")
                    if raw_match.get("suggested_actual") is not None
                    else raw_match.get("actual_value")
                )
                if val is None:
                    val = _opt_finite_float(raw_match.get("value"))
                obs = str(raw_match.get("observed_at") or "").strip()
                if val is not None and obs:
                    if _is_strictly_after_creation(obs, created_at, today_iso):
                        suggested_actual = round(val, 6)
                        observed_at = obs
                        source_ref = str(
                            raw_match.get("source_ref") or f"local_pit_lake:{symbol}:{metric}:{obs}"
                        )
                        maybe_origin = str(raw_match.get("data_origin") or "").strip()
                        item_origin = (
                            maybe_origin
                            if maybe_origin in VALID_DATA_ORIGINS and maybe_origin != "unavailable"
                            else "local_pit_lake"
                        )
                        origins_seen.add(item_origin)
                        hint_ready_count += 1
                        reason = "matched_local_pit"
                    else:
                        reason = "no_post_creation_observation"

            hints.append(
                {
                    "forecast_id": forecast_id,
                    "symbol": symbol,
                    "entity_name": str(row["entity_name"] or ""),
                    "metric": metric,
                    "unit": str(row["unit"] or ""),
                    "base_value": float(row["base_value"]),
                    "horizon_date": horizon_date,
                    "created_at": created_at,
                    "overdue": overdue,
                    "suggested_actual": suggested_actual,
                    "observed_at": observed_at,
                    "source_ref": source_ref,
                    "data_origin": item_origin,
                    "auto_settled": False,
                    "requires_human_confirm": True,
                    "reason": reason,
                }
            )
    finally:
        if pit_conn is not None:
            pit_conn.close()

    if "local_pit_lake" in origins_seen:
        overall_origin = "local_pit_lake"
    elif "workdisk_monthly" in origins_seen:
        overall_origin = "workdisk_monthly"
    else:
        overall_origin = "unavailable"

    return {
        "status": "ok",
        "owner": clean_owner,
        "as_of": today_iso,
        "data_origin": overall_origin,
        "open_forecast_count": len(hints),
        "overdue_count": overdue_count,
        "hint_ready_count": hint_ready_count,
        "auto_settled": False,
        "requires_human_confirm": True,
        "hints": hints,
    }
