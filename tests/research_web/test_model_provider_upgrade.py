"""The explicitly reviewed model upgrade must be fenced and reversible."""

import hashlib
import json
import plistlib
import re
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.research_web.client import RuntimeFailure
from app.research_web.report_workflows.models import WorkflowError
from research_workbench_entrypoint.resident import model_provider_upgrade as upgrade
from research_workbench_entrypoint.resident.admission import MaintenanceBusy
from research_workbench_entrypoint.resident.gateway_fence import BirthFence

REAL_GATEWAY_HEALTH = upgrade.g.health
REAL_EVENT_GATEWAY_HEALTH = upgrade.read_event_gateway_health
REAL_EXECUTE = upgrade.execute
REAL_VERIFY = upgrade.Operations.verify


@pytest.mark.parametrize(
    "command,mode",
    [("apply-reviewed", upgrade.REVIEWED_MODE), ("apply-fingpt", upgrade.FINGPT_MODE)],
)
def test_reviewed_cli_binds_explicit_revisions(tmp_path, monkeypatch, command, mode):
    (tmp_path / "logs").mkdir()
    calls = []
    previous, target = "a65" + "1" * 37, "b" * 40
    monkeypatch.setattr(
        upgrade,
        "operate",
        lambda *args, **kwargs: calls.append((args, kwargs)) or {"status": "deployed"},
    )
    assert (
        upgrade.main(
            [
                command,
                "--home",
                str(tmp_path),
                "--source",
                str(tmp_path),
                "--expected-previous",
                previous,
                "--expected-target",
                target,
            ]
        )
        == 0
    )
    assert calls == [
        (
            (tmp_path, tmp_path),
            {
                "recovering": False,
                "mode": mode,
                "expected_previous": previous,
                "expected_target": target,
            },
        )
    ]


@pytest.mark.parametrize("command", ["apply-reviewed", "apply-fingpt"])
@pytest.mark.parametrize("bad", ["missing", "same", "legacy"])
def test_reviewed_cli_rejects_incomplete_or_misplaced_revision_arguments(
    tmp_path, monkeypatch, bad, command
):
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(upgrade, "operate", lambda *_a, **_k: pytest.fail("invalid dispatch"))
    previous, target = "a" * 40, "b" * 40
    args = [
        "apply" if bad == "legacy" else command,
        "--home",
        str(tmp_path),
        "--source",
        str(tmp_path),
        "--expected-previous",
        previous,
    ]
    if bad != "missing":
        args += ["--expected-target", previous if bad == "same" else target]
    assert upgrade.main(args) == 1


@pytest.mark.parametrize("mode", [upgrade.REVIEWED_MODE, upgrade.FINGPT_MODE])
@pytest.mark.parametrize("changed_lock", [False, True])
def test_reviewed_product_uses_current_full_tree_without_fixed_payload(
    tmp_path, changed_lock, mode
):
    source = tmp_path / "source"
    source.mkdir()

    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(source), *args], text=True
        ).strip()

    git("init", "-q")
    for name in ("requirements/web.lock", "runtimes/research_web.json"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("unchanged installation contract\n")
    git("add", ".")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "accepted",
    )
    previous = git("rev-parse", "HEAD")
    backend = source / "app/research_web/store.py"
    backend.parent.mkdir(parents=True)
    backend.write_text("# reviewed full Host change\n")
    if changed_lock:
        (source / "requirements/web.lock").write_text("uninstalled dependencies\n")
    git("add", ".")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "reviewed master",
    )
    target = git("rev-parse", "HEAD")
    if changed_lock:
        with pytest.raises(upgrade.UpdateBlocked, match="reviewed_upgrade_dependencies_changed"):
            upgrade.review(source, target, mode, previous)
    else:
        assert upgrade.review(source, target, mode, previous) == {
            "previous": previous,
            "target": target,
            "previous_tree": git("rev-parse", f"{previous}^{{tree}}"),
            "product_tree": git("rev-parse", f"{target}^{{tree}}"),
        }


@pytest.fixture
def reviewed_operate(attached_mcp_operate, real_operations, monkeypatch, request):
    from app.research_web import service_manager

    home, state, system, source = attached_mcp_operate
    mode = getattr(request, "param", upgrade.REVIEWED_MODE)
    fingpt = mode == upgrade.FINGPT_MODE
    previous = ("065" if fingpt else "a65") + "1" * 37
    state.update(mode=mode, previous=previous)
    state["config"]["baseline"] = previous
    state["manifest"].update(code_commit=previous, alphadesk_qa=not fingpt)
    state["accepted"]["target"] = previous
    state["gateway_config"].update(
        revision=previous, alphadesk_qa=not fingpt, mcp_readonly_enabled=True
    )
    state["gateway_config"]["binding"]["revision"] = previous
    system.update(primary=previous, gateway=previous)
    for path, value in (
        (home / "resident/config.json", state["config"]),
        (home / "install/manifest.json", state["manifest"]),
        (home / "resident/accepted.json", state["accepted"]),
        (home / "resident/candidate.json", state["accepted"]),
        (home / "server/resident.json", state["gateway_config"]),
    ):
        upgrade.c.atomic(path, value)
    manager = service_manager.WebServiceManager()
    manager._active_research_read_only = lambda _runtime: []
    monkeypatch.setattr(upgrade, "weekly_primary_identity_precheck", lambda *_a: {"active": False})
    original_identity = upgrade.repository_identity
    monkeypatch.setattr(
        upgrade,
        "repository_identity",
        lambda project, repo: (
            {"common": state["config"]["source_common"], "identity": [7, 8]}
            if project == source or project.name == "source"
            else original_identity(project, repo)
        ),
    )
    request = upgrade.request_json

    def observed(url):
        value = request(url)
        if url.endswith(("/api/research/resident", "/api/server/health")):
            value["alphadesk_qa"] = (
                system["gateway" if url.endswith("/api/server/health") else "primary"]
                == state["target"]
                if fingpt
                else True
            )
        if url.endswith("/api/server/health"):
            value["mcp_readonly_enabled"] = True
        return value

    monkeypatch.setattr(upgrade, "request_json", observed)
    monkeypatch.setattr(
        upgrade, "read_event_gateway_health", lambda _config: observed("/api/server/health")
    )
    return home, state, system, source


def test_reviewed_operate_binds_current_accepted_and_recovers_dynamic_versions(reviewed_operate):
    home, old, system, source = reviewed_operate
    result = upgrade.operate(
        home,
        source,
        mode="reviewed-full-upgrade-v1",
        expected_previous=old["previous"],
        expected_target=old["target"],
    )
    assert result == {"status": "execution_boundary_observed"}
    journal = home / "server/run/gateway-upgrade.json"
    state = upgrade.g.read_upgrade_journal(journal)
    assert state["previous"] == old["previous"]
    assert state["target"] == old["target"]
    assert state["gateway_config"]["mcp_readonly_enabled"] is True
    assert state["gateway_config"]["alphadesk_qa"] is True
    state["phase"] = "start_gateway"
    upgrade.g.write_upgrade_journal(journal, state)
    assert upgrade.operate(home, recovering=True) == {"status": "execution_boundary_observed"}
    assert system["executed"] == [False, True]


@pytest.mark.parametrize("outcome", ["deployed", "rolled_back", "wheel_changed", "no_opt_in"])
def test_reviewed_upgrade_reconciles_only_explicit_baseline_drift(
    reviewed_operate, monkeypatch, outcome
):
    home, state, system, source = reviewed_operate
    baseline = "19" * 20
    live, target = state["previous"], state["target"]
    root = home / "resident"
    wheel = root / "artifacts" / baseline / "accepted.whl"
    wheel.parent.mkdir(parents=True)
    wheel.write_bytes(b"previous accepted wheel")
    config = state["config"]
    config["baseline"] = baseline
    accepted = {
        "target": baseline,
        "new_wheel": {"path": str(wheel), "sha256": upgrade.c.digest(wheel)},
    }
    upgrade.c.atomic(root / "config.json", config)
    for name in ("accepted.json", "candidate.json"):
        upgrade.c.atomic(root / name, accepted)
    if outcome == "wheel_changed":
        wheel.write_bytes(b"changed")

    git = upgrade.c.git

    def git_with_baseline(project, *args, **kwargs):
        if project == source and args == ("merge-base", "--is-ancestor", baseline, live):
            return ""
        if (
            project == source
            and args[0] == "rev-parse"
            and args[1].endswith((":requirements/web.lock", ":runtimes/research_web.json"))
        ):
            return args[1].split(":", 1)[1]
        return git(project, *args, **kwargs)

    monkeypatch.setattr(upgrade.c, "git", git_with_baseline)

    def apply():
        return upgrade.operate(
            home,
            source,
            mode=upgrade.REVIEWED_MODE,
            expected_previous=live,
            expected_target=target,
            expected_baseline=None if outcome == "no_opt_in" else baseline,
        )

    if outcome in {"wheel_changed", "no_opt_in"}:
        code = (
            "reviewed_upgrade_baseline_wheel_changed"
            if outcome == "wheel_changed"
            else "reviewed_upgrade_previous_changed"
        )
        with pytest.raises(upgrade.UpdateBlocked, match=code):
            apply()
        assert system["fence_entries"] == 0
        return

    monkeypatch.setattr(upgrade.Operations, "verify", REAL_VERIFY)
    monkeypatch.setattr(upgrade, "execute", REAL_EXECUTE)
    if outcome == "rolled_back":
        original_action = upgrade.Operations.action

        def fail_gateway_start(ops, name, record):
            if name == "start_gateway":
                raise upgrade.UpdateBlocked("fixture_candidate_gateway_failed")
            return original_action(ops, name, record)

        monkeypatch.setattr(upgrade.Operations, "action", fail_gateway_start)
    assert apply()["status"] == outcome
    revision = target if outcome == "deployed" else live
    assert system["primary"] == system["gateway"] == revision
    assert upgrade.read_json(home / "install/manifest.json")["code_commit"] == revision
    assert upgrade.read_json(home / "server/resident.json")["mcp_readonly_enabled"] is True
    receipt = upgrade.read_json(root / "accepted.json")
    if outcome == "deployed":
        assert receipt["target"] == target
        assert receipt["compatibility_review"]["reconciled_baseline"] == baseline
        assert upgrade.read_json(root / "config.json")["baseline"] == target
    else:
        assert receipt == accepted
        assert upgrade.read_json(root / "config.json")["baseline"] == baseline


@pytest.mark.parametrize("bad", ["previous", "target", "qualification"])
def test_reviewed_operate_rejects_changed_release_before_effects(
    reviewed_operate, monkeypatch, bad
):
    home, state, system, source = reviewed_operate
    previous, target = state["previous"], state["target"]
    if bad == "qualification":
        monkeypatch.setattr(
            upgrade,
            "ReviewedGitHubEvidence",
            lambda *_: SimpleNamespace(
                latest=lambda: target,
                qualify=lambda _sha: (_ for _ in ()).throw(
                    upgrade.UpdateBlocked("resident_ci_missing")
                ),
            ),
        )
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.operate(
            home,
            source,
            mode="reviewed-full-upgrade-v1",
            expected_previous="e" * 40 if bad == "previous" else previous,
            expected_target="f" * 40 if bad == "target" else target,
        )
    assert system["executed"] == []
    assert not (home / "server/run/gateway-upgrade.json").exists()
    assert not (home / "resident/transaction.json").exists()


def test_reviewed_operate_rechecks_full_evidence_before_execution(reviewed_operate, monkeypatch):
    home, state, system, source = reviewed_operate
    target = state["target"]
    attempts = iter([1, 2])
    observed = []

    def qualify(sha):
        observed.append(sha)
        return {**state["proof"], "ci": [{"attempt": next(attempts)}]}

    monkeypatch.setattr(
        upgrade,
        "ReviewedGitHubEvidence",
        lambda *_: SimpleNamespace(latest=lambda: target, qualify=qualify),
    )
    with pytest.raises(upgrade.UpdateBlocked, match="resident_master_or_evidence_moved"):
        upgrade.operate(
            home,
            source,
            mode=upgrade.REVIEWED_MODE,
            expected_previous=state["previous"],
            expected_target=target,
        )
    assert observed == [target, target]
    assert system["executed"] == []


@pytest.mark.parametrize("failed", [None, "start_gateway"])
def test_reviewed_operations_preserve_modes_and_restore_dynamic_previous(
    reviewed_operate, real_operations, monkeypatch, failed
):
    home, state, system, _source = reviewed_operate
    _home, _state, _system, make, uid = real_operations
    monkeypatch.setattr(upgrade.Operations, "verify", REAL_VERIFY)
    state["asset_index_before"] = upgrade.asset_index_snapshot(home)
    state["before"] = upgrade.g.preservation(home)
    system["fail"] = failed
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        ops = make(fence)
        ops.manager._active_research_read_only = lambda _runtime: []
        result = REAL_EXECUTE(ops, state)
    expected = state["target"] if failed is None else state["previous"]
    assert result["status"] == ("deployed" if failed is None else "rolled_back")
    assert result["revision"] == expected
    assert system["primary"] == system["gateway"] == expected
    gateway = upgrade.read_json(home / "server/resident.json")
    assert gateway["alphadesk_qa"] is True and gateway["mcp_readonly_enabled"] is True
    assert upgrade.read_json(home / "install/manifest.json")["alphadesk_qa"] is True
    if failed:
        assert ("primary", state["previous"], 30) in system["checkout_attempts"]
        assert ("gateway", state["previous"], 30) in system["checkout_attempts"]


@pytest.mark.parametrize("real_operations", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("reviewed_operate", [upgrade.FINGPT_MODE], indirect=True)
def test_dynamic_fingpt_operate_binds_current_release_and_recovers(reviewed_operate):
    home, old, system, source = reviewed_operate
    result = upgrade.operate(
        home,
        source,
        mode=upgrade.FINGPT_MODE,
        expected_previous=old["previous"],
        expected_target=old["target"],
    )
    assert result == {"status": "execution_boundary_observed"}
    journal = home / "server/run/gateway-upgrade.json"
    state = upgrade.g.read_upgrade_journal(journal)
    assert state["previous"] != upgrade.FINGPT_PREVIOUS
    assert state["previous"] == old["previous"]
    assert state["source_repository"]["common"] == old["config"]["source_common"]
    assert state["gateway_config"]["mcp_readonly_enabled"] is True
    assert state["gateway_config"]["alphadesk_qa"] is False
    state["phase"] = "start_gateway"
    upgrade.g.write_upgrade_journal(journal, state)
    assert upgrade.operate(home, recovering=True) == {"status": "execution_boundary_observed"}
    assert system["executed"] == [False, True]


@pytest.mark.parametrize("real_operations", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("reviewed_operate", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("bad", ["previous", "target", "qualification"])
def test_dynamic_fingpt_rejects_release_drift_before_effects(reviewed_operate, monkeypatch, bad):
    home, state, system, source = reviewed_operate
    if bad == "qualification":
        monkeypatch.setattr(
            upgrade,
            "ReviewedGitHubEvidence",
            lambda *_: SimpleNamespace(
                latest=lambda: state["target"],
                qualify=lambda _sha: (_ for _ in ()).throw(
                    upgrade.UpdateBlocked("resident_ci_missing")
                ),
            ),
        )
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.operate(
            home,
            source,
            mode=upgrade.FINGPT_MODE,
            expected_previous="e" * 40 if bad == "previous" else state["previous"],
            expected_target="f" * 40 if bad == "target" else state["target"],
        )
    assert system["executed"] == []
    assert not (home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize("real_operations", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("reviewed_operate", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("failed", [None, "start_gateway"])
def test_dynamic_fingpt_operations_toggle_and_restore_both_entries(
    reviewed_operate, real_operations, monkeypatch, failed
):
    home, state, system, _source = reviewed_operate
    _home, _state, _system, make, uid = real_operations
    monkeypatch.setattr(upgrade.Operations, "verify", REAL_VERIFY)
    state["asset_index_before"] = upgrade.asset_index_snapshot(home)
    state["before"] = upgrade.g.preservation(home)
    system["fail"] = failed
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = REAL_EXECUTE(make(fence), state)
    expected = state["target"] if failed is None else state["previous"]
    assert result["status"] == ("deployed" if failed is None else "rolled_back")
    assert system["primary"] == system["gateway"] == expected
    gateway = upgrade.read_json(home / "server/resident.json")
    assert gateway["mcp_readonly_enabled"] is True
    assert gateway["alphadesk_qa"] is (failed is None)
    assert upgrade.read_json(home / "install/manifest.json")["alphadesk_qa"] is (failed is None)


@pytest.fixture
def dynamic_fingpt_full_operate(reviewed_operate, monkeypatch):
    """Run the full dynamic FinGPT transaction with the existing fake OS boundary."""
    home, state, system, source = reviewed_operate
    root = home / "resident"
    monkeypatch.setattr(upgrade, "execute", REAL_EXECUTE)
    monkeypatch.setattr(upgrade.Operations, "verify", REAL_VERIFY)
    monkeypatch.setattr(
        upgrade.c, "configured", lambda _home: (root, upgrade.read_json(root / "config.json"))
    )
    fenced_health = upgrade.g.health

    def health(gateway, *, fenced):
        if not fenced:
            assert gateway["revision"] == system["gateway"]
            return
        fenced_health(gateway, fenced=fenced)

    monkeypatch.setattr(upgrade.g, "health", health)

    def apply():
        return upgrade.operate(
            home,
            source,
            mode=upgrade.FINGPT_MODE,
            expected_previous=state["previous"],
            expected_target=state["target"],
        )

    return home, state, system, apply


@pytest.mark.parametrize("real_operations", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("reviewed_operate", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("completion_interrupted", [False, True])
@pytest.mark.parametrize("other_quarantine", [False, True])
def test_dynamic_fingpt_completed_rollback_allows_same_reviewed_target(
    dynamic_fingpt_full_operate, monkeypatch, completion_interrupted, other_quarantine
):
    home, state, system, apply = dynamic_fingpt_full_operate
    root = home / "resident"
    quarantine = root / "quarantine.json"
    if other_quarantine:
        upgrade.c.atomic(quarantine, {"sha": "c" * 40})
    assert apply()["status"] == "deployed"
    index = home / "research-web/index.json"
    current_data = {**upgrade.read_json(index), "sessions": {"after-deploy": {}}}
    upgrade.c.atomic(index, current_data)
    journal = home / "server/run/gateway-upgrade.json"
    unlink = Path.unlink
    if completion_interrupted:

        def interrupted_unlink(path, *args, **kwargs):
            if path == journal:
                raise OSError("isolated interruption after rollback completion")
            return unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", interrupted_unlink)
    result = upgrade.operate(home, mode=upgrade.FINGPT_MODE, rollback_target=state["target"])
    if completion_interrupted:
        assert result["status"] == "recovery_required"
        assert not (root / "transaction.json").exists() and journal.is_file()
        signals = list(system["events"])
        current_data["sessions"]["after-rollback"] = {}
        upgrade.c.atomic(index, current_data)
        monkeypatch.setattr(Path, "unlink", unlink)
        result = upgrade.operate(home, recovering=True)
        assert system["events"] == signals
    assert result["status"] == "rolled_back"
    assert system["primary"] == system["gateway"] == state["previous"]
    assert upgrade.read_json(root / "accepted.json") == state["accepted"]
    assert apply()["status"] == "deployed"
    assert system["primary"] == system["gateway"] == state["target"]
    assert upgrade.read_json(index) == current_data
    assert upgrade.read_json(home / "server/resident.json")["mcp_readonly_enabled"] is True
    assert quarantine.exists() is other_quarantine
    if other_quarantine:
        assert upgrade.read_json(quarantine) == {"sha": "c" * 40}
    assert not journal.exists() and not (root / "transaction.json").exists()


@pytest.mark.parametrize("real_operations", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("reviewed_operate", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("failed", ["start_gateway", "verify_target"])
def test_dynamic_fingpt_failed_apply_still_quarantines_same_target(
    dynamic_fingpt_full_operate, monkeypatch, failed
):
    home, state, system, apply = dynamic_fingpt_full_operate
    action = upgrade.Operations.action

    def failing_action(ops, name, record):
        action(ops, name, record)
        if name == failed:
            raise RuntimeError("isolated candidate failure")

    monkeypatch.setattr(upgrade.Operations, "action", failing_action)
    assert apply()["status"] == "rolled_back"
    assert upgrade.read_json(home / "resident/quarantine.json") == {"sha": state["target"]}
    signals = list(system["events"])
    with pytest.raises(upgrade.UpdateBlocked, match="resident_failed_candidate_requires_retry"):
        apply()
    assert system["events"] == signals
    assert system["primary"] == system["gateway"] == state["previous"]


@pytest.mark.parametrize("real_operations", [upgrade.FINGPT_MODE], indirect=True)
@pytest.mark.parametrize("reviewed_operate", [upgrade.FINGPT_MODE], indirect=True)
def test_dynamic_fingpt_rollback_completion_keeps_failed_target_isolated(
    dynamic_fingpt_full_operate, monkeypatch
):
    home, state, system, apply = dynamic_fingpt_full_operate
    assert apply()["status"] == "deployed"
    journal = home / "server/run/gateway-upgrade.json"
    unlink = Path.unlink

    def interrupted_unlink(path, *args, **kwargs):
        if path == journal:
            raise OSError("isolated interruption after rollback completion")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", interrupted_unlink)
    result = upgrade.operate(home, mode=upgrade.FINGPT_MODE, rollback_target=state["target"])
    assert result["status"] == "recovery_required"
    monkeypatch.setattr(Path, "unlink", unlink)
    quarantine = home / "resident/quarantine.json"
    upgrade.c.atomic(quarantine, {"sha": state["target"]})
    signals = list(system["events"])
    with pytest.raises(upgrade.UpdateBlocked, match="fingpt_rollback_completion_unverified"):
        upgrade.operate(home, recovering=True)
    assert system["events"] == signals and journal.is_file()
    assert upgrade.read_json(quarantine) == {"sha": state["target"]}


@pytest.mark.parametrize("mode", [upgrade.REVIEWED_MODE, upgrade.FINGPT_MODE])
@pytest.mark.parametrize("attached_services", [False, True])
def test_reviewed_upgrade_keeps_existing_private_service_routes(
    monkeypatch, attached_services, mode
):
    host = "fixture.tail.ts.net"
    value = {
        "Web": {host + ":443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8089"}}}},
        "TCP": {"443": {"HTTPS": True}},
    }
    if attached_services:
        for port, upstream in (("9443", "18181"), ("8443", "8097")):
            value["Web"][host + ":" + port] = {
                "Handlers": {"/": {"Proxy": "http://127.0.0.1:" + upstream}}
            }
            value["TCP"][port] = {"HTTPS": True}
    monkeypatch.setattr(upgrade.g, "run", lambda _argv: json.dumps(value))
    upgrade.verify_serve("https://" + host, mode)


def test_resident_binding_imports_before_datahub_providers():
    subprocess.run(
        [sys.executable, "-B", "-c", "import app.research_web.multiuser.resident_binding"],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        timeout=30,
    )


@pytest.mark.parametrize("mode", [upgrade.REVIEWED_MODE, upgrade.FINGPT_MODE])
def test_reviewed_upgrade_preserves_t3_private_route(monkeypatch, mode):
    value = local_knowledge_serve_routes()
    value["Web"]["fixture.tail.ts.net:8443"]["Handlers"]["/"]["Proxy"] = "http://127.0.0.1:3773"
    monkeypatch.setattr(upgrade.g, "run", lambda _args: json.dumps(value))
    if mode == upgrade.REVIEWED_MODE:
        upgrade.verify_serve("https://fixture.tail.ts.net", mode)
    else:
        with pytest.raises(upgrade.UpdateBlocked, match="model_upgrade_private_route_unknown"):
            upgrade.verify_serve("https://fixture.tail.ts.net", mode)


@pytest.mark.parametrize("bad", ["tcp_missing", "proxy", "http"])
def test_dynamic_fingpt_rejects_changed_independent_private_routes(monkeypatch, bad):
    host = "fixture.tail.ts.net"
    value = {
        "Web": {
            host + ":443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8089"}}},
            host + ":9443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:18181"}}},
            host + ":8443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8097"}}},
        },
        "TCP": {"443": {"HTTPS": True}, "9443": {"HTTPS": True}, "8443": {"HTTPS": True}},
    }
    if bad == "tcp_missing":
        value["TCP"].pop("9443")
    elif bad == "proxy":
        value["Web"][host + ":8443"]["Handlers"]["/"]["Proxy"] = "http://127.0.0.1:9999"
    else:
        value["TCP"]["8443"]["HTTPS"] = False
    monkeypatch.setattr(upgrade.g, "run", lambda _argv: json.dumps(value))
    with pytest.raises(upgrade.UpdateBlocked, match="model_upgrade_private_route_unknown"):
        upgrade.verify_serve("https://" + host, upgrade.FINGPT_MODE)


@pytest.mark.parametrize("include_shell", (False, True), ids=("qa-only", "qa-and-shell"))
def test_candidate_wheel_uses_exact_git_source_and_keeps_checkout_clean(
    tmp_path, monkeypatch, include_shell
):
    source = tmp_path / "candidate"
    source.mkdir()
    frontend = source / "app/research_web/qa_frontend"
    frontend.mkdir(parents=True)
    (frontend / "package-lock.json").write_text("reviewed lock", encoding="utf-8")
    shell = source / "app/research_web/ui_frontend"
    if include_shell:
        shell.mkdir()
        (shell / "package-lock.json").write_text("reviewed shell lock", encoding="utf-8")
    upgrade.c.git(source, "init", "-q")
    upgrade.c.git(source, "add", ".")
    upgrade.c.git(
        source,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "candidate",
    )
    output = tmp_path / "wheel"
    actual_run = upgrade.c.run
    build_steps = []
    write_shell_assets = include_shell

    def fixture_command(argv, **kwargs):
        if argv[0] == "/usr/bin/git":
            return actual_run(argv, **kwargs)
        build_steps.append(argv)
        if "pip" not in argv:
            tree = kwargs["cwd"]
            assert tree != source
            assert (
                tree / frontend.relative_to(source) / "package-lock.json"
            ).read_text() == "reviewed lock"
            assert "installer.build_qa_assets()" in argv[-2]
            assert ("installer.build_shell_assets()" in argv[-2]) is include_shell
            if include_shell:
                assert (tree / shell.relative_to(source) / "package-lock.json").is_file()
            return ""
        staging = Path(argv[-2])
        with zipfile.ZipFile(staging / "research_workbench-0.1-py3-none-any.whl", "w") as wheel:
            wheel.writestr("app/research_web/main.py", "app = None")
            wheel.writestr("app/research_web/qa_worker/worker.mjs", "export {}")
            for name in ("qa.js", "qa.css", "THIRD_PARTY_LICENSES.md", "build.json"):
                wheel.writestr(f"app/research_web/ui/qa-dist/{name}", name)
            if write_shell_assets:
                for name in ("shell.js", "shell.css", "THIRD_PARTY_LICENSES.md", "build.json"):
                    wheel.writestr(f"app/research_web/ui/shell-dist/{name}", name)
        return ""

    monkeypatch.setattr(upgrade.c, "run", fixture_command)
    wheel = upgrade.build_release_wheel(tmp_path / "current", source, output)
    assert upgrade.build_release_wheel(tmp_path / "current", source, output) == wheel
    assert len(build_steps) == 2
    assert upgrade.c.git(source, "status", "--porcelain") == ""
    assert not list(output.glob(".qa-wheel-*"))
    assert json.loads((output / "binding.json").read_text()) == {
        "source": upgrade.c.git(source, "rev-parse", "HEAD"),
        "sha256": wheel["sha256"],
    }
    if include_shell:
        write_shell_assets = False
        incomplete = tmp_path / "incomplete"
        with pytest.raises(upgrade.UpdateBlocked, match="^resident_frontend_wheel_invalid$"):
            upgrade.build_release_wheel(tmp_path / "current", source, incomplete)
        assert not list(incomplete.glob("*.whl"))
    (frontend / "package-lock.json").write_text("unreviewed edit", encoding="utf-8")
    with pytest.raises(upgrade.UpdateBlocked, match="^resident_checkout_changed$"):
        upgrade.build_release_wheel(tmp_path / "current", source, output)


def test_navigation_profile_freezes_the_installed_and_merged_ui_versions():
    assert upgrade.UNIFIED_NAVIGATION_MODE == "reviewed-unified-navigation-v1"
    assert upgrade.UNIFIED_NAVIGATION_PREVIOUS == "5ffecb5219d46a5d3e4148a4ddb630f23a09ab3b"
    assert upgrade.UNIFIED_NAVIGATION_PAYLOAD == "b192dd1a7d71080a1a4d83ade02102a15cd9f365"
    assert (
        upgrade.previous_for(upgrade.UNIFIED_NAVIGATION_MODE) == upgrade.UNIFIED_NAVIGATION_PREVIOUS
    )
    assert upgrade.UNIFIED_NAVIGATION_MODE in upgrade.ASSET_MODES
    assert upgrade.UNIFIED_NAVIGATION_MODE not in upgrade.TRIAL_MODES
    assert upgrade.NAVIGATION_PAYLOAD == "4e8be6ac7405733755e4a00be10898504e71710a"


@pytest.mark.parametrize("real_operations", ["reviewed-unified-navigation-v1"], indirect=True)
@pytest.mark.parametrize("value", ["missing", None, 0, True])
def test_navigation_requires_explicit_old_mcp_disabled(real_operations, value):
    home, state, _system, _make, _uid = real_operations
    if value == "missing":
        state["gateway_config"].pop("mcp_readonly_enabled")
    else:
        state["gateway_config"]["mcp_readonly_enabled"] = value
    with pytest.raises(upgrade.UpdateBlocked, match="navigation_upgrade_mcp_config_not_disabled"):
        upgrade.validate_configuration(home, state)


ASSET_PROFILES = (
    upgrade.ASSET_MODE,
    upgrade.ASSET_V2_MODE,
    upgrade.ASSET_V3_MODE,
    upgrade.ASSET_V4_MODE,
    upgrade.ASSET_V5_MODE,
    upgrade.ASSET_V6_MODE,
    upgrade.ASSET_V7_MODE,
    upgrade.ASSET_V8_MODE,
    upgrade.ASSET_V9_MODE,
    "reviewed-market-overview-v1",
    "reviewed-market-gaps-v1",
    "reviewed-market-history-v1",
    "reviewed-market-terminal-v1",
    "reviewed-market-preview-v1",
    "reviewed-market-breadth-v1",
    "reviewed-event-research-v1",
    "reviewed-market-overview-live-v1",
    "reviewed-market-overview-live-v2",
    "reviewed-market-daily-v1",
    "reviewed-unified-navigation-v1",
    "reviewed-etf-weekly-v1",
    "reviewed-research-dossiers-v1",
    "reviewed-discovery-v1",
    "reviewed-fingpt-alphadesk-v1",
    "reviewed-etf-weekly-v2",
    "reviewed-etf-historical-v1",
    "reviewed-etf-weekly-admission-v1",
    "reviewed-etf-weekly-admission-v2",
)


def test_discovery_profile_freezes_authorized_combination():
    assert upgrade.DISCOVERY_MODE == "reviewed-discovery-v1"
    assert (
        upgrade.previous_for(upgrade.DISCOVERY_MODE) == "5343e18d9f203a87f2d958218e4288afa527711f"
    )
    assert upgrade.DISCOVERY_PAYLOAD == "1780064b712afb61ff18f2f1811650fc31fd3038"
    assert upgrade.DISCOVERY_MODE in upgrade.ASSET_MODES
    old = {"code_commit": "old", "web_lock_sha256": "fixed-lock"}
    assert upgrade.target_manifest(
        {"manifest": old, "mode": upgrade.DISCOVERY_MODE, "target": "new"}
    ) == {**old, "code_commit": "new"}


@pytest.mark.parametrize(
    "case",
    [
        "primary_enabled",
        "private_enabled",
        "bad_enabled",
        "active_run",
        "bad_tracks",
        "workflow_enabled",
        "workflow_running",
        "workflow_corrupt",
    ],
)
@pytest.mark.parametrize(
    "profile",
    [
        upgrade.DISCOVERY_MODE,
        upgrade.ASSET_V8_MODE,
        upgrade.ASSET_V9_MODE,
        "reviewed-market-preview-v1",
        "reviewed-market-breadth-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
        upgrade.ETF_HISTORICAL_MODE,
        upgrade.LOCAL_KNOWLEDGE_MODE,
    ],
)
def test_discovery_deploy_rechecks_all_background_work_without_writes(
    tmp_path, monkeypatch, case, profile
):
    home = tmp_path / "home"
    primary = home / "research-web"
    private = home / "server/users/alice/research-web"
    for root in (primary, private):
        root.mkdir(parents=True)
        (root / "index.json").write_text("{}")
    assert upgrade.discovery_background_idle(home) is True
    index = {}
    root = primary if case == "primary_enabled" else private
    if case.endswith("enabled") and not case.startswith("workflow"):
        index["automations"] = {"task": {"enabled": "false" if case == "bad_enabled" else True}}
    elif case == "active_run":
        index["automation_runs"] = {"run": {"research_status": "running"}}
    elif case == "bad_tracks":
        index["discovery_tracks"] = []
    if case.startswith("workflow"):
        folder = private / "report-workflows"
        folder.mkdir()
        catalog = {"workflows": {}, "runs": {}}
        if case == "workflow_enabled":
            catalog["workflows"]["w"] = {"schedule": {"enabled": True}}
        if case == "workflow_running":
            catalog["runs"]["r"] = {"status": "running"}
        (folder / "catalog.json").write_text(
            "{" if case == "workflow_corrupt" else json.dumps(catalog)
        )
    (root / "index.json").write_text(json.dumps(index))
    before = {str(p): p.read_bytes() for p in home.rglob("*") if p.is_file()}
    monkeypatch.setattr(
        upgrade.g,
        "no_private_processes",
        lambda *_: pytest.fail("process or HTTP probe before background gate"),
    )
    state = {"mode": profile}
    if profile in upgrade.EVENT_PRESERVATION_MODES:
        state["event_schedules_before"] = upgrade.event_schedules_disabled(home)
    assert upgrade.Operations(home, state, None, None, None).idle() is False
    assert {str(p): p.read_bytes() for p in home.rglob("*") if p.is_file()} == before


def test_market_profile_binds_resident_and_merged_product():
    assert upgrade.MARKET_MODE == "reviewed-market-overview-v1"
    assert upgrade.previous_for(upgrade.MARKET_MODE) == "4d2e3c408663b64be9e58b03213f4ca8f1152733"
    assert upgrade.MARKET_PAYLOAD == "5de7e5f2db95b8b501905af9cfdc30e8fe84db0b"


def test_wind_v3_profile_is_bound_to_the_actual_resident_and_reviewed_product():
    assert (
        upgrade.previous_for("reviewed-asset-observation-v3")
        == "5495e64c0be08c9db58e336705db90584f8ba8b5"
    )
    assert upgrade.ASSET_V3_PAYLOAD == "a0ff3ae2e2ab92bad10ba8547e45027687ec7cc1"


def test_wind_v4_profile_has_preserved_resident_and_exact_hotfix_identity():
    assert (
        upgrade.previous_for("reviewed-asset-observation-v4")
        == "5495e64c0be08c9db58e336705db90584f8ba8b5"
    )
    assert upgrade.ASSET_V4_PAYLOAD == "9b436613aad9136f4959c992c89dd72fc7354ed5"


def test_asset_profile_has_fixed_previous_and_rejects_unknown_mode():
    assert upgrade.previous_for(upgrade.ASSET_MODE) == "c68814db170900688d6a799a241efc098eb83f32"
    assert upgrade.previous_for(upgrade.ASSET_V2_MODE) == "9bc12355c3b80e4e4459f4c250e13fc2634ed23d"
    assert upgrade.ASSET_PAYLOAD == "54d4c8f9421c568de853a2f93263a2bfcd53422c"
    assert upgrade.ASSET_V2_PAYLOAD == "93d62be64084a5c92541a4a008216c0b3f56c2f1"
    assert upgrade.ASSET_MODES == frozenset(
        (*ASSET_PROFILES, *upgrade.ATTACHED_MCP_PRESERVATION_MODES)
    )
    assert upgrade.previous_for(upgrade.MODE) == upgrade.PREVIOUS
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.previous_for("unreviewed")


