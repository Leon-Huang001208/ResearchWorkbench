"""Cross-project sample reuse, pending receipts and concurrent account ownership."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from tests.research_web.research_rsi_cases import act, ok, reopen, request
from tests.research_web.research_rsi_flow_cases import (
    account_inputs,
    approve_simulation,
    freeze_options,
    place_order,
    prepared,
    review,
    reviewed,
    run,
    start_simulation,
)


def _tune(api):
    url, options = prepared(api, request_id="tuning-project")
    tuned = run(api, url, dict(options, sample_use="tuning"))
    assert tuned["result"]["status"] == "complete"
    return url, tuned


def _approved(api, key):
    url, version, opinion = reviewed(api, request_id=key)
    decision = act(
        api,
        url,
        "decide",
        review_id=opinion,
        decision="approve",
        reason="已独立重放",
        resume="重新核实样本",
    )
    vehicle, events, account = account_inputs()
    inputs = {
        "decision_id": decision["id"],
        "vehicle": vehicle,
        "events": events,
        "account": account,
    }
    report = act(api, url, "backtest", **inputs)
    assert report["result"]["status"] == "complete"
    return url, version, report["id"], inputs


def _conflict(response, code):
    assert response.status_code == 409, response.text[:350]
    assert response.json()["error"]["code"] == code


class RsiBoundaryCases:
    def test_rsi_other_draft_tuning_prevents_independent_review(self, draft_api):
        api = draft_api
        other, tuned = _tune(api)
        reopen(api)
        url, options = prepared(api, request_id="holdout-project")
        assert url != other
        candidate = run(api, url, options)
        assert candidate["result"]["periods"] == tuned["result"]["periods"]
        opinion = review(api, url, options, candidate["id"], tainted=True)
        assert opinion["result"]["status"] == "partial"
        assert not opinion["result"]["independent"]

    def test_rsi_other_draft_tuning_invalidates_existing_approval(self, draft_api):
        api = draft_api
        url, _, _, inputs = _approved(api, "approved-project")
        before = ok(api.get(url))
        other, _ = _tune(api)
        assert other != url
        reopen(api)
        body = request("backtest", before["revision"], **inputs)
        _conflict(api.post(url, json=body), "stale_input")
        assert ok(api.get(url))["records"] == before["records"]

    def test_rsi_pending_order_preserves_draft_and_receipt_path(self, draft_api):
        api = draft_api
        url, version, report, _ = _approved(api, "pending-project")
        start_id = start_simulation(api, url, version, report)
        order = place_order(api, url, start_id)
        detail = url.removesuffix("/rsi")
        original = ok(api.get(detail))
        edit = {"question": "修改研究问题", "as_of": original["as_of"], "request_id": "edit"}
        _conflict(api.patch(detail, json=edit), "draft_running")
        reopen(api)
        assert ok(api.get(detail)) == original
        fill = act(
            api,
            url,
            "event",
            start_id=start_id,
            event_id="fill",
            event=dict(kind="fill", fee=2, **order),
        )
        assert fill["result"]["pending"] == [order["order_id"]]
        act(
            api,
            url,
            "event",
            start_id=start_id,
            event_id="settle",
            event={"kind": "settle", "order_id": order["order_id"]},
        )
        statement = {
            "cash": 8998,
            "positions": {"ETF1": 100},
            "fees": 2,
            "pending": [],
            "settlement": 0,
        }
        result = act(api, url, "reconcile", start_id=start_id, statement=statement)["result"]
        assert result["reconciled"] and not result["pending"] and not result["differences"]
        act(api, url, "event", start_id=start_id, event_id="end", event={"kind": "end"})
        assert ok(api.patch(detail, json=edit))["question"] == edit["question"]

    def test_rsi_rechecking_ended_run_cannot_hide_active_order(self, draft_api):
        api = draft_api
        url, version, report, _ = _approved(api, "reused-account")
        first = start_simulation(api, url, version, report)
        statement = {"cash": 10000, "positions": {}, "fees": 0, "settlement": 0, "pending": []}
        act(api, url, "reconcile", start_id=first, statement=statement)
        act(api, url, "event", start_id=first, event_id="end", event={"kind": "end"})
        second = start_simulation(api, url, version, report)
        assert first != second
        order = place_order(api, url, second)
        checked = act(api, url, "reconcile", start_id=first, statement=statement)["result"]
        assert checked["state"] == "ended" and checked["reconciled"]
        before = ok(api.get(url))
        body = request("freeze", before["revision"], **freeze_options(version, report))
        _conflict(api.post(url, json=body), "rsi_account_invalid")
        assert ok(api.get(url))["records"] == before["records"]
        cancelled = act(
            api,
            url,
            "event",
            start_id=second,
            event_id="cancel",
            event={"kind": "cancel", "order_id": order["order_id"]},
        )
        assert not cancelled["result"]["pending"]

    def test_rsi_concurrent_drafts_cannot_start_same_account(self, draft_api, monkeypatch):
        from app.research_web.research_rsi import simulation

        api = draft_api
        commands = {}
        for key in ("first", "second"):
            url, version, report, _ = _approved(api, key)
            approval = approve_simulation(api, url, version, report)
            commands[url] = request("start", ok(api.get(url))["revision"], approval_id=approval)
        assert len(commands) == 2
        # Both requests pass initial admission before either can commit.
        ready = Barrier(2, timeout=10)
        apply = simulation.apply

        def synchronized(action, payload, context):
            result = apply(action, payload, context)
            if action == "start":
                ready.wait()
            return result

        monkeypatch.setattr(simulation, "apply", synchronized)
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(api.post, url, json=body) for url, body in commands.items()]
            responses = sorted((task.result() for task in tasks), key=lambda r: r.status_code)
        assert ok(responses[0])["records"][-1]["result"]["state"] == "running"
        _conflict(responses[1], "account_running")
        reopen(api)
        starts = [
            r for url in commands for r in ok(api.get(url))["records"] if r["action"] == "start"
        ]
        assert len(starts) == 1
