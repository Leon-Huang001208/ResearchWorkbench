"""Unit & integration tests for same-origin Paperclip reverse proxy and theme bridge."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import websockets
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.research_web.paperclip_embed import (
    DEFAULT_PAPERCLIP_UPSTREAM_URL,
    MOUNT_PREFIX,
    UPSTREAM_URL_ENV,
    build_bootstrap_snippet,
    resolve_upstream_url,
    rewrite_paperclip_css,
    rewrite_paperclip_html,
    router,
)
from app.research_web.paperclip_embed import routes as embed_routes
from app.research_web.store import Store, StoreError

CSRF_HEADERS = {"X-Research-User-Action": "?1"}


def _build_client(
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    auth_source: str = "test_resolver",
    is_primary: bool | None = True,
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(store=store)
    if principal_id is not None:
        payload: dict[str, Any] = {
            "principal_id": principal_id,
            "auth_source": auth_source,
        }
        if is_primary is not None:
            payload["is_primary"] = is_primary
        app.state.report_principal_resolver = lambda request: {
            **payload,
            "principal_id": request.headers.get("X-Test-User") or principal_id,
        }
    else:
        # Force fail-closed resolver when unauthenticated (mimics multiuser/service-only).
        app.state.primary_user_id = "primary-owner"
        app.state.report_principal_resolver = None

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request: Any, exc: StoreError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
            headers={"Cache-Control": "private, no-store"},
        )

    return TestClient(app)


def _patch_mock_http_client(
    monkeypatch: pytest.MonkeyPatch,
    handler: Any,
) -> None:
    transport = httpx.MockTransport(handler)

    def _factory(*, timeout: httpx.Timeout | float | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            timeout=timeout or 10.0,
        )

    monkeypatch.setattr(embed_routes, "_create_http_client", _factory)


# ---------------------------------------------------------------------------
# 1. Fail-closed Authentication (HTTP + WebSocket)
# ---------------------------------------------------------------------------


def test_unauthenticated_http_routes_return_403(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")
    client = _build_client(store, monkeypatch, principal_id=None)

    for method, path in (
        ("GET", "/api/research/paperclip/status"),
        ("POST", "/api/research/paperclip/ensure-running"),
        ("GET", "/paperclip-app"),
        ("GET", "/paperclip-app/RWB/dashboard"),
        ("GET", "/paperclip-app/api/companies"),
    ):
        resp = client.request(method, path, headers=CSRF_HEADERS)
        assert resp.status_code == 403, f"expected 403 for {method} {path}, got {resp.status_code}"
        assert resp.headers.get("cache-control") == "private, no-store"


def test_unidentified_tenant_mode_denied_403(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")
    client = _build_client(store, monkeypatch, principal_id="alice", tenant_mode=True)

    resp = client.get("/api/research/paperclip/status")
    assert resp.status_code == 403

    resp_proxy = client.get("/paperclip-app/api/health")
    assert resp_proxy.status_code == 403


def test_websocket_unauthenticated_and_cross_origin_close_4403(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")

    unauth_client = _build_client(store, monkeypatch, principal_id=None)
    with (
        pytest.raises(WebSocketDisconnect) as exc_info,
        unauth_client.websocket_connect("/paperclip-app/api/companies/c1/events/ws"),
    ):
        pass
    assert exc_info.value.code == 4403

    auth_client = _build_client(store, monkeypatch, principal_id="alice")
    with (
        pytest.raises(WebSocketDisconnect) as cross_origin_exc,
        auth_client.websocket_connect(
            "/paperclip-app/api/companies/c1/events/ws",
            headers={"Origin": "https://evil.example.com"},
        ),
    ):
        pass
    assert cross_origin_exc.value.code == 4403

    with (
        pytest.raises(WebSocketDisconnect) as cross_site_exc,
        auth_client.websocket_connect(
            "/paperclip-app/api/companies/c1/events/ws",
            headers={"Sec-Fetch-Site": "cross-site"},
        ),
    ):
        pass
    assert cross_site_exc.value.code == 4403


# ---------------------------------------------------------------------------
# 2. SSRF Protection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw_url", "expected"),
    [
        (None, DEFAULT_PAPERCLIP_UPSTREAM_URL),
        ("", DEFAULT_PAPERCLIP_UPSTREAM_URL),
        ("http://127.0.0.1:8090", "http://127.0.0.1:8090"),
        ("http://127.0.0.1:8090/", "http://127.0.0.1:8090"),
        ("http://localhost:8090", "http://localhost:8090"),
        ("http://127.0.0.1:18090", "http://127.0.0.1:18090"),
    ],
)
def test_resolve_upstream_url_accepts_loopback(
    raw_url: str | None, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(UPSTREAM_URL_ENV, raising=False)
    assert resolve_upstream_url(raw_url) == expected


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://169.254.169.254/latest/meta-data",
        "https://evil.example.com:8090",
        "http://127.0.0.1.evil.com:8090",
        "http://localhost.evil.com:8090",
        "http://127.0.0.1@evil.com:8090",
        "http://user:pass@127.0.0.1:8090",
        "http://0.0.0.0:8090",
        "http://127.0.0.2:8090",
        "http://[::1]:8090",
        "ftp://127.0.0.1:8090",
        "file:///etc/passwd",
        "http://127.0.0.1:8443",
        "http://localhost:8097",
        "http://127.0.0.1:8090/extra/path",
        "http://127.0.0.1:8090?foo=bar",
    ],
)
def test_resolve_upstream_url_rejects_ssrf_and_forbidden_ports(bad_url: str) -> None:
    with pytest.raises(StoreError) as exc_info:
        resolve_upstream_url(bad_url)
    assert exc_info.value.status == 403
    assert exc_info.value.code == "paperclip_upstream_forbidden"


def test_http_proxy_blocks_ssrf_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")
    monkeypatch.setenv(UPSTREAM_URL_ENV, "http://169.254.169.254:80")
    client = _build_client(store, monkeypatch, principal_id="alice")

    resp_status = client.get("/api/research/paperclip/status")
    assert resp_status.status_code == 403
    assert resp_status.json()["code"] == "paperclip_upstream_forbidden"

    resp_proxy = client.get("/paperclip-app/api/health")
    assert resp_proxy.status_code == 403
    assert resp_proxy.json()["code"] == "paperclip_upstream_forbidden"


# ---------------------------------------------------------------------------
# 3. HTML / CSS Rewriting, Bootstrap Injection & SW Neutralization
# ---------------------------------------------------------------------------


def test_html_rewrite_injects_bootstrap_before_first_script_and_rewrites_paths() -> None:
    sample_html = """<!DOCTYPE html>
