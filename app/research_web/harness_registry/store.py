"""Shared persistent store and service facade for External Harnesses and Reports Agents."""

from __future__ import annotations

import copy
import json
import os
import re
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from core.observability import get_logger

from .access import (
    external_harness_access_status,
    is_external_harness_allowed,
    require_external_harness_access,
)
from .discovery import (
    discover_harness_models,
    extract_short_version,
    get_cached_cli_version,
    infer_external_dsh_transport,
    probe_profile,
    resolve_executable,
    resolve_secret_token,
    search_path,
    set_cached_cli_version,
    validate_external_dsh_endpoint,
    validate_http_url,
)
from .models import (
    BUILTIN_HARNESS_IDS,
    BUILTIN_HARNESSES,
    CustomModelEntry,
    HarnessMode,
    HarnessRegistryError,
    HarnessScope,
    ResolvedHarnessSpec,
    SaveHarnessRequest,
    UpdateHarnessRequest,
    UpdatePreferenceRequest,
    dedupe_models,
    is_fingpt_excluded,
)

log = get_logger(__name__)

_STORE_LOCK = threading.RLock()
_PROBE_CACHE: dict[str, dict[str, dict[str, Any]]] = {}

_OVERRIDE_KEYS: tuple[str, ...] = (
    "name",
    "description",
    "command",
    "args",
    "input_mode",
    "endpoint_url",
    "transport",
    "preferred_transport",
    "supports_acp",
    "acp_command",
    "acp_args",
    "app_path",
    "url_scheme",
    "mcp_config_path",
    "base_url",
    "url",
    "api_key_env",
    "auth_env",
    "system_prompt",
    "headers",
    "model",
    "default_model",
    "available_models",
    "custom_models",
    "custom_model_entries",
    "hidden_models",
    "model_order",
    "favorite_models",
    "model_labels_override",
    "model_flag",
    "working_dir",
    "timeout_seconds",
    "enabled",
    "fingpt_supported",
    "supports_streaming",
)

_REPORT_STATUS_MAP: dict[str, str] = {
    "ready": "ready",
    "not_installed": "missing_binary",
    "unconfigured": "needs_config",
    "disabled": "missing_binary",
    "error": "unreachable",
}

_LEGACY_DEFAULT_LABELS: dict[str, tuple[str, str]] = {
    "builtin-agy": ("Antigravity (agy)", "Antigravity"),
    "builtin-external-dsh": ("DeepSeek Harness (dsh)", "DeepSeek Harness"),
}


def _atomic_write_json(path: Path, payload: Any, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            with suppress(OSError):
                os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            with suppress(OSError):
                os.unlink(tmp)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(default)


def _default_registry_doc() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "custom_agents": [],
        "overrides": {},
        "default_agent_id": "",
        "workflow_defaults": {},
        "preference": {
            "harness_id": "",
            "model": "",
            "mode": "quick",
            "reasoning_effort": "",
            "updated_at": 0.0,
        },
    }


class HarnessRegistryStore:
    """Thread-safe atomic JSON registry shared by FinGPT and Report Workflows."""

    def __init__(self, store_root: Path) -> None:
        self.store_root = Path(store_root)
        self.root = self.store_root / "harness-registry"
        self.legacy_root = self.store_root / "report-agents"

    @property
    def registry_path(self) -> Path:
        return self.root / "registry.json"

    @property
    def secrets_path(self) -> Path:
        return self.root / ".secrets.json"

    @property
    def discovered_cache_path(self) -> Path:
        return self.root / "discovered-models-cache.json"

    def load_discovered_cache(self, harness_id: str) -> dict[str, Any] | None:
        raw = _read_json(self.discovered_cache_path, {})
        if not isinstance(raw, dict):
            return None
        entry = raw.get(harness_id)
        return copy.deepcopy(entry) if isinstance(entry, dict) else None

    def save_discovered_cache(self, harness_id: str, result: dict[str, Any]) -> None:
        with _STORE_LOCK, suppress(OSError):
            raw = _read_json(self.discovered_cache_path, {})
            if not isinstance(raw, dict):
                raw = {}
            existing = raw.get(harness_id) if isinstance(raw.get(harness_id), dict) else {}
            raw[harness_id] = {
                "default_model": str(result.get("default_model") or ""),
                "models": dedupe_models(result.get("models")),
                "model_labels": dict(result.get("model_labels") or {}),
                "model_reasoning_levels": copy.deepcopy(result.get("model_reasoning_levels") or {}),
                "model_default_reasoning": dict(result.get("model_default_reasoning") or {}),
                "source": str(result.get("source") or ""),
                "version": str(result.get("version") or existing.get("version") or ""),
                "discovered_at": time.time(),
            }
            _atomic_write_json(self.discovered_cache_path, raw)

    def save_discovered_version(self, harness_id: str, version: str) -> None:
        short = extract_short_version(version)
        if not short:
            return
        with _STORE_LOCK, suppress(OSError):
            raw = _read_json(self.discovered_cache_path, {})
            if not isinstance(raw, dict):
                raw = {}
            existing = raw.get(harness_id) if isinstance(raw.get(harness_id), dict) else {}
            existing["version"] = short
            raw[harness_id] = existing
            _atomic_write_json(self.discovered_cache_path, raw)

    def _migrate_legacy_if_needed(self) -> None:
        if self.registry_path.is_file():
            return
        legacy_reg = self.legacy_root / "registry.json"
        if not legacy_reg.is_file():
            return
        raw = _read_json(legacy_reg, {})
        if isinstance(raw, dict):
            doc = _default_registry_doc()
            doc["custom_agents"] = list(raw.get("custom_agents") or [])
            doc["overrides"] = dict(raw.get("overrides") or {})
            doc["default_agent_id"] = str(raw.get("default_agent_id") or "")
            doc["workflow_defaults"] = dict(raw.get("workflow_defaults") or {})
            _atomic_write_json(self.registry_path, doc)
        legacy_secrets = self.legacy_root / ".secrets.json"
        if legacy_secrets.is_file() and not self.secrets_path.is_file():
            raw_sec = _read_json(legacy_secrets, {})
            if isinstance(raw_sec, dict) and raw_sec:
                _atomic_write_json(self.secrets_path, raw_sec, mode=0o600)
        log.info("harness_registry_migrated_legacy", root=str(self.root))

    def load_registry(self) -> dict[str, Any]:
        self._migrate_legacy_if_needed()
        data = _read_json(self.registry_path, _default_registry_doc())
        if not isinstance(data, dict):
            data = _default_registry_doc()
        data.setdefault("schema_version", 2)
        data.setdefault("custom_agents", [])
        data.setdefault("overrides", {})
        data.setdefault("default_agent_id", "")
        data.setdefault("workflow_defaults", {})
        pref = data.get("preference")
        if not isinstance(pref, dict):
            pref = {}
        pref.setdefault("harness_id", "")
        pref.setdefault("model", "")
        pref.setdefault("mode", "quick")
        pref.setdefault("reasoning_effort", "")
        pref.setdefault("updated_at", 0.0)
        data["preference"] = pref
        return data

    def save_registry(self, data: dict[str, Any]) -> None:
        _atomic_write_json(self.registry_path, data)

    def load_secrets(self) -> dict[str, str]:
        self._migrate_legacy_if_needed()
        raw = _read_json(self.secrets_path, {})
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items() if isinstance(v, str)}

    def save_secret(self, key: str, value: str | None) -> None:
        secrets = self.load_secrets()
        if value:
            secrets[key] = value
        elif value == "":
            secrets.pop(key, None)
        _atomic_write_json(self.secrets_path, secrets, mode=0o600)

    def cache_key(self) -> str:
        return str(self.root.resolve())

    def get_last_probe(self, harness_id: str) -> dict[str, Any] | None:
        bucket = _PROBE_CACHE.get(self.cache_key())
        if not bucket:
            return None
        cached = bucket.get(harness_id)
        return copy.deepcopy(cached) if cached else None

    def set_last_probe(self, harness_id: str, probe: dict[str, Any]) -> None:
        bucket = _PROBE_CACHE.setdefault(self.cache_key(), {})
        bucket[harness_id] = copy.deepcopy(probe)


