"""Discovery tracking uses the existing scheduler with explicit, isolated consent."""

import asyncio
import copy
import hashlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.research_web.automation.service import AutomationService
from app.research_web.discovery.tracking import DiscoveryTracking
from app.research_web.store import Store, StoreError
from tests.research_web import test_multiuser_gateway

impact_server = test_multiuser_gateway.server


class Discovery:
    def __init__(self):
        self.feed_id = str(uuid4())
        self.revision = "one"
        self.sent = 0
        self.state = "running"
        self.handoffs = {}

    async def feed(self, horizon, refresh=False):
        return self.cached_preview(self.feed_id, horizon)

    def cached_preview(self, feed_id, horizon):
        if feed_id != self.feed_id:
            raise StoreError("预览已过期", "discovery_feed_expired", 409)
        return {
            "feed_id": self.feed_id,
            "cutoff": "2026-10-23T09:00:00+08:00",
            "themes": [
                {
                    "id": "macro",
                    "title": "宏观观察",
                    "materials": [
                        {
                            "id": self.revision,
                            "content_sha256": self.revision,
                            "revision": self.revision,
                            "event_id": "macro",
                        }
                    ],
                }
            ],
        }

    async def refresh_theme(self, horizon, theme_id, event_ids):
        assert event_ids == [theme_id] == ["macro"]
        feed = await self.feed(horizon, refresh=True)
        feed["themes"][0]["materials"][0]["evidence_sha256"] = hashlib.sha256(
            self.revision.encode()
        ).hexdigest()
        return feed

    async def prepare(self, body):
        hid = str(uuid4())
        session = self.research.store.create("fingpt", "跟踪研究")
        session.update(
            model_provider="deepseek-official",
            model="deepseek-flash",
            model_profile_id="legacy-deepseek-official",
        )
        row = {"handoff_id": hid, "session_id": session["id"], "state": "prepared"}
        self.handoffs[hid] = row
        self.research.store.data.setdefault("discovery_handoffs", {})[hid] = row
        return copy.deepcopy(row)

    async def execute(self, hid, request_id):
        self.sent += 1
        self.handoffs[hid]["state"] = self.state
        row = self.handoffs[hid]
        row["delivery_key"] = "frozen-request"
        self.research.store.data["receipts"][f"{row['session_id']}:frozen-request"] = {
            "status": "accepted",
            "research_contract": {"task_id": "task-current"},
            "quality_checks": {
                "check-one": {"status": "passed", "report_content_sha256": "a" * 64}
            },
            "quality_archives": {
                "version-current": {
                    "check_id": "check-one",
                    "anchor": {
                        "task_id": "task-current",
                        "version_id": "version-current",
                        "files": [{"name": "research-report.json", "sha256": "a" * 64}],
                    },
                }
            },
        }
        return copy.deepcopy(self.handoffs[hid])

    def get_handoff(self, hid):
        return copy.deepcopy(self.handoffs[hid])

    def trusted_context(self, sid):
        return next(
            {"handoff_id": row["handoff_id"]}
            for row in self.handoffs.values()
            if row["session_id"] == sid
        )


def body(discovery):
    return {
        "request_id": str(uuid4()),
        "feed_id": discovery.feed_id,
        "horizon": "short",
        "theme_id": "macro",
        "condition": "核对政策传导与反证",
        "frequency": "daily",
        "time": "09:00",
        "timezone": "Asia/Shanghai",
    }


def setup(tmp_path):
    store = Store(tmp_path)
    discovery = Discovery()
    research = SimpleNamespace(
        store=store,
        default_model={"provider": "deepseek-official", "model": "deepseek-flash"},
        model_profile_identity=lambda provider: "legacy-deepseek-official",
    )
    research.automations = AutomationService(
        store,
        research=research,
        scheduler=False,
        now=lambda: datetime(2026, 10, 23, tzinfo=UTC),
    )
    discovery.research = research

    async def detail(sid):
        return {
            "id": sid,
            "status": "completed",
            "research_quality": {
                "status": "passed",
                "contract": {"task_id": "task-current"},
            },
            "research_report_delivery": {
                "status": "bound",
                "report_content_sha256": "a" * 64,
                "task_id": "task-current",
                "version_id": "version-current",
                "quality_status": "passed",
            },
            "research_report": {"content_sha256": "a" * 64, "task_id": "task-current"},
            "research_report_versions": [
                {
                    "version_id": "version-current",
                    "task_id": "task-current",
                    "is_current": True,
                    "quality_binding": "host_check",
                    "quality": {"status": "passed", "report_content_sha256": "a" * 64},
                    "files": [{"name": "research-report.json", "sha256": "a" * 64}],
                }
            ],
            "files": [],
        }

    research.detail = detail
    tracking = DiscoveryTracking(research, discovery)
    research.automations.executor = tracking.execute
    return tracking, research, discovery


@pytest.mark.asyncio
async def test_save_disabled_idempotent_and_separate_enable_version(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    request = body(discovery)
    saved = await tracking.save(request)
    assert saved["request_id"] == request["request_id"]
    assert saved["enabled"] is False
    assert saved["definition_version"] == 1
    assert discovery.sent == 0
    assert (await tracking.save(request))["id"] == saved["id"]
    restored = DiscoveryTracking(research, discovery).list()["items"]
    assert (
        next(row for row in restored if row["request_id"] == request["request_id"])["id"]
        == saved["id"]
    )
    changed = {**request, "condition": "不同任务"}
    with pytest.raises(StoreError, match="同一请求"):
        await tracking.save(changed)
    with pytest.raises(StoreError) as conflict:
        tracking.enable(saved["id"], 2)
    assert conflict.value.code == "automation_version_conflict"
    assert tracking.enable(saved["id"], 1)["enabled"] is True
    assert tracking.disable(saved["id"], 1)["enabled"] is False
    assert research.automations.list_runs()["items"] == []


@pytest.mark.asyncio
async def test_enable_failure_preserves_same_disabled_saved_definition(tmp_path, monkeypatch):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))

    def fail(*args, **kwargs):
        raise StoreError("暂不可用", "scheduler_unavailable", 503)

    monkeypatch.setattr(research.automations, "enable", fail)
    with pytest.raises(StoreError):
        tracking.enable(saved["id"], 1)
    item = tracking.list()["items"][0]
    assert item["id"] == saved["id"] and item["enabled"] is False
    assert item["enable_error"] == "scheduler_unavailable"


