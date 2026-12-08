"""Pure rules for writing an hourly entry in operational time (Task 6). No database, no framework, no wall clock.

The service reads the authoritative clock ONCE per request and passes it in as `now`. This module decides, from the
schedule version that applies, whether the period may be written yet, whether the write is late, and what must be stored.

Approved policy (U-3, never reopened): a period is available once it has ended (now >= period_end); the grace deadline is
period_end + grace minutes; a write is late only when now is STRICTLY after the deadline; a late write is allowed but needs a
valid reason (U-14: 10 to 200 meaningful characters after trimming). The grace period is not a
cutoff. A missing schedule fails closed. Only the initial profile exists (Asia/Dhaka, 00:00, 60 minutes, HOUR_BEGINNING),
so the legacy key (entry_date, entry_hour) maps one-to-one onto the period.
"""
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from typing import Protocol

from app.core.exceptions import Conflict, Invalid, NotFound
from app.shared.grace import GraceVersion, grace_in_force
from app.shared.operational_time import (
    LATE_REASON_MAX_LENGTH,
    LATE_REASON_MIN_LENGTH,
    EntryOutcome,
    EntryTiming,
    InvalidPeriodError,
    IrregularOperationalDayError,
    LateEntryPolicy,
    OperationalPeriod,
    PeriodConvention,
    ReasonCheck,
    ScheduleProfile,
    UnsupportedProfileError,
    evaluate_entry,
    grace_deadline_at,
    period_from_legacy,
    periods_in_day,
)

ON_TIME_WINDOW = "ENDED_ON_TIME_WINDOW"
ENDED_LATE = "ENDED_LATE"
NOT_ENDED = "NOT_ENDED"


# ---- coded errors (lowercase snake_case, like the rest of the error envelope) -------------------------------------------
class EntryNotAvailable(Invalid):
    code = "entry_not_available"


class LateReasonRequired(Invalid):
    code = "late_reason_required"


class LateReasonInvalid(Invalid):
    """A late reason was supplied but is outside the 10 to 200 meaningful-character limits (U-14)."""

    code = "late_reason_invalid"


class OperationalScheduleMissing(Conflict):
    """Fail closed: a write needs a schedule for the PBS on the operational date."""

    code = "operational_schedule_missing"


class OperationalScheduleNotFound(NotFound):
    """The read endpoint's form of the same condition (404 instead of 409)."""

    code = "operational_schedule_missing"


class OperationalScheduleUnsupported(Conflict):
    code = "operational_schedule_unsupported"


# ---- schedule version -> engine profile -------------------------------------------------------------------------------------
class VersionLike(Protocol):
    timezone: str
    day_start_minute: int
    period_minutes: int
    period_convention: str
    grace_minutes: int
    late_entry_policy: str


def profile_from_version(v: VersionLike) -> ScheduleProfile:
    """The engine decides what is supported; a stored version it does not support is a configuration fault (409)."""
    try:
        return ScheduleProfile(timezone=v.timezone, day_start=time(v.day_start_minute // 60, v.day_start_minute % 60),
                               period_minutes=v.period_minutes, convention=PeriodConvention(v.period_convention),
                               grace_minutes=v.grace_minutes, late_entry_policy=LateEntryPolicy(v.late_entry_policy))
    except (UnsupportedProfileError, ValueError) as exc:
        raise OperationalScheduleUnsupported(f"The operational schedule of this PBS is not supported yet: {exc}") from exc


# ---- the write decision -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class WritePlan:
    period: OperationalPeriod
    is_late: bool
    late_reason: str | None  # trimmed; only ever set for a late write
    evaluated_at: datetime
    grace_deadline_at: datetime


def profile_with_grace(profile: ScheduleProfile, grace: Sequence[GraceVersion], period_end_at: datetime) -> ScheduleProfile:
    """U-10: the grace is the ONE global, versioned setting, taken from the version in force at the period's END. The grace stored
    on the schedule version is not consulted (no schedule-specific override)."""
    return replace(profile, grace_minutes=grace_in_force(grace, period_end_at).grace_minutes)


def plan_write(entry_date: date, entry_hour: int, profile: ScheduleProfile, now: datetime, reason: str | None,
               grace: Sequence[GraceVersion]) -> WritePlan:
    """Decide one value-writing operation. Raises a coded 422 when the write must be refused.

    `reason` is only consulted when the write is late; a reason sent with an on-time write is neither required nor stored.
    `grace` is the full list of global grace versions (required: forgetting it must not silently fall back to a default).
    """
    try:
        period = period_from_legacy(entry_date, entry_hour, profile)
    except IrregularOperationalDayError as exc:
        raise Invalid(f"{entry_date.isoformat()} is not a regular 24-hour operational day and is not supported yet") from exc
    except InvalidPeriodError as exc:
        raise Invalid(str(exc)) from exc
    profile = profile_with_grace(profile, grace, period.end_at)
    result = evaluate_entry(period, now, reason, profile=profile)
    deadline = grace_deadline_at(period, profile)
    if result.outcome is EntryOutcome.NOT_AVAILABLE:
        raise EntryNotAvailable(f"The period {period.label} on {entry_date.isoformat()} has not ended yet; "
                                f"entry opens at {period.end_at.isoformat(timespec='minutes')}")
    if result.outcome is EntryOutcome.REJECTED_REASON_REQUIRED:
        raise LateReasonRequired(f"This entry is late (the entry window closed at {deadline.isoformat(timespec='minutes')}); "
                                 "a reason is required")
    if result.outcome is EntryOutcome.REJECTED_REASON_INVALID:
        if result.reason_check is ReasonCheck.TOO_SHORT:
            raise LateReasonInvalid(f"late_reason must have at least {LATE_REASON_MIN_LENGTH} meaningful characters "
                                    "(whitespace around the text does not count)")
        raise LateReasonInvalid(f"late_reason must have at most {LATE_REASON_MAX_LENGTH} meaningful characters")
    late = result.timing is EntryTiming.LATE
    return WritePlan(period=period, is_late=late, late_reason=reason.strip() if late and reason else None,
                     evaluated_at=now, grace_deadline_at=deadline)


# ---- what the entry screen needs ----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PeriodState:
    period_number: int
    label: str
    start_at: datetime
    end_at: datetime
    deadline_at: datetime
    state: str


def describe_day(profile: ScheduleProfile, operational_date: date, now: datetime, grace: Sequence[GraceVersion]) -> list[PeriodState]:
    """All periods of an operational date with their state at `now`. The server decides; a client only displays this."""
    out: list[PeriodState] = []
    for p in periods_in_day(operational_date, profile):
        profile_p = profile_with_grace(profile, grace, p.end_at)     # the grace of THIS period (a change may start mid-day)
        timing = evaluate_entry(p, now, None, profile=profile_p).timing
        state = NOT_ENDED if timing is EntryTiming.NOT_AVAILABLE else ENDED_LATE if timing is EntryTiming.LATE else ON_TIME_WINDOW
        out.append(PeriodState(period_number=p.period_number, label=p.label, start_at=p.start_at, end_at=p.end_at,
                               deadline_at=grace_deadline_at(p, profile_p), state=state))
    return out
