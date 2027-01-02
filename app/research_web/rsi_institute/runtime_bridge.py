"""Real RWB LLM runtime bridge with honest deterministic PIT fallback.

Inspects configured `openai_compatible` profiles from RWB's shared
`HarnessRegistryStore` (plus optional local `store.data` or `RWB_LLM_*` env
config) without active external network probing on discovery.

Execution guarantees:
- Strictly enforces HTTP timeout <= 20s on any LLM call.
- Injects agent `system_prompt`, bound `skills`, and real local WorkDisk /
  Pilot A&B / F5 deterministic context while enforcing `live_execution_enabled = 0`.
- Never logs API keys, auth headers, or raw tokens.
- Gracefully degrades to local deterministic PIT briefing (`engine_mode="local_deterministic"`)
  with an honest `fallback_reason` whenever no ready model profile is configured
  or a remote/local model call fails — never raises 500 or fabricates returns.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from ..harness_registry import (
    BUILTIN_HARNESSES,
    HarnessRegistryError,
    HarnessRegistryStore,
    resolve_secret_token,
    validate_http_url,
)

log = logging.getLogger(__name__)

MAX_LLM_TIMEOUT_SEC: float = 20.0
LOCAL_ENGINE_MODE: str = "local_deterministic"
LLM_ENGINE_MODE: str = "llm"
LOCAL_MODEL_LABEL: str = "本机 PIT 确定性引擎"

_LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


@dataclass(frozen=True)
class RuntimeProfile:
    """Internal resolved OpenAI-compatible runtime profile (token kept in memory only)."""

    id: str
    name: str
    provider: str
    base_url: str
    model: str
    api_key: str
    headers: dict[str, str]
    timeout_seconds: float
    ready: bool
    is_local: bool

    @property
    def label(self) -> str:
        if self.model and self.name and self.model not in self.name:
            return f"{self.name} · {self.model}"
        return self.model or self.name or self.id


@dataclass(frozen=True)
class BridgeExecutionResult:
    """Normalized execution output returned by `execute_agent_turn`."""

    content: str
    meta: dict[str, Any]
    engine_mode: str
    model_label: str
    duration_ms: int
    tokens_est: int
    cost_cny: float
    fallback_reason: str
    started_at: str
    finished_at: str


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _is_loopback_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").strip().lower()
        return host in _LOOPBACK_HOSTS
    except ValueError:
        return False


def _safe_validate_url(url: str) -> str:
    cleaned = str(url or "").strip()
    if not cleaned:
        return ""
    try:
        return validate_http_url(cleaned, "API Base URL").rstrip("/")
    except HarnessRegistryError:
        return ""


def _clean_output_text(text: str) -> str:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```") and cleaned.endswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2:
            cleaned = "\n".join(lines[1:-1]).strip()
    return cleaned


def _discover_profiles(store: Any) -> list[RuntimeProfile]:
    """Read configured `openai_compatible` profiles from local store/registry without probing."""
    profiles: list[RuntimeProfile] = []
    seen_ids: set[str] = set()

    def _register(
        *,
        pid: str,
        name: str,
        provider: str,
        base_url_raw: str,
        model_raw: str,
        api_key: str,
        headers: dict[str, str] | None = None,
        timeout_raw: Any = MAX_LLM_TIMEOUT_SEC,
        enabled: bool = True,
    ) -> None:
        clean_id = str(pid or "").strip()
        if not clean_id or clean_id in seen_ids or not enabled:
            return
        valid_url = _safe_validate_url(base_url_raw)
        model = str(model_raw or "").strip()
        is_local = _is_loopback_url(valid_url) if valid_url else False
        ready = bool(valid_url and model and (api_key or is_local))
        try:
            timeout_val = float(timeout_raw or MAX_LLM_TIMEOUT_SEC)
        except (TypeError, ValueError):
            timeout_val = MAX_LLM_TIMEOUT_SEC
        timeout_clamped = max(2.0, min(timeout_val, MAX_LLM_TIMEOUT_SEC))
        clean_headers = (
            {str(k): str(v) for k, v in headers.items() if str(k).strip()}
            if isinstance(headers, dict)
            else {}
        )
        seen_ids.add(clean_id)
        profiles.append(
            RuntimeProfile(
                id=clean_id,
                name=str(name or clean_id).strip(),
                provider=provider,
                base_url=valid_url,
                model=model,
                api_key=str(api_key or ""),
                headers=clean_headers,
                timeout_seconds=timeout_clamped,
                ready=ready,
                is_local=is_local,
            )
        )

    # 1. Inspect RWB shared HarnessRegistryStore (`harness-registry/registry.json`)
    store_root = getattr(store, "root", None)
    if store_root is not None:
        try:
            reg_store = HarnessRegistryStore(Path(store_root))
            if (
                reg_store.registry_path.is_file()
                or (reg_store.legacy_root / "registry.json").is_file()
            ):
                reg = reg_store.load_registry()
                secrets = reg_store.load_secrets()

                # Custom openai_compatible profiles
                for raw_entry in reg.get("custom_agents") or []:
                    if not isinstance(raw_entry, dict):
                        continue
                    if str(raw_entry.get("kind") or "") != "openai_compatible":
                        continue
                    if raw_entry.get("enabled") is False:
                        continue
                    eid = str(raw_entry.get("id") or "").strip()
                    if not eid:
                        continue
                    model_name = (
                        str(raw_entry.get("default_model") or "").strip()
                        or str(raw_entry.get("model") or "").strip()
                    )
                    token = resolve_secret_token(raw_entry, secrets)
                    _register(
                        pid=eid,
                        name=str(raw_entry.get("name") or eid),
                        provider="openai_compatible",
                        base_url_raw=str(raw_entry.get("base_url") or ""),
                        model_raw=model_name,
                        api_key=token,
                        headers=raw_entry.get("headers"),
                        timeout_raw=raw_entry.get("timeout_seconds"),
                        enabled=True,
                    )

                # Builtin Ollama override (only if user configured a model)
                overrides = reg.get("overrides") or {}
                ollama_ov = overrides.get("builtin-ollama")
                if isinstance(ollama_ov, dict) and ollama_ov.get("enabled") is not False:
                    ollama_base = next(
                        (item for item in BUILTIN_HARNESSES if item.get("id") == "builtin-ollama"),
                        {},
                    )
                    merged = {**ollama_base, **ollama_ov}
                    model_name = (
                        str(merged.get("default_model") or "").strip()
                        or str(merged.get("model") or "").strip()
                    )
                    if model_name:
                        token = resolve_secret_token(merged, secrets)
                        _register(
                            pid="builtin-ollama",
                            name=str(merged.get("name") or "Ollama 本地模型"),
                            provider="ollama",
                            base_url_raw=str(merged.get("base_url") or "http://127.0.0.1:11434/v1"),
                            model_raw=model_name,
                            api_key=token,
                            headers=merged.get("headers"),
                            timeout_raw=merged.get("timeout_seconds"),
                            enabled=True,
                        )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "rsi_institute_registry_profile_scan_failed err_type=%s", type(exc).__name__
            )

    # 2. Inspect optional store.data runtime config (`openai_compatible` or `llm_runtime`)
    store_data = getattr(store, "data", None)
    if isinstance(store_data, dict):
        for cfg_key in ("openai_compatible", "llm_runtime"):
            cfg = store_data.get(cfg_key)
            if not isinstance(cfg, dict):
                continue
            if cfg.get("enabled") is False:
                continue
            base_url = str(cfg.get("base_url") or "").strip()
            model_name = (
                str(cfg.get("model") or "").strip() or str(cfg.get("default_model") or "").strip()
            )
            if not base_url and not model_name:
                continue
            api_key = str(cfg.get("api_key") or "").strip()
            if not api_key and cfg.get("api_key_env"):
                api_key = os.environ.get(str(cfg["api_key_env"]).strip(), "")
            _register(
                pid=str(cfg.get("id") or f"store:{cfg_key}"),
                name=str(cfg.get("name") or "RWB 默认模型运行时"),
                provider="openai_compatible",
                base_url_raw=base_url,
                model_raw=model_name,
                api_key=api_key,
                headers=cfg.get("headers"),
                timeout_raw=cfg.get("timeout_seconds"),
                enabled=True,
            )

    # 3. Optional explicit RWB_LLM_* environment profile (never guesses unconfigured cloud keys)
    env_base = (os.environ.get("RWB_LLM_BASE_URL") or "").strip()
    env_model = (os.environ.get("RWB_LLM_MODEL") or "").strip()
    if env_base and env_model:
        env_key = (os.environ.get("RWB_LLM_API_KEY") or "").strip()
        env_label = (os.environ.get("RWB_LLM_LABEL") or "RWB 环境变量模型").strip()
        _register(
            pid="env:rwb_llm",
            name=env_label,
            provider="openai_compatible",
            base_url_raw=env_base,
            model_raw=env_model,
            api_key=env_key,
            timeout_raw=os.environ.get("RWB_LLM_TIMEOUT_SEC"),
            enabled=True,
        )

    return profiles


def list_available_models(store: Any) -> list[dict[str, Any]]:
    """Return selectable model options for Workspace & Agent config UI."""
    options: list[dict[str, Any]] = [
        {
            "id": "auto",
            "label": "自动路由（优先已配置 RWB 模型，缺省本机 PIT）",
            "provider": "auto",
            "ready": True,
        },
        {
            "id": LOCAL_ENGINE_MODE,
            "label": f"{LOCAL_MODEL_LABEL}（0-Token 零幻觉）",
            "provider": "local",
            "ready": True,
        },
    ]
    for prof in _discover_profiles(store):
        options.append(
            {
                "id": prof.id,
                "label": prof.label,
                "provider": prof.provider,
                "ready": prof.ready,
            }
        )
    return options


def summarize_runtime_status(store: Any) -> dict[str, Any]:
    """Summarize RWB LLM runtime readiness statically without external probing."""
    profiles = _discover_profiles(store)
    ready_profiles = [p for p in profiles if p.ready]
    if ready_profiles:
        primary = ready_profiles[0]
        return {
            "llm_runtime_mode": LLM_ENGINE_MODE,
            "llm_model_label": primary.label,
            "ready_profile_count": len(ready_profiles),
            "configured_profile_count": len(profiles),
            "primary_profile_id": primary.id,
        }
    return {
        "llm_runtime_mode": LOCAL_ENGINE_MODE,
        "llm_model_label": LOCAL_MODEL_LABEL,
        "ready_profile_count": 0,
        "configured_profile_count": len(profiles),
        "primary_profile_id": "",
    }


def resolve_llm_profile(store: Any, model_id: str | None) -> tuple[RuntimeProfile | None, str]:
    """Resolve an active RuntimeProfile for `model_id`, or return `(None, reason)`."""
    clean_req = str(model_id or "auto").strip() or "auto"
    if clean_req == LOCAL_ENGINE_MODE:
        return None, "agent_configured_local_deterministic"

    profiles = _discover_profiles(store)
    if clean_req == "auto":
        ready_prof = next((p for p in profiles if p.ready), None)
        if ready_prof is not None:
            return ready_prof, ""
        return None, "no_ready_llm_profile_configured"

    matched = next((p for p in profiles if p.id == clean_req or p.model == clean_req), None)
    if matched is None:
        return None, f"requested_model_not_found:{clean_req}"
    if not matched.ready:
        return None, f"requested_model_not_ready:{matched.id}"
    return matched, ""


def _build_grounding_context(
    *,
    agent: dict[str, Any],
    skills: list[dict[str, Any]],
    symbol: str,
    f5_data: dict[str, Any] | None,
    pilots_summary: dict[str, dict[str, Any]],
    workdisk: dict[str, Any],
    task_context: dict[str, Any] | None,
) -> str:
    """Build compact, strictly truthful local PIT/WorkDisk/Pilot/F5 context for system prompt."""
    lines: list[str] = [
        f"你是「投研研究所」的 {agent['name']}（{agent['role_title']} · {agent['division']}）。",
    ]
    sys_prompt = str(agent.get("system_prompt") or "").strip()
    if sys_prompt:
        lines.append(f"[研究员专属投研指令]\n{sys_prompt}")
    elif agent.get("bio"):
        lines.append(f"[职责边界]\n{agent['bio']}")

    if skills:
        skill_lines = [
            f"- {sk.get('name', sk.get('id', ''))}（{sk.get('version', 'v1.0')}）："
            f"{str(sk.get('description') or '')[:180]}"
            for sk in skills[:8]
        ]
        lines.append("[已绑定投研 Skills]\n" + "\n".join(skill_lines))

    facts: list[str] = [
        (
            f"- WorkDisk Bronze 数据湖：{'已挂载' if workdisk.get('mounted') else '未挂载'}，"
            f"可用 Parquet 表 {workdisk.get('parquet_count', 0)} 张；"
            f"宽基 ETF 份额表 {'就绪' if workdisk.get('etf_shares_exists') else '缺失'}。"
        ),
    ]
    pb = pilots_summary.get("pilot_b_national_etf")
    if pb:
        facts.append(
            f"- Pilot B（国家队宽基 ETF 净申赎）：{pb.get('best_id', 'v3').upper()} "
            f"锁仓金库年化 {pb.get('best_vault_ann_pct')}%、较 BH 回撤改善 "
            f"{pb.get('dd_improve_vs_bh_pp')}pp、样本 {pb.get('rows_used')} 行、"
            f"裁决 {pb.get('verdict')}。"
        )
    pa = pilots_summary.get("pilot_a_dividend")
    if pa:
        facts.append(
            f"- Pilot A（中证红利 H00922）：V3 锁仓年化 {pa.get('best_vault_ann_pct')}% vs "
            f"BH {pa.get('bh_vault_ann_pct')}%、样本 {pa.get('rows_used')} 行、"
            f"裁决 {pa.get('verdict')}。"
        )
    if symbol:
        if isinstance(f5_data, dict):
            raw_summary = f5_data.get("summary")
            summary_block: dict[str, Any] = raw_summary if isinstance(raw_summary, dict) else {}
            facts.append(
                f"- 标的 {symbol} F5 白盒扫描：截止 {summary_block.get('as_of') or '最新'}，"
                f"收盘 {summary_block.get('latest_close')}，"
                f"结构 {summary_block.get('trend_regime') or summary_block.get('regime') or 'N/A'}，"
                f"PIT 评分 {summary_block.get('timing_score') or summary_block.get('pit_score') or 'N/A'}。"
            )
        else:
            facts.append(f"- 标的 {symbol}：本地 F5 日线快照未命中，严禁编造价格或技术点位。")

    lines.append("[本机真实 PIT / WorkDisk / 实证上下文]\n" + "\n".join(facts))

    if task_context:
        lines.append(
            "[当前派发工单上下文]\n"
            f"工单号：{task_context.get('code', '')} | 优先级：{task_context.get('priority', '')} | "
            f"标题：{task_context.get('title', '')}\n"
            f"描述：{str(task_context.get('description') or '')[:600]}"
        )

    lines.append(
        "[强制红线]\n"
        "1. 严格遵守 live_execution_enabled=0：仅输出只读投研分析与风控建议，绝不输出自动下单指令。\n"
        "2. 严禁编造未在上下文中出现的收益率、价格、净申赎金额或财务数字；数据缺失时明确指出。\n"
        "3. 输出结构化中文投研结论，直切重点、逻辑严谨。"
    )
    return "\n\n".join(lines)


def _call_openai_chat(
    profile: RuntimeProfile,
    messages: list[dict[str, str]],
) -> tuple[str, int]:
    """Call an OpenAI-compatible `/chat/completions` endpoint with strict <= 20s timeout."""
    endpoint = (
        profile.base_url
        if profile.base_url.endswith("/chat/completions")
        else f"{profile.base_url}/chat/completions"
    )
    headers = {"Content-Type": "application/json", **profile.headers}
    if profile.api_key and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {profile.api_key}"

    timeout_s = max(2.0, min(profile.timeout_seconds, MAX_LLM_TIMEOUT_SEC))
    payload = {
        "model": profile.model,
        "messages": messages,
        "temperature": 0.2,
    }
    with httpx.Client(timeout=timeout_s, trust_env=False) as client:
        resp = client.post(endpoint, json=payload, headers=headers)
    if not resp.is_success:
        raise RuntimeError(f"http_status_{resp.status_code}")

    data = resp.json()
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices:
        raise RuntimeError("empty_choices")
    msg = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("empty_message_content")

    usage = data.get("usage") if isinstance(data, dict) else None
    tokens_est = 0
    if isinstance(usage, dict) and isinstance(usage.get("total_tokens"), int):
        tokens_est = max(0, int(usage["total_tokens"]))
    if tokens_est <= 0:
        char_count = sum(len(m.get("content", "")) for m in messages) + len(content)
        tokens_est = max(1, char_count // 3)
    return _clean_output_text(content), tokens_est


def execute_agent_turn(
    *,
    store: Any,
    agent: dict[str, Any],
    skills: list[dict[str, Any]],
    prompt: str,
    history: list[dict[str, str]] | None,
    symbol: str,
    f5_data: dict[str, Any] | None,
    pilots_summary: dict[str, dict[str, Any]],
    workdisk: dict[str, Any],
    deterministic_fallback_fn: Callable[[], tuple[str, dict[str, Any]]],
    task_context: dict[str, Any] | None = None,
) -> BridgeExecutionResult:
    """Execute one agent research turn via RWB LLM profile or deterministic PIT fallback."""
    started_at = _now_iso()
    t0 = time.perf_counter()

    # Always prepare grounded deterministic metadata (drill_href, real metrics, fallback text)
    fallback_text, base_meta = deterministic_fallback_fn()
    meta = dict(base_meta) if isinstance(base_meta, dict) else {}

    profile, resolve_reason = resolve_llm_profile(store, agent.get("model_id"))
    if profile is not None:
        system_content = _build_grounding_context(
            agent=agent,
            skills=skills,
            symbol=symbol,
            f5_data=f5_data,
            pilots_summary=pilots_summary,
            workdisk=workdisk,
            task_context=task_context,
        )
        chat_messages: list[dict[str, str]] = [{"role": "system", "content": system_content}]
        for item in (history or [])[-6:]:
            role = str(item.get("role") or "").strip()
            text = str(item.get("content") or "").strip()
            if role in ("user", "assistant") and text:
                chat_messages.append({"role": role, "content": text[:2000]})
        chat_messages.append({"role": "user", "content": prompt[:4000]})

        try:
            llm_text, tokens_est = _call_openai_chat(profile, chat_messages)
            duration_ms = max(1, int((time.perf_counter() - t0) * 1000))
            finished_at = _now_iso()
            cost_cny = 0.0 if profile.is_local else round(tokens_est * 0.000012, 4)
            meta["engine_mode"] = LLM_ENGINE_MODE
            meta["model_label"] = profile.label
            meta["duration_ms"] = duration_ms
            meta["fallback_reason"] = ""
            log.info(
                "rsi_institute_llm_completed agent_id=%s profile_id=%s duration_ms=%d tokens=%d",
                agent.get("id"),
                profile.id,
                duration_ms,
                tokens_est,
            )
            return BridgeExecutionResult(
                content=llm_text,
                meta=meta,
                engine_mode=LLM_ENGINE_MODE,
                model_label=profile.label,
                duration_ms=duration_ms,
                tokens_est=tokens_est,
                cost_cny=cost_cny,
                fallback_reason="",
                started_at=started_at,
                finished_at=finished_at,
            )
        except Exception as exc:  # noqa: BLE001
            # Never leak API keys or raw URLs with credentials into logs or fallback_reason
            safe_reason = f"llm_call_failed:{type(exc).__name__}"
            if isinstance(exc, RuntimeError) and str(exc).startswith(
                ("http_status_", "empty_choices", "empty_message_content")
            ):
                safe_reason = f"llm_call_failed:{exc}"
            log.warning(
                "rsi_institute_llm_fallback agent_id=%s profile_id=%s reason=%s",
                agent.get("id"),
                profile.id,
                safe_reason,
            )
            resolve_reason = safe_reason

    duration_ms = max(1, int((time.perf_counter() - t0) * 1000))
    finished_at = _now_iso()
    meta["engine_mode"] = LOCAL_ENGINE_MODE
    meta["model_label"] = LOCAL_MODEL_LABEL
    meta["duration_ms"] = duration_ms
    meta["fallback_reason"] = resolve_reason
    return BridgeExecutionResult(
        content=fallback_text,
        meta=meta,
        engine_mode=LOCAL_ENGINE_MODE,
        model_label=LOCAL_MODEL_LABEL,
        duration_ms=duration_ms,
        tokens_est=0,
        cost_cny=0.0,
        fallback_reason=resolve_reason,
        started_at=started_at,
        finished_at=finished_at,
    )
