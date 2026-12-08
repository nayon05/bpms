"""Operational-time domain engine (PURE: standard library only).

Implements the approved initial operational profile and nothing else (docs/operational-time-tou-*.md):

    timezone Asia/Dhaka | day starts 00:00 | 60-minute periods | HOUR_BEGINNING |
    grace 15 minutes | late entries allowed with a reason (ALLOW_REASON)

Rules (U-3, approved and resolved):

    entry_available_at = period_end_at
    grace_deadline_at  = period_end_at + 15 minutes
    available          = now >= period_end_at          (the period end itself is available)
    is_late            = now >  grace_deadline_at      (STRICTLY greater: the deadline itself is on time)
    reason_required    = is_late

Periods are half-open [start_at, end_at). A period is identified by its start (HOUR_BEGINNING); the
future persistence key is (assignment_id, period_start_at), built by a later service from `start_at`.

Purity contract: no database, HTTP, framework, environment, machine-timezone or wall-clock access. Every
time input is an explicit timezone-aware datetime (naive values are rejected, never interpreted); `now` is
always a parameter. Unsupported capabilities (other timezones, day starts, durations, HOUR_ENDING, other
grace values, operational days that are not exactly 24 hours long) are rejected explicitly.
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
PERIODS_PER_DAY = 24
# U-14 (approved, amended 2026-12-03): a late-entry reason has 10 to 200 *meaningful* characters, i.e. measured after trimming
# surrounding whitespace. This applies to NEW input only; reasons stored earlier (up to the old 500 limit) are never touched.
LATE_REASON_MIN_LENGTH = 10
LATE_REASON_MAX_LENGTH = 200

_PERIOD = timedelta(minutes=PERIOD_MINUTES)
_DAY = timedelta(hours=24)


# ---- errors (domain errors; deliberately NOT tied to HTTP status codes) -----------------------------
class OperationalTimeError(ValueError):
    """Base class: the input cannot be interpreted; a service maps it to its own error."""


class NaiveDatetimeError(OperationalTimeError):
    """A datetime without a UTC offset was supplied; its timezone would have to be guessed."""


class UnsupportedProfileError(OperationalTimeError):
    """The requested schedule profile is outside the approved initial profile."""


class InvalidPeriodError(OperationalTimeError):
    """An operational date / period number / legacy key does not denote a period."""


class IrregularOperationalDayError(OperationalTimeError):
    """The operational day is not exactly 24 hours long (UTC-offset change); unsupported."""


# ---- profile --------------------------------------------------------------------------------------
class PeriodConvention(StrEnum):
    BEGINNING = "BEGINNING"  # the period is identified by its start; HOUR_ENDING is not supported yet


class LateEntryPolicy(StrEnum):
    ALLOW_REASON = "ALLOW_REASON"  # late entries are accepted, but only with a reason


@dataclass(frozen=True)
class ScheduleProfile:
    """The values of an operational schedule. Only the approved initial profile is accepted."""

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
        if self.day_start != time(0, 0):
            problems.append("operational day start must be 00:00")
        if self.period_minutes != PERIOD_MINUTES:
            problems.append(f"period duration must be {PERIOD_MINUTES} minutes")
        if self.convention is not PeriodConvention.BEGINNING:
            problems.append("convention must be BEGINNING")
        if not GRACE_MIN_MINUTES <= self.grace_minutes <= GRACE_MAX_MINUTES:
            problems.append(f"grace must be {GRACE_MIN_MINUTES} to {GRACE_MAX_MINUTES} minutes")
        if self.late_entry_policy is not LateEntryPolicy.ALLOW_REASON:
            problems.append("late-entry policy must be ALLOW_REASON")
        if problems:
            raise UnsupportedProfileError("Unsupported operational profile: " + "; ".join(problems))


STANDARD_PROFILE = ScheduleProfile()


# ---- period -----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class OperationalPeriod:
    """One operational period [start_at, end_at). Datetimes are aware and expressed in the profile timezone."""

    timezone: str
    operational_date: date
    period_number: int  # 1-based within the operational day
    start_at: datetime  # inclusive; the HOUR_BEGINNING identity and future `period_start_at`
    end_at: datetime  # exclusive
    convention: PeriodConvention = PeriodConvention.BEGINNING

    @property
    def identity(self) -> datetime:
        """Canonical identity of the period: its start instant (HOUR_BEGINNING)."""
        return self.start_at

    @property
    def label(self) -> str:
        """Display form of the identity, e.g. '10:00' for [10:00, 11:00)."""
        return f"{self.start_at.hour:02d}:{self.start_at.minute:02d}"

    @property
    def entry_date(self) -> date:
        """Legacy compatibility (initial profile only): entry_date = operational_date."""
        return self.operational_date

    @property
    def entry_hour(self) -> int:
        """Legacy compatibility (initial profile only): entry_hour = period_number - 1."""
        return self.period_number - 1


def _zone(profile: ScheduleProfile) -> ZoneInfo:
    return ZoneInfo(profile.timezone)


def _require_aware(value: datetime, name: str) -> None:
    if not isinstance(value, datetime):
        raise OperationalTimeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise NaiveDatetimeError(f"{name} must be timezone-aware; a naive datetime is ambiguous")


def _midnight_utc(day: date, zone: tzinfo) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=zone).astimezone(UTC)


def _day_anchor(day: date, zone: tzinfo) -> datetime:
    """UTC instant at which operational date `day` starts; the day must be exactly 24 hours long."""
    start = _midnight_utc(day, zone)
    if _midnight_utc(day + timedelta(days=1), zone) - start != _DAY:
        raise IrregularOperationalDayError(
            f"Operational day {day.isoformat()} is not exactly 24 hours long (UTC offset changes); not supported")
    return start


def require_aware(value: datetime, name: str) -> None:
    """Public form of the aware-datetime check (shared with the TOU engine): naive values are rejected."""
    _require_aware(value, name)


def local_day_start_utc(day: date, timezone_name: str = OPERATIONAL_TIMEZONE) -> datetime:
    """UTC instant at which local calendar date `day` starts (00:00 local); the day must be exactly 24 hours long."""
    return _day_anchor(day, ZoneInfo(timezone_name))


def _build(day: date, number: int, anchor_utc: datetime, zone: ZoneInfo,
           profile: ScheduleProfile) -> OperationalPeriod:
    start_utc = anchor_utc + (number - 1) * _PERIOD
    return OperationalPeriod(
        timezone=profile.timezone, operational_date=day, period_number=number,
        start_at=start_utc.astimezone(zone), end_at=(start_utc + _PERIOD).astimezone(zone),
        convention=profile.convention)


def period_for_instant(instant: datetime, profile: ScheduleProfile = STANDARD_PROFILE) -> OperationalPeriod:
    """The period containing `instant` (start inclusive, end exclusive). Works for any aware timezone."""
    _require_aware(instant, "instant")
    zone = _zone(profile)
    day = instant.astimezone(zone).date()  # day starts at 00:00 local
    anchor = _day_anchor(day, zone)
    number = (instant.astimezone(UTC) - anchor) // _PERIOD + 1
    return _build(day, number, anchor, zone, profile)


def period_for_number(operational_date: date, period_number: int,
                      profile: ScheduleProfile = STANDARD_PROFILE) -> OperationalPeriod:
    """The period with this 1-based number on this operational date."""
    if isinstance(operational_date, datetime) or not isinstance(operational_date, date):
        raise InvalidPeriodError("operational_date must be a date")
    if isinstance(period_number, bool) or not isinstance(period_number, int):
        raise InvalidPeriodError("period_number must be an integer")
    if not 1 <= period_number <= PERIODS_PER_DAY:
        raise InvalidPeriodError(f"period_number must be between 1 and {PERIODS_PER_DAY}, got {period_number}")
    zone = _zone(profile)
    return _build(operational_date, period_number, _day_anchor(operational_date, zone), zone, profile)


def period_from_legacy(entry_date: date, entry_hour: int,
                       profile: ScheduleProfile = STANDARD_PROFILE) -> OperationalPeriod:
    """Legacy (entry_date, entry_hour 0-23) -> period. Valid for the initial profile only."""
    if isinstance(entry_hour, bool) or not isinstance(entry_hour, int) or not 0 <= entry_hour <= 23:
        raise InvalidPeriodError(f"entry_hour must be an integer between 0 and 23, got {entry_hour!r}")
    return period_for_number(entry_date, entry_hour + 1, profile)


def periods_in_day(operational_date: date, profile: ScheduleProfile = STANDARD_PROFILE) -> tuple[OperationalPeriod, ...]:
    """All 24 periods of an operational date, in order."""
    return tuple(period_for_number(operational_date, n, profile) for n in range(1, PERIODS_PER_DAY + 1))


# ---- entry eligibility ------------------------------------------------------------------------------
def entry_available_at(period: OperationalPeriod) -> datetime:
    """Entry opens when the period ends."""
    return period.end_at


def grace_deadline_at(period: OperationalPeriod, profile: ScheduleProfile = STANDARD_PROFILE) -> datetime:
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
    REJECTED_REASON_INVALID = "REJECTED_REASON_INVALID"  # the reason is too short (when required) or too long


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


def evaluate_entry(period: OperationalPeriod, now: datetime, reason: str | None = None, *,
                   profile: ScheduleProfile = STANDARD_PROFILE,
                   reason_validator: ReasonValidator = validate_reason) -> EntryEligibility:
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
    return EntryEligibility(evaluated_at=now, period_end_at=period.end_at, entry_available_at=available_at,
                            grace_deadline_at=deadline, timing=timing, reason_required=required,
                            reason_check=check, outcome=outcome)
