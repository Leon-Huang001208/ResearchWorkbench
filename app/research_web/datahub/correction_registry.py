"""Host-only first observation and terminal withdrawal of trusted corrections."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from core.observability import get_logger

from ..market_store import MarketStoreCancelled, MarketStoreService, StoreScope
from ..market_store.models import digest, identifier, instant
from ..market_store.operation import checkpoint
from .correction_evidence import SourceRecord, TrustedCorrection, match_correction

log = get_logger(__name__)


def _fingerprint(value):
    def encode(item):
        if isinstance(item, datetime):
            instant(item)
            return item.astimezone(UTC).isoformat()
        return item.isoformat()

    return digest(json.dumps(value, sort_keys=True, default=encode).encode())


def source_id(row: SourceRecord) -> str:
    """Same logical ID as the report Host fixture, independent of revision and cutoff."""
    return _fingerprint(
        (
            row.scope_key,
            row.dataset.key,
            row.security,
            row.business_date,
            row.period,
            row.metric,
            row.dimensions,
        )
    )


@dataclass(frozen=True)
class VerifiedCorrection:
    status: Literal["matched", "unrelated"]
    event: TrustedCorrection
    visible_at: datetime
    source_id: str
    citation: SourceRecord
    citation_source_id: str
    evidence_id: str


@dataclass(frozen=True)
class CorrectionRegistry:
    """The Host supplies a private persistent path, clock and current authoritative lookup."""

    path: Path
    clock: Callable[[], datetime]

    def register(self, scope: StoreScope, event: TrustedCorrection) -> None:
        if event.old.scope_key != scope.key or event.new.scope_key != scope.key:
            raise ValueError("correction_scope_mismatch")
        instant(event.recorded_at)
        self._write(scope, event.correction_id, _fingerprint(asdict(event)), event.recorded_at)

    def withdraw(self, scope: StoreScope, correction_id: str) -> None:
        self._write(scope, correction_id, None, None)

    def _write(self, scope, correction_id, signature, recorded):
        identifier(correction_id)
        checkpoint()
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""CREATE TABLE IF NOT EXISTS observations(
                    scope TEXT NOT NULL, event TEXT NOT NULL, signature TEXT,
                    visible TEXT NOT NULL, PRIMARY KEY(scope,event))""")
                now = self.clock()
                instant(now)
                visible = now.astimezone(UTC)
                if recorded is not None:
                    visible = max(visible, recorded.astimezone(UTC))
                # NULL is terminal, even when withdrawal arrived before the event.
                db.execute(
                    """INSERT INTO observations VALUES(?,?,?,?)
                    ON CONFLICT(scope,event) DO UPDATE SET signature=NULL
                    WHERE observations.signature IS NOT excluded.signature""",
                    (scope.key, correction_id, signature, visible.isoformat()),
                )
                checkpoint()
        except sqlite3.Error:
            log.error("datahub_correction_write_failed")
            raise

    def _read(self, scope, correction_id):
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(
                "SELECT signature,visible FROM observations WHERE scope=? AND event=?",
                (scope.key, correction_id),
            ).fetchone()

    def verify(
        self,
        store: MarketStoreService,
        lookup: Callable[[str, StoreScope, str], TrustedCorrection | None],
        *,
        actor: str,
        scope: StoreScope,
        correction_id: str,
        citation: SourceRecord | None,
        as_of: datetime,
    ) -> VerifiedCorrection | None:
        """None means unknown, never exclusion. Revalidate on every decision."""
        try:
            checkpoint()
            identifier(correction_id)
            instant(as_of)
            store.require_read_access(actor, scope)
            entry = self._read(scope, correction_id)
            if not entry or not entry[0]:
                return None
            visible = datetime.fromisoformat(entry[1])
            instant(visible)
            now = self.clock()
            instant(now)
            cutoff = min(as_of.astimezone(UTC), now.astimezone(UTC))
            if visible > cutoff:
                return None
            result = match_correction(
                store,
                lookup,
                actor=actor,
                scope=scope,
                correction_id=correction_id,
                citation=citation,
                as_of=cutoff,
            )
            event = result.correction
            if result.status == "unknown" or event is None or result.citation is None:
                return None
            if _fingerprint(asdict(event)) != entry[0] or event.recorded_at > visible:
                return None
            current = lookup(actor, scope, correction_id)
            if (
                not isinstance(current, TrustedCorrection)
                or _fingerprint(asdict(current)) != entry[0]
            ):
                return None
            store.require_read_access(actor, scope)
            if self._read(scope, correction_id) != entry:
                return None
            checkpoint()
            return VerifiedCorrection(
                result.status,
                event,
                visible,
                source_id(event.old),
                result.citation,
                source_id(result.citation),
                _fingerprint((actor, entry, asdict(result.citation))),
            )
        except MarketStoreCancelled:
            raise
        except Exception:  # noqa: BLE001 - fail closed on Host errors.
            log.warning("datahub_correction_registry_unavailable")
            return None
