from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel


class ReportFilters(BaseModel):
    """REP-2: the place filters applied to the report (as requested; each was checked against the caller's scope)."""

    zone_id: int | None = None
    pbs_id: int | None = None
    grid_id: int | None = None
    feeder_id: int | None = None
    hour_from: int | None = (
        None  # R-1b: Asia/Dhaka clock hours of the period start (see app/shared/hour_window)
    )
    hour_to: int | None = None


class ReportMeta(BaseModel):
    entity: str
    grain: str
    statuses: list[str]
    eligibility_policy_version: (
        int  # D-02: the central policy in force when the report was produced
    )
    statuses_overridden: bool = (
        False  # true when the caller counted other statuses than that policy
    )
    date_from: date
    date_to: date
    aggregation: str = "SUM_OF_FEEDER_ENTRIES"
    range_capped_to: date | None = None
    note: str | None = None
    filters: ReportFilters = ReportFilters()
    warnings: list[str]


class ReportPage[T](BaseModel):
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
    entry_date: date  # the Asia/Dhaka calendar date of the hour (Task 10: not the operational date)
    entry_hour: (
        int  # the Asia/Dhaka clock hour 0-23 of the hour's start: [entry_hour:00, entry_hour+1:00)
    )
    hour_start_at: datetime  # the same hour as an instant
    received_from_grid_mw: Decimal | None
    local_generation_mw: Decimal | None
    loadshed_mw: Decimal | None
    loss_mw: Decimal | None  # system loss; NULL = not recorded (historical rows), never assumed 0
    entered_demand_mw: Decimal | None  # operator-entered (not the official demand)
    # Official demand = Gen + Grid + Load Shed + Loss; NULL when any entry of the hour lacks a component (never zero-filled).
    official_demand_mw: Decimal | None = None
    official_demand_incomplete_entries: int = 0
    feeders_reporting: int  # feeders whose hour was complete (all its periods present)
    entries_count: int  # entries used (complete feeder-hours only)
    partial_feeder_hours: int = (
        0  # feeders with only some periods of this hour: excluded, never partly filled (GATE-2)
    )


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
    entered_demand_peak_mw: (
        Decimal | None
    )  # max of the hourly entered demand; NOT "peak demand" (U-13)
    official_demand_avg_mw: Decimal | None = None
    # U-13 peak demand: the highest hourly official demand of the bucket; hours without one are excluded and counted.
    peak_demand_mw: Decimal | None = None
    peak_demand_hour: int | None = None
    demand_hours_complete: int = 0
    demand_hours_incomplete: int = 0


class MonthlyRow(_Entity):
    month: date  # the first day of the calendar month (Asia/Dhaka business dates)
    days_reporting: int
    hours_reporting: int
    entries_count: int
    received_from_grid_avg_mw: Decimal | None
    received_from_grid_max_mw: Decimal | None
    local_generation_avg_mw: Decimal | None
    local_generation_max_mw: Decimal | None
    loadshed_avg_mw: Decimal | None
    loadshed_max_mw: Decimal | None
    loss_avg_mw: Decimal | None
    loss_max_mw: Decimal | None
    entered_demand_avg_mw: Decimal | None
    entered_demand_max_mw: Decimal | None
    official_demand_avg_mw: Decimal | None
    peak_demand_mw: Decimal | None
    peak_demand_date: date | None
    peak_demand_hour: int | None
    demand_hours_complete: int
    demand_hours_incomplete: int


class PeriodRow(_Entity):
    """REP-2 whole period: one row per entity for the requested range (same hourly rows as Daily/Monthly)."""

    days_reporting: int
    hours_reporting: int
    entries_count: int
    received_from_grid_avg_mw: Decimal | None
    received_from_grid_max_mw: Decimal | None
    local_generation_avg_mw: Decimal | None
    local_generation_max_mw: Decimal | None
    loadshed_avg_mw: Decimal | None
    loadshed_max_mw: Decimal | None
    loss_avg_mw: Decimal | None
    loss_max_mw: Decimal | None
    entered_demand_avg_mw: Decimal | None
    entered_demand_max_mw: Decimal | None
    official_demand_avg_mw: Decimal | None
    peak_demand_mw: Decimal | None
    peak_demand_date: date | None
    peak_demand_hour: int | None
    demand_hours_complete: int
    demand_hours_incomplete: int


