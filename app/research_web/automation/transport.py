"""Bounded Automation delivery transports without response-body disclosure."""

from __future__ import annotations

import asyncio
import http.client
import ipaddress
import json
import logging
import smtplib
import socket
import ssl
import time
from contextvars import ContextVar
from email.message import EmailMessage
from typing import Any
from urllib.parse import urlsplit

import httpx

from .delivery import BeforeSendError, signed_webhook
from .models import AutomationError

OUTBOUND_TIMEOUT_SECONDS = 10.0
MAX_RESPONSE_BYTES = 65_536
_DELIVERY_SUPPRESS_HTTP_CLIENT_LOGS: ContextVar[bool] = ContextVar(
    "delivery_suppress_http_client_logs", default=False
)
_HTTP_CLIENT_LOGGERS = (
    "httpx",
    "httpx._client",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
)


class _DeliveryHTTPClientLogFilter(logging.Filter):
    """Suppress httpx/httpcore URL logs during DeliveryTransport outbound sends."""

    def filter(self, record: logging.LogRecord) -> bool:
        return not _DELIVERY_SUPPRESS_HTTP_CLIENT_LOGS.get()


_DELIVERY_HTTP_CLIENT_LOG_FILTER = _DeliveryHTTPClientLogFilter()


def _ensure_http_client_log_filter() -> None:
    names = set(_HTTP_CLIENT_LOGGERS)
    for name in list(logging.Logger.manager.loggerDict):
        if name in {"httpx", "httpcore"} or name.startswith(("httpx.", "httpcore.")):
            names.add(name)
    for name in names:
        target = logging.getLogger(name)
        if not any(isinstance(item, _DeliveryHTTPClientLogFilter) for item in target.filters):
            target.addFilter(_DELIVERY_HTTP_CLIENT_LOG_FILTER)


_ensure_http_client_log_filter()


def _is_public_ip(addr: str) -> bool:
    if not isinstance(addr, str) or not addr or "%" in addr:
        return False
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    candidates: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = [ip]
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            candidates.append(ip.ipv4_mapped)
        if ip.sixtofour is not None:
            candidates.append(ip.sixtofour)
        if ip.teredo is not None:
            candidates.extend(ip.teredo)
    return all(
        item.is_global
        and not item.is_private
        and not item.is_loopback
        and not item.is_link_local
        and not item.is_multicast
        and not item.is_reserved
        and not item.is_unspecified
        for item in candidates
    )


def _default_resolve(host: str, port: int) -> list[str]:
    rows = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(row[4][0]) for row in rows if row[4]))


def _resolve_public_ip(host: str, port: int, resolver) -> str:
    resolve_fn = _default_resolve if resolver is None else resolver
    try:
        raw_addresses = list(resolve_fn(host, port))
    except (OSError, TypeError, ValueError) as exc:
        raise AutomationError(
            "交付目标地址不可解析", "delivery_channel_unsafe_target", 422
        ) from exc
    addresses = [str(item) for item in raw_addresses if item]
    if not addresses or any(not _is_public_ip(addr) for addr in addresses):
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422)
    ordered = sorted(addresses, key=lambda addr: ipaddress.ip_address(addr).version)
    return ordered[0]


def validate_outbound_url(
    endpoint: str, *, resolver=None, skip_dns: bool = False
) -> tuple[str, int, str | None]:
    if (
        not isinstance(endpoint, str)
        or not 1 <= len(endpoint) <= 2048
        or any(ord(ch) < 33 or ord(ch) == 127 for ch in endpoint)
    ):
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422)
    try:
        parsed = urlsplit(endpoint)
        port = parsed.port
    except ValueError as exc:
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422) from exc
    hostname = parsed.hostname
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or bool(parsed.fragment)
        or not hostname
        or "%" in hostname
        or "*" in hostname
        or hostname.startswith(".")
    ):
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422)
    target_port = 443 if port is None else port
    if not 1 <= target_port <= 65535:
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422)
    try:
        ascii_host = hostname.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422) from exc
    try:
        literal = ipaddress.ip_address(ascii_host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _is_public_ip(str(literal)):
            raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422)
        return ascii_host, target_port, str(literal)
    if skip_dns:
        return ascii_host, target_port, None
    pinned_ip = _resolve_public_ip(ascii_host, target_port, resolver)
    return ascii_host, target_port, pinned_ip


