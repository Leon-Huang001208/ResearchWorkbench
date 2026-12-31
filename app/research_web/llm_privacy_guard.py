"""Outbound LLM PII, credential, and portfolio amount redaction guard.

Scrubs secrets (API keys, Bearer tokens, JWTs), personal identifiers (CN mobile
numbers, email addresses, 18-digit CN resident IDs), broker/bank account IDs,
and optionally absolute cash or share amounts before outbound model requests.
Guarantees zero raw secret leakage into `RedactionReport` or structured logs.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

# Ordered secret/credential patterns (applied first so embedded digits never collide with PII).
_BEARER_TOKEN_RE = re.compile(
    r"(?i)\b(Bearer)\s+([A-Za-z0-9._~+/=-]{8,})",
)
_KNOWN_API_KEY_RE = re.compile(
    r"(?<![A-Za-z0-9_-])("
    r"sk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_-]{16,}"
    r"|rwb_pat_[A-Za-z0-9_-]{8,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{20,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"
    r")(?![A-Za-z0-9_-])"
)
_LABELED_SECRET_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|secret[_-]?key|"
    r"client[_-]?secret|auth[_-]?token|password|passwd|private[_-]?key)\b"
    r"(\s*[:=]\s*)(['\"]?)([^\s'\",;}{]{6,})(\3)"
)

# Personal identifiers.
_EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9._%+-])"
)
_CN_ID_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_CN_MOBILE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d(?:[-\s]?\d{4}){2}(?!\d)")

# Bank cards and broker/trading account IDs.
_LABELED_ACCOUNT_ID_RE = re.compile(
    r"(?i)(资金账号|资金账户|股东代码|股东账号|证券账户|证券账号|银行卡号|银行账号|"
    r"交易账号|交易账户|托管账号|account[_ ]?id|acct[_ ]?no|broker[_ ]?account|bank[_ ]?account)"
    r"(\s*[:：=#]?\s*)([A-Za-z]?\d(?:[\s-]?\d){5,19})"
)
_BANK_CARD_RE = re.compile(
    r"(?<!\d)(?:62\d{2}|4\d{3}|5[1-5]\d{2})(?:[\s-]?\d{4}){3}(?:[\s-]?\d{1,3})?(?!\d)"
)

# Optional absolute cash / share amounts (explicitly avoids bare tickers, dates, and ratios).
_PREFIXED_CURRENCY_AMOUNT_RE = re.compile(
    r"(?:[¥￥$€£]|RMB|CNY|USD|HKD|EUR)\s*\d{1,3}(?:,\d{3})*(?:\.\d+)?(?:\s*(?:万亿|亿元|万元|亿|万|千|百|[kKmMbB]))?"
    r"|(?:[¥￥$€£]|RMB|CNY|USD|HKD|EUR)\s*\d+(?:\.\d+)?(?:\s*(?:万亿|亿元|万元|亿|万|千|百|[kKmMbB]))?"
)
_SUFFIXED_AMOUNT_RE = re.compile(
    r"(?<!\d)\d{1,3}(?:,\d{3})+(?:\.\d+)?\s*(?:万元|亿元|人民币|美元|港币|元|股|份|手|RMB|CNY|USD|HKD)"
    r"|(?<!\d)\d+(?:\.\d+)?\s*(?:万元|亿元|人民币|美元|港币|元|股|份|手)"
)


@dataclass(frozen=True)
class RedactionReport:
    """Summary of redactions performed (never contains raw redacted secrets)."""

    redacted: bool
    total_redactions: int
    counts_by_category: dict[str, int]
    categories: tuple[str, ...]
    original_length: int
    redacted_length: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "redacted": self.redacted,
            "total_redactions": self.total_redactions,
            "counts_by_category": dict(self.counts_by_category),
            "categories": list(self.categories),
            "original_length": self.original_length,
            "redacted_length": self.redacted_length,
        }


def _apply_sub(
    text: str,
    pattern: re.Pattern[str],
    replacement: Any,
    category: str,
    counts: dict[str, int],
) -> str:
    updated, n = pattern.subn(replacement, text)
    if n > 0:
        counts[category] = counts.get(category, 0) + n
    return updated


def redact_outbound_llm_payload(
    text: str,
    *,
    redact_amounts: bool = False,
    redact_account_ids: bool = True,
) -> tuple[str, RedactionReport]:
    """Redact secrets, PII, account IDs, and optional cash/share amounts from outbound text.

    Returns `(redacted_text, RedactionReport)`. Neither the report nor logs ever
    record the original matched secret values.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a str")

    original_len = len(text)
    if not text:
        return (
            text,
            RedactionReport(
                redacted=False,
                total_redactions=0,
                counts_by_category={},
                categories=(),
                original_length=0,
                redacted_length=0,
            ),
        )

    counts: dict[str, int] = {}
    out = text

    # 1. Secrets, Bearer tokens, provider API keys, JWTs, and labeled secret assignments.
    out = _apply_sub(out, _BEARER_TOKEN_RE, r"\1 [REDACTED_TOKEN]", "secret", counts)
    out = _apply_sub(out, _KNOWN_API_KEY_RE, "[REDACTED_API_KEY]", "secret", counts)
    out = _apply_sub(
        out,
        _LABELED_SECRET_RE,
        lambda m: (
            m.group(0)
            if m.group(4).startswith("[REDACTED_")
            else f"{m.group(1)}{m.group(2)}{m.group(3)}[REDACTED_SECRET]{m.group(5)}"
        ),
        "secret",
        counts,
    )

    # 2. Emails and 18-digit CN resident ID numbers.
    out = _apply_sub(out, _EMAIL_RE, "[REDACTED_EMAIL]", "email", counts)
    out = _apply_sub(out, _CN_ID_RE, "[REDACTED_ID_NUMBER]", "id_number", counts)

    # 3. Bank cards & labeled broker/trading account IDs.
    if redact_account_ids:
        out = _apply_sub(
            out,
            _LABELED_ACCOUNT_ID_RE,
            r"\1\2[REDACTED_ACCOUNT_ID]",
            "account_id",
            counts,
        )
        out = _apply_sub(out, _BANK_CARD_RE, "[REDACTED_ACCOUNT_ID]", "account_id", counts)

    # 4. Mainland CN mobile numbers.
    out = _apply_sub(out, _CN_MOBILE_RE, "[REDACTED_PHONE]", "phone", counts)

    # 5. Optional absolute cash / share amounts.
    if redact_amounts:
        out = _apply_sub(out, _PREFIXED_CURRENCY_AMOUNT_RE, "[REDACTED_AMOUNT]", "amount", counts)
        out = _apply_sub(out, _SUFFIXED_AMOUNT_RE, "[REDACTED_AMOUNT]", "amount", counts)

    total = sum(counts.values())
    categories = tuple(sorted(counts.keys()))
    report = RedactionReport(
        redacted=total > 0,
        total_redactions=total,
        counts_by_category=dict(sorted(counts.items())),
        categories=categories,
        original_length=original_len,
        redacted_length=len(out),
    )
    if total > 0:
        log.info(
            "llm_outbound_payload_redacted",
            total_redactions=total,
            categories=list(categories),
            counts_by_category=report.counts_by_category,
        )
    return out, report


