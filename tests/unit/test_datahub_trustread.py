"""Exercise real authorized store reads with offline server receipts."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from app.research_web.automation.readiness import check_readiness
from app.research_web.datahub.readiness import (
    ReadinessEvidence,
    ReadinessReader,
    ReadinessResult,
    query_readiness,
)
from app.research_web.datahub.research_warehouse import BAR_METRICS, SEMANTICS
from app.research_web.market_store import (
    Batch,
    DatasetIdentity,
    Fact,
    InMemoryMarketStore,
    MarketStoreService,
    RawOriginal,
    StoreScope,
)
from app.research_web.market_store.models import canonical, digest

DAILY = "independent-daily-numeric-v1"
BAR = "daily-bar-projected-v1"
T = datetime(2026, 1, 5, 10, tzinfo=UTC)


def setup_read(
    rule=DAILY,
    *,
    value="1",
    metrics=None,
    frequency="daily",
    bad_semantics=False,
    source="akshare",
    **changes,
):
    raw = RawOriginal(b"offline")
    scope = StoreScope("ann", "personal-research-v1", source, "a" * 64)
    dataset = DatasetIdentity(
        "market_bars",
        "000001.SZ",
        "CN",
        frequency,
        "CNY",
        "none",
        "raw",
        "b" * 64,
        metrics or (BAR_METRICS[:-1] if rule == BAR else ("open", "close")),
    )
    if rule == BAR:
        full = replace(
            dataset,
            units="OHLC:CNY/share;volume:share;turnover:CNY",
            metrics=BAR_METRICS,
            semantic_digest=SEMANTICS,
        )
        dataset = replace(
            full,
            metrics=dataset.metrics,
            semantic_digest="b" * 64 if bad_semantics else digest(canonical([BAR, full.key])),
        )
    capture = "c" * 64 if rule == BAR else raw.sha256
    facts = tuple(
        Fact(m, T.date(), frequency, value, T, T, capture if rule == BAR else "v1", raw.sha256)
        for m in dataset.metrics
    )
    backend = InMemoryMarketStore(emit_events=False)
    backend.commit_batch(scope, dataset, Batch(facts, (raw,)))
    backend.read_range = Mock(wraps=backend.read_range)
    policy = Mock(return_value=True)

    def lookup(key, cutoff):
        ref = (
            digest(canonical([rule, key.version, capture, T.isoformat(), ()]))
            if rule == BAR
            else "d" * 64
        )
        return replace(ReadinessEvidence(key, T, capture, T, ref, rule, True), **changes)

    reader = ReadinessReader(MarketStoreService(backend, policy), Mock(side_effect=lookup))
    return (
        {
            "actor": "ann",
            "scope": scope,
            "source_id": scope.source,
            "dataset": dataset,
            "target_period": T.date(),
            "as_of": T,
            "reader": reader,
        },
        backend,
        policy,
    )


@pytest.mark.parametrize("rule", [DAILY, BAR])
def test_real_read_and_automation(rule):
    args, backend, _ = setup_read(rule)
    result = check_readiness(**args, deadline=T, query_readiness=query_readiness)
    assert result.status == "ready" and result.fact_id
    backend.read_range.assert_called_once()
    args["reader"].lookup.assert_called_once()


@pytest.mark.parametrize(
    ("rule", "change"),
    [
        (DAILY, {"capture_ref": "f" * 64}),
        (DAILY, {"value": "true"}),
        (DAILY, {"frequency": "weekly"}),
        (DAILY, {"validation_ref": "opaque"}),
        (DAILY, {"validation_ref": RawOriginal(b"offline").sha256}),
        (BAR, {"capture_ref": "e" * 64}),
        (BAR, {"validation_ref": "e" * 64}),
        (BAR, {"metrics": ("close",)}),
        (BAR, {"value": "-1"}),
        (BAR, {"bad_semantics": True}),
        (BAR, {"captured_at": T - timedelta(seconds=1)}),
        (BAR, {"ruleset": "dq-v1"}),
        (BAR, {"value": '"1"'}),
    ],
)
def test_unbound_receipts_block_before_automation(rule, change):
    args, _, _ = setup_read(rule, **change)
    assert query_readiness(**args) == ReadinessResult("blocked", "invalid_validation")
    decision = check_readiness(**args, deadline=T, query_readiness=query_readiness)
    assert decision.status == "blocked" and not decision.fact_id and not decision.evidence_refs


def test_future_verdict_is_not_inspected():
    args, _, _ = setup_read(BAR, validated_at=T + timedelta(seconds=1), validation_ref="unseen")
    assert query_readiness(**args) == ReadinessResult("pending", "awaiting_validation", T)


def test_final_authorization_precedes_verification():
    args, _, policy = setup_read(BAR, validation_ref="untrusted")
    policy.side_effect = [True, True, False]
    assert query_readiness(**args) == ReadinessResult("blocked", "access_denied")


def test_other_host_contract_keeps_opaque_references():
    args, _, _ = setup_read(
        "dq-v1", value="false", capture_ref="capture", validation_ref="verified"
    )
    assert query_readiness(**args).status == "ready"


def test_required_rule_rejects_downgrade():
    args, _, _ = setup_read("dq-v1")
    args["reader"] = replace(args["reader"], required_ruleset=DAILY)
    assert query_readiness(**args) == ReadinessResult("blocked", "invalid_validation")


def test_auto_with_trailing_space_denied_before_read():
    args, backend, _ = setup_read(source="AUTO ")
    assert query_readiness(**args) == ReadinessResult("blocked", "source_mismatch")
    backend.read_range.assert_not_called()
