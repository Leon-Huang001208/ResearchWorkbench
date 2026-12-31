"""Read-only disk/SQLite context loaders for calendar insights (holdings, Logic OS, delivery)."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..datahub import pit_facade
from ..discovery.sources import string
from .normalization import _CN_ASSET_RE

log = get_logger(__name__)


def _latest_disk_calendar_rows(datahub: Any, *, dataset_key: str) -> list[dict[str, Any]]:
    snapshots = getattr(datahub, "snapshots", None)
    if snapshots is None or not hasattr(snapshots, "ids"):
        return []
    best_ts = ""
    best_rows: list[dict[str, Any]] = []
    try:
        sids = list(snapshots.ids("calendar"))
    except Exception as exc:  # noqa: BLE001
        log.debug("calendar_insights_snapshot_ids_failed", error_type=type(exc).__name__)
        return []
    for did in sids:
        try:
            manifest = json.loads(snapshots.read("calendar", did, "manifest.json"))
        except Exception as exc:  # noqa: BLE001
            log.debug("calendar_insights_manifest_skipped", error_type=type(exc).__name__)
            continue
        if not isinstance(manifest, dict):
            continue
        if manifest.get("status") not in {"snapshot", "complete", "partial"}:
            continue
        params = (manifest.get("query") or {}).get("parameters") or {}
        if params.get("dataset") != dataset_key and params.get("source_id") != dataset_key:
            continue
        ts = str(manifest.get("retrieved_at") or "")
        if ts <= best_ts:
            continue
        try:
            parsed = json.loads(snapshots.read("calendar", did, "rows.json"))
            if isinstance(parsed, list) and parsed:
                best_ts = ts
                best_rows = parsed
        except Exception as exc:  # noqa: BLE001
            log.debug("calendar_insights_rows_skipped", error_type=type(exc).__name__)
    return best_rows


def _watchlist_cn_targets(store: Any) -> list[tuple[str, str]]:
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return []
    watchlists = data.get("watchlists")
    iter_wl = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else watchlists if isinstance(watchlists, list) else []
    )
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for wl in iter_wl:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            code = string(entry.get("asset") or entry.get("code"), 32).strip().upper()
            name = string(entry.get("name"), 60).strip()
            if code and code not in seen and _CN_ASSET_RE.fullmatch(code):
                seen.add(code)
                out.append((code, name))
            if len(out) >= 3:
                return out
    return out


def _canonical_symbol(raw: Any) -> str:
    code = string(raw, 32).strip().upper()
    if not code:
        return ""
    if "." in code:
        return code
    if code.isdigit() and len(code) == 6:
        suffix = (
            "SH" if code.startswith(("6", "9")) else ("BJ" if code.startswith(("4", "8")) else "SZ")
        )
        return f"{code}.{suffix}"
    if code.isdigit() and 4 <= len(code) <= 5:
        return f"{code.zfill(5)}.HK"
    return code


def _sqlite_table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def _load_active_holding_sets(
    *, db_path: Path | None = None
) -> tuple[set[str], set[str], dict[str, str]]:
    """Read active (OPEN) strategy holdings read-only from WorkDisk PIT lake."""
    full_codes: set[str] = set()
    bare_codes: set[str] = set()
    names_by_code: dict[str, str] = {}
    try:
        resolved = db_path if db_path is not None else (pit_facade.select_root() / pit_facade.DB)
    except (pit_facade.LakeDenied, OSError):
        return full_codes, bare_codes, names_by_code
    if not resolved.is_file():
        return full_codes, bare_codes, names_by_code
    try:
        conn = pit_facade.open_readonly(resolved)
    except (pit_facade.LakeDenied, sqlite3.Error, OSError):
        return full_codes, bare_codes, names_by_code
    try:
        if not _sqlite_table_exists(conn, "trade_decision_journal"):
            return full_codes, bare_codes, names_by_code
        rows = conn.execute("""
            SELECT symbol, action, snapshot_7d_json
            FROM trade_decision_journal
            ORDER BY trade_date DESC, created_at DESC
            LIMIT 200
            """).fetchall()
        has_dim = _sqlite_table_exists(conn, "dim_assets")
        dim_names: dict[str, str] = {}
        if has_dim:
            for drow in conn.execute(
                "SELECT symbol, name FROM dim_assets WHERE name IS NOT NULL AND name != ''"
            ).fetchall():
                cs = _canonical_symbol(drow["symbol"])
                if cs:
                    dim_names[cs] = str(drow["name"]).strip()
        seen: set[str] = set()
        for row in rows:
            sym = _canonical_symbol(row["symbol"])
            if not sym or sym in seen:
                continue
            seen.add(sym)
            action = str(row["action"] or "").strip().upper()
            meta: dict[str, Any] = {}
            raw_meta = row["snapshot_7d_json"]
            if isinstance(raw_meta, str) and raw_meta.strip():
                try:
                    parsed = json.loads(raw_meta)
                    if isinstance(parsed, dict):
                        meta = parsed
                except ValueError:
                    pass
            status = str(meta.get("status") or ("OPEN" if action == "BUY" else "CLOSED")).upper()
            if status != "OPEN" or action in {"SELL", "REDUCE", "CLOSE"}:
                continue
            full_codes.add(sym)
            bare_codes.add(sym.split(".")[0])
            name = str(meta.get("name") or dim_names.get(sym) or "").strip()
            if name:
                names_by_code[sym] = name
    except sqlite3.Error as exc:
        log.warning("calendar_holdings_read_failed", error_type=type(exc).__name__)
    finally:
        conn.close()
    return full_codes, bare_codes, names_by_code


def _is_code_in_sets(code: str, full_codes: set[str], bare_codes: set[str]) -> bool:
    if not code or (not full_codes and not bare_codes):
        return False
    upper = _canonical_symbol(code)
    return upper in full_codes or upper.split(".")[0] in bare_codes


def _store_root_from_research(research: Any) -> Path | None:
    store = getattr(research, "store", None)
    data_dir = getattr(store, "data_dir", None) or getattr(store, "root", None)
    if isinstance(data_dir, (str, Path)) and str(data_dir):
        return Path(data_dir)
    return None


def _load_logic_event_window_items(
    research: Any,
    *,
    full_hold: set[str],
    bare_hold: set[str],
    full_wl: set[str],
    bare_wl: set[str],
    db_path: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read-only projection of Logic OS `logic_event_windows` into unified calendar items."""
    resolved = db_path
    if resolved is None:
        root = _store_root_from_research(research)
        if root is not None:
            resolved = root / "logic" / "logic.sqlite3"
    if resolved is None or not resolved.is_file():
        return [], {
            "id": "logic_event_windows",
            "label": "Logic OS 逻辑验证节点",
            "status": "empty",
            "count": 0,
        }
    items: list[dict[str, Any]] = []
    try:
        conn = sqlite3.connect(f"file:{resolved}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
    except sqlite3.Error as exc:
        log.warning("calendar_logic_db_open_failed", error_type=type(exc).__name__)
        return [], {
            "id": "logic_event_windows",
            "label": "Logic OS 逻辑验证节点",
            "status": "unavailable",
            "count": 0,
        }
    try:
        if not _sqlite_table_exists(conn, "logic_event_windows"):
            return [], {
                "id": "logic_event_windows",
                "label": "Logic OS 逻辑验证节点",
                "status": "empty",
                "count": 0,
            }
        has_themes = _sqlite_table_exists(conn, "logic_themes")
        sql = (
            """
            SELECT w.id, w.title, w.event_date, w.theme_slug, w.symbol, w.severity,
                   w.category, w.summary, w.status, t.name AS theme_name
            FROM logic_event_windows w
            LEFT JOIN logic_themes t ON t.slug = w.theme_slug
            WHERE w.status != 'archived' AND w.event_date IS NOT NULL AND w.event_date != ''
            ORDER BY w.event_date ASC
            LIMIT 120
            """
            if has_themes
            else """
            SELECT id, title, event_date, theme_slug, symbol, severity,
                   category, summary, status, '' AS theme_name
            FROM logic_event_windows
            WHERE status != 'archived' AND event_date IS NOT NULL AND event_date != ''
            ORDER BY event_date ASC
            LIMIT 120
            """
        )
        for row in conn.execute(sql).fetchall():
            day_iso = string(row["event_date"], 20).strip()[:10]
            title = string(row["title"], 220).strip()
            if len(day_iso) != 10 or not title:
                continue
            try:
                date.fromisoformat(day_iso)
            except ValueError:
                continue
            slug = string(row["theme_slug"], 80).strip()
            theme_name = string(row["theme_name"], 80).strip()
            sym = _canonical_symbol(row["symbol"])
            sev = string(row["severity"], 20).strip().lower()
            imp = (
                "high"
                if sev in {"high", "critical", "urgent"}
                else ("low" if sev == "low" else "medium")
            )
            is_hold = _is_code_in_sets(sym, full_hold, bare_hold)
            is_wl = _is_code_in_sets(sym, full_wl, bare_wl)
            if is_hold:
                imp = "high"
            summary = string(row["summary"], 360).strip() or (
                f"Logic OS 逻辑验证窗口（主线：{theme_name or slug or '未绑定'}）。"
            )
            items.append(
                {
                    "id": f"logic_win:{string(row['id'], 80)}",
                    "date": day_iso,
                    "end_date": None,
                    "time_label": "逻辑节点",
                    "title": title,
                    "original_title": None,
                    "category": "events",
                    "category_label": "活动",
                    "sub_category": "逻辑验证",
                    "kind_badge": "逻辑节点",
                    "region": "CN",
                    "region_label": "Logic OS",
                    "currency": "",
                    "importance": imp,
                    "previous": None,
                    "forecast": None,
                    "actual": None,
                    "surprise_direction": "flat",
                    "metric_primary": sym or theme_name or "逻辑节点",
                    "metric_secondary": string(row["category"], 24) or "逻辑验证",
                    "is_watchlist": is_wl,
                    "is_holding": is_hold,
                    "is_logic_node": True,
                    "logic_theme_slug": slug,
                    "logic_theme_name": theme_name,
                    "logic_entity_symbol": sym,
                    "stock_code": sym,
                    "stock_name": "",
                    "sector_tag": theme_name or "Logic OS",
                    "source": "Logic OS 逻辑验证节点",
                    "source_url": None,
                    "summary": summary,
                    "event_study_hint": "到期时点跳转 Logic OS 核验主线/标的假设是否证伪或兑现。",
                }
            )
    except sqlite3.Error as exc:
        log.warning("calendar_logic_windows_read_failed", error_type=type(exc).__name__)
    finally:
        conn.close()
    return items, {
        "id": "logic_event_windows",
        "label": "Logic OS 逻辑验证节点",
        "status": "ready" if items else "empty",
        "count": len(items),
    }


def _resolve_delivery_channel_store(research: Any) -> Any | None:
    if research is None:
        return None
    store = getattr(research, "delivery_channels", None)
    if store is not None:
        return store
    automations = getattr(research, "automations", None)
    if automations is None:
        return None
    return getattr(automations, "channels", None) or getattr(automations, "channel_store", None)


def list_delivery_channels_safe(research: Any) -> list[dict[str, Any]]:
    """Return read-only delivery channel metadata (`id`, `name`, `kind`, `enabled`) without secrets."""
    channel_store = _resolve_delivery_channel_store(research)
    if channel_store is None or not callable(getattr(channel_store, "list", None)):
        return []
    try:
        raw = channel_store.list()
    except Exception as exc:  # noqa: BLE001
        log.warning("calendar_delivery_channels_list_failed", error_type=type(exc).__name__)
        return []
    items = raw.get("items") if isinstance(raw, dict) else []
    if not isinstance(items, list):
        return []
    safe_rows: list[dict[str, Any]] = []
    for row in items:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        safe_rows.append(
            {
                "id": str(row["id"]),
                "name": str(row.get("name") or row["id"]),
                "kind": str(row.get("kind") or "unknown"),
                "enabled": bool(row.get("enabled", False)),
            }
        )
    return safe_rows
