"""Account-scoped full-market CN ETF, public fund, and active convertible bond directory.

Uses two already-registered read-only Eastmoney endpoints (`fundcode_search.js` and
`RPT_BOND_CB_LIST`), persists a compact 0600 JSON cache with a 24h TTL under the
account's Store root, and serves millisecond in-memory pinyin/code/name searches.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from core.observability import get_logger

from ..asset_directory import pinyin_abbr
from ..tenant_policy import local_data_bridge_required

log = get_logger(__name__)

FUND_SEARCH_URL = "https://fund.eastmoney.com/js/fundcode_search.js"
CB_LIST_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
CB_COLUMNS = "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_MARKET,LISTING_DATE,DELIST_DATE"

TTL_SECONDS = 24 * 60 * 60
MAX_FUND_BYTES = 8 * 1024 * 1024
MAX_CB_PAGES = 6
CB_PAGE_SIZE = 500
CACHE_SCHEMA_VERSION = 1

_FUND_ARRAY_RE = re.compile(r"var\s+r\s*=\s*(\[.*\])\s*;", re.DOTALL)
_SSE_ETF_RE = re.compile(r"^(?:51[0-8]\d{3}|56\d{4}|58\d{4})$")
_SZSE_ETF_RE = re.compile(r"^159\d{3}$")
_SIX_DIGITS_RE = re.compile(r"^\d{6}$")

# Tuple shape in memory: (symbol, code, name, name_low, py_low, asset_type, market)
_IndexRow = tuple[str, str, str, str, str, str, str]

_TYPE_PRIORITY = {
    "etf": 3,
    "bond": 2,
    "fund": 1,
}

# Common GB2312 Level-2 characters frequently used in CN convertible bond / security names
# that fall outside `asset_directory.pinyin_abbr`'s Level-1 range.
_EXTRA_PINYIN_INITIALS: dict[str, str] = {
    "晖": "h",
    "晟": "s",
    "昊": "h",
    "昱": "y",
    "烨": "y",
    "祺": "q",
    "鑫": "x",
    "睿": "r",
    "皓": "h",
    "泓": "h",
    "瀚": "h",
    "奕": "y",
    "宸": "c",
    "甬": "y",
    "麒": "q",
    "麟": "l",
    "炜": "w",
    "钰": "y",
    "锂": "l",
    "钛": "t",
    "锆": "g",
    "钼": "m",
    "钨": "w",
    "镓": "j",
    "锗": "z",
    "铟": "y",
    "珀": "p",
    "恺": "k",
    "沐": "m",
    "孚": "f",
    "岚": "l",
    "嵘": "r",
    "崧": "s",
    "玮": "w",
    "瑛": "y",
    "璞": "p",
    "璟": "j",
    "璐": "l",
    "璨": "c",
    "玺": "x",
    "旻": "m",
    "昕": "x",
    "昇": "s",
    "昀": "y",
    "晔": "y",
    "曦": "x",
    "焱": "y",
    "煜": "y",
    "熙": "x",
    "熠": "y",
    "燊": "s",
    "珑": "l",
    "琦": "q",
    "琪": "q",
    "瑶": "y",
    "瑾": "j",
    "璇": "x",
    "珩": "h",
    "珉": "m",
    "珈": "j",
    "珂": "k",
    "珏": "j",
    "菁": "j",
    "萃": "c",
    "萱": "x",
    "荟": "h",
    "茗": "m",
    "荃": "q",
    "茜": "q",
    "鹭": "l",
    "鲲": "k",
    "鼎": "d",
    "徕": "l",
    "迈": "m",
}


def _name_pinyin_abbr(name: str) -> str:
    parts: list[str] = []
    for ch in name:
        if ch.isascii():
            if ch.isalnum():
                parts.append(ch.lower())
            continue
        extra = _EXTRA_PINYIN_INITIALS.get(ch)
        if extra:
            parts.append(extra)
        else:
            py = pinyin_abbr(ch)
            if py:
                parts.append(py)
    return "".join(parts)


def parse_eastmoney_fund_catalog(raw_text: str) -> list[list[str]]:
    """Parse `fundcode_search.js` into compact `[symbol, code, name, py_low, asset_type, market]` rows."""
    match = _FUND_ARRAY_RE.search(raw_text or "")
    if not match:
        raise ValueError("eastmoney_fund_catalog_invalid")
    payload = json.loads(match.group(1))
    if not isinstance(payload, list) or not payload:
        raise ValueError("eastmoney_fund_catalog_empty")

    rows: list[list[str]] = []
    seen: set[str] = set()
    for entry in payload:
        if not isinstance(entry, list) or len(entry) < 3:
            continue
        code = str(entry[0] or "").strip()
        if not _SIX_DIGITS_RE.match(code):
            continue
        name = str(entry[2] or "").strip()
        if not name:
            continue
        py_raw = str(entry[1] or "").strip().lower()
        py_low = py_raw or pinyin_abbr(name).lower()

        is_linked = "联接" in name
        name_upper = name.upper()
        if not is_linked and _SSE_ETF_RE.match(code) and "ETF" in name_upper:
            symbol = f"{code}.SH"
            asset_type = "etf"
            market = "CN"
        elif not is_linked and _SZSE_ETF_RE.match(code):
            symbol = f"{code}.SZ"
            asset_type = "etf"
            market = "CN"
        else:
            symbol = f"{code}.OF"
            asset_type = "fund"
            market = "OF"

        if symbol in seen:
            continue
        seen.add(symbol)
        rows.append([symbol, code, name, py_low, asset_type, market])
    return rows


def parse_eastmoney_cb_rows(raw_rows: list[dict[str, Any]]) -> list[list[str]]:
    """Parse active listed SH/SZ convertible bonds from `RPT_BOND_CB_LIST`."""
    rows: list[list[str]] = []
    seen: set[str] = set()
    for entry in raw_rows or []:
        if not isinstance(entry, dict):
            continue
        if not entry.get("LISTING_DATE") or entry.get("DELIST_DATE"):
            continue
        code = str(entry.get("SECURITY_CODE") or "").strip()
        name = str(entry.get("SECURITY_NAME_ABBR") or "").strip()
        trade_market = str(entry.get("TRADE_MARKET") or "").strip().upper()
        if not _SIX_DIGITS_RE.match(code) or not name:
            continue
        if trade_market == "CNSESH":
            suffix = "SH"
        elif trade_market == "CNSESZ":
            suffix = "SZ"
        else:
            continue
        symbol = f"{code}.{suffix}"
        if symbol in seen:
            continue
        seen.add(symbol)
        py_low = _name_pinyin_abbr(name)
        rows.append([symbol, code, name, py_low, "bond", "CN"])
    return rows


class MultiAssetDirectory:
    """Lazy, TTL-cached directory for all CN ETFs, public funds, and active convertible bonds."""

    def __init__(
        self,
        root: Path,
        *,
        clock=time.time,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.root = Path(root) / "asset-directory-multi"
        self.cache_path = self.root / "index.json"
        self.clock = clock
        self._transport = transport
        self._index: list[_IndexRow] = []
        self._retrieved_epoch: float = 0.0
        self._counts: dict[str, int] = {"etf": 0, "fund": 0, "bond": 0}
        self._task: asyncio.Task[None] | None = None
        self._closed = False
        self._disk_checked = False
        self._last_error_epoch: float = 0.0

    @property
    def active(self) -> bool:
        return self._task is not None and not self._task.done()

    def stats(self) -> dict[str, Any]:
        self._ensure_disk_loaded()
        return {
            "total": len(self._index),
            "counts": dict(self._counts),
            "retrieved_epoch": self._retrieved_epoch,
            "fresh": self._is_fresh(),
            "loading": self.active,
        }

    def _is_fresh(self) -> bool:
        return bool(self._index) and (self.clock() - self._retrieved_epoch) < TTL_SECONDS

    def _compile_rows(self, compact_rows: list[list[str]]) -> None:
        compiled: list[_IndexRow] = []
        counts = {"etf": 0, "fund": 0, "bond": 0}
        for row in compact_rows:
            if not isinstance(row, list) or len(row) < 6:
                continue
            symbol, code, name, py_low, asset_type, market = (str(v) for v in row[:6])
            if not symbol or not name:
                continue
            compiled.append((symbol, code, name, name.lower(), py_low.lower(), asset_type, market))
            if asset_type in counts:
                counts[asset_type] += 1
        self._index = compiled
        self._counts = counts

    def _ensure_disk_loaded(self) -> None:
        if self._disk_checked:
            return
        self._disk_checked = True
        try:
            if not self.cache_path.is_file():
                return
            info = self.cache_path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 24 * 1024 * 1024:
                return
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != CACHE_SCHEMA_VERSION:
                return
            items = data.get("items")
            if not isinstance(items, list) or not items:
                return
            self._compile_rows(items)
            self._retrieved_epoch = float(data.get("retrieved_epoch") or 0.0)
        except Exception as exc:  # noqa: BLE001 - corrupted cache must degrade gracefully
            log.debug("multi_asset_directory_cache_read_skipped", error_type=type(exc).__name__)

    def _persist_cache(self, compact_rows: list[list[str]], retrieved_epoch: float) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(self.root, 0o700)
            except OSError:
                pass
            payload = {
                "version": CACHE_SCHEMA_VERSION,
                "retrieved_epoch": retrieved_epoch,
                "retrieved_at": datetime.now(UTC).isoformat(),
                "counts": dict(self._counts),
                "items": compact_rows,
            }
            fd, tmp_name = tempfile.mkstemp(
                prefix=".multi-dir-",
                suffix=".tmp",
                dir=str(self.root),
            )
            try:
                os.chmod(tmp_name, 0o600)
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
                os.replace(tmp_name, self.cache_path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except Exception as exc:  # noqa: BLE001 - cache write failure must not break search
            log.warning("multi_asset_directory_cache_write_failed", error_type=type(exc).__name__)

    async def _fetch_all(self) -> list[list[str]]:
        if local_data_bridge_required():
            raise PermissionError("directory_unauthorized")
        client_kwargs: dict[str, Any] = {
            "timeout": httpx.Timeout(12.0, connect=6.0),
            "follow_redirects": False,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        fund_rows: list[list[str]] = []
        cb_rows: list[list[str]] = []

        async def _load_funds() -> list[list[str]]:
            try:
                buf = bytearray()
                async with client.stream("GET", FUND_SEARCH_URL) as resp:
                    resp.raise_for_status()
                    async for chunk in resp.aiter_bytes():
                        buf.extend(chunk)
                        if len(buf) > MAX_FUND_BYTES:
                            raise ValueError("eastmoney_fund_catalog_too_large")
                raw_text = bytes(buf).decode("utf-8-sig", errors="replace")
                return await asyncio.to_thread(parse_eastmoney_fund_catalog, raw_text)
            except Exception as exc:  # noqa: BLE001 - partial load still useful if CB succeeds
                log.warning(
                    "multi_asset_directory_fund_fetch_failed",
                    error_type=type(exc).__name__,
                )
                return []

        async def _load_cb_page(page: int) -> tuple[list[dict[str, Any]], int]:
            resp = await client.get(
                CB_LIST_URL,
                params={
                    "reportName": "RPT_BOND_CB_LIST",
                    "columns": CB_COLUMNS,
                    "pageSize": CB_PAGE_SIZE,
                    "pageNumber": page,
                    "sortColumns": "LISTING_DATE",
                    "sortTypes": "-1",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            result = data.get("result") if isinstance(data, dict) else None
            page_rows = result.get("data") if isinstance(result, dict) else None
            total_pages = int(result.get("pages") or 1) if isinstance(result, dict) else 1
            if not isinstance(page_rows, list):
                return [], total_pages
            return [r for r in page_rows if isinstance(r, dict)], total_pages

        async def _load_cbs() -> list[list[str]]:
            try:
                first_rows, total_pages = await _load_cb_page(1)
                raw_cb = list(first_rows)
                # CN convertible bonds mature in <= 6 years; top 2 pages (1,000 rows sorted by
                # LISTING_DATE DESC) cover all active listed SH/SZ convertible bonds cleanly.
                extra_pages = min(total_pages, min(MAX_CB_PAGES, 2))
                if extra_pages >= 2:
                    extra = await asyncio.gather(
                        *(_load_cb_page(p) for p in range(2, extra_pages + 1)),
                        return_exceptions=True,
                    )
                    for item in extra:
                        if isinstance(item, tuple):
                            raw_cb.extend(item[0])
                return await asyncio.to_thread(parse_eastmoney_cb_rows, raw_cb)
            except Exception as exc:  # noqa: BLE001 - partial load still useful if funds succeed
                log.warning(
                    "multi_asset_directory_cb_fetch_failed",
                    error_type=type(exc).__name__,
                )
                return []

        async with httpx.AsyncClient(**client_kwargs) as client:
            fund_rows, cb_rows = await asyncio.gather(_load_funds(), _load_cbs())

        combined = [*cb_rows, *fund_rows]
        if not combined:
            raise RuntimeError("multi_asset_directory_empty")
        return combined

    async def _refresh_runner(self) -> None:
        try:
            compact_rows = await self._fetch_all()
            if self._closed:
                return
            now = float(self.clock())
            self._compile_rows(compact_rows)
            self._retrieved_epoch = now
            self._last_error_epoch = 0.0
            await asyncio.to_thread(self._persist_cache, compact_rows, now)
            log.info(
                "multi_asset_directory_refreshed",
                total=len(self._index),
                etf=self._counts["etf"],
                fund=self._counts["fund"],
                bond=self._counts["bond"],
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            self._last_error_epoch = float(self.clock())
            log.warning("multi_asset_directory_refresh_failed", error_type=type(exc).__name__)

    def trigger_refresh(self) -> asyncio.Task[None] | None:
        """Start a non-blocking background refresh if stale and not recently failed."""
        self._ensure_disk_loaded()
        if self._closed or self._is_fresh() or local_data_bridge_required():
            return None
        if self._last_error_epoch and (self.clock() - self._last_error_epoch) < 60.0:
            return None
        if self._task is not None and not self._task.done():
            return self._task
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        self._task = loop.create_task(self._refresh_runner())
        return self._task

    async def ensure_loaded(self, *, timeout: float = 3.0) -> None:
        """Load cache from disk; if empty, wait up to `timeout`s for initial refresh."""
        self._ensure_disk_loaded()
        if self._is_fresh():
            return
        task = self.trigger_refresh()
        if self._index or task is None:
            return
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except (TimeoutError, asyncio.CancelledError, Exception):  # noqa: BLE001
            return

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        """Fast in-memory search across all cached CN ETFs, public funds, and convertible bonds."""
        self._ensure_disk_loaded()
        if not self._is_fresh():
            self.trigger_refresh()
        q_low = str(query or "").strip().lower()
        if not q_low or not self._index:
            return []

        bounded = max(1, min(50, int(limit or 12)))
        scored: list[tuple[int, int, int, _IndexRow]] = []
        for row in self._index:
            symbol, code, name, name_low, py_low, asset_type, _market = row
            if q_low not in py_low and q_low not in name_low and q_low not in code:
                continue
            sym_low = symbol.lower()
            if q_low == code or q_low == sym_low or q_low == name_low:
                score = 1000
            elif py_low and q_low == py_low:
                score = 950
            elif code.startswith(q_low):
                score = 820
            elif name_low.startswith(q_low):
                score = 780
            elif py_low.startswith(q_low):
                score = 740
            elif q_low in name_low:
                score = 540
            else:
                score = 420
            type_prio = _TYPE_PRIORITY.get(asset_type, 0)
            # Prefer concise primary share names over verbose `(后端)` / `联接C` variants on ties
            scored.append((score, type_prio, -len(name), row))

        if not scored:
            return []
        scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
        out: list[dict[str, Any]] = []
        for score, _, _, (symbol, code, name, _name_low, py_low, asset_type, market) in scored[
            :bounded
        ]:
            out.append(
                {
                    "symbol": symbol,
                    "code": code,
                    "name": name,
                    "market": market,
                    "asset_type": asset_type,
                    "pinyin_abbr": py_low,
                    "_score": score,
                }
            )
        return out

    async def close(self) -> None:
        self._closed = True
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception) as exc:  # noqa: BLE001
                log.debug("multi_asset_directory_close_cancelled", error_type=type(exc).__name__)
        self._task = None