def redact_payload_mapping(
    payload: Any,
    *,
    redact_amounts: bool = False,
    redact_account_ids: bool = True,
) -> tuple[Any, RedactionReport]:
    """Recursively redact all strings within a JSON-like payload structure."""
    merged_counts: dict[str, int] = {}
    orig_total = 0
    redacted_total = 0

    def _walk(value: Any) -> Any:
        nonlocal orig_total, redacted_total
        if isinstance(value, str):
            cleaned, rep = redact_outbound_llm_payload(
                value,
                redact_amounts=redact_amounts,
                redact_account_ids=redact_account_ids,
            )
            orig_total += rep.original_length
            redacted_total += rep.redacted_length
            for cat, cnt in rep.counts_by_category.items():
                merged_counts[cat] = merged_counts.get(cat, 0) + cnt
            return cleaned
        if isinstance(value, list):
            return [_walk(item) for item in value]
        if isinstance(value, tuple):
            return tuple(_walk(item) for item in value)
        if isinstance(value, dict):
            return {k: _walk(v) for k, v in value.items()}
        return value

    redacted_obj = _walk(payload)
    total = sum(merged_counts.values())
    report = RedactionReport(
        redacted=total > 0,
        total_redactions=total,
        counts_by_category=dict(sorted(merged_counts.items())),
        categories=tuple(sorted(merged_counts.keys())),
        original_length=orig_total,
        redacted_length=redacted_total,
    )
    return redacted_obj, report


