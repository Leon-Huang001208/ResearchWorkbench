"""Phase P1 production-wired cross-module E2E journeys (R9, R32, R33, R34).

Exercises the real merged production wiring (`ResearchService`, `create_app`,
`create_gateway`, `host_wiring`, `analytics_routes`, `team_handoff_routes`,
`watchlist_pit`, `pit_facade`, `delivery_center`, `delivery_plans`,
`automation/service`, `research_warehouse`) with zero network calls and pinned
deterministic UTC/CST timestamps.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import time
import zipfile
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from functools import cache
from pathlib import Path
from shutil import copytree
from types import SimpleNamespace
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.datastructures import Headers
from test_api import NativeFixture, isolated_keyring
from test_discovery import ARTICLE, EVENT

from app.research_web import analytics_impact, strategy_experiment_access
from app.research_web.asset_scope import AssetRef
from app.research_web.automation.correction_window import Binding
from app.research_web.automation.delivery import DeliveryDispatcher
from app.research_web.automation.handoff import Confirmation, Step, mark_handoff
from app.research_web.automation.models import AutomationCreate, AutomationError
from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.datahub import pit_facade, providers_akshare
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.correction_evidence import TrustedCorrection
from app.research_web.datahub.correction_registry import source_id
from app.research_web.datahub.providers import Result as ProviderResult
from app.research_web.datahub.research_warehouse import FIELDS as WAREHOUSE_FIELDS
from app.research_web.datahub.research_warehouse import ResearchWarehouse
from app.research_web.datahub.warehouse import WarehouseBinding
from app.research_web.host_wiring import (
    ProductionCorrectionHost,
    ProductionDailyReadinessHost,
    ProductionHandoffAuthority,
)
from app.research_web.logic import storage as logic_storage
from app.research_web.main import create_app
from app.research_web.market_store import (
    Batch,
    DatasetIdentity,
    Fact,
    InMemoryMarketStore,
    MarketStoreError,
    MarketStoreService,
    RawOriginal,
    StoreScope,
)
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.watchlist_pit import StockPick, WatchlistPIT
from app.research_web.multiuser.watchlist_runs import RunKey, WatchlistRuns
from app.research_web.report_workflows import (
    collaboration_acl,
    correction_impact,
    delivery_plans,
    delivery_window,
    editor,
)
from app.research_web.report_workflows.delivery_access import DeliveryLinks, Retention
from app.research_web.report_workflows.models import WorkflowError
from app.research_web.service import ResearchService
from app.research_web.shared_watchlists import SharedWatchlistsError, SharedWatchlistsStore
from app.research_web.store import Store, StoreError

__all__ = ["isolated_keyring"]

ACTION_HDR = {"X-Research-User-Action": "?1"}
SHANGHAI = ZoneInfo("Asia/Shanghai")
GATEWAY_ORIGIN = "https://research.tail123.ts.net"


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    """Build a minimal valid OOXML .docx payload in memory without extra deps."""
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", doc_xml)
    return buf.getvalue()


@pytest.fixture(scope="module")
def _seed_capabilities(tmp_path_factory):
    @cache
    def build() -> Path:
        root = tmp_path_factory.mktemp("p1-e2e-seed-capabilities")
        return CapabilityCatalog(root).root

    return build


def _make_production_service(
    root: Path,
    *,
    seed_capabilities=None,
    native: NativeFixture | None = None,
    owned: bool = True,
) -> ResearchService:
    """Construct a real ResearchService with default production host wiring."""
    if seed_capabilities is not None and not (root / "capabilities").exists():
        root.mkdir(parents=True, exist_ok=True)
        copytree(seed_capabilities(), root / "capabilities")
    client = native if native is not None else NativeFixture()
    return ResearchService(
        client,
        Store(root),
        owned=owned,
    )


def _make_production_app(tmp_path: Path, seed_capabilities, name: str = "app"):
    """Construct a real FastAPI app via `create_app` backed by real `ResearchService`."""
    native = NativeFixture()
    service = _make_production_service(
        tmp_path / name, seed_capabilities=seed_capabilities, native=native, owned=True
    )
    app = create_app(service=service)
    return app, service, native


# ---------------------------------------------------------------------------
# Journey 1: R32 Journey 1 — Watchlist -> watchlist_pit -> Frozen Evidence -> Report Draft
# ---------------------------------------------------------------------------


def test_r32_journey1_watchlist_pit_to_frozen_evidence_to_report_draft_and_revocation(
    tmp_path, monkeypatch, _seed_capabilities
):
    # 1. Create team watchlist & freeze run via real WatchlistRuns + WatchlistPIT
    accounts = AccountStore(tmp_path / "server")
    alice = accounts.create_user("alice", "Synthetic-Alice-123!")
    accounts.update_user_governance(alice.id, user_group="team-alpha")
    token, _ = accounts.login("alice", "Synthetic-Alice-123!")

    pools = SharedWatchlistsStore(accounts.root / "shared")
    pool = pools.create_watchlist(
        name="白酒核心池",
        symbols=["600519.SH", "000001.SZ"],
        target_groups=["team-alpha"],
    )
    run_key = RunKey(purpose="report", execution_id="r32-j1-run")
    runs = WatchlistRuns(accounts, pools)
    runs.run(token, alice.id, pool["id"], run_key, freeze=True)

    as_of = datetime(2025, 1, 6, 8, 0, 0, tzinfo=UTC)
    pick = StockPick(symbol="600519.SH", day=as_of.date(), as_of=as_of)
    scope = StoreScope(alice.id, "personal", "wind", "a" * 64)
    dataset = DatasetIdentity(
        "market_bars", "600519.SH", "CN", "daily", "CNY/share", "none", "raw", "b" * 64
    )
    backend = InMemoryMarketStore(emit_events=False)
    auth_state = {"allowed": True, "actions": {"read", "export"}}
    market_service = MarketStoreService(
        backend,
        lambda who, s, op: (who == alice.id and s == scope and op in auth_state["actions"]),
    )

    def commit_bar(delta_seconds: int, close_val: float, rev: str) -> None:
        raw = RawOriginal(json.dumps({"close": close_val, "rev": rev}).encode())
        stamp = as_of + timedelta(seconds=delta_seconds)
        fact = Fact(
            "close", as_of.date(), "daily", json.dumps(close_val), stamp, stamp, rev, raw.sha256
        )
        backend.commit_batch(scope, dataset, Batch((fact,), (raw,)))

    commit_bar(-60, 1650.0, "rev1")

    ref = AssetRef(
        scope="security",
        security_id="sec-600519",
        reference_version="ref-v1",
        match_status="matched",
    )
    binding_holder = {
        "ctx": WarehouseBinding(alice.id, scope, dataset, (as_of.date(),), lambda *_: None)
    }

    def make_pit() -> WatchlistPIT:
        return WatchlistPIT(
            WatchlistRuns(accounts, pools),
            market_service,
            authorize=lambda *_: auth_state["allowed"],
            resolve=lambda who, space, code, cutoff: (
                ref
                if (who, space, code, cutoff) == (alice.id, "team", "600519.SH", as_of)
                else None
            ),
            binding=lambda *_: binding_holder["ctx"],
        )

    pin = make_pit().select(token, alice.id, pool["id"], run_key, pick)

    # 2. Mutate live watchlist (remove 600519.SH) and commit post-as_of revision (1720.0)
    pools.update_watchlist(pool["id"], symbols=["000001.SZ"])
    commit_bar(+120, 1720.0, "rev2")

    # Reopen MUST return original member 600519.SH and ONLY known revision rev1 (1650.0)
    assert make_pit().select(token, alice.id, pool["id"], run_key, pick) == pin
    resumed = make_pit().resume(token, alice.id, pool["id"], run_key, pin)
    assert resumed.as_of == as_of.isoformat()
    assert resumed.rows == [
        {
            "asset": "600519.SH",
            "date": "2025-01-06",
            "period": "daily",
            "adjustment": "none",
            "close": 1650.0,
        }
    ]
    assert resumed.metadata["historical_point_in_time"] is True
    assert resumed.metadata["recorded_facts"]["engine"] == "recorded_facts_v1"
    snapshot_sha = resumed.metadata["warehouse_snapshot_sha256"]

    # Prove NO latest/partial fallback when a pick has only post-as_of data
    empty_key = RunKey(purpose="report", execution_id="r32-j1-empty")
    runs.run(token, alice.id, pool["id"], empty_key, freeze=True)
    empty_ds = DatasetIdentity(
        "market_bars", "000001.SZ", "CN", "daily", "CNY/share", "none", "raw", "c" * 64
    )
    raw_late = RawOriginal(b'{"close": 11.5}')
    late_stamp = as_of + timedelta(seconds=30)
    backend.commit_batch(
        scope,
        empty_ds,
        Batch(
            (
                Fact(
                    "close",
                    as_of.date(),
                    "daily",
                    "11.5",
                    late_stamp,
                    late_stamp,
                    "late",
                    raw_late.sha256,
                ),
            ),
            (raw_late,),
        ),
    )
    ref_other = AssetRef(
        scope="security",
        security_id="sec-000001",
        reference_version="ref-v1",
        match_status="matched",
    )
    pit_empty = WatchlistPIT(
        WatchlistRuns(accounts, pools),
        market_service,
        authorize=lambda *_: True,
        resolve=lambda *_: ref_other,
        binding=lambda *_: WarehouseBinding(
            alice.id, scope, empty_ds, (as_of.date(),), lambda *_: None
        ),
    )
    pick_other = StockPick(symbol="000001.SZ", day=as_of.date(), as_of=as_of)
    pin_other = pit_empty.select(token, alice.id, pool["id"], empty_key, pick_other)
    with pytest.raises(SharedWatchlistsError, match="stock_pit_unavailable"):
        pit_empty.resume(token, alice.id, pool["id"], empty_key, pin_other)

    # 3. Freeze PIT evidence into a real report draft via production create_app
    app, service, _ = _make_production_app(tmp_path, _seed_capabilities, "j1-web")
    service.report_owner_authorizer = lambda: {"id": alice.id, "role": "admin", "enabled": True}
    app.state.report_source_access_checker = lambda *, principal, source_kind, source_run_id: {
        "allowed": bool(auth_state["allowed"] and "read" in auth_state["actions"]),
        "code": "ok" if auth_state["allowed"] else "correction_source_revoked",
    }
    with TestClient(app) as client:
        created = client.post(
            "/api/research/report-runs/editor/create",
            json={"mode": "scratch", "title": "茅台历史时点复盘", "period": "2025-W02"},
        )
        assert created.status_code in (200, 201), created.text
        run_id = created.json()["id"]

        docx_bytes = _make_docx_bytes(
            [f"贵州茅台 2025-01-06 收盘价 1650.0 元（快照 {snapshot_sha[:12]}）。"]
        )
        pdf_bytes = f"%PDF-1.7\n600519.SH close=1650.0 sha={snapshot_sha}\n%%EOF\n".encode()
        pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()

        manager = service.report_workflows
        with manager.catalog._exclusive():
            row = manager.catalog.data["runs"][run_id]
            editor._save(manager, row, "report.docx", docx_bytes, "upload")
        out_dir = manager.catalog.run_path(run_id) / "outputs"
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "draft.pdf").write_bytes(pdf_bytes)

        # Bind frozen PIT evidence citation on the draft BEFORE finalization
        cit_resp = client.put(
            f"/api/research/report-runs/{run_id}/citations",
            headers=ACTION_HDR,
            json={
                "citations": [
                    {
                        "citation_id": "cit-pit-600519",
                        "filename": "report.docx",
                        "object_id": "word/document.xml:p1",
                        "target_kind": "paragraph",
                        "source_kind": "datahub",
                        "source_id": "600519.SH",
                        "source_version": snapshot_sha,
                        "source_label": "WatchlistPIT 冻结快照",
                        "metric_key": "close",
                        "captured_value": "1650.0",
                        "captured_unit": "CNY/share",
                    }
                ]
            },
        )
        assert cit_resp.status_code == 200, cit_resp.text
        got_cits = client.get(f"/api/research/report-runs/{run_id}/citations")
        assert got_cits.status_code == 200
        assert got_cits.json()["citations"][0]["source_version"] == snapshot_sha

        # Finalize draft with immutable artifact binding & share grant
        with manager.catalog._exclusive():
            row = manager.catalog.data["runs"][run_id]
            row["owner_id"] = alice.id
            row["status"] = "completed"
            row["execution_mode"] = "external_harness"
            row["finalization_status"] = "finalized"
            row["finalized_at"] = 1736150400.0
            row["artifacts"] = [
                *(row.get("artifacts") or []),
                {"name": "draft.pdf", "sha256": pdf_sha, "valid": True},
            ]
            row["external_finalization_binding"] = {
                "finalized_at": 1736150400.0,
                "artifacts": [{"name": "draft.pdf", "sha256": pdf_sha}],
            }
            row["collaboration"] = {
                "grants": [
                    {
                        "id": "grant-reader",
                        "principal_type": "user",
                        "principal_id": "reader-ext",
                        "status": "active",
                        "resource_scope": "customer_pdf",
                        "version_mode": "pinned_version",
                        "filename": "draft.pdf",
                        "pinned_revision": pdf_sha,
                        "actions": ["read", "download"],
                    }
                ]
            }
            manager.catalog._save()

        # Once finalized, in-place citation mutation MUST fail closed with 409
        mut_final = client.put(
            f"/api/research/report-runs/{run_id}/citations",
            headers=ACTION_HDR,
            json={"citations": []},
        )
        assert mut_final.status_code == 409
        assert mut_final.json()["error"]["code"] == "run_already_finalized"

    # 4. Revocation during read/export blocks unauthorized access while preserving finalized draft
    now_ts = time.time()
    monkeypatch.setattr(manager.runtime, "public_run", lambda r: dict(r))
    monkeypatch.setattr(manager.harness, "verify_external_finalization", lambda _r: True)
    links = DeliveryLinks(
        manager,
        lambda _r, _p, _f: Retention(
            original=now_ts + 3600, summary=now_ts + 3600, audit=now_ts + 3600
        ),
    )
    link_token = links.issue(run_id, "grant-reader", "reader-ext", now_ts + 1800)
    assert links.download(link_token, "reader-ext") == pdf_bytes

    # Revoke WatchlistPIT export permission mid-read -> fails closed
    def revoke_export_during_read(_batch):
        auth_state["actions"].discard("export")
        return {}

    binding_holder["ctx"] = replace(
        binding_holder["ctx"], source_metadata=revoke_export_during_read
    )
    with pytest.raises(MarketStoreError, match="warehouse_access_denied"):
        make_pit().resume(token, alice.id, pool["id"], run_key, pin)

    # Revoke reader grant on finalized report -> unauthorized download blocked
    req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(research=service)),
        headers=Headers(ACTION_HDR),
    )
    collaboration_acl.revoke_share_grant(
        run_id, "grant-reader", collaboration_acl.RevokeShareGrantRequest(), req
    )
    with pytest.raises(WorkflowError):
        links.download(link_token, "reader-ext")

    # Original finalized draft on disk and in catalog remains completely preserved
    stored_run = manager.catalog.data["runs"][run_id]
    assert stored_run["finalization_status"] == "finalized"
    assert hashlib.sha256((out_dir / "draft.pdf").read_bytes()).hexdigest() == pdf_sha
    assert any(a["sha256"] == pdf_sha for a in stored_run["artifacts"])


# ---------------------------------------------------------------------------
# Journey 2: R32 Journey 2 — Intel -> Claim -> Condition -> Review (chain32)
# ---------------------------------------------------------------------------


def test_r32_journey2_intel_claim_condition_review_chain32_and_datahub_facade(
    tmp_path, monkeypatch, _seed_capabilities
):
    app, service, native = _make_production_app(tmp_path, _seed_capabilities, "j2-chain32")
    monkeypatch.setattr(service, "_model_tools_verified", lambda _sid: True)

    article = dict(ARTICLE, published_at=1680000000)

    async def reader(path, params=None):
        event = dict(
            EVENT,
            first_public_at=1680000000,
            verification={"closed_loop": True, "blockers": []},
        )
        if path == "/intelligence":
            return {"reading": [event], "cache_stale": False, "as_of": "2026-12-24T08:00:00Z"}
        return {"event": event, "articles": [article]}

    service.discovery.reader = reader

    # Freeze Logic clock to prove check_seq monotonicity even within the same timestamp
    monkeypatch.setattr(logic_storage, "utc_now_iso", lambda: "2026-12-24T08:00:00+00:00")

    periods = {
        "2025-03-31": {
            "gross_margin_pct": 10,
            "margin_source": "pit",
            "margin_available_at": "2025-12-01",
        },
        "2025-06-30": {
            "gross_margin_pct": 11,
            "margin_source": "pit",
            "margin_available_at": "2025-12-01",
        },
        "2025-09-30": {
            "gross_margin_pct": 12,
            "margin_source": "pit",
            "margin_available_at": "2025-12-01",
        },
    }
    monkeypatch.setattr(
        service.logic.pit,
        "get_layer1_forensic",
        lambda _symbol: {"available": True, "financial_periods": periods},
    )

    with TestClient(app) as client:
        # 1. Discovery feed -> candidates -> authorize
        feed = client.get("/api/research/discovery/feed").json()
        theme = feed["themes"][0]
        selection = {"feed_id": feed["feed_id"], "theme_id": theme["id"], "horizon": "medium"}

        cand = client.post("/api/research/discovery/candidates", json=selection, headers=ACTION_HDR)
        assert cand.status_code == 200, cand.text
        row = cand.json()
        group_id = row["groups"][0]["id"]

        auth_resp = client.post(
            "/api/research/discovery/candidates/event_one/actions",
            headers=ACTION_HDR,
            json={
                "expected_revision": row["revision"],
                "group_id": group_id,
                "action": "authorize",
            },
        )
        assert auth_resp.status_code == 200, auth_resp.text
        authed = auth_resp.json()
        task_id = authed["groups"][0]["task"]["id"]

        # 2. Promote authorized intel to Logic claim
        entity = service.logic.store.ensure_entity("600519.SH")
        claim_req = {
            "event_id": "event_one",
            "group_id": group_id,
            "task_id": task_id,
            "version": authed["version"],
            "target_id": entity["id"],
            "title": "毛利率连续抬升假设",
            "body": "原研究判断：毛利率连续两期改善",
            "verify_metric": "gross_margin_two_increases",
        }
        promoted = client.post(
            "/api/research/logic/discovery-claims", json=claim_req, headers=ACTION_HDR
        )
        assert promoted.status_code == 200, promoted.text
        claim = promoted.json()
        claim_path = f"/api/research/logic/claims/{claim['id']}"

        # Verify immutable source evidence lineage is bound on the claim
        disc_lineage = claim["metrics_snapshot"]["_discovery"]
        assert disc_lineage["event_id"] == "event_one"
        assert disc_lineage["task_id"] == task_id
        assert disc_lineage["version"] == authed["version"]

        # 3. Full chain32: condition (seq=1) -> maintain -> changed PIT (seq=2) -> archive_invalid -> reopen (seq=3) -> revise
        c1 = client.post(f"{claim_path}/condition", headers=ACTION_HDR).json()
        assert c1["needs_review"] is True
        assert c1["condition"]["check_seq"] == 1
        assert c1["condition"]["observation"]["result"] == "met"

        maintained = client.post(
            f"{claim_path}/review",
            headers=ACTION_HDR,
            json={
                "expected_version": c1["review_version"],
                "decision": "maintain",
                "reason": "初审与原件一致",
            },
        ).json()
        assert maintained["needs_review"] is False
        assert maintained["condition"]["check_seq"] == 1
        # Repeated check with unchanged data is idempotent
        assert client.post(f"{claim_path}/condition", headers=ACTION_HDR).json() == maintained

        # PIT condition flips -> check_seq advances to 2 under identical timestamp
        periods["2025-09-30"]["gross_margin_pct"] = 9
        c2 = client.post(f"{claim_path}/condition", headers=ACTION_HDR).json()
        assert c2["needs_review"] is True
        assert c2["condition"]["check_seq"] == 2
        assert c2["condition"]["observation"]["result"] == "unmet"
        assert c2["review_version"] != c1["review_version"]

        # Temporary link loss -> archive_invalid records seq=2 -> link recovery reopens at seq=3
        task_row = service.store.data["discovery_candidates"]["event_one"]["groups"][0]["task"]
        with monkeypatch.context() as m:
            m.delitem(task_row, "claim_id")
            archived = client.post(
                f"{claim_path}/review",
                headers=ACTION_HDR,
                json={
                    "expected_version": c2["review_version"],
                    "decision": "archive_invalid",
                    "reason": "回写暂断，归档待复核",
                },
            ).json()
            assert archived["needs_review"] is False
            assert archived["condition"]["archived_invalid"][-1]["check_seq"] == 2

        c3 = client.post(f"{claim_path}/condition", headers=ACTION_HDR).json()
        assert c3["needs_review"] is True
        assert c3["condition"]["check_seq"] == 3
        assert c3["review_version"] != c2["review_version"]

        revised = client.post(
            f"{claim_path}/review",
            headers=ACTION_HDR,
            json={
                "expected_version": c3["review_version"],
                "decision": "revise",
                "reason": "三季报毛利率回落，修订判断",
                "revised_body": "修订后判断：需跟踪四季度毛利率修复情况",
            },
        ).json()
        assert revised["needs_review"] is False
        assert revised["body"] == "修订后判断：需跟踪四季度毛利率修复情况"
        assert revised["metrics_snapshot"]["_discovery"] == disc_lineage

        # Idempotent replay of promotion returns the latest revised claim and preserves lineage
        replay = client.post(
            "/api/research/logic/discovery-claims", json=claim_req, headers=ACTION_HDR
        ).json()
        assert replay == revised
        refreshed = client.post(
            "/api/research/discovery/candidates", json=selection, headers=ACTION_HDR
        ).json()
        assert refreshed["groups"][0]["task"]["claim_id"] == revised["id"]

        # 4. Verify DataHub formal tool facade & zero direct-storage bypass
        tools_resp = client.get("/api/research/data/tools")
        assert tools_resp.status_code == 200
        kline_meta = client.get("/api/research/data/tools/get_stock_kline")
        assert kline_meta.status_code == 200
        assert kline_meta.json()["tool"]["name"] == "get_stock_kline"

    assert (
        pit_facade.resolve_registered_tool_for_query(
            BusinessQuery(capability="market_bars", parameters={"asset": "600519.SH"})
        )
        == "get_stock_kline"
    )
    with pytest.raises(ValidationError):
        BusinessQuery(capability="unregistered_raw_table_bypass", parameters={})
    sid = service.store.create("fingpt", "facade-check")["id"]
    unregistered = BusinessQuery.model_construct(
        capability="unregistered_raw_table_bypass", source="auto", parameters={}
    )
    with pytest.raises(StoreError) as unreg_err:
        asyncio.run(
            service.datahub.execute_internal_business_query(sid, "bypass-probe", unregistered)
        )
    assert unreg_err.value.code == "unregistered_business_query_capability"
    assert not any(name == "session.prompt" for name, _ in native.calls)


# ---------------------------------------------------------------------------
# Journey 3: R32 Journey 3 — Strategy RBAC -> Schedule -> Approval -> Delivery -> Correction
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r32_journey3_strategy_rbac_schedule_approval_delivery_and_correction(
    tmp_path, monkeypatch, _seed_capabilities
):
    app, service, _ = _make_production_app(tmp_path, _seed_capabilities, "j3-delivery")
    assert isinstance(service.daily_readiness_host, ProductionDailyReadinessHost)
    assert callable(service.automations.readiness_provider)

    # 1. Exercise strategy_experiment_access RBAC & analytics_routes on real create_app
    key_file = tmp_path / "tenant-gw.key"
    gw_key = "k" * 64
    key_file.write_text(gw_key, encoding="utf-8")
    os.chmod(key_file, 0o600)

    revoked_flag = {"revoked": False}
    app.state.strategy_principal_revocation_check = lambda _p: not revoked_flag["revoked"]
    app.state.strategy_validation_owner_subject = "alice"

    with monkeypatch.context() as m:
        m.setenv(strategy_experiment_access.TENANT_MODE_ENV, "1")
        m.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
        m.setenv("RWB_TENANT_USER", "alice")
        m.setenv("RWB_TENANT_WORKSPACE", "research")

        with TestClient(app) as client:
            # Missing gateway key -> 403
            r_no_key = client.get("/api/research/strategy-validation")
            assert r_no_key.status_code == 403
            assert r_no_key.json()["error"]["code"] == "tenant_backend_auth_denied"

            # Cross-owner principal -> 403
            app.state.strategy_validation_owner_subject = "bob"
            r_cross = client.get(
                "/api/research/strategy-validation",
                headers={"X-RWB-Tenant-Gateway-Key": gw_key},
            )
            assert r_cross.status_code == 403
            assert r_cross.json()["error"]["code"] == "strategy_access_denied"

            # Revoked principal -> 403
            app.state.strategy_validation_owner_subject = "alice"
            revoked_flag["revoked"] = True
            r_revoked = client.get(
                "/api/research/strategy-validation",
                headers={"X-RWB-Tenant-Gateway-Key": gw_key},
            )
            assert r_revoked.status_code == 403
            assert r_revoked.json()["error"]["code"] == "principal_revoked"

            # Authorized owner -> 200
            revoked_flag["revoked"] = False
            r_ok = client.get(
                "/api/research/strategy-validation",
                headers={"X-RWB-Tenant-Gateway-Key": gw_key},
            )
            assert r_ok.status_code == 200, r_ok.text

            # Production analytics_routes sample-split evaluation
            split_resp = client.post(
                "/api/research/analytics/splits",
                headers={**ACTION_HDR, "X-RWB-Tenant-Gateway-Key": gw_key},
                json={
                    "rows": [
                        {
                            "reference": "s1",
                            "signal_at": "2025-01-10T00:00:00Z",
                            "latest_input_at": "2025-01-09T00:00:00Z",
                            "outcome_end": "2025-01-20T00:00:00Z",
                            "outcome_known_at": "2025-01-21T00:00:00Z",
                        },
                        {
                            "reference": "s2",
                            "signal_at": "2025-03-10T00:00:00Z",
                            "latest_input_at": "2025-03-09T00:00:00Z",
                            "outcome_end": "2025-03-20T00:00:00Z",
                            "outcome_known_at": "2025-03-21T00:00:00Z",
                        },
                    ],
                    "validation_at": "2025-02-01T00:00:00Z",
                    "holdout_at": "2025-04-01T00:00:00Z",
                    "as_of": "2025-05-01T00:00:00Z",
                },
            )
            assert split_resp.status_code == 200, split_resp.text
            assert len(split_resp.json()["train"]) == 1
            assert len(split_resp.json()["validation"]) == 1

    # 2. Schedule under AutomationService with REAL default ProductionDailyReadinessHost
    for cid in ("ch-ok", "ch-fail", "ch-unknown"):
        service.store.data["delivery_channels"][cid] = {
            "id": cid,
            "name": cid,
            "kind": "email",
            "enabled": True,
            "configured": True,
        }
    service.store.save()

    cap_sel = service.capabilities.selection("company-research", 1)
    plan = service.automations.create(
        AutomationCreate.model_validate(
            {
                "name": "策略周报自动计划",
                "target_kind": "skill",
                "target_id": "company-research",
                "target_version": 1,
                "target_sha256": cap_sel["sha256"],
                "input_template": "生成策略周报草稿",
                "workspace_id": "research",
                "output_formats": ["md"],
                "mcp_tools": [],
                "schedule": {"kind": "daily", "timezone": "Asia/Shanghai", "hour": 9, "minute": 0},
                "delivery": {"channel_ids": [], "include_attachments": False},
            }
        )
    )
    service.automations.enable(plan["id"])
    plan_ver = service.automations.get(plan["id"])["definition_version"]
    target_period = date(2026, 12, 24)
    due_at = datetime(2026, 12, 24, 9, 5, 0, tzinfo=UTC)
    service.daily_readiness_host.register_plan(
        plan["id"], version=plan_ver, period_resolver=lambda _due: target_period
    )
    reader_before, resolved_period = service.automations.readiness_provider(
        plan["id"], plan_ver, due_at
    )
    assert resolved_period == target_period
    assert reader_before.query(target_period=target_period, as_of=due_at).status == "pending"

    captured_at = datetime(2026, 12, 24, 9, 0, 0, tzinfo=UTC)
    service.daily_readiness_host.seed_observation(
        period=target_period,
        source_role="primary",
        value=3312.45,
        revision="rev-p1-j3",
        upstream="baostock",
        captured_at=captured_at,
    )
    service.daily_readiness_host.seed_observation(
        period=target_period,
        source_role="reference",
        value=3312.45,
        revision="rev-p1-j3",
        upstream="akshare",
        captured_at=captured_at,
    )
    receipt = service.daily_readiness_host.issue(target_period)
    assert receipt.conflicts == ()

    reader_after, _ = service.automations.readiness_provider(plan["id"], plan_ver, due_at)
    check_at = datetime.now(UTC) + timedelta(seconds=2)
    assert reader_after.query(target_period=target_period, as_of=check_at).status == "ready"

    executed_runs: list[str] = []

    async def local_exec(_plan, run):
        executed_runs.append(run["id"])
        return {"status": "completed", "summary": "offline-strategy-report"}

    service.automations.executor = local_exec
    auto_run = await service.automations.run(plan["id"])
    await service.automations.wait_for_idle()
    assert executed_runs == [auto_run["id"]]

    # Generation bump / warehouse identity drift immediately invalidates prior readiness reader
    service.daily_readiness_host.bump_generation()
    assert reader_after.query(target_period=target_period, as_of=check_at).status == "blocked"

    # 3. Report approval + ALL delivery lifecycle endpoints (strictly dispatched: False) & correction
    service.report_owner_authorizer = lambda: {"id": "alice", "role": "admin", "enabled": True}
    app.state.strategy_principal_revocation_check = None
    app.state.strategy_validation_owner_subject = None
    app.state.report_source_access_checker = lambda *, principal, source_kind, source_run_id: {
        "allowed": True
    }
    monkeypatch.setattr(service.report_workflows.runtime, "public_run", lambda r: dict(r))

    manager = service.report_workflows
    with TestClient(app) as client:
        created_run = client.post(
            "/api/research/report-runs/editor/create",
            json={"mode": "scratch", "title": "策略周报", "period": "2026-W52"},
        )
        assert created_run.status_code in (200, 201), created_run.text
        run_id = created_run.json()["id"]
        workflow_id = manager.catalog.data["runs"][run_id]["workflow_id"]

        pdf_bytes = b"%PDF-1.7\nStrategy Weekly Finalized Report\n%%EOF\n"
        pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
        docx_bytes = _make_docx_bytes(["策略周报摘要：组合年化波动率 11.2%。"])

        with manager.catalog._exclusive():
            row = manager.catalog.data["runs"][run_id]
            editor._save(manager, row, "report.docx", docx_bytes, "upload")
        run_out = manager.catalog.run_path(run_id) / "outputs"
        run_out.mkdir(parents=True, exist_ok=True)
        (run_out / "strategy.pdf").write_bytes(pdf_bytes)

        # Bind citation on draft before finalization
        r_cit = client.put(
            f"/api/research/report-runs/{run_id}/citations",
            headers=ACTION_HDR,
            json={
                "citations": [
                    {
                        "citation_id": "cit-vol",
                        "filename": "report.docx",
                        "object_id": "word/document.xml:p1",
                        "target_kind": "paragraph",
                        "source_kind": "datahub",
                        "source_id": "strategy_vol_series",
                        "source_version": "v1",
                        "source_label": "组合波动率序列",
                        "metric_key": "vol_ann",
                        "captured_value": "11.2%",
                        "captured_unit": "%",
                    }
                ]
            },
        )
        assert r_cit.status_code == 200, r_cit.text

        now_ts = time.time()
        plan_target = {
            "id": "tgt_client",
            "channel": "email",
            "content_profile": "customer_final_pdf",
            "version_mode": "pinned_version",
            "formats": ["pdf"],
            "require_finalized": True,
            "expires_at": now_ts + 3600,
        }
        scope_digest = hashlib.sha256(
            json.dumps(plan_target, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
        ).hexdigest()
        binding = {"artifacts": [{"name": "strategy.pdf", "sha256": pdf_sha}]}
        approval_digest = hashlib.sha256(
            json.dumps(binding, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
        ).hexdigest()
        event_payload = {
            "event_id": "automation-event-exec_j3",
            "attachments": [{"name": "strategy.pdf", "sha256": pdf_sha}],
        }
        event_sha = hashlib.sha256(
            json.dumps(
                event_payload,
                sort_keys=True,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

        with manager.catalog._exclusive():
            row = manager.catalog.data["runs"][run_id]
            row["owner_id"] = "alice"
            row["status"] = "completed"
            row["finalization_status"] = "finalized"
            row["execution_mode"] = "native"
            row["execution_purpose"] = "formal"
            row["session_id"] = "sess-j3"
            row["finalization_binding"] = binding
            row["artifacts"] = [
                *(row.get("artifacts") or []),
                {"name": "strategy.pdf", "sha256": pdf_sha, "valid": True},
            ]
            manager.catalog._save()

        scope = {
            "account": "alice",
            "execution_id": "exec_j3",
            "target_id": "tgt_client",
            "channel_id": "ch_email",
            "revision": "rev_1",
            "members": ["client@example.com"],
            "sources": {"wind": "allow"},
            "license_digest": "a" * 64,
            "event_sha256": event_sha,
            "required": "delivered",
            "expires_at": plan_target["expires_at"],
            "manifest": {
                "principal": "alice",
                "run_id": run_id,
                "period": "2026-W52",
                "finalized": True,
                "approved_at": now_ts - 30,
                "scope_digest": scope_digest,
                "approval_digest": approval_digest,
                "files": [{"name": "strategy.pdf", "sha256": pdf_sha}],
            },
        }
        execution = {
            "id": "exec_j3",
            "report_run_id": run_id,
            "research_status": "completed",
            "delivery_event_sha256": event_sha,
            "delivery_targets": {
                "ch_email": {
                    "account": "alice",
                    "target_id": "tgt_client",
                    "revision": "rev_1",
                    "status": "pending",
                    "attempts": [],
                }
            },
        }

        # 3a. tracking: approve -> assess -> track (all dispatched: False)
        r_appr = client.post(
            f"/api/research/report-runs/{run_id}/deliveries/tracking",
            json={"mode": "approve", "scope": scope, "now": now_ts},
        )
        assert r_appr.status_code == 200, r_appr.text
        assert r_appr.json()["dispatched"] is False
        approval = r_appr.json()["approval"]

        r_assess = client.post(
            f"/api/research/report-runs/{run_id}/deliveries/tracking",
            json={"mode": "assess", "scope": scope, "approval": approval, "now": now_ts},
        )
        assert r_assess.status_code == 200 and r_assess.json()["dispatched"] is False

        r_track = client.post(
            f"/api/research/report-runs/{run_id}/deliveries/tracking",
            json={
                "mode": "track",
                "scope": scope,
                "approval": approval,
                "execution": execution,
                "execution_id": "exec_j3",
                "now": now_ts,
            },
        )
        assert r_track.status_code == 200 and r_track.json()["dispatched"] is False

        # 3b. presend-verify (dispatched: False)
        r_pre = client.post(
            f"/api/research/report-runs/{run_id}/deliveries/presend-verify",
            json={
                "filename": "strategy.pdf",
                "approval": approval,
                "scope": scope,
                "execution": execution,
                "event": event_payload,
                "plan_target": plan_target,
            },
        )
        assert r_pre.status_code == 200, r_pre.text
        assert r_pre.json()["ready"] is True
        assert r_pre.json()["bytes_verified"] is True
        assert r_pre.json()["sha256"] == pdf_sha
        assert r_pre.json()["dispatched"] is False

        # 3c. correction-plan (dispatched: False)
        r_cplan = client.post(
            f"/api/research/report-runs/{run_id}/deliveries/correction-plan",
            json={
                "before": {
                    "account": "alice",
                    "workflow": workflow_id,
                    "period": "2026-W52",
                    "run_id": run_id,
                    "approval_digest": "1" * 64,
                    "blocks": {"summary": "2" * 64, "old_chart": "3" * 64},
                    "original": "available",
                },
                "after": {
                    "account": "alice",
                    "workflow": workflow_id,
                    "period": "2026-W52",
                    "run_id": f"{run_id}_rev2",
                    "approval_digest": "4" * 64,
                    "blocks": {"summary": "5" * 64, "new_table": "6" * 64},
                    "original": "available",
                },
                "history": [
                    {
                        "account": "alice",
                        "target_id": "tgt_client",
                        "run_id": run_id,
                        "approval_digest": "1" * 64,
                        "medium": "attachment",
                        "evidence": "delivered",
                    }
                ],
                "decisions": {},
            },
        )
        assert r_cplan.status_code == 200, r_cplan.text
        cplan = r_cplan.json()
        assert cplan["added"] == ["new_table"]
        assert cplan["removed"] == ["old_chart"]
        assert cplan["changed"] == ["summary"]
        assert cplan["outstanding"] == ["tgt_client"]
        assert cplan["dispatched"] is False

        # 3d. notifications/summary on BOTH report-runs & delivery-center (dispatched: False)
        notif_batch = {
            "account": "alice",
            "recipient": "alice",
            "scope_digest": "b" * 64,
            "window_id": "win_j3",
            "quiet": False,
            "channels": {"feishu": "failed_before_send", "email": "available"},
            "preferences": {
                "weekly_report": {
                    "urgent": {"mode": "immediate", "primary": "feishu", "fallback": "email"}
                }
            },
            "matches": [
                {
                    "event_id": "evt_j3_1",
                    "revision": "rev_1",
                    "topic": "weekly_report",
                    "urgency": "urgent",
                    "rule_id": "r1",
                    "task_id": "t1",
                    "status": "ready",
                }
            ],
        }
        r_notif1 = client.post(
            f"/api/research/report-runs/{run_id}/deliveries/notifications/summary",
            json={"batch": notif_batch},
        )
        assert r_notif1.status_code == 200 and r_notif1.json()["count"] == 1
        assert r_notif1.json()["dispatched"] is False

        r_notif2 = client.post(
            "/api/research/delivery-center/notifications/summary",
            json={"batch": notif_batch},
        )
        assert r_notif2.status_code == 200 and r_notif2.json()["count"] == 1
        assert r_notif2.json()["dispatched"] is False

        # 4. Correction analyze + apply creates new revision (preserves original finalized run)
        r_ana = client.post(
            f"/api/research/report-runs/{run_id}/corrections/analyze",
            json={
                "source_kind": "datahub",
                "source_id": "strategy_vol_series",
                "old_version": "v1",
                "new_version": "v2",
                "old_value": "11.2%",
                "new_value": "12.4%",
                "diff_summary": "复权因子修正导致组合年化波动率更新",
            },
        )
        assert r_ana.status_code == 200, r_ana.text
        ana_data = r_ana.json()
        assert ana_data["affected_run_count"] >= 1
        assert ana_data["correction_notice_sent"] is False
        assert ana_data["auto_delivery_triggered"] is False
        impact = ana_data["impacts"][0]
        target_ids = [t["target_id"] for t in impact["targets"]]
        assert impact["analysis_id"] and target_ids

        r_apply = client.post(
            f"/api/research/report-runs/{run_id}/corrections/apply",
            headers=ACTION_HDR,
            json={
                "analysis_id": impact["analysis_id"],
                "selected_target_ids": target_ids,
                "revision_notes": "新建更正修订稿，保留原定稿",
            },
        )
        assert r_apply.status_code == 200, r_apply.text
        applied = r_apply.json()
        assert applied["created_new_version"] is True
        assert applied["original_finalized_preserved"] is True
        assert applied["auto_delivery_triggered"] is False
        assert applied["target_run_id"] and applied["target_run_id"] != run_id
        # Original finalized artifact remains completely untouched
        assert hashlib.sha256((run_out / "strategy.pdf").read_bytes()).hexdigest() == pdf_sha


# ---------------------------------------------------------------------------
# Journey 4: R33 Friday 17:55 Team Handoff (3-Target + Continuity + Concurrent Restart)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r33_friday_1755_team_handoff_three_targets_continuity_and_restart(
    tmp_path, monkeypatch, _seed_capabilities
):
    # Part A: Real create_gateway HTTP /api/server/team-handoff/* RBAC & private-note isolation
    accounts = AccountStore(tmp_path / "gw-root")
    accounts.create_user("lead", "Lead-Strong-Pass-123!", role="admin")
    alice = accounts.create_user("alice", "Alice-Strong-Pass-123!")
    bob = accounts.create_user("bob", "Bob-Strong-Pass-123!")
    charlie = accounts.create_user("charlie", "Charlie-Strong-Pass-123!")
    outsider = accounts.create_user("outsider", "Outsider-Strong-Pass-123!")
    for uid in (alice.id, bob.id, charlie.id):
        accounts.update_user_governance(uid, user_group="team-alpha")
    accounts.update_user_governance(outsider.id, user_group="team-beta")

    # Alice departs -> disabled
    accounts.set_enabled(alice.id, False)

    class _OfflineGatewayPool:
        def __init__(self) -> None:
            self.running: dict = {}
            self.primary_user_id = None
            self.service_only = False

        async def stop(self, _user_id: str) -> None:
            return None

        async def close(self) -> None:
            return None

    gateway = create_gateway(accounts, _OfflineGatewayPool(), origin=GATEWAY_ORIGIN)

    def login_client(username: str, password: str) -> tuple[TestClient, dict[str, str]]:
        c = TestClient(gateway, base_url=GATEWAY_ORIGIN)
        r = c.post(
            "/api/server/login",
            json={"username": username, "password": password},
            headers={"Origin": GATEWAY_ORIGIN},
        )
        assert r.status_code == 200, r.text
        uid = r.json()["user"]["id"]
        headers = {
            "Origin": GATEWAY_ORIGIN,
            "X-RWB-Page-User": uid,
            "X-Research-User-Action": "?1",
        }
        return c, headers

    lead_c, lead_h = login_client("lead", "Lead-Strong-Pass-123!")
    bob_c, bob_h = login_client("bob", "Bob-Strong-Pass-123!")
    charlie_c, charlie_h = login_client("charlie", "Charlie-Strong-Pass-123!")
    outsider_c, outsider_h = login_client("outsider", "Outsider-Strong-Pass-123!")

    base = "/api/server/team-handoff/projects/team-alpha/proj-friday"

    try:
        # Outsider & non-owner peer blocked from initiating checklist (403)
        for bad_c, bad_h in ((outsider_c, outsider_h), (charlie_c, charlie_h)):
            r_deny = bad_c.post(
                f"{base}/checklist",
                headers=bad_h,
                json={
                    "items": [
                        {
                            "kind": "report_workflow",
                            "object_id": "wf-weekly",
                            "version": "1",
                            "author_id": alice.id,
                            "owner_id": alice.id,
                            "visibility": "team",
                        }
                    ]
                },
            )
            assert r_deny.status_code == 403

        # Team lead inventories project after Alice departs; Alice's private notes are stripped
        r_chk = lead_c.post(
            f"{base}/checklist",
            headers=lead_h,
            json={
                "items": [
                    {
                        "kind": "report_workflow",
                        "object_id": "wf-weekly",
                        "version": "1",
                        "author_id": alice.id,
                        "owner_id": alice.id,
                        "visibility": "team",
                        "plan_ids": ["plan-friday-1800"],
                    },
                    {
                        "kind": "watchlist",
                        "object_id": "wl-secondary",
                        "version": "1",
                        "author_id": alice.id,
                        "owner_id": alice.id,
                        "visibility": "team",
                        "plan_ids": [],
                    },
                    {
                        "kind": "private_note",
                        "object_id": "alice-unpublished-judgment",
                        "version": "1",
                        "author_id": alice.id,
                        "owner_id": alice.id,
                        "visibility": "team",
                    },
                    {
                        "kind": "research_note",
                        "object_id": "alice-personal-scratchpad",
                        "version": "1",
                        "author_id": alice.id,
                        "owner_id": alice.id,
                        "visibility": "private",
                    },
                ]
            },
        )
        assert r_chk.status_code == 201, r_chk.text
        chk_data = r_chk.json()
        assert chk_data["excluded_private_count"] == 2
        assert {item["object_id"] for item in chk_data["items"]} == {"wf-weekly", "wl-secondary"}
        assert "alice-unpublished-judgment" not in r_chk.text
        assert "alice-personal-scratchpad" not in r_chk.text

        # Outsider blocked on inventory & pending (403)
        assert outsider_c.get(f"{base}/inventory", headers=outsider_h).status_code == 403
        assert outsider_c.get(f"{base}/pending", headers=outsider_h).status_code == 403

        # Team lead offers both items to Bob
        r_off1 = lead_c.post(
            f"{base}/items/report_workflow/wf-weekly/offer",
            headers=lead_h,
            json={"version": "1", "revision": 0, "candidate_id": bob.id},
        )
        assert r_off1.status_code == 200 and r_off1.json()["state"] == "offered"

        r_off2 = lead_c.post(
            f"{base}/items/watchlist/wl-secondary/offer",
            headers=lead_h,
            json={"version": "1", "revision": 0, "candidate_id": bob.id},
        )
        assert r_off2.status_code == 200 and r_off2.json()["state"] == "offered"

        # Unauthorized peer Charlie CANNOT steal Bob's offered item
        r_steal = charlie_c.post(
            f"{base}/items/report_workflow/wf-weekly/accept",
            headers=charlie_h,
            json={"version": "1", "revision": 1},
        )
        assert r_steal.status_code in (403, 409)

        # Bob declines wl-secondary (stays in unassigned pending queue) and accepts wf-weekly
        r_dec = bob_c.post(
            f"{base}/items/watchlist/wl-secondary/decline",
            headers=bob_h,
            json={"version": "1", "revision": 1},
        )
        assert r_dec.status_code == 200 and r_dec.json()["state"] == "unassigned"

        r_acc = bob_c.post(
            f"{base}/items/report_workflow/wf-weekly/accept",
            headers=bob_h,
            json={"version": "1", "revision": 1},
        )
        assert r_acc.status_code == 200
        assert r_acc.json()["state"] == "accepted"
        assert r_acc.json()["assignee_id"] == bob.id

        # Pending queue still holds declined wl-secondary and never leaks private notes
        pending_resp = bob_c.get(f"{base}/pending", headers=bob_h, params={"state": "unassigned"})
        assert pending_resp.status_code == 200
        assert [row["object_id"] for row in pending_resp.json()["items"]] == ["wl-secondary"]
        assert "alice-unpublished-judgment" not in pending_resp.text
    finally:
        for c in (lead_c, bob_c, charlie_c, outsider_c):
            c.close()

    # Part B: Real ResearchService + ProductionHandoffAuthority + R33.3 approval continuity
    svc_root = tmp_path / "r33-prod-service"
    service = _make_production_service(svc_root, seed_capabilities=_seed_capabilities)
    assert isinstance(service.production_handoff, ProductionHandoffAuthority)
    assert service.automations.handoff_authority is service.handoff_authority
    assert service.report_workflows.handoff_authority is service.handoff_authority

    for cid in ("ch-ok", "ch-fail", "ch-unknown"):
        service.store.data["delivery_channels"][cid] = {
            "id": cid,
            "name": cid,
            "kind": "email",
            "enabled": True,
            "configured": True,
        }
    service.store.save()

    cap_sel = service.capabilities.selection("company-research", 1)
    plan = service.automations.create(
        AutomationCreate.model_validate(
            {
                "name": "周五18:00团队周报",
                "target_kind": "skill",
                "target_id": "company-research",
                "target_version": 1,
                "target_sha256": cap_sel["sha256"],
                "input_template": "团队周报投递",
                "workspace_id": "research",
                "output_formats": ["md"],
                "mcp_tools": [],
                "schedule": {"kind": "daily", "timezone": "Asia/Shanghai", "hour": 18, "minute": 0},
                "delivery": {
                    "channel_ids": ["ch-ok", "ch-fail", "ch-unknown"],
                    "include_attachments": False,
                },
            }
        )
    )
    item_key = {
        "team_id": "team-alpha",
        "project_id": "proj-friday",
        "kind": "report_workflow",
        "object_id": "wf-weekly",
        "version": "1",
    }
    service.production_handoff.register_project(
        team_id="team-alpha",
        project_id="proj-friday",
        items=[
            {
                **item_key,
                "visibility": "team",
                "author_id": "alice",
                "owner_id": "alice",
                "plan_ids": [plan["id"]],
            },
            {
                **item_key,
                "object_id": "alice-private-note",
                "visibility": "personal",
                "author_id": "alice",
                "owner_id": "alice",
                "plan_ids": [],
            },
        ],
    )
    service.production_handoff.grant_permission("lead", ["view", "offer", "approve"], **item_key)
    service.production_handoff.grant_permission("bob", ["view", "accept", "execute"], **item_key)

    service.production_handoff.set_actor("lead")
    await service.team_handoff.decide(
        actor_id="lead", decision="offer", revision=0, candidate_id="bob", **item_key
    )
    service.production_handoff.set_actor("bob")
    accepted = await service.team_handoff.decide(
        actor_id="bob", decision="accept", revision=1, **item_key
    )
    assert accepted["state"] == "accepted"

    # Setup finalized report run for R33.3 delivery_plans approval continuity verification
    manager = service.report_workflows
    run_id = "d" * 32
    pdf_bytes = b"%PDF-1.7\nFriday 17:55 Team Weekly\n%%EOF\n"
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    run_out = manager.catalog.root / "runs" / run_id / "outputs"
    run_out.mkdir(parents=True, exist_ok=True)
    (run_out / "weekly.pdf").write_bytes(pdf_bytes)

    with manager.catalog._exclusive():
        manager.catalog.data["workflows"]["wf-weekly"] = {
            "id": "wf-weekly",
            "name": "团队周报",
            "draft_manifest": {"name": "团队周报"},
            "versions": {"1": {}},
            "current_version": 1,
        }
        manager.catalog.data["runs"][run_id] = {
            "id": run_id,
            "workflow_id": "wf-weekly",
            "version": 1,
            "period_label": "2026W52",
            "status": "completed",
            "execution_mode": "external_harness",
            "finalization_status": "finalized",
            "finalized_at": time.time() - 60,
            "external_finalization_binding": {
                "finalized_at": time.time() - 60,
                "artifacts": [{"name": "weekly.pdf", "sha256": pdf_sha}],
            },
            "artifacts": [{"name": "weekly.pdf", "sha256": pdf_sha, "valid": True}],
            "collaboration": {
                "grants": [
                    {
                        "id": "g-bob-pdf",
                        "principal_type": "user",
                        "principal_id": "bob",
                        "status": "active",
                        "resource_scope": "customer_pdf",
                        "actions": ["read", "download"],
                    },
                    {
                        "id": "g-bob-body",
                        "principal_type": "user",
                        "principal_id": "bob",
                        "status": "active",
                        "resource_scope": "report_body",
                        "actions": ["read", "download"],
                    },
                ]
            },
        }
        manager.catalog._save()

    monkeypatch.setattr(manager.harness, "verify_external_finalization", lambda _row: True)
    acl_store = collaboration_acl._load_store(manager)
    acl_store["policies"]["wf-weekly"] = {"owner_id": "alice", "space_type": "team"}
    collaboration_acl._save_store(manager, acl_store)

    live_user = {"id": "alice", "role": "admin", "enabled": True}
    service.report_owner_authorizer = lambda: live_user
    req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(research=service)),
        headers=Headers({}),
    )

    expiry = time.time() + 3600
    t_ok = delivery_plans.DeliveryTargetSpec(
        id="t1-ok",
        label="收件人1(成功)",
        recipient="team-1",
        channel="personal_library",
        content_profile="customer_final_pdf",
        formats=["pdf"],
        source_license="internal-team-v1",
        expires_at=expiry,
    )
    t_fail = delivery_plans.DeliveryTargetSpec(
        id="t2-fail",
        label="收件人2(明确失败)",
        recipient="team-2",
        channel="personal_library",
        content_profile="customer_final_pdf",
        formats=["pdf"],
        source_license="internal-team-v1",
        expires_at=expiry,
    )

    team_exec = delivery_plans.execute_run_delivery(
        run_id,
        delivery_plans.ExecuteDeliveryRequest(
            targets=[t_ok, t_fail],
            fail_target_ids=["t2-fail"],
            execution_scope="team",
            approver_id="lead",
            approval_expires_at=expiry,
            source_license="internal-team-v1",
            team_id="team-alpha",
            project_id="proj-friday",
            handoff_revision=accepted["revision"],
        ),
        req,
    )["execution"]
    assert team_exec["status"] == "partial"

    personal_exec = delivery_plans.execute_run_delivery(
        run_id,
        delivery_plans.ExecuteDeliveryRequest(
            targets=[t_fail],
            fail_target_ids=["t2-fail"],
            execution_scope="personal",
            approver_id="lead",
            source_license="internal-team-v1",
        ),
        req,
    )["execution"]

    # Switch active operator to Bob (after handoff)
    live_user = {"id": "bob", "role": "admin", "enabled": True}

    # Personal approval MUST force re-approval
    with pytest.raises(WorkflowError) as personal_err:
        delivery_plans.retry_failed_delivery_targets(
            run_id, personal_exec["id"], delivery_plans.RetryDeliveryRequest(), req
        )
    assert personal_err.value.code == "delivery_reapproval_required"
    assert "personal_approval_non_transferable" in str(personal_err.value)

    # Mutating recipient / channel / license / expiry MUST force re-approval
    for mutated, expected_reason in (
        (t_fail.model_copy(update={"recipient": "external-other"}), "recipient_changed"),
        (t_fail.model_copy(update={"channel": "download_bundle"}), "channel_changed"),
        (t_fail.model_copy(update={"source_license": "public-v2"}), "source_license_changed"),
        (t_fail.model_copy(update={"expires_at": expiry + 7200}), "expiry_changed"),
    ):
        with pytest.raises(WorkflowError) as mut_err:
            delivery_plans.retry_failed_delivery_targets(
                run_id,
                team_exec["id"],
                delivery_plans.RetryDeliveryRequest(targets_override=[t_ok, mutated]),
                req,
            )
        assert mut_err.value.code == "delivery_reapproval_required"
        assert expected_reason in str(mut_err.value)

    # Mutating content digest MUST force re-approval
    with manager.catalog._exclusive():
        orig_binding = manager.catalog.data["runs"][run_id]["external_finalization_binding"]
        manager.catalog.data["runs"][run_id]["external_finalization_binding"] = {
            **orig_binding,
            "artifacts": [{"name": "weekly.pdf", "sha256": "0" * 64}],
        }
        manager.catalog._save()
    with pytest.raises(WorkflowError) as content_err:
        delivery_plans.retry_failed_delivery_targets(
            run_id, team_exec["id"], delivery_plans.RetryDeliveryRequest(), req
        )
    assert content_err.value.code == "delivery_reapproval_required"
    assert "content_or_version_changed" in str(content_err.value)
    with manager.catalog._exclusive():
        manager.catalog.data["runs"][run_id]["external_finalization_binding"] = orig_binding
        manager.catalog._save()

    # Revoking approver MUST force re-approval
    service.production_handoff.revoke_actor("lead")
    with pytest.raises(WorkflowError) as rev_err:
        delivery_plans.retry_failed_delivery_targets(
            run_id, team_exec["id"], delivery_plans.RetryDeliveryRequest(), req
        )
    assert rev_err.value.code == "delivery_reapproval_required"
    assert "approver_revoked" in str(rev_err.value)

    # Restore approver -> Bob retries ONLY t2-fail under team approval continuity
    service.production_handoff.grant_permission("lead", ["view", "offer", "approve"], **item_key)
    retried = delivery_plans.retry_failed_delivery_targets(
        run_id, team_exec["id"], delivery_plans.RetryDeliveryRequest(), req
    )
    assert retried["retried_target_ids"] == ["t2-fail"]
    assert retried["execution"]["principal"] == "alice"
    assert retried["execution"]["status"] == "registered"

    # Part C: 3-Target Automation (Success / Explicit Fail / Unknown) + Concurrent Retries + Fresh Restart
    service.production_handoff.bind_plan_handoff(
        plan["id"],
        execution_scope="team",
        independent=True,
        approver_id="lead",
        approval_id="appr-friday-team",
        revision=accepted["revision"],
        expires_at=time.time() + 3600,
        **item_key,
    )
    mark_handoff(service.automations, plan["id"])
    auto_row = service.automations._new_run(
        plan["id"], trigger="schedule", scheduled_for=None, retry_of=None, status="completed"
    )
    auto_row.update(
        delivery_status="failed",
        delivery_receipts={
            "ch-ok": {
                "status": "delivered",
                "attempts": 1,
                "actor": "alice",
                "approval": "appr-friday-team",
                "attempt_id": "att-ok",
            },
            "ch-fail": {
                "status": "not_delivered",
                "attempts": 1,
                "actor": "alice",
                "approval": "appr-friday-team",
                "attempt_id": "att-fail",
            },
            "ch-unknown": {
                "status": "unknown",
                "attempts": 1,
                "actor": "alice",
                "approval": "appr-friday-team",
                "attempt_id": "att-unknown",
            },
        },
    )
    service.store.save()

    sent_channels: list[str] = []
    lookup_queries: list[tuple[str, str, str]] = []

    class OfflineTransport:
        async def deliver_guarded(self, channel, _event, check):
            await asyncio.sleep(0)
            check()
            sent_channels.append(channel["id"])

    def open_fresh_instance() -> ResearchService:
        fresh = _make_production_service(svc_root, seed_capabilities=_seed_capabilities)
        fresh.production_handoff.set_actor("bob")
        fresh.automations.dispatcher = DeliveryDispatcher(transport=OfflineTransport())

        def read_only_lookup(run_ref, channel_id, attempt_id):
            lookup_queries.append((run_ref, channel_id, attempt_id))
            r_row = fresh.automations._run_row(run_ref)
            step = Step(
                r_row["automation_id"],
                r_row["definition_version"],
                r_row["id"],
                "lookup",
                channel_id,
                r_row["delivery_targets"][channel_id],
                attempt_id,
            )
            verdict = "not_delivered" if channel_id == "ch-fail" else "unknown"
            return Confirmation(step, verdict)

        fresh.automations.delivery_lookup = read_only_lookup
        return fresh

    # Fresh restart #1: reconciles unknown read-only (stays unknown), ZERO sends!
    restarted_1 = open_fresh_instance()
    await asyncio.gather(restarted_1.automations.start(), restarted_1.automations.start())
    await restarted_1.automations.wait_for_idle()
    try:
        row_after_r1 = restarted_1.automations._run_row(auto_row["id"])
        assert sent_channels == []
        assert any(cid == "ch-unknown" for _, cid, _ in lookup_queries)
        assert row_after_r1["delivery_receipts"]["ch-ok"]["status"] == "delivered"
        assert row_after_r1["delivery_receipts"]["ch-unknown"]["status"] == "unknown"

        # Target 1 (succeeded) and Target 3 (unconfirmed unknown) CANNOT be retried
        for blocked_ch in ("ch-ok", "ch-unknown"):
            with pytest.raises(AutomationError):
                await restarted_1.automations.retry_delivery_target(auto_row["id"], blocked_ch)
        assert sent_channels == []

        # Concurrent retries on Target 2 (explicit fail): at most ONE send!
        results = await asyncio.gather(
            restarted_1.automations.retry_delivery_target(auto_row["id"], "ch-fail"),
            restarted_1.automations.retry_delivery_target(auto_row["id"], "ch-fail"),
            return_exceptions=True,
        )
        assert sum(isinstance(x, AutomationError) for x in results) == 1
        assert sent_channels == ["ch-fail"]
        b_receipt = restarted_1.automations._run_row(auto_row["id"])["delivery_receipts"]["ch-fail"]
        assert b_receipt["status"] == "delivered"
        assert b_receipt["actor"] == "bob"
        assert b_receipt["previous_attempts"][0]["actor"] == "alice"
    finally:
        await restarted_1.automations.close()

    # Fresh restart #2: ZERO duplicate sends after restart!
    restarted_2 = open_fresh_instance()
    await restarted_2.automations.start()
    await restarted_2.automations.wait_for_idle()
    try:
        assert sent_channels == ["ch-fail"]
        assert (
            restarted_2.automations._run_row(auto_row["id"])["delivery_receipts"]["ch-unknown"][
                "status"
            ]
            == "unknown"
        )
    finally:
        await restarted_2.automations.close()


# ---------------------------------------------------------------------------
# Journey 5: R34 08:29 / 09:15 Correction Window (Real ProductionCorrectionHost)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_r34_0829_0915_correction_window_production_host_sealing_and_restart(
    tmp_path, monkeypatch, _seed_capabilities
):
    root = tmp_path / "r34-prod-window"
    service = _make_production_service(root, seed_capabilities=_seed_capabilities)
    assert isinstance(service.production_correction_host, ProductionCorrectionHost)
    assert service.automations.correction_window is not None

    # Pinned deterministic Shanghai/UTC timeline (strictly in the past relative to wall clock)
    t_0820 = datetime(2026, 12, 24, 8, 20, 0, tzinfo=SHANGHAI).astimezone(UTC)
    t_0825 = datetime(2026, 12, 24, 8, 25, 0, tzinfo=SHANGHAI).astimezone(UTC)
    t_0829 = datetime(2026, 12, 24, 8, 29, 0, tzinfo=SHANGHAI).astimezone(UTC)
    t_0830 = datetime(2026, 12, 24, 8, 30, 0, tzinfo=SHANGHAI).astimezone(UTC)
    t_0915 = datetime(2026, 12, 24, 9, 15, 0, tzinfo=SHANGHAI).astimezone(UTC)

    clock_box = [t_0825.timestamp()]
    service.automations.correction_window.clock = lambda: clock_box[0]

    host = service.production_correction_host
    actor = host.report_authority.actor
    service.report_owner_authorizer = lambda: {"id": actor, "role": "admin", "enabled": True}

    run_id = "c" * 32
    exec_id = "exec-r34-morning"
    channel_id = "ch-email-c"
    pdf_bytes = b"%PDF-1.7\nMorning Brief: Gross Margin 31%\n%%EOF\n"
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    canonical_payload = b'{"gross_margin": 0.31}'
    version_sha = hashlib.sha256(canonical_payload).hexdigest()
    final_binding = {
        "canonical_sha256": version_sha,
        "finalized_at": t_0820.timestamp(),
        "artifacts": [{"name": "morning.pdf", "sha256": pdf_sha}],
    }
    approval_digest = hashlib.sha256(
        json.dumps(final_binding, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()

    sid = service.store.create("fingpt", "晨报 R34")["id"]
    out_dir = service.store.directory(sid) / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "morning.pdf").write_bytes(pdf_bytes)
    (out_dir / "research-report.json").write_bytes(canonical_payload)

    catalog = service.report_workflows.catalog
    with catalog._exclusive():
        catalog.data["workflows"]["morning-brief"] = {
            "id": "morning-brief",
            "name": "晨会早报",
            "draft_manifest": {"name": "晨会早报"},
            "versions": {"1": {}},
            "current_version": 1,
        }
        catalog.data["runs"][run_id] = {
            "id": run_id,
            "workflow_id": "morning-brief",
            "version": 1,
            "owner_id": actor,
            "trigger": "automation",
            "status": "completed",
            "execution_mode": "native",
            "execution_purpose": "formal",
            "finalization_status": "finalized",
            "finalization_binding": final_binding,
            "session_id": sid,
            "artifacts": [
                {"name": "morning.pdf", "sha256": pdf_sha, "valid": True},
                {"name": "report.md", "sha256": version_sha, "valid": True},
            ],
            "collaboration": {
                "grants": [
                    {
                        "id": "grant-b",
                        "principal_type": "user",
                        "principal_id": "reader-b",
                        "status": "active",
                        "resource_scope": "customer_pdf",
                        "version_mode": "pinned_version",
                        "filename": "morning.pdf",
                        "pinned_revision": pdf_sha,
                        "actions": ["read", "download"],
                    }
                ]
            },
        }
        catalog._save()

    service.store.data["automation_runs"][exec_id] = {
        "id": exec_id,
        "automation_id": "auto-morning-r34",
        "definition_version": 1,
        "definition_snapshot": {
            "target": {"kind": "report_workflow", "id": "morning-brief", "version": 1}
        },
        "research_status": "completed",
        "report_run_id": run_id,
        "session_id": sid,
        "delivery_targets": {channel_id: "rev-ch-1"},
        "delivery_receipts": {},
    }
    service.store.save()

    # Window: 08:20 -> 08:30 (NO grace_until authorized -> 09:15 MUST stop & escalate to manual!)
    morning_binding = Binding(
        principal_id=actor,
        run_id=run_id,
        version_sha256=version_sha,
        approval_digest=approval_digest,
        account=host.account,
        execution_id=exec_id,
        target_id="tgt-c",
        channel_id=channel_id,
        revision="rev-ch-1",
        opens_at=t_0820.timestamp(),
        closes_at=t_0830.timestamp(),
        expires_at=t_0915.timestamp() + 3600,
        grace_until=None,
        required="accepted",
    )
    host.register_binding(morning_binding)

    # Issue controlled link for reader-b BEFORE 08:25 correction arrives
    wall_now = time.time()
    monkeypatch.setattr(service.report_workflows.runtime, "public_run", lambda r: dict(r))
    links = DeliveryLinks(
        service.report_workflows,
        lambda _r, _p, _f: Retention(
            original=wall_now + 3600, summary=wall_now + 3600, audit=wall_now + 3600
        ),
    )
    link_token = links.issue(run_id, "grant-b", "reader-b", wall_now + 1800)
    assert links.download(link_token, "reader-b") == pdf_bytes

    # 08:25 vendor corrects gross margin 31% -> 13% (+ unrelated FX fact)
    scope = StoreScope(actor, "personal-research-v1", "wind", "d" * 64)
    ds_margin = DatasetIdentity(
        "fundamentals",
        "600519.SH",
        "CN",
        "quarterly",
        "ratio",
        "none",
        "raw",
        "e" * 64,
        ("gross_margin",),
    )
    ds_fx = DatasetIdentity(
        "macro", "USDCNY", "CN", "daily", "rate", "none", "raw", "f" * 64, ("fx",)
    )
    raw_old = RawOriginal(b"gross_margin=0.31")
    raw_new = RawOriginal(b"gross_margin=0.13")
    raw_fx = RawOriginal(b"usdcny=7.20")
    old_rec = host.register_fact(
        scope,
        ds_margin,
        Fact(
            "gross_margin",
            date(2026, 9, 30),
            "quarterly",
            "0.31",
            t_0820,
            t_0820,
            "v1",
            raw_old.sha256,
        ),
        raw_old,
        t_0820,
    )
    new_rec = host.register_fact(
        scope,
        ds_margin,
        Fact(
            "gross_margin",
            date(2026, 9, 30),
            "quarterly",
            "0.13",
            t_0825,
            t_0825,
            "v2",
            raw_new.sha256,
        ),
        raw_new,
        t_0825,
    )
    fx_rec = host.register_fact(
        scope,
        ds_fx,
        Fact("fx", date(2026, 12, 23), "daily", "7.20", t_0820, t_0820, "fx-v1", raw_fx.sha256),
        raw_fx,
        t_0820,
    )
    corr_event = TrustedCorrection("corr-gm-0825", old_rec, new_rec, t_0825)
    host.register_correction(scope, corr_event)
    corrected_sid = source_id(old_rec)

    # 1. Directly-cited report pauses & controlled link seals (old link NEVER swaps to new version)
    cit_store = correction_impact._load_store(service.report_workflows)
    cit_store.setdefault("citations", {})[run_id] = [
        {
            "citation_id": "cit-gm-direct",
            "source_kind": "datahub",
            "source_id": corrected_sid,
            "source_version": "v1",
            "target_kind": "table",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    host.bind_citation_record(run_id, "cit-gm-direct", old_rec)

    observed = host.observe_correction(
        run_id,
        "corr-gm-0825",
        source_kind="datahub",
        source_id=corrected_sid,
        old_version="v1",
    )
    assert pdf_sha in observed["sealed_revisions"]
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"
    with pytest.raises(WorkflowError) as sealed_err:
        links.download(link_token, "reader-b")
    assert sealed_err.value.code == "delivery_link_unavailable"

    # Duplicate correction event is idempotent and does not corrupt window state
    dup_observed = host.observe_correction(
        run_id,
        "corr-gm-0825",
        source_kind="datahub",
        source_id=corrected_sid,
        old_version="v1",
    )
    assert dup_observed["correction_id"] == "corr-gm-0825"
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"

    # 2. Derived-cited report (real analytics_impact.citation_lineage) pauses
    cit_store["citations"][run_id] = [
        {
            "citation_id": "cit-gm-derived",
            "source_kind": "analytics",
            "source_id": "score-roe",
            "source_version": "s1",
            "target_kind": "chart",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    calc_ctx = analytics_impact.CalculationContext("personal", t_0825, "cn", snapshot="snap-r34")
    root_in = analytics_impact.BoundInput(
        analytics_impact.Dependency(
            calc_ctx, analytics_impact.CalculationKey("600519.SH", "2026Q3", "score", "v1", "pit")
        ),
        ("analytics", "score-roe", "s1"),
    )
    leaf_in = analytics_impact.BoundInput(
        analytics_impact.Dependency(
            calc_ctx, analytics_impact.CalculationKey("600519.SH", "2026Q3", "margin", "v1", "pit")
        ),
        ("datahub", corrected_sid, "v1"),
    )
    host.bind_citation_lineage(
        run_id,
        "cit-gm-derived",
        root_in,
        {
            root_in: analytics_impact.InputProof((leaf_in,), complete=True, leaf=False),
            leaf_in: analytics_impact.InputProof((), complete=True, leaf=True),
        },
        calc_ctx,
    )
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"

    # 3. Missing-citation AND unverified knowledge citation fail closed -> hold
    cit_store["citations"][run_id] = []
    correction_impact._save_store(service.report_workflows, cit_store)
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"

    cit_store["citations"][run_id] = [
        {
            "citation_id": "cit-kb-unverified",
            "source_kind": "knowledge_evidence",
            "source_id": "a" * 64 + ":" + "b" * 64,
            "source_version": "k1",
            "target_kind": "paragraph",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"

    # 4. 08:29 proven exclusion (FX-only, active approval, within 08:20..08:30 window) -> auto-resumes!
    clock_box[0] = t_0829.timestamp()
    cit_store["citations"][run_id] = [
        {
            "citation_id": "cit-fx-only",
            "source_kind": "datahub",
            "source_id": source_id(fx_rec),
            "source_version": "fx-v1",
            "target_kind": "paragraph",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    host.bind_citation_record(run_id, "cit-fx-only", fx_rec)
    res_0829 = service.automations.correction_window.check(exec_id, channel_id)
    assert res_0829["action"] == "eligible"

    # Formatting-only revision stays readable with notice banner & exact original PDF bytes
    state_after, seq_after = service.correction_windows.review_window(
        run_id,
        pdf_sha,
        "corr-gm-0825",
        impact="minor",
        basis="确认仅排版注释调整",
        expected_sequence=1,
    )
    assert state_after == "notice"
    banner, notice_seq = links.notice(link_token, "reader-b")
    assert banner == delivery_window.NOTICE and notice_seq == seq_after
    assert links.download(link_token, "reader-b", shown_sequence=notice_seq) == pdf_bytes

    # 5. 09:15 past window (closes_at=08:30, grace_until=None) -> stops & escalates to manual!
    clock_box[0] = t_0915.timestamp()
    res_0915 = service.automations.correction_window.check(exec_id, channel_id)
    assert res_0915["action"] == "manual"

    # 6. Fresh ResearchService restart preserves persisted correction evidence & never increases send count
    send_count = {"n": 0}

    class CountingTransport:
        async def deliver_guarded(self, _channel, _event, check):
            check()
            send_count["n"] += 1

    fresh = _make_production_service(root, seed_capabilities=_seed_capabilities)
    fresh.automations.dispatcher = DeliveryDispatcher(transport=CountingTransport())
    fresh.automations.correction_window.clock = lambda: t_0915.timestamp()
    await fresh.automations.start()
    await fresh.automations.wait_for_idle()
    try:
        assert send_count["n"] == 0
        # Persisted evidence remains in store across restart
        assert "corr-gm-0825" in fresh.store.data["automation_correction_evidence"][run_id]
        # Re-sealing on restart remains sealed without swapping original PDF
        state_reloaded, _ = delivery_window.window_state(
            fresh.report_workflows.catalog, run_id, pdf_sha
        )
        assert state_reloaded == "notice"
    finally:
        await fresh.automations.close()


# ---------------------------------------------------------------------------
# Journey 6: R9 Moutai (600519.SH) 5-Year Daily Dual-Entry Consistency
# ---------------------------------------------------------------------------


def test_r9_moutai_5year_daily_dual_entry_parity_http_vs_datahub_tool(
    tmp_path, monkeypatch, _seed_capabilities
):
    # Deterministic 5-year Moutai (600519.SH) dataset: 2021-01-04 .. 2025-12-31
    start_day = date(2021, 1, 4)
    end_day = date(2025, 12, 31)
    calendar_rows: list[dict[str, object]] = []
    bar_rows: list[dict[str, object]] = []

    cursor = start_day
    idx = 0
    while cursor <= end_day:
        is_trading = cursor.weekday() < 5
        calendar_rows.append({"date": cursor.isoformat(), "is_trading_day": is_trading})
        if is_trading:
            base_px = round(1500.0 + (idx % 250) * 1.25 + (cursor.year - 2021) * 35.0, 2)
            open_px = round(base_px - 3.5, 2)
            high_px = round(base_px + 12.25, 2)
            low_px = round(base_px - 9.75, 2)
            close_px = round(base_px + 2.5, 2)
            volume = int(2_000_000 + (idx % 97) * 15_000)
            turnover = round(close_px * volume, 2)
            bar_rows.append(
                {
                    "asset": "600519.SH",
                    "date": cursor.isoformat(),
                    "open": open_px,
                    "high": high_px,
                    "low": low_px,
                    "close": close_px,
                    "volume": volume,
                    "turnover": turnover,
                    "adjustment": "none",
                }
            )
            idx += 1
        cursor += timedelta(days=1)

    assert len(bar_rows) >= 1200  # Full 5-year daily bar series (~1,303 trading days)

    # Zero-network guard: any live provider fetch MUST fail immediately
    async def forbid_network(*_args, **_kwargs):
        raise AssertionError("live network fetch is strictly forbidden in R9 warehouse E2E")

    monkeypatch.setattr(providers_akshare, "fetch", forbid_network)

    app, service, _ = _make_production_app(tmp_path, _seed_capabilities, "r9-moutai-5y")

    # Wire real ResearchWarehouse backed by isolated in-memory MarketStore (zero Postgres/network)
    class _MemoryWarehouseBackend(InMemoryMarketStore):
        def bootstrap(self) -> None:
            return None

    mem_backend = _MemoryWarehouseBackend(emit_events=False)
    warehouse = ResearchWarehouse(
        service.store.root,
        keyring=service.datahub.connections.keyring,
        backend_factory=lambda _profile, _secret: mem_backend,
    )
    saved_status = warehouse.save(
        {
            "host": "127.0.0.1",
            "port": 55432,
            "database": "rwb_market_moutai_r9",
            "username": "rwb_test",
            "sslmode": "disable",
            "password": "synthetic-warehouse-pw",
        }
    )
    warehouse.initialize(saved_status["profile_id"], "rwb_market_moutai_r9")
    service.datahub.warehouse = warehouse

    # Seed complete 5-year CN trading calendar & 5-year Moutai bars into real ResearchWarehouse
    profile = warehouse._profile()
    ak_digest = service.datahub.source_configuration_digest("akshare")
    cal_result = ProviderResult(
        rows=calendar_rows,
        raw=[json.dumps(calendar_rows, sort_keys=True).encode()],
        status="complete",
        pagination_complete=True,
        provider_id="akshare",
    )
    warehouse._save_calendar(profile, ak_digest, start_day, end_day, cal_result)
    loaded_cal = warehouse._stored_calendar(profile, ak_digest, start_day, end_day, None)
    assert loaded_cal is not None
    warehouse._calendars.append(loaded_cal)

    seed_query = BusinessQuery(
        capability="market_bars",
        source="akshare",
        parameters={
            "asset": "600519.SH",
            "asset_type": "stock",
            "start_date": start_day.isoformat(),
            "end_date": end_day.isoformat(),
            "frequency": "daily",
            "adjustment": "none",
        },
    )
    bars_raw = json.dumps(bar_rows, sort_keys=True).encode()
    bars_provider_result = ProviderResult(
        rows=bar_rows,
        raw=[bars_raw],
        status="complete",
        pagination_complete=True,
        provider_id="akshare",
        fields=WAREHOUSE_FIELDS,
        metadata={"upstream_id": "akshare"},
    )
    ingested_ver = warehouse.ingest(seed_query, "akshare", ak_digest, bars_provider_result)
    assert ingested_ver is not None

    # Clear in-memory calendar cache so prepare() proves it loads the 5-year calendar from storage
    warehouse._calendars.clear()

    with TestClient(app) as client:
        # Entry A: HTTP API / Asset Page read path
        obs_resp = client.post(
            "/api/research/assets/observations",
            headers={"Idempotency-Key": f"moutai-5y-{uuid4().hex[:12]}"},
            json={
                "asset": "600519.SH",
                "asset_type": "stock",
                "source": "akshare",
                "sections": ["history"],
                "start_date": start_day.isoformat(),
                "end_date": end_day.isoformat(),
                "frequency": "daily",
                "adjustment": "none",
            },
        )
        assert obs_resp.status_code == 202, obs_resp.text
        obs = obs_resp.json()
        oid = obs["id"]
        sid = obs["session_id"]

        # Wait briefly for background observation block task to complete
        obs_detail = obs
        for _ in range(100):
            polled = client.get(f"/api/research/assets/observations/{oid}")
            assert polled.status_code == 200
            obs_detail = polled.json()
            if obs_detail["blocks"]["history"]["status"] != "loading":
                break
            time.sleep(0.02)

        hist_block = obs_detail["blocks"]["history"]
        assert hist_block["status"] == "complete", hist_block
        did_http = hist_block["dataset"]["dataset_id"]

        meta_http = client.get(f"/api/research/sessions/{sid}/datasets/{did_http}").json()
        rows_http: list[dict] = []
        offset = 0
        while True:
            page = client.get(
                f"/api/research/sessions/{sid}/datasets/{did_http}/rows",
                params={"offset": offset, "limit": 500},
            )
            assert page.status_code == 200, page.text
            items = page.json()["items"]
            rows_http.extend(items)
            if len(items) < 500:
                break
            offset += 500

        # Entry B: Formal DataHub registered business tool / NL entry (`get_stock_kline`)
        tool_resp = client.post(
            "/api/research/data/tools/get_stock_kline/execute",
            json={
                "scope": "market",
                "source_override": "akshare",
                "arguments": {
                    "request_id": "r9-moutai-5y-nl",
                    "asset": "600519.SH",
                    "start_date": start_day.isoformat(),
                    "end_date": end_day.isoformat(),
                    "frequency": "daily",
                    "adjustment": "none",
                },
            },
        )
        assert tool_resp.status_code == 200, tool_resp.text
        tool_payload = tool_resp.json()
        assert tool_payload["data_success"] is True
        rows_tool = tool_payload["rows"]

        # Exact dual-entry parity assertions (row count, date range, OHLCV, adjustment, recorded_facts)
        assert len(rows_http) == len(rows_tool) == len(bar_rows)
        assert rows_http[0]["date"] == rows_tool[0]["date"] == "2021-01-04"
        assert rows_http[-1]["date"] == rows_tool[-1]["date"] == "2025-12-31"
        assert rows_http == rows_tool == bar_rows

        pm_http = meta_http["provider_metadata"]
        pm_tool = tool_payload["provider_metadata"]
        assert pm_http["warehouse_hit"] is True and pm_tool["warehouse_hit"] is True
        assert pm_http["warehouse_semantics_digest"] == pm_tool["warehouse_semantics_digest"]
        assert pm_http["warehouse_snapshot_sha256"] == pm_tool["warehouse_snapshot_sha256"]

        rf_http = pm_http["recorded_facts"]
        rf_tool = pm_tool["recorded_facts"]
        assert rf_http["engine"] == rf_tool["engine"] == "recorded_facts_v1"
        assert rf_http["dataset_version"] == rf_tool["dataset_version"]
        assert (
            rf_http["verified_periods"]
            == rf_tool["verified_periods"]
            == [
                "2021-01-04",
                "2025-12-31",
            ]
        )
        assert rf_http["verified_fact_count"] == rf_tool["verified_fact_count"] > 0
        assert rf_http["fact_identities"] == rf_tool["fact_identities"]
        assert rf_http["source_versions"] == rf_tool["source_versions"]
        assert (
            rf_http["revision_order"]
            == rf_tool["revision_order"]
            == ("available_at_desc_ingested_at_desc")
        )

        # Strict source isolation: requesting source_override="wind" NEVER substitutes akshare local bars
        wrong_src = client.post(
            "/api/research/data/tools/get_stock_kline/execute",
            json={
                "scope": "market",
                "source_override": "wind",
                "arguments": {
                    "request_id": "r9-moutai-5y-wind",
                    "asset": "600519.SH",
                    "start_date": start_day.isoformat(),
                    "end_date": end_day.isoformat(),
                    "frequency": "daily",
                    "adjustment": "none",
                },
            },
        )
        assert wrong_src.status_code in (400, 403, 409, 422, 503) or (
            wrong_src.status_code == 200 and wrong_src.json().get("data_success") is False
        )
