"""Multi-source News Center aggregator backed by registered DataHub external media sources.

All feeds resolve their upstream endpoints directly from ``EXTERNAL_SOURCES`` in
``app.research_web.datahub.external_sources`` (single source of truth). Items are
retained in a 48-hour sliding window persisted atomically per account store root and
clustered via inverted-bigram Jaccard similarity with 24-hour half-life independent-
source heat scoring.

Phase 1 enhancements:
- Streamlined live-verified source roster (removed crypto, Sogou Weixin, HTTP-403
  BLS/EIA; added Gelonghui 7x24, WSCN global articles, Gov.cn policy/news, HKEX RSS,
  and Fed speeches/FOMC monetary policy statements).
- Zero-LLM deterministic matching for active holdings (read-only WorkDisk PIT lake
  ``trade_decision_journal``), user watchlist (``research.store``), explicit A/HK/US
  codes, and Logic OS active themes (read-only ``logic_themes``/``logic_entities``).
- Non-blocking background headline translation for overseas English items (cached in
  the 48h cache file by stable item ID) and on-demand fulltext translation helper.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import httpx

from core.observability import get_logger

from .. import tenant_policy
from ..datahub import pit_facade
from ..datahub.external_sources import EXTERNAL_SOURCES
from ..model_credentials import execute as execute_model_credential
from ..model_credentials import resolve_runtime_credential_context
from ..store import StoreError
from .news_parts.clustering import build_events, build_snapshot
from .news_parts.constants import (
    _CORP_SUFFIX_RE,
    _EXPLICIT_CN_BARE_RE,
    _EXPLICIT_CN_SUFFIX_RE,
    _EXPLICIT_HK_SUFFIX_RE,
    _EXPLICIT_US_CASHTAG_RE,
    _EXPLICIT_US_EXCHANGE_RE,
    _EXPLICIT_US_SUFFIX_RE,
    _GENERIC_ZH_2CHAR_BLOCKLIST,
    _INLINE_NAME_CODE_RE,
    _INLINE_PREFIX_NOISE_RE,
    _KNOWN_GLOBAL_ALIASES,
    _KNOWN_GLOBAL_DISPLAY_NAMES,
    _THEME_SPLIT_RE,
    _US_TICKER_STOPWORDS,
    AD_RE,
    ASCII_LETTER_RE,
    BASE_SRC_RE,
    BRACKET_TITLE_RE,
    CACHE_FILENAME,
    CATS,
    CJK_RE,
    CODE_FENCE_RE,
    EXTRA_CATS,
    GLH_PREFIX_RE,
    HOT_KW_RE,
    HOT_WORDS,
    KEEP_MS,
    MAX_BODY_TRANSLATE_CACHE,
    MAX_EVENTS_RETURNED,
    MAX_RESPONSE_BYTES,
    MAX_STORE_ITEMS,
    MEDIA_FEED_SPECS,
    NORM_PREFIX_RE,
    PREFIX_BRACKET_RE,
    SHANGHAI_TZ,
    TAG_RE,
    TAXONOMY,
    TRANSLATE_BATCH_SIZE,
    TRANSLATE_ERROR_COOLDOWN_MS,
    TRANSLATE_RATE_LIMIT_COOLDOWN_MS,
    UA,
    WS_RE,
    MediaFeedSpec,
    _bigrams,
    _canonical_symbol,
    _classify,
    _cls_sign,
    _endpoint_url,
    _is_english_text,
    _norm_title,
    _parse_ts_ms,
    _score_of,
    _split_title,
    _strip_html,
    parse_rss_xml,
)
from .news_parts.context_matching import (
    _DIM_ASSET_NAMES_CACHE,
    _add_theme_term,
    _annotate_events_context,
    _clean_inline_company_name,
    _company_name_aliases,
    _compile_asset_rule,
    _compile_theme_rule,
    _CompiledAssetRule,
    _CompiledThemeRule,
    _extract_explicit_symbols,
    _extract_inline_asset_names,
    _is_blocked_short_name,
    _load_active_holdings,
    _load_active_logic_themes,
    _load_dim_asset_names,
    _load_watchlist_items,
    _match_logic_themes,
    _rule_matches_text,
    _safe_json_loads,
    _sqlite_table_exists,
)
from .news_parts.feed_fetchers import _fetch_json, _fetch_text, fetch_feed_items
from .news_parts.translation import (
    _BODY_TRANSLATE_CACHE,
    _call_chat_json,
    _resolve_lightweight_model,
    _resolve_model_credential,
    _strip_json_fences,
    _translate_headline_batch_via_llm,
    translate_event_body,
)
from .sources import safe_url

log = get_logger(__name__)

HeadlineTranslator = Callable[[Any, dict[str, str]], Awaitable[dict[str, str] | None]]


class _AccountNewsCenter:
    """Per-account 48h cache, SWR refresh coordinator, and async headline translator."""

    def __init__(
        self,
        cache_path: Path,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        headline_translator: HeadlineTranslator | None = None,
    ) -> None:
        self.cache_path = cache_path
        self._transport = transport
        self._headline_translator = headline_translator
        self._store: dict[str, dict[str, Any]] = {}
        self._translations: dict[str, str] = {}
        self._translate_cooldown: dict[str, int] = {}
        self._translate_task: asyncio.Task[None] | None = None
        self._store_version = 1
        self._snap: dict[str, Any] | None = None
        self._snap_version = 0
        self._snap_context_sig = ""
        self._last_build_ms = 0
        self._last_save_ms = 0
        self._refresh_task: asyncio.Task[None] | None = None
        self._background_tasks: set[asyncio.Task[Any]] = set()
        self._source_states: dict[str, dict[str, Any]] = {
            spec.id: {"last": 0, "ok": None, "count": 0, "error": ""} for spec in MEDIA_FEED_SPECS
        }
        self._load_cache()
        self._trim_store()

    def _trim_store(self) -> bool:
        if len(self._store) <= MAX_STORE_ITEMS:
            return False
        newest = sorted(self._store, key=lambda k: int(self._store[k].get("ts") or 0), reverse=True)
        for key in newest[MAX_STORE_ITEMS:]:
            del self._store[key]
            self._translations.pop(key, None)
        return True

    def _apply_cached_translation(self, item: dict[str, Any]) -> None:
        item_id = str(item.get("id") or "")
        raw_title = str(item.get("title") or "")
        if (
            (item.get("lang") == "en" or item.get("overseas"))
            and not item.get("titleEn")
            and _is_english_text(raw_title)
        ):
            item["titleEn"] = raw_title
        translated = self._translations.get(item_id)
        if translated:
            if not item.get("titleEn") and _is_english_text(str(item.get("title") or "")):
                item["titleEn"] = str(item.get("title") or "")
            item["title"] = translated

    def _load_cache(self) -> None:
        if not self.cache_path.is_file():
            return
        try:
            payload = json.loads(self.cache_path.read_text(encoding="utf-8"))
            saved_translations = payload.get("translations")
            if isinstance(saved_translations, dict):
                for k, v in saved_translations.items():
                    if isinstance(k, str) and isinstance(v, str) and v.strip():
                        self._translations[k] = v.strip()[:160]
            now_ms = int(time.time() * 1000)
            for item in payload.get("items") or []:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("id") or "")
                ts = int(item.get("ts") or 0)
                if item_id and ts > 0 and now_ms - ts < KEEP_MS:
                    self._apply_cached_translation(item)
                    self._store[item_id] = item
            # Prune orphaned translation entries
            self._translations = {k: v for k, v in self._translations.items() if k in self._store}
            saved_sources = payload.get("source_states")
            if isinstance(saved_sources, dict):
                for sid, st in saved_sources.items():
                    if sid in self._source_states and isinstance(st, dict):
                        self._source_states[sid].update(
                            {
                                "ok": st.get("ok"),
                                "count": int(st.get("count") or 0),
                                "error": str(st.get("error") or ""),
                            }
                        )
        except (OSError, ValueError, TypeError) as exc:
            log.warning("news_center_cache_load_failed", error_type=type(exc).__name__)

    def _save_cache(self, *, force: bool = False) -> None:
        now_ms = int(time.time() * 1000)
        if not force and now_ms - self._last_save_ms < 25_000:
            return
        self._last_save_ms = now_ms
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            items = sorted(self._store.values(), key=lambda x: int(x.get("ts") or 0), reverse=True)[
                :MAX_STORE_ITEMS
            ]
            active_ids = {str(it.get("id") or "") for it in items}
            translations = {k: v for k, v in self._translations.items() if k in active_ids and v}
            payload = {
                "schema_version": 2,
                "saved_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
                "items": items,
                "translations": translations,
                "source_states": {
                    sid: {"ok": st["ok"], "count": st["count"], "error": st["error"]}
                    for sid, st in self._source_states.items()
                },
            }
            tmp = self.cache_path.with_name(f".{self.cache_path.name}.{os.getpid()}.{now_ms}.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.cache_path)
        except OSError as exc:
            log.warning("news_center_cache_save_failed", error_type=type(exc).__name__)

    def _collect_context(
        self, research: Any
    ) -> tuple[
        list[dict[str, str]], list[dict[str, str]], list[dict[str, Any]], dict[str, str], str
    ]:
        holdings = _load_active_holdings() if research is not None else []
        watchlist = _load_watchlist_items(research) if research is not None else []
        logic_themes = _load_active_logic_themes(research) if research is not None else []
        asset_names = _load_dim_asset_names() if research is not None else {}
        sig = hashlib.sha256(
            json.dumps(
                {"h": holdings, "w": watchlist, "t": logic_themes, "dn": len(asset_names)},
                ensure_ascii=False,
                sort_keys=True,
            ).encode()
        ).hexdigest()
        return holdings, watchlist, logic_themes, asset_names, sig

    def _rebuild_snapshot(self, research: Any = None) -> dict[str, Any]:
        holdings, watchlist, logic_themes, asset_names, sig = self._collect_context(research)
        self._snap = build_snapshot(
            list(self._store.values()),
            self._source_states,
            holdings=holdings,
            watchlist=watchlist,
            logic_themes=logic_themes,
            asset_names=asset_names,
        )
        self._last_build_ms = int(time.time() * 1000)
        self._snap_version = self._store_version
        self._snap_context_sig = sig
        return self._snap

    def _collect_untranslated_batch(self, *, now_ms: int) -> dict[str, str]:
        candidates = sorted(
            self._store.values(),
            key=lambda x: int(x.get("ts") or 0),
            reverse=True,
        )
        batch: dict[str, str] = {}
        for item in candidates:
            if len(batch) >= TRANSLATE_BATCH_SIZE:
                break
            item_id = str(item.get("id") or "")
            if not item_id or item_id in self._translations:
                continue
            if now_ms < int(self._translate_cooldown.get(item_id) or 0):
                continue
            raw_title = str(item.get("title") or "").strip()
            if not raw_title or not item.get("overseas"):
                continue
            if not _is_english_text(raw_title):
                continue
            batch[item_id] = str(item.get("titleEn") or raw_title)
        return batch

    def _schedule_headline_translation(self, research: Any) -> None:
        """Kick off a bounded, non-blocking background task to translate overseas English titles."""
        if research is None and self._headline_translator is None:
            return
        if self._translate_task is not None and not self._translate_task.done():
            return
        now_ms = int(time.time() * 1000)
        batch = self._collect_untranslated_batch(now_ms=now_ms)
        if not batch:
            return

        async def _run_translate() -> None:
            try:
                if self._headline_translator is not None:
                    translated = await self._headline_translator(research, batch)
                else:
                    translated = await _translate_headline_batch_via_llm(research, batch)
                if translated is None:
                    # Model unconfigured -> silent graceful no-op with cooldown
                    until = int(time.time() * 1000) + TRANSLATE_ERROR_COOLDOWN_MS
                    for item_id in batch:
                        self._translate_cooldown[item_id] = until
                    return
                changed = False
                for item_id, zh_title in translated.items():
                    clean_zh = WS_RE.sub(" ", str(zh_title or "")).strip()[:160]
                    if not clean_zh:
                        continue
                    self._translations[item_id] = clean_zh
                    self._translate_cooldown.pop(item_id, None)
                    item = self._store.get(item_id)
                    if item is not None:
                        if not item.get("titleEn") and _is_english_text(
                            str(item.get("title") or "")
                        ):
                            item["titleEn"] = str(item.get("title") or "")
                        if item.get("title") != clean_zh:
                            item["title"] = clean_zh
                            cats = _classify(
                                f"{item['title']} {item.get('titleEn', '')} {item.get('text', '')}"
                            )
                            if item.get("overseas") and "海外" not in cats:
                                cats.append("海外")
                            item["cats"] = cats
                            item["score"] = _score_of(item)
                            changed = True
                if changed:
                    self._store_version += 1
                    self._save_cache(force=True)
            except httpx.HTTPStatusError as exc:
                cooldown = (
                    TRANSLATE_RATE_LIMIT_COOLDOWN_MS
                    if exc.response.status_code == 429
                    else TRANSLATE_ERROR_COOLDOWN_MS
                )
                until = int(time.time() * 1000) + cooldown
                for item_id in batch:
                    self._translate_cooldown[item_id] = until
                log.warning(
                    "news_center_headline_translate_http_failed",
                    status_code=exc.response.status_code,
                )
            except Exception as exc:  # noqa: BLE001 - translation is strictly best-effort
                until = int(time.time() * 1000) + TRANSLATE_ERROR_COOLDOWN_MS
                for item_id in batch:
                    self._translate_cooldown[item_id] = until
                log.warning(
                    "news_center_headline_translate_failed",
                    error_type=type(exc).__name__,
                )

        task = asyncio.create_task(_run_translate())
        self._translate_task = task
        self._background_tasks.add(task)

        def _cleanup(done_task: asyncio.Task[None]) -> None:
            self._background_tasks.discard(done_task)
            if self._translate_task is done_task:
                self._translate_task = None

        task.add_done_callback(_cleanup)

    async def _fetch_feed(
        self, client: httpx.AsyncClient, spec: MediaFeedSpec
    ) -> list[dict[str, Any]]:
        return await fetch_feed_items(client, spec)

    async def refresh(self, *, force: bool = False) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            await self._refresh_task
            return

        async def _run() -> None:
            now_ms = int(time.time() * 1000)
            due = [
                spec
                for spec in MEDIA_FEED_SPECS
                if force or (now_ms - int(self._source_states[spec.id]["last"])) >= spec.every_ms
            ]
            if not due:
                return
            previous_states = {spec.id: self._source_states[spec.id].copy() for spec in due}
            dirty = False
            client_kwargs: dict[str, Any] = {
                "follow_redirects": True,
                "max_redirects": 5,
            }
            if self._transport is not None:
                client_kwargs["transport"] = self._transport

            async with httpx.AsyncClient(**client_kwargs) as client:

                async def _poll_one(spec: MediaFeedSpec) -> None:
                    nonlocal dirty
                    self._source_states[spec.id]["last"] = int(time.time() * 1000)
                    try:
                        raw_items = await self._fetch_feed(client, spec)
                        now_poll = int(time.time() * 1000)
                        valid_count = 0
                        for x in raw_items:
                            title = str(x.get("title") or "").strip()
                            ts = int(x.get("ts") or 0)
                            if (
                                not title
                                or not ts
                                or AD_RE.search(title)
                                or (now_poll - ts) >= KEEP_MS
                                or ts > now_poll + 600_000
                            ):
                                continue
                            valid_count += 1
                            item_id = str(x["id"])
                            prev = self._store.get(item_id)
                            item: dict[str, Any] = {
                                **x,
                                "src": spec.id,
                                "srcName": x.get("srcName") or spec.name,
                                "datahubSource": spec.datahub_source,
                                "tier": spec.tier,
                                "overseas": spec.overseas,
                                "lang": x.get("lang") or spec.lang or "zh",
                                "firstSeen": (prev or {}).get("firstSeen") or now_poll,
                            }
                            if item["lang"] == "en" and _is_english_text(item["title"]):
                                item["titleEn"] = item.get("titleEn") or item["title"]
                            self._apply_cached_translation(item)
                            item["flag"] = max(
                                int(item.get("flag") or 0), int((prev or {}).get("flag") or 0)
                            )
                            if (
                                not item.get("flagNote")
                                and prev is not None
                                and prev.get("flagNote")
                            ):
                                item["flagNote"] = prev["flagNote"]
                            cats = _classify(
                                f"{item['title']} {item.get('titleEn', '')} {item.get('text', '')}"
                            )
                            if item["overseas"] and "海外" not in cats:
                                cats.append("海外")
                            if spec.id in ("gov-policy", "gov-news") and "政策·监管" not in cats:
                                cats.append("政策·监管")
                            if spec.id == "hkex" and "港股" not in cats:
                                cats.append("港股")
                            item["cats"] = cats
                            item["score"] = _score_of(item)
                            if (
                                prev is None
                                or prev.get("title") != item["title"]
                                or prev.get("ts") != item["ts"]
                                or prev.get("flag") != item["flag"]
                            ):
                                dirty = True
                            self._store[item_id] = item
                        self._source_states[spec.id].update(
                            {"ok": True, "count": valid_count, "error": ""}
                        )
                    except httpx.HTTPStatusError as exc:
                        err_msg = f"HTTP {exc.response.status_code}"
                        self._source_states[spec.id].update({"ok": False, "error": err_msg})
                        log.info(
                            "news_center_source_poll_failed",
                            source=spec.id,
                            datahub_source=spec.datahub_source,
                            error=err_msg,
                        )
                    except (
                        httpx.HTTPError,
                        OSError,
                        RuntimeError,
                        ValueError,
                        TypeError,
                        LookupError,
                        ArithmeticError,
                        ElementTree.ParseError,
                    ) as exc:
                        err_msg = str(exc).partition("\n")[0].strip()[:80] or type(exc).__name__
                        self._source_states[spec.id].update({"ok": False, "error": err_msg})
                        log.info(
                            "news_center_source_poll_failed",
                            source=spec.id,
                            datahub_source=spec.datahub_source,
                            error=err_msg,
                        )

                await asyncio.gather(*(_poll_one(spec) for spec in due))

            expire_now = int(time.time() * 1000)
            expired_ids = [
                k for k, v in self._store.items() if expire_now - int(v.get("ts") or 0) > KEEP_MS
            ]
            for k in expired_ids:
                del self._store[k]
                self._translations.pop(k, None)
                dirty = True
            if self._trim_store():
                dirty = True
            if dirty or any(
                self._source_states[sid][key] != previous[key]
                for sid, previous in previous_states.items()
                for key in ("ok", "count", "error")
            ):
                self._store_version += 1
                self._save_cache(force=force)

        task = asyncio.create_task(_run())
        self._refresh_task = task
        try:
            await task
        finally:
            if self._refresh_task is task:
                self._refresh_task = None

    def _schedule_background_refresh(self, *, force: bool = False, research: Any = None) -> None:
        if self._refresh_task is not None and not self._refresh_task.done():
            return

        async def _bg() -> None:
            try:
                await self.refresh(force=force)
                self._schedule_headline_translation(research)
                if self._snap_version != self._store_version:
                    self._rebuild_snapshot(research)
            except (
                httpx.HTTPError,
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
                LookupError,
                ArithmeticError,
                ElementTree.ParseError,
            ) as exc:
                log.warning("news_center_bg_refresh_failed", error_type=type(exc).__name__)

        task = asyncio.create_task(_bg())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    def _needs_rebuild(self, *, now_ms: int, sig: str) -> tuple[bool, bool]:
        stale_time = (now_ms - self._last_build_ms) >= 30_000
        stale_data = self._snap_version != self._store_version
        stale_ctx = self._snap_context_sig != sig
        return (stale_time or stale_data or stale_ctx), stale_time

    async def get_feed(self, *, refresh: bool = False, research: Any = None) -> dict[str, Any]:
        now_ms = int(time.time() * 1000)
        if refresh:
            await self.refresh(force=True)
            self._schedule_headline_translation(research)
            return self._rebuild_snapshot(research)

        holdings, watchlist, logic_themes, asset_names, sig = self._collect_context(research)
        if self._snap is not None:
            needs_rebuild, stale_time = self._needs_rebuild(now_ms=now_ms, sig=sig)
            if not needs_rebuild:
                self._schedule_headline_translation(research)
                return self._snap
            snap = build_snapshot(
                list(self._store.values()),
                self._source_states,
                holdings=holdings,
                watchlist=watchlist,
                logic_themes=logic_themes,
                asset_names=asset_names,
            )
            self._snap = snap
            self._last_build_ms = now_ms
            self._snap_version = self._store_version
            self._snap_context_sig = sig
            if stale_time:
                self._schedule_background_refresh(force=False, research=research)
            self._schedule_headline_translation(research)
            return snap

        # SWR cold-start: return persisted snapshot immediately while refreshing in background.
        if self._store:
            snap = build_snapshot(
                list(self._store.values()),
                self._source_states,
                holdings=holdings,
                watchlist=watchlist,
                logic_themes=logic_themes,
                asset_names=asset_names,
            )
            self._snap = snap
            self._last_build_ms = now_ms
            self._snap_version = self._store_version
            self._snap_context_sig = sig
            self._schedule_background_refresh(force=True, research=research)
            self._schedule_headline_translation(research)
            return snap

        await self.refresh(force=True)
        self._schedule_headline_translation(research)
        return self._rebuild_snapshot(research)


class NewsCenterService:
    """Account-scoped coordinator for the multi-source News Center."""

    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        headline_translator: HeadlineTranslator | None = None,
    ) -> None:
        self._transport = transport
        self._headline_translator = headline_translator
        self._instances: dict[Path, _AccountNewsCenter] = {}

    def _for_research(self, research: Any) -> _AccountNewsCenter:
        root = Path(research.store.root) / "discovery" / CACHE_FILENAME
        instance = self._instances.get(root)
        if instance is None:
            instance = _AccountNewsCenter(
                root,
                transport=self._transport,
                headline_translator=self._headline_translator,
            )
            self._instances[root] = instance
        return instance

    async def get_feed(self, research: Any, *, refresh: bool = False) -> dict[str, Any]:
        if tenant_policy.local_data_bridge_required():
            raise StoreError(
                "当前多用户租户模式需通过本机数据桥访问外部资讯源",
                "local_data_bridge_required",
                403,
            )
        return await self._for_research(research).get_feed(refresh=refresh, research=research)


def registered_media_sources() -> list[dict[str, Any]]:
    """Return every News Center feed bound to its registered DataHub external source."""
    return [
        {
            "id": spec.id,
            "name": spec.name,
            "tier": spec.tier,
            "overseas": spec.overseas,
            "datahub_source": spec.datahub_source,
            "datahub_dataset": spec.datahub_dataset,
            "url": _endpoint_url(spec.datahub_source, spec.datahub_dataset),
        }
        for spec in MEDIA_FEED_SPECS
    ]


__all__ = [
    "AD_RE",
    "ASCII_LETTER_RE",
    "BASE_SRC_RE",
    "BRACKET_TITLE_RE",
    "CACHE_FILENAME",
    "CATS",
    "CJK_RE",
    "CODE_FENCE_RE",
    "EXTERNAL_SOURCES",
    "EXTRA_CATS",
    "GLH_PREFIX_RE",
    "HOT_KW_RE",
    "HOT_WORDS",
    "KEEP_MS",
    "MAX_BODY_TRANSLATE_CACHE",
    "MAX_EVENTS_RETURNED",
    "MAX_RESPONSE_BYTES",
    "MAX_STORE_ITEMS",
    "MEDIA_FEED_SPECS",
    "NORM_PREFIX_RE",
    "PREFIX_BRACKET_RE",
    "SHANGHAI_TZ",
    "TAG_RE",
    "TAXONOMY",
    "TRANSLATE_BATCH_SIZE",
    "TRANSLATE_ERROR_COOLDOWN_MS",
    "TRANSLATE_RATE_LIMIT_COOLDOWN_MS",
    "UA",
    "WS_RE",
    "_BODY_TRANSLATE_CACHE",
    "_CORP_SUFFIX_RE",
    "_DIM_ASSET_NAMES_CACHE",
    "_EXPLICIT_CN_BARE_RE",
    "_EXPLICIT_CN_SUFFIX_RE",
    "_EXPLICIT_HK_SUFFIX_RE",
    "_EXPLICIT_US_CASHTAG_RE",
    "_EXPLICIT_US_EXCHANGE_RE",
    "_EXPLICIT_US_SUFFIX_RE",
    "_GENERIC_ZH_2CHAR_BLOCKLIST",
    "_INLINE_NAME_CODE_RE",
    "_INLINE_PREFIX_NOISE_RE",
    "_KNOWN_GLOBAL_ALIASES",
    "_KNOWN_GLOBAL_DISPLAY_NAMES",
    "_THEME_SPLIT_RE",
    "_US_TICKER_STOPWORDS",
    "HeadlineTranslator",
    "MediaFeedSpec",
    "NewsCenterService",
    "_AccountNewsCenter",
    "_CompiledAssetRule",
    "_CompiledThemeRule",
    "_add_theme_term",
    "_annotate_events_context",
    "_bigrams",
    "_call_chat_json",
    "_canonical_symbol",
    "_classify",
    "_clean_inline_company_name",
    "_cls_sign",
    "_company_name_aliases",
    "_compile_asset_rule",
    "_compile_theme_rule",
    "_endpoint_url",
    "_extract_explicit_symbols",
    "_extract_inline_asset_names",
    "_fetch_json",
    "_fetch_text",
    "_is_blocked_short_name",
    "_is_english_text",
    "_load_active_holdings",
    "_load_active_logic_themes",
    "_load_dim_asset_names",
    "_load_watchlist_items",
    "_match_logic_themes",
    "_norm_title",
    "_parse_ts_ms",
    "_resolve_lightweight_model",
    "_resolve_model_credential",
    "_rule_matches_text",
    "_safe_json_loads",
    "_score_of",
    "_split_title",
    "_sqlite_table_exists",
    "_strip_html",
    "_strip_json_fences",
    "_translate_headline_batch_via_llm",
    "build_events",
    "build_snapshot",
    "execute_model_credential",
    "parse_rss_xml",
    "pit_facade",
    "registered_media_sources",
    "resolve_runtime_credential_context",
    "safe_url",
    "tenant_policy",
    "translate_event_body",
]
