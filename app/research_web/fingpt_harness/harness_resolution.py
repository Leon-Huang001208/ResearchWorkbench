"""FinGPT External Harness access checks, harness/transport resolution, and skill catalog helpers."""

from __future__ import annotations

import copy
import os
from collections.abc import Callable
from typing import Any

from core.observability import get_logger

from ..tenant_policy import local_data_bridge_required
from .adapters import (
    AcpAdapter,
    AcpProcessPool,
    HarnessAdapter,
    resolve_binary,
)
from .events import (
    BUILTIN_ENGINE_IDS,
    HarnessRuntimeError,
    normalize_reasoning_effort,
)

log = get_logger(__name__)

_DEFAULT_FALLBACK_HARNESSES: dict[str, dict[str, Any]] = {
    "builtin-codex": {
        "id": "builtin-codex",
        "name": "Codex CLI",
        "kind": "local_cli",
        "adapter_type": "codex",
        "builtin": True,
        "fingpt_supported": True,
        "command": "codex",
        "args": ["exec", "--json", "-"],
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "-m",
        "timeout_seconds": 600,
    },
    "builtin-claude": {
        "id": "builtin-claude",
        "name": "Claude Code",
        "kind": "local_cli",
        "adapter_type": "claude_code",
        "builtin": True,
        "fingpt_supported": True,
        "command": "claude",
        "args": ["-p", "--output-format", "stream-json", "--verbose"],
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "--model",
        "timeout_seconds": 600,
    },
    "builtin-agy": {
        "id": "builtin-agy",
        "name": "Antigravity",
        "kind": "local_cli",
        "adapter_type": "antigravity",
        "builtin": True,
        "fingpt_supported": True,
        "command": "agy",
        "args": ["-p", "--output-format", "stream-json"],
        "supports_acp": True,
        "acp_command": "agy",
        "acp_args": ["acp"],
        "preferred_transport": "auto",
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "--model",
        "timeout_seconds": 600,
    },
    "builtin-external-dsh": {
        "id": "builtin-external-dsh",
        "name": "DeepSeek Harness",
        "kind": "external_dsh",
        "adapter_type": "external_dsh",
        "builtin": True,
        "fingpt_supported": True,
        "command": "dsh",
        "args": ["--profile", "headless", "--json", "-"],
        "endpoint_url": "",
        "transport": "cli",
        "input_mode": "stdin",
        "default_model": "",
        "models": [],
        "model_flag": "",
        "timeout_seconds": 600,
    },
    "builtin-opencode": {
        "id": "builtin-opencode",
        "name": "OpenCode",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "builtin": True,
        "fingpt_supported": True,
        "command": "opencode",
        "args": ["run", "{prompt}"],
        "supports_acp": True,
        "acp_command": "opencode",
        "acp_args": ["acp"],
        "preferred_transport": "auto",
        "input_mode": "arg",
        "default_model": "",
        "models": [],
        "model_flag": "-m",
        "timeout_seconds": 600,
    },
    "builtin-openclaw": {
        "id": "builtin-openclaw",
        "name": "OpenClaw",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "builtin": True,
        "fingpt_supported": True,
        "command": "openclaw",
        "args": ["agent", "--local", "-m", "{prompt}"],
        "input_mode": "arg",
        "default_model": "",
        "models": [],
        "model_flag": "",
        "timeout_seconds": 600,
    },
    "builtin-hermes": {
        "id": "builtin-hermes",
        "name": "Hermes Agent",
        "kind": "local_cli",
        "adapter_type": "generic_cli",
        "builtin": True,
        "fingpt_supported": True,
        "command": "hermes-agent",
        "args": ["-q", "{prompt}"],
        "supports_acp": True,
        "acp_command": "hermes-acp",
        "acp_args": [],
        "preferred_transport": "auto",
        "input_mode": "arg",
        "default_model": "",
        "models": [],
        "model_flag": "--model",
        "timeout_seconds": 600,
    },
}

_EXCLUDED_HARNESS_TOKENS = ("workbuddy", "t3-code", "t3_code", "t3code", "claude-desktop")


