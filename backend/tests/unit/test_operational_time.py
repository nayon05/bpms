"""Operational-time engine (PURE). Includes the U-3 boundary tests of the Task 0A test plan (L1-L14).

Profile under test: Asia/Dhaka, day start 00:00, 60-minute periods, HOUR_BEGINNING, grace 15 min, ALLOW_REASON.
Every `now` is an explicit argument; nothing here reads the clock.
"""

import ast
import dataclasses
import os
import time as time_module
from datetime import UTC, date, datetime, time, timedelta, timezone, tzinfo
from itertools import groupby
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app.shared import operational_time as ot
from app.shared.operational_time import (
    STANDARD_PROFILE,
    EntryOutcome,
    EntryTiming,
    InvalidPeriodError,
    IrregularOperationalDayError,
    NaiveDatetimeError,
    OperationalTimeError,
    ReasonCheck,
    ScheduleProfile,
    UnsupportedProfileError,
    evaluate_entry,
    grace_deadline_at,
    period_for_instant,
    period_for_number,
    period_from_legacy,
    periods_in_day,
    validate_reason,
)

DHAKA = ZoneInfo("Asia/Dhaka")
EPS = timedelta(microseconds=1)
SOURCE_PATH = Path(__file__).resolve().parents[2] / "app/shared/operational_time.py"


def dhaka(y, m, d, h=0, mi=0, s=0, us=0) -> datetime:
    return datetime(y, m, d, h, mi, s, us, tzinfo=DHAKA)


# The reference period of the boundary tests: 2026-03-02 [10:00, 11:00); grace deadline 11:15.
P = period_for_instant(dhaka(2026, 3, 2, 10, 30))
END = dhaka(2026, 3, 2, 11, 0)
DEADLINE = dhaka(2026, 3, 2, 11, 15)


# ---- 13.1 period calculation --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "hour,minute,number,start_h,end_h",
    [
        (0, 0, 1, 0, 1),
        (0, 59, 1, 0, 1),
        (1, 0, 2, 1, 2),
        (1, 59, 2, 1, 2),
        (10, 0, 11, 10, 11),
        (10, 59, 11, 10, 11),
        (11, 0, 12, 11, 12),
        (23, 0, 24, 23, 24),
        (23, 59, 24, 23, 24),
    ],
)
def test_period_boundaries_number_and_identity(hour, minute, number, start_h, end_h):
    p = period_for_instant(dhaka(2026, 3, 2, hour, minute, 59, 999999))
    assert p.period_number == number
    assert p.start_at == dhaka(2026, 3, 2, start_h)
    assert p.end_at == dhaka(2026, 3, 2) + timedelta(hours=end_h)
    assert p.operational_date == date(2026, 3, 2)
    assert p.identity == p.start_at and p.label == f"{start_h:02d}:00"
    assert (p.timezone, p.convention.value) == ("Asia/Dhaka", "BEGINNING")


def test_start_inclusive_end_exclusive_half_open():
    p = period_for_instant(dhaka(2026, 3, 2, 10))
    assert p.start_at == dhaka(2026, 3, 2, 10)  # the start belongs to this period
    assert (
        period_for_instant(p.start_at - EPS).period_number == 10
    )  # one instant earlier: previous period
    assert period_for_instant(p.end_at - EPS) == p  # last instant of the period
    nxt = period_for_instant(p.end_at)  # the end instant belongs to the next period
    assert nxt.period_number == 12 and nxt.start_at == p.end_at


def test_date_rollover_at_midnight():
    last = period_for_instant(dhaka(2026, 3, 1, 23, 59, 59, 999999))
    first = period_for_instant(dhaka(2026, 3, 2, 0, 0))
    assert (last.operational_date, last.period_number) == (date(2026, 3, 1), 24)
    assert last.end_at == dhaka(2026, 3, 2)
    assert (first.operational_date, first.period_number) == (date(2026, 3, 2), 1)
    assert first.start_at == last.end_at  # contiguous, no gap, no overlap


