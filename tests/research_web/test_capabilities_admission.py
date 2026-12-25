"""Package selection, immutable resources and native activity serialization."""

import asyncio
import hashlib
import json
import os
import re
import sys
import time
import zipfile
from functools import partial

import pytest
from test_api import NativeFixture, isolated_keyring  # noqa: F401
from test_capabilities import api as api_fixture
from test_capabilities import candidate, create

from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.capabilities.models import CapabilityError, Metadata, Step
from app.research_web.service import ResearchService
from app.research_web.store import Store
from core.observability import get_logger

api = api_fixture
log = get_logger(__name__)


def test_pre_capability_receipt_still_replays_without_model(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    old_payload = {"text": "既有问题", "attachments": [], "skill": None, "expected_formats": []}
    digest = hashlib.sha256(json.dumps(old_payload, sort_keys=True).encode()).hexdigest()
    service.store.reserve(sid, "legacy-receipt", digest)
    service.store.receipt(sid, "legacy-receipt", "accepted")
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "既有问题"},
        headers={"Idempotency-Key": "legacy-receipt"},
    )
    assert response.status_code == 202
    assert not any(method == "session.prompt" for method, _ in native.calls)


def test_new_messages_accept_brand_neutral_data_tools_and_reject_unknown_tools(api):
    client, _native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    accepted = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "读取基金资料", "tool_ids": ["get_fund_detail"]},
        headers={"Idempotency-Key": "brand-neutral-data-tool"},
    )
    assert accepted.status_code == 202

    for bad_tool, key in (
        ("datahub_get_fund_data", "legacy-datahub-tool"),
        ("removed_product_tool", "legacy-data-tool"),
    ):
        legacy_sid = client.post("/api/research/sessions", json={}).json()["id"]
        rejected = client.post(
            f"/api/research/sessions/{legacy_sid}/messages",
            json={"text": "未知入口", "tool_ids": [bad_tool]},
            headers={"Idempotency-Key": key},
        )
        assert rejected.status_code == 422
        assert rejected.json()["error"]["code"] == "tool_unavailable"

    # Existing persisted receipt with legacy datahub_* tool_ids still replays idempotently.
    replay_sid = client.post("/api/research/sessions", json={}).json()["id"]
    old_payload = {
        "text": "历史基金研究",
        "attachments": [],
        "skill": None,
        "expected_formats": [],
        "capability": None,
        "tool_ids": ["datahub_get_fund_data"],
        "methods": [],
        "tabbit_tabs": [],
        "tabbit_live_confirmed": False,
    }
    digest = hashlib.sha256(json.dumps(old_payload, sort_keys=True).encode()).hexdigest()
    service.store.reserve(replay_sid, "legacy-tool-replay", digest)
    service.store.receipt(replay_sid, "legacy-tool-replay", "accepted")
    replayed = client.post(
        f"/api/research/sessions/{replay_sid}/messages",
        json={"text": "历史基金研究", "tool_ids": ["datahub_get_fund_data"]},
        headers={"Idempotency-Key": "legacy-tool-replay"},
    )
    assert replayed.status_code == 202


def discovery(native, service):
    original = native.rpc

    async def rpc(method, payload):
        if method == "skill.list":
            return {
                "skills": [
                    {"name": row["native_name"]}
                    for row in service.capabilities.list()["items"]
                    if row["enabled"]
                ]
            }
        return await original(method, payload)

    native.rpc = rpc


@pytest.mark.parametrize(
    ("cid", "question", "case_text"),
    [
        ("warren-buffett-perspective", "用 Buffett 的方法分析护城河", "喜诗糖果"),
        ("william-oneil-perspective", "用 CAN SLIM 判断突破", "C10"),
    ],
)
def test_builtin_investor_skills_publish_and_read_frozen_casebook(api, cid, question, case_text):
    client, native, service = api
    rows = client.get("/api/research/capabilities?kind=skill").json()["items"]
    investors = [row for row in rows if row["category"].startswith("投资大师 · ")]
    assert sum(row["category"] == "投资大师 · 国内" for row in investors) == 9
    assert sum(row["category"] == "投资大师 · 国外" for row in investors) == 24
    for row in investors:
        assert row["enabled"] and row["version"] == 1 and row["readiness"]["admitted"]
        version = service.capabilities.version_path(row["id"], 1)
        assert (version / "references/casebook.md").stat().st_size > 1000
        assert (version / "references/voice.md").read_text(encoding="utf-8").startswith("# ")

    sid = client.post("/api/research/sessions", json={}).json()["id"]
    discovery(native, service)
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": question, "capability_id": cid, "capability_version": 1},
        headers={"Idempotency-Key": "investor-perspective"},
    )
    assert response.status_code == 202, response.text
    selection = service.store.receipt(sid, "investor-perspective")["capability"]
    assert selection["native_name"] == cid
    prompt = next(payload for method, payload in native.calls if method == "session.prompt")
    assert prompt["content"][0]["text"].startswith(f"/{cid} ")
    assert service.native_admission(sid, cid, tool_name="skill", loaded=True)["admitted"]
    scope = service.native_admission(sid, tool_name="research_run_script")
    resource_path = selection["resource_path"]
    assert scope["admitted"] and resource_path in scope["read_paths"]
    session_root = service.store.directory(sid)
    casebook = session_root / resource_path / "references/casebook.md"
    assert case_text in casebook.read_text(encoding="utf-8")
    if cid == "william-oneil-perspective":
        assert "规则口径" in casebook.with_name("primary-evidence.md").read_text(encoding="utf-8")

    if sys.platform == "darwin":
        from pathlib import Path

        from app.research_web.sandbox import SandboxConfig, run_script

        code = (
            "from pathlib import Path\n"
            f"casebook = Path({str(casebook.relative_to(session_root))!r}).read_text(encoding='utf-8')\n"
            f"print(next(line for line in casebook.splitlines() if {case_text!r} in line))"
        )
        result = run_script(
            SandboxConfig(service.store.root, Path(sys.executable)),
            session_root,
            code,
            read_paths=scope["read_paths"],
        )
        assert result.status == "completed", result
        assert case_text in result.stdout