def _normalize_adapter_type(entry: dict[str, Any]) -> str:
    explicit = str(entry.get("adapter_type") or entry.get("adapter") or "").strip()
    if explicit:
        return explicit
    kind = str(entry.get("kind") or "local_cli")
    if kind == "external_dsh":
        return "external_dsh"
    if kind == "local_cli":
        return "generic_cli"
    return kind


def _effective_fingpt_supported(entry: dict[str, Any]) -> bool:
    if is_fingpt_excluded(
        harness_id=str(entry.get("id") or ""),
        name=str(entry.get("name") or ""),
        command=str(entry.get("command") or ""),
        app_path=str(entry.get("app_path") or ""),
        kind=str(entry.get("kind") or ""),
    ):
        return False
    explicit = entry.get("fingpt_supported")
    if explicit is not None:
        return bool(explicit)
    kind = str(entry.get("kind") or "")
    if kind == "external_dsh":
        return True
    if kind == "local_cli":
        return bool(entry.get("supports_streaming", True))
    return False


def _normalize_custom_model_entries(
    raw_entries: Any,
    legacy_custom_models: Any = None,
) -> list[dict[str, str]]:
    """Return deduplicated [{id, label}] entries synced with legacy custom_models."""
    seen: set[str] = set()
    entries: list[dict[str, str]] = []
    if isinstance(raw_entries, list):
        for raw in raw_entries:
            if isinstance(raw, CustomModelEntry):
                mid = raw.id.strip()
                label = raw.label.strip()
            elif isinstance(raw, dict):
                mid = str(raw.get("id") or "").strip()
                label = str(raw.get("label") or "").strip()
            elif isinstance(raw, str):
                mid = raw.strip()
                label = ""
            else:
                continue
            if not mid or mid in seen:
                continue
            seen.add(mid)
            entries.append({"id": mid, "label": label})
    for raw_id in dedupe_models(legacy_custom_models):
        if raw_id not in seen:
            seen.add(raw_id)
            entries.append({"id": raw_id, "label": ""})
    return entries


