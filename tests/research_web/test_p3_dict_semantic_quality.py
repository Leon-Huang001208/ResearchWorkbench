"""Deterministic tests for DataHub governance (R4.2, R6.2, R14, R15, R18) and HTTP routes."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.research_web.datahub.governance import (
    QUALITY_DIMENSIONS,
    SCENARIO_PRESETS,
    AnomalyErrorClassifier,
    BarObservation,
    DictionaryField,
    GapReconciliationEngine,
    GovernanceFacade,
    MaturityTransitionError,
    NLAmbiguityResolver,
    ScenarioQualityScorer,
    SemanticGovernanceError,
    SemanticMappingRegistry,
    SourceMaturityStateMachine,
    StandardDataDictionary,
    StorageLicensePolicy,
    StorageLicenseRegistry,
    SubjectIdentityRegistry,
    SubjectRecord,
    TradingCalendarVerifier,
    UniverseMember,
)
from app.research_web.main import create_app
from app.research_web.store import Store


class _FakeService:
    def __init__(self, store: Store) -> None:
        self.store = store
        self.maintenance = None
        self.service_only = False
        self.plugin_runtime_frozen = False
        self.plugin_inflight = 0

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None


@pytest.fixture()
def gov_client(tmp_path: Path):
    store = Store(tmp_path / "web-data")
    app = create_app(service=_FakeService(store))
    with TestClient(app) as client:
        yield client, store


# ===========================================================================
# 0. Strict Lazy SQLite Initialization (ZERO filesystem I/O in __init__)
# ===========================================================================


def test_governance_lazy_sqlite_performs_zero_filesystem_io_in_init(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "lazy_governance.sqlite3"
    facade = GovernanceFacade(db_path=db_path)

    # Instantiation and read-only lookups must not create directories or DB files.
    assert not db_path.parent.exists()
    assert not db_path.exists()
    assert len(facade.storage_licenses.list_policies()) >= 10
    assert facade.maturity.list_states() == []
    assert facade.subjects.resolve("600519.SH")["status"] == "matched"
    assert facade.nl_resolver.get_preferences("alice") == {}
    assert not db_path.exists()

    # First write lazily creates the database and persists state.
    facade.nl_resolver.set_preference("alice", "profit_scope", "net_profit_deducted")
    assert db_path.is_file()

    reloaded = GovernanceFacade(db_path=db_path)
    assert reloaded.nl_resolver.get_preferences("alice") == {"profit_scope": "net_profit_deducted"}


# ===========================================================================
# 1. R4.2 Storage License Policy & Fail-Closed Write-Back
# ===========================================================================


def test_storage_license_fail_closed_unknown_prohibited_and_classifications(tmp_path: Path) -> None:
    reg = StorageLicenseRegistry(tmp_path / "lic.sqlite3")

    # Unknown provider/endpoint MUST fail closed.
    unknown = reg.evaluate_write_back(
        provider_id="mystery_vendor",
        endpoint_id="mystery_feed",
        intended_target="local_research_db",
    )
    assert unknown.allowed is False
    assert unknown.action == "reject"
    assert unknown.storage_class == "unknown"
    assert unknown.reason == "unknown_storage_license_fail_closed"

    # Prohibited storage blocks DB AND short-term cache.
    for target in ("local_research_db", "short_term_cache"):
        prohibited = reg.evaluate_write_back(
            provider_id="proprietary_terminal",
            endpoint_id="restricted_feed",
            intended_target=target,
        )
        assert prohibited.allowed is False
        assert prohibited.action == "reject"
        assert prohibited.reason == "storage_prohibited_by_license"

    # pass_through_only (wind/wsq) rejects DB/cache persistence, allows session_ephemeral.
    wsq_db = reg.evaluate_write_back(
        provider_id="wind", endpoint_id="wsq", intended_target="local_research_db"
    )
    assert wsq_db.allowed is False
    assert wsq_db.action == "pass_through_only"
    assert wsq_db.recommended_target == "session_ephemeral"

    wsq_ephemeral = reg.evaluate_write_back(
        provider_id="wind", endpoint_id="wsq", intended_target="session_ephemeral"
    )
    assert wsq_ephemeral.allowed is True
    assert wsq_ephemeral.action == "ephemeral_only"
    assert wsq_ephemeral.effective_retention_days == 0

    # cache_ttl_only (openbb) downgrades DB write-back and enforces max retention.
    openbb_db = reg.evaluate_write_back(
        provider_id="openbb", endpoint_id="equity_daily", intended_target="local_research_db"
    )
    assert openbb_db.allowed is False
    assert openbb_db.action == "downgrade_to_cache_ttl"
    assert openbb_db.recommended_target == "short_term_cache"

    openbb_over = reg.evaluate_write_back(
        provider_id="openbb",
        endpoint_id="equity_daily",
        intended_target="short_term_cache",
        requested_retention_days=365,
    )
    assert openbb_over.allowed is False
    assert openbb_over.reason == "retention_exceeds_license_limit"

    openbb_ok = reg.evaluate_write_back(
        provider_id="openbb",
        endpoint_id="equity_daily",
        intended_target="short_term_cache",
        requested_retention_days=14,
    )
    assert openbb_ok.allowed is True
    assert openbb_ok.action == "write_short_term_cache"
    assert openbb_ok.effective_retention_days == 14

    # Redistribution & external export checks fail closed.
    wind_export = reg.evaluate_write_back(
        provider_id="wind",
        endpoint_id="wsd",
        intended_target="local_research_db",
        requested_external_export=True,
    )
    assert wind_export.allowed is False
    assert wind_export.reason == "external_redistribution_forbidden"

    tushare_team = reg.evaluate_write_back(
        provider_id="tushare",
        endpoint_id="daily",
        intended_target="local_research_db",
        requested_scope="team",
    )
    assert tushare_team.allowed is False
    assert tushare_team.reason == "redistribution_scope_exceeded"

    # Quality gate failure blocks DB write-back even for persist_allowed.
    bad_quality = reg.evaluate_write_back(
        provider_id="baostock",
        endpoint_id="daily",
        intended_target="local_research_db",
        quality_passed=False,
        quality_issues=("negative_volume",),
    )
    assert bad_quality.allowed is False
    assert bad_quality.action == "quarantine_or_reject"

    # Valid persist_allowed + quality passed + long-term research value succeeds.
    good = reg.evaluate_write_back(
        provider_id="baostock",
        endpoint_id="daily",
        intended_target="local_research_db",
        requested_scope="team",
    )
    assert good.allowed is True
    assert good.action == "persist_to_research_db"
    assert good.allow_backtest_archive is True

    # Custom policy persistence across instances.
    reg.upsert_policy(
        StorageLicensePolicy(
            provider_id="custom_exchange",
            endpoint_id="eod_bars",
            storage_class="persist_allowed",
            redistribution_scope="private",
            max_retention_days=365,
            license_basis="signed_exchange_eod_license",
            allow_backtest_archive=True,
        )
    )
    reloaded = StorageLicenseRegistry(tmp_path / "lic.sqlite3")
    custom_res = reloaded.evaluate_write_back(
        provider_id="custom_exchange",
        endpoint_id="eod_bars",
        intended_target="local_research_db",
    )
    assert custom_res.allowed is True
    assert custom_res.license_basis == "signed_exchange_eod_license"


# ===========================================================================
# 2. R14 Global Standard Data Dictionary & L0-L5 Maturity State Machine
# ===========================================================================


def test_standard_data_dictionary_domains_and_non_equivalence() -> None:
    dd = StandardDataDictionary()
    for domain in ("equities", "financials", "macro", "bonds", "funds", "announcements", "events"):
        fields = dd.list_fields(domain=domain)
        assert len(fields) >= 2, domain
        for item in fields:
            assert item.field_code.startswith(f"{domain}.")
            assert (
                item.unit
                and item.currency_rule
                and item.adjustment_semantics
                and item.pit_semantics
            )

    # Similar-but-non-equivalent financial metrics remain distinct and disclose warnings.
    rev = dd.require("financials.revenue")
    assert "financials.total_operating_revenue" in rev.non_equivalent_with
    lookup = dd.lookup_alias("净利润")
    assert lookup["status"] == "matched"
    assert "financials.net_profit_parent" in lookup["non_equivalent_warnings"]
    assert "financials.net_profit_deducted" in lookup["non_equivalent_warnings"]

    # Domain extension works without mutating existing canonical fields.
    ext = dd.register_extension(
        DictionaryField(
            field_code="macro.pmi_manufacturing",
            domain="macro",
            name_zh="制造业 PMI",
            name_en="Manufacturing PMI",
            data_type="decimal",
            unit="index_points",
            currency_rule="not_applicable",
            adjustment_semantics="seasonally_adjusted_official",
            pit_semantics="official_nbs_release_0930_cst",
            aliases=("pmi", "制造业PMI"),
        )
    )
    assert dd.require(ext.field_code).name_zh == "制造业 PMI"


def test_l0_to_l5_maturity_state_machine_enforces_gates_and_l5_user_approval(
    tmp_path: Path,
) -> None:
    sm = SourceMaturityStateMachine(tmp_path / "maturity.sqlite3")

    # Cannot jump directly to L1 or L4 without registering L0 first.
    with pytest.raises(MaturityTransitionError) as exc_init:
        sm.transition(source_id="new_vendor", capability_id="kline_daily", target_stage="L2")
    assert exc_init.value.code == "illegal_stage_jump"

    # L0: candidate
    r0 = sm.transition(source_id="new_vendor", capability_id="kline_daily", target_stage="L0")
    assert r0.stage == "L0"
    assert r0.stage_label == "candidate"
    assert r0.auto_selection_eligible is False

    # Illegal jump L0 -> L2 rejected.
    with pytest.raises(MaturityTransitionError) as exc_jump:
        sm.transition(source_id="new_vendor", capability_id="kline_daily", target_stage="L2")
    assert exc_jump.value.code == "illegal_stage_jump"

    # L0 -> L1 fails without required evidence, succeeds with evidence.
    with pytest.raises(MaturityTransitionError) as exc_l1:
        sm.transition(source_id="new_vendor", capability_id="kline_daily", target_stage="L1")
    assert exc_l1.value.code == "maturity_gate_prerequisites_missing"
    assert "doc_parsed" in exc_l1.value.missing_gates

    r1 = sm.transition(
        source_id="new_vendor",
        capability_id="kline_daily",
        target_stage="L1",
        evidence={"doc_parsed": True, "schema_fields": ["open", "high", "low", "close", "volume"]},
    )
    assert r1.stage == "L1" and r1.stage_label == "parsed"

    # L1 -> L2
    r2 = sm.transition(
        source_id="new_vendor",
        capability_id="kline_daily",
        target_stage="L2",
        evidence={"contract_tests_passed": True, "field_mappings_verified": True},
    )
    assert r2.stage == "L2" and r2.stage_label == "contract_tested"

    # L2 -> L3
    r3 = sm.transition(
        source_id="new_vendor",
        capability_id="kline_daily",
        target_stage="L3",
        evidence={
            "shadow_sample_count": 250,
            "shadow_discrepancy_rate": 0.001,
            "pit_check_passed": True,
        },
    )
    assert r3.stage == "L3" and r3.stage_label == "shadow_verified"
    assert r3.auto_selection_eligible is False

    # L3 -> L4 (admitted -> auto_selection_eligible immediately without waiting for L5!)
    r4 = sm.transition(
        source_id="new_vendor",
        capability_id="kline_daily",
        target_stage="L4",
        evidence={
            "storage_license_checked": True,
            "sample_verification_passed": True,
            "auth_scope_verified": True,
        },
    )
    assert r4.stage == "L4" and r4.stage_label == "admitted"
    assert r4.auto_selection_eligible is True
    assert r4.is_production_default is False

    # L4 -> L5 MUST reject without explicit user approval!
    with pytest.raises(MaturityTransitionError) as exc_l5:
        sm.transition(source_id="new_vendor", capability_id="kline_daily", target_stage="L5")
    assert exc_l5.value.code == "user_approval_required_for_l5"
    assert "user_approved" in exc_l5.value.missing_gates

    # L4 -> L5 succeeds with explicit user approval.
    r5 = sm.transition(
        source_id="new_vendor",
        capability_id="kline_daily",
        target_stage="L5",
        user_approved=True,
        approved_by="leon",
        approval_reason="7天影子核验零差异，批准升为日线默认源",
    )
    assert r5.stage == "L5" and r5.stage_label == "production_default"
    assert r5.is_production_default is True
    assert r5.approved_by == "leon"

    # Per-capability isolation: financials on same source is still unregistered (not L5!).
    assert sm.get_state("new_vendor", "financials") is None

    # Persists cleanly across reload.
    reloaded = SourceMaturityStateMachine(tmp_path / "maturity.sqlite3")
    persisted = reloaded.get_state("new_vendor", "kline_daily")
    assert persisted is not None and persisted.stage == "L5" and len(persisted.history) == 6


# ===========================================================================
# 3. R15 Master-Data, Semantic Mapping, Multi-Market Calendar & NL Disclosure
# ===========================================================================


def test_subject_identity_aliases_rename_and_delisted_history(tmp_path: Path) -> None:
    reg = SubjectIdentityRegistry(tmp_path / "subjects.sqlite3")

    # Cross-provider alias resolution for Moutai & Tencent & Apple.
    for provider, code in (
        ("wind", "600519.SH"),
        ("tushare", "600519.SH"),
        ("akshare", "sh600519"),
        ("tinysoft", "SH600519"),
        ("openbb", "600519.SS"),
    ):
        res = reg.resolve(code, provider_id=provider)
        assert res["status"] == "matched", (provider, code)
        assert res["match"]["canonical_id"] == "sec:cn:600519.SH"

    assert reg.resolve("0700.HK", provider_id="wind")["match"]["canonical_id"] == "sec:hk:00700.HK"
    assert (
        reg.resolve("HK00700", provider_id="tinysoft")["match"]["canonical_id"] == "sec:hk:00700.HK"
    )
    assert reg.resolve("AAPL.O", provider_id="wind")["match"]["canonical_id"] == "sec:us:AAPL.US"

    # Historical rename continuity (深发展A -> 平安银行).
    renamed_2010 = reg.resolve("深发展A", as_of="2010-06-01")
    assert renamed_2010["status"] == "matched"
    assert renamed_2010["match"]["canonical_id"] == "sec:cn:000001.SZ"
    assert renamed_2010["name_at_as_of"] == "深发展A"
    assert renamed_2010["active_at_as_of"] is True

    # Delisted history preservation.
    delisted = reg.resolve("退市博元", as_of="2020-01-01")
    assert delisted["status"] == "matched"
    assert delisted["match"]["status"] == "delisted"
    assert delisted["active_at_as_of"] is False

    # Lazy persistence of custom registration + rename + delist.
    reg.register_subject(
        SubjectRecord(
            canonical_id="sec:cn:830799.BJ",
            kind="security",
            primary_name="艾融软件",
            market="CN_BSE",
            list_date="2020-07-27",
            provider_aliases={"wind": ("830799.BJ",), "akshare": ("bj830799",)},
            history=(
                {
                    "event": "listed",
                    "name": "艾融软件",
                    "code": "830799.BJ",
                    "valid_from": "2020-07-27",
                    "valid_to": None,
                },
            ),
        )
    )
    reg.record_rename("sec:cn:830799.BJ", new_name="艾融科技", effective_date="2026-06-01")
    reloaded = SubjectIdentityRegistry(tmp_path / "subjects.sqlite3")
    resolved = reloaded.resolve("bj830799", provider_id="akshare", as_of="2026-06-15")
    assert resolved["match"]["primary_name"] == "艾融科技"
    assert resolved["name_at_as_of"] == "艾融科技"


def test_cross_provider_semantic_mapping_reversibility_and_non_equivalence() -> None:
    mapper = SemanticMappingRegistry()

    # Reversible unit/scale conversion: Tushare lots -> shares.
    vol = mapper.convert(provider_id="tushare", source_field="vol", raw_value=10000)
    assert vol["canonical_field_code"] == "equities.volume"
    assert vol["standard_value"] == "1E+6" or float(vol["standard_value"]) == 1_000_000.0
    assert float(vol["inverse_check_value"]) == 10_000.0
    assert vol["reversible"] is True

    # Cross-currency requires explicit FX rate.
    with pytest.raises(SemanticGovernanceError) as exc_fx:
        mapper.convert(provider_id="openbb", source_field="revenue_usd", raw_value="100")
    assert exc_fx.value.code == "fx_rate_required"

    fx_ok = mapper.convert(
        provider_id="openbb", source_field="revenue_usd", raw_value="100", fx_rate="7.2"
    )
    assert float(fx_ok["standard_value"]) == pytest.approx(720.0)
    assert float(fx_ok["inverse_check_value"]) == pytest.approx(100.0)

    # Similar-but-non-equivalent field MUST be rejected (net_profit vs net_profit_parent).
    with pytest.raises(SemanticGovernanceError) as exc_neq:
        mapper.convert(
            provider_id="vendor_alt",
            source_field="net_profit_incl_minority",
            raw_value=1000,
        )
    assert exc_neq.value.code == "semantic_mapping_not_equivalent"


def test_multi_market_calendar_hk_halfday_typhoon_us_dst_and_futures_night_t_plus_1() -> None:
    cal = TradingCalendarVerifier()
    cst = ZoneInfo("Asia/Shanghai")
    hkt = ZoneInfo("Asia/Hong_Kong")

    # 1. HKEX half-day (2026-12-24): morning open, afternoon closed.
    hk_am = cal.verify_timestamp(
        market="HKEX", timestamp=datetime(2026, 12, 24, 10, 30, tzinfo=hkt)
    )
    assert hk_am["is_trading_day"] is True
    assert hk_am["is_in_session"] is True
    assert hk_am["session_kind"] == "half_day"

    hk_pm = cal.verify_timestamp(market="HKEX", timestamp=datetime(2026, 12, 24, 14, 0, tzinfo=hkt))
    assert hk_pm["is_in_session"] is False
    assert hk_pm["session_kind"] == "half_day_afternoon_closed"

    # 2. HKEX typhoon full closure & Signal-8 morning delay.
    hk_typhoon_full = cal.verify_timestamp(
        market="HKEX",
        timestamp=datetime(2026, 9, 2, 10, 0, tzinfo=hkt),
        typhoon_closures=("2026-09-02",),
    )
    assert hk_typhoon_full["is_trading_day"] is False
    assert hk_typhoon_full["session_kind"] == "typhoon_suspended"

    hk_typhoon_am = cal.verify_timestamp(
        market="HKEX",
        timestamp=datetime(2026, 9, 3, 10, 30, tzinfo=hkt),
        typhoon_morning_delayed_dates=("2026-09-03",),
    )
    assert hk_typhoon_am["is_in_session"] is False
    assert hk_typhoon_am["session_kind"] == "typhoon_morning_suspended"

    hk_typhoon_pm = cal.verify_timestamp(
        market="HKEX",
        timestamp=datetime(2026, 9, 3, 14, 0, tzinfo=hkt),
        typhoon_morning_delayed_dates=("2026-09-03",),
    )
    assert hk_typhoon_pm["is_in_session"] is True
    assert hk_typhoon_pm["session_kind"] == "typhoon_afternoon_only"

    # 3. US DST shift: 14:00 UTC is 10:00 EDT (open) in summer, 09:00 EST (pre-open) in winter!
    us_summer = cal.verify_timestamp(
        market="US_NYSE", timestamp=datetime(2026, 7, 15, 14, 0, tzinfo=UTC)
    )
    assert us_summer["is_dst"] is True
    assert us_summer["tz_offset"] == "-0400"
    assert us_summer["is_in_session"] is True

    us_winter = cal.verify_timestamp(
        market="US_NYSE", timestamp=datetime(2026, 1, 15, 14, 0, tzinfo=UTC)
    )
    assert us_winter["is_dst"] is False
    assert us_winter["tz_offset"] == "-0500"
    assert us_winter["is_in_session"] is False

    # 4. CN Commodity Futures night session -> T+1 trading day attribution!
    # Friday 2026-06-12 21:30 CST belongs to Monday 2026-06-15!
    fri_night = cal.verify_timestamp(
        market="CN_FUTURES", timestamp=datetime(2026, 6, 12, 21, 30, tzinfo=cst)
    )
    assert fri_night["is_in_session"] is True
    assert fri_night["session_kind"] == "night_session"
    assert fri_night["attributed_trading_date"] == "2026-06-15"

    # Saturday 2026-06-13 01:00 CST (post-midnight leg) ALSO belongs to Monday 2026-06-15!
    sat_early = cal.verify_timestamp(
        market="CN_FUTURES", timestamp=datetime(2026, 6, 13, 1, 0, tzinfo=cst)
    )
    assert sat_early["is_in_session"] is True
    assert sat_early["session_kind"] == "night_session_after_midnight"
    assert sat_early["attributed_trading_date"] == "2026-06-15"

    # Evening before statutory holiday (2026-04-30 21:30 before 2026-05-01 Labor Day) -> no night session.
    pre_holiday = cal.verify_timestamp(
        market="CN_FUTURES", timestamp=datetime(2026, 4, 30, 21, 30, tzinfo=cst)
    )
    assert pre_holiday["is_in_session"] is False
    assert pre_holiday["session_kind"] == "night_session_cancelled_pre_holiday"


def test_nl_ambiguity_disclosure_and_user_preference_memory(tmp_path: Path) -> None:
    resolver = NLAmbiguityResolver(tmp_path / "nl.sqlite3")

    # Ambiguous query returns explicit structured disclosures, never silent guessing.
    res = resolver.resolve(
        query="帮我看一下宁德时代过去五年的股价走势和净利润增长情况",
        user_id="researcher_1",
        scenario="general_research",
    )
    assert res["silent_guessing_prevented"] is True
    dims = {d["dimension"]: d for d in res["disclosures"]}
    assert {"price_adjustment", "profit_scope", "statement_consolidation", "period_basis"} <= set(
        dims
    )
    assert all(d["disclosed_to_user"] is True for d in dims.values())
    assert dims["price_adjustment"]["chosen_value"] == "qfq"
    assert dims["profit_scope"]["chosen_value"] == "net_profit_parent"

    # Save user preference -> applied AND explicitly disclosed on subsequent resolutions!
    resolver.set_preference("researcher_1", "profit_scope", "net_profit_deducted")
    res_pref = resolver.resolve(
        query="查询贵州茅台近五年利润",
        user_id="researcher_1",
        scenario="general_research",
    )
    p_disc = next(d for d in res_pref["disclosures"] if d["dimension"] == "profit_scope")
    assert p_disc["chosen_value"] == "net_profit_deducted"
    assert p_disc["resolution_source"] == "user_preference"
    assert p_disc["disclosed_to_user"] is True

    # Explicit instruction overrides saved preference WITHOUT mutating it.
    res_explicit = resolver.resolve(
        query="查询贵州茅台近五年归母净利润（母公司报表）",
        user_id="researcher_1",
    )
    e_dims = {d["dimension"]: d for d in res_explicit["disclosures"]}
    assert e_dims["profit_scope"]["chosen_value"] == "net_profit_parent"
    assert e_dims["profit_scope"]["resolution_source"] == "explicit"
    assert e_dims["statement_consolidation"]["chosen_value"] == "parent"
    assert resolver.get_preferences("researcher_1")["profit_scope"] == "net_profit_deducted"

    # Locked backtest parameters cannot be overridden by NL.
    res_locked = resolver.resolve(
        query="按前复权看贵州茅台股价",
        user_id="researcher_1",
        locked_parameters={"price_adjustment": "none"},
    )
    l_disc = next(d for d in res_locked["disclosures"] if d["dimension"] == "price_adjustment")
    assert l_disc["chosen_value"] == "none"
    assert l_disc["resolution_source"] == "locked_backtest"


# ===========================================================================
# 4. R6.2 & R18 10-D Quality Scoring, Anomaly/Error & BSE 4-Day Gap Closure
# ===========================================================================


def test_ten_dimension_scenario_quality_scorer_hard_gates_and_unverified() -> None:
    scorer = ScenarioQualityScorer()
    assert len(QUALITY_DIMENSIONS) == 10
    for name, preset in SCENARIO_PRESETS.items():
        assert set(preset.weights) == set(QUALITY_DIMENSIONS), name
        assert sum(preset.weights.values()) == pytest.approx(1.0, abs=1e-9), name

    # High composite score CANNOT override a failed hard gate in backtest_pit!
    failed_gate = scorer.score(
        source_id="fast_feed",
        capability_id="stock_daily",
        scenario="backtest_pit",
        metrics={
            "completeness": 1.0,
            "timeliness": 1.0,
            "accuracy": 1.0,
            "consistency": 1.0,
            "pit_fidelity": 0.50,  # fails backtest_pit hard gate (0.90)
            "universe_coverage": 1.0,
            "schema_stability": 1.0,
            "provenance": 1.0,
            "license_compliance": 1.0,
            "latency": 1.0,
        },
        sample_size=1000,
    )
    assert failed_gate["composite_score"] > 85.0
    assert failed_gate["hard_gate_passed"] is False
    assert failed_gate["status"] == "gate_failed"
    assert failed_gate["recommended_for_scenario"] is False
    assert failed_gate["failed_hard_gates"][0]["dimension"] == "pit_fidelity"

    # Unverified hard gate dimensions yield status="unverified", never silently scored as 0!
    unverified = scorer.score(
        source_id="brand_new",
        capability_id="stock_daily",
        scenario="weekly_report",
        metrics={"completeness": 0.99, "timeliness": 0.95},
    )
    assert unverified["status"] == "unverified"
    assert "accuracy" in unverified["unverified_hard_gates"]
    assert "provenance" in unverified["unverified_dimensions"]

    # Clean passing score across all 10 dimensions.
    passing = scorer.score(
        source_id="baostock",
        capability_id="stock_daily",
        scenario="fundamental_model",
        metrics={dim: 0.96 for dim in QUALITY_DIMENSIONS} | {"license_compliance": 1.0},
        sample_size=5000,
        verified_scope="CN_A 2020-2026",
    )
    assert passing["status"] == "verified"
    assert passing["hard_gate_passed"] is True
    assert passing["recommended_for_scenario"] is True
    assert passing["composite_score"] >= 96.0


def test_anomaly_vs_error_classifier_separates_limits_suspension_and_errors() -> None:
    clf = AnomalyErrorClassifier()

    # ChiNext 20% limit-up -> market_anomaly (NOT data_error!)
    chinext_up = clf.classify_bar(
        BarObservation(
            symbol="300750.SZ",
            trade_date="2026-06-10",
            open=200.0,
            high=240.0,
            low=199.0,
            close=240.0,
            prev_close=200.0,
            volume=5_000_000,
            board="CN_CHINEXT",
        )
    )
    assert chinext_up["classification"] == "market_anomaly"
    assert chinext_up["preserve_raw_record"] is True
    assert chinext_up["auto_mutate_forbidden"] is True
    assert chinext_up["action"] == "annotate_and_preserve"

    # BSE 30% limit-down -> market_anomaly (NOT data_error!)
    bse_down = clf.classify_bar(
        BarObservation(
            symbol="430047.BJ",
            trade_date="2026-06-10",
            open=19.0,
            high=19.5,
            low=14.0,
            close=14.0,
            prev_close=20.0,
            volume=800_000,
            board="CN_BSE",
        )
    )
    assert bse_down["classification"] == "market_anomaly"
    assert "cn_bse_limit_down_30pct" in bse_down["reasons"]

    # Full-day suspension -> market_anomaly (NOT data_error!)
    suspended = clf.classify_bar(
        BarObservation(
            symbol="600519.SH",
            trade_date="2026-06-10",
            open=1500.0,
            high=1500.0,
            low=1500.0,
            close=1500.0,
            volume=0.0,
            is_suspended=True,
        )
    )
    assert suspended["classification"] == "market_anomaly"
    assert suspended["category"] == "trading_suspension"

    # Negative volume -> data_error!
    neg_vol = clf.classify_bar(
        BarObservation(
            symbol="600519.SH",
            trade_date="2026-06-10",
            open=1500.0,
            high=1520.0,
            low=1490.0,
            close=1510.0,
            volume=-100.0,
        )
    )
    assert neg_vol["classification"] == "data_error"
    assert "negative_volume" in neg_vol["reasons"]
    assert neg_vol["action"] == "quarantine_error"

    # Impossible high < low -> data_error!
    bad_hl = clf.classify_bar(
        BarObservation(
            symbol="600519.SH",
            trade_date="2026-06-10",
            open=1500.0,
            high=1480.0,
            low=1510.0,
            close=1505.0,
            volume=100_000.0,
        )
    )
    assert bad_hl["classification"] == "data_error"
    assert "impossible_high_below_low" in bad_hl["reasons"]


def test_bse_four_day_gap_reconciliation_and_tiered_auto_repair() -> None:
    engine = GapReconciliationEngine()
    universe = [
        UniverseMember(symbol="430047.BJ", list_date="2020-11-24", authorized=True),
        UniverseMember(symbol="830799.BJ", list_date="2020-07-27", authorized=True),
        UniverseMember(symbol="870001.BJ", list_date="2021-01-01", authorized=False),
    ]
    # 5 trading days: 2026-06-08 (Mon) .. 2026-06-12 (Fri).
    # BSE missing 4 consecutive days (06-08, 06-09, 06-10, 06-11) for both authorized symbols; only 06-12 present!
    catalog_present = [("430047.BJ", "2026-06-12"), ("830799.BJ", "2026-06-12")]
    # Day 1 (06-08) is actually in raw partition (catalog drift only -> re-index without upstream download!).
    raw_present = [("430047.BJ", "2026-06-08"), ("830799.BJ", "2026-06-08")]

    tier1_calls: list[tuple[str, str]] = []
    tier2_calls: list[tuple[str, str, str]] = []

    def tier1_fetch(sym: str, td: str):
        tier1_calls.append((sym, td))
        if td == "2026-06-09":
            return {"symbol": sym, "trade_date": td, "close": 18.5}
        return None

    def tier2_fetch(source: str, sym: str, td: str):
        tier2_calls.append((source, sym, td))
        if source == "akshare" and td in {"2026-06-10", "2026-06-11"}:
            return {"symbol": sym, "trade_date": td, "close": 18.8}
        return None

    result = engine.reconcile(
        market="CN_BSE",
        start_date=date(2026, 6, 8),
        end_date=date(2026, 6, 12),
        universe=universe,
        catalog_present=catalog_present,
        raw_partition_present=raw_present,
        primary_source="baostock",
        fallback_sources=("akshare", "tushare"),
        tier1_fetcher=tier1_fetch,
        tier2_fetcher=tier2_fetch,
    )

    # All 8 authorized BSE 4-day gaps (2 symbols x 4 days) closed without inventing synthetic prices!
    assert result["authorized_universe_records"] == 10
    assert result["actual_effective_records"] == 10
    assert result["authorized_coverage_ratio"] == 1.0
    assert result["synthetic_price_generation_forbidden"] is True
    assert result["synthetic_rows_inserted"] == 0

    # Raw partition day (06-08) was re-indexed locally without invoking upstream tier1_fetch!
    assert all(td != "2026-06-08" for _, td in tier1_calls)
    gaps_by_key = {(g["symbol"], g["trade_date"]): g for g in result["gaps"]}
    assert gaps_by_key[("430047.BJ", "2026-06-08")]["gap_class"] == "catalog_index_drift"
    assert gaps_by_key[("430047.BJ", "2026-06-08")]["resolved_source"] == "local_raw_reindex"
    assert gaps_by_key[("430047.BJ", "2026-06-09")]["resolved_by_tier"] == "tier1_idempotent_retry"
    assert gaps_by_key[("430047.BJ", "2026-06-10")]["resolved_by_tier"] == "tier2_fallback_source"
    assert gaps_by_key[("430047.BJ", "2026-06-11")]["resolved_by_tier"] == "tier2_fallback_source"
    # Unauthorized symbol 870001.BJ stayed entitlement_gap -> Tier 3 manual escalation (never backfilled).
    assert gaps_by_key[("870001.BJ", "2026-06-08")]["gap_class"] == "entitlement_gap"
    assert gaps_by_key[("870001.BJ", "2026-06-08")]["repair_tier"] == "tier3_manual_escalation"
    assert gaps_by_key[("870001.BJ", "2026-06-08")]["resolved"] is False

    # Locked-source backtest refuses Tier 2 fallback switching and escalates to Tier 3.
    locked = engine.reconcile(
        market="CN_BSE",
        start_date=date(2026, 6, 10),
        end_date=date(2026, 6, 10),
        universe=[UniverseMember(symbol="430047.BJ", authorized=True)],
        catalog_present=[],
        locked_source_backtest=True,
        tier1_fetcher=lambda _s, _d: None,
        tier2_fetcher=tier2_fetch,
    )
    assert locked["unresolved_gap_count"] == 1
    assert locked["gaps"][0]["repair_tier"] == "tier3_manual_escalation"
    assert locked["synthetic_rows_inserted"] == 0


# ===========================================================================
# 5. FastAPI HTTP Endpoints & Write Guard Enforcement
# ===========================================================================


def test_governance_http_routes_and_write_guard(gov_client) -> None:
    client, _store = gov_client
    write_headers = {"X-Research-User-Action": "?1"}

    # Write guard: missing X-Research-User-Action -> 403!
    denied = client.post(
        "/api/research/datahub/governance/storage-license/evaluate",
        json={"provider_id": "wind", "endpoint_id": "wsq"},
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "explicit_user_action_required"

    # Write guard: payload > 64 KiB -> 413!
    oversized = client.post(
        "/api/research/datahub/governance/nl/resolve",
        content=("{" + '"query":"' + ("a" * 70_000) + '"}').encode("utf-8"),
        headers={**write_headers, "Content-Type": "application/json"},
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "event_request_too_large"

    # R4.2 GET policies + POST fail-closed evaluation
    policies = client.get(
        "/api/research/datahub/governance/storage-license/policies?provider_id=wind"
    )
    assert policies.status_code == 200
    assert policies.json()["count"] >= 3

    eval_unknown = client.post(
        "/api/research/datahub/governance/storage-license/evaluate",
        json={"provider_id": "unknown_src", "endpoint_id": "bars"},
        headers=write_headers,
    )
    assert eval_unknown.status_code == 200
    assert eval_unknown.json()["allowed"] is False
    assert eval_unknown.json()["reason"] == "unknown_storage_license_fail_closed"

    # R14 GET dictionary + L0->L5 transitions via HTTP
    fields = client.get("/api/research/datahub/governance/dictionary/fields?domain=financials")
    assert fields.status_code == 200
    assert fields.json()["count"] >= 5

    single_field = client.get(
        "/api/research/datahub/governance/dictionary/fields/financials.net_profit_parent"
    )
    assert single_field.status_code == 200
    assert single_field.json()["unit"] == "CNY"

    l0 = client.post(
        "/api/research/datahub/governance/maturity/transition",
        json={"source_id": "demo_src", "capability_id": "daily_bars", "target_stage": "L0"},
        headers=write_headers,
    )
    assert l0.status_code == 200
    assert l0.json()["stage"] == "L0"

    bad_jump = client.post(
        "/api/research/datahub/governance/maturity/transition",
        json={"source_id": "demo_src", "capability_id": "daily_bars", "target_stage": "L4"},
        headers=write_headers,
    )
    assert bad_jump.status_code == 409
    assert bad_jump.json()["error"]["code"] == "illegal_stage_jump"

    listed_maturity = client.get("/api/research/datahub/governance/maturity?source_id=demo_src")
    assert listed_maturity.status_code == 200
    assert listed_maturity.json()["count"] == 1

    # R15 subjects resolve & register + semantic conversion + calendar verify + NL resolve & pref
    resolved = client.get(
        "/api/research/datahub/governance/subjects/resolve?q=SH600519&provider_id=tinysoft"
    )
    assert resolved.status_code == 200
    assert resolved.json()["match"]["canonical_id"] == "sec:cn:600519.SH"

    created_sub = client.post(
        "/api/research/datahub/governance/subjects",
        json={
            "canonical_id": "sec:cn:835185.BJ",
            "kind": "security",
            "primary_name": "贝特瑞",
            "market": "CN_BSE",
            "provider_aliases": {"wind": ["835185.BJ"], "akshare": ["bj835185"]},
        },
        headers=write_headers,
    )
    assert created_sub.status_code == 200
    assert created_sub.json()["canonical_id"] == "sec:cn:835185.BJ"

    conv = client.post(
        "/api/research/datahub/governance/semantics/convert",
        json={"provider_id": "tushare", "source_field": "vol", "raw_value": 500},
        headers=write_headers,
    )
    assert conv.status_code == 200
    assert float(conv.json()["standard_value"]) == 50_000.0

    cal_res = client.post(
        "/api/research/datahub/governance/calendar/verify",
        json={"market": "CN_FUTURES", "timestamp": "2026-06-12T21:30:00+08:00"},
        headers=write_headers,
    )
    assert cal_res.status_code == 200
    assert cal_res.json()["attributed_trading_date"] == "2026-06-15"

    pref_res = client.put(
        "/api/research/datahub/governance/nl/preferences/u_demo",
        json={"dimension": "profit_scope", "preferred_value": "net_profit_deducted"},
        headers=write_headers,
    )
    assert pref_res.status_code == 200

    nl_res = client.post(
        "/api/research/datahub/governance/nl/resolve",
        json={"query": "查贵州茅台净利润和股价走势", "user_id": "u_demo"},
        headers=write_headers,
    )
    assert nl_res.status_code == 200
    assert nl_res.json()["resolved_parameters"]["profit_scope"] == "net_profit_deducted"
    assert len(nl_res.json()["disclosures"]) >= 2

    # R6.2 & R18 quality score, anomaly classifier, and gap reconciliation via HTTP
    score_res = client.post(
        "/api/research/datahub/governance/quality/score",
        json={
            "source_id": "baostock",
            "capability_id": "stock_daily",
            "scenario": "backtest_pit",
            "metrics": {dim: 0.95 for dim in QUALITY_DIMENSIONS} | {"license_compliance": 1.0},
            "sample_size": 1000,
        },
        headers=write_headers,
    )
    assert score_res.status_code == 200
    assert score_res.json()["status"] == "verified"

    clf_res = client.post(
        "/api/research/datahub/governance/quality/classify",
        json={
            "symbol": "430047.BJ",
            "trade_date": "2026-06-10",
            "open": 10.0,
            "high": 13.0,
            "low": 10.0,
            "close": 13.0,
            "prev_close": 10.0,
            "volume": 100000,
            "board": "CN_BSE",
        },
        headers=write_headers,
    )
    assert clf_res.status_code == 200
    assert clf_res.json()["classification"] == "market_anomaly"

    gap_res = client.post(
        "/api/research/datahub/governance/quality/reconcile-gaps",
        json={
            "market": "CN_BSE",
            "start_date": "2026-06-08",
            "end_date": "2026-06-12",
            "universe": [{"symbol": "430047.BJ", "list_date": "2020-11-24", "authorized": True}],
            "catalog_present": [["430047.BJ", "2026-06-12"]],
            "raw_partition_present": [["430047.BJ", "2026-06-08"]],
        },
        headers=write_headers,
    )
    assert gap_res.status_code == 200
    assert gap_res.json()["detected_gap_count"] == 4
    assert gap_res.json()["synthetic_price_generation_forbidden"] is True
    assert gap_res.json()["synthetic_rows_inserted"] == 0