@pytest.mark.parametrize("profile", ASSET_PROFILES)
@pytest.mark.parametrize(
    "bad",
    [
        None,
        "backend",
        "ui",
        "dependency",
        "mode",
        "reverted",
        "deleted",
        "extra",
        "ancestry",
        "evidence",
        "evidence-mode",
        "evidence-deleted",
        "evidence-hash-malformed",
        "evidence-hash-unknown",
        "untracked",
        "gateway",
        "gateway-mode",
        "gateway-deleted",
    ],
)
def test_asset_review_uses_real_git_and_frozen_product(tmp_path, monkeypatch, bad, profile):
    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(tmp_path), *args], text=True
        ).strip()

    git("init", "-b", "master")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    files = {
        upgrade.MODULE: "operator",
        upgrade.TEST: "tests",
        upgrade.ASSET_EVIDENCE: "reviewed evidence",
        upgrade.MARKET_GATEWAY: "reviewed gateway",
        "app/research_web/asset_workspace.py": "before",
        "app/research_web/ui/asset-workspace.mjs": "before",
        "requirements/web.lock": "same",
    }
    for name, text in files.items():
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    git("add", ".")
    git("commit", "-m", "base")
    base = git("rev-parse", "HEAD")
    for name in ["app/research_web/asset_workspace.py", "app/research_web/ui/asset-workspace.mjs"]:
        (tmp_path / name).write_text("reviewed")
    git("add", ".")
    git("commit", "-m", "payload")
    payload = git("rev-parse", "HEAD")
    prefix = {
        upgrade.ASSET_MODE: "ASSET",
        upgrade.ASSET_V2_MODE: "ASSET_V2",
        upgrade.ASSET_V3_MODE: "ASSET_V3",
        upgrade.ASSET_V4_MODE: "ASSET_V4",
        upgrade.ASSET_V5_MODE: "ASSET_V5",
        upgrade.ASSET_V6_MODE: "ASSET_V6",
        upgrade.ASSET_V7_MODE: "ASSET_V7",
        upgrade.ASSET_V8_MODE: "ASSET_V8",
        upgrade.ASSET_V9_MODE: "ASSET_V9",
        "reviewed-market-overview-v1": "MARKET",
        "reviewed-market-gaps-v1": "MARKET_GAPS",
        "reviewed-market-history-v1": "MARKET_HISTORY",
        "reviewed-etf-weekly-v1": "ETF_WEEKLY",
        "reviewed-research-dossiers-v1": "DOSSIERS",
        "reviewed-discovery-v1": "DISCOVERY",
        "reviewed-fingpt-alphadesk-v1": "FINGPT",
        "reviewed-etf-weekly-v2": "ETF_WEEKLY_V2",
        "reviewed-etf-historical-v1": "ETF_HISTORICAL",
        "reviewed-etf-weekly-admission-v1": "ETF_WEEKLY_ADMISSION",
        "reviewed-etf-weekly-admission-v2": "ETF_WEEKLY_ADMISSION_V2",
        "reviewed-market-terminal-v1": "MARKET_TERMINAL",
        "reviewed-market-preview-v1": "MARKET_PREVIEW",
        "reviewed-market-breadth-v1": "MARKET_BREADTH",
        "reviewed-event-research-v1": "EVENT",
        "reviewed-market-overview-live-v1": "MARKET_LIVE",
        "reviewed-market-overview-live-v2": "MARKET_LIVE_V2",
        "reviewed-market-daily-v1": "MARKET_DAILY",
        "reviewed-unified-navigation-v1": "UNIFIED_NAVIGATION",
    }[profile]
    monkeypatch.setattr(upgrade, prefix + "_PREVIOUS", base)
    monkeypatch.setattr(upgrade, prefix + "_PAYLOAD", payload)
    if profile == upgrade.EVENT_MODE:
        monkeypatch.setattr(upgrade, "EVENT_FEATURE", base if bad == "feature-app" else payload)
        monkeypatch.setattr(upgrade, "EVENT_BASE", payload)
        monkeypatch.setattr(upgrade, "EVENT_MCP_BASE", payload)
        monkeypatch.setattr(upgrade, "EVENT_MAIN_BASE", payload)
    evidence_constant = (
        "ASSET_V7_EVIDENCE_SHA256"
        if profile == upgrade.ASSET_V7_MODE
        else (
            "MARKET_TERMINAL_EVIDENCE_SHA256"
            if profile == upgrade.MARKET_TERMINAL_MODE
            else (
                "ASSET_V6_EVIDENCE_SHA256"
                if profile
                in {
                    upgrade.ASSET_V6_MODE,
                    "reviewed-etf-weekly-v1",
                    "reviewed-research-dossiers-v1",
                    "reviewed-discovery-v1",
                    "reviewed-etf-weekly-v2",
                    "reviewed-etf-historical-v1",
                    "reviewed-etf-weekly-admission-v1",
                    "reviewed-etf-weekly-admission-v2",
                }
                else "ASSET_EVIDENCE_SHA256"
            )
        )
    )
    if profile == upgrade.ASSET_V9_MODE:
        evidence_constant = "ASSET_V9_EVIDENCE_SHA256"
    if profile == "reviewed-market-preview-v1":
        evidence_constant = "MARKET_PREVIEW_EVIDENCE_SHA256"
    if profile == "reviewed-market-breadth-v1":
        evidence_constant = "MARKET_BREADTH_EVIDENCE_SHA256"
    if profile == "reviewed-etf-weekly-admission-v1":
        evidence_constant = "ETF_WEEKLY_ADMISSION_EVIDENCE_SHA256"
    if profile == "reviewed-etf-weekly-admission-v2":
        evidence_constant = "ETF_WEEKLY_ADMISSION_V2_EVIDENCE_SHA256"
    if profile in upgrade.EVENT_PRESERVATION_MODES:
        evidence_constant = {
            upgrade.EVENT_MODE: "EVENT_EVIDENCE_SHA256",
            upgrade.MARKET_LIVE_MODE: "MARKET_LIVE_EVIDENCE_SHA256",
            upgrade.MARKET_LIVE_V2_MODE: "MARKET_LIVE_V2_EVIDENCE_SHA256",
            upgrade.MARKET_DAILY_MODE: "MARKET_LIVE_V2_EVIDENCE_SHA256",
            upgrade.UNIFIED_NAVIGATION_MODE: "UNIFIED_NAVIGATION_EVIDENCE_SHA256",
        }[profile]
    if profile == upgrade.ASSET_V8_MODE:
        evidence_constant = "ASSET_V8_EVIDENCE_SHA256"
    if profile == upgrade.FINGPT_MODE:
        evidence_constant = "EVENT_EVIDENCE_SHA256"
    evidence_hash = hashlib.sha256(b"reviewed evidence").hexdigest()
    if bad == "evidence-hash-malformed":
        evidence_hash = "not-a-hash"
    if bad == "evidence-hash-unknown":
        evidence_hash = "f" * 64
    monkeypatch.setattr(upgrade, evidence_constant, evidence_hash)
    monkeypatch.setattr(
        upgrade, "MARKET_GATEWAY_SHA256", hashlib.sha256(b"reviewed gateway").hexdigest()
    )
    (tmp_path / upgrade.MODULE).write_text("reviewed operator")
    if bad == "gateway":
        (tmp_path / upgrade.MARKET_GATEWAY).write_text("unreviewed gateway")
    if bad == "gateway-mode":
        (tmp_path / upgrade.MARKET_GATEWAY).chmod(0o755)
    if bad == "gateway-deleted":
        (tmp_path / upgrade.MARKET_GATEWAY).unlink()
    name = "app/research_web/asset_workspace.py"
    if bad == "evidence":
        (tmp_path / upgrade.ASSET_EVIDENCE).write_text("unreviewed evidence")
    if bad == "evidence-mode":
        (tmp_path / upgrade.ASSET_EVIDENCE).chmod(0o755)
    if bad == "evidence-deleted":
        (tmp_path / upgrade.ASSET_EVIDENCE).unlink()
    if bad == "backend":
        (tmp_path / name).write_text("unreviewed")
    if bad in {"ui", "reverted"}:
        (tmp_path / "app/research_web/ui/asset-workspace.mjs").write_text(
            "before" if bad == "reverted" else "unreviewed"
        )
    if bad == "dependency":
        (tmp_path / "requirements/web.lock").write_text("unreviewed")
    if bad == "mode":
        (tmp_path / name).chmod(0o755)
    if bad == "deleted":
        (tmp_path / name).unlink()
    if bad in {"extra-script", "extra-test", "extra-readme", "extra-output"}:
        extra = {
            "extra-script": "scripts/extra.py",
            "extra-test": "tests/extra.py",
            "extra-readme": "README.md",
            "extra-output": "outputs/research-web-architecture/index.html",
        }[bad]
        path = tmp_path / extra
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("unreviewed")
    if bad == "allowed-operator":
        for allowed in (upgrade.TEST, "docs/upgrade.md", ".ai/reports/upgrade.md"):
            path = tmp_path / allowed
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("reviewed operator documentation")
    if bad == "extra":
        (tmp_path / "app/research_web/ui/extra.mjs").write_text("extra")
    extra_paths = {
        "navigation-extra-test": "tests/extra_navigation.py",
        "navigation-readme": "README.md",
        "navigation-extra-workflow": ".github/workflows/extra-navigation.yml",
    }
    if bad in extra_paths:
        extra = tmp_path / extra_paths[bad]
        extra.parent.mkdir(parents=True, exist_ok=True)
        extra.write_text("unreviewed")
    git("add", ".")
    git("commit", "-m", "operator")
    if bad == "ancestry":
        git("checkout", "--orphan", "foreign")
        git("commit", "-m", "foreign")
    target = git("rev-parse", "HEAD")
    if bad == "untracked":
        (tmp_path / "untracked.txt").write_text("unreviewed checkout state")
    if bad == "previous-ancestry":
        monkeypatch.setattr(upgrade, prefix + "_PREVIOUS", target)
    if bad == "feature-ancestry":
        monkeypatch.setattr(upgrade, "EVENT_FEATURE", target)
    if bad == "event-base-before-feature":
        monkeypatch.setattr(upgrade, "EVENT_BASE", base)
    if bad == "event-mcp-before-base":
        monkeypatch.setattr(upgrade, "EVENT_MCP_BASE", base)
    if bad == "event-mcp-after-payload":
        monkeypatch.setattr(upgrade, "EVENT_MCP_BASE", target)
    if bad == "event-main-before-mcp":
        monkeypatch.setattr(upgrade, "EVENT_MAIN_BASE", base)
    if bad == "event-main-after-payload":
        monkeypatch.setattr(upgrade, "EVENT_MAIN_BASE", target)
    if bad in (None, "allowed-operator"):
        result = upgrade.review(tmp_path, target, profile)
        assert name in result and upgrade.MODULE in result
    else:
        with pytest.raises(upgrade.UpdateBlocked):
            upgrade.review(tmp_path, target, profile)


def test_v4_accepts_exact_store_hotfix_while_v3_keeps_its_frozen_product(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(tmp_path), *args], text=True
        ).strip()

    git("init", "-b", "master")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    store_name = "app/research_web/store.py"
    files = {
        upgrade.MODULE: "operator",
        upgrade.TEST: "tests",
        upgrade.ASSET_EVIDENCE: "reviewed evidence",
        upgrade.MARKET_GATEWAY: "reviewed gateway",
        store_name: "legacy Store",
    }
    for name, value in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
    git("add", ".")
    git("commit", "-m", "resident baseline")
    previous = git("rev-parse", "HEAD")
    (tmp_path / store_name).write_text("reviewed v3 Store")
    git("commit", "-am", "v3 product")
    v3_payload = git("rev-parse", "HEAD")
    (tmp_path / store_name).write_text("reviewed startup-preserving Store")
    git("commit", "-am", "v4 product")
    v4_payload = git("rev-parse", "HEAD")
    (tmp_path / upgrade.MODULE).write_text("reviewed v4 operator")
    git("commit", "-am", "v4 operator")
    target = git("rev-parse", "HEAD")
    monkeypatch.setattr(upgrade, "ASSET_V3_PREVIOUS", previous)
    monkeypatch.setattr(upgrade, "ASSET_V4_PREVIOUS", previous)
    monkeypatch.setattr(upgrade, "ASSET_V3_PAYLOAD", v3_payload)
    monkeypatch.setattr(upgrade, "ASSET_V4_PAYLOAD", v4_payload)
    monkeypatch.setattr(
        upgrade, "ASSET_EVIDENCE_SHA256", hashlib.sha256(b"reviewed evidence").hexdigest()
    )
    assert upgrade.review(tmp_path, target, upgrade.ASSET_V4_MODE)[store_name] == git(
        "rev-parse", f"{v4_payload}:{store_name}"
    )
    with pytest.raises(upgrade.UpdateBlocked, match="asset_upgrade_payload_changed"):
        upgrade.review(tmp_path, target, upgrade.ASSET_V3_MODE)


@pytest.mark.parametrize(
    "state,expected",
    [
        ({}, True),
        (
            {
                "asset_observations": {
                    "x": {"status": "partial", "blocks": {"x": {"status": "partial"}}}
                }
            },
            True,
        ),
        (
            {
                "asset_observations": {
                    "x": {"status": "partial", "blocks": {"x": {"status": "loading"}}}
                }
            },
            False,
        ),
        (
            {
                "asset_observations": {
                    "x": {"status": "partial", "blocks": {"x": {"status": "error"}}}
                }
            },
            True,
        ),
        ({"asset_observations": {"x": {"status": "running"}}}, False),
        ({"data_queries": {"x": {"status": "running"}}}, False),
        ({"asset_observations": []}, False),
        (
            {
                "asset_observations": {
                    "x": {"status": "complete", "blocks": {"x": {"status": "loading"}}}
                }
            },
            False,
        ),
    ],
)
def test_asset_activity_is_not_confused_with_native_idle(state, expected):
    assert upgrade.asset_queries_idle(state) is expected


@pytest.mark.parametrize("state", ["queued", "running", "cancelling", "draining", "unknown"])
def test_history_jobs_block_resident_switching(state):
    assert not upgrade.asset_queries_idle({"asset_history_jobs": {"job": {"state": state}}})


@pytest.mark.parametrize("state", ["completed", "failed", "cancelled", "interrupted"])
def test_terminal_history_jobs_allow_resident_switching(state):
    assert upgrade.asset_queries_idle({"asset_history_jobs": {"job": {"state": state}}})


@pytest.mark.parametrize(
    "jobs", [None, [], {"job": None}, {"job": {"state": "completed", "status": "running"}}]
)
def test_malformed_history_job_activity_fails_closed(jobs):
    assert not upgrade.asset_queries_idle({"asset_history_jobs": jobs})


@pytest.mark.parametrize("profile", ASSET_PROFILES)
@pytest.mark.parametrize("scope", ["primary", "private"])
@pytest.mark.parametrize("change", ["delete", "modify", "empty", "remove_file"])
def test_asset_business_index_preservation_covers_every_scope(tmp_path, scope, change, profile):
    root = tmp_path / "research-web"
    user = tmp_path / "server/users" / str(uuid4()) / "research-web"
    value = {
        "asset_observations": {"a": {"status": "partial"}},
        "notes": {"a": "private"},
        "unknown_future_key": {"v": 0},
    }
    for folder in (root, user):
        upgrade.c.atomic(folder / "index.json", value)
    before = upgrade.asset_index_snapshot(tmp_path)
    state = {"mode": profile, "asset_index_before": before}
    upgrade.verify_asset_index(tmp_path, state)
    path = (root if scope == "primary" else user) / "index.json"
    if change == "remove_file":
        path.unlink()
    else:
        after = dict(value)
        if change == "delete":
            del after["asset_observations"]
        elif change == "modify":
            after["unknown_future_key"] = {"v": 1}
        else:
            after["notes"] = {}
        upgrade.c.atomic(path, after)
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.verify_asset_index(tmp_path, state)


def test_asset_snapshot_contains_digests_and_distinguishes_missing_from_empty(tmp_path):
    (tmp_path / "server/users").mkdir(parents=True)
    upgrade.c.atomic(
        tmp_path / "research-web/index.json", {"notes": {"body": "secret-business-note"}, "zero": 0}
    )
    before = upgrade.asset_index_snapshot(tmp_path)
    assert "secret-business-note" not in json.dumps(before)
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in before["primary"].values())
    upgrade.c.atomic(tmp_path / "research-web/index.json", {"notes": {}, "zero": 0})
    empty = upgrade.asset_index_snapshot(tmp_path)
    upgrade.c.atomic(tmp_path / "research-web/index.json", {"zero": 0})
    assert empty != before and empty != upgrade.asset_index_snapshot(tmp_path)


def test_asset_snapshot_reads_business_indexes_larger_than_metadata_records(tmp_path):
    (tmp_path / "server/users").mkdir(parents=True)
    upgrade.c.atomic(tmp_path / "research-web/index.json", {"notes": {"body": "x" * 1_200_000}})
    before = upgrade.asset_index_snapshot(tmp_path)
    assert set(before["primary"]) == {"notes"}


@pytest.mark.parametrize("bad", ["oversized", "symlink", "malformed", "list"])
def test_asset_snapshot_rejects_unsafe_or_invalid_business_index(tmp_path, monkeypatch, bad):
    (tmp_path / "server/users").mkdir(parents=True)
    root = tmp_path / "research-web"
    root.mkdir()
    path = root / "index.json"
    path.write_text("{}")
    if bad == "oversized":
        monkeypatch.setattr(upgrade, "MAX_ASSET_INDEX_BYTES", 1)
    elif bad == "symlink":
        path.rename(root / "retired.json")
        path.symlink_to(root / "retired.json")
    else:
        path.write_text("{" if bad == "malformed" else "[]")
    with pytest.raises(upgrade.UpdateBlocked, match="index_invalid"):
        upgrade.asset_index_snapshot(tmp_path)


def test_asset_snapshot_rejects_fifo_without_blocking(tmp_path):
    import os

    (tmp_path / "server/users").mkdir(parents=True)
    (tmp_path / "research-web").mkdir()
    fifo = tmp_path / "research-web/index.json"
    os.mkfifo(fifo)
    try:
        process = subprocess.run(
            [
                sys.executable,
                "-c",
                "from pathlib import Path; import sys; from research_workbench_entrypoint.resident import model_provider_upgrade as u; u.asset_index_snapshot(Path(sys.argv[1]))",
                str(tmp_path),
            ],
            cwd=Path(__file__).resolve().parents[2],
            timeout=3,
            capture_output=True,
            text=True,
            check=False,
        )
        assert process.returncode != 0 and "asset_upgrade_index_invalid" in process.stderr
    finally:
        fifo.unlink()


@pytest.mark.parametrize(
    "command,profile",
    [
        ("apply", upgrade.MODE),
        ("apply-assets", upgrade.ASSET_MODE),
        ("apply-assets-v2", upgrade.ASSET_V2_MODE),
        ("apply-assets-v3", upgrade.ASSET_V3_MODE),
        ("apply-assets-v4", upgrade.ASSET_V4_MODE),
        ("apply-assets-v5", upgrade.ASSET_V5_MODE),
        ("apply-assets-v6", upgrade.ASSET_V6_MODE),
        ("apply-assets-v7", upgrade.ASSET_V7_MODE),
        ("apply-assets-v8", upgrade.ASSET_V8_MODE),
        ("apply-assets-v9", upgrade.ASSET_V9_MODE),
        ("apply-etf-weekly", "reviewed-etf-weekly-v1"),
        ("apply-dossiers", "reviewed-research-dossiers-v1"),
        ("apply-discovery", "reviewed-discovery-v1"),
        ("apply-etf-weekly-v2", "reviewed-etf-weekly-v2"),
        ("apply-etf-historical", "reviewed-etf-historical-v1"),
        ("apply-market-history", upgrade.MARKET_HISTORY_MODE),
        ("apply-market-terminal", upgrade.MARKET_TERMINAL_MODE),
        ("apply-market-preview", "reviewed-market-preview-v1"),
        ("apply-market-breadth", "reviewed-market-breadth-v1"),
        ("apply-market", "reviewed-market-overview-v1"),
        ("apply-market-live", upgrade.MARKET_LIVE_MODE),
        ("apply-market-live-v2", upgrade.MARKET_LIVE_V2_MODE),
        ("apply-market-daily", upgrade.MARKET_DAILY_MODE),
        ("apply-fingpt", upgrade.FINGPT_MODE),
        ("apply-research-bot", upgrade.RESEARCH_BOT_MODE),
        ("apply-research-bot-freshness", upgrade.RESEARCH_BOT_V2_MODE),
        ("apply-strategy-validation", upgrade.STRATEGY_VALIDATION_MODE),
        ("apply-local-knowledge", "reviewed-local-knowledge-v1"),
        ("apply-market-gaps", "reviewed-market-gaps-v1"),
        ("recover", upgrade.MODE),
    ],
)
def test_cli_selects_only_the_closed_profile(tmp_path, monkeypatch, command, profile):
    (tmp_path / "logs").mkdir()
    calls = []

    def operate(*args, **kwargs):
        calls.append(kwargs)
        return {"status": "deployed"}

    monkeypatch.setattr(upgrade, "operate", operate)
    assert upgrade.main([command, "--home", str(tmp_path)]) == 0
    assert calls == [{"recovering": command == "recover", "mode": profile}]


@pytest.mark.parametrize(
    "profile,previous",
    [
        (upgrade.MARKET_LIVE_V2_MODE, upgrade.MARKET_LIVE_PREVIOUS),
        (upgrade.MARKET_LIVE_V2_MODE, upgrade.MARKET_LIVE_V2_PAYLOAD),
        (upgrade.MARKET_LIVE_MODE, upgrade.EVENT_PREVIOUS),
        (upgrade.MARKET_LIVE_MODE, upgrade.MARKET_LIVE_PAYLOAD),
        (upgrade.ASSET_MODE, upgrade.PREVIOUS),
        (upgrade.ASSET_V2_MODE, upgrade.PREVIOUS),
        (upgrade.ASSET_V2_MODE, upgrade.ASSET_PREVIOUS),
        (upgrade.ASSET_V3_MODE, upgrade.PREVIOUS),
        (upgrade.ASSET_V3_MODE, upgrade.ASSET_PREVIOUS),
        (upgrade.ASSET_V3_MODE, upgrade.ASSET_V2_PREVIOUS),
        (upgrade.ASSET_V3_MODE, upgrade.ASSET_V3_PAYLOAD),
        (upgrade.ASSET_V4_MODE, upgrade.PREVIOUS),
        (upgrade.ASSET_V4_MODE, upgrade.ASSET_PREVIOUS),
        (upgrade.ASSET_V4_MODE, upgrade.ASSET_V2_PREVIOUS),
        (upgrade.ASSET_V4_MODE, upgrade.ASSET_V3_PAYLOAD),
        (upgrade.ASSET_V4_MODE, upgrade.ASSET_V4_PAYLOAD),
        (upgrade.ASSET_V6_MODE, upgrade.ASSET_V5_PREVIOUS),
        (upgrade.ASSET_V6_MODE, upgrade.ASSET_V6_PAYLOAD),
        (upgrade.ASSET_V7_MODE, upgrade.ASSET_V6_PAYLOAD),
        (upgrade.ASSET_V7_MODE, upgrade.ASSET_V7_PAYLOAD),
        (upgrade.ASSET_V8_MODE, upgrade.ASSET_V7_PAYLOAD),
        (upgrade.ASSET_V9_MODE, upgrade.ASSET_V7_PAYLOAD),
        (upgrade.ASSET_V8_MODE, upgrade.ASSET_V8_PAYLOAD),
        (upgrade.ASSET_V9_MODE, upgrade.ASSET_V9_PAYLOAD),
        (upgrade.ASSET_V5_MODE, upgrade.ASSET_V4_PREVIOUS),
        (upgrade.ASSET_V5_MODE, upgrade.MARKET_GAPS_PREVIOUS),
        (upgrade.ASSET_V5_MODE, "9bc4e4cab91130647a5bc0dfa519e97f4773416a"),
        ("reviewed-market-overview-v1", upgrade.ASSET_V4_PREVIOUS),
        ("reviewed-market-overview-v1", "5de7e5f2db95b8b501905af9cfdc30e8fe84db0b"),
        (upgrade.MARKET_GAPS_MODE, upgrade.MARKET_PREVIOUS),
        (upgrade.MARKET_GAPS_MODE, upgrade.MARKET_GAPS_PAYLOAD),
        (upgrade.MARKET_TERMINAL_MODE, upgrade.MARKET_HISTORY_PREVIOUS),
        (upgrade.MARKET_TERMINAL_MODE, upgrade.MARKET_TERMINAL_PAYLOAD),
        ("reviewed-etf-weekly-v1", upgrade.ASSET_V6_PREVIOUS),
        ("reviewed-etf-weekly-v1", "25b399a42d691766d41bcafce5adbdc3b8cc3d74"),
        ("reviewed-etf-weekly-v1", "0e0022ac792eba88fba0f233524f5c8d66024569"),
        ("reviewed-etf-weekly-v1", "988046d23f9951f889a3b9d02e355ed59fd6aa65"),
        ("reviewed-etf-weekly-v2", upgrade.ASSET_V6_PREVIOUS),
        ("reviewed-etf-weekly-v2", "988046d23f9951f889a3b9d02e355ed59fd6aa65"),
        ("reviewed-etf-weekly-v2", "2e1ba701a0f33bf1dbeab79f1f9984f320d33a24"),
        ("reviewed-etf-weekly-v2", "56709a8dbb6e01d2ab17b64533319e199ebef86f"),
        ("reviewed-etf-historical-v1", "5343e18d9f203a87f2d958218e4288afa527711f"),
        ("reviewed-etf-historical-v1", "fc96be6d147721af080619179cdad1966b26ae8f"),
        ("reviewed-etf-historical-v1", "bb4d2e657872ecb24df5bb0e89f571b4600b84d1"),
    ],
)
def test_asset_journal_cannot_select_the_legacy_previous(profile, previous):
    state = {
        "transaction": str(uuid4()),
        "version": 4,
        "mode": profile,
        "previous": previous,
        "model_before": {
            "provider": "fixture",
            "model": "fixture",
            "credential_configured": True,
            "credential_storage": "fixture",
        },
    }
    with pytest.raises(upgrade.UpdateBlocked, match="journal_invalid"):
        upgrade.validate_state(Path("/unused"), state)


class Operations:
    def __init__(self, *, busy=False, fail=None):
        self.busy, self.fail = busy, fail
        self.events = []

    def idle(self):
        self.events.append("idle")
        return not self.busy

    def checkpoint(self, state, phase):
        self.events.append("journal:" + phase)
        state["phase"] = phase

    def action(self, name, state):
        self.events.append(name)
        if name == self.fail:
            raise RuntimeError("synthetic_failure")

    def finish(self, state, result):
        self.events.append("finish:" + result)
        return {"status": result, "preserved": True}


def test_running_or_unknown_never_journals_or_stops():
    ops = Operations(busy=True)
    assert upgrade.execute(ops, {})["status"] == "deferred"
    assert ops.events == ["idle"]


def test_success_persists_intent_before_every_effect():
    ops = Operations()
    assert upgrade.execute(ops, {})["status"] == "deployed"
    assert ops.events[-1] == "finish:deployed"
    for i, event in enumerate(ops.events):
        if event in upgrade.FORWARD:
            assert ops.events[i - 1] == "journal:" + event


@pytest.mark.parametrize("failed", upgrade.FORWARD)
def test_every_forward_failure_restores_both_services(failed):
    ops = Operations(fail=failed)
    assert upgrade.execute(ops, {})["status"] == "rolled_back"
    assert "restore_sources_and_wheel" in ops.events
    assert "verify_previous" in ops.events
    assert ops.events[-1] == "finish:rolled_back"


@pytest.mark.parametrize("phase", upgrade.FORWARD + upgrade.BACKWARD)
def test_interrupted_phase_always_recovers_the_previous_version(phase):
    ops = Operations()
    result = upgrade.execute(ops, {"phase": phase}, recovering=True)
    assert result["status"] == "rolled_back"
    assert not any(step in ops.events for step in upgrade.FORWARD if step != "stop_gateway")


@pytest.mark.parametrize("failed", upgrade.BACKWARD)
def test_failed_rollback_retains_recovery_not_success(failed):
    ops = Operations(fail=failed)
    assert upgrade.execute(ops, {}, recovering=True)["status"] == "recovery_required"
    assert not any(e.startswith("finish:") for e in ops.events)


def test_activity_becoming_unknown_before_rollback_keeps_fence():
    ops = Operations(busy=True)
    assert upgrade.execute(ops, {}, recovering=True)["status"] == "recovery_required"
    assert ops.events == ["idle"]


def test_busy_during_signal_drain_does_not_retry_or_force_stop():
    class BusyDrain(Operations):
        def action(self, name, state):
            super().action(name, state)
            if name == "stop_gateway":
                raise MaintenanceBusy("synthetic_drain_pending")

    ops = BusyDrain()
    assert upgrade.execute(ops, {})["status"] == "recovery_required"
    assert ops.events.count("stop_gateway") == 1
    assert "restore_sources_and_wheel" not in ops.events


@pytest.mark.parametrize("action", ["verify_target", "verify_previous"])
def test_reviewed_final_verification_waits_for_startup_activity(monkeypatch, action):
    ops = object.__new__(upgrade.Operations)
    ops.state = {"mode": upgrade.REVIEWED_MODE}
    calls, sleeps = [], []

    def verify(previous):
        calls.append(previous)
        if len(calls) < 3:
            raise MaintenanceBusy("research_active_or_unknown")

    monkeypatch.setattr(ops, "verify", verify)
    monkeypatch.setattr(upgrade.time, "sleep", sleeps.append)
    monkeypatch.setattr(upgrade.time, "monotonic", lambda: 0)
    ops.action(action, ops.state)
    assert calls == [action == "verify_previous"] * 3
    assert len(sleeps) == 2


