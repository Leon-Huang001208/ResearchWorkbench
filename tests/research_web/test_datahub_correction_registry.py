"""Real source reads with a temporary, restartable visibility registry."""

from dataclasses import replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.research_web.market_store import MarketStoreCancelled
from app.research_web.report_workflows.correction_scope import (
    Citation,
    CorrectionEvidence,
    CorrectionResolver,
    Report,
    Source,
)
from tests.research_web import test_datahub_correction_evidence as fixture
from tests.research_web.test_market_store import SCOPE, at


@pytest.fixture
def host(tmp_path):
    h = fixture.CorrectionTests()
    h.setUp()
    h.now = at(8)
    h.lookup = lambda *_: h.event
    h.path = tmp_path / "visibility.sqlite"
    return h


def registry(h):
    from app.research_web.datahub.correction_registry import CorrectionRegistry

    return CorrectionRegistry(h.path, lambda: h.now)


def check(h, n=10, citation=None):
    return registry(h).verify(
        h.service,
        h.lookup,
        actor="alice",
        scope=SCOPE,
        correction_id="rev",
        citation=citation or h.old,
        as_of=at(n),
    )


def test_first_visibility(host):
    h = host
    registry(h).register(SCOPE, h.event)
    assert check(h, 7) is None
    x = check(h, 8)
    assert x.visible_at == at(8) and x.event.recorded_at == at(5)
    assert (x.event.old.source_version, x.event.new.source_version) == ("3", "4")
    h.now = at(10)
    registry(h).register(SCOPE, h.event)
    assert check(h, 8) == x
    assert check(h, citation=h.previous).status == "unrelated"


def test_late_withdrawal(host):
    h = host
    registry(h).register(SCOPE, h.event)
    assert check(h, 8)
    h.now = at(11)
    for _ in range(2):
        registry(h).withdraw(SCOPE, "rev")
    registry(h).register(SCOPE, h.event)
    assert check(h, 8) is None and check(h, 11) is None


def test_withdrawal_first(host):
    registry(host).withdraw(SCOPE, "rev")
    registry(host).register(SCOPE, host.event)
    assert check(host) is None


def test_conflict(host):
    h = host
    registry(h).register(SCOPE, h.event)
    changed = replace(h.event, old=h.previous)
    registry(h).register(SCOPE, changed)
    assert check(h) is None
    h.event = changed
    assert check(h) is None


def test_live_authority(host):
    h = host
    assert check(h) is None
    registry(h).register(SCOPE, h.event)
    h.allowed = False
    assert check(h) is None
    h.allowed = True
    h.lookup = lambda *_: None
    assert check(h) is None
    h.lookup = lambda *_: replace(h.event, old=h.previous)
    assert check(h) is None
    h.lookup = lambda *_: h.event
    assert check(h, citation=replace(h.old, source_version="")) is None


def test_withdrawal_during_read(host):
    h = host
    registry(h).register(SCOPE, h.event)
    read = h.service.read_range

    def revoke(*args, **kw):
        result = read(*args, **kw)
        registry(h).withdraw(SCOPE, "rev")
        return result

    h.service.read_range = revoke
    assert check(h) is None


def test_existing_report_resolver(host):
    h = host
    registry(h).register(SCOPE, h.event)
    report = Report("alice", "draft", "a" * 64, "b" * 64)

    ref = h.old

    def load(actor, target, event_id):
        x = check(h, citation=ref)
        if x is None:
            return None
        old = Source("datahub", x.source_id, x.event.old.source_version)
        leaf = Source("datahub", x.citation_source_id, x.citation.source_version)
        return CorrectionEvidence(
            target, actor, event_id, old, (Citation("c", leaf, ()),), x.evidence_id, True, True
        )

    resolver = CorrectionResolver("alice", load)
    assert resolver.resolve(report, "rev").result == "hit"
    ref = h.previous
    assert resolver.resolve(report, "rev").result == "excluded"
    registry(h).withdraw(SCOPE, "rev")
    assert resolver.resolve(report, "rev").result == "unknown"


def test_clock_and_identity(host):
    h = host
    h.event = replace(h.event, recorded_at=at(9))
    registry(h).register(SCOPE, h.event)
    assert check(h, 10) is None
    h.now = at(10)
    assert check(h, 8) is None
    x = check(h, 9)
    assert x.visible_at == at(9)
    assert x.source_id == check(h, 9, h.previous).citation_source_id
    assert x.evidence_id != check(h, 9, h.previous).evidence_id
    assert x.event.old.record_id != x.event.new.record_id
    other = replace(SCOPE, source="other")
    with pytest.raises(ValueError):
        registry(h).register(other, h.event)
    registry(h).withdraw(other, "rev")
    assert check(h, 9) == x


def test_final_lookup_and_cancel(host):
    h = host
    registry(h).register(SCOPE, h.event)
    values = iter((h.event, None))
    h.lookup = lambda *_: next(values)
    assert check(h) is None

    def cancel(*args):
        raise MarketStoreCancelled(None)

    h.lookup = cancel
    with pytest.raises(MarketStoreCancelled):
        check(h)


def test_dst_fold_cannot_backdate(host):
    h = host
    ny = ZoneInfo("America/New_York")
    h.now = datetime(2026, 11, 1, 6, 0, tzinfo=UTC)
    registry(h).register(SCOPE, h.event)
    h.now = datetime(2026, 11, 1, 1, 10, fold=1, tzinfo=ny)
    earlier = datetime(2026, 11, 1, 1, 50, fold=0, tzinfo=ny)
    assert (
        registry(h).verify(
            h.service,
            h.lookup,
            actor="alice",
            scope=SCOPE,
            correction_id="rev",
            citation=h.old,
            as_of=earlier,
        )
        is None
    )


def test_event_timestamp_fold(host):
    from app.research_web.datahub.correction_evidence import match_correction

    ny = ZoneInfo("America/New_York")
    host.event = replace(host.event, recorded_at=datetime(2026, 11, 1, 1, 10, fold=1, tzinfo=ny))
    earlier = datetime(2026, 11, 1, 1, 50, fold=0, tzinfo=ny)
    result = match_correction(
        host.service,
        host.lookup,
        actor="alice",
        scope=SCOPE,
        correction_id="rev",
        citation=host.old,
        as_of=earlier,
    )
    assert result.status == "unknown" and result.correction is None
