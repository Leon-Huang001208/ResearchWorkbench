"""Delete exclusive old chats while preserving financial and shared artifacts."""

from test_api import isolated_keyring  # noqa: F401

from app.research_web.fingpt_retirement import retire_fingpt_history
from app.research_web.store import Store


def test_remove_chat_and_native_generation_without_backup(tmp_path):
    store = Store(tmp_path / "data")
    old = store.create("fingpt", "old confidential chat")
    claw = store.create("claw", "keep Claw")
    sid = old["id"]
    chat = store.directory(sid) / "outputs/chat.txt"
    chat.write_text("old chat")
    store.files(sid)
    assert all(isinstance(path, str) for path in old["files"].values())
    native = store.root / "runtime/home/sessions/project" / sid
    native.mkdir(parents=True)
    (native / "generation.jsonl").write_text("old native messages")
    store.data["receipts"][sid + ":one"] = {"digest": "old"}
    assert retire_fingpt_history(store) == {"deleted_chats": 1, "retained_data_contexts": 0}
    assert sid not in store.data["sessions"]
    assert claw["id"] in store.data["sessions"]
    assert not chat.exists() and not native.exists()
    assert not store.data["receipts"]


def test_keep_datahub_and_formal_report_references(tmp_path):
    store = Store(tmp_path / "data")
    old = store.create("fingpt", "old title")
    sid = old["id"]
    root = store.directory(sid)
    dataset = root / "inputs/datasets/d1/rows.json"
    dataset.parent.mkdir(parents=True)
    dataset.write_text('[{"value": 5.33}]')
    receipt = store.root / ".control/calls" / sid / "provider-call.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text('{"dataset_id":"d1","data_success":true}')
    chat = root / ".control/qa.json"
    chat.parent.mkdir()
    chat.write_text('{"messages": ["old chat"]}')
    output = root / "outputs/report.pdf"
    output.write_bytes(b"formal report")
    exclusive = root / "outputs/chat-attachment.txt"
    exclusive.write_text("private chat output")
    file_ids = {item["name"]: item["id"] for item in store.files(sid)}
    formal_id = file_ids["report.pdf"]
    assert all(isinstance(path, str) for path in old["files"].values())
    store.data["report_runs"]["formal"] = {"session_id": sid, "artifacts": [formal_id]}
    report = dict(store.data["report_runs"])
    assert retire_fingpt_history(store)["retained_data_contexts"] == 1
    assert dataset.read_text() == '[{"value": 5.33}]'
    assert receipt.read_text() == '{"dataset_id":"d1","data_success":true}'
    assert output.read_bytes() == b"formal report"
    assert not exclusive.exists()
    assert store.data["sessions"][sid]["files"] == {formal_id: "outputs/report.pdf"}
    assert not chat.exists()
    assert store.data["report_runs"] == report
    assert store.data["sessions"][sid]["data_only"] is True
    assert "old title" not in str(store.data["sessions"][sid])


def test_reviewed_cutover_deletes_before_install_and_keeps_deleted_baseline(tmp_path):
    from types import SimpleNamespace

    from app.research_web.multiuser.accounts import AccountStore
    from research_workbench_entrypoint.resident import model_provider_upgrade as upgrade

    home = tmp_path / "home"
    server = home / "server"
    AccountStore(server)
    (server / "users").mkdir()
    store = Store(home / "research-web")
    old = store.create("fingpt", "discard")
    claw = store.create("claw", "keep")
    (store.directory(old["id"]) / "outputs/chat.txt").write_text("delete")
    (store.directory(claw["id"]) / "outputs/keep.txt").write_text("keep")
    state = {"mode": upgrade.REVIEWED_MODE, "discard_fingpt_history": True}
    events = []

    def install(previous):
        assert old["id"] not in Store(store.root).data["sessions"]
        assert (store.directory(claw["id"]) / "outputs/keep.txt").read_text() == "keep"
        events.append(("install", previous))

    ops = SimpleNamespace(
        home=home,
        server=server,
        install=install,
        checkpoint=lambda state, name: events.append(("checkpoint", name)),
    )
    upgrade.Operations.action(ops, "activate_sources_and_wheel", state)
    assert state["fingpt_history_retired"][0]["deleted_chats"] == 1
    assert events == [("checkpoint", "activate_sources_and_wheel"), ("install", False)]
    baseline = state["before"]
    upgrade.Operations.action(ops, "restore_sources_and_wheel", state)
    assert state["before"] == baseline
    assert events[-1] == ("install", True)


def test_retained_data_contexts_and_external_sessions_are_not_legacy_builtin():
    from app.research_web.service import is_external_harness_row, is_legacy_builtin_session_row

    legacy_row = {"mode": "fingpt", "created": False}
    assert is_legacy_builtin_session_row(legacy_row) is True
    assert is_legacy_builtin_session_row({**legacy_row, "data_only": True}) is False
    assert is_legacy_builtin_session_row({**legacy_row, "mcp_data_grant_id": "grant"}) is False
    ext_row = {
        "mode": "fingpt",
        "session_family": "external_harness",
        "execution_engine": "external_harness",
    }
    assert is_external_harness_row(ext_row) is True
    assert is_legacy_builtin_session_row(ext_row) is False


