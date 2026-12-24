"""Unified FinGPT external harness event, ledger, and 5-artifact projection schema."""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from core.observability import get_logger

from ..projection import activity_value
from ..store import StoreError

log = get_logger(__name__)

SESSION_FAMILY_EXTERNAL = "external_harness"
SESSION_FAMILY_BUILTIN = "builtin"
BUILTIN_ENGINE_IDS = frozenset({"alphadesk", "dsh", "builtin-alphadesk", "builtin-dsh"})
VALID_MODES = ("quick", "deep", "agent")
VALID_PLAN_STATUSES = ("pending", "in_progress", "completed", "failed")
VALID_SOURCE_KINDS = ("datahub", "web", "document")
LEDGER_FILENAME = "fingpt_harness_ledger.json"
MAX_LEDGER_BYTES = 8 * 1024 * 1024

SourceKind = Literal["datahub", "web", "document"]
PlanStatus = Literal["pending", "in_progress", "completed", "failed"]


class HarnessRuntimeError(StoreError):
    """Typed FinGPT external harness runtime error compatible with Research Web HTTP handlers."""

    def __init__(self, message: str, code: str = "harness_runtime_error", status: int = 400):
        super().__init__(message, code, status)


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and value.is_integer():
        return max(0, int(value))
    if isinstance(value, str) and value.strip().isdigit():
        return max(0, int(value.strip()))
    return None


def empty_token_usage() -> dict[str, int | None]:
    """Empty real-only token usage object; UI renders null fields as '--'."""
    return {
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "total_tokens": None,
    }


def normalize_token_usage(raw: Any) -> dict[str, int | None]:
    """Extract strictly real numeric token counts reported by an adapter; never fabricate."""
    out = empty_token_usage()
    if not isinstance(raw, dict):
        return out
    inp = _safe_int(
        raw.get("input_tokens")
        if raw.get("input_tokens") is not None
        else (
            raw.get("inputTokens")
            if raw.get("inputTokens") is not None
            else raw.get("prompt_tokens")
        )
    )
    out_tok = _safe_int(
        raw.get("output_tokens")
        if raw.get("output_tokens") is not None
        else (
            raw.get("outputTokens")
            if raw.get("outputTokens") is not None
            else raw.get("completion_tokens")
        )
    )
    cache_read = _safe_int(
        raw.get("cache_read_tokens")
        if raw.get("cache_read_tokens") is not None
        else (
            raw.get("cache_read_input_tokens")
            if raw.get("cache_read_input_tokens") is not None
            else (
                raw.get("cached_input_tokens")
                if raw.get("cached_input_tokens") is not None
                else raw.get("cacheReadTokens")
            )
        )
    )
    total = _safe_int(
        raw.get("total_tokens") if raw.get("total_tokens") is not None else raw.get("totalTokens")
    )
    if total is None and inp is not None and out_tok is not None:
        total = inp + out_tok
    out["input_tokens"] = inp
    out["output_tokens"] = out_tok
    out["cache_read_tokens"] = cache_read
    out["total_tokens"] = total
    return out


def merge_token_usage(
    base: dict[str, int | None] | None, update: dict[str, int | None] | None
) -> dict[str, int | None]:
    """Merge a newer real usage report onto an existing one without fabricating values."""
    left = normalize_token_usage(base)
    right = normalize_token_usage(update)
    merged = empty_token_usage()
    for key in ("input_tokens", "output_tokens", "cache_read_tokens", "total_tokens"):
        merged[key] = right[key] if right[key] is not None else left[key]
    if (
        merged["total_tokens"] is None
        and merged["input_tokens"] is not None
        and merged["output_tokens"] is not None
    ):
        merged["total_tokens"] = merged["input_tokens"] + merged["output_tokens"]
    return merged


def normalize_plan_status(raw: Any) -> PlanStatus:
    text = str(raw or "").strip().lower()
    if text in {"completed", "done", "success", "finished"}:
        return "completed"
    if text in {"in_progress", "running", "active", "working"}:
        return "in_progress"
    if text in {"failed", "error", "blocked", "cancelled", "interrupted"}:
        return "failed"
    return "pending"


