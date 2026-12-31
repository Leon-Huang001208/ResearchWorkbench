"""Analytics, derivatives, industry alt, and quant factor domain schemas and builders."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import Field, model_validator

from ..contracts import BusinessQuery, TableFilter, TableOrder
from .common import (
    _GS_FACTOR_CATALOG_VIEWS,
    _GS_FACTOR_VALUE_VIEWS,
    _GS_ROTATION_VIEWS,
    TaskArguments,
)

# ---------------------------------------------------------------------------
# 7. analytics_data (3 tools — Option 1A)
# ---------------------------------------------------------------------------


class DatabaseSchema(TaskArguments):
    database: str | None = Field(default=None, min_length=1, max_length=128)
    table: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_schema_scope(self) -> DatabaseSchema:
        if self.table and not self.database:
            raise ValueError("database_required_for_table")
        return self


class QueryDatabaseTable(TaskArguments):
    database: str = Field(min_length=1, max_length=128)
    table: str = Field(min_length=1, max_length=128)
    columns: list[str] = Field(min_length=1, max_length=200)
    filters: list[TableFilter] | None = Field(default=None, max_length=20)
    order_by: list[TableOrder] | None = Field(default=None, max_length=5)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=100, ge=1, le=5000)


class QueryExternalDataset(TaskArguments):
    source: Literal[
        "ext_daole",
        "ext_gjresearch",
        "ext_finance_mcp",
        "ext_alphadesk",
        "zhiqiu_reports",
        "zhiqiu_wechat",
        "zhiqiu_transcript",
    ] = Field(description="已配置的受管外部数据源 ID。")
    dataset: str = Field(min_length=1, max_length=128, description="目标数据源内的原生数据集名称。")
    arguments_json: str | dict[str, Any] | None = Field(
        default=None, max_length=16384, description="数据集原生参数字典或 JSON 字符串。"
    )


# ---------------------------------------------------------------------------
# 8. derivatives_data (5 tools)
# ---------------------------------------------------------------------------


class FuturesKline(TaskArguments):
    asset: str = Field(min_length=1, max_length=64, description="期货合约代码或主力代码。")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class FuturesPositions(TaskArguments):
    asset: str = Field(min_length=1, max_length=64, description="期货合约代码。")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class OptionChain(TaskArguments):
    underlying: str | None = Field(default=None, max_length=64, description="期权标的或合约代码。")
    trade_date: str | None = Field(default=None, description="交易日 YYYY-MM-DD。")
    dataset: Literal["option_chain", "option_iv"] = "option_chain"
    limit: int = Field(default=200, ge=1, le=500)


class CommoditySpot(TaskArguments):
    asset: str | None = Field(
        default=None,
        max_length=64,
        description="大宗商品或黄金现货代码（如 XAUUSD/XAGUSD/WTI/BRENT/LMECU/AU9999/AUTD/SHAU/PT9995）。",
    )
    source: Literal["auto", "ext_global_commodity", "ext_gjresearch", "mysql"] = Field(
        default="auto",
        description="auto=按品种自动路由（国际现货走公开源、伦敦金现可回退华源MySQL、上金所走国金）；也可显式指定来源。",
    )
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class CommodityFundamentals(TaskArguments):
    dataset: Literal["fred_commodity", "worldbank_pink_sheet", "cftc_disaggregated"] = (
        "fred_commodity"
    )
    commodity: str | None = Field(default=None, max_length=64, description="商品名称或代码。")
    indicator: str | None = Field(
        default=None,
        max_length=64,
        description="官方指标编号（如 CRUDE_BRENT/CRUDE_WTI/COPPER/IRON_ORE 或 FRED 序列号）。",
    )
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=100, ge=1, le=500)


# ---------------------------------------------------------------------------
# 9. industry_alt_data (3 tools)
# ---------------------------------------------------------------------------


class IndustryChainMetrics(TaskArguments):
    source: Literal["tech_industry", "zhiqiu"] = Field(
        default="tech_industry",
        description="tech_industry=AI/半导体七层供应链景气度；zhiqiu=知丘产业链图谱与概念股。",
    )
    view: Literal["graph", "product_stocks", "hot_products"] = Field(
        default="graph",
        description="仅 source='zhiqiu' 使用：graph=产业链图谱；product_stocks=细分产品概念股；hot_products=热门产业链产品。",
    )
    metric: str = Field(
        default="semi_ip",
        min_length=2,
        max_length=40,
        description="仅 source='tech_industry' 使用（如 semi_ip/computer_ip/elec_orders/semi_ppi/data_center_const）。",
    )
    query: str | None = Field(default=None, max_length=128, description="知丘产业链实体或产品名。")
    product: str | None = Field(default=None, max_length=128, description="细分产品名称。")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class PredictionMarketOdds(TaskArguments):
    dataset: Literal["markets", "events"] = "markets"
    category: str | None = Field(
        default=None, max_length=64, description="主题或标签（如 macro/fed/earnings）。"
    )
    query: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=50, ge=1, le=200)


class GlobalFundFlows(TaskArguments):
    dataset: Literal["weekly_flows"] = "weekly_flows"
    limit: int = Field(default=50, ge=1, le=200)


# ---------------------------------------------------------------------------
# 10. quant_factor_data (5 tools — vendor-neutral unified Huayuan + Guosheng)
# ---------------------------------------------------------------------------


class SearchQuantFactors(TaskArguments):
    source: Literal["mysql", "gsdatabase"] = Field(
        default="mysql",
        description="mysql=华源金工 488 个 A 股因子目录；gsdatabase=国盛金工 L2 高频因子簇/合成信号/ETF 资金流因子目录。",
    )
    view: Literal["factor_list", "fc_list", "factor_meta", "fund_factor_list"] | None = Field(
        default=None, description="国盛因子目录视图（传入时自动路由至 gsdatabase）。"
    )
    query: str | None = None
    creator: str | None = None
    direction: int | None = None
    schema_name: str | None = None
    fc_name: str | None = None
    factor_type: Literal["financial", "trading", "barra"] | None = None
    factor_name: str | None = None
    limit: int | None = None


class QuantFactorValues(TaskArguments):
    source: Literal["auto", "mysql", "gsdatabase"] = Field(
        default="auto",
        description="auto=按 view 自动路由；mysql=华源因子值与 MFE 组合；gsdatabase=国盛高频因子与回测。",
    )
    view: Literal[
        "values",
        "mfe_portfolio",
        "mfe_profit",
        "mfe_turnover",
        "alpha_factor",
        "fc_factor",
        "legacy_factor",
        "fund_factor",
        "factor_performance",
        "factor_ic_daily",
        "factor_backtest_daily",
    ] = Field(
        default="values",
        description="华源视图：values/mfe_portfolio/mfe_profit/mfe_turnover；国盛视图：alpha_factor/fc_factor/legacy_factor/fund_factor/factor_performance/factor_ic_daily/factor_backtest_daily。",
    )
    factor_name: str | None = None
    factor_id: int | None = None
    index_name: str | None = None
    schema_name: str | None = None
    fc_name: str | None = None
    factor_type: Literal["financial", "trading", "barra"] | None = None
    factor_table: str | None = None
    universe: str | None = None
    group_id: str | None = None
    asset: str | None = None
    symbols: str | None = None
    trade_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    sort_order: Literal["desc", "asc"] = "desc"
    cursor: str | None = None
    limit: int | None = None


class RiskModel(TaskArguments):
    view: Literal[
        "info",
        "exposure",
        "return",
        "cov",
        "specific_return",
        "specific_risk",
        "barra_factor_return",
    ] = Field(
        default="exposure",
        description="华源 Barra CNE6（info/exposure/return/cov/specific_return/specific_risk）或国盛 Barra 因子收益（barra_factor_return）。",
    )
    asset: str | None = None
    factor_name: str | None = None
    category: str | None = None
    trade_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    cursor: str | None = None
    limit: int | None = None


class QuantPortfoliosSignals(TaskArguments):
    view: Literal[
        "ai_scores",
        "overview",
        "portfolio_list",
        "portfolio_performance",
        "portfolio_backtest_daily",
        "portfolio_holdings",
        "fund_portfolio_list",
        "fund_portfolio_performance",
        "fund_portfolio_backtest_daily",
        "fund_portfolio_holdings",
        "style",
        "industry",
        "style_latest",
        "industry_citic_latest",
        "industry_etf_latest",
    ] = Field(
        default="overview",
        description="ai_scores=华源深度学习 AI 打分；portfolio_*/fund_portfolio_*/overview=国盛指增与 ETF 轮动组合；style*/industry*=国盛风格与行业轮动图谱。",
    )
    model: Literal[
        "pred_alpha",
        "score_v4_new",
        "score_version5",
        "score_1d",
        "score_hk",
        "scores",
        "score_v4",
        "indextiming",
    ] = "pred_alpha"
    portfolio_name: str | None = None
    universe: str | None = None
    style: str | None = None
    industry_type: Literal["citic", "etf"] = "citic"
    industry: str | None = None
    asset: str | None = None
    symbols: str | None = None
    trade_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    sort_order: Literal["desc", "asc"] = "desc"
    cursor: str | None = None
    limit: int | None = None


class SearchQuantPapers(TaskArguments):
    view: Literal["papers", "concepts", "graph", "gs_reports"] = Field(
        default="papers",
        description="papers/concepts/graph=华源 4,190 篇金工论文与知识图谱；gs_reports=国盛因子簇 PDF 研报清单。",
    )
    query: str | None = None
    domain: str | None = None
    market: str | None = None
    methodology: str | None = None
    paper_id: str | None = None
    node_type: str | None = None
    schema_name: str | None = Field(
        default=None,
        description="国盛因子簇库名（view=gs_reports 时必填，如 corr_alpha_set1）。",
    )
    factor_name: str | None = None
    sort_by: Literal["date", "citations"] = "date"
    limit: int | None = None


def build_analytics_alt_quant_query(
    name: str,
    capability: str,
    values: dict[str, Any],
) -> BusinessQuery | None:
    """Build BusinessQuery for analytics_data, derivatives_data, industry_alt_data, and quant_factor_data."""
    if name == "get_database_schema":
        schema_params = {k: values[k] for k in ("database", "table") if k in values}
        return BusinessQuery(
            capability="database_schema",
            source="mysql",
            allow_fallback=False,
            parameters=schema_params,
        )

    if name == "query_database_table":
        table_params = {
            k: values[k]
            for k in ("database", "table", "columns", "filters", "order_by", "offset", "limit")
            if k in values
        }
        return BusinessQuery(
            capability="table_query",
            source="mysql",
            allow_fallback=False,
            parameters=table_params,
        )

    if name == "query_external_dataset":
        ext_source = values["source"]
        ds_name = values["dataset"]
        raw_args = values.get("arguments_json")
        if ext_source in {"zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"}:
            parsed_args: dict[str, Any] = {}
            if isinstance(raw_args, dict):
                parsed_args = dict(raw_args)
            elif isinstance(raw_args, str) and raw_args.strip():
                loaded = json.loads(raw_args)
                if not isinstance(loaded, dict):
                    raise ValueError("invalid_arguments_json")  # noqa: TRY004
                parsed_args = loaded
            return BusinessQuery(
                capability="search_research",
                source=ext_source,
                allow_fallback=False,
                parameters={"dataset": ds_name, **parsed_args},
            )
        ext_params: dict[str, Any] = {"dataset": ds_name}
        if raw_args is not None:
            ext_params["arguments_json"] = (
                json.dumps(raw_args) if isinstance(raw_args, dict) else raw_args
            )
        return BusinessQuery(
            capability="external_data",
            source=ext_source,
            allow_fallback=False,
            parameters=ext_params,
        )

    if capability == "derivatives_data":
        if name == "get_commodity_fundamentals":
            comm_params = {
                key: value
                for key, value in values.items()
                if key in {"dataset", "commodity", "indicator", "start_date", "end_date", "limit"}
                and value is not None
            }
            return BusinessQuery(
                capability="derivatives_data",
                source="ext_global_commodity",
                allow_fallback=False,
                parameters=comm_params,
            )
        dataset_map = {
            "get_futures_kline": "futures_kline",
            "get_futures_positions": "futures_positions",
            "get_option_chain": values.get("dataset", "option_chain"),
            "get_commodity_spot": "commodity_spot",
        }
        deriv_params = {
            key: value
            for key, value in values.items()
            if key
            in {
                "asset",
                "code",
                "underlying",
                "asset_type",
                "exchange",
                "start_date",
                "end_date",
                "trade_date",
                "limit",
            }
            and value is not None
        }
        deriv_params["dataset"] = dataset_map[name]
        if name == "get_commodity_spot":
            from ..providers_public_phase2 import resolve_global_commodity

            explicit_src = str(values.get("source") or "auto").strip()
            spot_asset = deriv_params.get("asset") or deriv_params.get("code")
            resolved_global = resolve_global_commodity(spot_asset)
            if resolved_global is not None:
                deriv_params["asset"] = resolved_global[0]
            if explicit_src != "auto":
                spot_source = explicit_src
                allow_fb = False
            elif resolved_global is not None:
                spot_source = "ext_global_commodity"
                allow_fb = resolved_global[0] == "XAUUSD"
            else:
                spot_source = "ext_gjresearch"
                allow_fb = False
            return BusinessQuery(
                capability="derivatives_data",
                source=spot_source,
                allow_fallback=allow_fb,
                parameters=deriv_params,
            )
        return BusinessQuery(
            capability="derivatives_data",
            source="ext_gjresearch",
            allow_fallback=False,
            parameters=deriv_params,
        )

    if capability == "industry_alt_data":
        if name == "get_industry_chain_metrics" and values.get("source") == "zhiqiu":
            zq_chain: dict[str, Any] = {
                "dataset": values.get("view", "graph"),
                "limit": min(values.get("limit", 20), 50),
            }
            if values.get("query"):
                zq_chain["query"] = values["query"]
            if values.get("product"):
                zq_chain["product"] = values["product"]
            return BusinessQuery(
                capability="search_research",
                source="zhiqiu_reports",
                allow_fallback=False,
                parameters=zq_chain,
            )
        source_map = {
            "get_industry_chain_metrics": "ext_tech_industry",
            "get_prediction_market_odds": "ext_polymarket",
            "get_global_fund_flows": "ext_ici_fund_flows",
        }
        alt_params = {
            key: value
            for key, value in values.items()
            if key
            in {
                "dataset",
                "metric",
                "series",
                "category",
                "query",
                "start_date",
                "end_date",
                "limit",
            }
            and value is not None
        }
        return BusinessQuery(
            capability="industry_alt_data",
            source=source_map[name],
            allow_fallback=False,
            parameters=alt_params,
        )

    if capability == "quant_factor_data":
        if name == "search_quant_factors":
            req_src = values.pop("source", "mysql")
            use_gs = (
                req_src == "gsdatabase"
                or values.get("view") in _GS_FACTOR_CATALOG_VIEWS
                or any(k in values for k in ("schema_name", "fc_name", "factor_type"))
            )
            if use_gs:
                gs_params = {
                    "dataset": "gs_factors",
                    "view": values.get("view") or "factor_list",
                    **{k: v for k, v in values.items() if k != "view" and v is not None},
                }
                return BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=gs_params,
                )
            mysql_params = {
                "dataset": "factor_catalog",
                **{
                    k: v
                    for k, v in values.items()
                    if k in {"query", "creator", "direction", "limit"} and v is not None
                },
            }
            return BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters=mysql_params,
            )

        if name == "get_quant_factor_values":
            req_src = values.pop("source", "auto")
            view = values.get("view", "values")
            use_gs = req_src == "gsdatabase" or view in _GS_FACTOR_VALUE_VIEWS
            if use_gs:
                gs_params = {
                    "dataset": "gs_factors",
                    **{k: v for k, v in values.items() if v is not None},
                }
                return BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=gs_params,
                )
            mysql_params = {
                "dataset": "factor_values",
                **{k: v for k, v in values.items() if v is not None},
            }
            return BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters=mysql_params,
            )

        if name == "get_risk_model":
            view = values.get("view", "exposure")
            if view == "barra_factor_return":
                return BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters={
                        "dataset": "gs_factors",
                        **{k: v for k, v in values.items() if v is not None},
                    },
                )
            return BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters={
                    "dataset": "cne6_risk",
                    **{k: v for k, v in values.items() if v is not None},
                },
            )

        if name == "get_quant_portfolios_signals":
            view = values.get("view", "overview")
            if view == "ai_scores":
                ai_params = {
                    "dataset": "ai_scores",
                    **{
                        k: v
                        for k, v in values.items()
                        if k
                        in {
                            "model",
                            "asset",
                            "trade_date",
                            "start_date",
                            "end_date",
                            "sort_order",
                            "limit",
                        }
                        and v is not None
                    },
                }
                return BusinessQuery(
                    capability="quant_factor_data",
                    source="mysql",
                    allow_fallback=False,
                    parameters=ai_params,
                )
            if view in _GS_ROTATION_VIEWS:
                rot_params = {
                    "dataset": "gs_rotation",
                    **{k: v for k, v in values.items() if k != "model" and v is not None},
                }
                return BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=rot_params,
                )
            port_params = {
                "dataset": "gs_portfolios",
                **{
                    k: v
                    for k, v in values.items()
                    if k not in {"model", "industry_type"} and v is not None
                },
            }
            return BusinessQuery(
                capability="quant_factor_data",
                source="gsdatabase",
                allow_fallback=False,
                parameters=port_params,
            )

        if name == "search_quant_papers":
            view = values.get("view", "papers")
            if view == "gs_reports":
                gs_rep_params = {
                    "dataset": "gs_factors",
                    "view": "reports",
                    **{
                        k: v
                        for k, v in values.items()
                        if k in {"schema_name", "query", "factor_name", "limit"} and v is not None
                    },
                }
                return BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=gs_rep_params,
                )
            return BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters={
                    "dataset": "quant_papers",
                    **{
                        k: v
                        for k, v in values.items()
                        if k not in {"factor_name", "schema_name"} and v is not None
                    },
                },
            )

    return None