def test_market_analysis_skills_publish_independently_and_freeze_game_models(api):
    client, native, service = api
    ids = {
        "crowd-psychology-analysis",
        "behavioral-finance-analysis",
        "market-game-theory",
        "market-microstructure-analysis",
        "flows-positioning-analysis",
        "expectation-gap-analysis",
        "political-policy-analysis",
        "cross-market-comparison",
    }
    rows = client.get("/api/research/capabilities?kind=skill").json()["items"]
    published = {row["id"]: row for row in rows if row["id"] in ids}
    assert set(published) == ids
    for cid, row in published.items():
        assert row["enabled"] and row["version"] == 1 and row["readiness"]["admitted"]
        path = service.capabilities.version_path(cid, 1) / "references/evidence-protocol.md"
        assert path.is_file()

    cid = "market-game-theory"
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    discovery(native, service)
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={
            "text": "基金抢先减仓是否构成囚徒困境？",
            "capability_id": cid,
            "capability_version": 1,
        },
        headers={"Idempotency-Key": "market-game-theory"},
    )
    assert response.status_code == 202, response.text
    selection = service.store.receipt(sid, cid)["capability"]
    assert selection["native_name"] == cid
    assert service.native_admission(sid, cid, tool_name="skill", loaded=True)["admitted"]
    model_card = service.store.directory(sid) / selection["resource_path"] / "references/models.md"
    content = model_card.read_text(encoding="utf-8")
    for label in ("纳什均衡", "占优策略", "囚徒困境", "智猪博弈"):
        assert label in content


def test_user_selected_method_is_version_locked_and_recorded_without_new_authority(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    discovery(native, service)
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "核对事实", "method_ids": ["fact-checking"]},
        headers={"Idempotency-Key": "method-selection"},
    )
    assert response.status_code == 202, response.text
    methods = service.store.receipt(sid, "method-selection")["methods"]
    assert [(row["method_id"], row["version"], row["source"]) for row in methods] == [
        ("fact-checking", "1.0.0", "user-selected")
    ]
    prompt = next(payload for method, payload in native.calls if method == "session.prompt")
    text = prompt["content"][0]["text"]
    assert "rwb_record_method_use" in text
    assert "fact-checking" in text
    assert "用户选择的研究工具意图" not in text

    other = client.post("/api/research/sessions", json={}).json()["id"]
    invalid = client.post(
        f"/api/research/sessions/{other}/messages",
        json={"text": "核对事实", "method_ids": ["unknown-method"]},
        headers={"Idempotency-Key": "method-invalid"},
    )
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "method_unavailable"