def test_day_has_24_contiguous_60_minute_periods():
    ps = periods_in_day(date(2026, 3, 2))
    assert [p.period_number for p in ps] == list(range(1, 25))
    assert ps[0].start_at == dhaka(2026, 3, 2) and ps[-1].end_at == dhaka(2026, 3, 3)
    for a, b in zip(ps, ps[1:], strict=False):
        assert a.end_at == b.start_at
    assert all(p.end_at - p.start_at == timedelta(minutes=60) for p in ps)


@pytest.mark.parametrize(
    "day", [date(2028, 2, 29), date(2026, 12, 31), date(2027, 1, 1), date(2026, 3, 2)]
)
def test_legacy_mapping_equals_calendar_date_and_hour_for_every_hour(day):
    for hour in range(24):
        p = period_from_legacy(day, hour)
        assert (p.entry_date, p.entry_hour) == (day, hour)
        assert (p.start_at.date(), p.start_at.hour) == (
            day,
            hour,
        )  # initial profile: same as the calendar hour
        assert p.period_number == hour + 1 and p.operational_date == day
        assert period_for_instant(p.start_at) == p


def test_every_minute_of_a_day_lands_in_exactly_the_period_that_contains_it():
    day_start = dhaka(2026, 3, 2)
    for minute in range(1440):
        for offset in (timedelta(0), timedelta(seconds=59, microseconds=999999)):
            t = day_start + timedelta(minutes=minute) + offset
            p = period_for_instant(t)
            assert p.start_at <= t < p.end_at
            assert p == period_for_number(p.operational_date, p.period_number)


def test_invalid_period_numbers_and_legacy_keys_are_rejected():
    for bad in (0, 25, -1, True, "1", 1.0, None):
        with pytest.raises(InvalidPeriodError):
            period_for_number(date(2026, 3, 2), bad)
    for bad in (-1, 24, True, "3", 3.0, None):
        with pytest.raises(
            InvalidPeriodError, match="entry_hour"
        ):  # rejected by the legacy check itself
            period_from_legacy(date(2026, 3, 2), bad)
    with pytest.raises(InvalidPeriodError):
        period_for_number(datetime(2026, 3, 2), 1)  # a datetime is not an operational date
    with pytest.raises(InvalidPeriodError):
        period_for_number("2026-03-02", 1)


# ---- 13.2 timezone --------------------------------------------------------------------------------------
def test_aware_input_in_any_timezone_gives_the_same_period():
    instant_utc = datetime(2026, 3, 1, 18, 30, tzinfo=UTC)  # = 2026-03-02 00:30 in Dhaka
    expected = period_for_instant(dhaka(2026, 3, 2, 0, 30))
    assert expected.operational_date == date(2026, 3, 2) and expected.period_number == 1
    for tz in (
        UTC,
        ZoneInfo("America/New_York"),
        ZoneInfo("Asia/Dhaka"),
        timezone(timedelta(hours=-5)),
        timezone(timedelta(hours=5, minutes=30)),
    ):
        assert period_for_instant(instant_utc.astimezone(tz)) == expected


def test_dhaka_local_midnight_differs_from_utc_date():
    # 2026-03-01 20:00 UTC is already 2026-03-02 02:00 in Dhaka: the operational date follows Dhaka, not UTC.
    p = period_for_instant(datetime(2026, 3, 1, 20, 0, tzinfo=UTC))
    assert (p.operational_date, p.period_number) == (date(2026, 3, 2), 3)


def test_outputs_are_aware_in_asia_dhaka_with_correct_offset():
    p = period_for_instant(datetime(2026, 3, 1, 20, 0, tzinfo=UTC))
    for t in (p.start_at, p.end_at):
        assert (
            t.tzinfo is not None
            and t.utcoffset() == timedelta(hours=6)
            and str(t.tzinfo) == "Asia/Dhaka"
        )
    assert p.start_at.astimezone(UTC) == datetime(2026, 3, 1, 20, 0, tzinfo=UTC)


class _NoOffset(tzinfo):
    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None

    def tzname(self, dt):
        return "none"


