"""RSI acceptance against public routes, using isolated sample material only."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest

from app.research_web.store import Store, StoreError

DRAFTS = "/api/research/research-drafts"
SAMPLE = {"source_id": "rsi-sample", "version": "1"}


def ok(response, expected=200):
    assert response.status_code == expected, response.text[:500]
    return response.json()


def project(api, **changes):
    body = dict(
        SAMPLE, question="复核月末减仓规则", as_of="2026-12-28T08:30:00+08:00", request_id="new"
    )
    draft = ok(api.post(DRAFTS, json={**body, **changes}), 201)
    return f"{DRAFTS}/{draft['id']}/rsi"


def request(action="extract", revision=0, **payload):
    return {
        "action": action,
        "expected_revision": revision,
        "request_id": f"r{revision}",
        "payload": payload,
    }


def reopen(api):
    research = api.app.state.research
    research.store = Store(research.store.root)


def act(api, url, action, **payload):
    before = ok(api.get(url))
    body = request(action, before["revision"], **payload)
    after = ok(api.post(url, json=body))
    assert after["revision"] == before["revision"] + 1
    assert after["records"][:-1] == before["records"]
    record = after["records"][-1]
    assert record["action"] == action and record["mode"] == "sample"
    assert record["actor"] == "alice" and record["created_at"] and record["id"]
    assert record["result"]["status"] in {"complete", "partial", "blocked"}
    for gap in record["result"]["gaps"]:
        assert all(gap[key] for key in ("completed", "blocked", "impact", "resume"))
    return record


class RsiApiCases:
    def test_rsi_evidence_round_trip(self, draft_api):
        api = draft_api
        assert any(
            all(s[k] == v for k, v in SAMPLE.items()) and s["sample"]
            for s in ok(api.get(DRAFTS + "/sources"))["items"]
        )
        url = project(api)
        extracted = act(api, url, "extract")
        result = extracted["result"]
        assert result["coverage"]["denominator"] >= result["coverage"]["numerator"] > 0
        assert result["key_verification"]["numerator"] == 0
        items = result["items"]
        assert {"formula", "table", "footnote", "reference"} <= {item["kind"] for item in items}
        assert len({item["id"] for item in items}) == len(items)
        count = 0
        for item in items:
            page = ok(api.get(f"{url}/pages/{item['page']}"))
            assert all(page[k] == v for k, v in SAMPLE.items())
            assert page["page"] == item["page"] and item["locator"]
            assert item["quote"] and item["quote"] in page["text"]
            assert item["verification"]["decision"] == "pending"
            if item["key"]:
                count += 1
                verification = act(
                    api,
                    url,
                    "verify",
                    extract_id=extracted["id"],
                    item_id=item["id"],
                    decision="confirmed",
                    reason="原文一致",
                )
                assert extracted["id"] in verification["inputs"]
                assert verification["result"]["key_verification"]["numerator"] == count
        assert count == result["key_verification"]["denominator"] > 0
        reopen(api)
        saved = ok(api.get(url))["records"]
        assert saved[0] == extracted and saved[-1] == verification
        for item in saved[-1]["result"]["items"]:
            if item["key"]:
                check = item["verification"]
                assert check["decision"] == "confirmed" and check["reason"] == "原文一致"
                assert check["actor"] == "alice" and check["at"]

    def test_rsi_replay_and_isolation(self, draft_api):
        api = draft_api
        url = project(api)
        initial = api.get(url)
        assert {"private", "no-store"} <= set(initial.headers["Cache-Control"].split(", "))
        assert ok(initial)["records"] == [] and initial.json()["revision"] == 0
        body = request()
        saved = ok(api.post(url, json=body))
        reopen(api)
        assert ok(api.post(url, json=body)) == saved
        assert api.post(url, json=dict(body, action="verify")).status_code == 409
        assert api.post(url, json=dict(body, request_id="stale")).status_code == 409
        assert ok(api.get(url))["records"] == saved["records"]
        page = saved["records"][0]["result"]["items"][0]["page"]
        api.app.state.report_principal_resolver = lambda request: {"principal_id": "bob"}
        for response in (api.get(url), api.post(url, json=body), api.get(f"{url}/pages/{page}")):
            assert response.status_code == 404
            assert saved["records"][0]["id"] not in response.text

    def test_rsi_atomic_write_and_retry(self, draft_api, monkeypatch):
        api = draft_api
        url = project(api)
        with monkeypatch.context() as patch:
            patch.setattr("os.replace", Mock(side_effect=OSError("interrupted")))
            assert api.post(url, json=request()).status_code == 503
        assert ok(api.get(url))["records"] == []
        reopen(api)
        assert ok(api.get(url))["records"] == []
        ready = Barrier(3, timeout=10)

        def send(_):
            ready.wait()
            return api.post(url, json=request())

        with ThreadPoolExecutor(max_workers=3) as pool:
            replies = list(pool.map(send, range(3)))
        reopen(api)
        actual = ok(api.get(url))
        assert actual["revision"] == len(actual["records"]) == 1
        assert all(ok(reply) == actual for reply in replies)

    def test_rsi_rejects_untrusted_promotion(self, draft_api):
        api = draft_api
        url = project(api)
        for body in (
            dict(request(), mode="real"),
            dict(request(), actor="reviewer"),
            request("start", approval_id="fake"),
            request(
                "verify",
                extract_id="missing",
                item_id="fake",
                decision="confirmed",
                reason="unknown",
            ),
        ):
            assert api.post(url, json=body).status_code in (403, 404, 409, 422)
            assert ok(api.get(url))["records"] == []

    def test_rsi_unmatched_quote_cannot_be_confirmed(self):
        from app.research_web.research_rsi.evidence import apply

        candidate = {
            "kind": "formula",
            "page": 1,
            "locator": "表1",
            "quote": "PB达到80%即减仓",
            "rule": "减仓",
            "key": True,
        }
        doc = dict(SAMPLE, pages=[{"page": 1, "text": "原文未给出阈值"}])
        context = {
            "owner": "alice",
            "actor": "alice",
            "draft": {"source": SAMPLE},
            "mode": "sample",
            "now": "2026-12-28T12:00:00Z",
            "records": [],
            "read_source": lambda draft: doc,
            "extract": lambda document: [candidate],
            "readiness": None,
        }
        result = apply("extract", {}, context)
        assert result["gaps"] and result["status"] != "complete"
        assert result["key_verification"]["numerator"] == 0
        context["records"].append(
            {
                "id": "e",
                "action": "extract",
                "result": result,
                "actor": "alice",
                "mode": "sample",
                "created_at": context["now"],
                "inputs": [],
            }
        )
        with pytest.raises(StoreError):
            apply(
                "verify",
                {
                    "extract_id": "e",
                    "item_id": result["items"][0]["id"],
                    "decision": "confirmed",
                    "reason": "未找到",
                },
                context,
            )

    def test_rsi_global_and_local_stop(self, draft_api):
        api = draft_api
        first = project(api)
        second = project(api, request_id="second", question="复核行业轮动")
        controls = DRAFTS + "/rsi-controls"
        local = {"scope": "project", "draft_id": first.split("/")[-2], "reason": "局部故障"}
        whole = {"scope": "global", "reason": "待核对在途"}

        def change(action, **scope):
            revision = ok(api.get(controls))["revision"]
            body = request(action, revision, **scope)
            saved = ok(api.post(controls, json=body))
            assert ok(api.post(controls, json=body)) == saved
            return saved

        change("stop", **local)
        change("stop", **whole)
        reopen(api)
        for url in (first, second):
            assert api.post(url, json=request()).status_code in (403, 409)
            assert not ok(api.get(url))["records"]
        state = change("resume_research", **whole)
        assert not state["global"]["research_paused"] and state["global"]["simulation_paused"]
        assert api.post(first, json=request()).status_code in (403, 409)
        act(api, second, "extract")
        change("resume_research", **local)
        act(api, first, "extract")
        reopen(api)
        assert ok(api.get(controls))["projects"][local["draft_id"]]["simulation_paused"]

    def test_rsi_budget_reservations_and_settlement(self, tmp_path):
        from app.research_web.research_rsi.controls import reserve, settle

        store = Store(tmp_path)
        terms = {"limit": 100, "upper_bound": 80, "failure_charge": 7}
        for key in terms:
            with pytest.raises(StoreError):
                reserve(store, "alice", key, **{**terms, key: None})
        ready = Barrier(2, timeout=10)

        def compete(key):
            ready.wait()
            try:
                reserve(store, "alice", key, **terms)
            except StoreError:
                return None
            return key

        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = list(filter(None, pool.map(compete, ("left", "right"))))
        assert len(winners) == 1
        key = winners[0]
        pending = settle(store, "alice", key, "unknown")
        assert pending["reserved"] == 80
        store = Store(tmp_path)
        with pytest.raises(StoreError):
            reserve(store, "alice", "third", **terms)
        failed = settle(store, "alice", key, "failed")
        assert failed["charged"] == 7 and failed["reserved"] == 0
        assert settle(store, "alice", key, "failed") == failed
        reserve(store, "alice", "next", **dict(terms, upper_bound=93))
        assert settle(store, "alice", "next", "success", amount=93)["charged"] == 93
        with pytest.raises(StoreError):
            reserve(store, "alice", "over", **terms)

    def test_rsi_monthly_binding_checks_snapshot_and_authorization(
        self, tmp_path, draft_api, monkeypatch
    ):
        from datetime import UTC, datetime
        from types import SimpleNamespace

        from app.research_web.datahub.readiness import ReadinessEvidence
        from app.research_web.datahub.readiness_receipts import RecordedValidation, bind_readiness
        from app.research_web.host_wiring import ProductionDailyReadinessHost
        from app.research_web.market_store import (
            DatasetIdentity,
            Fact,
            MarketStoreService,
            ReadResult,
            StoreScope,
        )
        from app.research_web.research_rsi.data_adapter import can_read, readiness

        cutoff = datetime(2024, 12, 31, 23, 59, 59, 999999, tzinfo=UTC)
        owner = "alice"
        store = SimpleNamespace(data={"owner_id": owner}, root=tmp_path)
        daily = ProductionDailyReadinessHost(SimpleNamespace(store=store)).default_host
        wrong = readiness(store, owner, "pb", "2024-12", cutoff, daily_host=daily)
        assert wrong["reason"] == "frequency_mismatch" and "value" not in wrong
        scope = StoreScope(owner, "personal", "test", "a" * 64)
        dataset = DatasetIdentity(
            "valuation",
            "H00922.CSI",
            "CN",
            "monthly",
            "ratio",
            "none",
            "raw",
            "b" * 64,
            ("volatility", "pb"),
        )
        permitted = True
        revision = False
        calls = []

        class Backend:
            def read_range(self, scope, dataset, start, end, *, as_of):
                calls.append((start, end, as_of))
                stamp = as_of.replace(day=1)
                values = {"pb": str(len(calls) if revision else 2), "volatility": "0.4"}
                facts = tuple(
                    Fact(field, start, "monthly", values[field], stamp, stamp, "one", "c" * 64)
                    for field in dataset.metrics
                )
                return ReadResult(facts, (), as_of)

        def receipts(key, cutoff):
            stamp = cutoff.replace(day=1)
            evidence = ReadinessEvidence(key, stamp, "capture", stamp, "validate", "rule", True)
            return (RecordedValidation(stamp, evidence),)

        service = MarketStoreService(Backend(), lambda *_: permitted)
        binding = bind_readiness(
            actor=owner,
            scope=scope,
            dataset=dataset,
            service=service,
            authorize=lambda *_: True,
            receipts=receipts,
        )
        store.rsi_data_binding = lambda *_: binding
        point = readiness(store, owner, "pb", "2024-12", cutoff)
        assert point["value"] == 2 and point["version"] and point["evidence_refs"]
        assert calls == [(cutoff.date(), cutoff.date(), cutoff)] * 2
        result = {"fields": [{"field": "pb", "points": [point]}]}
        assert can_read(store, owner, result)
        target, window = check_target_binding(store, owner, binding)
        # Seed only a persisted receipt. No check_data record can mask a missing event permission check.
        with monkeypatch.context() as patch:
            personal, _, url = upload_fixture(draft_api, patch, tmp_path)
            receipt = {
                "id": "synthetic-receipt",
                "action": "event",
                "mode": "real",
                "generation": 0,
                "inputs": [],
                "result": {"event": {"kind": "signal"}, "signal_window": window, "gaps": []},
            }
            personal.data.setdefault("research_rsi", {}).setdefault(owner, {})[
                url.split("/")[-2]
            ] = {"records": [receipt], "requests": {}}
            personal.rsi_target_binding = lambda *_: target
            before = ok(draft_api.get(url))
            assert (
                before["mode"] == "real"
                and before["records"][0]["result"]["signal_window"] == window
            )
            permitted = False
            denied = draft_api.get(url)
            assert denied.status_code == 403 and denied.json()["error"]["code"] == "data_denied"
            assert "signal_window" not in denied.text and "synthetic-receipt" not in denied.text
            permitted = True
        revision = True
        changed = readiness(store, owner, "pb", "2024-12", cutoff)
        assert changed["reason"] == "revision_changed" and "value" not in changed
        permitted = False
        assert not can_read(store, owner, result)

    def test_rsi_pdf_requires_grant_and_budget(self, draft_api, monkeypatch, tmp_path):
        from app.research_web.research_rsi import sources

        api = draft_api
        with monkeypatch.context() as patch:
            store, sid, url = upload_fixture(api, patch, tmp_path)
            assert "Synthetic valuation evidence" in ok(api.get(url + "/pages/1"))["text"]
            outbound = Mock(side_effect=AssertionError("external model called"))
            patch.setattr(sources, "extract", outbound)
            policy = {
                "allowed": True,
                "recipient": "https://example.invalid",
                "model": "fixture",
                "expires_at": "2099-12-31T00:00:00+00:00",
                "preference_version": "1",
                "free": False,
                "failure_charge": 2,
                "fixed_charge": 5,
                "upper_bound": 10,
            }
            for revision in (0, 1):
                if revision:
                    patch.setattr(sources, "extraction_policy", lambda *_: policy)
                body = request(revision=revision)
                record = ok(api.post(url, json=body))["records"][-1]
                assert record["result"]["status"] == "blocked" and record["result"]["gaps"]
                outbound.assert_not_called()
            budget = ok(api.get(DRAFTS + "/rsi-controls"))["budget"]
            assert not budget["entries"] and budget["charged"] == budget["reserved"] == 0
            store.soft_delete(sid)
            assert ok(api.get(url)) == {
                "id": url.split("/")[-2],
                "status": "draft",
                "reason": "source_revoked",
            }
            for response in (api.get(url + "/pages/1"), api.post(url, json=body)):
                assert (
                    response.status_code == 403
                    and "Synthetic valuation evidence" not in response.text
                ), (response.status_code, response.text[:200])


def upload_fixture(api, patch, tmp_path):
    from contextlib import nullcontext
    from hashlib import sha256
    from types import SimpleNamespace

    from reportlab.pdfgen.canvas import Canvas

    research = api.app.state.research
    store = Store(tmp_path / "personal")
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    # Isolate a previously uploaded synthetic PDF from the zero-session draft fixture.
    patch.setattr(research, "store", store)
    patch.setattr(research, "report_workflows", SimpleNamespace(catalog=catalog), raising=False)
    sid = store.create("claw", "report")["id"]
    relative = "inputs/0123456789ab-valuation.pdf"
    path = store.directory(sid) / relative
    pdf = Canvas(str(path))
    pdf.drawString(72, 730, "Synthetic valuation evidence")
    pdf.save()
    version = sha256(path.read_bytes()).hexdigest()
    fid = sha256(relative.encode()).hexdigest()[:24]
    store.session(sid)["upload_receipts"] = {
        fid: {"session_id": sid, "principal": "alice", "path": relative, "sha256": version}
    }
    store.files(sid)
    store.save()
    url = project(api, source_id="upload:" + version, version=version)
    return store, sid, url


def check_target_binding(store, owner, binding):
    from dataclasses import replace
    from functools import partial

    from app.research_web.research_rsi import coverage, data_adapter
    from tests.research_web.research_rsi_flow_cases import WINDOW

    source = {"source_id": "fixture", "version": "1"}
    market = "HSSCSOY"
    rule = dict(WINDOW, market="H00922.CSI", frequency="monthly", decision="month_end_utc")
    confirmed = {"verification": {"decision": "confirmed"}}
    evidence = dict(source, status="complete", items=[confirmed], data_rule=rule)
    context = {
        "mode": "real",
        "draft": {"source": source, "as_of": "2025-01-01"},
        "records": [{"action": "verify", "mode": "real", "id": "v", "result": evidence}],
        "now": "2025-01-01T00:00:00Z",
        "readiness": partial(data_adapter.readiness, store, owner),
    }
    payload = dict(WINDOW, extract_id="v", target_market=market)
    for reason in ("missing_target_binding", "identity_mismatch"):
        result = coverage.apply("check_data", payload, context)
        assert result["status"] == "blocked" and result["gaps"]
        assert all(f["missing_reasons"] == {reason: 60} for f in result["fields"])
        store.rsi_target_binding = lambda *_: binding
    target = replace(binding, dataset=replace(binding.dataset, asset=market))
    store.rsi_target_binding = lambda who, field, name: (
        target if who == owner and name == market else None
    )
    result = coverage.apply("check_data", payload, context)
    assert result["status"] == "complete" and data_adapter.can_read(store, owner, result)
    assert result["target_market"] == result["input_market"] == market
    assert result["data_rule"]["market"] == "H00922.CSI"
    assert [f["available"] for f in result["fields"]] == [60, 60]
    assert all(p["market"] == market for f in result["fields"] for p in f["points"])
    window = coverage.simulation_window(
        dict(context, now="2025-02-01T00:00:00Z"), result, "2025-01"
    )
    assert window["status"] == "complete" and window["start_month"] == "2020-02"
    assert window["end_month"] == "2025-01" and result["end_month"] == "2024-12"
    for original, rolling in zip(result["fields"], window["fields"], strict=True):
        assert original["points"][1:] == rolling["points"][:-1]
    store.rsi_target_binding = lambda *_: binding
    assert not data_adapter.can_read(store, owner, result)
    assert not data_adapter.can_read(store, owner, window)
    return target, window
