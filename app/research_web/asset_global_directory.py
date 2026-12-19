"""Shared ranking and account-owned stock/index directories for the Web and DataHub."""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path

from core.observability import get_logger

from .asset_directory import AssetDirectory, pinyin_abbr, ranked_hits
from .asset_gj_directory import SOURCE, SYMBOL, TABLES, GJDirectory, _revision
from .asset_hsi_regions import REGIONAL
from .asset_official_indices import KNOWN, OfficialIndices
from .datahub.overseas_index_identity import HSI_PRICE_CODES, REGIONAL_ASSETS, REGIONAL_PRICES
from .datahub.providers import Result
from .market_indices import public_catalog
from .tenant_policy import local_data_bridge_required

log = get_logger(__name__)
ALIASES = {
    "HSI": ["恒指", "hz", "hszs", "Hang Seng", "HSI.HI"],
    "HSTECH": ["恒科", "恒生科技指数", "hskj", "Hang Seng TECH", "HSTECH.HI"],
    "HSCEI": ["国企指数", "恒生中国企业指数", "gq", "hsgq", "HSCEI.HI"],
    "DJI": ["道指", "道琼斯工业平均指数", "dqs", "dz", "Dow Jones", "DJIA", "DJI.GI"],
    "NASDAQ": [
        "纳指",
        "纳斯达克综合指数",
        "nz",
        "nsdk",
        "IXIC",
        "COMP",
        "COMP.GI",
        "IXIC.GI",
        "NASDAQ.GI",
    ],
    "SP500": ["标普 500", "标准普尔500", "bp", "bp500", "SPX", "S&P 500", "SPX.GI", "SP500.GI"],
}
# The Nasdaq directory identifies these series. There is no implied quote entitlement.
ADDITIONAL = (
    ("HSCI.HI", "恒生综合指数", "Hang Seng Composite Index"),
    ("NDX.GI", "纳斯达克100指数", "Nasdaq-100 Index"),
    ("XCMP.GI", "纳斯达克综合全收益指数", "Nasdaq Composite Total Return"),
    ("XNDX.GI", "纳斯达克100全收益指数", "Nasdaq-100 Total Return"),
    ("NDXT.GI", "纳斯达克100科技指数", "Nasdaq-100 Technology Sector"),
)


def _public_indices():
    catalog = public_catalog()
    for row in catalog["items"]:
        yield dict(
            row,
            market="CN",
            currency="CNY",
            exchange=row["asset"].split(".")[-1],
            asset_type="index",
            provider="market_indices",
            pinyin_abbr=pinyin_abbr(row["name"]),
        )
    for row in catalog["global_catalog"]["items"]:
        if row["asset"] in ALIASES:
            yield dict(
                row,
                asset_type="index",
                exchange=row["market"],
                provider="global_indices",
                aliases=[row["source_symbol"], *ALIASES[row["asset"]]],
                pinyin_abbr=pinyin_abbr(row["name"]),
            )
    for asset, name, english in ADDITIONAL:
        market = "HK" if asset.endswith(".HI") else "US"
        yield {
            "asset": asset,
            "code": asset.split(".")[0],
            "name": name,
            "aliases": [english],
            "asset_type": "index",
            "market": market,
            "exchange": market,
            "pinyin_abbr": pinyin_abbr(name),
            "directory_only": market == "US",
            "provider": "nasdaq_directory" if market == "US" else "hang_seng_indexes",
        }


def _selected(query, market, asset_type):
    if market not in ("ALL", "CN", "HK", "US") or asset_type not in ("stock", "index", "all", None):
        raise ValueError("asset_search_parameters_invalid")
    suffix = query.strip().upper().rpartition(".")[2] if "." in query else ""
    forced = {
        "SH": "CN",
        "SZ": "CN",
        "BJ": "CN",
        "HK": "HK",
        "HI": "HK",
        "US": "US",
        "GI": "US",
    }.get(suffix)
    if query.strip().upper() in REGIONAL_ASSETS and market == "US":
        forced = "US"
    if forced and market not in ("ALL", forced):
        raise ValueError("asset_search_market_conflict")
    target = forced or market
    kind = {"HK": "stock", "US": "stock", "HI": "index", "GI": "index", "HSID": "index"}.get(suffix)
    if kind and asset_type not in (None, "all", kind):
        raise ValueError("asset_search_type_conflict")
    if suffix == "HSID":
        if target == "CN":
            raise ValueError("asset_search_market_conflict")
        return ["HS." + target]
    return [
        key
        for key in ("CN.stock", "CN.index", *TABLES, "US.index")
        if target in ("ALL", key[:2]) and (kind or asset_type) in (None, "all", key[3:])
    ]