<html lang="en" class="dark">
  <head>
    <script>fetch("/assets/issue-detail.js");</script>
    <meta property="og:image" content="/og-card.png" />
    <link rel="icon" href="/favicon.ico" />
    <link rel="icon" href="/favicon.svg" />
    <link rel="apple-touch-icon" href="/apple-touch-icon.png" />
    <link rel="manifest" href="/site.webmanifest" />
    <link rel="stylesheet" href="/fonts/inter.css" />
    <script type="module" crossorigin src="/assets/index-DwdFBBvT.js"></script>
    <link rel="stylesheet" crossorigin href="/assets/index-BedivHie.css" />
  </head>
  <body><div id="root"></div></body>
</html>"""

    out = rewrite_paperclip_html(sample_html, mount_prefix=MOUNT_PREFIX)

    # Bootstrap script MUST appear before Paperclip's first inline script.
    bridge_pos = out.index('id="rwb-paperclip-bridge"')
    first_pc_script = out.index('fetch("/paperclip-app/assets/issue-detail.js")')
    assert bridge_pos < first_pc_script

    # All root-relative assets rewritten cleanly without double prefix.
    assert 'src="/paperclip-app/assets/index-DwdFBBvT.js"' in out
    assert 'href="/paperclip-app/assets/index-BedivHie.css"' in out
    assert 'href="/paperclip-app/fonts/inter.css"' in out
    assert 'href="/paperclip-app/favicon.ico"' in out
    assert 'href="/paperclip-app/favicon.svg"' in out
    assert 'href="/paperclip-app/apple-touch-icon.png"' in out
    assert 'href="/paperclip-app/site.webmanifest"' in out
    assert 'content="/paperclip-app/og-card.png"' in out
    assert "/paperclip-app/paperclip-app/" not in out

    # Subpath shim, SW neutralization, and RWB theme sync bridge markers.
    assert "navigator.serviceWorker" in out
    assert '"register"' in out
    assert "window.fetch" in out
    assert "XMLHttpRequest.prototype.open" in out
    assert "window.WebSocket" in out
    assert "window.EventSource" in out
    assert "window.history.pushState" in out
    assert "window.history.replaceState" in out
    assert "MutationObserver" in out
    assert "data-theme-preset" in out
    assert "--primary-sidebar-background" in out
    assert "--collection-filter-active" in out
    assert "--bubble-agent" in out
    assert 'window.localStorage.setItem("paperclip.theme"' in out


def test_bootstrap_javascript_passes_node_syntax_check() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node not available in PATH")
    snippet = build_bootstrap_snippet()
    match = re.search(r"<script[^>]*>(.*?)</script>", snippet, re.DOTALL)
    assert match is not None
    proc = subprocess.run(
        [node_bin, "--check", "-"],
        input=match.group(1),
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, f"JS syntax error: {proc.stderr}"


def test_css_rewrite_prefixes_fonts_brands_and_keeps_data_uri() -> None:
    sample_css = (
        "@font-face{src:url(/fonts/InterVariable.woff2)}"
        ".a{background:url('/brands/adapters/grok.svg')}"
        '.b{background:url("/favicon.svg")}'
        ".c{background:url(data:image/svg+xml,%3Csvg%3E)}"
        ".d{background:url(/paperclip-app/fonts/AlreadyPrefixed.woff2)}"
    )
    rewritten = rewrite_paperclip_css(sample_css)
    assert "url(/paperclip-app/fonts/InterVariable.woff2)" in rewritten
    assert "url('/paperclip-app/brands/adapters/grok.svg')" in rewritten
    assert 'url("/paperclip-app/favicon.svg")' in rewritten
    assert "url(data:image/svg+xml,%3Csvg%3E)" in rewritten
    assert "/paperclip-app/paperclip-app/" not in rewritten


# ---------------------------------------------------------------------------
# 4. CSRF Protection & Ensure-Running Endpoint
# ---------------------------------------------------------------------------


def test_ensure_running_enforces_csrf_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")
    client = _build_client(store, monkeypatch, principal_id="alice")

    resp_missing = client.post("/api/research/paperclip/ensure-running")
    assert resp_missing.status_code == 403
    assert resp_missing.json()["code"] == "explicit_user_action_required"

    resp_bad = client.post(
        "/api/research/paperclip/ensure-running",
        headers={"X-Research-User-Action": "1"},
    )
    assert resp_bad.status_code == 403


def test_ensure_running_invokes_scripts_and_returns_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")
    monkeypatch.delenv(UPSTREAM_URL_ENV, raising=False)
    calls: list[tuple[str, list[str]]] = []

    async def _fake_run_script(
        script_path: Path, args: list[str], *, timeout_sec: float = 60.0
    ) -> dict[str, Any]:
        calls.append((script_path.name, list(args)))
        return {"ok": True, "returncode": 0, "output": {"status": "ok"}, "stderr": ""}

    monkeypatch.setattr(embed_routes, "_run_helper_script", _fake_run_script)

    def _mock_upstream(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/health":
            return httpx.Response(
                200,
                json={"status": "ok", "version": "2026.1221.0", "deploymentMode": "local_trusted"},
            )
        if request.url.path == "/api/companies":
            return httpx.Response(
                200,
                json=[{"id": "comp-rwb", "name": "投研研究所", "issuePrefix": "RWB"}],
            )
        if request.url.path == "/api/companies/comp-rwb/agents":
            return httpx.Response(200, json=[{"id": f"a-{i}"} for i in range(15)])
        return httpx.Response(404)

    _patch_mock_http_client(monkeypatch, _mock_upstream)

    client = _build_client(store, monkeypatch, principal_id="alice")
    resp = client.post("/api/research/paperclip/ensure-running", headers=CSRF_HEADERS)
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "private, no-store"
    data = resp.json()
    assert data["ok"] is True
    assert data["running"] is True
    assert data["company_prefix"] == "RWB"
    assert data["company_id"] == "comp-rwb"
    assert data["company_name"] == "投研研究所"
    assert data["agents_count"] == 15
    assert calls == [
        ("paperclip_service.py", ["start", "--json"]),
        ("paperclip_institute_seed.py", ["--json"]),
    ]


# ---------------------------------------------------------------------------
# 5. Mock Upstream HTTP Reverse Proxy & WebSocket Bidirectional Relay
# ---------------------------------------------------------------------------


def test_http_proxy_html_assets_redirect_and_api_forwarding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")
    monkeypatch.delenv(UPSTREAM_URL_ENV, raising=False)
    captured: list[dict[str, Any]] = []

    def _mock_upstream(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "method": request.method,
                "path": request.url.path,
                "query": request.url.query.decode("utf-8"),
                "body": request.content.decode("utf-8"),
                "content_type": request.headers.get("content-type"),
                "origin": request.headers.get("origin"),
            }
        )
        if request.url.path in {"/", "/RWB/dashboard"}:
            return httpx.Response(
                200,
                text=(
                    "<!doctype html><html><head>"
                    '<script type="module" src="/assets/app.js"></script>'
                    '<link rel="stylesheet" href="/assets/app.css">'
                    "</head><body>ok</body></html>"
                ),
                headers={
                    "Content-Type": "text/html; charset=utf-8",
                    "X-Frame-Options": "DENY",
                    "Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'",
                    "Connection": "keep-alive",
                },
            )
        if request.url.path == "/assets/app.css":
            return httpx.Response(
                200,
                text="@font-face{src:url(/fonts/InterVariable.woff2)}",
                headers={"Content-Type": "text/css; charset=utf-8"},
            )
        if request.url.path == "/old-home":
            return httpx.Response(302, headers={"Location": "/RWB/dashboard"})
        if request.url.path == "/api/companies/c1/issues" and request.method == "POST":
            return httpx.Response(
                201,
                json={"id": "iss-1", "echo": json.loads(request.content.decode("utf-8"))},
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(404, json={"error": "not_found"})

    _patch_mock_http_client(monkeypatch, _mock_upstream)
    client = _build_client(store, monkeypatch, principal_id="alice")

    # 1. HTML proxy: path rewrite + bootstrap injection + framing headers sanitized
    html_resp = client.get("/paperclip-app/RWB/dashboard")
    assert html_resp.status_code == 200
    assert "x-frame-options" not in html_resp.headers
    csp = html_resp.headers.get("content-security-policy", "")
    assert "frame-ancestors 'self'" in csp
    assert "worker-src 'self' blob:" in csp
    assert html_resp.headers.get("cache-control") == "private, no-store"
    assert 'src="/paperclip-app/assets/app.js"' in html_resp.text
    assert 'id="rwb-paperclip-bridge"' in html_resp.text

    # 2. Static CSS proxy: url() rewritten + private max-age=300 caching
    css_resp = client.get("/paperclip-app/assets/app.css")
    assert css_resp.status_code == 200
    assert css_resp.headers.get("cache-control") == "private, max-age=300"
    assert "url(/paperclip-app/fonts/InterVariable.woff2)" in css_resp.text

    # 3. Redirect Location rewriting
    redir_resp = client.get("/paperclip-app/old-home", follow_redirects=False)
    assert redir_resp.status_code == 302
    assert redir_resp.headers.get("location") == "/paperclip-app/RWB/dashboard"

    # 4. Mutating JSON API forwarding (method, query, body, content-type, origin rewrite)
    api_resp = client.post(
        "/paperclip-app/api/companies/c1/issues?priority=high",
        json={"title": "宏观月报"},
    )
    assert api_resp.status_code == 201
    assert api_resp.json() == {"id": "iss-1", "echo": {"title": "宏观月报"}}
    last = captured[-1]
    assert last["method"] == "POST"
    assert last["path"] == "/api/companies/c1/issues"
    assert last["query"] == "priority=high"
    assert last["origin"] == DEFAULT_PAPERCLIP_UPSTREAM_URL


def test_status_graceful_when_upstream_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "rwb-store")
    monkeypatch.delenv(UPSTREAM_URL_ENV, raising=False)

    def _fail_upstream(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _patch_mock_http_client(monkeypatch, _fail_upstream)
    client = _build_client(store, monkeypatch, principal_id="alice")

    resp = client.get("/api/research/paperclip/status")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["ok"] is False
    assert payload["running"] is False
    assert payload["upstream_url"] == DEFAULT_PAPERCLIP_UPSTREAM_URL
    assert payload["agents_count"] == 0

    proxy_resp = client.get("/paperclip-app/api/health")
    assert proxy_resp.status_code == 502
    assert proxy_resp.headers.get("cache-control") == "private, no-store"


def test_websocket_bidirectional_relay_text_and_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spin up a real ephemeral loopback WS echo server and test full bidirectional relay."""
    received_paths: list[str] = []
    ready = threading.Event()
    stop_holder: dict[str, Any] = {}

    async def _echo_handler(ws: Any) -> None:
        received_paths.append(getattr(ws.request, "path", ""))
        async for msg in ws:
            if isinstance(msg, bytes):
                await ws.send(b"echo:" + msg)
            else:
                await ws.send(f"echo:{msg}")

    def _run_ws_server() -> None:
        async def _main() -> None:
            stop_ev = asyncio.Event()
            stop_holder["loop"] = asyncio.get_running_loop()
            stop_holder["stop"] = stop_ev
            async with websockets.serve(_echo_handler, "127.0.0.1", 0) as server:
                sock = server.sockets[0]
                stop_holder["port"] = sock.getsockname()[1]
                ready.set()
                await stop_ev.wait()

        asyncio.run(_main())

    thread = threading.Thread(target=_run_ws_server, daemon=True)
    thread.start()
    assert ready.wait(timeout=5.0), "ephemeral WS server failed to start"

    try:
        port = stop_holder["port"]
        monkeypatch.setenv(UPSTREAM_URL_ENV, f"http://127.0.0.1:{port}")
        store = Store(tmp_path / "rwb-store")
        client = _build_client(store, monkeypatch, principal_id="alice")

        with client.websocket_connect("/paperclip-app/api/companies/c1/events/ws?cursor=42") as ws:
            ws.send_text("hello-paperclip")
            assert ws.receive_text() == "echo:hello-paperclip"
            ws.send_bytes(b"\x01\x02\x03")
            assert ws.receive_bytes() == b"echo:\x01\x02\x03"

        assert received_paths == ["/api/companies/c1/events/ws?cursor=42"]
    finally:
        loop = stop_holder.get("loop")
        stop_ev = stop_holder.get("stop")
        if loop and stop_ev:
            loop.call_soon_threadsafe(stop_ev.set)
        thread.join(timeout=3.0)


