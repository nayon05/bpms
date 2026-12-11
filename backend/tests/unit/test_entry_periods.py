"""Task 6 pure rules: availability, lateness, reason, and what is stored. No database."""

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.features.data_entry import periods as P
from app.shared.grace import GraceVersion
from app.shared.operational_time import STANDARD_PROFILE, NaiveDatetimeError

DAY = date(2026, 11, 1)
H10_END = datetime(
    2026, 11, 1, 5, 0, tzinfo=UTC
)  # period 10:00-11:00 Asia/Dhaka (+06:00) ends 11:00 local = 05:00Z
DEADLINE = H10_END + timedelta(minutes=15)
US = timedelta(microseconds=1)


BASE_GRACE = [
    GraceVersion(1, datetime(2000, 1, 1, tzinfo=UTC), 15)
]  # the seeded baseline (U-10 default)


def plan(now, reason=None, hour=10, day=DAY):
    return P.plan_write(
        P.resolve_period(day, hour, None, STANDARD_PROFILE),
        STANDARD_PROFILE,
        now,
        reason,
        BASE_GRACE,
    )


def test_not_available_until_the_period_ends_then_available_exactly_at_the_end():
    with pytest.raises(P.EntryNotAvailable) as e:
        plan(H10_END - US)
    assert e.value.status_code == 422 and e.value.code == "entry_not_available"
    ok = plan(H10_END)  # availability is >=
    assert (
        ok.is_late is False
        and ok.late_reason is None
        and ok.period.start_at == datetime(2026, 11, 1, 10, 0, tzinfo=ok.period.start_at.tzinfo)
    )


def test_the_grace_deadline_instant_is_still_on_time_and_one_tick_later_is_late():
    assert plan(DEADLINE).is_late is False  # lateness is strictly >
    with pytest.raises(P.LateReasonRequired) as e:
        plan(DEADLINE + US)
    assert e.value.status_code == 422 and e.value.code == "late_reason_required"
    late = plan(DEADLINE + US, "  meter was offline  ")
    assert late.is_late is True and late.late_reason == "meter was offline"  # stored trimmed
    assert late.grace_deadline_at == DEADLINE


def test_blank_or_missing_reason_does_not_satisfy_a_late_write():
    for r in (None, "", "   ", "\n\t"):
        with pytest.raises(P.LateReasonRequired):
            plan(DEADLINE + timedelta(hours=5), r)


def test_a_reason_is_neither_required_nor_stored_for_an_on_time_write():
    p = plan(H10_END + timedelta(minutes=5), "not needed")
    assert p.is_late is False and p.late_reason is None


def test_a_late_reason_must_have_10_to_200_meaningful_characters():
    late = DEADLINE + timedelta(hours=1)
    for bad, text in (
        ("a" * 9, "at least 10"),
        ("   " + "a" * 9 + "  ", "at least 10"),
        ("a" * 201, "at most 200"),
    ):
        with pytest.raises(P.LateReasonInvalid) as e:
            plan(late, bad)
        assert (
            e.value.status_code == 422
            and e.value.code == "late_reason_invalid"
            and text in str(e.value)
        )
    assert plan(late, "x" * 10).late_reason == "x" * 10  # exactly the minimum
    assert plan(late, "x" * 200).late_reason == "x" * 200  # exactly the maximum
    assert plan(late, "  " + "x" * 10 + "  ").late_reason == "x" * 10  # stored trimmed
    assert not issubclass(
        P.LateReasonInvalid, P.LateReasonRequired
    )  # missing and invalid stay distinguishable


def test_an_over_long_reason_is_refused_even_when_the_write_is_on_time_but_a_short_one_is_just_unused():
    on_time = H10_END + timedelta(minutes=5)
    with pytest.raises(P.LateReasonInvalid):
        plan(on_time, "x" * 201)
    p = plan(on_time, "ok")
    assert p.is_late is False and p.late_reason is None


def test_a_naive_clock_value_is_a_programming_error_not_a_user_error():
    with pytest.raises(NaiveDatetimeError):
        plan(datetime(2026, 11, 1, 12, 0))


def test_day_boundaries_hour_23_ends_at_next_local_midnight_and_future_dates_are_not_available():
    p23_end = datetime(2026, 11, 1, 18, 0, tzinfo=UTC)  # 00:00 on Nov 2 local
    with pytest.raises(P.EntryNotAvailable):
        plan(p23_end - US, hour=23)
    assert plan(p23_end, hour=23).period.operational_date == DAY
    with pytest.raises(P.EntryNotAvailable):
        plan(datetime(2026, 11, 1, 5, 0, tzinfo=UTC), day=date(2026, 11, 3))


def test_an_hour_outside_0_23_and_an_irregular_day_are_422_not_500():
    with pytest.raises(P.Invalid):
        plan(H10_END, hour=24)
    with pytest.raises(P.Invalid):
        P.resolve_period(date(2009, 6, 19), 5, None, STANDARD_PROFILE)  # 23-hour DST day