@pytest.mark.parametrize("mode", [upgrade.REVIEWED_MODE, upgrade.FINGPT_MODE])
def test_final_verification_keeps_busy_deadline_and_old_profiles(monkeypatch, mode):
    ops = object.__new__(upgrade.Operations)
    ops.state = {"mode": mode}
    calls = []

    def verify(previous):
        calls.append(previous)
        raise MaintenanceBusy("research_active_or_unknown")

    clock = iter([0, 30])
    monkeypatch.setattr(ops, "verify", verify)
    monkeypatch.setattr(upgrade.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(upgrade.time, "sleep", lambda _: pytest.fail("deadline passed"))
    with pytest.raises(MaintenanceBusy):
        ops.action("verify_target", ops.state)
    assert calls == [False]


def test_reviewed_final_verification_does_not_retry_integrity_failure(monkeypatch):
    ops = object.__new__(upgrade.Operations)
    ops.state = {"mode": upgrade.REVIEWED_MODE}
    monkeypatch.setattr(
        ops, "verify", lambda _: (_ for _ in ()).throw(upgrade.UpdateBlocked("changed"))
    )
    monkeypatch.setattr(upgrade.time, "sleep", lambda _: pytest.fail("integrity failure"))
    with pytest.raises(upgrade.UpdateBlocked, match="changed"):
        ops.action("verify_target", ops.state)


def test_reviewed_final_verification_never_starts_retry_after_deadline(monkeypatch):
    ops = object.__new__(upgrade.Operations)
    ops.state = {"mode": upgrade.REVIEWED_MODE}
    calls, sleeps = [], []

    def verify(previous):
        calls.append(previous)
        raise MaintenanceBusy("research_active_or_unknown")

    clock = iter([0, 29.8, 30.3])
    monkeypatch.setattr(ops, "verify", verify)
    monkeypatch.setattr(upgrade.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(upgrade.time, "sleep", sleeps.append)
    with pytest.raises(MaintenanceBusy):
        ops.action("verify_target", ops.state)
    assert calls == [False]
    assert sleeps == pytest.approx([0.2])


def test_real_birth_fence_reservations_are_not_native_owners(tmp_path):
    server = tmp_path / "server"
    server.mkdir(mode=0o700)
    users = [str(uuid4()), str(uuid4())]
    (server / "users").mkdir(mode=0o700)
    for user in users:
        (server / "users" / user).mkdir(mode=0o700)
        (server / "users" / user / "state").mkdir(mode=0o700)
    with sqlite3.connect(server / "accounts.sqlite3") as db:
        db.execute("CREATE TABLE accounts(id TEXT PRIMARY KEY)")
        db.executemany("INSERT INTO accounts VALUES (?)", [(x,) for x in users])
    (server / "accounts.sqlite3").chmod(0o600)
    with BirthFence(server, users[0]) as fence:
        assert upgrade.reserved_owners(server, fence.transaction) is True
        assert len(list((server / "users").glob("*/state/owner.json"))) == 2
        marker = server / "users" / users[0] / "state/owner.json/reservation"
        marker.write_text("foreign")
        assert upgrade.reserved_owners(server, fence.transaction) is False
        marker.write_text(fence.transaction)
        assert upgrade.reserved_owners(server, str(uuid4())) is False
    assert upgrade.reserved_owners(server, fence.transaction) is True


def test_real_native_owner_is_never_ignored(tmp_path):
    owner = tmp_path / "users" / str(uuid4()) / "state/owner.json"
    owner.parent.mkdir(parents=True)
    owner.write_text("{}")
    assert upgrade.reserved_owners(tmp_path, str(uuid4())) is False


def gateway_ops(tmp_path, monkeypatch):
    ops = upgrade.Operations.__new__(upgrade.Operations)
    plist = tmp_path / "gateway.plist"
    plist.write_bytes(plistlib.dumps({"ProgramArguments": ["/python"]}))
    ops.server = tmp_path
    ops.state = {
        "gateway_plist": str(plist),
        "gateway_plist_sha256": upgrade.c.digest(plist),
        "gateway_project": "/gateway",
        "gateway_command": "/python -m gateway",
    }
    monkeypatch.setattr(upgrade.g, "no_private_processes", lambda _root: None)
    return ops, f"path = {plist}\nprogram = /python\nworking directory = /gateway\n"


def test_loaded_no_pid_job_is_booted_out_and_proved_retired(tmp_path, monkeypatch):
    ops, raw = gateway_ops(tmp_path, monkeypatch)
    live = {"loaded": True}
    monkeypatch.setattr(upgrade.g, "job_state", lambda: raw if live["loaded"] else None)
    monkeypatch.setattr(upgrade.g, "job_pid", lambda: None)
    monkeypatch.setattr(upgrade.g, "listener_pids", lambda: set())
    monkeypatch.setattr(upgrade.g, "bootout_after_drain", lambda _p: live.update(loaded=False))
    ops.stop_gateway()
    assert live["loaded"] is False


def test_loaded_no_pid_unknown_job_never_receives_signal(tmp_path, monkeypatch):
    ops, raw = gateway_ops(tmp_path, monkeypatch)
    monkeypatch.setattr(upgrade.g, "job_state", lambda: raw.replace("/python", "/unknown"))
    monkeypatch.setattr(upgrade.g, "job_pid", lambda: None)
    monkeypatch.setattr(upgrade.g, "listener_pids", lambda: set())
    monkeypatch.setattr(
        upgrade.g, "bootout_after_drain", lambda _p: pytest.fail("must not stop unknown job")
    )
    with pytest.raises(MaintenanceBusy, match="process_unknown"):
        ops.stop_gateway()


def test_apply_executor_must_come_from_the_reviewed_source(tmp_path):
    with pytest.raises(upgrade.UpdateBlocked, match="executor_unverified"):
        upgrade.validate_executor(tmp_path, "a" * 40)


def test_older_frozen_executor_cannot_consume_new_transaction(tmp_path, monkeypatch):
    old, new = tmp_path / "old.pyz", tmp_path / "new.pyz"
    monkeypatch.setattr(upgrade, "__file__", str(old) + "/resident/model_provider_upgrade.py")
    monkeypatch.setattr(upgrade.sys, "argv", [str(old)])
    state = {"recovery": {"artifact": str(new), "sha256": "a" * 64}}
    with pytest.raises(upgrade.UpdateBlocked, match="other_model_recovery_version"):
        upgrade.validate_executor(tmp_path, "a" * 40, state)


def test_gateway_intent_is_durable_before_primary_journal(tmp_path, monkeypatch):
    ops = upgrade.Operations.__new__(upgrade.Operations)
    ops.root = tmp_path / "resident"
    ops.server = tmp_path / "server"
    ops.fence = SimpleNamespace(retain=False)
    state = {k: {} for k in ["new_wheel", "old_wheel", "manifest", "proof"]}
    state.update(
        previous=upgrade.PREVIOUS,
        target="a" * 40,
        config={"private_origin": "https://fixture.tail.ts.net"},
    )
    events = []
    monkeypatch.setattr(upgrade, "verify_serve", lambda _origin, _mode=None: None)
    monkeypatch.setattr(upgrade, "verify_private_fence", lambda _origin: events.append("https503"))
    monkeypatch.setattr(upgrade.g, "write_upgrade_journal", lambda _p, _s: events.append("gateway"))
    monkeypatch.setattr(upgrade.c, "atomic", lambda _p, _s: events.append("primary"))
    ops.checkpoint(state, "prepared")
    assert events == ["gateway", "https503", "primary"]
    assert ops.fence.retain is True


def test_gateway_only_crash_retains_birth_fence_without_claiming_primary_intent(
    tmp_path, monkeypatch
):
    ops = upgrade.Operations.__new__(upgrade.Operations)
    ops.root = tmp_path / "resident"
    ops.server = tmp_path / "server"
    ops.fence = SimpleNamespace(retain=False)
    state = {k: {} for k in ["new_wheel", "old_wheel", "manifest", "proof"]}
    state.update(
        previous=upgrade.PREVIOUS,
        target="a" * 40,
        config={"private_origin": "https://fixture.tail.ts.net"},
    )
    monkeypatch.setattr(upgrade, "verify_serve", lambda _origin, _mode=None: None)
    monkeypatch.setattr(upgrade.g, "write_upgrade_journal", lambda _p, _s: None)
    monkeypatch.setattr(
        upgrade, "verify_private_fence", lambda _origin: (_ for _ in ()).throw(SystemExit("crash"))
    )
    monkeypatch.setattr(
        upgrade.c, "atomic", lambda _p, _s: pytest.fail("primary must not be written")
    )
    with pytest.raises(SystemExit):
        ops.checkpoint(state, "prepared")
    assert ops.fence.retain is True


def test_actual_gateway_health_field_is_used(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.research_web.multiuser.accounts import AccountStore
    from app.research_web.multiuser.gateway import create_gateway

    class Pool:
        deployment_path = tmp_path / "deployment.json"

        async def health(self):
            return {"status": "ready", "revision": "a" * 40, "primary_last_verified": True}

        async def close(self):
            pass

    Pool.deployment_path.write_text("{}")
    app = create_gateway(AccountStore(tmp_path / "accounts"), Pool(), origin="http://localhost")
    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/api/server/health").json()
        assert client.get("/").status_code == 503
    assert response["deployment_fenced"] is True and "resident_fenced" not in response
    ops = upgrade.Operations.__new__(upgrade.Operations)
    ops.home = tmp_path
    ops.server = tmp_path / "server"
    ops.server.mkdir()
    (ops.server / "resident.json").write_text("{}")
    ops.state = {
        "target": "a" * 40,
        "config": {"private_origin": "http://localhost", "web_port": 8088},
        "before": {},
        "model_before": {"provider": "fixture", "model": "fixture", "credential_configured": False},
    }
    monkeypatch.setattr(upgrade.g, "verify_primary", lambda *_a, **_k: None)
    monkeypatch.setattr(upgrade.g, "health", lambda *_a, **_k: None)
    monkeypatch.setattr(upgrade.g, "preserved", lambda *_: None)
    monkeypatch.setattr(upgrade, "model_metadata", lambda _config: ops.state["model_before"])
    monkeypatch.setattr(
        upgrade,
        "request_json",
        lambda url: (
            {"items": [{"active": True, **ops.state["model_before"]}]}
            if url.endswith("/model-profiles")
            else response
        ),
    )
    ops.verify(False)


@pytest.mark.parametrize("profile", [upgrade.MODE, *ASSET_PROFILES])
def test_immutable_old_controller_cannot_clear_primary_journal_under_gateway_fence(
    tmp_path, monkeypatch, profile
):
    """Execute the actual installed controller module, not the mutable new source."""
    import contextlib
    import hashlib
    import importlib.machinery
    import importlib.util
    import urllib.error

    import app.research_web.service_manager as manager_module

    previous = upgrade.previous_for(profile)
    fixture = (
        Path(__file__).parents[1]
        / "fixtures/research_web/model_provider_original_controller.py.txt"
    )
    raw = fixture.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == upgrade.CONTROLLER_MODULE_SHA256
    loader = importlib.machinery.SourceFileLoader(
        "research_workbench_entrypoint.resident.original_controller_fixture", str(fixture)
    )
    spec = importlib.util.spec_from_loader(loader.name, loader)
    original = importlib.util.module_from_spec(spec)
    loader.exec_module(original)
    home = tmp_path.resolve()
    root = home / "resident"
    root.mkdir(mode=0o700)
    project = home / "project"
    for p in [root / "artifacts", home / "install", home / "server/run", project]:
        p.mkdir(parents=True, exist_ok=True, mode=0o700)
    wheel = root / "artifacts/old.whl"
    wheel.write_bytes(b"fixture")
    record = {
        "previous": previous,
        "target": "b" * 40,
        "manifest": {"status": "installed", "code_commit": "b" * 40},
        "new_wheel": {"path": str(wheel), "sha256": original.digest(wheel)},
        "old_wheel": {"path": str(wheel), "sha256": original.digest(wheel)},
    }
    original.atomic(root / "transaction.json", record)
    original.atomic(home / "server/run/gateway-upgrade.json", {"version": 4, "mode": profile})
    code = {"revision": "b" * 40}
    events = []

    class Manager:
        def __init__(self, **_kwargs):
            pass

        def _installation_start_scope(self):
            return contextlib.nullcontext(object())

        def _stop_locked(self):
            events.append("old-stop-primary")

        def _start_installed(self, *_args, **_kwargs):
            events.append("old-start-primary")

        def status(self):
            return {
                "services": {
                    "web": {"running": True, "healthy": True, "port": 8088},
                    "runtime": {"running": True, "healthy": True, "port": 3081},
                }
            }

    def git(_project, *args):
        if args[:2] == ("rev-parse", "HEAD"):
            return code["revision"]
        if args[:2] == ("switch", "--detach"):
            code["revision"] = args[2]
            return ""
        pytest.fail("unexpected frozen Git call")

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, *_):
            return b"<html>actual local primary fixture</html>"

    class Opener:
        def open(self, url, **_kwargs):
            if url.startswith("https://fixture.tail.ts.net"):
                assert (home / "server/run/gateway-upgrade.json").exists()
                raise urllib.error.HTTPError(url, 503, "server_maintenance", {}, None)
            return Response()

    monkeypatch.setattr(manager_module, "WebServiceManager", Manager)
    monkeypatch.setattr(
        original,
        "configured",
        lambda _h: (
            root,
            {
                "project": str(project),
                "web_port": 8088,
                "runtime_port": 3081,
                "node": "/node",
                "private_origin": "https://fixture.tail.ts.net",
            },
        ),
    )
    monkeypatch.setattr(original, "environment", lambda *_: None)
    monkeypatch.setattr(original, "git", git)
    monkeypatch.setattr(original, "clean", lambda *_: None)
    monkeypatch.setattr(original, "run", lambda *_a, **_k: None)
    monkeypatch.setattr(original, "fixed_ports", lambda *_: contextlib.nullcontext())
    monkeypatch.setattr(upgrade.urllib.request, "build_opener", lambda *_: Opener())
    monkeypatch.setenv("RESEARCH_RESIDENT_REVISION", "test-sentinel")
    with pytest.raises(urllib.error.HTTPError):
        original.bridge_main(home, "recover")
    assert code["revision"] == previous
    assert events == ["old-stop-primary", "old-start-primary"]
    assert (root / "transaction.json").exists()
    assert (home / "server/run/gateway-upgrade.json").exists()
    # The new recovery accepts the known previous primary and still restores both roles.
    recovery = Operations()
    assert (
        upgrade.execute(recovery, {"phase": "start_gateway"}, recovering=True)["status"]
        == "rolled_back"
    )


@pytest.mark.parametrize("bad", ["redirect", "primary-html", "network", "wrong-status"])
def test_private_root_must_really_be_fenced_without_redirect(monkeypatch, bad):
    import urllib.error

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    class Opener:
        def open(self, *_a, **_k):
            if bad == "network":
                raise urllib.error.URLError("synthetic")
            if bad != "primary-html":
                raise urllib.error.HTTPError(
                    "https://fixture/", 301 if bad == "redirect" else 502, "synthetic", {}, None
                )
            return Response()

    monkeypatch.setattr(upgrade.urllib.request, "build_opener", lambda *_: Opener())
    with pytest.raises((upgrade.UpdateBlocked, urllib.error.URLError)):
        upgrade.verify_private_fence("https://fixture")


def test_private_fence_accepts_only_503(monkeypatch):
    import urllib.error

    class Opener:
        def open(self, *_a, **_k):
            raise urllib.error.HTTPError("https://fixture/", 503, "synthetic", {}, None)

    monkeypatch.setattr(upgrade.urllib.request, "build_opener", lambda *_: Opener())
    upgrade.verify_private_fence("https://fixture")


@pytest.fixture
def real_operations(tmp_path, monkeypatch, request):
    """Run real journals, reservations, configuration and operation methods; fake OS effects."""
    import app.research_web.multiuser.resident_binding as binding_module

    profile = getattr(request, "param", upgrade.MODE)
    mode, mcp_enabled = profile[:2] if isinstance(profile, tuple) else (profile, True)
    dynamic_fingpt = isinstance(profile, tuple) and len(profile) == 3 and profile[2] == "dynamic"
    if mode == upgrade.STORAGE_IDENTITY_MODE:
        monkeypatch.setattr(upgrade, "STORAGE_IDENTITY_PREVIOUS", "a" * 40)
    previous = "065" + "1" * 37 if dynamic_fingpt else upgrade.previous_for(mode)
    home = tmp_path.resolve()
    root, server = home / "resident", home / "server"
    primary, gateway = home / "primary", home / "gateway"
    for p in (root, server, primary, gateway, home / "research-web"):
        p.mkdir(mode=0o700)
    (server / "run").mkdir(mode=0o700)
    (server / "users").mkdir(mode=0o700)
    uid = str(uuid4())
    for p in (server / "users" / uid, server / "users" / uid / "state"):
        p.mkdir(mode=0o700)
    with sqlite3.connect(server / "accounts.sqlite3") as db:
        db.execute("CREATE TABLE accounts(id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO accounts VALUES (?)", (uid,))
    (server / "accounts.sqlite3").chmod(0o600)
    upgrade.c.atomic(
        home / "research-web/index.json",
        {"sessions": {"kept": {"title": "preserved session"}}, "automation_runs": {}},
    )
    body = home / "research-web/sessions/kept/body.txt"
    body.parent.mkdir(parents=True, mode=0o700)
    body.write_bytes(b"private fixture remains intact")
    config = {
        "project": str(primary),
        "baseline": "known",
        "web_port": 8088,
        "runtime_port": 3081,
        "node": "/node",
        "private_origin": "https://fixture.tail.ts.net",
        "source_common": str(home / ".git"),
    }
    binding = {
        "primary_user_id": uid,
        "home": str(home),
        "project": str(primary),
        "revision": previous,
        "web_port": 8088,
        "runtime_port": 3081,
        "project_identity": [1, 2],
        "data_identity": [3, 4],
    }
    gw = {
        "project": str(gateway),
        "revision": previous,
        "binding": binding,
        "origin": config["private_origin"],
    }
    if mode in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        gw["mcp_readonly_enabled"] = False
    if mode in {*upgrade.ATTACHED_MCP_PRESERVATION_MODES, upgrade.FINGPT_MODE}:
        gw["mcp_readonly_enabled"] = mcp_enabled
    manifest = {"code_commit": previous, "status": "installed", "web_lock_sha256": "c" * 64}
    accepted = {"target": previous, "sentinel": "previous-accepted"}
    for path, value in (
        (root / "config.json", config),
        (server / "resident.json", gw),
        (home / "install/manifest.json", manifest),
        (root / "accepted.json", accepted),
        (root / "candidate.json", accepted),
    ):
        upgrade.c.atomic(path, value)
    plist = home / "gateway.plist"
    plist.write_bytes(plistlib.dumps({"ProgramArguments": ["/python"]}))
    wheel = root / "old.whl"
    wheel.write_bytes(b"fixture wheel")
    state = {
        "version": 4,
        "mode": mode,
        "phase": "prepared",
        "transaction": str(uuid4()),
        "previous": previous,
        "target": "b" * 40,
        "primary_project": str(primary),
        "gateway_project": str(gateway),
        "config": config,
        "gateway_config": gw,
        "gateway_plist": str(plist),
        "gateway_plist_sha256": upgrade.c.digest(plist),
        "gateway_command": "/python -m gateway",
        "manifest": manifest,
        "accepted": accepted,
        "candidate_before": accepted,
        "before": upgrade.g.preservation(home),
        "new_wheel": {"path": str(wheel), "sha256": upgrade.c.digest(wheel)},
        "old_wheel": {"path": str(wheel), "sha256": upgrade.c.digest(wheel)},
        "proof": {"qualified": True},
        "reviewed": {"fixture": "blob"},
    }
    state["model_before"] = {
        "provider": "deepseek-official",
        "model": "deepseek-flash",
        "credential_configured": True,
        "credential_storage": "system_keychain",
    }
    if dynamic_fingpt:
        state["source_repository"] = {"common": config["source_common"], "identity": [7, 8]}
    if mode in upgrade.EVENT_PRESERVATION_MODES:
        state["event_schedules_before"] = upgrade.event_schedules_disabled(home)
    if mode in upgrade.ASSET_MODES:
        state["asset_index_before"] = upgrade.asset_index_snapshot(home)
    if mode in upgrade.ATTACHED_MCP_PRESERVATION_MODES:
        state["research_bot_mcp_before"] = mcp_enabled
    system = {
        "primary": previous,
        "gateway": previous,
        "running": True,
        "loaded": True,
        "pid": 900001,
        "active": False,
        "fail": None,
        "failed": False,
        "events": [],
    }

    def job():
        return (
            f"path = {plist}\nprogram = /python\nworking directory = {gateway}\n"
            if system["loaded"]
            else None
        )

    monkeypatch.setattr(upgrade.g, "job_state", job)
    monkeypatch.setattr(upgrade.g, "job_pid", lambda: system["pid"] if system["loaded"] else None)
    monkeypatch.setattr(
        upgrade.g,
        "listener_pids",
        lambda: {system["pid"]} if system["loaded"] and system["pid"] else set(),
    )
    monkeypatch.setattr(
        upgrade.g, "process", lambda _pid: "Wed Oct 21 10:00:00 2026 /python -m gateway"
    )
    monkeypatch.setattr(upgrade.g, "native_image", lambda _pid: Path("/python"))
    monkeypatch.setattr(upgrade.g, "no_children", lambda _pid: None)
    monkeypatch.setattr(upgrade.g, "no_private_processes", lambda _root: None)

    def drain(*_args):
        assert (server / "run/gateway-upgrade.json").exists()
        system["events"].append("SIGTERM")
        system["pid"] = None

    monkeypatch.setattr(upgrade.g, "graceful_drain", drain)
    monkeypatch.setattr(
        upgrade.g, "bootout_after_drain", lambda _p: system.update(loaded=False, pid=None)
    )
    monkeypatch.setattr(upgrade.g, "bootstrap", lambda _p: system.update(loaded=True, pid=900002))

    def git(project, *args, timeout=30):
        role = "primary" if Path(project) == primary else "gateway"
        if args == ("rev-parse", "HEAD"):
            return system[role]
        if args[:2] == ("switch", "--detach"):
            assert not system["loaded"] and not system["running"]
            system[role] = args[2]
            system.setdefault("checkout_attempts", []).append((role, args[2], timeout))
            if (
                role == "gateway"
                and args[2] == state["target"]
                and system.get("checkout_completion_seconds", 0) > timeout
            ):
                raise upgrade.UpdateBlocked("resident_command_unavailable")
            return ""
        pytest.fail("unexpected fixture Git operation")

    monkeypatch.setattr(upgrade.c, "git", git)
    monkeypatch.setattr(
        upgrade.c,
        "clean",
        lambda project, sha: (
            None if git(project, "rev-parse", "HEAD") == sha else pytest.fail("dirty source")
        ),
    )

    def install(argv, *, cwd=None, timeout=30):
        assert not system["loaded"] and not system["running"]
        if argv[0] == "/usr/bin/git":
            assert argv[:6] == [
                "/usr/bin/git",
                "-c",
                "gc.auto=0",
                "-c",
                "maintenance.auto=false",
                "switch",
            ]
            return git(cwd, *argv[5:], timeout=timeout)
        system["events"].append("pip-no-deps")

    monkeypatch.setattr(upgrade.c, "run", install)
    monkeypatch.setattr(upgrade, "verify_serve", lambda _origin, _mode=None: None)
    monkeypatch.setattr(
        upgrade,
        "verify_private_fence",
        lambda _origin: (
            None
            if (server / "run/gateway-upgrade.json").exists()
            else pytest.fail("no global fence")
        ),
    )
    monkeypatch.setattr(upgrade, "ports_are_free", lambda _ports: True)
    import contextlib

    monkeypatch.setattr(upgrade.c, "fixed_ports", lambda *_args: contextlib.nullcontext())

    def health(value, *, fenced):
        assert system["loaded"] and value["revision"] == system["gateway"]
        assert fenced is True and (server / "run/gateway-upgrade.json").exists()

    monkeypatch.setattr(upgrade.g, "health", health)
    monkeypatch.setattr(upgrade.g, "wait_health", health)

    def verify_primary(_home, sha, **kwargs):
        assert system["running"] and system["primary"] == sha and not system["active"]

    monkeypatch.setattr(upgrade.g, "verify_primary", verify_primary)

    def request(url):
        if url.endswith("/api/research/market"):
            return {"inflight": []}
        if url.endswith("/api/research/research-bots"):
            return {"items": [], "latest_runs": []}
        if url.endswith("/api/research/runtime"):
            return {"connected": True, "health_check_passed": True, **state["model_before"]}
        if url.endswith("/api/research/model-profiles"):
            return {"items": [{"active": True, **state["model_before"]}]}
        if url.endswith("/api/server/health"):
            return {
                "status": "ready",
                "primary_last_verified": True,
                "revision": system["gateway"],
                "deployment_fenced": (server / "run/gateway-upgrade.json").exists(),
                **(
                    {"mcp_readonly_enabled": False}
                    if mode in upgrade.EVENT_PRESERVATION_MODES
                    else (
                        {"mcp_readonly_enabled": mcp_enabled}
                        if mode in upgrade.ATTACHED_MCP_PRESERVATION_MODES
                        else {}
                    )
                ),
                **(
                    {
                        "mcp_readonly_enabled": True,
                        "alphadesk_qa": system["gateway"] == state["target"],
                    }
                    if mode == upgrade.FINGPT_MODE
                    else {}
                ),
            }
        return {
            "enabled": True,
            "revision": system["primary"],
            "active": system["active"],
            **(
                {"alphadesk_qa": system["primary"] == state["target"]}
                if mode == upgrade.FINGPT_MODE
                else {}
            ),
        }

    monkeypatch.setattr(upgrade, "request_json", request)
    monkeypatch.setattr(
        upgrade, "read_event_gateway_health", lambda _config: request("/api/server/health")
    )
    fake_binding = SimpleNamespace(
        verify=lambda: {"revision": system["primary"]},
        public_config=lambda: {
            **binding,
            "revision": system["primary"],
            "project_identity": tuple(binding["project_identity"]),
            "data_identity": tuple(binding["data_identity"]),
        },
    )
    monkeypatch.setattr(
        binding_module.LegacyBinding, "discover", classmethod(lambda *_args: fake_binding)
    )

    class Manager:
        def status(self):
            return {
                "services": {
                    role: {"running": system["running"], "healthy": system["running"]}
                    for role in ("web", "runtime")
                }
            }

        def _service_probes(self):
            return [SimpleNamespace(role="runtime")]

        def _active_research_read_only(self, _runtime):
            if mode in {
                *upgrade.EVENT_PRESERVATION_MODES,
                *upgrade.ATTACHED_MCP_PRESERVATION_MODES,
                upgrade.FINGPT_MODE,
            }:
                return ["active"] if system["active"] is not False else []
            return system["active"] is not False

        def _stop_locked(self):
            assert not system["active"] and (root / "transaction.json").exists()
            system["running"] = False

        def _start_installed(self, *_args, **_kwargs):
            assert (root / "transaction.json").exists()
            system["running"] = True

    class CheckedOperations(upgrade.Operations):
        def action(self, name, record):
            assert record["phase"] == name
            super().action(name, record)
            if system["fail"] == name and not system["failed"]:
                system["failed"] = True
                raise RuntimeError("synthetic after-effect failure")

    config["repository"] = "fixture"
    upgrade.c.atomic(root / "config.json", config)
    for role in ("primary", "gateway"):
        project_info = (home / role).stat()
        state[role + "_identity"] = [project_info.st_dev, project_info.st_ino]
        state[role + "_repository"] = {"common": str(home / role / ".git"), "identity": [1, 2]}
    monkeypatch.setattr(
        upgrade,
        "repository_identity",
        lambda project, _repository: state[
            ("primary" if project == primary else "gateway") + "_repository"
        ],
    )
    if mode in {
        *upgrade.EVENT_PRESERVATION_MODES,
        *upgrade.ATTACHED_MCP_PRESERVATION_MODES,
        upgrade.FINGPT_MODE,
    }:
        # This phase/recovery fixture already substitutes g.verify_primary;
        # actual operate protocol tests below retain both real primary verifiers.
        monkeypatch.setattr(
            upgrade, "weekly_primary_identity_precheck", lambda *_: {"active": system["active"]}
        )
    monkeypatch.setenv("RESEARCH_RESIDENT_REVISION", "test-sentinel")
    return (
        home,
        state,
        system,
        lambda fence: CheckedOperations(home, state, Manager(), object(), fence),
        uid,
    )


@pytest.mark.parametrize("failed", [None, *upgrade.FORWARD])
def test_real_operation_methods_converge_and_preserve_data(real_operations, failed):
    home, state, system, make, uid = real_operations
    system["fail"] = failed
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state)
    expected = state["target"] if failed is None else upgrade.PREVIOUS
    assert result["status"] == ("deployed" if failed is None else "rolled_back")
    assert system["primary"] == system["gateway"] == expected
    assert system["running"] and system["loaded"]
    assert not (home / "resident/transaction.json").exists()
    assert not (home / "server/run/gateway-upgrade.json").exists()
    assert not (home / "server/run/birth-fence.json").exists()
    assert json.loads((home / "install/manifest.json").read_text())["code_commit"] == expected


@pytest.fixture
def attached_mcp_operate(real_operations, monkeypatch):
    """Keep real operate/fence/configuration/preservation; replace source and OS effects."""
    from contextlib import closing, contextmanager

    from app.research_web import service_manager

    home, state, system, make, _uid = real_operations
    root, server = home / "resident", home / "server"
    source = home / "reviewed-source"
    source.mkdir(mode=0o700)
    config = state["config"]
    config.update(artifact=str(root / "controller.pyz"), gh="/fixture-gh")
    controller = b"reviewed fixture controller"
    with zipfile.ZipFile(root / "controller.pyz", "w") as archive:
        archive.writestr("resident/controller.py", controller)
    monkeypatch.setattr(upgrade, "CONTROLLER_SHA256", upgrade.c.digest(root / "controller.pyz"))
    monkeypatch.setattr(upgrade, "CONTROLLER_MODULE_SHA256", hashlib.sha256(controller).hexdigest())
    config["artifact_sha256"] = upgrade.CONTROLLER_SHA256
    upgrade.c.atomic(root / "config.json", config)
    primary = Path(state["primary_project"])
    argv = [
        str(primary / ".venv/bin/python"),
        "-m",
        "app.research_web.multiuser.resident",
        "--root",
        str(server),
    ]
    plist = home / "Library/LaunchAgents" / (upgrade.g.LABEL + ".plist")
    plist.parent.mkdir(parents=True, mode=0o700)
    plist.write_bytes(
        plistlib.dumps(
            {
                "ProgramArguments": argv,
                "WorkingDirectory": state["gateway_project"],
                "Label": upgrade.g.LABEL,
            }
        )
    )
    state.update(
        gateway_plist=str(plist),
        gateway_plist_sha256=upgrade.c.digest(plist),
        gateway_command=" ".join(argv),
    )
    monkeypatch.setattr(
        upgrade.g,
        "job_state",
        lambda: (
            f"path = {plist}\nprogram = {argv[0]}\n"
            f"working directory = {state['gateway_project']}\n"
            if system["loaded"]
            else None
        ),
    )
    monkeypatch.setattr(upgrade.Path, "home", classmethod(lambda _cls: home))
    monkeypatch.setattr(
        upgrade, "sys", SimpleNamespace(platform="darwin", prefix=str(primary / ".venv"))
    )
    monkeypatch.setattr(upgrade.g, "process", lambda _pid: "a b c d e " + " ".join(argv))
    monkeypatch.setattr(upgrade.g, "verify_signal_contract", lambda: None)
    monkeypatch.setattr(upgrade.c, "configured", lambda _home: (root, config))
    monkeypatch.setattr(upgrade.c, "environment", lambda *_args: None)
    monkeypatch.setattr(upgrade, "validate_executor", lambda *_args: None)
    monkeypatch.setattr(upgrade, "review", lambda *_args: state["reviewed"])
    monkeypatch.setattr(upgrade, "verify_retention", lambda *_args: None)
    monkeypatch.setattr(upgrade, "verify_supervisor", lambda *_args: "fixture-supervisor")
    monkeypatch.setattr(upgrade, "install_recovery", lambda *_args: {})
    # Repository/source/recovery qualification has its own real-Git matrix. This
    # fixture retains the actual configuration validator at both entry points.
    validate_configuration = upgrade.validate_configuration
    monkeypatch.setattr(
        upgrade,
        "validate_state",
        lambda path, value, **_kwargs: validate_configuration(path, value),
    )
    monkeypatch.setattr(upgrade, "build_release_wheel", lambda *_args: state["old_wheel"])
    real_git, real_clean = upgrade.c.git, upgrade.c.clean
    artifact_source = root / "artifacts" / state["target"] / "source"

    def git(project, *args, **kwargs):
        if Path(project) in (source, artifact_source):
            if args == ("rev-parse", "HEAD"):
                return state["target"]
            if args == ("rev-parse", "--path-format=absolute", "--git-common-dir"):
                return config["source_common"]
            if args[:2] == ("worktree", "add"):
                Path(args[3]).mkdir(mode=0o700)
                return ""
        if args[:2] == ("cat-file", "-e"):
            return ""
        return real_git(project, *args, **kwargs)

    monkeypatch.setattr(upgrade.c, "git", git)
    monkeypatch.setattr(
        upgrade.c,
        "clean",
        lambda project, sha: (
            None
            if Path(project) in (source, artifact_source) and sha == state["target"]
            else real_clean(project, sha)
        ),
    )

    class Evidence:
        def __init__(self, *_args):
            pass

        def latest(self):
            return state["target"]

        def qualify(self, _sha):
            return state["proof"]

    monkeypatch.setattr(upgrade, "GitHubEvidence", Evidence)
    monkeypatch.setattr(upgrade, "ReviewedGitHubEvidence", Evidence)
    system.update(
        fence_entries=0,
        fenced=False,
        installation_scope=False,
        verified=[],
        executed=[],
        checks=[],
    )
    manager = make(None).manager

    @contextmanager
    def installation_scope():
        system["installation_scope"] = True
        try:
            yield object()
        finally:
            system["installation_scope"] = False

    manager._installation_start_scope = installation_scope
    monkeypatch.setattr(service_manager, "WebServiceManager", lambda **_kwargs: manager)

    def validate(path, value):
        if system["fenced"] and system["installation_scope"]:
            system["checks"].append("configuration")
        return validate_configuration(path, value)

    monkeypatch.setattr(upgrade, "validate_configuration", validate)

    class ObservedFence(BirthFence):
        def __enter__(self):
            result = super().__enter__()
            system["fence_entries"] += 1
            system["fenced"] = True
            system["journal_at_fence"] = (server / "run/gateway-upgrade.json").read_bytes()
            if system.get("after_fence"):
                system["after_fence"]()
            return result

        def __exit__(self, *args):
            try:
                return super().__exit__(*args)
            finally:
                system["fenced"] = False

    monkeypatch.setattr(upgrade, "BirthFence", ObservedFence)
    real_verify = upgrade.Operations.verify

    def verify(ops, previous):
        assert system["fenced"] and system["installation_scope"]
        assert system["checks"] == ["configuration"]
        system["checks"].append("verify")
        # A second connection must fail while actual Operations.verify reads
        # the frozen accounts bytes and compares original sessions/models.
        with (
            closing(sqlite3.connect(server / "accounts.sqlite3", timeout=0)) as contender,
            pytest.raises(sqlite3.OperationalError, match="locked"),
        ):
            contender.execute("SELECT id FROM accounts").fetchall()
        system["verified"].append(previous)
        return real_verify(ops, previous)

    monkeypatch.setattr(upgrade.Operations, "verify", verify)

    def execute(ops, record, *, recovering=False):
        system["executed"].append(recovering)
        assert system["fenced"] and system["installation_scope"]
        return {"status": "execution_boundary_observed"}

    monkeypatch.setattr(upgrade, "execute", execute)
    return home, state, system, source


@pytest.mark.parametrize(
    "real_operations",
    [
        (mode, enabled)
        for mode in sorted(upgrade.ATTACHED_MCP_PRESERVATION_MODES)
        for enabled in (True, False)
    ],
    indirect=True,
)
@pytest.mark.parametrize("recovering", [False, True])
def test_attached_mcp_operate_rechecks_previous_under_real_birth_fence(
    attached_mcp_operate, recovering
):
    home, state, system, source = attached_mcp_operate
    journal = home / "server/run/gateway-upgrade.json"
    if recovering:
        state["phase"] = "preparing"
        upgrade.g.write_upgrade_journal(journal, state)
    result = upgrade.operate(
        home, None if recovering else source, recovering=recovering, mode=state["mode"]
    )
    assert result["status"] == (
        "aborted_before_signal" if recovering else "execution_boundary_observed"
    )
    assert system["fence_entries"] == 1
    assert system["verified"] == [True]
    assert system["executed"] == ([] if recovering else [False])
    assert not system["events"]
    if recovering:
        assert not journal.exists()


@pytest.mark.parametrize("real_operations", [(upgrade.RESEARCH_BOT_MODE, True)], indirect=True)
@pytest.mark.parametrize("recovering", [False, True])
@pytest.mark.parametrize("damage", ["session", "model", "configuration", "mcp-health"])
def test_attached_mcp_post_fence_drift_keeps_original_preparing_journal(
    attached_mcp_operate, monkeypatch, recovering, damage
):
    home, state, system, source = attached_mcp_operate
    journal = home / "server/run/gateway-upgrade.json"
    if recovering:
        state["phase"] = "preparing"
        upgrade.g.write_upgrade_journal(journal, state)
    request_json = upgrade.request_json

    def mutate():
        if damage in {"session", "model"}:
            index = home / "research-web/index.json"
            value = upgrade.read_json(index)
            if damage == "session":
                value["sessions"]["kept"]["title"] = "unexpected post-fence change"
            else:
                value["model_profiles"] = {"unexpected": {"model": "changed"}}
            upgrade.c.atomic(index, value)
        elif damage == "configuration":
            upgrade.c.atomic(home / "resident/config.json", {**state["config"], "unexpected": True})
        else:
            monkeypatch.setattr(
                upgrade,
                "request_json",
                lambda url: (
                    {**request_json(url), "mcp_readonly_enabled": False}
                    if url.endswith("/api/server/health")
                    else request_json(url)
                ),
            )

    system["after_fence"] = mutate
    expected = {
        "session": "gateway_preservation_failed",
        "model": "gateway_preservation_failed",
        "configuration": "model_upgrade_configuration_changed",
        "mcp-health": "research_bot_upgrade_mcp_runtime_unverified",
    }[damage]
    with pytest.raises(upgrade.UpdateBlocked, match=expected):
        upgrade.operate(
            home, None if recovering else source, recovering=recovering, mode=state["mode"]
        )
    assert journal.read_bytes() == system["journal_at_fence"]
    assert not system["events"] and not system["executed"]
    assert system["fence_entries"] == 1


@pytest.mark.parametrize(
    "real_operations",
    [upgrade.MODE, upgrade.TRIAL_MODE, upgrade.LOCAL_KNOWLEDGE_MODE],
    indirect=True,
)
def test_preparing_other_recovery_keeps_existing_direction(attached_mcp_operate, monkeypatch):
    home, state, system, _source = attached_mcp_operate
    if state["mode"] == upgrade.LOCAL_KNOWLEDGE_MODE:
        state["local_knowledge_post_deploy_rollback"] = True
        system.update(primary=state["target"], gateway=state["target"])
    elif state["mode"] in upgrade.TRIAL_MODES:
        # This is a routing regression only; Trial's independently tested
        # authorization/process retirement path must not gain an old-health gate.
        monkeypatch.setattr(upgrade.Operations, "idle", lambda _ops: True)
        monkeypatch.setattr(upgrade, "validate_trial_rebind", lambda value: value["config"])
        state["asset_index_before"] = upgrade.asset_index_snapshot(home)
    state["phase"] = "preparing"
    journal = home / "server/run/gateway-upgrade.json"
    upgrade.g.write_upgrade_journal(journal, state)
    assert upgrade.operate(home, recovering=True) == {"status": "aborted_before_signal"}
    assert not journal.exists()
    assert not system["verified"] and not system["executed"] and not system["fence_entries"]


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.FINGPT_MODE,
        pytest.param((upgrade.FINGPT_MODE, True, "dynamic"), id="dynamic-fingpt"),
        ("reviewed-local-knowledge-v1", True),
        ("reviewed-local-knowledge-v1", False),
    ],
    indirect=True,
)
@pytest.mark.parametrize(
    "scenario",
    [
        "success",
        "busy",
        "wrong_target",
        "changed_capsule",
        "interrupted",
        "late_write",
        "retention_due",
        "completion_interrupted",
    ],
)
def test_fingpt_and_local_knowledge_post_deploy_rollback_uses_current_data_and_both_entries(
    real_operations, monkeypatch, scenario
):
    from contextlib import nullcontext

    from app.research_web import service_manager

    home, state, system, make, uid = real_operations
    local_knowledge = state["mode"] == "reviewed-local-knowledge-v1"
    if local_knowledge:
        if state["gateway_config"]["mcp_readonly_enabled"]:
            state["manifest"]["weknora_origin"] = "https://old-primary.invalid"
            state["gateway_config"]["weknora_origin"] = "https://old-gateway.invalid"
        upgrade.c.atomic(home / "install/manifest.json", state["manifest"])
        upgrade.c.atomic(home / "server/resident.json", state["gateway_config"])
    # Simulate only the operator admission check. The fence still needs the
    # actual host platform to select its atomic rename implementation.
    monkeypatch.setattr(upgrade, "sys", SimpleNamespace(platform="darwin"))
    root = home / "resident"
    state["config"].update(
        artifact=str(root / "controller.pyz"), artifact_sha256=upgrade.CONTROLLER_SHA256
    )
    upgrade.c.atomic(root / "config.json", state["config"])
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        assert upgrade.execute(make(fence), state)["status"] == "deployed"
    accepted = upgrade.read_json(root / "accepted.json")
    capsule = (
        upgrade.local_knowledge_rollback_capsule(home, state["target"])
        if local_knowledge
        else upgrade.fingpt_rollback_capsule(home, state["target"])
    )
    seal_key = "local_knowledge_rollback_sha256" if local_knowledge else "fingpt_rollback_sha256"
    assert upgrade.c.digest(capsule) == accepted[seal_key]
    assert not (home / "server/run/gateway-upgrade.json").exists()
    assert not {"before", "asset_index_before", "model_before"} & set(
        upgrade.g.read_upgrade_journal(capsule)
    )

    index = home / "research-web/index.json"
    new_data = {**upgrade.read_json(index), "sessions": {"new-session": {}}}
    upgrade.c.atomic(index, new_data)
    manager = make(None).manager
    manager._installation_start_scope = nullcontext
    monkeypatch.setattr(service_manager, "WebServiceManager", lambda **_kwargs: manager)
    monkeypatch.setattr(
        upgrade.c, "configured", lambda _home: (root, upgrade.read_json(root / "config.json"))
    )
    monkeypatch.setattr(upgrade.c, "environment", lambda *_args: None)
    monkeypatch.setattr(
        upgrade, "validate_state", lambda path, value: upgrade.validate_configuration(path, value)
    )
    fenced_health = upgrade.g.health

    def health(gateway, *, fenced):
        if not fenced:
            assert gateway["revision"] == system["gateway"] == state["target"]
            return
        fenced_health(gateway, fenced=fenced)

    monkeypatch.setattr(upgrade.g, "health", health)
    if scenario == "busy":
        system["active"] = True

        def busy(*_args):
            raise upgrade.MaintenanceBusy("research_active")

        monkeypatch.setattr(upgrade, "verify_primary", busy)
    if scenario == "changed_capsule":
        capsule.write_bytes(capsule.read_bytes() + b"\n")
    if scenario == "retention_due":
        upgrade.c.atomic(
            home / "server/users" / uid / "research-web/index.json",
            {"sessions": {"pending-deletion": {"deleted_at": 1}}},
        )
    if scenario == "late_write":
        drain = upgrade.g.graceful_drain
        new_data["sessions"]["last-inflight-session"] = {}

        def drain_with_write(*args, **kwargs):
            # A request admitted before fencing can finish while draining.
            upgrade.c.atomic(index, new_data)
            return drain(*args, **kwargs)

        monkeypatch.setattr(upgrade.g, "graceful_drain", drain_with_write)

        def preserved(path, before):
            assert before == upgrade.g.preservation(path)
            assert upgrade.read_json(index) == new_data

        monkeypatch.setattr(upgrade.g, "preserved", preserved)
    if scenario == "interrupted":
        install = upgrade.Operations.install

        def unavailable(self, previous):
            if previous:
                raise OSError("isolated install interrupted")
            return install(self, previous)

        monkeypatch.setattr(upgrade.Operations, "install", unavailable)
    if scenario == "completion_interrupted":
        unlink = Path.unlink
        journal = home / "server/run/gateway-upgrade.json"

        def interrupted_unlink(path, *args, **kwargs):
            if path == journal:
                raise OSError("isolated interruption after primary admission opened")
            return unlink(path, *args, **kwargs)

        monkeypatch.setattr(Path, "unlink", interrupted_unlink)

    def rollback():
        return upgrade.operate(
            home,
            None,
            mode=state["mode"],
            rollback_target="c" * 40 if scenario == "wrong_target" else state["target"],
        )

    if scenario == "busy":
        with pytest.raises(upgrade.MaintenanceBusy, match="research_active"):
            rollback()
    elif scenario == "changed_capsule":
        prefix = "local_knowledge" if local_knowledge else "fingpt"
        with pytest.raises(upgrade.UpdateBlocked, match=f"{prefix}_rollback_capsule_changed"):
            rollback()
    elif scenario == "wrong_target":
        prefix = "local_knowledge" if local_knowledge else "fingpt"
        with pytest.raises(upgrade.UpdateBlocked, match=f"{prefix}_rollback_acceptance_unverified"):
            rollback()
    elif scenario == "retention_due":
        with pytest.raises(upgrade.UpdateBlocked, match="model_upgrade_retention_due"):
            rollback()
    else:
        result = rollback()
    if scenario == "interrupted":
        assert result["status"] == "recovery_required"
        pending = upgrade.g.read_upgrade_journal(home / "server/run/gateway-upgrade.json")
        assert upgrade.read_json(root / "transaction.json") == {
            "phase": "local-knowledge-dual-rollback" if local_knowledge else "fingpt-dual-rollback",
            "transaction": pending["transaction"],
            "target": state["target"],
        }
        monkeypatch.setattr(upgrade.Operations, "install", install)
        result = upgrade.operate(home, None, recovering=True)
    if scenario == "completion_interrupted":
        assert result["status"] == "recovery_required"
        assert not (root / "transaction.json").exists()
        assert journal.is_file()
        assert system["primary"] == system["gateway"] == state["previous"]
        with_after_rollback = {
            **new_data,
            "sessions": {**new_data["sessions"], "after-rollback-session": {}},
        }
        upgrade.c.atomic(index, with_after_rollback)
        new_data = with_after_rollback
        signals = list(system["events"])
        monkeypatch.setattr(Path, "unlink", unlink)
        result = upgrade.operate(home, None, recovering=True)
        assert system["events"] == signals
    if scenario in {"success", "interrupted", "late_write", "completion_interrupted"}:
        assert result["status"] == "rolled_back"
        assert system["primary"] == system["gateway"] == state["previous"]
        assert upgrade.read_json(root / "accepted.json") == state["accepted"]
        assert upgrade.read_json(home / "install/manifest.json") == state["manifest"]
        assert upgrade.read_json(home / "server/resident.json") == state["gateway_config"]
    else:
        assert system["primary"] == system["gateway"] == state["target"]
    assert not (home / "server/run/gateway-upgrade.json").exists()
    assert upgrade.read_json(index) == new_data