def test_naive_datetimes_are_rejected_never_interpreted():
    naive = datetime(2026, 3, 2, 10, 30)
    with pytest.raises(NaiveDatetimeError):
        period_for_instant(naive)
    with pytest.raises(NaiveDatetimeError):
        evaluate_entry(P, naive)
    with pytest.raises(NaiveDatetimeError):
        period_for_instant(
            datetime(2026, 3, 2, 10, tzinfo=_NoOffset())
        )  # tzinfo present but no offset
    with pytest.raises(OperationalTimeError):
        period_for_instant("2026-03-02T10:30:00+06:00")  # type: ignore[arg-type]
    assert issubclass(NaiveDatetimeError, ValueError)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timezone": "UTC"},
        {"timezone": "Mars/Olympus"},
        {"day_start": time(19, 30)},
        {"period_minutes": 45},
        {"period_minutes": 120},
        {"period_minutes": 0},
        {"period_minutes": 30, "day_start": time(6, 15)},
        {"period_minutes": 15, "day_start": time(6, 10)},
        {"day_start": time(6, 0, 30)},
        {"grace_minutes": 4},
        {"grace_minutes": 0},
        {"grace_minutes": 61},
        {"grace_minutes": -1},
        {"convention": "MIDDLE"},
        {"late_entry_policy": "ALLOW"},
    ],
)
def test_unsupported_profiles_are_rejected_explicitly(kwargs):
    with pytest.raises(UnsupportedProfileError):
        ScheduleProfile(**kwargs)
    assert ScheduleProfile() == STANDARD_PROFILE


@pytest.mark.parametrize("minutes", [5, 6, 15, 30, 59, 60])
def test_the_grace_period_accepts_5_to_60_minutes_inclusive_and_moves_the_deadline(minutes):
    """U-10: the profile now carries the globally configured grace; 5 and 60 are the inclusive bounds."""
    profile = ScheduleProfile(grace_minutes=minutes)
    assert (ot.GRACE_MIN_MINUTES, ot.GRACE_MAX_MINUTES, ot.GRACE_MINUTES) == (5, 60, 15)
    assert grace_deadline_at(P, profile) == P.end_at + timedelta(minutes=minutes)
    assert (
        evaluate_entry(P, P.end_at + timedelta(minutes=minutes), None, profile=profile).timing
        is EntryTiming.ON_TIME
    )
    assert (
        evaluate_entry(
            P, P.end_at + timedelta(minutes=minutes, microseconds=1), None, profile=profile
        ).timing
        is EntryTiming.LATE
    )


def test_operational_days_that_are_not_24_hours_long_are_rejected():
    # Bangladesh used daylight-saving time in 2009: 2009-06-19 had 23 hours, 2009-12-31 had 25 hours.
    for day in (date(2009, 6, 19), date(2009, 12, 31)):
        with pytest.raises(IrregularOperationalDayError):
            period_for_number(day, 1)
    with pytest.raises(IrregularOperationalDayError):
        period_for_instant(datetime(2009, 6, 19, 12, 0, tzinfo=DHAKA))
    assert period_for_number(date(2009, 6, 20), 1).start_at.utcoffset() == timedelta(
        hours=7
    )  # ordinary day
    assert period_for_number(date(2026, 3, 2), 1).start_at.utcoffset() == timedelta(hours=6)


# ---- 13.3 / L1-L2 availability ------------------------------------------------------------------------------
def test_entry_is_unavailable_before_period_end_available_at_and_after():
    before = evaluate_entry(P, END - EPS)
    at = evaluate_entry(P, END)
    after = evaluate_entry(P, END + EPS)
    assert (before.is_available, before.timing, before.outcome) == (
        False,
        EntryTiming.NOT_AVAILABLE,
        EntryOutcome.NOT_AVAILABLE,
    )
    assert (at.is_available, at.timing, at.outcome) == (
        True,
        EntryTiming.ON_TIME,
        EntryOutcome.ACCEPTED,
    )
    assert (after.is_available, after.timing) == (True, EntryTiming.ON_TIME)
    assert not before.is_late and not before.reason_required and not before.accepted
    assert at.entry_available_at == P.end_at == END  # entry_available_at = period_end_at


def test_a_period_in_progress_is_not_available_even_though_it_has_started():
    assert not evaluate_entry(P, P.start_at).is_available  # the period has started but not ended
    assert not evaluate_entry(P, END - timedelta(seconds=1)).is_available
    assert evaluate_entry(P, dhaka(2026, 3, 2, 23, 59)).is_available


