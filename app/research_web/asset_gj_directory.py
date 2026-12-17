"""Account-scoped GJ security master pages. No session, token or raw response persistence."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections import Counter
from datetime import UTC, datetime

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import admission as resident_admission

from .asset_directory import AssetDirectory, pinyin_abbr
from .datahub import providers, providers_gjresearch
from .datahub.broker import resolve
from .datahub.contracts import BusinessQuery
from .tenant_policy import local_data_bridge_required

log = get_logger(__name__)
SOURCE = "ext_gjresearch"
BATCH = 500
# A separate, explicitly partial batch avoids blocking the first search on 140+ US pages.
US_PRIORITY = ["AAPL", "AMZN", "BABA", "BRK.B", "GOOG", "MSFT", "NVDA", "TSLA"]
TABLES = {
    "HK.stock": (
        "hk_eq_description",
        "UID STOCK_CODE SYMBOL_NAME SECURITYTYPE STATUS NAME_EN FULL_NAME COMP_CODE CURRENCY_CODE ISTEMPORARYSYMBOL LIST_DATE DELIST_DATE EXCH_MKT_NAME_EN",
        {"SECURITYTYPE": "ORD", "STATUS": "101001000"},
    ),
    "US.stock": (
        "us_secu_main",
        "ID InnerCode CompanyCode SecuCode SecuAbbr ListedState SecuCategory SecuMarket ChiName EngName ListedDate DelistingDate",
        {"SecuCategory": [74, 75]},
    ),
    "HK.index": (
        "hk_eq_idx_description",
        "UID INDEX_CODE SYMBOL_CODE SYMBOL_NAME EXPIRE_DATE INCOME_PROCESSING_METHOD INDEX_NAME_EN LIST_DATE PUBLISHER",
        {},
    ),
}
EXCHANGES = {
    "76": "AMEX",
    "77": "NASDAQ",
    "78": "NYSE",
    "360": "NYSE Arca",
    "370": "BATS",
    "460": "OTC",
    "480": "IEX",
    "500": "Cboe BZX",
}
SYMBOL = re.compile(r"[A-Z0-9]+(?:[.\-][A-Z0-9]+)*")


def _query(key, offset, *, tickers=None):
    table, fields, filters = TABLES[key]
    if tickers:
        filters = {"SecuCode": tickers}
    args = {
        "query_type": "table",
        "table": table,
        "fields": fields.split(),
        "batch_size": BATCH,
        "offset": offset,
        "filters": [
            {"field": k, "operator": "in" if isinstance(v, list) else "eq", "value": v}
            for k, v in filters.items()
        ],
    }
    # A native limit suppresses total_rows. Bound the transport batch instead.
    return BusinessQuery(
        capability="external_data",
        source=SOURCE,
        purpose="display",
        parameters={"dataset": "data_query", "arguments_json": json.dumps(args), "limit": BATCH},
    )


def _revision(connections, key, hub=None):
    if local_data_bridge_required() or (hub is not None and hub.closed):
        raise PermissionError("directory_unauthorized")
    status = connections.source_status(SOURCE)
    if not status.get("secret_configured") or not status.get("configured"):
        raise PermissionError("directory_unconfigured")
    if hub is not None:
        probe = hub._latest_probes().get(SOURCE, {})
        if probe.get("health") == "unavailable":
            raise PermissionError("directory_unavailable")
    identity = [
        "directory-v1",
        key,
        connections.credential_service,
        connections.configuration_revision(SOURCE),
    ]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def _text(value):
    return str(value or "").strip()


def _normalize(key, row, excluded):
    market, kind = key.split(".")
    if key == "HK.stock":
        vendor = _text(row.get("STOCK_CODE"))
        if str(row.get("STATUS")) != "101001000" or row.get("SECURITYTYPE") != "ORD":
            excluded["inactive_or_other_type"] += 1
            return None
        if str(row.get("ISTEMPORARYSYMBOL")) == "1":
            excluded["temporary_symbol"] += 1
            return None
        if row.get("DELIST_DATE"):
            excluded["delist_date"] += 1
            return None
        if not re.fullmatch(r"hk[0-9]{1,5}", vendor):
            excluded["invalid_symbol"] += 1
            return None
        code = vendor[2:].zfill(5)
        name = _text(row.get("SYMBOL_NAME")) or _text(row.get("NAME_EN"))
        aliases = [row.get("NAME_EN"), row.get("FULL_NAME"), vendor]
        extra = {
            "exchange": _text(row.get("EXCH_MKT_NAME_EN")) or "HKEX",
            "currency": _text(row.get("CURRENCY_CODE")),
            "company_code": _text(row.get("COMP_CODE")),
            "listed_date": _text(row.get("LIST_DATE")),
            "security_type": "ORD",
        }
    elif key == "US.stock":
        category = str(row.get("SecuCategory"))
        exchange = EXCHANGES.get(str(row.get("SecuMarket")))
        if str(row.get("ListedState")) != "1" or category not in ("74", "75") or not exchange:
            excluded["inactive_or_other_type"] += 1
            return None
        vendor = _text(row.get("SecuCode"))
        code = vendor.upper()
        name = (
            _text(row.get("SecuAbbr"))
            or _text(row.get("ChiName"))
            or _text(row.get("EngName"))
            or code
        )
        aliases = [row.get("ChiName"), row.get("EngName")]
        extra = {
            "exchange": exchange,
            "currency": None,
            "inner_code": _text(row.get("InnerCode")),
            "company_code": _text(row.get("CompanyCode")),
            "listed_date": _text(row.get("ListedDate")),
            "security_type": "ADR" if category == "75" else "ORD",
        }
    else:
        vendor = _text(row.get("INDEX_CODE"))
        code = _text(row.get("SYMBOL_CODE")).upper()
        name = _text(row.get("SYMBOL_NAME")) or _text(row.get("INDEX_NAME_EN"))
        aliases = [row.get("INDEX_NAME_EN"), vendor]
        extra = {
            "exchange": "HK",
            "publisher": _text(row.get("PUBLISHER")),
            "return_basis_code": _text(row.get("INCOME_PROCESSING_METHOD")),
            "listed_date": _text(row.get("LIST_DATE")),
            "expire_date": _text(row.get("EXPIRE_DATE")),
            "directory_only": code not in {"HKEXAI", "HKEXSEMI"},
        }
    if not vendor or not name or len(name) > 256 or not SYMBOL.fullmatch(code) or len(code) > 29:
        excluded["invalid_symbol_or_name"] += 1
        return None
    suffix = "HI" if kind == "index" else market
    return dict(
        asset=f"{code}.{suffix}",
        code=code,
        market=market,
        asset_type=kind,
        name=name,
        provider=SOURCE,
        provider_code=vendor,
        aliases=[_text(x)[:256] for x in aliases if x],
        pinyin_abbr=pinyin_abbr(name),
        **extra,
    )


async def load_pages(key, fetch_page, *, tickers=None):
    """Require a contiguous stable total and unique upstream IDs, including excluded rows."""
    seen = set()
    items = {}
    excluded = Counter()
    ambiguous = set()
    total = None
    pages = 0
    while True:
        offset = len(seen)
        result = await fetch_page(_query(key, offset, tickers=tickers))
        if {"gjresearch_data_access_denied", "gjresearch_credential_missing"}.intersection(
            result.limitations
        ):
            raise PermissionError("directory_unauthorized")
        if result.status != "snapshot" or len(result.raw) != 1:
            raise ValueError("directory_page_failed")
        payload = providers_gjresearch.extract_mcp_payload(json.loads(result.raw[0]))["result"]
        meta = payload["meta"]
        rows = result.rows
        count = meta.get("total_rows")
        if (
            payload.get("table") != TABLES[key][0]
            or type(count) is not int
            or not 1 <= count <= 150000
            or (total is not None and total != count)
            or not 1 <= len(rows) <= BATCH
            or meta.get("row_count") != len(rows)
            or offset + len(rows) > count
        ):
            raise ValueError("directory_page_incomplete")
        total = count
        pages += 1
        for row in rows:
            uid = _text(row.get("ID" if key == "US.stock" else "UID"))
            if not uid or uid in seen:
                raise ValueError("directory_page_duplicate")
            seen.add(uid)
            item = _normalize(key, row, excluded)
            if not item:
                continue
            asset = item["asset"]
            if asset in ambiguous or asset in items:
                if items.get(asset) == item:
                    excluded["duplicate"] += 1
                else:
                    # Never resolve a reused ticker by provider order.
                    excluded["ambiguous"] += 1 + int(asset in items)
                    ambiguous.add(asset)
                    items.pop(asset, None)
            else:
                items[asset] = item
        more = len(seen) < total
        if meta.get("has_more") is not more or meta.get("next_offset") != (
            len(seen) if more else None
        ):
            raise ValueError("directory_page_gap")
        if not more:
            break
        if pages >= 320:
            raise ValueError("directory_page_budget")
    return {
        "items": list(items.values()),
        "total_count": len(items),
        "retrieved_at": datetime.now(UTC).isoformat(),
        "coverage": {
            "rows": total,
            "included": len(items),
            "pages": pages,
            "excluded": dict(excluded),
            "ambiguous": sorted(ambiguous)[:50],
        },
    }


class GJDirectory(AssetDirectory):
    provider = SOURCE
    max_bytes = 24 * 1024 * 1024

    def __init__(self, root, key, connections, *, hub=None, transport=None, priority=False):
        self.pages_fetched = 0
        self.key = key
        self.priority = priority
        self.hub = hub
        self.connections = connections
        self.transport = transport
        identity = key + ("-priority" if priority else "")
        super().__init__(
            root, loader=self._load, fingerprint=lambda: _revision(connections, identity, hub)
        )
        self.root = root / ("asset-directory-" + identity.lower().replace(".", "-"))

    def validate_items(self, value):
        rows = value.get("items")
        if (
            not isinstance(rows, list)
            or not 1 <= len(rows) <= 50000
            or len(rows) != value.get("total_count")
        ):
            raise ValueError("directory_count_invalid")
        coverage = value.get("coverage")
        if not isinstance(coverage, dict) or coverage.get("included") != len(rows):
            raise ValueError("directory_coverage_invalid")
        market, kind = self.key.split(".")
        suffix = "HI" if kind == "index" else market
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                raise TypeError("directory_item_invalid")
            code = row.get("code")
            if (
                row.get("market") != market
                or row.get("asset_type") != kind
                or row.get("provider") != SOURCE
                or not isinstance(code, str)
                or not SYMBOL.fullmatch(code)
                or len(code) > 29
                or (self.key == "HK.stock" and not re.fullmatch("[0-9]{5}", code))
                or row.get("asset") != f"{code}.{suffix}"
                or code in seen
                or not all(
                    isinstance(row.get(k), str) and row[k]
                    for k in ("name", "exchange", "provider_code")
                )
                or not isinstance(row.get("aliases"), list)
                or not all(isinstance(x, str) for x in row["aliases"])
            ):
                raise ValueError("directory_item_invalid")
            if self.key == "US.stock":
                row["currency"] = None  # Older cache entries inferred USD from the listing.
            row["pinyin_abbr"] = pinyin_abbr(row["name"])
            seen.add(code)
        return rows

    async def _load(self):
        revision = self.revision
        hub = self.hub

        async def page(query):
            if self.closed or revision != self.fingerprint():
                raise PermissionError("directory_authorization_changed")
            self.pages_fetched += 1
            return await providers.fetch(
                query, transport=self.transport, connections=self.connections
            )

        task = asyncio.current_task()
        with resident_admission():
            if hub is not None:
                resolved = resolve(
                    _query(self.key, 0),
                    probes=hub._latest_probes(),
                    connection_statuses=hub.connections.statuses(),
                )
                if resolved.provider_id != SOURCE:
                    raise PermissionError("directory_unauthorized")
                hub.directory_tasks.add(task)
            try:
                value = await load_pages(
                    self.key, page, tickers=US_PRIORITY if self.priority else None
                )
                log.info("gj_directory_loaded", directory=self.key, count=value["total_count"])
                return value
            finally:
                if hub is not None:
                    hub.directory_tasks.discard(task)
