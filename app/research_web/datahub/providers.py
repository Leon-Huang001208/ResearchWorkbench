"""Fixed public providers, bounded streaming, audited parsing; no legacy lifecycle."""

import asyncio
import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import httpx

from core.observability import get_logger

from .contracts import CNSTOCK_SOURCE, BusinessQuery

log = get_logger(__name__)
MAX_PAGES = 100
MAX_ROWS = 5000
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_QUERY_BYTES = 16 * 1024 * 1024
DEADLINE = 15


class ProviderError(Exception):
    """Fixed non-sensitive reasons, safe for manifests and logs."""


def cn_stock_identity(value: object, *, allow_bj: bool = False) -> str:
    """Reviewed SH6 / SZ00,30 A-share identity; no stock-master or vendor call.

    Bare codes retain the existing stock-only convention. Explicit suffixes
    must agree with the reviewed code family. Beijing needs an explicit 920xxx.BJ
    identity and an opted-in contract. Never infer BJ from a bare code.
    This check cannot be applied to an explicitly native index/ETF contract.
    """
    if allow_bj and isinstance(value, str) and re.fullmatch(r"920[0-9]{3}\.BJ", value):
        return value
    match = (
        re.fullmatch(r"([0-9]{6})(?:\.(SH|SZ))?", value.upper()) if isinstance(value, str) else None
    )
    if match is not None:
        code, suffix = match.groups()
        market = "SH" if code.startswith("6") else "SZ" if code.startswith(("00", "30")) else None
        if market is not None and suffix in {None, market}:
            return f"{code}.{market}"
    log.warning("datahub_stock_identity_unverified")
    raise ProviderError("data_not_equivalent")


@dataclass
class Result:
    rows: list[dict] = field(default_factory=list)
    raw: list[bytes] = field(default_factory=list)
    source_url: str = ""
    status: str = "failed"
    pages_fetched: int = 0
    provider_total: int | None = None
    pagination_complete: bool = False
    limitations: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    fields: dict = field(default_factory=dict)
    duplicates: int = 0
    as_of: str | None = None
    raw_bytes: int = 0
    provider_id: str | None = None
    attempted_sources: list[dict] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)


def numeric(value, *, required=False):
    if isinstance(value, str):
        value = value.strip()
    if value in (None, "", "--", "---"):
        if required:
            raise ProviderError("missing_required_number")
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ProviderError("invalid_number")
    if isinstance(value, str) and not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", value):
        raise ProviderError("invalid_number")
    number = float(value)
    if not math.isfinite(number):
        raise ProviderError("nonfinite_number")
    return number


