"""High-level ZhiQiuCrawler facade: TTL caching, bounded multi-account batching, and 360° stock panorama."""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any, Self, TypeVar

from .anti_scrape import HumanSchedulePolicy
from .pdf_utils import extract_pdf_text, verify_pdf_bytes
from .pool import ZhiQiuAccountPool, default_client_factory

logger = logging.getLogger(__name__)
T = TypeVar("T")
R = TypeVar("R")


class _BoundedTTLCache:
    """Thread-safe LRU + TTL cache to avoid redundant upstream hits on slow-changing endpoints."""

    def __init__(self, *, max_entries: int = 256, default_ttl: float = 300.0) -> None:
        self._max_entries = max(1, max_entries)
        self._default_ttl = max(0.0, default_ttl)
        self._lock = threading.Lock()
        self._store: OrderedDict[tuple[Any, ...], tuple[float, Any]] = OrderedDict()

    def get(self, key: tuple[Any, ...]) -> tuple[bool, Any]:
        now = time.monotonic()
        with self._lock:
            item = self._store.get(key)
            if item is None:
                return False, None
            expires_at, value = item
            if expires_at <= now:
                self._store.pop(key, None)
                return False, None
            self._store.move_to_end(key)
            return True, value

    def set(self, key: tuple[Any, ...], value: Any, *, ttl: float | None = None) -> None:
        ttl_s = self._default_ttl if ttl is None else max(0.0, ttl)
        if ttl_s <= 0.0:
            return
        expires_at = time.monotonic() + ttl_s
        with self._lock:
            self._store[key] = (expires_at, value)
            self._store.move_to_end(key)
            while len(self._store) > self._max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def size(self) -> int:
        with self._lock:
            return len(self._store)


