"""Comprehensive deterministic tests for DataHub P3 execution governance (R5, R7, R11, R16, R17)."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.research_web.datahub.execution import (
    RESOURCES_12,
    AutoEnrollmentCandidate,
    ConnectionOptimizationPolicy,
    DataHubExecutionFacade,
    DependentConsumer,
    DeprecationMetadata,
    DownstreamDependent,
    DynamicSourceRouter,
    EnrollmentQuotaBudget,
    LicensedConnection,
    RoutingLifecycleError,
    SingleflightCoalescer,
    StorageObservation,
    StoreSnapshotState,
    TierPolicyError,
    TierPolicyManager,
    ToolVersionContract,
    ToolVersioningError,
    ToolVersionRegistry,
    UnifiedResourceScheduler,
    VersionManifestManager,
    build_singleflight_key,
    estimate_query_cost,
    forecast_storage_growth,
    optimize_connection_selection,
    plan_multi_domain_query,
    validate_declarative_source_spec,
)
from app.research_web.datahub.execution.query_scheduler import QuerySchedulerError
from app.research_web.main import create_app


def _user_headers(body: dict) -> dict[str, str]:
    raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    return {
        "X-Research-User-Action": "?1",
        "Content-Type": "application/json",
        "Content-Length": str(len(raw)),
    }


def test_lazy_sqlite_initialization_performs_zero_io_in_init(tmp_path: Path) -> None:
    data_root = tmp_path / "never_created_on_init"
    facade = DataHubExecutionFacade(data_root=data_root)
    assert not data_root.exists()
    assert not (data_root / "datahub_execution.sqlite3").exists()

    # First real operation initializes SQLite lazily
    tiers = facade.tiers.list_tier_policies()
    assert [t["tier"] for t in tiers] == ["S", "A", "B", "C"]
    assert (data_root / "datahub_execution.sqlite3").is_file()


def test_r5_four_tier_policy_and_quota_bounded_auto_enrollment(tmp_path: Path) -> None:
    db = tmp_path / "tiers.sqlite3"
    budget = EnrollmentQuotaBudget(
        storage_cap_mb=1000.0,
        daily_api_calls_cap=500,
        monthly_cost_cap_cny=100.0,
    )
    mgr = TierPolicyManager(db_path=db, budget=budget)

    # 1. Within remaining quota -> auto-enrolled
    res_ok = mgr.propose_auto_enrollment(
        AutoEnrollmentCandidate(
            dataset_id="cn_equity_daily_bars",
            domain="equity",
            tier="S",
            estimated_storage_mb=400.0,
            estimated_daily_api_calls=200,
            estimated_monthly_cost_cny=0.0,
            storage_permitted=True,
            update_mechanism="scheduled",
        )
    )
    assert res_ok["status"] == "auto_enrolled"
    assert res_ok["budget"]["remaining_storage_mb"] == 600.0
    assert res_ok["budget"]["remaining_daily_api_calls"] == 300

    # 2. Storage license forbidden -> immediately rejected, never enrolled
    res_lic = mgr.propose_auto_enrollment(
        AutoEnrollmentCandidate(
            dataset_id="vendor_no_store_feed",
            domain="news",
            tier="C",
            estimated_storage_mb=10.0,
            estimated_daily_api_calls=10,
            storage_permitted=False,
            update_mechanism="on_demand",
        )
    )
    assert res_lic["status"] == "rejected_license_forbidden"
    assert "storage_license_forbidden" in res_lic["exceeded_constraints"]

    # 3. Over remaining storage & API call quota -> queued for explicit user approval (NEVER silently exceeds!)
    res_over = mgr.propose_auto_enrollment(
        AutoEnrollmentCandidate(
            dataset_id="global_tick_archive",
            domain="derivatives",
            tier="B",
            estimated_storage_mb=800.0,
            estimated_daily_api_calls=400,
            estimated_monthly_cost_cny=50.0,
            storage_permitted=True,
            update_mechanism="scheduled",
        )
    )
    assert res_over["status"] == "pending_user_approval"
    assert "global_storage_quota_exceeded" in res_over["exceeded_constraints"]
    assert "global_api_call_quota_exceeded" in res_over["exceeded_constraints"]
    approval_id = res_over["approval_id"]
    assert approval_id is not None
    # Budget untouched
    assert mgr.get_budget()["used_storage_mb"] == 400.0

    # 4. Approving without raising budget is rejected
    with pytest.raises(TierPolicyError) as exc_info:
        mgr.review_approval(approval_id, "approve", raise_budget=False)
    assert exc_info.value.code == "budget_still_exceeded"

    # 5. Approving with explicit budget raise enrolls cleanly & persists across reload
    approved = mgr.review_approval(approval_id, "approve", raise_budget=True, reviewer="lead_pm")
    assert approved["status"] == "approved"
    assert approved["record"]["enrollment_mode"] == "user_approved"
    assert approved["budget"]["storage_cap_mb"] == 1200.0

    reloaded = TierPolicyManager(db_path=db)
    assert len(reloaded.list_enrolled_datasets()) == 2


def test_r7_declarative_spec_l4_routing_retirement_and_anti_rotation_bypass(tmp_path: Path) -> None:
    # 1. Plaintext secret in declarative spec MUST be rejected
    bad_spec = {
        "source_id": "bad_vendor",
        "name": "Bad Vendor",
        "vendor": "BadCorp",
        "protocol": "api",
        "auth_type": "api_key",
        "api_key": "sk-plaintext-leak",
        "capabilities": [{"capability_id": "kline", "domain": "equity", "readiness_level": "L4"}],
    }
    bad_val = validate_declarative_source_spec(bad_spec)
    assert bad_val["valid"] is False
    assert any(err.startswith("plaintext_secret_forbidden:") for err in bad_val["errors"])

    # 2. Dynamic L4+ router admits ONLY L4+ healthy sources by priority/cost
    router = DynamicSourceRouter(db_path=tmp_path / "routing.sqlite3")
    router.register_source_spec(
        {
            "source_id": "src_l3_unready",
            "name": "L3 Beta Source",
            "vendor": "BetaCo",
            "protocol": "plugin",
            "plugin_entrypoint": "my_plugin.adapter:load_source",
            "auth_type": "credential_ref",
            "capabilities": [
                {
                    "capability_id": "cn_daily",
                    "domain": "equity",
                    "readiness_level": "L3",
                    "priority": 1,
                    "cost_per_call": 0.0,
                    "quality_score": 99.0,
                }
            ],
        }
    )
    router.register_source_spec(
        {
            "source_id": "src_l4_expensive",
            "name": "L4 Expensive",
            "vendor": "VendorA",
            "protocol": "api",
            "auth_type": "credential_ref",
            "capabilities": [
                {
                    "capability_id": "cn_daily",
                    "domain": "equity",
                    "readiness_level": "L4",
                    "priority": 10,
                    "cost_per_call": 0.05,
                    "quality_score": 92.0,
                }
            ],
        }
    )
    router.register_source_spec(
        {
            "source_id": "src_l5_optimal",
            "name": "L5 Optimal",
            "vendor": "VendorB",
            "protocol": "mcp",
            "auth_type": "credential_ref",
            "capabilities": [
                {
                    "capability_id": "cn_daily",
                    "domain": "equity",
                    "readiness_level": "L5",
                    "priority": 10,
                    "cost_per_call": 0.01,
                    "quality_score": 96.0,
                }
            ],
            "connections": [
                {
                    "connection_id": "seat_high",
                    "account_group": "team_a",
                    "authorized_tenants": ["t1"],
                    "authorized_purposes": ["research"],
                    "cost_per_call": 0.03,
                    "remaining_quota": 5000,
                    "status": "healthy",
                },
                {
                    "connection_id": "seat_low",
                    "account_group": "team_a",
                    "authorized_tenants": ["t1"],
                    "authorized_purposes": ["research"],
                    "cost_per_call": 0.005,
                    "remaining_quota": 2000,
                    "status": "healthy",
                },
            ],
        }
    )
    router.set_domain_default("equity", "src_l4_expensive")

    routed = router.select_route(
        domain="equity", tenant_id="t1", purpose="research", required_calls=10
    )
    assert routed["selected"]["source_id"] == "src_l5_optimal"
    assert routed["selected"]["connection"]["connection_id"] == "seat_low"
    assert routed["selected"]["estimated_total_cost"] == pytest.approx(0.05)
    # L3 source explicitly rejected with readiness_below_l4
    assert any(
        r["source_id"] == "src_l3_unready" and r["reason"] == "readiness_below_l4"
        for r in routed["rejected"]
    )
    # Temporary routing never mutates long-term default source
    assert routed["default_source_preserved"] == "src_l4_expensive"

    # 3. Multi-connection optimizer STRICTLY FORBIDS credential/account rotation bypass
    conns = [
        LicensedConnection(
            connection_id="acct1_primary",
            source_id="wind",
            vendor="Wind",
            account_group="acct_1",
            authorized_tenants=("t1",),
            authorized_purposes=("research",),
            cost_per_call=0.01,
            remaining_quota=1000,
            status="rate_limited",
        ),
        LicensedConnection(
            connection_id="acct2_sibling",
            source_id="wind",
            vendor="Wind",
            account_group="acct_2",
            authorized_tenants=("t1",),
            authorized_purposes=("research",),
            cost_per_call=0.01,
            remaining_quota=1000,
            status="healthy",
        ),
    ]
    # Explicit rotation flags rejected
    with pytest.raises(RoutingLifecycleError) as exc_flag:
        optimize_connection_selection(
            conns,
            ConnectionOptimizationPolicy(tenant_id="t1", rotate_accounts=True),
        )
    assert exc_flag.value.code == "rotation_bypass_forbidden"
    assert exc_flag.value.status_code == 403

    # Explicit evade_rate_limit strategy rejected
    with pytest.raises(RoutingLifecycleError) as exc_strat:
        optimize_connection_selection(
            conns,
            ConnectionOptimizationPolicy(tenant_id="t1", strategy="rate_limit_evasion"),
        )
    assert exc_strat.value.code == "rotation_bypass_forbidden"

    # Implicit cross-account hop when primary is rate_limited rejected
    with pytest.raises(RoutingLifecycleError) as exc_hop:
        optimize_connection_selection(
            conns,
            ConnectionOptimizationPolicy(tenant_id="t1", primary_connection_id="acct1_primary"),
        )
    assert exc_hop.value.code == "rotation_bypass_forbidden"

    # 4. Retirement workflow checks active downstream dependents & requires user confirmation
    router.register_downstream_dependent(
        DownstreamDependent(
            dependent_id="strat_alpha_weekly",
            dependent_type="strategy",
            source_id="src_l4_expensive",
            active=True,
        )
    )
    proposal = router.request_or_execute_retirement(
        "src_l4_expensive", reason="vendor deprecated", user_confirmed=False
    )
    assert proposal["status"] == "pending_user_confirmation"
    assert proposal["dependent_count"] == 1
    assert proposal["can_retire_without_override"] is False

    with pytest.raises(RoutingLifecycleError) as exc_ret:
        router.request_or_execute_retirement(
            "src_l4_expensive",
            reason="vendor deprecated",
            user_confirmed=True,
            acknowledge_dependents=False,
        )
    assert exc_ret.value.code == "downstream_dependents_active"

    retired = router.request_or_execute_retirement(
        "src_l4_expensive",
        reason="vendor deprecated",
        user_confirmed=True,
        acknowledge_dependents=True,
        actor="user_admin",
    )
    assert retired["status"] == "retired"
    assert retired["lineage_preserved"] is True


def test_r11_dual_major_tool_versioning_and_downstream_impact_analyzer(tmp_path: Path) -> None:
    registry = ToolVersionRegistry(db_path=tmp_path / "tools.sqlite3")

    # Concurrent v1 and v2 execution without conflict
    v1_call = registry.resolve_tool_invocation(
        "get_stock_kline",
        tool_version="v1",
        arguments={"symbol": "600519.SH", "start_date": "2025-01-01", "end_date": "2025-12-31"},
    )
    v2_call = registry.resolve_tool_invocation(
        "get_stock_kline",
        tool_version="v2",
        arguments={"symbol": "600519.SH", "start_date": "2025-01-01", "end_date": "2025-12-31"},
    )
    assert v1_call["tool_version"] == "v1"
    assert v1_call["resolved_arguments"]["adjust"] == "none"
    assert v1_call["semantic_rules"]["adjustment_default"] == "none"
    assert len(v1_call["deprecation_warnings"]) == 1
    assert v1_call["deprecation_warnings"][0]["replacement_version"] == "v2"

    assert v2_call["tool_version"] == "v2"
    assert v2_call["resolved_arguments"]["adjustment_mode"] == "qfq_pit"
    assert v2_call["semantic_rules"]["adjustment_default"] == "qfq_pit"
    assert v2_call["deprecation_warnings"] == []
    assert v2_call["concurrent_major_versions"] == ["v1", "v2"]

    # Register downstream report + strategy + workflow pinned to v1
    registry.register_dependent(
        DependentConsumer(
            consumer_id="strategy_mean_rev",
            consumer_type="strategy",
            tool_id="get_stock_kline",
            pinned_version="v1",
            used_params=("symbol", "period", "adjust"),
            consumed_fields=("trade_date", "close", "volume"),
            depends_on_defaults=True,
            critical_reproducibility=True,
        )
    )
    registry.register_dependent(
        DependentConsumer(
            consumer_id="report_weekly_macro",
            consumer_type="report",
            tool_id="get_stock_kline",
            pinned_version="v1",
            used_params=("symbol",),
            consumed_fields=("trade_date", "close"),
            depends_on_defaults=True,
            critical_reproducibility=False,
        )
    )

    impact = registry.analyze_major_bump_impact("get_stock_kline", "v1", "v2")
    assert impact["total_pinned_consumers"] == 2
    assert impact["breaking_consumers"] == 1
    assert impact["semantic_review_consumers"] == 1
    assert impact["can_retire_from_version"] is False

    by_id = {c["consumer_id"]: c for c in impact["consumers"]}
    strat = by_id["strategy_mean_rev"]
    assert strat["impact_severity"] == "breaking"
    action_types = {a["action_type"] for a in strat["migration_actions"]}
    assert {"rename_param", "rename_output_field", "verify_semantic_change"} <= action_types
    assert all(a["requires_user_confirmation"] for a in strat["migration_actions"])

    # Retiring v1 while pinned consumers remain is blocked
    with pytest.raises(ToolVersioningError) as exc_ret:
        registry.retire_version("get_stock_kline", "v1", user_confirmed=True)
    assert exc_ret.value.code == "active_dependents_block_retirement"

    # Register and deprecate a custom tool with sunset notice
    registry.register_contract(
        ToolVersionContract(
            tool_id="get_custom_factor",
            tool_version="v1",
            semver="1.0.0",
            required_params=("symbol",),
            output_fields={"factor_val": "float"},
        )
    )
    dep_res = registry.deprecate_version(
        "get_custom_factor",
        "v1",
        DeprecationMetadata(
            deprecated_since="2026-12-01",
            sunset_date="2027-06-01",
            replacement_version="v2",
            reason="Superseded by v2",
        ),
    )
    assert dep_res["status"] == "sunset_pending"
    assert dep_res["deprecation"]["sunset_date"] == "2027-06-01"


def test_r16_unified_manifest_reconciliation_and_30_90_365d_auto_pause(tmp_path: Path) -> None:
    mgr = VersionManifestManager(db_path=tmp_path / "manifests.sqlite3")

    aligned_store = StoreSnapshotState(
        store_kind="sqlite_metadata",
        logical_version="v105",
        row_count=17_747_393,
        min_date="2001-08-27",
        max_date="2026-12-22",
        markets=("CN", "ETF"),
        complete=True,
    )
    res_aligned = mgr.reconcile_manifest(
        "market.cn_equity.daily_raw",
        sqlite_metadata=aligned_store,
        catalog_revision=StoreSnapshotState(
            store_kind="catalog_revision",
            logical_version="v105",
            row_count=17_747_393,
            min_date="2001-08-27",
            max_date="2026-12-22",
            markets=("ETF", "CN"),
            complete=True,
        ),
        duckdb_parquet_snapshot=StoreSnapshotState(
            store_kind="duckdb_parquet_snapshot",
            logical_version="v105",
            row_count=17_747_393,
            min_date="2001-08-27",
            max_date="2026-12-22",
            markets=("CN", "ETF"),
            complete=True,
        ),
    )
    assert res_aligned["status"] == "aligned"
    assert res_aligned["aligned"] is True
    assert res_aligned["publishable"] is True
    assert len(res_aligned["checksum"]) == 64

    # Cross-store drift detection (reproduces real R16 audit: SQLite has CN/HK/US vs DuckDB CN only)
    res_drift = mgr.reconcile_manifest(
        "market.global_equity.daily_raw",
        sqlite_metadata=StoreSnapshotState(
            store_kind="sqlite_metadata",
            logical_version="v106",
            row_count=50_969_530,
            min_date="2001-08-27",
            max_date="2026-12-22",
            markets=("CN", "HK", "US", "ETF"),
            complete=True,
        ),
        catalog_revision=StoreSnapshotState(
            store_kind="catalog_revision",
            logical_version="v104",
            row_count=17_948_160,
            min_date="2001-08-27",
            max_date="2026-12-11",
            markets=("CN", "ETF"),
            complete=True,
        ),
        duckdb_parquet_snapshot=StoreSnapshotState(
            store_kind="duckdb_parquet_snapshot",
            logical_version="v105",
            row_count=17_954_023,
            min_date="2001-08-27",
            max_date="2026-12-18",
            markets=("CN", "ETF"),
            complete=True,
        ),
    )
    assert res_drift["status"] == "drift_detected"
    assert res_drift["publishable"] is False
    drift_types = {d["drift_type"] for d in res_drift["drifts"]}
    assert {
        "version_mismatch",
        "market_coverage_drift",
        "date_range_drift",
        "row_count_drift",
    } <= drift_types

    # Incomplete snapshot must block publishing
    res_inc = mgr.reconcile_manifest(
        "market.incomplete",
        sqlite_metadata=aligned_store,
        catalog_revision=StoreSnapshotState(
            store_kind="catalog_revision",
            logical_version="v105",
            row_count=17_747_393,
            min_date="2001-08-27",
            max_date="2026-12-22",
            markets=("CN", "ETF"),
            complete=False,
        ),
        duckdb_parquet_snapshot=StoreSnapshotState(
            store_kind="duckdb_parquet_snapshot",
            logical_version="v105",
            row_count=17_747_393,
            min_date="2001-08-27",
            max_date="2026-12-22",
            markets=("CN", "ETF"),
            complete=True,
        ),
    )
    assert res_inc["status"] == "incomplete_blocked"
    assert res_inc["publishable"] is False

    # 30/90/365d storage growth forecast -> auto_pause_low_tier protecting S/A
    observations = [
        StorageObservation("2026-11-01", 60_000.0),
        StorageObservation("2026-11-11", 62_000.0),
        StorageObservation("2026-11-21", 64_500.0),
        StorageObservation("2026-12-01", 67_500.0),
    ]
    fc = forecast_storage_growth(
        observations,
        capacity_limit_mb=100_000.0,
        warning_threshold_ratio=0.75,
        auto_pause_threshold_ratio=0.85,
        method="blend",
    )
    assert set(fc["horizons"].keys()) == {"30d", "90d", "365d"}
    assert fc["horizons"]["30d"]["projected_used_mb"] < 85_000.0
    assert fc["horizons"]["90d"]["breaches_auto_pause"] is True
    assert fc["horizons"]["365d"]["breaches_auto_pause"] is True
    assert fc["directive"] == "auto_pause_low_tier"
    assert fc["paused_tiers"] == ["C", "B"]
    assert fc["protected_tiers"] == ["S", "A"]
    assert fc["trigger_horizon_days"] == 90

    # Low growth within threshold -> directive == "none"
    fc_safe = forecast_storage_growth(
        [StorageObservation("2026-11-01", 10_000.0), StorageObservation("2026-12-01", 10_300.0)],
        capacity_limit_mb=100_000.0,
    )
    assert fc_safe["directive"] == "none"
    assert fc_safe["paused_tiers"] == []


def test_r17_planner_dry_run_singleflight_and_12_resource_scheduler() -> None:
    # 1. Multi-domain DAG planner
    dag = plan_multi_domain_query(
        ["analytics", "announcements", "financials", "macro", "equity"],
        symbols=["600519.SH", "000858.SZ"],
        start_date="2021-01-01",
        end_date="2026-12-01",
    )
    assert dag["total_nodes"] == 5
    nodes_by_dom = {n["domain"]: n for n in dag["nodes"]}
    assert nodes_by_dom["equity"]["execution_layer"] == 0
    assert nodes_by_dom["macro"]["execution_layer"] == 0
    assert nodes_by_dom["financials"]["execution_layer"] == 1
    assert nodes_by_dom["announcements"]["execution_layer"] == 1
    assert nodes_by_dom["analytics"]["execution_layer"] == 2
    assert "step_equity" in nodes_by_dom["financials"]["depends_on"]
    assert set(nodes_by_dom["analytics"]["depends_on"]) == {
        "step_announcements",
        "step_equity",
        "step_financials",
        "step_macro",
    }

    # Cycle detection
    with pytest.raises(QuerySchedulerError) as exc_cycle:
        plan_multi_domain_query(
            ["equity", "macro"],
            custom_dependencies={"equity": ["macro"], "macro": ["equity"]},
        )
    assert exc_cycle.value.code == "cyclic_query_plan"

    # 2. Dry-run cost estimator
    cheap = estimate_query_cost(
        domains=["equity", "macro"],
        symbol_count=5,
        lookback_days=60,
        local_cache_hit_ratio=0.8,
        contract_remaining_calls=5000,
    )
    assert cheap["dry_run"] is True
    assert cheap["upstream_fetches_executed"] == 0
    assert cheap["approval_required"] is False

    expensive = estimate_query_cost(
        domains=["equity", "financials", "announcements", "analytics"],
        symbol_count=5500,
        lookback_days=2520,
        local_cache_hit_ratio=0.0,
        contract_remaining_calls=200,
    )
    assert expensive["dry_run"] is True
    assert expensive["approval_required"] is True
    assert "exceeds_remaining_contract_quota" in expensive["approval_reasons"]
    assert "estimated_rows_exceeds_auto_limit" in expensive["approval_reasons"]

    # 3. Concurrent SingleflightCoalescer (sync threads + async coroutines)
    coalescer = SingleflightCoalescer()
    call_count = 0
    counter_lock = threading.Lock()
    barrier = threading.Barrier(8)

    def upstream_fetch() -> dict:
        nonlocal call_count
        time.sleep(0.05)
        with counter_lock:
            call_count += 1
            return {"rows": [1, 2, 3], "exec_num": call_count}

    key = build_singleflight_key(
        tenant_id="tenant_a",
        permission_scope="research",
        tool_id="get_stock_kline",
        tool_version="v2",
        parameters={"symbol": "600519.SH"},
    )
    other_tenant_key = build_singleflight_key(
        tenant_id="tenant_b",
        permission_scope="research",
        tool_id="get_stock_kline",
        tool_version="v2",
        parameters={"symbol": "600519.SH"},
    )
    assert key != other_tenant_key

    def worker() -> dict:
        barrier.wait()
        res = coalescer.execute_sync(key, upstream_fetch)
        # Mutating caller's copy must NOT mutate other callers' copies
        res["rows"].append(999)
        return res

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: worker(), range(8)))

    assert call_count == 1
    assert all(r["exec_num"] == 1 and r["rows"] == [1, 2, 3, 999] for r in results)
    assert coalescer.stats()["upstream_executions"] == 1
    assert coalescer.stats()["coalesced_hits"] == 7

    async def _run_async_singleflight() -> None:
        async_calls = 0

        async def fetch_async() -> dict:
            nonlocal async_calls
            await asyncio.sleep(0.02)
            async_calls += 1
            return {"ok": True, "n": async_calls}

        outs = await asyncio.gather(
            *(coalescer.execute_async("async-key", fetch_async) for _ in range(5))
        )
        assert async_calls == 1
        assert all(o == {"ok": True, "n": 1} for o in outs)

    asyncio.run(_run_async_singleflight())

    # 4. 12-resource scheduler: priority lanes, anti-starvation age-promotion, contract quota
    assert len(RESOURCES_12) == 12
    now_box = [1000.0]
    sched = UnifiedResourceScheduler(
        clock=lambda: now_box[0],
        scheduled_promote_after_s=30.0,
        backfill_promote_to_scheduled_s=60.0,
        backfill_promote_to_interactive_s=120.0,
    )
    sched.configure_contract_quota(
        "wind",
        contract_id="wind-corp-2026",
        daily_call_limit=100,
        reserved_interactive_calls=30,
        used_calls=0,
    )
    # Non-interactive cannot eat into the 30-call interactive reserve (only 70 available)
    with pytest.raises(QuerySchedulerError) as exc_q:
        sched.submit_task(
            resource_type="stock_kline",
            lane="backfill",
            vendor_id="wind",
            estimated_calls=75,
        )
    assert exc_q.value.code == "contract_quota_exceeded"
    assert exc_q.value.status_code == 429

    # Interactive CAN use the reserved pool (up to 100)
    t_backfill = sched.submit_task(
        resource_type="stock_kline",
        lane="backfill",
        vendor_id="wind",
        estimated_calls=20,
        now=1000.0,
    )
    t_sched = sched.submit_task(
        resource_type="financials",
        lane="scheduled",
        vendor_id="wind",
        estimated_calls=20,
        now=1001.0,
    )
    t_inter = sched.submit_task(
        resource_type="stock_quote",
        lane="interactive",
        vendor_id="wind",
        estimated_calls=20,
        now=1002.0,
    )
    # At t=1005: interactive beats scheduled beats backfill
    d1 = sched.dequeue_next(now=1005.0)
    assert d1 is not None and d1["task_id"] == t_inter["task_id"]
    assert d1["age_promoted"] is False

    # Now advance clock by 125s -> t_backfill (enqueued at 1000) promotes to interactive!
    # A freshly arrived interactive task at t=1125 must yield to the age-promoted backfill task!
    t_inter_fresh = sched.submit_task(
        resource_type="stock_quote",
        lane="interactive",
        vendor_id="wind",
        estimated_calls=10,
        now=1125.0,
    )
    d2 = sched.dequeue_next(now=1125.0)
    assert d2 is not None
    assert d2["task_id"] == t_backfill["task_id"]
    assert d2["effective_lane"] == "interactive"
    assert d2["age_promoted"] is True

    # Remaining scheduled task also promoted (>30s wait) and beats fresh interactive (1001 < 1125)
    d3 = sched.dequeue_next(now=1125.0)
    assert d3 is not None
    assert d3["task_id"] == t_sched["task_id"]
    assert d3["age_promoted"] is True

    # Fresh interactive dispatches next
    d4 = sched.dequeue_next(now=1125.0)
    assert d4 is not None and d4["task_id"] == t_inter_fresh["task_id"]

    # Used calls = 20 + 20 + 20 + 10 = 70; remaining = 30 (interactive reserve)
    # Any new backfill call now hits contract_quota_exceeded
    with pytest.raises(QuerySchedulerError) as exc_q2:
        sched.submit_task(
            resource_type="macro",
            lane="backfill",
            vendor_id="wind",
            estimated_calls=1,
            now=1130.0,
        )
    assert exc_q2.value.code == "contract_quota_exceeded"
    sched.complete_task(d1["task_id"], now=1131.0)
    status = sched.snapshot_status(now=1131.0)
    assert status["resource_count"] == 12
    assert set(status["resources"].keys()) == set(RESOURCES_12)


def test_http_execution_routes_write_guards_and_end_to_end_flows(tmp_path: Path) -> None:
    app = create_app()
    app.state.datahub_execution = DataHubExecutionFacade(data_root=tmp_path / "web-home")
    client = TestClient(app)

    # 1. GET status works cleanly
    r_status = client.get("/api/research/datahub/execution/status")
    assert r_status.status_code == 200
    assert r_status.json()["scheduler"]["resource_count"] == 12

    # 2. Write guard rejects missing X-Research-User-Action header with 403
    enroll_payload = {
        "dataset_id": "cn_kline_core",
        "domain": "equity",
        "tier": "S",
        "estimated_storage_mb": 250.0,
        "estimated_daily_api_calls": 100,
    }
    r_no_action = client.post("/api/research/datahub/execution/tiers/enroll", json=enroll_payload)
    assert r_no_action.status_code == 403
    assert r_no_action.json()["error"]["code"] == "explicit_user_action_required"

    # 3. Write guard rejects payload > 64 KiB with 413
    oversized = json.dumps({"rationale": "x" * 70_000}).encode("utf-8")
    r_big = client.post(
        "/api/research/datahub/execution/tiers/enroll",
        content=oversized,
        headers={
            "X-Research-User-Action": "?1",
            "Content-Type": "application/json",
            "Content-Length": str(len(oversized)),
        },
    )
    assert r_big.status_code == 413
    assert r_big.json()["error"]["code"] == "event_request_too_large"

    # 4. R5 Tier enroll + GET tiers
    r_enr = client.post(
        "/api/research/datahub/execution/tiers/enroll",
        json=enroll_payload,
        headers=_user_headers(enroll_payload),
    )
    assert r_enr.status_code == 200
    assert r_enr.json()["status"] == "auto_enrolled"

    r_tiers = client.get("/api/research/datahub/execution/tiers?tier=S")
    assert r_tiers.status_code == 200
    assert len(r_tiers.json()["enrolled_datasets"]) == 1

    # 5. R7 Spec validate/register + L4 routing + rotation bypass 403
    spec_body = {
        "register_source": True,
        "spec": {
            "source_id": "http_l4_src",
            "name": "HTTP L4 Source",
            "vendor": "VendorX",
            "protocol": "api",
            "auth_type": "credential_ref",
            "capabilities": [
                {
                    "capability_id": "daily_bars",
                    "domain": "equity",
                    "readiness_level": "L4",
                    "priority": 5,
                    "cost_per_call": 0.01,
                    "quality_score": 95.0,
                }
            ],
        },
    }
    r_spec = client.post(
        "/api/research/datahub/execution/sources/validate-spec",
        json=spec_body,
        headers=_user_headers(spec_body),
    )
    assert r_spec.status_code == 200
    assert r_spec.json()["registered"] is True

    route_ok = {"domain": "equity", "tenant_id": "default", "required_calls": 5}
    r_route = client.post(
        "/api/research/datahub/execution/routing/select",
        json=route_ok,
        headers=_user_headers(route_ok),
    )
    assert r_route.status_code == 200
    assert r_route.json()["selected"]["source_id"] == "http_l4_src"

    route_bypass = {"domain": "equity", "rotate_accounts": True}
    r_bypass = client.post(
        "/api/research/datahub/execution/routing/select",
        json=route_bypass,
        headers=_user_headers(route_bypass),
    )
    assert r_bypass.status_code == 403
    assert r_bypass.json()["error"]["code"] == "rotation_bypass_forbidden"

    # 6. R11 Dual-major tool versions & impact analysis
    r_tv = client.get("/api/research/datahub/execution/tools/versions?tool_id=get_stock_kline")
    assert r_tv.status_code == 200
    assert [c["tool_version"] for c in r_tv.json()["contracts"]] == ["v1", "v2"]

    resolve_v1 = {
        "mode": "resolve_invocation",
        "tool_id": "get_stock_kline",
        "tool_version": "v1",
        "arguments": {"symbol": "600519.SH", "start_date": "2025-01-01", "end_date": "2025-06-01"},
    }
    r_res_v1 = client.post(
        "/api/research/datahub/execution/tools/impact-analysis",
        json=resolve_v1,
        headers=_user_headers(resolve_v1),
    )
    assert r_res_v1.status_code == 200
    assert r_res_v1.json()["deprecation_warnings"][0]["code"] == "tool_version_deprecated"

    # 7. R16 Manifest reconcile + storage growth forecast auto-pause
    mf_body = {
        "dataset_id": "cn_daily_raw",
        "sqlite_metadata": {
            "logical_version": "v10",
            "row_count": 1000,
            "min_date": "2025-01-01",
            "max_date": "2025-12-01",
            "markets": ["CN"],
        },
        "catalog_revision": {
            "logical_version": "v10",
            "row_count": 1000,
            "min_date": "2025-01-01",
            "max_date": "2025-12-01",
            "markets": ["CN"],
        },
        "duckdb_parquet_snapshot": {
            "logical_version": "v10",
            "row_count": 1000,
            "min_date": "2025-01-01",
            "max_date": "2025-12-01",
            "markets": ["CN"],
        },
    }
    r_mf = client.post(
        "/api/research/datahub/execution/manifest/reconcile",
        json=mf_body,
        headers=_user_headers(mf_body),
    )
    assert r_mf.status_code == 200
    assert r_mf.json()["status"] == "aligned"

    fc_body = {
        "observations": [
            {"observed_date": "2026-11-01", "used_mb": 70_000.0},
            {"observed_date": "2026-12-01", "used_mb": 80_000.0},
        ],
        "capacity_limit_mb": 100_000.0,
        "auto_pause_threshold_ratio": 0.85,
    }
    r_fc = client.post(
        "/api/research/datahub/execution/storage/forecast",
        json=fc_body,
        headers=_user_headers(fc_body),
    )
    assert r_fc.status_code == 200
    assert r_fc.json()["directive"] == "auto_pause_low_tier"
    assert r_fc.json()["paused_tiers"] == ["C", "B"]
    assert r_fc.json()["protected_tiers"] == ["S", "A"]

    # 8. R17 Multi-domain planner + dry-run + 12-resource scheduler
    plan_body = {
        "domains": ["equity", "macro", "financials", "announcements"],
        "symbol_count": 20,
        "lookback_days": 252,
        "local_cache_hit_ratio": 0.5,
    }
    r_plan = client.post(
        "/api/research/datahub/execution/planner/plan",
        json=plan_body,
        headers=_user_headers(plan_body),
    )
    assert r_plan.status_code == 200
    assert r_plan.json()["plan"]["total_nodes"] == 4
    assert r_plan.json()["cost_estimate"]["dry_run"] is True

    sub_body = {
        "operation": "submit",
        "resource_type": "stock_kline",
        "lane": "interactive",
        "estimated_calls": 5,
    }
    r_sub = client.post(
        "/api/research/datahub/execution/scheduler/tasks",
        json=sub_body,
        headers=_user_headers(sub_body),
    )
    assert r_sub.status_code == 200
    assert r_sub.json()["state"] == "queued"

    r_sched_status = client.get("/api/research/datahub/execution/scheduler/status")
    assert r_sched_status.status_code == 200
    assert len(r_sched_status.json()["queued_tasks"]) == 1
