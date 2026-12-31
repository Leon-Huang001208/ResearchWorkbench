"""Contracts for packaged shell frontend assets, manifest verification, and serving."""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.research_web import main as main_module
from app.research_web import shell_assets
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway


def _make_shell_bundle(component_root, *, marker: str = "shell-v1"):
    source = component_root / shell_assets.SHELL_FRONTEND
    (source / "src").mkdir(parents=True, exist_ok=True)
    (source / "package.json").write_text('{"name":"rwb-ui-shell"}', encoding="utf-8")
    (source / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")
    (source / "src" / "entry.tsx").write_text(
        f"export const SHELL_HEALTH_MARKER = '{marker}';\n", encoding="utf-8"
    )
    assets = component_root / shell_assets.SHELL_ASSET_PATH
    assets.mkdir(parents=True, exist_ok=True)
    payloads = {
        "shell.js": f"export const marker = '{marker}';\n",
        "shell.css": ".rwb-shell-root { color: var(--text); }\n",
        "THIRD_PARTY_LICENSES.md": f"# Licenses ({marker})\n",
    }
    for name, body in payloads.items():
        (assets / name).write_text(body, encoding="utf-8")
    manifest = shell_assets.shell_build_manifest(source, assets)
    (assets / shell_assets.SHELL_MANIFEST).write_text(
        json.dumps(manifest, sort_keys=True), encoding="utf-8"
    )
    return source, assets, manifest


@pytest.mark.parametrize(
    ("path", "protected"),
    [
        ("shell-dist", True),
        ("SHELL-DIST", True),
        ("Shell-Dist/shell.css", True),
        ("shell-dist-preview/shell.css", False),
        ("styles/shell.css", False),
    ],
)
def test_shell_static_path_reserves_directory_regardless_of_case(path, protected):
    assert shell_assets.is_shell_dist_static_path(path) is protected


def test_shell_assets_root_validates_manifest_and_wheel_fallback(tmp_path, monkeypatch):
    component = tmp_path / "checkout/app/research_web"
    source = component / shell_assets.SHELL_FRONTEND
    source.mkdir(parents=True)
    (source / "package.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="^shell_dependency_lock_missing$"):
        shell_assets.shell_source_files(source)
    (source / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")

    wheel_root = tmp_path / "wheel/app/research_web"
    assets = wheel_root / shell_assets.SHELL_ASSET_PATH
    assets.mkdir(parents=True)
    for name in shell_assets.SHELL_BUNDLE_FILES:
        (assets / name).write_text(name, encoding="utf-8")
    (assets / shell_assets.SHELL_MANIFEST).write_text(
        json.dumps(shell_assets.shell_build_manifest(source, assets)), encoding="utf-8"
    )
    monkeypatch.setattr(
        shell_assets, "distribution", lambda _name: SimpleNamespace(locate_file=lambda _: assets)
    )
    assert shell_assets.shell_assets_root(wheel_root) == assets
    assert shell_assets.shell_assets_root(component) == assets
    assert shell_assets.shell_assets_diagnostic(component) == {
        "status": "assets_ready",
        "assets_ready": True,
    }

    (source / "package-lock.json").write_text('{"lockfileVersion":3,"v":2}', encoding="utf-8")
    assert shell_assets.shell_assets_root(component) is None
    (assets / "shell.js").write_text("tampered", encoding="utf-8")
    assert shell_assets.shell_assets_root(wheel_root) is None
    assert shell_assets.shell_assets_diagnostic(component) == {
        "status": "assets_missing_or_invalid",
        "assets_ready": False,
    }


def test_main_serves_shell_dist_with_strict_csp_and_blocks_traversal(tmp_path, monkeypatch):
    component = tmp_path / "app/research_web"
    ui_dir = component / "ui"
    ui_dir.mkdir(parents=True)
    (ui_dir / "index.html").write_text(
        "<html>Research Workbench · Research</html>", encoding="utf-8"
    )
    (ui_dir / "app.mjs").write_text("const defaultCatalogNames = [];\n", encoding="utf-8")
    _source, assets, _manifest = _make_shell_bundle(component, marker="main-marker")
    monkeypatch.setattr(main_module, "UI", ui_dir)
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing"),
    )

    client = TestClient(main_module.create_app())
    js_response = client.get("/static/shell-dist/shell.js")
    assert js_response.status_code == 200
    assert "main-marker" in js_response.text
    assert "javascript" in js_response.headers["content-type"]
    assert "script-src 'self'" in js_response.headers["content-security-policy"]
    assert client.get("/static/shell-dist/shell.css").status_code == 200
    assert client.get("/static/shell-dist/THIRD_PARTY_LICENSES.md").status_code == 200
    assert client.get("/static/shell-dist/build.json").status_code == 200

    for bad_path in (
        "/static/shell-dist/unknown.js",
        "/static/shell-dist/sub/shell.js",
        "/static/shell-dist/%2e%2e/app.mjs",
    ):
        resp = client.get(bad_path)
        assert resp.status_code == 404, bad_path
        assert resp.json() == {"error": {"code": "not_found"}}

    # Tampered bundle invalidates shell_assets_root -> 503 shell_assets_unavailable.
    (assets / "shell.js").write_text("tampered", encoding="utf-8")
    broken_client = TestClient(main_module.create_app())
    broken = broken_client.get("/static/shell-dist/shell.js")
    assert broken.status_code == 503
    assert broken.json() == {"error": {"code": "shell_assets_unavailable"}}


def test_gateway_serves_shell_dist_with_allowlist_and_primary_user_routing(tmp_path, monkeypatch):
    from app.research_web.multiuser import gateway as gateway_module

    current_component = tmp_path / "current/app/research_web"
    current_ui = current_component / "ui"
    current_ui.mkdir(parents=True)
    (current_ui / "index.html").write_text(
        '<script src="/static/app.mjs"></script>', encoding="utf-8"
    )
    (current_ui / "server").mkdir()
    _make_shell_bundle(current_component, marker="current-shell")

    primary_component = tmp_path / "primary/app/research_web"
    primary_ui = primary_component / "ui"
    primary_ui.mkdir(parents=True)
    (primary_ui / "index.html").write_text(
        '<script src="/static/app.mjs"></script>', encoding="utf-8"
    )
    _make_shell_bundle(primary_component, marker="primary-shell")

    store = AccountStore(tmp_path / "server")
    admin = store.create_user("admin", "a safe admin password", role="admin")
    alice = store.create_user("alice", "a safe alice password")

    class Pool:
        def __init__(self, primary_id: str):
            self.primary_user_id = primary_id
            self.primary_ui = primary_ui

        async def backend_for(self, user_id):
            return SimpleNamespace(url="http://127.0.0.1:19999", key=user_id)

        async def stop(self, user_id):
            pass

        async def close(self):
            pass

    monkeypatch.setattr(gateway_module, "UI", current_ui)
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing"),
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    app = create_gateway(store, Pool(admin.id), origin="http://localhost", upstream=client)

    with TestClient(app, base_url="http://localhost") as browser:
        anon = browser.get("/static/shell-dist/shell.js")
        assert anon.status_code == 200
        assert "current-shell" in anon.text
        assert "script-src 'self'" in anon.headers["content-security-policy"]

        login_alice = browser.post(
            "/api/server/login",
            json={"username": alice.username, "password": "a safe alice password"},
            headers={"Origin": "http://localhost"},
        )
        assert login_alice.status_code == 200
        assert "current-shell" in browser.get("/static/shell-dist/shell.js").text

        login_admin = browser.post(
            "/api/server/login",
            json={"username": admin.username, "password": "a safe admin password"},
            headers={"Origin": "http://localhost"},
        )
        assert login_admin.status_code == 200
        assert "primary-shell" in browser.get("/static/shell-dist/shell.js").text

        for bad_path in (
            "/static/shell-dist/unknown.js",
            "/static/shell-dist/sub/shell.js",
        ):
            resp = browser.get(bad_path)
            assert resp.status_code == 404, bad_path
            assert resp.json()["error"]["code"] == "not_found"
        traversal = browser.get("/static/shell-dist/%2e%2e/index.html")
        assert traversal.status_code in {403, 404}


def _serve_ephemeral(app):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5.0
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError("ephemeral_uvicorn_failed")
        if time.monotonic() > deadline:
            server.should_exit = True
            thread.join(timeout=2)
            raise TimeoutError("ephemeral_uvicorn_timeout")
        time.sleep(0.02)
    return port, server, thread


def _raw_http_get(port: int, path: str, *, host: str | None = None) -> tuple[int, bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        headers = {"Host": host} if host else {}
        conn.request("GET", path, headers=headers)
        resp = conn.getresponse()
        return resp.status, resp.read()
    finally:
        conn.close()


def test_static_and_server_static_block_unnormalized_shell_dist_bypass(tmp_path, monkeypatch):
    from app.research_web.multiuser import gateway as gateway_module

    component = tmp_path / "app/research_web"
    ui_dir = component / "ui"
    (ui_dir / "server").mkdir(parents=True)
    (ui_dir / "index.html").write_text(
        "<html>Research Workbench · Research</html>", encoding="utf-8"
    )
    (ui_dir / "app.mjs").write_text("const defaultCatalogNames = [];\n", encoding="utf-8")
    (ui_dir / "server" / "session.mjs").write_text("export const ok = true;\n", encoding="utf-8")
    _source, assets, _manifest = _make_shell_bundle(component, marker="valid-before-tamper")
    # Tamper shell.js and add an un-allowlisted file inside shell-dist/.
    (assets / "shell.js").write_text("TAMPERED_ON_DISK", encoding="utf-8")
    (assets / "extra.txt").write_text("UNVERIFIED_EXTRA", encoding="utf-8")
    # Also place a decoy shell-dist inside ui/server to prove /server-static blocks it too.
    (ui_dir / "server" / "shell-dist").mkdir()
    (ui_dir / "server" / "shell-dist" / "shell.js").write_text("SERVER_DECOY", encoding="utf-8")

    monkeypatch.setattr(main_module, "UI", ui_dir)
    monkeypatch.setattr(main_module, "ROOT", tmp_path / "data_home")
    monkeypatch.setattr(gateway_module, "UI", ui_dir)
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing"),
    )

    assert shell_assets.is_shell_dist_static_path("shell-dist") is True
    assert shell_assets.is_shell_dist_static_path("shell-dist/shell.js") is True
    assert shell_assets.is_shell_dist_static_path("./shell-dist/shell.js") is True
    assert shell_assets.is_shell_dist_static_path("//shell-dist/shell.js") is True
    assert shell_assets.is_shell_dist_static_path("x/../shell-dist/shell.js") is True
    assert shell_assets.is_shell_dist_static_path("..\\shell-dist\\shell.js") is True
    assert shell_assets.is_shell_dist_static_path("shell.mjs") is False
    assert shell_assets.is_shell_dist_static_path("app.mjs") is False

    bypass_paths = (
        "/static/./shell-dist/shell.js",
        "/static//shell-dist/shell.js",
        "/static/x/../shell-dist/shell.js",
        "/static/%2e/shell-dist/shell.js",
        "/static/./shell-dist/extra.txt",
        "/static/shell-dist",
    )

    main_app = main_module.create_app()
    client = TestClient(main_app)
    assert client.get("/static/app.mjs").status_code == 200
    for path in bypass_paths:
        resp = client.get(path)
        assert resp.status_code in {403, 404, 503}, (path, resp.status_code, resp.text)
        assert b"TAMPERED_ON_DISK" not in resp.content
        assert b"UNVERIFIED_EXTRA" not in resp.content

    port, server, thread = _serve_ephemeral(main_app)
    try:
        status, _ = _raw_http_get(port, "/static/app.mjs")
        assert status == 200
        for path in bypass_paths:
            status, body = _raw_http_get(port, path)
            assert status in {403, 404}, (path, status, body)
            assert b"TAMPERED_ON_DISK" not in body
            assert b"UNVERIFIED_EXTRA" not in body
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    store = AccountStore(tmp_path / "server")
    admin = store.create_user("admin", "a safe admin password", role="admin")

    class Pool:
        primary_user_id = admin.id
        primary_ui = ui_dir

        async def backend_for(self, user_id):
            return SimpleNamespace(url="http://127.0.0.1:19999", key=user_id)

        async def stop(self, user_id):
            pass

        async def close(self):
            pass

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    gw_app = create_gateway(store, Pool(), origin="http://localhost", upstream=upstream)
    gw_bypass_paths = (
        *bypass_paths,
        "/server-static/./shell-dist/shell.js",
        "/server-static/../shell-dist/shell.js",
    )

    with TestClient(gw_app, base_url="http://localhost") as browser:
        assert browser.get("/static/app.mjs").status_code == 200
        assert browser.get("/server-static/session.mjs").status_code == 200
        for path in gw_bypass_paths:
            resp = browser.get(path)
            assert resp.status_code in {401, 403, 404, 503}, (path, resp.status_code, resp.text)
            assert b"TAMPERED_ON_DISK" not in resp.content
            assert b"UNVERIFIED_EXTRA" not in resp.content
            assert b"SERVER_DECOY" not in resp.content
        # Login as primary admin and verify /static/shell-dist and bypasses stay blocked.
        login = browser.post(
            "/api/server/login",
            json={"username": admin.username, "password": "a safe admin password"},
            headers={"Origin": "http://localhost"},
        )
        assert login.status_code == 200
        for path in gw_bypass_paths:
            resp = browser.get(path)
            assert resp.status_code in {403, 404, 503}, (path, resp.status_code, resp.text)
            assert b"TAMPERED_ON_DISK" not in resp.content
            assert b"SERVER_DECOY" not in resp.content

    gw_port, gw_server, gw_thread = _serve_ephemeral(gw_app)
    try:
        for path in gw_bypass_paths:
            status, body = _raw_http_get(gw_port, path, host="localhost")
            assert status in {401, 403, 404}, (path, status, body)
            assert b"TAMPERED_ON_DISK" not in body
            assert b"UNVERIFIED_EXTRA" not in body
            assert b"SERVER_DECOY" not in body
    finally:
        gw_server.should_exit = True
        gw_thread.join(timeout=5)


def test_shell_static_evaluates_dynamically_and_rejects_symlinks_post_startup(
    tmp_path, monkeypatch
):
    from app.research_web.multiuser import gateway as gateway_module

    component = tmp_path / "app/research_web"
    ui_dir = component / "ui"
    (ui_dir / "server").mkdir(parents=True)
    (ui_dir / "index.html").write_text('<script src="/static/app.mjs"></script>', encoding="utf-8")
    (ui_dir / "app.mjs").write_text("const defaultCatalogNames = [];\n", encoding="utf-8")

    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET_FILE", encoding="utf-8")

    monkeypatch.setattr(main_module, "UI", ui_dir)
    monkeypatch.setattr(gateway_module, "UI", ui_dir)
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing"),
    )

    store = AccountStore(tmp_path / "server")
    admin = store.create_user("admin", "a safe admin password", role="admin")

    class Pool:
        primary_user_id = admin.id
        primary_ui = ui_dir

        async def backend_for(self, user_id):
            return SimpleNamespace(url="http://127.0.0.1:19999", key=user_id)

        async def stop(self, user_id):
            pass

        async def close(self):
            pass

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    main_client = TestClient(main_module.create_app())
    gw_app = create_gateway(store, Pool(), origin="http://localhost", upstream=upstream)

    with TestClient(gw_app, base_url="http://localhost") as gw_client:
        # 1. Start before shell-dist exists -> 503.
        assert main_client.get("/static/shell-dist/shell.js").status_code == 503
        assert gw_client.get("/static/shell-dist/shell.js").status_code == 503

        # 2. Build valid bundle after startup -> immediately serves 200 without restart.
        _source, assets, _manifest = _make_shell_bundle(component, marker="late-built-v1")
        r_main = main_client.get("/static/shell-dist/shell.js")
        r_gw = gw_client.get("/static/shell-dist/shell.js")
        assert r_main.status_code == 200 and "late-built-v1" in r_main.text
        assert r_gw.status_code == 200 and "late-built-v1" in r_gw.text

        # 3. Post-startup tampering -> immediately 503.
        original_js = (assets / "shell.js").read_text(encoding="utf-8")
        (assets / "shell.js").write_text("POST_STARTUP_TAMPERED", encoding="utf-8")
        assert main_client.get("/static/shell-dist/shell.js").status_code == 503
        assert gw_client.get("/static/shell-dist/shell.js").status_code == 503

        # 4. Post-startup symlink replacement -> immediately 503 and never leaks target.
        (assets / "shell.js").unlink()
        (assets / "shell.js").symlink_to(secret)
        sym_main = main_client.get("/static/shell-dist/shell.js")
        sym_gw = gw_client.get("/static/shell-dist/shell.js")
        assert sym_main.status_code == 503
        assert sym_gw.status_code == 503
        assert b"TOP_SECRET_FILE" not in sym_main.content + sym_gw.content

        # 5. Even if shell_assets_root is mocked to return a root with a symlinked target
        # or symlinked root, verified_shell_asset_target blocks it -> 503.
        with monkeypatch.context() as m:
            m.setattr(shell_assets, "shell_assets_root", lambda _root: assets)
            assert main_client.get("/static/shell-dist/shell.js").status_code == 503
            assert gw_client.get("/static/shell-dist/shell.js").status_code == 503
        (assets / "shell.js").unlink()
        (assets / "shell.js").write_text(original_js, encoding="utf-8")
        assert main_client.get("/static/shell-dist/shell.js").status_code == 200


def test_static_and_server_static_block_case_variant_shell_dist_bypass(tmp_path, monkeypatch):
    from app.research_web.multiuser import gateway as gateway_module

    component = tmp_path / "app/research_web"
    ui_dir = component / "ui"
    (ui_dir / "server" / "shell-dist").mkdir(parents=True)
    (ui_dir / "index.html").write_text(
        "<html>Research Workbench · Research</html>", encoding="utf-8"
    )
    (ui_dir / "app.mjs").write_text("const defaultCatalogNames = [];\n", encoding="utf-8")
    (ui_dir / "server" / "session.mjs").write_text("export const ok = true;\n", encoding="utf-8")
    _make_shell_bundle(component, marker="valid-case-marker")
    for asset in ("build.json", "shell.js", "shell.css"):
        (ui_dir / "server" / "shell-dist" / asset).write_text("SERVER_DECOY", encoding="utf-8")

    monkeypatch.setattr(main_module, "UI", ui_dir)
    monkeypatch.setattr(main_module, "ROOT", tmp_path / "data_home")
    monkeypatch.setattr(gateway_module, "UI", ui_dir)
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing"),
    )

    canonical_paths = (
        "/static/shell-dist/build.json",
        "/static/shell-dist/shell.js",
        "/static/shell-dist/shell.css",
    )
    case_prefixes = ("Shell-Dist", "SHELL-DIST", "%53hell-dist")
    case_assets = ("build.json", "shell.js", "shell.css")
    static_case_paths = tuple(
        f"/static/{prefix}/{asset}" for prefix in case_prefixes for asset in case_assets
    )
    gw_case_paths = (
        *static_case_paths,
        *(f"/server-static/{prefix}/{asset}" for prefix in case_prefixes for asset in case_assets),
    )

    def _assert_not_leaked(body: bytes) -> None:
        assert b"valid-case-marker" not in body
        assert b".rwb-shell-root" not in body
        assert b"source_sha256" not in body
        assert b"SERVER_DECOY" not in body

    main_app = main_module.create_app()
    main_client = TestClient(main_app)
    for path in canonical_paths:
        assert main_client.get(path).status_code == 200, path
    for path in static_case_paths:
        resp = main_client.get(path)
        assert resp.status_code == 404, (path, resp.status_code, resp.text)
        assert resp.json() == {"error": {"code": "not_found"}}
        _assert_not_leaked(resp.content)

    port, server, thread = _serve_ephemeral(main_app)
    try:
        for path in canonical_paths:
            status, _ = _raw_http_get(port, path)
            assert status == 200, (path, status)
        for path in static_case_paths:
            status, body = _raw_http_get(port, path)
            assert status == 404, (path, status, body)
            assert json.loads(body) == {"error": {"code": "not_found"}}
            _assert_not_leaked(body)
    finally:
        server.should_exit = True
        thread.join(timeout=5)

    store = AccountStore(tmp_path / "server")
    admin = store.create_user("admin", "a safe admin password", role="admin")

    class Pool:
        primary_user_id = admin.id
        primary_ui = ui_dir

        async def backend_for(self, user_id):
            return SimpleNamespace(url="http://127.0.0.1:19999", key=user_id)

        async def stop(self, user_id):
            pass

        async def close(self):
            pass

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    gw_app = create_gateway(store, Pool(), origin="http://localhost", upstream=upstream)
    with TestClient(gw_app, base_url="http://localhost") as browser:
        for path in canonical_paths:
            assert browser.get(path).status_code == 200, path
        for path in gw_case_paths:
            resp = browser.get(path)
            assert resp.status_code == 404, (path, resp.status_code, resp.text)
            assert resp.json()["error"]["code"] == "not_found"
            _assert_not_leaked(resp.content)
        login = browser.post(
            "/api/server/login",
            json={"username": admin.username, "password": "a safe admin password"},
            headers={"Origin": "http://localhost"},
        )
        assert login.status_code == 200
        for path in gw_case_paths:
            resp = browser.get(path)
            assert resp.status_code == 404, (path, resp.status_code, resp.text)
            assert resp.json()["error"]["code"] == "not_found"
            _assert_not_leaked(resp.content)

    gw_port, gw_server, gw_thread = _serve_ephemeral(gw_app)
    try:
        for path in gw_case_paths:
            status, body = _raw_http_get(gw_port, path, host="localhost")
            assert status == 404, (path, status, body)
            assert json.loads(body)["error"]["code"] == "not_found"
            _assert_not_leaked(body)
    finally:
        gw_server.should_exit = True
        gw_thread.join(timeout=5)