def normalize_plan_items(raw_items: Any, *, turn_id: str) -> list[dict[str, Any]]:
    if not isinstance(raw_items, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, entry in enumerate(raw_items[:50], start=1):
        if isinstance(entry, str):
            title = entry.strip()
            status: PlanStatus = "pending"
            item_id = f"p{idx}"
        elif isinstance(entry, dict):
            title = str(
                entry.get("title")
                or entry.get("content")
                or entry.get("step")
                or entry.get("subject")
                or entry.get("question")
                or ""
            ).strip()
            status = normalize_plan_status(entry.get("status"))
            item_id = str(entry.get("id") or f"p{idx}").strip()[:64] or f"p{idx}"
        else:
            continue
        if not title:
            continue
        title = title[:500]
        if item_id in seen:
            item_id = f"{item_id}-{idx}"
        seen.add(item_id)
        result.append(
            {
                "id": item_id,
                "title": title,
                "status": status,
                "turn_id": turn_id,
            }
        )
    return result


def normalize_source_kind(
    raw: Any, *, url: str | None = None, dataset_id: str | None = None
) -> SourceKind:
    text = str(raw or "").strip().lower()
    if text in {"datahub", "pit", "rwb_datahub", "institutional"}:
        return "datahub"
    if text in {"web", "internet", "url", "search", "web_search"}:
        return "web"
    if text in {"document", "doc", "file", "upload", "knowledge", "workspace"}:
        return "document"
    if dataset_id:
        return "datahub"
    if url:
        return "web"
    return "document"


_TRACKING_QUERY_PARAMS = frozenset(
    {
        "spm",
        "from",
        "ref",
        "source",
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "vd_source",
        "share_source",
        "s",
    }
)
_MULTI_PART_TLDS = frozenset(
    {"com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn", "co.uk", "co.jp", "com.hk", "com.tw"}
)


def sanitize_url(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if not re.match(r"^https?://", cleaned, flags=re.IGNORECASE):
        return None
    return cleaned[:2000]


def _registrable_domain(host: str) -> str:
    cleaned = host.strip().lower().rstrip(".")
    if not cleaned or cleaned == "localhost" or re.fullmatch(r"[\d.]+", cleaned):
        return cleaned
    parts = [p for p in cleaned.split(".") if p]
    if len(parts) <= 2:
        return cleaned
    tail2 = ".".join(parts[-2:])
    if tail2 in _MULTI_PART_TLDS and len(parts) >= 3:
        return ".".join(parts[-3:])
    return tail2


def normalize_web_url(url: Any) -> str:
    """Canonicalize an HTTP(S) URL for web-source deduplication (drop fragment, tracking params, trailing slash)."""
    clean = sanitize_url(url)
    if not clean:
        return ""
    try:
        parsed = urlsplit(clean)
    except ValueError:
        return clean.lower().rstrip("/")
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if not host:
        return ""
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{host}:{port}" if port else host
    path = re.sub(r"/{2,}", "/", parsed.path or "").rstrip("/")
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
    ]
    filtered_q.sort(key=lambda kv: (kv[0].lower(), kv[1]))
    query = urlencode(filtered_q, doseq=True)
    return urlunsplit((scheme, netloc, path, query, ""))


def _web_title_domain_key(entry: dict[str, Any]) -> tuple[str, str] | None:
    title = re.sub(r"\s+", " ", str(entry.get("title") or "")).strip().lower()
    if len(title) < 6 or title.startswith(("http://", "https://")):
        return None
    url = sanitize_url(entry.get("url"))
    host = ""
    if url:
        try:
            host = (urlsplit(url).hostname or "").lower()
        except ValueError:
            host = ""
    if not host:
        provider = str(entry.get("provider") or "").strip().lower()
        if "." in provider and " " not in provider:
            host = provider
    domain = _registrable_domain(host) if host else str(entry.get("provider") or "").strip().lower()
    if not domain:
        return None
    return (title, domain)


def _merge_web_source(target: dict[str, Any], incoming: dict[str, Any]) -> None:
    prev_visits = max(1, _safe_int(target.get("visit_count")) or 1)
    add_visits = max(1, _safe_int(incoming.get("visit_count")) or 1)
    target["visit_count"] = prev_visits + add_visits

    # Prefer richer non-empty excerpt/snippet
    old_excerpt = str(target.get("excerpt") or "").strip()
    new_excerpt = str(incoming.get("excerpt") or "").strip()
    if len(new_excerpt) > len(old_excerpt):
        target["excerpt"] = new_excerpt[:600]

    # Prefer cleaner human title over raw URL
    old_title = str(target.get("title") or "").strip()
    new_title = str(incoming.get("title") or "").strip()
    if (
        new_title
        and not new_title.startswith(("http://", "https://"))
        and (not old_title or old_title.startswith(("http://", "https://")))
    ):
        target["title"] = new_title[:240]

    # Keep latest accessed_at timestamp
    old_acc = str(target.get("accessed_at") or "").strip()
    new_acc = str(incoming.get("accessed_at") or "").strip()
    if new_acc and new_acc > old_acc:
        target["accessed_at"] = new_acc[:64]

    # Fill missing URL if the earlier duplicate lacked one, or record distinct alias URLs
    new_url = sanitize_url(incoming.get("url"))
    if not target.get("url") and new_url:
        target["url"] = new_url
    elif new_url:
        norm_new = normalize_web_url(new_url)
        norm_cur = normalize_web_url(target.get("url"))
        if norm_new and norm_new != norm_cur:
            aliases = list(target.get("alias_urls") or [])
            if norm_new not in aliases and len(aliases) < 12:
                aliases.append(norm_new)
                target["alias_urls"] = aliases


def _source_citation_index(src: dict[str, Any], fallback_index: int) -> int:
    sid = str(src.get("id") or "").strip()
    if re.fullmatch(r"S[1-9]\d*", sid):
        return int(sid[1:])
    explicit = _safe_int(src.get("citation_index"))
    if explicit and explicit > 0:
        return explicit
    return fallback_index


def deduplicate_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate web sources by normalized URL or identical (title, registrable_domain), preserving order & visit_count."""
    result: list[dict[str, Any]] = []
    by_norm_url: dict[str, dict[str, Any]] = {}
    by_title_domain: dict[tuple[str, str], dict[str, Any]] = {}

    for raw in sources:
        if not isinstance(raw, dict):
            continue
        item = copy.deepcopy(raw)
        item["visit_count"] = max(1, _safe_int(item.get("visit_count")) or 1)
        if item.get("source_kind") != "web":
            # Never collapse distinct DataHub snapshots or document references.
            result.append(item)
            continue

        norm_url = normalize_web_url(item.get("url"))
        td_key = _web_title_domain_key(item)
        existing: dict[str, Any] | None = None
        if norm_url and norm_url in by_norm_url:
            existing = by_norm_url[norm_url]
        elif td_key and td_key in by_title_domain:
            existing = by_title_domain[td_key]

        if existing is not None:
            _merge_web_source(existing, item)
            if norm_url and norm_url not in by_norm_url:
                by_norm_url[norm_url] = existing
            if td_key and td_key not in by_title_domain:
                by_title_domain[td_key] = existing
            continue

        result.append(item)
        if norm_url:
            by_norm_url[norm_url] = item
        if td_key:
            by_title_domain[td_key] = item

    for idx, entry in enumerate(result, start=1):
        entry["citation_index"] = _source_citation_index(entry, idx)
    return result


_FENCED_CODE_SPLIT_RE = re.compile(r"(```[\s\S]*?```|~~~[\s\S]*?~~~)")
_ALIGN_INLINE_TOKEN_RE = re.compile(
    r"(`[^`\n]+`)"
    r"|(!\[[^\]]*\]\([^)\n]+\))"
    r"|(\[[^\]\n]+\]\((https?://[^)\s]+)(?:\s+\"[^\"]*\")?\))"
    r"|(https?://[^\s<>)\]]+)"
)
_FOLLOWING_CITATION_RE = re.compile(r"^\s*\[(?:S\d+|\d+)\]")


def align_report_citations(markdown: str, sources: list[dict[str, Any]]) -> str:
    """Append matching [S<n>] tags after inline links/bare URLs matching captured sources (skip code & images)."""
    text = str(markdown or "")
    if not text or not sources:
        return text

    deduped = deduplicate_sources(sources)
    url_to_tag: dict[str, str] = {}
    for idx, src in enumerate(deduped, start=1):
        cit_idx = _source_citation_index(src, idx)
        tag = f"S{cit_idx}"
        primary_norm = normalize_web_url(src.get("url"))
        if primary_norm and primary_norm not in url_to_tag:
            url_to_tag[primary_norm] = tag
        for alias in src.get("alias_urls") or []:
            alias_norm = normalize_web_url(alias) if "://" in str(alias) else str(alias).strip()
            if alias_norm and alias_norm not in url_to_tag:
                url_to_tag[alias_norm] = tag

    if not url_to_tag:
        return text

    def _align_segment(segment: str) -> str:
        out: list[str] = []
        pos = 0
        for match in _ALIGN_INLINE_TOKEN_RE.finditer(segment):
            if match.start() > pos:
                out.append(segment[pos : match.start()])
            inline_code, md_img, md_link, link_url, bare_url = match.groups()
            token = match.group(0)
            if inline_code or md_img:
                out.append(token)
                pos = match.end()
                continue

            tail = segment[match.end() :]
            already_cited = bool(_FOLLOWING_CITATION_RE.match(tail))

            if md_link and link_url:
                tag = url_to_tag.get(normalize_web_url(link_url))
                if tag and not already_cited:
                    out.append(f"{token} [{tag}]")
                else:
                    out.append(token)
            elif bare_url:
                stripped_url = bare_url.rstrip(".,;:!?)。，；：！？】》")
                trailing_punct = bare_url[len(stripped_url) :]
                tag = url_to_tag.get(normalize_web_url(stripped_url))
                if tag and not already_cited:
                    out.append(f"{stripped_url} [{tag}]{trailing_punct}")
                else:
                    out.append(token)
            else:
                out.append(token)
            pos = match.end()

        if pos < len(segment):
            out.append(segment[pos:])
        return "".join(out)

    parts = _FENCED_CODE_SPLIT_RE.split(text)
    for idx in range(0, len(parts), 2):
        parts[idx] = _align_segment(parts[idx])
    return "".join(parts)


@dataclass(frozen=True)
class AdapterEvent:
    """Normalized internal event yielded by any external HarnessAdapter."""

    kind: str
    data: dict[str, Any]
    at: float = 0.0

    def __post_init__(self) -> None:
        if not self.at:
            object.__setattr__(self, "at", time.time())


_REASONING_EFFORT_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}\Z")


def normalize_reasoning_effort(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = raw.strip().lower()
    if not cleaned or not _REASONING_EFFORT_RE.fullmatch(cleaned):
        return ""
    return cleaned


def build_turn_meta(
    *,
    turn_id: str,
    harness_id: str,
    harness_name: str,
    model: str,
    mode: str,
    status: str,
    reasoning_effort: str = "",
    transport_used: str = "",
    resumed_native: bool = False,
    handoff_applied: bool = False,
    duration_ms: int | None = None,
    token_usage: dict[str, int | None] | None = None,
) -> dict[str, Any]:
    clean_transport = str(transport_used or "").strip().lower()
    if clean_transport not in {"acp", "cli", "http"}:
        clean_transport = ""
    return {
        "turn_id": turn_id,
        "harness_id": harness_id,
        "harness_name": harness_name,
        "model": model,
        "reasoning_effort": normalize_reasoning_effort(reasoning_effort),
        "transport_used": clean_transport,
        "mode": mode,
        "status": status,
        "resumed_native": bool(resumed_native),
        "handoff_applied": bool(handoff_applied),
        "duration_ms": _safe_int(duration_ms),
        "token_usage": normalize_token_usage(token_usage),
    }


def workspace_file_payload(
    sid: str,
    *,
    rel_path: str,
    name: str,
    category: str,
    size_bytes: int,
    mime_type: str,
    modified_at: float,
    op: str | None = None,
) -> dict[str, Any]:
    encoded_path = quote(rel_path, safe="/")
    base_url = f"/api/research/fingpt-harness/sessions/{sid}/files/{encoded_path}"
    payload: dict[str, Any] = {
        "path": rel_path,
        "name": name,
        "category": category,
        "size_bytes": max(0, int(size_bytes)),
        "mime_type": mime_type,
        "modified_at": float(modified_at),
        "preview_url": base_url,
        "download_url": f"{base_url}?download=1",
    }
    if op:
        payload["op"] = op
    return payload


def empty_ledger() -> dict[str, Any]:
    return {
        "version": 1,
        "native_sessions": {},
        "last_executed_harness_id": None,
        "next_source_number": 1,
        "messages": [],
        "plan": [],
        "sources": [],
        "steps": [],
        "turns": [],
        "workspace_files": [],
    }


class SessionLedgerStore:
    """Atomic, RLock-protected per-session ledger storage under <session_root>/.control/."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, dict[str, Any]] = {}

    def _path(self, session_root: Path) -> Path:
        return session_root / ".control" / LEDGER_FILENAME

    def load(self, sid: str, session_root: Path) -> dict[str, Any]:
        with self._lock:
            cached = self._cache.get(sid)
            if cached is not None:
                return copy.deepcopy(cached)
            path = self._path(session_root)
            if not path.is_file():
                fresh = empty_ledger()
                self._cache[sid] = copy.deepcopy(fresh)
                return fresh
            try:
                raw = path.read_bytes()
                if len(raw) > MAX_LEDGER_BYTES:
                    raise HarnessRuntimeError("会话账本超出容量限制", "harness_ledger_limit", 409)
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise TypeError("ledger_not_dict")
            except HarnessRuntimeError:
                raise
            except (OSError, ValueError, TypeError) as exc:
                log.warning(
                    "fingpt_harness_ledger_unreadable",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError(
                    "外置 Harness 会话账本不可读", "harness_ledger_invalid", 409
                ) from exc
            merged = empty_ledger()
            merged.update(parsed)
            self._cache[sid] = copy.deepcopy(merged)
            return merged

    def save(self, sid: str, session_root: Path, ledger: dict[str, Any]) -> None:
        with self._lock:
            encoded = json.dumps(ledger, ensure_ascii=False).encode("utf-8")
            if len(encoded) > MAX_LEDGER_BYTES:
                raise HarnessRuntimeError(
                    "会话账本容量已满，请新建外置研究会话", "harness_ledger_limit", 409
                )
            control_dir = session_root / ".control"
            control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self._path(session_root)
            fd, tmp_name = tempfile.mkstemp(prefix=".ledger-", dir=control_dir)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(tmp_name, 0o600)
                os.replace(tmp_name, target)
                self._cache[sid] = copy.deepcopy(ledger)
            except OSError as exc:
                log.error(
                    "fingpt_harness_ledger_save_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError(
                    "保存外置 Harness 会话账本失败", "harness_ledger_save_failed", 500
                ) from exc
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

    def invalidate(self, sid: str) -> None:
        with self._lock:
            self._cache.pop(sid, None)


def append_source(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    source_kind: str,
    title: str,
    provider: str = "",
    dataset_id: str | None = None,
    as_of: str | None = None,
    url: str | None = None,
    accessed_at: str | None = None,
    excerpt: str | None = None,
) -> dict[str, Any]:
    """Register or deduplicate a numbered [S1]..[Sn] source with strict source_kind separation."""
    clean_url = sanitize_url(url)
    clean_dataset = str(dataset_id).strip() if dataset_id else None
    kind = normalize_source_kind(source_kind, url=clean_url, dataset_id=clean_dataset)
    clean_title = str(title or clean_dataset or clean_url or "参考来源").strip()[:240]
    clean_provider = str(
        provider or ("DataHub" if kind == "datahub" else "Web" if kind == "web" else "Workspace")
    ).strip()[:120]
    clean_asof = str(as_of).strip()[:64] if as_of else None
    clean_accessed = (
        str(accessed_at).strip()[:64] if accessed_at else (utc_now_iso() if kind == "web" else None)
    )
    clean_excerpt = str(excerpt).strip()[:600] if excerpt else None

    norm_url = normalize_web_url(clean_url) if kind == "web" else ""
    probe_item = {
        "title": clean_title,
        "provider": clean_provider,
        "url": clean_url,
        "accessed_at": clean_accessed,
        "excerpt": clean_excerpt,
        "visit_count": 1,
    }
    td_key = _web_title_domain_key(probe_item) if kind == "web" else None

    for existing in ledger["sources"]:
        if existing.get("source_kind") != kind:
            continue
        if kind == "datahub" and clean_dataset and existing.get("dataset_id") == clean_dataset:
            return existing
        if kind == "web":
            existing_norm = normalize_web_url(existing.get("url"))
            existing_td = _web_title_domain_key(existing)
            if (norm_url and existing_norm and existing_norm == norm_url) or (
                td_key and existing_td and existing_td == td_key
            ):
                _merge_web_source(existing, probe_item)
                return existing
        if (
            kind == "document"
            and clean_title
            and existing.get("title") == clean_title
            and existing.get("turn_id") == turn_id
        ):
            return existing

    num = int(ledger.get("next_source_number") or (len(ledger["sources"]) + 1))
    source_id = f"S{num}"
    ledger["next_source_number"] = num + 1
    item = {
        "id": source_id,
        "source_kind": kind,
        "title": clean_title,
        "provider": clean_provider,
        "dataset_id": clean_dataset if kind == "datahub" else None,
        "as_of": clean_asof,
        "url": clean_url if kind == "web" else None,
        "accessed_at": clean_accessed,
        "excerpt": clean_excerpt,
        "turn_id": turn_id,
        "visit_count": 1,
    }
    ledger["sources"].append(item)
    return item


def upsert_step(
    ledger: dict[str, Any],
    *,
    step_id: str,
    turn_id: str,
    kind: Literal["thinking", "tool_call", "step"],
    title: str,
    tool_name: str | None = None,
    status: str = "completed",
    summary: str = "",
    arguments: Any = None,
    result_summary: str | None = None,
    source_ids: list[str] | None = None,
    duration_ms: int | None = None,
) -> dict[str, Any]:
    """Create or update a collapsible step/thinking/tool_call entry in the ledger."""
    safe_args = activity_value(arguments) if arguments is not None else None
    safe_summary = str(summary or "")[:4000]
    safe_result = str(result_summary)[:4000] if result_summary is not None else None
    clean_sids = [str(s) for s in (source_ids or []) if isinstance(s, str) and s.strip()]

    for existing in ledger["steps"]:
        if existing.get("id") == step_id and existing.get("turn_id") == turn_id:
            if title:
                existing["title"] = str(title)[:240]
            if tool_name is not None:
                existing["tool_name"] = str(tool_name)[:120] or None
            if status:
                existing["status"] = str(status)[:40]
            if safe_summary:
                if kind == "thinking" and existing.get("summary") and status == "running":
                    existing["summary"] = (existing["summary"] + safe_summary)[:8000]
                else:
                    existing["summary"] = safe_summary
            if safe_args is not None:
                existing["arguments"] = safe_args
            if safe_result is not None:
                existing["result_summary"] = safe_result
            if clean_sids:
                merged_ids = list(existing.get("source_ids") or [])
                for sid in clean_sids:
                    if sid not in merged_ids:
                        merged_ids.append(sid)
                existing["source_ids"] = merged_ids
            if duration_ms is not None:
                existing["duration_ms"] = _safe_int(duration_ms)
            return existing

    entry = {
        "id": step_id,
        "turn_id": turn_id,
        "kind": kind,
        "title": str(title or tool_name or kind)[:240],
        "tool_name": str(tool_name)[:120] if tool_name else None,
        "status": str(status or "completed")[:40],
        "summary": safe_summary,
        "arguments": safe_args,
        "result_summary": safe_result,
        "source_ids": clean_sids,
        "duration_ms": _safe_int(duration_ms),
    }
    ledger["steps"].append(entry)
    return entry


def project_session_summary(
    row: dict[str, Any], ledger: dict[str, Any] | None = None
) -> dict[str, Any]:
    turns = ledger.get("turns", []) if isinstance(ledger, dict) else []
    last_turn = turns[-1] if turns else None
    return {
        "id": row["id"],
        "title": row.get("title") or "新研究会话",
        "session_family": row.get("session_family") or SESSION_FAMILY_EXTERNAL,
        "harness_id": row.get("harness_id") or "",
        "harness_name": row.get("harness_name") or row.get("harness_id") or "",
        "model": row.get("model") or "",
        "reasoning_effort": normalize_reasoning_effort(row.get("reasoning_effort")),
        "mode": row.get("research_mode") or row.get("harness_mode") or "quick",
        "status": row.get("status") or "idle",
        "turn_count": len(turns),
        "last_turn_meta": copy.deepcopy(last_turn) if isinstance(last_turn, dict) else None,
        "created_at": float(row.get("created_at") or row.get("updated_at") or 0.0),
        "updated_at": float(row.get("updated_at") or 0.0),
    }


def compute_quality_summary(
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute source caliber breakdown and detected gaps for the 4-Tab Sources & Evidence header."""
    sources = deduplicate_sources([s for s in ledger.get("sources", []) if isinstance(s, dict)])
    datahub_count = sum(1 for s in sources if s.get("source_kind") == "datahub")
    web_count = sum(1 for s in sources if s.get("source_kind") == "web")
    doc_sources = sum(1 for s in sources if s.get("source_kind") == "document")
    input_docs = sum(
        1
        for f in (workspace_files or [])
        if isinstance(f, dict) and f.get("category") in {"uploads", "references"}
    )
    document_count = max(doc_sources, input_docs)

    gaps: list[str] = []
    seen_gaps: set[str] = set()
    for step in ledger.get("steps", []):
        if not isinstance(step, dict) or step.get("status") != "failed":
            continue
        tool_name = str(step.get("tool_name") or "").strip().lower()
        title = str(step.get("title") or step.get("tool_name") or "工具调用").strip()
        detail = str(step.get("result_summary") or step.get("summary") or "").strip()
        if (
            web_count > 0
            and not detail
            and (
                "web_search" in tool_name
                or tool_name in {"web", "search"}
                or title in {"联网搜索", "web_search", "Web Search"}
            )
        ):
            continue
        msg = f"{title}：{detail[:120]}" if detail else f"{title} 未取得结果"
        if msg not in seen_gaps:
            seen_gaps.add(msg)
            gaps.append(msg)
        if len(gaps) >= 10:
            break

    return {
        "source_count": len(sources),
        "datahub_count": datahub_count,
        "web_count": web_count,
        "document_count": document_count,
        "gaps": gaps,
    }


def project_session_detail(
    row: dict[str, Any],
    ledger: dict[str, Any],
    workspace_files: list[dict[str, Any]],
    *,
    active_turn_id: str | None = None,
    last_event_seq: int = 0,
    input_files: list[dict[str, Any]] | None = None,
    artifact_files: list[dict[str, Any]] | None = None,
    user_notes: dict[str, Any] | None = None,
    ai_notes: list[dict[str, Any]] | None = None,
    organization: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project the unified SessionDetail JSON contract across M1 5-artifact + M2 4-tab structures."""
    status = "running" if active_turn_id else (row.get("status") or "idle")
    if status == "running" and active_turn_id is None:
        status = "interrupted"

    deduped_sources = deduplicate_sources(
        [s for s in ledger.get("sources", []) if isinstance(s, dict)]
    )
    turns_by_id = {
        t["turn_id"]: copy.deepcopy(t)
        for t in ledger.get("turns", [])
        if isinstance(t, dict) and t.get("turn_id")
    }
    messages: list[dict[str, Any]] = []
    for msg in ledger.get("messages", []):
        if not isinstance(msg, dict):
            continue
        item = copy.deepcopy(msg)
        tid = item.get("turn_id")
        if item.get("role") == "assistant":
            if tid and tid in turns_by_id:
                item["turn_meta"] = turns_by_id[tid]
            if not item.get("streaming") and deduped_sources and isinstance(item.get("text"), str):
                item["text"] = align_report_citations(item["text"], deduped_sources)
        messages.append(item)

    resolved_inputs = (
        copy.deepcopy(input_files)
        if input_files is not None
        else [
            {
                **copy.deepcopy(f),
                "included_in_turn": bool(f.get("included_in_turn", True)),
                "source_type": str(
                    f.get("source_type")
                    or ("upload" if f.get("category") == "uploads" else "knowledge")
                ),
            }
            for f in workspace_files
            if isinstance(f, dict) and f.get("category") in {"uploads", "references"}
        ]
    )
    resolved_artifacts = (
        copy.deepcopy(artifact_files)
        if artifact_files is not None
        else [
            copy.deepcopy(f)
            for f in workspace_files
            if isinstance(f, dict) and f.get("category") == "artifacts"
        ]
    )
    resolved_user_notes = (
        copy.deepcopy(user_notes)
        if isinstance(user_notes, dict)
        else {"content": "", "inject_to_context": False, "updated_at": 0.0}
    )
    resolved_ai_notes = copy.deepcopy(ai_notes) if isinstance(ai_notes, list) else []
    resolved_org = (
        copy.deepcopy(organization)
        if isinstance(organization, dict)
        else {
            "pinned": bool(row.get("pinned", False)),
            "archived": bool(row.get("archived", False)),
            "folder_id": row.get("folder_id"),
        }
    )

    return {
        "id": row["id"],
        "title": row.get("title") or "新研究会话",
        "session_family": SESSION_FAMILY_EXTERNAL,
        "harness_id": row.get("harness_id") or "",
        "harness_name": row.get("harness_name") or row.get("harness_id") or "",
        "model": row.get("model") or "",
        "reasoning_effort": normalize_reasoning_effort(row.get("reasoning_effort")),
        "mode": row.get("research_mode") or row.get("harness_mode") or "quick",
        "status": status,
        "active_turn_id": active_turn_id,
        "last_event_seq": max(0, int(last_event_seq)),
        "can_cancel": bool(active_turn_id),
        "as_of": row.get("as_of"),
        "created_at": float(row.get("created_at") or row.get("updated_at") or 0.0),
        "updated_at": float(row.get("updated_at") or 0.0),
        "messages": messages,
        "plan": copy.deepcopy(ledger.get("plan", [])),
        "sources": deduped_sources,
        "steps": copy.deepcopy(ledger.get("steps", [])),
        "workspace_files": copy.deepcopy(workspace_files),
        "input_files": resolved_inputs,
        "artifact_files": resolved_artifacts,
        "user_notes": resolved_user_notes,
        "ai_notes": resolved_ai_notes,
        "organization": resolved_org,
        "quality_summary": compute_quality_summary(ledger, workspace_files),
        "turns": copy.deepcopy(ledger.get("turns", [])),
    }
