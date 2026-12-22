"""Offline event-study contracts; synthetic samples never certify real markets."""

import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.research_web.analytics_drawdown import MAX_DRAWDOWN
from app.research_web.event_studies.backtest import metrics, replay
from app.research_web.event_studies.calendars import calendar_windows, event_windows
from app.research_web.event_studies.contracts import Calendar, Proxy, Session, StudyError
from app.research_web.event_studies.registry import INDICES
from app.research_web.event_studies.validation import chronological_split, holm


def calendar(count=80, start=date(2024, 1, 1)):
    days = [start + timedelta(days=i) for i in range(count * 2)]
    days = [day for day in days if day.weekday() < 5][:count]
    tz = ZoneInfo("America/New_York")
    return Calendar(
        exchange="XNYS",
        timezone="America/New_York",
        version="official-1",
        source_ref="calendar-evidence",
        known_at="2020-01-01T00:00:00Z",
        sessions=[
            Session(
                day=day,
                opens=datetime.combine(day, datetime.min.time(), tz).replace(hour=9, minute=30),
                closes=datetime.combine(day, datetime.min.time(), tz).replace(hour=16),
            )
            for day in days
        ],
    )


def test_registry_has_nine_distinct_official_identities():
    assert len(INDICES) == 9
    assert {i["market"] for i in INDICES.values()} == {"CN", "US", "HK"}
    assert INDICES["HSI"]["currency"] == "HKD"


def test_sessions_require_real_timezone_and_order():
    with unittest.TestCase().assertRaises(ValueError):
        Session(
            day=date(2024, 1, 1), opens=datetime(2024, 1, 1, 9), closes=datetime(2024, 1, 1, 16)
        )
    item = calendar()
    with unittest.TestCase().assertRaises(ValueError):
        Calendar(**{**item.model_dump(), "sessions": list(reversed(item.sessions))})


def test_calendar_effect_fixed_rules_and_no_invented_sessions():
    cal = calendar()
    cal = Calendar(
        **{
            **cal.model_dump(),
            "sessions": [
                s for s in cal.sessions if not date(2024, 2, 12) <= s.day <= date(2024, 2, 16)
            ],
        }
    )
    result = calendar_windows(
        cal, holidays=[{"id": "xmas", "start": "2024-02-10", "end": "2024-02-18"}]
    )
    assert {w["rule"] for w in result} >= {
        "holiday_pre_1",
        "holiday_post_10",
        "holiday_episode",
        "reopening_gap",
        "weekday_0_1",
        "weekday_0_5",
    }
    assert all(w["start"] in {s.day.isoformat() for s in cal.sessions} for w in result)
    with unittest.TestCase().assertRaisesRegex(StudyError, "holiday_overlaps_session"):
        calendar_windows(cal, holidays=[{"id": "bad", "start": "2024-02-19", "end": "2024-02-19"}])


def test_event_windows_use_last_session_before_start_and_final_day():
    cal = calendar()
    result = event_windows(cal, [{"id": "cup", "start": "2024-02-10", "end": "2024-02-18"}])
    row = next(r for r in result if r["rule"] == "event_during")
    assert row["start"] == "2024-02-09" and row["end"] == "2024-02-16"
    assert {w["rule"] for w in result} >= {"event_pre_5", "event_post_10"}


def test_chronological_split_purges_cross_boundary_targets():
    cal = calendar(200)
    result = chronological_split([s.day.isoformat() for s in cal.sessions])
    assert len(result["train"]) == 100
    assert len(result["validation"]) == 20
    assert len(result["holdout"]) == 40
    assert not (set(result["train"]) & set(result["holdout"]))
    assert len(result["purged"]) == 40


def test_holm_keeps_all_registered_hypotheses():
    result = holm({"a": 0.001, "b": 0.04, "failed": None})
    assert result["a"]["rejected"] is True
    assert result["b"]["rejected"] is False
    assert result["failed"]["p_adjusted"] == 1


def proxy(cal):
    return Proxy(
        symbol="SPY",
        index_id="SP500",
        market="US",
        currency="USD",
        exchange="XNYS",
        source_ref="proxy-evidence",
        known_at="2020-01-01T00:00:00Z",
        listed_on="1993-01-29",
        exact_tracking=True,
        price_basis="unadjusted",
        rules=[
            {
                "from_date": "1993-01-29",
                "until_date": "2099-12-31",
                "lot": 1,
                "settlement_sessions": 1,
                "tax_buy_bps": "0",
                "tax_sell_bps": "0",
                "source_ref": "rules-evidence",
                "known_at": "2020-01-01T00:00:00Z",
            }
        ],
    )