@pytest.mark.asyncio
async def test_foreign_automation_never_exposed_or_mutated(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))
    owned = research.automations._row(saved["id"])
    foreign = copy.deepcopy(owned)
    foreign["id"] = "automation-foreign"
    research.store.data["automations"][foreign["id"]] = foreign
    assert [row["id"] for row in tracking.list()["items"]] == [saved["id"]]
    assert tracking.eligible(foreign) is False
    with pytest.raises(StoreError) as failure:
        tracking.enable(foreign["id"], 1)
    assert failure.value.status == 404


@pytest.mark.asyncio
async def test_unchanged_skips_model_and_changed_runs_once(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))
    # Saving locks the current evidence as baseline. No novelty means no paid work.
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 0
    assert tracking.list()["items"][0]["runs"][0]["execution_status"] == "skipped_unchanged"
    discovery.revision = "two"
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    item = tracking.list()["items"][0]
    assert item["runs"][0]["quality_status"] == "passed"
    assert item["runs"][0]["accepted"] is True
    session = research.store.session(item["runs"][0]["session_id"])
    assert session["source_scope"] == ["datahub", "uploads"]
    assert session["automation_research_scope"]["approved_tools"] == [
        "research_run_script",
        "research_document_operation",
    ]
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 1


@pytest.mark.asyncio
async def test_registered_fed_snapshot_freezes_owned_rss_sources(tmp_path, monkeypatch):
    import inspect

    from test_discovery import Research

    from app.research_web.datahub.contracts import BusinessQuery
    from app.research_web.datahub.providers import Result
    from app.research_web.discovery import DiscoveryService, Prepare
    from app.research_web.research_quality_service import source_context
    from app.research_web.service import ResearchService

    research = Research(tmp_path / "fed")
    sid = research.store.create("fingpt", "原冻结 Fed 资料")["id"]
    raw = (
        b"<rss><channel><item><guid>original-item</guid><title>Board release</title>"
        b"<link>https://www.federalreserve.gov/newsevents/pressreleases/other20261120a.htm</link>"
        b"<pubDate>Fri, 20 Nov 2026 12:00:00 GMT</pubDate>"
        b"<description>Official RSS summary.</description></item></channel></rss>"
    )
    query = BusinessQuery(
        capability="external_data", source="ext_fed", parameters={"dataset": "news"}
    )
    manifest = research.datahub.snapshots.publish(
        sid,
        query,
        Result(
            rows=[{"title": "Board release"}],
            raw=[raw],
            status="snapshot",
            source_url="https://www.federalreserve.gov/feeds/press_all.xml",
            provider_id="ext_fed",
        ),
        request_query=query,
    )
    discovery = DiscoveryService(research)
    research.discovery = discovery
    feed = await discovery.registered_feed(sid, dataset_id=manifest["dataset_id"])
    item = feed["themes"][0]
    frozen = await discovery.prepare(
        Prepare(
            request_id=str(uuid4()),
            feed_id=feed["feed_id"],
            horizon="short",
            theme_id=item["id"],
            material_ids=[row["id"] for row in item["materials"]],
            target_mode="fingpt",
            question="核对官方摘要与覆盖缺口",
        )
    )
    assert frozen["state"] == "snapshot_ready"
    record = research.store.data["discovery_handoffs"][frozen["handoff_id"]]
    assert record["source_kind"] == "registered_feed"
    dataset = research.datahub.snapshots.detail(frozen["session_id"], frozen["dataset_id"])
    assert dataset["source"] == dataset["provider"] == "ext_fed"
    files = research.store.files(frozen["session_id"])
    context = source_context(research, frozen["session_id"], files, [])
    source = next(row for row in context["sources"] if row.get("content_scope") == "rss_summary")
    assert source["title"] == "Board release"
    assert source["as_of"] == "2026-11-20"
    assert source["url"].endswith("other20261120a.htm")
    assert source["rss_description"] == "Official RSS summary."
    assert source["metadata_origin"] == "registered_feed_report"
    assert record["registered_feed_sources"]
    trusted = discovery.trusted_context(frozen["session_id"])
    assert trusted["registered_feed_sources"] == record["registered_feed_sources"]
    fixture_send = research.send

    async def signature_checked_send(sid, text, key, **kwargs):
        # A permissive fixture must still obey the actual Host call boundary.
        bound = inspect.signature(ResearchService.send).bind(research, sid, text, key, **kwargs)
        assert bound.arguments["attachments"] == record["attachment_ids"]
        return await fixture_send(sid, text, key, **kwargs)

    monkeypatch.setattr(research, "send", signature_checked_send)
    await discovery.execute(frozen["handoff_id"], str(uuid4()))
    assert research.send_calls[0][3]["attachments"] == record["attachment_ids"]
    assert "核验原始披露，列反证" not in research.send_calls[0][1]
    from datetime import timedelta

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=120)

    monkeypatch.setattr("app.research_web.discovery.fed.datetime", Later)
    with pytest.raises(StoreError) as stale:
        await discovery.prepare(
            Prepare(
                request_id=str(uuid4()),
                feed_id=feed["feed_id"],
                horizon="short",
                theme_id=item["id"],
                material_ids=[row["id"] for row in item["materials"]],
                target_mode="fingpt",
                question="过期预览不得提交",
            ),
            require_fresh=True,
        )
    assert stale.value.code == "discovery_source_expired"
    # Mutable session metadata cannot replace the actual frozen Source identity.
    research.store.session(frozen["session_id"])["registered_feed_sources"] = {}
    assert (
        discovery.trusted_context(frozen["session_id"])["registered_feed_sources"]
        == trusted["registered_feed_sources"]
    )
    fid = record["attachment_ids"][0]
    relative = research.store.session(frozen["session_id"])["files"][fid]
    (research.store.directory(frozen["session_id"]) / relative).write_text("changed")
    with pytest.raises(StoreError) as error:
        discovery.trusted_context(frozen["session_id"])
    assert error.value.code == "discovery_context_changed"


