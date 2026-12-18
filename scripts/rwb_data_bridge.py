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
import ipaddress
import json
import logging
import logging.handlers
import math
import os
import platform
import plistlib
import re
import secrets
import shlex
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger("rwb.data_bridge")

BRIDGE_CLIENT_VERSION = "2.6.2"
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONFIG_MISSING = 2
EXIT_AUTH_FAILED = 3
EXIT_NETWORK_UNREACHABLE = 4
EXIT_INTEGRITY_FAILED = 5

VALUATION_FIELDS = ("close", "pe_ttm", "pb", "pb_mrq", "ps_ttm", "total_shares")
MACOS_LAUNCHAGENT_LABEL = "com.rwb.local-data-bridge"
WINDOWS_TASK_NAME = "ResearchWorkbenchDataBridge"
MAX_ROWS = 5000
POLL_WAIT_SECONDS = 25.0
REQUEST_TIMEOUT_SECONDS = 35.0
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 2
GRACEFUL_DRAIN_SECONDS = 10.0
CONSECUTIVE_401_LIMIT = 3
LOW_DISK_THRESHOLD_BYTES = 5 * 1024 * 1024 * 1024
PIP_MIRRORS: tuple[str, ...] = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
    "https://pypi.org/simple",
)
DEFAULT_ENV_FILE = Path.home() / ".rwb-bridge.env"
DEFAULT_STATE_DIR = Path.home() / ".rwb-bridge"
DEFAULT_DEVICE_ID_FILE = DEFAULT_STATE_DIR / "device-id"
DEFAULT_CACHE_DIR = DEFAULT_STATE_DIR / "cache"
DEFAULT_CONNECTIONS_DIR = DEFAULT_STATE_DIR / "connections"
DEFAULT_CACHE_MAX_MB = 2048
DEVICE_ROLES = ("primary", "data", "compute")
ALLOWED_REPORT_EXTENSIONS = frozenset({".md", ".markdown", ".pdf", ".txt"})
REPORT_MARKDOWN_MAX_BYTES = 2 * 1024 * 1024
REPORT_PDF_MAX_BYTES = 15 * 1024 * 1024
REPORT_MAX_ENTRIES_DEFAULT = 200
REPORT_MAX_ENTRIES_CAP = 500
_UNSET = object()
_VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,2}\Z", re.ASCII)
_SECRET_LINE_RE = re.compile(
    r"(rwb_pat_[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,}|"
    r"(?:TOKEN|SECRET|PASSWORD|API_KEY|CJ_KEY)\s*=\s*[^\s]+|"
    r'"(?:password|api_key|refresh_token|access_token|secret|token)"\s*:\s*"[^"]*"|'
    r"://[^/\s:@]+:[^/\s@]+@|"
    r"(?:Cookie|Set-Cookie)\s*:\s*[^\r\n]+|"
    r"rwb_session=[^\s;]+)",
    re.IGNORECASE,
)
_SLOT_NAME_RE = re.compile(r"^v[0-9]+(?:\.[0-9]+){1,2}\Z", re.ASCII)
_RWB_HOME_MARKERS = ("config.env", "releases", "current", "current.txt", "device-id", "connections")


def _version_tuple(value: str | None) -> tuple[int, ...] | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or not _VERSION_RE.fullmatch(cleaned):
        return None
    parts = [int(part) for part in cleaned.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts[:3])


def _is_symlink_or_reparse(path: Path) -> bool:
    if path.is_symlink():
        return True
    if os.name == "nt":
        try:
            st = path.lstat()
            reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            return bool(getattr(st, "st_file_attributes", 0) & reparse_flag)
        except OSError:
            return False
    return False


def _pointer_file() -> Path:
    return Path.home() / ".rwb-home"


def _validate_install_dir(candidate: Path) -> Path:
    """Ensure an RWB home directory is never a symlink/reparse point, root, or bare $HOME."""
    expanded = Path(candidate).expanduser()
    if _is_symlink_or_reparse(expanded):
        raise RuntimeError("rwb_home_unsafe")
    resolved = expanded.resolve()
    home_resolved = Path.home().resolve()
    if resolved == home_resolved or resolved == resolved.parent:
        raise RuntimeError("rwb_home_unsafe")
    return resolved


def resolve_rwb_home(explicit_dir: str | Path | None = None) -> Path:
    """Resolve unified <RWB_HOME> with pointer validation and legacy ~/.rwb-bridge fallback."""
    if explicit_dir:
        return _validate_install_dir(Path(explicit_dir))
    for env_key in ("RWB_HOME", "RWB_BRIDGE_HOME"):
        raw = os.environ.get(env_key, "").strip()
        if raw:
            return _validate_install_dir(Path(raw))
    pointer = _pointer_file()
    if _is_symlink_or_reparse(pointer):
        raise RuntimeError("rwb_home_pointer_unsafe")
    if pointer.is_file():
        try:
            raw_ptr = _read_regular_file_bounded(pointer, max_bytes=4096).decode(
                "utf-8-sig", errors="strict"
            )
            first_line = raw_ptr.splitlines()[0].strip() if raw_ptr.splitlines() else ""
            if first_line:
                return _validate_install_dir(Path(first_line))
        except (OSError, UnicodeDecodeError) as exc:
            raise RuntimeError("rwb_home_pointer_unsafe") from exc
    modern = Path.home() / ".rwb"
    legacy = Path.home() / ".rwb-bridge"
    if _is_symlink_or_reparse(modern):
        raise RuntimeError("rwb_home_unsafe")
    if modern.exists():
        return modern
    if _is_symlink_or_reparse(legacy):
        raise RuntimeError("rwb_home_unsafe")
    if legacy.exists():
        return legacy
    return modern


def resolve_config_env_file(home: Path | None = None) -> Path:
    """Resolve active env file: <RWB_HOME>/config.env, falling back to legacy ~/.rwb-bridge.env."""
    root = home or resolve_rwb_home()
    modern_env = root / "config.env"
    if modern_env.exists() and not _is_symlink_or_reparse(modern_env):
        return modern_env
    legacy_env = Path.home() / ".rwb-bridge.env"
    if root.resolve() == (Path.home() / ".rwb-bridge").resolve() and legacy_env.exists():
        return legacy_env
    return modern_env


def _write_rwb_home_pointer(target_dir: Path) -> None:
    """Persist non-default <RWB_HOME> to ~/.rwb-home safely (rejecting symlinks/reparse)."""
    default_modern = (Path.home() / ".rwb").resolve()
    pointer = _pointer_file()
    if _is_symlink_or_reparse(pointer):
        raise RuntimeError("rwb_home_pointer_unsafe")
    if target_dir.resolve() == default_modern:
        pointer.unlink(missing_ok=True)
        return
    tmp = pointer.parent / f".rwb-home.tmp.{os.getpid()}.{secrets.token_hex(4)}"
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(str(tmp), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            if hasattr(os, "fchmod"):
                os.fchmod(fh.fileno(), 0o600)
            fh.write((str(target_dir.resolve()) + "\n").encode("utf-8"))
            fh.flush()
        if os.name == "nt":
            _protect_windows_bridge_path(tmp, is_dir=False)
        if _is_symlink_or_reparse(pointer):
            raise RuntimeError("rwb_home_pointer_unsafe")
        os.replace(tmp, pointer)
    except (OSError, RuntimeError):
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def get_disk_free_bytes(path: Path) -> int | None:
    """Return free bytes on the filesystem containing path (or nearest existing ancestor)."""
    cur = path
    for _ in range(12):
        if cur.exists():
            try:
                return int(shutil.disk_usage(cur).free)
            except OSError:
                return None
        if cur == cur.parent:
            break
        cur = cur.parent
    return None


def recommend_install_dir(default_home: Path | None = None) -> tuple[Path, str | None]:
    """Recommend an install dir, auto-preferring D:\\rwb on Windows if C: has < 5 GiB free."""
    base = default_home or (Path.home() / ".rwb")
    free_bytes = get_disk_free_bytes(base)
    if free_bytes is not None and free_bytes < LOW_DISK_THRESHOLD_BYTES:
        if _platform_name() == "windows":
            base_drive = base.drive.rstrip(":").upper()
            for letter in ("D", "E", "F", "G"):
                if letter == base_drive:
                    continue
                alt_root = Path(f"{letter}:\\")
                alt_free = get_disk_free_bytes(alt_root)
                if alt_free is not None and alt_free >= LOW_DISK_THRESHOLD_BYTES:
                    return Path(f"{letter}:\\rwb"), "low_disk_space_recommended"
        return base, "low_disk_space_warning"
    return base, None


def _build_ssl_context() -> ssl.SSLContext | None:
    """Build TLS context supporting RWB_CA_BUNDLE and optional OS truststore."""
    ca_bundle = os.environ.get("RWB_CA_BUNDLE", "").strip()
    if ca_bundle:
        ca_path = Path(ca_bundle).expanduser()
        if ca_path.is_file() and not ca_path.is_symlink():
            return ssl.create_default_context(cafile=str(ca_path))
    try:
        truststore_mod = importlib.import_module("truststore")
        return truststore_mod.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:  # noqa: BLE001 - optional enterprise TLS dependency
        return None


def _should_bypass_proxy(url: str) -> bool:
    """Bypass corporate HTTP proxies for loopback, Tailscale (.ts.net), and private LAN hosts."""
    if os.environ.get("RWB_RESPECT_PROXY_FOR_LAN", "").strip() == "1":
        return False
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").strip().lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith((".ts.net", ".local")):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def _urlopen_with_policy(
    req: urllib.request.Request,
    *,
    timeout: float,
    ssl_context: ssl.SSLContext | None = None,
):
    ctx = ssl_context or _build_ssl_context()
    if _should_bypass_proxy(req.full_url):
        handlers: list[Any] = [urllib.request.ProxyHandler({})]
        if ctx is not None:
            handlers.append(urllib.request.HTTPSHandler(context=ctx))
        opener = urllib.request.build_opener(*handlers)
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout, context=ctx)


def _redact_log_line(line: str) -> str:
    return _SECRET_LINE_RE.sub("[REDACTED]", line)


CONFIG_SOURCE_ALIASES: dict[str, str] = {
    "zhiqiu_reports": "zhiqiu",
    "zhiqiu_wechat": "zhiqiu",
    "zhiqiu_transcript": "zhiqiu",
}
CONFIG_SINGLE_SECRET_FIELDS: dict[str, str] = {
    "tinysoft": "token",
    "tushare": "token",
    "ext_ths": "api_key",
    "ext_finance_mcp": "api_key",
    "ext_gjresearch": "api_key",
    "ext_daole": "api_key",
    "ext_tikhub": "api_key",
    "ext_cicc": "api_key",
    "tavily": "api_key",
    "bocha": "api_key",
    "bing": "api_key",
}
CONFIG_ACCOUNT_SOURCES = frozenset({"zhiqiu", "gsdatabase", "ifind"})
SUPPORTED_CONFIG_SOURCES = frozenset(
    {"wind", "mysql", *CONFIG_ACCOUNT_SOURCES, *CONFIG_SINGLE_SECRET_FIELDS}
)
CONFIG_ENV_FALLBACKS: dict[str, str] = {
    "tinysoft": "CJ_KEY",
    "tushare": "TUSHARE_TOKEN",
    "tavily": "TAVILY_API_KEY",
    "bocha": "BOCHA_API_KEY",
    "bing": "BING_API_KEY",
}
_CONFIG_SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z", re.ASCII)
_ACCOUNT_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}\Z", re.ASCII)
_HOST_RE = re.compile(r"^[A-Za-z0-9._:-]{1,253}\Z", re.ASCII)
_CONTROL_TASK_KINDS = frozenset(
    {
        "config.list",
        "config.save",
        "config.delete",
        "source.probe",
        "bridge.prefs.get",
        "bridge.prefs.set",
        "bridge.prefs.pick_dir",
        "bridge.self_update",
    }
)
_FINANCE_MCP_ENDPOINT = "https://www.huaanifd.com/finance-data/mcp"
_GJRESEARCH_MCP_ENDPOINT = "https://gjquant.com.cn/gjresearch/mcp"
_GSDATABASE_BASE_URL = "https://gsdatabase.net:21985/api"
_THS_TOKEN_ENDPOINT = "https://quantapi.51ifind.com/api/v1/get_access_token"
_THS_LIMIT_ENDPOINT = "https://quantapi.51ifind.com/ds_service_basic/api/v1/get_limit_policy"
_CICC_TOKEN_ENDPOINT = "https://www.research.cicc.com/api/oauth2.0/accessToken"
_ZHIQIU_HOME_URL = "https://www.kanzhiqiu.com"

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
        rwb_home: Path | None = None,
    ) -> None:
        raw_dir = os.environ.get("RWB_BRIDGE_CACHE_DIR", "").strip()
        if cache_dir is not None:
            self.cache_dir = cache_dir
        elif raw_dir:
            self.cache_dir = Path(raw_dir).expanduser()
        elif rwb_home is not None:
            self.cache_dir = rwb_home / "cache"
        else:
            try:
                self.cache_dir = resolve_rwb_home() / "cache"
            except RuntimeError:
                self.cache_dir = DEFAULT_CACHE_DIR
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


def load_local_env_file(path: Path | None = None, *, rwb_home: Path | None = None) -> None:
    """Load simple KEY=VALUE lines from <RWB_HOME>/config.env, legacy ~/.rwb-bridge.env, and preset."""
    candidates: list[Path] = []
    if path is not None:
        candidates.append(path)
    else:
        try:
            home = rwb_home or resolve_rwb_home()
            candidates.append(home / "config.env")
        except RuntimeError:
            pass
        candidates.append(DEFAULT_ENV_FILE)
    candidates.append(Path(__file__).resolve().parent / ".rwb-bridge.preset.env")
    seen_paths: set[str] = set()
    for candidate in candidates:
        key_path = str(candidate)
        if key_path in seen_paths:
            continue
        seen_paths.add(key_path)
        try:
            if _is_symlink_or_reparse(candidate):
                continue
            raw_text = _read_regular_file_bounded(candidate, max_bytes=65536).decode("utf-8-sig")
            for raw_line in raw_text.splitlines():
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
        except (OSError, UnicodeDecodeError) as exc:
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


def _default_client_id(device_id_file: Path | None = None, *, rwb_home: Path | None = None) -> str:
    env_id = os.environ.get("RWB_BRIDGE_CLIENT_ID", "").strip()
    if env_id and re.fullmatch(r"[A-Za-z0-9._-]{4,80}\Z", env_id):
        return env_id
    if device_id_file is not None:
        id_path = device_id_file
    elif rwb_home is not None:
        id_path = rwb_home / "device-id"
    else:
        try:
            id_path = resolve_rwb_home() / "device-id"
        except RuntimeError:
            id_path = DEFAULT_DEVICE_ID_FILE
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


def _canonical_config_source(source_id: Any) -> str:
    if not isinstance(source_id, str):
        raise RuntimeError("invalid_source_id")  # noqa: TRY004
    cleaned = source_id.strip().lower()
    if not cleaned or not _CONFIG_SOURCE_ID_RE.fullmatch(cleaned):
        raise RuntimeError("invalid_source_id")
    canonical = CONFIG_SOURCE_ALIASES.get(cleaned, cleaned)
    if canonical not in SUPPORTED_CONFIG_SOURCES:
        raise RuntimeError("unsupported_configuration_source")
    return canonical


def _clean_text_field(value: Any, *, max_len: int = 256) -> str:
    if not isinstance(value, str):
        raise RuntimeError("invalid_configuration_payload")  # noqa: TRY004
    cleaned = value.strip()
    if (
        not cleaned
        or len(cleaned) > max_len
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned)
    ):
        raise RuntimeError("invalid_configuration_payload")
    return cleaned


def _clean_secret_field(value: Any, *, max_len: int = 4096) -> str:
    if not isinstance(value, str):
        raise RuntimeError("invalid_configuration_payload")  # noqa: TRY004
    cleaned = value.strip()
    if (
        not cleaned
        or len(cleaned) > max_len
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned)
    ):
        raise RuntimeError("invalid_configuration_payload")
    return cleaned


