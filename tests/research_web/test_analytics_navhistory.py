"""Synthetic as-of NAV revision and replay examples."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal, localcontext

import pytest

from app.research_web.analytics_history import Observation
from app.research_web.analytics_navhistory import historical_drawdown, nav_period
from app.research_web.analytics_revisions import SeriesKey, Vintage

START = datetime(2026, 1, 1, tzinfo=UTC)
PRIOR, FIRST, LAST, PUBLISHED, KNOWN = (START + timedelta(days=i) for i in range(5))
KEY = SeriesKey("desk", "portfolio", "nav", "computed", "engine", "v1")
ARGS = {
    "scope": "desk",
    "key": KEY,
    "basis": "total",
    "currency": "CNY",
    "window": [FIRST, LAST],
    "prior": PRIOR,
    "as_of": KNOWN,
    "version": "1.0.0",
}


def point(t, value):
    return Vintage(
        KEY, nav_period(t), "total", "CNY", Decimal(value), Observation(str(t.day), t, t), True
    )


BASE = (point(PRIOR, 100), point(FIRST, 80), point(LAST, 90))
FIX = replace(BASE[1], value=Decimal(95), evidence=Observation("fixed", PUBLISHED, KNOWN))


def run(rows=BASE, **options):
    return historical_drawdown(rows, **(ARGS | options))


def test_revision_available_at_system_boundary_and_old_trace_replays():
    rows = [*BASE, FIX]
    old = run(rows, as_of=KNOWN - timedelta(microseconds=1))
    current = run(reversed(rows))
    rows.clear()
    assert old.replay(scope="desk").loss_ratio == pytest.approx(0.2)
    assert current.replay(scope="desk").loss_ratio == pytest.approx(0.1)
    assert old.trough == old.points[0] and current.trough == current.points[1]
    assert current.points[0].revision == "fixed" and old.points[0].revision == "2"
    assert current.result.version == "1.0.0"
    with pytest.raises(PermissionError):
        current.replay(scope="foreign")


def test_prior_is_selected_and_never_inferred():
    correction = replace(FIX, period=nav_period(PRIOR), value=Decimal(125))
    assert run((*BASE, correction)).result.loss_ratio == pytest.approx(0.36)
    assert run(prior=None).result.loss_ratio == 0
    with pytest.raises(ValueError, match="historical_evidence_missing"):
        run(BASE[1:])


def test_same_value_revision_and_input_formula_remain_distinct():
    one = run()
    assert run((*BASE, replace(FIX, value=BASE[1].value))).input_id != one.input_id
    for key in (replace(KEY, formula_version="v2"), replace(KEY, source_kind="vendor")):
        rows = [replace(x, key=key) for x in BASE]
        other = run(rows, key=key)
        assert other.result == one.result and other.input_id != one.input_id
        assert run([*BASE, *rows]).input_id == one.input_id
    with pytest.raises(ValueError, match="unsupported"):
        run(version="latest")
    with pytest.raises(PermissionError):
        run(scope="foreign")
    with pytest.raises(ValueError, match="window"):
        run(key=replace(KEY, metric="price"))


def test_no_fallback_on_conflicting_invalid_or_missing_data():
    for change, reason in [
        ({"unit": "USD"}, "definition_changed"),
        ({"definition": "raw"}, "definition_changed"),
        ({"value": Decimal("NaN")}, "invalid_value"),
        ({"value": Decimal(0)}, "nav_invalid"),
    ]:
        with pytest.raises(ValueError, match=reason):
            run((*BASE, replace(FIX, **change)))
    with pytest.raises(ValueError, match="ambiguous_revision"):
        run((*BASE, FIX, replace(FIX, value=Decimal(99))))
    for excluded in (
        replace(FIX, historical_vintage=False),
        replace(FIX, key=replace(KEY, scope="foreign")),
        replace(FIX, evidence=Observation("x", PUBLISHED, None)),
    ):
        with pytest.raises(ValueError, match="historical_evidence_missing"):
            run([BASE[0], excluded, BASE[2]])


def test_instant_order_and_publication_boundary():
    local = FIRST.astimezone(timezone(timedelta(hours=8)))
    assert run(window=[local, LAST]).input_id == run().input_id
    for window in ([], [FIRST, local], [LAST, FIRST], [PRIOR, FIRST], [FIRST.replace(tzinfo=None)]):
        with pytest.raises(ValueError):
            run(window=window)
    impossible = replace(BASE[-1], evidence=Observation("bad", FIRST, KNOWN))
    with pytest.raises(ValueError, match="clock_invalid"):
        run([*BASE[:2], impossible])


def test_equivalent_repeated_revision_is_order_independent_without_rounding():
    rows = (*BASE, replace(BASE[1], value=Decimal("80.0")))
    assert run(rows).input_id == run(reversed(rows)).input_id == run().input_id
    exact = Decimal("80.00000000000000000000000000000000100")
    changed = replace(BASE[1], value=exact)
    with localcontext() as context:
        context.prec = 2
        trace = run((BASE[0], changed, BASE[2]))
        assert Decimal(trace.points[0].value) == exact
        assert trace.input_id != run().input_id