def validate_smtp_target(
    smtp_host: str, smtp_port: int, *, resolver=None, skip_dns: bool = False
) -> tuple[str, int, str | None]:
    if (
        not isinstance(smtp_host, str)
        or not 1 <= len(smtp_host) <= 253
        or any(ord(ch) < 33 or ord(ch) == 127 for ch in smtp_host)
        or "/" in smtp_host
        or "@" in smtp_host
        or "%" in smtp_host
        or "*" in smtp_host
        or smtp_host.startswith(".")
        or type(smtp_port) is not int
        or not 1 <= smtp_port <= 65535
    ):
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422)
    raw_host = (
        smtp_host[1:-1] if smtp_host.startswith("[") and smtp_host.endswith("]") else smtp_host
    )
    try:
        ascii_host = raw_host.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422) from exc
    try:
        literal = ipaddress.ip_address(ascii_host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _is_public_ip(str(literal)):
            raise AutomationError("交付目标地址不安全", "delivery_channel_unsafe_target", 422)
        return ascii_host, smtp_port, str(literal)
    if skip_dns:
        return ascii_host, smtp_port, None
    pinned_ip = _resolve_public_ip(ascii_host, smtp_port, resolver)
    return ascii_host, smtp_port, pinned_ip


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, pinned_ip: str, port: int, timeout: float) -> None:
        super().__init__(host, port=port, timeout=timeout, context=ssl.create_default_context())
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        raw = socket.create_connection((self._pinned_ip, self.port), self.timeout)
        try:
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except Exception:
            raw.close()
            raise