@pytest.mark.parametrize("formats,required", [(None, ["md"]), ([], []), (["html"], ["html"])])
def test_selected_version_snapshot_formats_and_receipt(api, formats, required):
    client, native, service = api
    row = create(client)
    cid = row["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    discovery(native, service)
    payload = {
        "text": "开展研究",
        "capability_id": cid,
        "capability_version": 1,
        "tool_ids": ["research_run_script"],
    }
    if formats is not None:
        payload["expected_formats"] = formats
    result = client.post(
        f"/api/research/sessions/{sid}/messages",
        json=payload,
        headers={"Idempotency-Key": "capability-request"},
    )
    assert result.status_code == 202, result.text
    receipt = service.store.receipt(sid, "capability-request")
    assert receipt["delivery"]["required_formats"] == required
    selected = receipt["capability"]
    file = service.store.directory(sid) / selected["resource_path"] / "templates/report.md"
    assert file.read_text() == "# 研究报告"
    assert file.stat().st_mode & 0o222 == 0
    prompt = next(value for method, value in native.calls if method == "session.prompt")["content"][
        0
    ]["text"]
    assert prompt.startswith(f"/{selected['native_name']} ")
    assert selected["resource_path"] in prompt
    detail = client.get(f"/api/research/sessions/{sid}").json()
    assert detail["capability"]["version"] == 1


def test_cross_session_snapshot_and_disabled_idempotency(api):
    client, native, service = api
    row = create(client)
    cid = row["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    discovery(native, service)
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    other = client.post("/api/research/sessions", json={}).json()["id"]
    payload = {
        "text": "问题",
        "capability_id": cid,
        "capability_version": 1,
        "expected_formats": [],
    }
    endpoint = f"/api/research/sessions/{sid}/messages"
    assert (
        client.post(endpoint, json=payload, headers={"Idempotency-Key": "old-request"}).status_code
        == 202
    )
    selected = service.store.receipt(sid, "old-request")["capability"]
    assert not (service.store.directory(other) / selected["resource_path"]).exists()
    # Simulate a later successfully completed turn and a management disable.
    service.capabilities.transition(cid, "disable")
    assert (
        client.post(endpoint, json=payload, headers={"Idempotency-Key": "old-request"}).status_code
        == 202
    )
    assert (
        client.post(
            endpoint.replace(sid, other), json=payload, headers={"Idempotency-Key": "new-request"}
        ).status_code
        == 409
    )
    assert (service.store.directory(sid) / selected["resource_path"] / "SKILL.md").is_file()


@pytest.mark.parametrize("state", ["parent", "child", "diagnostic", "disconnected", "unknown"])
def test_mutations_block_on_parent_child_uncertain_but_draft_is_retained(api, state):
    client, native, service = api
    row = create(client)
    cid = row["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    original = native.rpc

    async def rpc(method, payload):
        if method == "session.list" and state == "parent":
            return {"items": [{"sessionId": sid, "running": True}]}
        if method == "subagent.list" and state in {"child", "diagnostic"}:
            return {
                "entries": [
                    {
                        "id": "child",
                        "kind": "child" if state == "child" else "diagnostic",
                        "activity": "running",
                    }
                ]
            }
        return await original(method, payload)

    native.rpc = rpc
    if state == "disconnected":
        service.connected.clear()
    if state == "unknown":
        service.store.reserve(sid, "unknown", "digest")
    changed = candidate()
    changed["instructions"] += "\n待发布新指令。"
    base = f"/api/research/capabilities/{cid}"
    assert client.patch(base + "/draft", json=changed).status_code == 200
    for action in ("publish", "disable", "enable", "rollback"):
        response = client.post(
            base + "/" + action, json={"version": 1} if action == "rollback" else None
        )
        assert response.status_code == 409, response.text
    assert client.get(base).json()["draft"]["instructions"] == changed["instructions"]


@pytest.mark.asyncio
async def test_send_and_publication_use_same_mutex(tmp_path, monkeypatch):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    service.connected = {"mux", "host"}
    row = service.capabilities.create(candidate())
    cid = row["id"]
    await service.change_capability(cid, "publish")
    sid = (await service.create())["id"]
    discovery(native, service)
    original = native.rpc
    entered, release = asyncio.Event(), asyncio.Event()
    snapshot_complete = False
    snapshot_catalog = service.capabilities.snapshot_catalog

    def observe_snapshot(root):
        nonlocal snapshot_complete
        start = time.monotonic()
        result = snapshot_catalog(root)
        log.info("mutex_test_real_snapshot_complete", seconds=time.monotonic() - start)
        snapshot_complete = True
        return result

    monkeypatch.setattr(service.capabilities, "snapshot_catalog", observe_snapshot)

    async def rpc(method, payload):
        if method == "session.prompt":
            entered.set()
            await release.wait()
        return await original(method, payload)

    native.rpc = rpc
    sending = asyncio.create_task(
        service.send(
            sid, "研究", "race-request", formats=[], capability_id=cid, capability_version=1
        )
    )
    # Only the Native prompt is a synchronization barrier. Catalog I/O and
    # admission share a deadlock guard, without a separate scheduling deadline.
    prompt = asyncio.create_task(entered.wait())
    try:
        completed, _ = await asyncio.wait(
            {prompt, sending}, timeout=60, return_when=asyncio.FIRST_COMPLETED
        )
        if sending in completed:
            await sending  # Propagate admission failures immediately.
            pytest.fail("send returned before the Native prompt barrier")
        assert prompt in completed, f"Native prompt stalled ({snapshot_complete=})"
        assert snapshot_complete, "Native prompt preceded the real catalog snapshot"
        assert service.lock.locked()
        changing = asyncio.create_task(service.change_capability(cid, "disable"))
        await asyncio.sleep(0)
        assert not changing.done()
        release.set()
        await sending
        with pytest.raises(CapabilityError, match="尚未确认"):
            await changing
        assert service.capabilities.row(cid)["status"] == "enabled"
    finally:
        release.set()
        if not prompt.done():
            prompt.cancel()
            with pytest.raises(asyncio.CancelledError):
                await prompt
        if not sending.done():
            await asyncio.wait_for(sending, 15)


def test_publication_io_failure_keeps_old_mapping_or_blocks(api, monkeypatch):
    client, _, service = api
    row = create(client)
    cid = row["id"]
    base = f"/api/research/capabilities/{cid}"
    first = client.post(base + "/publish").json()
    client.patch(base + "/draft", json=candidate())
    original = os.replace

    def denied(source, destination):
        if str(destination).endswith(f"rwb-{cid}-v2"):
            raise OSError("simulated native rename failure")
        return original(source, destination)

    monkeypatch.setattr(os, "replace", denied)
    assert client.post(base + "/publish").status_code == 503
    assert (service.capabilities.native_root / first["native_name"] / "SKILL.md").is_file()
    assert service.capabilities.row(cid)["version"] == 1
    assert service.capabilities.row(cid)["has_draft"]
    restored = CapabilityCatalog(service.store.root)
    assert restored.row(cid)["version"] == 1 or restored.data["pending"]


def test_creation_session_actual_artifacts_to_draft_no_auto_execute(api):
    client, native, service = api
    created = client.post(
        "/api/research/capabilities/creation-sessions",
        json={"kind": "skill", "goal": "研究上传资料"},
    )
    assert created.status_code == 201, created.text
    assert not created.json()["auto_submitted"] and not created.json()["auto_published"]
    assert not any(method == "session.prompt" for method, _ in native.calls)
    sid = created.json()["id"]
    assert client.get(f"/api/research/sessions/{sid}").json()["purpose"] == "capability_creation"
    output = service.store.directory(sid) / "outputs"
    (output / "SKILL.md").write_text(candidate()["instructions"])
    (output / "capability.json").write_text(json.dumps(candidate()["metadata"]))
    fid = next(f["id"] for f in service.store.files(sid) if f["name"] == "SKILL.md")
    response = client.post(
        "/api/research/capabilities/from-artifact", json={"session_id": sid, "file_id": fid}
    )
    assert response.status_code == 201, response.text
    assert response.json()["source"] == "conversation" and response.json()["status"] == "draft"
    assert response.json()["version"] is None
    assert response.json()["origin"]["session_id"] == sid
    other = client.post("/api/research/sessions", json={}).json()["id"]
    assert (
        client.post(
            "/api/research/capabilities/from-artifact", json={"session_id": other, "file_id": fid}
        ).status_code
        == 409
    )


def test_tampered_version_resource_refuses_snapshot(api):
    client, native, service = api
    row = create(client)
    cid = row["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    source = service.capabilities.version_path(cid, 1) / "templates/report.md"
    source.chmod(0o600)
    source.write_text("tampered")
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    discovery(native, service)
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "研究", "capability_id": cid, "capability_version": 1},
        headers={"Idempotency-Key": "tampered-version"},
    )
    assert response.status_code == 503
    assert not any(method == "session.prompt" for method, _ in native.calls)


def test_native_auto_skill_resources_are_snapshotted_before_plain_send(api):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    result = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "解读我的资料"},
        headers={"Idempotency-Key": "native-auto-skill"},
    )
    assert result.status_code == 202
    root = service.store.directory(sid)
    assert (root / "resources/capabilities/document-reading/1/templates/report.md").is_file()
    catalog = service.store.receipt(sid, "native-auto-skill")["capability_catalog"]
    original_nonpack = {
        "document-reading",
        "company-research",
        "industry-research",
        "fund-evaluation",
        "market-commentary",
        "factor-database-research",
        "sell-side-report-reader",
        "finance-news-event-research",
        "industry-chain-research",
        "earnings-consensus-research",
        "macro-asset-research",
        "framework-research",
        "market-commentary-workflow",
        "fund-research-workflow",
        "company-research-workflow",
        "report-production-workflow",
        "socratic-clarification",
        "dual-layer-explanation",
        "reverse-engineering",
        "horizontal-vertical-analysis",
        "fact-checking",
        "expert-perspectives",
        "first-principles",
        "cross-domain-transfer",
        "steelman-comparison",
        "minimal-experiment",
    }
    owned = {"owned-company-evidence", "owned-news-evidence", "owned-research-prep"}
    assert len(original_nonpack) == 26
    actual_nonpack = {row["id"] for row in catalog if not row["id"].startswith("research-pack-")}
    investors = {
        row["id"]
        for row in service.capabilities.list("skill")["items"]
        if row["category"].startswith("投资大师 · ")
    }
    market_analysis = {
        "crowd-psychology-analysis",
        "behavioral-finance-analysis",
        "market-game-theory",
        "market-microstructure-analysis",
        "flows-positioning-analysis",
        "expectation-gap-analysis",
        "political-policy-analysis",
        "cross-market-comparison",
        "stock-resonance-analysis",
        "multifactor-rotation-framework",
    }
    industry_agent_skills = {
        "tech-capex-cycle",
        "manufacturing-capacity-cycle",
        "consumer-channel-pricing",
        "healthcare-pipeline-catalysts",
        "commodity-supply-demand-curve",
        "financials-nim-asset-quality",
    }
    from app.research_web.capabilities.institute import (
        ATOMIC_INSTITUTE_SLUGS,
        EMPIRICAL_INSTITUTE_SLUGS,
    )
    from app.research_web.capabilities.seeds import PROMOTED_DATAHUB_SKILLS

    assert len(investors) == 33
    assert actual_nonpack == (
        original_nonpack
        | owned
        | investors
        | market_analysis
        | set(PROMOTED_DATAHUB_SKILLS)
        | industry_agent_skills
        | set(EMPIRICAL_INSTITUTE_SLUGS)
        | set(ATOMIC_INSTITUTE_SLUGS)
    )
    for cid in market_analysis:
        assert (root / "resources/capabilities" / cid / "1/SKILL.md").is_file()
    for cid in investors:
        assert (root / "resources/capabilities" / cid / "1/references/casebook.md").is_file()
    for row in catalog:
        if row["id"] not in owned:
            continue
        assert row["version"] == 1
        assert row["native_name"] == row["id"]
        version = service.capabilities.row(row["id"])["versions"]["1"]
        assert version["metadata"]["required_tools"] == [
            "research_read_source",
            "research_run_script",
            "research_check_quality",
        ]
        folder = root / row["resource_path"]
        assert hashlib.sha256((folder / "SKILL.md").read_bytes()).hexdigest() == row["sha256"]
        for resource in version["files"]:
            assert (
                hashlib.sha256((folder / resource["path"]).read_bytes()).hexdigest()
                == resource["sha256"]
            )
    assert {row["id"] for row in catalog if row["id"].startswith("research-pack-")} == {
        "research-pack-position-risk",
        "research-pack-expectation-gap",
        "research-pack-short-sentiment",
        "research-pack-research-prep",
        "research-pack-event-review",
        "research-pack-global-opinion",
        "research-pack-valuation-check",
        "research-pack-ownership-structure",
        "research-pack-earnings-preview",
    }
    capability_ids = {row["id"] for row in catalog}
    assert {
        "finance-news-event-research",
        "industry-chain-research",
        "earnings-consensus-research",
        "macro-asset-research",
        "sell-side-report-reader",
    } <= capability_ids
    from app.research_web.capabilities.seeds import RECEIPT_GATED_SKILLS

    assert set(RECEIPT_GATED_SKILLS).isdisjoint(capability_ids)
    assert "factor-database-research" in capability_ids
    assert "report-production-workflow" in capability_ids


