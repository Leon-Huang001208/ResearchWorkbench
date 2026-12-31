"""Persistent pure-stdlib SQLite monthly MarketStore and account binding registry.

Stores append-only monthly facts, explicit provenance receipts (supporting both
strict `realtime_captured` and opt-in fail-closed `historical_vintage` modes),
and account-scoped `(owner, market, role)` bindings in `<store_root>/rsi_monthly_facts.sqlite3`.

Never auto-ingests data on startup, never spoofs `ingested_at`/`recorded_at`,
and rejects `local_primary` account bindings.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
from calendar import monthrange
from dataclasses import asdict
from datetime import UTC, date, datetime, time
from math import isfinite
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

from ..market_store import (
    Batch,
    DatasetIdentity,
    Fact,
    FrozenSnapshot,
    MarketStoreError,
    MarketStoreService,
    RawOriginal,
    ReadResult,
    StoreScope,
)
from ..market_store.models import (
    batch_document,
    canonical,
    day,
    digest,
    identifier,
    instant,
    parse_batch,
)
from ..market_store.operation import checkpoint, record_committed
from .monthly_facts import (
    HISTORICAL_VINTAGE_GRADES,
    HISTORICAL_VINTAGE_RULESET,
    PROVENANCE_MODES,
    REALTIME_CAPTURED_RULESET,
    VINTAGE_GRADES,
    MonthlyProvenance,
    MonthlyReadinessBinding,
)
from .readiness import EvidenceKey, ReadinessEvidence
from .readiness_receipts import RecordedValidation

log = get_logger(__name__)

DB_FILENAME = "rsi_monthly_facts.sqlite3"
_ROLES = ("original", "target")
_PERIOD_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])$")
_FIELD_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MARKET_RE = re.compile(r"^[A-Z0-9._-]{1,64}$")
_SHARED_ENTITLEMENT_DEFAULT = "personal-research-v1"


def calendar_month_end(period: str) -> date:
    """Return calendar month-end date for `YYYY-MM`."""
    if not isinstance(period, str) or not _PERIOD_RE.fullmatch(period):
        raise MarketStoreError("invalid_period")
    first = date.fromisoformat(f"{period}-01")
    return first.replace(day=monthrange(first.year, first.month)[1])


def default_config_digest(source_id: str, market: str, entitlement_scope: str) -> str:
    return digest(
        canonical(
            {
                "kind": "rsi-monthly-store-v1",
                "source_id": source_id,
                "market": market,
                "entitlement_scope": entitlement_scope,
            }
        )
    )


def default_semantic_digest(market: str, field: str, units: str, adjustment: str) -> str:
    return digest(
        canonical(
            {
                "kind": "rsi-monthly-metric-v1",
                "market": market,
                "field": field,
                "units": units,
                "adjustment": adjustment,
            }
        )
    )


def monthly_dataset_identity(
    *,
    market: str,
    field: str,
    market_code: str = "CN",
    units: str = "ratio",
    adjustment: str = "none",
    factor_contract: str = "raw",
    capability: str = "valuation",
) -> DatasetIdentity:
    if not isinstance(field, str) or not _FIELD_RE.fullmatch(field):
        raise MarketStoreError("invalid_field")
    if not isinstance(market, str) or not _MARKET_RE.fullmatch(market):
        raise MarketStoreError("invalid_market")
    return DatasetIdentity(
        capability=capability,
        asset=market,
        market=market_code,
        frequency="monthly",
        units=units,
        adjustment=adjustment,
        factor_contract=factor_contract,
        semantic_digest=default_semantic_digest(market, field, units, adjustment),
        metrics=(field,),
    )


def _storage_key(scope: StoreScope, dataset: DatasetIdentity) -> tuple[str, str]:
    """Canonical storage key independent of per-user `owner_id` so authorized
    accounts (owner + independent reviewer) read the same immutable facts."""
    catalog_scope = digest(
        canonical(
            {
                "entitlement_scope": scope.entitlement_scope,
                "source": scope.source,
                "config_digest": scope.config_digest,
            }
        )
    )
    return catalog_scope, dataset.key


def _validate_owner(owner: str) -> str:
    if not isinstance(owner, str) or not owner.strip() or owner.strip() == "local_primary":
        raise MarketStoreError("local_primary_binding_denied")
    clean = owner.strip()
    identifier(clean)
    return clean


def _utc(value: datetime) -> datetime:
    instant(value)
    return value.astimezone(UTC)


class RsiMonthlyStore:
    """SQLite-backed append-only monthly MarketStore + provenance & binding registry."""

    def __init__(self, store_root: Path | str, *, db_path: Path | None = None) -> None:
        self.root = Path(store_root)
        self.db_path = Path(db_path) if db_path is not None else (self.root / DB_FILENAME)
        self._lock = threading.RLock()
        self._batch_cache: dict[tuple[str, str], tuple[int, int, tuple[Batch, ...]]] = {}
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        with self._lock:
            conn = self._connect()
            try:
                conn.executescript("""
                    CREATE TABLE IF NOT EXISTS monthly_batches (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        catalog_scope_key TEXT NOT NULL,
                        dataset_key TEXT NOT NULL,
                        batch_digest TEXT NOT NULL,
                        source_id TEXT NOT NULL,
                        market TEXT NOT NULL,
                        field TEXT NOT NULL,
                        entitlement_scope TEXT NOT NULL,
                        config_digest TEXT NOT NULL,
                        dataset_json TEXT NOT NULL,
                        batch_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        UNIQUE(catalog_scope_key, dataset_key, batch_digest)
                    );
                    CREATE INDEX IF NOT EXISTS idx_monthly_batches_lookup
                        ON monthly_batches(catalog_scope_key, dataset_key, id);

                    CREATE TABLE IF NOT EXISTS monthly_receipts (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        catalog_scope_key TEXT NOT NULL,
                        dataset_key TEXT NOT NULL,
                        target_period TEXT NOT NULL,
                        version TEXT NOT NULL,
                        recorded_at TEXT NOT NULL,
                        captured_at TEXT NOT NULL,
                        capture_ref TEXT NOT NULL,
                        validated_at TEXT NOT NULL,
                        validation_ref TEXT NOT NULL,
                        ruleset TEXT NOT NULL,
                        accepted INTEGER NOT NULL,
                        provenance_mode TEXT NOT NULL,
                        vintage_grade TEXT NOT NULL,
                        source_origin TEXT NOT NULL,
                        observed_trading_date TEXT NOT NULL,
                        available_at TEXT NOT NULL,
                        ingested_at TEXT NOT NULL,
                        post_hoc_export_unverified INTEGER NOT NULL DEFAULT 0,
                        post_hoc_acknowledged INTEGER NOT NULL DEFAULT 0,
                        acknowledgement_reason TEXT NOT NULL DEFAULT '',
                        UNIQUE(catalog_scope_key, dataset_key, target_period, version, validation_ref)
                    );
                    CREATE INDEX IF NOT EXISTS idx_monthly_receipts_lookup
                        ON monthly_receipts(catalog_scope_key, dataset_key, target_period, version, id);

                    CREATE TABLE IF NOT EXISTS monthly_bindings (
                        owner TEXT NOT NULL,
                        market TEXT NOT NULL,
                        role TEXT NOT NULL,
                        source_id TEXT NOT NULL,
                        entitlement_scope TEXT NOT NULL,
                        config_digest TEXT NOT NULL,
                        scope_key TEXT NOT NULL,
                        catalog_scope_key TEXT NOT NULL,
                        fields_json TEXT NOT NULL,
                        market_code TEXT NOT NULL,
                        units TEXT NOT NULL,
                        adjustment TEXT NOT NULL,
                        factor_contract TEXT NOT NULL,
                        capability TEXT NOT NULL,
                        provenance_mode TEXT NOT NULL,
                        allow_post_hoc_acknowledged INTEGER NOT NULL DEFAULT 0,
                        active INTEGER NOT NULL DEFAULT 1,
                        granted_by TEXT NOT NULL,
                        granted_at TEXT NOT NULL,
                        revoked_at TEXT,
                        PRIMARY KEY (owner, market, role)
                    );
                    CREATE INDEX IF NOT EXISTS idx_monthly_bindings_owner_role
                        ON monthly_bindings(owner, role, active);
                    CREATE INDEX IF NOT EXISTS idx_monthly_bindings_scope_key
                        ON monthly_bindings(scope_key);
                    """)
                conn.commit()
            finally:
                conn.close()

    # ------------------------------------------------------------------
    # MarketStore protocol (append-only SQLite batches)
    # ------------------------------------------------------------------

    def _load_batches(self, scope: StoreScope, dataset: DatasetIdentity) -> tuple[Batch, ...]:
        cscope, dkey = _storage_key(scope, dataset)
        cache_key = (cscope, dkey)
        with self._lock:
            conn = self._connect()
            try:
                sig = conn.execute(
                    """
                    SELECT COALESCE(MAX(id), 0) AS max_id, COUNT(*) AS cnt
                    FROM monthly_batches
                    WHERE catalog_scope_key = ? AND dataset_key = ?
                    """,
                    (cscope, dkey),
                ).fetchone()
                max_id, cnt = int(sig["max_id"]), int(sig["cnt"])
                cached = self._batch_cache.get(cache_key)
                if cached is not None and cached[0] == max_id and cached[1] == cnt:
                    return cached[2]
                rows = conn.execute(
                    """
                    SELECT batch_json FROM monthly_batches
                    WHERE catalog_scope_key = ? AND dataset_key = ?
                    ORDER BY id ASC
                    """,
                    (cscope, dkey),
                ).fetchall()
            finally:
                conn.close()
            batches = tuple(parse_batch(json.loads(row["batch_json"])) for row in rows)
            self._batch_cache[cache_key] = (max_id, cnt, batches)
            return batches

    def history(self, scope: StoreScope, dataset: DatasetIdentity) -> tuple[Fact, ...]:
        checkpoint()
        with self._lock:
            return tuple(f for b in self._load_batches(scope, dataset) for f in b.facts)

    def commit_batch(self, scope: StoreScope, dataset: DatasetIdentity, batch: Batch) -> str:
        checkpoint()
        if batch.status != "succeeded":
            raise MarketStoreError("unsuccessful_batch_not_committed")
        cscope, dkey = _storage_key(scope, dataset)
        with self._lock:
            previous = self._load_batches(scope, dataset)
            originals = {r.sha256: r.payload for b in (*previous, batch) for r in b.originals}
            revisions = {f.revision_key: f for b in previous for f in b.facts}
            ranks = {
                (f.logical_key, f.available_at or f.ingested_at, f.ingested_at): f.value_json
                for b in previous
                for f in b.facts
            }
            for fact in batch.facts:
                rank = (fact.logical_key, fact.available_at or fact.ingested_at, fact.ingested_at)
                if rank in ranks and ranks[rank] != fact.value_json:
                    raise MarketStoreError("ambiguous_revision_order")
                ranks[rank] = fact.value_json
                if fact.metric not in dataset.metrics:
                    raise MarketStoreError("metric_outside_dataset_contract")
                if fact.raw_hash not in originals:
                    raise MarketStoreError("missing_original")
                existing = revisions.get(fact.revision_key)
                if existing is not None and existing != fact:
                    raise MarketStoreError("immutable_revision_conflict")
                revisions[fact.revision_key] = fact
            doc = batch_document(batch)
            b_digest = digest(canonical(doc))
            current = {digest(canonical(batch_document(b))) for b in previous}
            if b_digest not in current:
                checkpoint()
                conn = self._connect()
                try:
                    conn.execute(
                        """
                        INSERT INTO monthly_batches (
                            catalog_scope_key, dataset_key, batch_digest,
                            source_id, market, field, entitlement_scope, config_digest,
                            dataset_json, batch_json, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            cscope,
                            dkey,
                            b_digest,
                            scope.source,
                            dataset.asset,
                            dataset.metrics[0],
                            scope.entitlement_scope,
                            scope.config_digest,
                            canonical(asdict(dataset)).decode("utf-8"),
                            canonical(doc).decode("utf-8"),
                            datetime.now(UTC).isoformat(),
                        ),
                    )
                    conn.commit()
                finally:
                    conn.close()
                log.info(
                    "rsi_monthly_batch_committed",
                    market=dataset.asset,
                    field=dataset.metrics[0],
                    fact_count=len(batch.facts),
                )
            version = self.version(scope, dataset)
            record_committed(version)
            return version

    def version(self, scope: StoreScope, dataset: DatasetIdentity) -> str:
        checkpoint()
        cscope, dkey = _storage_key(scope, dataset)
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT batch_digest FROM monthly_batches
                    WHERE catalog_scope_key = ? AND dataset_key = ?
                    ORDER BY batch_digest ASC
                    """,
                    (cscope, dkey),
                ).fetchall()
            finally:
                conn.close()
            return digest(
                canonical(
                    {
                        "scope": asdict(scope),
                        "dataset": asdict(dataset),
                        "batches": [row["batch_digest"] for row in rows],
                    }
                )
            )

    def watermark(self, scope: StoreScope, dataset: DatasetIdentity) -> date | None:
        checkpoint()
        with self._lock:
            days = [f.business_date for b in self._load_batches(scope, dataset) for f in b.facts]
            return max(days) if days else None

    def read_range(
        self,
        scope: StoreScope,
        dataset: DatasetIdentity,
        start: date,
        end: date,
        *,
        as_of: datetime | None = None,
    ) -> ReadResult:
        day(start)
        day(end)
        instant(as_of, optional=True)
        if start > end:
            raise MarketStoreError("invalid_date_range")
        selected: dict[tuple, Fact] = {}
        for fact in self.history(scope, dataset):
            checkpoint()
            if not start <= fact.business_date <= end:
                continue
            if as_of is not None and (fact.available_at is None or fact.available_at > as_of):
                continue
            old = selected.get(fact.logical_key)
            rank = (fact.available_at or fact.ingested_at, fact.ingested_at)
            if old is not None:
                old_rank = (old.available_at or old.ingested_at, old.ingested_at)
                if rank == old_rank and old.value_json != fact.value_json:
                    raise MarketStoreError("ambiguous_revision_order")
                if rank < old_rank or (rank == old_rank and fact.identity > old.identity):
                    continue
            selected[fact.logical_key] = fact
        facts = tuple(selected[k] for k in sorted(selected))
        return ReadResult(facts, tuple(f.identity for f in facts if f.available_at is None), as_of)

    def find_gaps(
        self,
        scope: StoreScope,
        dataset: DatasetIdentity,
        expected_dates: tuple[date, ...],
        *,
        as_of: datetime | None = None,
    ) -> tuple[date, ...]:
        if (
            not isinstance(expected_dates, tuple)
            or not expected_dates
            or len(set(expected_dates)) != len(expected_dates)
        ):
            raise MarketStoreError("explicit_expected_dates_required")
        for value in expected_dates:
            day(value)
        result = self.read_range(
            scope, dataset, min(expected_dates), max(expected_dates), as_of=as_of
        )
        metrics: dict[date, set[str]] = {}
        for fact in result.facts:
            metrics.setdefault(fact.business_date, set()).add(fact.metric)
        explained = set()
        with self._lock:
            for batch in self._load_batches(scope, dataset):
                for proof in batch.coverage:
                    if proof.state != "unknown" and (
                        as_of is None
                        or (proof.available_at is not None and proof.available_at <= as_of)
                    ):
                        explained.add(proof.business_date)
        return tuple(
            sorted(
                d
                for d in expected_dates
                if d not in explained and not set(dataset.metrics).issubset(metrics.get(d, set()))
            )
        )

    def freeze(
        self,
        scope: StoreScope,
        dataset: DatasetIdentity,
        start: date,
        end: date,
        *,
        as_of: datetime | None = None,
    ) -> FrozenSnapshot:
        with self._lock:
            result = self.read_range(scope, dataset, start, end, as_of=as_of)
            batches = self._load_batches(scope, dataset)
            hashes = {f.raw_hash for f in result.facts}
            originals = {r.sha256: r for b in batches for r in b.originals if r.sha256 in hashes}
            coverage = {
                canonical(
                    {
                        "date": p.business_date.isoformat(),
                        "state": p.state,
                        "id": p.evidence_id,
                        "at": p.available_at.isoformat() if p.available_at else None,
                    }
                ): p
                for b in batches
                for p in b.coverage
                if start <= p.business_date <= end
                and (as_of is None or (p.available_at is not None and p.available_at <= as_of))
            }
            if not result.facts and not any(p.state != "unknown" for p in coverage.values()):
                raise MarketStoreError("cannot_freeze_empty_selection")
            checkpoint()
            payload = canonical(
                {
                    "scope": asdict(scope),
                    "dataset": asdict(dataset),
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "as_of": result.as_of.isoformat() if result.as_of else None,
                    "pit_complete": result.pit_complete
                    and all(p.available_at is not None for p in coverage.values()),
                    "batch": batch_document(
                        Batch(
                            result.facts,
                            tuple(originals[k] for k in sorted(originals)),
                            tuple(coverage[k] for k in sorted(coverage)),
                        )
                    ),
                }
            )
            return FrozenSnapshot(payload, digest(payload))

    def export_restore(self, scope: StoreScope, content: bytes) -> FrozenSnapshot:
        frozen = FrozenSnapshot.load(content)
        document = json.loads(frozen.payload)
        if document["scope"] != asdict(scope) or "input_scopes" in document:
            raise MarketStoreError("restore_scope_mismatch")
        dataset = DatasetIdentity(
            **{**document["dataset"], "metrics": tuple(document["dataset"]["metrics"])}
        )
        self.commit_batch(scope, dataset, parse_batch(document["batch"]))
        return frozen

    # ------------------------------------------------------------------
    # Explicit operator ingestion & provenance receipt ledger
    # ------------------------------------------------------------------

    def ingest_monthly_observations(
        self,
        *,
        market: str,
        source_id: str,
        source_origin: str,
        observations: list[dict[str, Any]],
        provenance_mode: Literal["realtime_captured", "historical_vintage"] = "realtime_captured",
        vintage_grade: str | None = None,
        source_version: str = "v1",
        post_hoc_export_unverified: bool = False,
        post_hoc_acknowledged: bool = False,
        acknowledgement_reason: str = "",
        raw_payload: bytes | None = None,
        entitlement_scope: str = _SHARED_ENTITLEMENT_DEFAULT,
        market_code: str = "CN",
        units: str = "ratio",
        adjustment: str = "none",
        factor_contract: str = "raw",
        capability: str = "valuation",
        ingested_at: datetime | None = None,
        recorded_at: datetime | None = None,
    ) -> dict[str, Any]:
        """Explicitly ingest monthly observations with immutable provenance receipts.

        Each observation dict must carry:
          - `period`: "YYYY-MM"
          - `observed_trading_date`: "YYYY-MM-DD" or `date` (`<= calendar_month_end(period)`)
          - `available_at`: aware UTC ISO timestamp or `datetime` (`<= end of period`)
          - `values`: dict[field_name, float | int | None] (None entries are omitted, never forward-filled)
        """
        identifier(source_id)
        if source_id.strip().casefold() == "auto":
            raise MarketStoreError("auto_source_forbidden")
        identifier(source_version)
        if not isinstance(market, str) or not _MARKET_RE.fullmatch(market):
            raise MarketStoreError("invalid_market")
        if not isinstance(source_origin, str) or not source_origin.strip():
            raise MarketStoreError("source_origin_required")
        if provenance_mode not in PROVENANCE_MODES:
            raise MarketStoreError("invalid_provenance_mode")
        resolved_grade = vintage_grade or (
            "realtime_captured"
            if provenance_mode == "realtime_captured"
            else (
                "post_hoc_export_unverified"
                if post_hoc_export_unverified
                else "immutable_exchange_close"
            )
        )
        if resolved_grade not in VINTAGE_GRADES:
            raise MarketStoreError("invalid_vintage_grade")
        if provenance_mode == "realtime_captured" and (
            resolved_grade != "realtime_captured" or post_hoc_export_unverified
        ):
            raise MarketStoreError("realtime_cannot_be_post_hoc")
        if (
            provenance_mode == "historical_vintage"
            and resolved_grade not in HISTORICAL_VINTAGE_GRADES
        ):
            raise MarketStoreError("invalid_historical_vintage_grade")

        is_post_hoc = bool(
            post_hoc_export_unverified or resolved_grade == "post_hoc_export_unverified"
        )
        clean_ack_reason = (
            acknowledgement_reason.strip() if isinstance(acknowledgement_reason, str) else ""
        )
        if post_hoc_acknowledged and (not is_post_hoc or not clean_ack_reason):
            raise MarketStoreError("acknowledgement_reason_required")

        now_utc = datetime.now(UTC)
        true_ingested = _utc(ingested_at) if ingested_at is not None else now_utc
        true_recorded = (
            _utc(recorded_at) if recorded_at is not None else max(true_ingested, now_utc)
        )
        if true_recorded < true_ingested:
            raise MarketStoreError("recorded_before_ingested")

        if not isinstance(observations, list) or not observations:
            raise MarketStoreError("empty_observations")

        raw_bytes = (
            raw_payload
            if raw_payload is not None
            else canonical(
                {
                    "market": market,
                    "source_id": source_id,
                    "source_origin": source_origin.strip(),
                    "source_version": source_version,
                    "provenance_mode": provenance_mode,
                    "vintage_grade": resolved_grade,
                    "observations": [
                        {
                            "period": obs["period"],
                            "observed_trading_date": (
                                obs["observed_trading_date"].isoformat()
                                if isinstance(obs["observed_trading_date"], date)
                                else str(obs["observed_trading_date"])
                            ),
                            "available_at": (
                                _utc(obs["available_at"]).isoformat()
                                if isinstance(obs["available_at"], datetime)
                                else str(obs["available_at"])
                            ),
                            "values": obs["values"],
                        }
                        for obs in observations
                    ],
                }
            )
        )
        raw = RawOriginal(raw_bytes)
        config_dig = default_config_digest(source_id, market, entitlement_scope)
        operator_scope = StoreScope("operator_ingest", entitlement_scope, source_id, config_dig)

        by_field: dict[str, list[tuple[Fact, date, datetime, datetime, datetime]]] = {}
        seen_periods: set[str] = set()
        for obs in observations:
            period = obs.get("period")
            if not isinstance(period, str):
                raise MarketStoreError("invalid_period")
            business_date = calendar_month_end(period)
            if period in seen_periods:
                raise MarketStoreError("duplicate_period_in_batch")
            seen_periods.add(period)

            raw_obs_date = obs.get("observed_trading_date")
            obs_date = (
                raw_obs_date
                if isinstance(raw_obs_date, date) and not isinstance(raw_obs_date, datetime)
                else date.fromisoformat(str(raw_obs_date))
            )
            if (
                obs_date > business_date
                or obs_date.year != business_date.year
                or obs_date.month != business_date.month
            ):
                raise MarketStoreError("observed_date_out_of_period")

            raw_avail = obs.get("available_at")
            avail = (
                _utc(raw_avail)
                if isinstance(raw_avail, datetime)
                else _utc(datetime.fromisoformat(str(raw_avail)))
            )
            period_cutoff = datetime.combine(business_date, time.max, UTC)
            if avail > period_cutoff or avail.date() < obs_date:
                raise MarketStoreError("available_at_out_of_period")
            if avail > true_ingested:
                raise MarketStoreError("availability_after_ingestion")
            if provenance_mode == "realtime_captured" and (
                true_ingested > period_cutoff or true_recorded > period_cutoff
            ):
                raise MarketStoreError("realtime_capture_after_cutoff")

            values = obs.get("values")
            if not isinstance(values, dict):
                raise MarketStoreError("invalid_observation_values")
            for field, val in values.items():
                if val is None:
                    continue
                if not isinstance(field, str) or not _FIELD_RE.fullmatch(field):
                    raise MarketStoreError("invalid_field")
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not isfinite(val):
                    raise MarketStoreError("invalid_numeric_value")
                fact = Fact(
                    metric=field,
                    business_date=business_date,
                    period="monthly",
                    value_json=json.dumps(val),
                    available_at=avail,
                    ingested_at=true_ingested,
                    source_version=source_version,
                    raw_hash=raw.sha256,
                )
                by_field.setdefault(field, []).append(
                    (fact, obs_date, avail, true_ingested, true_recorded)
                )

        if not by_field:
            raise MarketStoreError("no_non_null_values")

        ruleset = (
            REALTIME_CAPTURED_RULESET
            if provenance_mode == "realtime_captured"
            else HISTORICAL_VINTAGE_RULESET
        )
        summary_fields: dict[str, dict[str, Any]] = {}
        with self._lock:
            for field, items in sorted(by_field.items()):
                dataset = monthly_dataset_identity(
                    market=market,
                    field=field,
                    market_code=market_code,
                    units=units,
                    adjustment=adjustment,
                    factor_contract=factor_contract,
                    capability=capability,
                )
                facts = tuple(item[0] for item in items)
                version = self.commit_batch(operator_scope, dataset, Batch(facts, (raw,)))
                cscope, dkey = _storage_key(operator_scope, dataset)
                conn = self._connect()
                try:
                    for fact, obs_date, avail, ing, rec in items:
                        fact_version = digest(canonical([fact.identity]))
                        val_ref = digest(
                            canonical(
                                [
                                    ruleset,
                                    fact_version,
                                    raw.sha256,
                                    ing.isoformat(),
                                    rec.isoformat(),
                                    provenance_mode,
                                    resolved_grade,
                                    source_origin.strip(),
                                    obs_date.isoformat(),
                                    is_post_hoc,
                                    bool(post_hoc_acknowledged),
                                    clean_ack_reason,
                                ]
                            )
                        )
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO monthly_receipts (
                                catalog_scope_key, dataset_key, target_period, version,
                                recorded_at, captured_at, capture_ref, validated_at,
                                validation_ref, ruleset, accepted,
                                provenance_mode, vintage_grade, source_origin,
                                observed_trading_date, available_at, ingested_at,
                                post_hoc_export_unverified, post_hoc_acknowledged,
                                acknowledgement_reason
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                cscope,
                                dkey,
                                fact.business_date.isoformat(),
                                fact_version,
                                rec.isoformat(),
                                ing.isoformat(),
                                raw.sha256,
                                rec.isoformat(),
                                val_ref,
                                ruleset,
                                1,
                                provenance_mode,
                                resolved_grade,
                                source_origin.strip(),
                                obs_date.isoformat(),
                                avail.isoformat(),
                                ing.isoformat(),
                                1 if is_post_hoc else 0,
                                1 if post_hoc_acknowledged else 0,
                                clean_ack_reason,
                            ),
                        )
                    conn.commit()
                finally:
                    conn.close()
                periods_sorted = sorted(f.business_date.isoformat()[:7] for f in facts)
                summary_fields[field] = {
                    "count": len(facts),
                    "start_month": periods_sorted[0],
                    "end_month": periods_sorted[-1],
                    "dataset_key": dkey,
                    "store_version": version,
                }

        log.info(
            "rsi_monthly_ingested",
            market=market,
            source_id=source_id,
            provenance_mode=provenance_mode,
            vintage_grade=resolved_grade,
            fields=sorted(summary_fields),
        )
        return {
            "market": market,
            "source_id": source_id,
            "source_origin": source_origin.strip(),
            "source_version": source_version,
            "provenance_mode": provenance_mode,
            "vintage_grade": resolved_grade,
            "post_hoc_export_unverified": is_post_hoc,
            "post_hoc_acknowledged": bool(post_hoc_acknowledged),
            "ingested_at": true_ingested.isoformat(),
            "recorded_at": true_recorded.isoformat(),
            "raw_sha256": raw.sha256,
            "fields": summary_fields,
        }

    # ------------------------------------------------------------------
    # Account-scoped binding registry
    # ------------------------------------------------------------------

    def grant_binding(
        self,
        owner: str,
        market: str,
        *,
        role: Literal["original", "target"] = "original",
        source_id: str,
        fields: tuple[str, ...] | list[str] = ("pb", "volatility"),
        provenance_mode: Literal["realtime_captured", "historical_vintage"] = "realtime_captured",
        allow_post_hoc_acknowledged: bool = False,
        granted_by: str = "operator",
        entitlement_scope: str = _SHARED_ENTITLEMENT_DEFAULT,
        market_code: str = "CN",
        units: str = "ratio",
        adjustment: str = "none",
        factor_contract: str = "raw",
        capability: str = "valuation",
    ) -> dict[str, Any]:
        """Grant or reactivate an account-scoped monthly binding. Rejects `local_primary`."""
        clean_owner = _validate_owner(owner)
        if role not in _ROLES:
            raise MarketStoreError("invalid_binding_role")
        if not isinstance(market, str) or not _MARKET_RE.fullmatch(market):
            raise MarketStoreError("invalid_market")
        identifier(source_id)
        if source_id.strip().casefold() == "auto":
            raise MarketStoreError("auto_source_forbidden")
        if provenance_mode not in PROVENANCE_MODES:
            raise MarketStoreError("invalid_provenance_mode")
        if provenance_mode != "historical_vintage" and allow_post_hoc_acknowledged:
            raise MarketStoreError("post_hoc_only_in_historical_vintage")
        clean_fields = tuple(dict.fromkeys(fields))
        if not clean_fields or any(
            not isinstance(f, str) or not _FIELD_RE.fullmatch(f) for f in clean_fields
        ):
            raise MarketStoreError("invalid_fields")
        identifier(granted_by)
        identifier(entitlement_scope)

        config_dig = default_config_digest(source_id, market, entitlement_scope)
        scope = StoreScope(clean_owner, entitlement_scope, source_id, config_dig)
        cscope = digest(
            canonical(
                {
                    "entitlement_scope": entitlement_scope,
                    "source": source_id,
                    "config_digest": config_dig,
                }
            )
        )
        now_iso = datetime.now(UTC).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                conn.execute(
                    """
                    INSERT INTO monthly_bindings (
                        owner, market, role, source_id, entitlement_scope, config_digest,
                        scope_key, catalog_scope_key, fields_json,
                        market_code, units, adjustment, factor_contract, capability,
                        provenance_mode, allow_post_hoc_acknowledged, active,
                        granted_by, granted_at, revoked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, NULL)
                    ON CONFLICT(owner, market, role) DO UPDATE SET
                        source_id = excluded.source_id,
                        entitlement_scope = excluded.entitlement_scope,
                        config_digest = excluded.config_digest,
                        scope_key = excluded.scope_key,
                        catalog_scope_key = excluded.catalog_scope_key,
                        fields_json = excluded.fields_json,
                        market_code = excluded.market_code,
                        units = excluded.units,
                        adjustment = excluded.adjustment,
                        factor_contract = excluded.factor_contract,
                        capability = excluded.capability,
                        provenance_mode = excluded.provenance_mode,
                        allow_post_hoc_acknowledged = excluded.allow_post_hoc_acknowledged,
                        active = 1,
                        granted_by = excluded.granted_by,
                        granted_at = excluded.granted_at,
                        revoked_at = NULL
                    """,
                    (
                        clean_owner,
                        market,
                        role,
                        source_id,
                        entitlement_scope,
                        config_dig,
                        scope.key,
                        cscope,
                        json.dumps(list(clean_fields)),
                        market_code,
                        units,
                        adjustment,
                        factor_contract,
                        capability,
                        provenance_mode,
                        1 if allow_post_hoc_acknowledged else 0,
                        granted_by,
                        now_iso,
                    ),
                )
                conn.commit()
            finally:
                conn.close()
        log.info(
            "rsi_monthly_binding_granted",
            owner=clean_owner,
            market=market,
            role=role,
            provenance_mode=provenance_mode,
        )
        return self.get_binding(clean_owner, market, role=role) or {}

    def revoke_binding(
        self,
        owner: str,
        market: str,
        *,
        role: Literal["original", "target"] = "original",
    ) -> dict[str, Any]:
        """Revoke an account-scoped monthly binding immediately."""
        clean_owner = _validate_owner(owner)
        if role not in _ROLES:
            raise MarketStoreError("invalid_binding_role")
        now_iso = datetime.now(UTC).isoformat()
        with self._lock:
            conn = self._connect()
            try:
                cur = conn.execute(
                    """
                    UPDATE monthly_bindings
                    SET active = 0, revoked_at = ?
                    WHERE owner = ? AND market = ? AND role = ?
                    """,
                    (now_iso, clean_owner, market, role),
                )
                conn.commit()
                changed = cur.rowcount
            finally:
                conn.close()
        log.info("rsi_monthly_binding_revoked", owner=clean_owner, market=market, role=role)
        return {
            "owner": clean_owner,
            "market": market,
            "role": role,
            "revoked": changed > 0,
            "revoked_at": now_iso if changed > 0 else None,
        }

    def _row_to_binding_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "owner": row["owner"],
            "market": row["market"],
            "role": row["role"],
            "source_id": row["source_id"],
            "entitlement_scope": row["entitlement_scope"],
            "config_digest": row["config_digest"],
            "scope_key": row["scope_key"],
            "catalog_scope_key": row["catalog_scope_key"],
            "fields": json.loads(row["fields_json"]),
            "market_code": row["market_code"],
            "units": row["units"],
            "adjustment": row["adjustment"],
            "factor_contract": row["factor_contract"],
            "capability": row["capability"],
            "provenance_mode": row["provenance_mode"],
            "allow_post_hoc_acknowledged": bool(row["allow_post_hoc_acknowledged"]),
            "active": bool(row["active"]),
            "granted_by": row["granted_by"],
            "granted_at": row["granted_at"],
            "revoked_at": row["revoked_at"],
        }

    def get_binding(
        self,
        owner: str,
        market: str,
        *,
        role: Literal["original", "target"] = "original",
    ) -> dict[str, Any] | None:
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    """
                    SELECT * FROM monthly_bindings
                    WHERE owner = ? AND market = ? AND role = ?
                    """,
                    (owner, market, role),
                ).fetchone()
            finally:
                conn.close()
        return self._row_to_binding_dict(row) if row is not None else None

    def list_bindings(
        self,
        *,
        owner: str | None = None,
        market: str | None = None,
        role: str | None = None,
        active_only: bool = True,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if owner is not None:
            clauses.append("owner = ?")
            params.append(owner)
        if market is not None:
            clauses.append("market = ?")
            params.append(market)
        if role is not None:
            clauses.append("role = ?")
            params.append(role)
        if active_only:
            clauses.append("active = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    f"SELECT * FROM monthly_bindings {where} ORDER BY owner, role, market",
                    params,
                ).fetchall()
            finally:
                conn.close()
        return [self._row_to_binding_dict(r) for r in rows]

    def _is_active_binding(
        self,
        owner: str,
        market: str,
        role: str,
        scope: StoreScope,
        field: str,
    ) -> bool:
        if not owner or owner == "local_primary":
            return False
        binding = self.get_binding(owner, market, role=role)  # type: ignore[arg-type]
        if binding is None or not binding["active"]:
            return False
        return (
            binding["scope_key"] == scope.key
            and binding["source_id"] == scope.source
            and binding["entitlement_scope"] == scope.entitlement_scope
            and binding["config_digest"] == scope.config_digest
            and field in binding["fields"]
        )

    def can_read_scope_keys(
        self,
        owner: str,
        reader: MonthlyReadinessBinding,
        field: str,
        stored_keys: set[tuple[str, str]],
        target_market: str | None,
    ) -> bool:
        """Allow an independently authorized reviewer to read a frozen snapshot
        when both accounts are bound to the exact same underlying catalog scope
        and dataset identity, and `owner`'s binding is currently active."""
        if not owner or owner == "local_primary":
            return False
        if len(stored_keys) != 1:
            return False
        stored_scope_key, stored_dataset_key = next(iter(stored_keys))
        if stored_dataset_key != reader.dataset.key:
            return False
        role = "target" if target_market is not None else "original"
        if not self._is_active_binding(owner, reader.dataset.asset, role, reader.scope, field):
            return False
        owner_catalog = _storage_key(reader.scope, reader.dataset)[0]
        with self._lock:
            conn = self._connect()
            try:
                row = conn.execute(
                    """
                    SELECT catalog_scope_key, market, role
                    FROM monthly_bindings
                    WHERE scope_key = ?
                    LIMIT 1
                    """,
                    (stored_scope_key,),
                ).fetchone()
            finally:
                conn.close()
        if row is None:
            return False
        return (
            row["catalog_scope_key"] == owner_catalog
            and row["market"] == reader.dataset.asset
            and row["role"] == role
        )

    def _lookup_receipts(
        self,
        scope: StoreScope,
        dataset: DatasetIdentity,
        key: EvidenceKey,
        cutoff: datetime,
    ) -> tuple[RecordedValidation, ...]:
        cscope, dkey = _storage_key(scope, dataset)
        limit = _utc(cutoff)
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT * FROM monthly_receipts
                    WHERE catalog_scope_key = ?
                      AND dataset_key = ?
                      AND target_period = ?
                      AND version = ?
                      AND provenance_mode = 'realtime_captured'
                    ORDER BY id ASC
                    """,
                    (cscope, dkey, key.target_period.isoformat(), key.version),
                ).fetchall()
            finally:
                conn.close()
        out: list[RecordedValidation] = []
        for row in rows:
            recorded = _utc(datetime.fromisoformat(row["recorded_at"]))
            if recorded > limit:
                continue
            evidence = ReadinessEvidence(
                key=key,
                captured_at=_utc(datetime.fromisoformat(row["captured_at"])),
                capture_ref=row["capture_ref"],
                validated_at=_utc(datetime.fromisoformat(row["validated_at"])),
                validation_ref=row["validation_ref"],
                ruleset=row["ruleset"],
                accepted=bool(row["accepted"]),
            )
            out.append(RecordedValidation(recorded, evidence))
        return tuple(out)

    def _row_to_provenance(self, key: EvidenceKey, row: sqlite3.Row) -> MonthlyProvenance:
        return MonthlyProvenance(
            key=key,
            provenance_mode=row["provenance_mode"],
            vintage_grade=row["vintage_grade"],
            source_origin=row["source_origin"],
            observed_trading_date=date.fromisoformat(row["observed_trading_date"]),
            available_at=_utc(datetime.fromisoformat(row["available_at"])),
            ingested_at=_utc(datetime.fromisoformat(row["ingested_at"])),
            captured_at=_utc(datetime.fromisoformat(row["captured_at"])),
            validated_at=_utc(datetime.fromisoformat(row["validated_at"])),
            recorded_at=_utc(datetime.fromisoformat(row["recorded_at"])),
            capture_ref=row["capture_ref"],
            validation_ref=row["validation_ref"],
            ruleset=row["ruleset"],
            accepted=bool(row["accepted"]),
            post_hoc_export_unverified=bool(row["post_hoc_export_unverified"]),
            post_hoc_acknowledged=bool(row["post_hoc_acknowledged"]),
            acknowledgement_reason=row["acknowledgement_reason"] or "",
        )

    def _lookup_realtime_provenance(
        self,
        scope: StoreScope,
        dataset: DatasetIdentity,
        key: EvidenceKey,
        cutoff: datetime,
    ) -> MonthlyProvenance | None:
        cscope, dkey = _storage_key(scope, dataset)
        limit = _utc(cutoff)
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT * FROM monthly_receipts
                    WHERE catalog_scope_key = ?
                      AND dataset_key = ?
                      AND target_period = ?
                      AND version = ?
                      AND provenance_mode = 'realtime_captured'
                    ORDER BY id ASC
                    """,
                    (cscope, dkey, key.target_period.isoformat(), key.version),
                ).fetchall()
            finally:
                conn.close()
        selected: tuple[datetime, MonthlyProvenance] | None = None
        for row in rows:
            recorded = _utc(datetime.fromisoformat(row["recorded_at"]))
            if recorded > limit:
                continue
            prov = self._row_to_provenance(key, row)
            if selected is None or recorded >= selected[0]:
                selected = (recorded, prov)
        return selected[1] if selected is not None else None

    def _lookup_provenance(
        self,
        scope: StoreScope,
        dataset: DatasetIdentity,
        key: EvidenceKey,
        _cutoff: datetime,
    ) -> MonthlyProvenance | None:
        cscope, dkey = _storage_key(scope, dataset)
        with self._lock:
            conn = self._connect()
            try:
                rows = conn.execute(
                    """
                    SELECT * FROM monthly_receipts
                    WHERE catalog_scope_key = ?
                      AND dataset_key = ?
                      AND target_period = ?
                      AND version = ?
                      AND provenance_mode = 'historical_vintage'
                    ORDER BY id DESC
                    """,
                    (cscope, dkey, key.target_period.isoformat(), key.version),
                ).fetchall()
            finally:
                conn.close()
        if not rows:
            return None
        return self._row_to_provenance(key, rows[0])

    def resolve_binding(
        self,
        owner: str,
        field: str,
        *,
        target_market: str | None = None,
        market_hint: str | None = None,
    ) -> MonthlyReadinessBinding | None:
        """Resolve an active, live-reauthorized `MonthlyReadinessBinding` for `(owner, field)`."""
        if not isinstance(owner, str) or not owner.strip() or owner.strip() == "local_primary":
            return None
        if not isinstance(field, str) or not _FIELD_RE.fullmatch(field):
            return None
        role: Literal["original", "target"] = "target" if target_market is not None else "original"
        candidates = [
            b
            for b in self.list_bindings(
                owner=owner.strip(),
                market=target_market,
                role=role,
                active_only=True,
            )
            if field in b["fields"]
        ]
        if not candidates:
            return None
        if len(candidates) > 1:
            if market_hint:
                candidates = [b for b in candidates if b["market"] == market_hint]
            if len(candidates) != 1:
                log.warning(
                    "rsi_monthly_ambiguous_binding",
                    owner=owner.strip(),
                    role=role,
                    field=field,
                )
                return None
        entry = candidates[0]
        scope = StoreScope(
            owner_id=entry["owner"],
            entitlement_scope=entry["entitlement_scope"],
            source=entry["source_id"],
            config_digest=entry["config_digest"],
        )
        dataset = monthly_dataset_identity(
            market=entry["market"],
            field=field,
            market_code=entry["market_code"],
            units=entry["units"],
            adjustment=entry["adjustment"],
            factor_contract=entry["factor_contract"],
            capability=entry["capability"],
        )
        bound_market = entry["market"]
        bound_role = entry["role"]

        def authorize_store(actor: str, req_scope: StoreScope, action: str) -> bool:
            if action != "read":
                return False
            return self._is_active_binding(actor, bound_market, bound_role, req_scope, field)

        def authorize_policy(actor: str, req_scope: StoreScope, req_ds: DatasetIdentity) -> bool:
            return req_ds == dataset and self._is_active_binding(
                actor, bound_market, bound_role, req_scope, field
            )

        service = MarketStoreService(self, authorize_store)
        return MonthlyReadinessBinding(
            actor=entry["owner"],
            scope=scope,
            dataset=dataset,
            store=service,
            authorize=authorize_policy,
            receipts=lambda key, cutoff: self._lookup_receipts(scope, dataset, key, cutoff),
            provenance_mode=entry["provenance_mode"],
            provenance_lookup=lambda key, cutoff: self._lookup_provenance(
                scope, dataset, key, cutoff
            ),
            realtime_provenance_lookup=lambda key, cutoff: self._lookup_realtime_provenance(
                scope, dataset, key, cutoff
            ),
            allow_post_hoc_acknowledged=bool(entry["allow_post_hoc_acknowledged"]),
            monthly_store=self,
        )

    def status(self) -> dict[str, Any]:
        """Return read-only operational summary of stored datasets and account bindings."""
        with self._lock:
            conn = self._connect()
            try:
                receipt_rows = conn.execute("""
                    SELECT
                        b.market,
                        b.field,
                        b.source_id,
                        r.provenance_mode,
                        r.vintage_grade,
                        r.post_hoc_export_unverified,
                        r.post_hoc_acknowledged,
                        COUNT(DISTINCT r.target_period) AS period_count,
                        MIN(r.target_period) AS min_period,
                        MAX(r.target_period) AS max_period
                    FROM monthly_receipts r
                    JOIN (
                        SELECT DISTINCT catalog_scope_key, dataset_key, market, field, source_id
                        FROM monthly_batches
                    ) b
                      ON b.catalog_scope_key = r.catalog_scope_key
                     AND b.dataset_key = r.dataset_key
                    GROUP BY
                        b.market, b.field, b.source_id,
                        r.provenance_mode, r.vintage_grade,
                        r.post_hoc_export_unverified, r.post_hoc_acknowledged
                    ORDER BY b.market, b.field, b.source_id
                    """).fetchall()
            finally:
                conn.close()
        datasets = [
            {
                "market": row["market"],
                "field": row["field"],
                "source_id": row["source_id"],
                "provenance_mode": row["provenance_mode"],
                "vintage_grade": row["vintage_grade"],
                "post_hoc_export_unverified": bool(row["post_hoc_export_unverified"]),
                "post_hoc_acknowledged": bool(row["post_hoc_acknowledged"]),
                "period_count": int(row["period_count"]),
                "start_month": str(row["min_period"])[:7],
                "end_month": str(row["max_period"])[:7],
            }
            for row in receipt_rows
        ]
        return {
            "db_path": str(self.db_path),
            "exists": self.db_path.is_file(),
            "datasets": datasets,
            "bindings": self.list_bindings(active_only=False),
        }
