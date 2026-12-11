"""U-10 / U-5: the global, versioned grace period (pure rules, app.shared.grace)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.shared import grace as g
from app.shared.grace import GraceVersion
from app.shared.operational_time import NaiveDatetimeError

T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
V1 = GraceVersion(1, datetime(2000, 1, 1, tzinfo=UTC), 15)


@pytest.mark.parametrize(
    "minutes,ok",
    [
        (5, True),
        (15, True),
        (60, True),
        (4, False),
        (61, False),
        (0, False),
        (-5, False),
        (15.0, False),
        ("15", False),
        (True, False),
        (None, False),
    ],
)
def test_grace_bounds_are_5_to_60_inclusive_and_whole_numbers(minutes, ok):
    assert (g.grace_problem(minutes) is None) is ok


def test_the_version_in_force_is_the_latest_that_has_started():
    v2 = GraceVersion(2, T0 + timedelta(days=10), 30)
    assert g.grace_in_force([V1, v2], T0).grace_minutes == 15
    assert (
        g.grace_in_force(
            [V1, v2], T0 + timedelta(days=10) - timedelta(microseconds=1)
        ).grace_minutes
        == 15
    )
    assert (
        g.grace_in_force([V1, v2], T0 + timedelta(days=10)).grace_minutes == 30
    )  # a version applies from its first instant
    assert (
        g.grace_in_force([v2, V1], T0 + timedelta(days=11)).grace_minutes == 30
    )  # order of the list does not matter


def test_no_version_in_force_and_naive_instants_fail_closed():
    with pytest.raises(g.GraceNotConfiguredError):
        g.grace_in_force([GraceVersion(2, T0 + timedelta(days=1), 30)], T0)
    with pytest.raises(g.GraceNotConfiguredError):
        g.grace_in_force([], T0)
    with pytest.raises(NaiveDatetimeError):
        g.grace_in_force([V1], datetime(2026, 3, 1))
    with pytest.raises(NaiveDatetimeError):
        g.grace_in_force([GraceVersion(1, datetime(2000, 1, 1), 15)], T0)


def problem(minutes, effective_from, versions=(V1,), now=T0):
    return g.new_version_problem(list(versions), minutes, effective_from, now)


def test_a_new_version_must_be_in_range_future_and_after_every_existing_version():
    soon = T0 + timedelta(days=1)
    assert problem(30, soon) is None
    assert problem(5, soon) is None and problem(60, soon) is None
    assert (
        problem(4, soon)[0] == "grace_out_of_range" and problem(61, soon)[0] == "grace_out_of_range"
    )
    assert problem(30, T0)[0] == "effective_in_past"  # not even "now"
    assert problem(30, T0 - timedelta(days=1))[0] == "effective_in_past"
    scheduled = GraceVersion(2, soon, 20)
    assert problem(30, soon, (V1, scheduled))[0] == "effective_conflict"  # same instant
    assert (
        problem(30, soon - timedelta(hours=1), (V1, scheduled))[0] == "effective_conflict"
    )  # before a scheduled one
    assert problem(30, soon + timedelta(hours=1), (V1, scheduled)) is None
    assert problem(15, soon)[0] == "nothing_to_change"  # same as the latest version
    assert problem(20, soon + timedelta(hours=1), (V1, scheduled))[0] == "nothing_to_change"


def test_bounds_are_checked_before_dates_and_naive_input_is_a_programming_error():
    assert problem(100, T0 - timedelta(days=1))[0] == "grace_out_of_range"
    with pytest.raises(NaiveDatetimeError):
        problem(30, datetime(2027, 1, 1))


def test_only_a_version_that_has_not_started_and_is_not_the_baseline_can_be_cancelled():
    future = GraceVersion(2, T0 + timedelta(days=1), 30)
    assert g.may_cancel(future, T0, 1) is True
    assert (
        g.may_cancel(GraceVersion(2, T0, 30), T0, 1) is False
    )  # starts now: no longer cancellable
    assert g.may_cancel(GraceVersion(2, T0 - timedelta(days=1), 30), T0, 1) is False
    assert (
        g.may_cancel(GraceVersion(1, T0 + timedelta(days=1), 30), T0, 1) is False
    )  # the baseline, whatever its date


def test_the_module_has_no_pbs_or_schedule_parameter_because_the_grace_is_global():
    import inspect

    for fn in (g.grace_in_force, g.new_version_problem, g.may_cancel, g.grace_problem):
        assert not [n for n in inspect.signature(fn).parameters if "pbs" in n or "schedule" in n]
    assert not [f for f in GraceVersion.__dataclass_fields__ if "pbs" in f or "schedule" in f]
