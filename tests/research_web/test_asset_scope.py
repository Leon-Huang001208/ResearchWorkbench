from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from app.research_web.asset_scope import AssetRef, promote_asset_note, resolve_asset_scope
from app.research_web.datahub.subject_identity import (
    Evidence,
    Identifier,
    Issuance,
    Subject,
    resolve_subject,
)
from app.research_web.store import Store, StoreError


def mapped(symbol, scope, *, fund_ids=frozenset(), allowed=True):
    now = datetime.now(UTC)
    evidence = Evidence("catalog", "record", now, now)
    company = Subject("company", "c1")
    stock = Subject("security", symbol)
    resolution = resolve_subject(
        stock,
        at=now,
        identifiers=[
            Identifier(company, "name", "name", evidence),
            Identifier(stock, "code", symbol, evidence),
        ],
        issuances=[Issuance(company, stock, evidence)],
        authorized=lambda _: allowed,
        covered=True,
    )
    return resolve_asset_scope(scope, resolution, reference_version="revision1", fund_ids=fund_ids)


def test_scope_boundaries():
    assert mapped("A", "issuer").applies_to(mapped("H", "issuer"))
    assert not mapped("A", "security").applies_to(mapped("H", "security"))
    assert not mapped("A", "issuer").applies_to(mapped("A", "security"))
    etf = mapped("ETF", "fund", fund_ids=frozenset({"f1"}))
    assert etf.fund_id == "f1" and not mapped("A", "issuer").applies_to(etf)
    assert mapped("ETF", "issuer", fund_ids=frozenset({"f1"})).match_status == "pending"
    assert mapped("A", "issuer", allowed=False) == AssetRef(scope="issuer")
    assert mapped("A", "issuer", fund_ids=None).match_status == "pending"
    with pytest.raises(ValueError):
        AssetRef(scope="security", security_id="a")
    with pytest.raises(ValueError):
        AssetRef(scope="issuer", issuer_id="a", match_status="matched")


def test_explicit_promotion_and_retry(tmp_path):
    store = Store(tmp_path)
    store.data["asset_notes"]["n"] = {"id": "n", "asset": "ABC.US", "text": "profit"}
    logic = Mock()
    logic.create_asset_claim.side_effect = lambda body, **kw: {"id": kw["space_id"] + "-claim"}

    def promote(space="one", allowed=True, confirmed=True, matched=True):
        return promote_asset_note(
            store,
            logic,
            "n",
            space_id=space,
            authorize=lambda s: allowed,
            confirmed=confirmed,
            scope="issuer",
            resolve=lambda s, a, k: mapped(a, k, allowed=matched),
        )

    for args in ({"allowed": False}, {"confirmed": False}, {"matched": False}):
        with pytest.raises(StoreError):
            promote(**args)
    logic.create_asset_claim.assert_not_called()
    assert promote() == promote()
    assert logic.create_asset_claim.call_count == 2
    assert logic.create_asset_claim.call_args.args[0].intake_batch_id == "n"
    assert promote("two")["claim_id"] == "two-claim"
    assert Store(tmp_path).data["asset_claim_links"]["one"]["n"]["claim_id"] == "one-claim"
    assert "claim_id" not in store.data["asset_notes"]["n"]
    with pytest.raises(StoreError):
        promote(allowed=False)


def test_save_failure_and_retry(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.data["asset_notes"]["n"] = {"id": "n", "asset": "ABC.US", "text": "profit"}
    logic = Mock()
    logic.create_asset_claim.return_value = {"id": "claim"}

    def promote():
        return promote_asset_note(
            store,
            logic,
            "n",
            space_id="space",
            authorize=lambda _: True,
            confirmed=True,
            scope="security",
            resolve=lambda s, a, k: mapped(a, k),
        )

    with monkeypatch.context() as patch:
        patch.setattr(store, "save", Mock(side_effect=StoreError("failed")))
        with pytest.raises(StoreError):
            promote()
    assert "n" not in store.data["asset_claim_links"]["space"]
    result = promote()
    result["asset_ref"]["security_id"] = "changed"
    assert promote()["asset_ref"]["security_id"] == "ABC.US"
    assert logic.create_asset_claim.call_count == 3
