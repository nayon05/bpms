from datetime import UTC, datetime, timedelta

import pytest

from app.core.account_lockout import (
    LockoutPolicy,
    LockState,
    after_failure,
    after_success,
    is_locked,
    lock_duration_seconds,
    remaining_seconds,
)

P = LockoutPolicy(threshold=5, base_seconds=60, max_seconds=900, reset_after_seconds=3600)
T0 = datetime(2026, 11, 7, 12, 0, tzinfo=UTC)


def fail_n(n: int, start: LockState = LockState(), at: datetime = T0, step: int = 1) -> LockState:  # noqa: B008
    s = start
    for i in range(n):
        s = after_failure(s, at + timedelta(seconds=i * step), P)
    return s


def test_below_the_threshold_nothing_locks():
    s = fail_n(4)
    assert (
        s.failures == 4 and s.locked_until is None and not is_locked(s, T0 + timedelta(seconds=10))
    )


def test_the_threshold_failure_locks_for_the_base_time():
    s = fail_n(5)
    assert s.failures == 5 and is_locked(s, T0 + timedelta(seconds=5))
    assert s.locked_until == T0 + timedelta(seconds=4) + timedelta(seconds=60)


def test_backoff_doubles_up_to_the_cap():
    assert [lock_duration_seconds(n, P) for n in range(1, 12)] == [
        0,
        0,
        0,
        0,
        60,
        120,
        240,
        480,
        900,
        900,
        900,
    ]


def test_the_lock_ends_and_the_next_failure_locks_for_twice_as_long():
    s = fail_n(5)
    later = s.locked_until + timedelta(seconds=1)
    assert not is_locked(s, later)
    s2 = after_failure(s, later, P)
    assert s2.failures == 6 and s2.locked_until == later + timedelta(seconds=120)


def test_failures_are_forgotten_after_the_reset_window():
    s = fail_n(4)
    s2 = after_failure(s, s.last_failure_at + timedelta(seconds=3601), P)
    assert s2.failures == 1 and s2.locked_until is None
    s3 = after_failure(
        s, s.last_failure_at + timedelta(seconds=3600), P
    )  # exactly on the boundary still counts
    assert s3.failures == 5 and s3.locked_until is not None


def test_a_failure_while_locked_is_refused_so_the_lock_cannot_be_extended_forever():
    s = fail_n(5)
    with pytest.raises(ValueError, match="locked"):
        after_failure(s, T0 + timedelta(seconds=10), P)


def test_success_clears_everything():
    assert after_success() == LockState()


def test_remaining_seconds_counts_down_and_is_zero_when_not_locked():
    s = fail_n(5)
    assert remaining_seconds(s, s.locked_until - timedelta(seconds=30)) == 30
    assert remaining_seconds(s, s.locked_until) == 0
    assert remaining_seconds(LockState(), T0) == 0


def test_the_exponent_cannot_overflow_and_the_cap_holds_for_huge_counts():
    assert lock_duration_seconds(10**9, P) == 900


def test_a_naive_clock_is_refused():
    with pytest.raises(ValueError, match="timezone-aware"):
        after_failure(LockState(), datetime(2026, 11, 7, 12, 0), P)


def test_policy_validation():
    assert P.problems() == []
    assert any("threshold" in p for p in LockoutPolicy(threshold=1).problems())
    assert any("base_seconds" in p for p in LockoutPolicy(base_seconds=0).problems())
    assert any(
        "max_seconds" in p for p in LockoutPolicy(base_seconds=100, max_seconds=50).problems()
    )
    assert any(
        "reset_after" in p
        for p in LockoutPolicy(max_seconds=900, reset_after_seconds=899).problems()
    )