def _official_keys(selected, query):
    for market in ("HK", "US"):
        if market + ".index" in selected:
            yield market + ".official"
    text = query.strip().upper()
    if (text in REGIONAL_ASSETS or not text.endswith((".HI", ".GI"))) and any(
        k in ("HK.index", "US.index") or k.startswith("HS.") for k in selected
    ):
        yield "HS.official"


def _regional_snapshot(snapshot, selected):
    # One partition even under ALL, so jointly listed series count once before ranking.
    markets = {m for m in ("HK", "US") if m + ".index" in selected or "HS." + m in selected}
    rows = [
        row
        for row in snapshot["items"]
        if "HS.ALL" in selected or markets.intersection(row["search_markets"])
    ]
    expected = sum(
        1
        for entry in REGIONAL.values()
        if "HS.ALL" in selected or markets.intersection(entry.markets)
    )
    part = {**snapshot, "items": rows, "total_count": len(rows)}
    if snapshot["status"] == "ready" and len(rows) != expected:
        part.update(status="partial", failure_code="hsi_regional_incomplete")
    return part


def _merge(query, limit, selected, snapshots):
    parts = {}
    candidates = []
    indices = {
        (row["market"], row["code"]): row
        for row in _public_indices()
        if row["market"] + ".index" in selected
    }
    # Seed from the exact native identity first, regardless of publisher refresh order.
    prices = {
        symbol: (code, native)
        for code, (symbol, native) in (HSI_PRICE_CODES | REGIONAL_PRICES).items()
    }
    for row in snapshots.get("HK.index", {}).get("items", []):
        symbol = row["code"]
        if symbol not in prices:
            continue
        code, native = prices[symbol]
        if (
            row.get("market") != "HK"
            or row.get("asset") != symbol + ".HI"
            or row.get("provider") != SOURCE
            or row.get("provider_code") != native
            or row.get("asset_type") != "index"
            or row.get("return_basis_code") != "651001001"
            or row.get("publisher") != "恒生指数有限公司"
            or row.get("expire_date")
        ):
            log.warning("gj_index_identity_mismatch", market="HK")
            continue
        if code in REGIONAL_PRICES:
            entry = REGIONAL[code]
            legacy = "HSI" + code.replace(".", "V") + ".HSID"
            indices["HK", symbol] = dict(
                row,
                official_code=code,
                index_type="PI",
                directory_only=False,
                region_id=entry.region,
                search_markets=list(entry.markets),
                aliases=[*row["aliases"], code, legacy, entry.name],
            )
            continue
        indices["HK", symbol] = dict(
            row,
            official_code=code,
            index_type="PI",
            aliases=[*row["aliases"], code, "HSI" + code.replace(".", "V") + ".HI"],
        )
    by_asset = {row["asset"]: row for row in indices.values()}
    for mapping in KNOWN.values():
        for code, asset in mapping.items():
            if asset in by_asset:
                by_asset[asset]["official_code"] = code
                by_asset[asset]["aliases"].append(code)
    for asset, _, _ in ADDITIONAL:
        if asset.endswith(".GI") and asset in by_asset:
            by_asset[asset]["official_code"] = by_asset[asset]["code"]
    for key, snapshot in snapshots.items():
        if key == "HS.official":
            snapshot = _regional_snapshot(snapshot, selected)
        parts[key] = {k: v for k, v in snapshot.items() if k != "items"}
        for row in snapshot["items"]:
            if key == "HK.index" and (("HK", row["code"]) in indices or row["code"] in prices):
                continue
            if key.endswith(".official") and row["asset"] in by_asset:
                known = by_asset[row["asset"]]
                market = known["market"]
                code = known.get("official_code")
                provider = "hang_seng_indexes" if market == "HK" else "nasdaq_directory"
                if key == "HS.official" and code in REGIONAL_PRICES:
                    if (
                        row.get("provider") == "hang_seng_indexes"
                        and row.get("official_code") == code
                        and row.get("index_type") == "PI"
                        and row.get("region_id") == REGIONAL[code].region
                    ):
                        known["aliases"] = list(
                            dict.fromkeys([*known["aliases"], *row["aliases"], row["name"]])
                        )
                    continue
                if (
                    not code
                    or key != f"{market}.official"
                    or row.get("market") != market
                    or row.get("provider") != provider
                    or row.get("official_code") != code
                    or row.get("code") != code
                ):
                    log.warning("official_index_identity_mismatch", market=market)
                    continue
                # Entitlement is the publisher's directory group, never an access grant.
                fields = ("index_type",) if market == "HK" else ("currency", "entitlement")
                for field in fields:
                    value = row.get(field)
                    if known.get(field) in (None, "") and isinstance(value, str) and value.strip():
                        known[field] = value
                known["aliases"] = list(
                    dict.fromkeys([*known["aliases"], row["code"], row["name"], *row["aliases"]])
                )
                continue
            candidates.append(row)
    candidates.extend(indices.values())
    hits = ranked_hits(candidates, query)
    rows = []
    for _, row in hits[:limit]:
        item = copy.deepcopy(row)
        if "market" not in item:
            item.update(market="CN", currency="CNY", provider="tinysoft")
        rows.append(item)
    states = {part["status"] for part in parts.values()}
    unavailable = [
        key
        for key, part in parts.items()
        if part["status"] in ("unavailable", "error", "stale", "partial")
    ]
    loading = {k for k, v in parts.items() if v["status"] == "loading"}
    if loading == {"US.stock"} and rows and "US.priority" in snapshots:
        # The UI may stop polling usable hits. The full partition is still loading.
        status = "ready"
    elif "loading" in states:
        status = "loading"
    elif "stale" in states:
        status = "stale"
    elif candidates:
        status = "ready"
    else:
        status = "error" if "error" in states else "unavailable"
    if "US.priority" in snapshots and "US.priority" not in unavailable:
        unavailable.append("US.priority")
    single = next(iter(parts.values())) if len(parts) == 1 else {}
    return {
        "items": rows,
        "status": status,
        "complete": not unavailable and not loading,
        "matched_count": len(hits),
        "total_count": len(candidates),
        "provider": single.get("provider", "multiple") if not indices else "multiple",
        "as_of": single.get("as_of"),
        "retrieved_at": single.get("retrieved_at"),
        "failure_code": single.get("failure_code")
        or ("asset_directory_partial" if unavailable else None),
        "limitations": [
            "US.stock:partial" if key == "US.priority" else f'{key}:{parts[key]["status"]}'
            for key in unavailable
        ],
        "directories": parts,
    }


