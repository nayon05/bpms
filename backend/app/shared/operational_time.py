"""Operational-time domain engine (PURE: standard library only).

Profiles (GATE-1, docs/decisions.md): timezone Asia/Dhaka; the operational day starts at any minute that is a multiple of the
period length; periods of 15, 30 or 60 minutes (ALLOWED_PERIOD_MINUTES; each period lies inside one clock hour, which GATE-2's
hourly averaging needs); convention BEGINNING or ENDING; grace 5 to 60 minutes; late entries allowed with a reason. The approved
initial profile (00:00, 60 minutes, BEGINNING) is STANDARD_PROFILE; `is_standard` tells whether the legacy (entry_date,
entry_hour) key can describe a profile's periods.

The convention changes only a period's LABEL (BEGINNING: its start, ENDING: its end, '24:00' for an end at midnight). A period is
always the half-open interval [start_at, end_at) and is identified by its start instant (`period_start_at`).

Operational date D covers [D at day_start, D+1 at day_start) local time.

Rules (U-3, approved and resolved):

    entry_available_at = period_end_at
    grace_deadline_at  = period_end_at + grace minutes
    available          = now >= period_end_at          (the period end itself is available)
    is_late            = now >  grace_deadline_at      (STRICTLY greater: the deadline itself is on time)
    reason_required    = is_late

Purity contract: no database, HTTP, framework, environment, machine-timezone or wall-clock access. Every time input is an explicit
timezone-aware datetime (naive values are rejected, never interpreted); `now` is always a parameter. Other timezones and
operational days that are not exactly 24 hours long are rejected explicitly. Every GATE-1 profile is supported by every
consumer since Task 10 stage 10f.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from enum import StrEnum
from zoneinfo import ZoneInfo

OPERATIONAL_TIMEZONE = "Asia/Dhaka"
PERIOD_MINUTES = 60
GRACE_MINUTES = 15  # the approved DEFAULT (U-10); the value in force comes from the versioned global setting (shared/grace.py)
GRACE_MIN_MINUTES = 5  # U-10: inclusive bounds of the globally configurable grace period
GRACE_MAX_MINUTES = 60
PERIODS_PER_DAY = (
    24  # of the STANDARD profile; a profile's own count is ScheduleProfile.periods_per_day
)
ALLOWED_PERIOD_MINUTES = (
    15,
    30,
    60,
)  # GATE-1/GATE-2: divisors of 60, so every period lies inside one clock hour
# U-14 (approved, amended 2026-12-03): a late-entry reason has 10 to 200 *meaningful* characters, i.e. measured after trimming
# surrounding whitespace. This applies to NEW input only; reasons stored earlier (up to the old 500 limit) are never touched.
LATE_REASON_MIN_LENGTH = 10
LATE_REASON_MAX_LENGTH = 200

_DAY = timedelta(hours=24)
_DAY_MINUTES = 24 * 60


# ---- errors (domain errors; deliberately NOT tied to HTTP status codes) -----------------------------
class OperationalTimeError(ValueError):
    """Base class: the input cannot be interpreted; a service maps it to its own error."""


class NaiveDatetimeError(OperationalTimeError):
    """A datetime without a UTC offset was supplied; its timezone would have to be guessed."""


class UnsupportedProfileError(OperationalTimeError):
    """The requested schedule profile is not allowed (GATE-1 values only)."""


class InvalidPeriodError(OperationalTimeError):
    """An operational date / period number / legacy key does not denote a period."""


class IrregularOperationalDayError(OperationalTimeError):
    """The operational day is not exactly 24 hours long (UTC-offset change); unsupported."""


# ---- profile --------------------------------------------------------------------------------------
class PeriodConvention(StrEnum):
    BEGINNING = "BEGINNING"  # a period is labelled by its start
    ENDING = "ENDING"  # a period is labelled by its end (GATE-1); its identity is still its start


class LateEntryPolicy(StrEnum):
    ALLOW_REASON = "ALLOW_REASON"  # late entries are accepted, but only with a reason


@dataclass(frozen=True)
class ScheduleProfile:
    """The values of an operational schedule version (GATE-1)."""

    timezone: str = OPERATIONAL_TIMEZONE
    day_start: time = time(0, 0)
    period_minutes: int = PERIOD_MINUTES
    convention: PeriodConvention = PeriodConvention.BEGINNING
    grace_minutes: int = GRACE_MINUTES
    late_entry_policy: LateEntryPolicy = LateEntryPolicy.ALLOW_REASON

    def __post_init__(self) -> None:
        problems = []
        if self.timezone != OPERATIONAL_TIMEZONE:
            problems.append(f"timezone must be {OPERATIONAL_TIMEZONE}")
        if (
            not isinstance(self.day_start, time)
            or self.day_start.tzinfo is not None
            or self.day_start.second
            or self.day_start.microsecond
        ):
            problems.append("operational day start must be a whole minute of the day")
        if (
            isinstance(self.period_minutes, bool)
            or self.period_minutes not in ALLOWED_PERIOD_MINUTES
        ):
            problems.append(
                "period duration must be one of "
                + ", ".join(str(m) for m in ALLOWED_PERIOD_MINUTES)
                + " minutes"
            )
        elif isinstance(self.day_start, time) and self.day_start_minute % self.period_minutes:
            problems.append(
                f"operational day start must be a multiple of the period length ({self.period_minutes} minutes)"
            )
        try:
            convention_ok = PeriodConvention(self.convention) is not None
        except ValueError:
            convention_ok = False
        if not convention_ok:
            problems.append("convention must be BEGINNING or ENDING")
        if (
            isinstance(self.grace_minutes, bool)
            or not isinstance(self.grace_minutes, int)
            or not GRACE_MIN_MINUTES <= self.grace_minutes <= GRACE_MAX_MINUTES
        ):
            problems.append(f"grace must be {GRACE_MIN_MINUTES} to {GRACE_MAX_MINUTES} minutes")
        if self.late_entry_policy is not LateEntryPolicy.ALLOW_REASON:
            problems.append("late-entry policy must be ALLOW_REASON")
        if problems:
            raise UnsupportedProfileError("Unsupported operational profile: " + "; ".join(problems))
        object.__setattr__(self, "convention", PeriodConvention(self.convention))

    @property
    def day_start_minute(self) -> int:
        return self.day_start.hour * 60 + self.day_start.minute

    @property
    def periods_per_day(self) -> int:
        return _DAY_MINUTES // self.period_minutes

    @property
    def period(self) -> timedelta:
        return timedelta(minutes=self.period_minutes)

    @property
    def is_standard(self) -> bool:
        """True when periods are the legacy grid (00:00 start, 60 minutes): (entry_date, entry_hour) can name them. The convention
        only changes labels, so an ENDING profile on that grid is still standard for storage."""
        return self.day_start_minute == 0 and self.period_minutes == PERIOD_MINUTES


STANDARD_PROFILE = ScheduleProfile()


# ---- period -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class OperationalPeriod:
    """One operational period [start_at, end_at). Datetimes are aware and expressed in the profile timezone."""

    timezone: str
    operational_date: date
    period_number: int  # 1-based within the operational day
    start_at: datetime  # inclusive; the identity (`period_start_at`) under every convention
    end_at: datetime  # exclusive
    convention: PeriodConvention = PeriodConvention.BEGINNING

    @property
    def identity(self) -> datetime:
        """Canonical identity of the period: its start instant."""
        return self.start_at

    @property
    def label(self) -> str:
        """Display label: BEGINNING '10:00' for [10:00, 11:00); ENDING '11:00' for the same period, '24:00' for an end at
        midnight."""
        if self.convention is PeriodConvention.ENDING:
            end = self.end_at
            midnight = end.hour == 0 and end.minute == 0
            return "24:00" if midnight else f"{end.hour:02d}:{end.minute:02d}"
        return f"{self.start_at.hour:02d}:{self.start_at.minute:02d}"

    @property
    def is_legacy_hour(self) -> bool:
        """True when the period is one clock hour starting at the top of an hour of its own operational date at 00:00 day
        start, i.e. (entry_date, entry_hour) can name it."""
        return (
            (self.end_at - self.start_at) == timedelta(hours=1)
            and self.start_at.minute == 0
            and self.start_at.date() == self.operational_date
            and self.period_number == self.start_at.hour + 1
        )

    @property
    def entry_date(self) -> date:
        """Legacy compatibility (standard grid only): entry_date = operational_date."""
        self._require_legacy()
        return self.operational_date

    @property
    def entry_hour(self) -> int:
        """Legacy compatibility (standard grid only): entry_hour = period_number - 1."""
        self._require_legacy()
        return self.period_number - 1

    def _require_legacy(self) -> None:
        if not self.is_legacy_hour:
            raise InvalidPeriodError(
                "this period has no legacy (entry_date, entry_hour) key: its profile is not the 00:00/60-minute grid"
            )


def _zone(profile: ScheduleProfile) -> ZoneInfo:
    return ZoneInfo(profile.timezone)


def _require_aware(value: datetime, name: str) -> None:
    if not isinstance(value, datetime):
        raise OperationalTimeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveDatetimeError(f"{name} must be timezone-aware; a naive datetime is ambiguous")


def _midnight_utc(day: date, zone: tzinfo) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=zone).astimezone(UTC)


def _day_anchor(day: date, zone: tzinfo, day_start_minute: int = 0) -> datetime:
    """UTC instant at which operational date `day` starts (local midnight + day start); the day must be exactly 24 hours long."""
    start = _midnight_utc(day, zone)
    if _midnight_utc(day + timedelta(days=1), zone) - start != _DAY:
        raise IrregularOperationalDayError(
            f"Operational day {day.isoformat()} is not exactly 24 hours long (UTC offset changes); not supported"
        )
    return start + timedelta(minutes=day_start_minute)


def require_aware(value: datetime, name: str) -> None:
    """Public form of the aware-datetime check (shared with the TOU engine): naive values are rejected."""
    _require_aware(value, name)


def operational_day_start_utc(
    day: date, day_start_minute: int, timezone_name: str = OPERATIONAL_TIMEZONE
) -> datetime:
    """UTC instant at which operational date `day` starts when its schedule's day starts `day_start_minute` after local midnight
    (Task 10). The day must be exactly 24 hours long; the minute must lie within the day."""
    if not 0 <= day_start_minute < 1440:
        raise UnsupportedProfileError(f"day_start_minute must be 0-1439, got {day_start_minute}")
    return _day_anchor(day, ZoneInfo(timezone_name), day_start_minute)


def local_day_start_utc(day: date, timezone_name: str = OPERATIONAL_TIMEZONE) -> datetime:
    """UTC instant at which local calendar date `day` starts (00:00 local); the day must be exactly 24 hours long."""
    return _day_anchor(day, ZoneInfo(timezone_name))


def _build(
    day: date, number: int, anchor_utc: datetime, zone: ZoneInfo, profile: ScheduleProfile
) -> OperationalPeriod:
    start_utc = anchor_utc + (number - 1) * profile.period
    return OperationalPeriod(
        timezone=profile.timezone,
        operational_date=day,
        period_number=number,
        start_at=start_utc.astimezone(zone),
        end_at=(start_utc + profile.period).astimezone(zone),
        convention=profile.convention,
    )


def operational_date_of(instant: datetime, profile: ScheduleProfile = STANDARD_PROFILE) -> date:
    """The operational date whose day contains `instant` (a day starting at 06:00 owns 00:00-05:59 of the NEXT calendar day)."""
    _require_aware(instant, "instant")
    local = instant.astimezone(_zone(profile))
    return (local - timedelta(minutes=profile.day_start_minute)).date()


def period_for_instant(
    instant: datetime, profile: ScheduleProfile = STANDARD_PROFILE
) -> OperationalPeriod:
    """The period containing `instant` (start inclusive, end exclusive). Works for any aware timezone."""
    zone = _zone(profile)
    day = operational_date_of(instant, profile)
    anchor = _day_anchor(day, zone, profile.day_start_minute)
    number = (instant.astimezone(UTC) - anchor) // profile.period + 1
    return _build(day, number, anchor, zone, profile)


def period_for_number(
    operational_date: date, period_number: int, profile: ScheduleProfile = STANDARD_PROFILE
) -> OperationalPeriod:
    """The period with this 1-based number on this operational date."""
    if isinstance(operational_date, datetime) or not isinstance(operational_date, date):
        raise InvalidPeriodError("operational_date must be a date")
    if isinstance(period_number, bool) or not isinstance(period_number, int):
        raise InvalidPeriodError("period_number must be an integer")
    if not 1 <= period_number <= profile.periods_per_day:
        raise InvalidPeriodError(
            f"period_number must be between 1 and {profile.periods_per_day}, got {period_number}"
        )
    zone = _zone(profile)
    return _build(
        operational_date,
        period_number,
        _day_anchor(operational_date, zone, profile.day_start_minute),
        zone,
        profile,
    )


def period_for_start(
    operational_date: date, start_at: datetime, profile: ScheduleProfile = STANDARD_PROFILE
) -> OperationalPeriod:
    """The period of `operational_date` that starts exactly at `start_at`; anything else (not on the grid, another day) is
    refused, so a client can name a period by its start instant."""
    period = period_for_instant(start_at, profile)
    if period.operational_date != operational_date or period.start_at != start_at:
        raise InvalidPeriodError(
            f"{start_at.isoformat()} is not the start of a period of operational date "
            f"{operational_date.isoformat()}"
        )
    return period


def period_from_legacy(
    entry_date: date, entry_hour: int, profile: ScheduleProfile = STANDARD_PROFILE
) -> OperationalPeriod:
    """Legacy (entry_date, entry_hour 0-23) -> period. Only for the 00:00/60-minute grid (U-1: hour-beginning)."""
    if not profile.is_standard:
        raise UnsupportedProfileError(
            "(entry_date, entry_hour) names periods only on the 00:00/60-minute grid"
        )
    if isinstance(entry_hour, bool) or not isinstance(entry_hour, int) or not 0 <= entry_hour <= 23:
        raise InvalidPeriodError(
            f"entry_hour must be an integer between 0 and 23, got {entry_hour!r}"
        )
    return period_for_number(entry_date, entry_hour + 1, profile)


def periods_in_day(
    operational_date: date, profile: ScheduleProfile = STANDARD_PROFILE
) -> tuple[OperationalPeriod, ...]:
    """All periods of an operational date, in order (24 for the standard profile)."""
    return tuple(
        period_for_number(operational_date, n, profile)
        for n in range(1, profile.periods_per_day + 1)
    )


# ---- entry eligibility ------------------------------------------------------------------------------
def entry_available_at(period: OperationalPeriod) -> datetime:
    """Entry opens when the period ends."""
    return period.end_at


def grace_deadline_at(
    period: OperationalPeriod, profile: ScheduleProfile = STANDARD_PROFILE
) -> datetime:
    return period.end_at + timedelta(minutes=profile.grace_minutes)


class EntryTiming(StrEnum):
    NOT_AVAILABLE = "NOT_AVAILABLE"  # now < period_end_at
    ON_TIME = "ON_TIME"  # period_end_at <= now <= grace_deadline_at
    LATE = "LATE"  # now > grace_deadline_at (still allowed, with a reason)


class ReasonCheck(StrEnum):
    NOT_REQUIRED = "NOT_REQUIRED"  # not required and none (or only blank text) supplied
    VALID = "VALID"  # a reason within the length limits was supplied (or one was supplied but is not needed)
    MISSING = "MISSING"  # required, none supplied
    BLANK = "BLANK"  # required, empty or whitespace-only
    TOO_SHORT = "TOO_SHORT"  # required, non-blank, but fewer than LATE_REASON_MIN_LENGTH meaningful characters
    TOO_LONG = "TOO_LONG"  # more than LATE_REASON_MAX_LENGTH meaningful characters (applies whether or not a reason is required)


class EntryOutcome(StrEnum):
    NOT_AVAILABLE = "NOT_AVAILABLE"
    ACCEPTED = "ACCEPTED"  # on time, or late with a valid reason
    REJECTED_REASON_REQUIRED = "REJECTED_REASON_REQUIRED"  # late and the reason is missing or blank
    REJECTED_REASON_INVALID = (
        "REJECTED_REASON_INVALID"  # the reason is too short (when required) or too long
    )


ReasonValidator = Callable[[str | None, bool], ReasonCheck]


def validate_reason(reason: str | None, required: bool) -> ReasonCheck:
    """U-14: 10 to 200 meaningful characters (after trimming); whitespace-only is not a reason.

    * More than 200 meaningful characters is refused whether or not a reason is required (as before for the old limit).
    * Fewer than 10 meaningful characters is refused only when a reason is required (a late write).
    * An optional reason that is empty/blank counts as not supplied; an optional short reason is simply not used.
    """
    if reason is None:
        return ReasonCheck.MISSING if required else ReasonCheck.NOT_REQUIRED
    meaningful = len(reason.strip())
    if meaningful > LATE_REASON_MAX_LENGTH:
        return ReasonCheck.TOO_LONG
    if meaningful == 0:
        return ReasonCheck.BLANK if required else ReasonCheck.NOT_REQUIRED
    if required and meaningful < LATE_REASON_MIN_LENGTH:
        return ReasonCheck.TOO_SHORT
    return ReasonCheck.VALID


@dataclass(frozen=True)
class EntryEligibility:
    evaluated_at: datetime
    period_end_at: datetime
    entry_available_at: datetime
    grace_deadline_at: datetime
    timing: EntryTiming
    reason_required: bool
    reason_check: ReasonCheck
    outcome: EntryOutcome

    @property
    def is_available(self) -> bool:
        return self.timing is not EntryTiming.NOT_AVAILABLE

    @property
    def is_late(self) -> bool:
        return self.timing is EntryTiming.LATE

    @property
    def accepted(self) -> bool:
        return self.outcome is EntryOutcome.ACCEPTED


def evaluate_entry(
    period: OperationalPeriod,
    now: datetime,
    reason: str | None = None,
    *,
    profile: ScheduleProfile = STANDARD_PROFILE,
    reason_validator: ReasonValidator = validate_reason,
) -> EntryEligibility:
    """Can an entry for `period` be made at `now`, and is a reason needed? `now` is always supplied by the caller."""
    _require_aware(now, "now")
    available_at = entry_available_at(period)
    deadline = grace_deadline_at(period, profile)
    if now < available_at:
        timing = EntryTiming.NOT_AVAILABLE
    elif now > deadline:  # strictly greater: exactly at the deadline is still on time
        timing = EntryTiming.LATE
    else:
        timing = EntryTiming.ON_TIME
    required = timing is EntryTiming.LATE
    check = reason_validator(reason, required)
    if timing is EntryTiming.NOT_AVAILABLE:
        outcome = EntryOutcome.NOT_AVAILABLE
    elif check in (ReasonCheck.TOO_LONG, ReasonCheck.TOO_SHORT):
        outcome = EntryOutcome.REJECTED_REASON_INVALID
    elif required and check is not ReasonCheck.VALID:
        outcome = EntryOutcome.REJECTED_REASON_REQUIRED
    else:
        outcome = EntryOutcome.ACCEPTED
    return EntryEligibility(
        evaluated_at=now,
        period_end_at=period.end_at,
        entry_available_at=available_at,
        grace_deadline_at=deadline,
        timing=timing,
        reason_required=required,
        reason_check=check,
        outcome=outcome,
    )
