from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from test_api import isolated_keyring  # noqa: F401

from app.research_web.automation.models import AutomationError
from app.research_web.automation.routes import router
from app.research_web.automation.service import automation_feature_enabled


def test_automation_feature_is_enabled_by_default_and_can_be_disabled(monkeypatch):
    monkeypatch.delenv("RESEARCH_AUTOMATIONS_ENABLED", raising=False)
    assert automation_feature_enabled() is True
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    assert automation_feature_enabled() is False


class FakeAutomations:
    def __init__(self):
        self.calls = []
        self.channels = SimpleNamespace(
            list=lambda: {"items": []},
            put=lambda body: {"id": "delivery-1", "name": body.name},
        )

    def list(self):
        return {"items": []}

    def get(self, automation_id):
        return {"id": automation_id}

    def create(self, body):
        self.calls.append(("create", body.name))
        return {"id": "automation-1", "name": body.name}

    def update(self, automation_id, body):
        return {"id": automation_id, "name": body.name}

    def delete(self, automation_id):
        return {"deleted": True, "id": automation_id}

    def enable(self, automation_id):
        return {"id": automation_id, "enabled": True}

    def disable(self, automation_id):
        return {"id": automation_id, "enabled": False}

    async def run(self, automation_id):
        return {"id": "run-1", "automation_id": automation_id}

    async def retry(self, run_id):
        return {"id": "run-2", "retry_of": run_id}

    def list_runs(self, automation_id=None):
        return {"items": [], "automation_id": automation_id}

    def preview_report_schedule_migrations(self):
        return {"items": []}

    def apply_report_schedule_migrations(self, workflow_ids):
        return {"migrated": workflow_ids}


