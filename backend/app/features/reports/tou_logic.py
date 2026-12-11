"""Pure TOU reporting rules (no database or HTTP imports).

Reports classify Asia/Dhaka CLOCK HOURS [H:00, H+1:00): the hourly values come from the feeder-hour layer of the report
repository (Task 10: on any period grid a feeder's hour is the mean of its periods, only when all are present, GATE-2).
A clock hour never crosses midnight, so every minute of it has the same date (the U-4 MINUTE_DATE basis gives one answer) and its
TOU class depends only on the schedule version, whether that date is a holiday, and the hour. This module builds that
(version, holiday, hour) -> bucket table with the real classification engine (`app.shared.tou`), so reports classify in SQL
without re-implementing the rules. A sub-hour period inside a MIXED hour is reported with that hour (no allocation).
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.exceptions import Invalid
from app.shared.operational_time import OPERATIONAL_TIMEZONE
from app.shared.tou import Classification, HolidayDateBasis, TouScheduleVersion, classify_interval

BUCKETS = ("PEAK", "OFF_PEAK", "SUPER_OFF_PEAK", "MIXED", "UNCLASSIFIED")
GRAINS = ("SUMMARY", "DAILY", "MONTHLY", "HOUR_OF_DAY")
MAX_DAYS = 366
# Any ordinary 24-hour Asia/Dhaka day (Bangladesh has had no daylight saving since 2009); only the time of day matters.
_REFERENCE_DAY = date(2024, 1, 2)

WARNINGS = (
    "MW values are instantaneous readings: averages and maxima are reported, no energy (MWh) and no MW totals.",
    "MIXED hours (an hour split between categories) and UNCLASSIFIED hours (the PBS had no TOU schedule that day) "
    "are never allocated to a category.",
    "Each entry is classified by its own PBS's TOU schedule, so a Grid or Zone hour can appear in more than one "
    "bucket; entries_count adds up across buckets, hours_count counts bucket-hours.",
)


@dataclass(frozen=True)
class HourClass:
    version_id: int
    is_holiday: bool
    hour: int
    bucket: str
    holiday_fallback: (
        bool  # a holiday classified with the NORMAL bands because the version has no HOLIDAY bands
    )


def hour_table(versions: Iterable[TouScheduleVersion]) -> list[HourClass]:
    zone = ZoneInfo(OPERATIONAL_TIMEZONE)
    out: list[HourClass] = []
    for v in versions:
        for is_holiday in (False, True):
            holidays = {_REFERENCE_DAY} if is_holiday else set()
            for hour in range(24):
                start = datetime(
                    _REFERENCE_DAY.year, _REFERENCE_DAY.month, _REFERENCE_DAY.day, hour, tzinfo=zone
                )
                c = classify_interval(
                    start,
                    start + timedelta(hours=1),
                    v,
                    holiday_basis=HolidayDateBasis.MINUTE_DATE,
                    holidays=holidays,
                )
                bucket = (
                    "MIXED" if c.classification is Classification.MIXED else c.classification.value
                )
                out.append(HourClass(v.version_id, is_holiday, hour, bucket, c.has_fallback))
    return out


def validate(grain: str, d_from: date, d_to: date) -> None:
    if grain not in GRAINS:
        raise Invalid(f"Unknown grain {grain!r}; use one of {', '.join(GRAINS)}")
    if d_to < d_from:
        raise Invalid("date_to must not be before date_from")
    span = (d_to - d_from).days + 1
    if span > MAX_DAYS:
        raise Invalid(f"Range too large for a TOU report: at most {MAX_DAYS} days (got {span})")
