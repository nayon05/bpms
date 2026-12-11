"""Response schemas of the Zone forecast (C6; ZF-1..ZF-4). Values are MW (instantaneous, U-6), serialized as decimal strings."""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

from app.features.forecasting.api_schemas import NOPROTECT


class ZoneRef(BaseModel):
    id: int
    code: str
    name: str


class ZonePbsOut(BaseModel):
    id: int
    code: str
    name: str
    is_active: bool


class ZoneForecastSource(BaseModel):
    """One PBS forecast that went into the hour's sum, exactly as stored (never rescaled)."""

    model_config = NOPROTECT
    pbs_id: int
    pbs_code: str
    predicted_mw: Decimal
    model_version_id: int
    generated_at: datetime


class ZoneForecastHour(BaseModel):
    hour_start_at: datetime  # the hour's start instant (Asia/Dhaka clock hour of forecast_date)
    local_hour: int  # 0..23 in Asia/Dhaka
    status: Literal["COMPLETE", "PARTIAL", "MISSING"]
    # COMPLETE: the Zone total; PARTIAL: the sum of the available PBS ONLY (not a Zone total); MISSING: null
    forecast_mw: Decimal | None
    available_pbs_count: int
    total_pbs_count: int
    missing_pbs: list[ZonePbsOut]
    sources: list[ZoneForecastSource]


class ZoneForecastSummary(BaseModel):
    complete_hours: int
    partial_hours: int
    missing_hours: int


class DailyZoneForecast(BaseModel):
    """ZF-1: there is no PBS daily forecast and hourly MW may not be added into a daily figure (U-6), so this stays unavailable."""

    available: Literal[False] = False
    reason: str


class TargetBrief(BaseModel):
    id: int
    name: str
    version: int
    status: str


class ZoneForecastResponse(BaseModel):
    zone_id: int
    zone_code: str
    zone_name: str
    forecast_date: date
    timezone: str
    target: TargetBrief
    # ZF-2: every PBS contributes the forecast made this many hours before the hour
    horizon_hours: int
    unit: Literal["MW"] = "MW"
    pbs: list[ZonePbsOut]  # every PBS of the Zone (active and inactive)
    hours: list[ZoneForecastHour]
    summary: ZoneForecastSummary
    daily: DailyZoneForecast
    # the newest generated_at among the forecasts used; null when none was used
    generated_at: datetime | None
    notes: list[str]