def test_cutover_registers_native_oauth_only_in_forward_gateway_config():
    from research_workbench_entrypoint.resident import model_provider_upgrade as upgrade

    old = {
        "revision": "a" * 40,
        "binding": {"revision": "a" * 40},
        "mcp_readonly_enabled": True,
        "alphadesk_qa": True,
    }
    state = {
        "mode": upgrade.REVIEWED_MODE,
        "gateway_config": old,
        "target": "b" * 40,
        "discard_fingpt_history": True,
        "fingpt_workspace_origin": "https://rwb.tail123.ts.net:9443",
    }
    forward = upgrade.gateway_configuration(state)
    assert forward["weknora_oauth_origin"] == state["fingpt_workspace_origin"]
    assert forward["weknora_cookie_isolated"] is True
    assert forward["alphadesk_qa"] is True
    assert upgrade.gateway_configuration(state, previous=True) == old
    assert "weknora_oauth_origin" not in old


def test_rollback_never_starts_an_unperformed_chat_deletion(tmp_path):
    from types import SimpleNamespace

    from research_workbench_entrypoint.resident import model_provider_upgrade as upgrade

    store = Store(tmp_path / "data")
    old = store.create("fingpt", "not deleted")
    artifact = store.directory(old["id"]) / "outputs/chat.txt"
    artifact.write_text("untouched")
    state = {"mode": upgrade.REVIEWED_MODE, "discard_fingpt_history": True}
    calls = []
    ops = SimpleNamespace(install=lambda previous: calls.append(previous))
    upgrade.Operations.action(ops, "restore_sources_and_wheel", state)
    assert calls == [True]
    assert artifact.read_text() == "untouched"
    assert "fingpt_history_retired" not in state


def test_remove_sealed_resources_but_keep_referenced_file(tmp_path):
    store = Store(tmp_path / "data")
    old = store.create("fingpt", "discard sealed chat")
    sid = old["id"]
    root = store.directory(sid)
    sealed = root / "resources/capabilities/fund-evaluation/2/scripts"
    sealed.mkdir(parents=True)
    (sealed / "workflow.py").write_text("exclusive skill")
    formal = root / "outputs/report.pdf"
    formal.write_bytes(b"formal")
    exclusive = root / "outputs/chat.txt"
    exclusive.write_text("exclusive chat")
    ids = {item["name"]: item["id"] for item in store.files(sid)}
    store.data["report_runs"]["formal"] = {"session_id": sid, "artifacts": [ids["report.pdf"]]}
    for path in sorted((root / "resources").rglob("*"), reverse=True):
        path.chmod(0o500 if path.is_dir() else 0o400)
    (root / "resources").chmod(0o500)
    (root / "outputs").chmod(0o500)
    assert retire_fingpt_history(store) == {"deleted_chats": 1, "retained_data_contexts": 1}
    assert not (root / "resources").exists()
    assert not exclusive.exists()
    assert formal.read_bytes() == b"formal"
    assert store.data["sessions"][sid]["files"] == {ids["report.pdf"]: "outputs/report.pdf"}


