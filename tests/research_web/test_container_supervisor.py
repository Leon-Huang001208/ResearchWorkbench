"""Real-process acceptance for the container lifecycle and authenticated probes."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SECRET = "fixture-private-secret-value"


@pytest.mark.parametrize("existing", ["datahub", "mcp"])
def test_guest_prepare_controls_fills_missing_without_rotating_token(tmp_path, existing):
    from app.research_web.datahub.security import load_control
    from app.research_web.mcp_runtime.control import load_control as load_mcp
    from docker import supervisor

    root = tmp_path / "data"
    root.mkdir(mode=0o700)
    origin = "http://127.0.0.1:48240"
    original = (load_control if existing == "datahub" else load_mcp)(root, origin)
    prepare = getattr(supervisor, "prepare_controls", None)
    assert callable(prepare), "trusted guest preparation entry is missing"
    prepare(root, origin)
    values = {"datahub": load_control(root, origin), "mcp": load_mcp(root, origin)}
    assert values[existing]["token"] == original["token"]
    assert values["datahub"]["url"] == values["mcp"]["url"] == origin


def test_guest_prepare_controls_rejects_existing_origin_mismatch(tmp_path):
    from app.research_web.datahub.security import load_control
    from docker import supervisor

    root = tmp_path / "data"
    root.mkdir(mode=0o700)
    load_control(root, "http://127.0.0.1:48240")
    prepare = getattr(supervisor, "prepare_controls", None)
    assert callable(prepare), "trusted guest preparation entry is missing"
    with pytest.raises(RuntimeError):
        prepare(root, "http://127.0.0.1:8088")
    assert not (root / ".control/mcp-runtime.json").exists()


CHILD = r"""
import http.server, json, os, signal, sys, time
from pathlib import Path
role, port, events, mode = sys.argv[1:]
def record(event):
    with open(events, "a") as f:
        f.write(json.dumps([role, event, time.monotonic(), os.getpid()]) + "\n")
def stop(signum, frame):
    record("term")
    if mode != "stubborn" and not (mode == "detached-stubborn" and role == "worker"):
        raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
record("start")
print("service fixture ready", flush=True)
print("Cookie: rwb-session-fixture=private-cookie", flush=True)
print("cookie cache ready", flush=True)
print("retry credential private-cookie", flush=True)
print('{"credential":"structured-credential-value"}', flush=True)
print("retry credential structured-credential-value", flush=True)
print(os.environ["FIXTURE_SECRET"], flush=True)
print("RWB_SUPERVISOR_ROLE=" + os.environ.get("RWB_SUPERVISOR_ROLE", "missing"), flush=True)
def spawn_adopted():
    intermediate = os.fork()
    if intermediate == 0:
        if os.fork() != 0:
            os._exit(0)
        os.setsid()
        environment = dict(os.environ)
        if mode == "adopted-missing": environment.pop("RWB_SUPERVISOR_ROLE", None)
        if mode == "adopted-invalid": environment["RWB_SUPERVISOR_ROLE"] = "invalid-role-marker"
        worker = str(Path(events).parent / "worker.py")
        os.execve(sys.executable, [sys.executable, worker, role + "-worker", events], environment)
    os.waitpid(intermediate, 0)
if mode == "descendant" and os.fork() == 0:
    role = "worker"
    record("start")
    while True: time.sleep(.01)
if mode.startswith("detached") and os.fork() == 0:
    os.setsid()
    role = "worker"
    record("start")
    while True: time.sleep(.01)
class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        record("get:" + self.path)
        if Path(events + ".stall").exists():
            time.sleep(2)
            return
        self.send_response(503 if mode == "budget-api-error" and self.path == "/api/research/runtime"
                           or mode == "budget-root-error" and self.path == "/"
                           or mode == "budget-static-error" and self.path == "/static/app.mjs" else 200)
        content_type = "application/json"
        body = json.dumps({"connected": mode != "unhealthy",
                           "health_check_passed": mode != "unhealthy"}).encode()
        if self.path == "/":
            content_type = "text/html"
            body = "Research Workbench · Research".encode()
        elif self.path == "/static/app.mjs":
            content_type = "text/javascript"
            body = b"const defaultCatalogNames = [];"
        self.send_header("Content-Type", content_type)
        self.end_headers()
        self.wfile.write(body)
server = http.server.HTTPServer(("127.0.0.1", int(port)), Handler)
record("listening")
server.timeout = .03
spawned = False
while True:
    if mode.startswith("adopted") and not spawned and Path(events + ".spawn").exists():
        spawn_adopted()
        spawned = True
    if Path(events + ".exit-" + role).exists():
        record("exit")
        raise SystemExit(9)
    server.handle_request()