def client(monkeypatch, enabled="1"):
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", enabled)
    app = FastAPI()
    service = FakeAutomations()
    app.state.research = SimpleNamespace(automations=service)

    @app.exception_handler(AutomationError)
    async def automation_error(_request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    app.include_router(router)
    return TestClient(app), service


def valid_body():
    return {
        "name": "研究任务",
        "target_kind": "skill",
        "target_id": "company-research",
        "target_version": 2,
        "target_sha256": "a" * 64,
        "input_template": "研究公司",
        "workspace_id": "research",
        "output_formats": ["md"],
        "mcp_tools": [],
        "schedule": {
            "kind": "daily",
            "timezone": "Asia/Shanghai",
            "hour": 9,
            "minute": 0,
        },
        "delivery": {"channel_ids": [], "include_attachments": False},
    }


def test_automation_crud_run_retry_and_migration_routes(monkeypatch):
    web, service = client(monkeypatch)
    assert web.post("/api/research/automations", json=valid_body()).status_code == 201
    assert web.get("/api/research/automations").json() == {"items": []}
    assert web.get("/api/research/automations/automation-1").status_code == 200
    assert (
        web.patch("/api/research/automations/automation-1", json={"name": "更新任务"}).json()[
            "name"
        ]
        == "更新任务"
    )
    assert web.post("/api/research/automations/automation-1/enable").json()["enabled"]
    assert web.post("/api/research/automations/automation-1/disable").json()["enabled"] is False
    assert web.post("/api/research/automations/automation-1/run").status_code == 202
    assert web.post("/api/research/automation-runs/run-1/retry").status_code == 202
    assert web.get("/api/research/automation-runs?automation_id=automation-1").status_code == 200
    assert (
        web.post("/api/research/automations/migrations/report-schedules/preview").status_code == 200
    )
    assert web.post(
        "/api/research/automations/migrations/report-schedules/apply",
        json={"workflow_ids": ["report-1"]},
    ).json() == {"migrated": ["report-1"]}
    assert web.delete("/api/research/automations/automation-1").status_code == 200
    assert service.calls == [("create", "研究任务")]


def test_delivery_channel_routes_and_feature_flag(monkeypatch):
    web, _ = client(monkeypatch)
    assert web.get("/api/research/delivery-channels").json() == {"items": []}
    response = web.put(
        "/api/research/delivery-channels",
        json={
            "name": "通知",
            "kind": "webhook",
            "endpoint": "https://example.test/hook",
            "secret": "secret",
        },
    )
    assert response.status_code == 200
    disabled, _ = client(monkeypatch, "0")
    assert disabled.get("/api/research/automations").status_code == 404


def test_hot_periodic_adapter_remains_owned_by_hot_when_legacy_automation_disabled(monkeypatch):
    from app.research_web.hot_service import HotWebError

    web, legacy = client(monkeypatch, "0")
    seen = []

    class HotBridge:
        async def call(self, operation, *args, **kwargs):
            seen.append(operation)
            return {"items": []}

    web.app.state.hot = HotBridge()

    @web.app.exception_handler(HotWebError)
    async def hot_error(_request, exc):
        return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

    identifier = "11111111-1111-4111-8111-111111111111"
    base = "/api/research/automations/hot-brief-plans"
    assert web.get(base).status_code == 200
    assert web.get(f"{base}/{identifier}/runs").status_code == 200
    body = {
        "planId": identifier,
        "requestId": identifier,
        "expectedVersion": 0,
        "reason": "test",
        "config": {
            "name": "Macro",
            "channelId": "macro",
            "enabled": False,
            "firstRunAt": "2026-10-14T08:00:00Z",
            "intervalSeconds": 86400,
            "windowSeconds": 86400,
            "maxEvents": 10,
            "timezone": "Asia/Shanghai",
            "sort": "importance",
        },
    }
    assert web.post(base + "/configure", json=body).status_code == 403
    assert (
        web.post(
            base + "/configure", json=body, headers={"X-Research-User-Action": "?1"}
        ).status_code
        == 200
    )
    assert seen == ["periodic_plans", "periodic_runs", "configure_periodic_plan"]
    assert web.get("/api/research/automations").status_code == 404
    assert legacy.calls == []

    class UnavailableHot:
        async def call(self, *args, **kwargs):
            raise HotWebError("hot_disabled", "Hot is unavailable", 503)

    web.app.state.hot = UnavailableHot()
    failed = web.get(base)
    assert failed.status_code == 503 and failed.json()["error"]["code"] == "hot_disabled"


def test_generic_routes_cannot_create_or_control_research_bots(tmp_path, monkeypatch):
    from app.research_web.automation.service import AutomationService
    from app.research_web.research_bot_models import BotSave
    from app.research_web.research_bots import ResearchBots
    from app.research_web.store import Store

    web, _ = client(monkeypatch)
    research = web.app.state.research
    research.store = Store(tmp_path)
    research.automations = AutomationService(research.store, research=research, scheduler=False)
    bots = ResearchBots(research)
    saved = bots.save(
        BotSave(
            name="研究机器人",
            objective="核对数据",
            model_provider="deepseek-official",
            model_id="deepseek-flash",
        )
    )
    bot_id = saved["id"]
    path = "/api/research/automations"
    assert web.get(path).json() == {"items": []}
    assert web.get(f"{path}/{bot_id}").status_code == 404
    assert web.patch(f"{path}/{bot_id}", json={"name": "通用入口更新"}).status_code == 404
    for action in ("enable", "disable", "run"):
        assert web.post(f"{path}/{bot_id}/{action}").status_code == 404
    assert web.delete(f"{path}/{bot_id}").status_code == 404
    injected = {
        "name": saved["name"],
        "target_kind": "research_task",
        "research_task": saved["research_task"],
        "schedule": saved["schedule"],
    }
    assert web.post(path, json=injected).status_code == 409
    run = research.automations._new_run(
        bot_id, trigger="manual", scheduled_for=None, retry_of=None, status="failed"
    )
    runs_path = "/api/research/automation-runs"
    assert web.get(runs_path).json() == {"items": []}
    assert web.post(f"{runs_path}/{run['id']}/retry").status_code == 404
    assert bots.get(bot_id)["definition_version"] == 1
    assert not bots.get(bot_id)["enabled"]


def _real_automation_client(tmp_path, monkeypatch, *, transport=None, now=None):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from app.research_web.automation.channels import DeliveryChannelStore
    from app.research_web.automation.delivery import DeliveryDispatcher
    from app.research_web.automation.models import AutomationError
    from app.research_web.automation.routes import router as automation_router
    from app.research_web.automation.service import AutomationService
    from app.research_web.automation.transport import DeliveryTransport
    from app.research_web.store import Store

    class MemoryKeyring:
        def __init__(self):
            self.values = {}
            self.fail_delete = False

        def get_password(self, service, account):
            return self.values.get((service, account))

        def set_password(self, service, account, value):
            self.values[(service, account)] = value

        def delete_password(self, service, account):
            if self.fail_delete:
                raise RuntimeError("keyring locked")
            self.values.pop((service, account), None)

    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "1")
    store = Store(tmp_path)
    keyring = MemoryKeyring()
    clock = now or (lambda: 100.0)
    channels = DeliveryChannelStore(store, keyring_backend=keyring, monotonic_clock=clock)
    active_transport = transport or DeliveryTransport(channels)
    automations = AutomationService(
        store,
        channel_store=channels,
        dispatcher=DeliveryDispatcher(transport=active_transport),
        scheduler=False,
    )
    app = FastAPI()
    app.state.research = SimpleNamespace(automations=automations, store=store)

    @app.exception_handler(AutomationError)
    async def automation_error(_request, exc):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    app.include_router(automation_router)
    return TestClient(app), store, channels, keyring


