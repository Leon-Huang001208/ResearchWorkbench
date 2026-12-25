"""Offline unit tests for Reports Phase 3: 3-route refresh, zero-LLM rules check, delivery dry_run/transport & Logic OS feedback."""

from __future__ import annotations

import ast
import io
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import docx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import pit_lake
from app.research_web import report_workflow_routes as routes
from app.research_web.automation.channels import DeliveryChannelStore
from app.research_web.automation.models import DeliveryChannelPut
from app.research_web.logic.storage import LogicStore
from app.research_web.report_workflows import (
    delivery_plans,
    editor,
    knowledge_views,
    periodic_refresh,
    quality_rules_check,
)
from app.research_web.report_workflows.manager import ReportWorkflowManager
from app.research_web.report_workflows.models import WorkflowError
from app.research_web.store import Store, StoreError

USER_ACTION = {"X-Research-User-Action": "?1"}


class _MemoryKeyring:
    def __init__(self) -> None:
        self.data: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.data.get((service, account))

    def set_password(self, service: str, account: str, password: str) -> None:
        self.data[(service, account)] = password

    def delete_password(self, service: str, account: str) -> None:
        self.data.pop((service, account), None)


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    word_doc = docx.Document()
    for text in paragraphs:
        word_doc.add_paragraph(text)
    buf = io.BytesIO()
    word_doc.save(buf)
    return buf.getvalue()


