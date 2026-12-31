"""Row normalization routines for AKShare assets, bars, snapshots, activity, and financials."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

from ..contracts import BusinessQuery
from ..providers import ProviderError
from .validation import (
    _date,
    _exchange_symbol,
    _explicit_money,
    _market_code,
    _number,
    _pick,
    _symbol,
)


def _normalize_assets(rows: list[dict], query: BusinessQuery) -> list[dict]:
    needle = str(query.parameters.get("query", "")).strip().casefold()
    asset_type = query.parameters.get("asset_type", "stock")
    normalized = []
    for row in rows:
        code = str(_pick(row, "code", "证券代码", "代码") or "").strip()
        name = str(_pick(row, "name", "证券简称", "名称") or "").strip()
        if not re.fullmatch(r"[0-9]{6}", code) or not name:
            continue
        if needle and needle not in code.casefold() and needle not in name.casefold():
            continue
        market = _market_code(code)
        normalized.append(
            {
                "asset_id": f"{code}.{market}",
                "code": code,
                "name": name,
                "market": market,
                "asset_type": asset_type,
            }
        )
    return normalized


def _normalize_csindex_bars(rows: list[dict], query: BusinessQuery) -> list[dict]:
    """Normalize CSI official index daily bars (supports price & H/N total-return indices)."""
    asset = str(query.parameters["asset"]).upper()
    normalized = []
    for row in rows:
        day = _date(_pick(row, "日期", "date"))
        if day is None:
            continue
        amount_yi = _number(_pick(row, "成交金额", "amount"))
        turnover_cny = round(amount_yi * 1e8, 2) if amount_yi is not None else None
        item: dict[str, Any] = {
            "asset": asset,
            "date": day,
            "open": _number(_pick(row, "开盘", "open")),
            "close": _number(_pick(row, "收盘", "close")),
            "high": _number(_pick(row, "最高", "high")),
            "low": _number(_pick(row, "最低", "low")),
            "change": _number(_pick(row, "涨跌", "change")),
            "change_pct": _number(_pick(row, "涨跌幅", "change_pct")),
            "volume": _number(_pick(row, "成交量", "volume")),
            "turnover": turnover_cny,
            "turnover_rate_pct": None,
            "pe_ttm": _number(_pick(row, "滚动市盈率", "pe_ttm")),
            "constituent_count": _number(_pick(row, "样本数量", "constituent_count")),
        }
        name = _pick(row, "指数中文全称", "指数中文简称", "name")
        if isinstance(name, str) and name.strip():
            item["name"] = name.strip()
        normalized.append(item)
    return normalized


def _normalize_cni_bars(rows: list[dict], query: BusinessQuery) -> list[dict]:
    """Normalize CNI (国证) official index daily bars from `ak.index_hist_cni`."""
    asset = str(query.parameters["asset"]).upper()
    normalized = []
    for row in rows:
        day = _date(_pick(row, "日期", "date"))
        if day is None:
            continue
        pct_raw = _number(_pick(row, "涨跌幅", "change_pct"))
        # `ak.index_hist_cni` divides percentage strings by 100 (e.g. -0.0046 -> -0.46%).
        change_pct = round(pct_raw * 100.0, 4) if pct_raw is not None else None
        amount_yi = _number(_pick(row, "成交额", "amount"))
        turnover_cny = round(amount_yi * 1e8, 2) if amount_yi is not None else None
        normalized.append(
            {
                "asset": asset,
                "date": day,
                "open": _number(_pick(row, "开盘价", "开盘", "open")),
                "close": _number(_pick(row, "收盘价", "收盘", "close")),
                "high": _number(_pick(row, "最高价", "最高", "high")),
                "low": _number(_pick(row, "最低价", "最低", "low")),
                "change": None,
                "change_pct": change_pct,
                "volume": _number(_pick(row, "成交量", "volume")),
                "turnover": turnover_cny,
                "turnover_rate_pct": None,
            }
        )
    return normalized


def _normalize_bars(rows: list[dict], query: BusinessQuery) -> list[dict]:
    asset = str(query.parameters["asset"]).upper()
    normalized = []
    for row in rows:
        day = _date(_pick(row, "日期", "date"))
        if day is None:
            continue
        normalized.append(
            {
                "asset": asset,
                "date": day,
                "open": _number(_pick(row, "开盘", "open")),
                "close": _number(_pick(row, "收盘", "close")),
                "high": _number(_pick(row, "最高", "high")),
                "low": _number(_pick(row, "最低", "low")),
                "volume": _number(_pick(row, "成交量", "volume")),
                "turnover": _number(_pick(row, "成交额", "amount")),
                "turnover_rate_pct": _number(_pick(row, "换手率", "turnover_rate")),
            }
        )
    return normalized


def _normalize_sina_stock_bars(rows: list[dict], query: BusinessQuery) -> list[dict]:
    normalized = _normalize_bars(rows, query)
    by_date = {_date(_pick(row, "日期", "date")): row for row in rows}
    for row in normalized:
        original = by_date[row["date"]]
        if row["turnover_rate_pct"] is None and original.get("turnover") is not None:
            ratio = _number(original["turnover"])
            row["turnover_rate_pct"] = ratio * 100 if ratio is not None else None
    return normalized


def _normalize_em_stock_bars(rows: list[dict], query: BusinessQuery) -> list[dict]:
    normalized = _normalize_bars(rows, query)
    for row in normalized:
        if row["volume"] is not None:
            row["volume"] *= 100  # Official EM stock-history volume is lots, not shares.
    return normalized


def _snapshot_assets(query: BusinessQuery) -> dict[str, str]:
    return {
        _symbol(str(value)): f"{_symbol(str(value))}.{_exchange_symbol(str(value))[:2].upper()}"
        for value in query.parameters.get("assets", [])
    }


def _normalize_snapshot(
    rows: list[dict], query: BusinessQuery, *, datetime_cls: Any = datetime
) -> list[dict]:
    requested = _snapshot_assets(query)
    normalized = []
    for row in rows:
        code = str(_pick(row, "代码", "code") or "").strip()
        if requested and code not in requested:
            continue
        if not re.fullmatch(r"[0-9]{6}", code):
            continue
        market = _market_code(code)
        normalized.append(
            {
                "asset": requested.get(code, f"{code}.{market}"),
                "name": _pick(row, "名称", "name"),
                "price": _number(_pick(row, "最新价", "price")),
                "change_pct": _number(_pick(row, "涨跌幅", "change_pct")),
                "volume": _number(_pick(row, "成交量", "volume")),
                "turnover": _number(_pick(row, "成交额", "turnover")),
                "market_cap": _number(_pick(row, "总市值", "market_cap")),
                "pe_ttm": _number(_pick(row, "pe_ttm")),
                "pe_dynamic": _number(_pick(row, "市盈率-动态", "pe_dynamic")),
                "as_of": _pick(row, "as_of") or datetime_cls.now(UTC).isoformat(),
            }
        )
    return normalized


def _normalize_generic(rows: list[dict], query: BusinessQuery) -> list[dict]:
    asset = str(query.parameters.get("asset", "")).upper()
    normalized = []
    for source in rows:
        row = {"asset": asset}
        for key, value in source.items():
            row[str(key)] = value
        normalized.append(row)
    return normalized


def _normalize_activity(rows: list[dict], query: BusinessQuery) -> list[dict]:
    normalized = _normalize_generic(rows, query)
    for row in normalized:
        day = _date(_pick(row, "日期", "date"))
        if day is None:
            raise ProviderError("data_not_equivalent")
        try:
            date.fromisoformat(day)
        except ValueError:
            raise ProviderError("invalid_provider_date") from None
        row["date"] = day
        for output, source in {
            "main_net": "主力净流入-净额",
            "super_net": "超大单净流入-净额",
            "large_net": "大单净流入-净额",
            "medium_net": "中单净流入-净额",
            "small_net": "小单净流入-净额",
        }.items():
            value = row.get(source)
            row[output] = None if isinstance(value, bool) else _number(value)
    return normalized


def _normalize_financials(rows: list[dict], query: BusinessQuery) -> list[dict]:
    periods = query.parameters.get("periods", [])
    if type(periods) is int:
        dated = []
        for row in rows:
            period = _date(_pick(row, "报告期", "report_period"))
            if period is None:
                raise ProviderError("vendor_schema_invalid")
            try:
                parsed = date.fromisoformat(period)
            except (ValueError, TypeError):
                raise ProviderError("vendor_schema_invalid") from None
            dated.append((parsed, row))
        rows = [row for _period, row in sorted(dated, key=lambda item: item[0])[-periods:]]
    elif periods:
        selected = []
        for row in rows:
            period = _date(_pick(row, "报告期", "report_period"))
            if period is None:
                raise ProviderError("vendor_schema_invalid")
            if period in periods:
                selected.append(row)
        rows = selected
    normalized = _normalize_generic(rows, query)
    normalized = [
        {
            key: None if key != "asset" and isinstance(value, bool) else value
            for key, value in row.items()
        }
        for row in normalized
    ]
    for row in normalized:
        period = _pick(row, "报告期", "report_period", "报告日期", "截止日期")
        if period is not None:
            row["report_period"] = _date(period)
        row["revenue"] = _explicit_money(_pick(row, "营业总收入", "营业收入", "营收"))
        row["net_profit"] = _explicit_money(_pick(row, "净利润"))
        row["roe"] = _number(_pick(row, "净资产收益率", "净资产收益率(%)"))
        row["gross_profit_margin"] = _number(_pick(row, "销售毛利率", "毛利率", "销售毛利率(%)"))
    return normalized
