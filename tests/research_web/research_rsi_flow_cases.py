"""Replay sample evidence through the API. No simulated observation is a live approval."""

from datetime import UTC, datetime, timedelta

import pytest

from tests.research_web.research_rsi_cases import DRAFTS, act, ok, project, reopen, request

WINDOW = {"fields": ["pb", "volatility"], "end_month": "2024-12", "months": 60}
INBOX = DRAFTS + "/review-inbox"


def expires():
    return (datetime.now(UTC) + timedelta(days=7)).isoformat()


def login(api, owner):
    api.app.state.report_principal_resolver = lambda request: {"principal_id": owner}


def verified(api, **changes):
    url = project(api, **changes)
    extract = act(api, url, "extract")
    for item in extract["result"]["items"]:
        latest = act(
            api,
            url,
            "verify",
            extract_id=extract["id"],
            item_id=item["id"],
            decision="confirmed",
            reason="原文一致",
        )
    return url, latest["id"]


def rejected(api, url, action, **payload):
    before = ok(api.get(url))
    body = request(action, before["revision"], **payload)
    response = api.post(url, json=body)
    assert response.status_code in (403, 404, 409, 422), response.text[:350]
    assert ok(api.get(url))["records"] == before["records"]


def prepared(api, **changes):
    login(api, "bob")
    project(api, request_id="bob-source")
    login(api, "alice")
    url, verified_id = verified(api, **changes)
    coverage = act(api, url, "check_data", extract_id=verified_id, **WINDOW, sample_case="complete")
    assert coverage["result"]["status"] == "complete"
    assignment = act(api, url, "assign_review", reviewer_id="bob", expires_at=expires())
    options = {
        "coverage_id": coverage["id"],
        "assignment_id": assignment["id"],
        "tolerance": {"absolute": 0, "relative": 0},
        "sample_use": "holdout",
    }
    return url, options


def run(api, url, options, variant="original", **parameters):
    return act(api, url, "reproduce", **options, variant=variant, parameters=parameters)


def reviewed(api, **changes):
    url, options = prepared(api, **changes)
    original = run(api, url, options)
    return url, original["id"], review(api, url, options, original["id"])["id"]


def review(api, url, options, run_id, tainted=False):
    payload = {
        "run_id": run_id,
        "counterexamples": ["样本起点变化可能改变分位"],
        "conclusion": "pass",
        "sample_use": "holdout",
    }
    inbox = INBOX + "/" + options["assignment_id"]
    assert api.get(inbox).status_code in (403, 404)
    login(api, "bob")
    assert api.get(url).status_code == 404
    review_input = ok(api.get(inbox))
    assert run_id in {record["id"] for record in review_input["records"]}
    if tainted:
        blocked = api.post(inbox, json=request("review", review_input["revision"], **payload))
        assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "invalid_review"
        payload["conclusion"] = "supplement"
    body = request("review", review_input["revision"], **payload)
    latest = ok(api.post(inbox, json=body))["records"][-1]
    assert latest["actor"] == "bob" and latest["action"] == "review"
    assert latest["result"]["counterexamples"] == payload["counterexamples"]
    login(api, "alice")
    return latest


def account_inputs():
    vehicle = {
        "symbol": "ETF1",
        "kind": "etf",
        "listed_at": "2020-01-01",
        "eligible": True,
        "lot": 1,
        "currency": "CNY",
    }
    fill = {
        "kind": "fill",
        "date": "2025-01-02",
        "trading_day": True,
        "suspended": False,
        "price": 10,
        "quantity": 100,
        "fee": 2,
    }
    signal = {"kind": "signal", "date": "2024-12-31"}
    events = [
        signal,
        fill,
        {"kind": "dividend", "date": "2025-01-03", "per_share": 0.1},
        {"kind": "mark", "date": "2025-01-06", "price": 11, "index_return": 0.08},
    ]
    return vehicle, events, {"id": "paper1", "cash": 10000}


def freeze_options(version, backtest_id):
    return {
        "backtest_id": backtest_id,
        "account": "paper1",
        "version": version,
        "duration": 1,
        "required_events": ["signal", "order", "fill", "settle"],
        "limits": {"max_order_value": 1000},
    }


