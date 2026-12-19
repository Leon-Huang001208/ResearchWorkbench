import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner


@pytest.fixture(autouse=True)
def isolated_os_native_candidate(tmp_path, monkeypatch):
    from research_workbench_entrypoint import web_bootstrap

    monkeypatch.setattr(
        web_bootstrap,
        "_standard_native_data_root",
        lambda: tmp_path / "os-user/.research-workbench/research-web",
    )


@pytest.mark.parametrize("action", ["start", "restart"])
def test_native_public_port_options_reach_lifecycle(monkeypatch, action):
    from app.cli import main as module

    ports = []

    class Manager:
        def __init__(self, **options):
            ports.append(options)

        def start(self, **options):
            return {
                "services": {
                    role: {"running": True, "healthy": True, "port": port, "pid": None}
                    for role, port in (("web", 48001), ("runtime", 48002))
                },
                "url": "http://127.0.0.1:48001/#/fingpt",
            }

        restart = start

    monkeypatch.setattr(module, "WebServiceManager", Manager)
    output = CliRunner().invoke(
        module.cli, ["web", action, "--web-port", "48001", "--runtime-port", "48002", "--no-open"]
    )
    assert output.exit_code == 0, output.output
    assert ports == [{"web_port": 48001, "runtime_port": 48002}]


