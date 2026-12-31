"""Shared normalization, failure classification, readiness checks, and RO I/O helpers for ingestors."""

from __future__ import annotations

import importlib.util
import math
import os
import re
import sqlite3
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta, tzinfo
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from core.observability import get_logger

from ...datahub.catalog import DISABLED, build_catalog
from ...datahub.connections import CredentialStoreError
from ...datahub.providers import ProviderError, Result
from ...datahub.providers_market import MarketProviderError
from ...discovery.fed import published as parse_fed_published
from ..models import LocalStoreError, canonical_json_bytes, normalize_date_str, sha256_hex
from .registry import _SHANGHAI_TZ

log = get_logger(__name__)

_FACADE_MODULE_NAME = "app.research_web.local_store.ingestors"


def _facade_attr(name: str, default: Any) -> Any:
    """Resolve an attribute through the `ingestors` facade module first so monkeypatches work."""
    mod = sys.modules.get(_FACADE_MODULE_NAME)
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return default


def _utc_now(clock: Callable[[], datetime] | None = None) -> datetime:
    dt = clock() if clock is not None else datetime.now(UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _make_raw_payload(obj: Any) -> tuple[str, dict[str, bytes]]:
    raw = canonical_json_bytes(obj) if not isinstance(obj, (bytes, bytearray)) else bytes(obj)
    digest = sha256_hex(raw)
    return digest, {digest: raw}


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    text = str(value).strip().replace(",", "")
    if not text or text in {"-", "--", "---", "null", "None", "nan", "NaN"}:
        return None
    if text.endswith("%"):
        text = text[:-1].strip()
    try:
        num = float(text)
    except ValueError:
        return None
    return num if math.isfinite(num) else None


def _safe_date_str(value: Any, *, fallback: str | None = None) -> str:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, datetime):
        dt = value.astimezone(_SHANGHAI_TZ) if value.tzinfo else value.replace(tzinfo=_SHANGHAI_TZ)
        return dt.date().isoformat()
    if isinstance(value, str):
        text = value.strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            try:
                return date.fromisoformat(text).isoformat()
            except ValueError:
                pass
        if re.fullmatch(r"\d{8}", text):
            try:
                return date(int(text[:4]), int(text[4:6]), int(text[6:8])).isoformat()
            except ValueError:
                pass
        if len(text) >= 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text[:10]):
            try:
                return date.fromisoformat(text[:10]).isoformat()
            except ValueError:
                pass
        try:
            parsed = datetime.fromisoformat(text)
            return parsed.date().isoformat()
        except ValueError:
            pass
    if fallback is not None:
        return fallback
    return datetime.now(_SHANGHAI_TZ).date().isoformat()


def _safe_utc_iso(value: Any, *, assume_tz: tzinfo = _SHANGHAI_TZ) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=assume_tz) if value.tzinfo is None else value
        return dt.astimezone(UTC).isoformat()
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            ts = float(value)
            if ts > 1e12:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, UTC).isoformat()
        except (ValueError, OverflowError, OSError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if re.fullmatch(r"\d{10,13}", text):
        try:
            ts = float(text)
            if len(text) == 13:
                ts /= 1000.0
            return datetime.fromtimestamp(ts, UTC).isoformat()
        except (ValueError, OverflowError, OSError):
            return None
    # Try RFC 2822 (RSS pubDate)
    fed_ts = parse_fed_published(text)
    if fed_ts is not None:
        return fed_ts
    try:
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=assume_tz)
        return dt.astimezone(UTC).isoformat()
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=assume_tz)
            return dt.astimezone(UTC).isoformat()
        except ValueError:
            continue
    try:
        parsed_dt = parsedate_to_datetime(text)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=UTC)
        return parsed_dt.astimezone(UTC).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _sanitize_error_message(message: str) -> str:
    cleaned = re.sub(
        r"(?i)(token|api_?key|secret|password|authorization)\s*[:=]\s*"
        r"(?:(?:Bearer|Basic|Token)\s+)?\S+",
        r"\1=[REDACTED]",
        str(message),
    )
    cleaned = re.sub(r"(?i)\bBearer\s+\S+", "Bearer [REDACTED]", cleaned)
    return cleaned[:240]


