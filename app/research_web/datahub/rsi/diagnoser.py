"""Deterministic friction-event clustering & contract proposal synthesis for DataHub RSI."""

from __future__ import annotations

import hashlib
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from uuid import uuid4

from core.observability import get_logger

from ..contract_policy import BUSINESS_VALUE_ERROR_HINTS, TOOL_CONTRACT_POLICIES
from ..task_contracts import TASKS
from .models import RsiProposal, ToolFrictionEvent, now_iso, redact_text

log = get_logger(__name__)

_VALID_FIELD_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

# Deterministic known synonym map (unknown_field -> ordered candidate schema fields)
KNOWN_FIELD_SYNONYMS: dict[str, tuple[str, ...]] = {
    # Security / asset / index / fund identifiers
    "ticker": ("asset", "assets", "windcode", "code", "index"),
    "tickers": ("assets", "asset"),
    "stock_code": ("asset", "assets", "code", "windcode"),
    "stock_codes": ("assets", "asset"),
    "code": ("asset", "assets", "windcode", "index"),
    "codes": ("assets", "asset"),
    "secid": ("asset", "assets", "windcode", "code"),
    "sec_code": ("asset", "assets", "code"),
    "security": ("asset", "assets", "windcode"),
    "symbol": ("asset", "assets", "windcode", "code", "index"),
    "symbols": ("assets", "asset"),
    "asset_code": ("asset", "assets", "code"),
    "stock": ("asset", "assets", "code"),
    "index_code": ("index", "windcode", "asset"),
    "fund_code": ("code", "asset", "windcode"),
    "etf_code": ("code", "asset", "windcode"),
    # Date boundaries
    "from_date": ("start_date", "begin_date", "begin"),
    "start": ("start_date", "begin_date", "begin"),
    "date_from": ("start_date", "begin_date"),
    "since": ("start_date", "begin_date"),
    "to_date": ("end_date", "end"),
    "end": ("end_date", "end"),
    "date_to": ("end_date", "end"),
    "until": ("end_date", "end"),
    # Limits / pagination
    "top_k": ("limit", "count", "page_size"),
    "size": ("limit", "page_size", "count"),
    "max_results": ("limit", "count"),
    "max_items": ("limit", "count"),
    "num": ("limit", "count"),
    "n": ("limit", "count", "days"),
    # Search / keyword
    "keyword": ("query", "q"),
    "keywords": ("query", "q"),
    "search": ("query",),
    "term": ("query",),
    # Frequency / period
    "freq": ("frequency", "period"),
    "interval": ("frequency", "period"),
    "timeframe": ("frequency", "period"),
    # Adjustment
    "adj": ("adjustment",),
    "adjust": ("adjustment",),
    "fq": ("adjustment",),
}


def _fingerprint(tool_name: str, kind: str, key: str) -> str:
    raw = f"{tool_name}|{kind}|{key}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _static_alias_map(tool_name: str) -> dict[str, str]:
    policy = TOOL_CONTRACT_POLICIES.get(tool_name)
    if policy is None:
        return {}
    aliases = getattr(policy, "field_aliases", None)
    if aliases is None:
        aliases = getattr(policy, "alias_map", None)
    return dict(aliases or {})


def _static_drop_fields(tool_name: str) -> set[str]:
    policy = TOOL_CONTRACT_POLICIES.get(tool_name)
    if policy is None:
        return set()
    drops = getattr(policy, "strip_unknown_fields", None)
    if drops is None:
        drops = getattr(policy, "drop_fields", None)
    return set(drops or ())


def _schema_fields(tool_name: str) -> set[str]:
    spec = TASKS.get(tool_name)
    if spec is None:
        return set()
    return set(spec.schema.model_fields.keys()) - {"request_id"}


