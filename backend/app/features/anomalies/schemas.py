from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

AnomalyStatus = Literal["OPEN", "DISMISSED", "CONFIRMED"]
AnomalyRule = Literal["SPIKE", "FLAT_RUN"]
AnomalyMeasure = Literal["received_from_grid_mw", "local_generation_mw", "loadshed_mw", "demand_mw"]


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
