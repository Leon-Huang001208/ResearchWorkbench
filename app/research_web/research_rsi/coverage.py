"""Freeze evidence-derived month-end decisions and retain every missing period."""

import re
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from functools import partial

from core.observability import get_logger

from ..datahub.monthly_facts import ReadCancelled
from ..store import StoreError
from .data_adapter import month_end

log = get_logger(__name__)
_TIMES = ("available_at", "ingested_at", "known_at", "ready_at", "visible_at")
_META_KEYS = (
    "source_id",
    "scope_key",
    "dataset_key",
    "available_frequency",
    "market",
    "provenance_mode",
    "vintage_grade",
    "source_origin",
    "observed_trading_date",
    "recorded_at",
    "post_hoc_export_unverified",
    "post_hoc_acknowledged",
    "acknowledgement_reason",
)


def _instant(raw: str) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.utcoffset() is None:
        raise ValueError("unknown_time")
    return value.astimezone(UTC)


def _window(rule):
    if not isinstance(rule, dict):
        return []
    fields, count, end = (rule.get(key) for key in ("fields", "months", "end_month"))
    if (
        rule.get("frequency") != "monthly"
        or rule.get("decision") != "month_end_utc"
        or type(count) is not int
        or not 1 <= count <= 240
        or not isinstance(fields, list)
        or not 1 <= len(fields) <= 8
        or len(fields) * count > 480
        or any(
            not isinstance(f, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", f) for f in fields
        )
        or len(set(fields)) != len(fields)
        or not isinstance(end, str)
        or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", end)
    ):
        return []
    last = int(end[:4]) * 12 + int(end[-2:]) - 1
    if last - count + 1 < 12:
        return []
    periods = [f"{i // 12:04d}-{i % 12 + 1:02d}" for i in range(last - count + 1, last + 1)]
    if rule.get("start_month", periods[0]) != periods[0]:
        return []
    return periods


def _sample(case, field, period, cutoff):
    # One fixed, fully synthetic A04/A05 series. A late revision and an undated
    # observation go through the same time checks as authorized observations.
    index = (cutoff.year - 2020) * 12 + cutoff.month - 1
    observed = cutoff - timedelta(hours=1)
    if case == "partial":
        if index < (17 if field == "pb" else 2):
            return {"status": "pending", "reason": "incomplete_period"}
        if field == "pb" and index == 17:
            observed = cutoff + timedelta(days=1)
        if field == "volatility" and index == 2:
            observed = None
    version = f"sample-{case}-{field}-{period}"
    # 47 earlier observations strictly below the last, 12 strictly above it.
    pb = 1 + (48 if index == 59 else index + 1 + (index >= 47)) / 100
    return {
        "status": "ready",
        "reason": "sample",
        "value": pb if field == "pb" else 0.1,
        "version": version,
        "evidence_refs": [version],
        **{k: observed.isoformat() if observed else None for k in _TIMES},
    }


def _validate(raw, period, cutoff, market, *, audit_cutoff=None, require_realtime=False):
    if not isinstance(raw, dict):
        return {"status": "blocked", "reason": "missing_evidence"}
    point = {k: raw[k] for k in _META_KEYS if k in raw}
    if raw.get("status") != "ready":
        status = "pending" if raw.get("status") == "pending" else "blocked"
        return {**point, "status": status, "reason": raw.get("reason") or "missing_evidence"}
    if raw.get("period", period) != period or ("market" in raw and raw["market"] != market):
        return {**point, "status": "blocked", "reason": "identity_mismatch"}
    provenance_mode = raw.get("provenance_mode", "realtime_captured")
    if provenance_mode not in ("realtime_captured", "historical_vintage"):
        return {**point, "status": "blocked", "reason": "invalid_provenance_mode"}
    if require_realtime and provenance_mode != "realtime_captured":
        return {**point, "status": "blocked", "reason": "realtime_capture_required"}
    try:
        times = [_instant(raw[k]) for k in _TIMES]
    except (KeyError, TypeError, ValueError, OverflowError):
        return {**point, "status": "blocked", "reason": "unknown_time"}

    if provenance_mode == "historical_vintage":
        available_at, ingested_at, known_at, ready_at, visible_at = times
        try:
            recorded_at = _instant(raw["recorded_at"])
            obs_date = date.fromisoformat(raw["observed_trading_date"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return {**point, "status": "blocked", "reason": "unknown_time"}
        period_end = month_end(period)
        if (
            obs_date > period_end
            or obs_date.year != period_end.year
            or obs_date.month != period_end.month
        ):
            return {**point, "status": "blocked", "reason": "observed_date_out_of_period"}
        if available_at > cutoff or visible_at > cutoff:
            return {**point, "status": "blocked", "reason": "after_cutoff"}
        if (
            visible_at != available_at
            or available_at.date() < obs_date
            or not (available_at <= ingested_at <= known_at <= ready_at <= recorded_at)
        ):
            return {**point, "status": "blocked", "reason": "inconsistent_time"}
        if audit_cutoff is not None and recorded_at > audit_cutoff:
            return {**point, "status": "blocked", "reason": "after_project_cutoff"}
        if (
            raw.get("post_hoc_export_unverified") is True
            and raw.get("post_hoc_acknowledged") is not True
        ):
            return {**point, "status": "blocked", "reason": "post_hoc_export_unverified"}
    else:
        if max(times) > cutoff:
            return {**point, "status": "blocked", "reason": "after_cutoff"}
        if times != sorted(times):
            return {**point, "status": "blocked", "reason": "inconsistent_time"}

    value, refs, version = raw.get("value"), raw.get("evidence_refs"), raw.get("version")
    if (
        type(value) not in (int, float)
        or not -1e308 < value < 1e308
        or not isinstance(version, str)
        or not version.strip()
        or not isinstance(refs, (list, tuple))
        or not refs
        or any(not isinstance(ref, str) or not ref.strip() for ref in refs)
    ):
        return {**point, "status": "blocked", "reason": "missing_evidence"}
    return {**raw, "evidence_refs": list(refs)}


def _check(
    field,
    periods,
    frozen,
    case,
    read,
    market,
    *,
    audit_cutoff=None,
    realtime_after=None,
):
    points = []
    for period in periods:
        cutoff = datetime.combine(month_end(period), time.max, UTC)
        require_realtime = bool(not case and realtime_after is not None and period > realtime_after)
        if cutoff > frozen:
            raw = {"status": "blocked", "reason": "after_project_cutoff"}
        elif case:
            raw = _sample(case, field, period, cutoff)
        elif read is None:
            raw = {"status": "blocked", "reason": "missing_binding"}
        else:
            try:
                raw = read(field, period, cutoff)
            except (StoreError, ReadCancelled):
                raise
            except Exception:  # noqa: BLE001 - keep the gap without disclosing reader errors.
                log.warning("rsi_readiness_unavailable")
                raw = {"status": "blocked", "reason": "reader_failed"}
        if (
            not case
            and isinstance(raw, dict)
            and raw.get("status") == "ready"
            and (not market or raw.get("market") != market)
        ):
            raw = {"status": "blocked", "reason": "identity_mismatch"}
        point = _validate(
            raw,
            period,
            cutoff,
            market,
            audit_cutoff=audit_cutoff,
            require_realtime=require_realtime,
        )
        points.append({**point, "period": period, "cutoff": cutoff.isoformat()})
    available = sum(point["status"] == "ready" for point in points)
    reasons = Counter(p["reason"] for p in points if p["status"] != "ready")
    frequencies = sorted({p["available_frequency"] for p in points if "available_frequency" in p})
    return {
        "available_frequencies": frequencies,
        "missing_reasons": dict(reasons),
        "field": field,
        "expected": len(periods),
        "available": available,
        "missing": len(periods) - available,
        "points": points,
    }


def apply(action: str, payload: dict, context: dict) -> dict:
    sample = context["mode"] == "sample"
    allowed = {"extract_id", "fields", "end_month", "months"}
    allowed.add("sample_case" if sample else "target_market")
    if action != "check_data" or set(payload) - allowed or not payload.get("extract_id"):
        raise StoreError("请使用原文登记的数据窗口", "invalid_coverage", 422)
    latest = next(
        (
            r
            for r in reversed(context["records"])
            if r["action"] in ("extract", "verify") and r["mode"] == context["mode"]
        ),
        None,
    )
    if not latest or latest["id"] != payload["extract_id"]:
        raise StoreError("请使用最新的原文核验记录", "stale_evidence", 409)
    evidence = latest["result"]
    draft = context["draft"]
    if any(evidence.get(k) != draft["source"][k] for k in ("source_id", "version")):
        raise StoreError("原文版本已变化，请重新核验", "source_changed", 409)
    rule = evidence.get("data_rule")
    periods = _window(rule)
    if (
        latest["action"] != "verify"
        or evidence.get("status") != "complete"
        or not evidence.get("items")
        or any(
            (item.get("verification") or {}).get("decision") != "confirmed"
            for item in evidence["items"]
        )
        or not periods
    ):
        return {
            "status": "blocked",
            "fields": [],
            "gaps": [
                {
                    "completed": "已定位原文清单",
                    "blocked": "原文未核实或字段、窗口、决策时点不明确，或超出可核验范围",
                    "impact": "无法按原文确定历史输入",
                    "resume": "核实原文月末 UTC 规则、字段和窗口（最多 8 字段、240 月、480 点）",
                }
            ],
        }
    if type(payload.get("months")) is not int or any(
        payload.get(k) != rule[k] for k in ("fields", "months", "end_month")
    ):
        raise StoreError("不允许改动字段、缩短窗口或调整截止期", "coverage_mismatch", 422)
    original = rule.get("market")
    target = payload.get("target_market")
    if "target_market" in payload and (
        not original
        or not isinstance(target, str)
        or not re.fullmatch(r"[A-Z0-9.]{1,32}", target)
        or target == original
    ):
        raise StoreError("请指定与原文不同的迁移目标市场", "invalid_target_market", 422)
    case = None
    if sample:
        case = payload.get("sample_case", "partial")
        if (
            case not in ("complete", "partial")
            or draft["source"]["source_id"] != "rsi-sample"
            or draft["source"]["version"] != "1"
            or periods[-1] != "2024-12"
            or len(periods) != 60
            or rule["fields"] != ["pb", "volatility"]
        ):
            raise StoreError("样例与原文版本不符", "invalid_sample", 422)
    raw = draft["as_of"]
    as_of = (
        datetime.combine(date.fromisoformat(raw), time.max, UTC)
        if len(raw) == 10
        else _instant(raw)
    )
    now_utc = _instant(context["now"])
    frozen = min(as_of, now_utc)
    return _collect(
        context, latest["id"], rule, periods, frozen, case, target, audit_cutoff=now_utc
    )


def _collect(
    context,
    extract_id,
    rule,
    periods,
    frozen,
    case,
    target,
    *,
    audit_cutoff=None,
    realtime_after=None,
):
    original = rule.get("market")
    read = context.get("readiness")
    if target and read is not None:
        read = partial(read, target_market=target)
    fields = [
        _check(
            field,
            periods,
            frozen,
            case,
            read,
            target or original,
            audit_cutoff=audit_cutoff,
            realtime_after=realtime_after,
        )
        for field in rule["fields"]
    ]
    gaps = []
    for row in fields:
        if row["missing"]:
            detail = "逐期原因见明细"
            reasons = row["missing_reasons"]
            if "frequency_mismatch" in reasons:
                detail = f"DataHub 当前绑定频率为 {', '.join(row['available_frequencies'])}，需月频"
            elif "missing_target_binding" in reasons:
                detail = f"DataHub 未绑定迁移目标 {target} 的月度数据"
            elif "identity_mismatch" in reasons:
                detail = f"DataHub 事实与核验标的 {target or original or '未明确'} 或期间不符"
            elif "missing_binding" in reasons:
                detail = "DataHub 未绑定该月度字段"
            elif "access_denied" in reasons:
                detail = "无法核实 DataHub 读取权限"
            elif "post_hoc_export_unverified" in reasons:
                detail = (
                    "历史事后导出数据未经原始时点核验（post_hoc_export_unverified），"
                    "默认阻断，须显式确认修订风险或补齐权威历史版本"
                )
            elif "realtime_capture_required" in reasons:
                detail = (
                    "前向模拟观察期仅接受实时采集（realtime_captured）数据，"
                    "拒绝历史回填或事后导出"
                )
            elif "after_project_cutoff" in reasons:
                detail = "决策期晚于冻结时点"
            gaps.append(
                {
                    "completed": f"{row['field']} 已核实 {row['available']}/{row['expected']} 期",
                    "blocked": f"缺 {row['missing']} 期，{detail}",
                    "impact": "保留原窗口，暂停依赖该字段的复算",
                    "resume": "补齐同口径月度事实和当期可见凭据，另存新核验记录",
                }
            )
    status = (
        "complete" if not gaps else "partial" if any(f["available"] for f in fields) else "blocked"
    )
    log.info("rsi_coverage_checked", status=status)
    return {
        "status": status,
        "gaps": gaps,
        "fields": fields,
        "data_rule": rule,
        "target_market": target,
        "input_market": target or original,
        "as_of": frozen.isoformat(),
        "start_month": periods[0],
        "end_month": periods[-1],
        "extract_id": extract_id,
        **({"sample_case": case} if case else {}),
    }


def simulation_window(context: dict, coverage: dict, period: str) -> dict:
    """Re-read a rolling decision window without moving the approved research snapshot."""
    rule = coverage.get("data_rule")
    original = _window(rule)
    case = coverage.get("sample_case")
    target = coverage.get("target_market")
    if (
        not isinstance(rule, dict)
        or not original
        or coverage.get("status") != "complete"
        or coverage.get("end_month") != original[-1]
        or coverage.get("start_month") != original[0]
        or not coverage.get("input_market")
        or coverage["input_market"] != (target or rule.get("market"))
        or context["mode"] != ("sample" if case else "real")
        or (case and (case != "complete" or target))
        or [row["field"] for row in coverage["fields"]] != rule["fields"]
    ):
        raise StoreError("模拟需完整且同模式的获批窗口", "invalid_simulation_window", 409)
    # The approved rule stays intact. Only the rolling observation dates move.
    rolling = {**rule, "end_month": period}
    rolling.pop("start_month", None)
    periods = _window(rolling)
    if not periods or period < original[-1]:
        raise StoreError("模拟决策期不能早于获批窗口", "invalid_simulation_period", 409)
    cutoff = datetime.combine(month_end(period), time.max, UTC)
    now_utc = _instant(context["now"])
    if cutoff >= now_utc:
        raise StoreError("模拟决策月尚未结束", "future_simulation_period", 409)
    # Forward M6 periods (strictly after approved end_month) MUST satisfy
    # realtime_captured (ingested_at <= cutoff) and can never accept post-hoc exports.
    snapshot = _collect(
        context,
        coverage["extract_id"],
        rule,
        periods,
        cutoff,
        case,
        target,
        audit_cutoff=now_utc,
        realtime_after=original[-1],
    )
    for before, after in zip(coverage["fields"], snapshot["fields"], strict=True):
        previous = {point["period"]: point for point in before["points"]}
        if list(previous) != original or len(before["points"]) != len(original):
            raise StoreError("获批窗口不连续或存在重复期", "invalid_simulation_window", 409)
        bindings = {(p.get("scope_key"), p.get("dataset_key")) for p in before["points"]}
        if not case and (len(bindings) != 1 or not all(next(iter(bindings)))):
            raise StoreError("获批窗口缺少唯一数据绑定", "invalid_simulation_binding", 409)
        for point in after["points"]:
            if point["status"] != "ready":
                continue
            if not case and (point.get("scope_key"), point.get("dataset_key")) not in bindings:
                raise StoreError("模拟数据源或授权范围已变化", "simulation_binding_changed", 409)
            prior = previous.get(point["period"])
            if prior is not None and point != prior:
                raise StoreError(
                    "历史事实或凭据变化，需重新核验", "simulation_revision_changed", 409
                )
    return snapshot