class LlmPrivacyGuard:
    """Thread-safe outbound LLM privacy guard with live zero-secret audit counters."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._total_calls = 0
        self._redacted_calls = 0
        self._total_redactions = 0
        self._counts_by_category: dict[str, int] = {}
        self._last_redacted_at_utc: str | None = None

    def _record_report(self, report: RedactionReport) -> None:
        with self._lock:
            self._total_calls += 1
            if report.redacted:
                self._redacted_calls += 1
                self._total_redactions += report.total_redactions
                for cat, cnt in report.counts_by_category.items():
                    self._counts_by_category[cat] = self._counts_by_category.get(cat, 0) + cnt
                self._last_redacted_at_utc = datetime.now(UTC).isoformat()

    def redact_text(
        self,
        text: str,
        *,
        redact_amounts: bool = False,
        redact_account_ids: bool = True,
    ) -> tuple[str, RedactionReport]:
        """Redact a single outbound text string and increment audit counters."""
        redacted, report = redact_outbound_llm_payload(
            text,
            redact_amounts=redact_amounts,
            redact_account_ids=redact_account_ids,
        )
        self._record_report(report)
        return redacted, report

    def redact_mapping(
        self,
        payload: Any,
        *,
        redact_amounts: bool = False,
        redact_account_ids: bool = True,
    ) -> tuple[Any, RedactionReport]:
        """Recursively redact a JSON-like mapping/list payload and increment audit counters."""
        redacted, report = redact_payload_mapping(
            payload,
            redact_amounts=redact_amounts,
            redact_account_ids=redact_account_ids,
        )
        self._record_report(report)
        return redacted, report

    def audit_stats(self) -> dict[str, Any]:
        """Return cumulative zero-secret redaction audit telemetry."""
        with self._lock:
            return {
                "total_calls": self._total_calls,
                "redacted_calls": self._redacted_calls,
                "total_redactions": self._total_redactions,
                "counts_by_category": dict(sorted(self._counts_by_category.items())),
                "last_redacted_at_utc": self._last_redacted_at_utc,
            }

    def reset_stats(self) -> None:
        """Reset audit counters (for tests)."""
        with self._lock:
            self._total_calls = 0
            self._redacted_calls = 0
            self._total_redactions = 0
            self._counts_by_category.clear()
            self._last_redacted_at_utc = None


_default_guard_lock = threading.Lock()
_default_guard: LlmPrivacyGuard | None = None


def get_llm_privacy_guard() -> LlmPrivacyGuard:
    """Return the process-wide default `LlmPrivacyGuard` instance."""
    global _default_guard
    with _default_guard_lock:
        if _default_guard is None:
            _default_guard = LlmPrivacyGuard()
        return _default_guard


def reset_llm_privacy_guard() -> LlmPrivacyGuard:
    """Replace and return a fresh default `LlmPrivacyGuard` (for tests)."""
    global _default_guard
    with _default_guard_lock:
        _default_guard = LlmPrivacyGuard()
        return _default_guard


__all__ = [
    "LlmPrivacyGuard",
    "RedactionReport",
    "get_llm_privacy_guard",
    "redact_outbound_llm_payload",
    "redact_payload_mapping",
    "reset_llm_privacy_guard",
]
