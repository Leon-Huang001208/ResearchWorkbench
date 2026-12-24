import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.dossiers import DossierService
from app.research_web.event_timeline import TimelineService
from app.research_web.multiuser.accounts import Account
from app.research_web.multiuser.system_recovery_routes import router
from app.research_web.store import Store
from app.research_web.system_recovery import Drill, RecoverySource, Target, assess_recovery

TARGET = Target("a", "private", "module", "dossiers", "v1")
DRILL = Drill(TARGET, "private", 110, 120, True, True, True, True, True, True)
SOURCE = RecoverySource(TARGET, True, "private", 100, DRILL, 30, 10, True, ("new",), "new", True)


def assess(**changes):
    return assess_recovery("a", replace(SOURCE, **changes), now=130)


class SystemRecoveryCases:
    def test_objectives(self):
        assert not assess()["needs_review"]
        assert assess(rpo_seconds=29)["rpo"] == "failed"
        assert assess(rto_seconds=9)["drill_rto"] == "failed"
        assert assess(rto_seconds=True)["drill_rto"] == "unknown"
        for value, state in [
            (True, "passed"),
            (False, "failed"),
            (1, "unknown"),
            (None, "unknown"),
        ]:
            result = assess(authorized_again=value)
            assert result["authorization"] == state
            assert result["needs_review"] is (value is not True)
        failed = assess(drill=replace(DRILL, restored=False))
        assert failed["drill_rto"] == "unknown" and failed["drill_seconds"] is None
        for level in ("object", "project", "module", "workspace", "system"):
            result = assess(target=replace(TARGET, level=level), drill=None)
            assert (
                result["backup"] == "passed"
                and result["needs_review"]
                and result["checks"]["restored"] == "unknown"
            )
        for key in ("originals", "consistent", "integrity", "reconciled", "restored"):
            result = assess(drill=replace(DRILL, **{key: False}))
            assert result["needs_review"] and result["checks"][key] == "failed"

    def test_stale_drill(self):
        for change in (
            {"backup_id": "old"},
            {"target": replace(TARGET, version="v0")},
            {"target": replace(TARGET, subject="else")},
            {"isolated": False},
            {"started": 99},
            {"finished": 131},
            {"started": 121},
        ):
            result = assess(drill=replace(DRILL, **change))
            assert result["drill_seconds"] is None and set(result["checks"].values()) == {"unknown"}
        for change in (
            {"backup_succeeded": False},
            {"captured": 131},
            {"captured": True},
            {"backup_id": None},
        ):
            assert assess(**change)["rpo"] == "unknown"
        with pytest.raises(PermissionError):
            assess(drill=replace(DRILL, target=replace(TARGET, workspace="else")))

    def test_scheduler(self):
        for owners, state in [
            (None, "unknown"),
            ((), "inactive"),
            (("old", "new"), "multiple_owners"),
            (("new", "new"), "multiple_owners"),
            (("old",), "wrong_device"),
        ]:
            result = assess(scheduler_owners=owners)
            assert result["scheduler"] == state and result["needs_review"]
        assert assess(previous_fenced=False)["scheduler"] == "previous_unfenced"
        assert assess(previous_fenced=None)["scheduler"] == "unknown"

    def test_native_receipts(self, tmp_path):
        service = SimpleNamespace(store=Store(tmp_path / "private"))
        dossiers = DossierService(service)
        dossiers.create(
            {
                "title": "样本",
                "subject": {"kind": "company", "key": "600519.SH", "label": "样本"},
                "idempotency_key": "create-0001",
            }
        )
        meta = dossiers.backup_to(tmp_path / "metadata.sqlite3")
        result = assess(receipt=meta, backup_id=meta["sha256"])
        assert result["coverage"] == "metadata_only" and result["checks"]["originals"] == "unknown"
        with pytest.raises(ValueError):
            assess(receipt=meta, backup_id="0" * 64)
        events = TimelineService(service)
        events.create(
            {
                "title": "样本",
                "category": "macro",
                "occurrence_start": "2026-06-01",
                "markets": ["CN"],
                "idempotency_key": "create-event-0001",
            }
        )
        manifest = events.records.backup_to(tmp_path / "backup")
        args = {
            "target": replace(TARGET, subject="event_timeline"),
            "receipt": manifest,
            "backup_id": manifest["sha256"],
        }
        with pytest.raises(PermissionError):
            assess(**args, expected_owner="else")
        with pytest.raises(PermissionError):
            assess(**args)
        result = assess(**args, expected_owner=events.records.owner_binding)
        assert (
            result["reconciliation_required_at_backup"]
            is manifest["qualification_reconciliation_required"]
        )
        pending = assess(
            **{**args, "receipt": {**manifest, "qualification_reconciliation_required": True}},
            expected_owner=events.records.owner_binding,
            drill=replace(
                DRILL, target=args["target"], backup_id=args["backup_id"], reconciled=None
            ),
        )
        assert pending["reconciliation_required_at_backup"] is True
        assert pending["checks"]["reconciled"] == "unknown" and pending["needs_review"]
        assert result["coverage"] == "event_manifest" and result["needs_review"]
        assert all(
            x not in json.dumps(result)
            for x in (
                "private",
                manifest["sha256"],
                events.records.owner_binding,
                "metadata.sqlite3",
            )
        )

    def test_route(self):
        app = FastAPI()
        app.include_router(router)
        user = Account("a", "private", "user", True)

        @app.middleware("http")
        async def auth(request, call_next):
            request.state.user = user
            return await call_next(request)

        read = AsyncMock(
            side_effect=[
                SOURCE,
                PermissionError("private"),
                replace(SOURCE, target=replace(TARGET, tenant_id="b")),
                None,
            ]
        )
        app.state.system_recovery_source = read
        url = "/api/server/system/recovery"
        headers = {"X-RWB-Page-User": "a"}
        with TestClient(app) as client:
            assert client.get(url, headers=headers).status_code == 403
            user = replace(user, role="admin")
            assert client.get(url).status_code == 401
            assert client.get(url + "?rwb_user=b&rwb_user=a", headers=headers).status_code == 401
            assert client.get(url, headers=list(headers.items()) * 2).status_code == 401
            read.assert_not_awaited()
            for code in (200, 403, 403, 503):
                response = client.get(url, headers=headers)
                assert (
                    response.status_code == code and response.headers["cache-control"] == "no-store"
                )
                assert "private" not in response.text
            assert client.post(url, headers=headers).status_code == 405
        assert read.await_count == 4
