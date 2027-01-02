"""Read-only RWB Research MCP Server (Streamable HTTP JSON-RPC 2.0) & unified tool registry.

Security contract:
- Strictly read-only: ``LIVE_EXECUTION_ENABLED = 0`` across all tools and protocol responses.
  Never places orders, mutates source code, reads secrets, or contacts ports 8443/8097.
- Loopback + dual-auth fail-closed gate on ``/api/research/paperclip/mcp*``:
  1. Client host MUST be loopback (``127.0.0.1``, ``::1``, ``localhost``, ``testclient``).
  2. Caller MUST satisfy either:
     - ``Authorization: Bearer <token>`` matching ``ensure_mcp_bearer_token()`` in constant time; OR
     - Authenticated primary RWB principal via ``_resolve_store_and_owner``.
  Otherwise returns HTTP ``403`` with ``Cache-Control: private, no-store``.
- Never logs raw bearer tokens or stack traces to callers.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import math
import os
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from ..rsi_evolution_lab.pilot_a_dividend import run_pilot_a
from ..rsi_evolution_lab.pilot_b_national_etf import (
    CORE_BROAD_ETFS,
    HS300_ETFS,
    PilotBDataError,
    run_pilot_b,
)
from ..rsi_kline_annotator.engine import (
    DataSourcePaths,
    KlineAnnotatorError,
    analyze_symbol_kline,
    normalize_symbol,
    validate_as_of,
)
from ..store import StoreError
from .routes import _resolve_store_and_owner

try:
    import polars as pl
except ImportError:  # pragma: no cover - optional dependency guard
    pl = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

LIVE_EXECUTION_ENABLED: Final[int] = 0
MCP_PROTOCOL_VERSION: Final[str] = "2025-03-26"
MCP_SERVER_INFO: Final[dict[str, str]] = {
    "name": "rwb-research-mcp",
    "version": "1.0.0",
}
MCP_CAPABILITIES: Final[dict[str, Any]] = {
    "tools": {"listChanged": False},
}

DEFAULT_MCP_TOKEN_PATH: Final[Path] = (
    Path.home() / ".research-workbench" / "paperclip" / "rwb-mcp-token"
)
MCP_TOKEN_ENV: Final[str] = "RWB_PAPERCLIP_MCP_TOKEN"
_LOOPBACK_HOSTS: Final[frozenset[str]] = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})

DEFAULT_WORKDISK_BRONZE_DIR: Final[Path] = Path(
    "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/bronze"
)
DEFAULT_WORKDISK_SILVER_DIR: Final[Path] = Path(
    "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/silver"
)
DEFAULT_HSSCSOY_TIMING_DIR: Final[Path] = Path("/Volumes/WorkDisk/Data/RWB/hsscsoy-timing")

_DEFAULT_MACRO_HIGHLIGHTS: Final[tuple[str, ...]] = (
    "US_FED_FUNDS_EFF",
    "US_BOND_10Y",
    "US_BOND_2Y",
    "CN_BOND_10Y",
    "CN_BOND_2Y",
    "CN_US_10Y_SPREAD",
    "CN_M1_M2_SCISSORS",
    "CN_PMI_MFG",
    "CN_CPI_YOY",
    "US_VIX_INDEX",
    "CN_MARGIN_BALANCE_TOTAL_YI",
    "HK_SOUTHBOUND_NET_BUY",
)

_LOOKAHEAD_RISK_PATTERNS: Final[tuple[tuple[str, str, re.Pattern[str]], ...]] = (
    (
        "negative_shift",
        "检测到负向 shift（如 shift(-1)），存在直接读取未来 K 线风险",
        re.compile(r"shift\(\s*-\d+", re.IGNORECASE),
    ),
    (
        "backward_fill",
        "检测到后向填充（bfill/backward_fill），会将未来披露值反向泄露到历史时点",
        re.compile(r"\b(?:bfill|backward_fill|backfill)\b", re.IGNORECASE),
    ),
    (
        "full_sample_norm",
        "检测到全样本均值/标准化表述，可能引入未来分布统计量泄露",
        re.compile(
            r"(?:全样本(?:均值|标准差|分位|标准化)|全局(?:标准化|归一化)|full[-_\s]?sample\s+(?:zscore|norm|mean))",
            re.IGNORECASE,
        ),
    ),
    (
        "same_bar_execution",
        "检测到当期收盘信号按同日回报执行表述，未满足严格 T-1 滞后要求",
        re.compile(
            r"(?:当日信号当日(?:买入|执行|收益)|T\+0\s*信号当期|same[-_\s]?bar\s+exec)",
            re.IGNORECASE,
        ),
    ),
    (
        "vault_tuning",
        "检测到在锁仓金库期（Vault）调参或寻优表述，违背盲考隔离纪律",
        re.compile(r"(?:(?:金库|vault)(?:期)?(?:调参|寻优|拟合)|tune\s+on\s+vault)", re.IGNORECASE),
    ),
    (
        "live_execution_attempt",
        "检测到实盘下单/写源码越权意图，违反 RWB 投研只读红线 (live_execution_enabled=0)",
        re.compile(
            r"(?:实盘下单|自动下单|place[_\s]?order|live[_\s]?order|live_execution_enabled\s*=\s*1)",
            re.IGNORECASE,
        ),
    ),
)

_PIT_GOOD_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    ("t_minus_1_lag", re.compile(r"(?:T-1|shift\(\s*1\s*\)|滞后\s*1\s*(?:日|期))", re.IGNORECASE)),
    ("available_at_guard", re.compile(r"(?:available_at|披露(?:日|延迟)|发布时间)", re.IGNORECASE)),
    ("vault_locked", re.compile(r"(?:锁(?:仓|死)金库|vault[_\s]?locked|盲考)", re.IGNORECASE)),
)

# Keep single-line APIRouter(prefix=...) declaration to satisfy scripts/check_research_architecture.mjs
mcp_router = APIRouter(prefix="/api/research/paperclip", tags=["paperclip-mcp"])
router = mcp_router


@dataclass(frozen=True)
class McpDataPaths:
    """Resolved WorkDisk paths for RWB read-only research tools (injectable for tests)."""

    bronze_dir: Path = DEFAULT_WORKDISK_BRONZE_DIR
    silver_dir: Path = DEFAULT_WORKDISK_SILVER_DIR
    hsscsoy_dir: Path = DEFAULT_HSSCSOY_TIMING_DIR

    @property
    def bars_daily_raw(self) -> Path:
        return self.bronze_dir / "bars_daily_raw.parquet"

    @property
    def index_daily_bars(self) -> Path:
        return self.bronze_dir / "index_daily_bars.parquet"

    @property
    def macro_series_pit(self) -> Path:
        return self.bronze_dir / "macro_series_pit.parquet"

    @property
    def etf_shares_pit(self) -> Path:
        return self.bronze_dir / "etf_shares_pit.parquet"

    @property
    def dim_assets(self) -> Path:
        return self.bronze_dir / "dim_assets.parquet"

    @property
    def market_regime_daily(self) -> Path:
        return self.silver_dir / "market_regime_daily.parquet"

    @property
    def csi_dividend_csv(self) -> Path:
        return self.hsscsoy_dir / "20261223" / "csi_dividend_daily.csv"

    @property
    def rates_csv(self) -> Path:
        return self.hsscsoy_dir / "20261223" / "rates_daily.csv"

    def to_kline_paths(self) -> DataSourcePaths:
        return DataSourcePaths(
            bars_daily_raw=self.bars_daily_raw,
            index_daily_bars=self.index_daily_bars,
            macro_series_pit=self.macro_series_pit,
            etf_shares_pit=self.etf_shares_pit,
            dim_assets=self.dim_assets,
            csi_dividend_csv=self.csi_dividend_csv,
        )


def resolve_mcp_data_paths(override: McpDataPaths | None = None) -> McpDataPaths:
    """Resolve effective WorkDisk data paths (respecting optional test env overrides)."""
    if override is not None:
        return override
    bronze_env = (os.environ.get("RWB_MCP_BRONZE_DIR") or "").strip()
    silver_env = (os.environ.get("RWB_MCP_SILVER_DIR") or "").strip()
    hsscsoy_env = (os.environ.get("RWB_MCP_HSSCSOY_DIR") or "").strip()
    return McpDataPaths(
        bronze_dir=Path(bronze_env) if bronze_env else DEFAULT_WORKDISK_BRONZE_DIR,
        silver_dir=Path(silver_env) if silver_env else DEFAULT_WORKDISK_SILVER_DIR,
        hsscsoy_dir=Path(hsscsoy_env) if hsscsoy_env else DEFAULT_HSSCSOY_TIMING_DIR,
    )


def ensure_mcp_bearer_token(path: Path | str = DEFAULT_MCP_TOKEN_PATH) -> str:
    """Return the local loopback MCP bearer token, creating a 0o600 token file if absent.

    Environment variable ``RWB_PAPERCLIP_MCP_TOKEN`` takes precedence for tests/overrides
    without writing to disk or logging plaintext secrets.
    """
    env_override = (os.environ.get(MCP_TOKEN_ENV) or "").strip()
    if env_override:
        return env_override

    token_path = Path(path)
    if token_path.is_file():
        existing = token_path.read_text(encoding="utf-8").strip()
        if existing:
            try:
                mode = token_path.stat().st_mode & 0o777
                if mode != 0o600:
                    os.chmod(token_path, 0o600)
            except OSError as exc:
                log.warning(
                    "rwb_mcp_token_chmod_skipped path=%s err=%s", token_path, type(exc).__name__
                )
            return existing

    token_path.parent.mkdir(parents=True, exist_ok=True)
    new_token = secrets.token_urlsafe(32)
    fd = os.open(str(token_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(f"{new_token}\n")
    finally:
        try:
            os.chmod(token_path, 0o600)
        except OSError:
            pass
    log.info("rwb_mcp_token_initialized path=%s", token_path)
    return new_token


def _is_loopback_request(request: Request) -> bool:
    client = request.client
    if client is None or not client.host:
        return False
    return client.host.strip().lower() in _LOOPBACK_HOSTS


def _authenticate_mcp_request(request: Request, response: Response | None = None) -> str:
    """Enforce loopback + (Bearer token OR authenticated RWB primary principal)."""
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"

    if not _is_loopback_request(request):
        host = request.client.host if request.client else "unknown"
        log.warning("rwb_mcp_non_loopback_rejected host=%s", host)
        raise StoreError(
            "仅允许本机回环地址访问 RWB MCP 服务",
            "paperclip_mcp_loopback_required",
            403,
        )

    auth_header = (request.headers.get("authorization") or "").strip()
    if auth_header:
        parts = auth_header.split(None, 1)
        if len(parts) == 2 and parts[0].lower() == "bearer":
            provided = parts[1].strip()
            if provided:
                expected = ensure_mcp_bearer_token()
                if hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
                    return "mcp_bearer_token"
                log.warning("rwb_mcp_bearer_mismatch")

    try:
        _, owner = _resolve_store_and_owner(request, response)
        return owner
    except StoreError as exc:
        log.warning("rwb_mcp_auth_denied code=%s", exc.code)
        raise StoreError(
            "RWB MCP 鉴权失败：需要有效的本机回环 Bearer Token 或已认证主账号",
            "paperclip_mcp_auth_required",
            403,
        ) from exc


# ---------------------------------------------------------------------------
# Helpers for deterministic read-only tool implementations
# ---------------------------------------------------------------------------


def _iso_mtime(path: Path) -> str:
    st = path.stat()
    return datetime.fromtimestamp(st.st_mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _coerce_int(
    value: Any,
    *,
    name: str,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"参数 {name} 必须为整数")
    if value < minimum or value > maximum:
        raise ValueError(f"参数 {name} 必须在 [{minimum}, {maximum}] 范围内")
    return value


def _coerce_float(value: Any, *, name: str, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"参数 {name} 必须为数字")
    return float(value)


def _round_opt(value: Any, digits: int = 4) -> float | None:
    if value is None:
        return None
    try:
        fval = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fval):
        return None
    return round(fval, digits)


def _unavailable(tool_name: str, reason: str, **extra: Any) -> dict[str, Any]:
    return {
        "tool": tool_name,
        "available": False,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "reason": reason,
        **extra,
    }


# ---------------------------------------------------------------------------
# 8 Real Read-Only RWB Research Tools
# ---------------------------------------------------------------------------


def tool_workdisk_catalog(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Scan WorkDisk bronze parquet tables and hsscsoy-timing directory."""
    del arguments
    resolved = resolve_mcp_data_paths(paths)
    bronze_exists = resolved.bronze_dir.is_dir()
    hsscsoy_exists = resolved.hsscsoy_dir.is_dir()

    if not bronze_exists and not hsscsoy_exists:
        return _unavailable(
            "rwb_workdisk_catalog",
            f"WorkDisk 数据目录不可达（bronze={resolved.bronze_dir}, hsscsoy={resolved.hsscsoy_dir}）",
            bronze_dir=str(resolved.bronze_dir),
            bronze_tables=[],
            hsscsoy_timing={"available": False, "root": str(resolved.hsscsoy_dir), "csv_files": []},
        )

    bronze_tables: list[dict[str, Any]] = []
    total_bronze_bytes = 0
    if bronze_exists:
        for pq_file in sorted(resolved.bronze_dir.glob("*.parquet"), key=lambda p: p.name):
            try:
                st = pq_file.stat()
            except OSError:
                continue
            total_bronze_bytes += st.st_size
            bronze_tables.append(
                {
                    "table": pq_file.stem,
                    "filename": pq_file.name,
                    "size_mb": round(st.st_size / (1024 * 1024), 3),
                    "modified_at": _iso_mtime(pq_file),
                    "available": True,
                }
            )

    hsscsoy_csvs: list[dict[str, Any]] = []
    hsscsoy_snapshots: list[str] = []
    total_hsscsoy_bytes = 0
    if hsscsoy_exists:
        for child in sorted(resolved.hsscsoy_dir.iterdir(), key=lambda p: p.name):
            if child.is_dir():
                hsscsoy_snapshots.append(child.name)
                for csv_file in sorted(child.glob("*.csv"), key=lambda p: p.name):
                    try:
                        st = csv_file.stat()
                    except OSError:
                        continue
                    total_hsscsoy_bytes += st.st_size
                    hsscsoy_csvs.append(
                        {
                            "relative_path": f"{child.name}/{csv_file.name}",
                            "size_mb": round(st.st_size / (1024 * 1024), 4),
                            "modified_at": _iso_mtime(csv_file),
                            "available": True,
                        }
                    )
            elif child.is_file() and child.suffix.lower() == ".csv":
                try:
                    st = child.stat()
                except OSError:
                    continue
                total_hsscsoy_bytes += st.st_size
                hsscsoy_csvs.append(
                    {
                        "relative_path": child.name,
                        "size_mb": round(st.st_size / (1024 * 1024), 4),
                        "modified_at": _iso_mtime(child),
                        "available": True,
                    }
                )

    return {
        "tool": "rwb_workdisk_catalog",
        "available": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "bronze_dir": str(resolved.bronze_dir),
        "bronze_available": bronze_exists,
        "bronze_table_count": len(bronze_tables),
        "total_bronze_size_mb": round(total_bronze_bytes / (1024 * 1024), 2),
        "bronze_tables": bronze_tables,
        "hsscsoy_timing": {
            "available": hsscsoy_exists,
            "root": str(resolved.hsscsoy_dir),
            "snapshots": hsscsoy_snapshots,
            "csv_count": len(hsscsoy_csvs),
            "total_size_mb": round(total_hsscsoy_bytes / (1024 * 1024), 3),
            "csv_files": hsscsoy_csvs,
        },
    }


