"""Read-only public index identities. No vendor credentials, price mapping or disk cache."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import UTC, datetime
from io import BytesIO
from zipfile import ZipFile

import httpx

from .asset_directory import AssetDirectory
from .datahub.overseas_indices import nasdaq_classic_rows
from .tenant_policy import local_data_bridge_required

URLS = {
    "HK": "https://www.hsi.com.hk/api/wsit-hsi-ddoc-ea-public-website-proxy/v1/"
    "product-data/pub/indexes/metadata/v2?data=allIndexes&language=eng",
    "US": "https://indexes.nasdaqomx.com/Index/ExportDirectory",
}
# Reuse verified business identities. Publisher short names alone are not stable keys.
KNOWN = {
    "HK": {"00001.00": "HSI", "00014.00": "HSCEI", "02083.00": "HSTECH", "00011.00": "HSCI.HI"},
    "US": {"COMP": "NASDAQ"},
}


# Official code, short name, version and region are independent publisher fields.
# Listing scopes come from the three methodologies cited in docs/overseas-indices.md.
REGIONAL = {
    "01041.00": ("AHXAH", "PI", "chinaah", "cross", ("HK",)),
    "11041.00": ("AHXAH TRI", "TRI_Grs", "totalreturn", "cross", ("HK",)),
    "21041.00": ("AHXAH NET TRI", "TRI_Net", "totalreturn", "cross", ("HK",)),
    "03101.00": ("HSUST", "PI", "hsust", "cross", ("HK", "US")),
    "13101.00": ("HSUST-TOTAL RETURN", "TRI_Grs", "totalreturn", "cross", ("HK", "US")),
    "23101.00": ("HSUST-NET TOTAL RETURN", "TRI_Net", "totalreturn", "cross", ("HK", "US")),
    "03110.00": ("HSUSH", "PI", "hsush", "overseas", ("US",)),
    "13110.00": ("HSUSH TRI", "TRI_Grs", "totalreturn", "overseas", ("US",)),
    "23110.00": ("HSUSH NTRI", "TRI_Net", "totalreturn", "overseas", ("US",)),
}


def _regional_items(data):
    payload = json.loads(data)
    if str(payload["code"]) != "0":
        raise ValueError("hsi_directory_failed")
    items = {}
    for row in payload["data"]:
        code = row.get("indexCode")
        if code not in REGIONAL:
            continue
        short, version, series, region, markets = REGIONAL[code]
        name = row.get("indexName")
        if (
            code in items
            or row.get("indexShortName") != short
            or row.get("indexType") != version
            or row.get("indexSeriesCode") != series
            or row.get("regionId") != region
            or not isinstance(name, str)
            or not name.strip()
        ):
            raise ValueError("hsi_regional_identity_mismatch")
        items[code] = {
            "asset": "HSI" + code.replace(".", "V") + ".HSID",
            "asset_type": "index",
            "provider": "hang_seng_indexes",
            "code": code,
            "official_code": code,
            "name": name.strip(),
            "aliases": [short],
            "pinyin_abbr": "",
            "index_type": version,
            "region_id": region,
            "market": region.upper(),
            "search_markets": list(markets),
            "directory_only": True,
        }
    if items.keys() != REGIONAL.keys():
        raise ValueError("incomplete_hsi_regional_directory")
    return list(items.values())


def _records(market, data):
    if market == "HK":
        payload = json.loads(data)
        if str(payload["code"]) != "0":
            raise ValueError("hsi_directory_failed")
        for row in payload["data"]:
            if row.get("indexCode") not in REGIONAL and row["regionId"] == "hongkong":
                code = row["indexCode"]
                if not re.fullmatch(r"[0-9]{5}\.[0-9]{2}", code):
                    raise ValueError("invalid_hsi_code")
                yield code, row["indexName"], "HSI" + code.replace(".", "V") + ".HI", row.get(
                    "indexShortName"
                ), {"index_type": row["indexType"]}
        return
    from openpyxl import load_workbook

    with ZipFile(BytesIO(data)) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > 32 * 1024 * 1024:
            raise ValueError("index_directory_too_large")
    book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        values = book["Index Directory"].values
        header = next(values)
        for row in nasdaq_classic_rows(dict(zip(header, values_row)) for values_row in values):
            code = row["Symbol"]
            if not re.fullmatch(r"[A-Z0-9]{1,29}", code):
                raise ValueError("invalid_nasdaq_symbol")
            yield code, row["Name"], code + ".GI", None, {
                "currency": row["Currency"],
                "entitlement": row["Entitlement"],
            }
    finally:
        book.close()


def parse_directory(market, data):
    if market == "HS":
        return _regional_items(data)
    items = []
    seen = set()
    for code, name, asset, short, extra in _records(market, data):
        if code in seen or not isinstance(name, str) or not name.strip():
            raise ValueError("invalid_official_directory")
        seen.add(code)
        items.append(
            {
                "asset": KNOWN[market].get(code, asset),
                "code": code,
                "official_code": code,
                "name": name.strip(),
                "market": market,
                "exchange": market,
                "asset_type": "index",
                "directory_only": True,
                "aliases": [short] if isinstance(short, str) and short else [],
                "pinyin_abbr": "",
                "provider": "hang_seng_indexes" if market == "HK" else "nasdaq_directory",
                **extra,
            }
        )
    if not seen.issuperset(KNOWN[market]):
        raise ValueError("incomplete_official_directory")
    return items


class OfficialIndices(AssetDirectory):
    """Reuse the account's background refresh, TTL, stale status and redacted load errors."""

    def __init__(self, root, market, *, shared=None):
        self._shared = shared
        self._pending = None
        self.market = market
        self.provider = "nasdaq_directory" if market == "US" else "hang_seng_indexes"
        super().__init__(root, loader=self._load, fingerprint=self._scope)

    def _scope(self):
        if local_data_bridge_required():
            raise PermissionError("directory_unauthorized")
        return self.provider

    def _restore(self, revision):
        # Publisher lists stay in memory, separate from the Tinysoft offline snapshot.
        return None

    def _persist(self, record):
        return None

    @staticmethod
    def validate_items(value):
        return value["items"]

    async def _download(self):
        data = bytearray()
        async with (
            httpx.AsyncClient(timeout=12, follow_redirects=False) as client,
            client.stream("GET", URLS["HK" if self.market == "HS" else self.market]) as response,
        ):
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 4 * 1024 * 1024:
                    raise ValueError("index_directory_too_large")
        return data

    async def _load(self):
        # Share only the in-flight download within this account. Refresh state,
        # validation failures and stale snapshots remain independent.
        source = self._shared or self
        if source._pending is None or source._pending.done():
            source._pending = asyncio.create_task(source._download())
        pending = source._pending
        try:
            data = await pending
        finally:
            if source._pending is pending:
                source._pending = None
        items = await asyncio.to_thread(parse_directory, self.market, data)
        return {"items": items, "retrieved_at": datetime.now(UTC).isoformat()}
