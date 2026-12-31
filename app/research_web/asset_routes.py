"""Asset workspace HTTP contracts."""

from __future__ import annotations

import asyncio
import re
import sqlite3
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.observability import get_logger

from .asset_directory import pinyin_abbr
from .schemas_responses import AssetObservation, AssetObservationList, ErrorEnvelope

log = get_logger(__name__)
router = APIRouter(prefix="/api/research")

_BOOTSTRAP_SYMBOL_RE = re.compile(r"^[A-Za-z0-9._-]{2,32}$")
_BOOTSTRAP_ALLOWED_FIELDS: tuple[str, ...] = ("bars", "pit", "watchlist")

AssetType = Literal["stock", "etf", "index", "fund", "theme"]
WatchlistAssetType = Literal[
    "stock", "etf", "index", "fund", "theme", "bond", "futures", "commodity"
]
AssetBlock = Literal[
    "overview",
    "history",
    "valuation",
    "financials",
    "activity",
    "margin",
    "holders",
    "announcements",
    "news",
    "research",
    "industry",
    "holder_details",
    "events",
]
SourceId = Annotated[str, Field(pattern=r"^[a-z0-9_]+$")]
RangeBlock = Literal["history", "activity", "margin"]


class SectionRange(BaseModel):
    """An explicit, complete calendar interval; provider limits still apply."""

    model_config = ConfigDict(extra="forbid")

    start_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    end_date: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

    @model_validator(mode="after")
    def validate_interval(self) -> SectionRange:
        start = date.fromisoformat(self.start_date)
        end = date.fromisoformat(self.end_date)
        if start > end:
            raise ValueError("start_date must not follow end_date")
        return self


def _default_sections() -> list[AssetBlock]:
    return ["overview", "history", "financials", "activity"]


class ObservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    asset: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    asset_type: AssetType
    source: SourceId = "auto"
    section_sources: dict[AssetBlock, SourceId] = Field(default_factory=dict)
    section_ranges: dict[RangeBlock, SectionRange] = Field(default_factory=dict)
    sections: list[AssetBlock] = Field(
        default_factory=_default_sections,
        min_length=1,
        max_length=13,
    )
    start_date: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    end_date: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    frequency: Literal["daily", "weekly", "monthly"] = "daily"
    adjustment: Literal["none", "qfq", "hfq"] = "qfq"


class HistoryJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["recent", "older", "all"]
    adjustment: Literal["none", "qfq", "hfq"]
    source: Literal["auto", "tinysoft", "wind", "akshare", "baostock"] = "tinysoft"
    include_chip_inputs: bool = Field(default=False, strict=True)
    as_of: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    retry_of: str | None = Field(
        default=None, pattern=r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$"
    )

    @model_validator(mode="after")
    def valid_cutoff(self):
        if self.include_chip_inputs and self.source != "tinysoft":
            raise ValueError("verified chip turnover inputs currently require explicit Tinysoft")
        if self.source != "tinysoft" and (self.scope != "recent" or self.adjustment != "none"):
            raise ValueError("non-Tinysoft history requires recent unadjusted daily bars")
        if self.as_of is not None:
            date.fromisoformat(self.as_of)
            if self.scope == "older":
                raise ValueError("older history retains the existing adjustment anchor")
        return self


class BlockLoadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: SourceId | None = None
    refresh: bool = False
    start_date: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    end_date: str | None = Field(default=None, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")

    @model_validator(mode="after")
    def complete_interval(self):
        if self.start_date is not None or self.end_date is not None:
            if self.start_date is None or self.end_date is None:
                raise ValueError("区间必须同时提供开始和结束日期")
            SectionRange(start_date=self.start_date, end_date=self.end_date)
        return self


class ChartPreferencesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    panels: list[str] = Field(max_length=15)
    chip_settings: dict | None = None
    favorites: list[str] | None = Field(default=None, max_length=15)
    indicator_settings: dict | None = None

    @model_validator(mode="after")
    def unique_panels(self):
        from .asset_indicator_preferences import (
            normalize_indicator_settings,
            validate_indicator_ids,
        )

        self.panels = validate_indicator_ids(self.panels)
        if self.favorites is not None:
            self.favorites = validate_indicator_ids(self.favorites, name="favorites")
        if self.indicator_settings is not None:
            self.indicator_settings = normalize_indicator_settings(self.indicator_settings)
        if self.chip_settings is not None:
            from .asset_chip_inputs import normalize_chip_settings

            self.chip_settings = normalize_chip_settings(self.chip_settings)
        if len(set(self.panels)) != len(self.panels):
            raise ValueError("panels must be unique")
        return self


class WatchlistCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    polling_minutes: Literal[5, 15, 60] | None = None


class WatchlistItem(BaseModel):
    asset: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    asset_type: WatchlistAssetType
    name: str = Field(min_length=1, max_length=120)


class WatchlistReorder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    watchlist_ids: list[str] = Field(min_length=1, max_length=200)


class WatchlistRename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)


class WatchlistItemsReorder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    assets: list[str] = Field(min_length=1, max_length=2000)


class WatchlistImportPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1]
    file_base64: str = Field(max_length=1398104)
    file_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    selections: dict[str, str] = Field(default_factory=dict, max_length=1000)
    skipped_rows: list[int] = Field(default_factory=list, max_length=1000)

    @field_validator("schema_version", mode="before")
    @classmethod
    def exact_version(cls, value):
        if type(value) is not int:
            raise ValueError("schema_version must be integer 1")
        return value


