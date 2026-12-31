"""SSRF-protected outbound webhook notifier and team card formatters.

Provides pure standard-library SSRF defense and provider payload card formatting for
Feishu (飞书), DingTalk (钉钉), WeCom (企业微信), and generic JSON webhooks:
- Strictly allows only ``http://`` and ``https://`` schemes (rejecting ``file://``,
  ``gopher://``, ``ftp://``, ``javascript:``, etc. and credential-bearing URLs).
- Blocks loopback, RFC 1918 private, link-local / cloud metadata (``169.254.169.254``),
  CGNAT/Tailscale (``100.64.0.0/10``), IPv6 loopback (``::1``), IPv6 ULA (``fc00::/7``),
  IPv6 link-local (``fe80::/10``), and IPv4-mapped IPv6 bypasses both on literal hosts
  and on every DNS-resolved IP address immediately before dispatch.
- Disables HTTP redirects so an external server cannot bounce a request to an internal IP.
- Never logs raw webhook URLs or embedded bot tokens.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

from core.observability import get_logger

log = get_logger(__name__)

SUPPORTED_WEBHOOK_PROVIDERS = frozenset({"feishu", "dingtalk", "wecom", "webhook"})
MAX_WEBHOOK_URL_LEN = 1024
DEFAULT_WEBHOOK_TIMEOUT_SECONDS = 5.0
MAX_TITLE_LEN = 160
MAX_SUMMARY_LEN = 1500
MAX_FIELDS = 16

_IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
_IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network
DnsResolver = Callable[[str, int], Sequence[str]]
WebhookSender = Callable[[str, dict[str, Any], float], tuple[bool, str]]

BLOCKED_IPV4_NETWORKS: tuple[ipaddress.IPv4Network, ...] = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
)

BLOCKED_IPV6_NETWORKS: tuple[ipaddress.IPv6Network, ...] = (
    ipaddress.ip_network("::/128"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("100::/64"),
)

BLOCKED_IP_NETWORKS: tuple[_IPNetwork, ...] = (
    *BLOCKED_IPV4_NETWORKS,
    *BLOCKED_IPV6_NETWORKS,
)

BLOCKED_HOSTNAMES: frozenset[str] = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata",
        "metadata.goog",
        "metadata.google.internal",
        "instance-data",
        "instance-data.ec2.internal",
    }
)

BLOCKED_HOST_SUFFIXES: tuple[str, ...] = (
    ".localhost",
    ".local",
    ".localdomain",
    ".internal",
    ".home.arpa",
)

_SEVERITY_TEMPLATES: dict[str, tuple[str, str]] = {
    "info": ("blue", "信息"),
    "success": ("green", "完成"),
    "warning": ("orange", "提醒"),
    "critical": ("red", "告警"),
}


class WebhookSecurityError(ValueError):
    """Structured error raised when an outbound webhook fails SSRF or schema validation."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "webhook_ssrf_blocked",
        status: int = 400,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message

    def to_payload(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message}


def mask_webhook_url(raw: str) -> str:
    """Return a log-safe URL preview with webhook token segments redacted."""
    if not isinstance(raw, str) or not raw.strip():
        return ""
    parsed = urlsplit(raw.strip())
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    if len(path) > 14:
        path = f"{path[:10]}...{path[-4:]}"
    if scheme and host:
        return f"{scheme}://{host}{path}"
    return "<redacted>"


def _clean_text(value: Any, *, max_len: int) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = "".join(ch for ch in value.strip() if ord(ch) >= 32 or ch in {"\n", "\t"})
    return cleaned[:max_len]


def _parse_ip_candidate(host: str) -> _IPAddress | None:
    stripped = host.strip().strip("[]")
    if "%" in stripped:
        stripped = stripped.split("%", 1)[0]
    try:
        return ipaddress.ip_address(stripped)
    except ValueError:
        pass
    # Detect integer/hex/octal obfuscated IPv4 literals (e.g. 2130706433 or 0x7f000001).
    try:
        packed = socket.inet_aton(stripped)
        return ipaddress.IPv4Address(packed)
    except OSError:
        return None


