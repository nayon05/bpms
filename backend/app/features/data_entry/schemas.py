from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.features.data_entry.workflow import Action, Status

# NUMERIC(12,3), non-negative (pending business confirmation), no NaN/Infinity.
MW = Annotated[Decimal | None, Field(default=None, ge=0, max_digits=12, decimal_places=3, allow_inf_nan=False)]
Hour = Annotated[int, Field(ge=0, le=23)]  # hour-beginning vs hour-ending is an OPEN decision; not interpreted


class EntryValues(BaseModel):
    received_from_grid_mw: MW = None
    local_generation_mw: MW = None
    loadshed_mw: MW = None
    # Operator-entered raw value only; NOT an approved "official demand" (see CLAUDE.md section 6).
    demand_mw: MW = None
    # System loss (transformer, line and other losses), per feeder-hour. Omitted on create = 0 (approved default).
    loss_mw: MW = None


# Required only when the write is late (decided by the server clock, never by the client). Stored trimmed. Sending one with an
# on-time write is harmless: it is ignored. Clients can never set is_late.
LateReason = Annotated[str | None, Field(default=None, max_length=500)]


class EntryCreate(EntryValues):
    feeder_id: int
    entry_date: date
    entry_hour: Hour
    late_reason: LateReason = None


class EntryUpdate(EntryValues):
    version: int = Field(ge=1)
    late_reason: LateReason = None


class BulkItem(EntryCreate):
    version: int | None = Field(default=None, ge=1)  # if given, must match when updating an existing DRAFT
    # inherited late_reason is ignored in bulk: only the request-level reason applies, and only to late items


class BulkRequest(BaseModel):
    items: list[BulkItem] = Field(min_length=1, max_length=1000)
    late_reason: LateReason = None  # applies only to the items that turn out to be late; on-time items ignore it

    @model_validator(mode="after")
    def _unique_keys(self) -> "BulkRequest":
        keys = [(i.feeder_id, i.entry_date, i.entry_hour) for i in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate (feeder_id, entry_date, entry_hour) within the request")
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
    entry_hour: int
    received_from_grid_mw: Decimal | None
    local_generation_mw: Decimal | None
    loadshed_mw: Decimal | None
    demand_mw: Decimal | None
    loss_mw: Decimal | None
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
    status: str
    changed_by: int | None
    change_reason: str | None
    recorded_at: datetime
    server_received_at: datetime | None = None
    is_late_write: bool = False
