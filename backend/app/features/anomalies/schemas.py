from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictInt, StringConstraints

AnomalyStatus = Literal["OPEN", "DISMISSED", "CONFIRMED"]
AnomalyRule = Literal["SPIKE", "FLAT_RUN"]
# demand_mw: only flags stored before 2026-12-10 (no longer scanned); loss_mw: scanned since migration 0038.
AnomalyMeasure = Literal[
    "received_from_grid_mw", "local_generation_mw", "loadshed_mw", "loss_mw", "demand_mw"
]


class AnomalyOut(BaseModel):
    """A statistical flag for human review, not a finding that the measurement is wrong."""

    model_config = ConfigDict(from_attributes=True)
    id: int
    pbs_id: int
    feeder_id: int | None
    measure: str
    rule: str
    ts_start: datetime
    ts_end: datetime
    observed: Decimal
    expected: Decimal | None
    score: Decimal
    detector_version: str
    parameters: dict[str, Any]
    detail: dict[str, Any]
    status: str
    reviewed_by: int | None
    reviewed_at: datetime | None
    review_note: str | None
    created_at: datetime


class ReviewRequest(BaseModel):
    status: Literal["DISMISSED", "CONFIRMED"]
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


# ---- U-8 flat-run threshold ------------------------------------------------------------------------------------------
class FlatRunVersionCreate(BaseModel):
    """threshold_minutes must be a whole number (60 to 10080 is checked by the shared rule, so frontend and backend agree);
    effective_from must carry a UTC offset and be in the future. There is no PBS, feeder or measure field: it is global."""

    model_config = ConfigDict(extra="forbid")
    threshold_minutes: StrictInt
    effective_from: AwareDatetime
    reason: str = Field(min_length=3, max_length=500)


class FlatRunVersionOut(BaseModel):
    id: int
    version_no: int
    threshold_minutes: int
    effective_from: datetime
    reason: str
    created_by: int | None
    created_at: datetime
    state: str  # HISTORICAL | CURRENT | SCHEDULED, decided by the server clock
    cancellable: bool


class FlatRunOverview(BaseModel):
    server_time: datetime
    minimum: int
    maximum: int
    default: int
    current: FlatRunVersionOut
    versions: list[FlatRunVersionOut]
