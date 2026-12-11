"""Contract tests for Milestone M5: external Harness connectivity & local reports read-only mount."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.research_web.mcp_facade.harness import HarnessTokenStore, sanitize_client_hint
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.data_bridge import (
    BRIDGE_MAX_PAYLOAD_BYTES,
    DataBridgeError,
    LocalDataBridgeBroker,
)
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import Backend
from scripts.dev_preview import DevPreviewMiddleware
from scripts.rwb_data_bridge import (
    REPORT_MARKDOWN_MAX_BYTES,
    REPORT_PDF_MAX_BYTES,
    LocalExecutor,
    build_parser,
)
from scripts.rwb_data_bridge import main as bridge_main

ORIGIN = "https://rwb.tail1234.ts.net"


class _FakePool:
    def __init__(self, keys: dict[str, str], primary_user_id: str | None = None):
        self._keys = dict(keys)
        self.primary_user_id = primary_user_id

    async def backend_for(self, user_id: str) -> Backend:
        return Backend("http://127.0.0.1:19999", self._keys[user_id])

    async def backend_for_readonly(self, user_id: str) -> Backend:
        return Backend("http://127.0.0.1:19999", self._keys[user_id])

    def verify_tenant_key(self, user_id: str, provided_key: str) -> bool:
        expected = self._keys.get(user_id)
        return bool(expected and provided_key == expected)

    async def stop(self, user_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


def _make_gateway(tmp_path: Path):
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root, clock=lambda: 1765440000.0)
    admin = accounts.create_user("admin", "AdminPass1234!", role="admin")
    alice = accounts.create_user("alice", "AlicePass1234!", role="user")
    bob = accounts.create_user("bob", "BobPass1234!", role="user")
    keys = {admin.id: "k" * 40, alice.id: "a" * 40, bob.id: "b" * 40}
    pool = _FakePool(keys, primary_user_id=admin.id)
    app = create_gateway(accounts, pool, origin=ORIGIN, mcp_enabled=True)
    return app, accounts, pool, admin, alice, bob


def test_bridge_cli_preserves_url_and_validates_reports_dir(tmp_path: Path):
    parser = build_parser()
    parsed = parser.parse_args(["--url", ORIGIN, "--reports-dir", str(tmp_path)])
    assert parsed.url == ORIGIN
    assert parsed.reports_dir == str(tmp_path)

    # Missing directory fails closed on startup.
    missing = tmp_path / "does-not-exist"
    assert bridge_main(["--check", "--reports-dir", str(missing)]) == 2

    # Regular file instead of directory fails closed on startup.
    regular_file = tmp_path / "file.txt"
    regular_file.write_text("hi", encoding="utf-8")
    assert bridge_main(["--check", "--reports-dir", str(regular_file)]) == 2

    # Unmounted by default.
    buf1 = io.StringIO()
    with contextlib.redirect_stdout(buf1):
        assert bridge_main(["--check"]) == 0
    unmounted_out = json.loads(buf1.getvalue())
    assert unmounted_out["reports_mounted"] is False
    assert unmounted_out["reports_root_name"] is None

    # Mounted directory check reports mounted metadata.
    reports_dir = tmp_path / "my-reports"
    reports_dir.mkdir()
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        assert bridge_main(["--check", "--reports-dir", str(reports_dir)]) == 0
    mounted_out = json.loads(buf2.getvalue())
    assert mounted_out["reports_mounted"] is True
    assert mounted_out["reports_root_name"] == "my-reports"


def test_local_executor_reports_list_read_and_traversal_guards(tmp_path: Path):
    reports = tmp_path / "reports"
    reports.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_secret = outside / "secret.md"
    outside_secret.write_text("# Top Secret", encoding="utf-8")

    # Unmounted executor fails with reports_dir_not_mounted.
    unmounted = LocalExecutor(mode="standalone", reports_dir=None)
    assert unmounted.reports_mount_info() == (False, None)
    with pytest.raises(RuntimeError, match="^reports_dir_not_mounted$"):
        unmounted.execute({"task": "reports.list"})
    with pytest.raises(RuntimeError, match="^reports_dir_not_mounted$"):
        unmounted.execute({"task": "reports.read", "rel_path": "note.md"})

    # Populate mounted reports directory.
    sub = reports / "macro"
    sub.mkdir()
    (sub / "outlook.markdown").write_text("# Macro Outlook\n\nGrowth stable.", encoding="utf-8")
    note = reports / "alpha.md"
    note.write_text("# Alpha Note", encoding="utf-8")
    txt = reports / "memo.txt"
    txt.write_text("Plain text memo", encoding="utf-8")
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
    (reports / "brief.pdf").write_bytes(pdf_bytes)
    (reports / ".hidden.md").write_text("hidden", encoding="utf-8")
    (reports / "ignored.py").write_text("print(1)", encoding="utf-8")

    # Symlink escapes outside mount root.
    (reports / "escape-file.md").symlink_to(outside_secret)
    (reports / "escape-dir").symlink_to(outside)

    # In-mount symlinks to hidden files/dirs, disallowed extensions, kind mismatch, and symlink loops.
    (reports / ".env").write_text("SECRET=123\n", encoding="utf-8")
    (reports / "secret.db").write_bytes(b"SQLite format 3\x00")
    hidden_sub = reports / ".hidden_sub"
    hidden_sub.mkdir()
    (hidden_sub / "internal.md").write_text("# Hidden Internal", encoding="utf-8")
    (reports / "sym_to_dotenv.md").symlink_to(reports / ".env")
    (reports / "alias.md").symlink_to(reports / "secret.db")
    (reports / "sym_hidden_dir").symlink_to(hidden_sub)
    (reports / "fake.pdf").symlink_to(note)
    (reports / "loop_a.md").symlink_to(reports / "loop_b.md")
    (reports / "loop_b.md").symlink_to(reports / "loop_a.md")
    (reports / "loop_dir_a").symlink_to(reports / "loop_dir_b")
    (reports / "loop_dir_b").symlink_to(reports / "loop_dir_a")

    executor = LocalExecutor(mode="standalone", reports_dir=reports)
    assert executor.reports_mount_info() == (True, "reports")

    listed = executor.execute({"task": "reports.list", "subpath": ""})
    assert listed["mounted"] is True
    assert listed["root_name"] == "reports"
    assert listed["subpath"] == ""
    names = [entry["name"] for entry in listed["entries"]]
    assert names[0] == "macro"
    assert set(names) == {"macro", "alpha.md", "memo.txt", "brief.pdf"}
    for skipped in (
        ".hidden.md",
        ".env",
        ".hidden_sub",
        "ignored.py",
        "secret.db",
        "escape-file.md",
        "escape-dir",
        "sym_to_dotenv.md",
        "alias.md",
        "sym_hidden_dir",
        "fake.pdf",
        "loop_a.md",
        "loop_b.md",
        "loop_dir_a",
        "loop_dir_b",
    ):
        assert skipped not in names

    # Subfolder list & dynamic freshness (no LocalQueryCache staleness).
    (sub / "fresh.md").write_text("# Fresh", encoding="utf-8")
    sub_listed = executor.execute({"task": "reports.list", "subpath": "macro"})
    assert sub_listed["subpath"] == "macro"
    assert {e["rel_path"] for e in sub_listed["entries"]} == {
        "macro/outlook.markdown",
        "macro/fresh.md",
    }

    # Read markdown, text, and PDF.
    md_res = executor.execute({"task": "reports.read", "rel_path": "macro/outlook.markdown"})
    assert md_res["kind"] == "markdown"
    assert "Macro Outlook" in md_res["content"]

    txt_res = executor.execute({"task": "reports.read", "rel_path": "memo.txt"})
    assert txt_res["kind"] == "markdown"
    assert txt_res["content"] == "Plain text memo"

    pdf_res = executor.execute({"task": "reports.read", "rel_path": "brief.pdf"})
    assert pdf_res["kind"] == "pdf"
    assert pdf_res["mime"] == "application/pdf"
    assert base64.b64decode(pdf_res["content_base64"]) == pdf_bytes

    # Traversal, absolute path, backslash, hidden symlink, symlink loop, and escape rejections.
    for bad in (
        "../outside/secret.md",
        "macro/../../outside/secret.md",
        "/etc/passwd",
        "..\\outside\\secret.md",
        "escape-file.md",
        "escape-dir/secret.md",
        "sym_to_dotenv.md",
        "sym_hidden_dir/internal.md",
        "loop_a.md",
        "",
    ):
        with pytest.raises(RuntimeError, match="^path_outside_mount$") as exc_info:
            executor.execute({"task": "reports.read", "rel_path": bad})
        assert str(reports) not in str(exc_info.value)

    for bad_sub in (
        "..",
        "macro/../../outside",
        "/etc",
        "escape-dir",
        "sym_hidden_dir",
        "loop_dir_a",
    ):
        with pytest.raises(RuntimeError, match="^path_outside_mount$"):
            executor.execute({"task": "reports.list", "subpath": bad_sub})

    # Unsupported extension (including symlink to disallowed ext or PDF/markdown mismatch) & missing file.
    for bad_ext in ("ignored.py", "alias.md", "fake.pdf"):
        with pytest.raises(RuntimeError, match="^unsupported_extension$"):
            executor.execute({"task": "reports.read", "rel_path": bad_ext})
    with pytest.raises(RuntimeError, match="^file_not_found$"):
        executor.execute({"task": "reports.read", "rel_path": "nonexistent.md"})
    with pytest.raises(RuntimeError, match="^file_not_found$"):
        executor.execute({"task": "reports.read", "rel_path": ".hidden.md"})

    # Size caps: > 2 MiB markdown & > 15 MiB PDF.
    big_md = reports / "big.md"
    big_md.write_bytes(b"a" * (REPORT_MARKDOWN_MAX_BYTES + 1))
    with pytest.raises(RuntimeError, match="^file_too_large$"):
        executor.execute({"task": "reports.read", "rel_path": "big.md"})

    big_pdf = reports / "big.pdf"
    with open(big_pdf, "wb") as handle:
        handle.seek(REPORT_PDF_MAX_BYTES)
        handle.write(b"\x00")
    with pytest.raises(RuntimeError, match="^file_too_large$"):
        executor.execute({"task": "reports.read", "rel_path": "big.pdf"})


def test_broker_24mib_cap_and_reports_mount_status():
    assert BRIDGE_MAX_PAYLOAD_BYTES == 24 * 1024 * 1024

    async def _run():
        broker = LocalDataBridgeBroker()
        with pytest.raises(DataBridgeError) as off_exc:
            await broker.call_reports_task("u1", "reports.list", {"subpath": ""})
        assert off_exc.value.code == "local_data_bridge_offline"
        assert off_exc.value.status == 409

        # Connect without reports mount -> reports_dir_not_mounted (400).
        await broker.poll(
            "u1",
            client_id="u1-mac",
            host_platform="darwin",
            mode="standalone",
            sources=["cls"],
            wait_seconds=0,
            reports_mounted=False,
        )
        st = await broker.status("u1")
        assert st["reports_mounted"] is False
        assert st["reports_root_name"] is None
        with pytest.raises(DataBridgeError) as unmounted_exc:
            await broker.call_reports_task("u1", "reports.list", {"subpath": ""})
        assert unmounted_exc.value.code == "reports_dir_not_mounted"
        assert unmounted_exc.value.status == 400

        # Connect with reports mount and verify ~20 MiB result succeeds (< 24 MiB cap).
        poll_task = asyncio.create_task(
            broker.poll(
                "u1",
                client_id="u1-mac",
                host_platform="darwin",
                mode="standalone",
                sources=["cls"],
                wait_seconds=5.0,
                reports_mounted=True,
                reports_root_name="workstation-reports",
            )
        )
        await asyncio.sleep(0.05)
        st2 = await broker.status("u1")
        assert st2["reports_mounted"] is True
        assert st2["reports_root_name"] == "workstation-reports"

        read_task = asyncio.create_task(
            broker.call_reports_task("u1", "reports.read", {"rel_path": "large.pdf"}, timeout=5.0)
        )
        job = await poll_task
        assert job is not None
        large_b64 = "A" * (20 * 1024 * 1024)
        await broker.submit_result(
            "u1",
            client_id="u1-mac",
            job_id=job["job_id"],
            ok=True,
            result={"kind": "pdf", "content_base64": large_b64},
        )
        res = await read_task
        assert len(res["content_base64"]) == 20 * 1024 * 1024

        # Over 24 MiB still rejected with 413.
        poll_task2 = asyncio.create_task(
            broker.poll(
                "u1",
                client_id="u1-mac",
                host_platform="darwin",
                mode="standalone",
                sources=["cls"],
                wait_seconds=5.0,
                reports_mounted=True,
                reports_root_name="workstation-reports",
            )
        )
        await asyncio.sleep(0.05)
        read_task2 = asyncio.create_task(
            broker.call_reports_task("u1", "reports.read", {"rel_path": "too-big.pdf"}, timeout=5.0)
        )
        job2 = await poll_task2
        assert job2 is not None
        with pytest.raises(DataBridgeError) as cap_exc:
            await broker.submit_result(
                "u1",
                client_id="u1-mac",
                job_id=job2["job_id"],
                ok=True,
                result={"kind": "pdf", "content_base64": "B" * (24 * 1024 * 1024)},
            )
        assert cap_exc.value.status == 413
        read_task2.cancel()
        with pytest.raises(asyncio.CancelledError):
            await read_task2

    asyncio.run(_run())


def test_gateway_local_reports_routes_error_mapping_and_raw_pdf(tmp_path: Path):
    app, _accounts, _pool, _admin, _alice, _bob = _make_gateway(tmp_path)
    reports = tmp_path / "alice-reports"
    reports.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("outside", encoding="utf-8")
    (reports / "escape.md").symlink_to(outside)
    (reports / "note.md").write_text("# Alice Research Note\n\nBody.", encoding="utf-8")
    (reports / "script.py").write_text("print(1)", encoding="utf-8")
    (reports / "big.md").write_bytes(b"x" * (REPORT_MARKDOWN_MAX_BYTES + 10))
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
    (reports / "deck.pdf").write_bytes(pdf_bytes)

    executor = LocalExecutor(mode="standalone", reports_dir=reports)

    with TestClient(app, base_url=ORIGIN) as client:
        # Unauthenticated rejected.
        assert client.get("/api/server/local-reports").status_code == 401

        # Alice logs in and mints PAT.
        assert (
            client.post(
                "/api/server/login",
                json={"username": "alice", "password": "AlicePass1234!"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        alice_pat = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "alice-workstation"},
            headers={"Origin": ORIGIN},
        ).json()["token"]

        # Bridge offline -> 409.
        off = client.get("/api/server/local-reports")
        assert off.status_code == 409
        assert off.json()["error"]["code"] == "local_data_bridge_offline"

        # Bridge online without reports mount -> 400.
        assert (
            client.post(
                "/api/server/data-bridge/poll",
                json={
                    "client_id": "alice-laptop",
                    "host_platform": "darwin",
                    "mode": "standalone",
                    "sources": ["cls"],
                    "wait_seconds": 0,
                    "reports_mounted": False,
                },
                headers={"Authorization": f"Bearer {alice_pat}"},
            ).status_code
            == 204
        )
        unmounted = client.get("/api/server/local-reports")
        assert unmounted.status_code == 400
        assert unmounted.json()["error"]["code"] == "reports_dir_not_mounted"

        # Now run a bridge worker thread with mounted reports dir.
        stop_flag = threading.Event()

        def _bridge_worker():
            while not stop_flag.is_set():
                resp = client.post(
                    "/api/server/data-bridge/poll",
                    json={
                        "client_id": "alice-laptop",
                        "host_platform": "darwin",
                        "mode": "standalone",
                        "sources": ["cls"],
                        "wait_seconds": 0.4,
                        "reports_mounted": True,
                        "reports_root_name": "alice-reports",
                    },
                    headers={"Authorization": f"Bearer {alice_pat}"},
                )
                if resp.status_code == 200:
                    job = resp.json()
                    try:
                        res = executor.execute(job["query"])
                        client.post(
                            "/api/server/data-bridge/result",
                            json={
                                "client_id": "alice-laptop",
                                "job_id": job["job_id"],
                                "ok": True,
                                "result": res,
                            },
                            headers={"Authorization": f"Bearer {alice_pat}"},
                        )
                    except Exception as exc:  # noqa: BLE001
                        code = str(exc).split(":", 1)[0].strip().lower()
                        client.post(
                            "/api/server/data-bridge/result",
                            json={
                                "client_id": "alice-laptop",
                                "job_id": job["job_id"],
                                "ok": False,
                                "error_code": code,
                            },
                            headers={"Authorization": f"Bearer {alice_pat}"},
                        )

        worker = threading.Thread(target=_bridge_worker, daemon=True)
        worker.start()
        try:
            # Wait briefly until bridge registers reports_mounted=True.
            for _ in range(30):
                st = client.get("/api/server/data-bridge/status").json()
                if st.get("reports_mounted"):
                    break
                time.sleep(0.05)

            listed = client.get("/api/server/local-reports")
            assert listed.status_code == 200
            assert listed.json()["root_name"] == "alice-reports"
            assert {e["name"] for e in listed.json()["entries"]} == {
                "note.md",
                "deck.pdf",
                "big.md",
            }

            # Read markdown JSON.
            md_resp = client.get("/api/server/local-reports/file", params={"path": "note.md"})
            assert md_resp.status_code == 200
            assert md_resp.json()["kind"] == "markdown"
            assert "Alice Research Note" in md_resp.json()["content"]

            # Read PDF raw=1 with inline & nosniff & SAMEORIGIN frame headers.
            pdf_raw = client.get(
                "/api/server/local-reports/file",
                params={"path": "deck.pdf", "raw": 1},
            )
            assert pdf_raw.status_code == 200
            assert pdf_raw.headers["content-type"] == "application/pdf"
            assert pdf_raw.headers["content-disposition"] == "inline"
            assert pdf_raw.headers["x-content-type-options"] == "nosniff"
            assert pdf_raw.headers["x-frame-options"] == "SAMEORIGIN"
            assert "frame-ancestors 'self'" in pdf_raw.headers["content-security-policy"]
            assert pdf_raw.content == pdf_bytes

            # Explicit error mappings: 403 / 400 / 404 / 413.
            trav = client.get("/api/server/local-reports/file", params={"path": "../outside.md"})
            assert trav.status_code == 403
            assert trav.json()["error"]["code"] == "path_outside_mount"

            sym = client.get("/api/server/local-reports/file", params={"path": "escape.md"})
            assert sym.status_code == 403
            assert sym.json()["error"]["code"] == "path_outside_mount"

            ext = client.get("/api/server/local-reports/file", params={"path": "script.py"})
            assert ext.status_code == 400
            assert ext.json()["error"]["code"] == "unsupported_extension"

            missing = client.get("/api/server/local-reports/file", params={"path": "missing.md"})
            assert missing.status_code == 404
            assert missing.json()["error"]["code"] == "file_not_found"

            big = client.get("/api/server/local-reports/file", params={"path": "big.md"})
            assert big.status_code == 413
            assert big.json()["error"]["code"] == "file_too_large"

            # Verify admin /api/server/users sees Alice's reports mount status & Bob stays isolated.
            assert (
                client.post(
                    "/api/server/login",
                    json={"username": "admin", "password": "AdminPass1234!"},
                    headers={"Origin": ORIGIN},
                ).status_code
                == 200
            )
            users_resp = client.get("/api/server/users")
            assert users_resp.status_code == 200
            by_name = {u["username"]: u for u in users_resp.json()["items"]}
            assert by_name["alice"]["data_bridge"]["reports_mounted"] is True
            assert by_name["alice"]["data_bridge"]["reports_root_name"] == "alice-reports"
            assert by_name["bob"]["data_bridge"]["reports_mounted"] is False

            # Bob cannot see Alice's bridge mount.
            assert (
                client.post(
                    "/api/server/login",
                    json={"username": "bob", "password": "BobPass1234!"},
                    headers={"Origin": ORIGIN},
                ).status_code
                == 200
            )
            bob_res = client.get("/api/server/local-reports")
            assert bob_res.status_code == 409
            assert bob_res.json()["error"]["code"] == "local_data_bridge_offline"
        finally:
            stop_flag.set()
            worker.join(timeout=3.0)


def test_gateway_large_bridge_result_up_to_20mib(tmp_path: Path):
    app, _accounts, _pool, _admin, _alice, _bob = _make_gateway(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        assert (
            client.post(
                "/api/server/login",
                json={"username": "alice", "password": "AlicePass1234!"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        alice_pat = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "large-pdf"},
            headers={"Origin": ORIGIN},
        ).json()["token"]

        large_b64 = "Q" * (20 * 1024 * 1024)
        stop_flag = threading.Event()

        def _worker():
            while not stop_flag.is_set():
                poll = client.post(
                    "/api/server/data-bridge/poll",
                    json={
                        "client_id": "alice-laptop",
                        "host_platform": "darwin",
                        "mode": "standalone",
                        "sources": [],
                        "wait_seconds": 0.4,
                        "reports_mounted": True,
                        "reports_root_name": "docs",
                    },
                    headers={"Authorization": f"Bearer {alice_pat}"},
                )
                if poll.status_code == 200:
                    job = poll.json()
                    sub = client.post(
                        "/api/server/data-bridge/result",
                        json={
                            "client_id": "alice-laptop",
                            "job_id": job["job_id"],
                            "ok": True,
                            "result": {
                                "kind": "pdf",
                                "name": "big15.pdf",
                                "rel_path": "big15.pdf",
                                "ext": ".pdf",
                                "size": 15 * 1024 * 1024,
                                "mime": "application/pdf",
                                "content_base64": large_b64,
                            },
                        },
                        headers={"Authorization": f"Bearer {alice_pat}"},
                    )
                    assert sub.status_code == 200
                    return

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        try:
            for _ in range(30):
                if client.get("/api/server/data-bridge/status").json().get("reports_mounted"):
                    break
                time.sleep(0.05)
            resp = client.get("/api/server/local-reports/file", params={"path": "big15.pdf"})
            assert resp.status_code == 200
            assert len(resp.json()["content_base64"]) == 20 * 1024 * 1024
        finally:
            stop_flag.set()
            thread.join(timeout=3.0)


def test_harness_connectivity_tracking_and_dynamic_endpoint_url(tmp_path: Path):
    assert sanitize_client_hint("claude-code/2.1.0") == "ClaudeCode"
    assert sanitize_client_hint("OpenAI Codex CLI") == "Codex"
    assert sanitize_client_hint("Cursor-IDE/1.0") == "Cursor"
    assert len(sanitize_client_hint("CustomAgent_" + "x" * 64) or "") <= 32
    assert sanitize_client_hint("\x00\x1b") is None

    app, _accounts, _pool, _admin, _alice, _bob = _make_gateway(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        assert (
            client.post(
                "/api/server/login",
                json={"username": "alice", "password": "AlicePass1234!"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        initial = client.get(
            "/api/server/me/mcp-tokens",
            headers={
                "X-Forwarded-Host": "team.example.org",
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Prefix": "/rwb",
            },
        )
        assert initial.status_code == 200
        init_json = initial.json()
        assert init_json["allowed"] is True
        assert init_json["endpoint_url"] == "https://team.example.org/rwb/mcp/harness"
        assert init_json["last_connected_at"] is None
        assert init_json["last_client_hint"] is None

        raw_token = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "claude"},
            headers={"Origin": ORIGIN},
        ).json()["token"]

        # DataBridge poll alone must NOT mark Harness MCP as connected.
        assert (
            client.post(
                "/api/server/data-bridge/poll",
                json={"client_id": "alice-mac", "sources": ["cls"], "wait_seconds": 0},
                headers={"Authorization": f"Bearer {raw_token}"},
            ).status_code
            == 204
        )
        after_bridge = client.get("/api/server/me/mcp-tokens").json()
        assert after_bridge["last_connected_at"] is None
        assert after_bridge["last_client_hint"] is None

        # Valid /mcp/harness initialize records last_connected_at + sanitized client hint.
        mcp_resp = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "claude-code-cli"},
                },
            },
            headers={"Authorization": f"Bearer {raw_token}"},
        )
        assert mcp_resp.status_code == 200

        # Subsequent tools/list with generic User-Agent preserves "ClaudeCode".
        list_resp = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            headers={
                "Authorization": f"Bearer {raw_token}",
                "User-Agent": "python-httpx/0.27.0",
            },
        )
        assert list_resp.status_code == 200

        connected = client.get("/api/server/me/mcp-tokens").json()
        assert connected["endpoint_url"] == f"{ORIGIN}/mcp/harness"
        assert connected["last_connected_at"] == 1765440000.0
        assert connected["last_client_hint"] == "ClaudeCode"

        # X-RWB-Client overrides to Cursor cleanly.
        ping_resp = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 3, "method": "ping"},
            headers={"Authorization": f"Bearer {raw_token}", "X-RWB-Client": "Cursor Desktop"},
        )
        assert ping_resp.status_code == 200
        updated = client.get("/api/server/me/mcp-tokens").json()
        assert updated["last_client_hint"] == "Cursor"


def test_harness_token_store_migration_on_legacy_table(tmp_path: Path):
    store = AccountStore(tmp_path / "accounts", clock=lambda: 1234.0)
    alice = store.create_user("alice", "AlicePass1234!")
    with store._connection() as db:
        db.execute("""
            CREATE TABLE mcp_api_tokens (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                label TEXT NOT NULL,
                token_prefix TEXT NOT NULL,
                token_hash TEXT UNIQUE NOT NULL,
                scopes TEXT NOT NULL,
                created_at REAL NOT NULL,
                expires_at REAL,
                last_used_at REAL,
                revoked INTEGER NOT NULL DEFAULT 0
            )
            """)
    tokens = HarnessTokenStore(store)
    _raw, info = tokens.create_token(alice.id, label="codex")
    tokens.record_token_used(info.id, client_hint="codex-agent")
    summary = tokens.connectivity_summary(alice.id)
    assert summary == {"last_connected_at": 1234.0, "last_client_hint": "Codex"}


def test_dev_preview_m5_local_reports_and_mcp_connectivity(tmp_path: Path):
    async def _noop_app(scope, receive, send):
        return None

    middleware = DevPreviewMiddleware(
        _noop_app,
        web_port=18088,
        runtime_port=13081,
        dev_home=tmp_path,
    )

    async def _exercise():
        transport = httpx.ASGITransport(app=middleware)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:18088") as c:
            # Admin mcp-tokens shows dynamic endpoint_url & connected state.
            tok_admin = await c.get("/api/server/me/mcp-tokens")
            assert tok_admin.status_code == 200
            admin_body = tok_admin.json()
            assert admin_body["endpoint_url"] == "http://127.0.0.1:18088/mcp/harness"
            assert admin_body["last_connected_at"] is not None
            assert admin_body["last_client_hint"] == "ClaudeCode"

            # Local reports list & subfolder list.
            listed = await c.get("/api/server/local-reports")
            assert listed.status_code == 200
            list_json = listed.json()
            assert list_json["mounted"] is True
            assert list_json["root_name"] == "local-reports"
            names = {e["name"] for e in list_json["entries"]}
            assert {"macro", "quarterly-strategy-note.md", "sector-brief.pdf"}.issubset(names)

            sub = await c.get("/api/server/local-reports", params={"subpath": "macro"})
            assert sub.status_code == 200
            assert sub.json()["entries"][0]["rel_path"] == "macro/macro-outlook.md"

            # Read markdown & raw PDF.
            md = await c.get(
                "/api/server/local-reports/file",
                params={"path": "quarterly-strategy-note.md"},
            )
            assert md.status_code == 200
            assert md.json()["kind"] == "markdown"

            pdf_raw = await c.get(
                "/api/server/local-reports/file",
                params={"path": "sector-brief.pdf", "raw": 1},
            )
            assert pdf_raw.status_code == 200
            assert pdf_raw.headers["content-type"] == "application/pdf"
            assert pdf_raw.headers["content-disposition"] == "inline"
            assert pdf_raw.headers["x-content-type-options"] == "nosniff"
            assert pdf_raw.content.startswith(b"%PDF-1.4")

            # Traversal, missing, and unsupported extension checks.
            assert (
                await c.get("/api/server/local-reports/file", params={"path": "../secret.md"})
            ).status_code == 403
            assert (
                await c.get("/api/server/local-reports/file", params={"path": "missing.md"})
            ).status_code == 404
            assert (
                await c.get("/api/server/local-reports/file", params={"path": "bad.exe"})
            ).status_code == 400

            # Switch to non-primary test account.
            c.cookies.set("rwb_dev_user", "dev-user")
            tok_user = await c.get("/api/server/me/mcp-tokens")
            assert tok_user.status_code == 200
            assert tok_user.json()["last_connected_at"] is None
            assert (await c.get("/api/server/local-reports")).status_code == 200

            # Live-bridge raw=1 markdown parity in DevPreviewMiddleware.
            c.cookies.set("rwb_dev_user", "dev-admin")

            async def _live_bridge_worker():
                job = await middleware._dev_data_bridge.poll(
                    "dev-admin",
                    client_id="dev-mac",
                    host_platform="darwin",
                    mode="standalone",
                    sources=[],
                    wait_seconds=2.0,
                    reports_mounted=True,
                    reports_root_name="live-reports",
                )
                assert job is not None
                await middleware._dev_data_bridge.submit_result(
                    "dev-admin",
                    client_id="dev-mac",
                    job_id=job["job_id"],
                    ok=True,
                    result={
                        "kind": "markdown",
                        "name": "live-note.md",
                        "rel_path": "live-note.md",
                        "ext": ".md",
                        "size": 15,
                        "content": "# Live Note\n\nHi",
                    },
                )

            await middleware._dev_data_bridge.poll(
                "dev-admin",
                client_id="dev-mac",
                host_platform="darwin",
                mode="standalone",
                sources=[],
                wait_seconds=0.0,
                reports_mounted=True,
                reports_root_name="live-reports",
            )
            worker_task = asyncio.create_task(_live_bridge_worker())
            await asyncio.sleep(0.02)
            live_md_raw = await c.get(
                "/api/server/local-reports/file",
                params={"path": "live-note.md", "raw": 1},
            )
            await worker_task
            assert live_md_raw.status_code == 200
            assert live_md_raw.headers["content-type"] == "text/markdown; charset=utf-8"
            assert live_md_raw.headers["content-disposition"] == "inline"
            assert live_md_raw.headers["x-content-type-options"] == "nosniff"
            assert live_md_raw.text == "# Live Note\n\nHi"

    asyncio.run(_exercise())
