from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.features.data_entry.workflow import Status
from app.ml.target import (
    FeederAggregation,
    HourConvention,
    SourceSemantics,
    SpecError,
    check_hour_convention,
    check_semantics,
    validate_spec,
)


def _check_tz(v: str) -> str:
    try:
        ZoneInfo(v)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"unknown timezone {v!r}") from exc
    return v


class _TargetFields(BaseModel):
    @field_validator("spec", check_fields=False)
    @classmethod
    def _spec(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        return None if v is None else validate_spec(v)

    @field_validator("eligible_statuses", check_fields=False)
    @classmethod
    def _statuses(cls, v: list[Status] | None) -> list[Status] | None:
        if v is not None and len(set(v)) != len(v):
            raise ValueError("eligible_statuses must be unique")
        return v

    @field_validator("timezone", check_fields=False)
    @classmethod
    def _tz(cls, v: str | None) -> str | None:
        return None if v is None else _check_tz(v)

    @field_validator("hour_convention", check_fields=False)
    @classmethod
    def _convention(cls, v: HourConvention | None) -> HourConvention | None:
        check_hour_convention(
            None if v is None else v.value
        )  # U-1/U-2: only HOUR_BEGINNING (SpecError is a ValueError -> 422)
        return v


class TargetCreate(_TargetFields):
    name: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._-]+$")
    description: str = Field(min_length=10, max_length=2000)
    source_semantics: SourceSemantics
    spec: dict[str, Any]
    feeder_aggregation: FeederAggregation
    # D-02: omitted -> the central eligibility policy in force at creation (recorded on the definition like any other value)
    eligible_statuses: list[Status] | None = Field(default=None, min_length=1)
    timezone: str = "Asia/Dhaka"
    hour_convention: HourConvention | None = None  # may also be fixed at approval

    @model_validator(mode="after")
    def _semantics(self) -> "TargetCreate":
        try:
            check_semantics(self.source_semantics.value, self.spec)
        except SpecError as exc:
            raise ValueError(str(exc)) from exc
        return self


class TargetUpdate(_TargetFields):
    description: str | None = Field(default=None, min_length=10, max_length=2000)
    source_semantics: SourceSemantics | None = None
    spec: dict[str, Any] | None = None
    feeder_aggregation: FeederAggregation | None = None
    eligible_statuses: list[Status] | None = Field(default=None, min_length=1)
    timezone: str | None = None
    hour_convention: HourConvention | None = None


class ApproveRequest(BaseModel):
    approval_note: str = Field(min_length=10, max_length=1000)  # reference to the business sign-off
    hour_convention: (
        HourConvention  # explicit confirmation; only HOUR_BEGINNING is accepted (U-1/U-2)
    )

    @field_validator("hour_convention")
    @classmethod
    def _convention(cls, v: HourConvention) -> HourConvention:
        check_hour_convention(v.value)
        return v


class RetireRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=500)


class TargetOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    version: int
    description: str
    source_semantics: SourceSemantics
    spec: dict[str, Any]
    feeder_aggregation: FeederAggregation
    eligible_statuses: list[str]
    hour_convention: HourConvention | None
    timezone: str
    status: str
    created_by: int
    approved_by: int | None
    approved_at: datetime | None
    approval_note: str | None
    retired_at: datetime | None
    created_at: datetime
    updated_at: datetime


class TargetBrief(BaseModel):
    id: int
    name: str
    version: int
    status: str


class DataQualityResponse(BaseModel):
    target: TargetBrief
    official: bool  # True only for an APPROVED target definition
    experimental: bool
    hour_convention_used: str
    hour_convention_source: str  # "target" | "request_override"
    as_of: datetime
    date_from: date
    date_to: date
    partial_policy: str
    dataset_hash: str
    rows: int
    entries_considered: int
    pbs: list[dict[str, Any]]
    warnings: list[str]
