"""Offline unit & HTTP contract tests for FinGPT M3 cross-module linkages."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.automation.channels import DeliveryChannelStore
from app.research_web.automation.models import DeliveryChannelPut
from app.research_web.automation.transport import DeliveryTransport
from app.research_web.fingpt_harness.events import (
    LEDGER_FILENAME,
    SESSION_FAMILY_EXTERNAL,
    empty_ledger,
)
from app.research_web.fingpt_harness.linkage_routes import create_fingpt_linkage_router
from app.research_web.fingpt_harness.linkages import (
    AUTOMATION_PREFILL_ROUTE,
    AUTOMATION_PREFILL_STORAGE_KEY,
    AUTOMATION_ROUTE,
    REPORT_DRAFT_ROUTE,
    REPORT_DRAFT_STORAGE_KEY,
    SETTINGS_KNOWLEDGE_ROUTE,
    FinGPTLinkageService,
)
from app.research_web.fingpt_harness.orchestrator import FinGPTHarnessOrchestrator
from app.research_web.fingpt_harness.workspace import SessionWorkspace
from app.research_web.report_workflows.models import WorkflowError
from app.research_web.store import Store, StoreError

_ACTION_HEADERS = {"X-Research-User-Action": "?1"}
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


class _MemoryKeyring:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self._items.get((service, account))

    def set_password(self, service: str, account: str, password: str) -> None:
        self._items[(service, account)] = password

    def delete_password(self, service: str, account: str) -> None:
        self._items.pop((service, account), None)


class _FakeKnowledgeClient:
    def __init__(self, bases: list[dict[str, Any]]) -> None:
        self._bases = bases
        self.uploads: list[dict[str, Any]] = []

    async def knowledge_bases(self) -> list[dict[str, Any]]:
        return list(self._bases)

    async def upload(
        self, kb_id: str, filename: str, content: bytes, metadata: dict[str, str]
    ) -> dict[str, Any]:
        # Enforce WeKnoraClient string-only metadata contract
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in metadata.items())
        assert not filename.startswith("/") and ".." not in filename.split("/")
        rec = {
            "id": f"doc-{len(self.uploads) + 1}",
            "kb_id": kb_id,
            "filename": filename,
            "size": len(content),
            "content": content,
            "metadata": dict(metadata),
        }
        self.uploads.append(rec)
        return {"id": rec["id"], "kb_id": kb_id, "title": filename}


class _FakeKnowledgeService:
    def __init__(
        self,
        *,
        enabled: bool = True,
        configured: bool = True,
        client: _FakeKnowledgeClient | None = None,
        sync_kb_id: str | None = "kb-primary",
    ) -> None:
        self._enabled = enabled
        self._configured = configured
        self._client = client
        self._sync_kb_id = sync_kb_id
        self._binding = {
            "origin": "http://127.0.0.1:8080",
            "user_id": "u-admin",
            "workspace_id": "1001",
        }

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self._enabled,
            "configured": self._configured,
            "sync": {"knowledge_base_id": self._sync_kb_id} if self._sync_kb_id else {},
        }

    async def _authorized(self) -> tuple[_FakeKnowledgeClient, dict[str, Any]]:
        if not self._enabled:
            raise StoreError("知识库未启用", "knowledge_backend_disabled", 409)
        if not self._configured or self._client is None:
            raise StoreError("尚未绑定知识库", "knowledge_binding_required", 401)
        return self._client, dict(self._binding)

    async def _still_authorized(self, binding: dict[str, Any]) -> None:
        if binding != self._binding:
            raise StoreError("授权变更", "knowledge_binding_changed", 409)


class _FakeReportWorkflowManager:
    def __init__(self, workflows: dict[str, dict[str, Any]]) -> None:
        self.catalog = SimpleNamespace(data={"workflows": workflows, "runs": {}})
        self.uploads: list[tuple[str, str, bytes]] = []

    def upload_resource(self, workflow_id: str, rel_path: str, raw: bytes) -> dict[str, Any]:
        if workflow_id not in self.catalog.data["workflows"]:
            raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
        assert rel_path.startswith("assets/")
        self.uploads.append((workflow_id, rel_path, raw))
        return {
            "path": rel_path,
            "role": "asset",
            "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }


def _seed_external_session(
    store: Store,
    orchestrator: FinGPTHarnessOrchestrator,
    *,
    title: str = "贵州茅台与腾讯估值对比",
    notes_content: str = "## 核心备忘\n- 持续关注 600519.SH 飞天批价与 00700.HK 视频号变现节奏。",
) -> str:
    row = store.create("fingpt", title)
    now = time.time()
    row.update(
        session_family=SESSION_FAMILY_EXTERNAL,
        execution_engine=SESSION_FAMILY_EXTERNAL,
        fingpt_terminal=True,
        created=True,
        harness_id="builtin-codex",
        harness_name="Codex CLI",
        model="gpt-5.4",
        research_mode="deep",
        harness_mode="deep",
        as_of="2026-12-20",
        status="idle",
        created_at=now,
        updated_at=now,
    )
    store.save()
    sid = row["id"]
    session_root = store.directory(sid)
    control_dir = session_root / ".control"
    control_dir.mkdir(parents=True, exist_ok=True)

    ledger = empty_ledger()
    ledger["turns"] = [
        {
            "turn_id": "turn-1",
            "harness_id": "builtin-codex",
            "harness_name": "Codex CLI",
            "model": "gpt-5.4",
            "mode": "deep",
            "status": "completed",
        }
    ]
    ledger["messages"] = [
        {
            "id": "m1",
            "role": "user",
            "turn_id": "turn-1",
            "text": "请对比 600519.SH 贵州茅台与 00700.HK 腾讯控股的自由现金流质量，并对照 NVDA.US 估值。",
        },
        {
            "id": "m2",
            "role": "assistant",
            "turn_id": "turn-1",
            "text": (
                "# 核心结论\n\n"
                "600519.SH 现金流稳定性领跑消费板块，00700.HK 回购与分红回报率持续提升 [S1]。\n\n"
                "## 风险提示\n\n"
                "关注消费复苏斜率与 NVDA.US 资本开支周期波动。"
            ),
        },
    ]
    ledger["sources"] = [
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": "600519.SH 与 00700.HK 财务现金流对比",
            "provider": "DataHub",
            "dataset_id": "equity.cashflow:600519.SH",
            "as_of": "2026-12-20",
        }
    ]
    (control_dir / LEDGER_FILENAME).write_text(
        json.dumps(ledger, ensure_ascii=False), encoding="utf-8"
    )
    if notes_content:
        orchestrator.notes.save(sid, session_root, content=notes_content, inject_to_context=True)

    ws = SessionWorkspace(sid, session_root)
    (ws.root / "artifacts" / "fcf_compare.png").write_bytes(_TINY_PNG)
    (ws.root / "artifacts" / "notes_raw.txt").write_text("not a chart", encoding="utf-8")
    return sid


def _build_app(
    tmp_path: Path,
    *,
    knowledge: Any = None,
    report_workflows: Any = None,
    service_only: bool = False,
    http_requests: list[httpx.Request] | None = None,
) -> tuple[TestClient, Store, FinGPTHarnessOrchestrator, DeliveryChannelStore, str]:
    store = Store(tmp_path / "rwb")
    keyring = _MemoryKeyring()
    channels = DeliveryChannelStore(store, keyring_backend=keyring)
    orch = FinGPTHarnessOrchestrator(store, service_only=service_only)

    captured = http_requests if http_requests is not None else []

    def _handler(req: httpx.Request) -> httpx.Response:
        captured.append(req)
        return httpx.Response(200, json={"ok": True})

    mock_http = httpx.MockTransport(_handler)
    linkage_service = FinGPTLinkageService(
        transport_factory=lambda ch_store: DeliveryTransport(ch_store, http_transport=mock_http)
    )
    research = SimpleNamespace(
        store=store,
        fingpt_harness=orch,
        knowledge=knowledge,
        automations=SimpleNamespace(channels=channels),
        report_workflows=report_workflows,
        service_only=service_only,
    )
    orch._research_service = research

    app = FastAPI()
    app.state.research = research
    app.include_router(create_fingpt_linkage_router(linkage_service=linkage_service))
    sid = _seed_external_session(store, orch)
    return TestClient(app), store, orch, channels, sid


def test_linkage_targets_and_primary_tenant_guard(tmp_path: Path) -> None:
    kb_client = _FakeKnowledgeClient([{"id": "kb-primary", "name": "投研主库"}])
    knowledge = _FakeKnowledgeService(client=kb_client, sync_kb_id="kb-primary")
    reports = _FakeReportWorkflowManager(
        {
            "wf-weekly": {"name": "宏观策略周报", "status": "enabled"},
            "wf-etf": {"display_name": "ETF 资金流跟踪", "status": "draft"},
        }
    )
    client, _store, _orch, channels, _sid = _build_app(
        tmp_path, knowledge=knowledge, report_workflows=reports
    )
    ch = channels.put(
        DeliveryChannelPut(
            name="投研 Webhook",
            kind="webhook",
            endpoint="https://hooks.example.com/rwb",
            secret="super-secret-signing-token-12345",
            enabled=True,
        )
    )

    resp = client.get("/api/research/fingpt-harness/linkages/targets")
    assert resp.status_code == 200
    body = resp.json()
    assert body["knowledge"] == {
        "enabled": True,
        "configured": True,
        "kb_id": "kb-primary",
        "settings_route": SETTINGS_KNOWLEDGE_ROUTE,
    }
    assert body["automation_route"] == AUTOMATION_ROUTE
    assert len(body["delivery_channels"]) == 1
    assert body["delivery_channels"][0]["id"] == ch["id"]
    assert "credential_ref" not in body["delivery_channels"][0]
    assert "super-secret-signing-token-12345" not in resp.text
    assert [p["id"] for p in body["report_projects"]] == ["wf-etf", "wf-weekly"]

    # Non-primary tenant (service_only=True) -> fail-closed 403 external_harness_forbidden everywhere
    denied_client, _, _, _, denied_sid = _build_app(tmp_path / "tenant", service_only=True)
    for method, url, payload in [
        ("GET", "/api/research/fingpt-harness/linkages/targets", None),
        ("POST", f"/api/research/fingpt-harness/sessions/{denied_sid}/linkages/save-knowledge", {}),
        (
            "POST",
            f"/api/research/fingpt-harness/sessions/{denied_sid}/linkages/send-delivery",
            {"channel_ids": ["ch-1"]},
        ),
        (
            "POST",
            f"/api/research/fingpt-harness/sessions/{denied_sid}/linkages/handoff-report-project",
            {},
        ),
        (
            "POST",
            f"/api/research/fingpt-harness/sessions/{denied_sid}/linkages/automation-prefill",
            {},
        ),
    ]:
        r = (
            denied_client.get(url)
            if method == "GET"
            else denied_client.post(url, json=payload, headers=_ACTION_HEADERS)
        )
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "external_harness_forbidden"


def test_save_to_knowledge_report_and_notes_and_error_guards(tmp_path: Path) -> None:
    kb_client = _FakeKnowledgeClient(
        [
            {"id": "kb-primary", "name": "投研主库"},
            {"id": "kb-notes", "name": "个人笔记库"},
        ]
    )
    knowledge = _FakeKnowledgeService(client=kb_client, sync_kb_id="kb-primary")
    client, _store, _orch, _channels, sid = _build_app(tmp_path, knowledge=knowledge)

    # Missing X-Research-User-Action -> 403 user_action_required
    no_hdr = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/save-knowledge",
        json={"scope": "report"},
    )
    assert no_hdr.status_code == 403
    assert no_hdr.json()["error"]["code"] == "user_action_required"

    # Save report scope
    r_report = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/save-knowledge",
        json={"scope": "report", "turn_id": "turn-1"},
        headers=_ACTION_HEADERS,
    )
    assert r_report.status_code == 200
    data_report = r_report.json()
    assert data_report["ok"] is True
    assert data_report["scope"] == "report"
    assert data_report["kb_id"] == "kb-primary"
    assert data_report["document_id"] == "doc-1"
    assert len(data_report["sha256"]) == 64
    assert data_report["version"] == data_report["sha256"][:12]
    assert kb_client.uploads[0]["metadata"]["source"] == "fingpt_harness"
    assert kb_client.uploads[0]["metadata"]["scope"] == "report"
    assert kb_client.uploads[0]["metadata"]["session_id"] == sid
    assert kb_client.uploads[0]["metadata"]["harness_id"] == "builtin-codex"
    assert kb_client.uploads[0]["metadata"]["source_count"] == "1"
    assert b"S1" in kb_client.uploads[0]["content"]

    # Save personal user_notes scope into explicit authorized kb_id
    r_notes = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/save-knowledge",
        json={"scope": "notes", "kb_id": "kb-notes"},
        headers=_ACTION_HEADERS,
    )
    assert r_notes.status_code == 200
    data_notes = r_notes.json()
    assert data_notes["scope"] == "notes"
    assert data_notes["kb_id"] == "kb-notes"
    assert kb_client.uploads[1]["metadata"]["scope"] == "notes"
    assert "飞天批价" in kb_client.uploads[1]["content"].decode("utf-8")

    # Unauthorized kb_id -> 403 with settings_route
    r_bad_kb = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/save-knowledge",
        json={"scope": "report", "kb_id": "kb-other-tenant"},
        headers=_ACTION_HEADERS,
    )
    assert r_bad_kb.status_code == 403
    assert r_bad_kb.json()["error"]["code"] == "knowledge_library_access_denied"
    assert r_bad_kb.json()["error"]["settings_route"] == SETTINGS_KNOWLEDGE_ROUTE

    # Disabled / unconfigured knowledge backend -> clean 409 / 401 with settings_route
    disabled_client, _, _, _, disabled_sid = _build_app(
        tmp_path / "disabled", knowledge=_FakeKnowledgeService(enabled=False, configured=False)
    )
    r_disabled = disabled_client.post(
        f"/api/research/fingpt-harness/sessions/{disabled_sid}/linkages/save-knowledge",
        json={"scope": "report"},
        headers=_ACTION_HEADERS,
    )
    assert r_disabled.status_code == 409
    assert r_disabled.json()["error"]["code"] == "knowledge_backend_disabled"
    assert r_disabled.json()["error"]["settings_route"] == SETTINGS_KNOWLEDGE_ROUTE


def test_send_delivery_and_zero_secret_leakage(tmp_path: Path) -> None:
    http_requests: list[httpx.Request] = []
    client, _store, _orch, channels, sid = _build_app(tmp_path, http_requests=http_requests)

    secret_token = "whsec_do_not_ever_leak_this_secret_98765"
    ch_ok = channels.put(
        DeliveryChannelPut(
            name="研究群 Webhook",
            kind="webhook",
            endpoint="https://hooks.example.com/research",
            secret=secret_token,
            enabled=True,
        )
    )
    ch_disabled = channels.put(
        DeliveryChannelPut(
            name="停用渠道",
            kind="feishu",
            endpoint="https://open.feishu.cn/open-apis/bot/v2/hook/abc",
            enabled=False,
        )
    )

    # Missing header -> 403
    r_no_hdr = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/send-delivery",
        json={"channel_ids": [ch_ok["id"]]},
    )
    assert r_no_hdr.status_code == 403
    assert r_no_hdr.json()["error"]["code"] == "user_action_required"

    # Successful delivery to enabled channel
    r_ok = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/send-delivery",
        json={
            "channel_ids": [ch_ok["id"]],
            "turn_id": "turn-1",
            "attachment_format": "zip",
        },
        headers=_ACTION_HEADERS,
    )
    assert r_ok.status_code == 200
    body_ok = r_ok.json()
    assert body_ok["ok"] is True
    assert body_ok["results"] == [
        {
            "channel_id": ch_ok["id"],
            "channel_name": "研究群 Webhook",
            "kind": "webhook",
            "status": "sent",
            "error_code": None,
        }
    ]
    assert secret_token not in r_ok.text
    assert len(http_requests) == 1
    assert http_requests[0].headers["X-Research-Signature"].startswith("sha256=")
    outbound_payload = json.loads(http_requests[0].content.decode("utf-8"))
    assert outbound_payload["event_type"] == "fingpt.report.delivered"
    assert outbound_payload["attachment_format"] == "zip"
    assert outbound_payload["session_id"] == sid
    assert any(a["name"] == "fcf_compare.png" for a in outbound_payload["artifacts"])

    # Mixed channels (disabled + missing) -> ok=False with structured per-channel error codes
    r_mix = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/send-delivery",
        json={"channel_ids": [ch_ok["id"], ch_disabled["id"], "delivery-missing"]},
        headers=_ACTION_HEADERS,
    )
    assert r_mix.status_code == 200
    mix = r_mix.json()
    assert mix["ok"] is False
    by_id = {item["channel_id"]: item for item in mix["results"]}
    assert by_id[ch_ok["id"]]["status"] == "sent"
    assert by_id[ch_disabled["id"]]["error_code"] == "delivery_channel_disabled"
    assert by_id["delivery-missing"]["error_code"] == "delivery_channel_not_found"
    assert secret_token not in r_mix.text


def test_handoff_report_project_resource_and_draft_modes(tmp_path: Path) -> None:
    reports = _FakeReportWorkflowManager(
        {"wf-consumer": {"name": "消费龙头周报", "status": "enabled"}}
    )
    client, _store, _orch, _channels, sid = _build_app(tmp_path, report_workflows=reports)

    # Missing header -> 403
    r_no_hdr = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/handoff-report-project",
        json={},
    )
    assert r_no_hdr.status_code == 403
    assert r_no_hdr.json()["error"]["code"] == "user_action_required"

    # Mode 1: no workflow_id -> draft handoff matching ReportsWorkspace.tsx
    r_draft = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/handoff-report-project",
        json={"turn_id": "turn-1"},
        headers=_ACTION_HEADERS,
    )
    assert r_draft.status_code == 200
    draft_res = r_draft.json()
    assert draft_res["ok"] is True
    assert draft_res["mode"] == "draft"
    assert draft_res["storage_key"] == REPORT_DRAFT_STORAGE_KEY
    assert draft_res["target_route"] == REPORT_DRAFT_ROUTE
    draft = draft_res["draft_handoff"]
    assert draft["source"] == "fingpt_harness"
    assert draft["target_id"] == sid
    assert draft["symbol"] == "600519.SH"
    assert "600519.SH" in draft["symbols"]
    assert "核心结论" in draft["sections"]
    assert "风险提示" in draft["sections"]
    assert draft["as_of_date"] == "2026-12-20"

    # Mode 2: workflow_id + attach_workspace_charts -> uploads report .md & workspace PNG only
    r_res = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/handoff-report-project",
        json={
            "workflow_id": "wf-consumer",
            "turn_id": "turn-1",
            "attach_workspace_charts": True,
        },
        headers=_ACTION_HEADERS,
    )
    assert r_res.status_code == 200
    res_body = r_res.json()
    assert res_body["ok"] is True
    assert res_body["mode"] == "resource"
    assert res_body["workflow_id"] == "wf-consumer"
    assert res_body["target_route"] == "#/reports/wf-consumer"
    assert res_body["resource"]["path"].startswith("assets/fingpt-")
    assert len(res_body["attached_charts"]) == 1
    assert res_body["attached_charts"][0]["path"].endswith(".png")
    assert len(reports.uploads) == 2

    # Missing workflow -> 404
    r_missing = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/handoff-report-project",
        json={"workflow_id": "wf-does-not-exist"},
        headers=_ACTION_HEADERS,
    )
    assert r_missing.status_code == 404
    assert r_missing.json()["error"]["code"] == "workflow_not_found"


def test_automation_prefill_is_strictly_read_only_and_openapi_documented(tmp_path: Path) -> None:
    client, store, _orch, _channels, sid = _build_app(tmp_path)
    assert store.data["automations"] == {}

    # Read-only prefill does NOT require X-Research-User-Action and NEVER creates any schedule
    r = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/linkages/automation-prefill",
        json={"turn_id": "turn-1", "schedule_kind": "weekly"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["read_only"] is True
    assert body["created"] is False
    assert body["source_session_id"] == sid
    assert body["storage_key"] == AUTOMATION_PREFILL_STORAGE_KEY
    assert body["target_route"] == AUTOMATION_PREFILL_ROUTE
    assert body["schedule_hint"] == {
        "schedule_kind": "weekly",
        "timezone": "Asia/Shanghai",
        "time": "09:00",
        "weekday": 0,
    }
    assert "600519.SH" in body["symbols"]
    assert "00700.HK" in body["symbols"]
    assert "NVDA.US" in body["symbols"]
    assert "600519.SH" in body["prompt"]
    # Zero side effects: no scheduled automation was created!
    assert store.data["automations"] == {}

    # Verify OpenAPI parameter docs (matching test_api_parameter_docs.py contract)
    schema = client.app.openapi()
    for path_key, path_item in schema["paths"].items():
        for method, operation in path_item.items():
            if method.lower() not in {"get", "post", "put", "patch", "delete"}:
                continue
            for param in operation.get("parameters") or []:
                if param.get("in") in {"path", "query"}:
                    assert str(
                        param.get("description") or ""
                    ).strip(), f"Missing description on {method.upper()} {path_key} param {param.get('name')}"
