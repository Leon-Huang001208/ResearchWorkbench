from unittest.mock import Mock

import httpx
import pytest

from app.research_web.automation.transport import DeliveryTransport


class Channels:
    def __init__(self, configuration):
        self.value = configuration

    def configuration(self, _channel_id):
        return self.value


@pytest.mark.asyncio
async def test_generic_webhook_is_hmac_signed_and_does_not_follow_redirects():
    captured = {}

    def handler(request):
        captured["request"] = request
        return httpx.Response(204)

    transport = DeliveryTransport(
        Channels(
            {
                "endpoint": "https://notify.example.test/hook",
                "secret": "secret",
            }
        ),
        http_transport=httpx.MockTransport(handler),
        now=lambda: 1_700_000_000,
    )
    event = {"event_id": "event-1", "status": "completed", "summary": "完成"}

    await transport({"id": "channel-1", "kind": "webhook"}, event)

    request = captured["request"]
    assert request.headers["X-Research-Event-Id"] == "event-1"
    assert request.headers["X-Research-Signature"].startswith("sha256=")
    assert request.url == "https://notify.example.test/hook"


@pytest.mark.asyncio
async def test_smtp_uses_starttls_and_never_returns_recipient_data():
    smtp = Mock()
    smtp.send_message.return_value = {}
    smtp.__enter__ = Mock(return_value=smtp)
    smtp.__exit__ = Mock(return_value=False)
    smtp_factory = Mock(return_value=smtp)
    transport = DeliveryTransport(
        Channels(
            {
                "smtp_host": "smtp.example.test",
                "smtp_port": 587,
                "smtp_username": "robot@example.test",
                "sender": "robot@example.test",
                "recipients": ["private@example.test"],
                "secret": "password",
            }
        ),
        smtp_factory=smtp_factory,
    )

    result = await transport(
        {"id": "channel-1", "kind": "smtp"},
        {"event_id": "event-1", "status": "completed", "summary": "完成"},
    )

    assert result is None
    smtp.starttls.assert_called_once()
    smtp.login.assert_called_once_with("robot@example.test", "password")
    smtp.send_message.assert_called_once()


@pytest.mark.asyncio
async def test_feishu_app_fetches_tenant_token_and_sends_direct_message():
    calls = []

    def handler(request):
        calls.append(request)
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(
                200,
                json={"code": 0, "tenant_access_token": "t-feishu-token-001", "expire": 7200},
            )
        if request.url.path.endswith("/im/v1/messages"):
            return httpx.Response(200, json={"code": 0, "data": {"message_id": "om_dm_1"}})
        return httpx.Response(404)

    transport = DeliveryTransport(
        Channels(
            {
                "app_id": "cli_personal_001",
                "secret": "app-secret-001",
                "receive_id": "ou_personal_owner",
                "receive_id_type": "open_id",
            }
        ),
        http_transport=httpx.MockTransport(handler),
    )

    await transport(
        {"id": "channel-feishu-app", "kind": "feishu_app"},
        {"event_id": "evt-feishu-1", "status": "completed", "summary": "周度研报已生成"},
    )

    assert len(calls) == 2
    assert calls[0].url == "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
    assert calls[1].url == "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id"
    assert calls[1].headers["Authorization"] == "Bearer t-feishu-token-001"
    sent = calls[1].content.decode("utf-8")
    assert "ou_personal_owner" in sent
    assert "周度研报已生成" in sent


@pytest.mark.asyncio
async def test_feishu_app_raises_on_nonzero_openapi_code():
    def handler(request):
        if request.url.path.endswith("/tenant_access_token/internal"):
            return httpx.Response(200, json={"code": 10003, "msg": "invalid app_secret"})
        return httpx.Response(404)

    transport = DeliveryTransport(
        Channels(
            {
                "app_id": "cli_personal_001",
                "secret": "wrong-secret",
                "receive_id": "ou_personal_owner",
            }
        ),
        http_transport=httpx.MockTransport(handler),
    )

    with pytest.raises(Exception, match="测试发送失败"):
        await transport(
            {"id": "channel-feishu-app", "kind": "feishu_app"},
            {"event_id": "evt-feishu-2", "status": "test_notification"},
        )
