"""Executable auto-discovery, local dynamic model discovery, URL validation, and live probing."""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import tomllib
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
import yaml

from core.observability import get_logger

from .models import HarnessRegistryError, dedupe_models

log = get_logger(__name__)

EXTRA_BIN_DIRS: tuple[Path, ...] = (
    Path.home() / ".local" / "bin",
    Path.home() / ".npm-global" / "bin",
    Path.home() / ".bun" / "bin",
    Path.home() / ".cargo" / "bin",
    Path("/opt/homebrew/bin"),
    Path("/usr/local/bin"),
    Path("/usr/bin"),
)

_MAX_CONFIG_BYTES = 2 * 1024 * 1024
_DEFAULT_DISCOVERY_TTL_SECONDS = 300.0
_DISCOVERY_CACHE_LOCK = threading.Lock()
_DISCOVERY_CACHE: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
_BG_REFRESH_INFLIGHT: set[tuple[str, str, str]] = set()
_VERSION_CACHE_LOCK = threading.Lock()
_VERSION_CACHE: dict[str, tuple[float, str]] = {}
_VERSION_BG_INFLIGHT: set[str] = set()
_SEMVER_RE = re.compile(r"\b(\d+\.\d+(?:\.\d+)?(?:-[0-9A-Za-z.-]+)?)\b")

# Strictly allowlisted non-secret Claude model env variable names.
_CLAUDE_MODEL_ENV_KEYS: tuple[str, ...] = (
    "ANTHROPIC_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "ANTHROPIC_DEFAULT_FABLE_MODEL",
)
_YAML_JS_TAG_RE = re.compile(r"!!js(?:/[a-zA-Z0-9_-]+)?\s+")
_SECRET_FILENAME_TOKENS: tuple[str, ...] = (
    "cred",
    "secret",
    "token",
    "key",
    "password",
    "auth",
    "cookie",
)
_REASONING_LABEL_MAP: dict[str, str] = {
    "off": "Off",
    "none": "Off",
    "minimal": "Minimal",
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra",
    "max": "Max",
    "ultra": "Ultra",
    "persistent": "Persistent",
}
_DSH_THINKING_LEVEL_ORDER: tuple[str, ...] = (
    "off",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)
_DSH_THINKING_LEVEL_SET: frozenset[str] = frozenset(_DSH_THINKING_LEVEL_ORDER)
_DSH_OFFICIAL_REASONING_LEVELS: tuple[str, ...] = ("off", "low", "high", "max")
_DSH_OFFICIAL_MODEL_IDS: frozenset[str] = frozenset({"deepseek-flash", "deepseek-v4-pro"})
_AGY_LEVEL_ORDER: tuple[str, ...] = ("low", "medium", "high", "xhigh")
_AGY_SUFFIX_RE = re.compile(r"^(?P<base>.+)-(?P<level>low|medium|high|xhigh)$", re.IGNORECASE)
_AGY_LABEL_SUFFIX_RE = re.compile(
    r"\s*\((?:Low|Medium|High|XHigh|Extra(?:\s+High)?)\)\s*$", re.IGNORECASE
)
_CLAUDE_EFFORT_LEVELS: list[dict[str, str]] = [
    {"id": "low", "label": "Low"},
    {"id": "medium", "label": "Medium"},
    {"id": "high", "label": "High"},
    {"id": "max", "label": "Max"},
]
_CLAUDE_EFFORT_IDS: frozenset[str] = frozenset(item["id"] for item in _CLAUDE_EFFORT_LEVELS)


def clear_model_discovery_cache() -> None:
    """Clear the in-memory TTL cache for local model discovery & CLI versions (used on refresh/tests)."""
    with _DISCOVERY_CACHE_LOCK:
        _DISCOVERY_CACHE.clear()
        _BG_REFRESH_INFLIGHT.clear()
    with _VERSION_CACHE_LOCK:
        _VERSION_CACHE.clear()
        _VERSION_BG_INFLIGHT.clear()


def extract_short_version(raw: str) -> str:
    """Extract a concise version string like '0.180.0' or '0.3.0-rc.4' from CLI version output."""
    text = str(raw or "").strip()
    if not text:
        return ""
    match = _SEMVER_RE.search(text)
    if match:
        return match.group(1)
    first_line = text.splitlines()[0].strip()
    return first_line[:40]


def get_cached_cli_version(
    resolved_command: str,
    *,
    disk_version: str = "",
    ttl_seconds: float = _DEFAULT_DISCOVERY_TTL_SECONDS,
    on_async_version: Any = None,
) -> str:
    """Return cached short CLI version non-blockingly, warming in background if cold."""
    if not resolved_command:
        return ""
    now = time.monotonic()
    with _VERSION_CACHE_LOCK:
        cached = _VERSION_CACHE.get(resolved_command)
        if cached is not None and (now - cached[0]) < ttl_seconds:
            return cached[1]

    if disk_version:
        short = extract_short_version(disk_version)
        if short:
            with _VERSION_CACHE_LOCK:
                _VERSION_CACHE[resolved_command] = (now, short)
            return short

    should_spawn = False
    with _VERSION_CACHE_LOCK:
        if resolved_command not in _VERSION_BG_INFLIGHT:
            _VERSION_BG_INFLIGHT.add(resolved_command)
            should_spawn = True

    if should_spawn:

        def _bg_version() -> None:
            try:
                proc = subprocess.run(
                    [resolved_command, "--version"],
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=4,
                    shell=False,
                    env={**os.environ, "PATH": search_path()},
                )
                raw_out = (proc.stdout or proc.stderr or "").strip().splitlines()
                short_ver = extract_short_version(raw_out[0]) if raw_out else ""
                with _VERSION_CACHE_LOCK:
                    _VERSION_CACHE[resolved_command] = (time.monotonic(), short_ver)
                if short_ver and callable(on_async_version):
                    on_async_version(short_ver)
            except (OSError, subprocess.SubprocessError):
                with _VERSION_CACHE_LOCK:
                    _VERSION_CACHE[resolved_command] = (time.monotonic(), "")
            finally:
                with _VERSION_CACHE_LOCK:
                    _VERSION_BG_INFLIGHT.discard(resolved_command)

        threading.Thread(
            target=_bg_version,
            name="rwb-cli-version-probe",
            daemon=True,
        ).start()

    return ""


def set_cached_cli_version(resolved_command: str, raw_version: str) -> str:
    """Update the in-memory CLI version cache from a synchronous probe."""
    short = extract_short_version(raw_version)
    if resolved_command and short:
        with _VERSION_CACHE_LOCK:
            _VERSION_CACHE[resolved_command] = (time.monotonic(), short)
    return short