class WatchlistImportConfirm(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: Literal[1]
    preview_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirmed: Literal[True]

    @field_validator("schema_version", "confirmed", mode="before")
    @classmethod
    def exact_literals(cls, value, info):
        expected = int if info.field_name == "schema_version" else bool
        if type(value) is not expected:
            raise ValueError("literal type is invalid")
        return value


NoteScope = Literal["issuer", "security", "fund"]


class NoteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: NoteScope | None = None
    asset: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    text: str = Field(min_length=1, max_length=10000)


class NotePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str | None = Field(default=None, min_length=1, max_length=10000)
    scope: NoteScope | None = None

    @model_validator(mode="after")
    def require_change(self):
        if self.text is None and self.scope is None:
            raise ValueError("missing_note_change")
        return self


class AlertCreate(BaseModel):
    asset: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    field: Literal["price", "change_pct", "volume"]
    operator: Literal["gt", "gte", "lt", "lte"]
    threshold: float
    cooldown_minutes: int = Field(default=60, ge=5, le=10080, strict=True)


class AlertPatch(BaseModel):
    enabled: bool | None = None
    threshold: float | None = None
    cooldown_minutes: int | None = Field(default=None, ge=5, le=10080, strict=True)


@router.post(
    "/assets/observations",
    status_code=202,
    responses={
        202: {"model": AssetObservation, "description": "已受理；区块按需加载"},
        400: {
            "model": ErrorEnvelope,
            "description": "Idempotency-Key 格式非法或受理保存失败，未启动取数",
        },
        422: {"model": ErrorEnvelope, "description": "请求体校验失败"},
    },
)
async def create_observation(
    body: ObservationRequest,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    return await request.app.state.research.asset_workspace.create_observation(
        body, idempotency_key
    )


@router.get("/assets/search")
async def search_assets(
    request: Request,
    q: str = Query(default="", max_length=120),
    limit: int = Query(default=20, ge=1, le=50),
    market: Literal["ALL", "CN", "HK", "US"] = "ALL",
    asset_type: Literal["all", "stock", "index"] = "all",
):
    directory = request.app.state.research.asset_workspace.directory
    try:
        if market == "ALL" and asset_type == "all":
            return directory.search(q, limit)
        return directory.search(q, limit, market=market, asset_type=asset_type)
    except ValueError as exc:
        if str(exc) not in {"asset_search_market_conflict", "asset_search_type_conflict"}:
            raise
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/assets/observations", responses={200: {"model": AssetObservationList}})
async def list_observations(request: Request):
    return {"items": request.app.state.research.asset_workspace.list_observations()}


@router.get(
    "/assets/observations/{observation_id}",
    responses={
        200: {"model": AssetObservation},
        400: {"model": ErrorEnvelope, "description": "观察不存在、ID 非法或不属于当前账号"},
    },
)
async def observation(observation_id: str, request: Request):
    return request.app.state.research.asset_workspace.observation(observation_id)


class IntradayRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    refresh: bool = Field(default=False, strict=True)


class MinuteKRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cycle: Literal["1m", "5m", "15m", "30m", "60m", "120m"]
    adjustment: Literal["none", "qfq", "hfq"] = "none"
    refresh: bool = Field(default=False, strict=True)


@router.post("/assets/observations/{observation_id}/minute-bars")
async def minute_bars(observation_id: str, body: MinuteKRequest, request: Request):
    from .datahub.providers import ProviderError
    from .store import StoreError

    try:
        return await request.app.state.research.asset_workspace.minute_k.load(
            observation_id, body.cycle, body.adjustment, body.refresh
        )
    except (ValueError, ProviderError) as exc:
        code = str(exc)
        if not code.startswith("minute_") or len(code) > 64:
            code = "minute_data_invalid"
        raise StoreError("分钟K数据或复权口径校验未通过，原图与快照已保留。", code, 422) from exc


@router.post("/assets/observations/{observation_id}/intraday")
async def intraday(observation_id: str, body: IntradayRequest, request: Request):
    from .datahub.providers import ProviderError
    from .store import StoreError

    try:
        return await request.app.state.research.asset_workspace.intraday.load(
            observation_id, refresh=body.refresh
        )
    except (ValueError, ProviderError) as exc:
        # Only stable, bounded validation codes are exposed; no provider text.
        code = str(exc)
        if not code.startswith("intraday_") or len(code) > 64:
            code = "intraday_data_invalid"
        message = {
            "intraday_source_incomplete": "分钟来源未完整返回，请重试或检查来源权限。",
            "intraday_units_unverified": "分钟数据单位尚未核实，暂不绘制。",
            "intraday_field_definition_changed": "厂商分钟字段定义已变化，须重新核验。",
            "intraday_vendor_permission_denied": "天软未授权此分钟数据，请检查数据权限。",
            "intraday_vendor_auth_failed": "天软认证失败，请检查现有连接配置。",
            "intraday_vendor_rate_limited": "天软请求频率受限，请稍后重试。",
            "intraday_vendor_unreachable": "天软暂时无法连接，请稍后重试。",
            "intraday_stock_required": "当前分时仅支持已核实的沪深股票。",
            "intraday_data_invalid": "分时数据校验未通过，请查看来源口径后重试。",
        }.get(code, "分时数据校验未通过，已保留原快照。")
        raise StoreError(message, code, 422) from exc


@router.post("/assets/observations/{observation_id}/history-jobs", status_code=202)
async def create_history_job(
    observation_id: str,
    body: HistoryJobRequest,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    return await request.app.state.research.asset_workspace.history_jobs.create(
        observation_id, body, idempotency_key
    )


@router.get("/assets/observations/{observation_id}/history-jobs")
async def list_history_jobs(observation_id: str, request: Request):
    return {"items": request.app.state.research.asset_workspace.history_jobs.list(observation_id)}


@router.get("/assets/observations/{observation_id}/history-jobs/{job_id}")
async def get_history_job(observation_id: str, job_id: str, request: Request):
    return request.app.state.research.asset_workspace.history_jobs.get(observation_id, job_id)


@router.post("/assets/observations/{observation_id}/history-jobs/{job_id}/cancel", status_code=202)
async def cancel_history_job(observation_id: str, job_id: str, request: Request):
    return await request.app.state.research.asset_workspace.history_jobs.cancel(
        observation_id, job_id
    )


@router.get("/assets/chart-preferences")
async def get_chart_preferences(request: Request):
    return request.app.state.research.asset_workspace.chart_preferences()


@router.put("/assets/chart-preferences")
async def put_chart_preferences(body: ChartPreferencesRequest, request: Request):
    return request.app.state.research.asset_workspace.set_chart_preferences(
        body.panels,
        body.chip_settings,
        favorites=body.favorites,
        indicator_settings=body.indicator_settings,
    )


@router.post("/assets/observations/{observation_id}/blocks/{block}/refresh", status_code=202)
async def refresh_observation_block(
    observation_id: str,
    block: AssetBlock,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    return await request.app.state.research.asset_workspace.refresh_block(
        observation_id, block, idempotency_key
    )


@router.post("/assets/observations/{observation_id}/blocks/{block}/load", status_code=202)
async def load_observation_block(
    observation_id: str,
    block: AssetBlock,
    body: BlockLoadRequest,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128),
):
    return await request.app.state.research.asset_workspace.load_block(
        observation_id, block, body, idempotency_key
    )


@router.get("/watchlists")
async def watchlists(request: Request):
    rows = list(request.app.state.research.store.data["watchlists"].values())
    rows.sort(
        key=lambda row: (
            row.get("order") is None,
            row.get("order", 0) if isinstance(row.get("order"), int) else 0,
            -row["updated_at"],
        )
    )
    # Derive search keys only for the response, never for the saved personal list.
    return {
        "items": [
            {
                **row,
                "items": [
                    {**item, "pinyin_abbr": pinyin_abbr(item.get("name") or "")}
                    for item in row["items"]
                ],
            }
            for row in rows
        ]
    }


@router.post("/watchlists", status_code=201)
async def create_watchlist(body: WatchlistCreate, request: Request):
    return request.app.state.research.asset_workspace.create_watchlist(
        body.name, body.polling_minutes
    )


@router.put("/watchlists/order")
async def reorder_watchlists(body: WatchlistReorder, request: Request):
    return request.app.state.research.asset_workspace.reorder_watchlists(body.watchlist_ids)


@router.patch("/watchlists/{watchlist_id}")
async def rename_watchlist(watchlist_id: str, body: WatchlistRename, request: Request):
    return request.app.state.research.asset_workspace.rename_watchlist(watchlist_id, body.name)


@router.delete("/watchlists/{watchlist_id}")
async def delete_watchlist(watchlist_id: str, request: Request):
    return request.app.state.research.asset_workspace.delete_watchlist(watchlist_id)


@router.post("/watchlists/{watchlist_id}/items", status_code=201)
async def add_watchlist_item(watchlist_id: str, body: WatchlistItem, request: Request):
    return request.app.state.research.asset_workspace.add_watchlist_item(
        watchlist_id, body.model_dump()
    )


@router.put("/watchlists/{watchlist_id}/items/order")
async def reorder_watchlist_items(watchlist_id: str, body: WatchlistItemsReorder, request: Request):
    return request.app.state.research.asset_workspace.reorder_watchlist_items(
        watchlist_id, body.assets
    )


@router.delete("/watchlists/{watchlist_id}/items/{asset}")
async def delete_watchlist_item(watchlist_id: str, asset: str, request: Request):
    return request.app.state.research.asset_workspace.delete_watchlist_item(watchlist_id, asset)


@router.post("/watchlists/{watchlist_id}/imports/preview")
async def preview_watchlist_import(
    watchlist_id: str, body: WatchlistImportPreview, request: Request
):
    return request.app.state.research.asset_workspace.preview_watchlist_import(
        watchlist_id, body.model_dump()
    )


@router.post("/watchlists/{watchlist_id}/imports/{import_id}/confirm")
async def confirm_watchlist_import(
    watchlist_id: str,
    import_id: str,
    body: WatchlistImportConfirm,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$"),
):
    return request.app.state.research.asset_workspace.confirm_watchlist_import(
        watchlist_id, import_id, body.model_dump(), idempotency_key
    )


@router.get("/asset-notes")
async def notes(request: Request):
    rows = list(request.app.state.research.store.data["asset_notes"].values())
    rows.sort(key=lambda row: row["updated_at"], reverse=True)
    return {"items": rows}


@router.post("/asset-notes", status_code=201)
async def create_note(body: NoteCreate, request: Request):
    return request.app.state.research.asset_workspace.create_note(
        body.asset, body.text, scope=body.scope
    )


@router.patch("/asset-notes/{note_id}")
async def patch_note(note_id: str, body: NotePatch, request: Request):
    return request.app.state.research.asset_workspace.patch_note(
        note_id, body.text, scope=body.scope
    )


@router.get("/asset-alerts")
async def alerts(request: Request):
    rows = list(request.app.state.research.store.data["asset_alerts"].values())
    rows.sort(key=lambda row: row["updated_at"], reverse=True)
    return {"items": rows}


@router.post("/asset-alerts", status_code=201)
async def create_alert(body: AlertCreate, request: Request):
    return request.app.state.research.asset_workspace.create_alert(body.model_dump())


@router.patch("/asset-alerts/{alert_id}")
async def patch_alert(alert_id: str, body: AlertPatch, request: Request):
    return request.app.state.research.asset_workspace.patch_alert(
        alert_id, body.model_dump(exclude_unset=True)
    )


@router.get("/asset-notifications")
async def notifications(request: Request):
    rows = list(request.app.state.research.store.data["asset_notifications"].values())
    rows.sort(key=lambda row: row["created_at"], reverse=True)
    return {"items": rows}


@router.get("/assets/pit-insights")
async def asset_pit_insights(
    request: Request,
    asset: str = Query(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9._-]+$"),
):
    """Read-only PIT empirical diagnosis, 7D resonance backfill, wiki Era slot & specialist routing."""
    from .capabilities.institute import resolve_specialist_committee
    from .mcp_facade.pit_research_bridge import pit_diagnose_stock

    try:
        payload = pit_diagnose_stock(asset)
    except ValueError as exc:
        return {"available": False, "found": False, "reason": str(exc)}
    if payload.get("available") and payload.get("found"):
        payload["specialist_committee"] = resolve_specialist_committee(
            sector=str(payload.get("sector") or ""),
            question=f"{payload.get('symbol', asset)} {payload.get('name', '')}",
        )
    research = getattr(request.app.state, "research", None)
    logic_svc = getattr(research, "logic", None)
    if logic_svc is not None:
        sym = str(payload.get("symbol") or asset)
        payload = logic_svc.enrich_pit_insights(sym, payload)
    return payload


def _normalize_bootstrap_symbol(raw_symbol: str) -> tuple[str, tuple[str, ...]]:
    """Validate and normalize a path symbol to canonical lake form plus lookup aliases."""
    cleaned = str(raw_symbol or "").strip().upper()
    if not cleaned or not _BOOTSTRAP_SYMBOL_RE.fullmatch(cleaned):
        raise HTTPException(status_code=422, detail="invalid_symbol")
    canonical = cleaned
    if "." not in cleaned and len(cleaned) == 6 and cleaned.isdigit():
        if cleaned.startswith(("60", "68", "90", "51", "56", "58")):
            canonical = f"{cleaned}.SH"
        elif cleaned.startswith(("00", "30", "20", "15", "16", "39")):
            canonical = f"{cleaned}.SZ"
        elif cleaned.startswith(("92", "8", "4")):
            canonical = f"{cleaned}.BJ"
    aliases: list[str] = [canonical]
    if cleaned != canonical:
        aliases.append(cleaned)
    if canonical.endswith(".SH") and canonical.startswith(("000", "93")):
        aliases.append(f"{canonical[:6]}.CSI")
    elif canonical.endswith(".CSI"):
        aliases.append(f"{canonical[:6]}.SH")
    elif canonical.endswith(".SZ") and canonical.startswith("399"):
        aliases.append(f"{canonical[:6]}.CNI")
    elif canonical.endswith(".CNI"):
        aliases.append(f"{canonical[:6]}.SZ")
    return canonical, tuple(dict.fromkeys(aliases))


def _parse_bootstrap_fields(fields: str | None) -> tuple[str, ...]:
    if fields is None or not fields.strip():
        return _BOOTSTRAP_ALLOWED_FIELDS
    selected: list[str] = []
    invalid: list[str] = []
    for raw in fields.split(","):
        tok = raw.strip().lower()
        if not tok:
            continue
        if tok not in _BOOTSTRAP_ALLOWED_FIELDS:
            invalid.append(tok)
        elif tok not in selected:
            selected.append(tok)
    if invalid:
        raise HTTPException(
            status_code=422,
            detail=f"invalid_bootstrap_fields:{','.join(invalid)}",
        )
    return tuple(selected) if selected else _BOOTSTRAP_ALLOWED_FIELDS


def _fetch_lake_bars_bootstrap(
    local_reader: Any,
    canonical: str,
    aliases: tuple[str, ...],
) -> dict[str, Any]:
    """Read latest bar, date coverage, and dim_assets metadata via RO SQLite PK index seeks."""
    get_lake_ro = getattr(local_reader, "_get_lake_ro", None) if local_reader is not None else None
    if not callable(get_lake_ro):
        return {
            "available": False,
            "found": False,
            "symbol": canonical,
            "asset_meta": None,
            "latest_bar": None,
            "coverage": None,
            "reason": "lake_unavailable",
        }
    try:
        conn = get_lake_ro()
    except Exception as exc:  # noqa: BLE001
        log.warning("asset_bootstrap_lake_open_failed", symbol=canonical, error=str(exc))
        conn = None
    if conn is None:
        return {
            "available": False,
            "found": False,
            "symbol": canonical,
            "asset_meta": None,
            "latest_bar": None,
            "coverage": None,
            "reason": "lake_unavailable",
        }

    try:
        asset_meta: dict[str, Any] | None = None
        for cand in aliases:
            meta_row = conn.execute(
                """
                SELECT symbol, code, name, asset_type, exchange, board_type, sector_sw1, list_date
                FROM dim_assets
                WHERE symbol = ?
                LIMIT 1
                """,
                (cand,),
            ).fetchone()
            if meta_row is not None:
                asset_meta = dict(meta_row)
                break

        latest_bar: dict[str, Any] | None = None
        coverage: dict[str, Any] | None = None
        matched_sym = canonical
        for cand in aliases:
            bar_row = conn.execute(
                """
                SELECT symbol, trade_date, asset_type, open, high, low, close, preclose,
                       volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm, source
                FROM bars_daily_raw
                WHERE symbol = ?
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (cand,),
            ).fetchone()
            if bar_row is not None:
                matched_sym = str(bar_row["symbol"])
                latest_bar = dict(bar_row)
                cov_row = conn.execute(
                    """
                    SELECT MIN(trade_date) AS start_date,
                           MAX(trade_date) AS end_date,
                           COUNT(*) AS bar_count
                    FROM bars_daily_raw
                    WHERE symbol = ?
                    """,
                    (cand,),
                ).fetchone()
                if cov_row is not None:
                    coverage = {
                        "start_date": cov_row["start_date"],
                        "end_date": cov_row["end_date"],
                        "bar_count": int(cov_row["bar_count"] or 0),
                    }
                break

        return {
            "available": True,
            "found": latest_bar is not None or asset_meta is not None,
            "symbol": matched_sym,
            "asset_meta": asset_meta,
            "latest_bar": latest_bar,
            "coverage": coverage,
        }
    except sqlite3.Error as exc:
        invalidate = getattr(local_reader, "_invalidate_lake_ro", None)
        if callable(invalidate):
            invalidate()
        log.warning("asset_bootstrap_bars_query_failed", symbol=canonical, error=str(exc))
        return {
            "available": False,
            "found": False,
            "symbol": canonical,
            "asset_meta": None,
            "latest_bar": None,
            "coverage": None,
            "reason": "lake_query_error",
        }


def _fetch_pit_bootstrap(research: Any, canonical: str) -> dict[str, Any]:
    from .capabilities.institute import resolve_specialist_committee
    from .mcp_facade.pit_research_bridge import pit_diagnose_stock

    try:
        payload = pit_diagnose_stock(canonical)
    except ValueError as exc:
        return {"available": False, "found": False, "reason": str(exc)}
    except Exception as exc:  # noqa: BLE001
        log.warning("asset_bootstrap_pit_failed", symbol=canonical, error=str(exc))
        return {"available": False, "found": False, "reason": "pit_query_error"}
    if payload.get("available") and payload.get("found"):
        payload["specialist_committee"] = resolve_specialist_committee(
            sector=str(payload.get("sector") or ""),
            question=f"{payload.get('symbol', canonical)} {payload.get('name', '')}",
        )
    logic_svc = getattr(research, "logic", None)
    if logic_svc is not None:
        sym = str(payload.get("symbol") or canonical)
        payload = logic_svc.enrich_pit_insights(sym, payload)
    return payload


def _fetch_watchlist_bootstrap(
    research: Any,
    canonical: str,
    aliases: tuple[str, ...],
) -> dict[str, Any]:
    store = getattr(research, "store", None)
    raw_watchlists = (getattr(store, "data", None) or {}).get("watchlists", {})
    if not isinstance(raw_watchlists, dict):
        return {"in_watchlist": False, "count": 0, "watchlists": []}

    match_keys = {a.upper() for a in aliases}
    if "." in canonical:
        bare = canonical.split(".", 1)[0]
        if len(bare) == 6 and bare.isdigit():
            match_keys.add(bare)

    rows = list(raw_watchlists.values())
    rows.sort(
        key=lambda row: (
            row.get("order") is None,
            row.get("order", 0) if isinstance(row.get("order"), int) else 0,
            -(row.get("updated_at") or 0),
        )
    )
    memberships: list[dict[str, Any]] = []
    for wl in rows:
        if not isinstance(wl, dict):
            continue
        for item in wl.get("items") or ():
            if not isinstance(item, dict):
                continue
            item_asset = str(item.get("asset") or "").strip().upper()
            if item_asset in match_keys:
                memberships.append(
                    {
                        "watchlist_id": str(wl.get("id") or wl.get("watchlist_id") or ""),
                        "name": str(wl.get("name") or ""),
                        "asset": str(item.get("asset") or ""),
                        "asset_type": str(item.get("asset_type") or ""),
                        "item_name": str(item.get("name") or ""),
                    }
                )
                break
    return {
        "in_watchlist": bool(memberships),
        "count": len(memberships),
        "watchlists": memberships,
    }


@router.get("/assets/{symbol}/bootstrap")
async def asset_bootstrap(
    symbol: str,
    request: Request,
    fields: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    """Read-only BFF aggregating local lake latest bar/coverage, PIT insights, and watchlist membership."""
    canonical, aliases = _normalize_bootstrap_symbol(symbol)
    selected_fields = _parse_bootstrap_fields(fields)
    research = getattr(request.app.state, "research", None)
    local_reader = getattr(research, "local_reader", None)

    result: dict[str, Any] = {
        "symbol": canonical,
        "requested_symbol": symbol,
        "fields": list(selected_fields),
    }

    async_tasks: dict[str, Any] = {}
    if "bars" in selected_fields:
        async_tasks["bars"] = asyncio.to_thread(
            _fetch_lake_bars_bootstrap, local_reader, canonical, aliases
        )
    if "pit" in selected_fields:
        async_tasks["pit"] = asyncio.to_thread(_fetch_pit_bootstrap, research, canonical)

    if async_tasks:
        keys = list(async_tasks.keys())
        values = await asyncio.gather(*(async_tasks[k] for k in keys))
        for k, v in zip(keys, values, strict=True):
            result[k] = v

    if "watchlist" in selected_fields:
        result["watchlist"] = _fetch_watchlist_bootstrap(research, canonical, aliases)

    return result
