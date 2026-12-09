from datetime import date
from decimal import Decimal
from typing import Generic, TypeVar

from pydantic import BaseModel

T = TypeVar("T")


class ReportMeta(BaseModel):
    entity: str
    grain: str
    statuses: list[str]
    eligibility_policy_version: int       # D-02: the central policy in force when the report was produced
    statuses_overridden: bool = False     # true when the caller counted other statuses than that policy
    date_from: date
    date_to: date
    aggregation: str = "SUM_OF_FEEDER_ENTRIES"
    range_capped_to: date | None = None
    note: str | None = None
    warnings: list[str]


class ReportPage(BaseModel, Generic[T]):
    meta: ReportMeta
    items: list[T]
    total: int
    limit: int
    offset: int


class _Entity(BaseModel):
    entity_id: int
    entity_code: str
    entity_name: str


class HourlyRow(_Entity):
    entry_date: date
    entry_hour: int
    received_from_grid_mw: Decimal | None
    local_generation_mw: Decimal | None
    loadshed_mw: Decimal | None
    loss_mw: Decimal | None  # system loss; NULL = not recorded (historical rows), never assumed 0
    entered_demand_mw: Decimal | None  # operator-entered, definition NOT approved
    feeders_reporting: int
    entries_count: int


class DailyRow(_Entity):
    entry_date: date
    hours_reporting: int
    entries_count: int
    received_from_grid_avg_mw: Decimal | None
    received_from_grid_peak_mw: Decimal | None
    local_generation_avg_mw: Decimal | None
    local_generation_peak_mw: Decimal | None
    loadshed_avg_mw: Decimal | None
    loadshed_peak_mw: Decimal | None
    loss_avg_mw: Decimal | None
    loss_peak_mw: Decimal | None
    entered_demand_avg_mw: Decimal | None
    entered_demand_peak_mw: Decimal | None


class CompletenessRow(_Entity):
    expected_hours: int
    present_hours: int          # distinct feeder-hours with an entry in an eligible status
    any_status_hours: int       # feeder-hours with an entry in ANY status (drafts, submitted, ...)
    completeness_pct: Decimal | None


class MissingRow(BaseModel):
    entry_date: date
    pbs_id: int
    pbs_code: str
    grid_id: int
    grid_code: str
    feeder_id: int
    feeder_code: str
    hours_present: int
    hours_missing: int
    missing_hours: list[int]
    missing_hours_compact: str
    hours_in_other_statuses: int  # present but not in an eligible status


class DataQualityRow(_Entity):
    expected_hours: int
    present_hours: int
    completeness_pct: Decimal | None
    total_entries: int
    eligible_entries: int
    status_counts: dict[str, int]
    eligible_null_counts: dict[str, int]
    revised_entries: int
