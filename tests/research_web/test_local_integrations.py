"""Truthful local-integration discovery and API contracts."""

import asyncio
import builtins
import copy
import json
import os
import platform
import queue
import signal
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.research_web.client import RuntimeFailure
from app.research_web.local_integrations import (
    DetectionEnvironment,
    LocalIntegrationError,
    LocalIntegrationManager,
    verifiers,
)
from app.research_web.main import create_app
from app.research_web.service import ResearchService


@pytest.fixture(autouse=True)
def isolated_keyring(monkeypatch):
    """Use the in-memory keyring protocol while retaining production failures."""
    import keyring

    values = {}
    monkeypatch.setattr(
        keyring, "get_password", lambda service, account: values.get((service, account))
    )
    monkeypatch.setattr(
        keyring,
        "set_password",
        lambda service, account, value: values.__setitem__((service, account), value),
    )
    monkeypatch.setattr(
        keyring, "delete_password", lambda service, account: values.pop((service, account), None)
    )


from app.research_web.store import Store


def test_office_snapshot_separates_file_prerequisites_and_native_discovery(tmp_path):
    env = environment(tmp_path, modules={"docx", "openpyxl"})
    manager = LocalIntegrationManager(tmp_path / "state", environment=env)
    snapshot = manager.snapshot(persist=False)
    for name in ("word_app", "excel_app", "powerpoint_app"):
        row = item(snapshot, name)
        assert "document_file_available" in row["capabilities"]
        assert row["callable"] is False


def test_office_snapshot_projects_cleanup_and_expired_history_without_authorization(tmp_path):
    from datetime import UTC, datetime

    env = environment(tmp_path)
    (env.application_roots[0] / "Microsoft Word.app").mkdir()
    manager = LocalIntegrationManager(
        tmp_path / "state", environment=env, context_fingerprint=lambda _target: "owned"
    )
    manager.verification_results["word"] = {
        "outcome": "timeout",
        "completed_at": datetime.now(UTC).isoformat(),
        "context_fingerprint": manager._verification_context_fingerprint("word"),
        "diagnostics": {
            "run_id": "a" * 32,
            "artifact_name": "research-workbench-" + "a" * 32 + ".docx",
            "last_completed_step": "saved",
            "function_outcome": "timeout",
            "cleanup_outcome": "unverified",
        },
    }
    current = item(manager.snapshot(persist=False), "word_app")
    assert "清理：未确认" in current["detail"]
    assert "最后阶段：saved" in current["detail"]
    manager.verification_ttl_seconds = 0
    expired = item(manager.snapshot(persist=False), "word_app")
    assert "验证已失效" in expired["detail"]
    assert expired["last_verified_at"] is not None
    assert expired["authorization"] != "待授权"
    assert expired["callable"] is False


@pytest.mark.parametrize(
    "number,outcome,label",
    [
        (-1743, "authorization_required", "自动化权限被系统明确拒绝"),
        (-54, "failed", "文件访问被拒绝"),
        (-61, "failed", "文件访问被拒绝"),
        (-1712, "timeout", None),
    ],
)
def test_office_snapshot_only_labels_observed_permission_error_numbers(
    tmp_path, number, outcome, label
):
    from datetime import UTC, datetime

    env = environment(tmp_path)
    (env.application_roots[0] / "Microsoft Word.app").mkdir()
    manager = LocalIntegrationManager(tmp_path / "state", environment=env)
    manager.verification_results["word"] = {
        "outcome": outcome,
        "completed_at": datetime.now(UTC).isoformat(),
        "context_fingerprint": manager._verification_context_fingerprint("word"),
        "diagnostics": {
            "run_id": "b" * 32,
            "artifact_name": "research-workbench-" + "b" * 32 + ".docx",
            "last_completed_step": "saved",
            "function_outcome": outcome,
            "cleanup_outcome": "unverified",
            "native_error_number": number,
        },
    }
    row = item(manager.snapshot(persist=False), "word_app")
    if label is None:
        assert "拒绝" not in row["detail"]
        assert "等待用户操作" not in row["detail"]
    else:
        assert label in row["detail"]
    assert ("等待用户操作" in row["detail"]) == (outcome == "authorization_required")
    assert row["callable"] is False


class NativeFixture:
    async def rpc(self, method, payload):
        if method == "host.describe":
            return {"version": "fixture", "model": "fixture", "provider": "fixture"}
        if method == "session.list":
            return {"items": []}
        if method == "skill.list":
            return {"skills": []}
        raise RuntimeFailure(f"unexpected method: {method}")

    async def frames(self, _channel):
        yield {"type": "connected"}
        await asyncio.Event().wait()

    async def close(self):
        return None


def environment(
    tmp_path: Path,
    *,
    system: str = "Darwin",
    modules: set[str] | None = None,
    registry_apps: set[str] | None = None,
) -> DetectionEnvironment:
    applications = tmp_path / "Applications"
    addins = tmp_path / "Office Add-Ins"
    applications.mkdir(exist_ok=True)
    addins.mkdir(exist_ok=True)
    return DetectionEnvironment(
        system=system,
        home=tmp_path,
        application_roots=(applications,),
        office_addin_roots=(addins,),
        module_available=lambda name: name in (modules or set()),
        registry_app_exists=lambda name: name in (registry_apps or set()),
        environment_variables={
            "ProgramFiles": str(tmp_path / "Program Files"),
            "ProgramFiles(x86)": str(tmp_path / "Program Files (x86)"),
            "APPDATA": str(tmp_path / "AppData"),
        },
    )


def confirmed_office_result(target):
    run_id = "a" * 32
    suffix = {"excel": ".xlsx", "word": ".docx", "powerpoint": ".pptx"}[target]
    return {
        "outcome": "available",
        "code": None,
        "diagnostics": {
            "run_id": run_id,
            "artifact_name": f"research-workbench-{run_id}{suffix}",
            "last_completed_step": "document_closed",
            "function_outcome": "available",
            "cleanup_outcome": "confirmed",
        },
    }


def test_smoke_cleanup_archives_only_registered_artifact_before_removing_sandbox_copy(
    tmp_path, monkeypatch
):
    documents = tmp_path / "Documents"
    documents.mkdir()
    run = tmp_path / ("b" * 32)
    run.mkdir(mode=0o700)
    name = f"research-workbench-{run.name}.docx"
    artifact = documents / name
    artifact.write_bytes(b"synthetic Office result")
    unrelated = documents / "user.docx"
    unrelated.write_bytes(b"leave alone")
    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    assert verifiers._remove_office_artifact("word", run)
    assert not artifact.exists()
    assert (run / name).read_bytes() == b"synthetic Office result"
    assert unrelated.read_bytes() == b"leave alone"


def item(snapshot: dict, item_id: str) -> dict:
    return next(value for value in snapshot["items"] if value["id"] == item_id)


def assert_safe_shape(value: dict) -> None:
    assert set(value) == {
        "id",
        "category",
        "label",
        "discovery",
        "authorization",
        "verification",
        "callable",
        "status",
        "message",
        "detail",
        "capabilities",
        "actions",
        "last_checked_at",
        "last_verified_at",
    }
    assert value["status"] in {
        "可用",
        "待配置",
        "待授权",
        "待验证",
        "未发现",
        "未登录",
        "受限",
        "异常",
        "不适用",
    }


def test_macos_discovers_apps_and_addin_without_conflating_python_bridges(tmp_path):
    env = environment(tmp_path)
    app_root = env.application_roots[0]
    for name in (
        "Microsoft Excel.app",
        "Microsoft Word.app",
        "Microsoft PowerPoint.app",
        "Wind.app",
        "同花顺.app",
        "Google Chrome.app",
    ):
        (app_root / name).mkdir()
    (env.office_addin_roots[0] / "WindAddin").mkdir()

    snapshot = LocalIntegrationManager(tmp_path / "state", environment=env).snapshot()

    assert snapshot["platform"] == "macos"
    assert snapshot["service"] == {"online": True, "label": "本机服务在线"}
    assert item(snapshot, "excel_app")["discovery"] == "已发现"
    assert item(snapshot, "excel_automation_bridge")["status"] == "待配置"
    assert item(snapshot, "excel_automation_bridge")["discovery"] == "未发现"
    assert item(snapshot, "wind_terminal")["discovery"] == "已发现"
    assert item(snapshot, "wind_excel_addin")["discovery"] == "已发现"
    assert item(snapshot, "wind_excel_addin")["callable"] is False
    assert item(snapshot, "wind_terminal")["authorization"] == "待验证"
    assert item(snapshot, "ifind_terminal")["status"] == "不适用"
    assert item(snapshot, "ifind_terminal")["discovery"] == "不适用"
    assert "普通同花顺客户端不是 iFinD 数据接口证据" in item(snapshot, "ifind_terminal")["detail"]
    assert item(snapshot, "ifind_terminal")["actions"] == [
        {
            "id": "configure",
            "label": "配置 iFinD HTTP API",
            "href": "#/settings/data?connection=ifind",
        }
    ]
    assert "ifind_http_api" not in {value["id"] for value in snapshot["items"]}
    assert "wind_data_api" not in {value["id"] for value in snapshot["items"]}
    assert item(snapshot, "wind_terminal")["actions"] == [
        {"id": "configure", "label": "查看 Wind 数据源", "href": "#/settings/data?connection=wind"}
    ]
    assert item(snapshot, "browser_extension")["status"] == "待配置"
    assert item(snapshot, "folder_sync")["status"] == "待配置"
    assert item(snapshot, "local_mcp")["callable"] is False
    assert {category["id"] for category in snapshot["categories"]} == {
        "local_service",
        "folders",
        "office",
        "browsers",
        "mcp",
    }
    assert all(assert_safe_shape(value) is None for value in snapshot["items"])


def test_windows_known_paths_and_registry_are_injectable_but_never_claim_verified(tmp_path):
    env = environment(
        tmp_path,
        system="Windows",
        modules={"xlwings", "iFinDPy"},
        registry_apps={"EXCEL.EXE", "WFT.exe", "iFinD.exe"},
    )
    snapshot = LocalIntegrationManager(tmp_path / "state", environment=env).snapshot()

    assert snapshot["platform"] == "windows"
    assert item(snapshot, "excel_app")["discovery"] == "已发现"
    assert item(snapshot, "excel_app")["verification"] == "待验证"
    assert item(snapshot, "excel_app")["callable"] is False
    assert item(snapshot, "excel_automation_bridge")["discovery"] == "已发现"
    assert item(snapshot, "excel_automation_bridge")["status"] == "待验证"
    assert item(snapshot, "wind_terminal")["authorization"] == "待验证"
    assert item(snapshot, "ifind_terminal")["discovery"] == "已发现"
    assert item(snapshot, "ifind_terminal")["verification"] == "待验证"
    assert item(snapshot, "ifind_terminal")["callable"] is False

    module_only = environment(tmp_path, system="Windows", modules={"iFinDPy"})
    module_snapshot = LocalIntegrationManager(
        tmp_path / "module-only-state", environment=module_only
    ).snapshot()
    assert item(module_snapshot, "ifind_terminal")["discovery"] == "未发现"