@pytest.mark.parametrize(
    "command,apply_command,mode",
    [
        ("rollback-fingpt", "apply-fingpt", upgrade.FINGPT_MODE),
        ("rollback-local-knowledge", "apply-local-knowledge", "reviewed-local-knowledge-v1"),
    ],
)
def test_explicit_rollback_cli_requires_exact_target(
    tmp_path, monkeypatch, command, apply_command, mode
):
    (tmp_path / "logs").mkdir()
    calls = []

    def operate(*_args, **kwargs):
        calls.append(kwargs)
        return {"status": "rolled_back"}

    monkeypatch.setattr(upgrade, "operate", operate)
    args = ["--home", str(tmp_path)]
    assert upgrade.main([command, *args]) == 1
    assert upgrade.main([apply_command, *args, "--rollback-target", "b" * 40]) == 1
    assert upgrade.main([command, *args, "--rollback-target", "", "--source", str(tmp_path)]) == 1
    assert not calls
    assert upgrade.main([command, *args, "--rollback-target", "b" * 40]) == 0
    assert calls == [
        {
            "mode": mode,
            "recovering": False,
            "rollback_target": "b" * 40,
        }
    ]


@pytest.mark.parametrize(
    "real_operations", [upgrade.MARKET_LIVE_V2_MODE, upgrade.MARKET_DAILY_MODE], indirect=True
)
@pytest.mark.parametrize("completion,expected", [(45, "deployed"), (121, "rolled_back")])
def test_market_live_v2_checkout_has_its_own_bounded_completion(
    real_operations, completion, expected
):
    home, state, system, make, uid = real_operations
    system["checkout_completion_seconds"] = completion
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state)
    assert result["status"] == expected and result["preserved"] is True
    attempts = [
        ("primary", state["target"], 120),
        ("gateway", state["target"], 120),
    ]
    if expected == "rolled_back":
        attempts.extend([("primary", state["previous"], 120), ("gateway", state["previous"], 120)])
    assert system["checkout_attempts"] == attempts
    revision = state["target"] if expected == "deployed" else state["previous"]
    assert system["primary"] == system["gateway"] == revision
    assert upgrade.read_json(home / "server/resident.json")["mcp_readonly_enabled"] is False


@pytest.mark.parametrize("real_operations", ASSET_PROFILES, indirect=True)
@pytest.mark.parametrize("failed", [None, *upgrade.FORWARD])
def test_asset_operation_methods_restore_the_asset_previous(real_operations, failed):
    home, state, system, make, uid = real_operations
    system["fail"] = failed
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state)
    expected = state["target"] if failed is None else state["previous"]
    assert result["status"] == ("deployed" if failed is None else "rolled_back")
    assert system["primary"] == system["gateway"] == expected
    if state["mode"] in upgrade.EVENT_PRESERVATION_MODES:
        gateway = upgrade.read_json(home / "server/resident.json")
        if failed is None:
            assert gateway["mcp_readonly_enabled"] is False
        else:
            if state["mode"] == upgrade.EVENT_MODE:
                assert "mcp_readonly_enabled" not in gateway
            else:
                assert gateway["mcp_readonly_enabled"] is False
            assert gateway == state["gateway_config"]
    expected_manifest = {**state["manifest"], "code_commit": expected}
    if state["mode"] == upgrade.FINGPT_MODE:
        gateway = upgrade.read_json(home / "server/resident.json")
        assert gateway["mcp_readonly_enabled"] is True
        if failed is None:
            assert gateway["alphadesk_qa"] is True
            expected_manifest["alphadesk_qa"] = True
        else:
            assert gateway == state["gateway_config"]
    if failed is None and state["mode"] in {
        upgrade.ASSET_V5_MODE,
        upgrade.ASSET_V6_MODE,
        upgrade.ASSET_V7_MODE,
        upgrade.ASSET_V8_MODE,
        upgrade.ASSET_V9_MODE,
        upgrade.MARKET_HISTORY_MODE,
        upgrade.MARKET_TERMINAL_MODE,
        "reviewed-market-preview-v1",
        "reviewed-market-breadth-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
    }:
        expected_manifest["web_lock_sha256"] = (
            "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
        )
    assert json.loads((home / "install/manifest.json").read_text()) == expected_manifest
    assert system["running"] and system["loaded"]
    assert not (home / "resident/transaction.json").exists()
    assert not (home / "server/run/gateway-upgrade.json").exists()
    assert not (home / "server/run/birth-fence.json").exists()
    if failed is None:
        assert (
            upgrade.read_json(home / "resident/accepted.json")["compatibility_review"]["profile"]
            == state["mode"]
        )


@pytest.mark.parametrize("real_operations", ASSET_PROFILES, indirect=True)
@pytest.mark.parametrize("phase", [*upgrade.FORWARD, *upgrade.BACKWARD])
def test_asset_interrupted_phase_recovers_the_known_asset_previous(real_operations, phase):
    home, state, system, make, uid = real_operations
    state["phase"] = phase
    system["primary"] = system["gateway"] = state["target"]
    upgrade.g.write_upgrade_journal(home / "server/run/gateway-upgrade.json", state)
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state, recovering=True)
    assert result["status"] == "rolled_back"
    assert system["primary"] == system["gateway"] == state["previous"]
    assert not (home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize("real_operations", ASSET_PROFILES, indirect=True)
def test_asset_query_running_prevents_any_switch(real_operations):
    home, state, system, make, _uid = real_operations
    upgrade.c.atomic(
        home / "research-web/index.json",
        {"automation_runs": {}, "asset_observations": {"fixture": {"status": "running"}}},
    )
    assert upgrade.execute(make(None), state)["status"] == "deferred"
    assert system["events"] == []
    assert not (home / "resident/transaction.json").exists()
    assert not (home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize("real_operations", ASSET_PROFILES, indirect=True)
@pytest.mark.parametrize("boundary", ["verify_target", "finish"])
def test_asset_index_loss_keeps_recovery_fenced_and_never_claims_preservation(
    real_operations, boundary
):
    home, state, _system, make, uid = real_operations
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        ops = make(fence)
        original_action, original_finish = ops.action, ops.finish

        def action(name, value):
            if name == boundary:
                upgrade.c.atomic(home / "research-web/index.json", {})
            return original_action(name, value)

        def finish(value, result):
            if boundary == "finish":
                upgrade.c.atomic(home / "research-web/index.json", {})
            return original_finish(value, result)

        ops.action, ops.finish = action, finish
        result = upgrade.execute(ops, state)
    assert result["status"] in {"recovery_required", "completion_unknown"}
    assert result.get("preserved") is not True
    assert (home / "server/run/gateway-upgrade.json").exists()
    assert not (home / "server/run/model-upgrade-result.json").exists()
    assert upgrade.read_json(home / "research-web/index.json") == {}


@pytest.mark.parametrize("profile", ASSET_PROFILES)
@pytest.mark.parametrize(
    "value",
    [None, {}, {"primary": {}, "private": []}, {"primary": {"notes": "raw"}, "private": {}}],
)
def test_asset_recovery_requires_valid_frozen_index_digests(value, profile):
    with pytest.raises(upgrade.UpdateBlocked, match="snapshot_invalid"):
        upgrade.validate_asset_snapshot({"mode": profile, "asset_index_before": value})


def test_real_activity_in_gateway_only_window_blocks_all_effects(real_operations):
    home, state, system, make, _uid = real_operations
    upgrade.g.write_upgrade_journal(home / "server/run/gateway-upgrade.json", state)
    system["active"] = True
    result = upgrade.execute(make(None), state, recovering=True)
    assert result["status"] == "recovery_required"
    assert system["events"] == []
    assert not (home / "resident/transaction.json").exists()
    assert (home / "server/run/gateway-upgrade.json").exists()


def test_release_repositories_may_be_independent_of_qualified_source(tmp_path):
    import subprocess

    projects = {}
    for role in ("source", "primary", "gateway"):
        project = tmp_path / role
        subprocess.run(["/usr/bin/git", "init", str(project)], check=True, capture_output=True)
        subprocess.run(
            [
                "/usr/bin/git",
                "-C",
                str(project),
                "remote",
                "add",
                "origin",
                "git@github.com:Leon-Huang001208/ResearchWorkbench.git",
            ],
            check=True,
        )
        projects[role] = project.resolve()
    state = {
        "config": {
            "repository": "Leon-Huang001208/ResearchWorkbench",
            "source_common": str(projects["source"] / ".git"),
        }
    }
    for role in ("primary", "gateway"):
        state[role + "_project"] = str(projects[role])
        state[role + "_repository"] = upgrade.repository_identity(
            projects[role], state["config"]["repository"]
        )
        upgrade.verify_release_repository(state, role)
    assert state["primary_repository"] != state["gateway_repository"]
    subprocess.run(
        [
            "/usr/bin/git",
            "-C",
            str(projects["primary"]),
            "remote",
            "set-url",
            "origin",
            "https://example.invalid/unknown.git",
        ],
        check=True,
    )
    with pytest.raises(upgrade.UpdateBlocked, match="repository"):
        upgrade.verify_release_repository(state, "primary")


@pytest.mark.parametrize("changed", ["common", "inode"])
def test_release_repository_replacement_is_rejected(tmp_path, monkeypatch, changed):
    saved = {"common": str(tmp_path / ".git"), "identity": [1, 2]}
    actual = {**saved, changed: str(tmp_path / "other") if changed == "common" else [1, 3]}
    if changed == "inode":
        actual = {"common": saved["common"], "identity": [1, 3]}
    monkeypatch.setattr(upgrade, "repository_identity", lambda *_: actual)
    state = {
        "config": {"repository": "fixture"},
        "primary_project": str(tmp_path),
        "primary_repository": saved,
    }
    with pytest.raises(upgrade.UpdateBlocked, match="repository"):
        upgrade.verify_release_repository(state, "primary")


@pytest.mark.parametrize(
    "profile", [upgrade.MODE, *ASSET_PROFILES, upgrade.REVIEWED_MODE, "dynamic-fingpt"]
)
def test_validate_state_accepts_real_independent_release_clones(tmp_path, monkeypatch, profile):
    import hashlib
    import subprocess
    import zipfile

    dynamic_fingpt = profile == "dynamic-fingpt"
    if dynamic_fingpt:
        profile = upgrade.FINGPT_MODE
    home = tmp_path.resolve()
    authority = home / "authority"

    def git(project, *args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(project), *args], text=True
        ).strip()

    subprocess.run(["/usr/bin/git", "init", str(authority)], check=True, capture_output=True)
    git(
        authority,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "--allow-empty",
        "-m",
        "fixture",
    )
    target = git(authority, "rev-parse", "HEAD")
    previous = target
    if profile == upgrade.REVIEWED_MODE or dynamic_fingpt:
        git(
            authority,
            "remote",
            "add",
            "origin",
            "git@github.com:Leon-Huang001208/ResearchWorkbench.git",
        )
        git(
            authority,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "--allow-empty",
            "-m",
            "reviewed target",
        )
        target = git(authority, "rev-parse", "HEAD")
    previous_name = {
        upgrade.MODE: "PREVIOUS",
        upgrade.ASSET_MODE: "ASSET_PREVIOUS",
        upgrade.ASSET_V2_MODE: "ASSET_V2_PREVIOUS",
        upgrade.ASSET_V3_MODE: "ASSET_V3_PREVIOUS",
        upgrade.ASSET_V4_MODE: "ASSET_V4_PREVIOUS",
        upgrade.ASSET_V5_MODE: "ASSET_V5_PREVIOUS",
        upgrade.ASSET_V6_MODE: "ASSET_V6_PREVIOUS",
        upgrade.ASSET_V7_MODE: "ASSET_V7_PREVIOUS",
        upgrade.ASSET_V8_MODE: "ASSET_V8_PREVIOUS",
        upgrade.ASSET_V9_MODE: "ASSET_V9_PREVIOUS",
        "reviewed-market-overview-v1": "MARKET_PREVIOUS",
        "reviewed-market-gaps-v1": "MARKET_GAPS_PREVIOUS",
        "reviewed-market-history-v1": "MARKET_HISTORY_PREVIOUS",
        "reviewed-market-terminal-v1": "MARKET_TERMINAL_PREVIOUS",
        "reviewed-market-preview-v1": "MARKET_PREVIEW_PREVIOUS",
        "reviewed-market-breadth-v1": "MARKET_BREADTH_PREVIOUS",
        "reviewed-event-research-v1": "EVENT_PREVIOUS",
        "reviewed-market-overview-live-v1": "MARKET_LIVE_PREVIOUS",
        "reviewed-market-overview-live-v2": "MARKET_LIVE_V2_PREVIOUS",
        "reviewed-market-daily-v1": "MARKET_DAILY_PREVIOUS",
        "reviewed-unified-navigation-v1": "UNIFIED_NAVIGATION_PREVIOUS",
        "reviewed-etf-weekly-v1": "ETF_WEEKLY_PREVIOUS",
        "reviewed-research-dossiers-v1": "DOSSIERS_PREVIOUS",
        "reviewed-discovery-v1": "DISCOVERY_PREVIOUS",
        "reviewed-fingpt-alphadesk-v1": "FINGPT_PREVIOUS",
        "reviewed-etf-weekly-v2": "ETF_WEEKLY_V2_PREVIOUS",
        "reviewed-etf-historical-v1": "ETF_HISTORICAL_PREVIOUS",
        "reviewed-etf-weekly-admission-v1": "ETF_WEEKLY_ADMISSION_PREVIOUS",
        "reviewed-etf-weekly-admission-v2": "ETF_WEEKLY_ADMISSION_V2_PREVIOUS",
    }.get(profile)
    if previous_name is not None and not dynamic_fingpt:
        monkeypatch.setattr(upgrade, previous_name, target)
    upgrade.g.private_root(home / "resident")
    source = home / "resident/artifacts" / target / "source"
    source.parent.mkdir(parents=True)
    git(authority, "worktree", "add", "--detach", str(source), target)
    config = {
        "repository": "Leon-Huang001208/ResearchWorkbench",
        "source_common": str(authority / ".git"),
        "baseline": previous,
    }
    state = {
        "version": 4,
        "mode": profile,
        "phase": "prepared",
        "previous": previous,
        "target": target,
        "transaction": str(uuid4()),
        "source": str(source),
        "config": config,
        "reviewed": {},
        "supervisor_plist_sha256": "fixture",
        "model_before": {
            "provider": "fixture",
            "model": "fixture",
            "credential_configured": True,
            "credential_storage": "fixture",
        },
    }
    if profile == upgrade.REVIEWED_MODE or dynamic_fingpt:
        state["accepted"] = {"target": previous}
        state["source_repository"] = upgrade.repository_identity(source, config["repository"])
    for role in ("primary", "gateway"):
        project = home / role
        subprocess.run(
            ["/usr/bin/git", "clone", "--no-hardlinks", str(authority), str(project)],
            check=True,
            capture_output=True,
        )
        git(
            project,
            "remote",
            "set-url",
            "origin",
            "git@github.com:Leon-Huang001208/ResearchWorkbench.git",
        )
        state[role + "_project"] = str(project)
        info = project.stat()
        state[role + "_identity"] = [info.st_dev, info.st_ino]
        state[role + "_repository"] = upgrade.repository_identity(project, config["repository"])
    config["project"] = state["primary_project"]
    state["gateway_config"] = {
        "project": state["gateway_project"],
        "revision": target,
        "binding": {},
    }
    if profile in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        state["gateway_config"]["mcp_readonly_enabled"] = False
    state["manifest"] = {"code_commit": previous}
    if profile in upgrade.BUSINESS_INDEX_MODES:
        upgrade.g.private_root(home / "server")
        upgrade.g.private_root(home / "server/users")
        upgrade.c.atomic(home / "research-web/index.json", {"notes": {}})
        state["asset_index_before"] = upgrade.asset_index_snapshot(home)
        if profile in upgrade.EVENT_PRESERVATION_MODES:
            state["event_schedules_before"] = upgrade.event_schedules_disabled(home)
    for path, value in [
        (home / "resident/config.json", config),
        (home / "server/resident.json", state["gateway_config"]),
        (home / "install/manifest.json", state["manifest"]),
    ]:
        upgrade.c.atomic(path, value)
    controller = home / "resident/controller.pyz"
    controller.write_bytes(b"fixture controller")
    checksum = hashlib.sha256(controller.read_bytes()).hexdigest()
    monkeypatch.setattr(upgrade, "CONTROLLER_SHA256", checksum)
    state["controller_sha256"] = checksum
    monkeypatch.setattr(upgrade, "verify_supervisor", lambda *_: "fixture")
    monkeypatch.setattr(upgrade, "validate_executor", lambda *_: None)
    monkeypatch.setattr(upgrade, "review", lambda *_: {})
    monkeypatch.setattr(upgrade.g, "module_blobs", lambda *_: {})
    artifact = home / "server/run/recovery.pyz"
    artifact.parent.mkdir(parents=True)
    with zipfile.ZipFile(artifact, "w") as archive:
        manifest = {"target": target, "modules": {}}
        if profile in {
            "reviewed-research-dossiers-v1",
            "reviewed-event-research-v1",
            "reviewed-market-overview-live-v1",
            "reviewed-market-overview-live-v2",
            "reviewed-market-daily-v1",
            "reviewed-unified-navigation-v1",
            "reviewed-discovery-v1",
            "reviewed-fingpt-alphadesk-v1",
            "reviewed-etf-weekly-v2",
            "reviewed-etf-historical-v1",
            "reviewed-etf-weekly-admission-v1",
            "reviewed-etf-weekly-admission-v2",
        }:
            manifest["source"] = str(source)
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("__main__.py", upgrade.ENTRY)
    artifact.chmod(0o600)
    plist = home / "recovery.plist"
    plist.write_bytes(b"fixture plist")
    state["recovery"] = {
        "artifact": str(artifact),
        "sha256": upgrade.c.digest(artifact),
        "modules": {},
        "plist": str(plist),
        "plist_sha256": upgrade.c.digest(plist),
    }
    state["gateway_plist"] = str(plist)
    state["gateway_plist_sha256"] = upgrade.c.digest(plist)
    wheel = source.parent / "fixture.whl"
    wheel.write_bytes(b"fixture wheel")
    state["old_wheel"] = state["new_wheel"] = {
        "path": str(wheel),
        "sha256": upgrade.c.digest(wheel),
    }
    upgrade.validate_state(home, state)
    if profile == upgrade.REVIEWED_MODE or dynamic_fingpt:
        for record, key in (
            ("manifest", "code_commit"),
            ("accepted", "target"),
            ("config", "baseline"),
        ):
            original = state[record][key]
            state[record][key] = "e" * 40
            with pytest.raises(upgrade.UpdateBlocked, match="reviewed_upgrade_previous_changed"):
                upgrade.validate_state(home, state)
            state[record][key] = original
        if dynamic_fingpt:
            source_identity = state.pop("source_repository")
            with pytest.raises(upgrade.UpdateBlocked, match="model_upgrade_journal_invalid"):
                upgrade.validate_state(home, state)
            state["source_repository"] = source_identity
    if profile in {
        "reviewed-research-dossiers-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-discovery-v1",
        "reviewed-etf-weekly-v2",
        "reviewed-etf-historical-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
    }:
        original_archive = artifact.read_bytes()
        with zipfile.ZipFile(artifact, "w") as archive:
            archive.writestr("manifest.json", json.dumps({"target": target, "modules": {}}))
            archive.writestr("__main__.py", upgrade.ENTRY)
        state["recovery"]["sha256"] = upgrade.c.digest(artifact)
        with pytest.raises(upgrade.UpdateBlocked, match="artifact_changed"):
            upgrade.validate_state(home, state)
        artifact.write_bytes(original_archive)
        state["recovery"]["sha256"] = upgrade.c.digest(artifact)
        upgrade.validate_state(home, state)
    # Preserve path and origin but replace the real Git directory inode.
    import shutil

    common = Path(state["primary_repository"]["common"])
    retired = home / "retired-primary-git"
    common.rename(retired)
    shutil.copytree(retired, common)
    with pytest.raises(upgrade.UpdateBlocked, match="repository_changed"):
        upgrade.validate_state(home, state)


@pytest.mark.parametrize("real_operations", [upgrade.MODE, *ASSET_PROFILES], indirect=True)
@pytest.mark.parametrize("crash_after", upgrade.FORWARD)
def test_new_recovery_resumes_real_reservations_after_each_interruption(
    real_operations, crash_after
):
    home, state, system, make, uid = real_operations
    with (
        pytest.raises(SystemExit),
        BirthFence(home / "server", uid, transaction=state["transaction"]) as fence,
    ):
        ops = make(fence)
        original = ops.action

        def crash(name, record):
            original(name, record)
            if name == crash_after:
                raise SystemExit("synthetic process interruption")

        ops.action = crash
        upgrade.execute(ops, state)
    saved = upgrade.g.read_upgrade_journal(home / "server/run/gateway-upgrade.json")
    resume = (home / "server/run/birth-fence.json").exists()
    with BirthFence(home / "server", uid, resume=resume, transaction=saved["transaction"]) as fence:
        ops = make(fence)
        ops.state = saved
        result = upgrade.execute(ops, saved, recovering=True)
    assert result["status"] == "rolled_back"
    assert system["primary"] == system["gateway"] == state["previous"]
    assert system["running"] and system["loaded"]
    assert not (home / "resident/transaction.json").exists()
    assert not (home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize("name", ["config", "gateway", "manifest", "journal"])
def test_unknown_configuration_never_gets_overwritten(real_operations, name):
    home, state, _system, _make, _uid = real_operations
    paths = {
        "config": home / "resident/config.json",
        "gateway": home / "server/resident.json",
        "manifest": home / "install/manifest.json",
        "journal": home / "resident/transaction.json",
    }
    p = paths[name]
    upgrade.c.atomic(p, {"foreign": "preserve this record"})
    raw = p.read_bytes()
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.validate_configuration(home, state)
    assert p.read_bytes() == raw


@pytest.mark.parametrize(
    "configured,storage,accepted",
    [
        (True, "system_keychain", True),
        (False, "system_keychain", True),
        (None, "not_required", True),
        (None, "unknown", False),
    ],
)
def test_model_metadata_never_resolves_or_logs_key_values(
    monkeypatch, configured, storage, accepted
):
    response = {
        "connected": True,
        "health_check_passed": True,
        "provider": "deepseek-official",
        "model": "deepseek-flash",
        "credential_configured": configured,
        "credential_storage": storage,
        "ignored": "not retained",
    }
    monkeypatch.setattr(upgrade, "request_json", lambda _u: response)
    if accepted:
        assert set(upgrade.model_metadata({"web_port": 8088})) == {
            "provider",
            "model",
            "credential_configured",
            "credential_storage",
        }
    else:
        with pytest.raises(MaintenanceBusy):
            upgrade.model_metadata({"web_port": 8088})


@pytest.mark.parametrize("changed", ["root", "extra-api", "funnel", "tls"])
def test_serve_changes_cannot_bypass_private_root_gate(monkeypatch, changed):
    value = {
        "Web": {
            "fixture.tail.ts.net:443": {
                "Handlers": {
                    "/": {"Proxy": "http://127.0.0.1:8089"},
                    "/collections": {"Proxy": "http://127.0.0.1:8769"},
                }
            }
        },
        "TCP": {"443": {"HTTPS": True}},
    }
    if changed == "root":
        value["Web"]["fixture.tail.ts.net:443"]["Handlers"]["/"]["Proxy"] = "http://127.0.0.1:8088"
    if changed == "extra-api":
        value["Web"]["fixture.tail.ts.net:443"]["Handlers"]["/api"] = {
            "Proxy": "http://127.0.0.1:8088"
        }
    if changed == "funnel":
        value["AllowFunnel"] = {"fixture.tail.ts.net:443": True}
    if changed == "tls":
        value["TCP"]["443"]["HTTPS"] = False
    monkeypatch.setattr(upgrade.g, "run", lambda _args: json.dumps(value))
    with pytest.raises(upgrade.UpdateBlocked, match="private_route_unknown"):
        upgrade.verify_serve("https://fixture.tail.ts.net")


def test_existing_collections_route_is_preserved(monkeypatch):
    value = {
        "Web": {
            "fixture.tail.ts.net:443": {
                "Handlers": {
                    "/": {"Proxy": "http://127.0.0.1:8089"},
                    "/collections": {"Proxy": "http://127.0.0.1:8769"},
                }
            }
        },
        "TCP": {"443": {"HTTPS": True}},
    }
    original = json.dumps(value, sort_keys=True)
    monkeypatch.setattr(upgrade.g, "run", lambda _args: json.dumps(value))
    upgrade.verify_serve("https://fixture.tail.ts.net")
    assert json.dumps(value, sort_keys=True) == original


def local_knowledge_serve_routes(*, superagent=True):
    value = {
        "Web": {
            "fixture.tail.ts.net:443": {
                "Handlers": {
                    "/": {"Proxy": "http://127.0.0.1:8089"},
                    "/collections": {"Proxy": "http://127.0.0.1:8769"},
                }
            },
            "fixture.tail.ts.net:9443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:18181"}}},
        },
        "TCP": {"443": {"HTTPS": True}, "9443": {"HTTPS": True}},
    }
    if superagent:
        value["Web"]["fixture.tail.ts.net:8443"] = {
            "Handlers": {"/": {"Proxy": "http://127.0.0.1:8097"}}
        }
        value["TCP"]["8443"] = {"HTTPS": True}
    return value


@pytest.mark.parametrize("superagent", [True, False])
def test_local_knowledge_serve_preserves_fixed_private_services(monkeypatch, superagent):
    value = local_knowledge_serve_routes(superagent=superagent)
    original = json.dumps(value, sort_keys=True)
    monkeypatch.setattr(upgrade.g, "run", lambda _args: json.dumps(value))
    upgrade.verify_serve("https://fixture.tail.ts.net", upgrade.LOCAL_KNOWLEDGE_MODE)
    assert json.dumps(value, sort_keys=True) == original


@pytest.mark.parametrize(
    "changed",
    [
        "missing-weknora",
        "unknown-port",
        "foreign-host",
        "superagent-target",
        "weknora-target",
        "superagent-path",
        "weknora-path",
        "superagent-tls",
        "weknora-tls",
        "weknora-tcp-missing",
        "superagent-web-missing",
        "funnel",
        "weknora-extra-fields",
        "tcp-number",
    ],
)
def test_local_knowledge_serve_rejects_unrecognized_routes(monkeypatch, changed):
    value = local_knowledge_serve_routes()
    web, tcp = value["Web"], value["TCP"]
    if changed == "missing-weknora":
        del web["fixture.tail.ts.net:9443"]
        del tcp["9443"]
    elif changed == "unknown-port":
        web["fixture.tail.ts.net:10443"] = web["fixture.tail.ts.net:9443"]
        tcp["10443"] = {"HTTPS": True}
    elif changed == "foreign-host":
        web["other.tail.ts.net:9443"] = web.pop("fixture.tail.ts.net:9443")
    elif changed in {"superagent-target", "weknora-target"}:
        port = "8443" if changed.startswith("superagent") else "9443"
        web[f"fixture.tail.ts.net:{port}"]["Handlers"]["/"]["Proxy"] = "http://127.0.0.1:11434"
    elif changed in {"superagent-path", "weknora-path"}:
        port = "8443" if changed.startswith("superagent") else "9443"
        web[f"fixture.tail.ts.net:{port}"]["Handlers"]["/api"] = {"Proxy": "http://127.0.0.1:11434"}
    elif changed in {"superagent-tls", "weknora-tls"}:
        port = "8443" if changed.startswith("superagent") else "9443"
        tcp[port]["HTTPS"] = False
    elif changed == "weknora-tcp-missing":
        del tcp["9443"]
    elif changed == "superagent-web-missing":
        del web["fixture.tail.ts.net:8443"]
    elif changed == "funnel":
        value["AllowFunnel"] = {"fixture.tail.ts.net:9443": True}
    elif changed == "weknora-extra-fields":
        web["fixture.tail.ts.net:9443"]["unexpected"] = True
    else:
        tcp["9443"]["HTTPS"] = 1
    monkeypatch.setattr(upgrade.g, "run", lambda _args: json.dumps(value))
    with pytest.raises(upgrade.UpdateBlocked, match="private_route_unknown"):
        upgrade.verify_serve("https://fixture.tail.ts.net", upgrade.LOCAL_KNOWLEDGE_MODE)


@pytest.mark.parametrize("mode", [None, upgrade.MODE, upgrade.MARKET_LIVE_MODE])
def test_other_profiles_keep_the_original_private_route_gate(monkeypatch, mode):
    value = local_knowledge_serve_routes()
    monkeypatch.setattr(upgrade.g, "run", lambda _args: json.dumps(value))
    with pytest.raises(upgrade.UpdateBlocked, match="private_route_unknown"):
        upgrade.verify_serve("https://fixture.tail.ts.net", mode)


@pytest.mark.parametrize("real_operations", ["reviewed-local-knowledge-v1"], indirect=True)
@pytest.mark.parametrize("entry", ["prepare_fence", "checkpoint"])
def test_local_knowledge_transaction_route_checks_receive_profile(
    real_operations, monkeypatch, entry
):
    _home, state, _system, make, _uid = real_operations
    observed = []

    def verify(origin, mode=None):
        observed.append((origin, mode))
        raise SystemExit("route-profile-observed")

    monkeypatch.setattr(upgrade, "verify_serve", verify)
    ops = make(None)
    # This regression checks profile propagation, independently of the
    # preservation schema and gateway health contracts exercised elsewhere.
    monkeypatch.setattr(upgrade.g, "preservation", lambda _home: state["before"])
    monkeypatch.setattr(upgrade, "asset_index_snapshot", lambda _home: state["asset_index_before"])
    monkeypatch.setattr(
        ops, "research_bot_gateway_health", lambda **_kwargs: state["research_bot_mcp_before"]
    )
    with pytest.raises(SystemExit, match="route-profile-observed"):
        if entry == "prepare_fence":
            ops.prepare_fence(state)
        else:
            ops.checkpoint(state, "prepared")
    assert observed == [(state["config"]["private_origin"], upgrade.LOCAL_KNOWLEDGE_MODE)]


def test_local_knowledge_operate_route_check_receives_profile(weekly_operate_protocol, monkeypatch):
    f, _control, _events = weekly_operate_protocol
    observed = []

    def verify(origin, mode=None):
        observed.append((origin, mode))
        raise SystemExit("route-profile-observed")

    monkeypatch.setattr(upgrade, "verify_serve", verify)
    with pytest.raises(SystemExit, match="route-profile-observed"):
        upgrade.operate(f.home, f.home / "source", mode=upgrade.LOCAL_KNOWLEDGE_MODE)
    assert observed == [("https://fixture.tail.ts.net", upgrade.LOCAL_KNOWLEDGE_MODE)]


def test_retention_cannot_purge_existing_deleted_history_during_deployment(tmp_path):
    import time

    upgrade.c.atomic(
        tmp_path / "research-web/index.json",
        {"sessions": {"fixture": {"deleted_at": time.time() - 31 * 86400}}},
    )
    with pytest.raises(upgrade.UpdateBlocked, match="retention_due"):
        upgrade.verify_retention(tmp_path)


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "ui",
        "mode",
        "backend",
        "dependency",
        "extra_ui",
        "ancestry",
        "reverted",
        "all_reverted",
    ],
)
def test_navigation_payload_is_exact_and_does_not_expand_backend_scope(monkeypatch, tmp_path, bad):
    """The deployed navigation is a frozen product, not a general UI allowance."""
    target = "f" * 40
    navigation = "4e8be6ac7405733755e4a00be10898504e71710a"
    ui = {
        f"app/research_web/ui/{name}.mjs" for name in ("app", "core", "intel", "shell", "workbench")
    }
    paths = {upgrade.MODULE, upgrade.TEST, "app/research_web/service.py", *ui}
    if bad == "dependency":
        paths.add("requirements/web.lock")
    if bad == "extra_ui":
        paths.add("app/research_web/ui/unreviewed.mjs")
    reverted = (
        ui
        if bad == "all_reverted"
        else {"app/research_web/ui/app.mjs"} if bad == "reverted" else set()
    )
    paths.difference_update(reverted)
    calls = []
    monkeypatch.setattr(upgrade.c, "clean", lambda *_: None)

    def git(_root, *args):
        calls.append(args)
        if args[0] == "merge-base":
            if bad == "ancestry" and navigation in args:
                raise upgrade.UpdateBlocked("resident_git_failed")
            return ""
        if args[0] == "diff":
            return "\n".join(sorted(paths))
        if args[0] == "rev-parse":
            revision, name = args[-1].split(":", 1)
            if name in ui:
                if revision == target and name in reverted:
                    return "a" * 40
                if bad == "ui" and revision == target:
                    return "c" * 40
                return ("b" if revision in (target, navigation) else "a") * 40
            if revision == target and (
                bad == "backend"
                and name == "app/research_web/service.py"
                or bad == "dependency"
                and name == "requirements/web.lock"
                or bad == "extra_ui"
                and name.endswith("unreviewed.mjs")
            ):
                return "b" * 40
            return "a" * 40
        if args[0] == "ls-tree":
            mode = "100755" if bad == "mode" and args[1] == target and args[-1] in ui else "100644"
            return f"{mode} blob {'a' * 40}\t{args[-1]}"
        pytest.fail("unexpected payload review query")

    monkeypatch.setattr(upgrade.c, "git", git)
    if bad is not None:
        with pytest.raises(upgrade.UpdateBlocked):
            upgrade.review(tmp_path, target)
    else:
        result = upgrade.review(tmp_path, target)
        assert set(result) == paths
        assert all(result[name] == "b" * 40 for name in ui)
        assert ("merge-base", "--is-ancestor", navigation, target) in calls


@pytest.mark.parametrize("bad", ["dependency", "payload", "mode", "workflow"])
def test_exact_profile_rejects_unreviewed_business_or_installation_changes(
    monkeypatch, tmp_path, bad
):
    monkeypatch.setattr(upgrade.c, "clean", lambda *_: None)
    path = (
        "requirements/web.lock"
        if bad == "dependency"
        else ("app/research_web/service.py" if bad in ["payload", "mode"] else upgrade.WORKFLOW)
    )

    def git(_root, *args):
        if args[0] == "merge-base":
            return ""
        if args[0] == "diff":
            return f"{upgrade.MODULE}\n{upgrade.TEST}\n{path}"
        if args[0] == "rev-parse":
            return "b" * 40 if args[-1].startswith("f" * 40) and bad != "mode" else "a" * 40
        if args[0] == "ls-tree":
            return (
                ("100755" if args[1] == "f" * 40 else "100644")
                + " blob "
                + "a" * 40
                + "\t"
                + args[-1]
            )
        if args[0] == "show":
            return (
                "unreviewed"
                if args[-1].startswith("f" * 40)
                else "tests/research_web/test_gateway_upgrade.py"
            )
        pytest.fail("unexpected profile query")

    monkeypatch.setattr(upgrade.c, "git", git)
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.review(tmp_path, "f" * 40)


