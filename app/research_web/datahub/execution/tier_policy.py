"""R5.1 / R5.2 S/A/B/C 4-tier update policy and quota-bounded AI auto-enrollment."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from core.observability import get_logger

log = get_logger(__name__)

TierCode = Literal["S", "A", "B", "C"]
UpdateMechanism = Literal["scheduled", "event_driven", "on_demand", "gap_repair"]


class TierPolicyError(ValueError):
    """Structured error raised on invalid tier policy or enrollment state transitions."""

    def __init__(self, message: str, code: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class TierSpec:
    """Declarative specification for one DataHub update & retention tier."""

    tier: TierCode
    label: str
    schedule_mode: str
    retention_days: int | None
    max_storage_mb: float
    max_daily_api_calls: int
    allow_auto_pause: bool
    protected: bool
    update_mechanisms: tuple[UpdateMechanism, ...]
    description: str

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["update_mechanisms"] = list(self.update_mechanisms)
        return payload


DEFAULT_TIER_SPECS: dict[TierCode, TierSpec] = {
    "S": TierSpec(
        tier="S",
        label="Core Foundational (Continuous / Intraday)",
        schedule_mode="continuous_intraday",
        retention_days=None,
        max_storage_mb=20480.0,
        max_daily_api_calls=50000,
        allow_auto_pause=False,
        protected=True,
        update_mechanisms=("scheduled", "event_driven", "on_demand", "gap_repair"),
        description="Core foundational datasets (daily/intraday bars, adj factors, calendars); continuous incremental coverage, protected from auto-pause.",
    ),
    "A": TierSpec(
        tier="A",
        label="Important Research (Daily Post-Close)",
        schedule_mode="daily_post_close",
        retention_days=3650,
        max_storage_mb=15360.0,
        max_daily_api_calls=25000,
        allow_auto_pause=False,
        protected=True,
        update_mechanisms=("scheduled", "event_driven", "on_demand", "gap_repair"),
        description="Important research datasets (financials, macro series, industry taxonomy); daily post-close and release-event driven, protected from auto-pause.",
    ),
    "B": TierSpec(
        tier="B",
        label="Thematic Research (Weekly / Periodic)",
        schedule_mode="weekly_periodic",
        retention_days=365,
        max_storage_mb=8192.0,
        max_daily_api_calls=10000,
        allow_auto_pause=True,
        protected=False,
        update_mechanisms=("scheduled", "on_demand", "gap_repair"),
        description="Thematic and sector datasets created on first study and refreshed weekly or on demand; eligible for auto-pause under storage pressure.",
    ),
    "C": TierSpec(
        tier="C",
        label="Ephemeral Cache (On-Demand)",
        schedule_mode="on_demand_ephemeral",
        retention_days=14,
        max_storage_mb=2048.0,
        max_daily_api_calls=5000,
        allow_auto_pause=True,
        protected=False,
        update_mechanisms=("on_demand",),
        description="Short-lived ad-hoc query results and temporary caches with automatic TTL eviction; paused first under storage pressure.",
    ),
}


@dataclass
class EnrollmentQuotaBudget:
    """Global resource ceilings governing AI autonomous dataset enrollment."""

    storage_cap_mb: float = 32768.0
    daily_api_calls_cap: int = 60000
    monthly_cost_cap_cny: float = 500.0
    used_storage_mb: float = 0.0
    used_daily_api_calls: int = 0
    used_monthly_cost_cny: float = 0.0

    def remaining_storage_mb(self) -> float:
        return round(max(0.0, self.storage_cap_mb - self.used_storage_mb), 4)

    def remaining_daily_api_calls(self) -> int:
        return max(0, self.daily_api_calls_cap - self.used_daily_api_calls)

    def remaining_monthly_cost_cny(self) -> float:
        return round(max(0.0, self.monthly_cost_cap_cny - self.used_monthly_cost_cny), 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "storage_cap_mb": self.storage_cap_mb,
            "used_storage_mb": round(self.used_storage_mb, 4),
            "remaining_storage_mb": self.remaining_storage_mb(),
            "daily_api_calls_cap": self.daily_api_calls_cap,
            "used_daily_api_calls": self.used_daily_api_calls,
            "remaining_daily_api_calls": self.remaining_daily_api_calls(),
            "monthly_cost_cap_cny": self.monthly_cost_cap_cny,
            "used_monthly_cost_cny": round(self.used_monthly_cost_cny, 4),
            "remaining_monthly_cost_cny": self.remaining_monthly_cost_cny(),
        }


@dataclass(frozen=True)
class AutoEnrollmentCandidate:
    """Candidate dataset proposed by AI or user for ongoing tiered update."""

    dataset_id: str
    domain: str
    tier: TierCode
    estimated_storage_mb: float
    estimated_daily_api_calls: int
    estimated_monthly_cost_cny: float = 0.0
    storage_permitted: bool = True
    requires_new_auth: bool = False
    update_mechanism: UpdateMechanism = "scheduled"
    requested_by: str = "ai_agent"
    rationale: str = ""


class TierPolicyManager:
    """Manages S/A/B/C tier policies, quota budgets, and bounded AI auto-enrollment.

    Strictly lazy SQLite initialization: performs ZERO filesystem I/O in ``__init__``.
    """

    def __init__(
        self,
        db_path: Path | None = None,
        *,
        budget: EnrollmentQuotaBudget | None = None,
        tier_specs: dict[TierCode, TierSpec] | None = None,
    ) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._initialized = False
        self._specs: dict[TierCode, TierSpec] = dict(tier_specs or DEFAULT_TIER_SPECS)
        self._budget = budget or EnrollmentQuotaBudget()
        self._enrolled: dict[str, dict[str, Any]] = {}
        self._approvals: dict[str, dict[str, Any]] = {}

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS tier_budget (
                        id INTEGER PRIMARY KEY CHECK (id = 1),
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS tier_enrolled_datasets (
                        dataset_id TEXT PRIMARY KEY,
                        tier TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        enrolled_at TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS tier_approval_queue (
                        approval_id TEXT PRIMARY KEY,
                        dataset_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    );
                    """)
                row = conn.execute("SELECT payload_json FROM tier_budget WHERE id = 1").fetchone()
                if row is not None:
                    saved = json.loads(row[0])
                    self._budget = EnrollmentQuotaBudget(**saved)
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM tier_enrolled_datasets"
                ).fetchall():
                    item = json.loads(payload_json)
                    self._enrolled[item["dataset_id"]] = item
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM tier_approval_queue"
                ).fetchall():
                    item = json.loads(payload_json)
                    self._approvals[item["approval_id"]] = item
        self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        return sqlite3.connect(str(self._db_path), timeout=10.0)

    def _persist_budget(self) -> None:
        if self._db_path is None:
            return
        now = datetime.now(UTC).isoformat()
        payload = json.dumps(
            {
                "storage_cap_mb": self._budget.storage_cap_mb,
                "daily_api_calls_cap": self._budget.daily_api_calls_cap,
                "monthly_cost_cap_cny": self._budget.monthly_cost_cap_cny,
                "used_storage_mb": self._budget.used_storage_mb,
                "used_daily_api_calls": self._budget.used_daily_api_calls,
                "used_monthly_cost_cny": self._budget.used_monthly_cost_cny,
            },
            sort_keys=True,
        )
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tier_budget (id, payload_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json, updated_at = excluded.updated_at
                """,
                (payload, now),
            )

    def _persist_enrolled(self, record: dict[str, Any]) -> None:
        if self._db_path is None:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tier_enrolled_datasets (dataset_id, tier, payload_json, enrolled_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(dataset_id) DO UPDATE SET
                    tier = excluded.tier,
                    payload_json = excluded.payload_json,
                    enrolled_at = excluded.enrolled_at
                """,
                (
                    record["dataset_id"],
                    record["tier"],
                    json.dumps(record, ensure_ascii=False, sort_keys=True),
                    record["enrolled_at"],
                ),
            )

    def _persist_approval(self, record: dict[str, Any]) -> None:
        if self._db_path is None:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tier_approval_queue (approval_id, dataset_id, status, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(approval_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json
                """,
                (
                    record["approval_id"],
                    record["dataset_id"],
                    record["status"],
                    json.dumps(record, ensure_ascii=False, sort_keys=True),
                    record["created_at"],
                ),
            )

    def _tier_usage(self, tier: TierCode) -> tuple[float, int]:
        storage = sum(
            float(item["estimated_storage_mb"])
            for item in self._enrolled.values()
            if item["tier"] == tier and item.get("state") != "paused"
        )
        calls = sum(
            int(item["estimated_daily_api_calls"])
            for item in self._enrolled.values()
            if item["tier"] == tier and item.get("state") != "paused"
        )
        return round(storage, 4), calls

    def list_tier_policies(self) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            result: list[dict[str, Any]] = []
            for code in ("S", "A", "B", "C"):
                spec = self._specs[code]
                used_mb, used_calls = self._tier_usage(code)
                entry = spec.to_dict()
                entry["used_storage_mb"] = used_mb
                entry["remaining_storage_mb"] = round(max(0.0, spec.max_storage_mb - used_mb), 4)
                entry["used_daily_api_calls"] = used_calls
                entry["remaining_daily_api_calls"] = max(0, spec.max_daily_api_calls - used_calls)
                entry["enrolled_count"] = sum(
                    1 for item in self._enrolled.values() if item["tier"] == code
                )
                result.append(entry)
            return result

    def get_budget(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            return self._budget.to_dict()

    def update_budget(
        self,
        *,
        storage_cap_mb: float | None = None,
        daily_api_calls_cap: int | None = None,
        monthly_cost_cap_cny: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            if storage_cap_mb is not None:
                if storage_cap_mb < 0:
                    raise TierPolicyError("storage_cap_mb must be >= 0", "invalid_budget_cap", 422)
                self._budget.storage_cap_mb = float(storage_cap_mb)
            if daily_api_calls_cap is not None:
                if daily_api_calls_cap < 0:
                    raise TierPolicyError(
                        "daily_api_calls_cap must be >= 0", "invalid_budget_cap", 422
                    )
                self._budget.daily_api_calls_cap = int(daily_api_calls_cap)
            if monthly_cost_cap_cny is not None:
                if monthly_cost_cap_cny < 0:
                    raise TierPolicyError(
                        "monthly_cost_cap_cny must be >= 0", "invalid_budget_cap", 422
                    )
                self._budget.monthly_cost_cap_cny = float(monthly_cost_cap_cny)
            self._persist_budget()
            return self._budget.to_dict()

    def _check_constraints(self, candidate: AutoEnrollmentCandidate) -> list[str]:
        spec = self._specs[candidate.tier]
        exceeded: list[str] = []
        if candidate.requires_new_auth:
            exceeded.append("new_authorization_required")
        if candidate.estimated_storage_mb > self._budget.remaining_storage_mb():
            exceeded.append("global_storage_quota_exceeded")
        if candidate.estimated_daily_api_calls > self._budget.remaining_daily_api_calls():
            exceeded.append("global_api_call_quota_exceeded")
        if candidate.estimated_monthly_cost_cny > self._budget.remaining_monthly_cost_cny():
            exceeded.append("monthly_cost_cap_exceeded")
        tier_mb, tier_calls = self._tier_usage(candidate.tier)
        if tier_mb + candidate.estimated_storage_mb > spec.max_storage_mb:
            exceeded.append(f"tier_{candidate.tier.lower()}_storage_cap_exceeded")
        if tier_calls + candidate.estimated_daily_api_calls > spec.max_daily_api_calls:
            exceeded.append(f"tier_{candidate.tier.lower()}_api_call_cap_exceeded")
        return exceeded

    def _commit_enrollment(
        self, candidate: AutoEnrollmentCandidate, *, mode: str, approved_by: str
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        spec = self._specs[candidate.tier]
        record = {
            "dataset_id": candidate.dataset_id,
            "domain": candidate.domain,
            "tier": candidate.tier,
            "schedule_mode": spec.schedule_mode,
            "retention_days": spec.retention_days,
            "update_mechanism": candidate.update_mechanism,
            "estimated_storage_mb": float(candidate.estimated_storage_mb),
            "estimated_daily_api_calls": int(candidate.estimated_daily_api_calls),
            "estimated_monthly_cost_cny": float(candidate.estimated_monthly_cost_cny),
            "enrollment_mode": mode,
            "approved_by": approved_by,
            "requested_by": candidate.requested_by,
            "rationale": candidate.rationale,
            "state": "active",
            "enrolled_at": now,
        }
        self._enrolled[candidate.dataset_id] = record
        self._budget.used_storage_mb = round(
            self._budget.used_storage_mb + float(candidate.estimated_storage_mb), 4
        )
        self._budget.used_daily_api_calls += int(candidate.estimated_daily_api_calls)
        self._budget.used_monthly_cost_cny = round(
            self._budget.used_monthly_cost_cny + float(candidate.estimated_monthly_cost_cny), 4
        )
        self._persist_enrolled(record)
        self._persist_budget()
        return record

    def propose_auto_enrollment(self, candidate: AutoEnrollmentCandidate) -> dict[str, Any]:
        """Auto-enroll within remaining quota, or queue for explicit user approval.

        Never silently exceeds storage, API call, cost, or authorization boundaries.
        """
        if candidate.tier not in self._specs:
            raise TierPolicyError(f"Unsupported tier: {candidate.tier}", "invalid_tier", 422)
        if candidate.estimated_storage_mb < 0 or candidate.estimated_daily_api_calls < 0:
            raise TierPolicyError("Estimates must be non-negative", "invalid_estimate", 422)
        if candidate.estimated_monthly_cost_cny < 0:
            raise TierPolicyError("Cost estimate must be non-negative", "invalid_estimate", 422)

        spec = self._specs[candidate.tier]
        if candidate.update_mechanism not in spec.update_mechanisms:
            raise TierPolicyError(
                f"Mechanism {candidate.update_mechanism} is not permitted for tier {candidate.tier}",
                "tier_mechanism_incompatible",
                422,
            )

        with self._lock:
            self._ensure_initialized()
            if not candidate.storage_permitted:
                log.warning(
                    "tier_enrollment_rejected_license",
                    dataset_id=candidate.dataset_id,
                    tier=candidate.tier,
                )
                return {
                    "status": "rejected_license_forbidden",
                    "dataset_id": candidate.dataset_id,
                    "tier": candidate.tier,
                    "exceeded_constraints": ["storage_license_forbidden"],
                    "approval_id": None,
                    "budget": self._budget.to_dict(),
                }

            if candidate.dataset_id in self._enrolled:
                return {
                    "status": "already_enrolled",
                    "dataset_id": candidate.dataset_id,
                    "tier": self._enrolled[candidate.dataset_id]["tier"],
                    "record": dict(self._enrolled[candidate.dataset_id]),
                    "exceeded_constraints": [],
                    "approval_id": None,
                    "budget": self._budget.to_dict(),
                }

            exceeded = self._check_constraints(candidate)
            if not exceeded:
                record = self._commit_enrollment(
                    candidate, mode="ai_auto_enrolled", approved_by="quota_policy"
                )
                log.info(
                    "tier_dataset_auto_enrolled",
                    dataset_id=candidate.dataset_id,
                    tier=candidate.tier,
                    storage_mb=candidate.estimated_storage_mb,
                    daily_api_calls=candidate.estimated_daily_api_calls,
                )
                return {
                    "status": "auto_enrolled",
                    "dataset_id": candidate.dataset_id,
                    "tier": candidate.tier,
                    "record": dict(record),
                    "exceeded_constraints": [],
                    "approval_id": None,
                    "budget": self._budget.to_dict(),
                }

            approval_id = f"enroll-{uuid4().hex[:12]}"
            now = datetime.now(UTC).isoformat()
            pending = {
                "approval_id": approval_id,
                "dataset_id": candidate.dataset_id,
                "status": "pending_user_approval",
                "candidate": asdict(candidate),
                "exceeded_constraints": exceeded,
                "budget_snapshot": self._budget.to_dict(),
                "created_at": now,
                "reviewed_at": None,
                "reviewer": None,
                "review_note": None,
            }
            self._approvals[approval_id] = pending
            self._persist_approval(pending)
            log.info(
                "tier_dataset_queued_for_approval",
                approval_id=approval_id,
                dataset_id=candidate.dataset_id,
                tier=candidate.tier,
                exceeded_constraints=exceeded,
            )
            return {
                "status": "pending_user_approval",
                "dataset_id": candidate.dataset_id,
                "tier": candidate.tier,
                "approval_id": approval_id,
                "exceeded_constraints": exceeded,
                "budget": self._budget.to_dict(),
            }

    def review_approval(
        self,
        approval_id: str,
        decision: Literal["approve", "reject"],
        *,
        raise_budget: bool = False,
        reviewer: str = "user",
        note: str = "",
    ) -> dict[str, Any]:
        """Process an explicit user decision for an over-budget enrollment proposal."""
        with self._lock:
            self._ensure_initialized()
            item = self._approvals.get(approval_id)
            if item is None:
                raise TierPolicyError(
                    f"Unknown approval_id: {approval_id}", "approval_not_found", 404
                )
            if item["status"] != "pending_user_approval":
                raise TierPolicyError(
                    f"Approval {approval_id} already decided: {item['status']}",
                    "approval_already_decided",
                    409,
                )

            now = datetime.now(UTC).isoformat()
            if decision == "reject":
                item["status"] = "rejected"
                item["reviewed_at"] = now
                item["reviewer"] = reviewer
                item["review_note"] = note
                self._persist_approval(item)
                return {
                    "approval_id": approval_id,
                    "status": "rejected",
                    "dataset_id": item["dataset_id"],
                    "budget": self._budget.to_dict(),
                }

            candidate = AutoEnrollmentCandidate(**item["candidate"])
            if raise_budget:
                needed_storage = self._budget.used_storage_mb + candidate.estimated_storage_mb
                needed_calls = (
                    self._budget.used_daily_api_calls + candidate.estimated_daily_api_calls
                )
                needed_cost = (
                    self._budget.used_monthly_cost_cny + candidate.estimated_monthly_cost_cny
                )
                if needed_storage > self._budget.storage_cap_mb:
                    self._budget.storage_cap_mb = round(needed_storage, 4)
                if needed_calls > self._budget.daily_api_calls_cap:
                    self._budget.daily_api_calls_cap = int(needed_calls)
                if needed_cost > self._budget.monthly_cost_cap_cny:
                    self._budget.monthly_cost_cap_cny = round(needed_cost, 4)
                spec = self._specs[candidate.tier]
                tier_mb, tier_calls = self._tier_usage(candidate.tier)
                if (
                    tier_mb + candidate.estimated_storage_mb > spec.max_storage_mb
                    or tier_calls + candidate.estimated_daily_api_calls > spec.max_daily_api_calls
                ):
                    self._specs[candidate.tier] = TierSpec(
                        tier=spec.tier,
                        label=spec.label,
                        schedule_mode=spec.schedule_mode,
                        retention_days=spec.retention_days,
                        max_storage_mb=max(
                            spec.max_storage_mb, round(tier_mb + candidate.estimated_storage_mb, 4)
                        ),
                        max_daily_api_calls=max(
                            spec.max_daily_api_calls,
                            int(tier_calls + candidate.estimated_daily_api_calls),
                        ),
                        allow_auto_pause=spec.allow_auto_pause,
                        protected=spec.protected,
                        update_mechanisms=spec.update_mechanisms,
                        description=spec.description,
                    )
                self._persist_budget()
            else:
                still_exceeded = [
                    c
                    for c in self._check_constraints(candidate)
                    if c != "new_authorization_required"
                ]
                if still_exceeded:
                    raise TierPolicyError(
                        "Cannot approve over-budget enrollment without raise_budget=True",
                        "budget_still_exceeded",
                        409,
                    )

            record = self._commit_enrollment(candidate, mode="user_approved", approved_by=reviewer)
            item["status"] = "approved"
            item["reviewed_at"] = now
            item["reviewer"] = reviewer
            item["review_note"] = note
            self._persist_approval(item)
            return {
                "approval_id": approval_id,
                "status": "approved",
                "dataset_id": candidate.dataset_id,
                "record": dict(record),
                "budget": self._budget.to_dict(),
            }

    def list_enrolled_datasets(self, tier: TierCode | None = None) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            items = list(self._enrolled.values())
            if tier is not None:
                items = [item for item in items if item["tier"] == tier]
            return sorted(items, key=lambda x: (x["tier"], x["dataset_id"]))

    def list_approvals(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            items = list(self._approvals.values())
            if status is not None:
                items = [item for item in items if item["status"] == status]
            return sorted(items, key=lambda x: x["created_at"], reverse=True)

    def snapshot_summary(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            return {
                "tiers": self.list_tier_policies(),
                "budget": self._budget.to_dict(),
                "enrolled_datasets": self.list_enrolled_datasets(),
                "pending_approvals": self.list_approvals(status="pending_user_approval"),
            }
