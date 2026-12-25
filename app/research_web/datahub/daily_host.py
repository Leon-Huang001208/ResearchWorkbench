"""Account-local issuer and read-only Automation binding for independent daily evidence."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from threading import RLock

from core.observability import get_logger

from ..market_store import MarketStoreCancelled, MarketStoreError
from ..market_store.models import canonical, day, digest
from ..market_store.operation import checkpoint
from .corroboration import validate_daily
from .evidence_access import protect_evidence
from .readiness_receipts import BoundReadiness, ReceiptHistory
from .reference_version import ReferenceRecord, bind_reference, reference_record

log = get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class DailyReader(BoundReadiness):
    """Resolve the exact reference behind the checked receipt, never the latest one."""

    reference_revision: Callable[[str], str]


class DailyHost:
    """One trusted account/profile and source pair. Rebuild on profile replacement."""

    def __init__(self, primary, reference, *, resolve_origin, authorize_evidence, generation):
        if not all(isinstance(r, BoundReadiness) for r in (primary, reference)) or not all(
            callable(f) for f in (resolve_origin, authorize_evidence, generation)
        ):
            raise MarketStoreError("invalid_daily_host")
        self._history = ReceiptHistory()
        self._primary = replace(primary, receipts=self._history.read)
        self._reference = reference
        self._resolve_origin = resolve_origin
        self._authorize_evidence = authorize_evidence
        self._generation = generation
        self._records: dict[str, ReferenceRecord] = {}
        self._lock = RLock()
        self._serial = 0

    def _epoch(self):
        with self._lock:
            value = self._generation()
            if type(value) is not int or value < 0:
                raise MarketStoreError("warehouse_access_denied")
            # Pair the Host generation and local receipt serial without collisions.
            total = value + self._serial
            return total * (total + 1) // 2 + self._serial

    def issue(self, target_period):
        """Only the trusted acquisition path may call this, never a readiness read."""
        with self._lock:
            primary, reference = self._primary, self._reference
            try:
                start = self._epoch()

                def authorize(actor, scope, dataset):
                    binding = primary if scope == primary.scope else reference
                    if dataset != binding.dataset or self._epoch() != start:
                        return False
                    binding.require_read_access(actor, scope)
                    return self._epoch() == start

                result = validate_daily(
                    primary,
                    reference,
                    target_period=target_period,
                    resolve=self._resolve_origin,
                    authorize=authorize,
                    history=self._history,
                )
                checkpoint()
                if self._epoch() != start:
                    raise MarketStoreError("warehouse_access_denied")
                record = reference_record(primary, reference, target_period, result)
                if self._records.setdefault(result.validation_ref, record) != record:
                    raise MarketStoreError("conflicting_reference_record")
                return result
            except MarketStoreCancelled:
                raise
            except Exception:  # noqa: BLE001 - don't disclose evidence or adapter details.
                log.warning("datahub_daily_issue_failed")
                raise MarketStoreError("daily_issue_failed") from None
            finally:
                # Invalidate readers even if registration failed after history.record.
                self._serial += 1

    def _resolve(self, ref):
        with self._lock:
            return self._records.get(ref)

    def _revision(self, ref):
        record = self._resolve(ref)
        if record is None or record.evidence.accepted is not True:
            raise MarketStoreError("invalid_reference_receipt")
        return digest(canonical([record.scope_key, record.version]))

    def reader(self) -> DailyReader:
        initial = self._epoch()

        def revision(ref):
            value = self._revision(ref)
            if self._epoch() != initial:
                raise MarketStoreError("warehouse_access_denied")
            return value

        protected = protect_evidence(
            self._primary, authorize=self._authorize_evidence, generation=self._epoch
        )
        bound = bind_reference(
            protected, self._reference, resolve=self._resolve, generation=self._epoch
        )
        return DailyReader(
            actor=bound.actor,
            scope=bound.scope,
            dataset=bound.dataset,
            store=bound.store,
            authorize=bound.authorize,
            receipts=bound.receipts,
            reference_revision=revision,
        )


def daily_provider(resolve):
    """Resolve a trusted plan ID, definition version and due instant on every check."""

    def provider(plan_id, version, due):
        binding = resolve(plan_id, version, due)
        if binding is None:
            return None
        host, period = binding
        day(period)
        if not isinstance(host, DailyHost):
            raise MarketStoreError("invalid_daily_host")
        return host.reader(), period

    return provider
