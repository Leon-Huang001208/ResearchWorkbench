"""Offline unit & contract tests for the shared External Harness Registry."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.harness_registry import (
    BUILTIN_HARNESSES,
    FIRST_CLASS_FINGPT_IDS,
    HarnessAccessDenied,
    HarnessRegistryError,
    HarnessRegistryService,
    create_router,
    discovery,
    is_external_harness_allowed,
    require_external_harness_access,
    resolve_harness_for_fingpt,
)
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError


class _NativeStub:
    async def rpc(self, method, _payload):
        if method == "host.describe":
            return {"version": "fixture", "provider": "fixture", "cwd": None}
        if method == "credentials.describe":
            return {"credentials": {}}
        return {"items": [], "entries": [], "skills": [], "accepted": True}

    async def history(self, _sid):
        return []

    async def close(self):
        return None

    async def frames(self, _channel):
        yield {"type": "connected", "channel": _channel}
        await asyncio.Event().wait()


@pytest.fixture(autouse=True)
def _clean_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.delenv("RWB_EXTERNAL_HARNESS_DISABLED", raising=False)
    monkeypatch.delenv("RWB_EXTERNAL_HARNESS_ENABLED", raising=False)
    monkeypatch.delenv("DSH_HOME", raising=False)
    empty_home = tmp_path / "empty-home"
    empty_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HOME", str(empty_home))
    discovery.clear_model_discovery_cache()
    yield
    discovery.clear_model_discovery_cache()


def _make_harness_app(tmp_path: Path) -> tuple[TestClient, HarnessRegistryService]:
    svc = HarnessRegistryService(tmp_path / "state")
    app = FastAPI()

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    app.include_router(create_router(service_override=svc))
    return TestClient(app), svc


def _make_executable(path: Path, version_text: str = "mock-cli 1.2.3") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"#!{sys.executable}\n" "import sys\n" f"print({version_text!r})\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def test_builtin_catalog_first_class_and_workbuddy_exclusion(tmp_path: Path) -> None:
    client, _svc = _make_harness_app(tmp_path)

    # Default GET /api/research/harnesses returns FinGPT-supported harnesses only
    res = client.get("/api/research/harnesses")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["allowed"] is True
    assert data["access_allowed"] is True
    assert data["scope"] == "fingpt"
    ids = {item["id"] for item in data["items"]}

    # All 4 first-class FinGPT harnesses + extensible CLIs present
    assert set(FIRST_CLASS_FINGPT_IDS).issubset(ids)
    assert {"builtin-opencode", "builtin-openclaw", "builtin-hermes"}.issubset(ids)

    # WorkBuddy, Claude Desktop, Ollama, and T3 Code MUST NEVER appear in FinGPT scope
    assert "builtin-workbuddy" not in ids
    assert "builtin-claude-desktop" not in ids
    assert "builtin-ollama" not in ids
    assert all("workbuddy" not in item["id"].lower() for item in data["items"])
    assert all("t3" not in item["id"].lower() for item in data["items"])

    # ?fingpt_only=true alias matches default scope=fingpt
    alias_res = client.get("/api/research/harnesses?fingpt_only=true")
    assert alias_res.status_code == 200
    assert {it["id"] for it in alias_res.json()["items"]} == ids

    # Check adapter_type & tier metadata for the 4 first-class harnesses
    by_id = {item["id"]: item for item in data["items"]}
    assert by_id["builtin-codex"]["adapter_type"] == "codex"
    assert by_id["builtin-claude"]["adapter_type"] == "claude_code"
    assert by_id["builtin-agy"]["adapter_type"] == "antigravity"
    assert by_id["builtin-external-dsh"]["name"] == "DeepSeek Harness"
    assert by_id["builtin-external-dsh"]["command"] == "dsh"
    assert by_id["builtin-external-dsh"]["args"] == ["--profile", "headless", "--json", "-"]
    assert by_id["builtin-external-dsh"]["adapter_type"] == "external_dsh"
    assert by_id["builtin-external-dsh"]["kind"] == "external_dsh"
    assert by_id["builtin-external-dsh"]["is_managed_builtin_dsh"] is False
    for hid in FIRST_CLASS_FINGPT_IDS:
        assert by_id[hid]["tier"] == "first_class"
        assert by_id[hid]["fingpt_supported"] is True

    # scope=all exposes WorkBuddy & Claude Desktop explicitly marked fingpt_supported=False
    all_res = client.get("/api/research/harnesses?scope=all")
    assert all_res.status_code == 200
    all_by_id = {item["id"]: item for item in all_res.json()["items"]}
    assert all_by_id["builtin-workbuddy"]["fingpt_supported"] is False
    assert all_by_id["builtin-workbuddy"]["reports_supported"] is True
    assert all_by_id["builtin-claude-desktop"]["fingpt_supported"] is False
    assert all_by_id["builtin-ollama"]["fingpt_supported"] is False
    assert len(BUILTIN_HARNESSES) == len(all_by_id)


def test_zero_hardcoded_fake_models_on_clean_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Even when CLIs are installed, an empty $HOME with no local config/cache
    # MUST return models == [] and default_model == "" (zero fabricated defaults).
    fake_bin = tmp_path / "clean-bin"
    for name in ("codex", "claude", "dsh", "opencode", "openclaw", "hermes-agent"):
        _make_executable(fake_bin / name, f"{name} 1.0.0")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(discovery, "EXTRA_BIN_DIRS", (fake_bin,))

    client, _svc = _make_harness_app(tmp_path)
    res = client.get("/api/research/harnesses?scope=all")
    assert res.status_code == 200, res.text

    stale_fakes = {
        "gpt-5.4",
        "gpt-5.3-codex",
        "o3",
        "o4-mini",
        "claude-sonnet-4-6",
        "claude-opus-4-6",
        "claude-haiku-4-5",
        "gemini-2.5-pro",
        "gemini-2.5-flash",
    }
    for item in res.json()["items"]:
        assert item["models"] == [], f"{item['id']} leaked hardcoded models: {item['models']}"
        assert item["default_model"] == ""
        assert stale_fakes.isdisjoint(set(item["models"]))


def test_dynamic_local_model_discovery_and_zero_secret_leakage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "user-home"
    fake_bin = tmp_path / "user-bin"
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(discovery, "EXTRA_BIN_DIRS", (fake_bin,))

    # Install mock CLI executables
    for name in ("codex", "claude", "opencode", "openclaw", "hermes-agent"):
        _make_executable(fake_bin / name, f"{name} 2.0.0")

    # Mock `agy` supporting both `--version` and `models`
    agy_bin = fake_bin / "agy"
    agy_bin.parent.mkdir(parents=True, exist_ok=True)
    agy_bin.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "if len(sys.argv) > 1 and sys.argv[1] == 'models':\n"
        "    print('gemini-4-neon-high\\tGemini Neon (High)')\n"
        "    print('claude-opus-5-5-high\\tClaude Opus 5.5 (High)')\n"
        "else:\n"
        "    print('agy 1.6.3')\n",
        encoding="utf-8",
    )
    agy_bin.chmod(agy_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # 1) Codex config.toml + model_catalog_json (hiding visibility="hide")
    codex_dir = fake_home / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    catalog_file = codex_dir / "custom-models.json"
    catalog_file.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "slug": "gpt-6.3-astra",
                        "display_name": "GPT-6.3-Astra",
                        "visibility": "list",
                    },
                    {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "visibility": "list"},
                    {"slug": "secret-hidden", "display_name": "Hidden", "visibility": "hide"},
                ]
            }
        ),
        encoding="utf-8",
    )
    (codex_dir / "config.toml").write_text(
        f'model = "codex/gpt-6.3-astra"\n'
        f'model_catalog_json = "{catalog_file}"\n'
        "[model_providers.custom]\n"
        'api_key = "sk-do-not-leak-codex"\n',
        encoding="utf-8",
    )

    # 2) Claude settings.json with allowlisted model env vars + decoy API secrets
    claude_dir = fake_home / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    (claude_dir / "settings.json").write_text(
        json.dumps(
            {
                "env": {
                    "ANTHROPIC_API_KEY": "sk-do-not-leak-claude",
                    "ANTHROPIC_AUTH_TOKEN": "tok-do-not-leak-claude",
                    "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5",
                    "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-opus-5",
                    "ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-haiku-5-5",
                },
                "modelSettings": {
                    "claude-fable-5": {"autoCompactWindow": "auto"},
                },
            }
        ),
        encoding="utf-8",
    )

    # 3) OpenCode config with decoy key
    opencode_dir = fake_home / ".config" / "opencode"
    opencode_dir.mkdir(parents=True, exist_ok=True)
    (opencode_dir / "opencode.json").write_text(
        json.dumps(
            {
                "model": "volcengine-plan/glm-5.1",
                "provider": {
                    "volcengine-plan": {
                        "options": {"apiKey": "sk-do-not-leak-opencode"},
                        "models": {
                            "glm-5.1": {"name": "GLM 5.1"},
                            "kimi-k2.6": {"name": "Kimi K2.6"},
                        },
                    },
                    "deepseek": {"models": {"deepseek-flash": {}}},
                },
            }
        ),
        encoding="utf-8",
    )

    # 4) OpenClaw config
    openclaw_dir = fake_home / ".openclaw"
    openclaw_dir.mkdir(parents=True, exist_ok=True)
    (openclaw_dir / "openclaw.json").write_text(
        json.dumps(
            {
                "gateway": {"token": "tok-do-not-leak-openclaw"},
                "agents": {
                    "defaults": {
                        "model": {"primary": "volcengine-plan/doubao-seed-2.0-lite"},
                        "models": {
                            "volcengine-plan/doubao-seed-2.0-lite": {},
                            "volcengine-plan/doubao-seed-2.0-pro": {},
                        },
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    # 5) Hermes config.yaml
    hermes_dir = fake_home / ".hermes"
    hermes_dir.mkdir(parents=True, exist_ok=True)
    (hermes_dir / "config.yaml").write_text(
        "model:\n"
        "  default: anthropic/claude-opus-4.6\n"
        "  api_key: sk-do-not-leak-hermes\n"
        "fallback_models:\n"
        "  - deepseek/deepseek-v4\n",
        encoding="utf-8",
    )

    # 6) DeepSeek Harness (dsh): real binary + profiles/*/cordis.patch.yml + dump-config + decoy .credentials.yaml
    dsh_bin = fake_bin / "dsh"
    dsh_bin.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "if '--dump-config' in sys.argv:\n"
        "    print('- id: agent-default-model\\n  disabled: !!js \"!ctx\"\\n  config:\\n    model: deepseek-flash\\n')\n"
        "else:\n"
        "    print('0.3.0-rc.4')\n",
        encoding="utf-8",
    )
    dsh_bin.chmod(dsh_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    dsh_home = fake_home / ".dsh"
    (dsh_home / "profiles" / "desktop").mkdir(parents=True, exist_ok=True)
    (dsh_home / "profiles" / "desktop" / "cordis.patch.yml").write_text(
        "- id: llm-deepseek\n"
        "  name: '@deepseek-ai/dsh-llm-deepseek-api-key'\n"
        "  config:\n"
        "    apiKey: sk-do-not-leak-dsh-profile\n"
        "    models:\n"
        "      - id: deepseek-flash\n"
        "        name: DeepSeek-V4.1-Flash\n"
        "      - id: deepseek-v4-pro\n"
        "        name: DeepSeek-V4-Pro\n",
        encoding="utf-8",
    )
    # Decoy .credentials.yaml MUST NEVER be read or leaked
    cred_file = dsh_home / ".credentials.yaml"
    cred_file.write_text(
        "deepseek:\n  apiKey: sk-do-not-leak-dsh-credentials\n  model: fake-secret-model\n",
        encoding="utf-8",
    )
    cred_file.chmod(0o000)

    client, _svc = _make_harness_app(tmp_path)

    # Probe agy to populate real CLI models synchronously & persist disk cache
    probe_agy = client.post("/api/research/harnesses/builtin-agy/probe")
    assert probe_agy.status_code == 200, probe_agy.text
    agy_item = probe_agy.json()["item"]
    assert agy_item["models"] == ["gemini-4-neon", "claude-opus-5-5"]
    assert agy_item["model_labels"]["gemini-4-neon"] == "Gemini Neon"
    assert agy_item["model_discovery_source"] == "agy_cli"

    # Full listing returns real discovered models for every installed CLI with zero secret leakage
    try:
        res = client.get("/api/research/harnesses?fingpt_only=true")
    finally:
        cred_file.chmod(0o600)
    assert res.status_code == 200, res.text
    raw_text = res.text
    assert "do-not-leak" not in raw_text
    assert "fake-secret-model" not in raw_text

    by_id = {it["id"]: it for it in res.json()["items"]}
    assert by_id["builtin-external-dsh"]["available"] is True
    assert by_id["builtin-external-dsh"]["status"] == "ready"
    assert by_id["builtin-external-dsh"]["executable_path"] == str(dsh_bin)
    assert by_id["builtin-external-dsh"]["default_model"] == "deepseek-flash"
    assert by_id["builtin-external-dsh"]["models"] == ["deepseek-flash", "deepseek-v4-pro"]
    assert by_id["builtin-external-dsh"]["model_labels"]["deepseek-v4-pro"] == "DeepSeek-V4-Pro"
    assert by_id["builtin-codex"]["default_model"] == "codex/gpt-6.3-astra"
    assert by_id["builtin-codex"]["models"] == [
        "codex/gpt-6.3-astra",
        "gpt-6.3-astra",
        "gpt-6.2-sol",
    ]
    assert "secret-hidden" not in by_id["builtin-codex"]["models"]

    assert by_id["builtin-claude"]["models"] == [
        "claude-sonnet-5",
        "claude-opus-5",
        "claude-haiku-5-5",
        "claude-fable-5",
    ]
    assert by_id["builtin-agy"]["models"] == ["gemini-4-neon", "claude-opus-5-5"]
    assert by_id["builtin-opencode"]["default_model"] == "volcengine-plan/glm-5.1"
    assert by_id["builtin-opencode"]["models"] == [
        "volcengine-plan/glm-5.1",
        "volcengine-plan/kimi-k2.6",
        "deepseek/deepseek-flash",
    ]
    assert by_id["builtin-openclaw"]["default_model"] == "volcengine-plan/doubao-seed-2.0-lite"
    assert by_id["builtin-openclaw"]["models"] == [
        "volcengine-plan/doubao-seed-2.0-lite",
        "volcengine-plan/doubao-seed-2.0-pro",
    ]
    assert by_id["builtin-hermes"]["default_model"] == "anthropic/claude-opus-4.6"
    assert by_id["builtin-hermes"]["models"] == [
        "anthropic/claude-opus-4.6",
        "deepseek/deepseek-v4",
    ]

    # Adding user custom_models merges with discovered models without overwriting them
    upd = client.put(
        "/api/research/harnesses/builtin-codex",
        json={"custom_models": ["my-custom-codex-model"]},
    )
    assert upd.status_code == 200
    assert upd.json()["item"]["models"] == [
        "codex/gpt-6.3-astra",
        "gpt-6.3-astra",
        "gpt-6.2-sol",
        "my-custom-codex-model",
    ]


def test_discovery_extra_bin_dirs_and_missing_binary_graceful(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin = tmp_path / "fake-local-bin"
    codex_bin = _make_executable(fake_bin / "codex", "codex-cli 0.99.0")
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(discovery, "EXTRA_BIN_DIRS", (fake_bin,))

    client, svc = _make_harness_app(tmp_path)
    res = client.get("/api/research/harnesses?fingpt_only=true")
    assert res.status_code == 200
    by_id = {it["id"]: it for it in res.json()["items"]}

    assert by_id["builtin-codex"]["available"] is True
    assert by_id["builtin-codex"]["status"] == "ready"
    assert by_id["builtin-codex"]["executable_path"] == str(codex_bin)
    assert by_id["builtin-codex"]["resolved_command"] == str(codex_bin)

    # Missing binaries fail gracefully with status="not_installed"
    assert by_id["builtin-claude"]["available"] is False
    assert by_id["builtin-claude"]["status"] == "not_installed"
    assert by_id["builtin-agy"]["available"] is False
    assert by_id["builtin-agy"]["status"] == "not_installed"

    # Live probe succeeds for installed fake codex & caches last_probe
    probe_ok = client.post("/api/research/harnesses/builtin-codex/probe")
    assert probe_ok.status_code == 200, probe_ok.text
    probe_payload = probe_ok.json()
    assert probe_payload["available"] is True
    assert probe_payload["probe"]["available"] is True
    assert probe_payload["probe"]["version"] == "codex-cli 0.99.0"
    assert probe_payload["item"]["last_probe"]["version"] == "codex-cli 0.99.0"

    # Live probe for missing binary returns not_installed cleanly
    probe_miss = client.post("/api/research/harnesses/builtin-claude/probe")
    assert probe_miss.status_code == 200
    assert probe_miss.json()["available"] is False
    assert probe_miss.json()["status"] == "not_installed"

    # Resolve ready harness succeeds; resolving missing harness raises 409 when require_ready=True
    spec = svc.resolve_for_fingpt("builtin-codex", model="gpt-5.4")
    assert spec.harness_id == "builtin-codex"
    assert spec.adapter == "codex"
    assert spec.executable_path == str(codex_bin)
    assert spec.model == "gpt-5.4"

    with pytest.raises(HarnessRegistryError) as exc:
        svc.resolve_for_fingpt("builtin-claude", require_ready=True)
    assert exc.value.status == 409
    assert exc.value.code == "harness_unavailable"


def test_external_dsh_cli_http_and_ws_configuration_and_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Isolate PATH so default `dsh` binary is absent at start
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(discovery, "EXTRA_BIN_DIRS", ())
    client, svc = _make_harness_app(tmp_path)

    # Absent `dsh` binary with no endpoint_url -> status="not_installed"
    initial = client.get("/api/research/harnesses/builtin-external-dsh")
    assert initial.status_code == 200
    assert initial.json()["name"] == "DeepSeek Harness"
    assert initial.json()["status"] == "not_installed"
    assert initial.json()["available"] is False
    assert initial.json()["is_managed_builtin_dsh"] is False

    probe_missing = client.post("/api/research/harnesses/builtin-external-dsh/probe")
    assert probe_missing.status_code == 200
    assert probe_missing.json()["status"] == "not_installed"
    assert probe_missing.json()["available"] is False

    # Clearing both command & endpoint_url -> status="unconfigured"
    cleared = client.put(
        "/api/research/harnesses/builtin-external-dsh",
        json={"command": "", "endpoint_url": "", "transport": ""},
    )
    assert cleared.status_code == 200
    assert cleared.json()["item"]["status"] == "unconfigured"
    assert cleared.json()["item"]["available"] is False

    probe_unconf = client.post("/api/research/harnesses/builtin-external-dsh/probe")
    assert probe_unconf.status_code == 200
    assert probe_unconf.json()["status"] == "unconfigured"
    assert probe_unconf.json()["available"] is False

    # Reject invalid endpoint scheme
    bad = client.put(
        "/api/research/harnesses/builtin-external-dsh",
        json={"endpoint_url": "ftp://127.0.0.1:9999/dsh"},
    )
    assert bad.status_code == 422

    # 1) Configure External DSH via real local HTTP endpoint + secret token
    class _HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok": true}')

        def log_message(self, format, *args):
            return None

    server = HTTPServer(("127.0.0.1", 0), _HealthHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        upd_http = client.put(
            "/api/research/harnesses/builtin-external-dsh",
            json={
                "endpoint_url": f"http://127.0.0.1:{port}/health",
                "auth_token": "ext-dsh-secret-token",
                "default_model": "dsh-pro-v1",
                "custom_models": ["dsh-pro-v1", "dsh-fast-v1"],
            },
        )
        assert upd_http.status_code == 200, upd_http.text
        item = upd_http.json()["item"]
        assert item["available"] is True
        assert item["status"] == "ready"
        assert item["transport"] == "http"
        assert item["has_secret"] is True
        assert "ext-dsh-secret-token" not in upd_http.text
        assert item["default_model"] == "dsh-pro-v1"
        assert "dsh-fast-v1" in item["models"]

        probe_http = client.post("/api/research/harnesses/builtin-external-dsh/probe")
        assert probe_http.status_code == 200
        assert probe_http.json()["available"] is True
        assert probe_http.json()["version"] == "HTTP 200"

        spec = resolve_harness_for_fingpt(svc, "builtin-external-dsh")
        assert spec.transport == "http"
        assert spec.endpoint_url == f"http://127.0.0.1:{port}/health"
        assert spec.auth_token == "ext-dsh-secret-token"
        assert spec.model == "dsh-pro-v1"
    finally:
        server.shutdown()
        server.server_close()

    # 2) Configure External DSH via WS endpoint (offline loopback TCP probe)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    ws_port = sock.getsockname()[1]
    try:
        upd_ws = client.put(
            "/api/research/harnesses/builtin-external-dsh",
            json={"endpoint_url": f"ws://127.0.0.1:{ws_port}/stream", "transport": "ws"},
        )
        assert upd_ws.status_code == 200, upd_ws.text
        assert upd_ws.json()["item"]["transport"] == "ws"

        probe_ws = client.post("/api/research/harnesses/builtin-external-dsh/probe")
        assert probe_ws.status_code == 200
        assert probe_ws.json()["available"] is True
    finally:
        sock.close()

    # 3) Configure External DSH via CLI command
    dsh_bin = _make_executable(tmp_path / "bin" / "external-dsh", "external-dsh 2.0.1")
    upd_cli = client.put(
        "/api/research/harnesses/builtin-external-dsh",
        json={"endpoint_url": "", "command": str(dsh_bin), "args": ["--json"], "transport": "cli"},
    )
    assert upd_cli.status_code == 200, upd_cli.text
    assert upd_cli.json()["item"]["transport"] == "cli"
    assert upd_cli.json()["item"]["executable_path"] == str(dsh_bin)

    probe_cli = client.post("/api/research/harnesses/builtin-external-dsh/probe")
    assert probe_cli.status_code == 200
    assert probe_cli.json()["available"] is True
    assert probe_cli.json()["version"] == "external-dsh 2.0.1"


def test_custom_cli_crud_model_catalog_and_t3_workbuddy_guard(tmp_path: Path) -> None:
    client, svc = _make_harness_app(tmp_path)
    custom_bin = _make_executable(tmp_path / "bin" / "my-harness", "my-harness 3.0")

    # Create custom local_cli harness
    create_res = client.post(
        "/api/research/harnesses",
        json={
            "name": "My Research CLI",
            "kind": "local_cli",
            "command": str(custom_bin),
            "args": ["--stream", "{prompt}"],
            "default_model": "my-model-v1",
            "models": ["my-model-v1", "my-model-v2"],
            "custom_models": ["my-model-v3"],
        },
    )
    assert create_res.status_code == 201, create_res.text
    created = create_res.json()["item"]
    cid = created["id"]
    assert created["fingpt_supported"] is True
    assert created["available"] is True
    assert created["models"] == ["my-model-v1", "my-model-v2", "my-model-v3"]

    # Custom WorkBuddy or T3 Code entries are ALWAYS blocked from FinGPT
    t3_res = client.post(
        "/api/research/harnesses",
        json={
            "name": "T3 Code",
            "kind": "local_cli",
            "command": str(custom_bin),
            "fingpt_supported": True,
        },
    )
    assert t3_res.status_code == 201
    t3_id = t3_res.json()["item"]["id"]
    assert t3_res.json()["item"]["fingpt_supported"] is False

    # Not listed under FinGPT scope
    fingpt_ids = {
        it["id"] for it in client.get("/api/research/harnesses?fingpt_only=true").json()["items"]
    }
    assert cid in fingpt_ids
    assert t3_id not in fingpt_ids

    # Cannot select T3 Code or WorkBuddy in preference or resolve_for_fingpt
    for blocked_id in (t3_id, "builtin-workbuddy", "builtin-claude-desktop"):
        pref_bad = client.put(
            "/api/research/harnesses/preference",
            json={"harness_id": blocked_id},
        )
        assert pref_bad.status_code == 422
        assert pref_bad.json()["error"]["code"] == "harness_not_fingpt_supported"
        with pytest.raises(HarnessRegistryError) as exc:
            svc.resolve_for_fingpt(blocked_id, require_ready=False)
        assert exc.value.status == 422
        assert exc.value.code == "harness_not_fingpt_supported"

    # Builtin cannot be deleted (409)
    del_builtin = client.delete("/api/research/harnesses/builtin-codex")
    assert del_builtin.status_code == 409
    assert del_builtin.json()["error"]["code"] == "builtin_harness_protected"

    # Set custom as preference, then delete custom -> preference cleared cleanly
    assert (
        client.put(
            "/api/research/harnesses/preference", json={"harness_id": cid, "model": "my-model-v2"}
        ).status_code
        == 200
    )
    del_custom = client.delete(f"/api/research/harnesses/{cid}")
    assert del_custom.status_code == 200
    assert del_custom.json()["deleted"] == cid
    assert client.get("/api/research/harnesses/preference").json()["harness_id"] == ""


def test_fast_preference_persistence_across_service_restarts(tmp_path: Path) -> None:
    custom_bin = _make_executable(tmp_path / "bin" / "codex-fake", "codex 1.0")
    client, _svc = _make_harness_app(tmp_path)

    # Override builtin-codex to point at our fake binary
    upd = client.put(
        "/api/research/harnesses/builtin-codex",
        json={"command": str(custom_bin), "default_model": "gpt-5.4"},
    )
    assert upd.status_code == 200

    put_pref = client.put(
        "/api/research/harnesses/preference",
        json={"harness_id": "builtin-codex", "model": "gpt-5.3-codex", "mode": "agent"},
    )
    assert put_pref.status_code == 200, put_pref.text
    pref = put_pref.json()
    assert pref["harness_id"] == "builtin-codex"
    assert pref["model"] == "gpt-5.3-codex"
    assert pref["mode"] == "agent"
    assert pref["effective_harness_id"] == "builtin-codex"
    assert pref["effective_model"] == "gpt-5.3-codex"
    assert pref["updated_at"] > 0

    # Reload a brand-new HarnessRegistryService against the same directory
    svc2 = HarnessRegistryService(tmp_path / "state")
    reloaded_pref = svc2.get_preference()
    assert reloaded_pref["harness_id"] == "builtin-codex"
    assert reloaded_pref["model"] == "gpt-5.3-codex"
    assert reloaded_pref["mode"] == "agent"

    # resolve_for_fingpt(None, None) honors saved preference
    resolved = svc2.resolve_for_fingpt()
    assert resolved.harness_id == "builtin-codex"
    assert resolved.model == "gpt-5.3-codex"


def test_multiuser_tenant_isolation_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, svc = _make_harness_app(tmp_path)

    # 1. Local single-user: allowed
    assert is_external_harness_allowed() is True
    assert client.get("/api/research/harnesses").status_code == 200

    # 2. Multi-user PRIMARY admin: allowed
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    assert is_external_harness_allowed() is True
    require_external_harness_access()
    assert client.get("/api/research/harnesses").status_code == 200
    assert client.get("/api/research/harnesses/preference").status_code == 200

    # 3. Multi-user NON-PRIMARY tenant: FAIL-CLOSED 403 on ALL endpoints & helpers
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    assert is_external_harness_allowed() is False
    with pytest.raises(HarnessAccessDenied) as exc:
        require_external_harness_access()
    assert exc.value.status == 403
    assert exc.value.code == "external_harness_forbidden"

    with pytest.raises(HarnessAccessDenied):
        svc.resolve_for_fingpt("builtin-codex", require_ready=False)

    for method, path, payload in (
        ("GET", "/api/research/harnesses", None),
        ("GET", "/api/research/harnesses?scope=all", None),
        ("GET", "/api/research/harnesses/preference", None),
        ("PUT", "/api/research/harnesses/preference", {"harness_id": "builtin-codex"}),
        ("GET", "/api/research/harnesses/builtin-codex", None),
        ("POST", "/api/research/harnesses", {"name": "Leak", "kind": "local_cli", "command": "sh"}),
        ("PUT", "/api/research/harnesses/builtin-codex", {"default_model": "gpt-5.4"}),
        ("DELETE", "/api/research/harnesses/builtin-codex", None),
        ("POST", "/api/research/harnesses/builtin-codex/probe", None),
    ):
        resp = client.request(method, path, json=payload)
        assert resp.status_code == 403, f"{method} {path} returned {resp.status_code}: {resp.text}"
        assert resp.json()["error"]["code"] == "external_harness_forbidden"

    # 4. Explicit RWB_TENANT_PRIMARY=0 also denied
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
    assert client.get("/api/research/harnesses").status_code == 403

    # 5. Explicit policy kill-switch denies even local single-user
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.setenv("RWB_EXTERNAL_HARNESS_DISABLED", "1")
    assert is_external_harness_allowed() is False
    assert client.get("/api/research/harnesses").status_code == 403


def test_legacy_report_agents_migration_and_shared_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import keyring

    values: dict[tuple[str, str], str] = {}
    monkeypatch.setitem(sys.modules, "xlwings", None)
    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
    monkeypatch.setattr(keyring, "get_password", lambda s, a: values.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: values.__setitem__((s, a), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, a: values.pop((s, a), None))

    # Seed legacy report-agents storage BEFORE booting ResearchService
    state_root = tmp_path / "state"
    legacy_dir = state_root / "report-agents"
    legacy_dir.mkdir(parents=True, exist_ok=True)
    legacy_bin = _make_executable(tmp_path / "bin" / "legacy-cli", "legacy-cli 0.5")
    (legacy_dir / "registry.json").write_text(
        json.dumps(
            {
                "custom_agents": [
                    {
                        "id": "custom-legacy-cli",
                        "name": "Legacy Migrated CLI",
                        "kind": "local_cli",
                        "builtin": False,
                        "command": str(legacy_bin),
                        "args": ["{prompt}"],
                        "input_mode": "arg",
                        "timeout_seconds": 60,
                        "enabled": True,
                    }
                ],
                "overrides": {},
                "default_agent_id": "custom-legacy-cli",
                "workflow_defaults": {},
            }
        ),
        encoding="utf-8",
    )
    (legacy_dir / ".secrets.json").write_text(
        json.dumps({"custom-legacy-cli:auth_token": "migrated-secret"}),
        encoding="utf-8",
    )

    # Boot full ResearchService app and verify Reports + Shared Harness Registry share storage
    service = ResearchService(_NativeStub(), Store(state_root))
    app = create_app(service)
    app.include_router(create_router())

    with TestClient(app) as client:
        # Migrated legacy custom CLI is visible in BOTH FinGPT registry AND Reports API
        h_res = client.get("/api/research/harnesses?fingpt_only=true")
        assert h_res.status_code == 200, h_res.text
        h_ids = {it["id"] for it in h_res.json()["items"]}
        assert "custom-legacy-cli" in h_ids

        r_res = client.get("/api/research/report-agents")
        assert r_res.status_code == 200, r_res.text
        r_data = r_res.json()
        r_ids = {it["id"] for it in r_data["items"]}
        assert "custom-legacy-cli" in r_ids
        assert "builtin-workbuddy" in r_ids
        assert "builtin-claude-desktop" in r_ids
        assert r_data["default_agent_id"] == "custom-legacy-cli"

        # New custom CLI saved through /api/research/harnesses appears immediately in Reports
        shared_bin = _make_executable(tmp_path / "bin" / "shared-cli", "shared-cli 1.0")
        post_h = client.post(
            "/api/research/harnesses",
            json={
                "name": "Shared CLI",
                "kind": "local_cli",
                "command": str(shared_bin),
                "args": ["{prompt}"],
            },
        )
        assert post_h.status_code == 201, post_h.text
        shared_id = post_h.json()["item"]["id"]

        r_after = client.get("/api/research/report-agents").json()
        assert any(it["id"] == shared_id for it in r_after["items"])

        # Secret file migrated with 0600 permissions
        secrets_file = state_root / "harness-registry" / ".secrets.json"
        assert secrets_file.is_file()
        assert stat.S_IMODE(os.stat(secrets_file).st_mode) == 0o600


def test_per_model_visibility_ordering_favorites_custom_labels_and_provider_toggle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "md-home"
    fake_bin = tmp_path / "md-bin"
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(discovery, "EXTRA_BIN_DIRS", (fake_bin,))

    _make_executable(fake_bin / "codex", "codex-cli 0.180.0")
    codex_dir = fake_home / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    catalog_file = codex_dir / "models.json"
    catalog_file.write_text(
        json.dumps(
            {
                "models": [
                    {"slug": "model-a", "display_name": "Model A", "visibility": "list"},
                    {"slug": "model-b", "display_name": "Model B", "visibility": "list"},
                    {"slug": "model-c", "display_name": "Model C", "visibility": "list"},
                ]
            }
        ),
        encoding="utf-8",
    )
    (codex_dir / "config.toml").write_text(
        f'model = "model-a"\nmodel_catalog_json = "{catalog_file}"\n',
        encoding="utf-8",
    )

    client, svc = _make_harness_app(tmp_path)

    # Probe populates concise version string (`0.180.0`)
    probe_res = client.post("/api/research/harnesses/builtin-codex/probe")
    assert probe_res.status_code == 200
    probed = probe_res.json()["item"]
    assert probed["version"] == "0.180.0"
    assert probed["models"] == ["model-a", "model-b", "model-c"]
    assert probed["enabled_model_count"] == 3
    assert probed["hidden_model_count"] == 0
    assert probed["total_model_count"] == 3

    # 1) Add custom_model_entries with display label + star model-c + rename model-b
    upd1 = client.put(
        "/api/research/harnesses/builtin-codex",
        json={
            "custom_model_entries": [
                {"id": "custom/fin-pro", "label": "Fin Pro (Custom)"},
                {"id": "custom/fin-fast", "label": ""},
            ],
            "favorite_models": ["model-c"],
            "model_labels_override": {"model-b": "Model B Renamed"},
        },
    )
    assert upd1.status_code == 200, upd1.text
    item1 = upd1.json()["item"]
    # Without explicit model_order, starred favorite (`model-c`) promotes to the front of enabled items
    assert item1["models"] == [
        "model-c",
        "model-a",
        "model-b",
        "custom/fin-pro",
        "custom/fin-fast",
    ]
    assert item1["custom_models"] == ["custom/fin-pro", "custom/fin-fast"]
    assert item1["model_labels"]["custom/fin-pro"] == "Fin Pro (Custom)"
    assert item1["model_labels"]["model-b"] == "Model B Renamed"
    by_mid = {e["id"]: e for e in item1["model_entries"]}
    assert by_mid["model-c"]["favorite"] is True
    assert by_mid["custom/fin-pro"]["custom"] is True
    assert by_mid["custom/fin-pro"]["label"] == "Fin Pro (Custom)"
    assert by_mid["custom/fin-fast"]["label"] == "custom/fin-fast"

    # 2) Hide discovered default (`model-a`) and `custom/fin-fast`, plus set explicit model_order
    upd2 = client.put(
        "/api/research/harnesses/builtin-codex",
        json={
            "hidden_models": ["model-a", "custom/fin-fast"],
            "model_order": ["custom/fin-pro", "model-b", "model-c"],
        },
    )
    assert upd2.status_code == 200, upd2.text
    item2 = upd2.json()["item"]
    # `models` & `available_models` contain ONLY enabled models in exact user-defined order
    assert item2["models"] == ["custom/fin-pro", "model-b", "model-c"]
    assert item2["available_models"] == ["custom/fin-pro", "model-b", "model-c"]
    assert item2["default_model"] == "custom/fin-pro"  # Hidden default is NOT leaked back
    assert item2["enabled_model_count"] == 3
    assert item2["hidden_model_count"] == 2
    assert item2["total_model_count"] == 5
    # `model_entries` has enabled items first (in order), followed by hidden items
    assert [e["id"] for e in item2["model_entries"]] == [
        "custom/fin-pro",
        "model-b",
        "model-c",
        "model-a",
        "custom/fin-fast",
    ]
    assert [e["enabled"] for e in item2["model_entries"]] == [True, True, True, False, False]
    assert [e["order"] for e in item2["model_entries"]] == [0, 1, 2, 3, 4]
    assert item2["all_models"] == [
        "custom/fin-pro",
        "model-b",
        "model-c",
        "model-a",
        "custom/fin-fast",
    ]

    # 3) Edit & delete custom_model_entries (remove custom/fin-fast, rename custom/fin-pro)
    upd3 = client.put(
        "/api/research/harnesses/builtin-codex",
        json={"custom_model_entries": [{"id": "custom/fin-pro", "label": "Fin Pro V2"}]},
    )
    assert upd3.status_code == 200
    item3 = upd3.json()["item"]
    assert item3["custom_models"] == ["custom/fin-pro"]
    assert item3["model_labels"]["custom/fin-pro"] == "Fin Pro V2"
    assert "custom/fin-fast" not in item3["all_models"]
    assert item3["hidden_model_count"] == 1

    # 4) Toggle provider OFF (`enabled=False`) -> disabled, rejected by resolve_for_fingpt,
    # omitted when include_disabled=false, yet model_entries remain visible for re-enabling
    dis = client.put("/api/research/harnesses/builtin-codex", json={"enabled": False})
    assert dis.status_code == 200
    dis_item = dis.json()["item"]
    assert dis_item["enabled"] is False
    assert dis_item["available"] is False
    assert dis_item["status"] == "disabled"
    assert dis_item["total_model_count"] == 4

    active_ids = {
        it["id"]
        for it in client.get(
            "/api/research/harnesses?fingpt_only=true&include_disabled=false"
        ).json()["items"]
    }
    assert "builtin-codex" not in active_ids

    with pytest.raises(HarnessRegistryError) as exc:
        svc.resolve_for_fingpt("builtin-codex")
    assert exc.value.status == 409
    assert exc.value.code == "harness_disabled"

    # 5) Re-enable provider + verify persistence across fresh HarnessRegistryService instance
    reen = client.put("/api/research/harnesses/builtin-codex", json={"enabled": True})
    assert reen.status_code == 200
    assert reen.json()["item"]["status"] == "ready"

    discovery.clear_model_discovery_cache()
    reloaded = HarnessRegistryService(tmp_path / "state").get_harness("builtin-codex")
    assert reloaded["version"] == "0.180.0"
    assert reloaded["models"] == ["custom/fin-pro", "model-b", "model-c"]
    assert reloaded["hidden_model_count"] == 1
    assert reloaded["enabled_model_count"] == 3


def test_reasoning_level_variant_folding_resolution_and_preference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "rl-home"
    fake_bin = tmp_path / "rl-bin"
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(discovery, "EXTRA_BIN_DIRS", (fake_bin,))

    # 1) Mock `agy` returning 4 variants of gemini-4-neon, 3 of claude-opus-5-5, + 1 standalone orchestrator
    agy_bin = fake_bin / "agy"
    agy_bin.parent.mkdir(parents=True, exist_ok=True)
    agy_bin.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        "if len(sys.argv) > 1 and sys.argv[1] == 'models':\n"
        "    for line in [\n"
        "        'gemini-4-neon-high\\tGemini Neon (High)',\n"
        "        'gemini-4-neon-xhigh\\tGemini Neon (XHigh)',\n"
        "        'gemini-4-neon-medium\\tGemini Neon (Medium)',\n"
        "        'gemini-4-neon-low\\tGemini Neon (Low)',\n"
        "        'gemini-pro-orchestrator\\tOrchestrator (Carbon)',\n"
        "        'claude-opus-5-5-low\\tClaude Opus 5.5 (Low)',\n"
        "        'claude-opus-5-5-medium\\tClaude Opus 5.5 (Medium)',\n"
        "        'claude-opus-5-5-high\\tClaude Opus 5.5 (High)',\n"
        "    ]:\n"
        "        print(line)\n"
        "else:\n"
        "    print('1.6.3')\n",
        encoding="utf-8",
    )
    agy_bin.chmod(agy_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    # 2) Mock `codex` with real supported_reasoning_levels in catalog + config.toml effort
    _make_executable(fake_bin / "codex", "codex-cli 0.180.0")
    codex_dir = fake_home / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    catalog_file = codex_dir / "catalog.json"
    catalog_file.write_text(
        json.dumps(
            {
                "models": [
                    {
                        "slug": "gpt-6.3-astra",
                        "display_name": "GPT-6.3-Astra",
                        "visibility": "list",
                        "default_reasoning_level": "medium",
                        "supported_reasoning_levels": [
                            {"effort": "low"},
                            {"effort": "medium"},
                            {"effort": "high"},
                            {"effort": "xhigh"},
                        ],
                    },
                    {
                        "slug": "codex/gpt-6.3-astra",
                        "display_name": "GPT-6.3-Astra",
                        "visibility": "hide",
                        "default_reasoning_level": "medium",
                        "supported_reasoning_levels": [
                            {"effort": "low"},
                            {"effort": "medium"},
                            {"effort": "high"},
                            {"effort": "xhigh"},
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    (codex_dir / "config.toml").write_text(
        f'model = "codex/gpt-6.3-astra"\n'
        'model_reasoning_effort = "high"\n'
        f'model_catalog_json = "{catalog_file}"\n',
        encoding="utf-8",
    )

    # 3) Mock `claude` with effortLevel in settings.json
    _make_executable(fake_bin / "claude", "2.1.357 (Claude Code)")
    claude_dir = fake_home / ".claude"
    claude_dir.mkdir(parents=True, exist_ok=True)
    (claude_dir / "settings.json").write_text(
        json.dumps(
            {
                "effortLevel": "low",
                "env": {"ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5"},
            }
        ),
        encoding="utf-8",
    )

    client, svc = _make_harness_app(tmp_path)

    # Probe agy -> folds 8 raw lines into 3 base models
    probe_res = client.post("/api/research/harnesses/builtin-agy/probe")
    assert probe_res.status_code == 200, probe_res.text
    agy_item = probe_res.json()["item"]
    assert agy_item["models"] == ["gemini-4-neon", "gemini-pro-orchestrator", "claude-opus-5-5"]
    entries = {e["id"]: e for e in agy_item["model_entries"]}
    assert entries["gemini-4-neon"]["label"] == "Gemini Neon"
    assert entries["gemini-4-neon"]["default_reasoning_effort"] == "high"
    assert entries["gemini-4-neon"]["reasoning_levels"] == [
        {"id": "low", "label": "Low", "model_id": "gemini-4-neon-low"},
        {"id": "medium", "label": "Medium", "model_id": "gemini-4-neon-medium"},
        {"id": "high", "label": "High", "model_id": "gemini-4-neon-high"},
        {"id": "xhigh", "label": "Extra", "model_id": "gemini-4-neon-xhigh"},
    ]
    assert entries["gemini-pro-orchestrator"]["reasoning_levels"] == []
    assert entries["gemini-pro-orchestrator"]["default_reasoning_effort"] == ""
    assert [lvl["id"] for lvl in entries["claude-opus-5-5"]["reasoning_levels"]] == [
        "low",
        "medium",
        "high",
    ]

    # Resolve (base_model, reasoning_effort) -> concrete variant model_id for agy
    spec_xhigh = svc.resolve_for_fingpt("builtin-agy", "gemini-4-neon", reasoning_effort="xhigh")
    assert spec_xhigh.model == "gemini-4-neon-xhigh"
    assert spec_xhigh.base_model == "gemini-4-neon"
    assert spec_xhigh.reasoning_effort == "xhigh"

    # Default reasoning effort used when omitted
    spec_def = svc.resolve_for_fingpt("builtin-agy", "gemini-4-neon")
    assert spec_def.model == "gemini-4-neon-high"
    assert spec_def.base_model == "gemini-4-neon"
    assert spec_def.reasoning_effort == "high"

    # Backward compat: raw variant ID passed directly resolves cleanly
    spec_raw = svc.resolve_for_fingpt("builtin-agy", "gemini-4-neon-low")
    assert spec_raw.model == "gemini-4-neon-low"
    assert spec_raw.base_model == "gemini-4-neon"
    assert spec_raw.reasoning_effort == "low"

    # Hiding / starring / reordering acts on the whole base model
    upd_agy = client.put(
        "/api/research/harnesses/builtin-agy",
        json={
            "hidden_models": ["gemini-4-neon"],
            "favorite_models": ["claude-opus-5-5"],
            "model_order": ["claude-opus-5-5", "gemini-pro-orchestrator"],
        },
    )
    assert upd_agy.status_code == 200
    assert upd_agy.json()["item"]["models"] == ["claude-opus-5-5", "gemini-pro-orchestrator"]
    assert upd_agy.json()["item"]["hidden_model_count"] == 1

    # Codex & Claude reasoning levels (flag-based, no separate model_id)
    codex_item = client.get("/api/research/harnesses/builtin-codex").json()
    codex_entries = {e["id"]: e for e in codex_item["model_entries"]}
    assert [lvl["id"] for lvl in codex_entries["gpt-6.3-astra"]["reasoning_levels"]] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]
    assert codex_entries["gpt-6.3-astra"]["reasoning_levels"][3]["label"] == "Extra"
    assert codex_entries["codex/gpt-6.3-astra"]["default_reasoning_effort"] == "high"

    spec_codex = svc.resolve_for_fingpt("builtin-codex", "gpt-6.3-astra", reasoning_effort="xhigh")
    assert spec_codex.model == "gpt-6.3-astra"
    assert spec_codex.base_model == "gpt-6.3-astra"
    assert spec_codex.reasoning_effort == "xhigh"

    claude_item = client.get("/api/research/harnesses/builtin-claude").json()
    claude_entries = {e["id"]: e for e in claude_item["model_entries"]}
    assert [lvl["id"] for lvl in claude_entries["claude-sonnet-5"]["reasoning_levels"]] == [
        "low",
        "medium",
        "high",
        "max",
    ]
    assert claude_entries["claude-sonnet-5"]["default_reasoning_effort"] == "low"

    # Preference persists reasoning_effort and feeds resolve_for_fingpt(None, None)
    pref_res = client.put(
        "/api/research/harnesses/preference",
        json={
            "harness_id": "builtin-agy",
            "model": "claude-opus-5-5",
            "reasoning_effort": "medium",
        },
    )
    assert pref_res.status_code == 200, pref_res.text
    pref = pref_res.json()
    assert pref["reasoning_effort"] == "medium"
    assert pref["effective_reasoning_effort"] == "medium"

    spec_from_pref = HarnessRegistryService(tmp_path / "state").resolve_for_fingpt()
    assert spec_from_pref.harness_id == "builtin-agy"
    assert spec_from_pref.model == "claude-opus-5-5-medium"
    assert spec_from_pref.base_model == "claude-opus-5-5"
    assert spec_from_pref.reasoning_effort == "medium"


def test_acp_transport_auto_resolution_override_custom_and_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bin = tmp_path / "acp-bin"
    monkeypatch.setenv("PATH", "")
    monkeypatch.setattr(discovery, "EXTRA_BIN_DIRS", (fake_bin,))

    agy_bin = _make_executable(fake_bin / "agy", "1.6.3")
    opencode_bin = _make_executable(fake_bin / "opencode", "opencode 1.0.0")
    hermes_cli = _make_executable(fake_bin / "hermes-agent", "hermes 1.0.0")
    hermes_acp = _make_executable(fake_bin / "hermes-acp", "hermes-acp 1.0.0")
    _make_executable(fake_bin / "codex", "codex-cli 0.180.0")
    _make_executable(fake_bin / "claude", "2.1.357")
    _make_executable(fake_bin / "dsh", "0.3.0-rc.4")
    _make_executable(fake_bin / "openclaw", "openclaw 1.0.0")

    client, svc = _make_harness_app(tmp_path)
    res = client.get("/api/research/harnesses?fingpt_only=true")
    assert res.status_code == 200, res.text
    by_id = {it["id"]: it for it in res.json()["items"]}

    # 1) Native ACP builtins resolve automatically to effective_transport="acp"
    assert by_id["builtin-agy"]["supports_acp"] is True
    assert by_id["builtin-agy"]["acp_command"] == "agy"
    assert by_id["builtin-agy"]["acp_args"] == ["acp"]
    assert by_id["builtin-agy"]["preferred_transport"] == "auto"
    assert by_id["builtin-agy"]["effective_transport"] == "acp"
    assert by_id["builtin-agy"]["resolved_acp_command"] == str(agy_bin)
    assert by_id["builtin-agy"]["available"] is True

    assert by_id["builtin-opencode"]["supports_acp"] is True
    assert by_id["builtin-opencode"]["acp_command"] == "opencode"
    assert by_id["builtin-opencode"]["acp_args"] == ["acp"]
    assert by_id["builtin-opencode"]["effective_transport"] == "acp"
    assert by_id["builtin-opencode"]["resolved_acp_command"] == str(opencode_bin)

    assert by_id["builtin-hermes"]["supports_acp"] is True
    assert by_id["builtin-hermes"]["acp_command"] == "hermes-acp"
    assert by_id["builtin-hermes"]["acp_args"] == []
    assert by_id["builtin-hermes"]["effective_transport"] == "acp"
    assert by_id["builtin-hermes"]["resolved_acp_command"] == str(hermes_acp)

    # Non-ACP builtins stay on "cli"
    for hid in ("builtin-codex", "builtin-claude", "builtin-external-dsh", "builtin-openclaw"):
        assert by_id[hid]["supports_acp"] is False
        assert by_id[hid]["effective_transport"] == "cli"
        assert by_id[hid]["resolved_acp_command"] == ""

    # ResolvedHarnessSpec carries exact ACP fields
    agy_spec = svc.resolve_for_fingpt("builtin-agy")
    assert agy_spec.effective_transport == "acp"
    assert agy_spec.transport == "acp"
    assert agy_spec.preferred_transport == "auto"
    assert agy_spec.supports_acp is True
    assert agy_spec.acp_command == "agy"
    assert agy_spec.resolved_acp_command == str(agy_bin)
    assert agy_spec.acp_args == ["acp"]

    # 2) Explicit preferred_transport="cli" overrides auto ACP back to CLI
    upd_cli = client.put(
        "/api/research/harnesses/builtin-agy",
        json={"preferred_transport": "cli"},
    )
    assert upd_cli.status_code == 200
    assert upd_cli.json()["item"]["effective_transport"] == "cli"
    assert svc.resolve_for_fingpt("builtin-agy").effective_transport == "cli"

    # 3) When hermes-acp binary is absent under auto, hermes cleanly falls back to hermes-agent CLI
    hermes_acp.unlink()
    hermes_after = client.get("/api/research/harnesses/builtin-hermes").json()
    assert hermes_after["supports_acp"] is True
    assert hermes_after["resolved_acp_command"] == ""
    assert hermes_after["effective_transport"] == "cli"
    assert hermes_after["available"] is True
    assert hermes_after["executable_path"] == str(hermes_cli)

    # 4) User configures an ACP bridge (e.g. codex-acp) on builtin-codex
    codex_acp = _make_executable(fake_bin / "codex-acp", "codex-acp 0.2.0")
    upd_codex = client.put(
        "/api/research/harnesses/builtin-codex",
        json={
            "acp_command": "codex-acp",
            "acp_args": ["--stdio"],
            "preferred_transport": "auto",
        },
    )
    assert upd_codex.status_code == 200
    codex_item = upd_codex.json()["item"]
    assert codex_item["supports_acp"] is True
    assert codex_item["effective_transport"] == "acp"
    assert codex_item["resolved_acp_command"] == str(codex_acp)
    assert codex_item["acp_args"] == ["--stdio"]

    # Probe surfaces ACP metadata fast without hanging
    probe_codex = client.post("/api/research/harnesses/builtin-codex/probe")
    assert probe_codex.status_code == 200
    probe_data = probe_codex.json()
    assert probe_data["available"] is True
    assert probe_data["effective_transport"] == "acp"
    assert probe_data["acp_command"] == "codex-acp"
    assert probe_data["resolved_acp_command"] == str(codex_acp)

    # 5) Custom ACP-only provider (transport="acp", acp_command without separate CLI command)
    bridge_bin = _make_executable(fake_bin / "my-acp-bridge", "my-acp-bridge 0.5.0")
    create_acp = client.post(
        "/api/research/harnesses",
        json={
            "name": "Custom ACP Bridge",
            "kind": "local_cli",
            "transport": "acp",
            "acp_command": str(bridge_bin),
            "acp_args": ["--mode", "stdio"],
        },
    )
    assert create_acp.status_code == 201, create_acp.text
    custom_item = create_acp.json()["item"]
    assert custom_item["supports_acp"] is True
    assert custom_item["preferred_transport"] == "acp"
    assert custom_item["effective_transport"] == "acp"
    assert custom_item["resolved_acp_command"] == str(bridge_bin)
    assert custom_item["available"] is True

    custom_spec = svc.resolve_for_fingpt(custom_item["id"])
    assert custom_spec.effective_transport == "acp"
    assert custom_spec.resolved_acp_command == str(bridge_bin)
    assert custom_spec.acp_args == ["--mode", "stdio"]


def test_mutations_honor_scope_all_and_include_disabled_query_params(tmp_path: Path) -> None:
    client, _svc = _make_harness_app(tmp_path)
    reports_only_ids = {"builtin-workbuddy", "builtin-claude-desktop", "builtin-ollama"}

    # PUT ?scope=all&include_disabled=true preserves all Reports-only items & disabled Hermes
    put_res = client.put(
        "/api/research/harnesses/builtin-hermes?scope=all&include_disabled=true",
        json={"enabled": False},
    )
    assert put_res.status_code == 200, put_res.text
    put_data = put_res.json()
    assert put_data["scope"] == "all"
    put_ids = {it["id"] for it in put_data["items"]}
    assert reports_only_ids.issubset(put_ids)
    assert "builtin-hermes" in put_ids
    assert put_data["item"]["enabled"] is False

    # POST ?scope=all&include_disabled=true also preserves Reports-only items
    custom_bin = _make_executable(tmp_path / "bin" / "scope-cli", "scope-cli 1.0")
    post_res = client.post(
        "/api/research/harnesses?scope=all&include_disabled=true",
        json={"name": "Scope Test CLI", "kind": "local_cli", "command": str(custom_bin)},
    )
    assert post_res.status_code == 201, post_res.text
    post_data = post_res.json()
    cid = post_data["item"]["id"]
    assert post_data["scope"] == "all"
    assert reports_only_ids.issubset({it["id"] for it in post_data["items"]})

    # DELETE ?scope=all&include_disabled=true preserves Reports-only items
    del_res = client.delete(f"/api/research/harnesses/{cid}?scope=all&include_disabled=true")
    assert del_res.status_code == 200, del_res.text
    del_data = del_res.json()
    assert del_data["scope"] == "all"
    assert reports_only_ids.issubset({it["id"] for it in del_data["items"]})
    assert cid not in {it["id"] for it in del_data["items"]}


def test_builtin_ollama_enable_disable_without_model_configured(tmp_path: Path) -> None:
    client, _svc = _make_harness_app(tmp_path)

    # Disabling builtin-ollama (which ships with default model="") MUST succeed with HTTP 200
    dis_res = client.put(
        "/api/research/harnesses/builtin-ollama?scope=all&include_disabled=true",
        json={"enabled": False},
    )
    assert dis_res.status_code == 200, dis_res.text
    dis_item = dis_res.json()["item"]
    assert dis_item["id"] == "builtin-ollama"
    assert dis_item["enabled"] is False
    assert dis_item["status"] == "disabled"

    # Re-enabling builtin-ollama without touching model also succeeds cleanly (status="unconfigured")
    en_res = client.put(
        "/api/research/harnesses/builtin-ollama?scope=all&include_disabled=true",
        json={"enabled": True},
    )
    assert en_res.status_code == 200, en_res.text
    en_item = en_res.json()["item"]
    assert en_item["enabled"] is True
    assert en_item["status"] == "unconfigured"

    # Creating a custom enabled openai_compatible provider without a model still fails 422
    bad_custom = client.post(
        "/api/research/harnesses",
        json={
            "name": "Custom OpenAI No Model",
            "kind": "openai_compatible",
            "base_url": "http://127.0.0.1:11434/v1",
            "model": "",
        },
    )
    assert bad_custom.status_code == 422
    assert bad_custom.json()["error"]["code"] == "agent_model_required"


def test_legacy_engines_sunset_flag_exposed_on_harnesses_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _svc = _make_harness_app(tmp_path)

    monkeypatch.delenv("RWB_FINGPT_LEGACY_ENGINES_ENABLED", raising=False)
    res_default = client.get("/api/research/harnesses")
    assert res_default.status_code == 200
    assert res_default.json()["legacy_engines_enabled"] is False

    # Legacy built-in engines are permanently removed even if the old env var is set.
    monkeypatch.setenv("RWB_FINGPT_LEGACY_ENGINES_ENABLED", "true")
    res_true = client.get("/api/research/harnesses")
    assert res_true.status_code == 200
    assert res_true.json()["legacy_engines_enabled"] is False


@pytest.mark.asyncio
async def test_four_first_class_adapters_aliyun_deepseek_mcp_and_acp_fallback(
    tmp_path: Path,
) -> None:
    """Verify Codex (ds/flash-fast + update_plan + MCP), External DSH (provider-preserving patch + camelCase + HTTP MCP bearer), Claude (--mcp-config + TodoWrite), and ACP (session/new mcpServers fallback)."""
    import sys
    import textwrap

    from app.research_web.fingpt_harness.adapters.acp import AcpAdapter
    from app.research_web.fingpt_harness.adapters.base import AdapterContext
    from app.research_web.fingpt_harness.adapters.claude_code import ClaudeCodeAdapter
    from app.research_web.fingpt_harness.adapters.codex import CodexAdapter
    from app.research_web.fingpt_harness.adapters.external_dsh import (
        ExternalDSHAdapter,
        _write_model_patch_file,
    )
    from app.research_web.fingpt_harness.mcp_bridge import HarnessMCPBridge
    from app.research_web.fingpt_harness.workspace import SessionWorkspace, mode_permission_policy

    session_root = tmp_path / "sess-1"
    ws = SessionWorkspace("sess-1", session_root)
    bridge = HarnessMCPBridge(origin="http://127.0.0.1:18088")
    mcp_cfg = bridge.prepare_turn_config(
        session_root=session_root,
        session_id="sess-1",
        turn_id="turn-4h",
        harness_id="builtin-codex",
    )
    try:
        # 1) Codex: ds/flash-fast model + MCP bearer_token_env_var + update_plan function_call parsing
        codex_bin = _make_executable(tmp_path / "bin" / "codex", "codex 0.180.0")
        codex_ctx = AdapterContext(
            session_id="sess-1",
            turn_id="turn-4h",
            harness_id="builtin-codex",
            harness_name="Codex CLI",
            adapter_type="codex",
            model="ds/flash-fast",
            mode="deep",
            prompt="研究 600519.SH",
            system_instructions="",
            workspace_dir=ws.root,
            policy=mode_permission_policy("deep"),
            mcp_config=mcp_cfg,
            command=str(codex_bin),
            executable_path=str(codex_bin),
        )
        codex_adapter = CodexAdapter()
        codex_argv = codex_adapter.build_command(codex_ctx)
        assert "-m" in codex_argv and "ds/flash-fast" in codex_argv
        assert any("mcp_servers.rwb_datahub.url=" in a for a in codex_argv)
        assert any("bearer_token_env_var=" in a for a in codex_argv)
        plan_evs = codex_adapter.parse_event(
            {
                "type": "item.completed",
                "item": {
                    "id": "fc-1",
                    "type": "function_call",
                    "name": "update_plan",
                    "arguments": {
                        "plan": [{"step": "拉取 600519.SH DataHub 行情", "status": "completed"}]
                    },
                },
            }
        )
        assert len(plan_evs) == 1 and plan_evs[0].kind == "plan"

        # 2) External DSH: model without provider/ preserves profile provider; explicit provider/ sets both; camelCase NDJSON + msg usage
        dsh_ctx_plain = AdapterContext(
            session_id="sess-1",
            turn_id="turn-4h",
            harness_id="builtin-external-dsh",
            harness_name="DeepSeek Harness (dsh)",
            adapter_type="external_dsh",
            model="deepseek-flash",
            mode="deep",
            prompt="研究",
            system_instructions="",
            workspace_dir=ws.root,
            policy=mode_permission_policy("deep"),
            mcp_config=mcp_cfg,
        )
        patch_plain = _write_model_patch_file(dsh_ctx_plain)
        assert patch_plain is not None
        plain_yaml = patch_plain.read_text(encoding="utf-8")
        assert 'model: "deepseek-flash"' in plain_yaml
        assert "provider:" not in plain_yaml
        patch_plain.unlink(missing_ok=True)

        dsh_ctx_prefixed = AdapterContext(
            session_id="sess-1",
            turn_id="turn-4h",
            harness_id="builtin-external-dsh",
            harness_name="DeepSeek Harness (dsh)",
            adapter_type="external_dsh",
            model="aliyun/deepseek-v3",
            mode="deep",
            prompt="研究",
            system_instructions="",
            workspace_dir=ws.root,
            policy=mode_permission_policy("deep"),
            mcp_config=mcp_cfg,
        )
        patch_prefixed = _write_model_patch_file(dsh_ctx_prefixed)
        assert patch_prefixed is not None
        prefixed_yaml = patch_prefixed.read_text(encoding="utf-8")
        assert 'provider: "aliyun"' in prefixed_yaml
        assert 'model: "deepseek-v3"' in prefixed_yaml
        patch_prefixed.unlink(missing_ok=True)

        dsh_adapter = ExternalDSHAdapter()
        dsh_tool_evs = dsh_adapter.parse_event(
            {
                "type": "tool/result",
                "toolCallId": "tc-99",
                "toolName": "get_stock_quote",
                "isError": False,
                "durationMs": 142,
                "result": {"dataset_id": "ds-1"},
            }
        )
        assert dsh_tool_evs[0].kind == "tool_result"
        assert dsh_tool_evs[0].data["call_id"] == "tc-99"
        assert dsh_tool_evs[0].data["duration_ms"] == 142

        dsh_msg_evs = dsh_adapter.parse_event(
            {
                "type": "assistant/message",
                "message": {
                    "usage": {"inputTokens": 300, "outputTokens": 120},
                    "content": [{"type": "text", "text": "DSH 分析结论"}],
                },
            }
        )
        assert any(
            ev.kind == "usage" and ev.data["token_usage"]["total_tokens"] == 420
            for ev in dsh_msg_evs
        )
        assert any(
            ev.kind == "answer_final" and "DSH 分析结论" in ev.data["text"] for ev in dsh_msg_evs
        )

        # 3) Claude Code: passes --mcp-config and parses TodoWrite + real usage
        claude_bin = _make_executable(tmp_path / "bin" / "claude", "claude 1.0")
        claude_ctx = AdapterContext(
            session_id="sess-1",
            turn_id="turn-4h",
            harness_id="builtin-claude",
            harness_name="Claude Code",
            adapter_type="claude_code",
            model="claude-sonnet-5",
            mode="deep",
            prompt="研究",
            system_instructions="",
            workspace_dir=ws.root,
            policy=mode_permission_policy("deep"),
            mcp_config=mcp_cfg,
            command=str(claude_bin),
            executable_path=str(claude_bin),
        )
        claude_adapter = ClaudeCodeAdapter()
        claude_argv = claude_adapter.build_command(claude_ctx)
        assert "--mcp-config" in claude_argv and str(mcp_cfg.config_path) in claude_argv
        assert "--output-format" in claude_argv and "stream-json" in claude_argv
        claude_evs = claude_adapter.parse_event(
            {
                "type": "assistant",
                "message": {
                    "usage": {"input_tokens": 500, "output_tokens": 150},
                    "content": [
                        {
                            "type": "tool_use",
                            "id": "tu-1",
                            "name": "TodoWrite",
                            "input": {
                                "todos": [{"content": "验证财务指标", "status": "in_progress"}]
                            },
                        }
                    ],
                },
            },
            tool_calls_by_id={},
            saw_deltas=[False],
        )
        assert any(
            ev.kind == "usage" and ev.data["token_usage"]["total_tokens"] == 650
            for ev in claude_evs
        )
        assert any(ev.kind == "plan" for ev in claude_evs)

        # 4) ACP (Antigravity agy acp): gracefully retries session/new with mcpServers=[] when server rejects HTTP mcpServers
        fake_acp = tmp_path / "fake_agy_acp.py"
        fake_acp.write_text(
            f"#!{sys.executable}\n" + textwrap.dedent("""
                import json, sys

                for raw in sys.stdin:
                    msg = json.loads(raw)
                    method = msg.get("method")
                    mid = msg.get("id")
                    params = msg.get("params") or {}
                    if method == "initialize":
                        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": 1}}), flush=True)
                    elif method == "session/new":
                        if params.get("mcpServers"):
                            print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": "http mcpServers unsupported"}}), flush=True)
                        else:
                            print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"sessionId": "acp-fallback-sid"}}), flush=True)
                    elif method == "session/prompt":
                        print(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {"update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "ACP 回退握手成功"}}}}), flush=True)
                        print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"stopReason": "end_turn", "usage": {"inputTokens": 90, "outputTokens": 30}}}), flush=True)
                        break
                """).lstrip(),
            encoding="utf-8",
        )
        fake_acp.chmod(0o755)
        acp_ctx = AdapterContext(
            session_id="sess-1",
            turn_id="turn-4h",
            harness_id="builtin-agy",
            harness_name="Antigravity (agy)",
            adapter_type="antigravity",
            model="",
            mode="quick",
            prompt="测试 ACP",
            system_instructions="",
            workspace_dir=ws.root,
            policy=mode_permission_policy("quick"),
            mcp_config=mcp_cfg,
            acp_command=str(fake_acp),
            acp_args=[],
            resolved_acp_command=str(fake_acp),
            preferred_transport="acp",
            effective_transport="acp",
        )
        acp_adapter = AcpAdapter()
        collected = [ev async for ev in acp_adapter.stream_turn(acp_ctx)]
        assert any(
            ev.kind == "native_session" and ev.data["session_id"] == "acp-fallback-sid"
            for ev in collected
        )
        assert any(
            ev.kind == "answer_delta" and "ACP 回退握手成功" in ev.data["text"] for ev in collected
        )
        assert any(
            ev.kind == "usage" and ev.data["token_usage"]["total_tokens"] == 120 for ev in collected
        )
    finally:
        mcp_cfg.cleanup()


def test_builtin_fingpt_harnesses_default_to_600s_timeout_and_accept_extended_cap(
    tmp_path: Path,
) -> None:
    """Prevent 150s idle kills on long FinGPT deep-research / multi-subagent turns."""
    from app.research_web.harness_registry.models import BUILTIN_HARNESSES, UpdateHarnessRequest

    for hid in (
        "builtin-codex",
        "builtin-claude",
        "builtin-agy",
        "builtin-external-dsh",
        "builtin-opencode",
        "builtin-openclaw",
        "builtin-hermes",
    ):
        spec = next(item for item in BUILTIN_HARNESSES if item["id"] == hid)
        assert spec["timeout_seconds"] == 600, f"{hid} should default to 600s"

    req = UpdateHarnessRequest(timeout_seconds=1200)
    assert req.timeout_seconds == 1200

    client, _ = _make_harness_app(tmp_path)
    res = client.get("/api/research/harnesses")
    assert res.status_code == 200
    codex = next(it for it in res.json()["items"] if it["id"] == "builtin-codex")
    assert codex["timeout_seconds"] == 600