@pytest.mark.parametrize(
    "already_registered,limit", [(False, 30), (True, 30), (True, 20), (True, 45)]
)
def test_reviewed_workflow_keeps_one_registered_upgrade_test(
    tmp_path, monkeypatch, already_registered, limit
):
    bare = "timeout-minutes: 20\npython -m pytest tests/research_web/test_gateway_upgrade.py"
    registered = bare + " " + upgrade.TEST
    original = registered if already_registered else bare
    monkeypatch.setattr(upgrade.c, "clean", lambda *_: None)

    def git(_source, *args):
        if args[0] == "merge-base":
            return ""
        if args[0] == "diff":
            return f"{upgrade.MODULE}\n{upgrade.TEST}\n{upgrade.WORKFLOW}"
        if args[0] == "rev-parse":
            return "a" * 40
        if args[0] == "ls-tree":
            return "100644 blob " + "a" * 40 + "\t" + args[-1]
        if args[0] == "show":
            return (
                original
                if args[1].startswith(upgrade.PAYLOAD)
                else registered.replace("timeout-minutes: 20", f"timeout-minutes: {limit}")
            )
        pytest.fail("unexpected review query")

    monkeypatch.setattr(upgrade.c, "git", git)
    if limit == 30:
        assert upgrade.WORKFLOW in upgrade.review(tmp_path, "f" * 40)
    else:
        with pytest.raises(upgrade.UpdateBlocked, match="workflow_scope"):
            upgrade.review(tmp_path, "f" * 40)


@pytest.mark.parametrize("tamper", ["none", "required-rule", "larger-limit"])
def test_reviewed_ci_policy_only_changes_bounded_timeout(tmp_path, monkeypatch, tamper):
    policy = ".agents/project-constraints.json"
    original = '{"required":["same tests","timeout-minutes: 20"],"strict":true}'
    candidate = original.replace("timeout-minutes: 20", "timeout-minutes: 30")
    if tamper == "required-rule":
        candidate = candidate.replace('"strict":true', '"strict":false')
    if tamper == "larger-limit":
        candidate = candidate.replace("timeout-minutes: 30", "timeout-minutes: 45")
    monkeypatch.setattr(upgrade.c, "clean", lambda *_: None)

    def git(_source, *args):
        if args[0] == "merge-base":
            return ""
        if args[0] == "diff":
            return f"{upgrade.MODULE}\n{upgrade.TEST}\n{policy}"
        if args[0] == "rev-parse":
            if args[-1].split(":", 1)[-1] in upgrade.NAVIGATION_FILES:
                return "a" * 40
            return "b" * 40 if args[-1].startswith("f" * 40) else "a" * 40
        if args[0] == "ls-tree":
            return "100644 blob " + "a" * 40 + "\t" + args[-1]
        if args[0] == "show":
            return original if args[-1].startswith(upgrade.PAYLOAD) else candidate
        pytest.fail("unexpected policy query")

    monkeypatch.setattr(upgrade.c, "git", git)
    if tamper == "none":
        assert policy in upgrade.review(tmp_path, "f" * 40)
    else:
        with pytest.raises(upgrade.UpdateBlocked):
            upgrade.review(tmp_path, "f" * 40)


@pytest.mark.parametrize("real_operations", [upgrade.MODE, *ASSET_PROFILES], indirect=True)
@pytest.mark.parametrize(
    "point",
    [
        "accepted",
        "candidate",
        "baseline",
        "config",
        "result",
        "record",
        "root-unlink",
        "root-sync",
        "gate-unlink",
        "gate-sync",
    ],
)
@pytest.mark.parametrize("after", [False, True])
def test_finish_failure_never_signals_again_in_same_stack(
    real_operations, monkeypatch, point, after
):
    home, state, system, make, uid = real_operations
    atomic, unlink, sync, record = (
        upgrade.c.atomic,
        Path.unlink,
        upgrade.c.sync_directory,
        upgrade.c.record,
    )
    fired = False

    def interrupt(operation, effect, *args, **kwargs):
        nonlocal fired
        selected = operation == point and not fired
        if selected and not after:
            fired = True
            raise OSError("fixture finish interruption")
        value = effect(*args, **kwargs)
        if selected:
            fired = True
            raise OSError("fixture finish interruption after effect")
        return value

    def write(path, value):
        names = {
            "accepted.json": "accepted",
            "candidate.json": "candidate",
            "config.json": "config",
            "model-upgrade-result.json": "result",
        }
        kind = "baseline" if path.parent.name == "baseline-reviews" else names.get(path.name)
        return interrupt(kind, atomic, path, value)

    def remove(path, *args, **kwargs):
        kind = (
            "root-unlink"
            if path == home / "resident/transaction.json"
            else ("gate-unlink" if path == home / "server/run/gateway-upgrade.json" else None)
        )
        return interrupt(kind, unlink, path, *args, **kwargs)

    def flush(path):
        # Inject only once source verification and startup have finished.
        final = (home / "server/run/model-upgrade-result.json").exists()
        kind = (
            (
                "root-sync"
                if path == home / "resident"
                else "gate-sync" if path == home / "server/run" else None
            )
            if final
            else None
        )
        return interrupt(kind, sync, path)

    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        ops = make(fence)
        # Patch only finish, to retain real forward method behavior.
        original = ops.finish

        def finish(value, result):
            monkeypatch.setattr(upgrade.c, "atomic", write)
            monkeypatch.setattr(Path, "unlink", remove)
            monkeypatch.setattr(upgrade.c, "sync_directory", flush)
            monkeypatch.setattr(
                upgrade.c, "record", lambda *a, **kw: interrupt("record", record, *a, **kw)
            )
            return original(value, result)

        ops.finish = finish
        result = upgrade.execute(ops, state)
    assert fired and result["status"] == "completion_unknown"
    assert system["events"].count("SIGTERM") == 1
    assert system["primary"] == system["gateway"] == state["target"]
    monkeypatch.undo()


@pytest.mark.parametrize("real_operations", [upgrade.MODE, *ASSET_PROFILES], indirect=True)
@pytest.mark.parametrize(
    "boundary", ["publish-journal", "stage-recorded", "owner-published", "releasing"]
)
def test_preparing_intent_recovers_partial_birth_fence(real_operations, monkeypatch, boundary):
    from research_workbench_entrypoint.resident import gateway_fence as module

    home, state, system, make, uid = real_operations
    monkeypatch.setattr(upgrade.g, "preservation", lambda _home: state["before"])
    make(None).prepare_fence(state)
    assert (
        json.loads((home / "server/run/gateway-upgrade.json").read_text())["phase"] == "preparing"
    )
    original_atomic, original_rename = module.atomic, module.exclusive_rename

    def write(path, value):
        original_atomic(path, value)
        if boundary == "stage-recorded" and path.name == "birth-fence.json" and value["slots"]:
            raise SystemExit("fixture kill after stage journal")
        if (
            boundary == "releasing"
            and path.name == "birth-fence.json"
            and any(s.get("releasing") for s in value["slots"])
        ):
            raise SystemExit("fixture kill during release")

    def rename(source, destination):
        original_rename(source, destination)
        if boundary == "publish-journal" and destination.name == "birth-fence.json":
            raise SystemExit("fixture kill after birth journal")
        if boundary == "owner-published" and destination.name == "owner.json":
            raise SystemExit("fixture kill after owner publish")

    monkeypatch.setattr(module, "atomic", write)
    monkeypatch.setattr(module, "exclusive_rename", rename)
    fence = BirthFence(home / "server", uid, transaction=state["transaction"])
    with pytest.raises(SystemExit):
        fence.__enter__()
        fence.__exit__(None, None, None)
    fence.release_database()
    monkeypatch.setattr(module, "atomic", original_atomic)
    monkeypatch.setattr(module, "exclusive_rename", original_rename)
    BirthFence.recover(home / "server", expected=state["transaction"])
    assert not (home / "server/run/birth-fence.json").exists()
    assert not list((home / "server/users").glob("*/state/owner.json"))
    assert make(None).idle() is True
    assert system["events"] == []


@pytest.mark.parametrize(
    "profile",
    [
        upgrade.MARKET_MODE,
        upgrade.MARKET_GAPS_MODE,
        upgrade.MARKET_HISTORY_MODE,
        upgrade.MARKET_TERMINAL_MODE,
        "reviewed-market-preview-v1",
        "reviewed-market-breadth-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
        upgrade.ASSET_V5_MODE,
        upgrade.ASSET_V6_MODE,
        upgrade.ASSET_V7_MODE,
        upgrade.ASSET_V8_MODE,
        upgrade.ASSET_V9_MODE,
        "reviewed-etf-weekly-v1",
        "reviewed-research-dossiers-v1",
        "reviewed-discovery-v1",
        "reviewed-etf-weekly-v2",
        "reviewed-etf-historical-v1",
    ],
)
def test_large_business_index_keeps_metadata_limit_and_profile_reader_binding(
    tmp_path, monkeypatch, profile
):
    root = tmp_path / "research-web"
    root.mkdir()
    path = root / "index.json"
    path.write_text(json.dumps({"sessions": {}, "automation_runs": {}, "padding": "x" * 1_100_000}))
    with pytest.raises(upgrade.UpdateBlocked, match="resident_record_invalid"):
        upgrade.read_json(path)
    upgrade.verify_retention(tmp_path)
    assert upgrade.asset_queries_idle(upgrade.read_business_index(path))
    calls = []

    def verify(home, expected, **kwargs):
        calls.append(kwargs)
        assert kwargs["index_reader"](path)["sessions"] == {}

    monkeypatch.setattr(upgrade.g, "verify_primary", verify)
    if profile in upgrade.EVENT_PRESERVATION_MODES:
        # Only isolate the reader dispatch in this transport-free unit test;
        # the actual operate tests retain the complete real primary gates.
        monkeypatch.setattr(
            upgrade, "weekly_primary_identity_precheck", lambda *_: {"active": False}
        )
        monkeypatch.setattr(upgrade, "event_schedules_disabled", lambda *_: {})
    upgrade.verify_primary(tmp_path, "a" * 40, profile)
    assert calls == [{"index_reader": upgrade.read_business_index}]
    with pytest.raises(upgrade.UpdateBlocked, match="asset_upgrade_index_invalid"):
        upgrade.read_business_index(tmp_path / "missing.json")


@pytest.mark.parametrize(
    "profile",
    [
        upgrade.MODE,
        upgrade.ASSET_MODE,
        upgrade.ASSET_V2_MODE,
        upgrade.ASSET_V3_MODE,
        upgrade.ASSET_V4_MODE,
    ],
)
def test_legacy_primary_reader_binding_is_unchanged(tmp_path, monkeypatch, profile):
    calls = []
    monkeypatch.setattr(
        upgrade.g, "verify_primary", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    upgrade.verify_primary(tmp_path, "a" * 40, profile)
    assert calls == [((tmp_path, "a" * 40), {})]


def test_market_gap_profile_freezes_resident_and_reviewed_source_checkpoint():
    assert upgrade.MARKET_GAPS_MODE == "reviewed-market-gaps-v1"
    assert (
        upgrade.previous_for(upgrade.MARKET_GAPS_MODE) == "99d3ee34977c47189a5638207c109a555f52a687"
    )
    assert upgrade.MARKET_GAPS_PAYLOAD == "9faeeca3003a912ca75799fb27b635ba1bb87a1a"


@pytest.mark.parametrize(
    "real_operations",
    [
        "reviewed-market-gaps-v1",
        "reviewed-market-history-v1",
        "reviewed-market-terminal-v1",
        "reviewed-market-preview-v1",
        "reviewed-market-breadth-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
        upgrade.ASSET_V7_MODE,
        upgrade.ASSET_V8_MODE,
        upgrade.ASSET_V9_MODE,
        "reviewed-etf-weekly-v1",
        "reviewed-research-dossiers-v1",
        "reviewed-discovery-v1",
        "reviewed-etf-weekly-v2",
        "reviewed-etf-historical-v1",
        upgrade.LOCAL_KNOWLEDGE_MODE,
    ],
    indirect=True,
)
@pytest.mark.parametrize(
    "response,expected",
    [
        (None, False),
        ({}, False),
        ({"inflight": None}, False),
        ({"inflight": [{}]}, False),
        ({"inflight": []}, True),
    ],
)
def test_market_refresh_activity_blocks_the_fixed_upgrade(
    real_operations, monkeypatch, response, expected
):
    home, state, _system, make, uid = real_operations
    original = upgrade.request_json
    monkeypatch.setattr(
        upgrade,
        "request_json",
        lambda url: response if url.endswith("/api/research/market") else original(url),
    )
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        assert make(fence).idle() is expected


def test_asset_v5_is_bound_to_actual_resident_and_merged_product():
    assert upgrade.ASSET_V5_MODE == "reviewed-asset-observation-v5"
    assert upgrade.previous_for(upgrade.ASSET_V5_MODE) == "51f09fa783694aae5234905933948394ca167dcc"
    assert upgrade.ASSET_V5_PAYLOAD == "88ef3817680ac822e2d7c819db845de4b7275173"


def test_market_history_profile_freezes_resident_and_reviewed_checkpoint():
    assert upgrade.MARKET_HISTORY_MODE == "reviewed-market-history-v1"
    assert (
        upgrade.previous_for(upgrade.MARKET_HISTORY_MODE)
        == "51f09fa783694aae5234905933948394ca167dcc"
    )
    assert upgrade.MARKET_HISTORY_PAYLOAD == "4f0a248fc87249d41e1c3f75f700c17c8351ad95"


@pytest.mark.parametrize("profile", [upgrade.MODE, *sorted(upgrade.ASSET_MODES)])
def test_target_manifest_preserves_old_lock_except_authorized_v5_combination(profile):
    old = {"code_commit": "a" * 40, "web_lock_sha256": "c" * 64, "installed_at": "old"}
    state = {"mode": profile, "manifest": old, "target": "b" * 40}
    target = upgrade.target_manifest(state)
    expected = {**old, "code_commit": "b" * 40}
    if profile == upgrade.FINGPT_MODE:
        expected["alphadesk_qa"] = True
    if profile == "reviewed-local-knowledge-v1":
        expected["weknora_origin"] = "https://mac-mini.tail947973.ts.net:9443"
    if profile in {
        upgrade.ASSET_V5_MODE,
        upgrade.ASSET_V6_MODE,
        upgrade.ASSET_V7_MODE,
        upgrade.ASSET_V8_MODE,
        upgrade.ASSET_V9_MODE,
        upgrade.MARKET_HISTORY_MODE,
        upgrade.MARKET_TERMINAL_MODE,
        "reviewed-market-preview-v1",
        "reviewed-market-breadth-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
    }:
        expected["web_lock_sha256"] = (
            "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
        )
    assert target == expected
    assert old == state["manifest"]


def test_market_terminal_profile_freezes_actual_resident_and_reviewed_checkpoint():
    assert upgrade.MARKET_TERMINAL_MODE == "reviewed-market-terminal-v1"
    assert (
        upgrade.previous_for(upgrade.MARKET_TERMINAL_MODE)
        == "0e0022ac792eba88fba0f233524f5c8d66024569"
    )
    assert upgrade.MARKET_TERMINAL_PAYLOAD == "ca20293b8244bb0644bf2039ddd96ee452a27b0b"
    assert (
        upgrade.MARKET_TERMINAL_WEB_LOCK_SHA256
        == "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
    )
    reader_hash = "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
    assert reader_hash == upgrade.MARKET_TERMINAL_EVIDENCE_SHA256
    assert upgrade.MARKET_TERMINAL_EVIDENCE_SHA256 == upgrade.ASSET_V6_EVIDENCE_SHA256
    assert upgrade.MARKET_TERMINAL_EVIDENCE_SHA256 != upgrade.ASSET_EVIDENCE_SHA256


@pytest.mark.parametrize("real_operations", ["reviewed-market-terminal-v1"], indirect=True)
@pytest.mark.parametrize("credential", ["credential_configured", "credential_storage"])
def test_market_terminal_preserves_credential_contract(real_operations, monkeypatch, credential):
    home, state, _system, make, uid = real_operations
    original = upgrade.request_json

    def request(url):
        value = original(url)
        if url.endswith("/api/research/runtime"):
            return {
                **value,
                credential: False if credential == "credential_configured" else "changed",
            }
        return value

    # Model metadata is checked by the existing preservation gate rather than
    # calling a provider or reading a secret; changing its contract must refuse.
    monkeypatch.setattr(upgrade, "request_json", request)
    upgrade.g.write_upgrade_journal(home / "server/run/gateway-upgrade.json", state)
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        ops = make(fence)
        with pytest.raises(
            upgrade.UpdateBlocked, match="model_upgrade_credential_metadata_changed"
        ):
            ops.verify(previous=True)


def test_asset_v6_binds_verified_resident_product_reader_and_unchanged_old_contracts():
    assert upgrade.ASSET_V6_MODE == "reviewed-asset-observation-v6"
    assert upgrade.previous_for(upgrade.ASSET_V6_MODE) == "c1a260fa1d8dcf013426aca938d7e46a98aaee28"
    assert upgrade.ASSET_V6_PAYLOAD == "eac6806822294d75da990c751d88ec156a417f62"
    reader_hash = "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
    assert reader_hash == upgrade.ASSET_V6_EVIDENCE_SHA256
    assert (
        upgrade.ASSET_EVIDENCE_SHA256
        == "ec022e39a89a3dbd021fca26049342ce149077f5beb62a8df2aba7826d016d25"
    )
    assert (
        upgrade.CONTROLLER_SHA256
        == "4924299104d5f82a9cc732bb2ca1f811694d14056d58a2762e7c86e40f6665a2"
    )
    assert (
        upgrade.CONTROLLER_MODULE_SHA256
        == "b432f519e14a2e851a7eb39a3de179f99494b9347c857694c4192477a7996846"
    )


def test_asset_v7_pins_current_resident_and_merged_panel_product():
    assert upgrade.ASSET_V7_MODE == "reviewed-asset-observation-v7"
    assert upgrade.previous_for(upgrade.ASSET_V7_MODE) == "c4e953c4386c615cde89ad2d014d60c6e2959303"
    assert upgrade.ASSET_V7_PAYLOAD == "3a62ca1a3bff0927db681322a1ff028f08cf03cd"
    assert upgrade.ASSET_V7_WEB_LOCK_SHA256 == upgrade.ASSET_V6_WEB_LOCK_SHA256
    assert (
        "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
        == upgrade.ASSET_V7_EVIDENCE_SHA256
    )
    assert upgrade.ASSET_V6_PREVIOUS == "c1a260fa1d8dcf013426aca938d7e46a98aaee28"
    assert upgrade.ASSET_V6_PAYLOAD == "eac6806822294d75da990c751d88ec156a417f62"


def test_asset_v8_registers_fixed_period_repair_without_rewriting_v7():
    assert (
        hashlib.sha256(
            (Path(__file__).resolve().parents[2] / "requirements/web.lock").read_bytes()
        ).hexdigest()
        == upgrade.ASSET_V8_WEB_LOCK_SHA256
    )
    assert upgrade.ASSET_V8_PAYLOAD == "dee0cce4dbc65782dba2c720f33ada683457d72a"
    assert upgrade.ASSET_V8_WEB_LOCK_SHA256 == upgrade.ASSET_V7_WEB_LOCK_SHA256
    assert (
        "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
        == upgrade.ASSET_V8_EVIDENCE_SHA256
    )
    assert "reviewed-asset-observation-v8" in upgrade.ASSET_MODES
    assert upgrade.previous_for("reviewed-asset-observation-v8") == (
        "b438447071d08eec38902b2a50610644283885f9"
    )
    assert upgrade.ASSET_V7_PREVIOUS == "c4e953c4386c615cde89ad2d014d60c6e2959303"
    assert upgrade.ASSET_V7_PAYLOAD == "3a62ca1a3bff0927db681322a1ff028f08cf03cd"


def test_etf_weekly_profile_freezes_registered_resident_and_merged_product():
    assert upgrade.previous_for("reviewed-etf-weekly-v1") == (
        "5343e18d9f203a87f2d958218e4288afa527711f"
    )
    assert upgrade.ETF_WEEKLY_MODE == "reviewed-etf-weekly-v1"
    # Product acceptance and operator acceptance remain separate gates.
    assert upgrade.ETF_WEEKLY_PAYLOAD == "988046d23f9951f889a3b9d02e355ed59fd6aa65"
    assert upgrade.ETF_WEEKLY_MODE in upgrade.ASSET_MODES
    reader_hash = "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb"
    assert reader_hash == upgrade.ASSET_V6_EVIDENCE_SHA256


@pytest.mark.parametrize(
    "real_operations",
    [
        "reviewed-etf-weekly-v1",
        "reviewed-market-breadth-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-research-dossiers-v1",
        "reviewed-discovery-v1",
        "reviewed-etf-weekly-v2",
        "reviewed-etf-historical-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
        upgrade.LOCAL_KNOWLEDGE_MODE,
    ],
    indirect=True,
)
@pytest.mark.parametrize("active", [True, None, "false", 0])
def test_etf_weekly_host_activity_requires_explicit_false(real_operations, monkeypatch, active):
    home, state, system, make, uid = real_operations
    original = upgrade.request_json

    def request(url):
        value = original(url)
        if url.endswith("/api/research/resident"):
            return {**value, "active": active}
        return value

    monkeypatch.setattr(upgrade, "request_json", request)
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        assert upgrade.execute(make(fence), state) == {"status": "deferred"}
    assert system["events"] == []
    assert not (home / "resident/transaction.json").exists()
    assert not (home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize(
    "real_operations",
    [
        "reviewed-etf-weekly-v1",
        "reviewed-market-breadth-v1",
        "reviewed-event-research-v1",
        "reviewed-market-overview-live-v1",
        "reviewed-market-overview-live-v2",
        "reviewed-market-daily-v1",
        "reviewed-unified-navigation-v1",
        "reviewed-research-dossiers-v1",
        "reviewed-discovery-v1",
        "reviewed-etf-weekly-v2",
        "reviewed-etf-historical-v1",
        "reviewed-etf-weekly-admission-v1",
        "reviewed-etf-weekly-admission-v2",
        upgrade.LOCAL_KNOWLEDGE_MODE,
    ],
    indirect=True,
)
@pytest.mark.parametrize("guard", ["runtime", "runtime-unknown", "pool", "pool-unknown"])
def test_etf_weekly_native_or_pool_activity_defers_without_effects(
    real_operations, monkeypatch, guard
):
    home, state, system, make, uid = real_operations
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        ops = make(fence)
        if guard.startswith("runtime"):

            def activity(_probe):
                if guard == "runtime-unknown":
                    raise ValueError("fixture_runtime_unknown")
                return ["fixture-active-session"]

            monkeypatch.setattr(ops.manager, "_active_research_read_only", activity)
        else:
            monkeypatch.setattr(
                upgrade, "reserved_owners", lambda *_: False if guard == "pool" else None
            )
        assert upgrade.execute(ops, state) == {"status": "deferred"}
    assert system["events"] == []
    assert not (home / "resident/transaction.json").exists()
    assert not (home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize(
    "profile", ["reviewed-etf-weekly-v1", "reviewed-etf-weekly-v2", "reviewed-etf-historical-v1"]
)
def test_etf_weekly_preserves_install_lock_without_dependency_exception(profile):
    old = {"code_commit": "a" * 40, "web_lock_sha256": "c" * 64}
    state = {"mode": profile, "manifest": old, "target": "b" * 40}
    assert upgrade.target_manifest(state) == {**old, "code_commit": "b" * 40}
    assert old == state["manifest"]


def test_dossiers_profile_binds_verified_resident_and_merged_product():
    assert upgrade.DOSSIERS_MODE == "reviewed-research-dossiers-v1"
    assert upgrade.previous_for(upgrade.DOSSIERS_MODE) == "5343e18d9f203a87f2d958218e4288afa527711f"
    assert upgrade.DOSSIERS_PAYLOAD == "1780064b712afb61ff18f2f1811650fc31fd3038"
    assert upgrade.DOSSIERS_MODE in upgrade.ASSET_MODES
    assert upgrade.target_manifest(
        {"mode": upgrade.DOSSIERS_MODE, "manifest": {"web_lock_sha256": "old"}, "target": "b" * 40}
    ) == {"web_lock_sha256": "old", "code_commit": "b" * 40}


def test_etf_weekly_v2_profile_freezes_combined_product_without_rewriting_v1():
    assert upgrade.ETF_WEEKLY_V2_MODE == "reviewed-etf-weekly-v2"
    assert upgrade.previous_for(upgrade.ETF_WEEKLY_V2_MODE) == (
        "5343e18d9f203a87f2d958218e4288afa527711f"
    )
    assert upgrade.ETF_WEEKLY_V2_PAYLOAD == "56709a8dbb6e01d2ab17b64533319e199ebef86f"
    assert upgrade.ETF_WEEKLY_PAYLOAD == "988046d23f9951f889a3b9d02e355ed59fd6aa65"
    assert upgrade.ETF_WEEKLY_V2_MODE in upgrade.ASSET_MODES
    assert "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb" == (
        upgrade.ASSET_V6_EVIDENCE_SHA256
    )
    lock = Path(__file__).resolve().parents[2] / "requirements/web.lock"
    assert hashlib.sha256(lock.read_bytes()).hexdigest() == upgrade.ASSET_V6_WEB_LOCK_SHA256


def _weekly_v2_dossiers(home, state, uid):
    from app.research_web.dossiers import DossierService
    from app.research_web.store import Store

    archives = []
    for root in (home / "research-web", home / "server/users" / uid / "research-web"):
        research = SimpleNamespace(store=Store(root))
        research.store.save()
        service = DossierService(research)
        dossier = service.create(
            {
                "title": "保全档案",
                "subject": {"kind": "theme", "key": "energy", "label": "能源"},
                "idempotency_key": "create-0001",
            }
        )
        archives.append((service, dossier))
    state["before"] = upgrade.g.preservation(home)
    state["asset_index_before"] = upgrade.asset_index_snapshot(home)
    assert "@dossiers" in state["asset_index_before"]["primary"]
    assert "@dossiers" in state["asset_index_before"]["private"][uid]
    return archives


@pytest.mark.parametrize(
    "real_operations", ["reviewed-etf-weekly-v2", "reviewed-etf-historical-v1"], indirect=True
)
@pytest.mark.parametrize("failed", [None, *upgrade.FORWARD])
def test_weekly_v2_dossiers_survive_each_transaction_or_rollback(real_operations, failed):
    home, state, system, make, uid = real_operations
    _weekly_v2_dossiers(home, state, uid)
    system["fail"] = failed
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state)
    assert result["status"] == ("deployed" if failed is None else "rolled_back")
    upgrade.verify_asset_index(home, state)


@pytest.mark.parametrize(
    "real_operations", ["reviewed-etf-weekly-v2", "reviewed-etf-historical-v1"], indirect=True
)
@pytest.mark.parametrize("scope", [0, 1])
@pytest.mark.parametrize("boundary", ["verify_target", "finish", "recover"])
def test_weekly_v2_changed_dossiers_keep_recovery_fenced(real_operations, scope, boundary):
    home, state, _system, make, uid = real_operations
    archives = _weekly_v2_dossiers(home, state, uid)
    service, dossier = archives[scope]

    def mutate():
        service.patch(
            dossier["id"],
            {"expected_revision": 1, "idempotency_key": "patch-0001", "title": "不得丢失的变更"},
        )

    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        ops = make(fence)
        original_action, original_finish = ops.action, ops.finish

        def action(name, value):
            if name == boundary:
                mutate()
            return original_action(name, value)

        def finish(value, result):
            if boundary == "finish":
                mutate()
            return original_finish(value, result)

        ops.action, ops.finish = action, finish
        if boundary == "recover":
            upgrade.g.write_upgrade_journal(home / "server/run/gateway-upgrade.json", state)
            mutate()
        result = upgrade.execute(ops, state, recovering=boundary == "recover")
    assert result["status"] in {"recovery_required", "completion_unknown"}
    assert result.get("preserved") is not True
    assert (home / "server/run/gateway-upgrade.json").exists()
    assert not (home / "server/run/model-upgrade-result.json").exists()


@pytest.mark.parametrize(
    "damage",
    [None, "missing", "dirty", "source-mismatch", "target-mismatch", "checksum", "mode", "alias"],
)
def test_real_recovery_zip_preserves_dossiers_with_old_wheel(tmp_path, monkeypatch, damage):
    """Run the actual zip entry with no dossier module in the installed old app."""
    import os
    import shutil
    import zipfile

    from app.research_web.dossiers.storage import DossierStore

    project = Path(upgrade.__file__).parents[2]
    authority = tmp_path / "authority"
    authority.mkdir()

    def only_python_and_contracts(folder, names):
        return [
            name
            for name in names
            if name == "__pycache__"
            or (Path(folder, name).is_file() and Path(name).suffix not in {".py", ".json"})
        ]

    # Dossier preservation imports the bounded iFinD exception vocabulary through DataHub.
    for name in ("app", "core", "data_layer", "research_workbench_entrypoint", "runtimes"):
        shutil.copytree(project / name, authority / name, ignore=only_python_and_contracts)

    def git(where, *args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(where), *args], text=True, stderr=subprocess.PIPE
        ).strip()

    git(authority, "init")
    git(authority, "config", "user.email", "fixture@example.invalid")
    git(authority, "config", "user.name", "Fixture")
    git(authority, "add", ".")
    git(authority, "commit", "-m", "frozen recovery fixture")
    target = git(authority, "rev-parse", "HEAD")
    home = tmp_path / "private-home"
    source = home / "resident/artifacts" / target / "source"
    source.parent.mkdir(parents=True)
    subprocess.run(
        ["/usr/bin/git", "clone", "--no-hardlinks", str(authority), str(source)],
        check=True,
        capture_output=True,
    )
    (home / "server/run").mkdir(parents=True)
    (home / "server/users").mkdir()
    (home / "logs").mkdir()
    data = home / "research-web"
    data.mkdir()
    (data / "index.json").write_text(json.dumps({"notes": {"fixture": "preserved"}}))
    with DossierStore(data).connection(write=True):
        pass
    fake_user = tmp_path / "fake-user"
    (fake_user / "Library/LaunchAgents").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_user))
    real_run = upgrade.g.run

    def local_system_only(argv, *args, **kwargs):
        if argv[0] == "/bin/launchctl" or argv[:2] == [
            "/usr/bin/env",
            "PATH=" + upgrade.g.RECOVERY_PATH,
        ]:
            return "fixture system command"
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(upgrade.g, "run", local_system_only)
    python = os.environ.get("RWB_RECOVERY_OLD_PYTHON", sys.executable)
    recovery = upgrade.install_recovery(home, source, target, python)
    artifact = Path(recovery["artifact"])
    with zipfile.ZipFile(artifact) as archive:
        assert json.loads(archive.read("manifest.json"))["source"] == str(source)
    state = {
        "version": 4,
        "mode": "reviewed-research-dossiers-v1",
        "target": target,
        "source": str(source),
        "recovery": recovery,
    }
    if damage == "source-mismatch":
        state["source"] = str(home / "other-source")
    elif damage == "target-mismatch":
        state["target"] = "b" * 40
    elif damage == "mode":
        state["mode"] = "unreviewed"
    elif damage == "checksum":
        state["recovery"] = {**recovery, "sha256": "0" * 64}
    journal = home / "server/run/gateway-upgrade.json"
    journal.write_text(json.dumps(state))
    journal.chmod(0o600)
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("PYTHONPATH", None)
    if "RWB_RECOVERY_OLD_PYTHON" not in os.environ:
        old_site = tmp_path / "old-wheel"
        (old_site / "app/research_web").mkdir(parents=True)
        (old_site / "app/__init__.py").write_text("")
        (old_site / "app/research_web/__init__.py").write_text("")
        env["PYTHONPATH"] = str(old_site)
    old_check = "import importlib.util; assert importlib.util.find_spec('app.research_web.dossier_preservation') is None"
    baseline = subprocess.run(
        [python, "-P", "-c", old_check],
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert baseline.returncode == 0, baseline.stderr
    if damage == "missing":
        source.rename(source.with_name("retained-source"))
    elif damage == "alias":
        retained = source.with_name("retained-source")
        source.rename(retained)
        source.symlink_to(retained, target_is_directory=True)
    elif damage == "dirty":
        with (source / "app/research_web/dossier_preservation.py").open("a") as stream:
            stream.write("\n# changed frozen source\n")
    script = r"""
import json, os, runpy, subprocess, sys
from pathlib import Path
archive, home, python, old_check = sys.argv[1:]
sys.path.insert(0, archive)
from resident import model_provider_upgrade as u
original_path = os.environ.get("PYTHONPATH")
def probe(*args, **kwargs):
    home_path = Path(home)
    (home_path / "probe-called").write_text("fixture probe")
    snapshot = u.asset_index_snapshot(home_path)
    assert "@dossiers" in snapshot["primary"]
    u.verify_asset_index(home_path, {"mode": u.DOSSIERS_MODE, "asset_index_before": snapshot})
    assert os.environ.get("PYTHONPATH") == original_path
    child = subprocess.run([python, "-P", "-c", old_check], cwd=home, capture_output=True, text=True)
    assert child.returncode == 0, child.stderr
    return {"status": "not_required", "frozen_dossiers_verified": True, "old_child_unchanged": True}
u.operate = probe
sys.argv = [archive, "recover", "--home", home]
runpy.run_path(archive, run_name="__main__")
"""
    completed = subprocess.run(
        [python, "-P", "-c", script, str(artifact), str(home), python, old_check],
        check=False,
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    if damage is None:
        assert completed.returncode == 0, completed.stderr
        assert result["frozen_dossiers_verified"] and result["old_child_unchanged"]
    else:
        assert completed.returncode == 1
        assert not (home / "probe-called").exists()
        assert result["reason"] == "model_upgrade_recovery_source_unavailable"


def test_etf_historical_profile_freezes_product_ancestor_and_current_resident():
    assert upgrade.ETF_HISTORICAL_MODE == "reviewed-etf-historical-v1"
    assert upgrade.previous_for(upgrade.ETF_HISTORICAL_MODE) == (
        "b438447071d08eec38902b2a50610644283885f9"
    )
    assert upgrade.ETF_HISTORICAL_PAYLOAD == "bb4d2e657872ecb24df5bb0e89f571b4600b84d1"
    assert upgrade.ETF_HISTORICAL_MODE in upgrade.ASSET_MODES
    assert upgrade.ETF_WEEKLY_V2_PREVIOUS == "5343e18d9f203a87f2d958218e4288afa527711f"
    assert upgrade.ETF_WEEKLY_V2_PAYLOAD == "56709a8dbb6e01d2ab17b64533319e199ebef86f"
    assert "5c3077b7fac26f6836384f678514136802bcf2ed03a0a589aaac10e80111eebb" == (
        upgrade.ASSET_V6_EVIDENCE_SHA256
    )
    lock = Path(__file__).resolve().parents[2] / "requirements/web.lock"
    assert hashlib.sha256(lock.read_bytes()).hexdigest() == upgrade.ASSET_V6_WEB_LOCK_SHA256


def test_asset_v9_freezes_current_reader_and_keeps_previous_profiles():
    assert upgrade.ASSET_V9_MODE == "reviewed-asset-observation-v9"
    assert upgrade.previous_for(upgrade.ASSET_V9_MODE) == "b438447071d08eec38902b2a50610644283885f9"
    assert upgrade.ASSET_V9_PAYLOAD == "b500fcbe9b95632667a6194e519f7e8a743c4221"
    assert (
        hashlib.sha256(Path(upgrade.__file__).with_name("evidence.py").read_bytes()).hexdigest()
        == upgrade.ASSET_V9_EVIDENCE_SHA256
    )
    assert upgrade.ASSET_V9_EVIDENCE_SHA256 != upgrade.ASSET_V8_EVIDENCE_SHA256
    assert upgrade.ASSET_V9_WEB_LOCK_SHA256 == upgrade.ASSET_V8_WEB_LOCK_SHA256


def test_market_breadth_profile_freezes_approved_combination_and_verified_previous():
    assert getattr(upgrade, "MARKET_BREADTH_MODE", None) == "reviewed-market-breadth-v1"
    assert upgrade.previous_for(upgrade.MARKET_BREADTH_MODE) == (
        "b800e50366d1a0868372bbf173822976066c143f"
    )
    assert upgrade.MARKET_BREADTH_PAYLOAD == "4c72ed4349c087cf0b7d037d7133b84201a76d5f"
    assert upgrade.MARKET_BREADTH_MODE in upgrade.ASSET_MODES
    assert upgrade.MARKET_BREADTH_EVIDENCE_SHA256 == upgrade.MARKET_PREVIEW_EVIDENCE_SHA256
    assert upgrade.MARKET_BREADTH_WEB_LOCK_SHA256 == upgrade.MARKET_PREVIEW_WEB_LOCK_SHA256
    manifest = {"code_commit": "old", "web_lock_sha256": "old-lock"}
    assert upgrade.target_manifest(
        {"manifest": manifest, "mode": upgrade.MARKET_BREADTH_MODE, "target": "new"}
    ) == {
        **manifest,
        "code_commit": "new",
        "web_lock_sha256": upgrade.MARKET_BREADTH_WEB_LOCK_SHA256,
    }


def test_market_preview_profile_freezes_authorized_product_and_current_resident():
    assert getattr(upgrade, "MARKET_PREVIEW_MODE", None) == "reviewed-market-preview-v1"
    assert upgrade.previous_for(upgrade.MARKET_PREVIEW_MODE) == (
        "36fd990ceed88d2fc595443926105c4b2601fbf6"
    )
    assert upgrade.MARKET_PREVIEW_PAYLOAD == "e56d9718e12c2252128a6690ca202c7ae21f341e"
    assert upgrade.MARKET_PREVIEW_MODE in upgrade.ASSET_MODES
    assert upgrade.MARKET_PREVIEW_EVIDENCE_SHA256 == (
        "193f4fcc7e27ab1fd9fd87c4d30a0ca200476fe74c6cc4c6c7dad6bb8ce63988"
    )
    assert upgrade.MARKET_PREVIEW_WEB_LOCK_SHA256 == (
        "7c631d4fa5354170c622225be129a09f7f5890457aa0521bd5f46cecb6bb7102"
    )
    assert upgrade.MARKET_TERMINAL_PREVIOUS == "0e0022ac792eba88fba0f233524f5c8d66024569"
    assert upgrade.MARKET_TERMINAL_PAYLOAD == "ca20293b8244bb0644bf2039ddd96ee452a27b0b"


def test_weekly_admission_frozen_successor():
    assert upgrade.ETF_WEEKLY_ADMISSION_MODE == "reviewed-etf-weekly-admission-v1"
    assert (
        upgrade.previous_for(upgrade.ETF_WEEKLY_ADMISSION_MODE)
        == "36fd990ceed88d2fc595443926105c4b2601fbf6"
    )
    assert upgrade.ETF_WEEKLY_ADMISSION_PAYLOAD == "bacb423cea203ba0469b5c7f21bfd581408b03ef"
    assert upgrade.ETF_WEEKLY_ADMISSION_MODE in upgrade.ASSET_MODES


def test_weekly_admission_requires_explicit_action_before_configuration(monkeypatch, tmp_path):
    monkeypatch.setattr(upgrade.c, "configured", lambda *_: pytest.fail("configuration touched"))
    with pytest.raises(upgrade.UpdateBlocked, match="weekly_monitoring_authorization_required"):
        upgrade.operate(tmp_path, mode="reviewed-etf-weekly-admission-v1")


@pytest.fixture(params=["reviewed-etf-weekly-admission-v1", "reviewed-etf-weekly-admission-v2"])
def weekly_bridge(tmp_path, monkeypatch, request):
    import copy
    from dataclasses import asdict

    from app.research_web.report_workflows import owner
    from app.research_web.report_workflows.legacy_monitoring import LegacyMonitoringExpectation

    home = tmp_path / "home"
    root = home / "research-web"
    rid, sid, uid = "a" * 32, str(uuid4()), str(uuid4())
    run = root / "report-workflows/runs" / rid
    session = root / "sessions" / sid / "inputs/report-workflow"
    for folder in (run / "snapshots", session / "snapshots", home / "server/run"):
        folder.mkdir(parents=True, mode=0o700)
    for folder in (
        home,
        root,
        root / "report-workflows",
        root / "report-workflows/runs",
        home / "server",
    ):
        folder.chmod(0o700)
    snap, context = b'{"snapshot":true}', b'{"context":true}'
    sha = lambda b: hashlib.sha256(b).hexdigest()
    for folder in (run, session):
        (folder / "snapshots/report-data.json").write_bytes(snap)
    (session / "run-context.json").write_bytes(context)
    contract = {"source": "frozen"}
    row = {
        "id": rid,
        "session_id": sid,
        "owner_id": uid,
        "version": 5,
        "workflow_id": "huaan-etf-weekly",
        "run_ref": f"runs/{rid}",
        "execution_purpose": "historical_acceptance",
        "status": "needs_attention",
        "research_submission_state": "unknown",
        "updated_at": 124.0,
        "failure_code": "research_submission_unknown",
        "collected_at": 111,
        "weekly_context_sha256": sha(context),
        "dataset_snapshot_sha256": sha(snap),
        "weekly_data_contract": contract,
    }
    index = root / "report-workflows/catalog.json"
    index.write_text(json.dumps({"schema_version": 1, "workflows": {}, "runs": {rid: row}}))
    index.chmod(0o600)
    (index.parent / "catalog.lock").touch(mode=0o600)
    expected = LegacyMonitoringExpectation(
        rid,
        sid,
        5,
        uid,
        upgrade._weekly_digest(row),
        sha(context),
        sha(snap),
        upgrade._weekly_digest(contract),
    )
    action = {
        "schema_version": 1,
        "profile": "weekly-legacy-monitoring-v1",
        "operation_id": upgrade.WEEKLY_OPERATION_ID,
        "expected_identity": asdict(expected),
    }
    action_path = home / "action.json"
    action_path.write_text(json.dumps(action))
    action_path.chmod(0o600)
    monkeypatch.setattr(upgrade, "WEEKLY_ACTION_SHA256", upgrade._weekly_digest(action))
    monkeypatch.setattr(
        owner, "resolve_primary_owner", lambda service, expected: {"id": expected, "role": "admin"}
    )
    monkeypatch.setattr(upgrade, "reserved_owners", lambda *_: True)
    monkeypatch.setattr(upgrade, "_weekly_native_idle", lambda *_: None)
    gets = []

    def get(url):
        gets.append(url)
        return json.loads(index.read_text())["runs"][rid]

    monkeypatch.setattr(upgrade, "request_json", get)
    state = {
        "mode": request.param,
        "transaction": str(uuid4()),
        "config": {"web_port": 8088},
    }
    return SimpleNamespace(
        home=home,
        root=root,
        row=copy.deepcopy(row),
        index=index,
        action=action,
        path=action_path,
        state=state,
        gets=gets,
        rid=rid,
    )


def bridge(fixture, *, recovering=False):
    return upgrade.weekly_monitoring_bridge(
        fixture.home,
        fixture.state,
        None,
        None if recovering else fixture.path,
        recovering=recovering,
    )


def test_weekly_bridge_changes_only_control_and_recovers(weekly_bridge):
    f = weekly_bridge
    bridge(f)
    after = json.loads(f.index.read_text())["runs"][f.rid]
    assert {
        k: v
        for k, v in after.items()
        if k not in {"monitoring_disposition", "monitoring_end_receipt", "status"}
    } == {k: v for k, v in f.row.items() if k != "status"}
    assert after["status"] == "cancelled"
    assert after["research_submission_state"] == "unknown"
    receipt = upgrade._weekly_private_json(f.home / "server/run/weekly-monitoring-receipt.json")
    assert receipt["native_cancelled"] is False and receipt["preserve_unknown"] is True
    before = f.index.read_bytes()
    bridge(f, recovering=True)
    bridge(f)
    assert f.index.read_bytes() == before
    assert len(f.gets) == 2


@pytest.mark.parametrize(
    "case",
    [
        "extra",
        "boolean-version",
        "bool-schema",
        "unsafe-id",
        "hash",
        "mode",
        "symlink",
        "hardlink",
        "duplicate",
        "oversize",
    ],
)
def test_weekly_sealed_action_rejects_without_catalog_change(weekly_bridge, case):
    import os

    f = weekly_bridge
    before = f.index.read_bytes()
    if case == "extra":
        f.action["data_root"] = "/outside"
    if case == "boolean-version":
        f.action["expected_identity"]["version"] = True
    if case == "bool-schema":
        f.action["schema_version"] = True
    if case == "unsafe-id":
        f.action["expected_identity"]["run_id"] = "../outside"
    if case == "hash":
        f.action["expected_identity"]["run_sha256"] = "b" * 64
    f.path.write_text(json.dumps(f.action))
    if case == "mode":
        f.path.chmod(0o644)
    if case == "symlink":
        target = f.path.with_suffix(".target")
        f.path.rename(target)
        f.path.symlink_to(target)
    if case == "hardlink":
        os.link(f.path, f.path.with_suffix(".link"))
    if case == "duplicate":
        f.path.write_text('{"schema_version":1,"schema_version":1}')
    if case == "oversize":
        f.path.write_bytes(b" " * (256 * 1024 + 1))
    with pytest.raises((upgrade.UpdateBlocked, WorkflowError, ValueError, OSError, RuntimeFailure)):
        bridge(f)
    assert f.index.read_bytes() == before
    assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()


@pytest.mark.parametrize(
    "field", ["research_submission_protocol", "weekly_execution_scope", "claim"]
)
def test_weekly_bridge_domain_rejects_new_protocol_and_claim(weekly_bridge, field):
    f = weekly_bridge
    data = json.loads(f.index.read_text())
    if field == "claim":
        (f.root / "report-workflows/runs" / f.rid / "weekly-rpc-attempt.json").write_text("{}")
    else:
        data["runs"][f.rid][field] = "new"
        f.index.write_text(json.dumps(data))
    before = f.index.read_bytes()
    with pytest.raises((upgrade.UpdateBlocked, WorkflowError, ValueError, OSError, RuntimeFailure)):
        bridge(f)
    assert f.index.read_bytes() == before


@pytest.mark.parametrize("record", ["intent", "receipt", "root", "action", "disk-after"])
def test_weekly_bridge_recovery_rejects_changed_binding(weekly_bridge, record):
    f = weekly_bridge
    bridge(f)
    if record in {"intent", "receipt"}:
        path = f.home / f"server/run/weekly-monitoring-{record}.json"
        value = json.loads(path.read_text())
        value["operation_id"] = "changed"
        path.write_text(json.dumps(value))
    elif record == "root":
        f.root.rename(f.root.with_name("old"))
        f.root.mkdir(mode=0o700)
    elif record == "action":
        f.path.write_text("{}")
    else:
        value = json.loads(f.index.read_text())
        value["runs"][f.rid]["failure_code"] = "changed"
        f.index.write_text(json.dumps(value))
    with pytest.raises((upgrade.UpdateBlocked, WorkflowError, ValueError, OSError, RuntimeFailure)):
        bridge(f, recovering=True)


def test_weekly_bridge_refresh_failure_keeps_decision(weekly_bridge, monkeypatch):
    f = weekly_bridge
    monkeypatch.setattr(
        upgrade, "request_json", lambda *_: (_ for _ in ()).throw(OSError("GET failed"))
    )
    with pytest.raises(OSError):
        bridge(f)
    assert json.loads(f.index.read_text())["runs"][f.rid]["status"] == "cancelled"
    assert (f.home / "server/run/weekly-monitoring-receipt.json").exists()


@pytest.mark.parametrize(
    "boundary",
    [
        "intent-before",
        "intent-after",
        "catalog-before",
        "catalog-after",
        "receipt-before",
        "receipt-after",
    ],
)
def test_weekly_bridge_crash_boundaries_preserve_and_retry(weekly_bridge, monkeypatch, boundary):
    from app.research_web.report_workflows.catalog import ReportWorkflowService

    f = weekly_bridge
    publish, end = upgrade._weekly_publish, ReportWorkflowService.end_legacy_monitoring

    def injected(path, value):
        label = "intent" if "intent" in path.name else "receipt"
        if boundary == label + "-before":
            raise OSError("before publication")
        publish(path, value)
        if boundary == label + "-after":
            raise OSError("after publication")

    def domain(self, *args, **kwargs):
        if kwargs.get("apply") and boundary == "catalog-before":
            raise OSError("before catalog")
        value = end(self, *args, **kwargs)
        if kwargs.get("apply") and boundary == "catalog-after":
            raise OSError("after catalog")
        return value

    monkeypatch.setattr(upgrade, "_weekly_publish", injected)
    monkeypatch.setattr(ReportWorkflowService, "end_legacy_monitoring", domain)
    with pytest.raises((OSError, upgrade.UpdateBlocked)):
        bridge(f)
    monkeypatch.setattr(upgrade, "_weekly_publish", publish)
    monkeypatch.setattr(ReportWorkflowService, "end_legacy_monitoring", end)
    bridge(f)
    assert json.loads(f.index.read_text())["runs"][f.rid]["research_submission_state"] == "unknown"
    assert (f.home / "server/run/weekly-monitoring-receipt.json").exists()


@pytest.mark.parametrize(
    "case",
    [
        "parent-running",
        "running-string",
        "missing-list",
        "duplicate-session",
        "missing-catalog",
        "active-child",
        "orphan",
        "duplicate-child",
        "wrong-origin",
        "wrong-parent",
    ],
)
def test_weekly_native_catalog_strict_real_client_protocol(monkeypatch, case):
    import asyncio

    import app.research_web.client as client_module

    rows = [
        {
            "sessionId": "parent",
            "running": False,
            "projections": {
                "values": {"subagentCatalog": [{"id": "child", "mode": "continuable"}]}
            },
        },
        {
            "sessionId": "child",
            "running": False,
            "origin": "subagent",
            "parentSessionId": "parent",
            "projections": {"values": {"subagentCatalog": []}},
        },
    ]
    if case == "parent-running":
        rows[0]["running"] = True
    if case == "running-string":
        rows[0]["running"] = "false"
    if case == "duplicate-session":
        rows.append(rows[0])
    if case == "missing-catalog":
        rows[0]["projections"]["values"] = {}
    if case == "active-child":
        rows[1]["running"] = True
    if case == "orphan":
        rows[0]["projections"]["values"]["subagentCatalog"] = []
    if case == "duplicate-child":
        rows[0]["projections"]["values"]["subagentCatalog"] *= 2
    if case == "wrong-origin":
        rows[1]["origin"] = "user"
    if case == "wrong-parent":
        rows[1]["parentSessionId"] = "other"
    calls = []

    class _FakeCatalogClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return None

        async def rpc(self, method, payload):
            calls.append(method)
            if method == "session.list":
                return {} if case == "missing-list" else {"items": rows}
            if method == "subagent.list":
                parent = next(r for r in rows if r["sessionId"] == payload["parentSessionId"])
                catalog = parent.get("projections", {}).get("values", {}).get("subagentCatalog")
                if not isinstance(catalog, list):
                    return {}
                return {
                    "entries": [
                        {"kind": "child", "activity": "inactive", **entry} for entry in catalog
                    ]
                }
            raise AssertionError(f"unexpected rpc: {method}")

    monkeypatch.setattr(client_module, "ExternalHarnessRuntimeClient", _FakeCatalogClient)
    manager = SimpleNamespace(runtime_port=3081, _runtime_auth_path=lambda: Path("/unused"))
    with pytest.raises((upgrade.UpdateBlocked, WorkflowError, ValueError, OSError, RuntimeFailure)):
        asyncio.run(upgrade._weekly_native_catalog_idle(manager))
    assert calls


@pytest.mark.parametrize(
    "command",
    ["apply", "apply-assets-v9", "apply-market-preview", "apply-market-breadth", "recover"],
)
@pytest.mark.parametrize("flag", ["--end-weekly-waiting", "--weekly-monitoring-action"])
def test_weekly_flags_rejected_for_old_modes_before_operate(tmp_path, monkeypatch, command, flag):
    (tmp_path / "logs").mkdir()
    monkeypatch.setattr(upgrade, "operate", lambda *_args, **_kwargs: pytest.fail("operate called"))
    args = [command, "--home", str(tmp_path), flag]
    if flag.endswith("action"):
        args.append(str(tmp_path / "sealed.json"))
    assert upgrade.main(args) == 1


@pytest.mark.parametrize("historical", [False, True])
def test_weekly_native_inactive_catalog_real_client_positive(monkeypatch, historical):
    import asyncio

    import app.research_web.client as client_module

    rows = [
        {
            "sessionId": "parent",
            "running": False,
            "projections": {
                "values": {
                    "subagentCatalog": [
                        {"id": "child", "mode": "unknown" if historical else "continuable"}
                    ]
                }
            },
        },
        {"sessionId": "child", "running": False, "origin": "subagent", "parentSessionId": "parent"},
    ]
    calls = []
    clients = []

    class _FakeCatalogClient:
        def __init__(self):
            self.closed = False
            clients.append(self)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            self.closed = True

        async def rpc(self, method, payload):
            calls.append(method)
            if method == "session.list":
                return {"items": rows}
            if method == "subagent.list":
                parent = next(r for r in rows if r["sessionId"] == payload["parentSessionId"])
                catalog = parent.get("projections", {}).get("values", {}).get("subagentCatalog", [])
                return {
                    "entries": [
                        {"kind": "child", "activity": "inactive", **entry} for entry in catalog
                    ]
                }
            raise AssertionError(f"unexpected rpc: {method}")

    monkeypatch.setattr(client_module, "ExternalHarnessRuntimeClient", _FakeCatalogClient)
    manager = SimpleNamespace(runtime_port=3081, _runtime_auth_path=lambda: Path("/unused"))
    asyncio.run(upgrade._weekly_native_catalog_idle(manager))
    assert len(calls) == 2
    assert clients[0].closed


def test_weekly_native_unknown_before_intent_is_zero_change(weekly_bridge, monkeypatch):
    f = weekly_bridge
    before = f.index.read_bytes()
    monkeypatch.setattr(
        upgrade,
        "_weekly_native_idle",
        lambda *_: (_ for _ in ()).throw(upgrade.UpdateBlocked("weekly_monitoring_native_unknown")),
    )
    with pytest.raises(upgrade.UpdateBlocked, match="native_unknown"):
        bridge(f)
    assert f.index.read_bytes() == before
    assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()


def test_weekly_missing_receipt_reentry_only_supplements_and_recover_never_apply(
    weekly_bridge, monkeypatch
):
    from app.research_web.report_workflows.catalog import ReportWorkflowService

    f = weekly_bridge
    publish = upgrade._weekly_publish

    def stop_receipt(path, value):
        if "receipt" in path.name:
            raise OSError("publication interrupted")
        return publish(path, value)

    monkeypatch.setattr(upgrade, "_weekly_publish", stop_receipt)
    with pytest.raises(upgrade.UpdateBlocked, match="action_committed_receipt_pending"):
        bridge(f)
    before = f.index.read_bytes()
    original = ReportWorkflowService.end_legacy_monitoring

    def read_only(self, *args, **kwargs):
        assert kwargs["apply"] is False
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ReportWorkflowService, "end_legacy_monitoring", read_only)
    with pytest.raises(upgrade.UpdateBlocked, match="receipt_missing"):
        bridge(f, recovering=True)
    monkeypatch.setattr(upgrade, "_weekly_publish", publish)
    bridge(f)
    assert f.index.read_bytes() == before


@pytest.mark.parametrize(
    "boundary", ["replace-before", "replace-after", "file-fsync", "directory-fsync"]
)
def test_weekly_record_atomic_faults_do_not_overwrite(weekly_bridge, monkeypatch, boundary):
    import os

    f = weekly_bridge
    path = f.home / "server/run/test-decision.json"
    replace = os.replace

    def fail_replace(src, dst):
        if boundary == "replace-before":
            raise OSError("replace failed")
        replace(src, dst)
        if boundary == "replace-after":
            raise OSError("replace returned unknown")

    def fail_sync(*_):
        raise OSError("sync failed")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        if boundary == "file-fsync":
            patch.setattr(os, "fsync", fail_sync)
        if boundary == "directory-fsync":
            patch.setattr(upgrade.c, "sync_directory", fail_sync)
        with pytest.raises(OSError):
            upgrade._weekly_publish(path, {"decision": "fixed"})
    upgrade._weekly_publish(path, {"decision": "fixed"})
    assert upgrade._weekly_private_json(path) == {"decision": "fixed"}
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade._weekly_publish(path, {"decision": "changed"})


@pytest.mark.parametrize("real_operations", [upgrade.ETF_WEEKLY_ADMISSION_MODE], indirect=True)
@pytest.mark.parametrize("other_busy", [False, True])
def test_weekly_bridge_then_original_operations_idle(
    real_operations, weekly_bridge, monkeypatch, other_busy
):
    import shutil

    home, state, system, make, _uid = real_operations
    f = weekly_bridge
    shutil.copytree(f.root, home / "research-web", dirs_exist_ok=True)
    f.home, f.root, f.index, f.state = (
        home,
        home / "research-web",
        home / "research-web/report-workflows/catalog.json",
        state,
    )
    calls = []

    def get(url):
        calls.append(url)
        if "/api/research/report-runs/" in url:
            system["active"] = other_busy
            return json.loads(f.index.read_text())["runs"][f.rid]
        if url.endswith("/market"):
            return {"inflight": []}
        return {"enabled": True, "revision": system["primary"], "active": system["active"]}

    monkeypatch.setattr(upgrade, "request_json", get)
    system["active"] = True
    assert make(None).idle() is False
    bridge(f)
    assert make(None).idle() is (not other_busy)
    result = upgrade.execute(make(None), state) if other_busy else None
    if other_busy:
        assert result == {"status": "deferred"}
    assert system["events"] == []
    assert json.loads(f.index.read_text())["runs"][f.rid]["status"] == "cancelled"
    assert any("/api/research/report-runs/" in url for url in calls)
    if not other_busy:
        assert any(url.endswith("/market") for url in calls)
        assert any(url.endswith("/resident") for url in calls)


def test_weekly_recovery_after_action_requires_no_native_or_host(weekly_bridge, monkeypatch):
    f = weekly_bridge
    bridge(f)
    monkeypatch.setattr(
        upgrade, "_weekly_native_idle", lambda *_: pytest.fail("Native during recovery")
    )
    monkeypatch.setattr(
        upgrade, "request_json", lambda *_: pytest.fail("Host GET during stopped recovery")
    )
    bridge(f, recovering=True)


def test_weekly_record_oversize_rejected_before_file_creation(weekly_bridge):
    path = weekly_bridge.home / "server/run/oversize.json"
    with pytest.raises(upgrade.UpdateBlocked, match="record_oversize"):
        upgrade._weekly_publish(path, {"data": "x" * (256 * 1024)})
    assert not path.exists()


@pytest.mark.parametrize(
    "command,mode",
    [
        ("apply-etf-weekly-admission", "reviewed-etf-weekly-admission-v1"),
        ("apply-etf-weekly-admission-v2", "reviewed-etf-weekly-admission-v2"),
    ],
)
def test_weekly_explicit_cli_passes_only_the_sealed_action(tmp_path, monkeypatch, command, mode):
    (tmp_path / "logs").mkdir()
    calls = []
    monkeypatch.setattr(
        upgrade, "operate", lambda *args, **kwargs: calls.append(kwargs) or {"status": "deployed"}
    )
    action = tmp_path / "private.json"
    assert (
        upgrade.main(
            [
                command,
                "--home",
                str(tmp_path),
                "--end-weekly-waiting",
                "--weekly-monitoring-action",
                str(action),
            ]
        )
        == 0
    )
    assert calls == [
        {
            "recovering": False,
            "mode": mode,
            "end_weekly_waiting": True,
            "weekly_monitoring_action": action,
        }
    ]


@pytest.mark.parametrize("case", ["valid", "pending", "receipt-changed", "intent-changed"])
def test_weekly_recover_without_upgrade_journal_validates_independent_decision(
    weekly_bridge, monkeypatch, case
):
    f = weekly_bridge
    bridge(f)
    receipt = f.home / "server/run/weekly-monitoring-receipt.json"
    intent = f.home / "server/run/weekly-monitoring-intent.json"
    if case == "pending":
        receipt.unlink()
    if case in {"receipt-changed", "intent-changed"}:
        path = receipt if case == "receipt-changed" else intent
        value = json.loads(path.read_text())
        value["operation_id"] = "changed"
        path.write_text(json.dumps(value))
    resident = f.home / "resident"
    resident.mkdir(mode=0o700)
    config = {
        "artifact": str(resident / "controller.pyz"),
        "artifact_sha256": upgrade.CONTROLLER_SHA256,
    }
    monkeypatch.setattr(upgrade.sys, "platform", "darwin")
    monkeypatch.setattr(upgrade.c, "configured", lambda *_: (resident, config))
    monkeypatch.setattr(upgrade.c, "environment", lambda *_: None)
    monkeypatch.setattr(upgrade, "_weekly_native_idle", lambda *_: pytest.fail("Native recovery"))
    monkeypatch.setattr(upgrade, "request_json", lambda *_: pytest.fail("Host recovery"))
    if case == "valid":
        assert upgrade.operate(f.home, recovering=True) == {
            "status": "not_required",
            "weekly_monitoring": "verified",
        }
    else:
        with pytest.raises(upgrade.UpdateBlocked):
            upgrade.operate(f.home, recovering=True)


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "receipt-only",
        "intent-only",
        "intent-symlink",
        "receipt-symlink",
        "intent-broken",
        "receipt-broken",
    ],
)
def test_weekly_no_upgrade_journal_rejects_asymmetric_or_linked_records_before_bridge(
    weekly_bridge, monkeypatch, case
):
    f = weekly_bridge
    bridge(f)
    intent = f.home / "server/run/weekly-monitoring-intent.json"
    receipt = f.home / "server/run/weekly-monitoring-receipt.json"
    if case in {"absent", "receipt-only"}:
        intent.unlink()
    if case in {"absent", "intent-only"}:
        receipt.unlink()
    if case.endswith(("-symlink", "-broken")):
        path = intent if case.startswith("intent") else receipt
        target = path.with_suffix(".saved")
        path.rename(target)
        if case.endswith("-broken"):
            target.unlink()
        path.symlink_to(target)
    resident = f.home / "resident"
    resident.mkdir(mode=0o700)
    config = {
        "artifact": str(resident / "controller.pyz"),
        "artifact_sha256": upgrade.CONTROLLER_SHA256,
    }
    monkeypatch.setattr(upgrade.sys, "platform", "darwin")
    monkeypatch.setattr(upgrade.c, "configured", lambda *_: (resident, config))
    monkeypatch.setattr(upgrade.c, "environment", lambda *_: None)
    monkeypatch.setattr(
        upgrade,
        "weekly_monitoring_bridge",
        lambda *_args, **_kwargs: pytest.fail("bridge must not start"),
    )
    monkeypatch.setattr(upgrade, "_weekly_native_idle", lambda *_: pytest.fail("Native recovery"))
    monkeypatch.setattr(upgrade, "request_json", lambda *_: pytest.fail("Host recovery"))
    if case == "absent":
        assert upgrade.operate(f.home, recovering=True) == {"status": "not_required"}
    else:
        code = (
            "weekly_monitoring_record_unsafe"
            if case.endswith(("-symlink", "-broken"))
            else (
                "weekly_monitoring_intent_missing"
                if case == "receipt-only"
                else "weekly_monitoring_action_receipt_pending"
            )
        )
        with pytest.raises(upgrade.UpdateBlocked, match=code):
            upgrade.operate(f.home, recovering=True)


