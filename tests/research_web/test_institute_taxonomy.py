"""Contract tests for the 5+6 institute taxonomy, internal visibility, and investor perspective consistency."""

from __future__ import annotations

from pathlib import Path

from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.capabilities.institute import (
    EMPIRICAL_INSTITUTE_SLUGS,
    INSTITUTE_GROUP_BY_ID,
    INSTITUTE_GROUPS,
    SPECIALIST_MAX_SKILLS_PER_AGENT,
    resolve_specialist_committee,
)

ROOT = Path(__file__).resolve().parents[2]


def test_institute_taxonomy_covers_five_macro_six_industry_common_and_investors(tmp_path: Path):
    assert len(INSTITUTE_GROUPS) == 13
    macro_ids = {g["id"] for g in INSTITUTE_GROUPS if g["division"] == "总量研究"}
    industry_ids = {g["id"] for g in INSTITUTE_GROUPS if g["division"] == "产业研究"}
    assert macro_ids == {"macro", "geopolitics", "strategy", "fixed_income", "quant"}
    assert industry_ids == {
        "tech",
        "manufacturing",
        "consumer",
        "healthcare",
        "energy_materials",
        "financials",
    }

    catalog = CapabilityCatalog(tmp_path)
    listed = catalog.list()
    assert len(listed["institute_groups"]) == 13
    items = listed["items"]
    assert len(items) >= 89

    internal_ids = {item["id"] for item in items if item["catalog_visibility"] == "internal"}
    for item in items:
        assert item["institute_group"] in INSTITUTE_GROUP_BY_ID
        assert item["institute_group_label"]
        assert item["catalog_visibility"] in {"public", "internal"}

    # 9 research-pack-* + 3 owned-* + 4 workflows + 10 methods + framework-research + 9 retired overlapping = 36 internal items
    assert len(internal_ids) == 36
    assert sum(1 for cid in internal_ids if cid.startswith("research-pack-")) == 9
    assert sum(1 for cid in internal_ids if cid.startswith("owned-")) == 3
    assert "framework-research" in internal_ids
    assert "daily-market-brief" in internal_ids

    by_id = {item["id"]: item for item in items}
    assert by_id["stock-resonance-analysis"]["institute_group"] == "common"
    assert by_id["stock-resonance-analysis"]["skill_scope"] == "shared"
    assert by_id["stock-resonance-analysis"]["catalog_visibility"] == "public"
    assert by_id["multifactor-rotation-framework"]["institute_group"] == "quant"
    assert by_id["multifactor-rotation-framework"]["skill_scope"] == "dedicated"
    assert by_id["multifactor-rotation-framework"]["catalog_visibility"] == "public"
    assert by_id["rate-ma-timing-research"]["institute_group"] == "fixed_income"
    assert by_id["rate-ma-timing-research"]["skill_scope"] == "dedicated"
    assert by_id["rate-ma-timing-research"]["catalog_visibility"] == "public"
    assert by_id["warren-buffett-perspective"]["skill_scope"] == "shared"


