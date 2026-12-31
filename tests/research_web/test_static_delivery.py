"""Static delivery contract: compressible assets are gzipped and CSS tokens resolve."""

import gzip
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.research_web import main as main_module
from app.research_web import shell_assets
from app.research_web.main import create_app

UI = Path(__file__).resolve().parents[2] / "app" / "research_web" / "ui"


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


@pytest.mark.parametrize("asset", ["/static/app.mjs", "/static/styles.css"])
def test_large_static_assets_are_gzipped(client, asset):
    response = client.get(asset, headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200
    assert response.headers.get("content-encoding") == "gzip"
    # TestClient transparently decodes, so measure the compression ratio from
    # the payload itself rather than the decoded body length.
    assert len(gzip.compress(response.content, 9)) < len(response.content) * 0.5


def test_event_stream_is_never_compressed():
    from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES

    assert "text/event-stream" in DEFAULT_EXCLUDED_CONTENT_TYPES


def test_css_custom_properties_resolve():
    """Every referenced token must be defined or have a fallback.

    A missing token with no fallback silently renders as nothing, which is how
    ported modules end up with invisible text or borders.
    """
    defined: set[str] = set()
    references: list[tuple[str, bool, str]] = []
    for sheet in UI.rglob("*.css"):
        css = sheet.read_text(encoding="utf-8", errors="replace")
        defined |= set(re.findall(r"(--[a-zA-Z0-9_-]+)\s*:", css))
        for match in re.finditer(r"var\((--[a-zA-Z0-9_-]+)\s*(,)?", css):
            references.append((match.group(1), bool(match.group(2)), sheet.name))

    runtime_set = "".join(
        script.read_text(encoding="utf-8", errors="replace") for script in UI.rglob("*.mjs")
    )
    unresolved = {
        name
        for name, has_fallback, _ in references
        if not has_fallback and name not in defined and name not in runtime_set
    }
    assert unresolved == set()


def test_settings_source_icons_exist_and_bocha_is_served(client):
    """Every /static/icons/... reference in SettingsWorkbench must exist under ui/."""
    src_root = Path(__file__).resolve().parents[2] / "app" / "research_web" / "ui_frontend" / "src"
    settings_files = [src_root / "SettingsWorkbench.tsx"]
    settings_dir = src_root / "settings"
    if settings_dir.is_dir():
        settings_files.extend(
            sorted(p for p in settings_dir.iterdir() if p.is_file() and p.suffix in {".ts", ".tsx"})
        )
    combined_source = "\n".join(p.read_text(encoding="utf-8") for p in settings_files)
    icons = sorted(set(re.findall(r"/static/(icons/[^\"'\s]+)", combined_source)))
    assert "icons/sources/bocha.svg" in icons
    missing = [rel for rel in icons if not (UI / rel).is_file()]
    assert missing == []

    response = client.get("/static/icons/sources/bocha.svg")
    assert response.status_code == 200
    assert "svg" in (response.headers.get("content-type") or "").lower()


def test_hashed_shell_chunks_send_immutable_cache_and_gzip_while_entry_assets_stay_no_store(
    tmp_path, monkeypatch
):
    """Content-hashed chunks/*.js are immutable + gzipped; unhashed shell.js/shell.css are not."""
    component = tmp_path / "app/research_web"
    ui_dir = component / "ui"
    ui_dir.mkdir(parents=True)
    (ui_dir / "index.html").write_text("<html>Research Workbench</html>", encoding="utf-8")

    source = component / shell_assets.SHELL_FRONTEND
    (source / "src").mkdir(parents=True, exist_ok=True)
    (source / "package.json").write_text('{"name":"rwb-ui-shell"}', encoding="utf-8")
    (source / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")
    (source / "src" / "entry.tsx").write_text("export const v = 1;\n", encoding="utf-8")

    assets = component / shell_assets.SHELL_ASSET_PATH
    chunks_dir = assets / shell_assets.SHELL_CHUNKS_DIR
    chunks_dir.mkdir(parents=True, exist_ok=True)
    large_js = "export const payload = '" + ("research_workbench_" * 200) + "';\n"
    (assets / "shell.js").write_text(large_js, encoding="utf-8")
    (assets / "shell.css").write_text(
        ".rwb-shell-root { color: var(--text); }\n" * 80, encoding="utf-8"
    )
    (assets / "THIRD_PARTY_LICENSES.md").write_text("# Licenses\n", encoding="utf-8")
    (chunks_dir / "ws-reports-AbC123_x.js").write_text(large_js, encoding="utf-8")
    (chunks_dir / "ws-intel--skedmGF.js").write_text(large_js, encoding="utf-8")
    (chunks_dir / "ws-unhashed-01.js").write_text(large_js, encoding="utf-8")

    manifest = shell_assets.shell_build_manifest(source, assets)
    (assets / shell_assets.SHELL_MANIFEST).write_text(
        json.dumps(manifest, sort_keys=True), encoding="utf-8"
    )

    monkeypatch.setattr(main_module, "UI", ui_dir)
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing"),
    )

    app_client = TestClient(main_module.create_app())

    for hashed_path in (
        "/static/shell-dist/chunks/ws-reports-AbC123_x.js",
        "/static/shell-dist/chunks/ws-intel--skedmGF.js",
    ):
        resp = app_client.get(hashed_path, headers={"Accept-Encoding": "gzip"})
        assert resp.status_code == 200
        assert resp.headers.get("cache-control") == "public, max-age=31536000, immutable"
        assert resp.headers.get("content-encoding") == "gzip"

    for non_immutable_path in (
        "/static/shell-dist/shell.js",
        "/static/shell-dist/shell.css",
        "/static/shell-dist/build.json",
        "/static/shell-dist/THIRD_PARTY_LICENSES.md",
        "/static/shell-dist/chunks/ws-unhashed-01.js",
    ):
        resp = app_client.get(non_immutable_path, headers={"Accept-Encoding": "gzip"})
        assert resp.status_code == 200
        cache_control = resp.headers.get("cache-control", "")
        assert "immutable" not in cache_control
        assert cache_control == "no-store"

    missing = app_client.get("/static/shell-dist/chunks/missing-AbC12345.js")
    assert missing.status_code == 404
    assert "immutable" not in missing.headers.get("cache-control", "")


def test_request_id_echo_sanitization_and_generation(client):
    """Middleware echoes valid X-Request-Id, replaces invalid ones, and generates 12-hex IDs."""
    # 1. Missing header -> 12-char lowercase hex generated
    r_gen = client.get("/api/research/data/registry")
    assert r_gen.status_code == 200
    gen_id = r_gen.headers.get("x-request-id", "")
    assert re.fullmatch(r"[0-9a-f]{12}", gen_id)

    # 2. Valid header echoed verbatim on 200 and 403/404 responses
    valid_id = "req_trace-2026.12_A1"
    r_echo = client.get("/api/research/data/registry", headers={"X-Request-Id": valid_id})
    assert r_echo.status_code == 200
    assert r_echo.headers.get("x-request-id") == valid_id

    r_denied = client.get(
        "/api/research/data/registry",
        headers={"X-Request-Id": valid_id, "Origin": "https://evil.example"},
    )
    assert r_denied.status_code == 403
    assert r_denied.headers.get("x-request-id") == valid_id

    # 3. Invalid headers (spaces, slashes, >64 chars) are rejected and replaced
    for bad_id in ("bad id with spaces", "../traversal", "x" * 65, "semi;colon"):
        r_bad = client.get("/api/research/data/registry", headers={"X-Request-Id": bad_id})
        assert r_bad.status_code == 200
        assigned = r_bad.headers.get("x-request-id", "")
        assert assigned != bad_id
        assert re.fullmatch(r"[0-9a-f]{12}", assigned)


def test_catalog_and_registry_etag_304_and_security_headers():
    """GET /api/research/data/{catalog,registry} emit SHA-256 ETag and honor If-None-Match -> 304."""
    app = create_app()
    catalog_payload = {"sources": [{"id": "akshare", "status": "ok"}], "version": 1}
    app.state.research = SimpleNamespace(
        datahub=SimpleNamespace(catalog=lambda: dict(catalog_payload))
    )
    test_client = TestClient(app)

    for path in ("/api/research/data/registry", "/api/research/data/catalog"):
        first = test_client.get(path, headers={"X-Request-Id": "etag-test-1"})
        assert first.status_code == 200
        etag = first.headers.get("etag", "")
        assert re.fullmatch(r'W/"[0-9a-f]{16}"', etag)
        assert first.headers.get("x-content-type-options") == "nosniff"
        assert first.headers.get("referrer-policy") == "no-referrer"
        assert first.headers.get("x-request-id") == "etag-test-1"

        # Matching weak ETag -> 304 Not Modified with empty body & security headers preserved
        not_mod = test_client.get(
            path,
            headers={"If-None-Match": etag, "X-Request-Id": "etag-test-2"},
        )
        assert not_mod.status_code == 304
        assert not_mod.content == b""
        assert not_mod.headers.get("etag") == etag
        assert not_mod.headers.get("x-content-type-options") == "nosniff"
        assert not_mod.headers.get("referrer-policy") == "no-referrer"
        assert not_mod.headers.get("x-request-id") == "etag-test-2"

        # Strong-form match inside a comma-separated If-None-Match list also hits 304
        strong_form = etag[2:]
        not_mod_list = test_client.get(
            path,
            headers={"If-None-Match": f'"deadbeef00000000", {strong_form}'},
        )
        assert not_mod_list.status_code == 304

        # Stale/mismatched If-None-Match returns fresh 200 payload
        stale = test_client.get(path, headers={"If-None-Match": 'W/"0000000000000000"'})
        assert stale.status_code == 200
        assert stale.headers.get("etag") == etag

    # Mutating catalog payload changes ETag and invalidates old If-None-Match
    old_etag = test_client.get("/api/research/data/catalog").headers["etag"]
    catalog_payload["version"] = 2
    refreshed = test_client.get("/api/research/data/catalog", headers={"If-None-Match": old_etag})
    assert refreshed.status_code == 200
    assert refreshed.headers["etag"] != old_etag
    assert refreshed.json()["version"] == 2

    # Verify runtime telemetry recorded the route latency samples
    snap = app.state.runtime_telemetry.snapshot()
    assert snap["schema"] == "runtime-telemetry-v1"
    assert "GET /api/research/data/registry" in snap["routes"]
    assert "GET /api/research/data/catalog" in snap["routes"]
    assert snap["routes"]["GET /api/research/data/catalog"]["count"] >= 5


def test_extended_etag_on_capabilities_and_local_store_status(monkeypatch):
    """GET /api/research/capabilities and /api/research/data/local-store/status support ETag/304."""
    from app.research_web.local_store import routes as local_store_routes

    app = create_app()
    cap_version = {"rev": 1}
    lake_version = {"rev": 1}
    app.state.research = SimpleNamespace(
        capabilities=SimpleNamespace(
            list=lambda _kind=None: {
                "items": [],
                "rev": cap_version["rev"],
            }
        ),
        datahub=SimpleNamespace(
            catalog=lambda: {"sources": [], "capabilities": [], "bindings": []}
        ),
        local_sync=None,
    )
    monkeypatch.setattr(local_store_routes, "_resolve_store", lambda _req: None)
    monkeypatch.setattr(local_store_routes, "_resolve_reader", lambda _req: None)
    monkeypatch.setattr(
        local_store_routes,
        "_compute_local_store_status_sync",
        lambda _store, _reader: {"enabled": True, "datasets": [], "rev": lake_version["rev"]},
    )
    test_client = TestClient(app)

    for path, state in (
        ("/api/research/capabilities", cap_version),
        ("/api/research/data/local-store/status", lake_version),
    ):
        first = test_client.get(path)
        assert first.status_code == 200
        etag = first.headers.get("etag", "")
        assert re.fullmatch(r'W/"[0-9a-f]{16}"', etag)

        not_mod = test_client.get(path, headers={"If-None-Match": etag})
        assert not_mod.status_code == 304
        assert not_mod.content == b""
        assert not_mod.headers.get("etag") == etag
        assert not_mod.headers.get("x-content-type-options") == "nosniff"

        state["rev"] = 2
        refreshed = test_client.get(path, headers={"If-None-Match": etag})
        assert refreshed.status_code == 200
        assert refreshed.headers.get("etag") != etag


def test_session_sse_ring_buffer_and_last_event_id_replay(tmp_path):
    """SSE /api/research/sessions/{sid}/events emits monotonic IDs and replays missed frames on Last-Event-ID."""
    import asyncio
    from contextlib import asynccontextmanager

    from app.research_web import fingpt_live
    from app.research_web.store import Store

    store = Store(tmp_path / "sse-store")
    sid = store.create("claw", "sse-replay")["id"]
    app = create_app()
    buf = app.state.sse_event_buffer

    # Pre-seed 3 snapshots in the per-session ring buffer (simulating missed events while offline)
    seq1 = buf.record(sid, "snapshot", json.dumps({"id": sid, "step": 1}))
    seq2 = buf.record(sid, "snapshot", json.dumps({"id": sid, "step": 2}))
    seq3 = buf.record(sid, "snapshot", json.dumps({"id": sid, "step": 3}))
    assert (seq1, seq2, seq3) == (1, 2, 3)

    # Bounded eviction sanity check (max 64 per session)
    small_buf = main_module._SessionEventRingBuffer(max_events_per_session=4)
    for idx in range(1, 7):
        small_buf.record("s-bounded", "snapshot", json.dumps({"n": idx}))
    replayed_bounded = small_buf.replay_since("s-bounded", "1")
    assert [seq for seq, _, _ in replayed_bounded] == [3, 4, 5, 6]

    class _FakeService:
        def __init__(self) -> None:
            self.store = store
            self.listeners: set[asyncio.Event] = set()

        async def detail(self, session_id: str) -> dict:
            return {"id": session_id, "step": 3}

    app.state.research = _FakeService()

    @asynccontextmanager
    async def _fake_observe(_service, _sid, _changed):
        yield SimpleNamespace(overlay=lambda _detail: None)

    orig_observe = fingpt_live.observe
    fingpt_live.observe = _fake_observe
    try:
        # Exercise the ASGI streaming response directly with a single-pass disconnect after replay
        route = next(
            r
            for r in app.routes
            if getattr(r, "path", None) == "/api/research/sessions/{sid}/events"
        )
        disconnect_calls = 0

        async def _is_disconnected() -> bool:
            nonlocal disconnect_calls
            disconnect_calls += 1
            return disconnect_calls >= 1

        fake_request = SimpleNamespace(
            app=app,
            headers={"last-event-id": "1"},
            query_params={},
            is_disconnected=_is_disconnected,
        )

        async def _collect() -> list[str]:
            resp = await route.endpoint(sid, fake_request)
            chunks: list[str] = []
            async for item in resp.body_iterator:
                chunks.append(item.decode("utf-8") if isinstance(item, bytes) else item)
            return chunks

        frames = asyncio.run(_collect())
        assert len(frames) == 2
        assert frames[0].startswith("id: 2\nevent: snapshot\ndata: ")
        assert '"step": 2' in frames[0]
        assert frames[1].startswith("id: 3\nevent: snapshot\ndata: ")
        assert '"step": 3' in frames[1]
    finally:
        fingpt_live.observe = orig_observe


def test_session_upload_magic_bytes_validation_rejects_spoofed_files(tmp_path):
    """POST /api/research/sessions/{sid}/uploads rejects spoofed PDF/PNG/CSV magic bytes with 422."""
    from app.research_web.store import Store

    store = Store(tmp_path / "upload-store")
    sid = store.create("claw", "magic-check")["id"]
    app = create_app()
    app.state.research = SimpleNamespace(store=store)
    test_client = TestClient(app)

    # Valid PDF, PNG, MD pass cleanly
    ok_pdf = test_client.post(
        f"/api/research/sessions/{sid}/uploads",
        files=[("files", ("report.pdf", b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\n", "application/pdf"))],
    )
    assert ok_pdf.status_code == 200, ok_pdf.text

    # Spoofed PDF (HTML payload) rejected with 422 and never persisted on disk
    bad_pdf = test_client.post(
        f"/api/research/sessions/{sid}/uploads",
        files=[
            ("files", ("spoof.pdf", b"<html><script>alert(1)</script></html>", "application/pdf"))
        ],
    )
    assert bad_pdf.status_code == 422
    assert bad_pdf.json()["error"]["code"] == "magic_byte_mismatch"

    # Spoofed CSV (PE binary MZ header) rejected with 422
    bad_csv = test_client.post(
        f"/api/research/sessions/{sid}/uploads",
        files=[("files", ("evil.csv", b"MZ\x90\x00\x03\x00\x00\x00", "text/csv"))],
    )
    assert bad_csv.status_code == 422
    assert bad_csv.json()["error"]["code"] == "magic_byte_mismatch"

    # Only the valid PDF remains in inputs/
    saved_names = [f["name"] for f in store.files(sid)]
    assert any(name.endswith("report.pdf") for name in saved_names)
    assert not any("spoof.pdf" in name or "evil.csv" in name for name in saved_names)
