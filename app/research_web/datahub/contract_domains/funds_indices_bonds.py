"""Fund, index, and bond domain schemas and BusinessQuery builders."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import Field, model_validator

from core.observability import get_logger

from ..contracts import BusinessQuery
from .common import (
    _ALL_GLOBAL_QUOTE_IDS,
    _CN_INDEX_PATTERN,
    _CN_INDEX_QUOTE_PATTERN,
    _CNI_INDEX_PATTERN,
    _CSI_INDEX_PATTERN,
    _EXTENDED_GLOBAL_INDEX_IDS,
    _GLOBAL_INDEX_IDS,
    _OVERSEAS_INDEX,
    _SINA_MACRO_QUOTE_IDS,
    _SSI_INDEX_PATTERN,
    _SW_INDEX_PATTERN,
    TaskArguments,
    _asset_market,
    _indexes_list,
    _normalize_date,
    _normalize_period,
    _single_windcode,
    _stock_external_query,
    _target_from,
)

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# 2. fund_data (3 tools)
# ---------------------------------------------------------------------------


class FundQuote(TaskArguments):
    windcode: str | None = None
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    begin: str | None = None
    end: str | None = None

    @model_validator(mode="after")
    def validate_fund_quote(self) -> FundQuote:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.windcode and not self.code:
            raise ValueError("fund_code_or_windcode_required")
        return self


class FundKline(TaskArguments):
    windcode: str | None = None
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    begin_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    period: str | None = None
    count: int | None = Field(default=None, ge=-999, le=999)
    aftime: Literal["0", "1"] | None = None
    issusp: Literal["0", "1"] | None = None
    afdate: str | None = None

    @model_validator(mode="after")
    def validate_fund_kline(self) -> FundKline:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.windcode and not self.code:
            raise ValueError("fund_code_or_windcode_required")
        return self


class FundDetail(TaskArguments):
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    asset: str | None = Field(default=None, max_length=32, description="支持 510300.SH/000001.OF。")
    windcode: str | None = Field(default=None, max_length=32)
    dataset: Literal["profile", "nav", "distributions", "holdings"] = Field(
        default="profile",
        description="profile=基金档案/管理人/费率；nav=历史净值；distributions=分红拆分；holdings=定期重仓持仓。",
    )
    start_date: str | None = None
    end_date: str | None = None
    year: int | None = Field(default=None, ge=1990)
    limit: int = Field(default=30, ge=1, le=100)

    @model_validator(mode="after")
    def validate_fund_target(self) -> FundDetail:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not (self.code or self.asset or self.windcode):
            raise ValueError("fund_code_or_windcode_required")
        return self


# ---------------------------------------------------------------------------
# 3. index_data (5 tools)
# ---------------------------------------------------------------------------


class IndexQuote(TaskArguments):
    index: str | None = Field(
        default=None,
        description="沪深指数（000/93.SH、399.SZ）、全球指数代码（SSE/SP500/HSI/HSTECH/STAR_ALL/HXC/FTSE_A50/USDCNH/COMEXGC/DXY）或目录中的 .HI/.GI 指数。",
    )
    windcode: str | None = None
    assets: list[str] | None = Field(default=None, min_length=1, max_length=20)
    index_set: (
        Literal["core-v1", "terminal-v2", "global-v1", "global-extended-v1", "macro-tape-v1"] | None
    ) = Field(
        default=None,
        description="批量指数看板集合（core-v1/terminal-v2/global-v1/global-extended-v1/macro-tape-v1）。",
    )
    begin: str | None = Field(default=None, description="传 begin/end 时取沪深指数分时。")
    end: str | None = None
    fields: list[str] | None = None
    indexes: str | list[str] | None = None
    refresh: bool = False

    @model_validator(mode="after")
    def validate_index_quote(self) -> IndexQuote:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_single = bool(self.index or self.windcode)
        has_batch = bool(self.index_set or self.assets)
        if not has_single and not has_batch:
            raise ValueError("index_quote_target_required")
        if (has_batch and has_single) or (self.assets and self.index_set):
            raise ValueError("conflicting_index_targets")
        if any(
            _OVERSEAS_INDEX.fullmatch(item) or item in _ALL_GLOBAL_QUOTE_IDS
            for item in self.assets or []
        ):
            raise ValueError("global_index_single_or_set_required")
        if (
            self.index is not None
            and not _CN_INDEX_QUOTE_PATTERN.fullmatch(self.index)
            and not _OVERSEAS_INDEX.fullmatch(self.index)
            and self.index not in _ALL_GLOBAL_QUOTE_IDS
        ):
            raise ValueError("invalid_index_identity")
        if (
            self.windcode is not None
            and not self.indexes
            and not _CN_INDEX_QUOTE_PATTERN.fullmatch(self.windcode)
            and not _OVERSEAS_INDEX.fullmatch(self.windcode)
            and self.windcode not in _ALL_GLOBAL_QUOTE_IDS
        ):
            raise ValueError("invalid_index_identity")
        if (self.index in _ALL_GLOBAL_QUOTE_IDS or self.windcode in _ALL_GLOBAL_QUOTE_IDS) and (
            self.begin is not None or self.end is not None
        ):
            raise ValueError("global_index_intraday_unsupported")
        return self


class IndexKline(TaskArguments):
    index: str | None = Field(
        default=None,
        description="沪深指数、全球指数代码或目录中的 .HI/.GI 指数，如 000300.SH / SP500 / HSI。",
    )
    windcode: str | None = None
    start_date: str | None = None
    begin_date: str | None = None
    end_date: str | None = None
    period: str | None = None
    count: int | None = Field(default=None, ge=-999, le=999)
    aftime: Literal["0", "1"] | None = None
    issusp: Literal["0", "1"] | None = None
    afdate: str | None = None
    frequency: Literal["daily"] = "daily"
    adjustment: Literal["none"] = "none"

    @model_validator(mode="after")
    def validate_index_kline(self) -> IndexKline:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        target = self.index or self.windcode
        if not target:
            raise ValueError("index_or_windcode_required")
        if (
            self.index is not None
            and not _CN_INDEX_PATTERN.fullmatch(self.index)
            and not _OVERSEAS_INDEX.fullmatch(self.index)
            and self.index not in (_GLOBAL_INDEX_IDS | _EXTENDED_GLOBAL_INDEX_IDS)
        ):
            raise ValueError("invalid_index_identity")
        return self


class IndexConstituents(TaskArguments):
    index: str = Field(description="指数代码，如 HSI、SP500 或目录中的 .HI/.GI 指数。")
    as_of: str | None = Field(
        default=None, description="成分有效日，非信息可得时点。缺历史时拒绝替代。"
    )
    view: Literal["members", "weights", "changes", "retrospective", "etf_reference"] = "members"
    fund: Literal["SPY", "IVV", "VOO", "QQQ", "DIA", "IWM"] | None = Field(
        default=None, description="仅 etf_reference 必填。基金前十持仓参考，非指数成分或权重。"
    )
    page: int = Field(default=1, ge=1, le=9999)
    page_size: int = Field(default=100, ge=1, le=500)

    @model_validator(mode="after")
    def validate_index(self) -> IndexConstituents:
        if self.view == "etf_reference":
            from ..providers_openbb import ETF_REFERENCES

            if self.as_of is not None or self.fund not in ETF_REFERENCES.get(self.index, ()):
                raise ValueError("invalid_etf_reference")
        elif self.fund is not None:
            raise ValueError("unexpected_fund")
        if self.view == "retrospective" and not self.as_of:
            raise ValueError("effective_date_required")
        if not (
            self.index in _GLOBAL_INDEX_IDS
            or _OVERSEAS_INDEX.fullmatch(self.index)
            or _CN_INDEX_PATTERN.fullmatch(self.index)
        ):
            raise ValueError("invalid_index_identity")
        return self


class IndexProfile(TaskArguments):
    dataset: Literal["boards", "members", "flows", "basicinfo", "technicals"] | None = Field(
        default=None,
        description="boards=行业/概念板块列表；members=板块成分股；flows=板块资金流；basicinfo=指数档案；technicals=指数技术指标。",
    )
    index: str | None = None
    windcode: str | None = None
    kind: Literal["industry", "concept"] | None = None
    period: Literal["today", "5d", "10d"] | None = None
    board_id: str | None = Field(default=None, pattern=r"^BK[0-9]{4,6}$")

    @model_validator(mode="after")
    def require_profile_target(self) -> IndexProfile:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not any(
            v is not None
            for v in (self.index, self.windcode, self.kind, self.board_id, self.period)
        ):
            raise ValueError("index_profile_target_required")
        return self


# ---------------------------------------------------------------------------
# 4. bond_data (3 tools)
# ---------------------------------------------------------------------------


class DomainNLOrStructured(TaskArguments):
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["中文", "English"] = "中文"
    windcode: str | None = Field(default=None, max_length=64)
    asset: str | None = Field(default=None, max_length=64)
    code: str | None = Field(default=None, max_length=64)
    dataset: str | None = Field(default=None, max_length=64)
    start_date: str | None = None
    end_date: str | None = None
    periods: list[str] | None = None
    statements: list[str] | None = None

    @model_validator(mode="after")
    def require_question_or_target(self) -> DomainNLOrStructured:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        has_target = any(
            isinstance(v, str) and bool(v.strip())
            for v in (self.windcode, self.asset, self.code, self.dataset)
        )
        if not has_q and not has_target:
            raise ValueError("question_or_target_required")
        if self.start_date is not None:
            _normalize_date(self.start_date)
        if self.end_date is not None:
            _normalize_date(self.end_date)
        return self


class BondIssuerFinancials(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    code: str | None = None
    dataset: Literal["bond_issuer_info", "bond_financial_data"] = Field(
        default="bond_issuer_info",
        description="bond_issuer_info=发债主体基本资料；bond_financial_data=发债主体财务数据。",
    )
    start_date: str | None = None
    end_date: str | None = None
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["中文", "English"] = "中文"

    @model_validator(mode="after")
    def require_bond_issuer_target(self) -> BondIssuerFinancials:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        if not has_q and not (self.asset or self.windcode or self.code):
            raise ValueError("question_or_target_required")
        return self


def build_fund_index_bond_query(
    name: str,
    capability: str,
    values: dict[str, Any],
) -> BusinessQuery | None:
    """Build BusinessQuery for fund_data, index_data, and bond_data tools."""
    if name == "get_industry_classification":
        return _stock_external_query(name, "industry_classification", values)

    if name == "get_index_constituents":
        if values["view"] == "etf_reference":
            values.pop("view")
            log.info("datahub_etf_reference_query", fund=values["fund"])
            return BusinessQuery(
                capability="external_data",
                source="openbb",
                parameters={
                    "dataset": "etf_top_holdings",
                    "arguments_json": json.dumps({"params": values}),
                },
            )
        if "as_of" in values:
            values["as_of"] = _normalize_date(values["as_of"])
        log.info("datahub_index_constituents_query", view=values["view"], page=values["page"])
        return BusinessQuery(
            capability="external_data",
            source="ext_gjresearch",
            parameters={
                "dataset": "index_constituents",
                "arguments_json": json.dumps(values),
                "limit": values["page_size"],
            },
        )

    if name == "get_index_kline":
        target = values.get("index") or values.get("windcode")
        start_val = values.get("start_date") or values.get("begin_date")
        end_val = values.get("end_date")
        if not target or not start_val or not end_val or start_val > end_val:
            raise ValueError("invalid_date_range")
        freq = _normalize_period(values.get("period"))
        params: dict[str, Any] = {
            "asset": target,
            "asset_type": "index",
            "start_date": start_val,
            "end_date": end_val,
            "frequency": freq,
            "adjustment": "none",
        }
        for extra_key in ("count", "aftime", "issusp", "afdate"):
            if extra_key in values:
                params[extra_key] = values[extra_key]
        source = (
            "global_indices"
            if target in (_GLOBAL_INDEX_IDS | _EXTENDED_GLOBAL_INDEX_IDS)
            else "auto"
        )
        if _OVERSEAS_INDEX.fullmatch(target):
            source = "ext_gjresearch"
        if source == "ext_gjresearch" and (
            freq != "daily" or {"aftime", "issusp", "afdate", "count"} & values.keys()
        ):
            raise ValueError("global_index_daily_only")
        return BusinessQuery(capability="market_bars", source=source, parameters=params)

    if name == "get_index_quote":
        index_set = values.get("index_set")
        if index_set == "macro-tape-v1":
            return BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={"dataset": "macro_tape", "index_set": "global-extended-v1"},
            )
        if index_set in {"global-v1", "global-extended-v1"}:
            return BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={"dataset": "quotes", "index_set": index_set},
            )
        if index_set in {"core-v1", "terminal-v2"}:
            return BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                refresh=values["refresh"],
                parameters={"dataset": "price_indicators", "index_set": index_set},
            )
        if values.get("assets"):
            return BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                refresh=values["refresh"],
                parameters={"dataset": "price_indicators", "assets": values["assets"]},
            )
        target = values.get("index") or values.get("windcode")
        assert target is not None
        if _OVERSEAS_INDEX.fullmatch(target):
            if values.get("begin") or values.get("end"):
                raise ValueError("global_index_intraday_unsupported")
            params = {"dataset": "quotes", "index": target}
            fields = values.get("fields") or _indexes_list(values.get("indexes"))
            if fields:
                params["fields"] = fields
            return BusinessQuery(
                capability="index_data",
                source="ext_gjresearch",
                refresh=values["refresh"],
                parameters=params,
            )
        if values.get("indexes") or values.get("fields"):
            params = {"dataset": "price_indicators", "index": target}
            fields = values.get("fields") or _indexes_list(values.get("indexes"))
            if fields:
                params["fields"] = fields
            return BusinessQuery(
                capability="index_data",
                source="auto",
                refresh=values["refresh"],
                parameters=params,
            )
        if values.get("begin") or values.get("end"):
            if target in _ALL_GLOBAL_QUOTE_IDS:
                raise ValueError("global_index_intraday_unsupported")
            if not (values.get("begin") and values.get("end")):
                raise ValueError("intraday_window_required")
            return BusinessQuery(
                capability="market_intraday",
                source="auto",
                refresh=values["refresh"],
                parameters={
                    "asset": target,
                    "asset_type": "index",
                    "begin": values["begin"],
                    "end": values["end"],
                },
            )
        if target in _GLOBAL_INDEX_IDS:
            return BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={"dataset": "quotes", "index": target, "index_set": "global-v1"},
            )
        if target in _EXTENDED_GLOBAL_INDEX_IDS:
            return BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={
                    "dataset": "quotes",
                    "index": target,
                    "index_set": "global-extended-v1",
                },
            )
        if target in _SINA_MACRO_QUOTE_IDS:
            dataset = "sina_macro_quotes" if target in {"FTSE_A50", "USDCNH"} else "macro_tape"
            return BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={
                    "dataset": dataset,
                    "index": target,
                    "index_set": "global-extended-v1",
                },
            )
        if (
            _CSI_INDEX_PATTERN.fullmatch(target)
            or _CNI_INDEX_PATTERN.fullmatch(target)
            or _SSI_INDEX_PATTERN.fullmatch(target)
            or _SW_INDEX_PATTERN.fullmatch(target)
        ):
            today_cn = datetime.now(ZoneInfo("Asia/Shanghai")).date()
            start_cn = today_cn - timedelta(days=20)
            return BusinessQuery(
                capability="market_bars",
                source="auto",
                refresh=values["refresh"],
                parameters={
                    "asset": target,
                    "asset_type": "index",
                    "start_date": start_cn.isoformat(),
                    "end_date": today_cn.isoformat(),
                    "frequency": "daily",
                    "adjustment": "none",
                },
            )
        return BusinessQuery(
            capability="index_data",
            source="auto",
            refresh=values["refresh"],
            parameters={"index": target, "dataset": "quotes"},
        )

    if name == "get_index_profile":
        ds = values.get("dataset")
        if (values.get("index") or values.get("windcode")) and (
            {"board_id", "kind", "period"} & values.keys() or ds in {"boards", "flows"}
        ):
            raise ValueError("conflicting_index_targets")
        if ds == "members" and not values.get("board_id"):
            raise ValueError("board_id_required")
        if values.get("board_id") or ds == "members":
            return BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={
                    "dataset": "members",
                    "board_id": values["board_id"],
                    "kind": values.get("kind", "industry"),
                },
            )
        if ds == "flows" or values.get("period"):
            return BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={
                    "dataset": "flows",
                    "kind": values.get("kind", "industry"),
                    "period": values.get("period", "today"),
                },
            )
        if values.get("kind") or ds == "boards":
            return BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={"dataset": "boards", "kind": values.get("kind", "industry")},
            )
        target = values.get("index") or values.get("windcode")
        params = {"dataset": ds or "basicinfo"}
        if target:
            params["index"] = target
            if _OVERSEAS_INDEX.fullmatch(target) or (
                target in _GLOBAL_INDEX_IDS and _asset_market(target) != "CN"
            ):
                return BusinessQuery(
                    capability="index_data", source="ext_gjresearch", parameters=params
                )
        return BusinessQuery(capability="index_data", source="auto", parameters=params)

    if name == "get_fund_detail":
        target = values.get("code") or values.get("asset") or values.get("windcode")
        assert target is not None
        code6 = str(target).split(".")[0]
        if not (code6.isdigit() and len(code6) == 6):
            raise ValueError("invalid_fund_code")
        fund_params: dict[str, Any] = {
            "code": code6,
            "dataset": values.get("dataset", "profile"),
            "limit": values.get("limit", 30),
        }
        for key in ("start_date", "end_date", "year"):
            if key in values:
                fund_params[key] = values[key]
        return BusinessQuery(capability="fund_data", source="auto", parameters=fund_params)

    if name in {"get_fund_kline", "get_fund_quote"}:
        params = {}
        target = _target_from(values)
        if target:
            code6 = target.split(".")[0]
            if code6.isdigit() and len(code6) == 6:
                params["code"] = code6
            else:
                params["query"] = target
        if name == "get_fund_kline":
            etf_symbol = str(target or "").strip().upper()
            req_period = str(values.get("period") or "").strip()
            start_val = values.get("start_date") or values.get("begin_date")
            end_val = values.get("end_date")
            if (
                re.fullmatch(r"(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)", etf_symbol)
                and req_period in {"1m", "5m", "15m", "30m", "60m", "120m", "day"}
                and start_val
                and end_val
            ):
                return BusinessQuery(
                    capability="market_bars",
                    source="auto",
                    parameters={
                        "asset": etf_symbol,
                        "asset_type": "etf",
                        "start_date": start_val,
                        "end_date": end_val,
                        "frequency": req_period,
                        "adjustment": "none",
                    },
                )
            params["dataset"] = "nav" if params.get("code") else "kline"
            if start_val and end_val:
                params["start_date"] = start_val
                params["end_date"] = end_val
            if values.get("count"):
                params["limit"] = abs(values["count"])
        else:
            etf_symbol = str(target or "").strip().upper()
            if (
                values.get("begin")
                and values.get("end")
                and re.fullmatch(r"(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)", etf_symbol)
            ):
                return BusinessQuery(
                    capability="market_intraday",
                    source="auto",
                    parameters={
                        "asset": etf_symbol,
                        "asset_type": "etf",
                        "begin": values["begin"],
                        "end": values["end"],
                    },
                )
            params["dataset"] = (
                "nav" if (params.get("code") and not values.get("begin")) else "quote"
            )
        return BusinessQuery(capability="fund_data", source="auto", parameters=params)

    if capability == "bond_data":
        params = {}
        target = _target_from(values)
        if target:
            params["asset"] = target
        bond_sym = str(target or "").strip().upper()
        if (
            name == "get_bond_market_data"
            and not values.get("question")
            and values.get("start_date")
            and values.get("end_date")
            and re.fullmatch(r"(?:11[0-9]{4}\.SH|12[0-9]{4}\.SZ|01[0-9]{4}\.SH)", bond_sym)
        ):
            return BusinessQuery(
                capability="market_bars",
                source="auto",
                parameters={
                    "asset": bond_sym,
                    "asset_type": "bond",
                    "start_date": values["start_date"],
                    "end_date": values["end_date"],
                    "frequency": "day",
                    "adjustment": "none",
                },
            )
        default_ds = (
            values.get("dataset")
            if name == "get_bond_issuer_financials"
            else name.removeprefix("get_")
        )
        params["dataset"] = values.get("dataset") or default_ds
        if values.get("question"):
            params["question"] = values["question"]
            params["lang"] = values.get("lang", "中文")
        for key in ("start_date", "end_date"):
            if key in values:
                params[key] = values[key]
        return BusinessQuery(capability="bond_data", source="auto", parameters=params)

    return None
