"""U-8: the versioned, global flat-run threshold (pure rules in app/shared/flat_run_config.py)."""

from datetime import UTC, datetime, timedelta

import pytest

from app.shared.flat_run_config import (
    FLAT_RUN_DEFAULT_MINUTES,
    FLAT_RUN_MAX_MINUTES,
    FLAT_RUN_MIN_MINUTES,
    FlatRunNotConfiguredError,
    FlatRunVersion,
    may_cancel,
    new_version_problem,
    threshold_problem,
    version_in_force,
)
from app.shared.operational_time import NaiveDatetimeError

NOW = datetime(2026, 12, 9, 6, 0, tzinfo=UTC)
BASE = FlatRunVersion(1, datetime(2000, 1, 1, tzinfo=UTC), FLAT_RUN_DEFAULT_MINUTES)


def test_the_approved_bounds_and_default():
    assert (FLAT_RUN_MIN_MINUTES, FLAT_RUN_DEFAULT_MINUTES, FLAT_RUN_MAX_MINUTES) == (
        60,
        1440,
        10080,
    )


@pytest.mark.parametrize("ok", [60, 61, 1440, 10080])
def test_values_inside_the_bounds_are_accepted(ok: int):
    assert threshold_problem(ok) is None


@pytest.mark.parametrize("bad", [59, 0, -60, 10081, 1440.0, "1440", None, True])
def test_values_outside_the_bounds_or_not_whole_minutes_are_refused(bad: object):
    assert threshold_problem(bad) is not None


def test_the_version_in_force_is_the_latest_that_has_started():
    later = FlatRunVersion(2, NOW + timedelta(days=1), 720)
    assert version_in_force([BASE, later], NOW) == BASE
    assert (
        version_in_force([BASE, later], NOW + timedelta(days=1)) == later
    )  # applies from its first instant
    assert (
        version_in_force([later, BASE], NOW + timedelta(days=2)) == later
    )  # order of the input does not matter
    with pytest.raises(FlatRunNotConfiguredError):
        version_in_force([later], NOW)
    with pytest.raises(NaiveDatetimeError):
        version_in_force([BASE], NOW.replace(tzinfo=None))


def test_a_new_version_must_be_valid_in_the_future_after_every_other_and_a_real_change():
    soon = NOW + timedelta(hours=1)
    assert new_version_problem([BASE], 720, soon, NOW) is None
    assert new_version_problem([BASE], 30, soon, NOW)[0] == "threshold_out_of_range"
    assert (
        new_version_problem([BASE], 720, NOW, NOW)[0] == "effective_in_past"
    )  # "now" is not the future
    assert new_version_problem([BASE], 1440, soon, NOW)[0] == "nothing_to_change"
    scheduled = FlatRunVersion(2, NOW + timedelta(days=3), 720)
    assert (
        new_version_problem([BASE, scheduled], 600, NOW + timedelta(days=2), NOW)[0]
        == "effective_conflict"
    )
    assert (
        new_version_problem([BASE, scheduled], 600, NOW + timedelta(days=3), NOW)[0]
        == "effective_conflict"
    )
    assert new_version_problem([BASE, scheduled], 600, NOW + timedelta(days=4), NOW) is None
    with pytest.raises(NaiveDatetimeError):
        new_version_problem([BASE], 720, soon.replace(tzinfo=None), NOW)


def test_only_a_future_non_baseline_version_can_be_cancelled():
    assert may_cancel(BASE, NOW, 1) is False
    assert may_cancel(FlatRunVersion(2, NOW + timedelta(seconds=1), 720), NOW, 1) is True
    assert may_cancel(FlatRunVersion(2, NOW, 720), NOW, 1) is False  # already in force
