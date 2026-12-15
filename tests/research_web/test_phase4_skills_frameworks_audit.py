"""Focused Phase 4 tests for vertical research skills, framework evolution, and quant R1-R10 audit."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from app.research_web.framework_evolution import (
    BUILTIN_RESEARCH_FRAMEWORKS,
    distill_framework_from_wiki,
    evolve_framework,
    route_frameworks,
)
from app.research_web.llm_wiki import compile_wiki_page
from app.research_web.quant_audit import (
    AUDIT_RULES,
    OosAlreadyReleasedError,
    OosReleaseGate,
    StrategySpec,
    audit_strategy_spec,
)
from app.research_web.research_skills import (
    INVESTMENT_MASTERS,
    analyze_lhb_rows,
    classify_research_text,
    detect_wyckoff_events,
    evaluate_with_investment_masters,
    filter_important_announcements,
)
from app.research_web.research_skills.unified_store_adapter import UnifiedStoreAdapter


def test_four_vertical_skills_on_rwb_datahub_contracts() -> None:
    # 1. kb_classify
    classified = classify_research_text(
        "600519.SH 2026Q3 财报点评：白酒渠道库存可控，归母净利稳健增长。",
        industry_lookup=lambda code: "食品饮料" if "600519" in code else None,
    )
    assert classified.category == "company_research"
    assert "食品饮料" in classified.industries
    assert "600519.SH" in classified.detected_codes

    # 2. wyckoff detector
    bars = [
        {"date": f"2026-10-{i + 1:02d}", "high": 10.5, "low": 9.5, "close": 10.0, "volume": 1000}
        for i in range(20)
    ]
    bars.append(
        {"date": "2026-11-01", "high": 10.2, "low": 9.2, "close": 9.8, "volume": 1200}
    )  # SPRING
    bars.append(
        {"date": "2026-11-02", "high": 11.2, "low": 10.1, "close": 11.0, "volume": 2500}
    )  # SOS
    events = detect_wyckoff_events(bars, lookback=20)
    event_types = {e.event_type for e in events}
    assert "SPRING" in event_types
    assert "SOS" in event_types

    # 3. announcements & lhb
    ann = filter_important_announcements(
        [
            {"title": "关于2026年度业绩预告的公告"},
            {"title": "关于召开临时股东大会的通知"},
            {"title": "关于收到证监会问询函的公告"},
        ]
    )
    assert ann.total == 3
    assert len(ann.matched) == 2
    assert ann.by_category["earnings"] == 1
    assert ann.by_category["risk_regulatory"] == 1

    lhb = analyze_lhb_rows(
        [
            {"seat_name": "机构专用", "net_buy": 50000000.0, "trade_date": "2026-12-01"},
            {"seat_name": "某游资席位", "net_buy": -20000000.0, "trade_date": "2026-12-01"},
        ]
    )
    assert lhb.total_net_buy == 30000000.0
    assert lhb.top_buy_seats[0]["seat"] == "机构专用"
    assert lhb.top_sell_seats[0]["seat"] == "某游资席位"

    # 4. 10 investment masters
    assert len(INVESTMENT_MASTERS) == 10
    score = evaluate_with_investment_masters(
        "00700.HK",
        {
            "roe": 21.0,
            "pe_ttm": 14.5,
            "pb": 2.8,
            "rev_growth": 16.0,
            "debt_to_equity": 0.4,
            "fcf_margin": 18.0,
        },
    )
    assert score.weighted_score >= 70.0
    assert score.missing_metrics == []


def test_framework_router_evolution_and_wiki_distillation(tmp_path: Path) -> None:
    assert len(BUILTIN_RESEARCH_FRAMEWORKS) == 13
    routed = route_frameworks("分析 AI 半导体算力与北美云厂 CapEx 景气度", top_k=2)
    assert routed[0].id == "ai-semiconductor-chain"

    evolved_patch = evolve_framework(
        tmp_path / "frameworks",
        routed[0],
        bump="patch",
        note="补充 HBM 良率跟踪",
        added_rules=["跟踪 HBM3E/HBM4 良率与封装产能"],
    )
    assert evolved_patch.version == "1.0.1"
    assert len(evolved_patch.evolution_log) == 1

    evolved_major = evolve_framework(
        tmp_path / "frameworks",
        evolved_patch,
        bump="major",
        note="重构推理端算力定价逻辑",
        added_rules=["区分训练与推理 CapEx 占比"],
    )
    assert evolved_major.version == "2.0.0"

    vault = tmp_path / "wiki-vault"
    compile_wiki_page(
        vault,
        "算力复盘",
        template_type="industry_chain",
        content="- 跟踪光模块季度出货增速\n- 核验云厂资本开支指引兑现度",
    )
    distilled = distill_framework_from_wiki(
        vault,
        framework_id="custom-compute-loop",
        name="自有算力复盘框架",
        source_pages=["算力复盘"],
        triggers=["算力复盘", "光模块"],
    )
    assert distilled.version == "1.0.0"
    assert len(distilled.checklist) == 2


def test_quant_r1_to_r10_audit_and_single_oos_release_gate(tmp_path: Path) -> None:
    assert len(AUDIT_RULES) == 10
    valid_spec = StrategySpec(
        strategy_id="alpha-momentum-v1",
        is_start="2020-01-01",
        is_end="2024-12-31",
        oos_start="2025-01-01",
        oos_end="2026-11-30",
        author_context_id="session-author-1",
        auditor_context_id="session-auditor-independent-2",
    )
    ok_report = audit_strategy_spec(valid_spec)
    assert ok_report.passed is True
    assert len(ok_report.passed_rules) == 10

    bad_spec = StrategySpec(
        strategy_id="alpha-leaky-v1",
        is_start="2020-01-01",
        is_end="2025-06-01",
        oos_start="2025-01-01",
        oos_end="2026-11-30",
        author_context_id="same-session",
        auditor_context_id="same-session",
        uses_lookahead_features=True,
        pit_verified=False,
    )
    bad_report = audit_strategy_spec(bad_spec)
    assert bad_report.passed is False
    assert "R1_IS_OOS_SPLIT" in bad_report.failed_rules
    assert "R2_NO_LOOKAHEAD_FEATURES" in bad_report.failed_rules
    assert "R9_PIT_DATA_VERIFIED" in bad_report.failed_rules
    assert "R10_INDEPENDENT_AUDIT_CONTEXT" in bad_report.failed_rules

    gate = OosReleaseGate(tmp_path / "oos_ledger.json")
    with pytest.raises(PermissionError, match="quant_audit_failed"):
        gate.release_oos_once(bad_spec, {"annual_excess": 0.08})

    receipt = gate.release_oos_once(valid_spec, {"annual_excess": 0.052, "sharpe": 1.65})
    assert receipt["strategy_id"] == "alpha-momentum-v1"
    assert receipt["oos_metrics"]["sharpe"] == 1.65

    with pytest.raises(OosAlreadyReleasedError):
        gate.release_oos_once(valid_spec, {"annual_excess": 0.052})


def _filing_store(tmp_path: Path) -> UnifiedStoreAdapter:
    db = tmp_path / "synthetic.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute(
            """CREATE TABLE financial_records_pit (
            symbol TEXT DEFAULT '600001.SH', business_date TEXT DEFAULT '2025-12-31',
            report_type TEXT DEFAULT 'profit', metric_key TEXT DEFAULT 'parent_net_profit_ytd',
            source TEXT DEFAULT 'synthetic', pit_basis TEXT DEFAULT 'official_release',
            currency TEXT DEFAULT 'CNY', unit_scale TEXT DEFAULT 'yuan',
            available_at TEXT, raw_json TEXT, net_profit REAL, value_num REAL, eps_ttm REAL, cash_div_ps REAL)"""
        )
        for version, amount, disclosure, receipt in [
            ("v2", 80, "2026-05-08T12:00:00+08:00", "2026-05-08T14:00:00+08:00"),
            ("v1", 100, "2026-04-20T18:00:00+08:00", "2026-04-21T09:00:00+08:00"),
        ]:
            pit = {"version_id": version, "source_available_at": disclosure, "received_at": receipt}
            conn.execute(
                "INSERT INTO financial_records_pit(available_at,raw_json,net_profit,value_num) VALUES(?,?,?,?)",
                (disclosure, json.dumps({"pit": pit}), amount, amount),
            )
    return UnifiedStoreAdapter(
        db_path=db,
        datahub_executor=lambda *_: pytest.fail("historical request must not fetch a snapshot"),
    )


def test_financial_history_visibility_and_repeated_cutoffs(tmp_path: Path) -> None:
    store = _filing_store(tmp_path)
    cases = [
        ("2026-04-20T15:00", None, None),
        ("2026-04-20T19:00", 100, None),
        ("2026-04-21T10:00", 100, 100),
        ("2026-05-08T13:00", 80, 100),
        ("2026-05-08T14:30", 80, 80),
        ("2026-04-20T09:59:59Z", None, None),
        ("2026-04-20T10:00Z", 100, None),
        ("2026-04-21T01:00Z", 100, 100),
        ("2026-05-08T04:00Z", 80, 100),
        ("2026-05-08T06:00Z", 80, 80),
    ]
    for cutoff, public, personal in cases:
        for visibility, amount in [("public", public), ("personal", personal)]:
            result = store.read_pit_financials("600001", as_of=cutoff, visibility=visibility)
            assert result["net_profit"] == amount
            assert bool(result["history_gap"]) == (amount is None)
            assert [row["version_id"] for row in result["records"]] == (
                {None: [], 100: ["v1"], 80: ["v2"]}[amount]
            )
            if visibility == "public":
                assert all(r["received_at"] is None for r in result["records"])


def test_financial_history_source_delay_and_missing_original(tmp_path: Path) -> None:
    store = _filing_store(tmp_path)
    with sqlite3.connect(store.db_path) as conn:
        conn.execute("DELETE FROM financial_records_pit WHERE net_profit = 100")
        pit = {
            "version_id": "v2",
            "source_available_at": "2026-05-08T13:30",
            "received_at": "2026-05-08T14:00",
        }
        conn.execute("UPDATE financial_records_pit SET raw_json=?", (json.dumps({"pit": pit}),))
    read = store.read_pit_financials
    assert read("600001", as_of="2026-04-21T10:00")["history_gap"]
    assert read("600001", as_of="2026-05-08T13:00")["net_profit"] == 80
    assert read("600001", as_of="2026-05-08T13:00", visibility="source")["net_profit"] is None
    assert read("600001", as_of="2026-05-08T13:30", visibility="source")["net_profit"] == 80
    with pytest.raises(ValueError):
        read("600001", as_of="2026-04-21", visibility="unknown")


def test_financial_history_date_only_and_legacy_evidence(tmp_path: Path) -> None:
    store = _filing_store(tmp_path)
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE financial_records_pit SET available_at=substr(available_at,1,10),raw_json=NULL"
        )
    read = store.read_pit_financials
    assert read("600001", as_of="2026-04-20T23:59:59")["net_profit"] is None
    assert read("600001", as_of="2026-04-20")["net_profit"] == 100
    assert read("600001", as_of="2026-05-08T19:00")["net_profit"] == 100
    assert read("600001", as_of="2026-05-08T16:00Z")["net_profit"] == 80
    for scope in ("personal", "source"):
        result = read("600001", as_of="2026-05-09", visibility=scope)
        assert result["history_gap"] and result["records"] == []


def test_financial_history_roe_before_record_limit(tmp_path: Path) -> None:
    store = _filing_store(tmp_path)
    with sqlite3.connect(store.db_path) as conn:
        for period, amount in [("2024-12-31", 80), ("2025-12-31", 120)]:
            stamp = "2026-04-19T09:00"
            pit = {"version_id": period, "source_available_at": stamp, "received_at": stamp}
            conn.execute(
                "INSERT INTO financial_records_pit(report_type,metric_key,business_date,available_at,raw_json,value_num) VALUES('balance','parent_equity',?,?,?,?)",
                (period, stamp, json.dumps({"pit": pit}), amount),
            )
        conn.executemany(
            "INSERT INTO financial_records_pit(metric_key,available_at,raw_json) VALUES(?, '2026-04-21T09:30', ?)",
            [
                (
                    f"other-{i}",
                    json.dumps(
                        {
                            "pit": {
                                "version_id": f"aux-{i}",
                                "source_available_at": "2026-04-21T09:30",
                                "received_at": "2026-04-21T09:30",
                            }
                        }
                    ),
                )
                for i in range(25)
            ],
        )
    read = store.read_pit_financials
    for cutoff, expected, version in [
        ("2026-04-21T10:00", 1, "v1"),
        ("2026-05-08T14:30", 0.8, "v2"),
    ]:
        result = read("600001", as_of=cutoff, visibility="personal")
        assert len(result["records"]) == 20
        assert len(result["financial_refs"]) == 28
        assert result["roe_ttm"]["ratio"] == pytest.approx(expected)
        assert version in result["roe_ttm"]["version_ids"]
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE financial_records_pit SET value_num=12,net_profit=12 WHERE net_profit=100"
        )
    roe = read("600001", as_of="2026-04-21T10:00", visibility="personal")["roe_ttm"]
    assert roe["ratio"] == pytest.approx(0.12)
    assert roe["percent"] == pytest.approx(12)


def test_financial_history_revision_order_is_not_arrival_order(tmp_path: Path) -> None:
    store = _filing_store(tmp_path)
    with sqlite3.connect(store.db_path) as conn:
        delayed = {
            "version_id": "v1",
            "source_available_at": "2026-04-21T09:00",
            "received_at": "2026-05-08T14:20",
        }
        conn.execute(
            "UPDATE financial_records_pit SET raw_json=? WHERE net_profit=100",
            (json.dumps({"pit": delayed}),),
        )
    result = store.read_pit_financials("600001", as_of="2026-05-08T14:30", visibility="personal")
    assert result["net_profit"] == 80
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "UPDATE financial_records_pit SET raw_json=? WHERE net_profit=80",
            (json.dumps({"pit": {"valid": False}}),),
        )
    result = store.read_pit_financials("600001", as_of="2026-05-08T14:30", visibility="personal")
    assert result["net_profit"] == 100


def test_financial_history_does_not_roll_profit_into_new_period(tmp_path: Path) -> None:
    store = _filing_store(tmp_path)
    with sqlite3.connect(store.db_path) as conn:
        conn.execute("UPDATE financial_records_pit SET eps_ttm=3")
        conn.execute(
            "INSERT INTO financial_records_pit(report_type, available_at, cash_div_ps) VALUES ('dividend','2026-04-21',1.5)"
        )
        conn.execute("""INSERT INTO financial_records_pit(report_type, business_date, available_at)
            VALUES ('forecast', '2026-06-30', '2026-04-22'),
                   ('profit', '2026-03-31', '2026-04-23')""")
    before = store.read_pit_financials("600001", as_of="2026-04-22")
    assert before["latest_business_date"] == "2025-12-31"
    assert before["latest_available_at"] == before["net_profit_ref"]["available_at"]
    assert before["net_profit_ref"]["version_id"] == "v1"
    assert before["net_profit"] == 100
    for cutoff in ("2026-04-23", "2026-05-08"):
        after = store.read_pit_financials("600001", as_of=cutoff)
        assert after["latest_business_date"] == "2026-03-31"
        assert after["net_profit"] is None and after["net_profit_ref"] is None
        assert after["history_gap"] == "missing_period_net_profit"
        assert after["eps_ttm"] == 3 and after["cash_div_ps"] == 1.5
        assert (
            after["eps_ttm_ref"]["business_date"]
            == after["cash_div_ps_ref"]["business_date"]
            == "2025-12-31"
        )


def test_financial_history_equal_disclosures_are_ambiguous_after_receipt(tmp_path: Path) -> None:
    store = _filing_store(tmp_path)
    # Same instant as v2, spelled in UTC, with a later personal receipt.
    pit = {
        "version_id": "conflict",
        "source_available_at": "2026-05-08T04:00Z",
        "received_at": "2026-05-08T14:20",
    }
    with sqlite3.connect(store.db_path) as conn:
        conn.execute(
            "INSERT INTO financial_records_pit(available_at,raw_json,net_profit,value_num) VALUES('2026-05-08T04:00Z',?,90,90)",
            (json.dumps({"pit": pit}),),
        )
    read = store.read_pit_financials
    assert read("600001", as_of="2026-05-08T14:10", visibility="personal")["net_profit"] == 80
    for scope, cutoff in [("public", "2026-05-08T12:00"), ("personal", "2026-05-08T14:20")]:
        result = read("600001", as_of=cutoff, visibility=scope)
        assert result["history_gap"] == "ambiguous_financial_revision"
        assert result["records"] == [] and result["net_profit"] is None
