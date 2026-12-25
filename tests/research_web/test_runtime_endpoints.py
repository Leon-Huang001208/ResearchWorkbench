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


@pytest.mark.parametrize("mode,runtime", [("native", 18088), ("docker", 13081), ("other", None)])
def test_invalid_mode_pair(store, mode, runtime):
    with pytest.raises(EndpointError):
        store.publish(mode, web_port=18088, runtime_port=runtime, expected=None)


def test_native_mode_allows_web_only_endpoint(store):
    published = store.publish("native", web_port=18088, runtime_port=None, expected=None)
    assert published.web_port == 18088
    assert published.runtime_port is None
    assert store.read("native") == published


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


def test_windows_acl_snapshot_accepts_private_standard_and_elevated_owners():
    from research_workbench_entrypoint._win_acl import (
        ACCESS_ALLOWED_ACE_TYPE,
        ACCESS_DENIED_ACE_TYPE,
        ADMINISTRATORS_SID,
        CREATOR_OWNER_SID,
        FILE_ALL_ACCESS,
        INHERIT_ONLY_ACE,
        SYSTEM_SID,
        WindowsAceFact,
        WindowsAclSnapshot,
        validate_acl_snapshot,
    )

    user_sid = "S-1-5-21-1000-2000-3000-1001"
    validate_acl_snapshot(
        WindowsAclSnapshot(
            owner_sid=user_sid,
            dacl_aces=(
                WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, user_sid, FILE_ALL_ACCESS),
                WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, SYSTEM_SID, FILE_ALL_ACCESS),
                WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, ADMINISTRATORS_SID, FILE_ALL_ACCESS),
                WindowsAceFact(
                    ACCESS_ALLOWED_ACE_TYPE,
                    CREATOR_OWNER_SID,
                    FILE_ALL_ACCESS,
                    INHERIT_ONLY_ACE,
                ),
                WindowsAceFact(ACCESS_DENIED_ACE_TYPE, "S-1-5-32-545", FILE_ALL_ACCESS),
            ),
        ),
        current_user_sid=user_sid,
        current_owner_sid=user_sid,
    )
    validate_acl_snapshot(
        WindowsAclSnapshot(
            owner_sid=ADMINISTRATORS_SID,
            dacl_aces=(
                WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, SYSTEM_SID, FILE_ALL_ACCESS),
                WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, ADMINISTRATORS_SID, FILE_ALL_ACCESS),
                WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, user_sid, FILE_ALL_ACCESS),
            ),
        ),
        current_user_sid=user_sid,
        current_owner_sid=ADMINISTRATORS_SID,
    )


@pytest.mark.parametrize(
    ("case", "expected_code"),
    [
        ("foreign_owner", "windows_acl_owner_mismatch"),
        ("null_dacl", "windows_acl_null_dacl"),
        ("everyone", "windows_acl_broad_trustee"),
        ("builtin_users", "windows_acl_broad_trustee"),
        ("authenticated_users", "windows_acl_broad_trustee"),
        ("creator_owner_effective", "windows_acl_broad_trustee"),
        ("unsupported_ace", "windows_acl_unsupported_ace"),
        ("missing_owner_allow", "windows_acl_owner_access_missing"),
    ],
)
def test_windows_acl_snapshot_fails_closed_on_unsafe_acls(case, expected_code):
    from research_workbench_entrypoint._win_acl import (
        ACCESS_ALLOWED_ACE_TYPE,
        ADMINISTRATORS_SID,
        CREATOR_OWNER_SID,
        FILE_ALL_ACCESS,
        INHERIT_ONLY_ACE,
        SYSTEM_SID,
        WindowsAceFact,
        WindowsAclError,
        WindowsAclSnapshot,
        validate_acl_snapshot,
    )

    user_sid = "S-1-5-21-1000-2000-3000-1001"
    base_aces = (
        WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, user_sid, FILE_ALL_ACCESS),
        WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, SYSTEM_SID, FILE_ALL_ACCESS),
        WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, ADMINISTRATORS_SID, FILE_ALL_ACCESS),
    )
    if case == "foreign_owner":
        snap = WindowsAclSnapshot("S-1-5-21-1000-2000-3000-9999", base_aces)
    elif case == "null_dacl":
        snap = WindowsAclSnapshot(user_sid, None)
    elif case == "everyone":
        snap = WindowsAclSnapshot(
            user_sid, (*base_aces, WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, "S-1-1-0", 0x120089))
        )
    elif case == "builtin_users":
        snap = WindowsAclSnapshot(
            user_sid,
            (*base_aces, WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, "S-1-5-32-545", 0x120089)),
        )
    elif case == "authenticated_users":
        snap = WindowsAclSnapshot(
            user_sid, (*base_aces, WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, "S-1-5-11", 0x120089))
        )
    elif case == "creator_owner_effective":
        snap = WindowsAclSnapshot(
            user_sid,
            (*base_aces, WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, CREATOR_OWNER_SID, 0x120089, 0)),
        )
    elif case == "unsupported_ace":
        snap = WindowsAclSnapshot(user_sid, (*base_aces, WindowsAceFact(9, user_sid, 0)))
    else:
        snap = WindowsAclSnapshot(
            user_sid,
            (
                WindowsAceFact(ACCESS_ALLOWED_ACE_TYPE, SYSTEM_SID, FILE_ALL_ACCESS),
                WindowsAceFact(
                    ACCESS_ALLOWED_ACE_TYPE, user_sid, FILE_ALL_ACCESS, INHERIT_ONLY_ACE
                ),
            ),
        )
    with pytest.raises(WindowsAclError, match=f"^{expected_code}$"):
        validate_acl_snapshot(snap, current_user_sid=user_sid, current_owner_sid=user_sid)