def search_path() -> str:
    """Return PATH augmented with standard user/Homebrew CLI installation directories."""
    existing_raw = os.environ.get("PATH", "")
    existing_parts = [part for part in existing_raw.split(os.pathsep) if part]
    seen = set(existing_parts)
    parts = list(existing_parts)
    for directory in EXTRA_BIN_DIRS:
        text = str(directory)
        if text not in seen:
            seen.add(text)
            parts.append(text)
    return os.pathsep.join(parts)


def resolve_executable(command: str) -> str | None:
    """Resolve an executable name or explicit path using the augmented search PATH."""
    cleaned = str(command or "").strip()
    if not cleaned:
        return None
    if os.path.sep in cleaned or (os.path.altsep and os.path.altsep in cleaned):
        candidate = Path(cleaned).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
        return None
    return shutil.which(cleaned, path=search_path())


def validate_http_url(url: str, label: str = "地址") -> str:
    cleaned = str(url or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HarnessRegistryError(f"{label}必须是合法的 http/https 地址", "invalid_agent_url", 422)
    return cleaned


def validate_external_dsh_endpoint(url: str) -> tuple[str, Literal["http", "ws"]]:
    cleaned = str(url or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return cleaned, "http"
    if parsed.scheme in {"ws", "wss"} and parsed.netloc:
        return cleaned, "ws"
    raise HarnessRegistryError(
        "外部 DSH 端点必须是合法的 http/https/ws/wss 地址",
        "invalid_external_dsh_endpoint",
        422,
    )


def infer_external_dsh_transport(profile: dict[str, Any]) -> Literal["", "cli", "http", "ws"]:
    endpoint = str(
        profile.get("endpoint_url") or profile.get("base_url") or profile.get("url") or ""
    ).strip()
    command = str(profile.get("command") or "").strip()
    explicit = str(profile.get("transport") or "").strip().lower()
    if explicit in {"http", "ws"} and endpoint:
        return explicit  # type: ignore[return-value]
    if explicit == "cli" and command:
        return "cli"
    if endpoint:
        scheme = urlsplit(endpoint).scheme.lower()
        if scheme in {"ws", "wss"}:
            return "ws"
        if scheme in {"http", "https"}:
            return "http"
    if command:
        return "cli"
    return ""


def resolve_secret_token(profile: dict[str, Any], secrets: dict[str, str]) -> str:
    harness_id = str(profile.get("id") or "")
    kind = str(profile.get("kind") or "")
    if kind == "openai_compatible":
        if secrets.get(f"{harness_id}:api_key"):
            return secrets[f"{harness_id}:api_key"]
        env_name = str(profile.get("api_key_env") or "").strip()
        return os.environ.get(env_name, "") if env_name else ""
    if kind in {"webhook", "external_dsh"}:
        if secrets.get(f"{harness_id}:auth_token"):
            return secrets[f"{harness_id}:auth_token"]
        if secrets.get(f"{harness_id}:api_key"):
            return secrets[f"{harness_id}:api_key"]
        for env_field in ("auth_env", "api_key_env"):
            env_name = str(profile.get(env_field) or "").strip()
            if env_name and os.environ.get(env_name):
                return os.environ.get(env_name, "")
    return ""


# ---- Read-only, zero-secret local model discovery per CLI ----


def _read_bounded_text(path: Path) -> str | None:
    try:
        if not path.is_file():
            return None
        info = path.stat()
        if info.st_size > _MAX_CONFIG_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _read_bounded_json(path: Path) -> Any:
    text = _read_bounded_text(path)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return None


def _empty_discovery() -> dict[str, Any]:
    return {
        "default_model": "",
        "models": [],
        "model_labels": {},
        "model_reasoning_levels": {},
        "model_default_reasoning": {},
        "source": "",
    }


def _reasoning_label(effort_id: str) -> str:
    cleaned = str(effort_id or "").strip().lower()
    return _REASONING_LABEL_MAP.get(cleaned, cleaned.capitalize() if cleaned else "")


def _fold_agy_variants(
    raw_models: list[str],
    raw_labels: dict[str, str],
) -> tuple[list[str], dict[str, str], dict[str, list[dict[str, str]]], dict[str, str]]:
    """Fold Antigravity `-low/-medium/-high/-xhigh` variants under their base model."""
    base_order: list[str] = []
    labels: dict[str, str] = {}
    variant_map: dict[str, dict[str, str]] = {}

    for mid in dedupe_models(raw_models):
        raw_lbl = str(raw_labels.get(mid) or "").strip()
        match = _AGY_SUFFIX_RE.match(mid)
        if match:
            base = match.group("base").strip()
            level = match.group("level").lower()
            if base not in variant_map:
                variant_map[base] = {}
                base_order.append(base)
            variant_map[base][level] = mid
            if raw_lbl and base not in labels:
                stripped = _AGY_LABEL_SUFFIX_RE.sub("", raw_lbl).strip()
                if stripped:
                    labels[base] = stripped
        else:
            if mid not in variant_map and mid not in base_order:
                base_order.append(mid)
            if raw_lbl and mid not in labels:
                labels[mid] = raw_lbl

    reasoning_levels: dict[str, list[dict[str, str]]] = {}
    default_reasoning: dict[str, str] = {}
    for base, level_to_mid in variant_map.items():
        ordered = [
            {"id": lvl, "label": _reasoning_label(lvl), "model_id": level_to_mid[lvl]}
            for lvl in _AGY_LEVEL_ORDER
            if lvl in level_to_mid
        ]
        if ordered:
            reasoning_levels[base] = ordered
            level_ids = [item["id"] for item in ordered]
            if "high" in level_ids:
                default_reasoning[base] = "high"
            elif "medium" in level_ids:
                default_reasoning[base] = "medium"
            else:
                default_reasoning[base] = level_ids[0]

    return dedupe_models(base_order), labels, reasoning_levels, default_reasoning


def _extract_codex_catalog_entries(
    raw: Any,
) -> tuple[
    list[str],
    dict[str, str],
    dict[str, list[dict[str, str]]],
    dict[str, str],
    dict[str, list[dict[str, str]]],
    dict[str, str],
]:
    models_raw = raw.get("models") if isinstance(raw, dict) else raw
    if not isinstance(models_raw, list):
        return [], {}, {}, {}, {}, {}
    models: list[str] = []
    labels: dict[str, str] = {}
    visible_levels: dict[str, list[dict[str, str]]] = {}
    visible_defaults: dict[str, str] = {}
    all_levels: dict[str, list[dict[str, str]]] = {}
    all_defaults: dict[str, str] = {}
    for entry in models_raw:
        if not isinstance(entry, dict):
            continue
        slug = str(entry.get("slug") or entry.get("id") or "").strip()
        if not slug:
            continue
        raw_levels = entry.get("supported_reasoning_levels")
        parsed_levels: list[dict[str, str]] = []
        seen_lvls: set[str] = set()
        if isinstance(raw_levels, list):
            for lvl in raw_levels:
                if isinstance(lvl, str):
                    effort = lvl.strip().lower()
                elif isinstance(lvl, dict):
                    effort = str(lvl.get("effort") or lvl.get("id") or "").strip().lower()
                else:
                    continue
                if not effort or effort in seen_lvls:
                    continue
                seen_lvls.add(effort)
                parsed_levels.append({"id": effort, "label": _reasoning_label(effort)})
        raw_def = str(entry.get("default_reasoning_level") or "").strip().lower()
        if parsed_levels:
            all_levels[slug] = parsed_levels
            if raw_def and raw_def in seen_lvls:
                all_defaults[slug] = raw_def
            else:
                all_defaults[slug] = parsed_levels[0]["id"]

        if str(entry.get("visibility") or "").strip().lower() == "hide":
            continue
        models.append(slug)
        display = str(entry.get("display_name") or entry.get("displayName") or "").strip()
        if display:
            labels[slug] = display
        if parsed_levels:
            visible_levels[slug] = parsed_levels
            visible_defaults[slug] = all_defaults[slug]
    return (
        dedupe_models(models),
        labels,
        visible_levels,
        visible_defaults,
        all_levels,
        all_defaults,
    )


def _discover_codex_models(home: Path) -> dict[str, Any]:
    codex_dir = home / ".codex"
    default_model = ""
    configured_effort = ""
    catalog_path: Path | None = None
    source = ""

    config_text = _read_bounded_text(codex_dir / "config.toml")
    if config_text:
        try:
            parsed = tomllib.loads(config_text)
        except tomllib.TOMLDecodeError:
            parsed = {}
        if isinstance(parsed, dict):
            raw_model = parsed.get("model")
            if isinstance(raw_model, str) and raw_model.strip():
                default_model = raw_model.strip()
                source = "codex_config"
            raw_effort = parsed.get("model_reasoning_effort")
            if isinstance(raw_effort, str) and raw_effort.strip():
                configured_effort = raw_effort.strip().lower()
            raw_catalog = parsed.get("model_catalog_json")
            if isinstance(raw_catalog, str) and raw_catalog.strip():
                candidate = Path(raw_catalog).expanduser()
                if candidate.is_file():
                    catalog_path = candidate

    models: list[str] = []
    labels: dict[str, str] = {}
    reasoning_levels: dict[str, list[dict[str, str]]] = {}
    default_reasoning: dict[str, str] = {}
    all_levels: dict[str, list[dict[str, str]]] = {}
    all_defaults: dict[str, str] = {}

    if catalog_path is not None:
        (
            cat_models,
            cat_labels,
            cat_levels,
            cat_defaults,
            cat_all_levels,
            cat_all_defaults,
        ) = _extract_codex_catalog_entries(_read_bounded_json(catalog_path))
        if cat_models:
            models = cat_models
            labels = cat_labels
            reasoning_levels = cat_levels
            default_reasoning = cat_defaults
            all_levels = cat_all_levels
            all_defaults = cat_all_defaults
            source = "codex_model_catalog"

    if not models:
        (
            cache_models,
            cache_labels,
            cache_levels,
            cache_defaults,
            cache_all_levels,
            cache_all_defaults,
        ) = _extract_codex_catalog_entries(_read_bounded_json(codex_dir / "models_cache.json"))
        if cache_models:
            models = cache_models
            labels = cache_labels
            reasoning_levels = cache_levels
            default_reasoning = cache_defaults
            all_levels = cache_all_levels
            all_defaults = cache_all_defaults
            source = source or "codex_models_cache"

    if default_model:
        models = dedupe_models([default_model, *models])
        # Attach reasoning levels for default_model (including `codex/<slug>` aliases)
        if default_model not in reasoning_levels:
            alias_slug = default_model.split("/", 1)[1] if "/" in default_model else default_model
            inherited = all_levels.get(default_model) or all_levels.get(alias_slug)
            if inherited:
                reasoning_levels[default_model] = inherited
                valid_ids = {item["id"] for item in inherited}
                if configured_effort and configured_effort in valid_ids:
                    default_reasoning[default_model] = configured_effort
                else:
                    default_reasoning[default_model] = (
                        all_defaults.get(default_model)
                        or all_defaults.get(alias_slug)
                        or inherited[0]["id"]
                    )

    if configured_effort:
        for mid, lvls in reasoning_levels.items():
            if mid == default_model and any(item["id"] == configured_effort for item in lvls):
                default_reasoning[mid] = configured_effort

    return {
        "default_model": default_model,
        "models": models,
        "model_labels": labels,
        "model_reasoning_levels": reasoning_levels,
        "model_default_reasoning": default_reasoning,
        "source": source,
    }


def _discover_claude_models(home: Path) -> dict[str, Any]:
    claude_dir = home / ".claude"
    default_model = ""
    configured_effort = ""
    models: list[str] = []
    labels: dict[str, str] = {}
    source = ""

    for filename in ("settings.json", "config.json"):
        data = _read_bounded_json(claude_dir / filename)
        if not isinstance(data, dict):
            continue
        raw_model = data.get("model")
        if isinstance(raw_model, str) and raw_model.strip():
            if not default_model:
                default_model = raw_model.strip()
            models.append(raw_model.strip())
            source = source or f"claude_{filename}"

        raw_effort = data.get("effortLevel")
        if (
            not configured_effort
            and isinstance(raw_effort, str)
            and raw_effort.strip().lower() in _CLAUDE_EFFORT_IDS
        ):
            configured_effort = raw_effort.strip().lower()

        env_raw = data.get("env")
        if isinstance(env_raw, dict):
            # Only inspect strictly allowlisted non-secret model variables.
            for env_key in _CLAUDE_MODEL_ENV_KEYS:
                val = env_raw.get(env_key)
                if isinstance(val, str) and val.strip():
                    cleaned = val.strip()
                    if env_key == "ANTHROPIC_MODEL" and not default_model:
                        default_model = cleaned
                    models.append(cleaned)
                    source = source or f"claude_{filename}"

        model_settings = data.get("modelSettings")
        if isinstance(model_settings, dict):
            for key in model_settings:
                cleaned = str(key or "").strip()
                if cleaned:
                    models.append(cleaned)
                    source = source or f"claude_{filename}"

    deduped = dedupe_models([*([default_model] if default_model else []), *models])
    default_effort = configured_effort or "medium"
    reasoning_levels = {mid: copy.deepcopy(_CLAUDE_EFFORT_LEVELS) for mid in deduped}
    default_reasoning = {mid: default_effort for mid in deduped}
    return {
        "default_model": default_model,
        "models": deduped,
        "model_labels": labels,
        "model_reasoning_levels": reasoning_levels,
        "model_default_reasoning": default_reasoning,
        "source": source,
    }


def _discover_agy_models_cli(resolved_bin: str) -> dict[str, Any]:
    if not resolved_bin:
        return _empty_discovery()
    try:
        proc = subprocess.run(
            [resolved_bin, "models"],
            check=False,
            capture_output=True,
            text=True,
            timeout=8,
            shell=False,
            env={**os.environ, "PATH": search_path()},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("agy_models_discovery_skipped", error_type=type(exc).__name__)
        return _empty_discovery()

    if proc.returncode != 0 or not (proc.stdout or "").strip():
        return _empty_discovery()

    raw_models: list[str] = []
    raw_labels: dict[str, str] = {}
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "\t" in line:
            model_id, display = line.split("\t", 1)
        else:
            parts = line.split(None, 1)
            model_id = parts[0]
            display = parts[1] if len(parts) > 1 else ""
        model_id = model_id.strip()
        display = display.strip()
        # Filter out obvious header/usage lines if any
        if not model_id or model_id.lower() in {"usage:", "models:", "id", "model"}:
            continue
        raw_models.append(model_id)
        if display:
            raw_labels[model_id] = display

    folded_models, folded_labels, reasoning_levels, default_reasoning = _fold_agy_variants(
        raw_models, raw_labels
    )
    return {
        "default_model": "",
        "models": folded_models,
        "model_labels": folded_labels,
        "model_reasoning_levels": reasoning_levels,
        "model_default_reasoning": default_reasoning,
        "source": "agy_cli" if folded_models else "",
    }


def _discover_opencode_models(home: Path) -> dict[str, Any]:
    cfg_dir = home / ".config" / "opencode"
    data = None
    source = ""
    for filename in ("opencode.json", "config.json"):
        loaded = _read_bounded_json(cfg_dir / filename)
        if isinstance(loaded, dict):
            data = loaded
            source = f"opencode_{filename}"
            break
    if not isinstance(data, dict):
        return _empty_discovery()

    default_model = str(data.get("model") or "").strip()
    models: list[str] = []
    labels: dict[str, str] = {}
    if default_model:
        models.append(default_model)

    providers = data.get("provider")
    if isinstance(providers, dict):
        for provider_id, pval in providers.items():
            if not isinstance(pval, dict):
                continue
            p_models = pval.get("models")
            if isinstance(p_models, dict):
                for mid, mval in p_models.items():
                    mid_clean = str(mid or "").strip()
                    if not mid_clean:
                        continue
                    full_id = mid_clean if "/" in mid_clean else f"{provider_id}/{mid_clean}"
                    models.append(full_id)
                    if isinstance(mval, dict):
                        display = str(mval.get("name") or "").strip()
                        if display:
                            labels[full_id] = display
            elif isinstance(p_models, list):
                for entry in p_models:
                    mid_clean = (
                        str(entry.get("id") or "").strip()
                        if isinstance(entry, dict)
                        else str(entry or "").strip()
                    )
                    if not mid_clean:
                        continue
                    full_id = mid_clean if "/" in mid_clean else f"{provider_id}/{mid_clean}"
                    models.append(full_id)

    deduped = dedupe_models(models)
    return {
        "default_model": default_model,
        "models": deduped,
        "model_labels": labels,
        "source": source if deduped else "",
    }


def _discover_openclaw_models(home: Path) -> dict[str, Any]:
    data = _read_bounded_json(home / ".openclaw" / "openclaw.json")
    if not isinstance(data, dict):
        return _empty_discovery()

    default_model = ""
    models: list[str] = []

    agents = data.get("agents")
    defaults = agents.get("defaults") if isinstance(agents, dict) else None
    if isinstance(defaults, dict):
        raw_default = defaults.get("model")
        if isinstance(raw_default, str) and raw_default.strip():
            default_model = raw_default.strip()
        elif isinstance(raw_default, dict):
            primary = raw_default.get("primary")
            if isinstance(primary, str) and primary.strip():
                default_model = primary.strip()
        raw_models = defaults.get("models")
        if isinstance(raw_models, dict):
            models.extend(str(k).strip() for k in raw_models if str(k).strip())
        elif isinstance(raw_models, list):
            for entry in raw_models:
                if isinstance(entry, str) and entry.strip():
                    models.append(entry.strip())
                elif isinstance(entry, dict) and entry.get("id"):
                    models.append(str(entry["id"]).strip())

    models_sec = data.get("models")
    providers = models_sec.get("providers") if isinstance(models_sec, dict) else None
    if isinstance(providers, dict):
        for provider_id, pval in providers.items():
            if not isinstance(pval, dict):
                continue
            p_models = pval.get("models")
            if isinstance(p_models, list):
                for entry in p_models:
                    mid = (
                        str(entry.get("id") or "").strip()
                        if isinstance(entry, dict)
                        else str(entry or "").strip()
                    )
                    if mid:
                        models.append(mid if "/" in mid else f"{provider_id}/{mid}")
            elif isinstance(p_models, dict):
                for mid in p_models:
                    mid_clean = str(mid or "").strip()
                    if mid_clean:
                        models.append(
                            mid_clean if "/" in mid_clean else f"{provider_id}/{mid_clean}"
                        )

    deduped = dedupe_models([*([default_model] if default_model else []), *models])
    return {
        "default_model": default_model,
        "models": deduped,
        "model_labels": {},
        "source": "openclaw_config" if deduped else "",
    }


def _discover_hermes_models(home: Path) -> dict[str, Any]:
    text = _read_bounded_text(home / ".hermes" / "config.yaml")
    if not text:
        return _empty_discovery()
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError:
        return _empty_discovery()
    if not isinstance(data, dict):
        return _empty_discovery()

    default_model = ""
    models: list[str] = []
    raw_model = data.get("model")
    if isinstance(raw_model, str) and raw_model.strip():
        default_model = raw_model.strip()
        models.append(default_model)
    elif isinstance(raw_model, dict):
        raw_default = raw_model.get("default")
        if isinstance(raw_default, str) and raw_default.strip():
            default_model = raw_default.strip()
            models.append(default_model)

    fallbacks = data.get("fallback_models")
    if isinstance(fallbacks, list):
        for entry in fallbacks:
            if isinstance(entry, str) and entry.strip():
                models.append(entry.strip())
            elif isinstance(entry, dict) and entry.get("model"):
                models.append(str(entry["model"]).strip())

    deduped = dedupe_models(models)
    return {
        "default_model": default_model,
        "models": deduped,
        "model_labels": {},
        "source": "hermes_config" if deduped else "",
    }


def _dsh_base_model_id(model_id: str) -> str:
    cleaned = str(model_id or "").strip()
    if "/" in cleaned:
        cleaned = cleaned.split("/", 1)[1].strip()
    return cleaned.lower()


def _is_dsh_official_model(model_id: str) -> bool:
    return _dsh_base_model_id(model_id) in _DSH_OFFICIAL_MODEL_IDS


def _dsh_levels_payload(level_ids: Any) -> list[dict[str, str]]:
    present = {
        str(lvl or "").strip().lower() for lvl in (level_ids or ()) if str(lvl or "").strip()
    }
    return [
        {"id": lvl, "label": _reasoning_label(lvl)}
        for lvl in _DSH_THINKING_LEVEL_ORDER
        if lvl in present
    ]


def _normalize_dsh_effort_id(raw: Any) -> str:
    cleaned = str(raw or "").strip().lower()
    if cleaned == "none":
        cleaned = "off"
    return cleaned if cleaned in _DSH_THINKING_LEVEL_SET else ""


def _parse_dsh_declared_reasoning_efforts(raw: Any) -> tuple[bool, list[dict[str, str]]]:
    """Parse explicit Cordis `reasoningEfforts` (`false`, dict, or list) into `(explicit, levels)`."""
    if raw is False:
        return True, []
    if isinstance(raw, dict):
        keys = [_normalize_dsh_effort_id(k) for k in raw]
        levels = _dsh_levels_payload([k for k in keys if k])
        return (True, levels) if levels else (False, [])
    if isinstance(raw, list):
        parsed: list[str] = []
        for item in raw:
            if isinstance(item, str):
                norm = _normalize_dsh_effort_id(item)
            elif isinstance(item, dict):
                norm = _normalize_dsh_effort_id(item.get("id") or item.get("effort"))
            else:
                norm = ""
            if norm:
                parsed.append(norm)
        levels = _dsh_levels_payload(parsed)
        return (True, levels) if levels else (False, [])
    return False, []


def _is_thinking_disabled(value: Any) -> bool:
    if value is False:
        return True
    return isinstance(value, str) and value.strip().lower() in {"disabled", "off", "false"}


def _pick_dsh_default_effort(
    levels: list[dict[str, str]],
    *candidates: str,
    prefer_high: bool = False,
) -> str:
    if not levels:
        return ""
    valid_ids = [item["id"] for item in levels]
    valid_set = set(valid_ids)
    for cand in candidates:
        norm = _normalize_dsh_effort_id(cand)
        if norm and norm in valid_set:
            return norm
    if prefer_high and "high" in valid_set:
        return "high"
    return valid_ids[0]


def _extract_dsh_cordis_models(
    entries: Any,
) -> tuple[
    str,
    list[str],
    dict[str, str],
    str,
    dict[str, list[dict[str, str]]],
    dict[str, str],
]:
    """Extract default_model, models, labels, default_effort, and reasoning metadata from DSH Cordis YAML entries."""
    if not isinstance(entries, list):
        return "", [], {}, "", {}, {}
    default_model = ""
    default_effort = ""
    models: list[str] = []
    labels: dict[str, str] = {}
    model_reasoning_levels: dict[str, list[dict[str, str]]] = {}
    model_default_reasoning: dict[str, str] = {}
    official_thinking_disabled = False
    official_plugin_effort = ""

    def _consume_model_list(
        raw_models: Any,
        *,
        provider_prefix: str = "",
        plugin_thinking_disabled: bool = False,
        plugin_effort: str = "",
    ) -> None:
        if not isinstance(raw_models, list):
            return
        for item in raw_models:
            if isinstance(item, str) and item.strip():
                raw_mid = item.strip()
                mid = (
                    raw_mid
                    if (not provider_prefix or "/" in raw_mid)
                    else f"{provider_prefix}/{raw_mid}"
                )
                models.append(mid)
                if _is_dsh_official_model(mid) and mid not in model_reasoning_levels:
                    if plugin_thinking_disabled:
                        model_reasoning_levels[mid] = _dsh_levels_payload(("off",))
                        model_default_reasoning[mid] = "off"
                    else:
                        lvls = _dsh_levels_payload(_DSH_OFFICIAL_REASONING_LEVELS)
                        model_reasoning_levels[mid] = lvls
                        model_default_reasoning[mid] = _pick_dsh_default_effort(
                            lvls, plugin_effort, prefer_high=True
                        )
            elif isinstance(item, dict):
                raw_mid = str(item.get("id") or item.get("slug") or "").strip()
                if not raw_mid:
                    continue
                mid = (
                    raw_mid
                    if (not provider_prefix or "/" in raw_mid)
                    else f"{provider_prefix}/{raw_mid}"
                )
                models.append(mid)
                display = str(item.get("name") or item.get("displayName") or "").strip()
                if display:
                    labels[mid] = display
                raw_efforts = (
                    item["reasoningEfforts"]
                    if "reasoningEfforts" in item
                    else item.get("reasoning_efforts")
                )
                explicit, parsed_levels = _parse_dsh_declared_reasoning_efforts(raw_efforts)
                item_default = _normalize_dsh_effort_id(
                    item.get("defaultReasoningEffort")
                    or item.get("reasoningEffort")
                    or item.get("effortDefault")
                    or item.get("default_reasoning_effort")
                )
                if explicit:
                    model_reasoning_levels[mid] = parsed_levels
                    if parsed_levels:
                        model_default_reasoning[mid] = _pick_dsh_default_effort(
                            parsed_levels,
                            item_default,
                            plugin_effort,
                            prefer_high=_is_dsh_official_model(mid),
                        )
                    else:
                        model_default_reasoning.pop(mid, None)
                elif _is_dsh_official_model(mid) and mid not in model_reasoning_levels:
                    if plugin_thinking_disabled:
                        model_reasoning_levels[mid] = _dsh_levels_payload(("off",))
                        model_default_reasoning[mid] = "off"
                    else:
                        lvls = _dsh_levels_payload(_DSH_OFFICIAL_REASONING_LEVELS)
                        model_reasoning_levels[mid] = lvls
                        model_default_reasoning[mid] = _pick_dsh_default_effort(
                            lvls, item_default, plugin_effort, prefer_high=True
                        )

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        eid = str(entry.get("id") or "").strip().lower()
        ename = str(entry.get("name") or "").strip().lower()
        cfg = entry.get("config")
        if not isinstance(cfg, dict):
            continue
        if eid == "agent-default-model" or "agent-default-model" in ename:
            raw_default = cfg.get("model")
            if isinstance(raw_default, str) and raw_default.strip():
                default_model = raw_default.strip()
            raw_eff = _normalize_dsh_effort_id(cfg.get("reasoningEffort"))
            if raw_eff:
                default_effort = raw_eff

        is_deepseek_plugin = "deepseek" in eid or "deepseek" in ename
        plugin_thinking_disabled = _is_thinking_disabled(cfg.get("thinking"))
        plugin_effort = _normalize_dsh_effort_id(cfg.get("reasoningEffort") or cfg.get("reasoning"))
        if is_deepseek_plugin:
            if plugin_thinking_disabled:
                official_thinking_disabled = True
            if plugin_effort:
                official_plugin_effort = plugin_effort

        _consume_model_list(
            cfg.get("models"),
            plugin_thinking_disabled=plugin_thinking_disabled,
            plugin_effort=plugin_effort,
        )

        providers = cfg.get("providers")
        if isinstance(providers, dict):
            for prov_id, prov_cfg in providers.items():
                if not isinstance(prov_cfg, dict):
                    continue
                clean_prov = str(prov_id or "").strip()
                prov_disabled = _is_thinking_disabled(prov_cfg.get("thinking"))
                prov_effort = _normalize_dsh_effort_id(
                    prov_cfg.get("reasoningEffort") or prov_cfg.get("reasoning")
                )
                _consume_model_list(
                    prov_cfg.get("models"),
                    provider_prefix=clean_prov,
                    plugin_thinking_disabled=prov_disabled,
                    plugin_effort=prov_effort,
                )

    deduped = dedupe_models(models)
    candidate_ids = dedupe_models([*([default_model] if default_model else []), *deduped])
    for mid in candidate_ids:
        if mid not in model_reasoning_levels and _is_dsh_official_model(mid):
            if official_thinking_disabled:
                model_reasoning_levels[mid] = _dsh_levels_payload(("off",))
                model_default_reasoning[mid] = "off"
            else:
                lvls = _dsh_levels_payload(_DSH_OFFICIAL_REASONING_LEVELS)
                model_reasoning_levels[mid] = lvls
                model_default_reasoning[mid] = _pick_dsh_default_effort(
                    lvls,
                    default_effort if mid == default_model else "",
                    official_plugin_effort,
                    prefer_high=True,
                )

    if default_model and default_effort and default_model in model_reasoning_levels:
        lvls = model_reasoning_levels[default_model]
        if any(item["id"] == default_effort for item in lvls):
            model_default_reasoning[default_model] = default_effort

    return (
        default_model,
        deduped,
        labels,
        default_effort,
        model_reasoning_levels,
        model_default_reasoning,
    )


def _discover_dsh_models(home: Path, resolved_bin: str = "") -> dict[str, Any]:
    """Discover real non-secret models configured for DeepSeek Harness (dsh).

    Reads non-secret YAML files under `$DSH_HOME/profiles/*/` (strictly skipping
    dot-files and any credential/secret files like `.credentials.yaml`) and optionally
    reads `dsh --profile headless --dump-config` (stripping `!!js` tags before safe YAML load).
    """
    env_dsh_home = os.environ.get("DSH_HOME", "").strip()
    dsh_home = Path(env_dsh_home).expanduser() if env_dsh_home else (home / ".dsh")

    default_model = ""
    default_effort = ""
    models: list[str] = []
    labels: dict[str, str] = {}
    model_reasoning_levels: dict[str, list[dict[str, str]]] = {}
    model_default_reasoning: dict[str, str] = {}
    source = ""

    def _merge_extracted(extracted: tuple[Any, ...], src_name: str) -> None:
        nonlocal default_model, default_effort, source
        (
            p_default,
            p_models,
            p_labels,
            p_effort,
            p_levels,
            p_def_reasoning,
        ) = extracted
        if p_default and not default_model:
            default_model = p_default
            source = source or src_name
        if p_effort and not default_effort:
            default_effort = p_effort
        if p_models:
            models.extend(p_models)
            labels.update({k: v for k, v in p_labels.items() if k not in labels})
            source = source or src_name
        for mid, lvls in p_levels.items():
            if mid not in model_reasoning_levels:
                model_reasoning_levels[mid] = lvls
        for mid, eff in p_def_reasoning.items():
            if mid not in model_default_reasoning and model_reasoning_levels.get(mid):
                model_default_reasoning[mid] = eff

    profiles_dir = dsh_home / "profiles"
    if profiles_dir.is_dir():
        # Check headless first, then remaining profiles deterministically.
        profile_dirs = sorted(
            (p for p in profiles_dir.iterdir() if p.is_dir() and not p.name.startswith(".")),
            key=lambda p: (0 if p.name == "headless" else 1, p.name),
        )
        for pdir in profile_dirs:
            for fname in ("cordis.patch.yml", "cordis.patch.yaml", "cordis.yml", "cordis.yaml"):
                fpath = pdir / fname
                low_name = fpath.name.lower()
                if fpath.name.startswith(".") or any(
                    tok in low_name for tok in _SECRET_FILENAME_TOKENS
                ):
                    continue
                text = _read_bounded_text(fpath)
                if not text:
                    continue
                sanitized = _YAML_JS_TAG_RE.sub("", text)
                try:
                    parsed = yaml.safe_load(sanitized)
                except yaml.YAMLError:
                    continue
                _merge_extracted(_extract_dsh_cordis_models(parsed), "dsh_profiles")

    # Also read composed headless defaults via `dsh --profile headless --dump-config` (~80ms)
    # when `default_model` or `models` is still missing and binary is available.
    if resolved_bin and (not default_model or not models):
        try:
            proc = subprocess.run(
                [resolved_bin, "--profile", "headless", "--dump-config"],
                check=False,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=4,
                shell=False,
                env={**os.environ, "PATH": search_path()},
            )
            if proc.returncode == 0 and (proc.stdout or "").strip():
                sanitized = _YAML_JS_TAG_RE.sub("", proc.stdout)
                parsed = yaml.safe_load(sanitized)
                _merge_extracted(_extract_dsh_cordis_models(parsed), "dsh_dump_config")
        except (OSError, subprocess.SubprocessError, yaml.YAMLError) as exc:
            log.debug("dsh_dump_config_discovery_skipped", error_type=type(exc).__name__)

    deduped = dedupe_models([*([default_model] if default_model else []), *models])
    for mid in deduped:
        if mid not in model_reasoning_levels and _is_dsh_official_model(mid):
            lvls = _dsh_levels_payload(_DSH_OFFICIAL_REASONING_LEVELS)
            model_reasoning_levels[mid] = lvls
            model_default_reasoning[mid] = _pick_dsh_default_effort(
                lvls,
                default_effort if mid == default_model else "",
                prefer_high=True,
            )

    if default_model and default_effort and default_model in model_reasoning_levels:
        lvls = model_reasoning_levels[default_model]
        if any(item["id"] == default_effort for item in lvls):
            model_default_reasoning[default_model] = default_effort

    return {
        "default_model": default_model,
        "models": deduped,
        "model_labels": labels,
        "model_reasoning_levels": model_reasoning_levels,
        "model_default_reasoning": model_default_reasoning,
        "source": source if deduped else "",
    }


def _identify_discovery_kind(profile: dict[str, Any]) -> str:
    hid = str(profile.get("id") or "").strip().lower()
    adapter = str(profile.get("adapter_type") or profile.get("adapter") or "").strip().lower()
    cmd = (
        Path(str(profile.get("command") or "").strip()).name.lower()
        if profile.get("command")
        else ""
    )
    if adapter == "codex" or hid == "builtin-codex" or cmd == "codex":
        return "codex"
    if adapter == "claude_code" or hid == "builtin-claude" or cmd == "claude":
        return "claude"
    if adapter == "antigravity" or hid == "builtin-agy" or cmd == "agy":
        return "agy"
    if adapter == "external_dsh" or hid == "builtin-external-dsh" or cmd == "dsh":
        return "dsh"
    if hid == "builtin-opencode" or cmd == "opencode":
        return "opencode"
    if hid == "builtin-openclaw" or cmd == "openclaw":
        return "openclaw"
    if hid == "builtin-hermes" or cmd in {"hermes-agent", "hermes"}:
        return "hermes"
    return ""


def discover_harness_models(
    profile: dict[str, Any],
    *,
    resolved_command: str = "",
    force_cli: bool = False,
    bypass_cache: bool = False,
    home_dir: Path | None = None,
    ttl_seconds: float = _DEFAULT_DISCOVERY_TTL_SECONDS,
    disk_cache: dict[str, Any] | None = None,
    on_async_result: Any = None,
) -> dict[str, Any]:
    """Dynamically discover real locally configured/available models for a harness.

    - Strictly read-only, never reads/logs secrets/keys/tokens.
    - Never returns hardcoded/fictional model lists.
    - File-based discovery (codex, claude, dsh, opencode, openclaw, hermes) runs quickly.
    - Subprocess discovery (`agy models`) runs synchronously only when `force_cli=True`
      (e.g. during `POST /probe`), and uses TTL cache + non-blocking background refresh
      during normal `GET /api/research/harnesses`.
    """
    if str(profile.get("kind") or "") not in {"local_cli", "external_dsh"}:
        return _empty_discovery()
    if not resolved_command:
        return _empty_discovery()

    disc_kind = _identify_discovery_kind(profile)
    if not disc_kind:
        return _empty_discovery()

    home = (home_dir or Path.home()).expanduser()
    cache_key = (disc_kind, resolved_command, str(home))
    now = time.monotonic()

    if not bypass_cache:
        with _DISCOVERY_CACHE_LOCK:
            cached = _DISCOVERY_CACHE.get(cache_key)
            if cached is not None and (now - cached[0]) < ttl_seconds:
                return copy.deepcopy(cached[1])

    if disc_kind == "agy":
        if force_cli:
            result = _discover_agy_models_cli(resolved_command)
            with _DISCOVERY_CACHE_LOCK:
                _DISCOVERY_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(result))
            if callable(on_async_result) and result["models"]:
                on_async_result(result)
            return result

        # Non-blocking path for GET /api/research/harnesses:
        # 1) Return fresh disk cache if available (folding legacy ungrouped agy entries seamlessly)
        cached_disk_result: dict[str, Any] | None = None
        if isinstance(disk_cache, dict) and disk_cache.get("models"):
            disk_models = dedupe_models(disk_cache.get("models"))
            disk_labels = dict(disk_cache.get("model_labels") or {})
            disk_levels = dict(disk_cache.get("model_reasoning_levels") or {})
            disk_def_r = dict(disk_cache.get("model_default_reasoning") or {})
            if not disk_levels and any(_AGY_SUFFIX_RE.match(m) for m in disk_models):
                disk_models, disk_labels, disk_levels, disk_def_r = _fold_agy_variants(
                    disk_models, disk_labels
                )
            cached_disk_result = {
                "default_model": str(disk_cache.get("default_model") or ""),
                "models": disk_models,
                "model_labels": disk_labels,
                "model_reasoning_levels": disk_levels,
                "model_default_reasoning": disk_def_r,
                "source": str(disk_cache.get("source") or "agy_cli"),
            }
            if (time.time() - float(disk_cache.get("discovered_at") or 0.0)) < ttl_seconds:
                with _DISCOVERY_CACHE_LOCK:
                    _DISCOVERY_CACHE[cache_key] = (now, copy.deepcopy(cached_disk_result))
                return cached_disk_result

        # 2) Trigger one deduplicated background refresh so future calls are instant
        should_spawn = False
        with _DISCOVERY_CACHE_LOCK:
            if cache_key not in _BG_REFRESH_INFLIGHT:
                _BG_REFRESH_INFLIGHT.add(cache_key)
                should_spawn = True

        if should_spawn:

            def _bg_agy() -> None:
                try:
                    fresh = _discover_agy_models_cli(resolved_command)
                    with _DISCOVERY_CACHE_LOCK:
                        _DISCOVERY_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(fresh))
                    if callable(on_async_result) and fresh["models"]:
                        on_async_result(fresh)
                finally:
                    with _DISCOVERY_CACHE_LOCK:
                        _BG_REFRESH_INFLIGHT.discard(cache_key)

            threading.Thread(
                target=_bg_agy,
                name="rwb-agy-models-discovery",
                daemon=True,
            ).start()

        return cached_disk_result or _empty_discovery()

    if disc_kind == "codex":
        result = _discover_codex_models(home)
    elif disc_kind == "claude":
        result = _discover_claude_models(home)
    elif disc_kind == "dsh":
        result = _discover_dsh_models(home, resolved_bin=resolved_command)
    elif disc_kind == "opencode":
        result = _discover_opencode_models(home)
    elif disc_kind == "openclaw":
        result = _discover_openclaw_models(home)
    elif disc_kind == "hermes":
        result = _discover_hermes_models(home)
    else:
        result = _empty_discovery()

    with _DISCOVERY_CACHE_LOCK:
        _DISCOVERY_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(result))
    return result


# ---- Live Health Probing ----


def _probe_cli(harness_id: str, command: str, started: float) -> dict[str, Any]:
    resolved = resolve_executable(command)
    checked_at = time.time()
    if not resolved:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "not_installed",
            "available": False,
            "executable_path": "",
            "resolved_command": "",
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"本机未找到可执行命令：{command}",
            "checked_at": checked_at,
        }
    version_text = ""
    try:
        proc = subprocess.run(
            [resolved, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=6,
            shell=False,
            env={**os.environ, "PATH": search_path()},
        )
        raw_out = (proc.stdout or proc.stderr or "").strip().splitlines()
        version_text = raw_out[0][:140] if raw_out else "已检测到可执行文件"
    except (OSError, subprocess.SubprocessError) as exc:
        version_text = f"可执行文件存在（版本探测跳过：{type(exc).__name__}）"
    return {
        "harness_id": harness_id,
        "agent_id": harness_id,
        "status": "ready",
        "available": True,
        "executable_path": resolved,
        "resolved_command": resolved,
        "version": version_text,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "message": f"连通正常：{resolved}",
        "checked_at": time.time(),
    }


def _probe_http(
    harness_id: str,
    target: str,
    headers: dict[str, str],
    started: float,
) -> dict[str, Any]:
    try:
        with httpx.Client(timeout=6.0, trust_env=False) as client:
            resp = client.get(target, headers=headers)
        ok = resp.status_code < 500
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "ready" if ok else "error",
            "available": ok,
            "executable_path": "",
            "resolved_command": target,
            "version": f"HTTP {resp.status_code}",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": (
                f"端点已响应 HTTP {resp.status_code}" if ok else f"端点异常 HTTP {resp.status_code}"
            ),
            "checked_at": time.time(),
        }
    except httpx.HTTPError as exc:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "error",
            "available": False,
            "executable_path": "",
            "resolved_command": target,
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"无法连接端点：{type(exc).__name__}",
            "checked_at": time.time(),
        }