def _protect_windows_bridge_path(path: Path, *, is_dir: bool) -> None:
    """Apply fail-closed protected NTFS DACL (current user, SYSTEM, Administrators) via stdlib ctypes."""
    if os.name != "nt":
        return
    try:
        from research_workbench_entrypoint._win_acl import protect_windows_private_path

        protect_windows_private_path(path, is_dir=is_dir)
        return
    except ImportError:
        pass
    import _winapi
    import ctypes

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    advapi32.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.OpenProcessToken.restype = ctypes.c_int
    advapi32.GetTokenInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_uint32),
    ]
    advapi32.GetTokenInformation.restype = ctypes.c_int
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertSidToStringSidW.restype = ctypes.c_int
    advapi32.ConvertStringSidToSidW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
    advapi32.ConvertStringSidToSidW.restype = ctypes.c_int
    advapi32.GetLengthSid.argtypes = [ctypes.c_void_p]
    advapi32.GetLengthSid.restype = ctypes.c_uint32
    advapi32.InitializeAcl.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
    advapi32.InitializeAcl.restype = ctypes.c_int
    advapi32.AddAccessAllowedAceEx.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
    ]
    advapi32.AddAccessAllowedAceEx.restype = ctypes.c_int
    advapi32.SetSecurityInfo.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.SetSecurityInfo.restype = ctypes.c_uint32

    st = path.lstat()
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & reparse_flag):
        raise RuntimeError("local_config_storage_unsafe")
    token = ctypes.c_void_p()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        raise RuntimeError("local_config_acl_failed")
    try:
        needed = ctypes.c_uint32(0)
        advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        if needed.value < ctypes.sizeof(ctypes.c_void_p):
            raise RuntimeError("local_config_acl_failed")
        buf = ctypes.create_string_buffer(needed.value)
        if not advapi32.GetTokenInformation(token, 1, buf, needed.value, ctypes.byref(needed)):
            raise RuntimeError("local_config_acl_failed")
        psid = ctypes.c_void_p.from_buffer(buf).value
        raw_str = ctypes.c_void_p()
        if not advapi32.ConvertSidToStringSidW(psid, ctypes.byref(raw_str)) or not raw_str.value:
            raise RuntimeError("local_config_acl_failed")
        try:
            user_sid = ctypes.wstring_at(raw_str.value)
        finally:
            kernel32.LocalFree(raw_str)
    finally:
        if token.value:
            kernel32.CloseHandle(token)

    sid_ptrs: list[ctypes.c_void_p] = []
    try:
        acl_bytes = 8
        for sid_str in tuple(dict.fromkeys((user_sid, "S-1-5-18", "S-1-5-32-544"))):
            ptr = ctypes.c_void_p()
            if not advapi32.ConvertStringSidToSidW(sid_str, ctypes.byref(ptr)) or not ptr.value:
                raise RuntimeError("local_config_acl_failed")
            sid_ptrs.append(ptr)
            acl_bytes += 8 + int(advapi32.GetLengthSid(ptr))
        acl_size = ((acl_bytes + 3) // 4) * 4
        acl_buf = ctypes.create_string_buffer(acl_size)
        if not advapi32.InitializeAcl(acl_buf, acl_size, 2):
            raise RuntimeError("local_config_acl_failed")
        ace_flags = 0x3 if is_dir else 0
        for ptr in sid_ptrs:
            if not advapi32.AddAccessAllowedAceEx(acl_buf, 2, ace_flags, 0x001F01FF, ptr):
                raise RuntimeError("local_config_acl_failed")
        flags = 0x00200000 | (0x02000000 if is_dir else 0)
        handle = _winapi.CreateFile(
            str(path), 0x00040000 | 0x00020000 | 0x00000080, 0x7, 0, 3, flags, 0
        )
        try:
            status = advapi32.SetSecurityInfo(
                ctypes.c_void_p(handle), 1, 0x80000004, None, None, acl_buf, None
            )
            if status != 0:
                raise RuntimeError("local_config_acl_failed")
        finally:
            _winapi.CloseHandle(handle)
    finally:
        for ptr in sid_ptrs:
            if ptr.value:
                kernel32.LocalFree(ptr)


class LocalConnectionConfigStore:
    """Zero-server-secret per-source local credential store under ~/.rwb-bridge/connections/."""

    def __init__(
        self, connections_dir: Path | None = None, *, rwb_home: Path | None = None
    ) -> None:
        raw_dir = os.environ.get("RWB_BRIDGE_CONNECTIONS_DIR", "").strip()
        if connections_dir is not None:
            self.connections_dir = connections_dir
        elif raw_dir:
            self.connections_dir = Path(raw_dir).expanduser()
        elif rwb_home is not None:
            self.connections_dir = rwb_home / "connections"
        else:
            try:
                self.connections_dir = resolve_rwb_home() / "connections"
            except RuntimeError:
                self.connections_dir = DEFAULT_CONNECTIONS_DIR

    def _check_dir_safe(self) -> Path:
        root = self.connections_dir
        if root.parent.is_symlink() or root.is_symlink():
            raise RuntimeError("local_config_storage_unsafe")
        return root

    def _ensure_dir(self) -> Path:
        root = self._check_dir_safe()
        root.mkdir(parents=True, exist_ok=True)
        st = root.lstat()
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode):
            raise RuntimeError("local_config_storage_unsafe")
        if os.name == "nt":
            _protect_windows_bridge_path(root, is_dir=True)
        else:
            os.chmod(root, 0o700)
        return root

    def _path_for(self, canonical: str) -> Path:
        return self.connections_dir / f"{canonical}.json"

    def _read_raw(self, canonical: str) -> dict[str, Any] | None:
        self._check_dir_safe()
        path = self._path_for(canonical)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
        except FileNotFoundError:
            return None
        except OSError as exc:
            if path.is_symlink():
                raise RuntimeError("local_config_storage_unsafe") from exc
            raise RuntimeError("local_config_read_failed") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise RuntimeError("local_config_storage_unsafe")
            if os.name != "nt" and (st.st_mode & 0o077):
                raise RuntimeError("local_config_storage_unsafe")
            with os.fdopen(fd, "r", encoding="utf-8") as handle:
                fd = -1
                raw_text = handle.read()
        except RuntimeError:
            if fd >= 0:
                os.close(fd)
            raise
        except OSError as exc:
            if fd >= 0:
                os.close(fd)
            raise RuntimeError("local_config_corrupt") from exc
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise RuntimeError("local_config_corrupt") from exc
        if not isinstance(parsed, dict):
            raise RuntimeError("local_config_corrupt")  # noqa: TRY004
        return parsed

    def _write_raw(self, canonical: str, record: dict[str, Any]) -> None:
        root = self._ensure_dir()
        target = root / f"{canonical}.json"
        if target.exists() or target.is_symlink():
            st = target.lstat()
            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                raise RuntimeError("local_config_storage_unsafe")
        tmp = root / f".{canonical}.{secrets.token_hex(8)}.tmp"
        serialized = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if os.name != "nt":
                flags |= getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(tmp, flags, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            if os.name == "nt":
                _protect_windows_bridge_path(tmp, is_dir=False)
            os.replace(tmp, target)
            if os.name == "nt":
                _protect_windows_bridge_path(target, is_dir=False)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def _redact_record(self, canonical: str, record: dict[str, Any] | None) -> dict[str, Any]:
        env_var = CONFIG_ENV_FALLBACKS.get(canonical)
        env_present = bool(env_var and os.environ.get(env_var, "").strip())
        if canonical == "wind":
            adapter = str((record or {}).get("preferred_adapter") or "auto")
            if adapter not in {"auto", "client_api", "excel"}:
                adapter = "auto"
            return {
                "source_id": "wind",
                "configured": record is not None,
                "secret_configured": False,
                "preferred_adapter": adapter,
                "updated_at": (record or {}).get("updated_at"),
                "storage": "local_bridge",
            }
        if canonical in CONFIG_SINGLE_SECRET_FIELDS:
            field_name = CONFIG_SINGLE_SECRET_FIELDS[canonical]
            has_secret = bool(
                isinstance((record or {}).get(field_name), str)
                and (record or {}).get(field_name, "").strip()
            )
            configured = has_secret or env_present
            return {
                "source_id": canonical,
                "configured": configured,
                "secret_configured": configured,
                "updated_at": (record or {}).get("updated_at"),
                "storage": (
                    "local_bridge"
                    if has_secret
                    else ("local_env" if env_present else "local_bridge")
                ),
            }
        if canonical == "mysql":
            has_pw = bool(
                isinstance((record or {}).get("password"), str)
                and (record or {}).get("password", "").strip()
            )
            configured = bool(record and record.get("host") and record.get("user") and has_pw)
            summary: dict[str, Any] = {
                "source_id": "mysql",
                "configured": configured,
                "secret_configured": has_pw,
                "updated_at": (record or {}).get("updated_at"),
                "storage": "local_bridge",
            }
            if record:
                for key in ("label", "host", "port", "user", "charset", "tls_mode"):
                    if key in record:
                        summary[key] = record[key]
            return summary
        if canonical in CONFIG_ACCOUNT_SOURCES:
            raw_accounts = (record or {}).get("accounts")
            accounts_out: list[dict[str, Any]] = []
            if isinstance(raw_accounts, list):
                for item in raw_accounts:
                    if not isinstance(item, dict):
                        continue
                    acc_id = str(item.get("id") or "").strip()
                    username = str(item.get("username") or "").strip()
                    has_pw = bool(
                        isinstance(item.get("password"), str) and item.get("password", "").strip()
                    )
                    if acc_id and username:
                        accounts_out.append(
                            {
                                "id": acc_id,
                                "username": username,
                                "secret_configured": has_pw,
                            }
                        )
            configured = any(bool(a.get("secret_configured")) for a in accounts_out)
            return {
                "source_id": canonical,
                "configured": configured,
                "secret_configured": configured,
                "accounts": accounts_out,
                "updated_at": (record or {}).get("updated_at"),
                "storage": "local_bridge",
            }
        return {
            "source_id": canonical,
            "configured": False,
            "secret_configured": False,
            "storage": "local_bridge",
        }

    def get_summary(self, source_id: str) -> dict[str, Any]:
        canonical = _canonical_config_source(source_id)
        return self._redact_record(canonical, self._read_raw(canonical))

    def list_summaries(self, *, source_id: str | None = None) -> dict[str, dict[str, Any]]:
        if source_id is not None:
            canonical = _canonical_config_source(source_id)
            return {canonical: self.get_summary(canonical)}
        result: dict[str, dict[str, Any]] = {}
        for canonical in sorted(SUPPORTED_CONFIG_SOURCES):
            try:
                summary = self.get_summary(canonical)
            except RuntimeError:
                summary = {
                    "source_id": canonical,
                    "configured": False,
                    "secret_configured": False,
                    "error_code": "local_config_corrupt",
                    "storage": "local_bridge",
                }
            result[canonical] = summary
        return result

    def read_secret_record(self, source_id: str) -> dict[str, Any] | None:
        canonical = _canonical_config_source(source_id)
        try:
            return self._read_raw(canonical)
        except RuntimeError:
            return None

    def read_single_secret(self, source_id: str) -> str | None:
        canonical = _canonical_config_source(source_id)
        field_name = CONFIG_SINGLE_SECRET_FIELDS.get(canonical)
        if not field_name:
            return None
        record = self.read_secret_record(canonical)
        if record and isinstance(record.get(field_name), str) and record[field_name].strip():
            return record[field_name].strip()
        env_var = CONFIG_ENV_FALLBACKS.get(canonical)
        if env_var:
            val = os.environ.get(env_var, "").strip()
            if val:
                return val
        return None

    def save(self, source_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        canonical = _canonical_config_source(source_id)
        if not isinstance(payload, dict):
            raise RuntimeError("invalid_configuration_payload")  # noqa: TRY004
        existing = self.read_secret_record(canonical) or {}
        now_iso = datetime.now(timezone.utc).isoformat()  # noqa: UP017

        if canonical == "wind":
            adapter = str(payload.get("preferred_adapter") or "auto").strip()
            if adapter not in {"auto", "client_api", "excel"}:
                raise RuntimeError("invalid_configuration_payload")
            record: dict[str, Any] = {
                "schema_version": 1,
                "source_id": "wind",
                "preferred_adapter": adapter,
                "updated_at": now_iso,
            }
            self._write_raw("wind", record)
            return self._redact_record("wind", record)

        if canonical in CONFIG_SINGLE_SECRET_FIELDS:
            field_name = CONFIG_SINGLE_SECRET_FIELDS[canonical]
            clear_secret = bool(payload.get("clear_secret") is True)
            raw_val = payload.get(field_name)
            if raw_val is None and field_name == "token":
                raw_val = payload.get("api_key")
            if raw_val is None and field_name == "api_key":
                raw_val = payload.get("token")
            if raw_val is None and canonical == "ext_ths":
                raw_val = payload.get("refresh_token")
            if clear_secret:
                secret_val = ""
            elif raw_val is not None and str(raw_val).strip():
                secret_val = _clean_secret_field(raw_val)
            else:
                secret_val = str(existing.get(field_name) or "").strip()
            if not secret_val and not clear_secret:
                raise RuntimeError("secret_required")
            if clear_secret:
                self.delete(canonical)
                return self._redact_record(canonical, None)
            record = {
                "schema_version": 1,
                "source_id": canonical,
                field_name: secret_val,
                "updated_at": now_iso,
            }
            self._write_raw(canonical, record)
            return self._redact_record(canonical, record)

        if canonical == "mysql":
            label = _clean_text_field(
                payload.get("label") or existing.get("label") or "MySQL", max_len=80
            )
            host = _clean_text_field(payload.get("host"), max_len=253)
            if not _HOST_RE.fullmatch(host) or ".." in host:
                raise RuntimeError("invalid_configuration_payload")
            raw_port = payload.get("port", 3306)
            if isinstance(raw_port, bool):
                raise RuntimeError("invalid_configuration_payload")
            try:
                port = int(raw_port)
            except (TypeError, ValueError) as exc:
                raise RuntimeError("invalid_configuration_payload") from exc
            if port < 1 or port > 65535:
                raise RuntimeError("invalid_configuration_payload")
            user = _clean_text_field(payload.get("user"), max_len=128)
            charset = str(payload.get("charset") or "utf8mb4").strip()
            if charset not in {"utf8mb4", "utf8", "gbk"}:
                raise RuntimeError("invalid_configuration_payload")
            tls_mode = str(payload.get("tls_mode") or "required_no_verify").strip()
            if tls_mode != "required_no_verify":
                raise RuntimeError("invalid_configuration_payload")
            raw_pw = payload.get("password")
            if raw_pw is not None and str(raw_pw).strip():
                password = _clean_secret_field(raw_pw)
            else:
                password = str(existing.get("password") or "").strip()
            if not password:
                raise RuntimeError("secret_required")
            record = {
                "schema_version": 1,
                "source_id": "mysql",
                "label": label,
                "host": host,
                "port": port,
                "user": user,
                "charset": charset,
                "tls_mode": tls_mode,
                "password": password,
                "updated_at": now_iso,
            }
            self._write_raw("mysql", record)
            return self._redact_record("mysql", record)

        if canonical in CONFIG_ACCOUNT_SOURCES:
            raw_accounts = payload.get("accounts")
            if not isinstance(raw_accounts, list) or not raw_accounts or len(raw_accounts) > 20:
                raise RuntimeError("invalid_configuration_payload")
            existing_map: dict[str, str] = {}
            for old in existing.get("accounts") or []:
                if isinstance(old, dict) and old.get("id") and old.get("password"):
                    existing_map[str(old["id"])] = str(old["password"])
            cleaned_accounts: list[dict[str, Any]] = []
            seen_ids: set[str] = set()
            for idx, item in enumerate(raw_accounts):
                if not isinstance(item, dict):
                    raise RuntimeError("invalid_configuration_payload")  # noqa: TRY004
                acc_id = str(item.get("id") or f"account-{idx + 1}").strip()
                if not _ACCOUNT_ID_RE.fullmatch(acc_id) or acc_id in seen_ids:
                    raise RuntimeError("invalid_configuration_payload")
                seen_ids.add(acc_id)
                username = _clean_text_field(item.get("username"), max_len=256)
                clear_pw = bool(item.get("clear_password") is True)
                raw_pw = item.get("password")
                if clear_pw:
                    pw = ""
                elif raw_pw is not None and str(raw_pw).strip():
                    pw = _clean_secret_field(raw_pw)
                else:
                    pw = existing_map.get(acc_id, "")
                if not pw and not clear_pw:
                    raise RuntimeError("secret_required")
                cleaned_accounts.append({"id": acc_id, "username": username, "password": pw})
            record = {
                "schema_version": 1,
                "source_id": canonical,
                "accounts": cleaned_accounts,
                "updated_at": now_iso,
            }
            self._write_raw(canonical, record)
            return self._redact_record(canonical, record)

        raise RuntimeError("unsupported_configuration_source")

    def delete(self, source_id: str) -> bool:
        self._check_dir_safe()
        canonical = _canonical_config_source(source_id)
        path = self._path_for(canonical)
        try:
            st = path.lstat()
        except FileNotFoundError:
            return False
        if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
            raise RuntimeError("local_config_storage_unsafe")
        path.unlink(missing_ok=True)
        return True


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP 3xx redirects so outbound API tokens are never forwarded to another host."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def _safe_http_url(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        parsed = urllib.parse.urlparse(text)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    return text


def _safe_float_scaled(value: Any, scale: float) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return round(num * scale, 2)


def _format_tushare_date(raw: Any) -> str:
    text = str(raw or "").strip()
    if len(text) == 8 and text.isdigit():
        return f"{text[:4]}-{text[4:6]}-{text[6:8]}"
    return text


def _http_json_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | bytes | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, str], bytes]:
    data: bytes | None = None
    req_headers = {"User-Agent": f"rwb-data-bridge/{BRIDGE_CLIENT_VERSION}"}
    if headers:
        req_headers.update(headers)
    if isinstance(body, dict):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        data = body
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_build_ssl_context()),
        _NoRedirectHandler(),
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            resp_headers = {k.lower(): v for k, v in resp.headers.items()}
            return int(resp.status), resp_headers, resp.read(2 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        err_body = b""
        try:
            err_body = exc.read(64 * 1024)
        except OSError:
            pass
        return (
            int(exc.code),
            {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])},
            err_body,
        )


def _parse_mcp_json_payload(raw: bytes) -> dict[str, Any] | None:
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else None
        except json.JSONDecodeError:
            return None
    for line in text.splitlines():
        if line.startswith("data:"):
            candidate = line[5:].strip()
            if candidate.startswith("{"):
                try:
                    parsed = json.loads(candidate)
                    if isinstance(parsed, dict):
                        return parsed
                except json.JSONDecodeError:
                    continue
    return None


