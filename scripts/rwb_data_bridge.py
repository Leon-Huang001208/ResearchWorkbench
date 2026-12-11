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
import hashlib
import importlib
import importlib.util
import json
import logging
import os
import platform
import secrets
import signal
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

log = logging.getLogger("rwb.data_bridge")

MAX_ROWS = 5000
POLL_WAIT_SECONDS = 25.0
REQUEST_TIMEOUT_SECONDS = 35.0
DEFAULT_ENV_FILE = Path.home() / ".rwb-bridge.env"
DEFAULT_CACHE_DIR = Path.home() / ".rwb-bridge" / "cache"
DEFAULT_CACHE_MAX_MB = 2048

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
            expires_at = float(record.get("expires_at", 0.0))
            if time.time() > expires_at:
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
            meta["local_cache_hit"] = True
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
            for raw_line in candidate.read_text(encoding="utf-8").splitlines():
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


def _default_client_id() -> str:
    host = "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in socket.gethostname())
    host = host[:32].strip(".-") or "workstation"
    return f"{host}-{secrets.token_hex(4)}"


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


class LocalExecutor:
    """Executes DataHub BusinessQuery payloads locally on this workstation."""

    def __init__(
        self,
        mode: str = "auto",
        *,
        data_home: Path | None = None,
        cache: LocalQueryCache | None = None,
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

    def execute(self, query_payload: dict[str, Any]) -> dict[str, Any]:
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
        ssl_context: ssl.SSLContext | None = None,
    ):
        self.base_url = base_url.strip().rstrip("/")
        self.token = token.strip()
        self.client_id = client_id or _default_client_id()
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
    ) -> tuple[int, dict[str, Any] | None]:
        body: dict[str, Any] = {
            "client_id": self.client_id,
            "host_platform": _platform_name(),
            "mode": mode,
            "sources": sources,
            "wait_seconds": wait_seconds,
        }
        if cache_stats is not None:
            body["cache_stats"] = cache_stats
        return self._post_json(
            "/api/server/data-bridge/poll",
            body,
            timeout=wait_seconds + 15.0,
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
    status, payload = client.poll(**poll_kwargs)
    if status == 204 or payload is None:
        return False
    if status != 200:
        raise RuntimeError(f"bridge_poll_http_{status}")
    job_id = str(payload["job_id"])
    query = payload["query"]
    try:
        result = executor.execute(query)
        client.submit_result(job_id=job_id, ok=True, result=result)
    except Exception as exc:  # noqa: BLE001
        raw_code = str(exc).split(":", 1)[0].strip().lower()
        code = raw_code if raw_code.isidentifier() else "local_data_bridge_error"
        log.warning("bridge_job_failed job_id=%s code=%s", job_id, code)
        client.submit_result(job_id=job_id, ok=False, error_code=code)
    return True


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
        default="",
        help="可选自定义本机标识（默认按主机名生成）",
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
    executor = LocalExecutor(mode=args.mode)
    if args.clear_cache:
        removed = executor.cache.clear()
        print(json.dumps({"cleared": removed, "cache_dir": str(executor.cache.cache_dir)}))
        return 0
    sources = executor.detect_sources()
    if args.check:
        print(
            json.dumps(
                {
                    "platform": _platform_name(),
                    "mode": executor.mode,
                    "sources": sources,
                    "cache": executor.cache.stats(),
                },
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
    )
    stopping = False

    def _handle_signal(_signum: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    log.info(
        "Local Data Bridge 启动: mode=%s platform=%s client_id=%s sources=%s",
        executor.mode,
        _platform_name(),
        client.client_id,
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
