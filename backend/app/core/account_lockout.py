"""Per-account lockout with exponential backoff (PURE: no database, no settings object, no clock of its own).

Why this exists next to the address throttle in `login_throttle.py`: that one is per address and in memory, so an
attacker with many addresses, or a restart, gets a fresh budget. These counters live on the account row.

Behaviour
* A failure counts only while the account is NOT locked (hammering a locked account must not extend the lock
  forever) and only if the previous failure is not older than `reset_after_seconds` (stale failures are forgotten).
* From the `threshold`-th consecutive failure the account locks for base * 2**(failures - threshold) seconds,
  capped at `max_seconds`. When the lock ends the next failure locks again for twice as long (backoff).
* A correct sign-in clears everything.
* While locked even the CORRECT password is refused, with the same message as any other failure, so a lock
  cannot be used to learn which emails exist.

Known trade-off (documented in docs/security.md): anyone who knows an email can keep that account locked for at
most `max_seconds` at a time by failing on purpose. That is bounded, audited, visible to administrators and
cleared by an administrator's unlock/reset; the alternative (no lockout) leaves guessing unbounded.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

MAX_EXPONENT = 20  # keeps 2**n small; max_seconds is the real cap


@dataclass(frozen=True)
class LockoutPolicy:
    threshold: int = 5
    base_seconds: int = 60
    max_seconds: int = 900
    reset_after_seconds: int = 3600

    def problems(self) -> list[str]:
        out: list[str] = []
        if self.threshold < 2:
            out.append("threshold must be at least 2 (one typo must never lock an account)")
        if self.base_seconds < 1:
            out.append("base_seconds must be at least 1")
        if self.max_seconds < self.base_seconds:
            out.append("max_seconds must not be shorter than base_seconds")
        if self.reset_after_seconds < self.max_seconds:
            out.append(
                "reset_after_seconds must not be shorter than max_seconds (or the backoff could never escalate)"
            )
        return out


@dataclass(frozen=True)
class LockState:
    failures: int = 0
    last_failure_at: datetime | None = None
    locked_until: datetime | None = None


def is_locked(state: LockState, now: datetime) -> bool:
    return state.locked_until is not None and now < state.locked_until


def remaining_seconds(state: LockState, now: datetime) -> int:
    if not is_locked(state, now):
        return 0
    assert state.locked_until is not None
    return max(1, int((state.locked_until - now).total_seconds()))


def lock_duration_seconds(failures: int, policy: LockoutPolicy) -> int:
    """0 below the threshold; otherwise base * 2**(failures - threshold), capped."""
    if failures < policy.threshold:
        return 0
    return min(
        policy.max_seconds,
        policy.base_seconds * (1 << min(failures - policy.threshold, MAX_EXPONENT)),
    )


def after_failure(state: LockState, now: datetime, policy: LockoutPolicy) -> LockState:
    """The new state after a wrong password. The caller must not call this while the account is locked."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if is_locked(state, now):
        raise ValueError("a failure must not be registered while the account is locked")
    failures = state.failures
    if (
        state.last_failure_at is not None
        and (now - state.last_failure_at).total_seconds() > policy.reset_after_seconds
    ):
        failures = 0  # old failures are forgotten
    failures += 1
    seconds = lock_duration_seconds(failures, policy)
    return LockState(failures, now, now + timedelta(seconds=seconds) if seconds else None)


def after_success() -> LockState:
    return LockState()
