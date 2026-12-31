"""Categories 2-4 adapters: financials, fund NAV, CN/global macro EDB, BEA archive, news telegraph."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from typing import Any

import httpx

from ...aihot_content import reading_tree
from ...datahub.connections import CredentialStoreError
from ...datahub.contracts import BusinessQuery
from ...datahub.providers import ProviderError
from ...datahub.providers import fetch as _default_datahub_fetch
from ...datahub.providers_bea_archive import CATALOG as BEA_CATALOG
from ...datahub.providers_bea_archive import parse_release as parse_bea_release
from ..models import (
    BEA_ARCHIVE_SERIES,
    DatasetSyncSpec,
    LocalRecord,
    normalize_utc_iso,
    sha256_hex,
)
from .common import _check_source_readiness as _default_check_source_readiness
from .common import (
    _facade_attr,
    _result_raw_bytes,
    _safe_date_str,
    _safe_float,
    _safe_utc_iso,
    _strip_exchange_code,
    _utc_now,
    classify_failure,
)
from .registry import _SHANGHAI_TZ, IngestOutcome


def _latest_quarter_periods(ref_date: date, count: int = 2) -> list[str]:
    quarters: list[date] = []
    year = ref_date.year
    for _ in range(8):
        for month, day in ((12, 31), (9, 30), (6, 30), (3, 31)):
            q_end = date(year, month, day)
            if q_end <= ref_date:
                quarters.append(q_end)
        year -= 1
    return [q.isoformat() for q in quarters[:count]]


async def _ingest_financials(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    end_date: str,
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    check_readiness = _facade_attr("_check_source_readiness", _default_check_source_readiness)
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    blocked = check_readiness(source, connections)
    if blocked is not None:
        return IngestOutcome(
            status=blocked[0],
            scope_key=items[0] if len(items) == 1 else "*",
            error_code=blocked[1],
            error_message=blocked[2],
        )

    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None
    periods = _latest_quarter_periods(date.fromisoformat(end_date), count=2)

    for symbol in items:
        try:
            if source == "baostock":
                queries = [
                    BusinessQuery(
                        capability="financials",
                        source="baostock",
                        parameters={
                            "asset": symbol,
                            "statements": ["profitability"],
                            "periods": [periods[0]],
                        },
                    ),
                    BusinessQuery(
                        capability="financials",
                        source="baostock",
                        parameters={
                            "asset": symbol,
                            "statements": ["cash_flow"],
                            "periods": [periods[0]],
                        },
                    ),
                ]
            elif source == "akshare":
                queries = [
                    BusinessQuery(
                        capability="financials",
                        source="akshare",
                        parameters={
                            "asset": symbol,
                            "statements": ["metrics"],
                            "periods": 4,
                        },
                    )
                ]
            else:
                queries = [
                    BusinessQuery(
                        capability="financials",
                        source=source,
                        parameters={
                            "asset": symbol,
                            "statements": ["metrics"],
                            "periods": [periods[0]],
                        },
                    )
                ]
        except (ProviderError, ValueError, TypeError) as exc:
            last_err = classify_failure(source, exc)
            partial = True
            continue

        symbol_had_success = False
        for q in queries:
            try:
                res = await datahub_fetch(q, transport=transport, connections=connections)
            except (
                ProviderError,
                CredentialStoreError,
                httpx.HTTPError,
                TimeoutError,
                ValueError,
            ) as exc:
                last_err = classify_failure(source, exc)
                partial = True
                continue
            if res.status == "failed":
                last_err = classify_failure(source, None, limitations=res.limitations)
                partial = True
                continue
            symbol_had_success = True
            raw_bytes = _result_raw_bytes(res, res.rows)
            raw_hash = sha256_hex(raw_bytes)
            all_payloads[raw_hash] = raw_bytes
            stmt = str(q.parameters.get("statements", ["metrics"])[0])
            upstream = str((res.metadata or {}).get("upstream_id") or f"{source}:{stmt}")

            for row in res.rows:
                r_period = _safe_date_str(
                    row.get("report_period") or row.get("statDate") or row.get("报告期"),
                    fallback=periods[0],
                )
                pub_raw = row.get("pubDate") or row.get("publication_date") or row.get("pub_date")
                pub_date = _safe_date_str(pub_raw) if pub_raw else None
                for key, val in row.items():
                    if key in {
                        "asset",
                        "symbol",
                        "code",
                        "report_period",
                        "statDate",
                        "pubDate",
                        "publication_date",
                        "pub_date",
                        "报告期",
                    }:
                        continue
                    num_val = _safe_float(val)
                    txt_val = (
                        None if num_val is not None else (str(val) if val is not None else None)
                    )
                    if num_val is None and txt_val is None:
                        continue
                    all_records.append(
                        LocalRecord(
                            dataset_id=spec.dataset_id,
                            table_name="financial_records",
                            source=source,
                            upstream_id=upstream,
                            raw_hash=raw_hash,
                            ingested_at=ingested_iso,
                            units_json=spec.units_json,
                            basis="first_observed",
                            available_at=None,
                            historical_pit_verified=0,
                            fields={
                                "symbol": symbol,
                                "report_period": r_period,
                                "statement": stmt,
                                "metric": str(key),
                                "business_date": r_period,
                                "value_num": num_val,
                                "value_text": txt_val,
                                "currency": "CNY",
                                "scale": None,
                                "accounting_standard": None,
                                "consolidation": None,
                                "pub_date": pub_date,
                                "payload_json": {"raw_value": val},
                            },
                        )
                    )
        if not symbol_had_success and len(items) == 1 and last_err is not None:
            return IngestOutcome(
                status=last_err[0],
                scope_key=symbol,
                error_code=last_err[1],
                error_message=last_err[2],
            )

    scope_key = items[0] if len(items) == 1 else "*"
    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key=scope_key,
            error_code=last_err[1],
            error_message=last_err[2],
        )
    return IngestOutcome(
        status="partial" if partial else ("succeeded" if all_records else "unchanged"),
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=scope_key,
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )


async def _ingest_fund_nav(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    start_date: str | None,
    end_date: str | None,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None

    for raw_code in items:
        code = _strip_exchange_code(raw_code)
        try:
            if start_date and end_date:
                q_nav = BusinessQuery(
                    capability="fund_data",
                    source="eastmoney_fund",
                    parameters={
                        "dataset": "fund_nav",
                        "code": code,
                        "start_date": start_date,
                        "end_date": end_date,
                        "limit": 100,
                    },
                )
            else:
                q_nav = BusinessQuery(
                    capability="fund_data",
                    source="eastmoney_fund",
                    parameters={"dataset": "fund_nav", "code": code, "limit": 30},
                )
            res = await datahub_fetch(q_nav, transport=transport)
        except (ProviderError, httpx.HTTPError, TimeoutError, ValueError) as exc:
            last_err = classify_failure(source, exc)
            if len(items) == 1:
                return IngestOutcome(
                    status=last_err[0],
                    scope_key=code,
                    error_code=last_err[1],
                    error_message=last_err[2],
                )
            partial = True
            continue

        if res.status == "failed":
            last_err = classify_failure(source, None, limitations=res.limitations)
            if len(items) == 1:
                return IngestOutcome(
                    status=last_err[0],
                    scope_key=code,
                    error_code=last_err[1],
                    error_message=last_err[2],
                )
            partial = True
            continue

        raw_bytes = _result_raw_bytes(res, res.rows)
        raw_hash = sha256_hex(raw_bytes)
        all_payloads[raw_hash] = raw_bytes
        for row in res.rows:
            day = _safe_date_str(row.get("date"))
            all_records.append(
                LocalRecord(
                    dataset_id=spec.dataset_id,
                    table_name="fund_records",
                    source=source,
                    upstream_id=res.source_url or "eastmoney_fund:fund_nav",
                    raw_hash=raw_hash,
                    ingested_at=ingested_iso,
                    units_json=spec.units_json,
                    basis="vendor_native",
                    available_at=None,
                    historical_pit_verified=0,
                    fields={
                        "fund_code": code,
                        "record_type": "nav",
                        "business_date": day,
                        "item_key": f"{code}:{day}",
                        "payload_json": row,
                    },
                )
            )

    scope_key = _strip_exchange_code(items[0]) if len(items) == 1 else "*"
    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key=scope_key,
            error_code=last_err[1],
            error_message=last_err[2],
        )
    return IngestOutcome(
        status="partial" if partial else ("succeeded" if all_records else "unchanged"),
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=scope_key,
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )


async def _ingest_cn_macro(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    start_date: str,
    end_date: str,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None

    for series in items:
        try:
            q = BusinessQuery(
                capability="factor_macro",
                source=source,
                parameters={"series": series, "start_date": start_date, "end_date": end_date},
            )
            res = await datahub_fetch(q, transport=transport)
        except (ProviderError, httpx.HTTPError, TimeoutError, ValueError) as exc:
            last_err = classify_failure(source, exc)
            partial = True
            continue
        if res.status == "failed":
            last_err = classify_failure(source, None, limitations=res.limitations)
            partial = True
            continue

        raw_bytes = _result_raw_bytes(res, res.rows)
        raw_hash = sha256_hex(raw_bytes)
        all_payloads[raw_hash] = raw_bytes
        for row in res.rows:
            day = _safe_date_str(row.get("date"))
            ref_period = str(row.get("reference_period") or day)
            # Pick representative primary numeric value
            primary_val: float | None = None
            for candidate in (
                "NATIONAL_SAME",
                "DOMESTICL_PRODUCT_BASE",
                "SUM_SAME",
                "MAKE_INDEX",
                "CURRENCY",
                "CURRENCY_SAME",
            ):
                if candidate in row:
                    primary_val = _safe_float(row.get(candidate))
                    if primary_val is not None:
                        break
            all_records.append(
                LocalRecord(
                    dataset_id=spec.dataset_id,
                    table_name="macro_series",
                    source=source,
                    upstream_id=f"{source}:{series}",
                    raw_hash=raw_hash,
                    ingested_at=ingested_iso,
                    units_json=spec.units_json,
                    basis="first_observed",
                    available_at=None,
                    historical_pit_verified=0,
                    fields={
                        "series_key": series,
                        "reference_period": ref_period,
                        "release_version": "v1",
                        "business_date": day,
                        "value_num": primary_val,
                        "frequency": "quarterly" if series == "gdp" else "monthly",
                        "aggregation": str(row.get("aggregation") or "period"),
                        "payload_json": row,
                    },
                )
            )

    scope_key = items[0] if len(items) == 1 else "*"
    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key=scope_key,
            error_code=last_err[1],
            error_message=last_err[2],
        )
    return IngestOutcome(
        status="partial" if partial else ("succeeded" if all_records else "unchanged"),
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=scope_key,
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )


async def _ingest_bea_archive(
    spec: DatasetSyncSpec,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    q = BusinessQuery(
        capability="factor_macro",
        source="bea_archive",
        parameters={
            "series": BEA_ARCHIVE_SERIES,
            "start_date": "2024-06-30",
            "end_date": "2024-06-30",
        },
    )
    try:
        res = await datahub_fetch(q, transport=transport)
    except (ProviderError, httpx.HTTPError, TimeoutError, ValueError) as exc:
        err = classify_failure("bea_archive", exc)
        return IngestOutcome(
            status=err[0],
            scope_key=BEA_ARCHIVE_SERIES,
            error_code=err[1],
            error_message=err[2],
        )

    if res.status == "failed":
        err = classify_failure("bea_archive", None, limitations=res.limitations)
        return IngestOutcome(
            status=err[0],
            scope_key=BEA_ARCHIVE_SERIES,
            error_code=err[1],
            error_message=err[2],
        )

    ingested_iso = _utc_now(clock).isoformat()
    records: list[LocalRecord] = []
    raw_payloads: dict[str, bytes] = {}

    if len(res.raw) == len(BEA_CATALOG):
        pairs = [
            (bytes(raw_bytes), parse_bea_release(bytes(raw_bytes), release))
            for raw_bytes, release in zip(res.raw, BEA_CATALOG, strict=True)
        ]
    else:
        raw_bytes = _result_raw_bytes(res, res.rows)
        pairs = [(raw_bytes, row) for row in res.rows]

    for raw_bytes, row in pairs:
        raw_hash = sha256_hex(raw_bytes)
        raw_payloads[raw_hash] = raw_bytes
        pub_at = normalize_utc_iso(row.get("published_at"))
        records.append(
            LocalRecord(
                dataset_id=spec.dataset_id,
                table_name="macro_series",
                source="bea_archive",
                upstream_id="bea_official_release_archive",
                raw_hash=raw_hash,
                ingested_at=ingested_iso,
                units_json='{"value":"percent_qoq_saar"}',
                basis="official_archived_release",
                available_at=pub_at,
                historical_pit_verified=1 if pub_at is not None else 0,
                fields={
                    "series_key": str(row.get("series") or BEA_ARCHIVE_SERIES),
                    "reference_period": str(row.get("report_period") or "2024-06-30"),
                    "release_version": str(row.get("release_id") or "v1"),
                    "business_date": _safe_date_str(
                        row.get("report_period"), fallback="2024-06-30"
                    ),
                    "value_num": _safe_float(row.get("value")),
                    "frequency": "quarterly",
                    "aggregation": "saar",
                    "payload_json": row,
                },
            )
        )

    return IngestOutcome(
        status="succeeded" if records else "unchanged",
        records=records,
        raw_payloads=raw_payloads,
        scope_key=BEA_ARCHIVE_SERIES,
    )


def _parse_global_edb_target(item: str, default_source: str) -> tuple[str, str, str]:
    """Parse item specs like 'ext_fred:DFF' or 'DFF' or 'ext_nyfed:rates'."""
    if ":" in item:
        left, right = item.split(":", 1)
        if left.startswith("ext_"):
            if left == "ext_fred":
                return ("ext_fred", "series", right)
            return (left, right, right)
    if default_source == "ext_fred":
        return ("ext_fred", "series", item)
    return (default_source, item, item)


async def _ingest_global_edb(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    start_date: str,
    end_date: str,
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
    clock: Callable[[], datetime] | None = None,
    explicit_source: bool = False,
) -> IngestOutcome:
    check_readiness = _facade_attr("_check_source_readiness", _default_check_source_readiness)
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None

    effective_items = list(items)
    if explicit_source:
        filtered = [
            item for item in effective_items if _parse_global_edb_target(item, source)[0] == source
        ]
        if filtered:
            effective_items = filtered
        else:
            effective_items = [source]

    for item in effective_items:
        ext_source, dataset, series_label = _parse_global_edb_target(item, source)
        blocked = check_readiness(ext_source, connections)
        if blocked is not None:
            last_err = blocked
            partial = True
            continue

        args: dict[str, Any] = {}
        if ext_source == "ext_fred":
            args = {"params": {"series": series_label}}
        elif ext_source == "ext_nyfed":
            args = {"params": {"start": start_date, "end": end_date}}
        elif ext_source == "ext_bls":
            args = {
                "body": {
                    "seriesid": [series_label if series_label != "series" else "CUSR0000SA0"],
                    "startyear": start_date[:4],
                    "endyear": end_date[:4],
                }
            }

        q = BusinessQuery(
            capability="external_data",
            source=ext_source,
            parameters={"dataset": dataset, "arguments_json": json.dumps(args), "limit": 500},
        )
        try:
            res = await datahub_fetch(q, transport=transport, connections=connections)
        except (
            ProviderError,
            CredentialStoreError,
            httpx.HTTPError,
            TimeoutError,
            ValueError,
        ) as exc:
            last_err = classify_failure(ext_source, exc)
            partial = True
            continue
        if res.status == "failed":
            last_err = classify_failure(ext_source, None, limitations=res.limitations)
            if len(effective_items) == 1:
                return IngestOutcome(
                    status=last_err[0],
                    scope_key=item,
                    error_code=last_err[1],
                    error_message=last_err[2],
                )
            partial = True
            continue

        raw_bytes = _result_raw_bytes(res, res.rows)
        raw_hash = sha256_hex(raw_bytes)
        all_payloads[raw_hash] = raw_bytes
        upstream_id = str((res.metadata or {}).get("upstream_id") or f"{ext_source}:{dataset}")
        units_val = (res.metadata or {}).get("units") or spec.units_json

        for idx, row in enumerate(res.rows):
            day_raw = (
                row.get("DATE")
                or row.get("observation_date")
                or row.get("effectiveDate")
                or row.get("record_date")
                or row.get("reference_date")
                or row.get("date")
                or row.get("year")
            )
            if isinstance(day_raw, str) and re.fullmatch(r"\d{4}", day_raw.strip()):
                day = f"{day_raw.strip()}-12-31"
            else:
                day = _safe_date_str(day_raw, fallback=end_date)

            s_key = str(
                row.get("series_id")
                or row.get("metric")
                or row.get("type")
                or row.get("account_type")
                or row.get("country")
                or (series_label if ext_source == "ext_fred" else f"{ext_source}:{dataset}")
            )
            ref_period = str(row.get("period") or row.get("year") or day)
            if ext_source == "ext_bls" and row.get("year") and row.get("period"):
                ref_period = f"{row['year']}-{row['period']}"
            elif ext_source == "ext_treasury" and row.get("src_line_nbr") is not None:
                ref_period = f"{day}:{row['src_line_nbr']}"

            val_num: float | None = None
            val_txt: str | None = None
            for key in (
                series_label,
                "value",
                "percentRate",
                "close_today_bal",
                "production",
                "tonnes",
                "flows",
                "holdings",
            ):
                if key in row:
                    val_num = _safe_float(row.get(key))
                    if val_num is not None:
                        break
            if val_num is None:
                # Fallback: pick first finite numeric field excluding year/index
                for k, v in row.items():
                    if k not in {"year", "date", "DATE", "observation_date"}:
                        candidate = _safe_float(v)
                        if candidate is not None:
                            val_num = candidate
                            break
            if val_num is None and row.get("value") is not None:
                val_txt = str(row.get("value"))

            all_records.append(
                LocalRecord(
                    dataset_id=spec.dataset_id,
                    table_name="macro_series",
                    source=ext_source,
                    upstream_id=upstream_id,
                    raw_hash=raw_hash,
                    ingested_at=ingested_iso,
                    units_json=units_val,
                    basis="first_observed",
                    available_at=None,
                    historical_pit_verified=0,
                    fields={
                        "series_key": s_key,
                        "reference_period": (
                            f"{ref_period}#{idx}"
                            if ext_source in {"ext_wgc", "ext_kapsarc"}
                            else ref_period
                        ),
                        "release_version": "v1",
                        "business_date": day,
                        "value_num": val_num,
                        "value_text": val_txt,
                        "frequency": spec.frequency,
                        "payload_json": row,
                    },
                )
            )

    scope_key = items[0] if len(items) == 1 else "*"
    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key=scope_key,
            error_code=last_err[1],
            error_message=last_err[2],
        )
    return IngestOutcome(
        status="partial" if partial else ("succeeded" if all_records else "unchanged"),
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=scope_key,
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )


def _extract_aihot_plain_text(html_body: str) -> str:
    try:
        tree = reading_tree(html_body, lambda _src: None)
    except (ValueError, RecursionError):
        return re.sub(r"<[^>]+>", " ", html_body).strip()
    parts: list[str] = []

    def walk(nodes: list[dict[str, Any]]) -> None:
        for node in nodes:
            if "text" in node:
                parts.append(str(node["text"]))
            elif "children" in node:
                walk(node["children"])

    walk(tree)
    return " ".join(" ".join(parts).split())


async def _ingest_news_telegraph(
    spec: DatasetSyncSpec,
    *,
    source: str,
    items: Sequence[str],
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
    clock: Callable[[], datetime] | None = None,
    explicit_source: bool = False,
) -> IngestOutcome:
    check_readiness = _facade_attr("_check_source_readiness", _default_check_source_readiness)
    datahub_fetch = _facade_attr("datahub_fetch", _default_datahub_fetch)
    if explicit_source:
        canonical = "ext_aihot" if source == "aihot" else source
        targets = [canonical]
    else:
        targets = list(items) if items else [source]

    ingested_iso = _utc_now(clock).isoformat()
    all_records: list[LocalRecord] = []
    all_payloads: dict[str, bytes] = {}
    partial = False
    last_err: tuple[str, str, str] | None = None

    dataset_map = {
        "cls": ("cls", "cls_telegraph"),
        "ext_wallstreetcn": ("ext_wallstreetcn", "lives"),
        "ext_jin10": ("ext_jin10", "hot"),
        "ext_fed": ("ext_fed", "news"),
        "ext_eastmoney": ("ext_eastmoney", "news"),
        "ext_aihot": ("ext_aihot", "items"),
        "aihot": ("ext_aihot", "items"),
    }

    for target in targets:
        ext_source, ds = dataset_map.get(target, (target, "news"))
        blocked = check_readiness(ext_source, connections)
        if blocked is not None:
            last_err = blocked
            partial = True
            continue

        try:
            if ext_source == "cls":
                res = await datahub_fetch(
                    BusinessQuery(
                        capability="search_news",
                        source="cls",
                        parameters={"limit": 50},
                    ),
                    transport=transport,
                )
            else:
                q = BusinessQuery(
                    capability="external_data",
                    source=ext_source,
                    parameters={"dataset": ds, "limit": 50},
                )
                res = await datahub_fetch(q, transport=transport, connections=connections)
        except (
            ProviderError,
            CredentialStoreError,
            httpx.HTTPError,
            TimeoutError,
            ValueError,
        ) as exc:
            last_err = classify_failure(ext_source, exc)
            partial = True
            continue

        if res.status == "failed":
            last_err = classify_failure(ext_source, None, limitations=res.limitations)
            if len(targets) == 1:
                return IngestOutcome(
                    status=last_err[0],
                    scope_key=ext_source,
                    error_code=last_err[1],
                    error_message=last_err[2],
                )
            partial = True
            continue

        raw_bytes = _result_raw_bytes(res, res.rows)
        raw_hash = sha256_hex(raw_bytes)
        all_payloads[raw_hash] = raw_bytes

        for idx, row in enumerate(res.rows):
            raw_id = (
                row.get("id")
                or row.get("guid")
                or row.get("url")
                or row.get("link")
                or f"{ext_source}-{raw_hash[:12]}-{idx}"
            )
            item_id = f"{ext_source}:{raw_id}"
            title_raw = (
                row.get("title")
                or row.get("content")
                or row.get("brief")
                or row.get("description")
                or row.get("text")
                or item_id
            )
            title = " ".join(str(title_raw).splitlines()).strip()[:200] or item_id
            body_raw = (
                row.get("content")
                or row.get("description")
                or row.get("text")
                or row.get("summary")
                or title
            )
            body_text = (
                _extract_aihot_plain_text(str(body_raw))
                if ext_source == "ext_aihot" and "<" in str(body_raw)
                else str(body_raw)
            )
            pub_iso = _safe_utc_iso(
                row.get("published_at")
                or row.get("pubDate")
                or row.get("display_time")
                or row.get("time"),
                assume_tz=UTC if ext_source == "ext_fed" else _SHANGHAI_TZ,
            )
            b_date = _safe_date_str(pub_iso, fallback=ingested_iso[:10])
            all_records.append(
                LocalRecord(
                    dataset_id=spec.dataset_id,
                    table_name="text_items",
                    source=ext_source,
                    upstream_id=res.source_url or f"{ext_source}:{ds}",
                    raw_hash=raw_hash,
                    ingested_at=ingested_iso,
                    units_json="{}",
                    basis="first_observed",
                    available_at=None,
                    historical_pit_verified=0,
                    fields={
                        "item_id": item_id,
                        "category": "news",
                        "symbol": row.get("symbol"),
                        "title": title,
                        "publisher": str(
                            row.get("publisher")
                            or ("Federal Reserve Board" if ext_source == "ext_fed" else ext_source)
                        ),
                        "url": row.get("source_url") or row.get("url") or row.get("link"),
                        "business_date": b_date,
                        "published_at": pub_iso,
                        "summary": body_text[:400],
                        "body_text": body_text,
                        "metadata_json": row,
                    },
                )
            )

    scope_key = targets[0] if len(targets) == 1 else "*"
    if not all_records and last_err is not None:
        return IngestOutcome(
            status=last_err[0],
            scope_key=scope_key,
            error_code=last_err[1],
            error_message=last_err[2],
        )
    return IngestOutcome(
        status="partial" if partial else ("succeeded" if all_records else "unchanged"),
        records=all_records,
        raw_payloads=all_payloads,
        scope_key=scope_key,
        error_code=last_err[1] if partial and last_err else None,
        error_message=last_err[2] if partial and last_err else None,
        is_partial=partial,
    )
