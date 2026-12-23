"""Local asset workspace state over session-isolated DataHub snapshots."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import operator
import re
import time
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast
from uuid import uuid4
from weakref import WeakValueDictionary
from zoneinfo import ZoneInfo

from core.observability import get_logger

from .datahub.contracts import (
    CAPABILITY_PARAMETERS,
    BusinessQuery,
    hk_stock_symbol,
    stock_kline_query,
    stock_quote_query,
)
from .datahub.overseas_index_identity import HSI_PRICE_ASSETS
from .datahub.providers import cn_stock_identity
from .store import StoreError
from .tenant_policy import enforce_observation_block
from .valuation import VALUATION_FIELDS

if TYPE_CHECKING:
    from .watchlist_import import ConfirmRequest, ImportReceipt, PreviewRequest


log = get_logger(__name__)


def _recent_range(end_date=None) -> dict[str, str]:
    try:
        end = (
            date.fromisoformat(end_date)
            if end_date
            else datetime.now(ZoneInfo("Asia/Shanghai")).date()
        )
    except (TypeError, ValueError) as exc:
        log.warning("asset_block_range_invalid")
        raise AssetWorkspaceError("资产区块日期边界非法") from exc
    return {"start_date": (end - timedelta(days=59)).isoformat(), "end_date": end.isoformat()}


BLOCK_QUERIES = {
    "overview": "market_snapshot",
    "history": "market_bars",
    "valuation": "market_snapshot",
    "financials": "financials",
    "activity": "market_activity",
    "margin": "market_activity",
    "holders": "market_activity",
    "announcements": "search_announcements",
    "news": "search_news",
    "research": "search_research",
    "industry": "market_activity",
    "holder_details": "market_activity",
    "events": "market_activity",
}
BLOCK_STATES = {"loading", "complete", "partial", "empty", "unavailable", "error"}
# Store remains single-worker. This witness also protects repeated in-process
# service construction from recovering an observation whose task is still alive.
_ACTIVE_OBSERVATIONS: WeakValueDictionary[tuple[str, str, str], asyncio.Task] = (
    WeakValueDictionary()
)


class AssetWorkspaceError(StoreError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _watchlist_asset(item: dict) -> str:
    code = str(item.get("asset", "")).strip().upper()
    return "NDX.GI" if item.get("asset_type") == "index" and code in {"NDX", "US.NDX"} else code


def _watchlist_hk_symbol(asset: str, kind: str | None) -> str | None:
    if kind == "index":
        return HSI_PRICE_ASSETS.get(asset)
    return hk_stock_symbol(asset) if kind == "stock" else None


def _watchlist_hk_aliases(items: list[dict]) -> dict[str, list[str]]:
    aliases: dict[str, list[str]] = {}
    for entry in items:
        key = _watchlist_asset(entry)
        if canonical := _watchlist_hk_symbol(key, entry.get("asset_type")):
            aliases.setdefault(canonical, []).append(key)
    return aliases


def _watchlist_target(value: str, keys: set[str], aliases: dict[str, list[str]]) -> str:
    # The order and delete routes carry only a symbol. Exact stored HK keys win.
    code = value.strip().upper()
    if code in keys:
        return code
    if canonical := hk_stock_symbol(code) or HSI_PRICE_ASSETS.get(code):
        matches = aliases.get(canonical, [])
        if len(matches) > 1:
            log.warning("asset_watchlist_hk_alias_ambiguous")
            raise AssetWorkspaceError("港股代码对应多条旧记录，请指定列表中的原代码", 409)
        if matches:
            return matches[0]
    return _watchlist_asset({"asset": code, "asset_type": "index"})


def _uuid_record(records: dict, resource_id: str, label: str) -> dict:
    if not re.fullmatch(r"[a-f0-9-]{36}", resource_id) or resource_id not in records:
        raise AssetWorkspaceError(f"{label}不存在")
    return records[resource_id]


def _public_dataset(result: dict) -> dict:
    keys = {
        "dataset_id",
        "name",
        "capability",
        "source",
        "provider",
        "status",
        "row_count",
        "as_of",
        "actual_range",
        "requested_range",
        "retrieved_at",
        "fields",
        "units",
        "currency",
        "coverage",
        "pagination_complete",
        "provider_total",
        "missing",
        "limitations",
        "files",
        "asset_history",
    }
    public = {key: value for key, value in result.items() if key in keys}
    if isinstance(public.get("asset_history"), dict):
        public["asset_history"] = {
            key: value
            for key, value in public["asset_history"].items()
            if key not in {"raw_rows", "factors", "inputs", "configuration_digest"}
        }
    for name in ("query", "provider_query"):
        query = result.get(name)
        if not isinstance(query, dict):
            continue
        capability = query.get("capability")
        if capability in CAPABILITY_PARAMETERS:
            public[name] = {
                key: query[key]
                for key in ("capability", "source", "allow_fallback")
                if key in query
            }
            if isinstance(query.get("parameters"), dict):
                public[name]["parameters"] = {
                    key: value
                    for key, value in query["parameters"].items()
                    if key in CAPABILITY_PARAMETERS[capability]
                }
    provider_query = public.get("provider_query", {})
    if (
        result.get("provider") == "wind"
        and provider_query.get("capability") == "financials"
        and provider_query.get("parameters", {}).get("periods") == []
    ):
        public["limitations"] = [
            *public.get("limitations", []),
            "Wind 当前请求仅返回最新一期财务指标，不代表多期财务历史。",
        ]
    return public


def _failure_code(value: Any, default: str) -> str:
    return (
        value
        if isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9_]{1,63}", value)
        else default
    )


def _observation_status(row: dict) -> str:
    states = {block["status"] for block in row["blocks"].values()}
    if "loading" in states:
        return "running"
    if states <= {"complete", "empty"}:
        return "complete"
    if states <= {"error", "unavailable"}:
        return "failed"
    return "partial"


class AssetWorkspace:
    def __init__(self, service):
        self.service = service
        self.store = service.store
        self.tasks: dict[str, asyncio.Task] = {}
        self.block_lock = asyncio.Lock()
        self.closed = False
        self.watchlist_lock = self.store.write_lock
        from .asset_global_directory import MarketDirectory
        from .asset_history_jobs import HistoryJobs
        from .asset_intraday import Intraday
        from .asset_minute_k import MinuteK
        from .watchlist_import import WatchlistImports

        self.directory = MarketDirectory(self.store.root, service)
        self.watchlist_imports = WatchlistImports(self)
        self.history_jobs = HistoryJobs(self)
        self.intraday = Intraday(self)
        self.minute_k = MinuteK(self)
        interrupted = False
        for row in self.store.data["asset_observations"].values():
            if any(
                key[:2] == (str(self.store.root), row["id"]) and not owner.done()
                for key, owner in list(_ACTIVE_OBSERVATIONS.items())
            ):
                continue
            loading = [
                block for block in row["blocks"].values() if block.get("status") == "loading"
            ]
            if loading:
                for block in loading:
                    block.update(status="unavailable", failure_code="interrupted")
                row.update(status=_observation_status(row), updated_at=time.time())
                interrupted = True
        if interrupted:
            self.store.save()
            log.warning("asset_observation_interrupted_recovered")

    def search_assets(self, q, limit=20, *, market="ALL", asset_type=None):
        return self.directory.search(q, limit, market=market, asset_type=asset_type)

    async def search_assets_ready(self, q, limit=20, *, market="ALL", asset_type=None):
        result = self.search_assets(q, limit, market=market, asset_type=asset_type)
        if result["status"] == "loading":
            await self.directory.wait()
            result = self.search_assets(q, limit, market=market, asset_type=asset_type)
        return result

    def _mark_cancelled(self, row: dict) -> None:
        for block in row["blocks"].values():
            if block["status"] == "loading":
                block.update(status="unavailable", failure_code="cancelled")
        row.update(status="cancelled", updated_at=time.time())
        self.store.save()
        log.info("asset_observation_cancelled")

    def _track_task(self, row: dict, key: str, task: asyncio.Task) -> None:
        self.tasks[key] = task
        _ACTIVE_OBSERVATIONS[(str(self.store.root), row["id"], key)] = task

        def completed(done: asyncio.Task) -> None:
            self.tasks.pop(key, None)
            # Cancelling before the coroutine starts never enters _run's try.
            if done.cancelled() and any(
                block["status"] == "loading" for block in row["blocks"].values()
            ):
                self._mark_cancelled(row)

        task.add_done_callback(completed)

    def public_observation(self, row: dict) -> dict:
        result = {
            key: value
            for key, value in row.items()
            if key not in {"request", "refresh_keys", "history_generation"}
        }
        result["request_parameters"] = {
            key: value
            for key, value in row.get("request", {}).items()
            if key
            in {
                "start_date",
                "end_date",
                "frequency",
                "adjustment",
                "section_sources",
                "section_ranges",
            }
        }
        # Project defaults for legacy records without migrating persisted requests.
        result["request_parameters"].setdefault("section_sources", {})
        result["request_parameters"].setdefault("section_ranges", {})
        result["blocks"] = {
            name: {
                **{key: value for key, value in block.items() if key != "sample"},
                "dataset": (
                    _public_dataset(block["dataset"])
                    if isinstance(block.get("dataset"), dict)
                    else None
                ),
                "requested_source": self._source(row, name),
                "requested_range": (
                    block["requested_range"]
                    if "requested_range" in block
                    else self._requested_range(row, name)
                ),
            }
            for name, block in row["blocks"].items()
        }
        result["dataset_ids"] = [
            block["dataset"]["dataset_id"]
            for block in row["blocks"].values()
            if isinstance(block.get("dataset"), dict) and block["dataset"].get("dataset_id")
        ]
        result["history_job"] = self.history_jobs.current(row["id"])
        return result

    def chart_preferences(self) -> dict:
        value = self.store.data["chart_preferences"]
        return {
            "panels": list(value["panels"]),
            "revision": value["revision"],
            **{
                key: copy.deepcopy(value[key])
                for key in ("favorites", "indicator_settings")
                if key in value
            },
            **(
                {"chip_settings": copy.deepcopy(value["chip_settings"])}
                if "chip_settings" in value
                else {}
            ),
        }

    def set_chart_preferences(
        self,
        panels: list[str],
        chip_settings: dict | None = None,
        *,
        favorites: list[str] | None = None,
        indicator_settings: dict | None = None,
    ) -> dict:
        from .asset_indicator_preferences import (
            normalize_indicator_settings,
            validate_indicator_ids,
        )

        try:
            panels = validate_indicator_ids(panels)
            if favorites is not None:
                favorites = validate_indicator_ids(favorites, name="favorites")
            if indicator_settings is not None:
                indicator_settings = normalize_indicator_settings(indicator_settings)
        except ValueError as exc:
            log.warning("asset_indicator_preferences_rejected")
            raise AssetWorkspaceError(str(exc)) from exc
        previous = self.store.data["chart_preferences"]
        if chip_settings is not None:
            from .asset_chip_inputs import normalize_chip_settings

            try:
                chip_settings = normalize_chip_settings(chip_settings)
            except ValueError as exc:
                log.warning("asset_chip_settings_rejected")
                raise AssetWorkspaceError(str(exc)) from exc
        self.store.data["chart_preferences"] = {
            **previous,
            "panels": list(panels),
            "revision": previous["revision"] + 1,
            **({"chip_settings": chip_settings} if chip_settings is not None else {}),
            **({"favorites": list(favorites)} if favorites is not None else {}),
            **(
                {"indicator_settings": copy.deepcopy(indicator_settings)}
                if indicator_settings is not None
                else {}
            ),
        }
        try:
            self.store.save()
        except Exception:
            self.store.data["chart_preferences"] = previous
            log.error("asset_chart_preferences_save_failed")
            raise
        log.info("asset_chart_preferences_updated", panels=len(panels))
        return self.chart_preferences()

    async def create_observation(self, body, idempotency_key: str) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", idempotency_key):
            raise AssetWorkspaceError("Idempotency-Key 格式非法")
        digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
        existing = self.store.data["asset_observation_keys"].get(digest)
        if existing:
            return self.public_observation(self.store.data["asset_observations"][existing])
        for section in body.sections:
            enforce_observation_block(section)
        session_id = body.session_id
        if session_id is None:
            created = await self.service.create("fingpt", f"资产观察 · {body.asset}")
            session_id = created["id"]
        else:
            self.store.session(session_id)
        observation_id = str(uuid4())
        sections = list(dict.fromkeys(body.sections))
        row = {
            "id": observation_id,
            "session_id": session_id,
            "asset": body.asset.upper(),
            "asset_type": body.asset_type,
            "source": body.source,
            "status": "running",
            "created_at": time.time(),
            "updated_at": time.time(),
            "blocks": {
                section: {"status": "loading", "dataset": None, "failure_code": None}
                for section in sections
            },
            "request": body.model_dump(),
        }
        self.store.data["asset_observations"][observation_id] = row
        self.store.data["asset_observation_keys"][digest] = observation_id
        self.store.save()

        async def run_initial():
            async with self.block_lock:
                await self._run(row, sections)

        task = asyncio.create_task(run_initial(), name=f"asset-observation-{observation_id}")
        self._track_task(row, observation_id, task)
        return self.public_observation(row)

    async def refresh_block(self, observation_id: str, block: str, idempotency_key: str) -> dict:
        enforce_observation_block(block)
        row = _uuid_record(self.store.data["asset_observations"], observation_id, "资产观察")
        if block not in BLOCK_QUERIES or block not in row["blocks"]:
            raise AssetWorkspaceError("该观察没有此区块")
        if block == "history" and self.history_jobs.active(observation_id):
            raise AssetWorkspaceError("历史任务仍在读取或排空，请等待终态", 409)
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", idempotency_key):
            raise AssetWorkspaceError("Idempotency-Key 格式非法")
        digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
        keys = row.get("refresh_keys", {})
        if digest in keys:
            if keys[digest]["block"] != block:
                raise AssetWorkspaceError("同一刷新标识不能用于不同区块", 409)
            return self.public_observation(row)
        if any(state["status"] == "loading" for state in row["blocks"].values()):
            raise AssetWorkspaceError("观察区块正在读取，请等待本次结果", 409)
        previous_block = dict(row["blocks"][block])
        previous_status, previous_updated_at = row["status"], row["updated_at"]
        had_keys = "refresh_keys" in row
        call_id = f"asset:{observation_id}:{block}:{uuid4()}"
        keys[digest] = {"block": block, "call_id": call_id}
        row["refresh_keys"] = keys
        row["blocks"][block].update(status="loading", failure_code=None)
        row.update(status="running", updated_at=time.time())
        try:
            self.store.save()
        except Exception as exc:
            # No query starts after failed or unconfirmed persistence.
            keys.pop(digest, None)
            if not had_keys:
                row.pop("refresh_keys", None)
            row["blocks"][block].clear()
            row["blocks"][block].update(previous_block)
            row.update(status=previous_status, updated_at=previous_updated_at)
            log.error("asset_observation_refresh_admission_failed", error_type=type(exc).__name__)
            raise StoreError(
                "区块刷新受理保存失败，未启动取数", "asset_observation_save_failed", 503
            ) from exc

        async def run_refresh():
            async with self.block_lock:
                await self._run(row, [block], refresh_call_id=call_id)

        task = asyncio.create_task(run_refresh(), name="asset-observation-refresh")
        self._track_task(row, call_id, task)
        log.info("asset_observation_block_refresh_started", block=block)
        return self.public_observation(row)

    def _reserve_load_key(self, row: dict, block: str, digest: str, signature: str) -> None:
        """Persist successful cache/coalescence admission without altering its snapshot/task."""
        had_keys = "refresh_keys" in row
        keys = row.setdefault("refresh_keys", {})
        keys[digest] = {"block": block, "load_signature": signature}
        try:
            self.store.save()
        except Exception as exc:
            keys.pop(digest, None)
            if not had_keys:
                row.pop("refresh_keys", None)
            log.error("asset_block_load_key_save_failed", error_type=type(exc).__name__)
            raise StoreError(
                "加载标识保存失败，原任务与快照保持不变", "asset_observation_save_failed", 503
            ) from exc

    async def load_block(self, observation_id: str, block: str, body, idempotency_key: str) -> dict:
        """Admit a missing/stale block without mutating another frozen snapshot."""
        if self.closed:
            raise StoreError("资产区块加载已关闭", "asset_workspace_closed", 503)
        enforce_observation_block(block)
        row = _uuid_record(self.store.data["asset_observations"], observation_id, "资产观察")
        if block not in BLOCK_QUERIES or block in {"news", "announcements"}:
            raise AssetWorkspaceError("区块不支持按需读取")
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", idempotency_key):
            raise AssetWorkspaceError("Idempotency-Key 格式非法")
        if body.start_date is not None and block not in {"history", "activity", "margin"}:
            raise AssetWorkspaceError("该区块不支持日期区间")
        state = row["blocks"].get(block)
        digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
        signature = hashlib.sha256(
            json.dumps({"block": block, **body.model_dump()}, sort_keys=True).encode()
        ).hexdigest()
        prior = row.get("refresh_keys", {}).get(digest)
        if prior:
            if prior.get("block") != block or prior.get("load_signature") != signature:
                raise AssetWorkspaceError("同一加载标识不能改变参数", 409)
            return self.public_observation(row)
        if block == "history":
            canonical = isinstance((state or {}).get("dataset"), dict) and state["dataset"].get(
                "asset_history"
            )
            if (
                self.history_jobs.active(observation_id)
                or canonical
                and (body.refresh or body.source is not None or body.start_date is not None)
            ):
                raise AssetWorkspaceError("规范历史请使用历史任务加载，不能覆盖冻结历史", 409)
            if canonical:
                self._reserve_load_key(row, block, digest, signature)
                return self.public_observation(row)
        if state and state.get("status") == "loading":
            source_conflict = body.source is not None and body.source != self._source(row, block)
            range_conflict = body.start_date is not None and self._requested_range(row, block) != {
                "start_date": body.start_date,
                "end_date": body.end_date,
            }
            if source_conflict or range_conflict:
                log.warning("asset_block_load_conflict", block=block)
                raise AssetWorkspaceError("同一区块正在以其他来源或区间读取，请等待原任务", 409)
            self._reserve_load_key(row, block, digest, signature)
            return self.public_observation(row)
        same_range = body.start_date is None or row["request"].get("section_ranges", {}).get(
            block
        ) == {"start_date": body.start_date, "end_date": body.end_date}
        same_source = body.source is None or body.source == self._source(row, block)
        loaded_at = (state or {}).get("loaded_at", 0)
        if (
            state
            and not body.refresh
            and same_source
            and same_range
            and state.get("status") in {"complete", "partial", "empty"}
            and type(loaded_at) in {int, float}
            and 0 <= time.time() - loaded_at < 900
        ):
            self._reserve_load_key(row, block, digest, signature)
            return self.public_observation(row)
        missing = state is None
        previous_block = dict(state) if state is not None else None
        previous_status, previous_updated_at = row["status"], row["updated_at"]
        request = row["request"]
        absent = object()
        had_sources = "section_sources" in request
        sources = request.setdefault("section_sources", {})
        previous_source = sources.get(block, absent)
        had_ranges = "section_ranges" in request
        ranges = request.get("section_ranges", {})
        previous_range = ranges.get(block, absent)
        had_keys = "refresh_keys" in row
        keys = row.setdefault("refresh_keys", {})
        if body.source is not None:
            sources[block] = body.source
        elif missing and block not in sources:
            history_end = (
                body.end_date
                or request.get("section_ranges", {}).get(block, request).get("end_date")
                or ""
            )
            if (
                block == "history"
                and row["asset_type"] == "stock"
                and not re.fullmatch(r"(?:[0-9]{6}\.BJ|BJ[0-9]{6})", row["asset"])
                and request.get("frequency", "daily") == "daily"
                and request.get("adjustment", "qfq") == "none"
                and history_end < datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
            ):
                sources[block] = row["source"]
            else:
                sources[block] = "tinysoft" if block in {"overview", "history"} else "auto"
        if body.start_date is not None:
            request["section_ranges"] = ranges
            ranges[block] = {
                "start_date": body.start_date,
                "end_date": body.end_date,
            }
        elif (
            block in {"activity", "margin"}
            and block not in ranges
            and (missing or not request.get("start_date") or not request.get("end_date"))
        ):
            request["section_ranges"] = ranges
            ranges[block] = _recent_range(request.get("end_date"))
        call_id = f"asset:{observation_id}:{block}:{uuid4()}"
        keys[digest] = {
            "block": block,
            "call_id": call_id,
            "load_signature": signature,
        }
        row["blocks"].setdefault(block, {"dataset": None}).update(
            status="loading", failure_code=None
        )
        row.update(status="running", updated_at=time.time())
        try:
            self.store.save()
        except Exception as exc:
            # Another block may be awaiting its provider with a reference into
            # this row. Undo only this admission, preserving all shared objects.
            if missing:
                row["blocks"].pop(block, None)
            else:
                state.clear()
                state.update(previous_block)
            if previous_source is absent:
                sources.pop(block, None)
            else:
                sources[block] = previous_source
            if not had_sources:
                request.pop("section_sources", None)
            if previous_range is absent:
                ranges.pop(block, None)
            else:
                ranges[block] = previous_range
            if not had_ranges:
                request.pop("section_ranges", None)
            keys.pop(digest, None)
            if not had_keys:
                row.pop("refresh_keys", None)
            row.update(status=previous_status, updated_at=previous_updated_at)
            log.error("asset_block_load_admission_failed", error_type=type(exc).__name__)
            raise StoreError(
                "区块加载受理保存失败，未启动取数", "asset_observation_save_failed", 503
            ) from exc

        async def run():
            async with self.block_lock:
                await self._run(row, [block], refresh_call_id=call_id)

        task = asyncio.create_task(run(), name=f"asset-block-load-{block}")
        self._track_task(row, call_id, task)
        log.info("asset_block_load_started", block=block)
        return self.public_observation(row)

    def _parameters(self, row: dict, block: str) -> dict[str, Any]:
        request = row["request"]
        interval = request.get("section_ranges", {}).get(block, request)
        asset = row["asset"]
        if block == "overview":
            return {"assets": [asset], "asset_type": row["asset_type"]}
        if block == "valuation":
            return {
                "assets": [asset],
                "asset_type": row["asset_type"],
                "fields": list(VALUATION_FIELDS),
            }
        if block == "history":
            return {
                "asset": asset,
                "asset_type": row["asset_type"],
                "start_date": interval.get("start_date"),
                "end_date": interval.get("end_date"),
                "frequency": request.get("frequency", "daily"),
                "adjustment": request.get("adjustment", "qfq"),
            }
        if block == "financials":
            return {"asset": asset, "statements": ["indicators"], "periods": []}
        if block == "holders":
            return {"asset": asset, "dataset": "holder_data", "end_date": request.get("end_date")}
        if block == "events":
            return {"asset": asset, "dataset": "events", **_recent_range(request.get("end_date"))}
        if block in {"industry", "holder_details"}:
            return {"asset": asset, "dataset": block, "end_date": request.get("end_date")}
        if block in {"activity", "margin"}:
            return {
                "asset": asset,
                "dataset": "margin_trading" if block == "margin" else "fund_flow",
                "start_date": interval.get("start_date"),
                "end_date": interval.get("end_date"),
            }
        if block == "announcements":
            return {
                "asset": asset,
                "start_date": request.get("start_date"),
                "end_date": request.get("end_date"),
            }
        if block == "news":
            return {"query": asset, "limit": 30}
        return {"query": asset, "document_type": "all", "limit": 30}

    def _source(self, row: dict, block: str) -> str:
        return row["request"].get("section_sources", {}).get(block, row["source"])

    def _requested_range(self, row: dict, block: str) -> dict[str, Any]:
        return {
            key: value
            for key, value in self._parameters(row, block).items()
            if key in {"start_date", "end_date"} and value is not None
        }

    async def _run_block(
        self, row: dict, block: str, *, refresh_call_id: str | None = None
    ) -> None:
        state = row["blocks"][block]
        try:
            parameters = {
                key: value
                for key, value in self._parameters(row, block).items()
                if value is not None
            }
            state["requested_range"] = {
                key: value for key, value in parameters.items() if key in {"start_date", "end_date"}
            }
            source = self._source(row, block)
            refresh = refresh_call_id is not None
            asset = row["asset"]
            if (
                block == "overview"
                and row["asset_type"] == "stock"
                and re.fullmatch(r"(?:6[0-9]{5}\.SH|(?:00|30)[0-9]{4}\.SZ)", asset)
            ):
                query = stock_quote_query([asset], source=source, refresh=refresh)
                log.info("asset_quote_business_contract_selected")
            elif (
                block == "history"
                and parameters.get("asset_type") == "stock"
                and not re.fullmatch(r"(?:[0-9]{6}\.BJ|BJ[0-9]{6})", parameters["asset"])
                and parameters.get("frequency") == "daily"
                and parameters.get("adjustment") == "none"
                and parameters.get("end_date", "")
                < datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
            ):
                query = stock_kline_query(
                    cn_stock_identity(
                        re.sub(r"^(SH|SZ)([0-9]{6})$", r"\2.\1", parameters["asset"])
                    ),
                    parameters["start_date"],
                    parameters["end_date"],
                    source=source,
                    refresh=refresh,
                )
                log.info("asset_history_business_contract_selected")
            else:
                query = BusinessQuery(
                    capability=BLOCK_QUERIES[block],
                    source=source,
                    parameters=parameters,
                    refresh=refresh,
                )
            result = await self.service.datahub.query(
                row["session_id"],
                refresh_call_id or f"asset:{row['id']}:{block}",
                query,
            )
            provider_status = result.get("status")
            status = {
                "complete": "complete",
                "snapshot": "complete",
                "empty": "empty",
                "partial": "partial",
                "failed": "unavailable",
                "unavailable": "unavailable",
                "stale": "unavailable",
            }.get(provider_status, "error")
            failure = None
            if status in {"unavailable", "error"}:
                limitations = result.get("limitations", [])
                failure = _failure_code(
                    result.get("failure_code"),
                    "data_unavailable" if status == "unavailable" else "unexpected_provider_status",
                )
                if limitations:
                    failure = next(
                        (
                            _failure_code(value, "")
                            for value in limitations
                            if _failure_code(value, "")
                        ),
                        failure,
                    )
            state.update(
                status=status,
                dataset=(
                    state["dataset"]
                    if refresh_call_id and failure and state.get("dataset")
                    else _public_dataset(result)
                ),
                sample=result.get("sample", []),
                failure_code=failure,
            )
            if status in {"complete", "partial", "empty"}:
                state["loaded_at"] = time.time()
            if block == "overview" and status == "complete" and result.get("sample"):
                observation = {
                    "status": provider_status,
                    "as_of": result.get("as_of"),
                    **result["sample"][0],
                }
                self.evaluate_alerts(row["asset"], observation)
        except asyncio.CancelledError:
            state.update(status="unavailable", failure_code="cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - failures must settle this block independently.
            state.update(
                status="error",
                failure_code=_failure_code(getattr(exc, "code", None), "query_failed"),
            )
            log.warning(
                "asset_observation_block_failed",
                block=block,
                error_type=type(exc).__name__,
            )

    async def _run(
        self, row: dict, blocks: list[str] | None = None, *, refresh_call_id: str | None = None
    ) -> None:
        try:
            selected = list(row["blocks"]) if blocks is None else blocks
            if any(
                self._source(row, block) in {"auto", "wind", "tinysoft", "akshare"}
                for block in selected
            ):
                for block in selected:
                    await self._run_block(row, block, refresh_call_id=refresh_call_id)
            else:
                await asyncio.gather(
                    *(
                        self._run_block(row, block, refresh_call_id=refresh_call_id)
                        for block in selected
                    )
                )
            row["status"] = _observation_status(row)
            row["updated_at"] = time.time()
            self.store.save()
            self.service.notify()
            log.info("asset_observation_completed", status=row["status"])
        except asyncio.CancelledError:
            self._mark_cancelled(row)
            raise

    def observation(self, observation_id: str) -> dict:
        row = _uuid_record(self.store.data["asset_observations"], observation_id, "资产观察")
        return self.public_observation(row)

    def list_observations(self) -> list[dict]:
        rows = [
            self.public_observation(row) for row in self.store.data["asset_observations"].values()
        ]
        return sorted(rows, key=lambda row: row["updated_at"], reverse=True)

    def create_watchlist(self, name: str, polling_minutes: int | None) -> dict:
        with self.watchlist_lock:
            existing_orders = [
                entry["order"]
                for entry in self.store.data["watchlists"].values()
                if isinstance(entry.get("order"), int)
            ]
            row: dict[str, Any] = {
                "id": str(uuid4()),
                "name": name.strip(),
                "polling_minutes": polling_minutes,
                "items": [],
                "created_at": time.time(),
                "updated_at": time.time(),
            }
            if existing_orders:
                row["order"] = max(existing_orders) + 1
            self.store.data["watchlists"][row["id"]] = row
            try:
                self.store.save()
            except Exception:
                self.store.data["watchlists"].pop(row["id"], None)
                log.error("asset_watchlist_create_failed")
                raise
            return row

    def delete_watchlist(self, watchlist_id: str) -> dict:
        with self.watchlist_lock:
            original = _uuid_record(self.store.data["watchlists"], watchlist_id, "自选列表")
            self.store.data["watchlists"].pop(watchlist_id, None)
            try:
                self.store.save()
            except Exception:
                self.store.data["watchlists"][watchlist_id] = original
                log.error("asset_watchlist_delete_failed")
                raise
            log.info("asset_watchlist_deleted", watchlist_id=watchlist_id)
            return {"deleted": True, "id": watchlist_id}

    def rename_watchlist(self, watchlist_id: str, name: str) -> dict:
        with self.watchlist_lock:
            original = _uuid_record(self.store.data["watchlists"], watchlist_id, "自选列表")
            clean = name.strip()
            if not clean:
                raise AssetWorkspaceError("自选板块名称不能为空")
            watchlist = copy.deepcopy(original)
            watchlist["name"] = clean
            self.store.data["watchlists"][watchlist_id] = watchlist
            try:
                self.store.save()
            except Exception:
                self.store.data["watchlists"][watchlist_id] = original
                log.error("asset_watchlist_rename_failed")
                raise
            log.info("asset_watchlist_renamed", watchlist_id=watchlist_id)
            return watchlist

    def add_watchlist_item(self, watchlist_id: str, item: dict) -> dict:
        with self.watchlist_lock:
            original = _uuid_record(self.store.data["watchlists"], watchlist_id, "自选列表")
            asset = _watchlist_asset(item)
            canonical = _watchlist_hk_symbol(asset, item.get("asset_type"))
            keys = {_watchlist_asset(entry) for entry in original["items"]}
            if asset in keys or (
                canonical
                and (canonical in keys or canonical in _watchlist_hk_aliases(original["items"]))
            ):
                raise AssetWorkspaceError("资产已在自选列表中", 409)
            watchlist = copy.deepcopy(original)
            row = {
                "id": str(uuid4()),
                **item,
                "asset": canonical or asset,
                "created_at": time.time(),
            }
            watchlist["items"].append(row)
            watchlist["updated_at"] = time.time()
            self.store.data["watchlists"][watchlist_id] = watchlist
            try:
                self.store.save()
            except Exception:
                self.store.data["watchlists"][watchlist_id] = original
                log.error("asset_watchlist_write_failed")
                raise
            return row

    def delete_watchlist_item(self, watchlist_id: str, asset: str) -> dict:
        with self.watchlist_lock:
            original = _uuid_record(self.store.data["watchlists"], watchlist_id, "自选列表")
            keys = {_watchlist_asset(entry) for entry in original["items"]}
            target = _watchlist_target(asset, keys, _watchlist_hk_aliases(original["items"]))
            if not target or target not in keys:
                raise AssetWorkspaceError("自选列表中未找到该资产", 404)
            watchlist = copy.deepcopy(original)
            watchlist["items"] = [
                entry for entry in watchlist["items"] if _watchlist_asset(entry) != target
            ]
            watchlist["updated_at"] = time.time()
            self.store.data["watchlists"][watchlist_id] = watchlist
            try:
                self.store.save()
            except Exception:
                self.store.data["watchlists"][watchlist_id] = original
                log.error("asset_watchlist_item_delete_failed")
                raise
            log.info("asset_watchlist_item_deleted", watchlist_id=watchlist_id, asset=target)
            return {"deleted": True, "watchlist_id": watchlist_id, "asset": target}

    def reorder_watchlists(self, watchlist_ids: list[str]) -> dict:
        with self.watchlist_lock:
            watchlists = self.store.data["watchlists"]
            before = copy.deepcopy(watchlists)
            ordered_ids: list[str] = []
            seen: set[str] = set()
            for raw_id in watchlist_ids:
                wid = str(raw_id or "").strip()
                if wid and wid in watchlists and wid not in seen:
                    ordered_ids.append(wid)
                    seen.add(wid)
            remaining = [row for wid, row in watchlists.items() if wid not in seen]
            remaining.sort(
                key=lambda row: (
                    row.get("order") is None,
                    row.get("order", 0) if isinstance(row.get("order"), int) else 0,
                    -row["updated_at"],
                )
            )
            ordered_ids.extend(row["id"] for row in remaining)
            for idx, wid in enumerate(ordered_ids):
                watchlists[wid]["order"] = idx
            try:
                self.store.save()
            except Exception:
                self.store.data["watchlists"] = before
                log.error("asset_watchlists_reorder_failed")
                raise
            log.info("asset_watchlists_reordered", count=len(ordered_ids))
            return {"reordered": True, "watchlist_ids": ordered_ids}

    def reorder_watchlist_items(self, watchlist_id: str, assets: list[str]) -> dict:
        with self.watchlist_lock:
            original = _uuid_record(self.store.data["watchlists"], watchlist_id, "自选列表")
            watchlist = copy.deepcopy(original)
            by_asset: dict[str, list[dict]] = {}
            for entry in watchlist["items"]:
                key = _watchlist_asset(entry)
                by_asset.setdefault(key, []).append(entry)
            reordered: list[dict] = []
            used: set[str] = set()
            keys = set(by_asset)
            aliases = _watchlist_hk_aliases(watchlist["items"])
            for raw_asset in assets:
                key = _watchlist_target(str(raw_asset or ""), keys, aliases)
                if key and key in by_asset and key not in used:
                    reordered.extend(by_asset[key])
                    used.add(key)
            for entry in watchlist["items"]:
                key = _watchlist_asset(entry)
                if key not in used:
                    reordered.append(entry)
            watchlist["items"] = reordered
            self.store.data["watchlists"][watchlist_id] = watchlist
            try:
                self.store.save()
            except Exception:
                self.store.data["watchlists"][watchlist_id] = original
                log.error("asset_watchlist_items_reorder_failed")
                raise
            log.info(
                "asset_watchlist_items_reordered",
                watchlist_id=watchlist_id,
                count=len(reordered),
            )
            return {
                "reordered": True,
                "watchlist_id": watchlist_id,
                "assets": [entry["asset"] for entry in reordered],
            }

    def preview_watchlist_import(self, watchlist_id: str, body: dict) -> dict:
        with self.watchlist_lock:
            return self.watchlist_imports.preview(watchlist_id, cast("PreviewRequest", body))

    def confirm_watchlist_import(
        self, watchlist_id: str, import_id: str, body: dict, key: str
    ) -> ImportReceipt:
        with self.watchlist_lock:
            return self.watchlist_imports.confirm(
                watchlist_id, import_id, cast("ConfirmRequest", body), key
            )

    def create_note(self, asset: str, text: str, *, scope: str | None = None) -> dict:
        row = {
            "id": str(uuid4()),
            "asset": asset.upper(),
            "text": text.strip(),
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        with self.store.write_lock:
            return self._save_note(row, scope)

    def patch_note(self, note_id: str, text: str | None, *, scope: str | None = None) -> dict:
        with self.store.write_lock:
            row = dict(_uuid_record(self.store.data["asset_notes"], note_id, "观察笔记"))
            if text is not None:
                row["text"] = text.strip()
            row["updated_at"] = time.time()
            return self._save_note(row, scope)

    def _save_note(self, row: dict, scope: str | None) -> dict:
        if scope is not None:
            if scope not in ("issuer", "security", "fund"):
                raise AssetWorkspaceError("笔记范围无效")
            row["scope"] = scope
        notes = self.store.data["asset_notes"]
        key = row["id"]
        previous = notes.get(key)
        notes[key] = row
        try:
            self.store.save()
        except Exception:
            if previous is None:
                del notes[key]
            else:
                notes[key] = previous
            log.error("asset_note_save_failed")
            raise
        return row

    def create_alert(self, data: dict) -> dict:
        row = {
            "id": str(uuid4()),
            **data,
            "asset": data["asset"].upper(),
            "enabled": True,
            "condition_active": False,
            "last_triggered_at": None,
            "last_evaluated_at": None,
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        self.store.data["asset_alerts"][row["id"]] = row
        self.store.save()
        return row

    def patch_alert(self, alert_id: str, changes: dict) -> dict:
        row = _uuid_record(self.store.data["asset_alerts"], alert_id, "提醒规则")
        row.update({key: value for key, value in changes.items() if value is not None})
        row["updated_at"] = time.time()
        self.store.save()
        return row

    def evaluate_alerts(self, asset: str, observation: dict) -> list[dict]:
        if observation.get("status") in {"stale", "unavailable", "failed", "partial", "empty"}:
            return []
        operations = {"gt": operator.gt, "gte": operator.ge, "lt": operator.lt, "lte": operator.le}
        now = time.time()
        created = []
        changed = False
        for alert in self.store.data["asset_alerts"].values():
            if not alert.get("enabled") or alert["asset"] != asset.upper():
                continue
            value = observation.get(alert["field"])
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            matched = operations[alert["operator"]](float(value), float(alert["threshold"]))
            alert["last_evaluated_at"] = now
            changed = True
            if not matched:
                alert["condition_active"] = False
                continue
            if alert.get("condition_active"):
                continue
            previous = alert.get("last_triggered_at")
            if previous and now - previous < alert["cooldown_minutes"] * 60:
                alert["condition_active"] = True
                continue
            alert.update(condition_active=True, last_triggered_at=now)
            notification = {
                "id": str(uuid4()),
                "alert_id": alert["id"],
                "asset": alert["asset"],
                "field": alert["field"],
                "value": value,
                "threshold": alert["threshold"],
                "as_of": observation.get("as_of"),
                "created_at": now,
                "read": False,
            }
            self.store.data["asset_notifications"][notification["id"]] = notification
            created.append(notification)
        if changed:
            self.store.save()
        return created

    async def close(self) -> None:
        self.closed = True
        await self.directory.close()
        await self.history_jobs.close()
        await self.intraday.close()
        await self.minute_k.close()
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.tasks.clear()
