"""Single-period readiness view. Bind behind MarketStoreService with current read grants.

A correction can retain the original publication date. Both timestamps must
be visible before ranking, otherwise a later ingestion hides the prior fact.
"""

from dataclasses import dataclass
from datetime import UTC

from core.observability import get_logger

from ..market_store import InMemoryMarketStore, MarketStoreError, PostgresMarketStore, ReadResult
from ..market_store.models import canonical, day, instant, parse_fact
from ..market_store.operation import checkpoint
from ..market_store.postgres import MAX_RESULT_BYTES, MAX_RESULT_FACTS, _json

log = get_logger(__name__)

_SELECTION = """
SELECT fact_id,document FROM (
    SELECT fact_id,document,DENSE_RANK() OVER (
        PARTITION BY logical_key ORDER BY available_at DESC,ingested_at DESC
    ) AS revision_rank
    FROM rwb_market_facts WHERE scope_key=%s AND dataset_key=%s AND business_date=%s
        AND available_at<=%s AND ingested_at<=%s
) selected WHERE revision_rank=1 LIMIT %s
"""


def recorded_postgres_facts(cursor, scope, dataset, period, cutoff):
    """Use the caller's read-only repeatable-read snapshot, also for original lookups."""
    checkpoint()
    day(period)
    instant(cutoff)
    params = (scope.key, dataset.key, period, cutoff, cutoff, MAX_RESULT_FACTS + 1)
    cursor.execute(
        "SELECT count(*),COALESCE(sum(octet_length(document::text)),0) FROM ("
        + _SELECTION
        + ") bounded",
        params,
    )
    count, size = cursor.fetchone()
    if count > MAX_RESULT_FACTS or size > MAX_RESULT_BYTES:
        raise MarketStoreError("warehouse_result_limit_exceeded")
    checkpoint()
    cursor.execute(_SELECTION, params)
    rows = cursor.fetchall()
    if len(rows) != count:
        raise MarketStoreError("stored_identity_mismatch")
    facts = []
    size = 0
    for identity, document in rows:
        checkpoint()
        document = _json(document)
        size += len(canonical(document))
        if size > MAX_RESULT_BYTES:
            raise MarketStoreError("warehouse_result_limit_exceeded")
        fact = parse_fact(document)
        if fact.identity != identity:
            raise MarketStoreError("stored_fact_digest_mismatch")
        if (
            fact.business_date != period
            or fact.available_at is None
            or fact.available_at > cutoff
            or fact.ingested_at > cutoff
        ):
            raise MarketStoreError("stored_identity_mismatch")
        facts.append(fact)
    return _select(facts, period, cutoff)


def _select(history, period, cutoff):
    selected = {}
    for fact in history:
        checkpoint()
        if fact.business_date != period or fact.available_at is None:
            continue
        rank = (fact.available_at.astimezone(UTC), fact.ingested_at.astimezone(UTC))
        if max(rank) > cutoff:
            continue
        previous = selected.get(fact.logical_key)
        if previous:
            old_rank, old = previous
            if old_rank == rank and old.value_json != fact.value_json:
                raise MarketStoreError("ambiguous_revision_order")
            if rank < old_rank or (rank == old_rank and fact.identity >= old.identity):
                continue
        selected[fact.logical_key] = (rank, fact)
    checkpoint()
    return ReadResult(tuple(selected[k][1] for k in sorted(selected)), (), cutoff)


@dataclass(frozen=True)
class RecordedFacts:
    backend: InMemoryMarketStore | PostgresMarketStore

    def read_range(self, scope, dataset, start, end, *, as_of):
        checkpoint()
        day(start)
        day(end)
        instant(as_of)
        if start != end:
            raise MarketStoreError("single_period_required")
        cutoff = as_of.astimezone(UTC)
        if isinstance(self.backend, InMemoryMarketStore):
            return _select(self.backend.history(scope, dataset), start, cutoff)
        if isinstance(self.backend, PostgresMarketStore):
            with self.backend._transaction(readonly=True) as cursor:
                return recorded_postgres_facts(cursor, scope, dataset, start, cutoff)
        log.warning("datahub_recorded_facts_backend_unavailable")
        raise MarketStoreError("unsupported_readiness_backend")
