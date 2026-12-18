"""Tests for unified rwb CLI, single-folder RWB_HOME, safe self-update, and local storage prefs."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest

from app.research_web.multiuser import data_bridge_installer as dbi
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from scripts import rwb_data_bridge as bridge_cli

ORIGIN = "https://rwb.tail1234.ts.net"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class _DummyPool:
    primary_user_id = "admin"

    def ensure_running(self, _user_id: str) -> int:
        return 0

    def is_running(self, _user_id: str) -> bool:
        return False

    def stop_all(self) -> None:
        return None


def _build_gateway_app(tmp_path: Path):
    accounts = AccountStore(tmp_path / "accounts")
    admin = accounts.create_user("admin", "AdminPass123!", role="admin")
    user_a = accounts.create_user("alice", "AlicePass123!", role="user")
    user_b = accounts.create_user("bob", "BobPass123!", role="user")
    pool = _DummyPool()
    pool.primary_user_id = admin.id
    app = create_gateway(
        accounts,
        pool,
        origin=ORIGIN,
        mcp_enabled=True,
    )
    return app, accounts, admin, user_a, user_b


def _login(client: httpx.Client, username: str, password: str) -> None:
    res = client.post(
        "/api/server/login",
        json={"username": username, "password": password},
        headers={"Origin": ORIGIN},
    )
    assert res.status_code == 200, res.text


def _create_pat(client: httpx.Client, label: str = "test-bridge") -> str:
    res = client.post(
        "/api/server/me/mcp-tokens",
        json={"label": label},
        headers={"Origin": ORIGIN},
    )
    assert res.status_code == 201, res.text
    return res.json()["token"]


def test_installer_scripts_syntax_and_security_contracts() -> None:
    sh = dbi.build_macos_install_script(f"{ORIGIN}/rwb")
    ps = dbi.build_windows_install_script(f"{ORIGIN}/rwb")
    mac_upd, win_upd = dbi.build_update_scripts("find_rwb_python() { return 0; }\n")

    for label, text in (("install.sh", sh), ("update-macos.command", mac_upd.decode("utf-8"))):
        res = subprocess.run(
            ["bash", "-n"], input=text, text=True, capture_output=True, check=False
        )
        assert res.returncode == 0, f"{label} bash -n failed: {res.stderr}"

    # Verify all embedded Python heredocs in install.sh compile cleanly.
    blocks = re.findall(r"<<'PYEOF'\n(.*?)\nPYEOF", sh, re.DOTALL)
    assert len(blocks) >= 2
    for idx, block in enumerate(blocks):
        compile(block, f"install_sh_pyeof_{idx}", "exec")

    # Zero token in URL query string; Authorization Bearer header required.
    assert "Authorization: Bearer $TOKEN" in sh
    assert "?token=" not in sh
    assert "RWB-BRIDGE-SHIM" in sh
    assert "xcode-select -p" in sh
    assert 'if [ -L "$POINTER_FILE" ]' in sh
    assert 'ln -sfn "releases/v$REMOTE_VER" "$TARGET_DIR/current"' in sh
    assert "grep -qF" in sh
    assert "/api/server/data-bridge/cjpy.whl" in sh
    assert "--no-index --no-deps" in sh
    assert "RWB_HOME_PICK" in sh
    assert "choose folder with prompt" in sh

    assert 'Authorization = "Bearer $Token"' in ps
    assert "?token=" not in ps
    assert "Get-FileHash" in ps
    assert "ReparsePoint" in ps
    assert "5GB" in ps
    assert "RWB-BRIDGE-SHIM" in ps
    assert "-UseBasicParsing" in ps
    assert "chcp 65001" in ps
    assert "UTF8Encoding" in ps
    assert "throw " in ps
    assert "/api/server/data-bridge/cjpy.whl" in ps
    assert "--no-index --no-deps" in ps
    assert "RWB_HOME_PICK" in ps
    assert "FolderBrowserDialog" in ps

    # Windows update batch file must not contain unescaped ')' inside if (...) blocks.
    win_text = win_upd.decode("utf-8")
    assert "update" in win_text
    assert ", ''" not in win_text

    # Starter ZIP includes both update-macos.command (0755, create_system=3) and update-windows.bat.
    from app.research_web.multiuser.data_bridge import build_client_bundle_zip

    raw_zip = build_client_bundle_zip(ORIGIN, PROJECT_ROOT)
    with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
        names = set(zf.namelist())
        assert "rwb-local-data-bridge/update-macos.command" in names
        assert "rwb-local-data-bridge/update-windows.bat" in names
        info = zf.getinfo("rwb-local-data-bridge/update-macos.command")
        assert info.create_system == 3
        assert (info.external_attr >> 16) & 0o777 == 0o755
        upd_mac_text = zf.read("rwb-local-data-bridge/update-macos.command").decode("utf-8")
        assert (
            subprocess.run(
                ["bash", "-n"], input=upd_mac_text, text=True, capture_output=True, check=False
            ).returncode
            == 0
        )


@pytest.mark.asyncio
async def test_manifest_script_and_installers_http_endpoints(tmp_path: Path) -> None:
    app, _accounts, _admin, _user_a, _user_b = _build_gateway_app(tmp_path)
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as anon:
        for path in (
            "/api/server/data-bridge/manifest",
            "/api/server/data-bridge/script",
            "/api/server/data-bridge/cjpy.whl",
            "/api/server/data-bridge/install.sh",
            "/api/server/data-bridge/install.ps1",
        ):
            assert (await anon.get(path)).status_code == 401

    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
        login = await client.post(
            "/api/server/login",
            json={"username": "alice", "password": "AlicePass123!"},
            headers={"Origin": ORIGIN},
        )
        assert login.status_code == 200
        pat_res = await client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "test-bridge"},
            headers={"Origin": ORIGIN},
        )
        assert pat_res.status_code == 201
        pat = pat_res.json()["token"]

    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as bearer:
        # Spoofed X-Forwarded-Host / X-Forwarded-Proto MUST NOT poison manifest or installers!
        headers = {
            "Authorization": f"Bearer {pat}",
            "X-Forwarded-Host": "evil.attacker.example",
            "X-Forwarded-Proto": "http",
        }
        m_resp = await bearer.get("/api/server/data-bridge/manifest", headers=headers)
        assert m_resp.status_code == 200
        assert m_resp.headers.get("cache-control") == "no-store"
        assert m_resp.headers.get("x-content-type-options") == "nosniff"
        manifest = m_resp.json()
        assert manifest["script_url"].startswith(ORIGIN)
        assert "evil.attacker.example" not in manifest["script_url"]
        assert manifest["latest_version"] == dbi.BRIDGE_LATEST_VERSION
        assert manifest["min_supported_version"] == dbi.BRIDGE_MIN_SUPPORTED_VERSION
        assert manifest["deps_fingerprint"] == dbi.BRIDGE_DEPS_FINGERPRINT
        assert "requests" in manifest["required_packages"]
        assert manifest["cjpy_wheel_filename"] == dbi.BRIDGE_CJPY_WHEEL_FILENAME
        assert len(manifest["cjpy_wheel_sha256"]) == 64
        assert manifest["cjpy_wheel_url"].startswith(ORIGIN)
        assert "evil.attacker.example" not in manifest["cjpy_wheel_url"]

        s_resp = await bearer.get("/api/server/data-bridge/script", headers=headers)
        assert s_resp.status_code == 200
        assert s_resp.headers.get("x-content-type-options") == "nosniff"
        assert s_resp.headers.get("x-rwb-script-sha256") == manifest["script_sha256"]
        assert hashlib.sha256(s_resp.content).hexdigest() == manifest["script_sha256"]

        cj_resp = await bearer.get("/api/server/data-bridge/cjpy.whl", headers=headers)
        assert cj_resp.status_code == 200
        assert cj_resp.headers.get("cache-control") == "no-store"
        assert cj_resp.headers.get("x-content-type-options") == "nosniff"
        assert cj_resp.headers.get("x-rwb-cjpy-sha256") == manifest["cjpy_wheel_sha256"]
        assert hashlib.sha256(cj_resp.content).hexdigest() == manifest["cjpy_wheel_sha256"]

        sh_resp = await bearer.get("/api/server/data-bridge/install.sh", headers=headers)
        assert sh_resp.status_code == 200
        assert sh_resp.headers.get("x-content-type-options") == "nosniff"
        assert "#!/bin/bash" in sh_resp.text
        assert f'RWB_SERVER_URL="{ORIGIN}"' in sh_resp.text
        assert 'if [ -n "${RWB_URL:-}" ]' in sh_resp.text
        assert "evil.attacker.example" not in sh_resp.text

        ps_resp = await bearer.get("/api/server/data-bridge/install.ps1", headers=headers)
        assert ps_resp.status_code == 200
        assert ps_resp.headers.get("x-content-type-options") == "nosniff"
        assert "Invoke-RestMethod" in ps_resp.text
        assert f"$ServerUrl = '{ORIGIN}'" in ps_resp.text
        assert "if ($env:RWB_URL)" in ps_resp.text
        assert "$ErrorActionPreference = 'Continue'" in ps_resp.text
        assert "evil.attacker.example" not in ps_resp.text

        # Explicitly allowlisted reverse-proxy host + prefix is honored while preserving HTTPS scheme.
        prev_trusted = os.environ.get("RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS")
        os.environ["RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS"] = "www.huaanifd.com"
        try:
            proxy_headers = {
                "Authorization": f"Bearer {pat}",
                "X-Forwarded-Host": "www.huaanifd.com",
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Prefix": "/rwb",
            }
            ps_proxy = await bearer.get(
                "/api/server/data-bridge/install.ps1", headers=proxy_headers
            )
            assert ps_proxy.status_code == 200
            assert "$ServerUrl = 'https://www.huaanifd.com/rwb'" in ps_proxy.text

            sh_proxy = await bearer.get("/api/server/data-bridge/install.sh", headers=proxy_headers)
            assert sh_proxy.status_code == 200
            assert 'RWB_SERVER_URL="https://www.huaanifd.com/rwb"' in sh_proxy.text

            m_proxy = await bearer.get("/api/server/data-bridge/manifest", headers=proxy_headers)
            assert m_proxy.status_code == 200
            assert m_proxy.json()["script_url"].startswith("https://www.huaanifd.com/rwb/")

            # Unlisted host remains rejected even when allowlist is configured.
            sh_unlisted = await bearer.get("/api/server/data-bridge/install.sh", headers=headers)
            assert sh_unlisted.status_code == 200
            assert f'RWB_SERVER_URL="{ORIGIN}"' in sh_unlisted.text
            assert "evil.attacker.example" not in sh_unlisted.text

            # Malicious RWB_URL passed to install.sh is rejected immediately with exit code 5.
            if shutil.which("bash"):
                bad_env = {**os.environ, "RWB_URL": "https://evil.com/rwb;id"}
                bad_proc = await asyncio.to_thread(
                    subprocess.run,
                    ["bash", "-s"],
                    input=sh_proxy.text,
                    text=True,
                    env=bad_env,
                    capture_output=True,
                    check=False,
                )
                assert bad_proc.returncode == 5
        finally:
            if prev_trusted is None:
                os.environ.pop("RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS", None)
            else:
                os.environ["RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS"] = prev_trusted


@pytest.mark.asyncio
async def test_poll_protocol_headers_disk_free_self_update_and_preferences_isolation(
    tmp_path: Path,
) -> None:
    app, _accounts, _admin, _user_a, _user_b = _build_gateway_app(tmp_path)
    transport = httpx.ASGITransport(app=app)

    async with (
        httpx.AsyncClient(transport=transport, base_url=ORIGIN) as alice_web,
        httpx.AsyncClient(transport=transport, base_url=ORIGIN) as bob_web,
    ):
        assert (
            await alice_web.post(
                "/api/server/login",
                json={"username": "alice", "password": "AlicePass123!"},
                headers={"Origin": ORIGIN},
            )
        ).status_code == 200
        alice_pat = (
            await alice_web.post(
                "/api/server/me/mcp-tokens",
                json={"label": "alice-bridge"},
                headers={"Origin": ORIGIN},
            )
        ).json()["token"]
        assert (
            await bob_web.post(
                "/api/server/login",
                json={"username": "bob", "password": "BobPass123!"},
                headers={"Origin": ORIGIN},
            )
        ).status_code == 200

        # Old v2.5.0 device connects -> poll returns protocol headers + disk_free_bytes stored.
        poll_old = await alice_web.post(
            "/api/server/data-bridge/poll",
            headers={"Authorization": f"Bearer {alice_pat}"},
            json={
                "client_id": "alice-old-01",
                "client_version": "2.5.0",
                "host_platform": "darwin",
                "mode": "standalone",
                "sources": ["cls"],
                "wait_seconds": 0.0,
                "disk_free_bytes": 128 * 1024 * 1024 * 1024,
            },
        )
        assert poll_old.status_code == 204
        assert poll_old.headers.get("x-rwb-bridge-latest-version") == dbi.BRIDGE_LATEST_VERSION
        assert poll_old.headers.get("x-rwb-bridge-min-version") == dbi.BRIDGE_MIN_SUPPORTED_VERSION

        st_resp = await alice_web.get("/api/server/data-bridge/status")
        assert st_resp.status_code == 200
        st_data = st_resp.json()
        assert st_data["disk_free_bytes"] == 128 * 1024 * 1024 * 1024
        assert st_data["update_available"] is True

        # v2.5.0 device rejects v2.6.0-only preferences/self-update with 409 bridge_upgrade_required.
        old_prefs = await alice_web.get("/api/server/data-bridge/preferences")
        assert old_prefs.status_code == 409
        assert old_prefs.json()["error"]["code"] == "bridge_upgrade_required"

        # Tenant isolation: bob cannot access alice's bridge preferences or self-update.
        bob_prefs = await bob_web.get("/api/server/data-bridge/preferences")
        assert bob_prefs.status_code == 409
        assert bob_prefs.json()["error"]["code"] == "local_data_bridge_offline"

        # Upgrade alice's device to v2.6.0 and verify live preferences dispatch.
        rwb_home = tmp_path / "alice-rwb-home"
        reports_dir = tmp_path / "alice-reports"
        reports_dir.mkdir(parents=True)
        executor = bridge_cli.LocalExecutor(mode="standalone", rwb_home=rwb_home)

        async def _bridge_worker() -> None:
            # First poll: connect v2.6.0 and receive PUT preferences job.
            p1 = await alice_web.post(
                "/api/server/data-bridge/poll",
                headers={"Authorization": f"Bearer {alice_pat}"},
                json={
                    "client_id": "alice-v26-01",
                    "client_version": "2.6.0",
                    "host_platform": "darwin",
                    "mode": "standalone",
                    "sources": ["cls"],
                    "wait_seconds": 3.0,
                    "disk_free_bytes": 256 * 1024 * 1024 * 1024,
                },
            )
            assert p1.status_code == 200
            assert p1.headers.get("x-rwb-bridge-latest-version") == dbi.BRIDGE_LATEST_VERSION
            job = p1.json()
            res = executor.execute(job["query"])
            sub = await alice_web.post(
                "/api/server/data-bridge/result",
                headers={"Authorization": f"Bearer {alice_pat}"},
                json={
                    "client_id": "alice-v26-01",
                    "job_id": job["job_id"],
                    "ok": True,
                    "result": res,
                },
            )
            assert sub.status_code == 200

        # Register v2.6.0 online first.
        reg = await alice_web.post(
            "/api/server/data-bridge/poll",
            headers={"Authorization": f"Bearer {alice_pat}"},
            json={
                "client_id": "alice-v26-01",
                "client_version": "2.6.0",
                "host_platform": "darwin",
                "mode": "standalone",
                "sources": ["cls"],
                "wait_seconds": 0.0,
            },
        )
        assert reg.status_code == 204

        # CSRF & page_matches checks on PUT /preferences and POST /self-update.
        csrf_bad = await alice_web.put(
            "/api/server/data-bridge/preferences",
            json={"client_id": "alice-v26-01", "cache_max_mb": 1024},
        )
        assert csrf_bad.status_code == 403
        page_bad = await alice_web.put(
            "/api/server/data-bridge/preferences",
            headers={"Origin": ORIGIN, "X-RWB-Page-User": _user_b.id},
            json={"client_id": "alice-v26-01", "cache_max_mb": 1024},
        )
        assert page_bad.status_code == 401
        upd_old = await alice_web.post(
            "/api/server/data-bridge/self-update",
            headers={"Origin": ORIGIN, "X-RWB-Page-User": _user_a.id},
            json={"client_id": "alice-old-01"},
        )
        assert upd_old.status_code == 409
        assert upd_old.json()["error"]["code"] == "bridge_upgrade_required"

        import asyncio

        worker = asyncio.create_task(_bridge_worker())
        await asyncio.sleep(0.05)
        put_resp = await alice_web.put(
            "/api/server/data-bridge/preferences",
            headers={"Origin": ORIGIN, "X-RWB-Page-User": _user_a.id},
            json={
                "client_id": "alice-v26-01",
                "cache_max_mb": 1024,
                "reports_dir": str(reports_dir),
            },
        )
        await worker
        assert put_resp.status_code == 200, put_resp.text
        data = put_resp.json()
        assert data["ok"] is True
        assert data["zero_server_secret"] is True
        assert data["cache_max_mb"] == 1024
        assert Path(data["reports_dir"]).resolve() == reports_dir.resolve()
        # Verify written strictly to local config.env with 0600 permissions.
        env_file = rwb_home / "config.env"
        assert env_file.is_file()
        env_text = env_file.read_text(encoding="utf-8")
        assert "RWB_BRIDGE_CACHE_MAX_MB=1024" in env_text
        assert f"RWB_BRIDGE_REPORTS_DIR={reports_dir.resolve()}" in env_text
        if os.name != "nt":
            assert stat.S_IMODE(env_file.stat().st_mode) == 0o600


def test_rwb_home_resolution_pointer_safety_and_legacy_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "userhome"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("RWB_HOME", raising=False)
    monkeypatch.delenv("RWB_BRIDGE_HOME", raising=False)

    # 1. Fresh user defaults to ~/.rwb.
    assert bridge_cli.resolve_rwb_home() == fake_home / ".rwb"

    # 2. Existing legacy ~/.rwb-bridge is honored automatically when ~/.rwb doesn't exist.
    legacy = fake_home / ".rwb-bridge"
    legacy.mkdir()
    assert bridge_cli.resolve_rwb_home() == legacy

    # 3. Pointer ~/.rwb-home overrides legacy.
    custom = tmp_path / "disk_d" / "rwb"
    custom.mkdir(parents=True)
    bridge_cli._write_rwb_home_pointer(custom)
    assert bridge_cli.resolve_rwb_home() == custom.resolve()

    # 4. Symlink pointer MUST be rejected.
    pointer = fake_home / ".rwb-home"
    pointer.unlink()
    pointer.symlink_to(tmp_path / "evil")
    with pytest.raises(RuntimeError, match="rwb_home_pointer_unsafe"):
        bridge_cli.resolve_rwb_home()
    pointer.unlink()

    # 5. Bare $HOME, symlink ~/.rwb, or symlink target directory MUST be rejected.
    with pytest.raises(RuntimeError, match="rwb_home_unsafe"):
        bridge_cli._validate_install_dir(fake_home)
    sym_target = tmp_path / "sym_dir"
    sym_target.symlink_to(custom)
    with pytest.raises(RuntimeError, match="rwb_home_unsafe"):
        bridge_cli._validate_install_dir(sym_target)
    (fake_home / ".rwb").symlink_to(custom)
    with pytest.raises(RuntimeError, match="rwb_home_unsafe"):
        bridge_cli.resolve_rwb_home()
    (fake_home / ".rwb").unlink()

    # 6. Windows low-disk auto-recommendation prefers D:\rwb when C: < 5 GB.
    monkeypatch.setattr(bridge_cli, "_platform_name", lambda: "windows")
    monkeypatch.setattr(
        bridge_cli,
        "get_disk_free_bytes",
        lambda p: 2 * 1024**3 if str(p).startswith(str(fake_home)) else 80 * 1024**3,
    )
    rec_path, reason = bridge_cli.recommend_install_dir(fake_home / ".rwb")
    assert reason == "low_disk_space_recommended"
    assert str(rec_path).startswith("D:")


def test_self_update_sha256_tamper_auto_rollback_and_manual_rollback(tmp_path: Path) -> None:
    home = tmp_path / "rwb"
    home.mkdir()
    # Seed initial v2.6.0 slot.
    v0_dir = home / "releases" / "v2.6.0"
    v0_dir.mkdir(parents=True)
    v0_script = b'import sys\nif "--version" in sys.argv: print("2.6.0")\n'
    (v0_dir / "rwb_data_bridge.py").write_bytes(v0_script)
    bridge_cli._switch_current_slot(home, v0_dir, "v2.6.0")

    v1_script = b'import sys\nif "--version" in sys.argv: print("2.6.1")\n'
    v1_sha = hashlib.sha256(v1_script).hexdigest()
    broken_script = b"def broken(:\n"
    broken_sha = hashlib.sha256(broken_script).hexdigest()

    state: dict[str, object] = {
        "version": "2.6.1",
        "sha": v1_sha,
        "script": v1_script,
        "deps_fp": "fp-abc123",
    }

    class _Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/server/data-bridge/manifest":
                body = json.dumps(
                    {
                        "latest_version": state["version"],
                        "min_supported_version": "2.0.0",
                        "script_sha256": state["sha"],
                        "deps_fingerprint": state["deps_fp"],
                        "required_packages": [],
                        "optional_packages": [],
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/api/server/data-bridge/script":
                data = state["script"]
                assert isinstance(data, bytes)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(data)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, _format, *_args):
            return None

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{port}"
        py_exe = Path(sys.executable)

        # 1. Tampered script bytes -> SHA-256 mismatch -> hard reject, current stays v2.6.0.
        state["sha"] = "0" * 64
        res_tamper = bridge_cli.perform_self_update(
            home, base_url, "rwb_pat_test_1234567890", python_exe=py_exe
        )
        assert res_tamper["ok"] is False
        assert res_tamper["error"] == "integrity_check_failed"
        assert res_tamper["exit_code"] == bridge_cli.EXIT_INTEGRITY_FAILED
        assert (home / "current.txt").read_text(encoding="utf-8").strip() == "v2.6.0"

        # 2. Broken syntax script with matching SHA-256 -> smoke check fails -> auto rollback.
        state["version"] = "2.6.2"
        state["sha"] = broken_sha
        state["script"] = broken_script
        res_broken = bridge_cli.perform_self_update(
            home, base_url, "rwb_pat_test_1234567890", python_exe=py_exe
        )
        assert res_broken["ok"] is False
        assert res_broken["error"] == "smoke_check_failed"
        assert res_broken["rolled_back"] is True
        assert not (home / "releases" / "v2.6.2").exists()
        assert (home / "current.txt").read_text(encoding="utf-8").strip() == "v2.6.0"

        # 2b. Same-version broken re-publish MUST NOT delete active live slot!
        state["version"] = "2.6.0"
        state["sha"] = broken_sha
        state["script"] = broken_script
        res_same_broken = bridge_cli.perform_self_update(
            home, base_url, "rwb_pat_test_1234567890", python_exe=py_exe
        )
        assert res_same_broken["ok"] is False
        assert res_same_broken["error"] == "smoke_check_failed"
        assert (home / "releases" / "v2.6.0" / "rwb_data_bridge.py").is_file()
        assert (home / "current" / "rwb_data_bridge.py").read_bytes() == v0_script

        # 2c. Same version + matching SHA-256 short-circuits cleanly (updated=False).
        state["version"] = "2.6.0"
        state["sha"] = hashlib.sha256(v0_script).hexdigest()
        state["script"] = v0_script
        res_noop = bridge_cli.perform_self_update(
            home, base_url, "rwb_pat_test_1234567890", python_exe=py_exe
        )
        assert res_noop["ok"] is True
        assert res_noop["updated"] is False
        assert res_noop["reason"] == "already_up_to_date"

        # 3. Valid v2.6.1 script -> atomic switch + deps fingerprint synced + previous.txt saved.
        venv_dir = home / "venv"
        venv_dir.mkdir()
        state["version"] = "2.6.1"
        state["sha"] = v1_sha
        state["script"] = v1_script
        res_ok = bridge_cli.perform_self_update(
            home, base_url, "rwb_pat_test_1234567890", python_exe=py_exe
        )
        assert res_ok["ok"] is True
        assert res_ok["version"] == "2.6.1"
        assert res_ok["previous_slot"] == "v2.6.0"
        assert (home / "current.txt").read_text(encoding="utf-8").strip() == "v2.6.1"
        assert (home / "previous.txt").read_text(encoding="utf-8").strip() == "v2.6.0"
        assert (venv_dir / ".deps-fingerprint").read_text(encoding="utf-8").strip() == "fp-abc123"

        # 4. Second deps sync with identical fingerprint skips pip cleanly (0ms).
        sync_again = bridge_cli._sync_venv_dependencies(
            home, {"deps_fingerprint": "fp-abc123"}, py_exe
        )
        assert sync_again["skipped"] is True
        assert sync_again["reason"] == "up_to_date"

        # 5. Path-traversal previous.txt + UTF-8 BOM current.txt handled safely by rollback!
        evil_dir = tmp_path / "evil"
        evil_dir.mkdir()
        (evil_dir / "rwb_data_bridge.py").write_bytes(b'print("PWNED")\n')
        (home / "previous.txt").write_text("../../evil\n", encoding="utf-8")
        (home / "current.txt").write_bytes(b"\xef\xbb\xbfv2.6.1\n")
        rb = bridge_cli.perform_rollback(home, python_exe=py_exe)
        assert rb["ok"] is True
        assert rb["rolled_back_to"] == "v2.6.0"
        assert (home / "current.txt").read_text(encoding="utf-8").strip() == "v2.6.0"
    finally:
        server.shutdown()
        server.server_close()


def test_instance_lock_pid_verification_proxy_bypass_and_doctor_redaction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. File lock guarantees single instance.
    lock_path = tmp_path / "logs" / "bridge.lock"
    lock1 = bridge_cli.BridgeInstanceLock(lock_path)
    lock2 = bridge_cli.BridgeInstanceLock(lock_path)
    assert lock1.acquire() is True
    assert lock2.acquire() is False
    lock1.release()
    assert lock2.acquire() is True
    lock2.release()

    # 2. Rich JSON PID record + legacy integer PID compatibility + non-bridge PID refusal.
    pid_file = tmp_path / "logs" / "bridge.pid"
    bridge_cli._write_pid_record(pid_file, script_path=Path(__file__), version="2.6.0")
    rec = bridge_cli._read_pid_record(pid_file)
    assert rec is not None and rec["pid"] == os.getpid() and rec["version"] == "2.6.0"
    # Current pytest process is not running rwb_data_bridge.py -> refuses mis-kill.
    assert bridge_cli._pid_is_bridge_process(os.getpid(), "/tmp/rwb_data_bridge.py") is False
    pid_file.write_text("999999\n", encoding="utf-8")
    assert bridge_cli._read_pid_record(pid_file)["pid"] == 999999

    # 3. Proxy bypass for loopback, Tailscale, and private LAN; keeps proxy for public internet.
    assert bridge_cli._should_bypass_proxy("https://mac-mini.tail947973.ts.net/api") is True
    assert bridge_cli._should_bypass_proxy("http://127.0.0.1:8088") is True
    assert bridge_cli._should_bypass_proxy("http://192.168.1.50:8088") is True
    assert bridge_cli._should_bypass_proxy("https://api.example.com/v1") is False

    # 4. Doctor --export redacts ALL tokens/secrets from exported log tail.
    home = tmp_path / "doc-home"
    logs_dir = home / "logs"
    logs_dir.mkdir(parents=True)
    secret_pat = "rwb_pat_super_secret_token_987654321"
    (logs_dir / "bridge.log").write_text(
        f"2026-12-18 [INFO] start\n"
        f"2026-12-18 [WARN] Authorization: Bearer {secret_pat}\n"
        f"2026-12-18 [WARN] CJ_KEY=my_secret_cj_key_xyz\n"
        f'2026-12-18 [WARN] {{"api_key": "json_secret_999", "password": "pw_secret_888"}}\n'
        f"2026-12-18 [WARN] https://alice:urlpass123@example.com/api Cookie: rwb_session=sess_abc\n",
        encoding="utf-8",
    )
    export_zip = tmp_path / "diag.zip"
    _report, code = bridge_cli.run_doctor(home, export_zip=str(export_zip))
    assert code == bridge_cli.EXIT_CONFIG_MISSING
    assert export_zip.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(export_zip.stat().st_mode) == 0o600
    with zipfile.ZipFile(export_zip, "r") as zf:
        log_tail = zf.read("bridge-log-tail-redacted.txt").decode("utf-8")
        doc_json = zf.read("doctor.json").decode("utf-8")
        for leaked in (
            secret_pat,
            "my_secret_cj_key_xyz",
            "json_secret_999",
            "pw_secret_888",
            "urlpass123",
            "sess_abc",
        ):
            assert leaked not in log_tail
            assert leaked not in doc_json
        assert "[REDACTED]" in log_tail


def test_cli_config_move_uninstall_and_bootstrap_bridge_passthrough(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.delenv("RWB_HOME", raising=False)
    monkeypatch.delenv("RWB_BRIDGE_HOME", raising=False)

    # 1. rwb install --dir <src> --no-autostart --json
    src_dir = tmp_path / "rwb-src"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = bridge_cli.main(
            [
                "install",
                "--dir",
                str(src_dir),
                "--url",
                ORIGIN,
                "--token",
                "rwb_pat_install_test_123456",
                "--no-autostart",
                "--yes",
                "--json",
            ]
        )
    assert rc == bridge_cli.EXIT_OK
    assert (src_dir / "config.env").is_file()
    assert (fake_home / ".rwb-home").read_text(encoding="utf-8").strip() == str(src_dir.resolve())

    # 2. rwb config updates cache_max_mb + reports_dir cleanly while preserving URL & token.
    rep_dir = tmp_path / "my-reports"
    rep_dir.mkdir()
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        rc2 = bridge_cli.main(
            ["config", "--cache-max-mb", "512", "--reports-dir", str(rep_dir), "--json"]
        )
    assert rc2 == bridge_cli.EXIT_OK
    cfg = json.loads(buf2.getvalue())
    assert cfg["cache_max_mb"] == 512
    assert Path(cfg["reports_dir"]).resolve() == rep_dir.resolve()
    env_text = (src_dir / "config.env").read_text(encoding="utf-8")
    assert "RWB_BRIDGE_TOKEN=rwb_pat_install_test_123456" in env_text
    assert "RWB_BRIDGE_CACHE_MAX_MB=512" in env_text

    # 3. rwb move relocates entire <RWB_HOME> including credentials, relative current symlink, and updates ~/.rwb-home.
    (src_dir / "connections" / "tinysoft.json").write_text('{"token":"secret"}', encoding="utf-8")
    dst_dir = tmp_path / "rwb-dst"
    buf3 = io.StringIO()
    with contextlib.redirect_stdout(buf3):
        rc3 = bridge_cli.main(["move", str(dst_dir), "--yes", "--json"])
    assert rc3 == bridge_cli.EXIT_OK
    assert not src_dir.exists()
    assert (dst_dir / "connections" / "tinysoft.json").is_file()
    assert (dst_dir / "current" / "rwb_data_bridge.py").is_file()
    if os.name != "nt" and (dst_dir / "current").is_symlink():
        assert not Path(os.readlink(dst_dir / "current")).is_absolute()
    assert (fake_home / ".rwb-home").read_text(encoding="utf-8").strip() == str(dst_dir.resolve())

    # 3b. rwb uninstall --purge refuses non-RWB directories and requires --yes in non-tty!
    non_rwb_dir = tmp_path / "unrelated-folder"
    non_rwb_dir.mkdir()
    (non_rwb_dir / "important.txt").write_text("keep me", encoding="utf-8")
    res_refuse, rc_refuse = bridge_cli.run_uninstall(non_rwb_dir, purge=True, yes=True)
    assert rc_refuse == bridge_cli.EXIT_INTEGRITY_FAILED
    assert res_refuse["error"] == "not_an_rwb_home"
    assert (non_rwb_dir / "important.txt").is_file()

    # 4. rwb uninstall preserves non-bridge ~/.local/bin/rwb, removes rwb-bridge & pointer.
    local_bin = fake_home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    full_rwb = local_bin / "rwb"
    full_rwb.write_text("#!/bin/bash\n# FULL-REPO-RWB\n", encoding="utf-8")
    bridge_shim = local_bin / "rwb-bridge"
    bridge_shim.write_text("#!/bin/bash\n# RWB-BRIDGE-SHIM\n", encoding="utf-8")

    buf4 = io.StringIO()
    with contextlib.redirect_stdout(buf4):
        rc4 = bridge_cli.main(["uninstall", "--yes", "--json"])
    assert rc4 == bridge_cli.EXIT_OK
    assert full_rwb.exists()  # Never deletes non-bridge rwb!
    assert not bridge_shim.exists()
    assert not (fake_home / ".rwb-home").exists()
    assert (dst_dir / "connections" / "tinysoft.json").is_file()  # Preserved without --purge.

    # 5. --purge removes <RWB_HOME> cleanly.
    buf5 = io.StringIO()
    with contextlib.redirect_stdout(buf5):
        rc5 = bridge_cli.main(["uninstall", "--dir", str(dst_dir), "--purge", "--yes", "--json"])
    assert rc5 == bridge_cli.EXIT_OK
    assert not dst_dir.exists()

    # 6. Full-repo `rwb bridge --version` passthrough via bootstrap.py.
    rwb_root_entry = PROJECT_ROOT / "rwb"
    if rwb_root_entry.is_file() and shutil.which("python3"):
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    f"import sys; sys.path.insert(0, {str(PROJECT_ROOT)!r}); "
                    "sys.argv = ['rwb', 'bridge', '--version']; "
                    "from research_workbench_entrypoint.bootstrap import main; "
                    "raise SystemExit(main())"
                ),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip() == bridge_cli.BRIDGE_CLIENT_VERSION


def test_run_once_auth_401_and_protocol_min_version_enforcement(tmp_path: Path) -> None:
    executor = bridge_cli.LocalExecutor(mode="standalone", rwb_home=tmp_path / "rwb")

    class _Fake401Client(bridge_cli.BridgeHTTPClient):
        def poll(self, **_kwargs):
            return 401, {"error": {"code": "invalid_token"}}

    with pytest.raises(RuntimeError, match="bridge_auth_failed_401"):
        bridge_cli.run_once(_Fake401Client(ORIGIN, "rwb_pat_expired_123456"), executor)

    class _FakeMinVerClient(bridge_cli.BridgeHTTPClient):
        def poll(self, **_kwargs):
            self.server_min_version = "9.0.0"
            return 204, None

    with pytest.raises(RuntimeError, match="bridge_protocol_upgrade_required"):
        bridge_cli.run_once(_FakeMinVerClient(ORIGIN, "rwb_pat_ok_123456"), executor)

    # Missing config exits with semantic code EXIT_CONFIG_MISSING (2).
    assert bridge_cli.main(["--url", "", "--token", ""]) == bridge_cli.EXIT_CONFIG_MISSING


def test_sync_venv_dependencies_cjpy_wheel_verify_and_tamper_reject(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "rwb"
    (home / "venv").mkdir(parents=True)
    wheel_bytes = b"PK\x03\x04fake-cjpy-wheel-content"
    wheel_sha = hashlib.sha256(wheel_bytes).hexdigest()

    class _FakeClient:
        def __init__(self, payload: bytes) -> None:
            self.payload = payload

        def _get(self, path: str, timeout: float = 30.0):
            assert path == "/api/server/data-bridge/cjpy.whl"
            return 200, self.payload, {}

    pip_calls: list[list[str]] = []

    def _fake_run(cmd, **_kwargs):
        pip_calls.append([str(c) for c in cmd])

        class _Done:
            returncode = 0
            stdout = ""
            stderr = ""

        return _Done()

    monkeypatch.setattr(bridge_cli.subprocess, "run", _fake_run)

    # 1. Tampered wheel bytes -> SHA-256 mismatch -> MUST NOT invoke pip install!
    res_bad = bridge_cli._sync_venv_dependencies(
        home,
        {
            "deps_fingerprint": "fp-cjpy-1",
            "required_packages": [],
            "optional_packages": [],
            "cjpy_wheel_filename": "cjpy-0.5.2-py3-none-any.whl",
            "cjpy_wheel_sha256": wheel_sha,
        },
        Path(sys.executable),
        client=_FakeClient(b"tampered-wheel"),
    )
    assert res_bad["synced"] is True
    assert res_bad["cjpy_installed"] is False
    assert pip_calls == []

    # 2. Valid wheel bytes -> SHA-256 matches -> offline install via --no-index --no-deps.
    res_ok = bridge_cli._sync_venv_dependencies(
        home,
        {
            "deps_fingerprint": "fp-cjpy-2",
            "required_packages": [],
            "optional_packages": [],
            "cjpy_wheel_filename": "cjpy-0.5.2-py3-none-any.whl",
            "cjpy_wheel_sha256": wheel_sha,
        },
        Path(sys.executable),
        client=_FakeClient(wheel_bytes),
    )
    assert res_ok["synced"] is True
    assert res_ok["cjpy_installed"] is True
    assert len(pip_calls) == 1
    assert "--no-index" in pip_calls[0]
    assert "--no-deps" in pip_calls[0]
    assert any(arg.endswith("cjpy-0.5.2-py3-none-any.whl") for arg in pip_calls[0])

    # 3. Transient network error downloading optional cjpy.whl must NOT fail self-update!
    class _FailingClient:
        def _get(self, _path: str, timeout: float = 30.0):
            raise TimeoutError("transient timeout")

    res_net = bridge_cli._sync_venv_dependencies(
        home,
        {
            "deps_fingerprint": "fp-cjpy-3",
            "required_packages": [],
            "optional_packages": [],
            "cjpy_wheel_filename": "cjpy-0.5.2-py3-none-any.whl",
            "cjpy_wheel_sha256": wheel_sha,
        },
        Path(sys.executable),
        client=_FailingClient(),
    )
    assert res_net["synced"] is True
    assert res_net["cjpy_installed"] is False


@pytest.mark.asyncio
async def test_pick_directory_endpoint_version_gate_and_executor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _accounts, _admin, _user_a, _user_b = _build_gateway_app(tmp_path)
    transport = httpx.ASGITransport(app=app)
    picked_dir = tmp_path / "my-pdf-reports"
    picked_dir.mkdir()

    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as alice_web:
        assert (
            await alice_web.post(
                "/api/server/login",
                json={"username": "alice", "password": "AlicePass123!"},
                headers={"Origin": ORIGIN},
            )
        ).status_code == 200
        pat = (
            await alice_web.post(
                "/api/server/me/mcp-tokens",
                json={"label": "alice-pick"},
                headers={"Origin": ORIGIN},
            )
        ).json()["token"]

        # v2.6.0 device -> rejected with 409 bridge_upgrade_required (needs >= 2.6.1).
        await alice_web.post(
            "/api/server/data-bridge/poll",
            headers={"Authorization": f"Bearer {pat}"},
            json={
                "client_id": "alice-v260",
                "client_version": "2.6.0",
                "host_platform": "darwin",
                "mode": "standalone",
                "sources": ["cls"],
                "wait_seconds": 0.0,
            },
        )
        old_res = await alice_web.post(
            "/api/server/data-bridge/pick-directory",
            headers={"Origin": ORIGIN, "X-RWB-Page-User": _user_a.id},
            json={"client_id": "alice-v260", "purpose": "reports_dir"},
        )
        assert old_res.status_code == 409
        assert old_res.json()["error"]["code"] == "bridge_upgrade_required"

        # Register v2.6.1 device and mock osascript / powershell output cleanly.
        await alice_web.post(
            "/api/server/data-bridge/poll",
            headers={"Authorization": f"Bearer {pat}"},
            json={
                "client_id": "alice-v261",
                "client_version": "2.6.1",
                "host_platform": "darwin",
                "mode": "standalone",
                "sources": ["cls"],
                "wait_seconds": 0.0,
            },
        )
        executor = bridge_cli.LocalExecutor(mode="standalone", rwb_home=tmp_path / "rwb-pick")

        class _FakeProc:
            returncode = 0
            stdout = str(picked_dir) + "\n"
            stderr = ""

        monkeypatch.setattr(bridge_cli.sys, "platform", "darwin")
        monkeypatch.setattr(bridge_cli.shutil, "which", lambda cmd: "/usr/bin/osascript")
        monkeypatch.setattr(bridge_cli.subprocess, "run", lambda *a, **kw: _FakeProc())

        async def _worker() -> None:
            p = await alice_web.post(
                "/api/server/data-bridge/poll",
                headers={"Authorization": f"Bearer {pat}"},
                json={
                    "client_id": "alice-v261",
                    "client_version": "2.6.1",
                    "host_platform": "darwin",
                    "mode": "standalone",
                    "sources": ["cls"],
                    "wait_seconds": 3.0,
                },
            )
            assert p.status_code == 200
            job = p.json()
            res = executor.execute(job["query"])
            sub = await alice_web.post(
                "/api/server/data-bridge/result",
                headers={"Authorization": f"Bearer {pat}"},
                json={
                    "client_id": "alice-v261",
                    "job_id": job["job_id"],
                    "ok": True,
                    "result": res,
                },
            )
            assert sub.status_code == 200

        # CSRF, page_matches, and cross-tenant isolation on POST /pick-directory.
        csrf_bad = await alice_web.post(
            "/api/server/data-bridge/pick-directory",
            json={"client_id": "alice-v261", "purpose": "reports_dir"},
        )
        assert csrf_bad.status_code == 403
        page_bad = await alice_web.post(
            "/api/server/data-bridge/pick-directory",
            headers={"Origin": ORIGIN, "X-RWB-Page-User": _user_b.id},
            json={"client_id": "alice-v261", "purpose": "reports_dir"},
        )
        assert page_bad.status_code == 401
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as bob_web:
            assert (
                await bob_web.post(
                    "/api/server/login",
                    json={"username": "bob", "password": "BobPass123!"},
                    headers={"Origin": ORIGIN},
                )
            ).status_code == 200
            bob_res = await bob_web.post(
                "/api/server/data-bridge/pick-directory",
                headers={"Origin": ORIGIN, "X-RWB-Page-User": _user_b.id},
                json={"client_id": "alice-v261", "purpose": "reports_dir"},
            )
            assert bob_res.status_code == 409
            assert bob_res.json()["error"]["code"] == "bridge_device_offline"

        worker = asyncio.create_task(_worker())
        await asyncio.sleep(0.05)
        ok_res = await alice_web.post(
            "/api/server/data-bridge/pick-directory",
            headers={"Origin": ORIGIN, "X-RWB-Page-User": _user_a.id},
            json={"client_id": "alice-v261", "purpose": "reports_dir"},
        )
        await worker
        assert ok_res.status_code == 200, ok_res.text
        data = ok_res.json()
        assert data["ok"] is True
        assert data["cancelled"] is False
        assert Path(data["path"]).resolve() == picked_dir.resolve()

        # Symlink target must be rejected.
        sym_dir = tmp_path / "sym-reports"
        sym_dir.symlink_to(picked_dir)

        class _FakeSymProc:
            returncode = 0
            stdout = str(sym_dir) + "\n"
            stderr = ""

        monkeypatch.setattr(bridge_cli.subprocess, "run", lambda *a, **kw: _FakeSymProc())
        with pytest.raises(RuntimeError, match="invalid_reports_dir"):
            executor.execute_prefs_pick_dir({"payload": {"purpose": "reports_dir"}})


def test_sync_venv_dependencies_skips_already_installed_packages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "rwb-fast-deps"
    (home / "venv").mkdir(parents=True)
    pip_calls: list[list[str]] = []

    real_run = bridge_cli.subprocess.run

    def _spy_run(cmd, *args, **kwargs):
        if "-m" in cmd and "pip" in cmd:
            pip_calls.append(list(cmd))

            class _Ok:
                returncode = 0
                stdout = ""
                stderr = ""

            return _Ok()
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(bridge_cli.subprocess, "run", _spy_run)

    # 1. All packages already importable (stdlib 'json', 'pathlib') -> zero pip calls.
    res_skip = bridge_cli._sync_venv_dependencies(
        home,
        {
            "deps_fingerprint": "fp-fast-1",
            "required_packages": ["json"],
            "optional_packages": ["pathlib"],
        },
        Path(sys.executable),
    )
    assert res_skip["synced"] is True
    assert pip_calls == []

    # 2. One missing package -> pip installs ONLY the missing package, without '-U'.
    res_miss = bridge_cli._sync_venv_dependencies(
        home,
        {
            "deps_fingerprint": "fp-fast-2",
            "required_packages": ["json"],
            "optional_packages": ["pathlib", "nonexistent_rwb_test_pkg_xyz"],
        },
        Path(sys.executable),
    )
    assert res_miss["synced"] is True
    assert len(pip_calls) == 1
    assert "nonexistent_rwb_test_pkg_xyz" in pip_calls[0]
    assert "pathlib" not in pip_calls[0]
    assert "-U" not in pip_calls[0]


@pytest.mark.asyncio
async def test_self_update_timeout_budget_exceeds_default_cap() -> None:
    from app.research_web.multiuser.data_bridge import DataBridgeError, LocalDataBridgeBroker

    mgr = LocalDataBridgeBroker()
    captured: list[float] = []
    orig_wait_for = asyncio.wait_for

    async def _capture_wait_for(aw, timeout):
        captured.append(float(timeout))
        return await orig_wait_for(aw, timeout=0.05)

    # Register a live device so dispatch reaches wait_for.
    await mgr.poll(
        "user-timeout",
        client_id="dev-1",
        client_version="2.6.1",
        host_platform="windows",
        mode="standalone",
        sources=["cls"],
        wait_seconds=0.0,
    )

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("app.research_web.multiuser.data_bridge.asyncio.wait_for", _capture_wait_for)
        with pytest.raises(DataBridgeError, match="local_data_bridge_timeout"):
            await mgr.dispatch_with_device(
                "user-timeout",
                {"capability": "bridge.self_update", "task": "bridge.self_update"},
                timeout=120.0,
            )
        with pytest.raises(DataBridgeError, match="local_data_bridge_timeout"):
            await mgr.dispatch_with_device(
                "user-timeout",
                {"capability": "bridge.prefs.get", "task": "bridge.prefs.get"},
                timeout=120.0,
            )
    assert captured == [120.0, 60.0]

    # Verify heartbeat TTL extends to 125s while bridge.self_update is in-flight so
    # concurrent /status checks between 45s and 120s never abort an active update.
    from app.research_web.multiuser.data_bridge import _PendingJob

    dev = mgr._users["user-timeout"].devices["dev-1"]
    base_ts = dev.last_seen_monotonic
    assert dev.is_live(base_ts + 60.0) is False
    loop = asyncio.get_running_loop()
    dev.in_flight["job-update"] = _PendingJob(
        job_id="job-update",
        query={"capability": "bridge.self_update", "task": "bridge.self_update"},
        future=loop.create_future(),
    )
    assert dev.is_live(base_ts + 60.0) is True
    assert dev.is_live(base_ts + 130.0) is False
    dev.in_flight.clear()
    assert dev.is_live(base_ts + 60.0) is False
