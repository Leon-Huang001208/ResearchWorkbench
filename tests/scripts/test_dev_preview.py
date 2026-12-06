"""Black-box acceptance and unit tests for scripts/dev_preview.py and scripts/dev_preview.sh."""

from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from starlette.middleware.gzip import GZipMiddleware

from app.research_web import runtime_auth, shell_assets

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PY = REPO_ROOT / "scripts" / "dev_preview.py"
SCRIPT_SH = REPO_ROOT / "scripts" / "dev_preview.sh"
PROD_HOME = Path.home() / ".research-workbench"
PROD_PORTS = (8088, 3081, 8089)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _two_free_ports() -> tuple[int, int]:
    first = _free_port()
    while first in PROD_PORTS:
        first = _free_port()
    second = _free_port()
    while second == first or second in PROD_PORTS:
        second = _free_port()
    return first, second


def _run_cli(
    *args: str,
    env: dict[str, str] | None = None,
    use_shell_wrapper: bool = False,
) -> subprocess.CompletedProcess[str]:
    merged_env = os.environ.copy()
    if env:
        merged_env.update(env)
    cmd = [str(SCRIPT_SH), *args] if use_shell_wrapper else [sys.executable, str(SCRIPT_PY), *args]
    return subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        env=merged_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


def _load_dev_preview():
    return importlib.import_module("scripts.dev_preview")


