"""Ongoing drift monitor for onboarded DataHub sources (R19 Q7).

Detects:
- Schema breaks (removed required fields or type drift)
- Missing fields / null-rate spikes
- Latency spikes (p95 latency jump vs baseline)
- Unit/scale shifts (e.g., 100x lot<->share or 10000x wan<->yuan jump)
- Error-rate spikes

Raises structured `DriftAlert` objects distinguishing safe doc-confirmed rename repairs
from high-risk semantic/unit shifts that must isolate affected windows and await review.
"""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _alert_id(task_id: str, capability_id: str, drift_type: str, key: str) -> str:
    digest = hashlib.sha256(f"{task_id}:{capability_id}:{drift_type}:{key}".encode()).hexdigest()[
        :12
    ]
    return f"drift-{digest}"


@dataclass(frozen=True)
class DriftAlert:
    """Structured drift alert raised by the ongoing monitor."""

    alert_id: str
    task_id: str
    source_id: str
    capability_id: str
    drift_type: str  # schema_break | missing_fields | null_spike | latency_spike | unit_scale_drift | error_rate_spike
    severity: str  # critical | warning | info
    detected_at: str
    summary: str
    evidence: dict[str, Any]
    recommended_action: str
    auto_repair_eligible: bool
    status: str = "open"  # open | acknowledged | repaired | quarantined

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class DriftCheckReport:
    """Result of one drift monitoring evaluation cycle."""

    task_id: str
    source_id: str
    capability_id: str
    checked_at: str
    healthy: bool
    alerts: tuple[DriftAlert, ...]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "source_id": self.source_id,
            "capability_id": self.capability_id,
            "checked_at": self.checked_at,
            "healthy": self.healthy,
            "alerts": [a.to_dict() for a in self.alerts],
            "summary": self.summary,
        }


