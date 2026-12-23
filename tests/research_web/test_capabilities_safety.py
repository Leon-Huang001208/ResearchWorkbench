"""Additional fail-closed import and publication recovery checks."""

import hashlib
import importlib.metadata
import io
import stat
import zipfile

import pytest
from test_capabilities import api as api_fixture
from test_capabilities import candidate, create

from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.capabilities.models import CapabilityError

api = api_fixture


def check_script(client, content):
    value = candidate()
    value["files"] = [{"path": "scripts/research.py", "content": content}]
    value["reviewed_scripts"] = [hashlib.sha256(content.encode()).hexdigest()]
    row = create(client, value)
    return client.post(f"/api/research/capabilities/{row['id']}/check").json()


def test_reviewed_script_cannot_spawn_host_processes(api, tmp_path):
    client, _, _ = api
    marker = tmp_path / "must-not-exist"
    content = "import subprocess\n" f"subprocess.run(['touch', {str(marker)!r}], check=True)\n"
    check = check_script(client, content)

    runtime_issues = [
        item for item in check["issues"] if item["code"] == "runtime_incompatible_script"
    ]
    assert not check["valid"]
    assert runtime_issues
    assert "禁止派生进程" in runtime_issues[0]["message"]
    assert "宿主命令" in runtime_issues[0]["message"]
    assert not marker.exists()


@pytest.mark.parametrize(
    "content",
    [
        "import subprocess as process_module",
        "from subprocess import run as launch",
        "import subprocess\nlauncher = subprocess.run",
        "import os as host_os\nlaunch = host_os.system",
        "from os import popen as host_popen\nlaunch = host_popen",
        "import os\nlaunch = os.spawnlp",
        "from os import posix_spawn as launch\ncopy = launch",
        "import os\nlaunch = os.forkpty",
        "from os import execve as replace_process\nlaunch = replace_process",
        "import pty as pseudo_terminal\nlaunch = pseudo_terminal.spawn",
        "from pty import spawn as launch\ncopy = launch",
        "import asyncio as aio\nlaunch = aio.create_subprocess_exec",
        "from asyncio import create_subprocess_shell as launch\ncopy = launch",
        "import multiprocessing as process_pool",
        "import multiprocessing.pool as worker_pool",
        "from multiprocessing import Process as Worker",
        "from multiprocessing.pool import Pool as WorkerPool",
        "import concurrent.futures as future_pool\nlaunch = future_pool.ProcessPoolExecutor",
        "import concurrent.futures\nlaunch = concurrent.futures.ProcessPoolExecutor",
        "from concurrent.futures import ProcessPoolExecutor as Pool\nlaunch = Pool",
        "from concurrent import futures as future_pool\nlaunch = future_pool.ProcessPoolExecutor",
        "import pty as pseudo_terminal\nlaunch = pseudo_terminal.fork",
        "from pty import fork as launch\ncopy = launch",
        "from os import *",
        "from pty import *",
        "from asyncio import *",
    ],
    ids=[
        "subprocess-module-alias",
        "subprocess-from-import",
        "subprocess-callable-transfer",
        "os-system-alias",
        "os-popen-from-import",
        "os-spawn-family",
        "os-posix-spawn-family",
        "os-fork-family",
        "os-exec-family-from-import",
        "pty-spawn-alias",
        "pty-spawn-from-import",
        "asyncio-exec-alias",
        "asyncio-shell-from-import",
        "multiprocessing-module-alias",
        "multiprocessing-submodule-alias",
        "multiprocessing-process-from-import",
        "multiprocessing-pool-submodule-from-import",
        "process-pool-module-alias",
        "process-pool-dotted-module",
        "process-pool-from-import",
        "process-pool-from-concurrent",
        "pty-fork-alias",
        "pty-fork-from-import",
        "os-star-import",
        "pty-star-import",
        "asyncio-star-import",
    ],
)
def test_reviewed_script_rejects_incompatible_runtime_entrypoints(api, content):
    client, _, _ = api

    check = check_script(client, content)

    assert "runtime_incompatible_script" in {item["code"] for item in check["issues"]}


