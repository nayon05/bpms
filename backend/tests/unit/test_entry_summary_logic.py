"""HE-1 pure rules: the clock-hour window, period selection on 60- and 30-minute grids, and cell counting."""

from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.features.data_entry import periods as pr
from app.features.data_entry.summary_logic import count, select_periods, window_hours
from app.shared.grace import GraceVersion
from app.shared.operational_time import ScheduleProfile

DAY = date(2026, 11, 1)
NOW = datetime(2026, 11, 1, 5, 10, tzinfo=UTC)  # 11:10 Asia/Dhaka
GRACE = [
    GraceVersion(version_no=1, effective_from=datetime(2000, 1, 1, tzinfo=UTC), grace_minutes=15)
]


def day(minutes: int = 60, start: time = time(0, 0)) -> list[pr.PeriodState]:
    return pr.describe_day(
        ScheduleProfile(period_minutes=minutes, day_start=start), DAY, NOW, GRACE
    )


@pytest.mark.parametrize(
    ("a", "b", "hours"),
    [
        (None, None, None),
        (11, None, {11}),
        (None, 11, {11}),
        (11, 11, {11}),
        (9, 11, {9, 10, 11}),
        (22, 1, {22, 23, 0, 1}),
        (0, 23, set(range(24))),
    ],
)
def test_window_hours(a: int | None, b: int | None, hours: set[int] | None) -> None:
    got = window_hours(a, b)
    assert (None if got is None else set(got)) == hours


def test_one_hour_selects_one_60_minute_period_and_two_30_minute_periods() -> None:
    assert [p.label for p in select_periods(day(), window_hours(11, None), "Asia/Dhaka")] == [
        "11:00"
    ]
    thirty = select_periods(day(30), window_hours(10, None), "Asia/Dhaka")
    assert [p.label for p in thirty] == ["10:00", "10:30"]
    assert len(select_periods(day(), None, "Asia/Dhaka")) == 24


def test_a_day_starting_at_06_00_keeps_its_own_order_and_reaches_the_next_calendar_day() -> None:
    periods = day(60, time(6, 0))
    got = select_periods(periods, window_hours(22, 1), "Asia/Dhaka")
    assert [p.label for p in got] == ["22:00", "23:00", "00:00", "01:00"]
    assert got[-1].start_at == datetime(2026, 11, 1, 19, 0, tzinfo=UTC)  # 01:00 on 2026-11-02 Dhaka


def test_count_separates_missing_late_not_open_and_each_status() -> None:
    periods = select_periods(
        day(), window_hours(8, 12), "Asia/Dhaka"
    )  # 08, 09 late; 10 on time; 11, 12 not ended
    by_label = {p.label: p for p in periods}
    status_of = {
        (1, by_label["08:00"].start_at): "SUBMITTED",
        (1, by_label["10:00"].start_at): "DRAFT",
        (2, by_label["09:00"].start_at): "APPROVED",
        (9, by_label["09:00"].start_at): "LOCKED",  # another feeder: not counted
    }
    c = count([1, 2], periods, status_of)
    assert (c.feeders, c.cells) == (2, 10)
    assert (c.submitted, c.draft, c.approved, c.locked, c.corrected) == (1, 1, 1, 0, 0)
    assert c.not_open == 4  # 11:00 and 12:00 for both feeders
    assert (
        c.not_entered == 3 and c.late == 2
    )  # feeder 1 09:00, feeder 2 08:00 (late); feeder 2 10:00 (on time)


def test_superseded_periods_are_not_cells() -> None:
    takeover = datetime(2026, 11, 1, 18, 0, tzinfo=UTC)  # midnight Dhaka: nothing superseded
    assert all(
        p.state != pr.SUPERSEDED
        for p in pr.describe_day(ScheduleProfile(), DAY, NOW, GRACE, takeover)
    )
    early = takeover - timedelta(hours=2)  # 22:00 Dhaka: the 22:00 and 23:00 periods end after it
    periods = pr.describe_day(ScheduleProfile(), DAY, NOW, GRACE, early)
    assert sum(p.state == pr.SUPERSEDED for p in periods) == 2
    assert count([1], periods, {}).cells == 22