def _make_fake_frontend_repo(tmp_path: Path) -> tuple[Path, Path, Path]:
    base = tmp_path.resolve()
    repo = base / "repo"
    app_root = repo / "app" / "research_web"
    frontend = app_root / "ui_frontend"
    ui_dir = app_root / "ui"
    (frontend / "src").mkdir(parents=True)
    ui_dir.mkdir(parents=True)

    real_frontend = REPO_ROOT / "app" / "research_web" / "ui_frontend"
    (frontend / "package.json").write_text(
        (real_frontend / "package.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (frontend / "package-lock.json").write_text(
        (real_frontend / "package-lock.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (frontend / "tsconfig.json").write_text(
        '{"compilerOptions": {"strict": true}}\n', encoding="utf-8"
    )
    (frontend / "vite.config.mjs").write_text("export default {};\n", encoding="utf-8")
    (frontend / "src" / "main.tsx").write_text(
        "export const label = 'initial';\n", encoding="utf-8"
    )
    (frontend / ".hidden_ignored").write_text("ignore-me\n", encoding="utf-8")
    (frontend / ".dotdir").mkdir()
    (frontend / ".dotdir" / "ignored.ts").write_text("export const x = 1;\n", encoding="utf-8")

    dev_home = base / "dev-home"
    dev_home.mkdir(mode=0o700)
    return repo, app_root, dev_home


class TestPathIsolationGuard:
    """Reject production ~/.research-workbench and symlinks; enforce 0700 on isolated homes."""

    @pytest.mark.parametrize(
        "bad_home",
        [
            PROD_HOME,
            PROD_HOME / "nested-dev-preview",
            PROD_HOME / "current",
        ],
    )
    def test_rejects_production_home_and_subdirectories(self, bad_home: Path) -> None:
        for subcommand in ("doctor", "status", "start", "stop", "build-ui"):
            result = _run_cli(subcommand, "--home", str(bad_home), "--json")
            assert (
                result.returncode != 0
            ), f"{subcommand} must fail closed for production path {bad_home}"
        nested = PROD_HOME / "nested-dev-preview"
        assert not nested.exists()

    def test_rejects_symlink_home_directory(self, tmp_path: Path) -> None:
        base = tmp_path.resolve()
        real_home = base / "real-dev-home"
        real_home.mkdir(mode=0o700)
        symlink_home = base / "symlink-dev-home"
        symlink_home.symlink_to(real_home)

        web_port, runtime_port = _two_free_ports()
        result = _run_cli(
            "doctor",
            "--home",
            str(symlink_home),
            "--web-port",
            str(web_port),
            "--runtime-port",
            str(runtime_port),
            "--json",
        )
        assert result.returncode != 0

    def test_rejects_symlink_managed_subdirectory(self, tmp_path: Path) -> None:
        base = tmp_path.resolve()
        dev_home = base / "dev-home"
        dev_home.mkdir(mode=0o700)
        target = base / "external-creds"
        target.mkdir(mode=0o700)
        (dev_home / "credentials").symlink_to(target)

        web_port, runtime_port = _two_free_ports()
        result = _run_cli(
            "doctor",
            "--home",
            str(dev_home),
            "--web-port",
            str(web_port),
            "--runtime-port",
            str(runtime_port),
            "--json",
        )
        assert result.returncode != 0

    def test_accepts_isolated_home_with_0700_permissions(self, tmp_path: Path) -> None:
        mod = _load_dev_preview()
        dev_home = tmp_path.resolve() / "isolated-dev-home"
        resolved = mod.validate_dev_home(dev_home, create=True)
        assert resolved == dev_home
        assert stat.S_IMODE(resolved.stat().st_mode) == 0o700
        for subdir in ("research-web", "credentials", "run", "logs", "frontend-cache", "runtime"):
            candidate = resolved / subdir
            assert candidate.is_dir()
            assert not candidate.is_symlink()
            assert stat.S_IMODE(candidate.stat().st_mode) == 0o700

        web_port, runtime_port = _two_free_ports()
        result = _run_cli(
            "status",
            "--home",
            str(resolved),
            "--web-port",
            str(web_port),
            "--runtime-port",
            str(runtime_port),
            "--json",
        )
        payload = json.loads(result.stdout)
        assert payload["status"] == "stopped"
        assert payload["dev_home"] == str(resolved)


class TestPortIsolationGuard:
    """Reject production ports (8088, 3081, 8089), colliding ports, and out-of-range ports."""

    @pytest.mark.parametrize("prod_port", PROD_PORTS)
    def test_rejects_production_web_port(self, tmp_path: Path, prod_port: int) -> None:
        dev_home = tmp_path.resolve() / "dev-home"
        runtime_port = _free_port()
        result = _run_cli(
            "status",
            "--home",
            str(dev_home),
            "--web-port",
            str(prod_port),
            "--runtime-port",
            str(runtime_port),
            "--json",
        )
        assert result.returncode != 0
        payload = json.loads(result.stdout)
        assert payload["error"]["code"] == "port_collides_with_prod"

    @pytest.mark.parametrize("prod_port", PROD_PORTS)
    def test_rejects_production_runtime_port(self, tmp_path: Path, prod_port: int) -> None:
        dev_home = tmp_path.resolve() / "dev-home"
        web_port = _free_port()
        result = _run_cli(
            "status",
            "--home",
            str(dev_home),
            "--web-port",
            str(web_port),
            "--runtime-port",
            str(prod_port),
            "--json",
        )
        assert result.returncode != 0
        payload = json.loads(result.stdout)
        assert payload["error"]["code"] == "port_collides_with_prod"

    def test_rejects_equal_web_and_runtime_ports_and_doctor_reports_collision(
        self, tmp_path: Path
    ) -> None:
        dev_home = tmp_path.resolve() / "dev-home"
        port = _free_port()
        result = _run_cli(
            "status",
            "--home",
            str(dev_home),
            "--web-port",
            str(port),
            "--runtime-port",
            str(port),
            "--json",
        )
        assert result.returncode != 0
        assert json.loads(result.stdout)["error"]["code"] == "port_collision"

        doc_res = _run_cli(
            "doctor",
            "--home",
            str(dev_home),
            "--web-port",
            "8088",
            "--runtime-port",
            str(port),
            "--json",
        )
        assert doc_res.returncode != 0
        doc_payload = json.loads(doc_res.stdout)
        assert doc_payload["checks"]["port_isolation"]["ok"] is False

    @pytest.mark.parametrize("bad_port", [0, 65536, -1])
    def test_rejects_invalid_port_numbers(self, tmp_path: Path, bad_port: int) -> None:
        dev_home = tmp_path.resolve() / "dev-home"
        good_port = _free_port()
        res_web = _run_cli(
            "status",
            "--home",
            str(dev_home),
            "--web-port",
            str(bad_port),
            "--runtime-port",
            str(good_port),
            "--json",
        )
        res_runtime = _run_cli(
            "status",
            "--home",
            str(dev_home),
            "--web-port",
            str(good_port),
            "--runtime-port",
            str(bad_port),
            "--json",
        )
        assert res_web.returncode != 0
        assert res_runtime.returncode != 0


class TestRegressionGuards:
    """Permanent regression tests for Gate 2 fixes in scripts/dev_preview.py."""

    def test_forbidden_prod_python_blocks_symlinks_into_current_and_releases(
        self, tmp_path: Path
    ) -> None:
        mod = _load_dev_preview()
        base = tmp_path.resolve()
        prod_home = base / "mock-prod-home"
        rel_bin = prod_home / "releases" / "rel-1" / ".venv" / "bin"
        rel_bin.mkdir(parents=True)
        rel_python = rel_bin / "python"
        rel_python.symlink_to(sys.executable)

        current_link = prod_home / "current"
        current_link.symlink_to(prod_home / "releases" / "rel-1")

        external_link = base / "ext-python"
        external_link.symlink_to(current_link / ".venv" / "bin" / "python")

        for bad_python in (
            current_link / ".venv" / "bin" / "python",
            rel_python,
            external_link,
        ):
            with pytest.raises(mod.DevPreviewError) as exc_info:
                mod.resolve_dev_python(bad_python, prod_home=prod_home)
            assert exc_info.value.code == "forbidden_prod_python"

        test_envs_dir = prod_home / "test-envs"
        test_envs_dir.mkdir(parents=True)
        real_test_env = Path(sys.executable).parent.parent
        allowed_env = test_envs_dir / "env-1"
        allowed_env.symlink_to(real_test_env)
        allowed_python = allowed_env / "bin" / "python"
        assert not mod._is_forbidden_prod_python(allowed_python, prod_home=prod_home)
        resolved = mod.resolve_dev_python(allowed_python, prod_home=prod_home)
        assert resolved == allowed_python.absolute()

    def test_regular_file_home_and_nested_child_fail_cleanly(self, tmp_path: Path) -> None:
        mod = _load_dev_preview()
        base = tmp_path.resolve()
        regular_file = base / "not-a-dir"
        regular_file.write_text("file-content", encoding="utf-8")

        for bad_home in (regular_file, regular_file / "child"):
            with pytest.raises(mod.DevPreviewError) as exc_info:
                mod.validate_dev_home(bad_home, create=True)
            assert exc_info.value.code == "unsafe_dev_directory"

            res = _run_cli("build-ui", "--home", str(bad_home), "--json")
            assert res.returncode == 2
            payload = json.loads(res.stdout)
            assert payload["ok"] is False
            assert payload["error"]["code"] == "unsafe_dev_directory"
            assert "Traceback" not in res.stderr

        doc_res = _run_cli(
            "doctor", "--home", str(regular_file), "--python", sys.executable, "--json"
        )
        assert doc_res.returncode == 1
        doc_payload = json.loads(doc_res.stdout)
        assert doc_payload["healthy"] is False
        assert doc_payload["checks"]["path_isolation"]["code"] == "unsafe_dev_directory"
        assert "Traceback" not in doc_res.stderr

    def test_terminate_process_group_escalates_to_sigkill_after_leader_exits(
        self, tmp_path: Path
    ) -> None:
        mod = _load_dev_preview()
        base = tmp_path.resolve()
        child_pid_file = base / "child.pid"

        child_code = (
            "import pathlib, signal, sys, time; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            f"pathlib.Path({str(child_pid_file)!r}).write_text(str(__import__('os').getpid())); "
            "time.sleep(30)"
        )
        leader_code = (
            "import signal, subprocess, sys, time; "
            "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0)); "
            f"subprocess.Popen([sys.executable, '-c', {child_code!r}]); "
            "time.sleep(30)"
        )
        launcher = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import json, os, subprocess, sys; "
                    "p = subprocess.Popen("
                    f"[sys.executable, '-c', {leader_code!r}, 'scripts.dev_preview:dev_app'], "
                    "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
                    "stderr=subprocess.DEVNULL, start_new_session=True); "
                    "print(json.dumps({'pid': p.pid, 'pgid': os.getpgid(p.pid)}))"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        info = json.loads(launcher.stdout)
        leader_pid = int(info["pid"])
        leader_pgid = int(info["pgid"])
        child_pid: int | None = None
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if child_pid_file.is_file() and child_pid_file.read_text(encoding="utf-8").strip():
                    child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
                    break
                time.sleep(0.05)
            assert child_pid is not None, "child process failed to start"

            terminated = mod._terminate_process_group(
                leader_pid,
                leader_pgid,
                "scripts.dev_preview:dev_app",
                term_timeout=0.5,
                kill_timeout=2.0,
            )
            assert terminated is True
            with pytest.raises(ProcessLookupError):
                os.kill(leader_pid, 0)
            with pytest.raises(ProcessLookupError):
                os.kill(child_pid, 0)
        finally:
            try:
                os.killpg(leader_pgid, signal.SIGKILL)
            except ProcessLookupError:
                pass

    def test_watch_parser_and_cmd_start_propagate_python(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mod = _load_dev_preview()
        dev_home = tmp_path.resolve() / "dev-home"

        parsed = mod._build_parser().parse_args(
            ["_watch", "--home", str(dev_home), "--python", sys.executable]
        )
        assert parsed.command == "_watch"
        assert parsed.python == sys.executable

        dsh_source = tmp_path.resolve() / "dsh"
        dsh_source.mkdir(mode=0o700)
        node_bin = tmp_path.resolve() / "node"
        target_python = Path(sys.executable).absolute()
        web_port, runtime_port = _two_free_ports()

        spawned_calls: list[tuple[list[str], dict[str, str]]] = []
        fake_pid_counter = 91000

        def fake_spawn(
            command: list[str], *, cwd: Path, env: dict[str, str], log_path: Path
        ) -> SimpleNamespace:
            nonlocal fake_pid_counter
            fake_pid_counter += 1
            spawned_calls.append((list(command), dict(env)))
            return SimpleNamespace(pid=fake_pid_counter, returncode=None, poll=lambda: None)

        monkeypatch.setattr(mod, "resolve_dev_python", lambda _p: target_python)
        monkeypatch.setattr(mod, "resolve_node24", lambda: (node_bin, "24.19.0"))
        monkeypatch.setattr(mod, "resolve_or_provision_dsh", lambda *a, **kw: dsh_source)
        monkeypatch.setattr(mod, "_pinned_dsh_commit", lambda: "a" * 40)
        monkeypatch.setattr(mod, "wait_and_exchange_runtime_auth", lambda *a, **kw: {})
        monkeypatch.setattr(mod, "_wait_for_web_ready", lambda *a, **kw: {"ready": True})
        monkeypatch.setattr(mod, "_spawn_logged_process", fake_spawn)
        monkeypatch.setattr(mod.os, "getpgid", lambda pid: pid)

        args = SimpleNamespace(
            home=str(dev_home),
            web_port=web_port,
            runtime_port=runtime_port,
            python=sys.executable,
            dsh_source=None,
            provision_dsh=False,
            foreground=False,
            no_watch=False,
            no_build_ui=True,
            json=True,
        )
        code, payload = mod.cmd_start(args)
        assert code == 0
        assert payload["status"] == "running"

        watch_calls = [call for call in spawned_calls if "_watch" in call[0]]
        assert len(watch_calls) == 1
        watch_cmd, watch_env = watch_calls[0]
        assert "--python" in watch_cmd
        assert watch_cmd[watch_cmd.index("--python") + 1] == str(target_python)
        assert watch_env["RWB_DEV_PYTHON"] == str(target_python)
        assert watch_env["_RWB_DEV_PREVIEW_REEXECED"] == "1"


class TestEnvironmentIsolationBuilder:
    """Verify isolated env vars and removal of RESEARCH_CONFIG_FILE."""

    def test_builds_isolated_child_environment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mod = _load_dev_preview()
        dev_home = (tmp_path / "dev-home").resolve()
        dev_home.mkdir(mode=0o700)
        paths = mod.build_dev_paths(dev_home)
        dsh_source = tmp_path.resolve() / "dsh"
        monkeypatch.setenv("RESEARCH_CONFIG_FILE", str(REPO_ROOT / ".env"))

        env = mod.build_dev_env(
            paths,
            web_port=18999,
            runtime_port=13999,
            dsh_source=dsh_source,
        )
        assert env["RESEARCH_HOME"] == str(dev_home)
        assert env["RESEARCH_DATA_HOME"] == str(dev_home / "research-web")
        assert env["RESEARCH_CREDENTIAL_HOME"] == str(dev_home / "credentials")
        assert env["LOG_DIR"] == str(dev_home / "logs")
        assert env["RESEARCH_WEB_INTERNAL_URL"] == "http://127.0.0.1:18999"
        assert env["RESEARCH_RUNTIME_URL"] == "http://127.0.0.1:13999"
        assert env["RESEARCH_RUN_MODE"] == "web-prod"
        assert "RESEARCH_CONFIG_FILE" not in env


class TestBootstrapTokenExchange:
    """Verify DSH bootstrap_token -> cookie exchange and atomic 0o600 auth.json rewrite."""

    @staticmethod
    def _start_stub(status: int, set_cookie: str | None) -> tuple[ThreadingHTTPServer, list[str]]:
        seen_paths: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                seen_paths.append(self.path)
                self.send_response(status)
                if status in (301, 302, 303, 307, 308):
                    self.send_header("Location", "/")
                if set_cookie is not None:
                    self.send_header("Set-Cookie", set_cookie)
                self.end_headers()

            def log_message(self, format: str, *args: Any) -> None:
                return None

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server, seen_paths

    def test_exchanges_bootstrap_token_for_cookie_atomically(self, tmp_path: Path) -> None:
        mod = _load_dev_preview()
        base = tmp_path.resolve()
        server, seen_paths = self._start_stub(303, "dsh-auth-test=abc; Path=/; HttpOnly")
        dummy_proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        try:
            port = server.server_address[1]
            state_dir = base / "runtime"
            work_dir = state_dir / "work"
            work_dir.mkdir(parents=True, mode=0o700)
            dsh_source = base / "dsh"
            dsh_source.mkdir(mode=0o700)
            (dsh_source / "package.json").write_text(
                json.dumps({"name": "dsh", "version": "0.4.2"}), encoding="utf-8"
            )
            auth_path = state_dir / "auth.json"
            token = "A" * 43
            commit = "a" * 40
            initial = {
                "authority": f"127.0.0.1:{port}",
                "bootstrap_token": token,
                "cwd": str(work_dir.resolve()),
                "source_commit": commit,
            }
            auth_path.write_text(json.dumps(initial), encoding="utf-8")
            os.chmod(auth_path, 0o600)

            written = mod.wait_and_exchange_runtime_auth(
                runtime_proc=dummy_proc,
                auth_path=auth_path,
                runtime_port=port,
                expected_cwd=work_dir,
                dsh_source=dsh_source,
                pinned_commit=commit,
                timeout=5.0,
            )

            assert seen_paths == [f"/?token={token}"]
            assert stat.S_IMODE(auth_path.stat().st_mode) == 0o600
            record = runtime_auth.read_runtime_auth_record(auth_path)
            assert record == written
            assert set(record.keys()) == {"authority", "cookie", "cwd", "source_commit", "version"}
            assert "bootstrap_token" not in record
            assert record["cookie"] == "dsh-auth-test=abc"
            assert record["authority"] == f"127.0.0.1:{port}"
            assert record["cwd"] == str(work_dir.resolve())
            assert record["source_commit"] == commit
            assert record["version"] == "0.4.2"
        finally:
            dummy_proc.terminate()
            dummy_proc.wait(timeout=5)
            server.shutdown()
            server.server_close()

    @pytest.mark.parametrize(
        ("status", "cookie_header"),
        [
            (200, "dsh-auth-test=abc; Path=/"),
            (302, "dsh-auth-test=abc; Path=/"),
            (401, None),
            (303, None),
            (303, "session=not-dsh-auth; Path=/"),
        ],
    )
    def test_fails_closed_on_non_303_or_missing_cookie(
        self, tmp_path: Path, status: int, cookie_header: str | None
    ) -> None:
        mod = _load_dev_preview()
        server, _ = self._start_stub(status, cookie_header)
        try:
            port = server.server_address[1]
            token = "B" * 43
            with pytest.raises(mod.DevPreviewError):
                mod.exchange_bootstrap_token_for_cookie(runtime_port=port, bootstrap_token=token)
        finally:
            server.shutdown()
            server.server_close()


class TestDevPreviewMiddleware:
    """Verify pure ASGI DevPreviewMiddleware behavior with GZipMiddleware, headers, and SSE."""

    @staticmethod
    def _build_wrapped_app(
        tmp_path: Path,
        *,
        chunk_gate: asyncio.Event | None = None,
        observed_scopes: list[dict[str, Any]] | None = None,
    ):
        mod = _load_dev_preview()
        inner = FastAPI()
        inner.add_middleware(GZipMiddleware, minimum_size=1024)

        @inner.get("/")
        async def root() -> HTMLResponse:
            padding = "<!-- " + ("x" * 1500) + " -->"
            html = (
                "<!doctype html><html><head>"
                "<title>Research Workbench · Research</title>"
                "</head><body>"
                f"<div id='app'>ok</div>{padding}"
                "</body></html>"
            )
            return HTMLResponse(
                content=html,
                headers={"ETag": '"stale-html-etag"', "Cache-Control": "no-store"},
            )

        @inner.get("/api/research/resident")
        async def resident() -> JSONResponse:
            payload = {
                "enabled": False,
                "revision": "0" * 40,
                "details": "z" * 1500,
            }
            return JSONResponse(content=payload, headers={"ETag": '"stale-json-etag"'})

        @inner.get("/api/passthrough")
        async def passthrough() -> JSONResponse:
            return JSONResponse(
                content={"ok": True, "pad": "p" * 1500},
                headers={"ETag": '"keep-etag"'},
            )

        @inner.get("/api/events")
        async def events() -> StreamingResponse:
            async def generate():
                yield b"data: chunk-1\n\n"
                if chunk_gate is not None:
                    await chunk_gate.wait()
                yield b"data: chunk-2\n\n"

            return StreamingResponse(generate(), media_type="text/event-stream")

        async def spy_inner(scope, receive, send):
            if observed_scopes is not None:
                observed_scopes.append(scope)
            await inner(scope, receive, send)

        return mod.DevPreviewMiddleware(
            spy_inner,
            web_port=18999,
            runtime_port=13999,
            dev_home=tmp_path.resolve() / "dev-home",
        )

    def test_html_root_bypasses_gzip_updates_title_injects_pill_and_strips_pathsend(
        self, tmp_path: Path
    ) -> None:
        observed: list[dict[str, Any]] = []
        wrapped = self._build_wrapped_app(tmp_path, observed_scopes=observed)

        async def _run() -> list[dict[str, Any]]:
            sent: list[dict[str, Any]] = []

            async def receive() -> dict[str, Any]:
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(msg: dict[str, Any]) -> None:
                sent.append(msg)

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": "/",
                "raw_path": b"/",
                "query_string": b"",
                "headers": [(b"host", b"127.0.0.1:18999"), (b"accept-encoding", b"gzip")],
                "extensions": {"http.response.pathsend": {}, "other": {}},
            }
            await wrapped(scope, receive, send)
            return sent

        messages = asyncio.run(_run())
        assert "http.response.pathsend" not in observed[0]["extensions"]
        assert all(k.lower() != b"accept-encoding" for k, _ in observed[0]["headers"])

        start = messages[0]
        body = b"".join(m.get("body", b"") for m in messages[1:])
        headers = {k.lower().decode("ascii"): v.decode("ascii") for k, v in start["headers"]}
        assert start["status"] == 200
        assert "content-encoding" not in headers
        assert "etag" not in headers
        assert int(headers["content-length"]) == len(body)

        text = body.decode("utf-8")
        assert "Research Workbench · Research" in text
        assert "<title>Research Workbench · Research [DEV :18999]</title>" in text
        assert "<style data-rwb-dev-badge" in text
        assert "pointer-events:none" in text.replace(" ", "")
        assert "DEV PREVIEW :18999" in text
        assert text.index("DEV PREVIEW :18999") < text.index("</body>")

    def test_resident_json_bypasses_gzip_merges_dev_fields_and_fixes_headers(
        self, tmp_path: Path
    ) -> None:
        wrapped = self._build_wrapped_app(tmp_path)

        async def _run() -> httpx.Response:
            transport = httpx.ASGITransport(app=wrapped)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1"
            ) as client:
                return await client.get(
                    "/api/research/resident", headers={"Accept-Encoding": "gzip"}
                )

        response = asyncio.run(_run())
        assert response.status_code == 200
        assert "content-encoding" not in response.headers
        assert "etag" not in response.headers
        assert int(response.headers["content-length"]) == len(response.content)
        data = response.json()
        assert data["dev_preview"] is True
        assert data["dev_ports"] == {"web": 18999, "runtime": 13999}
        assert data["dev_home"] == str(tmp_path.resolve() / "dev-home")

    def test_non_matching_route_passes_through_unmodified(self, tmp_path: Path) -> None:
        wrapped = self._build_wrapped_app(tmp_path)

        async def _run() -> httpx.Response:
            transport = httpx.ASGITransport(app=wrapped)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1"
            ) as client:
                return await client.get("/api/passthrough", headers={"Accept-Encoding": "gzip"})

        response = asyncio.run(_run())
        assert response.status_code == 200
        assert response.headers.get("etag") == '"keep-etag"'
        assert response.headers.get("content-encoding") == "gzip"
        assert response.json()["ok"] is True

    def test_sse_stream_chunks_pass_through_unbuffered(self, tmp_path: Path) -> None:
        async def _run() -> None:
            gate = asyncio.Event()
            disconnect = asyncio.Event()
            wrapped = self._build_wrapped_app(tmp_path, chunk_gate=gate)
            sent: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
            sent_request = False

            async def receive() -> dict[str, Any]:
                nonlocal sent_request
                if not sent_request:
                    sent_request = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                await disconnect.wait()
                return {"type": "http.disconnect"}

            async def send(message: dict[str, Any]) -> None:
                await sent.put(message)

            scope = {
                "type": "http",
                "asgi": {"version": "3.0"},
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": "/api/events",
                "raw_path": b"/api/events",
                "query_string": b"",
                "headers": [(b"host", b"127.0.0.1")],
            }
            task = asyncio.create_task(wrapped(scope, receive, send))
            try:
                start_msg = await asyncio.wait_for(sent.get(), timeout=2.0)
                assert start_msg["type"] == "http.response.start"
                assert start_msg["status"] == 200

                first_chunk = await asyncio.wait_for(sent.get(), timeout=2.0)
                assert first_chunk["type"] == "http.response.body"
                assert first_chunk["body"] == b"data: chunk-1\n\n"
                assert first_chunk.get("more_body", False) is True

                gate.set()
                chunks: list[bytes] = []
                while True:
                    msg = await asyncio.wait_for(sent.get(), timeout=2.0)
                    chunks.append(msg.get("body", b""))
                    if not msg.get("more_body", False):
                        break
                assert b"data: chunk-2\n\n" in b"".join(chunks)
                await asyncio.wait_for(task, timeout=2.0)
            finally:
                gate.set()
                disconnect.set()
                if not task.done():
                    task.cancel()

        asyncio.run(_run())


