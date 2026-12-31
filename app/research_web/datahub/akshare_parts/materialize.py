"""Result materialization, field dictionary annotation, and provenance packaging for AKShare."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from ..contracts import BusinessQuery
from ..providers import MAX_RESPONSE_BYTES, MAX_ROWS, Result
from .constants import (
    FUND_FLOW_SCHEMA,
    SEMANTICS_REVISION,
    _FeedNormalizer,
    _FinancialNormalizer,
    _MacroNormalizer,
)
from .feeds import (
    china_macro_fields,
    china_macro_metadata,
    china_macro_projection,
    sina_income_fields,
    sina_income_metadata,
    sina_income_projection,
)
from .normalizers import _normalize_snapshot, _snapshot_assets
from .validation import _activity_bounds, _frequency, _records


def materialize_result(
    query: BusinessQuery,
    frame: Any,
    normalizer: Any,
    *,
    max_response_bytes: int = MAX_RESPONSE_BYTES,
    datetime_cls: Any = datetime,
) -> Result:
    result = Result(provider_id="akshare")
    result.source_url = "https://akshare.akfamily.xyz/"
    result.limitations = [
        "AKShare 是公开聚合库；上游字段与可用性可能变化。",
        "当前快照不代表交易所级实时行情。",
    ]
    # These already validated JSON reports contain dynamic nested item dictionaries;
    # the generic dataframe cleaner intentionally stringifies such objects.
    source_rows = (
        frame.to_dict(orient="records")
        if isinstance(normalizer, _FinancialNormalizer)
        else _records(frame)
    )
    if normalizer is _normalize_snapshot:
        result.rows = _normalize_snapshot(source_rows[:MAX_ROWS], query, datetime_cls=datetime_cls)
    else:
        result.rows = normalizer(source_rows[:MAX_ROWS], query)
    result.pages_fetched = 1
    result.provider_total = len(source_rows)
    result.pagination_complete = len(source_rows) <= MAX_ROWS
    result.status = (
        ("complete" if result.pagination_complete else "partial") if result.rows else "empty"
    )
    if normalizer is _normalize_snapshot:
        present = {row["asset"] for row in result.rows}
        result.missing = [
            asset for asset in _snapshot_assets(query).values() if asset not in present
        ]
        if result.missing and result.rows:
            result.status = "partial"
    if not result.pagination_complete:
        result.limitations.append("provider_response_row_limit")
        result.missing.append("remaining_provider_rows")
    result.as_of = max(
        (
            str(row.get("date") or row.get("as_of"))
            for row in result.rows
            if row.get("date") or row.get("as_of")
        ),
        default=None,
    )
    result.raw = [json.dumps(source_rows, ensure_ascii=False, default=str).encode()]
    result.raw_bytes = len(result.raw[0])
    if query.parameters.get("asset_type") in {"index", "etf"} and result.rows:
        result.limitations.append("volume_unit_not_verified")
    fields = {key for row in result.rows for key in row}
    for field in fields:
        unit = None
        currency = None
        if query.parameters.get("asset_type") == "index" and field in {
            "open",
            "close",
            "high",
            "low",
        }:
            unit = "points"
        elif field in {"open", "close", "high", "low", "price", "turnover", "market_cap"}:
            if (
                query.capability == "market_bars"
                and query.parameters.get("asset_type", "stock") == "stock"
            ):
                unit = "currency" if field == "turnover" else "currency_per_share"
            else:
                unit = "CNY"
            currency = "CNY"
        elif field.endswith("_pct"):
            unit = "percent" if query.capability == "market_bars" else "%"
        elif field == "volume":
            unit = (
                "provider_defined"
                if query.parameters.get("asset_type") in {"index", "etf"}
                else "share"
            )
        elif field in {"revenue", "net_profit"}:
            unit = "元"
        elif field in {"roe", "gross_profit_margin"}:
            aliases = (
                ["净资产收益率", "净资产收益率(%)"]
                if field == "roe"
                else ["销售毛利率", "毛利率", "销售毛利率(%)"]
            )
            present = [
                (key, row[key])
                for row in result.rows
                for key in aliases
                if row.get(key) is not None
            ]
            explicit = bool(present) and all(
                isinstance(value, str) and "%" in value or key.endswith("(%)")
                for key, value in present
            )
            unit = "percent" if explicit else None
        result.fields[field] = {"unit": unit, "currency": currency}
    if query.capability == "market_activity" and result.rows:
        result.limitations.append(
            "资金字段保留来源净额；没有真实流入流出和完整构成时不生成饼图，未验证的净额单位保持未知。"
        )
    result.metadata["provider_semantics_revision"] = SEMANTICS_REVISION
    if isinstance(normalizer, _FinancialNormalizer):
        result.raw = [normalizer.raw]
        result.raw_bytes = len(normalizer.raw)
        result.source_url = normalizer.source_url
        result.provider_total = normalizer.provider_total
        result.pagination_complete = normalizer.provider_total == len(normalizer.captured_periods)
        result.status = "snapshot"
        result.metadata.update(sina_income_metadata())
        result.metadata["observed_at"] = datetime_cls.now(UTC).isoformat()
        result.rows, result.provider_total, missing = sina_income_projection(
            normalizer.raw,
            query,
            max_response_bytes=max_response_bytes,
            datetime_cls=datetime_cls,
        )
        result.fields = sina_income_fields(result.rows)
        result.limitations.extend(
            [
                "single_response_not_complete_history",
                "financial_item_units_unverified",
                "date_precision_not_publication_instant",
                "historical_vintage_unverified",
            ]
        )
        if missing:
            result.status = "partial"
            result.missing.extend(missing)
    if query.capability == "market_activity" and isinstance(normalizer, _FeedNormalizer):
        result.metadata.update(
            {
                "schema_version": FUND_FLOW_SCHEMA,
                "provider_semantics_revision": FUND_FLOW_SCHEMA,
                "upstream_id": "eastmoney",
                "transport": "webguest" if normalizer.limited_history else "akshare_sdk",
                "upstream_attempts": list(normalizer.attempts),
                "independent_source": False,
                "availability_basis": "first_observed",
                "historical_point_in_time": False,
                "formal_backtest_eligible": False,
                "observed_at": datetime_cls.now(UTC).isoformat(),
                "revision_policy": "first_observed_not_historical_vintage",
            }
        )
        result.limitations.extend(
            [
                "fund_flow_units_unverified",
                "fund_flow_definition_unverified",
                "same_eastmoney_upstream_not_independent_source",
            ]
        )
    if isinstance(normalizer, _MacroNormalizer):
        result.raw = [normalizer.raw]
        result.raw_bytes = len(normalizer.raw)
        result.source_url = normalizer.source_url
        result.provider_total = normalizer.provider_total
        result.pagination_complete = normalizer.pages_complete
        result.status = "snapshot"
        result.metadata.update(china_macro_metadata(normalizer.series))
        result.rows, result.provider_total, result.pagination_complete = china_macro_projection(
            normalizer.raw,
            query,
            max_response_bytes=max_response_bytes,
            datetime_cls=datetime_cls,
        )
        result.fields = china_macro_fields(result.rows, normalizer.series)
        result.limitations.extend(
            [
                "single_response_not_complete_history",
                "reference_period_not_publication_date",
                "native_macro_units_not_cross_source_equivalent",
            ]
        )
        if not result.rows or not normalizer.pages_complete:
            result.status = "partial"
            result.missing.append("macro_response_coverage_unverified")
        if any(value is None for row in result.rows for value in row.values()):
            result.status = "partial"
            result.missing.append("macro_values_missing")
    if isinstance(normalizer, _FeedNormalizer) and normalizer.limited_history:
        result.source_url = normalizer.source_url or result.source_url
        if normalizer.raw is not None:
            result.raw = [normalizer.raw]
            result.raw_bytes = len(normalizer.raw)
        result.status = "snapshot"
        result.provider_total = normalizer.provider_total
        result.pagination_complete = False
        result.metadata.update(
            {
                "upstream_id": "eastmoney",
                "upstream_attempts": list(normalizer.attempts),
                "independent_source": False,
                "availability_basis": "first_observed",
                "historical_point_in_time": False,
                "formal_backtest_eligible": False,
                "observed_at": datetime_cls.now(UTC).isoformat(),
            }
        )
        result.limitations.extend(
            [
                "single_response_not_complete_history",
                "fund_flow_units_unverified",
                "same_eastmoney_upstream_not_independent_source",
            ]
        )
        if any(value is not None for value in _activity_bounds(query)):
            result.status = "partial"
            result.missing.append("fund_flow_history_coverage_unverified")
    if (
        query.capability == "market_bars"
        and query.parameters.get("asset_type") == "index"
        and isinstance(normalizer, _FeedNormalizer)
    ):
        if normalizer.raw is not None:
            result.raw = [normalizer.raw]
            result.raw_bytes = len(normalizer.raw)
            result.source_url = normalizer.source_url
        result.metadata.update(
            upstream_id=normalizer.upstream_id, upstream_attempts=list(normalizer.attempts)
        )
    if query.capability == "market_bars" and query.parameters.get("asset_type", "stock") == "stock":
        result.metadata["upstream_id"] = getattr(normalizer, "upstream_id", None) or (
            "sina" if _frequency(query.parameters) == "daily" else "eastmoney"
        )
        if isinstance(normalizer, _FeedNormalizer):
            result.metadata["upstream_attempts"] = list(normalizer.attempts)
    return result
