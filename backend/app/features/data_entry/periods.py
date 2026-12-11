"""Pure rules for writing an hourly entry in operational time (Task 6). No database, no framework, no wall clock.

The service reads the authoritative clock ONCE per request and passes it in as `now`. This module decides, from the
schedule version that applies, whether the period may be written yet, whether the write is late, and what must be stored.

Approved policy (U-3, never reopened): a period is available once it has ended (now >= period_end); the grace deadline is
period_end + grace minutes; a write is late only when now is STRICTLY after the deadline; a late write is allowed but needs a
valid reason (U-14: 10 to 200 meaningful characters after trimming). The grace period is not a
cutoff. A missing schedule fails closed.

Task 10 (GATE-1): a schedule version may have any allowed profile. A client names a period by its operational date and either
`entry_hour` (only on the 00:00/60-minute grid, where the legacy label is unambiguous) or `period_start_at` (any grid).
U-5 at a profile switch: the next version takes over at the start of its first operational day; a period of the old grid that
would end after that instant is SUPERSEDED and cannot be written (there is no TRANSITION period).
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from typing import Protocol
from zoneinfo import ZoneInfo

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
    period_for_number,
    period_for_start,
    period_from_legacy,
    periods_in_day,
)

ON_TIME_WINDOW = "ENDED_ON_TIME_WINDOW"
ENDED_LATE = "ENDED_LATE"
NOT_ENDED = "NOT_ENDED"
SUPERSEDED = "SUPERSEDED"  # U-5: the next schedule version has taken over this period's time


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


class PeriodSuperseded(Invalid):
    """U-5: the PBS's next schedule version starts before this period would end."""

    code = "period_superseded"