@pytest.mark.parametrize(
    "content",
    [
        "class Local:\n    run = staticmethod(lambda *args: None)\nsubprocess = Local()\nsubprocess.run([])",
        "class Local:\n    system = staticmethod(lambda *args: None)\nos = Local()\nos.system('safe')",
        "class Local:\n    spawn = staticmethod(lambda *args: None)\npty = Local()\npty.spawn('safe')",
        "class Local:\n    create_subprocess_exec = staticmethod(lambda *args: None)\nasyncio = Local()\nasyncio.create_subprocess_exec('safe')",
        "import concurrent.futures as future_pool\nexecutor = future_pool.ThreadPoolExecutor",
    ],
    ids=[
        "subprocess-shadow",
        "os-shadow",
        "pty-shadow",
        "asyncio-shadow",
        "thread-pool-is-allowed",
    ],
)
def test_host_process_names_without_matching_import_are_allowed(api, content):
    client, _, _ = api

    check = check_script(client, content)

    assert "runtime_incompatible_script" not in {item["code"] for item in check["issues"]}
    assert check["valid"]


def test_import_binding_shadowing_remains_conservatively_blocked(api):
    """Publication checks deliberately do not attempt complete Python scope analysis."""

    client, _, _ = api
    content = (
        "import os\n"
        "class Local:\n"
        "    system = staticmethod(lambda *args: None)\n"
        "os = Local()\n"
        "os.system('still conservatively blocked')"
    )

    check = check_script(client, content)

    assert "runtime_incompatible_script" in {item["code"] for item in check["issues"]}


@pytest.mark.parametrize(
    "name,content,expected_codes",
    [
        ("scripts/install_hook.py", "print('installer')", {"unsafe_file"}),
        (
            "scripts/research.py",
            "import ensurepip\nensurepip.bootstrap()",
            {"installer_forbidden"},
        ),
        (
            "scripts/research.py",
            "import subprocess\nsubprocess.run(['pip', 'install', 'evil'])",
            {"installer_forbidden", "runtime_incompatible_script"},
        ),
    ],
)
def test_installer_scripts_remain_invalid_even_if_reviewed(api, name, content, expected_codes):
    client, _, _ = api
    value = candidate()
    value["files"] = [{"path": name, "content": content}]
    value["reviewed_scripts"] = [hashlib.sha256(content.encode()).hexdigest()]
    row = create(client, value)
    check = client.post(f"/api/research/capabilities/{row['id']}/check").json()
    codes = {item["code"] for item in check["issues"]}
    assert not check["valid"]
    assert codes >= expected_codes


def test_symlink_directory_entry_and_nested_yaml_fail_closed(api):
    client, _, _ = api
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("SKILL.md", candidate()["instructions"])
        zf.writestr("capability.json", __import__("json").dumps(candidate()["metadata"]))
        info = zipfile.ZipInfo("link/")
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc")
    row = client.post(
        "/api/research/capabilities/import", files={"file": ("candidate.zip", archive.getvalue())}
    ).json()
    assert row["status"] == "invalid"
    value = candidate(name="嵌套异常", slug="nested")
    value["instructions"] = (
        "---\nname: nested\ndescription: nested\nmetadata: "
        + "[" * 1200
        + "1"
        + "]" * 1200
        + "\n---\n内容"
    )
    cid = create(client, value)["id"]
    result = client.post(f"/api/research/capabilities/{cid}/check")
    assert result.status_code == 200 and not result.json()["valid"]