class FedDiscovery(Discovery):
    def cached_preview(self, feed_id, horizon):
        result = super().cached_preview(feed_id, horizon)
        result.update(
            source_kind="registered_feed",
            source_session_id=self.sid,
            source_dataset_id=str(uuid4()),
            source_manifest_sha256="b" * 64,
            stale=True,
            retrieved_at="2026-11-19T12:00:00+00:00",
        )
        result["themes"][0].update(id="fed_press_all", source_kind="registered_feed")
        item = result["themes"][0]["materials"][0]
        item.pop("event_id")
        item["content_sha256"] = hashlib.sha256(self.revision.encode()).hexdigest()
        if hasattr(self, "materials"):
            result["themes"][0]["materials"] = copy.deepcopy(self.materials)
        return result

    async def registered_feed(self, sid, horizon):
        assert sid == self.sid
        result = self.cached_preview(self.feed_id, horizon)
        result.update(stale=False, retrieved_at=datetime.now(UTC).isoformat())
        if self.state == "source_unknown":
            result["stale"] = None
        return result

    async def prepare(self, body, *, require_fresh=False):
        assert require_fresh
        self.selections = [*getattr(self, "selections", []), list(body.material_ids)]
        return await super().prepare(body)


def fed_tracking_setup(tmp_path):
    tracking, research, _ = setup(tmp_path)
    discovery = FedDiscovery()
    discovery.research = research
    discovery.sid = research.store.create("fingpt", "原 RSS 快照")["id"]
    tracking.discovery = discovery
    return tracking, research, discovery


def fed_materials(*identifiers):
    return [
        {
            "id": identifier,
            "content_sha256": hashlib.sha256(identifier.encode()).hexdigest(),
            "source_kind": "registered_feed",
        }
        for identifier in identifiers
    ]


@pytest.mark.asyncio
async def test_registered_feed_rebuilds_only_exact_owned_baseline_manifest(tmp_path):
    from test_discovery import Research

    from app.research_web.datahub.contracts import BusinessQuery
    from app.research_web.datahub.providers import Result
    from app.research_web.discovery import DiscoveryService
    from app.research_web.discovery.fed import REPORT_REQUIREMENTS, URL

    research = Research(tmp_path / "baseline")
    sid = research.store.create("fingpt", "原始 RSS 观测")["id"]
    query = BusinessQuery(
        capability="external_data", source="ext_fed", parameters={"dataset": "news"}
    )
    raw = b"<rss><channel><item><title>Original item</title><link>https://www.federalreserve.gov/newsevents/pressreleases/original.htm</link><pubDate>Tue, 17 Nov 2026 12:00:00 GMT</pubDate></item></channel></rss>"
    original = research.datahub.snapshots.publish(
        sid,
        query,
        Result(
            rows=[{"title": "Original item"}],
            raw=[raw],
            status="snapshot",
            provider_id="ext_fed",
            source_url=URL,
        ),
        request_query=query,
    )
    discovery = DiscoveryService(research)
    research.automations = AutomationService(research.store, research=research, scheduler=False)
    tracking = DiscoveryTracking(research, discovery)
    feed = await discovery.registered_feed(sid, dataset_id=original["dataset_id"])
    saved = await tracking.save(
        {
            "request_id": str(uuid4()),
            "feed_id": feed["feed_id"],
            "horizon": "short",
            "theme_id": "fed_press_all",
            "condition": "核对官方 RSS 元数据",
            "frequency": "daily",
            "time": "09:00",
        }
    )
    row = research.store.data["discovery_tracks"][saved["id"]]
    assert (
        research.automations._row(saved["id"])["research_task"]["output_requirements"]
        == REPORT_REQUIREMENTS
    )
    assert row["registered_feed_baseline"] == {
        key: feed[key]
        for key in ("source_session_id", "source_dataset_id", "source_manifest_sha256")
    }
    expected = row.pop("baseline_materials")
    assert tracking._registered_baseline(row) == expected
    assert (
        research.datahub.snapshots.detail(sid, original["dataset_id"])["retrieved_at"]
        == original["retrieved_at"]
    )
    row.pop("baseline_materials")
    row["registered_feed_baseline"]["source_manifest_sha256"] = "0" * 64
    with pytest.raises(StoreError) as changed:
        tracking._registered_baseline(row)
    assert changed.value.code == "discovery_feed_baseline_unverified"
    row.pop("registered_feed_baseline")
    with pytest.raises(StoreError) as missing:
        tracking._registered_baseline(row)
    assert missing.value.code == "discovery_feed_baseline_unverified"


