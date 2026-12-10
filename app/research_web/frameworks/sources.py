"""Bounded DataHub-backed public-source helpers used by framework-owned collectors."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import zipfile
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

MAX_SOURCE_BYTES = 8 * 1024 * 1024


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


def clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def latest_change(points: list[dict], lookback: int, *, percent: bool = False) -> float:
    if len(points) <= lookback:
        raise ValueError("series history is insufficient")
    current = float(points[-1]["value"])
    previous = float(points[-lookback - 1]["value"])
    if percent:
        if previous == 0:
            raise ValueError("series denominator is zero")
        return (current / previous - 1) * 100
    return current - previous


def zscore(values: Iterable[float]) -> float:
    cleaned = [float(value) for value in values if math.isfinite(float(value))]
    if len(cleaned) < 8:
        raise ValueError("z-score history is insufficient")
    mean = sum(cleaned) / len(cleaned)
    variance = sum((value - mean) ** 2 for value in cleaned) / len(cleaned)
    if variance <= 0:
        return 0.0
    return (cleaned[-1] - mean) / math.sqrt(variance)


async def datahub_bytes(
    datahub,
    source: str,
    dataset: str,
    arguments: dict[str, Any] | None = None,
    *,
    scope_key: str = "frameworks",
) -> bytes:
    if datahub is None:
        raise ValueError("framework_datahub_unavailable")
    req: dict[str, Any] = {"source": source, "dataset": dataset}
    if arguments:
        req["arguments_json"] = arguments
    result = await datahub.query_system(scope_key, "get_economic_series", req, refresh=True)
    if not result.get("data_success"):
        codes = result.get("limitations") or []
        raise ValueError(str(codes[0]) if codes else "source_unavailable")
    dataset_id = result.get("dataset_id")
    if isinstance(dataset_id, str) and dataset_id:
        detail = datahub.snapshots.detail(scope_key, dataset_id)
        if any(item.get("name") == "raw-0001.bin" for item in detail.get("raw_files", [])):
            payload = datahub.snapshots.read_system_raw(scope_key, dataset_id, "raw-0001.bin")
            if not payload or len(payload) > MAX_SOURCE_BYTES:
                raise ValueError("source response is empty or exceeds size limit")
            return payload
        rows_raw = datahub.snapshots.read(scope_key, dataset_id, "rows.json")
        if rows_raw:
            return rows_raw
    raise ValueError("source response is empty")


async def datahub_json(
    datahub,
    source: str,
    dataset: str,
    arguments: dict[str, Any] | None = None,
    *,
    scope_key: str = "frameworks",
) -> dict:
    payload = await datahub_bytes(datahub, source, dataset, arguments, scope_key=scope_key)
    value = json.loads(payload.decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise TypeError("source response is not an object")
    return value


async def datahub_list(
    datahub,
    source: str,
    dataset: str,
    arguments: dict[str, Any] | None = None,
    *,
    scope_key: str = "frameworks",
) -> list[dict]:
    payload = await datahub_bytes(datahub, source, dataset, arguments, scope_key=scope_key)
    value = json.loads(payload.decode("utf-8-sig"))
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise TypeError("source response is not an object list")
    return value


def parse_fred_csv(payload: bytes, series_id: str) -> list[dict]:
    files: list[bytes]
    if payload.startswith(b"PK"):
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            files = [archive.read(name) for name in archive.namelist() if name.endswith(".csv")]
    else:
        files = [payload]
    points: dict[str, float] = {}
    for raw in files:
        rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        for row in rows:
            date = row.get("observation_date") or row.get("DATE") or ""
            raw_value = row.get(series_id)
            try:
                value = float(raw_value) if raw_value not in {None, "", "."} else math.nan
            except (TypeError, ValueError):
                continue
            if date and math.isfinite(value):
                points[date] = value
    result = [{"date": date, "value": value} for date, value in sorted(points.items())]
    if len(result) < 8:
        raise ValueError(f"FRED {series_id} history is insufficient")
    return result


async def fred_series(
    datahub,
    series_id: str,
    *,
    years: int = 6,
) -> list[dict]:
    start = (datetime.now(UTC).date() - timedelta(days=366 * years)).isoformat()
    payload = await datahub_bytes(
        datahub,
        "ext_fred",
        "series",
        {"params": {"series": series_id}, "query": {"cosd": start}},
    )
    return parse_fred_csv(payload, series_id)


async def fred_series_map(
    datahub,
    series_ids: Iterable[str],
    *,
    years: int = 6,
    concurrency: int = 3,
) -> dict[str, list[dict]]:
    """Fetch FRED series through DataHub with bounded concurrency."""

    identifiers = tuple(series_ids)
    limiter = asyncio.Semaphore(concurrency)

    async def fetch(series_id: str) -> tuple[str, list[dict]]:
        async with limiter:
            return series_id, await fred_series(datahub, series_id, years=years)

    return dict(await asyncio.gather(*(fetch(series_id) for series_id in identifiers)))


def source_record(
    name: str,
    url: str,
    observed_at: str,
    unit: str,
    method: str,
    *,
    proxy: bool = False,
) -> dict:
    return {
        "name": name,
        "url": url,
        "observed_at": observed_at,
        "unit": unit,
        "method": method,
        "proxy": proxy,
    }