"""

WORKER = r"""
import json, os, signal, sys, time
from pathlib import Path
role, events = sys.argv[1:]
def record(event):
    with open(events, "a") as stream:
        stream.write(json.dumps([role, event, time.monotonic(), os.getpid()]) + "\n")
def stop(signum, frame):
    record("term")
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stop)
marker = os.environ.get("RWB_SUPERVISOR_ROLE")
raw = b"FIXTURE_ENV=never-disclose-process-environment\0"
if marker is not None: raw += b"RWB_SUPERVISOR_ROLE=" + marker.encode() + b"\0"
Path(events + ".role-" + str(os.getpid())).write_bytes(raw)
record("start")
print("RWB_SUPERVISOR_ROLE=" + str(marker), flush=True)
while True: time.sleep(.01)
"""

RUNNER = r"""
import json, sys
from pathlib import Path
from docker import supervisor
from app.research_web.process_spec import ProcessSpec, WebProcessSpecs
root, web_port, web_mode = sys.argv[1:]
root = Path(root)
config = supervisor.SupervisorConfig(data_root=root/"data", state_root=root/"state",
    project_root=Path.cwd(), python=sys.executable,
    node="unused", web_port=int(web_port),
    startup_timeout=.9, shutdown_timeout=.35)
if web_mode.startswith("budget-"):
    # Real loopback HTTP and production readiness; only elapsed I/O time is
    # deterministic. Each successful Web GET costs .14 s on the probe clock.
    from dataclasses import replace
    from types import SimpleNamespace
    from docker import healthcheck
    import httpx
    config = replace(config, startup_timeout=35.0)
    if web_mode == "budget-clipped":
        config = replace(config, startup_timeout=.25)
    offset = 0.0
    real_monotonic = supervisor.time.monotonic
    clock = SimpleNamespace(monotonic=lambda: real_monotonic() + offset)
    supervisor.time = healthcheck.time = clock
    original_client = httpx.AsyncClient
    class TimedClient(original_client):
        async def send(self, request, *args, **kwargs):
            global offset
            response = await super().send(request, *args, **kwargs)
            if request.url.port == config.web_port:
                offset += .14
            return response
    healthcheck.httpx.AsyncClient = TimedClient
    original_probe = supervisor.real_probe
    def timed_probe(config, role, timeout, **kwargs):
        global offset
        if role == "web" and web_mode.endswith("-error"):
            import time
            listener_deadline = real_monotonic() + 2.0
            while real_monotonic() < listener_deadline:
                rows = [json.loads(line) for line in (root/"events").read_text().splitlines()]
                if any(row[:2] == ["web", "listening"] for row in rows):
                    break
                time.sleep(.01)
            else:
                raise RuntimeError("fixture_web_listener_not_ready")
        with (root/"budgets").open("a") as stream:
            stream.write(json.dumps([role, timeout]) + "\n")
        ready = original_probe(config, role, timeout, **kwargs)
        if role == "web" and not ready and web_mode.endswith("-error"):
            offset += 35.0  # Exhaust the unchanged startup deadline after one full failure.
        return ready
    supervisor.real_probe = timed_probe
    original_event = supervisor._event
    def event(role, state, code):
        if role == "web" and state == "healthy":
            (root/"web-ready").touch()
        original_event(role, state, code)
    supervisor._event = event
def specs(**kwargs):
    assert kwargs["web_host"] == "0.0.0.0"
    command = (sys.executable, str(root/"child.py"), "web", str(config.web_port), str(root/"events"), web_mode)
    if web_mode == "missing": command = (str(root/"missing-executable"),)
    return WebProcessSpecs(ProcessSpec("web", config.web_port, command, ()))