class MarketDirectory(AssetDirectory):
    """Keep offline_snapshot strictly Tinysoft-only, including the original file format."""

    def __init__(self, root, service):
        self.service = service
        super().__init__(
            root, loader=lambda: service.datahub.asset_directory(), fingerprint=self._cn_revision
        )
        self.partitions: dict[str, AssetDirectory] = {}

    def _cn_revision(self):
        if local_data_bridge_required():
            raise PermissionError("directory_unauthorized")
        return self.service.datahub.directory_fingerprint()

    def _partition(self, key):
        if key not in self.partitions and key.endswith(".official"):
            self.partitions[key] = OfficialIndices(
                self.root.parent,
                key[:2],
                shared=self._partition("HK.official") if key == "HS.official" else None,
            )
        if key not in self.partitions:
            hub = self.service.datahub
            priority = key == "US.priority"
            self.partitions[key] = GJDirectory(
                self.root.parent,
                "US.stock" if priority else key,
                hub.connections,
                hub=hub,
                transport=hub.transport,
                priority=priority,
            )
        return self.partitions[key]

    def search(self, query, limit=20, *, market="ALL", asset_type=None):
        if (
            not isinstance(query, str)
            or len(query) > 120
            or type(limit) is not int
            or not 1 <= limit <= 50
        ):
            raise ValueError("asset_search_parameters_invalid")
        selected = _selected(query, market, asset_type)
        snapshots = {}
        for key in selected:
            if key == "CN.stock":
                snapshots[key] = self.snapshot()
            elif key in TABLES:
                snapshots[key] = self._partition(key).snapshot()
        for official in _official_keys(selected, query):
            snapshots[official] = self._partition(official).snapshot()
        if snapshots.get("US.stock", {}).get("status") == "loading":
            snapshots["US.priority"] = self._partition("US.priority").snapshot()
        return _merge(query, limit, selected, snapshots)

    @property
    def active(self):
        return super().active or any(part.active for part in self.partitions.values())

    async def wait(self):
        await asyncio.gather(super().wait(), *(part.wait() for part in self.partitions.values()))

    async def close(self):
        self.closed = True
        await asyncio.gather(super().close(), *(part.close() for part in self.partitions.values()))