def test_endpoint_store_windows_round_trip_and_acl_fail_closed(tmp_path, monkeypatch):
    import sys
    from types import SimpleNamespace

    from research_workbench_entrypoint import runtime_endpoints, runtime_mode
    from research_workbench_entrypoint._win_acl import WindowsAclError

    home = tmp_path / "win-home"
    home.mkdir(mode=0o755)
    opened: list[int] = []
    closed: list[int] = []
    lock_descriptors: dict[int, int] = {}

    def create_file(_path, access, sharing, security, disposition, flags, template):
        if access == 0xC0000000:
            open_flags = os.O_RDWR | os.O_CREAT | os.O_EXCL if disposition == 1 else os.O_RDWR
            fd = os.open(str(_path), open_flags, 0o600)
            handle = len(opened) + 1
            opened.append(handle)
            lock_descriptors[handle] = fd
            return handle
        handle = len(opened) + 1
        opened.append(handle)
        return handle

    def transfer_handle(handle, _flags):
        closed.append(handle)
        return lock_descriptors.pop(handle)

    monkeypatch.setitem(
        sys.modules,
        "_winapi",
        SimpleNamespace(CreateFile=create_file, CloseHandle=closed.append),
    )
    monkeypatch.setitem(
        sys.modules,
        "msvcrt",
        SimpleNamespace(
            open_osfhandle=transfer_handle,
            LK_NBLCK=1,
            LK_UNLCK=0,
            locking=lambda *_args: None,
        ),
    )
    acl_state = {"fail": False}
    protected: list[tuple[object, bool]] = []

    def fake_validate(path, *, is_dir):
        if acl_state["fail"]:
            raise WindowsAclError("windows_acl_broad_trustee")

    def fake_protect(path, *, is_dir):
        if acl_state["fail"]:
            raise WindowsAclError("windows_acl_set_failed")
        protected.append((path, is_dir))

    store = EndpointStore(home)
    monkeypatch.setattr(runtime_mode._win_acl, "validate_windows_private_path", fake_validate)
    monkeypatch.setattr(runtime_mode._win_acl, "validate_windows_owner", fake_validate)
    monkeypatch.setattr(runtime_mode._win_acl, "protect_windows_private_path", fake_protect)
    monkeypatch.setattr(runtime_mode.os, "name", "nt")
    monkeypatch.setattr(runtime_endpoints.os, "name", "nt")

    assert store.read("native") is None
    first = store.publish("native", web_port=18088, runtime_port=13081, expected=None)
    assert store.read("native") == first
    second = store.publish("native", web_port=18090, runtime_port=13082, expected=first)
    assert store.read("native") == second
    restored = store.restore("native", first, expected=second)
    assert restored is not None and (restored.web_port, restored.runtime_port) == (18088, 13081)
    assert store.restore("native", None, expected=restored) is None
    assert store.read("native") is None
    assert any(is_dir for _, is_dir in protected)
    assert any(not is_dir for _, is_dir in protected)
    assert sorted(closed) == sorted(opened)

    acl_state["fail"] = True
    with pytest.raises(EndpointError, match="endpoint_unsafe_path"):
        store.read("native")
    with pytest.raises(EndpointError, match="endpoint_unsafe_path"):
        store.publish("native", web_port=18088, runtime_port=13081, expected=None)

    monkeypatch.setattr(runtime_endpoints.os, "name", "java")
    with pytest.raises(EndpointError, match="endpoint_platform_unverified"):
        store.read("native")