supervisor.build_process_specs = specs
if sys.platform == "darwin" and web_mode.startswith("adopted"):
    # macOS cannot adopt these orphans. Model only Linux's PPID observation;
    # keep real child PIDs, sessions, signals and birth identities for cleanup.
    from dataclasses import replace
    import os
    original_snapshot = supervisor._process_snapshot
    original_init = supervisor._OwnedProcesses.__init__
    def snapshot():
        values = original_snapshot()
        records = [json.loads(line) for line in (root/"events").read_text().splitlines()] if (root/"events").exists() else []
        started = {row[3]: row[0] for row in records if row[1] == "start"}
        family = {pid for pid, info in values.items() if info.parent == os.getpid()}
        while True:
            added = {pid for pid, info in values.items() if info.parent in family} - family
            if not added: break
            family.update(added)
        for pid, info in list(values.items()):
            if pid in family and pid not in started:
                del values[pid]  # Hide intermediate/pre-exec ancestry and ps helper.
            elif started.get(pid, "").endswith("-worker"):
                if info.parent == 1:
                    values[pid] = replace(info, parent=os.getpid())
                else:
                    del values[pid]  # Never expose its pre-adoption ancestry.
        return values
    def init(self):
        original_init(self)
        self.adopts = True
    supervisor._process_snapshot = snapshot
    supervisor._OwnedProcesses.__init__ = init
    supervisor._read_role_environment = lambda pid: (root/("events.role-" + str(pid))).read_bytes()
