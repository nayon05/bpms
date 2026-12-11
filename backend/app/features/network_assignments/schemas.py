from datetime import date

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Range(BaseModel):
    @model_validator(mode="after")
    def _order(self) -> "_Range":
        f, t = getattr(self, "effective_from", None), getattr(self, "effective_to", None)
        if f is not None and t is not None and t < f:
            raise ValueError("effective_to must not be before effective_from (dates are inclusive)")
        return self


class AssignmentCreate(_Range):
    feeder_id: int
    pbs_id: int
    effective_from: date
    effective_to: date | None = None  # NULL = open-ended


class AssignmentUpdate(_Range):
    """Corrects dates only. feeder_id/pbs_id are immutable: use reassignment to change the PBS."""

    effective_from: date | None = None
    effective_to: date | None = None


class ReassignRequest(_Range):
    feeder_id: int
    pbs_id: int
    effective_from: date
    effective_to: date | None = None
    reason: str = Field(min_length=3, max_length=500)


class AssignmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    feeder_id: int
    pbs_id: int
    effective_from: date
    effective_to: date | None
