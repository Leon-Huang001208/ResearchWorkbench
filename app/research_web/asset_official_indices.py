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
from .datahub.overseas_index_identity import HSI_PRICE_CODES, nasdaq_classic_rows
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


def _records(market, data):
    if market == "HK":
        payload = json.loads(data)
        if str(payload["code"]) != "0":
            raise ValueError("hsi_directory_failed")
        for row in payload["data"]:
            if row["regionId"] == "hongkong":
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
    items = []
    seen = set()
    for code, name, asset, short, extra in _records(market, data):
        if code in seen or not isinstance(name, str) or not name.strip():
            raise ValueError("invalid_official_directory")
        seen.add(code)
        aliases = [short] if isinstance(short, str) and short else []
        if market == "HK" and code in HSI_PRICE_CODES:
            symbol, _ = HSI_PRICE_CODES[code]
            if short != symbol or extra["index_type"] != "PI":
                raise ValueError("hsi_price_identity_mismatch")
            aliases.append(asset)
            asset = symbol + ".HI"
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
                "aliases": aliases,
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

    def __init__(self, root, market):
        self.market = market
        self.provider = "hang_seng_indexes" if market == "HK" else "nasdaq_directory"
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

    async def _load(self):
        data = bytearray()
        async with (
            httpx.AsyncClient(timeout=12, follow_redirects=False) as client,
            client.stream("GET", URLS[self.market]) as response,
        ):
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 4 * 1024 * 1024:
                    raise ValueError("index_directory_too_large")
        items = await asyncio.to_thread(parse_directory, self.market, data)
        return {"items": items, "retrieved_at": datetime.now(UTC).isoformat()}
