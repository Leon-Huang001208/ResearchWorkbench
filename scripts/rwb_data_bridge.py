#!/usr/bin/env python3
"""Research Workbench Per-User Local Data Bridge (Windows / macOS / Linux).

Runs on a user's own workstation so ALL DataHub queries for that user execute
strictly on their own machine using their own Wind / Tinysoft / iFinD / Tushare /
AkShare / BaoStock / public-source credentials and network IP.

Usage:
    python scripts/rwb_data_bridge.py --url https://example.com/rwb --token rwb_pat_...
    python scripts/rwb_data_bridge.py --check
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import importlib
import importlib.util
import json
import logging
import math
import os
import platform
import plistlib
import re
import secrets
import signal
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger("rwb.data_bridge")

BRIDGE_CLIENT_VERSION = "2.4.0"
VALUATION_FIELDS = ("close", "pe_ttm", "pb", "pb_mrq", "ps_ttm", "total_shares")
MACOS_LAUNCHAGENT_LABEL = "com.rwb.local-data-bridge"
MAX_ROWS = 5000
POLL_WAIT_SECONDS = 25.0
REQUEST_TIMEOUT_SECONDS = 35.0
DEFAULT_ENV_FILE = Path.home() / ".rwb-bridge.env"
DEFAULT_STATE_DIR = Path.home() / ".rwb-bridge"
DEFAULT_DEVICE_ID_FILE = DEFAULT_STATE_DIR / "device-id"
DEFAULT_CACHE_DIR = DEFAULT_STATE_DIR / "cache"
DEFAULT_CACHE_MAX_MB = 2048
DEVICE_ROLES = ("primary", "data", "compute")
ALLOWED_REPORT_EXTENSIONS = frozenset({".md", ".markdown", ".pdf", ".txt"})
REPORT_MARKDOWN_MAX_BYTES = 2 * 1024 * 1024
REPORT_PDF_MAX_BYTES = 15 * 1024 * 1024
REPORT_MAX_ENTRIES_DEFAULT = 200
REPORT_MAX_ENTRIES_CAP = 500
_UNSET = object()

_SHORT_TTL_CAPABILITIES = frozenset(
    {
        "realtime_quote",
        "intraday_bars",
        "market_snapshot",
        "fund_flow",
        "billboard",
        "market_quote",
    }
)
_MEDIUM_TTL_CAPABILITIES = frozenset(
    {
        "financial_news",
        "announcements",
        "macro_calendar",
        "event_calendar",
        "news",
    }
)


def _ttl_for_capability(capability: str) -> float:
    low = capability.strip().lower()
    if low in _SHORT_TTL_CAPABILITIES or "realtime" in low or "quote" in low or "intraday" in low:
        return 15.0
    if low in _MEDIUM_TTL_CAPABILITIES or "news" in low or "announce" in low:
        return 180.0
    return 1800.0


class LocalQueryCache:
    """User-local disk cache (~/.rwb-bridge/cache) with per-capability TTL and LRU eviction."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        max_bytes: int | None = None,
    ) -> None:
        raw_dir = os.environ.get("RWB_BRIDGE_CACHE_DIR", "").strip()
        self.cache_dir = cache_dir or (Path(raw_dir).expanduser() if raw_dir else DEFAULT_CACHE_DIR)
        if max_bytes is None:
            try:
                mb = max(32, int(os.environ.get("RWB_BRIDGE_CACHE_MAX_MB", DEFAULT_CACHE_MAX_MB)))
            except ValueError:
                mb = DEFAULT_CACHE_MAX_MB
            self.max_bytes = mb * 1024 * 1024
        else:
            self.max_bytes = max(1024 * 1024, int(max_bytes))
        self.hits = 0
        self.misses = 0

    @staticmethod
    def _key_for(query_payload: dict[str, Any]) -> str:
        normalized = {
            "capability": query_payload.get("capability"),
            "source": query_payload.get("source"),
            "parameters": query_payload.get("parameters") or {},
        }
        raw = json.dumps(normalized, sort_keys=True, ensure_ascii=False, default=str).encode(
            "utf-8"
        )
        return hashlib.sha256(raw).hexdigest()

    def get(self, query_payload: dict[str, Any]) -> dict[str, Any] | None:
        if query_payload.get("bypass_cache"):
            self.misses += 1
            return None
        path = self.cache_dir / f"{self._key_for(query_payload)}.json"
        if not path.is_file() or path.is_symlink():
            self.misses += 1
            return None
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            now_ts = time.time()
            expires_at = float(record.get("expires_at", 0.0))
            if now_ts > expires_at:
                path.unlink(missing_ok=True)
                self.misses += 1
                return None
            result = record.get("result")
            if not isinstance(result, dict):
                self.misses += 1
                return None
            os.utime(path, None)
            self.hits += 1
            out = dict(result)
            meta = dict(out.get("metadata") or {})
            cached_at = float(record.get("cached_at", now_ts))
            ttl_sec = max(0.0, round(expires_at - cached_at, 1))
            age_sec = max(0.0, round(now_ts - cached_at, 1))
            meta["local_cache_hit"] = True
            meta["local_cache_cached_at"] = cached_at
            meta["local_cache_age_seconds"] = age_sec
            meta["local_cache_ttl_seconds"] = ttl_sec
            meta["stale_warning"] = False
            out["metadata"] = meta
            return out
        except (OSError, ValueError, TypeError):
            self.misses += 1
            return None

    def put(self, query_payload: dict[str, Any], result: dict[str, Any]) -> None:
        if query_payload.get("bypass_cache"):
            return
        if not isinstance(result, dict) or result.get("status") not in {"complete", "partial"}:
            return
        capability = str(query_payload.get("capability") or "")
        ttl = _ttl_for_capability(capability)
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            payload = {
                "cached_at": time.time(),
                "expires_at": time.time() + ttl,
                "capability": capability,
                "result": result,
            }
            encoded = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
            if len(encoded) > min(self.max_bytes // 4, 8 * 1024 * 1024):
                return
            target = self.cache_dir / f"{self._key_for(query_payload)}.json"
            tmp = self.cache_dir / f".tmp-{secrets.token_hex(6)}.json"
            tmp.write_bytes(encoded)
            os.replace(tmp, target)
            self._evict_if_needed()
        except OSError as exc:
            log.debug("local_cache_write_skipped: %s", type(exc).__name__)

    def _evict_if_needed(self) -> None:
        try:
            entries: list[tuple[float, int, Path]] = []
            total = 0
            for item in self.cache_dir.glob("*.json"):
                if item.is_symlink() or not item.is_file():
                    continue
                st = item.stat()
                total += st.st_size
                entries.append((st.st_mtime, st.st_size, item))
            if total <= self.max_bytes:
                return
            entries.sort(key=lambda row: row[0])
            target_bytes = int(self.max_bytes * 0.85)
            for _mtime, size, path in entries:
                if total <= target_bytes:
                    break
                path.unlink(missing_ok=True)
                total -= size
        except OSError:
            return

    def clear(self) -> int:
        removed = 0
        if not self.cache_dir.is_dir():
            return 0
        for item in self.cache_dir.glob("*.json"):
            try:
                if not item.is_symlink() and item.is_file():
                    item.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
        return removed

    def stats(self) -> dict[str, int]:
        entries = 0
        total_bytes = 0
        if self.cache_dir.is_dir():
            for item in self.cache_dir.glob("*.json"):
                try:
                    if not item.is_symlink() and item.is_file():
                        entries += 1
                        total_bytes += item.stat().st_size
                except OSError:
                    continue
        return {
            "entries": entries,
            "bytes": total_bytes,
            "hits": self.hits,
            "misses": self.misses,
            "max_bytes": self.max_bytes,
        }


def load_local_env_file(path: Path = DEFAULT_ENV_FILE) -> None:
    """Load simple KEY=VALUE lines from user-local env and optional bundle preset."""
    candidates = [path, Path(__file__).resolve().parent / ".rwb-bridge.preset.env"]
    for candidate in candidates:
        try:
            if not candidate.exists() or candidate.is_symlink() or not candidate.is_file():
                continue
            if candidate.stat().st_size > 65536:
                continue
            for raw_line in candidate.read_text(encoding="utf-8-sig").splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
                    val = val[1:-1]
                if key and key.isidentifier() and key not in os.environ and val:
                    os.environ[key] = val
        except OSError as exc:
            log.debug("local_env_file_skipped: %s", type(exc).__name__)


def _platform_name() -> str:
    raw = platform.system().strip().lower()
    if raw in {"darwin", "windows", "linux"}:
        return raw
    return "linux"


def _default_device_name() -> str:
    raw = os.environ.get("RWB_BRIDGE_DEVICE_NAME", "").strip()
    if raw:
        cleaned = "".join(ch for ch in raw if ord(ch) >= 32 and ord(ch) != 127)[:64].strip()
        if cleaned:
            return cleaned
    host = socket.gethostname().split(".", 1)[0].strip()
    cleaned = "".join(ch for ch in host if ord(ch) >= 32 and ord(ch) != 127)[:64].strip()
    return cleaned or "workstation"


def _default_device_role() -> str:
    raw = os.environ.get("RWB_BRIDGE_DEVICE_ROLE", "").strip().lower()
    return raw if raw in DEVICE_ROLES else "data"


def _default_client_id(device_id_file: Path | None = None) -> str:
    env_id = os.environ.get("RWB_BRIDGE_CLIENT_ID", "").strip()
    if env_id and re.fullmatch(r"[A-Za-z0-9._-]{4,80}\Z", env_id):
        return env_id
    id_path = device_id_file or DEFAULT_DEVICE_ID_FILE
    try:
        if id_path.is_file() and not id_path.is_symlink():
            saved = id_path.read_text(encoding="utf-8").strip()
            if re.fullmatch(r"[A-Za-z0-9._-]{4,80}\Z", saved):
                return saved
    except OSError:
        pass
    host = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in socket.gethostname())
    host = host[:32].strip(".-") or "workstation"
    generated = f"{host}-{secrets.token_hex(4)}"
    try:
        id_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = id_path.parent / f".device-id-{secrets.token_hex(4)}.tmp"
        tmp.write_text(f"{generated}\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, id_path)
    except OSError as exc:
        log.debug("device_id_persist_skipped: %s", type(exc).__name__)
    return generated


def _module_available(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _rwb_available() -> bool:
    repo_root = Path(__file__).resolve().parents[1]
    if (repo_root / "app" / "research_web" / "datahub" / "providers.py").is_file() and str(
        repo_root
    ) not in sys.path:
        sys.path.insert(0, str(repo_root))
    return _module_available("app.research_web.datahub.providers")


class _ValuationFailure(Exception):
    """Only fixed local error categories may cross the personal bridge."""


def _personal_valuation(query: dict[str, Any]) -> dict[str, Any]:
    # The standalone download contains just this script. Keep this narrow protocol
    # independent of the full DataHub, including its cache and provider fallbacks.
    symbol = query.get("symbol")
    if (
        not isinstance(symbol, str)
        or not re.fullmatch(r"(?:6[0-9]{5}\.SH|(?:00|30)[0-9]{4}\.SZ)", symbol)
        or query
        != {
            "capability": "personal_valuation",
            "symbol": symbol,
            "source": "wind",
            "fields": list(VALUATION_FIELDS),
        }
    ):
        raise _ValuationFailure("permission_denied")
    if not _module_available("WindPy"):
        raise _ValuationFailure("source_unavailable")
    wind = importlib.import_module("WindPy").w
    if not wind.isconnected():
        raise _ValuationFailure("source_unavailable")
    response = wind.wss(symbol, "close,pe_ttm,pb_lf")
    if response.ErrorCode:
        code = {
            -40522017: "quota_exceeded",
            -40522005: "permission_denied",
            -40520007: "upstream_timeout",
        }.get(response.ErrorCode, "source_unavailable")
        raise _ValuationFailure(code)
    supported = {"close": "close", "pe_ttm": "pe_ttm", "pb_lf": "pb"}
    if (
        list(response.Codes) != [symbol]
        or not isinstance(response.Fields, (list, tuple))
        or not isinstance(response.Data, (list, tuple))
        or len(response.Fields) != len(response.Data)
        or len(response.Fields) > len(supported)
    ):
        raise _ValuationFailure("invalid_bridge_result")
    fields = {
        name: {"status": "missing" if name in supported.values() else "unsupported", "value": None}
        for name in VALUATION_FIELDS
    }
    seen: set[str] = set()
    for raw, column in zip(response.Fields, response.Data, strict=True):
        name = supported.get(raw.lower()) if isinstance(raw, str) else None
        if not name or name in seen or not isinstance(column, (list, tuple)) or len(column) != 1:
            raise _ValuationFailure("invalid_bridge_result")
        seen.add(name)
        value = column[0]
        if type(value) in (int, float) and math.isfinite(value):
            fields[name] = {"status": "ok", "value": value}
    # WSS without an explicit trading date gives no verified data date.
    return {
        "fields": fields,
        "data_date": None,
        "collected_at": datetime.now(timezone.utc).isoformat(),  # noqa: UP017 - Python 3.10 client
    }


class LocalExecutor:
    """Executes DataHub BusinessQuery payloads and read-only reports tasks locally."""

    def __init__(
        self,
        mode: str = "auto",
        *,
        data_home: Path | None = None,
        cache: LocalQueryCache | None = None,
        reports_dir: Path | str | None | object = _UNSET,
        device_name: str | None = None,
        device_role: str | None = None,
    ):
        if mode == "auto":
            self.mode = "rwb" if _rwb_available() else "standalone"
        elif mode in {"rwb", "standalone"}:
            self.mode = mode
        else:
            raise ValueError(f"Unsupported mode: {mode}")
        self.data_home = data_home or Path(
            os.environ.get(
                "RESEARCH_DATA_HOME", str(Path.home() / ".research-workbench/research-web")
            )
        )
        self.cache = cache if cache is not None else LocalQueryCache()
        if reports_dir is _UNSET:
            raw_reports = os.environ.get("RWB_BRIDGE_REPORTS_DIR", "").strip()
            self.reports_dir: Path | None = Path(raw_reports).expanduser() if raw_reports else None
        elif reports_dir is None:
            self.reports_dir = None
        else:
            self.reports_dir = Path(reports_dir).expanduser()
        self.device_name = (device_name or "").strip() or _default_device_name()
        role = (device_role or "").strip().lower()
        self.device_role = role if role in DEVICE_ROLES else _default_device_role()

    def reports_mount_info(self) -> tuple[bool, str | None]:
        if self.reports_dir is None:
            return False, None
        try:
            resolved = self.reports_dir.expanduser().resolve()
            if resolved.exists() and resolved.is_dir():
                return True, resolved.name or "reports"
        except (OSError, RuntimeError):
            return False, None
        return False, None

    def detect_sources(self) -> list[str]:
        if self.mode == "rwb":
            return self._detect_rwb_sources()
        return self._detect_standalone_sources()

    def _detect_rwb_sources(self) -> list[str]:
        from app.research_web.datahub.catalog import build_catalog
        from app.research_web.datahub.connections import MySQLConnectionStore

        env = dict(os.environ)
        env.pop("RWB_TENANT_MODE", None)
        env.pop("RWB_TENANT_PRIMARY", None)
        conn_statuses: dict[str, dict[str, Any]] = {}
        try:
            if self.data_home.exists():
                conn_statuses = MySQLConnectionStore(self.data_home).statuses()
        except Exception as exc:  # noqa: BLE001 - best-effort local status discovery.
            log.warning("local_rwb_connections_unavailable: %s", type(exc).__name__)
        catalog = build_catalog(
            environ=env,
            connection_statuses=conn_statuses,
            local_bridge_only=False,
        )
        ready = [
            src["id"]
            for src in catalog.get("sources", [])
            if src.get("readiness", {}).get("callable")
        ]
        # Also detect WindPy directly when logged in on this workstation.
        if "wind" not in ready and self._wind_standalone_ready():
            ready.append("wind")
        return sorted(set(ready))

    def _wind_standalone_ready(self) -> bool:
        if _module_available("WindPy"):
            try:
                wind = importlib.import_module("WindPy").w
                if callable(getattr(wind, "isconnected", None)) and wind.isconnected():
                    return True
                if callable(getattr(wind, "start", None)):
                    wind.start(waitTime=3)
                    return bool(callable(getattr(wind, "isconnected", None)) and wind.isconnected())
            except Exception as exc:  # noqa: BLE001
                log.debug("windpy_probe_failed: %s", type(exc).__name__)
        return False

    def _detect_standalone_sources(self) -> list[str]:
        sources: list[str] = ["eastmoney_fund", "cls"]
        if self._wind_standalone_ready():
            sources.append("wind")
        if _module_available("akshare"):
            sources.append("akshare")
        if _module_available("baostock"):
            sources.append("baostock")
        if _module_available("tushare") and os.environ.get("TUSHARE_TOKEN"):
            sources.append("tushare")
        if _module_available("cjpy") and os.environ.get("CJ_KEY"):
            sources.append("tinysoft")
        return sorted(set(sources))

    def diagnose_sources(self) -> dict[str, Any]:
        """Return per-source local diagnostics plus cache & reports mount status."""
        sources_ready = set(self.detect_sources())
        details: dict[str, dict[str, Any]] = {}

        # Wind
        if "wind" in sources_ready:
            details["wind"] = {"ready": True, "code": "ready", "detail": "WindPy 已连接"}
        elif _module_available("WindPy"):
            details["wind"] = {
                "ready": False,
                "code": "wind_not_logged_in",
                "detail": "已检测到 WindPy，但未连通 Wind 终端；请先打开并登录 Wind 终端",
            }
        else:
            details["wind"] = {
                "ready": False,
                "code": "wind_dependency_missing",
                "detail": "本机 Python 未检测到 WindPy；请在 Wind 终端修复 Python 接口",
            }

        # TinySoft
        if "tinysoft" in sources_ready:
            details["tinysoft"] = {
                "ready": True,
                "code": "ready",
                "detail": "cjpy 与 CJ_KEY 已就绪",
            }
        elif _module_available("cjpy"):
            details["tinysoft"] = {
                "ready": False,
                "code": "tinysoft_key_missing",
                "detail": "已安装 cjpy，请在 ~/.rwb-bridge.env 中配置 CJ_KEY 后重启桥接",
            }
        else:
            details["tinysoft"] = {
                "ready": False,
                "code": "tinysoft_dependency_missing",
                "detail": "未安装 cjpy，请运行启动包自动安装",
            }

        # AKShare / BaoStock
        for pkg, label in (("akshare", "AKShare"), ("baostock", "BaoStock")):
            if pkg in sources_ready or _module_available(pkg):
                details[pkg] = {"ready": True, "code": "ready", "detail": f"{label} 包已就绪"}
            else:
                details[pkg] = {
                    "ready": False,
                    "code": f"{pkg}_dependency_missing",
                    "detail": f"未安装 {pkg}，运行新版启动包可自动安装",
                }

        # Public direct sources
        details["eastmoney_fund"] = {"ready": True, "code": "ready", "detail": "本机网络直连"}
        details["cls"] = {"ready": True, "code": "ready", "detail": "本机网络直连"}

        # Tushare
        if "tushare" in sources_ready:
            details["tushare"] = {"ready": True, "code": "ready", "detail": "Tushare Token 已就绪"}
        elif _module_available("tushare"):
            details["tushare"] = {
                "ready": False,
                "code": "tushare_token_missing",
                "detail": "已安装 tushare，按需在 ~/.rwb-bridge.env 配置 TUSHARE_TOKEN",
            }
        else:
            details["tushare"] = {
                "ready": False,
                "code": "tushare_dependency_missing",
                "detail": "未安装 tushare（可选）",
            }

        mounted, root_name = self.reports_mount_info()
        stats = self.cache.stats()
        return {
            "client_version": BRIDGE_CLIENT_VERSION,
            "platform": _platform_name(),
            "device_name": self.device_name,
            "device_role": self.device_role,
            "mode": self.mode,
            "sources": sorted(sources_ready),
            "diagnostics": details,
            "cache": stats,
            "cache_stats": stats,
            "reports_mounted": mounted,
            "reports_root_name": root_name,
            "reports": {
                "mounted": mounted,
                "root_name": root_name,
                "detail": (
                    f"已只读挂载本机目录：{root_name}"
                    if mounted
                    else "未挂载本机研报目录（可在 ~/.rwb-bridge.env 设置 RWB_BRIDGE_REPORTS_DIR）"
                ),
            },
        }

    def execute(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        task_kind = str(query_payload.get("task") or query_payload.get("capability") or "")
        if task_kind == "personal_valuation":
            return _personal_valuation(query_payload)
        if task_kind == "reports.list":
            return self.execute_reports_list(query_payload)
        if task_kind == "reports.read":
            return self.execute_reports_read(query_payload)
        if task_kind == "bridge.clear_cache":
            cleared = self.cache.clear()
            return {"ok": True, "cleared": cleared, "cache_stats": self.cache.stats()}
        if task_kind == "bridge.diagnose":
            return {"ok": True, **self.diagnose_sources()}
        cached = self.cache.get(query_payload)
        if cached is not None:
            return cached
        result = (
            self._execute_rwb(query_payload)
            if self.mode == "rwb"
            else self._execute_standalone(query_payload)
        )
        self.cache.put(query_payload, result)
        return result

    def _require_reports_root(self) -> Path:
        if self.reports_dir is None:
            raise RuntimeError("reports_dir_not_mounted")
        try:
            reports_root = self.reports_dir.expanduser().resolve()
        except (OSError, RuntimeError) as exc:
            raise RuntimeError("file_not_found") from exc
        try:
            if not reports_root.exists() or not reports_root.is_dir():
                raise RuntimeError("file_not_found")
        except OSError as exc:
            raise RuntimeError("file_not_found") from exc
        return reports_root

    @staticmethod
    def _resolve_reports_target(
        reports_root: Path, raw_rel: Any, *, allow_empty: bool
    ) -> tuple[Path, list[str]]:
        if raw_rel is None:
            raw_rel = ""
        if not isinstance(raw_rel, str) or "\x00" in raw_rel or "\\" in raw_rel:
            raise RuntimeError("path_outside_mount")
        cleaned = raw_rel.strip()
        if cleaned.startswith("/"):
            raise RuntimeError("path_outside_mount")
        if len(cleaned) >= 2 and cleaned[1] == ":" and cleaned[0].isalpha():
            raise RuntimeError("path_outside_mount")
        if cleaned and Path(cleaned).is_absolute():
            raise RuntimeError("path_outside_mount")
        parts = [part for part in cleaned.split("/") if part and part != "."]
        if any(part == ".." for part in parts):
            raise RuntimeError("path_outside_mount")
        if not allow_empty and not parts:
            raise RuntimeError("path_outside_mount")
        has_hidden_unresolved = any(part.startswith(".") for part in parts)
        current = reports_root
        for part in parts:
            current = current / part
            try:
                step_resolved = current.resolve()
                step_rel_parts = step_resolved.relative_to(reports_root).parts
            except (OSError, RuntimeError, ValueError) as exc:
                raise RuntimeError("path_outside_mount") from exc
            if not has_hidden_unresolved and any(seg.startswith(".") for seg in step_rel_parts):
                raise RuntimeError("path_outside_mount")
        try:
            resolved_target = current.resolve()
            resolved_rel_parts = resolved_target.relative_to(reports_root).parts
        except (OSError, RuntimeError, ValueError) as exc:
            raise RuntimeError("path_outside_mount") from exc
        if not has_hidden_unresolved and any(seg.startswith(".") for seg in resolved_rel_parts):
            raise RuntimeError("path_outside_mount")
        return resolved_target, parts

    def execute_reports_list(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        reports_root = self._require_reports_root()
        params = (
            query_payload.get("parameters")
            if isinstance(query_payload.get("parameters"), dict)
            else {}
        )
        raw_subpath = (
            query_payload["subpath"] if "subpath" in query_payload else params.get("subpath", "")
        )
        raw_max = (
            query_payload["max_entries"]
            if "max_entries" in query_payload
            else params.get("max_entries", REPORT_MAX_ENTRIES_DEFAULT)
        )
        try:
            max_entries = max(1, min(int(raw_max), REPORT_MAX_ENTRIES_CAP))
        except (TypeError, ValueError):
            max_entries = REPORT_MAX_ENTRIES_DEFAULT
        target_dir, parts = self._resolve_reports_target(
            reports_root, raw_subpath, allow_empty=True
        )
        if any(part.startswith(".") for part in parts):
            raise RuntimeError("file_not_found")
        try:
            if not target_dir.exists() or not target_dir.is_dir():
                raise RuntimeError("file_not_found")
        except OSError as exc:
            raise RuntimeError("file_not_found") from exc

        entries: list[dict[str, Any]] = []
        try:
            children = list(target_dir.iterdir())
        except OSError as exc:
            raise RuntimeError("file_not_found") from exc

        for item in children:
            if item.name.startswith("."):
                continue
            try:
                resolved_item = item.resolve()
                resolved_rel_parts = resolved_item.relative_to(reports_root).parts
            except (OSError, RuntimeError, ValueError):
                continue
            if any(seg.startswith(".") for seg in resolved_rel_parts):
                continue
            try:
                st = resolved_item.stat()
            except OSError:
                continue
            if resolved_item.is_dir():
                entries.append(
                    {
                        "name": item.name,
                        "rel_path": "/".join([*parts, item.name]),
                        "kind": "dir",
                        "ext": "",
                        "size": 0,
                        "mtime": float(st.st_mtime),
                    }
                )
            elif resolved_item.is_file():
                ext = item.suffix.lower()
                resolved_ext = resolved_item.suffix.lower()
                if (
                    ext not in ALLOWED_REPORT_EXTENSIONS
                    or resolved_ext not in ALLOWED_REPORT_EXTENSIONS
                    or (ext == ".pdf") != (resolved_ext == ".pdf")
                ):
                    continue
                entries.append(
                    {
                        "name": item.name,
                        "rel_path": "/".join([*parts, item.name]),
                        "kind": "file",
                        "ext": ext,
                        "size": int(st.st_size),
                        "mtime": float(st.st_mtime),
                    }
                )

        entries.sort(
            key=lambda row: (
                0 if row["kind"] == "dir" else 1,
                -float(row["mtime"]),
                str(row["name"]).lower(),
            )
        )
        return {
            "mounted": True,
            "root_name": reports_root.name or "reports",
            "subpath": "/".join(parts),
            "entries": entries[:max_entries],
        }

    def execute_reports_read(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        reports_root = self._require_reports_root()
        params = (
            query_payload.get("parameters")
            if isinstance(query_payload.get("parameters"), dict)
            else {}
        )
        raw_rel = (
            query_payload["rel_path"] if "rel_path" in query_payload else params.get("rel_path", "")
        )
        resolved_file, parts = self._resolve_reports_target(
            reports_root, raw_rel, allow_empty=False
        )
        if resolved_file == reports_root:
            raise RuntimeError("path_outside_mount")
        if any(part.startswith(".") for part in parts):
            raise RuntimeError("file_not_found")
        try:
            resolved_rel_parts = resolved_file.relative_to(reports_root).parts
        except ValueError as exc:
            raise RuntimeError("path_outside_mount") from exc
        if any(seg.startswith(".") for seg in resolved_rel_parts):
            raise RuntimeError("path_outside_mount")
        try:
            if not resolved_file.exists() or not resolved_file.is_file():
                raise RuntimeError("file_not_found")
        except OSError as exc:
            raise RuntimeError("file_not_found") from exc
        ext = Path(parts[-1]).suffix.lower()
        resolved_ext = resolved_file.suffix.lower()
        if (
            ext not in ALLOWED_REPORT_EXTENSIONS
            or resolved_ext not in ALLOWED_REPORT_EXTENSIONS
            or (ext == ".pdf") != (resolved_ext == ".pdf")
        ):
            raise RuntimeError("unsupported_extension")
        try:
            size = int(resolved_file.stat().st_size)
        except OSError as exc:
            raise RuntimeError("file_not_found") from exc

        rel_path = "/".join(parts)
        name = parts[-1]
        if ext == ".pdf":
            if size > REPORT_PDF_MAX_BYTES:
                raise RuntimeError("file_too_large")
            try:
                raw_bytes = resolved_file.read_bytes()
            except OSError as exc:
                raise RuntimeError("file_not_found") from exc
            if len(raw_bytes) > REPORT_PDF_MAX_BYTES:
                raise RuntimeError("file_too_large")
            return {
                "kind": "pdf",
                "name": name,
                "rel_path": rel_path,
                "ext": ext,
                "size": len(raw_bytes),
                "mime": "application/pdf",
                "content_base64": base64.b64encode(raw_bytes).decode("ascii"),
            }

        if size > REPORT_MARKDOWN_MAX_BYTES:
            raise RuntimeError("file_too_large")
        try:
            raw_bytes = resolved_file.read_bytes()
        except OSError as exc:
            raise RuntimeError("file_not_found") from exc
        if len(raw_bytes) > REPORT_MARKDOWN_MAX_BYTES:
            raise RuntimeError("file_too_large")
        return {
            "kind": "markdown",
            "name": name,
            "rel_path": rel_path,
            "ext": ext,
            "size": len(raw_bytes),
            "content": raw_bytes.decode("utf-8", errors="replace"),
        }

    def _execute_rwb(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        from app.research_web.datahub import providers
        from app.research_web.datahub.connections import MySQLConnectionStore
        from app.research_web.datahub.contracts import BusinessQuery

        query = BusinessQuery.model_validate(query_payload)
        connections = MySQLConnectionStore(self.data_home) if self.data_home.exists() else None
        # Ensure local execution never loops back to bridge mode.
        prev_tenant = os.environ.pop("RWB_TENANT_MODE", None)
        try:
            if query.source == "wind" and self._wind_standalone_ready():
                return self._execute_windpy_standalone(query_payload)
            result = asyncio.run(providers.fetch(query, connections=connections))
        finally:
            if prev_tenant is not None:
                os.environ["RWB_TENANT_MODE"] = prev_tenant
        return {
            "rows": result.rows[:MAX_ROWS],
            "source_url": result.source_url,
            "status": result.status,
            "pages_fetched": result.pages_fetched,
            "provider_total": result.provider_total,
            "pagination_complete": result.pagination_complete,
            "limitations": list(result.limitations),
            "missing": list(result.missing),
            "fields": dict(result.fields),
            "as_of": result.as_of,
            "provider_id": result.provider_id or query.source,
            "metadata": dict(result.metadata),
        }

    def _execute_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        source = str(query_payload.get("source") or "auto")
        if source == "wind":
            return self._execute_windpy_standalone(query_payload)
        if source == "tinysoft":
            return self._execute_tinysoft_standalone(query_payload)
        if source == "eastmoney_fund":
            return self._execute_eastmoney_fund_standalone(query_payload)
        if source == "cls":
            return self._execute_cls_standalone(query_payload)
        raise RuntimeError(f"standalone_source_unsupported:{source}")

    def _execute_tinysoft_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        if not _module_available("cjpy"):
            raise RuntimeError("tinysoft_dependency_missing")
        token = os.environ.get("CJ_KEY", "").strip()
        if not token:
            raise RuntimeError("tinysoft_not_configured")
        cjpy = importlib.import_module("cjpy")
        params = query_payload.get("parameters") or {}
        capability = str(query_payload.get("capability") or "")
        client = cjpy.Client(token) if hasattr(cjpy, "Client") else None
        if client is None:
            raise RuntimeError("tinysoft_client_unavailable")
        if capability == "market_bars":
            asset = str(params.get("asset") or "")
            start_date = str(params.get("start_date") or "")
            end_date = str(params.get("end_date") or "")
            code = asset.replace(".SH", "").replace(".SZ", "")
            prefix = "SH" if asset.endswith(".SH") else "SZ"
            tsl = (
                f'setsysparam(pn_stock(),"{prefix}{code}");'
                f'return select datetostr(["date"]) as "date", ["open"], ["high"], ["low"], '
                f'["close"], ["vol"] as "volume", ["amount"] as "turnover" '
                f'from markettable datekey strtodate("{start_date}") to strtodate("{end_date}") '
                f'of "{prefix}{code}" end;'
            )
            data = client.exec_tsl(tsl) if hasattr(client, "exec_tsl") else None
            rows = data if isinstance(data, list) else []
            return {
                "rows": rows[:MAX_ROWS],
                "source_url": "tinysoft://local-workstation-cjpy",
                "status": "complete" if rows else "empty",
                "pages_fetched": 1,
                "provider_total": len(rows),
                "pagination_complete": True,
                "limitations": [],
                "missing": [],
                "fields": {},
                "as_of": rows[-1].get("date") if rows and isinstance(rows[-1], dict) else None,
                "provider_id": "tinysoft",
                "metadata": {"adapter": "cjpy_standalone"},
            }
        raise RuntimeError("tinysoft_capability_unsupported")

    def _execute_windpy_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        if not _module_available("WindPy"):
            raise RuntimeError("wind_api_dependency_missing")
        w = importlib.import_module("WindPy").w
        if not w.isconnected():
            w.start(waitTime=5)
        if not w.isconnected():
            raise RuntimeError("wind_not_logged_in")

        capability = str(query_payload.get("capability") or "")
        params = query_payload.get("parameters") or {}
        if capability == "market_bars":
            asset = str(params.get("asset") or "")
            start_date = str(params.get("start_date") or "")
            end_date = str(params.get("end_date") or "")
            adj = str(params.get("adjustment") or "none")
            price_adj = {
                "none": "",
                "forward": "PriceAdj=F",
                "qfq": "PriceAdj=F",
                "backward": "PriceAdj=B",
                "hfq": "PriceAdj=B",
            }.get(adj, "")
            resp = w.wsd(
                asset, "open,high,low,close,volume,amt,turn", start_date, end_date, price_adj
            )
            if resp.ErrorCode != 0:
                raise RuntimeError("wind_provider_error")
            rows = []
            for idx, dt in enumerate(resp.Times or []):
                day = dt.strftime("%Y-%m-%d") if hasattr(dt, "strftime") else str(dt)[:10]
                rows.append(
                    {
                        "asset": asset,
                        "date": day,
                        "open": resp.Data[0][idx],
                        "high": resp.Data[1][idx],
                        "low": resp.Data[2][idx],
                        "close": resp.Data[3][idx],
                        "volume": resp.Data[4][idx],
                        "turnover": resp.Data[5][idx],
                        "turnover_rate_pct": resp.Data[6][idx],
                        "adjustment": adj,
                    }
                )
            return {
                "rows": rows[:MAX_ROWS],
                "source_url": "wind://local-workstation-windpy",
                "status": "complete" if rows else "empty",
                "pages_fetched": 1,
                "provider_total": len(rows),
                "pagination_complete": True,
                "limitations": [],
                "missing": [],
                "fields": {},
                "as_of": rows[-1]["date"] if rows else None,
                "provider_id": "wind",
                "metadata": {"adapter": "windpy_standalone"},
            }
        if capability in {"market_snapshot", "index_data"}:
            codes = (
                params.get("assets") if capability == "market_snapshot" else [params.get("index")]
            )
            code_str = ",".join(str(c) for c in (codes or []) if c)
            resp = w.wss(code_str, "close,turn,pe_ttm,pb_lf")
            if resp.ErrorCode != 0:
                raise RuntimeError("wind_provider_error")
            rows = []
            today = time.strftime("%Y-%m-%d")
            for idx, code in enumerate(resp.Codes or []):
                rows.append(
                    {
                        "asset": code,
                        "as_of": today,
                        "price": resp.Data[0][idx],
                        "turnover_rate_pct": resp.Data[1][idx],
                        "pe_ttm": resp.Data[2][idx],
                        "pb": resp.Data[3][idx],
                    }
                )
            return {
                "rows": rows[:MAX_ROWS],
                "source_url": "wind://local-workstation-windpy",
                "status": "complete" if rows else "empty",
                "pages_fetched": 1,
                "provider_total": len(rows),
                "pagination_complete": True,
                "limitations": [],
                "missing": [],
                "fields": {},
                "as_of": today,
                "provider_id": "wind",
                "metadata": {"adapter": "windpy_standalone"},
            }
        raise RuntimeError("wind_capability_unsupported")

    def _execute_eastmoney_fund_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        params = query_payload.get("parameters") or {}
        code = str(params.get("code") or params.get("asset") or "").strip()
        if not code:
            raise RuntimeError("invalid_fund_code")
        qs = urllib.parse.urlencode({"fundCode": code, "pageIndex": 1, "pageSize": 20})
        url = f"https://api.fund.eastmoney.com/f10/lsjz?{qs}"
        req = urllib.request.Request(
            url, headers={"Referer": f"https://fundf10.eastmoney.com/jjjz_{code}.html"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read(1024 * 1024).decode("utf-8"))
        items = ((payload or {}).get("Data") or {}).get("LSJZList") or []
        rows = [
            {
                "date": item.get("FSRQ"),
                "unit_nav": float(item["DWJZ"]) if item.get("DWJZ") else None,
                "cumulative_nav": float(item["LJJZ"]) if item.get("LJJZ") else None,
                "daily_change_pct": float(item["JZZZL"]) if item.get("JZZZL") else None,
            }
            for item in items
            if isinstance(item, dict) and item.get("FSRQ")
        ]
        return {
            "rows": rows[:MAX_ROWS],
            "source_url": f"https://fundf10.eastmoney.com/jjjz_{code}.html",
            "status": "complete" if rows else "empty",
            "pages_fetched": 1,
            "provider_total": len(rows),
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": {},
            "as_of": rows[0]["date"] if rows else None,
            "provider_id": "eastmoney_fund",
            "metadata": {"adapter": "standalone_http"},
        }

    def _execute_cls_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        params = query_payload.get("parameters") or {}
        limit = min(max(int(params.get("limit", 20)), 1), 50)
        url = f"https://www.cls.cn/nodeapi/telegraphList?app=CailianpressWeb&os=web&rn={limit}"
        req = urllib.request.Request(url, headers={"Referer": "https://www.cls.cn/telegraph"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read(1024 * 1024).decode("utf-8"))
        items = ((payload or {}).get("data") or {}).get("roll_data") or []
        rows = [
            {
                "id": str(item.get("id", "")),
                "title": item.get("title") or "",
                "content": item.get("content") or "",
                "published_at": item.get("ctime"),
            }
            for item in items[:limit]
            if isinstance(item, dict)
        ]
        return {
            "rows": rows,
            "source_url": "https://www.cls.cn/telegraph",
            "status": "complete" if rows else "empty",
            "pages_fetched": 1,
            "provider_total": len(rows),
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": {},
            "as_of": None,
            "provider_id": "cls",
            "metadata": {"adapter": "standalone_http"},
        }


class BridgeHTTPClient:
    """Pure-stdlib HTTPS long-poll client authenticated with a user's Bearer PAT."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        client_id: str | None = None,
        device_name: str | None = None,
        device_role: str | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ):
        self.base_url = base_url.strip().rstrip("/")
        self.token = token.strip()
        self.client_id = client_id or _default_client_id()
        self.device_name = (device_name or "").strip() or _default_device_name()
        role = (device_role or "").strip().lower()
        self.device_role = role if role in DEVICE_ROLES else _default_device_role()
        self.ssl_context = ssl_context

    def _post_json(
        self, path: str, body: dict[str, Any], *, timeout: float = REQUEST_TIMEOUT_SECONDS
    ) -> tuple[int, dict[str, Any] | None]:
        url = f"{self.base_url}{path}"
        raw = json.dumps(body, ensure_ascii=False, default=str).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=raw,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.token}",
                "X-RWB-Bridge-Client-Id": self.client_id,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self.ssl_context) as resp:
                status = resp.status
                data = resp.read()
                if status == 204 or not data:
                    return status, None
                return status, json.loads(data.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                err_body = json.loads(exc.read().decode("utf-8"))
            except Exception:  # noqa: BLE001
                err_body = None
            return exc.code, err_body

    def poll(
        self,
        *,
        mode: str,
        sources: list[str],
        wait_seconds: float = POLL_WAIT_SECONDS,
        cache_stats: dict[str, Any] | None = None,
        reports_mounted: bool = False,
        reports_root_name: str | None = None,
        client_version: str | None = BRIDGE_CLIENT_VERSION,
        device_name: str | None = None,
        device_role: str | None = None,
    ) -> tuple[int, dict[str, Any] | None]:
        body: dict[str, Any] = {
            "client_id": self.client_id,
            "device_name": (device_name or self.device_name)[:64],
            "device_role": (device_role or self.device_role),
            "host_platform": _platform_name(),
            "mode": mode,
            "sources": sources,
            "wait_seconds": wait_seconds,
            "reports_mounted": bool(reports_mounted),
            "reports_root_name": reports_root_name if reports_mounted else None,
        }
        if client_version:
            body["client_version"] = client_version
        if cache_stats is not None:
            body["cache_stats"] = cache_stats
        return self._post_json(
            "/api/server/data-bridge/poll",
            body,
            timeout=wait_seconds + 15.0,
        )

    def confirm(self, *, job_id: str) -> tuple[int, dict[str, Any] | None]:
        return self._post_json(
            "/api/server/data-bridge/confirm",
            {"client_id": self.client_id, "job_id": job_id},
            timeout=5.0,
        )

    def submit_result(
        self,
        *,
        job_id: str,
        ok: bool,
        result: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> tuple[int, dict[str, Any] | None]:
        return self._post_json(
            "/api/server/data-bridge/result",
            {
                "client_id": self.client_id,
                "job_id": job_id,
                "ok": ok,
                "result": result,
                "error_code": error_code,
            },
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

    def disconnect(self) -> None:
        try:
            self._post_json(
                "/api/server/data-bridge/disconnect",
                {"client_id": self.client_id},
                timeout=5.0,
            )
        except Exception as exc:  # noqa: BLE001 - best-effort shutdown notification.
            log.debug("bridge_disconnect_ignored: %s", type(exc).__name__)


def run_once(
    client: BridgeHTTPClient,
    executor: LocalExecutor,
    *,
    wait_seconds: float = POLL_WAIT_SECONDS,
) -> bool:
    """Execute one poll cycle. Returns True if a job was processed."""
    sources = executor.detect_sources()
    cache = getattr(executor, "cache", None)
    poll_kwargs: dict[str, Any] = {
        "mode": executor.mode,
        "sources": sources,
        "wait_seconds": wait_seconds,
    }
    if cache is not None and isinstance(client, BridgeHTTPClient):
        poll_kwargs["cache_stats"] = cache.stats()
    if isinstance(client, BridgeHTTPClient):
        mount_info_fn = getattr(executor, "reports_mount_info", None)
        if callable(mount_info_fn):
            mounted, root_name = mount_info_fn()
            poll_kwargs["reports_mounted"] = bool(mounted)
            poll_kwargs["reports_root_name"] = root_name
    status, payload = client.poll(**poll_kwargs)
    if status == 204 or payload is None:
        return False
    if status != 200:
        raise RuntimeError(f"bridge_poll_http_{status}")
    job_id = str(payload["job_id"])
    query = payload["query"]
    if "personal_valuation" in (query.get("capability"), query.get("task")):
        try:
            status, ack = client.confirm(job_id=job_id)
        except Exception:  # noqa: BLE001 - credentials can be embedded in transport errors.
            log.warning("personal_valuation_confirmation_failed")
            return True
        if status != 200 or not isinstance(ack, dict) or ack.get("ok") is not True:
            log.warning("personal_valuation_confirmation_rejected")
            return True
        try:
            result = _personal_valuation(query)
        except _ValuationFailure as exc:
            code = str(exc)
        except TimeoutError:
            code = "upstream_timeout"
        except Exception:  # noqa: BLE001 - vendor text may contain credentials.
            code = "source_unavailable"
        else:
            code = None
        try:
            if code is None:
                status, _ = client.submit_result(job_id=job_id, ok=True, result=result)
            else:
                log.warning("personal_valuation_failed code=%s", code)
                status, _ = client.submit_result(job_id=job_id, ok=False, error_code=code)
            if status != 200:
                log.warning("personal_valuation_delivery_rejected")
        except Exception:  # noqa: BLE001 - never log a raw transport error.
            # Delivery is single-shot, even when its acknowledgement was lost.
            log.warning("personal_valuation_delivery_failed")
        return True
    try:
        result = executor.execute(query)
        client.submit_result(job_id=job_id, ok=True, result=result)
    except Exception as exc:  # noqa: BLE001
        raw_code = str(exc).split(":", 1)[0].strip().lower()
        code = raw_code if raw_code.isidentifier() else "local_data_bridge_error"
        log.warning("bridge_job_failed job_id=%s code=%s", job_id, code)
        client.submit_result(job_id=job_id, ok=False, error_code=code)
    return True


def _install_autostart(script_path: Path, *, python_exe: Path | None = None) -> dict[str, Any]:
    """Install OS-native login autostart for macOS LaunchAgent or Windows Startup folder."""
    py_bin = (python_exe or Path(sys.executable)).resolve()
    script_abs = script_path.resolve()
    plat = _platform_name()
    state_dir = Path.home() / ".rwb-bridge"
    state_dir.mkdir(parents=True, exist_ok=True)
    log_file = state_dir / "bridge.log"
    if plat == "darwin":
        agents_dir = Path.home() / "Library" / "LaunchAgents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        plist_path = agents_dir / f"{MACOS_LAUNCHAGENT_LABEL}.plist"
        plist_data = {
            "Label": MACOS_LAUNCHAGENT_LABEL,
            "ProgramArguments": [str(py_bin), str(script_abs)],
            "RunAtLoad": True,
            "KeepAlive": True,
            "StandardOutPath": str(log_file),
            "StandardErrorPath": str(log_file),
            "WorkingDirectory": str(script_abs.parent),
        }
        plist_path.write_bytes(plistlib.dumps(plist_data))
        subprocess.run(
            ["launchctl", "unload", str(plist_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        subprocess.run(
            ["launchctl", "load", "-w", str(plist_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return {"ok": True, "platform": "darwin", "path": str(plist_path)}
    if plat == "windows":
        appdata = os.environ.get("APPDATA", "")
        startup_dir = (
            Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
            if appdata
            else Path.home()
            / "AppData"
            / "Roaming"
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs"
            / "Startup"
        )
        startup_dir.mkdir(parents=True, exist_ok=True)
        vbs_path = startup_dir / "rwb-local-data-bridge.vbs"
        py_bg = py_bin.with_name("pythonw.exe")
        runner = str(py_bg if py_bg.is_file() else py_bin).replace('"', '""')
        target = str(script_abs).replace('"', '""')
        vbs = f'CreateObject("WScript.Shell").Run """{runner}"" ""{target}""", 0, False\r\n'
        vbs_path.write_text(vbs, encoding="utf-8")
        return {"ok": True, "platform": "windows", "path": str(vbs_path)}
    return {"ok": False, "platform": plat, "error": "unsupported_platform"}


def _uninstall_autostart() -> dict[str, Any]:
    plat = _platform_name()
    if plat == "darwin":
        plist_path = Path.home() / "Library" / "LaunchAgents" / f"{MACOS_LAUNCHAGENT_LABEL}.plist"
        if plist_path.exists():
            subprocess.run(
                ["launchctl", "unload", str(plist_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            plist_path.unlink(missing_ok=True)
            return {"ok": True, "platform": "darwin", "removed": str(plist_path)}
        return {"ok": True, "platform": "darwin", "removed": None}
    if plat == "windows":
        appdata = os.environ.get("APPDATA", "")
        startup_dir = (
            Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
            if appdata
            else Path.home()
            / "AppData"
            / "Roaming"
            / "Microsoft"
            / "Windows"
            / "Start Menu"
            / "Programs"
            / "Startup"
        )
        vbs_path = startup_dir / "rwb-local-data-bridge.vbs"
        if vbs_path.exists():
            vbs_path.unlink(missing_ok=True)
            return {"ok": True, "platform": "windows", "removed": str(vbs_path)}
        return {"ok": True, "platform": "windows", "removed": None}
    return {"ok": False, "platform": plat, "error": "unsupported_platform"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Research Workbench 本机全数据源桥接客户端（所有数据源均在用户本机执行）"
    )
    parser.add_argument(
        "--url",
        default=os.environ.get("RWB_BRIDGE_URL", ""),
        help="服务器基地址，例如 https://example.com/rwb（也可用环境变量 RWB_BRIDGE_URL）",
    )
    parser.add_argument(
        "--token",
        default=os.environ.get("RWB_BRIDGE_TOKEN", ""),
        help="个人 Bearer PAT（rwb_pat_...，也可用环境变量 RWB_BRIDGE_TOKEN）",
    )
    parser.add_argument(
        "--mode",
        choices=("auto", "rwb", "standalone"),
        default="auto",
        help="执行模式：auto 优先使用本地完整 RWB DataHub，否则使用零依赖 standalone 模式",
    )
    parser.add_argument(
        "--client-id",
        default=os.environ.get("RWB_BRIDGE_CLIENT_ID", ""),
        help="可选自定义本机标识（默认自动生成并持久化至 ~/.rwb-bridge/device-id）",
    )
    parser.add_argument(
        "--device-name",
        default=os.environ.get("RWB_BRIDGE_DEVICE_NAME", ""),
        help="可选可读设备名称，例如 MacBook-Pro 或 Mac-mini（也可用环境变量 RWB_BRIDGE_DEVICE_NAME）",
    )
    parser.add_argument(
        "--device-role",
        choices=DEVICE_ROLES,
        default=_default_device_role(),
        help="设备角色：primary（主节点）/ data（数据节点）/ compute（计算节点），默认 data",
    )
    parser.add_argument(
        "--reports-dir",
        default=os.environ.get("RWB_BRIDGE_REPORTS_DIR", ""),
        help="可选只读挂载的本机研报目录（也可用环境变量 RWB_BRIDGE_REPORTS_DIR）",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="仅检测本机可用数据源并打印 JSON，不连接服务器",
    )
    parser.add_argument(
        "--clear-cache",
        action="store_true",
        help="清空本机查询缓存（~/.rwb-bridge/cache）后退出",
    )
    parser.add_argument(
        "--install-autostart",
        action="store_true",
        help="注册当前系统开机自启（macOS LaunchAgent / Windows 启动项）",
    )
    parser.add_argument(
        "--uninstall-autostart",
        action="store_true",
        help="取消当前系统开机自启",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="只执行一轮轮询（便于调试）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    load_local_env_file()
    args = build_parser().parse_args(argv)
    if args.install_autostart:
        res = _install_autostart(Path(__file__))
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.uninstall_autostart:
        res = _uninstall_autostart()
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    validated_reports_dir: Path | None = None
    raw_reports_arg = (args.reports_dir or "").strip()
    if raw_reports_arg:
        try:
            candidate_dir = Path(raw_reports_arg).expanduser()
            if not candidate_dir.exists() or not candidate_dir.is_dir():
                log.error("--reports-dir 目录不存在或不是有效目录: %s", raw_reports_arg)
                return 2
            validated_reports_dir = candidate_dir.resolve()
        except (OSError, RuntimeError):
            log.error("--reports-dir 目录无效或存在符号链接循环: %s", raw_reports_arg)
            return 2
    executor = LocalExecutor(
        mode=args.mode,
        reports_dir=validated_reports_dir,
        device_name=args.device_name or None,
        device_role=args.device_role,
    )
    if args.clear_cache:
        removed = executor.cache.clear()
        print(json.dumps({"cleared": removed, "cache_dir": str(executor.cache.cache_dir)}))
        return 0
    sources = executor.detect_sources()
    if args.check:
        print(
            json.dumps(
                executor.diagnose_sources(),
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if not args.url or not args.token:
        log.error("必须提供 --url（或 RWB_BRIDGE_URL）与 --token（或 RWB_BRIDGE_TOKEN）")
        return 2

    client = BridgeHTTPClient(
        args.url,
        args.token,
        client_id=args.client_id or None,
        device_name=args.device_name or None,
        device_role=args.device_role,
    )
    stopping = False

    def _handle_signal(_signum: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    log.info(
        "Local Data Bridge 启动: mode=%s platform=%s client_id=%s device_name=%s role=%s sources=%s",
        executor.mode,
        _platform_name(),
        client.client_id,
        client.device_name,
        client.device_role,
        sources,
    )
    backoff = 1.0
    try:
        while not stopping:
            try:
                processed = run_once(client, executor)
                backoff = 1.0
                if args.once:
                    break
                if processed:
                    continue
            except Exception as exc:  # noqa: BLE001
                log.warning("Bridge 轮询异常（%.1fs 后重试）: %s", backoff, exc)
                if args.once:
                    return 1
                time.sleep(backoff)
                backoff = min(backoff * 2.0, 30.0)
    finally:
        client.disconnect()
        log.info("Local Data Bridge 已断开")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
