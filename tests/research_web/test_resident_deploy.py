"""Unit and integration tests for F7-F9 immutable release-slot resident delivery."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.research_web.main import create_app
from app.research_web.multiuser import gateway as gateway_module
from app.research_web.multiuser import resident as multiuser_resident
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.resident_binding import LegacyBinding
from app.research_web.service_diagnostics import ServiceProbe
from app.research_web.service_manager import ServiceManagerError, WebServiceManager
from research_workbench_entrypoint.resident import admission as resident_admission
from research_workbench_entrypoint.resident import controller, deploy
from research_workbench_entrypoint.resident.evidence import UpdateBlocked


def _init_source_repo(tmp_path: Path) -> tuple[Path, str, str, str]:
    repo = tmp_path / "source_repo"
    repo.mkdir()
    (repo / "requirements").mkdir(parents=True)
    (repo / "requirements/web.lock").write_text(
        "requests==2.32.3 --hash=sha256:abc\n", encoding="utf-8"
    )
    (repo / "app/research_web").mkdir(parents=True)
    (repo / "app/research_web/main.py").write_text("app = object()\n", encoding="utf-8")
    (repo / ".gitignore").write_text(".rwb-release.json\n", encoding="utf-8")
    subprocess.run(["/usr/bin/git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        ["/usr/bin/git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True
    )
    subprocess.run(["/usr/bin/git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["/usr/bin/git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["/usr/bin/git", "-C", str(repo), "commit", "-q", "-m", "A"], check=True)
    sha_a = subprocess.check_output(
        ["/usr/bin/git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()

    (repo / "marker.txt").write_text("B\n", encoding="utf-8")
    subprocess.run(["/usr/bin/git", "-C", str(repo), "add", "marker.txt"], check=True)
    subprocess.run(["/usr/bin/git", "-C", str(repo), "commit", "-q", "-m", "B"], check=True)
    sha_b = subprocess.check_output(
        ["/usr/bin/git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()

    (repo / "requirements/web.lock").write_text(
        "requests==2.32.3 --hash=sha256:def\n", encoding="utf-8"
    )
    subprocess.run(["/usr/bin/git", "-C", str(repo), "add", "requirements/web.lock"], check=True)
    subprocess.run(["/usr/bin/git", "-C", str(repo), "commit", "-q", "-m", "B_lock"], check=True)
    sha_b_lock = subprocess.check_output(
        ["/usr/bin/git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()
    return repo, sha_a, sha_b, sha_b_lock


def _mock_staging_toolchain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> dict[str, list[str]]:
    py = Path(sys.executable)
    node = tmp_path / "fake-node"
    node.write_text("#!/bin/sh\necho v24.19.0\n", encoding="utf-8")
    node.chmod(0o755)
    monkeypatch.setattr(deploy, "_discover_python312", lambda preferred=None: py)
    monkeypatch.setattr(deploy, "_discover_node24", lambda home, service_cfg=None: node)
    monkeypatch.setattr(
        deploy, "_command_version", lambda path: "v24.19.0" if path == node else "3.12.13"
    )
    monkeypatch.setattr(deploy, "_seed_local_caches", lambda home: {})

    events: dict[str, list[str]] = {
        "full_installs": [],
        "shell_builds": [],
        "started": [],
        "stopped": [],
        "smoked": [],
    }

    class FakeInstaller:
        def __init__(self, *, project_root: Path, data_home: Path, **_kwargs: object) -> None:
            self.project_root = project_root.resolve()
            self.data_home = data_home

        def build_shell_assets(self) -> None:
            events["shell_builds"].append(self.project_root.name)
            from app.research_web import shell_assets

            component = self.project_root / "app/research_web"
            source = component / shell_assets.SHELL_FRONTEND
            if not source.is_dir():
                return
            assets = component / shell_assets.SHELL_ASSET_PATH
            assets.mkdir(parents=True, exist_ok=True)
            for name in shell_assets.SHELL_BUNDLE_FILES:
                (assets / name).write_text(f"/* {name} */\n", encoding="utf-8")
            manifest = shell_assets.shell_build_manifest(source, assets)
            (assets / shell_assets.SHELL_MANIFEST).write_text(
                json.dumps(manifest, sort_keys=True), encoding="utf-8"
            )

        def install_ai_news_dependencies(self) -> dict[str, str]:
            return {"state": "not_included"}

        def verify_cjpy_bundle(self) -> dict[str, str]:
            return {
                "version": deploy.CJPY_VERSION,
                "wheel": deploy.CJPY_WHEEL,
                "sha256": deploy.CJPY_SHA256,
            }

        def _python_subprocess_environment(self) -> dict[str, str]:
            return dict(os.environ)

        def prepare_environment(self) -> Path:
            venv = self.project_root / ".venv"
            (venv / "bin").mkdir(parents=True, exist_ok=True)
            env_py = venv / "bin/python"
            env_py.symlink_to(sys.executable)
            marker = {
                "schema_version": 1,
                "owner": "research-workbench-web-installer",
                "project_root_sha256": hashlib.sha256(str(self.project_root).encode()).hexdigest(),
                "python": "3.12.13",
                "created_at": "2026-12-02T00:00:00+00:00",
            }
            (venv / deploy.ENVIRONMENT_MARKER).write_text(json.dumps(marker), encoding="utf-8")
            return env_py

        def install_python_dependencies(self, _env_py: Path) -> dict[str, str]:
            events["full_installs"].append(self.project_root.name)
            return {
                "lock_sha256": deploy._sha256_file(self.project_root / "requirements/web.lock"),
                "cjpy_version": deploy.CJPY_VERSION,
                "cjpy_sha256": deploy.CJPY_SHA256,
            }

    import scripts.setup_web as setup_web_mod

    monkeypatch.setattr(setup_web_mod, "SetupWebInstaller", FakeInstaller)

    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        if isinstance(cmd, list) and len(cmd) >= 3 and cmd[1] == "-m" and cmd[2] == "pip":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if (
            isinstance(cmd, list)
            and len(cmd) >= 3
            and cmd[1] == "-B"
            and cmd[2] == "-c"
            and "multiuser.resident" in cmd[3]
        ):
            return subprocess.CompletedProcess(cmd, 0, "", "")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(deploy.subprocess, "run", fake_run)
    monkeypatch.setattr(
        deploy,
        "_stop_gateway",
        lambda home, g_port, *, no_launchd: events["stopped"].append(f"gw:{g_port}"),
    )
    monkeypatch.setattr(
        deploy,
        "_stop_web_and_runtime",
        lambda home, cands, w_port, r_port, node_bin: events["stopped"].append(f"web:{w_port}"),
    )
    monkeypatch.setattr(
        deploy,
        "_start_web_and_runtime",
        lambda home, slot, dsh, node_bin, w_port, r_port, sha: events["started"].append(
            f"web:{sha}"
        ),
    )
    monkeypatch.setattr(
        deploy,
        "_start_gateway",
        lambda home, cur, node_bin, g_port, origin, sha, *, no_launchd: events["started"].append(
            f"gw:{sha}"
        ),
    )
    monkeypatch.setattr(
        deploy,
        "_verify_deployed_live_smoke",
        lambda base_url, expected_revision, **_kwargs: (
            events["smoked"].append(f"smoke:{expected_revision}")
            or {
                "ok": True,
                "base_url": base_url,
                "revision": expected_revision,
                "request_id": "mock-req-0001",
            }
        ),
    )
    return events


def test_status_uninstalled_returns_falsy_fields(tmp_path: Path) -> None:
    import io
    from contextlib import redirect_stdout

    home = tmp_path / "rwb-home"
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = controller.main(["status", "--home", str(home), "--json"])
    assert rc == 0
    payload = json.loads(buf.getvalue())
    assert payload["status"] == "not_installed"
    assert not payload.get("active_release")
    assert not payload.get("current_revision")
    assert not payload.get("revision")


def test_deploy_rejects_invalid_ref_dirty_source_unsafe_dir_and_corrupt_journal(
    tmp_path: Path,
) -> None:
    repo, sha_a, _sha_b, _sha_b_lock = _init_source_repo(tmp_path)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)

    # Unsafe server dir permissions rejected before mutation
    (home / "server").mkdir(mode=0o755)
    with pytest.raises(RuntimeError, match="resident_directory_unsafe"):
        deploy.deploy(
            home,
            source=repo,
            ref=sha_a,
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
    os.chmod(home / "server", 0o700)

    # Invalid ref rejected cleanly
    with pytest.raises(UpdateBlocked, match="resident_invalid_ref"):
        deploy.deploy(
            home,
            source=repo,
            ref="refs/heads/does-not-exist",
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
    assert not (home / "current").exists()

    # Dirty source rejected cleanly
    (repo / "dirty.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(UpdateBlocked, match="resident_source_dirty"):
        deploy.deploy(
            home,
            source=repo,
            ref=sha_a,
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
    (repo / "dirty.txt").unlink()

    # Corrupt deploy-journal fails closed on both deploy and recover
    (home / "resident").mkdir(mode=0o700, exist_ok=True)
    (home / "resident/deploy-journal.json").write_text("{corrupt", encoding="utf-8")
    (home / "resident/deploy-journal.json").chmod(0o600)
    with pytest.raises(UpdateBlocked, match="resident_recovery_required"):
        deploy.deploy(
            home,
            source=repo,
            ref=sha_a,
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
    with pytest.raises(UpdateBlocked, match="resident_record_invalid"):
        deploy.recover(home, no_launchd=True)


def test_deploy_fast_reuse_full_rebuild_config_sync_and_pruning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, sha_a, sha_b, sha_b_lock = _init_source_repo(tmp_path)
    events = _mock_staging_toolchain(monkeypatch, tmp_path)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    deploy.load_or_init_service_config(
        home, web_port=48088, runtime_port=43081, gateway_port=48089, persist=True
    )

    res_a, rc_a = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc_a == 0 and res_a["venv_reused"] is False
    assert (home / "current").is_symlink()
    assert (home / "current").resolve().name.startswith(sha_a[:8])
    assert ((home / "current") / ".rwb-release.json").is_file()
    manifest = json.loads((home / "install/manifest.json").read_text(encoding="utf-8"))
    resident_json = json.loads((home / "server/resident.json").read_text(encoding="utf-8"))
    assert manifest["code_commit"] == sha_a
    assert resident_json["revision"] == sha_a
    assert "weknora_origin" not in resident_json
    assert "weknora_oauth_origin" not in resident_json

    # Deploy B (unchanged web.lock) -> fast reuse
    res_b, rc_b = deploy.deploy(
        home,
        source=repo,
        ref=sha_b,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc_b == 0 and res_b["venv_reused"] is True
    assert res_b["install_mode"] == "fast_reuse"
    assert (home / "current").resolve().name.startswith(sha_b[:8])
    assert (home / "previous").resolve().name.startswith(sha_a[:8])
    assert len(events["full_installs"]) == 1

    # Deploy B_lock (changed web.lock) -> full install
    res_bl, rc_bl = deploy.deploy(
        home,
        source=repo,
        ref=sha_b_lock,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
        keep_releases=2,
    )
    assert rc_bl == 0 and res_bl["venv_reused"] is False
    assert len(events["full_installs"]) == 2
    assert len([p for p in (home / "releases").iterdir() if p.is_dir()]) <= 2


def test_missing_gateway_child_preserves_services_and_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, sha_a, sha_b, sha_c = _init_source_repo(tmp_path)
    events = _mock_staging_toolchain(monkeypatch, tmp_path)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)

    def install(ref: str) -> None:
        _, rc = deploy.deploy(
            home,
            source=repo,
            ref=ref,
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
        assert rc == 0

    install(sha_a)
    install(sha_b)
    events["stopped"].clear()
    slot = (home / "current").resolve()
    owner = home / "server/users/test-user/state/owner.json"
    owner.parent.mkdir(parents=True)
    raw = b'{"user":"test-user","pids":[42]}'
    owner.write_bytes(raw)
    monkeypatch.setattr(deploy, "probe_process", lambda pid: SimpleNamespace(state="missing"))
    journal = home / "resident/deploy-journal.json"
    for action in (lambda: install(sha_c), lambda: deploy.rollback(home, no_launchd=True)):
        with pytest.raises(UpdateBlocked, match="resident_gateway_owner_unverified"):
            action()
        assert not journal.exists()
        assert (home / "current").resolve() == slot
    saved = json.dumps({"previous_release": str(slot), "previous_revision": sha_b})
    journal.write_text(saved, encoding="utf-8")
    assert deploy.status(home)["status"] == "recovery_required"
    with pytest.raises(UpdateBlocked, match="resident_gateway_owner_unverified"):
        deploy.recover(home, no_launchd=True)
    assert journal.read_text(encoding="utf-8") == saved
    assert not events["stopped"]
    assert owner.read_bytes() == raw


def test_gateway_preflight_is_read_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = tmp_path / "server/users/test-user/state/owner.json"
    owner.parent.mkdir(parents=True)
    monkeypatch.setattr(deploy, "probe_process", lambda pid: SimpleNamespace(state="alive"))
    owner.write_bytes(b'{"user":"test-user","pids":[42,43]}')
    deploy._check_gateway_children(tmp_path)
    monkeypatch.setattr(deploy, "probe_process", lambda pid: SimpleNamespace(state="inaccessible"))
    with pytest.raises(UpdateBlocked):
        deploy._check_gateway_children(tmp_path)
    for raw in (b"{}", b"invalid", b'{"user":"test-user","pids":[]}'):
        owner.write_bytes(raw)
        with pytest.raises(UpdateBlocked):
            deploy._check_gateway_children(tmp_path)
        assert owner.read_bytes() == raw


def test_deploy_busy_deferral_wait_timeout_auto_rollback_and_recover(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, sha_a, sha_b, _ = _init_source_repo(tmp_path)
    _mock_staging_toolchain(monkeypatch, tmp_path)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)

    _, rc_a = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc_a == 0

    # Mark busy in index.json -> deferred without --wait
    idx = home / "research-web/index.json"
    idx.parent.mkdir(parents=True, exist_ok=True)
    idx.write_text(
        json.dumps({"asset_history_jobs": {"j1": {"state": "running"}}}), encoding="utf-8"
    )
    res_def, rc_def = deploy.deploy(
        home,
        source=repo,
        ref=sha_b,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc_def == 0 and res_def["status"] == "deferred"
    assert (home / "current").resolve().name.startswith(sha_a[:8])

    # Busy with --wait & short timeout -> exit 1
    monkeypatch.setenv("RWB_RESIDENT_WAIT_TIMEOUT", "0.1")
    res_to, rc_to = deploy.deploy(
        home,
        source=repo,
        ref=sha_b,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
        wait=True,
    )
    assert rc_to == 1 and res_to["reason"] == "resident_wait_timeout"
    monkeypatch.delenv("RWB_RESIDENT_WAIT_TIMEOUT", raising=False)

    # Clear busy, inject Phase 2 cutover fault -> auto-rollback to A
    idx.write_text(
        json.dumps({"asset_history_jobs": {"j1": {"state": "completed"}}}), encoding="utf-8"
    )
    orig_start_gw = deploy._start_gateway

    def fail_on_b(home_arg, cur, node_bin, g_port, origin, sha, *, no_launchd):
        if sha == sha_b:
            raise UpdateBlocked("resident_gateway_health_failed")
        return orig_start_gw(home_arg, cur, node_bin, g_port, origin, sha, no_launchd=no_launchd)

    monkeypatch.setattr(deploy, "_start_gateway", fail_on_b)
    with pytest.raises(UpdateBlocked, match="resident_gateway_health_failed"):
        deploy.deploy(
            home,
            source=repo,
            ref=sha_b,
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
    assert (home / "current").resolve().name.startswith(sha_a[:8])
    assert not (home / "resident/deploy-journal.json").exists()
    assert (
        json.loads((home / "install/manifest.json").read_text(encoding="utf-8"))["code_commit"]
        == sha_a
    )

    # Clean recover -> noop
    rec_noop, rc_noop = deploy.recover(home, no_launchd=True)
    assert rc_noop == 0 and rec_noop["status"] == "noop"

    # Interrupted journal without snapshots -> recover restores A cleanly
    slot_a = (home / "current").resolve()
    (home / "resident/deploy-journal.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "phase": "switching",
                "previous_release": str(slot_a),
                "target_release": str(slot_a),
                "previous_revision": sha_a,
                "target_revision": sha_b,
            }
        ),
        encoding="utf-8",
    )
    (home / "resident/deploy-journal.json").chmod(0o600)
    rec_ok, rc_rec = deploy.recover(home, no_launchd=True)
    assert rc_rec == 0 and rec_ok["status"] == "rolled_back"
    assert not (home / "resident/deploy-journal.json").exists()
    assert not list(home.rglob("model-recovery.*.plist"))

    # Rollback without previous fails safely; after deploying B, rollback restores A
    with pytest.raises(UpdateBlocked, match="resident_no_previous_release"):
        deploy.rollback(home, no_launchd=True)
    monkeypatch.setattr(deploy, "_start_gateway", orig_start_gw)
    _, rc_b = deploy.deploy(
        home,
        source=repo,
        ref=sha_b,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc_b == 0
    assert (home / "current").resolve().name.startswith(sha_b[:8])
    rb_res, rc_rb = deploy.rollback(home, no_launchd=True)
    assert rc_rb == 0 and rb_res["status"] == "rolled_back"
    assert rb_res["revision"] == sha_a
    assert (home / "current").resolve().name.startswith(sha_a[:8])


def test_service_manager_release_checkout_and_active_restart_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    slot = home / "releases" / ("a" * 8 + "-20261202T000000Z")
    slot.mkdir(parents=True)
    (home / "resident").mkdir(mode=0o700)
    (home / "install").mkdir(mode=0o700)
    (home / "research-web").mkdir(mode=0o700)
    (home / "current").symlink_to(slot)
    rev = "a" * 40
    (slot / ".rwb-release.json").write_text(json.dumps({"revision": rev}), encoding="utf-8")
    (home / "install/manifest.json").write_text(
        json.dumps(
            {"schema_version": 1, "status": "installed", "code_commit": rev, "alphadesk_qa": True}
        ),
        encoding="utf-8",
    )
    (home / "resident/service.json").write_text(
        json.dumps({"schema_version": 1, "alphadesk_qa": True}), encoding="utf-8"
    )
    (home / "resident/service.json").chmod(0o600)
    py = tmp_path / "py"
    node = tmp_path / "node"
    py.touch()
    node.touch()

    mgr = WebServiceManager(
        project_root=slot,
        data_root=home / "research-web",
        python=str(py),
        node=str(node),
    )
    monkeypatch.delenv("RESEARCH_RESIDENT_HOME", raising=False)
    monkeypatch.delenv("RESEARCH_RESIDENT_REVISION", raising=False)

    # Active asset_history_jobs in index.json blocks non-force restart
    (home / "research-web/index.json").write_text(
        json.dumps({"asset_history_jobs": {"j1": {"state": "running"}}}), encoding="utf-8"
    )
    monkeypatch.setattr(mgr, "_require_installation_ready", lambda: {"ok": True, "issues": []})
    monkeypatch.setattr(
        mgr,
        "_service_probes",
        lambda: (
            ServiceProbe(
                "web", 48088, "valid", "alive", "owned", "listening", "ready", True, 99999, ()
            ),
        ),
    )
    with pytest.raises(ServiceManagerError) as err:
        mgr.restart(force=False, open_browser=False)
    assert err.value.code == "active_research"


def test_resident_endpoint_fallback_and_deploy_journal_admission(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / "resident").mkdir(mode=0o700)
    (home / "install").mkdir(mode=0o700)
    (home / "research-web").mkdir(mode=0o700)
    rev = "b" * 40
    (home / "resident/service.json").write_text(
        json.dumps({"schema_version": 1, "alphadesk_qa": True}), encoding="utf-8"
    )
    (home / "resident/service.json").chmod(0o600)
    (home / "install/manifest.json").write_text(
        json.dumps({"schema_version": 1, "status": "installed", "code_commit": rev}),
        encoding="utf-8",
    )
    monkeypatch.delenv("RESEARCH_RESIDENT_HOME", raising=False)
    monkeypatch.delenv("RESEARCH_RESIDENT_REVISION", raising=False)
    monkeypatch.setenv("RESEARCH_DATA_HOME", str(home / "research-web"))

    (home / "resident/deploy-journal.json").write_text(
        json.dumps({"phase": "switching"}), encoding="utf-8"
    )
    with (
        pytest.raises(resident_admission.MaintenanceBusy, match="resident_recovery_pending"),
        resident_admission.admission(),
    ):
        pass

    client = TestClient(create_app())
    resp = client.get("/api/research/resident")
    assert resp.status_code == 200
    body = resp.json()
    assert body["enabled"] is True
    assert body["maintenance"] is True
    assert body["revision"] == rev


def test_multiuser_legacy_binding_and_gateway_health_revision(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    slot = home / "releases" / ("c" * 8 + "-20261202T000000Z")
    for d in (
        home,
        home / "resident",
        home / "install",
        home / "research-web",
        home / "server",
        slot,
    ):
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
    (home / "current").symlink_to(slot)
    rev = subprocess.check_output(
        ["/usr/bin/git", "-C", str(Path(__file__).resolve().parents[2]), "rev-parse", "HEAD"],
        text=True,
    ).strip()
    (slot / ".rwb-release.json").write_text(json.dumps({"revision": rev}), encoding="utf-8")
    (home / "resident/service.json").write_text(
        json.dumps(
            {"schema_version": 1, "ports": {"web": 48088, "runtime": 43081, "gateway": 48089}}
        ),
        encoding="utf-8",
    )
    (home / "resident/service.json").chmod(0o600)
    (home / "install/manifest.json").write_text(
        json.dumps({"schema_version": 1, "status": "installed", "code_commit": rev}),
        encoding="utf-8",
    )
    (home / "install/manifest.json").chmod(0o600)

    binding = LegacyBinding.discover(home, "00000000-0000-4000-8000-000000000001")
    assert binding.project == slot
    assert binding.web_port == 48088
    assert binding.runtime_port == 43081

    # Fallback RuntimePool health exposes revision & deploy_journal_path fences with 503
    accounts = AccountStore(home / "server")
    journal = home / "resident/deploy-journal.json"

    async def _close():
        return None

    pool = SimpleNamespace(
        deploy_journal_path=journal,
        config=SimpleNamespace(service_only=False),
        close=_close,
    )
    monkeypatch.setattr(multiuser_resident, "verify_local_checkout", lambda *a: None)
    app = gateway_module.create_gateway(
        accounts, pool, origin="http://127.0.0.1:48089", mcp_enabled=False
    )
    with TestClient(app, base_url="http://127.0.0.1:48089") as client:
        h1 = client.get("/api/server/health")
        assert h1.status_code == 200
        assert h1.json().get("revision")
        journal.write_text("{}", encoding="utf-8")
        r_fenced = client.get("/api/server/users")
        assert r_fenced.status_code == 503
        assert r_fenced.json()["error"]["code"] == "server_maintenance"


@pytest.mark.asyncio
async def test_automation_service_start_does_not_deadlock_without_resident_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from app.research_web.automation.service import AutomationService

    monkeypatch.delenv("RESEARCH_RESIDENT_HOME", raising=False)

    for case in ("journal", "dangling_symlink", "admission_lock"):
        home = tmp_path / case
        data_root = home / "research-web"
        resident_dir = home / "resident"
        data_root.mkdir(parents=True)
        resident_dir.mkdir(mode=0o700, parents=True)
        monkeypatch.setenv("RESEARCH_DATA_HOME", str(data_root))

        store = SimpleNamespace(
            root=data_root,
            data={"automations": {}, "automation_runs": {}, "delivery_channels": {}},
            save=lambda: None,
        )
        svc = AutomationService(store, scheduler=False)

        if case == "journal":
            (resident_dir / "deploy-journal.json").write_text(
                json.dumps({"phase": "switching"}), encoding="utf-8"
            )
            await asyncio.wait_for(svc.start(), timeout=2.0)
            assert "resident-startup-tick" in svc.tasks
            await svc.close()
        elif case == "dangling_symlink":
            (resident_dir / "deploy-journal.json").symlink_to(resident_dir / "missing-target.json")
            await asyncio.wait_for(svc.start(), timeout=2.0)
            assert "resident-startup-tick" in svc.tasks
            await svc.close()
        else:
            with resident_admission.file_lock(resident_dir, "admission.lock", exclusive=True):
                await asyncio.wait_for(svc.start(), timeout=2.0)
                assert "resident-startup-tick" in svc.tasks
                await svc.close()


def test_service_manager_rejects_unsafe_credentials_dir_and_uses_real_home_keychain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import stat

    from app.research_web.service_manager import ProcessSpec

    home = tmp_path / "sb_mgr"
    data_root = home / "research-web"
    for d in (home, data_root, home / "resident", home / "install", home / "logs"):
        d.mkdir(mode=0o700, parents=True)
    (home / "resident/service.json").write_text(
        json.dumps({"schema_version": 1, "alphadesk_qa": False}), encoding="utf-8"
    )
    (home / "resident/service.json").chmod(0o600)
    (home / "install/manifest.json").write_text(
        json.dumps({"schema_version": 1, "status": "installed", "code_commit": "a" * 40}),
        encoding="utf-8",
    )
    py = tmp_path / "py"
    node = tmp_path / "node"
    py.touch()
    node.touch()

    mgr = WebServiceManager(
        project_root=tmp_path,
        data_root=data_root,
        python=str(py),
        node=str(node),
        web_port=48088,
        runtime_port=43081,
    )
    proc = ProcessSpec(
        role="web",
        port=48088,
        command=(str(py), "-m", "uvicorn"),
        signature=("web",),
    )

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
    monkeypatch.setattr(mgr, "_real_user_home", lambda: tmp_path / "real_home")

    # 1. Pre-existing 0o755 credentials/ must fail closed without chmodding to 0o700
    cred_dir = home / "credentials"
    cred_dir.mkdir(mode=0o755)
    cred_dir.chmod(0o755)
    with pytest.raises(ServiceManagerError) as err_755:
        mgr._spawn_owned_process(proc)
    assert err_755.value.code == "credential_directory_unsafe"
    assert stat.S_IMODE(cred_dir.lstat().st_mode) == 0o755
    cred_dir.rmdir()

    # 2. Pre-existing symlinked credentials/ must fail closed without chmodding target
    sym_target = tmp_path / "sym_target_755"
    sym_target.mkdir(mode=0o755)
    sym_target.chmod(0o755)
    cred_dir.symlink_to(sym_target)
    with pytest.raises(ServiceManagerError) as err_sym:
        mgr._spawn_owned_process(proc)
    assert err_sym.value.code == "credential_directory_unsafe"
    assert stat.S_IMODE(sym_target.lstat().st_mode) == 0o755
    cred_dir.unlink()

    # 3. Live home with real_home/Library/Keychains keeps macOS Keychain even when HOME is overridden
    real_home = tmp_path / "real_home_live"
    live_home = real_home / ".research-workbench"
    live_data = live_home / "research-web"
    for d in (
        real_home / "Library/Keychains",
        live_home,
        live_data,
        live_home / "resident",
        live_home / "install",
        live_home / "logs",
    ):
        d.mkdir(mode=0o700, parents=True)
    (live_home / "resident/service.json").write_text(
        json.dumps({"schema_version": 1, "alphadesk_qa": False}), encoding="utf-8"
    )
    (live_home / "resident/service.json").chmod(0o600)
    live_mgr = WebServiceManager(
        project_root=tmp_path,
        data_root=live_data,
        python=str(py),
        node=str(node),
        web_port=48088,
        runtime_port=43081,
    )
    monkeypatch.setattr(live_mgr, "_real_user_home", lambda: real_home)
    monkeypatch.setenv("HOME", str(tmp_path / "override_home_without_keychains"))
    captured_env: dict[str, str] = {}

    def fake_popen(_cmd, *, env, **_kwargs):
        captured_env.update(env)
        raise RuntimeError("stop_before_exec")

    import app.research_web.service_manager as sm_mod

    monkeypatch.setattr(sm_mod.subprocess, "Popen", fake_popen)
    with pytest.raises(RuntimeError, match="stop_before_exec"):
        live_mgr._spawn_owned_process(proc)
    assert "RESEARCH_CREDENTIAL_HOME" not in captured_env


@pytest.mark.parametrize("subdir", ["credentials", "runtime", "toolchain"])
def test_validate_home_tree_rejects_unsafe_subdirs_before_persisting_service_json(
    tmp_path: Path, subdir: str
) -> None:
    repo, sha_a, _sha_b, _ = _init_source_repo(tmp_path)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    unsafe = home / subdir
    unsafe.mkdir(mode=0o755)
    unsafe.chmod(0o755)

    with pytest.raises(RuntimeError, match="resident_directory_unsafe"):
        deploy.deploy(
            home,
            source=repo,
            ref=sha_a,
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
    assert not (home / "resident" / "service.json").exists()


def test_is_resident_busy_detail_fails_closed_on_malformed_index_and_mismatch(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    (home / "research-web").mkdir(parents=True)
    idx_path = home / "research-web" / "index.json"

    # Symlinked index.json -> busy (fail closed)
    target = tmp_path / "real_idx.json"
    target.write_text(json.dumps({"automation_runs": {}, "asset_history_jobs": {}}))
    idx_path.symlink_to(target)
    assert deploy._is_resident_busy_detail(home, 48088, 43081) == (True, False)
    idx_path.unlink()

    # Non-dict JSON, non-dict sections, non-dict rows, and state != status mismatch
    for payload in (
        ["not", "a", "dict"],
        {"automation_runs": ["bad"]},
        {"automation_runs": None},
        {"automation_runs": {"r1": "bad-row"}},
        {"asset_history_jobs": ["bad"]},
        {"asset_history_jobs": None},
        {"asset_history_jobs": {"j1": {"state": "completed", "status": "running"}}},
    ):
        idx_path.write_text(json.dumps(payload), encoding="utf-8")
        assert deploy._is_resident_busy_detail(home, 48088, 43081) == (True, False)


def test_controller_fresh_home_tilde_and_refused_rollback_state_and_wait_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import stat
    from contextlib import redirect_stdout

    repo, sha_a, sha_b, _ = _init_source_repo(tmp_path)
    _mock_staging_toolchain(monkeypatch, tmp_path)

    # 1. Fresh non-existent --home via recover creates 0o700 home cleanly
    fresh_rec = tmp_path / "fresh_rec_home"
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc_rec = controller.main(["recover", "--home", str(fresh_rec), "--no-launchd", "--json"])
    assert rc_rec == 0
    assert json.loads(buf.getvalue())["status"] == "noop"
    assert stat.S_IMODE(fresh_rec.lstat().st_mode) == 0o700

    # 2. Tilde --home expands to HOME rather than literal ./~ in CWD
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    buf_dep = io.StringIO()
    with redirect_stdout(buf_dep):
        rc_dep = controller.main(
            [
                "deploy",
                "--home",
                "~/tilde_sb",
                "--source",
                str(repo),
                "--ref",
                sha_a,
                "--web-port",
                "48088",
                "--runtime-port",
                "43081",
                "--gateway-port",
                "48089",
                "--no-launchd",
                "--allow-unpushed",
                "--json",
            ]
        )
    assert rc_dep == 0
    assert not (tmp_path / "~").exists()
    tilde_home = tmp_path / "tilde_sb"
    assert stat.S_IMODE(tilde_home.lstat().st_mode) == 0o700
    assert json.loads((tilde_home / "resident/state.json").read_text())["status"] == "ready"

    # 3. Cleanly refused slot-mode rollback does NOT overwrite healthy state.json to "blocked"
    buf_rb_refused = io.StringIO()
    with redirect_stdout(buf_rb_refused):
        rc_rb_refused = controller.main(
            ["rollback", "--home", str(tilde_home), "--no-launchd", "--json"]
        )
    assert rc_rb_refused == 1
    assert json.loads(buf_rb_refused.getvalue())["reason"] == "resident_no_previous_release"
    assert json.loads((tilde_home / "resident/state.json").read_text())["status"] == "ready"

    # 4. Deploy B, test rollback --wait timeout -> deferred exit 1
    _, rc_b = deploy.deploy(
        tilde_home,
        source=repo,
        ref=sha_b,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc_b == 0
    idx = tilde_home / "research-web/index.json"
    idx.parent.mkdir(parents=True, exist_ok=True)
    idx.write_text(
        json.dumps({"asset_history_jobs": {"j1": {"state": "running"}}}), encoding="utf-8"
    )
    monkeypatch.setenv("RWB_RESIDENT_WAIT_TIMEOUT", "0.1")
    res_to, rc_to = deploy.rollback(tilde_home, no_launchd=True, wait=True)
    assert rc_to == 1
    assert res_to["status"] == "deferred"
    assert res_to["reason"] == "resident_wait_timeout"
    monkeypatch.delenv("RWB_RESIDENT_WAIT_TIMEOUT", raising=False)

    # 5. Rollback startup failure inside admission.lock restores old_current cleanly
    idx.write_text(
        json.dumps({"asset_history_jobs": {"j1": {"state": "completed"}}}), encoding="utf-8"
    )
    orig_start_gw = deploy._start_gateway

    def fail_on_a(home_arg, cur, node_bin, g_port, origin, sha, *, no_launchd):
        if sha == sha_a:
            raise UpdateBlocked("resident_gateway_health_failed")
        return orig_start_gw(home_arg, cur, node_bin, g_port, origin, sha, no_launchd=no_launchd)

    monkeypatch.setattr(deploy, "_start_gateway", fail_on_a)
    with pytest.raises(UpdateBlocked, match="resident_gateway_health_failed"):
        deploy.rollback(tilde_home, no_launchd=True)
    assert (tilde_home / "current").resolve().name.startswith(sha_b[:8])
    assert (tilde_home / "previous").resolve().name.startswith(sha_a[:8])
    assert not (tilde_home / "resident/deploy-journal.json").exists()


def test_multiuser_resident_cleared_weknora_origin_does_not_fallback_to_resident_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import platform

    from app.research_web.multiuser import __main__ as cli_mod

    home = tmp_path / "home"
    server_root = home / "server"
    resident_dir = home / "resident"
    project_dir = tmp_path / "project"
    for d in (home, server_root, resident_dir, project_dir):
        d.mkdir(mode=0o700, parents=True)

    rev = "d" * 40
    (resident_dir / "service.json").write_text(
        json.dumps(
            {
                "schema_version": 1,
                "weknora_origin": "",
                "mcp_readonly_enabled": False,
                "ports": {"web": 48088, "runtime": 43081, "gateway": 48089},
            }
        ),
        encoding="utf-8",
    )
    (resident_dir / "service.json").chmod(0o600)
    (server_root / "resident.json").write_text(
        json.dumps(
            {
                "version": 1,
                "revision": rev,
                "project": str(project_dir),
                "port": 48089,
                "origin": "http://127.0.0.1:48089",
                "source": str(tmp_path / "dsh"),
                "node": "node",
                "weknora_origin": "http://127.0.0.1:19999",
                "mcp_readonly_enabled": False,
                "service_only": False,
                "alphadesk_qa": False,
                "binding": {
                    "schema": "legacy-v1",
                    "home": str(home),
                    "primary_user_id": "00000000-0000-4000-8000-000000000001",
                    "revision": rev,
                    "web_port": 48088,
                    "runtime_port": 43081,
                    "project": str(project_dir),
                    "project_identity": [1, 1],
                    "data_identity": [1, 1],
                },
            }
        ),
        encoding="utf-8",
    )
    (server_root / "resident.json").chmod(0o600)
    (resident_dir / "config.json").write_text(json.dumps({"node": "node"}), encoding="utf-8")
    (resident_dir / "config.json").chmod(0o600)
    AccountStore(server_root)

    monkeypatch.delenv("RESEARCH_WEKNORA_ORIGIN", raising=False)
    monkeypatch.setattr(platform, "system", lambda: "Darwin")
    monkeypatch.setattr(cli_mod, "PROJECT", project_dir)
    monkeypatch.setattr(multiuser_resident, "gateway_relocation_pending", lambda _r: False)
    monkeypatch.setattr(multiuser_resident, "verify_local_checkout", lambda *a: None)

    import app.research_web.multiuser.resident_binding as rb_mod
    import app.research_web.multiuser.resident_boot as rboot_mod
    import app.research_web.multiuser.runtime as rt_mod

    async def _noop_close():
        return None

    monkeypatch.setattr(
        rb_mod.LegacyBinding,
        "from_config",
        classmethod(lambda cls, c: SimpleNamespace(home=home, primary_user_id="u1")),
    )
    monkeypatch.setattr(rt_mod, "RuntimePool", lambda *_a, **_k: SimpleNamespace(close=_noop_close))
    monkeypatch.setattr(gateway_module, "create_gateway", lambda *_a, **_k: object())
    monkeypatch.setattr(
        rb_mod,
        "AttachedPool",
        lambda *_a, **_k: SimpleNamespace(
            close=_noop_close, maintenance_path=None, deployment_path=None, deploy_journal_path=None
        ),
    )
    monkeypatch.setattr(rboot_mod, "boot_identity", lambda: "boot-1")
    monkeypatch.setattr(rboot_mod, "retire_previous_boot", lambda **_k: None)

    import uvicorn

    monkeypatch.setattr(uvicorn, "run", lambda *_a, **_k: None)

    class _NoopCtx:
        def __init__(self, *_a, **_k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(cli_mod, "_server_context", _NoopCtx)
    monkeypatch.setattr(
        cli_mod,
        "_configured_capacity",
        lambda *_a, **_k: SimpleNamespace(max_additional_instances=2),
    )

    rc = multiuser_resident.run(server_root)
    assert rc == 0
    assert "RESEARCH_WEKNORA_ORIGIN" not in os.environ


def test_service_manager_web_research_active_read_only_and_restart_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "mgr_home"
    data_root = home / "research-web"
    for d in (home, data_root, home / "resident", home / "install", home / "logs"):
        d.mkdir(mode=0o700, parents=True)
    py = tmp_path / "py"
    node = tmp_path / "node"
    py.touch()
    node.touch()

    mgr = WebServiceManager(
        project_root=tmp_path,
        data_root=data_root,
        python=str(py),
        node=str(node),
        web_port=48088,
        runtime_port=43081,
    )
    closed_probe = ServiceProbe(
        role="web",
        port=48088,
        state="missing",
        process="missing",
        ownership="unknown",
        port_state="closed",
        protocol="not_run",
        ready=False,
        pid=None,
        issues=(),
    )
    idx_path = data_root / "index.json"

    # 1. Symlinked and dangling symlinked index.json -> True (fail closed)
    real_idx = tmp_path / "real_index.json"
    real_idx.write_text(json.dumps({"automation_runs": {}, "asset_history_jobs": {}}))
    idx_path.symlink_to(real_idx)
    assert mgr._web_research_active_read_only(closed_probe) is True
    idx_path.unlink()

    idx_path.symlink_to(tmp_path / "missing_index.json")
    assert mgr._web_research_active_read_only(closed_probe) is True
    idx_path.unlink()

    # 2. Non-regular index.json (directory) -> True
    idx_path.mkdir()
    assert mgr._web_research_active_read_only(closed_probe) is True
    idx_path.rmdir()

    # 3. Malformed JSON payloads & state != status mismatch -> True
    malformed_payloads: list[object] = [
        ["bad"],
        {"automation_runs": ["bad"]},
        {"automation_runs": None},
        {"automation_runs": {"r1": "bad"}},
        {"asset_history_jobs": ["bad"]},
        {"asset_history_jobs": None},
        {"asset_history_jobs": {"j1": "bad"}},
        {"asset_history_jobs": {"j1": {"state": "completed", "status": "running"}}},
    ]
    for payload in malformed_payloads:
        idx_path.write_text(json.dumps(payload), encoding="utf-8")
        assert mgr._web_research_active_read_only(closed_probe) is True

    # 4. Valid idle index.json with closed web probe -> False
    idx_path.write_text(
        json.dumps(
            {
                "automation_runs": {"r1": {"research_status": "completed"}},
                "asset_history_jobs": {"j1": {"state": "completed", "status": "completed"}},
            }
        ),
        encoding="utf-8",
    )
    assert mgr._web_research_active_read_only(closed_probe) is False

    # 5. restart(force=False) refuses with ServiceManagerError(code="active_research") on malformed index
    web_probe = ServiceProbe(
        role="web",
        port=48088,
        state="owned_unhealthy",
        process="running",
        ownership="owned",
        port_state="closed",
        protocol="not_run",
        ready=False,
        pid=202,
        issues=(),
    )
    monkeypatch.setattr(mgr, "_require_installation_ready", lambda: {"ok": True, "issues": []})
    monkeypatch.setattr(mgr, "_prepare_private_directories", lambda: None)
    monkeypatch.setattr(mgr, "_service_probes", lambda: (web_probe,))
    monkeypatch.setattr(mgr, "_probe_stop_action", lambda _p: "stop")
    monkeypatch.setattr(mgr, "_is_owned_alive", lambda _p: True)
    monkeypatch.setattr(mgr, "_stop_locked", lambda: pytest.fail("restart must not stop when busy"))

    for payload in (
        ["bad"],
        {"automation_runs": ["bad"]},
        {"asset_history_jobs": ["bad"]},
        {"automation_runs": {"r1": "bad"}},
        {"asset_history_jobs": {"j1": {"state": "completed", "status": "running"}}},
    ):
        idx_path.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ServiceManagerError) as exc_info:
            mgr.restart(force=False, open_browser=False)
        assert exc_info.value.code == "active_research"
        assert exc_info.value.role == "web"

    idx_path.unlink()
    idx_path.symlink_to(real_idx)
    with pytest.raises(ServiceManagerError) as sym_exc:
        mgr.restart(force=False, open_browser=False)
    assert sym_exc.value.code == "active_research"
    assert sym_exc.value.role == "web"


def test_resident_status_index_lstat_and_automation_runs_fail_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.research_web.datahub import providers_cjpy, providers_wind_api, worker_activity

    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: {"active": False})
    monkeypatch.setattr(worker_activity, "active_futures", lambda: ())
    monkeypatch.setattr(
        worker_activity,
        "activity_witness",
        lambda: {"tinysoft": {"running": False, "cleanup_unconfirmed": False}},
    )

    def _make_app(index_path: Path | None, mem_data: dict[str, object]) -> object:
        app = create_app()
        app.state.research = SimpleNamespace(
            running={},
            approvals={},
            questions={},
            source_requests={},
            event_timeline=SimpleNamespace(active=False),
            event_collection=SimpleNamespace(active=False),
            studies=SimpleNamespace(active=False),
            event_inputs=SimpleNamespace(active=False),
            store=SimpleNamespace(data=mem_data, index=index_path),
            market=SimpleNamespace(activity_witness=lambda: {"active": False}),
            report_workflows=SimpleNamespace(
                catalog=SimpleNamespace(data={"runs": {}}),
                runtime=SimpleNamespace(tasks={}),
            ),
            asset_workspace=SimpleNamespace(directory=SimpleNamespace(active=False), tasks={}),
            datahub=SimpleNamespace(tasks={}, storage_runner=None, directory_tasks=set()),
        )
        return app

    # 1. Valid symlink to idle index.json -> active is None (unknown disk index)
    real_idx = tmp_path / "real_index.json"
    real_idx.write_text(json.dumps({"automation_runs": {}, "asset_history_jobs": {}}))
    sym_idx = tmp_path / "sym_index.json"
    sym_idx.symlink_to(real_idx)
    body = TestClient(_make_app(sym_idx, {})).get("/api/research/resident").json()
    assert body["active"] is None
    assert body["activity_witness"]["checks"]["automation_runs"] is None
    assert body["activity_witness"]["checks"]["history_jobs"] is None

    # 2. Dangling symlink at store.index -> active is None (not False!)
    dangling_idx = tmp_path / "dangling_index.json"
    dangling_idx.symlink_to(tmp_path / "missing.json")
    body = TestClient(_make_app(dangling_idx, {})).get("/api/research/resident").json()
    assert body["active"] is None
    assert body["activity_witness"]["checks"]["automation_runs"] is None

    # 3. Directory at store.index -> active is None
    dir_idx = tmp_path / "dir_index.json"
    dir_idx.mkdir()
    body = TestClient(_make_app(dir_idx, {})).get("/api/research/resident").json()
    assert body["active"] is None
    assert body["activity_witness"]["checks"]["automation_runs"] is None

    # 4. Non-dict automation_runs row in memory -> active is True
    body = (
        TestClient(_make_app(None, {"automation_runs": {"r1": "corrupt-row"}}))
        .get("/api/research/resident")
        .json()
    )
    assert body["active"] is True
    assert body["activity_witness"]["checks"]["automation_runs"] is True

    # 5. Non-dict automation_runs row on disk -> active is True
    bad_disk_idx = tmp_path / "bad_disk_index.json"
    bad_disk_idx.write_text(json.dumps({"automation_runs": {"r1": "corrupt-row"}}))
    body = TestClient(_make_app(bad_disk_idx, {})).get("/api/research/resident").json()
    assert body["active"] is True
    assert body["activity_witness"]["checks"]["automation_runs"] is True

    # 6. Valid idle memory + valid idle regular index.json -> active is False
    body = (
        TestClient(
            _make_app(
                real_idx,
                {
                    "automation_runs": {"r1": {"research_status": "completed"}},
                    "asset_history_jobs": {},
                },
            )
        )
        .get("/api/research/resident")
        .json()
    )
    assert body["active"] is False
    assert body["activity_witness"]["checks"]["automation_runs"] is False


def test_deploy_is_resident_busy_detail_dangling_current_and_restore_dsh_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from research_workbench_entrypoint.web_contract import ListenerFact

    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    (home / "research-web").mkdir(mode=0o700)

    def _listener(port: int) -> ListenerFact:
        if port == 43081:
            return ListenerFact(state="listening", pids=(99999,), issue=None)
        return ListenerFact(state="closed", pids=(), issue=None)

    monkeypatch.setattr(deploy, "listener_pids", _listener)

    # 1. Dangling `current` symlink with listening runtime -> fail closed (True, False)
    current = home / "current"
    current.symlink_to(tmp_path / "missing-slot")
    assert deploy._is_resident_busy_detail(home, 48088, 43081) == (True, False)
    current.unlink()

    # 2. Valid `current` slot directory missing `.venv/bin/python` -> fail closed (True, False)
    slot = home / "releases" / "slot-a"
    slot.mkdir(parents=True)
    current.symlink_to(slot)
    assert deploy._is_resident_busy_detail(home, 48088, 43081) == (True, False)

    # 3. `_restore_snapshot_or_reconstruct()` returns (None, node_bin) without DSH staging
    node = tmp_path / "fake-node"
    node.write_text("#!/bin/sh\necho v24.19.0\n", encoding="utf-8")
    node.chmod(0o755)
    monkeypatch.setattr(deploy, "_discover_node24", lambda _h, _cfg=None: node)

    journal_snapshot = {
        "manifest_snapshot": {"schema_version": 1},
        "resident_snapshot": {"version": 1},
    }
    dsh_source, restored_node = deploy._restore_snapshot_or_reconstruct(
        home, slot, "a" * 40, journal_snapshot, {}, 48088, 43081, 48089
    )
    assert dsh_source is None
    assert restored_node == node


def test_transient_datahub_startup_probe_classification_and_web_restart_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    transient_datahub = {
        "active": True,
        "activity_witness": {
            "schema": "resident-activity-v1",
            "checks": {
                "research_tasks": False,
                "automation_runs": False,
                "history_jobs": False,
                "sdk_aggregate": False,
                "datahub_tasks": True,
            },
            "sources": {
                "tinysoft": {"running": False, "cleanup_unconfirmed": False},
                "wind": {"running": False, "cleanup_unconfirmed": False},
                "baostock": {"running": False, "cleanup_unconfirmed": False},
            },
        },
    }
    assert deploy._is_transient_public_probe_only(transient_datahub) is True
    assert WebServiceManager._is_transient_startup_probe(transient_datahub) is True

    # Non-public source or real research/automation activity must NEVER be treated as transient
    wind_busy = {
        "active": True,
        "activity_witness": {
            "schema": "resident-activity-v1",
            "checks": {"sdk_aggregate": True, "datahub_tasks": True},
            "sources": {"wind": {"running": True, "cleanup_unconfirmed": False}},
        },
    }
    assert deploy._is_transient_public_probe_only(wind_busy) is False
    assert WebServiceManager._is_transient_startup_probe(wind_busy) is False

    research_busy = {
        "active": True,
        "activity_witness": {
            "schema": "resident-activity-v1",
            "checks": {"research_tasks": True, "datahub_tasks": True},
            "sources": {},
        },
    }
    assert deploy._is_transient_public_probe_only(research_busy) is False
    assert WebServiceManager._is_transient_startup_probe(research_busy) is False

    # _web_research_active_read_only waits briefly when startup datahub_tasks settles to False
    home = tmp_path / "mgr_wait_home"
    data_root = home / "research-web"
    for d in (home, data_root, home / "run", home / "resident", home / "install", home / "logs"):
        d.mkdir(mode=0o700, parents=True)
    (home / "run/web.json").write_text("{}", encoding="utf-8")
    py = tmp_path / "py"
    node = tmp_path / "node"
    py.touch()
    node.touch()
    mgr = WebServiceManager(
        project_root=tmp_path,
        data_root=data_root,
        python=str(py),
        node=str(node),
        web_port=48088,
        runtime_port=43081,
    )
    listening_probe = ServiceProbe(
        role="web",
        port=48088,
        state="ready",
        process="running",
        ownership="owned",
        port_state="listening",
        protocol="http_health",
        ready=True,
        pid=202,
        issues=(),
    )
    responses = iter([transient_datahub, {"active": False}])
    monkeypatch.setattr(mgr, "_json_request", lambda *_a, **_kw: next(responses))
    monkeypatch.setattr("app.research_web.service_manager.time.sleep", lambda _s: None)
    assert mgr._web_research_active_read_only(listening_probe) is False

    # Non-transient busy fails closed immediately
    monkeypatch.setattr(mgr, "_json_request", lambda *_a, **_kw: research_busy)
    assert mgr._web_research_active_read_only(listening_probe) is True


def test_deploy_builds_shell_assets_and_reports_shell_frontend_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.research_web import shell_assets

    repo, sha_a, sha_b, _ = _init_source_repo(tmp_path)
    source_ui = repo / "app/research_web" / shell_assets.SHELL_FRONTEND
    (source_ui / "src").mkdir(parents=True)
    (source_ui / "package.json").write_text('{"name":"rwb-ui-shell"}', encoding="utf-8")
    (source_ui / "package-lock.json").write_text('{"lockfileVersion":3}', encoding="utf-8")
    (source_ui / "src/entry.tsx").write_text("export const v = 1;\n", encoding="utf-8")
    subprocess.run(["/usr/bin/git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["/usr/bin/git", "-C", str(repo), "commit", "-q", "-m", "shell-ui"], check=True)
    sha_shell = subprocess.check_output(
        ["/usr/bin/git", "-C", str(repo), "rev-parse", "HEAD"], text=True
    ).strip()

    events = _mock_staging_toolchain(monkeypatch, tmp_path)
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    deploy.load_or_init_service_config(
        home, web_port=48088, runtime_port=43081, gateway_port=48089, persist=True
    )

    res, rc = deploy.deploy(
        home,
        source=repo,
        ref=sha_shell,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc == 0
    assert res["revision"] == sha_shell
    assert len(events["shell_builds"]) == 1
    current_component = (home / "current/app/research_web").resolve()
    assert (
        current_component / shell_assets.SHELL_ASSET_PATH / shell_assets.SHELL_MANIFEST
    ).is_file()
    assert shell_assets.shell_assets_diagnostic(current_component) == {
        "status": "assets_ready",
        "assets_ready": True,
    }
    monkeypatch.setattr(
        shell_assets,
        "distribution",
        lambda _name: SimpleNamespace(locate_file=lambda _: tmp_path / "missing-wheel-assets"),
    )
    mgr = WebServiceManager(
        project_root=(home / "current").resolve(),
        data_root=home / "research-web",
        python=sys.executable,
        node=str(tmp_path / "fake-node"),
        web_port=48088,
        runtime_port=43081,
    )
    assert mgr.doctor()["shell_frontend"] == {
        "status": "assets_ready",
        "assets_ready": True,
    }

    # Legacy installer lacking build_shell_assets remains compatible
    import scripts.setup_web as setup_web_mod

    monkeypatch.delattr(setup_web_mod.SetupWebInstaller, "build_shell_assets", raising=False)
    res_legacy, rc_legacy = deploy.deploy(
        home,
        source=repo,
        ref=sha_b,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert rc_legacy == 0 and res_legacy["revision"] == sha_b
    assert len(events["shell_builds"]) == 1
    assert sha_a != sha_shell


def test_restore_snapshot_refreshes_st_dev_across_reboot_only_when_inode_matches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    slot = home / "releases" / "slot-prev"
    data_root = home / "research-web"
    slot.mkdir(parents=True)
    data_root.mkdir(parents=True)
    node = tmp_path / "fake-node"
    node.write_text("#!/bin/sh\necho v24.19.0\n", encoding="utf-8")
    node.chmod(0o755)
    monkeypatch.setattr(deploy, "_discover_node24", lambda _h, _cfg=None: node)

    slot_st = slot.lstat()
    data_st = data_root.lstat()
    stale_dev = slot_st.st_dev + 999

    # 1. Matching inode + changed st_dev -> refreshed to current st_dev without mutating input
    journal_same_ino = {
        "manifest_snapshot": {"schema_version": 1},
        "resident_snapshot": {
            "version": 1,
            "binding": {
                "home": str(home),
                "project": str(slot),
                "project_identity": [stale_dev, slot_st.st_ino],
                "data_identity": [stale_dev, data_st.st_ino],
            },
        },
    }
    deploy._restore_snapshot_or_reconstruct(
        home, slot, "a" * 40, journal_same_ino, {}, 48088, 43081, 48089
    )
    written = json.loads((home / "server" / "resident.json").read_text(encoding="utf-8"))
    assert written["binding"]["project_identity"] == [slot_st.st_dev, slot_st.st_ino]
    assert written["binding"]["data_identity"] == [data_st.st_dev, data_st.st_ino]
    assert journal_same_ino["resident_snapshot"]["binding"]["project_identity"][0] == stale_dev

    # 1b. binding.project pointing to home/current also matches prev_slot
    refreshed_cur = deploy._refresh_snapshot_binding_devices(
        home,
        slot,
        {
            "version": 1,
            "binding": {
                "home": str(home),
                "project": str(home / "current"),
                "project_identity": [stale_dev, slot_st.st_ino],
                "data_identity": [stale_dev, data_st.st_ino],
            },
        },
    )
    assert refreshed_cur["binding"]["project_identity"] == [slot_st.st_dev, slot_st.st_ino]

    # 2. Mismatched inode -> MUST NOT refresh (stays stale so downstream fails closed)
    journal_diff_ino = {
        "manifest_snapshot": {"schema_version": 1},
        "resident_snapshot": {
            "version": 1,
            "binding": {
                "home": str(home),
                "project": str(slot),
                "project_identity": [stale_dev, slot_st.st_ino + 1],
                "data_identity": [stale_dev, data_st.st_ino + 1],
            },
        },
    }
    deploy._restore_snapshot_or_reconstruct(
        home, slot, "a" * 40, journal_diff_ino, {}, 48088, 43081, 48089
    )
    written_bad = json.loads((home / "server" / "resident.json").read_text(encoding="utf-8"))
    assert written_bad["binding"]["project_identity"] == [stale_dev, slot_st.st_ino + 1]
    assert written_bad["binding"]["data_identity"] == [stale_dev, data_st.st_ino + 1]

    # 3. Symlinked data_root -> MUST NOT refresh
    symlink_home = tmp_path / "sym-home"
    sym_slot = symlink_home / "releases" / "slot-prev"
    sym_slot.mkdir(parents=True)
    (symlink_home / "research-web").symlink_to(data_root)
    journal_sym = {
        "manifest_snapshot": {"schema_version": 1},
        "resident_snapshot": {
            "version": 1,
            "binding": {
                "home": str(symlink_home),
                "project": str(sym_slot),
                "project_identity": [stale_dev, sym_slot.lstat().st_ino],
                "data_identity": [stale_dev, data_st.st_ino],
            },
        },
    }
    deploy._restore_snapshot_or_reconstruct(
        symlink_home, sym_slot, "a" * 40, journal_sym, {}, 48088, 43081, 48089
    )
    written_sym = json.loads(
        (symlink_home / "server" / "resident.json").read_text(encoding="utf-8")
    )
    assert written_sym["binding"]["data_identity"] == [stale_dev, data_st.st_ino]

    # 4. Unhashable/mismatched binding fields, bool/non-positive identity, and relative paths fail closed
    malformed = {
        "version": 1,
        "binding": {
            "home": ["not-a-str"],
            "project": {"unhashable": True},
            "project_identity": [True, slot_st.st_ino],
            "data_identity": [0, data_st.st_ino],
        },
    }
    out_malformed = deploy._refresh_snapshot_binding_devices(home, slot, malformed)
    assert out_malformed == malformed

    monkeypatch.chdir(tmp_path)
    rel_slot = Path("home/releases/slot-prev")
    rel_snap = {
        "version": 1,
        "binding": {
            "home": str(home),
            "project": str(rel_slot),
            "project_identity": [stale_dev, slot_st.st_ino],
            "data_identity": [stale_dev, data_st.st_ino],
        },
    }
    out_rel = deploy._refresh_snapshot_binding_devices(home, rel_slot, rel_snap)
    assert out_rel["binding"]["project_identity"] == [stale_dev, slot_st.st_ino]


def test_openbb_python_persistence_launchagent_status_doctor_and_tenant_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import plistlib

    from app.research_web.multiuser.runtime import RuntimeConfig, RuntimePool

    home = tmp_path / "rwb-home"
    home.mkdir(mode=0o700)
    monkeypatch.delenv("RWB_OPENBB_PYTHON", raising=False)

    # 1. Default init writes empty openbb_python (never hardcodes host paths)
    cfg_default = deploy.load_or_init_service_config(home, persist=True)
    assert cfg_default["openbb_python"] == ""
    saved = json.loads((home / "resident" / deploy.SERVICE_CONFIG_FILE).read_text(encoding="utf-8"))
    assert saved["openbb_python"] == ""

    # 2. Invalid openbb_python fails closed (relative, missing, non-executable, control chars, DEL, non-str, ~unknownuser)
    non_exec = tmp_path / "not-exec"
    non_exec.write_text("#!/bin/sh\n", encoding="utf-8")
    non_exec.chmod(0o600)
    for bad in (
        "relative/python",
        str(tmp_path / "missing-py"),
        str(non_exec),
        "/bin/sh\n",
        "/bin/sh\x7f",
        "~rwb_no_such_user_xyz_99999/python",
        123,
    ):
        with pytest.raises(UpdateBlocked, match="resident_openbb_python_invalid"):
            deploy.load_or_init_service_config(home, openbb_python=bad, persist=True)  # type: ignore[arg-type]

    # 3. Explicit executable persists via --openbb-python and survives subsequent env-free reads
    fake_openbb = tmp_path / "fake-openbb-python"
    fake_openbb.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_openbb.chmod(0o755)
    cfg_set = deploy.load_or_init_service_config(home, openbb_python=str(fake_openbb), persist=True)
    assert cfg_set["openbb_python"] == str(fake_openbb)
    cfg_reload = deploy.load_or_init_service_config(home, persist=True)
    assert cfg_reload["openbb_python"] == str(fake_openbb)

    # 4. Env RWB_OPENBB_PYTHON also persists during persist=True deploy
    fake_openbb_2 = tmp_path / "fake-openbb-python-2"
    fake_openbb_2.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_openbb_2.chmod(0o755)
    monkeypatch.setenv("RWB_OPENBB_PYTHON", str(fake_openbb_2))
    cfg_env = deploy.load_or_init_service_config(home, persist=True)
    assert cfg_env["openbb_python"] == str(fake_openbb_2)
    monkeypatch.delenv("RWB_OPENBB_PYTHON", raising=False)

    # 5. _start_web_and_runtime & _start_gateway (both launchd plist and no_launchd) inject RWB_OPENBB_PYTHON
    slot = home / "releases" / "slot-openbb"
    (slot / ".venv/bin").mkdir(parents=True)
    slot_py = slot / ".venv/bin/python"
    slot_py.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    slot_py.chmod(0o755)
    (slot / deploy.RELEASE_META_FILE).write_text(
        json.dumps({"revision": "a" * 40}), encoding="utf-8"
    )
    (home / "current").symlink_to(slot)
    (home / "research-web").mkdir(mode=0o700)
    (home / "server").mkdir(mode=0o700)
    (home / "server" / "accounts.sqlite3").write_bytes(b"")
    fake_node = tmp_path / "fake-node"
    fake_node.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_node.chmod(0o755)

    captured_web_envs: list[dict[str, str]] = []
    captured_popen_envs: list[dict[str, str]] = []

    def fake_run(cmd, **kwargs):
        if kwargs.get("env") and cmd[0] == str(slot_py):
            captured_web_envs.append(dict(kwargs["env"]))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def fake_popen(cmd, **kwargs):
        captured_popen_envs.append(dict(kwargs.get("env") or {}))
        return SimpleNamespace(pid=99999)

    monkeypatch.setattr(deploy.subprocess, "run", fake_run)
    monkeypatch.setattr(deploy.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(
        deploy,
        "_http_get_json",
        lambda port, path, **kw: (200, {"status": "ready", "revision": "a" * 40}),
    )
    deploy._start_web_and_runtime(home, slot, tmp_path, fake_node, 48088, 43081, "a" * 40)
    assert captured_web_envs[-1]["RWB_OPENBB_PYTHON"] == str(fake_openbb_2)

    # no_launchd gateway injection from resident/service.json
    deploy._start_gateway(
        home,
        home / "current",
        fake_node,
        48089,
        "http://127.0.0.1:48089",
        "a" * 40,
        no_launchd=True,
    )
    assert captured_popen_envs[-1]["RWB_OPENBB_PYTHON"] == str(fake_openbb_2)

    # launchd plist persistence (reads automatically from resident/service.json)
    fake_user_home = tmp_path / "user-home"
    fake_user_home.mkdir(mode=0o700)
    monkeypatch.setattr(deploy.Path, "home", classmethod(lambda cls: fake_user_home))
    deploy._start_gateway(
        home,
        home / "current",
        fake_node,
        48089,
        "http://127.0.0.1:48089",
        "a" * 40,
        no_launchd=False,
    )
    plist_path = fake_user_home / "Library/LaunchAgents" / f"{deploy.GATEWAY_LABEL}.plist"
    plist_data = plistlib.loads(plist_path.read_bytes())
    assert plist_data["EnvironmentVariables"]["RWB_OPENBB_PYTHON"] == str(fake_openbb_2)

    # 6. deploy.status reports openbb_python_configured / openbb_python_ready
    st = deploy.status(home, web_port=48088, runtime_port=43081, gateway_port=48089)
    assert st["openbb_python_configured"] is True
    assert st["openbb_python_ready"] is True

    # 7. WebServiceManager.doctor reports path-free openbb_runtime from resident/service.json, env, and safe on bad/symlink inputs
    mgr = WebServiceManager(
        project_root=slot,
        data_root=home / "research-web",
        python=str(slot_py),
        node=str(fake_node),
        web_port=48088,
        runtime_port=43081,
    )
    ob_diag = mgr._openbb_diagnostic()
    assert ob_diag == {"configured": True, "ready": True, "source": "resident_config"}
    assert str(fake_openbb_2) not in json.dumps(ob_diag)

    monkeypatch.setenv("RWB_OPENBB_PYTHON", "~rwb_no_such_user_xyz_99999/python")
    assert mgr._openbb_diagnostic() == {"configured": True, "ready": False, "source": "env"}
    monkeypatch.setenv("RWB_OPENBB_PYTHON", f"{fake_openbb_2}\n")
    assert mgr._openbb_diagnostic() == {"configured": True, "ready": False, "source": "env"}
    monkeypatch.setenv("RWB_OPENBB_PYTHON", str(fake_openbb))
    assert mgr._openbb_diagnostic() == {"configured": True, "ready": True, "source": "env"}

    # 8. Explicit clear with "" takes precedence even while RWB_OPENBB_PYTHON is in os.environ,
    #    and strips RWB_OPENBB_PYTHON from no_launchd env AND LaunchAgent plist
    cfg_cleared = deploy.load_or_init_service_config(home, openbb_python="", persist=True)
    assert cfg_cleared["openbb_python"] == ""
    deploy._start_gateway(
        home,
        home / "current",
        fake_node,
        48089,
        "http://127.0.0.1:48089",
        "a" * 40,
        no_launchd=True,
    )
    assert "RWB_OPENBB_PYTHON" not in captured_popen_envs[-1]
    deploy._start_gateway(
        home,
        home / "current",
        fake_node,
        48089,
        "http://127.0.0.1:48089",
        "a" * 40,
        no_launchd=False,
    )
    plist_cleared = plistlib.loads(plist_path.read_bytes())
    assert "RWB_OPENBB_PYTHON" not in plist_cleared["EnvironmentVariables"]
    monkeypatch.delenv("RWB_OPENBB_PYTHON", raising=False)
    assert mgr._openbb_diagnostic() == {"configured": False, "ready": False, "source": "none"}

    # Symlinked resident/service.json is rejected by read_private_json -> none/not ready
    sym_home = tmp_path / "sym-openbb-home"
    (sym_home / "resident").mkdir(parents=True, mode=0o700)
    (sym_home / "research-web").mkdir(mode=0o700)
    outside_cfg = tmp_path / "outside-service.json"
    outside_cfg.write_text(
        json.dumps({"schema_version": 1, "openbb_python": str(fake_openbb)}), encoding="utf-8"
    )
    (sym_home / "resident" / deploy.SERVICE_CONFIG_FILE).symlink_to(outside_cfg)
    sym_mgr = WebServiceManager(
        project_root=slot,
        data_root=sym_home / "research-web",
        python=str(slot_py),
        node=str(fake_node),
        web_port=48088,
        runtime_port=43081,
    )
    assert sym_mgr._openbb_diagnostic() == {"configured": False, "ready": False, "source": "none"}

    # 9. RuntimePool._environment passes RWB_OPENBB_PYTHON ONLY to primary tenant
    pool = RuntimePool(
        RuntimeConfig(
            root=tmp_path / "server",
            project=slot,
            python=str(slot_py),
            node=str(fake_node),
            source=tmp_path,
            service_only=False,
        )
    )
    monkeypatch.setenv("RWB_OPENBB_PYTHON", str(fake_openbb_2))
    env_secondary = pool._environment(tmp_path / "u2", tmp_path / "s2", 49088, 49081)
    env_primary = pool._environment(tmp_path / "u1", tmp_path / "s1", 49088, 49081, is_primary=True)
    assert "RWB_OPENBB_PYTHON" not in env_secondary
    assert env_primary["RWB_OPENBB_PYTHON"] == str(fake_openbb_2)

    # 10. CLI parser accepts --openbb-python
    parsed = controller._build_parser().parse_args(
        ["deploy", "--source", str(tmp_path), "--openbb-python", str(fake_openbb_2)]
    )
    assert parsed.openbb_python == str(fake_openbb_2)


def test_deploy_openbb_deferred_retry_and_auto_rollback_preserve_service_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, sha_a, _sha_b, _ = _init_source_repo(tmp_path)
    _mock_staging_toolchain(monkeypatch, tmp_path)
    monkeypatch.delenv("RWB_OPENBB_PYTHON", raising=False)
    home = tmp_path / "deploy-home"

    openbb_v1 = tmp_path / "openbb-v1"
    openbb_v1.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    openbb_v1.chmod(0o755)
    openbb_v2 = tmp_path / "openbb-v2"
    openbb_v2.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    openbb_v2.chmod(0o755)

    # Initial deploy without openbb_python
    res0, code0 = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert code0 == 0 and res0["ok"] is True
    cfg_path = home / "resident" / deploy.SERVICE_CONFIG_FILE
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["openbb_python"] == ""

    # Deferred same-SHA deploy with openbb_v1 MUST NOT mutate service.json before cutover
    monkeypatch.setattr(
        deploy, "_http_get_json", lambda port, path, **kw: (200, {"revision": sha_a})
    )
    monkeypatch.setattr(deploy, "_is_resident_busy_detail", lambda *_a, **_k: (True, False))
    res_def, code_def = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        openbb_python=str(openbb_v1),
        no_launchd=True,
        allow_unpushed=True,
    )
    assert code_def == 0 and res_def["status"] == "deferred"
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["openbb_python"] == ""

    # Retry once idle: MUST NOT short-circuit unchanged=True; MUST persist openbb_v1
    monkeypatch.setattr(deploy, "_is_resident_busy_detail", lambda *_a, **_k: (False, False))
    res_retry, code_retry = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        openbb_python=str(openbb_v1),
        no_launchd=True,
        allow_unpushed=True,
    )
    assert code_retry == 0 and res_retry["ok"] is True and not res_retry.get("unchanged")
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["openbb_python"] == str(openbb_v1)

    # Subsequent same-SHA deploy with unchanged openbb_v1 short-circuits cleanly
    res_same, code_same = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert code_same == 0 and res_same.get("unchanged") is True

    # Phase 2 cutover failure when changing to openbb_v2 -> auto-rollback restores openbb_v1 in service.json
    start_calls: list[str] = []

    def fail_first_start(*args, **kwargs):
        current_saved = json.loads(cfg_path.read_text(encoding="utf-8"))["openbb_python"]
        start_calls.append(current_saved)
        if len(start_calls) == 1:
            raise UpdateBlocked("resident_web_health_failed")

    monkeypatch.setattr(deploy, "_start_web_and_runtime", fail_first_start)
    with pytest.raises(UpdateBlocked, match="resident_web_health_failed"):
        deploy.deploy(
            home,
            source=repo,
            ref=sha_a,
            web_port=48088,
            runtime_port=43081,
            gateway_port=48089,
            openbb_python=str(openbb_v2),
            no_launchd=True,
            allow_unpushed=True,
        )
    assert start_calls == [str(openbb_v2), str(openbb_v1)]
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["openbb_python"] == str(openbb_v1)


def test_resident_local_data_read_persists_plist_runtime_and_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import plistlib

    from app.research_web.multiuser.runtime import RuntimeConfig, RuntimePool
    from research_workbench_entrypoint.resident import controller

    real_start_gateway = deploy._start_gateway
    repo, sha_a, _sha_b, _ = _init_source_repo(tmp_path)
    _mock_staging_toolchain(monkeypatch, tmp_path)
    monkeypatch.delenv("RWB_LOCAL_DATA_READ_ENABLED", raising=False)
    home = tmp_path / "local-read-home"

    # 1. Default deploy keeps local_data_read_enabled=False
    res0, code0 = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert code0 == 0 and res0["ok"] is True
    cfg_path = home / "resident" / deploy.SERVICE_CONFIG_FILE
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["local_data_read_enabled"] is False
    assert deploy.status(home)["local_data_read_enabled"] is False

    # 2. Enabling local_data_read_enabled on same SHA does NOT short-circuit and persists True
    res1, code1 = deploy.deploy(
        home,
        source=repo,
        ref=sha_a,
        web_port=48088,
        runtime_port=43081,
        gateway_port=48089,
        local_data_read_enabled=True,
        no_launchd=True,
        allow_unpushed=True,
    )
    assert code1 == 0 and res1["ok"] is True and not res1.get("unchanged")
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["local_data_read_enabled"] is True
    assert deploy.status(home)["local_data_read_enabled"] is True

    # 3. LaunchAgent plist receives RWB_LOCAL_DATA_READ_ENABLED="1"
    fake_user_home = tmp_path / "user-home"
    (fake_user_home / "Library/LaunchAgents").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_user_home))
    (home / "server").mkdir(parents=True, exist_ok=True)
    (home / "server" / "accounts.sqlite3").write_bytes(b"")
    monkeypatch.setattr(
        deploy.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    monkeypatch.setattr(
        deploy,
        "_http_get_json",
        lambda port, path, **kw: (200, {"status": "ready", "revision": sha_a}),
    )
    node_bin = tmp_path / "node-bin"
    node_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    node_bin.chmod(0o755)
    real_start_gateway(
        home,
        home / "current",
        node_bin,
        48089,
        "http://127.0.0.1:48089",
        sha_a,
        no_launchd=False,
    )
    plist_file = fake_user_home / "Library/LaunchAgents" / f"{deploy.GATEWAY_LABEL}.plist"
    plist_data = plistlib.loads(plist_file.read_bytes())
    assert plist_data["EnvironmentVariables"]["RWB_LOCAL_DATA_READ_ENABLED"] == "1"

    # 4. multiuser runtime passes RWB_LOCAL_DATA_READ_ENABLED only to primary tenant
    pool_root = tmp_path / "pool-root"
    pool_root.mkdir(mode=0o700)
    pool = RuntimePool(
        RuntimeConfig(
            root=pool_root,
            project=tmp_path,
            source=tmp_path,
            python=sys.executable,
            node=str(node_bin),
            primary_user_id="primary-user",
        )
    )
    tenant_root = pool_root / "users" / "u1" / "research-web"
    tenant_state = tenant_root / "runtime"
    monkeypatch.setenv("RWB_LOCAL_DATA_READ_ENABLED", "1")
    env_primary = pool._environment(tenant_root, tenant_state, 48088, 43081, is_primary=True)
    env_other = pool._environment(tenant_root, tenant_state, 48088, 43081, is_primary=False)
    assert env_primary.get("RWB_LOCAL_DATA_READ_ENABLED") == "1"
    assert "RWB_LOCAL_DATA_READ_ENABLED" not in env_other

    # 5. CLI parser supports --local-data-read / --no-local-data-read / omitted (None)
    p_default = controller._build_parser().parse_args(["deploy", "--source", str(tmp_path)])
    p_on = controller._build_parser().parse_args(
        ["deploy", "--source", str(tmp_path), "--local-data-read"]
    )
    p_off = controller._build_parser().parse_args(
        ["deploy", "--source", str(tmp_path), "--no-local-data-read"]
    )
    assert p_default.local_data_read is None
    assert p_on.local_data_read is True
    assert p_off.local_data_read is False


def test_shell_node_modules_cache_reuses_matching_lock_isolates_cache_and_falls_back(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    node_version = "v24.19.0"

    def _make_slot(name: str, lock_body: str) -> Path:
        slot = tmp_path / name
        ui = slot / "app" / "research_web" / "ui_frontend"
        ui.mkdir(parents=True)
        (ui / "package.json").write_text('{"name":"shell-ui"}\n', encoding="utf-8")
        (ui / "package-lock.json").write_text(lock_body, encoding="utf-8")
        return slot

    class _StubShellInstaller:
        def __init__(
            self,
            slot: Path,
            *,
            mutate_workspace_nm: bool = False,
            fail_first_build_if_cached: bool = False,
        ) -> None:
            self.slot = slot
            self.mutate_workspace_nm = mutate_workspace_nm
            self.fail_first_build_if_cached = fail_first_build_if_cached
            self.ci_calls = 0
            self.build_calls = 0
            self.seen_markers: list[str] = []

        def _run_checked(
            self,
            command: list[str],
            *,
            cwd: Path,
            failure_code: str,
            timeout: int,
            environment: dict[str, str] | None = None,
        ) -> None:
            del timeout, environment
            if failure_code == "shell_dependency_install_failed":
                self.ci_calls += 1
                nm = cwd / "node_modules" / "demo-pkg"
                nm.mkdir(parents=True, exist_ok=True)
                (nm / "marker.txt").write_text(f"fresh-install-{self.ci_calls}", encoding="utf-8")
                return
            if failure_code == "shell_frontend_build_failed":
                self.build_calls += 1
                marker_path = cwd / "node_modules" / "demo-pkg" / "marker.txt"
                marker = marker_path.read_text(encoding="utf-8")
                self.seen_markers.append(marker)
                if self.fail_first_build_if_cached and marker == "corrupted-cache":
                    raise RuntimeError("shell_frontend_build_failed")
                if self.mutate_workspace_nm:
                    marker_path.write_text("workspace-mutated", encoding="utf-8")
                return
            raise AssertionError(f"unexpected failure_code={failure_code}")

        def build_shell_assets(self) -> None:
            source = self.slot / "app" / "research_web" / "ui_frontend"
            workspace = self.slot / ".tmp-shell-ws"
            workspace.mkdir(parents=True, exist_ok=True)
            for name in ("package.json", "package-lock.json"):
                (workspace / name).write_bytes((source / name).read_bytes())
            self._run_checked(
                ["node", "npm-cli.js", "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                cwd=workspace,
                failure_code="shell_dependency_install_failed",
                timeout=240,
            )
            self._run_checked(
                ["node", "npm-cli.js", "--ignore-scripts", "run", "build"],
                cwd=workspace,
                failure_code="shell_frontend_build_failed",
                timeout=180,
            )

    lock_v1 = '{"lockfileVersion": 3, "version": "1.0.0"}\n'
    lock_v2 = '{"lockfileVersion": 3, "version": "2.0.0"}\n'
    lock_v1_sha = hashlib.sha256(lock_v1.encode("utf-8")).hexdigest()
    lock_v2_sha = hashlib.sha256(lock_v2.encode("utf-8")).hexdigest()

    # 1. Cold miss: runs npm ci and populates isolated cache keyed by package-lock.json SHA-256
    slot1 = _make_slot("slot-1", lock_v1)
    inst1 = _StubShellInstaller(slot1)
    reused1 = deploy._build_shell_assets_with_cache(home, slot1, inst1, node_version=node_version)
    assert reused1 is False
    assert inst1.ci_calls == 1 and inst1.build_calls == 1
    cache_v1 = home / "runtime" / deploy.SHELL_NODE_MODULES_CACHE_DIR / lock_v1_sha
    assert (cache_v1 / "node_modules" / "demo-pkg" / "marker.txt").read_text(
        encoding="utf-8"
    ) == "fresh-install-1"

    # 2. Warm hit: skips npm ci, copies into workspace, and workspace mutation NEVER mutates shared cache
    slot2 = _make_slot("slot-2", lock_v1)
    inst2 = _StubShellInstaller(slot2, mutate_workspace_nm=True)
    reused2 = deploy._build_shell_assets_with_cache(home, slot2, inst2, node_version=node_version)
    assert reused2 is True
    assert inst2.ci_calls == 0 and inst2.build_calls == 1
    assert inst2.seen_markers == ["fresh-install-1"]
    assert (cache_v1 / "node_modules" / "demo-pkg" / "marker.txt").read_text(
        encoding="utf-8"
    ) == "fresh-install-1"

    # 3. Lockfile hash mismatch: misses v1 cache, runs npm ci, stores under v2 SHA-256
    slot3 = _make_slot("slot-3", lock_v2)
    inst3 = _StubShellInstaller(slot3)
    reused3 = deploy._build_shell_assets_with_cache(home, slot3, inst3, node_version=node_version)
    assert reused3 is False
    assert inst3.ci_calls == 1 and inst3.build_calls == 1
    cache_v2 = home / "runtime" / deploy.SHELL_NODE_MODULES_CACHE_DIR / lock_v2_sha
    assert (cache_v2 / "node_modules" / "demo-pkg" / "marker.txt").is_file()

    # 4. Corrupt cached node_modules causing build failure -> invalidates cache and falls back cleanly to npm ci
    (cache_v1 / "node_modules" / "demo-pkg" / "marker.txt").write_text(
        "corrupted-cache", encoding="utf-8"
    )
    slot4 = _make_slot("slot-4", lock_v1)
    inst4 = _StubShellInstaller(slot4, fail_first_build_if_cached=True)
    reused4 = deploy._build_shell_assets_with_cache(home, slot4, inst4, node_version=node_version)
    assert reused4 is False
    assert inst4.ci_calls == 1 and inst4.build_calls == 2
    assert inst4.seen_markers == ["corrupted-cache", "fresh-install-1"]
    assert (cache_v1 / "node_modules" / "demo-pkg" / "marker.txt").read_text(
        encoding="utf-8"
    ) == "fresh-install-1"


def test_clone_source_slot_timeout_config_loose_object_warning_and_timeout_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    repo, _sha_a, _sha_b, _sha_b_lock = _init_source_repo(tmp_path)
    slot = tmp_path / "slot"

    # 1. Default clone timeout is 300s; env override works; invalid env falls back cleanly
    monkeypatch.delenv(deploy.CLONE_TIMEOUT_ENV, raising=False)
    assert deploy._resolve_clone_timeout() == 300

    monkeypatch.setenv(deploy.CLONE_TIMEOUT_ENV, "480")
    assert deploy._resolve_clone_timeout() == 480

    monkeypatch.setenv(deploy.CLONE_TIMEOUT_ENV, "not-a-number")
    with caplog.at_level("WARNING", logger=deploy.log.name):
        assert deploy._resolve_clone_timeout() == 300
    assert any("resident_clone_timeout_env_invalid" in r.message for r in caplog.records)

    # 2. High loose-object preflight logs warning and passes configured timeout to git clone
    loose_dir = repo / ".git" / "objects" / "ab"
    loose_dir.mkdir(parents=True, exist_ok=True)
    for idx in range(5):
        (loose_dir / f"{idx:038x}").write_bytes(b"x")
    monkeypatch.setenv(deploy.CLONE_TIMEOUT_ENV, "420")
    monkeypatch.setenv(deploy.LOOSE_OBJECT_WARN_ENV, "3")

    captured: dict[str, object] = {}

    def fake_clone_ok(cmd, *args, **kwargs):
        captured["cmd"] = cmd
        captured["timeout"] = kwargs.get("timeout")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(deploy.subprocess, "run", fake_clone_ok)
    caplog.clear()
    with caplog.at_level("WARNING", logger=deploy.log.name):
        deploy._clone_source_slot(repo, slot)
    assert captured["timeout"] == 420
    assert captured["cmd"][:4] == ["/usr/bin/git", "clone", "--no-local", "--no-checkout"]
    assert any("resident_clone_high_loose_objects" in r.message for r in caplog.records)

    # 3. TimeoutExpired surfaces deterministic UpdateBlocked("resident_clone_timeout")
    def fake_clone_timeout(cmd, *args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kwargs.get("timeout", 420))

    monkeypatch.setattr(deploy.subprocess, "run", fake_clone_timeout)
    caplog.clear()
    with (
        caplog.at_level("ERROR", logger=deploy.log.name),
        pytest.raises(UpdateBlocked, match="resident_clone_timeout"),
    ):
        deploy._clone_source_slot(repo, slot)
    assert any("resident_clone_timeout" in r.message for r in caplog.records)


def _start_fake_smoke_server(state: dict[str, object]):
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class _SmokeHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return None

        def do_GET(self) -> None:
            if self.path == "/api/research/resident":
                status = int(state.get("resident_status", 200))
                body = json.dumps(
                    state.get(
                        "resident_body",
                        {"revision": state.get("revision", ""), "active": False},
                    )
                ).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                req_id = state.get("request_id")
                if req_id is not None:
                    self.send_header("X-Request-Id", str(req_id))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/static/shell-dist/build.json":
                status = int(state.get("build_status", 200))
                raw = state.get("build_raw", '{"schema":1,"files":["shell.js"]}')
                body = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/static/shell-dist/shell.js":
                status = int(state.get("shell_status", 200))
                raw = state.get("shell_raw", "console.log('rwb-shell');\n")
                body = raw.encode("utf-8") if isinstance(raw, str) else bytes(raw)
                self.send_response(status)
                self.send_header("Content-Type", "application/javascript")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), _SmokeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_verify_deployed_live_smoke_checks_resident_manifest_and_shell_bundle() -> None:
    expected_rev = "a" * 40
    state: dict[str, object] = {
        "revision": expected_rev,
        "request_id": "req-smoke-001",
    }
    server, thread = _start_fake_smoke_server(state)
    base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        # 1. All 3 probes healthy -> passes with structured receipt
        receipt = deploy._verify_deployed_live_smoke(base_url, expected_rev)
        assert receipt["ok"] is True
        assert receipt["revision"] == expected_rev
        assert receipt["request_id"] == "req-smoke-001"
        assert receipt["checks"]["shell_js"]["bytes"] > 0

        # 2. Missing X-Request-Id header -> fails closed
        state["request_id"] = None
        with pytest.raises(UpdateBlocked, match="resident_live_smoke_failed"):
            deploy._verify_deployed_live_smoke(base_url, expected_rev)
        state["request_id"] = "req-smoke-002"

        # 3. Revision mismatch -> fails closed
        state["resident_body"] = {"revision": "b" * 40}
        with pytest.raises(UpdateBlocked, match="resident_live_smoke_failed"):
            deploy._verify_deployed_live_smoke(base_url, expected_rev)
        state.pop("resident_body", None)

        # 4. Invalid JSON on /static/shell-dist/build.json -> fails closed
        state["build_raw"] = "{not-json"
        with pytest.raises(UpdateBlocked, match="resident_live_smoke_failed"):
            deploy._verify_deployed_live_smoke(base_url, expected_rev)
        state["build_raw"] = '{"schema":1}'

        # 5. Empty /static/shell-dist/shell.js -> fails closed
        state["shell_raw"] = "   "
        with pytest.raises(UpdateBlocked, match="resident_live_smoke_failed"):
            deploy._verify_deployed_live_smoke(base_url, expected_rev)
        state["shell_raw"] = "export const ok = true;\n"

        # 6. Non-200 /static/shell-dist/shell.js -> fails closed
        state["shell_status"] = 500
        with pytest.raises(UpdateBlocked, match="resident_live_smoke_failed"):
            deploy._verify_deployed_live_smoke(base_url, expected_rev)

        # 7. Invalid base URL -> deterministic error code
        with pytest.raises(UpdateBlocked, match="resident_live_smoke_invalid_url"):
            deploy._verify_deployed_live_smoke("ftp://127.0.0.1:8088", expected_rev)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_deploy_triggers_auto_rollback_when_live_smoke_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, sha_a, sha_b, _ = _init_source_repo(tmp_path)
    real_verify_live_smoke = deploy._verify_deployed_live_smoke
    _mock_staging_toolchain(monkeypatch, tmp_path)
    monkeypatch.setattr(deploy, "_verify_deployed_live_smoke", real_verify_live_smoke)

    home = tmp_path / "home"
    home.mkdir(mode=0o700)

    state: dict[str, object] = {
        "revision": sha_a,
        "request_id": "req-live-a",
        "build_raw": '{"schema":1,"files":["shell.js"]}',
        "shell_raw": "window.__rwb = true;\n",
    }
    server, thread = _start_fake_smoke_server(state)
    live_port = server.server_port
    try:
        # 1. Deploy A with healthy live smoke server -> succeeds
        res_a, rc_a = deploy.deploy(
            home,
            source=repo,
            ref=sha_a,
            web_port=live_port,
            runtime_port=43081,
            gateway_port=48089,
            no_launchd=True,
            allow_unpushed=True,
        )
        assert rc_a == 0
        assert res_a["status"] == "deployed"
        assert res_a["live_smoke"]["ok"] is True
        assert res_a["live_smoke"]["request_id"] == "req-live-a"
        assert (home / "current").resolve().name.startswith(sha_a[:8])

        # 2. Deploy B while shell.js returns empty body -> live smoke fails & triggers auto-rollback to A
        state["revision"] = sha_b
        state["request_id"] = "req-live-b"
        state["shell_raw"] = ""
        with pytest.raises(UpdateBlocked, match="resident_live_smoke_failed"):
            deploy.deploy(
                home,
                source=repo,
                ref=sha_b,
                web_port=live_port,
                runtime_port=43081,
                gateway_port=48089,
                no_launchd=True,
                allow_unpushed=True,
            )

        assert (home / "current").resolve().name.startswith(sha_a[:8])
        assert not (home / "resident/deploy-journal.json").exists()
        manifest = json.loads((home / "install/manifest.json").read_text(encoding="utf-8"))
        assert manifest["code_commit"] == sha_a
        st = json.loads((home / "resident/state.json").read_text(encoding="utf-8"))
        assert st["status"] == "rolled_back"
        assert st["deployed"] == sha_a
        assert st["failed_candidate"] == sha_b
        assert st["reason"] == "resident_live_smoke_failed"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
