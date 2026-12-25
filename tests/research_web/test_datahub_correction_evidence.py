"""Offline source evidence, using actual warehouse authorization and PIT selection."""

from dataclasses import replace
from unittest import TestCase

from app.research_web.datahub import correction_evidence as evidence
from app.research_web.market_store import (
    InMemoryMarketStore,
    MarketStoreCancelled,
    MarketStoreService,
)
from tests.research_web.test_market_store import DATASET, SCOPE, at, batch, fact


class CorrectionTests(TestCase):
    def setUp(self):
        self.allowed = True
        self.service = MarketStoreService(
            InMemoryMarketStore(),
            lambda actor, scope, action: self.allowed and actor == "alice" and scope == SCOPE,
        )
        self.previous = self.save(2, "31")
        self.old = self.save(3, "31")
        self.new = self.save(4, "13")
        self.event = evidence.TrustedCorrection("rev", self.old, self.new, at(5))

    def save(self, n, value, dataset=DATASET, **changes):
        row = replace(fact(value=value, available=n, revision=str(n)), ingested_at=at(n), **changes)
        self.service.commit_batch("alice", SCOPE, dataset, batch(row))
        return evidence.SourceRecord.capture(SCOPE, dataset, row, at(n))

    def check(self, citation, lookup=None):
        return evidence.match_correction(
            self.service,
            lookup or (lambda *args: self.event),
            actor="alice",
            scope=SCOPE,
            correction_id="rev",
            citation=citation,
            as_of=at(6),
        )

    def test_exact(self):
        match = self.check(self.old)
        self.assertEqual(match.status, "matched")
        self.assertEqual(match.correction, self.event)
        self.assertEqual(match.citation, self.old)

    def test_same_value_prior_revision(self):
        result = self.check(self.previous)
        self.assertEqual(result.status, "unrelated")
        self.assertIn("source_version", result.reasons)

    def test_other_security_and_period(self):
        for key, ref in [
            ("security", self.save(3, "31", replace(DATASET, asset="600001.SH"))),
            ("period", self.save(3, "31", period="2025-12")),
        ]:
            result = self.check(ref)
            self.assertEqual(result.status, "unrelated")
            self.assertIn(key, result.reasons)

    def test_missing(self):
        self.assertEqual(self.check(None).status, "unknown")
        for key in (
            "security",
            "record_id",
            "source_version",
            "period",
            "business_date",
            "dimensions",
            "as_of",
            "dataset",
        ):
            result = self.check(replace(self.previous, **{key: None}))
            self.assertEqual(result.status, "unknown")
            self.assertEqual(result.reasons, ("citation." + key,))

    def test_conflict(self):
        for changes in (
            {"scope_key": "f" * 64},
            {"security": "other"},
            {"source_version": "2"},
            {"record_id": self.previous.record_id},
            {"as_of": at(4)},
            {"as_of": at(7)},
        ):
            self.assertEqual(self.check(replace(self.old, **changes)).status, "unknown")

    def test_untrusted_or_invisible_transition(self):
        for event in (
            None,
            replace(self.event, correction_id="wrong"),
            replace(self.event, recorded_at=at(7)),
            replace(self.event, recorded_at=at(3)),
            replace(self.event, new=self.old),
            replace(self.event, old=replace(self.old, period="other")),
            replace(self.event, old=replace(self.old, record_id="")),
        ):
            result = self.check(self.previous, lambda *args, item=event: item)
            self.assertEqual(result.status, "unknown")
            self.assertIsNone(result.correction)

    def test_late_ingestion(self):
        row = replace(fact(day=2, available=2), ingested_at=at(5))
        self.service.commit_batch("alice", SCOPE, DATASET, batch(row))
        self.assertEqual(
            self.check(evidence.SourceRecord.capture(SCOPE, DATASET, row, at(3))).status, "unknown"
        )

    def test_revocation_during_last_read(self):
        read = self.service.read_range

        def revoke(*args, **kwargs):
            result = read(*args, **kwargs)
            if kwargs["as_of"] == at(2):
                self.allowed = False
            return result

        self.service.read_range = revoke
        result = self.check(self.previous)
        self.assertEqual(result.status, "unknown")
        self.assertIsNone(result.correction)
        self.assertIsNone(result.citation)
        called = []
        self.assertEqual(self.check(self.old, lambda *args: called.append(args)).status, "unknown")
        self.assertFalse(called)

    def test_ledger_failure_and_cancellation(self):
        def failed(*args):
            raise RuntimeError

        def cancelled(*args):
            raise MarketStoreCancelled(None)

        self.assertEqual(self.check(self.old, failed).status, "unknown")
        with self.assertRaises(MarketStoreCancelled):
            self.check(self.old, cancelled)

    def test_unclean_version(self):
        row = replace(fact(day=1, available=1, revision="3 "), ingested_at=at(1))
        self.service.commit_batch("alice", SCOPE, DATASET, batch(row))
        self.assertEqual(
            self.check(evidence.SourceRecord.capture(SCOPE, DATASET, row, at(1))).status, "unknown"
        )