def test_creation_zip_is_scoped_downloadable_and_importable(api):
    client, _, service = api
    sid = client.post(
        "/api/research/capabilities/creation-sessions", json={"goal": "生成候选包"}
    ).json()["id"]
    output = service.store.directory(sid) / "outputs" / "candidate.zip"
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr("SKILL.md", candidate()["instructions"])
        archive.writestr("capability.json", json.dumps(candidate()["metadata"]))
    files = client.get(f"/api/research/sessions/{sid}/files").json()["items"]
    assert len(files) == 1 and files[0]["name"] == "candidate.zip"
    result = client.post(
        "/api/research/capabilities/from-artifact",
        json={"session_id": sid, "file_id": files[0]["id"]},
    )
    assert result.status_code == 201 and result.json()["status"] == "draft"
    other = client.post("/api/research/sessions", json={}).json()["id"]
    (service.store.directory(other) / "outputs" / "candidate.zip").write_bytes(output.read_bytes())
    assert client.get(f"/api/research/sessions/{other}/files").json()["items"] == []


def creation_artifacts(api, kind="skill"):
    client, _, service = api
    created = client.post(
        "/api/research/capabilities/creation-sessions", json={"kind": kind, "goal": "生成候选包"}
    ).json()
    sid = created["id"]
    output = service.store.directory(sid) / "outputs"
    (output / "SKILL.md").write_text(candidate()["instructions"])
    (output / "capability.json").write_text(json.dumps(candidate()["metadata"]))
    return sid, output


@pytest.mark.parametrize("companion", ["capability.json", "workflow.json"])
@pytest.mark.parametrize("change", ["rename", "delete"])
def test_artifact_import_uses_current_companions_not_historical_index(api, companion, change):
    client, _, service = api
    sid, output = creation_artifacts(api)
    if companion == "workflow.json":
        (output / companion).write_text('{"steps":[{"title":"旧参考","instruction":"旧版本"}]}')
    inventory = service.store.files(sid)
    fid = next(file["id"] for file in inventory if file["name"] == "SKILL.md")
    old_id = next(file["id"] for file in inventory if file["name"] == companion)
    if change == "rename":
        (output / companion).rename(output / "draft-reference.json")
    else:
        (output / companion).unlink()
    result = client.post(
        "/api/research/capabilities/from-artifact", json={"session_id": sid, "file_id": fid}
    )
    assert result.status_code == 201, result.text
    assert result.json()["kind"] == "skill"
    assert result.json()["status"] == ("invalid" if companion == "capability.json" else "draft")
    if companion == "capability.json":
        assert (
            client.post(f"/api/research/capabilities/{result.json()['id']}/publish").status_code
            == 422
        )
    assert service.store.session(sid)["files"][old_id] == f"outputs/{companion}"
    if change == "rename":
        assert (output / "draft-reference.json").is_file()


@pytest.mark.parametrize(
    "content", ['{"steps":[{"title":"研究","instruction":"核实材料"}]}', "not json"]
)
def test_artifact_import_checks_current_workflow_companion(api, content):
    client, _, service = api
    sid, output = creation_artifacts(api, "workflow")
    (output / "workflow.json").write_text(content)
    fid = next(file["id"] for file in service.store.files(sid) if file["name"] == "SKILL.md")
    response = client.post(
        "/api/research/capabilities/from-artifact", json={"session_id": sid, "file_id": fid}
    )
    if content == "not json":
        assert response.status_code in {201, 422}, response.text
        if response.status_code == 201:
            assert response.json()["status"] == "invalid"
    else:
        assert response.status_code == 201 and response.json()["kind"] == "workflow"
        assert response.json()["status"] == "draft"
        assert response.json()["draft"]["steps"][0]["title"] == "研究"


@pytest.mark.parametrize("companion_name", ["capability.json", "workflow.json"])
@pytest.mark.parametrize("unsafe", ["symlink", "directory", "hardlink", "vanish_on_read"])
def test_current_unsafe_or_racing_companion_is_not_silently_ignored(
    api, monkeypatch, unsafe, companion_name
):
    client, _, service = api
    sid, output = creation_artifacts(api)
    if companion_name == "workflow.json":
        (output / companion_name).write_text('{"steps":[{"title":"研究","instruction":"核实"}]}')
    inventory = service.store.files(sid)
    fid = next(file["id"] for file in inventory if file["name"] == "SKILL.md")
    companion_id = next(file["id"] for file in inventory if file["name"] == companion_name)
    companion = output / companion_name
    if unsafe != "vanish_on_read":
        companion.rename(output / "reference.json")
        if unsafe == "symlink":
            companion.symlink_to(output / "reference.json")
        elif unsafe == "directory":
            companion.mkdir()
        else:
            os.link(output / "reference.json", companion)
    else:
        real_open = service.store.open_file

        def open_after_removal(session_id, file_id):
            if file_id == companion_id:
                companion.unlink()
            return real_open(session_id, file_id)

        monkeypatch.setattr(service.store, "open_file", open_after_removal)
    before = len(service.capabilities.list()["items"])
    result = client.post(
        "/api/research/capabilities/from-artifact", json={"session_id": sid, "file_id": fid}
    )
    assert result.status_code == 400, result.text
    assert len(service.capabilities.list()["items"]) == before
    assert service.store.session(sid)["files"][companion_id] == f"outputs/{companion_name}"