# ---- 13.4 / L3-L5, L9, L12 grace boundaries --------------------------------------------------------------------
@pytest.mark.parametrize(
    "delta,late",
    [
        (timedelta(0), False),
        (EPS, False),
        (timedelta(minutes=7, seconds=30), False),
        (timedelta(minutes=15) - EPS, False),
        (timedelta(minutes=15), False),  # exactly the deadline: on time
        (timedelta(minutes=15) + EPS, True),
        (timedelta(minutes=16), True),
        (timedelta(hours=3), True),
    ],
)
def test_lateness_is_strictly_greater_than_the_grace_deadline(delta, late):
    e = evaluate_entry(P, END + delta)
    assert e.is_late is late and e.reason_required is late
    assert e.timing is (EntryTiming.LATE if late else EntryTiming.ON_TIME)
    assert e.is_available and e.grace_deadline_at == DEADLINE == END + timedelta(minutes=15)


def test_grace_deadline_is_exactly_15_minutes_after_period_end():
    assert grace_deadline_at(P) == P.end_at + timedelta(minutes=15)
    last = period_for_instant(
        dhaka(2026, 3, 2, 23, 30)
    )  # ends at midnight: deadline 00:15 next day
    assert (last.end_at, grace_deadline_at(last)) == (dhaka(2026, 3, 3), dhaka(2026, 3, 3, 0, 15))
    first = period_for_instant(dhaka(2026, 3, 2, 0, 10))
    assert grace_deadline_at(first) == dhaka(2026, 3, 2, 1, 15)
    e = evaluate_entry(last, dhaka(2026, 3, 3, 0, 15))
    assert not e.is_late
    assert evaluate_entry(last, dhaka(2026, 3, 3, 0, 15) + EPS).is_late


def test_late_entries_are_never_rejected_merely_for_being_late():
    e = evaluate_entry(P, END + timedelta(days=30), "meter was offline")
    assert e.is_late and e.accepted and e.outcome is EntryOutcome.ACCEPTED


def test_instants_in_other_timezones_use_the_same_boundaries():
    now = (DEADLINE).astimezone(UTC)
    assert not evaluate_entry(P, now).is_late
    assert evaluate_entry(P, now + EPS).is_late


# ---- 13.5 / L6-L8, L13 reason validation ---------------------------------------------------------------------------
LATE = DEADLINE + EPS


def test_on_time_entries_do_not_need_a_reason_and_may_carry_one():
    none = evaluate_entry(P, END, None)
    assert (none.reason_required, none.reason_check, none.accepted) == (
        False,
        ReasonCheck.NOT_REQUIRED,
        True,
    )
    optional = evaluate_entry(P, END, "slow meter")
    assert (
        optional.reason_required,
        optional.reason_check,
        optional.is_late,
        optional.accepted,
    ) == (False, ReasonCheck.VALID, False, True)
    for blank in ("", "   ", "\t\n"):
        e = evaluate_entry(P, END, blank)
        assert (
            e.accepted and e.reason_check is ReasonCheck.NOT_REQUIRED
        )  # blank optional reason = not supplied


def test_late_entry_with_a_valid_reason_is_accepted():
    for reason in (
        "meter offline",
        "  padded reason  ",
        "a" * 10,
        "a" * 200,
    ):  # U-14: 10 to 200 meaningful characters
        e = evaluate_entry(P, LATE, reason)
        assert (e.is_late, e.reason_required, e.reason_check, e.outcome) == (
            True,
            True,
            ReasonCheck.VALID,
            EntryOutcome.ACCEPTED,
        )


def test_late_entry_without_a_reason_is_rejected_deterministically():
    missing = evaluate_entry(P, LATE, None)
    assert (missing.reason_check, missing.outcome, missing.accepted) == (
        ReasonCheck.MISSING,
        EntryOutcome.REJECTED_REASON_REQUIRED,
        False,
    )
    for blank in ("", " ", "   \t\n "):
        e = evaluate_entry(P, LATE, blank)
        assert (e.reason_check, e.outcome, e.accepted) == (
            ReasonCheck.BLANK,
            EntryOutcome.REJECTED_REASON_REQUIRED,
            False,
        )
    assert evaluate_entry(P, LATE, None) == missing  # same input, same result