class PinnedHTTPSTransport(httpx.AsyncBaseTransport):
    """Connect strictly to the DNS-validated IP while keeping TLS SNI on the hostname."""

    def __init__(
        self,
        ascii_host: str,
        pinned_ip: str,
        port: int,
        *,
        timeout: float = OUTBOUND_TIMEOUT_SECONDS,
    ) -> None:
        self.ascii_host = ascii_host
        self.pinned_ip = pinned_ip
        self.port = port
        self.timeout = min(float(timeout), OUTBOUND_TIMEOUT_SECONDS)

    def _send_sync(self, request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode("ascii") or "/"
        headers = {k: v for k, v in request.headers.items() if k.lower() != "host"}
        conn = _PinnedHTTPSConnection(self.ascii_host, self.pinned_ip, self.port, self.timeout)
        try:
            try:
                conn.connect()
            except (OSError, http.client.HTTPException) as exc:
                raise BeforeSendError("outbound_connect_failed") from exc
            check = request.extensions.get("automation_before_business")
            if check is not None:
                check()
            conn.request(request.method, path, body=request.content, headers=headers)
            response = conn.getresponse()
            body = response.read(MAX_RESPONSE_BYTES + 1)[:MAX_RESPONSE_BYTES]
            return httpx.Response(
                status_code=response.status,
                headers=list(response.getheaders()),
                content=body,
            )
        except TimeoutError as exc:
            raise httpx.TimeoutException("outbound_transport_timeout", request=request) from exc
        except (OSError, ssl.SSLError, http.client.HTTPException) as exc:
            raise httpx.ReadError("outbound_transport_failed", request=request) from exc
        finally:
            conn.close()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await asyncio.to_thread(self._send_sync, request)


class _PinnedSMTP(smtplib.SMTP):
    def __init__(self, pinned_ip: str, host: str, port: int, *, timeout: float) -> None:
        self._pinned_ip = pinned_ip
        super().__init__(host, port, timeout=timeout)

    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        return socket.create_connection((self._pinned_ip, port), timeout, self.source_address)


class DeliveryTransport:
    """Resolve secret channel configuration only at the outbound boundary."""

    def __init__(
        self,
        channels,
        *,
        http_transport: httpx.AsyncBaseTransport | None = None,
        smtp_factory=smtplib.SMTP,
        resolver=None,
        now=time.time,
    ) -> None:
        self.channels = channels
        self.http_transport = http_transport
        self.smtp_factory = smtp_factory
        self.resolver = resolver
        self.now = now
        _ensure_http_client_log_filter()

    async def __call__(self, channel: dict, event: dict) -> None:
        await self.deliver_guarded(channel, event, None)

    async def deliver_guarded(self, channel: dict, event: dict, before_business) -> None:
        read = getattr(self.channels, "configuration_for", None)
        configuration = read(channel) if read else self.channels.configuration(channel["id"])
        loop = asyncio.get_running_loop()
        owner = asyncio.current_task()

        def authorize():
            if owner is not None and (owner.done() or owner.cancelling()):
                raise asyncio.CancelledError
            if before_business is not None:
                before_business()
            elif hasattr(self.channels, "get"):
                current = self.channels.get(channel["id"])
                if current.get("configuration_revision") != channel.get("configuration_revision"):
                    raise AutomationError("交付目标版本已变更", "delivery_target_changed", 409)

        async def authorize_on_loop():
            authorize()

        def check_in_worker():
            future = asyncio.run_coroutine_threadsafe(authorize_on_loop(), loop)
            try:
                future.result(timeout=OUTBOUND_TIMEOUT_SECONDS)
            finally:
                future.cancel()

        if channel["kind"] == "smtp":
            await asyncio.to_thread(self._smtp, configuration, event, check_in_worker)
            return

        def business_extensions(transport):
            # Only pinned HTTPS runs request() in a worker. The token POST has no guard.
            if isinstance(transport, PinnedHTTPSTransport):
                return {"automation_before_business": check_in_worker}
            authorize()
            return {}

        if channel["kind"] == "feishu_app":
            await self._feishu_app(configuration, event, business_extensions)
            return
        await self._webhook(channel["kind"], configuration, event, business_extensions)

    @staticmethod
    def _message(event: dict) -> str:
        values = [f"研究任务状态：{event.get('status') or 'unknown'}"]
        if event.get("summary"):
            values.append(str(event["summary"]))
        if event.get("session_url"):
            values.append(str(event["session_url"]))
        return "\n\n".join(values)

    async def _webhook(
        self, kind: str, configuration: dict, event: dict, business_extensions=None
    ) -> None:
        endpoint = configuration.get("endpoint")
        if not endpoint:
            raise AutomationError("交付地址未配置", "delivery_channel_unconfigured", 409)
        ascii_host, target_port, pinned_ip = validate_outbound_url(
            endpoint,
            resolver=self.resolver,
            skip_dns=(self.http_transport is not None and self.resolver is None),
        )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if kind == "webhook":
            secret = configuration.get("secret")
            if not secret:
                raise AutomationError(
                    "Webhook 签名秘密未配置", "delivery_channel_unconfigured", 409
                )
            signed = signed_webhook(event, event["event_id"], int(self.now()), secret)
            body = signed["body"]
            headers = signed["headers"]
        else:
            message = self._message(event)
            payloads: dict[str, dict[str, Any]] = {
                "feishu": {"msg_type": "text", "content": {"text": message}},
                "wecom": {"msgtype": "text", "text": {"content": message}},
                "dingtalk": {"msgtype": "text", "text": {"content": message}},
            }
            try:
                payload = payloads[kind]
            except KeyError as exc:
                raise AutomationError("未知交付渠道", "delivery_kind_invalid", 422) from exc
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        transport: httpx.AsyncBaseTransport
        if self.http_transport is not None:
            transport = self.http_transport
        else:
            assert pinned_ip is not None
            transport = PinnedHTTPSTransport(
                ascii_host, pinned_ip, target_port, timeout=OUTBOUND_TIMEOUT_SECONDS
            )
        _ensure_http_client_log_filter()
        token = _DELIVERY_SUPPRESS_HTTP_CLIENT_LOGS.set(True)
        try:
            async with httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(OUTBOUND_TIMEOUT_SECONDS, connect=5.0),
            ) as client:
                response = await client.post(
                    endpoint,
                    content=body.encode("utf-8"),
                    headers=headers,
                    extensions=business_extensions(transport) if business_extensions else {},
                )
        finally:
            _DELIVERY_SUPPRESS_HTTP_CLIENT_LOGS.reset(token)
        if response.status_code >= 300:
            raise AutomationError("投递渠道测试发送失败", "delivery_channel_test_failed", 502)

    async def _feishu_app(self, configuration: dict, event: dict, business_extensions) -> None:
        app_id = str(configuration.get("app_id") or "").strip()
        app_secret = str(configuration.get("secret") or "").strip()
        receive_id = str(configuration.get("receive_id") or "").strip()
        receive_id_type = str(configuration.get("receive_id_type") or "open_id").strip()
        if not app_id or not app_secret or not receive_id:
            raise AutomationError("飞书自建应用配置不完整", "delivery_channel_unconfigured", 409)
        if receive_id_type not in {"open_id", "user_id", "chat_id"}:
            raise AutomationError("飞书接收者类型不支持", "delivery_channel_unconfigured", 422)

        token_url = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
        messages_url = "https://open.feishu.cn/open-apis/im/v1/messages"
        ascii_host, target_port, pinned_ip = validate_outbound_url(
            token_url,
            resolver=self.resolver,
            skip_dns=(self.http_transport is not None and self.resolver is None),
        )
        transport: httpx.AsyncBaseTransport
        if self.http_transport is not None:
            transport = self.http_transport
        else:
            assert pinned_ip is not None
            transport = PinnedHTTPSTransport(
                ascii_host, pinned_ip, target_port, timeout=OUTBOUND_TIMEOUT_SECONDS
            )

        message_text = self._message(event)[:3800]
        _ensure_http_client_log_filter()
        log_token = _DELIVERY_SUPPRESS_HTTP_CLIENT_LOGS.set(True)
        try:
            async with httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                trust_env=False,
                timeout=httpx.Timeout(OUTBOUND_TIMEOUT_SECONDS, connect=5.0),
            ) as client:
                token_resp = await client.post(
                    token_url,
                    json={"app_id": app_id, "app_secret": app_secret},
                )
                if token_resp.status_code >= 300:
                    raise AutomationError(
                        "投递渠道测试发送失败", "delivery_channel_test_failed", 502
                    )
                try:
                    token_payload = token_resp.json()
                except ValueError as exc:
                    raise AutomationError(
                        "投递渠道测试发送失败", "delivery_channel_test_failed", 502
                    ) from exc
                tenant_token = str(token_payload.get("tenant_access_token") or "").strip()
                if int(token_payload.get("code", -1)) != 0 or not tenant_token:
                    raise AutomationError(
                        "投递渠道测试发送失败", "delivery_channel_test_failed", 502
                    )

                msg_resp = await client.post(
                    messages_url,
                    extensions=business_extensions(transport),
                    params={"receive_id_type": receive_id_type},
                    headers={"Authorization": f"Bearer {tenant_token}"},
                    json={
                        "receive_id": receive_id,
                        "msg_type": "text",
                        "content": json.dumps({"text": message_text}, ensure_ascii=False),
                    },
                )
        finally:
            _DELIVERY_SUPPRESS_HTTP_CLIENT_LOGS.reset(log_token)

        if msg_resp.status_code >= 300:
            raise AutomationError("投递渠道测试发送失败", "delivery_channel_test_failed", 502)
        try:
            msg_payload = msg_resp.json()
        except ValueError as exc:
            raise AutomationError(
                "投递渠道测试发送失败", "delivery_channel_test_failed", 502
            ) from exc
        if int(msg_payload.get("code", -1)) != 0:
            raise AutomationError("投递渠道测试发送失败", "delivery_channel_test_failed", 502)

    def _smtp(self, configuration: dict, event: dict, check_after_login) -> None:
        smtp_host = configuration.get("smtp_host")
        smtp_port = configuration.get("smtp_port")
        if not smtp_host or smtp_port is None:
            raise AutomationError("SMTP 配置不完整", "delivery_channel_unconfigured", 409)
        ascii_host, target_port, pinned_ip = validate_smtp_target(
            smtp_host,
            smtp_port,
            resolver=self.resolver,
            skip_dns=(self.smtp_factory is not smtplib.SMTP and self.resolver is None),
        )
        message = EmailMessage()
        message["Subject"] = f"Research Workbench · {event.get('status') or 'unknown'}"
        message["From"] = configuration["sender"]
        message["To"] = ", ".join(configuration["recipients"])
        message.set_content(self._message(event))
        if self.smtp_factory is smtplib.SMTP and pinned_ip is not None:
            smtp_ctx = _PinnedSMTP(
                pinned_ip, ascii_host, target_port, timeout=OUTBOUND_TIMEOUT_SECONDS
            )
        else:
            smtp_ctx = self.smtp_factory(ascii_host, target_port, timeout=OUTBOUND_TIMEOUT_SECONDS)
        with smtp_ctx as smtp:
            smtp.starttls(context=ssl.create_default_context())
            username = configuration.get("smtp_username")
            secret = configuration.get("secret")
            if username and secret:
                smtp.login(username, secret)
            check_after_login()
            if smtp.send_message(message):
                raise AutomationError("部分收件人被拒收，需人工核实", "smtp_partial_refusal", 409)
