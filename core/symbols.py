"""Canonical security symbol normalization and A-share board classification.

Pure standard-library module shared across `app/research_web/` and `research_engine/`
so Web and offline PIT pipelines never diverge on symbol conventions.
"""

from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

_A_SHARE_SUFFIX_RE = re.compile(r"^([0-9]{6})\.(SH|SZ|BJ)$")
_A_SHARE_PREFIX_RE = re.compile(r"^(SH|SZ|BJ)[\.\-_]?([0-9]{6})$")
_HK_RE = re.compile(r"^([0-9]{1,5})\.HK$")
_US_RE = re.compile(r"^([A-Z][A-Z0-9\.\-]{0,9})\.US$")
_SI_RE = re.compile(r"^([0-9]{6})\.SI$")
_FUT_RE = re.compile(r"^([A-Z]{1,4}[0-9]{1,4})\.FUT$")
_INDEX_SUFFIX_RE = re.compile(r"^([A-Z0-9]{3,12})\.(SH|SZ|CSI|WI|IDX|GI|HK|US)$")
_BARE_6_RE = re.compile(r"^([0-9]{6})$")
_PIT_VALID_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,31}$")
_PIT_EXCHANGE_RE = re.compile(r"^(\d{6})(?:\.(SH|SZ|BJ))?$")


def normalize_a_share_symbol(raw: str) -> str:
    """Normalize stock/index symbol to canonical 6-digit.EX form (e.g. 600519.SH).

    Preserves permissive fallback for unrecognized non-empty strings while unifying
    SH/SZ/BJ/HK/US suffix and prefix forms.
    """
    cleaned = str(raw or "").strip().upper()
    if not cleaned:
        return ""
    if "." in cleaned:
        left, right = cleaned.split(".", 1)
        if right in {"SH", "SZ", "BJ", "HK", "US"}:
            return f"{left}.{right}"
        if left in {"SH", "SZ", "BJ"} and right.isdigit():
            return f"{right}.{left}"
    if cleaned[:2] in {"SH", "SZ", "BJ"} and cleaned[2:].isdigit():
        return f"{cleaned[2:]}.{cleaned[:2]}"
    if cleaned.isdigit() and len(cleaned) == 6:
        if cleaned.startswith(("6", "9", "5")):
            return f"{cleaned}.SH"
        if cleaned.startswith(("4", "8", "92")):
            return f"{cleaned}.BJ"
        return f"{cleaned}.SZ"
    return cleaned


def normalize_canonical_symbol(raw: str, *, asset_hint: str | None = None) -> str:
    """Strictly normalize securities into canonical Option-A lake format.

    Examples:
        000001 / sz.000001 / SZ000001 -> 000001.SZ
        600519 / sh.600519 / SH600519 -> 600519.SH
        920000 / bj920000             -> 920000.BJ
        700.HK / 00700.hk             -> 00700.HK
        aapl.us                       -> AAPL.US
        801010.si                     -> 801010.SI
        au0.fut                       -> AU0.FUT
    """
    text = str(raw or "").strip()
    if not text:
        raise ValueError("empty_symbol")
    upper = text.upper()

    m = _A_SHARE_SUFFIX_RE.fullmatch(upper)
    if m:
        return f"{m.group(1)}.{m.group(2)}"

    m = _A_SHARE_PREFIX_RE.fullmatch(upper)
    if m:
        return f"{m.group(2)}.{m.group(1)}"

    m = _HK_RE.fullmatch(upper)
    if m:
        return f"{m.group(1).zfill(5)}.HK"

    m = _US_RE.fullmatch(upper)
    if m:
        return f"{m.group(1)}.US"

    m = _SI_RE.fullmatch(upper)
    if m:
        return f"{m.group(1)}.SI"

    m = _FUT_RE.fullmatch(upper)
    if m:
        return f"{m.group(1)}.FUT"

    m = _INDEX_SUFFIX_RE.fullmatch(upper)
    if m:
        return f"{m.group(1)}.{m.group(2)}"

    m = _BARE_6_RE.fullmatch(upper)
    if m:
        code = m.group(1)
        if asset_hint == "sw1":
            return f"{code}.SI"
        if asset_hint == "etf":
            return f"{code}.SH" if code.startswith(("5", "6")) else f"{code}.SZ"
        if code.startswith(("60", "68", "90", "51", "56", "58", "11")):
            return f"{code}.SH"
        if code.startswith(("00", "30", "20", "15", "16", "12", "39")):
            return f"{code}.SZ"
        if code.startswith(("92", "8", "4")):
            return f"{code}.BJ"
        raise ValueError(f"ambiguous_bare_code:{code}")

    if asset_hint == "futures" and re.fullmatch(r"[A-Z]{1,4}[0-9]{1,4}", upper):
        return f"{upper}.FUT"

    log.debug("unsupported_symbol_format raw=%r asset_hint=%r", raw, asset_hint)
    raise ValueError(f"unsupported_symbol_format:{raw!r}")


def normalize_pit_symbol(raw: str, *, strict: bool = False) -> str:
    """Normalize symbol for PIT cockpit / MCP bridge queries with optional strict check."""
    text = str(raw or "").strip().upper()
    if strict and (not text or ".." in text or not _PIT_VALID_RE.fullmatch(text)):
        raise ValueError("invalid_symbol")
    m = _PIT_EXCHANGE_RE.fullmatch(text)
    if not m:
        return text
    code, suffix = m.group(1), m.group(2)
    if suffix:
        return f"{code}.{suffix}"
    if code.startswith(("92", "8", "4")):
        return f"{code}.BJ"
    if code.startswith(("6", "9")):
        return f"{code}.SH"
    return f"{code}.SZ"


def split_symbol(symbol: str) -> tuple[str, str]:
    """Split a canonical symbol into `(code, exchange)` (empty exchange if unsuffixed)."""
    cleaned = str(symbol or "").strip().upper()
    if "." not in cleaned:
        return cleaned, ""
    code, exch = cleaned.rsplit(".", 1)
    return code, exch


def to_exchange_prefix(symbol: str, *, sep: str = "", lowercase: bool = True) -> str:
    """Convert `600519.SH` into `sh600519` (Sina) or `sh.600519` (BaoStock)."""
    canonical = normalize_a_share_symbol(symbol)
    code, exch = split_symbol(canonical)
    if not exch:
        return canonical.lower() if lowercase else canonical
    prefix = exch.lower() if lowercase else exch
    return f"{prefix}{sep}{code}"


def classify_a_share_board(symbol: str, name: str = "", is_st: int | bool = 0) -> str:
    """Classify an A-share canonical symbol into MAIN / ST / STAR / CHINEXT / BJ."""
    sym = normalize_canonical_symbol(symbol)
    code, exch = sym.split(".", 1)
    if bool(is_st) or "ST" in str(name or "").upper():
        return "ST"
    if exch == "BJ" or code.startswith(("92", "8", "4")):
        return "BJ"
    if code.startswith("688"):
        return "STAR"
    if code.startswith("30"):
        return "CHINEXT"
    return "MAIN"