def test_delete_delivery_channel_in_use_idempotency_and_corrupt_keyring(tmp_path, monkeypatch):
    import keyring.errors as keyring_errors

    web, store, channels, keyring = _real_automation_client(tmp_path, monkeypatch)
    created = web.put(
        "/api/research/delivery-channels",
        json={
            "name": "测试渠道",
            "kind": "webhook",
            "endpoint": "https://notify.example.test/hook?token=super-secret-token",
            "secret": "signing-secret-xyz",
        },
    )
    assert created.status_code == 200
    channel_id = created.json()["id"]

    # Absent channel -> 404
    missing = web.delete("/api/research/delivery-channels/delivery-missing")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "delivery_channel_not_found"

    # Invalid Idempotency-Key -> 400
    invalid_key = web.delete(
        f"/api/research/delivery-channels/{channel_id}",
        headers={"Idempotency-Key": "bad"},
    )
    assert invalid_key.status_code == 400
    assert invalid_key.json()["error"]["code"] == "delivery_idempotency_key_invalid"

    # Referenced by automation -> 409 delivery_channel_in_use
    store.data["automations"]["auto-1"] = {
        "id": "auto-1",
        "name": "日报任务",
        "delivery": {"channel_ids": [channel_id], "include_attachments": False},
    }
    in_use = web.delete(f"/api/research/delivery-channels/{channel_id}")
    assert in_use.status_code == 409
    assert in_use.json()["error"]["code"] == "delivery_channel_in_use"
    store.data["automations"].clear()

    # Corrupt keyring JSON + PasswordDeleteError must NOT block delete
    account = channels._account(channel_id)
    keyring.values[("ResearchWorkbench.Delivery", account)] = "{broken-json"

    def raise_missing(_service, _account):
        raise keyring_errors.PasswordDeleteError("missing")

    keyring.delete_password = raise_missing
    deleted = web.delete(
        f"/api/research/delivery-channels/{channel_id}",
        headers={"Idempotency-Key": "delete-channel-key-1"},
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"ok": True, "deleted": True, "channel_id": channel_id}
    assert web.get("/api/research/delivery-channels").json() == {"items": []}

    # Idempotent replay returns cached 200 OK
    replayed = web.delete(
        f"/api/research/delivery-channels/{channel_id}",
        headers={"Idempotency-Key": "delete-channel-key-1"},
    )
    assert replayed.status_code == 200
    assert replayed.json() == {"ok": True, "deleted": True, "channel_id": channel_id}

    # Conflicting channel_id with same Idempotency-Key -> 409
    conflict = web.delete(
        "/api/research/delivery-channels/delivery-other",
        headers={"Idempotency-Key": "delete-channel-key-1"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "delivery_idempotency_conflict"


def test_delete_delivery_channel_rejects_unavailable_keyring_503(tmp_path, monkeypatch):
    web, _store, _channels, keyring = _real_automation_client(tmp_path, monkeypatch)
    created = web.put(
        "/api/research/delivery-channels",
        json={
            "name": "不可删渠道",
            "kind": "feishu",
            "endpoint": "https://open.feishu.cn/open-apis/bot/v2/hook/abc",
        },
    ).json()
    keyring.fail_delete = True
    failed = web.delete(f"/api/research/delivery-channels/{created['id']}")
    assert failed.status_code == 503
    assert failed.json()["error"]["code"] == "delivery_credential_store_unavailable"


def test_delivery_channel_test_action_gate_idempotency_and_rate_limit(tmp_path, monkeypatch):
    import httpx

    from app.research_web.automation.transport import DeliveryTransport

    clock = [100.0]
    sent = []

    def handler(request):
        sent.append((str(request.url), request.content.decode("utf-8"), dict(request.headers)))
        return httpx.Response(200, json={"ok": True})

    web, store, channels, _keyring = _real_automation_client(
        tmp_path, monkeypatch, now=lambda: clock[0]
    )
    web.app.state.research.automations.dispatcher.transport = DeliveryTransport(
        channels,
        http_transport=httpx.MockTransport(handler),
        resolver=lambda _host, _port: ["93.184.216.34"],
        now=lambda: 1_700_000_000,
    )
    created = web.put(
        "/api/research/delivery-channels",
        json={
            "name": "飞书通知",
            "kind": "feishu",
            "endpoint": "https://open.feishu.cn/open-apis/bot/v2/hook/secret-token",
        },
    ).json()
    channel_id = created["id"]

    # Missing X-Research-User-Action -> 403
    denied = web.post(f"/api/research/delivery-channels/{channel_id}/test")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "delivery_channel_test_not_admitted"

    # Invalid Idempotency-Key -> 400
    bad_key = web.post(
        f"/api/research/delivery-channels/{channel_id}/test",
        headers={"X-Research-User-Action": "?1", "Idempotency-Key": "short"},
    )
    assert bad_key.status_code == 400

    # First test send with Idempotency-Key succeeds
    first = web.post(
        f"/api/research/delivery-channels/{channel_id}/test",
        headers={"X-Research-User-Action": "?1", "Idempotency-Key": "test-send-key-1"},
    )
    assert first.status_code == 200
    body = first.json()
    assert body["ok"] is True
    assert body["channel_id"] == channel_id
    assert body["kind"] == "feishu"
    assert body["status"] == "sent"
    assert isinstance(body["latency_ms"], int)
    assert len(sent) == 1
    assert store.data["automation_runs"] == {}

    # Replay with same Idempotency-Key does not trigger a second outbound send
    replay = web.post(
        f"/api/research/delivery-channels/{channel_id}/test",
        headers={"X-Research-User-Action": "?1", "Idempotency-Key": "test-send-key-1"},
    )
    assert replay.status_code == 200
    assert replay.json() == body
    assert len(sent) == 1

    # Conflicting Idempotency-Key on DELETE -> 409
    conflict = web.delete(
        f"/api/research/delivery-channels/{channel_id}",
        headers={"Idempotency-Key": "test-send-key-1"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "delivery_idempotency_conflict"

    # Rate limit: 4 more unique sends (total 5 within 60s) succeed; 6th gets 429
    for idx in range(4):
        clock[0] += 1.0
        ok = web.post(
            f"/api/research/delivery-channels/{channel_id}/test",
            headers={"X-Research-User-Action": "?1", "Idempotency-Key": f"test-rate-key-{idx}"},
        )
        assert ok.status_code == 200
    limited = web.post(
        f"/api/research/delivery-channels/{channel_id}/test",
        headers={"X-Research-User-Action": "?1", "Idempotency-Key": "test-rate-key-limit"},
    )
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "delivery_channel_test_rate_limited"

    # After 60s window slides past, testing is allowed again
    clock[0] += 65.0
    recovered = web.post(
        f"/api/research/delivery-channels/{channel_id}/test",
        headers={"X-Research-User-Action": "?1"},
    )
    assert recovered.status_code == 200


@pytest.mark.parametrize(
    ("endpoint", "resolved_ips"),
    [
        ("http://127.0.0.1/hook", ["127.0.0.1"]),
        ("https://127.0.0.1/hook", ["127.0.0.1"]),
        ("https://[::ffff:127.0.0.1]/hook", ["::ffff:127.0.0.1"]),
        ("https://169.254.169.254/latest/meta-data", ["169.254.169.254"]),
        ("https://10.0.0.5/hook", ["10.0.0.5"]),
        ("https://192.168.1.10/hook", ["192.168.1.10"]),
        ("https://user:pass@notify.example.test/hook", ["93.184.216.34"]),
        ("https://notify.example.test/hook#frag", ["93.184.216.34"]),
        ("https://rebinding.example.test/hook", ["10.0.0.1"]),
        ("https://unresolvable.example.test/hook", []),
    ],
)
def test_delivery_channel_test_blocks_ssrf_and_dns_rebinding(
    tmp_path, monkeypatch, endpoint, resolved_ips
):
    import httpx

    from app.research_web.automation.transport import DeliveryTransport

    called = []
    web, store, channels, _keyring = _real_automation_client(tmp_path, monkeypatch)
    web.app.state.research.automations.dispatcher.transport = DeliveryTransport(
        channels,
        http_transport=httpx.MockTransport(lambda req: called.append(req) or httpx.Response(200)),
        resolver=lambda _host, _port: resolved_ips,
    )
    # Bypass PUT's _safe_endpoint for userinfo/fragment edge cases by seeding channel directly
    store.data["delivery_channels"]["ch-ssrf"] = {
        "id": "ch-ssrf",
        "name": "SSRF",
        "kind": "feishu",
        "enabled": True,
        "configured": True,
    }
    channels.keyring.set_password(
        "ResearchWorkbench.Delivery",
        channels._account("ch-ssrf"),
        f'{{"name":"SSRF","kind":"feishu","endpoint":"{endpoint}"}}',
    )
    response = web.post(
        "/api/research/delivery-channels/ch-ssrf/test",
        headers={"X-Research-User-Action": "?1"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "delivery_channel_unsafe_target"
    assert called == []


def test_delivery_channel_test_sanitizes_transport_errors_and_never_leaks_secrets(
    tmp_path, monkeypatch
):
    import httpx

    from app.research_web.automation.transport import DeliveryTransport

    secret_token = "super-secret-query-token-999"
    signing_secret = "signing-secret-888"
    endpoint = f"https://hooks.example.test/services?token={secret_token}"

    def failing_handler(request):
        raise httpx.ConnectError(f"failed reaching {endpoint}", request=request)

    web, _store, channels, _keyring = _real_automation_client(tmp_path, monkeypatch)
    web.app.state.research.automations.dispatcher.transport = DeliveryTransport(
        channels,
        http_transport=httpx.MockTransport(failing_handler),
        resolver=lambda _host, _port: ["93.184.216.34"],
    )
    created = web.put(
        "/api/research/delivery-channels",
        json={
            "name": "签名Webhook",
            "kind": "webhook",
            "endpoint": endpoint,
            "secret": signing_secret,
        },
    ).json()
    response = web.post(
        f"/api/research/delivery-channels/{created['id']}/test",
        headers={"X-Research-User-Action": "?1"},
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "delivery_channel_test_failed"
    assert secret_token not in response.text
    assert signing_secret not in response.text
    assert "hooks.example.test" not in response.text


def test_delivery_transport_pins_resolved_ip_for_https_and_rejects_private_smtp(
    tmp_path, monkeypatch
):
    import socket as stdlib_socket

    from app.research_web.automation import transport as transport_mod
    from app.research_web.automation.models import AutomationError
    from app.research_web.automation.transport import DeliveryTransport, validate_smtp_target
    from app.research_web.store import Store

    # Verify SMTP SSRF rejection
    with pytest.raises(AutomationError, match="不安全"):
        validate_smtp_target("127.0.0.1", 587)
    with pytest.raises(AutomationError, match="不安全"):
        validate_smtp_target("smtp.internal.test", 587, resolver=lambda _h, _p: ["10.20.30.40"])

    # Verify HTTPS IP pinning connects directly to the pinned IP without re-resolving
    pinned_connections = []

    class FakeSock:
        def close(self):
            pass

    class FakeSSLContext:
        def wrap_socket(self, raw, server_hostname=None):
            pinned_connections.append(("tls", server_hostname))
            return raw

    class FakeConn(transport_mod._PinnedHTTPSConnection):
        def connect(self):
            pinned_connections.append(("tcp", self._pinned_ip, self.port))
            self.sock = FakeSSLContext().wrap_socket(FakeSock(), server_hostname=self.host)

        def request(self, method, url, body=None, headers=None):
            if self.sock is None:
                self.connect()
            pinned_connections.append(("req", method, url))

        def getresponse(self):
            return SimpleNamespace(
                status=204,
                read=lambda _limit: b"",
                getheaders=lambda: [("content-type", "application/json")],
            )

        def close(self):
            pass

    monkeypatch.setattr(transport_mod, "_PinnedHTTPSConnection", FakeConn)
    monkeypatch.setattr(
        stdlib_socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("unexpected second DNS")),
    )

    store = Store(tmp_path)
    from app.research_web.automation.channels import DeliveryChannelStore

    class MemKeyring:
        def __init__(self):
            self.v = {}

        def get_password(self, s, a):
            return self.v.get((s, a))

        def set_password(self, s, a, val):
            self.v[(s, a)] = val

        def delete_password(self, s, a):
            self.v.pop((s, a), None)

    ch = DeliveryChannelStore(store, keyring_backend=MemKeyring())
    transport = DeliveryTransport(ch, resolver=lambda _h, _p: ["93.184.216.34"])
    import asyncio

    asyncio.run(
        transport._webhook(
            "feishu",
            {"endpoint": "https://open.feishu.cn/open-apis/bot/v2/hook/abc"},
            {"event_id": "evt-1", "status": "test_notification", "summary": "ok"},
        )
    )
    assert pinned_connections == [
        ("tcp", "93.184.216.34", 443),
        ("tls", "open.feishu.cn"),
        ("req", "POST", "/open-apis/bot/v2/hook/abc"),
    ]


def test_delivery_channel_routes_blocked_in_tenant_mode(tmp_path, monkeypatch):
    from test_api import NativeFixture

    from app.research_web.main import create_app
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    key_file = tmp_path / "gw.key"
    key_file.write_text("k" * 32, encoding="ascii")
    key_file.chmod(0o600)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    service = ResearchService(NativeFixture(), Store(tmp_path))
    with TestClient(create_app(service)) as web:
        # Missing gateway key is still rejected fail-closed.
        assert web.delete("/api/research/delivery-channels/ch-1").status_code == 403
        headers = {"X-RWB-Tenant-Gateway-Key": "k" * 32, "X-Research-User-Action": "?1"}
        # Authenticated tenant owns isolated delivery channels (missing channel -> 404, not 403),
        # while host automations remain blocked in tenant mode.
        assert (
            web.delete("/api/research/delivery-channels/ch-1", headers=headers).status_code == 404
        )
        assert (
            web.post("/api/research/delivery-channels/ch-1/test", headers=headers).status_code
            == 404
        )
        assert web.get("/api/research/automations", headers=headers).status_code == 403


def test_delivery_channel_test_does_not_leak_url_or_query_token_in_httpx_info_logs(
    tmp_path, monkeypatch, caplog
):
    import logging

    import httpx

    from app.research_web.automation.transport import DeliveryTransport

    secret_token = "SUPER_SECRET_XYZ"
    signing_secret = "SIGNING_SECRET_XYZ"
    webhook_url = f"https://public.example.com/hook?token={secret_token}"
    captured_records: list[str] = []

    class RecordingHandler(logging.Handler):
        def emit(self, record):
            captured_records.append(self.format(record))

    monkeypatch.setenv("LOG_LEVEL", "INFO")
    httpx_logger = logging.getLogger("httpx")
    root_logger = logging.getLogger()
    handler = RecordingHandler()
    handler.setLevel(logging.INFO)
    httpx_logger.addHandler(handler)
    root_logger.addHandler(handler)
    old_httpx_level = httpx_logger.level
    old_root_level = root_logger.level
    httpx_logger.setLevel(logging.INFO)
    root_logger.setLevel(logging.INFO)

    try:
        responses = iter([httpx.Response(200, json={"ok": True}), httpx.Response(302)])
        web, _store, channels, _keyring = _real_automation_client(tmp_path, monkeypatch)
        web.app.state.research.automations.dispatcher.transport = DeliveryTransport(
            channels,
            http_transport=httpx.MockTransport(lambda _req: next(responses)),
            resolver=lambda _host, _port: ["93.184.216.34"],
        )
        created = web.put(
            "/api/research/delivery-channels",
            json={
                "name": "外发告警",
                "kind": "webhook",
                "endpoint": webhook_url,
                "secret": signing_secret,
            },
        ).json()

        with caplog.at_level(logging.INFO):
            ok_resp = web.post(
                f"/api/research/delivery-channels/{created['id']}/test",
                headers={"X-Research-User-Action": "?1"},
            )
            redirect_resp = web.post(
                f"/api/research/delivery-channels/{created['id']}/test",
                headers={"X-Research-User-Action": "?1"},
            )

        assert ok_resp.status_code == 200
        assert redirect_resp.status_code == 502
        assert redirect_resp.json()["error"]["code"] == "delivery_channel_test_failed"

        all_log_text = "\n".join(
            [caplog.text, *(r.getMessage() for r in caplog.records), *captured_records]
        )
        for text in (ok_resp.text, redirect_resp.text, all_log_text):
            assert secret_token not in text
            assert signing_secret not in text
            assert webhook_url not in text
            assert "public.example.com" not in text
    finally:
        httpx_logger.removeHandler(handler)
        root_logger.removeHandler(handler)
        httpx_logger.setLevel(old_httpx_level)
        root_logger.setLevel(old_root_level)


def _announcement(**changes):
    from app.research_web.automation.events import BusinessEvent

    return BusinessEvent(
        **dict(
            {
                "kind": "announcement",
                "source": "exchange",
                "object_id": "notice-1",
                "revision": "v1",
                "subscribers": ["archive", "analysis", "notify"],
            },
            **changes,
        )
    )


def test_event_retry_is_scoped_and_persistent(tmp_path, monkeypatch):
    from app.research_web.automation.events import EventJournal
    from app.research_web.store import Store

    web, store, *_ = _real_automation_client(tmp_path, monkeypatch)
    journal = EventJournal(store)
    event_id = journal.publish(_announcement())["event"]["id"]
    for name in ("archive", "analysis", "notify"):
        journal.transition(event_id, name, "claim", 0)
        journal.transition(event_id, name, "fail" if name == "notify" else "succeed", 1)
    path = "/api/research/automations/events"
    retry = f"{path}/{event_id}/notify/retry"
    headers = {"X-Research-User-Action": "?1"}
    assert web.post(retry, json={"attempt": 1}).status_code == 403
    assert web.post(retry, json={"attempt": 1}, headers=headers).status_code == 202
    assert web.post(retry, json={"attempt": 1}, headers=headers).status_code == 409
    journal.transition(event_id, "notify", "claim", 1)
    with pytest.raises(AutomationError, match="状态已改变"):
        journal.transition(event_id, "notify", "fail", 1)
    journal.transition(event_id, "notify", "succeed", 2)
    restored = EventJournal(Store(tmp_path))
    assert restored.publish(_announcement())["duplicate"]
    items = web.get(path).json()["items"]
    assert restored.list(0, 10)["items"] == items
    subscriptions = items[0]["subscriptions"]
    assert {key: value["attempt"] for key, value in subscriptions.items()} == {
        "archive": 1,
        "analysis": 1,
        "notify": 2,
    }
    assert all(item["status"] == "succeeded" for item in subscriptions.values())
    assert web.post(retry, json={"attempt": 2}, headers=headers).status_code == 409
    assert web.get(path + "?limit=0").status_code == 422
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    assert web.get(path).status_code == 404
    assert web.post(retry, json={"attempt": 2}, headers=headers).status_code == 404


def test_event_revision_cycle_and_pagination(tmp_path, monkeypatch):
    from app.research_web.automation.events import EventJournal

    web, store, *_ = _real_automation_client(tmp_path, monkeypatch)
    journal = EventJournal(store)
    root = journal.publish(_announcement())["event"]
    assert not journal.publish(_announcement(revision="v2"))["duplicate"]
    parent = root
    for rule, revision in [("a", "v3"), ("b", "v4"), ("a", "v1")]:
        event = _announcement(parent_id=parent["id"], rule_id=rule, revision=revision)
        parent = journal.publish(event)["event"]
    assert parent["rules"] == ["a", "b", "a"]
    assert parent["blocked"] == "rule_cycle" and not parent["subscriptions"]
    assert journal.publish(event)["duplicate"]
    assert journal.publish(_announcement())["event"] == root
    with pytest.raises(AutomationError, match="父事件已拦截"):
        journal.publish(_announcement(parent_id=parent["id"], rule_id="c"))
    assert web.get("/api/research/automations/events?offset=4&limit=1").json() == {
        "items": [root],
        "total": 5,
    }


def test_event_atomic_claim_and_save_rollback(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from app.research_web.automation.events import EventJournal
    from app.research_web.store import Store, StoreError

    store = Store(tmp_path)
    journal = EventJournal(store)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(journal.publish, [_announcement(), _announcement()]))
        assert sorted(result["duplicate"] for result in results) == [False, True]
        event_id = results[0]["event"]["id"]
        claims = [pool.submit(journal.transition, event_id, "notify", "claim", 0) for _ in range(2)]
        assert sum(isinstance(f.exception(), AutomationError) for f in claims) == 1

    def fail():
        raise StoreError("写入失败")

    monkeypatch.setattr(store, "save", fail)
    with pytest.raises(StoreError, match="写入失败"):
        journal.transition(event_id, "notify", "fail", 1)
    assert journal.list(0, 1) == EventJournal(Store(tmp_path)).list(0, 1)
    assert journal.list(0, 1)["items"][0]["subscriptions"]["notify"]["status"] == "running"