@pytest.mark.asyncio
async def test_registered_feed_selects_only_four_changes_and_advances_only_after_acceptance(
    tmp_path,
):
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    discovery.materials = fed_materials(*(f"old-{index}" for index in range(16)))
    saved = await tracking.save({**body(discovery), "theme_id": "fed_press_all"})
    baseline = {item["id"]: item["content_sha256"] for item in discovery.materials}
    discovery.materials += fed_materials("new-a", "new-b", "new-c", "new-d")
    current = {item["id"]: item["content_sha256"] for item in discovery.materials}
    detail = research.detail

    async def incomplete(sid):
        value = await detail(sid)
        value["research_quality"]["status"] = "incomplete"
        return value

    research.detail = incomplete
    first = await research.automations.run(saved["id"], request_id=str(uuid4()), expected_version=1)
    await research.automations.wait_for_idle()
    track = research.store.data["discovery_tracks"][saved["id"]]
    first_row = research.automations._run_row(first["id"])
    assert discovery.selections == [["new-a", "new-b", "new-c", "new-d"]]
    assert first_row["discovery_current_materials"] == current
    assert track["baseline_materials"] == baseline
    assert track.get("last_accepted_materials") is None
    research.detail = detail
    await research.automations.run(saved["id"], request_id=str(uuid4()), expected_version=1)
    await research.automations.wait_for_idle()
    assert discovery.selections == [["new-a", "new-b", "new-c", "new-d"]] * 2
    assert track["last_accepted_materials"] == current
    assert track["baseline_materials"] == baseline


@pytest.mark.asyncio
async def test_registered_feed_window_removal_is_not_new_material(tmp_path):
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    discovery.materials = fed_materials("old-a", "old-b", "old-c")
    saved = await tracking.save({**body(discovery), "theme_id": "fed_press_all"})
    discovery.materials = fed_materials("old-b", "old-c")
    run = await research.automations.run(saved["id"], trigger="schedule")
    await research.automations.wait_for_idle()
    actual = research.automations._run_row(run["id"])
    assert actual["research_status"] == "skipped_no_new_material"
    assert len(actual["discovery_current_materials"]) == 2
    assert discovery.sent == 0
    track = research.store.data["discovery_tracks"][saved["id"]]
    assert len(track["baseline_materials"]) == 3
    assert track.get("last_accepted_materials") is None
    # A prior item returning to the window is not a new/modified announcement.
    discovery.materials = fed_materials("old-a", "old-b", "old-c")
    restored = await research.automations.run(saved["id"], trigger="schedule")
    await research.automations.wait_for_idle()
    assert (
        research.automations._run_row(restored["id"])["research_status"]
        == "skipped_no_new_material"
    )
    assert discovery.sent == 0
    assert track.get("last_attempt_day") is None


@pytest.mark.asyncio
async def test_registered_feed_accepted_window_keeps_prior_seen_items(tmp_path):
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    discovery.materials = fed_materials("item-a", "item-b")
    saved = await tracking.save({**body(discovery), "theme_id": "fed_press_all"})
    discovery.materials = fed_materials("item-b", "item-c")
    await research.automations.run(saved["id"], request_id=str(uuid4()), expected_version=1)
    await research.automations.wait_for_idle()
    track = research.store.data["discovery_tracks"][saved["id"]]
    assert discovery.selections == [["item-c"]]
    assert track["last_accepted_materials"] == {
        item["id"]: item["content_sha256"] for item in fed_materials("item-a", "item-b", "item-c")
    }
    discovery.materials = fed_materials("item-a", "item-b", "item-c")
    restored = await research.automations.run(saved["id"], trigger="schedule")
    await research.automations.wait_for_idle()
    assert (
        research.automations._run_row(restored["id"])["research_status"]
        == "skipped_no_new_material"
    )
    assert discovery.sent == 1
    # Keep each ID's latest accepted hash, so a real revision and later rollback are changes.
    discovery.materials[0]["content_sha256"] = hashlib.sha256(b"revised-a").hexdigest()
    await research.automations.run(saved["id"], request_id=str(uuid4()), expected_version=1)
    await research.automations.wait_for_idle()
    assert discovery.selections[-1] == ["item-a"]
    assert track["last_accepted_materials"]["item-a"] == hashlib.sha256(b"revised-a").hexdigest()
    discovery.materials = fed_materials("item-a", "item-b", "item-c")
    await research.automations.run(saved["id"], request_id=str(uuid4()), expected_version=1)
    await research.automations.wait_for_idle()
    assert discovery.selections[-1] == ["item-a"]
    assert track["last_accepted_materials"]["item-a"] == hashlib.sha256(b"item-a").hexdigest()


@pytest.mark.asyncio
async def test_registered_feed_seen_union_distinguishes_same_window_and_explicit_manual(tmp_path):
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    discovery.materials = fed_materials(*(f"item-{index}" for index in range(20)))
    saved = await tracking.save({**body(discovery), "theme_id": "fed_press_all"})
    discovery.materials = fed_materials(*(f"item-{index}" for index in range(4, 24)))
    await research.automations.run(saved["id"], request_id=str(uuid4()), expected_version=1)
    await research.automations.wait_for_idle()
    track = research.store.data["discovery_tracks"][saved["id"]]
    assert len(track["last_accepted_materials"]) == 24
    assert discovery.sent == 1
    unchanged = await research.automations.run(saved["id"], trigger="schedule")
    await research.automations.wait_for_idle()
    assert research.automations._run_row(unchanged["id"])["research_status"] == "skipped_unchanged"
    discovery.materials = fed_materials(*(f"item-{index}" for index in range(5, 24)))
    window = await research.automations.run(saved["id"], trigger="schedule")
    await research.automations.wait_for_idle()
    assert (
        research.automations._run_row(window["id"])["research_status"] == "skipped_no_new_material"
    )
    assert discovery.sent == 1
    manual = await research.automations.run(
        saved["id"], request_id=str(uuid4()), expected_version=1
    )
    await research.automations.wait_for_idle()
    assert discovery.sent == 2
    assert discovery.selections[-1] == [item["id"] for item in discovery.materials]
    assert (
        research.automations._run_row(manual["id"])["discovery_selection_state"]
        == "unchanged_current"
    )
    assert len(track["last_accepted_materials"]) == 24


