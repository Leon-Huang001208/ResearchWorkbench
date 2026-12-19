"""Account-scoped GJ security master pages. No session, token or raw response persistence."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import stat
from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import admission as resident_admission

from .asset_directory import AssetDirectory, pinyin_abbr
from .datahub import gjresearch_equities, providers, providers_gjresearch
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


class _DirectoryDenied(PermissionError):
    """Explicit provider rejection, distinct from local authorization checks."""


@contextmanager
def _epoch_directory(root, scope, *, create=False):
    path = root / f".gj-directory-{scope}"
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    parent = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield parent
    finally:
        os.close(parent)


@contextmanager
def _epoch_file(parent, name, *, create=False):
    flags = os.O_NOFOLLOW | os.O_NONBLOCK
    flags |= (os.O_RDWR | os.O_CREAT | os.O_EXCL) if create else os.O_RDONLY
    fd = os.open(name, flags, 0o600, dir_fd=parent)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise PermissionError("directory_epoch_invalid")
        yield fd
    finally:
        os.close(fd)


def _check_pending(parent, name, fd):
    opened = os.fstat(fd)
    named = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if not os.path.samestat(opened, named) or opened.st_nlink != 1:
        raise PermissionError("directory_pending_identity_changed")


@contextmanager
def _new_epoch(parent, *, initial=False):
    import fcntl

    token = os.urandom(16).hex()
    staging = "staging-" + token
    name = "epoch" if initial else "pending-" + token
    with _epoch_file(parent, staging, create=True) as fd:
        published = False
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if os.write(fd, token.encode()) != len(token):
                raise OSError("directory_epoch_write_failed")
            os.fsync(fd)
            _check_pending(parent, staging, fd)
            if initial:
                # Never replace a generation another process initialized or revoked.
                os.link(staging, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                os.unlink(staging, dir_fd=parent)
            else:
                os.replace(staging, name, src_dir_fd=parent, dst_dir_fd=parent)
            published = True
            os.fsync(parent)
            _check_pending(parent, name, fd)
            yield fd, name, token.encode()
        finally:
            if not published:
                _check_pending(parent, staging, fd)
                os.unlink(staging, dir_fd=parent)


def _epoch(parent, *, create):
    import fcntl

    # A live refresh holds its own exclusive lock. An abandoned or denied refresh
    # fences old readers even if the rename failed or the process exited.
    for name in os.listdir(parent):
        if not re.fullmatch(r"pending-[0-9a-f]{32}", name):
            continue
        try:
            with _epoch_file(parent, name) as pending:
                try:
                    fcntl.flock(pending, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                if not create:
                    raise PermissionError("directory_epoch_pending")
                _check_pending(parent, name, pending)
                if os.read(pending, 33) != name[8:].encode():
                    raise PermissionError("directory_pending_invalid")
                os.replace(name, "epoch", src_dir_fd=parent, dst_dir_fd=parent)
                os.fsync(parent)
        except FileNotFoundError:
            continue
    try:
        with _epoch_file(parent, "epoch") as fd:
            epoch = os.read(fd, 33)
    except FileNotFoundError:
        if not create:
            raise
        with _new_epoch(parent, initial=True) as (_, _, epoch):
            return epoch
    if not re.fullmatch(rb"[0-9a-f]{32}", epoch):
        raise PermissionError("directory_epoch_invalid")
    return epoch


@contextmanager
def _refresh_epoch(root, scope):
    with _epoch_directory(root, scope) as parent, _new_epoch(parent) as (fd, name, _):
        denied = False
        try:
            yield
        except _DirectoryDenied:
            denied = True
            _check_pending(parent, name, fd)
            os.replace(name, "epoch", src_dir_fd=parent, dst_dir_fd=parent)
            os.fsync(parent)
            raise
        finally:
            if not denied:
                _check_pending(parent, name, fd)
                os.unlink(name, dir_fd=parent)


def _text(value):
    return str(value or "").strip()


def _normalize(key, row, excluded, *, today=None):
    market, kind = key.split(".")
    if key == "HK.stock":
        vendor = _text(row.get("STOCK_CODE"))
        if str(row.get("STATUS")) != "101001000" or row.get("SECURITYTYPE") != "ORD":
            excluded["inactive_or_other_type"] += 1
            return None
        if str(row.get("ISTEMPORARYSYMBOL")) == "1":
            excluded["temporary_symbol"] += 1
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
    if kind == "stock":
        try:
            end = gjresearch_equities.delisting_date(row, market == "HK")
        except providers.ProviderError:
            excluded["invalid_delist_date"] += 1
            return None
        if end:
            if end <= (today or gjresearch_equities.exchange_day(market == "HK")):
                excluded["delist_date"] += 1
                return None
            extra["delisting_date"] = end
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
    exact = key == "US.stock" and tickers is not None and len(tickers) == 1
    seen = set()
    exact_rows: list[dict] = []
    today = None
    if not exact and key.endswith(".stock"):
        today = gjresearch_equities.exchange_day(key == "HK.stock")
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
            raise _DirectoryDenied("directory_unauthorized")
        empty = exact and not offset and result.status == "empty" and not result.rows
        if (result.status != "snapshot" and not empty) or len(result.raw) != 1:
            raise ValueError("directory_page_failed")
        payload = providers_gjresearch.extract_mcp_payload(json.loads(result.raw[0]))["result"]
        meta = payload["meta"]
        rows = result.rows
        count = meta.get("total_rows")
        if (
            payload.get("table") != TABLES[key][0]
            or type(count) is not int
            or not (0 if empty else 1) <= count <= (BATCH if exact else 150000)
            or (empty and (count != 0 or payload.get("data") != []))
            or (total is not None and total != count)
            or not (0 if empty else 1) <= len(rows) <= BATCH
            or (exact and type(meta.get("row_count")) is not int)
            or meta.get("row_count") != len(rows)
            or offset + len(rows) > count
        ):
            raise ValueError("directory_page_incomplete")
        total = count
        pages += 1
        for row in rows:
            if exact and (
                not isinstance(row.get("SecuCode"), str)
                or not row["SecuCode"].isascii()
                or row["SecuCode"].strip().upper() != tickers[0]
            ):
                raise ValueError("directory_filter_mismatch")
            uid = _text(row.get("ID" if key == "US.stock" else "UID"))
            if not uid or uid in seen:
                raise ValueError("directory_page_duplicate")
            seen.add(uid)
        more = len(seen) < total
        if exact:
            # Resolve reused tickers on one New York day after the last page arrives.
            exact_rows.extend(rows)
            rows = [] if more else exact_rows
            if not more:
                today = gjresearch_equities.exchange_day(False)
        for row in rows:
            item = _normalize(key, row, excluded, today=today)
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
        if exact and more and type(meta.get("next_offset")) is not int:
            raise ValueError("directory_page_gap")
        if meta.get("has_more") is not more or meta.get("next_offset") != (
            len(seen) if more else None
        ):
            raise ValueError("directory_page_gap")
        if not more:
            break
        # A single ticker should fit in one batch. Bound short server-side pages too.
        if pages >= (4 if exact else 320):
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
        super().__init__(root, loader=self._load, fingerprint=self._fingerprint)
        self.root = root / ("asset-directory-" + identity.lower().replace(".", "-"))

    def _snapshot_revision(self, refresh):
        return self._fingerprint(create=refresh)

    def _fingerprint(self, *, create=False, expected_scope=None):
        scope = _revision(self.connections, self.key, self.hub)
        if expected_scope is not None and expected_scope != scope:
            raise PermissionError("directory_authorization_changed")
        with _epoch_directory(self.root.parent, scope, create=create) as parent:
            epoch = _epoch(parent, create=create)
        partition = b"priority" if self.priority else b"full"
        # Retire legacy stock snapshots, keeping the shared denial epoch intact.
        if self.key in ("HK.stock", "US.stock"):
            partition += b":delisting-v3"
        return hashlib.sha256(scope.encode() + partition + epoch).hexdigest()

    def snapshot(self, *, refresh=True):
        view = super().snapshot(refresh=refresh)
        if not view["items"] or not self.key.endswith(".stock"):
            return view
        today = gjresearch_equities.exchange_day(self.key == "HK.stock")
        # A warm or stale snapshot may span the exchange-local effective date.
        items = [
            r for r in view["items"] if not r.get("delisting_date") or today < r["delisting_date"]
        ]
        expired = len(view["items"]) - len(items)
        if expired:
            coverage = view["coverage"]
            excluded = Counter(coverage.get("excluded", {}))
            excluded["delist_date"] += expired
            view.update(
                items=items,
                total_count=len(items),
                coverage={**coverage, "included": len(items), "excluded": dict(excluded)},
            )
        return view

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
        excluded = coverage.get("excluded", {})
        if not isinstance(excluded, dict) or any(
            type(count) is not int or count < 0 for count in excluded.values()
        ):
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
            if kind == "stock" and "delisting_date" in row:
                end = row["delisting_date"]
                if (
                    not isinstance(end, str)
                    or datetime.fromisoformat(end).date().isoformat() != end
                ):
                    raise ValueError("directory_item_invalid")
            if self.key == "US.stock":
                row["currency"] = None  # Older cache entries inferred USD from the listing.
            row["pinyin_abbr"] = pinyin_abbr(row["name"])
            seen.add(code)
        return rows

    async def exact_us_snapshot(self, ticker):
        """Read a single ticker without publishing it as a directory cache."""
        if self.key != "US.stock" or self.priority or not SYMBOL.fullmatch(ticker):
            raise ValueError("directory_ticker_invalid")
        scope = _revision(self.connections, self.key, self.hub)
        revision = self._fingerprint(create=True, expected_scope=scope)
        view = self.snapshot(refresh=False)
        if self.revision != revision:
            raise PermissionError("directory_authorization_changed")
        if view["status"] == "ready":
            view["items"] = [row for row in view["items"] if row["code"] == ticker]
            return view
        value = await self._load(ticker=ticker)
        if self.closed or self._fingerprint(expected_scope=scope) != revision:
            raise PermissionError("directory_authorization_changed")
        if value["items"]:
            self.validate_items(value)
        value["coverage"]["scope"] = "exact"
        return dict(value, status="ready", provider=SOURCE)

    async def _load(self, *, ticker=None):
        revision = self.revision
        hub = self.hub

        async def page(query):
            if self.closed or revision != self._fingerprint(expected_scope=scope):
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
                scope = _revision(self.connections, self.key, hub)
                try:
                    with _refresh_epoch(self.root.parent, scope):
                        tickers = [ticker] if ticker else US_PRIORITY if self.priority else None
                        value = await load_pages(self.key, page, tickers=tickers)
                except _DirectoryDenied:
                    if self.revision == revision and scope == _revision(
                        self.connections, self.key, hub
                    ):
                        self.record = None
                        self.revision = self.fingerprint()
                        self.failure = "asset_directory_unauthorized"
                        self.retry_at = self.clock() + 30
                    log.warning("gj_directory_denied", directory=self.key)
                    raise
                log.info("gj_directory_loaded", directory=self.key, count=value["total_count"])
                return value
            finally:
                if hub is not None:
                    hub.directory_tasks.discard(task)