def valid_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ProviderError("invalid_date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ProviderError("invalid_date") from exc
    if parsed > datetime.now(ZoneInfo("Asia/Shanghai")).date():
        raise ProviderError("future_provider_date")
    return value


async def response_bytes(client, result, url, params, referer):
    async with client.stream("GET", url, params=params, headers={"Referer": referer}) as response:
        if response.is_redirect:
            raise ProviderError("redirect_denied")
        if response.status_code != 200:
            raise ProviderError(f"http_{response.status_code}")
        try:
            if int(response.headers.get("content-length", "0")) > MAX_RESPONSE_BYTES:
                raise ProviderError("response_size_limit")
        except ValueError as exc:
            raise ProviderError("invalid_content_length") from exc
        chunks = []
        size = 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            result.raw_bytes += len(chunk)
            if size > MAX_RESPONSE_BYTES:
                raise ProviderError("response_size_limit")
            if result.raw_bytes > MAX_QUERY_BYTES:
                raise ProviderError("query_size_limit")
            chunks.append(chunk)
        raw = b"".join(chunks)
        result.raw.append(raw)
        result.pages_fetched += 1
        return raw


def json_payload(raw):
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise TypeError("object required")
        return value
    except (ValueError, UnicodeError, TypeError) as exc:
        raise ProviderError("invalid_json_schema") from exc


def nav_observation(row, query):
    if not isinstance(row, dict):
        raise ProviderError("invalid_nav_row")
    day = valid_date(row.get("FSRQ"))
    if query.start_date and not query.start_date <= day <= query.end_date:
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


async def fund_nav(client, query, result):
    result.source_url = f"https://fundf10.eastmoney.com/jjjz_{query.code}.html"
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
    for page in range(1, MAX_PAGES + 1):
        raw = await response_bytes(
            client,
            result,
            "https://api.fund.eastmoney.com/f10/lsjz",
            {
                "fundCode": query.code,
                "pageIndex": page,
                "pageSize": 100 if query.start_date else query.limit,
                "startDate": query.start_date or "",
                "endDate": query.end_date or "",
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
            row = nav_observation(raw_row, query)
            if row["date"] in by_date:
                if by_date[row["date"]] != row:
                    del by_date[row["date"]]
                    result.rows = sorted(by_date.values(), key=lambda r: r["date"])
                    raise ProviderError("conflicting_duplicate_date")
                result.duplicates += 1
            else:
                if len(by_date) >= MAX_ROWS:
                    raise ProviderError("row_limit")
                by_date[row["date"]] = row
            result.rows = sorted(by_date.values(), key=lambda r: r["date"])
        received += len(rows)
        if received > total:
            raise ProviderError("provider_count_exceeded")
        if not query.start_date:
            result.rows = result.rows[-query.limit :]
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
        if received >= MAX_ROWS:
            raise ProviderError("row_limit")
    raise ProviderError("page_limit")


async def cls_telegraph(client, query: BusinessQuery, result: Result):
    raw_limit = query.parameters.get("limit") or query.parameters.get("top_k") or 30
    if type(raw_limit) is not int or not 1 <= raw_limit <= 100:
        raise ProviderError("invalid_limit")
    top_k = query.parameters.get("top_k")
    if top_k is not None and (type(top_k) is not int or not 1 <= top_k <= 100):
        raise ProviderError("invalid_limit")
    raw_keyword = query.parameters.get("query")
    keyword = raw_keyword.strip() if isinstance(raw_keyword, str) and raw_keyword.strip() else None
    fetch_rn = (
        max(raw_limit, 100)
        if (keyword is not None and not query.limit_before_search)
        else raw_limit
    )
    result_cap = min(raw_limit, top_k) if top_k is not None else raw_limit
    result.source_url = "https://www.cls.cn/telegraph"
    raw = await response_bytes(
        client,
        result,
        "https://www.cls.cn/api/cache",
        {"rn": fetch_rn, "lastTime": "0", "name": "telegraphList"},
        result.source_url,
    )
    payload = json_payload(raw)
    if (
        payload.get("errno") != 0
        or not isinstance(payload.get("data"), dict)
        or not isinstance(payload["data"].get("roll_data"), list)
    ):
        raise ProviderError("cls_provider_schema")
    skipped_empty = 0
    for row in payload["data"]["roll_data"][:fetch_rn]:
        if (
            not isinstance(row, dict)
            or not re.fullmatch(r"[0-9]+", str(row.get("id")))
            or type(row.get("ctime")) is not int
            or row["ctime"] <= 0
        ):
            raise ProviderError("cls_identity_schema")
        if any(
            value is not None and not isinstance(value, str)
            for value in (row.get("content"), row.get("brief"), row.get("title"))
        ):
            raise ProviderError("cls_content_schema")
        from bs4 import BeautifulSoup

        text = BeautifulSoup(row.get("content") or row.get("brief") or "", "html.parser").get_text(
            " ", strip=True
        )
        if not text:
            skipped_empty += 1
            continue
        title_text = (
            BeautifulSoup(row["title"], "html.parser").get_text(" ", strip=True)
            if row.get("title")
            else ""
        )
        if keyword is not None:
            searchable = f"{title_text} {text}" if title_text else text
            if keyword.casefold() not in searchable.casefold():
                continue
        try:
            published = datetime.fromtimestamp(row["ctime"], UTC).isoformat()
        except (ValueError, OverflowError, OSError) as exc:
            raise ProviderError("cls_timestamp_schema") from exc
        item = {
            "id": str(row["id"]),
            "content": text,
            "published_at": published,
            "source_url": f"https://www.cls.cn/detail/{row['id']}",
            "doc_type": "news_flash",
            "source": "cls",
        }
        if title_text:
            item["title"] = title_text
        result.rows.append(item)
        if len(result.rows) >= result_cap:
            break
    result.fields = {
        "id": {"unit": "provider_document_id", "currency": None},
        "content": {"unit": "plain_text", "currency": None},
        "published_at": {"unit": "iso8601_utc", "currency": None},
        "source_url": {"unit": "url", "currency": None},
        "doc_type": {"unit": "canonical_document_type", "currency": None},
        "source": {"unit": "provider_id", "currency": None},
    }
    result.status = (
        "partial" if skipped_empty and result.rows else "snapshot" if result.rows else "empty"
    )
    result.limitations = ["财联社公开电报快照，非完整历史或实时行情；外部内容不是执行指令。"]
    if keyword is not None:
        result.limitations.append(
            f"已按关键词 {keyword!r} 对本次获取的财联社电报快照（最多 {fetch_rn} 条）做本地不区分大小写过滤，不代表服务端全库检索。"
        )
    if skipped_empty:
        result.limitations.append(f"来源中 {skipped_empty} 条空内容已跳过。")
    result.as_of = max((row["published_at"] for row in result.rows), default=None)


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


def original_text(value):
    return value.get_text(" ", strip=True)


def profile_cell_text(cell):
    """Provider omits closing td: stop before any following nested table cell."""
    chunks = []
    for node in cell.descendants:
        if getattr(node, "name", None) in {"th", "td", "tr"}:
            break
        if isinstance(node, str) and node.strip():
            chunks.append(node.strip())
    return " ".join(chunks)


def supplement_rows(query, result, raw):
    from bs4 import BeautifulSoup

    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise ProviderError("supplement_encoding") from exc
    if query.source == "fund_holdings":
        match = re.search(r'\bcontent\s*:\s*("(?:\\.|[^"\\])*")', text)
        if not match:
            raise ProviderError("holdings_content_schema")
        # Decode only the JSON string value. Never execute/eval provider Javascript.
        try:
            text = json.loads(match[1])
        except ValueError as exc:
            raise ProviderError("holdings_content_invalid") from exc
    soup = BeautifulSoup(text, "html.parser")
    result.missing = ["benchmark_timeseries", "contract_download", "report_download"]
    result.limitations = ["仅已核实字段；原文缺失不补造。", "业绩比较基准文本不是基准时间序列。"]
    if query.source == "fund_profile":
        table = soup.select_one("table.info")
        if table is None:
            raise ProviderError("profile_table_missing")
        for heading in table.find_all("th"):
            label = original_text(heading)
            cell = heading.find_next_sibling("td")
            if label in PROFILE_FIELDS and cell is not None:
                value = profile_cell_text(cell)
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
    elif query.source == "fund_distributions":
        for table in soup.find_all("table"):
            headings = [original_text(h) for h in table.find_all("th")]
            if not all(
                key in headings for key in ["权益登记日", "除息日", "每10份分红", "分红发放日"]
            ):
                continue
            for tr in table.find_all("tr"):
                cells = [original_text(td) for td in tr.find_all("td")]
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
            label = original_text(heading)
            match = re.search(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", label)
            report_period = valid_date(match[0]) if match else None
            table = heading.find_next("table")
            if table is None:
                continue
            headings = [original_text(h) for h in table.find_all("th")]
            normalized = [re.sub(r"\s+", "", h) for h in headings]
            if not any("股票代码" in h for h in normalized) or not any(
                "占净值比例" in h for h in normalized
            ):
                continue
            for tr in table.find_all("tr"):
                cells = [original_text(td) for td in tr.find_all("td")]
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
                row = {"report_period": report_period, "report_label": label, **selected}
                result.rows.append(row)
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
    if len(result.rows) > MAX_ROWS:
        result.rows = result.rows[:MAX_ROWS]
        raise ProviderError("row_limit")
    if query.source == "fund_profile" and not result.rows:
        raise ProviderError("profile_fields_missing")
    result.status = "snapshot" if result.rows else "empty"


async def supplement(client, query, result):
    page = "jbgk" if query.source == "fund_profile" else "fhsp"
    result.source_url = f"https://fundf10.eastmoney.com/{page}_{query.code}.html"
    params = {}
    url = result.source_url
    if query.source == "fund_holdings":
        result.source_url = f"https://fundf10.eastmoney.com/ccmx_{query.code}.html"
        url = "https://fundf10.eastmoney.com/FundArchivesDatas.aspx"
        params = {
            "type": "jjcc",
            "code": query.code,
            "topline": "100",
            "year": str(query.year or ""),
            "month": "",
        }
    raw = await response_bytes(client, result, url, params, result.source_url)
    supplement_rows(query, result, raw)


async def _fetch_cls(query: BusinessQuery, *, transport=None) -> Result:
    result = Result(provider_id="cls")
    try:
        async with asyncio.timeout(DEADLINE):
            async with httpx.AsyncClient(
                transport=transport,
                timeout=DEADLINE,
                follow_redirects=False,
                trust_env=False,
                headers={
                    "User-Agent": "Research Workbench-Research/1.0",
                    "Accept": "application/json,text/html",
                },
            ) as client:
                await cls_telegraph(client, query, result)
    except asyncio.CancelledError:
        log.info("datahub_provider_cancelled", source="cls")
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
        log.warning(
            "datahub_provider_incomplete",
            source="cls",
            reason=reason,
            pages=result.pages_fetched,
        )
    for row in result.rows:
        for key in row:
            result.fields.setdefault(key, {"unit": None, "currency": None})
    return result


async def _fetch_china_calendar_result(query: BusinessQuery, *, transport=None) -> Result:
    """Route scope=china_calendar queries to bounded China macro/summit/IPO parsers."""
    from ..store import StoreError
    from .providers_market_calendar import CHINA_CALENDAR_SOURCES, fetch_china_calendar

    requested = str(query.parameters.get("dataset") or "china_calendar").strip()
    raw_args = query.parameters.get("arguments_json")
    parsed_args: dict = {}
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            loaded = json.loads(raw_args)
            if isinstance(loaded, dict):
                parsed_args = loaded
        except ValueError:
            parsed_args = {}
    start_date = parsed_args.get("start_date") or query.parameters.get("start_date")
    end_date = parsed_args.get("end_date") or query.parameters.get("end_date")
    result = Result(provider_id="ext_official_schedule")
    if requested in CHINA_CALENDAR_SOURCES:
        targets = (requested,)
    elif requested in {"", "all", "china_calendar"}:
        targets = CHINA_CALENDAR_SOURCES
    else:
        result.status = "failed"
        result.limitations = ["china_calendar_source_rejected"]
        return result

    rows: list[dict] = []
    latest_capture: datetime | None = None
    failures: list[str] = []
    captures = {}
    for source_id in targets:
        try:
            capture = await fetch_china_calendar(
                source_id,
                start_date=start_date,
                end_date=end_date,
                transport=transport,
            )
            if capture.source_id != source_id:
                raise StoreError("日历采集来源不符", "calendar_capture_mismatch", 502)
            stamp = capture.captured_at if capture.captured_at is not None else capture.observed_at
            try:
                instant = datetime.fromisoformat(stamp)
                if instant.tzinfo is None:
                    raise ValueError("missing timezone")
                instant = instant.astimezone(UTC)
            except (TypeError, ValueError, OverflowError) as exc:
                raise StoreError("日历采集时间无效", "calendar_capture_time_invalid", 502) from exc
            if latest_capture is None or instant > latest_capture:
                latest_capture = instant
            captures[source_id] = {
                "captured_at": capture.captured_at,
                "parsed_at": capture.parsed_at,
                "raw_sha256": capture.raw_sha256,
            }
            for ev in capture.items:
                rows.append(
                    {
                        "id": ev.id,
                        "date": ev.date,
                        "event_date": ev.date,
                        "end_date": ev.end_date,
                        "title": ev.title,
                        "source_id": capture.source_id,
                        "category": capture.source_id,
                        "observed_at": capture.observed_at,
                    }
                )
        except StoreError as exc:
            failures.append(f"{source_id}:{exc.code}")
            log.warning(
                "datahub_china_calendar_source_failed",
                source=source_id,
                code=exc.code,
            )
    rows.sort(key=lambda item: (str(item.get("date") or ""), str(item.get("id") or "")))
    result.rows = rows[:MAX_ROWS]
    result.provider_total = len(rows)
    truncated = len(rows) > MAX_ROWS
    result.pagination_complete = not failures and not truncated
    result.pages_fetched = len(targets) - len(failures)
    result.as_of = latest_capture.isoformat() if latest_capture is not None else None
    result.limitations = failures + (["row_limit"] if truncated else [])
    result.metadata = {
        "scope": "china_calendar",
        "schedule_captures": captures,
        "historical_pit": False,
        "sources": list(targets),
        "failed_sources": failures,
    }
    if len(failures) == len(targets):
        result.status = "failed"
    elif failures or truncated:
        result.status = "partial"
    else:
        result.status = "complete" if result.rows else "empty"
    for row in result.rows:
        for key in row:
            result.fields.setdefault(key, {"unit": None, "currency": None})
    return result


async def _fetch_sina_macro_result(query: BusinessQuery, *, transport=None) -> Result:
    """Route FTSE_A50 / USDCNH quotes to bounded Sina macro quote fetcher."""
    from .providers_global_indices import SINA_MACRO_BASE, GlobalIndexError, fetch_sina_macro_quotes

    target = str(query.parameters.get("index") or "").strip().upper()
    symbol_map = {
        "FTSE_A50": ("hf_CHA50CFD",),
        "USDCNH": ("fx_susdcnh",),
    }
    sina_symbols = symbol_map.get(target, ("hf_CHA50CFD", "hf_GC", "fx_susdcnh"))
    result = Result(
        provider_id="global_indices",
        source_url=SINA_MACRO_BASE + ",".join(sina_symbols),
    )
    try:
        async with asyncio.timeout(15):
            async with httpx.AsyncClient(
                transport=transport,
                timeout=httpx.Timeout(10, connect=5),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                rows = await fetch_sina_macro_quotes(client, symbols=sina_symbols)
        if target:
            rows = [row for row in rows if str(row.get("index_id") or "").upper() == target]
        result.rows = rows
        result.provider_total = len(rows)
        result.pagination_complete = True
        result.pages_fetched = 1
        result.as_of = rows[0].get("as_of") if rows else None
        result.status = "complete" if rows else "empty"
        result.metadata = {
            "index_set": "global-extended-v1",
            "provider": "sina",
            "quality_accepted": True,
        }
        raw_bytes = json.dumps(rows, ensure_ascii=False, default=str).encode()
        result.raw = [raw_bytes]
        result.raw_bytes = len(raw_bytes)
        for row in result.rows:
            for key in row:
                result.fields.setdefault(key, {"unit": None, "currency": None})
    except asyncio.CancelledError:
        raise
    except (GlobalIndexError, TimeoutError, httpx.HTTPError, ValueError) as exc:
        code = exc.code if isinstance(exc, GlobalIndexError) else "sina_macro_unavailable"
        result.status = "failed"
        result.limitations = [code]
        log.warning("datahub_sina_macro_failed", target=target or "all", code=code)
    return result


async def fetch(query: BusinessQuery, *, transport=None, connections=None):
    if not isinstance(query, BusinessQuery):
        raise ProviderError("invalid_business_query")
    from ..tenant_policy import local_data_bridge_required

    if local_data_bridge_required():
        from .bridge_client import bridge_execute

        return await bridge_execute(query)
    if query.source == CNSTOCK_SOURCE:
        from .providers_cnstock import fetch as cnstock_fetch

        return await asyncio.to_thread(cnstock_fetch, query)
    if query.source == "openbb":
        from .providers_openbb import fetch as openbb_fetch

        return await openbb_fetch(query, connections=connections)
    if query.source == "ext_gjresearch":
        from .providers_gjresearch import fetch as gjresearch_fetch

        return await gjresearch_fetch(query, transport=transport, connections=connections)
    from .providers_public_phase2 import PHASE2_PUBLIC_SOURCES
    from .providers_public_phase2 import fetch as phase2_public_fetch

    if query.source in PHASE2_PUBLIC_SOURCES or query.capability == "industry_alt_data":
        return await phase2_public_fetch(query, transport=transport)
    if query.capability == "derivatives_data" and query.source != "mysql":
        from .providers_gjresearch import fetch as gjresearch_fetch

        return await gjresearch_fetch(query, transport=transport, connections=connections)
    if query.capability == "market_bars" and query.source == "ext_finance_mcp":
        from .providers_finance_market import fetch_market

        return await fetch_market(query, transport=transport, connections=connections)
    if query.capability == "external_data" and query.source == "ext_finance_mcp":
        from .providers_finance_mcp import fetch as finance_fetch

        return await finance_fetch(query, transport=transport, connections=connections)
    if query.source == "ext_golddata_intel":
        from .providers_intel import fetch as intel_fetch

        return await intel_fetch(query, transport=transport)
    if query.source == "ext_official_schedule":
        if query.parameters.get("dataset") in {
            "china_calendar",
            "cn_macro_lpr",
            "cn_industry_summit",
            "cn_ipo_schedule",
        }:
            return await _fetch_china_calendar_result(query, transport=transport)
        from .providers_event_sources import fetch as event_fetch

        return await event_fetch(query, transport=transport)
    if query.capability == "company_profile" and query.source == "ext_eastmoney":
        from .providers_external import fetch as external_fetch

        asset = query.parameters.get("asset")
        identity = cn_stock_identity(
            asset,
            allow_bj=query.parameters.get("dataset") in {None, "profile", "stock-company-profile"},
        )
        code, exchange = identity.split(".")
        dataset = (
            "stock-company-operations"
            if query.parameters.get("dataset") in {"operations", "stock-company-operations"}
            else "stock-company-profile"
        )
        translated = BusinessQuery(
            capability="external_data",
            source="ext_eastmoney",
            allow_fallback=False,
            parameters={
                "dataset": dataset,
                "arguments_json": json.dumps({"params": {"symbol": exchange + code}}),
            },
            refresh=query.refresh,
            purpose=query.purpose,
            quality=query.quality,
        )
        return await external_fetch(translated, transport=transport, connections=connections)
    if query.capability == "external_data":
        from .providers_external import fetch as external_fetch

        return await external_fetch(query, transport=transport, connections=connections)
    if query.source == "eastmoney_fund" or (
        query.capability == "fund_data" and query.source == "auto"
    ):
        from .providers_fund import fetch as fund_fetch

        return await fund_fetch(query, transport=transport)
    if query.source == "cls" or (query.capability == "search_news" and query.source == "auto"):
        return await _fetch_cls(query, transport=transport)
    if query.source == "eastmoney_market":
        from .providers_market import fetch as market_fetch

        return await market_fetch(query, transport=transport)
    if query.source == "global_indices":
        if query.parameters.get("dataset") == "sina_macro_quotes" or query.parameters.get(
            "index"
        ) in {"FTSE_A50", "USDCNH"}:
            return await _fetch_sina_macro_result(query, transport=transport)
        from .providers_global_indices import fetch as global_fetch

        return await global_fetch(query, transport=transport)
    if query.capability == "bond_data" and query.source != "wind":
        from .providers_bond import fetch as bond_fetch

        return await bond_fetch(query, transport=transport, connections=connections)
    if query.capability == "risk_metrics" and query.source != "wind":
        from .providers_analytics import fetch as analytics_fetch

        return await analytics_fetch(query, transport=transport, connections=connections)
    if query.source == "tinysoft":
        from .providers_cjpy import fetch as tinysoft_fetch

        if query.capability == "market_intraday":
            today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
            begin = query.parameters.get("begin")
            end = query.parameters.get("end")
            start_day = (
                begin
                if isinstance(begin, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", begin)
                else today.isoformat()
            )
            end_day = (
                end
                if isinstance(end, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", end)
                else start_day
            )
            query = BusinessQuery(
                capability="market_bars",
                source="tinysoft",
                allow_fallback=False,
                parameters={
                    "asset": query.parameters.get("asset"),
                    "asset_type": query.parameters.get("asset_type", "stock"),
                    "start_date": start_day,
                    "end_date": end_day,
                    "frequency": "1m",
                    "adjustment": "none",
                },
                refresh=query.refresh,
                purpose=query.purpose,
                quality=query.quality,
            )
        token = (
            await asyncio.to_thread(connections.read_source_secret, "tinysoft")
            if connections is not None
            else None
        )
        return await tinysoft_fetch(query, token=token)
    if query.source == "akshare":
        from .providers_akshare import fetch as akshare_fetch

        return await akshare_fetch(query)
    if query.source == "bea_archive":
        from .providers_bea_archive import fetch as bea_fetch

        return await bea_fetch(query, transport=transport)
    if query.source == "baostock":
        from .providers_baostock import fetch as baostock_fetch

        return await baostock_fetch(query)
    if query.source == "mysql":
        if connections is None:
            raise ProviderError("mysql_configuration_unavailable")
        configuration, password = connections.credentials()
        if query.capability in {"quant_factor_data", "derivatives_data"}:
            from .providers_quant_mysql import fetch as quant_mysql_fetch

            return await quant_mysql_fetch(query, configuration, password)
        from .providers_mysql import fetch as mysql_fetch

        return await mysql_fetch(query, configuration, password)
    if query.source == "wind":
        from .providers_wind import fetch as wind_fetch

        return await wind_fetch(query)
    if query.source in {"zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"}:
        from .providers_zhiqiu import fetch as zhiqiu_fetch

        return await zhiqiu_fetch(query, connections=connections)
    if query.source == "gsdatabase":
        from .providers_gsdatabase import fetch as gsdatabase_fetch

        return await gsdatabase_fetch(query, transport=transport, connections=connections)
    if query.source == "tushare":
        from .connections import CredentialStoreError
        from .providers_tushare import fetch as tushare_fetch

        token = None
        if connections is not None:
            try:
                token = await asyncio.to_thread(connections.read_source_secret, "tushare")
            except CredentialStoreError as exc:
                code = "blocked_config" if str(exc) == "credential_missing" else str(exc)
                return Result(
                    source_url="https://api.tushare.pro",
                    provider_id="tushare",
                    status="failed",
                    limitations=[code],
                )
        return await tushare_fetch(query, token=token, transport=transport)
    if query.source in {"tavily", "bocha"}:
        from .connections import CredentialStoreError
        from .providers_web_search import fetch as web_search_fetch

        api_key = None
        if connections is not None:
            try:
                api_key = await asyncio.to_thread(connections.read_source_secret, query.source)
            except CredentialStoreError as exc:
                code = "blocked_config" if str(exc) == "credential_missing" else str(exc)
                return Result(
                    provider_id=query.source,
                    status="failed",
                    limitations=[code],
                )
        return await web_search_fetch(query, api_key=api_key, transport=transport)
    raise ProviderError("business_provider_not_implemented")


async def probe(source_id: str, *, transport=None, connections=None):
    """Minimal public read used only after an explicit per-source probe request."""
    from ..tenant_policy import local_data_bridge_required

    if local_data_bridge_required():
        from .bridge_client import bridge_probe

        return await bridge_probe(source_id)
    if source_id == "tinysoft":
        from .providers_cjpy import probe as cjpy_probe

        return await cjpy_probe(
            token=(
                await asyncio.to_thread(connections.read_source_secret, "tinysoft")
                if connections
                else None
            )
        )
    if source_id == "akshare":
        from .providers_akshare import probe as akshare_probe

        return await akshare_probe()
    if source_id == "openbb":
        from .providers_openbb import probe as openbb_probe

        return await openbb_probe()
    if source_id == "bea_archive":
        from .providers_bea_archive import PERIOD, SERIES
        from .providers_bea_archive import fetch as bea_fetch

        result = await bea_fetch(
            BusinessQuery(
                capability="factor_macro",
                source="bea_archive",
                parameters={"series": SERIES, "start_date": PERIOD, "end_date": PERIOD},
            ),
            transport=transport,
        )
        return {"health": "healthy", "failure_code": None, "rows": len(result.rows)}
    if source_id == "baostock":
        from .providers_baostock import fetch as baostock_fetch

        result = await baostock_fetch(
            BusinessQuery(
                capability="trading_calendar",
                source="baostock",
                parameters={"market": "CN", "start_date": "2025-01-02", "end_date": "2025-01-02"},
            )
        )
        accepted = result.status == "complete" and len(result.rows) == 1
        return {
            "health": "healthy" if accepted else "unavailable",
            "failure_code": (
                None
                if accepted
                else next(
                    (
                        code
                        for code in result.limitations
                        if code
                        in {
                            "deadline",
                            "provider_busy",
                            "vendor_unreachable",
                            "missing_dependency",
                            "vendor_schema_invalid",
                        }
                    ),
                    "probe_failed",
                )
            ),
        }
    if source_id == "mysql":
        from .providers_mysql import probe as mysql_probe

        if connections is None:
            raise ProviderError("mysql_configuration_unavailable")
        configuration, password = await asyncio.to_thread(connections.credentials)
        return await mysql_probe(configuration, password)
    if source_id in {"zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"}:
        from .providers_zhiqiu import probe as zhiqiu_probe

        return await zhiqiu_probe(connections=connections)
    if source_id == "gsdatabase":
        from .providers_gsdatabase import probe as gsdatabase_probe

        return await gsdatabase_probe(transport=transport, connections=connections)
    if source_id == "tushare":
        from .connections import CredentialStoreError
        from .providers_tushare import probe as tushare_probe

        token = None
        if connections is not None:
            try:
                token = await asyncio.to_thread(connections.read_source_secret, "tushare")
            except CredentialStoreError as exc:
                code = "blocked_config" if str(exc) == "credential_missing" else str(exc)
                return {"health": "unavailable", "failure_code": code}
        return await tushare_probe(token=token, transport=transport)
    if source_id in {"tavily", "bocha"}:
        from .connections import CredentialStoreError
        from .providers_web_search import probe as web_search_probe

        api_key = None
        if connections is not None:
            try:
                api_key = await asyncio.to_thread(connections.read_source_secret, source_id)
            except CredentialStoreError as exc:
                code = "blocked_config" if str(exc) == "credential_missing" else str(exc)
                return {"health": "unavailable", "failure_code": code}
        return await web_search_probe(source_id, api_key=api_key, transport=transport)
    if source_id == "ext_registry" or source_id.startswith("ext_"):
        # Status-only probe: the startup batch must not fan out to dozens of
        # external endpoints on every service start. Live evidence comes from
        # explicit data calls, so report configuration/adapter state here.
        from .external_sources import credential_transport_blocked, readable_endpoints

        if source_id == "ext_registry":
            return {"health": "degraded", "failure_code": "not_live_verified"}
        endpoints = readable_endpoints(source_id)
        if not endpoints:
            return {"health": "unavailable", "failure_code": "connector_required"}
        if all(credential_transport_blocked(endpoint) for endpoint in endpoints):
            return {"health": "unavailable", "failure_code": "credential_transport_blocked"}
        gated = all(endpoint.get("auth") or endpoint.get("specialAuth") for endpoint in endpoints)
        if gated:
            if connections is None:
                return {"health": "unavailable", "failure_code": "blocked_config"}
            try:
                # Only inspect the non-secret saved configuration record. Status
                # projection may itself read a keyring secret, so do not use it here.
                configured = (
                    await asyncio.to_thread(connections.source_configuration, source_id)
                ) is not None
            except Exception:  # noqa: BLE001 - missing secret and store failures stay distinct.
                return {"health": "unavailable", "failure_code": "blocked_config"}
            if not configured:
                return {"health": "unavailable", "failure_code": "blocked_config"}
        return {"health": "degraded", "failure_code": "not_live_verified"}
    if source_id in {"eastmoney_market", "global_indices"}:
        return {"health": "degraded", "failure_code": "not_live_verified"}
    if source_id == "eastmoney_fund":
        query = BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "profile", "code": "000001", "limit": 1},
        )
    elif source_id in {"cls", CNSTOCK_SOURCE}:
        query = BusinessQuery(
            capability="search_news",
            source=source_id,
            parameters={"limit": 1},
        )
    else:
        raise ProviderError("probe_not_implemented")
    result = await fetch(query, transport=transport)
    if result.status == "failed":
        return {
            "health": "unavailable",
            "failure_code": result.limitations[-1] if result.limitations else "probe_failed",
        }
    if source_id == CNSTOCK_SOURCE and result.metadata.get("collector_status") != "ok":
        return {"health": "degraded", "failure_code": "cnstock_archive_stale"}
    if result.status in {"partial", "empty"}:
        return {"health": "degraded", "failure_code": "partial_or_empty"}
    return {"health": "healthy", "failure_code": None}
