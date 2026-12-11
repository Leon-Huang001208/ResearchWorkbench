"""Independent bounded read lanes and truthful refresh receipts for Discovery."""

import asyncio
import copy
import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import HTTPException

from core.observability import get_logger

from ..client import RuntimeFailure
from ..store import StoreError
from . import news
from .models import DiscoveryError
from .sources import SOURCE, SOURCE_LABEL, SOURCE_POLICY, objects, projection, stamp, theme

log = get_logger(__name__)


def _intel_args(path: str, params: dict | None = None) -> dict[str, Any]:
    clean_params = dict(params or {})
    if path == "/intelligence":
        raw_impact = str(clean_params.get("impact") or "medium_high")
        impact = (
            "high"
            if raw_impact == "high"
            else "medium_high" if raw_impact in {"medium", "medium_high"} else "all"
        )
        return {"feed": "overview", "impact": impact}
    if path == "/radar":
        return {"feed": "radar"}
    if path.startswith("/intelligence/events/"):
        return {"feed": "event_detail", "event_id": path.removeprefix("/intelligence/events/")}
    if path == "/intelligence/story-focus":
        return {"feed": "story_focus"}
    if path == "/intelligence/breakfast-focus":
        return {"feed": "breakfast_focus"}
    if path == "/report-records":
        return {
            "feed": "reports",
            "limit": int(clean_params.get("limit", 20)),
            "offset": int(clean_params.get("offset", 0)),
        }
    if path.startswith("/report-records/"):
        return {"feed": "report_detail", "report_id": path.removeprefix("/report-records/")}
    if path == "/wsc/live":
        args: dict[str, Any] = {"feed": "wsc"}
        if clean_params.get("cursor"):
            args["cursor"] = clean_params["cursor"]
        return args
    if path == "/social/accounts":
        return {"feed": "social"}
    if path == "/news":
        return {"feed": "news", "code": clean_params.get("code")}
    if path == "/announcements":
        return {"feed": "announcements", "code": clean_params.get("code")}
    raise RuntimeFailure(f"不支持的情报路径: {path}", "intel_path_unsupported")


def make_datahub_reader(datahub, *, scope_key: str = "discovery"):
    async def read(path: str, params: dict | None = None):
        args = _intel_args(path, params)
        try:
            result = await datahub.query_system(scope_key, "get_intel_feed", args, refresh=True)
        except StoreError as exc:
            raise RuntimeFailure(str(exc), exc.code) from exc
        if not result.get("data_success"):
            codes = result.get("limitations") or []
            code = str(codes[0]) if codes else "intel_upstream_unavailable"
            raise RuntimeFailure("情报读取暂不可用", code)
        metadata = result.get("provider_metadata") or {}
        payload = metadata.get("payload")
        if payload is None:
            dataset_id = result.get("dataset_id")
            if isinstance(dataset_id, str) and dataset_id:
                try:
                    raw_rows = datahub.snapshots.read(scope_key, dataset_id, "rows.json")
                    rows = json.loads(raw_rows)
                    payload = rows[0] if isinstance(rows, list) and len(rows) == 1 else rows
                except (StoreError, ValueError, TypeError):
                    payload = None
        if payload is None:
            raise RuntimeFailure("情报数据为空", "intel_payload_empty")
        return payload

    return read


def make_cls_reader(datahub, *, scope_key: str = "discovery", limit: int = 60):
    async def read_cls():
        try:
            result = await datahub.query_system(
                scope_key,
                "get_financial_news",
                {"limit": limit},
                refresh=True,
            )
        except StoreError as exc:
            raise RuntimeFailure(str(exc), exc.code) from exc
        if not result.get("data_success") and result.get("status") not in {
            "partial",
            "snapshot",
            "complete",
        }:
            codes = result.get("limitations") or []
            code = str(codes[0]) if codes else "cls_upstream_unavailable"
            raise RuntimeFailure("财联社快讯暂不可用", code)
        rows = result.get("rows")
        if not isinstance(rows, list):
            dataset_id = result.get("dataset_id")
            if isinstance(dataset_id, str) and dataset_id:
                try:
                    raw_rows = datahub.snapshots.read(scope_key, dataset_id, "rows.json")
                    parsed = json.loads(raw_rows)
                    rows = parsed if isinstance(parsed, list) else []
                except (StoreError, ValueError, TypeError):
                    rows = []
            else:
                rows = list(result.get("sample") or [])
        return rows

    return read_cls


def _dedupe_title_key(title: str) -> str:
    return "".join(ch for ch in (title or "").casefold() if ch.isalnum())[:80]


