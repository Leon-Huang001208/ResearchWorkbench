"""Discovery flash extraction, DataHub row helpers, quiet-hours detection, and tracked themes CRUD."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta
from typing import Any

from core.observability import get_logger

from ..discovery.sources import string
from .taxonomy import _safe_float

log = get_logger(__name__)


def _extract_cached_discovery_flashes(research: Any) -> list[dict[str, Any]]:
    """Read recent (<24h) flashes from discovery in-memory cache with zero network I/O."""
    disc = getattr(research, "discovery", None)
    feeds = getattr(disc, "_feeds", None)
    if not isinstance(feeds, dict) or not feeds:
        return []
    cutoff_iso = (datetime.now(UTC) - timedelta(hours=24)).isoformat()
    latest_items: list[dict[str, Any]] = []
    for entry in reversed(list(feeds.values())):
        pub = entry.get("public") if isinstance(entry, dict) else None
        if not isinstance(pub, dict):
            continue
        news_items = pub.get("news") or pub.get("news_items") or pub.get("themes")
        if isinstance(news_items, list) and news_items:
            for row in news_items:
                if not isinstance(row, dict):
                    continue
                if row.get("source_kind") == "event":
                    continue
                ts = row.get("published_at")
                if ts is None or (isinstance(ts, str) and ts >= cutoff_iso):
                    latest_items.append(row)
            break
    return latest_items[:180]


def _extract_rows_from_datahub_result(
    datahub: Any, scope: str, res: dict[str, Any]
) -> list[dict[str, Any]]:
    if not isinstance(res, dict) or not res.get("data_success"):
        return []
    rows = res.get("rows")
    if isinstance(rows, list):
        return [r for r in rows if isinstance(r, dict)]
    sample = res.get("sample")
    dataset_id = res.get("dataset_id")
    if isinstance(dataset_id, str) and dataset_id and hasattr(datahub, "rows"):
        try:
            page = datahub.rows(scope, dataset_id, 0, 60)
            items = page.get("items") if isinstance(page, dict) else None
            if isinstance(items, list):
                return [r for r in items if isinstance(r, dict)]
        except Exception as exc:  # noqa: BLE001
            log.debug("hot_insights_datahub_rows_skipped", error_type=type(exc).__name__)
    if isinstance(sample, list):
        return [r for r in sample if isinstance(r, dict)]
    return []


def is_quiet_hours_failure(exc: BaseException | None, res: dict[str, Any] | None = None) -> bool:
    """Detect Zhiqiu quiet_hours across wrapped exception chains or DataHub result envelopes."""
    if isinstance(res, dict):
        hay = f"{res.get('error', '')} {res.get('failure_code', '')} {res.get('limitations', '')}"
        if "quiet_hours" in hay:
            return True
    cur: BaseException | None = exc
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        text = f"{cur} {getattr(cur, 'code', '')} {getattr(cur, 'detail', '')}"
        if "quiet_hours" in text or "静默" in text:
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def list_tracked_themes(
    research: Any, clusters: list[dict[str, Any]] | None = None
) -> list[dict[str, Any]]:
    store = getattr(research, "store", None)
    if store is None or not isinstance(getattr(store, "data", None), dict):
        return []
    raw = store.data.get("hot_tracked_themes")
    if not isinstance(raw, dict):
        return []
    cluster_by_id = {c["id"]: c for c in (clusters or []) if isinstance(c, dict) and c.get("id")}
    items: list[dict[str, Any]] = []
    for theme_id, rec in raw.items():
        if not isinstance(rec, dict):
            continue
        live = cluster_by_id.get(theme_id)
        base_r5 = _safe_float(rec.get("baseline_return_5d"))
        curr_r5 = _safe_float((live.get("market") or {}).get("return_5d")) if live else None
        base_docs = int(rec.get("baseline_doc_count") or 0)
        curr_docs = int(live.get("doc_count") or 0) if live else base_docs
        delta_docs = max(0, curr_docs - base_docs)
        delta_r5 = (
            round(curr_r5 - base_r5, 2) if curr_r5 is not None and base_r5 is not None else None
        )
        items.append(
            {
                "theme_id": theme_id,
                "name": string(rec.get("name"), 160),
                "added_at": rec.get("added_at"),
                "last_viewed_at": rec.get("last_viewed_at"),
                "baseline_return_5d": base_r5,
                "baseline_doc_count": base_docs,
                "current_return_5d": curr_r5,
                "delta_return_5d": delta_r5,
                "delta_doc_count": delta_docs,
                "current_stage": live.get("trading_stage") if live else None,
                "beneficiaries": rec.get("beneficiaries") or [],
                "milestones": rec.get("milestones") or [],
                "note": string(rec.get("note"), 300),
            }
        )
    items.sort(key=lambda x: x.get("added_at") or "", reverse=True)
    return items


def save_tracked_theme(research: Any, payload: dict[str, Any]) -> dict[str, Any]:
    store = research.store
    table = store.data.setdefault("hot_tracked_themes", {})
    if not isinstance(table, dict):
        table = {}
        store.data["hot_tracked_themes"] = table
    theme_id = string(payload.get("theme_id"), 120).strip()
    now_iso = datetime.now(UTC).isoformat()
    existing = table.get(theme_id)
    if not isinstance(existing, dict):
        existing = {}
    record = {
        "theme_id": theme_id,
        "name": string(payload.get("name") or existing.get("name"), 160),
        "added_at": existing.get("added_at") or now_iso,
        "last_viewed_at": now_iso,
        "baseline_return_5d": (
            existing.get("baseline_return_5d")
            if existing.get("baseline_return_5d") is not None
            else _safe_float(payload.get("baseline_return_5d"))
        ),
        "baseline_doc_count": (
            int(existing["baseline_doc_count"])
            if "baseline_doc_count" in existing
            else int(payload.get("baseline_doc_count") or 0)
        ),
        "beneficiaries": list(payload.get("beneficiaries") or existing.get("beneficiaries") or [])[
            :8
        ],
        "milestones": list(payload.get("milestones") or existing.get("milestones") or [])[:6],
        "note": string(
            payload.get("note") if payload.get("note") is not None else existing.get("note"), 300
        ),
    }
    table[theme_id] = record
    store.save()
    log.info("hot_theme_tracked", theme_id=theme_id)
    return copy.deepcopy(record)


def delete_tracked_theme(research: Any, theme_id: str) -> bool:
    store = research.store
    table = store.data.get("hot_tracked_themes")
    if isinstance(table, dict) and theme_id in table:
        table.pop(theme_id, None)
        store.save()
        log.info("hot_theme_untracked", theme_id=theme_id)
        return True
    return False