# ---------------------------------------------------------------------------
# 6. Live Local Paperclip (`127.0.0.1:8090`) Integration Smoke
# ---------------------------------------------------------------------------


def test_live_local_paperclip_8090_status_and_html_proxy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify real 127.0.0.1:8090 health status and HTML proxy when service is active."""
    monkeypatch.delenv(UPSTREAM_URL_ENV, raising=False)
    try:
        probe = httpx.get(
            f"{DEFAULT_PAPERCLIP_UPSTREAM_URL}/api/health",
            timeout=2.0,
            trust_env=False,
        )
    except httpx.HTTPError:
        pytest.skip("local Paperclip 127.0.0.1:8090 is not running in this environment")
    if probe.status_code != 200:
        pytest.skip(f"local Paperclip 127.0.0.1:8090 returned HTTP {probe.status_code}")

    store = Store(tmp_path / "rwb-store")
    client = _build_client(store, monkeypatch, principal_id="alice")

    status_resp = client.get("/api/research/paperclip/status")
    assert status_resp.status_code == 200
    status = status_resp.json()
    assert status["ok"] is True
    assert status["running"] is True
    assert status["upstream_url"] == DEFAULT_PAPERCLIP_UPSTREAM_URL
    assert status["deployment_mode"] == "local_trusted"
    assert status["version"]

    html_resp = client.get("/paperclip-app/")
    assert html_resp.status_code == 200
    assert 'id="rwb-paperclip-bridge"' in html_resp.text
    assert "/paperclip-app/assets/" in html_resp.text
    assert "frame-ancestors 'self'" in html_resp.headers.get("content-security-policy", "")


def test_theme_bridge_patches_img_and_source_srcset() -> None:
    """Retina srcset candidates (e.g. /api/agent-avatars/... 2x) must be prefixed cleanly."""
    from app.research_web.paperclip_embed.theme_bridge import build_bootstrap_snippet

    snippet = build_bootstrap_snippet()
    assert "rewriteSrcset" in snippet
    assert 'patchPropSetter(HTMLImageElement.prototype, "srcset", rewriteSrcset)' in snippet
    assert 'patchPropSetter(HTMLSourceElement.prototype, "srcset", rewriteSrcset)' in snippet
    assert 'lower === "srcset"' in snippet
