from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.asset_identity import IdentitySnapshot, Product, lookup, promote_note
from app.research_web.asset_routes import router
from app.research_web.asset_workspace import AssetWorkspace
from app.research_web.datahub.subject_identity import Evidence, Identifier, Issuance, Subject
from app.research_web.logic import LogicService
from app.research_web.store import Store, StoreError

NOW = datetime(2026, 1, 1, tzinfo=UTC)
CODE = "600519.SH"
S = Subject("security", "sec-1")
C = Subject("company", "issuer-1")
PROOF = Evidence("catalog", "code", NOW, NOW)
PRODUCT = Product(S, None, replace(PROOF, record_id="product"))
SNAP = IdentitySnapshot(
    "account",
    "space",
    "v1",
    (Identifier(S, "code", CODE, PROOF), Identifier(C, "name", "corp", PROOF)),
    (Issuance(C, S, replace(PROOF, record_id="issue")),),
    (PRODUCT,),
    True,
)


def resolve(snap=SNAP, denied=""):
    return lookup(
        "account",
        "space",
        CODE,
        at=NOW,
        load_snapshot=lambda *args: snap,
        can_read=lambda a, b, c, e: e.record_id != denied,
    )


class AssetIdentityCases:
    def test_visible_security_requires_exact_code_and_account(self):
        result, version, funds = resolve()
        assert (result.status, version, funds) == ("matched", "v1", frozenset())
        assert result.issuances == SNAP.issuances
        assert resolve(denied="issue")[0].issuances == ()
        assert resolve(denied="code")[1] is None
        for snap in (
            None,
            replace(SNAP, account_id="other"),
            replace(SNAP, space_id="other"),
            replace(SNAP, covered=False),
            replace(SNAP, version=" "),
            replace(SNAP, identifiers=(Identifier(S, "alias", CODE, PROOF),)),
            replace(
                SNAP,
                identifiers=SNAP.identifiers
                + (Identifier(Subject("security", "second"), "code", CODE, PROOF),),
            ),
            replace(
                SNAP,
                identifiers=(
                    Identifier(S, "code", CODE, replace(PROOF, known_at=NOW + timedelta(days=1))),
                ),
            ),
        ):
            result, version, funds = resolve(snap)
            assert result.status == "insufficient_evidence" and version is None and funds is None

    def test_product_mapping_requires_current_authorized_evidence(self):
        fund = replace(PRODUCT, fund_id="fund-1")
        assert resolve(replace(SNAP, products=(fund,)))[2] == frozenset({"fund-1"})
        assert resolve(denied="product")[2] is None
        for rows in (
            (),
            (fund, PRODUCT),
            (replace(fund, security=Subject("security", "other")),),
            (replace(fund, evidence=replace(PROOF, known_at=NOW + timedelta(days=1))),),
        ):
            assert resolve(replace(SNAP, products=rows))[2] is None
        assert (
            lookup(
                "account",
                "space",
                CODE,
                at=NOW,
                load_snapshot=Mock(side_effect=OSError()),
                can_read=lambda *_: True,
            )[1]
            is None
        )

    def test_note_scope_http_and_save_rollback(self, tmp_path, monkeypatch):
        app = FastAPI()
        app.include_router(router)
        service = app.state.research = SimpleNamespace(store=Store(tmp_path))
        service.asset_workspace = AssetWorkspace(service)
        path = "/api/research/asset-notes"
        body = {"asset": CODE, "text": "original"}
        with TestClient(app) as client:
            for extra in ({"claim_id": "x"}, {"asset_ref": {}}, {"scope": "company"}):
                assert client.post(path, json=body | extra).status_code == 422
            old = client.post(path, json=body).json()
            assert "scope" not in old
            url = path + "/" + old["id"]
            assert client.patch(url, json={}).status_code == 422
            assert client.patch(url, json={"scope": "issuer"}).json()["text"] == "original"
            assert client.patch(url, json={"text": "edited"}).json()["scope"] == "issuer"
            assert (
                client.post(path, json=body | {"scope": "security"}).json()["scope"] == "security"
            )
        with monkeypatch.context() as patch:
            patch.setattr(service.store, "save", Mock(side_effect=StoreError("failed")))
            with pytest.raises(StoreError):
                service.asset_workspace.patch_note(old["id"], None, scope="fund")
            with pytest.raises(StoreError):
                service.asset_workspace.create_note(CODE, "failed")
        assert Store(tmp_path).data["asset_notes"] == service.store.data["asset_notes"]

    def test_tenant_binding_rechecks_permission(self, tmp_path, monkeypatch):
        user = str(uuid4())
        service = SimpleNamespace(store=Store(tmp_path))
        service.logic = LogicService(service, tmp_path / "logic")
        note = {"id": "n", "asset": CODE, "text": "note"}
        service.store.data["asset_notes"]["n"] = note
        grants = {user}
        api = Mock()
        api.resolve_asset_scope.side_effect = lambda *args, **kw: kw["reference_version"]
        versions = ["v1"]

        def promote():
            return promote_note(
                service,
                "n",
                space_id="space",
                confirmed=True,
                can_promote=lambda actor, space, key: actor in grants
                and (space, key) == ("space", "n"),
                load_snapshot=lambda *_: replace(SNAP, account_id=user, version=versions[0]),
                can_read=lambda *_: True,
                scope_api=api,
            )

        monkeypatch.setenv("RWB_TENANT_MODE", "1")
        monkeypatch.setenv("RWB_TENANT_USER", user)
        monkeypatch.setenv("RESEARCH_DATA_HOME", str(tmp_path))
        with pytest.raises(StoreError) as exc:
            promote()
        assert exc.value.status == 409
        note["scope"] = "issuer"
        promote()
        args = api.promote_asset_note.call_args.kwargs
        assert (
            args["scope"] == "issuer"
            and args["authorize"]("space")
            and not args["authorize"]("other")
        )
        args["resolve"]("space", CODE, "issuer")
        assert api.resolve_asset_scope.call_args.kwargs["reference_version"] == "v1"
        assert args["authorize"]("space")
        versions[0] = "v2"
        assert not args["authorize"]("space")
        versions[0] = "v1"
        grants.clear()
        assert not args["authorize"]("space")
        with pytest.raises(StoreError) as exc:
            promote()
        assert exc.value.status == 403
        grants.add(user)
        with monkeypatch.context() as patch:
            patch.setattr(service, "logic", LogicService(service, tmp_path / "other"))
            with pytest.raises(StoreError) as exc:
                promote()
            assert exc.value.status == 403
        monkeypatch.setenv("RESEARCH_DATA_HOME", str(tmp_path.parent))
        with pytest.raises(StoreError) as exc:
            promote()
        assert exc.value.status == 403
        api.promote_asset_note.assert_called_once()
