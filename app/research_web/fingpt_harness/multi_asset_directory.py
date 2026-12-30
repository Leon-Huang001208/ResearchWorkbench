"""Account-scoped full-market CN ETF, public fund, active convertible bond, and official index directory.

Uses official read-only public endpoints (Eastmoney ETF/fund/CB, CSI official index list,
CNI/SZSE official index list, Hang Seng Indexes Simplified Chinese metadata, and Huazheng
Index Explorer v2), persists a compact 0600 JSON cache with a 24h TTL under the account's
Store root, and serves millisecond in-memory pinyin/code/name searches.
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
from ..asset_official_indices import KNOWN as OFFICIAL_INDEX_KNOWN
from ..datahub.overseas_index_identity import HSI_PRICE_CODES
from ..tenant_policy import local_data_bridge_required

log = get_logger(__name__)

FUND_SEARCH_URL = "https://fund.eastmoney.com/js/fundcode_search.js"
CB_LIST_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
CB_COLUMNS = "SECURITY_CODE,SECURITY_NAME_ABBR,TRADE_MARKET,LISTING_DATE,DELIST_DATE"
CSI_INDEX_LIST_URL = "https://www.csindex.com.cn/csindex-home/index-list/query-index-item"
CNI_INDEX_LIST_URL = "https://www.cnindex.com.cn/index/indexList"
HSI_SCHI_INDEX_LIST_URL = (
    "https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/"
    "product-data/pub/indexes/metadata/v2?data=allIndexes&language=schi"
)
HUAZHENG_INDEX_LIST_URL = "https://idmt.chindices.com/idmt-backend/api/v2/index/query"

TTL_SECONDS = 24 * 60 * 60
MAX_FUND_BYTES = 8 * 1024 * 1024
MAX_INDEX_BYTES = 8 * 1024 * 1024
MAX_CB_PAGES = 6
CB_PAGE_SIZE = 500
HUAZHENG_PAGE_SIZE = 200
MAX_HUAZHENG_PAGES = 8
CACHE_SCHEMA_VERSION = 2

_FUND_ARRAY_RE = re.compile(r"var\s+r\s*=\s*(\[.*\])\s*;", re.DOTALL)
_SSE_ETF_RE = re.compile(r"^(?:51[0-8]\d{3}|56\d{4}|58\d{4})$")
_SZSE_ETF_RE = re.compile(r"^159\d{3}$")
_SIX_DIGITS_RE = re.compile(r"^\d{6}$")
_CSI_CODE_RE = re.compile(r"^(?:000\d{3}|399\d{3}|899\d{3}|93\d{4}|95\d{4}|[HNL]\d{5})$")
_CNI_CODE_RE = re.compile(r"^[A-Z0-9]{4,12}$")
_HUAZHENG_CODE_RE = re.compile(r"^[A-Z0-9]{4,12}$")

# Tuple shape in memory: (symbol, code, name, name_low, py_low, asset_type, market)
_IndexRow = tuple[str, str, str, str, str, str, str]

_TYPE_PRIORITY = {
    "index": 4,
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


def parse_csindex_rows(raw_rows: list[dict[str, Any]]) -> list[list[str]]:
    """Parse official CSI/SSE/BSE index rows from `csindex.com.cn/csindex-home/index-list/query-index-item`."""
    rows: list[list[str]] = []
    seen: set[str] = set()
    for entry in raw_rows or []:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("indexCode") or "").strip().upper()
        name = str(entry.get("indexName") or "").strip()
        if not code or not name or not _CSI_CODE_RE.match(code):
            continue
        if code.startswith("000"):
            symbol = f"{code}.SH"
        elif code.startswith("399"):
            symbol = f"{code}.SZ"
        elif code.startswith("899"):
            symbol = f"{code}.BJ"
        else:
            symbol = f"{code}.CSI"
        if symbol in seen:
            continue
        seen.add(symbol)
        py_low = _name_pinyin_abbr(name)
        rows.append([symbol, code, name, py_low, "index", "CN"])
    return rows


def parse_cni_index_rows(raw_rows: list[dict[str, Any]]) -> list[list[str]]:
    """Parse official Shenzhen & CNI (国证) index rows from `cnindex.com.cn/index/indexList`."""
    rows: list[list[str]] = []
    seen: set[str] = set()
    for entry in raw_rows or []:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("indexcode") or "").strip().upper()
        name = str(entry.get("indexname") or "").strip()
        if not code or not name or not _CNI_CODE_RE.match(code):
            continue
        symbol = f"{code}.SZ" if re.fullmatch(r"399\d{3}", code) else f"{code}.CNI"
        if symbol in seen:
            continue
        seen.add(symbol)
        py_low = _name_pinyin_abbr(name)
        rows.append([symbol, code, name, py_low, "index", "CN"])
    return rows


def parse_hsi_schi_rows(raw_rows: list[dict[str, Any]]) -> list[list[str]]:
    """Parse official Hang Seng Indexes Simplified Chinese catalog from `hsi.com.hk`."""
    rows: list[list[str]] = []
    seen: set[str] = set()
    known_hk = OFFICIAL_INDEX_KNOWN.get("HK") or {}
    for entry in raw_rows or []:
        if not isinstance(entry, dict):
            continue
        official_code = str(entry.get("indexCode") or "").strip()
        name = str(entry.get("indexName") or "").strip()
        short = str(entry.get("indexShortName") or "").strip().upper()
        idx_type = str(entry.get("indexType") or "").strip()
        if not official_code or not name or not re.fullmatch(r"[0-9]{5}\.[0-9]{2}", official_code):
            continue
        if official_code in known_hk:
            symbol = known_hk[official_code]
            code = short or symbol.split(".", 1)[0]
        elif official_code in HSI_PRICE_CODES and idx_type == "PI":
            mapped_short, _ = HSI_PRICE_CODES[official_code]
            symbol = f"{mapped_short}.HI"
            code = mapped_short
        else:
            symbol = f"HSI{official_code.replace('.', 'V')}.HI"
            code = short or symbol.split(".", 1)[0]
        if symbol in seen:
            continue
        seen.add(symbol)
        # Preserve return-basis clarity for TRI variants when name doesn't already distinguish it
        display_name = name
        if idx_type == "TRI_Grs" and "全收益" not in display_name and "总回报" not in display_name:
            display_name = f"{display_name}（总回报）"
        elif (
            idx_type == "TRI_Net" and "净回报" not in display_name and "净收益" not in display_name
        ):
            display_name = f"{display_name}（净回报）"
        py_parts = [_name_pinyin_abbr(name)]
        if short:
            py_parts.append(short.lower())
        py_parts.append(official_code.lower())
        py_low = " ".join(p for p in py_parts if p)
        rows.append([symbol, code, display_name, py_low, "index", "HK"])
    return rows


def parse_huazheng_index_rows(raw_rows: list[dict[str, Any]]) -> list[list[str]]:
    """Parse official Huazheng (华证) index rows from `idmt.chindices.com/idmt-backend/api/v2/index/query`."""
    rows: list[list[str]] = []
    seen: set[str] = set()
    for entry in raw_rows or []:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("indexCode") or "").strip().upper()
        name = str(entry.get("indexName") or entry.get("fullName") or "").strip()
        if not code or not name or not _HUAZHENG_CODE_RE.match(code):
            continue
        symbol = f"{code}.SSI"
        if symbol in seen:
            continue
        seen.add(symbol)
        py_low = _name_pinyin_abbr(name)
        rows.append([symbol, code, name, py_low, "index", "CN"])
    return rows


class MultiAssetDirectory:
    """Lazy, TTL-cached directory for CN ETFs, public funds, convertible bonds, and official indices."""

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
        self._counts: dict[str, int] = {"index": 0, "etf": 0, "fund": 0, "bond": 0}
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
        counts = {"index": 0, "etf": 0, "fund": 0, "bond": 0}
        seen_symbols: set[str] = set()
        for row in compact_rows:
            if not isinstance(row, list) or len(row) < 6:
                continue
            symbol, code, name, py_low, asset_type, market = (str(v) for v in row[:6])
            if not symbol or not name:
                continue
            sym_key = symbol.upper()
            if sym_key in seen_symbols:
                continue
            seen_symbols.add(sym_key)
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

        async def _load_csindex() -> list[list[str]]:
            try:
                resp = await client.post(
                    CSI_INDEX_LIST_URL,
                    json={
                        "sorter": {"sortField": "null", "sortOrder": None},
                        "pager": {"pageNum": 1, "pageSize": 5000},
                        "indexFilter": {"indexSeries": None},
                    },
                    headers={"Content-Type": "application/json;charset=UTF-8"},
                )
                resp.raise_for_status()
                if len(resp.content) > MAX_INDEX_BYTES:
                    raise ValueError("csindex_catalog_too_large")
                payload = resp.json()
                raw_rows = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(raw_rows, list):
                    return []
                return await asyncio.to_thread(parse_csindex_rows, raw_rows)
            except Exception as exc:  # noqa: BLE001 - partial load still useful
                log.warning(
                    "multi_asset_directory_csindex_fetch_failed",
                    error_type=type(exc).__name__,
                )
                return []

        async def _load_cni() -> list[list[str]]:
            try:
                resp = await client.get(
                    CNI_INDEX_LIST_URL,
                    params={"channelCode": "-1", "rows": "2000", "pageNum": "1"},
                )
                resp.raise_for_status()
                payload = resp.json()
                data_obj = payload.get("data") if isinstance(payload, dict) else None
                raw_rows = data_obj.get("rows") if isinstance(data_obj, dict) else None
                if not isinstance(raw_rows, list):
                    return []
                return await asyncio.to_thread(parse_cni_index_rows, raw_rows)
            except Exception as exc:  # noqa: BLE001 - partial load still useful
                log.warning(
                    "multi_asset_directory_cni_fetch_failed",
                    error_type=type(exc).__name__,
                )
                return []

        async def _load_hsi_schi() -> list[list[str]]:
            try:
                resp = await client.get(HSI_SCHI_INDEX_LIST_URL)
                resp.raise_for_status()
                payload = resp.json()
                if not isinstance(payload, dict) or str(payload.get("code", "")) != "0":
                    return []
                raw_rows = payload.get("data")
                if not isinstance(raw_rows, list):
                    return []
                return await asyncio.to_thread(parse_hsi_schi_rows, raw_rows)
            except Exception as exc:  # noqa: BLE001 - partial load still useful
                log.warning(
                    "multi_asset_directory_hsi_fetch_failed",
                    error_type=type(exc).__name__,
                )
                return []

        async def _load_huazheng() -> list[list[str]]:
            try:
                base_filters = {
                    "assetClass": [],
                    "indexCategory": [],
                    "usesExternalData": None,
                    "isBranded": None,
                    "productCodeOrName": None,
                    "ioscoFlag": None,
                    "indexType": None,
                    "marketCoverage": [],
                    "weightingMethod": [],
                    "componentCount": [],
                    "adjustFrequency": [],
                    "hotspot": [],
                }

                async def _hz_page(page: int) -> tuple[list[dict[str, Any]], int]:
                    resp = await client.post(
                        HUAZHENG_INDEX_LIST_URL,
                        json={
                            "queryParam": "",
                            "filters": base_filters,
                            "pageable": {
                                "page": page,
                                "size": HUAZHENG_PAGE_SIZE,
                                "sort": {"field": None, "direction": "asc"},
                            },
                        },
                        headers={"Accept-Language": "zh-CN"},
                    )
                    resp.raise_for_status()
                    payload = resp.json()
                    data_obj = payload.get("data") if isinstance(payload, dict) else None
                    recs = data_obj.get("records") if isinstance(data_obj, dict) else None
                    total_pages = (
                        int(data_obj.get("totalPages") or 1) if isinstance(data_obj, dict) else 1
                    )
                    if not isinstance(recs, list):
                        return [], total_pages
                    return [r for r in recs if isinstance(r, dict)], total_pages

                first_recs, total_pages = await _hz_page(1)
                all_recs = list(first_recs)
                capped = min(total_pages, MAX_HUAZHENG_PAGES)
                if capped >= 2:
                    extra = await asyncio.gather(
                        *(_hz_page(p) for p in range(2, capped + 1)),
                        return_exceptions=True,
                    )
                    for item in extra:
                        if isinstance(item, tuple):
                            all_recs.extend(item[0])
                return await asyncio.to_thread(parse_huazheng_index_rows, all_recs)
            except Exception as exc:  # noqa: BLE001 - partial load still useful
                log.warning(
                    "multi_asset_directory_huazheng_fetch_failed",
                    error_type=type(exc).__name__,
                )
                return []

        async with httpx.AsyncClient(**client_kwargs) as client:
            (
                fund_rows,
                cb_rows,
                csi_rows,
                cni_rows,
                hsi_rows,
                hz_rows,
            ) = await asyncio.gather(
                _load_funds(),
                _load_cbs(),
                _load_csindex(),
                _load_cni(),
                _load_hsi_schi(),
                _load_huazheng(),
            )

        combined = [*csi_rows, *cni_rows, *hsi_rows, *hz_rows, *cb_rows, *fund_rows]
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
                index=self._counts["index"],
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
            code_low = code.lower()
            sym_low = symbol.lower()
            if (
                q_low not in py_low
                and q_low not in name_low
                and q_low not in code_low
                and q_low not in sym_low
            ):
                continue
            if q_low == code_low or q_low == sym_low or q_low == name_low:
                score = 1000
            elif py_low and (q_low == py_low or q_low in py_low.split()):
                score = 950
            elif code_low.startswith(q_low) or sym_low.startswith(q_low):
                score = 820
            elif name_low.startswith(q_low):
                score = 780
            elif py_low.startswith(q_low) or any(tok.startswith(q_low) for tok in py_low.split()):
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