def bars(cal):
    return [
        {
            "day": s.day.isoformat(),
            "open": "100",
            "close": str(Decimal(100) + i),
            "known_at": s.closes.isoformat(),
            "execution_known_at": s.opens.isoformat(),
            "dividend": "0",
            "split": "1",
            "actions_known_at": s.opens.isoformat(),
            "source_ref": "prices-evidence",
            "historical_eligible": True,
        }
        for i, s in enumerate(cal.sessions)
    ]


def test_next_open_fees_and_cash_conservation():
    cal = calendar(5)
    result = replay(
        cal, proxy(cal), bars(cal), {cal.sessions[0].day.isoformat(): "1"}, initial_cash="10000"
    )
    from core.performance import max_drawdown

    navs = [float(row["nav"]) for row in result["curve"]]
    assert navs[0] == 10000
    assert result["metrics"]["max_drawdown"] == abs(max_drawdown([10000, *navs])[0])
    assert result["fills"][0]["day"] == cal.sessions[1].day.isoformat()
    assert result["fills"][0]["quantity"] == "99"
    assert Decimal(result["fills"][0]["fee"]) > 0
    assert all(Decimal(row["cash"]) >= 0 for row in result["curve"])


def test_future_prices_do_not_change_earlier_orders():
    cal = calendar(6)
    raw = bars(cal)
    signals = {cal.sessions[0].day.isoformat(): ".8"}
    a = replay(cal, proxy(cal), raw, signals)
    raw[-1]["close"] = "9000"
    b = replay(cal, proxy(cal), raw, signals)
    assert a["fills"] == b["fills"]


def test_missing_pit_and_prelisting_refuse():
    cal = calendar(5)
    raw = bars(cal)
    raw[1]["historical_eligible"] = False
    with unittest.TestCase().assertRaisesRegex(StudyError, "prices_not_historically_eligible"):
        replay(cal, proxy(cal), raw, {})
    with unittest.TestCase().assertRaisesRegex(StudyError, "proxy_before_listing"):
        replay(calendar(5, date(1990, 1, 1)), proxy(cal), raw, {})


def test_unknown_actions_and_unverified_rules_refuse():
    cal = calendar(5)
    raw = bars(cal)
    raw[0]["actions_known_at"] = "2099-01-01T00:00:00Z"
    with unittest.TestCase().assertRaisesRegex(StudyError, "corporate_action_not_known"):
        replay(cal, proxy(cal), raw, {})


def test_doubled_costs_are_not_better_with_same_fills():
    cal = calendar(8)
    signals = {s.day.isoformat(): str(i % 2) for i, s in enumerate(cal.sessions)}
    a = replay(cal, proxy(cal), bars(cal), signals)
    b = replay(cal, proxy(cal), bars(cal), signals, cost_multiplier=2)
    assert Decimal(b["costs"]) >= Decimal(a["costs"])


def test_missing_bar_refuses_complete_simulation():
    cal = calendar(5)
    with unittest.TestCase().assertRaisesRegex(StudyError, "price_calendar_mismatch"):
        replay(cal, proxy(cal), bars(cal)[:-1], {})


def test_drawdown_contract_matches_core_and_event_units():
    from core.performance import drawdown_series, max_drawdown

    check = unittest.TestCase()
    for window, expected in [([80, 90], 0), ([100, 80, 90], -0.2), ([100, 120, 90], -0.25)]:
        result = MAX_DRAWDOWN.calculate(window, initial_nav=None, version="1.0.0")
        assert (result.metric_id, result.baseline) == ("risk.max_drawdown", "first_observation")
        check.assertAlmostEqual(result.signed_ratio, expected)
        assert result.signed_ratio == max_drawdown(window)[0]
        assert list(result.ratios) == drawdown_series(window)
        event = metrics([{"nav": str(value)} for value in window[1:]], window[0])
        assert event["max_drawdown"] == result.loss_ratio
        assert len(event["daily_returns"]) == len(window) - 1


def test_drawdown_prior_capital():
    dd = MAX_DRAWDOWN.calculate([80, 90], initial_nav=100, version="1.0.0")
    assert (dd.version, dd.baseline, dd.peak_index, dd.trough_index) == (
        "1.0.0",
        "prior_nav",
        None,
        0,
    )
    assert dd.loss_ratio == -metrics([{"nav": 80}], 100)["daily_returns"][0]


