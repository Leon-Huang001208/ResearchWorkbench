"""Shared constants, parsing helpers, PDF download, and result packaging for Zhiqiu."""

from __future__ import annotations

import html
import json
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ..connections import CredentialStoreError
from ..contracts import BusinessQuery
from ..providers import MAX_QUERY_BYTES, ProviderError, Result
from ..zhiqiu_client.exceptions import ZhiQiuError
from ..zhiqiu_client.pool import ZhiQiuAccountPool

ZHIQIU_SOURCES = frozenset({"zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"})
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
MAX_PDF_BYTES = MAX_QUERY_BYTES
MAX_SEARCH_LIMIT = 50
DEFAULT_SEARCH_LIMIT = 20

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_BLOCK_BREAK_RE = re.compile(r"</?(?:p|div|br|li|h[1-6]|tr)[^>]*>", re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_STKCODE_RE = re.compile(r"\b(\d{6})\b")
_ENTITY_STOCK_RE = re.compile(
    r"^(?:\d{6}(?:\.(?:SH|SZ|BJ))?|\d{4,5}(?:\.HK)?|[A-Z][A-Z0-9.-]{0,11}(?:\.US)?)$"
)
_REPORT_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


@dataclass(frozen=True)
class FetchContext:
    """Normalized request inputs shared across Zhiqiu dataset handlers."""

    query: BusinessQuery
    active_pool: ZhiQiuAccountPool
    accounts: list[dict[str, str]]
    dataset: str
    keyword: str
    start_date: str
    end_date: str
    date_limit: str
    report_id: str
    limit: int
    stkcode: str
    entity: str
    brokers: str
    result: Result


def _dict_or(value: object, fallback: dict[str, object] | None = None) -> dict[str, object]:
    if isinstance(value, dict):
        return value
    return fallback if fallback is not None else {}


def _list_or_empty(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def _strip_html(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(_HTML_TAG_RE.sub("", str(value)))
    return _WS_RE.sub(" ", text).strip()


def _html_to_paragraphs(value: Any) -> str:
    if value is None:
        return ""
    with_breaks = _HTML_BLOCK_BREAK_RE.sub("\n", str(value))
    plain = html.unescape(_HTML_TAG_RE.sub("", with_breaks))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in plain.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return _MULTI_NL_RE.sub("\n\n", joined).strip()


def _format_timestamp(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = float(value) / 1000.0 if abs(float(value)) > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=SHANGHAI_TZ).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if text.isdigit():
        return _format_timestamp(int(text))
    return text or None


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _optional_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(str(value).strip())
        return parsed if parsed != 0.0 else None
    except ValueError:
        return None


def _parse_limit(value: Any) -> int:
    if value is None:
        return DEFAULT_SEARCH_LIMIT
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_SEARCH_LIMIT:
        raise ProviderError("invalid_limit")
    return value


def _extract_authors(item: dict[str, Any]) -> str | None:
    for key in ("author", "authors", "analyst"):
        raw = item.get(key)
        if isinstance(raw, list) and raw:
            joined = ", ".join(_strip_html(a) for a in raw if a)
            if joined:
                return joined
        elif isinstance(raw, str) and raw.strip():
            cleaned = _strip_html(raw)
            if cleaned:
                return cleaned
    return None


def _strip_think_tags(value: Any) -> str:
    if value is None:
        return ""
    return _THINK_BLOCK_RE.sub("", str(value)).strip()


def _extract_stkcode(*candidates: Any) -> str:
    for raw in candidates:
        if not raw:
            continue
        text = str(raw).strip().upper()
        if re.fullmatch(r"\d{6}", text):
            return text
        if re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ|HK)", text):
            return text[:6]
        match = _STKCODE_RE.search(text)
        if match:
            return match.group(1)
    return ""


def _extract_stock_field(item: dict[str, Any]) -> tuple[str | None, str | None]:
    code = _strip_html(
        item.get("STKCODE")
        or item.get("stkCode")
        or item.get("first_stockcode")
        or item.get("firstStockCode")
        or ""
    )
    name = _strip_html(
        item.get("STKNAME")
        or item.get("stocknames")
        or item.get("first_stockname")
        or item.get("firstStockName")
        or ""
    )
    stock_raw = item.get("stock")
    if isinstance(stock_raw, list) and stock_raw:
        first = stock_raw[0]
        if isinstance(first, dict):
            code = code or _strip_html(
                first.get("code") or first.get("stkCode") or first.get("stkcode") or ""
            )
            name = name or _strip_html(
                first.get("name") or first.get("stkName") or first.get("stkname") or ""
            )
    elif isinstance(stock_raw, str) and not code:
        cleaned = _strip_html(stock_raw)
        if cleaned and cleaned != "[]":
            code = cleaned
    return (code or None, name or None)


def _extract_entity_stock(item: dict[str, Any]) -> tuple[str | None, str | None]:
    raw_list = item.get("entity_list_new")
    if not isinstance(raw_list, list):
        return (None, None)
    for ent in raw_list:
        if not isinstance(ent, dict):
            continue
        raw_stk = _strip_html(
            ent.get("stkCode") or ent.get("stkcode") or ent.get("stockCode") or ""
        ).upper()
        if raw_stk and _ENTITY_STOCK_RE.fullmatch(raw_stk):
            kw = _strip_html(ent.get("keyword") or ent.get("keyWord") or ent.get("name") or "")
            return (raw_stk, kw or None)
    return (None, None)


def _extract_entity_tags(item: dict[str, Any], *, stock_name: str | None = None) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()

    def _push(raw_val: str) -> None:
        cleaned = _strip_html(raw_val)
        if not cleaned or len(cleaned) > 24 or cleaned == stock_name:
            return
        if cleaned not in seen:
            seen.add(cleaned)
            tags.append(cleaned)

    for source_val in (item.get("entity_list_new"), item.get("entity")):
        if isinstance(source_val, list):
            for ent in source_val:
                if len(tags) >= 4:
                    break
                if isinstance(ent, dict):
                    if str(ent.get("stkCode") or ent.get("stkcode") or "").strip():
                        continue
                    _push(
                        str(
                            ent.get("keyword")
                            or ent.get("keyWord")
                            or ent.get("name")
                            or ent.get("tag")
                            or ""
                        )
                    )
                elif isinstance(ent, str):
                    _push(ent)
        elif isinstance(source_val, str):
            for part in re.split(r"[,，、;/]+", source_val):
                if len(tags) >= 4:
                    break
                _push(part)
        if len(tags) >= 4:
            break
    return tags[:4]


def _read_accounts(connections: Any) -> list[dict[str, str]]:
    if connections is None:
        raise ProviderError("credential_missing")
    try:
        return connections.read_zhiqiu_accounts()
    except CredentialStoreError as exc:
        code = str(exc)
        if code in {"not_configured", "credential_missing"}:
            raise ProviderError("credential_missing") from exc
        raise ProviderError("credential_store_unavailable") from exc


def _download_pdf_bytes(client: Any, obj_id: str) -> bytes:
    if hasattr(client, "download_pdf_bytes"):
        return client.download_pdf_bytes(obj_id, max_bytes=MAX_PDF_BYTES)
    # Fallback for test doubles that only implement download_pdf(obj_id, save_path)
    with tempfile.TemporaryDirectory(prefix="rwb-zhiqiu-pdf-") as tmp_dir:
        target = Path(tmp_dir) / f"{obj_id}.pdf"
        ok = bool(client.download_pdf(obj_id, str(target)))
        if not ok or not target.exists():
            raise ProviderError("pdf_download_failed")
        size = target.stat().st_size
        if size <= 4 or size > MAX_PDF_BYTES:
            raise ProviderError("response_size_limit" if size > MAX_PDF_BYTES else "invalid_pdf")
        data = target.read_bytes()
        if not data.startswith(b"%PDF"):
            raise ProviderError("invalid_pdf")
        return data


def _resolve_dataset(query: BusinessQuery) -> str:
    explicit = query.parameters.get("dataset")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip().lower()
    if query.capability == "search_announcements" and query.source == "zhiqiu_reports":
        return "announcement"
    if query.source == "zhiqiu_wechat":
        return "news_detail" if query.parameters.get("report_id") else "news"
    if query.source == "zhiqiu_transcript":
        return "meeting_detail" if query.parameters.get("report_id") else "meeting"
    return "report"


def _finalize_json_result(
    result: Result,
    *,
    dataset: str,
    rows: list[dict[str, Any]],
    raw_payload: Any,
    accounts_total: int,
    used_account_id: str,
    pagination_complete: bool = True,
    limitations: list[str] | None = None,
) -> Result:
    raw_bytes = json.dumps(raw_payload, ensure_ascii=False).encode()
    if len(raw_bytes) > MAX_QUERY_BYTES:
        raw_bytes = json.dumps(rows, ensure_ascii=False).encode()
    result.rows = rows
    result.raw = [raw_bytes]
    result.raw_bytes = len(raw_bytes)
    result.pages_fetched = 1
    result.pagination_complete = pagination_complete
    result.status = "complete" if rows else "empty"
    result.metadata = {
        "dataset": dataset,
        "account_pool_size": accounts_total,
        "account_id": used_account_id,
    }
    if limitations:
        result.limitations = limitations
    return result


def _run_pool(
    pool: ZhiQiuAccountPool,
    accounts: list[dict[str, str]],
    operation: Any,
) -> tuple[Any, str]:
    try:
        return pool.execute(accounts, operation)
    except ZhiQiuError as exc:
        raise ProviderError(exc.code) from exc


def _require_report_id(report_id: str) -> str:
    if not report_id or not _REPORT_ID_RE.fullmatch(report_id):
        raise ProviderError("invalid_report_id")
    return report_id
