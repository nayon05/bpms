"""Pure rules of schedule administration (NO database, HTTP or framework imports; app.core/app.shared pure modules only).

Everything a service must DECIDE is decided here so it can be unit-tested without PostgreSQL:
authority (permission AND the SUPER_ADMIN role), supported operational profile, the date rules of effective-dated PBS
assignments (strictly-future start, no history rewrite, overlap, deletable only before it starts), the change plan, TOU band
structure and coverage, and schedule-version lifecycle. The database constraints/triggers (migrations 0021-0023) stay the backstop.

Decisions implemented here that come from the approved Task 0A design (docs/operational-time-tou-architecture.md section 4.3):
a new assignment must start AFTER the current business date, except the FIRST assignment of a PBS that has no entries, which may
start on or after the earliest date one of its feeders is assigned. That is the rule for OPERATIONAL schedule assignments and it is
unchanged. For TOU schedule assignments U-15 (approved, amended 2026-12-03) adds one thing, in `check_tou_effective_from`: the FIRST
TOU assignment of a PBS (no TOU assignment of any kind, past or future, exists for it) may start TODAY or later even when the PBS
already has entries. It never touches entries: TOU classification is computed on read, so earlier periods simply stay unscheduled.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, time, timedelta

from app.core.exceptions import Conflict, Invalid
from app.core.permissions import Perm, Principal
from app.shared.operational_time import (
    ALLOWED_PERIOD_MINUTES,
    GRACE_MINUTES,
    OPERATIONAL_TIMEZONE,
    LateEntryPolicy,
    PeriodConvention,
    ScheduleProfile,
    UnsupportedProfileError,
)
from app.shared.tou import (
    BandProblem,
    DayType,
    TimeBand,
    TouCategory,
    TouValidationError,
    validate_bands,
)

# ---- coded errors (the `code` field of the API error envelope; messages are for people) ----------------------------------
PROFILE_NOT_SUPPORTED = "profile_not_supported"
ASSIGNMENT_BACKDATED = "assignment_backdated"
ASSIGNMENT_OVERLAP = "assignment_overlap"
SCHEDULE_IN_USE = "schedule_in_use"
NOTHING_TO_CHANGE = "nothing_to_change"
TOU_COVERAGE_INVALID = "tou_coverage_invalid"
TOU_VERSION_NOT_ACTIVE = "tou_version_not_active"
TOU_VERSION_NOT_DRAFT = "tou_version_not_draft"
HOLIDAY_EXISTS = "holiday_exists"
HOLIDAY_ALREADY_REVOKED = "holiday_already_revoked"
RETROACTIVE_REASON_REQUIRED = (
    "retroactive_reason_required"  # U-9: a change to today or a past date needs an explicit reason
)

# GATE-1 (owner decision, 2026-12-09): every profile value may change from a future operational day (U-5)
SUPPORTED_PROFILE = (
    f"timezone {OPERATIONAL_TIMEZONE}, period_minutes one of {', '.join(map(str, ALLOWED_PERIOD_MINUTES))}, "
    "day_start HH:MM on that period grid (a multiple of the period after midnight), period_convention "
    f"BEGINNING or ENDING (ENDING only changes labels), grace_minutes {GRACE_MINUTES} (the grace itself is the "
    "global /operational-grace setting), late_entry_policy ALLOW_REASON"
)


class CodedConflict(Conflict):
    """409 with a specific machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class CodedInvalid(Invalid):
    """422 with a specific machine-readable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ---- authority ------------------------------------------------------------------------------------------------------------
def require_read(p: Principal) -> None:
    p.require(Perm.SCHEDULES_READ)


def require_manage(p: Principal) -> None:
    """Managing schedules needs the permission AND the SUPER_ADMIN role: a custom role holding schedules:manage is refused."""
    p.require(Perm.SCHEDULES_MANAGE)
    p.require_super_admin()  # THE super admin test (Principal.is_super_admin), never the data scope


# ---- operational profile --------------------------------------------------------------------------------------------------
def parse_day_start(text: str) -> time:
    try:
        hh, mm = text.split(":")
        return time(int(hh), int(mm))
    except (ValueError, AttributeError) as exc:
        raise CodedInvalid(
            PROFILE_NOT_SUPPORTED,
            f"day_start must be HH:MM. Supported profile: {SUPPORTED_PROFILE}",
        ) from exc


def build_profile(
    *,
    timezone: str,
    day_start: str,
    period_minutes: int,
    period_convention: str,
    grace_minutes: int,
    late_entry_policy: str,
) -> ScheduleProfile:
    """The pure engine decides what is supported; anything else is PROFILE_NOT_SUPPORTED with the supported set listed."""
    try:
        profile = ScheduleProfile(
            timezone=timezone,
            day_start=parse_day_start(day_start),
            period_minutes=period_minutes,
            convention=PeriodConvention(period_convention),
            grace_minutes=grace_minutes,
            late_entry_policy=LateEntryPolicy(late_entry_policy),
        )
    except (UnsupportedProfileError, ValueError) as exc:
        if isinstance(exc, CodedInvalid):
            raise
        raise CodedInvalid(
            PROFILE_NOT_SUPPORTED, f"{exc}. Supported profile: {SUPPORTED_PROFILE}"
        ) from exc
    if grace_minutes != GRACE_MINUTES:
        # B1 (U-10): the grace is ONE global setting (/operational-grace). The value on a schedule version is a legacy field the
        # database pins to the default (ck_schedule_profile_gate) and no write consults, so a schedule can never carry its own.
        raise CodedInvalid(
            PROFILE_NOT_SUPPORTED,
            f"grace_minutes is configured globally, not per schedule: a schedule version keeps "
            f"{GRACE_MINUTES}. Supported profile: {SUPPORTED_PROFILE}",
        )
    return profile


def day_start_minute(profile: ScheduleProfile) -> int:
    return profile.day_start.hour * 60 + profile.day_start.minute


# ---- effective-dated assignments (operational schedule and TOU use the same rules) --------------------------------------------
@dataclass(frozen=True)
class Span:
    """An existing assignment of ONE PBS: inclusive [effective_from, effective_to], None = open-ended."""

    id: int
    version_id: int
    effective_from: date
    effective_to: date | None


def _overlaps(a_from: date, a_to: date | None, b_from: date, b_to: date | None) -> bool:
    return (a_to is None or b_from <= a_to) and (b_to is None or a_from <= b_to)


def check_effective_from(
    effective_from: date,
    today: date,
    *,
    first_assignment: bool,
    has_entries: bool,
    earliest_feeder_date: date | None,
) -> None:
    """A new assignment must start after today, so history is never rewritten (Task 0A section 4.3).

    Exception: the FIRST assignment of a PBS that has no entries may start on/after the earliest date one of its feeders is
    assigned. A PBS that already has entries gets no exception (open decision U-15).
    """
    if effective_from > today:
        return
    if (
        first_assignment
        and not has_entries
        and earliest_feeder_date is not None
        and effective_from >= earliest_feeder_date
    ):
        return
    raise CodedConflict(
        ASSIGNMENT_BACKDATED,
        f"An assignment must start after today ({today.isoformat()}) so that history is not rewritten",
    )


def check_tou_effective_from(
    effective_from: date,
    today: date,
    *,
    first_assignment: bool,
    has_entries: bool,
    earliest_feeder_date: date | None,
) -> None:
    """TOU schedule assignments (U-15). `first_assignment` must mean "this PBS has NO TOU assignment row at all" (active, ended,
    expired or superseded rows all count), never merely "no active assignment".

    * later than today: allowed (as for every assignment);
    * today: allowed only for the FIRST assignment, whether or not the PBS has entries;
    * earlier than today: only the existing exception (first assignment of a PBS without entries, from its earliest feeder date).
    A PBS with any earlier assignment follows the normal rule (strictly after today).
    """
    if effective_from > today:
        return
    if first_assignment and effective_from == today:
        return
    if (
        first_assignment
        and not has_entries
        and earliest_feeder_date is not None
        and effective_from >= earliest_feeder_date
    ):
        return
    raise CodedConflict(
        ASSIGNMENT_BACKDATED,
        f"A TOU assignment must start after today ({today.isoformat()}) unless it is the first TOU assignment "
        "of the PBS, which may start today",
    )


def check_range_free(
    existing: Sequence[Span], effective_from: date, effective_to: date | None
) -> None:
    if effective_to is not None and effective_to < effective_from:
        raise Invalid("effective_to must not be before effective_from (dates are inclusive)")
    for s in existing:
        if _overlaps(effective_from, effective_to, s.effective_from, s.effective_to):
            raise CodedConflict(
                ASSIGNMENT_OVERLAP, "The period overlaps an existing assignment of this PBS"
            )


@dataclass(frozen=True)
class ChangePlan:
    close_id: int | None  # the assignment to end the day before the change
    close_to: date | None
    new_from: date


def plan_change(existing: Sequence[Span], new_version_id: int, new_from: date) -> ChangePlan:
    """From `new_from` the PBS uses `new_version_id`: the covering assignment (if any) ends the day before; the new one is open-ended."""
    if any(s.effective_from >= new_from for s in existing):
        raise CodedConflict(
            ASSIGNMENT_OVERLAP,
            "An assignment already starts on or after that date; delete or correct it first",
        )
    covering = [
        s
        for s in existing
        if s.effective_from < new_from and (s.effective_to is None or s.effective_to >= new_from)
    ]
    if not covering:
        return ChangePlan(None, None, new_from)
    current = covering[0]
    if current.version_id == new_version_id:
        raise CodedConflict(NOTHING_TO_CHANGE, "The PBS already uses this version on that date")
    return ChangePlan(current.id, new_from - timedelta(days=1), new_from)


def check_deletable(span: Span, today: date) -> None:
    """Only an assignment that has not started may be deleted; a started one is history (end it with a change instead)."""
    if span.effective_from <= today:
        raise CodedConflict(
            SCHEDULE_IN_USE,
            "This assignment has already started and is part of history; end it with a change instead",
        )


# ---- TOU bands and lifecycle -----------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class BandSpec:
    day_type: DayType
    category: TouCategory
    start_minute: int
    duration_minutes: int


def build_bands(specs: Sequence[BandSpec]) -> tuple[TimeBand, ...]:
    """Structure only (a DRAFT may be incomplete): valid ranges and no two bands of a day type starting at the same minute."""
    try:
        bands = tuple(
            TimeBand(s.day_type, s.category, s.start_minute, s.duration_minutes) for s in specs
        )
    except TouValidationError as exc:
        raise CodedInvalid(TOU_COVERAGE_INVALID, str(exc)) from exc
    seen: set[tuple[DayType, int]] = set()
    for b in bands:
        key = (b.day_type, b.start_minute)
        if key in seen:
            raise CodedInvalid(
                TOU_COVERAGE_INVALID,
                f"Two {b.day_type.value} bands start at minute {b.start_minute}",
            )
        seen.add(key)
    return bands


def problems_as_dicts(bands: Sequence[TimeBand]) -> list[dict[str, object]]:
    return [
        {
            "kind": p.kind.value,
            "day_type": p.day_type.value,
            "from_minute": p.from_minute,
            "to_minute": p.to_minute,
        }
        for p in validate_bands(bands)
    ]


def describe(problem: BandProblem) -> str:
    if problem.from_minute is None:
        return f"{problem.kind.value} ({problem.day_type.value})"
    return f"{problem.kind.value} {problem.day_type.value} minutes {problem.from_minute}-{problem.to_minute}"


def require_covered(bands: Sequence[TimeBand]) -> None:
    """Activation precondition, identical to the database rule: NORMAL (and HOLIDAY, if present) cover the 24 hours exactly once."""
    problems = validate_bands(bands)
    if problems:
        raise CodedInvalid(
            TOU_COVERAGE_INVALID,
            "The bands do not cover the day exactly once: "
            + "; ".join(describe(p) for p in problems),
        )


def require_draft(status: str) -> None:
    if status != "DRAFT":
        raise CodedConflict(
            TOU_VERSION_NOT_DRAFT, "Only a DRAFT TOU schedule version can be changed"
        )


def require_active_for_assignment(status: str) -> None:
    if status != "ACTIVE":
        raise CodedConflict(
            TOU_VERSION_NOT_ACTIVE, "Only an ACTIVE TOU schedule version can be assigned to a PBS"
        )


def require_activatable(status: str) -> None:
    if status != "DRAFT":
        raise CodedConflict(TOU_VERSION_NOT_DRAFT, "Only a DRAFT version can be activated")


def require_retirable(status: str) -> None:
    if status != "ACTIVE":
        raise CodedConflict(TOU_VERSION_NOT_ACTIVE, "Only an ACTIVE version can be retired")