def check_drift(
    *,
    task_id: str,
    source_id: str,
    capability_id: str,
    baseline_schema: dict[str, str],
    observed_schema: dict[str, str],
    baseline_null_rates: dict[str, float] | None = None,
    observed_null_rates: dict[str, float] | None = None,
    baseline_p95_ms: float = 400.0,
    observed_p95_ms: float | None = None,
    baseline_error_rate: float = 0.01,
    observed_error_rate: float | None = None,
    baseline_medians: dict[str, float] | None = None,
    observed_medians: dict[str, float] | None = None,
    official_rename_map: dict[str, str] | None = None,
    checked_at: str | None = None,
) -> DriftCheckReport:
    """Compare observed runtime/probe telemetry against the admitted baseline."""
    ts = checked_at or _now_iso()
    alerts: list[DriftAlert] = []
    rename_map = official_rename_map or {}

    # 1. Schema breaks (missing fields & type changes)
    missing = sorted(set(baseline_schema) - set(observed_schema))
    if missing:
        confirmed_renames = {
            old: rename_map[old]
            for old in missing
            if old in rename_map and rename_map[old] in observed_schema
        }
        unexplained = [f for f in missing if f not in confirmed_renames]
        if confirmed_renames:
            alerts.append(
                DriftAlert(
                    alert_id=_alert_id(
                        task_id,
                        capability_id,
                        "schema_break",
                        "rename:" + ",".join(sorted(confirmed_renames)),
                    ),
                    task_id=task_id,
                    source_id=source_id,
                    capability_id=capability_id,
                    drift_type="schema_break",
                    severity="warning",
                    detected_at=ts,
                    summary=f"检测到官方文档确认的字段更名：{confirmed_renames}",
                    evidence={"confirmed_renames": confirmed_renames},
                    recommended_action="在已有授权内更新字段映射并重新执行 L1-L3 回归验证。",
                    auto_repair_eligible=True,
                )
            )
        if unexplained:
            alerts.append(
                DriftAlert(
                    alert_id=_alert_id(
                        task_id, capability_id, "missing_fields", ",".join(unexplained)
                    ),
                    task_id=task_id,
                    source_id=source_id,
                    capability_id=capability_id,
                    drift_type="missing_fields",
                    severity="critical",
                    detected_at=ts,
                    summary=f"返回结构缺失必需字段：{', '.join(unexplained)}",
                    evidence={
                        "missing_fields": unexplained,
                        "observed_fields": sorted(observed_schema),
                    },
                    recommended_action="自动暂停该能力选源资格，核查供应商接口变更公告并补齐映射。",
                    auto_repair_eligible=False,
                )
            )

    type_changes: dict[str, dict[str, str]] = {}
    for col, base_type in baseline_schema.items():
        if col in observed_schema and observed_schema[col] != base_type:
            type_changes[col] = {"baseline": base_type, "observed": observed_schema[col]}
    if type_changes:
        alerts.append(
            DriftAlert(
                alert_id=_alert_id(
                    task_id,
                    capability_id,
                    "schema_break",
                    "types:" + ",".join(sorted(type_changes)),
                ),
                task_id=task_id,
                source_id=source_id,
                capability_id=capability_id,
                drift_type="schema_break",
                severity="critical",
                detected_at=ts,
                summary=f"字段类型漂移：{', '.join(sorted(type_changes))}",
                evidence={"type_changes": type_changes},
                recommended_action="隔离受影响字段并复核上游结构定义，验证通过前禁止自动放行。",
                auto_repair_eligible=False,
            )
        )

    # 2. Null-rate spikes
    base_nulls = baseline_null_rates or {}
    obs_nulls = observed_null_rates or {}
    null_spikes: dict[str, dict[str, float]] = {}
    for col, obs_rate in obs_nulls.items():
        base_rate = float(base_nulls.get(col, 0.0))
        delta = float(obs_rate) - base_rate
        if float(obs_rate) >= 0.15 and delta >= 0.10:
            null_spikes[col] = {
                "baseline_null_rate": round(base_rate, 4),
                "observed_null_rate": round(float(obs_rate), 4),
                "delta": round(delta, 4),
            }
    if null_spikes:
        alerts.append(
            DriftAlert(
                alert_id=_alert_id(
                    task_id, capability_id, "null_spike", ",".join(sorted(null_spikes))
                ),
                task_id=task_id,
                source_id=source_id,
                capability_id=capability_id,
                drift_type="null_spike",
                severity=(
                    "warning"
                    if max(v["observed_null_rate"] for v in null_spikes.values()) < 0.5
                    else "critical"
                ),
                detected_at=ts,
                summary=f"空值率异常飙升：{', '.join(sorted(null_spikes))}",
                evidence={"null_spikes": null_spikes},
                recommended_action="触发缺口核验并与独立权威源交叉比对，异常区间暂不入长期历史库。",
                auto_repair_eligible=False,
            )
        )

    # 3. Latency spikes
    if observed_p95_ms is not None:
        base_ms = max(float(baseline_p95_ms), 1.0)
        obs_ms = float(observed_p95_ms)
        ratio = obs_ms / base_ms
        if ratio >= 2.5 or obs_ms >= 5000.0:
            alerts.append(
                DriftAlert(
                    alert_id=_alert_id(task_id, capability_id, "latency_spike", f"{int(obs_ms)}"),
                    task_id=task_id,
                    source_id=source_id,
                    capability_id=capability_id,
                    drift_type="latency_spike",
                    severity="critical" if obs_ms >= 5000.0 or ratio >= 5.0 else "warning",
                    detected_at=ts,
                    summary=f"P95 延迟飙升至 {obs_ms:.0f} ms（基线 {base_ms:.0f} ms，{ratio:.2f}x）",
                    evidence={
                        "baseline_p95_ms": base_ms,
                        "observed_p95_ms": obs_ms,
                        "ratio": round(ratio, 2),
                    },
                    recommended_action="降低自动选源权重并在高频场景优先切换健康备用源。",
                    auto_repair_eligible=False,
                )
            )

    # 4. Unit/scale drift (never blindly auto-repaired per R19 Q7!)
    base_med = baseline_medians or {}
    obs_med = observed_medians or {}
    scale_drifts: dict[str, dict[str, float]] = {}
    for col, b_val in base_med.items():
        if col not in obs_med or b_val == 0:
            continue
        o_val = float(obs_med[col])
        ratio = o_val / float(b_val)
        for known in (100.0, 0.01, 1000.0, 0.001, 10000.0, 0.0001):
            if abs(ratio - known) / known <= 0.15:
                scale_drifts[col] = {
                    "baseline_median": float(b_val),
                    "observed_median": o_val,
                    "detected_ratio": round(ratio, 4),
                }
                break
    if scale_drifts:
        alerts.append(
            DriftAlert(
                alert_id=_alert_id(
                    task_id, capability_id, "unit_scale_drift", ",".join(sorted(scale_drifts))
                ),
                task_id=task_id,
                source_id=source_id,
                capability_id=capability_id,
                drift_type="unit_scale_drift",
                severity="critical",
                detected_at=ts,
                summary=f"疑似单位/量级突变：{', '.join(sorted(scale_drifts))}",
                evidence={"scale_drifts": scale_drifts},
                recommended_action="立即隔离受影响时间窗口、保留原始值并核实生效日期，严禁自动静默换算。",
                auto_repair_eligible=False,
            )
        )

    # 5. Error-rate spikes
    if observed_error_rate is not None:
        obs_err = float(observed_error_rate)
        if obs_err >= 0.10 and (obs_err - float(baseline_error_rate)) >= 0.05:
            alerts.append(
                DriftAlert(
                    alert_id=_alert_id(
                        task_id, capability_id, "error_rate_spike", f"{obs_err:.3f}"
                    ),
                    task_id=task_id,
                    source_id=source_id,
                    capability_id=capability_id,
                    drift_type="error_rate_spike",
                    severity="critical" if obs_err >= 0.25 else "warning",
                    detected_at=ts,
                    summary=f"接口错误率飙升至 {obs_err * 100:.1f}%（基线 {baseline_error_rate * 100:.1f}%）",
                    evidence={
                        "baseline_error_rate": baseline_error_rate,
                        "observed_error_rate": obs_err,
                    },
                    recommended_action="暂停异常能力自动选源并检查配额/授权状态。",
                    auto_repair_eligible=False,
                )
            )

    healthy = len(alerts) == 0
    summary = (
        f"能力 {capability_id} 漂移巡检正常，未发现结构、空值、延迟或量级异常。"
        if healthy
        else f"能力 {capability_id} 检测到 {len(alerts)} 项漂移告警（critical={sum(1 for a in alerts if a.severity == 'critical')}）。"
    )
    log.info(
        "datahub_onboarding_drift_checked",
        task_id=task_id,
        source_id=source_id,
        capability_id=capability_id,
        healthy=healthy,
        alerts=len(alerts),
    )
    return DriftCheckReport(
        task_id=task_id,
        source_id=source_id,
        capability_id=capability_id,
        checked_at=ts,
        healthy=healthy,
        alerts=tuple(alerts),
        summary=summary,
    )