def approve_simulation(api, url, version, backtest_id):
    frozen = act(api, url, "freeze", **freeze_options(version, backtest_id))
    return act(
        api, url, "approve", freeze_id=frozen["id"], decision="approve", expires_at=expires()
    )["id"]


def start_simulation(api, url, version, backtest_id):
    approval_id = approve_simulation(api, url, version, backtest_id)
    return act(api, url, "start", approval_id=approval_id)["id"]


def place_order(api, url, start_id):
    order = {"order_id": "o1", "quantity": 100, "price": 10}

    def reject(name, **fields):
        rejected(api, url, "event", start_id=start_id, event_id=name, event=fields)

    reject("premature", kind="order", **order)
    reject("unapproved", kind="signal", period="2024-11")
    act(
        api,
        url,
        "event",
        start_id=start_id,
        event_id="signal",
        event={"kind": "signal", "period": "2024-12"},
    )
    for quantity in [-100, 99]:
        reject("invalid", kind="order", signal_id="signal", **dict(order, quantity=quantity))
    act(
        api,
        url,
        "event",
        start_id=start_id,
        event_id="order",
        event={"kind": "order", "signal_id": "signal", **order},
    )
    reject("again", kind="order", signal_id="signal", **dict(order, order_id="o2"))
    return order


class RsiFlowCases:
    def test_rsi_monthly_readiness(self, draft_api):
        api = draft_api
        url, verified_id = verified(api)
        for changes in ({"fields": ["pb"]}, {"months": 42}, {"end_month": "2024-11"}):
            rejected(api, url, "check_data", extract_id=verified_id, **{**WINDOW, **changes})
        result = act(api, url, "check_data", extract_id=verified_id, **WINDOW)["result"]
        assert result["gaps"] and result["status"] != "complete"
        fields = {field["field"]: field for field in result["fields"]}
        assert set(fields) == {"pb", "volatility"}
        for name, missing, why in (("pb", 18, "after_cutoff"), ("volatility", 3, "unknown_time")):
            field = fields[name]
            assert field["expected"] == len(field["points"]) == 60
            assert (field["available"], field["missing"]) == (60 - missing, missing)
            assert [p["period"] for p in field["points"]] == [
                f"{year}-{month:02d}" for year in range(2020, 2025) for month in range(1, 13)
            ]
            point = field["points"][missing - 1]
            assert (
                point["status"] != "ready" and point["reason"] == why and point.get("value") is None
            )
            assert all(
                p["visible_at"] and p["version"] and p["evidence_refs"]
                for p in field["points"]
                if p["status"] == "ready"
            )
        reopen(api)
        assert ok(api.get(url))["records"][-1]["result"] == result

    def test_rsi_variants_replay_and_correction(self, draft_api):
        api = draft_api
        url, options = prepared(api)
        original = run(api, url, options)
        periods = original["result"]["periods"]
        assert periods[-1]["period"] == "2024-12"
        assert periods[-1]["percentile"] == periods[-1]["target"] == 0.8
        assert run(api, url, options)["result"]["periods"] == periods
        migrated = run(api, url, options, "migration", market="HSSCSOY")
        changed = run(api, url, options, "innovation", threshold=0.9)
        assert changed["result"]["periods"][-1]["target"] == 1
        assert [r["result"]["variant"] for r in [original, migrated, changed]] == [
            "original",
            "migration",
            "innovation",
        ]
        comparison = act(api, url, "compare", run_ids=[original["id"], changed["id"]])["result"]
        assert comparison["first_difference"] and comparison["reason"] and comparison["impact"]
        before = ok(api.get(url))["records"]
        correction = act(
            api,
            url,
            "correct",
            record_id=options["coverage_id"],
            changes={"field": "pb", "period": "2024-12", "value": 0.5},
            reason="次日修订",
        )["result"]
        assert correction["first_difference"]["period"] == "2024-12"
        assert correction["first_difference"]["after"] == 0.5 and not correction["approved"]
        assert original["id"] in correction["affected"]
        reopen(api)
        assert ok(api.get(url))["records"][:-1] == before

    @pytest.mark.parametrize("decision", ["submit", "defer", "reject", "supplement"])
    def test_rsi_research_decision_is_not_simulation_approval(self, draft_api, decision):
        api = draft_api
        url, _, review_id = reviewed(api)
        outcome = act(
            api,
            url,
            "decide",
            review_id=review_id,
            decision=decision,
            reason="反例记录",
            resume="补充资料",
        )
        assert outcome["result"]["decision"] == decision
        rejected(api, url, "start", approval_id=outcome["id"])

    def test_rsi_tuning_data_cannot_pass_as_holdout(self, draft_api):
        api = draft_api
        url, options = prepared(api)
        tuned = run(api, url, dict(options, sample_use="tuning"))
        run_id = run(api, url, options)["id"]
        response = review(api, url, options, run_id, tainted=True)
        result = response["result"]
        assert result["status"] == "partial" and not result["independent"]
        assert tuned["id"] in result["overlapping_attempts"]
        rejected(
            api,
            url,
            "decide",
            review_id=response["id"],
            decision="approve",
            reason="反例",
            resume="新的留出样本",
        )

    @pytest.mark.parametrize("finish", ["early", "adopt", "reject"])
    def test_rsi_backtest_and_simulation(self, draft_api, monkeypatch, finish):
        # A synthetic clock exercises the mechanism without earning live observation credit.
        from app.research_web.research_rsi import service

        now = datetime.now(UTC).replace(hour=9, minute=0, second=0, microsecond=0)

        def tick():
            nonlocal now
            now += timedelta(seconds=1)
            return now.isoformat()

        monkeypatch.setattr(service, "now", tick)
        api = draft_api
        url, version, review_id = reviewed(api)
        decision = act(
            api,
            url,
            "decide",
            review_id=review_id,
            decision="approve",
            reason="样例核算",
            resume="补齐行情",
        )
        vehicle, events, account = account_inputs()
        signal, fill = events[:2]
        options = {"account": account, "decision_id": decision["id"]}
        for fund, trade in [
            (dict(vehicle, listed_at="2025-03-01"), fill),
            (dict(vehicle, eligible=False), fill),
            (vehicle, dict(fill, suspended=True)),
        ]:
            missed = act(api, url, "backtest", vehicle=fund, events=[signal, trade], **options)[
                "result"
            ]
            assert missed["gaps"] and missed["status"] != "complete"
            assert (
                not missed["ledger"]["positions"].get("ETF1") and missed["ledger"]["cash"] == 10000
            )
        if finish == "early":
            converted = act(
                api,
                url,
                "backtest",
                vehicle=dict(vehicle, currency="HKD"),
                events=[
                    signal,
                    dict(fill, fx=0.8),
                    dict(events[2], fx=0.8),
                    dict(events[3], fx=0.9),
                ],
                **options,
            )
            fx = converted["result"]["ledger"]
            assert fx["cash"] == 9206.4 and fx["nav"] == 10196.4
            assert fx["fees"] == 1.6 and fx["dividends"] == 8 and fx["fx_pnl"] == 100
        report = act(api, url, "backtest", vehicle=vehicle, events=events, **options)
        data = report["result"]
        assert data["theory"] and data["vehicle"] and data["account"] and data["differences"]
        ledger = data["ledger"]
        assert (
            ledger["positions"] == {"ETF1": 100}
            and ledger["fees"] == 2
            and ledger["dividends"] == 10
        )
        assert ledger["cash"] == 9008 and ledger["nav"] == 10108
        freeze = freeze_options(version, report["id"])
        for missing in ("duration", "version", "required_events", "limits"):
            rejected(api, url, "freeze", **{k: v for k, v in freeze.items() if k != missing})
        frozen = act(api, url, "freeze", **freeze)
        refusal = act(
            api, url, "approve", freeze_id=frozen["id"], decision="reject", expires_at=expires()
        )
        rejected(api, url, "start", approval_id=refusal["id"])
        frozen = act(api, url, "freeze", **freeze)
        approval = act(
            api, url, "approve", freeze_id=frozen["id"], decision="approve", expires_at=expires()
        )
        for changed in ({"account": "paper2"}, {"version": "other"}):
            rejected(api, url, "start", approval_id=approval["id"], **changed)
        with monkeypatch.context() as patch:
            patch.setattr(service, "now", lambda: (now + timedelta(days=9)).isoformat())
            rejected(api, url, "start", approval_id=approval["id"])
        started = act(api, url, "start", approval_id=approval["id"])
        assert started["result"]["state"] == "running"
        assert started["result"]["ledger"]["cash"] == 10000
        start_id = started["id"]

        def event(name, **fields):
            return act(
                api, url, "event", start_id=start_id, event_id=name, event={"kind": name, **fields}
            )["result"]

        order = place_order(api, url, start_id)
        booked = event("fill", **order, fee=2)
        reopen(api)
        replay = event("fill", **order, fee=2)
        assert replay["ledger"] == booked["ledger"]
        assert replay["ledger"]["cash"] == 8998 and replay["ledger"]["positions"] == {"ETF1": 100}
        event("settle", order_id="o1")
        event("pause")
        actual = {
            "cash": 8998,
            "positions": {"ETF1": 100},
            "fees": 2,
            "settlement": 0,
            "pending": [],
        }
        bad = act(api, url, "reconcile", start_id=start_id, statement=dict(actual, cash=9000))
        assert bad["result"]["differences"]
        rejected(api, url, "resume", start_id=start_id, reconciliation_id=bad["id"])
        good = act(api, url, "reconcile", start_id=start_id, statement=actual)
        assert not good["result"]["differences"]
        act(api, url, "resume", start_id=start_id, reconciliation_id=good["id"])
        if finish != "early":
            now += timedelta(days=1, minutes=1)
            act(api, url, "reconcile", start_id=start_id, statement=actual)
        end = event("end")
        assert end["state"] == "ended" and not end["observation_complete"]
        rejected(api, url, "resume", start_id=start_id, reconciliation_id=good["id"])
        assert end["sample_complete"] == (finish != "early")
        if finish != "early":
            records = ok(api.get(url))["records"]
            options = {
                "coverage_id": next(r["id"] for r in records if r["action"] == "check_data"),
                "assignment_id": next(r["id"] for r in records if r["action"] == "assign_review"),
                "tolerance": {"absolute": 0, "relative": 0},
                "sample_use": "holdout",
            }
            candidate = run(api, url, options, "innovation", threshold=0.9)
            independent = review(api, url, options, candidate["id"])
            improved = act(
                api,
                url,
                "improve",
                start_id=start_id,
                baseline_id=version,
                candidate_id=candidate["id"],
                review_id=independent["id"],
                decision=finish,
                reason="隔离阈值影响",
            )
            result = improved["result"]
            assert result["decision"] == finish and not result["activated"]
            assert result["control"]["factor"] == "threshold" and result["cost"]["fees"] == 2
            assert float(result["deviation"][0]["cash_difference"]) == -2
            signal_id = next(r["id"] for r in records if r["action"] == "event")
            deviation = result["deviation"][0]
            assert deviation["signal_record_id"] == signal_id and deviation["version"] == version
            assert float(deviation["approved_target"]) == 0.8
            assert result["cause"] and "failures" in result
            reopen(api)
            assert ok(api.get(url))["records"][-1] == improved