@pytest.mark.parametrize("kind", ["skill", "workflow"])
@pytest.mark.parametrize("zip_package", [False, True])
def test_creation_kind_conflict_is_explicit_without_rewriting_candidate(api, kind, zip_package):
    client, _, service = api
    sid, output = creation_artifacts(api, kind)
    if kind == "skill":
        (output / "workflow.json").write_text('{"steps":[{"title":"研究","instruction":"核实"}]}')
    selected = "SKILL.md"
    if zip_package:
        selected = "candidate.zip"
        with zipfile.ZipFile(output / selected, "w") as archive:
            for path in output.glob("*.json"):
                archive.write(path, path.name)
            archive.write(output / "SKILL.md", "SKILL.md")
    fid = next(file["id"] for file in service.store.files(sid) if file["name"] == selected)
    before = len(service.capabilities.list()["items"])
    response = client.post(
        "/api/research/capabilities/from-artifact", json={"session_id": sid, "file_id": fid}
    )
    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"] == "creation_kind_conflict"
    assert (output / selected).is_file()
    assert len(service.capabilities.list()["items"]) == before
    if zip_package and kind == "skill":
        manual = client.post(
            "/api/research/capabilities/import",
            files={"file": ("candidate.zip", (output / selected).read_bytes())},
        )
        assert manual.status_code == 201 and manual.json()["kind"] == "workflow"


def test_explicit_skill_zip_does_not_bundle_other_session_workflow_reference(api):
    client, _, service = api
    sid, output = creation_artifacts(api)
    (output / "workflow.json").write_text('{"steps":[{"title":"参考","instruction":"不属于ZIP"}]}')
    with zipfile.ZipFile(output / "candidate.zip", "w") as archive:
        archive.write(output / "SKILL.md", "SKILL.md")
        archive.write(output / "capability.json", "capability.json")
    fid = next(file["id"] for file in service.store.files(sid) if file["name"] == "candidate.zip")
    result = client.post(
        "/api/research/capabilities/from-artifact", json={"session_id": sid, "file_id": fid}
    )
    assert result.status_code == 201 and result.json()["kind"] == "skill"
    assert result.json()["status"] == "draft" and (output / "workflow.json").is_file()


@pytest.mark.parametrize("kind", ["skill", "workflow"])
def test_creation_prompt_declares_actual_schema_without_automatic_execution(api, kind):
    client, native, _ = api
    result = client.post(
        "/api/research/capabilities/creation-sessions",
        json={"kind": kind, "goal": "仅生成Markdown报告"},
    ).json()
    prompt = result["draft"]
    schemas = [json.loads(block) for block in re.findall(r"```json\n(.*?)\n```", prompt, re.DOTALL)]
    assert schemas, "创建提示缺少声明模型的 JSON schema"
    assert schemas[0] == Metadata.model_json_schema()
    assert "text/file/date/number" in prompt and "list[number]" in prompt
    assert "只列目标需要的格式" in prompt and "不要全选" in prompt
    assert "标准库" in prompt and "dependencies=[]" in prompt
    assert "outputs 已存在" in prompt and "不要探测宿主 cwd" in prompt
    assert "不添加未声明字段" in prompt
    if kind == "workflow":
        assert schemas[1] == Step.model_json_schema() and "workflow.json" in prompt
    else:
        assert len(schemas) == 1 and "workflow.json" not in prompt
    assert not result["auto_submitted"] and not result["auto_published"]
    assert not any(method == "session.prompt" for method, _ in native.calls)


