"""Response schemas of the Grid forecast (GF-1..GF-15). Hourly only (GF-4): there is no daily section."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.features.forecasting.aggregation_schemas import (
    AggregateHourOut,
    AggregateSummary,
    FeederOut,
)
from app.features.forecasting.zone_schemas import TargetBrief


class GridRef(BaseModel):
    id: int
    code: str
    name: str
    is_active: bool


class GridForecastResponse(BaseModel):
    grid_id: int
    grid_code: str
    grid_name: str
    grid_is_active: bool
    forecast_date: date
    timezone: str
    target: TargetBrief
    horizon_hours: (
        int  # GF-5: every feeder contributes the forecast made this many hours before the hour
    )
    unit: Literal["MW"] = "MW"
    feeders: list[FeederOut]  # every feeder of the Grid (GF-2), active or not
    hours: list[AggregateHourOut]
    summary: AggregateSummary
    generated_at: datetime | None  # newest generated_at among the forecasts used
    notes: list[str]