def classify_failure(
    source: str,
    exc_or_code: Exception | str | None,
    *,
    limitations: Sequence[str] = (),
) -> tuple[str, str, str]:
    """Classify provider/transport failures into explicit non-secret LocalDataStore statuses."""
    codes: list[str] = [str(item) for item in limitations if item]
    raw_msg = ""
    if isinstance(exc_or_code, Exception):
        raw_msg = str(exc_or_code)
        if isinstance(exc_or_code, LocalStoreError):
            if exc_or_code.code == "aborted_workdisk":
                return ("aborted_workdisk", exc_or_code.code, _sanitize_error_message(raw_msg))
            codes.append(exc_or_code.code)
        elif isinstance(exc_or_code, CredentialStoreError):
            codes.append(str(exc_or_code) or "blocked_config")
        elif isinstance(exc_or_code, ProviderError):
            codes.append(str(exc_or_code))
        elif isinstance(exc_or_code, MarketProviderError):
            codes.append(exc_or_code.code)
        elif isinstance(exc_or_code, TimeoutError):
            codes.append("deadline")
        elif isinstance(exc_or_code, httpx.HTTPStatusError):
            codes.append(f"http_{exc_or_code.response.status_code}")
        elif isinstance(exc_or_code, httpx.HTTPError):
            codes.append("transport_error")
        else:
            codes.append(type(exc_or_code).__name__.lower())
    elif isinstance(exc_or_code, str) and exc_or_code:
        codes.append(exc_or_code)
        raw_msg = exc_or_code

    joined = " ".join([*codes, raw_msg]).lower()

    if source in DISABLED:
        return ("skipped_disabled", "source_disabled", f"{source} is disabled in catalog")

    if any(
        tok in joined
        for tok in (
            "429",
            "rate_limit",
            "rate-limit",
            "ratelimit",
            "too many requests",
            "vendor_rate_limited",
        )
    ):
        return (
            "rate_limited",
            "rate_limited",
            _sanitize_error_message(raw_msg or "upstream rate limited"),
        )

    if any(
        tok in joined
        for tok in (
            "blocked_dependency",
            "missing_dependency",
            "cjpy",
        )
    ):
        return (
            "skipped_unconfigured",
            "blocked_dependency",
            _sanitize_error_message(raw_msg or f"{source} missing required dependency"),
        )

    if any(
        tok in joined
        for tok in (
            "blocked_config",
            "credential_missing",
            "finance_mcp_credential_missing",
            "not_configured",
            "wind_not_logged_in",
            "credential_transport_blocked",
            "mysql_configuration_unavailable",
            "credential_store_unavailable",
        )
    ):
        return (
            "skipped_unconfigured",
            codes[-1] if codes else "blocked_config",
            _sanitize_error_message(raw_msg or f"{source} not configured"),
        )

    if "disabled" in joined:
        return (
            "skipped_disabled",
            "source_disabled",
            _sanitize_error_message(raw_msg or f"{source} disabled"),
        )

    code = codes[0] if codes else "degraded_unavailable"
    return (
        "degraded_unavailable",
        code[:64],
        _sanitize_error_message(raw_msg or f"{source} unavailable ({code})"),
    )