def _probe_ws(harness_id: str, target: str, started: float) -> dict[str, Any]:
    parsed = urlsplit(target)
    host = parsed.hostname or ""
    port = parsed.port or (443 if parsed.scheme == "wss" else 80)
    if not host:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "unconfigured",
            "available": False,
            "executable_path": "",
            "resolved_command": target,
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": "WebSocket 地址缺少主机名",
            "checked_at": time.time(),
        }
    try:
        with socket.create_connection((host, port), timeout=5.0):
            pass
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "ready",
            "available": True,
            "executable_path": "",
            "resolved_command": target,
            "version": f"{parsed.scheme.upper()} TCP OK",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"WebSocket 端口可达：{host}:{port}",
            "checked_at": time.time(),
        }
    except OSError as exc:
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "error",
            "available": False,
            "executable_path": "",
            "resolved_command": target,
            "version": "",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": f"无法连接 WebSocket 端点：{type(exc).__name__}",
            "checked_at": time.time(),
        }


def probe_profile(profile: dict[str, Any], secrets: dict[str, str]) -> dict[str, Any]:
    """Run a live executable or endpoint health probe for any registered harness/agent."""
    started = time.perf_counter()
    harness_id = str(profile["id"])
    kind = str(profile["kind"])
    effective_transport = str(profile.get("effective_transport") or "")
    acp_command = str(profile.get("acp_command") or "").strip()
    resolved_acp = str(profile.get("resolved_acp_command") or "")

    def _with_acp_meta(result: dict[str, Any], *, eff: str = "") -> dict[str, Any]:
        return {
            **result,
            "effective_transport": eff or effective_transport,
            "acp_command": acp_command,
            "resolved_acp_command": (
                result.get("executable_path", "")
                if (eff or effective_transport) == "acp"
                else resolved_acp
            ),
        }

    if kind == "local_cli":
        if effective_transport == "acp":
            target_cmd = acp_command or str(profile.get("command") or "")
            if not target_cmd:
                return _with_acp_meta(
                    {
                        "harness_id": harness_id,
                        "agent_id": harness_id,
                        "status": "unconfigured",
                        "available": False,
                        "executable_path": "",
                        "resolved_command": "",
                        "version": "",
                        "latency_ms": int((time.perf_counter() - started) * 1000),
                        "message": "请先配置 ACP 可执行命令",
                        "checked_at": time.time(),
                    },
                    eff="acp",
                )
            return _with_acp_meta(_probe_cli(harness_id, target_cmd, started), eff="acp")
        return _with_acp_meta(_probe_cli(harness_id, str(profile.get("command") or ""), started))

    if kind == "external_dsh":
        if effective_transport == "acp":
            target_cmd = acp_command or str(profile.get("command") or "")
            if not target_cmd:
                return _with_acp_meta(
                    {
                        "harness_id": harness_id,
                        "agent_id": harness_id,
                        "status": "unconfigured",
                        "available": False,
                        "executable_path": "",
                        "resolved_command": "",
                        "version": "",
                        "latency_ms": int((time.perf_counter() - started) * 1000),
                        "message": "请先配置 ACP 可执行命令",
                        "checked_at": time.time(),
                    },
                    eff="acp",
                )
            return _with_acp_meta(_probe_cli(harness_id, target_cmd, started), eff="acp")
        transport = infer_external_dsh_transport(profile)
        endpoint = str(
            profile.get("endpoint_url") or profile.get("base_url") or profile.get("url") or ""
        ).strip()
        command = str(profile.get("command") or "").strip()
        if transport == "http" and endpoint:
            headers = dict(profile.get("headers") or {})
            token = resolve_secret_token(profile, secrets)
            if token and "Authorization" not in headers:
                headers["Authorization"] = f"Bearer {token}"
            return _with_acp_meta(_probe_http(harness_id, endpoint, headers, started), eff="http")
        if transport == "ws" and endpoint:
            return _with_acp_meta(_probe_ws(harness_id, endpoint, started), eff="ws")
        if transport == "cli" and command:
            return _with_acp_meta(_probe_cli(harness_id, command, started), eff="cli")
        return _with_acp_meta(
            {
                "harness_id": harness_id,
                "agent_id": harness_id,
                "status": "unconfigured",
                "available": False,
                "executable_path": "",
                "resolved_command": "",
                "version": "",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "message": "请先配置外部 DSH 的 CLI 命令或 HTTP/WS 服务地址",
                "checked_at": time.time(),
            }
        )

    if kind == "desktop_app":
        raw_app = str(profile.get("app_path") or "").strip()
        expanded = Path(raw_app).expanduser() if raw_app else None
        exists = bool(expanded and expanded.exists())
        mcp_cfg = str(profile.get("mcp_config_path") or "").strip()
        mcp_exists = bool(mcp_cfg and Path(mcp_cfg).expanduser().exists())
        return {
            "harness_id": harness_id,
            "agent_id": harness_id,
            "status": "ready" if exists else "not_installed",
            "available": exists,
            "executable_path": str(expanded) if exists and expanded else "",
            "resolved_command": str(expanded) if exists and expanded else "",
            "version": "已检测到 MCP 配置" if mcp_exists else "桌面应用模式",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "message": (
                f"已安装：{expanded}"
                if exists and expanded
                else f"本机未找到桌面应用：{raw_app or '未设置'}"
            ),
            "checked_at": time.time(),
        }

    if kind in {"webhook", "openai_compatible"}:
        target = (
            str(profile.get("url") or "")
            if kind == "webhook"
            else f"{str(profile.get('base_url') or '').rstrip('/')}/models"
        )
        if not target or target == "/models":
            return {
                "harness_id": harness_id,
                "agent_id": harness_id,
                "status": "unconfigured",
                "available": False,
                "executable_path": "",
                "resolved_command": "",
                "version": "",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "message": "端点地址尚未配置",
                "checked_at": time.time(),
            }
        headers = dict(profile.get("headers") or {})
        token = resolve_secret_token(profile, secrets)
        if token and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {token}"
        return _probe_http(harness_id, target, headers, started)

    return {
        "harness_id": harness_id,
        "agent_id": harness_id,
        "status": "ready",
        "available": True,
        "executable_path": "",
        "resolved_command": "mcp",
        "version": "MCP",
        "latency_ms": 0,
        "message": "MCP 通道就绪",
        "checked_at": time.time(),
    }