async def build_feed(reader, previous, horizon, acquired, event_limit=60, *, cls_reader=None):
    tasks = [
        reader("/intelligence", {"impact": "medium_high", "view": "compact"}),
        reader("/radar"),
    ]
    if cls_reader is not None:
        tasks.append(cls_reader())
    results = await asyncio.gather(*tasks, return_exceptions=True)
    for value in results:
        if isinstance(value, asyncio.CancelledError):
            raise value
    attempted = acquired
    acquired = datetime.now(UTC).isoformat()
    old = previous or {}
    values, proofs, freshness, errors = {}, {}, {}, []
    source_health: dict[str, dict[str, Any]] = {}
    events_response = results[0]
    radar_response = results[1]
    cls_response = results[2] if cls_reader is not None else None

    # Lane 1: Golddata events
    try:
        if isinstance(events_response, BaseException):
            raise events_response
        if not isinstance(events_response, dict) or not isinstance(
            events_response.get("reading"), list
        ):
            raise TypeError("events_schema_invalid")
        logical = {
            x["id"]: x.get("name", x["id"])
            for x in objects(events_response.get("logics"))
            if isinstance(x.get("id"), str)
        }
        counters = {x.get("id") for x in objects(events_response.get("challenges"))}
        ordered = sorted(
            objects(events_response["reading"]),
            key=lambda x: stamp(x.get("first_public_at")) or "",
            reverse=True,
        )
        selected, seen = [], set()
        for event in ordered:
            item = theme(event, acquired, logical, event.get("id") in counters)
            if item is None or item["id"] in seen or item["id"].startswith("news-"):
                continue
            seen.add(item["id"])
            item.update(
                source_kind="event",
                published_at=stamp(event.get("first_public_at")),
                event_updated_at=stamp(event.get("updated_at")),
                judgment_as_of=stamp(event.get("judgment_as_of")),
                publisher=SOURCE_LABEL,
            )
            selected.append(item)
            proofs[item["id"]] = projection(event)
            if len(selected) >= event_limit:
                break
        daily = events_response.get("daily_reading")
        if isinstance(daily, dict) and daily.get("analysis_error"):
            errors.append(
                {
                    "code": "upstream_judgment_unverified",
                    "message": "上游精选判断有核验缺口，不能作为已验证结论。",
                }
            )
        meta = {
            "source_as_of": stamp(events_response.get("as_of")),
            "cache_status": (
                "expired"
                if events_response.get("cache_stale") is True
                else (
                    "not_expired" if events_response.get("cache_stale") is False else "not_reported"
                )
            ),
        }
        bounded = len(ordered) > len(selected)
        values["events"] = selected
        freshness["events"] = {
            **meta,
            "status": "ready" if selected else "empty",
            "retrieved_at": acquired,
            "last_attempt_at": attempted,
            "latest_published_at": max((x.get("published_at") or "" for x in selected), default="")
            or None,
            "bounded": bounded,
        }
        source_health["golddata_events"] = {
            "label": "Golddata 事件",
            "status": freshness["events"]["status"],
            "count": len(selected),
            "retrieved_at": acquired,
        }
    except (
        HTTPException,
        DiscoveryError,
        RuntimeFailure,
        OSError,
        ValueError,
        TypeError,
        TimeoutError,
    ) as exc:
        values["events"] = copy.deepcopy(old.get("events", old.get("themes", [])))
        previous_meta = copy.deepcopy(old.get("freshness", {}).get("events", {}))
        freshness["events"] = {
            **previous_meta,
            "status": "unavailable",
            "retrieved_at": previous_meta.get(
                "retrieved_at", old.get("retrieved_at") if values["events"] else None
            ),
            "last_attempt_at": attempted,
        }
        source_health["golddata_events"] = {
            "label": "Golddata 事件",
            "status": "unavailable",
            "count": 0,
            "retrieved_at": freshness["events"].get("retrieved_at"),
        }
        errors.append(
            {
                "code": "discovery_events_unavailable",
                "message": "本次事件研判读取失败，保留上次资料。",
            }
        )
        log.warning("discovery_read_lane_failed", lane="events", error_type=type(exc).__name__)

    # Lane 2: Real-time News (Golddata Radar + optional CLS 7x24 with independent graceful degradation)
    merged_records: dict[str, dict[str, Any]] = {}
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    radar_meta: dict[str, Any] = {}
    radar_ok = False
    cls_ok = False

    # 2a. CLS 7x24 (when configured)
    if cls_reader is not None:
        try:
            if isinstance(cls_response, BaseException):
                raise cls_response
            cls_records = news.collect_cls(cls_response)
            cls_ok = True
            for rec in sorted(
                cls_records.values(), key=lambda x: x["published_at"] or "", reverse=True
            ):
                url = rec["identity"].get("url")
                tkey = _dedupe_title_key(rec["record"].get("title", ""))
                if (url and url in seen_urls) or (tkey and tkey in seen_titles):
                    continue
                if url:
                    seen_urls.add(url)
                if tkey:
                    seen_titles.add(tkey)
                merged_records[rec["id"]] = rec
            source_health["cls"] = {
                "label": "财联社 7×24",
                "status": "ready" if cls_records else "empty",
                "count": len(cls_records),
                "retrieved_at": acquired,
            }
        except (
            HTTPException,
            DiscoveryError,
            RuntimeFailure,
            OSError,
            ValueError,
            TypeError,
            TimeoutError,
        ) as exc:
            source_health["cls"] = {
                "label": "财联社 7×24",
                "status": "unavailable",
                "count": 0,
                "retrieved_at": None,
            }
            log.warning("discovery_cls_lane_failed", error_type=type(exc).__name__)

    # 2b. Golddata Radar
    try:
        if isinstance(radar_response, BaseException):
            raise radar_response
        radar_records = news.collect(radar_response)
        radar_meta = news.observation(radar_response)
        radar_ok = True
        for rec in sorted(
            radar_records.values(), key=lambda x: x["published_at"] or "", reverse=True
        ):
            url = rec["identity"].get("url")
            tkey = _dedupe_title_key(rec["record"].get("title", ""))
            if (
                rec["id"] in merged_records
                or (url and url in seen_urls)
                or (tkey and tkey in seen_titles)
            ):
                continue
            if url:
                seen_urls.add(url)
            if tkey:
                seen_titles.add(tkey)
            merged_records[rec["id"]] = rec
        source_health["golddata_radar"] = {
            "label": "Golddata 雷达",
            "status": "ready" if radar_records else "empty",
            "count": len(radar_records),
            "retrieved_at": acquired,
        }
    except (
        HTTPException,
        DiscoveryError,
        RuntimeFailure,
        OSError,
        ValueError,
        TypeError,
        TimeoutError,
    ) as exc:
        source_health["golddata_radar"] = {
            "label": "Golddata 雷达",
            "status": "unavailable",
            "count": 0,
            "retrieved_at": None,
        }
        log.warning("discovery_read_lane_failed", lane="news", error_type=type(exc).__name__)

    if radar_ok or cls_ok:
        ordered_news = sorted(
            merged_records.values(), key=lambda x: x["published_at"] or "", reverse=True
        )
        selected_news = [news.theme(x, acquired) for x in ordered_news[: news.MAX_NEWS]]
        for item in selected_news:
            proofs[item["id"]] = {
                "source_kind": "news",
                "content_sha256": item["materials"][0]["content_sha256"],
            }
        bounded_news = len(ordered_news) > len(selected_news)
        values["news"] = selected_news
        freshness["news"] = {
            **radar_meta,
            "status": "ready" if selected_news else "empty",
            "retrieved_at": acquired,
            "last_attempt_at": attempted,
            "latest_published_at": max(
                (x.get("published_at") or "" for x in selected_news), default=""
            )
            or None,
            "bounded": bounded_news,
        }
        if not radar_ok and cls_ok:
            errors.append(
                {
                    "code": "discovery_radar_unavailable",
                    "message": "Golddata 雷达暂不可用，当前仅展示财联社 7×24 实时电报。",
                }
            )
    else:
        values["news"] = copy.deepcopy(old.get("news", []))
        previous_meta = copy.deepcopy(old.get("freshness", {}).get("news", {}))
        freshness["news"] = {
            **previous_meta,
            "status": "unavailable",
            "retrieved_at": previous_meta.get(
                "retrieved_at", old.get("retrieved_at") if values["news"] else None
            ),
            "last_attempt_at": attempted,
        }
        errors.append(
            {
                "code": "discovery_news_unavailable",
                "message": "本次原始资讯读取失败，保留上次资料。",
            }
        )

    freshness["sources"] = source_health
    lane_statuses = [freshness["events"]["status"], freshness["news"]["status"]]
    if all(status == "unavailable" for status in lane_statuses) and not previous:
        from ..datahub.bridge_client import bridge_status
        from ..tenant_policy import local_data_bridge_required

        if local_data_bridge_required() and not (bridge_status() or {}).get("connected"):
            raise DiscoveryError(
                "尚未连接本机数据源，请前往「账号与设备」下载并运行启动包。",
                "local_data_bridge_offline",
                503,
            )
        raise DiscoveryError("发现来源暂不可用，请稍后重试", "discovery_source_unavailable", 502)
    themes = values["news"] + values["events"]
    any_ready = any(status in {"ready", "empty"} for status in lane_statuses)
    value = {
        "feed_id": str(uuid4()),
        "horizon": horizon,
        "cutoff": acquired,
        "retrieved_at": acquired if any_ready else old.get("retrieved_at"),
        "source": SOURCE,
        "source_label": "财联社 7×24 · Golddata" if cls_ok else SOURCE_LABEL,
        "source_as_of": freshness["events"].get("source_as_of"),
        # Legacy aggregate flag remains conservative; modern UI uses the individual lanes.
        "stale": any(
            freshness[lane]["status"] == "unavailable"
            or freshness[lane].get("cache_status") == "expired"
            for lane in ("events", "news")
        ),
        "state": "stale" if not any_ready else "ready" if themes else "empty",
        "themes": themes,
        **values,
        "freshness": freshness,
        "errors": errors,
        "source_policy": SOURCE_POLICY,
        "bounded": any(freshness[lane].get("bounded") for lane in ("events", "news")),
        "limitations": [
            "原始资讯先展示；未关联研判不证明上游没有分析。",
            "资讯发布时间、事件更新时间、研判截止与Host读取时间分别保存；未知时间不补造。",
            "仅归档现有来源返回内容，未独立抓取链接网页全文；跟踪来源滚出窗口时标不可观察。",
        ],
    }
    return value, proofs