def v(**over):
    base = dict(
        timezone="Asia/Dhaka",
        day_start_minute=0,
        period_minutes=60,
        period_convention="BEGINNING",
        grace_minutes=15,
        late_entry_policy="ALLOW_REASON",
    )
    base.update(over)
    return SimpleNamespace(**base)


def test_the_stored_standard_version_becomes_the_standard_profile_and_anything_else_is_refused_closed():
    assert P.profile_from_version(v()) == STANDARD_PROFILE
    for ok in (
        dict(day_start_minute=360),
        dict(period_minutes=30),
        dict(period_convention="ENDING"),
    ):  # GATE-1 (10c)
        assert P.profile_from_version(v(**ok)).timezone == "Asia/Dhaka"
    for bad in (
        dict(grace_minutes=4),
        dict(grace_minutes=61),
        dict(day_start_minute=375, period_minutes=30),
        dict(period_minutes=45),
        dict(timezone="UTC"),
        dict(late_entry_policy="REJECT"),
    ):
        with pytest.raises(P.OperationalScheduleUnsupported):
            P.profile_from_version(v(**bad))


def test_error_codes_and_statuses():
    assert (P.OperationalScheduleMissing.status_code, P.OperationalScheduleMissing.code) == (
        409,
        "operational_schedule_missing",
    )
    assert (P.OperationalScheduleNotFound.status_code, P.OperationalScheduleNotFound.code) == (
        404,
        "operational_schedule_missing",
    )
    assert (
        P.OperationalScheduleUnsupported.status_code,
        P.OperationalScheduleUnsupported.code,
    ) == (409, "operational_schedule_unsupported")


def test_describe_day_has_24_periods_in_order_with_the_three_states():
    # period_number is 1-based: number 11 is the 10:00-11:00 hour.
    now = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)  # 11:30 local
    days = P.describe_day(STANDARD_PROFILE, DAY, now, BASE_GRACE)
    assert [d.period_number for d in days] == list(range(1, 25))
    by = {d.period_number: d.state for d in days}
    assert by[11] == P.ENDED_LATE  # ended 11:00, deadline 11:15, now 11:30
    assert by[12] == P.NOT_ENDED and by[24] == P.NOT_ENDED and by[1] == P.ENDED_LATE
    assert {
        d.period_number: d.state
        for d in P.describe_day(STANDARD_PROFILE, DAY, H10_END + timedelta(minutes=10), BASE_GRACE)
    }[11] == P.ON_TIME_WINDOW
    assert {
        d.period_number: d.state
        for d in P.describe_day(STANDARD_PROFILE, DAY, DEADLINE, BASE_GRACE)
    }[11] == P.ON_TIME_WINDOW  # deadline instant is on time
    assert {
        d.period_number: d.state
        for d in P.describe_day(STANDARD_PROFILE, DAY, DEADLINE + US, BASE_GRACE)
    }[11] == P.ENDED_LATE
    assert {
        d.period_number: d.state
        for d in P.describe_day(STANDARD_PROFILE, DAY, H10_END - US, BASE_GRACE)
    }[11] == P.NOT_ENDED
    assert (
        days[10].deadline_at - days[10].end_at == timedelta(minutes=15)
        and days[10].label == "10:00"
    )


def test_the_module_is_pure_no_clock_no_database_no_framework():
    src = (Path(__file__).resolve().parents[2] / "app/features/data_entry/periods.py").read_text()
    assert not re.search(
        r"datetime\.now|utcnow|time\.time\(|\bsqlalchemy\b|\bfastapi\b|\bpydantic\b", src
    )


def test_the_u14_limit_is_enforced_by_the_engine_and_never_added_to_the_database_so_old_reasons_stay_valid():
    """U-14 applies to NEW input only: the 500 DB CHECK (0022) and the 500 request-size guard stay; only the engine narrows."""
    root = Path(__file__).resolve().parents[2]
    schemas = (root / "app/features/data_entry/schemas.py").read_text(encoding="utf-8")
    assert (
        "LateReason = Annotated[str | None, Field(default=None, max_length=500)]" in schemas
    )  # payload guard, not the rule
    versions = list((root / "migrations/versions").glob("*.py"))
    assert not [
        p.name
        for p in versions
        if re.search(
            r"late_reason\)\s*<=\s*200|char_length\(late_reason\)\s*<=\s*200",
            p.read_text(encoding="utf-8"),
        )
    ]


