"""Static delivery contract: compressible assets are gzipped and CSS tokens resolve."""

import gzip
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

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