def _resolve_alias_target(
    bad_key: str,
    cluster_events: Sequence[ToolFrictionEvent],
    schema_fields: set[str],
) -> str | None:
    """Resolve an unknown key to a canonical schema field when evidence is unambiguous."""
    missing_counts: Counter[str] = Counter()
    for ev in cluster_events:
        for mf in ev.missing_fields:
            if mf in schema_fields:
                missing_counts[mf] += 1

    # Priority 1: Known synonym table
    lowered = bad_key.lower()
    candidates = KNOWN_FIELD_SYNONYMS.get(lowered, ())
    valid_synonym_targets = [c for c in candidates if c in schema_fields]
    if valid_synonym_targets:
        # Prefer a synonym candidate that also showed up as missing
        for target in valid_synonym_targets:
            if missing_counts.get(target, 0) > 0:
                return target
        return valid_synonym_targets[0]

    # Priority 2: Consistent 1-to-1 unknown_field <-> missing_field co-occurrence
    if missing_counts:
        top_missing, top_count = missing_counts.most_common(1)[0]
        single_unknown_matches = sum(
            1
            for ev in cluster_events
            if len(ev.unknown_fields) == 1
            and ev.unknown_fields[0] == bad_key
            and top_missing in ev.missing_fields
        )
        if top_count >= max(1, (len(cluster_events) + 1) // 2) and single_unknown_matches >= 1:
            return top_missing

    return None


def _build_instruction_note(
    tool_name: str,
    error_code: str,
    cluster_events: Sequence[ToolFrictionEvent],
) -> str:
    hint = BUSINESS_VALUE_ERROR_HINTS.get(error_code)
    if hint:
        note = f"{tool_name} ({error_code}): {hint}"
        return redact_text(note, max_len=158)

    missing_counter: Counter[str] = Counter()
    invalid_counter: Counter[str] = Counter()
    for ev in cluster_events:
        missing_counter.update(ev.missing_fields)
        invalid_counter.update(ev.invalid_fields)

    parts: list[str] = []
    if missing_counter:
        top_missing = ", ".join(k for k, _ in missing_counter.most_common(3))
        parts.append(f"必填字段 {top_missing}")
    if invalid_counter:
        top_invalid = ", ".join(k for k, _ in invalid_counter.most_common(3))
        parts.append(f"非法字段 {top_invalid}")
    if parts:
        note = f"{tool_name} ({error_code}): 高频契约校验失败，请核对{'、'.join(parts)}后再调用。"
    else:
        note = f"{tool_name} ({error_code}): 多次触发契约违约，请先确认 schema 参数约束与市场/周期组合。"
    return redact_text(note, max_len=158)


def _build_fallback_guidance(
    tool_name: str,
    error_code: str,
    *,
    is_empty: bool,
) -> str:
    if is_empty:
        text = (
            f"`{tool_name}` 多次返回空结果（{error_code}），请勿以相同参数重复重试；"
            "请核对标的后缀与日期区间，或改用备用 DataHub 工具/联网搜索补充。"
        )
    else:
        text = (
            f"`{tool_name}` 多次触发运行报错（{error_code}），请勿反复重试同一失败参数；"
            "请切换备用 DataHub 工具或结合联网搜索交叉验证并标注缺口。"
        )
    return redact_text(text, max_len=190)


def _build_route_recommendation(
    tool_name: str,
    market: str,
    provider: str,
    count: int,
) -> str:
    policy = TOOL_CONTRACT_POLICIES.get(tool_name)
    unsupported = policy is not None and market not in policy.supported_markets
    if unsupported:
        text = (
            f"工具 `{tool_name}` 在 {market} 市场（provider={provider}）累计失败/空结果 {count} 次，"
            "当前策略仅覆盖其他市场，建议排查跨市场路由或发起新数据源接入（Onboarding）。"
        )
    else:
        text = (
            f"工具 `{tool_name}` 在 {market} 市场（provider={provider}）累计失败/空结果 {count} 次，"
            "建议核查上游源健康度、路由优先级或评估接入备用数据源。"
        )
    return redact_text(text, max_len=240)


def diagnose_friction_events(
    events: Sequence[ToolFrictionEvent],
    *,
    min_occurrences: int = 2,
) -> list[RsiProposal]:
    """Deterministically cluster telemetry friction events into candidate RSI proposals."""
    threshold = max(1, int(min_occurrences))
    now = now_iso()
    proposals: list[RsiProposal] = []
    seen_fps: set[str] = set()

    # Track events explained by field-level alias/drop proposals so we avoid noisy duplicates
    field_covered_event_ids: set[str] = set()

    # 1. Group unknown fields on contract_violation events -> alias_mapping or drop_unknown_field
    unknown_clusters: dict[tuple[str, str], list[ToolFrictionEvent]] = defaultdict(list)
    for ev in events:
        if ev.outcome != "contract_violation" or ev.tool_name not in TASKS:
            continue
        for bad_key in ev.unknown_fields:
            clean_key = str(bad_key).strip()
            if clean_key:
                unknown_clusters[(ev.tool_name, clean_key)].append(ev)

    for (tool_name, bad_key), cluster in sorted(unknown_clusters.items()):
        if len(cluster) < threshold:
            continue
        if not _VALID_FIELD_NAME_RE.fullmatch(bad_key) or bad_key == "request_id":
            continue
        s_fields = _schema_fields(tool_name)
        if bad_key in s_fields:
            continue
        static_aliases = _static_alias_map(tool_name)
        static_drops = _static_drop_fields(tool_name)
        if bad_key in static_aliases or bad_key in static_drops:
            continue

        target_key = _resolve_alias_target(bad_key, cluster, s_fields)
        sample_ids = tuple(dict.fromkeys(ev.event_id for ev in cluster[-20:]))

        if target_key is not None:
            fp = _fingerprint(tool_name, "alias_mapping", f"{bad_key}->{target_key}")
            if fp in seen_fps:
                continue
            seen_fps.add(fp)
            field_covered_event_ids.update(ev.event_id for ev in cluster)
            proposals.append(
                RsiProposal(
                    proposal_id=f"rsi-{uuid4().hex[:12]}",
                    fingerprint=fp,
                    tool_name=tool_name,
                    kind="alias_mapping",
                    risk_level="low",
                    auto_eligible=True,
                    status="pending",
                    title=f"为 `{tool_name}` 映射参数别名 `{bad_key}` -> `{target_key}`",
                    summary=(
                        f"观测到 {len(cluster)} 次调用传入未知字段 `{bad_key}`，"
                        f"可安全归一化至规范字段 `{target_key}`。"
                    ),
                    patch={"from_field": bad_key, "to_field": target_key},
                    evidence_count=len(cluster),
                    sample_event_ids=sample_ids,
                    verification=None,
                    created_at=now,
                    updated_at=now,
                )
            )
        else:
            fp = _fingerprint(tool_name, "drop_unknown_field", bad_key)
            if fp in seen_fps:
                continue
            seen_fps.add(fp)
            field_covered_event_ids.update(ev.event_id for ev in cluster)
            proposals.append(
                RsiProposal(
                    proposal_id=f"rsi-{uuid4().hex[:12]}",
                    fingerprint=fp,
                    tool_name=tool_name,
                    kind="drop_unknown_field",
                    risk_level="medium",
                    auto_eligible=False,
                    status="pending",
                    title=f"为 `{tool_name}` 忽略多余未知字段 `{bad_key}`",
                    summary=(
                        f"观测到 {len(cluster)} 次调用携带无映射目标的未知字段 `{bad_key}`，"
                        "需人工确认是否为安全可丢弃的冗余参数。"
                    ),
                    patch={"field": bad_key},
                    evidence_count=len(cluster),
                    sample_event_ids=sample_ids,
                    verification=None,
                    created_at=now,
                    updated_at=now,
                )
            )

    # 2. Repeated contract_violation by (tool_name, error_code) -> instruction_note
    violation_clusters: dict[tuple[str, str], list[ToolFrictionEvent]] = defaultdict(list)
    for ev in events:
        if ev.outcome != "contract_violation" or ev.tool_name not in TASKS:
            continue
        err_code = str(ev.error_code or "").strip()
        if not err_code:
            continue
        # If event is generic invalid_tool_arguments purely explained by alias/drop, skip noise
        if (
            err_code == "invalid_tool_arguments"
            and ev.event_id in field_covered_event_ids
            and not ev.invalid_fields
            and not ev.missing_fields
        ):
            continue
        violation_clusters[(ev.tool_name, err_code)].append(ev)

    for (tool_name, err_code), cluster in sorted(violation_clusters.items()):
        if len(cluster) < threshold:
            continue
        policy = TOOL_CONTRACT_POLICIES.get(tool_name)
        static_note = getattr(policy, "instruction_note", "") if policy is not None else ""
        if static_note and err_code in static_note:
            continue
        fp = _fingerprint(tool_name, "instruction_note", err_code)
        if fp in seen_fps:
            continue
        seen_fps.add(fp)
        note = _build_instruction_note(tool_name, err_code, cluster)
        sample_ids = tuple(dict.fromkeys(ev.event_id for ev in cluster[-20:]))
        proposals.append(
            RsiProposal(
                proposal_id=f"rsi-{uuid4().hex[:12]}",
                fingerprint=fp,
                tool_name=tool_name,
                kind="instruction_note",
                risk_level="low",
                auto_eligible=True,
                status="pending",
                title=f"为 `{tool_name}` 增补 MCP 指令提示（{err_code}）",
                summary=(
                    f"观测到 {len(cluster)} 次 `{err_code}` 契约违约，"
                    "建议在 MCP initialize 指令中追加精简纠偏说明。"
                ),
                patch={"error_code": err_code, "note": note},
                evidence_count=len(cluster),
                sample_event_ids=sample_ids,
                verification=None,
                created_at=now,
                updated_at=now,
            )
        )

    # 3. Repeated runtime_error / empty_result with recurring error_code -> fallback_guidance
    runtime_clusters: dict[tuple[str, str], list[ToolFrictionEvent]] = defaultdict(list)
    for ev in events:
        if ev.outcome not in {"runtime_error", "empty_result"} or ev.tool_name not in TASKS:
            continue
        err_code = str(ev.error_code or "").strip()
        if not err_code and ev.outcome == "empty_result":
            err_code = "empty_result"
        if not err_code:
            continue
        runtime_clusters[(ev.tool_name, err_code)].append(ev)

    for (tool_name, err_code), cluster in sorted(runtime_clusters.items()):
        if len(cluster) < threshold:
            continue
        fp = _fingerprint(tool_name, "fallback_guidance", err_code)
        if fp in seen_fps:
            continue
        seen_fps.add(fp)
        is_empty = all(ev.outcome == "empty_result" for ev in cluster)
        guidance = _build_fallback_guidance(tool_name, err_code, is_empty=is_empty)
        sample_ids = tuple(dict.fromkeys(ev.event_id for ev in cluster[-20:]))
        proposals.append(
            RsiProposal(
                proposal_id=f"rsi-{uuid4().hex[:12]}",
                fingerprint=fp,
                tool_name=tool_name,
                kind="fallback_guidance",
                risk_level="low",
                auto_eligible=True,
                status="pending",
                title=f"为 `{tool_name}` 新增降级回退提示（{err_code}）",
                summary=(
                    f"观测到 {len(cluster)} 次 `{err_code}` 失败/空结果，"
                    "新增非重试降级提示以减少无效重试。"
                ),
                patch={"error_code": err_code, "guidance": guidance},
                evidence_count=len(cluster),
                sample_event_ids=sample_ids,
                verification=None,
                created_at=now,
                updated_at=now,
            )
        )

    # 4. Repeated runtime_error / empty_result on (tool_name, market_hint) -> source_route_hint
    route_clusters: dict[tuple[str, str], list[ToolFrictionEvent]] = defaultdict(list)
    for ev in events:
        if ev.outcome not in {"runtime_error", "empty_result"} or ev.tool_name not in TASKS:
            continue
        market = str(ev.market_hint or "").strip().upper()
        if not market or market == "UNKNOWN":
            continue
        route_clusters[(ev.tool_name, market)].append(ev)

    for (tool_name, market), cluster in sorted(route_clusters.items()):
        if len(cluster) < threshold:
            continue
        provider_counts = Counter(
            str(ev.provider or "").strip() for ev in cluster if str(ev.provider or "").strip()
        )
        provider = provider_counts.most_common(1)[0][0] if provider_counts else "unknown"
        fp = _fingerprint(tool_name, "source_route_hint", f"{market}|{provider}")
        if fp in seen_fps:
            continue
        seen_fps.add(fp)
        recommendation = _build_route_recommendation(tool_name, market, provider, len(cluster))
        sample_ids = tuple(dict.fromkeys(ev.event_id for ev in cluster[-20:]))
        proposals.append(
            RsiProposal(
                proposal_id=f"rsi-{uuid4().hex[:12]}",
                fingerprint=fp,
                tool_name=tool_name,
                kind="source_route_hint",
                risk_level="high",
                auto_eligible=False,
                status="pending",
                title=f"排查 `{tool_name}` 在 {market} 市场的数据源路由（{provider}）",
                summary=(
                    f"观测到 {len(cluster)} 次 {market} 市场调用失败/空结果（provider={provider}），"
                    "高风险路由/接入建议仅限人工审批审查，永不自动生效。"
                ),
                patch={
                    "market_hint": market,
                    "provider": provider,
                    "recommendation": recommendation,
                },
                evidence_count=len(cluster),
                sample_event_ids=sample_ids,
                verification=None,
                created_at=now,
                updated_at=now,
            )
        )

    log.debug(
        "datahub_rsi_diagnose_completed",
        events_scanned=len(events),
        proposals_generated=len(proposals),
        min_occurrences=threshold,
    )
    return proposals


__all__ = ["KNOWN_FIELD_SYNONYMS", "diagnose_friction_events"]