@pytest.mark.parametrize(
    "case",
    [
        "receipt-broken-no-intent",
        "receipt-symlink-no-intent",
        "receipt-only",
        "receipt-broken-with-intent",
        "receipt-corrupt-with-intent",
        "intent-broken",
        "intent-symlink",
    ],
)
def test_weekly_apply_rejects_unsafe_or_uncommitted_receipt_before_any_cas(
    weekly_bridge, monkeypatch, case
):
    f = weekly_bridge
    intent = f.home / "server/run/weekly-monitoring-intent.json"
    receipt = f.home / "server/run/weekly-monitoring-receipt.json"
    if case.endswith("with-intent"):
        count = []

        def stop_after_intent(*_):
            count.append(True)
            if len(count) == 2:
                raise OSError("stop before CAS")

        monkeypatch.setattr(upgrade, "_weekly_native_idle", stop_after_intent)
        with pytest.raises(OSError):
            bridge(f)
        assert intent.exists()
    if case.startswith("receipt"):
        if "broken" in case:
            receipt.symlink_to(receipt.with_suffix(".missing"))
        elif "symlink" in case:
            target = receipt.with_suffix(".target")
            target.write_text("{}")
            target.chmod(0o600)
            receipt.symlink_to(target)
        else:
            receipt.write_text("{}")
            receipt.chmod(0o600)
    else:
        target = intent.with_suffix(".target")
        if case.endswith("symlink"):
            target.write_text("{}")
            target.chmod(0o600)
        intent.symlink_to(target)
    before = f.index.read_bytes()
    intent_before = intent.read_bytes() if intent.exists() and not intent.is_symlink() else None
    monkeypatch.setattr(
        upgrade, "_weekly_native_idle", lambda *_: pytest.fail("Native must not start")
    )
    with pytest.raises(upgrade.UpdateBlocked):
        bridge(f)
    assert f.index.read_bytes() == before
    if intent_before is not None:
        assert intent.read_bytes() == intent_before
    elif case.startswith("receipt"):
        assert not intent.exists() and not intent.is_symlink()


@pytest.mark.parametrize(
    "changed",
    [
        None,
        "app/research_web/datahub/providers_akshare.py",
        "app/research_web/datahub/providers_reference_evidence.py",
        "app/research_web/datahub/research_snapshot_store.py",
        ".github/workflows/research-web-checks.yml",
        ".agents/project-constraints.json",
        "tests/research_web/test_ak_native_binding.py",
        "tests/research_web/test_datahub_akshare_semantics.py",
        "tests/research_web/test_datahub_financial_time_contract.py",
        "tests/research_web/test_reference_evidence.py",
        "tests/research_web/test_research_snapshot_store.py",
        "tests/research_web/test_report_weekly_historical_acceptance.py",
        "app/research_web/ui/asset-chart.mjs",
        "app/research_web/ui/asset-format.mjs",
        "app/research_web/ui/asset-workspace.mjs",
        "README.md",
        "tests/javascript/research_web_asset_chart.test.mjs",
        "tests/javascript/research_web_asset_format.test.mjs",
        "tests/javascript/research_web_asset_wind_strip.test.mjs",
        "tests/javascript/research_web_asset_workspace.test.mjs",
        "tests/javascript/research_web_workbench.test.mjs",
        "research_workbench_entrypoint/iteration_resources.py",
        "scripts/git_safety.mjs",
        "tests/javascript/git_safety.test.mjs",
        "tests/research_web/test_iteration_revalidation.py",
    ],
)
@pytest.mark.parametrize("mutation", ["content", "mode", "deleted"])
@pytest.mark.parametrize(
    "profile", ["reviewed-etf-weekly-admission-v1", "reviewed-etf-weekly-admission-v2"]
)
def test_weekly_p8_freezes_full_upstream_product_and_ci_without_new_exemptions(
    tmp_path, monkeypatch, changed, mutation, profile
):
    prefix = "ETF_WEEKLY_ADMISSION_V2" if profile.endswith("v2") else "ETF_WEEKLY_ADMISSION"

    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(tmp_path), *args], text=True
        ).strip()

    git("init", "-b", "master")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    upstream = [
        "app/research_web/datahub/providers_akshare.py",
        "app/research_web/datahub/providers_reference_evidence.py",
        "app/research_web/datahub/research_snapshot_store.py",
        ".github/workflows/research-web-checks.yml",
        ".agents/project-constraints.json",
        "tests/research_web/test_ak_native_binding.py",
        "tests/research_web/test_datahub_akshare_semantics.py",
        "tests/research_web/test_datahub_financial_time_contract.py",
        "tests/research_web/test_reference_evidence.py",
        "tests/research_web/test_research_snapshot_store.py",
        "tests/research_web/test_report_weekly_historical_acceptance.py",
        "app/research_web/ui/asset-chart.mjs",
        "app/research_web/ui/asset-format.mjs",
        "app/research_web/ui/asset-workspace.mjs",
        "README.md",
        "tests/javascript/research_web_asset_chart.test.mjs",
        "tests/javascript/research_web_asset_format.test.mjs",
        "tests/javascript/research_web_asset_wind_strip.test.mjs",
        "tests/javascript/research_web_asset_workspace.test.mjs",
        "tests/javascript/research_web_workbench.test.mjs",
        "research_workbench_entrypoint/iteration_resources.py",
        "scripts/git_safety.mjs",
        "tests/javascript/git_safety.test.mjs",
        "tests/research_web/test_iteration_revalidation.py",
    ]
    for name in [upgrade.MODULE, upgrade.TEST, upgrade.ASSET_EVIDENCE, *upstream]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("reviewed evidence" if name == upgrade.ASSET_EVIDENCE else "previous")
    git("add", ".")
    git("commit", "-m", "registered previous")
    previous = git("rev-parse", "HEAD")
    for name in upstream:
        (tmp_path / name).write_text("merged upstream product and checks")
    git("add", ".")
    git("commit", "-m", "full product ancestor including upstream")
    payload = git("rev-parse", "HEAD")
    monkeypatch.setattr(upgrade, prefix + "_PREVIOUS", previous)
    monkeypatch.setattr(upgrade, prefix + "_PAYLOAD", payload)
    monkeypatch.setattr(
        upgrade,
        prefix + "_EVIDENCE_SHA256",
        hashlib.sha256(b"reviewed evidence").hexdigest(),
    )
    (tmp_path / upgrade.MODULE).write_text("fixed successor operator")
    (tmp_path / upgrade.TEST).write_text("operator tests only")
    docs = tmp_path / "docs/successor.md"
    docs.parent.mkdir()
    docs.write_text("reviewable contract")
    if changed:
        path = tmp_path / changed
        if mutation == "content":
            path.write_text("unexpected product mutation")
        elif mutation == "mode":
            path.chmod(0o755)
        else:
            path.unlink()
    git("add", ".")
    git("commit", "-m", "successor candidate")
    target = git("rev-parse", "HEAD")
    if changed:
        with pytest.raises(upgrade.UpdateBlocked):
            upgrade.review(tmp_path, target, profile)
    else:
        reviewed = upgrade.review(tmp_path, target, profile)
        assert set(upstream) <= set(reviewed)
        assert all(reviewed[name] == git("rev-parse", f"{payload}:{name}") for name in upstream)


@pytest.mark.parametrize(
    "case",
    [
        "both",
        "index",
        "atlas",
        "third-content",
        "third-mode",
        "index-mode",
        "atlas-mode",
        "index-symlink",
        "atlas-deleted",
    ],
)
@pytest.mark.parametrize(
    "profile", ["reviewed-etf-weekly-admission-v1", "reviewed-etf-weekly-admission-v2"]
)
def test_weekly_generated_doc_exceptions_are_two_exact_safe_files(
    tmp_path, monkeypatch, case, profile
):
    prefix = "ETF_WEEKLY_ADMISSION_V2" if profile.endswith("v2") else "ETF_WEEKLY_ADMISSION"

    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(tmp_path), *args], text=True
        ).strip()

    git("init", "-b", "master")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "core.filemode", "true")
    index = "outputs/research-web-architecture/index.html"
    atlas = "outputs/research-web-architecture/api-atlas.html"
    third = "outputs/research-web-architecture/brand.svg"
    product = "app/research_web/product.py"
    for name in [
        upgrade.MODULE,
        upgrade.TEST,
        upgrade.ASSET_EVIDENCE,
        product,
        index,
        atlas,
        third,
    ]:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("reviewed evidence" if name == upgrade.ASSET_EVIDENCE else "previous")
    git("add", ".")
    git("commit", "-m", "registered previous")
    previous = git("rev-parse", "HEAD")
    (tmp_path / product).write_text("full frozen product")
    git("add", ".")
    git("commit", "-m", "frozen product ancestor")
    payload = git("rev-parse", "HEAD")
    monkeypatch.setattr(upgrade, prefix + "_PREVIOUS", previous)
    monkeypatch.setattr(upgrade, prefix + "_PAYLOAD", payload)
    monkeypatch.setattr(
        upgrade,
        prefix + "_EVIDENCE_SHA256",
        hashlib.sha256(b"reviewed evidence").hexdigest(),
    )
    (tmp_path / upgrade.MODULE).write_text("reviewed successor")
    (tmp_path / upgrade.TEST).write_text("reviewed operator regression")
    for name in [index] if case == "index" else [atlas] if case == "atlas" else [index, atlas]:
        (tmp_path / name).write_text("generated reading revision")
    if case == "third-content":
        (tmp_path / third).write_text("unexpected output bytes")
    if case == "third-mode":
        (tmp_path / third).chmod(0o755)
    if case == "index-mode":
        (tmp_path / index).chmod(0o755)
    if case == "atlas-mode":
        (tmp_path / atlas).chmod(0o755)
    if case == "index-symlink":
        (tmp_path / index).unlink()
        (tmp_path / index).symlink_to("api-atlas.html")
    if case == "atlas-deleted":
        (tmp_path / atlas).unlink()
    git("add", ".")
    git("commit", "-m", "regenerate two exact docs")
    target = git("rev-parse", "HEAD")
    if case in {"both", "index", "atlas"}:
        result = upgrade.review(tmp_path, target, profile)
        assert product in result and git("rev-parse", f"{payload}:{product}") == result[product]
        assert all(
            name in result
            for name in (
                [index] if case == "index" else [atlas] if case == "atlas" else [index, atlas]
            )
        )
    else:
        with pytest.raises(upgrade.UpdateBlocked):
            upgrade.review(tmp_path, target, profile)