class ZhiQiuCrawler:
    """Production-grade unified facade over ZhiQiuAccountPool + ZhiQiuClient.

    Features:
    - Automatic multi-account LRU rotation, warm cookie persistence, and cascade circuit breaking.
    - Built-in TTL response cache for low-churn metadata & company intelligence endpoints.
    - Account-bounded concurrent batch execution (never exceeds pool concurrency capacity).
    - One-call 360° stock research panorama combining expectations, graph, reports, filings, and risk alerts.
    """

    def __init__(
        self,
        accounts: list[dict[str, str]],
        *,
        pool: ZhiQiuAccountPool | None = None,
        state_path: Path | str | None = None,
        client_factory: Callable[..., Any] = default_client_factory,
        schedule_policy: HumanSchedulePolicy | None = None,
        now_fn: Callable[[], datetime] | None = None,
        allow_outside_hours: bool = False,
        cache_ttl: float = 300.0,
        cache_max_entries: int = 256,
    ) -> None:
        self._accounts = self._normalize_accounts(accounts)
        self._owns_pool = pool is None
        self._allow_outside_hours = allow_outside_hours
        self.pool = pool or ZhiQiuAccountPool(
            client_factory=client_factory,
            schedule_policy=schedule_policy,
            now_fn=now_fn,
            state_path=Path(state_path) if state_path is not None else None,
        )
        self._cache = _BoundedTTLCache(max_entries=cache_max_entries, default_ttl=cache_ttl)

    @staticmethod
    def _normalize_accounts(accounts: list[dict[str, str]]) -> list[dict[str, str]]:
        normalized: list[dict[str, str]] = []
        for idx, raw in enumerate(accounts, 1):
            if not isinstance(raw, dict):
                continue
            username = str(raw.get("username") or "").strip()
            password = str(raw.get("password") or "")
            if not username or not password:
                continue
            aid = str(raw.get("id") or raw.get("account_id") or f"account-{idx}").strip()
            normalized.append({"id": aid, "username": username, "password": password})
        return normalized

    @property
    def account_count(self) -> int:
        return len(self._accounts)

    def close(self) -> None:
        self._cache.clear()
        if self._owns_pool:
            self.pool.reset()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type: object, exc_val: object, exc_tb: object) -> None:
        self.close()

    def execute(
        self,
        operation: Callable[[Any], R],
        *,
        allow_outside_hours: bool | None = None,
    ) -> tuple[R, str]:
        """Run an arbitrary client operation through the health-weighted account pool."""
        override = self._allow_outside_hours if allow_outside_hours is None else allow_outside_hours
        return self.pool.execute(self._accounts, operation, allow_outside_hours=override)

    def _cached_execute(
        self,
        cache_key: tuple[Any, ...],
        operation: Callable[[Any], R],
        *,
        ttl: float | None = None,
        use_cache: bool = True,
    ) -> R:
        if use_cache:
            hit, value = self._cache.get(cache_key)
            if hit:
                return value
        value, _ = self.pool.execute(
            self._accounts,
            operation,
            allow_outside_hours=self._allow_outside_hours,
        )
        if use_cache and value is not None:
            self._cache.set(cache_key, value, ttl=ttl)
        return value

    def batch_execute(
        self,
        items: Iterable[T],
        worker_fn: Callable[[Any, T], R],
        *,
        max_workers: int | None = None,
    ) -> list[dict[str, Any]]:
        """Execute a batch of operations across accounts with concurrency capped to pool size.

        Each result item preserves input order and reports:
        `{"index": i, "item": item, "ok": bool, "account_id": str | None, "result": R | None, "error": str | None}`.
        """
        item_list = list(items)
        if not item_list:
            return []

        pool_cap = max(1, len(self._accounts))
        workers = min(max_workers or pool_cap, pool_cap, len(item_list))
        results: list[dict[str, Any]] = [{} for _ in item_list]

        def _run_one(idx: int, item: T) -> dict[str, Any]:
            try:
                val, aid = self.pool.execute(
                    self._accounts,
                    lambda c: worker_fn(c, item),
                    allow_outside_hours=self._allow_outside_hours,
                )
                return {
                    "index": idx,
                    "item": item,
                    "ok": True,
                    "account_id": aid,
                    "result": val,
                    "error": None,
                }
            except Exception as exc:  # noqa: BLE001 - isolate per-item failure in batch
                return {
                    "index": idx,
                    "item": item,
                    "ok": False,
                    "account_id": None,
                    "result": None,
                    "error": f"{type(exc).__name__}: {exc}",
                }

        if workers <= 1:
            for i, it in enumerate(item_list):
                results[i] = _run_one(i, it)
            return results

        with ThreadPoolExecutor(max_workers=workers) as executor:
            futs = {executor.submit(_run_one, i, it): i for i, it in enumerate(item_list)}
            for fut in as_completed(futs):
                rec = fut.result()
                results[rec["index"]] = rec
        return results

    # ------------------------------------------------------------------
    # High-level cached & uncached convenience APIs
    # ------------------------------------------------------------------

    def search_reports(self, search: str = "", **kwargs: Any) -> dict[str, Any]:
        res, _ = self.execute(
            lambda c: c.search_homepage(search=search, doc_types="REPORT", **kwargs)
        )
        return res

    def get_report_detail(self, doc_id: str, *, use_cache: bool = True) -> dict[str, Any]:
        return self._cached_execute(
            ("report_detail", str(doc_id)),
            lambda c: c.get_report_detail(str(doc_id)),
            ttl=900.0,
            use_cache=use_cache,
        )

    def download_pdf_bytes(self, attach_obj_id: str) -> bytes:
        res, _ = self.execute(lambda c: c.download_pdf_bytes(str(attach_obj_id)))
        return res

    def download_pdf_and_extract_text(
        self, attach_obj_id: str, *, max_pages: int = 30
    ) -> dict[str, Any]:
        """Download an original PDF and return verified metadata + extracted text."""
        pdf_bytes = self.download_pdf_bytes(attach_obj_id)
        info = verify_pdf_bytes(pdf_bytes)
        extracted = extract_pdf_text(pdf_bytes, max_pages=max_pages)
        return {**info, **extracted, "attach_obj_id": str(attach_obj_id)}

    def download_chart_image_bytes(self, pic_id: str, *, doc_id: str = "") -> tuple[bytes, str]:
        res, _ = self.execute(
            lambda c: c.download_chart_image_bytes(str(pic_id), doc_id=str(doc_id))
        )
        return res

    def download_chart_excel_bytes(self, pic_id: str) -> tuple[bytes, str]:
        res, _ = self.execute(lambda c: c.download_chart_excel_bytes(str(pic_id)))
        return res

    def download_investor_pdf_bytes(self, att_id: str, *, obj_id: str = "") -> bytes:
        res, _ = self.execute(
            lambda c: c.download_investor_pdf_bytes(str(att_id), obj_id=str(obj_id))
        )
        return res

    def fetch_morning_report_text(self, txt_url: str) -> str:
        res, _ = self.execute(lambda c: c.fetch_morning_report_text(txt_url))
        return res

    def docqa(self, attach_obj_id: str, query: str) -> str:
        res, _ = self.execute(lambda c: c.docqa(str(attach_obj_id), query))
        return res

    def get_stock_expectation(self, stkcode: str, *, use_cache: bool = True) -> dict[str, Any]:
        return self._cached_execute(
            ("expect", str(stkcode).strip()),
            lambda c: c.get_stock_expectation(str(stkcode).strip()),
            ttl=600.0,
            use_cache=use_cache,
        )

    def get_stock_graph(self, stock_name: str, *, use_cache: bool = True) -> dict[str, Any]:
        return self._cached_execute(
            ("graph", str(stock_name).strip()),
            lambda c: c.get_stock_graph(str(stock_name).strip()),
            ttl=1800.0,
            use_cache=use_cache,
        )

    def get_my_rights(self, *, use_cache: bool = True) -> dict[str, Any]:
        return self._cached_execute(
            ("rights",),
            lambda c: c.get_my_rights(),
            ttl=3600.0,
            use_cache=use_cache,
        )

    def get_industries(self, *, use_cache: bool = True) -> dict[str, Any]:
        return self._cached_execute(
            ("industries",),
            lambda c: c.get_industries(),
            ttl=3600.0,
            use_cache=use_cache,
        )

    def get_sectors(self, *, use_cache: bool = True) -> dict[str, Any]:
        return self._cached_execute(
            ("sectors",),
            lambda c: c.get_sectors(),
            ttl=3600.0,
            use_cache=use_cache,
        )

    def fetch_stock_panorama(
        self,
        stkcode: str,
        stock_name: str = "",
        *,
        limit: int = 5,
    ) -> dict[str, Any]:
        """One-call 360° stock intelligence bundle executed concurrently across the account pool."""
        code = str(stkcode).strip().split(".")[0]
        name = str(stock_name).strip()

        # First resolve stock name from consensus expectation if caller only supplied code
        expect_data: dict[str, Any] | None = None
        expect_err: str | None = None
        try:
            expect_data = self.get_stock_expectation(code)
            if not name and isinstance(expect_data, dict):
                stock_obj = expect_data.get("stock")
                if isinstance(stock_obj, dict) and stock_obj.get("name"):
                    name = str(stock_obj["name"]).strip()
        except Exception as exc:  # noqa: BLE001
            expect_err = f"{type(exc).__name__}: {exc}"

        query_term = name or code
        tasks: list[tuple[str, Callable[[Any], Any]]] = [
            (
                "reports",
                lambda c: c.search_homepage(
                    search=query_term, doc_types="REPORT", page_size=limit, stkcodes=code
                ),
            ),
            ("announcements", lambda c: c.search_announcements(stkcode=code, page_size=limit)),
            (
                "negative_news",
                lambda c: c.search_homepage(
                    search=query_term, doc_types="IMPNEWS", feel=-1, page_size=limit, stkcodes=code
                ),
            ),
            (
                "interactions",
                lambda c: c.search_interactions(stkcode=code, entity=name, page_size=limit),
            ),
            (
                "investor_relations",
                lambda c: c.search_investor_relations(stkcode=code, entity=name, page_size=limit),
            ),
        ]
        if name:
            tasks.append(("graph", lambda c: c.get_stock_graph(name)))

        batch = self.batch_execute(tasks, lambda client, task: task[1](client))
        sections: dict[str, Any] = {
            "expectation": {"ok": expect_err is None, "data": expect_data, "error": expect_err}
        }
        accounts_used: set[str] = set()
        for rec in batch:
            section_name = rec["item"][0]
            if rec["account_id"]:
                accounts_used.add(rec["account_id"])
            sections[section_name] = {
                "ok": rec["ok"],
                "data": rec["result"],
                "error": rec["error"],
            }

        return {
            "stock_code": code,
            "stock_name": name or None,
            "sections": sections,
            "accounts_used": sorted(accounts_used),
            "pool_health": self.health_summary(),
        }

    def stats(self) -> list[dict[str, Any]]:
        return self.pool.stats(self._accounts)

    def health_summary(self) -> dict[str, Any]:
        summary = self.pool.health_summary(self._accounts)
        summary["cache_entries"] = self._cache.size()
        return summary
