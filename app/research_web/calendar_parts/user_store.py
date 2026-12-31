"""Persistent user calendar bookmarks and custom tracked events store."""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ..discovery.sources import string


class CalendarUserStore:
    """Lightweight atomic JSON store for user calendar bookmarks & custom events."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def _state_path(self, research: Any) -> Path:
        store = getattr(research, "store", None)
        data_dir = getattr(store, "data_dir", None) or getattr(store, "root", None)
        if isinstance(data_dir, (str, Path)) and str(data_dir):
            base = Path(data_dir)
        else:
            base = Path.home() / ".research-workbench"
        base.mkdir(parents=True, exist_ok=True)
        return base / "calendar_user_state.json"

    def _load(self, path: Path) -> dict[str, Any]:
        if not path.is_file():
            return {"bookmarks": {}, "custom_events": []}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "bookmarks": (
                        data.get("bookmarks") if isinstance(data.get("bookmarks"), dict) else {}
                    ),
                    "custom_events": (
                        data.get("custom_events")
                        if isinstance(data.get("custom_events"), list)
                        else []
                    ),
                }
        except (OSError, ValueError):
            pass
        return {"bookmarks": {}, "custom_events": []}

    def _save(self, path: Path, payload: dict[str, Any]) -> None:
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    def read_state(self, research: Any) -> tuple[set[str], list[dict[str, Any]]]:
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
        bm_ids = {str(k) for k in (state.get("bookmarks") or {})}
        custom_rows = [r for r in (state.get("custom_events") or []) if isinstance(r, dict)]
        return bm_ids, custom_rows

    def toggle_bookmark(
        self, research: Any, *, item_id: str, snapshot: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        clean_id = string(item_id, 180).strip()
        if not clean_id:
            raise ValueError("item_id_required")
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
            bookmarks = state["bookmarks"]
            if clean_id in bookmarks:
                del bookmarks[clean_id]
                bookmarked = False
            else:
                bookmarks[clean_id] = {
                    "saved_at": datetime.now(UTC).isoformat(),
                    "title": string((snapshot or {}).get("title"), 180),
                    "date": string((snapshot or {}).get("date"), 16),
                }
                bookmarked = True
            self._save(path, state)
        return {"item_id": clean_id, "bookmarked": bookmarked, "total_bookmarks": len(bookmarks)}

    def add_custom_event(
        self,
        research: Any,
        *,
        title: str,
        date_iso: str,
        category: str = "events",
        stock_code: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        clean_title = string(title, 200).strip()
        clean_date = string(date_iso, 16).strip()[:10]
        if not clean_title:
            raise ValueError("title_required")
        try:
            date.fromisoformat(clean_date)
        except ValueError as exc:
            raise ValueError("invalid_date") from exc

        cat = category if category in {"macro", "company", "events", "holidays"} else "events"
        cat_label = {"macro": "宏观", "company": "公司", "events": "活动", "holidays": "休市"}[cat]
        clean_code = string(stock_code, 24).strip().upper()
        clean_notes = string(notes, 400).strip()
        eid = f"custom:{uuid.uuid4().hex[:12]}"
        record = {
            "id": eid,
            "date": clean_date,
            "end_date": None,
            "time_label": "全天",
            "title": clean_title,
            "original_title": None,
            "category": cat,
            "category_label": cat_label,
            "sub_category": "自建日程",
            "kind_badge": "自建",
            "region": "CN",
            "region_label": "自定义",
            "currency": "",
            "importance": "high",
            "previous": None,
            "forecast": None,
            "actual": None,
            "surprise_direction": "flat",
            "metric_primary": clean_code or "自建日程",
            "metric_secondary": "",
            "is_watchlist": bool(clean_code),
            "stock_code": clean_code,
            "stock_name": "",
            "sector_tag": "自建日程",
            "source": "手动添加",
            "source_url": None,
            "summary": clean_notes or f"用户自建跟踪日程（{clean_date}）。",
            "event_study_hint": "可结合关联标的在「事件与日历研究」评估窗口影响。",
            "bookmarked": True,
            "is_custom": True,
            "created_at": datetime.now(UTC).isoformat(),
        }
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
            state["custom_events"].insert(0, record)
            state["bookmarks"][eid] = {
                "saved_at": record["created_at"],
                "title": clean_title,
                "date": clean_date,
            }
            self._save(path, state)
        return record

    def delete_custom_event(self, research: Any, *, event_id: str) -> dict[str, Any]:
        clean_id = string(event_id, 120).strip()
        path = self._state_path(research)
        with self._lock:
            state = self._load(path)
            before = len(state["custom_events"])
            state["custom_events"] = [
                r for r in state["custom_events"] if str(r.get("id") or "") != clean_id
            ]
            state["bookmarks"].pop(clean_id, None)
            deleted = len(state["custom_events"]) < before
            self._save(path, state)
        return {"id": clean_id, "deleted": deleted}