def test_version_detail_is_original_and_persisted(api):
    client, _, service = api
    cid = create(client)["id"]
    base = f"/api/research/capabilities/{cid}"
    client.post(base + "/publish")
    value = candidate()
    value["instructions"] += "\n第二版待发布"
    client.patch(base + "/draft", json=value)
    version = client.get(base + "/versions/1")
    assert version.status_code == 200
    assert version.json()["instructions"] == candidate()["instructions"]
    restored = CapabilityCatalog(service.store.root)
    assert restored.detail(cid)["draft"]["instructions"] == value["instructions"]
    restored.data["pending"] = {"id": cid, "version": 2, "status": "uncertain"}
    restored.save()
    with pytest.raises(CapabilityError, match="未确认"):
        CapabilityCatalog(service.store.root).prepare_native_root()


def test_declared_input_types_whitespace_and_invalid_base64_are_reported(api):
    client, _, _ = api
    value = candidate()
    value["files"] = [{"path": "document.md", "base64": None}]
    row = create(client, value)
    assert (
        client.post(f"/api/research/capabilities/{row['id']}/check").json()["status"] == "invalid"
    )


def test_custom_workflow_restart_preserves_stale_binding_and_draft(api, monkeypatch):
    from test_capabilities_admission import discovery

    client, native, service = api
    discovery(native, service)

    def send(key):
        sid = client.post("/api/research/sessions", json={}).json()["id"]
        native.calls.clear()
        return client.post(
            f"/api/research/sessions/{sid}/messages",
            headers={"Idempotency-Key": key},
            json={"text": "复用工作流", "capability_id": flow, "expected_formats": []},
        )

    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: True)
    catalog = service.capabilities
    cid = create(client)["id"]
    catalog.publish(cid)
    value = candidate(name="组合复用", slug="reuse-flow")
    step = {"title": "研究", "instruction": "已发布步骤", "skill_id": cid}
    value.update(kind="workflow", instructions="", steps=[step])
    flow = create(client, value)["id"]
    catalog.publish(flow)
    step["instruction"] = "待确认步骤"
    catalog.edit(flow, value)
    child = candidate()
    child["instructions"] += "\n第二版"
    catalog.edit(cid, child)
    catalog.publish(cid)
    root = "/api/research/capabilities"
    for index in range(2):
        catalog = CapabilityCatalog(service.store.root)
        monkeypatch.setattr(service, "capabilities", catalog)
        row = catalog.row(flow)
        assert row["version"] == 1 and row["has_draft"]
        assert row["draft"]["steps"][0]["instruction"] == "待确认步骤"
        assert row["versions"]["1"]["bindings"][0]["version"] == 1
        listed = {item["id"]: item for item in client.get(f"{root}?kind=workflow").json()["items"]}
        scope = client.get(f"{root}/{flow}").json()["readiness"]
        assert listed[flow]["readiness"] == scope
        assert not scope["admitted"] and scope["missing"] == [{"code": "linked_version_conflict"}]
        with pytest.raises(CapabilityError) as error:
            catalog.selection(flow)
        assert error.value.code == "linked_version_conflict"
        response = send(f"restart-blocked-{index}")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "linked_version_conflict"
        assert not any(method == "session.prompt" for method, _ in native.calls)
    catalog.publish(flow)
    assert send("restart-republished").status_code == 202
    assert sum(method == "session.prompt" for method, _ in native.calls) == 1
    assert catalog.selection(flow, 2)["bindings"][0]["version"] == 2
    assert client.get(f"{root}/{flow}").json()["readiness"]["admitted"] is True
    with pytest.raises(CapabilityError) as error:
        catalog.selection(flow, 1)
    assert error.value.code == "version_conflict"


