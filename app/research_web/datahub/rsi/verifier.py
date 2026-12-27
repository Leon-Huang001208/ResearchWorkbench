"""Sandbox replay verification for DataHub Tool-Contract RSI proposals."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from core.observability import get_logger

from ..contract_policy import (
    TOOL_CONTRACT_POLICIES,
    ContractViolationError,
    prepare_business_tool_arguments,
    validate_business_tool_arguments,
)
from ..task_contracts import TASKS
from .models import (
    RsiOverlaySnapshot,
    RsiProposal,
    RsiVerificationReport,
    ToolFrictionEvent,
    contains_secret,
    now_iso,
)

log = get_logger(__name__)

MAX_TEXT_PATCH_LEN = 240
MAX_REPLAY_SAMPLES = 20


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


def _make_check(name: str, passed: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "passed": bool(passed), "detail": detail}


def _verify_alias_mapping(
    proposal: RsiProposal,
    sample_events: Sequence[ToolFrictionEvent],
    schema_fields: set[str],
    snapshot: RsiOverlaySnapshot,
) -> tuple[list[dict[str, Any]], int, int]:
    checks: list[dict[str, Any]] = []
    tool_name = proposal.tool_name
    from_field = str(proposal.patch.get("from_field") or "").strip()
    to_field = str(proposal.patch.get("to_field") or "").strip()

    fields_valid = bool(
        from_field
        and to_field
        and from_field != to_field
        and from_field != "request_id"
        and to_field != "request_id"
    )
    checks.append(
        _make_check(
            "patch_fields_valid",
            fields_valid,
            f"from_field={from_field!r}, to_field={to_field!r}",
        )
    )

    target_in_schema = to_field in schema_fields
    checks.append(
        _make_check(
            "target_in_schema",
            target_in_schema,
            f"`{to_field}` in `{tool_name}` schema={target_in_schema}",
        )
    )

    no_canonical_collision = from_field not in schema_fields
    checks.append(
        _make_check(
            "no_canonical_collision",
            no_canonical_collision,
            f"`{from_field}` is not a canonical schema field={no_canonical_collision}",
        )
    )

    static_aliases = _static_alias_map(tool_name)
    static_drops = _static_drop_fields(tool_name)
    no_static_conflict = from_field not in static_aliases and from_field not in static_drops
    checks.append(
        _make_check(
            "no_static_conflict",
            no_static_conflict,
            f"`{from_field}` does not conflict with static policy={no_static_conflict}",
        )
    )

    existing_aliases = snapshot.alias_maps.get(tool_name, {})
    existing_drops = set(snapshot.drop_fields.get(tool_name, ()))
    no_overlay_conflict = from_field not in existing_aliases and from_field not in existing_drops
    checks.append(
        _make_check(
            "no_overlay_conflict",
            no_overlay_conflict,
            f"`{from_field}` does not conflict with active overlays={no_overlay_conflict}",
        )
    )

    if not all(c["passed"] for c in checks):
        return checks, 0, 0

    candidates = [
        ev
        for ev in sample_events
        if ev.tool_name == tool_name
        and isinstance(ev.sample_args, dict)
        and from_field in ev.sample_args
    ][:MAX_REPLAY_SAMPLES]

    replayed = len(candidates)
    passed = 0
    for idx, ev in enumerate(candidates):
        patched_args = dict(ev.sample_args)
        raw_val = patched_args.pop(from_field, None)
        if to_field not in patched_args or patched_args.get(to_field) in (None, "", []):
            patched_args[to_field] = raw_val
        try:
            prepared, _ = prepare_business_tool_arguments(tool_name, patched_args)
            validate_business_tool_arguments(tool_name, prepared, call_id=f"rsi-v-{idx}")
            passed += 1
        except ContractViolationError as exc:
            if from_field not in exc.unknown_fields and to_field not in exc.missing_fields:
                passed += 1
        except (
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
        ) as exc:  # pragma: no cover - defensive guard
            log.warning(
                "datahub_rsi_verify_alias_replay_error",
                tool_name=tool_name,
                error_type=type(exc).__name__,
            )

    replay_ok = replayed > 0 and passed == replayed
    checks.append(
        _make_check(
            "sandbox_replay",
            replay_ok,
            (
                f"replayed {passed}/{replayed} samples cleanly"
                if replayed > 0
                else "no replayable sample_args containing source alias"
            ),
        )
    )
    return checks, replayed, passed


def _verify_drop_unknown_field(
    proposal: RsiProposal,
    sample_events: Sequence[ToolFrictionEvent],
    schema_fields: set[str],
    snapshot: RsiOverlaySnapshot,
) -> tuple[list[dict[str, Any]], int, int]:
    checks: list[dict[str, Any]] = []
    tool_name = proposal.tool_name
    bad_field = str(proposal.patch.get("field") or "").strip()

    field_valid = bool(bad_field and bad_field != "request_id")
    checks.append(_make_check("patch_fields_valid", field_valid, f"field={bad_field!r}"))

    no_canonical_collision = bad_field not in schema_fields
    checks.append(
        _make_check(
            "no_canonical_collision",
            no_canonical_collision,
            f"`{bad_field}` is not a canonical schema field={no_canonical_collision}",
        )
    )

    static_aliases = _static_alias_map(tool_name)
    static_drops = _static_drop_fields(tool_name)
    no_static_conflict = bad_field not in static_aliases and bad_field not in static_drops
    checks.append(
        _make_check(
            "no_static_conflict",
            no_static_conflict,
            f"`{bad_field}` does not conflict with static policy={no_static_conflict}",
        )
    )

    existing_aliases = snapshot.alias_maps.get(tool_name, {})
    existing_drops = set(snapshot.drop_fields.get(tool_name, ()))
    no_overlay_conflict = bad_field not in existing_aliases and bad_field not in existing_drops
    checks.append(
        _make_check(
            "no_overlay_conflict",
            no_overlay_conflict,
            f"`{bad_field}` does not conflict with active overlays={no_overlay_conflict}",
        )
    )

    if not all(c["passed"] for c in checks):
        return checks, 0, 0

    candidates = [
        ev
        for ev in sample_events
        if ev.tool_name == tool_name
        and isinstance(ev.sample_args, dict)
        and bad_field in ev.sample_args
    ][:MAX_REPLAY_SAMPLES]

    replayed = len(candidates)
    passed = 0
    for idx, ev in enumerate(candidates):
        patched_args = dict(ev.sample_args)
        patched_args.pop(bad_field, None)
        try:
            prepared, _ = prepare_business_tool_arguments(tool_name, patched_args)
            validate_business_tool_arguments(tool_name, prepared, call_id=f"rsi-d-{idx}")
            passed += 1
        except ContractViolationError as exc:
            if bad_field not in exc.unknown_fields:
                passed += 1
        except (
            ValueError,
            TypeError,
            KeyError,
            RuntimeError,
        ) as exc:  # pragma: no cover - defensive guard
            log.warning(
                "datahub_rsi_verify_drop_replay_error",
                tool_name=tool_name,
                error_type=type(exc).__name__,
            )

    replay_ok = replayed > 0 and passed == replayed
    checks.append(
        _make_check(
            "sandbox_replay",
            replay_ok,
            (
                f"replayed {passed}/{replayed} samples cleanly"
                if replayed > 0
                else "no replayable sample_args containing unknown field"
            ),
        )
    )
    return checks, replayed, passed


def _verify_instruction_note(
    proposal: RsiProposal,
    sample_events: Sequence[ToolFrictionEvent],
    snapshot: RsiOverlaySnapshot,
) -> tuple[list[dict[str, Any]], int, int]:
    checks: list[dict[str, Any]] = []
    tool_name = proposal.tool_name
    err_code = str(proposal.patch.get("error_code") or "").strip()
    note = str(proposal.patch.get("note") or "").strip()

    non_empty = bool(err_code and note)
    checks.append(_make_check("non_empty", non_empty, f"error_code={err_code!r}, len={len(note)}"))

    len_ok = len(note) <= MAX_TEXT_PATCH_LEN
    checks.append(_make_check("length_bounded", len_ok, f"len={len(note)} <= {MAX_TEXT_PATCH_LEN}"))

    secret_free = not contains_secret(note)
    checks.append(_make_check("secret_free", secret_free, f"secret_free={secret_free}"))

    existing_notes = {n.strip().lower() for n in snapshot.instruction_notes.get(tool_name, ())}
    policy = TOOL_CONTRACT_POLICIES.get(tool_name)
    static_note = str(getattr(policy, "instruction_note", "") or "").strip().lower()
    dedup_ok = note.lower() not in existing_notes and (
        not static_note or note.lower() != static_note
    )
    checks.append(_make_check("deduplicated", dedup_ok, f"deduplicated={dedup_ok}"))

    matched = sum(1 for ev in sample_events if ev.tool_name == tool_name)
    all_ok = all(c["passed"] for c in checks)
    return checks, matched, matched if all_ok else 0


def _verify_fallback_guidance(
    proposal: RsiProposal,
    sample_events: Sequence[ToolFrictionEvent],
    snapshot: RsiOverlaySnapshot,
) -> tuple[list[dict[str, Any]], int, int]:
    checks: list[dict[str, Any]] = []
    tool_name = proposal.tool_name
    err_code = str(proposal.patch.get("error_code") or "").strip()
    guidance = str(proposal.patch.get("guidance") or "").strip()

    non_empty = bool(err_code and guidance)
    checks.append(
        _make_check("non_empty", non_empty, f"error_code={err_code!r}, len={len(guidance)}")
    )

    len_ok = len(guidance) <= MAX_TEXT_PATCH_LEN
    checks.append(
        _make_check("length_bounded", len_ok, f"len={len(guidance)} <= {MAX_TEXT_PATCH_LEN}")
    )

    secret_free = not contains_secret(guidance)
    checks.append(_make_check("secret_free", secret_free, f"secret_free={secret_free}"))

    existing_hint = snapshot.fallback_hints.get((tool_name, err_code))
    dedup_ok = existing_hint is None or existing_hint.strip().lower() != guidance.lower()
    checks.append(_make_check("deduplicated", dedup_ok, f"deduplicated={dedup_ok}"))

    matched = sum(1 for ev in sample_events if ev.tool_name == tool_name)
    all_ok = all(c["passed"] for c in checks)
    return checks, matched, matched if all_ok else 0


def _verify_source_route_hint(
    proposal: RsiProposal,
    sample_events: Sequence[ToolFrictionEvent],
) -> tuple[list[dict[str, Any]], int, int]:
    checks: list[dict[str, Any]] = []
    tool_name = proposal.tool_name
    market = str(proposal.patch.get("market_hint") or "").strip().upper()
    recommendation = str(proposal.patch.get("recommendation") or "").strip()

    valid_market = bool(market and market != "UNKNOWN")
    checks.append(_make_check("valid_market_hint", valid_market, f"market_hint={market!r}"))

    rec_ok = (
        bool(recommendation) and len(recommendation) <= 300 and not contains_secret(recommendation)
    )
    checks.append(
        _make_check(
            "valid_recommendation", rec_ok, f"len={len(recommendation)}, secret_free={rec_ok}"
        )
    )

    matched = sum(
        1
        for ev in sample_events
        if ev.tool_name == tool_name and str(ev.market_hint or "").strip().upper() == market
    )
    has_evidence = matched >= 1 or proposal.evidence_count >= 1
    checks.append(
        _make_check(
            "market_evidence_present",
            has_evidence,
            f"matched_events={matched}, evidence_count={proposal.evidence_count}",
        )
    )

    all_ok = all(c["passed"] for c in checks)
    return checks, matched, matched if all_ok else 0


def verify_proposal(
    proposal: RsiProposal,
    sample_events: Sequence[ToolFrictionEvent],
    active_snapshot: RsiOverlaySnapshot | None = None,
) -> RsiVerificationReport:
    """Verify a candidate RSI proposal in a read-only sandbox before activation or review."""
    checked_at = now_iso()
    snapshot = active_snapshot if active_snapshot is not None else RsiOverlaySnapshot.empty()
    checks: list[dict[str, Any]] = []

    task_spec = TASKS.get(proposal.tool_name)
    tool_exists = task_spec is not None
    checks.append(
        _make_check(
            "tool_exists",
            tool_exists,
            f"`{proposal.tool_name}` registered in TASKS={tool_exists}",
        )
    )
    if not tool_exists or task_spec is None:
        return RsiVerificationReport(
            passed=False,
            checked_at=checked_at,
            checks=tuple(checks),
            replayed_samples=0,
            passed_samples=0,
            summary=f"沙箱验证失败：工具 `{proposal.tool_name}` 未注册。",
        )

    schema_fields = set(task_spec.schema.model_fields.keys()) - {"request_id"}

    if proposal.kind == "alias_mapping":
        kind_checks, replayed, passed_n = _verify_alias_mapping(
            proposal, sample_events, schema_fields, snapshot
        )
    elif proposal.kind == "drop_unknown_field":
        kind_checks, replayed, passed_n = _verify_drop_unknown_field(
            proposal, sample_events, schema_fields, snapshot
        )
    elif proposal.kind == "instruction_note":
        kind_checks, replayed, passed_n = _verify_instruction_note(
            proposal, sample_events, snapshot
        )
    elif proposal.kind == "fallback_guidance":
        kind_checks, replayed, passed_n = _verify_fallback_guidance(
            proposal, sample_events, snapshot
        )
    elif proposal.kind == "source_route_hint":
        kind_checks, replayed, passed_n = _verify_source_route_hint(proposal, sample_events)
    else:
        kind_checks = [_make_check("supported_kind", False, f"unsupported kind: {proposal.kind}")]
        replayed = 0
        passed_n = 0

    checks.extend(kind_checks)
    all_passed = all(c["passed"] for c in checks)

    if all_passed:
        if proposal.kind == "source_route_hint":
            summary = f"路由建议证据校验通过（待人工审批，命中 {max(replayed, proposal.evidence_count)} 条样本）。"
        else:
            summary = f"沙箱验证通过：回放 {passed_n}/{replayed} 条样本。"
    else:
        failed_names = ", ".join(c["name"] for c in checks if not c["passed"])
        summary = f"沙箱验证未通过（失败项：{failed_names}）。"

    return RsiVerificationReport(
        passed=all_passed,
        checked_at=checked_at,
        checks=tuple(checks),
        replayed_samples=replayed,
        passed_samples=passed_n,
        summary=summary,
    )


__all__ = ["verify_proposal"]