class _LocalBridgeConnectionAdapter:
    """In-memory connection store adapter letting rwb-mode providers read local bridge secrets."""

    def __init__(self, store: LocalConnectionConfigStore, fallback: Any = None) -> None:
        self._store = store
        self._fallback = fallback

    def read_source_secret(self, source_id: str) -> str | None:
        secret = self._store.read_single_secret(source_id)
        if secret:
            return secret
        if self._fallback is not None and hasattr(self._fallback, "read_source_secret"):
            return self._fallback.read_source_secret(source_id)
        return None

    def read_mysql_connection(self) -> dict[str, Any] | None:
        record = self._store.read_secret_record("mysql")
        if record and record.get("host") and record.get("user") and record.get("password"):
            return dict(record)
        if self._fallback is not None and hasattr(self._fallback, "read_mysql_connection"):
            return self._fallback.read_mysql_connection()
        return None

    def read_accounts(self, source_id: str) -> list[dict[str, Any]]:
        record = self._store.read_secret_record(source_id)
        if record and isinstance(record.get("accounts"), list):
            return [dict(item) for item in record["accounts"] if isinstance(item, dict)]
        if self._fallback is not None and hasattr(self._fallback, "read_accounts"):
            return self._fallback.read_accounts(source_id)
        return []

    def __getattr__(self, name: str) -> Any:
        if self._fallback is not None:
            return getattr(self._fallback, name)
        raise AttributeError(name)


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
        config_store: LocalConnectionConfigStore | None = None,
        rwb_home: Path | None = None,
        bridge_url: str = "",
        bridge_token: str = "",
    ):
        if mode == "auto":
            self.mode = "rwb" if _rwb_available() else "standalone"
        elif mode in {"rwb", "standalone"}:
            self.mode = mode
        else:
            raise ValueError(f"Unsupported mode: {mode}")
        self.rwb_home = rwb_home or resolve_rwb_home()
        self.bridge_url = bridge_url.strip().rstrip("/")
        self.bridge_token = bridge_token.strip()
        self.pending_restart = False
        self.data_home = data_home or Path(
            os.environ.get(
                "RESEARCH_DATA_HOME", str(Path.home() / ".research-workbench/research-web")
            )
        )
        self.cache = cache if cache is not None else LocalQueryCache(rwb_home=self.rwb_home)
        self.config_store = (
            config_store
            if config_store is not None
            else LocalConnectionConfigStore(rwb_home=self.rwb_home)
        )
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
        for canonical, summary in self.config_store.list_summaries().items():
            if not summary.get("configured"):
                continue
            if canonical == "tinysoft" and not _module_available("cjpy"):
                continue
            if canonical == "mysql" and not _module_available("pymysql"):
                continue
            if canonical == "wind":
                continue
            if canonical == "zhiqiu":
                ready.append("zhiqiu_reports")
            else:
                ready.append(canonical)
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
        if self.config_store.read_single_secret("tushare"):
            sources.append("tushare")
        if _module_available("cjpy") and self.config_store.read_single_secret("tinysoft"):
            sources.append("tinysoft")
        summaries = self.config_store.list_summaries()
        for src_id in (
            "ext_ths",
            "ext_finance_mcp",
            "ext_gjresearch",
            "ext_daole",
            "ext_tikhub",
            "ext_cicc",
            "gsdatabase",
            "tavily",
            "bocha",
        ):
            if summaries.get(src_id, {}).get("configured"):
                sources.append(src_id)
        if summaries.get("zhiqiu", {}).get("configured"):
            sources.append("zhiqiu_reports")
        if summaries.get("mysql", {}).get("configured") and _module_available("pymysql"):
            sources.append("mysql")
        return sorted(set(sources))

    def diagnose_sources(self) -> dict[str, Any]:
        """Return per-source local diagnostics plus cache & reports mount status."""
        sources_ready = set(self.detect_sources())
        details: dict[str, dict[str, Any]] = {}

        # Wind
        if "wind" in sources_ready:
            details["wind"] = {"ready": True, "code": "ready", "detail": "Wind 终端已连接"}
        elif _module_available("WindPy"):
            details["wind"] = {
                "ready": False,
                "code": "wind_not_logged_in",
                "detail": "请先在电脑上打开并登录 Wind 终端",
            }
        else:
            details["wind"] = {
                "ready": False,
                "code": "wind_dependency_missing",
                "detail": "未检测到 Wind 接口，请在 Wind 终端中修复 Python 插件",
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
                "detail": "天软组件已就绪，请在下方「天软」卡片中填写账号密钥",
            }
        else:
            details["tinysoft"] = {
                "ready": False,
                "code": "tinysoft_dependency_missing",
                "detail": "天软组件未安装，请点击「更新」或运行 rwb update 自动补齐",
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

        # Tushare (pure HTTP, no SDK required)
        if "tushare" in sources_ready:
            details["tushare"] = {"ready": True, "code": "ready", "detail": "Tushare Token 已就绪"}
        else:
            details["tushare"] = {
                "ready": False,
                "code": "tushare_token_missing",
                "detail": "尚未配置 Tushare Token（纯 HTTP 直连，无需额外安装包）",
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
        if task_kind == "bridge.prefs.get":
            return self.execute_prefs_get()
        if task_kind == "bridge.prefs.set":
            return self.execute_prefs_set(query_payload)
        if task_kind == "bridge.prefs.pick_dir":
            return self.execute_prefs_pick_dir(query_payload)
        if task_kind == "bridge.self_update":
            return self.execute_self_update()
        if task_kind == "config.list":
            return self.execute_config_list(query_payload)
        if task_kind == "config.save":
            return self.execute_config_save(query_payload)
        if task_kind == "config.delete":
            return self.execute_config_delete(query_payload)
        if task_kind == "source.probe":
            return self.execute_source_probe(query_payload)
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

    def execute_prefs_get(self) -> dict[str, Any]:
        cache_max_mb = max(64, int(self.cache.max_bytes // (1024 * 1024)))
        return {
            "ok": True,
            "home_dir": str(self.rwb_home),
            "cache_max_mb": cache_max_mb,
            "reports_dir": str(self.reports_dir) if self.reports_dir is not None else "",
            "disk_free_bytes": get_disk_free_bytes(self.rwb_home),
            "cache_stats": self.cache.stats(),
        }

    def execute_prefs_set(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        payload = query_payload.get("payload")
        if not isinstance(payload, dict):
            raise RuntimeError("invalid_bridge_preferences")  # noqa: TRY004
        updates: dict[str, str | None] = {}
        if "cache_max_mb" in payload and payload["cache_max_mb"] is not None:
            raw_mb = payload["cache_max_mb"]
            if (
                isinstance(raw_mb, bool)
                or not isinstance(raw_mb, int)
                or not 64 <= raw_mb <= 102400
            ):
                raise RuntimeError("invalid_cache_max_mb")
            updates["RWB_BRIDGE_CACHE_MAX_MB"] = str(raw_mb)
        if "reports_dir" in payload and payload["reports_dir"] is not None:
            raw_dir = payload["reports_dir"]
            if (
                not isinstance(raw_dir, str)
                or len(raw_dir) > 512
                or any(ord(c) < 32 for c in raw_dir)
            ):
                raise RuntimeError("invalid_reports_dir")
            cleaned = raw_dir.strip()
            if not cleaned:
                updates["RWB_BRIDGE_REPORTS_DIR"] = None
            else:
                cand = Path(cleaned).expanduser()
                if _is_symlink_or_reparse(cand) or not cand.exists() or not cand.is_dir():
                    raise RuntimeError("invalid_reports_dir")
                updates["RWB_BRIDGE_REPORTS_DIR"] = str(cand.resolve())
        if not updates:
            raise RuntimeError("invalid_bridge_preferences")
        env_file = resolve_config_env_file(self.rwb_home)
        _update_env_keys(env_file, updates)
        if updates.get("RWB_BRIDGE_CACHE_MAX_MB"):
            mb = int(updates["RWB_BRIDGE_CACHE_MAX_MB"])
            self.cache.max_bytes = mb * 1024 * 1024
            os.environ["RWB_BRIDGE_CACHE_MAX_MB"] = str(mb)
            self.cache._evict_if_needed()
        if "RWB_BRIDGE_REPORTS_DIR" in updates:
            new_rep = updates["RWB_BRIDGE_REPORTS_DIR"]
            if new_rep:
                self.reports_dir = Path(new_rep)
                os.environ["RWB_BRIDGE_REPORTS_DIR"] = new_rep
            else:
                self.reports_dir = None
                os.environ.pop("RWB_BRIDGE_REPORTS_DIR", None)
        return self.execute_prefs_get()

    def execute_prefs_pick_dir(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        """Open a native OS folder picker on the user's workstation and return the selected path."""
        payload = (
            query_payload.get("payload") if isinstance(query_payload.get("payload"), dict) else {}
        )
        purpose = str(payload.get("purpose") or "reports_dir").strip()
        prompt = "请选择本地 PDF 研报目录" if purpose == "reports_dir" else "请选择本地目录"
        picked = ""
        cancelled = False
        try:
            if sys.platform == "darwin":
                if not shutil.which("osascript"):
                    return {
                        "ok": False,
                        "error_code": "gui_picker_unavailable",
                        "message": "当前环境不支持系统文件夹选择，请手动输入目录路径。",
                    }
                script = f'POSIX path of (choose folder with prompt "{prompt}")'
                proc = subprocess.run(
                    ["osascript", "-e", script],
                    capture_output=True,
                    text=True,
                    timeout=55,
                    check=False,
                )
                if proc.returncode != 0:
                    stderr = (proc.stderr or "").lower()
                    if "cancel" in stderr or "-128" in stderr:
                        cancelled = True
                    else:
                        return {
                            "ok": False,
                            "error_code": "gui_picker_unavailable",
                            "message": "无法打开系统文件夹选择窗口，请手动输入目录路径。",
                        }
                else:
                    picked = (proc.stdout or "").strip()
                    if len(picked) > 1:
                        picked = picked.rstrip("/")
            elif os.name == "nt":
                ps_cmd = (
                    "Add-Type -AssemblyName System.Windows.Forms; "
                    "$owner = New-Object System.Windows.Forms.Form; $owner.TopMost = $true; "
                    "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
                    f"$dlg.Description = '{prompt}'; "
                    "$dlg.ShowNewFolderButton = $true; "
                    "try { "
                    "  if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { "
                    "    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
                    "    Write-Output $dlg.SelectedPath "
                    "  } else { exit 2 } "
                    "} finally { $dlg.Dispose(); $owner.Dispose() }"
                )
                proc = subprocess.run(
                    ["powershell", "-NoProfile", "-STA", "-Command", ps_cmd],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=55,
                    check=False,
                )
                if proc.returncode == 2:
                    cancelled = True
                elif proc.returncode != 0:
                    return {
                        "ok": False,
                        "error_code": "gui_picker_unavailable",
                        "message": "无法打开系统文件夹选择窗口，请手动输入目录路径。",
                    }
                else:
                    picked = (proc.stdout or "").strip()
                    if not re.fullmatch(r"[A-Za-z]:[\\/]+", picked):
                        picked = picked.rstrip("\\/")
            else:
                return {
                    "ok": False,
                    "error_code": "gui_picker_unavailable",
                    "message": "当前电脑环境不支持图形文件夹选择，请手动输入目录路径。",
                }
        except subprocess.TimeoutExpired:
            return {"ok": True, "cancelled": True, "path": ""}

        if cancelled or not picked:
            return {"ok": True, "cancelled": True, "path": ""}
        if len(picked) > 512 or any(ord(c) < 32 or ord(c) == 127 for c in picked):
            raise RuntimeError("invalid_reports_dir")
        if re.fullmatch(r"[A-Za-z]:", picked):
            picked = picked + "\\"
        cand = Path(picked).expanduser()
        if _is_symlink_or_reparse(cand) or not cand.exists() or not cand.is_dir():
            raise RuntimeError("invalid_reports_dir")
        return {"ok": True, "cancelled": False, "path": str(cand.resolve())}

    def execute_self_update(self) -> dict[str, Any]:
        base_url = self.bridge_url or os.environ.get("RWB_BRIDGE_URL", "").strip()
        token = self.bridge_token or os.environ.get("RWB_BRIDGE_TOKEN", "").strip()
        if not base_url or not token:
            raise RuntimeError("bridge_config_missing")
        res = perform_self_update(
            self.rwb_home,
            base_url,
            token,
            restart_daemon=False,
        )
        if not res.get("ok"):
            raise RuntimeError(str(res.get("error") or "self_update_failed"))
        if res.get("updated"):
            self.pending_restart = True
        return res

    def execute_config_list(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        raw_source = query_payload.get("source_id")
        source_id = (
            str(raw_source).strip() if isinstance(raw_source, str) and raw_source.strip() else None
        )
        summaries = self.config_store.list_summaries(source_id=source_id)
        return {
            "ok": True,
            "client_version": BRIDGE_CLIENT_VERSION,
            "sources": summaries,
            "ready_sources": self.detect_sources(),
        }

    def execute_config_save(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        source_id = query_payload.get("source_id")
        payload = query_payload.get("payload")
        if not isinstance(payload, dict):
            raise RuntimeError("invalid_configuration_payload")  # noqa: TRY004
        canonical = _canonical_config_source(source_id)
        summary = self.config_store.save(canonical, payload)
        return {
            "ok": True,
            "source_id": canonical,
            "configuration": summary,
            "sources": self.config_store.list_summaries(),
            "ready_sources": self.detect_sources(),
        }

    def execute_config_delete(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        canonical = _canonical_config_source(query_payload.get("source_id"))
        deleted = self.config_store.delete(canonical)
        return {
            "ok": True,
            "deleted": deleted,
            "source_id": canonical,
            "sources": self.config_store.list_summaries(),
            "ready_sources": self.detect_sources(),
        }

    def _probe_mcp_endpoint(self, endpoint: str, token: str, source_id: str) -> dict[str, Any]:
        started = time.perf_counter()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }
        init_body = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "rwb-data-bridge", "version": BRIDGE_CLIENT_VERSION},
            },
        }
        try:
            status_code, resp_headers, raw = _http_json_request(
                endpoint, method="POST", headers=headers, body=init_body, timeout=10.0
            )
        except (urllib.error.URLError, TimeoutError, OSError):
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": "upstream_unreachable",
                "message": "本机无法连接远程 MCP 端点，请检查网络与代理设置",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        if status_code in {401, 403}:
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": "auth_rejected",
                "message": "API Key 鉴权未通过，请核对本机配置的密钥",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        if status_code >= 400:
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": f"upstream_http_{status_code}",
                "message": f"远程 MCP 返回 HTTP {status_code}",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        parsed = _parse_mcp_json_payload(raw)
        if not parsed or "error" in parsed:
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": "mcp_handshake_failed",
                "message": "MCP 握手响应异常",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        session_id = resp_headers.get("mcp-session-id")
        list_headers = dict(headers)
        if session_id:
            list_headers["Mcp-Session-Id"] = session_id
        tool_count = 0
        try:
            l_status, _, l_raw = _http_json_request(
                endpoint,
                method="POST",
                headers=list_headers,
                body={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                timeout=10.0,
            )
            if l_status < 400:
                l_parsed = _parse_mcp_json_payload(l_raw) or {}
                tools = ((l_parsed.get("result") or {}).get("tools")) or []
                if isinstance(tools, list):
                    tool_count = len(tools)
        except (urllib.error.URLError, TimeoutError, OSError):
            pass
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        return {
            "ok": True,
            "source_id": source_id,
            "status": "ok",
            "health": "healthy",
            "failure_code": None,
            "message": (
                f"本机 MCP 握手通过（发现 {tool_count} 个工具）"
                if tool_count
                else "本机 MCP 握手通过"
            ),
            "duration_ms": duration_ms,
            "authorization_check": {
                "status": "verified",
                "tool_count": tool_count,
                "checked_at": datetime.now(timezone.utc).isoformat(),  # noqa: UP017
            },
        }

    def _probe_ths(self, secret: str) -> dict[str, Any]:
        started = time.perf_counter()
        access_token = ""
        refresh_token = ""
        raw = secret.strip()
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    access_token = str(parsed.get("access_token") or "").strip()
                    refresh_token = str(parsed.get("refresh_token") or "").strip()
            except json.JSONDecodeError:
                refresh_token = raw
        else:
            refresh_token = raw
        try:
            if access_token:
                status_code, _, body = _http_json_request(
                    _THS_LIMIT_ENDPOINT,
                    method="GET",
                    headers={"access_token": access_token},
                    timeout=10.0,
                )
            elif refresh_token:
                status_code, _, body = _http_json_request(
                    _THS_TOKEN_ENDPOINT,
                    method="POST",
                    headers={"refresh_token": refresh_token},
                    body={},
                    timeout=10.0,
                )
            else:
                return {
                    "ok": True,
                    "source_id": "ext_ths",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置同花顺 Refresh Token",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
        except (urllib.error.URLError, TimeoutError, OSError):
            return {
                "ok": True,
                "source_id": "ext_ths",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "upstream_unreachable",
                "message": "本机无法连接同花顺 QuantAPI 接口",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        payload = {}
        try:
            parsed_resp = json.loads(body.decode("utf-8", errors="replace"))
            if isinstance(parsed_resp, dict):
                payload = parsed_resp
        except json.JSONDecodeError:
            pass
        errcode = payload.get("errorcode")
        ok_resp = status_code == 200 and (errcode in {None, 0, "0"})
        if not ok_resp:
            return {
                "ok": True,
                "source_id": "ext_ths",
                "status": "failed",
                "health": "unavailable",
                "failure_code": (
                    "auth_rejected"
                    if status_code in {401, 403} or errcode
                    else f"upstream_http_{status_code}"
                ),
                "message": "同花顺凭证校验未通过，请检查 Refresh Token 是否有效",
                "duration_ms": duration_ms,
            }
        return {
            "ok": True,
            "source_id": "ext_ths",
            "status": "ok",
            "health": "healthy",
            "failure_code": None,
            "message": "同花顺 QuantAPI 本机验权通过",
            "duration_ms": duration_ms,
            "authorization_check": {
                "status": "verified",
                "checked_at": datetime.now(timezone.utc).isoformat(),  # noqa: UP017
            },
        }

    def _probe_tushare(self, token: str) -> dict[str, Any]:
        started = time.perf_counter()
        try:
            status_code, _, body = _http_json_request(
                "https://api.tushare.pro",
                method="POST",
                body={
                    "api_name": "trade_cal",
                    "token": token,
                    "params": {"exchange": "SSE", "start_date": "20250102", "end_date": "20250102"},
                    "fields": "exchange,cal_date,is_open",
                },
                timeout=10.0,
            )
        except (urllib.error.URLError, TimeoutError, OSError):
            return {
                "ok": True,
                "source_id": "tushare",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "upstream_unreachable",
                "message": "本机无法连接 Tushare Pro 接口，请检查网络",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        payload: dict[str, Any] | None = None
        try:
            parsed = json.loads(body.decode("utf-8", errors="replace"))
            if isinstance(parsed, dict):
                payload = parsed
        except json.JSONDecodeError:
            payload = None
        if status_code in {401, 403}:
            return {
                "ok": True,
                "source_id": "tushare",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "auth_rejected",
                "message": "Tushare Token 校验未通过或权限不足",
                "duration_ms": duration_ms,
            }
        if status_code == 429:
            return {
                "ok": True,
                "source_id": "tushare",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "vendor_rate_limited",
                "message": "Tushare 接口触发限流或额度不足",
                "duration_ms": duration_ms,
            }
        if status_code != 200:
            return {
                "ok": True,
                "source_id": "tushare",
                "status": "failed",
                "health": "unavailable",
                "failure_code": f"upstream_http_{status_code}",
                "message": f"Tushare 接口返回 HTTP {status_code}",
                "duration_ms": duration_ms,
            }
        if payload is None:
            return {
                "ok": True,
                "source_id": "tushare",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "vendor_schema_invalid",
                "message": "Tushare 接口返回了非 JSON 响应（可能被网络代理拦截）",
                "duration_ms": duration_ms,
            }
        code = payload.get("code")
        if isinstance(code, bool) or code not in {0, "0"}:
            if not isinstance(code, bool) and code in {40101, "40101", 40203, "40203"}:
                failure_code = "auth_rejected"
                msg = "Tushare Token 校验未通过或权限不足"
            elif not isinstance(code, bool) and code in {40204, "40204"}:
                failure_code = "vendor_rate_limited"
                msg = "Tushare 接口触发频次限制或积分额度不足"
            else:
                failure_code = "vendor_schema_invalid"
                msg = "Tushare 接口返回异常响应"
            return {
                "ok": True,
                "source_id": "tushare",
                "status": "failed",
                "health": "unavailable",
                "failure_code": failure_code,
                "message": msg,
                "duration_ms": duration_ms,
            }
        if not isinstance(payload.get("data"), dict):
            return {
                "ok": True,
                "source_id": "tushare",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "vendor_schema_invalid",
                "message": "Tushare 接口返回数据结构异常",
                "duration_ms": duration_ms,
            }
        return {
            "ok": True,
            "source_id": "tushare",
            "status": "ok",
            "health": "healthy",
            "failure_code": None,
            "message": "Tushare Pro 本机连通校验通过",
            "duration_ms": duration_ms,
        }

    def _probe_web_search(self, source_id: str, api_key: str) -> dict[str, Any]:
        started = time.perf_counter()
        if source_id == "bocha":
            url = "https://api.bochaai.com/v1/web-search"
            headers = {"Authorization": f"Bearer {api_key}"}
            req_body: dict[str, Any] = {"query": "A股 沪深300", "count": 1, "summary": True}
            label = "博查搜索"
        else:
            url = "https://api.tavily.com/search"
            headers = {}
            req_body = {
                "api_key": api_key,
                "query": "global financial markets",
                "max_results": 1,
                "search_depth": "basic",
                "include_answer": False,
            }
            label = "Tavily"
        try:
            status_code, _, body = _http_json_request(
                url,
                method="POST",
                headers=headers,
                body=req_body,
                timeout=10.0,
            )
        except (urllib.error.URLError, TimeoutError, OSError):
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": "upstream_unreachable",
                "message": f"本机无法连接 {label} 接口，请检查网络",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        if status_code in {401, 403}:
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": "auth_rejected",
                "message": f"{label} API Key 鉴权未通过",
                "duration_ms": duration_ms,
            }
        if status_code == 429:
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": "vendor_rate_limited",
                "message": f"{label} 额度已耗尽或触发限流",
                "duration_ms": duration_ms,
            }
        if status_code != 200:
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": f"upstream_http_{status_code}",
                "message": f"{label} 接口返回 HTTP {status_code}",
                "duration_ms": duration_ms,
            }
        try:
            payload = json.loads(body.decode("utf-8", errors="replace"))
        except json.JSONDecodeError:
            payload = None
        if not isinstance(payload, dict):
            return {
                "ok": True,
                "source_id": source_id,
                "status": "failed",
                "health": "unavailable",
                "failure_code": "vendor_schema_invalid",
                "message": f"{label} 返回了非 JSON 响应（可能被网络代理拦截）",
                "duration_ms": duration_ms,
            }
        if source_id == "bocha":
            code = payload.get("code")
            if code is not None and (isinstance(code, bool) or code not in {200, "200", 0, "0"}):
                if not isinstance(code, bool) and code in {401, "401", 403, "403"}:
                    return {
                        "ok": True,
                        "source_id": source_id,
                        "status": "failed",
                        "health": "unavailable",
                        "failure_code": "auth_rejected",
                        "message": f"{label} API Key 鉴权未通过",
                        "duration_ms": duration_ms,
                    }
                if not isinstance(code, bool) and code in {429, "429"}:
                    return {
                        "ok": True,
                        "source_id": source_id,
                        "status": "failed",
                        "health": "unavailable",
                        "failure_code": "vendor_rate_limited",
                        "message": f"{label} 额度已耗尽或触发限流",
                        "duration_ms": duration_ms,
                    }
                return {
                    "ok": True,
                    "source_id": source_id,
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "vendor_schema_invalid",
                    "message": f"{label} 接口返回异常状态",
                    "duration_ms": duration_ms,
                }
            data_node = payload.get("data") if isinstance(payload.get("data"), dict) else payload
            web_pages = data_node.get("webPages") if isinstance(data_node, dict) else None
            if not isinstance(web_pages, dict) or not isinstance(web_pages.get("value"), list):
                return {
                    "ok": True,
                    "source_id": source_id,
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "vendor_schema_invalid",
                    "message": f"{label} 返回数据结构异常",
                    "duration_ms": duration_ms,
                }
        else:
            if not isinstance(payload.get("results"), list):
                return {
                    "ok": True,
                    "source_id": source_id,
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "vendor_schema_invalid",
                    "message": f"{label} 返回数据结构异常",
                    "duration_ms": duration_ms,
                }
        return {
            "ok": True,
            "source_id": source_id,
            "status": "ok",
            "health": "healthy",
            "failure_code": None,
            "message": f"{label} 联网搜索本机验权通过",
            "duration_ms": duration_ms,
        }

    def _probe_gsdatabase(self, record: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        accounts = [
            a
            for a in (record.get("accounts") or [])
            if isinstance(a, dict) and a.get("username") and a.get("password")
        ]
        if not accounts:
            return {
                "ok": True,
                "source_id": "gsdatabase",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "credential_missing",
                "message": "尚未配置国盛金工账号与密码",
                "duration_ms": 0.0,
            }
        acc = accounts[0]
        try:
            status_code, _, _body = _http_json_request(
                f"{_GSDATABASE_BASE_URL}/auth/login",
                method="POST",
                body={"username": acc["username"], "password": acc["password"]},
                timeout=10.0,
            )
        except (urllib.error.URLError, TimeoutError, OSError):
            return {
                "ok": True,
                "source_id": "gsdatabase",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "upstream_unreachable",
                "message": "本机无法连接国盛金工 GSDatabase 服务",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        if status_code in {401, 403}:
            return {
                "ok": True,
                "source_id": "gsdatabase",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "auth_rejected",
                "message": "国盛金工账号或密码校验失败",
                "duration_ms": duration_ms,
            }
        if status_code >= 400:
            return {
                "ok": True,
                "source_id": "gsdatabase",
                "status": "failed",
                "health": "unavailable",
                "failure_code": f"upstream_http_{status_code}",
                "message": f"国盛金工接口返回 HTTP {status_code}",
                "duration_ms": duration_ms,
            }
        return {
            "ok": True,
            "source_id": "gsdatabase",
            "status": "ok",
            "health": "healthy",
            "failure_code": None,
            "message": "国盛金工 GSDatabase 本机登录验证通过",
            "duration_ms": duration_ms,
        }

    def _probe_mysql(self, record: dict[str, Any]) -> dict[str, Any]:
        started = time.perf_counter()
        if (
            not record
            or not record.get("host")
            or not record.get("user")
            or not record.get("password")
        ):
            return {
                "ok": True,
                "source_id": "mysql",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "credential_missing",
                "message": "尚未配置 MySQL 连接参数与密码",
                "duration_ms": 0.0,
            }
        if not _module_available("pymysql"):
            return {
                "ok": True,
                "source_id": "mysql",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "mysql_dependency_missing",
                "message": "本机桥接环境未安装 pymysql（请运行 pip install pymysql）",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        pymysql = importlib.import_module("pymysql")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = None
        try:
            conn = pymysql.connect(
                host=str(record["host"]),
                port=int(record.get("port") or 3306),
                user=str(record["user"]),
                password=str(record["password"]),
                charset=str(record.get("charset") or "utf8mb4"),
                connect_timeout=8,
                read_timeout=8,
                write_timeout=8,
                ssl=ctx,
            )
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        except Exception:  # noqa: BLE001 - never leak DB password or raw DSN
            return {
                "ok": True,
                "source_id": "mysql",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "mysql_connect_failed",
                "message": "本机连接 MySQL 失败，请核对地址、端口、账号与白名单",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:  # noqa: BLE001
                    log.debug("mysql_probe_close_ignored")
        return {
            "ok": True,
            "source_id": "mysql",
            "status": "ok",
            "health": "healthy",
            "failure_code": None,
            "message": "MySQL 本机只读连通性检测通过",
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        }

    def execute_source_probe(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        raw_source = str(query_payload.get("source_id") or "").strip().lower()
        started = time.perf_counter()
        if not raw_source or not _CONFIG_SOURCE_ID_RE.fullmatch(raw_source):
            raise RuntimeError("invalid_source_id")
        canonical = CONFIG_SOURCE_ALIASES.get(raw_source, raw_source)

        if canonical == "wind":
            if self._wind_standalone_ready():
                return {
                    "ok": True,
                    "source_id": "wind",
                    "status": "ok",
                    "health": "healthy",
                    "failure_code": None,
                    "message": "WindPy 终端已连接",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            if _module_available("WindPy"):
                return {
                    "ok": True,
                    "source_id": "wind",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "wind_not_logged_in",
                    "message": "请先在电脑上打开并登录 Wind 终端",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            return {
                "ok": True,
                "source_id": "wind",
                "status": "failed",
                "health": "unavailable",
                "failure_code": "wind_dependency_missing",
                "message": "本机 Python 未检测到 WindPy",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }

        if canonical == "tinysoft":
            token = self.config_store.read_single_secret("tinysoft")
            if not token:
                return {
                    "ok": True,
                    "source_id": "tinysoft",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置天软 CJ_KEY",
                    "duration_ms": 0.0,
                }
            if not _module_available("cjpy"):
                return {
                    "ok": True,
                    "source_id": "tinysoft",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "tinysoft_dependency_missing",
                    "message": "天软组件未安装，请点击「更新」或运行 rwb update 自动补齐",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            try:
                cjpy = importlib.import_module("cjpy")
                client = cjpy.Client(token) if hasattr(cjpy, "Client") else None
                if client is None:
                    raise RuntimeError("tinysoft_client_unavailable")
                return {
                    "ok": True,
                    "source_id": "tinysoft",
                    "status": "ok",
                    "health": "healthy",
                    "failure_code": None,
                    "message": "天软 cjpy 与本机密钥已就绪",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }
            except Exception:  # noqa: BLE001
                return {
                    "ok": True,
                    "source_id": "tinysoft",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "tinysoft_probe_failed",
                    "message": "天软客户端初始化失败，请检查密钥与网络",
                    "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                }

        if canonical == "ext_finance_mcp":
            token = self.config_store.read_single_secret("ext_finance_mcp")
            if not token:
                return {
                    "ok": True,
                    "source_id": "ext_finance_mcp",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置华安基金 MCP API Key",
                    "duration_ms": 0.0,
                }
            return self._probe_mcp_endpoint(_FINANCE_MCP_ENDPOINT, token, "ext_finance_mcp")

        if canonical == "ext_gjresearch":
            token = self.config_store.read_single_secret("ext_gjresearch")
            if not token:
                return {
                    "ok": True,
                    "source_id": "ext_gjresearch",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置国金证券 MCP API Key",
                    "duration_ms": 0.0,
                }
            return self._probe_mcp_endpoint(_GJRESEARCH_MCP_ENDPOINT, token, "ext_gjresearch")

        if canonical == "ext_ths":
            secret = self.config_store.read_single_secret("ext_ths")
            if not secret:
                return {
                    "ok": True,
                    "source_id": "ext_ths",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置同花顺 Refresh Token",
                    "duration_ms": 0.0,
                }
            return self._probe_ths(secret)

        if canonical == "tushare":
            token = self.config_store.read_single_secret("tushare")
            if not token:
                return {
                    "ok": True,
                    "source_id": "tushare",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置 Tushare Token",
                    "duration_ms": 0.0,
                }
            return self._probe_tushare(token)

        if canonical in {"tavily", "bocha"}:
            api_key = self.config_store.read_single_secret(canonical)
            if not api_key:
                return {
                    "ok": True,
                    "source_id": canonical,
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": f"尚未配置 {'博查搜索' if canonical == 'bocha' else 'Tavily'} API Key",
                    "duration_ms": 0.0,
                }
            return self._probe_web_search(canonical, api_key)

        if canonical == "gsdatabase":
            return self._probe_gsdatabase(self.config_store.read_secret_record("gsdatabase") or {})

        if canonical == "mysql":
            return self._probe_mysql(self.config_store.read_secret_record("mysql") or {})

        if canonical == "zhiqiu":
            record = self.config_store.read_secret_record("zhiqiu") or {}
            accounts = [
                a
                for a in (record.get("accounts") or [])
                if isinstance(a, dict) and a.get("username") and a.get("password")
            ]
            if not accounts:
                return {
                    "ok": True,
                    "source_id": raw_source,
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置知丘账号池",
                    "duration_ms": 0.0,
                }
            try:
                status_code, _, _ = _http_json_request(_ZHIQIU_HOME_URL, method="GET", timeout=8.0)
                reachable = 200 <= status_code < 400
            except (urllib.error.URLError, TimeoutError, OSError):
                reachable = False
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            if not reachable:
                return {
                    "ok": True,
                    "source_id": raw_source,
                    "status": "degraded",
                    "health": "degraded",
                    "failure_code": "upstream_unreachable",
                    "message": f"已保存 {len(accounts)} 个知丘账号，但当前网络暂未连通 kanzhiqiu.com",
                    "duration_ms": duration_ms,
                }
            return {
                "ok": True,
                "source_id": raw_source,
                "status": "ok",
                "health": "healthy",
                "failure_code": None,
                "message": f"知丘本机账号池已就绪（{len(accounts)} 个账号，网络连通）",
                "duration_ms": duration_ms,
            }

        if canonical == "ext_cicc":
            secret = self.config_store.read_single_secret("ext_cicc")
            if not secret:
                return {
                    "ok": True,
                    "source_id": "ext_cicc",
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未配置中金点睛密钥",
                    "duration_ms": 0.0,
                }
            app_id = ""
            app_secret = ""
            if secret.startswith("{"):
                try:
                    parsed = json.loads(secret)
                    if isinstance(parsed, dict):
                        app_id = str(parsed.get("app_id") or "").strip()
                        app_secret = str(parsed.get("app_secret") or "").strip()
                except json.JSONDecodeError:
                    pass
            if app_id and app_secret:
                try:
                    form = urllib.parse.urlencode(
                        {
                            "grant_type": "client_credentials",
                            "client_id": app_id,
                            "client_secret": app_secret,
                        }
                    ).encode("utf-8")
                    status_code, _, _ = _http_json_request(
                        _CICC_TOKEN_ENDPOINT,
                        method="POST",
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                        body=form,
                        timeout=10.0,
                    )
                    if status_code == 200:
                        return {
                            "ok": True,
                            "source_id": "ext_cicc",
                            "status": "ok",
                            "health": "healthy",
                            "failure_code": None,
                            "message": "中金点睛 OAuth2 本机验权通过",
                            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        }
                    if status_code in {401, 403}:
                        return {
                            "ok": True,
                            "source_id": "ext_cicc",
                            "status": "failed",
                            "health": "unavailable",
                            "failure_code": "auth_rejected",
                            "message": "中金点睛 AppID/Secret 鉴权未通过",
                            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        }
                except (urllib.error.URLError, TimeoutError, OSError):
                    pass
            return {
                "ok": True,
                "source_id": "ext_cicc",
                "status": "degraded",
                "health": "degraded",
                "failure_code": "not_live_verified",
                "message": "中金点睛密钥已保存在本机（未完成实时令牌交换）",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }

        if canonical in {"ext_daole", "ext_tikhub", "bing"}:
            secret = self.config_store.read_single_secret(canonical)
            if not secret:
                return {
                    "ok": True,
                    "source_id": canonical,
                    "status": "failed",
                    "health": "unavailable",
                    "failure_code": "credential_missing",
                    "message": "尚未在本机配置该数据源密钥",
                    "duration_ms": 0.0,
                }
            return {
                "ok": True,
                "source_id": canonical,
                "status": "degraded",
                "health": "degraded",
                "failure_code": "not_live_verified",
                "message": "密钥已保存在本机，将在首次查询时由本机直连验证",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }

        ready = set(self.detect_sources())
        if raw_source in ready:
            return {
                "ok": True,
                "source_id": raw_source,
                "status": "ok",
                "health": "healthy",
                "failure_code": None,
                "message": "本机数据源已就绪",
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
            }
        return {
            "ok": True,
            "source_id": raw_source,
            "status": "degraded",
            "health": "degraded",
            "failure_code": "source_not_ready_locally",
            "message": "该公开源将按需由本机桥接执行（二期全量迁移中）",
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        }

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
        base_connections = MySQLConnectionStore(self.data_home) if self.data_home.exists() else None
        connections = _LocalBridgeConnectionAdapter(self.config_store, base_connections)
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
        source = str(query_payload.get("source") or "auto").strip().lower()
        if source == "wind":
            return self._execute_windpy_standalone(query_payload)
        if source == "tinysoft":
            return self._execute_tinysoft_standalone(query_payload)
        if source == "eastmoney_fund":
            return self._execute_eastmoney_fund_standalone(query_payload)
        if source == "cls":
            return self._execute_cls_standalone(query_payload)
        if source == "mysql":
            return self._execute_mysql_standalone(query_payload)
        if source in {"ext_finance_mcp", "ext_gjresearch"}:
            return self._execute_mcp_standalone(source, query_payload)
        if source == "gsdatabase":
            return self._execute_gsdatabase_standalone(query_payload)
        if source == "ext_ths":
            return self._execute_ths_standalone(query_payload)
        if source in {"zhiqiu", "zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"}:
            return self._execute_zhiqiu_standalone(query_payload)
        if source in {"ext_daole", "ext_tikhub", "ext_cicc"}:
            return self._execute_commercial_http_standalone(source, query_payload)
        if source == "akshare":
            return self._execute_akshare_standalone(query_payload)
        if source == "baostock":
            return self._execute_baostock_standalone(query_payload)
        if source == "tushare":
            return self._execute_tushare_standalone(query_payload)
        if source in {"tavily", "bocha"}:
            return self._execute_web_search_standalone(source, query_payload)
        raise RuntimeError(f"standalone_source_unsupported:{source}")

    def _execute_tushare_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        token = self.config_store.read_single_secret("tushare")
        if not token:
            raise RuntimeError("tushare_not_configured")
        capability = str(query_payload.get("capability") or "")
        params = query_payload.get("parameters") or {}
        if capability == "search_assets":
            api_name = "stock_basic"
            ts_params: dict[str, Any] = {"list_status": "L"}
            fields = "ts_code,symbol,name,area,industry,market,exchange,list_date"
        elif capability == "trading_calendar":
            api_name = "trade_cal"
            ts_params = {
                "exchange": "SSE",
                "start_date": str(params.get("start_date") or "").replace("-", ""),
                "end_date": str(params.get("end_date") or "").replace("-", ""),
            }
            fields = "exchange,cal_date,is_open"
        elif capability == "market_bars":
            api_name = "daily"
            ts_params = {
                "ts_code": str(params.get("asset") or "").upper(),
                "start_date": str(params.get("start_date") or "").replace("-", ""),
                "end_date": str(params.get("end_date") or "").replace("-", ""),
            }
            fields = "ts_code,trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount"
        elif capability == "financials":
            api_name = "fina_indicator"
            ts_params = {"ts_code": str(params.get("asset") or "").upper()}
            periods = params.get("periods")
            if isinstance(periods, list) and len(periods) == 1:
                ts_params["period"] = str(periods[0]).replace("-", "")
            fields = (
                "ts_code,ann_date,end_date,eps,bps,roe,roa,"
                "grossprofit_margin,netprofit_margin,debt_to_assets,current_ratio"
            )
        else:
            raise RuntimeError(f"tushare_capability_unsupported:{capability}")
        status_code, _, body = _http_json_request(
            "https://api.tushare.pro",
            method="POST",
            body={"api_name": api_name, "token": token, "params": ts_params, "fields": fields},
            timeout=15.0,
        )
        if status_code in {401, 403}:
            raise RuntimeError("vendor_auth_failed")
        if status_code == 429:
            raise RuntimeError("vendor_rate_limited")
        if status_code != 200:
            raise RuntimeError(f"tushare_http_{status_code}")
        try:
            payload = json.loads(body.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise RuntimeError("vendor_schema_invalid") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("vendor_schema_invalid")  # noqa: TRY004
        code = payload.get("code")
        if isinstance(code, bool) or code not in {0, "0"}:
            if not isinstance(code, bool) and code in {40101, "40101"}:
                raise RuntimeError("vendor_auth_failed")
            if not isinstance(code, bool) and code in {40203, "40203"}:
                raise RuntimeError("vendor_permission_denied")
            if not isinstance(code, bool) and code in {40204, "40204"}:
                raise RuntimeError("vendor_rate_limited")
            raise RuntimeError("tushare_api_error")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise RuntimeError("vendor_schema_invalid")  # noqa: TRY004
        cols = data.get("fields") if isinstance(data.get("fields"), list) else []
        items = data.get("items") if isinstance(data.get("items"), list) else []
        result_fields: dict[str, Any] = {}
        result_metadata: dict[str, Any] = {}
        if capability == "search_assets":
            needle = str(params.get("query") or "").strip().lower()
            rows: list[dict[str, Any]] = []
            for raw_item in items:
                if not isinstance(raw_item, list) or len(raw_item) != len(cols):
                    continue
                r = dict(zip(cols, raw_item, strict=False))
                ts_code_s = str(r.get("ts_code") or "")
                symbol_s = str(r.get("symbol") or "")
                name_s = str(r.get("name") or "")
                if (
                    needle
                    and needle not in ts_code_s.lower()
                    and needle not in symbol_s.lower()
                    and needle not in name_s.lower()
                ):
                    continue
                rows.append(
                    {
                        "asset": ts_code_s,
                        "code": symbol_s,
                        "name": name_s,
                        "market": str(r.get("market") or "CN"),
                        "exchange": str(r.get("exchange") or ""),
                        "industry": str(r.get("industry") or ""),
                    }
                )
                if len(rows) >= MAX_ROWS:
                    break
        else:
            records = [
                dict(zip(cols, r, strict=False))
                for r in items[:MAX_ROWS]
                if isinstance(r, list) and len(r) == len(cols)
            ]
            if capability == "trading_calendar":
                rows = sorted(
                    (
                        {
                            "date": _format_tushare_date(d),
                            "is_open": str(r.get("is_open") or "0") == "1",
                            "market": "CN",
                            "exchange": str(r.get("exchange") or "SSE"),
                        }
                        for r in records
                        for d in (str(r.get("cal_date") or "").strip(),)
                        if d
                    ),
                    key=lambda x: x["date"],
                )
            elif capability == "market_bars":
                result_fields = {
                    "open": {"unit": "currency_per_share", "currency": "CNY"},
                    "high": {"unit": "currency_per_share", "currency": "CNY"},
                    "low": {"unit": "currency_per_share", "currency": "CNY"},
                    "close": {"unit": "currency_per_share", "currency": "CNY"},
                    "prev_close": {"unit": "currency_per_share", "currency": "CNY"},
                    "change": {"unit": "currency_per_share", "currency": "CNY"},
                    "pct_change": {"unit": "percent"},
                    "volume": {"unit": "share"},
                    "turnover": {"unit": "currency", "currency": "CNY"},
                }
                result_metadata = {"adjustment": "none", "frequency": "daily"}
                rows = sorted(
                    (
                        {
                            "date": _format_tushare_date(d),
                            "asset": str(r.get("ts_code") or ""),
                            "open": r.get("open"),
                            "high": r.get("high"),
                            "low": r.get("low"),
                            "close": r.get("close"),
                            "prev_close": r.get("pre_close"),
                            "change": r.get("change"),
                            "pct_change": r.get("pct_chg"),
                            "volume": _safe_float_scaled(r.get("vol"), 100.0),
                            "turnover": _safe_float_scaled(r.get("amount"), 1000.0),
                        }
                        for r in records
                        for d in (str(r.get("trade_date") or "").strip(),)
                        if d
                    ),
                    key=lambda x: x["date"],
                )
            else:
                periods_param = params.get("periods")
                period_filter: set[str] | None = None
                period_limit: int | None = None
                if isinstance(periods_param, list) and periods_param:
                    period_filter = {
                        _format_tushare_date(str(p).replace("-", ""))
                        for p in periods_param
                        if str(p).strip()
                    }
                elif (
                    isinstance(periods_param, int)
                    and not isinstance(periods_param, bool)
                    and periods_param > 0
                ):
                    period_limit = periods_param
                rows = sorted(
                    (
                        {
                            "asset": str(r.get("ts_code") or ""),
                            "ann_date": _format_tushare_date(r.get("ann_date")),
                            "end_date": _format_tushare_date(r.get("end_date")),
                            "eps": r.get("eps"),
                            "bps": r.get("bps"),
                            "roe": r.get("roe"),
                            "roa": r.get("roa"),
                            "grossprofit_margin": r.get("grossprofit_margin"),
                            "netprofit_margin": r.get("netprofit_margin"),
                            "debt_to_assets": r.get("debt_to_assets"),
                            "current_ratio": r.get("current_ratio"),
                        }
                        for r in records
                    ),
                    key=lambda x: x["end_date"],
                    reverse=True,
                )
                if period_filter:
                    rows = [r for r in rows if r["end_date"] in period_filter]
                elif period_limit is not None:
                    rows = rows[:period_limit]
        return {
            "status": "complete" if rows else "empty",
            "rows": rows,
            "source_url": "https://api.tushare.pro",
            "pages_fetched": 1,
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": result_fields,
            "as_of": datetime.now(timezone.utc).isoformat(),  # noqa: UP017
            "provider_id": "tushare",
            "metadata": result_metadata,
        }

    def _execute_web_search_standalone(
        self, source: str, query_payload: dict[str, Any]
    ) -> dict[str, Any]:
        api_key = self.config_store.read_single_secret(source)
        if not api_key:
            raise RuntimeError(f"{source}_not_configured")
        params = query_payload.get("parameters") or {}
        q = str(params.get("query") or "").strip()
        if not q or len(q) > 500:
            raise RuntimeError("invalid_query")
        raw_limit = params.get("limit")
        if raw_limit is None or raw_limit == "":
            limit = 8
        elif isinstance(raw_limit, bool):
            raise RuntimeError("invalid_query")
        else:
            try:
                limit = max(1, min(int(raw_limit), 20))
            except (TypeError, ValueError) as exc:
                raise RuntimeError("invalid_query") from exc
        if source == "bocha":
            url = "https://api.bochaai.com/v1/web-search"
            headers = {"Authorization": f"Bearer {api_key}"}
            req_body: dict[str, Any] = {"query": q, "count": limit, "summary": True}
        else:
            url = "https://api.tavily.com/search"
            headers = {}
            req_body = {
                "api_key": api_key,
                "query": q,
                "max_results": limit,
                "search_depth": "basic",
                "include_answer": False,
            }
        status_code, _, body = _http_json_request(
            url, method="POST", headers=headers, body=req_body, timeout=15.0
        )
        if status_code in {401, 403}:
            raise RuntimeError("vendor_auth_failed")
        if status_code == 429:
            raise RuntimeError("vendor_rate_limited")
        if status_code != 200:
            raise RuntimeError(f"{source}_http_{status_code}")
        try:
            payload = json.loads(body.decode("utf-8", errors="replace"))
        except json.JSONDecodeError as exc:
            raise RuntimeError("vendor_schema_invalid") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("vendor_schema_invalid")  # noqa: TRY004
        rows: list[dict[str, Any]] = []
        if source == "bocha":
            code = payload.get("code")
            if code is not None and (isinstance(code, bool) or code not in {200, "200", 0, "0"}):
                if not isinstance(code, bool) and code in {401, "401", 403, "403"}:
                    raise RuntimeError("vendor_auth_failed")
                if not isinstance(code, bool) and code in {429, "429"}:
                    raise RuntimeError("vendor_rate_limited")
                raise RuntimeError("bocha_api_error")
            data_node = payload.get("data") if isinstance(payload.get("data"), dict) else payload
            web_pages = data_node.get("webPages") if isinstance(data_node, dict) else None
            if not isinstance(web_pages, dict) or not isinstance(web_pages.get("value"), list):
                raise RuntimeError("vendor_schema_invalid")
            items = web_pages.get("value") or []
            for item in items[:limit]:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "provider": "bocha",
                        "title": str(item.get("name") or item.get("title") or "").strip(),
                        "url": _safe_http_url(item.get("url")),
                        "snippet": str(item.get("summary") or item.get("snippet") or "").strip(),
                        "site_name": str(item.get("siteName") or "").strip() or None,
                        "published_at": str(
                            item.get("datePublished") or item.get("dateLastCrawled") or ""
                        ).strip()
                        or None,
                    }
                )
        else:
            results = payload.get("results")
            if not isinstance(results, list):
                raise RuntimeError("vendor_schema_invalid")
            for item in results[:limit]:
                if not isinstance(item, dict):
                    continue
                rows.append(
                    {
                        "provider": "tavily",
                        "title": str(item.get("title") or "").strip(),
                        "url": _safe_http_url(item.get("url")),
                        "snippet": str(item.get("content") or item.get("snippet") or "").strip(),
                        "published_at": str(item.get("published_date") or "").strip() or None,
                        "score": item.get("score"),
                    }
                )
        return {
            "status": "complete" if rows else "empty",
            "rows": rows,
            "source_url": url,
            "pages_fetched": 1,
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": {},
            "as_of": datetime.now(timezone.utc).isoformat(),  # noqa: UP017
            "provider_id": source,
            "metadata": {},
        }

    def _execute_mysql_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        record = self.config_store.read_secret_record("mysql") or {}
        if not record.get("host") or not record.get("user") or not record.get("password"):
            raise RuntimeError("mysql_not_configured")
        if not _module_available("pymysql"):
            raise RuntimeError("mysql_dependency_missing")
        pymysql = importlib.import_module("pymysql")
        params = query_payload.get("parameters") or {}
        capability = str(query_payload.get("capability") or "")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = pymysql.connect(
            host=str(record["host"]),
            port=int(record.get("port") or 3306),
            user=str(record["user"]),
            password=str(record["password"]),
            charset=str(record.get("charset") or "utf8mb4"),
            connect_timeout=10,
            read_timeout=20,
            write_timeout=10,
            ssl=ctx,
            cursorclass=pymysql.cursors.DictCursor,
        )
        try:
            with conn.cursor() as cur:
                cur.execute("SET SESSION TRANSACTION READ ONLY")
                if capability == "database_schema":
                    cur.execute("SHOW DATABASES")
                    rows = list(cur.fetchall() or [])[:MAX_ROWS]
                elif capability == "sql_query":
                    sql = str(params.get("sql") or "").strip()
                    low = sql.lower().lstrip("(")
                    if not sql or not low.startswith(("select ", "show ", "describe ", "explain ")):
                        raise RuntimeError("mysql_readonly_only")
                    cur.execute(sql)
                    rows = list(cur.fetchmany(MAX_ROWS) or [])
                else:
                    raise RuntimeError("mysql_capability_unsupported")
        finally:
            conn.close()
        return {
            "rows": rows,
            "source_url": f"mysql://{record['host']}:{record.get('port', 3306)}",
            "status": "complete" if rows else "empty",
            "pages_fetched": 1,
            "provider_total": len(rows),
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": {},
            "as_of": None,
            "provider_id": "mysql",
            "metadata": {"adapter": "pymysql_standalone"},
        }

    def _execute_mcp_standalone(
        self, source_id: str, query_payload: dict[str, Any]
    ) -> dict[str, Any]:
        token = self.config_store.read_single_secret(source_id)
        if not token:
            raise RuntimeError(f"{source_id}_not_configured")
        endpoint = (
            _FINANCE_MCP_ENDPOINT if source_id == "ext_finance_mcp" else _GJRESEARCH_MCP_ENDPOINT
        )
        params = query_payload.get("parameters") or {}
        tool_name = str(params.get("tool") or params.get("tool_name") or "").strip()
        tool_args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json, text/event-stream",
        }
        init_status, resp_headers, _ = _http_json_request(
            endpoint,
            method="POST",
            headers=headers,
            body={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "rwb-data-bridge", "version": BRIDGE_CLIENT_VERSION},
                },
            },
            timeout=10.0,
        )
        if init_status >= 400:
            raise RuntimeError(f"{source_id}_auth_failed")
        if resp_headers.get("mcp-session-id"):
            headers["Mcp-Session-Id"] = resp_headers["mcp-session-id"]
        rpc_method = "tools/call" if tool_name else "tools/list"
        rpc_params: dict[str, Any] = (
            {"name": tool_name, "arguments": tool_args} if tool_name else {}
        )
        call_status, _, raw = _http_json_request(
            endpoint,
            method="POST",
            headers=headers,
            body={"jsonrpc": "2.0", "id": 2, "method": rpc_method, "params": rpc_params},
            timeout=25.0,
        )
        if call_status >= 400:
            raise RuntimeError(f"{source_id}_request_failed")
        parsed = _parse_mcp_json_payload(raw) or {}
        res_obj = parsed.get("result") or {}
        rows = res_obj.get("tools") if rpc_method == "tools/list" else [res_obj]
        rows_list = rows[:MAX_ROWS] if isinstance(rows, list) else []
        return {
            "rows": rows_list,
            "source_url": endpoint,
            "status": "complete" if rows_list else "empty",
            "pages_fetched": 1,
            "provider_total": len(rows_list),
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": {},
            "as_of": None,
            "provider_id": source_id,
            "metadata": {"adapter": "mcp_standalone"},
        }

    def _execute_gsdatabase_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        record = self.config_store.read_secret_record("gsdatabase") or {}
        accounts = [
            a
            for a in (record.get("accounts") or [])
            if isinstance(a, dict) and a.get("username") and a.get("password")
        ]
        if not accounts:
            raise RuntimeError("gsdatabase_not_configured")
        acc = accounts[0]
        login_status, _, login_raw = _http_json_request(
            f"{_GSDATABASE_BASE_URL}/auth/login",
            method="POST",
            body={"username": acc["username"], "password": acc["password"]},
            timeout=10.0,
        )
        if login_status >= 400:
            raise RuntimeError("gsdatabase_auth_failed")
        login_data = json.loads(login_raw.decode("utf-8", errors="replace") or "{}")
        access = str(
            login_data.get("access_token")
            or (login_data.get("data") or {}).get("access_token")
            or ""
        )
        if not access:
            raise RuntimeError("gsdatabase_auth_failed")
        params = query_payload.get("parameters") or {}
        endpoint_path = str(params.get("path") or "/v1/catalog").strip()
        if not endpoint_path.startswith("/"):
            endpoint_path = "/" + endpoint_path
        if (
            ".." in endpoint_path
            or "//" in endpoint_path
            or not re.fullmatch(r"/[A-Za-z0-9._~:@!$&'()*+,;=?%/-]{1,256}", endpoint_path)
        ):
            raise RuntimeError("gsdatabase_invalid_path")
        status_code, _, body = _http_json_request(
            f"{_GSDATABASE_BASE_URL}{endpoint_path}",
            method="GET",
            headers={"Authorization": f"Bearer {access}"},
            timeout=20.0,
        )
        if status_code >= 400:
            raise RuntimeError("gsdatabase_request_failed")
        parsed = json.loads(body.decode("utf-8", errors="replace") or "{}")
        data_node = parsed.get("data") if isinstance(parsed, dict) else parsed
        rows = (
            data_node
            if isinstance(data_node, list)
            else ([data_node] if data_node is not None else [])
        )
        return {
            "rows": rows[:MAX_ROWS],
            "source_url": f"{_GSDATABASE_BASE_URL}{endpoint_path}",
            "status": "complete" if rows else "empty",
            "pages_fetched": 1,
            "provider_total": len(rows),
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": {},
            "as_of": None,
            "provider_id": "gsdatabase",
            "metadata": {"adapter": "gsdatabase_standalone"},
        }

    def _execute_ths_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        secret = self.config_store.read_single_secret("ext_ths")
        if not secret:
            raise RuntimeError("ext_ths_not_configured")
        probe = self._probe_ths(secret)
        if probe.get("status") != "ok":
            raise RuntimeError(str(probe.get("failure_code") or "ext_ths_auth_failed"))
        return {
            "rows": [probe],
            "source_url": _THS_TOKEN_ENDPOINT,
            "status": "complete",
            "pages_fetched": 1,
            "provider_total": 1,
            "pagination_complete": True,
            "limitations": [],
            "missing": [],
            "fields": {},
            "as_of": None,
            "provider_id": "ext_ths",
            "metadata": {"adapter": "ths_standalone"},
        }

    def _execute_zhiqiu_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        record = self.config_store.read_secret_record("zhiqiu") or {}
        accounts = [
            a
            for a in (record.get("accounts") or [])
            if isinstance(a, dict) and a.get("username") and a.get("password")
        ]
        if not accounts:
            raise RuntimeError("zhiqiu_not_configured")
        if _rwb_available():
            return self._execute_rwb(query_payload)
        raise RuntimeError("zhiqiu_requires_rwb_runtime")

    def _execute_commercial_http_standalone(
        self, source_id: str, query_payload: dict[str, Any]
    ) -> dict[str, Any]:
        secret = self.config_store.read_single_secret(source_id)
        if not secret:
            raise RuntimeError(f"{source_id}_not_configured")
        if _rwb_available():
            return self._execute_rwb(query_payload)
        raise RuntimeError(f"{source_id}_requires_rwb_runtime")

    def _execute_akshare_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        if not _module_available("akshare"):
            raise RuntimeError("akshare_dependency_missing")
        if _rwb_available():
            return self._execute_rwb(query_payload)
        raise RuntimeError("akshare_standalone_capability_unsupported")

    def _execute_baostock_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        if not _module_available("baostock"):
            raise RuntimeError("baostock_dependency_missing")
        if _rwb_available():
            return self._execute_rwb(query_payload)
        raise RuntimeError("baostock_standalone_capability_unsupported")

    def _execute_tinysoft_standalone(self, query_payload: dict[str, Any]) -> dict[str, Any]:
        if not _module_available("cjpy"):
            raise RuntimeError("tinysoft_dependency_missing")
        token = self.config_store.read_single_secret("tinysoft") or ""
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
        self.last_headers: dict[str, str] = {}
        self.last_http_status: int | None = None
        self.server_latest_version: str | None = None
        self.server_min_version: str | None = None

    def _get(
        self, path: str, *, timeout: float = REQUEST_TIMEOUT_SECONDS
    ) -> tuple[int, bytes, dict[str, str]]:
        url = path if path.startswith(("http://", "https://")) else f"{self.base_url}{path}"
        req = urllib.request.Request(
            url,
            method="GET",
            headers={
                "Authorization": f"Bearer {self.token}",
                "X-RWB-Bridge-Client-Id": self.client_id,
                "Accept": "*/*",
            },
        )
        try:
            with _urlopen_with_policy(req, timeout=timeout, ssl_context=self.ssl_context) as resp:
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                self.last_headers = hdrs
                self.last_http_status = int(resp.status)
                return int(resp.status), resp.read(), hdrs
        except urllib.error.HTTPError as exc:
            hdrs = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
            self.last_headers = hdrs
            self.last_http_status = int(exc.code)
            return int(exc.code), exc.read(), hdrs

    def get_json(
        self, path: str, *, timeout: float = REQUEST_TIMEOUT_SECONDS
    ) -> tuple[int, dict[str, Any] | None]:
        status, data, _ = self._get(path, timeout=timeout)
        if not data:
            return status, None
        try:
            parsed = json.loads(data.decode("utf-8"))
            return status, parsed if isinstance(parsed, dict) else None
        except (ValueError, UnicodeDecodeError):
            return status, None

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
            with _urlopen_with_policy(req, timeout=timeout, ssl_context=self.ssl_context) as resp:
                status = int(resp.status)
                hdrs = {k.lower(): v for k, v in resp.headers.items()}
                self.last_headers = hdrs
                self.last_http_status = status
                if hdrs.get("x-rwb-bridge-latest-version"):
                    self.server_latest_version = hdrs["x-rwb-bridge-latest-version"].strip()
                if hdrs.get("x-rwb-bridge-min-version"):
                    self.server_min_version = hdrs["x-rwb-bridge-min-version"].strip()
                data = resp.read()
                if status == 204 or not data:
                    return status, None
                return status, json.loads(data.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            self.last_http_status = int(exc.code)
            if exc.headers:
                hdrs = {k.lower(): v for k, v in exc.headers.items()}
                self.last_headers = hdrs
                if hdrs.get("x-rwb-bridge-latest-version"):
                    self.server_latest_version = hdrs["x-rwb-bridge-latest-version"].strip()
                if hdrs.get("x-rwb-bridge-min-version"):
                    self.server_min_version = hdrs["x-rwb-bridge-min-version"].strip()
            try:
                err_body = json.loads(exc.read().decode("utf-8"))
            except Exception:  # noqa: BLE001
                err_body = None
            return int(exc.code), err_body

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
        disk_free_bytes: int | None = None,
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
        if disk_free_bytes is not None:
            body["disk_free_bytes"] = max(0, int(disk_free_bytes))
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
    on_job_state: Any = None,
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
        home_attr = getattr(executor, "rwb_home", None)
        if isinstance(home_attr, Path):
            free_bytes = get_disk_free_bytes(home_attr)
            if free_bytes is not None:
                poll_kwargs["disk_free_bytes"] = free_bytes
    status, payload = client.poll(**poll_kwargs)
    if status == 401:
        raise RuntimeError("bridge_auth_failed_401")
    if isinstance(client, BridgeHTTPClient) and client.server_min_version:
        cur_v = _version_tuple(BRIDGE_CLIENT_VERSION)
        min_v = _version_tuple(client.server_min_version)
        if cur_v and min_v and cur_v < min_v:
            raise RuntimeError("bridge_protocol_upgrade_required")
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
    if callable(on_job_state):
        on_job_state(True)
    try:
        result = executor.execute(query)
        client.submit_result(job_id=job_id, ok=True, result=result)
    except Exception as exc:  # noqa: BLE001
        task_kind = str(query.get("task") or query.get("capability") or "")
        raw_code = str(exc).split(":", 1)[0].strip().lower()
        if task_kind in _CONTROL_TASK_KINDS:
            allowed_control_codes = {
                "invalid_source_id",
                "invalid_configuration_payload",
                "unsupported_configuration_source",
                "secret_required",
                "local_config_storage_unsafe",
                "local_config_read_failed",
                "local_config_corrupt",
                "local_config_error",
                "windows_acl_protection_failed",
                "mysql_host_required",
                "mysql_user_required",
                "mysql_port_invalid",
                "mysql_tls_mode_invalid",
                "invalid_bridge_preferences",
                "invalid_cache_max_mb",
                "invalid_reports_dir",
                "bridge_config_missing",
                "integrity_check_failed",
                "smoke_check_failed",
                "self_update_failed",
            }
            code = raw_code if raw_code in allowed_control_codes else "local_config_error"
            log.warning("bridge_control_failed task=%s code=%s", task_kind, code)
        else:
            code = (
                raw_code
                if raw_code.isidentifier() and len(raw_code) <= 64
                else "local_data_bridge_error"
            )
            log.warning("bridge_job_failed job_id=%s code=%s", job_id, code)
        client.submit_result(job_id=job_id, ok=False, error_code=code)
    finally:
        if callable(on_job_state):
            on_job_state(False)
    return True


_PRESET_MERGE_KEYS = frozenset(
    {
        "RWB_BRIDGE_URL",
        "RWB_BRIDGE_TOKEN",
        "RWB_BRIDGE_DEVICE_NAME",
        "RWB_BRIDGE_DEVICE_ROLE",
    }
)
_MAX_ENV_FILE_BYTES = 64 * 1024
_SUBCOMMANDS = frozenset(
    {
        "install",
        "update",
        "rollback",
        "start",
        "stop",
        "status",
        "doctor",
        "diagnose",
        "config",
        "move",
        "login",
        "uninstall",
    }
)


def _read_regular_file_bounded(path: Path, *, max_bytes: int = _MAX_ENV_FILE_BYTES) -> bytes:
    """Open a regular non-symlink file with O_NOFOLLOW and bounded read."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(str(path), flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not_a_regular_file")
        if st.st_size > max_bytes:
            raise OSError("env_file_too_large")
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            data = fh.read(max_bytes + 1)
    finally:
        if fd >= 0:
            os.close(fd)
    if len(data) > max_bytes:
        raise OSError("env_file_too_large")
    return data


def _update_env_keys(env_path: Path, updates: dict[str, str | None]) -> dict[str, Any]:
    """Atomically update or remove keys in an env file with O_NOFOLLOW and 0600/ACL protection."""
    target = Path(env_path).expanduser()
    if target.is_symlink():
        raise RuntimeError("target_env_unsafe")
    existed = False
    existing_lines: list[str] = []
    try:
        existing_raw = _read_regular_file_bounded(target).decode("utf-8-sig", errors="replace")
        existed = True
        existing_lines = existing_raw.splitlines()
    except FileNotFoundError:
        existed = False
    except OSError as exc:
        raise RuntimeError("target_env_unsafe") from exc

    sanitized: dict[str, str | None] = {}
    for key, val in updates.items():
        if not key or not key.isidentifier():
            continue
        if val is None:
            sanitized[key] = None
        else:
            clean = str(val).strip()
            if "\r" in clean or "\n" in clean:
                raise RuntimeError("invalid_env_value")
            sanitized[key] = clean

    out_lines: list[str] = []
    written_keys: set[str] = set()
    for line in existing_lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in line:
            key = line.split("=", 1)[0].strip()
            if key in sanitized:
                new_val = sanitized[key]
                if new_val is not None and key not in written_keys:
                    out_lines.append(f"{key}={new_val}")
                    written_keys.add(key)
                continue
        out_lines.append(line)
    for key, new_val in sanitized.items():
        if new_val is not None and key not in written_keys:
            out_lines.append(f"{key}={new_val}")
            written_keys.add(key)

    target.parent.mkdir(parents=True, exist_ok=True)
    payload = ("\n".join(out_lines) + "\n").encode("utf-8") if out_lines else b""
    tmp_path = target.parent / f".{target.name}.tmp.{os.getpid()}.{secrets.token_hex(4)}"
    flags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    fd = os.open(str(tmp_path), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            if hasattr(os, "fchmod"):
                os.fchmod(fh.fileno(), 0o600)
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        if os.name == "nt":
            _protect_windows_bridge_path(tmp_path, is_dir=False)
        if target.is_symlink():
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError("target_env_unsafe")
        os.replace(tmp_path, target)
    except (OSError, RuntimeError):
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return {
        "ok": True,
        "updated_keys": sorted(written_keys),
        "preserved_existing": existed,
    }


def _merge_preset_env_file(preset_path: Path, env_path: Path) -> dict[str, Any]:
    """Merge allowlisted non-empty preset keys into config.env / .rwb-bridge.env safely."""
    preset = Path(preset_path).expanduser()
    target = Path(env_path).expanduser()
    if preset.is_symlink():
        return {"ok": False, "error": "preset_env_invalid"}
    try:
        preset_raw = _read_regular_file_bounded(preset).decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return {"ok": False, "error": "preset_env_invalid"}

    updates: dict[str, str | None] = {}
    for raw_line in preset_raw.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or "=" not in raw_line:
            continue
        key, value = raw_line.split("=", 1)
        clean_key = key.strip()
        clean_val = value.strip()
        if (
            clean_key not in _PRESET_MERGE_KEYS
            or not clean_val
            or "\r" in clean_val
            or "\n" in clean_val
        ):
            continue
        if clean_key == "RWB_BRIDGE_DEVICE_ROLE":
            low_role = clean_val.lower()
            if low_role not in DEVICE_ROLES:
                continue
            clean_val = low_role
        elif clean_key == "RWB_BRIDGE_DEVICE_NAME":
            clean_val = "".join(c for c in clean_val if ord(c) >= 32 and ord(c) != 127)[:64].strip()
            if not clean_val:
                continue
        updates[clean_key] = clean_val
    if not updates:
        return {"ok": False, "error": "preset_env_empty"}
    try:
        return _update_env_keys(target, updates)
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}


def _configure_logging(logs_dir: Path | None = None, *, to_file: bool = False) -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    if not root_logger.handlers:
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(fmt)
        root_logger.addHandler(stream_handler)
    if to_file and logs_dir is not None:
        try:
            logs_dir.mkdir(parents=True, exist_ok=True)
            log_path = logs_dir / "bridge.log"
            already = any(
                isinstance(h, logging.handlers.RotatingFileHandler)
                and Path(getattr(h, "baseFilename", "")) == log_path.resolve()
                for h in root_logger.handlers
            )
            if not already:
                file_handler = logging.handlers.RotatingFileHandler(
                    str(log_path),
                    maxBytes=LOG_MAX_BYTES,
                    backupCount=LOG_BACKUP_COUNT,
                    encoding="utf-8",
                )
                file_handler.setFormatter(fmt)
                root_logger.addHandler(file_handler)
        except OSError:
            pass


class BridgeInstanceLock:
    """Cross-platform exclusive non-blocking process lock guaranteeing single instance per home."""

    def __init__(self, lock_path: Path) -> None:
        self.lock_path = lock_path
        self._fh: Any = None

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        if _is_symlink_or_reparse(self.lock_path):
            return False
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(self.lock_path), flags, 0o600)
        except OSError:
            return False
        fh = os.fdopen(fd, "a+", encoding="utf-8")
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self._fh = fh
            return True
        except OSError:
            fh.close()
            return False

    def release(self) -> None:
        fh = self._fh
        self._fh = None
        if fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            fh.close()
        except OSError:
            pass


def _pid_file_for_home(home: Path) -> Path:
    modern = home / "logs" / "bridge.pid"
    legacy = home / "bridge.pid"
    if modern.exists() or not legacy.exists():
        return modern
    return legacy


def _write_pid_record(
    pid_file: Path, *, script_path: Path, version: str = BRIDGE_CLIENT_VERSION
) -> None:
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "pid": os.getpid(),
        "started_at": time.time(),
        "script_path": str(script_path.resolve()),
        "version": version,
    }
    tmp = pid_file.parent / f".bridge.pid.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    tmp.write_text(json.dumps(record, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        os.chmod(tmp, 0o600)
    except OSError:
        pass
    os.replace(tmp, pid_file)


def _read_pid_record(pid_file: Path) -> dict[str, Any] | None:
    if not pid_file.is_file() or pid_file.is_symlink():
        return None
    try:
        raw = pid_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not raw:
        return None
    if raw.isdigit():
        return {"pid": int(raw), "started_at": None, "script_path": None, "version": None}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("pid"), int):
            return parsed
    except json.JSONDecodeError:
        pass
    return None


def _pid_is_bridge_process(pid: int, expected_script: str | None = None) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        ps_cmd = (
            f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId={pid}' "
            "-ErrorAction SilentlyContinue; if ($p) { Write-Output $p.CommandLine }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            check=False,
        )
        cmdline = (proc.stdout or "").strip()
        if cmdline:
            if "rwb_data_bridge" in cmdline:
                return True
            return bool(expected_script and Path(expected_script).name in cmdline)
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    proc = subprocess.run(
        ["ps", "-p", str(pid), "-o", "command="],
        capture_output=True,
        text=True,
        check=False,
    )
    cmdline = (proc.stdout or "").strip()
    if not cmdline:
        return False
    if "rwb_data_bridge" in cmdline:
        return True
    return bool(expected_script and Path(expected_script).name in cmdline)


def _active_script_path(home: Path) -> Path:
    current_link = home / "current" / "rwb_data_bridge.py"
    if current_link.is_file():
        return current_link
    return Path(__file__).resolve()


def _active_python_path(home: Path) -> Path:
    if os.name == "nt":
        cand = home / "venv" / "Scripts" / "python.exe"
    else:
        cand = home / "venv" / "bin" / "python"
    if cand.is_file():
        return cand
    return Path(sys.executable).resolve()


def _stop_bridge_daemon(
    home: Path, *, drain_seconds: float = GRACEFUL_DRAIN_SECONDS
) -> dict[str, Any]:
    candidates = [home / "logs" / "bridge.pid", home / "bridge.pid"]
    stopped_pids: list[int] = []
    stale_cleaned = False
    for pid_file in candidates:
        rec = _read_pid_record(pid_file)
        if rec is None:
            continue
        pid = int(rec["pid"])
        expected_script = rec.get("script_path")
        if pid == os.getpid():
            continue
        if not _pid_is_bridge_process(pid, expected_script):
            pid_file.unlink(missing_ok=True)
            stale_cleaned = True
            continue
        stop_sentinel = home / "logs" / "bridge.stop"
        if os.name == "nt":
            try:
                stop_sentinel.parent.mkdir(parents=True, exist_ok=True)
                stop_sentinel.write_text(f"{pid}\n", encoding="utf-8")
            except OSError:
                pass
            subprocess.run(
                ["taskkill", "/PID", str(pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        deadline = time.monotonic() + max(0.5, float(drain_seconds))
        while time.monotonic() < deadline:
            if not _pid_is_bridge_process(pid, expected_script):
                break
            time.sleep(0.2)
        if _pid_is_bridge_process(pid, expected_script):
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(pid), "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
            else:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
        stop_sentinel.unlink(missing_ok=True)
        pid_file.unlink(missing_ok=True)
        stopped_pids.append(pid)
    return {
        "ok": True,
        "stopped": bool(stopped_pids),
        "pids": stopped_pids,
        "stale_cleaned": stale_cleaned,
    }


def _bridge_daemon_status(home: Path) -> dict[str, Any]:
    pid_file = _pid_file_for_home(home)
    rec = _read_pid_record(pid_file)
    running = False
    pid = None
    version = BRIDGE_CLIENT_VERSION
    if rec is not None:
        cand_pid = int(rec["pid"])
        if _pid_is_bridge_process(cand_pid, rec.get("script_path")):
            running = True
            pid = cand_pid
            version = str(rec.get("version") or BRIDGE_CLIENT_VERSION)
    plat = _platform_name()
    autostart_installed = False
    if plat == "darwin":
        autostart_installed = (
            Path.home() / "Library" / "LaunchAgents" / f"{MACOS_LAUNCHAGENT_LABEL}.plist"
        ).is_file()
    elif plat == "windows":
        q = subprocess.run(
            ["schtasks", "/Query", "/TN", WINDOWS_TASK_NAME],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        appdata = os.environ.get("APPDATA", "")
        vbs_dir = (
            Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
            if appdata
            else Path.home() / "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup"
        )
        autostart_installed = q.returncode == 0 or (vbs_dir / "rwb-local-data-bridge.vbs").is_file()
    cache = LocalQueryCache(rwb_home=home)
    return {
        "ok": True,
        "running": running,
        "pid": pid,
        "version": version,
        "home_dir": str(home),
        "config_file": str(resolve_config_env_file(home)),
        "disk_free_bytes": get_disk_free_bytes(home),
        "autostart_installed": autostart_installed,
        "cache_stats": cache.stats(),
    }


def _start_bridge_daemon(home: Path, *, url: str = "", token: str = "") -> dict[str, Any]:
    status = _bridge_daemon_status(home)
    if status["running"]:
        return {
            "ok": True,
            "already_running": True,
            "pid": status["pid"],
            "home_dir": str(home),
        }
    py_exe = _active_python_path(home)
    script = _active_script_path(home)
    logs_dir = home / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "bridge.log"
    env = dict(os.environ)
    env["RWB_HOME"] = str(home)
    if url:
        env["RWB_BRIDGE_URL"] = url
    if token:
        env["RWB_BRIDGE_TOKEN"] = token
    cmd = [str(py_exe), str(script)]
    if url:
        cmd.extend(["--url", url])
    if os.name == "nt":
        pyw = py_exe.with_name("pythonw.exe")
        if pyw.is_file():
            cmd[0] = str(pyw)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(
            subprocess, "DETACHED_PROCESS", 0
        )
        with open(log_path, "a", encoding="utf-8") as log_fh:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=log_fh,
                env=env,
                creationflags=creationflags,
                close_fds=True,
            )
    else:
        with open(log_path, "a", encoding="utf-8") as log_fh:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=log_fh,
                stderr=log_fh,
                env=env,
                start_new_session=True,
                close_fds=True,
            )
    time.sleep(1.2)
    if proc.poll() is not None:
        return {
            "ok": False,
            "error": "daemon_exited_early",
            "exit_code": proc.returncode,
            "log_file": str(log_path),
        }
    return {
        "ok": True,
        "already_running": False,
        "pid": proc.pid,
        "home_dir": str(home),
        "log_file": str(log_path),
    }


def _smoke_check_script(script_path: Path, python_exe: Path) -> bool:
    if not script_path.is_file() or script_path.is_symlink():
        return False
    try:
        res = subprocess.run(
            [str(python_exe), str(script_path), "--version"],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        return res.returncode == 0 and bool((res.stdout or "").strip())
    except (OSError, subprocess.SubprocessError):
        return False


_PKG_IMPORT_ALIASES: dict[str, str] = {
    "pillow": "PIL",
    "pyyaml": "yaml",
    "beautifulsoup4": "bs4",
    "python-dateutil": "dateutil",
}


def _package_import_name(pkg_spec: str) -> str:
    base = re.split(r"[<>=!~;\[]", pkg_spec, maxsplit=1)[0].strip().lower()
    if base in _PKG_IMPORT_ALIASES:
        return _PKG_IMPORT_ALIASES[base]
    return base.replace("-", "_")


def _filter_missing_packages(python_exe: Path, packages: list[str]) -> list[str]:
    """Return only packages not yet importable in python_exe to avoid slow redundant PyPI calls."""
    if not packages:
        return []
    pairs = [(pkg, _package_import_name(pkg)) for pkg in packages]
    probe_code = (
        "import importlib.util, json, sys; "
        "print(json.dumps([m for m in sys.argv[1:] if importlib.util.find_spec(m) is None]))"
    )
    try:
        res = subprocess.run(
            [str(python_exe), "-c", probe_code, *(mod for _, mod in pairs)],
            capture_output=True,
            text=True,
            timeout=10.0,
            check=False,
        )
        if res.returncode == 0 and res.stdout:
            missing_mods = set(json.loads(res.stdout.strip()))
            return [pkg for pkg, mod in pairs if mod in missing_mods]
    except (OSError, subprocess.SubprocessError, ValueError, TypeError):
        pass
    return list(packages)


def _sync_venv_dependencies(
    home: Path,
    manifest: dict[str, Any],
    python_exe: Path,
    *,
    client: BridgeHTTPClient | None = None,
) -> dict[str, Any]:
    venv_dir = home / "venv"
    if not venv_dir.is_dir():
        return {"synced": False, "skipped": True, "reason": "no_venv"}
    remote_fp = str(manifest.get("deps_fingerprint") or "").strip()
    if not remote_fp:
        return {"synced": False, "skipped": True, "reason": "no_fingerprint"}
    fp_file = venv_dir / ".deps-fingerprint"
    cur_fp = fp_file.read_text(encoding="utf-8").strip() if fp_file.is_file() else ""
    if cur_fp == remote_fp:
        return {"synced": False, "skipped": True, "reason": "up_to_date"}
    wheelhouse = home / "wheelhouse"
    wheelhouse.mkdir(parents=True, exist_ok=True)
    req_pkgs = [
        str(p) for p in (manifest.get("required_packages") or []) if isinstance(p, str) and p
    ]
    opt_pkgs = [
        str(p) for p in (manifest.get("optional_packages") or []) if isinstance(p, str) and p
    ]
    missing_req = _filter_missing_packages(python_exe, req_pkgs)
    if missing_req:
        req_ok = False
        for mirror in PIP_MIRRORS:
            res = subprocess.run(
                [
                    str(python_exe),
                    "-m",
                    "pip",
                    "install",
                    "-q",
                    "--timeout",
                    "15",
                    "--cache-dir",
                    str(wheelhouse),
                    "-i",
                    mirror,
                    *missing_req,
                ],
                capture_output=True,
                check=False,
            )
            if res.returncode == 0:
                req_ok = True
                break
        if not req_ok:
            return {"synced": False, "skipped": False, "error": "pip_required_install_failed"}
    cjpy_installed = False
    cjpy_sha = str(manifest.get("cjpy_wheel_sha256") or "").strip().lower()
    raw_cjpy_name = str(
        manifest.get("cjpy_wheel_filename") or "cjpy-0.5.2-py3-none-any.whl"
    ).strip()
    if cjpy_sha and client is not None and re.fullmatch(r"[A-Za-z0-9._-]+\.whl\Z", raw_cjpy_name):
        try:
            whl_status, whl_bytes, _ = client._get("/api/server/data-bridge/cjpy.whl", timeout=30.0)
        except (OSError, urllib.error.URLError, TimeoutError) as exc:
            log.warning("cjpy_wheel_download_failed err=%s", type(exc).__name__)
            whl_status, whl_bytes = 0, b""
        if whl_status == 200 and whl_bytes:
            if hashlib.sha256(whl_bytes).hexdigest().lower() == cjpy_sha:
                tmp_whl_dir = wheelhouse / f".cjpy-{secrets.token_hex(4)}"
                tmp_whl_dir.mkdir(parents=True, exist_ok=True)
                tmp_whl = tmp_whl_dir / raw_cjpy_name
                try:
                    tmp_whl.write_bytes(whl_bytes)
                    whl_res = subprocess.run(
                        [
                            str(python_exe),
                            "-m",
                            "pip",
                            "install",
                            "-q",
                            "--no-index",
                            "--no-deps",
                            str(tmp_whl),
                        ],
                        capture_output=True,
                        check=False,
                    )
                    cjpy_installed = whl_res.returncode == 0
                finally:
                    shutil.rmtree(tmp_whl_dir, ignore_errors=True)
            else:
                log.warning("cjpy_wheel_sha256_mismatch")
    missing_opt = _filter_missing_packages(python_exe, opt_pkgs)
    if missing_opt:
        for mirror in PIP_MIRRORS:
            res = subprocess.run(
                [
                    str(python_exe),
                    "-m",
                    "pip",
                    "install",
                    "-q",
                    "--timeout",
                    "15",
                    "--cache-dir",
                    str(wheelhouse),
                    "-i",
                    mirror,
                    *missing_opt,
                ],
                capture_output=True,
                check=False,
            )
            if res.returncode == 0:
                break
    fp_file.write_text(remote_fp + "\n", encoding="utf-8")
    return {
        "synced": True,
        "skipped": False,
        "deps_fingerprint": remote_fp,
        "cjpy_installed": cjpy_installed,
    }


def _switch_current_slot(home: Path, slot_dir: Path, slot_name: str) -> str | None:
    """Atomically switch <home>/current to slot_dir (relative symlink on POSIX), returning prev slot."""
    if not _SLOT_NAME_RE.fullmatch(slot_name):
        raise RuntimeError("invalid_slot_name")
    current_path = home / "current"
    current_txt = home / "current.txt"
    prev_slot: str | None = None
    if current_path.is_symlink():
        try:
            prev_slot = Path(os.readlink(current_path)).name
        except OSError:
            prev_slot = None
    elif current_txt.is_file() and not _is_symlink_or_reparse(current_txt):
        prev_slot = current_txt.read_text(encoding="utf-8-sig").strip() or None

    if os.name == "nt":
        current_path.mkdir(parents=True, exist_ok=True)
        src_script = slot_dir / "rwb_data_bridge.py"
        dst_script = current_path / "rwb_data_bridge.py"
        tmp_script = current_path / f".rwb_data_bridge.{secrets.token_hex(4)}.tmp"
        shutil.copy2(src_script, tmp_script)
        os.replace(tmp_script, dst_script)
        current_txt.write_text(slot_name + "\n", encoding="utf-8")
    else:
        tmp_link = home / f".current.{secrets.token_hex(4)}.tmp"
        os.symlink(f"releases/{slot_name}", tmp_link)
        os.replace(tmp_link, current_path)
        current_txt.write_text(slot_name + "\n", encoding="utf-8")

    if prev_slot and prev_slot != slot_name and _SLOT_NAME_RE.fullmatch(prev_slot):
        (home / "previous.txt").write_text(prev_slot + "\n", encoding="utf-8")
    return prev_slot


def perform_self_update(
    home: Path,
    base_url: str,
    token: str,
    *,
    restart_daemon: bool = False,
    ssl_context: ssl.SSLContext | None = None,
    python_exe: Path | None = None,
) -> dict[str, Any]:
    """Download manifest + script, verify SHA-256, stage in isolated dir, smoke-check, atomic switch."""
    releases_dir = home / "releases"
    if _is_symlink_or_reparse(releases_dir):
        return {"ok": False, "error": "releases_dir_unsafe", "exit_code": EXIT_INTEGRITY_FAILED}

    client = BridgeHTTPClient(base_url, token, ssl_context=ssl_context)
    status, manifest = client.get_json("/api/server/data-bridge/manifest", timeout=15.0)
    if status == 401:
        return {"ok": False, "error": "auth_failed", "exit_code": EXIT_AUTH_FAILED}
    if status != 200 or not isinstance(manifest, dict):
        return {
            "ok": False,
            "error": f"manifest_http_{status}",
            "exit_code": EXIT_NETWORK_UNREACHABLE,
        }
    expected_sha = str(manifest.get("script_sha256") or "").strip().lower()
    remote_ver = str(manifest.get("latest_version") or "").strip()
    if not expected_sha or not _VERSION_RE.fullmatch(remote_ver):
        return {"ok": False, "error": "manifest_invalid", "exit_code": EXIT_INTEGRITY_FAILED}

    slot_name = f"v{remote_ver}"
    slot_dir = releases_dir / slot_name
    if _is_symlink_or_reparse(slot_dir):
        return {"ok": False, "error": "slot_dir_unsafe", "exit_code": EXIT_INTEGRITY_FAILED}

    py_bin = python_exe or _active_python_path(home)
    active_script = home / "current" / "rwb_data_bridge.py"
    cur_txt = home / "current.txt"
    cur_slot = (
        cur_txt.read_text(encoding="utf-8-sig").strip()
        if cur_txt.is_file() and not _is_symlink_or_reparse(cur_txt)
        else ""
    )
    if (
        cur_slot == slot_name
        and active_script.is_file()
        and not _is_symlink_or_reparse(active_script)
        and hashlib.sha256(active_script.read_bytes()).hexdigest().lower() == expected_sha
    ):
        deps_info = _sync_venv_dependencies(home, manifest, py_bin, client=client)
        if deps_info.get("error"):
            return {
                "ok": False,
                "error": str(deps_info["error"]),
                "exit_code": EXIT_NETWORK_UNREACHABLE,
            }
        return {
            "ok": True,
            "updated": False,
            "reason": "already_up_to_date",
            "version": remote_ver,
            "slot": slot_name,
            "script_sha256": expected_sha,
            "deps": deps_info,
            "restarted": False,
        }

    script_status, script_bytes, _ = client._get("/api/server/data-bridge/script", timeout=30.0)
    if script_status == 401:
        return {"ok": False, "error": "auth_failed", "exit_code": EXIT_AUTH_FAILED}
    if script_status != 200 or not script_bytes:
        return {
            "ok": False,
            "error": f"script_http_{script_status}",
            "exit_code": EXIT_NETWORK_UNREACHABLE,
        }
    actual_sha = hashlib.sha256(script_bytes).hexdigest().lower()
    if actual_sha != expected_sha:
        return {
            "ok": False,
            "error": "integrity_check_failed",
            "exit_code": EXIT_INTEGRITY_FAILED,
        }

    releases_dir.mkdir(parents=True, exist_ok=True)
    # Stage and smoke-check in an isolated temp directory BEFORE touching any live slot!
    staging_dir = releases_dir / f".staging-{slot_name}-{secrets.token_hex(4)}"
    staging_dir.mkdir(parents=True, exist_ok=True)
    staged_script = staging_dir / "rwb_data_bridge.py"
    try:
        staged_script.write_bytes(script_bytes)
        try:
            os.chmod(staged_script, 0o755)
        except OSError:
            pass
        if not _smoke_check_script(staged_script, py_bin):
            return {
                "ok": False,
                "error": "smoke_check_failed",
                "rolled_back": True,
                "exit_code": EXIT_INTEGRITY_FAILED,
            }
        deps_info = _sync_venv_dependencies(home, manifest, py_bin, client=client)
        if deps_info.get("error"):
            return {
                "ok": False,
                "error": str(deps_info["error"]),
                "rolled_back": True,
                "exit_code": EXIT_NETWORK_UNREACHABLE,
            }
        slot_dir.mkdir(parents=True, exist_ok=True)
        slot_script = slot_dir / "rwb_data_bridge.py"
        tmp_in_slot = slot_dir / f".rwb_data_bridge.{secrets.token_hex(4)}.tmp"
        shutil.copy2(staged_script, tmp_in_slot)
        os.replace(tmp_in_slot, slot_script)
    finally:
        shutil.rmtree(staging_dir, ignore_errors=True)

    prev_slot = _switch_current_slot(home, slot_dir, slot_name)
    restarted = False
    if restart_daemon:
        was_running = _bridge_daemon_status(home).get("running", False)
        if was_running:
            _stop_bridge_daemon(home)
            start_res = _start_bridge_daemon(home)
            restarted = bool(start_res.get("ok"))
            if (
                not restarted
                and prev_slot
                and (releases_dir / prev_slot / "rwb_data_bridge.py").is_file()
            ):
                _switch_current_slot(home, releases_dir / prev_slot, prev_slot)
                _start_bridge_daemon(home)
                return {
                    "ok": False,
                    "error": "post_update_restart_failed",
                    "rolled_back": True,
                    "rolled_back_to": prev_slot,
                    "exit_code": EXIT_ERROR,
                }
    return {
        "ok": True,
        "updated": True,
        "version": remote_ver,
        "previous_slot": prev_slot,
        "slot": slot_name,
        "script_sha256": actual_sha,
        "deps": deps_info,
        "restarted": restarted,
    }


def perform_rollback(home: Path, *, python_exe: Path | None = None) -> dict[str, Any]:
    """Atomically roll back <RWB_HOME>/current to the previous validated release slot."""
    releases_dir = home / "releases"
    if _is_symlink_or_reparse(releases_dir) or not releases_dir.is_dir():
        return {"ok": False, "error": "no_previous_release_slot", "exit_code": EXIT_CONFIG_MISSING}
    releases_resolved = releases_dir.resolve()
    prev_file = home / "previous.txt"
    target_slot: str | None = None
    if prev_file.is_file() and not _is_symlink_or_reparse(prev_file):
        cand = prev_file.read_text(encoding="utf-8-sig").strip()
        if cand and _SLOT_NAME_RE.fullmatch(cand):
            cand_dir = releases_dir / cand
            if not _is_symlink_or_reparse(cand_dir) and (cand_dir / "rwb_data_bridge.py").is_file():
                try:
                    cand_dir.resolve().relative_to(releases_resolved)
                    target_slot = cand
                except ValueError:
                    target_slot = None
    if target_slot is None:
        cur_txt = home / "current.txt"
        cur_slot = (
            cur_txt.read_text(encoding="utf-8-sig").strip()
            if cur_txt.is_file() and not _is_symlink_or_reparse(cur_txt)
            else ""
        )
        slots = sorted(
            [
                d.name
                for d in releases_dir.iterdir()
                if _SLOT_NAME_RE.fullmatch(d.name)
                and d.is_dir()
                and not _is_symlink_or_reparse(d)
                and (d / "rwb_data_bridge.py").is_file()
            ],
            reverse=True,
        )
        target_slot = next((s for s in slots if s != cur_slot), None)
    if not target_slot:
        return {"ok": False, "error": "no_previous_release_slot", "exit_code": EXIT_CONFIG_MISSING}
    slot_dir = releases_dir / target_slot
    if _is_symlink_or_reparse(slot_dir):
        return {"ok": False, "error": "rollback_slot_unsafe", "exit_code": EXIT_INTEGRITY_FAILED}
    try:
        slot_dir.resolve().relative_to(releases_resolved)
    except ValueError:
        return {"ok": False, "error": "rollback_slot_unsafe", "exit_code": EXIT_INTEGRITY_FAILED}
    py_bin = python_exe or _active_python_path(home)
    if not _smoke_check_script(slot_dir / "rwb_data_bridge.py", py_bin):
        return {"ok": False, "error": "rollback_slot_unhealthy", "exit_code": EXIT_INTEGRITY_FAILED}
    prev_active = _switch_current_slot(home, slot_dir, target_slot)
    was_running = _bridge_daemon_status(home).get("running", False)
    if was_running:
        _stop_bridge_daemon(home)
        _start_bridge_daemon(home)
    return {
        "ok": True,
        "rolled_back_to": target_slot,
        "previous_slot": prev_active,
    }


def _install_autostart(
    script_path: Path,
    *,
    python_exe: Path | None = None,
    rwb_home: Path | None = None,
) -> dict[str, Any]:
    """Install OS-native login autostart (macOS LaunchAgent / Windows Scheduled Task with VBS fallback)."""
    home = rwb_home or resolve_rwb_home()
    py_bin = (python_exe or _active_python_path(home)).resolve()
    # Keep <RWB_HOME>/current/rwb_data_bridge.py un-dereferenced so upgrades take effect automatically!
    script_abs = os.path.abspath(str(script_path))
    plat = _platform_name()
    logs_dir = home / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "bridge.log"
    if plat == "darwin":
        agents_dir = Path.home() / "Library" / "LaunchAgents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        plist_path = agents_dir / f"{MACOS_LAUNCHAGENT_LABEL}.plist"
        plist_data = {
            "Label": MACOS_LAUNCHAGENT_LABEL,
            "ProgramArguments": [str(py_bin), script_abs],
            "EnvironmentVariables": {"RWB_HOME": str(home)},
            "RunAtLoad": True,
            "KeepAlive": {"Crashed": True},
            "StandardOutPath": str(log_file),
            "StandardErrorPath": str(log_file),
            "WorkingDirectory": str(home),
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
        return {"ok": True, "platform": "darwin", "method": "launchd", "path": str(plist_path)}
    if plat == "windows":
        py_bg = py_bin.with_name("pythonw.exe")
        runner = str(py_bg if py_bg.is_file() else py_bin)
        tr_cmd = f'"{runner}" "{script_abs}"'
        sch = subprocess.run(
            [
                "schtasks",
                "/Create",
                "/TN",
                WINDOWS_TASK_NAME,
                "/SC",
                "ONLOGON",
                "/RL",
                "LIMITED",
                "/TR",
                tr_cmd,
                "/F",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if sch.returncode == 0:
            return {
                "ok": True,
                "platform": "windows",
                "method": "schtasks",
                "task_name": WINDOWS_TASK_NAME,
            }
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
        runner_vbs = runner.replace('"', '""')
        target_vbs = script_abs.replace('"', '""')
        vbs = f'CreateObject("WScript.Shell").Run """{runner_vbs}"" ""{target_vbs}""", 0, False\r\n'
        vbs_path.write_text(vbs, encoding="utf-16")
        return {"ok": True, "platform": "windows", "method": "startup_vbs", "path": str(vbs_path)}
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
        removed: list[str] = []
        sch = subprocess.run(
            ["schtasks", "/Delete", "/TN", WINDOWS_TASK_NAME, "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if sch.returncode == 0:
            removed.append(f"schtasks:{WINDOWS_TASK_NAME}")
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
            removed.append(str(vbs_path))
        return {"ok": True, "platform": "windows", "removed": removed or None}
    return {"ok": False, "platform": plat, "error": "unsupported_platform"}


def _export_doctor_bundle(report: dict[str, Any], home: Path, export_path: Path) -> Path:
    """Export a strictly sanitized diagnostic ZIP (no secrets/tokens/passwords)."""
    out = Path(export_path).expanduser()
    if _is_symlink_or_reparse(out):
        raise RuntimeError("export_path_unsafe")
    out.parent.mkdir(parents=True, exist_ok=True)
    log_candidates = [home / "logs" / "bridge.log", home / "bridge.log"]
    tail_lines: list[str] = []
    for cand in log_candidates:
        if cand.is_file() and not _is_symlink_or_reparse(cand):
            try:
                raw_lines = cand.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]
                tail_lines = [_redact_log_line(line) for line in raw_lines]
                break
            except OSError:
                continue
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "doctor.json",
            (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )
        zf.writestr(
            "bridge-log-tail-redacted.txt",
            ("\n".join(tail_lines) + ("\n" if tail_lines else "")).encode("utf-8"),
        )
    if os.name != "nt":
        try:
            os.chmod(out, 0o600)
        except OSError:
            pass
    return out


def run_doctor(
    home: Path,
    *,
    url: str = "",
    token: str = "",
    export_zip: str | None = None,
    ssl_context: ssl.SSLContext | None = None,
) -> tuple[dict[str, Any], int]:
    """Run sanitized one-screen diagnostics covering Python, disk, network, auth, and sources."""
    executor = LocalExecutor(mode="auto", rwb_home=home)
    diag = executor.diagnose_sources()
    daemon = _bridge_daemon_status(home)
    disk_free = get_disk_free_bytes(home)
    server_check: dict[str, Any] = {
        "configured": bool(url and token),
        "reachable": False,
        "auth_ok": False,
        "latency_ms": None,
        "status_code": None,
        "latest_version": None,
    }
    exit_code = EXIT_OK
    if not url or not token:
        exit_code = EXIT_CONFIG_MISSING
    else:
        started = time.perf_counter()
        client = BridgeHTTPClient(url, token, ssl_context=ssl_context)
        try:
            st, body = client.get_json("/api/server/data-bridge/status", timeout=10.0)
            latency = round((time.perf_counter() - started) * 1000, 1)
            server_check["status_code"] = st
            server_check["latency_ms"] = latency
            server_check["reachable"] = st > 0
            if st == 200 and isinstance(body, dict):
                server_check["auth_ok"] = True
                server_check["latest_version"] = body.get("latest_version")
                server_check["connected_devices"] = body.get("device_count", 0)
            elif st == 401:
                exit_code = EXIT_AUTH_FAILED
            else:
                exit_code = EXIT_NETWORK_UNREACHABLE
        except (urllib.error.URLError, TimeoutError, OSError):
            server_check["latency_ms"] = round((time.perf_counter() - started) * 1000, 1)
            exit_code = EXIT_NETWORK_UNREACHABLE

    report: dict[str, Any] = {
        "ok": exit_code == EXIT_OK,
        "client_version": BRIDGE_CLIENT_VERSION,
        "python_version": platform.python_version(),
        "platform": _platform_name(),
        "home_dir": str(home),
        "config_file": str(resolve_config_env_file(home)),
        "disk_free_bytes": disk_free,
        "daemon": {
            "running": daemon["running"],
            "pid": daemon["pid"],
            "autostart_installed": daemon["autostart_installed"],
        },
        "server": server_check,
        "sources_ready": diag.get("sources", []),
        "diagnostics": diag.get("diagnostics", {}),
        "cache_stats": diag.get("cache_stats"),
        "reports": diag.get("reports"),
    }
    if export_zip:
        exported = _export_doctor_bundle(report, home, Path(export_zip))
        report["exported_zip"] = str(exported)
    return report, exit_code


def _update_windows_user_path(
    *, remove_dir: Path | None = None, add_dir: Path | None = None
) -> None:
    if os.name != "nt":
        return
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_READ | winreg.KEY_WRITE
        ) as key:
            try:
                raw_path, reg_type = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                raw_path, reg_type = "", winreg.REG_EXPAND_SZ
            parts = [p for p in str(raw_path).split(";") if p]
            if remove_dir is not None:
                rem = str(remove_dir).rstrip("\\/").lower()
                parts = [p for p in parts if p.rstrip("\\/").lower() != rem]
            if add_dir is not None:
                add_s = str(add_dir)
                if not any(p.rstrip("\\/").lower() == add_s.rstrip("\\/").lower() for p in parts):
                    parts.append(add_s)
            winreg.SetValueEx(key, "Path", 0, reg_type, ";".join(parts))
    except OSError:
        return


def _read_head_bytes(path: Path, limit: int = 256) -> str:
    try:
        with open(path, "rb") as fh:
            return fh.read(limit).decode("utf-8", errors="ignore")
    except OSError:
        return ""


def run_move(home: Path, new_dir: str | Path) -> tuple[dict[str, Any], int]:
    """Atomically relocate <RWB_HOME> (credentials, cache, releases, pointer, shims, autostart)."""
    try:
        src = _validate_install_dir(home)
        dst = _validate_install_dir(Path(new_dir))
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}, EXIT_INTEGRITY_FAILED
    if src == dst:
        return {"ok": True, "moved": False, "home_dir": str(dst)}, EXIT_OK
    try:
        dst.relative_to(src)
        return {"ok": False, "error": "target_inside_source"}, EXIT_INTEGRITY_FAILED
    except ValueError:
        pass
    if dst.exists():
        if not dst.is_dir():
            return {"ok": False, "error": "target_not_a_directory"}, EXIT_ERROR
        if any(dst.iterdir()):
            return {"ok": False, "error": "target_dir_not_empty"}, EXIT_ERROR

    was_running = _bridge_daemon_status(src).get("running", False)
    was_autostart = _bridge_daemon_status(src).get("autostart_installed", False)
    if was_running:
        _stop_bridge_daemon(src)

    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.exists():
        shutil.copytree(src, dst, symlinks=True, dirs_exist_ok=True)
    else:
        dst.mkdir(parents=True, exist_ok=True)

    # Retarget <dst>/current to relative releases/<slot> so it never dangles after removing src!
    dst_current = dst / "current"
    if dst_current.is_symlink():
        raw_link = os.readlink(dst_current)
        slot_name = Path(raw_link).name
        if _SLOT_NAME_RE.fullmatch(slot_name) and (dst / "releases" / slot_name).is_dir():
            _switch_current_slot(dst, dst / "releases" / slot_name, slot_name)

    if os.name == "nt":
        _protect_windows_bridge_path(dst, is_dir=True)
        if (dst / "connections").is_dir():
            _protect_windows_bridge_path(dst / "connections", is_dir=True)
        if (dst / "config.env").is_file():
            _protect_windows_bridge_path(dst / "config.env", is_dir=False)
    else:
        try:
            os.chmod(dst, 0o700)
            if (dst / "connections").is_dir():
                os.chmod(dst / "connections", 0o700)
        except OSError:
            pass
    _write_rwb_home_pointer(dst)

    # Refresh bin shims inside dst/bin if present.
    bin_dir = dst / "bin"
    if bin_dir.is_dir():
        py_bin = _active_python_path(dst)
        scr = _active_script_path(dst)
        if os.name == "nt":
            body = (
                f'@echo off\r\nchcp 65001 >nul\r\nREM RWB-BRIDGE-SHIM\r\nset "RWB_HOME={dst}"\r\n'
                f'"{py_bin}" "{scr}" %*\r\n'
            )
            for name in ("rwb.cmd", "rwb-bridge.cmd"):
                p = bin_dir / name
                if p.exists():
                    p.write_text(body, encoding="utf-8")
            _update_windows_user_path(remove_dir=src / "bin", add_dir=bin_dir)
        else:
            body = (
                "#!/bin/bash\n# RWB-BRIDGE-SHIM\n"
                f"export RWB_HOME={shlex.quote(str(dst))}\n"
                f'exec {shlex.quote(str(py_bin))} {shlex.quote(str(scr))} "$@"\n'
            )
            for name in ("rwb", "rwb-bridge"):
                p = bin_dir / name
                if p.exists():
                    p.write_text(body, encoding="utf-8")
                    os.chmod(p, 0o755)
            local_bin = Path.home() / ".local" / "bin"
            for name in ("rwb", "rwb-bridge"):
                link = local_bin / name
                if link.is_symlink():
                    try:
                        if link.resolve().is_relative_to(src):
                            os.unlink(link)
                            os.symlink(bin_dir / name, link)
                    except OSError:
                        pass

    if was_autostart:
        _install_autostart(_active_script_path(dst), rwb_home=dst)
    if src.exists():
        shutil.rmtree(src, ignore_errors=True)
    if was_running:
        _start_bridge_daemon(dst)
    return {
        "ok": True,
        "moved": True,
        "previous_home": str(src),
        "home_dir": str(dst),
        "restarted": was_running,
    }, EXIT_OK


def _has_rwb_home_marker(target_home: Path) -> bool:
    return any(
        (target_home / marker).exists() or (target_home / marker).is_symlink()
        for marker in _RWB_HOME_MARKERS
    )


def run_uninstall(
    home: Path, *, purge: bool = False, yes: bool = False
) -> tuple[dict[str, Any], int]:
    """Stop daemon, remove autostart, shims, pointer, and optionally purge <RWB_HOME>."""
    try:
        target_home = _validate_install_dir(home)
    except RuntimeError as exc:
        return {"ok": False, "error": str(exc)}, EXIT_INTEGRITY_FAILED
    if purge and target_home.exists():
        if not _has_rwb_home_marker(target_home):
            return {"ok": False, "error": "not_an_rwb_home"}, EXIT_INTEGRITY_FAILED
        if not yes:
            if not sys.stdin.isatty():
                return {"ok": False, "error": "confirmation_required"}, EXIT_ERROR
            ans = input(f"确认彻底删除 {target_home} 及其全部凭据与缓存？[y/N]: ").strip().lower()
            if ans not in {"y", "yes"}:
                return {"ok": False, "error": "cancelled_by_user"}, EXIT_ERROR
    stop_res = _stop_bridge_daemon(target_home)
    auto_res = _uninstall_autostart()
    removed_shims: list[str] = []
    if os.name == "nt":
        bin_dir = target_home / "bin"
        for name in ("rwb.cmd", "rwb-bridge.cmd"):
            cand = bin_dir / name
            if cand.is_file() and (
                "RWB-BRIDGE-SHIM" in _read_head_bytes(cand) or name == "rwb-bridge.cmd"
            ):
                cand.unlink(missing_ok=True)
                removed_shims.append(str(cand))
        _update_windows_user_path(remove_dir=bin_dir)
    else:
        local_bin = Path.home() / ".local" / "bin"
        for name in ("rwb", "rwb-bridge"):
            cand = local_bin / name
            if not cand.exists() and not cand.is_symlink():
                continue
            content = _read_head_bytes(cand)
            if "RWB-BRIDGE-SHIM" in content or name == "rwb-bridge":
                cand.unlink(missing_ok=True)
                removed_shims.append(str(cand))
    pointer = _pointer_file()
    pointer_removed = False
    if pointer.is_file() and not _is_symlink_or_reparse(pointer):
        try:
            ptr_val = (
                _read_regular_file_bounded(pointer, max_bytes=4096)
                .decode("utf-8-sig", errors="replace")
                .splitlines()[0]
                .strip()
            )
            if ptr_val and Path(ptr_val).expanduser().resolve() == target_home:
                pointer.unlink(missing_ok=True)
                pointer_removed = True
        except (OSError, IndexError):
            pass
    purged = False
    if purge and target_home.exists():
        shutil.rmtree(target_home, ignore_errors=True)
        purged = not target_home.exists()
    return {
        "ok": True,
        "stopped": stop_res.get("stopped", False),
        "autostart": auto_res,
        "removed_shims": removed_shims,
        "pointer_removed": pointer_removed,
        "purged": purged,
        "home_dir": str(target_home),
    }, EXIT_OK


def _print_result(data: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    for key, val in data.items():
        if isinstance(val, (dict, list)):
            print(f"{key}: {json.dumps(val, ensure_ascii=False)}")
        else:
            print(f"{key}: {val}")


def _dispatch_subcommand(subcmd: str, rest: list[str]) -> int:
    sub_parser = argparse.ArgumentParser(prog=f"rwb {subcmd}")
    sub_parser.add_argument("--dir", default="", help="指定安装/运行目录（覆盖 RWB_HOME）")
    sub_parser.add_argument("--json", dest="as_json", action="store_true", help="输出结构化 JSON")
    sub_parser.add_argument("--yes", "-y", action="store_true", help="非交互自动确认")
    if subcmd in {"install", "login"}:
        sub_parser.add_argument("--url", default="", help="服务器地址")
        sub_parser.add_argument("--token", default="", help="个人令牌 (rwb_pat_...)")
    if subcmd == "install":
        sub_parser.add_argument("--no-autostart", action="store_true", help="跳过开机自启")
    if subcmd == "login":
        sub_parser.add_argument("--open", action="store_true", help="打开浏览器授权页")
    if subcmd == "doctor":
        sub_parser.add_argument("--export", default="", help="导出脱敏诊断压缩包路径")
    if subcmd == "config":
        sub_parser.add_argument("--cache-max-mb", type=int, default=None, help="本机缓存上限 (MB)")
        sub_parser.add_argument(
            "--reports-dir", default=None, help="本机只读研报目录（空字符串清除）"
        )
        sub_parser.add_argument("--show", action="store_true", help="仅展示当前本机配置")
    if subcmd == "move":
        sub_parser.add_argument("target_dir", help="新安装目录路径")
    if subcmd == "uninstall":
        sub_parser.add_argument("--purge", action="store_true", help="同时删除凭据与缓存目录")

    sargs = sub_parser.parse_args(rest)
    try:
        home = resolve_rwb_home(sargs.dir or None)
    except RuntimeError as exc:
        _print_result({"ok": False, "error": str(exc)}, as_json=sargs.as_json)
        return EXIT_INTEGRITY_FAILED
    load_local_env_file(rwb_home=home)
    url = os.environ.get("RWB_BRIDGE_URL", "").strip()
    token = os.environ.get("RWB_BRIDGE_TOKEN", "").strip()

    if subcmd == "status":
        res = _bridge_daemon_status(home)
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK
    if subcmd == "start":
        res = _start_bridge_daemon(home, url=url, token=token)
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK if res.get("ok") else EXIT_ERROR
    if subcmd == "stop":
        res = _stop_bridge_daemon(home)
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK
    if subcmd == "diagnose":
        executor = LocalExecutor(mode="auto", rwb_home=home)
        res = executor.diagnose_sources()
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return EXIT_OK
    if subcmd == "doctor":
        report, code = run_doctor(
            home,
            url=url,
            token=token,
            export_zip=sargs.export or None,
        )
        if sargs.as_json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            free_gb = (
                f"{report['disk_free_bytes'] / (1024**3):.1f} GB"
                if isinstance(report.get("disk_free_bytes"), int)
                else "未知"
            )
            srv = report["server"]
            print("======================================================")
            print(f"  Research Workbench Doctor (rwb v{report['client_version']})")
            print("======================================================")
            print(f"  Python / 系统 : {report['python_version']} ({report['platform']})")
            print(f"  安装目录      : {report['home_dir']} (剩余空间 {free_gb})")
            print(
                f"  后台守护      : {'运行中 (PID ' + str(report['daemon']['pid']) + ')' if report['daemon']['running'] else '未运行'}"
                f" | 开机自启: {'已开启' if report['daemon']['autostart_installed'] else '未开启'}"
            )
            print(
                f"  服务器连通    : {'正常' if srv['auth_ok'] else ('鉴权失效 (401)' if srv['status_code'] == 401 else '未连通')}"
                f"{' · ' + str(srv['latency_ms']) + ' ms' if srv['latency_ms'] is not None else ''}"
            )
            print(f"  就绪数据源    : {', '.join(report['sources_ready']) or '无'}")
            if report.get("exported_zip"):
                print(f"  诊断包已导出  : {report['exported_zip']}")
        return code
    if subcmd == "update":
        if not url or not token:
            _print_result(
                {"ok": False, "error": "bridge_config_missing"},
                as_json=sargs.as_json,
            )
            return EXIT_CONFIG_MISSING
        res = perform_self_update(home, url, token, restart_daemon=True)
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK if res.get("ok") else int(res.get("exit_code") or EXIT_ERROR)
    if subcmd == "rollback":
        res = perform_rollback(home)
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK if res.get("ok") else int(res.get("exit_code") or EXIT_ERROR)
    if subcmd == "config":
        executor = LocalExecutor(mode="auto", rwb_home=home)
        if sargs.cache_max_mb is None and sargs.reports_dir is None:
            res = executor.execute_prefs_get()
            _print_result(res, as_json=sargs.as_json)
            return EXIT_OK
        payload: dict[str, Any] = {}
        if sargs.cache_max_mb is not None:
            payload["cache_max_mb"] = sargs.cache_max_mb
        if sargs.reports_dir is not None:
            payload["reports_dir"] = sargs.reports_dir
        try:
            res = executor.execute_prefs_set({"payload": payload})
        except RuntimeError as exc:
            _print_result({"ok": False, "error": str(exc)}, as_json=sargs.as_json)
            return EXIT_ERROR
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK
    if subcmd == "move":
        res, code = run_move(home, sargs.target_dir)
        _print_result(res, as_json=sargs.as_json)
        return code
    if subcmd == "login":
        target_url = (sargs.url or url).strip().rstrip("/")
        target_token = (sargs.token or "").strip()
        if sargs.open and target_url:
            webbrowser.open(f"{target_url}/#/settings/data")
        if not target_token and not sargs.yes and sys.stdin.isatty():
            target_token = input("请粘贴新的个人令牌 (rwb_pat_...): ").strip()
        if not target_url or not target_token:
            _print_result(
                {"ok": False, "error": "url_and_token_required"},
                as_json=sargs.as_json,
            )
            return EXIT_CONFIG_MISSING
        client = BridgeHTTPClient(target_url, target_token)
        try:
            st, _ = client.get_json("/api/server/data-bridge/status", timeout=10.0)
        except (urllib.error.URLError, TimeoutError, OSError):
            _print_result({"ok": False, "error": "network_unreachable"}, as_json=sargs.as_json)
            return EXIT_NETWORK_UNREACHABLE
        if st == 401:
            _print_result({"ok": False, "error": "auth_failed"}, as_json=sargs.as_json)
            return EXIT_AUTH_FAILED
        if st != 200:
            _print_result({"ok": False, "error": f"status_http_{st}"}, as_json=sargs.as_json)
            return EXIT_NETWORK_UNREACHABLE
        env_file = resolve_config_env_file(home)
        _update_env_keys(env_file, {"RWB_BRIDGE_URL": target_url, "RWB_BRIDGE_TOKEN": target_token})
        res = {"ok": True, "home_dir": str(home), "config_file": str(env_file)}
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK
    if subcmd == "install":
        target_url = (sargs.url or url).strip().rstrip("/")
        target_token = (sargs.token or token).strip()
        if not sargs.dir and not os.environ.get("RWB_HOME"):
            rec_dir, reason = recommend_install_dir(home)
            home = rec_dir
            if reason == "low_disk_space_recommended" and not sargs.as_json:
                print(f"[提示] 系统盘空间不足 5 GB，已自动推荐安装目录: {home}")
        home.mkdir(parents=True, exist_ok=True)
        for sub in ("bin", "releases", "cache", "connections", "logs", "wheelhouse"):
            (home / sub).mkdir(parents=True, exist_ok=True)
        _write_rwb_home_pointer(home)
        if target_url and target_token:
            _update_env_keys(
                home / "config.env",
                {"RWB_BRIDGE_URL": target_url, "RWB_BRIDGE_TOKEN": target_token},
            )
        slot_dir = home / "releases" / f"v{BRIDGE_CLIENT_VERSION}"
        slot_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(__file__).resolve(), slot_dir / "rwb_data_bridge.py")
        _switch_current_slot(home, slot_dir, f"v{BRIDGE_CLIENT_VERSION}")
        auto_res = None
        if not sargs.no_autostart:
            auto_res = _install_autostart(_active_script_path(home), rwb_home=home)
        res = {
            "ok": True,
            "home_dir": str(home),
            "version": BRIDGE_CLIENT_VERSION,
            "autostart": auto_res,
        }
        _print_result(res, as_json=sargs.as_json)
        return EXIT_OK
    if subcmd == "uninstall":
        res, code = run_uninstall(home, purge=bool(sargs.purge), yes=bool(sargs.yes))
        _print_result(res, as_json=sargs.as_json)
        return code
    return EXIT_ERROR


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Research Workbench 本机全数据源桥接客户端（所有数据源均在用户本机执行）"
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="打印当前客户端版本号后退出",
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
        help="可选自定义本机标识（默认自动生成并持久化至 <RWB_HOME>/device-id）",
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
        help="清空本机查询缓存（<RWB_HOME>/cache）后退出",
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
        "--merge-preset-env",
        nargs=2,
        metavar=("PRESET_FILE", "ENV_FILE"),
        help="将启动包预设的连接地址与令牌无损合并到本机配置（保留其他自定义配置）",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="只执行一轮轮询（便于调试）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    if raw_argv and raw_argv[0] in _SUBCOMMANDS:
        _configure_logging()
        return _dispatch_subcommand(raw_argv[0], raw_argv[1:])
    if "--version" in raw_argv:
        print(BRIDGE_CLIENT_VERSION)
        return EXIT_OK
    if "--merge-preset-env" in raw_argv:
        _configure_logging()
        args = build_parser().parse_args(raw_argv)
        try:
            res = _merge_preset_env_file(
                Path(args.merge_preset_env[0]),
                Path(args.merge_preset_env[1]),
            )
        except (OSError, RuntimeError) as exc:
            log.error("merge_preset_env_failed: %s", type(exc).__name__)
            print(json.dumps({"ok": False, "error": "merge_preset_env_failed"}, ensure_ascii=False))
            return EXIT_ERROR
        print(json.dumps(res, ensure_ascii=False))
        return EXIT_OK if res.get("ok") else EXIT_ERROR

    _configure_logging()
    load_local_env_file()
    args = build_parser().parse_args(raw_argv)

    try:
        rwb_home = resolve_rwb_home()
    except RuntimeError as exc:
        log.error("rwb_home_invalid: %s", exc)
        return EXIT_INTEGRITY_FAILED
    if args.install_autostart:
        res = _install_autostart(_active_script_path(rwb_home), rwb_home=rwb_home)
        print(json.dumps(res, ensure_ascii=False))
        return EXIT_OK if res.get("ok") else EXIT_ERROR
    if args.uninstall_autostart:
        res = _uninstall_autostart()
        print(json.dumps(res, ensure_ascii=False))
        return EXIT_OK if res.get("ok") else EXIT_ERROR
    validated_reports_dir: Path | None = None
    raw_reports_arg = (args.reports_dir or "").strip()
    if raw_reports_arg:
        try:
            candidate_dir = Path(raw_reports_arg).expanduser()
            if not candidate_dir.exists() or not candidate_dir.is_dir():
                log.error("--reports-dir 目录不存在或不是有效目录: %s", raw_reports_arg)
                return EXIT_CONFIG_MISSING
            validated_reports_dir = candidate_dir.resolve()
        except (OSError, RuntimeError):
            log.error("--reports-dir 目录无效或存在符号链接循环: %s", raw_reports_arg)
            return EXIT_CONFIG_MISSING
    executor = LocalExecutor(
        mode=args.mode,
        reports_dir=validated_reports_dir,
        device_name=args.device_name or None,
        device_role=args.device_role,
        rwb_home=rwb_home,
        bridge_url=args.url or "",
        bridge_token=args.token or "",
    )
    if args.clear_cache:
        removed = executor.cache.clear()
        print(json.dumps({"cleared": removed, "cache_dir": str(executor.cache.cache_dir)}))
        return EXIT_OK
    if args.check:
        print(
            json.dumps(
                executor.diagnose_sources(),
                ensure_ascii=False,
                indent=2,
            )
        )
        return EXIT_OK

    if not args.url or not args.token:
        log.error("必须提供 --url（或 RWB_BRIDGE_URL）与 --token（或 RWB_BRIDGE_TOKEN）")
        return EXIT_CONFIG_MISSING

    logs_dir = rwb_home / "logs"
    _configure_logging(logs_dir, to_file=True)
    instance_lock = BridgeInstanceLock(logs_dir / "bridge.lock")
    if not args.once and not instance_lock.acquire():
        log.warning("同目录已有运行中的 RWB 本地数据桥实例（锁文件被占用），跳过重复启动。")
        return EXIT_OK
    pid_file = logs_dir / "bridge.pid"
    stop_sentinel = logs_dir / "bridge.stop"
    if not args.once:
        stop_sentinel.unlink(missing_ok=True)
        _write_pid_record(pid_file, script_path=Path(__file__), version=BRIDGE_CLIENT_VERSION)

    sources = executor.detect_sources()
    client = BridgeHTTPClient(
        args.url,
        args.token,
        client_id=args.client_id or None,
        device_name=args.device_name or None,
        device_role=args.device_role,
    )

    class _GracefulStop(Exception):
        pass

    stopping = False
    in_job = False

    def _handle_signal(_signum: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True
        if not in_job:
            raise _GracefulStop

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    log.info(
        "Local Data Bridge v%s 启动: home=%s mode=%s platform=%s client_id=%s device_name=%s role=%s sources=%s",
        BRIDGE_CLIENT_VERSION,
        rwb_home,
        executor.mode,
        _platform_name(),
        client.client_id,
        client.device_name,
        client.device_role,
        sources,
    )
    backoff = 1.0
    consecutive_401 = 0
    exit_code = EXIT_OK
    try:
        while not stopping:
            if not args.once and stop_sentinel.exists():
                log.info("检测到协作停止信号，正在优雅退出...")
                break
            try:

                def _set_in_job(active: bool) -> None:
                    nonlocal in_job
                    in_job = active

                in_job = False
                processed = run_once(client, executor, on_job_state=_set_in_job)
                backoff = 1.0
                consecutive_401 = 0
                if executor.pending_restart:
                    log.info("客户端更新已就绪，正在平滑重启至新版本槽位...")
                    break
                if args.once:
                    break
                if processed:
                    continue
            except _GracefulStop:
                log.info("收到优雅停止信号，已中断空闲轮询。")
                break
            except Exception as exc:  # noqa: BLE001
                err_name = str(exc)
                if err_name == "bridge_auth_failed_401":
                    consecutive_401 += 1
                    log.error(
                        "个人令牌认证失败 (401, 第 %d/%d 次)，请检查令牌是否过期或执行 rwb login 重新绑定。",
                        consecutive_401,
                        CONSECUTIVE_401_LIMIT,
                    )
                    if args.once or consecutive_401 >= CONSECUTIVE_401_LIMIT:
                        exit_code = EXIT_AUTH_FAILED
                        break
                elif err_name == "bridge_protocol_upgrade_required":
                    log.error(
                        "当前客户端版本 v%s 低于服务端最低要求 v%s，已暂停轮询；请执行 rwb update 升级。",
                        BRIDGE_CLIENT_VERSION,
                        client.server_min_version or "",
                    )
                    exit_code = EXIT_INTEGRITY_FAILED
                    break
                else:
                    log.warning("Bridge 轮询异常（%.1fs 后重试）: %s", backoff, type(exc).__name__)
                    if args.once:
                        exit_code = EXIT_NETWORK_UNREACHABLE
                        break
                deadline = time.monotonic() + backoff
                while time.monotonic() < deadline and not stopping:
                    if not args.once and stop_sentinel.exists():
                        stopping = True
                        break
                    time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
                backoff = min(backoff * 2.0, 30.0)
    finally:
        client.disconnect()
        if not args.once:
            stop_sentinel.unlink(missing_ok=True)
            pid_file.unlink(missing_ok=True)
            instance_lock.release()
        log.info("Local Data Bridge 已断开")

    if executor.pending_restart and not args.once:
        next_script = _active_script_path(rwb_home)
        next_py = _active_python_path(rwb_home)
        reexec_args = [str(next_py), str(next_script), "--url", args.url, "--mode", args.mode]
        if args.client_id:
            reexec_args.extend(["--client-id", args.client_id])
        if args.device_name:
            reexec_args.extend(["--device-name", args.device_name])
        if args.device_role:
            reexec_args.extend(["--device-role", args.device_role])
        if args.reports_dir:
            reexec_args.extend(["--reports-dir", args.reports_dir])
        if os.name == "nt":
            _start_bridge_daemon(rwb_home, url=args.url, token=args.token)
            return EXIT_OK
        os.execv(str(next_py), reexec_args)
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
