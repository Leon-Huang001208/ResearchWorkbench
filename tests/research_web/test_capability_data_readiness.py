"""Independent expectations for declared data scope, not provider brand names."""

from copy import deepcopy

import pytest
from pydantic import ValidationError

from app.research_web.capabilities.models import DataRequirement, data_preflight


def catalog(*, allowed=True, frequency="daily", adjustment="qfq", pit=False, health="healthy"):
    return {
        "sources": [
            {
                "id": "fixture",
                "readiness": {
                    "integration_completed": True,
                    "configured": True,
                    "dependency_ready": True,
                    "allowed": allowed,
                    "callable": allowed,
                    "health": health,
                },
            }
        ],
        "bindings": [
            {
                "capability_id": "market_bars",
                "source_id": "fixture",
                "datasets": ["bars"],
                "implemented": True,
                "semantics": {
                    "bars": {
                        "frequencies": [frequency],
                        "adjustments": [adjustment],
                        "historical_point_in_time": pit,
                        "units": {"close": "currency_per_share"},
                        "currency": "CNY",
                    }
                },
            }
        ],
    }


def metadata(**requirements):
    return {
        "required_tools": ["datahub_get_market_bars"],
        "data_requirements": [{"capability": "market_bars", "dataset": "bars", **requirements}],
    }


def test_declared_current_semantics_and_probe_allow_the_narrow_scope():
    result = data_preflight(metadata(frequency="daily", adjustment="qfq"), catalog())
    assert result["status"] == "available" and result["admitted"] is True
    assert result["omitted_sections"] == []


@pytest.mark.parametrize(
    "requirement",
    [
        {"frequency": "minute"},
        {"adjustment": "hfq"},
        {"historical_point_in_time": True},
    ],
)
def test_daily_latest_or_different_adjustment_is_not_an_equivalent_substitute(requirement):
    result = data_preflight(metadata(**requirement), catalog())
    assert result["status"] == "unavailable" and result["admitted"] is False
    assert result["missing"][0]["code"] == "data_semantics_not_equivalent"


def test_unknown_semantics_and_legacy_data_dependencies_are_not_claimed_available():
    unknown = catalog()
    unknown["bindings"][0].pop("semantics")
    assert data_preflight(metadata(frequency="minute"), unknown)["status"] == "unverified"
    for tool in ("datahub_get_market_bars", "get_stock_kline", "rwb_query_latest_cls_news"):
        preflight = data_preflight({"required_tools": [tool]}, catalog())
        assert preflight["status"] == "unverified"
        assert preflight["admitted"] is False
        assert preflight["missing"] == [{"code": "data_contract_missing"}]


def test_all_retired_unverified_builtin_seeds_remain_data_contract_missing():
    from app.research_web.capabilities.seeds import RECEIPT_GATED_SKILLS, SKILL_SPECS
    from app.research_web.datahub.catalog import build_catalog

    live_catalog = build_catalog()
    unverified_slugs = {
        spec["slug"]
        for spec in SKILL_SPECS
        if data_preflight(
            {
                "required_tools": spec["required_tools"],
                "data_requirements": spec.get("data_requirements", []),
            },
            live_catalog,
        )["missing"]
        == [{"code": "data_contract_missing"}]
    }
    assert unverified_slugs == set(RECEIPT_GATED_SKILLS)
    assert len(unverified_slugs) == 9
    for active_slug in (
        "document-reading",
        "company-research",
        "industry-research",
        "fund-evaluation",
        "market-commentary",
        "factor-database-research",
        "framework-research",
        "rate-ma-timing-research",
        "chanlun",
    ):
        assert active_slug not in unverified_slugs


def test_optional_dependency_has_a_declared_limited_scope_and_revocation_is_fresh():
    optional = metadata(required=False, omit_sections=["分钟交易分析"])
    assert data_preflight(optional, catalog())["status"] == "available"
    revoked = data_preflight(optional, catalog(allowed=False))
    assert revoked["status"] == "limited" and revoked["admitted"] is True
    assert revoked["omitted_sections"] == ["分钟交易分析"]
    assert data_preflight(metadata(), catalog(allowed=False))["admitted"] is False


def test_untested_source_is_distinct_from_verified_callable_and_invalid_contract_fails_closed():
    assert data_preflight(metadata(), catalog(health="untested"))["status"] == "unverified"
    invalid = deepcopy(metadata())
    invalid["data_requirements"][0]["url"] = "https://arbitrary.example"
    assert data_preflight(invalid, catalog())["admitted"] is False
    with pytest.raises(ValidationError):
        DataRequirement(capability="market_bars", required=False)


def test_non_data_package_does_not_gain_a_data_requirement():
    result = data_preflight({"required_tools": ["research_run_script"]}, catalog(allowed=False))
    assert result["status"] == "available" and result["admitted"] is True


def test_alternative_source_order_does_not_change_pending_probe_or_admission():
    alternatives = catalog(frequency="minute")
    pending = catalog(health="untested")
    pending["sources"][0]["id"] = pending["bindings"][0]["source_id"] = "pending"
    for key in ("sources", "bindings"):
        alternatives[key].extend(pending[key])
    request = metadata(frequency="daily")
    expected = data_preflight(request, alternatives)
    assert expected["status"] == "unverified" and not expected["admitted"]
    assert expected["missing"][0]["code"] == "data_probe_required"
    alternatives["bindings"].reverse()
    assert data_preflight(request, alternatives) == expected
    pending["sources"][0]["readiness"]["health"] = "healthy"
    assert data_preflight(request, alternatives)["admitted"] is True


def test_malformed_source_facts_cannot_admit_a_partial_dataset_or_hide_an_alternative():
    malformed = catalog()
    malformed["bindings"][0]["datasets"] = "other_bars"
    result = data_preflight(metadata(), malformed)
    assert result["status"] == "unverified" and not result["admitted"]
    malformed["bindings"][0]["datasets"] = ["bars"]
    malformed["sources"][0]["readiness"] = None
    assert data_preflight(metadata(), malformed)["status"] == "unverified"
    healthy = catalog()
    healthy["sources"][0]["id"] = healthy["bindings"][0]["source_id"] = "healthy"
    for key in ("sources", "bindings"):
        malformed[key].extend(healthy[key])
    assert data_preflight(metadata(), malformed)["admitted"] is True


def test_conflicting_source_readiness_is_not_resolved_by_list_order():
    facts = catalog()
    facts["sources"].extend(catalog(allowed=False)["sources"])
    for _ in range(2):
        scope = data_preflight(metadata(), facts)
        assert scope["status"] == "unverified" and not scope["admitted"]
        facts["sources"].reverse()


def test_duplicate_readiness_requires_strict_booleans_before_comparison():
    facts = catalog()
    valid = facts["sources"][0]
    facts["sources"] = [valid, deepcopy(valid)]
    assert data_preflight(metadata(), facts)["admitted"] is True
    for key in ("integration_completed", "configured", "dependency_ready", "allowed", "callable"):
        invalid = deepcopy(valid)
        invalid["readiness"][key] = 1
        for rows in ([valid, invalid], [invalid, valid], [valid, invalid, valid]):
            facts["sources"] = rows
            result = data_preflight(metadata(), facts)
            assert result["status"] == "unverified" and not result["admitted"], key
    healthy = catalog()
    healthy["sources"][0]["id"] = healthy["bindings"][0]["source_id"] = "healthy"
    for section in ("sources", "bindings"):
        facts[section].extend(healthy[section])
    assert data_preflight(metadata(), facts)["admitted"] is True
