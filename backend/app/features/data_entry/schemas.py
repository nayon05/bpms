from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from app.features.data_entry.workflow import Action, Status

# NUMERIC(12,3), non-negative (pending business confirmation), no NaN/Infinity.
MW = Annotated[
    Decimal | None, Field(default=None, ge=0, max_digits=12, decimal_places=3, allow_inf_nan=False)
]
Hour = Annotated[
    int, Field(ge=0, le=23)
]  # legacy label on the 00:00/60-minute grid: hour H = [H:00, H+1:00) (U-1)


class EntryValues(BaseModel):
    """The values a client may write. demand_mw is derived by the server (DEM-1: Gen + Grid + Load Shed + Loss, NULL when a
    component is missing) and is refused when sent, even as null: it is never silently ignored."""

    received_from_grid_mw: MW = None
    local_generation_mw: MW = None
    loadshed_mw: MW = None
    # System loss (transformer, line and other losses), per feeder-hour. Omitted on create = 0 (approved default).
    loss_mw: MW = None

    @model_validator(mode="before")
    @classmethod
    def _no_demand(cls, data: Any) -> Any:
        if isinstance(data, dict) and "demand_mw" in data:
            raise PydanticCustomError(
                "demand_mw_derived",
                "demand_mw is derived by the server (Local Generation + Received "
                "from Grid + Load Shed + Loss) and cannot be sent",
            )
        return data


# Required only when the write is late (decided by the server clock, never by the client). Stored trimmed. Sending one with an
# on-time write is harmless: it is ignored. Clients can never set is_late.
LateReason = Annotated[str | None, Field(default=None, max_length=500)]


class EntryCreate(EntryValues):
    """A period is named by its operational date (`entry_date`) and EITHER `entry_hour` (only on the 00:00/60-minute grid) OR
    `period_start_at` (any grid; must be the exact start of one of that operational date's periods). Task 10, GATE-1."""

    feeder_id: int
    entry_date: date
    entry_hour: Hour | None = None
    period_start_at: datetime | None = None
    late_reason: LateReason = None

    @model_validator(mode="after")
    def _one_period_name(self) -> "EntryCreate":
        if (self.entry_hour is None) == (self.period_start_at is None):
            raise ValueError("give exactly one of entry_hour or period_start_at")
        if self.period_start_at is not None and self.period_start_at.utcoffset() is None:
            raise ValueError("period_start_at must include a UTC offset")
        return self

    def period_key(self) -> tuple[int, date, object]:
        """Duplicate detection within one request (the same period named twice the same way)."""
        return (
            self.feeder_id,
            self.entry_date,
            self.entry_hour
            if self.period_start_at is None
            else self.period_start_at.astimezone(UTC),
        )


class EntryUpdate(EntryValues):
    version: int = Field(ge=1)
    late_reason: LateReason = None


class BulkItem(EntryCreate):
    version: int | None = Field(
        default=None, ge=1
    )  # if given, must match when updating an existing DRAFT
    # inherited late_reason is ignored in bulk: only the request-level reason applies, and only to late items


