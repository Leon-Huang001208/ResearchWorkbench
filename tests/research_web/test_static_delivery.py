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