class PeriodInvalid(Invalid):
    """The period named by the client does not exist on the PBS's grid (or the legacy hour cannot name it)."""

    code = "period_invalid"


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
        profile = ScheduleProfile(
            timezone=v.timezone,
            day_start=time(v.day_start_minute // 60, v.day_start_minute % 60),
            period_minutes=v.period_minutes,
            convention=PeriodConvention(v.period_convention),
            grace_minutes=v.grace_minutes,
            late_entry_policy=LateEntryPolicy(v.late_entry_policy),
        )
        return profile  # Task 10 stage 10c: entry writes support every GATE-1 profile
    except (UnsupportedProfileError, ValueError) as exc:
        raise OperationalScheduleUnsupported(
            f"The operational schedule of this PBS is not supported yet: {exc}"
        ) from exc


# ---- the write decision -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class WritePlan:
    period: OperationalPeriod
    is_late: bool
    late_reason: str | None  # trimmed; only ever set for a late write
    evaluated_at: datetime
    grace_deadline_at: datetime


def profile_with_grace(
    profile: ScheduleProfile, grace: Sequence[GraceVersion], period_end_at: datetime
) -> ScheduleProfile:
    """U-10: the grace is the ONE global, versioned setting, taken from the version in force at the period's END. The grace stored
    on the schedule version is not consulted (no schedule-specific override)."""
    return replace(profile, grace_minutes=grace_in_force(grace, period_end_at).grace_minutes)


def resolve_period(
    operational_date: date,
    entry_hour: int | None,
    period_start_at: datetime | None,
    profile: ScheduleProfile,
) -> OperationalPeriod:
    """The period the client named: exactly one of entry_hour (00:00/60-minute grid only) or period_start_at (any grid)."""
    try:
        if period_start_at is not None:
            return period_for_start(operational_date, period_start_at, profile)
        if entry_hour is None:
            raise PeriodInvalid("Name the period by entry_hour or period_start_at")
        if not profile.is_standard:
            raise PeriodInvalid(
                f"This PBS's schedule uses {profile.period_minutes}-minute periods from "
                f"{profile.day_start.strftime('%H:%M')}; name the period by period_start_at"
            )
        return period_from_legacy(operational_date, entry_hour, profile)
    except IrregularOperationalDayError as exc:
        raise Invalid(
            f"{operational_date.isoformat()} is not a regular 24-hour operational day and is not supported"
        ) from exc
    except (InvalidPeriodError, UnsupportedProfileError) as exc:
        raise PeriodInvalid(str(exc)) from exc


class StoredPeriodLike(Protocol):
    operational_date: date
    period_number: int
    period_start_at: datetime
    period_end_at: datetime


def stored_period(entry: StoredPeriodLike, profile: ScheduleProfile) -> OperationalPeriod:
    """An existing entry's period exactly as stored (its identity never changes); the profile supplies the zone and label."""
    zone = ZoneInfo(profile.timezone)
    return OperationalPeriod(
        timezone=profile.timezone,
        operational_date=entry.operational_date,
        period_number=entry.period_number,
        start_at=entry.period_start_at.astimezone(zone),
        end_at=entry.period_end_at.astimezone(zone),
        convention=profile.convention,
    )


def first_period_start(operational_date: date, profile: ScheduleProfile) -> datetime:
    """The instant operational date `operational_date` starts under `profile` (where a version taking over begins, U-5)."""
    return period_for_number(operational_date, 1, profile).start_at


def check_not_superseded(period: OperationalPeriod, takeover_at: datetime | None) -> None:
    """U-5: refuse a period that would end after the next schedule version has taken over (None = no next version)."""
    if takeover_at is not None and period.end_at > takeover_at:
        raise PeriodSuperseded(
            f"The period {period.label} of {period.operational_date.isoformat()} is replaced by the next "
            f"operational schedule, which starts at {takeover_at.isoformat(timespec='minutes')}"
        )


def plan_write(
    period: OperationalPeriod,
    profile: ScheduleProfile,
    now: datetime,
    reason: str | None,
    grace: Sequence[GraceVersion],
) -> WritePlan:
    """Decide one value-writing operation on `period`. Raises a coded 422 when the write must be refused.

    `reason` is only consulted when the write is late; a reason sent with an on-time write is neither required nor stored.
    `grace` is the full list of global grace versions (required: forgetting it must not silently fall back to a default).
    """
    entry_date = period.operational_date
    profile = profile_with_grace(profile, grace, period.end_at)
    result = evaluate_entry(period, now, reason, profile=profile)
    deadline = grace_deadline_at(period, profile)
    if result.outcome is EntryOutcome.NOT_AVAILABLE:
        raise EntryNotAvailable(
            f"The period {period.label} on {entry_date.isoformat()} has not ended yet; "
            f"entry opens at {period.end_at.isoformat(timespec='minutes')}"
        )
    if result.outcome is EntryOutcome.REJECTED_REASON_REQUIRED:
        raise LateReasonRequired(
            f"This entry is late (the entry window closed at {deadline.isoformat(timespec='minutes')}); "
            "a reason is required"
        )
    if result.outcome is EntryOutcome.REJECTED_REASON_INVALID:
        if result.reason_check is ReasonCheck.TOO_SHORT:
            raise LateReasonInvalid(
                f"late_reason must have at least {LATE_REASON_MIN_LENGTH} meaningful characters "
                "(whitespace around the text does not count)"
            )
        raise LateReasonInvalid(
            f"late_reason must have at most {LATE_REASON_MAX_LENGTH} meaningful characters"
        )
    late = result.timing is EntryTiming.LATE
    return WritePlan(
        period=period,
        is_late=late,
        late_reason=reason.strip() if late and reason else None,
        evaluated_at=now,
        grace_deadline_at=deadline,
    )


# ---- what the entry screen needs ----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class PeriodState:
    period_number: int
    label: str
    start_at: datetime
    end_at: datetime
    deadline_at: datetime
    state: str


def describe_day(
    profile: ScheduleProfile,
    operational_date: date,
    now: datetime,
    grace: Sequence[GraceVersion],
    takeover_at: datetime | None = None,
) -> list[PeriodState]:
    """All periods of an operational date with their state at `now`. The server decides; a client only displays this.
    `takeover_at`: when the PBS's next schedule version starts (U-5); periods ending after it are SUPERSEDED."""
    out: list[PeriodState] = []
    for p in periods_in_day(operational_date, profile):
        profile_p = profile_with_grace(
            profile, grace, p.end_at
        )  # the grace of THIS period (a change may start mid-day)
        timing = evaluate_entry(p, now, None, profile=profile_p).timing
        state = (
            SUPERSEDED
            if takeover_at is not None and p.end_at > takeover_at
            else NOT_ENDED
            if timing is EntryTiming.NOT_AVAILABLE
            else ENDED_LATE
            if timing is EntryTiming.LATE
            else ON_TIME_WINDOW
        )
        out.append(
            PeriodState(
                period_number=p.period_number,
                label=p.label,
                start_at=p.start_at,
                end_at=p.end_at,
                deadline_at=grace_deadline_at(p, profile_p),
                state=state,
            )
        )
    return out