@pytest.mark.parametrize("change", ["rename", "symlink"])
def test_selected_artifact_must_still_belong_to_current_safe_inventory(api, change):
    client, _, service = api
    sid, output = creation_artifacts(api)
    fid = next(file["id"] for file in service.store.files(sid) if file["name"] == "SKILL.md")
    (output / "SKILL.md").rename(output / "reference.md")
    if change == "symlink":
        (output / "SKILL.md").symlink_to(output / "reference.md")
    response = client.post(
        "/api/research/capabilities/from-artifact", json={"session_id": sid, "file_id": fid}
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "artifact_not_output"
    assert service.store.session(sid)["files"][fid] == "outputs/SKILL.md"


def test_declared_hard_data_dependency_blocks_before_native_prompt(api, monkeypatch):
    client, native, service = api
    value = candidate()
    value["metadata"]["required_tools"].append("get_fund_detail")
    value["metadata"]["data_requirements"] = [{"capability": "fund_data", "dataset": "fund_nav"}]
    cid = create(client, value)["id"]
    assert client.post(f"/api/research/capabilities/{cid}/publish").status_code == 200
    discovery(native, service)
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    monkeypatch.setattr(
        service.datahub,
        "catalog",
        lambda: {
            "sources": [],
            "bindings": [],
            "capabilities": [{"tool_id": "get_fund_detail", "callable_source_count": 0}],
        },
    )
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "开展声明范围内研究", "capability_id": cid, "expected_formats": []},
        headers={"Idempotency-Key": "data-hard-block-before-inference"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "capability_data_unavailable"
    assert not any(method == "session.prompt" for method, _ in native.calls)
    assert f"{sid}:data-hard-block-before-inference" not in service.store.data["receipts"]


def test_declared_optional_data_scope_is_saved_and_unknown_model_tools_block(api, monkeypatch):
    client, native, service = api
    value = candidate()
    value["metadata"]["data_requirements"] = [
        {
            "capability": "financials",
            "required": False,
            "dataset": "financials",
            "omit_sections": ["专业财务量化章节"],
        }
    ]
    cid = create(client, value)["id"]
    assert client.post(f"/api/research/capabilities/{cid}/publish").status_code == 200
    discovery(native, service)
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    monkeypatch.setattr(
        service.datahub,
        "catalog",
        lambda: {
            "sources": [],
            "bindings": [],
            "capabilities": [{"tool_id": "get_stock_financials", "callable_source_count": 0}],
        },
    )
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "只做允许的有限研究", "capability_id": cid, "expected_formats": []},
        headers={"Idempotency-Key": "data-optional-limited"},
    )
    assert response.status_code == 202, response.text
    scope = service.store.receipt(sid, "data-optional-limited")["capability_readiness"]
    assert scope["status"] == "limited"
    assert scope["omitted_sections"] == ["专业财务量化章节"]
    service.default_model = {"provider": "deepseek-official", "model": "fixture-text-only"}
    other = client.post("/api/research/sessions", json={}).json()["id"]
    rejected = client.post(
        f"/api/research/sessions/{other}/messages",
        json={"text": "需要工具的任务", "capability_id": cid, "expected_formats": []},
        headers={"Idempotency-Key": "unknown-model-tool-capability"},
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "model_tool_capability_unverified"


def _wind_scope_catalog(health="healthy"):
    return {
        "sources": [
            {
                "id": "wind",
                "readiness": {
                    "integration_completed": True,
                    "configured": True,
                    "dependency_ready": True,
                    "allowed": True,
                    "callable": True,
                    "health": health,
                },
            }
        ],
        "bindings": [
            {
                "capability_id": "market_bars",
                "source_id": "wind",
                "datasets": ["daily_quotes"],
                "implemented": True,
                "semantics": {
                    "daily_quotes": {
                        "frequencies": ["daily"],
                        "adjustments": ["none", "qfq"],
                        "query_defaults": {"frequency": "daily", "adjustment": "none"},
                    }
                },
            }
        ],
    }


def test_query_checks_actual_adjustment_and_cannot_execute_missing_optional_scope(api, monkeypatch):
    from types import SimpleNamespace

    from app.research_web.datahub import BusinessQuery

    client, _native, service = api
    value = candidate()
    value["metadata"]["data_requirements"] = [
        {
            "capability": "market_bars",
            "dataset": "daily_quotes",
            "frequency": "daily",
            "adjustment": "none",
            "required": False,
            "omit_sections": ["专业量化章节"],
        }
    ]
    cid = create(client, value)["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    service.store.reserve(sid, "scope-callback", "a" * 64, {"status": "running"})
    service.store.receipt(sid, "scope-callback")["capability"] = service.capabilities.selection(cid)
    current = _wind_scope_catalog()
    monkeypatch.setattr(service.datahub, "catalog", lambda: current)
    # Query admission intentionally uses its separate probe-free catalog. Keep
    # this offline fixture on the real call path instead of a production source.
    monkeypatch.setattr(service.datahub, "admission_catalog", lambda: current)
    query = BusinessQuery(
        capability="market_bars",
        source="wind",
        parameters={
            "asset": "600519.SH",
            "start_date": "2025-01-01",
            "end_date": "2025-01-03",
            "frequency": "daily",
            "adjustment": "qfq",
        },
    )
    with pytest.raises(CapabilityError, match="口径不等价"):
        service._data_query_admission(sid, query, SimpleNamespace(provider_id="wind", query=query))
    current["sources"][0]["readiness"]["health"] = "untested"
    none = query.model_copy(update={"parameters": {**query.parameters, "adjustment": "none"}})
    with pytest.raises(CapabilityError, match="可用范围"):
        service._data_query_admission(sid, none, SimpleNamespace(provider_id="wind", query=none))


def test_workflow_bound_skill_blocks_undeclared_data_and_web_bypass(api, monkeypatch):
    from types import SimpleNamespace

    from app.research_web.datahub import BusinessQuery

    client, _native, service = api
    child = candidate(name="声明日线", slug="declared-daily-child")
    child["metadata"]["data_requirements"] = [
        {"capability": "market_bars", "dataset": "daily_quotes", "frequency": "daily"}
    ]
    cid = create(client, child)["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    workflow = candidate(name="日线绑定流程", slug="declared-daily-workflow")
    workflow.update(
        kind="workflow",
        instructions="",
        files=[],
        steps=[{"title": "日线分析", "instruction": "只执行声明范围", "skill_id": cid}],
    )
    wid = create(client, workflow)["id"]
    client.post(f"/api/research/capabilities/{wid}/publish")
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    service.store.reserve(sid, "scope-workflow", "b" * 64, {"status": "running"})
    service.store.receipt(sid, "scope-workflow")["capability"] = service.capabilities.selection(wid)
    monkeypatch.setattr(service.datahub, "catalog", _wind_scope_catalog)
    monkeypatch.setattr(service.datahub, "admission_catalog", _wind_scope_catalog)
    assert service.native_admission(sid, tool_name="web_search")["admitted"] is False
    query = BusinessQuery(capability="search_news", source="cls", parameters={})
    with pytest.raises(CapabilityError, match="可用范围"):
        service._data_query_admission(sid, query, SimpleNamespace(provider_id="cls", query=query))


def test_native_preflight_does_not_register_until_confirmed_loading(api):
    client, _native, service = api
    cid = create(client)["id"]
    client.post(f"/api/research/capabilities/{cid}/publish")
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    service.store.reserve(sid, "native-confirmed-load", "c" * 64, {"status": "running"})
    native_name = service.capabilities.selection(cid)["native_name"]
    headers = {"X-Research-Data-Key": service.datahub.control["token"]}
    body = {"session_id": sid, "native_name": native_name, "tool_name": "skill"}
    path = "/api/research/internal/data/skill-preflight"
    assert client.post(path, json=body).status_code == 403
    assert client.post(path, json=body, headers=headers).json()["admitted"] is True
    receipt = service.store.receipt(sid, "native-confirmed-load")
    assert "native_capabilities" not in receipt
    assert (
        client.post(path, json={**body, "loaded": True}, headers=headers).json()["admitted"] is True
    )
    assert [ref["id"] for ref in receipt["native_capabilities"]] == [cid]


@pytest.mark.parametrize("location", ["step", "none", "metadata"])
@pytest.mark.parametrize("verified", [False, True])
def test_published_workflow_tool_admission(api, monkeypatch, location, verified):
    client, native, service = api
    discovery(native, service)
    tools = ["research_run_script"]
    value = candidate()
    value["metadata"]["required_tools"] = tools if location == "metadata" else []
    value.update(
        kind="workflow",
        instructions="",
        files=[],
        steps=[
            {"title": "准备", "instruction": "整理资料", "tools": []},
            {
                "title": "核对",
                "instruction": "核对资料",
                "tools": tools if location == "step" else [],
            },
        ],
    )
    cid = create(client, value)["id"]
    root = "/api/research/capabilities"
    assert client.post(f"{root}/{cid}/publish").status_code == 200
    # The draft deliberately disagrees with the active version.
    value["metadata"]["required_tools"] = []
    value["steps"][1]["tools"] = tools if location == "none" else []
    assert client.patch(f"{root}/{cid}/draft", json=value).status_code == 200
    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: verified)
    allowed = verified or location == "none"
    detail = client.get(f"{root}/{cid}").json()["readiness"]
    listing = client.get(root).json()["items"]
    assert next(item["readiness"] for item in listing if item["id"] == cid) == detail
    assert detail["admitted"] is allowed
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    native.calls.clear()
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        headers={"Idempotency-Key": "published-workflow"},
        json={"text": "核对资料", "capability_id": cid, "expected_formats": []},
    )
    assert response.status_code == (202 if allowed else 409), response.text
    if not allowed:
        assert response.json()["error"]["code"] == "model_tool_capability_unverified"
    assert sum(method == "session.prompt" for method, _ in native.calls) == int(allowed)
    assert (f"{sid}:published-workflow" in service.store.data["receipts"]) is allowed
    assert (service.store.directory(sid) / "resources/capabilities").exists() is allowed


@pytest.mark.parametrize("kind", ["workflow", "skill"])
def test_tool_readiness_ignores_unpublished_and_inactive_steps(api, monkeypatch, kind):
    client, native, service = api
    discovery(native, service)
    value = candidate()
    value["metadata"]["required_tools"] = []
    value.update(
        kind=kind,
        steps=[{"title": "核对", "instruction": "核对资料", "tools": ["research_run_script"]}],
    )
    if kind == "workflow":
        value.update(instructions="", files=[])
    cid = create(client, value)["id"]
    root = "/api/research/capabilities"
    if kind == "skill":
        assert client.post(f"{root}/{cid}/publish").status_code == 200
    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: False)
    listing = client.get(root).json()["items"]
    detail = client.get(f"{root}/{cid}").json()["readiness"]
    assert next(item["readiness"] for item in listing if item["id"] == cid) == detail
    if kind == "workflow":
        assert detail["status"] == "unavailable" and not detail["admitted"]
        assert {"code": "capability_disabled"} in detail["missing"]
        assert client.post(f"{root}/{cid}/publish").status_code == 200
        assert client.post(f"{root}/{cid}/disable").status_code == 200
        disabled = client.get(f"{root}/{cid}").json()["readiness"]
        assert disabled["status"] == "unavailable" and not disabled["admitted"]
        assert {"code": "capability_disabled"} in disabled["missing"]
    else:
        assert detail["admitted"]


