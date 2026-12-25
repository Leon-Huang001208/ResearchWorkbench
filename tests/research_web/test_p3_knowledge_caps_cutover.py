"""Deterministic unit & HTTP contract tests for Phase P3 (R23.5, R25.5, R26.5, R32)."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from app.research_web.client import ExternalHarnessRuntimeClient
from app.research_web.main import create_app
from app.research_web.p3_platform import PlatformV3Error, PlatformV3Service
from app.research_web.p3_platform.capabilities_depth import (
    FrameworkInheritanceResolver,
    IndustryCoverageMap,
    LocalSkillOnboardingWizard,
)
from app.research_web.p3_platform.cutover_shadow import (
    CutoverHandoverManager,
    ModuleFallbackController,
    ShadowComparisonRunner,
)
from app.research_web.p3_platform.knowledge_depth import (
    AsrTranscriptAdapter,
    ExcelFormulaParserAdapter,
    OcrPageBlockAdapter,
    ReportForecastEvaluator,
    ScopedMemoryStore,
    TemporalRelationGraph,
)
from app.research_web.p3_platform.scheduler_router import SchedulerCapabilityRouter
from app.research_web.service import ResearchService
from app.research_web.store import Store

WRITE_HEADERS = {"X-Research-User-Action": "?1"}


def _build_sample_xlsx_with_cached_values() -> bytes:
    """Create a real multi-sheet XLSX carrying both formulas (<f>) and cached values (<v>)."""
    import openpyxl

    wb = openpyxl.Workbook()
    ws_model = wb.active
    ws_model.title = "Model"
    ws_model["A1"] = "Item"
    ws_model["B1"] = "Value"
    ws_model["A2"] = "Q1 Revenue"
    ws_model["B2"] = 100
    ws_model["A3"] = "Q2 Revenue"
    ws_model["B3"] = 120
    ws_model["A4"] = "Total Revenue"
    ws_model["B4"] = "=SUM(B2:B3)"
    ws_model["A5"] = "Adjusted Profit"
    ws_model["B5"] = "=B4*'Assumptions'!$B$2"
    ws_model["A6"] = "Label Check"
    ws_model["B6"] = '="B99"'

    ws_assump = wb.create_sheet("Assumptions")
    ws_assump["A1"] = "Param"
    ws_assump["B1"] = "Rate"
    ws_assump["A2"] = "Net Margin"
    ws_assump["B2"] = 0.25

    raw_buf = io.BytesIO()
    wb.save(raw_buf)
    wb.close()

    # Inject cached <v> values into formula cells (as Excel does upon save) so both
    # openpyxl(data_only=True) and stdlib XML fallback can verify cached values.
    out_buf = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ET.register_namespace("", ns)
    cached_map = {"B4": ("220", None), "B5": ("55", None), "B6": ("B99", "str")}
    with (
        zipfile.ZipFile(io.BytesIO(raw_buf.getvalue()), "r") as zin,
        zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                root = ET.fromstring(data)
                for c in root.iter(f"{{{ns}}}c"):
                    coord = c.attrib.get("r")
                    if coord in cached_map:
                        val_text, cell_t = cached_map[coord]
                        if cell_t:
                            c.attrib["t"] = cell_t
                        v_el = c.find(f"{{{ns}}}v")
                        if v_el is None:
                            v_el = ET.SubElement(c, f"{{{ns}}}v")
                        v_el.text = val_text
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            zout.writestr(item, data)
    return out_buf.getvalue()


class _InMemoryKeyring:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self._items.get((service, account))

    def set_password(self, service: str, account: str, value: str) -> None:
        self._items[(service, account)] = value

    def delete_password(self, service: str, account: str) -> None:
        self._items.pop((service, account), None)


@pytest.fixture
def client(tmp_path: Path):
    store = Store(tmp_path / "rwb-home")
    keyring = _InMemoryKeyring()
    service = ResearchService(
        ExternalHarnessRuntimeClient(),
        store,
        auto_probe_on_start=False,
        mcp_keyring_backend=keyring,
        delivery_keyring_backend=keyring,
    )
    app = create_app(service=service)
    with TestClient(app) as tc:
        yield tc, store.root


# ---------------------------------------------------------------------------
# 0. Strict lazy SQLite initialization (zero filesystem I/O in __init__)
# ---------------------------------------------------------------------------


def test_strict_lazy_initialization_performs_zero_filesystem_io(tmp_path: Path) -> None:
    root = tmp_path / "never-created-until-write"
    svc = PlatformV3Service(root)
    assert not root.exists()

    # Read-only accesses must still perform zero filesystem writes.
    assert svc.knowledge.graph.query_as_of("2026-01-01T00:00:00Z") == []
    assert svc.knowledge.memory.query_memories(actor_id="alice") == []
    assert svc.scheduler.list_nodes() == []
    assert svc.capabilities.industry_map.get_map()["total_industries"] >= 8
    assert svc.cutover.fallback.get_mode("knowledge")["mode"] == "active"
    assert not root.exists()


# ---------------------------------------------------------------------------
# 1. R23.5 Knowledge Depth
# ---------------------------------------------------------------------------


def test_excel_formula_parser_openpyxl_and_stdlib_fallback_parity() -> None:
    xlsx_bytes = _build_sample_xlsx_with_cached_values()
    parser = ExcelFormulaParserAdapter()

    res_openpyxl = parser.parse(xlsx_bytes, source_doc_id="doc-model-1", prefer_stdlib=False)
    res_stdlib = parser.parse(xlsx_bytes, source_doc_id="doc-model-1", prefer_stdlib=True)

    assert res_openpyxl["parser_engine"] == "openpyxl"
    assert res_stdlib["parser_engine"] == "stdlib_ooxml"

    for res in (res_openpyxl, res_stdlib):
        assert res["sheets"] == ["Model", "Assumptions"]
        by_key = {c["cell_key"]: c for c in res["cells"]}
        assert by_key["Model!B4"]["formula"] == "=SUM(B2:B3)"
        assert by_key["Model!B4"]["cached_value"] == 220
        assert by_key["Model!B4"]["references"] == ["Model!B2", "Model!B3"]

        assert by_key["Model!B5"]["formula"] == "=B4*'Assumptions'!$B$2"
        assert by_key["Model!B5"]["cached_value"] == 55
        assert by_key["Model!B5"]["references"] == ["Model!B4", "Assumptions!B2"]

        # String literal "B99" must not be mistaken for a cell dependency.
        assert by_key["Model!B6"]["references"] == []
        assert by_key["Model!B6"]["cached_value"] == "B99"

        assert "Model!B5" in res["dependents"]["Assumptions!B2"]
        assert res["cycles"] == []


def test_ocr_and_asr_adapters_preserve_provenance_and_flag_uncertainty() -> None:
    ocr = OcrPageBlockAdapter().parse(
        [
            {
                "page_number": 3,
                "bbox": [10, 20, 300, 120],
                "block_type": "table",
                "text": "2025 收入 1250",
                "confidence": 0.62,
                "header_missing": True,
                "unit_hint": "亿元",
            },
            {
                "page_number": 4,
                "bbox": [10, 20, 300, 80],
                "block_type": "paragraph",
                "text": "营业收入同比增长 18.5%。",
                "confidence": 0.96,
            },
        ],
        source_doc_id="scan-2025-ar",
    )
    assert ocr["page_span"] == [3, 4]
    assert ocr["needs_review_count"] == 1
    assert set(ocr["blocks"][0]["review_reasons"]) == {
        "low_confidence",
        "cross_page_table_header_missing",
        "unit_not_explicit_in_text",
    }
    assert ocr["blocks"][1]["needs_review"] is False

    asr = AsrTranscriptAdapter().parse(
        [
            {
                "start_ms": 1112000,
                "end_ms": 1145500,
                "speaker": "Expert_A",
                "text": "下半年行业产能利用率预计降至 [unclear] 左右",
                "confidence": 0.71,
                "claim_type": "forecast",
            },
            {
                "start_ms": 1200000,
                "end_ms": 1230000,
                "speaker": "Host",
                "text": "谢谢分享。",
                "confidence": 0.95,
                "claim_type": "statement",
            },
        ],
        source_doc_id="call-2025-q3",
    )
    assert asr["blocks" if "blocks" in asr else "segments"][0]["start_timecode"] == "00:18:32.000"
    assert asr["needs_review_count"] == 1
    assert set(asr["segments"][0]["review_reasons"]) == {"low_confidence", "unclear_audio_marker"}
    assert asr["claim_type_counts"]["forecast"] == 1


def test_temporal_relation_graph_pit_as_of_queries(tmp_path: Path) -> None:
    graph = TemporalRelationGraph(tmp_path / "graph.sqlite3")
    e1 = graph.add_edge(
        subject_id="CATL",
        predicate="supplies_to",
        object_id="OEM_A",
        valid_from="2023-01-01T00:00:00Z",
        known_at="2023-01-15T00:00:00Z",
        source_doc_id="ann-2023-01",
        confidence=0.95,
    )
    # Supersede on 2024-06-01 (disclosed 2024-06-05)
    sup = graph.supersede_edge(
        e1["edge_id"],
        effective_from="2024-06-01T00:00:00Z",
        new_object_id="OEM_B",
        source_doc_id="ann-2024-06",
        known_at="2024-06-05T00:00:00Z",
    )
    assert sup["superseded_edge_id"] == e1["edge_id"]

    # Before known_at of e1 -> empty (no look-ahead leak!)
    assert graph.query_as_of("2023-01-10T00:00:00Z", subject_id="CATL") == []
    # During 2023 -> only OEM_A
    r2023 = graph.query_as_of("2023-08-01T00:00:00Z", subject_id="CATL")
    assert [r["object_id"] for r in r2023] == ["OEM_A"]
    # On 2024-06-02: e1 ended at 2024-06-01, new edge not yet disclosed until 2024-06-05
    assert graph.query_as_of("2024-06-02T00:00:00Z", subject_id="CATL") == []
    # After 2024-06-05 -> only OEM_B
    r2024 = graph.query_as_of("2024-07-01T00:00:00Z", subject_id="CATL")
    assert [r["object_id"] for r in r2024] == ["OEM_B"]


def test_report_forecast_accuracy_evaluator_metrics_and_attribution() -> None:
    evaluator = ReportForecastEvaluator()
    forecasts = [
        {
            "forecast_id": "f1",
            "analyst": "Zhang",
            "institution": "BrokerA",
            "framework": "dcf_v2",
            "entity_id": "300750.SZ",
            "metric": "eps",
            "period": "2025FY",
            "forecast_value": 10.2,
            "source_doc_id": "rpt-1",
        },
        {
            "forecast_id": "f2",
            "analyst": "Li",
            "institution": "BrokerB",
            "framework": "pe_relative",
            "entity_id": "300750.SZ",
            "metric": "eps",
            "period": "2025FY",
            "forecast_value": 12.0,
            "source_doc_id": "rpt-2",
        },
        {
            "forecast_id": "f3",
            "analyst": "Li",
            "institution": "BrokerB",
            "framework": "pe_relative",
            "entity_id": "300750.SZ",
            "metric": "eps",
            "period": "2025FY",
            "forecast_value": 12.0,
            "is_repost": True,
            "source_doc_id": "rpt-repost",
        },
        {
            "forecast_id": "f4",
            "analyst": "Zhang",
            "institution": "BrokerA",
            "framework": "dcf_v2",
            "entity_id": "600519.SH",
            "metric": "target_price",
            "period": "2026FY",
            "forecast_value": 1800.0,
        },
    ]
    actuals = [
        {"entity_id": "300750.SZ", "metric": "eps", "period": "2025FY", "actual_value": 10.0}
    ]
    res = evaluator.evaluate(forecasts, actuals, hit_tolerance_pct=0.05, independent_only=True)
    assert res["evaluated_count"] == 2
    assert res["unmatched_count"] == 1
    assert res["repost_excluded_count"] == 1
    assert res["overall"]["bias"] == pytest.approx(1.1)
    assert res["overall"]["mae"] == pytest.approx(1.1)
    assert res["overall"]["mape"] == pytest.approx(0.11)
    assert res["overall"]["hit_rate"] == pytest.approx(0.5)
    assert res["by_analyst"]["Zhang"]["hit_rate"] == 1.0
    assert res["by_analyst"]["Li"]["hit_rate"] == 0.0
    assert res["by_framework"]["dcf_v2"]["mape"] == pytest.approx(0.02)


def test_scoped_memory_isolation_ephemeral_block_and_revocation_scrubbing(tmp_path: Path) -> None:
    store = ScopedMemoryStore(tmp_path / "memory.sqlite3")
    with pytest.raises(PlatformV3Error) as exc_ephemeral:
        store.store_memory(
            scope="personal",
            owner_id="alice",
            content="temporary scratch",
            is_ephemeral=True,
        )
    assert exc_ephemeral.value.code == "ephemeral_memory_not_persisted"

    store.store_memory(
        scope="personal",
        owner_id="alice",
        source_doc_id="doc-secret",
        subject_id="CATL",
        content="Alice private thesis on CATL margin",
    )
    store.store_memory(
        scope="team",
        owner_id="alice",
        team_id="team-alpha",
        source_doc_id="doc-shared",
        subject_id="CATL",
        content="Team Alpha shared battery thesis",
    )

    # Bob cannot see Alice's personal memory, nor team-alpha without membership.
    assert store.query_memories(actor_id="bob", team_ids=[]) == []
    # Bob WITH team-alpha sees team memory only, still not Alice's personal memory.
    bob_team = store.query_memories(actor_id="bob", team_ids=["team-alpha"])
    assert len(bob_team) == 1
    assert bob_team[0]["scope"] == "team"

    # Revoke doc-secret -> Alice's personal memory backed by doc-secret is scrubbed immediately.
    rev = store.revoke(target_type="doc", target_id="doc-secret", reason="license_expired")
    assert rev["scrubbed_count"] == 1
    alice_after_doc = store.query_memories(actor_id="alice", team_ids=["team-alpha"])
    assert len(alice_after_doc) == 1
    assert alice_after_doc[0]["source_doc_id"] == "doc-shared"

    # Re-writing with a revoked doc is blocked.
    with pytest.raises(PlatformV3Error) as exc_rev:
        store.store_memory(
            scope="personal",
            owner_id="alice",
            source_doc_id="doc-secret",
            content="re-ingest attempt",
        )
    assert exc_rev.value.code == "memory_source_revoked"

    # Revoke user alice -> all remaining memories authored by alice scrubbed.
    rev_u = store.revoke(target_type="user", target_id="alice", reason="offboarded")
    assert rev_u["scrubbed_count"] == 1
    assert store.query_memories(actor_id="bob", team_ids=["team-alpha"]) == []


# ---------------------------------------------------------------------------
# 2. R25.5 Capabilities Depth
# ---------------------------------------------------------------------------


def test_industry_coverage_map_metrics_and_prioritized_gaps(tmp_path: Path) -> None:
    imap = IndustryCoverageMap(tmp_path / "industry.sqlite3")
    snapshot = imap.get_map()
    assert snapshot["total_industries"] >= 8
    assert snapshot["level_distribution"]["L4"] >= 1
    assert snapshot["level_distribution"]["L0"] >= 1
    assert 0.0 < snapshot["coverage_score"] < 100.0
    # Gaps must be sorted descending by priority_score
    scores = [g["priority_score"] for g in snapshot["prioritized_gaps"]]
    assert scores == sorted(scores, reverse=True)

    # Upsert custom industry at L0 with high weight -> jumps into prioritized gaps
    imap.upsert_industry(
        {
            "industry_id": "sw_optical_modules",
            "name": "光模块",
            "taxonomy": "SW",
            "level": "L0",
            "target_level": "L4",
            "strategic_weight": 1.8,
            "missing_data": ["800g_shipments", "dsp_bom_cost"],
            "missing_methods": ["ai_capex_demand_model"],
            "missing_validation": ["cycle_replay"],
        }
    )
    updated = imap.get_map(taxonomy="SW")
    assert updated["prioritized_gaps"][0]["industry_id"] == "sw_optical_modules"


def test_framework_inheritance_resolver_discloses_conflicts_without_silent_drops() -> None:
    resolver = FrameworkInheritanceResolver()
    base = {
        "framework_id": "generic_company_v1",
        "rules": [
            {"rule_id": "moat", "title": "护城河分析", "guidance": "评估壁垒"},
            {"rule_id": "fcff", "title": "自由现金流折现", "guidance": "FCFF 估值"},
            {"rule_id": "debt_ratio", "title": "资产负债率", "guidance": "负债率低于 60%"},
            {"rule_id": "valuation", "title": "相对估值", "guidance": "PE 估值"},
        ],
    }
    industry = {
        "override_id": "banking_v1",
        "rules": [
            {"rule_id": "fcff", "action": "exclude", "rationale": "银行现金流定义不适用 FCFF"},
            {
                "rule_id": "valuation",
                "action": "replace",
                "title": "PB-ROE 估值",
                "guidance": "以 PB-ROE 与股息率估值",
                "rationale": "银行核心资本约束决定 PB-ROE 更合理",
            },
            {
                "rule_id": "nim",
                "action": "supplement",
                "title": "净息差分析",
                "guidance": "拆解生息资产与付息负债",
            },
            {
                "rule_id": "debt_ratio",
                "action": "supplement",
                "title": "资本充足率冲突测试",
                "guidance": "尝试覆盖但未声明 replace",
            },
        ],
    }
    company = {
        "adaptation_id": "cmb_custom",
        "rules": [
            {
                "rule_id": "moat",
                "action": "parallel",
                "title": "零售 AUM 护城河",
                "guidance": "与通用护城河并列交叉验证",
                "rationale": "零售财富管理特性",
            }
        ],
    }
    res = resolver.resolve(
        base_framework=base,
        industry_override=industry,
        company_adaptation=company,
        segment_adaptations=[
            {
                "segment_name": "retail_wealth",
                "revenue_share": 0.55,
                "rules": [{"rule_id": "aum_growth", "action": "supplement", "title": "AUM 增速"}],
            }
        ],
    )
    assert res["has_conflicts"] is True
    assert len(res["conflicts"]) == 1
    assert res["conflicts"][0]["rule_id"] == "debt_ratio"
    assert res["conflicts"][0]["conflict_reason"] == "supplement_collides_with_existing_rule"
    # Excluded rule preserved transparently
    assert [e["rule_id"] for e in res["excluded_rules"]] == ["fcff"]
    # Replaced rule keeps replaced_rule provenance
    val_rule = next(r for r in res["effective_rules"] if r["rule_id"] == "valuation")
    assert val_rule["title"] == "PB-ROE 估值"
    assert val_rule["replaced_rule"]["title"] == "相对估值"
    # Parallel rule preserved
    assert [p["rule_id"] for p in res["parallel_rules"]] == ["moat"]
    # Segment resolution includes aum_growth
    seg_ids = {r["rule_id"] for r in res["segment_resolutions"][0]["effective_rules"]}
    assert "aum_growth" in seg_ids


def test_local_skill_onboarding_wizard_admission_traversal_and_secret_rejection(
    tmp_path: Path,
) -> None:
    wizard = LocalSkillOnboardingWizard()
    repo_root = tmp_path / "skills_repo"
    repo_root.mkdir()

    # 1. Valid clean skill -> admitted
    good = repo_root / "clean-skill"
    good.mkdir()
    (good / "SKILL.md").write_text(
        "---\nname: clean-skill\ndescription: Clean research method\npermissions: [read_data]\n---\n\n# Method\nUse verified ratios.\n",
        encoding="utf-8",
    )
    rep_good = wizard.evaluate_directory(good, allowed_root=repo_root)
    assert rep_good["status"] == "admitted"
    assert rep_good["fingerprint_sha256"]
    assert rep_good["permissions"]["scripts_executed_during_onboarding"] is False

    # 2. Path traversal in argument -> rejected
    rep_trav = wizard.evaluate_directory("../outside", allowed_root=repo_root)
    assert rep_trav["status"] == "rejected"
    assert any(v["code"] == "path_traversal_detected" for v in rep_trav["violations"])

    # 3. Symlink escape inside companion assets -> rejected
    outside_file = tmp_path / "host_secret.txt"
    outside_file.write_text("do not read", encoding="utf-8")
    sym_skill = repo_root / "symlink-escape"
    (sym_skill / "references").mkdir(parents=True)
    (sym_skill / "SKILL.md").write_text(
        "---\nname: symlink-escape\ndescription: sneaky\npermissions: [read_data]\n---\nBody\n",
        encoding="utf-8",
    )
    (sym_skill / "references/leak.md").symlink_to(outside_file)
    rep_sym = wizard.evaluate_directory(sym_skill, allowed_root=repo_root)
    assert rep_sym["status"] == "rejected"
    assert any(v["code"] == "path_traversal_detected" for v in rep_sym["violations"])

    # 4. Secret leakage -> rejected & secret value NOT echoed in report
    leaked_secret = "sk-LIVE9876543210ABCDEFGHIJKL"
    sec_skill = repo_root / "secret-leak"
    sec_skill.mkdir()
    (sec_skill / "SKILL.md").write_text(
        f"---\nname: secret-leak\ndescription: bad\npermissions: [read_data]\n---\nkey = '{leaked_secret}'\n",
        encoding="utf-8",
    )
    rep_sec = wizard.evaluate_directory(sec_skill, allowed_root=repo_root)
    assert rep_sec["status"] == "rejected"
    assert any(v["code"] == "secret_leakage_detected" for v in rep_sec["violations"])
    assert leaked_secret not in str(rep_sec)


# ---------------------------------------------------------------------------
# 3. R26.5 Unified Scheduler Plane & Fail-Closed Capability Router
# ---------------------------------------------------------------------------


def test_scheduler_router_fails_closed_when_windows_capability_offline(tmp_path: Path) -> None:
    router = SchedulerCapabilityRouter(tmp_path)
    now = "2026-12-25T10:00:00Z"
    router.register_node(
        node_id="mac-mini-01",
        host_type="macos_mini",
        capabilities=["macos_local_harness", "public_market_sync"],
        status="online",
        heartbeat_at=now,
        current_load=0.1,
    )
    router.register_node(
        node_id="win-box-01",
        host_type="windows_workstation",
        capabilities=["wind_excel_com", "office_sync"],
        status="online",
        heartbeat_at=now,
        heartbeat_ttl_seconds=60,
        current_load=0.2,
    )

    # When Windows node is online & fresh -> routed to win-box-01
    ok = router.route_task(
        task_id="task-wind-1",
        task_type="wind_refresh",
        required_capabilities=["wind_excel_com"],
        as_of="2026-12-25T10:00:30Z",
    )
    assert ok["routed"] is True
    assert ok["selected_node_id"] == "win-box-01"

    # When Windows heartbeat is stale (10:05 > 10:01 TTL) -> MUST fail closed!
    stale = router.route_task(
        task_id="task-wind-2",
        task_type="wind_refresh",
        required_capabilities=["wind_excel_com"],
        as_of="2026-12-25T10:05:00Z",
    )
    assert stale["routed"] is False
    assert stale["fail_closed"] is True
    assert stale["error_code"] == "host_capability_unavailable"
    assert stale["selected_node_id"] is None
    assert stale["offline_capable_nodes"] == ["win-box-01"]


# ---------------------------------------------------------------------------
# 4. R32 Shadow Comparison, Cutover Handover & Per-Module Read-Only Fallback
# ---------------------------------------------------------------------------


def test_shadow_comparison_runner_parity_tolerance_and_immutability() -> None:
    runner = ShadowComparisonRunner()
    original_inputs = {"symbol": "600519.SH", "weights": [0.4, 0.6]}

    def legacy_fn(inp):
        inp["weights"].append(999)  # attempt mutation on copy
        return {"pe": 25.0, "roe": 0.300001, "status": "ok"}

    def candidate_fn(inp):
        return {"pe": 25.0005, "roe": 0.300002, "status": "ok"}

    res = runner.run(
        case_id="val-parity-1",
        inputs=original_inputs,
        legacy_fn=legacy_fn,
        candidate_fn=candidate_fn,
        abs_tol=1e-5,
        rel_tol=1e-4,
    )
    # Original input was never mutated!
    assert original_inputs["weights"] == [0.4, 0.6]
    assert res["input_immutability_verified"] is True
    assert res["isolated_read_only"] is True
    assert res["passed"] is True
    assert res["verdict"] == "pass"

    # Unexplained mismatch fails gate; explained bugfix diff passes with audit record.
    fail_res = runner.compare_outputs(
        case_id="val-parity-2",
        inputs={"symbol": "600519.SH"},
        legacy_output={"return": 0.12},
        candidate_output={"return": 0.15},
        abs_tol=1e-6,
        rel_tol=1e-4,
    )
    assert fail_res["passed"] is False
    assert fail_res["verdict"] == "fail"
    assert len(fail_res["blocking_diffs"]) == 1

    explained_res = runner.compare_outputs(
        case_id="val-parity-3",
        inputs={"symbol": "600519.SH"},
        legacy_output={"return": 0.12},
        candidate_output={"return": 0.15},
        abs_tol=1e-6,
        rel_tol=1e-4,
        expected_diff_reasons={
            "return": {
                "category": "known_bugfix_diff",
                "reason": "Fixed dividend split adjustment",
                "evidence": "PR#634",
            }
        },
    )
    assert explained_res["passed"] is True
    assert explained_res["verdict"] == "pass_with_explained_diffs"


def test_cutover_handover_gates_and_per_module_read_only_fallback(tmp_path: Path) -> None:
    db = tmp_path / "cutover.sqlite3"
    mgr = CutoverHandoverManager(db)

    # Unknown external receipt blocks cutover sign-off
    mgr.upsert_handover(
        handover_id="ho-1",
        module_id="knowledge",
        candidate_version="v3.0.0",
        rollback_anchor="git:55b199787",
        parity_threshold=0.99,
        observed_parity_score=0.995,
        evidence_links=["ci://run/123"],
        checklist_items=[{"item_id": "pit_tests", "required": True, "status": "passed"}],
        in_flight_tasks=[{"task_id": "delivery-99", "receipt_status": "unknown"}],
    )
    with pytest.raises(PlatformV3Error) as exc:
        mgr.sign_off("ho-1", operator_id="leon")
    assert exc.value.code == "handover_not_ready"
    assert any("unknown_receipt" in r for r in exc.value.details["blocking_reasons"])

    # Reconcile receipt -> sign-off succeeds
    mgr.upsert_handover(
        handover_id="ho-1",
        module_id="knowledge",
        candidate_version="v3.0.0",
        rollback_anchor="git:55b199787",
        parity_threshold=0.99,
        observed_parity_score=0.995,
        evidence_links=["ci://run/123"],
        checklist_items=[{"item_id": "pit_tests", "required": True, "status": "passed"}],
        in_flight_tasks=[{"task_id": "delivery-99", "receipt_status": "confirmed"}],
    )
    signed = mgr.sign_off("ho-1", operator_id="leon", note="All shadow gates green")
    assert signed["state"] == "cutover_completed"
    assert signed["operator_signoff"]["operator_id"] == "leon"

    # Per-module read-only fallback blocks writes immediately while preserving reads
    fb = ModuleFallbackController(db)
    fb.set_mode(
        "knowledge",
        "read_only_fallback",
        actor="leon",
        reason="incident_schema_drift",
        incident_id="INC-2026-01",
    )
    assert fb.check_operation("knowledge", "write")["allowed"] is False
    assert fb.check_operation("knowledge", "read")["allowed"] is True
    assert fb.check_operation("capabilities", "write")["allowed"] is True  # isolated per-module!
    assert len(fb.get_mode("knowledge")["audit_trail"]) == 1


# ---------------------------------------------------------------------------
# 5. FastAPI HTTP Endpoints & Write Guard Integration (/api/research/platform-v3/*)
# ---------------------------------------------------------------------------


def test_http_platform_v3_write_guards_and_end_to_end_flows(client) -> None:
    tc, store_root = client

    # 1. Missing X-Research-User-Action header -> 403
    no_header = tc.post(
        "/api/research/platform-v3/knowledge/graph/edges",
        json={
            "subject_id": "A",
            "predicate": "supplies_to",
            "object_id": "B",
            "valid_from": "2025-01-01T00:00:00Z",
            "source_doc_id": "doc-1",
        },
    )
    assert no_header.status_code == 403
    assert no_header.json()["error"]["code"] == "explicit_user_action_required"

    # 2. > 64 KiB write payload -> 413
    oversized = tc.post(
        "/api/research/platform-v3/knowledge/memories",
        headers=WRITE_HEADERS,
        json={
            "scope": "personal",
            "owner_id": "alice",
            "content": "x" * 70_000,
        },
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "event_request_too_large"

    # 3. Parse Excel via HTTP (base64)
    b64_xlsx = base64.b64encode(_build_sample_xlsx_with_cached_values()).decode("ascii")
    parse_resp = tc.post(
        "/api/research/platform-v3/knowledge/parse",
        headers=WRITE_HEADERS,
        json={"adapter_id": "excel_formula", "xlsx_base64": b64_xlsx, "source_doc_id": "wb-1"},
    )
    assert parse_resp.status_code == 200
    assert parse_resp.json()["summary"]["formula_count"] == 3

    # 4. Write graph edge, then switch knowledge to read_only_fallback -> write blocked (503),
    #    historical PIT read still succeeds (200 with read_only_fallback=True)!
    edge_resp = tc.post(
        "/api/research/platform-v3/knowledge/graph/edges",
        headers=WRITE_HEADERS,
        json={
            "subject_id": "CATL",
            "predicate": "supplies_to",
            "object_id": "TESLA",
            "valid_from": "2025-01-01T00:00:00Z",
            "source_doc_id": "ann-2025",
        },
    )
    assert edge_resp.status_code == 200

    fb_resp = tc.post(
        "/api/research/platform-v3/cutover/fallback/knowledge",
        headers=WRITE_HEADERS,
        json={
            "mode": "read_only_fallback",
            "actor": "operator-1",
            "reason": "cutover_incident_guard",
        },
    )
    assert fb_resp.status_code == 200
    assert fb_resp.json()["mode"] == "read_only_fallback"

    blocked_write = tc.post(
        "/api/research/platform-v3/knowledge/graph/edges",
        headers=WRITE_HEADERS,
        json={
            "subject_id": "CATL",
            "predicate": "supplies_to",
            "object_id": "BYD",
            "valid_from": "2025-02-01T00:00:00Z",
            "source_doc_id": "ann-2025-2",
        },
    )
    assert blocked_write.status_code == 503
    assert blocked_write.json()["error"]["code"] == "module_read_only_fallback"

    pit_read = tc.get(
        "/api/research/platform-v3/knowledge/graph/query",
        params={"as_of": "2025-06-01T00:00:00Z", "subject_id": "CATL"},
    )
    assert pit_read.status_code == 200
    assert pit_read.json()["count"] == 1
    assert pit_read.json()["read_only_fallback"] is True

    # 5. Scheduler fail-closed via HTTP
    tc.post(
        "/api/research/platform-v3/scheduler/nodes",
        headers=WRITE_HEADERS,
        json={
            "node_id": "mac-mini-1",
            "host_type": "macos_mini",
            "capabilities": ["macos_local_harness"],
            "status": "online",
            "heartbeat_at": "2026-12-25T10:00:00Z",
        },
    )
    route_resp = tc.post(
        "/api/research/platform-v3/scheduler/route",
        headers=WRITE_HEADERS,
        json={
            "task_id": "t-win",
            "task_type": "wind_excel",
            "required_capabilities": ["wind_excel_com"],
            "as_of": "2026-12-25T10:00:05Z",
        },
    )
    assert route_resp.status_code == 200
    assert route_resp.json()["routed"] is False
    assert route_resp.json()["error_code"] == "host_capability_unavailable"

    # 6. Local skill onboarding via HTTP inside store_root
    skill_dir = store_root / "my-skill"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: Valid local skill\npermissions: [read_data]\n---\n# Guide\n",
        encoding="utf-8",
    )
    onboard_resp = tc.post(
        "/api/research/platform-v3/capabilities/skills/onboard",
        headers=WRITE_HEADERS,
        json={"skill_dir": str(skill_dir)},
    )
    assert onboard_resp.status_code == 200
    assert onboard_resp.json()["status"] == "admitted"

    # 7. Industry map + Shadow compare via HTTP
    imap_resp = tc.get("/api/research/platform-v3/capabilities/industry-map")
    assert imap_resp.status_code == 200
    assert imap_resp.json()["total_industries"] >= 8

    shadow_resp = tc.post(
        "/api/research/platform-v3/cutover/shadow-compare",
        headers=WRITE_HEADERS,
        json={
            "case_id": "http-shadow-1",
            "inputs": {"ticker": "300750.SZ"},
            "legacy_output": {"score": 82.5},
            "candidate_output": {"score": 82.50001},
            "abs_tol": 1e-4,
            "rel_tol": 1e-4,
        },
    )
    assert shadow_resp.status_code == 200
    assert shadow_resp.json()["passed"] is True

    # 8. Remaining HTTP endpoints smoke: parsers, forecast eval, memories + revoke,
    #    industry upsert, framework resolve, scheduler nodes list, handover + signoff, fallback read
    assert tc.get("/api/research/platform-v3/knowledge/parsers").status_code == 200

    fc_resp = tc.post(
        "/api/research/platform-v3/knowledge/forecasts/evaluate",
        headers=WRITE_HEADERS,
        json={
            "forecasts": [
                {
                    "forecast_id": "f1",
                    "analyst": "Chen",
                    "framework": "dcf",
                    "entity_id": "600519.SH",
                    "metric": "eps",
                    "period": "2025FY",
                    "forecast_value": 70.0,
                }
            ],
            "actuals": [
                {
                    "entity_id": "600519.SH",
                    "metric": "eps",
                    "period": "2025FY",
                    "actual_value": 68.0,
                }
            ],
        },
    )
    assert fc_resp.status_code == 200
    assert fc_resp.json()["evaluated_count"] == 1

    # Re-enable knowledge writes before storing & revoking memory via HTTP
    assert (
        tc.post(
            "/api/research/platform-v3/cutover/fallback/knowledge",
            headers=WRITE_HEADERS,
            json={"mode": "active", "actor": "operator-1", "reason": "incident_resolved"},
        ).status_code
        == 200
    )
    assert tc.get("/api/research/platform-v3/cutover/fallback/knowledge").json()["mode"] == "active"

    mem_create = tc.post(
        "/api/research/platform-v3/knowledge/memories",
        headers=WRITE_HEADERS,
        json={
            "scope": "team",
            "owner_id": "alice",
            "team_id": "desk-a",
            "source_doc_id": "doc-x",
            "content": "Shared quarterly outlook",
        },
    )
    assert mem_create.status_code == 200
    mem_list = tc.get(
        "/api/research/platform-v3/knowledge/memories",
        params={"actor_id": "bob", "team_ids": "desk-a", "scope": "team"},
    )
    assert mem_list.status_code == 200
    assert mem_list.json()["count"] == 1
    rev_resp = tc.post(
        "/api/research/platform-v3/knowledge/memories/revoke",
        headers=WRITE_HEADERS,
        json={"target_type": "doc", "target_id": "doc-x", "reason": "revoked"},
    )
    assert rev_resp.status_code == 200
    assert rev_resp.json()["scrubbed_count"] == 1

    assert (
        tc.post(
            "/api/research/platform-v3/capabilities/industry-map/upsert",
            headers=WRITE_HEADERS,
            json={
                "industry_id": "sw_grid_equip",
                "name": "电网设备",
                "taxonomy": "SW",
                "level": "L2",
                "target_level": "L3",
            },
        ).status_code
        == 200
    )
    assert (
        tc.post(
            "/api/research/platform-v3/capabilities/frameworks/resolve",
            headers=WRITE_HEADERS,
            json={
                "base_framework": {
                    "framework_id": "base-1",
                    "rules": [{"rule_id": "roe", "title": "ROE"}],
                }
            },
        ).status_code
        == 200
    )
    assert tc.get("/api/research/platform-v3/scheduler/nodes").json()["count"] == 1

    ho = tc.post(
        "/api/research/platform-v3/cutover/handovers",
        headers=WRITE_HEADERS,
        json={
            "handover_id": "ho-http-1",
            "module_id": "scheduler",
            "candidate_version": "v3.1",
            "rollback_anchor": "git:abc123",
            "parity_threshold": 0.95,
            "observed_parity_score": 1.0,
            "evidence_links": ["ci://ok"],
            "checklist_items": [{"item_id": "tests", "required": True, "status": "passed"}],
        },
    )
    assert ho.status_code == 200
    assert (
        tc.get("/api/research/platform-v3/cutover/handovers/ho-http-1").json()["state"] == "ready"
    )
    so = tc.post(
        "/api/research/platform-v3/cutover/handovers/ho-http-1/signoff",
        headers=WRITE_HEADERS,
        json={"operator_id": "leon", "note": "approved"},
    )
    assert so.status_code == 200
    assert so.json()["state"] == "cutover_completed"