def is_blocked_ip(ip: _IPAddress | str) -> bool:
    """Return True if ``ip`` belongs to any private, loopback, link-local, metadata, or reserved range."""
    addr = ipaddress.ip_address(ip) if isinstance(ip, str) else ip
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return is_blocked_ip(addr.ipv4_mapped)
        if addr.sixtofour is not None and is_blocked_ip(addr.sixtofour):
            return True
        if addr.teredo is not None:
            server_ip, client_ip = addr.teredo
            if is_blocked_ip(server_ip) or is_blocked_ip(client_ip):
                return True
        if any(addr in net for net in BLOCKED_IPV6_NETWORKS):
            return True
    else:
        if any(addr in net for net in BLOCKED_IPV4_NETWORKS):
            return True
    return bool(
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def _default_dns_resolver(hostname: str, port: int) -> list[str]:
    infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr:
            ip_text = str(sockaddr[0])
            if ip_text not in ips:
                ips.append(ip_text)
    return ips


def validate_webhook_url(
    raw_url: str,
    *,
    resolve_dns: bool = True,
    require_https: bool = False,
    resolver: DnsResolver | None = None,
) -> str:
    """Validate an outbound webhook URL against SSRF, scheme, and metadata-IP rules."""
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise WebhookSecurityError(
            "Webhook URL 不能为空",
            code="webhook_invalid_url",
            status=400,
        )
    cleaned = raw_url.strip()
    if len(cleaned) > MAX_WEBHOOK_URL_LEN or any(
        ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned
    ):
        raise WebhookSecurityError(
            "Webhook URL 包含非法字符或超出长度上限",
            code="webhook_invalid_url",
            status=400,
        )

    parsed = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    allowed_schemes = {"https"} if require_https else {"http", "https"}
    if scheme not in allowed_schemes:
        raise WebhookSecurityError(
            f"不支持的 Webhook 协议：{scheme or '(空)'}",
            code="webhook_invalid_scheme",
            status=400,
        )
    if parsed.username is not None or parsed.password is not None:
        raise WebhookSecurityError(
            "Webhook URL 不允许内嵌认证凭据",
            code="webhook_invalid_url",
            status=400,
        )
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise WebhookSecurityError(
            "Webhook URL 缺少有效主机名",
            code="webhook_invalid_url",
            status=400,
        )

    try:
        port = parsed.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise WebhookSecurityError(
            "Webhook URL 端口无效",
            code="webhook_invalid_url",
            status=400,
        ) from exc

    if hostname in BLOCKED_HOSTNAMES or any(
        hostname.endswith(suffix) for suffix in BLOCKED_HOST_SUFFIXES
    ):
        log.warning("webhook_ssrf_hostname_blocked", host=hostname)
        raise WebhookSecurityError(
            "禁止向本地或内部主机发送 Webhook 请求",
            code="webhook_ssrf_blocked",
            status=400,
        )

    literal_ip = _parse_ip_candidate(hostname)
    if literal_ip is not None:
        if is_blocked_ip(literal_ip):
            log.warning("webhook_ssrf_ip_blocked", ip_version=literal_ip.version)
            raise WebhookSecurityError(
                "禁止向私网、回环、链路本地或云元数据 IP 发送 Webhook 请求",
                code="webhook_ssrf_blocked",
                status=400,
            )
        return cleaned

    if resolve_dns:
        resolve_fn = resolver or _default_dns_resolver
        try:
            resolved_ips = list(resolve_fn(hostname, port))
        except (OSError, ValueError) as exc:
            log.warning(
                "webhook_dns_resolution_failed",
                host=hostname,
                error_type=type(exc).__name__,
            )
            raise WebhookSecurityError(
                "Webhook 主机域名解析失败，已拒绝外发",
                code="webhook_dns_failed",
                status=400,
            ) from exc
        if not resolved_ips:
            raise WebhookSecurityError(
                "Webhook 主机未解析到有效公网地址，已拒绝外发",
                code="webhook_dns_failed",
                status=400,
            )
        for ip_text in resolved_ips:
            parsed_ip = _parse_ip_candidate(ip_text)
            if parsed_ip is None or is_blocked_ip(parsed_ip):
                log.warning("webhook_ssrf_resolved_ip_blocked", host=hostname)
                raise WebhookSecurityError(
                    "Webhook 域名解析命中受保护内网/回环/元数据地址，已拦截",
                    code="webhook_ssrf_blocked",
                    status=400,
                )

    return cleaned


def _validate_optional_action_url(action_url: str | None) -> str | None:
    if not isinstance(action_url, str) or not action_url.strip():
        return None
    cleaned = action_url.strip()
    if len(cleaned) > MAX_WEBHOOK_URL_LEN or any(
        ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned
    ):
        raise WebhookSecurityError(
            "卡片跳转链接包含非法字符",
            code="webhook_invalid_action_url",
            status=400,
        )
    parsed = urlsplit(cleaned)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise WebhookSecurityError(
            "卡片跳转链接仅允许 http/https 地址",
            code="webhook_invalid_action_url",
            status=400,
        )
    return cleaned


def format_team_card(
    provider: str,
    *,
    title: str,
    summary: str,
    event_type: str = "team_update",
    actor: str | None = None,
    resource: str | None = None,
    fields: Mapping[str, Any] | None = None,
    action_url: str | None = None,
    severity: str = "info",
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Format a clean notification card payload for Feishu, DingTalk, WeCom, or generic webhook."""
    clean_provider = str(provider or "").strip().lower()
    if clean_provider not in SUPPORTED_WEBHOOK_PROVIDERS:
        raise WebhookSecurityError(
            f"不支持的通知渠道：{provider}",
            code="webhook_invalid_provider",
            status=422,
        )
    clean_title = _clean_text(title, max_len=MAX_TITLE_LEN)
    clean_summary = _clean_text(summary, max_len=MAX_SUMMARY_LEN)
    if not clean_title:
        raise WebhookSecurityError(
            "通知标题不能为空",
            code="webhook_invalid_payload",
            status=422,
        )
    clean_event = _clean_text(event_type, max_len=64) or "team_update"
    clean_actor = _clean_text(actor, max_len=80) or None
    clean_resource = _clean_text(resource, max_len=128) or None
    clean_severity = str(severity or "info").strip().lower()
    template_color, severity_label = _SEVERITY_TEMPLATES.get(clean_severity, ("blue", "信息"))
    ts_str = _clean_text(timestamp, max_len=40) or datetime.now(UTC).isoformat().replace(
        "+00:00", "Z"
    )
    safe_action_url = _validate_optional_action_url(action_url)

    normalized_fields: list[tuple[str, str]] = []
    if isinstance(fields, Mapping):
        for raw_k, raw_v in list(fields.items())[:MAX_FIELDS]:
            k = _clean_text(str(raw_k), max_len=48)
            v = _clean_text(str(raw_v), max_len=240)
            if k and v:
                normalized_fields.append((k, v))

    meta_pairs: list[tuple[str, str]] = []
    if clean_actor:
        meta_pairs.append(("操作人", clean_actor))
    if clean_resource:
        meta_pairs.append(("对象", clean_resource))
    meta_pairs.extend(normalized_fields)

    if clean_provider == "feishu":
        elements: list[dict[str, Any]] = []
        if clean_summary:
            elements.append(
                {
                    "tag": "div",
                    "text": {"tag": "lark_md", "content": clean_summary},
                }
            )
        if meta_pairs:
            elements.append(
                {
                    "tag": "div",
                    "fields": [
                        {
                            "is_short": True,
                            "text": {"tag": "lark_md", "content": f"**{k}**\n{v}"},
                        }
                        for k, v in meta_pairs
                    ],
                }
            )
        if safe_action_url:
            elements.append(
                {
                    "tag": "action",
                    "actions": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "查看详情"},
                            "type": "primary",
                            "url": safe_action_url,
                        }
                    ],
                }
            )
        elements.append(
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": f"Research Workbench · {severity_label} · {clean_event} · {ts_str}",
                    }
                ],
            }
        )
        return {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True},
                "header": {
                    "template": template_color,
                    "title": {"tag": "plain_text", "content": clean_title},
                },
                "elements": elements,
            },
        }

    if clean_provider == "dingtalk":
        lines = [f"### [{severity_label}] {clean_title}"]
        if clean_summary:
            lines.append("")
            lines.append(clean_summary)
        if meta_pairs:
            lines.append("")
            for k, v in meta_pairs:
                lines.append(f"- **{k}**: {v}")
        lines.append("")
        lines.append(f"> Research Workbench · `{clean_event}` · {ts_str}")
        markdown_text = "\n".join(lines)
        if safe_action_url:
            return {
                "msgtype": "actionCard",
                "actionCard": {
                    "title": clean_title,
                    "text": markdown_text,
                    "singleTitle": "查看详情",
                    "singleURL": safe_action_url,
                },
            }
        return {
            "msgtype": "markdown",
            "markdown": {
                "title": clean_title,
                "text": markdown_text,
            },
        }

    if clean_provider == "wecom":
        lines = [f"**[{severity_label}] {clean_title}**"]
        if clean_summary:
            lines.append(clean_summary)
        for k, v in meta_pairs:
            lines.append(f"> {k}：{v}")
        if safe_action_url:
            lines.append(f"[查看详情]({safe_action_url})")
        lines.append(f"> 事件：`{clean_event}` · 时间：{ts_str}")
        return {
            "msgtype": "markdown",
            "markdown": {
                "content": "\n".join(lines),
            },
        }

    payload: dict[str, Any] = {
        "event_type": clean_event,
        "severity": clean_severity,
        "title": clean_title,
        "summary": clean_summary,
        "timestamp": ts_str,
        "fields": dict(normalized_fields),
    }
    if clean_actor:
        payload["actor"] = clean_actor
    if clean_resource:
        payload["resource"] = clean_resource
    if safe_action_url:
        payload["action_url"] = safe_action_url
    return payload


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse all HTTP 3xx redirects to block redirect-based SSRF pivots."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise WebhookSecurityError(
            "Webhook 目标返回重定向，已按防 SSRF 策略拦截",
            code="webhook_redirect_blocked",
            status=400,
        )


class TeamWebhookNotifier:
    """Thread-safe SSRF-guarded outbound webhook dispatcher for team collaboration events."""

    def __init__(
        self,
        *,
        sender: WebhookSender | None = None,
        resolver: DnsResolver | None = None,
        timeout_seconds: float = DEFAULT_WEBHOOK_TIMEOUT_SECONDS,
        require_https: bool = False,
    ) -> None:
        self._lock = threading.RLock()
        self._sender = sender or self._http_post_json
        self._resolver = resolver
        self._timeout_seconds = max(1.0, min(float(timeout_seconds), 15.0))
        self._require_https = bool(require_https)

    def validate_url(self, webhook_url: str, *, resolve_dns: bool = True) -> str:
        return validate_webhook_url(
            webhook_url,
            resolve_dns=resolve_dns,
            require_https=self._require_https,
            resolver=self._resolver,
        )

    @staticmethod
    def _http_post_json(url: str, payload: dict[str, Any], timeout: float) -> tuple[bool, str]:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "User-Agent": "RWB-Team-Webhook/1.0",
            },
            method="POST",
        )
        opener = urllib.request.build_opener(_NoRedirectHandler())
        try:
            with opener.open(req, timeout=timeout) as resp:
                code = int(getattr(resp, "status", 200))
                return 200 <= code < 300, f"http_{code}"
        except WebhookSecurityError:
            raise
        except urllib.error.HTTPError as exc:
            return False, f"http_{exc.code}"
        except (OSError, ValueError) as exc:
            return False, type(exc).__name__

    def dispatch(
        self,
        *,
        webhook_url: str,
        provider: str,
        title: str,
        summary: str,
        event_type: str = "team_update",
        actor: str | None = None,
        resource: str | None = None,
        fields: Mapping[str, Any] | None = None,
        action_url: str | None = None,
        severity: str = "info",
        timestamp: str | None = None,
        dry_run: bool = False,
    ) -> dict[str, Any]:
        """Validate URL against SSRF, build provider card, and dispatch safely."""
        safe_url = self.validate_url(webhook_url, resolve_dns=True)
        card_payload = format_team_card(
            provider,
            title=title,
            summary=summary,
            event_type=event_type,
            actor=actor,
            resource=resource,
            fields=fields,
            action_url=action_url,
            severity=severity,
            timestamp=timestamp,
        )
        masked_target = mask_webhook_url(safe_url)
        if dry_run:
            return {
                "ok": True,
                "sent": False,
                "dry_run": True,
                "provider": provider.strip().lower(),
                "target_hint": masked_target,
                "payload": card_payload,
            }

        with self._lock:
            ok, status_text = self._sender(safe_url, card_payload, self._timeout_seconds)

        if ok:
            log.info(
                "team_webhook_dispatched",
                provider=provider.strip().lower(),
                event_type=event_type,
                status=status_text,
            )
        else:
            log.warning(
                "team_webhook_dispatch_failed",
                provider=provider.strip().lower(),
                event_type=event_type,
                status=status_text,
            )
        return {
            "ok": bool(ok),
            "sent": bool(ok),
            "dry_run": False,
            "provider": provider.strip().lower(),
            "status": str(status_text),
            "target_hint": masked_target,
            "payload": card_payload,
        }


__all__ = [
    "BLOCKED_HOSTNAMES",
    "BLOCKED_HOST_SUFFIXES",
    "BLOCKED_IPV4_NETWORKS",
    "BLOCKED_IPV6_NETWORKS",
    "BLOCKED_IP_NETWORKS",
    "DEFAULT_WEBHOOK_TIMEOUT_SECONDS",
    "SUPPORTED_WEBHOOK_PROVIDERS",
    "TeamWebhookNotifier",
    "WebhookSecurityError",
    "format_team_card",
    "is_blocked_ip",
    "mask_webhook_url",
    "validate_webhook_url",
]