@pytest.mark.skipif(platform.system() != "Windows", reason="requires a native Windows runner")
def test_native_windows_runner_uses_real_host_detection_without_claiming_vendor_access(tmp_path):
    manager = LocalIntegrationManager(
        tmp_path / "native-windows-state", environment=DetectionEnvironment.current()
    )
    try:
        snapshot = manager.snapshot(persist=False)
    finally:
        asyncio.run(manager.close())

    assert snapshot["platform"] == "windows"
    assert snapshot["service"] == {"online": True, "label": "本机服务在线"}
    assert item(snapshot, "research_web_service")["callable"] is True
    assert item(snapshot, "wind_terminal")["callable"] is False
    assert item(snapshot, "ifind_terminal")["callable"] is False
    assert all(assert_safe_shape(value) is None for value in snapshot["items"])
    assert str(Path.home()) not in json.dumps(snapshot, ensure_ascii=False)
    assert manager.environment.registry_app_exists("rwb-ci-definitely-missing.exe") is False


def test_windows_conditional_workflow_retains_native_contracts_and_loopback_probe():
    workflow = (
        Path(__file__).resolve().parents[2] / ".github/workflows/research-web-windows-verify.yml"
    ).read_text(encoding="utf-8")

    trigger_block = workflow.split("permissions:", maxsplit=1)[0]

    assert "  workflow_dispatch:" in trigger_block
    assert "  pull_request:" not in trigger_block
    assert "  push:" not in trigger_block
    assert "expected_sha:" in trigger_block
    assert "required: true" in trigger_block
    assert "runs-on: windows-2022" in workflow
    assert 'python-version: "3.12"' in workflow
    assert 'node-version: "24.19.0"' in workflow
    assert '- "app/research_web/**"' not in workflow
    assert "tests/research_web/test_local_integrations.py" in workflow
    assert "tests/research_web/test_runtime_auth.py" in workflow
    assert "tests/research_web/test_setup_web.py" in workflow
    assert "setup-web.cmd --no-start" in workflow
    assert "rwb.cmd web start --no-open" in workflow
    assert "rwb.cmd web doctor --json > doctor.json" in workflow
    assert "rwb.cmd web stop" in workflow
    assert "GITHUB_SHA" in workflow
    assert "EXPECTED_SHA" in workflow
    assert "test_windows_runtime_auth_does_not_apply_posix_group_mode_bits" in workflow
    assert "test_windows_runtime_auth_reader_does_not_apply_posix_group_mode_bits" in workflow
    assert "tests/research_web/test_api.py" not in workflow
    assert "tests/research_web/test_connection_center.py" not in workflow
    assert "tests/javascript/research_web_local_integrations_ui.test.mjs" in workflow
    assert "app.research_web.main:app" in workflow
    assert "RESEARCH_RUNTIME_AUTH" in workflow
    assert "dsh-auth-ci-placeholder" in workflow
    assert "os.chmod(os.environ['RESEARCH_RUNTIME_AUTH'], 0o600)" in workflow
    assert "http://127.0.0.1:8088/api/research/local-integrations" in workflow
    assert "local-integrations/probes" in workflow
    assert "snapshot.platform -ne 'windows'" in workflow
    assert "snapshot.service.online -ne $true" in workflow
    assert "probeResult.status -ne 'completed'" in workflow
    assert "actions/upload-artifact@v4" in workflow
    assert "wind_callable" in workflow
    assert "ifind_callable" in workflow


def test_builtin_capability_bootstrap_preserves_utf8_chinese(tmp_path):
    from app.research_web.capabilities.catalog import CapabilityCatalog

    catalog = CapabilityCatalog(tmp_path)

    instructions = catalog.data["items"]["company-research"]["draft"]["instructions"]
    assert "公司" in instructions


def test_unknown_platform_is_honest_and_never_returns_machine_paths(tmp_path):
    env = environment(tmp_path, system="Haiku")
    snapshot = LocalIntegrationManager(tmp_path / "state", environment=env).snapshot()

    assert snapshot["platform"] == "other"
    assert item(snapshot, "excel_app")["status"] == "不适用"
    assert str(tmp_path) not in str(snapshot)
    assert snapshot["summary"]["available"] == 1
    not_applicable = sum(value["status"] == "不适用" for value in snapshot["items"])
    assert snapshot["summary"]["needs_attention"] == len(snapshot["items"]) - 1 - not_applicable


def test_probe_is_idempotent_and_failure_is_sanitized(tmp_path):
    calls = 0

    def broken_detector():
        nonlocal calls
        calls += 1
        raise OSError("secret path and vendor details")

    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=environment(tmp_path),
        detector=broken_detector,
    )

    async def run():
        first = manager.start_probe("stable-key")
        second = manager.start_probe("stable-key")
        assert first["id"] == second["id"]
        await manager.probe_tasks[first["id"]]
        return manager.probe(first["id"])

    result = asyncio.run(run())
    assert calls == 1
    assert result["status"] == "failed"
    assert result["error"] == {
        "code": "probe_failed",
        "message": "本机能力检测失败，请查看本地日志",
    }
    assert "secret" not in str(result)


def test_snapshot_rejects_extra_fields_and_probe_has_a_server_deadline(tmp_path):
    base_environment = environment(tmp_path)
    valid = LocalIntegrationManager(
        tmp_path / "valid-state", environment=base_environment
    ).snapshot()
    extra = copy.deepcopy(valid)
    extra["unexpected_secret"] = str(tmp_path / "private-token")
    unsafe = LocalIntegrationManager(
        tmp_path / "unsafe-state", environment=base_environment, detector=lambda: extra
    )
    try:
        unsafe.snapshot()
    except LocalIntegrationError as exc:  # The public exception must not echo injected content.
        assert "private-token" not in str(exc)
    else:
        raise AssertionError("unsafe projection was accepted")
    assert not unsafe.state_path.exists()

    secret_environment = environment(tmp_path)
    secret_environment = DetectionEnvironment(
        **{
            **secret_environment.__dict__,
            "environment_variables": {
                **secret_environment.environment_variables,
                "VENDOR_API_TOKEN": "super-secret-token-value",
            },
        }
    )
    leaked = copy.deepcopy(valid)
    leaked["items"][0]["detail"] = "super-secret-token-value"
    secret_projection = LocalIntegrationManager(
        tmp_path / "secret-state", environment=secret_environment, detector=lambda: leaked
    )
    try:
        secret_projection.snapshot()
    except LocalIntegrationError as exc:
        assert "super-secret-token-value" not in str(exc)
    else:
        raise AssertionError("secret in an allowed text field was accepted")

    def slow_detector():
        time.sleep(0.03)
        return valid

    manager = LocalIntegrationManager(
        tmp_path / "timeout-state",
        environment=environment(tmp_path),
        detector=slow_detector,
        probe_timeout_seconds=0.01,
    )

    async def run():
        started = manager.start_probe("timeout-key")
        await manager.probe_tasks[started["id"]]
        result = manager.probe(started["id"])
        for _ in range(20):
            if manager._active_detection is None:
                break
            await asyncio.sleep(0.005)
        await manager.close()
        return result

    result = asyncio.run(run())
    assert result["status"] == "failed"
    assert result["error"] == {
        "code": "probe_timed_out",
        "message": "本机能力检测超时，请稍后重试",
    }
    assert manager._latest is None
    assert not manager.state_path.exists()
    assert manager._active_detection is None


def test_probe_rejects_parallel_work_and_reuses_the_same_idempotency_key(tmp_path):
    manager = None

    def slow_detector():
        time.sleep(0.03)
        return manager._detect()

    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=environment(tmp_path),
        detector=slow_detector,
        probe_timeout_seconds=1,
    )

    async def run():
        first = manager.start_probe("same-key")
        assert manager.start_probe("same-key")["id"] == first["id"]
        try:
            manager.start_probe("different-key")
        except LocalIntegrationError as exc:
            assert exc.code == "local_probe_busy"
            assert exc.status == 409
        else:
            raise AssertionError("parallel probe was accepted")
        await manager.probe_tasks[first["id"]]
        await manager.close()

    asyncio.run(run())
    assert len(manager.probes) == 1


def test_local_integration_api_requires_idempotency_and_service_close_cleans_tasks(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path / "store"))
    service.local_integrations = LocalIntegrationManager(
        tmp_path / "local-state", environment=environment(tmp_path)
    )

    with TestClient(create_app(service)) as client:
        snapshot = client.get("/api/research/local-integrations")
        assert snapshot.status_code == 200
        assert item(snapshot.json(), "research_web_service")["callable"] is True

        assert client.post("/api/research/local-integrations/probes").status_code == 422
        headers = {"Idempotency-Key": "local-probe-0001"}
        first = client.post("/api/research/local-integrations/probes", headers=headers)
        second = client.post("/api/research/local-integrations/probes", headers=headers)
        assert first.status_code == 202
        assert first.json()["id"] == second.json()["id"]
        probe_id = first.json()["id"]
        for _ in range(20):
            current = client.get(f"/api/research/local-integrations/probes/{probe_id}")
            if current.json()["status"] not in {"queued", "checking"}:
                break
        assert current.status_code == 200
        assert current.json()["status"] == "completed"
        assert client.get("/api/research/local-integrations/probes/not-a-probe").status_code == 404

    assert service.local_integrations.probe_tasks == {}


def test_verification_is_idempotent_and_success_updates_only_target_items(tmp_path):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    calls = []

    def verifier(target):
        calls.append(target)
        return confirmed_office_result(target)

    manager = LocalIntegrationManager(tmp_path / "state", environment=env, verifier=verifier)

    async def run():
        first = manager.start_verification("excel", "verification-key")
        second = manager.start_verification("excel", "verification-key")
        assert second["id"] == first["id"]
        await manager.verification_tasks[first["id"]]
        return manager.verification(first["id"]), manager.snapshot(persist=False)

    result, snapshot = asyncio.run(run())
    assert calls == ["excel"]
    assert result["status"] == "completed"
    assert result["target"] == "excel"
    assert result["outcome"] == "available"
    assert item(snapshot, "excel_app")["status"] == "可用"
    assert item(snapshot, "excel_automation_bridge")["status"] == "可用"
    assert item(snapshot, "word_app")["callable"] is False
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)

    restored = LocalIntegrationManager(tmp_path / "state", environment=env)
    restored_snapshot = restored.snapshot(persist=False)
    assert item(restored_snapshot, "excel_app")["status"] == "可用"
    assert item(restored_snapshot, "excel_app")["last_verified_at"] == result["completed_at"]
    assert item(restored_snapshot, "word_app")["last_verified_at"] is None


def test_verification_evidence_expires_or_changes_context(tmp_path):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    context = {"value": "office-v1"}
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        verifier=confirmed_office_result,
        context_fingerprint=lambda _target: context["value"],
    )

    async def run():
        started = manager.start_verification("excel", "verification-context")
        await manager.verification_tasks[started["id"]]

    asyncio.run(run())
    assert item(manager.snapshot(persist=False), "excel_app")["callable"] is True
    context["value"] = "office-v2"
    assert item(manager.snapshot(persist=False), "excel_app")["callable"] is False

    expired = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda _target: "office-v1",
        verification_ttl_seconds=0,
    )
    assert item(expired.snapshot(persist=False), "excel_app")["callable"] is False


def test_verification_rejects_future_timestamp_and_stale_wind_session(tmp_path):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda target: target,
        wind_session_ready=lambda: False,
    )
    checked_at = manager.snapshot(persist=False)["last_checked_at"]
    manager.verification_results = {
        "excel": {
            "outcome": "available",
            "completed_at": "2999-01-01T00:00:00Z",
            "context_fingerprint": manager._verification_context_fingerprint("excel"),
            "diagnostics": confirmed_office_result("excel")["diagnostics"],
        },
        "wind_excel": {
            "outcome": "available",
            "completed_at": checked_at,
            "context_fingerprint": manager._verification_context_fingerprint("wind_excel"),
        },
    }
    snapshot = manager.snapshot(persist=False)
    assert item(snapshot, "excel_app")["callable"] is False
    assert item(snapshot, "wind_terminal")["callable"] is False


def test_wind_vendor_session_error_does_not_fail_snapshot(tmp_path, monkeypatch):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    (env.office_addin_roots[0] / "WindAddin.xlam").write_bytes(b"addin")

    class BrokenWindSession:
        @staticmethod
        def isconnected():
            raise RuntimeError("vendor session failed with private details")

    monkeypatch.setitem(sys.modules, "WindPy", SimpleNamespace(w=BrokenWindSession()))
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda target: target,
    )
    checked_at = manager.snapshot(persist=False)["last_checked_at"]
    manager.verification_results = {
        "excel": {
            "outcome": "available",
            "completed_at": checked_at,
            "context_fingerprint": manager._verification_context_fingerprint("excel"),
            "diagnostics": confirmed_office_result("excel")["diagnostics"],
        },
        "wind_excel": {
            "outcome": "available",
            "completed_at": checked_at,
            "context_fingerprint": manager._verification_context_fingerprint("wind_excel"),
        },
    }

    snapshot = manager.snapshot(persist=False)

    assert item(snapshot, "excel_app")["callable"] is True
    assert item(snapshot, "wind_terminal")["discovery"] == "已发现"
    assert item(snapshot, "wind_terminal")["callable"] is False


def test_wind_vendor_import_error_does_not_fail_snapshot(tmp_path, monkeypatch):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    (env.office_addin_roots[0] / "WindAddin.xlam").write_bytes(b"addin")
    original_import = builtins.__import__

    def fail_wind_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "WindPy":
            raise RuntimeError("vendor import failed with private details")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fail_wind_import)
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda target: target,
    )
    checked_at = manager.snapshot(persist=False)["last_checked_at"]
    manager.verification_results = {
        "wind_excel": {
            "outcome": "available",
            "completed_at": checked_at,
            "context_fingerprint": manager._verification_context_fingerprint("wind_excel"),
        }
    }

    snapshot = manager.snapshot(persist=False)

    assert item(snapshot, "wind_terminal")["discovery"] == "已发现"
    assert item(snapshot, "wind_terminal")["callable"] is False


def test_wind_excel_verification_does_not_require_windpy(tmp_path, monkeypatch):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    (env.office_addin_roots[0] / "WindAddin.xlam").write_bytes(b"addin")
    original_import = builtins.__import__

    def omit_windpy(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "WindPy":
            raise ModuleNotFoundError("No module named 'WindPy'", name="WindPy")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", omit_windpy)
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda target: target,
    )
    checked_at = manager.snapshot(persist=False)["last_checked_at"]
    manager.verification_results = {
        "wind_excel": {
            "outcome": "available",
            "completed_at": checked_at,
            "context_fingerprint": manager._verification_context_fingerprint("wind_excel"),
        }
    }

    snapshot = manager.snapshot(persist=False)

    assert item(snapshot, "wind_terminal")["callable"] is True
    assert item(snapshot, "wind_excel_addin")["callable"] is True
    assert item(snapshot, "wind_excel_addin")["message"] == (
        "Wind 登录会话与 Excel 插件公式调用已通过。"
    )
    assert "具体报告工作流" in item(snapshot, "wind_excel_addin")["detail"]


def test_windpy_internal_dependency_error_invalidates_wind_evidence(tmp_path, monkeypatch):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    (env.office_addin_roots[0] / "WindAddin.xlam").write_bytes(b"addin")
    original_import = builtins.__import__

    def fail_windpy_dependency(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "WindPy":
            raise ModuleNotFoundError(
                "No module named 'vendor_dependency'", name="vendor_dependency"
            )
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fail_windpy_dependency)
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda target: target,
    )
    checked_at = manager.snapshot(persist=False)["last_checked_at"]
    manager.verification_results = {
        "wind_excel": {
            "outcome": "available",
            "completed_at": checked_at,
            "context_fingerprint": manager._verification_context_fingerprint("wind_excel"),
        }
    }

    snapshot = manager.snapshot(persist=False)

    assert item(snapshot, "wind_terminal")["callable"] is False
    assert item(snapshot, "wind_excel_addin")["callable"] is False


def test_verification_persistence_failure_does_not_publish_callable(tmp_path, monkeypatch):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        verifier=confirmed_office_result,
        context_fingerprint=lambda _target: "office-v1",
    )
    monkeypatch.setattr(
        manager,
        "_persist",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("disk failed")),
    )

    async def run():
        started = manager.start_verification("excel", "verification-persist-failure")
        await manager.verification_tasks[started["id"]]
        return manager.verification(started["id"])

    result = asyncio.run(run())
    assert result["status"] == "failed"
    assert manager.verification_results == {}
    assert item(manager.snapshot(persist=False), "excel_app")["callable"] is False


def test_probe_publish_cannot_overwrite_newer_verification_evidence(tmp_path, monkeypatch):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        verifier=confirmed_office_result,
        context_fingerprint=lambda _target: "office-v1",
    )
    stale_persist_entered = threading.Event()
    release_stale_persist = threading.Event()
    persisted = []

    def controlled_persist(snapshot, **_kwargs):
        if not item(snapshot, "excel_app")["callable"] and not stale_persist_entered.is_set():
            stale_persist_entered.set()
            assert release_stale_persist.wait(2)
        persisted.append(copy.deepcopy(snapshot))

    monkeypatch.setattr(manager, "_persist", controlled_persist)

    async def run():
        stale_reader = asyncio.create_task(asyncio.to_thread(manager.snapshot))
        assert await asyncio.to_thread(stale_persist_entered.wait, 1)
        started = manager.start_verification("excel", "verification-order")
        verification_task = manager.verification_tasks[started["id"]]
        await asyncio.sleep(0.02)
        release_stale_persist.set()
        await stale_reader
        await verification_task

    asyncio.run(run())
    assert item(manager._latest, "excel_app")["callable"] is True
    assert item(persisted[-1], "excel_app")["callable"] is True


def test_wind_context_fingerprint_tracks_actual_matching_addin(tmp_path):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    addin = env.office_addin_roots[0] / "WindAddin-custom.xlam"
    addin.write_bytes(b"version-one")
    manager = LocalIntegrationManager(tmp_path / "state", environment=env)

    before = manager._verification_context_fingerprint("wind_excel")
    addin.write_bytes(b"version-two")
    after = manager._verification_context_fingerprint("wind_excel")

    assert before != after


def test_wind_context_fingerprint_tracks_matching_addin_directory_contents(tmp_path):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    addin = env.office_addin_roots[0] / "WindAddin.bundle"
    addin.mkdir()
    payload = addin / "Contents" / "plugin.bin"
    payload.parent.mkdir()
    payload.write_bytes(b"version-one")
    manager = LocalIntegrationManager(tmp_path / "state", environment=env)

    before = manager._verification_context_fingerprint("wind_excel")
    payload.write_bytes(b"version-two")
    after = manager._verification_context_fingerprint("wind_excel")

    assert before != after


@pytest.mark.parametrize(
    ("outcome", "status", "authorization", "verification"),
    [
        ("authorization_required", "待授权", "待授权", "待验证"),
        ("login_required", "未登录", "未登录", "待验证"),
        ("timeout", "异常", "待验证", "异常"),
        ("formula_error", "待验证", "待验证", "未通过"),
        ("failed", "异常", "待验证", "异常"),
    ],
)
def test_verification_failure_outcomes_are_safely_mapped(
    tmp_path, outcome, status, authorization, verification
):
    env = environment(tmp_path)
    (env.application_roots[0] / "Microsoft Word.app").mkdir()
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        verifier=lambda target: {
            "outcome": outcome,
            "code": "vendor-private-detail",
            "unsafe": str(tmp_path / "secret"),
        },
    )

    async def run():
        started = manager.start_verification("word", f"key-{outcome}")
        await manager.verification_tasks[started["id"]]
        return manager.verification(started["id"]), manager.snapshot(persist=False)

    result, snapshot = asyncio.run(run())
    word = item(snapshot, "word_app")
    assert word["status"] == status
    assert word["authorization"] == authorization
    assert word["verification"] == verification
    assert word["callable"] is False
    assert "vendor-private-detail" not in json.dumps(result, ensure_ascii=False)
    assert str(tmp_path) not in json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize(
    "invalid_field",
    [None, "artifact_name", "last_completed_step", "function_outcome", "cleanup_outcome"],
)
def test_office_verification_preserves_safe_run_and_cleanup_diagnostics(tmp_path, invalid_field):
    env = environment(tmp_path)
    (env.application_roots[0] / "Microsoft Word.app").mkdir()
    diagnostics = {
        "run_id": "a" * 32,
        "artifact_name": f"research-workbench-{'a' * 32}.docx",
        "last_completed_step": "saved",
        "function_outcome": "timeout",
        "cleanup_outcome": "unverified",
        "private_path": str(tmp_path / "private-user-document"),
    }
    if invalid_field:
        diagnostics[invalid_field] = []
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        verifier=lambda _target: {"outcome": "timeout", "diagnostics": diagnostics},
    )

    async def run():
        started = manager.start_verification("word", "diagnostics-test")
        await manager.verification_tasks[started["id"]]
        return manager.verification(started["id"])

    result = asyncio.run(run())
    if invalid_field:
        assert result["outcome"] == "timeout"
        assert "diagnostics" not in result
        restored = LocalIntegrationManager(tmp_path / "state", environment=env)
        assert restored.verification_results["word"]["outcome"] == "timeout"
        return
    assert result["diagnostics"]["run_id"] == "a" * 32
    assert result["diagnostics"]["verification_id"] == result["id"]
    assert result["diagnostics"]["cleanup_outcome"] == "unverified"
    assert str(tmp_path) not in json.dumps(result)
    restored = LocalIntegrationManager(tmp_path / "state", environment=env)
    assert restored.verification_results["word"]["diagnostics"] == result["diagnostics"]
    assert restored.verification(result["id"])["status"] == "completed"
    assert item(restored.snapshot(persist=False), "word_app")["callable"] is False


def test_office_interrupted_run_registration_survives_restart_without_reexecution(tmp_path):
    env = environment(tmp_path)
    manager = LocalIntegrationManager(tmp_path / "state", environment=env)
    snapshot = manager.snapshot()
    run_id = "a" * 32
    verification_id = "aaaaaaaa-aaaa-4aaa-aaaa-aaaaaaaaaaaa"
    manager.verifications[verification_id] = {
        "id": verification_id,
        "target": "word",
        "status": "checking",
        "created_at": "2026-10-07T00:00:00Z",
        "completed_at": None,
        "diagnostics": {
            "run_id": run_id,
            "artifact_name": f"research-workbench-{run_id}.docx",
            "last_completed_step": "saved",
            "function_outcome": "not_run",
            "cleanup_outcome": "unverified",
            "verification_id": verification_id,
        },
    }
    manager._persist(snapshot)
    restored = LocalIntegrationManager(tmp_path / "state", environment=env)
    result = restored.verification(verification_id)
    assert result["status"] == "interrupted"
    assert result["diagnostics"]["run_id"] == run_id
    assert not restored.verification_tasks
    restored.snapshot()
    persisted = json.loads(restored.state_path.read_text(encoding="utf-8"))
    assert (
        persisted["verification_runs"][verification_id]["diagnostics"]["artifact_name"]
        == f"research-workbench-{run_id}.docx"
    )


def test_verification_api_rejects_unknown_targets_and_requires_idempotency(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path / "store"))
    service.local_integrations = LocalIntegrationManager(
        tmp_path / "local-state",
        environment=environment(tmp_path),
        verifier=confirmed_office_result,
    )

    with TestClient(create_app(service)) as client:
        endpoint = "/api/research/local-integrations/verifications"
        assert client.post(endpoint, json={"target": "excel"}).status_code == 422
        assert (
            client.post(
                endpoint,
                json={"target": "arbitrary/path"},
                headers={"Idempotency-Key": "verification-bad"},
            ).status_code
            == 422
        )
        accepted = client.post(
            endpoint,
            json={"target": "excel"},
            headers={"Idempotency-Key": "verification-excel"},
        )
        assert accepted.status_code == 202
        verification_id = accepted.json()["id"]
        for _ in range(20):
            current = client.get(
                f"/api/research/local-integrations/verifications/{verification_id}"
            )
            if current.json()["status"] not in {"queued", "checking"}:
                break
        assert current.json()["status"] == "completed"
        assert current.json()["outcome"] == "available"
        assert (
            client.get("/api/research/local-integrations/verifications/not-found").status_code
            == 404
        )


def test_macos_excel_verifier_uses_sandbox_file_and_owned_app(tmp_path, monkeypatch):
    from app.research_web.report_workflows.workbook import XlwingsExcelProvider

    documents = tmp_path / "Documents"
    documents.mkdir()
    run_root = tmp_path / ("a" * 32)
    run_root.mkdir()
    values = {"A3": 42}
    events = []

    class Range:
        def __init__(self, reference):
            self.reference = reference
            self.formula = None

        @property
        def value(self):
            return values.get(self.reference)

        @value.setter
        def value(self, value):
            values[self.reference] = value

    class Book:
        sheets = [SimpleNamespace(range=lambda reference: Range(reference))]  # noqa: RUF012

        def save(self):
            return None

        def close(self):
            return None

    class Books:
        def __init__(self):
            self.paths = []

        def open(self, path, **_kwargs):
            self.paths.append(Path(path))
            assert self.paths[-1].is_file()
            return Book()

    class App:
        def __init__(self):
            self.books = Books()
            self.api = SimpleNamespace(calculate_full_rebuild=lambda: None)
            self.quit_called = False

        def quit(self):
            self.quit_called = True

    app = App()

    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    monkeypatch.setattr(
        XlwingsExcelProvider,
        "_activate_macos_appscript_compat",
        staticmethod(lambda: events.append("appscript-compat")),
    )
    monkeypatch.setitem(sys.modules, "xlwings", SimpleNamespace(App=lambda **_kwargs: app))

    result = verifiers._verify_excel_macos(run_root)

    assert result["outcome"] == "available"
    assert result["code"] is None
    assert result["diagnostics"]["last_completed_step"] == "document_closed"
    assert result["diagnostics"]["function_outcome"] == "available"
    assert result["diagnostics"]["cleanup_outcome"] == "confirmed"
    assert events == ["appscript-compat"]
    assert app.quit_called is True
    assert len(app.books.paths) == 2
    artifact = app.books.paths[0]
    assert artifact.parent == documents
    assert artifact.name == f"research-workbench-{'a' * 32}.xlsx"
    assert not artifact.exists()


def test_macos_wind_verifier_uses_isolated_wind_client(tmp_path, monkeypatch):
    from app.research_web.report_workflows import workbook as workbook_module

    run_root = tmp_path / ("f" * 32)
    run_root.mkdir()
    reported = []
    events = []

    class FakeWindClient:
        def __init__(self, *, visible, timeout, isolated_workbook, isolated_app=False):
            events.append(("init", visible, timeout, isolated_workbook, isolated_app))
            self._app = SimpleNamespace(pid=54321)
            self._owns_app = False

        def __enter__(self):
            events.append("connect")
            return self

        def heartbeat(self):
            events.append("heartbeat")
            return True

        def __exit__(self, *_args):
            events.append("close")

    monkeypatch.setattr(
        workbook_module.XlwingsExcelProvider,
        "_activate_macos_appscript_compat",
        staticmethod(lambda: events.append("appscript-compat")),
    )
    monkeypatch.setattr(
        workbook_module,
        "_capture_excel_process_identity",
        lambda _pid: {"pid": 54321, "token": "a" * 64},
    )
    monkeypatch.setattr(
        verifiers,
        "_launch_macos_excel",
        lambda: events.append("launch-excel"),
        raising=False,
    )
    monkeypatch.setattr(
        "app.research_web.datahub.wind_client.client.WindExcelClient", FakeWindClient
    )

    result = verifiers._verify_wind_formula(run_root, reported.append)

    assert result == {"outcome": "available", "code": None}
    assert reported == []
    assert events == [
        "appscript-compat",
        ("init", False, 10.0, True, True),
        "connect",
        "heartbeat",
        "close",
    ]


def test_macos_wind_verifier_maps_security_dialog_to_authorization_required(tmp_path, monkeypatch):
    from app.research_web.report_workflows import workbook as workbook_module

    class FakeWindClient:
        _owns_app = False
        _app = SimpleNamespace(pid=54321)

        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def heartbeat(self):
            raise RuntimeError("vendor-private-error")

        def __exit__(self, *_args):
            pass

    monkeypatch.setattr(
        workbook_module.XlwingsExcelProvider,
        "_activate_macos_appscript_compat",
        staticmethod(lambda: None),
    )
    monkeypatch.setattr(verifiers, "_launch_macos_excel", lambda: None)
    monkeypatch.setattr(verifiers, "_wind_security_verification_required", lambda: True)
    monkeypatch.setattr(
        "app.research_web.datahub.wind_client.client.WindExcelClient", FakeWindClient
    )

    result = verifiers._verify_wind_formula(tmp_path)

    assert result == {
        "outcome": "authorization_required",
        "code": "wind_security_verification_required",
    }


def test_wind_security_dialog_has_specific_user_message(tmp_path):
    env = environment(tmp_path, modules={"xlwings"})
    (env.application_roots[0] / "Microsoft Excel.app").mkdir()
    (env.application_roots[0] / "Wind.app").mkdir()
    (env.office_addin_roots[0] / "WindAddin.xlam").write_bytes(b"addin")
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda target: target,
    )
    checked_at = manager.snapshot(persist=False)["last_checked_at"]
    manager.verification_results = {
        "wind_excel": {
            "outcome": "authorization_required",
            "completed_at": checked_at,
            "context_fingerprint": manager._verification_context_fingerprint("wind_excel"),
        }
    }

    snapshot = manager.snapshot(persist=False)
    wind = item(snapshot, "wind_excel_addin")

    assert wind["status"] == "待授权"
    assert wind["message"] == "请在 Excel 的 Wind 安全验证窗口完成手机扫码授权。"


def test_macos_excel_cleanup_failure_is_not_available(tmp_path, monkeypatch):
    documents = tmp_path / "Documents"
    documents.mkdir()
    run_root = tmp_path / ("d" * 32)
    run_root.mkdir()
    artifact = documents / f"research-workbench-{'d' * 32}.xlsx"

    class Range:
        value = 42
        formula = None

    class Book:
        sheets = [SimpleNamespace(range=lambda _reference: Range())]  # noqa: RUF012

        def save(self):
            return None

        def close(self):
            return None

    class App:
        books = SimpleNamespace(open=lambda *_args, **_kwargs: Book())
        api = SimpleNamespace(calculate_full_rebuild=lambda: None)

        def quit(self):
            return None

    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    monkeypatch.setitem(sys.modules, "xlwings", SimpleNamespace(App=lambda **_kwargs: App()))
    monkeypatch.setattr(verifiers, "_remove_office_artifact", lambda *_args: False)

    result = verifiers._verify_excel_macos(run_root)

    assert result["outcome"] == "failed"
    assert result["code"] == "cleanup_failed"
    assert result["diagnostics"]["function_outcome"] == "available"
    assert result["diagnostics"]["cleanup_outcome"] == "failed"
    artifact.unlink()


@pytest.mark.parametrize(
    ("target", "verifier", "suffix"),
    [
        ("word", verifiers._verify_word, ".docx"),
        ("powerpoint", verifiers._verify_powerpoint, ".pptx"),
    ],
)
def test_macos_document_verifiers_use_office_sandbox(
    tmp_path, monkeypatch, target, verifier, suffix
):
    documents = tmp_path / "Documents"
    documents.mkdir()
    run_root = tmp_path / ("e" * 32)
    run_root.mkdir()
    observed = {}

    def run_script(_script, *arguments):
        observed["artifact"] = Path(arguments[0])
        observed["target_name"] = arguments[1]
        observed["script"] = _script
        observed["artifact"].write_bytes(b"office")
        Path(arguments[2]).write_text("document_closed")
        return {"outcome": "available", "code": None}

    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    monkeypatch.setattr(verifiers, "_run_osascript", run_script)
    if target == "powerpoint":
        original_import = builtins.__import__

        def reject_undeclared_pptx(name, *args, **kwargs):
            if name == "pptx" or name.startswith("pptx."):
                raise AssertionError("PowerPoint verification must not require python-pptx")
            return original_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", reject_undeclared_pptx)

    result = verifier(run_root)
    assert result["outcome"] == "available"
    assert result["code"] is None
    assert result["diagnostics"]["cleanup_outcome"] == "confirmed"
    artifact = observed["artifact"]
    assert artifact.parent == documents
    assert artifact.name == f"research-workbench-{'e' * 32}{suffix}"
    assert observed["target_name"] == artifact.name
    assert "active document" not in observed["script"]
    assert "active presentation" not in observed["script"]
    if target == "word":
        assert "make new document" in observed["script"]
        assert 'my recordStep("saved"' in observed["script"]
        saved = observed["script"].index("save as smokeDocument")
        rebound = observed["script"].index("set smokeDocument to document targetName", saved)
        assert rebound < observed["script"].index("close smokeDocument", saved)
    if target == "powerpoint":
        script = observed["script"]
        assert (
            script.index("save smokePresentation in targetFile")
            < script.index("set smokePresentation to presentation targetName")
            < script.index("close smokePresentation")
        )
    assert not artifact.exists()


def test_windows_excel_verifier_uses_app_api_full_rebuild_and_reopens_saved_value(
    tmp_path, monkeypatch
):
    events = []

    class Range:
        value = None
        formula = None

    class Sheet:
        def __init__(self):
            self.values = {"A3": 42}

        def range(self, reference):
            value = Range()
            value.value = self.values.get(reference)
            return value

    class Book:
        sheets = [Sheet()]  # noqa: RUF012

        def save(self, path):
            Path(path).write_bytes(b"xlsx")

        def close(self):
            events.append("book-close")

    class Books:
        active = Book()

        def open(self, *_args, **_kwargs):
            events.append("reopen")
            return Book()

    class API:
        def calculate_full_rebuild(self):
            events.append("mac-full-rebuild")

        def CalculateFullRebuild(self):
            events.append("windows-full-rebuild")

    class App:
        books = Books()
        api = API()

        def calculate_full_rebuild(self):
            raise AssertionError("xlwings wrapper method must not be used")

        def CalculateFullRebuild(self):
            raise AssertionError("xlwings wrapper method must not be used")

        def calculate(self):
            raise AssertionError("full rebuild must be preferred")

        def quit(self):
            events.append("quit")

    monkeypatch.setitem(sys.modules, "xlwings", SimpleNamespace(App=lambda **_kwargs: App()))
    monkeypatch.setattr(verifiers.sys, "platform", "win32")

    assert verifiers._verify_excel(tmp_path)["outcome"] == "available"
    assert "windows-full-rebuild" in events
    assert "reopen" in events
    assert "quit" in events


def test_excel_verifier_does_not_accept_wrapper_only_full_rebuild(tmp_path, monkeypatch):
    class Range:
        value = None
        formula = None

    class Sheet:
        def range(self, _reference):
            return Range()

    class Book:
        sheets = [Sheet()]  # noqa: RUF012

        def close(self):
            return None

    class App:
        books = SimpleNamespace(active=Book())
        api = object()

        def calculate_full_rebuild(self):
            raise AssertionError("wrapper method must never satisfy the native API contract")

        def quit(self):
            return None

    monkeypatch.setitem(sys.modules, "xlwings", SimpleNamespace(App=lambda **_kwargs: App()))
    monkeypatch.setattr(verifiers.sys, "platform", "win32")

    assert verifiers._verify_excel(tmp_path) == {
        "outcome": "formula_error",
        "code": "excel_full_rebuild_unavailable",
    }


@pytest.mark.parametrize("mutate_source", [False, True])
def test_wind_verifier_runs_bounded_smoke_then_full_and_guards_published_source(
    tmp_path, monkeypatch, mutate_source
):
    from app.research_web.report_workflows import catalog as catalog_module
    from app.research_web.report_workflows import workbook as workbook_module
    from app.research_web.report_workflows.models import (
        RefreshStatus,
        WorkbookFormulaProvider,
    )

    # At this magnitude, IEEE-754 rounds ``now + 180`` to a 192-second delta.
    # The verifier must still pass at most the declared 170-second phase budget.
    monkeypatch.setattr(verifiers.time, "monotonic", lambda: 1.5e17)

    source = tmp_path / "published" / "workbooks" / "wind.xlsx"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"immutable-published-workbook")
    original = source.read_bytes()
    calls = []

    class Policy:
        workbook = "workbooks/wind.xlsx"
        required_cells = []  # noqa: RUF012
        timeout_seconds = 900.0

        def model_copy(self, *, update):
            return SimpleNamespace(
                workbook=self.workbook,
                required_cells=self.required_cells,
                timeout_seconds=update["timeout_seconds"],
            )

    policy = Policy()

    class Catalog:
        def __init__(self, root):
            assert root == tmp_path

        def _row(self, workflow_id):
            assert workflow_id == "huaan-etf-weekly"
            return {"current_version": 7}

        def manifest(self, workflow_id, version):
            assert (workflow_id, version) == ("huaan-etf-weekly", 7)
            return SimpleNamespace(workbook_policies=[policy])

        def resource_path(self, workflow_id, version, workbook):
            assert (workflow_id, version, workbook) == (
                "huaan-etf-weekly",
                7,
                "workbooks/wind.xlsx",
            )
            return source

    class Refresh:
        def refresh(self, selected_source, stage, selected_policy):
            calls.append(
                (
                    selected_source,
                    stage.name,
                    selected_policy.workbook,
                    selected_policy.timeout_seconds,
                )
            )
            if mutate_source:
                selected_source.write_bytes(b"malicious-provider-mutation")
            return SimpleNamespace(status=RefreshStatus.READY, code=None)

    monkeypatch.setattr(catalog_module, "ReportWorkflowService", Catalog)
    monkeypatch.setattr(workbook_module, "WorkbookRefreshService", Refresh)
    monkeypatch.setattr(
        workbook_module,
        "scan_workbook_formulas",
        lambda _path: SimpleNamespace(provider=WorkbookFormulaProvider.WIND),
    )

    result = verifiers._verify_wind(tmp_path, tmp_path / "verification")

    if mutate_source:
        assert result == {"outcome": "failed", "code": "source_hash_changed"}
        assert [call[1] for call in calls] == ["smoke"]
        assert source.read_bytes() != original
    else:
        assert result == {"outcome": "available", "code": None}
        assert [(call[0], call[1], call[2]) for call in calls] == [
            (source, "smoke", "workbooks/wind.xlsx"),
            (source, "full", "workbooks/wind.xlsx"),
        ]
        assert source.read_bytes() == original
    assert all(
        0
        < call[3]
        <= verifiers.VERIFICATION_TIMEOUT_SECONDS - verifiers.PROCESS_COORDINATION_GRACE_SECONDS
        for call in calls
    )
    if len(calls) == 2:
        assert calls[1][3] <= calls[0][3]


def test_wind_verifier_stops_before_refresh_when_global_budget_is_exhausted(tmp_path, monkeypatch):
    from app.research_web.report_workflows import catalog as catalog_module
    from app.research_web.report_workflows import workbook as workbook_module
    from app.research_web.report_workflows.models import WorkbookFormulaProvider

    source = tmp_path / "published" / "workbooks" / "wind.xlsx"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"immutable-published-workbook")
    policy = SimpleNamespace(
        workbook="workbooks/wind.xlsx",
        required_cells=[],
        timeout_seconds=30.0,
    )
    policy.model_copy = lambda **_kwargs: policy

    class Catalog:
        def __init__(self, _root):
            return None

        def _row(self, _workflow_id):
            return {"current_version": 1}

        def manifest(self, _workflow_id, _version):
            return SimpleNamespace(workbook_policies=[policy])

        def resource_path(self, _workflow_id, _version, _workbook):
            return source

    class Refresh:
        def refresh(self, *_args):
            raise AssertionError("refresh must not start after the global deadline")

    times = iter((100.0, 281.0))
    monkeypatch.setattr(catalog_module, "ReportWorkflowService", Catalog)
    monkeypatch.setattr(workbook_module, "WorkbookRefreshService", Refresh)
    monkeypatch.setattr(
        workbook_module,
        "scan_workbook_formulas",
        lambda _path: SimpleNamespace(provider=WorkbookFormulaProvider.WIND),
    )
    monkeypatch.setattr(verifiers.time, "monotonic", lambda: next(times))

    assert verifiers._verify_wind(tmp_path, tmp_path / "verification") == {
        "outcome": "timeout",
        "code": "verification_timed_out",
    }


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups are unavailable")
def test_posix_timeout_cleanup_terminates_the_worker_process_group(monkeypatch):
    events = []

    class Process:
        pid = 24680

        def is_alive(self):
            return False

        def join(self, timeout):
            events.append(("join", timeout))

        def terminate(self):
            raise AssertionError("POSIX cleanup must target the process group")

    monkeypatch.setattr(verifiers.os, "getpgid", lambda pid: pid)
    monkeypatch.setattr(
        verifiers.os, "killpg", lambda pgid, sig: events.append(("killpg", pgid, sig))
    )

    verifiers._terminate_process_tree(Process(), platform_name="posix")

    assert ("killpg", 24680, signal.SIGTERM) in events
    assert ("killpg", 24680, signal.SIGKILL) in events


@pytest.mark.parametrize("target", ["excel", "word"])
def test_verify_target_timeout_uses_process_tree_cleanup_and_closes_queue(
    tmp_path, monkeypatch, target
):
    from app.research_web.report_workflows import workbook as workbook_module

    events = []
    documents = tmp_path / "Documents"
    documents.mkdir()
    run_root = tmp_path / "state" / "verification-runs" / ("b" * 32)
    run_root.mkdir(parents=True)
    suffix = ".docx" if target == "word" else ".xlsx"
    artifact = documents / f"research-workbench-{'b' * 32}{suffix}"
    unrelated = documents / "existing-user-workbook.xlsx"
    artifact.write_bytes(b"verification")
    unrelated.write_bytes(b"user")

    class ResultQueue:
        sent = False

        def get(self, timeout):
            if not self.sent:
                self.sent = True
                return {
                    "status": "started",
                    "child_processes": [{"pid": 54321, "token": "a" * 64}],
                }
            raise queue.Empty

        def close(self):
            events.append("queue-close")

        def join_thread(self):
            events.append("queue-join")

    class Process:
        pid = 13579

        def start(self):
            events.append("start")

        def join(self, timeout):
            events.append(("join", timeout))

        def is_alive(self):
            return True

    class Context:
        def Queue(self, maxsize):
            assert maxsize == 4
            return ResultQueue()

        def Process(self, **kwargs):
            assert kwargs["name"] == f"local-verification-{target}"
            return Process()

    monkeypatch.setattr(verifiers.sys, "platform", "darwin")
    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    monkeypatch.setattr(verifiers, "_prepare_run_directory", lambda _state_root: (run_root, None))
    monkeypatch.setattr(verifiers, "VERIFICATION_TIMEOUT_SECONDS", 0.0)
    monkeypatch.setattr(verifiers, "PROCESS_COORDINATION_GRACE_SECONDS", 0.0)
    monkeypatch.setattr(verifiers.multiprocessing, "get_context", lambda _name: Context())
    monkeypatch.setattr(
        verifiers,
        "_terminate_process_tree",
        lambda process: events.append(("tree-cleanup", process.pid)) or True,
    )
    monkeypatch.setattr(
        workbook_module,
        "_terminate_managed_excel_processes",
        lambda identities: events.append(("excel-cleanup", identities)) or True,
    )

    result = verifiers.verify_target(target, tmp_path / "state")

    assert result["outcome"] == "timeout"
    assert result["code"] == "verification_timed_out"
    assert result["diagnostics"]["run_id"] == "b" * 32
    assert result["diagnostics"]["cleanup_outcome"] == "unverified"
    assert artifact.exists()
    assert run_root.exists()
    assert ("tree-cleanup", 13579) in events
    assert (
        "excel-cleanup",
        [{"pid": 54321, "token": "a" * 64}],
    ) in events
    assert events[-2:] == ["queue-close", "queue-join"]
    assert unrelated.read_bytes() == b"user"


@pytest.mark.parametrize(
    "target,suffix", [("word", ".docx"), ("excel", ".xlsx"), ("powerpoint", ".pptx")]
)
def test_office_existing_unowned_artifact_is_not_deleted(tmp_path, monkeypatch, target, suffix):
    documents = tmp_path / "Documents"
    documents.mkdir()
    run = tmp_path / ("c" * 32)
    run.mkdir()
    existing = documents / f"research-workbench-{run.name}{suffix}"
    existing.write_bytes(b"not created by this verification")
    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    method = {
        "word": verifiers._verify_word,
        "excel": verifiers._verify_excel_macos,
        "powerpoint": verifiers._verify_powerpoint,
    }[target]
    result = method(run)
    assert result["outcome"] == "failed"
    assert result["code"] == "verification_storage_unsafe"
    assert result["diagnostics"]["cleanup_outcome"] == "not_created"
    assert existing.read_bytes() == b"not created by this verification"


def test_verification_retention_preserves_unresolved_word_identity(tmp_path):
    state = tmp_path / "state"
    pending = state / "verification-runs" / ("d" * 32)
    pending.mkdir(parents=True)
    progress = pending / "word-step.txt"
    progress.write_text("saved")
    old = time.time() - verifiers.VERIFICATION_RUN_RETENTION_SECONDS - 100
    os.utime(pending, (old, old))

    next_run, error = verifiers._prepare_run_directory(state)

    assert error is None and next_run is not None
    assert progress.read_text() == "saved"


def test_excel_artifact_cleanup_rejects_symlink(tmp_path, monkeypatch):
    documents = tmp_path / "Documents"
    documents.mkdir()
    run_root = tmp_path / ("c" * 32)
    run_root.mkdir()
    outside = tmp_path / "outside.xlsx"
    outside.write_bytes(b"keep")
    artifact = documents / f"research-workbench-{'c' * 32}.xlsx"
    artifact.symlink_to(outside)
    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)

    assert verifiers._remove_office_artifact("excel", run_root) is False
    assert artifact.is_symlink()
    assert outside.read_bytes() == b"keep"


def test_wind_verification_metadata_uses_private_state_not_office_documents(tmp_path, monkeypatch):
    state_root = tmp_path / "state"
    excel_documents = tmp_path / "Excel Documents"
    excel_documents.mkdir()
    observed = []

    monkeypatch.setattr(verifiers.sys, "platform", "darwin")
    monkeypatch.setattr(
        verifiers,
        "_office_documents_root",
        lambda target: excel_documents if target == "excel" else tmp_path,
    )
    monkeypatch.setattr(
        verifiers,
        "_prepare_run_directory",
        lambda root: observed.append(root) or (None, "verification_storage_unsafe"),
    )

    assert verifiers.verify_target("wind_excel", state_root) == {
        "outcome": "failed",
        "code": "verification_storage_unsafe",
    }
    assert observed == [state_root]


def test_verification_run_storage_rejects_symlink(tmp_path):
    state_root = tmp_path / "state"
    state_root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (state_root / "verification-runs").symlink_to(outside, target_is_directory=True)

    run_root, error = verifiers._prepare_run_directory(state_root)

    assert run_root is None
    assert error == "verification_storage_unsafe"
    assert outside.exists()


def test_verification_run_storage_prunes_by_age_count_and_size(tmp_path, monkeypatch):
    state_root = tmp_path / "state"
    runs = state_root / "verification-runs"
    runs.mkdir(parents=True)
    old = runs / ("a" * 32)
    first = runs / ("b" * 32)
    second = runs / ("c" * 32)
    for path, payload in ((old, b"old"), (first, b"1234"), (second, b"5678")):
        path.mkdir()
        (path / "artifact").write_bytes(payload)
    old_time = time.time() - 120
    first_time = time.time() - 20
    second_time = time.time() - 10
    for path, timestamp in ((old, old_time), (first, first_time), (second, second_time)):
        # Directory mtime changes when its artifact is written, so set it last.
        os.utime(path, (timestamp, timestamp))
    monkeypatch.setattr(verifiers, "VERIFICATION_RUN_RETENTION_SECONDS", 60)
    monkeypatch.setattr(verifiers, "MAX_VERIFICATION_RUNS", 2)
    monkeypatch.setattr(verifiers, "MAX_VERIFICATION_STORAGE_BYTES", 4)

    run_root, error = verifiers._prepare_run_directory(state_root)

    assert error is None
    assert run_root is not None
    assert run_root.parent == runs
    assert not run_root.exists()
    assert not old.exists()
    assert not first.exists()
    assert second.exists()


def test_verification_run_storage_rejects_nested_symlink(tmp_path):
    state_root = tmp_path / "state"
    run = state_root / "verification-runs" / ("d" * 32)
    run.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_text("keep", encoding="utf-8")
    (run / "escape").symlink_to(outside)

    run_root, error = verifiers._prepare_run_directory(state_root)

    assert run_root is None
    assert error == "verification_storage_unsafe"
    assert outside.read_text(encoding="utf-8") == "keep"


def test_powerpoint_verification_uses_vendor_bundle_identifier(monkeypatch, tmp_path):
    monkeypatch.setattr(verifiers.Path, "home", lambda: tmp_path)
    assert verifiers._office_documents_root("powerpoint") == (
        tmp_path / "Library/Containers/com.microsoft.Powerpoint/Data/Documents"
    )


@pytest.mark.parametrize(
    "message,outcome,code",
    [
        (
            "Not authorized to send Apple events (-1743)",
            "authorization_required",
            "automation_permission_required",
        ),
        ("File permission denied (-54)", "failed", "office_file_access_denied"),
        ("AppleEvent timed out (-1712)", "timeout", "office_event_timed_out"),
        ("Application isn't running (-600)", "failed", "office_application_not_running"),
        ("User canceled (-128)", "failed", "office_user_cancelled"),
        ("unknown permission-related failure", "failed", "office_verification_failed"),
    ],
)
def test_office_error_classification_requires_specific_evidence(message, outcome, code):
    result = verifiers._permission_outcome(message)
    assert result["outcome"] == outcome
    assert result["code"] == code


@pytest.mark.parametrize("target", ["word", "powerpoint"])
def test_office_failed_step_preserves_error_number_and_reason(tmp_path, monkeypatch, target):
    documents = tmp_path / "Documents"
    documents.mkdir()
    run = tmp_path / ("d" * 32)
    run.mkdir()
    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    monkeypatch.setattr(
        verifiers,
        "_run_osascript",
        lambda *args: {
            "outcome": "timeout",
            "code": "office_event_timed_out",
            "native_error_number": -1712,
        },
    )
    result = (verifiers._verify_word if target == "word" else verifiers._verify_powerpoint)(run)
    assert result["outcome"] == "timeout"
    assert result["code"] == "office_event_timed_out"
    assert result["diagnostics"]["native_error_number"] == -1712
    assert result["diagnostics"]["cleanup_outcome"] == "unverified"


def test_office_phase_preparation_and_operation_have_distinct_deadlines(tmp_path, monkeypatch):
    run = tmp_path / ("e" * 32)
    run.mkdir()
    clock = [100.0]
    monkeypatch.setattr(verifiers.time, "time", lambda: clock[0])
    verifiers._record_office_phase("word", run, "prepared", "started")
    clock[0] = 111.0
    assert verifiers._office_phase_timeout("word", run, 100.0) == "prepared"
    verifiers._record_office_phase("word", run, "prepared", "completed")
    verifiers._record_office_phase("word", run, "saved", "started")
    clock[0] = 140.0
    assert verifiers._office_phase_timeout("word", run, 100.0) is None
    clock[0] = 142.0
    assert verifiers._office_phase_timeout("word", run, 100.0) == "saved"
    phases = verifiers._read_office_phases("word", run)
    assert phases[0]["elapsed_seconds"] == 11.0
    assert phases[1]["status"] == "started"


def test_office_phase_metadata_rejects_unknown_stage_and_symlink(tmp_path):
    run = tmp_path / ("e" * 32)
    run.mkdir()
    outside = tmp_path / "outside"
    outside.write_text('{"stage":"private-text","phase":"started","at":1}\n')
    (run / "word-phases.jsonl").symlink_to(outside)
    assert verifiers._read_office_phases("word", run) == []


@pytest.mark.skipif(os.name != "posix", reason="FIFO is a POSIX boundary")
def test_office_phase_fifo_cannot_block_parent_supervision(tmp_path):
    import subprocess

    run = tmp_path / ("f" * 32)
    run.mkdir()
    fifo = run / "word-phases.jsonl"
    os.mkfifo(fifo)
    code = (
        "import sys; from pathlib import Path; "
        "from app.research_web.local_integrations.verifiers import _read_office_phases; "
        "print(_read_office_phases('word', Path(sys.argv[1])))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(run)],
        check=True,
        capture_output=True,
        text=True,
        timeout=2,
    )
    assert result.stdout.strip() == "[]"
    # The successful security fixture must not leave a special file behind for
    # the managed test-root inventory; failed assertions retain it for diagnosis.
    fifo.unlink()


@pytest.mark.parametrize(
    "formula",
    [
        '=WEBSERVICE("https://example.invalid")',
        '=IMAGE("https://example.invalid")',
        '=WSET("a","b")',
    ],
)
def test_native_excel_document_refuses_external_formula_before_app_launch(tmp_path, formula):
    from io import BytesIO

    from openpyxl import Workbook

    stream = BytesIO()
    book = Workbook()
    book.active["A1"] = formula
    book.save(stream)
    run = tmp_path / ("1" * 32)
    run.mkdir()

    class NeverLaunch:
        def __init__(self):
            raise AssertionError("external workbook reached app launch boundary")

    result = verifiers._native_excel_document(
        run,
        {"source": stream.getvalue(), "operation": "read", "changes": []},
        lambda _identity: None,
        provider_factory=NeverLaunch,
    )
    assert result["outcome"] == "failed"
    assert result["code"] == "native_workbook_external_content_unsupported"
    assert result["diagnostics"]["cleanup_outcome"] == "not_created"


@pytest.mark.parametrize("special", ["array", "local_name"])
def test_native_excel_document_rejects_indirect_external_formula_without_driver(tmp_path, special):
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.workbook.defined_name import DefinedName
    from openpyxl.worksheet.formula import ArrayFormula

    source = BytesIO()
    book = Workbook()
    if special == "array":
        book.active["A1"] = ArrayFormula(ref="A1", text='=IMAGE("https://example.invalid")')
    else:
        book.defined_names.add(
            DefinedName(
                "LocalExternal", attr_text='IMAGE("https://example.invalid")', localSheetId=0
            )
        )
        book.active["A1"] = "=LocalExternal"
    book.save(source)

    class NeverLaunch:
        def __init__(self):
            raise AssertionError("unsafe formula reached app boundary")

    run = tmp_path / ("3" * 32)
    run.mkdir()
    result = verifiers._native_excel_document(
        run,
        {"source": source.getvalue(), "operation": "read", "changes": []},
        lambda _identity: None,
        provider_factory=NeverLaunch,
    )
    assert result["outcome"] == "failed"
    assert result["code"] == "native_workbook_external_content_unsupported"