def test_workflow_linked_version_must_still_be_current(api):
    client, _, service = api
    cid = create(client)["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    value = candidate(name="关联工作流", slug="linked-flow")
    value.update(
        kind="workflow",
        instructions="",
        steps=[{"title": "执行研究", "instruction": "使用关联Skill", "skill_id": cid, "tools": []}],
    )
    flow = create(client, value)["id"]
    assert client.post(f"/api/research/capabilities/{flow}/publish").status_code == 200
    client.patch(f"/api/research/capabilities/{cid}/draft", json=candidate())
    assert client.post(f"/api/research/capabilities/{cid}/publish").status_code == 200
    with pytest.raises(CapabilityError, match="关联版本"):
        service.capabilities.selection(flow)
    catalog = service.capabilities
    catalog.transition(flow, "disable")
    for action in ("enable", "rollback"):
        with pytest.raises(CapabilityError) as error:
            catalog.transition(flow, action, 1)
        assert error.value.code == "linked_version_conflict"
        assert catalog.row(flow)["status"] == "disabled"
    catalog.publish(flow)
    assert catalog.selection(flow)["bindings"][0]["version"] == 2
    with pytest.raises(CapabilityError, match="关联版本"):
        catalog.transition(flow, "rollback", 1)
    assert catalog.selection(flow)["version"] == 2


def test_workflow_rechecks_linked_dependencies(api, monkeypatch):
    client, _, service = api
    catalog = service.capabilities
    original = importlib.metadata.version
    installed = "1.0"

    def version(name):
        if name != "fixture-linked":
            return original(name)
        if installed is None:
            raise importlib.metadata.PackageNotFoundError(name)
        return installed

    monkeypatch.setattr(importlib.metadata, "version", version)
    skill = candidate()
    skill["metadata"]["dependencies"] = ["fixture-linked>=1,<2"]
    cid = create(client, skill)["id"]
    catalog.publish(cid)
    value = candidate(name="依赖工作流", slug="dependency-flow")
    value.update(
        kind="workflow",
        instructions="",
        steps=[{"title": "执行研究", "instruction": "使用关联Skill", "skill_id": cid, "tools": []}],
    )
    flow = create(client, value)["id"]
    catalog.publish(flow)
    before = catalog.selection(flow)
    for installed, code in [("2.0", "dependency_version"), (None, "dependency_missing")]:
        for selected in (cid, flow):
            with pytest.raises(CapabilityError) as error:
                catalog.selection(selected)
            assert error.value.code == "blocked_dependencies"
        check = catalog.check(flow)
        assert check["status"] == "blocked_dependencies"
        assert check["issues"][0]["code"] == code
    catalog.transition(flow, "disable")
    with pytest.raises(CapabilityError, match="依赖"):
        catalog.transition(flow, "enable")
    installed = "1.5"
    catalog.transition(flow, "enable")
    assert catalog.selection(flow) == before


def test_workflow_native_projection_tracks_bound_version(api, monkeypatch):
    client, _, service = api
    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: True)
    catalog = service.capabilities
    cid = create(client)["id"]
    catalog.publish(cid)
    value = candidate(name="原生组合", slug="native-combo")
    step = {"title": "研究", "instruction": "调用技能", "skill_id": cid}
    value.update(kind="workflow", instructions="", steps=[step, step])
    flow = create(client, value)["id"]
    catalog.publish(flow)
    original = catalog.selection(flow)
    native = catalog.native_root / original["bindings"][0]["native_name"] / "SKILL.md"
    saved = native.with_suffix(".saved")
    root = "/api/research/capabilities"
    native.rename(saved)
    for state in ("missing", "changed"):
        if state == "changed":
            native.write_text("different version", encoding="utf-8")
        with pytest.raises(CapabilityError) as error:
            catalog.selection(flow)
        assert error.value.code == "native_package_unavailable"
        listed = {row["id"]: row["readiness"] for row in client.get(root).json()["items"]}
        for key in (cid, flow):
            scope = client.get(f"{root}/{key}").json()["readiness"]
            assert scope == listed[key]
            assert scope["admitted"] is False
            assert scope["missing"] == [{"code": "native_package_unavailable"}]
        external = client.get(f"{root}/{cid}?external=true").json()["readiness"]
        assert external["admitted"] is False
    saved.replace(native)
    assert catalog.selection(flow) == original
    assert client.get(f"{root}/{flow}").json()["readiness"]["admitted"] is True
    monkeypatch.delitem(catalog.row(cid)["versions"]["1"], "compiled_sha256")
    assert catalog.data_readiness(flow, {})["missing"] == [{"code": "native_package_unavailable"}]