def _normalize_labels_override(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key, val in raw.items():
        k = str(key or "").strip()
        v = str(val or "").strip()
        if k and v:
            cleaned[k] = v
    return cleaned


def _public_profile(
    profile: dict[str, Any],
    secrets: dict[str, str],
    last_probe: dict[str, Any] | None = None,
    *,
    discovered: dict[str, Any] | None = None,
    version: str = "",
) -> dict[str, Any]:
    item = copy.deepcopy(profile)
    kind = str(item["kind"])
    enabled = bool(item.get("enabled", True))
    item["enabled"] = enabled

    adapter_type = _normalize_adapter_type(item)
    item["adapter_type"] = adapter_type
    item["adapter"] = adapter_type
    item.setdefault("tier", "custom" if not item.get("builtin") else "extensible")
    item["fingpt_supported"] = _effective_fingpt_supported(item)
    item.setdefault("reports_supported", kind != "external_dsh")
    item.setdefault("supports_streaming", kind in {"local_cli", "external_dsh"})
    item.setdefault(
        "supports_session_resume",
        adapter_type in {"codex", "claude_code", "antigravity", "external_dsh"},
    )
    item.setdefault("supports_mcp", kind in {"local_cli", "external_dsh", "desktop_app", "mcp"})
    item.setdefault("supports_web_search", kind in {"local_cli", "external_dsh"})

    disc_default = str((discovered or {}).get("default_model") or "").strip()
    disc_models = dedupe_models((discovered or {}).get("models"))
    disc_labels = dict((discovered or {}).get("model_labels") or {})
    disc_reasoning_levels = dict((discovered or {}).get("model_reasoning_levels") or {})
    disc_default_reasoning = dict((discovered or {}).get("model_default_reasoning") or {})
    disc_source = str((discovered or {}).get("source") or "").strip()

    explicit_default = str(item.get("default_model") or item.get("model") or "").strip()
    default_model = explicit_default or disc_default

    user_models = dedupe_models(item.get("available_models"))
    custom_entries = _normalize_custom_model_entries(
        item.get("custom_model_entries"), item.get("custom_models")
    )
    custom_models = [entry["id"] for entry in custom_entries]
    custom_id_set = set(custom_models)
    custom_label_map = {entry["id"]: entry["label"] for entry in custom_entries if entry["label"]}

    hidden_models = dedupe_models(item.get("hidden_models"))
    hidden_set = set(hidden_models)
    favorite_models = dedupe_models(item.get("favorite_models"))
    favorite_set = set(favorite_models)
    model_order = dedupe_models(item.get("model_order"))
    order_rank = {mid: idx for idx, mid in enumerate(model_order)}
    labels_override = _normalize_labels_override(item.get("model_labels_override"))

    base_models = user_models if user_models else disc_models
    all_candidates = dedupe_models(
        [*base_models, *custom_models, *([default_model] if default_model else [])]
    )

    # Order: enabled items first (explicit model_order, then favorites, then discovery order),
    # followed by hidden items (explicit model_order, then discovery order).
    indexed = list(enumerate(all_candidates))
    enabled_pairs = [(idx, mid) for idx, mid in indexed if mid not in hidden_set]
    hidden_pairs = [(idx, mid) for idx, mid in indexed if mid in hidden_set]

    enabled_pairs.sort(
        key=lambda pair: (
            0 if pair[1] in order_rank else 1,
            (
                order_rank.get(pair[1], 0)
                if pair[1] in order_rank
                else (0 if pair[1] in favorite_set else 1)
            ),
            pair[0],
        )
    )
    hidden_pairs.sort(
        key=lambda pair: (
            0 if pair[1] in order_rank else 1,
            order_rank.get(pair[1], 0),
            pair[0],
        )
    )

    model_entries: list[dict[str, Any]] = []
    effective_labels: dict[str, str] = {}
    for pos, (_orig_idx, mid) in enumerate([*enabled_pairs, *hidden_pairs]):
        custom_or_disc_label = (
            labels_override.get(mid) or custom_label_map.get(mid) or disc_labels.get(mid) or ""
        )
        if custom_or_disc_label:
            effective_labels[mid] = custom_or_disc_label
        levels_for_mid = copy.deepcopy(disc_reasoning_levels.get(mid) or [])
        default_effort = str(disc_default_reasoning.get(mid) or "").strip()
        if not levels_for_mid:
            default_effort = ""
        model_entries.append(
            {
                "id": mid,
                "label": custom_or_disc_label or mid,
                "custom": mid in custom_id_set,
                "enabled": mid not in hidden_set,
                "favorite": mid in favorite_set,
                "order": pos,
                "reasoning_levels": levels_for_mid,
                "default_reasoning_effort": default_effort,
            }
        )

    enabled_model_ids = [entry["id"] for entry in model_entries if entry["enabled"]]
    all_model_ids = [entry["id"] for entry in model_entries]

    # If the discovered default_model was explicitly hidden by the user, do not surface it as active default.
    if default_model and default_model in hidden_set:
        default_model = enabled_model_ids[0] if enabled_model_ids else ""

    item["default_model"] = default_model
    item["model"] = default_model
    item["available_models"] = list(enabled_model_ids)
    item["models"] = list(enabled_model_ids)
    item["all_models"] = list(all_model_ids)
    item["custom_models"] = custom_models
    item["custom_model_entries"] = custom_entries
    item["hidden_models"] = hidden_models
    item["favorite_models"] = favorite_models
    item["model_order"] = model_order
    item["model_labels_override"] = labels_override
    item["model_entries"] = model_entries
    item["discovered_models"] = disc_models
    item["model_labels"] = effective_labels
    item["model_discovery_source"] = disc_source
    item["enabled_model_count"] = len(enabled_model_ids)
    item["hidden_model_count"] = len(hidden_pairs)
    item["total_model_count"] = len(model_entries)
    probe_ver = extract_short_version(str((last_probe or {}).get("version") or ""))
    item["version"] = probe_ver or extract_short_version(version)
    item.setdefault("command", "")
    item.setdefault("args", [])
    item.setdefault("input_mode", "arg")
    item.setdefault("endpoint_url", "")
    item.setdefault("transport", "")
    item.setdefault("model_flag", "--model")
    item.setdefault("working_dir", "")
    item.setdefault("description", "")
    item.setdefault("timeout_seconds", 150)

    has_secret = bool(resolve_secret_token(item, secrets))
    item["has_secret"] = has_secret

    raw_transport = str(item.get("transport") or "").strip().lower()
    acp_command = str(item.get("acp_command") or "").strip()
    acp_args = [str(a) for a in (item.get("acp_args") or []) if str(a) != ""]
    if raw_transport == "acp" and not acp_command and str(item.get("command") or "").strip():
        acp_command = str(item.get("command") or "").strip()
        if not acp_args and item.get("args"):
            acp_args = [str(a) for a in (item.get("args") or []) if str(a) != ""]

    supports_acp = bool(item.get("supports_acp")) or bool(acp_command) or raw_transport == "acp"
    resolved_acp = resolve_executable(acp_command) if acp_command else None
    raw_preferred = str(item.get("preferred_transport") or "auto").strip().lower()
    if raw_preferred not in {"auto", "acp", "cli", "http", "ws"}:
        raw_preferred = "auto"
    if raw_preferred == "auto" and raw_transport == "acp":
        raw_preferred = "acp"

    item["supports_acp"] = supports_acp
    item["acp_command"] = acp_command
    item["acp_args"] = acp_args
    item["resolved_acp_command"] = resolved_acp or ""
    item["preferred_transport"] = raw_preferred
    item["effective_transport"] = ""

    if kind == "local_cli":
        resolved = resolve_executable(str(item.get("command") or ""))
        if raw_preferred == "acp":
            eff_transport = "acp"
        elif raw_preferred == "cli":
            eff_transport = "cli"
        elif supports_acp and resolved_acp:
            eff_transport = "acp"
        elif resolved:
            eff_transport = "cli"
        elif supports_acp and not str(item.get("command") or "").strip():
            eff_transport = "acp"
        else:
            eff_transport = "cli"
        item["effective_transport"] = eff_transport
        item["transport"] = eff_transport
        item["executable_path"] = resolved or (resolved_acp or "")
        item["resolved_command"] = (
            (resolved_acp or "") if eff_transport == "acp" else (resolved or "")
        )
        if not enabled:
            item["available"] = False
            item["status"] = "disabled"
            item["status_label"] = "已停用"
        elif eff_transport == "acp":
            if resolved_acp:
                item["available"] = True
                item["status"] = "ready"
                item["status_label"] = f"已就绪 (ACP) · {resolved_acp}"
            elif not acp_command:
                item["available"] = False
                item["status"] = "unconfigured"
                item["status_label"] = "待配置 · 请填写 ACP 命令"
            else:
                item["available"] = False
                item["status"] = "not_installed"
                item["status_label"] = f"未检测到 ACP 命令：{acp_command}"
        elif resolved:
            item["available"] = True
            item["status"] = "ready"
            item["status_label"] = f"已就绪 · {resolved}"
        else:
            item["available"] = False
            item["status"] = "not_installed"
            item["status_label"] = f"未检测到命令：{item.get('command', '')}"
    elif kind == "external_dsh":
        item["is_managed_builtin_dsh"] = False
        endpoint = str(
            item.get("endpoint_url") or item.get("base_url") or item.get("url") or ""
        ).strip()
        item["endpoint_url"] = endpoint
        command = str(item.get("command") or "").strip()
        inferred = infer_external_dsh_transport(item)
        if raw_preferred == "acp":
            eff_transport = "acp"
        elif raw_preferred in {"cli", "http", "ws"}:
            eff_transport = raw_preferred
        elif supports_acp and resolved_acp:
            eff_transport = "acp"
        else:
            eff_transport = inferred or ("cli" if command else "")
        item["effective_transport"] = eff_transport
        item["transport"] = eff_transport
        if not enabled:
            item["executable_path"] = ""
            item["resolved_command"] = ""
            item["available"] = False
            item["status"] = "disabled"
            item["status_label"] = "已停用"
        elif eff_transport == "acp":
            item["executable_path"] = resolved_acp or ""
            item["resolved_command"] = resolved_acp or ""
            if resolved_acp:
                item["available"] = True
                item["status"] = "ready"
                item["status_label"] = f"DeepSeek Harness (ACP) · {resolved_acp}"
            elif not acp_command:
                item["available"] = False
                item["status"] = "unconfigured"
                item["status_label"] = "待配置 · 请填写 ACP 命令"
            else:
                item["available"] = False
                item["status"] = "not_installed"
                item["status_label"] = f"未检测到 ACP 命令：{acp_command}"
        elif eff_transport in {"http", "ws"} and endpoint:
            netloc = urlsplit(endpoint).netloc or endpoint
            item["executable_path"] = ""
            item["resolved_command"] = endpoint
            item["available"] = True
            item["status"] = "ready"
            item["status_label"] = f"DeepSeek Harness ({eff_transport.upper()}) · {netloc}"
        elif eff_transport == "cli" and command:
            resolved = resolve_executable(command)
            item["executable_path"] = resolved or ""
            item["resolved_command"] = resolved or ""
            if resolved:
                item["available"] = True
                item["status"] = "ready"
                item["status_label"] = f"已就绪 · {resolved}"
            else:
                item["available"] = False
                item["status"] = "not_installed"
                item["status_label"] = f"未检测到命令：{command}"
        else:
            item["executable_path"] = ""
            item["resolved_command"] = ""
            item["available"] = False
            item["status"] = "unconfigured"
            item["status_label"] = "待配置 · 请填写 dsh 命令或 HTTP/WS 地址"
    elif kind == "desktop_app":
        raw_app = str(item.get("app_path") or "").strip()
        expanded = Path(raw_app).expanduser() if raw_app else None
        exists = bool(expanded and expanded.exists())
        item["executable_path"] = str(expanded) if exists and expanded else ""
        item["resolved_command"] = item["executable_path"]
        item["available"] = exists and enabled
        if not enabled:
            item["status"] = "disabled"
            item["status_label"] = "已停用"
        elif exists and expanded:
            item["status"] = "ready"
            item["status_label"] = f"桌面端已安装 · {expanded}"
        else:
            item["status"] = "not_installed"
            item["status_label"] = f"未检测到应用：{raw_app or '未设置路径'}"
    elif kind == "webhook":
        has_url = bool(item.get("url"))
        item["executable_path"] = ""
        item["resolved_command"] = str(item.get("url") or "")
        item["available"] = has_url and enabled
        item["status"] = "disabled" if not enabled else ("ready" if has_url else "unconfigured")
        item["status_label"] = (
            f"Webhook · {urlsplit(str(item.get('url') or '')).netloc or '待配置'}"
        )
    elif kind == "openai_compatible":
        has_cfg = bool(item.get("base_url")) and bool(default_model)
        item["executable_path"] = ""
        item["resolved_command"] = str(item.get("base_url") or "")
        item["available"] = has_cfg and enabled
        item["status"] = "disabled" if not enabled else ("ready" if has_cfg else "unconfigured")
        item["status_label"] = (
            f"{default_model or '未设模型'} · {urlsplit(str(item.get('base_url') or '')).netloc or '待配置'}"
        )
    else:
        item["executable_path"] = ""
        item["resolved_command"] = "mcp"
        item["available"] = enabled
        item["status"] = "ready" if enabled else "disabled"
        item["status_label"] = "MCP 连接" if enabled else "已停用"

    item["last_probe"] = last_probe
    item.pop("api_key", None)
    item.pop("auth_token", None)
    return item


def _resolve_model_and_effort(
    profile: dict[str, Any],
    requested_model: str,
    requested_effort: str = "",
) -> tuple[str, str, str]:
    """Resolve `(concrete_model_id, base_model_id, reasoning_effort)` for a profile.

    - If `requested_model` matches a base model with `reasoning_levels`:
      * Uses `requested_effort` (if valid) else `default_reasoning_effort`.
      * If the matched level defines `model_id` (e.g. Antigravity's `gemini-4-neon-high`),
        returns `(level["model_id"], base_id, level["id"])`.
      * Otherwise (e.g. Codex / Claude), returns `(base_id, base_id, effort)`.
    - Backward compatibility: if `requested_model` directly matches a variant's `model_id`
      (e.g. caller passed `"gemini-4-neon-high"` directly), resolves cleanly to
      `(variant_id, base_id, level_id)`.
    """
    model_str = str(requested_model or "").strip()
    effort_str = str(requested_effort or "").strip().lower()
    entries = profile.get("model_entries") or []
    if not model_str:
        return "", "", effort_str

    # 1. Exact base model match
    for entry in entries:
        if not isinstance(entry, dict) or entry.get("id") != model_str:
            continue
        levels = entry.get("reasoning_levels") or []
        if not levels:
            return model_str, model_str, effort_str
        by_lvl = {
            str(lvl.get("id") or "").strip().lower(): lvl
            for lvl in levels
            if isinstance(lvl, dict) and lvl.get("id")
        }
        normalized_effort = effort_str
        if normalized_effort == "none" and "none" not in by_lvl and "off" in by_lvl:
            normalized_effort = "off"
        chosen_effort = (
            normalized_effort
            if normalized_effort and normalized_effort in by_lvl
            else str(entry.get("default_reasoning_effort") or "").strip().lower()
        )
        matched = by_lvl.get(chosen_effort)
        if matched is None and not effort_str and levels:
            matched = levels[0]
            chosen_effort = str(matched.get("id") or "").strip().lower()
        if matched is not None:
            variant_id = str(matched.get("model_id") or "").strip()
            if variant_id:
                return variant_id, model_str, chosen_effort
            return model_str, model_str, chosen_effort
        return model_str, model_str, effort_str

    # 2. Backward-compatible raw variant model_id match (e.g. `gemini-4-neon-high`)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        base_id = str(entry.get("id") or "").strip()
        for lvl in entry.get("reasoning_levels") or []:
            if not isinstance(lvl, dict):
                continue
            variant_id = str(lvl.get("model_id") or "").strip()
            if variant_id and variant_id == model_str:
                lvl_id = str(lvl.get("id") or "").strip().lower()
                # If caller also supplied an explicit different effort for this base, honor it
                if effort_str and effort_str != lvl_id:
                    return _resolve_model_and_effort(profile, base_id, effort_str)
                return variant_id, base_id, lvl_id

    return model_str, model_str, effort_str


def _to_report_profile(profile: dict[str, Any]) -> dict[str, Any]:
    """Project a shared harness profile to the legacy Reports agent schema."""
    item = copy.deepcopy(profile)
    item["status"] = _REPORT_STATUS_MAP.get(str(item.get("status") or ""), "missing_binary")
    return item


class HarnessRegistryService:
    """Workbench-shared External Harness Registry used by FinGPT, Settings, and Reports."""

    def __init__(self, store_root: Path, *, service: Any = None) -> None:
        self.store = HarnessRegistryStore(store_root)
        self._service = service

    # ---- Access Guard ----

    def access_status(self) -> dict[str, Any]:
        return external_harness_access_status(self._service)

    def is_allowed(self) -> bool:
        return is_external_harness_allowed(self._service)

    def require_access(self) -> None:
        require_external_harness_access(self._service)

    # ---- Internal Profile Merging ----

    def _discover_for_entry(
        self,
        entry: dict[str, Any],
        *,
        force_cli: bool = False,
        bypass_cache: bool = False,
    ) -> tuple[dict[str, Any] | None, str]:
        kind = str(entry.get("kind") or "")
        if kind not in {"local_cli", "external_dsh"}:
            return None, ""
        if kind == "external_dsh" and infer_external_dsh_transport(entry) in {"http", "ws"}:
            return None, ""
        resolved = resolve_executable(str(entry.get("command") or ""))
        if not resolved:
            return None, ""
        hid = str(entry.get("id") or "")
        disk_cache = self.store.load_discovered_cache(hid)
        discovered = discover_harness_models(
            entry,
            resolved_command=resolved,
            force_cli=force_cli,
            bypass_cache=bypass_cache,
            disk_cache=disk_cache,
            on_async_result=lambda res, _hid=hid: self.store.save_discovered_cache(_hid, res),
        )
        disk_ver = str((disk_cache or {}).get("version") or "")
        version = get_cached_cli_version(
            resolved,
            disk_version=disk_ver,
            on_async_version=lambda ver, _hid=hid: self.store.save_discovered_version(_hid, ver),
        )
        return discovered, version

    def _all_profiles(self) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
        reg = self.store.load_registry()
        secrets = self.store.load_secrets()
        overrides = reg.get("overrides") or {}
        merged: list[dict[str, Any]] = []
        for base in BUILTIN_HARNESSES:
            entry = copy.deepcopy(base)
            override = overrides.get(entry["id"])
            if isinstance(override, dict):
                for key in _OVERRIDE_KEYS:
                    if key in override:
                        entry[key] = override[key]
                legacy_pair = _LEGACY_DEFAULT_LABELS.get(entry["id"])
                if legacy_pair is not None and entry.get("name") == legacy_pair[0]:
                    entry["name"] = legacy_pair[1]
                if "default_model" in override and "model" not in override:
                    entry["model"] = override["default_model"]
                elif "model" in override and "default_model" not in override:
                    entry["default_model"] = override["model"]
            entry.setdefault("enabled", True)
            discovered, version = self._discover_for_entry(entry)
            merged.append(
                _public_profile(
                    entry,
                    secrets,
                    self.store.get_last_probe(entry["id"]),
                    discovered=discovered,
                    version=version,
                )
            )
        for custom in reg.get("custom_agents") or []:
            if not isinstance(custom, dict) or not custom.get("id"):
                continue
            entry = copy.deepcopy(custom)
            entry["builtin"] = False
            entry.setdefault("enabled", True)
            discovered, version = self._discover_for_entry(entry)
            merged.append(
                _public_profile(
                    entry,
                    secrets,
                    self.store.get_last_probe(str(entry["id"])),
                    discovered=discovered,
                    version=version,
                )
            )
        return merged, reg, secrets

    def _effective_preference(
        self, items: list[dict[str, Any]], reg: dict[str, Any]
    ) -> dict[str, Any]:
        pref = dict(reg.get("preference") or {})
        saved_id = str(pref.get("harness_id") or "").strip()
        saved_model = str(pref.get("model") or "").strip()
        saved_effort = str(pref.get("reasoning_effort") or "").strip().lower()
        saved_mode: HarnessMode = (
            pref.get("mode") if pref.get("mode") in {"quick", "deep", "agent"} else "quick"
        )
        updated_at = float(pref.get("updated_at") or 0.0)

        fingpt_items = [it for it in items if it.get("fingpt_supported")]
        selected = next((it for it in fingpt_items if it["id"] == saved_id), None)
        if selected is not None:
            effective_id = selected["id"]
            effective_model = saved_model or str(selected.get("default_model") or "")
            _concrete, _base, effective_effort = _resolve_model_and_effort(
                selected, effective_model, saved_effort
            )
        else:
            first_ready = next((it for it in fingpt_items if it.get("available")), None)
            fallback = first_ready or (fingpt_items[0] if fingpt_items else None)
            effective_id = str(fallback["id"]) if fallback else ""
            effective_model = str(fallback.get("default_model") or "") if fallback else ""
            if fallback is not None:
                _concrete, _base, effective_effort = _resolve_model_and_effort(
                    fallback, effective_model, ""
                )
            else:
                effective_effort = ""

        return {
            "allowed": True,
            "access_allowed": True,
            "harness_id": saved_id,
            "model": saved_model,
            "mode": saved_mode,
            "reasoning_effort": saved_effort,
            "effective_harness_id": effective_id,
            "effective_model": effective_model,
            "effective_reasoning_effort": effective_effort,
            "updated_at": updated_at,
        }

    # ---- FinGPT / Workbench Shared Public API ----

    def list_harnesses(
        self,
        *,
        fingpt_only: bool | None = None,
        scope: HarnessScope | None = None,
        include_disabled: bool = True,
        enforce_access: bool = True,
    ) -> dict[str, Any]:
        if enforce_access:
            self.require_access()
        elif not self.is_allowed():
            status = self.access_status()
            return {
                "allowed": False,
                "access_allowed": False,
                "reason": status["reason"],
                "scope": scope or ("fingpt" if fingpt_only else "all"),
                "items": [],
                "preference": None,
                "ready_count": 0,
                "total_count": 0,
            }

        resolved_scope: HarnessScope
        if scope is not None:
            resolved_scope = scope
        elif fingpt_only is True:
            resolved_scope = "fingpt"
        elif fingpt_only is False:
            resolved_scope = "all"
        else:
            resolved_scope = "fingpt"

        with _STORE_LOCK:
            all_items, reg, _ = self._all_profiles()
            preference = self._effective_preference(all_items, reg)
            if resolved_scope == "fingpt":
                filtered = [it for it in all_items if it.get("fingpt_supported")]
            elif resolved_scope == "reports":
                filtered = [it for it in all_items if it.get("reports_supported")]
            else:
                filtered = list(all_items)
            if not include_disabled:
                filtered = [it for it in filtered if it.get("enabled", True)]

        return {
            "allowed": True,
            "access_allowed": True,
            "scope": resolved_scope,
            "items": filtered,
            "preference": preference,
            "ready_count": sum(1 for it in filtered if it.get("available")),
            "total_count": len(filtered),
        }

    def get_harness(self, harness_id: str, *, enforce_access: bool = True) -> dict[str, Any]:
        if enforce_access:
            self.require_access()
        with _STORE_LOCK:
            items, _, _ = self._all_profiles()
        found = next((it for it in items if it["id"] == harness_id), None)
        if not found:
            raise HarnessRegistryError("指定的外部 Harness 不存在", "harness_not_found", 404)
        return found

    def get_preference(self, *, enforce_access: bool = True) -> dict[str, Any]:
        if enforce_access:
            self.require_access()
        with _STORE_LOCK:
            items, reg, _ = self._all_profiles()
            return self._effective_preference(items, reg)

    def set_preference(
        self,
        harness_id: str | None = None,
        model: str | None = None,
        *,
        mode: HarnessMode | None = None,
        reasoning_effort: str | None = None,
        enforce_access: bool = True,
    ) -> dict[str, Any]:
        """Lightweight millisecond preference update — completely decoupled from configure_model."""
        if enforce_access:
            self.require_access()
        with _STORE_LOCK:
            items, reg, _ = self._all_profiles()
            pref = dict(reg.get("preference") or {})
            if harness_id is not None:
                cleaned_id = str(harness_id).strip()
                if cleaned_id:
                    target = next((it for it in items if it["id"] == cleaned_id), None)
                    if not target:
                        raise HarnessRegistryError(
                            "指定的外部 Harness 不存在", "harness_not_found", 404
                        )
                    if not target.get("fingpt_supported"):
                        raise HarnessRegistryError(
                            f"「{target['name']}」不支持作为 FinGPT 外置 Harness",
                            "harness_not_fingpt_supported",
                            422,
                        )
                pref["harness_id"] = cleaned_id
            if model is not None:
                pref["model"] = str(model).strip()
            if mode is not None:
                if mode not in {"quick", "deep", "agent"}:
                    raise HarnessRegistryError("不支持的研究模式", "invalid_harness_mode", 422)
                pref["mode"] = mode
            if reasoning_effort is not None:
                pref["reasoning_effort"] = str(reasoning_effort).strip().lower()
            pref["updated_at"] = time.time()
            reg["preference"] = pref
            self.store.save_registry(reg)
            log.info(
                "harness_preference_updated",
                harness_id=pref.get("harness_id", ""),
                model=pref.get("model", ""),
                mode=pref.get("mode", "quick"),
                reasoning_effort=pref.get("reasoning_effort", ""),
            )
            return self._effective_preference(items, reg)

    def update_preference(
        self,
        body: UpdatePreferenceRequest | dict[str, Any],
        *,
        enforce_access: bool = True,
    ) -> dict[str, Any]:
        parsed = (
            body
            if isinstance(body, UpdatePreferenceRequest)
            else UpdatePreferenceRequest.model_validate(body)
        )
        return self.set_preference(
            parsed.harness_id,
            parsed.model,
            mode=parsed.mode,
            reasoning_effort=parsed.reasoning_effort,
            enforce_access=enforce_access,
        )

    def _validate_profile_fields(
        self,
        *,
        kind: str,
        command: str,
        app_path: str,
        url: str,
        base_url: str,
        endpoint_url: str,
        model: str,
        is_builtin: bool,
        acp_command: str = "",
        transport: str = "",
        preferred_transport: str = "auto",
        enabled: bool = True,
        require_model: bool = True,
    ) -> tuple[str, str]:
        """Validate kind-specific fields and return (normalized_endpoint_url, normalized_transport)."""
        normalized_endpoint = endpoint_url.strip()
        normalized_transport = ""
        has_acp_cmd = bool(acp_command.strip())
        if kind == "local_cli":
            if enabled and not command.strip() and not has_acp_cmd:
                raise HarnessRegistryError(
                    "本地 CLI Harness 必须填写可执行命令或 ACP 命令",
                    "agent_command_required",
                    422,
                )
            normalized_transport = (
                "acp"
                if (
                    transport == "acp"
                    or preferred_transport == "acp"
                    or (has_acp_cmd and not command.strip())
                )
                else "cli"
            )
        elif kind == "external_dsh":
            candidate_endpoint = normalized_endpoint or base_url.strip() or url.strip()
            if candidate_endpoint:
                normalized_endpoint, normalized_transport = validate_external_dsh_endpoint(
                    candidate_endpoint
                )
            elif transport == "acp" or preferred_transport == "acp" or has_acp_cmd:
                normalized_transport = "acp"
            elif command.strip():
                normalized_transport = "cli"
            elif enabled and not is_builtin:
                raise HarnessRegistryError(
                    "外部 DSH 必须填写 CLI 命令、ACP 命令或合法的 HTTP/WS 端点地址",
                    "external_dsh_target_required",
                    422,
                )
        elif kind == "desktop_app":
            if enabled and not app_path.strip():
                raise HarnessRegistryError(
                    "桌面端 Agent 必须填写应用路径（如 /Applications/WorkBuddy.app）",
                    "agent_app_path_required",
                    422,
                )
        elif kind == "webhook":
            if enabled or url.strip():
                validate_http_url(url, "Webhook 地址")
        elif kind == "openai_compatible":
            if enabled or base_url.strip():
                validate_http_url(base_url, "API Base URL")
            if enabled and require_model and not model.strip():
                raise HarnessRegistryError(
                    "OpenAI 兼容接口必须填写模型名称", "agent_model_required", 422
                )
        return normalized_endpoint, normalized_transport

    def save_harness(
        self,
        body: SaveHarnessRequest | dict[str, Any],
        *,
        enforce_access: bool = True,
        scope: HarnessScope = "fingpt",
        include_disabled: bool = True,
    ) -> dict[str, Any]:
        if enforce_access:
            self.require_access()
        parsed = (
            body
            if isinstance(body, SaveHarnessRequest)
            else SaveHarnessRequest.model_validate(body)
        )
        effective_model = (
            parsed.default_model if parsed.default_model is not None else parsed.model
        ).strip()
        harness_id = parsed.id.strip()
        is_builtin = harness_id in BUILTIN_HARNESS_IDS
        normalized_endpoint, inferred_transport = self._validate_profile_fields(
            kind=parsed.kind,
            command=parsed.command,
            app_path=parsed.app_path,
            url=parsed.url,
            base_url=parsed.base_url,
            endpoint_url=parsed.endpoint_url,
            model=effective_model,
            is_builtin=is_builtin,
            acp_command=parsed.acp_command,
            transport=parsed.transport,
            preferred_transport=parsed.preferred_transport,
            enabled=parsed.enabled,
            require_model=True,
        )
        transport = parsed.transport or inferred_transport
        acp_command = parsed.acp_command.strip()
        acp_args = [str(a) for a in parsed.acp_args if str(a) != ""]
        if transport == "acp" and not acp_command and parsed.command.strip():
            acp_command = parsed.command.strip()
            if not acp_args and parsed.args:
                acp_args = [str(a) for a in parsed.args if str(a) != ""]
        supports_acp = (
            bool(parsed.supports_acp)
            if parsed.supports_acp is not None
            else (bool(acp_command) or transport == "acp")
        )
        preferred_transport = (
            "acp"
            if (parsed.preferred_transport == "auto" and parsed.transport == "acp")
            else parsed.preferred_transport
        )

        models_input = parsed.models if parsed.models is not None else parsed.available_models
        custom_entries_input = (
            _normalize_custom_model_entries(parsed.custom_model_entries)
            if parsed.custom_model_entries is not None
            else None
        )
        custom_models_input = (
            [e["id"] for e in custom_entries_input]
            if custom_entries_input is not None
            else (dedupe_models(parsed.custom_models) if parsed.custom_models is not None else None)
        )

        with _STORE_LOCK:
            reg = self.store.load_registry()
            if is_builtin:
                existing_override = dict((reg.get("overrides") or {}).get(harness_id) or {})
                override: dict[str, Any] = {
                    **existing_override,
                    "name": parsed.name,
                    "description": parsed.description,
                    "command": parsed.command,
                    "args": list(parsed.args),
                    "input_mode": parsed.input_mode,
                    "endpoint_url": normalized_endpoint,
                    "transport": transport,
                    "preferred_transport": preferred_transport,
                    "supports_acp": supports_acp,
                    "acp_command": acp_command,
                    "acp_args": acp_args,
                    "app_path": parsed.app_path,
                    "url_scheme": parsed.url_scheme,
                    "mcp_config_path": parsed.mcp_config_path,
                    "url": parsed.url,
                    "base_url": parsed.base_url,
                    "api_key_env": parsed.api_key_env,
                    "auth_env": parsed.auth_env,
                    "system_prompt": parsed.system_prompt,
                    "headers": {
                        str(k).strip(): str(v).strip()
                        for k, v in parsed.headers.items()
                        if str(k).strip()
                    },
                    "model": effective_model,
                    "default_model": effective_model,
                    "model_flag": parsed.model_flag,
                    "working_dir": parsed.working_dir,
                    "timeout_seconds": parsed.timeout_seconds,
                    "enabled": parsed.enabled,
                }
                if models_input is not None:
                    override["available_models"] = dedupe_models(models_input)
                if custom_entries_input is not None:
                    override["custom_model_entries"] = custom_entries_input
                    override["custom_models"] = [e["id"] for e in custom_entries_input]
                elif custom_models_input is not None:
                    override["custom_models"] = custom_models_input
                    override["custom_model_entries"] = _normalize_custom_model_entries(
                        existing_override.get("custom_model_entries"),
                        custom_models_input,
                    )
                if parsed.hidden_models is not None:
                    override["hidden_models"] = dedupe_models(parsed.hidden_models)
                if parsed.model_order is not None:
                    override["model_order"] = dedupe_models(parsed.model_order)
                if parsed.favorite_models is not None:
                    override["favorite_models"] = dedupe_models(parsed.favorite_models)
                if parsed.model_labels_override is not None:
                    override["model_labels_override"] = _normalize_labels_override(
                        parsed.model_labels_override
                    )
                if parsed.fingpt_supported is not None:
                    override["fingpt_supported"] = (
                        False
                        if is_fingpt_excluded(
                            harness_id=harness_id,
                            name=parsed.name,
                            command=parsed.command,
                            app_path=parsed.app_path,
                            kind=parsed.kind,
                        )
                        else bool(parsed.fingpt_supported)
                    )
                if parsed.supports_streaming is not None:
                    override["supports_streaming"] = bool(parsed.supports_streaming)
                reg["overrides"][harness_id] = override
            else:
                if not harness_id:
                    slug = (
                        re.sub(r"[^a-z0-9]+", "-", parsed.name.lower()).strip("-")[:24] or "harness"
                    )
                    harness_id = f"custom-{slug}-{uuid.uuid4().hex[:6]}"
                excluded = is_fingpt_excluded(
                    harness_id=harness_id,
                    name=parsed.name,
                    command=parsed.command,
                    app_path=parsed.app_path,
                    kind=parsed.kind,
                )
                fingpt_flag = (
                    False
                    if excluded
                    else (
                        bool(parsed.fingpt_supported)
                        if parsed.fingpt_supported is not None
                        else parsed.kind in {"local_cli", "external_dsh"}
                    )
                )
                adapter_type = (
                    parsed.adapter_type
                    or parsed.adapter
                    or (
                        "external_dsh"
                        if parsed.kind == "external_dsh"
                        else ("generic_cli" if parsed.kind == "local_cli" else parsed.kind)
                    )
                )
                entry: dict[str, Any] = {
                    "id": harness_id,
                    "name": parsed.name,
                    "kind": parsed.kind,
                    "adapter_type": adapter_type,
                    "tier": "custom",
                    "builtin": False,
                    "description": parsed.description,
                    "command": parsed.command,
                    "args": list(parsed.args),
                    "input_mode": parsed.input_mode,
                    "endpoint_url": normalized_endpoint,
                    "transport": transport,
                    "preferred_transport": preferred_transport,
                    "supports_acp": supports_acp,
                    "acp_command": acp_command,
                    "acp_args": acp_args,
                    "app_path": parsed.app_path,
                    "url_scheme": parsed.url_scheme,
                    "mcp_config_path": parsed.mcp_config_path,
                    "model": effective_model,
                    "default_model": effective_model,
                    "available_models": dedupe_models(models_input),
                    "custom_models": custom_models_input or [],
                    "custom_model_entries": (
                        custom_entries_input
                        if custom_entries_input is not None
                        else _normalize_custom_model_entries([], custom_models_input)
                    ),
                    "hidden_models": dedupe_models(parsed.hidden_models),
                    "model_order": dedupe_models(parsed.model_order),
                    "favorite_models": dedupe_models(parsed.favorite_models),
                    "model_labels_override": _normalize_labels_override(
                        parsed.model_labels_override
                    ),
                    "model_flag": parsed.model_flag,
                    "working_dir": parsed.working_dir,
                    "url": parsed.url,
                    "base_url": parsed.base_url,
                    "api_key_env": parsed.api_key_env,
                    "auth_env": parsed.auth_env,
                    "system_prompt": parsed.system_prompt,
                    "headers": {
                        str(k).strip(): str(v).strip()
                        for k, v in parsed.headers.items()
                        if str(k).strip()
                    },
                    "timeout_seconds": parsed.timeout_seconds,
                    "enabled": parsed.enabled,
                    "fingpt_supported": fingpt_flag,
                    "reports_supported": parsed.kind != "external_dsh",
                    "supports_streaming": (
                        bool(parsed.supports_streaming)
                        if parsed.supports_streaming is not None
                        else parsed.kind in {"local_cli", "external_dsh"}
                    ),
                    "updated_at": time.time(),
                }
                customs = [c for c in reg["custom_agents"] if c.get("id") != harness_id]
                customs.append(entry)
                reg["custom_agents"] = customs

            if parsed.api_key is not None:
                self.store.save_secret(f"{harness_id}:api_key", parsed.api_key)
            if parsed.auth_token is not None:
                self.store.save_secret(f"{harness_id}:auth_token", parsed.auth_token)
            if parsed.set_default:
                reg["default_agent_id"] = harness_id
                # Also update FinGPT preference if FinGPT-supported
                if not is_fingpt_excluded(
                    harness_id=harness_id,
                    name=parsed.name,
                    command=parsed.command,
                    app_path=parsed.app_path,
                    kind=parsed.kind,
                ):
                    pref = dict(reg.get("preference") or {})
                    pref["harness_id"] = harness_id
                    if effective_model:
                        pref["model"] = effective_model
                    pref["updated_at"] = time.time()
                    reg["preference"] = pref
            self.store.save_registry(reg)
            log.info("harness_registry_saved", harness_id=harness_id, kind=parsed.kind)

        listing = self.list_harnesses(
            scope=scope, include_disabled=include_disabled, enforce_access=enforce_access
        )
        saved = self.get_harness(harness_id, enforce_access=enforce_access)
        return {"item": saved, "harness": saved, **listing}

    def update_harness(
        self,
        harness_id: str,
        body: UpdateHarnessRequest | dict[str, Any],
        *,
        enforce_access: bool = True,
        scope: HarnessScope = "fingpt",
        include_disabled: bool = True,
    ) -> dict[str, Any]:
        """Partial update of an existing builtin override or custom harness."""
        if enforce_access:
            self.require_access()
        parsed = (
            body
            if isinstance(body, UpdateHarnessRequest)
            else UpdateHarnessRequest.model_validate(body)
        )
        updates = parsed.model_dump(exclude_unset=True)

        with _STORE_LOCK:
            all_items, reg, _ = self._all_profiles()
            existing = next((it for it in all_items if it["id"] == harness_id), None)
            if not existing:
                raise HarnessRegistryError("指定的外部 Harness 不存在", "harness_not_found", 404)

            is_builtin = harness_id in BUILTIN_HARNESS_IDS
            kind = str(existing["kind"])

            # Merge updated fields on top of existing profile to validate cleanly
            merged = copy.deepcopy(existing)
            if "default_model" in updates and "model" not in updates:
                updates["model"] = updates["default_model"]
            elif "model" in updates and "default_model" not in updates:
                updates["default_model"] = updates["model"]
            if "models" in updates and "available_models" not in updates:
                updates["available_models"] = updates.pop("models")
            else:
                updates.pop("models", None)

            synced_keys: set[str] = set()
            for key, val in updates.items():
                if key in {"api_key", "auth_token", "set_default"}:
                    continue
                if (
                    key
                    in {
                        "available_models",
                        "hidden_models",
                        "model_order",
                        "favorite_models",
                    }
                    and val is not None
                ):
                    merged[key] = dedupe_models(val)
                elif key == "custom_model_entries" and val is not None:
                    norm_entries = _normalize_custom_model_entries(val)
                    merged["custom_model_entries"] = norm_entries
                    merged["custom_models"] = [entry["id"] for entry in norm_entries]
                    synced_keys.update({"custom_model_entries", "custom_models"})
                elif key == "custom_models" and val is not None:
                    if "custom_model_entries" not in updates:
                        existing_label_map = {
                            e["id"]: e.get("label", "")
                            for e in (existing.get("custom_model_entries") or [])
                            if isinstance(e, dict) and e.get("id")
                        }
                        norm_ids = dedupe_models(val)
                        merged["custom_models"] = norm_ids
                        merged["custom_model_entries"] = [
                            {"id": mid, "label": existing_label_map.get(mid, "")}
                            for mid in norm_ids
                        ]
                        synced_keys.update({"custom_model_entries", "custom_models"})
                elif key == "model_labels_override" and val is not None:
                    merged[key] = _normalize_labels_override(val)
                elif key == "acp_args" and val is not None:
                    merged["acp_args"] = [str(a) for a in val if str(a) != ""]
                elif key == "acp_command" and val is not None:
                    cleaned_acp = str(val).strip()
                    merged["acp_command"] = cleaned_acp
                    if "supports_acp" not in updates:
                        merged["supports_acp"] = (
                            bool(cleaned_acp) or merged.get("transport") == "acp"
                        )
                        synced_keys.add("supports_acp")
                elif key == "headers" and isinstance(val, dict):
                    merged[key] = {
                        str(k).strip(): str(v).strip() for k, v in val.items() if str(k).strip()
                    }
                elif val is not None:
                    merged[key] = val

            if updates.get("transport") == "acp":
                if (
                    not str(merged.get("acp_command") or "").strip()
                    and str(merged.get("command") or "").strip()
                ):
                    merged["acp_command"] = str(merged["command"]).strip()
                    synced_keys.add("acp_command")
                if "supports_acp" not in updates:
                    merged["supports_acp"] = True
                    synced_keys.add("supports_acp")
                if "preferred_transport" not in updates:
                    merged["preferred_transport"] = "acp"
                    synced_keys.add("preferred_transport")

            normalized_endpoint, inferred_transport = self._validate_profile_fields(
                kind=kind,
                command=str(merged.get("command") or ""),
                app_path=str(merged.get("app_path") or ""),
                url=str(merged.get("url") or ""),
                base_url=str(merged.get("base_url") or ""),
                endpoint_url=str(merged.get("endpoint_url") or ""),
                model=str(merged.get("default_model") or merged.get("model") or ""),
                is_builtin=is_builtin,
                acp_command=str(merged.get("acp_command") or ""),
                transport=str(merged.get("transport") or ""),
                preferred_transport=str(merged.get("preferred_transport") or "auto"),
                enabled=bool(merged.get("enabled", True)),
                require_model=(
                    (not is_builtin) or ("model" in updates) or ("default_model" in updates)
                ),
            )
            merged["endpoint_url"] = normalized_endpoint
            if "transport" not in updates or not updates.get("transport"):
                merged["transport"] = inferred_transport

            if is_fingpt_excluded(
                harness_id=harness_id,
                name=str(merged.get("name") or ""),
                command=str(merged.get("command") or ""),
                app_path=str(merged.get("app_path") or ""),
                kind=kind,
            ):
                merged["fingpt_supported"] = False

            keys_to_persist = (
                set(updates.keys())
                | synced_keys
                | {"endpoint_url", "fingpt_supported"}
                | (
                    {"transport"}
                    if (
                        {"transport", "endpoint_url", "preferred_transport", "acp_command"}
                        & set(updates.keys())
                    )
                    else set()
                )
            )
            if is_builtin:
                existing_override = dict((reg.get("overrides") or {}).get(harness_id) or {})
                for key in _OVERRIDE_KEYS:
                    if key in keys_to_persist and key in merged:
                        existing_override[key] = merged[key]
                reg["overrides"][harness_id] = existing_override
            else:
                customs = list(reg.get("custom_agents") or [])
                for idx, entry in enumerate(customs):
                    if entry.get("id") == harness_id:
                        updated_entry = copy.deepcopy(entry)
                        for key in _OVERRIDE_KEYS:
                            if key in keys_to_persist and key in merged:
                                updated_entry[key] = merged[key]
                        updated_entry["updated_at"] = time.time()
                        customs[idx] = updated_entry
                        break
                reg["custom_agents"] = customs

            if "api_key" in updates and updates["api_key"] is not None:
                self.store.save_secret(f"{harness_id}:api_key", updates["api_key"])
            if "auth_token" in updates and updates["auth_token"] is not None:
                self.store.save_secret(f"{harness_id}:auth_token", updates["auth_token"])
            if updates.get("set_default") and merged.get("fingpt_supported"):
                pref = dict(reg.get("preference") or {})
                pref["harness_id"] = harness_id
                if merged.get("default_model"):
                    pref["model"] = str(merged["default_model"])
                pref["updated_at"] = time.time()
                reg["preference"] = pref

            self.store.save_registry(reg)
            log.info("harness_registry_updated", harness_id=harness_id)

        listing = self.list_harnesses(
            scope=scope, include_disabled=include_disabled, enforce_access=enforce_access
        )
        saved = self.get_harness(harness_id, enforce_access=enforce_access)
        return {"item": saved, "harness": saved, **listing}

    def delete_harness(
        self,
        harness_id: str,
        *,
        enforce_access: bool = True,
        scope: HarnessScope = "fingpt",
        include_disabled: bool = True,
    ) -> dict[str, Any]:
        if enforce_access:
            self.require_access()
        if harness_id in BUILTIN_HARNESS_IDS:
            raise HarnessRegistryError(
                "内置 Harness 预设不可删除，可在编辑中停用或调整参数",
                "builtin_harness_protected",
                409,
            )
        with _STORE_LOCK:
            reg = self.store.load_registry()
            before = len(reg["custom_agents"])
            reg["custom_agents"] = [c for c in reg["custom_agents"] if c.get("id") != harness_id]
            if len(reg["custom_agents"]) == before:
                raise HarnessRegistryError("未找到要删除的外部 Harness", "harness_not_found", 404)
            if reg.get("default_agent_id") == harness_id:
                reg["default_agent_id"] = ""
            for wf_id, val in list((reg.get("workflow_defaults") or {}).items()):
                if val == harness_id:
                    reg["workflow_defaults"].pop(wf_id, None)
            pref = dict(reg.get("preference") or {})
            if pref.get("harness_id") == harness_id:
                pref["harness_id"] = ""
                pref["model"] = ""
                pref["reasoning_effort"] = ""
                pref["updated_at"] = time.time()
                reg["preference"] = pref
            self.store.save_secret(f"{harness_id}:api_key", "")
            self.store.save_secret(f"{harness_id}:auth_token", "")
            self.store.save_registry(reg)
            log.info("harness_registry_deleted", harness_id=harness_id)

        listing = self.list_harnesses(
            scope=scope, include_disabled=include_disabled, enforce_access=enforce_access
        )
        return {"deleted": harness_id, **listing}

    def probe_harness(
        self,
        harness_id: str,
        *,
        enforce_access: bool = True,
    ) -> dict[str, Any]:
        if enforce_access:
            self.require_access()
        with _STORE_LOCK:
            items, _, secrets = self._all_profiles()
        profile = next((it for it in items if it["id"] == harness_id), None)
        if not profile:
            raise HarnessRegistryError("指定的外部 Harness 不存在", "harness_not_found", 404)
        probe = probe_profile(profile, secrets)
        if (
            profile.get("kind") in {"local_cli", "external_dsh"}
            and probe.get("available")
            and probe.get("executable_path")
        ):
            exec_path = str(probe.get("executable_path") or "")
            short_ver = set_cached_cli_version(exec_path, str(probe.get("version") or ""))
            if short_ver:
                self.store.save_discovered_version(harness_id, short_ver)
            discover_harness_models(
                profile,
                resolved_command=exec_path,
                force_cli=True,
                bypass_cache=True,
                disk_cache=self.store.load_discovered_cache(harness_id),
                on_async_result=lambda res, _hid=harness_id: self.store.save_discovered_cache(
                    _hid, res
                ),
            )
        with _STORE_LOCK:
            self.store.set_last_probe(harness_id, probe)
            updated_profile = self.get_harness(harness_id, enforce_access=False)
        log.info(
            "harness_registry_probed",
            harness_id=harness_id,
            status=probe["status"],
            available=probe["available"],
        )
        return {"item": updated_profile, "probe": probe, **probe}

    def resolve_for_fingpt(
        self,
        harness_id: str | None = None,
        model: str | None = None,
        *,
        reasoning_effort: str | None = None,
        require_ready: bool = True,
    ) -> ResolvedHarnessSpec:
        """Resolve an authorized, FinGPT-eligible external harness spec for execution."""
        self.require_access()
        with _STORE_LOCK:
            items, reg, secrets = self._all_profiles()
            pref = self._effective_preference(items, reg)

        requested_id = str(harness_id or "").strip()
        effective_id = requested_id or str(pref.get("effective_harness_id") or "").strip()
        if not effective_id:
            raise HarnessRegistryError(
                "当前没有可用的外置 Harness，请先在设置中安装或配置",
                "harness_none_ready",
                409,
            )

        profile = next((it for it in items if it["id"] == effective_id), None)
        if not profile:
            raise HarnessRegistryError(
                f"指定的外部 Harness 不存在：{effective_id}",
                "harness_not_found",
                404,
            )
        if not profile.get("fingpt_supported") or profile["kind"] not in {
            "local_cli",
            "external_dsh",
        }:
            raise HarnessRegistryError(
                f"「{profile['name']}」不支持作为 FinGPT 外置 Harness（WorkBuddy / 桌面端与 T3 Code 不接入 FinGPT）",
                "harness_not_fingpt_supported",
                422,
            )
        if not profile.get("enabled", True):
            raise HarnessRegistryError(
                f"外置 Harness「{profile['name']}」已被停用",
                "harness_disabled",
                409,
            )
        if require_ready and not profile.get("available"):
            raise HarnessRegistryError(
                f"外置 Harness「{profile['name']}」当前未就绪：{profile.get('status_label')}",
                "harness_unavailable",
                409,
            )

        explicit_model = str(model or "").strip()
        if explicit_model:
            requested_model = explicit_model
        elif effective_id == pref.get("harness_id") and pref.get("model"):
            requested_model = str(pref["model"])
        else:
            requested_model = str(profile.get("default_model") or "")

        explicit_effort = str(reasoning_effort or "").strip().lower()
        if explicit_effort:
            requested_effort = explicit_effort
        elif (
            effective_id == pref.get("harness_id")
            and (not explicit_model or explicit_model == pref.get("model"))
            and pref.get("reasoning_effort")
        ):
            requested_effort = str(pref["reasoning_effort"]).strip().lower()
        else:
            requested_effort = ""

        resolved_model, resolved_base_model, resolved_effort = _resolve_model_and_effort(
            profile, requested_model, requested_effort
        )

        effective_transport = str(profile.get("effective_transport") or "").strip().lower()
        if effective_transport not in {"acp", "cli", "http", "ws"}:
            inferred = (
                infer_external_dsh_transport(profile)
                if profile["kind"] == "external_dsh"
                else "cli"
            )
            effective_transport = inferred if inferred in {"cli", "http", "ws"} else "cli"
        preferred_transport = str(profile.get("preferred_transport") or "auto").strip().lower()
        if preferred_transport not in {"auto", "acp", "cli", "http", "ws"}:
            preferred_transport = "auto"

        token = resolve_secret_token(profile, secrets)
        return ResolvedHarnessSpec(
            harness_id=str(profile["id"]),
            name=str(profile["name"]),
            kind=profile["kind"],
            adapter=str(profile["adapter_type"]),
            adapter_type=str(profile["adapter_type"]),
            command=str(profile.get("command") or ""),
            executable_path=str(profile.get("executable_path") or ""),
            resolved_command=str(profile.get("resolved_command") or ""),
            args=list(profile.get("args") or []),
            input_mode=profile.get("input_mode") or "stdin",
            endpoint_url=str(profile.get("endpoint_url") or ""),
            transport=effective_transport,
            preferred_transport=preferred_transport,
            effective_transport=effective_transport,
            supports_acp=bool(profile.get("supports_acp")),
            acp_command=str(profile.get("acp_command") or ""),
            resolved_acp_command=str(profile.get("resolved_acp_command") or ""),
            acp_args=list(profile.get("acp_args") or []),
            model=resolved_model,
            base_model=resolved_base_model,
            reasoning_effort=resolved_effort,
            model_flag=(
                str(profile["model_flag"])
                if "model_flag" in profile and profile["model_flag"] is not None
                else "--model"
            ),
            timeout_seconds=int(profile.get("timeout_seconds") or 150),
            headers=dict(profile.get("headers") or {}),
            auth_token=token,
            supports_streaming=bool(profile.get("supports_streaming", True)),
            supports_session_resume=bool(profile.get("supports_session_resume", False)),
            supports_mcp=bool(profile.get("supports_mcp", True)),
            supports_web_search=bool(profile.get("supports_web_search", True)),
            search_path=search_path(),
            profile=copy.deepcopy(profile),
        )

    # ---- Reports Backward-Compatible Helpers ----

    def list_report_agents(self, workflow_id: str = "") -> dict[str, Any]:
        with _STORE_LOCK:
            all_items, reg, _ = self._all_profiles()
            items = [_to_report_profile(it) for it in all_items if it.get("reports_supported")]
            default_id = str(reg.get("default_agent_id") or "")
            wf_default = (
                str((reg.get("workflow_defaults") or {}).get(workflow_id) or "")
                if workflow_id
                else ""
            )
            effective_default = wf_default or default_id
            if not effective_default or not any(it["id"] == effective_default for it in items):
                first_ready = next((it["id"] for it in items if it.get("available")), "")
                effective_default = first_ready or (items[0]["id"] if items else "")
            return {
                "items": items,
                "default_agent_id": default_id or effective_default,
                "workflow_default_agent_id": wf_default,
                "effective_default_agent_id": effective_default,
                "ready_count": sum(1 for it in items if it.get("available")),
            }

    def set_report_default_agent(self, agent_id: str, workflow_id: str = "") -> dict[str, Any]:
        with _STORE_LOCK:
            items, reg, _ = self._all_profiles()
            if not any(it["id"] == agent_id for it in items):
                raise HarnessRegistryError("指定的外部 Agent 不存在", "agent_not_found", 404)
            if workflow_id:
                reg.setdefault("workflow_defaults", {})[workflow_id] = agent_id
            else:
                reg["default_agent_id"] = agent_id
            self.store.save_registry(reg)
        return self.list_report_agents(workflow_id=workflow_id)

    def probe_report_agent(self, agent_id: str) -> dict[str, Any]:
        with _STORE_LOCK:
            items, _, secrets = self._all_profiles()
        profile = next((it for it in items if it["id"] == agent_id), None)
        if not profile:
            raise HarnessRegistryError("指定的外部 Agent 不存在", "agent_not_found", 404)
        probe = probe_profile(profile, secrets)
        with _STORE_LOCK:
            self.store.set_last_probe(agent_id, probe)
        return {
            "agent_id": agent_id,
            "status": _REPORT_STATUS_MAP.get(probe["status"], "missing_binary"),
            "available": probe["available"],
            "resolved_command": probe["resolved_command"],
            "version": probe["version"],
            "latency_ms": probe["latency_ms"],
            "message": probe["message"],
        }

    def get_report_agent_with_secrets(
        self, agent_id: str
    ) -> tuple[dict[str, Any] | None, dict[str, str]]:
        with _STORE_LOCK:
            items, _, secrets = self._all_profiles()
        found = next((it for it in items if it["id"] == agent_id), None)
        return (_to_report_profile(found) if found else None), secrets
