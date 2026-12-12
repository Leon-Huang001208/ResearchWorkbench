"""Admin proactive alert notifications (Feishu / WeCom / DingTalk / Webhook).

Dispatches deduplicated, cooldown-bounded operational alerts for:
1. ``ip_ban``: IP auto-ban or login brute-force lockout
2. ``high_frequency``: single-user high-frequency MCP / DataHub anomaly
3. ``capacity_or_runtime``: tenant slot exhaustion or runtime start failure
4. ``quota_or_expiry``: storage quota >= 90% / exceeded or account expiring soon
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from core.observability import get_logger

log = get_logger(__name__)

ALERT_PROVIDERS = frozenset({"feishu", "wecom", "dingtalk", "webhook"})
ALERT_EVENT_TYPES = (
    "ip_ban",
    "high_frequency",
    "capacity_or_runtime",
    "quota_or_expiry",
)
DEFAULT_COOLDOWN_SECONDS = 300
MIN_COOLDOWN_SECONDS = 30
MAX_COOLDOWN_SECONDS = 86400
RECENT_ALERTS_CAP = 30
ALERT_HTTP_TIMEOUT_SECONDS = 5.0


def validate_alert_webhook_url(raw: str | None) -> str:
    if raw is None:
        return ""
    cleaned = raw.strip()
    if not cleaned:
        return ""
    if len(cleaned) > 1024 or any(ord(ch) < 32 or ch.isspace() for ch in cleaned):
        raise ValueError("invalid_webhook_url")
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("invalid_webhook_url")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("invalid_webhook_url")
    return cleaned


def mask_webhook_url(raw: str) -> str:
    if not raw:
        return ""
    parsed = urlsplit(raw)
    host = parsed.hostname or ""
    path = parsed.path or ""
    if len(path) > 16:
        path = f"{path[:12]}…{path[-4:]}"
    return f"{parsed.scheme}://{host}{path}"


def format_provider_payload(
    provider: str,
    *,
    event_type: str,
    title: str,
    detail: str,
    timestamp: float,
) -> dict[str, Any]:
    text = f"[RWB 运维告警] {title}\n{detail}"
    if provider == "feishu":
        return {"msg_type": "text", "content": {"text": text}}
    if provider == "wecom":
        return {"msgtype": "text", "text": {"content": text}}
    if provider == "dingtalk":
        return {"msgtype": "text", "text": {"content": text}}
    return {
        "event": event_type,
        "title": title,
        "text": detail,
        "timestamp": timestamp,
    }


@dataclass
class AdminAlertConfig:
    enabled: bool = False
    provider: str = "feishu"
    webhook_url: str = ""
    cooldown_seconds: int = DEFAULT_COOLDOWN_SECONDS
    events: dict[str, bool] = field(
        default_factory=lambda: {name: True for name in ALERT_EVENT_TYPES}
    )

    def public(self) -> dict[str, Any]:
        return {
            "enabled": bool(self.enabled),
            "provider": self.provider if self.provider in ALERT_PROVIDERS else "feishu",
            "webhook_configured": bool(self.webhook_url),
            "webhook_hint": mask_webhook_url(self.webhook_url),
            "cooldown_seconds": int(self.cooldown_seconds),
            "events": {name: bool(self.events.get(name, True)) for name in ALERT_EVENT_TYPES},
        }


class AdminAlertNotifier:
    """Thread-safe, cooldown-deduplicated admin alert dispatcher with file persistence."""

    def __init__(
        self,
        config_path: Path | None = None,
        *,
        sender: Any = None,
        clock: Any = time.time,
    ) -> None:
        self.config_path = config_path
        self._sender = sender or self._http_post_json
        self._clock = clock
        self._lock = threading.Lock()
        self._config = AdminAlertConfig()
        self._last_sent: dict[tuple[str, str], float] = {}
        self._recent: deque[dict[str, Any]] = deque(maxlen=RECENT_ALERTS_CAP)
        if self.config_path is not None:
            self._load_locked()

    def _load_locked(self) -> None:
        if self.config_path is None or not self.config_path.is_file():
            return
        try:
            raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        provider = str(raw.get("provider") or "feishu").strip().lower()
        if provider not in ALERT_PROVIDERS:
            provider = "feishu"
        try:
            webhook = validate_alert_webhook_url(str(raw.get("webhook_url") or ""))
        except ValueError:
            webhook = ""
        try:
            cooldown = max(
                MIN_COOLDOWN_SECONDS,
                min(
                    int(raw.get("cooldown_seconds", DEFAULT_COOLDOWN_SECONDS)), MAX_COOLDOWN_SECONDS
                ),
            )
        except (TypeError, ValueError):
            cooldown = DEFAULT_COOLDOWN_SECONDS
        raw_events = raw.get("events") if isinstance(raw.get("events"), dict) else {}
        events = {name: bool(raw_events.get(name, True)) for name in ALERT_EVENT_TYPES}
        self._config = AdminAlertConfig(
            enabled=bool(raw.get("enabled", False)),
            provider=provider,
            webhook_url=webhook,
            cooldown_seconds=cooldown,
            events=events,
        )

    def _save_locked(self) -> None:
        if self.config_path is None:
            return
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "enabled": self._config.enabled,
            "provider": self._config.provider,
            "webhook_url": self._config.webhook_url,
            "cooldown_seconds": self._config.cooldown_seconds,
            "events": self._config.events,
        }
        tmp = self.config_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))
        finally:
            os.close(fd)
        os.replace(tmp, self.config_path)

    @staticmethod
    def _http_post_json(url: str, payload: dict[str, Any]) -> tuple[bool, str]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json", "User-Agent": "RWB-Admin-Alerts/1.0"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=ALERT_HTTP_TIMEOUT_SECONDS) as resp:
                code = int(getattr(resp, "status", 200))
                return 200 <= code < 300, f"http_{code}"
        except urllib.error.HTTPError as exc:
            return False, f"http_{exc.code}"
        except (OSError, ValueError) as exc:
            return False, type(exc).__name__

    def get_public_state(self) -> dict[str, Any]:
        with self._lock:
            return {
                "config": self._config.public(),
                "recent_alerts": list(self._recent),
            }

    def update_config(
        self,
        *,
        enabled: bool | None = None,
        provider: str | None = None,
        webhook_url: str | None = None,
        clear_webhook: bool = False,
        cooldown_seconds: int | None = None,
        events: dict[str, bool] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            next_provider = self._config.provider
            if provider is not None:
                clean_p = provider.strip().lower()
                if clean_p not in ALERT_PROVIDERS:
                    raise ValueError("invalid_alert_provider")
                next_provider = clean_p

            next_webhook = self._config.webhook_url
            if clear_webhook:
                next_webhook = ""
            elif webhook_url is not None and webhook_url.strip():
                next_webhook = validate_alert_webhook_url(webhook_url)

            next_cooldown = self._config.cooldown_seconds
            if cooldown_seconds is not None:
                if not MIN_COOLDOWN_SECONDS <= int(cooldown_seconds) <= MAX_COOLDOWN_SECONDS:
                    raise ValueError("invalid_cooldown_seconds")
                next_cooldown = int(cooldown_seconds)

            next_events = dict(self._config.events)
            if isinstance(events, dict):
                for name in ALERT_EVENT_TYPES:
                    if name in events:
                        next_events[name] = bool(events[name])

            next_enabled = self._config.enabled if enabled is None else bool(enabled)
            self._config = AdminAlertConfig(
                enabled=next_enabled,
                provider=next_provider,
                webhook_url=next_webhook,
                cooldown_seconds=next_cooldown,
                events=next_events,
            )
            self._save_locked()
            return self._config.public()

    def notify(
        self,
        event_type: str,
        *,
        dedupe_key: str,
        title: str,
        detail: str,
        force: bool = False,
    ) -> dict[str, Any]:
        now = float(self._clock())
        with self._lock:
            cfg = AdminAlertConfig(
                enabled=self._config.enabled,
                provider=self._config.provider,
                webhook_url=self._config.webhook_url,
                cooldown_seconds=self._config.cooldown_seconds,
                events=dict(self._config.events),
            )
            if not force:
                if not cfg.enabled or not cfg.webhook_url:
                    return {"sent": False, "reason": "disabled"}
                if event_type not in ALERT_EVENT_TYPES or not cfg.events.get(event_type, True):
                    return {"sent": False, "reason": "event_muted"}
                key = (event_type, dedupe_key[:128])
                last = self._last_sent.get(key)
                if last is not None and (now - last) < cfg.cooldown_seconds:
                    return {"sent": False, "reason": "cooldown"}
                self._last_sent[key] = now
            elif not cfg.webhook_url:
                return {"sent": False, "reason": "webhook_not_configured"}

        payload = format_provider_payload(
            cfg.provider,
            event_type=event_type,
            title=title[:120],
            detail=detail[:400],
            timestamp=now,
        )
        ok, status_text = self._sender(cfg.webhook_url, payload)
        record = {
            "at": now,
            "event_type": event_type,
            "provider": cfg.provider,
            "title": title[:120],
            "detail": detail[:240],
            "ok": bool(ok),
            "status": str(status_text),
        }
        with self._lock:
            self._recent.appendleft(record)
        if not ok:
            log.warning("admin_alert_delivery_failed", event_type=event_type, status=status_text)
        return {"sent": bool(ok), "status": status_text, "record": record}

    def send_test(self) -> dict[str, Any]:
        return self.notify(
            "test",
            dedupe_key="manual-test",
            title="管理员告警通道连通性测试",
            detail="这是一条来自 Research Workbench 多用户网关的测试告警，收到即表示推送通道正常。",
            force=True,
        )
