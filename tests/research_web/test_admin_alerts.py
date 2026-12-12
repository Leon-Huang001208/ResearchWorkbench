"""Unit tests for admin proactive alert notifications (R2-D2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.research_web.multiuser.alerts import (
    AdminAlertNotifier,
    format_provider_payload,
    mask_webhook_url,
    validate_alert_webhook_url,
)


def test_webhook_url_validation_and_masking():
    assert (
        validate_alert_webhook_url("https://open.feishu.cn/open-apis/bot/v2/hook/secret1234567890")
        == "https://open.feishu.cn/open-apis/bot/v2/hook/secret1234567890"
    )
    masked = mask_webhook_url("https://open.feishu.cn/open-apis/bot/v2/hook/secret1234567890")
    assert "secret123456" not in masked
    assert masked.startswith("https://open.feishu.cn/")
    for bad in ("ftp://example.com/hook", "javascript:alert(1)", "https://user:pass@example.com/h"):
        with pytest.raises(ValueError):
            validate_alert_webhook_url(bad)


def test_provider_payload_formats():
    for provider in ("feishu", "wecom", "dingtalk", "webhook"):
        payload = format_provider_payload(
            provider,
            event_type="ip_ban",
            title="IP 封禁",
            detail="1.2.3.4 触发暴破保护",
            timestamp=1700000000.0,
        )
        assert isinstance(payload, dict)
        if provider == "feishu":
            assert payload["msg_type"] == "text"
        elif provider in {"wecom", "dingtalk"}:
            assert payload["msgtype"] == "text"
        else:
            assert payload["event"] == "ip_ban"


def test_admin_alert_persistence_cooldown_and_test(tmp_path: Path):
    sent: list[tuple[str, dict]] = []
    now = [1000.0]

    def fake_sender(url: str, payload: dict):
        sent.append((url, payload))
        return True, "http_200"

    cfg_file = tmp_path / "admin_alerts.json"
    notifier = AdminAlertNotifier(cfg_file, sender=fake_sender, clock=lambda: now[0])

    # Disabled by default
    res = notifier.notify("ip_ban", dedupe_key="1.2.3.4", title="Ban", detail="Test")
    assert res["sent"] is False and res["reason"] == "disabled"

    # Update config & persist
    pub = notifier.update_config(
        enabled=True,
        provider="feishu",
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/abc123456789",
        cooldown_seconds=300,
        events={"ip_ban": True, "high_frequency": False},
    )
    assert pub["enabled"] is True and pub["webhook_configured"] is True
    assert "abc12345" not in pub["webhook_hint"]
    assert (cfg_file.stat().st_mode & 0o777) == 0o600

    # First alert sends; duplicate within cooldown is suppressed; after cooldown sends again
    r1 = notifier.notify("ip_ban", dedupe_key="1.2.3.4", title="IP Ban", detail="Brute force")
    assert r1["sent"] is True and len(sent) == 1
    r2 = notifier.notify("ip_ban", dedupe_key="1.2.3.4", title="IP Ban", detail="Again")
    assert r2["sent"] is False and r2["reason"] == "cooldown"
    r_muted = notifier.notify("high_frequency", dedupe_key="u1", title="HF", detail="Muted")
    assert r_muted["sent"] is False and r_muted["reason"] == "event_muted"

    now[0] += 301.0
    r3 = notifier.notify("ip_ban", dedupe_key="1.2.3.4", title="IP Ban", detail="After cooldown")
    assert r3["sent"] is True and len(sent) == 2

    # Reload from disk preserves settings
    reloaded = AdminAlertNotifier(cfg_file, sender=fake_sender, clock=lambda: now[0])
    assert reloaded.get_public_state()["config"]["enabled"] is True
    assert reloaded.send_test()["sent"] is True