@pytest.mark.asyncio
async def test_registered_feed_manual_once_then_real_scheduled_change(tmp_path, monkeypatch):
    monkeypatch.setattr("app.research_web.qa_acceptance.acceptance_enabled", lambda: True)
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    request = {**body(discovery), "theme_id": "fed_press_all"}
    saved = await tracking.save(request)
    assert discovery.sent == 0
    assert tracking.enable(saved["id"], 1)["enabled"]
    manual_request = str(uuid4())
    first = await research.automations.run(
        saved["id"], request_id=manual_request, expected_version=1
    )
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    replay = await research.automations.run(
        saved["id"], request_id=manual_request, expected_version=1
    )
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    assert replay["id"] == first["id"]
    # Same content with a different acquired snapshot ID cannot trigger another call.
    await research.automations.tick(datetime(2026, 10, 24, 1, tzinfo=UTC))
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    discovery.revision = "actual-new-item"
    research.automations.now = lambda: datetime(2026, 10, 25, 1, tzinfo=UTC)
    await research.automations.tick()
    await research.automations.wait_for_idle()
    assert discovery.sent == 2
    actual = research.automations._run_row(research.automations._row(saved["id"])["last_run_id"])
    assert actual["trigger"] == "schedule"
    assert actual["session_id"]
    assert actual["discovery_source_dataset_id"]
    assert actual["discovery_accepted"] is True
    assert tracking.disable(saved["id"], 1)["enabled"] is False


@pytest.mark.asyncio
async def test_registered_feed_manual_can_repair_completed_incomplete_without_resetting_auto_limit(
    tmp_path,
):
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    saved = await tracking.save({**body(discovery), "theme_id": "fed_press_all"})
    original_detail = research.detail

    async def incomplete(sid):
        result = await original_detail(sid)
        result["research_quality"]["status"] = "incomplete"
        return result

    research.detail = incomplete
    first = await research.automations.run(saved["id"], request_id=str(uuid4()), expected_version=1)
    await research.automations.wait_for_idle()
    first_row = research.automations._run_row(first["id"])
    assert first_row["research_status"] == "completed"
    assert first_row["discovery_quality_status"] == "incomplete"
    track = research.store.data["discovery_tracks"][saved["id"]]
    attempted_day = track["last_attempt_day"]
    research.detail = original_detail
    request_id = str(uuid4())
    repaired = await research.automations.run(
        saved["id"], request_id=request_id, expected_version=1
    )
    await research.automations.wait_for_idle()
    assert discovery.sent == 2
    assert repaired["id"] != first["id"]
    assert research.automations._run_row(repaired["id"])["discovery_accepted"] is True
    assert track["last_attempt_day"] == attempted_day
    assert first_row["discovery_quality_status"] == "incomplete"
    assert track["last_attempt_run_id"] == repaired["id"]
    assert (await research.automations.run(saved["id"], request_id=request_id, expected_version=1))[
        "id"
    ] == repaired["id"]
    assert discovery.sent == 2
    # Scheduled checks still deduplicate and retain the same-day automatic limit.
    await research.automations.run(saved["id"], trigger="schedule")
    await research.automations.wait_for_idle()
    last = research.automations._run_row(research.automations._row(saved["id"])["last_run_id"])
    assert last["research_status"] == "skipped_unchanged"
    discovery.revision = "new-official-content"
    await research.automations.run(saved["id"], trigger="schedule")
    await research.automations.wait_for_idle()
    last = research.automations._run_row(research.automations._row(saved["id"])["last_run_id"])
    assert last["failure_code"] == "discovery_daily_model_limit"
    assert discovery.sent == 2


@pytest.mark.asyncio
async def test_registered_feed_new_manual_never_replays_unknown_attempt(tmp_path):
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    saved = await tracking.save({**body(discovery), "theme_id": "fed_press_all"})
    discovery.state = "execution_outcome_unknown"
    request_id = str(uuid4())
    first = await research.automations.run(saved["id"], request_id=request_id, expected_version=1)
    await research.automations.wait_for_idle()
    assert research.automations._run_row(first["id"])["research_status"] == "interrupted"
    assert discovery.sent == 1
    assert (await research.automations.run(saved["id"], request_id=request_id, expected_version=1))[
        "id"
    ] == first["id"]
    discovery.revision, discovery.state = "new-observed-content", "running"
    second = await research.automations.run(
        saved["id"], request_id=str(uuid4()), expected_version=1
    )
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    assert (
        research.automations._run_row(second["id"])["failure_code"]
        == "discovery_previous_run_unconfirmed"
    )


@pytest.mark.asyncio
async def test_registered_feed_unknown_source_never_calls_model(tmp_path):
    tracking, research, discovery = fed_tracking_setup(tmp_path)
    saved = await tracking.save({**body(discovery), "theme_id": "fed_press_all"})
    discovery.state = "source_unknown"
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 0
    run = research.automations._run_row(research.automations._row(saved["id"])["last_run_id"])
    assert run["failure_code"] == "discovery_track_source_unavailable"


def test_registered_feed_acceptance_does_not_open_other_providers():
    from app.research_web.datahub.contracts import BusinessQuery
    from app.research_web.discovery.fed import approved_query

    query = BusinessQuery(
        capability="external_data", source="ext_fed", parameters={"dataset": "news"}
    )
    assert approved_query(query)
    assert not approved_query(query.model_copy(update={"source": "golddata_intel"}))
    assert not approved_query(query.model_copy(update={"source": "auto"}))
    assert not approved_query(query.model_copy(update={"parameters": {"dataset": "rates"}}))
    assert not approved_query(query.model_copy(update={"allow_fallback": True}))
    from app.research_web.discovery.fed import fresh_observation

    assert fresh_observation(datetime.now(UTC).isoformat())
    for unknown in (None, "unknown", "2026-11-19", "2026-11-19T12:00:00+00:00"):
        assert fresh_observation(unknown) is False