class BulkRequest(BaseModel):
    items: list[BulkItem] = Field(min_length=1, max_length=1000)
    late_reason: LateReason = (
        None  # applies only to the items that turn out to be late; on-time items ignore it
    )

    @model_validator(mode="after")
    def _unique_keys(self) -> "BulkRequest":
        keys = [i.period_key() for i in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate (feeder_id, entry_date, period) within the request")
        return self


class BulkItemResult(BaseModel):
    index: int
    outcome: str  # created | updated | unchanged | rejected
    entry_id: int | None = None
    error: dict[str, Any] | None = None
    late: bool = False  # this write was late (the request-level late_reason was used)


class BulkResponse(BaseModel):
    results: list[BulkItemResult]
    created: int
    updated: int
    unchanged: int
    rejected: int


class TransitionRequest(BaseModel):
    action: Action
    version: int = Field(ge=1)
    reason: str | None = Field(default=None, max_length=500)
    values: EntryValues | None = None  # only meaningful for CORRECT


class EntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    assignment_id: int
    feeder_id: int
    pbs_id: int
    entry_date: date
    entry_hour: int | None  # legacy label; NULL off the 00:00/60-minute grid (migration 0036)
    received_from_grid_mw: Decimal | None
    local_generation_mw: Decimal | None
    loadshed_mw: Decimal | None
    demand_mw: Decimal | None  # DEM-1: read-only; see demand_source
    loss_mw: Decimal | None
    demand_source: Literal[
        "ENTERED", "DERIVED"
    ]  # ENTERED = historical operator-typed value; DERIVED = computed by the server
    status: Status
    version: int
    entered_by: int
    updated_by: int | None
    submitted_by: int | None
    submitted_at: datetime | None
    approved_by: int | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime
    # Operational time (Task 6). NULL for entries that pre-date it; entry_date/entry_hour keep their meaning.
    period_start_at: datetime | None = None
    period_end_at: datetime | None = None
    operational_date: date | None = None
    period_number: int | None = None
    schedule_version_id: int | None = None
    is_late: bool = False
    late_reason: str | None = None
    first_recorded_at: datetime | None = None


class RevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    revision_no: int
    received_from_grid_mw: Decimal | None
    local_generation_mw: Decimal | None
    loadshed_mw: Decimal | None
    demand_mw: Decimal | None
    loss_mw: Decimal | None
    demand_source: str = "ENTERED"
    status: str
    changed_by: int | None
    change_reason: str | None
    recorded_at: datetime
    server_received_at: datetime | None = None
    is_late_write: bool = False


# ---- GET /entries/summary (HE-1) -----------------------------------------------------------------------------------------------
class SummaryCountsOut(BaseModel):
    """Cells = feeders x selected periods (SUPERSEDED excluded). Missing values are counted, never treated as zero."""

    model_config = ConfigDict(from_attributes=True)
    feeders: int
    cells: int
    not_entered: int  # the period has ended and there is no entry
    late: int  # of not_entered: past the grace deadline, a write now needs a late reason
    not_open: int  # the period has not ended and there is no entry
    draft: int
    submitted: int
    approved: int
    corrected: int
    locked: int


class SummaryPeriodOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    period_number: int
    label: str
    start_at: datetime
    end_at: datetime
    deadline_at: datetime
    state: str  # NOT_ENDED | ENDED_ON_TIME_WINDOW | ENDED_LATE | SUPERSEDED, at server_time


class SummaryFeederOut(BaseModel):
    feeder_id: int
    feeder_code: str
    assignment_id: int  # the assignment in force on the date (attribution at measurement time)


class SummaryGridOut(BaseModel):
    grid_id: int
    grid_code: str
    grid_name: str
    feeders: list[SummaryFeederOut]  # only this PBS's feeders of the Grid on the date
    counts: SummaryCountsOut | None  # None when the PBS has no operational schedule on the date


class SummaryPbsOut(BaseModel):
    pbs_id: int
    pbs_code: str
    pbs_name: str
    zone_id: int
    schedule_missing: bool  # no operational schedule on the date: entry fails closed (409 operational_schedule_missing)
    schedule_version_id: int | None
    period_minutes: int | None
    periods: list[SummaryPeriodOut]  # the selected periods of this PBS's own schedule
    counts: SummaryCountsOut | None
    grids: list[SummaryGridOut]


class EntrySummaryOut(BaseModel):
    on: date  # the operational date
    server_time: datetime  # the authoritative clock the period states were judged at
    zone_id: int | None
    hour_from: (
        int | None
    )  # the clock-hour window (Asia/Dhaka) actually applied; both None = the whole day
    hour_to: int | None
    pbs: list[SummaryPbsOut]