def _make_multichunk_shell_bundle(
    component_root, *, marker: str = "chunk-v1", chunks: dict[str, str] | None = None
):
    source = component_root / shell_assets.SHELL_FRONTEND
    (source / "src").mkdir(parents=True, exist_ok=True)
    (source / "package.json").write_text('{"name":"rwb-ui-shell"}', encoding="utf-8")
    (source / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")
    (source / "src" / "entry.tsx").write_text(
        f"export const SHELL_HEALTH_MARKER = '{marker}';\n", encoding="utf-8"
    )
    assets = component_root / shell_assets.SHELL_ASSET_PATH
    chunks_dir = assets / shell_assets.SHELL_CHUNKS_DIR
    chunks_dir.mkdir(parents=True, exist_ok=True)
    payloads = {
        "shell.js": f"export const marker = '{marker}';\n",
        "shell.css": ".rwb-shell-root { color: var(--text); }\n",
        "THIRD_PARTY_LICENSES.md": f"# Licenses ({marker})\n",
    }
    for name, body in payloads.items():
        (assets / name).write_text(body, encoding="utf-8")
    chunk_map = chunks or {
        "vendor-react-abc12345.js": f"export const vendor = '{marker}';\n",
        "ws-skills-def67890.js": f"export const skills = '{marker}';\n",
    }
    for chunk_name, body in chunk_map.items():
        (chunks_dir / chunk_name).write_text(body, encoding="utf-8")
    manifest = shell_assets.shell_build_manifest(source, assets)
    (assets / shell_assets.SHELL_MANIFEST).write_text(
        json.dumps(manifest, sort_keys=True), encoding="utf-8"
    )
    return source, assets, manifest


@pytest.mark.parametrize(
    ("name", "allowed"),
    [
        ("shell.js", True),
        ("shell.css", True),
        ("THIRD_PARTY_LICENSES.md", True),
        ("build.json", True),
        ("chunks/vendor-react-AbC123_4.js", True),
        ("chunks/ws-skills-01.js", True),
        ("chunks/..js", False),
        ("chunks/../shell.js", False),
        ("chunks/sub/a.js", False),
        ("chunks/.hidden.js", False),
        ("chunks/ws-skills.css", False),
        ("chunks/ws-skills.js.map", False),
        ("chunks/", False),
        ("CHUNKS/ws-skills.js", False),
        ("chunks\\ws-skills.js", False),
    ],
)
def test_shell_asset_name_allowlist_enforces_strict_chunk_security(name, allowed):
    assert shell_assets.is_allowed_shell_asset_name(name) is allowed


def test_multichunk_bundle_verified_served_and_rejects_tamper_traversal_and_symlinks(
    tmp_path, monkeypatch
):
    from app.research_web.multiuser import gateway as gateway_module

    component = tmp_path / "app/research_web"
    ui_dir = component / "ui"
    (ui_dir / "server").mkdir(parents=True)
    (ui_dir / "index.html").write_text(
        "<html>Research Workbench · Research</html>", encoding="utf-8"
    )
    (ui_dir / "app.mjs").write_text("const defaultCatalogNames = [];\n", encoding="utf-8")
    _source, assets, manifest = _make_multichunk_shell_bundle(component, marker="mc-v1")
    assert "chunks/vendor-react-abc12345.js" in manifest["files"]
    assert "chunks/ws-skills-def67890.js" in manifest["files"]

    monkeypatch.setattr(main_module, "UI", ui_dir)
    monkeypatch.setattr(gateway_module, "UI", ui_dir)
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing"),
    )

    store = AccountStore(tmp_path / "server")
    admin = store.create_user("admin", "a safe admin password", role="admin")

    class Pool:
        primary_user_id = admin.id
        primary_ui = ui_dir

        async def backend_for(self, user_id):
            return SimpleNamespace(url="http://127.0.0.1:19999", key=user_id)

        async def stop(self, user_id):
            pass

        async def close(self):
            pass

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200)))
    main_client = TestClient(main_module.create_app())
    gw_app = create_gateway(store, Pool(), origin="http://localhost", upstream=upstream)

    with TestClient(gw_app, base_url="http://localhost") as gw_client:
        for client in (main_client, gw_client):
            resp = client.get("/static/shell-dist/chunks/ws-skills-def67890.js")
            assert resp.status_code == 200
            assert "mc-v1" in resp.text
            assert "javascript" in resp.headers["content-type"]
            assert "script-src 'self'" in resp.headers["content-security-policy"]

            # Missing but syntactically valid chunk name -> 404 not_found when bundle is valid.
            missing = client.get("/static/shell-dist/chunks/missing-chunk.js")
            assert missing.status_code == 404
            assert missing.json()["error"]["code"] == "not_found"

            # Disallowed chunk names / traversal / nested dirs / non-JS -> 404.
            for bad in (
                "/static/shell-dist/chunks/sub/ws-skills-def67890.js",
                "/static/shell-dist/chunks/.hidden.js",
                "/static/shell-dist/chunks/ws-skills.css",
                "/static/shell-dist/chunks/..%2fshell.js",
                "/static/shell-dist/chunks/%2e%2e/shell.js",
            ):
                bad_resp = client.get(bad)
                assert bad_resp.status_code in {403, 404}, (bad, bad_resp.status_code)

        # Tampering any chunk invalidates the entire bundle -> 503.
        chunk_file = assets / "chunks" / "ws-skills-def67890.js"
        original_chunk = chunk_file.read_text(encoding="utf-8")
        chunk_file.write_text("TAMPERED_CHUNK", encoding="utf-8")
        assert main_client.get("/static/shell-dist/chunks/ws-skills-def67890.js").status_code == 503
        assert gw_client.get("/static/shell-dist/chunks/ws-skills-def67890.js").status_code == 503
        assert main_client.get("/static/shell-dist/shell.js").status_code == 503
        chunk_file.write_text(original_chunk, encoding="utf-8")
        assert main_client.get("/static/shell-dist/chunks/ws-skills-def67890.js").status_code == 200

        # Dropping an un-manifested chunk invalidates the bundle -> 503.
        rogue = assets / "chunks" / "rogue-0000.js"
        rogue.write_text("ROGUE", encoding="utf-8")
        assert main_client.get("/static/shell-dist/chunks/rogue-0000.js").status_code == 503
        assert gw_client.get("/static/shell-dist/chunks/rogue-0000.js").status_code == 503
        rogue.unlink()

        # Symlinked chunk file rejected even if shell_assets_root is mocked -> 503 & no leak.
        secret = tmp_path / "secret.js"
        secret.write_text("SECRET_CHUNK_DATA", encoding="utf-8")
        chunk_file.unlink()
        chunk_file.symlink_to(secret)
        assert main_client.get("/static/shell-dist/chunks/ws-skills-def67890.js").status_code == 503
        with monkeypatch.context() as m:
            m.setattr(shell_assets, "shell_assets_root", lambda _root: assets)
            r_main = main_client.get("/static/shell-dist/chunks/ws-skills-def67890.js")
            r_gw = gw_client.get("/static/shell-dist/chunks/ws-skills-def67890.js")
            assert r_main.status_code == 503
            assert r_gw.status_code == 503
            assert b"SECRET_CHUNK_DATA" not in r_main.content + r_gw.content
        chunk_file.unlink()
        chunk_file.write_text(original_chunk, encoding="utf-8")
        assert main_client.get("/static/shell-dist/chunks/ws-skills-def67890.js").status_code == 200