def test_plain_model_step_does_not_require_verified_model_tools(api):
    client, _native, service = api
    service.default_model = {"provider": "deepseek-official", "model": "new-model"}
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    assert service.native_admission(sid, tool_name="agent_step")["admitted"] is True
    assert service.native_admission(sid, tool_name="research_run_script")["admitted"] is False


@pytest.mark.parametrize("change", ["metadata", "files"])
def test_data_builtin_migration_preserves_any_published_customization(api, monkeypatch, change):
    from app.research_web.capabilities import catalog as catalog_module
    from app.research_web.capabilities.seeds import seed_packages

    _client, _native, service = api
    row = service.capabilities.row("fund-evaluation")
    active = row["versions"][str(row["version"])]
    active["metadata"].pop("data_requirements")
    expected = hashlib.sha256(
        json.dumps(
            service.capabilities._draft(active),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode()
    ).hexdigest()
    monkeypatch.setattr(catalog_module, "LEGACY_DATA_SCOPE_DRAFTS", {"fund-evaluation": expected})
    if change == "metadata":
        active["metadata"]["description"] = "已发布的用户自定义描述"
    else:
        active["files"].append(
            {
                "path": "user.txt",
                "base64": "dXNlcg==",
                "size": 4,
                "sha256": hashlib.sha256(b"user").hexdigest(),
            }
        )
    version = row["version"]
    service.capabilities._migrate_data_scope_builtins(dict(seed_packages()))
    assert row["version"] == version
    if change == "metadata":
        assert active["metadata"]["description"] == "已发布的用户自定义描述"
    else:
        assert any(file["path"] == "user.txt" for file in active["files"])


def test_owned_hot_snapshot_is_admitted_to_scripts_without_catalog_provider(api):
    from uuid import uuid4

    from test_hot_snapshot_publication import bundle

    client, _native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    row = service.store.session(sid)
    evidence = bundle(str(uuid4()), str(uuid4()))
    run = str(uuid4())
    row.update(
        purpose="hot_research",
        hot_origin={
            "runId": run,
            "instanceId": evidence["manifest"]["instanceId"],
            "manifestHash": evidence["manifestHash"],
        },
    )
    service.store.save()
    snapshot = service.datahub.snapshots.publish_hot(sid, run, evidence)
    expected = "inputs/datasets/" + snapshot["dataset_id"]
    assert expected in service.native_admission(sid, tool_name="research_run_script")["read_paths"]
    row["hot_origin"]["runId"] = str(uuid4())
    assert (
        expected not in service.native_admission(sid, tool_name="research_run_script")["read_paths"]
    )


def test_research_bot_native_skill_loading_is_bound_to_frozen_capabilities(api):
    client, _native, service = api
    bound = create(client, candidate(name="绑定技能", slug="bot-bound"))["id"]
    unbound = create(client, candidate(name="无关技能", slug="bot-unbound"))["id"]
    for cid in (bound, unbound):
        client.post(f"/api/research/capabilities/{cid}/publish")
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    service.store.session(sid)["automation_research_scope"] = {"approved_tools": []}
    service.store.reserve(sid, "automation:bot-run", "c" * 64, {"status": "running"})
    receipt = service.store.receipt(sid, "automation:bot-run")
    selection = service.capabilities.selection(bound)
    receipt.update(research_bot_run_id="bot-run", research_bot_capabilities=[selection])
    scope = service.native_admission(sid, tool_name="agent_step")
    assert scope["visible_tools"] == ["todo_write", "skill"]
    assert service.native_admission(sid, tool_name="web_search")["admitted"] is False
    with pytest.raises(CapabilityError, match="未绑定"):
        service.native_admission(
            sid,
            native_name=service.capabilities.selection(unbound)["native_name"],
            tool_name="skill",
            loaded=True,
        )
    assert "native_capabilities" not in receipt
    assert service.native_admission(
        sid, native_name=selection["native_name"], tool_name="skill", loaded=True
    )["admitted"]
    assert [ref["id"] for ref in receipt["native_capabilities"]] == [bound]


def test_legacy_locked_research_task_automation_replays_while_new_creation_rejects_legacy_tools(
    api, monkeypatch
):
    from app.research_web.automation.models import AutomationCreate, ResearchTaskDefinition
    from app.research_web.automation.service import AutomationError, _canonical_sha

    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "1")
    client, _native, service = api
    task = ResearchTaskDefinition(
        description="每周跟踪基金净值",
        model_provider="deepseek-official",
        model_id="deepseek-flash",
        output_requirements="仅输出核验后的净值摘要",
        approved_data_sources=["datahub"],
        approved_tools=["datahub_get_fund_data"],
    )
    body = AutomationCreate(
        name="旧版基金跟踪",
        target_kind="research_task",
        target_version=1,
        input_template="每周跟踪基金净值",
        output_formats=[],
        schedule={"kind": "daily", "hour": 9, "minute": 0, "timezone": "Asia/Shanghai"},
        research_task=task,
    )
    with pytest.raises(AutomationError) as exc:
        service.automations.create(body)
    assert exc.value.code == "automation_tool_scope_denied"

    # Simulate an existing persisted SHA256-locked automation created prior to Phase 2.
    payload = body.model_dump(mode="json")
    task_dict = task.model_dump(mode="json")
    aid = "automation-legacy-locked"
    row = {
        "id": aid,
        "name": payload["name"],
        "target": {
            "kind": "research_task",
            "id": None,
            "version": 1,
            "sha256": _canonical_sha(task_dict),
        },
        "input_template": payload["input_template"],
        "workspace_id": "research",
        "output_formats": [],
        "mcp_tools": [],
        "schedule": payload["schedule"],
        "delivery": payload["delivery"],
        "enabled": False,
        "next_run_at": None,
        "last_run_id": None,
        "created_at": time.time(),
        "updated_at": time.time(),
        "definition_version": 1,
        "research_task": task_dict,
    }
    service.store.data["automations"][aid] = row
    service.store.save()

    enabled = service.automations.enable(aid)
    assert enabled["enabled"] is True

    session = client.portal.call(
        service.create_automation_research_session, row["name"], row["research_task"]
    )
    sid = session["id"]
    service.store.data["automation_runs"]["run-legacy"] = {
        "id": "run-legacy",
        "automation_id": aid,
        "session_id": sid,
        "trigger": "manual",
        "definition_snapshot": {"definition_version": 1, "output_formats": []},
    }
    service.store.save()

    admitted = service.native_admission(sid, tool_name="agent_step")
    assert admitted["admitted"] is True
    assert admitted["visible_tools"] == ["todo_write", "get_fund_detail"]
    assert service.native_admission(sid, tool_name="get_fund_detail")["admitted"] is True

    followup = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "继续补充最新净值", "expected_formats": []},
        headers={"Idempotency-Key": "legacy-automation-followup"},
    )
    assert followup.status_code == 202, followup.text


