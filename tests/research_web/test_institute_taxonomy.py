"""Contract tests for the 5+6 institute taxonomy, internal visibility, and investor perspective consistency."""

from __future__ import annotations

from pathlib import Path

from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.capabilities.institute import (
    INSTITUTE_GROUP_BY_ID,
    INSTITUTE_GROUPS,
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
