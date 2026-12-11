from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator


class CoverageChange(BaseModel):
    """The new declared range (both dates, inclusive) or neither (= nothing declared complete), and a reason. Applies immediately."""

    model_config = ConfigDict(extra="forbid")
    covered_from: date | None = None
    covered_to: date | None = None
    reason: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def _range(self) -> "CoverageChange":
        if (self.covered_from is None) != (self.covered_to is None):
            raise ValueError("give both dates of the covered range, or neither")
        if (
            self.covered_from is not None
            and self.covered_to is not None
            and self.covered_from > self.covered_to
        ):
            raise ValueError("the covered range must not end before it starts")
        return self


class CoverageVersionOut(BaseModel):
    id: int
    version_no: int
    covered_from: date | None
    covered_to: date | None
    effective_from: datetime
    reason: str
    created_by: int | None
    current: bool


class CoverageOverview(BaseModel):
    current: CoverageVersionOut | None
    versions: list[CoverageVersionOut]
    calendar_revision: int
    holidays_in_coverage: int