def test_reason_length_limits_are_10_to_200_meaningful_characters():
    """U-14. 'Meaningful' = after trimming surrounding whitespace."""
    assert (ot.LATE_REASON_MIN_LENGTH, ot.LATE_REASON_MAX_LENGTH) == (10, 200)
    assert validate_reason("a" * 10, True) is ReasonCheck.VALID  # exactly the minimum
    assert validate_reason("a" * 9, True) is ReasonCheck.TOO_SHORT
    assert validate_reason("a" * 200, True) is ReasonCheck.VALID  # exactly the maximum
    assert validate_reason("a" * 201, True) is ReasonCheck.TOO_LONG
    # surrounding whitespace never counts, in either direction
    assert validate_reason("   " + "a" * 9 + "   ", True) is ReasonCheck.TOO_SHORT
    assert validate_reason("  " + "a" * 10 + "  ", True) is ReasonCheck.VALID
    assert validate_reason(" " + "a" * 200 + " ", True) is ReasonCheck.VALID
    assert validate_reason(" " + "a" * 201 + " ", True) is ReasonCheck.TOO_LONG
    # inner whitespace is part of the text
    assert validate_reason("ab cd ef gh", True) is ReasonCheck.VALID
    # a whitespace-only text is blank however long it is
    assert validate_reason(" " * 300, True) is ReasonCheck.BLANK
    assert validate_reason(" " * 300, False) is ReasonCheck.NOT_REQUIRED


def test_a_too_short_or_too_long_late_reason_is_rejected_as_invalid_not_as_missing():
    short = evaluate_entry(P, LATE, "too short")
    assert (short.reason_check, short.outcome, short.accepted) == (
        ReasonCheck.TOO_SHORT,
        EntryOutcome.REJECTED_REASON_INVALID,
        False,
    )
    long = evaluate_entry(P, LATE, "a" * 201)
    assert (long.reason_check, long.outcome) == (
        ReasonCheck.TOO_LONG,
        EntryOutcome.REJECTED_REASON_INVALID,
    )
    assert (
        evaluate_entry(P, LATE, "a" * 200).accepted and evaluate_entry(P, LATE, "a" * 10).accepted
    )


def test_the_minimum_applies_only_when_a_reason_is_required_but_the_maximum_always_does():
    on_time_short = evaluate_entry(
        P, END, "ok"
    )  # on time: a reason is not needed, so a short one is simply unused
    assert (on_time_short.reason_required, on_time_short.accepted) == (False, True)
    on_time_long = evaluate_entry(P, END, "a" * 201)
    assert (on_time_long.reason_check, on_time_long.outcome) == (
        ReasonCheck.TOO_LONG,
        EntryOutcome.REJECTED_REASON_INVALID,
    )
    assert validate_reason("ok", False) is ReasonCheck.VALID


def test_before_period_end_the_outcome_is_not_available_whatever_the_reason():
    for reason in (None, "", "valid reason"):
        assert evaluate_entry(P, END - EPS, reason).outcome is EntryOutcome.NOT_AVAILABLE


def test_a_reason_validator_can_be_injected_and_receives_the_requirement():
    calls = []

    def strict(reason, required):
        calls.append((reason, required))
        return (
            ReasonCheck.VALID
            if reason and len(reason.strip()) >= 5
            else ReasonCheck.BLANK
            if required
            else ReasonCheck.NOT_REQUIRED
        )

    assert not evaluate_entry(P, LATE, "four", reason_validator=strict).accepted
    assert evaluate_entry(P, LATE, "fives", reason_validator=strict).accepted
    assert evaluate_entry(P, END, None, reason_validator=strict).accepted
    assert calls == [("four", True), ("fives", True), (None, False)]
    assert not evaluate_entry(
        P, LATE, "four"
    ).accepted  # the default validator (U-14 minimum) is unchanged by the injection
    assert evaluate_entry(P, LATE, "four words here").accepted


# ---- 13.6 determinism / L14 -----------------------------------------------------------------------------------------
def test_identical_inputs_give_identical_results():
    a = evaluate_entry(P, LATE, "reason")
    b = evaluate_entry(P, LATE, "reason")
    assert a == b and hash(a) == hash(b)
    assert period_for_instant(dhaka(2026, 3, 2, 10, 30)) == P and hash(P) == hash(
        period_for_instant(dhaka(2026, 3, 2, 10, 1))
    )