raise SystemExit(supervisor.run(config, probe=supervisor.real_probe))
"""


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def events(root):
    path = root / "events"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def wait_for(check, timeout=6):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.02)
    pytest.fail("fixture readiness timed out")


@pytest.fixture
def launch(tmp_path):
    # Resolve macOS /var alias before the production private-state validator.
    root = tmp_path.resolve()
    (root / "data").mkdir(mode=0o700)
    (root / "state").mkdir(mode=0o700)
    (root / "child.py").write_text(CHILD)
    (root / "worker.py").write_text(WORKER)
    processes = []

    def start(web="normal", state_mode=0o700):
        (root / "state").chmod(state_mode)
        web_port = free_port()
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                RUNNER,
                str(root),
                str(web_port),
                web,
            ],
            cwd=ROOT,
            env={**os.environ, "FIXTURE_SECRET": SECRET},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        processes.append(proc)
        return proc, root, web_port

    yield start
    for proc in processes:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
    for role, event, _, pid in events(root):
        if event == "start":
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def started(root, role):
    return any(item[:2] == [role, "start"] for item in events(root))


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT])
def test_start_order_signal_cleanup_and_redacted_forwarding(launch, stop_signal):
    proc, root, _ = launch()
    wait_for(
        lambda: proc.poll() is not None
        or "health_ready"
        in "".join(path.read_text() for path in (root / "data/logs").glob("*.log"))
    )
    assert proc.poll() is None, proc.communicate()[0]
    proc.send_signal(stop_signal)
    output = proc.communicate(timeout=5)[0]
    assert proc.returncode == 0, output
    sequence = [item[:2] for item in events(root)]
    assert ["web", "start"] in sequence
    assert ["web", "term"] in sequence
    assert "service fixture ready" in output
    assert "cookie cache ready" in output
    assert "retry credential [redacted]" in output
    assert "role" in output and "state" in output and "code" in output
    assert all(
        value not in output for value in (SECRET, "private-cookie", "structured-credential-value")
    )
    assert "kill" not in output
    persisted = "".join(path.read_text() for path in (root / "data/logs").glob("*.log"))
    assert "service fixture ready" in persisted and "health_ready" in persisted
    assert "cookie cache ready" in persisted
    assert all(
        value not in persisted
        for value in (SECRET, "private-cookie", "structured-credential-value")
    )


@pytest.mark.parametrize("web_mode", ["adopted", "adopted-missing", "adopted-invalid"])
def test_unobserved_adopted_workers_keep_proven_roles_or_cleanup_last(launch, web_mode):
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        proc, root, _ = launch(web=web_mode)
        wait_for(lambda: started(root, "web") or proc.poll() is not None)
        (root / "events.spawn").touch()
        wait_for(lambda: started(root, "web-worker") or proc.poll() is not None)
        assert proc.poll() is None, proc.communicate()[0]
        time.sleep(0.2)
        proc.terminate()
        output = proc.communicate(timeout=6)[0]
        unknown = web_mode != "adopted"
        assert proc.returncode == (1 if unknown else 0), output
        terms = {row[0]: row[2] for row in events(root) if row[1] == "term"}
        assert "web" in terms and "web-worker" in terms
        if unknown:
            assert terms["web"] < terms["web-worker"]
            assert "unknown_owned_role" in output
        persisted = "".join(path.read_text() for path in (root / "data/logs").glob("*.log"))
        for path in root.glob("events.role-*"):
            for entry in path.read_bytes().split(b"\0"):
                if entry.startswith(b"RWB_SUPERVISOR_ROLE="):
                    assert entry.decode() not in output + persisted
        assert "never-disclose-process-environment" not in output + persisted
        assert unrelated.poll() is None
        for row in events(root):
            if row[0].endswith("-worker") and row[1] == "start":
                with pytest.raises(ProcessLookupError):
                    os.kill(row[3], 0)
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=3)


@pytest.mark.parametrize(
    "raw,expected",
    [
        (b"RWB_SUPERVISOR_ROLE=web\0", "web"),
        (b"RWB_SUPERVISOR_ROLE=runtime\0", "unknown"),
        (b"OTHER_ROLE=web\0", "unknown"),
        (b"RWB_SUPERVISOR_ROLE=web-extra\0", "unknown"),
        (b"RWB_SUPERVISOR_ROLE=web\0RWB_SUPERVISOR_ROLE=web\0", "unknown"),
        (b"RWB_SUPERVISOR_ROLE=web\0" + b"x" * 65536, "unknown"),
    ],
)
def test_adopted_role_uses_only_one_exact_bounded_marker(monkeypatch, raw, expected):
    from docker import supervisor

    identity = supervisor._ProcessIdentity(os.getpid(), os.getpid(), "birth", False)
    monkeypatch.setattr(supervisor, "_read_role_environment", lambda pid: raw)
    monkeypatch.setattr(supervisor, "_process_snapshot", lambda: {42: identity})
    assert supervisor._adopted_role(42, identity) == expected
    monkeypatch.setattr(supervisor, "_process_snapshot", dict)
    assert supervisor._adopted_role(42, identity) == "unknown"


def test_baseline_direct_child_is_not_adopted_or_signalled(monkeypatch):
    from docker import supervisor

    baseline = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    ownership = supervisor._OwnedProcesses()
    ownership.adopts = True
    try:
        actual_snapshot = supervisor._process_snapshot

        def snapshot():
            # Exclude the transient ps helper used on macOS, retain the real baseline.
            return {
                pid: info
                for pid, info in actual_snapshot().items()
                if info.parent != os.getpid() or pid == baseline.pid
            }

        monkeypatch.setattr(supervisor, "_process_snapshot", snapshot)
        assert baseline.pid not in ownership.refresh({})
        assert baseline.pid not in ownership.owned
        assert not ownership.unknown_roles_seen
        assert baseline.poll() is None
    finally:
        ownership.close()
        baseline.terminate()
        baseline.wait(timeout=3)


@pytest.mark.parametrize("unexpected", [False, True])
@pytest.mark.parametrize("worker_mode", ["detached", "detached-stubborn"])
def test_cleans_setsid_descendant_even_after_direct_parent_exit(launch, unexpected, worker_mode):
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        proc, root, _ = launch(web=worker_mode)
        wait_for(lambda: started(root, "worker") or proc.poll() is not None)
        assert proc.poll() is None, proc.communicate()[0]
        worker_pid = next(row[3] for row in events(root) if row[:2] == ["worker", "start"])
        assert os.getpgid(worker_pid) == worker_pid
        time.sleep(0.2)  # Allow the non-PID-1 macOS fixture to observe ancestry before orphaning.
        before = time.monotonic()
        if unexpected:
            (root / "events.exit-web").touch()
        else:
            proc.terminate()
        output = proc.communicate(timeout=6)[0]
        assert proc.returncode == (1 if unexpected else 0), output
        assert ["worker", "term"] in [row[:2] for row in events(root)], output
        if worker_mode == "detached-stubborn":
            assert time.monotonic() - before >= 0.35
            assert "signal_kill" in output

        def worker_gone():
            try:
                os.kill(worker_pid, 0)
                return False
            except ProcessLookupError:
                return True

        wait_for(worker_gone, timeout=2)
        assert unrelated.poll() is None
    finally:
        unrelated.terminate()
        unrelated.wait(timeout=3)


@pytest.mark.parametrize("web", ["missing", "unhealthy"])
def test_start_failure_returns_nonzero_and_cleans_web(launch, web):
    proc, root, _ = launch(web=web)
    output = proc.communicate(timeout=6)[0]
    assert proc.returncode != 0, output
    if web == "unhealthy":
        assert ["web", "term"] in [item[:2] for item in events(root)], output


def test_unexpected_exit_returns_nonzero(launch):
    proc, root, _ = launch()
    wait_for(lambda: started(root, "web") or proc.poll() is not None)
    (root / "events.exit-web").touch()
    output = proc.communicate(timeout=5)[0]
    assert proc.returncode != 0, output


def test_kill_only_after_grace_period(launch):
    proc, root, _ = launch(web="stubborn")
    wait_for(lambda: started(root, "web") or proc.poll() is not None)
    started_at = time.monotonic()
    proc.terminate()
    output = proc.communicate(timeout=5)[0]
    assert proc.returncode == 0, output
    assert time.monotonic() - started_at >= 0.35
    assert "kill" in output


def test_healthcheck_real_web_service_and_read_only_state(launch):
    from docker.healthcheck import check

    proc, root, web_port = launch()
    wait_for(lambda: started(root, "web") or proc.poll() is not None)
    assert proc.poll() is None, proc.communicate()[0]
    assert check(root / "state", root / "data", web_port, timeout=0.5) == 0
    (root / "state").chmod(0o755)
    assert check(root / "state", root / "data", web_port, timeout=0.5) != 0
    (root / "state").chmod(0o700)


def test_healthcheck_import_exists():
    from docker.healthcheck import check
    from docker.supervisor import SupervisorConfig, run

    assert callable(check) and callable(run) and SupervisorConfig.__dataclass_params__.frozen


def test_container_full_page_probe_uses_shared_total_deadline(tmp_path, monkeypatch):
    from docker.healthcheck import ContainerHealth

    probe = ContainerHealth(timeout=0.1, data_root=tmp_path / "data")
    calls = []

    def request(port, method, path, *args):
        calls.append((port, method, path))
        return 200, {"Content-Type": "text/html"}, b"Research Workbench"

    monkeypatch.setattr(probe, "_request", request)
    assert probe._text_request(18088, "/", max_bytes=100) == (
        200,
        "text/html",
        "Research Workbench",
    )
    assert calls == [(18088, "GET", "/")]


def test_supervisor_web_budget_allows_complete_real_page_readiness(launch):
    proc, root, _ = launch(web="budget-normal")
    wait_for(lambda: (root / "web-ready").exists() or proc.poll() is not None, timeout=15)
    ready = (root / "web-ready").exists()
    if proc.poll() is None:
        proc.terminate()
    output = proc.communicate(timeout=5)[0]
    assert ready, "complete .42 s Web readiness was starved by the per-probe budget"
    assert proc.returncode == 0, output
    paths = [row[1] for row in events(root) if row[0] == "web" and row[1].startswith("get:")]
    assert paths[-3:] == ["get:/api/research/runtime", "get:/", "get:/static/app.mjs"]
    budgets = [json.loads(line) for line in (root / "budgets").read_text().splitlines()]
    assert any(timeout == 3.0 for role, timeout in budgets if role == "web")
    assert ["web", "term"] in [row[:2] for row in events(root)]


@pytest.mark.parametrize("mode", ["clipped", "api-error", "root-error", "static-error"])
def test_supervisor_web_budget_deadline_and_page_failures_cleanup(launch, mode):
    proc, root, _ = launch(web="budget-" + mode)
    output = proc.communicate(timeout=15)[0]
    assert proc.returncode == 1, output
    assert not (root / "web-ready").exists()
    assert "startup_timeout" in output
    budgets = [json.loads(line) for line in (root / "budgets").read_text().splitlines()]
    web_budgets = [timeout for role, timeout in budgets if role == "web"]
    assert web_budgets
    assert max(web_budgets) <= (0.25 if mode == "clipped" else 3.0)
    paths = [row[1] for row in events(root) if row[0] == "web" and row[1].startswith("get:")]
    if mode != "clipped":
        assert paths[-3:] == ["get:/api/research/runtime", "get:/", "get:/static/app.mjs"]
    assert ["web", "term"] in [row[:2] for row in events(root)]
    for role, event, _, pid in events(root):
        if event == "start":
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)


def test_healthcheck_bounds_slow_response(launch):
    from docker.healthcheck import check

    proc, root, web_port = launch()
    wait_for(lambda: started(root, "web") or proc.poll() is not None)
    (root / "events.stall").touch()
    before = time.monotonic()
    assert check(root / "state", root / "data", web_port, timeout=0.15) == 1
    assert time.monotonic() - before < 0.5


def test_unsafe_state_never_starts_a_child(launch):
    proc, root, _ = launch(state_mode=0o755)
    output = proc.communicate(timeout=5)[0]
    assert proc.returncode != 0, output
    assert events(root) == []


def test_shutdown_reaches_process_group_descendants(launch):
    proc, root, _ = launch(web="descendant")
    wait_for(lambda: started(root, "worker") or proc.poll() is not None)
    proc.terminate()
    output = proc.communicate(timeout=5)[0]
    assert proc.returncode == 0, output
    assert ["worker", "term"] in [item[:2] for item in events(root)]


def test_reaps_untracked_children_and_preserves_owned_exit_status():
    from docker.supervisor import _reap_children

    first = subprocess.Popen([sys.executable, "-c", "raise SystemExit(9)"])
    second = subprocess.Popen([sys.executable, "-c", "raise SystemExit(0)"])
    try:
        reaped = set()

        def both_reaped():
            reaped.update(_reap_children({"web": first}))
            return reaped == {first.pid, second.pid}

        wait_for(both_reaped)
        assert first.returncode == 9
        with pytest.raises(ChildProcessError):
            os.waitpid(second.pid, os.WNOHANG)
    finally:
        first.wait(timeout=3)
        second.wait(timeout=3)


def test_entrypoint_is_only_validation_and_exec():
    script = (ROOT / "docker/entrypoint.sh").read_text()
    assert script.splitlines() == [
        "#!/bin/sh",
        "set -eu",
        ': "${RWB_DATA_ROOT:=/data/research-web}"',
        ': "${RWB_RUNTIME_STATE:=/state/runtime}"',
        ': "${RESEARCH_CREDENTIAL_HOME:=/run/rwb-secrets/private}"',
        'test -d "$RWB_DATA_ROOT" && test -w "$RWB_DATA_ROOT"',
        'test -d "${RWB_RUNTIME_STATE%/*}" && test -w "${RWB_RUNTIME_STATE%/*}"',
        'test -d "${RESEARCH_CREDENTIAL_HOME%/*}" && test -w "${RESEARCH_CREDENTIAL_HOME%/*}"',
        "export RWB_DATA_ROOT RWB_RUNTIME_STATE RESEARCH_CREDENTIAL_HOME",
        "exec /opt/rwb/venv/bin/python /opt/rwb/docker/supervisor.py",
    ]


def test_private_mount_leaves_are_prepared_before_ownership_and_reused(tmp_path, monkeypatch):
    import stat

    from docker import supervisor

    root = tmp_path.resolve()
    state_mount, secret_mount = root / "state", root / "secrets"
    state_mount.mkdir(mode=0o700)
    secret_mount.mkdir(mode=0o700)
    config = supervisor.SupervisorConfig(
        data_root=root / "data",
        state_root=state_mount / "runtime",
        credential_root=secret_mount / "private",
        project_root=ROOT,
        python=sys.executable,
        node="unused",
    )
    observed = []

    def stop_after_preparation():
        observed.append(
            tuple(
                (path.stat().st_ino, path.stat().st_uid, stat.S_IMODE(path.stat().st_mode))
                for path in (config.state_root, config.credential_root)
            )
        )
        raise RuntimeError("fixture_stop_before_children")

    monkeypatch.setattr(supervisor, "_OwnedProcesses", stop_after_preparation)
    monkeypatch.setattr(supervisor, "setup_logging", lambda: None)
    monkeypatch.setattr(supervisor.settings, "LOG_DIR", supervisor.settings.LOG_DIR)
    assert supervisor.run(config) == 1
    assert supervisor.run(config) == 1
    assert observed[0] == observed[1]
    assert all(owner == os.getuid() and mode == 0o700 for _, owner, mode in observed[0])


@pytest.mark.parametrize("bad_leaf", ["state", "credential"])
@pytest.mark.parametrize("kind", ["alias", "mode"])
def test_unsafe_private_mount_leaf_fails_before_children(tmp_path, monkeypatch, bad_leaf, kind):
    from docker import supervisor

    root = tmp_path.resolve()
    state, credential = root / "state/runtime", root / "secrets/private"
    state.parent.mkdir(mode=0o700)
    credential.parent.mkdir(mode=0o700)
    path = state if bad_leaf == "state" else credential
    if kind == "alias":
        target = root / "foreign"
        target.mkdir(mode=0o700)
        path.symlink_to(target, target_is_directory=True)
    else:
        path.mkdir(mode=0o755)
    config = supervisor.SupervisorConfig(
        data_root=root / "data",
        state_root=state,
        credential_root=credential,
        project_root=ROOT,
        python=sys.executable,
        node="unused",
    )
    monkeypatch.setattr(
        supervisor, "_OwnedProcesses", lambda: pytest.fail("unsafe mount reached child ownership")
    )
    assert supervisor.run(config) == 1


def test_supervisor_and_health_defaults_share_private_state_leaf(monkeypatch):
    from docker import healthcheck, supervisor

    for name in ("RWB_DATA_ROOT", "RWB_RUNTIME_STATE", "RESEARCH_CREDENTIAL_HOME"):
        monkeypatch.delenv(name, raising=False)
    configs = []
    monkeypatch.setattr(supervisor, "run", lambda config: configs.append(config) or 0)
    assert supervisor.main() == 0
    assert configs[0].state_root == Path("/state/runtime")
    assert configs[0].credential_root == Path("/run/rwb-secrets/private")
    checks = []
    monkeypatch.setattr(healthcheck, "check", lambda *args: checks.append(args) or 0)
    assert healthcheck.main() == 0
    assert checks[0][0] == configs[0].state_root


@pytest.mark.parametrize("name", ["private", "logs"])
@pytest.mark.parametrize(
    "transition", ["mapped", "foreign_uid", "foreign_gid", "mode", "inode", "custom"]
)
def test_docker_first_mkdir_owner_mapping_then_strict_repin(
    tmp_path, monkeypatch, name, transition
):
    from app.research_web.runtime_state import (
        RuntimeStateError,
        runtime_state_directory,
    )
    from docker import supervisor

    mount = tmp_path.resolve() / "mount"
    mount.mkdir(mode=0o700)
    leaf = mount / name
    real_stat, real_fstat, real_mkdir = os.stat, os.fstat, os.mkdir
    mount_node = (real_stat(mount).st_dev, real_stat(mount).st_ino)
    mapped = []

    def project(info):
        if (info.st_dev, info.st_ino) == mount_node:
            values = list(info)
            if not mapped:
                values[4:6] = [0, 0]
            elif transition == "foreign_uid":
                values[4] = os.getuid() + 9876
            elif transition == "foreign_gid":
                values[5] = os.getgid() + 9876
            elif transition == "mode":
                values[0] |= 0o055
            elif transition == "inode":
                values[1] += 99999
            return os.stat_result(values)
        return info

    def mkdir(path, mode=0o777, *, dir_fd=None):
        result = real_mkdir(path, mode, dir_fd=dir_fd)
        if str(path) == name and dir_fd is not None:
            mapped.append(True)
        return result

    monkeypatch.setattr(os, "stat", lambda *args, **kwargs: project(real_stat(*args, **kwargs)))
    monkeypatch.setattr(os, "fstat", lambda descriptor: project(real_fstat(descriptor)))
    monkeypatch.setattr(os, "mkdir", mkdir)
    # Preserve a direct reproducer of why creation inside the strict guard fails.
    with pytest.raises(RuntimeStateError), runtime_state_directory(leaf, create=True):
        pass
    leaf.rmdir()
    mapped.clear()
    monkeypatch.setattr(
        supervisor,
        "_DOCKER_PRIVATE_LEAVES",
        set() if transition == "custom" else {leaf},
        raising=False,
    )
    if transition != "mapped":
        with pytest.raises((RuntimeStateError, OSError)):
            supervisor._prepare_private_leaf(leaf)
        return
    supervisor._prepare_private_leaf(leaf)
    assert mapped == [True]
    with runtime_state_directory(leaf):
        identity = leaf.stat().st_ino
    supervisor._prepare_private_leaf(leaf)
    assert leaf.stat().st_ino == identity


@pytest.mark.parametrize(
    "bad", ["parent_alias", "parent_mode", "foreign_owner", "parent_replace", "leaf_replace"]
)
def test_docker_two_phase_creation_rejects_unsafe_or_replaced_nodes(tmp_path, monkeypatch, bad):
    from app.research_web.runtime_state import RuntimeStateError
    from docker import supervisor

    mount = tmp_path.resolve() / "mount"
    mount.mkdir(mode=0o700)
    leaf = mount / "private"
    monkeypatch.setattr(supervisor, "_DOCKER_PRIVATE_LEAVES", {leaf}, raising=False)
    if bad == "parent_alias":
        other = mount.with_name("other")
        mount.rename(other)
        mount.symlink_to(other, target_is_directory=True)
    elif bad == "parent_mode":
        mount.chmod(0o755)
    elif bad == "foreign_owner":
        real_stat = os.stat
        inode = mount.stat().st_ino

        def foreign_stat(path, *args, **kwargs):
            info = real_stat(path, *args, **kwargs)
            if info.st_ino == inode:
                values = list(info)
                values[4] = os.getuid() + 9876
                return os.stat_result(values)
            return info

        monkeypatch.setattr(os, "stat", foreign_stat)
    else:
        original = supervisor.runtime_state_directory
        from contextlib import contextmanager

        @contextmanager
        def replace_before_repin(path, **kwargs):
            if path == leaf and leaf.exists():
                if bad == "parent_replace":
                    mount.rename(mount.with_name("old"))
                    mount.mkdir(mode=0o700)
                    leaf.mkdir(mode=0o700)
                else:
                    leaf.rename(mount / "old")
                    leaf.mkdir(mode=0o700)
            with original(path, **kwargs) as value:
                yield value

        monkeypatch.setattr(supervisor, "runtime_state_directory", replace_before_repin)
    with pytest.raises((RuntimeStateError, OSError)):
        supervisor._prepare_private_leaf(leaf)


@pytest.mark.parametrize(
    ("error", "kind", "number"),
    [
        (PermissionError(13, "fixture-private-path"), "PermissionError", 13),
        (ValueError("fixture-private-value"), "ValueError", None),
        (RuntimeError("fixture-private-command"), "RuntimeError", None),
    ],
)
@pytest.mark.parametrize("stage", ["logging_setup", "control_preparation"])
def test_failure_diagnostics_only_include_fixed_fields(error, kind, number, stage):
    from docker import supervisor

    class Child:
        returncode = 7

    report = supervisor._failure_diagnostics(stage, error, {"web": Child()})
    assert report == {
        "stage": stage,
        "exception_class": kind,
        "errno": number,
        "web_returncode": 7,
    }
    assert "fixture-private" not in json.dumps(report)


def test_directory_failure_records_stage_before_starting_children(tmp_path, monkeypatch):
    from docker import supervisor

    root = tmp_path.resolve()
    state = root / "state"
    state.mkdir(mode=0o700)
    config = supervisor.SupervisorConfig(
        data_root=root / "data",
        state_root=state,
        project_root=ROOT,
        python=sys.executable,
        node="unused",
    )
    captured = []
    monkeypatch.setattr(supervisor, "_event", lambda *args: None)
    monkeypatch.setattr(
        supervisor, "_emit_failure_diagnostics", lambda value: captured.append(value)
    )

    def fail(_path):
        raise PermissionError(13, "fixture-private-path")

    monkeypatch.setattr(supervisor, "_prepare_private_leaf", fail)
    assert supervisor.run(config) == 1
    assert captured == [
        {
            "stage": "private_directories",
            "exception_class": "PermissionError",
            "errno": 13,
            "web_returncode": None,
        }
    ]


@pytest.mark.parametrize("existing", [False, True])
def test_private_state_uses_strict_guard_without_mapping_or_file_prewrite(
    tmp_path, monkeypatch, existing
):
    from docker import supervisor

    leaf = tmp_path.resolve() / "state" / "runtime"
    leaf.parent.mkdir(mode=0o700)
    if existing:
        leaf.mkdir(mode=0o700)
    assert leaf not in supervisor._DOCKER_PRIVATE_LEAVES
    real_open = os.open

    def no_prewrite(name, flags, mode=0o777, *, dir_fd=None):
        assert not flags & os.O_CREAT, "state preparation prewrote a file"
        return real_open(name, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", no_prewrite)
    supervisor._prepare_private_leaf(leaf)
    assert leaf.stat().st_mode & 0o777 == 0o700
    assert list(leaf.iterdir()) == []


def test_fixed_state_is_excluded_from_bind_mapping_exception():
    from docker import supervisor

    assert Path("/state/runtime") not in supervisor._DOCKER_PRIVATE_LEAVES


def test_readonly_probe_and_prepare_only_never_initialize(tmp_path, monkeypatch):
    from docker import supervisor

    leaf = tmp_path.resolve() / "runtime"
    leaf.mkdir(mode=0o700)
    config = supervisor.SupervisorConfig(
        data_root=tmp_path,
        state_root=leaf,
        project_root=ROOT,
        python=sys.executable,
        node="unused",
    )
    monkeypatch.setattr(
        supervisor, "_prepare_private_leaf", lambda *args, **kwargs: pytest.fail("initialized")
    )
    real_open = os.open

    def no_create(name, flags, mode=0o777, *, dir_fd=None):
        assert not flags & os.O_CREAT
        return real_open(name, flags, mode, dir_fd=dir_fd)

    class ReadonlyHealth:
        def __init__(self, **kwargs):
            pass

        def _web_healthy(self):
            return True

    monkeypatch.setattr(os, "open", no_create)
    monkeypatch.setattr(supervisor, "ContainerHealth", ReadonlyHealth)
    assert supervisor.real_probe(config, "web", 1)
    monkeypatch.setattr(supervisor, "prepare_controls", lambda *args: None)
    assert (
        supervisor.main(["--prepare-controls-only", "--previous-origin", "http://127.0.0.1:8088"])
        == 0
    )
    assert list(leaf.iterdir()) == []
