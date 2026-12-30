"""Pre-open market session fallback & cached system-index snapshot mixin for DataHub."""

from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from ..store import StoreError
from .contracts import BusinessQuery

if TYPE_CHECKING:
    from .host_protocol import DataHubHostProtocol

    _MixinBase = DataHubHostProtocol
else:
    _MixinBase = object

log = get_logger(__name__)


def _hub_pkg() -> Any:
    return sys.modules[__package__]


def bounded_sample(rows: list[dict], budget: int = 32768) -> list[dict]:
    return _hub_pkg().bounded_sample(rows, budget=budget)


class DataHubMarketSessionMixin(_MixinBase):
    """Mixin encapsulating market pre-open fallback policy and last-valid session caching."""

    @staticmethod
    def _is_preopen_empty_market_quotes(rows: list[dict[str, Any]]) -> bool:
        if not rows:
            return True
        has_pos_amount = False
        has_amount_key = False
        has_valid_price = False
        has_nonzero_pct = False
        for row in rows:
            if not isinstance(row, dict):
                continue
            status = str(row.get("trade_status") or "").lower()
            if status in {"suspended", "unlisted", "delisted"}:
                continue
            if "amount" in row:
                has_amount_key = True
                amt = row.get("amount")
                if (
                    isinstance(amt, (int, float))
                    and not isinstance(amt, bool)
                    and math.isfinite(amt)
                    and amt > 0
                ):
                    has_pos_amount = True
            px = row.get("price")
            if (
                isinstance(px, (int, float))
                and not isinstance(px, bool)
                and math.isfinite(px)
                and px > 0
            ):
                has_valid_price = True
            pct = row.get("change_pct")
            if (
                isinstance(pct, (int, float))
                and not isinstance(pct, bool)
                and math.isfinite(pct)
                and pct != 0
            ):
                has_nonzero_pct = True
            if has_pos_amount and has_valid_price:
                return False
        if not has_valid_price:
            return True
        if has_amount_key and not has_pos_amount:
            return True
        return not has_pos_amount and not has_nonzero_pct

    @staticmethod
    def _is_preopen_empty_sector_flows(rows: list[dict[str, Any]]) -> bool:
        if not rows:
            return True
        for row in rows:
            if not isinstance(row, dict):
                continue
            val = row.get("main_net")
            if isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val):
                return False
        return True

    def _read_snapshot_rows(self, sid: str, dataset_id: str | None) -> list[dict[str, Any]]:
        if not isinstance(dataset_id, str) or not dataset_id:
            return []
        try:
            raw = self.snapshots.read(sid, dataset_id, "rows.json")
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except (StoreError, ValueError, TypeError):
            return []

    def _last_valid_session_path(self, fingerprint: str) -> Path | None:
        safe_fp = re.sub(r"[^a-zA-Z0-9_-]", "", str(fingerprint or ""))[:64]
        if not safe_fp:
            return None
        return self.store.root / "market-cache" / "last-valid-sessions" / f"{safe_fp}.json"

    def _save_last_valid_market_session(
        self, fingerprint: str, current: dict[str, Any], rows: list[dict[str, Any]]
    ) -> None:
        path = self._last_valid_session_path(fingerprint)
        if path is None or not rows:
            return
        trade_date = str(current.get("as_of") or current.get("retrieved_at") or "")[:10]
        payload = {
            "schema_version": 2,
            "authorization_fingerprint": current.get("authorization_fingerprint"),
            "query_fingerprint": fingerprint,
            "dataset_id": current.get("dataset_id"),
            "provider": current.get("provider"),
            "source": current.get("source"),
            "as_of": current.get("as_of"),
            "retrieved_at": current.get("retrieved_at"),
            "trade_date": trade_date,
            "status": current.get("status"),
            "row_count": len(rows),
            "provider_metadata": dict(current.get("provider_metadata") or {}),
            "limitations": list(current.get("limitations") or []),
            "rows": rows,
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".tmp-{uuid4().hex[:8]}")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
        except OSError as exc:
            log.warning(
                "datahub_market_last_valid_save_failed",
                error_type=type(exc).__name__,
            )

    def _load_last_valid_market_session(self, fingerprint: str) -> dict | None:
        path = self._last_valid_session_path(fingerprint)
        if path is None or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("rows"), list) and data["rows"]:
                return data
        except (OSError, ValueError, TypeError) as exc:
            log.warning(
                "datahub_market_last_valid_read_failed",
                error_type=type(exc).__name__,
            )
        return None

    def _market_history_authorized(
        self, sid: str, query: BusinessQuery, candidate: dict[str, Any]
    ) -> bool:
        meta = candidate.get("provider_metadata", {})
        if not isinstance(meta, dict) or candidate.get("query_fingerprint") != query.fingerprint():
            return False
        try:
            self._authorize_query(
                sid,
                query,
                provider=candidate.get("provider"),
                cached=True,
                cached_metadata=meta,
                authorization_fingerprint=candidate.get("authorization_fingerprint"),
                storage_read=meta.get("local_store_hit") is True
                or meta.get("warehouse_hit") is True,
                system_scope=True,
            )
        except StoreError as exc:
            log.info("datahub_market_history_rejected", code=exc.code)
            return False
        return True

    def _apply_market_preopen_session_policy(
        self, sid: str, query: BusinessQuery, current: dict
    ) -> dict:
        """Persist valid market sessions; during pre-open blank windows, serve previous valid session."""
        is_full_quotes = (
            query.capability == "market_snapshot"
            and not query.parameters.get("assets")
            and not query.parameters.get("query")
        )
        is_today_flows = (
            query.capability == "index_data"
            and query.parameters.get("dataset") in {"flows", "technicals"}
            and (query.parameters.get("period") or "today") == "today"
        )
        if not (is_full_quotes or is_today_flows):
            return current

        target_fp = query.fingerprint()
        current_rows = self._read_snapshot_rows(sid, current.get("dataset_id"))
        is_empty = (
            self._is_preopen_empty_market_quotes(current_rows)
            if is_full_quotes
            else self._is_preopen_empty_sector_flows(current_rows)
        )
        if not is_empty:
            self._save_last_valid_market_session(target_fp, current, current_rows)
            return current

        saved = self._load_last_valid_market_session(target_fp)
        if saved is not None and self._market_history_authorized(sid, query, saved):
            saved_rows = saved["rows"]
            saved_empty = (
                self._is_preopen_empty_market_quotes(saved_rows)
                if is_full_quotes
                else self._is_preopen_empty_sector_flows(saved_rows)
            )
            if not saved_empty:
                prev_day = str(saved.get("trade_date") or saved.get("as_of") or "")[:10]
                meta = dict(saved.get("provider_metadata") or {})
                meta["previous_session_fallback"] = True
                meta["fallback_reason"] = "market_pre_open"
                if prev_day:
                    meta["fallback_trade_date"] = prev_day
                limitations = list(saved.get("limitations") or [])
                note = (
                    f"当前 A 股尚未开盘，已自动展示前一有效交易日（{prev_day}）数据。"
                    if prev_day
                    else "当前 A 股尚未开盘，已自动展示前一有效交易日数据。"
                )
                if note not in limitations:
                    limitations.append(note)
                log.info(
                    "datahub_market_preopen_fallback",
                    capability=query.capability,
                    trade_date=prev_day,
                    source="last_valid_session",
                )
                return {
                    **current,
                    "source": saved.get("source") or current.get("source"),
                    "provider": saved["provider"],
                    "authorization_fingerprint": saved["authorization_fingerprint"],
                    "as_of": saved.get("as_of") or current.get("as_of"),
                    "retrieved_at": saved.get("retrieved_at") or current.get("retrieved_at"),
                    "status": saved.get("status") or "complete",
                    "data_success": True,
                    "cache_hit": True,
                    "row_count": len(saved_rows),
                    "sample": bounded_sample(saved_rows[:3]),
                    "provider_metadata": meta,
                    "limitations": limitations,
                    "_fallback_rows": saved_rows,
                }

        fallback = self._fallback_previous_market_snapshot(sid, query, current)
        return fallback if fallback is not None else current

    def _fallback_previous_market_snapshot(
        self, sid: str, query: BusinessQuery, current: dict
    ) -> dict | None:
        """Secondary scan over rolling datahub_system/market snapshots if last-valid cache is absent."""
        is_full_quotes = (
            query.capability == "market_snapshot"
            and not query.parameters.get("assets")
            and not query.parameters.get("query")
        )
        is_today_flows = (
            query.capability == "index_data"
            and query.parameters.get("dataset") in {"flows", "technicals"}
            and (query.parameters.get("period") or "today") == "today"
        )
        target_fp = query.fingerprint()
        current_did = current.get("dataset_id")
        for candidate in self.list(sid):
            cand_did = candidate.get("dataset_id")
            if not cand_did or cand_did == current_did:
                continue
            if candidate.get("query_fingerprint") != target_fp:
                continue
            if candidate.get("status") not in {"complete", "snapshot", "partial"}:
                continue
            if not self._market_history_authorized(sid, query, candidate):
                continue
            cand_rows = self._read_snapshot_rows(sid, cand_did)
            if is_full_quotes and self._is_preopen_empty_market_quotes(cand_rows):
                continue
            if is_today_flows and self._is_preopen_empty_sector_flows(cand_rows):
                continue
            fallback = self.short(sid, candidate, cache_hit=True)
            self._save_last_valid_market_session(target_fp, fallback, cand_rows)
            prev_day = str(candidate.get("as_of") or candidate.get("retrieved_at") or "")[:10]
            meta = dict(fallback.get("provider_metadata") or {})
            meta["previous_session_fallback"] = True
            meta["fallback_reason"] = "market_pre_open"
            if prev_day:
                meta["fallback_trade_date"] = prev_day
            fallback["provider_metadata"] = meta
            limitations = list(fallback.get("limitations") or [])
            note = (
                f"当前 A 股尚未开盘，已自动展示前一有效交易日（{prev_day}）数据。"
                if prev_day
                else "当前 A 股尚未开盘，已自动展示前一有效交易日数据。"
            )
            if note not in limitations:
                limitations.append(note)
            fallback["limitations"] = limitations
            log.info(
                "datahub_market_preopen_fallback",
                capability=query.capability,
                trade_date=prev_day,
                dataset_id=cand_did,
            )
            return fallback
        return None

    def _cached_system_index_snapshot(self, sid: str, query: BusinessQuery) -> dict:
        """Zero-write cache-only lookup for system index_set queries when refresh=False."""
        self._authorize_query(sid, query, storage_read=False, system_scope=True)
        target_fp = query.fingerprint()
        for candidate in self.list(sid):
            if candidate.get("query_fingerprint") != target_fp or candidate.get("status") not in {
                "complete",
                "snapshot",
                "partial",
                "empty",
            }:
                continue
            try:
                self._authorize_query(
                    sid,
                    query,
                    provider=candidate.get("provider"),
                    cached=True,
                    cached_metadata=candidate.get("provider_metadata"),
                    authorization_fingerprint=candidate.get("authorization_fingerprint"),
                    system_scope=True,
                )
            except StoreError:
                log.warning("datahub_system_cache_authorization_changed", scope=sid)
                continue
            return self.short(sid, candidate, cache_hit=True)
        return {
            "id": None,
            "dataset_id": None,
            "status": "not_loaded",
            "data_success": False,
            "cache_hit": False,
            "row_count": 0,
            "sample": [],
            "limitations": [],
            "missing": [],
            "files": [],
            "provider_metadata": {
                "payload": {
                    "status": "not_loaded",
                    "index_set": query.parameters.get("index_set"),
                    "sections": {},
                }
            },
        }