def test_drawdown_rejects_invalid_data_and_unknown_version():
    from core.performance import max_drawdown

    check = unittest.TestCase()
    with check.assertRaisesRegex(ValueError, "drawdown_version_unsupported"):
        MAX_DRAWDOWN.calculate([1], initial_nav=None, version="2.0.0")
    for bad in [0, -1, True, None, "bad", float("nan"), float("inf"), "1e999"]:
        with check.assertRaisesRegex(StudyError, "backtest_nav_invalid"):
            metrics([{"nav": bad}], 100)
        with check.assertRaisesRegex(StudyError, "backtest_nav_invalid"):
            metrics([{"nav": 100}], bad)
    for curve in [[], [{}]]:
        with check.assertRaisesRegex(StudyError, "backtest_nav_invalid"):
            metrics(curve, 100)
    assert max_drawdown([100, 0, float("nan"), 75]) == (-0.25, 1)


def _nav_sample():
    from app.research_web.analytics_lineage import NavPoint, NavSeries

    t = datetime(2024, 1, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    series = NavSeries("account-a", "portfolio-a", "provider", "total-return", "CNY")
    points = [
        NavPoint(
            series,
            t + timedelta(days=i),
            str(value),
            f"v{i}",
            t + timedelta(days=i, hours=1),
            t + timedelta(days=i, hours=2),
        )
        for i, value in enumerate((100, 80, 90))
    ]
    return points, {"as_of": points[-1].known_at, "version": "1.0.0"}


def test_drawdown_evidence_retains_prior_and_trace():
    from app.research_web.analytics_lineage import trace_drawdown

    points, args = _nav_sample()
    window = points[1:]
    saved = trace_drawdown(window, prior=points[0], **args)
    window.clear()
    assert saved.result.loss_ratio == 1 - 80 / 100
    assert saved.result.version == "1.0.0"
    assert saved.peak == points[0] and saved.trough == points[1]
    assert saved.points == tuple(points[1:])
    assert saved.replay(scope="account-a") == saved.result
    rising = trace_drawdown(points[1:], prior=None, **args)
    assert rising.result.loss_ratio == 0 and rising.peak is None and rising.trough is None
    assert rising.input_id != saved.input_id


def test_drawdown_evidence_rejects_mixed_series_and_unavailable_inputs():
    from dataclasses import replace

    from app.research_web.analytics_lineage import trace_drawdown

    points, args = _nav_sample()
    prior, first, last = points
    check = unittest.TestCase()
    for field in ("scope", "subject", "source", "basis", "currency"):
        mixed = replace(prior, series=replace(prior.series, **{field: "other"}))
        with check.assertRaisesRegex(ValueError, "series"):
            trace_drawdown([first, last], prior=mixed, **args)
    for row in (
        replace(last, revision=" "),
        replace(last, known_at=last.known_at.replace(tzinfo=None)),
        replace(last, published_at=last.known_at + timedelta(microseconds=1)),
        replace(last, known_at=last.known_at + timedelta(microseconds=1)),
        first,
        prior,
    ):
        with check.assertRaises(ValueError):
            trace_drawdown([first, row], prior=None, **args)
    with check.assertRaises(ValueError):
        trace_drawdown([first, last], prior=first, **args)


def test_drawdown_evidence_pins_revision_and_implementation():
    from dataclasses import replace

    from app.research_web.analytics_lineage import trace_drawdown

    points, args = _nav_sample()
    saved = trace_drawdown(points, prior=None, **args)
    changed = (*points[:-1], replace(points[-1], revision="revised"))
    other = trace_drawdown(changed, prior=None, **args)
    assert saved.result == other.result and saved.input_id != other.input_id
    check = unittest.TestCase()
    for bad in (
        replace(saved, implementation="other"),
        replace(saved, points=changed),
        replace(saved, result=replace(saved.result, signed_ratio=0)),
    ):
        with check.assertRaises(ValueError):
            bad.replay(scope="account-a")
    with check.assertRaises(PermissionError):
        saved.replay(scope="account-b")
    with check.assertRaisesRegex(ValueError, "version"):
        trace_drawdown(points, prior=None, as_of=args["as_of"], version="latest")


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(
        unittest.FunctionTestCase(fn)
        for name, fn in globals().items()
        if name.startswith("test_") and callable(fn)
    )