def test_investor_perspectives_unified_third_person_and_industry_skill_cleaned():
    investor_files = sorted(
        (ROOT / "app/research_web/skills/investor-perspectives").glob("*/SKILL.md")
    )
    assert len(investor_files) == 33
    for path in investor_files:
        text = path.read_text(encoding="utf-8")
        assert "我直接说话" not in text, path.name
        assert "用「我」回应" not in text, path.name
        assert "get_stock_quote" in text, path.name

    industry_md = (ROOT / "app/research_web/skills/industry-research/SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "web_fetch" not in industry_md


def test_all_17_empirical_institute_skills_registered_and_mapped(tmp_path: Path):
    disk_slugs = {
        path.parent.name
        for path in (ROOT / "app/research_web/skills/empirical-institute").glob("*/SKILL.md")
    }
    assert len(disk_slugs) == 17
    assert disk_slugs == set(EMPIRICAL_INSTITUTE_SLUGS)

    catalog = CapabilityCatalog(tmp_path)
    listed = catalog.list()
    by_id = {item["id"]: item for item in listed["items"]}

    expected_groups = {
        "macro-bubbles-crises-liquidity": "macro",
        "l1-l3-asset-allocation-and-fan-shield": "strategy",
        "flow-hot-money-and-metaphysics": "strategy",
        "sector-divergence-recovery": "strategy",
        "industry-cycle-lead-lag": "strategy",
        "indicator-chip-distribution": "quant",
        "indicator-bollinger-bands": "quant",
        "indicator-macd": "quant",
        "indicator-kdj-rsi-bias": "quant",
        "indicator-ma-ribbon-obv": "quant",
        "pattern-long-flat-and-breakout-library": "quant",
        "cycle-ai-semiconductor-optical": "tech",
        "cycle-energy-materials-lithium": "energy_materials",
        "cycle-gold-precious-metals": "energy_materials",
        "cycle-hog-agriculture": "consumer",
        "fundamental-valuation-pe-pb-roe-dividend": "common",
        "chief-orchestrator-three-horizon-verdict": "common",
    }
    assert set(expected_groups) == disk_slugs
    for slug, group_id in expected_groups.items():
        assert slug in by_id, slug
        item = by_id[slug]
        assert item["kind"] == "skill"
        assert item["source"] == "builtin"
        assert item["status"] == "enabled"
        assert item["catalog_visibility"] == "public"
        assert item["institute_group"] == group_id
        expected_scope = "shared" if group_id == "common" else "dedicated"
        assert item["skill_scope"] == expected_scope


def test_specialist_committee_routing_matrix_bounds_skills_per_agent():
    cases = [
        ("通信", "分析 300308.SZ 光模块 AI 周期与筹码", "tech", "cycle-ai-semiconductor-optical"),
        ("有色金属", "黄金周期与实际利率怎么看", "energy_materials", "cycle-gold-precious-metals"),
        (
            "基础化工",
            "碳酸锂周期底部产能出清判断",
            "energy_materials",
            "cycle-energy-materials-lithium",
        ),
        (
            "电力设备",
            "宁德时代储能电池与光伏产能周期",
            "manufacturing",
            "manufacturing-capacity-cycle",
        ),
        ("农林牧渔", "猪周期能繁母猪去化进度", "consumer", "cycle-hog-agriculture"),
        ("医药生物", "创新药管线催化与估值", "healthcare", "healthcare-pipeline-catalysts"),
        ("银行", "净息差与资产质量分析", "financials", "financials-nim-asset-quality"),
        ("机械设备", "机器人与新能源产能周期", "manufacturing", "manufacturing-capacity-cycle"),
    ]
    for sector, question, expected_group, expected_skill in cases:
        plan = resolve_specialist_committee(sector=sector, question=question)
        assert plan["orchestrator"] == "chief-orchestrator-three-horizon-verdict"
        assert plan["industry_group"] == expected_group
        assert plan["industry_group_label"] == INSTITUTE_GROUP_BY_ID[expected_group]["name"]
        assert plan["agent_count"] == 8  # 1 industry + 4 micro + macro + strategy + chief
        seats = {agent["seat"]: agent for agent in plan["agents"]}
        assert expected_skill in seats["industry_specialist"]["skills"]
        # Strict isolation: NEVER load full skill library into any single AI
        for agent in plan["agents"]:
            assert 1 <= len(agent["skills"]) <= SPECIALIST_MAX_SKILLS_PER_AGENT
        assert plan["unique_skill_count"] < len(EMPIRICAL_INSTITUTE_SLUGS)

    # Explicit sector takes priority over unrelated buzzwords in question; ASCII uses word boundaries
    bank_en = resolve_specialist_committee(sector="银行", question="Analyze retail banking NIM")
    assert bank_en["industry_group"] == "financials"
    consumer_ai = resolve_specialist_committee(
        sector="食品饮料", question="AI大模型时代贵州茅台护城河"
    )
    assert consumer_ai["industry_group"] == "consumer"
    main_en = resolve_specialist_committee(sector="白酒", question="MAIN board analysis")
    assert main_en["industry_group"] == "consumer"
    main_tech_skills = {a["seat"]: a["skills"] for a in main_en["agents"]}[
        "micro_technical_pattern"
    ]
    assert "indicator-ma-ribbon-obv" not in main_tech_skills

    # Oscillator keyword swaps BOLL -> KDJ/RSI/BIAS while keeping <= 3 skills
    osc = resolve_specialist_committee(sector="电子", question="当前 KDJ 超买吗")
    osc_seats = {agent["seat"]: agent for agent in osc["agents"]}
    assert "indicator-kdj-rsi-bias" in osc_seats["micro_technical_pattern"]["skills"]
    assert len(osc_seats["micro_technical_pattern"]["skills"]) <= SPECIALIST_MAX_SKILLS_PER_AGENT

    # MA/OBV keyword swaps BOLL -> MA/OBV
    ma = resolve_specialist_committee(sector="电子", question="均线粘合和 OBV 量能如何")
    ma_seats = {agent["seat"]: agent for agent in ma["agents"]}
    assert "indicator-ma-ribbon-obv" in ma_seats["micro_technical_pattern"]["skills"]