class TestFrontendMirrorAndAtomicSwap:
    """Verify mirror sync, compact build.json <= 1024 bytes, and POSIX atomic swap/rollback."""

    def test_mirror_sync_deletes_removed_files_and_preserves_node_modules(
        self, tmp_path: Path
    ) -> None:
        mod = _load_dev_preview()
        _repo, app_root, dev_home = _make_fake_frontend_repo(tmp_path)
        source_dir = app_root / "ui_frontend"
        mirror_dir = dev_home / "frontend-cache" / "ui_frontend"

        mod.sync_frontend_mirror(source_dir, mirror_dir)
        assert (mirror_dir / "src" / "main.tsx").exists()
        assert not (mirror_dir / ".hidden_ignored").exists()
        assert not (mirror_dir / ".dotdir").exists()

        (mirror_dir / "node_modules" / "vite").mkdir(parents=True)
        (mirror_dir / "node_modules" / "vite" / "index.js").write_text("kept", encoding="utf-8")
        (mirror_dir / "src" / "removed.tsx").write_text("stale", encoding="utf-8")
        (source_dir / "src" / "main.tsx").write_text(
            "export const label = 'updated';\n", encoding="utf-8"
        )

        mod.sync_frontend_mirror(source_dir, mirror_dir)
        assert "updated" in (mirror_dir / "src" / "main.tsx").read_text(encoding="utf-8")
        assert not (mirror_dir / "src" / "removed.tsx").exists()
        assert (mirror_dir / "node_modules" / "vite" / "index.js").read_text(
            encoding="utf-8"
        ) == "kept"

    def test_build_ui_writes_compact_manifest_and_swaps_atomically(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        mod = _load_dev_preview()
        repo, app_root, dev_home = _make_fake_frontend_repo(tmp_path)
        paths = mod.build_dev_paths(dev_home)
        paths.run_dir.mkdir(parents=True, mode=0o700)
        paths.frontend_cache_dir.mkdir(parents=True, mode=0o700)

        fake_node = tmp_path.resolve() / "bin" / "node"
        fake_node.parent.mkdir(parents=True)
        fake_node.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        fake_npm_cli = tmp_path.resolve() / "bin" / "npm-cli.js"
        fake_npm_cli.write_text("// stub\n", encoding="utf-8")

        mirror = paths.frontend_mirror_dir
        tsc_bin = mirror / "node_modules" / "typescript" / "bin" / "tsc"
        vite_bin = mirror / "node_modules" / "vite" / "bin" / "vite.js"
        tsc_bin.parent.mkdir(parents=True)
        vite_bin.parent.mkdir(parents=True)
        tsc_bin.write_text("// tsc\n", encoding="utf-8")
        vite_bin.write_text("// vite\n", encoding="utf-8")
        lock_sha = hashlib.sha256(
            (app_root / "ui_frontend" / "package-lock.json").read_bytes()
        ).hexdigest()
        (paths.frontend_cache_dir / "package-lock.sha256").write_text(
            lock_sha + "\n", encoding="utf-8"
        )

        monkeypatch.setattr(mod, "_resolve_npm_cli", lambda _node: fake_npm_cli)

        fail_vite = False

        def fake_subprocess_run(cmd: list[str], **kwargs: Any) -> SimpleNamespace:
            if "--noEmit" in cmd:
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            if "build" in cmd and "--outDir" in cmd:
                out_dir = Path(cmd[cmd.index("--outDir") + 1])
                out_dir.mkdir(parents=True, exist_ok=True)
                if fail_vite:
                    (out_dir / "shell.js").write_text("broken", encoding="utf-8")
                    return SimpleNamespace(returncode=1, stdout="", stderr="vite build failed")
                (out_dir / "shell.js").write_text("console.log('v1');\n", encoding="utf-8")
                (out_dir / "shell.css").write_text("body { color: #111; }\n", encoding="utf-8")
                (out_dir / "THIRD_PARTY_LICENSES.md").write_text("MIT\n", encoding="utf-8")
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            raise AssertionError(f"Unexpected subprocess command: {cmd}")

        monkeypatch.setattr(mod.subprocess, "run", fake_subprocess_run)

        real_manifest = REPO_ROOT / "app" / "research_web" / "ui" / "shell-dist" / "build.json"
        real_manifest_before = real_manifest.read_bytes() if real_manifest.is_file() else None

        result = mod.build_shell_ui(
            paths, node_bin=fake_node, repo_root=repo, prod_home=tmp_path.resolve() / "prod"
        )
        assert result["ok"] is True

        shell_dist = app_root / "ui" / "shell-dist"
        manifest = shell_dist / "build.json"
        assert manifest.is_file()
        assert manifest.stat().st_size <= 1024
        assert shell_assets.shell_assets_root(app_root) == shell_dist
        assert not list(app_root.glob(".shell-build-*"))

        # Failing rebuild must leave previous shell-dist intact and clean up staging dir
        fail_vite = True
        with pytest.raises(mod.DevPreviewError, match="Vite"):
            mod.build_shell_ui(
                paths, node_bin=fake_node, repo_root=repo, prod_home=tmp_path.resolve() / "prod"
            )

        assert "v1" in (shell_dist / "shell.js").read_text(encoding="utf-8")
        assert shell_assets.shell_assets_root(app_root) == shell_dist
        assert not list(app_root.glob(".shell-build-*"))
        real_manifest_after = real_manifest.read_bytes() if real_manifest.is_file() else None
        assert real_manifest_after == real_manifest_before


class TestProcessStateAndCLI:
    """Verify PGID/stale state cleanup, command-match safety, and CLI --help / status --json."""

    def test_cli_help_and_shell_wrapper(self) -> None:
        for use_wrapper in (False, True):
            res = _run_cli("--help", use_shell_wrapper=use_wrapper)
            assert res.returncode == 0
            for sub in ("start", "stop", "restart", "status", "doctor", "build-ui", "logs"):
                assert sub in res.stdout

    def test_status_json_on_unstarted_isolated_home(self, tmp_path: Path) -> None:
        dev_home = tmp_path.resolve() / "dev-home"
        web_port, runtime_port = _two_free_ports()
        res = _run_cli(
            "status",
            "--home",
            str(dev_home),
            "--web-port",
            str(web_port),
            "--runtime-port",
            str(runtime_port),
            "--json",
        )
        payload = json.loads(res.stdout)
        assert payload["status"] == "stopped"
        assert payload["healthy"] is False
        assert res.returncode != 0

    def test_stale_state_cleaned_and_unowned_pid_protected_and_owned_pgid_stopped(
        self, tmp_path: Path
    ) -> None:
        dev_home = tmp_path.resolve() / "dev-home"
        dev_home.mkdir(mode=0o700)
        run_dir = dev_home / "run"
        run_dir.mkdir(mode=0o700)
        web_port, runtime_port = _two_free_ports()

        # 1. Dead PID -> stale dev-preview.json cleaned by stop
        dead_proc = subprocess.Popen([sys.executable, "-c", "pass"])
        dead_proc.wait(timeout=5)
        state_file = run_dir / "dev-preview.json"
        state_file.write_text(
            json.dumps(
                {
                    "dev_home": str(dev_home),
                    "web_port": web_port,
                    "runtime_port": runtime_port,
                    "processes": {
                        "web": {
                            "pid": dead_proc.pid,
                            "pgid": dead_proc.pid,
                            "marker": "uvicorn",
                            "markers": ["uvicorn", "scripts.dev_preview:dev_app"],
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        stop_res = _run_cli("stop", "--home", str(dev_home), "--json")
        assert stop_res.returncode == 0
        assert not state_file.exists()

        # 2. Live unowned PID (plain python sleep without matching marker) -> NOT killed
        unrelated = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            start_new_session=True,
        )
        try:
            state_file.write_text(
                json.dumps(
                    {
                        "dev_home": str(dev_home),
                        "web_port": web_port,
                        "runtime_port": runtime_port,
                        "processes": {
                            "web": {
                                "pid": unrelated.pid,
                                "pgid": os.getpgid(unrelated.pid),
                                "marker": "scripts.dev_preview:dev_app",
                                "markers": ["scripts.dev_preview:dev_app"],
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            res = _run_cli("stop", "--home", str(dev_home), "--json")
            assert res.returncode == 0
            assert json.loads(res.stdout)["terminated"]["web"] is False
            assert (
                unrelated.poll() is None
            ), "stop must never kill a PID whose command does not match"
        finally:
            if unrelated.poll() is None:
                unrelated.terminate()
                unrelated.wait(timeout=5)

        # 3. Live detached owned PGID with matching marker -> terminated and state file removed
        # Spawn detached (reparented to PID 1) just like real `dev_preview.py start` children,
        # so macOS reaps the terminated process instead of leaving a zombie under pytest.
        launcher = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import json, os, subprocess, sys; "
                    "p = subprocess.Popen("
                    "[sys.executable, '-c', 'import time; time.sleep(30)', "
                    "'scripts.dev_preview:dev_app'], "
                    "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, "
                    "stderr=subprocess.DEVNULL, start_new_session=True); "
                    "print(json.dumps({'pid': p.pid, 'pgid': os.getpgid(p.pid)}))"
                ),
            ],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        owned_info = json.loads(launcher.stdout)
        owned_pid = int(owned_info["pid"])
        owned_pgid = int(owned_info["pgid"])
        try:
            state_file.write_text(
                json.dumps(
                    {
                        "dev_home": str(dev_home),
                        "web_port": web_port,
                        "runtime_port": runtime_port,
                        "processes": {
                            "web": {
                                "pid": owned_pid,
                                "pgid": owned_pgid,
                                "marker": "scripts.dev_preview:dev_app",
                                "markers": ["scripts.dev_preview:dev_app"],
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            res = _run_cli("stop", "--home", str(dev_home), "--json")
            assert res.returncode == 0
            stop_payload = json.loads(res.stdout)
            assert stop_payload["terminated"]["web"] is True
            assert not state_file.exists()
            with pytest.raises(ProcessLookupError):
                os.kill(owned_pid, 0)
        finally:
            try:
                os.killpg(owned_pgid, 9)
            except ProcessLookupError:
                pass
