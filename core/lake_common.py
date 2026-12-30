"""Pure-stdlib shared kernel for WorkDisk PIT research lake & DataHub read-through.

Strict L0_kernel invariants:
- Pure Python standard library only (zero pydantic, FastAPI, pandas, or upper-layer imports).
- Safe to import from both `app/research_web/` (Web runtime) and `research_engine/`
  (WorkDisk minimal scheduled ingestion `.venv`).
"""

from __future__ import annotations

import logging
import math
import os
import sqlite3
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

# Authoritative WorkDisk volume identity & Option-A unified lake root
WORKDISK_MOUNT_POINT = Path("/Volumes/WorkDisk")
WORKDISK_APFS_UUID = "2BC466D2-FD62-4395-86AC-45CFF653BC51"
DISKUTIL_BIN = "/usr/sbin/diskutil"
DEFAULT_UNIFIED_LAKE_ROOT = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake")

# Proxy environment variables cleared before hitting domestic public financial endpoints
PROXY_ENV_KEYS: tuple[str, ...] = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)

# Single Source of Truth mapping WorkDisk lake raw `source` column values to
# DataHub canonical provider identifiers.
LAKE_SOURCE_TO_DATAHUB: dict[str, str] = {
    "baostock": "baostock",
    "baostock_gap_backfill": "baostock",
    "akshare": "akshare",
    "akshare_csindex": "akshare",
    "akshare_cni": "akshare",
    "csindex_daily_snapshot": "akshare",
    "cnindex_daily_snapshot": "akshare",
    "huazheng_daily_snapshot": "akshare",
    "sina_global_index_daily": "global_indices",
    "akshare_bond_china_yield": "akshare",
    "akshare_sina_bj": "akshare",
    "akshare_sina_etf": "akshare",
    "akshare_sina_etf_daily": "akshare",
    "akshare_sina_etf_category": "akshare",
    "akshare_sina": "akshare",
    "akshare_sina_fut": "ext_global_commodity",
    "akshare_futures_main_sina": "ext_global_commodity",
    "akshare_sw": "akshare",
    "akshare_sw_daily": "akshare",
    "akshare_em": "akshare",
    "akshare_em_lhb": "akshare",
    "akshare_macro": "akshare",
    "akshare_bond_zh_us": "akshare",
    "akshare_bond_cb_sina": "akshare",
    "akshare_lpr": "akshare",
    "akshare_fund_exchange_nav_em": "eastmoney_fund",
    "sina_market_center_daily": "akshare",
    "sina_hk_market_center": "global_indices",
    "sina_us_category": "global_indices",
    "sina_global_futures": "ext_global_commodity",
    "tencent_fqkline": "akshare",
    "tencent_fqkline_bj": "akshare",
    "tencent_fqkline_overseas": "global_indices",
    "wind": "wind",
    "tinysoft": "tinysoft",
    "ext_finance_mcp": "ext_finance_mcp",
}


def is_under_workdisk(path: Path) -> bool:
    """Return True when normalized `path` equals or resides under `/Volumes/WorkDisk`."""
    norm = Path(os.path.normpath(str(path)))
    return norm == WORKDISK_MOUNT_POINT or WORKDISK_MOUNT_POINT in norm.parents


def safe_float(val: Any) -> float | None:
    """Parse finite float from numeric or formatted string values; return None on blank/NaN/inf."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, str):
        text = val.strip().replace(",", "").replace("%", "")
        if not text or text.lower() in {"nan", "none", "null", "--", "-"}:
            return None
        try:
            num = float(text)
        except ValueError:
            return None
        return num if math.isfinite(num) else None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def strip_proxies() -> None:
    """Clear HTTP/HTTPS/ALL proxy environment variables for direct domestic market requests."""
    for key in PROXY_ENV_KEYS:
        os.environ.pop(key, None)


def apply_sqlite_perf_pragmas(
    conn: sqlite3.Connection,
    *,
    readonly: bool = False,
    cache_kb_env: str = "RWB_SQLITE_CACHE_KB",
    mmap_bytes_env: str = "RWB_SQLITE_MMAP_BYTES",
    default_cache_kb: int = 131072,
    default_mmap_bytes: int = 2 * 1024**3,
) -> None:
    """Apply high-throughput SQLite WAL PRAGMAs tuned for the multi-GB WorkDisk PIT lake."""
    try:
        cache_kb = max(2000, int(os.environ.get(cache_kb_env, str(default_cache_kb))))
    except ValueError:
        cache_kb = default_cache_kb
    try:
        mmap_bytes = max(0, int(os.environ.get(mmap_bytes_env, str(default_mmap_bytes))))
    except ValueError:
        mmap_bytes = default_mmap_bytes

    pragmas = [
        f"PRAGMA cache_size=-{cache_kb}",
        f"PRAGMA mmap_size={mmap_bytes}",
        "PRAGMA temp_store=MEMORY",
    ]
    if readonly:
        pragmas.extend(["PRAGMA query_only=ON", "PRAGMA busy_timeout=5000"])
    else:
        pragmas.extend(["PRAGMA synchronous=NORMAL", "PRAGMA busy_timeout=60000"])

    for stmt in pragmas:
        try:
            conn.execute(stmt)
        except sqlite3.Error as exc:
            log.debug("sqlite_pragma_skipped stmt=%s error=%s", stmt, exc)


__all__ = [
    "DEFAULT_UNIFIED_LAKE_ROOT",
    "DISKUTIL_BIN",
    "LAKE_SOURCE_TO_DATAHUB",
    "PROXY_ENV_KEYS",
    "WORKDISK_APFS_UUID",
    "WORKDISK_MOUNT_POINT",
    "apply_sqlite_perf_pragmas",
    "is_under_workdisk",
    "safe_float",
    "strip_proxies",
]