async def _search_snapshots(partitions, text, connections, transport):
    ticker, _, suffix = text.strip().upper().rpartition(".")
    us = partitions.get("US.stock")
    if (
        us
        and text.strip().isascii()
        and suffix == "US"
        and len(ticker) <= 29
        and SYMBOL.fullmatch(ticker)
    ):
        return {"US.stock": await us.exact_us_snapshot(ticker)}
    if us and text and not us.snapshot(refresh=False)["items"]:
        partitions["US.priority"] = GJDirectory(
            Path(connections.root), "US.stock", connections, transport=transport, priority=True
        )
    for key, part in partitions.items():
        if key != "US.stock" or "US.priority" not in partitions:
            part.snapshot()
    await asyncio.gather(*(part.wait() for part in partitions.values()))
    if us and "US.priority" in partitions:
        first = partitions["US.priority"].snapshot(refresh=False)
        other_hits = any(
            ranked_hits(part.snapshot(refresh=False)["items"], text)
            for k, part in partitions.items()
            if k.startswith("HK.")
        )
        if not other_hits and not ranked_hits(first["items"], text):
            us.snapshot()
            await us.wait()
            await partitions.pop("US.priority").close()
    return {
        k: part.snapshot(refresh=False)
        for k, part in partitions.items()
        if k != "US.stock" or "US.priority" not in partitions
    }


async def search_gj_assets(query, *, connections, transport=None):
    """DataHub provider entry. CN stays with the caller's existing CN broker route."""
    result = Result(provider_id=SOURCE)
    params = query.parameters
    text = "" if params.get("query") is None else params["query"]
    limit = 20 if params.get("limit") is None else params["limit"]
    market = params.get("market", "ALL")
    if (
        query.source != SOURCE
        or query.capability != "search_assets"
        or query.as_of is not None
        or query.purpose == "backtest"
        or query.required_semantics
        or market not in ("HK", "US", "ALL")
        or not isinstance(text, str)
        or len(text) > 128
        or type(limit) is not int
        or not 1 <= limit <= 500
        or params.get("board") not in (None, "all")
        or params.get("exchange") not in (None, "ALL", "HK", "US")
    ):
        result.limitations = ["gjresearch_directory_parameters_invalid"]
        return result
    if local_data_bridge_required() or connections is None:
        result.limitations = ["asset_directory_unauthorized"]
        return result
    exchange = params.get("exchange")
    if exchange in ("HK", "US"):
        if market not in (exchange, "ALL"):
            result.limitations = ["asset_search_market_conflict"]
            return result
        market = exchange
    try:
        keys = [
            k
            for k in _selected(text, market, params.get("asset_type", "stock"))
            if not k.startswith("CN.")
        ]
    except ValueError as exc:
        result.limitations = [str(exc)]
        return result
    if not keys:
        result.limitations = ["asset_search_market_conflict"]
        return result
    try:
        revision = _revision(connections, "search")
    except Exception as exc:  # noqa: BLE001 - authorization must fail closed
        log.warning("gj_search_unauthorized", error_type=type(exc).__name__)
        result.limitations = ["asset_directory_unauthorized"]
        return result
    partitions: dict[str, AssetDirectory] = {
        k: GJDirectory(Path(connections.root), k, connections, transport=transport)
        for k in keys
        if k in TABLES
    }
    try:
        for key in _official_keys(keys, text):
            partitions[key] = OfficialIndices(
                Path(connections.root),
                key[:2],
                shared=partitions.get("HK.official") if key == "HS.official" else None,
            )
        snapshots = await _search_snapshots(partitions, text, connections, transport)
        if revision != _revision(connections, "search"):
            raise PermissionError("directory_authorization_changed")
        merged = _merge(text, limit, keys, snapshots)
        result.rows = merged["items"]
        result.limitations = merged["limitations"]
        result.provider_total = merged["matched_count"]
        result.metadata = {"directories": merged["directories"], "historical_point_in_time": False}
        result.pages_fetched = sum(
            part.pages_fetched for part in partitions.values() if isinstance(part, GJDirectory)
        )
        result.pagination_complete = (
            not result.limitations and len(result.rows) == result.provider_total
        )
        if not result.limitations:
            result.status = "snapshot" if result.rows else "empty"
        elif result.rows:
            result.status = "partial"
        log.info("gj_directory_search", status=result.status, items=len(result.rows))
        return result
    except Exception as exc:  # noqa: BLE001 - never leak connection errors
        log.warning("gj_search_failed", error_type=type(exc).__name__)
        code = (
            "asset_directory_unauthorized"
            if isinstance(exc, PermissionError)
            else "asset_directory_load_failed"
        )
        return Result(provider_id=SOURCE, limitations=[code])
    finally:
        await asyncio.gather(*(part.close() for part in partitions.values()))