def test_legacy_automation_research_scope_idempotent_replay_preserves_pre_phase2_digest(
    api, monkeypatch
):
    from app.research_web.automation.models import ResearchTaskDefinition
    from app.research_web.store import StoreError

    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "1")
    client, native, service = api
    task = ResearchTaskDefinition(
        description="每周跟踪基金净值",
        model_provider="deepseek-official",
        model_id="deepseek-flash",
        output_requirements="仅输出核验后的净值摘要",
        approved_data_sources=["datahub"],
        approved_tools=["datahub_get_fund_data"],
    )
    session = client.portal.call(
        service.create_automation_research_session,
        "旧版基金跟踪",
        task.model_dump(mode="json"),
    )
    sid = session["id"]
    service.store.data["automation_runs"]["run-legacy-replay"] = {
        "id": "run-legacy-replay",
        "automation_id": "automation-legacy-replay",
        "session_id": sid,
        "trigger": "manual",
        "definition_snapshot": {"definition_version": 1, "output_formats": []},
    }
    prompt_text = "每周跟踪基金净值"
    pre_phase2_payload = {
        "text": prompt_text,
        "attachments": [],
        "skill": None,
        "expected_formats": [],
        "capability": None,
        "tool_ids": ["datahub_get_fund_data"],
        "methods": [],
        "tabbit_tabs": [],
        "tabbit_live_confirmed": False,
    }
    pre_phase2_digest = hashlib.sha256(
        json.dumps(pre_phase2_payload, sort_keys=True).encode()
    ).hexdigest()
    service.store.reserve(sid, "automation:run-legacy-replay", pre_phase2_digest)
    service.store.receipt(sid, "automation:run-legacy-replay")["capability_catalog"] = []
    service.store.receipt(sid, "automation:run-legacy-replay", "accepted")

    replayed = client.portal.call(
        partial(
            service.send,
            sid,
            prompt_text,
            "automation:run-legacy-replay",
            tool_ids=["datahub_get_fund_data"],
            formats=[],
        )
    )
    assert replayed == {"accepted": True}
    http_replayed = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": prompt_text, "expected_formats": []},
        headers={"Idempotency-Key": "automation:run-legacy-replay"},
    )
    assert http_replayed.status_code == 202
    assert not any(method == "session.prompt" for method, _ in native.calls)

    with pytest.raises(StoreError, match="幂等键不能用于不同问题"):
        client.portal.call(
            partial(
                service.send,
                sid,
                "改写为完全不同的问题",
                "automation:run-legacy-replay",
                tool_ids=["datahub_get_fund_data"],
                formats=[],
            )
        )

    followup = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "补充最新一期净值", "expected_formats": []},
        headers={"Idempotency-Key": "post-phase2-followup"},
    )
    assert followup.status_code == 202, followup.text
    followup_replay = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "补充最新一期净值", "expected_formats": []},
        headers={"Idempotency-Key": "post-phase2-followup"},
    )
    assert followup_replay.status_code == 202
    assert len([call for call in native.calls if call[0] == "session.prompt"]) == 1


def test_workflow_readiness_tracks_bound_skill_authorization_and_runtime(api, monkeypatch):
    client, native, service = api
    monkeypatch.setattr(service, "_model_tools_verified", lambda sid: True)
    cid = create(client)["id"]
    service.capabilities.publish(cid)
    workflow = candidate(name="组合准入", slug="approval-flow")
    workflow.update(
        kind="workflow",
        instructions="",
        steps=[{"title": "研究步骤", "instruction": "使用技能", "skill_id": cid}] * 2,
    )
    flow = create(client, workflow)["id"]
    service.capabilities.publish(flow)
    assert service.capability_readiness(flow)["admitted"]
    monkeypatch.setattr(service.plugins, "manages_capability", lambda key: key == cid)
    monkeypatch.setattr(service.plugins, "capability_authorized", lambda key: False)
    scope = service.capability_readiness(flow)
    assert not scope["admitted"] and scope["status"] == "unavailable"
    assert scope["missing"] == [{"code": "plugin_approval_revoked"}]
    discovery(native, service)
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "验证工作流", "capability_id": flow, "expected_formats": []},
        headers={"Idempotency-Key": "workflow-revoked-child"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "capability_data_unavailable"
    assert not any(method == "session.prompt" for method, _ in native.calls)
    assert f"{sid}:workflow-revoked-child" not in service.store.data["receipts"]
    monkeypatch.setattr(service.plugins, "capability_authorized", lambda key: True)
    assert service.capability_readiness(flow)["admitted"]
    pack = "research-pack-earnings-preview"
    workflow["steps"] = [{"title": "研究步骤", "instruction": "使用研究包", "skill_id": pack}]
    assert (
        client.patch(f"/api/research/capabilities/{flow}/draft", json=workflow).status_code == 200
    )
    service.capabilities.publish(flow)
    row = service.capabilities.row(pack)
    row["runtime_binding"] = {"status": "blocked", "code": "pack_runtime_resource_changed"}
    scope = service.capability_readiness(flow)
    assert not scope["admitted"]
    assert {"code": "pack_runtime_resource_changed"} in scope["missing"]