def test_changing_now_changes_the_result_only_across_the_two_boundaries():
    seen = []
    for seconds in range(-120, 1200, 30):  # two minutes before the end to twenty minutes after
        e = evaluate_entry(P, END + timedelta(seconds=seconds))
        seen.append(e.timing)
        assert e.timing is (
            EntryTiming.NOT_AVAILABLE
            if seconds < 0
            else EntryTiming.ON_TIME
            if seconds <= 900
            else EntryTiming.LATE
        )
    assert [k for k, _ in groupby(seen)] == [
        EntryTiming.NOT_AVAILABLE,
        EntryTiming.ON_TIME,
        EntryTiming.LATE,
    ]


def test_results_do_not_depend_on_the_machine_timezone():
    if not hasattr(time_module, "tzset"):
        pytest.skip("time.tzset is unavailable on this platform (static guard below still applies)")
    reference = (period_for_instant(dhaka(2026, 3, 2, 10, 30)), evaluate_entry(P, LATE, "r"))
    old = os.environ.get("TZ")
    try:
        for zone in ("UTC", "America/Los_Angeles", "Pacific/Kiritimati"):
            os.environ["TZ"] = zone
            time_module.tzset()
            assert (
                period_for_instant(dhaka(2026, 3, 2, 10, 30)),
                evaluate_entry(P, LATE, "r"),
            ) == reference
            assert period_for_instant(
                datetime(2026, 3, 1, 18, 30, tzinfo=UTC)
            ).operational_date == date(2026, 3, 2)
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time_module.tzset()


def test_module_is_pure_by_static_inspection():
    tree = ast.parse(SOURCE_PATH.read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    assert imported <= {
        "__future__",
        "collections.abc",
        "dataclasses",
        "datetime",
        "enum",
        "zoneinfo",
    }, imported
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            assert node.attr not in {
                "now",
                "utcnow",
                "today",
                "fromtimestamp",
                "localtime",
                "getenv",
                "environ",
            }, node.attr
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "astimezone"
        ):
            assert node.args or node.keywords, (
                "astimezone() without an argument uses the machine timezone"
            )
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in {"open", "print", "input", "eval", "exec"}


# ---- 13.7 immutability and input safety -------------------------------------------------------------------------------
def test_result_objects_and_profile_are_immutable():
    e = evaluate_entry(P, LATE, "reason")
    for obj, field in ((P, "period_number"), (e, "timing"), (STANDARD_PROFILE, "grace_minutes")):
        with pytest.raises(dataclasses.FrozenInstanceError):
            setattr(obj, field, 99)
    assert {P: 1}[period_for_instant(dhaka(2026, 3, 2, 10, 5))] == 1  # hashable


def test_inputs_are_not_mutated():
    reason = "  keep me  "
    now = LATE
    instant = datetime(2026, 3, 2, 4, 30, tzinfo=UTC)
    profile_before = dataclasses.replace(STANDARD_PROFILE)
    evaluate_entry(P, now, reason)
    period_for_instant(instant)
    assert (reason, now, instant) == (
        "  keep me  ",
        DEADLINE + EPS,
        datetime(2026, 3, 2, 4, 30, tzinfo=UTC),
    )
    assert instant.tzinfo is UTC and STANDARD_PROFILE == profile_before


def test_constants_match_the_approved_profile():
    assert (
        ot.OPERATIONAL_TIMEZONE,
        ot.PERIOD_MINUTES,
        ot.GRACE_MINUTES,
        ot.PERIODS_PER_DAY,
        ot.LATE_REASON_MIN_LENGTH,
        ot.LATE_REASON_MAX_LENGTH,
    ) == ("Asia/Dhaka", 60, 15, 24, 10, 200)
    assert (
        STANDARD_PROFILE.day_start == time(0, 0)
        and STANDARD_PROFILE.convention.value == "BEGINNING"
    )
    assert STANDARD_PROFILE.late_entry_policy.value == "ALLOW_REASON"


