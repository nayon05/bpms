"""Request/response schemas for schedule administration. Requests never carry authority: scope and role come from the caller."""

from datetime import date, datetime
from typing import Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    computed_field,
    field_validator,
    model_validator,
)

from app.shared.tou import DayType, TouCategory


def _clean_key(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("must not be blank")
    return value


# ---- shared ---------------------------------------------------------------------------------------------------------------------
class _Range(BaseModel):
    @model_validator(mode="after")
    def _order(self) -> Self:
        f, t = getattr(self, "effective_from", None), getattr(self, "effective_to", None)
        if f is not None and t is not None and t < f:
            raise ValueError("effective_to must not be before effective_from (dates are inclusive)")
        return self


class ScheduleCreate(BaseModel):
    schedule_key: str = Field(min_length=1, max_length=60)
    description: str | None = Field(default=None, max_length=1000)

    _key = field_validator("schedule_key")(_clean_key)


class AssignMissingResult(BaseModel):
    pbs_id: int
    outcome: str  # CREATED | SKIPPED
    assignment_id: int | None = None
    code: str | None = None
    message: str | None = None


# ---- operational schedules ------------------------------------------------------------------------------------------------------
class OperationalVersionCreate(BaseModel):
    """Every field is explicit (no hidden defaults). GATE-1: day start, period length (15/30/60) and convention (BEGINNING/ENDING)
    may be chosen; timezone, grace (a global setting) and the late-entry policy are fixed. Anything else: profile_not_supported."""

    timezone: str
    day_start: str
    period_minutes: int
    period_convention: str
    grace_minutes: int
    late_entry_policy: str
    description: str | None = Field(default=None, max_length=1000)


class OperationalVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    schedule_id: int
    version_no: int
    timezone: str
    day_start_minute: int
    period_minutes: int
    period_convention: str
    grace_minutes: int
    late_entry_policy: str
    description: str | None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def day_start(self) -> str:
        return f"{self.day_start_minute // 60:02d}:{self.day_start_minute % 60:02d}"


class OperationalScheduleOut(BaseModel):
    id: int
    schedule_key: str
    description: str | None
    created_at: datetime
    versions: list[OperationalVersionOut]


class OperationalAssignmentCreate(_Range):
    pbs_id: int
    schedule_version_id: int
    effective_from: date
    effective_to: date | None = None  # NULL = open-ended


class OperationalAssignmentChange(BaseModel):
    pbs_id: int
    schedule_version_id: int
    effective_from: date
    reason: str = Field(min_length=3, max_length=500)


class OperationalAssignMissing(BaseModel):
    schedule_version_id: int
    effective_from: date


class OperationalAssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    pbs_id: int
    schedule_version_id: int
    effective_from: date
    effective_to: date | None
    created_at: datetime
    updated_at: datetime


# ---- TOU ------------------------------------------------------------------------------------------------------------------------------
class BandIn(BaseModel):
    day_type: DayType
    category: TouCategory
    start_minute: int = Field(ge=0, le=1439)
    duration_minutes: int = Field(ge=1, le=1440)  # start + duration > 1440 crosses midnight


class BandOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    day_type: str
    category: str
    start_minute: int
    duration_minutes: int


class TouScheduleCreate(ScheduleCreate):
    bands: list[BandIn] = Field(
        default_factory=list, max_length=64
    )  # a DRAFT may start empty or incomplete


class TouVersionCreate(BaseModel):
    description: str | None = Field(default=None, max_length=1000)
    bands: list[BandIn] | None = Field(default=None, max_length=64)


class BandsReplace(BaseModel):
    bands: list[BandIn] = Field(max_length=64)


class ProblemOut(BaseModel):
    kind: str
    day_type: str
    from_minute: int | None
    to_minute: int | None


class ValidationOut(BaseModel):
    valid: bool
    problems: list[ProblemOut]


class TouVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tou_schedule_id: int
    version_no: int
    timezone: str
    status: str
    description: str | None
    activated_by: int | None
    activated_at: datetime | None
    created_at: datetime
    bands: list[BandOut] = Field(default_factory=list)  # filled by the detail endpoints only


class TouScheduleOut(BaseModel):
    id: int
    schedule_key: str
    description: str | None
    created_at: datetime
    versions: list[TouVersionOut]


class HolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=500)

    _name = field_validator("name")(_clean_key)