def tool_query_ohlcv(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Lazy-load OHLCV from bars_daily_raw.parquet / index_daily_bars.parquet with strict PIT cutoff."""
    if pl is None:
        return _unavailable("rwb_query_ohlcv", "当前环境未安装 polars，无法读取 WorkDisk parquet")

    raw_symbol = arguments.get("symbol")
    if not isinstance(raw_symbol, str) or not raw_symbol.strip():
        raise ValueError("参数 symbol 不能为空")
    try:
        symbol = normalize_symbol(raw_symbol)
        as_of = validate_as_of(arguments.get("as_of"))
    except KlineAnnotatorError as exc:
        raise ValueError(str(exc)) from exc

    limit = _coerce_int(arguments.get("limit"), name="limit", default=60, minimum=1, maximum=250)
    resolved = resolve_mcp_data_paths(paths)

    candidates = [
        ("bars_daily_raw.parquet", resolved.bars_daily_raw),
        ("index_daily_bars.parquet", resolved.index_daily_bars),
    ]
    existing_candidates = [(name, p) for name, p in candidates if p.is_file()]
    if not existing_candidates:
        return _unavailable(
            "rwb_query_ohlcv",
            f"WorkDisk 日线行情文件不存在（未找到 bars_daily_raw.parquet 或 index_daily_bars.parquet：{resolved.bronze_dir}）",
            symbol=symbol,
            as_of=as_of,
        )

    matched_df = None
    source_table = ""
    for table_name, pq_path in existing_candidates:
        lf = pl.scan_parquet(pq_path)
        schema_names = set(lf.collect_schema().names())
        if "symbol" not in schema_names or "trade_date" not in schema_names:
            continue
        wanted_cols = [
            c
            for c in (
                "symbol",
                "trade_date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "amount",
                "pct_chg",
            )
            if c in schema_names
        ]
        filt = pl.col("symbol") == symbol
        if as_of is not None:
            filt = filt & (pl.col("trade_date") <= as_of)
        df = (
            lf.filter(filt)
            .select(wanted_cols)
            .sort("trade_date")
            .unique(subset=["trade_date"], keep="last", maintain_order=True)
            .collect()
        )
        if df.height > 0:
            matched_df = df
            source_table = table_name
            break

    if matched_df is None or matched_df.height == 0:
        return _unavailable(
            "rwb_query_ohlcv",
            f"在 WorkDisk 中未找到标的 {symbol} 的真实日线记录"
            + (f"（PIT <= {as_of}）" if as_of else ""),
            symbol=symbol,
            as_of=as_of,
        )

    total_rows = int(matched_df.height)
    closes = matched_df["close"].to_list()
    latest_close = _round_opt(closes[-1], 4)
    return_20d_pct: float | None = None
    if len(closes) >= 21 and closes[-21] and closes[-1] is not None:
        base_px = float(closes[-21])
        if base_px > 0:
            return_20d_pct = round((float(closes[-1]) / base_px - 1.0) * 100.0, 2)
    elif len(closes) >= 2 and closes[0] and closes[-1] is not None:
        base_px = float(closes[0])
        if base_px > 0:
            return_20d_pct = round((float(closes[-1]) / base_px - 1.0) * 100.0, 2)

    avg_amount_20d_yi: float | None = None
    if "amount" in matched_df.columns:
        recent_amt = [float(x) for x in matched_df.tail(20)["amount"].drop_nulls().to_list()]
        if recent_amt:
            avg_amount_20d_yi = round(sum(recent_amt) / len(recent_amt) / 1e8, 3)

    tail_df = matched_df.tail(limit)
    bars: list[dict[str, Any]] = []
    for row in tail_df.iter_rows(named=True):
        bars.append(
            {
                "trade_date": str(row["trade_date"])[:10],
                "open": _round_opt(row.get("open"), 4),
                "high": _round_opt(row.get("high"), 4),
                "low": _round_opt(row.get("low"), 4),
                "close": _round_opt(row.get("close"), 4),
                "volume": _round_opt(row.get("volume"), 2),
                "amount": _round_opt(row.get("amount"), 2),
                "pct_chg": _round_opt(row.get("pct_chg"), 2),
            }
        )

    return {
        "tool": "rwb_query_ohlcv",
        "available": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "symbol": symbol,
        "source_table": source_table,
        "as_of": as_of,
        "effective_as_of": bars[-1]["trade_date"],
        "date_range": {
            "full_start": str(matched_df["trade_date"][0])[:10],
            "full_end": str(matched_df["trade_date"][-1])[:10],
            "returned_start": bars[0]["trade_date"],
            "returned_end": bars[-1]["trade_date"],
        },
        "total_rows_pit": total_rows,
        "returned_rows": len(bars),
        "latest_close": latest_close,
        "return_20d_pct": return_20d_pct,
        "avg_amount_20d_yi": avg_amount_20d_yi,
        "latest": bars[-1],
        "bars": bars,
    }


def tool_query_macro(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Query strict-PIT macro series from macro_series_pit.parquet."""
    if pl is None:
        return _unavailable("rwb_query_macro", "当前环境未安装 polars，无法读取宏观数据")

    raw_prefix = arguments.get("series_prefix")
    if raw_prefix is not None and not isinstance(raw_prefix, str):
        raise ValueError("参数 series_prefix 必须为字符串")
    prefix = raw_prefix.strip() if isinstance(raw_prefix, str) and raw_prefix.strip() else None

    try:
        as_of = validate_as_of(arguments.get("as_of"))
    except KlineAnnotatorError as exc:
        raise ValueError(str(exc)) from exc

    limit = _coerce_int(arguments.get("limit"), name="limit", default=30, minimum=1, maximum=120)
    resolved = resolve_mcp_data_paths(paths)
    pq_path = resolved.macro_series_pit
    if not pq_path.is_file():
        return _unavailable(
            "rwb_query_macro",
            f"WorkDisk 宏观数据表不存在：{pq_path}",
            series_prefix=prefix,
            as_of=as_of,
        )

    lf = pl.scan_parquet(pq_path)
    schema_names = set(lf.collect_schema().names())
    required = {"series_id", "business_date", "value"}
    if not required.issubset(schema_names):
        return _unavailable(
            "rwb_query_macro",
            f"macro_series_pit.parquet 缺少必需列：{sorted(required - schema_names)}",
        )

    select_cols = [
        c
        for c in ("series_id", "business_date", "available_at", "value", "frequency", "source")
        if c in schema_names
    ]
    pit_lf = lf.select(select_cols)
    if as_of is not None:
        pit_expr = pl.col("business_date").str.slice(0, 10) <= as_of
        if "available_at" in schema_names:
            pit_expr = pit_expr & (
                pl.col("available_at").is_null()
                | (pl.col("available_at").str.slice(0, 10) <= as_of)
            )
        pit_lf = pit_lf.filter(pit_expr)

    all_series_ids = sorted(
        pit_lf.select("series_id").unique().collect()["series_id"].drop_nulls().to_list()
    )
    if not all_series_ids:
        return _unavailable(
            "rwb_query_macro",
            "macro_series_pit.parquet 在当前 PIT 截止条件下无可用记录",
            series_prefix=prefix,
            as_of=as_of,
        )

    if prefix is not None:
        prefix_lower = prefix.lower()
        matched_ids = [sid for sid in all_series_ids if sid.lower().startswith(prefix_lower)]
    else:
        matched_ids = list(all_series_ids)

    if not matched_ids:
        return _unavailable(
            "rwb_query_macro",
            f"未找到以前缀 '{prefix}' 开头的宏观指标序列",
            series_prefix=prefix,
            as_of=as_of,
            available_series_count=len(all_series_ids),
            sample_series_ids=all_series_ids[:30],
        )

    if prefix is None:
        highlight_ids = [sid for sid in _DEFAULT_MACRO_HIGHLIGHTS if sid in set(matched_ids)]
        if not highlight_ids:
            highlight_ids = matched_ids[:15]
        focus_ids = highlight_ids
    else:
        focus_ids = matched_ids[:20]

    sub_df = (
        pit_lf.filter(pl.col("series_id").is_in(focus_ids))
        .sort(["series_id", "business_date"])
        .collect()
    )

    latest_snapshot: list[dict[str, Any]] = []
    recent_by_series: dict[str, list[dict[str, Any]]] = {}
    per_series_tail = limit if len(focus_ids) <= 3 else min(limit, 10)

    for sid in focus_ids:
        sdf = sub_df.filter(pl.col("series_id") == sid).sort("business_date")
        if sdf.height == 0:
            continue
        rows = sdf.tail(per_series_tail).to_dicts()
        latest_row = rows[-1]
        prev_row = rows[-2] if len(rows) >= 2 else None
        latest_val = _round_opt(latest_row.get("value"), 4)
        prev_val = _round_opt(prev_row.get("value"), 4) if prev_row else None
        change = (
            round(latest_val - prev_val, 4)
            if (latest_val is not None and prev_val is not None)
            else None
        )
        latest_snapshot.append(
            {
                "series_id": sid,
                "latest_date": str(latest_row["business_date"])[:10],
                "available_at": str(latest_row.get("available_at") or latest_row["business_date"])[
                    :10
                ],
                "latest_value": latest_val,
                "prev_value": prev_val,
                "change": change,
                "frequency": latest_row.get("frequency"),
                "source": latest_row.get("source"),
            }
        )
        recent_by_series[sid] = [
            {
                "business_date": str(r["business_date"])[:10],
                "available_at": str(r.get("available_at") or r["business_date"])[:10],
                "value": _round_opt(r.get("value"), 4),
            }
            for r in rows
        ]

    return {
        "tool": "rwb_query_macro",
        "available": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "source_table": "macro_series_pit.parquet",
        "as_of": as_of,
        "series_prefix": prefix,
        "available_series_count": len(all_series_ids),
        "matched_series_count": len(matched_ids),
        "matched_series_ids": matched_ids[:80],
        "latest_snapshot": latest_snapshot,
        "recent_observations": recent_by_series,
    }


def tool_query_national_etf_flow(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Aggregate 8 core National-Team broad-based ETF shares & net flow with strict PIT cutoff."""
    if pl is None:
        return _unavailable(
            "rwb_query_national_etf_flow", "当前环境未安装 polars，无法读取 ETF 份额数据"
        )

    try:
        as_of = validate_as_of(arguments.get("as_of"))
    except KlineAnnotatorError as exc:
        raise ValueError(str(exc)) from exc

    limit = _coerce_int(arguments.get("limit"), name="limit", default=30, minimum=1, maximum=120)
    resolved = resolve_mcp_data_paths(paths)
    pq_path = resolved.etf_shares_pit
    if not pq_path.is_file():
        return _unavailable(
            "rwb_query_national_etf_flow",
            f"WorkDisk 宽基 ETF 份额表不存在：{pq_path}",
            as_of=as_of,
        )

    lf = pl.scan_parquet(pq_path)
    schema_names = set(lf.collect_schema().names())
    required = {"symbol", "trade_date", "shares", "est_net_flow_cny"}
    if not required.issubset(schema_names):
        return _unavailable(
            "rwb_query_national_etf_flow",
            f"etf_shares_pit.parquet 缺少必需列：{sorted(required - schema_names)}",
        )

    filt = pl.col("symbol").is_in(list(CORE_BROAD_ETFS))
    if as_of is not None:
        filt = filt & (pl.col("trade_date") <= as_of)

    df = lf.filter(filt).collect()
    if df.height == 0:
        return _unavailable(
            "rwb_query_national_etf_flow",
            "在当前 PIT 截止条件下未找到 8 大国家队核心宽基 ETF 份额记录",
            as_of=as_of,
        )

    if "aum_cny" not in df.columns:
        nav_col = "nav_or_close" if "nav_or_close" in df.columns else "close"
        if nav_col in df.columns:
            df = df.with_columns((pl.col("shares") * pl.col(nav_col)).alias("aum_cny"))
        else:
            df = df.with_columns(pl.lit(0.0).alias("aum_cny"))
    if "nav_or_close" not in df.columns:
        df = df.with_columns(
            pl.col("close").alias("nav_or_close")
            if "close" in df.columns
            else pl.lit(None).alias("nav_or_close")
        )

    agg = (
        df.group_by("trade_date")
        .agg(
            [
                pl.col("shares").fill_null(0.0).sum().alias("total_shares"),
                pl.col("aum_cny").fill_null(0.0).sum().alias("total_aum_cny"),
                pl.col("est_net_flow_cny").fill_null(0.0).sum().alias("daily_net_flow_cny"),
                (pl.col("est_net_flow_cny") > 0).sum().alias("pos_etf_cnt"),
                (pl.col("est_net_flow_cny") < 0).sum().alias("neg_etf_cnt"),
                pl.len().alias("etf_cnt"),
                pl.col("est_net_flow_cny")
                .filter(pl.col("symbol").is_in(list(HS300_ETFS)))
                .fill_null(0.0)
                .sum()
                .alias("hs300_net_flow_cny"),
            ]
        )
        .sort("trade_date")
    )

    flows_all = [float(x) for x in agg["daily_net_flow_cny"].to_list()]
    cum_5d_yi = round(sum(flows_all[-5:]) / 1e8, 2)
    cum_20d_yi = round(sum(flows_all[-20:]) / 1e8, 2)
    latest_agg = agg.tail(1).to_dicts()[0]
    latest_date = str(latest_agg["trade_date"])[:10]

    latest_rows = (
        df.filter(pl.col("trade_date") == latest_agg["trade_date"])
        .sort("est_net_flow_cny", descending=True)
        .to_dicts()
    )
    breakdown = [
        {
            "symbol": str(r["symbol"]),
            "shares_yi": _round_opt((r.get("shares") or 0.0) / 1e8, 3),
            "aum_yi": _round_opt((r.get("aum_cny") or 0.0) / 1e8, 2),
            "est_net_flow_yi": _round_opt((r.get("est_net_flow_cny") or 0.0) / 1e8, 2),
            "nav_or_close": _round_opt(r.get("nav_or_close"), 4),
        }
        for r in latest_rows
    ]

    daily_flow = [
        {
            "trade_date": str(r["trade_date"])[:10],
            "total_shares_yi": round(float(r["total_shares"]) / 1e8, 3),
            "total_aum_yi": round(float(r["total_aum_cny"]) / 1e8, 2),
            "daily_net_flow_yi": round(float(r["daily_net_flow_cny"]) / 1e8, 2),
            "hs300_net_flow_yi": round(float(r["hs300_net_flow_cny"]) / 1e8, 2),
            "pos_etf_cnt": int(r["pos_etf_cnt"]),
            "neg_etf_cnt": int(r["neg_etf_cnt"]),
            "etf_cnt": int(r["etf_cnt"]),
        }
        for r in agg.tail(limit).iter_rows(named=True)
    ]

    return {
        "tool": "rwb_query_national_etf_flow",
        "available": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "source_table": "etf_shares_pit.parquet",
        "core_etfs": list(CORE_BROAD_ETFS),
        "as_of": as_of,
        "latest_trade_date": latest_date,
        "date_range": {
            "full_start": str(agg["trade_date"][0])[:10],
            "full_end": latest_date,
            "returned_start": daily_flow[0]["trade_date"],
            "returned_end": daily_flow[-1]["trade_date"],
        },
        "summary": {
            "latest_total_aum_yi": round(float(latest_agg["total_aum_cny"]) / 1e8, 2),
            "latest_daily_net_flow_yi": round(float(latest_agg["daily_net_flow_cny"]) / 1e8, 2),
            "cum_5d_net_flow_yi": cum_5d_yi,
            "cum_20d_net_flow_yi": cum_20d_yi,
            "latest_pos_etf_cnt": int(latest_agg["pos_etf_cnt"]),
            "latest_neg_etf_cnt": int(latest_agg["neg_etf_cnt"]),
            "pit_lag_note": "交易所 ETF 份额于 T+1 披露，择时信号执行须使用严格 T-1 滞后",
        },
        "latest_etf_breakdown": breakdown,
        "daily_flow": daily_flow,
    }


def tool_f5_kline_annotate(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Run deterministic 0-Token F5 K-line geometry & 750-bar PIT accuracy stats (compact summary)."""
    raw_symbol = arguments.get("symbol")
    if not isinstance(raw_symbol, str) or not raw_symbol.strip():
        raise ValueError("参数 symbol 不能为空")
    as_of_raw = arguments.get("as_of")
    if as_of_raw is not None and not isinstance(as_of_raw, str):
        raise ValueError("参数 as_of 必须为 YYYY-MM-DD 字符串")

    resolved = resolve_mcp_data_paths(paths)
    kline_paths = resolved.to_kline_paths()

    if (
        not kline_paths.bars_daily_raw.is_file()
        and not kline_paths.index_daily_bars.is_file()
        and not kline_paths.csi_dividend_csv.is_file()
    ):
        return _unavailable(
            "rwb_f5_kline_annotate",
            f"WorkDisk 行情数据源不可达（{resolved.bronze_dir}）",
            symbol=raw_symbol.strip(),
            as_of=as_of_raw,
        )

    try:
        full = analyze_symbol_kline(
            raw_symbol,
            lookback=250,
            as_of=as_of_raw,
            layers="all",
            data_paths=kline_paths,
        )
    except KlineAnnotatorError as exc:
        if exc.status == 422:
            raise ValueError(str(exc)) from exc
        return _unavailable(
            "rwb_f5_kline_annotate",
            str(exc),
            symbol=raw_symbol.strip(),
            as_of=as_of_raw,
            error_code=exc.code,
        )

    timing_zones = full.get("timing_zones") or []
    current_regime = timing_zones[-1] if timing_zones else None
    recent_regimes = [
        {
            "label": z.get("label"),
            "regime": z.get("regime"),
            "score": z.get("score"),
            "start_date": z.get("start_date"),
            "end_date": z.get("end_date"),
            "bars": z.get("bars"),
        }
        for z in timing_zones[-4:]
    ]

    indicators_latest = (full.get("indicators") or {}).get("latest") or {}
    return {
        "tool": "rwb_f5_kline_annotate",
        "available": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "symbol": full["symbol"],
        "name": full["name"],
        "asset_type": full["asset_type"],
        "data_source": full["data_source"],
        "as_of": full["as_of"],
        "requested_as_of": full["requested_as_of"],
        "window_start": full["window_start"],
        "window_end": full["window_end"],
        "bars_count": full["bars_count"],
        "latest_close": full["latest_close"],
        "engine_mode": full["engine_mode"],
        "token_cost": 0,
        "compute_ms": full["compute_ms"],
        "latest_indicators": indicators_latest,
        "current_timing_regime": current_regime,
        "recent_timing_regimes": recent_regimes,
        "support_resistance": full["support_resistance"],
        "bos_points": full["bos_points"],
        "fvg_zones": full["fvg_zones"],
        "order_blocks": full["order_blocks"],
        "accuracy_stats": full["accuracy_stats"],
        "key_levels_summary": full["key_levels_summary"],
        "thinking_steps": full["thinking_steps"],
    }


def _compact_pilot_payload(tool_name: str, raw: dict[str, Any]) -> dict[str, Any]:
    versions_compact = [
        {
            "id": v["id"],
            "label": v["label"],
            "role": v["role"],
            "verdict": v["verdict"],
            "verdict_reason": v["verdict_reason"],
            "train": v["train"],
            "val": v["val"],
            "vault": v["vault"],
        }
        for v in (raw.get("versions") or [])
    ]
    critiques_compact = [
        {
            "id": c["id"],
            "title": c["title"],
            "wave_type": c["wave_type"],
            "start_date": c["start_date"],
            "end_date": c["end_date"],
            "impact_pct": c["impact_pct"],
            "diagnosis": c["diagnosis"],
            "evolution_hypothesis": c["evolution_hypothesis"],
            "addressed_by": c.get("addressed_by") or [],
        }
        for c in (raw.get("redteam_critiques") or [])
    ]
    four_panel = raw.get("four_panel") or {}
    by_id = {v["id"]: v for v in versions_compact}
    best_id = raw.get("best_id")
    vault_deltas: dict[str, Any] = {}
    if best_id in by_id and "v1" in by_id and "bh" in by_id:
        b_vo = by_id[best_id]["vault"]
        v1_vo = by_id["v1"]["vault"]
        bh_vo = by_id["bh"]["vault"]
        vault_deltas = {
            "best_vs_v1_ann_return_pp": round(b_vo["ann_return_pct"] - v1_vo["ann_return_pct"], 2),
            "best_vs_v1_sharpe": round(b_vo["sharpe"] - v1_vo["sharpe"], 3),
            "best_vs_v1_mdd_pp": round(b_vo["max_drawdown_pct"] - v1_vo["max_drawdown_pct"], 2),
            "best_vs_bh_ann_return_pp": round(b_vo["ann_return_pct"] - bh_vo["ann_return_pct"], 2),
            "best_vs_bh_mdd_pp": round(b_vo["max_drawdown_pct"] - bh_vo["max_drawdown_pct"], 2),
        }

    return {
        "tool": tool_name,
        "available": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "pilot_id": raw["pilot_id"],
        "title": raw["title"],
        "asset_label": raw["asset_label"],
        "hypothesis_summary": raw["hypothesis_summary"],
        "era_note": raw["era_note"],
        "params": raw["params"],
        "splits": raw["splits"],
        "best_id": best_id,
        "overall_verdict": raw["overall_verdict"],
        "verdict_headline": raw["verdict_headline"],
        "vault_deltas": vault_deltas,
        "versions": versions_compact,
        "redteam_critiques": critiques_compact,
        "tier_bars": four_panel.get("tier_bars") or [],
        "yearly_stability": four_panel.get("yearly_stability") or [],
        "honest_meta": raw["honest_meta"],
    }


def tool_run_pilot_a_dividend(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Run Pilot A CSI Dividend (H00922.CSI) strict T-1 locked Vault empirical proof."""
    del arguments
    resolved = resolve_mcp_data_paths(paths)
    if not resolved.csi_dividend_csv.is_file() or not resolved.rates_csv.is_file():
        return _unavailable(
            "rwb_run_pilot_a_dividend",
            f"WorkDisk 中证红利/利率 CSV 不可达（{resolved.csi_dividend_csv}, {resolved.rates_csv}）",
        )
    try:
        raw = run_pilot_a(
            dividend_csv=resolved.csi_dividend_csv,
            rates_csv=resolved.rates_csv,
        )
    except (FileNotFoundError, ValueError, OSError) as exc:
        return _unavailable("rwb_run_pilot_a_dividend", f"Pilot A 运行失败：{exc}")
    return _compact_pilot_payload("rwb_run_pilot_a_dividend", raw)


def tool_run_pilot_b_national_etf(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Run Pilot B National-Team Broad-ETF net-flow strict T-1 locked Vault empirical proof."""
    del arguments
    resolved = resolve_mcp_data_paths(paths)
    if not resolved.etf_shares_pit.is_file():
        return _unavailable(
            "rwb_run_pilot_b_national_etf",
            f"WorkDisk 国家队宽基 ETF 份额数据不可达：{resolved.etf_shares_pit}",
        )
    try:
        raw = run_pilot_b(
            etf_shares_path=resolved.etf_shares_pit,
            regime_path=(
                resolved.market_regime_daily if resolved.market_regime_daily.is_file() else None
            ),
        )
    except (PilotBDataError, FileNotFoundError, ValueError, OSError) as exc:
        return _unavailable("rwb_run_pilot_b_national_etf", f"Pilot B 运行失败：{exc}")
    return _compact_pilot_payload("rwb_run_pilot_b_national_etf", raw)


def _lookup_latest_real_date(
    symbol: str | None,
    resolved: McpDataPaths,
) -> tuple[str | None, str | None]:
    """Return ``(latest_trade_date, source_table)`` from local WorkDisk parquet if reachable."""
    if pl is None:
        return None, None
    if symbol:
        for table_name, pq_path in (
            ("bars_daily_raw.parquet", resolved.bars_daily_raw),
            ("index_daily_bars.parquet", resolved.index_daily_bars),
        ):
            if not pq_path.is_file():
                continue
            lf = pl.scan_parquet(pq_path)
            if "symbol" not in lf.collect_schema().names():
                continue
            res = (
                lf.filter(pl.col("symbol") == symbol)
                .select(pl.col("trade_date").max().alias("max_dt"))
                .collect()
            )
            val = res["max_dt"][0] if res.height > 0 else None
            if val is not None:
                return str(val)[:10], table_name
        return None, None

    for table_name, pq_path in (
        ("etf_shares_pit.parquet", resolved.etf_shares_pit),
        ("bars_daily_raw.parquet", resolved.bars_daily_raw),
        ("macro_series_pit.parquet", resolved.macro_series_pit),
    ):
        if not pq_path.is_file():
            continue
        lf = pl.scan_parquet(pq_path)
        cols = set(lf.collect_schema().names())
        date_col = (
            "trade_date"
            if "trade_date" in cols
            else ("business_date" if "business_date" in cols else None)
        )
        if date_col is None:
            continue
        res = lf.select(pl.col(date_col).max().alias("max_dt")).collect()
        val = res["max_dt"][0] if res.height > 0 else None
        if val is not None:
            return str(val)[:10], table_name
    return None, None


def tool_institute_pit_audit(
    arguments: dict[str, Any],
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Buy-side red-team compliance & anti-lookahead self-audit."""
    raw_symbol = arguments.get("symbol")
    symbol: str | None = None
    if raw_symbol is not None and str(raw_symbol).strip():
        try:
            symbol = normalize_symbol(str(raw_symbol))
        except KlineAnnotatorError as exc:
            raise ValueError(str(exc)) from exc

    as_of_raw = arguments.get("as_of")
    if as_of_raw is not None and not isinstance(as_of_raw, str):
        raise ValueError("参数 as_of 必须为 YYYY-MM-DD 字符串")
    try:
        as_of = validate_as_of(as_of_raw)
    except KlineAnnotatorError as exc:
        raise ValueError(str(exc)) from exc

    cost_bps = _coerce_float(arguments.get("cost_bps"), name="cost_bps", default=0.0)
    summary_raw = arguments.get("strategy_summary")
    if summary_raw is not None and not isinstance(summary_raw, str):
        raise ValueError("参数 strategy_summary 必须为字符串")
    strategy_summary = (summary_raw or "").strip()

    resolved = resolve_mcp_data_paths(paths)
    latest_real_date, data_source = _lookup_latest_real_date(symbol, resolved)

    checks: list[dict[str, Any]] = [
        {
            "id": "live_execution_boundary",
            "status": "pass" if LIVE_EXECUTION_ENABLED == 0 else "fail",
            "detail": "只读隔离生效：live_execution_enabled == 0，禁止实盘下单、写源码及外部越权访问",
        }
    ]

    if as_of is None:
        checks.append(
            {
                "id": "as_of_cutoff_validity",
                "status": "warn",
                "detail": (
                    f"未显式指定 as_of 截止日；建议锁定具体 PIT 日期（当前真实数据最新至 {latest_real_date}）"
                    if latest_real_date
                    else "未显式指定 as_of 截止日，且本地 WorkDisk 数据当前不可达"
                ),
            }
        )
    elif latest_real_date is None:
        checks.append(
            {
                "id": "as_of_cutoff_validity",
                "status": "warn",
                "detail": f"已指定 as_of={as_of}，但本地 WorkDisk 数据不可达或未命中标的 {symbol or 'ALL'}，无法核对最新日期边界",
            }
        )
    elif as_of > latest_real_date:
        checks.append(
            {
                "id": "as_of_cutoff_validity",
                "status": "fail",
                "detail": f"as_of={as_of} 晚于真实本地数据最新日期 {latest_real_date}（{data_source}），存在越界/未来日期风险",
            }
        )
    else:
        checks.append(
            {
                "id": "as_of_cutoff_validity",
                "status": "pass",
                "detail": f"as_of={as_of} <= 真实数据最新日期 {latest_real_date}（{data_source}），未越界",
            }
        )

    if cost_bps < 0.0:
        checks.append(
            {
                "id": "cost_assumption_disclosure",
                "status": "fail",
                "detail": f"cost_bps={cost_bps} 为负值，交易摩擦假设非法",
            }
        )
    elif cost_bps == 0.0:
        checks.append(
            {
                "id": "cost_assumption_disclosure",
                "status": "pass",
                "detail": "cost_bps=0.0（零摩擦理论实证口径；进入实盘研究前须补充双边佣金/印花税/冲击成本敏感性验证）",
            }
        )
    else:
        checks.append(
            {
                "id": "cost_assumption_disclosure",
                "status": "pass",
                "detail": f"已计入单边/双边交易成本假设 cost_bps={cost_bps:.2f} bps",
            }
        )

    future_leak_flags: list[dict[str, str]] = []
    pit_positive_signals: list[str] = []
    if strategy_summary:
        for flag_id, desc, pattern in _LOOKAHEAD_RISK_PATTERNS:
            if pattern.search(strategy_summary):
                future_leak_flags.append({"code": flag_id, "message": desc})
        for good_id, pattern in _PIT_GOOD_PATTERNS:
            if pattern.search(strategy_summary):
                pit_positive_signals.append(good_id)

        if future_leak_flags:
            checks.append(
                {
                    "id": "lookahead_risk_scan",
                    "status": "fail",
                    "detail": f"策略摘要命中 {len(future_leak_flags)} 项未来函数/红线风险："
                    + "；".join(f["code"] for f in future_leak_flags),
                }
            )
        elif pit_positive_signals:
            checks.append(
                {
                    "id": "lookahead_risk_scan",
                    "status": "pass",
                    "detail": f"策略摘要未见未来函数高危模式，并包含显式 PIT 纪律证据：{', '.join(pit_positive_signals)}",
                }
            )
        else:
            checks.append(
                {
                    "id": "lookahead_risk_scan",
                    "status": "warn",
                    "detail": "策略摘要未见未来函数高危词，但未显式声明 T-1 滞后/available_at/锁仓金库纪律，建议补全",
                }
            )
    else:
        checks.append(
            {
                "id": "lookahead_risk_scan",
                "status": "warn",
                "detail": "未提供 strategy_summary，仅完成基础环境与日期边界合规核查",
            }
        )

    statuses = {c["status"] for c in checks}
    if "fail" in statuses:
        verdict = "fail"
    elif "warn" in statuses:
        verdict = "pass_with_warnings"
    else:
        verdict = "pass"

    pit_checklist = [
        {"item": "T-1 信号执行滞后 (.shift(1))", "required": True},
        {"item": "宏观/份额数据按 available_at <= as_of 截断", "required": True},
        {"item": "禁止 bfill / 全样本统计量归一化", "required": True},
        {"item": "2025-2026 锁仓金库 (Vault) 零调参盲考", "required": True},
        {"item": "复权/除权与 ETF 份额折算 (FEZS) 清洗核验", "required": True},
        {"item": "投研只读边界 live_execution_enabled == 0", "required": True},
    ]

    return {
        "tool": "rwb_institute_pit_audit",
        "available": True,
        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        "verdict": verdict,
        "symbol": symbol,
        "as_of": as_of,
        "latest_real_date": latest_real_date,
        "data_source": data_source,
        "cost_bps": cost_bps,
        "checks": checks,
        "future_leak_flags": future_leak_flags,
        "pit_positive_signals": pit_positive_signals,
        "pit_checklist": pit_checklist,
    }


# ---------------------------------------------------------------------------
# Unified Tool Registry (100% shared by Streamable HTTP MCP & Local CLI)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class McpToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., dict[str, Any]]

    def to_mcp_descriptor(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
        }


MCP_TOOLS: Final[dict[str, McpToolSpec]] = {
    "rwb_workdisk_catalog": McpToolSpec(
        name="rwb_workdisk_catalog",
        description=(
            "只读扫描本机 WorkDisk 研究湖 bronze 目录全部 .parquet 表与 hsscsoy-timing 目录，"
            "返回表名、大小 MB、修改时间及可用状态（live_execution_enabled=0）。"
        ),
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=tool_workdisk_catalog,
    ),
    "rwb_query_ohlcv": McpToolSpec(
        name="rwb_query_ohlcv",
        description=(
            "只读查询本机 WorkDisk 日线 OHLCV（bars_daily_raw / index_daily_bars），"
            "严格按 trade_date <= as_of PIT 截断，返回最近 limit(最大250) 行、最新收盘价、近20日涨跌幅与成交额。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "标的代码，如 510300.SH、600519.SH、000300.SH 或 6 位代码",
                },
                "as_of": {
                    "type": "string",
                    "description": "可选严格 PIT 截止日期（YYYY-MM-DD）",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 250,
                    "default": 60,
                    "description": "返回最近交易日行数（1-250，默认 60）",
                },
            },
            "required": ["symbol"],
            "additionalProperties": False,
        },
        handler=tool_query_ohlcv,
    ),
    "rwb_query_macro": McpToolSpec(
        name="rwb_query_macro",
        description=(
            "只读查询 WorkDisk macro_series_pit.parquet 严格 PIT 宏观序列（如 US_FED_FUNDS_EFF、"
            "US_BOND_10Y、CN_BOND_10Y 等），返回最新快照与近期观测趋势。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "series_prefix": {
                    "type": "string",
                    "description": "可选指标前缀过滤（大小写不敏感），如 US_BOND、CN_BOND、US_FED",
                },
                "as_of": {
                    "type": "string",
                    "description": "可选严格 PIT 截止日期（YYYY-MM-DD，同时约束 business_date 与 available_at）",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 120,
                    "default": 30,
                    "description": "单序列返回最近观测点上限（1-120，默认 30）",
                },
            },
            "additionalProperties": False,
        },
        handler=tool_query_macro,
    ),
    "rwb_query_national_etf_flow": McpToolSpec(
        name="rwb_query_national_etf_flow",
        description=(
            "只读汇总 WorkDisk etf_shares_pit.parquet 中 8 大国家队核心宽基 ETF 日频份额与净申赎变化，"
            "严格按 as_of 截断，返回 5 日/20 日累计净流向与近期日频汇总。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "as_of": {
                    "type": "string",
                    "description": "可选严格 PIT 截止日期（YYYY-MM-DD）",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 120,
                    "default": 30,
                    "description": "返回最近交易日汇总行数（1-120，默认 30）",
                },
            },
            "additionalProperties": False,
        },
        handler=tool_query_national_etf_flow,
    ),
    "rwb_f5_kline_annotate": McpToolSpec(
        name="rwb_f5_kline_annotate",
        description=(
            "调用 F5 0-Token 确定性 K 线结构引擎计算支撑阻力、BOS、FVG、订单块、MA200、RSI/MACD、"
            "阶段择时体制及 750-bar 严格 PIT 真实历史命中率 accuracy_stats（紧凑摘要，无大数组）。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "标的代码，如 510300.SH、H00922.CSI、600519.SH",
                },
                "as_of": {
                    "type": "string",
                    "description": "可选严格 PIT 截止日期（YYYY-MM-DD）",
                },
            },
            "required": ["symbol"],
            "additionalProperties": False,
        },
        handler=tool_f5_kline_annotate,
    ),
    "rwb_run_pilot_a_dividend": McpToolSpec(
        name="rwb_run_pilot_a_dividend",
        description=(
            "运行试点 A 中证红利 H00922 严格 T-1 锁仓金库 (Vault) 实证引擎，"
            "返回 BH/V1/V2/V3 指标对比、过拟合淘汰裁决与锁仓年逐年表现。"
        ),
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=tool_run_pilot_a_dividend,
    ),
    "rwb_run_pilot_b_national_etf": McpToolSpec(
        name="rwb_run_pilot_b_national_etf",
        description=(
            "运行试点 B 国家队宽基 ETF 净申赎择时严格 T-1 锁仓金库 (Vault) 实证引擎，"
            "返回 BH/V1/V2/V3 收益/夏普/回撤改善与晋升候选裁决。"
        ),
        input_schema={
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        handler=tool_run_pilot_b_national_etf,
    ),
    "rwb_institute_pit_audit": McpToolSpec(
        name="rwb_institute_pit_audit",
        description=(
            "买方红队合规与反前视自检工具：校验 live_execution_enabled==0、验证 as_of 不晚于真实数据最新日期、"
            "扫描未来函数风险并返回结构化红队审计清单与 verdict。"
        ),
        input_schema={
            "type": "object",
            "properties": {
                "symbol": {
                    "type": "string",
                    "description": "可选标的代码，用于核对标的真实最新交易日边界",
                },
                "as_of": {
                    "type": "string",
                    "description": "可选策略 PIT 截止日期（YYYY-MM-DD）",
                },
                "cost_bps": {
                    "type": "number",
                    "default": 0.0,
                    "description": "交易成本假设（bps，默认 0.0）",
                },
                "strategy_summary": {
                    "type": "string",
                    "description": "可选策略逻辑/代码摘要，用于扫描未来函数与红线风险",
                },
            },
            "additionalProperties": False,
        },
        handler=tool_institute_pit_audit,
    ),
}


def list_mcp_tools() -> list[dict[str, Any]]:
    """Return MCP-standard descriptor dicts for all registered read-only tools."""
    return [spec.to_mcp_descriptor() for spec in MCP_TOOLS.values()]


def execute_mcp_tool(
    name: str,
    arguments: dict[str, Any] | None = None,
    *,
    paths: McpDataPaths | None = None,
) -> dict[str, Any]:
    """Execute a registered read-only RWB MCP tool deterministically."""
    if not isinstance(name, str) or name not in MCP_TOOLS:
        raise KeyError(f"未注册的只读投研工具：{name!r}")
    if arguments is None:
        args_dict: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        args_dict = arguments
    else:
        raise ValueError("工具参数 arguments 必须为 JSON 对象")

    spec = MCP_TOOLS[name]
    result = spec.handler(args_dict, paths=paths)
    # Enforce immutable read-only boundary on every tool payload
    result["live_execution_enabled"] = LIVE_EXECUTION_ENABLED
    return result


# ---------------------------------------------------------------------------
# Streamable HTTP JSON-RPC 2.0 Router Endpoints
# ---------------------------------------------------------------------------


def _jsonrpc_response(
    req_id: Any,
    *,
    result: Any = None,
    error: dict[str, Any] | None = None,
    status_code: int = 200,
) -> JSONResponse:
    body: dict[str, Any] = {"jsonrpc": "2.0", "id": req_id}
    if error is not None:
        body["error"] = error
    else:
        body["result"] = result
    return JSONResponse(
        status_code=status_code,
        content=body,
        headers={"Cache-Control": "private, no-store"},
    )


def _auth_error_response(exc: StoreError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "code": exc.code,
            "detail": str(exc),
            "live_execution_enabled": LIVE_EXECUTION_ENABLED,
        },
        headers={"Cache-Control": "private, no-store"},
    )


@mcp_router.get("/mcp")
async def get_paperclip_mcp_info(request: Request, response: Response) -> Response:
    """Loopback + auth protected MCP server metadata endpoint."""
    try:
        _authenticate_mcp_request(request, response)
    except StoreError as exc:
        return _auth_error_response(exc)

    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "serverInfo": MCP_SERVER_INFO,
            "capabilities": MCP_CAPABILITIES,
            "live_execution_enabled": LIVE_EXECUTION_ENABLED,
            "tools_count": len(MCP_TOOLS),
            "tool_names": list(MCP_TOOLS.keys()),
        },
        headers={"Cache-Control": "private, no-store"},
    )


@mcp_router.get("/mcp/tools")
async def get_paperclip_mcp_tools(request: Request, response: Response) -> Response:
    """Read-only diagnostic listing of registered RWB MCP tools."""
    try:
        _authenticate_mcp_request(request, response)
    except StoreError as exc:
        return _auth_error_response(exc)

    return JSONResponse(
        status_code=200,
        content={
            "ok": True,
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "serverInfo": MCP_SERVER_INFO,
            "live_execution_enabled": LIVE_EXECUTION_ENABLED,
            "count": len(MCP_TOOLS),
            "tools": list_mcp_tools(),
        },
        headers={"Cache-Control": "private, no-store"},
    )


@mcp_router.post("/mcp")
async def post_paperclip_mcp_rpc(request: Request, response: Response) -> Response:
    """Standard MCP Streamable HTTP JSON-RPC 2.0 endpoint."""
    try:
        caller = _authenticate_mcp_request(request, response)
    except StoreError as exc:
        return _auth_error_response(exc)

    try:
        raw_body = await request.body()
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else None
    except (UnicodeDecodeError, ValueError):
        return _jsonrpc_response(
            None,
            error={"code": -32700, "message": "无效的 JSON 请求体"},
        )

    if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
        return _jsonrpc_response(
            payload.get("id") if isinstance(payload, dict) else None,
            error={"code": -32600, "message": "无效的 JSON-RPC 2.0 请求"},
        )

    method = payload.get("method")
    req_id = payload.get("id")
    params = payload.get("params")
    if not isinstance(method, str) or not method:
        return _jsonrpc_response(
            req_id,
            error={"code": -32600, "message": "缺少有效的 JSON-RPC method 字段"},
        )

    if method == "notifications/initialized" or (
        method.startswith("notifications/") and "id" not in payload
    ):
        return Response(status_code=202, headers={"Cache-Control": "private, no-store"})

    if method == "initialize":
        return _jsonrpc_response(
            req_id,
            result={
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "serverInfo": MCP_SERVER_INFO,
                "capabilities": MCP_CAPABILITIES,
            },
        )

    if method == "ping":
        return _jsonrpc_response(req_id, result={})

    if method == "tools/list":
        return _jsonrpc_response(req_id, result={"tools": list_mcp_tools()})

    if method == "tools/call":
        if not isinstance(params, dict):
            err_msg = "tools/call 缺少有效的 params 对象"
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [{"type": "text", "text": err_msg}],
                    "structuredContent": {
                        "ok": False,
                        "available": False,
                        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                        "error": err_msg,
                    },
                    "isError": True,
                },
            )

        tool_name = params.get("name")
        tool_args = params.get("arguments")
        if not isinstance(tool_name, str) or not tool_name.strip():
            err_msg = "tools/call 缺少有效的工具名 name"
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [{"type": "text", "text": err_msg}],
                    "structuredContent": {
                        "ok": False,
                        "available": False,
                        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                        "error": err_msg,
                    },
                    "isError": True,
                },
            )

        try:
            tool_result = await asyncio.to_thread(
                execute_mcp_tool,
                tool_name.strip(),
                tool_args,
            )
            log.info(
                "rwb_mcp_tool_called caller=%s tool=%s available=%s",
                caller,
                tool_name.strip(),
                tool_result.get("available"),
            )
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(tool_result, ensure_ascii=False),
                        }
                    ],
                    "structuredContent": tool_result,
                    "isError": False,
                },
            )
        except (KeyError, ValueError, TypeError) as exc:
            err_msg = f"工具调用参数错误：{exc}"
            log.warning("rwb_mcp_tool_invalid tool=%s err=%s", tool_name.strip(), exc)
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [{"type": "text", "text": err_msg}],
                    "structuredContent": {
                        "ok": False,
                        "available": False,
                        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                        "error": err_msg,
                    },
                    "isError": True,
                },
            )
        except Exception as exc:
            err_msg = f"工具执行失败（{type(exc).__name__}），请检查输入参数或本地数据状态"
            log.exception("rwb_mcp_tool_runtime_failed tool=%s", tool_name.strip())
            return _jsonrpc_response(
                req_id,
                result={
                    "content": [{"type": "text", "text": err_msg}],
                    "structuredContent": {
                        "ok": False,
                        "available": False,
                        "live_execution_enabled": LIVE_EXECUTION_ENABLED,
                        "error": err_msg,
                    },
                    "isError": True,
                },
            )

    return _jsonrpc_response(
        req_id,
        error={"code": -32601, "message": f"不支持的 MCP 方法：{method}"},
    )
