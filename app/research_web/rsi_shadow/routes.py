"""FastAPI router for Vibe-Trading Shadow Account & 30/90-Day Cash Calendar.

Matches `rsi_portfolio/routes.py` auth & privacy contract:
- Re-resolves signed-in principal on every request (`resolve_request_principal`) -> fail-closed 403.
- Sets `Cache-Control: private, no-store` on every response.
- Strict `owner` tenant scoping across all SQLite tables and queries.
- Enforces `live_execution_enabled: False` invariant (ZERO live broker execution authority).
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path as FsPath
from typing import Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .cash_calendar import build_cash_calendar
from .csv_importer import (
    LIVE_EXECUTION_ENABLED,
    ShadowAccountError,
    get_shadow_overview,
    import_broker_csv,
)
from .shadow_replay import compare_and_replay_shadow

router = APIRouter(prefix="/api/research/rsi-shadow", tags=["rsi-shadow"])
log = logging.getLogger(__name__)


# ── Built-in Reference Demo Dataset (explicitly labeled mode="reference_demo") ──


def _reference_demo_dataset() -> (
    tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, dict[str, float]]]
):
    """Deterministic transparent sample dataset for previewing without uploaded broker CSV."""
    price_path: dict[str, dict[str, float]] = {
        "2026-01-05": {"600519.SH": 1500.0, "300750.SZ": 210.0, "510300.SH": 3.90},
        "2026-01-06": {"600519.SH": 1518.0, "300750.SZ": 214.0, "510300.SH": 3.94},
        "2026-01-07": {"600519.SH": 1545.0, "300750.SZ": 205.0, "510300.SH": 3.98},
        "2026-01-08": {"600519.SH": 1560.0, "300750.SZ": 192.0, "510300.SH": 4.02},
        "2026-01-09": {"600519.SH": 1585.0, "300750.SZ": 186.0, "510300.SH": 4.05},
        "2026-01-12": {"600519.SH": 1610.0, "300750.SZ": 180.0, "510300.SH": 4.10},
        "2026-01-13": {"600519.SH": 1625.0, "300750.SZ": 184.0, "510300.SH": 4.12},
        "2026-01-14": {"600519.SH": 1640.0, "300750.SZ": 178.0, "510300.SH": 4.16},
    }
    simulation_signals: list[dict[str, Any]] = [
        {
            "trade_date": "2026-01-05",
            "symbol": "600519.SH",
            "name": "贵州茅台",
            "side": "buy",
            "qty": 100,
            "price": 1500.0,
            "fee": 45.0,
            "tax": 0.0,
        },
        {
            "trade_date": "2026-01-05",
            "symbol": "510300.SH",
            "name": "沪深300ETF",
            "side": "buy",
            "qty": 50000,
            "price": 3.90,
            "fee": 58.5,
            "tax": 0.0,
        },
        {
            "trade_date": "2026-01-06",
            "symbol": "300750.SZ",
            "name": "宁德时代",
            "side": "buy",
            "qty": 800,
            "price": 214.0,
            "fee": 51.36,
            "tax": 0.0,
        },
        {
            "trade_date": "2026-01-09",
            "symbol": "300750.SZ",
            "name": "宁德时代",
            "side": "sell",
            "qty": 800,
            "price": 186.0,
            "fee": 44.64,
            "tax": 74.4,
        },
    ]
    actual_fills: list[dict[str, Any]] = [
        # 2-day timing delay + higher fill price on 600519.SH
        {
            "trade_date": "2026-01-07",
            "symbol": "600519.SH",
            "name": "贵州茅台",
            "side": "buy",
            "qty": 100,
            "price": 1548.0,
            "fee": 46.44,
            "tax": 0.0,
        },
        # Same-day buy with price slippage on 510300.SH
        {
            "trade_date": "2026-01-05",
            "symbol": "510300.SH",
            "name": "沪深300ETF",
            "side": "buy",
            "qty": 50000,
            "price": 3.93,
            "fee": 58.95,
            "tax": 0.0,
        },
        # Oversized manual concentration on 300750.SZ (size_mismatch)
        {
            "trade_date": "2026-01-06",
            "symbol": "300750.SZ",
            "name": "宁德时代",
            "side": "buy",
            "qty": 2000,
            "price": 215.5,
            "fee": 129.3,
            "tax": 0.0,
        },
        # Missed the 2026-01-09 stop-loss sell signal on 300750.SZ!
    ]
    return simulation_signals, actual_fills, price_path


# ── Pydantic Request Schemas ─────────────────────────────────────────────────


class ImportCsvBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    account_name: str = Field(min_length=1, max_length=128)
    account_id: str | None = Field(default=None, min_length=1, max_length=128)
    csv_content: str | None = Field(default=None, max_length=5_000_000)
    csv_base64: str | None = Field(default=None, max_length=7_000_000)


class CompareReplayBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["account", "reference_demo"] = "account"
    account_id: str | None = Field(default=None, min_length=1, max_length=128)
    simulation_signals: list[dict[str, Any]] | None = None
    price_path: dict[str, dict[str, float]] | None = None
    initial_cash: float = Field(default=1_000_000.0, gt=0.0, le=1e15)
    rule_override: dict[str, Any] | None = None

    @field_validator("initial_cash", mode="before")
    @classmethod
    def _reject_bool_initial_cash(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("initial_cash 不能为布尔值")
        return value


class CashCalendarBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: str = Field(min_length=8, max_length=32)
    horizon_days: int = Field(default=30, ge=7, le=180)
    available_cash: float = Field(ge=0.0, le=1e15)
    frozen_cash: float = Field(default=0.0, ge=0.0, le=1e15)
    pending_settlements: list[dict[str, Any]] = Field(default_factory=list)
    expected_dividends: list[dict[str, Any]] = Field(default_factory=list)
    planned_withdrawals: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("horizon_days", "available_cash", "frozen_cash", mode="before")
    @classmethod
    def _reject_bool_numbers(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


# ── Auth & Store Helpers ─────────────────────────────────────────────────────


def _require_owner_store(request: Request, response: Response) -> tuple[FsPath, str]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        log.warning("rsi_shadow_identity_unresolved")
        raise StoreError("无法核实当前账号", "shadow_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_shadow_identity_required")
        raise StoreError("无法核实当前账号", "shadow_identity_required", 403)

    store = request.app.state.research.store
    return FsPath(store.root), owner


# ── Route Handlers ───────────────────────────────────────────────────────────


@router.get("/overview")
def get_shadow_account_overview(
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        return get_shadow_overview(root, owner=owner)
    except ShadowAccountError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.post("/import-csv")
def post_import_broker_csv(
    body: ImportCsvBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    payload: str | bytes
    if body.csv_base64:
        try:
            payload = base64.b64decode(body.csv_base64, validate=True)
        except (ValueError, TypeError) as exc:
            raise StoreError("csv_base64 不是有效的 Base64 编码", "invalid_base64", 422) from exc
    elif body.csv_content is not None:
        payload = body.csv_content
    else:
        raise StoreError("必须提供 csv_content 或 csv_base64", "csv_content_required", 422)

    try:
        return import_broker_csv(
            root,
            owner=owner,
            account_name=body.account_name,
            csv_content=payload,
            account_id=body.account_id,
        )
    except ShadowAccountError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.post("/compare-replay")
def post_compare_replay(
    body: CompareReplayBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    root, owner = _require_owner_store(request, response)
    try:
        if body.mode == "reference_demo":
            demo_signals, demo_fills, demo_prices = _reference_demo_dataset()
            result = compare_and_replay_shadow(
                root,
                owner=owner,
                account_id="reference_demo",
                simulation_signals=body.simulation_signals or demo_signals,
                price_path=body.price_path or demo_prices,
                initial_cash=body.initial_cash,
                rule_override=body.rule_override,
                actual_fills_override=demo_fills,
            )
            result["mode"] = "reference_demo"
            result["is_reference_demo"] = True
            result["demo_notice"] = (
                "当前使用内置参考演示数据（mode=reference_demo），导入个人交割单后将切换为真实影子账户对账。"
            )
            return result

        if not body.account_id:
            raise ShadowAccountError(
                "account 模式下必须提供 account_id", "account_id_required", 422
            )
        if body.simulation_signals is None or body.price_path is None:
            raise ShadowAccountError(
                "account 模式下必须提供 simulation_signals 与 price_path",
                "replay_inputs_required",
                422,
            )
        result = compare_and_replay_shadow(
            root,
            owner=owner,
            account_id=body.account_id,
            simulation_signals=body.simulation_signals,
            price_path=body.price_path,
            initial_cash=body.initial_cash,
            rule_override=body.rule_override,
        )
        result["mode"] = "account"
        result["is_reference_demo"] = False
        return result
    except ShadowAccountError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.post("/cash-calendar")
def post_cash_calendar(
    body: CashCalendarBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    _root, owner = _require_owner_store(request, response)
    try:
        result = build_cash_calendar(
            start_date=body.start_date,
            horizon_days=body.horizon_days,
            available_cash=body.available_cash,
            frozen_cash=body.frozen_cash,
            pending_settlements=body.pending_settlements,
            expected_dividends=body.expected_dividends,
            planned_withdrawals=body.planned_withdrawals,
        )
    except ShadowAccountError as exc:
        raise StoreError(str(exc), exc.code, exc.status) from exc
    result["owner"] = owner
    result["live_execution_enabled"] = LIVE_EXECUTION_ENABLED
    return result
