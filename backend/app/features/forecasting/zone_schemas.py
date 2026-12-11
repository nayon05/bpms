"""Response schemas of the Zone and BREB forecasts (C6; ZF-1..ZF-4; GF revision 2: computed from feeder forecasts). Values are MW (instantaneous, U-6), serialized as decimal strings."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.features.forecasting.aggregation_schemas import AggregateHourOut, AggregateSummary


class ZoneRef(BaseModel):
    id: int
    code: str
    name: str


class ZonePbsOut(BaseModel):
    id: int
    code: str
    name: str
    is_active: bool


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
    # ZF-2 / GF-5: every feeder contributes the forecast made this many hours before the hour
    horizon_hours: int
    unit: Literal["MW"] = "MW"
    pbs: list[ZonePbsOut]  # every PBS of the Zone (active and inactive)
    # GF revision 2: computed from the feeders attributed to the Zone's PBS; `breakdown` = each PBS's own hour
    hours: list[AggregateHourOut]
    summary: AggregateSummary
    daily: DailyZoneForecast
    generated_at: (
        datetime | None
    )  # the newest generated_at among the forecasts used; null when none was used
    notes: list[str]


class BrebForecastResponse(BaseModel):
    """GF-12: BREB = sum of all PBS forecasts = every counted feeder-hour; `breakdown` = each Zone's own hour."""

    forecast_date: date
    timezone: str
    target: TargetBrief
    horizon_hours: int
    unit: Literal["MW"] = "MW"
    zones: list[ZoneRef]
    hours: list[AggregateHourOut]
    summary: AggregateSummary
    generated_at: datetime | None
    notes: list[str]