@pytest.mark.asyncio
async def test_registered_feed_real_datahub_path_is_narrow_and_keeps_unknown_dates(
    tmp_path, monkeypatch
):
    import httpx
    from test_discovery import Research

    from app.research_web.datahub import DataHub
    from app.research_web.datahub.contracts import BusinessQuery
    from app.research_web.discovery import DiscoveryService

    calls = []
    raw = b"<rss><channel><item><title>Official release</title><link>https://www.federalreserve.gov/newsevents/pressreleases/test.htm</link><description>Summary.</description></item></channel></rss>"

    def response(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=raw, headers={"content-type": "application/rss+xml"})

    research = Research(tmp_path / "datahub")
    research.datahub = DataHub(research.store, transport=httpx.MockTransport(response))
    sid = research.store.create("fingpt", "RSS source")["id"]
    monkeypatch.setattr("app.research_web.qa_acceptance.acceptance_enabled", lambda: True)
    try:
        discovery = DiscoveryService(research)
        feed = await discovery.registered_feed(sid)
        assert calls == ["https://www.federalreserve.gov/feeds/press_all.xml"]
        assert (
            feed["stale"] is False
        )  # The HTTP observation is current; publication is still unknown.
        assert feed["themes"][0]["materials"][0]["published_at"] is None
        other = BusinessQuery(
            capability="external_data", source="ext_treasury", parameters={"dataset": "rates"}
        )
        with pytest.raises(StoreError) as error:
            await research.datahub.query(sid, "other-source", other)
        assert error.value.code == "qa_acceptance_source_price_unknown"
        assert len(calls) == 1
    finally:
        await research.datahub.close()


@pytest.mark.asyncio
async def test_unknown_fingerprint_is_never_automatically_resent(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))
    discovery.revision, discovery.state = "two", "execution_outcome_unknown"
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    runs = tracking.list()["items"][0]["runs"]
    assert any(row["execution_status"] == "interrupted" for row in runs)
    assert not any(row["accepted"] for row in runs)


@pytest.mark.asyncio
async def test_completed_execution_with_failed_quality_is_not_accepted(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))

    async def detail(sid):
        return {
            "status": "completed",
            "research_quality": {"status": "incomplete"},
            "research_report_delivery": {"status": "unbound"},
        }

    research.detail = detail
    discovery.revision = "two"
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    run = tracking.list()["items"][0]["runs"][0]
    assert run["execution_status"] == "completed"
    assert run["quality_status"] == "incomplete" and run["accepted"] is False


@pytest.mark.asyncio
async def test_restricted_scheduler_never_wakes_unrelated_tasks(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))
    own = research.automations._row(saved["id"])
    foreign = copy.deepcopy(own)
    foreign.update(id="foreign", enabled=True, next_run_at="2026-10-22T00:00:00+00:00")
    research.store.data["automations"]["foreign"] = foreign
    research.automations.eligibility = tracking.eligible
    await research.automations.start()
    assert foreign["next_run_at"] == "2026-10-22T00:00:00+00:00"
    assert research.automations.list_runs()["items"] == []
    with pytest.raises(StoreError) as denied:
        research.automations.enable("foreign")
    assert denied.value.code == "automation_scope_denied"
    with pytest.raises(StoreError):
        await research.automations.run("foreign")


@pytest.mark.asyncio
async def test_changed_model_never_silently_switches_locked_tracking(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))
    discovery.revision = "two"
    research.default_model = {"provider": "deepseek-official", "model": "different"}
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 0
    assert tracking.list()["items"][0]["runs"][0]["failure_code"] == "discovery_model_changed"


@pytest.mark.asyncio
@pytest.mark.parametrize("existing", [False, True])
async def test_save_failure_rolls_back_companion_and_preserves_other_tasks(
    tmp_path, monkeypatch, existing
):
    tracking, research, discovery = setup(tmp_path)
    if existing:
        await tracking.save(body(discovery))
    before = copy.deepcopy(research.store.data)

    def fail():
        raise StoreError("保存失败", "index_failed", 503)

    monkeypatch.setattr(research.store, "save", fail)
    with pytest.raises(StoreError):
        await tracking.save(body(discovery))
    assert research.store.data == before
    assert len(tracking.list()["items"]) == int(existing)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mutation", ["different_task", "old_version", "unbound", "different_hash", "another_turn"]
)
async def test_passed_label_without_current_version_binding_never_accepted(tmp_path, mutation):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))
    original = research.detail

    async def detail(sid):
        result = await original(sid)
        if mutation == "different_task":
            result["research_report_delivery"]["task_id"] = "another-task"
        elif mutation == "old_version":
            result["research_report_versions"][0]["is_current"] = False
        elif mutation == "unbound":
            result["research_report_versions"][0]["quality_binding"] = "unbound"
        elif mutation == "different_hash":
            result["research_report_versions"][0]["files"][0]["sha256"] = "b" * 64
        else:
            research.store.data["receipts"][f"{sid}:frozen-request"]["research_contract"][
                "task_id"
            ] = "a-newer-turn"
        return result

    research.detail = detail
    discovery.revision = "two"
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert tracking.list()["items"][0]["runs"][0]["accepted"] is False


