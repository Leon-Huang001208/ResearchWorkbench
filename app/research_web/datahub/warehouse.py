"""Reviewed dataset bindings between DataHub and the independently authorized store.

Bindings are trusted host adapters, never executable declarations supplied by a
browser or plugin. No calendar, units or publication time is inferred here.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime

from core.observability import get_logger

from ..market_store import (
    Batch,
    DatasetIdentity,
    InMemoryMarketStore,
    MarketStoreError,
    MarketStoreService,
    PostgresMarketStore,
    ReadResult,
    StoreScope,
)
from ..market_store.models import parse_batch
from .contracts import BusinessQuery
from .planning import Plan, merge_gaps, plan_queries, plannable
from .providers import MAX_QUERY_BYTES, Result
from .recorded_facts import RecordedFacts

log = get_logger(__name__)


@dataclass(frozen=True)
class WarehouseBinding:
    actor: str
    scope: StoreScope
    dataset: DatasetIdentity
    expected_dates: tuple[date, ...]
    normalize: Callable[[Result, ReadResult], Batch | None]
    source_url: str = ""
    render: Callable[[Batch], list[dict]] | None = None
    field_metadata: dict | None = None
    source_metadata: Callable[[Batch], dict] | None = None


class WarehouseBridge:
    def __init__(self, service: MarketStoreService, binding: Callable):
        if not callable(binding):
            raise MarketStoreError("warehouse_binding_required")
        self.service, self.binding = service, binding

    def _context(self, query, source, configuration_digest):
        context = self.binding(query, source, configuration_digest)
        if context is None:
            return None
        if (
            not isinstance(context, WarehouseBinding)
            or context.scope.source != source
            or context.scope.config_digest != configuration_digest
            or context.dataset.capability != query.capability
            or (
                query.parameters.get("asset") is not None
                and context.dataset.asset != query.parameters["asset"]
            )
        ):
            log.warning("datahub_warehouse_binding_rejected", source=source)
            raise MarketStoreError("warehouse_binding_mismatch")
        return context

    @staticmethod
    def _window(query):
        parameters = query.parameters
        if parameters.get("start_date") and parameters.get("end_date"):
            start, end = date.fromisoformat(parameters["start_date"]), date.fromisoformat(
                parameters["end_date"]
            )
        elif parameters.get("periods"):
            periods = tuple(date.fromisoformat(value) for value in parameters["periods"])
            start, end = min(periods), max(periods)
        else:
            return None
        if start > end:
            raise MarketStoreError("invalid_date_range")
        return start, end

    def missing_queries(self, query: BusinessQuery, source: str, configuration_digest: str):
        """Plan raw daily gaps from the authoritative calendar, never a max-date watermark.

        Refresh explicitly re-fetches the requested window to discover revisions.
        Excessively fragmented gaps collapse to one bounded range rather than
        generating an unbounded number of vendor calls.
        """
        # One predicate owns this decision; see planning.plannable.
        if not plannable(query):
            return None
        context = self._context(query, source, configuration_digest)
        window = self._window(query)
        if context is None or window is None or not context.expected_dates:
            return None
        expected = tuple(sorted(context.expected_dates))
        if any(not window[0] <= day <= window[1] for day in expected):
            raise MarketStoreError("warehouse_calendar_outside_request")
        gaps = set(self.service.find_gaps(context.actor, context.scope, context.dataset, expected))
        ranges = merge_gaps(expected, gaps)
        return plan_queries(query, Plan(gaps=ranges), source)

    def _recorded_facts_metadata(
        self,
        context: WarehouseBinding,
        batch: Batch,
        start: date,
        end: date,
        *,
        as_of: datetime | None,
    ) -> dict:
        """Collect authoritative recorded-fact provenance & version metadata via `RecordedFacts`."""
        backend = getattr(self.service, "_store", None)
        dataset_version = self.service.version(context.actor, context.scope, context.dataset)
        cutoff = as_of.astimezone(UTC) if as_of is not None else datetime.now(UTC)
        if not isinstance(backend, (InMemoryMarketStore, PostgresMarketStore)):
            return {
                "engine": "recorded_facts_v1",
                "dataset_version": dataset_version,
                "as_of": cutoff.isoformat(),
                "verified_periods": [],
                "verified_fact_count": 0,
                "fact_identities": [],
                "source_versions": sorted({fact.source_version for fact in batch.facts}),
                "latest_available_at": None,
                "latest_ingested_at": None,
                "revision_order": "available_at_desc_ingested_at_desc",
            }
        self.service.require_read_access(context.actor, context.scope)
        reader = RecordedFacts(backend)
        periods = sorted({fact.business_date for fact in batch.facts})
        if start == end:
            check_periods = [start]
        elif len(periods) <= 10:
            check_periods = periods
        else:
            check_periods = [periods[0], periods[-1]]
        verified_facts = []
        for period in check_periods:
            snapshot = reader.read_range(
                context.scope, context.dataset, period, period, as_of=cutoff
            )
            verified_facts.extend(snapshot.facts)
        available_times = [f.available_at for f in verified_facts if f.available_at is not None]
        ingested_times = [f.ingested_at for f in verified_facts]
        source_versions = sorted(
            {f.source_version for f in verified_facts} | {f.source_version for f in batch.facts}
        )
        return {
            "engine": "recorded_facts_v1",
            "dataset_version": dataset_version,
            "as_of": cutoff.isoformat(),
            "verified_periods": [p.isoformat() for p in check_periods],
            "verified_fact_count": len(verified_facts),
            "fact_identities": [f.identity for f in verified_facts],
            "source_versions": source_versions,
            "latest_available_at": max(available_times).isoformat() if available_times else None,
            "latest_ingested_at": max(ingested_times).isoformat() if ingested_times else None,
            "revision_order": "available_at_desc_ingested_at_desc",
        }

    def read_recorded_facts(
        self,
        query: BusinessQuery,
        source: str,
        configuration_digest: str,
        *,
        period: date | None = None,
        as_of: datetime | None = None,
    ) -> ReadResult | None:
        """Read authoritative single-period recorded facts with pre/post grant checks."""
        context = self._context(query, source, configuration_digest)
        window = self._window(query)
        if context is None or window is None:
            return None
        target_period = period or window[1]
        if period is None and window[0] != window[1]:
            raise MarketStoreError("single_period_required")
        backend = getattr(self.service, "_store", None)
        if not isinstance(backend, (InMemoryMarketStore, PostgresMarketStore)):
            raise MarketStoreError("unsupported_readiness_backend")
        cutoff = (as_of or query.as_of or datetime.now(UTC)).astimezone(UTC)
        self.service.require_read_access(context.actor, context.scope)
        result = RecordedFacts(backend).read_range(
            context.scope, context.dataset, target_period, target_period, as_of=cutoff
        )
        self.service.require_read_access(context.actor, context.scope)
        return result

    def read(self, query: BusinessQuery, source: str, configuration_digest: str) -> Result | None:
        context = self._context(query, source, configuration_digest)
        window = self._window(query)
        if context is None or window is None or not context.expected_dates:
            return None
        start, end = window
        if any(not start <= value <= end for value in context.expected_dates):
            raise MarketStoreError("warehouse_calendar_outside_request")
        gaps = self.service.find_gaps(
            context.actor, context.scope, context.dataset, context.expected_dates, as_of=query.as_of
        )
        if gaps:
            return None
        frozen = self.service.freeze(
            context.actor, context.scope, context.dataset, start, end, as_of=query.as_of
        )
        if len(frozen.payload) > MAX_QUERY_BYTES:
            raise MarketStoreError("warehouse_window_too_large")
        document = json.loads(frozen.payload)
        if query.as_of is not None and not document["pit_complete"]:
            return None
        batch = parse_batch(document["batch"])
        recorded_meta = self._recorded_facts_metadata(context, batch, start, end, as_of=query.as_of)
        grouped: dict[tuple, dict] = {}
        for fact in batch.facts:
            key = (fact.business_date, fact.period, fact.dimensions)
            row = grouped.setdefault(
                key,
                {
                    "date": fact.business_date.isoformat(),
                    "period": fact.period,
                    **dict(fact.dimensions),
                },
            )
            row[fact.metric] = fact.value
        rows = [grouped[key] for key in sorted(grouped)]
        if context.render is not None:
            rows = context.render(batch)
        if query.capability == "market_bars":
            for row in rows:
                if row.get("asset", context.dataset.asset) != context.dataset.asset:
                    raise MarketStoreError("warehouse_fact_identity_mismatch")
                row["asset"] = context.dataset.asset
                if context.render is None and "adjustment" in query.parameters:
                    row.setdefault("adjustment", query.parameters["adjustment"])
        result = Result(
            rows=rows,
            raw=[frozen.export()],
            source_url=context.source_url,
            status="complete" if rows else "empty",
            provider_total=len(rows),
            pagination_complete=True,
            provider_id=source,
            fields=context.field_metadata
            or {metric: {"unit": context.dataset.units} for metric in context.dataset.metrics},
            as_of=query.as_of.isoformat() if query.as_of else None,
            metadata={
                **(context.source_metadata(batch) if context.source_metadata else {}),
                "warehouse_hit": True,
                "warehouse_snapshot_sha256": frozen.digest,
                "warehouse_scope_digest": context.scope.key,
                "warehouse_semantics_digest": context.dataset.semantic_digest,
                "recorded_facts": recorded_meta,
                "quality_accepted": True,
                "historical_point_in_time": query.as_of is not None,
            },
        )
        # Host callbacks can outlive either grant. Check both before releasing rows and originals.
        self.service.require_read_access(context.actor, context.scope)
        self.service.require_export_access(context.actor, context.scope)
        log.info("datahub_warehouse_hit", source=source, rows=len(rows))
        return result

    def ingest(
        self, query: BusinessQuery, source: str, configuration_digest: str, result: Result
    ) -> str | None:
        context = self._context(query, source, configuration_digest)
        window = self._window(query)
        if context is None or window is None or result.status not in {"complete", "snapshot"}:
            return None
        previous = self.service.read_range(context.actor, context.scope, context.dataset, *window)
        try:
            batch = context.normalize(result, previous)
        except MarketStoreError:
            raise
        except (TypeError, ValueError, KeyError) as exc:
            log.warning("datahub_warehouse_normalization_failed", error_type=type(exc).__name__)
            raise MarketStoreError("warehouse_normalization_failed") from None
        if batch is None:
            return self.service.version(context.actor, context.scope, context.dataset)
        if any(not window[0] <= fact.business_date <= window[1] for fact in batch.facts):
            raise MarketStoreError("warehouse_fact_outside_request")
        version = self.service.commit_batch(context.actor, context.scope, context.dataset, batch)
        log.info("datahub_warehouse_ingested", source=source, facts=len(batch.facts))
        return version