@pytest.fixture
def weekly_primary_protocol(weekly_bridge, monkeypatch):
    """Real LegacyBinding and gateway verifier; isolate only Git/Native/HTTP transport."""
    from app.research_web import service_manager
    from app.research_web.multiuser import resident_binding

    f = weekly_bridge
    project = f.home / "primary"
    project.mkdir(mode=0o700)
    (f.home / "server/users").mkdir(mode=0o700)
    revision = upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS
    config = {"project": str(project), "node": "/node", "web_port": 8088, "runtime_port": 3081}
    upgrade.c.atomic(f.home / "resident/config.json", config)
    upgrade.c.atomic(
        f.home / "install/manifest.json", {"status": "installed", "code_commit": revision}
    )
    upgrade.c.atomic(
        f.home / "server/resident.json", {"binding": {"primary_user_id": f.row["owner_id"]}}
    )
    upgrade.c.atomic(f.root / "index.json", {"automation_runs": {}})
    events = []
    control = {"native": [], "other_active": False, "active_override": "catalog", "owned": True}

    def get(port, path):
        assert port == 8088
        events.append(path)
        if path.endswith("/runtime"):
            return {
                "connected": True,
                "owned_runtime": control["owned"],
                "health_check_passed": True,
            }
        row = json.loads(f.index.read_text())["runs"][f.rid]
        active = row["status"] == "needs_attention" or control["other_active"]
        if control["active_override"] != "catalog":
            active = control["active_override"]
        return {"enabled": True, "revision": revision, "active": active}

    class Manager:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

        def status(self):
            return {
                "services": {
                    role: {"ready": True, "running": True, "healthy": True}
                    for role in ("web", "runtime")
                }
            }

        def _service_probes(self):
            return [SimpleNamespace(role="runtime")]

        def _active_research_read_only(self, probe):
            events.append("native")
            return control["native"]

    monkeypatch.setattr(service_manager, "WebServiceManager", Manager)
    monkeypatch.setattr(resident_binding, "get_json", get)
    monkeypatch.setattr(resident_binding.subprocess, "check_output", lambda *_a, **_k: revision)
    monkeypatch.setattr(upgrade.g, "configured", lambda _home: (f.home / "resident", config))
    monkeypatch.setattr(upgrade.g, "clean", lambda *_: None)
    f.state.update(primary_project=str(project), target="b" * 40, config=config)
    monkeypatch.setattr(upgrade.g, "no_private_processes", lambda *_: None)
    monkeypatch.setattr(
        upgrade,
        "request_json",
        lambda url: (
            json.loads(f.index.read_text())["runs"][f.rid]
            if "/report-runs/" in url
            else (
                {"inflight": []} if url.endswith("/market") else get(8088, "/api/research/resident")
            )
        ),
    )
    return f, control, events, Manager(**config)


def test_weekly_primary_v2_real_verifier_order(weekly_primary_protocol):
    f, _control, _events, manager = weekly_primary_protocol
    # Actual v1 chain is RED: aggregate legacy waiting blocks before any bridge.
    before = f.index.read_bytes()
    with pytest.raises(MaintenanceBusy, match="research_active_or_unknown"):
        upgrade.verify_primary(
            f.home, upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS, upgrade.ETF_WEEKLY_ADMISSION_MODE
        )
    assert f.index.read_bytes() == before
    assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()
    upgrade.weekly_primary_identity_precheck(f.home, upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS)
    bridge(f)
    upgrade.verify_primary(
        f.home, upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS, "reviewed-etf-weekly-admission-v2"
    )
    ops = upgrade.Operations(f.home, f.state, manager, None, None)
    assert ops.idle() is True
    assert json.loads(f.index.read_text())["runs"][f.rid]["research_submission_state"] == "unknown"


@pytest.mark.parametrize(
    "case",
    ["active_missing", "active_string", "native_active", "native_unknown", "owned", "automation"],
)
def test_weekly_primary_v2_identity_rejects_before_bridge(weekly_primary_protocol, case):
    f, control, _events, _manager = weekly_primary_protocol
    if case == "active_missing":
        control["active_override"] = None
    elif case == "active_string":
        control["active_override"] = "false"
    elif case == "native_active":
        control["native"] = ["busy"]
    elif case == "native_unknown":
        control["native"] = None
    elif case == "owned":
        control["owned"] = False
    else:
        upgrade.c.atomic(
            f.root / "index.json", {"automation_runs": {"x": {"research_status": "running"}}}
        )
    before = f.index.read_bytes()
    from app.research_web.multiuser.runtime import RuntimeErrorSafe

    with pytest.raises((MaintenanceBusy, RuntimeErrorSafe)):
        upgrade.weekly_primary_identity_precheck(f.home, upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS)
    assert f.index.read_bytes() == before
    assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()


@pytest.fixture
def weekly_operate_protocol(weekly_primary_protocol, monkeypatch):
    """Exercise actual operate order through first idle; no stop/start execution."""
    import zipfile

    from app.research_web.multiuser import resident_binding

    f, control, events, _manager = weekly_primary_protocol
    root = f.home / "resident"
    primary = Path(f.state["primary_project"])
    target = "b" * 40
    config = {
        **f.state["config"],
        "artifact": str(root / "controller.pyz"),
        "artifact_sha256": upgrade.CONTROLLER_SHA256,
        "private_origin": "https://fixture.tail.ts.net",
        "source_common": str(f.home / "common"),
        "repository": "fixture/repo",
        "gh": "/gh",
    }
    upgrade.c.atomic(root / "config.json", config)
    upgrade.c.atomic(root / "accepted.json", {"target": upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS})
    upgrade.c.atomic(root / "candidate.json", {})
    gateway = {
        "project": str(primary),
        "revision": upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS,
        "binding": {"primary_user_id": f.row["owner_id"]},
    }
    upgrade.c.atomic(f.home / "server/resident.json", gateway)
    with zipfile.ZipFile(root / "controller.pyz", "w") as archive:
        archive.writestr("resident/controller.py", b"reviewed-fixture")
    monkeypatch.setattr(
        upgrade, "CONTROLLER_MODULE_SHA256", hashlib.sha256(b"reviewed-fixture").hexdigest()
    )
    monkeypatch.setattr(upgrade.c, "digest", lambda _path: upgrade.CONTROLLER_SHA256)
    monkeypatch.setattr(upgrade.c, "configured", lambda *_: (root, config))
    monkeypatch.setattr(upgrade.c, "environment", lambda *_: None)
    monkeypatch.setattr(upgrade.sys, "platform", "darwin")
    monkeypatch.setattr(upgrade.sys, "prefix", str(primary / ".venv"))
    monkeypatch.setattr(upgrade, "validate_executor", lambda *_: events.append("executor"))
    monkeypatch.setattr(upgrade, "review", lambda *_: events.append("source") or {})
    monkeypatch.setattr(upgrade, "verify_serve", lambda *_: None)
    monkeypatch.setattr(upgrade, "verify_retention", lambda *_: None)
    monkeypatch.setattr(upgrade, "verify_supervisor", lambda *_: "fixture")
    monkeypatch.setattr(upgrade, "repository_identity", lambda *_: {})
    monkeypatch.setattr(upgrade, "install_recovery", lambda *_: {})
    monkeypatch.setattr(upgrade, "validate_state", lambda *_a, **_k: events.append("recovery"))
    monkeypatch.setattr(upgrade, "model_metadata", lambda *_: {})
    monkeypatch.setattr(upgrade.c, "clean", lambda *_: None)
    monkeypatch.setattr(upgrade.c, "build_wheel", lambda *_: {})

    def git(project, *args):
        if args[:2] == ("rev-parse", "HEAD"):
            return target
        if args[0] == "rev-parse":
            return config["source_common"]
        return ""

    monkeypatch.setattr(upgrade.c, "git", git)

    class Evidence:
        def __init__(self, *_):
            pass

        def latest(self):
            return target

        def qualify(self, sha):
            events.append("ci")
            return {"qualified": True}

    monkeypatch.setattr(upgrade, "GitHubEvidence", Evidence)
    monkeypatch.setattr(upgrade.Path, "home", classmethod(lambda cls: f.home))
    plist = f.home / "Library/LaunchAgents" / (upgrade.g.LABEL + ".plist")
    plist.parent.mkdir(parents=True)
    argv = [
        str(primary / ".venv/bin/python"),
        "-m",
        "app.research_web.multiuser.resident",
        "--root",
        str(f.home / "server"),
    ]
    plist.write_bytes(
        plistlib.dumps(
            {"ProgramArguments": argv, "WorkingDirectory": str(primary), "Label": upgrade.g.LABEL}
        )
    )
    monkeypatch.setattr(upgrade.g, "job_pid", lambda: 123)
    monkeypatch.setattr(upgrade.g, "process", lambda _: "a b c d e " + " ".join(argv))
    monkeypatch.setattr(upgrade.g, "listener_pids", lambda: {123})
    monkeypatch.setattr(upgrade.g, "native_image", lambda _: Path("/fixture"))
    monkeypatch.setattr(upgrade.g, "verify_signal_contract", lambda: None)
    monkeypatch.setattr(upgrade.g, "no_children", lambda _: None)
    # Keep real LegacyBinding.verify and g.verify_primary entirely intact.
    real_get = resident_binding.get_json

    def get(port, path):
        result = real_get(port, path)
        if path.endswith("/resident"):
            events.append("host-waiting" if result["active"] else "host-idle")
        return result

    monkeypatch.setattr(resident_binding, "get_json", get)

    def stop_at_fence(self, state):
        events.append("fence-would-start")
        raise SystemExit("observed-idle-no-service-effects")

    monkeypatch.setattr(upgrade.Operations, "prepare_fence", stop_at_fence)
    return f, control, events


@pytest.mark.parametrize(
    "mode", ["reviewed-etf-weekly-admission-v1", "reviewed-etf-weekly-admission-v2"]
)
@pytest.mark.parametrize("other_active", [False, True])
def test_weekly_primary_v2_actual_operate_order(weekly_operate_protocol, mode, other_active):
    f, control, events = weekly_operate_protocol
    control["other_active"] = other_active
    before = f.index.read_bytes()
    kwargs = {"mode": mode, "end_weekly_waiting": True, "weekly_monitoring_action": f.path}
    if mode.endswith("v1") or other_active:
        with pytest.raises(MaintenanceBusy):
            upgrade.operate(f.home, f.home / "source", **kwargs)
    else:
        with pytest.raises(SystemExit, match="observed-idle-no-service-effects"):
            upgrade.operate(f.home, f.home / "source", **kwargs)
    if mode.endswith("v1"):
        assert f.index.read_bytes() == before
        assert "recovery" not in events
        assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()
    else:
        assert json.loads(f.index.read_text())["runs"][f.rid]["status"] == "cancelled"
        assert "recovery" in events
        if not other_active:
            assert (
                events.index("host-waiting")
                < events.index("recovery")
                < events.index("host-idle")
                < events.index("fence-would-start")
            )
    assert ("fence-would-start" in events) is (mode.endswith("v2") and not other_active)
    assert not (f.home / "resident/transaction.json").exists()
    assert not (f.home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize(
    "case",
    [
        "owner",
        "version",
        "project_symlink",
        "git_revision",
        "runtime_owner",
        "service",
        "config_port",
    ],
)
def test_weekly_primary_v2_identity_matches_real_gateway_negative(
    weekly_primary_protocol, monkeypatch, case
):
    from app.research_web import service_manager
    from app.research_web.multiuser import resident_binding
    from app.research_web.multiuser.runtime import RuntimeErrorSafe

    f, control, _events, _manager = weekly_primary_protocol
    if case == "owner":
        upgrade.c.atomic(
            f.home / "server/resident.json", {"binding": {"primary_user_id": "invalid"}}
        )
    elif case == "version":
        upgrade.c.atomic(f.home / "install/manifest.json", {"status": "failed", "code_commit": "x"})
    elif case == "project_symlink":
        project = Path(f.state["primary_project"])
        project.rename(project.with_name("moved"))
        project.symlink_to(project.with_name("moved"), target_is_directory=True)
    elif case == "git_revision":
        monkeypatch.setattr(resident_binding.subprocess, "check_output", lambda *_a, **_k: "x" * 40)
    elif case == "runtime_owner":
        control["owned"] = False
    elif case == "service":
        monkeypatch.setattr(
            service_manager.WebServiceManager,
            "status",
            lambda _: {
                "services": {"web": {"running": False}, "runtime": {"running": True, "ready": True}}
            },
        )
    else:
        config_path = f.home / "resident/config.json"
        value = json.loads(config_path.read_text())
        value["runtime_port"] = 0
        upgrade.c.atomic(config_path, value)
        # Strict expected original service transport rejects the changed port.
        monkeypatch.setattr(
            service_manager.WebServiceManager,
            "status",
            lambda self: {
                "services": {
                    role: {"running": self.runtime_port == 3081, "ready": True}
                    for role in ("web", "runtime")
                }
            },
        )
    before = f.index.read_bytes()
    for check in (
        upgrade.weekly_primary_identity_precheck,
        lambda h, s: upgrade.verify_primary(h, s, upgrade.ETF_WEEKLY_ADMISSION_MODE),
    ):
        with pytest.raises(RuntimeErrorSafe, match="legacy_instance_unverified"):
            check(f.home, upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS)
    assert f.index.read_bytes() == before
    assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()


@pytest.mark.parametrize("command", ["apply-etf-weekly-admission", "apply-etf-weekly-admission-v2"])
@pytest.mark.parametrize(
    "flags", [[], ["--end-weekly-waiting"], ["--weekly-monitoring-action", "action.json"]]
)
def test_weekly_primary_v2_requires_paired_flags(tmp_path, monkeypatch, command, flags):
    monkeypatch.setattr(upgrade, "operate", lambda *_a, **_k: pytest.fail("operate reached"))
    assert upgrade.main([command, "--home", str(tmp_path), *flags]) == 1


def test_weekly_primary_v2_profile_keeps_previous_immutable():
    assert upgrade.ETF_WEEKLY_ADMISSION_V2_MODE == "reviewed-etf-weekly-admission-v2"
    assert (
        upgrade.previous_for(upgrade.ETF_WEEKLY_ADMISSION_V2_MODE)
        == "36fd990ceed88d2fc595443926105c4b2601fbf6"
    )
    assert upgrade.ETF_WEEKLY_ADMISSION_V2_PAYLOAD == "d0e83e438e42e74f606bbd6645ad326db6c5b8a2"
    assert upgrade.ETF_WEEKLY_ADMISSION_PAYLOAD == "bacb423cea203ba0469b5c7f21bfd581408b03ef"
    assert upgrade.ETF_WEEKLY_ADMISSION_V2_WEB_LOCK_SHA256 == upgrade.ASSET_V9_WEB_LOCK_SHA256
    assert upgrade.ETF_WEEKLY_ADMISSION_V2_EVIDENCE_SHA256 == upgrade.ASSET_V9_EVIDENCE_SHA256


@pytest.mark.parametrize("value", [None, False, 0, "", {}, (), "idle", ["active"]])
@pytest.mark.parametrize("boundary", ["before", "after"])
def test_weekly_primary_v2_native_unknown_at_each_boundary(
    weekly_operate_protocol, monkeypatch, value, boundary
):
    f, control, events = weekly_operate_protocol
    original_get = upgrade.request_json
    if boundary == "before":
        control["native"] = value
    else:

        def get(url):
            result = original_get(url)
            if "/report-runs/" in url:
                control["native"] = value
            return result

        monkeypatch.setattr(upgrade, "request_json", get)
    before = f.index.read_bytes()
    with pytest.raises(MaintenanceBusy, match="research_active_or_unknown"):
        upgrade.operate(
            f.home,
            f.home / "source",
            mode=upgrade.ETF_WEEKLY_ADMISSION_V2_MODE,
            end_weekly_waiting=True,
            weekly_monitoring_action=f.path,
        )
    assert "fence-would-start" not in events
    assert not (f.home / "resident/transaction.json").exists()
    assert not (f.home / "server/run/gateway-upgrade.json").exists()
    if boundary == "before":
        assert f.index.read_bytes() == before
        assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()
    else:
        assert json.loads(f.index.read_text())["runs"][f.rid]["status"] == "cancelled"
        assert (f.home / "server/run/weekly-monitoring-receipt.json").exists()


@pytest.mark.parametrize("value", [None, "false", 0, {}, [], True])
def test_weekly_primary_v2_host_changes_after_bridge_never_switches(
    weekly_operate_protocol, monkeypatch, value
):
    f, control, events = weekly_operate_protocol
    original_get = upgrade.request_json

    def get(url):
        result = original_get(url)
        if "/report-runs/" in url:
            control["active_override"] = value
        return result

    monkeypatch.setattr(upgrade, "request_json", get)
    with pytest.raises(MaintenanceBusy, match="research_active_or_unknown"):
        upgrade.operate(
            f.home,
            f.home / "source",
            mode=upgrade.ETF_WEEKLY_ADMISSION_V2_MODE,
            end_weekly_waiting=True,
            weekly_monitoring_action=f.path,
        )
    assert "fence-would-start" not in events
    assert json.loads(f.index.read_text())["runs"][f.rid]["research_submission_state"] == "unknown"
    assert (f.home / "server/run/weekly-monitoring-receipt.json").exists()
    assert not (f.home / "resident/transaction.json").exists()


@pytest.mark.parametrize("value", [None, "false", 0, {}, []])
def test_weekly_primary_v2_unknown_host_before_bridge_zero_write(weekly_operate_protocol, value):
    f, control, events = weekly_operate_protocol
    control["active_override"] = value
    before = f.index.read_bytes()
    with pytest.raises(MaintenanceBusy, match="research_active_or_unknown"):
        upgrade.operate(
            f.home,
            f.home / "source",
            mode=upgrade.ETF_WEEKLY_ADMISSION_V2_MODE,
            end_weekly_waiting=True,
            weekly_monitoring_action=f.path,
        )
    assert f.index.read_bytes() == before
    assert "recovery" not in events
    assert "fence-would-start" not in events
    for name in (
        "weekly-monitoring-intent.json",
        "weekly-monitoring-receipt.json",
        "gateway-upgrade.json",
    ):
        assert not (f.home / "server/run" / name).exists()
    assert not (f.home / "resident/transaction.json").exists()


@pytest.mark.parametrize("host_active", [True, None])
def test_market_breadth_actual_operate_keeps_real_primary_gate(
    weekly_operate_protocol, monkeypatch, host_active
):
    f, control, events = weekly_operate_protocol
    monkeypatch.setattr(upgrade, "MARKET_BREADTH_PREVIOUS", upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS)
    control["active_override"] = host_active
    before = f.index.read_bytes()
    with pytest.raises(MaintenanceBusy):
        upgrade.operate(f.home, f.home / "source", mode=upgrade.MARKET_BREADTH_MODE)
    assert f.index.read_bytes() == before
    assert "fence-would-start" not in events
    assert "recovery" not in events
    assert not (f.home / "resident/transaction.json").exists()
    assert not (f.home / "server/run/gateway-upgrade.json").exists()
    assert not (f.home / "server/run/weekly-monitoring-intent.json").exists()


def test_event_profile_freezes_authorized_product_and_current_resident():
    assert upgrade.EVENT_MODE == "reviewed-event-research-v1"
    assert upgrade.previous_for(upgrade.EVENT_MODE) == "db2ae9a48ceca365852072e622aa6627aa7d0b83"
    assert upgrade.EVENT_FEATURE == "a398a29429a1c0bdddd34ce50bc336fd6e20f2ee"
    assert upgrade.EVENT_BASE == "60416994f88eeead8a3891dbe9a7dfd617c566fc"
    assert upgrade.EVENT_MCP_BASE == "58ad352eeb925805ff00f46139a073fda15163d3"
    assert upgrade.EVENT_MAIN_BASE == "54610625d4f736cd807fdd50eaf2e1f22a557ae5"
    assert upgrade.EVENT_PAYLOAD == "32b21c4e892da4bf4b05518296ce72fe7d6b52bc"
    assert upgrade.EVENT_MODE in upgrade.ASSET_MODES
    assert upgrade.EVENT_MODE not in upgrade.TRIAL_MODES


def test_event_schedule_absence_proof_does_not_initialize_storage(tmp_path):
    primary = tmp_path / "research-web"
    private = tmp_path / "server/users/alice/research-web"
    for root in (primary, private):
        root.mkdir(parents=True)
        (root / "index.json").write_text("{}")
    before = sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*"))
    assert upgrade.event_schedules_disabled(tmp_path) == {
        "primary": None,
        "private": {"alice": None},
    }
    assert sorted(str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*")) == before


@pytest.mark.parametrize("scope", ["primary", "private"])
@pytest.mark.parametrize(
    "kind,payload,allowed",
    [
        ("source_schedule", {"enabled": False}, True),
        ("source_schedule", {"enabled": True}, False),
        ("source_schedule", {"enabled": None}, False),
        ("source_schedule", {"enabled": 0}, False),
        ("source_schedule", {}, False),
        ("source_schedule", {"enabled": False, "collection_claim": None}, False),
        ("source_schedule", {"enabled": False, "collection_claim": {"state": "claimed"}}, False),
        ("source_schedule", {"enabled": False, "collection_claim": {"state": "completed"}}, True),
        ("source_job", {"state": "completed"}, True),
        ("source_job", {"state": "fetching"}, False),
        ("source_job", {"state": "failed"}, False),
        ("source_job", {"state": "interrupted"}, False),
        ("source_job", {}, False),
        (
            "source_job",
            {
                "source": "initial_batch",
                "state": "partial",
                "start": "2026-01-01",
                "end": "2027-11-08",
                "items": [],
                "drain_receipt": {"format": "initial-import-drain-v1", "state": "partial"},
            },
            True,
        ),
        (
            "source_job",
            {
                "source": "bls_cpi",
                "state": "interrupted",
                "start": "2026-01-01",
                "end": "2027-11-08",
                "drain_receipt": {"format": "initial-import-drain-v1", "state": "interrupted"},
            },
            True,
        ),
        (
            "source_job",
            {
                "source": "initial_batch",
                "state": "running",
                "start": "2026-01-01",
                "end": "2027-11-08",
                "items": [],
                "drain_receipt": {"format": "initial-import-drain-v1", "state": "running"},
            },
            False,
        ),
        (
            "source_job",
            {
                "source": "gdelt",
                "state": "failed",
                "start": "2026-01-01",
                "end": "2027-11-08",
                "drain_receipt": {"format": "initial-import-drain-v1", "state": "failed"},
            },
            False,
        ),
    ],
)
def test_event_schedule_reads_latest_originals_read_only(tmp_path, scope, kind, payload, allowed):
    from app.research_web.event_timeline.storage import RecordStore

    primary = tmp_path / "research-web"
    private = tmp_path / "server/users/alice/research-web"
    for root in (primary, private):
        root.mkdir(parents=True, mode=0o700)
        (root / "index.json").write_text("{}")
    root = primary if scope == "primary" else private
    records = RecordStore(root)
    records.create(kind, payload, "fixture-record")
    before = {str(path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    if allowed:
        proof = upgrade.event_schedules_disabled(tmp_path)
        assert proof["primary" if scope == "primary" else "private"] is not None
    else:
        with pytest.raises(upgrade.UpdateBlocked):
            upgrade.event_schedules_disabled(tmp_path)
    assert {
        str(path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()
    } == before


@pytest.mark.parametrize("orphan", ["marker", "folder", "qualification", "wal", "shm", "journal"])
def test_event_schedule_orphans_and_sqlite_sidecars_are_unknown(tmp_path, orphan):
    from app.research_web.event_timeline.storage import RecordStore

    root = tmp_path / "research-web"
    root.mkdir(mode=0o700)
    (tmp_path / "server/users").mkdir(parents=True)
    records = RecordStore(root)
    if orphan == "marker":
        records.marker.write_text("unknown")
    elif orphan == "folder":
        records.folder.mkdir()
    elif orphan == "qualification":
        records.qualification_marker.write_text("unknown")
    else:
        records.create("source_schedule", {"enabled": False}, "fixture-record")
        records.path.with_name(records.path.name + "-" + orphan).write_bytes(b"unresolved")
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.event_schedules_disabled(tmp_path)


@pytest.mark.parametrize("native", [None, False, 0, {}, "", ["active"]])
@pytest.mark.parametrize(
    "mode",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
)
def test_event_actual_operate_rejects_unknown_native_before_prepare(
    mode, weekly_operate_protocol, monkeypatch, native
):
    f, control, events = weekly_operate_protocol
    if mode in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        gateway = upgrade.read_json(f.home / "server/resident.json")
        gateway["mcp_readonly_enabled"] = False
        upgrade.c.atomic(f.home / "server/resident.json", gateway)
    monkeypatch.setattr(
        upgrade,
        {
            upgrade.EVENT_MODE: "EVENT_PREVIOUS",
            upgrade.UNIFIED_NAVIGATION_MODE: "UNIFIED_NAVIGATION_PREVIOUS",
            upgrade.MARKET_LIVE_MODE: "MARKET_LIVE_PREVIOUS",
            upgrade.MARKET_LIVE_V2_MODE: "MARKET_LIVE_V2_PREVIOUS",
            upgrade.MARKET_DAILY_MODE: "MARKET_DAILY_PREVIOUS",
        }[mode],
        upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS,
    )
    control["active_override"] = False
    control["native"] = native
    before = f.index.read_bytes()
    with pytest.raises(MaintenanceBusy):
        upgrade.operate(f.home, f.home / "source", mode=mode)
    assert "fence-would-start" not in events
    assert f.index.read_bytes() == before
    assert not (f.home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize("host_active", [True, None])
@pytest.mark.parametrize(
    "mode",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
)
def test_event_actual_operate_preserves_original_primary_gate(
    mode, weekly_operate_protocol, monkeypatch, host_active
):
    f, control, events = weekly_operate_protocol
    if mode in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        gateway = upgrade.read_json(f.home / "server/resident.json")
        gateway["mcp_readonly_enabled"] = False
        upgrade.c.atomic(f.home / "server/resident.json", gateway)
    monkeypatch.setattr(
        upgrade,
        {
            upgrade.EVENT_MODE: "EVENT_PREVIOUS",
            upgrade.UNIFIED_NAVIGATION_MODE: "UNIFIED_NAVIGATION_PREVIOUS",
            upgrade.MARKET_LIVE_MODE: "MARKET_LIVE_PREVIOUS",
            upgrade.MARKET_LIVE_V2_MODE: "MARKET_LIVE_V2_PREVIOUS",
            upgrade.MARKET_DAILY_MODE: "MARKET_DAILY_PREVIOUS",
        }[mode],
        upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS,
    )
    control["active_override"] = host_active
    with pytest.raises(MaintenanceBusy):
        upgrade.operate(f.home, f.home / "source", mode=mode)
    assert "/api/research/resident" in events
    assert "fence-would-start" not in events


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
    indirect=True,
)
def test_event_idle_preserves_real_native_and_background_gates(real_operations, monkeypatch):
    home, state, _system, make, _uid = real_operations
    state["event_schedules_before"] = upgrade.event_schedules_disabled(home)
    # Idle runs the real original Operations method; Native unknown cannot pass.
    ops = make(None)
    monkeypatch.setattr(ops.manager, "_active_research_read_only", lambda _: None)
    assert ops.idle() is False
    monkeypatch.setattr(ops.manager, "_active_research_read_only", lambda _: [])
    assert ops.idle() is True
    (home / "research-web/index.json").write_text(
        json.dumps({"automation_runs": {}, "automations": {"other": {"enabled": True}}})
    )
    assert ops.idle() is False


def test_event_latest_disabled_revision_and_frozen_proof_detect_drift(tmp_path):
    from app.research_web.event_timeline.storage import RecordStore

    root = tmp_path / "research-web"
    root.mkdir(mode=0o700)
    (tmp_path / "server/users").mkdir(parents=True)
    records = RecordStore(root)
    original = records.create("source_schedule", {"enabled": True}, "fixture-on")
    records.update("source_schedule", original["id"], {"enabled": False}, 1, "fixture-off")
    state = {"event_schedules_before": upgrade.event_schedules_disabled(tmp_path)}
    upgrade.verify_event_schedules(tmp_path, state)
    records.update(
        "source_schedule", original["id"], {"enabled": False, "edited": True}, 2, "fixture-edit"
    )
    with pytest.raises(upgrade.UpdateBlocked, match="schedule_changed"):
        upgrade.verify_event_schedules(tmp_path, state)
    with pytest.raises(upgrade.UpdateBlocked, match="proof_missing"):
        upgrade.verify_event_schedules(tmp_path, {})


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
    indirect=True,
)
def test_event_prepare_rechecks_schedule_before_journal_or_fence(real_operations):
    from app.research_web.event_timeline.storage import RecordStore

    home, state, _system, make, _uid = real_operations
    state["event_schedules_before"] = upgrade.event_schedules_disabled(home)
    records = RecordStore(home / "research-web")
    records.create("source_schedule", {"enabled": True}, "concurrent-on")
    with pytest.raises(upgrade.UpdateBlocked):
        make(None).prepare_fence(state)
    assert not (home / "server/run/gateway-upgrade.json").exists()


def test_event_cli_uses_closed_profile(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(
        upgrade, "operate", lambda *_a, **kw: seen.append(kw) or {"status": "deployed"}
    )
    assert upgrade.main(["apply-events", "--home", str(tmp_path), "--source", str(tmp_path)]) == 0
    assert seen[0]["mode"] == upgrade.EVENT_MODE


@pytest.mark.parametrize(
    "mode",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
)
def test_event_actual_operate_proves_idle_before_prepare(
    mode, weekly_operate_protocol, monkeypatch
):
    f, control, events = weekly_operate_protocol
    if mode in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        gateway = upgrade.read_json(f.home / "server/resident.json")
        gateway["mcp_readonly_enabled"] = False
        upgrade.c.atomic(f.home / "server/resident.json", gateway)
    monkeypatch.setattr(
        upgrade,
        {
            upgrade.EVENT_MODE: "EVENT_PREVIOUS",
            upgrade.UNIFIED_NAVIGATION_MODE: "UNIFIED_NAVIGATION_PREVIOUS",
            upgrade.MARKET_LIVE_MODE: "MARKET_LIVE_PREVIOUS",
            upgrade.MARKET_LIVE_V2_MODE: "MARKET_LIVE_V2_PREVIOUS",
            upgrade.MARKET_DAILY_MODE: "MARKET_DAILY_PREVIOUS",
        }[mode],
        upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS,
    )
    control["active_override"] = False
    catalog = json.loads(f.index.read_text())
    catalog["runs"][f.rid]["status"] = "completed"
    upgrade.c.atomic(f.index, catalog)
    before = f.index.read_bytes()
    with pytest.raises(SystemExit, match="observed-idle-no-service-effects"):
        upgrade.operate(f.home, f.home / "source", mode=mode)
    assert "native" in events
    assert "fence-would-start" in events
    assert f.index.read_bytes() == before
    assert not (f.home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize(
    "kind,payload",
    [
        ("source_schedule", {"enabled": True}),
        ("source_schedule", {"enabled": None}),
        ("source_job", {"state": "fetching"}),
        ("source_job", {}),
    ],
)
@pytest.mark.parametrize(
    "mode",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
)
def test_event_actual_operate_rejects_collection_before_preparation(
    mode, weekly_operate_protocol, monkeypatch, kind, payload
):
    from app.research_web.event_timeline.storage import RecordStore

    f, control, events = weekly_operate_protocol
    if mode in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        gateway = upgrade.read_json(f.home / "server/resident.json")
        gateway["mcp_readonly_enabled"] = False
        upgrade.c.atomic(f.home / "server/resident.json", gateway)
    monkeypatch.setattr(
        upgrade,
        {
            upgrade.EVENT_MODE: "EVENT_PREVIOUS",
            upgrade.UNIFIED_NAVIGATION_MODE: "UNIFIED_NAVIGATION_PREVIOUS",
            upgrade.MARKET_LIVE_MODE: "MARKET_LIVE_PREVIOUS",
            upgrade.MARKET_LIVE_V2_MODE: "MARKET_LIVE_V2_PREVIOUS",
            upgrade.MARKET_DAILY_MODE: "MARKET_DAILY_PREVIOUS",
        }[mode],
        upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS,
    )
    control["active_override"] = False
    RecordStore(f.home / "research-web").create(kind, payload, "fixture-record")
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.operate(f.home, f.home / "source", mode=mode)
    assert "native" in events
    assert "fence-would-start" not in events
    assert not (f.home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize(
    "mode",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
)
def test_event_actual_operate_native_drift_at_original_idle(
    mode, weekly_operate_protocol, monkeypatch
):
    from app.research_web import service_manager

    f, control, events = weekly_operate_protocol
    if mode in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        gateway = upgrade.read_json(f.home / "server/resident.json")
        gateway["mcp_readonly_enabled"] = False
        upgrade.c.atomic(f.home / "server/resident.json", gateway)
    monkeypatch.setattr(
        upgrade,
        {
            upgrade.EVENT_MODE: "EVENT_PREVIOUS",
            upgrade.UNIFIED_NAVIGATION_MODE: "UNIFIED_NAVIGATION_PREVIOUS",
            upgrade.MARKET_LIVE_MODE: "MARKET_LIVE_PREVIOUS",
            upgrade.MARKET_LIVE_V2_MODE: "MARKET_LIVE_V2_PREVIOUS",
            upgrade.MARKET_DAILY_MODE: "MARKET_DAILY_PREVIOUS",
        }[mode],
        upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS,
    )
    control["active_override"] = False
    catalog = json.loads(f.index.read_text())
    catalog["runs"][f.rid]["status"] = "completed"
    upgrade.c.atomic(f.index, catalog)
    reads = iter([[], [], None])
    monkeypatch.setattr(
        service_manager.WebServiceManager,
        "_active_research_read_only",
        lambda *_: next(reads),
    )
    assert upgrade.operate(f.home, f.home / "source", mode=mode) == {"status": "deferred"}
    assert "fence-would-start" not in events
    assert not (f.home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize("bad", ["feature-app", "feature-ancestry"])
def test_event_feature_gate_uses_real_git(tmp_path, monkeypatch, bad):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, bad, upgrade.EVENT_MODE
    )


def test_event_unknown_storage_schema_refuses_disabled_assertion(tmp_path):
    from app.research_web.event_timeline.storage import RecordStore

    root = tmp_path / "research-web"
    root.mkdir(mode=0o700)
    (tmp_path / "server/users").mkdir(parents=True)
    records = RecordStore(root)
    records.create("source_schedule", {"enabled": False}, "fixture-record")
    with sqlite3.connect(records.path) as database:
        database.execute("PRAGMA user_version=2")
    with pytest.raises(upgrade.UpdateBlocked):
        upgrade.event_schedules_disabled(tmp_path)


@pytest.mark.parametrize(
    "mode",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
)
def test_event_gateway_target_persists_mcp_off_and_rollback_keeps_absence(
    mode,
):
    old = {
        "revision": upgrade.previous_for(mode),
        "binding": {"revision": upgrade.previous_for(mode)},
    }
    if mode in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        old["mcp_readonly_enabled"] = False
    original = json.dumps(old, sort_keys=True)
    state = {"mode": mode, "target": "b" * 40, "gateway_config": old}
    target = upgrade.gateway_configuration(state)
    assert target["mcp_readonly_enabled"] is False
    assert upgrade.gateway_configuration(state, previous=True) == old
    if mode == upgrade.EVENT_MODE:
        assert "mcp_readonly_enabled" not in upgrade.gateway_configuration(state, previous=True)
    else:
        assert upgrade.gateway_configuration(state, previous=True)["mcp_readonly_enabled"] is False
    assert json.dumps(old, sort_keys=True) == original


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
    indirect=True,
)
def test_event_actual_health_unknown_refuses_target(real_operations, monkeypatch):
    home, state, system, make, _uid = real_operations
    system["primary"] = system["gateway"] = state["target"]
    upgrade.c.atomic(
        home / "server/resident.json",
        {**upgrade.gateway_configuration(state), "mcp_readonly_enabled": False},
    )
    upgrade.g.write_upgrade_journal(home / "server/run/gateway-upgrade.json", state)
    original_request = upgrade.request_json

    def missing_health(url):
        value = original_request(url)
        if url.endswith("/api/server/health"):
            value.pop("mcp_readonly_enabled", None)
        return value

    monkeypatch.setattr(upgrade, "request_json", missing_health)
    with pytest.raises(upgrade.UpdateBlocked):
        make(None).verify(False)


@pytest.fixture
def event_mcp_health_protocol(real_operations, monkeypatch):
    """Real Operations.verify, real g.health and local reader; only HTTP/OS transport faked."""
    home, state, system, make, _uid = real_operations
    system["primary"] = system["gateway"] = state["target"]
    upgrade.c.atomic(home / "server/resident.json", upgrade.gateway_configuration(state))
    upgrade.g.write_upgrade_journal(home / "server/run/gateway-upgrade.json", state)
    control = {"local": False, "remote": False, "on_local_read": None, "reads": 0}

    def value(which):
        body = {
            "status": "ready",
            "revision": system["gateway"],
            "primary_last_verified": True,
            "deployment_fenced": True,
        }
        if control[which] != "missing":
            body["mcp_readonly_enabled"] = control[which]
        return body

    class Connection:
        def __init__(self, host, port, **_kw):
            assert (host, port) == ("127.0.0.1", 8089)

        def request(self, method, path, headers):
            assert (method, path) == ("GET", "/api/server/health")
            assert headers == {"Host": "fixture.tail.ts.net"}

        def getresponse(self):
            control["reads"] += 1
            if control["on_local_read"] is not None:
                control["on_local_read"]()
            body = json.dumps(value("local")).encode()
            return SimpleNamespace(status=200, read=lambda limit: body[:limit])

        def close(self):
            pass

    old_request = upgrade.request_json
    monkeypatch.setattr(
        upgrade,
        "request_json",
        lambda url: value("remote") if url.endswith("/api/server/health") else old_request(url),
    )
    monkeypatch.setattr(upgrade.http.client, "HTTPConnection", Connection)
    monkeypatch.setattr(upgrade.g, "health", REAL_GATEWAY_HEALTH)
    monkeypatch.setattr(upgrade, "read_event_gateway_health", REAL_EVENT_GATEWAY_HEALTH)
    return home, state, system, make(None), control


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
    indirect=True,
)
@pytest.mark.parametrize("where", ["local", "remote"])
@pytest.mark.parametrize("bad", ["missing", None, 0, True])
def test_event_verify_requires_actual_strict_false_health(event_mcp_health_protocol, where, bad):
    _home, _state, _system, ops, control = event_mcp_health_protocol
    control[where] = bad
    with pytest.raises(upgrade.UpdateBlocked, match="event_upgrade_mcp_runtime_not_disabled"):
        ops.verify(False)
    assert control["reads"] == 2


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
    indirect=True,
)
def test_event_verify_real_health_accepts_false_and_old_rollback_missing(event_mcp_health_protocol):
    home, state, system, ops, control = event_mcp_health_protocol
    ops.verify(False)
    assert control["reads"] == 2
    system["primary"] = system["gateway"] = state["previous"]
    upgrade.c.atomic(home / "server/resident.json", upgrade.gateway_configuration(state, True))
    if state["mode"] in upgrade.MCP_DISABLED_ROLLBACK_MODES:
        ops.verify(True)
        assert control["reads"] == 4
        assert upgrade.read_json(home / "server/resident.json")["mcp_readonly_enabled"] is False
    else:
        control["local"] = control["remote"] = "missing"
        ops.verify(True)
        assert control["reads"] == 3
        assert "mcp_readonly_enabled" not in upgrade.read_json(home / "server/resident.json")


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
    indirect=True,
)
@pytest.mark.parametrize("drift", ["pid", "birth", "config"])
def test_event_health_window_binds_process_birth_and_config(
    event_mcp_health_protocol, monkeypatch, drift
):
    home, _state, system, ops, control = event_mcp_health_protocol
    if drift == "pid":
        control["on_local_read"] = lambda: system.update(pid=900003)
    elif drift == "birth":
        original = upgrade.g.process
        stamp = {"changed": False}
        monkeypatch.setattr(
            upgrade.g,
            "process",
            lambda pid: original(pid).replace("Wed", "Thu") if stamp["changed"] else original(pid),
        )
        control["on_local_read"] = lambda: stamp.update(changed=True)
    else:

        def change_config():
            value = upgrade.read_json(home / "server/resident.json")
            value["mcp_readonly_enabled"] = 0
            upgrade.c.atomic(home / "server/resident.json", value)

        control["on_local_read"] = change_config
    with pytest.raises(upgrade.UpdateBlocked):
        ops.verify(False)


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.EVENT_MODE,
        upgrade.UNIFIED_NAVIGATION_MODE,
        upgrade.MARKET_LIVE_MODE,
        upgrade.MARKET_LIVE_V2_MODE,
        upgrade.MARKET_DAILY_MODE,
    ],
    indirect=True,
)
@pytest.mark.parametrize("value", ["missing", None, 0, True])
def test_event_configuration_and_recovery_reject_falsey_mcp_drift(real_operations, value):
    home, state, _system, _make, _uid = real_operations
    config = upgrade.gateway_configuration(state)
    if value == "missing":
        config.pop("mcp_readonly_enabled")
    else:
        config["mcp_readonly_enabled"] = value
    upgrade.c.atomic(home / "server/resident.json", config)
    with pytest.raises(upgrade.UpdateBlocked, match="gateway_configuration_changed"):
        upgrade.validate_configuration(home, state)


@pytest.mark.parametrize(
    "bad", ["event-base-before-feature", "event-mcp-before-base", "event-mcp-after-payload"]
)
def test_event_combination_ancestry_is_fixed_with_real_git(tmp_path, monkeypatch, bad):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, bad, upgrade.EVENT_MODE
    )