def is_external_harness_allowed(*, service_only: bool = False) -> bool:
    """Fail-closed access check: only primary/trusted single-user/admin accounts may use external harnesses."""
    if service_only:
        return False
    if os.environ.get("RWB_EXTERNAL_HARNESS_DISABLED") == "1":
        return False
    if os.environ.get("RWB_EXTERNAL_HARNESS_ENABLED") == "0":
        return False
    return not local_data_bridge_required()


def require_external_harness_access(*, service_only: bool = False) -> None:
    if not is_external_harness_allowed(service_only=service_only):
        log.warning("fingpt_external_harness_access_denied")
        raise HarnessRuntimeError(
            "仅主管理员/本机受信账户可使用外置 Harness",
            "external_harness_forbidden",
            403,
        )


def is_builtin_engine_id(harness_id: str | None) -> bool:
    return str(harness_id or "").strip().lower() in BUILTIN_ENGINE_IDS


def coerce_harness_spec(obj: Any) -> dict[str, Any]:
    """Normalize a registry object or dict into a mutable harness spec dict."""
    if isinstance(obj, dict):
        d = copy.deepcopy(obj)
    elif hasattr(obj, "model_dump") and callable(obj.model_dump):
        d = copy.deepcopy(obj.model_dump())
    else:
        d = {
            k: getattr(obj, k)
            for k in dir(obj)
            if not k.startswith("_") and not callable(getattr(obj, k))
        }
    hid = d.get("id") or d.get("harness_id") or ""
    d["id"] = str(hid)
    d["harness_id"] = str(hid)
    d["adapter_type"] = str(d.get("adapter_type") or d.get("adapter") or "generic_cli")
    d["executable_path"] = str(d.get("executable_path") or d.get("resolved_command") or "")
    d["default_model"] = str(d.get("default_model") or d.get("model") or "")
    d.setdefault("fingpt_supported", True)
    return d