def _create_sample_pit_db(lake_root: Path) -> Path:
    db_path = lake_root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE market_regime_daily (
            trade_date TEXT,
            regime_label TEXT,
            trend_score REAL,
            breadth_score REAL,
            bubble_temp_score REAL
        );
        INSERT INTO market_regime_daily VALUES ('2026-12-23', 'rebound_rotation', 68.5, 61.2, 42.0);

        CREATE TABLE macro_allocation_signals (
            trade_date TEXT,
            equity_weight REAL,
            bond_weight REAL,
            gold_weight REAL,
            cash_weight REAL
        );
        INSERT INTO macro_allocation_signals VALUES ('2026-12-23', 0.55, 0.25, 0.12, 0.08);

        CREATE TABLE index_daily_bars (
            symbol TEXT,
            name TEXT,
            kind TEXT,
            trade_date TEXT,
            close REAL
        );
        INSERT INTO index_daily_bars VALUES
            ('801080.SI', '电子', 'sw1', '2026-12-23', 105.0),
            ('801080.SI', '电子', 'sw1', '2026-12-22', 104.0),
            ('801080.SI', '电子', 'sw1', '2026-12-21', 103.0),
            ('801080.SI', '电子', 'sw1', '2026-12-20', 102.0),
            ('801080.SI', '电子', 'sw1', '2026-12-19', 101.0),
            ('801080.SI', '电子', 'sw1', '2026-12-18', 100.0);
        """)
    conn.commit()
    conn.close()
    return db_path


@pytest.fixture
def phase3_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "xlwings", None)
    store = Store(tmp_path / "account_p3")
    keyring_backend = _MemoryKeyring()
    delivery_channels = DeliveryChannelStore(store, keyring_backend=keyring_backend)
    logic_store = LogicStore(tmp_path / "account_p3" / "logic")

    service = NS(
        store=store,
        report_owner_authorizer=lambda: {"id": "owner_a", "role": "admin", "enabled": True},
        delivery_channels=delivery_channels,
        logic=NS(store=logic_store),
        asset_workspace=NS(list_observations=list),
        dossiers=NS(list=lambda **_kw: {"items": []}),
        frameworks=NS(catalog=lambda: {"items": []}),
        market=NS(
            overview=lambda: {
                "trade_date": "2026-12-23",
                "market_state": {"label": "收盘"},
                "sections": {
                    "indices": {
                        "trade_date": "2026-12-23",
                        "rows": [
                            {
                                "symbol": "000300.SH",
                                "name": "沪深300",
                                "close": 4120.5,
                                "change_pct": 1.35,
                            },
                            {
                                "symbol": "399006.SZ",
                                "name": "创业板指",
                                "close": 2250.2,
                                "change_pct": 2.18,
                            },
                        ],
                    }
                },
            }
        ),
        knowledge=None,
        datahub=None,
    )
    manager = ReportWorkflowManager(service)
    service.report_workflows = manager

    app = FastAPI()
    app.state.research = service

    @app.exception_handler(WorkflowError)
    async def _wf_err(_request, exc: WorkflowError):
        return JSONResponse(
            status_code=exc.status,
            content={"error": {"code": exc.code, "message": str(exc)}},
        )

    @app.exception_handler(StoreError)
    async def _st_err(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"error": {"code": exc.code, "message": str(exc)}},
        )

    app.include_router(routes.router)
    client = TestClient(app)
    return NS(
        app=app,
        client=client,
        manager=manager,
        service=service,
        delivery_channels=delivery_channels,
        logic_store=logic_store,
        tmp_path=tmp_path,
    )


def _create_run_with_docx(
    phase3_app, paragraphs: list[str], *, title: str = "周报测试", period: str = "2026-W52"
) -> str:
    created = phase3_app.client.post(
        "/api/research/report-runs/editor/create",
        json={"mode": "scratch", "title": title, "period": period},
    ).json()
    run_id = created["id"]
    raw_docx = _make_docx_bytes(paragraphs)
    with phase3_app.manager.catalog._exclusive():
        row = phase3_app.manager.catalog.data["runs"][run_id]
        editor._save(phase3_app.manager, row, "report.docx", raw_docx, "upload")
    return run_id


def test_periodic_3route_refresh_pit_snapshot_degradation_and_wind_honesty(
    phase3_app, monkeypatch: pytest.MonkeyPatch
):
    client = phase3_app.client
    run_id = _create_run_with_docx(phase3_app, ["核心结论", "本周权益资产表现稳健。"])

    # Mount isolated local PIT lake
    lake_root = phase3_app.tmp_path / "pit_lake_ro"
    _create_sample_pit_db(lake_root)
    monkeypatch.setattr(pit_lake, "select_root", lambda: lake_root)
    monkeypatch.setattr(sys, "platform", "darwin")

    st0 = client.get(f"/api/research/report-runs/{run_id}/refresh-status")
    assert st0.status_code == 200, st0.text
    status_data = st0.json()
    routes_by_id = {r["id"]: r for r in status_data["routes"]}
    assert routes_by_id["datahub_pit"]["available"] is True
    assert routes_by_id["datahub_pit"]["status"] == "ready"
    assert routes_by_id["datahub_pit"]["pit_available"] is True
    assert routes_by_id["excel_upload"]["available"] is True
    assert routes_by_id["wind_excel"]["available"] is False
    assert routes_by_id["wind_excel"]["status"] == "platform_unavailable"
    assert "macOS" in routes_by_id["wind_excel"]["reason"]
    assert status_data["automation_summary"]["dependency_status"] == "ready"

    # Missing X-Research-User-Action -> 403
    no_hdr = client.post(
        f"/api/research/report-runs/{run_id}/refresh-data",
        json={"route": "datahub_pit"},
    )
    assert no_hdr.status_code == 403

    # Wind Excel on macOS -> honest 409 platform_unavailable (NEVER fake PASS)
    wind_resp = client.post(
        f"/api/research/report-runs/{run_id}/refresh-data",
        headers=USER_ACTION,
        json={"route": "wind_excel"},
    )
    assert wind_resp.status_code == 409
    assert wind_resp.json()["error"]["code"] == "platform_unavailable"

    # Mac-native DataHub/PIT refresh -> writes immutable snapshot with SHA-256
    pit_resp = client.post(
        f"/api/research/report-runs/{run_id}/refresh-data",
        headers=USER_ACTION,
        json={"route": "datahub_pit"},
    )
    assert pit_resp.status_code == 200, pit_resp.text
    pit_payload = pit_resp.json()
    assert pit_payload["ok"] is True
    assert pit_payload["route"] == "datahub_pit"
    assert len(pit_payload["snapshot_sha256"]) == 64
    assert pit_payload["metrics_count"] >= 6
    assert pit_payload["degraded"] is False
    assert "pit_lake:market_regime_daily" in pit_payload["sources"]
    assert "pit_lake:sw1_industries" in pit_payload["sources"]
    assert "market_cache:indices" in pit_payload["sources"]

    snap_file = (
        phase3_app.manager.catalog.run_path(run_id) / "outputs" / "datahub-refresh-snapshot.json"
    )
    assert snap_file.is_file()
    saved_snap = json.loads(snap_file.read_text(encoding="utf-8"))
    assert saved_snap["metrics_count"] == pit_payload["metrics_count"]

    # Excel upload guidance route
    xl_resp = client.post(
        f"/api/research/report-runs/{run_id}/refresh-data",
        headers=USER_ACTION,
        json={"route": "excel_upload"},
    )
    assert xl_resp.status_code == 200
    assert xl_resp.json()["route"] == "excel_upload"
    assert xl_resp.json()["smart_update_ready"] is False

    # Graceful degradation when WorkDisk / PIT lake is unmounted
    monkeypatch.setattr(pit_lake, "select_root", lambda: phase3_app.tmp_path / "unmounted_workdisk")
    phase3_app.service.market = NS(overview=lambda: {"sections": {}})
    deg_resp = client.post(
        f"/api/research/report-runs/{run_id}/refresh-data",
        headers=USER_ACTION,
        json={"route": "datahub_pit"},
    )
    assert deg_resp.status_code == 200
    assert deg_resp.json()["degraded"] is True
    assert deg_resp.json()["metrics_count"] == 0


def test_deterministic_zero_llm_rules_check_all_5_categories_and_clean_pass(phase3_app):
    client = phase3_app.client

    # Case 1: Trigger all 5 rule categories deterministically
    run_id = _create_run_with_docx(
        phase3_app,
        [
            "2025Q3 宽基 ETF 净流入 12.5万元 [1]，同期海外资金大幅净流入 99.8亿元 [9]。",
            "宏观政策与消费预期边际改善 [2]，保持均衡配置。",
        ],
    )
    # Bind 3 citations from the SAME source -> triggers source_diversity_warning (>80%),
    # citation [1] has value 12.5 亿元 in 2026Q3 -> triggers unit_mismatch & period_mismatch,
    # citation [2] has unrelated numeric/text -> triggers low precision, [9] -> orphan, 99.8 -> fabricated
    with phase3_app.manager.catalog._exclusive():
        row = phase3_app.manager.catalog.data["runs"][run_id]
        row["source_citations"] = [
            {
                "citation_id": "cit_1",
                "filename": "report.docx",
                "object_id": "word/document.xml:p1",
                "target_kind": "paragraph",
                "source_kind": "datahub",
                "source_id": "wind_etf_flow",
                "source_version": "2026Q3",
                "source_label": "Wind ETF 资金流",
                "metric_key": "宽基ETF净流入",
                "captured_value": "12.5亿元",
                "captured_unit": "亿元",
            },
            {
                "citation_id": "cit_2",
                "filename": "report.docx",
                "object_id": "word/document.xml:p2",
                "target_kind": "paragraph",
                "source_kind": "datahub",
                "source_id": "wind_etf_flow",
                "source_version": "2026Q3",
                "source_label": "Wind ETF 资金流",
                "metric_key": "半导体设备出货量",
                "captured_value": "450台",
                "captured_unit": "台",
            },
            {
                "citation_id": "cit_3",
                "filename": "report.docx",
                "object_id": "word/document.xml:p1",
                "target_kind": "paragraph",
                "source_kind": "datahub",
                "source_id": "wind_etf_flow",
                "source_version": "2026Q3",
                "source_label": "Wind ETF 资金流",
                "metric_key": "沪深300估值",
                "captured_value": "12.5倍",
                "captured_unit": "倍",
            },
        ]
        phase3_app.manager.catalog._save()

    # Missing X-Research-User-Action -> 403
    assert (
        client.post(f"/api/research/report-runs/{run_id}/rules-check", json={}).status_code == 403
    )

    resp = client.post(
        f"/api/research/report-runs/{run_id}/rules-check",
        headers=USER_ACTION,
        json={},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    categories = {item["category"] for item in data["issues"]}
    assert "fabricated_number" in categories
    assert "unit_mismatch" in categories
    assert "period_mismatch" in categories
    assert "orphan_or_low_precision_citation" in categories
    assert "source_diversity_warning" in categories
    assert data["blocker_count"] >= 2
    assert data["numeric_consistency_rate"] < 1.0

    # Summary persisted into run quality_gates snapshot
    with phase3_app.manager.catalog._exclusive():
        q_snap = phase3_app.manager.catalog.data["runs"][run_id]["quality_gates"]["rules_check"]
        assert q_snap["issue_count"] == data["issue_count"]
        assert q_snap["blocker_count"] == data["blocker_count"]

    # Case 2: Clean matching report with well-known index names passes with zero issues
    clean_run_id = _create_run_with_docx(
        phase3_app,
        [
            "2026Q3 沪深 300、中证 500、中证 1000、创业板 50、科创 50、上证 50 与纳斯达克 100 宽基 ETF 净流入 12.6亿，符合预期 [1]。",
            "海外标普 500 与申万 31 行业轮动保持均衡。",
        ],
        period="2026-W53",
    )
    with phase3_app.manager.catalog._exclusive():
        row2 = phase3_app.manager.catalog.data["runs"][clean_run_id]
        row2["source_citations"] = [
            {
                "citation_id": "cit_clean_1",
                "filename": "report.docx",
                "object_id": "word/document.xml:p1",
                "target_kind": "paragraph",
                "source_kind": "datahub",
                "source_id": "etf_flow",
                "source_version": "2026Q3",
                "source_label": "宽基 ETF 资金流统计",
                "metric_key": "宽基 ETF 净流入",
                "captured_value": "12.5亿元",
                "captured_unit": "亿元",
            }
        ]
        phase3_app.manager.catalog._save()

    clean_resp = client.post(
        f"/api/research/report-runs/{clean_run_id}/rules-check",
        headers=USER_ACTION,
        json={},
    )
    assert clean_resp.status_code == 200
    clean_data = clean_resp.json()
    assert clean_data["issue_count"] == 0
    assert clean_data["numeric_consistency_rate"] == 1.0
    assert clean_data["citation_coverage"] == 1.0


def test_delivery_channels_dry_run_preview_transport_dispatch_and_selective_retry(phase3_app):
    client = phase3_app.client
    app = phase3_app.app

    # Configure real channels in DeliveryChannelStore (secrets stay inside keyring)
    feishu_ch = phase3_app.delivery_channels.put(
        DeliveryChannelPut(
            name="投研飞书群",
            kind="feishu",
            endpoint="https://open.feishu.cn/open-apis/bot/v2/hook/secret-token-xyz",
            enabled=True,
        )
    )
    wecom_ch = phase3_app.delivery_channels.put(
        DeliveryChannelPut(
            name="策略企微群",
            kind="wecom",
            endpoint="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=super-secret-key",
            enabled=True,
        )
    )

    # 1. GET /report-runs/delivery-channels must NEVER leak secrets/endpoints
    ch_resp = client.get("/api/research/report-runs/delivery-channels")
    assert ch_resp.status_code == 200, ch_resp.text
    ch_text = ch_resp.text
    assert "secret-token-xyz" not in ch_text
    assert "super-secret-key" not in ch_text
    assert "credential_ref" not in ch_text
    ch_items = ch_resp.json()["items"]
    assert len(ch_items) == 2
    assert {c["delivery_channel"] for c in ch_items} == {"feishu", "wecom"}

    # Create unfinalized run & set owner ACL
    run_id = _create_run_with_docx(phase3_app, ["核心结论", "宽基 ETF 资金持续净流入。"])
    with phase3_app.manager.catalog._exclusive():
        row = phase3_app.manager.catalog.data["runs"][run_id]
        wf_id = row["workflow_id"]
    acl_resp = client.put(
        f"/api/research/report-workflows/{wf_id}/access-policy",
        json={"space_type": "team", "owner_id": "owner_a"},
    )
    assert acl_resp.status_code == 200, acl_resp.text

    sent_events: list[tuple[str, dict]] = []
    fail_wecom = {"flag": True}

    async def _fake_transport(channel: dict, event: dict) -> None:
        if channel["id"] == wecom_ch["id"] and fail_wecom["flag"]:
            raise OSError("simulated_wecom_timeout")
        sent_events.append((channel["id"], event))

    app.state.report_delivery_transport = _fake_transport

    targets = [
        {
            "id": "tgt_feishu",
            "label": "飞书内部推送",
            "recipient": "投研群",
            "channel": "feishu",
            "channel_id": feishu_ch["id"],
            "content_profile": "executive_summary",
            "require_finalized": False,
        },
        {
            "id": "tgt_wecom",
            "label": "企微正式客户摘要",
            "recipient": "策略群",
            "channel": "wecom",
            "channel_id": wecom_ch["id"],
            "content_profile": "customer_final_pdf",
            "require_finalized": True,
        },
        {
            "id": "tgt_unconf",
            "label": "未配置钉钉群",
            "recipient": "外部群",
            "channel": "dingtalk",
            "channel_id": "missing-ch-id",
            "content_profile": "report_only",
            "require_finalized": False,
        },
    ]

    # 2. Preview (dry_run) checks finalization, ACL, channel config WITHOUT mutating or sending
    prev = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/preview",
        json={"targets": targets, "principal_id": "owner_a"},
    )
    assert prev.status_code == 200, prev.text
    prev_data = prev.json()
    assert prev_data["dry_run"] is True
    assert prev_data["counts"] == {
        "total": 3,
        "ready": 1,
        "blocked_acl": 0,
        "blocked_unfinalized": 1,
        "channel_unconfigured": 1,
    }
    by_tid = {t["target_id"]: t for t in prev_data["targets"]}
    assert by_tid["tgt_feishu"]["status"] == "ready"
    assert by_tid["tgt_wecom"]["status"] == "blocked_unfinalized"
    assert by_tid["tgt_unconf"]["status"] == "channel_unconfigured"
    assert sent_events == []
    assert client.get(f"/api/research/report-runs/{run_id}/deliveries").json()["executions"] == []

    # Preview via /execute with dry_run=True also does not mutate or send
    prev_acl = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/execute",
        json={"targets": targets[:1], "principal_id": "outsider_bob", "dry_run": True},
    )
    assert prev_acl.status_code == 201
    assert prev_acl.json()["targets"][0]["status"] == "blocked_acl"
    assert sent_events == []

    # 3. Finalize run via editor submit + approve -> execute real transport -> feishu succeeds, wecom fails (partial)
    with phase3_app.manager.catalog._exclusive():
        ed_versions = (
            phase3_app.manager.catalog.data["runs"][run_id].get("editor", {}).get("versions") or {}
        )
        revs = {n: v[-1]["sha"] for n, v in ed_versions.items()}
    sub = client.post(f"/api/research/report-runs/{run_id}/editor/submit", json=revs)
    assert sub.status_code == 200
    assert (
        client.post(
            f"/api/research/report-runs/{run_id}/review",
            json={"decision": "approve", "expected_updated_at": sub.json()["updated"]},
        ).status_code
        == 200
    )

    ex = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/execute",
        json={"targets": targets[:2], "principal_id": "owner_a", "dry_run": False},
    )
    assert ex.status_code == 201, ex.text
    exec_rec = ex.json()["execution"]
    delivery_id = exec_rec["id"]
    assert exec_rec["status"] == "partial"
    res_map = {r["target_id"]: r for r in exec_rec["results"]}
    assert res_map["tgt_feishu"]["status"] == "delivered"
    assert res_map["tgt_feishu"]["transport_dispatched"] is True
    assert res_map["tgt_wecom"]["status"] == "failed"
    assert len(sent_events) == 1
    assert sent_events[0][0] == feishu_ch["id"]

    # 4. Selective retry: fixes wecom, NEVER re-sends feishu!
    fail_wecom["flag"] = False
    retry = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/{delivery_id}/retry-failed",
        json={"principal_id": "owner_a"},
    )
    assert retry.status_code == 200, retry.text
    retry_data = retry.json()
    assert retry_data["retried_target_ids"] == ["tgt_wecom"]
    assert retry_data["skipped_delivered_ids"] == ["tgt_feishu"]
    assert retry_data["execution"]["status"] == "complete"
    assert len(sent_events) == 2
    assert sent_events[1][0] == wecom_ch["id"]


def test_viewpoints_sync_to_logic_finalized_guard_idempotency_and_unmounted_fallback(phase3_app):
    client = phase3_app.client
    run_id = _create_run_with_docx(
        phase3_app,
        [
            "核心结论",
            "预计未来3个月宽基 ETF 资金净流入高于此前4周均值，建议超配沪深300与科创板。",
            "判断煤炭板块短期承压回落，建议低配。",
        ],
    )

    # Missing X-Research-User-Action -> 403
    assert (
        client.post(
            f"/api/research/report-runs/{run_id}/viewpoints/sync-logic", json={}
        ).status_code
        == 403
    )

    # Unfinalized run -> 409 run_not_finalized
    unfin = client.post(
        f"/api/research/report-runs/{run_id}/viewpoints/sync-logic",
        headers=USER_ACTION,
        json={},
    )
    assert unfin.status_code == 409
    assert unfin.json()["error"]["code"] == "run_not_finalized"

    # Finalize run
    with phase3_app.manager.catalog._exclusive():
        phase3_app.manager.catalog.data["runs"][run_id]["finalization_status"] = "finalized"
        phase3_app.manager.catalog._save()

    # Sync with Logic OS mounted -> creates claims with inferred stances
    synced1 = client.post(
        f"/api/research/report-runs/{run_id}/viewpoints/sync-logic",
        headers=USER_ACTION,
        json={},
    )
    assert synced1.status_code == 200, synced1.text
    s1 = synced1.json()
    assert s1["logic_available"] is True
    assert s1["synced_count"] == 2
    assert s1["skipped_count"] == 0
    stances = {item["stance"] for item in s1["items"]}
    assert "bullish" in stances
    assert "bearish" in stances
    assert len(phase3_app.logic_store.list_claims()) == 2

    # Second call is idempotent -> zero duplicate claims created
    synced2 = client.post(
        f"/api/research/report-runs/{run_id}/viewpoints/sync-logic",
        headers=USER_ACTION,
        json={},
    )
    assert synced2.status_code == 200
    s2 = synced2.json()
    assert s2["synced_count"] == 0
    assert s2["skipped_count"] == 2
    assert all(item["already_synced"] for item in s2["items"])
    assert len(phase3_app.logic_store.list_claims()) == 2

    # Graceful fallback when Logic OS is unmounted
    phase3_app.service.logic = None
    unmounted = client.post(
        f"/api/research/report-runs/{run_id}/viewpoints/sync-logic",
        headers=USER_ACTION,
        json={},
    )
    assert unmounted.status_code == 200
    assert unmounted.json()["logic_available"] is False
    assert unmounted.json()["synced_count"] == 0


def test_phase3_modules_have_zero_reserved_log_kwargs_and_zero_forbidden_imports():
    reserved = {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "asctime",
        "format",
    }
    for mod in (periodic_refresh, quality_rules_check, delivery_plans, knowledge_views):
        path = Path(mod.__file__)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("reporting", "research_engine", "data_layer"))
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("reporting", "research_engine", "data_layer"))
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "log"
            ):
                for kw in node.keywords:
                    assert kw.arg not in reserved, f"Reserved LogRecord kwarg {kw.arg} in {path}"


@pytest.mark.asyncio
async def test_r33_3_team_approval_continuity_production_wiring(tmp_path, monkeypatch):
    """R33.3 team approval continuity via real ResearchService handoff_authority and delivery_plans."""
    import hashlib
    import time
    from types import SimpleNamespace

    from starlette.datastructures import Headers

    from app.research_web.report_workflows import collaboration_acl, delivery_plans
    from app.research_web.report_workflows.models import WorkflowError
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    service = ResearchService(
        SimpleNamespace(supports_embedded_execution=False),
        Store(tmp_path / "prod-r33-3"),
        owned=False,
        local_sync=SimpleNamespace(),
    )
    assert service.report_workflows.handoff_authority is service.handoff_authority

    item_key = {
        "team_id": "team-alpha",
        "project_id": "proj-weekly",
        "kind": "report_workflow",
        "object_id": "wf-weekly",
        "version": "1",
    }
    service.production_handoff.register_project(
        team_id="team-alpha",
        project_id="proj-weekly",
        items=[
            {
                **item_key,
                "visibility": "team",
                "author_id": "alice",
                "owner_id": "alice",
                "plan_ids": [],
            }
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

    manager = service.report_workflows
    run_id = "e" * 32
    pdf_bytes = b"%PDF-1.4\nR33.3 content\n"
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()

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
                        "id": "g-bob",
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

    run_out = manager.catalog.root / "runs" / run_id / "outputs"
    run_out.mkdir(parents=True, exist_ok=True)
    (run_out / "weekly.pdf").write_bytes(pdf_bytes)
    monkeypatch.setattr(manager.harness, "verify_external_finalization", lambda _row: True)

    acl_store = collaboration_acl._load_store(manager)
    acl_store["policies"]["wf-weekly"] = {"owner_id": "alice", "space_type": "team"}
    collaboration_acl._save_store(manager, acl_store)
    current_user = {"id": "alice", "role": "admin", "enabled": True}
    service.report_owner_authorizer = lambda: current_user
    req = SimpleNamespace(
        app=SimpleNamespace(state=SimpleNamespace(research=service)),
        headers=Headers({}),
    )

    target_a = delivery_plans.DeliveryTargetSpec(
        id="t-ok",
        label="归档A",
        recipient="team-a",
        channel="personal_library",
        content_profile="customer_final_pdf",
        formats=["pdf"],
        source_license="internal-team-v1",
        expires_at=time.time() + 3600,
    )
    target_b = delivery_plans.DeliveryTargetSpec(
        id="t-fail",
        label="归档B",
        recipient="team-b",
        channel="personal_library",
        content_profile="customer_final_pdf",
        formats=["pdf"],
        source_license="internal-team-v1",
        expires_at=time.time() + 3600,
    )

    team_exec = delivery_plans.execute_run_delivery(
        run_id,
        delivery_plans.ExecuteDeliveryRequest(
            targets=[target_a, target_b],
            fail_target_ids=["t-fail"],
            execution_scope="team",
            approver_id="lead",
            approval_expires_at=time.time() + 3600,
            source_license="internal-team-v1",
            team_id="team-alpha",
            project_id="proj-weekly",
            handoff_revision=accepted["revision"],
        ),
        req,
    )["execution"]
    assert team_exec["execution_scope"] == "team" and team_exec["status"] == "partial"

    personal_exec = delivery_plans.execute_run_delivery(
        run_id,
        delivery_plans.ExecuteDeliveryRequest(
            targets=[target_b],
            fail_target_ids=["t-fail"],
            execution_scope="personal",
            approver_id="lead",
            source_license="internal-team-v1",
        ),
        req,
    )["execution"]
    legacy_exec = delivery_plans.execute_run_delivery(
        run_id,
        delivery_plans.ExecuteDeliveryRequest(targets=[target_b], fail_target_ids=["t-fail"]),
        req,
    )["execution"]

    current_user = {"id": "bob", "role": "admin", "enabled": True}

    with pytest.raises(WorkflowError) as personal_err:
        delivery_plans.retry_failed_delivery_targets(
            run_id, personal_exec["id"], delivery_plans.RetryDeliveryRequest(), req
        )
    assert personal_err.value.code == "delivery_reapproval_required"
    assert "personal_approval_non_transferable" in str(personal_err.value)

    with pytest.raises(WorkflowError) as legacy_err:
        delivery_plans.retry_failed_delivery_targets(
            run_id, legacy_exec["id"], delivery_plans.RetryDeliveryRequest(), req
        )
    assert legacy_err.value.code == "delivery_reapproval_required"
    assert "legacy_approval_missing_scope" in str(legacy_err.value)

    for mutated, expected_reason in (
        (target_b.model_copy(update={"recipient": "external-vip"}), "recipient_changed"),
        (target_b.model_copy(update={"channel": "download_bundle"}), "channel_changed"),
        (target_b.model_copy(update={"source_license": "public-v2"}), "source_license_changed"),
        (target_b.model_copy(update={"expires_at": time.time() + 7200}), "expiry_changed"),
    ):
        with pytest.raises(WorkflowError) as change_err:
            delivery_plans.retry_failed_delivery_targets(
                run_id,
                team_exec["id"],
                delivery_plans.RetryDeliveryRequest(targets_override=[target_a, mutated]),
                req,
            )
        assert change_err.value.code == "delivery_reapproval_required"
        assert expected_reason in str(change_err.value)

    service.production_handoff.revoke_actor("lead")
    with pytest.raises(WorkflowError) as revoke_err:
        delivery_plans.retry_failed_delivery_targets(
            run_id, team_exec["id"], delivery_plans.RetryDeliveryRequest(), req
        )
    assert revoke_err.value.code == "delivery_reapproval_required"
    assert "approver_revoked" in str(revoke_err.value)

    service.production_handoff.grant_permission("lead", ["view", "offer", "approve"], **item_key)
    retried = delivery_plans.retry_failed_delivery_targets(
        run_id, team_exec["id"], delivery_plans.RetryDeliveryRequest(), req
    )
    assert retried["retried_target_ids"] == ["t-fail"]
    assert retried["execution"]["principal"] == "alice"
    assert retried["execution"]["status"] == "registered"
