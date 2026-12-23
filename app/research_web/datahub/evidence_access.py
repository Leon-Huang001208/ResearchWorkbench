"""Host-side evidence policy for a bound, versioned DataHub readiness reader.

Wrap the Host reader before handing it to Automation. The policy resolves the
full key and role against current grants, even for historical queries. Its
monotonic generation must advance on every policy or profile change.
"""

from dataclasses import dataclass, replace
from datetime import UTC, date
from typing import Literal

from core.observability import get_logger

from ..market_store import MarketStoreCancelled, MarketStoreError
from ..market_store.models import identifier, instant
from ..market_store.operation import checkpoint

log = get_logger(__name__)


@dataclass(frozen=True)
class EvidenceAccess:
    actor: str
    scope_key: str
    dataset_key: str
    target_period: date
    version: str
    role: Literal["capture", "validation"]
    ref: str


def protect_evidence(reader, *, authorize, generation):
    """Keep BoundReadiness and its original conflict checks and store policy intact."""
    if not callable(authorize) or not callable(generation):
        raise MarketStoreError("invalid_evidence_policy")

    def policy_epoch():
        checkpoint()
        try:
            value = generation()
            checkpoint()
            if type(value) is int and value >= 0:
                return value
        except MarketStoreCancelled:
            raise
        except Exception:  # noqa: BLE001 - never expose policy details.
            checkpoint()
        log.warning("datahub_invalid_policy_epoch")
        raise MarketStoreError("warehouse_access_denied")

    epoch = policy_epoch()

    def authorize_binding(actor, scope, dataset):
        # BoundReadiness calls this again after the final store policy callback.
        try:
            allowed = reader.authorize(actor, scope, dataset)
        finally:
            checkpoint()
        return allowed is True and policy_epoch() == epoch

    def receipts(key, cutoff):
        checkpoint()
        try:
            if policy_epoch() != epoch:
                raise ValueError
            entries = reader.receipts(key, cutoff)
            if not isinstance(entries, tuple):
                raise TypeError
            # Never remove a denied verdict: filtering could revive a stale pass.
            # BoundReadiness checks the entire visible stream for conflicts afterwards.
            instant(cutoff)
            limit = cutoff.astimezone(UTC)
            latest = None
            proof = None
            for entry in entries:
                checkpoint()
                instant(entry.recorded_at)
                recorded = entry.recorded_at.astimezone(UTC)
                if recorded <= limit and (latest is None or recorded > latest):
                    latest, proof = recorded, entry.evidence
            if latest is not None:
                if proof.key != key:
                    raise ValueError
                for role, ref in (
                    ("capture", proof.capture_ref),
                    ("validation", proof.validation_ref),
                ):
                    checkpoint()
                    identifier(ref)
                    item = EvidenceAccess(
                        key.actor,
                        key.scope_key,
                        key.dataset_key,
                        key.target_period,
                        key.version,
                        role,
                        ref,
                    )
                    allowed = authorize(item)
                    checkpoint()
                    if allowed is not True:
                        raise ValueError
            checkpoint()
            if policy_epoch() != epoch:
                raise ValueError
            checkpoint()
            return entries
        except MarketStoreCancelled:
            raise
        except Exception:  # noqa: BLE001 - policy errors may contain sensitive references.
            checkpoint()
            log.warning("datahub_evidence_access_denied")
            raise MarketStoreError("warehouse_access_denied") from None

    return replace(reader, receipts=receipts, authorize=authorize_binding)