def resolve_harness_spec(
    harness_registry: Any,
    harness_id: str,
    *,
    model: str | None = None,
    reasoning_effort: str | None = None,
    require_ready: bool = False,
) -> dict[str, Any]:
    """Resolve and validate an external harness spec, effective model, effort, and transport."""
    cleaned = str(harness_id or "").strip()
    clean_effort = normalize_reasoning_effort(reasoning_effort)
    if not cleaned:
        raise HarnessRuntimeError("请指定外置 Harness", "invalid_harness_id", 422)
    if is_builtin_engine_id(cleaned):
        raise HarnessRuntimeError(
            "外置 Harness 会话不可切换为内置引擎，仅支持在外置 Harness 间切换",
            "harness_family_mismatch",
            409,
        )
    low = cleaned.lower()
    if any(tok in low for tok in _EXCLUDED_HARNESS_TOKENS):
        raise HarnessRuntimeError(
            f"{cleaned} 不支持作为 FinGPT 外置 Harness 运行",
            "harness_not_supported",
            422,
        )

    spec_dict: dict[str, Any] | None = None
    if harness_registry is not None:
        resolver = getattr(harness_registry, "resolve_for_fingpt", None)
        getter = getattr(harness_registry, "get_harness", None)
        if callable(resolver):
            try:
                try:
                    resolved = resolver(
                        cleaned,
                        model=model,
                        reasoning_effort=clean_effort,
                        require_ready=require_ready,
                    )
                except TypeError:
                    resolved = resolver(cleaned, model=model, require_ready=require_ready)
                spec_dict = coerce_harness_spec(resolved)
            except Exception as exc:
                if isinstance(exc, HarnessRuntimeError):
                    raise
                code = getattr(exc, "code", None)
                status = getattr(exc, "status", None)
                if isinstance(code, str) and isinstance(status, int):
                    raise HarnessRuntimeError(str(exc), code, status) from exc
                raise
        elif callable(getter):
            found = getter(cleaned)
            if found is not None:
                spec_dict = coerce_harness_spec(found)

    if spec_dict is None:
        fallback = _DEFAULT_FALLBACK_HARNESSES.get(cleaned)
        if fallback is not None:
            spec_dict = copy.deepcopy(fallback)
            resolved_bin = resolve_binary(spec_dict.get("command", ""))
            spec_dict["executable_path"] = resolved_bin or ""
            spec_dict["available"] = bool(resolved_bin or spec_dict.get("endpoint_url"))

    if spec_dict is None:
        raise HarnessRuntimeError(
            f"未找到外置 Harness：{cleaned}",
            "harness_not_found",
            404,
        )

    if spec_dict.get("fingpt_supported") is False:
        raise HarnessRuntimeError(
            f"{spec_dict.get('name') or cleaned} 不支持在 FinGPT 中运行",
            "harness_not_supported",
            422,
        )

    if require_ready and spec_dict.get("available") is False:
        has_bin = bool(
            resolve_binary(
                str(spec_dict.get("command") or ""),
                fallback_executable=str(spec_dict.get("executable_path") or ""),
            )
        )
        has_endpoint = bool(str(spec_dict.get("endpoint_url") or "").strip())
        if not has_bin and not has_endpoint:
            raise HarnessRuntimeError(
                f"外置 Harness「{spec_dict.get('name') or cleaned}」尚未就绪，请在设置中检查安装或配置",
                "harness_not_ready",
                503,
            )

    spec_model = str(spec_dict.get("model") or "").strip()
    spec_effort = normalize_reasoning_effort(spec_dict.get("reasoning_effort"))
    effective_effort = spec_effort or clean_effort
    if spec_model:
        effective_model = spec_model
    elif isinstance(model, str) and model.strip():
        effective_model = model.strip()
    else:
        effective_model = str(spec_dict.get("default_model") or "").strip()

    # If model_entries defines explicit per-level model_id (e.g. agy variants) and resolver
    # did not already map it, map (base_model, reasoning_effort) -> variant model_id.
    if effective_model and effective_effort:
        for entry in spec_dict.get("model_entries") or []:
            if not isinstance(entry, dict) or entry.get("id") != effective_model:
                continue
            for level in entry.get("reasoning_levels") or []:
                if (
                    isinstance(level, dict)
                    and normalize_reasoning_effort(level.get("id")) == effective_effort
                    and isinstance(level.get("model_id"), str)
                    and level["model_id"].strip()
                ):
                    effective_model = level["model_id"].strip()
                    break

    spec_dict["effective_model"] = effective_model
    spec_dict["effective_reasoning_effort"] = effective_effort

    preferred_transport = str(spec_dict.get("preferred_transport") or "auto").strip().lower()
    acp_command = str(spec_dict.get("acp_command") or "").strip()
    resolved_acp = str(spec_dict.get("resolved_acp_command") or "").strip()
    if not resolved_acp and acp_command:
        resolved_acp = resolve_binary(acp_command) or ""
    supports_acp = bool(spec_dict.get("supports_acp") or acp_command)
    explicit_effective = str(spec_dict.get("effective_transport") or "").strip().lower()
    if explicit_effective in {"acp", "cli", "http", "ws"}:
        effective_transport = explicit_effective
    elif preferred_transport == "acp" or (
        preferred_transport == "auto" and supports_acp and resolved_acp
    ):
        effective_transport = "acp"
    elif str(spec_dict.get("transport") or "").lower() == "http" or (
        spec_dict.get("endpoint_url") and not spec_dict.get("command")
    ):
        effective_transport = "http"
    else:
        effective_transport = "cli"

    spec_dict["supports_acp"] = supports_acp
    spec_dict["acp_command"] = acp_command
    spec_dict["acp_args"] = list(spec_dict.get("acp_args") or [])
    spec_dict["resolved_acp_command"] = resolved_acp
    spec_dict["preferred_transport"] = preferred_transport
    spec_dict["effective_transport"] = effective_transport
    return spec_dict


def select_turn_adapter(
    spec: dict[str, Any],
    *,
    acp_pool: AcpProcessPool,
    adapter_factory: Callable[[dict[str, Any]], HarnessAdapter],
    skip_adapter: bool = False,
) -> tuple[HarnessAdapter | None, HarnessAdapter | None, str]:
    """Select primary adapter, optional ACP->CLI fallback adapter, and canonical transport label."""
    effective_transport = str(spec.get("effective_transport") or "cli").lower()
    preferred_transport = str(spec.get("preferred_transport") or "auto").lower()
    fallback_adapter: HarnessAdapter | None = None
    if skip_adapter:
        transport_used = (
            "acp"
            if effective_transport == "acp"
            else ("http" if effective_transport == "http" else "cli")
        )
        return None, None, transport_used
    if effective_transport == "acp":
        adapter: HarnessAdapter = AcpAdapter(pool=acp_pool)
        transport_used = "acp"
        if preferred_transport == "auto":
            fallback_adapter = adapter_factory(spec)
        return adapter, fallback_adapter, transport_used
    adapter = adapter_factory(spec)
    transport_used = "http" if effective_transport == "http" else "cli"
    return adapter, None, transport_used