# ---- U-10 / U-5: the grace comes from the global versions, resolved at the period's end ------------------------------------------
def test_the_global_grace_not_the_schedules_decides_lateness_and_is_taken_at_the_period_end():
    v1 = GraceVersion(1, datetime(2000, 1, 1, tzinfo=UTC), 15)
    v2 = GraceVersion(
        2, H10_END + timedelta(days=1), 30
    )  # a later change: it must not touch the 10:00 period
    versions = [v1, v2]
    at_20 = H10_END + timedelta(minutes=20)
    assert (
        P.plan_write(
            P.resolve_period(DAY, 10, None, STANDARD_PROFILE),
            STANDARD_PROFILE,
            at_20,
            "meter was offline",
            versions,
        ).is_late
        is True
    )  # 15-minute grace still applies
    after = [
        GraceVersion(1, datetime(2000, 1, 1, tzinfo=UTC), 15),
        GraceVersion(2, H10_END - timedelta(days=1), 30),
    ]
    assert (
        P.plan_write(
            P.resolve_period(DAY, 10, None, STANDARD_PROFILE), STANDARD_PROFILE, at_20, None, after
        ).is_late
        is False
    )  # 30 minutes in force at the period's end
    assert P.plan_write(
        P.resolve_period(DAY, 10, None, STANDARD_PROFILE),
        STANDARD_PROFILE,
        H10_END + timedelta(minutes=30),
        None,
        after,
    ).grace_deadline_at == H10_END + timedelta(minutes=30)


def test_describe_day_uses_the_grace_of_each_period_when_a_change_starts_mid_day():
    start_of_noon_period = H10_END + timedelta(
        hours=1
    )  # a change taking effect at the end of the 11:00 period
    versions = [
        GraceVersion(1, datetime(2000, 1, 1, tzinfo=UTC), 15),
        GraceVersion(2, start_of_noon_period, 45),
    ]
    days = {
        d.period_number: d
        for d in P.describe_day(STANDARD_PROFILE, DAY, H10_END + timedelta(hours=5), versions)
    }
    assert days[11].deadline_at - days[11].end_at == timedelta(minutes=15)  # ends before the change
    assert days[12].deadline_at - days[12].end_at == timedelta(
        minutes=45
    )  # ends at/after the change


def test_the_plan_requires_the_grace_versions_so_a_default_can_never_be_assumed_silently():
    import inspect

    assert inspect.signature(P.plan_write).parameters["grace"].default is inspect.Parameter.empty
    assert inspect.signature(P.describe_day).parameters["grace"].default is inspect.Parameter.empty


# ---- Task 10 stage 10c: periods named by their start on any grid; U-5 takeover ------------------------------------------
HALF = P.profile_from_version(
    v(day_start_minute=360, period_minutes=30)
)  # 06:00 day, 30-minute periods


def test_a_period_is_named_by_its_start_on_any_grid_and_by_its_hour_only_on_the_standard_grid():
    start = datetime(2026, 11, 1, 20, 30, tzinfo=UTC)  # 2026-11-02 02:30 Dhaka, owned by Nov 1
    p = P.resolve_period(DAY, None, start, HALF)
    assert (p.operational_date, p.period_number, p.label) == (DAY, 42, "02:30")
    with pytest.raises(P.PeriodInvalid, match="period_start_at"):
        P.resolve_period(DAY, 10, None, HALF)  # an hour label cannot name it
    with pytest.raises(P.PeriodInvalid):
        P.resolve_period(DAY, None, start + timedelta(minutes=10), HALF)  # off the grid
    with pytest.raises(P.PeriodInvalid):
        P.resolve_period(DAY, None, None, HALF)
    assert P.resolve_period(DAY, 10, None, STANDARD_PROFILE) == P.resolve_period(
        DAY, None, datetime(2026, 11, 1, 4, tzinfo=UTC), STANDARD_PROFILE
    )


def test_u5_the_next_version_takes_over_at_its_first_day_start_and_old_periods_after_it_are_superseded():
    takeover = P.first_period_start(date(2026, 11, 2), HALF)  # 2026-11-02 06:00 Dhaka
    assert takeover == datetime(2026, 11, 2, 0, 0, tzinfo=UTC)
    # standard grid, Nov 2: no conflict (its day starts at 00:00 Nov 2, the old day ends 06:00 Nov 2 -> the old grid wins until 06:00)
    old_last = P.resolve_period(
        DAY, None, datetime(2026, 11, 2, 23, 30, tzinfo=UTC) - timedelta(days=1), HALF
    )
    P.check_not_superseded(old_last, None)
    earlier = P.first_period_start(
        date(2026, 11, 2), STANDARD_PROFILE
    )  # a 00:00 day takes over at 00:00 Nov 2
    late_old = P.resolve_period(
        DAY, None, datetime(2026, 11, 1, 19, 0, tzinfo=UTC), HALF
    )  # 01:00 Nov 2 of the 06:00 grid
    with pytest.raises(P.PeriodSuperseded):
        P.check_not_superseded(late_old, earlier)
    states = {
        d.period_number: d.state
        for d in P.describe_day(HALF, DAY, datetime(2026, 11, 3, tzinfo=UTC), BASE_GRACE, earlier)
    }
    assert (
        states[36] == P.ENDED_LATE and states[37] == P.SUPERSEDED and states[48] == P.SUPERSEDED
    )  # 23:30 kept, 00:00 onward cut


def test_ending_labels_reach_the_entry_screen():
    ending = P.profile_from_version(v(period_convention="ENDING"))
    day = P.describe_day(ending, DAY, datetime(2026, 11, 3, tzinfo=UTC), BASE_GRACE)
    assert (day[0].label, day[-1].label) == ("01:00", "24:00") and len(day) == 24
