"""Unit and integration tests for the DataHub Tool-Contract RSI engine."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import app.research_web.datahub.rsi.store as rsi_store_module
from app.research_web.datahub.rsi import (
    DataHubRSIService,
    RsiError,
    RsiOverlaySnapshot,
    RsiProposal,
    RsiStore,
    ToolFrictionEvent,
    diagnose_friction_events,
    sanitize_sample_args,
    verify_proposal,
)


def _make_event(
    event_id: str,
    tool_name: str,
    outcome: str = "contract_violation",
    *,
    error_code: str = "invalid_tool_arguments",
    missing_fields: tuple[str, ...] = (),
    unknown_fields: tuple[str, ...] = (),
    invalid_fields: tuple[str, ...] = (),
    sample_args: dict | None = None,
    provider: str = "",
    market_hint: str = "",
    latency_ms: int = 12,
) -> ToolFrictionEvent:
    return ToolFrictionEvent(
        event_id=event_id,
        recorded_at="2026-12-27T06:00:00Z",
        tool_name=tool_name,
        outcome=outcome,
        error_code=error_code,
        missing_fields=missing_fields,
        unknown_fields=unknown_fields,
        invalid_fields=invalid_fields,
        arg_keys=tuple(sorted((sample_args or {}).keys())),
        sample_args=sample_args or {},
        provider=provider,
        market_hint=market_hint,
        client_hint="FinGPT",
        latency_ms=latency_ms,
    )


class TestLazySqliteAndPersistence:
    def test_strict_lazy_init_does_not_touch_filesystem_on_init_or_reads(
        self, tmp_path: Path
    ) -> None:
        nested_dir = tmp_path / "never-created" / "rsi"
        db_path = nested_dir / "datahub_rsi.sqlite3"

        svc = DataHubRSIService(db_path)
        assert not nested_dir.exists()
        assert not db_path.exists()

        # Reads on non-existent DB must return empty collections cleanly without creating files
        status = svc.get_status()
        assert status["total_events"] == 0
        assert status["friction_rate"] == 0.0
        assert status["top_friction_tools"] == []
        assert status["recent_audits"] == []
        assert svc.get_telemetry() == []
        assert svc.list_proposals() == []
        snap = svc.get_overlay_snapshot()
        assert snap.alias_maps == {}
        assert snap.drop_fields == {}
        assert snap.instruction_notes == {}
        assert snap.fallback_hints == {}
        assert not nested_dir.exists()
        assert not db_path.exists()

    def test_sqlite_wal_persistence_and_reload(self, tmp_path: Path) -> None:
        db_path = tmp_path / "datahub-rsi" / "datahub_rsi.sqlite3"
        svc = DataHubRSIService(db_path)

        for idx in range(2):
            ev = svc.record_invocation(
                tool_name="get_stock_quote",
                outcome="contract_violation",
                error_code="invalid_tool_arguments",
                unknown_fields=["ticker"],
                sample_args={"ticker": "600519.SH"},
                market_hint="CN",
                client_hint="FinGPT",
                latency_ms=10 + idx,
            )
            assert ev is not None

        assert db_path.exists()
        conn = sqlite3.connect(str(db_path))
        try:
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            assert str(journal_mode).lower() == "wal"
        finally:
            conn.close()

        eval_res = svc.evaluate_cycle(auto_apply_low_risk=True, min_occurrences=2)
        assert len(eval_res["auto_activated"]) == 1

        # Fresh instance pointing to the same SQLite DB loads persisted state & overlays
        reloaded = DataHubRSIService(db_path)
        snap = reloaded.get_overlay_snapshot()
        assert snap.alias_maps == {"get_stock_quote": {"ticker": "assets"}}
        assert reloaded.get_status()["active_rules_count"] == 1
        assert len(reloaded.get_telemetry()) == 2

    def test_rolling_cap_enforced_in_memory_and_sqlite(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(rsi_store_module, "MAX_TELEMETRY_ROWS", 5)

        mem_store = RsiStore(None)
        sql_store = RsiStore(tmp_path / "cap.sqlite3")
        for idx in range(9):
            ev = _make_event(f"evt-{idx}", "get_stock_quote", outcome="ok", error_code="")
            mem_store.append_event(ev)
            sql_store.append_event(ev)

        assert mem_store.count_events() == 5
        assert sql_store.count_events() == 5
        assert [e.event_id for e in mem_store.list_events(limit=10)] == [
            "evt-8",
            "evt-7",
            "evt-6",
            "evt-5",
            "evt-4",
        ]
        assert [e.event_id for e in sql_store.list_events(limit=10)] == [
            "evt-8",
            "evt-7",
            "evt-6",
            "evt-5",
            "evt-4",
        ]


class TestRedactionAndSanitization:
    def test_sanitize_sample_args_redacts_secrets_and_bounds_size(self) -> None:
        raw = {f"key_{i}": f"val_{i}" for i in range(20)}
        raw["api_key"] = "super-secret-value-123"
        raw["note"] = "Authorization: Bearer abcdefghijklmnop and sk-1234567890abcdef"
        raw["long_text"] = "x" * 300

        sanitized = sanitize_sample_args(raw)
        assert len(sanitized) <= 12

        secret_test = sanitize_sample_args(
            {
                "api_key": "raw-secret",
                "token": "tok-123",
                "query": "bearer secretTokenValue99999999",
                "long": "a" * 200,
                "assets": ["600519.SH"],
                "limit": 10,
            }
        )
        assert secret_test["api_key"] == "[REDACTED]"
        assert secret_test["token"] == "[REDACTED]"
        assert "secretTokenValue" not in secret_test["query"]
        assert "[REDACTED]" in secret_test["query"]
        assert len(secret_test["long"]) <= 120
        assert secret_test["assets"] == ["600519.SH"]
        assert secret_test["limit"] == 10


class TestDiagnoserAllFiveKinds:
    def test_alias_mapping_synonym_and_guards(self) -> None:
        events = [
            _make_event(
                "e1",
                "get_stock_quote",
                unknown_fields=("ticker",),
                sample_args={"ticker": "600519.SH"},
            ),
            _make_event(
                "e2",
                "get_stock_quote",
                unknown_fields=("ticker",),
                sample_args={"ticker": "000858.SZ"},
            ),
            # Already in static policy (symbol -> assets): must be ignored
            _make_event(
                "e3",
                "get_stock_quote",
                unknown_fields=("symbol",),
                sample_args={"symbol": "600519.SH"},
            ),
            _make_event(
                "e4",
                "get_stock_quote",
                unknown_fields=("symbol",),
                sample_args={"symbol": "000858.SZ"},
            ),
            # Valid field on get_financial_news (top_k): must NOT be aliased
            _make_event(
                "e5",
                "get_financial_news",
                unknown_fields=("top_k",),
                sample_args={"top_k": 5},
            ),
            _make_event(
                "e6",
                "get_financial_news",
                unknown_fields=("top_k",),
                sample_args={"top_k": 10},
            ),
            # top_k is NOT a valid field on search_assets -> maps to limit
            _make_event(
                "e7",
                "search_assets",
                unknown_fields=("top_k",),
                sample_args={"query": "茅台", "top_k": 5},
            ),
            _make_event(
                "e8",
                "search_assets",
                unknown_fields=("top_k",),
                sample_args={"query": "宁德", "top_k": 5},
            ),
        ]

        proposals = diagnose_friction_events(events, min_occurrences=2)
        alias_proposals = [p for p in proposals if p.kind == "alias_mapping"]
        pairs = {(p.tool_name, p.patch["from_field"], p.patch["to_field"]) for p in alias_proposals}
        assert ("get_stock_quote", "ticker", "assets") in pairs
        assert ("search_assets", "top_k", "limit") in pairs
        assert all(p.risk_level == "low" and p.auto_eligible for p in alias_proposals)
        assert not any(p.patch.get("from_field") == "symbol" for p in alias_proposals)
        assert not any(
            p.tool_name == "get_financial_news" and p.patch.get("from_field") == "top_k"
            for p in alias_proposals
        )

    def test_drop_unknown_field_medium_risk_requires_approval(self) -> None:
        events = [
            _make_event(
                "d1",
                "get_stock_quote",
                unknown_fields=("caller_trace",),
                sample_args={"assets": ["600519.SH"], "caller_trace": "t1"},
            ),
            _make_event(
                "d2",
                "get_stock_quote",
                unknown_fields=("caller_trace",),
                sample_args={"assets": ["000858.SZ"], "caller_trace": "t2"},
            ),
        ]
        proposals = diagnose_friction_events(events, min_occurrences=2)
        drops = [p for p in proposals if p.kind == "drop_unknown_field"]
        assert len(drops) == 1
        assert drops[0].patch == {"field": "caller_trace"}
        assert drops[0].risk_level == "medium"
        assert drops[0].auto_eligible is False

    def test_instruction_note_fallback_guidance_and_source_route_hint(self) -> None:
        events = [
            # Repeated semantic contract violation -> instruction_note
            _make_event(
                "i1",
                "get_stock_financials",
                outcome="contract_violation",
                error_code="financial_period_required",
                sample_args={"asset": "600519.SH", "dataset": "cash_flow"},
            ),
            _make_event(
                "i2",
                "get_stock_financials",
                outcome="contract_violation",
                error_code="financial_period_required",
                sample_args={"asset": "000858.SZ", "dataset": "profitability"},
            ),
            # Repeated runtime_error on US market -> fallback_guidance + source_route_hint
            _make_event(
                "r1",
                "get_stock_consensus",
                outcome="runtime_error",
                error_code="upstream_timeout",
                provider="cn_consensus_api",
                market_hint="US",
            ),
            _make_event(
                "r2",
                "get_stock_consensus",
                outcome="runtime_error",
                error_code="upstream_timeout",
                provider="cn_consensus_api",
                market_hint="US",
            ),
        ]
        proposals = diagnose_friction_events(events, min_occurrences=2)
        by_kind = {p.kind: p for p in proposals}

        assert "instruction_note" in by_kind
        note_prop = by_kind["instruction_note"]
        assert note_prop.risk_level == "low"
        assert note_prop.auto_eligible is True
        assert note_prop.patch["error_code"] == "financial_period_required"
        assert 0 < len(note_prop.patch["note"]) <= 160

        assert "fallback_guidance" in by_kind
        fb_prop = by_kind["fallback_guidance"]
        assert fb_prop.risk_level == "low"
        assert fb_prop.auto_eligible is True
        assert fb_prop.patch["error_code"] == "upstream_timeout"
        assert fb_prop.patch["guidance"]

        assert "source_route_hint" in by_kind
        route_prop = by_kind["source_route_hint"]
        assert route_prop.risk_level == "high"
        assert route_prop.auto_eligible is False
        assert route_prop.patch["market_hint"] == "US"
        assert route_prop.patch["provider"] == "cn_consensus_api"


class TestVerifierSandboxAndConflicts:
    def test_verify_alias_mapping_passes_sandbox_replay(self) -> None:
        events = [
            _make_event(
                "e1",
                "get_stock_kline",
                unknown_fields=("stock_code",),
                sample_args={"stock_code": "600519"},
            ),
            _make_event(
                "e2",
                "get_stock_kline",
                unknown_fields=("stock_code",),
                sample_args={"stock_code": "000858.SZ"},
            ),
        ]
        proposal = diagnose_friction_events(events, min_occurrences=2)[0]
        report = verify_proposal(proposal, events, RsiOverlaySnapshot.empty())
        assert report.passed is True
        assert report.replayed_samples == 2
        assert report.passed_samples == 2

    def test_verify_rejects_canonical_collision_and_static_conflict(self) -> None:
        events = [
            _make_event("e1", "get_stock_kline", sample_args={"asset": "600519.SH"}),
        ]
        canonical_collision = RsiProposal(
            proposal_id="rsi-bad1",
            fingerprint="fp1",
            tool_name="get_stock_kline",
            kind="alias_mapping",
            risk_level="low",
            auto_eligible=True,
            status="pending",
            title="bad",
            summary="bad",
            patch={"from_field": "asset", "to_field": "windcode"},
            evidence_count=2,
            sample_event_ids=("e1",),
            verification=None,
            created_at="2026-12-27T06:00:00Z",
            updated_at="2026-12-27T06:00:00Z",
        )
        rep1 = verify_proposal(canonical_collision, events, RsiOverlaySnapshot.empty())
        assert rep1.passed is False
        assert any(c["name"] == "no_canonical_collision" and not c["passed"] for c in rep1.checks)

        static_conflict = RsiProposal(
            proposal_id="rsi-bad2",
            fingerprint="fp2",
            tool_name="get_stock_kline",
            kind="alias_mapping",
            risk_level="low",
            auto_eligible=True,
            status="pending",
            title="bad",
            summary="bad",
            patch={"from_field": "symbol", "to_field": "asset"},
            evidence_count=2,
            sample_event_ids=("e1",),
            verification=None,
            created_at="2026-12-27T06:00:00Z",
            updated_at="2026-12-27T06:00:00Z",
        )
        rep2 = verify_proposal(static_conflict, events, RsiOverlaySnapshot.empty())
        assert rep2.passed is False
        assert any(c["name"] == "no_static_conflict" and not c["passed"] for c in rep2.checks)

    def test_verify_rejects_secret_or_duplicate_instruction_note(self) -> None:
        secret_prop = RsiProposal(
            proposal_id="rsi-sec",
            fingerprint="fp-sec",
            tool_name="get_stock_kline",
            kind="instruction_note",
            risk_level="low",
            auto_eligible=True,
            status="pending",
            title="sec",
            summary="sec",
            patch={"error_code": "bad", "note": "use api_key=abc1234567890 to query"},
            evidence_count=2,
            sample_event_ids=(),
            verification=None,
            created_at="2026-12-27T06:00:00Z",
            updated_at="2026-12-27T06:00:00Z",
        )
        rep = verify_proposal(secret_prop, [], RsiOverlaySnapshot.empty())
        assert rep.passed is False
        assert any(c["name"] == "secret_free" and not c["passed"] for c in rep.checks)

        dup_prop = RsiProposal(
            proposal_id="rsi-dup",
            fingerprint="fp-dup",
            tool_name="get_stock_kline",
            kind="instruction_note",
            risk_level="low",
            auto_eligible=True,
            status="pending",
            title="dup",
            summary="dup",
            patch={"error_code": "bad", "note": "existing note"},
            evidence_count=2,
            sample_event_ids=(),
            verification=None,
            created_at="2026-12-27T06:00:00Z",
            updated_at="2026-12-27T06:00:00Z",
        )
        snap = RsiOverlaySnapshot(
            alias_maps={},
            drop_fields={},
            instruction_notes={"get_stock_kline": ("existing note",)},
            fallback_hints={},
            active_proposal_ids={},
            revision=1,
        )
        rep_dup = verify_proposal(dup_prop, [], snap)
        assert rep_dup.passed is False
        assert any(c["name"] == "deduplicated" and not c["passed"] for c in rep_dup.checks)


class TestDataHubRSIServiceLifecycle:
    def test_end_to_end_evaluate_approve_reject_rollback_and_overlay_cache(self) -> None:
        svc = DataHubRSIService(None)

        # Seed: 1) low-risk alias_mapping, 2) medium-risk drop_unknown_field, 3) high-risk route_hint
        for _ in range(2):
            svc.record_invocation(
                tool_name="get_stock_quote",
                outcome="contract_violation",
                error_code="invalid_tool_arguments",
                unknown_fields=["ticker"],
                sample_args={"ticker": "600519.SH"},
                market_hint="CN",
            )
            svc.record_invocation(
                tool_name="get_stock_quote",
                outcome="contract_violation",
                error_code="invalid_tool_arguments",
                unknown_fields=["caller_trace"],
                sample_args={"assets": ["600519.SH"], "caller_trace": "dbg"},
                market_hint="CN",
            )
            svc.record_invocation(
                tool_name="get_stock_consensus",
                outcome="runtime_error",
                error_code="unsupported_overseas",
                provider="cn_consensus",
                market_hint="US",
            )

        res = svc.evaluate_cycle(auto_apply_low_risk=True, min_occurrences=2, actor="rsi_engine")
        auto_kinds = {p["kind"] for p in res["auto_activated"]}
        pending_kinds = {p["kind"] for p in res["pending_review"]}

        # Low-risk alias_mapping + fallback_guidance auto-activated
        assert "alias_mapping" in auto_kinds
        assert "fallback_guidance" in auto_kinds
        # Medium-risk drop_unknown_field & high-risk source_route_hint MUST NOT auto-activate
        assert "drop_unknown_field" in pending_kinds
        assert "source_route_hint" in pending_kinds
        assert "drop_unknown_field" not in auto_kinds
        assert "source_route_hint" not in auto_kinds

        snap1 = svc.get_overlay_snapshot()
        assert snap1.alias_maps == {"get_stock_quote": {"ticker": "assets"}}
        assert snap1.drop_fields == {}
        assert ("get_stock_consensus", "unsupported_overseas") in snap1.fallback_hints
        rev1 = snap1.revision
        # Cached instance returned on repeated reads
        assert svc.get_overlay_snapshot() is snap1

        # Explicitly approve medium-risk drop_unknown_field
        drop_prop = next(p for p in res["pending_review"] if p["kind"] == "drop_unknown_field")
        approved = svc.approve_proposal(
            drop_prop["proposal_id"], actor="leon", rationale="verified benign trace field"
        )
        assert approved["status"] == "active"
        assert approved["decided_by"] == "leon"

        snap2 = svc.get_overlay_snapshot()
        assert snap2.revision > rev1
        assert snap2.drop_fields == {"get_stock_quote": ("caller_trace",)}

        # Reject high-risk route hint
        route_prop = next(p for p in res["pending_review"] if p["kind"] == "source_route_hint")
        rejected = svc.reject_proposal(
            route_prop["proposal_id"], actor="leon", rationale="use web search for US consensus"
        )
        assert rejected["status"] == "rejected"

        # Rollback active alias_mapping
        alias_prop = next(p for p in res["auto_activated"] if p["kind"] == "alias_mapping")
        rolled = svc.rollback_proposal(
            alias_prop["proposal_id"], actor="leon", rationale="rollback test"
        )
        assert rolled["status"] == "rolled_back"

        snap3 = svc.get_overlay_snapshot()
        assert snap3.revision > snap2.revision
        assert "get_stock_quote" not in snap3.alias_maps

        # Re-running evaluate_cycle MUST NOT re-activate rolled_back or rejected proposals
        res2 = svc.evaluate_cycle(auto_apply_low_risk=True, min_occurrences=2)
        assert res2["auto_activated"] == []
        assert "get_stock_quote" not in svc.get_overlay_snapshot().alias_maps

        # Status KPIs match
        status = svc.get_status()
        assert status["total_events"] == 6
        assert status["violation_count"] == 4
        assert status["runtime_error_count"] == 2
        assert status["rolled_back_count"] == 1
        assert status["active_rules_count"] == 2
        assert status["pending_proposals_count"] == 0
        assert len(status["top_friction_tools"]) == 2
        assert len(status["recent_audits"]) >= 5

    def test_error_codes_and_state_guards(self) -> None:
        svc = DataHubRSIService(None)

        with pytest.raises(RsiError) as exc_nf:
            svc.approve_proposal("missing-id", actor="leon", rationale="x")
        assert exc_nf.value.status_code == 404
        assert exc_nf.value.code == "proposal_not_found"

        with pytest.raises(RsiError) as exc_actor:
            svc.approve_proposal("missing-id", actor="  ", rationale="x")
        assert exc_actor.value.status_code == 400
        assert exc_actor.value.code == "actor_required"

        for _ in range(2):
            svc.record_invocation(
                tool_name="get_stock_quote",
                outcome="contract_violation",
                error_code="invalid_tool_arguments",
                unknown_fields=["ticker"],
                sample_args={"ticker": "600519.SH"},
            )
        res = svc.evaluate_cycle(auto_apply_low_risk=True, min_occurrences=2)
        pid = res["auto_activated"][0]["proposal_id"]

        # Rejecting an active proposal -> 409
        with pytest.raises(RsiError) as exc_rej:
            svc.reject_proposal(pid, actor="leon", rationale="no")
        assert exc_rej.value.status_code == 409
        assert exc_rej.value.code == "proposal_active_use_rollback"

        # Rolling back twice -> second fails with 409
        svc.rollback_proposal(pid, actor="leon", rationale="revert")
        with pytest.raises(RsiError) as exc_rb:
            svc.rollback_proposal(pid, actor="leon", rationale="again")
        assert exc_rb.value.status_code == 409
        assert exc_rb.value.code == "proposal_not_active"

    def test_maybe_auto_evaluate_throttling_and_never_raises(self) -> None:
        svc = DataHubRSIService(None, auto_eval_cooldown_sec=60.0, auto_eval_min_events=3)

        # First 2 friction events do not trigger auto-eval
        for _ in range(2):
            svc.record_invocation(
                tool_name="get_stock_quote",
                outcome="contract_violation",
                error_code="invalid_tool_arguments",
                unknown_fields=["ticker"],
                sample_args={"ticker": "600519.SH"},
            )
            assert svc.maybe_auto_evaluate("get_stock_quote") is False

        # 3rd friction event triggers auto-eval and auto-activates low-risk alias
        svc.record_invocation(
            tool_name="get_stock_quote",
            outcome="contract_violation",
            error_code="invalid_tool_arguments",
            unknown_fields=["ticker"],
            sample_args={"ticker": "000858.SZ"},
        )
        assert svc.maybe_auto_evaluate("get_stock_quote") is True
        assert svc.get_overlay_snapshot().alias_maps == {"get_stock_quote": {"ticker": "assets"}}

        # Immediate subsequent friction events are throttled within 60s cooldown
        for _ in range(3):
            svc.record_invocation(
                tool_name="get_stock_quote",
                outcome="contract_violation",
                error_code="invalid_tool_arguments",
                unknown_fields=["stock_code"],
                sample_args={"stock_code": "600519.SH"},
            )
        assert svc.maybe_auto_evaluate("get_stock_quote") is False

        # record_invocation normalizes dict invalid_fields from ContractViolationError cleanly
        ev = svc.record_invocation(
            tool_name="get_intel_feed",
            outcome="contract_violation",
            error_code="invalid_tool_arguments",
            invalid_fields=[{"field": "days", "type": "int_type", "message": "bad"}],
        )
        assert ev is not None
        assert ev.invalid_fields == ("days",)

    def test_rsi_log_calls_avoid_reserved_logrecord_attributes(self) -> None:
        import ast
        import logging

        reserved = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__.keys()) | {
            "message",
            "asctime",
        }
        rsi_dir = Path(__file__).resolve().parents[2] / "app" / "research_web" / "datahub" / "rsi"
        violations: list[str] = []
        for py_file in sorted(rsi_dir.glob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "log"
                ):
                    for kw in node.keywords:
                        if kw.arg in reserved:
                            violations.append(f"{py_file.name}:{node.lineno}:{kw.arg}")
        assert violations == []

    def test_nested_dict_and_quoted_json_secrets_are_redacted(self) -> None:
        import json

        from app.research_web.datahub.rsi.models import contains_secret, redact_text

        svc = DataHubRSIService(None)
        ev = svc.record_invocation(
            tool_name="get_stock_quote",
            outcome="contract_violation",
            error_code="invalid_tool_arguments",
            sample_args={
                "headers": {
                    "api_key": "live_secret_123",
                    "password": "hunter2",
                    "nested_note": '{"token": "quoted_tok_999"}',
                },
                "items": [{"client_secret": "cs_xyz_999"}, "safe_val"],
                "raw_json": "{'api_key': 'single_quoted_777', 'passwd': 'abc'}",
            },
        )
        assert ev is not None
        serialized = json.dumps(ev.to_dict(), ensure_ascii=False)
        for leak in (
            "live_secret_123",
            "hunter2",
            "quoted_tok_999",
            "cs_xyz_999",
            "single_quoted_777",
        ):
            assert leak not in serialized
        assert ev.sample_args["headers"]["api_key"] == "[REDACTED]"
        assert ev.sample_args["headers"]["password"] == "[REDACTED]"
        assert contains_secret('{"api_key": "abc123"}') is True
        assert "abc123" not in redact_text('{"api_key": "abc123"}')