def _check_source_readiness(source: str, connections: Any = None) -> tuple[str, str, str] | None:
    """Return a failure tuple (status, error_code, msg) if source is statically blocked."""
    if source in {"akshare_minute", "local_archive", "local_cache", "eastmoney"}:
        if source == "akshare_minute" and importlib.util.find_spec("akshare") is None:
            return ("skipped_unconfigured", "blocked_dependency", "akshare package missing")
        return None
    if source == "aihot":
        source = "ext_aihot"
    if source in DISABLED:
        return ("skipped_disabled", "source_disabled", f"{source} is disabled")
    if source == "tinysoft":
        if importlib.util.find_spec("cjpy") is None:
            return ("skipped_unconfigured", "blocked_dependency", "cjpy dependency missing")
        has_env = bool(os.environ.get("CJ_KEY", "").strip())
        has_conn = False
        if connections is not None:
            try:
                has_conn = bool(connections.read_source_secret("tinysoft"))
            except (CredentialStoreError, KeyError, ValueError, OSError, RuntimeError):
                has_conn = False
        if not has_env and not has_conn:
            return ("skipped_unconfigured", "blocked_config", "tinysoft token not configured")
        return None
    if source == "wind":
        if importlib.util.find_spec("xlwings") is None:
            return ("skipped_unconfigured", "blocked_dependency", "xlwings dependency missing")
        if connections is None:
            return ("skipped_unconfigured", "blocked_config", "wind connection not configured")
        try:
            status = connections.source_status("wind")
        except (CredentialStoreError, KeyError, ValueError, OSError, RuntimeError):
            return ("skipped_unconfigured", "blocked_config", "wind connection unavailable")
        if not status.get("configured"):
            return ("skipped_unconfigured", "blocked_config", "wind not configured")
        return None
    if source == "ext_finance_mcp":
        if connections is None:
            return ("skipped_unconfigured", "blocked_config", "ext_finance_mcp not configured")
        try:
            connections.read_source_secret("ext_finance_mcp")
        except (CredentialStoreError, KeyError, ValueError, OSError, RuntimeError):
            return ("skipped_unconfigured", "blocked_config", "ext_finance_mcp secret missing")
        return None
    if source in {"baostock", "akshare"}:
        if importlib.util.find_spec(source) is None:
            return ("skipped_unconfigured", "blocked_dependency", f"{source} package missing")
        return None

    # Consult DataHub catalog for remaining sources
    try:
        conn_statuses = connections.statuses() if connections is not None else None
        catalog = build_catalog(connection_statuses=conn_statuses)
        entry = next((item for item in catalog["sources"] if item["id"] == source), None)
        if entry is not None:
            state = entry["readiness"]["integration_state"]
            if state == "disabled":
                return ("skipped_disabled", "source_disabled", f"{source} is disabled")
            if state == "blocked_dependency":
                return (
                    "skipped_unconfigured",
                    "blocked_dependency",
                    f"{source} missing dependency",
                )
            if state in {"blocked_config", "credential_transport_blocked"}:
                return ("skipped_unconfigured", state, f"{source} is {state}")
    except (CredentialStoreError, KeyError, ValueError, OSError, RuntimeError) as exc:
        log.debug("local_store_catalog_readiness_fallback", source=source, error=type(exc).__name__)
    return None


def _default_date_window(
    start_date: date | str | None,
    end_date: date | str | None,
    *,
    lookback_days: int = 14,
    clock: Callable[[], datetime] | None = None,
) -> tuple[str, str]:
    now_sh = _utc_now(clock).astimezone(_SHANGHAI_TZ).date()
    end_dt = date.fromisoformat(normalize_date_str(end_date)) if end_date is not None else now_sh
    start_dt = (
        date.fromisoformat(normalize_date_str(start_date))
        if start_date is not None
        else (end_dt - timedelta(days=lookback_days))
    )
    start_dt = min(start_dt, end_dt)
    return start_dt.isoformat(), end_dt.isoformat()


def _result_raw_bytes(result: Result, fallback_obj: Any) -> bytes:
    if result.raw:
        if len(result.raw) == 1:
            return bytes(result.raw[0])
        return b"\n".join(bytes(part) for part in result.raw)
    return canonical_json_bytes(fallback_obj)


def _strip_exchange_code(symbol: str) -> str:
    match = re.fullmatch(r"([0-9]{6})(?:\.(?:SH|SZ|BJ|OF))?", symbol.strip().upper())
    return match.group(1) if match else symbol.strip()


def _sina_exchange_symbol(symbol: str) -> str:
    match = re.fullmatch(r"([0-9]{6})(?:\.(SH|SZ|BJ))?", symbol.strip().upper())
    if not match:
        return symbol.strip().lower()
    code, suffix = match.groups()
    if suffix:
        return f"{suffix.lower()}{code}"
    prefix = (
        "sh" if code.startswith(("5", "6", "9")) else "bj" if code.startswith(("4", "8")) else "sz"
    )
    return f"{prefix}{code}"


def _read_bytes_ro(path: Path, *, max_bytes: int = 32 * 1024 * 1024) -> bytes:
    """Strictly read-only non-symlink file read via os.O_RDONLY | os.O_NOFOLLOW."""
    if path.is_symlink():
        raise LocalStoreError("invalid_record", f"symlink_not_allowed:{path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    try:
        chunks = bytearray()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.extend(chunk)
            if len(chunks) > max_bytes:
                raise LocalStoreError("invalid_record", f"local_file_too_large:{path.name}")
        return bytes(chunks)
    finally:
        os.close(fd)


def _open_ro_sqlite_external(path: Path) -> sqlite3.Connection:
    if path.is_symlink():
        raise LocalStoreError("invalid_record", f"symlink_not_allowed:{path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn
