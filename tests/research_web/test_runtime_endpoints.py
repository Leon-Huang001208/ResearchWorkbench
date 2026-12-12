"""Private endpoint snapshots and loopback candidates are fail closed."""

import json
import os
import socket
from contextlib import contextmanager

import pytest
from test_api import isolated_keyring  # noqa: F401

from research_workbench_entrypoint.runtime_endpoints import (
    EndpointError,
    EndpointStore,
    select_port,
)


@pytest.fixture
def store(tmp_path):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    return EndpointStore(home)


def test_endpoint_store_round_trip(tmp_path):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    store = EndpointStore(home)
    assert store.read("native") is None
    native = store.publish("native", web_port=18088, runtime_port=13081, expected=None)
    assert native.web_port == 18088
    assert native.runtime_port == 13081
    docker = store.publish("docker", web_port=18089, expected=None)
    assert docker.web_port == 18089
    assert docker.runtime_port is None
    assert store.read("native") == native
    assert store.read("docker") == docker
    assert store.path.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("value", [True, False, 0, -1, 65536, "8088", 8088.0])
def test_endpoint_store_rejects_invalid_port(tmp_path, value):
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    store = EndpointStore(home)
    with pytest.raises(EndpointError):
        store.publish("docker", web_port=value, expected=None)
    assert store.read("docker") is None


@pytest.mark.parametrize(
    "mode,runtime", [("native", None), ("native", 18088), ("docker", 13081), ("other", None)]
)
def test_invalid_mode_pair(store, mode, runtime):
    with pytest.raises(EndpointError):
        store.publish(mode, web_port=18088, runtime_port=runtime, expected=None)


def test_compare_and_swap_rejects_stale_and_preserves_other_mode(store):
    first = store.publish("native", web_port=18088, runtime_port=13081, expected=None)
    other = EndpointStore(store.home)
    docker = other.publish("docker", web_port=18089, expected=None)
    second = store.publish("native", web_port=18090, runtime_port=13081, expected=first)
    with pytest.raises(EndpointError, match="endpoint_conflict"):
        other.publish("native", web_port=18091, runtime_port=13081, expected=first)
    assert store.read("native") == second
    assert store.read("docker") == docker


@pytest.mark.parametrize("mutation", ["version", "extra", "unknown_mode", "duplicate", "bool"])
def test_corrupt_record_never_defaults(store, mutation):
    store.publish("docker", web_port=18089, expected=None)
    value = json.loads(store.path.read_bytes())
    if mutation == "version":
        value["schema_version"] = 2
    elif mutation == "extra":
        value["extra"] = None
    elif mutation == "unknown_mode":
        value["records"]["other"] = value["records"]["docker"]
    elif mutation == "bool":
        value["records"]["docker"]["web_port"] = True
    raw = json.dumps(value)
    if mutation == "duplicate":
        raw = raw.replace('"schema_version": 1', '"schema_version": 1, "schema_version": 1')
    store.path.write_text(raw)
    with pytest.raises(EndpointError):
        store.read("native")


@pytest.mark.parametrize("kind", ["file_mode", "parent_mode", "symlink", "hardlink", "ancestor"])
def test_unsafe_paths_rejected(store, kind):
    previous = store.publish("docker", web_port=18089, expected=None)
    if kind == "file_mode":
        store.path.chmod(0o644)
    elif kind == "parent_mode":
        store.path.parent.chmod(0o755)
    elif kind == "hardlink":
        os.link(store.path, store.home / "alias")
    elif kind == "symlink":
        saved = store.home / "saved"
        store.path.rename(saved)
        store.path.symlink_to(saved)
    else:
        saved = store.home / "saved"
        store.path.parent.rename(saved)
        store.path.parent.symlink_to(saved, target_is_directory=True)
    with pytest.raises(EndpointError):
        store.read("docker")
    with pytest.raises(EndpointError):
        store.publish("docker", web_port=18090, expected=previous)


def test_recorded_process_facts_must_match(store):
    store.publish("native", web_port=18088, runtime_port=13081, expected=None)
    store.verify_facts("native", web_port=18088, runtime_port=13081)
    with pytest.raises(EndpointError, match="endpoint_facts_mismatch"):
        store.verify_facts("native", web_port=8088, runtime_port=13081)
    with pytest.raises(EndpointError, match="endpoint_facts_mismatch"):
        store.verify_facts("docker", web_port=18088)


def test_port_candidates_prefer_free_and_reject_explicit_conflict():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        occupied = listener.getsockname()[1]
        listener.listen()
        with pytest.raises(EndpointError, match="endpoint_port_in_use"):
            select_port(occupied, explicit=True)
        selected = select_port(occupied, excluded=(occupied,))
        assert selected != occupied
    assert select_port(selected) == selected


def test_missing_read_has_no_side_effect(tmp_path):
    home = tmp_path / "absent"
    assert EndpointStore(home).read("native") is None
    assert not home.exists()


def test_strict_writer_does_not_repair_permissions(tmp_path):
    from research_workbench_entrypoint import runtime_mode

    folder = tmp_path / "private"
    folder.mkdir(mode=0o755)
    with pytest.raises(runtime_mode.RuntimeModeError):
        runtime_mode._atomic_write_posix(folder / "file", b"{}", None, strict_parent=True)
    assert folder.stat().st_mode & 0o777 == 0o755
    assert not (folder / "file").exists()


def test_publish_never_repairs_parent_changed_after_preflight(store, monkeypatch):
    previous = store.publish("docker", web_port=18089, expected=None)
    original_bytes = store.path.read_bytes()
    original_lock = store._lock._write_lock

    @contextmanager
    def change_mode_before_lock(**kwargs):
        store.path.parent.chmod(0o755)
        with original_lock(**kwargs):
            yield

    monkeypatch.setattr(store._lock, "_write_lock", change_mode_before_lock)
    with pytest.raises(EndpointError, match="endpoint_unsafe_path"):
        store.publish("docker", web_port=18090, expected=previous)
    assert store.path.parent.stat().st_mode & 0o777 == 0o755
    assert store.path.read_bytes() == original_bytes


def test_legacy_mode_store_keeps_default_parent_repair(store):
    from research_workbench_entrypoint.runtime_mode import RuntimeModeStore

    store.path.parent.mkdir(mode=0o755)
    mode_store = RuntimeModeStore(store.home)
    record = mode_store.write("native")
    assert record.mode == "native"
    assert store.path.parent.stat().st_mode & 0o777 == 0o700


def test_atomic_writer_rejects_post_publication_identical_replacement(tmp_path, monkeypatch):
    from research_workbench_entrypoint import runtime_mode

    folder = tmp_path / "private"
    folder.mkdir(mode=0o700)
    real_replace = os.replace

    def replace_then_substitute(source, target, **kwargs):
        real_replace(source, target, **kwargs)
        replacement = folder / "foreign"
        replacement.write_bytes(b"{}")
        replacement.chmod(0o600)
        real_replace(replacement, folder / "file")

    monkeypatch.setattr(os, "replace", replace_then_substitute)
    with pytest.raises(runtime_mode.RuntimeModeError, match="runtime_mode_changed"):
        runtime_mode._atomic_write_posix(folder / "file", b"{}", None, strict_parent=True)


def test_endpoint_restore_requires_exact_publication_and_preserves_other_mode(store):
    previous = store.publish("native", 48001, 48002, expected=None)
    docker = store.publish("docker", 48003, expected=None)
    pending = store.publish("native", 48004, 48005, expected=previous)
    restore = getattr(store, "restore", None)
    assert callable(restore), "endpoint rollback API missing"
    restored = restore("native", previous, expected=pending)
    assert (restored.web_port, restored.runtime_port) == (48001, 48002)
    assert restored.revision not in {previous.revision, pending.revision}
    assert store.read("docker") == docker
    with pytest.raises(EndpointError, match="endpoint_conflict"):
        restore("native", previous, expected=pending)


def test_endpoint_restore_can_remove_only_its_first_mode_publication(store):
    pending = store.publish("docker", 48003, expected=None)
    restore = getattr(store, "restore", None)
    assert callable(restore), "endpoint rollback API missing"
    assert restore("docker", None, expected=pending) is None
    assert store.read("docker") is None


def test_appearance_preferences_get_put_reset_and_validation(tmp_path):
    from fastapi.testclient import TestClient
    from test_api import NativeFixture

    from app.research_web.main import create_app
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    service = ResearchService(NativeFixture(), Store(tmp_path))
    with TestClient(create_app(service)) as client:
        initial = client.get("/api/research/appearance")
        assert initial.status_code == 200
        assert initial.json() == {
            "preferences": {
                "themePreference": "system",
                "glass": "frosted",
                "motion": "system",
                "density": "comfortable",
                "contrast": "standard",
                "fontScale": "default",
                "railMode": "standard",
            },
            "customized": False,
            "updated_at": None,
        }

        # Partial update persists atomically and merges with defaults
        updated = client.put(
            "/api/research/appearance",
            json={"themePreference": "dark", "glass": "clear", "railMode": "compact"},
        )
        assert updated.status_code == 200
        body = updated.json()
        assert body["customized"] is True
        assert body["updated_at"] is not None
        assert body["preferences"] == {
            "themePreference": "dark",
            "glass": "clear",
            "motion": "system",
            "density": "comfortable",
            "contrast": "standard",
            "fontScale": "default",
            "railMode": "compact",
        }

        # Invalid enum / unknown key / null / wrong type -> 422
        assert (
            client.put("/api/research/appearance", json={"themePreference": "neon"}).status_code
            == 422
        )
        assert client.put("/api/research/appearance", json={"unknownKey": "x"}).status_code == 422
        assert client.put("/api/research/appearance", json={"glass": None}).status_code == 422
        assert client.put("/api/research/appearance", json={"reset": "true"}).status_code == 422

        # Reset restores all 7 defaults and sets customized=False
        reset_resp = client.put("/api/research/appearance", json={"reset": True})
        assert reset_resp.status_code == 200
        assert reset_resp.json()["customized"] is False
        assert reset_resp.json()["preferences"] == initial.json()["preferences"]

    # Reload from disk preserves persisted record
    reloaded = Store(tmp_path).appearance_preferences()
    assert reloaded["customized"] is False
    assert reloaded["preferences"] == initial.json()["preferences"]


def test_runtime_refresh_diagnostics_and_tenant_blocking(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from test_api import NativeFixture

    from app.research_web.main import create_app
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    service = ResearchService(NativeFixture(), Store(tmp_path))
    snapshot_calls = []
    original_snapshot = service.local_integrations.snapshot

    def tracked_snapshot(*, persist=True):
        snapshot_calls.append(persist)
        return original_snapshot(persist=persist)

    monkeypatch.setattr(service.local_integrations, "snapshot", tracked_snapshot)

    with TestClient(create_app(service)) as client:
        denied = client.post("/api/research/runtime/refresh")
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "runtime_refresh_not_admitted"

        refreshed = client.post(
            "/api/research/runtime/refresh",
            headers={"X-Research-User-Action": "?1"},
        )
        assert refreshed.status_code == 200
        payload = refreshed.json()
        assert payload["ok"] is True
        assert payload["refreshed_at"]
        assert payload["runtime"]["connected"] is True
        assert payload["runtime"]["health_check_passed"] is True
        assert snapshot_calls

    # Tenant mode blocks /api/research/runtime/refresh fail-closed
    key_file = tmp_path / "gw.key"
    key_file.write_text("k" * 32, encoding="ascii")
    key_file.chmod(0o600)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    tenant_service = ResearchService(NativeFixture(), Store(tmp_path / "tenant"))
    with TestClient(create_app(tenant_service)) as tenant_client:
        blocked = tenant_client.post(
            "/api/research/runtime/refresh",
            headers={
                "X-RWB-Tenant-Gateway-Key": "k" * 32,
                "X-Research-User-Action": "?1",
            },
        )
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "server_capability_disabled"

        # Non-primary tenant blocks openai-compatible model profile writes with 403
        # when the gateway restricts custom models via X-RWB-Allow-Custom-Models: 0.
        compat_blocked = tenant_client.post(
            "/api/research/model-profiles",
            headers={
                "X-RWB-Tenant-Gateway-Key": "k" * 32,
                "X-Research-User-Action": "?1",
                "X-RWB-Allow-Custom-Models": "0",
            },
            json={
                "name": "Custom",
                "provider": "openai-compatible",
                "model": "gpt-6.2-sol",
                "base_url": "https://api.openai.com/v1",
                "credential_mode": "api_key",
            },
        )
        assert compat_blocked.status_code == 403
        assert compat_blocked.json()["error"]["code"] == "server_capability_disabled"

        # Without the restriction header, each tenant manages its own isolated model profiles.
        compat_allowed = tenant_client.post(
            "/api/research/model-profiles",
            headers={
                "X-RWB-Tenant-Gateway-Key": "k" * 32,
                "X-Research-User-Action": "?1",
            },
            json={
                "name": "Custom",
                "provider": "openai-compatible",
                "model": "gpt-6.2-sol",
                "base_url": "https://api.openai.com/v1",
                "credential_mode": "api_key",
            },
        )
        assert compat_allowed.status_code == 200

    # Primary multiuser admin backend (RWB_TENANT_PRIMARY=1) is exempted from official-only model policy
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    from app.research_web.tenant_policy import custom_model_providers_restricted

    assert custom_model_providers_restricted() is False