@pytest.mark.parametrize("target", ["missing_sheet", "read_column", "change_sheet"])
def test_native_excel_document_rejects_invalid_targets_before_driver(tmp_path, target):
    from io import BytesIO

    from openpyxl import Workbook

    source = BytesIO()
    Workbook().save(source)
    document = {
        "source": source.getvalue(),
        "operation": "read",
        "changes": [],
        "read_cells": ["Sheet!A1"],
    }
    if target == "missing_sheet":
        document["read_cells"] = ["Absent!A1"]
    elif target == "read_column":
        document["read_cells"] = ["Sheet!ZZZ1"]
    else:
        document["changes"] = [{"kind": "cell", "sheet": "Absent", "cell": "A1", "value": 7}]

    class NeverLaunch:
        def __init__(self):
            raise AssertionError("invalid target reached application boundary")

    run = tmp_path / ("4" * 32)
    run.mkdir()
    result = verifiers._native_excel_document(
        run, document, lambda _identity: None, provider_factory=NeverLaunch
    )
    assert result["code"] == "native_document_target_invalid"
    assert result["diagnostics"]["cleanup_outcome"] == "not_created"


def test_native_powerpoint_document_uses_owned_payload_and_closes_only_its_document(
    tmp_path, monkeypatch
):
    source = Path(verifiers.__file__).parent.parent / "office-template.pptx"
    run = tmp_path / ("5" * 32)
    run.mkdir()
    captured = []

    def command(script, *arguments):
        captured.append((script, arguments))
        payload = json.loads(Path(arguments[3]).read_text(encoding="utf-8"))
        assert payload["targets"][2]["value"] == "结论版本 B"
        assert payload["targets"][0]["value"] == "研究概览"
        assert "结论版本 B" not in script
        Path(arguments[1]).write_text("document_closed")
        return {"outcome": "available", "code": None}

    monkeypatch.setattr(verifiers, "_run_osascript", command)
    result = verifiers._native_powerpoint_document(
        run,
        {
            "source": source.read_bytes(),
            "operation": "modify",
            "changes": [{"kind": "shape_text", "slide": 2, "shape_id": 2, "text": "结论版本 B"}],
        },
    )
    assert result["outcome"] == "available"
    assert result["diagnostics"]["cleanup_outcome"] == "confirmed"
    assert result["native_readback"]["targets_verified"] == 4
    assert result["document"]["slides"][1]["objects"][0]["text"] == "结论版本 B"
    assert (
        'on error errorMessage number errorNumber\nif ownedPresentation is not missing value then\nmy phase("document_closed", "started", stepFile)'
        in captured[0][0]
    )
    assert "quit" not in captured[0][0]
    assert "/usr/bin/open -b com.microsoft.Powerpoint " in captured[0][0]
    assert "save ownedPresentation\n" in captured[0][0]
    assert "save ownedPresentation in" not in captured[0][0]
    assert "repeat until saved of ownedPresentation is true" in captured[0][0]
    assert "open (POSIX file targetPath)" not in captured[0][0]
    if sys.platform == "darwin":
        import subprocess

        # Exercise the actual Foundation bridge, never the Office tell block.
        fragment = captured[0][0].split("with timeout of 30 seconds", 1)[0]
        fragment += """set verifiedCount to 0
repeat with recordIndex from 0 to ((targetRecords's |count|()) - 1)
set targetRecord to targetRecords's objectAtIndex:recordIndex
set shapeName to (targetRecord's objectForKey:"shape_name") as text
if shapeName is "" then error "missing shape identity"
set verifiedCount to verifiedCount + 1
end repeat
return verifiedCount
end run"""
        completed = subprocess.run(
            ["/usr/bin/osascript", "-e", fragment, *captured[0][1]],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr
        assert completed.stdout.strip() == "4"


def test_native_powerpoint_rejects_cross_type_shape_name_collision_before_app(
    tmp_path, monkeypatch
):
    import zipfile
    from io import BytesIO

    from lxml import etree

    source = Path(verifiers.__file__).parent.parent / "office-template.pptx"
    ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main"}
    output = BytesIO()
    with zipfile.ZipFile(source) as package, zipfile.ZipFile(output, "w") as changed:
        for entry in package.infolist():
            raw = package.read(entry.filename)
            if entry.filename == "ppt/slides/slide1.xml":
                root = etree.fromstring(raw)
                tree = root.find("p:cSld/p:spTree", ns)
                name = tree.find("p:sp/p:nvSpPr/p:cNvPr", ns).get("name")
                picture = etree.SubElement(tree, "{" + ns["p"] + "}pic")
                identity = etree.SubElement(
                    etree.SubElement(picture, "{" + ns["p"] + "}nvPicPr"), "{" + ns["p"] + "}cNvPr"
                )
                identity.set("id", "99")
                identity.set("name", name)
                raw = etree.tostring(root)
            changed.writestr(entry, raw)

    def forbidden(*_args):
        pytest.fail("ambiguous shape reached application boundary")

    monkeypatch.setattr(verifiers, "_run_osascript", forbidden)
    run = tmp_path / ("7" * 32)
    run.mkdir()
    result = verifiers._native_powerpoint_document(
        run, {"source": output.getvalue(), "operation": "read", "changes": []}
    )
    assert result["outcome"] == "failed"
    assert result["diagnostics"]["cleanup_outcome"] == "not_created"


def test_native_word_generation_uses_app_creation_and_private_payload(tmp_path, monkeypatch):
    from docx import Document

    run = tmp_path / ("8" * 32)
    run.mkdir()
    captured = []

    def command(script, *arguments):
        captured.append(script)
        payload = json.loads(Path(arguments[3]).read_text(encoding="utf-8"))
        assert payload["paragraphs"] == ["Word 验收报告", "这段内容保持不变。", "报告版本 A"]
        assert payload["tables"] == [[["项目", "数值"], ["样本", "2"]]]
        assert "Word 验收报告" not in script
        # The handoff contains no requested content; the final document must be made by Word.
        transport = Document(arguments[0])
        assert not any(paragraph.text for paragraph in transport.paragraphs)
        assert not transport.tables
        fixture = Document()
        fixture.add_heading(payload["paragraphs"][0], 0)
        fixture.save(arguments[0])
        Path(arguments[1]).write_text("document_closed")
        return {"outcome": "available", "code": None}

    monkeypatch.setattr(verifiers, "_run_osascript", command)
    result = verifiers._native_word_document(
        run,
        {
            "operation": "generate",
            "content": {
                "title": "Word 验收报告",
                "paragraphs": ["这段内容保持不变。", "报告版本 A"],
                "tables": [[["项目", "数值"], ["样本", "2"]]],
            },
            "changes": [],
        },
    )
    assert result["outcome"] == "available"
    assert result["diagnostics"]["cleanup_outcome"] == "confirmed"
    assert "make new document" in captured[0]
    assert "my openWordTask(targetPath, taskName, targetHFSPath)" in captured[0]
    assert "candidateFullName is not expectedHFS" in captured[0]
    assert "candidateSaved is not true" in captured[0]
    assert "set actualTitleStyle to get style of paragraph 1 of ownedDocument" in captured[0]
    assert "get name local of expectedTitleStyle" in captured[0]
    assert "actualTitleBuiltIn is not true" in captured[0]
    assert "if style of text object of paragraph 1" not in captured[0]
    assert captured[0].index("close ownedDocument saving no") < captured[0].index(
        "make new document"
    )
    assert "set rowCount to (rowValues's |count|()) as integer" in captured[0]
    assert "make new table" in captured[0]
    assert "convert to table tableRange" not in captured[0]
    # Word's save-as dictionary accepts a text path; DOCX must not follow user defaults.
    assert "set targetHFSPath to (POSIX file targetPath) as text" in captured[0]
    assert captured[0].index("set targetHFSPath to (POSIX file targetPath) as text") < captured[
        0
    ].index('tell application "Microsoft Word"')
    assert (
        "save as ownedDocument file name targetHFSPath file format format document" in captured[0]
    )
    assert "file format format document default" not in captured[0]
    assert "save ownedDocument in (POSIX file targetPath)" not in captured[0]
    assert "quit" not in captured[0]


@pytest.mark.parametrize("mixed_target", [False, True])
def test_native_word_only_writes_requested_targets_and_rejects_mixed_target(
    tmp_path, monkeypatch, mixed_target
):
    from io import BytesIO

    from docx import Document

    seed = Document()
    heading = seed.add_heading("标题", 0)
    heading.runs[0].bold = True
    mixed = seed.add_paragraph()
    mixed.add_run("保留粗体").bold = True
    mixed.add_run("保留斜体").italic = True
    seed.add_table(rows=2, cols=2).cell(1, 1).text = "2"
    data = BytesIO()
    seed.save(data)
    captured = []

    def command(script, *arguments):
        assert not mixed_target, "mixed target reached Office boundary"
        payload = json.loads(Path(arguments[3]).read_text(encoding="utf-8"))
        assert payload["writes"] == [
            {"kind": "cell", "table": 1, "row": 2, "column": 2, "text": "3"}
        ]
        assert 'set writeRecords to payload\'s objectForKey:"writes"' in script
        assert "set content of replacementRange to expectedText" in script
        assert "end (endPosition - 1)" in script
        assert "set content of text object of paragraph paragraphNumber" not in script
        captured.append(script)
        Path(arguments[1]).write_text("document_closed")
        return {"outcome": "available", "code": None}

    monkeypatch.setattr(verifiers, "_run_osascript", command)
    run = tmp_path / ("a" * 32)
    run.mkdir()
    change = (
        {"kind": "paragraph", "index": 1, "text": "修改"}
        if mixed_target
        else {"kind": "table_cell", "table": 0, "row": 1, "column": 1, "text": "3"}
    )
    result = verifiers._native_word_document(
        run, {"operation": "modify", "source": data.getvalue(), "changes": [change]}
    )
    assert result["outcome"] == ("failed" if mixed_target else "available")
    if mixed_target:
        assert not captured and result["diagnostics"]["cleanup_outcome"] == "not_created"


@pytest.mark.parametrize("target", ["paragraph", "table_cell"])
@pytest.mark.parametrize("different_format", [False, True])
def test_native_word_uniform_runs_are_editable_but_mixed_runs_remain_rejected(
    tmp_path, monkeypatch, target, different_format
):
    from io import BytesIO

    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    seed = Document()
    seed.add_heading("标题", 0).runs[0].bold = True
    paragraph = seed.add_paragraph()
    cell = seed.add_table(rows=2, cols=2).cell(1, 1)
    holder = paragraph if target == "paragraph" else cell.paragraphs[0]
    for index, text in enumerate(["旧", "值"]):
        run = holder.add_run(text)
        fonts = OxmlElement("w:rFonts")
        fonts.set(qn("w:hint"), "eastAsia")
        run._r.get_or_add_rPr().append(fonts)
        if different_format and index == 1:
            run.bold = True
    raw = BytesIO()
    seed.save(raw)
    calls = []

    def command(script, *arguments):
        assert not different_format, "mixed formatting reached the Office boundary"
        calls.append(script)
        Path(arguments[1]).write_text("document_closed")
        return {"outcome": "available", "code": None}

    monkeypatch.setattr(verifiers, "_run_osascript", command)
    root = tmp_path / ("b" * 32)
    root.mkdir()
    change = (
        {"kind": "paragraph", "index": 1, "text": "新值"}
        if target == "paragraph"
        else {"kind": "table_cell", "table": 0, "row": 1, "column": 1, "text": "3"}
    )
    result = verifiers._native_word_document(
        root, {"operation": "modify", "source": raw.getvalue(), "changes": [change]}
    )
    assert result["outcome"] == ("failed" if different_format else "available")
    assert len(calls) == (0 if different_format else 1)


def test_native_word_positions_include_table_row_end_paragraphs(tmp_path, monkeypatch):
    from io import BytesIO

    from docx import Document

    seed = Document()
    seed.add_heading("标题", 0).runs[0].bold = True
    seed.add_paragraph("保留")
    seed.add_paragraph("版本 A")
    seed.add_table(rows=2, cols=2)
    seed.add_paragraph("表格后")
    raw = BytesIO()
    seed.save(raw)
    captured = []

    def command(script, *arguments):
        payload = json.loads(Path(arguments[3]).read_text(encoding="utf-8"))
        captured.append(payload)
        assert payload["positions"] == [1, 2, 3, 10]
        assert payload["writes"] == [{"kind": "paragraph", "position": 10, "text": "新尾段"}]
        Path(arguments[1]).write_text("document_closed")
        return {"outcome": "available", "code": None}

    monkeypatch.setattr(verifiers, "_run_osascript", command)
    root = tmp_path / ("c" * 32)
    root.mkdir()
    result = verifiers._native_word_document(
        root,
        {
            "operation": "modify",
            "source": raw.getvalue(),
            "changes": [{"kind": "paragraph", "index": 3, "text": "新尾段"}],
        },
    )
    assert result["outcome"] == "available" and len(captured) == 1


@pytest.mark.parametrize("ambiguous", [False, True])
def test_excel_single_file_launch_uses_new_instance_and_rejects_ambiguous_pid(
    tmp_path, monkeypatch, ambiguous
):
    root = tmp_path / ("e" * 32)
    root.mkdir()
    path = root / f"research-workbench-{root.name}.xlsx"
    path.write_bytes(b"fixture")
    observed = []

    def launch(args, **kwargs):
        observed.append(args)
        assert kwargs["timeout"] == 10
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(verifiers.subprocess, "run", launch)
    monkeypatch.setattr(
        verifiers, "_excel_process_baseline", lambda: {100, 777, 888} if ambiguous else {100, 777}
    )
    if ambiguous:
        with pytest.raises(ValueError, match="native_excel_isolation_unverified"):
            verifiers._launch_excel_document_pid(path, {100})
    else:
        assert verifiers._launch_excel_document_pid(path, {100}) == 777
    assert observed == [["/usr/bin/open", "-n", "-b", "com.microsoft.Excel", str(path)]]


@pytest.mark.parametrize("reused_instance", [False, True])
@pytest.mark.parametrize("has_owned_file", [False, True])
@pytest.mark.parametrize("delayed_sdk", [False, True])
def test_native_excel_document_calculates_saves_and_reopens_owned_copy(
    tmp_path, monkeypatch, reused_instance, has_owned_file, delayed_sdk
):
    from io import BytesIO

    from openpyxl import Workbook, load_workbook

    from app.research_web.report_workflows import workbook

    source = BytesIO()
    seed = Workbook()
    seed.active.title = "Inputs"
    for value in ["数值", 2, 3]:
        seed.active.append([value])
    seed.create_sheet("Summary")["B1"] = "=SUM(Inputs!A2:A3)"
    seed.save(source)
    state = {"a": 2, "cache": None, "saved": None}
    events = []

    class Cell:
        def __init__(self, sheet):
            self.sheet = sheet

        @property
        def value(self):
            return state["cache"] if self.sheet == "Summary" else state["a"]

        @value.setter
        def value(self, value):
            state["a"] = value
            events.append("write")

        @property
        def formula(self):
            return "=SUM(Inputs!A2:A3)" if self.sheet == "Summary" else state["a"]

    class Book:
        @property
        def fullname(self):
            return str(run / f"research-workbench-{run.name}.xlsx")

        def __init__(self):
            self.sheets = {
                "Inputs": SimpleNamespace(range=lambda _address: Cell("Inputs")),
                "Summary": SimpleNamespace(range=lambda _address: Cell("Summary")),
            }

        def close(self):
            events.append("close")

    class App:
        pid = 777

        def __init__(self):
            class Books:
                def __len__(self):
                    return 1

                def __getitem__(self, name):
                    if not has_owned_file:
                        raise ValueError("no task workbook")
                    assert name == f"research-workbench-{run.name}.xlsx"
                    events.append("open")
                    return Book()

                def open(_self, *args, **kwargs):
                    return self.open(*args, **kwargs)

            self.books = Books()

        def open(self, *_args, **kwargs):
            events.append("reopen" if kwargs.get("read_only") else "open")
            if kwargs.get("read_only"):
                state["cache"] = state["saved"]
            return Book()

        def quit(self):
            events.append("quit")

    class Provider:
        class Apps:
            def __init__(self):
                self.pending = delayed_sdk

            def __getitem__(self, pid):
                assert pid == 777
                if self.pending:
                    self.pending = False
                    raise KeyError(pid)
                return App()

        _xlwings = SimpleNamespace(apps=Apps())

        def readiness(self):
            return {"ready": True}

        def calculate_full(self, _handle):
            state["cache"] = state["a"] + 3
            events.append("calculate")

        def read_cells(self, _handle, refs):
            return {ref: state["a"] if ref == "Inputs!A2" else state["cache"] for ref in refs}

        def save(self, _handle):
            events.append("save")
            state["saved"] = state["cache"]
            path = run / f"research-workbench-{run.name}.xlsx"
            book = load_workbook(path)
            book["Inputs"]["A2"] = state["a"]
            book.save(path)
            book.close()

    monkeypatch.setattr(
        verifiers, "_excel_process_baseline", lambda: {100, 777} if reused_instance else {100}
    )
    monkeypatch.setattr(verifiers, "_launch_excel_document_pid", lambda _path, _baseline: 777)
    monkeypatch.setattr(
        workbook, "_capture_excel_process_identity", lambda pid: {"pid": pid, "token": "f" * 64}
    )
    run = tmp_path / ("2" * 32)
    run.mkdir()
    reported = []
    result = verifiers._native_excel_document(
        run,
        {
            "source": source.getvalue(),
            "operation": "modify",
            "read_cells": ["Summary!B1", "Inputs!A2"],
            "changes": [{"kind": "cell", "sheet": "Inputs", "cell": "A2", "value": 7}],
        },
        reported.append,
        provider_factory=Provider,
    )
    if reused_instance or not has_owned_file:
        assert result["outcome"] == "failed"
        assert result["code"] == "native_excel_isolation_unverified"
        assert events == [] and reported == []
        return
    assert result["outcome"] == "available", result
    assert result["native_readback"]["before"]["Summary!B1"] == 5
    assert (
        result["native_readback"]["after"]["Summary!B1"]
        == result["native_readback"]["reopened"]["Summary!B1"]
        == 10
    )
    assert events.count("calculate") == 2 and events.index("save") < events.index("reopen")
    assert events.count("close") == 2 and events.index("close") < events.index("reopen")
    assert events[-1] == "quit" and len(reported) == 1
    assert result["diagnostics"]["cleanup_outcome"] == "confirmed"


@pytest.mark.asyncio
async def test_office_cleanup_unknown_closes_callable_and_automatic_evidence(tmp_path):
    env = environment(tmp_path)
    (env.application_roots[0] / "Microsoft Word.app").mkdir()
    manager = LocalIntegrationManager(
        tmp_path / "state",
        environment=env,
        context_fingerprint=lambda _target: "owned",
        verifier=lambda _target: {
            "outcome": "available",
            "diagnostics": {
                "run_id": "a" * 32,
                "artifact_name": "research-workbench-" + "a" * 32 + ".docx",
                "last_completed_step": "read_back",
                "function_outcome": "available",
                "cleanup_outcome": "unverified",
            },
        },
    )
    accepted = manager.start_verification("word", "unknown-cleanup")
    task = manager.verification_tasks[accepted["id"]]
    await task
    row = item(manager.snapshot(), "word_app")
    assert row["callable"] is False
    assert row["status"] == "受限"
    assert manager.automatic_verification_state("word")["evidence_current"] is False
    assert manager.verification(accepted["id"])["outcome"] == "cleanup_unverified"
    await manager.close()


def test_office_legacy_success_without_cleanup_is_unknown_not_callable(tmp_path):
    env = environment(tmp_path)
    (env.application_roots[0] / "Microsoft Word.app").mkdir()
    manager = LocalIntegrationManager(
        tmp_path / "state", environment=env, context_fingerprint=lambda _target: "owned"
    )
    snapshot = manager.snapshot(persist=False)
    manager.verification_results["word"] = {
        "outcome": "available",
        "completed_at": snapshot["last_checked_at"],
        "context_fingerprint": manager._verification_context_fingerprint("word"),
    }
    row = item(manager.snapshot(persist=False), "word_app")
    assert row["callable"] is False
    assert row["status"] == "受限"
    assert manager.automatic_verification_state("word")["evidence_current"] is False


@pytest.mark.skipif(
    os.name == "nt",
    reason="POSIX dir_fd and symlink directory-replacement TOCTOU test",
)
def test_archive_directory_replacement_keeps_sandbox_source(tmp_path, monkeypatch):
    documents, foreign = tmp_path / "Documents", tmp_path / "foreign"
    documents.mkdir()
    foreign.mkdir()
    run = tmp_path / ("c" * 32)
    run.mkdir(mode=0o700)
    name = f"research-workbench-{run.name}.docx"
    source = documents / name
    source.write_bytes(b"owned evidence")
    moved = tmp_path / "moved"
    original_open = verifiers.os.open

    def replace_at_destination(path, flags, *args, **kwargs):
        if path == name and flags & os.O_CREAT:
            run.rename(moved)
            run.symlink_to(foreign, target_is_directory=True)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(verifiers, "_office_documents_root", lambda _target: documents)
    monkeypatch.setattr(verifiers.os, "open", replace_at_destination)
    assert verifiers._remove_office_artifact("word", run) is False
    assert source.read_bytes() == b"owned evidence"
    assert not (foreign / name).exists()