def test_actual_gateway_start_publishes_forward_oauth_config_and_restores_old(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace

    from app.research_web.multiuser.resident_binding import LegacyBinding
    from research_workbench_entrypoint.resident import model_provider_upgrade as upgrade

    old = {
        "revision": "a" * 40,
        "binding": {"revision": "a" * 40, "primary_user_id": "user"},
        "mcp_readonly_enabled": True,
        "alphadesk_qa": True,
    }
    state = {
        "mode": upgrade.REVIEWED_MODE,
        "gateway_config": old,
        "target": "b" * 40,
        "discard_fingpt_history": True,
        "fingpt_workspace_origin": "https://rwb.tail123.ts.net:9443",
        "gateway_plist": str(tmp_path / "gateway.plist"),
        "transaction": "test",
    }
    binding = SimpleNamespace(
        verify=lambda: {"revision": state["target"]},
        public_config=lambda: {**old["binding"], "revision": state["target"]},
    )
    monkeypatch.setattr(LegacyBinding, "discover", lambda *args: binding)
    published = []
    monkeypatch.setattr(upgrade.c, "atomic", lambda path, config: published.append(config))
    monkeypatch.setattr(upgrade.BirthFence, "recover", lambda *args, **kwargs: None)
    monkeypatch.setattr(upgrade.g, "bootstrap", lambda path: None)
    monkeypatch.setattr(upgrade.g, "wait_health", lambda config, **kwargs: None)
    ops = SimpleNamespace(
        state=state,
        home=tmp_path,
        server=tmp_path / "server",
        fence=SimpleNamespace(release_database=lambda: None),
        begin_successor_spawn=lambda *args, **kwargs: None,
    )
    upgrade.Operations.start_gateway(ops, False)
    assert published[-1] == upgrade.gateway_configuration(state)
    assert published[-1]["weknora_oauth_origin"] == state["fingpt_workspace_origin"]
    upgrade.Operations.start_gateway(ops, True)
    assert published[-1] == old
    assert "weknora_oauth_origin" not in old


def test_purge_legacy_builtin_sessions_preserves_external_data_knowledge_and_reports(tmp_path):
    import asyncio
    import json

    from app.research_web.client import ExternalExecutionClient, ExternalHarnessRuntimeClient
    from app.research_web.service import ResearchService

    store = Store(tmp_path / "data")
    # 1. Legacy AlphaDesk & built-in DSH chat sessions -> MUST be purged
    legacy_alpha = store.create("fingpt", "old alphadesk chat")
    legacy_alpha.update(created=True, execution_engine="alphadesk")
    (store.directory(legacy_alpha["id"]) / "outputs/chat.txt").write_text("legacy qa")
    store.data["receipts"][f"{legacy_alpha['id']}:r1"] = {"status": "accepted"}

    legacy_dsh = store.create("claw", "old builtin dsh")
    legacy_dsh.update(created=True, execution_engine="dsh")
    (store.directory(legacy_dsh["id"]) / "outputs/dsh.txt").write_text("legacy dsh")

    # 2. External harness session -> MUST be 100% preserved
    ext = store.create("fingpt", "external codex session")
    ext.update(
        created=True,
        session_family="external_harness",
        execution_engine="external_harness",
        harness_id="builtin-codex",
    )
    ext_ledger = store.directory(ext["id"]) / "fingpt_harness_ledger.json"
    ext_ledger.write_text(json.dumps({"messages": [{"role": "user", "text": "keep me"}]}))

    # 3. data_only and mcp_data_grant_id rows -> MUST be 100% preserved
    data_only = store.create("fingpt", "retained data")
    data_only["data_only"] = True
    mcp_grant = store.create("fingpt", "mcp data grant")
    mcp_grant["mcp_data_grant_id"] = "grant-1"

    # 4. Private knowledge base & report library dirs -> MUST be 100% preserved
    kb_file = store.root / "knowledge" / "doc.md"
    kb_file.parent.mkdir(parents=True)
    kb_file.write_text("private kb")
    report_file = store.root / "report-workflows" / "report.md"
    report_file.parent.mkdir(parents=True)
    report_file.write_text("formal report")

    # 5. Orphan legacy dir vs orphan external harness dir under sessions/
    orphan_legacy = store.root / "sessions" / "orphan-legacy-0001"
    (orphan_legacy / ".control").mkdir(parents=True)
    (orphan_legacy / ".control" / "qa.json").write_text("{}")

    orphan_ext = store.root / "sessions" / "orphan-ext-0002"
    orphan_ext.mkdir(parents=True)
    (orphan_ext / "fingpt_harness_ledger.json").write_text("{}")

    store.save()

    # Service-only mode must NEVER purge or mutate
    ro_service = ResearchService(ExternalExecutionClient(), store)
    assert ro_service.purge_legacy_builtin_sessions() == {
        "deleted_sessions": 0,
        "deleted_orphan_dirs": 0,
    }
    assert legacy_alpha["id"] in store.data["sessions"]

    # Local primary external harness mode purges ONLY legacy built-in sessions & legacy orphans
    service = ResearchService(ExternalHarnessRuntimeClient(), store)
    assert service.service_only is False
    result = service.purge_legacy_builtin_sessions()
    assert result == {"deleted_sessions": 2, "deleted_orphan_dirs": 1}

    # Purged items are gone
    assert legacy_alpha["id"] not in store.data["sessions"]
    assert legacy_dsh["id"] not in store.data["sessions"]
    assert not (store.root / "sessions" / legacy_alpha["id"]).exists()
    assert not (store.root / "sessions" / legacy_dsh["id"]).exists()
    assert not orphan_legacy.exists()
    assert f"{legacy_alpha['id']}:r1" not in store.data["receipts"]

    # Preserved items are 100% intact
    assert ext["id"] in store.data["sessions"]
    assert ext_ledger.exists() and "keep me" in ext_ledger.read_text()
    assert data_only["id"] in store.data["sessions"]
    assert mcp_grant["id"] in store.data["sessions"]
    assert orphan_ext.exists() and (orphan_ext / "fingpt_harness_ledger.json").exists()
    assert kb_file.read_text() == "private kb"
    assert report_file.read_text() == "formal report"

    # Idempotent second call
    assert service.purge_legacy_builtin_sessions() == {
        "deleted_sessions": 0,
        "deleted_orphan_dirs": 0,
    }

    # Verify pure-external runtime() contract without 3081 DSH
    rt = asyncio.run(service.runtime())
    assert rt["execution_mode"] == "external_harness"
    assert rt["execution_engine"] == "external_harness"
    assert rt["connected"] is True
    assert rt["health_check_passed"] is True
    assert rt["owned_runtime"] is False
    assert rt["legacy_engines_enabled"] is False

    ro_rt = asyncio.run(ro_service.runtime())
    assert ro_rt["execution_mode"] == "external"
    assert ro_rt["connected"] is False
    assert ro_rt["health_check_passed"] is True
    assert ro_rt["code"] == "embedded_research_disabled"