def test_native_status_json_preserves_public_shape_and_hides_paths(monkeypatch):
    from app.cli import main as module

    class Manager:
        def status(self):
            return {
                "url": "http://127.0.0.1:8088/#/fingpt",
                "services": {
                    role: {
                        "running": False,
                        "healthy": False,
                        "pid": None,
                        "port": port,
                        "log": "/private/SECRET.log",
                    }
                    for role, port in (("web", 8088), ("runtime", 3081))
                },
            }

    monkeypatch.setattr(module, "WebServiceManager", Manager)
    result = CliRunner().invoke(module.cli, ["web", "status", "--json"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output)
    assert report["schema_version"] == 2 and report["mode"] == "native"
    assert report["ok"] is True and report["issues"] == []
    assert report["services"]["web"]["running"] is False
    assert report["url"] == "http://127.0.0.1:8088/#/fingpt"
    assert "SECRET" not in result.output


def test_native_web_logs_cli_options(monkeypatch):
    from app.cli import main as module

    calls = []

    class Manager:
        def logs(self, *, tail, follow):
            calls.append((tail, follow))
            return 0

    monkeypatch.setattr(module, "WebServiceManager", Manager)
    result = CliRunner().invoke(module.cli, ["web", "logs", "--tail", "7", "--follow"])
    assert result.exit_code == 0, result.output
    assert calls == [(7, True)]
    assert "logs" in CliRunner().invoke(module.cli, ["web", "--help"]).output


def _isolated_launcher(tmp_path):
    root = Path(__file__).resolve().parents[2]
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    shutil.copy2(root / "rwb", checkout / "rwb")
    shutil.copytree(
        root / "research_workbench_entrypoint",
        checkout / "research_workbench_entrypoint",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    environment = {"HOME": str(home), "PATH": os.environ["PATH"], "PYTHONPATH": "/foreign"}
    return checkout, home, environment


def _docker_missing_environment(tmp_path, environment):
    """Give the launcher its shell tools without exposing host Docker binaries."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "python3").symlink_to(sys.executable)
    for tool in ("dirname", "readlink"):
        executable = shutil.which(tool, path=os.defpath)
        if executable is None:
            pytest.fail(f"required launcher tool unavailable: {tool}")
        (bindir / tool).symlink_to(executable)
    environment["PATH"] = str(bindir)
    return bindir


def test_missing_docker_path_is_isolated_in_the_child(tmp_path):
    _, _, environment = _isolated_launcher(tmp_path)
    bindir = _docker_missing_environment(tmp_path, environment)
    completed = subprocess.run(
        [
            str(bindir / "python3"),
            "-S",
            "-c",
            (
                "import json,os,shutil,sys; print(json.dumps({"
                "'path': os.environ['PATH'], 'docker': shutil.which('docker'),"
                "'click_loaded': 'click' in sys.modules}))"
            ),
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    value = json.loads(completed.stdout)
    assert value == {"path": str(bindir), "docker": None, "click_loaded": False}


def test_docker_bootstrap_runs_without_site_packages_or_click(tmp_path):
    from research_workbench_entrypoint.runtime_mode import RuntimeModeStore

    checkout, home, environment = _isolated_launcher(tmp_path)
    bindir = _docker_missing_environment(tmp_path, environment)
    RuntimeModeStore(home / ".research-workbench").write("docker")
    script = (
        "import sys; from pathlib import Path; "
        "from research_workbench_entrypoint.bootstrap import dispatch; "
        "status=dispatch(['web','status','--json'], Path.cwd()); "
        "assert status == 1; "
        "assert 'click' not in sys.modules and 'app.cli.main' not in sys.modules"
    )
    completed = subprocess.run(
        [str(bindir / "python3"), "-S", "-c", script],
        cwd=checkout,
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert json.loads(completed.stdout)["issues"] == ["docker_cli_missing"]


def _mark_test_environment_owned(checkout):
    (checkout / ".venv/.rwb-web-environment.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "owner": "research-workbench-web-installer",
                "project_root_sha256": hashlib.sha256(str(checkout.resolve()).encode()).hexdigest(),
                "python": "Python 3.12.0",
                "created_at": "2026-10-05T00:00:00Z",
            }
        )
    )


def test_runtime_status_without_venv_is_read_only(tmp_path):
    checkout, home, environment = _isolated_launcher(tmp_path)
    result = subprocess.run(
        [str(checkout / "rwb"), "runtime", "status", "--json"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["mode"] == "native"
    assert not (home / ".research-workbench").exists()


@pytest.mark.parametrize("native_environment", ["missing", "unowned", "unusable"])
def test_docker_web_status_without_venv_is_stdlib_only(tmp_path, native_environment):
    from research_workbench_entrypoint.runtime_mode import RuntimeModeStore

    checkout, home, environment = _isolated_launcher(tmp_path)
    if native_environment != "missing":
        python = checkout / ".venv/bin/python"
        python.parent.mkdir(parents=True)
        python.write_text("not an executable Native environment")
        if native_environment == "unusable":
            _mark_test_environment_owned(checkout)
    RuntimeModeStore(home / ".research-workbench").write("docker")
    _docker_missing_environment(tmp_path, environment)
    result = subprocess.run(
        [str(checkout / "rwb"), "web", "status", "--json"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["issues"] == ["docker_cli_missing"]
    assert "Python 环境不存在" not in result.stderr


def test_native_and_legacy_exec_exact_venv_argv_environment_exit(tmp_path):
    checkout, home, environment = _isolated_launcher(tmp_path)
    python = checkout / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(
        '#!/bin/sh\nif [ "$1" = -c ]; then exit 0; fi\nprintf \'%s\\n\' "$@"\nprintf \'%s\\n\' "$PYTHONPATH" "$RESEARCH_NODE_BINARY"\nexit 37\n'
    )
    python.chmod(0o755)
    _mark_test_environment_owned(checkout)
    node = home / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node"
    node.parent.mkdir(parents=True)
    node.write_text("")
    node.chmod(0o755)
    for args in (["web", "status"], ["legacy-command", "space value", "$literal"]):
        result = subprocess.run(
            [str(checkout / "rwb"), *args],
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert result.returncode == 37, result.stderr
        assert result.stdout.splitlines() == [
            "-m",
            "research_workbench_entrypoint",
            *args,
            str(checkout) + ":/foreign",
            str(node),
        ]


def test_legacy_delegation_does_not_read_unrelated_mode_record(tmp_path):
    checkout, home, environment = _isolated_launcher(tmp_path)
    python = checkout / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\nif [ "$1" = -c ]; then exit 0; fi\nexit 37\n')
    python.chmod(0o755)
    _mark_test_environment_owned(checkout)
    record = home / ".research-workbench" / "install" / "runtime.json"
    record.parent.mkdir(parents=True, mode=0o700)
    record.write_text("corrupt")
    record.chmod(0o600)
    completed = subprocess.run(
        [str(checkout / "rwb"), "legacy-command"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert completed.returncode == 37


@pytest.mark.parametrize(
    "prefix",
    [
        ["--log-level", "DEBUG"],
        ["--log-level=WARNING"],
        ["--log-file", "ignored.log"],
        ["--log-file=ignored.log"],
        ["--log-level=INFO", "--log-file", "ignored.log"],
    ],
)
@pytest.mark.parametrize("command", ["web", "runtime"])
def test_prefixed_docker_commands_without_venv(tmp_path, prefix, command):
    from research_workbench_entrypoint.runtime_mode import RuntimeModeStore

    checkout, home, environment = _isolated_launcher(tmp_path)
    RuntimeModeStore(home / ".research-workbench").write("docker")
    _docker_missing_environment(tmp_path, environment)
    completed = subprocess.run(
        [str(checkout / "rwb"), *prefix, command, "status", "--json"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    value = json.loads(completed.stdout)
    assert value["mode"] == "docker"
    assert value["issues"] == (["docker_cli_missing"] if command == "web" else [])
    assert not (checkout / "ignored.log").exists()


@pytest.mark.parametrize(
    "prefix",
    [
        ["--log-level"],
        ["--log-level="],
        ["--log-level", "--log-file=x"],
        ["--log-level=bogus"],
        ["--log-file"],
        ["--log-file="],
    ],
)
def test_malformed_root_options_fail_with_clean_json(tmp_path, prefix):
    checkout, _, environment = _isolated_launcher(tmp_path)
    completed = subprocess.run(
        [str(checkout / "rwb"), *prefix],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert completed.returncode == 1
    assert json.loads(completed.stdout)["issues"] == ["runtime_root_option_invalid"]


def test_native_prefix_argv_is_preserved_exactly(tmp_path):
    checkout, _, environment = _isolated_launcher(tmp_path)
    python = checkout / ".venv/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(
        '#!/bin/sh\nif [ "$1" = -c ]; then exit 0; fi\nprintf \'%s\\n\' "$@"\nexit 37\n'
    )
    python.chmod(0o755)
    _mark_test_environment_owned(checkout)
    args = ["--log-level=DEBUG", "--log-file", "space name.log", "web", "status"]
    completed = subprocess.run(
        [str(checkout / "rwb"), *args],
        env=environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert completed.returncode == 37
    assert completed.stdout.splitlines() == ["-m", "research_workbench_entrypoint", *args]


def test_web_help_does_not_import_legacy_research_stack():
    project_root = Path(__file__).resolve().parents[2]
    script = """
import sys
from click.testing import CliRunner
from app.cli.main import cli

assert "services.ask_factory" not in sys.modules
result = CliRunner().invoke(cli, ["--help"])
assert result.exit_code == 0, result.output
assert "web" in result.output
assert "migrate-research-data" in result.output
assert "services.ask_factory" not in sys.modules
"""
    completed = subprocess.run(
        [sys.executable, "-c", script],
        cwd=project_root,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr or completed.stdout


def test_stable_entrypoint_prioritizes_current_repository(monkeypatch):
    import research_workbench_entrypoint
    from research_workbench_entrypoint import bootstrap

    monkeypatch.setattr(bootstrap, "dispatch", lambda *_args: None)

    project_root = str(Path(research_workbench_entrypoint.__file__).resolve().parents[1])
    monkeypatch.setattr(sys, "path", ["/sibling-project", *sys.path])

    class StopAfterImport(RuntimeError):
        pass

    monkeypatch.setattr(
        "app.cli.main.cli",
        lambda *args, **kwargs: (_ for _ in ()).throw(StopAfterImport),
    )
    try:
        research_workbench_entrypoint.main()
    except StopAfterImport:
        pass

    assert sys.path[0] == project_root


def test_repository_launcher_does_not_depend_on_editable_site_path():
    project_root = Path(__file__).resolve().parents[2]
    launcher = project_root / "rwb"

    completed = subprocess.run(
        [str(launcher), "--help"],
        cwd=project_root,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": "/missing-project"},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout
    assert "web" in completed.stdout


def test_repository_launcher_ignores_shadow_package_in_calling_directory(tmp_path):
    project_root = Path(__file__).resolve().parents[2]
    launcher = project_root / "rwb"
    shadow = tmp_path / "research_workbench_entrypoint"
    shadow.mkdir()
    (shadow / "__init__.py").write_text("", encoding="utf-8")
    (shadow / "__main__.py").write_text("print('shadow-entrypoint')\n", encoding="utf-8")

    completed = subprocess.run(
        [str(launcher), "--help"],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout
    assert "web" in completed.stdout
    assert "shadow-entrypoint" not in completed.stdout


def test_web_doctor_supports_safe_json_and_human_output(monkeypatch):
    from app.cli import main as cli_module

    report = {
        "schema_version": 2,
        "ok": True,
        "installation_ok": True,
        "product_ready": False,
        "model_ready": False,
        "issues": ["web_state_invalid"],
        "warnings": ["loopback_proxy_bypass_missing"],
        "python": {"version": "Python 3.12.9", "lock_matches_manifest": True},
        "node": {"version": "v24.8.0"},
        "cjpy": {"version": "0.5.2", "ready": True},
        "dsh": {"ready": True},
        "services": {
            "runtime": {
                "state": "valid",
                "process": "alive",
                "ownership": "owned",
                "port_state": "listening",
                "protocol": "passed",
                "ready": True,
                "port": 3081,
                "running": True,
                "healthy": True,
                "pid": 101,
                "issues": [],
            },
            "web": {
                "state": "invalid",
                "process": "inaccessible",
                "ownership": "unknown",
                "port_state": "closed",
                "protocol": "not_run",
                "ready": False,
                "port": 8088,
                "running": False,
                "healthy": False,
                "pid": None,
                "issues": ["web_state_invalid"],
            },
        },
    }

    class Manager:
        def doctor(self):
            logging.getLogger("doctor-json-contract").warning("diagnostic warning")
            return report

    monkeypatch.setattr(cli_module, "WebServiceManager", Manager)
    json_result = CliRunner().invoke(cli_module.cli, ["web", "doctor", "--json"])
    human_result = CliRunner().invoke(cli_module.cli, ["web", "doctor"])

    assert json_result.exit_code == 0, json_result.output
    assert json.loads(json_result.stdout) == report
    assert "diagnostic warning" in json_result.stderr
    assert human_result.exit_code == 0, human_result.output
    assert "Installation: ready" in human_result.output
    assert "Product: not ready" in human_result.output
    assert "Model: not ready" in human_result.output
    assert "CJPY: 0.5.2" in human_result.output
    assert "DSH: ready" in human_result.output
    assert "issues: web_state_invalid" in human_result.output
    assert "warnings: loopback_proxy_bypass_missing" in human_result.output


def test_web_status_exits_zero_with_safe_service_issues(monkeypatch):
    from app.cli import main as cli_module

    private_path = "/private/project/secret-token"

    class Manager:
        def status(self):
            return {
                "url": "http://127.0.0.1:8088/#/fingpt",
                "product_ready": False,
                "warnings": [],
                "services": {
                    "runtime": {
                        "state": "invalid",
                        "process": "inaccessible",
                        "ownership": "unknown",
                        "port_state": "closed",
                        "protocol": "not_run",
                        "ready": False,
                        "running": False,
                        "healthy": False,
                        "pid": None,
                        "port": 3081,
                        "issues": ["runtime_state_invalid"],
                        "log": private_path,
                    },
                    "web": {
                        "state": "missing",
                        "process": "missing",
                        "ownership": "unknown",
                        "port_state": "closed",
                        "protocol": "not_run",
                        "ready": False,
                        "running": False,
                        "healthy": False,
                        "pid": None,
                        "port": 8088,
                        "issues": [],
                        "log": private_path,
                    },
                },
            }

    monkeypatch.setattr(cli_module, "WebServiceManager", Manager)

    result = CliRunner().invoke(cli_module.cli, ["web", "status"])

    assert result.exit_code == 0, result.output
    assert "runtime_state_invalid" in result.output
    assert private_path not in result.output


def test_data_cli_retires_legacy_connector_registry_and_exposes_52_tool_commands():
    import ast

    from app.cli.commands.data import data_group

    project_root = Path(__file__).resolve().parents[2]
    data_py = project_root / "app" / "cli" / "commands" / "data.py"
    source = data_py.read_text(encoding="utf-8")
    tree = ast.parse(source)

    imported_modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported_modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.append(node.module)

    forbidden_prefixes = (
        "core.connectors",
        "connectors",
        "core.source_registry",
        "services.",
        "workers.",
    )
    for mod in imported_modules:
        assert not mod.startswith(forbidden_prefixes), f"forbidden legacy import: {mod}"
    assert "core.connectors" not in source

    assert set(data_group.commands) == {"domains", "tools", "describe", "run", "catalog"}
    for retired in (
        "list",
        "ingest",
        "backfill",
        "validate",
        "status",
        "file",
        "schedule",
        "workers",
        "stream",
    ):
        assert retired not in data_group.commands


def test_data_resolve_data_root_precedence(tmp_path, monkeypatch):
    from app.cli.commands.data import _resolve_data_root

    explicit = tmp_path / "explicit-home"
    env_home = tmp_path / "env-home"
    fake_home = tmp_path / "user-home"

    monkeypatch.setenv("RESEARCH_DATA_HOME", str(env_home))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    assert _resolve_data_root(explicit) == explicit
    assert _resolve_data_root(None) == env_home

    monkeypatch.delenv("RESEARCH_DATA_HOME", raising=False)
    assert _resolve_data_root(None) == fake_home / ".research-workbench" / "research-web"


def test_data_domains_command_json_and_human():
    from app.cli import main as cli_module
    from app.research_web.datahub.domains import DOMAINS

    json_result = CliRunner().invoke(cli_module.cli, ["data", "domains", "--json"])
    assert json_result.exit_code == 0, json_result.output
    payload = json.loads(json_result.stdout)
    assert payload["ok"] is True
    assert payload["domain_count"] == 10
    assert payload["tool_count"] == 48
    assert [dom["id"] for dom in payload["domains"]] == [dom.id for dom in DOMAINS]
    assert sum(dom["tool_count"] for dom in payload["domains"]) == 48

    human_result = CliRunner().invoke(cli_module.cli, ["data", "domains"])
    assert human_result.exit_code == 0, human_result.output
    assert "stock_data" in human_result.output
    assert "48 tools" in human_result.output


def test_data_tools_command_filters_and_invalid_filters():
    from app.cli import main as cli_module

    all_result = CliRunner().invoke(cli_module.cli, ["data", "tools", "--json"])
    assert all_result.exit_code == 0, all_result.output
    all_payload = json.loads(all_result.stdout)
    assert all_payload["ok"] is True
    assert all_payload["count"] == 48

    filtered = CliRunner().invoke(
        cli_module.cli,
        ["data", "tools", "--domain", "stock_data", "--status", "available", "--json"],
    )
    assert filtered.exit_code == 0, filtered.output
    filtered_payload = json.loads(filtered.stdout)
    assert filtered_payload["ok"] is True
    assert filtered_payload["count"] > 0
    assert all(
        item["domain"] == "stock_data" and item["availability"] == "available"
        for item in filtered_payload["tools"]
    )

    bad_domain = CliRunner().invoke(
        cli_module.cli, ["data", "tools", "--domain", "nonexistent_domain", "--json"]
    )
    assert bad_domain.exit_code == 1
    assert json.loads(bad_domain.stdout)["error"]["code"] == "invalid_domain"

    bad_status = CliRunner().invoke(
        cli_module.cli, ["data", "tools", "--status", "bogus_status", "--json"]
    )
    assert bad_status.exit_code == 1
    assert json.loads(bad_status.stdout)["error"]["code"] == "invalid_status"


def test_data_describe_command_valid_and_unknown():
    from app.cli import main as cli_module

    ok_result = CliRunner().invoke(
        cli_module.cli, ["data", "describe", "get_fund_detail", "--json"]
    )
    assert ok_result.exit_code == 0, ok_result.output
    payload = json.loads(ok_result.stdout)
    assert payload["ok"] is True
    assert payload["name"] == "get_fund_detail"
    assert payload["domain"] == "fund_data"
    assert payload["availability"] == "available"
    assert "eastmoney_fund" in payload["public_sources"]
    assert payload["supports_qa"] is False
    assert "code" in payload["parameters"]["properties"]

    bad_result = CliRunner().invoke(
        cli_module.cli, ["data", "describe", "datahub_get_fund_data", "--json"]
    )
    assert bad_result.exit_code == 1
    assert json.loads(bad_result.stdout)["error"]["code"] == "unknown_business_tool"


def test_data_run_preserves_zero_prefix_and_reads_bounded_snapshot_rows(tmp_path, monkeypatch):
    from app.cli import main as cli_module
    from app.cli.commands import data as data_cmd
    from app.research_web.store import StoreError

    calls: list[dict] = []
    rows_fixture = [{"idx": i, "code": "000001"} for i in range(5)]

    class FakeSnapshots:
        def __init__(self, fail_read: bool = False) -> None:
            self.fail_read = fail_read

        def read(self, sid: str, did: str, name: str) -> bytes:
            assert sid == "cli"
            assert name == "rows.json"
            if self.fail_read:
                raise StoreError("missing_snapshot")
            return json.dumps(rows_fixture).encode("utf-8")

    class FakeHub:
        def __init__(self, fail_read: bool = False) -> None:
            self.snapshots = FakeSnapshots(fail_read=fail_read)

        async def query_system(
            self,
            scope_key: str,
            tool_name: str,
            arguments: dict | None = None,
            *,
            refresh: bool = False,
            call_id: str | None = None,
            overrides: dict | None = None,
        ) -> dict:
            logging.getLogger("data-run-noise").warning("should-not-hit-stdout")
            calls.append(
                {
                    "scope_key": scope_key,
                    "tool_name": tool_name,
                    "arguments": dict(arguments or {}),
                    "refresh": refresh,
                    "overrides": overrides,
                }
            )
            return {
                "dataset_id": "11111111-1111-1111-1111-111111111111",
                "capability": "fund_data",
                "status": "complete",
                "provider": "eastmoney_fund",
                "cache_hit": False,
                "data_success": True,
                "row_count": len(rows_fixture),
                "pagination_complete": False,
                "provider_total": 27,
                "pages_fetched": 2,
                "as_of": None,
                "limitations": [],
                "missing": [],
                "sample": rows_fixture[:2],
            }

    monkeypatch.setattr(data_cmd, "_build_datahub", lambda data_home=None: FakeHub(fail_read=False))

    res = CliRunner().invoke(
        cli_module.cli,
        [
            "data",
            "run",
            "get_fund_detail",
            "--params",
            '{"code": "999999", "dataset": "nav", "limit": 10}',
            "--param",
            "code=000001",
            "--param",
            "limit=3",
            "--limit",
            "2",
            "--data-home",
            str(tmp_path),
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["ok"] is True
    assert payload["row_count"] == 5
    assert payload["returned_count"] == 2
    assert payload["rows"] == rows_fixture[:2]
    assert payload["pagination_complete"] is False
    assert payload["provider_total"] == 27
    assert payload["pages_fetched"] == 2
    assert "should-not-hit-stdout" not in res.stdout

    assert len(calls) == 1
    assert calls[0]["scope_key"] == "cli"
    assert calls[0]["tool_name"] == "get_fund_detail"
    assert calls[0]["arguments"] == {"code": "000001", "dataset": "nav", "limit": 3}
    assert isinstance(calls[0]["arguments"]["code"], str)
    assert isinstance(calls[0]["arguments"]["limit"], int)
    assert calls[0]["overrides"] is None

    # Verify string preservation on stock kline (asset + aftime) and non-colliding source on get_financial_data
    res_kline = CliRunner().invoke(
        cli_module.cli,
        [
            "data",
            "run",
            "get_stock_kline",
            "--param",
            "asset=000001.SH",
            "--param",
            "start_date=2025-01-01",
            "--param",
            "end_date=2025-01-10",
            "--param",
            "aftime=0",
            "--source",
            "akshare",
            "--refresh",
            "--json",
        ],
    )
    assert res_kline.exit_code == 0, res_kline.output
    assert calls[-1]["arguments"]["asset"] == "000001.SH"
    assert calls[-1]["arguments"]["aftime"] == "0"
    assert calls[-1]["refresh"] is True
    assert calls[-1]["overrides"] == {"source": "akshare", "refresh": True}

    res_fin = CliRunner().invoke(
        cli_module.cli,
        [
            "data",
            "run",
            "query_external_dataset",
            "--param",
            "source=ext_daole",
            "--param",
            "dataset=gdp",
            "--source",
            "ext_finance_mcp",
            "--json",
        ],
    )
    assert res_fin.exit_code == 0, res_fin.output
    assert calls[-1]["arguments"]["source"] == "ext_daole"
    assert calls[-1]["overrides"] == {"source": "ext_finance_mcp"}

    # Fallback to result["sample"] when snapshot read is unavailable
    monkeypatch.setattr(data_cmd, "_build_datahub", lambda data_home=None: FakeHub(fail_read=True))
    res_fallback = CliRunner().invoke(
        cli_module.cli,
        [
            "data",
            "run",
            "get_fund_detail",
            "--param",
            "code=000001",
            "--param",
            "dataset=nav",
            "--limit",
            "1",
            "--json",
        ],
    )
    assert res_fallback.exit_code == 0, res_fallback.output
    fallback_payload = json.loads(res_fallback.stdout)
    assert fallback_payload["rows"] == rows_fixture[:1]
    assert fallback_payload["pagination_complete"] is False
    assert fallback_payload["provider_total"] == 27
    assert fallback_payload["pages_fetched"] == 2


@pytest.mark.parametrize(
    "page,count,status,complete,total,fetched",
    [
        (1, 25, "snapshot", False, 27, 1),
        (2, 2, "snapshot", True, 27, 1),
        (3, 0, "empty", True, 27, 1),
        (1, 0, "empty", True, 0, 1),
        (1, 2, "partial", False, None, 0),
        (1, 2, "snapshot", None, None, None),
    ],
)
def test_data_run_preserves_provider_pagination(
    tmp_path, monkeypatch, page, count, status, complete, total, fetched
):
    from app.cli import main as cli_module
    from app.cli.commands import data as data_cmd

    class FakeHub:
        async def query_system(self, scope_key, tool_name, arguments, **kwargs):
            assert scope_key == "cli" and tool_name == "get_index_constituents"
            assert arguments["page"] == page and arguments["page_size"] == 25
            result = {
                "status": status,
                "data_success": status in ("snapshot", "empty"),
                "row_count": count,
                "sample": [{"idx": i} for i in range(min(count, 2))],
            }
            if complete is not None:
                result.update(
                    pagination_complete=complete, provider_total=total, pages_fetched=fetched
                )
            return result

    monkeypatch.setattr(data_cmd, "_build_datahub", lambda data_home: FakeHub())
    params = {"index": "HSI.HI", "page": page, "page_size": 25}
    res = CliRunner().invoke(
        cli_module.cli,
        [
            "data",
            "run",
            "get_index_constituents",
            "--params",
            json.dumps(params),
            "--data-home",
            str(tmp_path),
            "--limit",
            "1",
            "--json",
        ],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["ok"] is True
    assert payload["data_success"] is (status in ("snapshot", "empty"))
    assert payload["row_count"] == count
    assert payload["returned_count"] == min(count, 1)
    assert payload["pagination_complete"] is complete
    assert payload["provider_total"] == total
    assert payload["pages_fetched"] == fetched


def test_data_run_overseas_kline_trace(tmp_path, monkeypatch):
    from app.cli import main as cli_module
    from app.cli.commands import data as data_cmd

    gj, tencent = "ext_gjresearch", "global_indices"
    skipped = {"source": gj, "status": "skipped", "reason": "runtime_source_exhausted"}
    selected = {"source": tencent, "status": "selected"}
    failed = {"source": gj, "status": "failed", "failure_code": "vendor_unreachable"}
    complete = {"source": tencent, "status": "complete"}
    span = {"start_date": "2026-12-10", "end_date": "2026-12-16"}
    result = {
        "provider": tencent,
        "status": "complete",
        "attempted_sources": [dict(skipped, extra="PRIVATE"), selected],
        "provider_metadata": {
            "extra": "PRIVATE",
            "execution_attempts": [dict(failed, extra="PRIVATE"), complete],
        },
        "actual_range": dict(span, path="PRIVATE"),
        "sample": [{"date": "2026-12-10"}],
    }

    class FakeHub:
        async def query_system(self, scope_key, tool_name, arguments, **kwargs):
            assert scope_key == "cli" and tool_name == "get_stock_kline"
            return result

    monkeypatch.setattr(data_cmd, "_build_datahub", lambda data_home: FakeHub())

    def run(target, *, human=False):
        args = ["data", "run", "get_stock_kline", "--data-home", str(tmp_path), "--limit", "1"]
        for param in (target, "start_date=20261210", "end_date=20261216"):
            args.extend(["--param", param])
        if not human:
            args.append("--json")
        res = CliRunner().invoke(cli_module.cli, args)
        assert res.exit_code == 0, res.output
        assert "PRIVATE" not in res.stdout
        return res.stdout if human else json.loads(res.stdout)

    for target in ("asset=AAPL.US", "windcode=09988.HK"):
        payload = run(target)
        assert payload["attempted_sources"] == [skipped, selected]
        assert payload["execution_attempts"] == [failed, complete]
        assert payload["actual_range"] == span and payload["as_of"] is None
        assert "provider_metadata" not in payload
    text = run("asset=BRK.B.US", human=True)
    assert "runtime_source_exhausted" in text and "vendor_unreachable" in text
    assert "2026-12-16" in text
    fields = {"execution_attempts", "attempted_sources", "actual_range"}
    assert fields.isdisjoint(run("asset=600519.SH"))

    result.update(status="failed", data_success=False, actual_range=None)
    second = {"source": tencent, "status": "failed", "failure_code": "provider_timeout"}
    result["provider_metadata"]["execution_attempts"] = [failed, second]
    payload = run("asset=AAPL.US")
    assert payload["ok"] and not payload["data_success"] and payload["status"] == "failed"
    assert payload["execution_attempts"] == [failed, second] and "actual_range" not in payload

    result.update(
        attempted_sources=[dict(skipped, reason="PRIVATE"), dict(selected, source="PRIVATE")],
        provider_metadata={
            "execution_attempts": [
                None,
                dict(failed, failure_code="PRIVATE"),
                dict(complete, status="PRIVATE"),
            ]
        },
        actual_range=dict(span, start_date="2026-02-30"),
    )
    payload = run("asset=AAPL.US")
    assert payload["attempted_sources"] == [{"source": gj, "status": "skipped"}]
    assert payload["execution_attempts"] == [{"source": gj, "status": "failed"}]
    assert "actual_range" not in payload
    result.clear()
    assert fields.isdisjoint(run("asset=AAPL.US"))


def test_data_run_fail_closed_cases(tmp_path):
    from app.cli import main as cli_module

    unknown = CliRunner().invoke(cli_module.cli, ["data", "run", "unknown_tool_xyz", "--json"])
    assert unknown.exit_code == 1
    assert json.loads(unknown.stdout)["error"]["code"] == "unknown_business_tool"

    bad_params = CliRunner().invoke(
        cli_module.cli,
        ["data", "run", "get_fund_detail", "--params", "{not-json", "--json"],
    )
    assert bad_params.exit_code == 1
    assert json.loads(bad_params.stdout)["error"]["code"] == "invalid_data_query"

    removed_stub = CliRunner().invoke(
        cli_module.cli,
        [
            "data",
            "run",
            "get_fund_price_indicators",
            "--params",
            '{"windcode":"000001.OF"}',
            "--data-home",
            str(tmp_path),
            "--json",
        ],
    )
    assert removed_stub.exit_code == 1
    assert json.loads(removed_stub.stdout)["error"]["code"] == "unknown_business_tool"

    unconfigured = CliRunner().invoke(
        cli_module.cli,
        [
            "data",
            "run",
            "get_bond_basicinfo",
            "--param",
            "windcode=110059.SH",
            "--data-home",
            str(tmp_path),
            "--json",
        ],
    )
    assert unconfigured.exit_code == 1
    assert json.loads(unconfigured.stdout)["error"]["code"] == "data_capability_unavailable"


def test_data_catalog_isolated_no_probes_no_secrets(tmp_path, monkeypatch):
    from app.cli import main as cli_module
    from app.research_web.datahub import DataHub

    secret_token = "super-secret-token-value-98765"
    monkeypatch.setenv("TUSHARE_TOKEN", secret_token)

    def fail_if_probed(*_args, **_kwargs):
        raise AssertionError("rwb data catalog must never trigger live vendor probes")

    monkeypatch.setattr(DataHub, "start_probe", fail_if_probed)
    monkeypatch.setattr(DataHub, "run_probe", fail_if_probed)

    res = CliRunner().invoke(
        cli_module.cli,
        ["data", "catalog", "--data-home", str(tmp_path), "--json"],
    )
    assert res.exit_code == 0, res.output
    payload = json.loads(res.stdout)
    assert payload["ok"] is True
    assert payload["summary"]["domains"] == 10
    assert payload["summary"]["tools"] == 48
    assert len(payload["sources"]) > 0
    assert secret_token not in res.stdout
    assert str(tmp_path) not in res.stdout
