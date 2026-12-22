"""Synthetic consolidated filings for pinned TTM ROE replay."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import localcontext

import pytest

from app.research_web.analytics_roe import FilingAmount, trace_roe
from core.roe_history import ROE_TTM_DEFINITION

AS_OF = datetime(2026, 5, 1, tzinfo=UTC)
END = date(2025, 12, 31)


def amount(day, value, *, profit=False, unit="yuan"):
    metric = "parent_net_profit_ytd" if profit else "parent_equity"
    return FilingAmount(
        "desk",
        "ABC",
        "synthetic",
        f"{day}/{metric}",
        day,
        metric,
        value,
        "CNY",
        unit,
        "consolidated",
        AS_OF - timedelta(days=1),
        AS_OF,
    )


def annual():
    return [amount(date(2024, 12, 31), "80"), amount(END, "120"), amount(END, "-12", profit=True)]


def run(rows, period=END):
    return trace_roe(rows, definition=ROE_TTM_DEFINITION, period=period, as_of=AS_OF)


def test_annual_losses_and_stable_input_order():
    rows = annual()
    result = run(rows)
    assert result.ratio == -0.12
    assert result.input_id == run(reversed(rows)).input_id
    assert result.replay(scope="desk") == result.ratio
    assert result.definition == "parent_net_profit_ttm_over_mean_parent_equity.v1"
    assert len(result.inputs) == 3


def test_rolling_ytd_reset_scales_and_precision():
    days = [date(2025, 3, 31), date(2025, 6, 30), date(2025, 9, 30), END, date(2026, 3, 31)]
    rows = [
        amount(day, n, profit=True) for day, n in zip(days[:-1], ["1", "3", "6", "10"], strict=True)
    ]
    rows.extend(
        [
            amount(days[-1], "0.0003", profit=True, unit="wan_yuan"),
            amount(days[0], "80"),
            amount(days[-1], "120"),
        ]
    )
    with localcontext() as ctx:
        ctx.prec = 1
        result = run(rows, days[-1])
    assert result.ratio == 0.12
    assert result.replay(scope="desk") == 0.12
    with pytest.raises(ValueError, match="missing_quarter"):
        run(rows[1:], days[-1])


def test_replay_requires_scope_definition_and_original_records():
    rows = annual()
    result = run(rows)
    with pytest.raises(PermissionError):
        result.replay(scope="other")
    with pytest.raises(ValueError, match="definition_unknown"):
        replace(result, definition="weighted").replay(scope="desk")
    revised = replace(result.inputs[0], version_id="corrected")
    for change in (
        {"inputs": (revised, *result.inputs[1:])},
        {"ratio": 0},
        {"implementation": "changed"},
    ):
        with pytest.raises(ValueError, match="replay_mismatch"):
            replace(result, **change).replay(scope="desk")


def test_rejects_mixed_statements_and_unknown_or_late_receipt():
    a, b, c = annual()
    for change in (
        {"subject": "XYZ"},
        {"source": "other"},
        {"scope": "other"},
        {"statement_basis": "standalone"},
        {"known_at": AS_OF + timedelta(seconds=1)},
        {"published_at": AS_OF.replace(tzinfo=None)},
        {"version_id": ""},
        {"business_date": date(2023, 12, 31)},
    ):
        with pytest.raises(ValueError):
            run([replace(a, **change), b, c])


def test_core_errors_remain_visible():
    a, b, c = annual()
    for row, reason in [
        (replace(a, value_num="-1"), "negative_equity"),
        (replace(a, value_num="-120"), "zero_average_equity"),
        (replace(a, value_num="NaN"), "invalid_amount"),
        (replace(a, currency="USD"), "unsupported_amount_unit"),
    ]:
        with pytest.raises(ValueError, match=reason):
            run([row, b, c])
    with pytest.raises(ValueError, match="ambiguous_revision"):
        run([a, b, c, c])


def test_requested_period_must_be_an_actual_quarter_end():
    for period in (date(2024, 2, 29), date(2025, 12, 30), AS_OF):
        with pytest.raises(ValueError, match="roe_period_invalid"):
            run(annual(), period)
    with pytest.raises(ValueError, match="missing_parent_metrics"):
        run([])
    with pytest.raises(ValueError, match="missing_equity"):
        run(annual()[1:])
