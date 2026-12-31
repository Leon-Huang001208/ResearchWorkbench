"""HTTP fetch, disk cache, region/number parsing, and watchlist matching helpers."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..discovery.sources import string
from ._facade import _facade

log = get_logger(__name__)

_HTTP_TIMEOUT = 4.5
_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
_ALLOWED_HOSTS = frozenset(
    {
        "finance.pae.baidu.com",
        "datacenter-web.eastmoney.com",
        "www.cls.cn",
        "date.nager.at",
        "www.1823.gov.hk",
        "www.treasurydirect.gov",
    }
)

_REGION_PREFIX_MAP: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("中国", "内地", "沪深", "央行", "LPR", "社融", "上交所", "深交所"), "CN", "中国"),
    (("香港", "港交所", "恒生", "南向"), "HK", "香港"),
    (("美国", "美联储", "FOMC", "纽交所", "纳斯达克", "EIA", "API", "ADP", "初请"), "US", "美国"),
    (("欧元区", "欧洲", "德国", "法国", "意大利", "西班牙", "瑞士"), "EU", "欧元区"),
    (("日本", "日央行", "东京"), "JP", "日本"),
    (("英国", "英央行", "伦敦"), "GB", "英国"),
)

_NUM_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


def _infer_region_from_text(
    text: str, default: tuple[str, str] = ("GLOBAL", "全球")
) -> tuple[str, str]:
    clean = text.strip()
    for keywords, code, label in _REGION_PREFIX_MAP:
        if any(k in clean for k in keywords):
            return code, label
    return default


def _parse_float(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = str(raw).replace(",", "").strip()
    if not cleaned or cleaned in {"—", "-", "--", "待公布", "null", "None"}:
        return None
    m = _NUM_RE.search(cleaned)
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def compute_surprise_direction(
    actual: str | None, forecast: str | None, previous: str | None = None
) -> str:
    fac = _facade()
    a = fac._parse_float(actual)
    if a is None:
        return "pending"
    ref = fac._parse_float(forecast)
    if ref is None:
        ref = fac._parse_float(previous)
    if ref is None:
        return "flat"
    if a > ref + 1e-9:
        return "up"
    if a < ref - 1e-9:
        return "down"
    return "flat"


def _clean_val(raw: Any) -> str | None:
    text = string(raw, 40).strip()
    if not text or text in {"-", "--", "—", "null", "None", "nan"}:
        return None
    return text


def _fetch_json_sync(url: str, *, timeout: float = _HTTP_TIMEOUT) -> Any:
    from ..datahub.pit_facade import fetch_calendar_json

    fac = _facade()
    return fetch_calendar_json(
        url,
        allowed_hosts=fac._ALLOWED_HOSTS,
        user_agent=fac._USER_AGENT,
        timeout=timeout,
    )


def _cache_dir_from_research(research: Any) -> Path:
    store = getattr(research, "store", None)
    data_dir = getattr(store, "data_dir", None) or getattr(store, "root", None)
    if isinstance(data_dir, (str, Path)) and str(data_dir):
        base = Path(data_dir) / "calendar_cache"
    else:
        base = Path.home() / ".research-workbench" / "cache" / "calendar"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return base


def _read_disk_cache(cache_dir: Path, key: str, max_age_s: float) -> Any | None:
    path = cache_dir / f"{key}.json"
    if not path.is_file():
        return None
    try:
        stat = path.stat()
        if time.time() - stat.st_mtime > max_age_s:
            return None
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_disk_cache_stale(cache_dir: Path, key: str) -> Any | None:
    path = cache_dir / f"{key}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_disk_cache(cache_dir: Path, key: str, payload: Any) -> None:
    path = cache_dir / f"{key}.json"
    tmp = cache_dir / f".{key}.{os.getpid()}.tmp"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        log.debug("calendar_disk_cache_write_failed", key=key, error_type=type(exc).__name__)


async def _cached_fetch(
    cache_dir: Path,
    cache_key: str,
    fetcher: Any,
    *,
    ttl_s: float = 900.0,
    refresh: bool = False,
) -> tuple[Any, str]:
    fac = _facade()
    if not refresh:
        cached = fac._read_disk_cache(cache_dir, cache_key, ttl_s)
        if cached is not None:
            return cached, "cached"
    try:
        data = await asyncio.to_thread(fetcher)
        if data is not None:
            fac._write_disk_cache(cache_dir, cache_key, data)
            return data, "ready"
    except Exception as exc:  # noqa: BLE001
        log.warning("calendar_source_fetch_failed", key=cache_key, error_type=type(exc).__name__)
    stale = fac._read_disk_cache_stale(cache_dir, cache_key)
    if stale is not None:
        return stale, "cached"
    return None, "unavailable"


def _extract_watchlist_sets(store: Any) -> tuple[set[str], set[str]]:
    """Return (full_codes e.g. 600519.SH, bare_codes e.g. 600519 / AAPL / 00700)."""
    full_codes: set[str] = set()
    bare_codes: set[str] = set()
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return full_codes, bare_codes
    watchlists = data.get("watchlists")
    iter_wl = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else watchlists if isinstance(watchlists, list) else []
    )
    for wl in iter_wl:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            raw = string(entry.get("asset") or entry.get("code"), 32).strip().upper()
            if not raw:
                continue
            full_codes.add(raw)
            bare_codes.add(raw.split(".")[0])
    return full_codes, bare_codes


def _is_watchlist_match(code: str, full_codes: set[str], bare_codes: set[str]) -> bool:
    if not code:
        return False
    upper = code.strip().upper()
    return upper in full_codes or upper.split(".")[0] in bare_codes
