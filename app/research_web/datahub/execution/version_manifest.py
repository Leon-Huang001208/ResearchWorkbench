"""R16 unified logical version manifest reconciliation & 30/90/365d storage growth forecaster."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import threading
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

log = get_logger(__name__)

FORECAST_HORIZONS_DAYS = (30, 90, 365)


class VersionManifestError(ValueError):
    """Structured error raised by R16 manifest reconciliation or storage forecasting."""

    def __init__(self, message: str, code: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


@dataclass(frozen=True)
class StoreSnapshotState:
    """Observed state of one physical store participating in a logical dataset."""

    store_kind: Literal["sqlite_metadata", "catalog_revision", "duckdb_parquet_snapshot"]
    logical_version: str
    row_count: int
    min_date: str | None
    max_date: str | None
    markets: tuple[str, ...]
    complete: bool = True
    partition_count: int = 1
    digest: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "store_kind": self.store_kind,
            "logical_version": self.logical_version,
            "row_count": self.row_count,
            "min_date": self.min_date,
            "max_date": self.max_date,
            "markets": sorted(self.markets),
            "complete": self.complete,
            "partition_count": self.partition_count,
            "digest": self.digest,
        }


@dataclass(frozen=True)
class StorageObservation:
    """One dated storage measurement in MiB."""

    observed_date: str
    used_mb: float


def compute_manifest_checksum(
    dataset_id: str,
    logical_version: str,
    store_states: dict[str, dict[str, Any]],
) -> str:
    """Deterministic SHA-256 checksum across all reconciled store states."""
    canonical = json.dumps(
        {
            "dataset_id": dataset_id,
            "logical_version": logical_version,
            "stores": store_states,
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def forecast_storage_growth(
    observations: list[StorageObservation],
    *,
    capacity_limit_mb: float,
    warning_threshold_ratio: float = 0.75,
    auto_pause_threshold_ratio: float = 0.85,
    method: Literal["linear", "ewma", "blend"] = "blend",
    ewma_alpha: float = 0.35,
) -> dict[str, Any]:
    """Compute 30/90/365-day linear/EWMA storage growth forecast and auto-pause directives.

    Emits ``auto_pause_low_tier`` pausing tiers B & C while explicitly protecting tiers S & A
    whenever current or projected usage breaches ``auto_pause_threshold_ratio``.
    """
    if capacity_limit_mb <= 0:
        raise VersionManifestError(
            "capacity_limit_mb must be positive", "invalid_capacity_limit", 422
        )
    if not (0 < warning_threshold_ratio <= auto_pause_threshold_ratio <= 1.0):
        raise VersionManifestError(
            "Thresholds must satisfy 0 < warning <= auto_pause <= 1.0",
            "invalid_threshold_ratios",
            422,
        )
    if len(observations) < 2:
        raise VersionManifestError(
            "At least 2 dated storage observations are required for growth forecasting",
            "insufficient_observations",
            422,
        )

    parsed: list[tuple[date, float]] = []
    for obs in observations:
        try:
            d = date.fromisoformat(obs.observed_date)
        except ValueError as exc:
            raise VersionManifestError(
                f"Invalid ISO date: {obs.observed_date}", "invalid_observation_date", 422
            ) from exc
        if obs.used_mb < 0 or not math.isfinite(obs.used_mb):
            raise VersionManifestError(
                "used_mb must be finite and non-negative", "invalid_used_mb", 422
            )
        parsed.append((d, float(obs.used_mb)))
    parsed.sort(key=lambda item: item[0])

    base_day = parsed[0][0]
    xs = [(d - base_day).days for d, _ in parsed]
    ys = [v for _, v in parsed]
    if xs[-1] <= xs[0]:
        raise VersionManifestError(
            "Observations must span at least 2 distinct dates", "non_distinct_dates", 422
        )

    # Ordinary least squares linear daily slope (MB/day)
    n = len(xs)
    mean_x = math.fsum(xs) / n
    mean_y = math.fsum(ys) / n
    denom = math.fsum((x - mean_x) ** 2 for x in xs)
    linear_daily_mb = (
        math.fsum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / denom
        if denom > 0
        else 0.0
    )

    # EWMA daily delta (MB/day) across consecutive observation intervals
    daily_deltas: list[float] = []
    for idx in range(1, n):
        day_gap = xs[idx] - xs[idx - 1]
        if day_gap > 0:
            daily_deltas.append((ys[idx] - ys[idx - 1]) / day_gap)
    ewma_daily_mb = daily_deltas[0] if daily_deltas else 0.0
    for delta in daily_deltas[1:]:
        ewma_daily_mb = ewma_alpha * delta + (1.0 - ewma_alpha) * ewma_daily_mb

    if method == "linear":
        selected_rate = linear_daily_mb
    elif method == "ewma":
        selected_rate = ewma_daily_mb
    else:
        selected_rate = 0.5 * linear_daily_mb + 0.5 * ewma_daily_mb

    # Clamp negative growth to 0 for conservative capacity planning projections
    effective_daily_mb = max(0.0, selected_rate)
    current_used_mb = ys[-1]
    current_ratio = current_used_mb / capacity_limit_mb
    auto_pause_limit_mb = capacity_limit_mb * auto_pause_threshold_ratio
    warning_limit_mb = capacity_limit_mb * warning_threshold_ratio

    horizons: dict[str, dict[str, Any]] = {}
    breach_horizons: list[int] = []
    warning_horizons: list[int] = []
    for days in FORECAST_HORIZONS_DAYS:
        projected_mb = round(current_used_mb + effective_daily_mb * days, 2)
        projected_ratio = round(projected_mb / capacity_limit_mb, 4)
        breaches_pause = projected_mb >= auto_pause_limit_mb
        breaches_warn = projected_mb >= warning_limit_mb
        if breaches_pause:
            breach_horizons.append(days)
        if breaches_warn:
            warning_horizons.append(days)
        horizons[f"{days}d"] = {
            "horizon_days": days,
            "projected_used_mb": projected_mb,
            "projected_utilization_ratio": projected_ratio,
            "breaches_warning": breaches_warn,
            "breaches_auto_pause": breaches_pause,
        }

    days_until_auto_pause: int | None
    if current_used_mb >= auto_pause_limit_mb:
        days_until_auto_pause = 0
    elif effective_daily_mb > 0:
        days_until_auto_pause = math.ceil(
            (auto_pause_limit_mb - current_used_mb) / effective_daily_mb
        )
    else:
        days_until_auto_pause = None

    should_auto_pause = current_used_mb >= auto_pause_limit_mb or bool(breach_horizons)
    if should_auto_pause:
        directive = "auto_pause_low_tier"
        paused_tiers = ["C", "B"]
        protected_tiers = ["S", "A"]
        trigger_horizon_days = 0 if current_used_mb >= auto_pause_limit_mb else breach_horizons[0]
        recommended_actions = [
            "Pause Tier C ephemeral cache retention and Tier B periodic/thematic ingestion.",
            "Keep Tier S core foundational and Tier A daily post-close research pipelines protected.",
            "Review 30/90/365d storage growth drivers and reclaim expired rebuildable caches.",
        ]
    elif current_used_mb >= warning_limit_mb or bool(warning_horizons):
        directive = "warn_capacity"
        paused_tiers = []
        protected_tiers = ["S", "A"]
        trigger_horizon_days = 0 if current_used_mb >= warning_limit_mb else warning_horizons[0]
        recommended_actions = [
            "Capacity forecast exceeds warning threshold; audit rebuildable caches and B/C growth."
        ]
    else:
        directive = "none"
        paused_tiers = []
        protected_tiers = ["S", "A"]
        trigger_horizon_days = None
        recommended_actions = []

    log.info(
        "storage_growth_forecast_computed",
        method=method,
        daily_growth_mb=round(effective_daily_mb, 4),
        directive=directive,
        breach_horizons=breach_horizons,
    )
    return {
        "method": method,
        "latest_observed_date": parsed[-1][0].isoformat(),
        "current_used_mb": round(current_used_mb, 2),
        "capacity_limit_mb": round(capacity_limit_mb, 2),
        "current_utilization_ratio": round(current_ratio, 4),
        "warning_threshold_ratio": warning_threshold_ratio,
        "auto_pause_threshold_ratio": auto_pause_threshold_ratio,
        "daily_growth_rates_mb": {
            "linear": round(linear_daily_mb, 4),
            "ewma": round(ewma_daily_mb, 4),
            "selected": round(effective_daily_mb, 4),
        },
        "days_until_auto_pause": days_until_auto_pause,
        "horizons": horizons,
        "breach_horizons_days": breach_horizons,
        "directive": directive,
        "paused_tiers": paused_tiers,
        "protected_tiers": protected_tiers,
        "trigger_horizon_days": trigger_horizon_days,
        "recommended_actions": recommended_actions,
    }


class VersionManifestManager:
    """Reconciles SQLite, Catalog, and DuckDB/Parquet snapshots into checksummed manifests.

    Strictly lazy SQLite initialization: performs ZERO filesystem I/O in ``__init__``.
    """

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path
        self._lock = threading.RLock()
        self._initialized = False
        self._manifests: dict[str, dict[str, Any]] = {}
        self._history: list[dict[str, Any]] = []

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connect() as conn:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS unified_manifests (
                        manifest_id TEXT PRIMARY KEY,
                        dataset_id TEXT NOT NULL,
                        logical_version TEXT NOT NULL,
                        checksum TEXT NOT NULL,
                        status TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        reconciled_at TEXT NOT NULL
                    );
                    """)
                for (payload_json,) in conn.execute(
                    "SELECT payload_json FROM unified_manifests ORDER BY reconciled_at ASC"
                ).fetchall():
                    item = json.loads(payload_json)
                    self._manifests[item["dataset_id"]] = item
                    self._history.append(item)
        self._initialized = True

    def _connect(self) -> sqlite3.Connection:
        assert self._db_path is not None
        return sqlite3.connect(str(self._db_path), timeout=10.0)

    def _persist_manifest(self, record: dict[str, Any]) -> None:
        if self._db_path is None:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO unified_manifests (
                    manifest_id, dataset_id, logical_version, checksum, status, payload_json, reconciled_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(manifest_id) DO UPDATE SET
                    status = excluded.status,
                    payload_json = excluded.payload_json
                """,
                (
                    record["manifest_id"],
                    record["dataset_id"],
                    record["logical_version"],
                    record["checksum"],
                    record["status"],
                    json.dumps(record, ensure_ascii=False, sort_keys=True),
                    record["reconciled_at"],
                ),
            )

    def reconcile_manifest(
        self,
        dataset_id: str,
        *,
        sqlite_metadata: StoreSnapshotState,
        catalog_revision: StoreSnapshotState,
        duckdb_parquet_snapshot: StoreSnapshotState,
    ) -> dict[str, Any]:
        """Reconcile SQLite, Catalog, and DuckDB/Parquet into one checksummed logical manifest."""
        if not dataset_id.strip():
            raise VersionManifestError("dataset_id is required", "invalid_dataset_id", 422)

        stores = {
            "sqlite_metadata": sqlite_metadata,
            "catalog_revision": catalog_revision,
            "duckdb_parquet_snapshot": duckdb_parquet_snapshot,
        }
        drifts: list[dict[str, Any]] = []

        # 1. Incomplete snapshot gate (unfinished write must never be published as aligned)
        incomplete_stores = [name for name, st in stores.items() if not st.complete]
        if incomplete_stores:
            drifts.append(
                {
                    "drift_type": "incomplete_store_snapshot",
                    "severity": "critical",
                    "stores": incomplete_stores,
                    "detail": "One or more physical stores have incomplete writes and cannot be marked aligned.",
                }
            )

        # 2. Logical version alignment
        versions = {name: st.logical_version for name, st in stores.items()}
        if len(set(versions.values())) > 1:
            drifts.append(
                {
                    "drift_type": "version_mismatch",
                    "severity": "high",
                    "values": versions,
                    "detail": "Stores disagree on the logical dataset version.",
                }
            )

        # 3. Market scope alignment (never blindly sum different markets!)
        market_sets = {name: sorted(set(st.markets)) for name, st in stores.items()}
        canonical_markets = {tuple(v) for v in market_sets.values()}
        if len(canonical_markets) > 1:
            drifts.append(
                {
                    "drift_type": "market_coverage_drift",
                    "severity": "high",
                    "values": market_sets,
                    "detail": "Physical stores cover different market scopes; align scope before comparing counts.",
                }
            )

        # 4. Date range alignment
        date_ranges = {
            name: {"min": st.min_date, "max": st.max_date} for name, st in stores.items()
        }
        if len({(st.min_date, st.max_date) for st in stores.values()}) > 1:
            drifts.append(
                {
                    "drift_type": "date_range_drift",
                    "severity": "medium",
                    "values": date_ranges,
                    "detail": "Physical stores have mismatched min/max trading dates.",
                }
            )

        # 5. Row count alignment
        row_counts = {name: st.row_count for name, st in stores.items()}
        if len(set(row_counts.values())) > 1:
            drifts.append(
                {
                    "drift_type": "row_count_drift",
                    "severity": "high",
                    "values": row_counts,
                    "detail": "Physical stores disagree on record counts.",
                }
            )

        if incomplete_stores:
            status = "incomplete_blocked"
        elif drifts:
            status = "drift_detected"
        else:
            status = "aligned"

        # Authoritative logical version: agreed version when aligned, else sqlite_metadata reference
        logical_version = sqlite_metadata.logical_version
        store_dicts = {name: st.to_dict() for name, st in stores.items()}
        checksum = compute_manifest_checksum(dataset_id, logical_version, store_dicts)
        reconciled_at = datetime.now(UTC).isoformat()
        manifest_id = f"mf-{dataset_id}-{logical_version}-{checksum[:12]}"

        record = {
            "manifest_id": manifest_id,
            "dataset_id": dataset_id,
            "logical_version": logical_version,
            "checksum": checksum,
            "status": status,
            "aligned": status == "aligned",
            "publishable": status == "aligned",
            "drift_count": len(drifts),
            "drifts": drifts,
            "stores": store_dicts,
            "reconciled_at": reconciled_at,
        }

        with self._lock:
            self._ensure_initialized()
            self._manifests[dataset_id] = record
            self._history.append(record)
            self._persist_manifest(record)
            log.info(
                "logical_manifest_reconciled",
                dataset_id=dataset_id,
                logical_version=logical_version,
                status=status,
                drift_count=len(drifts),
                checksum=checksum[:16],
            )
            return record

    def get_latest_manifest(self, dataset_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._ensure_initialized()
            item = self._manifests.get(dataset_id)
            return dict(item) if item else None

    def list_manifests(self) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            return [dict(v) for v in self._manifests.values()]

    def snapshot_summary(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_initialized()
            return {
                "latest_manifests": self.list_manifests(),
                "total_reconciliations": len(self._history),
            }


def observation_from_dict(raw: dict[str, Any]) -> StorageObservation:
    return StorageObservation(
        observed_date=str(raw["observed_date"]),
        used_mb=float(raw["used_mb"]),
    )


def snapshot_state_from_dict(
    store_kind: Literal["sqlite_metadata", "catalog_revision", "duckdb_parquet_snapshot"],
    raw: dict[str, Any],
) -> StoreSnapshotState:
    return StoreSnapshotState(
        store_kind=store_kind,
        logical_version=str(raw["logical_version"]),
        row_count=int(raw["row_count"]),
        min_date=raw.get("min_date"),
        max_date=raw.get("max_date"),
        markets=tuple(str(m) for m in (raw.get("markets") or ())),
        complete=bool(raw.get("complete", True)),
        partition_count=int(raw.get("partition_count", 1)),
        digest=str(raw.get("digest") or ""),
    )


def manifest_state_to_dict(state: StoreSnapshotState) -> dict[str, Any]:
    return asdict(state)