class TouMeta(BaseModel):
    entity: str
    grain: str
    statuses: list[str]
    eligibility_policy_version: int
    statuses_overridden: bool = False
    date_from: date
    date_to: date
    holiday_calendar_revision: int  # the calendar pinned for this report (reproducible)
    holiday_calendar_is_current: bool
    tou_schedule_version_ids: list[int]  # every TOU version that classified at least one hour
    buckets: list[str]
    filters: ReportFilters = ReportFilters()
    warnings: list[str]


class TouRow(_Entity):
    period_date: date | None  # DAILY: the date; MONTHLY: the first day of the month; otherwise null
    hour_of_day: int | None  # HOUR_OF_DAY: 0-23 (hour beginning); otherwise null
    day_type: str  # NORMAL | HOLIDAY (national calendar at the pinned revision)
    bucket: str  # PEAK | OFF_PEAK | SUPER_OFF_PEAK | MIXED | UNCLASSIFIED
    hours_count: int
    entries_count: int
    holiday_fallback_hours: (
        int  # holiday hours classified with the NORMAL bands (the version has no HOLIDAY bands)
    )
    received_from_grid_avg_mw: Decimal | None
    received_from_grid_max_mw: Decimal | None
    local_generation_avg_mw: Decimal | None
    local_generation_max_mw: Decimal | None
    loadshed_avg_mw: Decimal | None
    loadshed_max_mw: Decimal | None
    loss_avg_mw: Decimal | None
    loss_max_mw: Decimal | None
    entered_demand_avg_mw: Decimal | None
    entered_demand_max_mw: Decimal | None
    official_demand_avg_mw: Decimal | None
    peak_demand_mw: Decimal | None
    peak_demand_date: date | None
    peak_demand_hour: int | None
    demand_hours_complete: int
    demand_hours_incomplete: int


class TouReportPage(BaseModel):
    meta: TouMeta
    items: list[TouRow]
    total: int
    limit: int
    offset: int


class CompletenessRow(_Entity):
    # Task 10: counted in PERIODS of each feeder-day's own schedule version (24 a day on the 00:00/60 grid, 48 or 96 on others)
    expected_periods: int
    present_periods: int  # distinct feeder-periods with an entry in an eligible status
    any_status_periods: int  # feeder-periods with an entry in ANY status (drafts, submitted, ...)
    completeness_pct: Decimal | None


class LateRow(BaseModel):
    """REP-2 R-7: one PBS on one operational date. Shown only to accounts with reports:read AND entries:read (REP-2-Q2)."""

    entry_date: date
    pbs_id: int
    pbs_code: str
    pbs_name: str
    entries: int
    entries_not_judged: int  # recorded before lateness was tracked (backfilled legacy rows): neither late nor on time
    late_first_recordings: int  # entries whose first recording was late
    late_pct: (
        Decimal | None
    )  # late_first_recordings / (entries - entries_not_judged) * 100; None when nothing was judged
    late_edits: int  # later writes (corrections, draft edits) that were late
    latest_late_at: datetime | None  # server time of the most recent late write
    late_reasons: list[
        str
    ]  # the most recent distinct late reasons (operator free text), newest first


class MissingRow(BaseModel):
    entry_date: date
    pbs_id: int
    pbs_code: str
    grid_id: int
    grid_code: str
    feeder_id: int
    feeder_code: str
    period_minutes: int  # the feeder-day's grid (60 for days without a schedule assignment, U-1)
    periods_expected: int  # the day's periods, minus those superseded by the next schedule (U-5)
    periods_present: int
    periods_missing: int
    missing_periods: list[int]  # period numbers (1-based) of the operational day
    missing_periods_compact: (
        str  # the same as Asia/Dhaka wall-clock ranges, e.g. "00:00-03:00,05:00-06:00"
    )
    periods_in_other_statuses: int  # present but not in an eligible status


class DataQualityRow(_Entity):
    expected_periods: int
    present_periods: int
    completeness_pct: Decimal | None
    total_entries: int
    eligible_entries: int
    status_counts: dict[str, int]
    eligible_null_counts: dict[str, int]
    revised_entries: int
