from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

EligibleStatus = Literal[
    "SUBMITTED", "APPROVED", "CORRECTED", "LOCKED"
]  # DRAFT can never count (D-02); checked again in rules


class EligibilityVersionCreate(BaseModel):
    """statuses: a non-empty set of SUBMITTED/APPROVED/CORRECTED/LOCKED (the shared rule also refuses duplicates);
    effective_from must carry a UTC offset and be in the future. Global: there is no PBS, report or target field."""

    model_config = ConfigDict(extra="forbid")
    statuses: list[EligibleStatus] = Field(min_length=1)
    effective_from: AwareDatetime
    reason: str = Field(min_length=3, max_length=500)


class EligibilityVersionOut(BaseModel):
    id: int
    version_no: int
    statuses: list[str]
    effective_from: datetime
    reason: str
    created_by: int | None
    created_at: datetime
    state: str  # HISTORICAL | CURRENT | SCHEDULED, decided by the server clock
    cancellable: bool


class EligibilityOverview(BaseModel):
    server_time: datetime
    choices: list[str]
    default: list[str]
    current: EligibilityVersionOut
    versions: list[EligibilityVersionOut]