class RsiRepairCases:
    @pytest.mark.parametrize(
        "alternative", ["", "，否则维持 100%，否则维持 90%", "，并非否则维持 100%"]
    )
    def test_rsi_default_position_requires_unambiguous_text(self, alternative):
        from app.research_web.research_rsi import evidence, sources
        from tests.research_web.research_rsi_cases import SAMPLE

        draft = {"source": SAMPLE}
        doc = sources.read_source(None, "alice", draft)
        items = sources.extract(None, "alice", doc)
        original = "，否则维持 100%"
        item = next(i for i in items if original in i["quote"])
        item["rule"] = item["quote"] = item["quote"].replace(original, alternative)
        doc["pages"][item["page"] - 1]["text"] = item["quote"]
        context = {
            "actor": "alice",
            "mode": "sample",
            "draft": draft,
            "records": [],
            "now": "2026-12-28T12:00:00Z",
            "read_source": lambda _: doc,
            "extract": lambda _: items,
        }
        result = evidence.apply("extract", {}, context)
        context["records"].append({"id": "e", "action": "extract", "result": result})
        assert len(result["items"]) == len(items) > 0
        for entry in result["items"]:
            payload = {
                "extract_id": "e",
                "item_id": entry["id"],
                "decision": "confirmed",
                "reason": "转录一致",
            }
            result = evidence.apply("verify", payload, context)
            context["records"].append({"id": entry["id"], "action": "verify", "result": result})
        assert result["status"] == "partial" and result["gaps"] and not result.get("data_rule")

    @pytest.mark.parametrize("reason", ["stop", "expiry"])
    def test_rsi_invalidated_run_allows_only_unwinding(self, draft_api, monkeypatch, reason):
        from app.research_web.research_rsi import service
        from tests.research_web.research_rsi_boundary_cases import _approved

        now = datetime.now(UTC)

        def tick():
            nonlocal now
            now += timedelta(seconds=1)
            return now.isoformat()

        monkeypatch.setattr(service, "now", tick)
        api = draft_api
        url, version, report, _ = _approved(api, "unwind")
        run_id = start_simulation(api, url, version, report)
        order = place_order(api, url, run_id)
        if reason == "stop":
            controls = DRAFTS + "/rsi-controls"
            body = request(
                "stop", ok(api.get(controls))["revision"], scope="global", reason="暂停核对"
            )
            ok(api.post(controls, json=body))
            now += timedelta(days=2)
        else:
            now += timedelta(days=9)
        reopen(api)
        for event in (
            {"kind": "signal"},
            dict(order, order_id="o2", kind="order", signal_id="signal"),
        ):
            rejected(api, url, "event", start_id=run_id, event_id="new", event=event)

        def event_result(kind, **fields):
            return act(
                api, url, "event", start_id=run_id, event_id=kind, event={"kind": kind, **fields}
            )["result"]

        statement = {"cash": 10000, "positions": {}, "fees": 0, "settlement": 0, "pending": []}
        if reason == "stop":
            event_result("cancel", order_id="o1")
        else:
            event_result("fill", **order, fee=2)
            event_result("settle", order_id="o1")
            statement.update(cash=8998, positions={"ETF1": 100}, fees=2)
        checked = act(api, url, "reconcile", start_id=run_id, statement=statement)
        assert checked["result"]["reconciled"] and not checked["result"]["differences"]
        end = event_result("end")
        assert (
            end["state"] == "ended"
            and not end["sample_complete"]
            and not end["observation_complete"]
        )

    def test_rsi_stop_between_fill_and_commit(self, draft_api, monkeypatch):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event

        from app.research_web.research_rsi import simulation
        from tests.research_web.research_rsi_boundary_cases import _approved

        api = draft_api
        url, version, report, _ = _approved(api, "stop-before-commit")
        run_id = start_simulation(api, url, version, report)
        order = place_order(api, url, run_id)
        fill = request(
            "event",
            ok(api.get(url))["revision"],
            start_id=run_id,
            event_id="fill",
            event=dict(order, kind="fill", fee=2),
        )
        controls = DRAFTS + "/rsi-controls"
        stop = request("stop", ok(api.get(controls))["revision"], scope="global", reason="回执在途")
        computed, release = Event(), Event()
        apply = simulation.apply

        def hold_receipt(action, payload, context):
            result = apply(action, payload, context)
            if action == "event" and payload["event_id"] == "fill":
                computed.set()
                assert release.wait(10)
            return result

        monkeypatch.setattr(simulation, "apply", hold_receipt)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(api.post, url, json=fill)
            try:
                assert computed.wait(10)
                stopped = ok(api.post(controls, json=stop))["global"]
            finally:
                release.set()
            saved = ok(pending.result())["records"][-1]
        result = saved["result"]
        assert stopped["stop_at"] and result["external_stop_at"] == stopped["stop_at"]
        assert result["state"] == "paused" and not result.get("invalidated")
        assert not result["observation_complete"] and not result["sample_complete"]
        assert result["ledger"]["cash"] == 8998 and result["pending"] == ["o1"]
        reopen(api)
        assert ok(api.post(url, json=fill))["records"][-1] == saved
        settled = act(
            api,
            url,
            "event",
            start_id=run_id,
            event_id="settle",
            event={"kind": "settle", "order_id": "o1"},
        )["result"]
        assert settled["state"] == "paused" and not settled["pending"]
        assert settled["ledger"]["cash"] == 8998