class HolidayRevisionOut(BaseModel):
    """One change to the national holiday calendar (B5). `retroactive`: the date is today or already past."""

    model_config = ConfigDict(from_attributes=True)
    revision_no: int
    action: str  # ADD | REVOKE
    holiday_entry_id: int
    holiday_date: date
    changed_by: int | None
    changed_at: datetime
    reason: str | None
    retroactive: bool


class CalendarHolidayOut(BaseModel):
    entry_id: int
    holiday_date: date
    name: str


class HolidayCalendarOut(BaseModel):
    """The calendar exactly as it stood after `revision` (a report pins this number to stay reproducible)."""

    revision: int
    current_revision: int
    is_current: bool
    holidays: list[CalendarHolidayOut]


class HolidayRevoke(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


class HolidayOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    holiday_date: date
    name: str
    added_by: int | None
    added_at: datetime
    add_reason: str | None
    revoked_by: int | None
    revoked_at: datetime | None
    revoke_reason: str | None


class TouAssignmentCreate(_Range):
    pbs_id: int
    tou_schedule_version_id: int
    effective_from: date
    effective_to: date | None = None
    reason: str | None = Field(
        default=None, min_length=3, max_length=500
    )  # kept in the assignment history (U-12)


class TouAssignmentChange(BaseModel):
    pbs_id: int
    tou_schedule_version_id: int
    effective_from: date
    reason: str = Field(min_length=3, max_length=500)


class TouAssignMissing(BaseModel):
    tou_schedule_version_id: int
    effective_from: date
    reason: str | None = Field(
        default=None, min_length=3, max_length=500
    )  # kept in the assignment history (U-12)


class TouAssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    pbs_id: int
    tou_schedule_version_id: int
    effective_from: date
    effective_to: date | None
    created_at: datetime
    updated_at: datetime


class TouAssignmentHistoryOut(BaseModel):
    """One recorded change of a PBS TOU assignment (U-12). `event`: SNAPSHOT, CREATED, ENDED, MODIFIED or CANCELLED."""

    model_config = ConfigDict(from_attributes=True)
    assignment_id: int
    revision_no: int
    event: str
    pbs_id: int
    tou_schedule_version_id: int
    effective_from: date
    effective_to: date | None
    previous_effective_to: date | None
    recorded_at: datetime
    changed_by: int | None
    reason: str | None


class KnownAssignmentOut(BaseModel):
    assignment_id: int
    pbs_id: int
    tou_schedule_version_id: int
    effective_from: date
    effective_to: date | None
    known_since: datetime


class UnscheduledPbsOut(BaseModel):
    pbs_id: int
    code: str
    name: str
    status: str  # NEVER_ASSIGNED | STARTS_LATER | ENDED | GAP
    next_start: date | None
    last_end: date | None


class ScheduleCoverageOut(BaseModel):
    """PBS without a schedule of one kind on a date (U-7). A PBS is never given a schedule automatically."""

    kind: str  # OPERATIONAL | TOU
    as_of: date
    pbs_total: int
    covered_total: int
    unscheduled_total: int
    limit: int
    offset: int
    items: list[UnscheduledPbsOut]


# ---- global grace period (B1: U-5, U-10) ---------------------------------------------------------------------------------------
class GraceVersionCreate(BaseModel):
    """grace_minutes must be a whole number (5 to 60 is checked by the shared rule, so frontend and backend agree);
    effective_from must carry a UTC offset and be in the future. There is no pbs_id or schedule field: the grace is global."""

    model_config = ConfigDict(extra="forbid")
    grace_minutes: StrictInt
    effective_from: AwareDatetime
    reason: str = Field(min_length=3, max_length=500)


class GraceVersionOut(BaseModel):
    id: int
    version_no: int
    grace_minutes: int
    effective_from: datetime
    reason: str
    created_by: int | None
    created_at: datetime
    state: str  # HISTORICAL | CURRENT | SCHEDULED, decided by the server clock
    cancellable: bool


class GraceOverview(BaseModel):
    server_time: datetime
    minimum: int
    maximum: int
    default: int
    current: GraceVersionOut
    versions: list[GraceVersionOut]