# ---- GATE-1 (Task 10): every profile value may change ------------------------------------------------------------------
@pytest.mark.parametrize(
    "kwargs",
    [
        {"period_minutes": 30},
        {"period_minutes": 15},
        {"convention": "ENDING"},
        {"day_start": time(6, 0)},
        {"day_start": time(19, 30), "period_minutes": 30},
        {"day_start": time(23, 45), "period_minutes": 15},
    ],
)
def test_gate_profiles_are_accepted(kwargs):
    profile = ScheduleProfile(**kwargs)
    assert profile.periods_per_day * profile.period_minutes == 24 * 60


def test_a_day_starting_at_06_00_owns_the_early_hours_of_the_next_calendar_date():
    p = ScheduleProfile(day_start=time(6, 0))
    first, last = (
        ot.periods_in_day(date(2026, 3, 2), p)[0],
        ot.periods_in_day(date(2026, 3, 2), p)[-1],
    )
    assert first.start_at == dhaka(2026, 3, 2, 6) and last.end_at == dhaka(2026, 3, 3, 6)
    assert ot.operational_date_of(dhaka(2026, 3, 3, 5, 59), p) == date(2026, 3, 2)
    assert ot.operational_date_of(dhaka(2026, 3, 3, 6, 0), p) == date(2026, 3, 3)
    q = period_for_instant(dhaka(2026, 3, 3, 2, 10), p)
    assert (q.operational_date, q.period_number, q.start_at) == (
        date(2026, 3, 2),
        21,
        dhaka(2026, 3, 3, 2),
    )
    assert not q.is_legacy_hour


@pytest.mark.parametrize("minutes", [15, 30, 60])
def test_sub_hour_grids_tile_the_day_and_every_period_lies_inside_one_clock_hour(minutes):
    p = ScheduleProfile(
        period_minutes=minutes, day_start=time(19, 30) if minutes != 60 else time(19, 0)
    )
    day = ot.periods_in_day(date(2026, 3, 2), p)
    assert len(day) == 24 * 60 // minutes
    assert all(a.end_at == b.start_at for a, b in zip(day, day[1:], strict=False))
    assert all(
        x.start_at.replace(minute=0)
        == (x.end_at - timedelta(microseconds=1)).replace(minute=0, second=0, microsecond=0)
        for x in day
    )
    for x in day:
        assert (
            period_for_instant(
                x.start_at + timedelta(minutes=minutes) - timedelta(microseconds=1), p
            )
            == x
        )
        assert ot.period_for_start(x.operational_date, x.start_at, p) == x


def test_period_for_start_refuses_off_grid_instants_and_other_days():
    p = ScheduleProfile(period_minutes=30)
    with pytest.raises(InvalidPeriodError):
        ot.period_for_start(date(2026, 3, 2), dhaka(2026, 3, 2, 10, 15), p)
    with pytest.raises(InvalidPeriodError):
        ot.period_for_start(date(2026, 3, 1), dhaka(2026, 3, 2, 10, 0), p)


def test_ending_changes_only_the_label():
    begin, end = STANDARD_PROFILE, ScheduleProfile(convention="ENDING")
    a, b = (
        period_for_number(date(2026, 3, 2), 11, begin),
        period_for_number(date(2026, 3, 2), 11, end),
    )
    assert (a.start_at, a.end_at) == (b.start_at, b.end_at) and a.identity == b.identity
    assert (a.label, b.label) == ("10:00", "11:00")
    assert period_for_number(date(2026, 3, 2), 24, end).label == "24:00"
    assert end.is_standard and b.entry_hour == 10  # same grid: the legacy key still names it


def test_the_legacy_key_exists_only_on_the_standard_grid():
    p = ScheduleProfile(period_minutes=30)
    with pytest.raises(UnsupportedProfileError):
        period_from_legacy(date(2026, 3, 2), 3, p)
    with pytest.raises(InvalidPeriodError):
        _ = period_for_number(date(2026, 3, 2), 7, p).entry_hour
    assert not ScheduleProfile(day_start=time(6, 0)).is_standard


def test_the_temporary_standard_only_guard_is_gone_once_every_consumer_supports_gate_1():
    assert not hasattr(ot, "require_standard")
