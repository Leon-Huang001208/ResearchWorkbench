"""Read-only market collector status witness and portfolio decision routes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from starlette.responses import JSONResponse

from core.observability import get_logger

from .market_brief import push_market_brief, read_lake_anchors
from .market_portfolio import MAX_IMPORT_BYTES, PortfolioStore
from .market_service import MarketError

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/market", tags=["market"])


def _failure(exc: MarketError) -> JSONResponse:
    log.warning("market_request_rejected", code=exc.code)
    return JSONResponse(
        status_code=exc.status, content={"error": {"code": exc.code, "message": exc.message}}
    )


@router.get("")
async def overview(request: Request):
    market = request.app.state.research.market
    if hasattr(market, "witness_overview"):
        return market.witness_overview()
    data = market.overview()
    return {"inflight": data.get("inflight", []), "market_state": data.get("market_state")}


@router.get("/portfolios")
async def portfolios(request: Request):
    try:
        return request.app.state.research.market.portfolios()
    except MarketError as exc:
        return _failure(exc)


@router.get("/portfolios/readiness")
async def portfolio_readiness():
    return PortfolioStore.readiness()


async def _import_body(request: Request) -> dict:
    raw = bytearray()
    try:
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_IMPORT_BYTES:
                raise MarketError("market_portfolio_too_large", "持仓导入超过容量限制。", 413)
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise TypeError("invalid_body")
        return body
    except (ValueError, TypeError, RecursionError) as exc:
        raise MarketError("market_portfolio_invalid", "持仓请求格式无效。") from exc


@router.post("/portfolios/preview")
async def preview_portfolio(request: Request):
    try:
        market = request.app.state.research.market
        return PortfolioStore(market.root, now=market.now).preview(await _import_body(request))
    except MarketError as exc:
        return _failure(exc)


class MarketBriefPushRequest(BaseModel):
    """Request payload for post-market brief preview or delivery push."""

    model_config = ConfigDict(extra="forbid")

    dry_run: bool = Field(
        default=True,
        description="为 true 时仅返回格式化 Markdown 速报预览，不执行外发推送。",
    )
    channel_id: str | None = Field(
        default=None,
        max_length=128,
        description="可选投递渠道 ID；省略时默认选用首个已启用渠道。",
    )
    snapshot: dict[str, Any] | None = Field(
        default=None,
        description="前端传入的市场全景快照（全球指数、跨资产、广度、情绪、主力资金、PIT 土壤及脱敏持仓涨跌）。",
    )


def _require_user_action(x_research_user_action: str | None) -> None:
    if (x_research_user_action or "").strip() != "?1":
        raise HTTPException(status_code=403, detail="explicit_user_action_required")


@router.get("/lake-anchors")
async def lake_anchors(
    before_date: str | None = Query(
        default=None,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="可选截止交易日（YYYY-MM-DD），仅查询该日期之前最近一个交易日的 A 股成交额锚点。",
    ),
) -> dict[str, Any]:
    """Read-only local PIT lake anchors (prev A-share turnover, CN/US 10Y yields, southbound net flow & margin balance)."""
    return read_lake_anchors(before_date=before_date)


@router.post("/brief/push")
async def push_brief(
    payload: MarketBriefPushRequest,
    request: Request,
    x_research_user_action: str | None = Header(
        default=None,
        alias="X-Research-User-Action",
        description="显式用户确认动作请求头（必须为 '?1'），用于授权盘后速报预览与渠道推送。",
    ),
) -> dict[str, Any]:
    """Preview (dry_run=true) or dispatch (dry_run=false) a post-market Markdown brief."""
    _require_user_action(x_research_user_action)
    return await push_market_brief(
        request,
        dry_run=payload.dry_run,
        channel_id=payload.channel_id,
        snapshot=payload.snapshot,
    )


@router.post("/portfolios", status_code=201)
async def commit_portfolio(request: Request):
    try:
        body = await _import_body(request)
        if set(body) != {"confirmation_token"}:
            raise MarketError("market_portfolio_confirmation_invalid", "请使用预览确认标识。", 409)
        market = request.app.state.research.market
        return PortfolioStore(market.root, now=market.now).commit(body["confirmation_token"])
    except MarketError as exc:
        return _failure(exc)