@pytest.mark.parametrize("bad", ["event-main-before-mcp", "event-main-after-payload"])
def test_event_latest_main_ancestry_is_frozen_with_real_git(tmp_path, monkeypatch, bad):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, bad, upgrade.EVENT_MODE
    )


def test_market_live_profile_freezes_current_resident_and_reviewed_product():
    assert upgrade.MARKET_LIVE_MODE == "reviewed-market-overview-live-v1"
    assert (
        upgrade.previous_for(upgrade.MARKET_LIVE_MODE) == "5ffecb5219d46a5d3e4148a4ddb630f23a09ab3b"
    )
    assert upgrade.MARKET_LIVE_PAYLOAD == "a2ee934f026d9f174d948a2f748213d0d5021f5b"
    assert upgrade.MARKET_LIVE_WEB_LOCK_SHA256 == upgrade.EVENT_WEB_LOCK_SHA256
    assert upgrade.MARKET_LIVE_EVIDENCE_SHA256 == upgrade.EVENT_EVIDENCE_SHA256
    assert upgrade.EVENT_PRESERVATION_MODES == frozenset(
        {
            upgrade.EVENT_MODE,
            upgrade.UNIFIED_NAVIGATION_MODE,
            upgrade.MARKET_LIVE_MODE,
            upgrade.MARKET_LIVE_V2_MODE,
            upgrade.MARKET_DAILY_MODE,
        }
    )
    assert upgrade.EVENT_PRESERVATION_MODES is upgrade.EVENT_SAFETY_MODES
    assert upgrade.MCP_DISABLED_ROLLBACK_MODES == frozenset(
        {
            upgrade.UNIFIED_NAVIGATION_MODE,
            upgrade.MARKET_LIVE_MODE,
            upgrade.MARKET_LIVE_V2_MODE,
            upgrade.MARKET_DAILY_MODE,
        }
    )
    assert upgrade.MARKET_LIVE_MODE in upgrade.ASSET_MODES
    assert upgrade.MARKET_LIVE_MODE not in upgrade.TRIAL_MODES


@pytest.mark.parametrize(
    "bad",
    [
        "previous-ancestry",
        "ancestry",
        "reverted",
        "deleted",
        "mode",
        "extra",
        "extra-script",
        "extra-test",
        "extra-readme",
        "extra-output",
    ],
)
def test_market_live_real_git_rejects_unfrozen_product(tmp_path, monkeypatch, bad):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, bad, upgrade.MARKET_LIVE_MODE
    )


def test_market_live_real_git_accepts_operator_documentation_extensions(tmp_path, monkeypatch):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, "allowed-operator", upgrade.MARKET_LIVE_MODE
    )


@pytest.mark.parametrize(
    "real_operations", [upgrade.MARKET_LIVE_MODE, upgrade.MARKET_LIVE_V2_MODE], indirect=True
)
@pytest.mark.parametrize("bad", ["missing", None, 0, True])
def test_market_live_recovery_rejects_old_mcp_not_disabled(real_operations, bad):
    home, state, _system, _make, _uid = real_operations
    if bad == "missing":
        state["gateway_config"].pop("mcp_readonly_enabled")
    else:
        state["gateway_config"]["mcp_readonly_enabled"] = bad
    for validate in (upgrade.validate_configuration, upgrade.validate_state):
        with pytest.raises(
            upgrade.UpdateBlocked, match="market_live_upgrade_mcp_config_not_disabled"
        ):
            validate(home, state)


@pytest.mark.parametrize(
    "real_operations", [upgrade.MARKET_LIVE_MODE, upgrade.MARKET_LIVE_V2_MODE], indirect=True
)
@pytest.mark.parametrize("which", ["local", "remote"])
@pytest.mark.parametrize("bad", ["missing", None, 0, True])
def test_market_live_rollback_requires_actual_mcp_disabled(event_mcp_health_protocol, which, bad):
    home, state, system, ops, control = event_mcp_health_protocol
    system["primary"] = system["gateway"] = state["previous"]
    upgrade.c.atomic(home / "server/resident.json", upgrade.gateway_configuration(state, True))
    control[which] = bad
    with pytest.raises(upgrade.UpdateBlocked, match="event_upgrade_mcp_runtime_not_disabled"):
        ops.verify(True)


@pytest.mark.parametrize(
    "weekly_bridge,bad",
    [("reviewed-etf-weekly-admission-v1", bad) for bad in ("missing", None, 0, True)],
    indirect=["weekly_bridge"],
    ids=["missing", "None", "0", "True"],
)
def test_market_live_actual_operate_rejects_old_mcp_before_prepare(
    weekly_operate_protocol, monkeypatch, bad
):
    f, control, events = weekly_operate_protocol
    monkeypatch.setattr(upgrade, "MARKET_LIVE_PREVIOUS", upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS)
    control["active_override"] = False
    gateway = upgrade.read_json(f.home / "server/resident.json")
    if bad == "missing":
        gateway.pop("mcp_readonly_enabled", None)
    else:
        gateway["mcp_readonly_enabled"] = bad
    upgrade.c.atomic(f.home / "server/resident.json", gateway)
    with pytest.raises(upgrade.UpdateBlocked, match="market_live_upgrade_mcp_config_not_disabled"):
        upgrade.operate(f.home, f.home / "source", mode=upgrade.MARKET_LIVE_MODE)
    assert "fence-would-start" not in events
    assert not (f.home / "server/run/gateway-upgrade.json").exists()


@pytest.mark.parametrize(
    "bad", ["navigation-extra-test", "navigation-readme", "navigation-extra-workflow"]
)
def test_navigation_rejects_extra_tool_scope_with_real_git(tmp_path, monkeypatch, bad):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, bad, upgrade.UNIFIED_NAVIGATION_MODE
    )


def test_navigation_cli_selects_only_the_fixed_mode(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        upgrade, "operate", lambda *args, **kwargs: calls.append(kwargs) or {"status": "deployed"}
    )
    assert (
        upgrade.main(["apply-navigation-ui", "--home", str(tmp_path), "--source", str(tmp_path)])
        == 0
    )
    assert calls == [{"recovering": False, "mode": upgrade.UNIFIED_NAVIGATION_MODE}]


@pytest.mark.parametrize("native", [None, False, 0, {}, "", ["active"]])
def test_navigation_actual_operate_retains_real_native_gate(
    weekly_operate_protocol, monkeypatch, native
):
    f, control, events = weekly_operate_protocol
    monkeypatch.setattr(
        upgrade, "UNIFIED_NAVIGATION_PREVIOUS", upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS
    )
    gateway = upgrade.read_json(f.home / "server/resident.json")
    gateway["mcp_readonly_enabled"] = False
    upgrade.c.atomic(f.home / "server/resident.json", gateway)
    control["active_override"] = False
    control["native"] = native
    before = f.index.read_bytes()
    with pytest.raises(MaintenanceBusy):
        upgrade.operate(f.home, f.home / "source", mode=upgrade.UNIFIED_NAVIGATION_MODE)
    assert "fence-would-start" not in events
    assert f.index.read_bytes() == before


@pytest.mark.parametrize("real_operations", ["reviewed-unified-navigation-v1"], indirect=True)
@pytest.mark.parametrize("which", ["local", "remote"])
@pytest.mark.parametrize("bad", ["missing", None, 0, True])
def test_navigation_rollback_requires_real_mcp_disabled(event_mcp_health_protocol, which, bad):
    home, state, system, ops, control = event_mcp_health_protocol
    system["primary"] = system["gateway"] = state["previous"]
    upgrade.c.atomic(home / "server/resident.json", upgrade.gateway_configuration(state, True))
    control[which] = bad
    with pytest.raises(upgrade.UpdateBlocked, match="event_upgrade_mcp_runtime_not_disabled"):
        ops.verify(True)


@pytest.mark.parametrize(
    "bad",
    [
        "previous-ancestry",
        "ancestry",
        "reverted",
        "deleted",
        "mode",
        "extra",
        "extra-script",
        "extra-test",
        "extra-readme",
        "extra-output",
    ],
)
def test_market_live_v2_real_git_rejects_unfrozen_product(tmp_path, monkeypatch, bad):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, bad, upgrade.MARKET_LIVE_V2_MODE
    )


def test_market_live_v2_real_git_accepts_operator_documentation_extensions(tmp_path, monkeypatch):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, "allowed-operator", upgrade.MARKET_LIVE_V2_MODE
    )


@pytest.mark.parametrize(
    "weekly_bridge,bad",
    [("reviewed-etf-weekly-admission-v1", bad) for bad in ("missing", None, 0, True)],
    indirect=["weekly_bridge"],
    ids=["missing", "None", "0", "True"],
)
def test_market_live_v2_actual_operate_rejects_old_mcp_before_prepare(
    weekly_operate_protocol, monkeypatch, bad
):
    f, control, events = weekly_operate_protocol
    monkeypatch.setattr(upgrade, "MARKET_LIVE_V2_PREVIOUS", upgrade.ETF_WEEKLY_ADMISSION_PREVIOUS)
    control["active_override"] = False
    gateway = upgrade.read_json(f.home / "server/resident.json")
    if bad == "missing":
        gateway.pop("mcp_readonly_enabled", None)
    else:
        gateway["mcp_readonly_enabled"] = bad
    upgrade.c.atomic(f.home / "server/resident.json", gateway)
    with pytest.raises(upgrade.UpdateBlocked, match="market_live_upgrade_mcp_config_not_disabled"):
        upgrade.operate(f.home, f.home / "source", mode=upgrade.MARKET_LIVE_V2_MODE)
    assert "fence-would-start" not in events
    assert not (f.home / "server/run/gateway-upgrade.json").exists()


def test_market_live_v2_profile_freezes_accepted_resident_and_intent_fix():
    assert upgrade.MARKET_LIVE_V2_MODE == "reviewed-market-overview-live-v2"
    assert (
        upgrade.previous_for(upgrade.MARKET_LIVE_V2_MODE)
        == "a76ecfdfb1b1b7a35c508d15ccf16222ed20423c"
    )
    assert upgrade.MARKET_LIVE_V2_PAYLOAD == "cd09e2af70544abc4270c676b58e7f8cc2651773"
    assert upgrade.MARKET_LIVE_V2_WEB_LOCK_SHA256 == upgrade.MARKET_LIVE_WEB_LOCK_SHA256
    assert upgrade.MARKET_LIVE_V2_EVIDENCE_SHA256 == upgrade.MARKET_LIVE_EVIDENCE_SHA256
    assert upgrade.MARKET_LIVE_V2_MODE in upgrade.ASSET_MODES
    assert upgrade.MARKET_LIVE_V2_MODE in upgrade.EVENT_SAFETY_MODES
    assert upgrade.MARKET_LIVE_V2_MODE in upgrade.MCP_DISABLED_ROLLBACK_MODES
    assert upgrade.MARKET_LIVE_V2_MODE not in upgrade.TRIAL_MODES


def test_market_daily_profile_uses_accepted_resident_and_original_safety_family():
    mode = upgrade.MARKET_DAILY_MODE
    assert mode == "reviewed-market-daily-v1"
    assert upgrade.MARKET_DAILY_PAYLOAD == "00690f0e4f8678f64aba20eb4991a3f232897664"
    assert upgrade.previous_for(mode) == "37051f8fb9a5680082923f845444d4bc59cff33a"
    assert mode in upgrade.EVENT_SAFETY_MODES
    assert mode in upgrade.EVENT_PRESERVATION_MODES
    assert mode in upgrade.MCP_DISABLED_ROLLBACK_MODES
    assert mode in upgrade.ASSET_MODES
    assert mode not in upgrade.TRIAL_MODES


@pytest.mark.parametrize("bad", ["previous-ancestry", "extra", "mode", "allowed-operator"])
def test_market_daily_scope_freezes_product_with_real_git(tmp_path, monkeypatch, bad):
    test_asset_review_uses_real_git_and_frozen_product(
        tmp_path, monkeypatch, bad, upgrade.MARKET_DAILY_MODE
    )


def test_research_bot_profile_preserves_existing_runtime_configuration():
    mode = upgrade.RESEARCH_BOT_MODE
    assert mode == "reviewed-research-bot-v1"
    assert upgrade.previous_for(mode) == "1315d11a5b82be563b6031593a3bfa5e6e092acd"
    assert upgrade.RESEARCH_BOT_PAYLOAD == "88bec0ec04cbe2eb6979e6ebde695b992ed27336"
    assert mode in upgrade.ASSET_MODES
    assert mode not in upgrade.EVENT_PRESERVATION_MODES | upgrade.TRIAL_MODES
    frozen = {"revision": "old", "binding": {"revision": "old"}, "mcp_readonly_enabled": True}
    state = {"mode": mode, "target": "new", "gateway_config": frozen}
    target = upgrade.gateway_configuration(state)
    assert target["mcp_readonly_enabled"] is True
    assert upgrade.gateway_configuration(state, previous=True) == frozen
    assert not upgrade.gateway_configuration_matches(
        state, {**target, "mcp_readonly_enabled": 1}, previous=False
    )


def test_research_bot_v2_uses_current_accepted_release_and_rejects_unbound_payload(
    tmp_path, monkeypatch
):
    mode = upgrade.RESEARCH_BOT_V2_MODE
    previous = "0ca0f4c01fa6a027f2759814eea9624ba8c79807"
    assert mode == "reviewed-research-bot-v2"
    assert upgrade.previous_for(mode) == previous
    assert upgrade.RESEARCH_BOT_V2_PAYLOAD == "fcc3e8990738d42bcc7a84d1c1ade36c4a05f784"
    assert mode in upgrade.ASSET_MODES
    assert mode not in upgrade.EVENT_PRESERVATION_MODES | upgrade.TRIAL_MODES
    assert upgrade.ATTACHED_MCP_PRESERVATION_MODES == {
        upgrade.RESEARCH_BOT_MODE,
        mode,
        upgrade.STORAGE_IDENTITY_MODE,
        upgrade.STRATEGY_VALIDATION_MODE,
        upgrade.LOCAL_KNOWLEDGE_MODE,
    }
    monkeypatch.setattr(upgrade, "RESEARCH_BOT_V2_PAYLOAD", previous)
    with pytest.raises(upgrade.UpdateBlocked, match="research_bot_upgrade_payload_unbound"):
        upgrade.review(tmp_path, "b" * 40, mode)


def test_strategy_validation_profile_freezes_accepted_and_published_versions():
    mode = upgrade.STRATEGY_VALIDATION_MODE
    assert mode == "reviewed-strategy-validation-v1"
    assert upgrade.previous_for(mode) == "3be8a17b48ca5c57a71837bdc806efaf386a68b8"
    assert upgrade.STRATEGY_VALIDATION_PAYLOAD == "4983949df4aac654dd95415be1d5d6a654170ff5"
    assert mode in upgrade.ASSET_MODES & upgrade.ATTACHED_MCP_PRESERVATION_MODES
    assert mode not in upgrade.EVENT_PRESERVATION_MODES | upgrade.TRIAL_MODES


def test_local_knowledge_profile_preserves_the_accepted_execution_contract():
    mode = "reviewed-local-knowledge-v1"
    assert upgrade.LOCAL_KNOWLEDGE_MODE == mode
    assert upgrade.previous_for(mode) == "33b3044dd68197106c5018e31482762cb1e02ea1"
    assert upgrade.LOCAL_KNOWLEDGE_PAYLOAD == "1df9843f51c9dd90946e6d31969b4cca89eff26b"
    assert mode in upgrade.ASSET_MODES & upgrade.ATTACHED_MCP_PRESERVATION_MODES
    assert mode not in upgrade.EVENT_PRESERVATION_MODES | upgrade.TRIAL_MODES


@pytest.mark.parametrize(
    "case", ["accepted", "setup", "setup-mode", "setup-mode-both", "lock", "extra", "revert"]
)
def test_local_knowledge_review_seals_product_and_only_the_fixed_setup_change(
    tmp_path, monkeypatch, case
):
    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(tmp_path), *args], text=True
        ).strip()

    def write(name, body):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)

    git("init", "-b", "master")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    product = "app/research_web/knowledge_backend/current.py"
    setup = "scripts/setup_web.py"
    lock = "requirements/web.lock"
    for name in (upgrade.MODULE, upgrade.TEST, product, setup, lock):
        write(name, "old")
    (tmp_path / setup).chmod(0o644 if case == "setup-mode-both" else 0o755)
    git("add", ".")
    git("commit", "-m", "accepted native release")
    previous = git("rev-parse", "HEAD")
    write(product, "reviewed knowledge product")
    write(setup, "reviewed isolated QA asset build")
    if case in {"setup-mode", "setup-mode-both"}:
        (tmp_path / setup).chmod(0o644)
    if case == "lock":
        write(lock, "unapproved dependency")
    git("add", ".")
    git("commit", "-m", "sealed product")
    payload = git("rev-parse", "HEAD")
    monkeypatch.setattr(upgrade, "LOCAL_KNOWLEDGE_PREVIOUS", previous)
    monkeypatch.setattr(upgrade, "LOCAL_KNOWLEDGE_PAYLOAD", payload)
    monkeypatch.setattr(
        upgrade,
        "LOCAL_KNOWLEDGE_SETUP_BLOBS",
        (git("rev-parse", f"{previous}:{setup}"), git("rev-parse", f"{payload}:{setup}")),
    )
    if case == "setup":
        monkeypatch.setattr(upgrade, "LOCAL_KNOWLEDGE_SETUP_BLOBS", ("0" * 40, "1" * 40))
    for name in (upgrade.MODULE, upgrade.TEST, "docs/research-web-gateway-upgrade.md"):
        write(name, "reviewed deployment operator")
    if case == "extra":
        write("app/research_web/extra.py", "unreviewed app change")
    elif case == "revert":
        write(product, "old")
    git("add", ".")
    git("commit", "-m", "closed deployment operator")
    target = git("rev-parse", "HEAD")
    if case == "accepted":
        reviewed = upgrade.review(tmp_path, target, "reviewed-local-knowledge-v1")
        assert reviewed["product_tree"] == git("rev-parse", f"{payload}^{{tree}}")
        assert set(reviewed) == {
            "product_tree",
            upgrade.MODULE,
            upgrade.TEST,
            "docs/research-web-gateway-upgrade.md",
        }
    else:
        code = (
            "install_contract_changed"
            if case in {"setup", "setup-mode", "setup-mode-both", "lock"}
            else "payload_changed"
        )
        with pytest.raises(upgrade.UpdateBlocked, match=f"local_knowledge_upgrade_{code}"):
            upgrade.review(tmp_path, target, "reviewed-local-knowledge-v1")


@pytest.mark.parametrize("enabled", [True, False])
def test_local_knowledge_configuration_binds_origin_and_keeps_mcp_and_qa(enabled):
    old_gateway = {
        "revision": "old",
        "binding": {"revision": "old"},
        "mcp_readonly_enabled": enabled,
        "alphadesk_qa": enabled,
        "weknora_origin": "https://previous.invalid",
    }
    old_manifest = {
        "code_commit": "old",
        "status": "installed",
        "alphadesk_qa": enabled,
        "weknora_origin": "https://previous.invalid",
    }
    state = {
        "mode": "reviewed-local-knowledge-v1",
        "target": "new",
        "manifest": old_manifest,
        "gateway_config": old_gateway,
    }
    target = upgrade.target_manifest(state)
    assert target == {
        **old_manifest,
        "code_commit": "new",
        "weknora_origin": "https://mac-mini.tail947973.ts.net:9443",
    }
    gateway = upgrade.gateway_configuration(state)
    assert gateway == {
        **old_gateway,
        "revision": "new",
        "binding": {"revision": "new"},
        "weknora_origin": "https://mac-mini.tail947973.ts.net:9443",
    }
    assert upgrade.gateway_configuration(state, previous=True) == old_gateway
    assert not upgrade.gateway_configuration_matches(
        state, {**gateway, "alphadesk_qa": int(enabled)}, previous=False
    )
    assert (
        old_manifest["weknora_origin"]
        == old_gateway["weknora_origin"]
        == "https://previous.invalid"
    )


@pytest.mark.parametrize(
    "real_operations",
    [("reviewed-local-knowledge-v1", True), ("reviewed-local-knowledge-v1", False)],
    indirect=True,
)
@pytest.mark.parametrize("fail", [None, "verify_target"])
def test_local_knowledge_transaction_restores_origin_and_all_account_state(real_operations, fail):
    home, state, system, make, uid = real_operations
    state["manifest"]["weknora_origin"] = "https://old-primary.invalid"
    state["gateway_config"]["weknora_origin"] = "https://old-gateway.invalid"
    upgrade.c.atomic(home / "install/manifest.json", state["manifest"])
    upgrade.c.atomic(home / "server/resident.json", state["gateway_config"])
    system["fail"] = fail
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state)
    assert result["status"] == ("deployed" if fail is None else "rolled_back")
    expected_origin = "https://mac-mini.tail947973.ts.net:9443"
    manifest = upgrade.read_json(home / "install/manifest.json")
    gateway = upgrade.read_json(home / "server/resident.json")
    if fail:
        assert manifest == state["manifest"]
        assert gateway == state["gateway_config"]
    else:
        assert manifest["weknora_origin"] == gateway["weknora_origin"] == expected_origin
    assert gateway["mcp_readonly_enabled"] is state["gateway_config"]["mcp_readonly_enabled"]
    assert manifest.get("alphadesk_qa") is state["manifest"].get("alphadesk_qa")
    assert gateway.get("alphadesk_qa") is state["gateway_config"].get("alphadesk_qa")
    assert upgrade.asset_index_snapshot(home) == state["asset_index_before"]


@pytest.mark.parametrize("real_operations", ["reviewed-local-knowledge-v1"], indirect=True)
@pytest.mark.parametrize("entry", ["primary", "gateway"])
def test_local_knowledge_refuses_an_unrequested_runtime_executor_switch(
    real_operations, monkeypatch, entry
):
    home, state, _system, make, uid = real_operations
    request = upgrade.request_json

    def observed(url):
        result = request(url)
        endpoint = "/api/research/resident" if entry == "primary" else "/api/server/health"
        if url.endswith(endpoint) and result.get("revision") == state["target"]:
            return {**result, "alphadesk_qa": True}
        return result

    monkeypatch.setattr(upgrade, "request_json", observed)
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state)
    assert result["status"] == "rolled_back"
    assert upgrade.read_json(home / "install/manifest.json") == state["manifest"]


@pytest.mark.parametrize(
    "mode, previous_key, payload_key, failure_prefix",
    [
        (
            upgrade.RESEARCH_BOT_MODE,
            "RESEARCH_BOT_PREVIOUS",
            "RESEARCH_BOT_PAYLOAD",
            "research_bot_upgrade",
        ),
        (
            upgrade.RESEARCH_BOT_V2_MODE,
            "RESEARCH_BOT_V2_PREVIOUS",
            "RESEARCH_BOT_V2_PAYLOAD",
            "research_bot_upgrade",
        ),
        (
            upgrade.STRATEGY_VALIDATION_MODE,
            "STRATEGY_VALIDATION_PREVIOUS",
            "STRATEGY_VALIDATION_PAYLOAD",
            "strategy_validation_upgrade",
        ),
    ],
)
@pytest.mark.parametrize(
    "case",
    ["operator", "squash", "extra", "revert", "delete", "mode", "doc-mode", "missing-test", "lock"],
)
def test_fixed_review_checks_complete_product_tree(
    tmp_path, monkeypatch, case, mode, previous_key, payload_key, failure_prefix
):
    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(tmp_path), *args], text=True
        ).strip()

    product = "app/research_web/research_bots.py"
    docs = "docs/research-web-gateway-upgrade.md"
    lock = "requirements/web.lock"
    git("init", "-b", "master")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    for name in (upgrade.MODULE, upgrade.TEST, product, lock):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("old")
    git("add", ".")
    git("commit", "-m", "resident baseline")
    previous = git("rev-parse", "HEAD")
    git("switch", "-c", "sealed-release")
    (tmp_path / product).write_text("reviewed product")
    if case == "lock":
        (tmp_path / lock).write_text("unexpected dependency")
    git("add", ".")
    git("commit", "-m", "approved product")
    payload = git("rev-parse", "HEAD")
    monkeypatch.setattr(upgrade, previous_key, previous)
    monkeypatch.setattr(upgrade, payload_key, payload)
    for name in (upgrade.MODULE, upgrade.TEST, docs):
        if name == upgrade.TEST and case == "missing-test":
            continue
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixed operator")
    if case == "extra":
        unrelated = "docs/unrelated.md" if mode == upgrade.STRATEGY_VALIDATION_MODE else "other.py"
        (tmp_path / unrelated).write_text("outside the operator scope")
    elif case == "revert":
        (tmp_path / product).write_text("old")
    elif case == "delete":
        (tmp_path / product).unlink()
    elif case == "mode":
        (tmp_path / product).chmod(0o755)
    elif case == "doc-mode":
        (tmp_path / docs).chmod(0o755)
    git("add", "-A")
    git("commit", "-m", "versioned deployment operator")
    git("switch", "master")
    if case == "squash":
        git("merge", "--squash", "sealed-release")
        git("commit", "-m", "same tree without the sealed checkpoint ancestry")
    else:
        git("merge", "--no-ff", "--no-edit", "sealed-release")
    target = git("rev-parse", "HEAD")
    if case == "operator":
        assert upgrade.review(tmp_path, target, mode) == {
            "product_tree": git("rev-parse", f"{payload}^{{tree}}"),
            **{
                name: git("rev-parse", f"{target}:{name}")
                for name in (upgrade.MODULE, upgrade.TEST, docs)
            },
        }
    else:
        code = {
            "lock": f"{failure_prefix}_install_contract_changed",
            "missing-test": f"{failure_prefix}_operator_missing",
            "squash": "resident_command_failed",
        }.get(case, f"{failure_prefix}_payload_changed")
        with pytest.raises(upgrade.UpdateBlocked, match=code):
            upgrade.review(tmp_path, target, mode)


@pytest.mark.parametrize(
    "real_operations",
    [
        upgrade.RESEARCH_BOT_MODE,
        upgrade.RESEARCH_BOT_V2_MODE,
        (upgrade.STORAGE_IDENTITY_MODE, True),
        (upgrade.STORAGE_IDENTITY_MODE, False),
        pytest.param((upgrade.STRATEGY_VALIDATION_MODE, True), id="strategy-mcp-enabled"),
        pytest.param((upgrade.STRATEGY_VALIDATION_MODE, False), id="strategy-mcp-disabled"),
    ],
    indirect=True,
)
@pytest.mark.parametrize("fail", [None, "verify_target", "missing_entry"])
def test_research_bot_real_transaction_preserves_mcp_and_accounts(
    real_operations, monkeypatch, fail
):
    home, state, system, make, uid = real_operations
    if fail == "missing_entry":
        original = upgrade.request_json
        monkeypatch.setattr(
            upgrade,
            "request_json",
            lambda url: {} if url.endswith("/api/research/research-bots") else original(url),
        )
    else:
        system["fail"] = fail
    gateway_before = upgrade.read_json(home / "server/resident.json")
    with BirthFence(home / "server", uid, transaction=state["transaction"]) as fence:
        result = upgrade.execute(make(fence), state)
    assert result["status"] == ("deployed" if fail is None else "rolled_back")
    expected = state["target"] if fail is None else state["previous"]
    assert system["primary"] == system["gateway"] == expected
    assert all(timeout == 120 for _, _, timeout in system["checkout_attempts"])
    assert upgrade.read_json(home / "server/resident.json") == {
        **gateway_before,
        "revision": expected,
        "binding": {**gateway_before["binding"], "revision": expected},
    }
    assert upgrade.asset_index_snapshot(home) == state["asset_index_before"]


@pytest.mark.parametrize(
    "real_operations", [upgrade.RESEARCH_BOT_MODE, upgrade.RESEARCH_BOT_V2_MODE], indirect=True
)
@pytest.mark.parametrize(
    "where,bad", [("remote", None), ("remote", 1), ("remote", False), ("local", False)]
)
def test_research_bot_requires_strict_mcp_attestation_on_both_ports(
    real_operations, monkeypatch, where, bad
):
    _home, _state, _system, make, _uid = real_operations
    ops = make(None)
    assert ops.research_bot_gateway_health(previous=True, fenced=False) is True
    if where == "local":
        original_local = upgrade.read_event_gateway_health
        monkeypatch.setattr(
            upgrade,
            "read_event_gateway_health",
            lambda config: {**original_local(config), "mcp_readonly_enabled": bad},
        )
    else:
        original_remote = upgrade.request_json
        monkeypatch.setattr(
            upgrade,
            "request_json",
            lambda url: {**original_remote(url), "mcp_readonly_enabled": bad},
        )
    with pytest.raises(upgrade.UpdateBlocked, match="research_bot_upgrade_mcp_runtime_unverified"):
        ops.research_bot_gateway_health(previous=True, fenced=False)


@pytest.mark.parametrize(
    "config,code",
    [
        ({"service_only": True}, "research_bot_upgrade_gateway_not_embedded"),
        ({"service_only": 0}, "research_bot_upgrade_gateway_execution_invalid"),
        ({"weknora_oauth_origin": None}, "research_bot_upgrade_gateway_execution_invalid"),
    ],
)
def test_research_bot_rejects_settings_that_new_gateway_would_activate(config, code):
    upgrade.verify_research_bot_execution({"mcp_readonly_enabled": True, "service_only": False})
    with pytest.raises(upgrade.UpdateBlocked, match=code):
        upgrade.verify_research_bot_execution({"mcp_readonly_enabled": True, **config})


@pytest.mark.parametrize("enabled", [True, False])
def test_storage_identity_profile_keeps_exact_gateway_setting(enabled):
    mode = "reviewed-resident-storage-identity-v1"
    assert upgrade.previous_for(mode) == upgrade.STORAGE_IDENTITY_PREVIOUS
    assert mode in upgrade.ASSET_MODES
    assert mode not in upgrade.EVENT_PRESERVATION_MODES | upgrade.TRIAL_MODES
    old = {"revision": "old", "binding": {"revision": "old"}, "mcp_readonly_enabled": enabled}
    state = {"mode": mode, "target": "new", "gateway_config": old}
    target = upgrade.gateway_configuration(state)
    assert target["mcp_readonly_enabled"] is enabled
    assert upgrade.gateway_configuration(state, previous=True) == old
    assert not upgrade.gateway_configuration_matches(
        state, {**target, "mcp_readonly_enabled": int(enabled)}, previous=False
    )


@pytest.mark.parametrize(
    "change",
    [
        "accepted",
        "baseline-extra",
        "baseline-code",
        "baseline-removed",
        "executor-extra",
        "executor-doc",
    ],
)
def test_storage_identity_review_binds_published_product(tmp_path, monkeypatch, change):
    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(tmp_path), *args], text=True
        ).strip()

    def write(name, body):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)

    git("init", "-b", "master")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    product = "app/research_web/multiuser/resident.py"
    operator_doc = "docs/research-web-gateway-upgrade.md"
    for name in (upgrade.MODULE, upgrade.TEST, product, operator_doc):
        write(name, "old")
    git("add", ".")
    git("commit", "-m", "original product base")
    original_base = git("rev-parse", "HEAD")
    write(product, "reviewed storage identity")
    write(operator_doc, "published document")
    git("add", ".")
    git("commit", "-m", "published product")
    published = git("rev-parse", "HEAD")
    git("switch", "-c", "accepted", original_base)
    write("approved_previous.py", "part of the accepted release")
    git("add", ".")
    git("commit", "-m", "accepted release")
    previous = git("rev-parse", "HEAD")
    git("merge", "--no-ff", "-m", "refresh with the accepted release", published)
    write(operator_doc, "reviewed merged documentation")
    if change == "baseline-extra":
        write("unexpected.py", "unreviewed drift")
    elif change == "baseline-code":
        write(product, "altered published code")
    elif change == "baseline-removed":
        write(product, "old")
    git("add", ".")
    git("commit", "-m", "freeze refreshed product")
    payload = git("rev-parse", "HEAD")
    monkeypatch.setattr(upgrade, "STORAGE_IDENTITY_PREVIOUS", previous, raising=False)
    monkeypatch.setattr(upgrade, "STORAGE_IDENTITY_PAYLOAD", payload, raising=False)
    monkeypatch.setattr(upgrade, "STORAGE_IDENTITY_PUBLISHED_PRODUCT", published, raising=False)
    for name in (upgrade.MODULE, upgrade.TEST, operator_doc):
        write(name, "fixed deployment operator")
    if change == "executor-extra":
        write(product, "unexpected executor product change")
    elif change == "executor-doc":
        write("docs/unrelated.md", "unrelated executor document")
    git("add", ".")
    git("commit", "-m", "versioned operator")
    target = git("rev-parse", "HEAD")
    mode = "reviewed-resident-storage-identity-v1"
    if change == "accepted":
        result = upgrade.review(tmp_path, target, mode)
        assert result == {
            "product_tree": git("rev-parse", f"{payload}^{{tree}}"),
            **{
                name: git("rev-parse", f"{target}:{name}")
                for name in (upgrade.MODULE, upgrade.TEST, operator_doc)
            },
        }
    else:
        code = (
            "storage_identity_upgrade_product_scope_changed"
            if change.startswith("baseline-")
            else "storage_identity_upgrade_payload_changed"
        )
        with pytest.raises(upgrade.UpdateBlocked, match=code):
            upgrade.review(tmp_path, target, mode)


def test_storage_identity_apply_dispatches_to_fixed_profile(tmp_path, monkeypatch):
    (tmp_path / "logs").mkdir()
    observed = []

    def operate(home, source, *, recovering, mode):
        observed.append((home, source, recovering, mode))
        return {"status": "deferred"}

    monkeypatch.setattr(upgrade, "operate", operate)
    source = tmp_path / "candidate"
    upgrade.main(
        ["apply-resident-storage-identity", "--home", str(tmp_path), "--source", str(source)]
    )
    assert observed == [(tmp_path, source, False, upgrade.STORAGE_IDENTITY_MODE)]