@pytest.mark.asyncio
async def test_unbound_stale_feed_and_recovery_never_start_another_research(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    saved = await tracking.save(body(discovery))
    discovery.revision = "two"
    run = await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    actual = research.automations._run_row(run["id"])
    actual["research_status"] = "running"
    research.automations.resume_executor = tracking.resume
    await research.automations._resume(run["id"])
    assert discovery.sent == 1 and actual["research_status"] == "completed"
    before = discovery.feed

    async def stale(horizon, refresh=False):
        feed = await before(horizon, refresh=refresh)
        feed["stale"] = True
        return feed

    discovery.feed = stale
    await research.automations.run(saved["id"])
    await research.automations.wait_for_idle()
    assert discovery.sent == 1
    assert (
        tracking.list()["items"][0]["runs"][0]["failure_code"]
        == "discovery_track_source_unavailable"
    )


def test_read_probes_never_persist_new_empty_extension(tmp_path):
    tracking, research, _ = setup(tmp_path)
    before = copy.deepcopy(research.store.data)
    assert tracking.list() == {"items": []}
    assert tracking.has_enabled() is False
    assert research.store.data == before
    assert "discovery_tracks" not in research.store.data


@pytest.mark.asyncio
async def test_weekly_schedule_is_the_approved_friday_even_when_saved_on_monday(tmp_path):
    tracking, research, discovery = setup(tmp_path)
    research.automations.now = lambda: datetime(2026, 10, 19, tzinfo=UTC)
    saved = await tracking.save({**body(discovery), "frequency": "weekly"})
    assert saved["schedule"]["weekday"] == 4
    assert saved["schedule"]["timezone"] == "Asia/Shanghai"


@pytest.mark.asyncio
@pytest.mark.parametrize("check_proof", ["bound", "missing_check", "mismatched_check"])
async def test_real_host_quality_projection_accepts_exact_bound_report_without_public_check_digest(
    tmp_path,
    check_proof,
):
    from app.research_web.research_evidence import evidence_index
    from app.research_web.research_quality import make_contract
    from app.research_web.research_quality_service import (
        check_quality,
        quality_result,
        quality_versions,
        report_delivery,
    )
    from app.research_web.resources.research_report import write_research_report

    tracking, research, discovery = setup(tmp_path)
    research.lock = asyncio.Lock()
    saved = await tracking.save(body(discovery))
    original_execute = discovery.execute

    async def detail(sid):
        receipt = research.store.data["receipts"][f"{sid}:frozen-request"]
        root = research.store.directory(sid)
        manifest = json.loads((root / "outputs/research-report.json").read_text())
        delivery = {
            "task_id": receipt["research_contract"]["task_id"],
            "required_formats": ["html"],
            "files": [{**item, "valid": True} for item in manifest["artifacts"]],
        }
        files = research.store.files(sid)
        sources = evidence_index(files, [], [])
        quality = quality_result(research, sid, receipt, files, sources, delivery)
        report = quality.pop("report")
        assert quality["status"] == "passed", quality["issues"]
        assert "report_content_sha256" not in quality
        return {
            "status": "completed",
            "research_quality": quality,
            "research_report": report,
            "research_report_versions": quality_versions(research, sid),
            "research_report_delivery": report_delivery(
                research, sid, receipt, report["content_sha256"]
            ),
        }

    async def execute(hid, request_id):
        result = await original_execute(hid, request_id)
        sid = result["session_id"]
        root = research.store.directory(sid)
        research.store.session(sid)["delivery_key"] = "frozen-request"
        receipt = research.store.data["receipts"][f"{sid}:frozen-request"]
        receipt["research_contract"] = make_contract(
            "a" * 24, "风险", ["风险"], "2026-10-23", "deep"
        )
        receipt["delivery"] = {"task_id": "a" * 24, "required_formats": ["html"]}
        receipt["quality_checks"], receipt["quality_archives"] = {}, {}
        (root / "inputs/risk.txt").write_text("存在经营不确定性。", encoding="utf-8")
        source = evidence_index(research.store.files(sid), [], [])[0]
        write_research_report(
            root / "outputs",
            {
                "task_id": "a" * 24,
                "title": "风险",
                "as_of": "2026-10-23",
                "required_sections": ["风险"],
                "sections": [
                    {
                        "id": "risk",
                        "heading": "风险",
                        "text": "存在经营不确定性。",
                        "citations": [source["id"]],
                    }
                ],
                "notes": [
                    {"stage_id": "risk", "text": "存在经营不确定性。", "citations": [source["id"]]}
                ],
                "coverage": [
                    {
                        "requirement_id": "r1",
                        "section_ids": ["risk"],
                        "excerpt": "存在经营不确定性。",
                    }
                ],
                "sources": [{"id": source["id"], "title": source["title"]}],
                "missing": [],
            },
            formats=["html"],
        )
        checked = await check_quality(research, sid)
        assert checked["status"] == "passed" and checked["report_delivery"]["status"] == "bound"
        assert checked["report_content_sha256"]
        if check_proof == "missing_check":
            receipt["quality_checks"].clear()
        elif check_proof == "mismatched_check":
            checked["report_content_sha256"] = "b" * 64
        return result

    research.detail, discovery.execute = detail, execute
    discovery.revision = "two"
    actual = research.automations._new_run(
        saved["id"], trigger="manual", scheduled_for=None, retry_of=None, status="running"
    )
    await tracking.execute(research.automations.get(saved["id"]), actual)
    run = tracking.list()["items"][0]["runs"][0]
    assert run["quality_status"] == "passed"
    assert run["accepted"] is (check_proof == "bound")


def test_management_impact_live_tenant_and_revocation(impact_server, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import httpx
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from app.research_web import tenant_policy
    from app.research_web.automation.models import AutomationError
    from app.research_web.automation.routes import router
    from app.research_web.automation.service import AutomationService
    from app.research_web.discovery.tracking import TRACK_SCHEMA, DiscoveryTracking, _sha
    from app.research_web.multiuser.gateway import create_gateway
    from app.research_web.multiuser.runtime import Backend
    from app.research_web.store import Store
    from tests.research_web.test_multiuser_gateway import login

    _, accounts, pool, (_, alice, bob), forwarded = impact_server
    tenant = FastAPI()
    tenant.include_router(router)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_USER", alice.id)
    monkeypatch.setenv("RWB_TENANT_SERVICE_ONLY", "0")
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    monkeypatch.setenv("RWB_DISCOVERY_TRACKING_ENABLED", "1")
    monkeypatch.setattr(tenant_policy, "_gateway_key", lambda: "test-gateway")
    automation = AutomationService(Store(tmp_path / "tenant"), scheduler=False)
    research = SimpleNamespace(automations=automation, store=automation.store)
    from app.research_web.service import ResearchService

    research.discovery_tracking_allowed = ResearchService.discovery_tracking_allowed
    research.discovery_tracking = DiscoveryTracking(research, None)
    automation.eligibility = research.discovery_tracking.eligible
    tenant.state.research = research
    data = automation.store.data
    definition = {
        "workspace_id": "research",
        "id": "d",
        "name": "private-title",
        "target": {"kind": "research_task"},
        "mcp_tools": [],
        "delivery": {"channel_ids": [], "include_attachments": False},
    }
    data["automations"]["d"] = definition
    snapshot = automation._definition_snapshot(definition)
    data.setdefault("discovery_tracks", {})["d"] = {
        "schema": TRACK_SCHEMA,
        "automation_id": "d",
        "definition_sha256": _sha(snapshot),
    }
    assert automation.eligibility(definition)
    run = {
        "id": "r",
        "automation_id": "d",
        "created_at": 1,
        "definition_snapshot": snapshot,
        "research_status": "failed",
        "failure_code": "service_stopped",
    }
    runs = data["automation_runs"]
    runs["r"] = run
    runs["old"] = dict(run, id="old", definition_snapshot=dict(snapshot, name="other"))
    data["automations"]["general"] = dict(
        definition, id="general", target={"kind": "report_workflow", "id": "w", "version": 1}
    )
    runs["hidden"] = dict(
        run,
        id="hidden",
        automation_id="general",
        definition_snapshot=data["automations"]["general"],
        report_run_id="p",
    )
    revoke = None

    @tenant.exception_handler(AutomationError)
    async def disabled(request, exc):
        return JSONResponse({"code": exc.code}, status_code=exc.status)

    @tenant.middleware("http")
    async def check(request, call_next):
        denied = await tenant_policy.check_request(request)
        if denied is not None:
            return denied
        response = await call_next(request)
        if revoke:
            revoke()
        return response

    backend = Backend("http://tenant", "test-gateway")
    pool.backend_for_readonly = AsyncMock(return_value=backend)
    pool.request_started = AsyncMock(return_value="ticket")
    pool.request_finished = AsyncMock()
    upstream = httpx.AsyncClient(transport=httpx.ASGITransport(app=tenant))
    gateway = create_gateway(accounts, pool, origin="http://localhost", upstream=upstream)
    url = "/api/server/system/impact"
    with TestClient(gateway, base_url="http://localhost") as browser:
        assert login(browser).status_code == 200
        assert browser.get(url, headers={"X-RWB-Page-User": bob.id}).status_code == 401
        pool.backend_for_readonly.assert_not_awaited()
        result = browser.get(url)
        assert result.status_code == 200, result.text
        (row,) = result.json()["tasks"]
        assert row["run_id"] == "r" and row["reason"] == "service_stopped" and row["actions"] == []
        assert "private-title" not in result.text and "technical" not in row
        for status, code in (
            ("blocked", "discovery_daily_model_limit"),
            ("incomplete", "session_incomplete"),
            ("invalid", "session_invalid"),
            ("disconnected", "session_disconnected"),
            ("interrupted", "discovery_execution_unknown"),
        ):
            run.update(research_status=status, failure_code=code)
            (row,) = browser.get(url).json()["tasks"]
            assert (row["status"], row["reason"]) == (status, code)
        run.update(
            research_status="completed",
            failure_code=None,
            discovery_accepted=False,
            discovery_notification="action_required",
        )
        (row,) = browser.get(url).json()["tasks"]
        assert row["status"] == "action_required" and row["reason"] == "discovery_not_accepted"
        run.update(discovery_accepted=True, discovery_notification="meaningful_change")
        assert browser.get(url).json() == {"tasks": []}
        run.update(research_status="failed", failure_code="private_failure_detail")
        assert browser.get(url).json()["tasks"][0]["reason"] == "unknown"
        pool.backend_for_readonly.return_value = Backend("http://tenant", "")
        assert browser.get(url).status_code == 503
        pool.backend_for_readonly.return_value = backend
        data["discovery_tracks"].pop("d")
        assert browser.get(url).json() == {"tasks": []}
        monkeypatch.setenv("RWB_TENANT_USER", bob.id)
        assert browser.get(url).status_code == 403
        monkeypatch.setenv("RWB_TENANT_USER", alice.id)
        for key in ("RWB_TENANT_SERVICE_ONLY", "RWB_DISCOVERY_TRACKING_ENABLED"):
            with monkeypatch.context() as context:
                context.setenv(key, "1" if key.endswith("ONLY") else "0")
                assert browser.get(url).status_code == 403
        pool.backend_for_readonly.return_value = Backend("http://tenant", "invalid")
        assert browser.get(url).status_code == 403
        pool.backend_for_readonly.return_value = backend
        pool.backend_for_readonly.side_effect = RuntimeError("cold")
        assert browser.get(url).status_code == 503
        pool.backend_for_readonly.side_effect = None

        def require_change():
            accounts.update_user_governance(alice.id, must_change_password=True)

        revoke = require_change
        assert browser.get(url).status_code == 403
        count = pool.request_started.await_count
        assert browser.get(url).status_code == 403
        assert pool.request_started.await_count == count
        accounts.update_user_governance(alice.id, must_change_password=False)

        def disable():
            accounts.set_enabled(alice.id, False)

        revoke = disable
        result = browser.get(url)
        assert result.status_code in (401, 403) and "tasks" not in result.text
        assert pool.request_finished.await_count == pool.request_started.await_count
        assert not pool.users and not forwarded
