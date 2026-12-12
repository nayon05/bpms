from datetime import date
from decimal import Decimal

import pytest

from app.core.exceptions import Invalid
from app.features.reports import logic
from app.features.reports.logic import (
    cap_range,
    completeness_pct,
    missing_periods,
    parse_statuses,
    period_ranges,
    q3,
    validate_range,
)

D = date


def test_range_validation() -> None:
    validate_range(D(2026, 1, 1), D(2026, 1, 31), "HOURLY")  # 31 days is the limit
    with pytest.raises(Invalid):
        validate_range(D(2026, 1, 1), D(2026, 2, 1), "HOURLY")  # 32 days
    validate_range(D(2026, 1, 1), D(2027, 1, 1), "DAILY")  # 366 days inclusive is the limit
    with pytest.raises(Invalid):
        validate_range(D(2026, 1, 1), D(2027, 1, 2), "DAILY")  # 367 days
    with pytest.raises(Invalid):
        validate_range(D(2026, 2, 1), D(2026, 1, 1), "SUMMARY")


def test_cap_range_excludes_today_and_future() -> None:
    assert cap_range(D(2026, 1, 1), D(2026, 1, 10), D(2026, 1, 10)) == (
        D(2026, 1, 1),
        D(2026, 1, 9),
    )
    assert cap_range(D(2026, 1, 1), D(2026, 1, 5), D(2026, 3, 1)) == (D(2026, 1, 1), D(2026, 1, 5))
    assert cap_range(D(2026, 1, 10), D(2026, 1, 12), D(2026, 1, 10)) is None


def test_parse_statuses() -> None:
    default = ["APPROVED", "CORRECTED", "LOCKED"]
    assert parse_statuses(None, default) == ("APPROVED", "CORRECTED", "LOCKED")
    assert parse_statuses(["draft", "DRAFT", " locked "], default) == ("DRAFT", "LOCKED")
    assert parse_statuses([], default) == tuple(default)
    with pytest.raises(Invalid):
        parse_statuses(["BOGUS"], default)


def test_completeness_pct() -> None:
    assert completeness_pct(24, 48) == Decimal("50.00")
    assert completeness_pct(1, 3) == Decimal("33.33")
    assert completeness_pct(0, 0) is None  # no expectation -> no percentage
    assert completeness_pct(48, 48) == Decimal("100.00")


def test_missing_periods_and_wall_clock_ranges() -> None:
    assert missing_periods(None, 24) == list(range(1, 25))
    assert missing_periods(list(range(1, 25)), 24) == []
    assert missing_periods([1, 2, 3, 6, 99, 0, -1], 24) == [4, 5] + list(range(7, 25))
    assert missing_periods([1], 46) == list(range(2, 47))  # a day shortened by a U-5 takeover
    assert period_ranges([1, 2, 3, 6], 0, 60) == "00:00-03:00,05:00-06:00"
    assert period_ranges([24], 0, 60) == "23:00-24:00"  # an end at midnight is 24:00
    assert period_ranges([], 0, 60) == "" and period_ranges([3, 3, 4], 0, 60) == "02:00-04:00"
    assert (
        period_ranges([1, 2, 41, 42], 360, 30) == "06:00-07:00,02:00-03:00"
    )  # 06:00 day, 30-minute periods, next calendar day
    assert period_ranges([96], 0, 15) == "23:45-24:00"


def test_q3() -> None:
    assert q3(Decimal("1.00049")) == Decimal("1.000") and q3(Decimal("2.0005")) == Decimal("2.001")
    assert q3(None) is None


# ---- REP-2 R-1b: hour window -------------------------------------------------------------------------------------------------------
def test_periods_in_window_follow_the_clock_hour_of_each_period_start() -> None:
    from app.features.reports.logic import period_clock_hour, periods_in_window
    from app.shared.hour_window import window_hours

    assert periods_in_window(24, 0, 60, None) == list(range(1, 25))  # no window: every period
    assert periods_in_window(24, 0, 60, window_hours(17, 23)) == list(range(18, 25))
    assert periods_in_window(24, 0, 60, window_hours(22, 1)) == [
        1,
        2,
        23,
        24,
    ]  # wraps past midnight
    assert periods_in_window(96, 0, 15, window_hours(10, None)) == [
        41,
        42,
        43,
        44,
    ]  # 15-minute grid
    assert periods_in_window(48, 0, 30, window_hours(0, None)) == [1, 2]
    # a day that starts at 18:00: period 1 starts at 18:00, period 24 at 17:00 the next calendar day
    assert period_clock_hour(1, 1080, 60) == 18 and period_clock_hour(24, 1080, 60) == 17
    assert periods_in_window(24, 1080, 60, window_hours(18, None)) == [1]
    assert periods_in_window(24, 1080, 60, window_hours(17, None)) == [24]
    # the U-5 cut: only periods 1..expected exist, so a cut-off period is never expected
    assert periods_in_window(20, 0, 60, window_hours(21, 23)) == []
    assert periods_in_window(20, 0, 60, window_hours(18, 23)) == [19, 20]


def test_a_place_query_carries_its_hour_window() -> None:
    from app.features.reports.logic import PlaceQuery

    assert PlaceQuery().hours is None
    assert PlaceQuery(hour_from=23, hour_to=1).hours == frozenset({23, 0, 1})
    assert PlaceQuery(hour_to=5).hours == frozenset({5})
    q = PlaceQuery(hour_from=8, hour_to=9).with_entity_id("grid", 3)
    assert (q.grid_id, q.hour_from, q.hour_to) == (3, 8, 9)
    assert q.as_dict()["hour_to"] == 9


def test_late_share_is_of_judged_entries_and_absent_when_none_were_judged() -> None:
    """REP-2 R-7: unjudged legacy rows are left out of the share; nothing judged gives no share, never 0 %."""
    assert logic.late_pct(2, 3) == Decimal("66.67")
    assert logic.late_pct(0, 5) == Decimal("0.00")
    assert logic.late_pct(4, 4) == Decimal("100.00")
    assert logic.late_pct(0, 0) is None and logic.late_pct(1, -1) is None
