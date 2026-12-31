"""Native BusinessQuery fund provider (Eastmoney public fund + fail-closed gaps)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from core.observability import get_logger

from . import providers
from .contracts import BusinessQuery
from .provider_http import build_httpx_client_kwargs, log_provider_http_failure
from .providers import (
    ProviderError,
    Result,
    json_payload,
    numeric,
    response_bytes,
    valid_date,
)

log = get_logger(__name__)

_DATASET_ALIASES = {
    "nav": "fund_nav",
    "profile": "fund_profile",
    "distributions": "fund_distributions",
    "holdings": "fund_holdings",
    "fund_nav": "fund_nav",
    "fund_profile": "fund_profile",
    "fund_distributions": "fund_distributions",
    "fund_holdings": "fund_holdings",
}

PROFILE_FIELDS = {
    "基金全称",
    "基金简称",
    "基金代码",
    "基金类型",
    "发行日期",
    "成立日期/规模",
    "净资产规模",
    "份额规模",
    "基金管理人",
    "基金托管人",
    "基金经理人",
    "管理费率",
    "托管费率",
    "销售服务费率",
    "业绩比较基准",
    "跟踪标的",
}


def _original_text(value) -> str:
    return value.get_text(" ", strip=True)


def _profile_cell_text(cell) -> str:
    chunks = []
    for node in cell.descendants:
        if getattr(node, "name", None) in {"th", "td", "tr"}:
            break
        if isinstance(node, str) and node.strip():
            chunks.append(node.strip())
    return " ".join(chunks)


def _nav_observation(row, start_date: str | None, end_date: str | None) -> dict:
    if not isinstance(row, dict):
        raise ProviderError("invalid_nav_row")
    day = valid_date(row.get("FSRQ"))
    if start_date and not start_date <= day <= end_date:
        raise ProviderError("date_outside_requested_range")
    nav = numeric(row.get("DWJZ"), required=True)
    if nav is None or nav <= 0:
        raise ProviderError("invalid_unit_nav")
    distribution = row.get("FHSP")
    if distribution is not None and not isinstance(distribution, str):
        raise ProviderError("invalid_distribution_text")
    return {
        "date": day,
        "unit_nav": nav,
        "cumulative_nav": numeric(row.get("LJJZ")),
        "daily_change_pct": numeric(row.get("JZZZL")),
        "distribution_text": distribution,
    }


async def _fund_nav(
    client, code: str, start_date: str | None, end_date: str | None, limit: int, result: Result
):
    result.source_url = f"https://fundf10.eastmoney.com/jjjz_{code}.html"
    result.fields = {
        "date": {"unit": "date", "currency": None},
        "unit_nav": {"unit": "currency/share", "currency": None},
        "cumulative_nav": {"unit": "currency/share", "currency": None},
        "daily_change_pct": {"unit": "%", "currency": None},
        "distribution_text": {"unit": "provider original text", "currency": None},
    }
    result.missing = ["adjusted_total_return", "benchmark_timeseries", "verified_currency"]
    result.limitations = [
        "单位净值未复权；累计净值不是总回报指数。",
        "来源分页取完不代表市场全量数据已独立核实。",
        "首末观测区间净值变动不自动等于完整日历年度收益。",
    ]
    by_date: dict[str, dict] = {}
    pages_seen = set()
    received = 0
    first_page_size = None
    for page in range(1, providers.MAX_PAGES + 1):
        raw = await response_bytes(
            client,
            result,
            "https://api.fund.eastmoney.com/f10/lsjz",
            {
                "fundCode": code,
                "pageIndex": page,
                "pageSize": 100 if start_date else limit,
                "startDate": start_date or "",
                "endDate": end_date or "",
            },
            result.source_url,
        )
        payload = json_payload(raw)
        if payload.get("ErrCode") != 0 or not isinstance(payload.get("Data"), dict):
            raise ProviderError("nav_provider_schema")
        rows = payload["Data"].get("LSJZList")
        if not isinstance(rows, list):
            raise ProviderError("nav_rows_schema")
        total, actual_page, actual_size = (
            payload.get(key) for key in ("TotalCount", "PageIndex", "PageSize")
        )
        if (
            any(type(value) is not int for value in (total, actual_page, actual_size))
            or total < 0
            or actual_size < 1
            or actual_page != page
            or len(rows) > actual_size
        ):
            raise ProviderError("nav_pagination_schema")
        if result.provider_total is not None and total != result.provider_total:
            raise ProviderError("provider_total_changed")
        if first_page_size is not None and first_page_size != actual_size:
            raise ProviderError("provider_page_size_changed")
        first_page_size = actual_size
        result.provider_total = total
        fingerprint = hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
        if rows and fingerprint in pages_seen:
            raise ProviderError("repeated_page")
        pages_seen.add(fingerprint)
        if not rows and received < total:
            raise ProviderError("unexpected_empty_page")
        for raw_row in rows:
            row = _nav_observation(raw_row, start_date, end_date)
            if row["date"] in by_date:
                if by_date[row["date"]] != row:
                    del by_date[row["date"]]
                    result.rows = sorted(by_date.values(), key=lambda r: r["date"])
                    raise ProviderError("conflicting_duplicate_date")
                result.duplicates += 1
            else:
                if len(by_date) >= providers.MAX_ROWS:
                    raise ProviderError("row_limit")
                by_date[row["date"]] = row
            result.rows = sorted(by_date.values(), key=lambda r: r["date"])
        received += len(rows)
        if received > total:
            raise ProviderError("provider_count_exceeded")
        if not start_date:
            result.rows = result.rows[-limit:]
            result.status = "snapshot" if result.rows else "empty"
            result.limitations.append("旧limit查询仅最近一页、最多100条，不是完整历史。")
            return
        if received >= total:
            result.pagination_complete = True
            result.status = "complete" if result.rows else "empty"
            if result.duplicates:
                result.status = "partial"
                result.limitations.append(
                    f"相同重复日期已去重：{result.duplicates}条；唯一日期数小于供应商总量，覆盖无法确认。"
                )
            return
        if len(rows) != actual_size:
            raise ProviderError("short_page_before_total")
        if received >= providers.MAX_ROWS:
            raise ProviderError("row_limit")
    raise ProviderError("page_limit")


def _supplement_rows(dataset: str, result: Result, raw: bytes) -> None:
    from bs4 import BeautifulSoup

    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise ProviderError("supplement_encoding") from exc
    if dataset == "fund_holdings":
        match = re.search(r'\bcontent\s*:\s*("(?:\\.|[^"\\])*")', text)
        if not match:
            raise ProviderError("holdings_content_schema")
        try:
            text = json.loads(match[1])
        except ValueError as exc:
            raise ProviderError("holdings_content_invalid") from exc
    soup = BeautifulSoup(text, "html.parser")
    result.missing = ["benchmark_timeseries", "contract_download", "report_download"]
    result.limitations = ["仅已核实字段；原文缺失不补造。", "业绩比较基准文本不是基准时间序列。"]
    if dataset == "fund_profile":
        table = soup.select_one("table.info")
        if table is None:
            raise ProviderError("profile_table_missing")
        for heading in table.find_all("th"):
            label = _original_text(heading)
            cell = heading.find_next_sibling("td")
            if label in PROFILE_FIELDS and cell is not None:
                value = _profile_cell_text(cell)
                missing = not value or bool(
                    re.fullmatch(r"(?:-+|暂无数据)(?:[（(].*[）)])?", value.replace(" ", ""))
                )
                result.rows.append(
                    {"field": label, "value": None if missing else value, "original_value": value}
                )
                if missing:
                    result.missing.append(label)
        result.missing.extend(sorted(PROFILE_FIELDS - {row["field"] for row in result.rows}))
        result.limitations.append(
            "当前资料不是历史时点资料；前端/后端份额代码保留原文，不自动合并。"
        )
    elif dataset == "fund_distributions":
        for table in soup.find_all("table"):
            headings = [_original_text(h) for h in table.find_all("th")]
            if not all(
                key in headings for key in ["权益登记日", "除息日", "每10份分红", "分红发放日"]
            ):
                continue
            for tr in table.find_all("tr"):
                cells = [_original_text(td) for td in tr.find_all("td")]
                if not cells:
                    continue
                if len(cells) != len(headings):
                    raise ProviderError("distribution_row_schema")
                row = dict(zip(headings, cells, strict=True))
                for key in ("权益登记日", "除息日", "分红发放日"):
                    if row[key] not in {"", "--", "---"}:
                        valid_date(row[key])
                result.rows.append(row)
        if not result.rows and "暂无分红信息" not in soup.get_text():
            raise ProviderError("distribution_table_missing")
        result.fields["每10份分红"] = {
            "unit": "provider original text / 10 shares",
            "currency": None,
        }
        result.limitations.append("分红记录不等于已构建的分红再投资总回报序列；拆分数据未取得。")
        result.missing.extend(["split_history", "verified_currency"])
    else:
        for heading in soup.select("h4.t"):
            label = _original_text(heading)
            match = re.search(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", label)
            report_period = valid_date(match[0]) if match else None
            table = heading.find_next("table")
            if table is None:
                continue
            headings = [_original_text(h) for h in table.find_all("th")]
            normalized = [re.sub(r"\s+", "", h) for h in headings]
            if not any("股票代码" in h for h in normalized) or not any(
                "占净值比例" in h for h in normalized
            ):
                continue
            for tr in table.find_all("tr"):
                cells = [_original_text(td) for td in tr.find_all("td")]
                if not cells:
                    continue
                if len(cells) != len(headings):
                    raise ProviderError("holdings_row_schema")
                selected = {
                    h: cell
                    for h, normalized_h, cell in zip(headings, normalized, cells, strict=True)
                    if any(
                        key in normalized_h
                        for key in ["股票代码", "股票名称", "占净值比例", "持股数", "持仓市值"]
                    )
                }
                result.rows.append(
                    {"report_period": report_period, "report_label": label, **selected}
                )
            for heading_text, normalized_h in zip(headings, normalized, strict=True):
                if "万股" in normalized_h:
                    result.fields[heading_text] = {"unit": "万股", "currency": None}
                elif "万元" in normalized_h:
                    result.fields[heading_text] = {"unit": "万元", "currency": "CNY"}
                elif "占净值比例" in normalized_h:
                    result.fields[heading_text] = {"unit": "%", "currency": None}
        if not result.rows and not any(
            term in soup.get_text() for term in ["暂无数据", "暂无股票"]
        ):
            raise ProviderError("holdings_table_missing")
        result.limitations.append(
            "持仓报告期不是披露日期；topline=100，完整持仓覆盖未知；股数/市值保留原文万股/万元。"
        )
        result.missing.extend(["disclosure_date", "complete_holdings_coverage"])
    if len(result.rows) > providers.MAX_ROWS:
        result.rows = result.rows[: providers.MAX_ROWS]
        raise ProviderError("row_limit")
    if dataset == "fund_profile" and not result.rows:
        raise ProviderError("profile_fields_missing")
    result.status = "snapshot" if result.rows else "empty"


async def _supplement(client, dataset: str, code: str, year: int | None, result: Result) -> None:
    page = "jbgk" if dataset == "fund_profile" else "fhsp"
    result.source_url = f"https://fundf10.eastmoney.com/{page}_{code}.html"
    params = {}
    url = result.source_url
    if dataset == "fund_holdings":
        result.source_url = f"https://fundf10.eastmoney.com/ccmx_{code}.html"
        url = "https://fundf10.eastmoney.com/FundArchivesDatas.aspx"
        params = {
            "type": "jjcc",
            "code": code,
            "topline": "100",
            "year": str(year or ""),
            "month": "",
        }
    raw = await response_bytes(client, result, url, params, result.source_url)
    _supplement_rows(dataset, result, raw)


def _validate_fund_parameters(
    query: BusinessQuery,
) -> tuple[str, str, str | None, str | None, int | None, int]:
    params = query.parameters
    raw_dataset = params.get("dataset")
    dataset = _DATASET_ALIASES.get(str(raw_dataset or ""))
    if dataset is None:
        raise ProviderError("data_capability_unavailable")
    code = params.get("code")
    if not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code):
        raise ProviderError("invalid_asset")
    limit = params.get("limit", 30)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ProviderError("invalid_limit")
    start_date = params.get("start_date")
    end_date = params.get("end_date")
    if bool(start_date) != bool(end_date):
        raise ProviderError("invalid_date_range")
    if start_date and end_date:
        start, end = valid_date(start_date), valid_date(end_date)
        start_d, end_d = (
            datetime.strptime(start, "%Y-%m-%d").date(),
            datetime.strptime(end, "%Y-%m-%d").date(),
        )
        if dataset != "fund_nav" or start_d > end_d:
            raise ProviderError("invalid_date_range")
        if (end_d.year - start_d.year, end_d.month, end_d.day) > (10, start_d.month, start_d.day):
            raise ProviderError("workload_too_large")
    year = params.get("year")
    if year is not None and (
        type(year) is not int
        or dataset != "fund_holdings"
        or not 1990 <= year <= datetime.now(ZoneInfo("Asia/Shanghai")).year
    ):
        raise ProviderError("invalid_date_range")
    return dataset, code, start_date, end_date, year, limit


async def fetch(
    query: BusinessQuery,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Result:
    """Execute BusinessQuery(capability='fund_data') cleanly via Eastmoney Fund or fail closed."""
    result = Result(provider_id=query.source or "eastmoney_fund")
    if query.parameters.get("question") and query.source in {"auto", "eastmoney_fund"}:
        result.status = "failed"
        result.limitations = ["data_capability_unavailable"]
        return result
    try:
        dataset, code, start_date, end_date, year, limit = _validate_fund_parameters(query)
    except ProviderError as exc:
        result.status = "failed"
        result.limitations = [str(exc)]
        return result

    started = time.perf_counter()
    try:
        async with asyncio.timeout(providers.DEADLINE):
            async with httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=float(providers.DEADLINE),
                    transport=transport,
                    follow_redirects=False,
                    strip_proxy=True,
                    headers={
                        "User-Agent": "Research Workbench-Research/1.0",
                        "Accept": "application/json,text/html",
                    },
                )
            ) as client:
                if dataset == "fund_nav":
                    await _fund_nav(client, code, start_date, end_date, limit, result)
                else:
                    await _supplement(client, dataset, code, year, result)
    except asyncio.CancelledError:
        log.info("datahub_fund_cancelled", dataset=dataset)
        raise
    except (ProviderError, httpx.HTTPError, TimeoutError) as exc:
        reason = (
            str(exc)
            if isinstance(exc, ProviderError)
            else "deadline" if isinstance(exc, TimeoutError) else "transport_error"
        )
        result.status = "partial" if result.rows else "failed"
        result.pagination_complete = False
        result.limitations.append(reason)
        log_provider_http_failure(
            log,
            "datahub_fund_incomplete",
            provider=result.provider_id or "eastmoney_fund",
            exc=exc,
            started_at=started,
            dataset=dataset,
            reason=reason,
        )
    if dataset == "fund_nav":
        result.as_of = max((row["date"] for row in result.rows), default=None)
    elif dataset == "fund_holdings":
        result.as_of = max(
            (row["report_period"] for row in result.rows if row.get("report_period")), default=None
        )
    for row in result.rows:
        for key in row:
            result.fields.setdefault(key, {"unit": None, "currency": None})
    return result
