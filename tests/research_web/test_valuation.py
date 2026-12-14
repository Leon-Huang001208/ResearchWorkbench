"""Synthetic-only valuation tests. No broker, live data, or credentials."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.research_web import valuation

SYMBOL = "600000.SH"
DAY = "2026-12-11"
STAMP = "2026-12-11T08:00:00Z"


def _grant():
    snapshot = valuation.SharedSnapshot(
        SYMBOL, "stock_valuation", DAY, STAMP, "synthetic", {"close": 0, "pb": 1, "pe_ttm": 777}
    )
    return valuation.SharedGrant(
        "alice",
        SYMBOL,
        "stock_valuation",
        DAY,
        frozenset({"close", "pb", "pb_mrq"}),
        datetime.now(UTC) + timedelta(hours=1),
        snapshot,
    )


def test_shared_approval_is_bound_to_user_dataset_date_symbol_and_fields():
    grant = _grant()
    denied = valuation.shared_valuation("alice", SYMBOL)
    assert denied["status"] == "denied" and denied["source"] is None
    assert valuation.shared_valuation("alice", SYMBOL, grants=(grant, grant)) == denied
    for invalid in (
        replace(grant, user_id="bob"),
        replace(grant, dataset="other"),
        replace(grant, data_date="2026-12-10"),
        replace(grant, symbol="600001.SH"),
        replace(grant, snapshot=replace(grant.snapshot, symbol="600001.SH")),
        replace(grant, snapshot=replace(grant.snapshot, dataset="other")),
        replace(grant, fields=frozenset()),
        replace(grant, snapshot=replace(grant.snapshot, source="wind")),
    ):
        assert valuation.shared_valuation("alice", SYMBOL, grants=(invalid,)) == denied
    result = valuation.shared_valuation("alice", SYMBOL, grants=(grant,))
    assert result["status"] == "ok" and result["mode"] == "shared"
    assert (result["data_date"], result["collected_at"], result["source"]) == (
        DAY,
        STAMP,
        "synthetic",
    )
    assert result["fields"]["close"] == {"status": "ok", "value": 0}
    assert result["fields"]["pb"]["value"] == 1
    assert result["fields"]["pb_mrq"] == {"status": "missing", "value": None}
    assert result["fields"]["pe_ttm"] == {"status": "denied", "value": None}
    assert "777" not in str(result)
    for status, sample in (
        ("missing", replace(grant, snapshot=None)),
        ("expired", replace(grant, expires_at=datetime.now(UTC))),
    ):
        empty = valuation.shared_valuation("alice", SYMBOL, grants=(sample,))
        assert empty["status"] == status and empty["fields"]["close"]["status"] == status
        assert all(field["value"] is None for field in empty["fields"].values())


def test_personal_contract_is_minimal_and_never_substitutes_fields_or_dates():
    query = valuation.personal_query(SYMBOL, "wind")
    assert query == {
        "source": "wind",
        "symbol": SYMBOL,
        "capability": "personal_valuation",
        "fields": ["close", "pe_ttm", "pb", "pb_mrq", "ps_ttm", "total_shares"],
    }
    for symbol, source in [
        ("000001.SH", "wind"),
        ("600000.SZ", "wind"),
        (SYMBOL, "auto"),
        (SYMBOL, "admin"),
        (SYMBOL + ",600001.SH", "wind"),
    ]:
        with pytest.raises(ValueError):
            valuation.personal_query(symbol, source)
    payload = {
        "data_date": None,
        "collected_at": STAMP,
        "fields": {
            "pb": {"status": "ok", "value": 0},
            "close": {"status": "expired", "value": None},
            "ps_ttm": {"status": "unsupported", "value": None},
            "pe_ttm": {"status": "denied", "value": None},
        },
    }
    result = valuation.personal_valuation(SYMBOL, "wind", payload)
    assert result["mode"] == "personal" and result["data_date"] is None
    assert result["fields"]["pb_mrq"] == {"status": "missing", "value": None}
    assert result["fields"]["pb"]["value"] == 0
    assert {k: result["fields"][k] for k in payload["fields"]} == payload["fields"]
    for extra in (
        {"rows": []},
        {"error": "private"},
        {"data_date": "2026-02-30"},
        {"collected_at": "2026-12-11X08:00:00"},
        {"fields": {"unknown": {}}},
        {"fields": {"pb_mrq": {"status": "ok", "value": 1}}},
        {"fields": {"pb": {"status": "ok", "value": 1, "notes": "private"}}},
        {"fields": {"pb": {"status": "denied", "value": 1}}},
        *(
            {"fields": {"pb": {"status": "ok", "value": v}}}
            for v in (False, float("nan"), float("inf"), "private", 10**400)
        ),
    ):
        with pytest.raises(ValueError) as error:
            valuation.personal_valuation(SYMBOL, "wind", {**payload, **extra})
        assert "private" not in str(error.value)