def normalize_skill_id_list(raw: list[str] | None) -> list[str]:
    """Deduplicate, trim, and bound explicit skill IDs."""
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in raw:
        cleaned = str(item or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            out.append(cleaned[:120])
        if len(out) >= 10:
            break
    return out


def list_available_skills(research_service: Any, *, query: str = "") -> list[dict[str, Any]]:
    """List enabled public skills from the workbench capability catalog for the `/` Skill picker."""
    if research_service is None:
        return []
    catalog = getattr(research_service, "capabilities", None)
    if catalog is None:
        return []
    raw_items: list[dict[str, Any]] = []
    try:
        from ..capabilities.discovery import published_skills

        raw_items = list((published_skills(research_service) or {}).get("items") or [])
    except Exception as exc:  # noqa: BLE001
        log.debug("fingpt_published_skills_fallback", error_type=type(exc).__name__)
        if callable(getattr(catalog, "list", None)):
            try:
                raw_items = [
                    item
                    for item in (catalog.list("skill") or {}).get("items", [])
                    if isinstance(item, dict) and item.get("enabled") is True
                ]
            except Exception as exc2:  # noqa: BLE001
                log.warning("fingpt_skills_list_failed", error_type=type(exc2).__name__)
                return []

    q_low = str(query or "").strip().lower()
    results: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        sid_val = str(item.get("id") or "").strip()
        if not sid_val:
            continue
        name = str(item.get("name") or sid_val).strip()
        desc = str(item.get("description") or item.get("summary") or "").strip()
        category = str(
            item.get("category") or (item.get("facets") or {}).get("category") or "general"
        ).strip()
        inst_group = str(item.get("institute_group") or "").strip()
        inst_group_name = str(item.get("institute_group_name") or "").strip()

        asset_count = 0
        try:
            row = catalog.row(sid_val)
            ver = str(item.get("version") or row.get("version") or "")
            ver_rec = (row.get("versions") or {}).get(ver) or {}
            files = ver_rec.get("files") or []
            asset_count = sum(
                1
                for f in files
                if isinstance(f, dict)
                and str(f.get("path") or "").strip().lower() not in {"", "skill.md"}
            )
        except Exception:  # noqa: BLE001
            asset_count = int(item.get("asset_count") or 0)

        if q_low:
            haystack = f"{sid_val} {name} {desc} {category} {inst_group} {inst_group_name}".lower()
            if q_low not in haystack:
                continue

        results.append(
            {
                "id": sid_val,
                "name": name,
                "description": desc[:240],
                "category": category,
                "institute_group": inst_group,
                "institute_group_name": inst_group_name,
                "asset_count": asset_count,
            }
        )
    return results


def resolve_skill_records(research_service: Any, skill_ids: list[str]) -> list[dict[str, Any]]:
    """Resolve full Skill instructions & companion files from workbench capabilities."""
    clean_ids = normalize_skill_id_list(skill_ids)
    if not clean_ids or research_service is None:
        return []
    catalog = getattr(research_service, "capabilities", None)
    if catalog is None:
        return []
    resolved: list[dict[str, Any]] = []
    decode_fn = None
    try:
        from ..capabilities.storage import decode_file as _decode_file

        decode_fn = _decode_file
    except ImportError:
        decode_fn = None

    for skill_id in clean_ids:
        try:
            row = catalog.row(skill_id)
        except Exception as exc:  # noqa: BLE001
            log.debug(
                "fingpt_skill_lookup_skipped",
                skill_id=skill_id,
                error_type=type(exc).__name__,
            )
            continue
        if not isinstance(row, dict) or row.get("kind") != "skill" or not row.get("enabled"):
            continue
        ver_key = str(row.get("version") or "")
        ver_rec = (row.get("versions") or {}).get(ver_key)
        if not isinstance(ver_rec, dict):
            continue
        instructions = str(ver_rec.get("instructions") or "").strip()
        name = str(row.get("name") or skill_id).strip()
        companion_files: list[dict[str, Any]] = []
        for entry in ver_rec.get("files") or []:
            if not isinstance(entry, dict):
                continue
            path_str = str(entry.get("path") or "").strip()
            if not path_str or path_str.lower() == "skill.md":
                continue
            raw_bytes: bytes | None = None
            if isinstance(entry.get("content"), str):
                raw_bytes = entry["content"].encode("utf-8")
            elif decode_fn is not None:
                try:
                    raw_bytes = decode_fn(entry)
                except Exception:  # noqa: BLE001
                    raw_bytes = None
            if raw_bytes is not None:
                companion_files.append({"path": path_str, "bytes": raw_bytes})
        resolved.append(
            {
                "id": skill_id,
                "name": name,
                "instructions": instructions,
                "files": companion_files,
            }
        )
    return resolved


def lookup_skill_name(research_service: Any, skill_id: str | None) -> str | None:
    if not skill_id:
        return None
    catalog = (
        getattr(research_service, "capabilities", None) if research_service is not None else None
    )
    if catalog is None:
        return None
    try:
        row = catalog.row(skill_id)
        if isinstance(row, dict) and row.get("name"):
            return str(row["name"]).strip()
    except Exception:  # noqa: BLE001
        return None
    return None


def build_mounted_capabilities(
    research_service: Any,
    row: dict[str, Any],
    ledger: dict[str, Any],
    *,
    skill_name_lookup: Callable[[str | None], str | None],
) -> dict[str, Any]:
    """Build the session-level mounted MCP modules and active/pinned skills projection."""
    kb_enabled = False
    if research_service is not None:
        kb = getattr(research_service, "knowledge", None)
        if kb is not None and callable(getattr(kb, "status", None)):
            try:
                kb_st = kb.status() or {}
                kb_enabled = bool(kb_st.get("enabled") and kb_st.get("configured", True))
            except Exception:  # noqa: BLE001
                kb_enabled = False

    pinned_ids = normalize_skill_id_list(row.get("pinned_skills"))
    pinned_set = set(pinned_ids)
    pinned_objs = [
        {"id": sid_val, "name": skill_name_lookup(sid_val) or sid_val} for sid_val in pinned_ids
    ]

    active_by_id: dict[str, dict[str, Any]] = {}
    for p in pinned_objs:
        active_by_id[p["id"]] = {
            "id": p["id"],
            "name": p["name"],
            "pinned": True,
            "source": "explicit",
        }
    turns = [t for t in ledger.get("turns", []) if isinstance(t, dict)]
    if turns:
        for item in turns[-1].get("active_skills") or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            sk_id = str(item["id"])
            if sk_id not in active_by_id:
                active_by_id[sk_id] = {
                    "id": sk_id,
                    "name": str(item.get("name") or skill_name_lookup(sk_id) or sk_id),
                    "pinned": sk_id in pinned_set,
                    "source": str(item.get("source") or "explicit"),
                }
    auto_map = ledger.get("auto_skills")
    if isinstance(auto_map, dict):
        for sk_id, sk_name in auto_map.items():
            if sk_id not in active_by_id:
                active_by_id[sk_id] = {
                    "id": str(sk_id),
                    "name": str(sk_name or skill_name_lookup(sk_id) or sk_id),
                    "pinned": str(sk_id) in pinned_set,
                    "source": "auto",
                }

    return {
        "mcp_modules": [
            {"id": "datahub", "label": "DataHub", "enabled": True},
            {"id": "pit", "label": "PIT", "enabled": True},
            {"id": "knowledge", "label": "知识库", "enabled": kb_enabled},
            {"id": "reports", "label": "研报库", "enabled": True},
            {"id": "intel", "label": "情报日历", "enabled": True},
            {"id": "skills", "label": "Skills", "enabled": True},
        ],
        "active_skills": list(active_by_id.values()),
        "pinned_skills": pinned_objs,
        "as_of": row.get("as_of"),
    }
