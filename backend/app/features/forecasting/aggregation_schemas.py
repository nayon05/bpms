"""Response parts shared by every feeder-based aggregate (Grid, PBS, Zone, BREB; GF-15). MW values are decimal strings."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict

NOPROTECT = ConfigDict(
    protected_namespaces=()
)  # fields such as model_version_id are intentional (same as api_schemas)

Status = Literal["COMPLETE", "PARTIAL", "MISSING"]


class FeederOut(BaseModel):
    id: int
    code: str
    name: str
    is_active: bool
    grid_id: int


class SourceOut(BaseModel):
    """One stored feeder forecast that went into the sum, exactly as stored (traceability: row, model, origin, generation)."""

    model_config = NOPROTECT
    forecast_id: int
    feeder_id: int
    feeder_code: str
    grid_id: int
    pbs_id: int  # the PBS the feeder was assigned to in that hour (GF-10)
    pbs_code: str
    predicted_mw: Decimal
    model_version_id: int
    horizon_hours: int
    forecast_origin: datetime
    generated_at: datetime
    data_quality_status: str


class MissingFeederOut(BaseModel):
    feeder_id: int
    feeder_code: str
    pbs_id: int
    pbs_code: str
    is_active: bool


class ExcludedForecastOut(BaseModel):
    """GF-9a: a forecast of a feeder with no PBS assignment in that hour; shown for traceability, never summed."""

    model_config = NOPROTECT
    forecast_id: int
    feeder_id: int
    feeder_code: str
    predicted_mw: Decimal
    model_version_id: int
    reason: Literal["NO_PBS_ASSIGNMENT"] = "NO_PBS_ASSIGNMENT"


class GroupHourOut(BaseModel):
    """One child group's own hour (PBS inside a Zone, Zone inside BREB), computed from its own feeders."""

    kind: Literal["PBS", "ZONE"]
    id: int
    code: str
    status: Status
    forecast_mw: Decimal | None
    available_feeder_count: int
    total_feeder_count: int


class AggregateHourOut(BaseModel):
    hour_start_at: datetime
    local_hour: int  # 0..23 in Asia/Dhaka
    status: Status
    # COMPLETE: the total; PARTIAL: the sum of the available feeders ONLY (not a total); MISSING: null
    forecast_mw: Decimal | None
    available_feeder_count: int
    total_feeder_count: int
    missing_feeders: list[MissingFeederOut]
    sources: list[SourceOut]
    excluded_unassigned: list[ExcludedForecastOut] = []
    breakdown: list[GroupHourOut] = []


class AggregateSummary(BaseModel):
    complete_hours: int
    partial_hours: int
    missing_hours: int
